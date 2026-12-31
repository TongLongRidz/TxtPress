"""Restrained, minimal, high-contrast desktop stylesheet for PySide6 with live UI scaling."""

from __future__ import annotations

from txtpress.config import UI_SCALE_MAX, UI_SCALE_MIN


def _px(base: float, scale: float, minimum: int = 1) -> int:
    return max(minimum, int(round(base * scale)))


def build_stylesheet(scale: float = 1.0) -> str:
    s = max(UI_SCALE_MIN, min(UI_SCALE_MAX, float(scale)))

    font_base = _px(13, s, 9)
    font_sm = _px(12, s, 8)
    font_title = _px(18, s, 12)
    font_card = _px(14, s, 10)
    pad_v = _px(6, s, 3)
    pad_h = _px(14, s, 7)
    menu_pad_v = _px(5, s, 2)
    menu_pad_h = _px(10, s, 5)
    card_pad_v = _px(14, s, 8)
    card_pad_h = _px(18, s, 10)
    list_pad_v = _px(12, s, 6)
    list_pad_h = _px(16, s, 8)
    input_pad_v = _px(5, s, 2)
    input_pad_h = _px(8, s, 4)

    return f"""
* {{
    font-family: "Segoe UI", "Leelawadee UI", "Tahoma", sans-serif;
    font-size: {font_base}px;
    color: #111827;
}}

QMainWindow, QWidget#MainContainer {{
    background-color: #F8F9FA;
}}

/* Top Menu Bar (Photoshop-style) */
QMenuBar {{
    background-color: #FFFFFF;
    border-bottom: 1px solid #E2E6EA;
    padding: 3px 6px;
    spacing: 2px;
}}

QMenuBar::item {{
    background: transparent;
    padding: {menu_pad_v}px {menu_pad_h}px;
    border-radius: 4px;
    color: #1F2937;
}}

QMenuBar::item:selected {{
    background-color: #E5E7EB;
    color: #111827;
}}

QMenuBar::item:pressed {{
    background-color: #D1D5DB;
}}

QMenu {{
    background-color: #FFFFFF;
    border: 1px solid #D1D5DB;
    border-radius: 6px;
    padding: 4px 0px;
}}

QMenu::item {{
    padding: {pad_v}px {_px(28, s, 14)}px {pad_v}px {_px(16, s, 8)}px;
    color: #111827;
}}

QMenu::item:selected {{
    background-color: #EFF6FF;
    color: #111827;
}}

QMenu::item:disabled {{
    color: #9CA3AF;
}}

QMenu::separator {{
    height: 1px;
    background: #E5E7EB;
    margin: 4px 8px;
}}

/* Home action cards & Home button */
QFrame#ActionCardFrame {{
    background-color: #FFFFFF;
    border: 1px solid #D1D5DB;
    border-radius: 8px;
}}

QFrame#ActionCardFrame:hover {{
    background-color: #F8FAFC;
    border-color: #2563EB;
}}

QLabel#CardTitle {{
    font-size: {font_card}px;
    font-weight: 600;
    color: #111827;
    background: transparent;
}}

QLabel#CardDesc {{
    font-size: {font_sm}px;
    color: #6B7280;
    background: transparent;
}}

QLabel#CardArrow {{
    font-size: {font_title}px;
    color: #9CA3AF;
    background: transparent;
}}

QFrame#EmptyCard {{
    background-color: #FFFFFF;
    border: 1px dashed #D1D5DB;
    border-radius: 8px;
}}

QLabel#RowTitle {{
    font-size: {font_base}px;
    font-weight: 600;
    color: #111827;
    background: transparent;
}}

QLabel#RowMeta {{
    font-size: {font_sm}px;
    color: #6B7280;
    background: transparent;
}}

QLabel#BadgeLive {{
    font-size: {_px(11, s, 8)}px;
    font-weight: 600;
    color: #065F46;
    background-color: #D1FAE5;
    border-radius: 4px;
    padding: 2px 8px;
}}

QLabel#BadgeFile {{
    font-size: {_px(11, s, 8)}px;
    font-weight: 600;
    color: #1E40AF;
    background-color: #DBEAFE;
    border-radius: 4px;
    padding: 2px 8px;
}}

QPushButton#HomeButton {{
    background-color: #FFFFFF;
    border: 1px solid #D1D5DB;
    border-radius: 5px;
    padding: {menu_pad_v}px {_px(12, s, 6)}px;
    color: #1F2937;
    font-weight: 600;
}}

QPushButton#HomeButton:hover {{
    background-color: #F3F4F6;
    border-color: #9CA3AF;
}}

/* History session list */
QListWidget#SessionList {{
    background: #FFFFFF;
    border: 1px solid #E2E6EA;
    border-radius: 8px;
    outline: none;
}}

QListWidget#SessionList::item {{
    padding: 0px;
    border-bottom: 1px solid #F3F4F6;
}}

QListWidget#SessionList::item:hover {{
    background: #F9FAFB;
}}

QListWidget#SessionList::item:selected {{
    background: #EFF6FF;
    color: #111827;
}}

/* Page headers */
QLabel#PageTitle {{
    font-size: {font_title}px;
    font-weight: 600;
    color: #111827;
}}

QLabel#PageSubtitle {{
    font-size: {font_sm}px;
    color: #6B7280;
}}

QLabel#SectionTitle {{
    font-size: {font_base}px;
    font-weight: 600;
    color: #1F2937;
}}

QLabel#MutedText {{
    font-size: {font_sm}px;
    color: #6B7280;
}}

QLabel#ErrorBanner {{
    background-color: #FEF2F2;
    color: #991B1B;
    border: 1px solid #FECACA;
    border-radius: 4px;
    padding: 8px 12px;
}}

QLabel#InfoBanner {{
    background-color: #EFF6FF;
    color: #1E40AF;
    border: 1px solid #BFDBFE;
    border-radius: 4px;
    padding: 8px 12px;
}}

/* Panels */
QFrame#Panel {{
    background-color: #FFFFFF;
    border: 1px solid #E2E6EA;
    border-radius: 6px;
}}

QFrame#DropZone {{
    background-color: #FFFFFF;
    border: 1px dashed #9CA3AF;
    border-radius: 6px;
}}

QFrame#DropZone[dragOver="true"] {{
    background-color: #EFF6FF;
    border: 1px dashed #2563EB;
}}

/* Buttons */
QPushButton {{
    background-color: #FFFFFF;
    border: 1px solid #D1D5DB;
    border-radius: 5px;
    padding: {pad_v}px {pad_h}px;
    color: #111827;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: #F3F4F6;
    border-color: #9CA3AF;
}}

QPushButton:pressed {{
    background-color: #E5E7EB;
}}

QPushButton:disabled {{
    background-color: #F3F4F6;
    color: #9CA3AF;
    border-color: #E5E7EB;
}}

QPushButton#PrimaryButton {{
    background-color: #1F2937;
    color: #FFFFFF;
    border: 1px solid #1F2937;
}}

QPushButton#PrimaryButton:hover {{
    background-color: #111827;
}}

QPushButton#PrimaryButton:disabled {{
    background-color: #9CA3AF;
    border-color: #9CA3AF;
    color: #F9FAFB;
}}

QPushButton#DangerButton {{
    background-color: #DC2626;
    color: #FFFFFF;
    border: 1px solid #DC2626;
}}

QPushButton#DangerButton:hover {{
    background-color: #B91C1C;
}}

/* Compact Icon Buttons */
QPushButton#IconBtn {{
    background-color: #FFFFFF;
    border: 1px solid #D1D5DB;
    border-radius: 6px;
    padding: {pad_v}px {_px(10, s, 6)}px;
    min-width: {_px(34, s, 26)}px;
    font-size: {_px(15, s, 11)}px;
    color: #1F2937;
}}

QPushButton#IconBtn:hover {{
    background-color: #F3F4F6;
    border-color: #9CA3AF;
}}

QPushButton#IconBtn:disabled {{
    background-color: #F3F4F6;
    color: #9CA3AF;
    border-color: #E5E7EB;
}}

QPushButton#IconPrimaryBtn {{
    background-color: #1F2937;
    border: 1px solid #1F2937;
    border-radius: 6px;
    padding: {pad_v}px {_px(12, s, 7)}px;
    min-width: {_px(38, s, 28)}px;
    font-size: {_px(15, s, 11)}px;
    color: #FFFFFF;
}}

QPushButton#IconPrimaryBtn:hover {{
    background-color: #111827;
}}

QPushButton#IconPrimaryBtn:disabled {{
    background-color: #9CA3AF;
    border-color: #9CA3AF;
    color: #F9FAFB;
}}

QPushButton#IconDangerBtn {{
    background-color: #DC2626;
    border: 1px solid #DC2626;
    border-radius: 6px;
    padding: {pad_v}px {_px(10, s, 6)}px;
    min-width: {_px(34, s, 26)}px;
    font-size: {_px(15, s, 11)}px;
    color: #FFFFFF;
}}

QPushButton#IconDangerBtn:hover {{
    background-color: #B91C1C;
}}

QPushButton#IconDangerBtn:disabled {{
    background-color: #F3F4F6;
    color: #9CA3AF;
    border-color: #E5E7EB;
}}

QPushButton#IconToggleBtn {{
    background-color: #FFFFFF;
    border: 1px solid #D1D5DB;
    border-radius: 6px;
    padding: {pad_v}px {_px(10, s, 6)}px;
    min-width: {_px(34, s, 26)}px;
    font-size: {_px(15, s, 11)}px;
    color: #4B5563;
}}

QPushButton#IconToggleBtn:hover {{
    background-color: #F3F4F6;
}}

QPushButton#IconToggleBtn:checked {{
    background-color: #EFF6FF;
    border-color: #2563EB;
    color: #1D4ED8;
}}

/* Tabs for categorized Settings */
QTabWidget::pane {{
    border: 1px solid #E2E6EA;
    border-radius: 6px;
    background: #F8F9FA;
    top: -1px;
}}

QTabBar::tab {{
    background: #F1F3F5;
    border: 1px solid #E2E6EA;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: {_px(8, s, 4)}px {_px(16, s, 8)}px;
    margin-right: 4px;
    color: #4B5563;
    font-weight: 500;
}}

QTabBar::tab:selected {{
    background: #FFFFFF;
    color: #111827;
    font-weight: 600;
    border-bottom: 1px solid #FFFFFF;
}}

QTabBar::tab:hover:!selected {{
    background: #E5E7EB;
}}

/* Inputs */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
    background-color: #FFFFFF;
    border: 1px solid #D1D5DB;
    border-radius: 4px;
    padding: {input_pad_v}px {input_pad_h}px;
    color: #111827;
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
    border-color: #2563EB;
}}

QComboBox::drop-down {{
    border: none;
    width: {_px(24, s, 16)}px;
}}

/* Tables */
QTableWidget {{
    background-color: #FFFFFF;
    border: 1px solid #E2E6EA;
    border-radius: 6px;
    gridline-color: #F3F4F6;
    selection-background-color: #EFF6FF;
    selection-color: #111827;
    outline: none;
}}

QTableWidget::item {{
    padding: {pad_v}px {input_pad_h}px;
}}

QHeaderView::section {{
    background-color: #F9FAFB;
    color: #4B5563;
    font-weight: 600;
    font-size: {font_sm}px;
    padding: {_px(7, s, 4)}px {input_pad_h}px;
    border: none;
    border-bottom: 1px solid #E2E6EA;
    border-right: 1px solid #F3F4F6;
}}

/* Progress bar */
QProgressBar {{
    background-color: #E5E7EB;
    border: none;
    border-radius: 3px;
    height: 6px;
    text-align: center;
}}

QProgressBar::chunk {{
    background-color: #1F2937;
    border-radius: 3px;
}}

QProgressBar#AudioMeter {{
    height: 6px;
    border-radius: 3px;
    background-color: #E5E7EB;
}}

QProgressBar#AudioMeter::chunk {{
    background-color: #059669;
    border-radius: 3px;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background: #D1D5DB;
    border-radius: 4px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: #9CA3AF;
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
"""


APP_STYLESHEET = build_stylesheet(1.0)
