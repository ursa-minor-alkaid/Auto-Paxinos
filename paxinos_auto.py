# -*- coding: utf-8 -*-
"""Paxinos 图谱自动测量命令行入口。

用法示例
--------
    python paxinos_auto.py calibrate --page 43
    python paxinos_auto.py outline   --page 43
    python paxinos_auto.py nucleus   --page 43 --abbr AD
    python paxinos_auto.py all       --page 43 --abbr AD
    python paxinos_auto.py nucleus   --page 43 --abbr AD AVDM --merge    # 脑区合并
    python paxinos_auto.py find      --abbr AD                           # 全 PDF 查找页面

默认读取的图谱为本目录下的
    resources/Paxinos脑图谱(第五版)-示意图.pdf
输出（标注图与 json）默认写入本目录下的 output/。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

import atlas_core as core
import atlas_nucleus as nuc
import atlas_search as search

# 打包成单文件 exe 时 __file__ 位于临时解压目录，改用 exe 所在目录
HERE = (Path(sys.executable).resolve().parent
        if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent)
DEFAULT_OUT = HERE / 'output'
__version__ = '1.0.0'


def parse_abbrs(value):
    """把命令行或界面输入规整成缩写列表，兼容字符串与列表。

    分隔符接受逗号、中文逗号、分号、顿号与空白；重复的缩写只保留一次。
    """
    items = value if isinstance(value, (list, tuple)) else [value]
    out = []
    for it in items:
        for tok in re.split(r'[,，;；、\s]+', str(it or '')):
            tok = tok.strip()
            if tok and tok not in out:
                out.append(tok)
    return out


def _paginate(args):
    doc = core.open_doc(args.pdf)
    return doc, doc[args.page - 1]


def cmd_calibrate(args):
    doc, page = _paginate(args)
    cal = core.calibrate(page, verbose=True)
    print('Bregma %s mm   Interaural %s mm' % (cal['bregma'], cal['interaural']))
    return cal


def cmd_outline(args):
    doc, page = _paginate(args)
    cal = core.calibrate(page)
    ext = core.outline_extremes(page, cal, dpi=args.dpi)
    print('切片轮廓极值（Bregma %s mm 层面）' % cal['bregma'])
    print('  最高点: ML %+.2f  DV_bregma %.2f  DV_interaural %+.2f' %
          (ext['top']['ML'], ext['top']['DV_bregma'], ext['top']['DV_interaural']))
    if 'top_midline' in ext:
        print('  中线处: DV_bregma %.2f  DV_interaural %+.2f' %
              (ext['top_midline']['DV_bregma'], ext['top_midline']['DV_interaural']))
    print('  最低点: ML %+.2f  DV_bregma %.2f  DV_interaural %+.2f' %
          (ext['bottom']['ML'], ext['bottom']['DV_bregma'], ext['bottom']['DV_interaural']))
    return ext


def _print_coordinate(s):
    """注射坐标、脑表面深度与标注图路径，两种模式共用。"""
    coord = s.get('coordinate')
    if isinstance(coord, dict) and all(k in coord for k in ('x_ML', 'y_AP', 'z_DV_bregma')):
        print('        注射坐标（以 bregma 为原点）: x(ML)=%+.2f  y(AP)=%.2f  z(DV)=%+.2f mm' %
              (coord['x_ML'], coord['y_AP'], coord['z_DV_bregma']))
    else:
        print('        注射坐标（以 bregma 为原点）: -')
    if 'depth_from_surface' in s:
        print('        该处脑表面 DV_bregma %.2f，自脑表面起算深度 %.2f mm' %
              (s['brain_surface_dv_bregma'], s['depth_from_surface']))
    if 'overlay' in s:
        print('        标注图: %s' % s['overlay'])


def _print_candidates(cands, indent='        '):
    print('%s候选区域:' % indent)
    for c in sorted(cands, key=lambda c: -c['area_mm2']):
        print('%s  area %.3f  ML %+.2f..%+.2f  DVb %.2f..%.2f  质心 (%+.2f, %.2f)' %
              (indent, c['area_mm2'], c['ml_lo'], c['ml_hi'], c['dv_lo'], c['dv_hi'],
               c['ml_c'], c['dv_c']))


def _write_json(res, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
    print('结果 json: %s' % path)


def cmd_nucleus(args):
    abbrs = parse_abbrs(getattr(args, 'abbr', None))
    merge = bool(getattr(args, 'merge', False))
    doc, page = _paginate(args)

    if merge:
        res = nuc.measure_merged(pdf_path=args.pdf, page_no=args.page, abbrs=abbrs,
                                 dpi=args.dpi, window=args.window,
                                 min_area=args.min_area, max_area=args.max_area,
                                 out_dir=args.out, save=not args.no_save)
        cal = res['calibration']
        print('脑区合并测量 %s  第 %d 页  (Bregma %s mm, Interaural %s mm)' %
              (' + '.join(res['abbreviations']), args.page, cal['bregma'], cal['interaural']))
        if res.get('not_found'):
            print('  本页没有这些缩写的标签：%s' % '、'.join(res['not_found']))
        failed = res.get('failed') or []
        if failed:
            print('  有标签但未能分割出区域：%s' % '、'.join(
                '%s（%s%s）' % (
                    f.get('abbreviation') or '-',
                    {'left': '左侧，', 'right': '右侧，'}.get(f.get('side'), ''),
                    f.get('reason') or '-')
                for f in failed))
        for s in res['sides']:
            member_text = ', '.join(
                '%s(area %.3f mm2, 质心 %+.2f/%.2f)' %
                (m['abbreviation'], m['area_mm2'], m['ml_c'], m['dv_c']) for m in s['members'])
            print('  [%s] 参与合并的脑区: %s' % (s['side'], member_text or '无'))
            if s.get('ml_lo') is None:
                print('        合并范围: -')
            else:
                print('        合并范围: ML %+.2f .. %+.2f   DV_bregma %.2f .. %.2f   并集面积 %.3f mm2'
                      '   共同质心 (ML %+.2f, DVb %.2f)%s' % (
                          s['ml_lo'], s['ml_hi'], s['dv_lo'], s['dv_hi'], s['area_mm2'],
                          s['ml_c'], s['dv_c'], ('  <' + s['warning'] + '>') if s['warning'] else ''))
            _print_coordinate(s)
            if args.list:
                for m in s['members']:
                    print('        成员 %s:' % m['abbreviation'])
                    _print_candidates(m['candidates'], indent='        ')
        if not args.no_save:
            out = Path(args.out or DEFAULT_OUT)
            _write_json(res, out / ('measure_merge_%s_p%d.json' % (nuc.merge_tag(abbrs), args.page)))
        return res

    abbr = abbrs[0]
    res = nuc.measure(pdf_path=args.pdf, page_no=args.page, abbr=abbr,
                      dpi=args.dpi, window=args.window,
                      min_area=args.min_area, max_area=args.max_area,
                      out_dir=args.out, save=not args.no_save)
    cal = res['calibration']
    print('核团 %s  第 %d 页  (Bregma %s mm, Interaural %s mm)' %
          (abbr, args.page, cal['bregma'], cal['interaural']))
    for s in res['sides']:
        print('  [%s] ML %+.2f .. %+.2f   DV_bregma %.2f .. %.2f   area %.3f mm2   质心 (ML %+.2f, DVb %.2f)%s' % (
            s['side'], s['ml_lo'], s['ml_hi'], s['dv_lo'], s['dv_hi'], s['area_mm2'],
            s['ml_c'], s['dv_c'], ('  <' + s['warning'] + '>') if s['warning'] else ''))
        _print_coordinate(s)
        if args.list:
            _print_candidates(s['candidates'])
    if not args.no_save:
        out = Path(args.out or DEFAULT_OUT)
        _write_json(res, out / ('measure_%s_p%d.json' % (abbr, args.page)))
    return res


def cmd_all(args):
    cal = cmd_calibrate(args)
    print()
    cmd_outline(args)
    print()
    cmd_nucleus(args)


def cmd_find(args):
    abbrs = parse_abbrs(getattr(args, 'abbr', None))
    if not abbrs:
        raise RuntimeError('未指定核团缩写，请用 --abbr 指定，如 --abbr AD')
    res = search.search_pdf(pdf_path=args.pdf, abbrs=abbrs,
                            progress=lambda msg: print(msg))
    for h in res['hits']:
        br = '%.2f' % h['bregma'] if h['bregma'] is not None else '-'
        print('%s  第 %d 页  Figure %d  Bregma %s mm  标签 %d 处%s' % (
            h['abbr'], h['page_no'], h['figure_no'], br, h['label_count'],
            '  （非标准页，未按图谱页过滤）' if h['nonstandard'] else ''))
    print('共扫描 %d 页，命中 %d 页，用时 %.2f s' % (
        res['scanned'], len(res['hits']), res['elapsed']))
    if args.json:
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding='utf-8')
        print('结果 json: %s' % path)
    return res


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--pdf', default=None, help='图谱 PDF 路径，默认使用第五版示意图')
    common.add_argument('--page', type=int, required=True, help='PDF 页码（从 1 开始）')
    common.add_argument('--abbr', nargs='+', default=['AD'],
                        help='核团缩写，与页面标签完全一致；可给多个（配合 --merge），也可用逗号分隔')
    common.add_argument('--merge', action='store_true',
                        help='脑区合并：把 --abbr 给出的多个缩写当作一个脑区测量')
    common.add_argument('--dpi', type=int, default=900, help='核团测量渲染 dpi，默认 900')
    common.add_argument('--window', type=float, default=0.8, help='标签周围取样窗口半径（mm），默认 0.8')
    common.add_argument('--min-area', type=float, default=0.01, help='候选区域最小面积（mm2）')
    common.add_argument('--max-area', type=float, default=1.5, help='候选区域最大面积（mm2）')
    common.add_argument('--out', default=str(DEFAULT_OUT), help='输出目录，默认本目录下 output')
    common.add_argument('--no-save', action='store_true', help='只打印结果，不保存图片与 json')
    common.add_argument('--list', action='store_true', help='列出窗口内全部候选区域')

    parser = argparse.ArgumentParser(description='Paxinos 图谱自动测量（标定 / 轮廓极值 / 核团坐标 / 脑区合并）')
    parser.add_argument('--version', action='version',
                        version='Paxinos 图谱自动测量 %s' % __version__)
    sub = parser.add_subparsers(dest='cmd')
    for name, fn in (('calibrate', cmd_calibrate), ('outline', cmd_outline),
                     ('nucleus', cmd_nucleus), ('all', cmd_all)):
        sp = sub.add_parser(name, parents=[common])
        sp.set_defaults(func=fn)
    # find 单独构造 parser：不需要也不接受 --page
    sp = sub.add_parser('find', help='按核团缩写在整个 PDF 中查找页面')
    sp.add_argument('--pdf', default=None, help='图谱 PDF 路径，默认使用第五版示意图')
    sp.add_argument('--abbr', nargs='+', default=['AD'],
                    help='核团缩写，与页面标签完全一致；可给多个，也可用逗号分隔')
    sp.add_argument('--json', default=None, help='将查找结果写入该 JSON 文件')
    sp.set_defaults(func=cmd_find)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, 'func', None):
        parser.print_help()
        return 1
    if args.func in (cmd_nucleus, cmd_all):
        abbrs = parse_abbrs(args.abbr)
        if not abbrs:
            parser.error('需要用 --abbr 指定核团缩写')
        if args.merge and len(abbrs) < 2:
            parser.error('脑区合并（--merge）需要至少两个缩写')
        if not args.merge and len(abbrs) > 1:
            parser.error('给了多个缩写时请加 --merge，或只保留一个缩写')
    try:
        args.func(args)
    except RuntimeError as e:
        # 各命令的预期错误（找不到标签、PDF 不存在、标尺提取不足等）自带排查建议，
        # 直接打印消息即可，不必把 traceback 甩给使用者
        print('错误：%s' % e, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
