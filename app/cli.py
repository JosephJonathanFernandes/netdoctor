"""Headless CLI for NetDoctor.

Allows running speed tests and exporting data without the GUI, useful for
automation, CI, and power users.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import datetime

from app.config import APP_NAME, APP_VERSION
from app.database.repository import (
    SpeedTestRepository,
    export_speed_tests_csv,
    export_speed_tests_json,
)
from app.services.dns_benchmark import run_dns_benchmark
from app.services.lan_scanner import scan_lan_devices, send_wake_on_lan
from app.services.speed_test import SpeedTestService, check_connectivity, format_result_for_display
from app.services.updater import check_for_updates_sync
from app.services.wifi_analyzer import scan_wifi_networks
from app.utils.logging import configure_logging, get_logger

logger = get_logger(__name__)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="netdoctor",
        description=f"{APP_NAME} — Command-line interface",
    )
    sub = parser.add_subparsers(dest="command")

    # run-test
    p_test = sub.add_parser("run-test", help="Run a single speed test")
    p_test.add_argument("--json", action="store_true", help="Output JSON")
    p_test.add_argument("--save", action="store_true", help="Save result to SQLite")

    # history
    p_hist = sub.add_parser("history", help="Show recent speed-test history")
    p_hist.add_argument("--limit", type=int, default=10, help="Max records")
    p_hist.add_argument("--json", action="store_true", help="Output JSON")

    # export
    p_exp = sub.add_parser("export", help="Export history to CSV/JSON")
    p_exp.add_argument("path", help="Output file path")
    p_exp.add_argument("--format", choices=["csv", "json"], default="csv")

    # stats
    sub.add_parser("stats", help="Show aggregate statistics")

    # check
    sub.add_parser("check", help="Check internet connectivity")

    # update
    p_upd = sub.add_parser("update", help="Check for updates")
    p_upd.add_argument("--download", action="store_true", help="Download latest release")

    # version
    sub.add_parser("version", help="Show version")

    # dns-benchmark
    p_dns = sub.add_parser("dns-benchmark", help="Benchmark public DNS resolver latency")
    p_dns.add_argument("--json", action="store_true", help="Output JSON")

    # wifi
    p_wifi = sub.add_parser("wifi", help="Scan nearby Wi-Fi networks & channel congestion")
    p_wifi.add_argument("--json", action="store_true", help="Output JSON")

    # lan
    p_lan = sub.add_parser("lan", help="Discover devices on the local network")
    p_lan.add_argument("--quick", action="store_true", help="Skip active subnet nudge")
    p_lan.add_argument("--json", action="store_true", help="Output JSON")

    # wol
    p_wol = sub.add_parser("wol", help="Send a Wake-on-LAN magic packet to a MAC address")
    p_wol.add_argument("mac", help="Target MAC address (e.g. AA:BB:CC:DD:EE:FF)")

    return parser


def cmd_run_test(args: argparse.Namespace) -> int:
    svc = SpeedTestService()
    result = svc.run()
    if args.json:
        print(json.dumps(result.to_dict(), indent=2, default=str))
    else:
        disp = format_result_for_display(result)
        print(f"Status: {disp['status']}")
        print(f"Download: {disp['download']}")
        print(f"Upload: {disp['upload']}")
        print(f"Latency: {disp['latency']}")
        print(f"Jitter: {disp['jitter']}")
        print(f"Packet loss: {disp['packet_loss']}")
        if isinstance(disp.get("bufferbloat_grade"), str) and disp["bufferbloat_grade"] != "n/a":
            print(f"Bufferbloat: {disp['bufferbloat_grade']} (DL {disp['download_latency']} / UL {disp['upload_latency']})")
        print(f"Server: {disp['server']}")
        if disp["error"]:
            print(f"Error: {disp['error']}")
    if args.save:
        repo = SpeedTestRepository()
        repo.insert(result.to_dict())
        print("Saved to database.")
    return 0 if result.status == "completed" else 1


def cmd_history(args: argparse.Namespace) -> int:
    repo = SpeedTestRepository()
    records = repo.fetch_all(limit=args.limit)
    if args.json:
        print(json.dumps(records, indent=2, default=str))
    else:
        if not records:
            print("No records found.")
            return 0
        print(f"{'Timestamp':<20} {'Download':<12} {'Upload':<10} {'Latency':<10} {'Status':<10}")
        print("-" * 65)
        for rec in records:
            ts = rec.get("timestamp") or ""
            try:
                dt = datetime.fromisoformat(ts)
                ts_disp = dt.strftime("%Y-%m-%d %H:%M")
            except (ValueError, TypeError):
                ts_disp = str(ts)[:19]
            dl = f"{rec.get('download_mbps'):.2f} Mbps" if rec.get("download_mbps") is not None else "n/a"
            ul = f"{rec.get('upload_mbps'):.2f} Mbps" if rec.get("upload_mbps") is not None else "n/a"
            lat = f"{rec.get('latency_ms'):.1f} ms" if rec.get("latency_ms") is not None else "n/a"
            print(f"{ts_disp:<20} {dl:<12} {ul:<10} {lat:<10} {rec.get('status') or '—':<10}")
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    repo = SpeedTestRepository()
    records = repo.fetch_all()
    if args.format == "csv":
        written = export_speed_tests_csv(args.path, records)
    else:
        written = export_speed_tests_json(args.path, records)
    print(f"Exported {written} record(s) to {args.path}")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    repo = SpeedTestRepository()
    stats = repo.stats()
    print(json.dumps(stats, indent=2, default=str))
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    ok = check_connectivity()
    print("Online" if ok else "Offline")
    return 0 if ok else 1


def cmd_update(args: argparse.Namespace) -> int:
    release = check_for_updates_sync()
    if release is None:
        print(f"NetDoctor {APP_VERSION} is up to date.")
        return 0
    print(f"Update available: {release.version} (current {APP_VERSION})")
    print(release.html_url)
    if args.download:
        print("Download not supported in headless CLI; visit the URL above.")
    return 0


def cmd_version(args: argparse.Namespace) -> int:
    print(f"{APP_NAME} {APP_VERSION}")
    return 0


def cmd_dns_benchmark(args: argparse.Namespace) -> int:
    results = run_dns_benchmark()
    if args.json:
        print(json.dumps([asdict(r) for r in results], indent=2))
        return 0
    print(f"{'Provider':<22} {'IP':<16} {'Avg ms':<10} {'Reliability':<12}")
    print("-" * 62)
    for r in results:
        avg_s = f"{r.avg_ms:.1f} ms" if r.avg_ms is not None else "Timeout"
        rel_s = f"{r.success_rate:.0f}% ({r.queries_ok}/{r.queries_sent})"
        print(f"{r.name:<22} {r.ip:<16} {avg_s:<10} {rel_s:<12}")
    return 0


def cmd_wifi(args: argparse.Namespace) -> int:
    res = scan_wifi_networks()
    if args.json:
        payload = {
            "available": res["available"],
            "error": res.get("error"),
            "recommendation": res.get("recommendation"),
            "networks": [asdict(n) for n in res.get("networks", [])],
        }
        print(json.dumps(payload, indent=2))
        return 0 if res["available"] else 1
    if not res["available"]:
        print(res.get("error") or "Wi-Fi scan unavailable.")
        return 1
    rec = res.get("recommendation", {})
    if rec.get("summary"):
        print(rec["summary"])
    print(f"{'SSID':<28} {'Signal':<8} {'Ch':<5} {'Band':<8} {'BSSID':<18}")
    print("-" * 70)
    for n in res["networks"]:
        ch = str(n.channel) if n.channel is not None else "—"
        print(f"{n.ssid[:27]:<28} {n.signal_percent:>3}%    {ch:<5} {n.band:<8} {n.bssid:<18}")
    return 0


def cmd_lan(args: argparse.Namespace) -> int:
    devices = scan_lan_devices(quick=args.quick)
    if args.json:
        print(json.dumps(devices, indent=2))
        return 0
    if not devices:
        print("No LAN devices discovered.")
        return 0
    print(f"{'IP Address':<16} {'Hostname':<24} {'Vendor':<18} {'MAC Address':<19} {'Role'}")
    print("-" * 92)
    for d in devices:
        print(f"{d['ip']:<16} {d['hostname'][:23]:<24} {d['vendor'][:17]:<18} {d['mac']:<19} {d['role']}")
    return 0


def cmd_wol(args: argparse.Namespace) -> int:
    res = send_wake_on_lan(args.mac)
    print(res.get("message") or "")
    return 0 if res.get("success") else 1


COMMAND_MAP = {
    "run-test": cmd_run_test,
    "history": cmd_history,
    "export": cmd_export,
    "stats": cmd_stats,
    "check": cmd_check,
    "update": cmd_update,
    "version": cmd_version,
    "dns-benchmark": cmd_dns_benchmark,
    "wifi": cmd_wifi,
    "lan": cmd_lan,
    "wol": cmd_wol,
}


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 1
    handler = COMMAND_MAP.get(args.command)
    if handler is None:
        parser.print_help()
        return 1
    return handler(args)


if __name__ == "__main__":
    sys.exit(main())
