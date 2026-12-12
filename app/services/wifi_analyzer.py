"""Wi-Fi channel & congestion analyzer using Windows `netsh wlan show networks mode=bssid`."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

from app.utils.platform_info import (
    is_windows,
    is_wlan_location_error,
    run_command,
    which,
)


@dataclass
class WifiNetwork:
    """A detected nearby Wi-Fi BSSID entry."""

    ssid: str
    bssid: str
    signal_percent: int
    channel: int | None
    band: str
    radio_type: str
    auth: str


def infer_band(channel: int | None) -> str:
    """Infer Wi-Fi frequency band from channel number."""
    if channel is None:
        return "Unknown"
    if 1 <= channel <= 14:
        return "2.4 GHz"
    if 32 <= channel <= 177:
        return "5 GHz"
    if channel > 177:
        return "6 GHz"
    return "Unknown"


_SSID_RE = re.compile(r"^\s*SSID\s+\d+\s*:\s*(.*)$", re.IGNORECASE)
_AUTH_RE = re.compile(r"^\s*Authentication\s*:\s*(.+)$", re.IGNORECASE)
_BSSID_RE = re.compile(r"^\s*BSSID\s+\d+\s*:\s*([0-9a-fA-F:-]+)", re.IGNORECASE)
_SIGNAL_RE = re.compile(r"^\s*Signal\s*:\s*(\d+)%", re.IGNORECASE)
_RADIO_RE = re.compile(r"^\s*Radio\s+type\s*:\s*(.+)$", re.IGNORECASE)
_CHANNEL_RE = re.compile(r"^\s*Channel\s*:\s*(\d+)", re.IGNORECASE)


def parse_netsh_networks(raw_output: str) -> list[WifiNetwork]:
    """Parse `netsh wlan show networks mode=bssid` into sorted WifiNetwork entries."""
    networks: list[WifiNetwork] = []
    cur_ssid: str | None = None
    cur_auth = ""
    cur_bssid: dict | None = None

    def _flush_bssid() -> None:
        nonlocal cur_bssid
        if cur_bssid is not None and cur_ssid is not None:
            ch = cur_bssid.get("channel")
            networks.append(
                WifiNetwork(
                    ssid=cur_ssid,
                    bssid=cur_bssid.get("bssid", ""),
                    signal_percent=int(cur_bssid.get("signal", 0)),
                    channel=ch,
                    band=infer_band(ch),
                    radio_type=cur_bssid.get("radio", "—"),
                    auth=cur_auth or "—",
                )
            )
            cur_bssid = None

    for line in raw_output.splitlines():
        if m := _SSID_RE.match(line):
            _flush_bssid()
            name = m.group(1).strip()
            cur_ssid = name if name else "(Hidden Network)"
            cur_auth = ""
            continue
        if m := _AUTH_RE.match(line):
            cur_auth = m.group(1).strip()
            continue
        if m := _BSSID_RE.match(line):
            _flush_bssid()
            cur_bssid = {"bssid": m.group(1).strip(), "signal": 0, "radio": "—", "channel": None}
            continue
        if cur_bssid is not None:
            if m := _SIGNAL_RE.match(line):
                cur_bssid["signal"] = int(m.group(1))
            elif m := _RADIO_RE.match(line):
                cur_bssid["radio"] = m.group(1).strip()
            elif m := _CHANNEL_RE.match(line):
                cur_bssid["channel"] = int(m.group(1))

    _flush_bssid()
    networks.sort(key=lambda n: n.signal_percent, reverse=True)
    return networks


def recommend_best_24ghz_channel(networks: list[WifiNetwork]) -> dict:
    """Recommend the least congested 2.4 GHz non-overlapping channel (1, 6, or 11)."""
    counts = {1: 0, 6: 0, 11: 0}
    weights = {1: 0.0, 6: 0.0, 11: 0.0}

    for net in networks:
        if net.channel is None or not (1 <= net.channel <= 14):
            continue
        for ch in (1, 6, 11):
            if abs(net.channel - ch) <= 2:
                counts[ch] += 1
                weights[ch] += 1.0 + (net.signal_percent / 100.0)

    best = min((1, 6, 11), key=lambda c: (weights[c], counts[c], c))
    summary = (
        f"Best 2.4 GHz channel: Ch {best} "
        f"(overlapping APs — Ch 1: {counts[1]}, Ch 6: {counts[6]}, Ch 11: {counts[11]})"
    )
    return {
        "recommended_channel": best,
        "counts": counts,
        "summary": summary,
    }


def scan_wifi_networks() -> dict:
    """Scan nearby Wi-Fi networks and compute channel congestion advice."""
    empty_rec = {"recommended_channel": 1, "counts": {1: 0, 6: 0, 11: 0}, "summary": ""}
    if not is_windows():
        return {
            "available": False,
            "location_permission_required": False,
            "networks": [],
            "recommendation": empty_rec,
            "error": "Wi-Fi analyzer is only available on Windows",
        }
    netsh = which("netsh")
    if netsh is None:
        return {
            "available": False,
            "location_permission_required": False,
            "networks": [],
            "recommendation": empty_rec,
            "error": "netsh.exe not found on PATH",
        }

    try:
        proc = run_command([netsh, "wlan", "show", "networks", "mode=bssid"], timeout=10.0)
    except (subprocess.TimeoutExpired, OSError):
        return {
            "available": False,
            "location_permission_required": False,
            "networks": [],
            "recommendation": empty_rec,
            "error": "No Wi-Fi adapter detected or WLAN AutoConfig is disabled.",
        }

    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if is_wlan_location_error(combined):
        return {
            "available": False,
            "location_permission_required": True,
            "networks": [],
            "recommendation": empty_rec,
            "error": (
                "Windows Location permission is required to scan Wi-Fi channels. "
                "Enable Location Services in Settings → Privacy & security → Location "
                "(or run as Administrator)."
            ),
        }

    raw = proc.stdout or ""
    if proc.returncode != 0 or not raw.strip():
        return {
            "available": False,
            "location_permission_required": False,
            "networks": [],
            "recommendation": empty_rec,
            "error": "No Wi-Fi adapter detected or WLAN AutoConfig is disabled.",
        }

    networks = parse_netsh_networks(raw)
    rec = recommend_best_24ghz_channel(networks)
    return {
        "available": True,
        "location_permission_required": False,
        "networks": networks,
        "recommendation": rec,
        "error": None,
    }
