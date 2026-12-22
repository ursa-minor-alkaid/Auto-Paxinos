# -*- coding: utf-8 -*-
"""核团区域测量：以图谱缩写标签定位，做连通域分割并换算为立体定位坐标。

原理
----
示意图版 PDF 中，每个核团的边界由实线或虚线绘制，区域内部为白色。
把非白色像素当作“屏障”，用形态学膨胀把虚线缺口封住（膨胀半径由页面
虚线样式的间隙决定，2K >= 间隙像素数），再对空白区域做连通域标记。
包含目标缩写标签的那个连通域即该核团在切片上的绘图区域。取其外接范围、
质心与面积，并由页面标定换算成 mm，最后给出以 bregma 为原点的坐标。

脑区合并
--------
measure_merged() 先按完全相同的逻辑逐个测量每个缩写，再按左右侧把各成员
的区域掩膜放到同一像素网格上取并集，得到“把多个脑区当成一个脑区”的
范围、并集面积与共同质心。成员之间若有重叠，并集面积不会重复计入；
并集面积与各成员面积之和同时给出，便于核对。
"""
from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageDraw

import atlas_core as core

# 合并标注图中各成员区域的着色，按输入顺序循环使用
MEMBER_COLORS = ((255, 90, 90), (90, 160, 255), (110, 210, 120), (255, 200, 60),
                 (200, 130, 255), (60, 215, 215), (255, 150, 90), (150, 150, 150))


def _components_near(labmap, cx, cy, radius):
    """标签附近（半径 radius 像素内）出现过的连通域编号。"""
    y0, y1 = max(0, cy - radius), min(labmap.shape[0], cy + radius + 1)
    x0, x1 = max(0, cx - radius), min(labmap.shape[1], cx + radius + 1)
    sub = labmap[y0:y1, x0:x1]
    ids, _ = np.unique(sub[sub > 0], return_counts=True)
    return set(int(i) for i in ids)


def label_hits(page, abbr, spans=None, y_max_pt=450.0, min_size=5.0):
    """定位页面上的缩写标签（排除底部缩略语表），返回中心、外框与字号。"""
    hits = []
    for t, rect, color, size in (spans if spans is not None else core.page_spans(page)):
        if t != abbr or size < min_size or rect[1] > y_max_pt:
            continue
        xc, yc = (rect[0] + rect[2]) / 2.0, (rect[1] + rect[3]) / 2.0
        hits.append({'x_pt': xc, 'y_pt': yc, 'bbox': tuple(rect), 'size': size})
    return hits


def find_labels(page, cal, abbr, y_max_pt=450.0, min_size=5.0, spans=None):
    """定位页面上的缩写标签（排除底部缩略语表），返回标签中心与 mm 坐标。"""
    labels = []
    for hit in label_hits(page, abbr, spans=spans, y_max_pt=y_max_pt, min_size=min_size):
        xc, yc = hit['x_pt'], hit['y_pt']
        labels.append({'x_pt': xc, 'y_pt': yc,
                       'ml': (xc - cal['X0']) / cal['MM'],
                       'dvb': (yc - cal['YR0']) / cal['MM']})
    return labels


def merge_tag(abbrs):
    """合并测量的文件名标签，如 ['AD', 'AVDM'] -> 'AD-AVDM'。"""
    parts = [re.sub(r'[^0-9A-Za-z]+', '', str(a)) for a in abbrs]
    return '-'.join(p for p in parts if p) or 'merge'


def _segment(page, cal, lab, dpi, window, min_area, max_area, gap_pt):
    """对单个标签做窗口渲染与连通域分割。

    返回 (结果字典, 选中区域的布尔掩膜, 窗口位图, 窗口 pt 矩形)。
    """
    X0, YR0, MM = cal['X0'], cal['YR0'], cal['MM']
    k = int(round(gap_pt * dpi / 72.0 / 2.0)) + 4      # 膨胀半径（像素）
    px = 72.0 / dpi                                    # pt / 像素
    mm_px = px / MM                                    # mm / 像素

    clip = pymupdf.Rect(X0 + (lab['ml'] - window) * MM, YR0 + (lab['dvb'] - window) * MM,
                        X0 + (lab['ml'] + window) * MM, YR0 + (lab['dvb'] + window) * MM)
    img = core.render_clip(page, clip, dpi)
    white = (img > 235).all(axis=2)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * k + 1, 2 * k + 1))
    barrier = cv2.dilate((~white).astype(np.uint8), kernel)
    free = (barrier == 0).astype(np.uint8)
    n, labmap, stats, cent = cv2.connectedComponentsWithStats(free, 8)

    cx = int(round((lab['x_pt'] - clip.x0) / px))
    cy = int(round((lab['y_pt'] - clip.y0) / px))
    near_ids = _components_near(labmap, cx, cy, int(round(0.2 * MM / px)))

    candidates = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        area_mm = area * mm_px ** 2
        if not (min_area <= area_mm <= max_area):
            continue
        candidates.append({
            'id': i, 'area_mm2': area_mm,
            'ml_lo': (clip.x0 + x * px - X0) / MM, 'ml_hi': (clip.x0 + (x + w) * px - X0) / MM,
            'dv_lo': (clip.y0 + y * px - YR0) / MM, 'dv_hi': (clip.y0 + (y + h) * px - YR0) / MM,
            'ml_c': (clip.x0 + cent[i][0] * px - X0) / MM,
            'dv_c': (clip.y0 + cent[i][1] * px - YR0) / MM,
        })

    # 选择区域：优先取标签附近（半径 0.2 mm）出现过、且质心离标签最近的候选
    hits = [c for c in candidates if c['id'] in near_ids]
    pool = hits or candidates
    chosen, warning = None, None
    if pool:
        chosen = min(pool, key=lambda c: (c['ml_c'] - lab['ml']) ** 2 + (c['dv_c'] - lab['dvb']) ** 2)
        if not hits:
            warning = '标签附近没有合适大小的连通域，改用质心最近的候选区域'
    if chosen is None:
        raise RuntimeError('窗口内没有合适大小的连通域，建议加大 --window 或调整 --min-area/--max-area')

    mask = (labmap == chosen['id'])
    res = {
        'label_ml': lab['ml'], 'label_dvb': lab['dvb'],
        'area_mm2': chosen['area_mm2'],
        'ml_lo': chosen['ml_lo'], 'ml_hi': chosen['ml_hi'],
        'dv_lo': chosen['dv_lo'], 'dv_hi': chosen['dv_hi'],
        'ml_c': chosen['ml_c'], 'dv_c': chosen['dv_c'],
        'warning': warning,
        'candidates': candidates,
    }
    return res, mask, img, clip


def _add_coordinate(page, cal, res):
    """补上以 bregma 为原点的坐标，以及该处脑表面高度与进针深度。"""
    res['coordinate'] = {'x_ML': res['ml_c'], 'y_AP': cal['bregma'], 'z_DV_bregma': res['dv_c']}
    surf = core.dorsal_dv(page, cal, res['ml_c'])
    if surf is not None:
        res['brain_surface_dv_bregma'] = surf
        res['depth_from_surface'] = res['dv_c'] - surf


def measure(pdf_path=None, page_no=43, abbr='AD', cal=None, dpi=900, window=0.8,
            min_area=0.01, max_area=1.5, outline=None, out_dir=None, save=True):
    """测量指定核团，返回结果字典（含左右两侧区域与注射坐标）。"""
    doc = core.open_doc(pdf_path)
    page = doc[page_no - 1]
    cal = cal or core.calibrate(page)
    spans = core.page_spans(page)
    labels = find_labels(page, cal, abbr, spans=spans)
    if not labels:
        raise RuntimeError('页面中未找到缩写标签 %r，请检查页码或缩写' % abbr)
    gap_pt = core.dash_gap_pt(page)

    results = []
    for lab in labels:
        res, mask, img, clip = _segment(page, cal, lab, dpi, window, min_area, max_area, gap_pt)
        res['side'] = 'left' if lab['ml'] < 0 else 'right'
        _add_coordinate(page, cal, res)

        if save and out_dir:
            out_dir = Path(out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            png = out_dir / ('nucleus_%s_p%d_%s.png' % (abbr, page_no, res['side']))
            _save_overlay(img, mask, cal, clip, dpi, png, abbr, res)
            res['overlay'] = str(png)

        results.append(res)

    return {'pdf': str(pdf_path or core.DEFAULT_PDF), 'page': page_no, 'abbreviation': abbr,
            'calibration': cal, 'sides': results}


def measure_merged(pdf_path=None, page_no=43, abbrs=('AD',), cal=None, dpi=900, window=0.8,
                   min_area=0.01, max_area=1.5, out_dir=None, save=True):
    """把多个缩写当作一个脑区测量：逐个分割后按左右侧取并集。

    每个缩写的分割与选区逻辑与 measure() 完全一致；区别只在选区之后把同一侧
    各成员的区域掩膜并到一张像素网格上，再由并集算范围、面积与共同质心。
    返回字典中 sides 每侧带 members（各成员自身的结果）与并集结果。
    """
    doc = core.open_doc(pdf_path)
    page = doc[page_no - 1]
    cal = cal or core.calibrate(page)
    spans = core.page_spans(page)
    gap_pt = core.dash_gap_pt(page)
    X0, YR0, MM = cal['X0'], cal['YR0'], cal['MM']
    px = 72.0 / dpi
    mm_px = px / MM
    abbrs = list(abbrs)

    groups = {'left': [], 'right': []}
    not_found, failed = [], []
    for abbr in abbrs:
        labels = find_labels(page, cal, abbr, spans=spans)
        if not labels:
            not_found.append(abbr)
            continue
        for lab in labels:
            try:
                res, mask, img, clip = _segment(page, cal, lab, dpi, window, min_area, max_area, gap_pt)
            except RuntimeError as e:
                failed.append({'abbreviation': abbr, 'reason': str(e)})
                continue
            side = 'left' if lab['ml'] < 0 else 'right'
            groups[side].append({'abbreviation': abbr, 'res': res, 'mask': mask, 'clip': clip})

    if not groups['left'] and not groups['right']:
        raise RuntimeError('这些缩写在本页都没有可测量的区域：%s' % '、'.join(abbrs))

    sides = []
    for side in ('left', 'right'):
        members = groups[side]
        if not members:
            continue
        # 共同像素网格：取各成员窗口的并集范围，逐个把掩膜按 pt 偏移贴上去
        x0 = min(m['clip'].x0 for m in members)
        y0 = min(m['clip'].y0 for m in members)
        x1 = max(m['clip'].x1 for m in members)
        y1 = max(m['clip'].y1 for m in members)
        W = max(1, int(round((x1 - x0) / px)))
        H = max(1, int(round((y1 - y0) / px)))
        canvas = np.zeros((H, W), dtype=bool)
        for m in members:
            ox = int(round((m['clip'].x0 - x0) / px))
            oy = int(round((m['clip'].y0 - y0) / px))
            mh, mw = m['mask'].shape
            hh, ww = min(mh, H - oy), min(mw, W - ox)
            if hh <= 0 or ww <= 0:
                continue
            canvas[oy:oy + hh, ox:ox + ww] |= m['mask'][:hh, :ww]
        ys, xs = np.nonzero(canvas)
        if len(ys) == 0:
            continue

        area_union = float(canvas.sum() * mm_px ** 2)
        area_sum = float(sum(m['res']['area_mm2'] for m in members))
        notes = []
        if area_sum - area_union > 1e-6:
            notes.append('成员区域有重叠，并集面积已扣除重叠部分（各成员面积之和 %.3f mm2）' % area_sum)
        present = [m['abbreviation'] for m in members]
        absent = [a for a in abbrs if a not in present]
        if absent:
            notes.append('本侧没有标签的缩写：%s' % '、'.join(absent))

        res = {
            'side': side,
            'abbreviations': present,
            'missing': absent,
            'members': [dict(m['res'], abbreviation=m['abbreviation']) for m in members],
            'area_mm2': area_union,
            'area_sum_mm2': area_sum,
            'ml_lo': (x0 + xs.min() * px - X0) / MM,
            'ml_hi': (x0 + (xs.max() + 1) * px - X0) / MM,
            'dv_lo': (y0 + ys.min() * px - YR0) / MM,
            'dv_hi': (y0 + (ys.max() + 1) * px - YR0) / MM,
            'ml_c': (x0 + float(xs.mean()) * px - X0) / MM,
            'dv_c': (y0 + float(ys.mean()) * px - YR0) / MM,
            'warning': '；'.join(notes) or None,
        }
        _add_coordinate(page, cal, res)

        if save and out_dir:
            out_dir = Path(out_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            png = out_dir / ('merge_%s_p%d_%s.png' % (merge_tag(abbrs), page_no, side))
            _save_merged_overlay(page, cal, members, canvas, x0, y0, W, H, dpi, png, res)
            res['overlay'] = str(png)

        sides.append(res)

    return {'pdf': str(pdf_path or core.DEFAULT_PDF), 'page': page_no,
            'abbreviations': abbrs, 'merged': True,
            'calibration': cal, 'sides': sides,
            'not_found': not_found, 'failed': failed}


def _draw_grid(dr, im, cal, clip, px):
    """叠加 0.5 mm 网格：纵向红线为 ML，横向绿线为 DV_bregma。"""
    X0, YR0, MM = cal['X0'], cal['YR0'], cal['MM']
    ml0, ml1 = (clip.x0 - X0) / MM, (clip.x1 - X0) / MM
    dv0, dv1 = (clip.y0 - YR0) / MM, (clip.y1 - YR0) / MM
    v = np.ceil(ml0 * 2) / 2
    while v <= ml1:
        x = (X0 + v * MM - clip.x0) / px
        dr.line([(x, 0), (x, im.height)], fill=(220, 0, 0), width=1)
        dr.text((x + 2, 2), '%.1f' % v, fill=(220, 0, 0))
        v += 0.5
    v = np.ceil(dv0 * 2) / 2
    while v <= dv1:
        y = (YR0 + v * MM - clip.y0) / px
        dr.line([(0, y), (im.width, y)], fill=(0, 150, 0), width=1)
        dr.text((2, y - 12), '%.1f' % v, fill=(0, 150, 0))
        v += 0.5


def _save_overlay(img, mask, cal, clip, dpi, path, abbr, res):
    """保存标注图：目标区域着色 + 0.5 mm 网格 + 范围标注。"""
    X0, YR0, MM = cal['X0'], cal['YR0'], cal['MM']
    px = 72.0 / dpi
    base = img.copy()
    base[mask] = (255, 90, 90)
    out = (0.45 * img + 0.55 * base).astype(np.uint8)
    im = Image.fromarray(out)
    dr = ImageDraw.Draw(im)

    _draw_grid(dr, im, cal, clip, px)
    dr.rectangle([(X0 + res['ml_lo'] * MM - clip.x0) / px, (YR0 + res['dv_lo'] * MM - clip.y0) / px,
                  (X0 + res['ml_hi'] * MM - clip.x0) / px, (YR0 + res['dv_hi'] * MM - clip.y0) / px],
                 outline=(0, 120, 255), width=2)
    dr.text((4, im.height - 16), '%s ML %.2f..%.2f  DVb %.2f..%.2f  centre (%.2f, %.2f)' % (
        abbr, res['ml_lo'], res['ml_hi'], res['dv_lo'], res['dv_hi'], res['ml_c'], res['dv_c']),
        fill=(0, 0, 255))
    im.save(path)


def _save_merged_overlay(page, cal, members, canvas, x0, y0, W, H, dpi, path, res):
    """保存合并标注图：各成员分区着色 + 0.5 mm 网格 + 并集外接框 + 共同质心十字。"""
    X0, YR0, MM = cal['X0'], cal['YR0'], cal['MM']
    px = 72.0 / dpi
    clip = pymupdf.Rect(x0, y0, x0 + W * px, y0 + H * px)
    img = core.render_clip(page, clip, dpi)
    base = img.copy()
    hh, ww = min(H, img.shape[0]), min(W, img.shape[1])
    for i, m in enumerate(members):
        ox = int(round((m['clip'].x0 - x0) / px))
        oy = int(round((m['clip'].y0 - y0) / px))
        mh, mw = m['mask'].shape
        h2, w2 = min(mh, hh - oy), min(mw, ww - ox)
        if h2 <= 0 or w2 <= 0:
            continue
        sub = base[oy:oy + h2, ox:ox + w2]
        sub[m['mask'][:h2, :w2]] = MEMBER_COLORS[i % len(MEMBER_COLORS)]
    out = (0.45 * img + 0.55 * base).astype(np.uint8)
    im = Image.fromarray(out)
    dr = ImageDraw.Draw(im)

    _draw_grid(dr, im, cal, clip, px)
    dr.rectangle([(X0 + res['ml_lo'] * MM - clip.x0) / px, (YR0 + res['dv_lo'] * MM - clip.y0) / px,
                  (X0 + res['ml_hi'] * MM - clip.x0) / px, (YR0 + res['dv_hi'] * MM - clip.y0) / px],
                 outline=(0, 120, 255), width=2)
    cx = (X0 + res['ml_c'] * MM - clip.x0) / px
    cy = (YR0 + res['dv_c'] * MM - clip.y0) / px
    dr.line([(cx - 10, cy), (cx + 10, cy)], fill=(0, 0, 0), width=2)
    dr.line([(cx, cy - 10), (cx, cy + 10)], fill=(0, 0, 0), width=2)
    dr.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], outline=(0, 0, 0), width=2)

    dr.text((4, im.height - 32), '%s  ML %.2f..%.2f  DVb %.2f..%.2f  centre (%.2f, %.2f)' % (
        '+'.join(res['abbreviations']), res['ml_lo'], res['ml_hi'],
        res['dv_lo'], res['dv_hi'], res['ml_c'], res['dv_c']), fill=(0, 0, 255))
    dr.text((4, im.height - 16), 'members: ' + ', '.join(
        '%s %.3f' % (m['abbreviation'], m['area_mm2']) for m in res['members']), fill=(0, 0, 255))
    im.save(path)
