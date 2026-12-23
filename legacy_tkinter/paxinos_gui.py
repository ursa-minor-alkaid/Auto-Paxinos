# -*- coding: utf-8 -*-
"""Paxinos 图谱自动测量 GUI（tkinter）。

与命令行共用同一套测量逻辑：以 SimpleNamespace 构造与 argparse 同形的
args 对象，直接调用 paxinos_auto 的 cmd_* 函数。运行期间把 sys.stdout
临时替换为写入队列的代理对象，core 与 cmd 层的全部 print 输出因此自动
进入日志区；测量在后台线程执行，主线程经 queue + after 轮询刷新界面。

用法
----
    python paxinos_gui.py
"""
from __future__ import annotations

import json
import os
import queue
import re
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

import tkinter as tk
from tkinter import filedialog, ttk

from PIL import Image

import atlas_core as core
import atlas_nucleus as nuc
import atlas_search as search
import gui_errors
import gui_theme
import paxinos_auto as cli
from paxinos_viewer import ImageViewer


def _base_dir():
    """程序基准目录。打包成单文件 exe 后 __file__ 位于临时解压目录，
    此时改用 exe 所在目录，保证输出与配置落在 exe 旁边。"""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _temp_dir():
    """运行环境解压所在的临时目录。单文件 exe 取 _MEIxxxxxxx 的上级目录，
    未打包时取系统临时目录。"""
    mei = getattr(sys, '_MEIPASS', None)
    if getattr(sys, 'frozen', False) and mei and Path(mei).name.startswith('_MEI'):
        return Path(mei).parent
    return Path(tempfile.gettempdir())


_BASE = _base_dir()
_CONFIG_DIR = Path(os.environ.get('APPDATA') or Path.home()) / 'PaxinosMeasure'
_CONFIG_FILE = _CONFIG_DIR / 'config.json'

MODES = (
    ('nucleus', '核团测量'),
    ('all', '标定+轮廓+核团'),
    ('calibrate', '仅标定'),
    ('outline', '轮廓极值'),
)
_FIND_DPI = 200
_ADV_FIELDS = ('dpi', 'window', 'minarea', 'maxarea')


class _FieldError(ValueError):
    """带字段名的中文参数校验异常；消息保持人话，供内联提示定位到对应字段。"""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.field = field


def _cmd_all_with_result(args):
    """all 模式：GUI 侧依次调用标定、轮廓、核团，返回核团测量的结构化结果。"""
    cli.cmd_calibrate(args)
    print()
    cli.cmd_outline(args)
    print()
    return cli.cmd_nucleus(args)


_MODE_FUNCS = {'nucleus': cli.cmd_nucleus, 'all': _cmd_all_with_result,
               'calibrate': cli.cmd_calibrate, 'outline': cli.cmd_outline}


def _fmt_value(value, fmt):
    """把可选数值按格式转成字符串，缺失或非法时给占位符。"""
    if value is None:
        return '—'
    try:
        return fmt % float(value)
    except (TypeError, ValueError):
        return '—'


def _fmt_range(lo, hi, fmt, unit=''):
    if lo is None or hi is None:
        return '—'
    try:
        return ('%s .. %s %s' % (fmt % float(lo), fmt % float(hi), unit)).strip()
    except (TypeError, ValueError):
        return '—'


_PARAM_DISPLAY_NAMES = {
    'window': '窗口范围',
    'min-area': '最小面积',
    'max-area': '最大面积',
    'dpi': '分辨率',
    'page': '页码',
}

_FRIENDLY_SENTENCE_REPLACEMENTS = (
    ('窗口内没有合适大小的连通域，建议加大 --window 或调整 --min-area/--max-area',
     '窗口内没有找到大小合适的区域，可尝试调大「窗口范围」或放宽「面积范围」'),
)

_PARAM_FLAG_RE = re.compile(r'--([A-Za-z][A-Za-z0-9_-]*)')


def _friendly_text(text):
    """展示层脱敏：把技术参数名与原始报错措辞换成人话（不改数据结构与日志）。"""
    if text is None:
        return ''
    result = str(text)
    for old, new in _FRIENDLY_SENTENCE_REPLACEMENTS:
        result = result.replace(old, new)
    result = _PARAM_FLAG_RE.sub(
        lambda m: '「%s」' % _PARAM_DISPLAY_NAMES.get(m.group(1), '相关参数'),
        result)
    result = result.replace('max_area', '最大面积').replace('min_area', '最小面积')
    return result


def _side_label(side):
    return {'left': '左侧', 'right': '右侧'}.get(str(side), str(side or '结果'))


class _QueueWriter:
    """sys.stdout 代理：print 内容写入队列，由主线程取走显示。"""

    def __init__(self, q):
        self._q = q

    def write(self, s):
        if s:
            self._q.put(s)

    def flush(self):
        pass


class App:
    def __init__(self, root):
        self.root = root
        self.q = queue.Queue()
        self.worker = None
        self._cfg = self._load_config()
        self._adv_open = bool(self._cfg.get('advanced_open', False))
        self._log_open = bool(self._cfg.get('log_open', False))
        self._field_errors = {}
        self._last_result = None
        self._result_hint = None
        self._detail_open = False
        self._detail_frame = None
        self._detail_btn = None
        self._bottom_sash_after = None
        self._bottom_sash_width = 0
        self._bottom_sash_retries = 0
        self._log_sash_after = None
        self._result_canvas_width = 0
        self._result_content_size = (0, 0)
        self._scrollregion_after = None
        self._rewrap_after = None
        self._result_rewrap_jobs = []

        self._body_font = gui_theme.make_font('body', root=root)
        self._hint_font = gui_theme.make_font('hint', root=root)
        self._mono_font = gui_theme.make_font('mono', root=root)
        self._subtitle_font = gui_theme.make_font('subtitle', root=root)
        self._section_font = gui_theme.make_font('section', root=root)
        style = ttk.Style(root)
        style.configure('Card.TCheckbutton', background=gui_theme.COLOR_CARD,
                        foreground=gui_theme.COLOR_TEXT, font=self._body_font.name,
                        padding=(0, gui_theme.SPACE_XS),
                        indicatorbackground=gui_theme.COLOR_CARD,
                        indicatorforeground=gui_theme.COLOR_TEXT,
                        indicatorrelief='flat')
        style.map('Card.TCheckbutton',
                  background=[('active', gui_theme.COLOR_CARD),
                              ('selected', gui_theme.COLOR_CARD),
                              ('disabled', gui_theme.COLOR_CARD)],
                  foreground=[('disabled', gui_theme.COLOR_TEXT_DISABLED),
                              ('selected', gui_theme.COLOR_TEXT),
                              ('active', gui_theme.COLOR_TEXT)],
                  indicatorbackground=[('active', gui_theme.COLOR_CARD),
                                       ('selected', gui_theme.COLOR_CARD),
                                       ('disabled', gui_theme.COLOR_CARD)],
                  indicatorforeground=[('disabled', gui_theme.COLOR_TEXT_DISABLED),
                                       ('selected', gui_theme.COLOR_PRIMARY),
                                       ('active', gui_theme.COLOR_TEXT)])
        style.configure('Card.TSpinbox', fieldbackground=gui_theme.COLOR_CARD,
                        background=gui_theme.COLOR_CARD, foreground=gui_theme.COLOR_TEXT,
                        arrowcolor=gui_theme.COLOR_TEXT_SECONDARY,
                        bordercolor=gui_theme.COLOR_BORDER,
                        lightcolor=gui_theme.COLOR_BORDER,
                        darkcolor=gui_theme.COLOR_BORDER,
                        insertcolor=gui_theme.COLOR_TEXT,
                        padding=(gui_theme.SPACE_SM, gui_theme.SPACE_XS),
                        font=self._body_font.name)
        style.map('Card.TSpinbox',
                  fieldbackground=[('disabled', gui_theme.COLOR_CARD)],
                  background=[('active', gui_theme.COLOR_CARD),
                              ('disabled', gui_theme.COLOR_CARD)],
                  bordercolor=[('disabled', gui_theme.COLOR_BORDER),
                               ('focus', gui_theme.COLOR_PRIMARY)],
                  lightcolor=[('disabled', gui_theme.COLOR_BORDER),
                              ('focus', gui_theme.COLOR_PRIMARY)],
                  darkcolor=[('disabled', gui_theme.COLOR_BORDER),
                             ('focus', gui_theme.COLOR_PRIMARY)],
                  arrowcolor=[('disabled', gui_theme.COLOR_TEXT_DISABLED),
                              ('active', gui_theme.COLOR_PRIMARY)])
        style.configure('Compact.Ghost.TButton',
                        padding=(gui_theme.SPACE_SM, gui_theme.SPACE_XS),
                        font=self._hint_font.name)

        root.title('Paxinos 图谱自动测量 v%s' % cli.__version__)
        try:
            root.configure(bg=gui_theme.COLOR_BG)
        except Exception:
            pass
        self._place_window(root, 1280, 800)
        root.protocol('WM_DELETE_WINDOW', self._on_close)

        self.body = ttk.Frame(root)
        self.body.pack(fill='both', expand=True, padx=gui_theme.SPACE_XL, pady=gui_theme.SPACE_XL)

        self._init_vars()
        self._build_form()
        self._build_advanced()
        self._build_actions()
        self._build_results()
        self._build_output()
        self._fill_from_config()
        self._apply_adv_state()
        self._apply_log_state()
        gui_errors.install_callback_guard(root, context_fn=self._callback_context)
        root.after(100, self._poll)

    @staticmethod
    def _place_window(root, width, height):
        min_w, min_h = 1180, 720
        try:
            root.update_idletasks()
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            avail_w = max(sw - 40, 1)
            avail_h = max(sh - 80, 1)
            w = min(width, avail_w)
            h = min(height, avail_h)
            if avail_w >= min_w:
                w = max(w, min_w)
            if avail_h >= min_h:
                h = max(h, min_h)
            x = max((sw - w) // 2, 0)
            y = max((sh - h) // 2, 0)
            root.geometry('%dx%d+%d+%d' % (w, h, x, y))
            root.minsize(min(min_w, avail_w), min(min_h, avail_h))
        except Exception:
            root.geometry('%dx%d' % (width, height))

    def _init_vars(self):
        self.mode_var = tk.StringVar(value='nucleus')
        self.pdf_var = tk.StringVar()
        self.page_var = tk.StringVar(value='43')
        self.abbr_var = tk.StringVar(value='AD')
        self.merge_var = tk.BooleanVar(value=False)
        self.out_var = tk.StringVar()
        self.dpi_var = tk.StringVar(value='900')
        self.window_var = tk.StringVar(value='0.8')
        self.minarea_var = tk.StringVar(value='0.01')
        self.maxarea_var = tk.StringVar(value='1.5')
        self.list_var = tk.BooleanVar(value=False)
        self.nosave_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value='就绪')

    # ---------------- 界面 ----------------
    def _make_field(self, parent, label, factory, hint=None, field=None,
                    label_width=12, hint_position='below', error_wrap=420):
        row = gui_theme.field_row(parent, label, factory, hint=hint,
                                  label_width=label_width, card=True,
                                  hint_position=hint_position)
        if field:
            err = tk.Label(row, text='', fg=gui_theme.COLOR_ERROR, bg=gui_theme.COLOR_CARD,
                           font=self._hint_font.name, anchor='w', justify='left',
                           wraplength=error_wrap)
            err.grid(row=2, column=1, sticky='w', padx=(0, gui_theme.SPACE_SM),
                     pady=(gui_theme.SPACE_XS, 0))
            err.grid_remove()
            self._field_errors[field] = err
        return row

    def _field(self, parent, label, factory, hint=None, field=None, label_width=12,
               hint_position='below'):
        row = self._make_field(parent, label, factory, hint=hint, field=field,
                               label_width=label_width, hint_position=hint_position)
        row.pack(fill='x', pady=(0, gui_theme.SPACE_SM))
        return row

    @staticmethod
    def _stretch_field(row):
        for child in row.grid_slaves(row=0, column=1):
            child.grid_configure(sticky='we')

    @staticmethod
    def _entry_factory(var, width=12):
        def factory(master):
            return ttk.Entry(master, textvariable=var, width=width)
        return factory

    def _entry_with_button(self, var, text, command, width=44):
        def factory(master):
            box = ttk.Frame(master, style=gui_theme.STYLE_CARD)
            ttk.Entry(box, textvariable=var, width=width).pack(
                side='left', fill='x', expand=True)
            ttk.Button(box, text=text, command=command).pack(
                side='left', padx=(gui_theme.SPACE_SM, 0))
            return box
        return factory

    def _abbr_factory(self, master):
        entry = ttk.Entry(master, textvariable=self.abbr_var, width=18)
        gui_theme.tooltip(entry, '与页面标签一致，如 AD、MD、AVDM；多个缩写用逗号或空格分隔')
        return entry

    def _build_form(self):
        param = gui_theme.card(self.body, title='测量参数', fill='x',
                               pady=(0, gui_theme.SPACE_LG))

        paths = ttk.Frame(param, style=gui_theme.STYLE_CARD)
        paths.pack(fill='x', pady=(0, gui_theme.SPACE_SM))
        paths.columnconfigure(0, weight=1, uniform='param_path')
        paths.columnconfigure(1, weight=1, uniform='param_path')
        row = self._make_field(paths, '图谱 PDF', self._entry_with_button(
            self.pdf_var, '浏览…', self._browse_pdf, width=28))
        row.grid(row=0, column=0, sticky='ew', padx=(0, gui_theme.SPACE_MD))
        self._stretch_field(row)
        row = self._make_field(paths, '输出目录', self._entry_with_button(
            self.out_var, '浏览…', self._browse_out, width=28))
        row.grid(row=0, column=1, sticky='ew', padx=(gui_theme.SPACE_MD, 0))
        self._stretch_field(row)

        mid = ttk.Frame(param, style=gui_theme.STYLE_CARD)
        mid.pack(fill='x', pady=(0, gui_theme.SPACE_SM))
        self._make_field(mid, 'PDF 页码', lambda m: ttk.Spinbox(
            m, from_=1, to=9999, textvariable=self.page_var, width=7,
            style='Card.TSpinbox'),
            hint='页码 = Figure 号 + 6', field='page',
            label_width=8, hint_position='right').pack(side='left')
        self._make_field(mid, '核团缩写', self._abbr_factory, field='abbr',
                         label_width=8).pack(side='left', padx=(gui_theme.SPACE_LG, 0))
        self._make_field(mid, '脑区合并', lambda m: ttk.Checkbutton(
            m, text='把多个脑区当作一个整体测量', variable=self.merge_var,
            command=self._on_merge_toggle, style='Card.TCheckbutton'),
            label_width=8).pack(side='left', padx=(gui_theme.SPACE_LG, 0))

        def _mode_factory(master):
            seg = gui_theme.segmented(master, MODES, variable=self.mode_var)
            seg.configure(style=gui_theme.STYLE_CARD)
            return seg

        self._field(param, '运行模式', _mode_factory)

    def _build_advanced(self):
        adv = gui_theme.card(self.body, title=None, fill='x',
                             padding=(gui_theme.SPACE_LG, gui_theme.SPACE_SM),
                             pady=(0, gui_theme.SPACE_LG))
        top = ttk.Frame(adv, style=gui_theme.STYLE_CARD)
        top.pack(fill='x')
        tk.Label(top, text='高级参数', bg=gui_theme.COLOR_CARD, fg=gui_theme.COLOR_TEXT,
                 font=self._section_font.name, anchor='w').pack(side='left')
        ttk.Checkbutton(top, text='列出候选区域', variable=self.list_var,
                        style='Card.TCheckbutton').pack(
            side='left', padx=(gui_theme.SPACE_LG, 0))
        ttk.Checkbutton(top, text='只看不保存', variable=self.nosave_var,
                        style='Card.TCheckbutton').pack(
            side='left', padx=(gui_theme.SPACE_MD, 0))
        self.adv_toggle_btn = ttk.Button(top, text='展开高级参数',
                                         style=gui_theme.STYLE_SECONDARY,
                                         command=self._on_adv_toggle)
        self.adv_toggle_btn.pack(side='right')

        self._adv_fields = ttk.Frame(adv, style=gui_theme.STYLE_CARD)
        for i in range(4):
            self._adv_fields.columnconfigure(i, weight=1, uniform='adv_field')
        specs = (
            ('渲染 dpi', self._entry_factory(self.dpi_var, 10),
             '72 至 2400，数字越大越清晰也越慢', 'dpi'),
            ('窗口半径', self._entry_factory(self.window_var, 10),
             '标签周围取样窗口半径（mm）', 'window'),
            ('最小面积', self._entry_factory(self.minarea_var, 10),
             '候选区域最小面积（mm²）', 'minarea'),
            ('最大面积', self._entry_factory(self.maxarea_var, 10),
             '候选区域最大面积（mm²）', 'maxarea'),
        )
        for i, (label, factory, hint, field) in enumerate(specs):
            row = self._make_field(self._adv_fields, label, factory,
                                   field=field, label_width=8,
                                   error_wrap=160)
            row.grid(row=0, column=i, sticky='ew',
                     padx=(0, gui_theme.SPACE_MD if i < len(specs) - 1 else 0),
                     pady=(0, gui_theme.SPACE_XS))
            for child in (row.grid_slaves(row=0, column=0)
                          + row.grid_slaves(row=0, column=1)):
                gui_theme.tooltip(child, hint)

    def _build_actions(self):
        act = gui_theme.card(self.body, title=None, fill='x',
                             pady=(0, gui_theme.SPACE_LG))
        bar = ttk.Frame(act, style=gui_theme.STYLE_CARD)
        bar.pack(fill='x')

        self.find_btn = ttk.Button(bar, text='查找核团', style=gui_theme.STYLE_SECONDARY,
                                   command=self._on_find)
        self.find_btn.pack(side='left')
        self.run_btn = ttk.Button(bar, text='开始测量', style=gui_theme.STYLE_PRIMARY,
                                  command=self._on_run)
        self.run_btn.pack(side='left', padx=(gui_theme.SPACE_SM, 0))
        self.log_toggle_btn = ttk.Button(bar, text='显示详细日志',
                                         style=gui_theme.STYLE_SECONDARY,
                                         command=self._on_log_toggle)
        self.log_toggle_btn.pack(side='left', padx=(gui_theme.SPACE_SM, 0))
        ttk.Button(bar, text='打开输出目录', style=gui_theme.STYLE_SECONDARY,
                   command=self._open_out).pack(side='left', padx=(gui_theme.SPACE_SM, 0))
        ttk.Button(bar, text='打开临时目录', style=gui_theme.STYLE_SECONDARY,
                   command=self._open_temp).pack(side='left', padx=(gui_theme.SPACE_SM, 0))

        self.status_label = tk.Label(bar, textvariable=self.status_var,
                                     bg=gui_theme.COLOR_CARD, fg=gui_theme.COLOR_TEXT,
                                     font=self._body_font.name)
        self.status_label.pack(side='right', padx=(gui_theme.SPACE_SM, 0))
        self.progress = ttk.Progressbar(bar, mode='indeterminate', length=160)

    def _build_results(self):
        self.paned = ttk.PanedWindow(self.body, orient='horizontal')
        self.paned.pack(fill='both', expand=True)
        self._result_pane = ttk.Frame(self.paned)
        self.result_body = gui_theme.card(
            self._result_pane, title=None, fill='both', expand=True,
            padding=(gui_theme.SPACE_SM, gui_theme.SPACE_XS),
            padx=(0, gui_theme.SPACE_MD))
        gui_theme.fill_card_vertically(self.result_body)
        self._result_scroll = tk.Canvas(
            self.result_body, bg=gui_theme.COLOR_CARD, highlightthickness=0, bd=0,
            width=1, height=1)
        scroll = ttk.Scrollbar(self.result_body, orient='vertical',
                               command=self._result_scroll.yview)
        self._result_scroll.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self._result_scroll.pack(side='left', fill='both', expand=True)
        self._result_content = ttk.Frame(self._result_scroll,
                                         style=gui_theme.STYLE_CARD)
        self._result_win = self._result_scroll.create_window(
            (0, 0), window=self._result_content, anchor='nw')
        self._result_scroll.bind('<Configure>', self._on_result_canvas_configure)
        self._result_content.bind('<Configure>', self._on_result_content_configure)
        self._render_result(None)
        self.paned.add(self._result_pane, weight=2)
        try:
            self.paned.bind('<Configure>', self._on_paned_configure, add='+')
            self.paned.bind('<Map>', self._on_paned_map, add='+')
        except Exception:
            pass

    def _cancel_after(self, attr):
        aid = getattr(self, attr, None)
        if aid is not None:
            setattr(self, attr, None)
            try:
                self.root.after_cancel(aid)
            except Exception:
                pass

    def _schedule_scrollregion(self):
        if getattr(self, '_scrollregion_after', None) is not None:
            return
        try:
            self._scrollregion_after = self.root.after_idle(self._write_scrollregion)
        except Exception:
            self._scrollregion_after = None

    def _write_scrollregion(self):
        self._scrollregion_after = None
        try:
            width = max(getattr(self, '_result_canvas_width', 1), 1)
            height = max(self._result_content.winfo_height(),
                         self._result_content.winfo_reqheight(), 1)
            self._result_scroll.configure(scrollregion=(0, 0, width, height))
        except Exception:
            pass

    def _on_result_canvas_configure(self, event):
        try:
            width = max(event.width, 1)
            if abs(width - getattr(self, '_result_canvas_width', 0)) < 2:
                return
            self._result_canvas_width = width
            self._result_scroll.itemconfigure(self._result_win, width=width)
            self._schedule_scrollregion()
        except Exception:
            pass

    def _on_result_content_configure(self, event):
        try:
            width = max(event.width, 1)
            height = max(event.height, 1)
            last = getattr(self, '_result_content_size', (0, 0))
            if abs(width - last[0]) < 2 and abs(height - last[1]) < 2:
                return
            self._result_content_size = (width, height)
            self._schedule_scrollregion()
        except Exception:
            pass

    def _schedule_result_rewrap(self, job):
        if not callable(job):
            return
        if job not in self._result_rewrap_jobs:
            self._result_rewrap_jobs.append(job)
        if self._rewrap_after is not None:
            return
        try:
            self._rewrap_after = self.root.after(50, self._run_result_rewrap)
        except Exception:
            self._rewrap_after = None

    def _run_result_rewrap(self):
        self._rewrap_after = None
        jobs = self._result_rewrap_jobs
        self._result_rewrap_jobs = []
        for job in jobs:
            try:
                job()
            except Exception:
                continue

    def _bind_width_job(self, widget, job):
        state = {'width': 0}

        def _handler(event, wdg=widget, st=state, cb=job):
            try:
                width = event.width
                if width <= 1 or width == st['width']:
                    return
                st['width'] = width
                self._schedule_result_rewrap(cb)
            except Exception:
                pass

        widget.bind('<Configure>', _handler, add='+')

    def _build_output(self):
        self._log_pane = ttk.Frame(self.paned)
        log_body = gui_theme.card(self._log_pane, title='运行日志', fill='both',
                                  expand=True, padx=(0, gui_theme.SPACE_MD))
        holder = ttk.Frame(log_body, style=gui_theme.STYLE_CARD)
        holder.pack(fill='both', expand=True)
        self.log = tk.Text(holder, width=46, height=12, wrap='word', state='disabled',
                           relief='flat', bd=0, highlightthickness=0,
                           bg=gui_theme.COLOR_CARD, fg=gui_theme.COLOR_TEXT,
                           font=self._body_font.name,
                           padx=gui_theme.SPACE_SM, pady=gui_theme.SPACE_XS)
        scroll = ttk.Scrollbar(holder, orient='vertical', command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.log.pack(side='left', fill='both', expand=True)
        gui_theme.configure_text_tags(self.log)
        gui_theme.fill_card_vertically(log_body)

        self._display_pane = ttk.Frame(self.paned)
        tab_body = gui_theme.card(self._display_pane, title=None, fill='both',
                                  expand=True, padx=(gui_theme.SPACE_MD, 0))
        self.notebook = ttk.Notebook(tab_body)
        self.notebook.pack(fill='both', expand=True)
        self.search_tab = ttk.Frame(self.notebook, style=gui_theme.STYLE_CARD)
        self.annot_tab = ttk.Frame(self.notebook, style=gui_theme.STYLE_CARD)
        self.notebook.add(self.search_tab, text='查找结果')
        self.notebook.add(self.annot_tab, text='标注图')
        self.search_viewer = ImageViewer(
            self.search_tab, empty_hint='先点『查找核团』，这里显示命中的图谱页',
            on_index_change=self._on_search_index)
        self.search_viewer.pack(fill='both', expand=True)
        self.annot_viewer = ImageViewer(
            self.annot_tab, empty_hint='测量完成后在此显示标注图')
        self.annot_viewer.pack(fill='both', expand=True)
        gui_theme.fill_card_vertically(tab_body)
        self.paned.add(self._display_pane, weight=3)
        self._schedule_bottom_sash()

    def _on_paned_configure(self, event):
        try:
            width = event.width
            if width <= 1:
                return
            if abs(width - self._bottom_sash_width) < 2:
                return
            self._schedule_bottom_sash()
        except Exception:
            pass

    def _on_paned_map(self, event=None):
        try:
            self._bottom_sash_retries = 0
            self._bottom_sash_width = 0
        except Exception:
            pass
        self._schedule_bottom_sash()

    def _schedule_bottom_sash(self):
        self._cancel_after('_bottom_sash_after')
        try:
            self._bottom_sash_after = self.root.after(30, self._set_bottom_sash)
        except Exception:
            self._bottom_sash_after = None

    def _schedule_log_sash(self):
        self._cancel_after('_log_sash_after')
        try:
            self._log_sash_after = self.root.after(30, self._set_log_sash)
        except Exception:
            self._log_sash_after = None

    def _set_bottom_sash(self):
        self._bottom_sash_after = None
        try:
            total = self.paned.winfo_width()
            if total <= 1:
                tries = getattr(self, '_bottom_sash_retries', 0)
                if tries < 20:
                    self._bottom_sash_retries = tries + 1
                    self._bottom_sash_after = self.root.after(50, self._set_bottom_sash)
                return
            self._bottom_sash_retries = 0
            self._bottom_sash_width = total
            panes = self.paned.panes()
            if len(panes) >= 3:
                base = self.paned.sashpos(0)
                remain = max(total - base, 1)
                pos = base + max(420, int(remain * 0.48))
            else:
                # 左侧结果卡内容区 ≥560px，同时右侧 Notebook 保留 ≥560px
                left = max(616, int(total * 0.5))
                left = min(left, max(total - 606, 420))
                pos = left
            self.paned.sashpos(len(panes) - 2, pos)
        except Exception:
            pass

    def _set_log_sash(self):
        self._log_sash_after = None
        try:
            total = self.paned.winfo_width()
            if total > 1:
                self.paned.sashpos(0, max(gui_theme.SPACE_XXL * 8, int(total * 0.38)))
        except Exception:
            pass

    def _apply_adv_state(self):
        if not hasattr(self, 'adv_toggle_btn'):
            return
        if self._adv_open:
            self.adv_toggle_btn.configure(text='收起高级参数 ▴')
            if not self._adv_fields.winfo_manager():
                self._adv_fields.pack(fill='x', pady=(gui_theme.SPACE_XS, 0))
        else:
            self.adv_toggle_btn.configure(text='展开高级参数 ▾')
            if self._adv_fields.winfo_manager():
                self._adv_fields.pack_forget()

    def _on_adv_toggle(self):
        self._adv_open = not self._adv_open
        self._apply_adv_state()
        self._save_config()

    def _apply_log_state(self):
        if not hasattr(self, 'log_toggle_btn'):
            return
        self.log_toggle_btn.configure(
            text='隐藏详细日志' if self._log_open else '显示详细日志')
        panes = ()
        try:
            panes = self.paned.panes()
        except Exception:
            pass
        if self._log_open:
            if str(self._log_pane) not in panes:
                try:
                    self.paned.insert(0, self._log_pane, weight=1)
                    self._schedule_log_sash()
                    self._schedule_bottom_sash()
                except Exception:
                    pass
        else:
            if str(self._log_pane) in panes:
                try:
                    self.paned.forget(self._log_pane)
                    self._schedule_bottom_sash()
                except Exception:
                    pass

    def _on_log_toggle(self):
        self._log_open = not self._log_open
        self._apply_log_state()
        self._save_config()

    def _abbr_hint_text(self):
        if getattr(self, 'merge_var', None) is not None and self.merge_var.get():
            return '（多个缩写用逗号或空格分隔，如 AD, AVDM）'
        return '（与页面标签一致，如 AD、MD、AVDM）'

    def _on_merge_toggle(self):
        if hasattr(self, 'abbr_hint'):
            self.abbr_hint.configure(text=self._abbr_hint_text())

    # ---------------- 内联校验与结果 ----------------
    def _clear_field_errors(self):
        for lbl in self._field_errors.values():
            try:
                lbl.configure(text='')
                lbl.grid_remove()
            except Exception:
                pass

    def _set_field_error(self, field, message):
        self._clear_field_errors()
        if not field or not message:
            return
        lbl = self._field_errors.get(field)
        if lbl is None:
            return
        lbl.configure(text=message)
        lbl.grid()
        if field in _ADV_FIELDS:
            self._adv_open = True
            self._apply_adv_state()

    def _show_validation_error(self, exc):
        field = getattr(exc, 'field', None)
        ctx = {'field': field} if field else None
        msg = gui_errors.inline_message(exc, ctx)
        self._set_field_error(field, msg)
        self.status_var.set('参数有误')
        return msg

    def _render_result(self, res):
        self._cancel_after('_rewrap_after')
        self._cancel_after('_scrollregion_after')
        self._result_rewrap_jobs = []
        self._result_content_size = (0, 0)
        for child in list(self._result_content.winfo_children()):
            try:
                child.destroy()
            except Exception:
                pass
        self._result_hint = None
        self._detail_frame = None
        self._detail_btn = None
        self._detail_open = False
        sides = []
        if isinstance(res, dict):
            sides = [s for s in (res.get('sides') or []) if isinstance(s, dict)]
        self._last_result = res if sides else None

        def _top_warning_lines(src):
            lines = []
            if not isinstance(src, dict):
                return lines
            not_found = src.get('not_found') or []
            if isinstance(not_found, list) and not_found:
                lines.append('本页没有这些缩写的标签：%s' % '、'.join(str(a) for a in not_found))
            failed = src.get('failed') or []
            if isinstance(failed, list):
                order = []
                reasons = {}
                for item in failed:
                    if not isinstance(item, dict):
                        continue
                    abbr = item.get('abbreviation')
                    if not abbr:
                        continue
                    reason = _friendly_text(item.get('reason') or '-')
                    if abbr not in reasons:
                        order.append(abbr)
                        reasons[abbr] = []
                    if reason not in reasons[abbr]:
                        reasons[abbr].append(reason)
                if order:
                    distinct = [tuple(reasons[a]) for a in order]
                    if len(set(distinct)) == 1 and len(distinct[0]) == 1:
                        lines.append('有标签但未能分割出区域：%s（%s）' % (
                            '、'.join(order), distinct[0][0]))
                    else:
                        parts = []
                        for abbr in order:
                            if len(reasons[abbr]) == 1:
                                parts.append('%s（%s）' % (abbr, reasons[abbr][0]))
                            else:
                                parts.append('%s（左右两侧原因不同，详见日志）' % abbr)
                        lines.append('有标签但未能分割出区域：%s' % '、'.join(parts))
            return lines

        def _add_top_warnings(src):
            lines = _top_warning_lines(src)
            if not lines:
                return
            wrap_frame = ttk.Frame(self._result_content, style=gui_theme.STYLE_CARD)
            wrap_frame.pack(fill='x', pady=(0, gui_theme.SPACE_XS))
            warn = tk.Label(wrap_frame, text='\n'.join(lines),
                            bg=gui_theme.COLOR_CARD, fg=gui_theme.COLOR_WARNING,
                            font=self._hint_font.name, anchor='w', justify='left',
                            wraplength=gui_theme.SPACE_XXL * 8)
            warn.pack(fill='x')

            def _rewrap_top(frame=wrap_frame, lbl=warn):
                try:
                    if not (frame.winfo_exists() and lbl.winfo_exists()):
                        return
                    avail = frame.winfo_width()
                except Exception:
                    return
                if avail <= 1:
                    return
                wrap = max(100, avail - 2 * gui_theme.SPACE_SM)
                if str(lbl.cget('wraplength')) != str(wrap):
                    lbl.configure(wraplength=wrap)

            self._bind_width_job(wrap_frame, _rewrap_top)

        if not sides:
            header = ttk.Frame(self._result_content, style=gui_theme.STYLE_CARD)
            header.pack(fill='x', pady=(0, gui_theme.SPACE_XS))
            tk.Label(header, text='测量结果', bg=gui_theme.COLOR_CARD,
                     fg=gui_theme.COLOR_TEXT, font=self._section_font.name,
                     anchor='w').pack(side='left')
            _add_top_warnings(res)
            empty = ttk.Frame(self._result_content, style=gui_theme.STYLE_CARD)
            empty.pack(fill='x', pady=(0, gui_theme.SPACE_XS))
            tk.Label(empty, text='暂无测量结果', bg=gui_theme.COLOR_CARD,
                     fg=gui_theme.COLOR_TEXT_SECONDARY, font=self._subtitle_font.name,
                     anchor='w').pack(fill='x')
            empty_hint = tk.Label(
                empty,
                text='填写参数后点「开始测量」，这里会分左右两侧列出范围、面积、注射坐标与深度',
                bg=gui_theme.COLOR_CARD, fg=gui_theme.COLOR_TEXT_SECONDARY,
                font=self._hint_font.name, anchor='w', justify='left',
                wraplength=gui_theme.SPACE_XXL * 10)
            empty_hint.pack(fill='x', pady=(gui_theme.SPACE_XS, 0))

            def _rewrap_empty(lbl=empty_hint, frame=empty):
                if not (lbl.winfo_exists() and frame.winfo_exists()):
                    return
                avail = frame.winfo_width()
                if avail <= 1:
                    return
                wrap = max(120, avail - 2 * gui_theme.SPACE_XS)
                if str(lbl.cget('wraplength')) != str(wrap):
                    lbl.configure(wraplength=wrap)

            self._bind_width_job(empty, _rewrap_empty)
            return

        info = ttk.Frame(self._result_content, style=gui_theme.STYLE_CARD)
        info.pack(fill='x', pady=(0, gui_theme.SPACE_XS))
        info.columnconfigure(0, weight=1)
        abbr = res.get('abbreviation')
        if not abbr:
            abbrs = res.get('abbreviations') or []
            abbr = ' + '.join(str(a) for a in abbrs)
        cal = res.get('calibration') or {}
        parts = []
        if abbr:
            parts.append('核团 %s' % abbr)
        if res.get('page') is not None:
            parts.append('第 %s 页' % res.get('page'))
        if cal.get('bregma') is not None:
            parts.append('Bregma %s mm' % _fmt_value(cal.get('bregma'), '%.2f'))
        info_text = ' · '.join(parts)
        title_lbl = tk.Label(info, text='测量结果', bg=gui_theme.COLOR_CARD,
                             fg=gui_theme.COLOR_TEXT, font=self._section_font.name,
                             anchor='w')
        title_lbl.grid(row=0, column=0, sticky='w')
        copy_btn = ttk.Button(info, text='复制坐标', style='Compact.Ghost.TButton',
                              command=lambda r=res: self._copy_coords(r))
        copy_btn.grid(row=0, column=1, sticky='e', padx=(gui_theme.SPACE_SM, 0))
        info_lbl = tk.Label(info, text=info_text, bg=gui_theme.COLOR_CARD,
                            fg=gui_theme.COLOR_TEXT, font=self._subtitle_font.name,
                            anchor='w', width=1)
        info_lbl.grid(row=1, column=0, columnspan=2, sticky='we',
                      pady=(gui_theme.SPACE_XS, 0))
        gui_theme.tooltip(info_lbl, info_text)

        _fit_state = {'width': -1, 'text': None}

        def _fit_info(lbl=info_lbl, full=info_text, st=_fit_state):
            try:
                if not lbl.winfo_exists():
                    return
                avail = lbl.winfo_width()
            except Exception:
                return
            if avail <= 1:
                return
            if st['width'] == avail and st['text'] == full:
                return
            st['width'] = avail
            st['text'] = full
            usable = max(20, avail - 2 * gui_theme.SPACE_XS)
            if self._subtitle_font.measure(full) <= usable:
                shown = full
            else:
                lo, hi = 0, len(full)
                while lo < hi:
                    mid = (lo + hi + 1) // 2
                    if self._subtitle_font.measure(full[:mid] + '…') <= usable:
                        lo = mid
                    else:
                        hi = mid - 1
                shown = full[:lo].rstrip() + '…'
            if lbl.cget('text') != shown:
                lbl.configure(text=shown)

        self._bind_width_job(info_lbl, _fit_info)
        self._result_hint = tk.Label(info, text='', bg=gui_theme.COLOR_CARD,
                                     fg=gui_theme.COLOR_SUCCESS, font=self._hint_font.name,
                                     anchor='w', justify='left',
                                     wraplength=gui_theme.SPACE_XXL * 8)

        def _rewrap_hint(frame=info, lbl=self._result_hint):
            try:
                if not (frame.winfo_exists() and lbl.winfo_exists()):
                    return
                avail = frame.winfo_width()
            except Exception:
                return
            if avail <= 1:
                return
            wrap = max(100, avail - 2 * gui_theme.SPACE_SM)
            if str(lbl.cget('wraplength')) != str(wrap):
                lbl.configure(wraplength=wrap)

        self._bind_width_job(info, _rewrap_hint)
        _add_top_warnings(res)

        cols = ttk.Frame(self._result_content, style=gui_theme.STYLE_CARD)
        cols.pack(fill='x')

        def make_block(parent, idx, total, side, metrics):
            block = ttk.Frame(parent, style=gui_theme.STYLE_CARD)
            block.grid(row=0, column=idx, sticky='nsew',
                       padx=(0, gui_theme.SPACE_LG if idx < total - 1 else 0))
            block.columnconfigure(0, weight=0)
            block.columnconfigure(1, weight=1)
            tk.Label(block, text=_side_label(side.get('side')), bg=gui_theme.COLOR_CARD,
                     fg=gui_theme.COLOR_TEXT, font=self._section_font.name,
                     anchor='w').grid(row=0, column=0, columnspan=2, sticky='w',
                                      pady=(0, gui_theme.SPACE_XS // 2))
            pairs = []
            extras = []
            row = 1
            for label_text, value_text, tip in metrics:
                lbl = tk.Label(block, text=label_text, bg=gui_theme.COLOR_CARD,
                               fg=gui_theme.COLOR_TEXT_SECONDARY, font=self._body_font.name,
                               anchor='nw', justify='left')
                lbl.grid(row=row, column=0, sticky='nw', padx=(0, gui_theme.SPACE_SM),
                         pady=(0, gui_theme.SPACE_XS // 2))
                val = tk.Label(block, text=value_text, bg=gui_theme.COLOR_CARD,
                               fg=gui_theme.COLOR_PRIMARY, font=self._mono_font.name,
                               anchor='nw', justify='left',
                               wraplength=gui_theme.SPACE_XXL * 5)
                val.grid(row=row, column=1, sticky='nw',
                         pady=(0, gui_theme.SPACE_XS // 2))
                pairs.append((lbl, val))
                if tip:
                    gui_theme.tooltip(lbl, tip)
                    gui_theme.tooltip(val, '%s\n%s' % (value_text, tip))
                else:
                    gui_theme.tooltip(val, value_text)
                row += 1
            return block, pairs, extras, row

        def bind_wrap(block, pairs, extras):
            # 标签列固定为最长标签的自然宽度，数值列自适应；数值不允许按字符折行
            col0 = max((lbl.winfo_reqwidth() for lbl, _val in pairs),
                       default=0) + gui_theme.SPACE_SM
            block.columnconfigure(0, minsize=col0)
            specs = []
            for _lbl, val in pairs:
                full = str(val.cget('text'))
                try:
                    chrome = 2 * (int(val.cget('padx')) + int(val.cget('bd'))
                                  + int(val.cget('highlightthickness')))
                except Exception:
                    chrome = 0
                specs.append((val, full, self._mono_font.measure(full), chrome))

            def _rewrap_block(blk=block, items=specs, extra=extras, fixed=col0):
                try:
                    if not blk.winfo_exists():
                        return
                    avail = blk.winfo_width()
                except Exception:
                    return
                if avail <= 1:
                    return
                usable = max(8, avail - fixed)
                for val, full, natural, chrome in items:
                    try:
                        if not val.winfo_exists():
                            continue
                    except Exception:
                        continue
                    text_width = max(1, usable - chrome)
                    if text_width >= natural:
                        text = full
                        wrap = max(natural, text_width)
                    else:
                        # 放不下自然宽度时改用省略号截断（完整值见悬停提示）
                        lo, hi = 0, len(full)
                        while lo < hi:
                            mid = (lo + hi + 1) // 2
                            if self._mono_font.measure(full[:mid].rstrip() + '…') <= text_width:
                                lo = mid
                            else:
                                hi = mid - 1
                        text = (full[:lo].rstrip() + '…') if lo > 0 else '…'
                        wrap = text_width
                    if str(val.cget('text')) != text:
                        val.configure(text=text)
                    if str(val.cget('wraplength')) != str(wrap):
                        val.configure(wraplength=wrap)
                for lbl in extra:
                    try:
                        if not lbl.winfo_exists():
                            continue
                    except Exception:
                        continue
                    extra_wrap = max(40, avail - 4)
                    if str(lbl.cget('wraplength')) != str(extra_wrap):
                        lbl.configure(wraplength=extra_wrap)

            self._bind_width_job(block, _rewrap_block)

        def add_warning(block, row, side, extras):
            lines = []
            warning_text = side.get('warning')
            if warning_text:
                lines.append('提示：%s' % _friendly_text(warning_text))
            failed_members = side.get('failed_members') or []
            if isinstance(failed_members, list) and not (
                    warning_text and '未能分割出区域' in warning_text):
                for member in failed_members:
                    if not isinstance(member, dict):
                        continue
                    abbr = member.get('abbreviation')
                    if not abbr:
                        continue
                    lines.append('有标签但未能分割出区域：%s（%s）' % (
                        abbr, _friendly_text(member.get('reason') or '-')))
            if not lines:
                return
            warn = tk.Label(block, text='\n'.join(lines),
                            bg=gui_theme.COLOR_CARD, fg=gui_theme.COLOR_WARNING,
                            font=self._hint_font.name, anchor='w', justify='left',
                            wraplength=gui_theme.SPACE_XXL * 8)
            warn.grid(row=row, column=0, columnspan=2, sticky='w',
                      pady=(gui_theme.SPACE_XS // 2, 0))
            extras.append(warn)

        def side_summary(side):
            coord = side.get('coordinate') or {}
            if not isinstance(coord, dict):
                coord = {}
            is_envelope = bool(side.get('envelope')) or bool(
                isinstance(res, dict) and res.get('merged'))
            envelope_tip = ('这是各成员并集的包络，含核团之间的空白；'
                            '各成员真实范围见「展开详细指标」中的成员列表')
            items = [
                ('ML 包络' if is_envelope else 'ML 范围',
                 _fmt_range(side.get('ml_lo'), side.get('ml_hi'), '%+.2f', 'mm'),
                 envelope_tip if is_envelope
                 else 'ML：内外侧方向坐标（中线为 0），单位 mm'),
                ('DV 包络' if is_envelope else 'DV 范围',
                 _fmt_range(side.get('dv_lo'), side.get('dv_hi'), '%.2f', 'mm'),
                 envelope_tip if is_envelope
                 else 'DV_bregma：以 bregma 所在水平面为零点的背腹坐标，向下为正，单位 mm'),
            ]
            if all(k in coord for k in ('x_ML', 'y_AP', 'z_DV_bregma')):
                items.extend([
                    ('x (ML)', _fmt_value(coord.get('x_ML'), '%+.2f mm'),
                     '注射坐标 x：内外侧 ML（中线为 0），以 bregma 为原点，单位 mm'),
                    ('y (AP)', _fmt_value(coord.get('y_AP'), '%.2f mm'),
                     '注射坐标 y：前后 AP（等于该页 bregma），以 bregma 为原点，单位 mm'),
                    ('z (DV)', _fmt_value(coord.get('z_DV_bregma'), '%+.2f mm'),
                     '注射坐标 z：背腹 DV_bregma（向下为正），以 bregma 为原点，单位 mm'),
                ])
            else:
                items.append(('注射坐标', '—',
                              '以 bregma 为原点：x 为内外侧 ML，y 为前后 AP（等于该页 bregma），'
                              'z 为背腹 DV_bregma（向下为正），单位 mm'))
            return items

        def side_details(side):
            return [
                ('面积', _fmt_value(side.get('area_mm2'), '%.3f mm²'), None),
                ('质心 ML', _fmt_value(side.get('ml_c'), '%+.2f mm'),
                 '质心 ML：分割出的区域在内外侧方向上的平均位置（中线为 0），单位 mm'),
                ('质心 DV', _fmt_value(side.get('dv_c'), '%.2f mm'),
                 '质心 DV：分割出的区域在背腹方向（DV_bregma）上的平均位置，单位 mm'),
                ('该处脑表面高度',
                 _fmt_value(side.get('brain_surface_dv_bregma'), '%.2f mm'),
                 '该坐标正上方脑表面的 DV_bregma 高度，单位 mm'),
                ('自脑表面起算深度',
                 _fmt_value(side.get('depth_from_surface'), '%.2f mm'),
                 '从该处脑表面起算的进针深度 = 注射点 DV_bregma − 该处脑表面 DV_bregma，单位 mm'),
            ]

        def _fmt_member(value, fmt):
            if value is None:
                return '-'
            try:
                return fmt % float(value)
            except (TypeError, ValueError):
                return '-'

        def add_members(block, row, side, extras):
            if not side.get('envelope'):
                return
            members = side.get('members') or []
            if not isinstance(members, list):
                return
            cur = row
            for member in members:
                if not isinstance(member, dict):
                    continue
                text = '成员 %s：ML %s..%s mm，DV %s..%s mm，面积 %s mm²' % (
                    member.get('abbreviation') or '-',
                    _fmt_member(member.get('ml_lo'), '%+.2f'),
                    _fmt_member(member.get('ml_hi'), '%+.2f'),
                    _fmt_member(member.get('dv_lo'), '%.2f'),
                    _fmt_member(member.get('dv_hi'), '%.2f'),
                    _fmt_member(member.get('area_mm2'), '%.3f'))
                lbl = tk.Label(block, text=text, bg=gui_theme.COLOR_CARD,
                               fg=gui_theme.COLOR_TEXT_SECONDARY,
                               font=self._body_font.name, anchor='w', justify='left',
                               wraplength=gui_theme.SPACE_XXL * 8)
                lbl.grid(row=cur, column=0, columnspan=2, sticky='w',
                         pady=(gui_theme.SPACE_XS // 2, 0))
                extras.append(lbl)
                cur += 1

        for idx, side in enumerate(sides):
            cols.columnconfigure(idx, weight=1, uniform='result_side')
            block, pairs, extras, next_row = make_block(
                cols, idx, len(sides), side, side_summary(side))
            add_warning(block, next_row, side, extras)
            bind_wrap(block, pairs, extras)

        self._detail_frame = ttk.Frame(self._result_content, style=gui_theme.STYLE_CARD)
        detail_cols = ttk.Frame(self._detail_frame, style=gui_theme.STYLE_CARD)
        detail_cols.pack(fill='x', pady=(gui_theme.SPACE_XS, 0))
        for idx, side in enumerate(sides):
            detail_cols.columnconfigure(idx, weight=1, uniform='result_side')
            block, pairs, extras, detail_row = make_block(
                detail_cols, idx, len(sides), side, side_details(side))
            add_members(block, detail_row, side, extras)
            bind_wrap(block, pairs, extras)

        self._detail_btn = tk.Label(self._result_content, text='展开详细指标 ▾',
                                    bg=gui_theme.COLOR_CARD, fg=gui_theme.COLOR_PRIMARY,
                                    font=self._hint_font.name, anchor='w', cursor='hand2')
        self._detail_btn.pack(fill='x', pady=(gui_theme.SPACE_XS, 0))
        self._detail_btn.bind('<Button-1>', lambda _e: self._on_detail_toggle())

    def _on_detail_toggle(self):
        btn = getattr(self, '_detail_btn', None)
        frame = getattr(self, '_detail_frame', None)
        if btn is None or frame is None:
            return
        try:
            if not (btn.winfo_exists() and frame.winfo_exists()):
                return
        except Exception:
            return
        self._detail_open = not getattr(self, '_detail_open', False)
        if self._detail_open:
            frame.pack(fill='x', pady=(gui_theme.SPACE_XS, 0))
            btn.configure(text='收起详细指标 ▴')
        else:
            frame.pack_forget()
            btn.configure(text='展开详细指标 ▾')

    def _show_result_hint(self, text, error=False):
        lbl = self._result_hint
        if lbl is not None:
            try:
                if lbl.winfo_exists():
                    lbl.configure(text=text,
                                  fg=gui_theme.COLOR_ERROR if error else gui_theme.COLOR_SUCCESS)
                    if not lbl.winfo_manager():
                        lbl.grid(row=2, column=0, columnspan=2, sticky='w',
                                 pady=(gui_theme.SPACE_XS, 0))
                    return
            except Exception:
                pass
        self._append_log(text + '\n', 'error' if error else 'success')

    def _coordinate_text(self, res):
        lines = []
        for side in res.get('sides') or []:
            if not isinstance(side, dict):
                continue
            coord = side.get('coordinate') or {}
            if not isinstance(coord, dict) or not all(
                    k in coord for k in ('x_ML', 'y_AP', 'z_DV_bregma')):
                continue
            try:
                line = '%s 注射坐标 x(ML)=%+.2f  y(AP)=%.2f  z(DV)=%+.2f mm' % (
                    _side_label(side.get('side')), float(coord['x_ML']),
                    float(coord['y_AP']), float(coord['z_DV_bregma']))
            except (TypeError, ValueError):
                continue
            lines.append(line)
        return '\n'.join(lines)

    def _copy_coords(self, res):
        text = self._coordinate_text(res) if isinstance(res, dict) else ''
        if not text:
            self._show_result_hint('没有可复制的坐标', error=True)
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
        except Exception:
            self._show_result_hint('复制失败：请手动选中坐标文字复制', error=True)
            return
        self._show_result_hint('已复制注射坐标到剪贴板', error=False)

    # ---------------- 运行 ----------------
    def _set_busy(self, busy):
        state = 'disabled' if busy else 'normal'
        self.run_btn.configure(state=state)
        self.find_btn.configure(state=state)

    def _show_progress(self):
        try:
            if not self.progress.winfo_manager():
                self.progress.pack(side='right', padx=(gui_theme.SPACE_SM, 0))
            self.progress.start(12)
        except Exception:
            pass

    def _stop_progress(self):
        try:
            self.progress.stop()
            if self.progress.winfo_manager():
                self.progress.pack_forget()
        except Exception:
            pass

    def _on_run(self):
        if self.worker and self.worker.is_alive():
            return
        self._clear_field_errors()
        try:
            args = self._collect_args()
        except ValueError as e:
            self._show_validation_error(e)
            return
        mode = self.mode_var.get()
        fn = _MODE_FUNCS[mode]
        self._save_config()
        self._render_result(None)
        self._set_busy(True)
        self.status_var.set('测量中…')
        self._show_progress()
        self._log_section('开始测量：%s' % dict(MODES).get(mode, mode))
        self.worker = threading.Thread(target=self._run, args=(fn, args, mode), daemon=True)
        self.worker.start()

    def _worker_context(self, args, mode):
        abbrs = getattr(args, 'abbr', None) if args is not None else None
        if isinstance(abbrs, (list, tuple)):
            abbr_text = '、'.join(str(a) for a in abbrs)
        else:
            abbr_text = str(abbrs or '')
        pdf = getattr(args, 'pdf', None) if args is not None else None
        page = getattr(args, 'page', None) if args is not None else None
        return self._make_context(pdf=pdf, page=page, abbr=abbr_text, mode=mode)

    def _make_context(self, pdf=None, page=None, abbr=None, mode=None):
        ctx = {}
        if mode:
            ctx['mode'] = mode
        if pdf:
            ctx['pdf_path'] = str(pdf)
        if page is not None:
            ctx['page'] = page
        if abbr:
            ctx['abbr'] = str(abbr)
        source = pdf if pdf else core.DEFAULT_PDF
        if source:
            try:
                doc = core.open_doc(source)
                try:
                    page_count = int(doc.page_count)
                finally:
                    try:
                        doc.close()
                    except Exception:
                        pass
                if page_count > 0:
                    ctx['page_count'] = page_count
            except Exception:
                pass
        return ctx

    def _run(self, fn, args, mode):
        """工作线程：替换 stdout 后执行测量，print 输出全部进入日志队列。"""
        old, sys.stdout = sys.stdout, _QueueWriter(self.q)
        ok = False
        try:
            res = fn(args)
            if isinstance(res, dict):
                self.q.put(('RESULT', res))
            ok = True
        except Exception as exc:
            try:
                ctx = self._worker_context(args, mode)
            except Exception:
                ctx = None
            self.q.put(('ERROR', exc, ctx))
        finally:
            sys.stdout = old
            self.q.put(('DONE', mode, ok))

    def _on_find(self):
        if self.worker and self.worker.is_alive():
            return
        self._clear_field_errors()
        pdf = self.pdf_var.get().strip()
        if not pdf:
            self.status_var.set('查找失败')
            self._report_error(RuntimeError(
                '图谱 PDF 路径为空。请点「浏览…」选择示意图版 PDF，或把文件放到程序同目录的 '
                'resources/ 下并命名为 Paxinos脑图谱(第五版)-示意图.pdf'),
                {'mode': 'find', 'pdf_path': ''})
            return
        if not Path(pdf).is_file():
            self.status_var.set('查找失败')
            self._report_error(RuntimeError(
                '图谱 PDF 不存在：%s。请点「浏览…」重新选择示意图版 PDF，或把文件放到程序同目录的 '
                'resources/ 下并命名为 Paxinos脑图谱(第五版)-示意图.pdf' % pdf),
                {'mode': 'find', 'pdf_path': pdf})
            return
        abbrs = cli.parse_abbrs(self.abbr_var.get())
        if not abbrs:
            exc = _FieldError(
                '请填写核团缩写（与图上标签一致，如 AD、MD、AVDM；多个缩写用逗号或空格分隔）',
                'abbr')
            msg = self._show_validation_error(exc)
            self.status_var.set('查找失败')
            self._append_log('[查找失败] %s\n' % msg, 'error')
            return
        self._save_config()
        self._set_busy(True)
        self.status_var.set('查找中…')
        self._show_progress()
        self._log_section('查找核团：%s' % '、'.join(abbrs))
        self.worker = threading.Thread(target=self._run_find, args=(abbrs, pdf), daemon=True)
        self.worker.start()

    def _run_find(self, abbrs, pdf):
        """工作线程：纯文本扫描 PDF 查找标签页（不触碰 tkinter）。"""
        old, sys.stdout = sys.stdout, _QueueWriter(self.q)
        ok = False
        try:
            res = search.search_pdf(pdf_path=pdf, abbrs=abbrs, progress=print)
            self.q.put(('FIND_OK', res, abbrs))
            ok = True
        except Exception as exc:
            try:
                ctx = self._make_context(pdf=pdf, abbr='、'.join(abbrs), mode='find')
            except Exception:
                ctx = None
            self.q.put(('ERROR', exc, ctx))
        finally:
            sys.stdout = old
            self.q.put(('DONE', 'find', ok))

    def _report_error(self, exc, context=None):
        gui_errors.show_error(self.root, exc, context)

    def _on_worker_error(self, exc, ctx):
        self._append_log('\n[出错]\n', 'error')
        try:
            tb = ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        except Exception:
            tb = '%s: %s\n' % (type(exc).__name__, exc)
        self._append_log(tb, 'error')
        self._report_error(exc, ctx)

    def _poll(self):
        try:
            while True:
                item = self.q.get_nowait()
                if isinstance(item, tuple):
                    kind = item[0]
                    if kind == 'DONE':
                        self._on_done(item[1], item[2] if len(item) > 2 else True)
                    elif kind == 'RESULT':
                        self._render_result(item[1])
                    elif kind == 'ERROR':
                        self._on_worker_error(item[1], item[2])
                    elif kind == 'FIND_OK':
                        self._on_find_done(item[1], item[2])
                    elif kind == 'FIND_ERR':
                        self._report_error(RuntimeError(item[1]),
                                           {'mode': 'find', 'pdf_path': self.pdf_var.get().strip()})
                        self._append_log(item[2], 'error')
                else:
                    self._append_log(item)
        except queue.Empty:
            pass
        finally:
            try:
                self.root.after(100, self._poll)
            except Exception:
                pass

    def _on_done(self, mode, ok=True):
        self._stop_progress()
        self._set_busy(False)
        if not ok:
            self.status_var.set('查找失败' if mode == 'find' else '出错')
            if mode == 'find':
                self._append_log('\n[查找失败]\n', 'error')
            return
        if mode == 'find':
            return
        self.status_var.set('完成')
        self._append_log('[完成]\n', 'success')
        if mode in ('nucleus', 'all') and not self.nosave_var.get():
            self._refresh_preview()
        else:
            self.annot_viewer.clear()

    def _on_search_index(self, index, item):
        """翻页时把当前命中页的页码回填到「PDF 页码」，便于直接测量。"""
        page_no = item.get('page_no')
        if page_no:
            self.page_var.set(str(page_no))

    def _on_find_done(self, res, abbrs):
        pdf = res.get('pdf') or self.pdf_var.get().strip()
        scale = _FIND_DPI / 72.0
        items = []
        for hit in res.get('hits') or []:
            abbr = hit.get('abbr')
            page_no = hit.get('page_no')
            bregma = hit.get('bregma')
            labels = hit.get('labels') or []
            br_txt = '%.2f' % bregma if bregma is not None else '-'
            title = '%s · 第 %d 页 · Figure %s · Bregma %s mm' % (
                abbr, page_no, hit.get('figure_no'), br_txt)
            if hit.get('nonstandard'):
                title += '（非标准页）'
            points = [(float(lab['x_pt']) * scale, float(lab['y_pt']) * scale)
                      for lab in labels]
            focus = max(points, key=lambda p: p[0]) if points else None
            items.append({
                'title': title,
                'loader': self._make_page_loader(pdf, page_no, labels, abbr),
                'focus': focus,
                'label_points': points,
                'page_no': page_no,
            })
        # 多个核团时，查找核团以第一个核团为准（初始定位与翻页起点取第一个核团的首个命中页，其余核团仍按缩写分组列出）
        self.search_viewer.set_items(items, start=0)
        self.notebook.select(self.search_tab)
        self.status_var.set('查找完成')
        self._append_log('共扫描 %s 页，命中 %d 页，用时 %.2f s\n' % (
            res.get('scanned', 0), len(items), res.get('elapsed', 0.0)), 'success')

    @staticmethod
    def _make_page_loader(pdf, page_no, labels, abbr):
        """返回懒加载函数：主线程内独立打开 PDF、渲染该页命中标签后关闭文档。"""
        def load():
            doc = core.open_doc(pdf)
            try:
                page = doc[page_no - 1]
                return search.render_page(page, dpi=_FIND_DPI, labels=labels, abbr=abbr)
            finally:
                try:
                    doc.close()
                except Exception:
                    pass
        return load

    # ---------------- 参数与配置 ----------------
    def _collect_args(self):
        try:
            page = int(self.page_var.get())
        except ValueError:
            raise _FieldError('页码必须是整数', 'page')
        if page < 1:
            raise _FieldError('页码从 1 开始', 'page')
        abbrs = cli.parse_abbrs(self.abbr_var.get())
        merge = self.merge_var.get()
        if self.mode_var.get() in ('nucleus', 'all'):
            if not abbrs:
                raise _FieldError('核团测量需要填写缩写', 'abbr')
            if merge and len(abbrs) < 2:
                raise _FieldError('脑区合并需要填写至少两个缩写，用逗号或空格分隔', 'abbr')
            if not merge and len(abbrs) > 1:
                raise _FieldError('填写了多个缩写，请勾选「脑区合并」，或只保留一个', 'abbr')
        try:
            dpi = int(self.dpi_var.get())
        except ValueError:
            raise _FieldError('高级参数中 dpi / 窗口 / 面积阈值必须是数字', 'dpi')
        try:
            window = float(self.window_var.get())
        except ValueError:
            raise _FieldError('高级参数中 dpi / 窗口 / 面积阈值必须是数字', 'window')
        try:
            min_area = float(self.minarea_var.get())
        except ValueError:
            raise _FieldError('高级参数中 dpi / 窗口 / 面积阈值必须是数字', 'minarea')
        try:
            max_area = float(self.maxarea_var.get())
        except ValueError:
            raise _FieldError('高级参数中 dpi / 窗口 / 面积阈值必须是数字', 'maxarea')
        if not (72 <= dpi <= 2400):
            raise _FieldError('dpi 需在 72 至 2400 之间', 'dpi')
        pdf = self.pdf_var.get().strip()
        out = self.out_var.get().strip() or str(_BASE / 'output')
        return SimpleNamespace(pdf=pdf or None, page=page, abbr=abbrs or ['AD'], merge=merge,
                               dpi=dpi, window=window, min_area=min_area,
                               max_area=max_area, out=out,
                               no_save=self.nosave_var.get(), list=self.list_var.get())

    def _load_config(self):
        try:
            return json.loads(_CONFIG_FILE.read_text(encoding='utf-8'))
        except Exception:
            return {}

    def _fill_from_config(self):
        c = self._cfg
        self.pdf_var.set(c.get('pdf', '') or self._default_pdf())
        self.out_var.set(c.get('out', str(_BASE / 'output')))
        self.page_var.set(str(c.get('page', 43)))
        self.abbr_var.set(c.get('abbr', 'AD'))
        self.merge_var.set(bool(c.get('merge', False)))
        self._on_merge_toggle()

    @staticmethod
    def _default_pdf():
        """常见位置的图谱 PDF：atlas_core 的默认路径，以及 resources/ 子目录。"""
        cands = [core.DEFAULT_PDF,
                 _BASE / 'resources' / 'Paxinos脑图谱(第五版)-示意图.pdf']
        for c in cands:
            if c and Path(c).is_file():
                return str(c)
        return ''

    def _save_config(self):
        try:
            _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            data = {'pdf': self.pdf_var.get().strip(), 'out': self.out_var.get().strip(),
                    'page': self.page_var.get(), 'abbr': self.abbr_var.get().strip(),
                    'merge': self.merge_var.get(),
                    'advanced_open': bool(getattr(self, '_adv_open', False)),
                    'log_open': bool(getattr(self, '_log_open', False))}
            _CONFIG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                    encoding='utf-8')
        except Exception:
            pass

    def _on_close(self):
        self._save_config()
        self.root.destroy()

    # ---------------- 预览与杂项 ----------------
    def _refresh_preview(self):
        out = Path(self.out_var.get().strip() or (_BASE / 'output'))
        try:
            abbrs = cli.parse_abbrs(self.abbr_var.get()) or ['AD']
            page = int(self.page_var.get())
            if self.merge_var.get():
                pat = 'merge_%s_p%d_*.png' % (nuc.merge_tag(abbrs), page)
            else:
                pat = 'nucleus_%s_p%d_*.png' % (abbrs[0], page)
            paths = sorted(out.glob(pat)) if out.is_dir() else []
        except ValueError:
            paths = []
        items = [{'title': p.name,
                  'loader': (lambda p=p: Image.open(p).convert('RGB')),
                  'focus': None} for p in paths]
        self.annot_viewer.set_items(items)
        if paths:
            self.notebook.select(self.annot_tab)

    def _classify_line(self, line):
        s = line.strip()
        if not s:
            return None
        if s.startswith(('[出错]', '[查找失败]', '错误：', '错误:', 'Traceback', 'traceback')) \
                or 'Traceback (most recent call last)' in s:
            return 'error'
        if s.startswith(('Warning:', 'warning:', '警告：', '警告:')):
            return 'warning'
        return None

    def _append_log(self, text, tag=None):
        if not text:
            return
        try:
            self.log.configure(state='normal')
            if tag:
                self.log.insert('end', text, (tag,))
            else:
                for line in text.splitlines(keepends=True):
                    t = self._classify_line(line)
                    self.log.insert('end', line, (t,) if t else ())
            self.log.see('end')
            self.log.configure(state='disabled')
        except Exception:
            pass

    def _log_section(self, title):
        stamp = time.strftime('%H:%M:%S')
        self._append_log('[%s] ' % stamp, 'timestamp')
        self._append_log(title + '\n', 'section')

    def _callback_context(self):
        ctx = {}
        try:
            ctx['pdf_path'] = self.pdf_var.get().strip()
        except Exception:
            pass
        try:
            ctx['page'] = self.page_var.get()
        except Exception:
            pass
        try:
            ctx['abbr'] = self.abbr_var.get().strip()
        except Exception:
            pass
        try:
            ctx['mode'] = self.mode_var.get()
        except Exception:
            pass
        return ctx

    def _browse_pdf(self):
        p = filedialog.askopenfilename(title='选择图谱 PDF',
                                       filetypes=[('PDF 文件', '*.pdf'), ('所有文件', '*.*')])
        if p:
            self.pdf_var.set(p)

    def _browse_out(self):
        d = filedialog.askdirectory(title='选择输出目录')
        if d:
            self.out_var.set(d)

    def _open_out(self):
        out = self.out_var.get().strip() or str(_BASE / 'output')
        try:
            Path(out).mkdir(parents=True, exist_ok=True)
            os.startfile(out)
        except Exception as exc:
            self._report_error(exc, {'out': out})

    def _open_temp(self):
        d = _temp_dir()
        try:
            d.mkdir(parents=True, exist_ok=True)
            os.startfile(d)
        except Exception as exc:
            self._report_error(exc, {'out': str(d)})


def main():
    gui_theme.apply_dpi_awareness()
    root = tk.Tk()
    gui_theme.setup(root)
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
