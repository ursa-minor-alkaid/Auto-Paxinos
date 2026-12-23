# -*- coding: utf-8 -*-
"""Paxinos 测量工具的统一界面主题模块（PySide6）。

从旧版 gui_theme.py 移植设计 token、字体、全局 QSS 与通用小部件工厂。
模块导入本身不创建任何 QApplication / QWidget，所有 Qt 相关动作只在
函数调用时发生。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QFontMetrics, QPalette, QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QLayout, QPushButton,
    QVBoxLayout, QWidget,
)

__all__ = [
    'COLOR_PRIMARY', 'COLOR_PRIMARY_HOVER', 'COLOR_PRIMARY_ACTIVE', 'COLOR_SUCCESS',
    'COLOR_WARNING', 'COLOR_ERROR', 'COLOR_INFO', 'COLOR_TEXT', 'COLOR_TEXT_MUTED',
    'COLOR_TEXT_SECONDARY', 'COLOR_TEXT_DISABLED', 'COLOR_BORDER',
    'COLOR_PAGE_BG', 'COLOR_BG', 'COLOR_CARD_BG', 'COLOR_CARD', 'COLOR_CANVAS_BG',
    'SPACE_XS', 'SPACE_SM', 'SPACE_MD', 'SPACE_LG', 'SPACE_XL', 'SPACE_XXL',
    'CONTROL_H', 'BUTTON_H_PRIMARY', 'ROW_H', 'RADIUS_CARD', 'RADIUS_CONTROL',
    'FONT_SIZE_HINT', 'FONT_SIZE_BODY', 'FONT_SIZE_SUBTITLE', 'FONT_SIZE_SECTION',
    'FONT_SIZE_TITLE', 'FONT_FAMILY_UI', 'FONT_FAMILY_MONO',
    'apply_theme', 'make_font', 'icon_glyph', 'icon_font', 'card', 'field_row',
    'tooltip', 'empty_state', 'segmented', 'configure_log_tags', 'append_log',
]

# ---------------- 设计 token：颜色 ----------------
COLOR_PRIMARY = '#2563EB'
COLOR_PRIMARY_HOVER = '#1D4ED8'
COLOR_PRIMARY_ACTIVE = '#1E40AF'
COLOR_SUCCESS = '#16A34A'
COLOR_WARNING = '#D97706'
COLOR_ERROR = '#DC2626'
COLOR_INFO = '#0284C7'
COLOR_TEXT = '#0F172A'
COLOR_TEXT_MUTED = '#475569'
COLOR_TEXT_SECONDARY = COLOR_TEXT_MUTED
COLOR_TEXT_DISABLED = '#94A3B8'
COLOR_BORDER = '#CBD5E1'
COLOR_PAGE_BG = '#F8FAFC'
COLOR_BG = COLOR_PAGE_BG
COLOR_CARD_BG = '#FFFFFF'
COLOR_CARD = COLOR_CARD_BG
COLOR_CANVAS_BG = '#EEF2F7'

# ---------------- 设计 token：间距、尺寸、字号 ----------------
SPACE_XS, SPACE_SM, SPACE_MD = 4, 8, 12
SPACE_LG, SPACE_XL, SPACE_XXL = 16, 24, 32
CONTROL_H, BUTTON_H_PRIMARY, ROW_H = 32, 36, 32
RADIUS_CARD, RADIUS_CONTROL = 8, 6
FONT_SIZE_HINT, FONT_SIZE_BODY = 9, 10
FONT_SIZE_SUBTITLE, FONT_SIZE_SECTION, FONT_SIZE_TITLE = 11, 13, 16

FONT_FAMILY_UI_FALLBACK = 'Segoe UI'
FONT_FAMILY_UI = 'Microsoft YaHei UI'
FONT_FAMILY_MONO = 'Consolas'
FONT_FAMILY_ICON = ''

_FAMILIES_CACHE = None
_FONT_CACHE = {}
_ICON_FONT_CACHE = {}

# 图标字体码位表（Windows 自带字体，不使用 emoji）
_GLYPHS_MDL2 = {
    'search': '\uE721', 'play': '\uE768', 'folder': '\uE8B7',
    'zoom_in': '\uE8A3', 'zoom_out': '\uE71F', 'fit': '\uE9A6',
    'prev': '\uE76B', 'next': '\uE76C', 'target': '\uE7B3',
    'copy': '\uE8C8', 'warning': '\uE7BA', 'error': '\uE783',
    'info': '\uE946', 'check': '\uE73E', 'refresh': '\uE72C',
    'settings': '\uE713', 'image': '\uE8B9',
}
_GLYPHS_FLUENT = {
    'search': '\uE721', 'play': '\uE768', 'folder': '\uE8B7',
    'zoom_in': '\uE8A3', 'zoom_out': '\uE71F', 'fit': '\uE9A6',
    'prev': '\uE76B', 'next': '\uE76C', 'target': '\uE7B3',
    'copy': '\uE8C8', 'warning': '\uE7BA', 'error': '\uE783',
    'info': '\uE946', 'check': '\uE73E', 'refresh': '\uE72C',
    'settings': '\uE713', 'image': '\uE91B',
}

# kind -> (字号, 是否粗体, 是否等宽)
_FONT_KINDS = {
    'body': (FONT_SIZE_BODY, False, False),
    'body_bold': (FONT_SIZE_BODY, True, False),
    'hint': (FONT_SIZE_HINT, False, False),
    'subtitle': (FONT_SIZE_SUBTITLE, True, False),
    'section': (FONT_SIZE_SECTION, True, False),
    'title': (FONT_SIZE_TITLE, True, False),
    'mono': (FONT_SIZE_BODY, False, True),
    'mono_bold': (FONT_SIZE_BODY, True, True),
}

_LOG_KIND_STYLE = {
    'title': ('section', COLOR_TEXT),
    'section': ('subtitle', COLOR_TEXT),
    'success': ('body', COLOR_SUCCESS),
    'warning': ('body', COLOR_WARNING),
    'error': ('body_bold', COLOR_ERROR),
    'info': ('body', COLOR_INFO),
    'muted': ('hint', COLOR_TEXT_MUTED),
    'mono': ('mono', COLOR_TEXT),
    'value': ('mono_bold', COLOR_PRIMARY),
    'timestamp': ('hint', COLOR_TEXT_MUTED),
}


# ---------------- 字体族解析 ----------------
def _query_families():
    global _FAMILIES_CACHE
    if _FAMILIES_CACHE is not None:
        return _FAMILIES_CACHE
    try:
        fams = {str(f) for f in QFontDatabase.families()}
    except Exception:
        return set()
    if fams:
        _FAMILIES_CACHE = fams
    return fams


def _resolve_font_families(force=False):
    """按优先级解析 UI、等宽与图标字体族，同步更新模块级常量。"""
    global FONT_FAMILY_UI, FONT_FAMILY_MONO, FONT_FAMILY_ICON
    if force:
        global _FAMILIES_CACHE
        _FAMILIES_CACHE = None
    fams = _query_families()
    if not fams:
        return
    lower = {f.lower(): f for f in fams}

    def _pick(cands, default):
        for c in cands:
            hit = lower.get(c.lower())
            if hit:
                return hit
        return default

    ui = _pick(('Microsoft YaHei UI', 'Microsoft YaHei', 'Segoe UI'),
               FONT_FAMILY_UI_FALLBACK)
    mono = _pick(('Consolas', 'Cascadia Mono', 'Courier New'), 'Consolas')
    icon = _pick(('Segoe Fluent Icons', 'Segoe MDL2 Assets'), '')
    if ui != FONT_FAMILY_UI or mono != FONT_FAMILY_MONO:
        _FONT_CACHE.clear()
        _ICON_FONT_CACHE.clear()
    if icon != FONT_FAMILY_ICON:
        _ICON_FONT_CACHE.clear()
    FONT_FAMILY_UI = ui
    FONT_FAMILY_MONO = mono
    FONT_FAMILY_ICON = icon


# ---------------- 全局样式 ----------------
def _build_qss():
    return f"""
QMainWindow, QDialog, QWidget#Page {{
    background-color: {COLOR_PAGE_BG};
}}
QFrame#Card {{
    background-color: {COLOR_CARD_BG};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_CARD}px;
}}
QWidget#CardContent, QWidget#PageRow {{
    background: transparent;
}}
QLabel {{
    color: {COLOR_TEXT};
    font-size: {FONT_SIZE_BODY}pt;
}}
QLabel#CardTitle {{
    color: {COLOR_TEXT};
    font-size: {FONT_SIZE_SECTION}pt;
    font-weight: 600;
}}
QLabel[role="hint"], QLabel[role="muted"] {{
    color: {COLOR_TEXT_MUTED};
    font-size: {FONT_SIZE_HINT}pt;
}}
QLabel[role="error"] {{
    color: {COLOR_ERROR};
    font-size: {FONT_SIZE_HINT}pt;
}}

QPushButton {{
    background-color: {COLOR_CARD_BG};
    color: {COLOR_PRIMARY};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_CONTROL}px;
    min-height: 30px;
    padding: 0px 14px;
    font-size: {FONT_SIZE_BODY}pt;
}}
QPushButton:hover {{
    background-color: #EFF6FF;
    border-color: {COLOR_PRIMARY};
}}
QPushButton:pressed {{
    background-color: #DBEAFE;
    border-color: {COLOR_PRIMARY_ACTIVE};
    color: {COLOR_PRIMARY_ACTIVE};
}}
QPushButton:disabled {{
    background-color: #F1F5F9;
    color: {COLOR_TEXT_DISABLED};
    border-color: #E2E8F0;
}}
QPushButton[variant="primary"] {{
    background-color: {COLOR_PRIMARY};
    color: {COLOR_CARD_BG};
    border-color: {COLOR_PRIMARY_ACTIVE};
    font-weight: 600;
}}
QPushButton[variant="primary"]:hover {{
    background-color: {COLOR_PRIMARY_HOVER};
    border-color: {COLOR_PRIMARY_ACTIVE};
    color: {COLOR_CARD_BG};
}}
QPushButton[variant="primary"]:pressed {{
    background-color: {COLOR_PRIMARY_ACTIVE};
    border-color: {COLOR_PRIMARY_ACTIVE};
    color: {COLOR_CARD_BG};
}}
QPushButton[variant="primary"]:disabled {{
    background-color: {COLOR_BORDER};
    color: {COLOR_TEXT_DISABLED};
    border-color: {COLOR_BORDER};
}}
QPushButton[variant="danger"] {{
    background-color: {COLOR_ERROR};
    color: {COLOR_CARD_BG};
    border-color: {COLOR_ERROR};
    font-weight: 600;
}}
QPushButton[variant="danger"]:hover {{
    background-color: #B91C1C;
    border-color: #B91C1C;
    color: {COLOR_CARD_BG};
}}
QPushButton[variant="danger"]:pressed {{
    background-color: #991B1B;
    border-color: #991B1B;
    color: {COLOR_CARD_BG};
}}
QPushButton[variant="danger"]:disabled {{
    background-color: {COLOR_BORDER};
    color: {COLOR_TEXT_DISABLED};
    border-color: {COLOR_BORDER};
}}
QPushButton[variant="link"] {{
    background: transparent;
    border: none;
    min-height: 0px;
    padding: 0px;
    color: {COLOR_PRIMARY};
    text-align: left;
}}
QPushButton[variant="link"]:hover {{
    background: transparent;
    color: {COLOR_PRIMARY_HOVER};
    text-decoration: underline;
}}

/* 去掉按钮类控件的焦点框：鼠标点完按钮后它仍持有焦点，Qt 默认会额外画一圈焦点矩形，
   看起来像「按下去之后有个框一直在」。键盘聚焦仍可用 Tab 到达，这里只是不画那圈框。 */
QPushButton, QToolButton, QCheckBox, QRadioButton {{
    outline: none;
}}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {COLOR_CARD_BG};
    color: {COLOR_TEXT};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_CONTROL}px;
    min-height: 30px;
    padding: 0px 6px;
    selection-background-color: {COLOR_PRIMARY};
    selection-color: {COLOR_CARD_BG};
    font-size: {FONT_SIZE_BODY}pt;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {COLOR_PRIMARY};
}}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    background-color: {COLOR_PAGE_BG};
    color: {COLOR_TEXT_DISABLED};
    border-color: {COLOR_BORDER};
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    width: 16px;
    border-left: 1px solid {COLOR_BORDER};
    background-color: {COLOR_PAGE_BG};
}}
QComboBox::drop-down {{
    width: 20px;
    border-left: 1px solid {COLOR_BORDER};
    background-color: {COLOR_PAGE_BG};
}}
QComboBox QAbstractItemView {{
    background-color: {COLOR_CARD_BG};
    color: {COLOR_TEXT};
    border: 1px solid {COLOR_BORDER};
    selection-background-color: {COLOR_PRIMARY};
    selection-color: {COLOR_CARD_BG};
}}

QPlainTextEdit, QTextEdit {{
    background-color: {COLOR_CARD_BG};
    color: {COLOR_TEXT};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_CONTROL}px;
    padding: 4px;
    selection-background-color: {COLOR_PRIMARY};
    selection-color: {COLOR_CARD_BG};
}}
QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {COLOR_PRIMARY};
}}

QTabWidget::pane {{
    background-color: {COLOR_CARD_BG};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_CONTROL}px;
    top: -1px;
}}
QTabBar::tab {{
    background-color: {COLOR_PAGE_BG};
    color: {COLOR_TEXT_MUTED};
    border: 1px solid {COLOR_BORDER};
    border-bottom: none;
    border-top-left-radius: {RADIUS_CONTROL}px;
    border-top-right-radius: {RADIUS_CONTROL}px;
    padding: 6px 12px;
    margin-right: 2px;
    font-size: {FONT_SIZE_BODY}pt;
}}
QTabBar::tab:selected {{
    background-color: {COLOR_CARD_BG};
    color: {COLOR_PRIMARY};
    font-weight: 600;
}}
QTabBar::tab:hover:!selected {{
    background-color: {COLOR_CANVAS_BG};
    color: {COLOR_TEXT};
}}

QScrollBar:vertical {{
    background-color: {COLOR_PAGE_BG};
    width: 10px;
    margin: 0px 0px 0px 0px;
}}
QScrollBar::handle:vertical {{
    background-color: {COLOR_BORDER};
    min-height: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {COLOR_TEXT_DISABLED};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background-color: {COLOR_PAGE_BG};
    height: 10px;
    margin: 0px 0px 0px 0px;
}}
QScrollBar::handle:horizontal {{
    background-color: {COLOR_BORDER};
    min-width: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:horizontal:hover {{
    background-color: {COLOR_TEXT_DISABLED};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

QProgressBar {{
    background-color: {COLOR_CANVAS_BG};
    border: 1px solid {COLOR_BORDER};
    border-radius: 6px;
    text-align: center;
    color: {COLOR_TEXT};
    min-height: 14px;
    max-height: 14px;
}}
QProgressBar::chunk {{
    background-color: {COLOR_PRIMARY};
    border-radius: 5px;
}}

QToolTip {{
    background-color: {COLOR_CARD_BG};
    color: {COLOR_TEXT};
    border: 1px solid {COLOR_BORDER};
    padding: 4px 8px;
    font-size: {FONT_SIZE_HINT}pt;
}}

QListWidget {{
    background-color: {COLOR_CARD_BG};
    color: {COLOR_TEXT};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_CONTROL}px;
    outline: 0;
}}
QListWidget::item {{
    padding: 4px 8px;
    border-radius: 4px;
}}
QListWidget::item:hover {{
    background-color: {COLOR_CANVAS_BG};
}}
QListWidget::item:selected {{
    background-color: {COLOR_PRIMARY};
    color: {COLOR_CARD_BG};
}}

QSplitter::handle {{
    background-color: {COLOR_BORDER};
}}
QSplitter::handle:horizontal {{
    width: 4px;
    margin: 2px 0px;
}}
QSplitter::handle:vertical {{
    height: 4px;
    margin: 0px 2px;
}}
QSplitter::handle:hover {{
    background-color: {COLOR_PRIMARY};
}}

QGroupBox {{
    background-color: {COLOR_CARD_BG};
    border: 1px solid {COLOR_BORDER};
    border-radius: {RADIUS_CARD}px;
    margin-top: 10px;
    padding-top: 6px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0px 4px;
    color: {COLOR_TEXT};
}}
QCheckBox {{
    color: {COLOR_TEXT};
    spacing: 6px;
}}
"""


def apply_theme(app):
    """在 QApplication 上应用默认字体与全局 QSS；幂等，可重复调用。"""
    _resolve_font_families(force=True)
    if app is None:
        return
    try:
        app.setFont(make_font('body'))
    except Exception:
        pass
    try:
        pal = app.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(COLOR_PAGE_BG))
        pal.setColor(QPalette.ColorRole.WindowText, QColor(COLOR_TEXT))
        pal.setColor(QPalette.ColorRole.Base, QColor(COLOR_CARD_BG))
        pal.setColor(QPalette.ColorRole.AlternateBase, QColor(COLOR_CANVAS_BG))
        pal.setColor(QPalette.ColorRole.Text, QColor(COLOR_TEXT))
        pal.setColor(QPalette.ColorRole.Button, QColor(COLOR_CARD_BG))
        pal.setColor(QPalette.ColorRole.ButtonText, QColor(COLOR_TEXT))
        pal.setColor(QPalette.ColorRole.Highlight, QColor(COLOR_PRIMARY))
        pal.setColor(QPalette.ColorRole.HighlightedText, QColor(COLOR_CARD_BG))
        pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(COLOR_CARD_BG))
        pal.setColor(QPalette.ColorRole.ToolTipText, QColor(COLOR_TEXT))
        pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text,
                     QColor(COLOR_TEXT_DISABLED))
        pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText,
                     QColor(COLOR_TEXT_DISABLED))
        pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText,
                     QColor(COLOR_TEXT_DISABLED))
        app.setPalette(pal)
    except Exception:
        pass
    try:
        app.setStyleSheet(_build_qss())
    except Exception:
        pass


# ---------------- 字体与图标 ----------------
def make_font(kind):
    """按语义 kind 返回缓存的 QFont；未知 kind 回退 body。"""
    if kind not in _FONT_KINDS:
        kind = 'body'
    if _FAMILIES_CACHE is None:
        _resolve_font_families()
    key = (kind, FONT_FAMILY_UI, FONT_FAMILY_MONO)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    size, bold, is_mono = _FONT_KINDS[kind]
    family = FONT_FAMILY_MONO if is_mono else FONT_FAMILY_UI
    font = QFont(family, size)
    font.setWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
    if is_mono:
        font.setStyleHint(QFont.StyleHint.Monospace)
    _FONT_CACHE[key] = font
    return font


def icon_glyph(name):
    """返回图标字体字符；图标字体不可用或名称未知时返回空串。"""
    if _FAMILIES_CACHE is None:
        _resolve_font_families()
    if not FONT_FAMILY_ICON:
        return ''
    table = _GLYPHS_FLUENT if FONT_FAMILY_ICON == 'Segoe Fluent Icons' else _GLYPHS_MDL2
    return table.get(name, '')


def icon_font(size=None):
    """图标字形字体；图标字体不可用时回退 body 字体。"""
    if _FAMILIES_CACHE is None:
        _resolve_font_families()
    if not FONT_FAMILY_ICON:
        return make_font('body')
    if size is None:
        size = FONT_SIZE_SECTION
    key = (FONT_FAMILY_ICON, int(size))
    cached = _ICON_FONT_CACHE.get(key)
    if cached is not None:
        return cached
    font = QFont(FONT_FAMILY_ICON, int(size))
    _ICON_FONT_CACHE[key] = font
    return font


# ---------------- 小部件工厂 ----------------
def _repolish(widget):
    try:
        style = widget.style()
        if style is not None:
            style.unpolish(widget)
            style.polish(widget)
        widget.update()
    except Exception:
        pass


def card(parent, title=None, padding=None, **kw):
    """创建圆角白底卡片，返回内部内容区 QWidget（外层 QFrame 为卡片壳）。

    padding 可为 int 或 (水平, 垂直) 元组，默认 (SPACE_LG, SPACE_MD)。
    kw 支持 'layout'（'v'/'h' 或 QLayout 实例）、'spacing'、'margins'，
    其余键作为动态属性写到外层 QFrame。
    """
    if padding is None:
        padding = (SPACE_LG, SPACE_MD)
    if isinstance(padding, (int, float)):
        pad_x = pad_y = max(0, int(padding))
    else:
        vals = list(padding)
        pad_x = max(0, int(vals[0])) if vals else SPACE_LG
        pad_y = max(0, int(vals[1])) if len(vals) > 1 else pad_x
    layout_opt = kw.pop('layout', None)
    spacing = kw.pop('spacing', None)
    margins = kw.pop('margins', None)

    frame = QFrame(parent)
    frame.setObjectName('Card')
    for key, value in kw.items():
        try:
            frame.setProperty(key, value)
        except Exception:
            pass
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(pad_x, pad_y, pad_x, pad_y)
    outer.setSpacing(SPACE_SM if title else 0)
    if title is not None and str(title) != '':
        title_label = QLabel(str(title), frame)
        title_label.setObjectName('CardTitle')
        title_label.setFont(make_font('section'))
        outer.addWidget(title_label)

    content = QWidget(frame)
    content.setObjectName('CardContent')
    content._card_frame = frame
    if isinstance(layout_opt, QLayout):
        content_layout = layout_opt
        try:
            content.setLayout(content_layout)
        except Exception:
            content_layout = QVBoxLayout(content)
    elif str(layout_opt or '').lower() in ('h', 'hbox', 'horizontal'):
        content_layout = QHBoxLayout(content)
    else:
        content_layout = QVBoxLayout(content)
    if margins is None:
        content_layout.setContentsMargins(0, 0, 0, 0)
    else:
        if isinstance(margins, (int, float)):
            m = max(0, int(margins))
            content_layout.setContentsMargins(m, m, m, m)
        else:
            vals = list(margins)
            content_layout.setContentsMargins(*[int(v) for v in vals[:4]])
    content_layout.setSpacing(SPACE_SM if spacing is None else int(spacing))
    outer.addWidget(content, 1)
    return content


def tooltip(widget, text, delay_ms=400):
    """使用 Qt 原生 tooltip；外观由全局 QSS 统一。"""
    if widget is None:
        return
    try:
        widget.setToolTip('' if text is None else str(text))
        widget.setProperty('tooltip_delay_ms', int(delay_ms))
    except Exception:
        pass


def field_row(parent, label, widget_factory, hint=None, label_width=12,
              card=True, hint_position='below'):
    """一行表单：右对齐标签 + 控件 + 可选提示；返回行容器但不自动加入父布局。

    第三个参数必须是可调用工厂 factory(master) -> widget，控件 parent 必须是
    本行容器，否则抛 ValueError。
    """
    if not callable(widget_factory):
        raise TypeError('field_row 的第三个参数需要是控件工厂，例如 lambda m: QLineEdit(m)')
    row = QWidget(parent)
    row.setObjectName('CardContent' if card else 'PageRow')
    row.setProperty('card', bool(card))
    grid = QGridLayout(row)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(SPACE_SM)
    grid.setVerticalSpacing(SPACE_XS)

    if label is not None:
        label_widget = QLabel(str(label), row)
        label_widget.setFont(make_font('body'))
        label_widget.setAlignment(Qt.AlignmentFlag.AlignRight
                                  | Qt.AlignmentFlag.AlignVCenter)
        try:
            fm = QFontMetrics(make_font('body'))
            label_widget.setMinimumWidth(int(fm.horizontalAdvance('0') * int(label_width)))
        except Exception:
            pass
        grid.addWidget(label_widget, 0, 0,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    widget = widget_factory(row)
    try:
        actual_parent = widget.parent()
    except Exception:
        actual_parent = None
    if widget is None or actual_parent is not row:
        raise ValueError('field_row 的控件工厂必须使用传入的 master 创建控件，'
                         '例如 lambda m: QLineEdit(m)')
    grid.addWidget(widget, 0, 1,
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    grid.setColumnStretch(1, 1)

    if hint:
        hint_label = QLabel(str(hint), row)
        hint_label.setFont(make_font('hint'))
        hint_label.setProperty('role', 'hint')
        hint_label.setWordWrap(True)
        if hint_position == 'right':
            hint_label.setAlignment(Qt.AlignmentFlag.AlignLeft
                                    | Qt.AlignmentFlag.AlignVCenter)
            hint_label.setMaximumWidth(SPACE_XXL * 8)
            tooltip(hint_label, str(hint))
            grid.addWidget(hint_label, 0, 2,
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        else:
            hint_label.setAlignment(Qt.AlignmentFlag.AlignLeft
                                    | Qt.AlignmentFlag.AlignTop)
            grid.addWidget(hint_label, 1, 1,
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    return row


def empty_state(parent, title, hint, glyph='image', action=None, card=False):
    """空状态占位：图标 + 标题 + 次要说明 + 可选主操作按钮。"""
    if card:
        outer = QFrame(parent)
        outer.setObjectName('Card')
        lay = QVBoxLayout(outer)
        lay.setContentsMargins(SPACE_LG, SPACE_LG, SPACE_LG, SPACE_LG)
        host = outer
    else:
        outer = QWidget(parent)
        outer.setObjectName('Page')
        lay = QVBoxLayout(outer)
        lay.setContentsMargins(SPACE_LG, SPACE_LG, SPACE_LG, SPACE_LG)
        host = outer
    lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lay.setSpacing(SPACE_SM)

    glyph_char = icon_glyph(glyph) if glyph else ''
    if glyph_char:
        icon_label = QLabel(glyph_char, host)
        icon_label.setFont(icon_font(FONT_SIZE_TITLE * 2))
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label.setStyleSheet('color: %s; background: transparent;' % COLOR_TEXT_DISABLED)
        lay.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignHCenter)

    title_label = QLabel(str(title or ''), host)
    title_label.setFont(make_font('section'))
    title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    title_label.setStyleSheet('color: %s; background: transparent;' % COLOR_TEXT)
    lay.addWidget(title_label, 0, Qt.AlignmentFlag.AlignHCenter)

    if hint:
        hint_label = QLabel(str(hint), host)
        hint_label.setFont(make_font('hint'))
        hint_label.setProperty('role', 'hint')
        hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint_label.setWordWrap(True)
        hint_label.setMaximumWidth(SPACE_XXL * 12)
        lay.addWidget(hint_label, 0, Qt.AlignmentFlag.AlignHCenter)

    if action:
        text, callback = action
        btn = QPushButton(str(text), host)
        btn.setProperty('variant', 'primary')
        btn.setFont(make_font('body_bold'))
        if callable(callback):
            btn.clicked.connect(lambda _checked=False, cb=callback: cb())
        lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
    return outer


# ---------------- 分段按钮 ----------------
class _SegmentedVariable(QObject):
    """兼容 tk 风格变量的 Qt 值容器：get/set + value 属性 + changed 信号。"""
    valueChanged = Signal(object)

    def __init__(self, value='', parent=None):
        super().__init__(parent)
        self._value = value

    def get(self):
        return self._value

    def set(self, value):
        if value == self._value:
            return
        self._value = value
        try:
            self.valueChanged.emit(value)
        except Exception:
            pass

    def getValue(self):
        return self._value

    def setValue(self, value):
        self.set(value)

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, val):
        self.set(val)


def _var_get(var):
    attr = getattr(var, 'get', None)
    if callable(attr):
        return attr()
    attr = getattr(var, 'getValue', None)
    if callable(attr):
        return attr()
    attr = getattr(var, 'value', None)
    if callable(attr):
        return attr()
    return attr


def _var_set(var, value):
    attr = getattr(var, 'set', None)
    if callable(attr):
        attr(value)
        return
    attr = getattr(var, 'setValue', None)
    if callable(attr):
        attr(value)
        return
    try:
        setattr(var, 'value', value)
    except Exception:
        pass


class _Segmented(QWidget):
    def __init__(self, parent, options, variable=None, command=None):
        super().__init__(parent)
        self.setObjectName('PageRow')
        self._options = [(val, str(text)) for val, text in options]
        self._values = [val for val, _ in self._options]
        self._command = command
        if variable is None:
            variable = _SegmentedVariable(self._values[0] if self._values else '', self)
        self._variable = variable
        self.variable = variable
        self._buttons = []

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SPACE_XS)
        for i, (val, text) in enumerate(self._options):
            btn = QPushButton(text, self)
            btn.setFont(make_font('body'))
            btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            btn.clicked.connect(lambda _checked=False, v=val: self._select(v, emit=True))
            btn.installEventFilter(self)
            lay.addWidget(btn)
            self._buttons.append(btn)

        # 监听变量变化：自己的变量走信号，外部变量尝试常见信号
        try:
            sig = getattr(variable, 'valueChanged', None)
            if sig is not None and hasattr(sig, 'connect'):
                sig.connect(lambda _v=None: self._refresh())
            else:
                for name in ('changed', 'valueChanged'):
                    sig = getattr(variable, name, None)
                    if sig is not None and hasattr(sig, 'connect'):
                        sig.connect(lambda *_a: self._refresh())
                        break
        except Exception:
            pass
        self._refresh()

    @property
    def variable(self):
        return self._variable

    @variable.setter
    def variable(self, var):
        self._variable = var

    def value(self):
        return _var_get(self._variable)

    def setValue(self, value):
        if _var_get(self._variable) != value:
            _var_set(self._variable, value)
        self._refresh()

    def current_value(self):
        return self.value()

    def _refresh(self):
        current = _var_get(self._variable)
        for btn, val in zip(self._buttons, self._values):
            variant = 'primary' if val == current else 'secondary'
            if btn.property('variant') != variant:
                btn.setProperty('variant', variant)
                _repolish(btn)

    def _select(self, val, emit=True):
        if _var_get(self._variable) != val:
            _var_set(self._variable, val)
        self._refresh()
        if emit and callable(self._command):
            self._command(val)

    def _move(self, index, delta):
        if not self._buttons:
            return
        target = (index + delta) % len(self._buttons)
        self._select(self._values[target], emit=True)
        self._buttons[target].setFocus()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Left or key == Qt.Key.Key_Right:
                try:
                    index = self._buttons.index(obj)
                except ValueError:
                    index = 0
                self._move(index, -1 if key == Qt.Key.Key_Left else 1)
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self._buttons:
            current = _var_get(self._variable)
            try:
                index = self._values.index(current)
            except ValueError:
                index = 0
            self._move(index, -1 if key == Qt.Key.Key_Left else 1)
            return
        super().keyPressEvent(event)


def segmented(parent, options, variable=None, command=None):
    """分段按钮组，返回带 .variable 属性的控件；左右方向键可切换。"""
    return _Segmented(parent, options, variable=variable, command=command)


# ---------------- 日志区 ----------------
def configure_log_tags(text_edit):
    """兼容入口：配置日志控件的基础字体（Qt 用富文本格式着色）。"""
    if text_edit is None:
        return
    try:
        text_edit.setFont(make_font('mono'))
        text_edit.setProperty('log', True)
    except Exception:
        pass


def _log_format(kind):
    font_kind, color = _LOG_KIND_STYLE.get(kind, ('body', COLOR_TEXT))
    fmt = QTextCharFormat()
    fmt.setFont(make_font(font_kind))
    fmt.setForeground(QColor(color))
    return fmt


def append_log(text_edit, text, kind='muted'):
    """向 QPlainTextEdit/QTextEdit 末尾追加带语义颜色的日志并滚动到底部。"""
    if text_edit is None:
        return
    text = '' if text is None else str(text)
    if not text:
        return
    try:
        cursor = text_edit.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text, _log_format(kind))
        text_edit.setTextCursor(cursor)
        sb = text_edit.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())
    except Exception:
        try:
            text_edit.appendPlainText(text)
        except Exception:
            pass
