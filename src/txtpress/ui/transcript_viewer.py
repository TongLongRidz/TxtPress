"""Reusable Transcript Viewer & Editor with icon toolbar, playback, Save/Save As, and NLE subtitle export."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from txtpress.models import Segment, Session
from txtpress.storage.database import TranscriptRepository
from txtpress.storage.exporter import (
    default_export_stem,
    export_txt,
    format_timestamp_display,
    save_export,
)
from txtpress.ui.i18n import tr
from txtpress.ui.icons import make_icon


class TranscriptViewerWidget(QWidget):
    """Displays, searches, edits, plays back, copies, saves, and exports a session's transcript."""

    COL_TIME = 0
    COL_SPEAKER = 1
    COL_LANG = 2
    COL_TEXT = 3

    def __init__(
        self,
        repo: TranscriptRepository,
        lang: str = "th",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repo = repo
        self._lang = lang
        self._session: Optional[Session] = None
        self._segments: List[Segment] = []
        self._updating_table = False
        self._auto_scroll = True
        self._last_saved_path: Optional[Path] = None
        self._last_saved_fmt: str = "txt"

        # Optional media playback for file sessions
        self._player = QMediaPlayer(self)
        self._audio_output = QAudioOutput(self)
        self._player.setAudioOutput(self._audio_output)
        self._player.positionChanged.connect(self._on_player_position)
        self._player.durationChanged.connect(self._on_player_duration)
        self._player.playbackStateChanged.connect(self._on_player_state)

        self._build_ui()
        self.retranslate(self._lang)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # Compact icon-driven toolbar: search + copy + save + video editor subtitles menu
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)

        self._search_input = QLineEdit()
        self._search_input.textChanged.connect(self._apply_filter)
        toolbar.addWidget(self._search_input, stretch=1)

        self._match_label = QLabel("")
        self._match_label.setObjectName("MutedText")
        toolbar.addWidget(self._match_label)

        self._copy_btn = QPushButton()
        self._copy_btn.setObjectName("IconBtn")
        self._copy_btn.setIcon(make_icon("copy", "#1F2937", 16))
        self._copy_btn.setIconSize(QSize(16, 16))
        self._copy_btn.clicked.connect(self._copy_all)
        toolbar.addWidget(self._copy_btn)

        self._save_btn = QPushButton()
        self._save_btn.setObjectName("IconBtn")
        self._save_btn.setIcon(make_icon("save", "#1F2937", 16))
        self._save_btn.setIconSize(QSize(16, 16))
        self._save_btn.clicked.connect(self.save_transcript_as)
        toolbar.addWidget(self._save_btn)

        self._nle_btn = QPushButton()
        self._nle_btn.setObjectName("PrimaryButton")
        self._nle_btn.setIcon(make_icon("subtitles", "#FFFFFF", 16))
        self._nle_btn.setIconSize(QSize(16, 16))
        self._nle_menu = QMenu(self)

        self._act_nle_srt = QAction(self)
        self._act_nle_srt.triggered.connect(lambda: self._export("nle_srt"))
        self._nle_menu.addAction(self._act_nle_srt)

        self._act_nle_beside = QAction(self)
        self._act_nle_beside.triggered.connect(self._export_beside_video)
        self._nle_menu.addAction(self._act_nle_beside)

        self._nle_menu.addSeparator()

        self._act_nle_fcpxml = QAction(self)
        self._act_nle_fcpxml.triggered.connect(lambda: self._export("fcpxml"))
        self._nle_menu.addAction(self._act_nle_fcpxml)

        self._act_nle_vtt = QAction(self)
        self._act_nle_vtt.triggered.connect(lambda: self._export("vtt"))
        self._nle_menu.addAction(self._act_nle_vtt)

        self._nle_menu.addSeparator()

        self._act_nle_txt = QAction(self)
        self._act_nle_txt.triggered.connect(lambda: self._export("txt"))
        self._nle_menu.addAction(self._act_nle_txt)

        self._nle_btn.setMenu(self._nle_menu)
        toolbar.addWidget(self._nle_btn)

        layout.addLayout(toolbar)

        # Compact media playback bar (shown only when session has an existing local media file)
        self._media_bar = QFrame()
        self._media_bar.setObjectName("Panel")
        media_layout = QHBoxLayout(self._media_bar)
        media_layout.setContentsMargins(10, 5, 10, 5)
        media_layout.setSpacing(8)

        self._play_btn = QPushButton()
        self._play_btn.setObjectName("IconBtn")
        self._play_btn.setIcon(make_icon("play", "#1F2937", 15))
        self._play_btn.setIconSize(QSize(15, 15))
        self._play_btn.clicked.connect(self._toggle_playback)
        media_layout.addWidget(self._play_btn)

        self._media_slider = QSlider(Qt.Orientation.Horizontal)
        self._media_slider.setRange(0, 0)
        self._media_slider.sliderMoved.connect(self._seek_ms)
        media_layout.addWidget(self._media_slider, stretch=1)

        self._media_time_label = QLabel("00:00 / 00:00")
        self._media_time_label.setObjectName("MutedText")
        media_layout.addWidget(self._media_time_label)

        self._media_hint = QLabel("")
        self._media_hint.setObjectName("MutedText")
        media_layout.addWidget(self._media_hint)

        self._media_bar.setVisible(False)
        layout.addWidget(self._media_bar)

        # Transcript table
        self._table = QTableWidget(0, 4)
        self._table.setWordWrap(True)
        self._table.setAlternatingRowColors(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)

        header = self._table.horizontalHeader()
        header.setSectionResizeMode(self.COL_TIME, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(self.COL_SPEAKER, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(self.COL_LANG, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(self.COL_TEXT, QHeaderView.ResizeMode.Stretch)

        self._table.cellChanged.connect(self._on_cell_changed)
        self._table.cellClicked.connect(self._on_cell_clicked)
        layout.addWidget(self._table, stretch=1)

    def retranslate(self, lang: str) -> None:
        self._lang = lang
        self._search_input.setPlaceholderText(tr("viewer_search", lang))
        self._copy_btn.setToolTip(tr("viewer_tip_copy", lang))
        self._save_btn.setToolTip(tr("viewer_tip_save", lang))
        self._nle_btn.setText(tr("viewer_nle_btn", lang))
        self._nle_btn.setToolTip(tr("viewer_tip_nle", lang))
        self._act_nle_srt.setText(tr("viewer_nle_srt", lang))
        self._act_nle_beside.setText(tr("viewer_nle_beside", lang))
        self._act_nle_fcpxml.setText(tr("viewer_nle_fcpxml", lang))
        self._act_nle_vtt.setText(tr("viewer_nle_vtt", lang))
        self._act_nle_txt.setText(tr("viewer_nle_txt", lang))
        self._play_btn.setToolTip(tr("viewer_tip_play", lang))
        self._media_hint.setText(tr("viewer_media_hint", lang))
        self._table.setHorizontalHeaderLabels([
            tr("viewer_col_time", lang),
            tr("viewer_col_speaker", lang),
            tr("viewer_col_lang", lang),
            tr("viewer_col_text", lang),
        ])
        self._update_match_label()

    @property
    def has_segments(self) -> bool:
        return bool(self._segments)

    def set_auto_scroll(self, enabled: bool) -> None:
        self._auto_scroll = enabled

    def clear(self) -> None:
        self.stop_media()
        self._session = None
        self._segments = []
        self._last_saved_path = None
        self._updating_table = True
        self._table.setRowCount(0)
        self._updating_table = False
        self._match_label.setText("")
        self._media_bar.setVisible(False)
        self._act_nle_beside.setEnabled(False)

    def set_session(self, session: Session, segments: Optional[List[Segment]] = None) -> None:
        self.stop_media()
        self._session = session
        self._last_saved_path = None
        self._segments = list(segments) if segments is not None else self._repo.get_segments(session.id)
        self._populate_table()
        self._setup_media_bar()

    def append_segment(self, segment: Segment) -> None:
        self._segments.append(segment)
        query = self._search_input.text().strip().lower()
        if query and query not in segment.text.lower() and query not in (segment.speaker or "").lower():
            self._update_match_label()
            return
        self._append_row(segment)
        if self._auto_scroll:
            self._table.scrollToBottom()
        self._update_match_label()

    def stop_media(self) -> None:
        self._player.stop()
        self._player.setSource(QUrl())
        self._play_btn.setIcon(make_icon("play", "#1F2937", 15))

    def save_transcript(self) -> None:
        """Save to last path if available, otherwise open Save As dialog."""
        if not self._segments:
            QMessageBox.information(self, tr("menu_save", self._lang), tr("viewer_no_segments", self._lang))
            return
        if self._last_saved_path is not None:
            try:
                save_export(self._last_saved_path, self._last_saved_fmt, self._segments, session=self._session)
                self._match_label.setText(self._last_saved_path.name)
                return
            except Exception as exc:
                QMessageBox.critical(self, tr("viewer_export_fail", self._lang), str(exc))
                return
        self.save_transcript_as()

    def save_transcript_as(self) -> None:
        """Open Save As dialog supporting TXT, NLE SRT, VTT, and FCPXML."""
        if not self._segments:
            QMessageBox.information(self, tr("menu_save_as", self._lang), tr("viewer_no_segments", self._lang))
            return
        stem = default_export_stem(self._session)
        filters = (
            "Text File with Start Time (*.txt);;"
            "Subtitle SRT — Premiere / CapCut / DaVinci / Filmcraft (*.srt);;"
            "Final Cut XML — iMovie / DaVinci / FCP (*.fcpxml);;"
            "WebVTT Subtitle (*.vtt)"
        )
        file_path, selected_filter = QFileDialog.getSaveFileName(
            self,
            tr("menu_save_as", self._lang),
            f"{stem}.txt",
            filters,
        )
        if not file_path:
            return
        p = Path(file_path)
        ext = p.suffix.lower().lstrip(".")
        if not ext:
            if ".srt" in selected_filter:
                ext = "srt"
            elif ".fcpxml" in selected_filter:
                ext = "fcpxml"
            elif ".vtt" in selected_filter:
                ext = "vtt"
            else:
                ext = "txt"
            p = p.with_suffix(f".{ext}")

        fmt = "nle_srt" if ext == "srt" else ext
        try:
            save_export(p, fmt, self._segments, session=self._session)
            self._last_saved_path = p
            self._last_saved_fmt = fmt
            QMessageBox.information(
                self,
                tr("menu_save", self._lang),
                tr("viewer_export_done", self._lang, path=str(p)),
            )
        except Exception as exc:
            QMessageBox.critical(self, tr("viewer_export_fail", self._lang), str(exc))

    def _setup_media_bar(self) -> None:
        has_local_media = bool(self._session and self._session.source_path and Path(self._session.source_path).exists())
        self._act_nle_beside.setEnabled(has_local_media)
        if has_local_media and self._session and self._session.source_path:
            self._player.setSource(QUrl.fromLocalFile(self._session.source_path))
            self._media_bar.setVisible(True)
        else:
            self._media_bar.setVisible(False)

    def _populate_table(self) -> None:
        self._updating_table = True
        self._table.setRowCount(0)
        query = self._search_input.text().strip().lower()
        for seg in self._segments:
            if query and query not in seg.text.lower() and query not in (seg.speaker or "").lower():
                continue
            self._append_row(seg)
        self._updating_table = False
        self._update_match_label()

    def _append_row(self, seg: Segment) -> None:
        was_updating = self._updating_table
        self._updating_table = True
        row = self._table.rowCount()
        self._table.insertRow(row)

        ts_text = f"{format_timestamp_display(seg.start)} - {format_timestamp_display(seg.end)}"
        ts_item = QTableWidgetItem(ts_text)
        ts_item.setFlags(ts_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        ts_item.setData(Qt.ItemDataRole.UserRole, seg.id)
        ts_item.setData(Qt.ItemDataRole.UserRole + 1, seg.start)
        self._table.setItem(row, self.COL_TIME, ts_item)

        speaker_item = QTableWidgetItem(seg.speaker or "")
        speaker_item.setData(Qt.ItemDataRole.UserRole, seg.id)
        self._table.setItem(row, self.COL_SPEAKER, speaker_item)

        lang_item = QTableWidgetItem((seg.language or "").upper())
        lang_item.setFlags(lang_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        lang_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self._table.setItem(row, self.COL_LANG, lang_item)

        text_item = QTableWidgetItem(seg.text)
        text_item.setData(Qt.ItemDataRole.UserRole, seg.id)
        self._table.setItem(row, self.COL_TEXT, text_item)

        self._updating_table = was_updating

    def _apply_filter(self) -> None:
        self._populate_table()

    def _update_match_label(self) -> None:
        query = self._search_input.text().strip()
        unit = tr("seg_unit", self._lang)
        if not self._segments:
            self._match_label.setText("")
        elif query:
            self._match_label.setText(f"{self._table.rowCount()} / {len(self._segments)} {unit}")
        else:
            self._match_label.setText(f"{len(self._segments)} {unit}")

    def _on_cell_changed(self, row: int, col: int) -> None:
        if self._updating_table:
            return
        item = self._table.item(row, col)
        if item is None:
            return
        seg_id = item.data(Qt.ItemDataRole.UserRole)
        if seg_id is None:
            return

        new_val = item.text().strip()
        if col == self.COL_TEXT:
            self._repo.update_segment(int(seg_id), text=new_val)
            for s in self._segments:
                if s.id == seg_id:
                    s.text = new_val
                    s.is_edited = True
                    break
        elif col == self.COL_SPEAKER:
            self._repo.update_segment(int(seg_id), speaker=new_val)
            for s in self._segments:
                if s.id == seg_id:
                    s.speaker = new_val or None
                    break

    def _on_cell_clicked(self, row: int, col: int) -> None:
        if col == self.COL_TIME and self._media_bar.isVisible():
            item = self._table.item(row, self.COL_TIME)
            if item is not None:
                start_sec = float(item.data(Qt.ItemDataRole.UserRole + 1) or 0.0)
                self._player.setPosition(int(start_sec * 1000))
                if self._player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                    self._player.play()

    def _toggle_playback(self) -> None:
        if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def _seek_ms(self, pos_ms: int) -> None:
        self._player.setPosition(pos_ms)

    def _on_player_position(self, pos_ms: int) -> None:
        if not self._media_slider.isSliderDown():
            self._media_slider.setValue(pos_ms)
        dur = self._player.duration()
        self._media_time_label.setText(
            f"{format_timestamp_display(pos_ms / 1000.0)} / {format_timestamp_display(dur / 1000.0)}"
        )

    def _on_player_duration(self, dur_ms: int) -> None:
        self._media_slider.setRange(0, max(0, dur_ms))
        self._media_time_label.setText(f"00:00 / {format_timestamp_display(dur_ms / 1000.0)}")

    def _on_player_state(self, state: QMediaPlayer.PlaybackState) -> None:
        icon_name = "pause" if state == QMediaPlayer.PlaybackState.PlayingState else "play"
        self._play_btn.setIcon(make_icon(icon_name, "#1F2937", 15))

    def _copy_all(self) -> None:
        if not self._segments:
            return
        text = export_txt(self._segments, session=self._session, include_timestamps=True)
        QGuiApplication.clipboard().setText(text)
        self._match_label.setText(tr("viewer_copied", self._lang))

    def _export_beside_video(self) -> None:
        if not self._segments:
            QMessageBox.information(self, tr("menu_save", self._lang), tr("viewer_no_segments", self._lang))
            return
        if not self._session or not self._session.source_path:
            self._export("nle_srt")
            return
        target = Path(self._session.source_path).with_suffix(".srt")
        try:
            save_export(target, "nle_srt", self._segments, session=self._session)
            self._last_saved_path = target
            self._last_saved_fmt = "nle_srt"
            QMessageBox.information(
                self,
                tr("menu_save", self._lang),
                tr("viewer_export_done", self._lang, path=str(target)),
            )
        except Exception as exc:
            QMessageBox.critical(self, tr("viewer_export_fail", self._lang), str(exc))

    def _export(self, fmt: str) -> None:
        if not self._segments:
            QMessageBox.information(self, tr("menu_save", self._lang), tr("viewer_no_segments", self._lang))
            return
        stem = default_export_stem(self._session)
        ext = "srt" if fmt == "nle_srt" else fmt.lower()
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            tr("menu_save_as", self._lang),
            f"{stem}.{ext}",
            f"{ext.upper()} Files (*.{ext})",
        )
        if not file_path:
            return
        p = Path(file_path)
        try:
            save_export(p, fmt, self._segments, session=self._session)
            self._last_saved_path = p
            self._last_saved_fmt = fmt
            QMessageBox.information(
                self,
                tr("menu_save", self._lang),
                tr("viewer_export_done", self._lang, path=str(p)),
            )
        except Exception as exc:
            QMessageBox.critical(self, tr("viewer_export_fail", self._lang), str(exc))
