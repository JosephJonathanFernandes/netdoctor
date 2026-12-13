"""Dashboard page: at-a-glance network health, connection context, and readiness."""

from __future__ import annotations

from datetime import UTC, datetime

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.database.repository import SpeedTestRepository
from app.services.diagnostics import DiagnosticsService
from app.services.health_score import HealthScoreService
from app.services.network_insights import (
    assess_activity_readiness,
    compute_isp_plan_compliance,
    get_local_network_summary,
)
from app.services.recommendations import RecommendationsEngine
from app.ui.chart import MplCanvas
from app.ui.theme import make_card, make_flat_card, palette_dict, status_badge_color
from app.ui.widgets import HealthRingWidget, StatCard, StatusPill
from app.utils.settings import Settings


class _NetworkContextWorker(QThread):
    """Background worker to fetch local adapter info and public IP/ISP."""

    loaded = Signal(dict)

    def run(self) -> None:
        summary = get_local_network_summary(fetch_public_ip=True)
        self.loaded.emit(summary)


class _LayeredDiagnosisWorker(QThread):
    """Background worker to localize slow internet across Wi-Fi, Gateway, DNS, and Internet."""

    completed = Signal(dict)

    def run(self) -> None:
        result = DiagnosticsService(timeout=4.0).run_layered_diagnosis()
        self.completed.emit(result)


class DashboardPage(QWidget):
    request_speed_test = None

    def __init__(self, settings: Settings | None = None, parent=None):
        super().__init__(parent)
        self._settings = settings
        self._repo = SpeedTestRepository()
        self._health = HealthScoreService()
        self._engine = RecommendationsEngine()
        self._dark = True
        self._high_contrast = False
        self._monitoring_active = False
        self._session_start = datetime.now(UTC)
        self._previous_score: int | None = None
        self._ctx_worker: _NetworkContextWorker | None = None
        self._diag_worker: _LayeredDiagnosisWorker | None = None

        self._build_ui()
        self.refresh()
        self._refresh_network_context()
        self._diag_timer = QTimer(self)
        self._diag_timer.setSingleShot(True)
        self._diag_timer.timeout.connect(self._refresh_layered_diagnosis)
        self._diag_timer.start(400)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 16)
        root.setSpacing(10)

        # Header with right-aligned status pill + primary action
        header = QHBoxLayout()
        header.setSpacing(12)
        header_col = QVBoxLayout()
        header_col.setSpacing(2)
        title = QLabel("Dashboard")
        title.setObjectName("h1")
        subtitle = QLabel("Layered network diagnosis, health score, and speed insights")
        subtitle.setObjectName("muted")
        header_col.addWidget(title)
        header_col.addWidget(subtitle)
        header.addLayout(header_col)
        header.addStretch()

        self.status_indicator = StatusPill("Ready", "neutral")
        self.run_btn = QPushButton("Run Speed Test")
        self.run_btn.setObjectName("primary")
        self.run_btn.setCursor(Qt.PointingHandCursor)
        header.addWidget(self.status_indicator)
        header.addWidget(self.run_btn)
        root.addLayout(header)

        # Connection context strip (populated asynchronously)
        ctx_card = make_flat_card()
        ctx_layout = QHBoxLayout(ctx_card)
        ctx_layout.setContentsMargins(16, 9, 16, 9)
        ctx_layout.setSpacing(20)
        self.ctx_iface = QLabel("Adapter: detecting…")
        self.ctx_wifi = QLabel("Wi-Fi: —")
        self.ctx_local_ip = QLabel("Local IP: —")
        self.ctx_public_ip = QLabel("Public IP: checking…")
        for lbl in (self.ctx_iface, self.ctx_wifi, self.ctx_local_ip, self.ctx_public_ip):
            lbl.setObjectName("muted")
            lbl.setStyleSheet("font-size: 12px; font-weight: 500;")
        ctx_layout.addWidget(self.ctx_iface)
        ctx_layout.addWidget(self.ctx_wifi)
        ctx_layout.addWidget(self.ctx_local_ip)
        ctx_layout.addWidget(self.ctx_public_ip)
        ctx_layout.addStretch()
        self.btn_refresh_ctx = QPushButton("Refresh")
        self.btn_refresh_ctx.setCursor(Qt.PointingHandCursor)
        self.btn_refresh_ctx.setToolTip("Refresh adapter, Wi-Fi signal, and public IP")
        self.btn_refresh_ctx.clicked.connect(self._refresh_network_context)
        ctx_layout.addWidget(self.btn_refresh_ctx)
        root.addWidget(ctx_card)

        # Layered "Why is my internet slow?" diagnosis card
        self.layered_card = make_card()
        layered_layout = QVBoxLayout(self.layered_card)
        layered_layout.setContentsMargins(18, 12, 18, 12)
        layered_layout.setSpacing(8)

        layered_hdr = QHBoxLayout()
        layered_hdr.setSpacing(10)
        layered_title = QLabel("Why is my internet slow?")
        layered_title.setObjectName("h2")
        self.diag_status_pill = StatusPill("Checking…", "neutral")
        self.btn_diagnose_now = QPushButton("Diagnose Now")
        self.btn_diagnose_now.setCursor(Qt.PointingHandCursor)
        self.btn_diagnose_now.setToolTip("Pinpoint slowdowns across Wi-Fi, Gateway, DNS, and Internet")
        self.btn_diagnose_now.clicked.connect(self._refresh_layered_diagnosis)
        layered_hdr.addWidget(layered_title)
        layered_hdr.addWidget(self.diag_status_pill)
        layered_hdr.addStretch()
        layered_hdr.addWidget(self.btn_diagnose_now)
        layered_layout.addLayout(layered_hdr)

        layers_row = QHBoxLayout()
        layers_row.setSpacing(8)
        self._layer_pills: dict[str, StatusPill] = {}
        layer_defs = [
            ("wifi", "1. Wi-Fi / Link: —"),
            ("gateway", "2. Gateway: —"),
            ("dns", "3. DNS: —"),
            ("internet", "4. Internet: —"),
        ]
        for idx, (lid, text) in enumerate(layer_defs):
            pill = StatusPill(text, "neutral")
            self._layer_pills[lid] = pill
            layers_row.addWidget(pill)
            if idx < len(layer_defs) - 1:
                arrow = QLabel("→")
                arrow.setObjectName("caption")
                layers_row.addWidget(arrow)
        layers_row.addStretch()
        layered_layout.addLayout(layers_row)

        self.diag_verdict_label = QLabel(
            "Checking Wi-Fi link, local gateway latency, DNS lookup speed, and upstream internet reachability…"
        )
        self.diag_verdict_label.setObjectName("muted")
        self.diag_verdict_label.setWordWrap(True)
        layered_layout.addWidget(self.diag_verdict_label)
        root.addWidget(self.layered_card)

        # Top KPI row
        stats = QGridLayout()
        stats.setSpacing(12)
        self.card_status = StatCard("Connection", "No tests", "Run a speed test", icon="network")
        self.card_download = StatCard("Last download", "n/a", "Most recent test", icon="download")
        self.card_upload = StatCard("Last upload", "n/a", "Most recent test", icon="upload")
        self.card_latency = StatCard("Latency", "n/a", "Latest measurement", icon="latency")
        stats.addWidget(self.card_status, 0, 0)
        stats.addWidget(self.card_download, 0, 1)
        stats.addWidget(self.card_upload, 0, 2)
        stats.addWidget(self.card_latency, 0, 3)
        for c in range(4):
            stats.setColumnStretch(c, 1)
        root.addLayout(stats)

        # Main 2-column body: left (Health + Readiness + Recent Tests), right (Health Trend Chart)
        body = QHBoxLayout()
        body.setSpacing(16)

        left_col = QVBoxLayout()
        left_col.setSpacing(14)

        # Health score card
        self.health_card = make_card()
        health_layout = QVBoxLayout(self.health_card)
        health_layout.setContentsMargins(18, 16, 18, 16)
        health_layout.setSpacing(8)

        health_hdr = QHBoxLayout()
        self.health_title = QLabel("Internet health score")
        self.health_title.setObjectName("h2")
        self.bufferbloat_pill = StatusPill("", "neutral")
        self.bufferbloat_pill.hide()
        self.plan_pill = StatusPill("", "info")
        self.plan_pill.hide()
        uptime_prefix = QLabel("Uptime")
        uptime_prefix.setObjectName("caption")
        self.uptime_value = QLabel("00:00:00")
        self.uptime_value.setObjectName("muted")
        self.uptime_value.setStyleSheet("font-size: 12px; font-weight: 600;")
        health_hdr.addWidget(self.health_title)
        health_hdr.addSpacing(8)
        health_hdr.addWidget(self.bufferbloat_pill)
        health_hdr.addWidget(self.plan_pill)
        health_hdr.addStretch()
        health_hdr.addWidget(uptime_prefix)
        health_hdr.addWidget(self.uptime_value)
        health_layout.addLayout(health_hdr)

        health_body = QHBoxLayout()
        health_body.setSpacing(14)
        self.health_ring = HealthRingWidget()
        health_body.addWidget(self.health_ring, 0, Qt.AlignVCenter)

        health_info_col = QVBoxLayout()
        health_info_col.setSpacing(4)
        self.health_value = QLabel("n/a")
        self.health_value.setStyleSheet("font-size: 26px; font-weight: 700;")
        self.health_message = QLabel("Run a speed test to compute your network health score.")
        self.health_message.setObjectName("muted")
        self.health_message.setWordWrap(True)
        self.health_recs = QLabel("")
        self.health_recs.setObjectName("muted")
        self.health_recs.setWordWrap(True)
        self.health_recs.setStyleSheet("font-size: 12px; padding-top: 2px;")
        health_info_col.addWidget(self.health_value)
        health_info_col.addWidget(self.health_message)
        health_info_col.addWidget(self.health_recs)
        health_body.addLayout(health_info_col, 1)
        health_layout.addLayout(health_body)

        # Compact 4-pill activity readiness row
        readiness_row = QHBoxLayout()
        readiness_row.setContentsMargins(0, 4, 0, 0)
        readiness_row.setSpacing(6)
        self._readiness_pills: dict[str, StatusPill] = {}
        for act in ("Gaming", "4K Streaming", "Video Calls", "Cloud & Work"):
            pill = StatusPill(f"{act}: —", "neutral")
            self._readiness_pills[act] = pill
            readiness_row.addWidget(pill)
        readiness_row.addStretch()
        health_layout.addLayout(readiness_row)
        left_col.addWidget(self.health_card)

        # Recent speed tests card
        hist_card = make_card()
        hist_layout = QVBoxLayout(hist_card)
        hist_layout.setContentsMargins(18, 16, 18, 16)
        hist_layout.setSpacing(10)
        htitle = QLabel("Recent speed tests")
        htitle.setObjectName("h2")
        self.history_list = QVBoxLayout()
        self.history_list.setContentsMargins(0, 0, 0, 0)
        self.history_list.setSpacing(6)
        hist_container = QWidget()
        hist_container.setLayout(self.history_list)
        hist_layout.addWidget(htitle)
        hist_layout.addWidget(hist_container)
        hist_layout.addStretch()
        left_col.addWidget(hist_card, 1)

        body.addLayout(left_col, 1)

        # Right column: Health trend chart card
        chart_card = make_card()
        chart_layout = QVBoxLayout(chart_card)
        chart_layout.setContentsMargins(18, 16, 18, 16)
        chart_layout.setSpacing(10)
        ctitle = QLabel("Health score trend")
        ctitle.setObjectName("h2")
        self.chart = MplCanvas(width=6, height=4.2, dark=True)
        self.chart.setMinimumHeight(280)
        self.chart_empty = QLabel("Run speed tests to see health trends over time.")
        self.chart_empty.setObjectName("muted")
        self.chart_empty.setAlignment(Qt.AlignCenter)
        chart_layout.addWidget(ctitle)
        chart_layout.addWidget(self.chart, 1)
        chart_layout.addWidget(self.chart_empty, 1)
        body.addWidget(chart_card, 1)

        root.addLayout(body, 1)

        self._uptime_timer = QTimer(self)
        self._uptime_timer.timeout.connect(self._update_uptime)
        self._uptime_timer.start(1000)

    def _refresh_network_context(self) -> None:
        if self._ctx_worker is not None and self._ctx_worker.isRunning():
            return
        self._ctx_worker = _NetworkContextWorker(self)
        self._ctx_worker.loaded.connect(self._on_context_loaded)
        self._ctx_worker.start()

    def _refresh_layered_diagnosis(self) -> None:
        if self._diag_worker is not None and self._diag_worker.isRunning():
            return
        self.btn_diagnose_now.setEnabled(False)
        self.diag_status_pill.set_status("Checking…", "info", self._dark, self._high_contrast)
        self._diag_worker = _LayeredDiagnosisWorker(self)
        self._diag_worker.completed.connect(self._on_layered_diagnosis_done)
        self._diag_worker.start()

    def _on_layered_diagnosis_done(self, result: dict) -> None:
        self.btn_diagnose_now.setEnabled(True)
        sev = result.get("severity", "neutral")
        vmap = {"pass": ("Healthy", "success"), "warn": ("Degraded", "warning"), "fail": ("Fault Found", "error")}
        st_text, st_var = vmap.get(sev, ("Checked", "neutral"))
        self.diag_status_pill.set_status(st_text, st_var, self._dark, self._high_contrast)
        self.diag_verdict_label.setText(result.get("verdict") or "")

        pill_var = {"pass": "success", "warn": "warning", "fail": "error"}
        for layer in result.get("layers", []):
            pill = self._layer_pills.get(layer.get("id", ""))
            if pill is not None:
                pill.set_status(
                    f"{layer.get('label')}: {layer.get('detail')}",
                    pill_var.get(layer.get("status", ""), "neutral"),
                    self._dark,
                    self._high_contrast,
                )

    def _on_context_loaded(self, summary: dict) -> None:
        iface = summary.get("active_interface") or "Disconnected"
        speed = summary.get("link_speed_mbps")
        self.ctx_iface.setText(f"Adapter: {iface}" + (f" ({speed} Mbps)" if speed else ""))

        ssid = summary.get("wifi_ssid")
        sig = summary.get("wifi_signal_percent")
        if ssid and sig is not None:
            self.ctx_wifi.setText(f"Wi-Fi: {ssid} ({sig}%)")
            self.ctx_wifi.show()
        elif ssid:
            self.ctx_wifi.setText(f"Wi-Fi: {ssid}")
            self.ctx_wifi.show()
        elif summary.get("wifi_location_required") or any(
            k in iface.lower() for k in ("wi-fi", "wifi", "wlan", "wireless")
        ):
            self.ctx_wifi.setText("Wi-Fi: Connected (Location off)")
        else:
            self.ctx_wifi.setText("Link: Wired / No Wi-Fi")

        local_ip = summary.get("local_ip") or "n/a"
        gw = summary.get("gateway")
        self.ctx_local_ip.setText(f"Local IP: {local_ip}" + (f" (GW {gw})" if gw else ""))

        pub = summary.get("public_ip")
        isp = summary.get("isp")
        if pub and isp:
            self.ctx_public_ip.setText(f"Public: {pub} • {isp}")
        elif pub:
            self.ctx_public_ip.setText(f"Public IP: {pub}")
        else:
            self.ctx_public_ip.setText("Public IP: unavailable")

    def set_run_handler(self, handler) -> None:
        self.run_btn.clicked.connect(handler)

    def set_monitoring_active(self, active: bool) -> None:
        self._monitoring_active = active

    def refresh(self) -> None:
        self._update_last_test()
        self._update_health()
        self._update_history()
        self._refresh_chart()

    # ------------------------------------------------------------------ #
    def _update_last_test(self) -> None:
        latest = self._repo.latest()
        if not latest:
            self.status_indicator.set_status("Ready", "neutral", self._dark, self._high_contrast)
            self.card_status.set_value("No tests", "Run a speed test")
            self.card_download.set_value("n/a", "No measurement yet")
            self.card_upload.set_value("n/a", "No measurement yet")
            self.card_latency.set_value("n/a", "No measurement yet")
            return

        status = latest.get("status") or "unknown"
        if status == "completed":
            self.status_indicator.set_status("Online", "success", self._dark, self._high_contrast)
            self.card_status.set_value("Online", "Last test completed")
        elif status == "failed":
            self.status_indicator.set_status("Issues", "error", self._dark, self._high_contrast)
            self.card_status.set_value("Issues", "Last test failed")
        else:
            self.status_indicator.set_status(status.capitalize(), "neutral", self._dark, self._high_contrast)
            self.card_status.set_value(status.capitalize(), "Latest status")

        dl = latest.get("download_mbps")
        ul = latest.get("upload_mbps")
        lat = latest.get("latency_ms")
        self.card_download.set_value(
            f"{dl:.2f} Mbps" if dl is not None else "n/a",
            "Download speed" if dl is not None else "Unavailable",
        )
        self.card_upload.set_value(
            f"{ul:.2f} Mbps" if ul is not None else "n/a",
            "Upload speed" if ul is not None else "Unavailable",
        )
        self.card_latency.set_value(
            f"{lat:.1f} ms" if lat is not None else "n/a",
            "Idle latency" if lat is not None else "Unavailable",
        )

    def _update_health(self) -> None:
        latest = self._repo.latest()
        if not latest:
            self.health_ring.set_score(None)
            self.health_value.setText("n/a")
            self.health_message.setText("Run a speed test to compute your network health score.")
            self.health_recs.setText("")
            self.health_recs.hide()
            self.bufferbloat_pill.hide()
            self.plan_pill.hide()
            for act, pill in self._readiness_pills.items():
                pill.set_status(f"{act}: —", "neutral", self._dark, self._high_contrast)
            return

        score = self._health.compute(
            latency_ms=latest.get("latency_ms"),
            jitter_ms=latest.get("jitter_ms"),
            packet_loss_percent=latest.get("packet_loss_percent"),
            download_mbps=latest.get("download_mbps"),
            upload_mbps=latest.get("upload_mbps"),
            previous_score=self._previous_score,
            store=False,
        )
        if score.complete and score.score is not None:
            self.health_ring.set_score(score.score)
            self.health_value.setText(f"{score.score} / 100")
            self._previous_score = score.score
        else:
            self.health_ring.set_score(None)
            self.health_value.setText("Incomplete")
        self.health_message.setText(score.message)

        grade = latest.get("bufferbloat_grade")
        if grade:
            b_var = "success" if grade in ("A+", "A") else ("warning" if grade in ("B", "C") else "error")
            self.bufferbloat_pill.set_status(f"Bufferbloat: {grade}", b_var, self._dark, self._high_contrast)
            self.bufferbloat_pill.show()
        else:
            self.bufferbloat_pill.hide()

        # Activity readiness pills
        ratings = assess_activity_readiness(
            download_mbps=latest.get("download_mbps"),
            upload_mbps=latest.get("upload_mbps"),
            latency_ms=latest.get("latency_ms"),
            jitter_ms=latest.get("jitter_ms"),
            packet_loss_percent=latest.get("packet_loss_percent"),
        )
        for rating in ratings:
            pill = self._readiness_pills.get(rating.activity)
            if pill is not None:
                pill.set_status(
                    f"{rating.activity}: {rating.status}",
                    rating.variant,
                    self._dark,
                    self._high_contrast,
                )
                pill.setToolTip(rating.detail)

        # ISP plan compliance pill
        if self._settings is not None:
            comp = compute_isp_plan_compliance(
                download_mbps=latest.get("download_mbps"),
                upload_mbps=latest.get("upload_mbps"),
                plan_download_mbps=self._settings.isp_plan_download_mbps,
                plan_upload_mbps=self._settings.isp_plan_upload_mbps,
            )
            if comp["configured"] and comp["summary"]:
                dl_pct = comp["download_pct"]
                variant = "success" if (dl_pct is None or dl_pct >= 80) else ("warning" if dl_pct >= 50 else "error")
                self.plan_pill.set_status(comp["summary"], variant, self._dark, self._high_contrast)
                self.plan_pill.show()
            else:
                self.plan_pill.hide()

        recs = self._engine.build(
            latency_ms=latest.get("latency_ms"),
            jitter_ms=latest.get("jitter_ms"),
            packet_loss_percent=latest.get("packet_loss_percent"),
            download_mbps=latest.get("download_mbps"),
            upload_mbps=latest.get("upload_mbps"),
            alert_latency_ms=100.0,
            alert_jitter_ms=30.0,
            alert_packet_loss_percent=2.0,
        )
        if recs:
            top = recs[0]
            self.health_recs.setText(f"{top.title}: {top.message}")
            self.health_recs.show()
        else:
            self.health_recs.setText("")
            self.health_recs.hide()

    def _update_history(self) -> None:
        while self.history_list.count():
            item = self.history_list.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        records = self._repo.fetch_all(limit=3)
        if not records:
            empty = QLabel("No speed-test history yet.")
            empty.setObjectName("muted")
            self.history_list.addWidget(empty)
            return

        colors = palette_dict(self._dark, self._high_contrast)
        for rec in records:
            row_frame = QFrame()
            row_frame.setObjectName("card_flat")
            row_frame.setFrameShape(QFrame.NoFrame)
            row_frame.setMinimumHeight(34)
            row = QHBoxLayout(row_frame)
            row.setContentsMargins(12, 6, 12, 6)
            row.setSpacing(12)

            ts = rec.get("timestamp") or "n/a"
            try:
                dt = datetime.fromisoformat(ts)
                ts_disp = dt.strftime("%b %d, %H:%M")
            except (ValueError, TypeError):
                ts_disp = str(ts)

            time_lbl = QLabel(ts_disp)
            time_lbl.setStyleSheet("font-weight: 600; min-width: 82px;")
            dl = rec.get("download_mbps")
            ul = rec.get("upload_mbps")
            lat = rec.get("latency_ms")
            status = rec.get("status") or "—"

            dl_lbl = QLabel(f"{dl:.1f} Mbps" if dl is not None else "n/a")
            ul_lbl = QLabel(f"{ul:.1f} Mbps" if ul is not None else "n/a")
            lat_lbl = QLabel(f"{lat:.0f} ms" if lat is not None else "n/a")
            lat_lbl.setObjectName("muted")

            stat_lbl = QLabel(status.capitalize())
            badge_color = status_badge_color(status, colors)
            stat_lbl.setStyleSheet(
                f"color: {badge_color}; font-size: 11px; font-weight: 600;"
            )

            row.addWidget(time_lbl)
            row.addWidget(dl_lbl)
            row.addWidget(ul_lbl)
            row.addWidget(lat_lbl)
            row.addStretch()
            row.addWidget(stat_lbl)
            self.history_list.addWidget(row_frame)

    def _refresh_chart(self) -> None:
        """Plot health score trend computed from persisted SQLite history."""
        colors = palette_dict(self._dark, self._high_contrast)
        records = self._repo.recent_series(limit=30)
        scores: list[int] = []
        for rec in records:
            res = self._health.compute(
                latency_ms=rec.get("latency_ms"),
                jitter_ms=rec.get("jitter_ms"),
                packet_loss_percent=rec.get("packet_loss_percent"),
                download_mbps=rec.get("download_mbps"),
                upload_mbps=rec.get("upload_mbps"),
                store=False,
            )
            if res.complete and res.score is not None:
                scores.append(res.score)

        if scores:
            xs = list(range(len(scores)))
            self.chart.plot_line(
                xs,
                scores,
                color=colors["accent"],
                ylabel="Score / 100",
            )
            self.chart_empty.hide()
            self.chart.show()
        else:
            self.chart.hide()
            self.chart_empty.show()

    def _update_uptime(self) -> None:
        delta = datetime.now(UTC) - self._session_start
        total_seconds = int(delta.total_seconds())
        h, rem = divmod(total_seconds, 3600)
        m, s = divmod(rem, 60)
        self.uptime_value.setText(f"{h:02d}:{m:02d}:{s:02d}")

    def apply_theme(self, dark: bool, high_contrast: bool = False) -> None:
        self._dark = dark
        self._high_contrast = high_contrast
        for card in (self.card_status, self.card_download, self.card_upload, self.card_latency):
            card.apply_theme(dark, high_contrast)
        self.status_indicator.apply_theme(dark, high_contrast)
        self.diag_status_pill.apply_theme(dark, high_contrast)
        for pill in self._layer_pills.values():
            pill.apply_theme(dark, high_contrast)
        self.health_ring.set_theme(dark, high_contrast)
        self.bufferbloat_pill.apply_theme(dark, high_contrast)
        self.plan_pill.apply_theme(dark, high_contrast)
        for pill in self._readiness_pills.values():
            pill.apply_theme(dark, high_contrast)
        self.chart.set_theme(dark, high_contrast)
        self._refresh_chart()
        self._update_history()
