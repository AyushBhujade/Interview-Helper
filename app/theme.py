"""Application theme."""

from pathlib import Path

from PySide6.QtGui import QColor, QPalette

CHECKMARK_URL = Path(__file__).with_name("checkmark.svg").resolve().as_posix()


def light_palette() -> QPalette:
    """A fixed light palette, so Windows dark mode does not leak into the widgets."""
    palette = QPalette()
    for role, color in (
        (QPalette.Window, "#f4f6fa"),
        (QPalette.WindowText, "#1f2933"),
        (QPalette.Base, "#ffffff"),
        (QPalette.AlternateBase, "#f7f8fb"),
        (QPalette.Text, "#1f2933"),
        (QPalette.Button, "#ffffff"),
        (QPalette.ButtonText, "#1f2933"),
        (QPalette.ToolTipBase, "#ffffff"),
        (QPalette.ToolTipText, "#1f2933"),
        (QPalette.PlaceholderText, "#9aa2b1"),
        (QPalette.Highlight, "#4f46e5"),
        (QPalette.HighlightedText, "#ffffff"),
    ):
        palette.setColor(role, QColor(color))
    return palette


STYLESHEET = """
* { font-family: "Segoe UI"; font-size: 10pt; color: #1f2933; }
QMainWindow, QWidget#root { background: #f4f6fa; }

QFrame#sidebar, QFrame#card {
    background: #ffffff; border: 1px solid #e3e7ef; border-radius: 12px;
}
QLabel#title { font-size: 17pt; font-weight: 600; }
QLabel#subtitle, QLabel#hint { color: #6b7280; }
QLabel#section { font-size: 9pt; font-weight: 600; color: #6b7280; }
QLabel#cardTitle { font-size: 11pt; font-weight: 600; }

QLabel#pill {
    background: #e8ebf2; color: #4b5563; border-radius: 13px;
    padding: 4px 14px; font-weight: 600;
}
QLabel#pill[listening="true"] { background: #fdecec; color: #c62828; }

QPushButton {
    background: #ffffff; border: 1px solid #d5dae5; border-radius: 8px; padding: 7px 14px;
}
QPushButton:hover { background: #f0f2f8; }
QPushButton:disabled { color: #a0a7b4; background: #f7f8fb; }
QPushButton#primary {
    background: #4f46e5; border-color: #4f46e5; color: #ffffff;
    font-weight: 600; padding: 10px 14px;
}
QPushButton#primary:hover { background: #4338ca; }
QPushButton#primary[listening="true"] { background: #dc2626; border-color: #dc2626; }
QPushButton#primary[listening="true"]:hover { background: #b91c1c; }

QComboBox, QDoubleSpinBox { padding: 5px 8px; min-height: 22px; }

QCheckBox {
    spacing: 10px; padding: 8px 0; color: #1f2933;
}
QCheckBox::indicator {
    width: 18px; height: 18px; border: 2px solid #6b7280;
    border-radius: 4px; background: #ffffff;
}
QCheckBox::indicator:hover { border-color: #4f46e5; }
QCheckBox::indicator:checked {
    background: #4f46e5; border-color: #4f46e5;
    image: url("CHECKMARK_URL");
}
QCheckBox:disabled { color: #9aa2b1; }
QCheckBox::indicator:disabled { background: #f0f2f8; border-color: #cbd2df; }

QPlainTextEdit, QTextBrowser {
    background: #ffffff; border: none;
    selection-background-color: #c7d2fe; selection-color: #1f2933;
}

QTabWidget::pane { border: none; }
QTabBar::tab {
    background: transparent; border: none; border-bottom: 2px solid transparent;
    padding: 8px 16px; color: #6b7280; font-weight: 600;
}
QTabBar::tab:selected { color: #4f46e5; border-bottom-color: #4f46e5; }

QSplitter::handle { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #cbd2df; border-radius: 5px; min-height: 30px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
""".replace("CHECKMARK_URL", CHECKMARK_URL)
