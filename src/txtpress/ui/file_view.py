"""Compact, icon-driven Audio & Video File Transcription screen with NLE subtitle export."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QObject, QSize, QThread, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from txtpress.config import AppSettings, SUPPORTED_LANGUAGES
from txtpress.models import Segment, Session
from txtpress.storage.database import TranscriptRepository
from txtpress.storage.exporter import format_timestamp_display
from txtpress.transcription.engine import TranscriptionEngine
from txtpress.transcription.file_pipeline import (
    FileTranscriptionPipeline,
    MediaFileInfo,
    SUPPORTED_MEDIA_EXTENSIONS,
    probe_media_file,
)
from txtpress.ui.i18n import tr
from txtpress.ui.icons import make_icon
from txtpress.ui.transcript_viewer import TranscriptViewerWidget


class _DropZoneFrame(QFrame):
    file_dropped = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.setProperty("dragOver", True)
            self.style().polish(self)

    def dragLeaveEvent(self, event) -> None:
        self.setProperty("dragOver", False)
        self.style().polish(self)

    def dropEvent(self, event: QDropEvent) -> None:
        self.setProperty("dragOver", False)
        self.style().polish(self)
        urls = event.mimeData().urls()
        if urls:
            local = urls[0].toLocalFile()
            if local:
                self.file_dropped.emit(local)


class _FileWorker(QObject):
    progress = Signal(float, str)
    segment_ready = Signal(object)
    finished = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        pipeline: FileTranscriptionPipeline,
        file_path: str,
        language_mode: str,
    ) -> None:
        super().__init__()
        self._pipeline = pipeline
        self._file_path = file_path
        self._language_mode = language_mode

    def run(self) -> None:
        try:
            session = self._pipeline.transcribe_file(
                self._file_path,
                language_mode=self._language_mode,
                on_progress=lambda p, msg: self.progress.emit(p, msg),
                on_segment=lambda seg: self.segment_ready.emit(seg),
            )
            self.finished.emit(session)
        except InterruptedError:
            self.cancelled.emit()
        except Exception as exc:
            self.failed.emit(str(exc))


class FileTranscriptionView(QWidget):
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

        self._selected_info: Optional[MediaFileInfo] = None
        self._pipeline: Optional[FileTranscriptionPipeline] = None
        self._thread: Optional[QThread] = None
        self._worker: Optional[_FileWorker] = None
        self._build_ui()
        self.retranslate(self._lang)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(10)

        # Compact header
        hdr = QHBoxLayout()
        self._title_label = QLabel()
        self._title_label.setObjectName("PageTitle")
        hdr.addWidget(self._title_label)
        hdr.addStretch()
        self._status_label = QLabel()
        self._status_label.setObjectName("MutedText")
        hdr.addWidget(self._status_label)
        root.addLayout(hdr)

        # Error banner
        self._error_banner = QLabel("")
        self._error_banner.setObjectName("ErrorBanner")
        self._error_banner.setWordWrap(True)
        self._error_banner.setVisible(False)
        root.addWidget(self._error_banner)

        # Compact drop zone + icon controls in one clean card
        drop = _DropZoneFrame()
        drop.file_dropped.connect(self._load_file)
        drop_layout = QHBoxLayout(drop)
        drop_layout.setContentsMargins(14, 10, 14, 10)
        drop_layout.setSpacing(8)

        self._browse_btn = QPushButton()
        self._browse_btn.setObjectName("IconBtn")
        self._browse_btn.setIcon(make_icon("folder", "#1F2937", 16))
        self._browse_btn.setIconSize(QSize(16, 16))
        self._browse_btn.clicked.connect(self._browse_file)
        drop_layout.addWidget(self._browse_btn)

        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        self._file_name_label = QLabel()
        self._file_name_label.setStyleSheet("font-weight: 600;")
        self._file_meta_label = QLabel()
        self._file_meta_label.setObjectName("MutedText")
        info_col.addWidget(self._file_name_label)
        info_col.addWidget(self._file_meta_label)
        drop_layout.addLayout(info_col, stretch=1)

        self._lang_combo = QComboBox()
        for code, label in SUPPORTED_LANGUAGES:
            self._lang_combo.addItem(label, code)
        for i in range(self._lang_combo.count()):
            if self._lang_combo.itemData(i) == self._settings.language_mode:
                self._lang_combo.setCurrentIndex(i)
                break
        drop_layout.addWidget(self._lang_combo)

        self._start_btn = QPushButton()
        self._start_btn.setObjectName("IconPrimaryBtn")
        self._start_btn.setIcon(make_icon("play", "#FFFFFF", 16))
        self._start_btn.setIconSize(QSize(16, 16))
        self._start_btn.setEnabled(False)
        self._start_btn.clicked.connect(self._start_transcription)
        drop_layout.addWidget(self._start_btn)

        self._cancel_btn = QPushButton()
        self._cancel_btn.setObjectName("IconDangerBtn")
        self._cancel_btn.setIcon(make_icon("close", "#FFFFFF", 16))
        self._cancel_btn.setIconSize(QSize(16, 16))
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self.cancel_processing)
        drop_layout.addWidget(self._cancel_btn)

        root.addWidget(drop)

        # Slim progress bar
        self._progress_bar = QProgressBar()
        self._progress_bar.setRange(0, 1000)
        self._progress_bar.setValue(0)
        self._progress_bar.setTextVisible(False)
        root.addWidget(self._progress_bar)

        # Transcript viewer (includes NLE subtitle export dropdown)
        self._viewer = TranscriptViewerWidget(self._repo, lang=self._lang)
        root.addWidget(self._viewer, stretch=1)

    @property
    def viewer(self) -> TranscriptViewerWidget:
        return self._viewer

    @property
    def is_processing(self) -> bool:
        return self._thread is not None and self._thread.isRunning()

    def retranslate(self, lang: str) -> None:
        self._lang = lang
        self._title_label.setText(tr("file_title", lang))
        self._browse_btn.setToolTip(tr("file_tip_browse", lang))
        self._start_btn.setToolTip(tr("file_tip_start", lang))
        self._cancel_btn.setToolTip(tr("file_tip_cancel", lang))
        if self._selected_info is None:
            self._file_name_label.setText(tr("file_drop_title", lang))
            self._file_meta_label.setText(tr("file_drop_hint", lang))
        if not self.is_processing and self._selected_info is None:
            self._status_label.setText(tr("file_status_idle", lang))
        self._viewer.retranslate(lang)

    def update_settings(self, settings: AppSettings) -> None:
        self._settings = settings

    def open_file_dialog(self) -> None:
        self._browse_file()

    def _browse_file(self) -> None:
        exts = " ".join(f"*{e}" for e in sorted(SUPPORTED_MEDIA_EXTENSIONS))
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("file_browse_title", self._lang),
            "",
            f"Media Files ({exts});;All Files (*.*)",
        )
        if file_path:
            self._load_file(file_path)

    def _load_file(self, path: str) -> None:
        if self.is_processing:
            return
        self._error_banner.setVisible(False)
        try:
            info = probe_media_file(path)
        except Exception as exc:
            self._selected_info = None
            self._start_btn.setEnabled(False)
            self._error_banner.setText(str(exc))
            self._error_banner.setVisible(True)
            return

        self._selected_info = info
        size_mb = info.size_bytes / (1024 * 1024)
        dur = format_timestamp_display(info.duration_sec) if info.duration_sec > 0 else "?"
        kind = "Video" if info.has_video else "Audio"
        self._file_name_label.setText(info.filename)
        self._file_meta_label.setText(
            f"{kind} · {size_mb:.1f} MB · {dur} · {info.audio_codec} · {info.sample_rate} Hz"
        )
        self._start_btn.setEnabled(True)
        self._status_label.setText(tr("file_status_ready", self._lang))
        self._progress_bar.setValue(0)

    def _start_transcription(self) -> None:
        if not self._selected_info or self.is_processing:
            return

        self._error_banner.setVisible(False)
        self._viewer.clear()
        self._progress_bar.setValue(0)
        self._set_busy_ui(True)

        lang_mode = str(self._lang_combo.currentData() or "auto")
        self._pipeline = FileTranscriptionPipeline(self._engine, self._repo, self._settings)
        self._thread = QThread(self)
        self._worker = _FileWorker(self._pipeline, self._selected_info.path, lang_mode)
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.segment_ready.connect(self._on_segment)
        self._worker.finished.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.cancelled.connect(self._on_cancelled)

        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._worker.cancelled.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_worker)

        self._thread.start()

    def cancel_processing(self) -> None:
        if self._pipeline:
            self._status_label.setText(tr("file_status_cancelling", self._lang))
            self._cancel_btn.setEnabled(False)
            self._pipeline.cancel()

    def _on_progress(self, fraction: float, msg: str) -> None:
        self._progress_bar.setValue(int(max(0.0, min(1.0, fraction)) * 1000))
        self._status_label.setText(msg)

    def _on_segment(self, seg: Segment) -> None:
        self._viewer.append_segment(seg)

    def _on_finished(self, session: Session) -> None:
        self._viewer.set_session(session)
        self._progress_bar.setValue(1000)
        self._status_label.setText(tr("file_status_done", self._lang, count=session.segment_count))
        self._set_busy_ui(False)
        if self._on_session_changed:
            self._on_session_changed()

    def _on_failed(self, err: str) -> None:
        self._error_banner.setText(err)
        self._error_banner.setVisible(True)
        self._status_label.setText(tr("file_status_failed", self._lang))
        self._set_busy_ui(False)
        if self._on_session_changed:
            self._on_session_changed()

    def _on_cancelled(self) -> None:
        self._status_label.setText(tr("file_status_cancelled", self._lang))
        self._set_busy_ui(False)
        if self._on_session_changed:
            self._on_session_changed()

    def _cleanup_worker(self) -> None:
        if self._worker:
            self._worker.deleteLater()
            self._worker = None
        if self._thread:
            self._thread.deleteLater()
            self._thread = None
        self._pipeline = None

    def _set_busy_ui(self, busy: bool) -> None:
        self._browse_btn.setEnabled(not busy)
        self._lang_combo.setEnabled(not busy)
        self._start_btn.setEnabled(not busy and self._selected_info is not None)
        self._cancel_btn.setEnabled(busy)
