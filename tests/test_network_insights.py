"""Unit tests for network insights service."""

from types import SimpleNamespace
from unittest.mock import patch

import psutil

from app.services.network_insights import (
    assess_activity_readiness,
    check_ipv6_connectivity,
    compute_isp_plan_compliance,
    detect_vpn_and_proxy,
    get_active_app_connections,
    get_local_network_summary,
)


class TestActivityReadiness:
    def test_excellent_connection_all_success(self):
        ratings = assess_activity_readiness(
            download_mbps=150.0,
            upload_mbps=50.0,
            latency_ms=14.0,
            jitter_ms=3.0,
            packet_loss_percent=0.0,
        )
        by_name = {r.activity: r for r in ratings}
        assert by_name["Gaming"].variant == "success"
        assert by_name["4K Streaming"].variant == "success"
        assert by_name["Video Calls"].variant == "success"
        assert by_name["Cloud & Work"].variant == "success"

    def test_missing_metrics_return_unknown(self):
        ratings = assess_activity_readiness(None, None, None, None, None)
        assert all(r.status == "Unknown" and r.variant == "neutral" for r in ratings)

    def test_high_latency_and_slow_speed(self):
        ratings = assess_activity_readiness(
            download_mbps=3.0,
            upload_mbps=0.5,
            latency_ms=160.0,
            jitter_ms=50.0,
            packet_loss_percent=3.0,
        )
        by_name = {r.activity: r for r in ratings}
        assert by_name["Gaming"].variant == "error"
        assert by_name["4K Streaming"].variant == "error"
        assert by_name["Video Calls"].variant == "error"
        assert by_name["Cloud & Work"].variant == "error"


class TestIspPlanCompliance:
    def test_unconfigured_plan(self):
        res = compute_isp_plan_compliance(100.0, 20.0, 0.0, 0.0)
        assert res["configured"] is False
        assert res["summary"] == ""

    def test_configured_plan_percentages(self):
        res = compute_isp_plan_compliance(80.0, 25.0, 100.0, 50.0)
        assert res["configured"] is True
        assert res["download_pct"] == 80.0
        assert res["upload_pct"] == 50.0
        assert "80%" in res["summary"]
        assert "50%" in res["summary"]


class TestLocalNetworkSummaryAndApps:
    @patch("app.services.network_insights.get_default_gateway", return_value="192.168.1.1")
    @patch("app.services.network_insights.get_wifi_info", return_value={"ssid": "HomeWiFi", "signal_percent": 88})
    @patch("app.services.network_insights._detect_local_ip", return_value="192.168.1.50")
    @patch("app.services.network_insights.psutil.net_if_stats")
    @patch("app.services.network_insights.psutil.net_if_addrs")
    def test_local_summary_without_public_ip(self, mock_addrs, mock_stats, _ip, _wifi, _gw):
        import socket

        mock_stats.return_value = {"Wi-Fi": SimpleNamespace(isup=True, speed=866)}
        mock_addrs.return_value = {"Wi-Fi": [SimpleNamespace(family=socket.AF_INET, address="192.168.1.50")]}

        summary = get_local_network_summary(fetch_public_ip=False)
        assert summary["local_ip"] == "192.168.1.50"
        assert summary["active_interface"] == "Wi-Fi"
        assert summary["link_speed_mbps"] == 866
        assert summary["wifi_ssid"] == "HomeWiFi"
        assert summary["wifi_signal_percent"] == 88
        assert summary["gateway"] == "192.168.1.1"
        assert summary["public_ip"] is None

    @patch("app.services.network_insights.psutil.Process")
    @patch("app.services.network_insights.psutil.net_connections")
    def test_active_app_connections_grouped(self, mock_conns, mock_proc):
        mock_proc.return_value.name.return_value = "chrome.exe"
        mock_conns.return_value = [
            SimpleNamespace(pid=123, status=psutil.CONN_ESTABLISHED, raddr=SimpleNamespace(ip="1.1.1.1", port=443)),
            SimpleNamespace(pid=123, status=psutil.CONN_LISTEN, raddr=None),
        ]

        apps = get_active_app_connections()
        assert len(apps) == 1
        assert apps[0]["name"] == "chrome.exe"
        assert apps[0]["established"] == 1
        assert apps[0]["total"] == 2
        assert apps[0]["remote_sample"] == "1.1.1.1:443"


class TestVpnProxyAndIpv6:
    @patch("app.services.network_insights.urllib.request.getproxies", return_value={"http": "http://127.0.0.1:8080"})
    @patch("app.services.network_insights.psutil.net_if_stats")
    def test_detect_vpn_and_proxy(self, mock_stats, _proxies):
        mock_stats.return_value = {
            "Ethernet": SimpleNamespace(isup=True),
            "WireGuard Tunnel": SimpleNamespace(isup=True),
        }
        res = detect_vpn_and_proxy()
        assert res["vpn_active"] is True
        assert "WireGuard Tunnel" in res["vpn_interfaces"]
        assert res["proxy_active"] is True

    @patch("app.services.network_insights.socket.create_connection")
    def test_check_ipv6_connectivity(self, mock_conn):
        mock_conn.return_value.__enter__.return_value = None
        assert check_ipv6_connectivity() is True
        mock_conn.side_effect = OSError("no ipv6")
        assert check_ipv6_connectivity() is False
