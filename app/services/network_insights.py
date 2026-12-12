"""Network insights: activity readiness, ISP plan compliance, local info, and active apps."""

from __future__ import annotations

import socket
import urllib.request
from dataclasses import dataclass

import psutil
import requests

from app.utils.logging import get_logger
from app.utils.platform_info import get_default_gateway, get_wifi_info

logger = get_logger(__name__)


@dataclass
class ActivityRating:
    """Readiness rating for a specific online activity."""

    activity: str
    status: str
    variant: str  # "success" | "warning" | "error" | "neutral"
    detail: str


def assess_activity_readiness(
    download_mbps: float | None,
    upload_mbps: float | None,
    latency_ms: float | None,
    jitter_ms: float | None,
    packet_loss_percent: float | None,
) -> list[ActivityRating]:
    """Rate connection suitability for Gaming, 4K Streaming, Video Calls, and Cloud & Work."""
    loss = packet_loss_percent
    jit = jitter_ms

    # 1. Gaming
    if latency_ms is None:
        gaming = ActivityRating("Gaming", "Unknown", "neutral", "Run a test to measure latency")
    elif (
        latency_ms <= 40.0
        and (jit is None or jit <= 15.0)
        and (loss is None or loss <= 0.5)
    ):
        gaming = ActivityRating("Gaming", "Great", "success", f"{latency_ms:.0f} ms ping")
    elif (
        latency_ms <= 85.0
        and (jit is None or jit <= 35.0)
        and (loss is None or loss <= 2.0)
    ):
        gaming = ActivityRating("Gaming", "Playable", "warning", f"{latency_ms:.0f} ms ping")
    else:
        gaming = ActivityRating("Gaming", "Lag Risk", "error", f"{latency_ms:.0f} ms ping")

    # 2. 4K Streaming
    if download_mbps is None:
        streaming = ActivityRating("4K Streaming", "Unknown", "neutral", "Run a test to measure download")
    elif download_mbps >= 25.0 and (loss is None or loss <= 2.0):
        streaming = ActivityRating("4K Streaming", "Ready", "success", f"{download_mbps:.1f} Mbps")
    elif download_mbps >= 5.0:
        streaming = ActivityRating("4K Streaming", "HD Only", "warning", f"{download_mbps:.1f} Mbps")
    else:
        streaming = ActivityRating("4K Streaming", "Buffering", "error", f"{download_mbps:.1f} Mbps")

    # 3. Video Calls
    if download_mbps is None and upload_mbps is None:
        calls = ActivityRating("Video Calls", "Unknown", "neutral", "Run a test to measure bandwidth")
    elif (
        (download_mbps is None or download_mbps >= 5.0)
        and (upload_mbps is None or upload_mbps >= 3.0)
        and (latency_ms is None or latency_ms <= 100.0)
        and (loss is None or loss <= 1.5)
    ):
        calls = ActivityRating("Video Calls", "Smooth", "success", "Clear HD calls")
    elif (
        (download_mbps is None or download_mbps >= 1.5)
        and (upload_mbps is None or upload_mbps >= 1.0)
        and (loss is None or loss <= 4.0)
    ):
        calls = ActivityRating("Video Calls", "Fair", "warning", "May drop to SD")
    else:
        calls = ActivityRating("Video Calls", "Choppy", "error", "Low bandwidth or packet loss")

    # 4. Cloud & Work
    if download_mbps is None and upload_mbps is None:
        work = ActivityRating("Cloud & Work", "Unknown", "neutral", "Run a test to measure speeds")
    elif (
        (download_mbps or 0.0) >= 20.0
        and (upload_mbps or 0.0) >= 5.0
        and (loss is None or loss <= 1.0)
    ):
        work = ActivityRating("Cloud & Work", "Fast", "success", "Great for large syncs")
    elif (download_mbps or 0.0) >= 5.0 and (upload_mbps or 0.0) >= 1.0:
        work = ActivityRating("Cloud & Work", "Adequate", "warning", "Fine for normal browsing")
    else:
        work = ActivityRating("Cloud & Work", "Slow", "error", "Slow uploads or downloads")

    return [gaming, streaming, calls, work]


def compute_isp_plan_compliance(
    download_mbps: float | None,
    upload_mbps: float | None,
    plan_download_mbps: float = 0.0,
    plan_upload_mbps: float = 0.0,
) -> dict:
    """Compare measured speeds against expected ISP plan speeds."""
    has_dl_plan = plan_download_mbps is not None and plan_download_mbps > 0
    has_ul_plan = plan_upload_mbps is not None and plan_upload_mbps > 0
    if not has_dl_plan and not has_ul_plan:
        return {
            "configured": False,
            "download_pct": None,
            "upload_pct": None,
            "summary": "",
        }

    dl_pct = (
        round((download_mbps / plan_download_mbps) * 100.0, 1)
        if has_dl_plan and download_mbps is not None
        else None
    )
    ul_pct = (
        round((upload_mbps / plan_upload_mbps) * 100.0, 1)
        if has_ul_plan and upload_mbps is not None
        else None
    )

    parts = []
    if dl_pct is not None:
        parts.append(f"{dl_pct:.0f}% of {plan_download_mbps:.0f} Mbps DL plan")
    if ul_pct is not None:
        parts.append(f"{ul_pct:.0f}% of {plan_upload_mbps:.0f} Mbps UL plan")

    return {
        "configured": True,
        "download_pct": dl_pct,
        "upload_pct": ul_pct,
        "summary": " • ".join(parts) if parts else "Plan configured (awaiting test)",
    }


def _detect_local_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.5)
            s.connect(("1.1.1.1", 80))
            return str(s.getsockname()[0])
    except OSError:
        return None


def get_local_network_summary(fetch_public_ip: bool = False) -> dict:
    """Collect active adapter, local IP, gateway, Wi-Fi signal, and optional public IP/ISP."""
    local_ip = _detect_local_ip()
    active_iface = None
    link_speed = None

    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
        for name, addr_list in addrs.items():
            st = stats.get(name)
            if not st or not st.isup:
                continue
            for addr in addr_list:
                if addr.family == socket.AF_INET and (
                    (local_ip and addr.address == local_ip)
                    or (not local_ip and not addr.address.startswith("127."))
                ):
                    active_iface = name
                    link_speed = st.speed or None
                    if not local_ip:
                        local_ip = addr.address
                    break
            if active_iface:
                break
    except Exception:
        logger.debug("Failed to inspect psutil network interfaces", exc_info=True)

    wifi = get_wifi_info()
    gateway = get_default_gateway()

    public_ip = None
    isp = None
    if fetch_public_ip:
        try:
            resp = requests.get("https://ipinfo.io/json", timeout=3.0)
            if resp.status_code == 200:
                payload = resp.json()
                public_ip = payload.get("ip")
                isp = payload.get("org")
        except Exception:
            logger.debug("Public IP lookup unavailable", exc_info=True)

    return {
        "local_ip": local_ip,
        "active_interface": active_iface,
        "link_speed_mbps": link_speed,
        "wifi_ssid": wifi.get("ssid"),
        "wifi_signal_percent": wifi.get("signal_percent"),
        "wifi_location_required": bool(wifi.get("location_permission_required")),
        "gateway": gateway,
        "public_ip": public_ip,
        "isp": isp,
    }


def get_active_app_connections() -> list[dict]:
    """Return active internet connections aggregated by process name and PID."""
    try:
        conns = psutil.net_connections(kind="inet")
    except (psutil.AccessDenied, OSError):
        return []

    grouped: dict[tuple[int, str], dict] = {}
    name_cache: dict[int, str] = {}

    for conn in conns:
        pid = conn.pid or 0
        if pid not in name_cache:
            if pid == 0:
                name_cache[pid] = "System"
            else:
                try:
                    name_cache[pid] = psutil.Process(pid).name()
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    name_cache[pid] = f"PID {pid}"

        key = (pid, name_cache[pid])
        entry = grouped.setdefault(
            key,
            {
                "pid": pid,
                "name": name_cache[pid],
                "established": 0,
                "total": 0,
                "remote_sample": "",
            },
        )
        entry["total"] += 1
        if conn.status == psutil.CONN_ESTABLISHED:
            entry["established"] += 1
        if not entry["remote_sample"] and conn.raddr:
            entry["remote_sample"] = f"{conn.raddr.ip}:{conn.raddr.port}"

    results = list(grouped.values())
    results.sort(key=lambda item: (item["established"], item["total"]), reverse=True)
    return results


_VPN_KEYWORDS = (
    "wireguard",
    "wg",
    "tailscale",
    "zerotier",
    "tap",
    "tun",
    "openvpn",
    "nordlynx",
    "warp",
    "vpn",
    "anyconnect",
)


def detect_vpn_and_proxy() -> dict:
    """Detect active VPN network adapters and configured system HTTP/HTTPS proxies."""
    vpn_interfaces: list[str] = []
    try:
        for name, st in psutil.net_if_stats().items():
            if not st.isup:
                continue
            low = name.lower()
            if any(kw in low for kw in _VPN_KEYWORDS):
                vpn_interfaces.append(name)
    except Exception:
        logger.debug("VPN interface check failed", exc_info=True)

    proxies: dict = {}
    try:
        proxies = urllib.request.getproxies() or {}
    except Exception:
        proxies = {}

    return {
        "vpn_active": bool(vpn_interfaces),
        "vpn_interfaces": vpn_interfaces,
        "proxy_active": bool(proxies),
        "proxies": proxies,
    }


def check_ipv6_connectivity(timeout: float = 2.0) -> bool:
    """Return True if an IPv6 TCP connection to Cloudflare 443 succeeds."""
    try:
        with socket.create_connection(("2606:4700:4700::1111", 443), timeout=timeout):
            return True
    except OSError:
        return False
