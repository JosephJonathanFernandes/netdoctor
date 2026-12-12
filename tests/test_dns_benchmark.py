"""Unit tests for DNS latency benchmark service."""

import struct
from unittest.mock import MagicMock, patch

from app.services.dns_benchmark import (
    build_dns_query,
    query_dns_server,
    run_dns_benchmark,
)


class TestBuildDnsQuery:
    def test_query_header_and_domain_encoding(self):
        pkt = build_dns_query("example.com", 0x1234)
        tx_id, flags, qdcount, ancount, nscount, arcount = struct.unpack("!HHHHHH", pkt[:12])
        assert tx_id == 0x1234
        assert flags == 0x0100
        assert qdcount == 1
        assert (ancount, nscount, arcount) == (0, 0, 0)
        assert b"\x07example\x03com\x00" in pkt


class TestQueryDnsServer:
    @patch("app.services.dns_benchmark.random.randint", return_value=0xABCD)
    @patch("app.services.dns_benchmark.socket.socket")
    def test_query_success_returns_rtt(self, mock_sock_cls, _rand):
        mock_sock = MagicMock()
        mock_sock.recvfrom.return_value = (struct.pack("!H", 0xABCD) + b"\x81\x80", ("1.1.1.1", 53))
        mock_sock_cls.return_value.__enter__.return_value = mock_sock

        rtt = query_dns_server("1.1.1.1", "example.com", timeout=1.0)
        assert rtt is not None
        assert rtt >= 0.0

    @patch("app.services.dns_benchmark.socket.socket")
    def test_query_timeout_returns_none(self, mock_sock_cls):
        mock_sock = MagicMock()
        mock_sock.sendto.side_effect = TimeoutError("timed out")
        mock_sock_cls.return_value.__enter__.return_value = mock_sock

        assert query_dns_server("1.1.1.1", "example.com", timeout=0.5) is None


class TestRunDnsBenchmark:
    @patch("app.services.dns_benchmark.query_dns_server")
    def test_sorts_fastest_first_and_failed_last(self, mock_query):
        def fake_query(server_ip, domain="example.com", timeout=2.0):
            return {"1.1.1.1": 12.0, "8.8.8.8": 28.0}.get(server_ip)

        mock_query.side_effect = fake_query
        results = run_dns_benchmark(
            resolvers=[("Slow", "8.8.8.8"), ("Dead", "9.9.9.9"), ("Fast", "1.1.1.1")],
            domains=("example.com",),
        )
        assert [r.name for r in results] == ["Fast", "Slow", "Dead"]
        assert results[0].avg_ms == 12.0
        assert results[0].success_rate == 100.0
        assert results[2].avg_ms is None
        assert results[2].success_rate == 0.0
