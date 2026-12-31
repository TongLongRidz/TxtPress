"""Categorized Settings screen: Preferences (Language & Scale), Model & Compute, Audio & Live, Storage."""

from __future__ import annotations

import os
from typing import Callable, Optional

from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from txtpress.audio.capture import list_microphone_devices
from txtpress.config import (
    AppSettings,
    SUPPORTED_DEVICES,
    SUPPORTED_LANGUAGES,
    SUPPORTED_MODELS,
    SUPPORTED_UI_LANGUAGES,
    SettingsManager,
    UI_SCALE_MAX,
    UI_SCALE_MIN,
    UI_SCALE_PRESETS,
    UI_SCALE_STEP,
)
from txtpress.storage.database import TranscriptRepository
from txtpress.transcription.engine import TranscriptionEngine, detect_available_devices
from txtpress.ui.i18n import tr


class _DownloadWorker(QObject):
    finished = Signal(str)
    failed = Signal(str)

    def __init__(self, engine: TranscriptionEngine, model_id: str) -> None:
        super().__init__()
        self._engine = engine
        self._model_id = model_id

    def run(self) -> None:
        try:
            self._engine.download_model_by_name(self._model_id)
            self.finished.emit(self._model_id)
        except Exception as exc:
            self.failed.emit(str(exc))


class SettingsView(QWidget):
    TAB_PREFS = 0
    TAB_MODEL = 1
    TAB_AUDIO = 2
    TAB_STORAGE = 3

    def __init__(
        self,
        settings_mgr: SettingsManager,
        engine: TranscriptionEngine,
        repo: TranscriptRepository,
        on_settings_saved: Callable[[AppSettings], None],
        on_scale_changed: Optional[Callable[[float], None]] = None,
        on_language_changed: Optional[Callable[[str], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._settings_mgr = settings_mgr
        self._engine = engine
        self._repo = repo
        self._lang = settings_mgr.settings.ui_language
        self._on_settings_saved = on_settings_saved
        self._on_scale_changed = on_scale_changed
        self._on_language_changed = on_language_changed
        self._dl_thread: Optional[QThread] = None
        self._dl_worker: Optional[_DownloadWorker] = None
        self._hw_probed = False
        self._build_ui()
        self.load_from_settings(probe_devices=False)
        self.retranslate(self._lang)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        self._title_label = QLabel()
        self._title_label.setObjectName("PageTitle")
        hdr.addWidget(self._title_label)
        hdr.addStretch()

        self._save_btn = QPushButton()
        self._save_btn.setObjectName("PrimaryButton")
        self._save_btn.clicked.connect(self._save)
        hdr.addWidget(self._save_btn)
        root.addLayout(hdr)

        self._status_banner = QLabel("")
        self._status_banner.setObjectName("InfoBanner")
        self._status_banner.setVisible(False)
        root.addWidget(self._status_banner)

        # Categorized Tabs
        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_prefs_tab(), "")
        self._tabs.addTab(self._build_model_tab(), "")
        self._tabs.addTab(self._build_audio_tab(), "")
        self._tabs.addTab(self._build_storage_tab(), "")
        root.addWidget(self._tabs, stretch=1)

    @staticmethod
    def _wrap_scroll(inner: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(inner)
        return scroll

    @staticmethod
    def _make_section(parent_layout: QVBoxLayout) -> tuple[QLabel, QFrame]:
        lbl = QLabel()
        lbl.setObjectName("SectionTitle")
        parent_layout.addWidget(lbl)
        frame = QFrame()
        frame.setObjectName("Panel")
        parent_layout.addWidget(frame)
        return lbl, frame

    def _build_prefs_tab(self) -> QScrollArea:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(14)

        # Language section
        self._sec_lang_lbl, sec_lang = self._make_section(layout)
        form_lang = QFormLayout(sec_lang)
        form_lang.setContentsMargins(16, 14, 16, 14)
        form_lang.setSpacing(10)

        self._lbl_ui_lang = QLabel()
        self._ui_lang_combo = QComboBox()
        for code, label in SUPPORTED_UI_LANGUAGES:
            self._ui_lang_combo.addItem(label, code)
        self._ui_lang_combo.currentIndexChanged.connect(self._on_ui_lang_combo_changed)
        form_lang.addRow(self._lbl_ui_lang, self._ui_lang_combo)

        # Scale section
        self._sec_scale_lbl, sec_scale = self._make_section(layout)
        scale_row = QHBoxLayout(sec_scale)
        scale_row.setContentsMargins(16, 14, 16, 14)
        scale_row.setSpacing(8)

        self._lbl_zoom = QLabel()
        scale_row.addWidget(self._lbl_zoom)

        self._zoom_out_btn = QPushButton()
        self._zoom_out_btn.clicked.connect(self._zoom_out)
        scale_row.addWidget(self._zoom_out_btn)

        self._scale_combo = QComboBox()
        for preset in UI_SCALE_PRESETS:
            self._scale_combo.addItem(f"{int(round(preset * 100))}%", preset)
        self._scale_combo.currentIndexChanged.connect(self._on_scale_combo_changed)
        scale_row.addWidget(self._scale_combo)

        self._zoom_in_btn = QPushButton()
        self._zoom_in_btn.clicked.connect(self._zoom_in)
        scale_row.addWidget(self._zoom_in_btn)

        self._reset_scale_btn = QPushButton()
        self._reset_scale_btn.clicked.connect(self._reset_scale)
        scale_row.addWidget(self._reset_scale_btn)

        self._scale_value_label = QLabel("")
        self._scale_value_label.setObjectName("MutedText")
        scale_row.addWidget(self._scale_value_label)
        scale_row.addStretch()

        layout.addStretch()
        return self._wrap_scroll(page)

    def _build_model_tab(self) -> QScrollArea:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(14)

        self._sec_compute_lbl, sec1 = self._make_section(layout)
        form1 = QFormLayout(sec1)
        form1.setContentsMargins(16, 14, 16, 14)
        form1.setSpacing(10)

        self._lbl_active_model = QLabel()
        self._model_combo = QComboBox()
        for mid, desc in SUPPORTED_MODELS:
            self._model_combo.addItem(desc, mid)
        form1.addRow(self._lbl_active_model, self._model_combo)

        self._lbl_device = QLabel()
        self._device_combo = QComboBox()
        for code, desc in SUPPORTED_DEVICES:
            self._device_combo.addItem(desc, code)
        form1.addRow(self._lbl_device, self._device_combo)

        self._hw_lbl = QLabel(f"Hardware: {os.cpu_count() or 4} logical CPU threads")
        self._hw_lbl.setObjectName("MutedText")
        form1.addRow("", self._hw_lbl)

        self._lbl_quant = QLabel()
        self._compute_combo = QComboBox()
        for c in ("auto", "int8", "float16", "float32"):
            self._compute_combo.addItem(c, c)
        form1.addRow(self._lbl_quant, self._compute_combo)

        self._lbl_threads = QLabel()
        self._threads_spin = QSpinBox()
        self._threads_spin.setRange(0, max(32, os.cpu_count() or 16))
        self._threads_spin.setSpecialValueText("Auto")
        form1.addRow(self._lbl_threads, self._threads_spin)

        self._lbl_beam = QLabel()
        self._beam_spin = QSpinBox()
        self._beam_spin.setRange(1, 8)
        form1.addRow(self._lbl_beam, self._beam_spin)

        self._unload_idle_cb = QCheckBox()
        form1.addRow("", self._unload_idle_cb)

        self._sec_models_lbl, sec4 = self._make_section(layout)
        m_layout = QVBoxLayout(sec4)
        m_layout.setContentsMargins(16, 14, 16, 14)
        m_layout.setSpacing(8)

        m_top = QHBoxLayout()
        self._models_dir_label = QLabel("")
        self._models_dir_label.setObjectName("MutedText")
        m_top.addWidget(self._models_dir_label, stretch=1)

        self._unload_now_btn = QPushButton()
        self._unload_now_btn.clicked.connect(self._unload_now)
        m_top.addWidget(self._unload_now_btn)
        m_layout.addLayout(m_top)

        self._models_table = QTableWidget(0, 4)
        self._models_table.verticalHeader().setVisible(False)
        self._models_table.setFixedHeight(200)
        mhdr = self._models_table.horizontalHeader()
        mhdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        mhdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        mhdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        mhdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        m_layout.addWidget(self._models_table)

        layout.addStretch()
        return self._wrap_scroll(page)

    def _build_audio_tab(self) -> QScrollArea:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(14)

        self._sec_audio_lbl, sec2 = self._make_section(layout)
        form2 = QFormLayout(sec2)
        form2.setContentsMargins(16, 14, 16, 14)
        form2.setSpacing(10)

        self._lbl_default_lang = QLabel()
        self._lang_combo = QComboBox()
        for code, label in SUPPORTED_LANGUAGES:
            self._lang_combo.addItem(label, code)
        form2.addRow(self._lbl_default_lang, self._lang_combo)

        self._include_mic_cb = QCheckBox()
        form2.addRow("", self._include_mic_cb)

        self._lbl_mic_device = QLabel()
        self._mic_combo = QComboBox()
        form2.addRow(self._lbl_mic_device, self._mic_combo)

        self._fallback_cb = QCheckBox()
        form2.addRow("", self._fallback_cb)

        self._sec_vad_lbl, sec3 = self._make_section(layout)
        form3 = QFormLayout(sec3)
        form3.setContentsMargins(16, 14, 16, 14)
        form3.setSpacing(10)

        self._lbl_vad = QLabel()
        self._vad_spin = QDoubleSpinBox()
        self._vad_spin.setRange(0.002, 0.150)
        self._vad_spin.setSingleStep(0.002)
        self._vad_spin.setDecimals(3)
        form3.addRow(self._lbl_vad, self._vad_spin)

        self._lbl_silence = QLabel()
        self._silence_spin = QDoubleSpinBox()
        self._silence_spin.setRange(0.30, 3.00)
        self._silence_spin.setSingleStep(0.10)
        self._silence_spin.setSuffix(" s")
        form3.addRow(self._lbl_silence, self._silence_spin)

        self._lbl_max_chunk = QLabel()
        self._max_chunk_spin = QDoubleSpinBox()
        self._max_chunk_spin.setRange(4.0, 25.0)
        self._max_chunk_spin.setSingleStep(1.0)
        self._max_chunk_spin.setSuffix(" s")
        form3.addRow(self._lbl_max_chunk, self._max_chunk_spin)

        self._autoscroll_cb = QCheckBox()
        form3.addRow("", self._autoscroll_cb)

        layout.addStretch()
        return self._wrap_scroll(page)

    def _build_storage_tab(self) -> QScrollArea:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(18, 16, 18, 18)
        layout.setSpacing(14)

        self._sec_storage_lbl, sec5 = self._make_section(layout)
        s_layout = QHBoxLayout(sec5)
        s_layout.setContentsMargins(16, 14, 16, 14)

        self._storage_label = QLabel("")
        self._storage_label.setObjectName("MutedText")
        s_layout.addWidget(self._storage_label, stretch=1)

        self._clear_btn = QPushButton()
        self._clear_btn.setObjectName("DangerButton")
        self._clear_btn.clicked.connect(self._clear_all_sessions)
        s_layout.addWidget(self._clear_btn)

        layout.addStretch()
        return self._wrap_scroll(page)

    def select_tab(self, index: int) -> None:
        if 0 <= index < self._tabs.count():
            self._tabs.setCurrentIndex(index)

    def retranslate(self, lang: str) -> None:
        self._lang = lang
        self._title_label.setText(tr("settings_title", lang))
        self._save_btn.setText(tr("settings_save_btn", lang))

        self._tabs.setTabText(self.TAB_PREFS, tr("tab_prefs", lang))
        self._tabs.setTabText(self.TAB_MODEL, tr("tab_model", lang))
        self._tabs.setTabText(self.TAB_AUDIO, tr("tab_audio", lang))
        self._tabs.setTabText(self.TAB_STORAGE, tr("tab_storage", lang))

        self._sec_lang_lbl.setText(tr("sec_language", lang))
        self._lbl_ui_lang.setText(tr("lbl_ui_lang", lang))
        self._sec_scale_lbl.setText(tr("sec_scale", lang))
        self._lbl_zoom.setText(tr("lbl_zoom", lang))
        self._zoom_out_btn.setText(tr("btn_zoom_out", lang))
        self._zoom_in_btn.setText(tr("btn_zoom_in", lang))
        self._reset_scale_btn.setText(tr("btn_zoom_reset", lang))
        self.sync_scale_display(self._settings_mgr.settings.ui_scale)

        self._sec_compute_lbl.setText(tr("sec_compute", lang))
        self._lbl_active_model.setText(tr("lbl_active_model", lang))
        self._lbl_device.setText(tr("lbl_device", lang))
        self._lbl_quant.setText(tr("lbl_quant", lang))
        self._lbl_threads.setText(tr("lbl_threads", lang))
        self._lbl_beam.setText(tr("lbl_beam", lang))
        self._unload_idle_cb.setText(tr("cb_unload_idle", lang))
        self._sec_models_lbl.setText(tr("sec_local_models", lang))
        self._unload_now_btn.setText(tr("btn_unload_now", lang))
        self._models_table.setHorizontalHeaderLabels([
            tr("col_model", lang),
            tr("col_status", lang),
            tr("col_size", lang),
            tr("col_action", lang),
        ])

        self._sec_audio_lbl.setText(tr("sec_audio", lang))
        self._lbl_default_lang.setText(tr("lbl_default_lang", lang))
        self._include_mic_cb.setText(tr("cb_include_mic", lang))
        self._lbl_mic_device.setText(tr("lbl_mic_device", lang))
        self._fallback_cb.setText(tr("cb_fallback", lang))
        self._sec_vad_lbl.setText(tr("sec_vad", lang))
        self._lbl_vad.setText(tr("lbl_vad", lang))
        self._lbl_silence.setText(tr("lbl_silence", lang))
        self._lbl_max_chunk.setText(tr("lbl_max_chunk", lang))
        self._autoscroll_cb.setText(tr("cb_autoscroll", lang))

        self._sec_storage_lbl.setText(tr("sec_storage", lang))
        self._clear_btn.setText(tr("btn_delete_all", lang))
        self.refresh_models_and_storage()

    def load_from_settings(self, probe_devices: bool = True) -> None:
        s = self._settings_mgr.settings
        self._ui_lang_combo.blockSignals(True)
        self._set_combo_data(self._ui_lang_combo, s.ui_language)
        self._ui_lang_combo.blockSignals(False)

        self._set_combo_data(self._model_combo, s.model_name)
        self._set_combo_data(self._device_combo, s.compute_device)
        self._set_combo_data(self._compute_combo, s.compute_type)
        self._threads_spin.setValue(s.cpu_threads)
        self._beam_spin.setValue(s.beam_size)
        self._unload_idle_cb.setChecked(s.unload_model_when_idle)

        self._set_combo_data(self._lang_combo, s.language_mode)
        self._include_mic_cb.setChecked(s.include_microphone)
        self._fallback_cb.setChecked(s.allow_system_fallback)

        self._mic_combo.clear()
        self._mic_combo.addItem(tr("mic_default", self._lang), None)
        if probe_devices:
            for name in list_microphone_devices():
                self._mic_combo.addItem(name, name)
        elif s.microphone_device:
            self._mic_combo.addItem(s.microphone_device, s.microphone_device)
        self._set_combo_data(self._mic_combo, s.microphone_device)

        self._vad_spin.setValue(s.vad_threshold)
        self._silence_spin.setValue(s.silence_commit_sec)
        self._max_chunk_spin.setValue(s.max_chunk_sec)
        self._autoscroll_cb.setChecked(s.auto_scroll)
        self.sync_scale_display(s.ui_scale)

        self.refresh_models_and_storage()

    def sync_scale_display(self, scale: float) -> None:
        pct = int(round(scale * 100))
        self._scale_value_label.setText(tr("lbl_current_scale", self._lang, pct=pct))
        self._scale_combo.blockSignals(True)
        matched = False
        for i in range(self._scale_combo.count()):
            if abs(float(self._scale_combo.itemData(i)) - scale) < 0.01:
                self._scale_combo.setCurrentIndex(i)
                matched = True
                break
        if not matched:
            self._scale_combo.setCurrentIndex(-1)
        self._scale_combo.blockSignals(False)

    def _on_ui_lang_combo_changed(self, idx: int) -> None:
        if idx < 0:
            return
        code = str(self._ui_lang_combo.itemData(idx) or "th")
        if self._on_language_changed is not None:
            self._on_language_changed(code)

    def _apply_scale(self, scale: float) -> None:
        clamped = round(max(UI_SCALE_MIN, min(UI_SCALE_MAX, scale)), 2)
        self.sync_scale_display(clamped)
        if self._on_scale_changed is not None:
            self._on_scale_changed(clamped)

    def _zoom_in(self) -> None:
        self._apply_scale(self._settings_mgr.settings.ui_scale + UI_SCALE_STEP)

    def _zoom_out(self) -> None:
        self._apply_scale(self._settings_mgr.settings.ui_scale - UI_SCALE_STEP)

    def _reset_scale(self) -> None:
        self._apply_scale(1.0)

    def _on_scale_combo_changed(self, idx: int) -> None:
        if idx < 0:
            return
        val = self._scale_combo.itemData(idx)
        if val is not None:
            self._apply_scale(float(val))

    def ensure_hardware_probed(self) -> None:
        if self._hw_probed:
            return
        self._hw_probed = True
        hw = detect_available_devices()
        cuda_note = "CUDA GPU detected" if hw["cuda_available"] else "No CUDA GPU detected (CPU)"
        self._hw_lbl.setText(f"Hardware: {hw['cpu_cores']} logical CPU threads · {cuda_note}")
        s = self._settings_mgr.settings
        self._mic_combo.clear()
        self._mic_combo.addItem(tr("mic_default", self._lang), None)
        for name in list_microphone_devices():
            self._mic_combo.addItem(name, name)
        self._set_combo_data(self._mic_combo, s.microphone_device)

    def refresh_models_and_storage(self) -> None:
        s = self._settings_mgr.settings
        self._models_dir_label.setText(f"Models: {s.resolved_models_dir()}")
        statuses = self._engine.list_model_statuses()
        self._models_table.setRowCount(0)
        for item in statuses:
            r = self._models_table.rowCount()
            self._models_table.insertRow(r)
            self._models_table.setItem(r, 0, QTableWidgetItem(item["id"]))
            self._models_table.setItem(
                r,
                1,
                QTableWidgetItem(
                    tr("status_downloaded", self._lang)
                    if item["downloaded"]
                    else tr("status_not_downloaded", self._lang)
                ),
            )
            size_mb = item["size_bytes"] / (1024 * 1024)
            self._models_table.setItem(r, 2, QTableWidgetItem(f"{size_mb:.1f} MB" if item["downloaded"] else "-"))

            btn = QPushButton(tr("btn_delete", self._lang) if item["downloaded"] else tr("btn_download", self._lang))
            mid = item["id"]
            if item["downloaded"]:
                btn.clicked.connect(lambda _=False, m=mid: self._delete_model(m))
            else:
                btn.clicked.connect(lambda _=False, m=mid: self._download_model(m))
            self._models_table.setCellWidget(r, 3, btn)

        stats = self._repo.get_stats()
        db_kb = stats["db_size_bytes"] / 1024.0
        self._storage_label.setText(
            f"{s.resolved_db_path()} · {stats['total_sessions']} sessions · {db_kb:.1f} KB"
        )

    def _save(self) -> None:
        s = self._settings_mgr.settings
        s.ui_language = str(self._ui_lang_combo.currentData() or "th")
        s.model_name = str(self._model_combo.currentData())
        s.compute_device = str(self._device_combo.currentData())
        s.compute_type = str(self._compute_combo.currentData())
        s.cpu_threads = int(self._threads_spin.value())
        s.beam_size = int(self._beam_spin.value())
        s.unload_model_when_idle = self._unload_idle_cb.isChecked()

        s.language_mode = str(self._lang_combo.currentData())
        s.include_microphone = self._include_mic_cb.isChecked()
        s.microphone_device = self._mic_combo.currentData()
        s.allow_system_fallback = self._fallback_cb.isChecked()

        s.vad_threshold = float(self._vad_spin.value())
        s.silence_commit_sec = float(self._silence_spin.value())
        s.max_chunk_sec = float(self._max_chunk_spin.value())
        s.auto_scroll = self._autoscroll_cb.isChecked()

        self._settings_mgr.save(s)
        self._engine.update_settings(s)
        self._on_settings_saved(s)
        self._show_info(tr("settings_saved_msg", self._lang))

    def _unload_now(self) -> None:
        self._engine.unload()
        self._show_info(tr("dlg_unload_msg", self._lang))

    def _download_model(self, model_id: str) -> None:
        if self._dl_thread and self._dl_thread.isRunning():
            return
        self._show_info(f"Downloading '{model_id}'...")
        self._dl_thread = QThread(self)
        self._dl_worker = _DownloadWorker(self._engine, model_id)
        self._dl_worker.moveToThread(self._dl_thread)
        self._dl_thread.started.connect(self._dl_worker.run)
        self._dl_worker.finished.connect(self._on_download_done)
        self._dl_worker.failed.connect(self._on_download_failed)
        self._dl_worker.finished.connect(self._dl_thread.quit)
        self._dl_worker.failed.connect(self._dl_thread.quit)
        self._dl_thread.finished.connect(self._cleanup_dl)
        self._dl_thread.start()

    def _on_download_done(self, model_id: str) -> None:
        self._show_info(f"Model '{model_id}' ready.")
        self.refresh_models_and_storage()

    def _on_download_failed(self, err: str) -> None:
        QMessageBox.critical(self, "Download Failed", err)
        self._status_banner.setVisible(False)

    def _cleanup_dl(self) -> None:
        if self._dl_worker:
            self._dl_worker.deleteLater()
            self._dl_worker = None
        if self._dl_thread:
            self._dl_thread.deleteLater()
            self._dl_thread = None

    def _delete_model(self, model_id: str) -> None:
        reply = QMessageBox.question(
            self,
            tr("btn_delete", self._lang),
            f"Delete local files for model '{model_id}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._engine.delete_model_by_name(model_id)
            self.refresh_models_and_storage()

    def _clear_all_sessions(self) -> None:
        reply = QMessageBox.question(
            self,
            tr("dlg_clear_title", self._lang),
            tr("dlg_clear_msg", self._lang),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._repo.delete_all_sessions()
            self.refresh_models_and_storage()
            self._on_settings_saved(self._settings_mgr.settings)

    def _show_info(self, text: str) -> None:
        self._status_banner.setText(text)
        self._status_banner.setVisible(True)

    @staticmethod
    def _set_combo_data(combo: QComboBox, value) -> None:
        for i in range(combo.count()):
            if combo.itemData(i) == value:
                combo.setCurrentIndex(i)
                return
