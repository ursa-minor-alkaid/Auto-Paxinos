# -*- coding: utf-8 -*-
"""按核团缩写在整个图谱 PDF 中查找页面（搜索层）。

用法
----
    res = search_pdf('AD')
    res = search_pdf(None, ('AD', 'AVDM'), doc=None)
    im = render_page(doc[42], dpi=200, labels=res['hits'][0]['labels'], abbr='AD')

命中条目包含页码、Figure 编号、bregma / interaural 与标签列表，
供命令行与界面直接展示或定位页面。
"""
from __future__ import annotations

import time
from pathlib import Path

from PIL import Image, ImageDraw

import atlas_core as core
import atlas_nucleus as nuc

_PDF_HINT = ('用界面「浏览…」选择示意图版 PDF，或把文件放到程序同目录的 resources/ 下'
             '并命名为 Paxinos脑图谱(第五版)-示意图.pdf')


def _open_pdf(pdf_path):
    """解析并打开图谱 PDF，返回 (doc, 实际使用的路径)。"""
    if pdf_path is None:
        path = Path(core.DEFAULT_PDF)
    elif not str(pdf_path).strip():
        raise RuntimeError('图谱 PDF 路径为空，无法查找。请' + _PDF_HINT)
    else:
        path = Path(str(pdf_path))
    if not path.is_file():
        raise RuntimeError('图谱 PDF 不存在：%s。请%s' % (path, _PDF_HINT))
    try:
        return core.open_doc(path), path
    except Exception as e:
        raise RuntimeError('无法打开图谱 PDF：%s（%s）。请核对文件是否损坏且为第五版示意图版；请%s'
                           % (path, e, _PDF_HINT))


def search_pdf(pdf_path=None, abbrs=('AD',), doc=None, y_max_pt=450.0, min_size=5.0,
               progress=None):
    """在整份 PDF 中按缩写查找标签，返回扫描统计与命中列表。

    图页过滤：只保留 page_ap 能读出 bregma 的页；若过滤后 0 命中但存在原始
    文本匹配，则回退为不过滤（命中条目 nonstandard=True）。
    命中按输入缩写顺序分组，组内按页码升序。
    """
    if isinstance(abbrs, str):
        abbrs = (abbrs,)
    abbrs = list(abbrs) or ['AD']
    t0 = time.perf_counter()
    own_doc, path = False, None
    if doc is None:
        doc, path = _open_pdf(pdf_path)
        own_doc = True
        pdf_str = str(path)
    else:
        pdf_str = str(pdf_path) if pdf_path else str(getattr(doc, 'name', '') or '')

    try:
        page_count = int(doc.page_count)
        raw = {a: [] for a in abbrs}
        hits = {a: [] for a in abbrs}
        scanned = 0
        for idx in range(page_count):
            page = doc[idx]
            page_no, scanned = idx + 1, idx + 1
            bregma, interaural = core.page_ap(page)
            spans = None
            for abbr in abbrs:
                if spans is None:
                    spans = core.page_spans(page)
                labels = nuc.label_hits(page, abbr, spans=spans,
                                        y_max_pt=y_max_pt, min_size=min_size)
                if not labels:
                    continue
                hit = {'abbr': abbr, 'page_no': page_no, 'figure_no': page_no - 6,
                       'bregma': bregma, 'interaural': interaural,
                       'labels': labels, 'label_count': len(labels), 'nonstandard': False}
                raw[abbr].append(hit)
                if bregma is not None:
                    hits[abbr].append(hit)
            if progress and page_no % 10 == 0:
                progress('扫描进度 %d/%d 页' % (page_no, page_count))

        ordered = []
        fallback = not any(hits[a] for a in abbrs) and any(raw[a] for a in abbrs)
        if fallback:
            for abbr in abbrs:
                for hit in raw[abbr]:
                    hit['nonstandard'] = True
                    ordered.append(hit)
        else:
            for abbr in abbrs:
                ordered.extend(sorted(hits[abbr], key=lambda h: h['page_no']))
        if not ordered:
            raise RuntimeError(
                '全 PDF 未找到缩写标签：%s（已扫描 %d 页）。请检查：'
                '① 缩写须与图上标签完全一致，区分大小写，含数字/空格的需原样输入；'
                '② 确认该缩写确实出现在示意图版图谱中；'
                '③ 确认所选 PDF 是第五版示意图版' % ('、'.join(abbrs), scanned))
        return {'pdf': pdf_str, 'page_count': page_count, 'scanned': scanned,
                'elapsed': round(time.perf_counter() - t0, 3), 'hits': ordered}
    finally:
        if own_doc:
            try:
                doc.close()
            except Exception:
                pass


def render_page(page, dpi=200, labels=None, abbr=None):
    """整页渲染为 PIL 图像；给出 labels 时在图上画框并标注缩写。"""
    arr, dpi = core.render_array(page, dpi)
    im = Image.fromarray(arr)
    if labels:
        dr = ImageDraw.Draw(im)
        scale = dpi / 72.0
        width = max(1, int(round(dpi / 100.0)))
        for lab in labels:
            x0, y0, x1, y1 = lab['bbox']
            box = [x0 * scale, y0 * scale, x1 * scale, y1 * scale]
            dr.rectangle(box, outline=(230, 0, 0), width=width)
            if abbr:
                dr.text((box[0], max(0, box[1] - 12)), str(abbr), fill=(230, 0, 0))
    return im
