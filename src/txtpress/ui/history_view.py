"""Home screen (Main Menu with New Live/File cards + History list) and Session Detail view."""

from __future__ import annotations

from typing import Callable, List, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from txtpress import APP_NAME
from txtpress.models import Session
from txtpress.storage.database import TranscriptRepository
from txtpress.storage.exporter import format_local_datetime, format_timestamp_display
from txtpress.ui.i18n import tr
from txtpress.ui.icons import make_icon
from txtpress.ui.transcript_viewer import TranscriptViewerWidget


class _ActionCard(QFrame):
    """Clickable modern card with icon, title, subtitle, and chevron."""

    clicked = Signal()

    def __init__(self, icon_name: str, title: str, description: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("ActionCardFrame")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        row = QHBoxLayout(self)
        row.setContentsMargins(18, 14, 18, 14)
        row.setSpacing(14)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(make_icon(icon_name, "#1F2937", 24).pixmap(24, 24))
        icon_lbl.setStyleSheet("background: transparent;")
        icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(icon_lbl)

        text_col = QVBoxLayout()
        text_col.setSpacing(3)

        self._title_lbl = QLabel(title)
        self._title_lbl.setObjectName("CardTitle")
        self._desc_lbl = QLabel(description)
        self._desc_lbl.setObjectName("CardDesc")
        self._desc_lbl.setWordWrap(True)

        text_col.addWidget(self._title_lbl)
        text_col.addWidget(self._desc_lbl)
        row.addLayout(text_col, stretch=1)

        arrow = QLabel()
        arrow.setPixmap(make_icon("chevron_right", "#9CA3AF", 18).pixmap(18, 18))
        arrow.setStyleSheet("background: transparent;")
        arrow.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        row.addWidget(arrow)

    def set_texts(self, title: str, description: str) -> None:
        self._title_lbl.setText(title)
        self._desc_lbl.setText(description)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


def _make_session_row_widget(session: Session, lang: str) -> QWidget:
    row_widget = QWidget()
    row_widget.setStyleSheet("background: transparent;")
    layout = QHBoxLayout(row_widget)
    layout.setContentsMargins(16, 11, 16, 11)
    layout.setSpacing(12)

    # Left: title + subtitle metadata
    left = QVBoxLayout()
    left.setSpacing(3)

    title_lbl = QLabel(session.title)
    title_lbl.setObjectName("RowTitle")

    dur = format_timestamp_display(session.duration_sec)
    unit = tr("seg_unit", lang)
    meta_lbl = QLabel(f"{session.source_name}  ·  {dur}  ·  {session.segment_count} {unit}")
    meta_lbl.setObjectName("RowMeta")

    left.addWidget(title_lbl)
    left.addWidget(meta_lbl)
    layout.addLayout(left, stretch=1)

    # Right: type badge + local start time + chevron
    is_live = session.source_type == "live"
    badge = QLabel(tr("badge_live", lang) if is_live else tr("badge_file", lang))
    badge.setObjectName("BadgeLive" if is_live else "BadgeFile")
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(badge)

    date_lbl = QLabel(format_local_datetime(session.created_at))
    date_lbl.setObjectName("RowMeta")
    layout.addWidget(date_lbl)

    chevron = QLabel()
    chevron.setPixmap(make_icon("chevron_right", "#9CA3AF", 16).pixmap(16, 16))
    chevron.setStyleSheet("background: transparent;")
    layout.addWidget(chevron)

    return row_widget


class HistoryView(QWidget):
    """Main Menu / Home screen with New Live & File quick actions and summary History list."""

    def __init__(
        self,
        repo: TranscriptRepository,
        lang: str = "th",
        on_open_session: Optional[Callable[[str], None]] = None,
        on_open_live: Optional[Callable[[], None]] = None,
        on_open_file: Optional[Callable[[], None]] = None,
        on_sessions_changed: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repo = repo
        self._lang = lang
        self._on_open_session = on_open_session
        self._on_open_live = on_open_live
        self._on_open_file = on_open_file
        self._on_sessions_changed = on_sessions_changed
        self._sessions: List[Session] = []
        self._build_ui()
        self.retranslate(self._lang)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(16)

        # Header
        title = QLabel(APP_NAME)
        title.setObjectName("PageTitle")
        root.addWidget(title)

        # Quick action cards: New Live & New File
        actions_row = QHBoxLayout()
        actions_row.setSpacing(14)

        self._live_card = _ActionCard("mic", "", "")
        if self._on_open_live is not None:
            self._live_card.clicked.connect(self._on_open_live)
        actions_row.addWidget(self._live_card, stretch=1)

        self._file_card = _ActionCard("film", "", "")
        if self._on_open_file is not None:
            self._file_card.clicked.connect(self._on_open_file)
        actions_row.addWidget(self._file_card, stretch=1)

        root.addLayout(actions_row)

        # History section header + search
        hist_hdr = QHBoxLayout()
        hist_hdr.setSpacing(8)
        self._hist_title = QLabel()
        self._hist_title.setObjectName("SectionTitle")
        hist_hdr.addWidget(self._hist_title)

        self._count_label = QLabel("")
        self._count_label.setObjectName("MutedText")
        hist_hdr.addWidget(self._count_label)
        hist_hdr.addStretch()

        self._search_input = QLineEdit()
        self._search_input.setFixedWidth(280)
        self._search_input.textChanged.connect(self.refresh)
        hist_hdr.addWidget(self._search_input)
        root.addLayout(hist_hdr)

        # Summary list of all sessions (click to open detail page)
        self._session_list = QListWidget()
        self._session_list.setObjectName("SessionList")
        self._session_list.setCursor(Qt.CursorShape.PointingHandCursor)
        self._session_list.itemClicked.connect(self._on_item_clicked)
        self._session_list.itemActivated.connect(self._on_item_clicked)
        root.addWidget(self._session_list, stretch=1)

        # Empty state card
        self._empty_card = QFrame()
        self._empty_card.setObjectName("EmptyCard")
        empty_layout = QVBoxLayout(self._empty_card)
        empty_layout.setContentsMargins(24, 48, 24, 48)
        empty_layout.setSpacing(6)
        empty_layout.addStretch()

        self._empty_title = QLabel()
        self._empty_title.setObjectName("CardTitle")
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self._empty_title)

        self._empty_desc = QLabel()
        self._empty_desc.setObjectName("CardDesc")
        self._empty_desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self._empty_desc)
        empty_layout.addStretch()

        self._empty_card.setVisible(False)
        root.addWidget(self._empty_card, stretch=1)

    def retranslate(self, lang: str) -> None:
        self._lang = lang
        self._live_card.set_texts(tr("home_new_live_title", lang), tr("home_new_live_desc", lang))
        self._file_card.set_texts(tr("home_new_file_title", lang), tr("home_new_file_desc", lang))
        self._hist_title.setText(tr("home_history_title", lang))
        self._search_input.setPlaceholderText(tr("home_search_placeholder", lang))
        self.refresh()

    def refresh(self) -> None:
        query = self._search_input.text().strip()
        self._sessions = self._repo.list_sessions(query=query)

        self._session_list.blockSignals(True)
        self._session_list.clear()
        for s in self._sessions:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, s.id)
            row_widget = _make_session_row_widget(s, self._lang)
            item.setSizeHint(row_widget.sizeHint())
            self._session_list.addItem(item)
            self._session_list.setItemWidget(item, row_widget)
        self._session_list.blockSignals(False)

        total = len(self._sessions)
        self._count_label.setText(f"({total})")
        has_items = total > 0
        self._session_list.setVisible(has_items)
        self._empty_card.setVisible(not has_items)
        if not has_items:
            if query:
                self._empty_title.setText(tr("home_empty_search_title", self._lang))
                self._empty_desc.setText(tr("home_empty_search_desc", self._lang, query=query))
            else:
                self._empty_title.setText(tr("home_empty_title", self._lang))
                self._empty_desc.setText(tr("home_empty_desc", self._lang))

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        session_id = item.data(Qt.ItemDataRole.UserRole)
        if session_id and self._on_open_session is not None:
            self._on_open_session(str(session_id))


class SessionDetailView(QWidget):
    """Detailed transcript view for a single history session."""

    def __init__(
        self,
        repo: TranscriptRepository,
        lang: str = "th",
        on_go_home: Optional[Callable[[], None]] = None,
        on_sessions_changed: Optional[Callable[[], None]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repo = repo
        self._lang = lang
        self._on_go_home = on_go_home
        self._on_sessions_changed = on_sessions_changed
        self._current_session: Optional[Session] = None
        self._build_ui()
        self.retranslate(self._lang)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 16)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)

        meta_col = QVBoxLayout()
        meta_col.setSpacing(2)
        self._session_title_label = QLabel("")
        self._session_title_label.setObjectName("PageTitle")
        self._session_meta_label = QLabel("")
        self._session_meta_label.setObjectName("PageSubtitle")
        meta_col.addWidget(self._session_title_label)
        meta_col.addWidget(self._session_meta_label)
        header.addLayout(meta_col, stretch=1)

        self._rename_btn = QPushButton()
        self._rename_btn.setObjectName("IconBtn")
        self._rename_btn.setIcon(make_icon("edit", "#1F2937", 16))
        self._rename_btn.setIconSize(QSize(16, 16))
        self._rename_btn.clicked.connect(self._rename_current)
        header.addWidget(self._rename_btn)

        self._delete_btn = QPushButton()
        self._delete_btn.setObjectName("IconDangerBtn")
        self._delete_btn.setIcon(make_icon("trash", "#FFFFFF", 16))
        self._delete_btn.setIconSize(QSize(16, 16))
        self._delete_btn.clicked.connect(self._delete_current)
        header.addWidget(self._delete_btn)
        root.addLayout(header)

        self._viewer = TranscriptViewerWidget(self._repo, lang=self._lang)
        root.addWidget(self._viewer, stretch=1)

    @property
    def viewer(self) -> TranscriptViewerWidget:
        return self._viewer

    def retranslate(self, lang: str) -> None:
        self._lang = lang
        self._rename_btn.setToolTip(tr("btn_rename", lang))
        self._delete_btn.setToolTip(tr("btn_delete", lang))
        self._viewer.retranslate(lang)
        if self._current_session is not None:
            self._update_meta_label(self._current_session)

    def load_session(self, session_id: str) -> bool:
        s = self._repo.get_session(session_id)
        if not s:
            return False
        self._current_session = s
        self._session_title_label.setText(s.title)
        self._update_meta_label(s)
        self._viewer.set_session(s)
        return True

    def _update_meta_label(self, s: Session) -> None:
        started = format_local_datetime(s.created_at)
        dur = format_timestamp_display(s.duration_sec)
        self._session_meta_label.setText(
            f"{tr('detail_started', self._lang)}: {started} · "
            f"{tr('detail_source', self._lang)}: {s.source_name} · "
            f"{tr('detail_model', self._lang)}: {s.model_name} · "
            f"{tr('detail_duration', self._lang)}: {dur}"
        )

    def stop_media(self) -> None:
        self._viewer.stop_media()

    def _rename_current(self) -> None:
        if not self._current_session:
            return
        new_title, ok = QInputDialog.getText(
            self,
            tr("dlg_rename_title", self._lang),
            tr("dlg_rename_prompt", self._lang),
            text=self._current_session.title,
        )
        if ok and new_title.strip():
            self._repo.update_session(self._current_session.id, title=new_title.strip())
            self.load_session(self._current_session.id)
            if self._on_sessions_changed:
                self._on_sessions_changed()

    def _delete_current(self) -> None:
        if not self._current_session:
            return
        reply = QMessageBox.question(
            self,
            tr("dlg_delete_title", self._lang),
            tr("dlg_delete_msg", self._lang, title=self._current_session.title),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._viewer.stop_media()
            self._repo.delete_session(self._current_session.id)
            self._current_session = None
            if self._on_sessions_changed:
                self._on_sessions_changed()
            if self._on_go_home is not None:
                self._on_go_home()
