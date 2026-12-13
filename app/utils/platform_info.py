"""Platform / operating-system helpers for NetDoctor.

Isolates Windows-specific behaviour (netsh, ipconfig, ping, nslookup, tracert,
port checks) from the rest of the application so the code stays testable and
readable.
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
import winreg
from typing import Optional

import psutil


def is_windows() -> bool:
    return platform.system().lower() == "windows"


def which(executable: str) -> str | None:
    """Return the full path to a system executable, or None if not found."""
    return shutil.which(executable)


def run_command(
    command: list[str],
    timeout: float = 10.0,
    capture_stderr: bool = True,
) -> subprocess.CompletedProcess:
    """Run an external command safely with a timeout (no shell=True)."""
    return subprocess.run(  # noqa: S603
        command,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def run_command_output(command: list[str], timeout: float = 10.0) -> str | None:
    """Run a command and return its stdout, or None on any failure."""
    try:
        result = run_command(command, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError, FileNotFoundError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def measure_tcp_latency(
    host: str,
    port: int = 443,
    count: int = 4,
    timeout: float = 3.0,
) -> dict:
    """Measure TCP handshake RTT and jitter (100% locale-independent)."""
    times: list[float] = []
    sent = max(1, count)
    last_err: str | None = None
    for _ in range(sent):
        t0 = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout):
                elapsed = (time.perf_counter() - t0) * 1000.0
                times.append(elapsed)
        except OSError as exc:
            last_err = str(exc)

    received = len(times)
    loss_pct = ((sent - received) / sent) * 100.0
    avg_ms = (sum(times) / received) if times else None
    jitter_ms: float | None = None
    if len(times) > 1 and avg_ms is not None:
        variance = sum((t - avg_ms) ** 2 for t in times) / (len(times) - 1)
        jitter_ms = variance ** 0.5
    elif len(times) == 1:
        jitter_ms = 0.0

    return {
        "success": received > 0,
        "packets_sent": sent,
        "packets_received": received,
        "packet_loss_percent": loss_pct,
        "min_ms": min(times) if times else None,
        "avg_ms": avg_ms,
        "max_ms": max(times) if times else None,
        "jitter_ms": jitter_ms,
        "error": None if received > 0 else (last_err or f"TCP {host}:{port} unreachable"),
    }


def measure_dns_resolve_time(host: str, timeout: float = 3.0) -> dict:
    """Resolve ``host`` via socket.getaddrinfo and measure resolution RTT (locale-independent)."""
    prev_timeout = socket.getdefaulttimeout()
    t0 = time.perf_counter()
    try:
        socket.setdefaulttimeout(timeout)
        infos = socket.getaddrinfo(host, None)
        elapsed = (time.perf_counter() - t0) * 1000.0
        seen: set[str] = set()
        unique: list[str] = []
        for info in infos:
            ip = str(info[4][0])
            if ip not in seen:
                seen.add(ip)
                unique.append(ip)
        return {
            "success": len(unique) > 0,
            "addresses": unique,
            "latency_ms": elapsed,
            "error": None if unique else f"No addresses returned for {host}",
        }
    except OSError as exc:
        return {
            "success": False,
            "addresses": [],
            "latency_ms": None,
            "error": str(exc),
        }
    finally:
        socket.setdefaulttimeout(prev_timeout)


def ping_host(
    host: str,
    count: int = 4,
    timeout: float = 5.0,
) -> dict:
    """Ping a host and return a defensive parse of the result.

    Supports English and non-English Windows ping output (uses universal ``TTL=``
    tokens and comma/dot decimal latencies).
    """
    result: dict = {
        "success": False,
        "packets_sent": 0,
        "packets_received": 0,
        "packet_loss_percent": None,
        "min_ms": None,
        "avg_ms": None,
        "max_ms": None,
        "jitter_ms": None,
        "raw": "",
        "error": None,
    }

    if not is_windows():
        result["error"] = "ping parsing is implemented for Windows"
        return result

    ping_exe = which("ping")
    if ping_exe is None:
        result["error"] = "ping.exe not found on PATH"
        return result

    cmd = [ping_exe, "-n", str(count), "-w", str(int(timeout * 1000)), host]
    proc_timeout = max(timeout + 5.0, count * (timeout + 1.0))
    try:
        proc = run_command(cmd, timeout=proc_timeout)
    except subprocess.TimeoutExpired as exc:
        result["error"] = f"ping timed out after {timeout}s"
        result["raw"] = str(exc)
        return result
    except OSError as exc:
        result["error"] = f"could not start ping: {exc}"
        return result

    raw = proc.stdout or ""
    result["raw"] = raw

    times: list[float] = []
    received = 0
    sent = 0

    for line in raw.splitlines():
        line = line.strip()
        if "Reply from" in line or re.search(r"\bTTL=\d+", line, re.IGNORECASE):
            received += 1
            sent += 1
            match = re.search(r"[=<]\s*(\d+(?:[.,]\d+)?)\s*ms", line, re.IGNORECASE)
            if match:
                times.append(float(match.group(1).replace(",", ".")))
        elif (
            "Request timed out" in line
            or "Destination host unreachable" in line
            or "Tiempo de espera" in line
            or "Zeitüberschreitung" in line
            or "Délai d'attente" in line
        ):
            sent += 1
        summary = re.search(r"Sent = (\d+), Received = (\d+), Lost = (\d+)", line, re.IGNORECASE)
        if summary:
            sent = int(summary.group(1))
            received = int(summary.group(2))

    result["packets_sent"] = sent
    result["packets_received"] = received
    if sent > 0:
        lost = sent - received
        result["packet_loss_percent"] = (lost / sent) * 100.0
    if times:
        result["success"] = received > 0
        result["min_ms"] = min(times)
        result["max_ms"] = max(times)
        result["avg_ms"] = sum(times) / len(times)
        if len(times) > 1:
            mean = result["avg_ms"]
            variance = sum((t - mean) ** 2 for t in times) / (len(times) - 1)
            result["jitter_ms"] = variance ** 0.5
        else:
            result["jitter_ms"] = 0.0
    elif sent == 0 and received == 0:
        result["error"] = "no ping replies parsed from output"
    return result


_IPV4_RE = re.compile(r"\b((?:\d{1,3}\.){3}\d{1,3})\b")
_IPCONFIG_KEY_RE = re.compile(r"^\s*[A-Za-z][A-Za-z0-9\s\.\-\*]+\s*:")
_TRACERT_HOP_RE = re.compile(r"^\s*(\d+)\s+(.*)$")
_TRACERT_PROBES_RE = re.compile(
    r"^\s*(<\s*\d+\s*ms|\d+\s*ms|\*)\s+(<\s*\d+\s*ms|\d+\s*ms|\*)\s+(<\s*\d+\s*ms|\d+\s*ms|\*)\s*(.*)$",
    re.IGNORECASE,
)
_ROUTE_DEFAULT_RE = re.compile(
    r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+((?:\d{1,3}\.){3}\d{1,3})\s+\S+\s+(\d+)"
)


def parse_tracert_output(raw: str) -> list[dict]:
    """Parse Windows ``tracert`` output into hop dictionaries."""
    hops: list[dict] = []
    for raw_line in (raw or "").splitlines():
        line = raw_line.strip()
        m = _TRACERT_HOP_RE.match(line)
        if not m:
            continue
        hop_num = int(m.group(1))
        rest = m.group(2)
        pm = _TRACERT_PROBES_RE.match(rest)
        if not pm:
            continue

        rtts: list[float] = []
        for token in pm.groups()[:3]:
            tok = token.strip()
            if tok == "*":
                continue
            num_match = re.search(r"\d+", tok)
            if not num_match:
                continue
            val = int(num_match.group(0))
            if tok.startswith("<") and val == 1:
                rtts.append(0.5)
            else:
                rtts.append(float(val))

        target = (pm.group(4) or "").strip()
        host_name: str | None = None
        ip: str | None = None
        if rtts and target:
            ip_match = re.search(r"\[([0-9a-fA-F:.]+)\]", target)
            if ip_match:
                ip = ip_match.group(1)
                before = target.split("[", 1)[0].strip()
                host_name = before if before and before != ip else None
            elif re.fullmatch(r"(?:\d{1,3}\.){3}\d{1,3}", target) or (
                ":" in target and " " not in target
            ):
                ip = target
            else:
                host_name = target

        hops.append({
            "hop": hop_num,
            "rtt_ms": rtts,
            "host": host_name,
            "ip": ip,
        })
    return hops


def traceroute_host(
    host: str,
    max_hops: int = 20,
    timeout: float = 15.0,
) -> dict:
    """Run tracert and return a defensive parse of hop information.

    Returns keys: success, hops (list of dicts), raw, error.
    Each hop: {hop, rtt_ms (list), host, ip}
    """
    result: dict = {"success": False, "hops": [], "raw": "", "error": None}
    if not is_windows():
        result["error"] = "traceroute is implemented for Windows (tracert)"
        return result
    tracert = which("tracert")
    if tracert is None:
        result["error"] = "tracert.exe not found on PATH"
        return result
    per_hop_ms = min(1500, max(500, int(timeout * 100)))
    try:
        proc = run_command(
            [tracert, "-d", "-h", str(max_hops), "-w", str(per_hop_ms), host],
            timeout=max(timeout + 10.0, 25.0),
        )
    except subprocess.TimeoutExpired:
        result["error"] = "traceroute timed out"
        return result
    except OSError as exc:
        result["error"] = f"could not start tracert: {exc}"
        return result

    raw = proc.stdout or ""
    result["raw"] = raw
    if proc.returncode != 0 and not raw:
        result["error"] = f"tracert failed (exit code {proc.returncode})"
        return result

    result["hops"] = parse_tracert_output(raw)
    result["success"] = len(result["hops"]) > 0
    return result


def check_port(host: str, port: int, timeout: float = 5.0) -> dict:
    """TCP port check. Returns {open, latency_ms, error}."""
    result: dict = {"open": False, "latency_ms": None, "error": None}
    try:
        start = __import__("time").time()
        with socket.create_connection((host, port), timeout=timeout):
            elapsed = (__import__("time").time() - start) * 1000.0
            result["open"] = True
            result["latency_ms"] = elapsed
    except OSError as exc:
        result["error"] = str(exc)
    return result


def parse_default_gateway_ipconfig(output: str) -> str | None:
    """Extract the first non-zero IPv4 default gateway from ``ipconfig`` output.

    Handles dual-stack Windows output where an IPv6 link-local gateway appears on
    the ``Default Gateway : ...`` line and the IPv4 gateway appears on an indented
    continuation line immediately below it.
    """
    in_gateway = False
    for raw_line in (output or "").splitlines():
        stripped = raw_line.strip()
        if not stripped:
            in_gateway = False
            continue
        if "default gateway" in raw_line.lower() and ":" in raw_line:
            after_colon = raw_line.split(":", 1)[1]
            m = _IPV4_RE.search(after_colon)
            if m and m.group(1) != "0.0.0.0":
                return m.group(1)
            in_gateway = True
            continue
        if in_gateway:
            if not raw_line[0].isspace() or _IPCONFIG_KEY_RE.match(raw_line):
                in_gateway = False
                continue
            m = _IPV4_RE.search(stripped)
            if m and m.group(1) != "0.0.0.0":
                return m.group(1)
    return None


def parse_default_gateway_route(output: str) -> str | None:
    """Extract the lowest-metric IPv4 default gateway from ``route print 0.0.0.0``."""
    candidates: list[tuple[int, str]] = []
    for line in (output or "").splitlines():
        m = _ROUTE_DEFAULT_RE.match(line)
        if not m:
            continue
        gw = m.group(1)
        if gw == "0.0.0.0":
            continue
        candidates.append((int(m.group(2)), gw))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def parse_default_gateway_netroute_json(output: str) -> str | None:
    """Extract the default IPv4 gateway from PowerShell ``Get-NetRoute | ConvertTo-Json`` output."""
    import json

    raw = (output or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict):
        return None
    hop = str(data.get("NextHop") or "").strip()
    m = _IPV4_RE.fullmatch(hop)
    if not m or hop == "0.0.0.0":
        return None
    return hop


def get_default_gateway() -> str | None:
    """Return the IPv4 default gateway using locale-independent methods first."""
    if not is_windows():
        return None

    route = which("route")
    if route is not None:
        route_out = run_command_output([route, "print", "0.0.0.0"], timeout=10.0)
        gw = parse_default_gateway_route(route_out or "")
        if gw:
            return gw

    ps_exe = which("powershell") or which("pwsh")
    if ps_exe is not None:
        ps_out = run_command_output(
            [
                ps_exe,
                "-NoProfile",
                "-Command",
                "Get-NetRoute -DestinationPrefix '0.0.0.0/0' | "
                "Sort-Object RouteMetric,InterfaceMetric | "
                "Select-Object -First 1 -Property NextHop | ConvertTo-Json -Compress",
            ],
            timeout=10.0,
        )
        gw = parse_default_gateway_netroute_json(ps_out or "")
        if gw:
            return gw

    ipconfig = which("ipconfig")
    if ipconfig is not None:
        output = run_command_output([ipconfig], timeout=10.0)
        gw = parse_default_gateway_ipconfig(output or "")
        if gw:
            return gw
    return None


def is_wlan_location_error(text: str) -> bool:
    """Return True if netsh WLAN failed due to Windows 11 Location permission."""
    low = (text or "").lower()
    return ("location permission" in low) or ("privacy-location" in low)


def get_wifi_info() -> dict:
    """Attempt to retrieve Wi-Fi signal info via netsh on Windows."""
    info: dict = {
        "ssid": None,
        "signal_percent": None,
        "bssid": None,
        "channel": None,
        "available": False,
        "location_permission_required": False,
        "error": None,
    }
    if not is_windows():
        info["error"] = "Wi-Fi info is only available on Windows"
        return info
    netsh = which("netsh")
    if netsh is None:
        info["error"] = "netsh.exe not found on PATH"
        return info
    try:
        proc = run_command([netsh, "wlan", "show", "interfaces"], timeout=10.0)
    except (subprocess.TimeoutExpired, OSError):
        info["error"] = "netsh wlan show interfaces returned no output"
        return info

    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if is_wlan_location_error(combined):
        info["location_permission_required"] = True
        info["error"] = (
            "Windows Location permission is required to read Wi-Fi info "
            "(Settings -> Privacy & security -> Location)."
        )
        return info

    output = proc.stdout or ""
    if proc.returncode != 0 or not output.strip():
        info["error"] = "netsh wlan show interfaces returned no output"
        return info

    ssid_match = re.search(r"^\s*SSID\s*:\s*(.+)", output, re.MULTILINE)
    signal_match = re.search(r"^\s*Signal\s*:\s*(\d+)%", output, re.MULTILINE)
    bssid_match = re.search(r"^\s*BSSID\s*:\s*([0-9a-fA-F:-]+)", output, re.MULTILINE)
    channel_match = re.search(r"^\s*Channel\s*:\s*(\d+)", output, re.MULTILINE)
    if ssid_match:
        info["ssid"] = ssid_match.group(1).strip()
    if signal_match:
        info["signal_percent"] = int(signal_match.group(1))
    if bssid_match:
        info["bssid"] = bssid_match.group(1).strip()
    if channel_match:
        info["channel"] = int(channel_match.group(1))
    info["available"] = info["ssid"] is not None
    if not info["available"]:
        info["error"] = "no active Wi-Fi interface found"
    return info


def resolve_host(host: str, timeout: float = 10.0) -> dict:
    """Resolve DNS using locale-independent socket.getaddrinfo, falling back to nslookup."""
    direct = measure_dns_resolve_time(host, timeout=min(timeout, 4.0))
    if direct["success"]:
        return {
            "success": True,
            "addresses": direct["addresses"],
            "latency_ms": direct["latency_ms"],
            "error": None,
            "raw": "",
        }

    result: dict = {
        "success": False,
        "addresses": [],
        "latency_ms": direct.get("latency_ms"),
        "error": direct.get("error"),
        "raw": "",
    }
    if not is_windows():
        result["error"] = direct.get("error") or "nslookup fallback is Windows-only"
        return result
    nslookup = which("nslookup")
    if nslookup is None:
        return result
    try:
        proc = run_command([nslookup, host], timeout=timeout)
    except subprocess.TimeoutExpired:
        result["error"] = "DNS resolution timed out"
        return result
    except OSError as exc:
        result["error"] = f"could not start nslookup: {exc}"
        return result

    raw = proc.stdout or ""
    result["raw"] = raw
    if proc.returncode == 0:
        addresses = re.findall(r"\b([0-9]{1,3}(?:\.[0-9]{1,3}){3})\b", raw)
        seen = set()
        unique = []
        for addr in addresses:
            if addr not in seen:
                seen.add(addr)
                unique.append(addr)
        result["addresses"] = unique
        result["success"] = len(unique) > 0
        if result["success"]:
            result["error"] = None
    else:
        result["error"] = f"nslookup failed (exit code {proc.returncode})"
    return result


def _format_addr_family(family) -> str:
    if family == socket.AF_INET:
        return "IPv4"
    if family == socket.AF_INET6:
        return "IPv6"
    if family == getattr(psutil, "AF_LINK", -1):
        return "MAC"
    return str(family)


def get_network_interfaces() -> list[dict]:
    """Return network interface information using psutil."""
    interfaces = []
    stats = psutil.net_if_stats()
    addrs = psutil.net_if_addrs()
    counters = psutil.net_io_counters(pernic=True)
    for name, st in stats.items():
        iface = {
            "name": name,
            "isup": st.isup,
            "speed_mbps": st.speed,
            "mtu": st.mtu,
            "addresses": [],
            "bytes_sent": None,
            "bytes_recv": None,
        }
        for addr in addrs.get(name, []):
            iface["addresses"].append({
                "family": _format_addr_family(addr.family),
                "address": addr.address,
                "netmask": addr.netmask,
            })
        if name in counters:
            iface["bytes_sent"] = counters[name].bytes_sent
            iface["bytes_recv"] = counters[name].bytes_recv
        interfaces.append(iface)
    return interfaces


# ---------------------------------------------------------------------- #
# Start-on-boot registry helpers
# ---------------------------------------------------------------------- #

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_REG_NAME = "NetDoctor"


def is_start_on_boot_enabled() -> bool:
    """Check if NetDoctor is registered to start on Windows boot.

    Returns True if a registry value exists under HKCU\\Run.
    """
    if not is_windows():
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, APP_REG_NAME)
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def flush_dns_cache() -> dict:
    """Flush the local Windows DNS resolver cache via `ipconfig /flushdns`."""
    if not is_windows():
        return {"success": False, "message": "DNS flush is implemented for Windows"}
    ipconfig = which("ipconfig")
    if ipconfig is None:
        return {"success": False, "message": "ipconfig.exe not found on PATH"}
    try:
        proc = run_command([ipconfig, "/flushdns"], timeout=10.0)
    except subprocess.TimeoutExpired:
        return {"success": False, "message": "ipconfig /flushdns timed out"}
    except OSError as exc:
        return {"success": False, "message": f"Failed to run ipconfig: {exc}"}

    out = (proc.stdout or proc.stderr or "").strip()
    if proc.returncode == 0:
        return {"success": True, "message": out or "Successfully flushed the DNS Resolver Cache."}
    return {"success": False, "message": out or f"ipconfig /flushdns failed (exit code {proc.returncode})"}


def discover_path_mtu(host: str = "1.1.1.1") -> dict:
    """Probe the largest unfragmented Path MTU to `host` using Windows DF ping."""
    if not is_windows():
        return {"success": False, "mtu": None, "payload": None, "message": "Path MTU probe is implemented for Windows"}
    ping_exe = which("ping")
    if ping_exe is None:
        return {"success": False, "mtu": None, "payload": None, "message": "ping.exe not found on PATH"}

    for payload in (1472, 1464, 1420, 1372, 1252):
        try:
            proc = run_command([ping_exe, "-n", "1", "-f", "-l", str(payload), "-w", "1500", host], timeout=4.0)
        except (subprocess.TimeoutExpired, OSError):
            continue
        out = (proc.stdout or "").lower()
        if proc.returncode == 0 and "fragmented" not in out and "reply from" in out:
            mtu = payload + 28
            return {
                "success": True,
                "mtu": mtu,
                "payload": payload,
                "message": f"Largest unfragmented Path MTU to {host} is {mtu} bytes (payload {payload}).",
            }
    return {
        "success": False,
        "mtu": None,
        "payload": None,
        "message": f"Could not verify unfragmented Path MTU to {host}.",
    }


def set_start_on_boot(enabled: bool) -> bool:
    """Enable or disable NetDoctor starting on Windows boot.

    Uses HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run so no admin
    privileges are required.

    Returns True on success.
    """
    if not is_windows():
        return False
    try:
        exe_path = os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)
        if getattr(sys, "frozen", False):
            # Running from PyInstaller bundle
            exe_path = os.path.abspath(sys.executable)
        else:
            # Running from source - launch via pythonw
            exe_path = f'"{sys.executable}" "{os.path.abspath("main.py")}"'

        if enabled:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, APP_REG_NAME, 0, winreg.REG_SZ, exe_path)
        else:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, APP_REG_NAME)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def flush_dns_cache() -> dict:
    """Flush the local Windows DNS resolver cache via `ipconfig /flushdns`."""
    if not is_windows():
        return {"success": False, "message": "DNS flush is implemented for Windows"}
    ipconfig = which("ipconfig")
    if ipconfig is None:
        return {"success": False, "message": "ipconfig.exe not found on PATH"}
    try:
        proc = run_command([ipconfig, "/flushdns"], timeout=10.0)
    except subprocess.TimeoutExpired:
        return {"success": False, "message": "ipconfig /flushdns timed out"}
    except OSError as exc:
        return {"success": False, "message": f"Failed to run ipconfig: {exc}"}

    out = (proc.stdout or proc.stderr or "").strip()
    if proc.returncode == 0:
        return {"success": True, "message": out or "Successfully flushed the DNS Resolver Cache."}
    return {"success": False, "message": out or f"ipconfig /flushdns failed (exit code {proc.returncode})"}


def discover_path_mtu(host: str = "1.1.1.1") -> dict:
    """Probe the largest unfragmented Path MTU to `host` using Windows DF ping."""
    if not is_windows():
        return {"success": False, "mtu": None, "payload": None, "message": "Path MTU probe is implemented for Windows"}
    ping_exe = which("ping")
    if ping_exe is None:
        return {"success": False, "mtu": None, "payload": None, "message": "ping.exe not found on PATH"}

    for payload in (1472, 1464, 1420, 1372, 1252):
        try:
            proc = run_command([ping_exe, "-n", "1", "-f", "-l", str(payload), "-w", "1500", host], timeout=4.0)
        except (subprocess.TimeoutExpired, OSError):
            continue
        out = (proc.stdout or "").lower()
        if proc.returncode == 0 and "fragmented" not in out and "reply from" in out:
            mtu = payload + 28
            return {
                "success": True,
                "mtu": mtu,
                "payload": payload,
                "message": f"Largest unfragmented Path MTU to {host} is {mtu} bytes (payload {payload}).",
            }
    return {
        "success": False,
        "mtu": None,
        "payload": None,
        "message": f"Could not verify unfragmented Path MTU to {host}.",
    }
