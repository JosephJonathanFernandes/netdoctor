"""Enhanced speed-test service for NetDoctor.

Uses speedtest-cli (speedtest.net) as the primary backend for download, upload
and latency. Jitter and packet loss are estimated separately via ICMP ping to a
diagnostic target and are clearly labelled as estimates -- they are NOT
speedtest.net-verified measurements.

All network I/O is blocking; callers run this inside a background QThread worker
so the GUI never freezes.
"""

from __future__ import annotations

import concurrent.futures
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import requests

from app.config import (
    CONNECTIVITY_TIMEOUT,
    DIAGNOSTIC_HOST,
    SPEEDTEST_TIMEOUT,
)
from app.utils.formatting import format_ms, format_percent
from app.utils.logging import get_logger
from app.utils.platform_info import ping_host

logger = get_logger(__name__)

ProgressCallback = Callable[[str, str], None]


@dataclass
class ServerInfo:
    """Information about a selected speed-test server."""

    name: str | None = None
    sponsor: str | None = None
    country: str | None = None
    host: str | None = None
    id: str | None = None


@dataclass
class SpeedTestResult:
    """A single speed-test outcome."""

    status: str = "pending"  # pending | running | completed | failed | cancelled
    download_mbps: float | None = None
    upload_mbps: float | None = None
    latency_ms: float | None = None
    jitter_ms: float | None = None
    packet_loss_percent: float | None = None
    download_latency_ms: float | None = None
    upload_latency_ms: float | None = None
    bufferbloat_grade: str | None = None
    server: ServerInfo | None = None
    timestamp: str | None = None
    timestamp_utc: str | None = None
    error_message: str | None = None
    note: str | None = None

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "download_mbps": self.download_mbps,
            "upload_mbps": self.upload_mbps,
            "latency_ms": self.latency_ms,
            "jitter_ms": self.jitter_ms,
            "packet_loss_percent": self.packet_loss_percent,
            "download_latency_ms": self.download_latency_ms,
            "upload_latency_ms": self.upload_latency_ms,
            "bufferbloat_grade": self.bufferbloat_grade,
            "server_name": self.server.name if self.server else None,
            "server_sponsor": self.server.sponsor if self.server else None,
            "server_country": self.server.country if self.server else None,
            "server_host": self.server.host if self.server else None,
            "timestamp": self.timestamp,
            "timestamp_utc": self.timestamp_utc,
            "error_message": self.error_message,
            "note": self.note,
        }


def compute_bufferbloat_grade(
    idle_ms: float | None,
    download_ms: float | None,
    upload_ms: float | None,
) -> str | None:
    """Return Waveform-style Bufferbloat grade (A+ through F) from loaded latency delta."""
    loaded = [v for v in (download_ms, upload_ms) if v is not None]
    if idle_ms is None or not loaded:
        return None
    delta = max(0.0, max(loaded) - idle_ms)
    if delta < 5.0:
        return "A+"
    if delta < 30.0:
        return "A"
    if delta < 60.0:
        return "B"
    if delta < 200.0:
        return "C"
    if delta < 400.0:
        return "D"
    return "F"


class _LoadedLatencySampler:
    """Samples ICMP latency in a background daemon thread during throughput tests."""

    def __init__(self, host: str = DIAGNOSTIC_HOST, interval: float = 0.6):
        self.host = host
        self.interval = interval
        self._stop = threading.Event()
        self._samples: list[float] = []
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        self._samples.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                res = ping_host(self.host, count=1, timeout=1.5)
                avg = res.get("avg_ms")
                if avg is not None:
                    self._samples.append(float(avg))
            except Exception:
                pass
            if self._stop.wait(self.interval):
                break

    def stop(self) -> float | None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)
        if not self._samples:
            return None
        return sum(self._samples) / len(self._samples)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def check_connectivity(timeout: float = CONNECTIVITY_TIMEOUT) -> bool:
    """Lightweight TCP reachability check to well-known endpoints.

    Does not measure speed and does not depend on any single website.
    """
    endpoints = [("1.1.1.1", 443), ("8.8.8.8", 443), ("1.0.0.1", 443)]
    for host, port in endpoints:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            continue
    return False


class SpeedTestService:
    """Orchestrates a full speed test with progress reporting and cancellation."""

    def __init__(
        self,
        progress_callback: ProgressCallback | None = None,
        preferred_server_id: str | None = None,
    ):
        self.progress_callback = progress_callback or (lambda stage, msg: None)
        self.preferred_server_id = preferred_server_id
        self._cancelled = False
        self._st = None

    def set_preferred_server(self, server_id: str | None) -> None:
        self.preferred_server_id = server_id or None

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def _progress(self, stage: str, message: str) -> None:
        logger.debug("Speed test stage=%s message=%s", stage, message)
        self.progress_callback(stage, message)

    def run(self) -> SpeedTestResult:
        """Run the complete speed test and return a result object."""
        self._cancelled = False
        self._st = None
        result = SpeedTestResult(status="running", timestamp=_now_iso())
        result.timestamp_utc = result.timestamp

        # 1. Connectivity
        self._progress("checking_connectivity", "Checking internet connectivity...")
        if self._cancelled:
            result.status = "cancelled"
            return result
        if not check_connectivity():
            result.status = "failed"
            result.error_message = (
                "No internet connectivity detected. Check your network connection and try again."
            )
            logger.warning("Speed test aborted: no internet connectivity")
            self._progress("failed", result.error_message or "Failed")
            return result

        # 2. Select server (single instance reused for dl/ul)
        self._progress("finding_server", "Locating the best test server...")
        if self._cancelled:
            result.status = "cancelled"
            return result

        server = self._select_server()
        if server is None:
            result.status = "failed"
            result.error_message = (
                "Could not reach the speed-test server list. "
                "This may be a firewall or DNS issue. Try again later."
            )
            logger.error("Speed test aborted: could not select server")
            self._progress("failed", result.error_message or "Failed")
            return result

        result.server = server
        logger.info(
            "Selected speed-test server: %s (%s, %s)",
            server.name,
            server.sponsor,
            server.country,
        )

        # Create a single Speedtest instance reused for download/upload
        st = self._create_client(server)
        if st is None:
            result.status = "failed"
            result.error_message = (
                "Could not initialize the speed-test client. Try again later."
            )
            self._progress("failed", result.error_message or "Failed")
            return result

        # 3. Idle latency
        self._progress("measuring_latency", "Measuring idle latency...")
        if self._cancelled:
            result.status = "cancelled"
            return result
        latency_result = self._measure_latency(server.host)
        result.latency_ms = latency_result.get("avg_ms")
        if result.latency_ms is not None:
            logger.info("Idle latency: %.1f ms", result.latency_ms)

        # 4. Download (with loaded latency sampling for Bufferbloat)
        self._progress("downloading", "Measuring download speed...")
        if self._cancelled:
            result.status = "cancelled"
            return result
        dl_sampler = _LoadedLatencySampler()
        dl_sampler.start()
        try:
            download = self._run_download(st)
        finally:
            result.download_latency_ms = dl_sampler.stop()
        if download is not None:
            result.download_mbps = download
            logger.info("Download: %.2f Mbps", download)

        # 5. Upload (with loaded latency sampling for Bufferbloat)
        self._progress("uploading", "Measuring upload speed...")
        if self._cancelled:
            result.status = "cancelled"
            return result
        ul_sampler = _LoadedLatencySampler()
        ul_sampler.start()
        try:
            upload = self._run_upload(st)
        finally:
            result.upload_latency_ms = ul_sampler.stop()
        if upload is not None:
            result.upload_mbps = upload
            logger.info("Upload: %.2f Mbps", upload)

        # 6 & 7. Jitter and packet loss (shared single ICMP burst)
        self._progress("measuring_jitter", "Estimating jitter...")
        if self._cancelled:
            result.status = "cancelled"
            return result
        icmp_probe = ping_host(DIAGNOSTIC_HOST, count=10, timeout=3.0)
        result.jitter_ms = icmp_probe.get("jitter_ms")
        if result.latency_ms is None and icmp_probe.get("avg_ms") is not None:
            result.latency_ms = icmp_probe.get("avg_ms")
        if result.jitter_ms is not None:
            logger.info("Jitter: %.1f ms", result.jitter_ms)

        self._progress("measuring_packet_loss", "Estimating packet loss (ICMP ping)...")
        if self._cancelled:
            result.status = "cancelled"
            return result
        result.packet_loss_percent = icmp_probe.get("packet_loss_percent")
        if result.packet_loss_percent is not None:
            logger.info("Packet loss: %.1f%%", result.packet_loss_percent)

        result.bufferbloat_grade = compute_bufferbloat_grade(
            result.latency_ms,
            result.download_latency_ms,
            result.upload_latency_ms,
        )
        if result.bufferbloat_grade is not None:
            logger.info("Bufferbloat grade: %s", result.bufferbloat_grade)

        # Final status
        if self._cancelled:
            result.status = "cancelled"
        elif result.download_mbps is None and result.upload_mbps is None:
            result.status = "failed"
            result.error_message = (
                "Speed test could not complete. Latency was measured, but "
                "download/upload throughput is unavailable."
            )
        else:
            result.status = "completed"

        result.timestamp_utc = result.timestamp
        self._progress(
            result.status,
            "Test complete." if result.status == "completed"
            else result.error_message or "Finished",
        )
        logger.info("Speed test finished: status=%s", result.status)
        return result

    # -- internals -- #
    @staticmethod
    def _strip_port(host: str | None) -> str | None:
        if not host:
            return None
        host = host.strip()
        if host.startswith("["):
            end = host.find("]")
            if end != -1:
                return host[1:end]
        if host.count(":") == 1:
            return host.split(":", 1)[0]
        return host

    def _new_speedtest_client(self):
        from speedtest import Speedtest

        try:
            return Speedtest(timeout=SPEEDTEST_TIMEOUT, secure=True)
        except Exception as exc:
            logger.debug(
                "Secure Speedtest init failed (%s); retrying without secure=True",
                exc,
            )
            return Speedtest(timeout=SPEEDTEST_TIMEOUT)

    @staticmethod
    def _pick_fastest_server_parallel(candidates: list[dict]) -> dict | None:
        """Probe closest speedtest servers' latency.txt concurrently."""
        if not candidates:
            return None

        def _probe(srv: dict) -> tuple[dict, float]:
            url_base = (srv.get("url") or "").rsplit("/", 1)[0]
            if not url_base:
                return (srv, float("inf"))
            latency_url = f"{url_base}/latency.txt?x={int(time.time() * 1000)}"
            t0 = time.monotonic()
            try:
                resp = requests.get(latency_url, timeout=(2.0, 2.0))
                if resp.status_code == 200 and "test=test" in resp.text:
                    return (srv, (time.monotonic() - t0) * 1000.0)
            except Exception:
                pass
            return (srv, float("inf"))

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=min(5, len(candidates)))
        try:
            futures = {pool.submit(_probe, srv): srv for srv in candidates}
            done, _ = concurrent.futures.wait(futures.keys(), timeout=3.0)
            best_srv = None
            best_ms = float("inf")
            for fut in done:
                try:
                    srv, ms = fut.result()
                    if ms < best_ms:
                        best_ms = ms
                        best_srv = srv
                except Exception:
                    continue
            return best_srv
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def _select_server(self) -> ServerInfo | None:
        try:
            st = self._new_speedtest_client()
            if self.preferred_server_id:
                try:
                    st.get_servers(servers=[int(self.preferred_server_id)])
                except Exception:
                    logger.warning(
                        "Preferred server %s unavailable; falling back to auto",
                        self.preferred_server_id,
                    )
                    st.get_servers()
                st.get_best_server()
            else:
                st.get_servers()
                winner = None
                try:
                    closest = st.get_closest_servers(limit=5)
                    if isinstance(closest, list) and closest:
                        winner = self._pick_fastest_server_parallel(closest)
                except Exception:
                    winner = None
                st.get_best_server([winner] if winner is not None else None)
            self._st = st
            best = getattr(st, "best", None) or {}
            return ServerInfo(
                name=best.get("name"),
                sponsor=best.get("sponsor"),
                country=best.get("country"),
                host=best.get("host"),
                id=str(best.get("id")) if best.get("id") else None,
            )
        except Exception:  # pragma: no cover - defensive
            logger.exception("Failed to select speed-test server")
            return None

    def _create_client(self, server: ServerInfo):
        """Return the active Speedtest client or initialize a new one."""
        if self._st is not None:
            return self._st
        try:
            st = self._new_speedtest_client()
            st.get_servers()
            st.get_best_server()
            self._st = st
            return st
        except Exception:  # pragma: no cover - defensive
            logger.exception("Failed to create speed-test client")
            return None

    def _run_download(self, st) -> float | None:
        try:
            bps = st.download()
            if bps is None:
                return None
            return float(bps) / 1_000_000.0
        except Exception:  # pragma: no cover - defensive
            logger.exception("Download speed measurement failed")
            return None

    def _run_upload(self, st) -> float | None:
        try:
            bps = st.upload()
            if bps is None:
                return None
            return float(bps) / 1_000_000.0
        except Exception:  # pragma: no cover - defensive
            logger.exception("Upload speed measurement failed")
            return None

    def _measure_latency(self, host: str | None) -> dict:
        target = self._strip_port(host) or DIAGNOSTIC_HOST
        ping_res = ping_host(target, count=4, timeout=3.0)
        if ping_res.get("avg_ms") is None and self._st is not None:
            best = getattr(self._st, "best", None) or {}
            best_lat = best.get("latency")
            if best_lat is not None:
                try:
                    ping_res["avg_ms"] = float(best_lat)
                except (TypeError, ValueError):
                    pass
        return ping_res


def list_nearby_servers(limit: int = 10) -> list[ServerInfo]:
    """Fetch nearby speedtest.net servers sorted by distance."""
    try:
        from speedtest import Speedtest

        try:
            st = Speedtest(timeout=SPEEDTEST_TIMEOUT, secure=True)
        except Exception:
            st = Speedtest(timeout=SPEEDTEST_TIMEOUT)
        closest = st.get_closest_servers(limit=limit)
        return [
            ServerInfo(
                name=srv.get("name"),
                sponsor=srv.get("sponsor"),
                country=srv.get("country"),
                host=srv.get("host"),
                id=str(srv.get("id")) if srv.get("id") else None,
            )
            for srv in closest
        ]
    except Exception:
        logger.debug("Failed to list nearby servers", exc_info=True)
        return []


def format_result_for_display(result: SpeedTestResult) -> dict:
    """Convert a SpeedTestResult into display-friendly strings.

    Note: download_mbps / upload_mbps are already in Mbps.
    """
    server_name = result.server.name if result.server else None
    server_sponsor = result.server.sponsor if result.server else None
    server_country = result.server.country if result.server else None

    return {
        "status": result.status,
        "download": (
            f"{result.download_mbps:.2f} Mbps"
            if result.download_mbps is not None
            else "n/a"
        ),
        "upload": (
            f"{result.upload_mbps:.2f} Mbps"
            if result.upload_mbps is not None
            else "n/a"
        ),
        "latency": format_ms(result.latency_ms),
        "jitter": (
            format_ms(result.jitter_ms) if result.jitter_ms is not None else "n/a"
        ),
        "packet_loss": (
            format_percent(result.packet_loss_percent)
            if result.packet_loss_percent is not None
            else "n/a"
        ),
        "download_latency": format_ms(result.download_latency_ms),
        "upload_latency": format_ms(result.upload_latency_ms),
        "bufferbloat_grade": result.bufferbloat_grade or "n/a",
        "server": server_name or "n/a",
        "server_sponsor": server_sponsor or "",
        "server_country": server_country or "",
        "timestamp": result.timestamp or "n/a",
        "error": result.error_message,
        "note": result.note,
    }
