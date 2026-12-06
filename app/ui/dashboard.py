"""Dashboard page: clean at-a-glance network health overview."""

from __future__ import annotations

from datetime import UTC, datetime

from PySide6.QtCore import Qt, QTimer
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
from app.services.health_score import HealthScoreService
from app.services.recommendations import RecommendationsEngine
from app.ui.chart import MplCanvas
from app.ui.theme import make_card, palette_dict, status_badge_color
from app.ui.widgets import StatCard, StatusPill


class DashboardPage(QWidget):
    request_speed_test = None

    def __init__(self, parent=None):
        super().__init__(parent)
        self._repo = SpeedTestRepository()
        self._health = HealthScoreService()
        self._engine = RecommendationsEngine()
        self._dark = True
        self._high_contrast = False
        self._monitoring_active = False
        self._session_start = datetime.now(UTC)
        self._previous_score: int | None = None

        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(18)

        # Header with right-aligned status pill + primary action
        header = QHBoxLayout()
        header.setSpacing(12)
        header_col = QVBoxLayout()
        header_col.setSpacing(2)
        title = QLabel("Dashboard")
        title.setObjectName("h1")
        subtitle = QLabel("Network health, recent performance, and recommendations")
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

        # Main 2-column body: left (Health + Recent Tests), right (Health Trend Chart)
        body = QHBoxLayout()
        body.setSpacing(16)

        left_col = QVBoxLayout()
        left_col.setSpacing(14)

        # Health score card with compact session uptime in header
        self.health_card = make_card()
        health_layout = QVBoxLayout(self.health_card)
        health_layout.setContentsMargins(18, 16, 18, 16)
        health_layout.setSpacing(8)

        health_hdr = QHBoxLayout()
        self.health_title = QLabel("Internet health score")
        self.health_title.setObjectName("h2")
        uptime_prefix = QLabel("Uptime")
        uptime_prefix.setObjectName("caption")
        self.uptime_value = QLabel("00:00:00")
        self.uptime_value.setObjectName("muted")
        self.uptime_value.setStyleSheet("font-size: 12px; font-weight: 600;")
        health_hdr.addWidget(self.health_title)
        health_hdr.addStretch()
        health_hdr.addWidget(uptime_prefix)
        health_hdr.addWidget(self.uptime_value)
        health_layout.addLayout(health_hdr)

        self.health_value = QLabel("n/a")
        self.health_value.setStyleSheet("font-size: 32px; font-weight: 700;")
        self.health_message = QLabel("Run a speed test to compute your network health score.")
        self.health_message.setObjectName("muted")
        self.health_message.setWordWrap(True)
        self.health_recs = QLabel("")
        self.health_recs.setObjectName("muted")
        self.health_recs.setWordWrap(True)
        self.health_recs.setStyleSheet("font-size: 12px; padding-top: 4px;")
        health_layout.addWidget(self.health_value)
        health_layout.addWidget(self.health_message)
        health_layout.addWidget(self.health_recs)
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

        # Uptime timer
        self._uptime_timer = QTimer(self)
        self._uptime_timer.timeout.connect(self._update_uptime)
        self._uptime_timer.start(1000)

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
            self.health_value.setText("n/a")
            self.health_message.setText("Run a speed test to compute your network health score.")
            self.health_recs.setText("")
            self.health_recs.hide()
            return

        score = self._health.compute(
            latency_ms=latest.get("latency_ms"),
            jitter_ms=latest.get("jitter_ms"),
            packet_loss_percent=latest.get("packet_loss_percent"),
            download_mbps=latest.get("download_mbps"),
            upload_mbps=latest.get("upload_mbps"),
            previous_score=self._previous_score,
        )
        if score.complete and score.score is not None:
            self.health_value.setText(f"{score.score} / 100")
            self._previous_score = score.score
        else:
            self.health_value.setText("Incomplete")
        self.health_message.setText(score.message)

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

        records = self._repo.fetch_all(limit=5)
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
            row = QHBoxLayout(row_frame)
            row.setContentsMargins(12, 8, 12, 8)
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
        """Plot health score trend from stored history."""
        colors = palette_dict(self._dark, self._high_contrast)
        history = self._health.get_history()
        scores = [r.score for r in history if r.complete and r.score is not None]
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
        self.chart.set_theme(dark, high_contrast)
        self._refresh_chart()
        self._update_history()
