"""Unit tests for LAN device discovery and OUI vendor lookup."""

from unittest.mock import patch

from app.services.lan_scanner import (
    build_wol_packet,
    lookup_vendor,
    parse_arp_table,
    scan_lan_devices,
    send_wake_on_lan,
)

SAMPLE_ARP = """
Interface: 192.168.1.50 --- 0x12
  Internet Address      Physical Address      Type
  192.168.1.1           b0-be-76-11-22-33     dynamic
  192.168.1.105         a4-83-e7-aa-bb-cc     dynamic
  192.168.1.255         ff-ff-ff-ff-ff-ff     static
  224.0.0.22            01-00-5e-00-00-16     static
  255.255.255.255       ff-ff-ff-ff-ff-ff     static
"""


def test_lookup_vendor():
    assert lookup_vendor("b0-be-76-11-22-33") == "TP-Link"
    assert lookup_vendor("A4:83:E7:AA:BB:CC") == "Apple"
    assert lookup_vendor("00-00-00-11-22-33") == "Unknown"


def test_parse_arp_table_filters_broadcast_and_multicast():
    entries = parse_arp_table(SAMPLE_ARP)
    assert len(entries) == 2
    assert entries[0]["ip"] == "192.168.1.1"
    assert entries[1]["ip"] == "192.168.1.105"


@patch("app.services.lan_scanner._resolve_hostname", side_effect=lambda ip: "router.local" if ip == "192.168.1.1" else "")
@patch("app.services.lan_scanner.run_command_output", return_value=SAMPLE_ARP)
@patch("app.services.lan_scanner.which", return_value="arp")
@patch("app.services.lan_scanner.is_windows", return_value=True)
@patch("app.services.lan_scanner.get_local_network_summary", return_value={"local_ip": "192.168.1.50", "gateway": "192.168.1.1"})
def test_scan_lan_devices_orders_router_then_pc_then_devices(_sum, _win, _which, _cmd, _dns):
    devices = scan_lan_devices(quick=True)
    assert len(devices) == 3
    assert devices[0]["role"] == "Router / Gateway"
    assert devices[0]["vendor"] == "TP-Link"
    assert devices[0]["hostname"] == "router.local"
    assert devices[1]["role"] == "This PC"
    assert devices[1]["ip"] == "192.168.1.50"
    assert devices[2]["vendor"] == "Apple"


def test_build_wol_packet_valid_and_invalid():
    import pytest

    pkt = build_wol_packet("AA:BB:CC:DD:EE:FF")
    assert len(pkt) == 102
    assert pkt[:6] == b"\xff" * 6
    assert pkt[6:12] == bytes.fromhex("aabbccddeeff")

    with pytest.raises(ValueError):
        build_wol_packet("not-a-mac")


@patch("app.services.lan_scanner.socket.socket")
def test_send_wake_on_lan_broadcasts_magic_packet(mock_sock_cls):
    mock_sock = mock_sock_cls.return_value.__enter__.return_value
    res = send_wake_on_lan("b0-be-76-11-22-33")
    assert res["success"] is True
    mock_sock.sendto.assert_called_once()
