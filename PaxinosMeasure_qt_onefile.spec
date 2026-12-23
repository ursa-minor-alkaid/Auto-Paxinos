# -*- mode: python ; coding: utf-8 -*-
# PaxinosMeasure 1.0.0
# PaxinosMeasure (PySide6 版) PyInstaller 构建配置 —— onefile 单文件形态
#
# 与 onedir（PaxinosMeasure_qt.spec）的差异：
#   - onedir：EXE + COLLECT 生成目录 dist/PaxinosMeasure/，依赖放在 _internal/，
#     启动最快；图谱 PDF 在构建后拷到 exe 同级 resources/。
#   - onefile：只有 EXE（不写 COLLECT，exclude_binaries 保持 False），所有依赖
#     与数据都打进一个 exe；产物为 dist/PaxinosMeasure.exe（单文件约 320 MB）。
#   - 除打包形态外，入口、name、excludes、关闭 UPX 等约定与 onedir 一致。
#
# 为什么图谱 PDF 走 datas（而不是构建后拷贝）：
#   onefile 的 exe 是独立单文件，没有可写的同级目录可放随附资源；PyInstaller
#   会把 datas 打进 exe，运行时解压到 sys._MEIPASS/resources/。因此这里把
#   resources/Paxinos脑图谱(第五版)-示意图.pdf 声明为 datas，GUI 的
#   _default_pdf() 也增加了基于 sys._MEIPASS 的候选路径来命中它。
#   （onedir 里 PDF 放 datas 会落到 _internal/ 与默认路径对不上，所以那边
#   仍是构建后拷贝；onefile 则必须用 datas 内置。）
#
# 代价：onefile 每次启动都会把 exe 内容解压到临时目录（_MEIxxxxxxx），
#   因此启动明显比 onedir 慢（Qt 依赖较大，通常需等待十余秒到数十秒），
#   且更容易被杀软误报；追求启动速度时请用 onedir 版本。
#
# 为什么关闭 UPX：
#   UPX 压缩 Qt 的 DLL（尤其是 Qt6Core/Qt6Gui 等）容易导致运行时崩溃或
#   加载失败，故与 onedir 一样明确关闭（upx=False）。
#
# 其他约定：
#   无图标文件，不写 icon=；无版本资源文件，不写 version=。
#   hiddenimports 保持为空即可（PySide6 有 PyInstaller 官方 hook）。
#   excludes 与 onedir spec 保持一致：排除归档的 tkinter GUI 相关模块，
#   以及未使用的 QML/Quick 模块以减小体积并避免误收集。
#
# 怎么运行（在仓库根目录，即本文件所在目录）：
#   build_env\Scripts\python.exe -m PyInstaller --noconfirm PaxinosMeasure_qt_onefile.spec
#   （必须用 python -m PyInstaller，不要直接调 pyinstaller.exe，后者在本环境
#   会无输出、退出码 1）
#
# 产物位置：
#   dist\PaxinosMeasure.exe          （单文件，图谱 PDF 已内置）

a = Analysis(
    ['paxinos_gui_qt.py'],
    pathex=[],
    binaries=[],
    # PDF 打进 exe，运行时解压到 sys._MEIPASS/resources/
    datas=[('resources/Paxinos脑图谱(第五版)-示意图.pdf', 'resources')],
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
        # 未使用的 Qt 大模块（程序只导入 QtCore / QtGui / QtWidgets，
        # 排除 QML/Quick 可显著减小体积）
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

# onefile：EXE 直接内嵌 binaries/datas，不写 COLLECT，exclude_binaries 保持 False
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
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
