"""Qt 原生界面主题：Eagle 式深色、克制、简洁商务风。"""
from __future__ import annotations

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import QApplication

# 设计令牌（所有自绘控件/代理使用这里的颜色，保证一致）
C = {
    "bg": "#141518",
    "bg_soft": "#181a1e",
    "rail": "#17191d",
    "surface": "#1d1f24",
    "surface2": "#23262c",
    "card": "#202329",
    "card_hover": "#272b32",
    "card_active": "#2c323b",
    "border": "#2b2f37",
    "border_soft": "#23262c",
    "text": "#eceef2",
    "text2": "#c7cbd3",
    "muted": "#8b929f",
    "dim": "#646b78",
    "accent": "#5b9cff",
    "accent_hover": "#74aaff",
    "accent_press": "#4b88e8",
    "accent_soft": "#21344f",
    "accent_line": "#35557f",
    "gold": "#e8b455",
    "gold_soft": "#3a2f1c",
    "green": "#42c08a",
    "green_soft": "#1d332b",
    "red": "#ef6363",
    "red_soft": "#3a2225",
    "orange": "#f0a04b",
    "cover": "#191b1f",
    "shadow": "#0e0f11",
}


def qc(name: str, alpha: int | None = None) -> QColor:
    c = QColor(C[name])
    if alpha is not None:
        c.setAlpha(alpha)
    return c


def app_font(size: float = 10.0, weight: int = QFont.Normal) -> QFont:
    f = QFont("Microsoft YaHei UI", -1)
    # 优先使用中文观感好的系统字体，缺失时 Qt 会自动回退
    families = ["Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI", "Arial"]
    for fam in families:
        f.setFamily(fam)
        if f.exactMatch():
            break
    f.setPointSizeF(size)
    f.setWeight(weight)
    return f


def qss() -> str:
    """全局样式表；各页面使用 role 属性/objectName 复用。"""
    c = C
    return f"""
    * {{ outline: none; }}
    QMainWindow, QDialog {{ background: {c['bg']}; color: {c['text']}; }}
    QWidget {{ color: {c['text']}; font-size: 13px; }}
    QWidget#contentRoot {{ background: {c['bg']}; }}
    QLabel {{ background: transparent; }}
    QLabel[role="title"] {{ font-size: 26px; font-weight: 700; color: {c['text']}; }}
    QLabel[role="h2"] {{ font-size: 18px; font-weight: 700; color: {c['text']}; }}
    QLabel[role="h3"] {{ font-size: 14px; font-weight: 600; color: {c['text']}; }}
    QLabel[role="muted"] {{ color: {c['muted']}; font-size: 12px; }}
    QLabel[role="dim"] {{ color: {c['dim']}; font-size: 12px; }}
    QLabel[role="error"] {{ color: {c['red']}; }}
    QLabel[role="link"] {{ color: {c['accent']}; }}
    QLabel#brandTitle {{ font-size: 16px; font-weight: 700; letter-spacing: 1px; }}
    QLabel#brandMark {{
        background: {c['accent']}; color: #08182e; border-radius: 9px;
        font-size: 15px; font-weight: 800;
    }}
    QFrame#topBar {{ background: {c['bg_soft']}; border-bottom: 1px solid {c['border_soft']}; }}
    QFrame[role="card"] {{ background: {c['card']}; border: 1px solid {c['border_soft']}; border-radius: 12px; }}
    QFrame[role="rail"] {{ background: {c['rail']}; border: 1px solid {c['border_soft']}; border-radius: 12px; }}
    QFrame[role="panel"] {{ background: {c['surface']}; border: 1px solid {c['border_soft']}; border-radius: 12px; }}
    QFrame[role="sep"] {{ background: {c['border']}; max-height: 1px; min-height: 1px; border: none; }}

    /* 顶部导航按钮 */
    QPushButton#navBtn {{
        background: transparent; border: none; color: #aeb6c4;
        padding: 7px 13px; border-radius: 8px; font-size: 13px; font-weight: 500;
        text-align: center;
    }}
    QPushButton#navBtn:hover {{ color: {c['text']}; background: {c['surface2']}; }}
    QPushButton#navBtn[active="true"] {{ color: {c['text']}; background: {c['card_hover']}; font-weight: 600; }}
    QPushButton#navBtn[active="true"]:hover {{ background: {c['card_hover']}; }}
    QPushButton#navBtn[badge="true"] {{ color: {c['text']}; }}

    /* 通用按钮：通过 role 属性区分 */
    QPushButton {{
        background: {c['surface2']}; color: {c['text2']}; border: 1px solid {c['border']};
        border-radius: 8px; padding: 7px 13px; font-size: 13px; font-weight: 500;
    }}
    QPushButton:hover {{ background: {c['card_hover']}; color: {c['text']}; border-color: #39404a; }}
    QPushButton:pressed {{ background: {c['card']}; }}
    QPushButton:disabled {{ color: {c['dim']}; background: {c['surface']}; border-color: {c['border_soft']}; }}
    QPushButton[role="primary"] {{ background: {c['accent']}; color: #061529; border: 1px solid {c['accent']}; font-weight: 700; }}
    QPushButton[role="primary"]:hover {{ background: {c['accent_hover']}; border-color: {c['accent_hover']}; color: #061529; }}
    QPushButton[role="primary"]:pressed {{ background: {c['accent_press']}; }}
    QPushButton[role="primary"]:disabled {{ background: #34455e; border-color: #34455e; color: #8fa3bd; }}
    QPushButton[role="ghost"] {{ background: transparent; border: 1px solid transparent; color: #b6becb; }}
    QPushButton[role="ghost"]:hover {{ background: {c['surface2']}; color: {c['text']}; border-color: transparent; }}
    QPushButton[role="danger"] {{ background: transparent; color: {c['red']}; border: 1px solid #5a3237; }}
    QPushButton[role="danger"]:hover {{ background: {c['red_soft']}; border-color: {c['red']}; }}
    QPushButton[role="gold"] {{ background: {c['gold_soft']}; color: {c['gold']}; border: 1px solid #5b4a28; }}
    QPushButton[role="gold"]:hover {{ background: #493b23; }}
    QPushButton[role="link"] {{ background: transparent; border: none; color: {c['accent']}; padding: 4px 6px; }}
    QPushButton[role="link"]:hover {{ color: {c['accent_hover']}; background: transparent; }}
    QPushButton[role="tab"] {{ background: transparent; border: none; color: #aeb6c4; padding: 6px 12px; border-radius: 8px; }}
    QPushButton[role="tab"]:hover {{ color: {c['text']}; background: {c['surface2']}; }}
    QPushButton[role="tab"][active="true"] {{ color: {c['text']}; background: {c['card_hover']}; font-weight: 600; }}
    QPushButton[role="icon"] {{ background: transparent; border: none; color: {c['muted']}; padding: 6px; border-radius: 8px; }}
    QPushButton[role="icon"]:hover {{ background: {c['surface2']}; color: {c['text']}; }}

    /* 输入控件 */
    QLineEdit, QPlainTextEdit, QTextEdit {{
        background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']};
        border-radius: 8px; padding: 7px 10px; selection-background-color: {c['accent']};
        selection-color: #061529;
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {c['accent_line']}; background: {c['bg_soft']}; }}
    QLineEdit::placeholder {{ color: {c['dim']}; }}
    QLineEdit[role="search"] {{ padding-left: 10px; background: {c['surface']}; }}
    QComboBox {{
        background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']};
        border-radius: 8px; padding: 6px 28px 6px 10px; min-height: 20px;
    }}
    QComboBox:hover {{ border-color: #3a414b; background: {c['card_hover']}; }}
    QComboBox:focus {{ border-color: {c['accent_line']}; }}
    QComboBox::drop-down {{ border: none; width: 24px; }}
    QComboBox::down-arrow {{ image: none; }}
    QComboBox QAbstractItemView {{
        background: {c['surface2']}; color: {c['text']}; border: 1px solid {c['border']};
        selection-background-color: {c['accent_soft']}; selection-color: {c['text']}; outline: none; padding: 4px;
    }}
    QCheckBox {{ color: {c['text2']}; spacing: 8px; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid #454c57; background: {c['surface']}; }}
    QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; }}
    QSpinBox {{ background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 4px 8px; }}

    /* 滚动条：细、低调 */
    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px 0; }}
    QScrollBar::handle:vertical {{ background: #3a3f49; min-height: 36px; border-radius: 4px; }}
    QScrollBar::handle:vertical:hover {{ background: #4c525e; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; background: none; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; }}
    QScrollBar::handle:horizontal {{ background: #3a3f49; min-width: 36px; border-radius: 4px; }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; background: none; }}
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: none; }}

    /* 列表/树 */
    QListWidget, QTreeWidget {{
        background: transparent; color: {c['text']}; border: none; outline: none;
    }}
    QListWidget::item {{ padding: 7px 8px; border-radius: 8px; }}
    QListWidget::item:hover {{ background: {c['surface2']}; }}
    QListWidget::item:selected {{ background: {c['accent_soft']}; color: {c['text']}; }}
    QTreeWidget::item {{ height: 30px; border-radius: 6px; }}
    QTreeWidget::item:hover {{ background: {c['surface2']}; }}
    QTreeWidget::item:selected {{ background: {c['accent_soft']}; }}
    QTreeWidget::branch {{ background: transparent; }}

    QMenu {{
        background: {c['surface2']}; color: {c['text']}; border: 1px solid {c['border']};
        border-radius: 8px; padding: 6px;
    }}
    QMenu::item {{ padding: 7px 18px 7px 12px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {c['accent_soft']}; }}
    QMenu::separator {{ height: 1px; background: {c['border']}; margin: 5px 6px; }}
    QToolTip {{ background: #262a31; color: {c['text']}; border: 1px solid {c['border']}; padding: 5px 8px; }}

    QDialog {{ background: {c['bg']}; }}
    QSplitter::handle {{ background: {c['border_soft']}; width: 1px; height: 1px; }}
    QProgressBar {{ background: {c['surface']}; border: none; border-radius: 4px; height: 8px; text-align: center; color: transparent; }}
    QProgressBar::chunk {{ background: {c['accent']}; border-radius: 4px; }}
    """


def apply_app_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    app.setFont(app_font(10.0))
    app.setStyleSheet(qss())
    # 让 Fusion 的调色板与深色主题一致，避免原生对话框/滚动区域露白
    from PyQt5.QtGui import QPalette
    p = QPalette()
    p.setColor(QPalette.Window, QColor(C["bg"]))
    p.setColor(QPalette.WindowText, QColor(C["text"]))
    p.setColor(QPalette.Base, QColor(C["surface"]))
    p.setColor(QPalette.AlternateBase, QColor(C["surface2"]))
    p.setColor(QPalette.ToolTipBase, QColor(C["surface2"]))
    p.setColor(QPalette.ToolTipText, QColor(C["text"]))
    p.setColor(QPalette.Text, QColor(C["text"]))
    p.setColor(QPalette.Button, QColor(C["surface2"]))
    p.setColor(QPalette.ButtonText, QColor(C["text"]))
    p.setColor(QPalette.Highlight, QColor(C["accent"]))
    p.setColor(QPalette.HighlightedText, QColor("#061529"))
    p.setColor(QPalette.Link, QColor(C["accent"]))
    app.setPalette(p)


def elide(text: str, limit: int) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[: max(0, limit - 1)] + "…"


__all__ = ["C", "qc", "app_font", "qss", "apply_app_theme", "elide", "Qt"]
