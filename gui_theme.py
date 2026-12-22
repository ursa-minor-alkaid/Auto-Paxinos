# -*- coding: utf-8 -*-
"""Paxinos 测量工具的统一界面主题模块（tkinter / ttk）。

集中定义设计 token（颜色、间距、尺寸、字号）、字体与 ttk 样式，
并提供卡片、表单行、悬浮提示、空状态、分段按钮等通用小部件工厂。
模块导入本身不创建任何 Tk 对象，所有 Tk 相关动作只在函数调用时发生。
"""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

__all__ = [
    'COLOR_PRIMARY', 'COLOR_PRIMARY_HOVER', 'COLOR_PRIMARY_ACTIVE', 'COLOR_SUCCESS',
    'COLOR_WARNING', 'COLOR_ERROR', 'COLOR_INFO', 'COLOR_TEXT', 'COLOR_TEXT_SECONDARY',
    'COLOR_TEXT_DISABLED', 'COLOR_BORDER', 'COLOR_BG', 'COLOR_CARD', 'COLOR_CANVAS_BG',
    'SPACE_XS', 'SPACE_SM', 'SPACE_MD', 'SPACE_LG', 'SPACE_XL', 'SPACE_XXL',
    'CONTROL_H', 'BUTTON_H_PRIMARY', 'ROW_H', 'RADIUS_CARD', 'RADIUS_CONTROL',
    'FONT_SIZE_HINT', 'FONT_SIZE_BODY', 'FONT_SIZE_SUBTITLE', 'FONT_SIZE_SECTION',
    'FONT_SIZE_TITLE', 'FONT_FAMILY_UI', 'FONT_FAMILY_MONO', 'STYLE_PRIMARY',
    'STYLE_SECONDARY', 'STYLE_DANGER', 'STYLE_CARD', 'STYLE_HINT', 'STYLE_FIELD',
    'STYLE_CARD_FIELD', 'STYLE_CARD_HINT', 'STYLE_CARD_ERROR', 'STYLE_CARD_SECTION',
    'STYLE_SECTION', 'STYLE_TITLE', 'STYLE_MONO', 'apply_dpi_awareness', 'setup',
    'make_font', 'icon_glyph', 'icon_font', 'card', 'field_row', 'fill_card_vertically',
    'tooltip', 'empty_state', 'configure_text_tags', 'segmented',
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
COLOR_TEXT_SECONDARY = '#475569'
COLOR_TEXT_DISABLED = '#94A3B8'
COLOR_BORDER = '#CBD5E1'
COLOR_BG = '#F8FAFC'
COLOR_CARD = '#FFFFFF'
COLOR_CANVAS_BG = '#EEF2F7'

# ---------------- 设计 token：间距、尺寸、字号 ----------------
SPACE_XS, SPACE_SM, SPACE_MD = 4, 8, 12
SPACE_LG, SPACE_XL, SPACE_XXL = 16, 24, 32
CONTROL_H, BUTTON_H_PRIMARY, ROW_H = 32, 36, 32
RADIUS_CARD, RADIUS_CONTROL = 8, 6
FONT_SIZE_HINT, FONT_SIZE_BODY = 9, 10
FONT_SIZE_SUBTITLE, FONT_SIZE_SECTION, FONT_SIZE_TITLE = 11, 13, 16

# 解析到实际系统字体后会被替换为可用项（见 _resolve_font_families）
FONT_FAMILY_UI = 'Microsoft YaHei UI'
FONT_FAMILY_MONO = 'Consolas'

# ---------------- 样式名 ----------------
STYLE_PRIMARY = 'Accent.TButton'
STYLE_SECONDARY = 'Ghost.TButton'
STYLE_DANGER = 'Danger.TButton'
STYLE_CARD = 'Card.TFrame'
STYLE_HINT = 'Hint.TLabel'
STYLE_FIELD = 'Field.TLabel'
STYLE_CARD_FIELD = 'CardField.TLabel'
STYLE_CARD_HINT = 'CardHint.TLabel'
STYLE_CARD_ERROR = 'CardError.TLabel'
STYLE_CARD_SECTION = 'CardSection.TLabel'
STYLE_SECTION = 'Section.TLabel'
STYLE_TITLE = 'Title.TLabel'
STYLE_MONO = 'Mono.TLabel'

_FAMILIES_CACHE = None
_FONT_CACHE = {}
_ICON_FONT_CACHE = {}

# 两个图标字体族各一套码位映射（Windows 自带字体，不使用 emoji）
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
# kind -> (字号, 字重, 是否等宽)
_FONT_KINDS = {
    'body': (FONT_SIZE_BODY, 'normal', False),
    'body_bold': (FONT_SIZE_BODY, 'bold', False),
    'hint': (FONT_SIZE_HINT, 'normal', False),
    'subtitle': (FONT_SIZE_SUBTITLE, 'bold', False),
    'section': (FONT_SIZE_SECTION, 'bold', False),
    'title': (FONT_SIZE_TITLE, 'bold', False),
    'mono': (FONT_SIZE_BODY, 'normal', True),
    'mono_bold': (FONT_SIZE_BODY, 'bold', True),
}


# ---------------- 字体族解析 ----------------
def _query_families(root=None):
    """读取系统字体族集合；无根窗口时临时建一个隐藏窗口再销毁。"""
    r = root if root is not None else tk._default_root
    if r is not None:
        return set(tkfont.families(r))
    temp = tk.Tk()
    temp.withdraw()
    try:
        return set(tkfont.families(temp))
    finally:
        temp.destroy()


def _get_families(root=None):
    global _FAMILIES_CACHE
    if _FAMILIES_CACHE is not None:
        return _FAMILIES_CACHE
    try:
        fams = _query_families(root)
    except Exception:
        return set()
    _FAMILIES_CACHE = fams
    return fams


def _default_family(option):
    """取 Tk 默认命名字体的族名，作为最终回退。"""
    try:
        return tkfont.nametofont(option).actual('family')
    except Exception:
        return 'Segoe UI'


def _resolve_font_families(root=None):
    """按优先级解析 UI 与等宽字体族，同步更新模块级常量。"""
    global FONT_FAMILY_UI, FONT_FAMILY_MONO
    fams = _get_families(root)
    ui = next((c for c in ('Microsoft YaHei UI', 'Microsoft YaHei', 'Segoe UI')
               if c in fams), None)
    if ui is None:
        ui = _default_family('TkDefaultFont')
    mono = next((c for c in ('Consolas', 'Courier New') if c in fams), None)
    if mono is None:
        mono = _default_family('TkFixedFont')
    if ui != FONT_FAMILY_UI or mono != FONT_FAMILY_MONO:
        _FONT_CACHE.clear()
        _ICON_FONT_CACHE.clear()
    FONT_FAMILY_UI = ui
    FONT_FAMILY_MONO = mono


def _icon_family(root=None):
    fams = _get_families(root)
    if 'Segoe Fluent Icons' in fams:
        return 'Segoe Fluent Icons'
    if 'Segoe MDL2 Assets' in fams:
        return 'Segoe MDL2 Assets'
    return ''


# ---------------- 公共接口 ----------------
def apply_dpi_awareness():
    """创建 tk.Tk() 之前调用，声明进程 DPI 感知。成功返回 True。"""
    if sys.platform != 'win32':
        return False
    try:
        import ctypes
    except Exception:
        return False
    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(1) == 0:
            return True
    except Exception:
        pass
    try:
        return bool(ctypes.windll.user32.SetProcessDPIAware())
    except Exception:
        return False


def setup(root):
    """在 root 上应用主题与 ttk 样式，幂等，返回 ttk.Style。"""
    _resolve_font_families(root)
    try:
        scaling = root.winfo_fpixels('1i') / 72.0
        if scaling > 0:
            root.tk.call('tk', 'scaling', scaling)
    except Exception:
        pass

    style = ttk.Style(root)
    style.theme_use('clam')

    body = make_font('body', root=root).name
    body_bold = make_font('body_bold', root=root).name
    hint = make_font('hint', root=root).name
    section = make_font('section', root=root).name
    title = make_font('title', root=root).name
    mono = make_font('mono', root=root).name

    for name in ('TkDefaultFont', 'TkTextFont'):
        try:
            tkfont.nametofont(name).configure(family=FONT_FAMILY_UI, size=FONT_SIZE_BODY)
        except Exception:
            pass
    try:
        tkfont.nametofont('TkFixedFont').configure(family=FONT_FAMILY_MONO, size=FONT_SIZE_BODY)
    except Exception:
        pass

    # 容器与文字
    style.configure('TFrame', background=COLOR_BG)
    style.configure('TLabel', background=COLOR_BG, foreground=COLOR_TEXT, font=body)
    style.configure(STYLE_CARD, background=COLOR_CARD)
    style.configure(STYLE_HINT, background=COLOR_BG, foreground=COLOR_TEXT_SECONDARY, font=hint)
    style.configure(STYLE_FIELD, background=COLOR_BG, foreground=COLOR_TEXT, font=body, anchor='e')
    style.configure(STYLE_CARD_FIELD, background=COLOR_CARD, foreground=COLOR_TEXT,
                    font=body, anchor='e')
    style.configure(STYLE_CARD_HINT, background=COLOR_CARD, foreground=COLOR_TEXT_SECONDARY,
                    font=hint)
    style.configure(STYLE_CARD_ERROR, background=COLOR_CARD, foreground=COLOR_ERROR,
                    font=hint, anchor='w')
    style.configure(STYLE_CARD_SECTION, background=COLOR_CARD, foreground=COLOR_TEXT,
                    font=section)
    style.configure(STYLE_SECTION, background=COLOR_BG, foreground=COLOR_TEXT, font=section)
    style.configure(STYLE_TITLE, background=COLOR_BG, foreground=COLOR_TEXT, font=title)
    style.configure(STYLE_MONO, background=COLOR_BG, foreground=COLOR_TEXT, font=mono)

    # 输入类
    style.configure('TEntry', fieldbackground=COLOR_CARD, foreground=COLOR_TEXT,
                    bordercolor=COLOR_BORDER, lightcolor=COLOR_BORDER, darkcolor=COLOR_BORDER,
                    insertcolor=COLOR_TEXT, selectbackground=COLOR_PRIMARY,
                    selectforeground=COLOR_CARD, padding=(SPACE_SM, SPACE_XS), font=body)
    style.map('TEntry', bordercolor=[('disabled', COLOR_BORDER), ('focus', COLOR_PRIMARY)],
              lightcolor=[('disabled', COLOR_BORDER), ('focus', COLOR_PRIMARY)],
              darkcolor=[('disabled', COLOR_BORDER), ('focus', COLOR_PRIMARY)],
              fieldbackground=[('disabled', COLOR_BG)], foreground=[('disabled', COLOR_TEXT_DISABLED)])
    style.configure('TSpinbox', fieldbackground=COLOR_CARD, foreground=COLOR_TEXT,
                    background=COLOR_BG, arrowcolor=COLOR_TEXT_SECONDARY,
                    bordercolor=COLOR_BORDER, lightcolor=COLOR_BORDER, darkcolor=COLOR_BORDER,
                    insertcolor=COLOR_TEXT, padding=(SPACE_SM, SPACE_XS), font=body)
    style.map('TSpinbox', bordercolor=[('disabled', COLOR_BORDER), ('focus', COLOR_PRIMARY)],
              arrowcolor=[('disabled', COLOR_TEXT_DISABLED), ('active', COLOR_PRIMARY)])

    # 按钮
    style.configure('TButton', background=COLOR_CARD, foreground=COLOR_TEXT,
                    bordercolor=COLOR_BORDER, lightcolor=COLOR_BORDER, darkcolor=COLOR_BORDER,
                    focuscolor=COLOR_PRIMARY, padding=(SPACE_LG, SPACE_SM),
                    font=body, borderwidth=1, relief='solid')
    style.map('TButton',
              background=[('disabled', COLOR_BG), ('pressed', COLOR_CANVAS_BG), ('active', COLOR_BG)],
              foreground=[('disabled', COLOR_TEXT_DISABLED)],
              bordercolor=[('disabled', COLOR_BORDER), ('active', COLOR_BORDER)])

    style.configure(STYLE_PRIMARY, background=COLOR_PRIMARY, foreground=COLOR_CARD,
                    bordercolor=COLOR_PRIMARY_ACTIVE, lightcolor=COLOR_PRIMARY_ACTIVE,
                    darkcolor=COLOR_PRIMARY_ACTIVE, focuscolor=COLOR_PRIMARY,
                    padding=(SPACE_LG, SPACE_SM), font=body, borderwidth=1, relief='solid')
    style.map(STYLE_PRIMARY,
              background=[('disabled', COLOR_BORDER), ('pressed', COLOR_PRIMARY_ACTIVE),
                          ('active', COLOR_PRIMARY_HOVER)],
              foreground=[('disabled', COLOR_TEXT_DISABLED), ('!disabled', COLOR_CARD)],
              bordercolor=[('disabled', COLOR_BORDER), ('pressed', COLOR_PRIMARY_ACTIVE),
                           ('active', COLOR_PRIMARY_HOVER)],
              lightcolor=[('disabled', COLOR_BORDER), ('pressed', COLOR_PRIMARY_ACTIVE),
                          ('active', COLOR_PRIMARY_HOVER)],
              darkcolor=[('disabled', COLOR_BORDER), ('pressed', COLOR_PRIMARY_ACTIVE),
                         ('active', COLOR_PRIMARY_HOVER)])

    style.configure(STYLE_SECONDARY, background=COLOR_CARD, foreground=COLOR_PRIMARY,
                    bordercolor=COLOR_BORDER, lightcolor=COLOR_BORDER, darkcolor=COLOR_BORDER,
                    focuscolor=COLOR_PRIMARY, padding=(SPACE_LG, SPACE_SM),
                    font=body, borderwidth=1, relief='solid')
    style.map(STYLE_SECONDARY,
              background=[('disabled', '#F1F5F9'), ('pressed', '#DBEAFE'),
                          ('active', '#EFF6FF')],
              foreground=[('disabled', COLOR_TEXT_DISABLED), ('pressed', COLOR_PRIMARY_ACTIVE),
                          ('active', COLOR_PRIMARY)],
              bordercolor=[('disabled', '#E2E8F0'), ('pressed', COLOR_PRIMARY_ACTIVE),
                           ('active', COLOR_PRIMARY)],
              lightcolor=[('disabled', '#E2E8F0'), ('pressed', COLOR_PRIMARY_ACTIVE),
                          ('active', COLOR_PRIMARY)],
              darkcolor=[('disabled', '#E2E8F0'), ('pressed', COLOR_PRIMARY_ACTIVE),
                         ('active', COLOR_PRIMARY)])

    style.configure(STYLE_DANGER, background=COLOR_ERROR, foreground=COLOR_CARD,
                    bordercolor=COLOR_ERROR, lightcolor=COLOR_ERROR, darkcolor=COLOR_ERROR,
                    focuscolor=COLOR_ERROR, padding=(SPACE_LG, SPACE_SM),
                    font=body, borderwidth=1, relief='flat')
    style.map(STYLE_DANGER,
              background=[('disabled', COLOR_BORDER), ('pressed', COLOR_ERROR), ('active', COLOR_ERROR)],
              foreground=[('disabled', COLOR_TEXT_DISABLED), ('!disabled', COLOR_CARD)],
              bordercolor=[('disabled', COLOR_BORDER), ('active', COLOR_ERROR)])

    # 勾选与单选
    for name in ('TCheckbutton', 'TRadiobutton'):
        style.configure(name, background=COLOR_BG, foreground=COLOR_TEXT,
                        font=body, padding=(0, SPACE_XS))
        style.map(name, background=[('active', COLOR_BG), ('disabled', COLOR_BG)],
                  foreground=[('disabled', COLOR_TEXT_DISABLED), ('active', COLOR_TEXT)])

    # 页签
    style.configure('TNotebook', background=COLOR_CARD, bordercolor=COLOR_BORDER,
                    lightcolor=COLOR_CARD, darkcolor=COLOR_CARD,
                    tabmargins=(SPACE_SM, SPACE_XS, SPACE_SM, 0))
    style.configure('TNotebook.Tab', background=COLOR_BG, foreground=COLOR_TEXT_SECONDARY,
                    bordercolor=COLOR_BORDER, lightcolor=COLOR_BG, darkcolor=COLOR_BG,
                    padding=(SPACE_MD, SPACE_SM), font=body)
    style.map('TNotebook.Tab',
              background=[('selected', COLOR_CARD), ('active', COLOR_CANVAS_BG)],
              lightcolor=[('selected', COLOR_CARD), ('active', COLOR_BG)],
              darkcolor=[('selected', COLOR_CARD), ('active', COLOR_BG)],
              foreground=[('disabled', COLOR_TEXT_DISABLED), ('selected', COLOR_PRIMARY),
                          ('active', COLOR_TEXT)],
              font=[('selected', body_bold)])

    # 滚动条、进度条
    style.configure('TScrollbar', background=COLOR_BORDER, troughcolor=COLOR_BG,
                    bordercolor=COLOR_BG, arrowcolor=COLOR_TEXT_SECONDARY,
                    lightcolor=COLOR_BORDER, darkcolor=COLOR_BORDER)
    style.map('TScrollbar',
              background=[('disabled', COLOR_BG), ('pressed', COLOR_PRIMARY),
                          ('active', COLOR_TEXT_DISABLED)],
              arrowcolor=[('disabled', COLOR_TEXT_DISABLED)])
    style.configure('TProgressbar', troughcolor=COLOR_CANVAS_BG, background=COLOR_PRIMARY,
                    bordercolor=COLOR_BORDER, lightcolor=COLOR_PRIMARY, darkcolor=COLOR_PRIMARY)

    # 树形列表
    style.configure('Treeview', background=COLOR_CARD, fieldbackground=COLOR_CARD,
                    foreground=COLOR_TEXT, bordercolor=COLOR_BORDER,
                    rowheight=ROW_H, font=body)
    style.map('Treeview', background=[('selected', COLOR_PRIMARY)],
              foreground=[('selected', COLOR_CARD)])
    style.configure('Treeview.Heading', background=COLOR_BG, foreground=COLOR_TEXT_SECONDARY,
                    bordercolor=COLOR_BORDER, lightcolor=COLOR_BG, darkcolor=COLOR_BG,
                    relief='flat', padding=(SPACE_SM, SPACE_XS), font=body_bold)
    style.map('Treeview.Heading', background=[('active', COLOR_CANVAS_BG)],
              foreground=[('active', COLOR_TEXT)])

    return style


def make_font(kind, root=None):
    """按语义 kind 返回命名 Font 实例；同一 root 下同名 kind 复用同一实例。

    root 为 None 时使用 tkinter._default_root；仍无可用 root 时抛 RuntimeError。
    """
    if kind not in _FONT_KINDS:
        kind = 'body'
    r = root if root is not None else tk._default_root
    if r is None:
        raise RuntimeError('需要先创建主窗口（tk.Tk()）并调用 setup(root) 之后再取字体')
    key = (kind, id(r))
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        try:
            cached.actual()
            return cached
        except Exception:
            _FONT_CACHE.pop(key, None)
    if _FAMILIES_CACHE is None:
        _resolve_font_families(r)
    size, weight, is_mono = _FONT_KINDS[kind]
    family = FONT_FAMILY_MONO if is_mono else FONT_FAMILY_UI
    f = tkfont.Font(root=r, family=family, size=size, weight=weight)
    _FONT_CACHE[key] = f
    return f


def icon_glyph(name):
    """返回单色符号图标的字体字符；图标字体或名称不可用时返回空串。"""
    if _FAMILIES_CACHE is None:
        _resolve_font_families()
    fam = _icon_family()
    if not fam:
        return ''
    table = _GLYPHS_FLUENT if fam == 'Segoe Fluent Icons' else _GLYPHS_MDL2
    return table.get(name, '')


def icon_font(size=None, root=None):
    """渲染图标字形用的字体；图标字体不可用时回退 body 字体。

    root 为 None 时使用 tkinter._default_root；仍无可用 root 时抛 RuntimeError。
    """
    r = root if root is not None else tk._default_root
    if r is None:
        raise RuntimeError('需要先创建主窗口（tk.Tk()）并调用 setup(root) 之后再取字体')
    fam = _icon_family(r)
    if not fam:
        return make_font('body', root=r)
    if size is None:
        size = FONT_SIZE_SECTION
    key = (fam, size, id(r))
    cached = _ICON_FONT_CACHE.get(key)
    if cached is not None:
        try:
            cached.actual()
            return cached
        except Exception:
            _ICON_FONT_CACHE.pop(key, None)
    f = tkfont.Font(root=r, family=fam, size=size)
    _ICON_FONT_CACHE[key] = f
    return f


def _round_rect_points(x1, y1, x2, y2, radius):
    """生成平滑多边形圆角矩形的顶点序列。"""
    r = max(0, min(radius, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    return [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]


_CARD_REDRAW_DELAY_MS = 30
_CARD_SIZE_THRESHOLD = 2


class _CardView:
    """卡片外壳：Canvas 画圆角底板，内部嵌入 ttk.Frame 内容区。

    底板多边形与标题文字在初始化时创建一次，之后只做 coords/itemconfigure
    原地更新；Canvas 与内容区的 Configure 统一走单例去抖调度。
    """

    def __init__(self, master, title, padding, pack_opts):
        self.pad_x, self.pad_y = padding
        self.title = title
        self.title_font = make_font('section')
        self._after_id = None
        self._last_key = None
        self._req_h = None
        self._win_w = None
        self._win_h = None
        self._fill = False
        self.canvas = tk.Canvas(master, bg=COLOR_BG, highlightthickness=0, bd=0,
                                width=1, height=1)
        self.inner = ttk.Frame(self.canvas, style=STYLE_CARD)
        self.inner._card_view = self
        self._poly = self.canvas.create_polygon(
            _round_rect_points(1, 1, 2, 2, RADIUS_CARD),
            fill=COLOR_CARD, outline=COLOR_BORDER, width=1,
            smooth=True, splinesteps=8, tags='deco')
        self._win = self.canvas.create_window(0, 0, window=self.inner, anchor='nw')
        self._title_item = None
        if self.title:
            self._title_item = self.canvas.create_text(
                self.pad_x, self.pad_y, anchor='nw', text=self.title,
                fill=COLOR_TEXT, font=self.title_font.name, tags='deco')
        self.canvas.bind('<Configure>', self._on_configure)
        self.inner.bind('<Configure>', self._on_configure)
        self.canvas.pack(**pack_opts)
        self._redraw(force=True)

    def _on_configure(self, _event=None):
        self._schedule()

    def _schedule(self):
        if self._after_id is not None:
            try:
                self.canvas.after_cancel(self._after_id)
            except Exception:
                pass
        try:
            self._after_id = self.canvas.after(_CARD_REDRAW_DELAY_MS, self._run_redraw)
        except Exception:
            self._after_id = None

    def _run_redraw(self):
        self._after_id = None
        try:
            if not self.canvas.winfo_exists():
                return
            self._redraw()
        except Exception:
            pass

    def _redraw(self, force=False):
        w = self.canvas.winfo_width()
        if w <= 1:
            w = 1
        inner_w = max(w - 2 * self.pad_x, 1)
        top = self.pad_y
        if self.title:
            top += self.title_font.metrics('linespace') + SPACE_SM
        req_inner_h = max(self.inner.winfo_reqheight(), 1)
        h_req = top + req_inner_h + self.pad_y
        actual_h = self.canvas.winfo_height()
        base_h = max(h_req, actual_h if actual_h > 1 else 0)
        win_h = max(1, base_h - top - SPACE_MD) if self._fill else 0
        key = (w, base_h, inner_w, win_h)
        if not force and self._last_key is not None:
            lw, lh, liw, lwh = self._last_key
            if (abs(w - lw) < _CARD_SIZE_THRESHOLD
                    and abs(base_h - lh) < _CARD_SIZE_THRESHOLD
                    and abs(inner_w - liw) < _CARD_SIZE_THRESHOLD
                    and abs(win_h - lwh) < _CARD_SIZE_THRESHOLD):
                return
        self._last_key = key
        # 先让底板覆盖新尺寸，再调整内嵌窗口，最后才改 Canvas 请求高度，
        # 任意中间帧都不会出现白色直角盖住旧圆角或底板缺失。
        self.canvas.coords(self._poly, *_round_rect_points(
            1, 1, max(w - 1, 2), max(base_h - 1, 2), RADIUS_CARD))
        if self._win_w != inner_w:
            self._win_w = inner_w
            self.canvas.itemconfigure(self._win, width=inner_w)
        self.canvas.coords(self._win, self.pad_x, top)
        if self._fill and (self._win_h is None or abs(win_h - self._win_h) > 1):
            self._win_h = win_h
            self.canvas.itemconfigure(self._win, height=win_h)
        if self._req_h is None or abs(h_req - self._req_h) > 1:
            self._req_h = h_req
            self.canvas.configure(height=h_req)


def card(master, title=None, padding=None, **kw):
    """创建圆角卡片，返回嵌入卡片内的内容 ttk.Frame。

    外层 Canvas 以 pack 方式放入 master，kw 作为 pack 选项传入（默认 fill='x'）；
    返回的内容区 Frame 供调用方继续 pack/grid 子控件。
    """
    if padding is None:
        padding = (SPACE_LG, SPACE_MD)
    pack_opts = {'fill': 'x', 'expand': False}
    pack_opts.update(kw)
    view = _CardView(master, title, padding, pack_opts)
    return view.inner


def fill_card_vertically(inner):
    """让卡片内容区在竖直方向跟随外层 Canvas 铺满（幂等、异常静默）。

    inner 必须是 card() 返回的内容区；传入其它对象时安全返回不做任何事。
    """
    try:
        view = getattr(inner, '_card_view', None)
        canvas = getattr(view, 'canvas', None)
        if not isinstance(canvas, tk.Canvas):
            return
        if getattr(canvas, '_fill_bound', False):
            return
        canvas._fill_bound = True
        view._fill = True
        view._redraw(force=True)
    except Exception:
        return


def field_row(parent, label, widget_factory, hint=None, label_width=12,
              card=True, hint_position='below') -> ttk.Frame:
    """一行表单：右对齐标签 + 控件 + 可选提示，返回该行 Frame。

    第三个参数 widget_factory 必须是可调用对象，签名为 factory(master) -> widget，
    由 field_row 以本行 Frame 作为 master 调用它，从而保证控件落在本行内。
    行内统一使用 grid 布局；card 为 True 时行与标签/提示使用卡片白底，
    为 False 时使用页面底色。hint_position 为 'below' 时提示放在控件下方第二行，
    为 'right' 时提示与控件同一行、放在控件右侧并自动换行。
    返回的 row 不会自动 pack/grid 到 parent，由调用方自行决定布局方式，
    因此 parent 用 pack 或 grid 管理都可以。
    """
    if not callable(widget_factory):
        raise TypeError('field_row 的第三个参数需要是控件工厂，例如 lambda m: ttk.Entry(m)')
    row = ttk.Frame(parent, style=STYLE_CARD) if card else ttk.Frame(parent)
    label_style = STYLE_CARD_FIELD if card else STYLE_FIELD
    hint_style = STYLE_CARD_HINT if card else STYLE_HINT
    if label is not None:
        ttk.Label(row, text=label, style=label_style, width=label_width,
                  anchor='e').grid(row=0, column=0, sticky='e', padx=(0, SPACE_SM))
    widget = widget_factory(row)
    if getattr(widget, 'master', None) is not row:
        raise ValueError('field_row 的控件工厂必须使用传入的 master 创建控件，'
                         '例如 lambda m: ttk.Entry(m)')
    widget.grid(row=0, column=1, sticky='w')
    row.columnconfigure(1, weight=1)
    if hint:
        if hint_position == 'right':
            hint_label = ttk.Label(row, text=hint, style=hint_style, anchor='w',
                                   justify='left', wraplength=SPACE_XXL * 8)
            hint_label.grid(row=0, column=2, sticky='w', padx=(SPACE_SM, SPACE_SM))
            tooltip(hint_label, hint)
        else:
            ttk.Label(row, text=hint, style=hint_style, anchor='w', justify='left',
                      wraplength=SPACE_XXL * 12).grid(
                row=1, column=1, sticky='w', padx=(0, SPACE_SM), pady=(SPACE_XS, 0))
    return row


def tooltip(widget, text, delay_ms=400):
    """悬停提示：延迟弹出无边框 Toplevel，白底 + 边框 + 9pt。"""
    state = {'after': None, 'tip': None}

    def _hide(_event=None):
        if state['after'] is not None:
            try:
                widget.after_cancel(state['after'])
            except Exception:
                pass
            state['after'] = None
        if state['tip'] is not None:
            try:
                state['tip'].withdraw()
            except Exception:
                pass

    def _show():
        state['after'] = None
        tip = state['tip']
        if tip is None:
            tip = tk.Toplevel(widget)
            tip.withdraw()
            tip.overrideredirect(True)
            tip.attributes('-topmost', True)
            border = tk.Frame(tip, bg=COLOR_BORDER, padx=1, pady=1)
            border.pack(fill='both', expand=True)
            tk.Label(border, text=text, bg=COLOR_CARD, fg=COLOR_TEXT,
                     font=make_font('hint').name, padx=SPACE_SM, pady=SPACE_XS,
                     justify='left').pack()
            state['tip'] = tip
        tip.update_idletasks()
        x = widget.winfo_rootx() + widget.winfo_width() // 2
        y = widget.winfo_rooty() + widget.winfo_height() + SPACE_XS
        tw, th = tip.winfo_reqwidth(), tip.winfo_reqheight()
        x = min(x, max(widget.winfo_screenwidth() - tw, 0))
        if y + th > widget.winfo_screenheight():
            y = max(widget.winfo_rooty() - th - SPACE_XS, 0)
        tip.geometry('+%d+%d' % (x, y))
        tip.deiconify()

    def _schedule(_event=None):
        _hide()
        state['after'] = widget.after(delay_ms, _show)

    widget.bind('<Enter>', _schedule, add='+')
    widget.bind('<Leave>', _hide, add='+')
    widget.bind('<ButtonPress>', _hide, add='+')
    widget.bind('<Destroy>', _hide, add='+')


def empty_state(parent, title, hint, glyph='image', action=None, card=False):
    """空状态占位：居中图标 + 标题 + 次要说明 + 可选主操作按钮。

    card 为 True 时内部容器与文字使用卡片白底样式（Card.TFrame / CardSection /
    CardHint），为 False 时沿用页面底色样式。
    """
    frame = ttk.Frame(parent, style=STYLE_CARD) if card else ttk.Frame(parent)
    body = ttk.Frame(frame, style=STYLE_CARD) if card else ttk.Frame(frame)
    body.pack(expand=True)

    glyph_char = icon_glyph(glyph) if glyph else ''
    if glyph_char:
        tk.Label(body, text=glyph_char, font=icon_font(FONT_SIZE_TITLE * 2).name,
                 bg=COLOR_CARD if card else COLOR_BG, fg=COLOR_TEXT_DISABLED).pack(
            pady=(0, SPACE_SM))
    ttk.Label(body, text=title,
              style=STYLE_CARD_SECTION if card else STYLE_SECTION,
              anchor='center').pack()
    if hint:
        ttk.Label(body, text=hint, style=STYLE_CARD_HINT if card else STYLE_HINT,
                  anchor='center', justify='center',
                  wraplength=SPACE_XXL * 12).pack(pady=(SPACE_XS, 0))
    if action:
        text, callback = action
        ttk.Button(body, text=text, command=callback,
                   style=STYLE_PRIMARY).pack(pady=(SPACE_LG, 0))
    return frame


def configure_text_tags(text_widget):
    """为日志/详情 tk.Text 配置语义标签。"""
    text_widget.tag_configure('title', font=make_font('section').name,
                              foreground=COLOR_TEXT)
    text_widget.tag_configure('section', font=make_font('subtitle').name,
                              foreground=COLOR_TEXT)
    text_widget.tag_configure('success', foreground=COLOR_SUCCESS)
    text_widget.tag_configure('warning', foreground=COLOR_WARNING)
    text_widget.tag_configure('error', foreground=COLOR_ERROR,
                              font=make_font('body_bold').name)
    text_widget.tag_configure('info', foreground=COLOR_INFO)
    text_widget.tag_configure('muted', foreground=COLOR_TEXT_SECONDARY,
                              font=make_font('hint').name)
    text_widget.tag_configure('mono', font=make_font('mono').name)
    text_widget.tag_configure('value', font=make_font('mono_bold').name,
                              foreground=COLOR_PRIMARY)
    text_widget.tag_configure('timestamp', foreground=COLOR_TEXT_SECONDARY,
                              font=make_font('hint').name)


def segmented(parent, options, variable=None, command=None):
    """分段按钮组：选中项主色按钮、未选中描边样式，支持左右方向键。"""
    frame = ttk.Frame(parent)
    values = [val for val, _ in options]
    if variable is None:
        variable = tk.StringVar(master=parent,
                                value=values[0] if values else '')
    frame.variable = variable
    buttons = []

    def _refresh():
        current = variable.get()
        for btn, val in zip(buttons, values):
            if not btn.winfo_exists():
                return
            btn.configure(style=STYLE_PRIMARY if val == current else STYLE_SECONDARY)

    def _select(val):
        if variable.get() != val:
            variable.set(val)
        _refresh()
        if command is not None:
            command(val)

    def _on_key(_event, index, delta):
        if not buttons:
            return 'break'
        target = (index + delta) % len(buttons)
        _select(values[target])
        buttons[target].focus_set()
        return 'break'

    for i, (val, text) in enumerate(options):
        btn = ttk.Button(frame, text=text, style=STYLE_SECONDARY,
                         command=lambda v=val: _select(v))
        btn.pack(side='left', padx=(0 if i == 0 else SPACE_XS, 0))
        btn.bind('<Left>', lambda e, idx=i: _on_key(e, idx, -1))
        btn.bind('<Right>', lambda e, idx=i: _on_key(e, idx, 1))
        buttons.append(btn)

    try:
        variable.trace_add('write', lambda *_a: _refresh())
    except Exception:
        pass
    _refresh()
    return frame
