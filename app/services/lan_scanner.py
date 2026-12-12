"""Built-in LAN device discovery using ARP table parsing and parallel UDP nudging."""

from __future__ import annotations

import ipaddress
import re
import socket
from concurrent.futures import ThreadPoolExecutor

from app.services.network_insights import get_local_network_summary
from app.utils.platform_info import is_windows, run_command_output, which

# Common 3-byte IEEE OUI prefixes (uppercase hyphen-separated) -> vendor names
OUI_VENDORS: dict[str, str] = {
    "00-0C-29": "VMware",
    "00-50-56": "VMware",
    "00-15-5D": "Microsoft Hyper-V",
    "08-00-27": "VirtualBox",
    "00-1A-11": "Google",
    "3C-5A-B4": "Google",
    "54-60-09": "Google",
    "F4-F5-D8": "Google",
    "00-17-88": "Philips Hue",
    "B8-27-EB": "Raspberry Pi",
    "DC-A6-32": "Raspberry Pi",
    "E4-5F-01": "Raspberry Pi",
    "28-CD-C1": "Raspberry Pi",
    "24-0A-C4": "Espressif",
    "30-AE-A4": "Espressif",
    "A4-CF-12": "Espressif",
    "EC-FA-BC": "Espressif",
    "00-03-93": "Apple",
    "28-CF-DA": "Apple",
    "3C-15-C2": "Apple",
    "A4-83-E7": "Apple",
    "F0-18-98": "Apple",
    "00-16-6F": "Intel",
    "00-1E-64": "Intel",
    "3C-97-0E": "Wistron / Intel",
    "8C-8D-28": "Intel",
    "A4-C3-F0": "Intel",
    "D4-3D-7E": "Intel",
    "00-1B-63": "Apple",
    "00-14-22": "Dell",
    "18-03-73": "Dell",
    "F8-BC-12": "Dell",
    "3C-D9-2B": "HP",
    "94-57-A5": "HP",
    "00-21-5A": "HP",
    "28-D2-44": "Lenovo",
    "54-EE-75": "Lenovo",
    "98-FA-9B": "Lenovo",
    "00-E0-4C": "Realtek",
    "52-54-00": "QEMU / KVM",
    "00-1D-0F": "TP-Link",
    "50-C7-BF": "TP-Link",
    "B0-BE-76": "TP-Link",
    "E8-48-B8": "TP-Link",
    "00-09-5B": "Netgear",
    "28-C6-8E": "Netgear",
    "9C-3D-CF": "Netgear",
    "04-18-D6": "Ubiquiti",
    "24-A4-3C": "Ubiquiti",
    "78-8A-20": "Ubiquiti",
    "F0-9F-C2": "Ubiquiti",
    "04-D4-C4": "ASUS",
    "1C-87-2C": "ASUS",
    "AC-9E-17": "ASUS",
    "00-1A-2B": "Cisco",
    "00-1E-13": "Cisco",
    "00-1F-9E": "Cisco",
    "00-13-77": "Samsung",
    "34-23-BA": "Samsung",
    "8C-77-12": "Samsung",
    "FC-A1-3E": "Samsung",
    "44-65-0D": "Amazon",
    "74-C2-46": "Amazon",
    "F0-27-2D": "Amazon",
    "00-1D-D8": "Microsoft",
    "7C-1E-52": "Microsoft",
    "C8-3F-26": "Microsoft",
    "00-04-1F": "Sony",
    "28-0D-FC": "Sony",
    "00-1B-EA": "Nintendo",
    "98-B6-E9": "Nintendo",
    "00-0E-58": "Sonos",
    "5C-AA-FD": "Sonos",
    "B8-3E-59": "Roku",
    "D8-31-34": "Roku",
    "28-6C-07": "Xiaomi",
    "64-CC-2E": "Xiaomi",
}

_ARP_LINE_RE = re.compile(
    r"^\s*([0-9]{1,3}(?:\.[0-9]{1,3}){3})\s+([0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5})\s+(\S+)",
)


def lookup_vendor(mac: str | None) -> str:
    """Return a best-effort vendor name from a MAC address OUI prefix."""
    if not mac:
        return "Unknown"
    norm = mac.strip().upper().replace(":", "-")
    prefix = norm[:8]
    return OUI_VENDORS.get(prefix, "Unknown")


def _is_usable_lan_ip(ip_str: str, mac_str: str) -> bool:
    if mac_str.lower().replace(":", "-") == "ff-ff-ff-ff-ff-ff":
        return False
    try:
        ip_obj = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return False
    if ip_obj.is_multicast or ip_obj.is_unspecified or ip_obj.is_loopback:
        return False
    if ip_str.endswith(".255") or ip_str == "255.255.255.255":
        return False
    return True


def parse_arp_table(raw_output: str) -> list[dict]:
    """Parse Windows `arp -a` output into unique usable IPv4/MAC entries."""
    seen_ips: set[str] = set()
    devices: list[dict] = []
    for line in raw_output.splitlines():
        match = _ARP_LINE_RE.match(line)
        if not match:
            continue
        ip_str, mac_str, entry_type = match.group(1), match.group(2), match.group(3)
        norm_mac = mac_str.lower().replace(":", "-")
        if not _is_usable_lan_ip(ip_str, norm_mac) or ip_str in seen_ips:
            continue
        seen_ips.add(ip_str)
        devices.append({
            "ip": ip_str,
            "mac": norm_mac,
            "entry_type": entry_type.lower(),
        })
    return devices


def _nudge_ip(ip_str: str) -> None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.05)
            sock.sendto(b"", (ip_str, 9))
    except OSError:
        pass


def _resolve_hostname(ip_str: str) -> str:
    try:
        host, _, _ = socket.gethostbyaddr(ip_str)
        return host
    except OSError:
        return ""


def scan_lan_devices(quick: bool = False) -> list[dict]:
    """Discover devices on the local LAN using ARP + parallel hostname lookup."""
    summary = get_local_network_summary(fetch_public_ip=False)
    local_ip = summary.get("local_ip")
    gateway = summary.get("gateway")

    if not quick and local_ip:
        try:
            net = ipaddress.IPv4Network(f"{local_ip}/24", strict=False)
            targets = [str(host) for host in net.hosts() if str(host) != local_ip]
            with ThreadPoolExecutor(max_workers=48) as pool:
                list(pool.map(_nudge_ip, targets))
        except ValueError:
            pass

    parsed: list[dict] = []
    if is_windows():
        arp_exe = which("arp")
        if arp_exe:
            raw = run_command_output([arp_exe, "-a"], timeout=8.0) or ""
            parsed = parse_arp_table(raw)

    by_ip: dict[str, dict] = {d["ip"]: d for d in parsed}
    if local_ip and local_ip not in by_ip:
        by_ip[local_ip] = {"ip": local_ip, "mac": "—", "entry_type": "local"}

    ips = list(by_ip.keys())
    hostnames: dict[str, str] = {}
    if ips:
        with ThreadPoolExecutor(max_workers=min(len(ips), 16)) as pool:
            for ip_addr, name in zip(ips, pool.map(_resolve_hostname, ips), strict=True):
                hostnames[ip_addr] = name

    results: list[dict] = []
    for ip_addr, entry in by_ip.items():
        mac = entry.get("mac") or "—"
        if ip_addr == gateway:
            role = "Router / Gateway"
        elif ip_addr == local_ip:
            role = "This PC"
        else:
            role = "Device"

        hostname = hostnames.get(ip_addr) or (socket.gethostname() if ip_addr == local_ip else "")
        results.append({
            "ip": ip_addr,
            "mac": mac,
            "hostname": hostname or "—",
            "vendor": "Local Host" if ip_addr == local_ip and mac == "—" else lookup_vendor(mac),
            "role": role,
        })

    def _sort_key(item: dict) -> tuple[int, int]:
        role_rank = {"Router / Gateway": 0, "This PC": 1}.get(item["role"], 2)
        try:
            ip_int = int(ipaddress.IPv4Address(item["ip"]))
        except ValueError:
            ip_int = 0
        return (role_rank, ip_int)

    results.sort(key=_sort_key)
    return results


def build_wol_packet(mac: str) -> bytes:
    """Build a 102-byte Wake-on-LAN magic packet for the given MAC address."""
    clean = re.sub(r"[:-]", "", (mac or "").strip())
    if len(clean) != 12 or not re.fullmatch(r"[0-9a-fA-F]{12}", clean):
        raise ValueError(f"Invalid MAC address: {mac!r}")
    return b"\xff" * 6 + bytes.fromhex(clean) * 16


def send_wake_on_lan(
    mac: str,
    broadcast_ip: str = "255.255.255.255",
    port: int = 9,
) -> dict:
    """Broadcast a Wake-on-LAN magic packet over UDP."""
    try:
        packet = build_wol_packet(mac)
    except ValueError as exc:
        return {"success": False, "message": str(exc)}

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.sendto(packet, (broadcast_ip, port))
        return {"success": True, "message": f"Wake-on-LAN magic packet sent to {mac}"}
    except OSError as exc:
        return {"success": False, "message": f"Failed to send Wake-on-LAN packet: {exc}"}
