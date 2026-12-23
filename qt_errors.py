# -*- coding: utf-8 -*-
"""把程序异常翻译成「外行也能看懂」的人话报错（PySide6 界面层）。

从旧版 gui_errors.py 移植纯逻辑与错误面板，不依赖 tkinter。
所有公开函数都可安全调用：import 时无任何副作用。
"""
from __future__ import annotations

import os
import platform
import sys
import time
import traceback
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QVBoxLayout, QWidget,
)

__all__ = [
    'PRIMARY', 'SUCCESS', 'WARNING', 'ERROR', 'INFO', 'TEXT', 'TEXT_SECONDARY',
    'BORDER', 'BG', 'CARD', 'describe', 'write_diagnostic', 'show_error',
    'install_excepthook', 'inline_message',
]

PRIMARY = '#2563EB'
SUCCESS = '#16A34A'
WARNING = '#D97706'
ERROR = '#DC2626'
INFO = '#0284C7'
TEXT = '#0F172A'
TEXT_SECONDARY = '#475569'
BORDER = '#CBD5E1'
BG = '#F8FAFC'
CARD = '#FFFFFF'

_PDF_NAME = 'Paxinos脑图谱(第五版)-示意图.pdf'

_FIELD_LABELS = {
    'page': '页码',
    'abbr': '核团缩写',
    'abbrs': '核团缩写',
    'pdf': '图谱 PDF 路径',
    'dpi': '分辨率 dpi',
    'window': '窗口半径',
    'minarea': '最小面积',
    'maxarea': '最大面积',
    'out': '输出目录',
}

_FIELD_EXAMPLES = {
    'page': '示例：填写 1 到图谱总页数之间的正整数，如 43',
    'abbr': '示例：填写 AD，或 AD, MD（多个缩写用逗号或空格分隔）',
    'abbrs': '示例：填写 AD，或 AD, MD（多个缩写用逗号或空格分隔）',
    'pdf': '示例：点「浏览…」选择第五版示意图版 PDF 文件',
    'dpi': '示例：填写 72 到 2400 之间的整数，如 200',
    'window': '示例：填写正数，如 1.5 或 3.0',
    'minarea': '示例：填写正数，如 50',
    'maxarea': '示例：填写大于最小面积的正数，如 5000',
    'out': '示例：填写或选择一个文件夹路径',
}


def _base_name(value):
    """异常对象转为可匹配的文本（消息部分）。"""
    try:
        return str(value)
    except Exception:
        return ''


def _type_name(exc):
    try:
        return type(exc).__name__
    except Exception:
        return ''


def _detail_text(exc):
    """技术细节：异常类型 + 消息 + traceback；无 traceback 时给 repr。"""
    try:
        head = '%s: %s' % (_type_name(exc), _base_name(exc))
    except Exception:
        head = repr(exc)
    tb = getattr(exc, '__traceback__', None)
    if tb is not None:
        try:
            text = ''.join(traceback.format_exception(type(exc), exc, tb)).rstrip()
            return head + '\n\n' + text
        except Exception:
            pass
    try:
        return head + '\n' + repr(exc)
    except Exception:
        return head


def _extract_path(msg, exc, context):
    """尽力取出出错时的 PDF 路径（用于人话描述）。"""
    ctx = context if isinstance(context, dict) else {}
    for key in ('pdf_path', 'pdf'):
        val = ctx.get(key)
        if val and str(val).strip():
            return str(val).strip()
    fname = getattr(exc, 'filename', None)
    if fname:
        return str(fname)
    marker = '图谱 PDF 不存在：'
    if marker in msg:
        rest = msg.split(marker, 1)[1]
        for sep in ('。', '（', '\n'):
            if sep in rest:
                rest = rest.split(sep, 1)[0]
        if rest.strip():
            return rest.strip()
    marker = 'no such file:'
    if marker in msg:
        rest = msg.split(marker, 1)[1]
        for sep in ('。', '（', '\n'):
            if sep in rest:
                rest = rest.split(sep, 1)[0]
        rest = rest.strip().strip("'\"")
        if rest:
            return rest
    return ''


def _describe_field(exc, msg, context):
    """ValueError 且带 field：校验提示已是中文人话，补上格式示例。"""
    ctx = context if isinstance(context, dict) else {}
    field = str(ctx.get('field') or '').strip()
    label = _FIELD_LABELS.get(field, field or '输入框')
    example = _FIELD_EXAMPLES.get(field, '请按输入框旁的提示填写，数字框只填数字')
    action = '按提示修改「%s」输入框后重试；\n%s' % (label, example)
    return {
        'kind': 'param',
        'title': '这个输入框填得不对',
        'what': msg or '输入框里的内容格式不正确。',
        'action': action,
    }


def _classify(exc, context):
    """按异常类型 + 消息关键字翻译，返回不含 log_path 的说明 dict。"""
    ctx = context if isinstance(context, dict) else {}
    if not isinstance(exc, BaseException):
        exc = RuntimeError(_base_name(exc))
    msg = _base_name(exc)
    tname = _type_name(exc)
    low_msg = msg.lower()
    is_os_error = isinstance(exc, OSError)
    # 有些库（如 PyMuPDF）自带同名异常类，不继承内置 FileNotFoundError，
    # 需按类名与消息关键字（no such file）识别。
    is_file_missing = (
        isinstance(exc, FileNotFoundError)
        or tname == 'FileNotFoundError'
        or ('no such file' in low_msg)
    )
    is_pdf_open_fail = (
        ('FileDataError' in tname)
        or (tname == 'PermissionError' and not isinstance(exc, PermissionError))
        or ('无法打开图谱 PDF' in msg)
        or (not is_os_error and (
            'cannot open' in low_msg
            or 'failed to open file' in low_msg
            or 'is no file' in low_msg
            or 'broken document' in low_msg))
    )
    is_index = isinstance(exc, IndexError)
    # 部分库/业务层把页码越界包成 RuntimeError 或 ValueError，按消息关键字兜底
    is_page_range = is_index or (
        tname in ('RuntimeError', 'ValueError', 'IndexError', 'DocumentError')
        and (
            'page not in document' in low_msg
            or 'page out of range' in low_msg
            or ('page' in low_msg and 'out of range' in low_msg)
            or '页码超出' in msg
            or '页码越界' in msg
        )
    )

    if is_file_missing or ('PDF 路径为空' in msg) or ('图谱 PDF 不存在' in msg):
        path = _extract_path(msg, exc, ctx)
        if path:
            what = ('找不到图谱 PDF 文件：%s。可能路径填错了，或者文件被移动、改名了。' % path)
        else:
            what = '还没有指定图谱 PDF 文件，或者找不到之前选过的那个文件。'
        action = ('点「浏览…」重新选择第五版示意图版 PDF；\n'
                  '也可以把文件放到程序目录的 resources 文件夹下，'
                  '命名为 %s，程序会自动识别。' % _PDF_NAME)
        return {'kind': 'input', 'title': '找不到图谱 PDF', 'what': what, 'action': action}

    if is_pdf_open_fail:
        path = _extract_path(msg, exc, ctx)
        if path:
            what = ('这个图谱 PDF 打不开：%s。文件可能已经损坏、不是 PDF 文件，'
                    '或者不是示意图版。' % path)
        else:
            what = '这个图谱 PDF 打不开。文件可能已经损坏、不是 PDF 文件，或者不是示意图版。'
        action = ('换一个第五版示意图版 PDF 文件再试；\n'
                  '确认文件能在 PDF 阅读器里正常打开、没有被加密；\n'
                  '也可以把文件放到程序目录的 resources 文件夹下，'
                  '命名为 %s。' % _PDF_NAME)
        return {'kind': 'input', 'title': '图谱 PDF 打不开', 'what': what, 'action': action}

    if is_page_range:
        page = ctx.get('page')
        page_count = ctx.get('page_count')
        try:
            page_count = int(page_count) if page_count is not None else None
        except (TypeError, ValueError):
            page_count = None
        if page_count and page_count > 0:
            if page is not None and str(page).strip():
                what = ('这份图谱 PDF 共 %d 页，合法页码是 1 到 %d，'
                        '这次却用到了第 %s 页。' % (page_count, page_count, page))
            else:
                what = '这份图谱 PDF 共 %d 页，合法页码是 1 到 %d，这次的页码超出了范围。' % (
                    page_count, page_count)
            action = ('把页码改成 1 到 %d 之间的有效值；\n'
                      '页码 = 图上 Figure 号 + 6（例如 Figure 37 对应第 43 页）。' % page_count)
        else:
            what = '页码超出了这份图谱 PDF 的总页数。'
            action = ('确认页码在图谱总页数范围之内；\n'
                      '页码 = 图上 Figure 号 + 6（例如 Figure 37 对应第 43 页）。')
        return {'kind': 'param', 'title': '页码超出了图谱范围', 'what': what, 'action': action}

    if '标尺数字提取不足' in msg:
        return {
            'kind': 'data',
            'title': '这一页不是示意图页',
            'what': '这一页上没有可用的毫米标尺，没法换算实际尺寸。通常是因为选到了染色图版或非示意图页。',
            'action': ('换到含示意图的页面再试；\n'
                       '本程序只能测量第五版示意图版（矢量线条图），染色图版测不了；\n'
                       '不确定页码时，先点「查找核团」定位。'),
        }

    if '未找到轮廓线像素' in msg:
        return {
            'kind': 'data',
            'title': '没识别出切片轮廓',
            'what': '在这一页的图像里没有找到切片的外轮廓线，无法测量轮廓极值。',
            'action': ('确认选的是第五版示意图版（染色图版没有可识别的轮廓线）；\n'
                       '检查页码是否对应含切片的示意图页。'),
        }

    if '页面中未找到缩写标签' in msg:
        abbr = str(ctx.get('abbr') or '').strip()
        if abbr:
            what = '这一页上没有找到缩写「%s」的标签。' % abbr
        else:
            what = '这一页上没有找到所填缩写的标签。'
        return {
            'kind': 'param',
            'title': '这一页上没有这个缩写',
            'what': what,
            'action': ('缩写区分大小写，必须和图上标签完全一致（如 AD、MD、AVDM）；\n'
                       '先点「查找核团」确认这个缩写在哪些页；\n'
                       '核对是否选错了页。'),
        }

    if '窗口内没有合适大小的连通域' in msg:
        return {
            'kind': 'param',
            'title': '没能框出这个核团',
            'what': '按当前设置，在核团位置周围没圈出大小合适的区域，所以没能框出这个核团。',
            'action': ('把「窗口半径」调大一些（例如从 1.5 调到 3.0）；\n'
                       '放宽「最小面积 / 最大面积」的范围；\n'
                       '勾选「列出候选区域」后对照标注图人工核对。'),
        }

    if '这些缩写在本页都没有可测量的区域' in msg:
        return {
            'kind': 'data',
            'title': '这些缩写在本页都测不了',
            'what': '填写的这些缩写在当前这一页上都没有可测量的区域。',
            'action': ('先点「查找核团」确认这些缩写出现在哪些页；\n'
                       '换到含有该核团的页面；\n'
                       '检查缩写拼写与大小写是否和图上标签一致。'),
        }

    if '全 PDF 未找到缩写标签' in msg:
        abbr = str(ctx.get('abbr') or '').strip()
        if abbr:
            what = '在整份图谱 PDF 里都没有找到缩写「%s」的标签。' % abbr
        else:
            what = '在整份图谱 PDF 里都没有找到所填缩写的标签。'
        return {
            'kind': 'param',
            'title': '整个图谱里都没找到这个缩写',
            'what': what,
            'action': ('核对缩写拼写与大小写（须与图上标签完全一致，含数字或空格的需原样输入）；\n'
                       '确认所选 PDF 是第五版示意图版。'),
        }

    if isinstance(exc, ValueError) and ctx.get('field'):
        return _describe_field(exc, msg, context)

    if isinstance(exc, ValueError):
        return {
            'kind': 'param',
            'title': '输入的内容格式不对',
            'what': msg or '输入框里的内容格式不正确。',
            'action': '按提示把内容改成正确的格式（数字框只填数字）后再试。',
        }

    if isinstance(exc, (OSError, PermissionError)):
        path = _extract_path(msg, exc, ctx)
        if path:
            what = '打开或写入文件失败：%s。文件可能正被其他程序占用，或者没有访问权限。' % path
        else:
            what = '打开或写入文件失败。文件可能正被其他程序占用，或者没有访问权限。'
        return {
            'kind': 'system',
            'title': '打开或写入文件失败',
            'what': what,
            'action': ('确认该文件没有被其他程序（如 PDF 阅读器、Excel）占用；\n'
                       '检查目标文件夹是否有写入权限；\n'
                       '换一个位置（如桌面或文档文件夹）后再试。'),
        }

    return {
        'kind': 'unknown',
        'title': '程序遇到了没预料到的问题',
        'what': '程序在运行过程中遇到了没有预料到的问题，这一步没有完成。',
        'action': ('把下方「技术细节」（或日志文件）发给开发者；\n'
                   '可以先保存好已有结果，再重试一次。'),
    }


def describe(exc, context=None):
    """把异常翻译成结构化人话，并写出诊断日志。

    返回 dict，键：kind / title / what / action / detail / log_path。
    """
    info = _classify(exc, context)
    info['detail'] = _detail_text(exc)
    info['log_path'] = write_diagnostic(exc, context)
    return info


def _log_dir():
    appdata = os.environ.get('APPDATA')
    if appdata:
        base = Path(appdata) / 'PaxinosMeasure'
    else:
        base = Path.home() / '.paxinos_measure'
    return base / 'logs'


def _qt_versions():
    try:
        import PySide6
        pyside_ver = str(getattr(PySide6, '__version__', '未知'))
    except Exception:
        pyside_ver = '未知'
    try:
        from PySide6.QtCore import qVersion
        qt_ver = str(qVersion())
    except Exception:
        qt_ver = '未知'
    return pyside_ver, qt_ver


def write_diagnostic(exc, context=None):
    """把完整诊断信息写到日志文件，返回路径；任何失败都返回 ''。"""
    try:
        log_dir = _log_dir()
        log_dir.mkdir(parents=True, exist_ok=True)
        now = time.time()
        base = 'error_%s-%03d' % (time.strftime('%Y%m%d-%H%M%S', time.localtime(now)),
                                  int((now % 1) * 1000))
        try:
            ctx_text = repr(context)
        except Exception:
            ctx_text = '<无法序列化>'
        pyside_ver, qt_ver = _qt_versions()
        lines = [
            '时间: %s' % time.strftime('%Y-%m-%d %H:%M:%S'),
            '异常类型: %s' % _type_name(exc),
            '异常消息: %s' % _base_name(exc),
            '上下文: %s' % ctx_text,
            'Python: %s' % sys.version.replace('\n', ' '),
            'PySide6: %s' % pyside_ver,
            'Qt: %s' % qt_ver,
            '平台: %s' % platform.platform(),
            '',
            '---- 技术细节 ----',
            _detail_text(exc),
            '',
        ]
        text = '\n'.join(lines)
        seq = 1
        while seq <= 999:
            name = ('%s.log' % base) if seq == 1 else ('%s_%d.log' % (base, seq))
            path = log_dir / name
            try:
                with open(path, 'x', encoding='utf-8') as fh:
                    fh.write(text)
                return str(path)
            except FileExistsError:
                seq += 1
        return ''
    except Exception:
        return ''


def _center_dialog(dialog, parent):
    """相对父窗口居中；父窗口不可见或尺寸无效时相对屏幕居中。"""
    try:
        dialog.adjustSize()
        w = max(dialog.width(), dialog.sizeHint().width())
        h = max(dialog.height(), dialog.sizeHint().height())
    except Exception:
        w, h = 560, 320
    x = y = None
    try:
        pw = parent if isinstance(parent, QWidget) else None
        if pw is not None:
            top = pw.window()
            if top is not None and top.isVisible():
                geom = top.frameGeometry()
                if geom.width() > 1 and geom.height() > 1:
                    x = geom.x() + (geom.width() - w) // 2
                    y = geom.y() + (geom.height() - h) // 2
    except Exception:
        x = y = None
    try:
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
    except Exception:
        avail = None
    if avail is not None:
        if x is None or y is None:
            x = avail.x() + (avail.width() - w) // 2
            y = avail.y() + (avail.height() - h) // 2
        x = max(avail.x(), min(x, avail.x() + max(avail.width() - w, 0)))
        y = max(avail.y(), min(y, avail.y() + max(avail.height() - h, 0)))
    if x is None or y is None:
        x = y = 0
    try:
        dialog.move(int(x), int(y))
    except Exception:
        pass


class _ErrorDialog(QDialog):
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.close()
            return
        super().keyPressEvent(event)


def show_error(parent, exc, context=None, on_close=None):
    """弹出非阻塞模态的人话错误面板（QDialog），返回该对话框。"""
    info = describe(exc, context)

    dialog = _ErrorDialog(parent)
    dialog.setObjectName('ErrorDialog')
    dialog.setWindowTitle(info.get('title') or '出错了')
    dialog.setModal(True)
    try:
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    except Exception:
        pass
    dialog.setMinimumWidth(520)
    dialog.setStyleSheet('QDialog#ErrorDialog { background-color: %s; }' % BG)

    root = QVBoxLayout(dialog)
    root.setContentsMargins(20, 16, 20, 16)
    root.setSpacing(12)

    header = QHBoxLayout()
    header.setSpacing(12)
    badge = QLabel('!', dialog)
    badge.setFixedSize(32, 32)
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    badge.setFont(QFont('Segoe UI', 16, QFont.Weight.Bold))
    badge.setStyleSheet(
        'background-color: %s; color: #FFFFFF; border-radius: 16px;' % ERROR)
    header.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)

    title_label = QLabel(str(info.get('title') or '出错了'), dialog)
    title_label.setWordWrap(True)
    title_label.setFont(QFont('Microsoft YaHei UI', 16, QFont.Weight.Bold))
    title_label.setStyleSheet('color: %s; background: transparent;' % TEXT)
    header.addWidget(title_label, 1)
    root.addLayout(header)

    what_label = QLabel(str(info.get('what') or ''), dialog)
    what_label.setWordWrap(True)
    what_label.setFont(QFont('Microsoft YaHei UI', 10))
    what_label.setStyleSheet('color: %s; background: transparent;' % TEXT)
    root.addWidget(what_label)

    action_box = QFrame(dialog)
    action_box.setStyleSheet(
        'QFrame { background-color: %s; border: 1px solid %s; border-radius: 6px; }'
        % (BG, BORDER))
    action_lay = QVBoxLayout(action_box)
    action_lay.setContentsMargins(12, 10, 12, 10)
    action_label = QLabel('你可以这样做：\n' + str(info.get('action') or ''), action_box)
    action_label.setWordWrap(True)
    action_label.setFont(QFont('Microsoft YaHei UI', 10))
    action_label.setStyleSheet('color: %s; background: transparent; border: none;' % TEXT)
    action_lay.addWidget(action_label)
    root.addWidget(action_box)

    detail_btn = QPushButton('展开技术细节', dialog)
    detail_btn.setProperty('variant', 'link')
    detail_btn.setFlat(True)
    detail_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    detail_btn.setStyleSheet(
        'QPushButton { text-align: left; background: transparent; border: none;'
        ' color: %s; padding: 2px 0px; }' % PRIMARY)
    root.addWidget(detail_btn)

    detail_edit = QPlainTextEdit(dialog)
    detail_edit.setReadOnly(True)
    detail_edit.setFont(QFont('Consolas', 9))
    detail_edit.setPlainText(str(info.get('detail') or ''))
    detail_edit.setMinimumHeight(160)
    detail_edit.setMaximumHeight(260)
    detail_edit.setStyleSheet(
        'QPlainTextEdit { background-color: #F1F5F9; color: %s;'
        ' border: 1px solid %s; border-radius: 6px; padding: 6px; }' % (TEXT, BORDER))
    detail_edit.setVisible(False)
    root.addWidget(detail_edit)

    footer = QHBoxLayout()
    footer.setSpacing(8)
    copy_btn = QPushButton('复制详情', dialog)
    open_btn = QPushButton('打开日志目录', dialog)
    close_btn = QPushButton('关闭', dialog)
    close_btn.setProperty('variant', 'primary')
    close_btn.setDefault(True)
    log_path = info.get('log_path') or ''
    open_btn.setEnabled(bool(log_path))
    footer.addWidget(copy_btn)
    footer.addWidget(open_btn)
    footer.addStretch(1)
    footer.addWidget(close_btn)
    root.addLayout(footer)

    hint = QLabel('', dialog)
    hint.setWordWrap(True)
    hint.setFont(QFont('Microsoft YaHei UI', 9))
    hint.setStyleSheet('color: %s; background: transparent;' % TEXT_SECONDARY)
    hint.setVisible(False)
    root.addWidget(hint)

    detail_open = {'flag': False}

    def _toggle_detail():
        detail_open['flag'] = not detail_open['flag']
        detail_edit.setVisible(detail_open['flag'])
        detail_btn.setText('收起技术细节' if detail_open['flag'] else '展开技术细节')
        _center_dialog(dialog, parent)

    def _copy_detail():
        try:
            clipboard = QApplication.clipboard()
            if clipboard is None:
                raise RuntimeError('剪贴板不可用')
            clipboard.setText(str(info.get('detail') or ''))
            hint.setText('技术细节已复制到剪贴板')
        except Exception:
            hint.setText('复制失败：请展开技术细节后手动选中复制')
        hint.setVisible(True)
        _center_dialog(dialog, parent)

    def _open_folder():
        if not log_path:
            return
        try:
            folder = str(Path(log_path).parent)
            if hasattr(os, 'startfile'):
                os.startfile(folder)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        except Exception:
            try:
                hint.setText('无法打开日志目录：%s' % folder)
                hint.setVisible(True)
            except Exception:
                pass

    detail_btn.clicked.connect(_toggle_detail)
    copy_btn.clicked.connect(_copy_detail)
    open_btn.clicked.connect(_open_folder)
    close_btn.clicked.connect(dialog.close)

    state = {'closed': False}

    def _on_finished(_result=0):
        if state['closed']:
            return
        state['closed'] = True
        if on_close is not None:
            try:
                on_close()
            except Exception:
                pass

    try:
        dialog.finished.connect(_on_finished)
    except Exception:
        pass

    _center_dialog(dialog, parent)
    try:
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
    except Exception:
        pass
    return dialog


def install_excepthook(app, context_fn=None):
    """安装 sys.excepthook，把未捕获异常转成人话错误面板；返回旧 handler。"""
    old = sys.excepthook

    def handler(exc_type, exc_value, exc_tb):
        try:
            if not isinstance(exc_value, BaseException):
                exc_value = RuntimeError(str(exc_value))
            if getattr(exc_value, '__traceback__', None) is None and exc_tb is not None:
                try:
                    exc_value = exc_value.with_traceback(exc_tb)
                except Exception:
                    pass
            ctx = None
            if context_fn is not None:
                try:
                    ctx = context_fn()
                except Exception:
                    ctx = None
            try:
                inst = QApplication.instance()
            except Exception:
                inst = None
            if inst is not None:
                try:
                    parent = inst.activeWindow()
                except Exception:
                    parent = None
                try:
                    show_error(parent, exc_value, ctx)
                    return
                except Exception:
                    pass
            print('未处理异常: %s: %s' % (
                getattr(exc_type, '__name__', exc_type), exc_value), file=sys.stderr)
        except Exception as inner:
            try:
                print('错误面板自身异常: %r' % (inner,), file=sys.stderr)
            except Exception:
                pass

    sys.excepthook = handler
    return old


def inline_message(exc, context=None):
    """给参数填错用的一行内联提示（≤30 字，不弹窗、不写日志）。"""
    try:
        info = _classify(exc, context)
        text = str(info.get('what') or '').replace('\r', ' ').replace('\n', ' ').strip()
    except Exception:
        text = _base_name(exc).strip()
    if not text:
        text = '输入有误，请检查后重试'
    if len(text) > 30:
        text = text[:29] + '…'
    return text
