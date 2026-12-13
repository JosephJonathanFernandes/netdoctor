"""Network diagnostics service for NetDoctor.

Runs real checks using Windows system commands (ipconfig, ping, nslookup, tracert)
and the standard library. Every finding is labelled as an observation or a
possible cause -- the engine never automatically blames the ISP from a single
failed ping.
"""

from __future__ import annotations

import socket

from app.config import DIAGNOSTIC_HOSTS, DNS_HOSTS
from app.exceptions import DiagnosticError
from app.services.network_insights import check_ipv6_connectivity, detect_vpn_and_proxy
from app.utils.logging import get_logger
from app.utils.platform_info import (
    check_port,
    discover_path_mtu,
    get_default_gateway,
    get_network_interfaces,
    get_wifi_info,
    measure_dns_resolve_time,
    measure_tcp_latency,
    ping_host,
    resolve_host,
    traceroute_host,
)

logger = get_logger(__name__)


def localize_slow_internet(
    wifi_info: dict | None,
    gateway: str | None,
    gateway_ping: dict | None,
    dns_result: dict | None,
    internet_ping: dict | None,
) -> dict:
    """Evaluate 4 network layers (Wi-Fi/Link -> Gateway -> DNS -> Internet) and pinpoint the fault."""
    wifi_info = wifi_info or {}
    dns_result = dns_result or {}
    internet_ping = internet_ping or {}

    # Layer 1: Wi-Fi / Local Link
    sig = wifi_info.get("signal_percent")
    ssid = wifi_info.get("ssid")
    if wifi_info.get("available"):
        if sig is not None and sig < 40:
            wifi_layer = {"id": "wifi", "label": "Wi-Fi / Link", "status": "fail", "detail": f"{ssid or 'Wi-Fi'} weak ({sig}%)"}
        elif sig is not None and sig < 55:
            wifi_layer = {"id": "wifi", "label": "Wi-Fi / Link", "status": "warn", "detail": f"{ssid or 'Wi-Fi'} fair ({sig}%)"}
        else:
            detail = f"{ssid or 'Wi-Fi'} ({sig}%)" if sig is not None else str(ssid or "Connected")
            wifi_layer = {"id": "wifi", "label": "Wi-Fi / Link", "status": "pass", "detail": detail}
    elif wifi_info.get("location_permission_required"):
        wifi_layer = {"id": "wifi", "label": "Wi-Fi / Link", "status": "warn", "detail": "Location permission off"}
    else:
        wifi_layer = {"id": "wifi", "label": "Wi-Fi / Link", "status": "pass", "detail": "Wired / active link"}

    # Layer 2: Default Gateway
    if not gateway:
        gw_layer = {"id": "gateway", "label": "Gateway", "status": "fail", "detail": "No gateway detected"}
    elif not gateway_ping or not gateway_ping.get("success"):
        gw_layer = {"id": "gateway", "label": "Gateway", "status": "fail", "detail": f"{gateway} unreachable"}
    else:
        gw_avg = float(gateway_ping.get("avg_ms") or 0.0)
        gw_loss = float(gateway_ping.get("packet_loss_percent") or 0.0)
        if gw_loss > 0 or gw_avg > 20.0:
            gw_layer = {"id": "gateway", "label": "Gateway", "status": "warn", "detail": f"{gw_avg:.1f} ms ({gw_loss:.0f}% loss)"}
        else:
            gw_layer = {"id": "gateway", "label": "Gateway", "status": "pass", "detail": f"{gw_avg:.1f} ms"}

    # Layer 3: DNS Resolution
    if not dns_result.get("success"):
        dns_layer = {"id": "dns", "label": "DNS", "status": "fail", "detail": "Resolution failed"}
    else:
        dns_ms = dns_result.get("latency_ms")
        if dns_ms is not None and float(dns_ms) > 120.0:
            dns_layer = {"id": "dns", "label": "DNS", "status": "warn", "detail": f"Slow ({float(dns_ms):.0f} ms)"}
        else:
            detail = f"{float(dns_ms):.0f} ms" if dns_ms is not None else "Resolved"
            dns_layer = {"id": "dns", "label": "DNS", "status": "pass", "detail": detail}

    # Layer 4: Internet Latency
    if not internet_ping.get("success"):
        inet_layer = {"id": "internet", "label": "Internet", "status": "fail", "detail": "Unreachable"}
    else:
        inet_avg = float(internet_ping.get("avg_ms") or 0.0)
        inet_jit = float(internet_ping.get("jitter_ms") or 0.0)
        inet_loss = float(internet_ping.get("packet_loss_percent") or 0.0)
        if inet_loss > 2.0 or inet_avg > 100.0 or inet_jit > 30.0:
            inet_layer = {"id": "internet", "label": "Internet", "status": "warn", "detail": f"{inet_avg:.0f} ms (jit {inet_jit:.0f} ms)"}
        else:
            inet_layer = {"id": "internet", "label": "Internet", "status": "pass", "detail": f"{inet_avg:.0f} ms"}

    layers = [wifi_layer, gw_layer, dns_layer, inet_layer]

    # Pinpoint root cause from earliest failing / degraded layer
    if wifi_layer["status"] == "fail":
        fault_layer = "wifi"
        severity = "fail"
        verdict = f"Fault localized to Wi-Fi: {wifi_layer['detail']} — move closer to the router or switch to 5 GHz / Ethernet."
    elif gw_layer["status"] == "fail":
        fault_layer = "gateway"
        severity = "fail"
        verdict = f"Fault localized to Local Gateway: {gw_layer['detail']} — check router power, Wi-Fi association, or LAN cable."
    elif inet_layer["status"] == "fail":
        fault_layer = "internet"
        severity = "fail"
        verdict = "Router is reachable, but upstream Internet failed — check modem sync or ISP outage."
    elif dns_layer["status"] == "fail":
        fault_layer = "dns"
        severity = "fail"
        verdict = "Internet IP connectivity works, but DNS lookup failed — switch to Cloudflare (1.1.1.1) or Google (8.8.8.8) DNS."
    elif wifi_layer["status"] == "warn" and not wifi_info.get("location_permission_required"):
        fault_layer = "wifi"
        severity = "warn"
        verdict = f"Likely bottleneck at Wi-Fi: {wifi_layer['detail']} — weaker wireless signal can reduce speed and raise jitter."
    elif gw_layer["status"] == "warn":
        fault_layer = "gateway"
        severity = "warn"
        verdict = f"Likely bottleneck on local network: Gateway latency/loss elevated ({gw_layer['detail']})."
    elif dns_layer["status"] == "warn":
        fault_layer = "dns"
        severity = "warn"
        verdict = f"Likely bottleneck at DNS: lookup took {dns_layer['detail']} — run DNS Benchmark for a faster resolver."
    elif inet_layer["status"] == "warn":
        fault_layer = "internet"
        severity = "warn"
        verdict = f"Local link and router look healthy; high latency or jitter is upstream ({inet_layer['detail']})."
    elif wifi_info.get("location_permission_required"):
        fault_layer = "healthy"
        severity = "pass"
        verdict = "Gateway, DNS, and Internet are healthy (Wi-Fi details hidden while Windows Location is off)."
    else:
        fault_layer = "healthy"
        severity = "pass"
        verdict = "All 4 layers (Wi-Fi/Link, Gateway, DNS, and Internet) look healthy."

    return {
        "fault_layer": fault_layer,
        "severity": severity,
        "verdict": verdict,
        "layers": layers,
    }


class DiagnosticsService:
    def __init__(self, timeout: float = 8.0):
        self.timeout = timeout

    def run_layered_diagnosis(self) -> dict:
        """Run the fast 4-layer fault localization pipeline."""
        wifi = get_wifi_info()
        gateway = get_default_gateway()
        gw_ping = ping_host(gateway, count=3, timeout=2.0) if gateway else None
        dns_res = measure_dns_resolve_time(DNS_HOSTS[0], timeout=min(self.timeout, 4.0))
        inet_res = measure_tcp_latency(DIAGNOSTIC_HOSTS[0], port=443, count=4, timeout=3.0)
        if not inet_res["success"]:
            inet_res = ping_host(DIAGNOSTIC_HOSTS[0], count=4, timeout=2.0)
        return localize_slow_internet(wifi, gateway, gw_ping, dns_res, inet_res)

    def run_full_diagnostics(self) -> dict:
        logger.info("Starting full diagnostics suite")
        findings = []
        try:
            base_ping = ping_host(DIAGNOSTIC_HOSTS[0], count=8, timeout=3.0)
            findings.append(self._check_internet_reachability())
            findings.append(self._check_default_gateway())
            findings.append(self._check_dns_resolution())
            findings.append(self._check_latency(base_ping))
            findings.append(self._check_jitter(base_ping))
            findings.append(self._check_packet_loss(base_ping))
            findings.append(self._check_traceroute())
            findings.append(self._check_port_443())
            findings.append(self._check_network_interfaces())
            findings.append(self._check_wifi())
            findings.append(self._check_vpn_and_ipv6())
            findings.append(self._check_path_mtu())
            layered = self.run_layered_diagnosis()
        except Exception as exc:
            logger.exception("Diagnostics suite failed unexpectedly")
            raise DiagnosticError(f"Diagnostics failed: {exc}") from exc

        summary = self._summarize(findings)
        logger.info("Diagnostics complete: %d checks", len(findings))
        return {"findings": findings, "summary": summary, "layered": layered}

    # -- checks -- #
    def _check_internet_reachability(self) -> dict:
        observations = []
        possible_causes = []
        ok = False
        for host, port in [("1.1.1.1", 443), ("8.8.8.8", 443)]:
            try:
                with socket.create_connection((host, port), timeout=self.timeout):
                    ok = True
                    observations.append(f"Reachable {host}:{port}")
                    break
            except OSError:
                observations.append(f"Could not connect to {host}:{port}")
        if not ok:
            possible_causes.append(
                "No external connectivity. Possible causes: router offline, "
                "ISP outage, or a firewall blocking outbound TCP/443."
            )
        else:
            observations.append("External internet connectivity appears to be working.")
        return {
            "category": "connectivity",
            "title": "Internet reachability",
            "status": "pass" if ok else "fail",
            "observations": observations,
            "possible_causes": possible_causes,
        }

    def _check_default_gateway(self) -> dict:
        observations = []
        possible_causes = []
        gateway = get_default_gateway()
        status = "fail"
        if gateway is None:
            observations.append("Default gateway could not be discovered via ipconfig.")
            possible_causes.append(
                "No active network interface, or ipconfig output could not be parsed."
            )
        else:
            observations.append(f"Default gateway: {gateway}")
            ping = ping_host(gateway, count=3, timeout=3.0)
            if ping["success"]:
                status = "pass"
                observations.append(
                    f"Default gateway is reachable (avg {ping['avg_ms']:.1f} ms)."
                )
            else:
                observations.append("Default gateway is not responding to ping.")
                possible_causes.append(
                    "Local network issue: bad cable, weak Wi-Fi, or router "
                    "not responding to ICMP."
                )
        return {
            "category": "gateway",
            "title": "Default gateway",
            "status": status,
            "observations": observations,
            "possible_causes": possible_causes,
            "gateway": gateway,
        }

    def _check_dns_resolution(self) -> dict:
        observations = []
        possible_causes = []
        resolved_any = False
        for host in DNS_HOSTS:
            result = resolve_host(host, timeout=self.timeout)
            if result["success"]:
                resolved_any = True
                addrs = ", ".join(result["addresses"][:3]) or "n/a"
                observations.append(f"Resolved {host} -> {addrs}")
            else:
                observations.append(f"DNS resolution failed for {host}.")
                possible_causes.append(
                    f"The configured DNS server could not resolve {host}. "
                    "Possible causes: misconfigured DNS, DNS server offline, "
                    "or network blocking DNS queries."
                )
        status = "pass" if resolved_any else "fail"
        if resolved_any:
            observations.append("DNS resolution is working for at least one host.")
        return {
            "category": "dns",
            "title": "DNS resolution",
            "status": status,
            "observations": observations,
            "possible_causes": possible_causes,
        }

    def _check_latency(self, ping_res: dict | None = None) -> dict:
        ping = ping_res if ping_res is not None else ping_host(DIAGNOSTIC_HOSTS[0], count=4, timeout=5.0)
        observations = []
        possible_causes = []
        if ping["success"]:
            status = "pass"
            observations.append(
                f"Latency to {DIAGNOSTIC_HOSTS[0]}: avg {ping['avg_ms']:.1f} ms "
                f"(min {ping['min_ms']:.1f}, max {ping['max_ms']:.1f})."
            )
            if ping["max_ms"] and ping["min_ms"] and (ping["max_ms"] - ping["min_ms"]) > 50:
                possible_causes.append(
                    "Latency varies considerably during this test, which can "
                    "indicate congestion or an unstable connection."
                )
        else:
            status = "fail"
            observations.append(f"Could not measure latency to {DIAGNOSTIC_HOSTS[0]}.")
            possible_causes.append(
                "No reply from the diagnostic host. This may be ICMP being "
                "blocked rather than an actual connectivity problem."
            )
        return {
            "category": "latency",
            "title": "Latency",
            "status": status,
            "observations": observations,
            "possible_causes": possible_causes,
            "avg_ms": ping.get("avg_ms"),
        }

    def _check_jitter(self, ping_res: dict | None = None) -> dict:
        ping = ping_res if ping_res is not None else ping_host(DIAGNOSTIC_HOSTS[0], count=10, timeout=5.0)
        observations = []
        possible_causes = []
        if ping["success"] and ping.get("jitter_ms") is not None:
            status = "pass"
            jitter = ping["jitter_ms"]
            observations.append(
                f"Jitter estimate over {ping['packets_received']} replies: "
                f"{jitter:.1f} ms."
            )
            if jitter > 30:
                status = "warn"
                possible_causes.append(
                    "Elevated jitter can cause stutter in voice/video calls. "
                    "Repeat the test and compare idle versus loaded latency."
                )
        else:
            status = "fail"
            observations.append("Could not estimate jitter (no successful replies).")
        return {
            "category": "jitter",
            "title": "Jitter",
            "status": status,
            "observations": observations,
            "possible_causes": possible_causes,
            "jitter_ms": ping.get("jitter_ms"),
        }

    def _check_packet_loss(self, ping_res: dict | None = None) -> dict:
        ping = ping_res if ping_res is not None else ping_host(DIAGNOSTIC_HOSTS[0], count=10, timeout=5.0)
        observations = []
        possible_causes = []
        if ping["success"]:
            loss = ping.get("packet_loss_percent") or 0.0
            observations.append(
                f"Packet-loss estimate to {DIAGNOSTIC_HOSTS[0]}: {loss:.1f}% "
                f"({ping['packets_received']} of {ping['packets_sent']} replies)."
            )
            if loss > 0:
                possible_causes.append(
                    "Packet loss detected. Check Wi-Fi signal strength, "
                    "cables, and the router; then repeat the measurement."
                )
        else:
            observations.append(
                f"Could not estimate packet loss to {DIAGNOSTIC_HOSTS[0]} "
                "(no replies). ICMP may be blocked."
            )
            loss = None
        return {
            "category": "packet_loss",
            "title": "Packet loss (ICMP estimate)",
            "status": "pass" if ping["success"] else "fail",
            "observations": observations,
            "possible_causes": possible_causes,
            "packet_loss_percent": loss,
            "note": (
                "ICMP-based estimate toward 1.1.1.1; not a measurement toward "
                "the speed-test server."
            ),
        }

    def _check_traceroute(self) -> dict:
        observations = []
        possible_causes = []
        trace = traceroute_host(DIAGNOSTIC_HOSTS[0], max_hops=15, timeout=15.0)
        if trace["success"]:
            hops = trace["hops"]
            observations.append(
                f"Traceroute to {DIAGNOSTIC_HOSTS[0]}: {len(hops)} hop(s) traced."
            )
            for hop in hops[:5]:
                rtts = hop["rtt_ms"]
                rtt_str = ", ".join(f"{r:.1f}ms" for r in rtts) if rtts else "*"
                observations.append(
                    f"  Hop {hop['hop']}: {rtt_str} ({hop['host'] or hop['ip'] or 'n/a'})"
                )
            for hop in hops:
                if hop["rtt_ms"] and max(hop["rtt_ms"]) > 100:
                    possible_causes.append(
                        f"Elevated latency at hop {hop['hop']} "
                        f"({max(hop['rtt_ms']):.0f} ms)."
                    )
                    break
            status = "pass"
        else:
            status = "fail"
            observations.append(f"Could not trace route to {DIAGNOSTIC_HOSTS[0]}.")
            possible_causes.append(
                "ICMP traceroute may be blocked by a firewall along the path."
            )
        return {
            "category": "traceroute",
            "title": "Traceroute",
            "status": status,
            "observations": observations,
            "possible_causes": possible_causes,
        }

    def _check_port_443(self) -> dict:
        observations = []
        possible_causes = []
        check = check_port("1.1.1.1", 443, timeout=self.timeout)
        if check["open"]:
            status = "pass"
            observations.append(
                f"HTTPS port (443) on 1.1.1.1 is open "
                f"({check['latency_ms']:.0f} ms)."
            )
        else:
            status = "fail"
            observations.append("HTTPS port (443) on 1.1.1.1 is not reachable.")
            possible_causes.append(
                "Outbound TCP/443 may be blocked by a firewall or security software."
            )
        return {
            "category": "port_443",
            "title": "HTTPS port (443)",
            "status": status,
            "observations": observations,
            "possible_causes": possible_causes,
        }

    def _check_network_interfaces(self) -> dict:
        observations = []
        try:
            interfaces = get_network_interfaces()
            count = 0
            for iface in interfaces:
                count += 1
                state = "up" if iface["isup"] else "down"
                speed = f"{iface['speed_mbps']} Mbps" if iface["speed_mbps"] else "unknown"
                observations.append(
                    f"Interface '{iface['name']}': {state}, speed {speed}, MTU {iface['mtu']}"
                )
                for addr in iface["addresses"][:2]:
                    observations.append(f"  {addr['family']}: {addr['address']}")
            if count == 0:
                observations.append("No network interfaces found.")
        except Exception as exc:
            logger.exception("Failed to enumerate network interfaces")
            observations.append(f"Could not enumerate interfaces: {exc}")
        return {
            "category": "interfaces",
            "title": "Network interfaces",
            "status": "pass" if observations else "fail",
            "observations": observations,
            "possible_causes": [],
        }

    def _check_wifi(self) -> dict:
        observations = []
        possible_causes = []
        info = get_wifi_info()
        if not info["available"]:
            observations.append(info.get("error") or "Wi-Fi information unavailable.")
            if info.get("location_permission_required"):
                status = "warn"
                possible_causes.append(
                    "Windows 11 restricts Wi-Fi SSID/signal details unless Location "
                    "Services are enabled (Settings -> Privacy & security -> Location) "
                    "or the app runs as Administrator."
                )
            else:
                observations.append(
                    "Wi-Fi signal information is unavailable for this network interface."
                )
                possible_causes.append(
                    "The active interface may be wired Ethernet, or the Wi-Fi "
                    "adapter does not expose signal info through netsh."
                )
                status = "fail"
        else:
            status = "pass"
            observations.append(f"Wi-Fi SSID: {info['ssid']}")
            if info.get("signal_percent") is not None:
                observations.append(f"Signal strength: {info['signal_percent']}%")
                if info["signal_percent"] < 40:
                    possible_causes.append(
                        "Weak Wi-Fi signal. Move closer to the router or "
                        "investigate interference."
                    )
            if info.get("bssid"):
                observations.append(f"BSSID: {info['bssid']}")
            if info.get("channel"):
                observations.append(f"Channel: {info['channel']}")
        return {
            "category": "wifi",
            "title": "Wi-Fi connection",
            "status": status,
            "observations": observations,
            "possible_causes": possible_causes,
        }

    def _check_vpn_and_ipv6(self) -> dict:
        observations = []
        possible_causes = []
        status = "pass"

        vp = detect_vpn_and_proxy()
        if vp["vpn_active"]:
            status = "warn"
            observations.append(f"Active VPN adapter(s): {', '.join(vp['vpn_interfaces'])}")
            possible_causes.append("An active VPN tunnel can increase latency and reduce measured speed-test throughput.")
        else:
            observations.append("No active VPN tunnel detected.")

        if vp["proxy_active"]:
            status = "warn"
            observations.append(f"System proxy configured: {', '.join(vp['proxies'].keys())}")
            possible_causes.append("A system proxy may route traffic indirectly.")

        ipv6_ok = check_ipv6_connectivity(timeout=2.0)
        observations.append("IPv6 internet connectivity: reachable" if ipv6_ok else "IPv6 internet connectivity: not detected (IPv4 only)")

        return {
            "category": "vpn_ipv6",
            "title": "VPN, proxy & IPv6 dual-stack",
            "status": status,
            "observations": observations,
            "possible_causes": possible_causes,
        }

    def _check_path_mtu(self) -> dict:
        mtu_res = discover_path_mtu("1.1.1.1")
        observations = [mtu_res.get("message") or "Path MTU check completed."]
        possible_causes = []
        mtu = mtu_res.get("mtu")
        if mtu is None:
            status = "warn"
            possible_causes.append("ICMP fragmentation probe was blocked or timed out.")
        elif mtu >= 1492:
            status = "pass"
        else:
            status = "warn"
            possible_causes.append(
                f"Lower Path MTU ({mtu} bytes) may indicate VPN tunnel overhead or PPPoE fragmentation."
            )
        return {
            "category": "mtu",
            "title": "Path MTU",
            "status": status,
            "observations": observations,
            "possible_causes": possible_causes,
        }

    def _summarize(self, findings: list[dict]) -> str:
        failed = [f for f in findings if f["status"] == "fail"]
        warned = [f for f in findings if f["status"] == "warn"]
        if not failed and not warned:
            return ("No obvious problems detected. All checks passed. "
                    "Performance may still vary with server and load.")
        parts = []
        if failed:
            parts.append(f"Checks needing attention: {', '.join(f['title'] for f in failed)}.")
        if warned:
            parts.append(f"Advisory: {', '.join(f['title'] for f in warned)}.")
        parts.append(
            "These are observations, not a definitive ISP diagnosis. A single "
            "failed endpoint does not prove the ISP is at fault."
        )
        return " ".join(parts)
