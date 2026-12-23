# -*- coding: utf-8 -*-
"""Paxinos 图谱自动测量 GUI（PySide6）。

与旧版 tkinter 界面共用同一套业务层：以 SimpleNamespace 构造与 argparse
同形的 args 对象，直接调用 paxinos_auto 的 cmd_* 函数；运行期间把
sys.stdout 临时替换为写入 queue.Queue 的代理对象，业务层 print 输出因此
自动进入日志区。测量在后台线程执行，主线程用 QTimer 每 100ms 轮询队列，
worker 线程绝不触碰任何 Qt 对象。

界面结构（与旧版 tkinter 对等）：
    测量参数卡片（图谱 PDF / 输出目录 / 页码 / 缩写 / 脑区合并 / 运行模式）
    高级参数折叠卡片（dpi / 窗口半径 / 最小面积 / 最大面积 + 两个开关）
    操作栏（查找核团 / 开始测量 / 显示详细日志 / 打开输出目录 / 打开临时目录）
    底部水平分割：左 ResultCard，右 QTabWidget（查找结果 / 标注图，均为 ImageViewerQt）
    底部运行日志（默认折叠，由「显示详细日志」按钮切换）

用法
----
    python paxinos_gui_qt.py
"""
from __future__ import annotations

import json
import os
import queue
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from types import SimpleNamespace

import PIL.Image
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QSizePolicy, QSpinBox, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

import atlas_core as core
import atlas_nucleus as nuc
import atlas_search as search
import paxinos_auto as cli
import qt_errors
import qt_theme
from paxinos_viewer_qt import ImageViewerQt
from qt_result_card import ResultCard


# ---- 路径与配置 ----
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

# 运行模式：(配置值, 界面标签)，顺序与旧版一致
MODES = (
    ('nucleus', '核团测量'),
    ('all', '标定+轮廓+核团'),
    ('calibrate', '仅标定'),
    ('outline', '轮廓极值'),
)
_FIND_DPI = 200
# 查找结果初始聚焦缩放：200 dpi 渲染下图上标签约 14–20px，0.5 倍时约 7–10px
# 足以辨认，且视口可见约 1500×600 图像像素（约 2/3 页宽）而不是整页缩成 0.18。
_FIND_INITIAL_SCALE = 0.5
_ADV_FIELDS = ('dpi', 'window', 'minarea', 'maxarea')

# 默认值（与旧版 _init_vars 一致）
_DEFAULTS = {
    'page': 43,
    'abbr': 'AD',
    'merge': False,
    'dpi': '900',
    'window': '0.8',
    'min_area': '0.01',
    'max_area': '1.5',
}


def _parse_bool(value):
    """安全解析配置里的布尔值：字符串 "false"/"0" 等不会被 bool() 误判为真。"""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in ('', '0', 'false', 'no', 'off', 'none', 'null', 'f', 'n'):
        return False
    if text in ('1', 'true', 'yes', 'on', 't', 'y'):
        return True
    return False


def _config_int(value, default):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        try:
            return int(default)
        except Exception:
            return 0


def _card_outer(content):
    """qt_theme.card 返回内容区；取回外层圆角卡片 QFrame 以便加入布局。"""
    frame = getattr(content, '_card_frame', None)
    if frame is not None:
        return frame
    try:
        return content.parentWidget() or content
    except Exception:
        return content


def _default_pdf():
    """常见位置的图谱 PDF：atlas_core 的默认路径、resources/ 子目录，
    以及单文件 exe 解压目录（sys._MEIPASS）下的 resources/。"""
    cands = [core.DEFAULT_PDF,
             _BASE / 'resources' / 'Paxinos脑图谱(第五版)-示意图.pdf']
    mei = getattr(sys, '_MEIPASS', None)
    if mei:
        cands.append(Path(mei) / 'resources' / 'Paxinos脑图谱(第五版)-示意图.pdf')
    for c in cands:
        if c and Path(c).is_file():
            return str(c)
    return ''


def _load_config():
    """读取配置；文件缺失或损坏一律当作空配置。"""
    try:
        data = json.loads(_CONFIG_FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_config(data):
    """写配置；失败静默忽略，不影响测量流程。"""
    try:
        _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        _CONFIG_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    except Exception:
        pass


# ---- 线程与队列 ----
class _FieldError(ValueError):
    """带字段名的中文参数校验异常；消息保持人话，供内联提示定位字段。"""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.field = field


class _QueueWriter:
    """sys.stdout 代理：print 内容写入队列，由主线程取走显示。"""

    def __init__(self, q):
        self._q = q

    def write(self, s):
        if s:
            self._q.put(s)

    def flush(self):
        pass


def _cmd_all_with_result(args):
    """all 模式：GUI 侧依次调用标定、轮廓、核团，返回核团测量的结构化结果。"""
    cli.cmd_calibrate(args)
    print()
    cli.cmd_outline(args)
    print()
    return cli.cmd_nucleus(args)


_MODE_FUNCS = {
    'nucleus': cli.cmd_nucleus,
    'all': _cmd_all_with_result,
    'calibrate': cli.cmd_calibrate,
    'outline': cli.cmd_outline,
}


# ---- 主窗口 ----
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.q = queue.Queue()
        self.worker = None
        self._last_args = None
        self._last_mode = None
        self._field_errors = {}
        self._adv_open = False
        self._log_open = False
        self._force_close = False
        self._closing_wait = False
        self._error_dialog = None
        self._base_min_h = 720
        self._search_source = None
        self._find_abbrs = []

        self.setWindowTitle('Paxinos 图谱自动测量 v%s' % cli.__version__)
        self._place_window()

        central = QWidget(self)
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(qt_theme.SPACE_MD, qt_theme.SPACE_MD,
                                qt_theme.SPACE_MD, qt_theme.SPACE_MD)
        root.setSpacing(qt_theme.SPACE_SM)
        self._root_layout = root

        self._build_form(root)
        self._build_advanced(root)
        self._build_actions(root)
        self._build_results(root)
        self._build_output(root)

        self._fill_from_config()

        # 主线程轮询队列，worker 线程绝不触碰任何 Qt 对象
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(100)

        # 未捕获异常也走人话错误面板
        try:
            qt_errors.install_excepthook(QApplication.instance(),
                                         context_fn=self._callback_context)
        except Exception:
            pass

    # ---------------- 窗口尺寸 ----------------
    def _place_window(self):
        """初始 1280×800，按屏幕可用区域钳制；最小尺寸保证结果区不塌缩。"""
        try:
            screen = QApplication.primaryScreen()
            avail = screen.availableGeometry() if screen else None
        except Exception:
            avail = None
        base_min_w, base_min_h = 1180, 780
        if avail is not None:
            w = min(1280, max(avail.width() - 40, 640))
            h = min(800, max(avail.height() - 80, 480))
            self.setGeometry(avail.x() + (avail.width() - w) // 2,
                             avail.y() + (avail.height() - h) // 2, w, h)
            min_w = min(base_min_w, max(avail.width(), 640))
            min_h = min(base_min_h, max(avail.height(), 480))
            self.setMinimumSize(min_w, min_h)
        else:
            self.resize(1280, 800)
            self.setMinimumSize(base_min_w, base_min_h)
        self._base_min_h = self.minimumHeight()

    # ---------------- 界面构建 ----------------
    def _field(self, parent, label, factory, hint=None, field=None,
               label_width=12, hint_position='below'):
        """field_row 包装：可选在字段下方添加一行内联错误提示标签。"""
        row = qt_theme.field_row(parent, label, factory, hint=hint,
                                  label_width=label_width, card=True,
                                  hint_position=hint_position)
        if field:
            err = QLabel('', row)
            err.setFont(qt_theme.make_font('hint'))
            err.setStyleSheet('color: %s; background: transparent;' % qt_theme.COLOR_ERROR)
            err.setWordWrap(True)
            err.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            err.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            layout = row.layout()
            if layout is not None:
                layout.addWidget(err, 2, 1,
                                 Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
            err.setVisible(False)
            self._field_errors[field] = err
        return row

    def _build_form(self, root):
        """参数区卡片：图谱 PDF / 输出目录 / 页码 / 缩写 / 脑区合并 / 运行模式。"""
        param = qt_theme.card(self, title='测量参数',
                              padding=(qt_theme.SPACE_LG, qt_theme.SPACE_SM))
        self._param_frame = _card_outer(param)
        lay = param.layout()

        # 第一行：图谱 PDF 与输出目录左右两列
        paths = QWidget(param)
        paths_lay = QHBoxLayout(paths)
        paths_lay.setContentsMargins(0, 0, 0, 0)
        paths_lay.setSpacing(qt_theme.SPACE_MD)

        def pdf_factory(master):
            box = QWidget(master)
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(qt_theme.SPACE_SM)
            self.pdf_edit = QLineEdit(box)
            self.pdf_edit.setPlaceholderText('选择 Paxinos 示意图版 PDF')
            self.pdf_edit.setClearButtonEnabled(True)
            browse = QPushButton('浏览…', box)
            browse.setProperty('variant', 'secondary')
            browse.clicked.connect(self._browse_pdf)
            h.addWidget(self.pdf_edit, 1)
            h.addWidget(browse)
            return box

        def out_factory(master):
            box = QWidget(master)
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(qt_theme.SPACE_SM)
            self.out_edit = QLineEdit(box)
            self.out_edit.setPlaceholderText('测量结果与标注图的保存目录')
            self.out_edit.setClearButtonEnabled(True)
            browse = QPushButton('浏览…', box)
            browse.setProperty('variant', 'secondary')
            browse.clicked.connect(self._browse_out)
            h.addWidget(self.out_edit, 1)
            h.addWidget(browse)
            return box

        pdf_row = self._field(paths, '图谱 PDF', pdf_factory, label_width=7)
        out_row = self._field(paths, '输出目录', out_factory, label_width=7)
        paths_lay.addWidget(pdf_row, 1)
        paths_lay.addWidget(out_row, 1)
        lay.addWidget(paths)

        # 第二行：PDF 页码 / 核团缩写 / 脑区合并
        mid = QWidget(param)
        mid_lay = QHBoxLayout(mid)
        mid_lay.setContentsMargins(0, 0, 0, 0)
        mid_lay.setSpacing(qt_theme.SPACE_MD)

        def page_factory(master):
            spin = QSpinBox(master)
            spin.setRange(1, 9999)
            spin.setValue(_DEFAULTS['page'])
            spin.setFixedWidth(90)
            qt_theme.tooltip(spin, '页码 = Figure 号 + 6')
            self.page_spin = spin
            return spin

        def abbr_factory(master):
            edit = QLineEdit(master)
            edit.setPlaceholderText('如 AD；多个用逗号或空格分隔')
            qt_theme.tooltip(edit, '与页面标签一致，如 AD、MD、AVDM；多个缩写用逗号或空格分隔')
            self.abbr_edit = edit
            return edit

        def merge_factory(master):
            chk = QCheckBox('把多个脑区当作一个整体测量', master)
            qt_theme.tooltip(
                chk, '勾选后核团缩写可填多个（逗号/空格分隔）；测量模式为核团或全部时生效')
            self.merge_chk = chk
            chk.toggled.connect(self._on_merge_toggle)
            return chk

        page_row = self._field(mid, 'PDF 页码', page_factory, field='page',
                               label_width=7)
        self.abbr_row = self._field(
            mid, '核团缩写', abbr_factory, field='abbr',
            hint='与图上标签一致，如 AD、MD、AVDM', label_width=5)
        merge_row = self._field(mid, '脑区合并', merge_factory, label_width=5)
        mid_lay.addWidget(page_row, 0)
        mid_lay.addWidget(self.abbr_row, 1)
        mid_lay.addWidget(merge_row, 0)
        lay.addWidget(mid)

        # 第三行：运行模式（分段按钮）
        def mode_factory(master):
            seg = qt_theme.segmented(master, MODES)
            self.mode_seg = seg
            return seg

        mode_row = self._field(param, '运行模式', mode_factory, label_width=7)
        lay.addWidget(mode_row)

        root.addWidget(self._param_frame)

    def _build_advanced(self, root):
        """高级参数折叠卡片：标题行 + 两个开关 + 可折叠四项参数。"""
        adv = qt_theme.card(self, title=None,
                            padding=(qt_theme.SPACE_MD, qt_theme.SPACE_SM))
        self._adv_frame = _card_outer(adv)
        lay = adv.layout()

        header = QWidget(adv)
        h = QHBoxLayout(header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(qt_theme.SPACE_SM)
        title = QLabel('高级参数', header)
        title.setFont(qt_theme.make_font('section'))
        self.list_chk = QCheckBox('列出候选区域', header)
        qt_theme.tooltip(self.list_chk, '仅列出候选区域，不进入测量')
        self.nosave_chk = QCheckBox('只看不保存', header)
        qt_theme.tooltip(self.nosave_chk, '跳过保存标注图与 JSON')
        self.adv_toggle_btn = QPushButton('展开高级参数', header)
        self.adv_toggle_btn.setProperty('variant', 'secondary')
        self.adv_toggle_btn.clicked.connect(self._on_adv_toggle)
        h.addWidget(title)
        h.addSpacing(qt_theme.SPACE_SM)
        h.addWidget(self.list_chk)
        h.addWidget(self.nosave_chk)
        h.addStretch(1)
        h.addWidget(self.adv_toggle_btn)
        lay.addWidget(header)

        self._adv_body = QWidget(adv)
        body = QHBoxLayout(self._adv_body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(qt_theme.SPACE_MD)
        specs = (
            ('渲染 dpi', 'dpi_edit', 'dpi', _DEFAULTS['dpi'],
             '72 至 2400，数字越大越清晰也越慢'),
            ('窗口半径', 'window_edit', 'window', _DEFAULTS['window'],
             '标签周围取样窗口半径（mm）'),
            ('最小面积', 'minarea_edit', 'minarea', _DEFAULTS['min_area'],
             '候选区域最小面积（mm²）'),
            ('最大面积', 'maxarea_edit', 'maxarea', _DEFAULTS['max_area'],
             '候选区域最大面积（mm²）'),
        )
        for label, attr, field, default, hint in specs:
            def factory(master, attr=attr, default=default, hint=hint):
                edit = QLineEdit(master)
                edit.setText(default)
                edit.setMaximumWidth(140)
                qt_theme.tooltip(edit, hint)
                setattr(self, attr, edit)
                return edit

            row = self._field(self._adv_body, label, factory, field=field,
                              label_width=6)
            qt_theme.tooltip(row, hint)
            body.addWidget(row, 1)
        self._adv_body.setVisible(False)
        lay.addWidget(self._adv_body)
        root.addWidget(self._adv_frame)

    def _build_actions(self, root):
        """操作栏：五个按钮按固定顺序排列；状态与 busy 进度条靠右。"""
        act = qt_theme.card(self, title=None,
                            padding=(qt_theme.SPACE_MD, qt_theme.SPACE_SM))
        self._actions_frame = _card_outer(act)
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(qt_theme.SPACE_SM)

        self.find_btn = QPushButton('查找核团', act)
        self.find_btn.setProperty('variant', 'secondary')
        self.find_btn.clicked.connect(self._on_find)

        self.run_btn = QPushButton('开始测量', act)
        self.run_btn.setProperty('variant', 'primary')
        self.run_btn.clicked.connect(self._on_run)

        self.log_toggle_btn = QPushButton('显示详细日志', act)
        self.log_toggle_btn.setProperty('variant', 'secondary')
        self.log_toggle_btn.clicked.connect(self._on_log_toggle)

        self.out_btn = QPushButton('打开输出目录', act)
        self.out_btn.setProperty('variant', 'secondary')
        self.out_btn.clicked.connect(self._open_out)

        self.temp_btn = QPushButton('打开临时目录', act)
        self.temp_btn.setProperty('variant', 'secondary')
        self.temp_btn.clicked.connect(self._open_temp)

        for btn in (self.find_btn, self.run_btn, self.log_toggle_btn,
                    self.out_btn, self.temp_btn):
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setMinimumHeight(qt_theme.CONTROL_H)
            bar.addWidget(btn)

        bar.addStretch(1)
        self.status_label = QLabel('就绪', act)
        self.status_label.setFont(qt_theme.make_font('body'))
        bar.addWidget(self.status_label)

        self.progress = QProgressBar(act)
        self.progress.setRange(0, 0)  # busy 模式：不确定进度
        self.progress.setFixedWidth(160)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        bar.addWidget(self.progress)

        act.layout().addLayout(bar)
        root.addWidget(self._actions_frame)

    def _build_results(self, root):
        """底部水平 QSplitter：左 ResultCard，右两页签 ImageViewerQt。"""
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter = splitter
        splitter.setChildrenCollapsible(False)

        # 左：测量结果卡
        self.result_card = ResultCard(splitter)
        self.result_card.setMinimumHeight(300)
        splitter.addWidget(self.result_card)

        # 右：查找结果 / 标注图
        tabs = QTabWidget()
        self.tabs = tabs

        self.search_tab = QWidget()
        sl = QVBoxLayout(self.search_tab)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(qt_theme.SPACE_XS)
        # 来源提示：区分「本次刚完成查找」与「测量后保留的上次查找结果」
        self.search_source_label = QLabel('', self.search_tab)
        self.search_source_label.setFont(qt_theme.make_font('hint'))
        self.search_source_label.setStyleSheet(
            'color: %s; background: transparent;' % qt_theme.COLOR_TEXT_MUTED)
        self.search_source_label.setWordWrap(True)
        self.search_source_label.setVisible(False)
        sl.addWidget(self.search_source_label)
        self.search_viewer = ImageViewerQt(
            self.search_tab,
            empty_hint='先点「查找核团」，这里显示命中的图谱页',
            on_index_change=self._on_search_index,
            initial_scale=_FIND_INITIAL_SCALE)
        self.search_viewer.setMinimumHeight(380)
        sl.addWidget(self.search_viewer)
        tabs.addTab(self.search_tab, '查找结果')

        self.annot_tab = QWidget()
        al = QVBoxLayout(self.annot_tab)
        al.setContentsMargins(0, 0, 0, 0)
        self.annot_viewer = ImageViewerQt(
            self.annot_tab, empty_hint='测量完成后在此显示标注图')
        self.annot_viewer.setMinimumHeight(380)
        al.addWidget(self.annot_viewer)
        tabs.addTab(self.annot_tab, '标注图')

        # 保证两个页签（含非当前页）的画布视口都不低于 250px，最小窗口不塌缩
        for viewer in (self.search_viewer, self.annot_viewer):
            try:
                viewer._view.viewport().setMinimumHeight(252)
            except Exception:
                pass

        splitter.addWidget(tabs)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([580, 680])
        root.addWidget(splitter, 1)

    def _build_output(self, root):
        """底部运行日志区：默认折叠，按钮切换。"""
        log_content = qt_theme.card(self, title='运行日志',
                                    padding=(qt_theme.SPACE_MD, qt_theme.SPACE_SM))
        self.log_frame = _card_outer(log_content)
        lay = log_content.layout()
        self.log_edit = QPlainTextEdit(log_content)
        self.log_edit.setReadOnly(True)
        self.log_edit.setMaximumBlockCount(5000)
        self.log_edit.setPlaceholderText('运行日志')
        self.log_edit.setFixedHeight(110)
        qt_theme.configure_log_tags(self.log_edit)
        lay.addWidget(self.log_edit)
        self.log_frame.setVisible(False)
        root.addWidget(self.log_frame, 0)

    # ---------------- 配置读写与填充 ----------------
    def _fill_from_config(self):
        c = _load_config()
        pdf = str(c.get('pdf', '') or '').strip()
        # 配置里的路径可能已失效（单文件 exe 会把 PDF 解压到 sys._MEIPASS 临时目录，
        # 退出后该目录即消失），失效时回退到自动探测，避免下次启动填一个死路径。
        if not pdf or not Path(pdf).is_file():
            pdf = _default_pdf()
        self.pdf_edit.setText(pdf)
        self.pdf_edit.setCursorPosition(0)
        out = str(c.get('out', '') or '').strip() or str(_BASE / 'output')
        self.out_edit.setText(out)
        self.out_edit.setCursorPosition(0)
        page = _config_int(c.get('page', _DEFAULTS['page']), _DEFAULTS['page'])
        self.page_spin.setValue(max(1, min(9999, page)))
        abbr = str(c.get('abbr', '') or _DEFAULTS['abbr'])
        self.abbr_edit.setText(abbr)
        self.merge_chk.setChecked(_parse_bool(c.get('merge', False)))
        self._on_merge_toggle(self.merge_chk.isChecked())
        self._adv_open = _parse_bool(c.get('advanced_open', False))
        self._log_open = _parse_bool(c.get('log_open', False))
        self._apply_adv_state()
        self._apply_log_state()

    def _save_current_config(self):
        """读旧配置后覆盖已知字段，保留未知键，再写回。"""
        data = _load_config()
        if not isinstance(data, dict):
            data = {}
        data.update({
            'pdf': self.pdf_edit.text().strip(),
            'out': self.out_edit.text().strip(),
            'page': str(self.page_spin.value()),
            'abbr': self.abbr_edit.text().strip(),
            'merge': bool(self.merge_chk.isChecked()),
            'advanced_open': bool(self._adv_open),
            'log_open': bool(self._log_open),
        })
        _save_config(data)

    # ---------------- 折叠状态 ----------------
    def _apply_adv_state(self):
        btn = getattr(self, 'adv_toggle_btn', None)
        body = getattr(self, '_adv_body', None)
        if btn is None or body is None:
            return
        open_ = bool(self._adv_open)
        btn.setText('收起高级参数' if open_ else '展开高级参数')
        body.setVisible(open_)

    def _on_adv_toggle(self):
        self._adv_open = not self._adv_open
        self._apply_adv_state()
        self._save_current_config()

    def _apply_log_state(self):
        frame = getattr(self, 'log_frame', None)
        open_ = bool(self._log_open)
        if frame is not None:
            frame.setVisible(open_)
        btn = getattr(self, 'log_toggle_btn', None)
        if btn is not None:
            btn.setText('隐藏详细日志' if open_ else '显示详细日志')
        # 日志展开时同步抬高窗口最小高度，避免结果区/标注图被挤扁
        try:
            target_h = self._base_min_h + (170 if open_ else 0)
            self.setMinimumHeight(target_h)
            if self.height() < target_h:
                self.resize(self.width(), target_h)
        except Exception:
            pass

    def _on_log_toggle(self):
        self._log_open = not self._log_open
        self._apply_log_state()
        self._save_current_config()

    def _on_merge_toggle(self, checked=None):
        checked = self.merge_chk.isChecked() if checked is None else bool(checked)
        if checked:
            self.abbr_edit.setPlaceholderText('多个缩写用逗号或空格分隔，如 AD, MD')
            self.abbr_edit.setToolTip('多个缩写用逗号或空格分隔；与图上标签一致，如 AD、AVDM')
            hint_text = '多个缩写用逗号或空格分隔，如 AD、AVDM'
        else:
            self.abbr_edit.setPlaceholderText('如 AD；多个用逗号或空格分隔')
            self.abbr_edit.setToolTip('与页面标签一致，如 AD、MD、AVDM；多个缩写用逗号或空格分隔')
            hint_text = '与图上标签一致，如 AD、MD、AVDM'
        row = getattr(self, 'abbr_row', None)
        if row is not None:
            for lbl in row.findChildren(QLabel):
                try:
                    if lbl.property('role') == 'hint':
                        lbl.setText(hint_text)
                except Exception:
                    pass

    # ---------------- 文件对话框与打开目录 ----------------
    def _browse_pdf(self):
        current = self.pdf_edit.text().strip()
        start = str(_BASE)
        if current:
            try:
                p = Path(current)
                start = str(p.parent) if p.parent.is_dir() else current
            except Exception:
                start = current
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, '选择图谱 PDF', start,
                'PDF 文件 (*.pdf);;所有文件 (*.*)')
        except Exception as exc:
            self._report_error(exc, self._callback_context())
            return
        if path:
            self.pdf_edit.setText(path)
            self.pdf_edit.setCursorPosition(0)

    def _browse_out(self):
        start = self.out_edit.text().strip() or str(_BASE)
        try:
            folder = QFileDialog.getExistingDirectory(self, '选择输出目录', start)
        except Exception as exc:
            self._report_error(exc, self._callback_context())
            return
        if folder:
            self.out_edit.setText(folder)
            self.out_edit.setCursorPosition(0)

    def _open_folder(self, folder):
        path = Path(folder)
        try:
            path.mkdir(parents=True, exist_ok=True)
            if hasattr(os, 'startfile'):
                os.startfile(str(path))
            else:
                from PySide6.QtCore import QUrl
                from PySide6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        except Exception as exc:
            self._report_error(exc, {'out': str(path)})

    def _open_out(self):
        out = self.out_edit.text().strip() or str(_BASE / 'output')
        self._open_folder(out)

    def _open_temp(self):
        self._open_folder(_temp_dir())

    # ---------------- 内联校验 ----------------
    def _clear_field_errors(self):
        for lbl in self._field_errors.values():
            try:
                lbl.setText('')
                lbl.setVisible(False)
            except Exception:
                pass

    def _set_field_error(self, field, message):
        self._clear_field_errors()
        if not field or not message:
            return
        lbl = self._field_errors.get(field)
        if lbl is None:
            return
        try:
            lbl.setText(message)
            lbl.setVisible(True)
        except Exception:
            return
        if field in _ADV_FIELDS:
            self._adv_open = True
            self._apply_adv_state()

    def _show_validation_error(self, exc):
        field = getattr(exc, 'field', None)
        ctx = {'field': field} if field else None
        msg = qt_errors.inline_message(exc, ctx)
        self._set_field_error(field, msg)
        self.status_label.setText('参数有误')
        return msg

    # ---------------- 参数收集与运行 ----------------
    def _current_mode(self):
        try:
            seg = getattr(self, 'mode_seg', None)
            if seg is not None:
                val = seg.value()
                if val:
                    return str(val)
        except Exception:
            pass
        return MODES[0][0]

    def _worker_alive(self):
        w = getattr(self, 'worker', None)
        try:
            return w is not None and w.is_alive()
        except Exception:
            return False

    def _collect_args(self):
        """从界面读取参数并校验；失败抛带 field 的 _FieldError（中文）。"""
        page = int(self.page_spin.value())
        if page < 1:
            raise _FieldError('页码从 1 开始', 'page')
        abbrs = cli.parse_abbrs(self.abbr_edit.text())
        merge = self.merge_chk.isChecked()
        mode = self._current_mode()
        if mode in ('nucleus', 'all'):
            if not abbrs:
                raise _FieldError('核团测量需要填写缩写', 'abbr')
            if merge and len(abbrs) < 2:
                raise _FieldError('脑区合并需要填写至少两个缩写，用逗号或空格分隔', 'abbr')
            if not merge and len(abbrs) > 1:
                raise _FieldError('填写了多个缩写，请勾选「脑区合并」，或只保留一个', 'abbr')
        try:
            dpi = int(self.dpi_edit.text().strip())
        except ValueError:
            raise _FieldError('高级参数中 dpi / 窗口 / 面积阈值必须是数字', 'dpi')
        try:
            window = float(self.window_edit.text().strip())
        except ValueError:
            raise _FieldError('高级参数中 dpi / 窗口 / 面积阈值必须是数字', 'window')
        try:
            min_area = float(self.minarea_edit.text().strip())
        except ValueError:
            raise _FieldError('高级参数中 dpi / 窗口 / 面积阈值必须是数字', 'minarea')
        try:
            max_area = float(self.maxarea_edit.text().strip())
        except ValueError:
            raise _FieldError('高级参数中 dpi / 窗口 / 面积阈值必须是数字', 'maxarea')
        if not (72 <= dpi <= 2400):
            raise _FieldError('dpi 需在 72 至 2400 之间', 'dpi')
        pdf = self.pdf_edit.text().strip()
        out = self.out_edit.text().strip() or str(_BASE / 'output')
        return SimpleNamespace(
            pdf=pdf or None,
            page=page,
            abbr=abbrs or ['AD'],
            merge=merge,
            dpi=dpi,
            window=window,
            min_area=min_area,
            max_area=max_area,
            out=out,
            no_save=self.nosave_chk.isChecked(),
            list=self.list_chk.isChecked(),
        )

    def _clear_result_displays(self):
        """清空结果卡与标注图查看器（重新测量时清空，保留查找结果）。"""
        try:
            self.result_card.clear()
        except Exception:
            pass
        try:
            self.annot_viewer.clear()
        except Exception:
            pass

    def _clear_search_displays(self):
        """清空查找结果 viewer 与来源提示（重新查找时替换旧结果）。"""
        try:
            self.search_viewer.clear()
        except Exception:
            pass

    def _clear_displays(self):
        """兼容保留：清空结果卡、查找 viewer 与标注图 viewer。"""
        self._clear_result_displays()
        self._clear_search_displays()

    def _set_search_indicator(self, state='', abbrs=None, count=0):
        """更新查找结果页签标题与顶部来源提示，区分本次/上次查找。"""
        abbrs = list(abbrs or [])
        abbr_text = '、'.join(str(a) for a in abbrs) if abbrs else '-'
        label = getattr(self, 'search_source_label', None)
        tabs = getattr(self, 'tabs', None)
        tab = getattr(self, 'search_tab', None)
        try:
            if state == 'searching':
                if label is not None:
                    label.setText('正在查找：%s…' % abbr_text)
                    label.setVisible(True)
                if tabs is not None and tab is not None:
                    tabs.setTabText(tabs.indexOf(tab), '查找结果')
            elif state in ('current', 'stale'):
                if label is not None and count > 0:
                    if state == 'current':
                        label.setText('本次查找：%s · 命中 %d 页' % (
                            abbr_text, count))
                    else:
                        label.setText(
                            '上次查找：%s · 命中 %d 页（结果已保留；点「查找核团」后替换）'
                            % (abbr_text, count))
                    label.setVisible(True)
                elif label is not None:
                    label.setText('本次查找：%s · 未命中' % abbr_text)
                    label.setVisible(True)
                if tabs is not None and tab is not None:
                    title = ('查找结果（%s · %d 页）' % (abbr_text, count)
                             if state == 'current'
                             else '查找结果（上次：%s · %d 页）' % (abbr_text, count))
                    tabs.setTabText(tabs.indexOf(tab), title)
            elif state == 'none':
                if label is not None:
                    label.setText('')
                    label.setVisible(False)
                if tabs is not None and tab is not None:
                    tabs.setTabText(tabs.indexOf(tab), '查找结果')
        except Exception:
            pass

    def _set_busy(self, busy):
        state = not busy
        self.find_btn.setEnabled(state)
        self.run_btn.setEnabled(state)
        if self.progress is not None:
            self.progress.setVisible(bool(busy))
            if busy:
                self.progress.setRange(0, 0)
        card = getattr(self, 'result_card', None)
        if card is not None and hasattr(card, 'set_busy'):
            try:
                card.set_busy(bool(busy))
            except Exception:
                pass

    def _on_run(self):
        if self._worker_alive():
            return
        self._clear_field_errors()
        try:
            args = self._collect_args()
        except ValueError as exc:
            self._show_validation_error(exc)
            return
        mode = self._current_mode()
        fn = _MODE_FUNCS[mode]
        self._save_current_config()
        self._last_args = args
        self._last_mode = mode
        # 重新测量清空结果卡与标注图；查找结果 viewer 保留供复用
        self._clear_result_displays()
        if (self.search_viewer.count > 0 and self._search_source):
            self._set_search_indicator(
                'stale', self._search_source.get('abbrs'),
                self._search_source.get('count', 0))
        self._set_busy(True)
        self.status_label.setText('测量中…')
        self._log_section('开始测量：%s' % dict(MODES).get(mode, mode))
        self.worker = threading.Thread(target=self._run, args=(fn, args, mode),
                                       daemon=True)
        self.worker.start()

    def _on_find(self):
        if self._worker_alive():
            return
        self._clear_field_errors()
        pdf = self.pdf_edit.text().strip()
        if not pdf:
            self.status_label.setText('查找失败')
            self._report_error(
                RuntimeError(
                    '图谱 PDF 路径为空。请点「浏览…」选择示意图版 PDF，或把文件放到程序同目录的 '
                    'resources/ 下并命名为 Paxinos脑图谱(第五版)-示意图.pdf'),
                {'mode': 'find', 'pdf_path': ''})
            return
        if not Path(pdf).is_file():
            self.status_label.setText('查找失败')
            self._report_error(
                RuntimeError(
                    '图谱 PDF 不存在：%s。请点「浏览…」重新选择示意图版 PDF，或把文件放到程序同目录的 '
                    'resources/ 下并命名为 Paxinos脑图谱(第五版)-示意图.pdf' % pdf),
                {'mode': 'find', 'pdf_path': pdf})
            return
        abbrs = cli.parse_abbrs(self.abbr_edit.text())
        if not abbrs:
            exc = _FieldError(
                '请填写核团缩写（与图上标签一致，如 AD、MD、AVDM；多个缩写用逗号或空格分隔）',
                'abbr')
            msg = self._show_validation_error(exc)
            self.status_label.setText('查找失败')
            self._append_log('[查找失败] %s\n' % msg, 'error')
            return
        self._save_current_config()
        self._find_abbrs = list(abbrs)
        self._search_source = None
        self._clear_displays()
        self._set_search_indicator('searching', abbrs)
        self._set_busy(True)
        self.status_label.setText('查找中…')
        self._log_section('查找核团：%s' % '、'.join(abbrs))
        self.worker = threading.Thread(target=self._run_find, args=(abbrs, pdf),
                                       daemon=True)
        self.worker.start()

    # ---- 工作线程（只写队列，不碰 Qt） ----
    def _make_context(self, pdf=None, page=None, abbr=None, mode=None):
        """构造错误上下文；在 worker 线程内探测 PDF 总页数，供人话提示使用。"""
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

    def _worker_context(self, args, mode):
        abbrs = getattr(args, 'abbr', None) if args is not None else None
        if isinstance(abbrs, (list, tuple)):
            abbr_text = '、'.join(str(a) for a in abbrs)
        else:
            abbr_text = str(abbrs or '')
        pdf = getattr(args, 'pdf', None) if args is not None else None
        page = getattr(args, 'page', None) if args is not None else None
        return self._make_context(pdf=pdf, page=page, abbr=abbr_text, mode=mode)

    def _run(self, fn, args, mode):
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

    def _run_find(self, abbrs, pdf):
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

    # ---- 主线程：队列轮询与回调 ----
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
                        self._on_worker_error(item[1],
                                              item[2] if len(item) > 2 else None)
                    elif kind == 'FIND_OK':
                        self._on_find_done(item[1], item[2])
                else:
                    self._append_log(item)
        except queue.Empty:
            pass
        except Exception as exc:
            try:
                self._append_log('\n[出错]\n', 'error')
                self._append_log(traceback.format_exc(), 'error')
                self._report_error(exc, self._callback_context())
            except Exception:
                pass
        finally:
            if self._closing_wait and not self._force_close and not self._worker_alive():
                self._force_close = True
                self._closing_wait = False
                try:
                    self.close()
                except Exception:
                    pass

    def _on_done(self, mode, ok=True):
        self._set_busy(False)
        if self._closing_wait:
            self._force_close = True
            self._closing_wait = False
            try:
                self.close()
            except Exception:
                pass
            return
        if not ok:
            self.status_label.setText('查找失败' if mode == 'find' else '出错')
            if mode == 'find':
                self._append_log('\n[查找失败]\n', 'error')
                try:
                    lbl = getattr(self, 'search_source_label', None)
                    if lbl is not None:
                        lbl.setText('上次查找未完成：%s（请重试）' % (
                            '、'.join(self._find_abbrs) or '-'))
                        lbl.setVisible(True)
                except Exception:
                    pass
            return
        if mode == 'find':
            return
        self.status_label.setText('完成')
        self._append_log('[完成]\n', 'success')
        if mode in ('nucleus', 'all') and not self.nosave_chk.isChecked():
            self._refresh_preview()
        else:
            self.annot_viewer.clear()

    def _on_worker_error(self, exc, ctx=None):
        self._append_log('\n[出错]\n', 'error')
        try:
            tb = ''.join(traceback.format_exception(type(exc), exc,
                                                    exc.__traceback__))
        except Exception:
            tb = '%s: %s\n' % (type(exc).__name__, exc)
        self._append_log(tb, 'error')
        self._report_error(exc, ctx)

    def _report_error(self, exc, context=None):
        """人话错误面板（非阻塞模态），不直接抛出英文底层异常。"""
        try:
            self._error_dialog = qt_errors.show_error(self, exc, context)
        except Exception:
            pass

    def _callback_context(self):
        ctx = {}
        try:
            ctx['pdf_path'] = self.pdf_edit.text().strip()
        except Exception:
            pass
        try:
            ctx['page'] = self.page_spin.value()
        except Exception:
            pass
        try:
            ctx['abbr'] = self.abbr_edit.text().strip()
        except Exception:
            pass
        try:
            ctx['mode'] = self._current_mode()
        except Exception:
            pass
        return ctx

    # ---- 结果渲染 ----
    def _render_result(self, res):
        card = getattr(self, 'result_card', None)
        if card is None:
            return
        mode = self._last_mode or 'nucleus'
        merge = bool(getattr(self._last_args, 'merge', False))
        try:
            card.show_result(res, mode, merge)
        except Exception as exc:
            try:
                self._append_log('\n[出错]\n', 'error')
                self._append_log(traceback.format_exc(), 'error')
                self._report_error(exc, self._callback_context())
            except Exception:
                pass

    def _make_page_loader(self, pdf, page_no, labels, abbr):
        """返回懒加载函数：主线程内独立打开 PDF、渲染该页命中标签后关闭文档。"""
        def load():
            doc = core.open_doc(pdf)
            try:
                page = doc[page_no - 1]
                return search.render_page(page, dpi=_FIND_DPI, labels=labels,
                                          abbr=abbr)
            finally:
                try:
                    doc.close()
                except Exception:
                    pass
        return load

    def _on_find_done(self, res, abbrs):
        res = res if isinstance(res, dict) else {}
        pdf = res.get('pdf') or self.pdf_edit.text().strip()
        scale = _FIND_DPI / 72.0
        items = []
        for hit in res.get('hits') or []:
            abbr = hit.get('abbr')
            page_no = hit.get('page_no')
            bregma = hit.get('bregma')
            labels = hit.get('labels') or []
            br_txt = '%.2f' % bregma if bregma is not None else '-'
            title = '%s · 第 %s 页 · Figure %s · Bregma %s mm' % (
                abbr, page_no, hit.get('figure_no'), br_txt)
            if hit.get('nonstandard'):
                title += '（非标准页）'
            points = []
            for lab in labels:
                try:
                    points.append((float(lab['x_pt']) * scale,
                                   float(lab['y_pt']) * scale))
                except Exception:
                    continue
            focus = points[0] if points else None
            items.append({
                'title': title,
                'loader': self._make_page_loader(pdf, page_no, labels, abbr),
                'focus': focus,
                'label_points': points,
                'page_no': page_no,
                'abbr': abbr,
            })
        # 多个核团时，查找核团以第一个核团为准（初始定位与翻页起点取第一个核团的首个命中页，其余核团仍按缩写分组列出）
        self.search_viewer.set_items(items, start=0)
        self._search_source = {
            'abbrs': list(abbrs or []),
            'count': len(items),
        }
        self._set_search_indicator('current', abbrs, len(items))
        self.tabs.setCurrentWidget(self.search_tab)
        self.status_label.setText('查找完成')
        self._append_log('共扫描 %s 页，命中 %d 页，用时 %.2f s\n' % (
            res.get('scanned', 0), len(items), res.get('elapsed', 0.0)), 'success')

    def _on_search_index(self, index, item):
        """翻页时把当前命中页的页码回填到「PDF 页码」，便于直接测量。"""
        page_no = item.get('page_no') if isinstance(item, dict) else None
        if page_no:
            try:
                self.page_spin.setValue(int(page_no))
            except Exception:
                pass

    def _refresh_preview(self):
        """测量完成后按产物文件名 glob 标注图，造 items 交给 ImageViewerQt。"""
        out = Path(self.out_edit.text().strip() or (_BASE / 'output'))
        try:
            abbrs = cli.parse_abbrs(self.abbr_edit.text()) or ['AD']
            page = int(self.page_spin.value())
            if self.merge_chk.isChecked():
                pat = 'merge_%s_p%d_*.png' % (nuc.merge_tag(abbrs), page)
            else:
                pat = 'nucleus_%s_p%d_*.png' % (abbrs[0], page)
            paths = sorted(out.glob(pat)) if out.is_dir() else []
        except Exception:
            paths = []
        items = [{
            'title': p.name,
            'loader': (lambda p=p: PIL.Image.open(p).convert('RGB')),
            'focus': None,
        } for p in paths]
        self.annot_viewer.set_items(items)
        if paths:
            self.tabs.setCurrentWidget(self.annot_tab)

    # ---------------- 日志 ----------------
    def _classify_line(self, line):
        s = line.strip()
        if not s:
            return None
        if (s.startswith(('[出错]', '[查找失败]', '错误：', '错误:', 'Traceback', 'traceback'))
                or 'Traceback (most recent call last)' in s):
            return 'error'
        if s.startswith(('Warning:', 'warning:', '警告：', '警告:')):
            return 'warning'
        return None

    def _append_log(self, text, kind=None):
        if not text:
            return
        try:
            if kind:
                qt_theme.append_log(self.log_edit, text, kind)
            else:
                for line in str(text).splitlines(keepends=True):
                    t = self._classify_line(line)
                    qt_theme.append_log(self.log_edit, line, t or 'mono')
        except Exception:
            pass

    def _log_section(self, title):
        stamp = time.strftime('%H:%M:%S')
        self._append_log('[%s] ' % stamp, 'timestamp')
        self._append_log(title + '\n', 'section')

    # ---------------- 关闭事件 ----------------
    def _confirm_close_with_worker(self):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle('后台任务仍在运行')
        box.setText('后台任务仍在运行，正在写入结果文件。')
        box.setInformativeText(
            '等待任务完成后再关闭窗口，可以确保标注图和坐标文件完整保存。')
        wait_btn = box.addButton('等待完成后关闭', QMessageBox.ButtonRole.AcceptRole)
        quit_btn = box.addButton('立即退出', QMessageBox.ButtonRole.DestructiveRole)
        cancel_btn = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(wait_btn)
        box.setEscapeButton(cancel_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is wait_btn:
            return 'wait'
        if clicked is quit_btn:
            return 'quit'
        return 'cancel'

    def closeEvent(self, event):
        self._save_current_config()
        if self._worker_alive() and not self._force_close:
            choice = self._confirm_close_with_worker()
            if choice == 'wait':
                self._closing_wait = True
                self.status_label.setText('后台任务仍在写入，完成后自动关闭…')
                self._set_busy(True)
                self._append_log('[关闭] 后台任务仍在运行，等待其完成后自动关闭窗口\n',
                                 'warning')
                event.ignore()
                return
            if choice == 'cancel':
                event.ignore()
                return
            # 用户明确确认立即退出
            self._force_close = True
        self._closing_wait = False
        event.accept()
        super().closeEvent(event)


# ---- 入口 ----
def main():
    app = QApplication(sys.argv)
    qt_theme.apply_theme(app)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()
