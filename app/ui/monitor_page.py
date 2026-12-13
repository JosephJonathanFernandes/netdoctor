"""Network Monitor page: live throughput + latency/outage charts, active apps, and LAN scanner."""

from __future__ import annotations

from collections import deque

import psutil
from matplotlib.ticker import MaxNLocator
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.services.lan_scanner import scan_lan_devices, send_wake_on_lan
from app.services.network_insights import get_active_app_connections
from app.ui.chart import MplCanvas
from app.ui.theme import make_card, make_flat_card
from app.ui.widgets import MetricTile
from app.utils.formatting import format_bits_per_sec, format_bytes, format_ms
from app.workers.monitoring_worker import MonitoringWorker


class _ActiveAppsWorker(QThread):
    loaded = Signal(list)

    def run(self) -> None:
        self.loaded.emit(get_active_app_connections())


class _LanScanWorker(QThread):
    loaded = Signal(list)

    def run(self) -> None:
        self.loaded.emit(scan_lan_devices(quick=False))


class MonitorPage(QWidget):
    sample_received = Signal(dict)
    mini_hud_requested = Signal()

    def __init__(self, interval_seconds: float = 2.0, parent=None):
        super().__init__(parent)
        self._interval = interval_seconds
        self._worker: MonitoringWorker | None = None
        self._apps_worker: _ActiveAppsWorker | None = None
        self._lan_worker: _LanScanWorker | None = None
        self._all_apps: list[dict] = []
        self._lan_devices: list[dict] = []
        self._running = False
        self._dark = True
        self._high_contrast = False

        max_points = 200
        self._times: deque[float] = deque(maxlen=max_points)
        self._download_bps: deque[float | None] = deque(maxlen=max_points)
        self._upload_bps: deque[float | None] = deque(maxlen=max_points)
        self._latency_ms: deque[float | None] = deque(maxlen=max_points)
        self._t0: float | None = None

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)

        # Header with adapter selector, interval, and Start/Stop
        header = QHBoxLayout()
        header.setSpacing(10)
        header_col = QVBoxLayout()
        header_col.setSpacing(2)
        title = QLabel("Network Monitor")
        title.setObjectName("h1")
        subtitle = QLabel("Real-time traffic, latency drops, active app sockets, and LAN devices")
        subtitle.setObjectName("muted")
        header_col.addWidget(title)
        header_col.addWidget(subtitle)
        header.addLayout(header_col)
        header.addStretch()

        self.interface_combo = QComboBox()
        self.interface_combo.addItem("All Interfaces", None)
        try:
            for name, st in psutil.net_if_stats().items():
                if st.isup:
                    self.interface_combo.addItem(name, name)
        except Exception:
            pass
        self.interface_combo.setMinimumWidth(150)

        self.interval_label = QLabel("Interval")
        self.interval_label.setObjectName("muted")
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(1, 60)
        self.interval_spin.setValue(max(1, int(self._interval)))
        self.interval_spin.setSuffix(" s")
        self.interval_spin.setToolTip("Sampling interval")

        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.setEnabled(False)
        self.stop_btn.setCursor(Qt.PointingHandCursor)

        self.start_btn = QPushButton("Start Monitoring")
        self.start_btn.setObjectName("primary")
        self.start_btn.setCursor(Qt.PointingHandCursor)

        self.mini_hud_btn = QPushButton("Mini HUD")
        self.mini_hud_btn.setObjectName("ghost")
        self.mini_hud_btn.setToolTip("Toggle floating always-on-top Mini Speed HUD (Ctrl+M)")
        self.mini_hud_btn.setCursor(Qt.PointingHandCursor)
        self.mini_hud_btn.clicked.connect(self.mini_hud_requested.emit)

        header.addWidget(self.mini_hud_btn)
        header.addWidget(self.interface_combo)
        header.addWidget(self.interval_label)
        header.addWidget(self.interval_spin)
        header.addWidget(self.stop_btn)
        header.addWidget(self.start_btn)
        root.addLayout(header)

        # Tabs: Live Traffic | Active Apps | LAN Devices
        self.tabs = QTabWidget()

        # Tab 1: Live Traffic
        traffic_tab = QWidget()
        traffic_layout = QVBoxLayout(traffic_tab)
        traffic_layout.setContentsMargins(0, 6, 0, 0)
        traffic_layout.setSpacing(14)

        metrics = QGridLayout()
        metrics.setSpacing(12)
        self.tile_sent = MetricTile("Bytes sent")
        self.tile_recv = MetricTile("Bytes received")
        self.tile_up = MetricTile("Upload rate")
        self.tile_down = MetricTile("Download rate")
        self.tile_latency = MetricTile("Latency")
        self.tile_status = MetricTile("Connection")
        metrics.addWidget(self.tile_sent, 0, 0)
        metrics.addWidget(self.tile_recv, 0, 1)
        metrics.addWidget(self.tile_up, 0, 2)
        metrics.addWidget(self.tile_down, 1, 0)
        metrics.addWidget(self.tile_latency, 1, 1)
        metrics.addWidget(self.tile_status, 1, 2)
        for c in range(3):
            metrics.setColumnStretch(c, 1)
        traffic_layout.addLayout(metrics)

        chart_card = make_card()
        chart_layout = QVBoxLayout(chart_card)
        chart_layout.setContentsMargins(18, 16, 18, 16)
        chart_layout.setSpacing(10)

        chart_hdr = QHBoxLayout()
        ctitle = QLabel("Live throughput & latency")
        ctitle.setObjectName("h2")
        self.lbl_live_stats = QLabel("Latency Avg: — • Max: — • Uptime: 100%")
        self.lbl_live_stats.setObjectName("caption")
        chart_hdr.addWidget(ctitle)
        chart_hdr.addStretch()
        chart_hdr.addWidget(self.lbl_live_stats)
        chart_layout.addLayout(chart_hdr)

        self.chart = MplCanvas(width=9, height=4.4, dark=True)
        self.chart.setMinimumHeight(270)
        self.chart_empty = QLabel("Click Start Monitoring to stream live interface throughput & ping latency.")
        self.chart_empty.setObjectName("muted")
        self.chart_empty.setAlignment(Qt.AlignCenter)
        chart_layout.addWidget(self.chart, 1)
        chart_layout.addWidget(self.chart_empty, 1)
        self.chart.hide()
        traffic_layout.addWidget(chart_card, 1)

        note = QLabel(
            "Counters reflect interface traffic (local + internet); bottom chart tracks ping latency & drops to 1.1.1.1."
        )
        note.setObjectName("caption")
        traffic_layout.addWidget(note)
        self.tabs.addTab(traffic_tab, "Live Traffic")

        # Tab 2: Active Apps
        apps_tab = QWidget()
        apps_layout = QVBoxLayout(apps_tab)
        apps_layout.setContentsMargins(0, 6, 0, 0)
        apps_layout.setSpacing(12)

        apps_bar = make_flat_card()
        apps_bar_l = QHBoxLayout(apps_bar)
        apps_bar_l.setContentsMargins(14, 9, 14, 9)
        apps_bar_l.setSpacing(10)
        self.apps_filter = QLineEdit()
        self.apps_filter.setPlaceholderText("Filter by application name or endpoint…")
        self.apps_filter.setMinimumWidth(240)
        self.btn_refresh_apps = QPushButton("Refresh")
        self.btn_refresh_apps.setCursor(Qt.PointingHandCursor)
        self.apps_count_lbl = QLabel("0 processes")
        self.apps_count_lbl.setObjectName("muted")
        apps_bar_l.addWidget(self.apps_filter, 1)
        apps_bar_l.addWidget(self.apps_count_lbl)
        apps_bar_l.addWidget(self.btn_refresh_apps)
        apps_layout.addWidget(apps_bar)

        self.apps_table = QTableWidget(0, 5)
        self.apps_table.setHorizontalHeaderLabels([
            "Application", "PID", "Established", "Total Sockets", "Sample Remote Endpoint"
        ])
        self.apps_table.verticalHeader().setVisible(False)
        self.apps_table.verticalHeader().setDefaultSectionSize(34)
        self.apps_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.apps_table.setAlternatingRowColors(True)
        self.apps_table.setShowGrid(False)
        self.apps_table.setEditTriggers(QTableWidget.NoEditTriggers)
        apps_layout.addWidget(self.apps_table, 1)
        self.tabs.addTab(apps_tab, "Active Apps")

        # Tab 3: LAN Devices
        lan_tab = QWidget()
        lan_layout = QVBoxLayout(lan_tab)
        lan_layout.setContentsMargins(0, 6, 0, 0)
        lan_layout.setSpacing(12)

        lan_bar = make_flat_card()
        lan_bar_l = QHBoxLayout(lan_bar)
        lan_bar_l.setContentsMargins(14, 9, 14, 9)
        lan_bar_l.setSpacing(10)
        self.lan_filter = QLineEdit()
        self.lan_filter.setPlaceholderText("Filter by IP, hostname, vendor, or MAC…")
        self.lan_filter.setMinimumWidth(240)
        self.lan_count_lbl = QLabel("0 devices")
        self.lan_count_lbl.setObjectName("muted")
        self.btn_copy_lan_ip = QPushButton("Copy IP")
        self.btn_copy_lan_ip.setEnabled(False)
        self.btn_copy_lan_ip.setCursor(Qt.PointingHandCursor)
        self.btn_wol = QPushButton("Wake Device (WoL)")
        self.btn_wol.setEnabled(False)
        self.btn_wol.setCursor(Qt.PointingHandCursor)
        self.btn_scan_lan = QPushButton("Scan Network")
        self.btn_scan_lan.setObjectName("primary")
        self.btn_scan_lan.setCursor(Qt.PointingHandCursor)
        lan_bar_l.addWidget(self.lan_filter, 1)
        lan_bar_l.addWidget(self.lan_count_lbl)
        lan_bar_l.addWidget(self.btn_copy_lan_ip)
        lan_bar_l.addWidget(self.btn_wol)
        lan_bar_l.addWidget(self.btn_scan_lan)
        lan_layout.addWidget(lan_bar)

        self.lan_table = QTableWidget(0, 5)
        self.lan_table.setHorizontalHeaderLabels([
            "IP Address", "Hostname", "Vendor", "MAC Address", "Role"
        ])
        self.lan_table.verticalHeader().setVisible(False)
        self.lan_table.verticalHeader().setDefaultSectionSize(34)
        self.lan_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.lan_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.lan_table.setSelectionMode(QTableWidget.SingleSelection)
        self.lan_table.setAlternatingRowColors(True)
        self.lan_table.setShowGrid(False)
        self.lan_table.setEditTriggers(QTableWidget.NoEditTriggers)
        lan_layout.addWidget(self.lan_table, 1)
        self.tabs.addTab(lan_tab, "LAN Devices")

        root.addWidget(self.tabs, 1)

        self.start_btn.clicked.connect(self.start_monitoring)
        self.stop_btn.clicked.connect(self.stop_monitoring)
        self.interval_spin.valueChanged.connect(self._on_interval_changed)
        self.btn_refresh_apps.clicked.connect(self.refresh_active_apps)
        self.apps_filter.textChanged.connect(self._render_apps_table)
        self.btn_scan_lan.clicked.connect(self.scan_lan)
        self.btn_copy_lan_ip.clicked.connect(self._copy_selected_lan_ip)
        self.btn_wol.clicked.connect(self._wake_selected_device)
        self.lan_table.selectionModel().selectionChanged.connect(self._on_lan_selection_changed)
        self.lan_filter.textChanged.connect(self._render_lan_table)
        self.tabs.currentChanged.connect(self._on_tab_changed)

    def _on_tab_changed(self, idx: int) -> None:
        if idx == 1 and not self._all_apps:
            self.refresh_active_apps()
        elif idx == 2 and not self._lan_devices:
            self.scan_lan()

    def refresh_active_apps(self) -> None:
        if self._apps_worker is not None and self._apps_worker.isRunning():
            return
        self.btn_refresh_apps.setEnabled(False)
        self.btn_refresh_apps.setText("Refreshing…")
        self._apps_worker = _ActiveAppsWorker(self)
        self._apps_worker.loaded.connect(self._on_apps_loaded)
        self._apps_worker.start()

    def _on_apps_loaded(self, rows: list[dict]) -> None:
        self.btn_refresh_apps.setEnabled(True)
        self.btn_refresh_apps.setText("Refresh")
        self._all_apps = rows
        self._render_apps_table()

    def _render_apps_table(self) -> None:
        needle = self.apps_filter.text().strip().lower()
        filtered = [
            r for r in self._all_apps
            if not needle
            or needle in (r.get("name") or "").lower()
            or needle in (r.get("remote_sample") or "").lower()
        ]
        self.apps_count_lbl.setText(f"{len(filtered)} process(es)")
        self.apps_table.setRowCount(0)
        for item in filtered:
            row = self.apps_table.rowCount()
            self.apps_table.insertRow(row)
            vals = [
                str(item.get("name") or ""),
                str(item.get("pid") or 0),
                str(item.get("established") or 0),
                str(item.get("total") or 0),
                str(item.get("remote_sample") or "—"),
            ]
            for col, val in enumerate(vals):
                self.apps_table.setItem(row, col, QTableWidgetItem(val))

    def scan_lan(self) -> None:
        if self._lan_worker is not None and self._lan_worker.isRunning():
            return
        self.btn_scan_lan.setEnabled(False)
        self.btn_scan_lan.setText("Scanning…")
        self._lan_worker = _LanScanWorker(self)
        self._lan_worker.loaded.connect(self._on_lan_scanned)
        self._lan_worker.start()

    def _on_lan_scanned(self, devices: list[dict]) -> None:
        self.btn_scan_lan.setEnabled(True)
        self.btn_scan_lan.setText("Scan Network")
        self._lan_devices = devices
        self._render_lan_table()

    def _render_lan_table(self) -> None:
        needle = self.lan_filter.text().strip().lower()
        filtered = [
            d for d in self._lan_devices
            if not needle
            or needle in (d.get("ip") or "").lower()
            or needle in (d.get("hostname") or "").lower()
            or needle in (d.get("vendor") or "").lower()
            or needle in (d.get("mac") or "").lower()
            or needle in (d.get("role") or "").lower()
        ]
        self.lan_count_lbl.setText(f"{len(filtered)} device(s)")
        self.lan_table.setRowCount(0)
        for dev in filtered:
            row = self.lan_table.rowCount()
            self.lan_table.insertRow(row)
            vals = [
                str(dev.get("ip") or "—"),
                str(dev.get("hostname") or "—"),
                str(dev.get("vendor") or "Unknown"),
                str(dev.get("mac") or "—"),
                str(dev.get("role") or "Device"),
            ]
            for col, val in enumerate(vals):
                self.lan_table.setItem(row, col, QTableWidgetItem(val))
        self._on_lan_selection_changed()

    def _on_lan_selection_changed(self) -> None:
        rows = self.lan_table.selectionModel().selectedRows()
        if not rows:
            self.btn_copy_lan_ip.setEnabled(False)
            self.btn_wol.setEnabled(False)
            return
        row = rows[0].row()
        ip_item = self.lan_table.item(row, 0)
        mac_item = self.lan_table.item(row, 3)
        ip_txt = ip_item.text().strip() if ip_item else ""
        mac_txt = mac_item.text().strip() if mac_item else ""
        self.btn_copy_lan_ip.setEnabled(bool(ip_txt and ip_txt != "—"))
        self.btn_wol.setEnabled(bool(mac_txt and mac_txt != "—"))

    def _copy_selected_lan_ip(self) -> None:
        rows = self.lan_table.selectionModel().selectedRows()
        if not rows:
            return
        ip_item = self.lan_table.item(rows[0].row(), 0)
        if ip_item is None:
            return
        ip_txt = ip_item.text().strip()
        cb = QApplication.clipboard()
        if cb is not None and ip_txt:
            cb.setText(ip_txt)
        self.btn_copy_lan_ip.setText("Copied")
        QTimer.singleShot(1500, lambda: self.btn_copy_lan_ip.setText("Copy IP"))

    def _wake_selected_device(self) -> None:
        rows = self.lan_table.selectionModel().selectedRows()
        if not rows:
            return
        mac_item = self.lan_table.item(rows[0].row(), 3)
        if mac_item is None:
            return
        mac = mac_item.text().strip()
        res = send_wake_on_lan(mac)
        if res.get("success"):
            self.lan_count_lbl.setText(f"Sent WoL to {mac}")
        else:
            QMessageBox.warning(self, "Wake-on-LAN Failed", res.get("message") or "Unknown error")

    def start_monitoring(self) -> None:
        if self._running:
            return
        self._running = True
        self._reset_chart_data()
        self._t0 = None

        iface = self.interface_combo.currentData()
        self._worker = MonitoringWorker(
            interval_seconds=float(self.interval_spin.value()),
            interface_name=iface,
        )
        self._worker.signals.sample.connect(self._on_sample)
        self._worker.signals.error.connect(self._on_error)
        self._worker.signals.started.connect(self._on_started)
        self._worker.signals.stopped.connect(self._on_stopped)
        self._worker.start()

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.interval_spin.setEnabled(False)
        self.interface_combo.setEnabled(False)
        self.tile_status.set_value("Starting…", "connecting")
        self.chart_empty.hide()
        self.chart.show()

    def stop_monitoring(self) -> None:
        if not self._running or self._worker is None:
            return
        self._worker.stop()
        self.stop_btn.setEnabled(False)

    def _on_started(self) -> None:
        self.tile_status.set_value("Active", "monitoring")

    def _on_sample(self, sample: dict) -> None:
        now = sample.get("timestamp")
        if self._t0 is None:
            self._t0 = now
        elapsed = (now - self._t0) if self._t0 else 0

        self._times.append(elapsed)
        up = sample.get("upload_bps")
        down = sample.get("download_bps")
        lat = sample.get("latency_ms")
        self._upload_bps.append(up)
        self._download_bps.append(down)
        self._latency_ms.append(lat)

        self.tile_sent.set_value(format_bytes(sample.get("bytes_sent")), "interface total")
        self.tile_recv.set_value(format_bytes(sample.get("bytes_recv")), "interface total")
        self.tile_up.set_value(format_bits_per_sec(up), "interface upload")
        self.tile_down.set_value(format_bits_per_sec(down), "interface download")
        self.tile_latency.set_value(format_ms(lat), "to 1.1.1.1 (best effort)")
        outages = sample.get("outage_count", 0)
        if lat is None:
            self.tile_status.set_value("Drop", f"timeout ({outages} drops)")
        else:
            self.tile_status.set_value("Active", f"{outages} ping drops" if outages else "monitoring")

        valid_lats = [v for v in self._latency_ms if v is not None]
        total_pts = len(self._latency_ms)
        uptime_pct = (len(valid_lats) / total_pts * 100.0) if total_pts else 100.0
        if valid_lats:
            avg_lat = sum(valid_lats) / len(valid_lats)
            max_lat = max(valid_lats)
            self.lbl_live_stats.setText(
                f"Latency Avg: {avg_lat:.1f} ms • Max: {max_lat:.1f} ms • Uptime: {uptime_pct:.0f}%"
            )
        else:
            self.lbl_live_stats.setText(f"Latency Avg: — • Max: — • Uptime: {uptime_pct:.0f}%")

        self._refresh_chart()
        self.sample_received.emit(sample)

    def _on_error(self, message: str) -> None:
        self.tile_status.set_value("Error", message)
        self.stop_monitoring()

    def _on_stopped(self) -> None:
        self._running = False
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.interval_spin.setEnabled(True)
        self.interface_combo.setEnabled(True)
        self.tile_status.set_value("Stopped", "monitoring ended")

    def _on_interval_changed(self, value: int) -> None:
        self._interval = float(value)
        if self._worker is not None:
            self._worker.interval_seconds = self._interval

    def _reset_chart_data(self) -> None:
        self._times.clear()
        self._download_bps.clear()
        self._upload_bps.clear()
        self._latency_ms.clear()
        self._t0 = None
        self.lbl_live_stats.setText("Latency Avg: — • Max: — • Uptime: 100%")
        self.chart.figure.clear()
        self.chart._axes = self.chart.figure.add_subplot(111)
        self.chart.plot_empty("Waiting for samples…")

    @staticmethod
    def _style_axis(ax, colors: dict, show_x: bool = False) -> None:
        ax.set_facecolor("none")
        ax.grid(True, axis="y", color=colors["border"], linestyle="--", linewidth=0.6, alpha=0.45)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_color(colors["border"])
        ax.spines["bottom"].set_color(colors["border"])
        ax.tick_params(axis="x", colors=colors["text_muted"], labelsize=8)
        ax.tick_params(axis="y", colors=colors["text_muted"], labelsize=8, length=0)
        ax.yaxis.set_major_locator(MaxNLocator(4, integer=False))
        if not show_x:
            ax.set_xticks([])

    def _refresh_chart(self) -> None:
        if not self._times:
            return
        self.chart_empty.hide()
        self.chart.show()
        xs = list(self._times)
        down_mbps = [(b or 0) / 1_000_000.0 for b in self._download_bps]
        up_mbps = [(b or 0) / 1_000_000.0 for b in self._upload_bps]
        colors = self.chart._colors

        fig = self.chart.figure
        fig.clear()
        ax1 = fig.add_subplot(211)
        ax2 = fig.add_subplot(212, sharex=ax1)
        self.chart._axes = ax1

        ax1.plot(xs, down_mbps, color=colors["accent"], linewidth=2.0, label="Download (Mbps)")
        ax1.plot(xs, up_mbps, color=colors["success"], linewidth=2.0, label="Upload (Mbps)")
        if len(xs) >= 2:
            ax1.fill_between(xs, down_mbps, color=colors["accent"], alpha=0.12)
            ax1.fill_between(xs, up_mbps, color=colors["success"], alpha=0.10)
        ax1.set_ylabel("Mbps", color=colors["text_muted"], fontsize=8)
        ax1.legend(fontsize=8, frameon=False, loc="upper left", labelcolor=colors["text_muted"])
        self._style_axis(ax1, colors, show_x=False)

        # Bottom subplot: live latency + red drop markers
        lat_xs = [x for x, v in zip(xs, self._latency_ms, strict=True) if v is not None]
        lat_ys = [float(v) for v in self._latency_ms if v is not None]
        drop_xs = [x for x, v in zip(xs, self._latency_ms, strict=True) if v is None]
        if lat_xs:
            ax2.plot(lat_xs, lat_ys, color=colors["warning"], linewidth=1.8, label="Latency (ms)")
            if len(lat_xs) >= 2:
                ax2.fill_between(lat_xs, lat_ys, color=colors["warning"], alpha=0.12)
        for dx in drop_xs:
            ax2.axvline(dx, color=colors["error"], linestyle=":", linewidth=1.2, alpha=0.85)
        ax2.set_ylabel("ms", color=colors["text_muted"], fontsize=8)
        ax2.set_xlabel("Elapsed (s)", color=colors["text_muted"], fontsize=8)
        self._style_axis(ax2, colors, show_x=True)

        fig.tight_layout()
        self.chart.draw()

    def set_interval(self, seconds: float) -> None:
        self.interval_spin.setValue(int(seconds))

    def apply_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        self.chart.set_theme(dark, high_contrast)
        if self._times:
            self._refresh_chart()
