"""Compact, icon-driven Live Transcription screen with per-window WASAPI capture."""

from __future__ import annotations

from typing import Callable, List, Optional

from PySide6.QtCore import QObject, QSize, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from txtpress.audio.windows_enum import list_capturable_windows
from txtpress.config import AppSettings, SUPPORTED_LANGUAGES
from txtpress.models import AudioStatus, Segment, WindowInfo
from txtpress.storage.database import TranscriptRepository
from txtpress.storage.exporter import format_timestamp_display
from txtpress.transcription.engine import TranscriptionEngine
from txtpress.transcription.live_pipeline import LiveTranscriptionPipeline
from txtpress.ui.i18n import tr
from txtpress.ui.icons import make_icon
from txtpress.ui.transcript_viewer import TranscriptViewerWidget


class _LiveSignals(QObject):
    segment_ready = Signal(object)
    audio_status = Signal(object)
    status_text = Signal(str)
    error_occurred = Signal(str)


class LiveTranscriptionView(QWidget):
    def __init__(
        self,
        engine: TranscriptionEngine,
        repo: TranscriptRepository,
        settings: AppSettings,
        on_session_changed: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._engine = engine
        self._repo = repo
        self._settings = settings
        self._lang = settings.ui_language
        self._on_session_changed = on_session_changed
        self._windows: List[WindowInfo] = []
        self._pipeline: Optional[LiveTranscriptionPipeline] = None

        self._signals = _LiveSignals()
        self._signals.segment_ready.connect(self._on_segment_ui)
        self._signals.audio_status.connect(self._on_audio_status_ui)
        self._signals.status_text.connect(self._on_status_text_ui)
        self._signals.error_occurred.connect(self._on_error_ui)

        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._update_elapsed)

        self._build_ui()
        self.retranslate(self._lang)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(10)

        # Compact single-line header: Title + Elapsed + State badge
        header_row = QHBoxLayout()
        header_row.setSpacing(10)

        self._title_label = QLabel()
        self._title_label.setObjectName("PageTitle")
        header_row.addWidget(self._title_label)
        header_row.addStretch()

        self._elapsed_label = QLabel("00:00")
        self._elapsed_label.setStyleSheet("font-size: 16px; font-weight: 600; color: #111827;")
        header_row.addWidget(self._elapsed_label)

        self._state_badge = QLabel()
        self._state_badge.setStyleSheet(
            "padding: 3px 10px; border-radius: 4px; background-color: #E5E7EB; color: #374151; font-weight: 600;"
        )
        header_row.addWidget(self._state_badge)
        root.addLayout(header_row)

        # Error banner
        self._error_banner = QLabel("")
        self._error_banner.setObjectName("ErrorBanner")
        self._error_banner.setWordWrap(True)
        self._error_banner.setVisible(False)
        root.addWidget(self._error_banner)

        # Compact icon-driven control bar
        ctrl_panel = QFrame()
        ctrl_panel.setObjectName("Panel")
        ctrl_layout = QVBoxLayout(ctrl_panel)
        ctrl_layout.setContentsMargins(12, 10, 12, 10)
        ctrl_layout.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(6)

        # Transport icons: Record / Pause / Stop
        self._start_btn = QPushButton()
        self._start_btn.setObjectName("IconPrimaryBtn")
        self._start_btn.setIcon(make_icon("record", "#FFFFFF", 16))
        self._start_btn.setIconSize(QSize(16, 16))
        self._start_btn.clicked.connect(self._start_recording)
        bar.addWidget(self._start_btn)

        self._pause_btn = QPushButton()
        self._pause_btn.setObjectName("IconBtn")
        self._pause_btn.setIcon(make_icon("pause", "#1F2937", 16))
        self._pause_btn.setIconSize(QSize(16, 16))
        self._pause_btn.setEnabled(False)
        self._pause_btn.clicked.connect(self._toggle_pause)
        bar.addWidget(self._pause_btn)

        self._stop_btn = QPushButton()
        self._stop_btn.setObjectName("IconDangerBtn")
        self._stop_btn.setIcon(make_icon("stop", "#FFFFFF", 16))
        self._stop_btn.setIconSize(QSize(16, 16))
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self.stop_recording)
        bar.addWidget(self._stop_btn)

        # Source selector + refresh icon
        self._window_combo = QComboBox()
        self._window_combo.setMinimumWidth(200)
        bar.addWidget(self._window_combo, stretch=2)

        self._refresh_btn = QPushButton()
        self._refresh_btn.setObjectName("IconBtn")
        self._refresh_btn.setIcon(make_icon("refresh", "#1F2937", 16))
        self._refresh_btn.setIconSize(QSize(16, 16))
        self._refresh_btn.clicked.connect(self.refresh_windows)
        bar.addWidget(self._refresh_btn)

        # Language selector
        self._lang_combo = QComboBox()
        for code, label in SUPPORTED_LANGUAGES:
            self._lang_combo.addItem(label, code)
        self._select_combo_data(self._lang_combo, self._settings.language_mode)
        self._lang_combo.currentIndexChanged.connect(self._on_language_changed)
        bar.addWidget(self._lang_combo, stretch=1)

        # Icon toggles: Mic & Auto-scroll
        self._mic_btn = QPushButton()
        self._mic_btn.setObjectName("IconToggleBtn")
        self._mic_btn.setIcon(make_icon("mic", "#1F2937", 16))
        self._mic_btn.setIconSize(QSize(16, 16))
        self._mic_btn.setCheckable(True)
        self._mic_btn.setChecked(self._settings.include_microphone)
        bar.addWidget(self._mic_btn)

        self._autoscroll_btn = QPushButton()
        self._autoscroll_btn.setObjectName("IconToggleBtn")
        self._autoscroll_btn.setIcon(make_icon("autoscroll", "#1F2937", 16))
        self._autoscroll_btn.setIconSize(QSize(16, 16))
        self._autoscroll_btn.setCheckable(True)
        self._autoscroll_btn.setChecked(self._settings.auto_scroll)
        self._autoscroll_btn.toggled.connect(self._on_autoscroll_toggled)
        bar.addWidget(self._autoscroll_btn)

        ctrl_layout.addLayout(bar)

        # Slim status + audio level row
        row_status = QHBoxLayout()
        row_status.setSpacing(8)
        self._source_indicator = QLabel()
        self._source_indicator.setObjectName("MutedText")
        row_status.addWidget(self._source_indicator, stretch=1)

        self._pipeline_status = QLabel()
        self._pipeline_status.setObjectName("MutedText")
        row_status.addWidget(self._pipeline_status)

        self._audio_meter = QProgressBar()
        self._audio_meter.setObjectName("AudioMeter")
        self._audio_meter.setRange(0, 100)
        self._audio_meter.setValue(0)
        self._audio_meter.setTextVisible(False)
        self._audio_meter.setFixedWidth(100)
        row_status.addWidget(self._audio_meter)

        ctrl_layout.addLayout(row_status)
        root.addWidget(ctrl_panel)

        # Live transcript viewer
        self._viewer = TranscriptViewerWidget(self._repo, lang=self._lang)
        self._viewer.set_auto_scroll(self._settings.auto_scroll)
        root.addWidget(self._viewer, stretch=1)

    @property
    def viewer(self) -> TranscriptViewerWidget:
        return self._viewer

    @property
    def is_recording(self) -> bool:
        return self._pipeline is not None and self._pipeline.is_running

    def retranslate(self, lang: str) -> None:
        self._lang = lang
        self._title_label.setText(tr("live_title", lang))
        self._start_btn.setToolTip(tr("live_tip_record", lang))
        self._pause_btn.setToolTip(
            tr("live_tip_resume", lang)
            if (self._pipeline and self._pipeline.is_paused)
            else tr("live_tip_pause", lang)
        )
        self._stop_btn.setToolTip(tr("live_tip_stop", lang))
        self._refresh_btn.setToolTip(tr("live_tip_refresh", lang))
        self._mic_btn.setToolTip(tr("live_tip_mic", lang))
        self._autoscroll_btn.setToolTip(tr("live_tip_autoscroll", lang))
        if not self.is_recording:
            self._state_badge.setText(tr("live_state_idle", lang))
            self._source_indicator.setText(tr("live_source_idle", lang))
            self._pipeline_status.setText(tr("live_ready", lang))
            if self._window_combo.count() > 0 and self._window_combo.itemData(0) is None:
                self._window_combo.setItemText(0, tr("live_all_system", lang))
        self._viewer.retranslate(lang)

    def update_settings(self, settings: AppSettings) -> None:
        self._settings = settings
        if not self.is_recording:
            self._select_combo_data(self._lang_combo, settings.language_mode)
            self._mic_btn.setChecked(settings.include_microphone)
            self._autoscroll_btn.setChecked(settings.auto_scroll)

    def refresh_windows(self) -> None:
        current_pid = self._window_combo.currentData()
        self._windows = list_capturable_windows()
        self._window_combo.clear()
        self._window_combo.addItem(tr("live_all_system", self._lang), None)
        for w in self._windows:
            prefix = "[Meeting] " if w.is_meeting_app else ""
            self._window_combo.addItem(f"{prefix}{w.display_label}", w.pid)

        if current_pid is not None:
            self._select_combo_data(self._window_combo, current_pid)

    def _start_recording(self) -> None:
        self._error_banner.setVisible(False)
        target_pid = self._window_combo.currentData()
        source_label = "All System Audio"
        if target_pid is not None:
            for w in self._windows:
                if w.pid == target_pid:
                    source_label = f"{w.title} ({w.process_name})"
                    break

        lang_mode = str(self._lang_combo.currentData() or "auto")
        include_mic = self._mic_btn.isChecked()

        self._pipeline = LiveTranscriptionPipeline(
            engine=self._engine,
            repo=self._repo,
            settings=self._settings,
            on_segment=lambda seg: self._signals.segment_ready.emit(seg),
            on_audio_status=lambda st: self._signals.audio_status.emit(st),
            on_status_text=lambda msg: self._signals.status_text.emit(msg),
            on_error=lambda err: self._signals.error_occurred.emit(err),
        )

        try:
            session = self._pipeline.start(
                target_pid=target_pid,
                source_label=source_label,
                language_mode=lang_mode,
                include_mic=include_mic,
                mic_device=self._settings.microphone_device,
            )
        except Exception as exc:
            self._on_error_ui(str(exc))
            self._pipeline = None
            return

        self._viewer.set_session(session, segments=[])
        self._set_recording_ui(True, paused=False)
        self._timer.start()
        if self._on_session_changed:
            self._on_session_changed()

    def _toggle_pause(self) -> None:
        if not self._pipeline:
            return
        if self._pipeline.is_paused:
            self._pipeline.resume()
            self._set_recording_ui(True, paused=False)
        else:
            self._pipeline.pause()
            self._set_recording_ui(True, paused=True)

    def stop_recording(self) -> None:
        self._timer.stop()
        if self._pipeline:
            self._pipeline.stop()
            self._pipeline = None
        self._set_recording_ui(False, paused=False)
        self._audio_meter.setValue(0)
        self._source_indicator.setText(tr("live_source_idle", self._lang))
        if self._on_session_changed:
            self._on_session_changed()

    def _set_recording_ui(self, recording: bool, paused: bool) -> None:
        self._start_btn.setEnabled(not recording)
        self._pause_btn.setEnabled(recording)
        self._stop_btn.setEnabled(recording)
        self._window_combo.setEnabled(not recording)
        self._refresh_btn.setEnabled(not recording)
        self._mic_btn.setEnabled(not recording)

        if not recording:
            self._pause_btn.setIcon(make_icon("pause", "#1F2937", 16))
            self._pause_btn.setToolTip(tr("live_tip_pause", self._lang))
            self._state_badge.setText(tr("live_state_idle", self._lang))
            self._state_badge.setStyleSheet(
                "padding: 3px 10px; border-radius: 4px; background-color: #E5E7EB; color: #374151; font-weight: 600;"
            )
        elif paused:
            self._pause_btn.setIcon(make_icon("play", "#1F2937", 16))
            self._pause_btn.setToolTip(tr("live_tip_resume", self._lang))
            self._state_badge.setText(tr("live_state_paused", self._lang))
            self._state_badge.setStyleSheet(
                "padding: 3px 10px; border-radius: 4px; background-color: #FEF3C7; color: #92400E; font-weight: 600;"
            )
        else:
            self._pause_btn.setIcon(make_icon("pause", "#1F2937", 16))
            self._pause_btn.setToolTip(tr("live_tip_pause", self._lang))
            self._state_badge.setText(tr("live_state_recording", self._lang))
            self._state_badge.setStyleSheet(
                "padding: 3px 10px; border-radius: 4px; background-color: #FEE2E2; color: #991B1B; font-weight: 600;"
            )

    def _update_elapsed(self) -> None:
        if self._pipeline:
            self._elapsed_label.setText(format_timestamp_display(self._pipeline.elapsed_sec()))

    def _on_language_changed(self) -> None:
        if self._pipeline:
            self._pipeline.set_language_mode(str(self._lang_combo.currentData() or "auto"))

    def _on_autoscroll_toggled(self, checked: bool) -> None:
        self._viewer.set_auto_scroll(checked)

    def _on_segment_ui(self, seg: Segment) -> None:
        self._viewer.append_segment(seg)

    def _on_audio_status_ui(self, status: AudioStatus) -> None:
        self._audio_meter.setValue(int(max(0.0, min(1.0, status.rms_level)) * 100))
        if status.active:
            mode_desc = "Per-App" if status.mode == "process_loopback" else "System"
            extra = " (Reconnecting...)" if status.reconnecting else ""
            drops = f" · Dropped: {status.dropped_frames}" if status.dropped_frames > 0 else ""
            self._source_indicator.setText(f"{status.source_label} [{mode_desc}]{extra}{drops}")

    def _on_status_text_ui(self, msg: str) -> None:
        self._pipeline_status.setText(msg)

    def _on_error_ui(self, err: str) -> None:
        self._error_banner.setText(err)
        self._error_banner.setVisible(True)

    @staticmethod
    def _select_combo_data(combo: QComboBox, value) -> None:
        for i in range(combo.count()):
            if combo.itemData(i) == value:
                combo.setCurrentIndex(i)
                return
