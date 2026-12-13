"""Diagnostics & fault-localization tests (no live network)."""

from unittest.mock import patch

from app.services.diagnostics import DiagnosticsService, localize_slow_internet


def test_localize_gateway_down_reports_plain_language_gateway_fault():
    res = localize_slow_internet(
        wifi_info={"available": True, "ssid": "HomeWiFi", "signal_percent": 85},
        gateway="192.168.1.1",
        gateway_ping={"success": False, "packet_loss_percent": 100.0},
        dns_result={"success": False, "latency_ms": None},
        internet_ping={"success": False, "packet_loss_percent": 100.0},
    )
    assert res["fault_layer"] == "gateway"
    assert res["severity"] == "fail"
    assert "Gateway" in res["verdict"]
    assert "unreachable" in res["verdict"]


def test_localize_dns_fail_when_gateway_and_internet_ip_ok():
    res = localize_slow_internet(
        wifi_info={"available": True, "ssid": "HomeWiFi", "signal_percent": 82},
        gateway="192.168.1.1",
        gateway_ping={"success": True, "avg_ms": 2.5, "packet_loss_percent": 0.0},
        dns_result={"success": False, "latency_ms": None, "error": "DNS failed"},
        internet_ping={"success": True, "avg_ms": 24.0, "jitter_ms": 2.0, "packet_loss_percent": 0.0},
    )
    assert res["fault_layer"] == "dns"
    assert res["severity"] == "fail"
    assert "DNS" in res["verdict"]
    assert "1.1.1.1" in res["verdict"]


def test_localize_high_latency_upstream_when_local_healthy():
    res = localize_slow_internet(
        wifi_info={"available": True, "ssid": "HomeWiFi", "signal_percent": 90},
        gateway="192.168.1.1",
        gateway_ping={"success": True, "avg_ms": 2.0, "packet_loss_percent": 0.0},
        dns_result={"success": True, "latency_ms": 18.0, "addresses": ["1.1.1.1"]},
        internet_ping={"success": True, "avg_ms": 185.0, "jitter_ms": 42.0, "packet_loss_percent": 0.0},
    )
    assert res["fault_layer"] == "internet"
    assert res["severity"] == "warn"
    assert "upstream" in res["verdict"].lower()


def test_localize_weak_wifi_signal():
    res = localize_slow_internet(
        wifi_info={"available": True, "ssid": "FarRouter", "signal_percent": 25},
        gateway="192.168.1.1",
        gateway_ping={"success": True, "avg_ms": 8.0, "packet_loss_percent": 0.0},
        dns_result={"success": True, "latency_ms": 30.0, "addresses": ["1.1.1.1"]},
        internet_ping={"success": True, "avg_ms": 35.0, "jitter_ms": 4.0, "packet_loss_percent": 0.0},
    )
    assert res["fault_layer"] == "wifi"
    assert res["severity"] == "fail"
    assert "Wi-Fi" in res["verdict"]


def test_localize_all_healthy():
    res = localize_slow_internet(
        wifi_info={"available": False, "location_permission_required": False},
        gateway="10.0.0.1",
        gateway_ping={"success": True, "avg_ms": 1.8, "packet_loss_percent": 0.0},
        dns_result={"success": True, "latency_ms": 15.0, "addresses": ["1.1.1.1"]},
        internet_ping={"success": True, "avg_ms": 22.0, "jitter_ms": 2.5, "packet_loss_percent": 0.0},
    )
    assert res["fault_layer"] == "healthy"
    assert res["severity"] == "pass"
    assert "healthy" in res["verdict"].lower()


@patch("app.services.diagnostics.measure_tcp_latency")
@patch("app.services.diagnostics.measure_dns_resolve_time")
@patch("app.services.diagnostics.ping_host")
@patch("app.services.diagnostics.get_default_gateway", return_value="192.168.1.1")
@patch("app.services.diagnostics.get_wifi_info", return_value={"available": True, "ssid": "LabNet", "signal_percent": 88})
def test_service_run_layered_diagnosis_gateway_down(mock_wifi, mock_gw, mock_ping, mock_dns, mock_tcp):
    mock_ping.return_value = {"success": False, "packet_loss_percent": 100.0}
    mock_dns.return_value = {"success": False, "latency_ms": None}
    mock_tcp.return_value = {"success": False, "packet_loss_percent": 100.0}

    res = DiagnosticsService().run_layered_diagnosis()
    assert res["fault_layer"] == "gateway"
    assert res["severity"] == "fail"
    assert len(res["layers"]) == 4
