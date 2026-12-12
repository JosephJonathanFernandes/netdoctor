"""Unit tests for the Wi-Fi channel & congestion analyzer."""

import subprocess
from unittest.mock import patch

from app.services.wifi_analyzer import (
    infer_band,
    parse_netsh_networks,
    recommend_best_24ghz_channel,
    scan_wifi_networks,
)

SAMPLE_NETSH = """
Interface name : Wi-Fi
There are 3 networks currently visible.

SSID 1 : HomeFiber_5G
    Network type            : Infrastructure
    Authentication          : WPA2-Personal
    Encryption              : CCMP
    BSSID 1                 : aa:bb:cc:dd:ee:01
         Signal             : 88%
         Radio type         : 802.11ax
         Channel            : 36

SSID 2 : NeighborNet
    Network type            : Infrastructure
    Authentication          : WPA2-Personal
    Encryption              : CCMP
    BSSID 1                 : aa:bb:cc:dd:ee:02
         Signal             : 72%
         Radio type         : 802.11n
         Channel            : 6

SSID 3 :
    Network type            : Infrastructure
    Authentication          : WPA2-Personal
    Encryption              : CCMP
    BSSID 1                 : aa:bb:cc:dd:ee:03
         Signal             : 40%
         Radio type         : 802.11n
         Channel            : 1
"""


def test_infer_band():
    assert infer_band(6) == "2.4 GHz"
    assert infer_band(36) == "5 GHz"
    assert infer_band(195) == "6 GHz"
    assert infer_band(None) == "Unknown"


def test_parse_netsh_networks_handles_hidden_and_sorts_by_signal():
    nets = parse_netsh_networks(SAMPLE_NETSH)
    assert len(nets) == 3
    assert [n.ssid for n in nets] == ["HomeFiber_5G", "NeighborNet", "(Hidden Network)"]
    assert nets[0].band == "5 GHz"
    assert nets[1].band == "2.4 GHz"
    assert nets[2].signal_percent == 40


def test_recommend_best_24ghz_channel_picks_clear_channel():
    nets = parse_netsh_networks(SAMPLE_NETSH)
    rec = recommend_best_24ghz_channel(nets)
    # Channel 1 has 1 AP, Channel 6 has 1 AP, Channel 11 has 0 APs
    assert rec["recommended_channel"] == 11
    assert rec["counts"] == {1: 1, 6: 1, 11: 0}


@patch(
    "app.services.wifi_analyzer.run_command",
    return_value=subprocess.CompletedProcess(args=[], returncode=0, stdout=SAMPLE_NETSH, stderr=""),
)
@patch("app.services.wifi_analyzer.which", return_value="netsh")
@patch("app.services.wifi_analyzer.is_windows", return_value=True)
def test_scan_wifi_networks_success(_win, _which, _cmd):
    res = scan_wifi_networks()
    assert res["available"] is True
    assert res["location_permission_required"] is False
    assert len(res["networks"]) == 3
    assert res["recommendation"]["recommended_channel"] == 11


@patch(
    "app.services.wifi_analyzer.run_command",
    return_value=subprocess.CompletedProcess(
        args=[],
        returncode=1,
        stdout=(
            "Network shell commands need location permission to access WLAN information.\n"
            "Here is the URI: ms-settings:privacy-location\n"
        ),
        stderr="",
    ),
)
@patch("app.services.wifi_analyzer.which", return_value="netsh")
@patch("app.services.wifi_analyzer.is_windows", return_value=True)
def test_scan_wifi_networks_location_permission_required(_win, _which, _cmd):
    res = scan_wifi_networks()
    assert res["available"] is False
    assert res["location_permission_required"] is True
    assert "Location" in res["error"]
