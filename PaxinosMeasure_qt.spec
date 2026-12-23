# -*- mode: python ; coding: utf-8 -*-
# PaxinosMeasure 1.0.0
# PaxinosMeasure (PySide6 版) PyInstaller 构建配置 —— onedir 目录形态
#
# 为什么不与旧版 tkinter 一样做 onefile：
#   用户已拍板 Qt 版采用 onedir 目录发布。Qt 的 DLL/插件体积较大，onefile 每
#   次启动都要解压到临时目录，启动慢且更容易被杀软误报。onedir 下所有依赖都
#   在 dist/PaxinosMeasure/_internal/ 里，exe 与它们放在同一目录即可整体拷贝。
#
# 为什么必须用 `python -m PyInstaller` 而不是直接调 pyinstaller.exe：
#   直接调用 pyinstaller.exe 在本环境会出现无任何输出、退出码 1 的情况；
#   用 build_env 里的 python 以模块方式启动才正常。
#
# 怎么运行（在仓库根目录，即本文件所在目录）：
#   build_env\Scripts\python.exe -m PyInstaller --noconfirm PaxinosMeasure_qt.spec
#   （或直接双击 build_qt.bat）
#
# 产物位置：
#   dist\PaxinosMeasure\PaxinosMeasure.exe
#   dist\PaxinosMeasure\_internal\...          （PyInstaller 自动收集的依赖）
#   dist\PaxinosMeasure\resources\<图谱PDF>    （本 spec 在构建后拷贝）
#
# 为什么图谱 PDF 不放进 datas：
#   PyInstaller 的 datas 会被放到 dist/PaxinosMeasure/_internal/ 下（对应
#   sys._MEIPASS），而业务层 atlas_core.DEFAULT_PDF 与 GUI 的路径基准用的是
#   sys.executable 的上一级（即 exe 所在的 dist/PaxinosMeasure/），两者对不上，
#   放进 datas 会导致默认路径找不到 PDF。因此在 spec 末尾【构建完成后】用
#   Python 直接拷到 exe 同级 resources/ 目录，让默认路径直接命中；源文件缺失
#   时只打印警告、不让打包失败（受版权保护的大 PDF 可以不随仓库分发）。
#
# 为什么关闭 UPX：
#   UPX 压缩 Qt 的 DLL（尤其是 Qt6Core/Qt6Gui 等）容易导致运行时崩溃或
#   加载失败，旧版 tkinter spec 虽然开了 UPX，但 Qt 版明确关闭（upx=False）。
#
# 其他约定：
#   无图标文件，不写 icon=；无版本资源文件，不写 version=。
#   PySide6 有 PyInstaller 官方 hook，hiddenimports 保持为空即可（入口直接
#   导入的 PySide6.QtCore/QtGui/QtWidgets 及其依赖会被自动收集）。
#   本程序只用到 QtCore / QtGui / QtWidgets 与 Pillow，未使用 QML/Quick 等，
#   故在 excludes 里排除这些体积较大的 Qt 模块，减小产物并避免误收集。

import shutil
from pathlib import Path

# SPECPATH 是 PyInstaller 执行 spec 时注入的全局变量：仓库根目录（本 spec 所在目录）
_PROJECT_ROOT = Path(SPECPATH)
_PDF_NAME = 'Paxinos脑图谱(第五版)-示意图.pdf'

a = Analysis(
    ['paxinos_gui_qt.py'],
    pathex=[],
    binaries=[],
    # PDF 不放 datas，原因见文件头注释；构建后单独拷贝到 exe 同级 resources/
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 旧版 tkinter GUI 已归档到 legacy_tkinter/，防止被误收集
        'tkinter',
        '_tkinter',
        'gui_theme',
        'gui_errors',
        'paxinos_gui',
        'paxinos_viewer',
        # 未使用的 Qt 大模块（仅安装的是 PySide6 Essentials；程序只导入
        # QtCore / QtGui / QtWidgets，排除 QML/Quick 可显著减小 onedir 体积）
        'PySide6.QtQml',
        'PySide6.QtQmlFeatures',
        'PySide6.QtQuick',
        'PySide6.QtQuickControls2',
        'PySide6.QtQuickTest',
        'PySide6.QtQuickWidgets',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# onedir：EXE 只生成启动器，依赖交给下面的 COLLECT 收集到目录中
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PaxinosMeasure',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='PaxinosMeasure',
)

# ---- 构建后拷贝图谱 PDF 到 exe 同级 resources/ ----
# 对应 atlas_core.DEFAULT_PDF / GUI _default_pdf 的
# sys.executable 上一级 / 'resources' / 'Paxinos脑图谱(第五版)-示意图.pdf'
_src = _PROJECT_ROOT / 'resources' / _PDF_NAME
_dst_dir = Path(DISTPATH) / 'PaxinosMeasure' / 'resources'
if _src.is_file():
    _dst_dir.mkdir(parents=True, exist_ok=True)
    _dst = _dst_dir / _PDF_NAME
    shutil.copy2(_src, _dst)
    print('[PaxinosMeasure] PDF copied to: %s' % _dst)
else:
    print('[PaxinosMeasure] WARNING: PDF not found: %s' % _src)
    print('[PaxinosMeasure] Packaging continues; copy the PDF into '
          'dist\\PaxinosMeasure\\resources\\ manually before shipping.')
