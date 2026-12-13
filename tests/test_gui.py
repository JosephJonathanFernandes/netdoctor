"""GUI tests for NetDoctor using pytest-qt."""

import pytest
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from app.ui.command_palette import CommandPaletteDialog
from app.ui.main_window import MainWindow
from app.ui.mini_hud import MiniSpeedHud


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_main_window_creation(app, qtbot):
    """Verify the main window instantiates with all 6 pages."""
    window = MainWindow()
    qtbot.addWidget(window)

    expected = ["dashboard", "speed_test", "monitor", "history", "diagnostics", "settings"]
    for key in expected:
        assert key in window._pages, f"missing page: {key}"

    if QSystemTrayIcon.isSystemTrayAvailable():
        assert window._tray is not None
    assert window._notification_service is not None
    window._shutdown()
    window.close()


def test_navigate_between_pages(app, qtbot):
    """Verify navigation switches the stacked widget page."""
    window = MainWindow()
    qtbot.addWidget(window)

    window._show_speed_test()
    assert window._stack.currentWidget() is window._pages["speed_test"]

    window._show_dashboard()
    assert window._stack.currentWidget() is window._pages["dashboard"]

    window._show_history()
    assert window._stack.currentWidget() is window._pages["history"]

    window._shutdown()
    window.close()


def test_dashboard_refresh(app, qtbot):
    """Verify dashboard refreshes without crashing."""
    window = MainWindow()
    qtbot.addWidget(window)

    dashboard = window._pages["dashboard"]
    dashboard.refresh()  # should not raise with empty DB
    window._shutdown()
    window.close()


def test_settings_theme_toggle(app, qtbot):
    """Verify settings page applies theme changes."""
    window = MainWindow()
    qtbot.addWidget(window)

    settings = window._pages["settings"]
    settings.theme_combo.setCurrentIndex(1)  # Light
    settings._apply_theme()
    assert window._dark is False

    settings.theme_combo.setCurrentIndex(0)  # Dark
    settings._apply_theme()
    assert window._dark is True

    window._shutdown()
    window.close()


def test_sidebar_buttons_switch_pages(app, qtbot):
    """Verify clicking every sidebar button switches to the corresponding page."""
    window = MainWindow()
    qtbot.addWidget(window)

    for key, btn in window._nav_buttons:
        btn.click()
        assert window._stack.currentWidget() is window._pages[key], f"sidebar click failed for {key}"
        assert btn.isChecked() is True

    window._shutdown()
    window.close()


def test_new_tabs_and_controls_present(app, qtbot):
    """Verify Diagnostics tabs, Monitor tabs, SpeedTest server selector, and ISP plan spins."""
    window = MainWindow()
    qtbot.addWidget(window)

    diag = window._pages["diagnostics"]
    assert diag.tabs.count() == 4
    assert diag.tabs.tabText(1) == "DNS Benchmark"
    assert diag.tabs.tabText(2) == "Wi-Fi Analyzer"
    assert diag.tabs.tabText(3) == "Network Tools"
    assert diag.btn_scan_wifi is not None
    assert diag.btn_tool_trace is not None
    assert diag.btn_flush_dns is not None
    assert diag.trace_table is not None

    mon = window._pages["monitor"]
    assert mon.tabs.count() == 3
    assert mon.tabs.tabText(0) == "Live Traffic"
    assert mon.tabs.tabText(1) == "Active Apps"
    assert mon.tabs.tabText(2) == "LAN Devices"
    assert mon.interface_combo.count() >= 1

    dash = window._pages["dashboard"]
    assert dash.health_ring is not None
    assert dash.bufferbloat_pill is not None

    st = window._pages["speed_test"]
    assert st.server_combo.count() >= 1
    assert st.copy_btn.isEnabled() is False
    assert st.save_card_btn.isEnabled() is False
    assert st.bufferbloat_pill is not None

    assert window.btn_command_palette is not None

    hist = window._pages["history"]
    assert hist.status_filter.count() == 3
    assert hist.search_input is not None
    assert hist.table.columnCount() == 9

    settings = window._pages["settings"]
    assert settings.isp_dl_spin.value() >= 0.0
    assert settings.isp_ul_spin.value() >= 0.0

    window._shutdown()
    window.close()


def test_command_palette_filters_and_triggers(app, qtbot):
    """Verify CommandPaletteDialog filters actions and executes selected callback."""
    called = []
    actions = [
        ("Run Speed Test", "Action", "Ctrl+R", lambda: called.append("speed")),
        ("Flush DNS Cache", "Tool", "", lambda: called.append("flush")),
    ]
    dlg = CommandPaletteDialog(actions)
    qtbot.addWidget(dlg)

    assert dlg.action_list.count() == 2
    dlg.search_input.setText("flush")
    assert dlg.action_list.count() == 1
    dlg._run_selected_item(dlg.action_list.currentItem())
    assert called == ["flush"]


def test_mini_hud_and_monitor_wol_controls(app, qtbot):
    """Verify MiniSpeedHud updates/themes cleanly and MonitorPage has WoL & Copy IP."""
    hud = MiniSpeedHud()
    qtbot.addWidget(hud)
    hud.update_sample({"download_bps": 40_000_000, "upload_bps": 10_000_000, "latency_ms": 18.5})
    assert "40.00 Mbps" in hud.lbl_down.text()
    assert "10.00 Mbps" in hud.lbl_up.text()
    assert "18.5 ms" in hud.lbl_lat.text()
    hud.set_theme(False)
    hud.set_theme(True)
    hud.close()

    window = MainWindow()
    qtbot.addWidget(window)
    mon = window._pages["monitor"]
    assert mon.btn_wol is not None
    assert mon.btn_copy_lan_ip is not None
    assert window._mini_hud is not None
    window._shutdown()
    window.close()
