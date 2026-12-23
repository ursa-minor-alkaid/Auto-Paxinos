# -*- coding: utf-8 -*-
"""图片查看器组件（tkinter）。

独立的图像浏览控件，供 Paxinos GUI 的查找结果与标注图两个显示框共用：
- 顶部标题行（标题）与工具栏：翻页组（上一页 / 下一页 / 计数）、
  缩放组（缩小 / 放大 / 适应窗口 / 1:1 / 缩放比例）、定位组（下一个标签）
- 画布：左键拖拽平移，滚轮垂直滚动，Shift+滚轮水平滚动，Ctrl+滚轮以光标为中心缩放
- 翻页保持当前缩放比例；item 提供 focus 时自动把该点置于可视区中心
- 标注点用主题色描边，当前选中的标签点用警示色加粗描边
- loader 懒加载，按 index 缓存最近 3 张 PIL 图像
- 仅可在 Tk 主线程调用（包括 loader）
"""
from __future__ import annotations

from collections import OrderedDict

import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

import gui_theme
from gui_theme import (
    COLOR_BORDER,
    COLOR_CANVAS_BG,
    COLOR_CARD,
    COLOR_PRIMARY,
    COLOR_TEXT_DISABLED,
    COLOR_WARNING,
    CONTROL_H,
    FONT_SIZE_BODY,
    SPACE_MD,
    SPACE_SM,
    SPACE_XS,
    STYLE_CARD,
    STYLE_CARD_HINT,
    STYLE_CARD_SECTION,
    STYLE_SECONDARY,
)

_MIN_SCALE = 0.25
_MAX_SCALE = 8.0
_ZOOM_STEP = 1.25
_CACHE_SIZE = 3
_COMPACT_BAR_WIDTH = 720
_NO_IMAGE_HINT = '该项没有图片'
_FAIL_PREFIX = '该页渲染失败：'
_FAIL_TITLE_SUFFIX = '（渲染失败）'
_EMPTY_TITLE = '暂无图片'
_FAIL_EMPTY_TITLE = '图片渲染失败'

# 标记点绘制参数（屏幕像素）
_FOCUS_RADIUS = 10
_LABEL_RADIUS = 5
_LABEL_RADIUS_ACTIVE = 7

# 布局/渲染去抖与阈值
_MIN_CANVAS_H = 180
_CONFIGURE_DEBOUNCE_MS = 60
_BAR_DEBOUNCE_MS = 30
_TITLE_DEBOUNCE_MS = 50
_LAYOUT_WIDTH_TOL = 2
_SCROLLBAR_HYST = 2
_GEOM_TOL = 4


def _clamp(value, low, high):
    return max(low, min(high, value))


class ImageViewer(ttk.Frame):
    """带工具栏的图片查看器。"""

    def __init__(self, master, empty_hint='无图片', on_index_change=None, **kw):
        kw.setdefault('style', STYLE_CARD)
        super().__init__(master, **kw)
        self._empty_hint = empty_hint
        self._on_index_change = on_index_change

        self._items = []
        self._index = -1
        self._pil = None
        self._photo = None
        self._img_id = None
        self._disp_size = (0, 0)
        self._disp_scale = 1.0
        self._photo_key = None
        self._scale = 1.0
        self._center = None
        self._label_cursor = -1
        self._refit_pending = False
        self._auto_fit = False
        self._drag = None
        self._loader_cache = OrderedDict()
        self._placeholder = None
        self._render_failed = False
        self._label_points = []
        self._focus_point = None
        self._empty_key = None
        self._empty_visible = False
        self._title_full = ''
        self._title_label = None
        self._title_width = None
        self._bar_layout_key = None
        self._bar_height = None
        self._bar_width = None
        self._compact = False
        self._layout_pending = False
        self._layout_busy = False
        self._bar_dirty = False
        self._bar_job = None
        self._title_job = None
        self._configure_job = None
        self._pending_canvas_size = None
        self._sb_job = None
        self._render_job = None
        self._hbar_visible = False
        self._vbar_visible = False
        self._sb_expected_size = None

        # 字体显式指定 root=self，避免无 default root 时抛错；取不到时退化为默认字体
        self._body_font = self._load_font('body')
        self._title_font = self._load_font('section')
        try:
            self._icon_font = gui_theme.icon_font(FONT_SIZE_BODY, root=self)
        except Exception:
            self._icon_font = None
        linespace = None
        if self._body_font is not None:
            try:
                linespace = int(self._body_font.metrics('linespace'))
            except Exception:
                linespace = None
        if linespace:
            self._btn_pad_y = max(SPACE_XS, int((CONTROL_H - linespace) // 2))
        else:
            self._btn_pad_y = SPACE_SM

        self._build_widgets()
        self._render()
        self._update_toolbar()

    # ---------------- 界面 ----------------
    def _load_font(self, kind):
        try:
            return gui_theme.make_font(kind, root=self)
        except Exception:
            return None

    def _make_button(self, parent, text, glyph_name, command):
        """统一风格的工具栏按钮；图标可用时叠加图标字符，否则只显示文字。"""
        btn = ttk.Button(parent, text=text, style=STYLE_SECONDARY, command=command,
                         padding=(SPACE_SM, self._btn_pad_y))
        glyph = ''
        if glyph_name:
            try:
                glyph = gui_theme.icon_glyph(glyph_name)
            except Exception:
                glyph = ''
        if glyph and self._icon_font is not None:
            glyph_w = self._icon_font.measure(glyph)
            btn._glyph_w = glyph_w
            btn.configure(padding=(SPACE_XS + glyph_w + SPACE_XS, self._btn_pad_y,
                                   SPACE_SM, self._btn_pad_y))
            lbl = tk.Label(btn, text=glyph, font=self._icon_font, bg=COLOR_CARD,
                           fg=COLOR_PRIMARY, bd=0, padx=0, pady=0, highlightthickness=0)
            btn._glyph_label = lbl
            self._sync_button_glyph(btn, False)

            def _enter(_event, b=btn, gl=lbl):
                if not b.instate(['disabled']):
                    gl.configure(bg=COLOR_CARD)

            def _leave(_event, b=btn, gl=lbl):
                if not b.instate(['disabled']):
                    gl.configure(bg=COLOR_CARD)

            def _click(_event, b=btn):
                b.invoke()

            btn.bind('<Enter>', _enter, add='+')
            btn.bind('<Leave>', _leave, add='+')
            lbl.bind('<Enter>', _enter, add='+')
            lbl.bind('<Leave>', _leave, add='+')
            lbl.bind('<Button-1>', _click)
        return btn

    def _set_btn_state(self, btn, state):
        btn.configure(state=state)
        lbl = getattr(btn, '_glyph_label', None)
        if lbl is not None:
            try:
                if state == 'disabled':
                    lbl.configure(bg=COLOR_CARD, fg=COLOR_TEXT_DISABLED)
                else:
                    lbl.configure(bg=COLOR_CARD, fg=COLOR_PRIMARY)
            except Exception:
                pass

    def _build_widgets(self):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1, minsize=_MIN_CANVAS_H + SPACE_MD)

        # 标题行：样式随主题（section 字号加粗，白底），过长省略并用 tooltip 显示全名
        self._title_holder = ttk.Frame(self, style=STYLE_CARD)
        self._title_holder.grid(row=0, column=0, sticky='we',
                                padx=SPACE_MD, pady=(SPACE_MD, SPACE_SM))
        self._title_holder.bind('<Configure>', self._on_title_configure)

        # 工具栏：按钮不预先定位，由 _layout_toolbar 按可用宽度逐项换行（组内可拆行）
        self._bar = bar = ttk.Frame(self, style=STYLE_CARD)
        bar.grid(row=1, column=0, sticky='we', padx=SPACE_MD, pady=(0, SPACE_SM))
        bar.bind('<Configure>', self._on_bar_configure, add='+')

        # 翻页组
        self._prev_btn = self._make_button(bar, '上一页', 'prev', lambda: self._step(-1))
        self._next_btn = self._make_button(bar, '下一页', 'next', lambda: self._step(1))
        self._count_var = tk.StringVar(value='0 / 0')
        self._count_label = ttk.Label(bar, textvariable=self._count_var, anchor='e',
                                      style=STYLE_CARD_HINT)

        # 缩放组
        self._zoom_out_btn = self._make_button(bar, '缩小', 'zoom_out', self._zoom_out)
        self._zoom_in_btn = self._make_button(bar, '放大', 'zoom_in', self._zoom_in)
        self._fit_btn = self._make_button(bar, '适应窗口', 'fit', self.fit)
        self._one_btn = self._make_button(bar, '1:1', '', self._zoom_one)
        self._zoom_var = tk.StringVar(value='100%')
        self._zoom_label = ttk.Label(bar, textvariable=self._zoom_var, anchor='e',
                                     style=STYLE_CARD_HINT)

        # 定位组
        self._label_btn = self._make_button(bar, '下一个标签', 'target', self._on_next_label)

        # 画布区
        area = self._area = ttk.Frame(self, style=STYLE_CARD)
        area.grid(row=2, column=0, sticky='nsew', padx=SPACE_MD, pady=(0, SPACE_MD))
        area.columnconfigure(0, weight=1)
        area.rowconfigure(0, weight=1, minsize=_MIN_CANVAS_H)

        self.canvas = tk.Canvas(area, bg=COLOR_CANVAS_BG, bd=0, highlightthickness=1,
                                highlightbackground=COLOR_BORDER, highlightcolor=COLOR_PRIMARY,
                                height=_MIN_CANVAS_H, takefocus=1)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        self._vbar = ttk.Scrollbar(area, orient='vertical', command=self.canvas.yview)
        self._vbar.grid(row=0, column=1, sticky='ns')
        self._vbar.grid_remove()
        self._hbar = ttk.Scrollbar(area, orient='horizontal', command=self.canvas.xview)
        self._hbar.grid(row=1, column=0, sticky='ew')
        self._hbar.grid_remove()
        self.canvas.configure(xscrollcommand=self._hbar.set, yscrollcommand=self._vbar.set)

        # 空状态覆盖层（与画布同格，有图时隐藏；不参与 area 的尺寸请求）
        self._empty_wrap = tk.Frame(area, bg=COLOR_CARD, width=1, height=1)
        self._empty_wrap.grid(row=0, column=0, sticky='nsew')
        self._empty_wrap.grid_propagate(False)
        self._empty_wrap.grid_remove()

        self.canvas.bind('<ButtonPress-1>', self._on_press)
        self.canvas.bind('<B1-Motion>', self._on_drag)
        self.canvas.bind('<ButtonRelease-1>', self._on_release)
        self.canvas.bind('<Control-MouseWheel>', self._on_ctrl_wheel)
        self.canvas.bind('<Shift-MouseWheel>', self._on_shift_wheel)
        self.canvas.bind('<MouseWheel>', self._on_wheel)
        self.canvas.bind('<Left>', self._on_key_left)
        self.canvas.bind('<Right>', self._on_key_right)
        self.canvas.bind('<Configure>', self._on_configure)

    def _set_title(self, title):
        title = title or ''
        if title == self._title_full and (self._title_label is not None or not title):
            return
        self._title_full = title
        self._title_label = None
        for child in self._title_holder.winfo_children():
            child.destroy()
        if not title:
            return
        lbl = ttk.Label(self._title_holder, text=title, style=STYLE_CARD_SECTION, anchor='w')
        lbl.pack(fill='x', expand=True)
        self._title_label = lbl
        try:
            gui_theme.tooltip(lbl, title)
        except Exception:
            pass
        self._apply_title_ellipsis()

    def _on_title_configure(self, event):
        if event.widget is not self._title_holder:
            return
        width = event.width
        if width == self._title_width:
            return
        self._title_width = width
        self._cancel_job('_title_job')
        try:
            self._title_job = self.after(_TITLE_DEBOUNCE_MS, self._run_title_ellipsis)
        except Exception:
            self._title_job = None

    def _run_title_ellipsis(self):
        self._title_job = None
        try:
            if self.winfo_exists():
                self._apply_title_ellipsis()
        except Exception:
            pass

    def _apply_title_ellipsis(self):
        lbl = self._title_label
        if lbl is None:
            return
        try:
            if not lbl.winfo_exists():
                return
        except Exception:
            return
        text = self._title_full
        avail = self._title_holder.winfo_width()
        if avail <= SPACE_XS:
            shown = text if len(text) <= 40 else text[:40] + '…'
        elif self._title_font is not None:
            shown = self._fit_text(text, avail - 2 * SPACE_XS)
        else:
            shown = text if len(text) <= 40 else text[:40] + '…'
        if str(lbl.cget('text')) != shown:
            lbl.configure(text=shown)

    def _fit_text(self, text, max_px):
        font = self._title_font
        if font is None or max_px <= 0:
            return text
        try:
            if font.measure(text) <= max_px:
                return text
            ell = '…'
            lo, hi = 0, len(text)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if font.measure(text[:mid] + ell) <= max_px:
                    lo = mid
                else:
                    hi = mid - 1
            return (text[:lo] + ell) if lo > 0 else ell
        except Exception:
            return text

    def _show_empty_state(self):
        title = _FAIL_EMPTY_TITLE if self._render_failed else _EMPTY_TITLE
        hint = self._placeholder if self._placeholder is not None else self._empty_hint
        key = (title, hint)
        if key != self._empty_key:
            self._empty_key = key
            for child in self._empty_wrap.winfo_children():
                child.destroy()
            try:
                frame = gui_theme.empty_state(self._empty_wrap, title, hint,
                                              glyph='image', card=True)
                frame.pack(fill='both', expand=True)
            except Exception:
                ttk.Label(self._empty_wrap, text=hint or title, style=STYLE_CARD_HINT,
                          anchor='center', justify='center').pack(fill='both', expand=True)
        if not self._empty_visible:
            self._empty_visible = True
            self._empty_wrap.grid(row=0, column=0, sticky='nsew')
            self._empty_wrap.lift()

    def _hide_empty_state(self):
        if self._empty_visible:
            self._empty_visible = False
            self._empty_wrap.grid_remove()

    def _cancel_job(self, name):
        job = getattr(self, name, None)
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
            setattr(self, name, None)

    def _schedule_bar_layout(self):
        if self._bar_job is not None:
            return
        try:
            self._bar_job = self.after(_BAR_DEBOUNCE_MS, self._flush_bar_layout)
        except Exception:
            self._bar_job = None

    def _on_bar_configure(self, event):
        if event.widget is not self._bar:
            return
        self._cancel_job('_bar_job')
        self._schedule_bar_layout()

    def _flush_bar_layout(self):
        self._bar_job = None
        try:
            if not self.winfo_exists():
                return
            if self._configure_job is not None:
                # 窗口缩放中：等画布去抖渲染完成后再统一换行
                self._schedule_bar_layout()
                return
            width = self._bar.winfo_width()
            if width <= 1:
                return
            if (not self._bar_dirty and self._bar_width is not None
                    and abs(width - self._bar_width) <= _LAYOUT_WIDTH_TOL):
                return
            self._bar_dirty = False
            self._layout_toolbar(width)
        except Exception:
            pass

    def _button_padding(self, btn, compact):
        """窄宽度下收紧按钮内边距，文字与图标保留。"""
        pad_y = max(2, self._btn_pad_y - 2) if compact else self._btn_pad_y
        if getattr(btn, '_glyph_label', None) is not None:
            glyph_w = getattr(btn, '_glyph_w', 0)
            right = SPACE_XS if compact else SPACE_SM
            return (SPACE_XS + glyph_w + SPACE_XS, pad_y, right, pad_y)
        pad = SPACE_XS if compact else SPACE_SM
        return (pad, pad_y)

    def _sync_button_glyph(self, btn, compact):
        """图标位置随按钮 padding 同步，避免 compact 切换后与文字错位。"""
        lbl = getattr(btn, '_glyph_label', None)
        if lbl is None:
            return
        pad = self._button_padding(btn, compact)
        glyph_w = getattr(btn, '_glyph_w', 0)
        x = max(0, pad[0] - glyph_w - SPACE_XS)
        try:
            lbl.place_configure(x=x, rely=0.5, anchor='w')
        except Exception:
            pass

    @staticmethod
    def _invalidate_req(widget):
        try:
            widget._layout_req = None
        except Exception:
            pass

    @staticmethod
    def _widget_req(widget):
        req = getattr(widget, '_layout_req', None)
        if req is None:
            req = (widget.winfo_reqwidth(), widget.winfo_reqheight())
            try:
                widget._layout_req = req
            except Exception:
                pass
        return req

    def _layout_toolbar(self, width=None):
        """按工具栏可用宽度逐项自动换行；组内按钮放不下时拆到多行。"""
        if self._layout_busy:
            return
        self._layout_busy = True
        try:
            bar = self._bar
            if width is None or width <= 1:
                width = bar.winfo_width()
            if width <= 1:
                return
            width = int(width)
            if self._bar_width is not None and abs(width - self._bar_width) <= _LAYOUT_WIDTH_TOL:
                width = self._bar_width
            else:
                self._bar_width = width
            compact = width < _COMPACT_BAR_WIDTH
            if compact != self._compact:
                self._compact = compact
                for btn in (self._prev_btn, self._next_btn, self._zoom_out_btn,
                            self._zoom_in_btn, self._fit_btn, self._one_btn,
                            self._label_btn):
                    btn.configure(padding=self._button_padding(btn, compact))
                    self._invalidate_req(btn)
                    self._sync_button_glyph(btn, compact)
            groups = (
                (self._prev_btn, self._next_btn, self._count_label),
                (self._zoom_out_btn, self._zoom_in_btn, self._fit_btn,
                 self._one_btn, self._zoom_label),
                (self._label_btn,),
            )
            items = []
            for gi, group in enumerate(groups):
                for widget in group:
                    w, h = self._widget_req(widget)
                    items.append((widget, gi, w, h))
            key = (width, compact,
                   tuple(item[2] for item in items),
                   tuple(item[3] for item in items))
            if key == self._bar_layout_key:
                return
            self._bar_layout_key = key
            rows = []
            row = []
            x = 0
            for widget, gi, w, h in items:
                if row:
                    gap = SPACE_MD if gi != row[-1][1] else SPACE_XS
                    if x + gap + w > width:
                        rows.append(row)
                        row = []
                        x = 0
                    else:
                        x += gap
                row.append((widget, gi, x, w, h))
                x += w
            if row:
                rows.append(row)
            y = 0
            for r, row in enumerate(rows):
                if r > 0:
                    same_group = row[0][1] == rows[r - 1][-1][1]
                    y += SPACE_XS if (same_group or compact) else SPACE_SM
                row_h = max(cell[4] for cell in row)
                for widget, _gi, cx, _w, h in row:
                    widget.place(x=cx, y=y + (row_h - h) // 2)
                y += row_h
            if y != self._bar_height:
                self._bar_height = y
                bar.configure(height=y)
        except Exception:
            pass
        finally:
            self._layout_busy = False

    def _deferred_layout(self):
        self._layout_pending = False
        try:
            if self.winfo_exists():
                self._layout_toolbar(self._bar.winfo_width())
        except Exception:
            pass

    def _sync_scrollbars(self, overflow_h, overflow_v):
        """仅在内容超出可视区时显示滚动条；状态翻转带 ≥2px 滞回，经 after_idle 切换。"""
        try:
            need_h = overflow_h > (0 if self._hbar_visible else _SCROLLBAR_HYST)
            need_v = overflow_v > (0 if self._vbar_visible else _SCROLLBAR_HYST)
            changed = False
            if need_h != self._hbar_visible:
                self._hbar_visible = need_h
                changed = True
            if need_v != self._vbar_visible:
                self._vbar_visible = need_v
                changed = True
            if changed and self._sb_job is None:
                self._sb_job = self.after_idle(self._apply_scrollbars)
        except Exception:
            pass

    def _apply_scrollbars(self):
        self._sb_job = None
        try:
            if not self.winfo_exists():
                return
            area_w = self._area.winfo_width()
            area_h = self._area.winfo_height()
            vbar_w = self._vbar.winfo_reqwidth() if self._vbar_visible else 0
            hbar_h = self._hbar.winfo_reqheight() if self._hbar_visible else 0
            toggled = False
            for bar, visible in ((self._hbar, self._hbar_visible),
                                 (self._vbar, self._vbar_visible)):
                if visible:
                    if not bar.winfo_manager():
                        bar.grid()
                        toggled = True
                elif bar.winfo_manager():
                    bar.grid_remove()
                    toggled = True
            if toggled and area_w > 1 and area_h > 1:
                self._sb_expected_size = (area_w - vbar_w, area_h - hbar_h)
        except Exception:
            pass

    # ---------------- 公共接口 ----------------
    @property
    def index(self) -> int:
        return self._index

    @property
    def count(self) -> int:
        return len(self._items)

    def set_items(self, items, start=0) -> None:
        self._reset()
        self._items = list(items)
        if not self._items:
            self._render()
            self._update_toolbar()
            return
        self._refit_pending = True
        self._auto_fit = True
        start = int(start)
        if start < 0:
            start = 0
        elif start >= len(self._items):
            start = len(self._items) - 1
        self.show(start)

    def show(self, index) -> None:
        if not self._items:
            self.clear()
            return
        index = int(_clamp(int(index), 0, len(self._items) - 1))
        # 同一 index 重复 show 不触发回调是有意为之：契约是翻页时回调
        changed = index != self._index
        item = self._items[index]

        pil, error, cacheable = self._resolve_image(index, item)

        # 先算好目标状态，再一次性提交，避免 loader 失败留下半更新状态
        new_scale = self._scale
        new_center = self._center
        new_refit_pending = self._refit_pending
        new_focus = None
        if pil is not None:
            if new_refit_pending:
                fs = self._fit_scale(pil)
                if fs is not None:
                    new_scale = fs
                    new_refit_pending = False
            new_scale = _clamp(new_scale, _MIN_SCALE, _MAX_SCALE)
            focus = item.get('focus')
            if focus is not None:
                new_focus = (float(focus[0]), float(focus[1]))
                new_center = new_focus
            elif new_center is None:
                new_center = (pil.width / 2.0, pil.height / 2.0)
            else:
                new_center = (_clamp(new_center[0], 0.0, float(pil.width)),
                              _clamp(new_center[1], 0.0, float(pil.height)))

        if pil is not None:
            placeholder = None
        elif error is not None:
            placeholder = _FAIL_PREFIX + error
        else:
            placeholder = _NO_IMAGE_HINT

        self._index = index
        self._pil = pil
        self._placeholder = placeholder
        self._render_failed = error is not None
        self._scale = new_scale
        self._center = new_center
        self._refit_pending = new_refit_pending
        self._focus_point = new_focus
        self._label_points = list(item.get('label_points') or [])
        self._label_cursor = -1
        self._drag = None
        try:
            self._render()
        except Exception as exc:
            # 图像本身无法渲染时同样退化为失败占位，保持状态自洽
            self._pil = None
            self._render_failed = True
            self._placeholder = _FAIL_PREFIX + self._error_summary(exc)
            self._render()
        else:
            if cacheable and pil is not None:
                self._cache_put(index, pil)
        self._update_toolbar()
        if changed and self._on_index_change is not None:
            self._on_index_change(index, item)

    def clear(self) -> None:
        self._reset()
        self._render()
        self._update_toolbar()

    def focus_to(self, x_px, y_px) -> None:
        if self._index < 0 or self._pil is None:
            return
        self._auto_fit = False
        self._center = (float(x_px), float(y_px))
        self._focus_point = self._center
        self._position_view()

    def fit(self) -> None:
        if self._index < 0 or self._pil is None:
            return
        self._apply_fit()

    # ---------------- 内部状态 ----------------
    def _reset(self):
        self._items = []
        self._index = -1
        self._pil = None
        self._disp_size = (0, 0)
        self._disp_scale = 1.0
        self._photo_key = None
        self._scale = 1.0
        self._center = None
        self._label_cursor = -1
        self._refit_pending = False
        self._auto_fit = False
        self._drag = None
        self._placeholder = None
        self._render_failed = False
        self._label_points = []
        self._focus_point = None
        self._empty_key = None
        self._cancel_job('_render_job')
        self._loader_cache.clear()

    def _get_pil(self, index):
        pil, _error, cacheable = self._resolve_image(index, self._items[index])
        if cacheable and pil is not None:
            self._cache_put(index, pil)
        return pil

    def _resolve_image(self, index, item):
        """解析图像，返回 (pil, error, cacheable)；loader 异常不得向外传播。"""
        img = item.get('image')
        if img is not None:
            return img, None, False
        loader = item.get('loader')
        if loader is None:
            return None, None, False
        if index in self._loader_cache:
            img = self._loader_cache.pop(index)
            self._loader_cache[index] = img
            return img, None, False
        try:
            img = loader()
        except Exception as exc:
            return None, self._error_summary(exc), False
        if img is None:
            return None, 'loader 返回 None', False
        return img, None, True

    @staticmethod
    def _error_summary(exc):
        msg = str(exc).strip()
        return msg or type(exc).__name__

    def _cache_put(self, index, img):
        self._loader_cache.pop(index, None)
        self._loader_cache[index] = img
        while len(self._loader_cache) > _CACHE_SIZE:
            self._loader_cache.popitem(last=False)

    def _step(self, delta):
        if not self._items:
            return
        self.show(self._index + delta)

    def _apply_fit(self):
        if self._index < 0 or self._pil is None:
            return
        self._auto_fit = True
        fs = self._fit_scale(self._pil)
        self._refit_pending = fs is None
        if fs is not None:
            self._scale = fs
            item = self._items[self._index]
            focus = item.get('focus')
            if focus is not None:
                self._center = (float(focus[0]), float(focus[1]))
            else:
                self._center = (self._pil.width / 2.0, self._pil.height / 2.0)
            self._focus_point = self._center if focus is not None else None
        self._render()
        self._update_toolbar()

    def _fit_scale(self, pil):
        cw, ch = self._canvas_size()
        if cw <= 1 or ch <= 1 or pil.width <= 0 or pil.height <= 0:
            return None
        return _clamp(min(cw / pil.width, ch / pil.height), _MIN_SCALE, _MAX_SCALE)

    def _zoom_in(self):
        self._zoom_at(self._scale * _ZOOM_STEP)

    def _zoom_out(self):
        self._zoom_at(self._scale / _ZOOM_STEP)

    def _zoom_one(self):
        self._zoom_at(1.0)

    def _zoom_at(self, new_scale, view_x=None, view_y=None):
        if self._index < 0 or self._pil is None or self._center is None:
            return
        cw, ch = self._canvas_size()
        if cw <= 1 or ch <= 1:
            return
        new_scale = _clamp(new_scale, _MIN_SCALE, _MAX_SCALE)
        self._auto_fit = False
        self._refit_pending = False
        if abs(new_scale - self._scale) < 1e-12:
            self._update_toolbar()
            return
        if view_x is None:
            view_x = cw / 2.0
        if view_y is None:
            view_y = ch / 2.0
        cx, cy = self._center
        old_scale = self._scale
        px = cx + (view_x - cw / 2.0) / old_scale
        py = cy + (view_y - ch / 2.0) / old_scale
        self._scale = new_scale
        self._center = (px - (view_x - cw / 2.0) / new_scale,
                        py - (view_y - ch / 2.0) / new_scale)
        self._request_render()
        self._update_toolbar()

    def _on_next_label(self):
        if self._index < 0:
            return
        points = self._items[self._index].get('label_points') or []
        if len(points) < 2:
            return
        self._label_cursor = (self._label_cursor + 1) % len(points)
        x_px, y_px = points[self._label_cursor]
        self.focus_to(x_px, y_px)

    # ---------------- 渲染 ----------------
    def _canvas_size(self):
        return self.canvas.winfo_width(), self.canvas.winfo_height()

    @staticmethod
    def _resample(img, tw, th):
        if tw < img.width or th < img.height:
            factor = int(min(img.width / tw, img.height / th))
            if factor >= 2:
                img = img.reduce(factor)
        if img.size == (tw, th):
            return img
        return img.resize((tw, th), Image.BILINEAR)

    def _request_render(self):
        """经 after_idle 合并同一轮事件里的重复渲染请求。"""
        if self._render_job is not None:
            return
        try:
            self._render_job = self.after_idle(self._run_render_job)
        except Exception:
            self._render_job = None
            self._render()

    def _run_render_job(self):
        self._render_job = None
        try:
            if self.winfo_exists():
                self._render()
        except Exception:
            pass

    def _clear_image_item(self):
        if self._img_id is not None:
            try:
                self.canvas.delete(self._img_id)
            except Exception:
                pass
        self._img_id = None
        self._photo = None
        self._photo_key = None
        self.canvas.delete('marker')

    def _render(self):
        self._cancel_job('_render_job')
        cw, ch = self._canvas_size()

        if self._index < 0 or self._pil is None:
            self._clear_image_item()
            self._disp_size = (0, 0)
            self._disp_scale = 1.0
            w = max(cw, 1)
            h = max(ch, 1)
            self.canvas.configure(scrollregion=(0, 0, w, h))
            self.canvas.xview_moveto(0.0)
            self.canvas.yview_moveto(0.0)
            self._sync_scrollbars(0, 0)
            self._show_empty_state()
            return

        self._hide_empty_state()
        if cw <= 1 or ch <= 1 or self._center is None:
            return

        pil = self._pil
        s = self._scale
        tw = max(1, int(round(pil.width * s)))
        th = max(1, int(round(pil.height * s)))
        key = (self._index, round(s, 9), tw, th)
        need_photo = key != self._photo_key or self._img_id is None
        if not need_photo:
            try:
                if not self.canvas.type(self._img_id):
                    need_photo = True
            except Exception:
                need_photo = True
        if need_photo:
            # 先完成重采样与新 PhotoImage，再一次性替换旧图，避免中间空帧
            disp = self._resample(pil, tw, th)
            photo = ImageTk.PhotoImage(disp)
            if self._img_id is not None:
                try:
                    self.canvas.itemconfigure(self._img_id, image=photo)
                except Exception:
                    try:
                        self.canvas.delete(self._img_id)
                    except Exception:
                        pass
                    self._img_id = None
            if self._img_id is None:
                self._img_id = self.canvas.create_image(0, 0, anchor='nw', image=photo)
            self._photo = photo
            self._disp_size = (disp.size[0], disp.size[1])
            self._disp_scale = s
            self._photo_key = key
        self._position_view()

    def _position_view(self, sync_bars=True):
        if self._img_id is None or self._center is None:
            return
        cw, ch = self._canvas_size()
        if cw <= 1 or ch <= 1:
            return
        s = self._disp_scale
        cx, cy = self._center
        x0 = cw / 2.0 - cx * s
        y0 = ch / 2.0 - cy * s
        tw, th = self._disp_size
        self.canvas.coords(self._img_id, x0, y0)
        sx0 = min(0.0, x0)
        sy0 = min(0.0, y0)
        sx1 = max(float(cw), x0 + tw)
        sy1 = max(float(ch), y0 + th)
        self.canvas.configure(scrollregion=(sx0, sy0, sx1, sy1))
        self.canvas.xview_moveto((0.0 - sx0) / (sx1 - sx0))
        self.canvas.yview_moveto((0.0 - sy0) / (sy1 - sy0))
        if sync_bars:
            self._sync_scrollbars(max(0.0, (sx1 - sx0) - cw),
                                  max(0.0, (sy1 - sy0) - ch))
        self._draw_markers(x0, y0, s)

    def _draw_markers(self, x0, y0, s=None):
        """在画布坐标中绘制焦点提示与标注点标记。"""
        self.canvas.delete('marker')
        if self._pil is None:
            return
        if s is None:
            s = self._disp_scale
        if s <= 0:
            return
        if self._focus_point is not None:
            fx, fy = self._focus_point
            x = x0 + fx * s
            y = y0 + fy * s
            r = _FOCUS_RADIUS
            self.canvas.create_line(x - r, y, x + r, y, fill=COLOR_PRIMARY, width=2,
                                    tags='marker')
            self.canvas.create_line(x, y - r, x, y + r, fill=COLOR_PRIMARY, width=2,
                                    tags='marker')
        for i, pt in enumerate(self._label_points):
            try:
                x = x0 + float(pt[0]) * s
                y = y0 + float(pt[1]) * s
            except Exception:
                continue
            if i == self._label_cursor:
                r = _LABEL_RADIUS_ACTIVE
                self.canvas.create_oval(x - r, y - r, x + r, y + r,
                                        outline=COLOR_WARNING, width=3, tags='marker')
            else:
                r = _LABEL_RADIUS
                self.canvas.create_oval(x - r, y - r, x + r, y + r,
                                        outline=COLOR_PRIMARY, width=2, tags='marker')

    def _update_toolbar(self):
        n = len(self._items)
        item = self._items[self._index] if 0 <= self._index < n else None
        count_text = f'{self._index + 1} / {n}' if item is not None else '0 / 0'
        zoom_text = f'{int(round(self._scale * 100))}%'
        layout_dirty = self._bar_layout_key is None
        if self._count_var.get() != count_text:
            self._count_var.set(count_text)
            self._invalidate_req(self._count_label)
            layout_dirty = True
        title = (item.get('title') or '') if item is not None else ''
        if item is not None and self._render_failed:
            title += _FAIL_TITLE_SUFFIX
        self._set_title(title)
        if self._zoom_var.get() != zoom_text:
            self._zoom_var.set(zoom_text)
            self._invalidate_req(self._zoom_label)
            layout_dirty = True

        has_img = item is not None and self._pil is not None
        self._set_btn_state(self._prev_btn, 'normal' if self._index > 0 else 'disabled')
        self._set_btn_state(self._next_btn,
                            'normal' if 0 <= self._index < n - 1 else 'disabled')
        label_points = (item.get('label_points') or []) if item is not None else []
        self._set_btn_state(
            self._label_btn, 'normal' if has_img and len(label_points) >= 2 else 'disabled')
        zoom_state = 'normal' if has_img else 'disabled'
        for btn in (self._zoom_out_btn, self._zoom_in_btn, self._fit_btn, self._one_btn):
            self._set_btn_state(btn, zoom_state)
        # 仅当文本宽度可能变化时重算工具栏换行（与 Configure 去抖合并为单次）
        if layout_dirty:
            self._bar_dirty = True
            self._schedule_bar_layout()

    # ---------------- 事件 ----------------
    def _on_press(self, event):
        self.canvas.focus_set()
        if self._index < 0 or self._pil is None:
            self._drag = None
            return
        self._drag = (event.x, event.y)

    def _on_drag(self, event):
        if self._drag is None or self._index < 0 or self._pil is None or self._center is None:
            return
        lx, ly = self._drag
        dx = event.x - lx
        dy = event.y - ly
        self._drag = (event.x, event.y)
        if dx == 0 and dy == 0:
            return
        cx, cy = self._center
        self._auto_fit = False
        self._center = (cx - dx / self._scale, cy - dy / self._scale)
        self._position_view()

    def _on_release(self, event):
        self._drag = None

    def _on_ctrl_wheel(self, event):
        if self._index < 0 or self._pil is None:
            return 'break'
        if event.delta > 0:
            new_scale = self._scale * _ZOOM_STEP
        elif event.delta < 0:
            new_scale = self._scale / _ZOOM_STEP
        else:
            return 'break'
        self._zoom_at(new_scale, event.x, event.y)
        return 'break'

    def _on_wheel(self, event):
        if self._index < 0 or self._pil is None:
            return 'break'
        if event.delta:
            self._auto_fit = False
            self.canvas.yview_scroll(int(-event.delta / 120) * 3, 'units')
        return 'break'

    def _on_shift_wheel(self, event):
        if self._index < 0 or self._pil is None:
            return 'break'
        if event.delta:
            self._auto_fit = False
            self.canvas.xview_scroll(int(-event.delta / 120) * 3, 'units')
        return 'break'

    def _on_key_left(self, event):
        self._step(-1)
        return 'break'

    def _on_key_right(self, event):
        self._step(1)
        return 'break'

    def _on_configure(self, event):
        if event.widget is not self.canvas:
            return
        self._pending_canvas_size = (event.width, event.height)
        # 拖动窗口期间只做轻量的视图变换（不重采样）
        if self._img_id is not None and self._center is not None:
            try:
                self._position_view(sync_bars=False)
            except Exception:
                pass
        self._cancel_job('_configure_job')
        try:
            self._configure_job = self.after(_CONFIGURE_DEBOUNCE_MS, self._flush_configure)
        except Exception:
            self._configure_job = None

    def _flush_configure(self):
        self._configure_job = None
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        size = self._pending_canvas_size
        self._pending_canvas_size = None
        skip_fit = False
        if self._sb_expected_size is not None and size is not None:
            ex, ey = self._sb_expected_size
            if abs(size[0] - ex) <= _GEOM_TOL and abs(size[1] - ey) <= _GEOM_TOL:
                skip_fit = True
            self._sb_expected_size = None
        has_img = self._index >= 0 and self._pil is not None
        if not skip_fit and has_img and (self._auto_fit or self._refit_pending):
            self._apply_fit()
        else:
            self._render()
