# -*- coding: utf-8 -*-
"""把程序异常翻译成「外行也能看懂」的人话报错（界面层）。

界面捕获异常后统一调用这里，得到结构化的说明（标题 / 发生了什么 /
可以怎么做 / 可展开的技术细节），并另将完整诊断写入日志文件。
所有公开函数都可安全调用：不依赖外部主题库，import 时无任何副作用。
"""
from __future__ import annotations

import os
import platform
import sys
import time
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import font as tkfont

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

_FONT_CANDIDATES = ('Microsoft YaHei UI', 'Microsoft YaHei', 'Segoe UI')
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
    # 有些库（如 PyMuPDF）自带同名异常类，不继承内置 FileNotFoundError，需按类名识别
    is_file_missing = (
        isinstance(exc, FileNotFoundError)
        or tname == 'FileNotFoundError'
        or (not is_os_error and ('no such file' in low_msg))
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

    if is_index:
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
            'action': ('核对缩写拼写与大小写（须与图上标签完全一致，含数字或空格的要原样输入）；\n'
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
        try:
            tk_ver = str(tk.TkVersion)
        except Exception:
            tk_ver = '未知'
        lines = [
            '时间: %s' % time.strftime('%Y-%m-%d %H:%M:%S'),
            '异常类型: %s' % _type_name(exc),
            '异常消息: %s' % _base_name(exc),
            '上下文: %s' % ctx_text,
            'Python: %s' % sys.version.replace('\n', ' '),
            'Tk: %s' % tk_ver,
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


def _pick_family(widget):
    """按候选顺序挑一个可用的中文字体族。"""
    try:
        fams = tkfont.families(widget)
    except Exception:
        return 'TkDefaultFont'
    lower = {str(f).lower(): str(f) for f in fams}
    for cand in _FONT_CANDIDATES:
        hit = lower.get(cand.lower())
        if hit:
            return hit
    return 'Segoe UI'


def _pick_mono(widget):
    try:
        fams = tkfont.families(widget)
    except Exception:
        return 'Courier New'
    lower = {str(f).lower(): str(f) for f in fams}
    for cand in ('Consolas', 'Cascadia Mono', 'Courier New'):
        hit = lower.get(cand.lower())
        if hit:
            return hit
    return 'Courier New'


def _center_panel(panel, root, width, height):
    """把面板相对父窗口客户区居中；父窗口未映射、不可见或尺寸无效时相对屏幕居中。

    以父窗口客户区（winfo_rootx/rooty/width/height）中心与面板自身尺寸计算
    面板客户区左上角的目标屏幕坐标；wm geometry 的坐标指向含标题栏和边框的
    外框，因此先放置再测量外框到客户区的偏移并补偿回来。
    """
    try:
        sw, sh = panel.winfo_screenwidth(), panel.winfo_screenheight()
    except Exception:
        sw = sh = 0
    # 目标：面板客户区左上角在屏幕上的坐标
    cx = cy = None
    try:
        visible = False
        if root is not None and root.winfo_exists() and root.winfo_viewable():
            state = str(root.state())
            visible = state not in ('iconic', 'withdrawn')
        if visible and root.winfo_width() > 1 and root.winfo_height() > 1:
            cx = root.winfo_rootx() + (root.winfo_width() - width) // 2
            cy = root.winfo_rooty() + (root.winfo_height() - height) // 2
    except Exception:
        cx = cy = None
    if cx is None or cy is None:
        cx = (sw - width) // 2
        cy = (sh - height) // 2
    if sw > 0:
        cx = max(0, min(cx, max(sw - width, 0)))
    if sh > 0:
        cy = max(0, min(cy, max(sh - height, 0)))
    x, y = max(cx, 0), max(cy, 0)
    panel.geometry('%dx%d+%d+%d' % (width, height, x, y))
    try:
        panel.update_idletasks()
        if panel.winfo_ismapped():
            off_x = panel.winfo_rootx() - x
            off_y = panel.winfo_rooty() - y
        else:
            off_x = off_y = 0
    except Exception:
        off_x = off_y = 0
    if off_x or off_y:
        x = cx - off_x
        y = cy - off_y
        if sw > 0:
            x = max(0, min(x, max(sw - width - off_x, 0)))
        if sh > 0:
            y = max(0, min(y, max(sh - height - off_y, 0)))
        panel.geometry('%dx%d+%d+%d' % (width, height, max(x, 0), max(y, 0)))


def show_error(root, exc, context=None, on_close=None):
    """弹出非阻塞的人话错误面板（tk.Toplevel）。"""
    info = describe(exc, context)
    family = _pick_family(root)
    mono = _pick_mono(root)

    panel = tk.Toplevel(root)
    panel.title('出错了')
    panel.configure(bg=BORDER)
    panel.resizable(False, False)
    try:
        panel.transient(root)
    except Exception:
        pass

    card = tk.Frame(panel, bg=CARD)
    card.pack(fill='both', expand=True, padx=1, pady=1)

    body = tk.Frame(card, bg=CARD)
    body.pack(fill='both', expand=True, padx=20, pady=(16, 8))
    wrap = 500

    header = tk.Frame(body, bg=CARD)
    header.pack(fill='x')
    icon = tk.Label(header, text='!', bg=ERROR, fg='#FFFFFF',
                    font=(family, 16, 'bold'), width=2, pady=4)
    icon.pack(side='left')
    title = tk.Label(header, text=info['title'], bg=CARD, fg=TEXT,
                     font=(family, 16, 'bold'), wraplength=wrap - 60,
                     justify='left', anchor='w')
    title.pack(side='left', padx=(12, 0), fill='x', expand=True)

    what = tk.Label(body, text=info['what'], bg=CARD, fg=TEXT,
                    font=(family, 10), wraplength=wrap, justify='left', anchor='w')
    what.pack(fill='x', pady=(12, 0))

    action_box = tk.Frame(body, bg=BG, highlightthickness=1,
                          highlightbackground=BORDER)
    action_box.pack(fill='x', pady=(12, 0))
    action_lbl = tk.Label(action_box, text='你可以这样做：\n' + info['action'],
                          bg=BG, fg=TEXT, font=(family, 10),
                          wraplength=wrap - 24, justify='left', anchor='w')
    action_lbl.pack(fill='x', padx=12, pady=10)

    detail_holder = tk.Frame(body, bg=CARD)
    detail_box = tk.Frame(detail_holder, bg=CARD)
    detail_text = tk.Text(detail_box, height=12, wrap='word', font=(mono, 9),
                          bg='#F1F5F9', fg=TEXT, relief='flat',
                          highlightthickness=1, highlightbackground=BORDER,
                          padx=8, pady=6)
    scroll = tk.Scrollbar(detail_box, orient='vertical', command=detail_text.yview)
    detail_text.configure(yscrollcommand=scroll.set)
    detail_text.insert('1.0', info['detail'])
    detail_text.configure(state='disabled')
    detail_text.pack(side='left', fill='both', expand=True)
    scroll.pack(side='right', fill='y')

    hint = tk.Label(body, text='', bg=CARD, fg=TEXT_SECONDARY,
                    font=(family, 9), wraplength=wrap, justify='left', anchor='w')

    footer = tk.Frame(card, bg=CARD)
    footer.pack(fill='x', padx=20, pady=(4, 16))

    detail_open = [False]

    def _fit():
        try:
            panel.update_idletasks()
            h = max(220, panel.winfo_reqheight())
            _center_panel(panel, root, 560, h)
        except Exception:
            pass

    def _toggle_detail():
        detail_open[0] = not detail_open[0]
        if detail_open[0]:
            detail_holder.pack(fill='x', pady=(10, 0))
            detail_box.pack(fill='both', expand=True)
            detail_btn.configure(text='收起技术细节 ▴')
        else:
            detail_holder.pack_forget()
            detail_box.pack_forget()
            detail_btn.configure(text='显示技术细节 ▾')
        _fit()

    detail_btn = tk.Button(body, text='显示技术细节 ▾', command=_toggle_detail,
                           bg=CARD, fg=PRIMARY, activebackground=BG,
                           activeforeground=PRIMARY, relief='flat', bd=0,
                           cursor='hand2', font=(family, 10), anchor='w')
    detail_btn.pack(fill='x', pady=(10, 4))

    closed = [False]

    def _close():
        if closed[0]:
            return
        closed[0] = True
        try:
            panel.grab_release()
        except Exception:
            pass
        try:
            panel.destroy()
        except Exception:
            pass
        if on_close is not None:
            try:
                on_close()
            except Exception:
                pass

    def _open_folder():
        log_path = info.get('log_path') or ''
        if not log_path:
            return
        try:
            folder = str(Path(log_path).parent)
            if hasattr(os, 'startfile'):
                os.startfile(folder)
        except Exception:
            pass

    def _copy_detail():
        try:
            panel.clipboard_clear()
            panel.clipboard_append(info.get('detail') or '')
            panel.update_idletasks()
            hint.configure(text='技术细节已复制到剪贴板')
            hint.pack(fill='x', pady=(6, 0))
        except Exception:
            hint.configure(text='复制失败：请点「显示技术细节」展开后手动选中复制')
            hint.pack(fill='x', pady=(6, 0))

    log_btn = tk.Button(footer, text='打开日志文件夹', command=_open_folder,
                        bg=BG, fg=TEXT, activebackground=BORDER,
                        relief='flat', bd=1, highlightthickness=1,
                        highlightbackground=BORDER, cursor='hand2',
                        font=(family, 10), padx=10, pady=5,
                        state='normal' if info.get('log_path') else 'disabled')
    log_btn.pack(side='left')

    copy_btn = tk.Button(footer, text='复制技术细节', command=_copy_detail,
                         bg=BG, fg=TEXT, activebackground=BORDER,
                         relief='flat', bd=1, highlightthickness=1,
                         highlightbackground=BORDER, cursor='hand2',
                         font=(family, 10), padx=10, pady=5)
    copy_btn.pack(side='left', padx=(8, 0))

    ok_btn = tk.Button(footer, text='知道了', command=_close,
                       bg=PRIMARY, fg='#FFFFFF', activebackground='#1D4ED8',
                       activeforeground='#FFFFFF', relief='flat', bd=0,
                       cursor='hand2', font=(family, 10, 'bold'),
                       padx=16, pady=5)
    ok_btn.pack(side='right')

    panel.protocol('WM_DELETE_WINDOW', _close)
    panel.bind('<Escape>', lambda _e: _close())
    panel.bind('<Return>', lambda _e: _close())

    _fit()
    try:
        panel.grab_set()
    except Exception:
        pass
    try:
        panel.focus_set()
    except Exception:
        pass
    return panel


def install_callback_guard(root, context_fn=None):
    """接管 Tk 未捕获的回调异常，统一走人话错误面板。返回旧 handler。"""
    old = getattr(root, 'report_callback_exception', None)

    def handler(exc_type, exc_value, exc_tb):
        try:
            if not isinstance(exc_value, BaseException):
                exc_value = RuntimeError(str(exc_value))
            ctx = None
            if context_fn is not None:
                try:
                    ctx = context_fn()
                except Exception:
                    ctx = None
            if root is not None:
                try:
                    show_error(root, exc_value, ctx)
                    return
                except Exception:
                    pass
            print('未处理异常: %s: %s' % (getattr(exc_type, '__name__', exc_type), exc_value),
                  file=sys.stderr)
        except Exception as inner:
            try:
                print('错误面板自身异常: %r' % (inner,), file=sys.stderr)
            except Exception:
                pass

    try:
        root.report_callback_exception = handler
    except Exception:
        pass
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
