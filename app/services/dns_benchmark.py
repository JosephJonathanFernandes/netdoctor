"""Zero-dependency RFC 1035 UDP DNS latency benchmark for NetDoctor."""

from __future__ import annotations

import random
import socket
import struct
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

DEFAULT_DNS_RESOLVERS: list[tuple[str, str]] = [
    ("Cloudflare", "1.1.1.1"),
    ("Cloudflare Secondary", "1.0.0.1"),
    ("Google", "8.8.8.8"),
    ("Google Secondary", "8.8.4.4"),
    ("Quad9", "9.9.9.9"),
    ("OpenDNS", "208.67.222.222"),
    ("AdGuard DNS", "94.140.14.14"),
]


@dataclass
class DnsBenchmarkResult:
    """Latency & reliability benchmark result for a single DNS resolver."""

    name: str
    ip: str
    avg_ms: float | None
    min_ms: float | None
    max_ms: float | None
    success_rate: float
    queries_sent: int
    queries_ok: int


def build_dns_query(domain: str, tx_id: int) -> bytes:
    """Build a minimal standard UDP DNS A-record query packet."""
    header = struct.pack("!HHHHHH", tx_id & 0xFFFF, 0x0100, 1, 0, 0, 0)
    labels = b"".join(
        bytes([len(part)]) + part.encode("ascii")
        for part in domain.strip(".").split(".")
        if part
    )
    question = labels + b"\x00" + struct.pack("!HH", 1, 1)
    return header + question


def query_dns_server(
    server_ip: str,
    domain: str = "example.com",
    timeout: float = 2.0,
) -> float | None:
    """Send a single UDP DNS query and return RTT in ms, or None on failure."""
    tx_id = random.randint(1, 0xFFFF)  # noqa: S311
    packet = build_dns_query(domain, tx_id)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            t0 = time.perf_counter()
            sock.sendto(packet, (server_ip, 53))
            resp, _ = sock.recvfrom(512)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if len(resp) < 2:
                return None
            resp_id = struct.unpack("!H", resp[:2])[0]
            if resp_id != tx_id:
                return None
            return elapsed_ms
    except OSError:
        return None


def _benchmark_one(
    name: str,
    ip: str,
    domains: tuple[str, ...],
    timeout: float,
) -> DnsBenchmarkResult:
    rtts: list[float] = []
    for domain in domains:
        rtt = query_dns_server(ip, domain=domain, timeout=timeout)
        if rtt is not None:
            rtts.append(rtt)

    sent = len(domains)
    ok = len(rtts)
    rate = (ok / sent * 100.0) if sent > 0 else 0.0
    if rtts:
        return DnsBenchmarkResult(
            name=name,
            ip=ip,
            avg_ms=sum(rtts) / len(rtts),
            min_ms=min(rtts),
            max_ms=max(rtts),
            success_rate=rate,
            queries_sent=sent,
            queries_ok=ok,
        )
    return DnsBenchmarkResult(
        name=name,
        ip=ip,
        avg_ms=None,
        min_ms=None,
        max_ms=None,
        success_rate=0.0,
        queries_sent=sent,
        queries_ok=0,
    )


def run_dns_benchmark(
    resolvers: list[tuple[str, str]] | None = None,
    domains: tuple[str, ...] = ("example.com", "cloudflare.com", "google.com"),
    timeout: float = 2.0,
) -> list[DnsBenchmarkResult]:
    """Benchmark DNS resolvers concurrently and return sorted by fastest avg latency."""
    targets = resolvers or DEFAULT_DNS_RESOLVERS
    if not targets:
        return []

    max_workers = min(len(targets), 8)
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [
            pool.submit(_benchmark_one, name, ip, domains, timeout)
            for name, ip in targets
        ]
        results = [f.result() for f in futures]

    results.sort(key=lambda r: (r.avg_ms is None, r.avg_ms if r.avg_ms is not None else float("inf")))
    return results
