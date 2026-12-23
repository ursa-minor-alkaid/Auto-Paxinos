# -*- coding: utf-8 -*-
"""Paxinos 测量结果卡（PySide6 独立模块）。

把旧版 tkinter 主界面里的「测量结果卡」渲染逻辑移植为独立控件：
- 顶部汇总 not_found / failed（按缩写去重，展示层脱敏）；
- 两行头部：标题 + 右对齐「复制坐标」按钮；信息行单行省略 + tooltip；
- 左右两侧摘要：范围 / x、y、z 注射坐标（合并模式显示 ML/DV 包络）；
- 「展开详细指标」折叠区：面积、质心 ML/DV、脑表面与深度，合并时列成员真实范围；
- 空侧条目（全 None、abbreviations/members 为空）安全显示占位符 `-`；
- `res=None` 或无 `sides` 时显示空状态，但仍保留顶部失败汇总。

模块导入不创建任何 QApplication / QWidget，只依赖 qt_theme、PySide6 与标准库。
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QRect, QSize, Qt
from PySide6.QtGui import QFontMetrics, QGuiApplication
from PySide6.QtWidgets import (
    QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

import qt_theme
from qt_theme import (
    COLOR_CARD, COLOR_ERROR, COLOR_PRIMARY, COLOR_SUCCESS, COLOR_TEXT,
    COLOR_TEXT_MUTED, COLOR_WARNING, SPACE_LG, SPACE_MD, SPACE_SM, SPACE_XS,
    make_font, tooltip,
)

__all__ = ['ResultCard']


# ---------------- 展示层格式化与脱敏 ----------------
def _fmt_value(value, fmt):
    """把可选数值按格式转成字符串，缺失或非法时给占位符 `-`。"""
    if value is None:
        return '-'
    try:
        return fmt % float(value)
    except (TypeError, ValueError):
        return '-'


def _fmt_range(lo, hi, fmt, unit=''):
    if lo is None or hi is None:
        return '-'
    try:
        return ('%s .. %s %s' % (fmt % float(lo), fmt % float(hi), unit)).strip()
    except (TypeError, ValueError):
        return '-'


def _fmt_member(value, fmt):
    if value is None:
        return '-'
    try:
        return fmt % float(value)
    except (TypeError, ValueError):
        return '-'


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
    """展示层脱敏：把技术参数名与原始报错措辞换成人话。"""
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


def _coordinate_text(res):
    """复制坐标用的纯文本；没有可用注射坐标时返回空串。"""
    if not isinstance(res, dict):
        return ''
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


def _top_warning_lines(src):
    """顶层 not_found / failed 汇总，按缩写去重且脱敏。"""
    lines = []
    if not isinstance(src, dict):
        return lines
    not_found = src.get('not_found') or []
    if isinstance(not_found, list) and not_found:
        seen = set()
        order = []
        for item in not_found:
            if item is None:
                continue
            key = str(item)
            if not key or key in seen:
                continue
            seen.add(key)
            order.append(key)
        if order:
            lines.append('本页没有这些缩写的标签：%s' % '、'.join(order))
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
            abbr = str(abbr)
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


def _side_warning_lines(side):
    """单侧告警文本：合并 warning 与 failed_members，清洗并去重。"""
    lines = []
    if not isinstance(side, dict):
        return lines
    warning_text = side.get('warning')
    if warning_text:
        lines.append('提示：%s' % _friendly_text(warning_text))
    failed_members = side.get('failed_members') or []
    if isinstance(failed_members, list) and not (
            warning_text and '未能分割出区域' in str(warning_text)):
        seen = set()
        for member in failed_members:
            if not isinstance(member, dict):
                continue
            abbr = member.get('abbreviation')
            if not abbr:
                continue
            abbr = str(abbr)
            reason = _friendly_text(member.get('reason') or '-')
            key = (abbr, reason)
            if key in seen:
                continue
            seen.add(key)
            lines.append('有标签但未能分割出区域：%s（%s）' % (abbr, reason))
    return lines


def _info_text(res):
    """头部第二行信息：核团 / 页码 / Bregma。"""
    if not isinstance(res, dict):
        return ''
    abbr = res.get('abbreviation')
    if not abbr:
        abbrs = res.get('abbreviations') or []
        if isinstance(abbrs, (list, tuple)):
            abbr = ' + '.join(str(a) for a in abbrs)
        else:
            abbr = str(abbrs)
    cal = res.get('calibration') or {}
    if not isinstance(cal, dict):
        cal = {}
    parts = []
    if abbr:
        parts.append('核团 %s' % abbr)
    if res.get('page') is not None:
        parts.append('第 %s 页' % res.get('page'))
    if cal.get('bregma') is not None:
        parts.append('Bregma %s mm' % _fmt_value(cal.get('bregma'), '%.2f'))
    return _friendly_text(' · '.join(parts))


# ---------------- 单行省略数值标签 ----------------
class _ElidedLabel(QLabel):
    """单行不折行标签：宽度不足时用省略号，tooltip 保留完整文本。"""

    def __init__(self, full_text='', parent=None, font_kind='mono',
                 color=COLOR_PRIMARY, tooltip_text=None):
        super().__init__(parent)
        self._full_text = ''
        self.setWordWrap(False)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setFont(make_font(font_kind))
        self.setStyleSheet('color: %s; background: transparent;' % color)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.set_full_text(full_text, tooltip_text)

    def full_text(self):
        return self._full_text

    def set_full_text(self, text, tooltip_text=None):
        self._full_text = '' if text is None else str(text)
        tip = self._full_text if tooltip_text is None else str(tooltip_text)
        tooltip(self, tip)
        self._update_elided()

    def _update_elided(self):
        width = self.contentsRect().width()
        if width <= 0:
            shown = self._full_text
        else:
            fm = QFontMetrics(self.font())
            shown = fm.elidedText(self._full_text,
                                  Qt.TextElideMode.ElideRight, width)
        if self.text() != shown:
            super().setText(shown)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_elided()

    def changeEvent(self, event):
        super().changeEvent(event)
        try:
            if event.type() == QEvent.Type.FontChange:
                self._update_elided()
        except Exception:
            pass

    def sizeHint(self):
        """首选宽度取全文宽度（供布局分配列宽），高度固定单行。"""
        fm = QFontMetrics(self.font())
        width = fm.horizontalAdvance(self._full_text) + 2
        return QSize(max(0, int(width)), fm.height() + 2)

    def minimumSizeHint(self):
        """最小宽度允许缩到 0；宽度不足时由 _update_elided 省略。"""
        fm = QFontMetrics(self.font())
        return QSize(0, fm.height() + 2)


class _WrappedLabel(QLabel):
    """自动换行标签：按当前宽度显式计算所需高度，避免布局忽略 heightForWidth。"""

    def __init__(self, text, parent=None, font_kind='body', color=COLOR_TEXT,
                 tooltip_text=None):
        super().__init__('' if text is None else str(text), parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setFont(make_font(font_kind))
        self.setStyleSheet('color: %s; background: transparent;' % color)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Preferred)
        if tooltip_text is not None:
            tooltip(self, tooltip_text)
        self._sync_height(self.width())

    def _needed_height(self, width):
        width = max(1, int(width))
        fm = QFontMetrics(self.font())
        margins = self.contentsMargins()
        avail = max(1, width - margins.left() - margins.right())
        rect = fm.boundingRect(
            QRect(0, 0, avail, 100000),
            int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft),
            self.text())
        return rect.height() + margins.top() + margins.bottom() + 2

    def _sync_height(self, width):
        need = self._needed_height(width)
        if self.minimumHeight() != need:
            self.setMinimumHeight(need)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._needed_height(width)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_height(self.width())

    def setText(self, text):
        super().setText(text)
        self._sync_height(self.width())


def _metric_row_height():
    """指标行统一高度：取正文与等宽字体中较高者，再加 3px 呼吸空间。"""
    try:
        body_h = QFontMetrics(make_font('body')).height()
        mono_h = QFontMetrics(make_font('mono')).height()
        return max(body_h, mono_h) + 3
    except Exception:
        return 19


class _SideColumns(QWidget):
    """左右两侧等宽容器：按可用宽度把两侧固定为完全相同的列宽。"""

    def __init__(self, parent=None, gap=SPACE_LG):
        super().__init__(parent)
        self._gap = int(gap)
        self._blocks = []
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(self._gap)
        self._grid.setVerticalSpacing(SPACE_XS)

    def add_block(self, block, idx):
        self._blocks.append(block)
        self._grid.addWidget(block, 0, idx)
        self._grid.setColumnStretch(idx, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_widths()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_widths()

    def minimumSizeHint(self):
        """不把内部等宽块的固定宽度反馈给父布局，避免最小窗口撑出横向滚动条。"""
        height = 0
        try:
            height = self._grid.minimumSize().height()
        except Exception:
            pass
        return QSize(0, height)

    def _sync_widths(self):
        n = len(self._blocks)
        if n <= 0:
            return
        width = int(self.width())
        if width <= 0:
            return
        if n == 1:
            colw = width
        else:
            colw = max(0, (width - self._gap * (n - 1)) // n)
        for block in self._blocks:
            if (block.minimumWidth() != colw
                    or block.maximumWidth() != colw):
                block.setFixedWidth(colw)


# ---------------- 结果卡 ----------------
class ResultCard(QWidget):
    """测量结果卡；show_result 渲染结果，clear 回到空状态，set_busy 弱化内容。"""

    def __init__(self, parent=None, on_copy=None):
        super().__init__(parent)
        self._on_copy = on_copy
        self._res = None
        self._mode = 'nucleus'
        self._merge = False
        self._busy = False
        self._detail_open = False
        self._detail_frame = None
        self._detail_btn = None
        self._hint_label = None
        self._copy_btn = None
        self._opacity_effect = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        content = qt_theme.card(
            self, padding=(SPACE_LG, SPACE_MD))
        card_frame = getattr(content, '_card_frame', None) or content
        root.addWidget(card_frame)
        self._content = content
        self._content_layout = content.layout()
        self._content_layout.setSpacing(SPACE_SM)
        self._content_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # 内容区放入可滚动容器：内容超出可视高度时出现滚动条，不撑大窗口
        outer = card_frame.layout()
        if outer is not None:
            outer.removeWidget(content)
        self._scroll = QScrollArea(card_frame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setSizePolicy(QSizePolicy.Policy.Expanding,
                                   QSizePolicy.Policy.Expanding)
        self._scroll.setStyleSheet(
            'QScrollArea { background: transparent; border: none; } '
            'QScrollArea > QWidget > QWidget { background: transparent; }')
        try:
            self._scroll.viewport().setAutoFillBackground(False)
        except Exception:
            pass
        self._scroll.setWidget(content)
        if outer is not None:
            outer.addWidget(self._scroll, 1)
        else:
            root.addWidget(self._scroll, 1)

        self._render(None, 'nucleus', False)

    # ---------- 对外 API ----------
    def show_result(self, res: dict | None, mode: str, merge: bool) -> None:
        """渲染测量结果；res 为 None 时显示空状态。"""
        self._render(res, mode, merge)

    def clear(self) -> None:
        """回到空状态（保留当前 mode 为空状态上下文）。"""
        self._render(None, self._mode or 'nucleus', False)

    def set_busy(self, busy: bool) -> None:
        """运行中把内容整体弱化（半透明），并禁用复制按钮。"""
        self._busy = bool(busy)
        try:
            if self._busy:
                if self._opacity_effect is None:
                    self._opacity_effect = QGraphicsOpacityEffect(self._content)
                    self._opacity_effect.setOpacity(0.45)
                    self._content.setGraphicsEffect(self._opacity_effect)
            else:
                if self._opacity_effect is not None:
                    self._content.setGraphicsEffect(None)
                    self._opacity_effect = None
            if self._copy_btn is not None:
                self._copy_btn.setEnabled(not self._busy)
        except Exception:
            pass

    # ---------- 渲染入口 ----------
    def _clear_content(self):
        self._detail_frame = None
        self._detail_btn = None
        self._hint_label = None
        self._copy_btn = None
        while self._content_layout.count():
            item = self._content_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _render(self, res, mode, merge):
        self._res = res if isinstance(res, dict) else None
        self._mode = str(mode or 'nucleus')
        self._merge = bool(merge)
        self._detail_open = False
        self._clear_content()

        raw_sides = res.get('sides') if isinstance(res, dict) else None
        if isinstance(raw_sides, list):
            sides = [s for s in raw_sides if isinstance(s, dict)]
        else:
            sides = []

        top_lines = _top_warning_lines(res)
        if top_lines:
            self._add_top_warnings(top_lines)

        if not sides:
            self._build_empty(res)
            if self._busy:
                self._apply_busy_only()
            return

        self._build_header(res)
        self._label_col_w = self._calc_label_col_width(res, sides)
        self._build_sides(res, sides)
        self._build_details(res, sides)
        if self._busy:
            self._apply_busy_only()

    def _apply_busy_only(self):
        try:
            if self._opacity_effect is None:
                self._opacity_effect = QGraphicsOpacityEffect(self._content)
                self._opacity_effect.setOpacity(0.45)
                self._content.setGraphicsEffect(self._opacity_effect)
            if self._copy_btn is not None:
                self._copy_btn.setEnabled(False)
        except Exception:
            pass

    # ---------- 小部件辅助 ----------
    def _label(self, text, parent, font_kind='body', color=COLOR_TEXT,
               word_wrap=False, tooltip_text=None):
        lbl = QLabel(str(text), parent)
        lbl.setTextFormat(Qt.TextFormat.PlainText)
        lbl.setFont(make_font(font_kind))
        lbl.setStyleSheet('color: %s; background: transparent;' % color)
        lbl.setWordWrap(bool(word_wrap))
        if tooltip_text is not None:
            tooltip(lbl, tooltip_text)
        return lbl

    def _add_top_warnings(self, lines):
        frame = QWidget(self._content)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(SPACE_XS // 2)
        text = '\n'.join(_friendly_text(line) for line in lines)
        warn = _WrappedLabel(text, frame, 'hint', COLOR_WARNING,
                             tooltip_text=text)
        lay.addWidget(warn)
        self._content_layout.addWidget(frame)

    def _build_empty(self, res):
        header = QWidget(self._content)
        hlay = QVBoxLayout(header)
        hlay.setContentsMargins(0, 0, 0, 0)
        hlay.setSpacing(SPACE_XS)
        title = self._label('测量结果', header, 'section', COLOR_TEXT)
        hlay.addWidget(title)
        self._content_layout.addWidget(header)

        empty = QWidget(self._content)
        elay = QVBoxLayout(empty)
        elay.setContentsMargins(0, 0, 0, 0)
        elay.setSpacing(SPACE_XS)
        empty_title = self._label('暂无测量结果', empty, 'subtitle',
                                  COLOR_TEXT_MUTED)
        elay.addWidget(empty_title)
        empty_hint = self._label(
            '填写参数后点「开始测量」，这里会分左右两侧列出范围、面积、注射坐标与深度',
            empty, 'hint', COLOR_TEXT_MUTED, word_wrap=True)
        elay.addWidget(empty_hint)
        self._content_layout.addWidget(empty)

    def _build_header(self, res):
        header = QWidget(self._content)
        vbox = QVBoxLayout(header)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(SPACE_XS)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(SPACE_SM)
        title = self._label('测量结果', header, 'section', COLOR_TEXT)
        top.addWidget(title, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        top.addStretch(1)

        copy_btn = QPushButton('复制坐标', header)
        copy_btn.setFont(make_font('body'))
        copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        copy_btn.clicked.connect(self._on_copy_clicked)
        top.addWidget(copy_btn, 0,
                      Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._copy_btn = copy_btn
        vbox.addLayout(top)

        info_text = _info_text(res)
        info_lbl = _ElidedLabel(info_text, header, font_kind='subtitle',
                                color=COLOR_TEXT, tooltip_text=info_text)
        vbox.addWidget(info_lbl)

        hint = self._label('', header, 'hint', COLOR_SUCCESS, word_wrap=True)
        hint.setVisible(False)
        vbox.addWidget(hint)
        self._hint_label = hint

        self._content_layout.addWidget(header)

    def _calc_label_col_width(self, res, sides):
        """统一标签列宽：汇总/详情/成员标签取最大者，展开收起列宽不变。"""
        is_envelope_global = bool(self._merge) or bool(res.get('merged'))
        fm = QFontMetrics(make_font('body'))
        width = 0
        for side in sides:
            is_envelope = is_envelope_global or bool(side.get('envelope'))
            for label_text, _, _ in self._side_summary(side, is_envelope):
                width = max(width, fm.horizontalAdvance(_friendly_text(label_text)))
            for label_text, _, _ in self._side_details(side):
                width = max(width, fm.horizontalAdvance(_friendly_text(label_text)))
            if is_envelope:
                members = side.get('members') or []
                if isinstance(members, list):
                    for member in members:
                        if not isinstance(member, dict):
                            continue
                        abbr = str(member.get('abbreviation') or '-')
                        for suffix in ('ML', 'DV', '面积'):
                            text = '成员 %s · %s' % (abbr, suffix)
                            width = max(width, fm.horizontalAdvance(_friendly_text(text)))
        return max(0, int(width) + 4)

    def _build_sides(self, res, sides):
        is_envelope_global = bool(self._merge) or bool(res.get('merged'))
        cols = _SideColumns(self._content, gap=SPACE_LG)
        for idx, side in enumerate(sides):
            is_envelope = is_envelope_global or bool(side.get('envelope'))
            block = self._make_side_block(
                cols, side, is_envelope=is_envelope, details=False,
                label_col_w=self._label_col_w)
            cols.add_block(block, idx)
        self._content_layout.addWidget(cols)

    def _build_details(self, res, sides):
        detail_btn = QPushButton('展开详细指标 ▾', self._content)
        detail_btn.setFlat(True)
        detail_btn.setFont(make_font('hint'))
        detail_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        detail_btn.setStyleSheet(
            'QPushButton { color: %s; background: transparent; border: none; '
            'padding: 0px; min-height: 0px; max-height: 20px; text-align: left; }'
            % COLOR_PRIMARY)
        detail_btn.clicked.connect(self._toggle_details)
        self._content_layout.addWidget(detail_btn)
        self._detail_btn = detail_btn

        frame = QWidget(self._content)
        vbox = QVBoxLayout(frame)
        vbox.setContentsMargins(0, 0, 0, 0)
        vbox.setSpacing(SPACE_XS)
        is_envelope_global = bool(self._merge) or bool(res.get('merged'))
        cols = _SideColumns(frame, gap=SPACE_LG)
        for idx, side in enumerate(sides):
            is_envelope = is_envelope_global or bool(side.get('envelope'))
            block = self._make_side_block(
                cols, side, is_envelope=is_envelope, details=True,
                label_col_w=self._label_col_w)
            cols.add_block(block, idx)
        vbox.addWidget(cols)
        frame.setVisible(False)
        self._content_layout.addWidget(frame)
        self._detail_frame = frame

    def _make_side_block(self, parent, side, is_envelope, details,
                         label_col_w=0):
        block = QWidget(parent)
        outer = QVBoxLayout(block)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(SPACE_XS // 2)

        title = self._label(_side_label(side.get('side')), block,
                            'section', COLOR_TEXT)
        outer.addWidget(title)

        grid_host = QWidget(block)
        grid_host.setSizePolicy(QSizePolicy.Policy.Expanding,
                                QSizePolicy.Policy.Fixed)
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(SPACE_SM)
        grid.setVerticalSpacing(SPACE_XS // 2)
        grid.setColumnStretch(1, 1)
        if label_col_w > 0:
            grid.setColumnMinimumWidth(0, label_col_w)

        row_h = _metric_row_height()
        if details:
            metrics = list(self._side_details(side))
            if is_envelope or side.get('envelope'):
                members = side.get('members') or []
                if isinstance(members, list):
                    for member in members:
                        if not isinstance(member, dict):
                            continue
                        abbr = str(member.get('abbreviation') or '-')
                        metrics.extend([
                            ('成员 %s · ML' % abbr,
                             _fmt_range(member.get('ml_lo'), member.get('ml_hi'),
                                        '%+.2f', 'mm'),
                             '成员 %s 的真实 ML 范围（非包络）' % abbr),
                            ('成员 %s · DV' % abbr,
                             _fmt_range(member.get('dv_lo'), member.get('dv_hi'),
                                        '%.2f', 'mm'),
                             '成员 %s 的真实 DV 范围（非包络）' % abbr),
                            ('成员 %s · 面积' % abbr,
                             _fmt_member(member.get('area_mm2'), '%.3f mm²'),
                             '成员 %s 自身的面积' % abbr),
                        ])
        else:
            metrics = self._side_summary(side, is_envelope)

        row = 0
        for label_text, value_text, tip in metrics:
            label_text = _friendly_text(label_text)
            value_text = _friendly_text(value_text)
            tip_text = _friendly_text(tip) if tip else ''
            lbl = self._label(label_text, grid_host, 'body', COLOR_TEXT_MUTED,
                              tooltip_text=tip_text or None)
            lbl.setAlignment(Qt.AlignmentFlag.AlignLeft
                             | Qt.AlignmentFlag.AlignVCenter)
            lbl.setFixedHeight(row_h)
            if label_col_w > 0:
                lbl.setFixedWidth(label_col_w)
            grid.addWidget(lbl, row, 0,
                           Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            full_tip = ('%s\n%s' % (value_text, tip_text)) if tip_text else value_text
            val = _ElidedLabel(value_text, grid_host, font_kind='mono',
                               color=COLOR_PRIMARY, tooltip_text=full_tip)
            val.setAlignment(Qt.AlignmentFlag.AlignLeft
                             | Qt.AlignmentFlag.AlignVCenter)
            val.setFixedHeight(row_h)
            # 不带对齐标志加入网格：占满第 1 列宽度（列已设 stretch），
            # 宽度足够时完整显示，不足时由 _ElidedLabel 省略
            grid.addWidget(val, row, 1)
            row += 1

        outer.addWidget(grid_host)

        if not details:
            warning_lines = _side_warning_lines(side)
            if warning_lines:
                warn_text = '\n'.join(warning_lines)
                warn = _WrappedLabel(warn_text, block, 'hint', COLOR_WARNING,
                                     tooltip_text=warn_text)
                # 提示文本放在该侧指标网格下方整行，不参与标签/数值列网格
                outer.addWidget(warn)
        return block

    # ---------- 指标行 ----------
    def _side_summary(self, side, is_envelope):
        coord = side.get('coordinate') or {}
        if not isinstance(coord, dict):
            coord = {}
        envelope_tip = ('范围是各成员并集的包络，含核团之间的空白；'
                        '各成员的真实范围见成员列表')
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
            items.append(('注射坐标', '-',
                          '以 bregma 为原点：x 为内外侧 ML，y 为前后 AP（等于该页 bregma），'
                          'z 为背腹 DV_bregma（向下为正），单位 mm'))
        return items

    def _side_details(self, side):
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

    # ---------- 交互 ----------
    def _toggle_details(self):
        if self._detail_frame is None or self._detail_btn is None:
            return
        self._detail_open = not self._detail_open
        self._detail_frame.setVisible(self._detail_open)
        self._detail_btn.setText(
            '收起详细指标 ▴' if self._detail_open else '展开详细指标 ▾')

    def _show_hint(self, text, error=False):
        lbl = self._hint_label
        if lbl is None:
            return
        try:
            lbl.setText(_friendly_text(text))
            lbl.setStyleSheet('color: %s; background: transparent;' % (
                COLOR_ERROR if error else COLOR_SUCCESS))
            lbl.setVisible(True)
        except Exception:
            pass

    def _on_copy_clicked(self):
        text = _coordinate_text(self._res)
        if not text:
            self._show_hint('没有可复制的坐标', error=True)
            return
        ok = True
        try:
            if callable(self._on_copy):
                result = self._on_copy(text)
                if result is False:
                    ok = False
            else:
                clipboard = QGuiApplication.clipboard()
                if clipboard is None:
                    raise RuntimeError('clipboard unavailable')
                clipboard.setText(text)
        except Exception:
            ok = False
        if ok:
            self._show_hint('已复制注射坐标到剪贴板', error=False)
        else:
            self._show_hint('复制失败：请手动选中坐标文字复制', error=True)
