"""Dark (ham-shack slate/amber/cyan) and Light (daylight high-contrast) themes."""
from __future__ import annotations

PALETTES = {
    "Dark": {
        "bg": "#12171d", "panel": "#1b222b", "panel2": "#232c37", "border": "#33404e",
        "text": "#e6edf3", "muted": "#8b98a6", "accent": "#ffb347", "accent2": "#4dd0e1",
        "danger": "#ff5c5c", "ok": "#5fd38d", "input": "#0e1318", "select": "#2f4a5c",
    },
    "Light": {
        "bg": "#f4f6f8", "panel": "#ffffff", "panel2": "#e9edf1", "border": "#b9c3cd",
        "text": "#0d1720", "muted": "#4d5b69", "accent": "#b35900", "accent2": "#00708a",
        "danger": "#c62828", "ok": "#1b7f3b", "input": "#ffffff", "select": "#cfe6f2",
    },
}


def palette(theme: str) -> dict[str, str]:
    return PALETTES.get(theme, PALETTES["Dark"])


def stylesheet(theme: str) -> str:
    p = palette(theme)
    return f"""
    QWidget {{ background: {p['bg']}; color: {p['text']}; font-family: 'Segoe UI', 'Noto Sans', sans-serif; font-size: 10pt; }}
    QMainWindow, QDialog {{ background: {p['bg']}; }}
    QFrame#Header, QFrame#RigStrip, QFrame#Panel {{ background: {p['panel']}; border: 1px solid {p['border']}; border-radius: 8px; }}
    QFrame#Header QLabel, QFrame#RigStrip QLabel, QFrame#Panel QLabel {{ background: transparent; }}
    QLabel#Title {{ font-size: 16pt; font-weight: 700; color: {p['accent']}; }}
    QLabel#Subtle {{ color: {p['muted']}; }}
    QLabel#Freq {{ font-family: 'Consolas', 'DejaVu Sans Mono', monospace; font-size: 20pt; font-weight: 700;
                  color: {p['accent2']}; background: {p['input']}; border: 1px solid {p['border']};
                  border-radius: 6px; padding: 2px 10px; }}
    QLabel#Badge {{ border-radius: 9px; padding: 2px 10px; font-weight: 600; }}
    QLabel#Banner {{ background: {p['panel2']}; color: {p['accent']}; border: 1px solid {p['accent']};
                    border-radius: 6px; padding: 4px 8px; }}
    QPushButton {{ background: {p['panel2']}; color: {p['text']}; border: 1px solid {p['border']};
                  border-radius: 6px; padding: 5px 10px; }}
    QPushButton:hover {{ border-color: {p['accent2']}; }}
    QPushButton:pressed {{ background: {p['select']}; }}
    QPushButton:checked {{ background: {p['select']}; border-color: {p['accent2']}; }}
    QPushButton:disabled {{ color: {p['muted']}; }}
    QPushButton#Primary {{ background: {p['accent']}; color: #111; font-weight: 700; border: none; }}
    QPushButton#Danger {{ background: {p['danger']}; color: #fff; font-weight: 700; border: none; }}
    QPushButton#Macro {{ font-family: 'Consolas', monospace; padding: 4px 6px; }}
    QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget, QTableWidget {{
        background: {p['input']}; color: {p['text']}; border: 1px solid {p['border']}; border-radius: 5px;
        selection-background-color: {p['select']}; selection-color: {p['text']}; padding: 3px; }}
    QComboBox QAbstractItemView {{ background: {p['panel']}; color: {p['text']}; selection-background-color: {p['select']}; }}
    QTabWidget::pane {{ border: 1px solid {p['border']}; border-radius: 6px; top: -1px; }}
    QTabBar::tab {{ background: {p['panel2']}; color: {p['muted']}; padding: 6px 12px; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
    QTabBar::tab:selected {{ background: {p['panel']}; color: {p['accent']}; }}
    QStatusBar {{ background: {p['panel']}; color: {p['muted']}; border-top: 1px solid {p['border']}; }}
    QStatusBar QLabel {{ background: transparent; padding: 0 6px; }}
    QLabel#Footer {{ color: {p['accent']}; font-weight: 600; }}
    QSlider::groove:horizontal {{ height: 6px; background: {p['panel2']}; border-radius: 3px; }}
    QSlider::handle:horizontal {{ background: {p['accent']}; width: 14px; margin: -5px 0; border-radius: 7px; }}
    QCheckBox, QRadioButton, QGroupBox {{ background: transparent; }}
    QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {p['muted']}; border-radius: 4px;
                           background: {p['input']}; }}
    QCheckBox::indicator:checked {{ background: {p['accent2']}; border-color: {p['accent2']};
                                   image: none; }}
    QProgressBar {{ background: {p['input']}; border: 1px solid {p['border']}; border-radius: 4px; height: 12px; }}
    QProgressBar::chunk {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {p['ok']}, stop:0.75 {p['accent']},
                          stop:1 {p['danger']}); border-radius: 3px; }}
    QGroupBox {{ border: 1px solid {p['border']}; border-radius: 6px; margin-top: 10px; padding-top: 6px; }}
    QGroupBox::title {{ subcontrol-origin: margin; left: 8px; color: {p['accent2']}; }}
    QScrollBar:vertical {{ background: {p['panel']}; width: 10px; }}
    QScrollBar::handle:vertical {{ background: {p['border']}; border-radius: 5px; min-height: 24px; }}
    QHeaderView::section {{ background: {p['panel2']}; color: {p['text']}; border: none; padding: 4px; }}
    QToolTip {{ background: {p['panel']}; color: {p['text']}; border: 1px solid {p['border']}; }}
    """
