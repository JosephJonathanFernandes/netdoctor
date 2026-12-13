"""Diagnostics page: Health Checks, DNS Benchmark, Wi-Fi Analyzer, and Network Tools."""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.diagnostics import DiagnosticsService
from app.services.dns_benchmark import DnsBenchmarkResult, run_dns_benchmark
from app.services.wifi_analyzer import scan_wifi_networks
from app.ui.theme import make_card, make_flat_card, palette_dict, status_badge_color
from app.ui.widgets import StatusPill
from app.utils.platform_info import (
    check_port,
    flush_dns_cache,
    get_default_gateway,
    is_windows,
    ping_host,
    traceroute_host,
)


class _DiagnosticsSignals(QObject):
    started = Signal()
    finished = Signal(object)
    error = Signal(str)


class _DiagnosticsWorker(QThread):
    def __init__(self, service: DiagnosticsService, parent=None):
        super().__init__(parent)
        self.service = service
        self.signals = _DiagnosticsSignals()

    def run(self) -> None:
        self.signals.started.emit()
        try:
            result = self.service.run_full_diagnostics()
            self.signals.finished.emit(result)
        except Exception as exc:
            self.signals.error.emit(str(exc))


class _DnsBenchmarkWorker(QThread):
    finished = Signal(list)

    def run(self) -> None:
        self.finished.emit(run_dns_benchmark())


class _WifiScanWorker(QThread):
    finished = Signal(dict)

    def run(self) -> None:
        self.finished.emit(scan_wifi_networks())


class _NetToolWorker(QThread):
    finished = Signal(dict)

    def __init__(self, mode: str, host: str, count: int = 4, port: int = 443, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.host = host
        self.count = count
        self.port = port

    def run(self) -> None:
        if self.mode == "ping":
            res = ping_host(self.host, count=self.count, timeout=3.0)
            self.finished.emit({"mode": "ping", "host": self.host, "data": res})
        elif self.mode == "trace":
            res = traceroute_host(self.host, max_hops=15, timeout=12.0)
            self.finished.emit({"mode": "trace", "host": self.host, "data": res})
        else:
            res = check_port(self.host, self.port, timeout=5.0)
            self.finished.emit({"mode": "port", "host": self.host, "port": self.port, "data": res})


class _DnsFlushWorker(QThread):
    finished = Signal(dict)

    def run(self) -> None:
        self.finished.emit(flush_dns_cache())


class DiagnosticsPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._service = DiagnosticsService()
        self._worker: _DiagnosticsWorker | None = None
        self._dns_worker: _DnsBenchmarkWorker | None = None
        self._wifi_worker: _WifiScanWorker | None = None
        self._tool_worker: _NetToolWorker | None = None
        self._flush_worker: _DnsFlushWorker | None = None
        self._fastest_dns_ip: str | None = None
        self._dark = True
        self._high_contrast = False

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)

        # Header with right-aligned Health Check actions
        header = QHBoxLayout()
        header.setSpacing(10)
        header_col = QVBoxLayout()
        header_col.setSpacing(2)
        title = QLabel("Diagnostics")
        title.setObjectName("h1")
        subtitle = QLabel("Health checks, DNS benchmark, Wi-Fi channel analyzer, and network tools")
        subtitle.setObjectName("muted")
        header_col.addWidget(title)
        header_col.addWidget(subtitle)
        header.addLayout(header_col)
        header.addStretch()

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setCursor(Qt.PointingHandCursor)

        self.run_btn = QPushButton("Run Diagnostics")
        self.run_btn.setObjectName("primary")
        self.run_btn.setCursor(Qt.PointingHandCursor)

        header.addWidget(self.cancel_btn)
        header.addWidget(self.run_btn)
        root.addLayout(header)

        # Tabbed interface (4 clean tabs)
        self.tabs = QTabWidget()

        # Tab 1: Health Checks
        checks_tab = QWidget()
        checks_layout = QVBoxLayout(checks_tab)
        checks_layout.setContentsMargins(0, 6, 0, 0)
        checks_layout.setSpacing(10)

        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("muted")
        checks_layout.addWidget(self.status_label)

        self.layered_banner = make_flat_card()
        lb_l = QVBoxLayout(self.layered_banner)
        lb_l.setContentsMargins(14, 10, 14, 10)
        lb_l.setSpacing(6)
        lb_row = QHBoxLayout()
        lb_row.setSpacing(8)
        self._diag_layer_pills: dict[str, StatusPill] = {}
        for idx, (lid, txt) in enumerate([
            ("wifi", "Wi-Fi / Link: —"),
            ("gateway", "Gateway: —"),
            ("dns", "DNS: —"),
            ("internet", "Internet: —"),
        ]):
            pill = StatusPill(txt, "neutral")
            self._diag_layer_pills[lid] = pill
            lb_row.addWidget(pill)
            if idx < 3:
                arr = QLabel("→")
                arr.setObjectName("caption")
                lb_row.addWidget(arr)
        lb_row.addStretch()
        self.layered_verdict_label = QLabel("Run Diagnostics to localize slowdowns across Wi-Fi, Gateway, DNS, and Internet.")
        self.layered_verdict_label.setObjectName("muted")
        self.layered_verdict_label.setWordWrap(True)
        lb_l.addLayout(lb_row)
        lb_l.addWidget(self.layered_verdict_label)
        checks_layout.addWidget(self.layered_banner)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        self.findings_container = QWidget()
        self.findings_layout = QVBoxLayout(self.findings_container)
        self.findings_layout.setContentsMargins(0, 0, 4, 0)
        self.findings_layout.setSpacing(10)

        self.empty_state = QLabel(
            "Run Diagnostics to inspect internet reachability, gateway latency, DNS resolution, and Wi-Fi signal."
        )
        self.empty_state.setObjectName("muted")
        self.empty_state.setWordWrap(True)
        self.empty_state.setAlignment(Qt.AlignCenter)
        self.empty_state.setContentsMargins(24, 48, 24, 48)
        self.findings_layout.addWidget(self.empty_state)
        self.findings_layout.addStretch()

        scroll.setWidget(self.findings_container)
        checks_layout.addWidget(scroll, 1)

        self.summary_label = QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setObjectName("muted")
        checks_layout.addWidget(self.summary_label)
        self.tabs.addTab(checks_tab, "Health Checks")

        # Tab 2: DNS Benchmark
        dns_tab = QWidget()
        dns_layout = QVBoxLayout(dns_tab)
        dns_layout.setContentsMargins(0, 6, 0, 0)
        dns_layout.setSpacing(12)

        dns_bar = make_flat_card()
        dns_bar_l = QHBoxLayout(dns_bar)
        dns_bar_l.setContentsMargins(14, 10, 14, 10)
        dns_bar_l.setSpacing(10)
        self.dns_status_label = QLabel("Benchmark popular public DNS resolvers in ~2 seconds.")
        self.dns_status_label.setObjectName("muted")
        self.btn_copy_dns = QPushButton("Copy Fastest DNS")
        self.btn_copy_dns.setEnabled(False)
        self.btn_copy_dns.setCursor(Qt.PointingHandCursor)
        self.btn_run_dns = QPushButton("Run DNS Benchmark")
        self.btn_run_dns.setObjectName("primary")
        self.btn_run_dns.setCursor(Qt.PointingHandCursor)
        dns_bar_l.addWidget(self.dns_status_label)
        dns_bar_l.addStretch()
        dns_bar_l.addWidget(self.btn_copy_dns)
        dns_bar_l.addWidget(self.btn_run_dns)
        dns_layout.addWidget(dns_bar)

        self.dns_table = QTableWidget(0, 6)
        self.dns_table.setHorizontalHeaderLabels([
            "Provider", "IP Address", "Avg Latency", "Min / Max", "Reliability", "Status"
        ])
        self.dns_table.verticalHeader().setVisible(False)
        self.dns_table.verticalHeader().setDefaultSectionSize(34)
        self.dns_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.dns_table.setAlternatingRowColors(True)
        self.dns_table.setShowGrid(False)
        self.dns_table.setEditTriggers(QTableWidget.NoEditTriggers)
        dns_layout.addWidget(self.dns_table, 1)
        self.tabs.addTab(dns_tab, "DNS Benchmark")

        # Tab 3: Wi-Fi Analyzer
        wifi_tab = QWidget()
        wifi_layout = QVBoxLayout(wifi_tab)
        wifi_layout.setContentsMargins(0, 6, 0, 0)
        wifi_layout.setSpacing(12)

        wifi_bar = make_flat_card()
        wifi_bar_l = QHBoxLayout(wifi_bar)
        wifi_bar_l.setContentsMargins(14, 10, 14, 10)
        wifi_bar_l.setSpacing(10)
        self.wifi_rec_label = QLabel("Scan nearby Wi-Fi networks to inspect channel congestion.")
        self.wifi_rec_label.setObjectName("muted")
        self.wifi_rec_label.setWordWrap(True)
        self.btn_open_location_settings = QPushButton("Open Location Settings")
        self.btn_open_location_settings.setCursor(Qt.PointingHandCursor)
        self.btn_open_location_settings.hide()
        self.btn_scan_wifi = QPushButton("Scan Wi-Fi")
        self.btn_scan_wifi.setObjectName("primary")
        self.btn_scan_wifi.setCursor(Qt.PointingHandCursor)
        wifi_bar_l.addWidget(self.wifi_rec_label, 1)
        wifi_bar_l.addWidget(self.btn_open_location_settings)
        wifi_bar_l.addWidget(self.btn_scan_wifi)
        wifi_layout.addWidget(wifi_bar)

        self.wifi_table = QTableWidget(0, 6)
        self.wifi_table.setHorizontalHeaderLabels([
            "SSID", "Signal", "Channel", "Band", "Radio", "BSSID"
        ])
        self.wifi_table.verticalHeader().setVisible(False)
        self.wifi_table.verticalHeader().setDefaultSectionSize(34)
        self.wifi_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.wifi_table.setAlternatingRowColors(True)
        self.wifi_table.setShowGrid(False)
        self.wifi_table.setEditTriggers(QTableWidget.NoEditTriggers)
        wifi_layout.addWidget(self.wifi_table, 1)
        self.tabs.addTab(wifi_tab, "Wi-Fi Analyzer")

        # Tab 4: Network Tools (Ping, Traceroute, Port Check, Flush DNS, Quick Presets)
        tool_tab = QWidget()
        tool_layout = QVBoxLayout(tool_tab)
        tool_layout.setContentsMargins(0, 6, 0, 0)
        tool_layout.setSpacing(12)

        ctrl_card = make_card()
        ctrl_vbox = QVBoxLayout(ctrl_card)
        ctrl_vbox.setContentsMargins(16, 12, 16, 12)
        ctrl_vbox.setSpacing(10)

        ctrl_l = QHBoxLayout()
        ctrl_l.setSpacing(8)
        ctrl_l.addWidget(QLabel("Host"))
        self.tool_host_input = QLineEdit("1.1.1.1")
        self.tool_host_input.setPlaceholderText("Hostname or IP (e.g. 1.1.1.1, google.com)")
        self.tool_host_input.setMinimumWidth(180)
        ctrl_l.addWidget(self.tool_host_input, 1)

        ctrl_l.addWidget(QLabel("Pings"))
        self.tool_count_spin = QSpinBox()
        self.tool_count_spin.setRange(1, 20)
        self.tool_count_spin.setValue(4)
        ctrl_l.addWidget(self.tool_count_spin)

        self.btn_tool_ping = QPushButton("Ping Host")
        self.btn_tool_ping.setObjectName("primary")
        self.btn_tool_ping.setCursor(Qt.PointingHandCursor)
        ctrl_l.addWidget(self.btn_tool_ping)

        self.btn_tool_trace = QPushButton("Trace Route")
        self.btn_tool_trace.setCursor(Qt.PointingHandCursor)
        ctrl_l.addWidget(self.btn_tool_trace)

        ctrl_l.addWidget(QLabel("Port"))
        self.tool_port_spin = QSpinBox()
        self.tool_port_spin.setRange(1, 65535)
        self.tool_port_spin.setValue(443)
        ctrl_l.addWidget(self.tool_port_spin)

        self.btn_tool_port = QPushButton("Check Port")
        self.btn_tool_port.setCursor(Qt.PointingHandCursor)
        ctrl_l.addWidget(self.btn_tool_port)

        self.btn_flush_dns = QPushButton("Flush DNS Cache")
        self.btn_flush_dns.setCursor(Qt.PointingHandCursor)
        ctrl_l.addWidget(self.btn_flush_dns)
        ctrl_vbox.addLayout(ctrl_l)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(8)
        p_lbl = QLabel("Quick targets:")
        p_lbl.setObjectName("caption")
        preset_row.addWidget(p_lbl)
        self.btn_preset_cf = QPushButton("Cloudflare 1.1.1.1")
        self.btn_preset_gg = QPushButton("Google 8.8.8.8")
        self.btn_preset_gw = QPushButton("Router Gateway")
        for b in (self.btn_preset_cf, self.btn_preset_gg, self.btn_preset_gw):
            b.setObjectName("ghost")
            b.setCursor(Qt.PointingHandCursor)
            preset_row.addWidget(b)
        preset_row.addStretch()
        ctrl_vbox.addLayout(preset_row)
        tool_layout.addWidget(ctrl_card)

        result_card = make_card()
        res_l = QVBoxLayout(result_card)
        res_l.setContentsMargins(18, 16, 18, 16)
        res_l.setSpacing(10)
        res_hdr = QHBoxLayout()
        res_title = QLabel("Tool Output")
        res_title.setObjectName("h2")
        self.tool_status_pill = StatusPill("Idle", "neutral")
        res_hdr.addWidget(res_title)
        res_hdr.addStretch()
        res_hdr.addWidget(self.tool_status_pill)
        res_l.addLayout(res_hdr)

        self.tool_output_label = QLabel(
            "Enter a host or choose a quick target above to run Ping, Trace Route, Check Port, or Flush DNS."
        )
        self.tool_output_label.setWordWrap(True)
        self.tool_output_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.tool_output_label.setStyleSheet("font-family: 'Consolas', monospace; font-size: 12px;")
        res_l.addWidget(self.tool_output_label)

        self.trace_table = QTableWidget(0, 5)
        self.trace_table.setHorizontalHeaderLabels(["Hop", "IP Address", "Hostname", "Avg RTT", "Samples"])
        self.trace_table.verticalHeader().setVisible(False)
        self.trace_table.verticalHeader().setDefaultSectionSize(30)
        self.trace_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.trace_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.trace_table.setAlternatingRowColors(True)
        self.trace_table.setShowGrid(False)
        self.trace_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.trace_table.hide()
        res_l.addWidget(self.trace_table, 1)

        res_l.addStretch()
        tool_layout.addWidget(result_card, 1)
        self.tabs.addTab(tool_tab, "Network Tools")

        root.addWidget(self.tabs, 1)

        self.run_btn.clicked.connect(self.run_diagnostics)
        self.cancel_btn.clicked.connect(self.cancel_diagnostics)
        self.btn_run_dns.clicked.connect(self.run_dns_benchmark_async)
        self.btn_copy_dns.clicked.connect(self._copy_fastest_dns)
        self.btn_scan_wifi.clicked.connect(self.scan_wifi_async)
        self.btn_open_location_settings.clicked.connect(self._open_location_settings)
        self.btn_tool_ping.clicked.connect(lambda: self._run_net_tool("ping"))
        self.btn_tool_trace.clicked.connect(lambda: self._run_net_tool("trace"))
        self.btn_tool_port.clicked.connect(lambda: self._run_net_tool("port"))
        self.btn_flush_dns.clicked.connect(self._flush_dns_async)
        self.btn_preset_cf.clicked.connect(lambda: self.tool_host_input.setText("1.1.1.1"))
        self.btn_preset_gg.clicked.connect(lambda: self.tool_host_input.setText("8.8.8.8"))
        self.btn_preset_gw.clicked.connect(self._fill_gateway_host)

    def _fill_gateway_host(self) -> None:
        gw = get_default_gateway()
        if gw:
            self.tool_host_input.setText(gw)
        else:
            self.tool_status_pill.set_status("No Gateway", "warning", self._dark, self._high_contrast)

    # ------------------------------------------------------------------ #
    # Health Checks tab
    # ------------------------------------------------------------------ #
    def run_diagnostics(self) -> None:
        self.tabs.setCurrentIndex(0)
        self._clear_findings()
        self.empty_state.hide()
        self.run_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.status_label.setText("Running diagnostics…")
        self.summary_label.setText("")

        self._worker = _DiagnosticsWorker(self._service)
        self._worker.signals.started.connect(self._on_started)
        self._worker.signals.finished.connect(self._on_finished)
        self._worker.signals.error.connect(self._on_error)
        self._worker.finished.connect(self._worker_finished)
        self._worker.start()

    def cancel_diagnostics(self) -> None:
        self.status_label.setText("Cancelling…")
        self.cancel_btn.setEnabled(False)

    def _on_started(self) -> None:
        self.status_label.setText("Running checks…")

    def _on_finished(self, result: dict) -> None:
        self._display_findings(result)
        self._update_controls(running=False)

    def _on_error(self, message: str) -> None:
        self.status_label.setText("Error")
        self.summary_label.setText(f"Diagnostics could not complete: {message}")
        self._update_controls(running=False)

    def _worker_finished(self) -> None:
        self._update_controls(running=False)

    def _update_controls(self, running: bool) -> None:
        self.run_btn.setEnabled(not running)
        self.cancel_btn.setEnabled(running)

    def _clear_findings(self) -> None:
        for i in reversed(range(self.findings_layout.count())):
            item = self.findings_layout.itemAt(i)
            widget = item.widget()
            if widget is not None and widget is not self.empty_state:
                self.findings_layout.takeAt(i)
                widget.deleteLater()

    def _display_findings(self, result: dict) -> None:
        self.empty_state.hide()
        findings = result.get("findings", [])
        summary = result.get("summary", "")
        layered = result.get("layered")
        colors = palette_dict(self._dark, self._high_contrast)
        variant_map = {"pass": "success", "warn": "warning", "fail": "error"}

        if layered:
            self.layered_verdict_label.setText(layered.get("verdict") or "")
            for layer in layered.get("layers", []):
                pill = self._diag_layer_pills.get(layer.get("id", ""))
                if pill is not None:
                    pill.set_status(
                        f"{layer.get('label')}: {layer.get('detail')}",
                        variant_map.get(layer.get("status", ""), "neutral"),
                        self._dark,
                        self._high_contrast,
                    )

        for finding in findings:
            card = make_card()
            status = finding.get("status", "fail")
            color = status_badge_color(status, colors)
            card.setStyleSheet(
                f"QFrame#card {{ border: 1px solid {colors['border']}; "
                f"border-left: 3px solid {color}; border-radius: 8px; "
                f"background-color: {colors['surface']}; }}"
            )
            layout = QVBoxLayout(card)
            layout.setContentsMargins(16, 12, 16, 12)
            layout.setSpacing(6)

            header = QHBoxLayout()
            title_lbl = QLabel(finding.get("title", "Check"))
            title_lbl.setStyleSheet("font-size: 14px; font-weight: 600;")
            pill = StatusPill(status.upper(), variant_map.get(status, "neutral"))
            pill.apply_theme(self._dark, self._high_contrast)
            header.addWidget(title_lbl)
            header.addStretch()
            header.addWidget(pill)
            layout.addLayout(header)

            obs = finding.get("observations", [])
            if obs:
                obs_lbl = QLabel("• " + "\n• ".join(obs))
                obs_lbl.setWordWrap(True)
                obs_lbl.setStyleSheet("font-size: 12px;")
                layout.addWidget(obs_lbl)

            causes = finding.get("possible_causes", [])
            if causes:
                causes_lbl = QLabel("Possible causes: " + " ".join(causes))
                causes_lbl.setWordWrap(True)
                causes_lbl.setObjectName("muted")
                causes_lbl.setStyleSheet("font-size: 11px;")
                layout.addWidget(causes_lbl)

            note = finding.get("note")
            if note:
                note_lbl = QLabel(note)
                note_lbl.setWordWrap(True)
                note_lbl.setObjectName("caption")
                layout.addWidget(note_lbl)

            self.findings_layout.insertWidget(self.findings_layout.count() - 1, card)

        self.summary_label.setText(summary)
        self.status_label.setText(f"{len(findings)} check(s) complete")

    # ------------------------------------------------------------------ #
    # DNS Benchmark tab
    # ------------------------------------------------------------------ #
    def run_dns_benchmark_async(self) -> None:
        if self._dns_worker is not None and self._dns_worker.isRunning():
            return
        self.btn_run_dns.setEnabled(False)
        self.btn_copy_dns.setEnabled(False)
        self.dns_status_label.setText("Benchmarking DNS resolvers…")
        self._dns_worker = _DnsBenchmarkWorker(self)
        self._dns_worker.finished.connect(self._on_dns_benchmark_done)
        self._dns_worker.start()

    def _on_dns_benchmark_done(self, results: list[DnsBenchmarkResult]) -> None:
        self.btn_run_dns.setEnabled(True)
        self.dns_table.setRowCount(0)
        self._fastest_dns_ip = None

        for idx, res in enumerate(results):
            row = self.dns_table.rowCount()
            self.dns_table.insertRow(row)
            avg_txt = f"{res.avg_ms:.1f} ms" if res.avg_ms is not None else "Timeout"
            minmax_txt = (
                f"{res.min_ms:.1f} / {res.max_ms:.1f} ms"
                if res.min_ms is not None and res.max_ms is not None
                else "—"
            )
            rel_txt = f"{res.success_rate:.0f}% ({res.queries_ok}/{res.queries_sent})"
            if res.avg_ms is None:
                status_txt = "Failed"
            elif idx == 0:
                status_txt = "Fastest"
                self._fastest_dns_ip = res.ip
            elif res.avg_ms <= 45.0:
                status_txt = "Good"
            else:
                status_txt = "Slow"

            for col, val in enumerate([res.name, res.ip, avg_txt, minmax_txt, rel_txt, status_txt]):
                self.dns_table.setItem(row, col, QTableWidgetItem(val))

        if self._fastest_dns_ip:
            best = results[0]
            self.dns_status_label.setText(
                f"Fastest resolver: {best.name} ({best.ip}) at {best.avg_ms:.1f} ms"
            )
            self.btn_copy_dns.setEnabled(True)
        else:
            self.dns_status_label.setText("No DNS resolvers responded.")

    def _copy_fastest_dns(self) -> None:
        if not self._fastest_dns_ip:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(self._fastest_dns_ip)
        self.btn_copy_dns.setText("Copied")
        QTimer.singleShot(1500, lambda: self.btn_copy_dns.setText("Copy Fastest DNS"))

    # ------------------------------------------------------------------ #
    # Wi-Fi Analyzer tab
    # ------------------------------------------------------------------ #
    def scan_wifi_async(self) -> None:
        if self._wifi_worker is not None and self._wifi_worker.isRunning():
            return
        self.btn_scan_wifi.setEnabled(False)
        self.btn_scan_wifi.setText("Scanning…")
        self.wifi_rec_label.setText("Scanning nearby Wi-Fi networks…")
        self._wifi_worker = _WifiScanWorker(self)
        self._wifi_worker.finished.connect(self._on_wifi_scanned)
        self._wifi_worker.start()

    def _open_location_settings(self) -> None:
        if is_windows():
            try:
                os.startfile("ms-settings:privacy-location")
            except OSError:
                pass

    def _on_wifi_scanned(self, result: dict) -> None:
        self.btn_scan_wifi.setEnabled(True)
        self.btn_scan_wifi.setText("Scan Wi-Fi")
        self.wifi_table.setRowCount(0)

        if not result.get("available"):
            self.wifi_rec_label.setText(result.get("error") or "Wi-Fi scan unavailable.")
            self.btn_open_location_settings.setVisible(bool(result.get("location_permission_required")))
            return

        self.btn_open_location_settings.hide()

        networks = result.get("networks", [])
        rec = result.get("recommendation", {})
        self.wifi_rec_label.setText(rec.get("summary") or f"Found {len(networks)} nearby AP(s).")

        colors = palette_dict(self._dark, self._high_contrast)
        for net in networks:
            row = self.wifi_table.rowCount()
            self.wifi_table.insertRow(row)
            sig = net.signal_percent
            vals = [
                net.ssid,
                f"{sig}%",
                str(net.channel) if net.channel is not None else "—",
                net.band,
                net.radio_type,
                net.bssid or "—",
            ]
            for col, val in enumerate(vals):
                item = QTableWidgetItem(val)
                if col == 1:
                    col_hex = colors["success"] if sig >= 70 else (colors["warning"] if sig >= 45 else colors["error"])
                    item.setForeground(QColor(col_hex))
                self.wifi_table.setItem(row, col, item)

    # ------------------------------------------------------------------ #
    # Network Tools tab
    # ------------------------------------------------------------------ #
    def _run_net_tool(self, mode: str) -> None:
        host = self.tool_host_input.text().strip()
        if not host:
            self.tool_status_pill.set_status("Missing host", "warning", self._dark, self._high_contrast)
            self.trace_table.hide()
            self.tool_output_label.show()
            self.tool_output_label.setText("Please enter a hostname or IP address.")
            return
        if self._tool_worker is not None and self._tool_worker.isRunning():
            return
        self.btn_tool_ping.setEnabled(False)
        self.btn_tool_trace.setEnabled(False)
        self.btn_tool_port.setEnabled(False)
        self.trace_table.hide()
        self.tool_output_label.show()
        self.tool_status_pill.set_status("Running…", "info", self._dark, self._high_contrast)
        self.tool_output_label.setText(f"Running {mode} check against {host}…")
        self._tool_worker = _NetToolWorker(
            mode=mode,
            host=host,
            count=self.tool_count_spin.value(),
            port=self.tool_port_spin.value(),
            parent=self,
        )
        self._tool_worker.finished.connect(self._on_net_tool_done)
        self._tool_worker.start()

    def _display_trace_hops(self, host: str, data: dict) -> None:
        hops = data.get("hops", [])
        if not hops:
            self.trace_table.hide()
            self.tool_output_label.show()
            self.tool_status_pill.set_status("Failed", "error", self._dark, self._high_contrast)
            self.tool_output_label.setText(data.get("error") or f"No traceroute hops recorded for {host}.")
            return

        self.tool_status_pill.set_status(f"{len(hops)} hops", "success", self._dark, self._high_contrast)
        self.tool_output_label.hide()
        self.trace_table.setRowCount(0)
        for hop in hops:
            row = self.trace_table.rowCount()
            self.trace_table.insertRow(row)
            rtts = hop.get("rtt_ms") or []
            avg_txt = f"{sum(rtts) / len(rtts):.1f} ms" if rtts else "* (timeout)"
            samples_txt = ", ".join(f"{r:.0f} ms" for r in rtts) if rtts else "—"
            vals = [
                str(hop.get("hop", "")),
                str(hop.get("ip") or "*"),
                str(hop.get("host") or "—"),
                avg_txt,
                samples_txt,
            ]
            for col, val in enumerate(vals):
                self.trace_table.setItem(row, col, QTableWidgetItem(val))
        self.trace_table.show()

    def _on_net_tool_done(self, payload: dict) -> None:
        self.btn_tool_ping.setEnabled(True)
        self.btn_tool_trace.setEnabled(True)
        self.btn_tool_port.setEnabled(True)
        mode = payload.get("mode")
        host = payload.get("host")
        data = payload.get("data", {})

        if mode == "trace":
            self._display_trace_hops(host, data)
            return

        self.trace_table.hide()
        self.tool_output_label.show()

        if mode == "ping":
            if data.get("success"):
                self.tool_status_pill.set_status("Reachable", "success", self._dark, self._high_contrast)
                summary = (
                    f"Host: {host}\n"
                    f"Sent: {data.get('packets_sent')}  Received: {data.get('packets_received')}  "
                    f"Loss: {data.get('packet_loss_percent', 0.0):.1f}%\n"
                    f"Min: {data.get('min_ms', 0.0):.1f} ms  Avg: {data.get('avg_ms', 0.0):.1f} ms  "
                    f"Max: {data.get('max_ms', 0.0):.1f} ms  Jitter: {data.get('jitter_ms', 0.0):.1f} ms"
                )
                self.tool_output_label.setText(summary)
            else:
                self.tool_status_pill.set_status("Unreachable", "error", self._dark, self._high_contrast)
                self.tool_output_label.setText(
                    data.get("error") or data.get("raw") or f"No reply from {host}"
                )
        else:
            port = payload.get("port")
            if data.get("open"):
                self.tool_status_pill.set_status("Open", "success", self._dark, self._high_contrast)
                self.tool_output_label.setText(
                    f"TCP {host}:{port} is OPEN (connect latency: {data.get('latency_ms', 0.0):.1f} ms)"
                )
            else:
                self.tool_status_pill.set_status("Closed / Filtered", "error", self._dark, self._high_contrast)
                self.tool_output_label.setText(
                    f"TCP {host}:{port} failed: {data.get('error') or 'unreachable'}"
                )

    def _flush_dns_async(self) -> None:
        if self._flush_worker is not None and self._flush_worker.isRunning():
            return
        self.btn_flush_dns.setEnabled(False)
        self.trace_table.hide()
        self.tool_output_label.show()
        self.tool_status_pill.set_status("Flushing…", "info", self._dark, self._high_contrast)
        self.tool_output_label.setText("Flushing Windows DNS resolver cache…")
        self._flush_worker = _DnsFlushWorker(self)
        self._flush_worker.finished.connect(self._on_flush_done)
        self._flush_worker.start()

    def _on_flush_done(self, res: dict) -> None:
        self.btn_flush_dns.setEnabled(True)
        if res.get("success"):
            self.tool_status_pill.set_status("Flushed", "success", self._dark, self._high_contrast)
        else:
            self.tool_status_pill.set_status("Failed", "error", self._dark, self._high_contrast)
        self.tool_output_label.setText(res.get("message") or "")

    def apply_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        colors = palette_dict(dark, high_contrast)
        self.status_label.setStyleSheet(f"color: {colors['text_muted']}; font-size: 12px;")
        self.summary_label.setStyleSheet(f"color: {colors['text_muted']}; font-size: 12px;")
        self.tool_status_pill.apply_theme(dark, high_contrast)
        for pill in self._diag_layer_pills.values():
            pill.apply_theme(dark, high_contrast)
