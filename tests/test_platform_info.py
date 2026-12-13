"""Unit tests for platform_info defensive parsing (no real network)."""

from unittest.mock import MagicMock, patch

import subprocess

from app.utils.platform_info import (
    get_wifi_info,
    measure_dns_resolve_time,
    measure_tcp_latency,
    parse_default_gateway_ipconfig,
    parse_default_gateway_netroute_json,
    parse_default_gateway_route,
    parse_tracert_output,
    ping_host,
    resolve_host,
)


class TestPingHost:
    def test_successful_ping_parse(self):
        fake_output = (
            "Pinging 1.1.1.1 with 32 bytes of data:\r\n"
            "Reply from 1.1.1.1: bytes=32 time=12ms TTL=56\r\n"
            "Reply from 1.1.1.1: bytes=32 time=15ms TTL=56\r\n"
            "Reply from 1.1.1.1: bytes=32 time=11ms TTL=56\r\n"
            "Reply from 1.1.1.1: bytes=32 time=14ms TTL=56\r\n"
            "\r\n"
            "Ping statistics for 1.1.1.1:\r\n"
            "    Packets: Sent = 4, Received = 4, Lost = 0 (0% loss),\r\n"
        )
        with patch("app.utils.platform_info.run_command") as mock_run:
            mock_run.return_value = MagicMock(stdout=fake_output, returncode=0)
            result = ping_host("1.1.1.1", count=4, timeout=3.0)
        assert result["success"] is True
        assert result["packets_sent"] == 4
        assert result["packets_received"] == 4
        assert result["packet_loss_percent"] == 0.0
        assert result["avg_ms"] == 13.0
        assert result["jitter_ms"] is not None
        assert result["error"] is None

    def test_timeout(self):
        with patch("app.utils.platform_info.run_command") as mock_run:
            import subprocess

            mock_run.side_effect = subprocess.TimeoutExpired("ping", 5)
            result = ping_host("1.1.1.1", count=4, timeout=5.0)
        assert result["success"] is False
        assert result["error"] is not None
        assert "timed out" in result["error"]

    def test_all_timed_out(self):
        fake_output = (
            "Pinging 1.1.1.1 with 32 bytes of data:\r\n"
            "Request timed out.\r\n"
            "Request timed out.\r\n"
            "Request timed out.\r\n"
            "Request timed out.\r\n"
        )
        with patch("app.utils.platform_info.run_command") as mock_run:
            mock_run.return_value = MagicMock(stdout=fake_output, returncode=0)
            result = ping_host("1.1.1.1", count=4, timeout=3.0)
        assert result["success"] is False
        assert result["packet_loss_percent"] == 100.0
        assert result["avg_ms"] is None


class TestResolveHost:
    def test_successful_resolution_locale_independent(self):
        with patch("app.utils.platform_info.socket.getaddrinfo") as mock_gai:
            mock_gai.return_value = [(2, 1, 6, "", ("1.1.1.1", 0))]
            result = resolve_host("one.one.one.one")
        assert result["success"] is True
        assert "1.1.1.1" in result["addresses"]
        assert result["latency_ms"] is not None

    def test_successful_resolution_nslookup_fallback(self):
        fake_output = (
            "Server:  dns.google\r\n"
            "Address:  8.8.8.8\r\n"
            "\r\n"
            "Non-authoritative answer:\r\n"
            "Name:    one.one.one.one\r\n"
            "Addresses:  1.1.1.1\r\n"
        )
        with (
            patch(
                "app.utils.platform_info.measure_dns_resolve_time",
                return_value={"success": False, "addresses": [], "latency_ms": None, "error": "offline"},
            ),
            patch("app.utils.platform_info.run_command") as mock_run,
        ):
            mock_run.return_value = MagicMock(stdout=fake_output, returncode=0)
            result = resolve_host("one.one.one.one")
        assert result["success"] is True
        assert "1.1.1.1" in result["addresses"]

    def test_failed_resolution(self):
        with (
            patch(
                "app.utils.platform_info.measure_dns_resolve_time",
                return_value={"success": False, "addresses": [], "latency_ms": None, "error": "gaierror"},
            ),
            patch("app.utils.platform_info.run_command") as mock_run,
        ):
            mock_run.return_value = MagicMock(stdout="", returncode=1)
            result = resolve_host("nonexistent.invalid")
        assert result["success"] is False
        assert result["error"] is not None


class TestLocaleIndependentAndLocalizedPing:
    def test_non_english_ping_spanish_and_german(self):
        spanish = (
            "Haciendo ping a 1.1.1.1 con 32 bytes de datos:\r\n"
            "Respuesta desde 1.1.1.1: bytes=32 tiempo=14ms TTL=56\r\n"
            "Respuesta desde 1.1.1.1: bytes=32 tiempo=18,5ms TTL=56\r\n"
            "Tiempo de espera agotado para esta solicitud.\r\n"
        )
        with patch("app.utils.platform_info.run_command") as mock_run:
            mock_run.return_value = MagicMock(stdout=spanish, returncode=0)
            res = ping_host("1.1.1.1", count=3, timeout=2.0)
        assert res["success"] is True
        assert res["packets_received"] == 2
        assert res["packets_sent"] == 3
        assert round(res["avg_ms"], 2) == 16.25

        german = (
            "Ping wird ausgeführt für 1.1.1.1 mit 32 Bytes Daten:\r\n"
            "Antwort von 1.1.1.1: Bytes=32 Zeit<1ms TTL=64\r\n"
        )
        with patch("app.utils.platform_info.run_command") as mock_run:
            mock_run.return_value = MagicMock(stdout=german, returncode=0)
            res_de = ping_host("1.1.1.1", count=1, timeout=2.0)
        assert res_de["success"] is True
        assert res_de["avg_ms"] == 1.0

    def test_measure_tcp_latency_no_shell(self):
        with patch("app.utils.platform_info.socket.create_connection") as mock_conn:
            mock_conn.return_value.__enter__.return_value = None
            res = measure_tcp_latency("1.1.1.1", port=443, count=3, timeout=1.0)
        assert res["success"] is True
        assert res["packets_sent"] == 3
        assert res["packets_received"] == 3
        assert res["packet_loss_percent"] == 0.0
        assert res["avg_ms"] is not None

    def test_measure_dns_resolve_time_no_shell(self):
        with patch(
            "app.utils.platform_info.socket.getaddrinfo",
            return_value=[(2, 1, 6, "", ("8.8.8.8", 0))],
        ):
            res = measure_dns_resolve_time("dns.google", timeout=2.0)
        assert res["success"] is True
        assert res["addresses"] == ["8.8.8.8"]
        assert res["latency_ms"] is not None


class TestGatewayAndTracerouteAndWifi:
    def test_parse_default_gateway_ipconfig_dual_stack_multiline(self):
        sample = (
            "\r\nWindows IP Configuration\r\n\r\n"
            "Ethernet adapter Ethernet 3:\r\n"
            "   IPv4 Address. . . . . . . . . . . : 192.168.56.1\r\n"
            "   Default Gateway . . . . . . . . . : \r\n\r\n"
            "Wireless LAN adapter Wi-Fi:\r\n"
            "   IPv4 Address. . . . . . . . . . . : 10.163.188.165\r\n"
            "   Subnet Mask . . . . . . . . . . . : 255.255.255.0\r\n"
            "   Default Gateway . . . . . . . . . : fe80::e493:71ff:fe48:e35c%10\r\n"
            "                                       10.163.188.2\r\n"
        )
        assert parse_default_gateway_ipconfig(sample) == "10.163.188.2"

    def test_parse_default_gateway_route_lowest_metric(self):
        sample = (
            "IPv4 Route Table\r\n"
            "Active Routes:\r\n"
            "Network Destination        Netmask          Gateway       Interface  Metric\r\n"
            "          0.0.0.0          0.0.0.0      192.168.1.1     192.168.1.50     55\r\n"
            "          0.0.0.0          0.0.0.0     10.163.188.2   10.163.188.165     35\r\n"
        )
        assert parse_default_gateway_route(sample) == "10.163.188.2"

    def test_parse_tracert_output_mixed_hops(self):
        sample = (
            "\r\nTracing route to 1.1.1.1 over a maximum of 12 hops\r\n\r\n"
            "  1     5 ms     3 ms    <1 ms  10.163.188.2 \r\n"
            "  2     *        *        *     Request timed out.\r\n"
            "  3    90 ms     *      176 ms  edge.isp.example [182.79.223.13] \r\n"
            " 10   104 ms   101 ms   101 ms  1.1.1.1 \r\n"
        )
        hops = parse_tracert_output(sample)
        assert len(hops) == 4
        assert hops[0] == {"hop": 1, "rtt_ms": [5.0, 3.0, 0.5], "host": None, "ip": "10.163.188.2"}
        assert hops[1] == {"hop": 2, "rtt_ms": [], "host": None, "ip": None}
        assert hops[2] == {"hop": 3, "rtt_ms": [90.0, 176.0], "host": "edge.isp.example", "ip": "182.79.223.13"}
        assert hops[3]["ip"] == "1.1.1.1"

    def test_get_wifi_info_location_permission_error(self):
        out = (
            "There is 1 interface on the system:\n"
            "Network shell commands need location permission to access WLAN information.\n"
            "Here is the URI: ms-settings:privacy-location\n"
        )
        with (
            patch("app.utils.platform_info.is_windows", return_value=True),
            patch("app.utils.platform_info.which", return_value="netsh"),
            patch(
                "app.utils.platform_info.run_command",
                return_value=subprocess.CompletedProcess(args=[], returncode=1, stdout=out, stderr=""),
            ),
        ):
            info = get_wifi_info()
        assert info["available"] is False
        assert info["location_permission_required"] is True
        assert "Location" in info["error"]

    def test_parse_tracert_output_localized_timeouts(self):
        sample = (
            "  1     4 ms     2 ms     2 ms  10.0.0.1 \r\n"
            "  2     *        *        *     Tiempo de espera agotado para esta solicitud.\r\n"
            "  3     *        *        *     Zeitüberschreitung der Anforderung.\r\n"
        )
        hops = parse_tracert_output(sample)
        assert len(hops) == 3
        assert hops[0]["ip"] == "10.0.0.1"
        assert hops[1] == {"hop": 2, "rtt_ms": [], "host": None, "ip": None}
        assert hops[2] == {"hop": 3, "rtt_ms": [], "host": None, "ip": None}

    def test_parse_default_gateway_netroute_json(self):
        assert parse_default_gateway_netroute_json('{"NextHop":"172.31.143.120"}') == "172.31.143.120"
        assert parse_default_gateway_netroute_json('[{"NextHop":"10.0.0.1"}]') == "10.0.0.1"
        assert parse_default_gateway_netroute_json('{"NextHop":"0.0.0.0"}') is None
        assert parse_default_gateway_netroute_json("not-json") is None
