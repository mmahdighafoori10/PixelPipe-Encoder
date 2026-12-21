"""Dark Qt adapter for the PixelPipe brand kit (see DESIGN.md)."""
from types import MappingProxyType

from PySide6.QtGui import QColor, QPalette


DARK = MappingProxyType({
    "canvas": "#0A111B",
    "panel": "#131B26",
    "raised": "#212935",
    "hover": "#2E3A4B",
    "line": "#353E4A",
    "control": "#6E7886",
    "text": "#E1ECFC",
    "secondary": "#AEB8C8",
    "disabled": "#959FAE",
    "inverse": "#131B26",
    "primary": "#F2C469",
    "primary_hover": "#FFD68A",
    "primary_pressed": "#DFAD54",
    "focus": "#82E2BA",
    "selection": "#224239",
    "success": "#82E2BA",
    "success_bg": "#183831",
    "warning": "#FFD68A",
    "warning_bg": "#3A2E1C",
    "error": "#FFAB9C",
    "danger_bg": "#39272C",
    "danger_hover": "#4D3037",
    "info": "#8ACCF8",
    "progress": "#24745D",
})

SPACE = (0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44, 48, 52, 56, 60, 64)
RADIUS = MappingProxyType({"small": 4, "control": 6, "panel": 10, "hero": 12})
TYPE = MappingProxyType({"caption": 8, "body": 10, "section": 12.5, "title": 24.4})


def dark_palette(base: QPalette | None = None) -> QPalette:
    """Keep Fusion's native indicators and Qt dialogs on the same dark colors."""
    palette = QPalette(base) if base is not None else QPalette()
    roles = {
        QPalette.ColorRole.Window: "canvas",
        QPalette.ColorRole.WindowText: "text",
        QPalette.ColorRole.Base: "canvas",
        QPalette.ColorRole.AlternateBase: "panel",
        QPalette.ColorRole.Text: "text",
        QPalette.ColorRole.Button: "raised",
        QPalette.ColorRole.ButtonText: "text",
        QPalette.ColorRole.BrightText: "text",
        QPalette.ColorRole.Highlight: "selection",
        QPalette.ColorRole.HighlightedText: "text",
        QPalette.ColorRole.PlaceholderText: "secondary",
        QPalette.ColorRole.ToolTipBase: "raised",
        QPalette.ColorRole.ToolTipText: "text",
        QPalette.ColorRole.Link: "info",
        QPalette.ColorRole.Mid: "control",
        QPalette.ColorRole.Dark: "line",
        QPalette.ColorRole.Light: "secondary",
    }
    for role, token in roles.items():
        palette.setColor(role, QColor(DARK[token]))
    for role in (
        QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText,
    ):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(DARK["disabled"]))
    return palette


# Qt doesn't implement CSS custom properties. Resolve semantic roles once at import.
APP_STYLE_SHEET = """
QWidget {{
    color: {text};
    font-family: "Segoe UI Variable", "Segoe UI";
    font-size: {body}pt;
}}

QMainWindow, QDialog, QScrollArea, QWidget#settingsContent {{
    background: {canvas};
}}

QFrame#surface, QFrame#settingsRail, QFrame#runBar, QGroupBox {{
    background: {panel};
    border: 1px solid {line};
    border-radius: {panel_radius}px;
}}

QFrame#surface:focus, QFrame#runBar:focus {{
    border-color: {focus};
}}

QGroupBox {{
    margin-top: {space_3}px;
    padding: {space_4}px {space_2}px {space_2}px;
    font-size: {caption}pt;
    font-weight: 700;
    color: {secondary};
    letter-spacing: 1px;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: {space_2}px;
    padding: 0 {space_1}px;
}}

QLabel#mutedLabel, QLabel#heroSubtitle {{
    color: {secondary};
}}

QLabel#titleLabel {{
    font-size: {title}pt;
    font-weight: 700;
}}

QLabel#sectionTitle {{
    font-size: {section}pt;
    font-weight: 700;
}}

QLabel#heroBrand {{
    color: {text};
    font-weight: 700;
    font-size: {section}pt;
}}

QLabel#heroBrandDetail {{
    color: {secondary};
    font-weight: 700;
    font-size: {caption}pt;
    letter-spacing: 1px;
}}

QLabel#statusReady, QLabel#statusMissing {{
    border: 1px solid {control};
    border-radius: {control_radius}px;
    padding: {space_1}px {space_2}px;
    font-weight: 600;
}}

QLabel#statusReady {{
    background: {success_bg};
    color: {success};
}}

QLabel#statusMissing {{
    background: {warning_bg};
    color: {warning};
}}

QPushButton, QToolButton {{
    min-height: {space_8}px;
    padding: 0 {space_3}px;
    border: 1px solid {control};
    border-radius: {control_radius}px;
    background: {raised};
    color: {text};
    font-weight: 600;
}}

QPushButton:hover, QToolButton:hover {{
    background: {hover};
}}

QPushButton:pressed, QToolButton:pressed {{
    background: {panel};
}}

QPushButton:checked, QToolButton:checked {{
    background: {selection};
    color: {success};
    border-color: {focus};
}}

QToolButton#heroAction, QToolButton#mcpButton {{
    min-height: {space_7}px;
    padding: 0 {space_2}px;
}}

QPushButton#primaryButton {{
    background: {primary};
    color: {inverse};
    border-color: {primary};
    padding: 0 {space_4}px;
    font-weight: 700;
}}

QPushButton#primaryButton:hover {{
    background: {primary_hover};
}}

QPushButton#primaryButton:pressed {{
    background: {primary_pressed};
}}

QPushButton#dangerButton {{
    color: {error};
    background: {danger_bg};
}}

QPushButton#dangerButton:hover {{
    background: {danger_hover};
}}

QPushButton#dangerButton:pressed {{
    background: {danger_bg};
}}

QPushButton:focus, QToolButton:focus, QComboBox:focus, QLineEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus, QTableWidget:focus {{
    border: 2px solid {focus};
}}

QPushButton#primaryButton:focus {{
    border: 2px solid {inverse};
}}

QPushButton:disabled, QToolButton:disabled, QComboBox:disabled, QCheckBox:disabled,
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QPushButton#primaryButton:disabled, QPushButton#dangerButton:disabled {{
    color: {disabled};
    background: {panel};
    border-color: {line};
}}

QPlainTextEdit {{
    padding: {space_2}px;
}}

QPlainTextEdit, QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
    background: {canvas};
    border: 1px solid {control};
    border-radius: {control_radius}px;
    selection-background-color: {selection};
    selection-color: {text};
}}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{
    min-height: {space_8}px;
    padding: 0 {space_2}px;
}}

QComboBox {{
    combobox-popup: 0;
}}

QComboBox QLineEdit {{
    border: none;
    background: transparent;
    padding: 0;
}}

QComboBox QAbstractItemView, QMenu {{
    color: {text};
    background: {raised};
    border: 1px solid {control};
    selection-background-color: {selection};
    selection-color: {text};
    padding: {space_1}px;
    outline: none;
}}

QComboBox QAbstractItemView::item, QMenu::item {{
    min-height: {space_7}px;
    padding: {space_1}px {space_2}px;
}}

QMenu::item:selected {{
    background: {selection};
    color: {text};
}}

QCheckBox {{
    min-height: {space_6}px;
    spacing: {space_2}px;
    color: {secondary};
}}

QCheckBox:hover, QCheckBox:checked {{
    color: {text};
}}

QCheckBox::indicator:unchecked {{
    width: {space_3}px;
    height: {space_3}px;
    border: 1px solid {control};
    border-radius: {small_radius}px;
    background: {canvas};
}}

QCheckBox:focus {{
    color: {focus};
    border: 1px solid {focus};
    border-radius: {small_radius}px;
}}

QTableWidget {{
    background: {canvas};
    alternate-background-color: {panel};
    border: 1px solid {line};
    border-radius: {control_radius}px;
    gridline-color: transparent;
    selection-background-color: {selection};
    selection-color: {text};
}}

QHeaderView {{
    background: {canvas};
}}

QHeaderView::section, QTableCornerButton::section {{
    background: {raised};
    color: {secondary};
    border: none;
    border-bottom: 1px solid {control};
    padding: {space_2}px;
    font-weight: 600;
}}

QTableWidget::item {{
    padding: {space_1}px {space_2}px;
    border-bottom: 1px solid {line};
}}

QProgressBar {{
    min-height: {space_3}px;
    background: {canvas};
    border: 1px solid {control};
    border-radius: {control_radius}px;
    text-align: center;
    color: transparent;
}}

QProgressBar::chunk {{
    border-radius: {small_radius}px;
    background: {progress};
}}

QProgressBar#pipeFlow {{
    min-height: {space_4}px;
    color: {text};
    font-size: {caption}pt;
    font-weight: 700;
}}

QScrollArea {{
    border: none;
}}

QScrollBar:vertical {{
    background: {canvas};
    width: {space_3}px;
    margin: {space_1}px 0;
}}

QScrollBar::handle:vertical {{
    background: {control};
    min-height: {space_8}px;
    border-radius: {control_radius}px;
}}

QScrollBar::handle:vertical:hover {{
    background: {secondary};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}

QFrame#dropArea {{
    background: {canvas};
    border: 1px dashed {control};
    border-radius: {panel_radius}px;
}}

QFrame#dropArea:hover, QFrame#dropArea[dropActive="true"] {{
    border-color: {focus};
    background: {selection};
}}

QFrame#dropArea:focus {{
    border: 2px solid {focus};
}}

QStatusBar {{
    background: {panel};
    color: {secondary};
    border-top: 1px solid {line};
}}

QStatusBar::item {{
    border: none;
}}

QToolTip {{
    background: {raised};
    color: {text};
    border: 1px solid {control};
    padding: {space_1}px;
}}
""".format(
    **DARK, **TYPE,
    **{f"space_{index}": value for index, value in enumerate(SPACE)},
    **{f"{name}_radius": value for name, value in RADIUS.items()},
)
