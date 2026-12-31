"""Main application window with Home button on far-left of Menu Bar, File Save/Save As, Thai default i18n, and live Scale."""

from __future__ import annotations

from typing import Dict, Optional

from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from txtpress import APP_NAME
from txtpress.config import (
    AppSettings,
    SettingsManager,
    UI_SCALE_MAX,
    UI_SCALE_MIN,
    UI_SCALE_PRESETS,
    UI_SCALE_STEP,
)
from txtpress.storage.database import TranscriptRepository
from txtpress.transcription.engine import TranscriptionEngine
from txtpress.ui.file_view import FileTranscriptionView
from txtpress.ui.history_view import HistoryView, SessionDetailView
from txtpress.ui.i18n import tr
from txtpress.ui.icons import make_icon
from txtpress.ui.live_view import LiveTranscriptionView
from txtpress.ui.settings_view import SettingsView
from txtpress.ui.theme import build_stylesheet
from txtpress.ui.transcript_viewer import TranscriptViewerWidget


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1100, 720)
        self.setMinimumSize(820, 560)

        self._settings_mgr = SettingsManager()
        self._settings = self._settings_mgr.settings
        self._lang = self._settings.ui_language or "th"
        self._repo = TranscriptRepository(self._settings.resolved_db_path())
        self._engine = TranscriptionEngine(self._settings)

        self._pages: Dict[str, int] = {}
        self._scale_preset_actions: Dict[float, QAction] = {}
        self._build_menu_bar()
        self._build_ui()
        self._apply_ui_scale(self._settings.ui_scale, save=False)
        self._retranslate_menu_bar()
        self.navigate("home")

    def _build_menu_bar(self) -> None:
        menubar = self.menuBar()

        # 1. Far-left directly clickable Home button on Menu Bar
        self._act_menubar_home = QAction(make_icon("home", "#1F2937", 15), "", self)
        self._act_menubar_home.setShortcut(QKeySequence("Alt+Home"))
        self._act_menubar_home.triggered.connect(lambda: self.navigate("home"))
        menubar.addAction(self._act_menubar_home)

        # 2. File menu
        self._file_menu = menubar.addMenu("")

        self._new_menu = self._file_menu.addMenu("")

        self._act_new_live = QAction(self)
        self._act_new_live.setShortcut(QKeySequence.StandardKey.New)
        self._act_new_live.triggered.connect(lambda: self.navigate("live"))
        self._new_menu.addAction(self._act_new_live)

        self._act_new_file = QAction(self)
        self._act_new_file.setShortcut(QKeySequence.StandardKey.Open)
        self._act_new_file.triggered.connect(lambda: self.navigate("file"))
        self._new_menu.addAction(self._act_new_file)

        self._file_menu.addSeparator()

        self._act_save = QAction(self)
        self._act_save.setShortcut(QKeySequence.StandardKey.Save)
        self._act_save.triggered.connect(self._save_current)
        self._file_menu.addAction(self._act_save)

        self._act_save_as = QAction(self)
        self._act_save_as.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self._act_save_as.triggered.connect(self._save_current_as)
        self._file_menu.addAction(self._act_save_as)

        self._file_menu.addSeparator()

        self._act_refresh = QAction(self)
        self._act_refresh.setShortcut(QKeySequence.StandardKey.Refresh)
        self._act_refresh.triggered.connect(self._on_data_changed)
        self._file_menu.addAction(self._act_refresh)

        self._file_menu.addSeparator()

        self._act_exit = QAction(self)
        self._act_exit.setShortcut(QKeySequence.StandardKey.Quit)
        self._act_exit.triggered.connect(self.close)
        self._file_menu.addAction(self._act_exit)

        # 3. Settings menu (categorized)
        self._settings_menu = menubar.addMenu("")

        self._act_prefs = QAction(self)
        self._act_prefs.setShortcut(QKeySequence("Ctrl+,"))
        self._act_prefs.triggered.connect(lambda: self._open_settings_tab(SettingsView.TAB_PREFS))
        self._settings_menu.addAction(self._act_prefs)

        self._act_cat_model = QAction(self)
        self._act_cat_model.triggered.connect(lambda: self._open_settings_tab(SettingsView.TAB_MODEL))
        self._settings_menu.addAction(self._act_cat_model)

        self._act_cat_audio = QAction(self)
        self._act_cat_audio.triggered.connect(lambda: self._open_settings_tab(SettingsView.TAB_AUDIO))
        self._settings_menu.addAction(self._act_cat_audio)

        self._act_cat_storage = QAction(self)
        self._act_cat_storage.triggered.connect(lambda: self._open_settings_tab(SettingsView.TAB_STORAGE))
        self._settings_menu.addAction(self._act_cat_storage)

        self._settings_menu.addSeparator()

        self._scale_menu = self._settings_menu.addMenu("")

        self._act_zoom_in = QAction(self)
        self._act_zoom_in.setShortcuts([QKeySequence("Ctrl+="), QKeySequence("Ctrl++")])
        self._act_zoom_in.triggered.connect(self.zoom_in)
        self._scale_menu.addAction(self._act_zoom_in)

        self._act_zoom_out = QAction(self)
        self._act_zoom_out.setShortcut(QKeySequence("Ctrl+-"))
        self._act_zoom_out.triggered.connect(self.zoom_out)
        self._scale_menu.addAction(self._act_zoom_out)

        self._act_reset_scale = QAction(self)
        self._act_reset_scale.setShortcut(QKeySequence("Ctrl+0"))
        self._act_reset_scale.triggered.connect(self.reset_scale)
        self._scale_menu.addAction(self._act_reset_scale)

        self._scale_menu.addSeparator()

        scale_group = QActionGroup(self)
        scale_group.setExclusive(True)
        for preset in UI_SCALE_PRESETS:
            act = QAction(f"{int(round(preset * 100))}%", self)
            act.setCheckable(True)
            act.triggered.connect(lambda _=False, sc=preset: self.set_ui_scale(sc))
            scale_group.addAction(act)
            self._scale_menu.addAction(act)
            self._scale_preset_actions[preset] = act

        self._settings_menu.addSeparator()

        self._act_unload = QAction(self)
        self._act_unload.triggered.connect(self._unload_model)
        self._settings_menu.addAction(self._act_unload)

        self._act_clear_history = QAction(self)
        self._act_clear_history.triggered.connect(self._clear_all_history)
        self._settings_menu.addAction(self._act_clear_history)

    def _retranslate_menu_bar(self) -> None:
        lang = self._lang
        self._act_menubar_home.setText(tr("menu_home", lang))
        self._file_menu.setTitle(tr("menu_file", lang))
        self._new_menu.setTitle(tr("menu_new", lang))
        self._act_new_live.setText(tr("menu_new_live", lang))
        self._act_new_file.setText(tr("menu_new_file", lang))
        self._act_save.setText(tr("menu_save", lang))
        self._act_save_as.setText(tr("menu_save_as", lang))
        self._act_refresh.setText(tr("menu_refresh", lang))
        self._act_exit.setText(tr("menu_exit", lang))

        self._settings_menu.setTitle(tr("menu_settings", lang))
        self._act_prefs.setText(tr("menu_prefs", lang))
        self._act_cat_model.setText(tr("menu_cat_model", lang))
        self._act_cat_audio.setText(tr("menu_cat_audio", lang))
        self._act_cat_storage.setText(tr("menu_cat_storage", lang))
        self._scale_menu.setTitle(tr("menu_scale", lang))
        self._act_zoom_in.setText(tr("menu_zoom_in", lang))
        self._act_zoom_out.setText(tr("menu_zoom_out", lang))
        self._act_reset_scale.setText(tr("menu_zoom_reset", lang))
        self._act_unload.setText(tr("menu_unload_model", lang))
        self._act_clear_history.setText(tr("menu_clear_history", lang))

    def _build_ui(self) -> None:
        root_widget = QWidget()
        root_widget.setObjectName("MainContainer")
        root_layout = QVBoxLayout(root_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self._stack = QStackedWidget()

        self._home = HistoryView(
            repo=self._repo,
            lang=self._lang,
            on_open_session=self.open_session_detail,
            on_open_live=lambda: self.navigate("live"),
            on_open_file=lambda: self.navigate("file"),
            on_sessions_changed=self._on_data_changed,
        )
        self._detail = SessionDetailView(
            repo=self._repo,
            lang=self._lang,
            on_go_home=lambda: self.navigate("home"),
            on_sessions_changed=self._on_data_changed,
        )
        self._live = LiveTranscriptionView(
            engine=self._engine,
            repo=self._repo,
            settings=self._settings,
            on_session_changed=self._on_data_changed,
        )
        self._file = FileTranscriptionView(
            engine=self._engine,
            repo=self._repo,
            settings=self._settings,
            on_session_changed=self._on_data_changed,
        )
        self._settings_view = SettingsView(
            settings_mgr=self._settings_mgr,
            engine=self._engine,
            repo=self._repo,
            on_settings_saved=self._on_settings_saved,
            on_scale_changed=self.set_ui_scale,
            on_language_changed=self.set_ui_language,
        )

        for key, widget in (
            ("home", self._home),
            ("detail", self._detail),
            ("live", self._live),
            ("file", self._file),
            ("settings", self._settings_view),
        ):
            self._pages[key] = self._stack.addWidget(widget)

        root_layout.addWidget(self._stack, stretch=1)
        self.setCentralWidget(root_widget)

    def navigate(self, key: str) -> None:
        if key not in self._pages:
            return
        if key != "detail":
            self._detail.stop_media()
        self._stack.setCurrentIndex(self._pages[key])

        if key == "home":
            self._home.refresh()
        elif key == "live":
            if not self._live.is_recording:
                self._live.refresh_windows()
        elif key == "settings":
            self._settings_view.ensure_hardware_probed()
            self._settings_view.refresh_models_and_storage()

    def _open_settings_tab(self, tab_index: int) -> None:
        self.navigate("settings")
        self._settings_view.select_tab(tab_index)

    def open_session_detail(self, session_id: str) -> None:
        if self._detail.load_session(session_id):
            self._stack.setCurrentIndex(self._pages["detail"])

    def _active_viewer(self) -> Optional[TranscriptViewerWidget]:
        idx = self._stack.currentIndex()
        if idx == self._pages["detail"]:
            return self._detail.viewer
        if idx == self._pages["live"]:
            return self._live.viewer
        if idx == self._pages["file"]:
            return self._file.viewer
        return None

    def _save_current(self) -> None:
        viewer = self._active_viewer()
        if viewer is None:
            QMessageBox.information(self, tr("menu_save", self._lang), tr("dlg_no_active_save", self._lang))
            return
        viewer.save_transcript()

    def _save_current_as(self) -> None:
        viewer = self._active_viewer()
        if viewer is None:
            QMessageBox.information(self, tr("menu_save_as", self._lang), tr("dlg_no_active_save", self._lang))
            return
        viewer.save_transcript_as()

    def set_ui_language(self, lang: str) -> None:
        if lang not in ("th", "en"):
            lang = "th"
        self._lang = lang
        self._settings.ui_language = lang
        self._settings_mgr.save(self._settings)
        self._retranslate_menu_bar()
        self._home.retranslate(lang)
        self._detail.retranslate(lang)
        self._live.retranslate(lang)
        self._file.retranslate(lang)
        self._settings_view.retranslate(lang)

    def zoom_in(self) -> None:
        self.set_ui_scale(self._settings.ui_scale + UI_SCALE_STEP)

    def zoom_out(self) -> None:
        self.set_ui_scale(self._settings.ui_scale - UI_SCALE_STEP)

    def reset_scale(self) -> None:
        self.set_ui_scale(1.0)

    def set_ui_scale(self, scale: float) -> None:
        self._apply_ui_scale(scale, save=True)

    def _apply_ui_scale(self, scale: float, *, save: bool) -> None:
        clamped = round(max(UI_SCALE_MIN, min(UI_SCALE_MAX, float(scale))), 2)
        self._settings.ui_scale = clamped
        if save:
            self._settings_mgr.save(self._settings)

        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(clamped))

        for preset, act in self._scale_preset_actions.items():
            act.setChecked(abs(preset - clamped) < 0.01)

        if hasattr(self, "_settings_view"):
            self._settings_view.sync_scale_display(clamped)
        if hasattr(self, "_home"):
            self._home.refresh()

    def _unload_model(self) -> None:
        self._engine.unload()
        QMessageBox.information(self, APP_NAME, tr("dlg_unload_msg", self._lang))

    def _clear_all_history(self) -> None:
        reply = QMessageBox.question(
            self,
            tr("dlg_clear_title", self._lang),
            tr("dlg_clear_msg", self._lang),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._detail.stop_media()
            self._repo.delete_all_sessions()
            self._home.refresh()
            self._settings_view.refresh_models_and_storage()
            if self._stack.currentIndex() == self._pages["detail"]:
                self.navigate("home")

    def _on_data_changed(self) -> None:
        self._home.refresh()

    def _on_settings_saved(self, settings: AppSettings) -> None:
        self._settings = settings
        self._live.update_settings(settings)
        self._file.update_settings(settings)
        self._home.refresh()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._live.is_recording or self._file.is_processing:
            reply = QMessageBox.question(
                self,
                tr("dlg_active_title", self._lang),
                tr("dlg_active_msg", self._lang),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            if self._live.is_recording:
                self._live.stop_recording()
            if self._file.is_processing:
                self._file.cancel_processing()

        self._detail.stop_media()
        self._engine.unload()
        self._repo.close()
        event.accept()
