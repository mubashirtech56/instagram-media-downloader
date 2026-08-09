"""Dark and light application themes (QSS + palette)."""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette

DARK = {
    "window": "#1e1f29",
    "window_alt": "#242531",
    "base": "#17181f",
    "alt_base": "#20212b",
    "text": "#e6e6ee",
    "text_disabled": "#6f7180",
    "muted": "#9aa0b4",
    "accent": "#5b8cff",
    "accent_hover": "#6f9bff",
    "accent_press": "#4a78e8",
    "border": "#343650",
    "success": "#4cbf6a",
    "warning": "#e2b93c",
    "danger": "#e05252",
    "selection": "#3b4f8f",
    "tooltip": "#2a2b38",
}

LIGHT = {
    "window": "#f2f3f7",
    "window_alt": "#e7e9f0",
    "base": "#ffffff",
    "alt_base": "#eceef4",
    "text": "#1c1e26",
    "text_disabled": "#8b8fa0",
    "muted": "#565b6e",
    "accent": "#2f6bed",
    "accent_hover": "#4780f7",
    "accent_press": "#265bc9",
    "border": "#c9cdd8",
    "success": "#2e9e54",
    "warning": "#b8860b",
    "danger": "#c73a3a",
    "selection": "#c8d6f5",
    "tooltip": "#ffffff",
}


def _qss(c) -> str:
    return f"""
QWidget {{ background-color: {c['window']}; color: {c['text']}; font-size: 13px; }}
QWidget#contentArea {{ background-color: {c['window']}; }}
QMainWindow {{ background-color: {c['window']}; }}
QTabWidget::pane {{ border: 1px solid {c['border']}; background: {c['window']}; }}
QTabBar::tab {{
  background: {c['window_alt']}; color: {c['muted']};
  padding: 8px 18px; border: 1px solid {c['border']};
  border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px;
  margin-right: 2px;
}}
QTabBar::tab:selected {{ background: {c['accent']}; color: #ffffff; font-weight: 600; }}
QTabBar::tab:hover:!selected {{ background: {c['alt_base']}; color: {c['text']}; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {{
  background: {c['base']}; color: {c['text']};
  border: 1px solid {c['border']}; border-radius: 6px; padding: 5px 8px;
  selection-background-color: {c['selection']};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {c['accent']}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: none; border-left: 4px solid transparent; border-right: 4px solid transparent; border-top: 5px solid {c['muted']}; margin-right: 6px; }}
QComboBox QAbstractItemView {{ background: {c['base']}; border: 1px solid {c['border']}; selection-background-color: {c['selection']}; }}
QPushButton {{
  background: {c['accent']}; color: #ffffff; border: none;
  border-radius: 6px; padding: 6px 14px; font-weight: 600;
}}
QPushButton:hover {{ background: {c['accent_hover']}; }}
QPushButton:pressed {{ background: {c['accent_press']}; }}
QPushButton:disabled {{ background: {c['window_alt']}; color: {c['text_disabled']}; }}
QPushButton#secondary {{
  background: {c['window_alt']}; color: {c['text']};
  border: 1px solid {c['border']};
}}
QPushButton#secondary:hover {{ background: {c['alt_base']}; }}
QPushButton#danger {{
  background: {c['danger']}; color: #ffffff;
}}
QPushButton#warning {{
  background: {c['warning']}; color: #1c1e26;
}}
QProgressBar {{
  background: {c['alt_base']}; border: 1px solid {c['border']};
  border-radius: 6px; text-align: center; color: {c['muted']};
}}
QProgressBar::chunk {{ background: {c['accent']}; border-radius: 5px; }}
QTableView, QListView {{ background: {c['base']}; alternate-background-color: {c['alt_base']};
  border: 1px solid {c['border']}; border-radius: 6px; }}
QTableView::item:hover, QListView::item:hover {{ background: {c['alt_base']}; }}
QTableView::item:selected, QListView::item:selected {{ background: {c['selection']}; color: {c['text']}; }}
QHeaderView::section {{ background: {c['window_alt']}; color: {c['muted']};
  border: none; border-bottom: 1px solid {c['border']}; padding: 6px; font-weight: 600; }}
QScrollBar:vertical {{ background: {c['window']}; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 6px; min-height: 24px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: {c['window']}; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {c['border']}; border-radius: 6px; min-width: 24px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {c['border']}; border-radius: 4px; background: {c['base']}; }}
QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; }}
QGroupBox {{ border: 1px solid {c['border']}; border-radius: 8px; margin-top: 12px; padding-top: 4px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {c['muted']}; }}
QLabel#muted {{ color: {c['muted']}; }}
QLabel#badgePublic {{ color: {c['success']}; font-weight: 600; }}
QLabel#badgePrivate {{ color: {c['warning']}; font-weight: 600; }}
QLabel#title {{ font-size: 20px; font-weight: 800; }}
QLabel#section {{ font-size: 15px; font-weight: 700; color: {c['accent']}; }}
QToolTip {{ background: {c['tooltip']}; color: {c['text']}; border: 1px solid {c['border']}; }}
QMenu {{ background: {c['window_alt']}; border: 1px solid {c['border']}; }}
QMenu::item:selected {{ background: {c['selection']}; }}
QStatusBar {{ background: {c['window_alt']}; color: {c['muted']}; }}
QMessageBox {{ background: {c['window']}; }}
"""


def apply_theme(app, name: str) -> None:
    colors = DARK if name == "dark" else LIGHT
    app.setStyleSheet(_qss(colors))
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(colors["window"]))
    palette.setColor(QPalette.WindowText, QColor(colors["text"]))
    palette.setColor(QPalette.Base, QColor(colors["base"]))
    palette.setColor(QPalette.AlternateBase, QColor(colors["alt_base"]))
    palette.setColor(QPalette.Text, QColor(colors["text"]))
    palette.setColor(QPalette.Button, QColor(colors["window_alt"]))
    palette.setColor(QPalette.ButtonText, QColor(colors["text"]))
    palette.setColor(QPalette.Highlight, QColor(colors["accent"]))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ToolTipBase, QColor(colors["tooltip"]))
    palette.setColor(QPalette.ToolTipText, QColor(colors["text"]))
    app.setPalette(palette)
    default = app.font()
    default.setPointSize(10)
    app.setFont(default)