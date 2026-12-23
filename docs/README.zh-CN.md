<h1 align="center">Paxinos 图谱自动测量工具</h1>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="python">
  <img src="https://img.shields.io/badge/segmentation-OpenCV-5C3EE8?logo=opencv&logoColor=white" alt="OpenCV">
  <img src="https://img.shields.io/badge/version-1.0.0-blue" alt="version">
  <a href="https://github.com/ursa-minor-alkaid/Auto-Paxinos/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MITNC--1.0-red.svg" alt="License: MITNC-1.0"></a>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <b>简体中文</b> ·
  <a href="README.fr.md">Français</a>
</p>

从《Paxinos and Franklin's The Mouse Brain in Stereotaxic Coordinates（第五版）》示意图 PDF 中自动读取某个核团的立体定位坐标（以 bregma 为原点），并输出毫米网格标注图与 json。

---

## 坐标体系

图谱前言（第 xi 页）定义了页面四周标尺的含义：

| 位置         | 含义                                        | 正方向           |
| ------------ | ------------------------------------------- | ---------------- |
| 左缘黑字 0–5 | 距内耳线（interaural line）水平面的背腹距离 | 向上（背侧）为正 |
| 右缘红字 1–6 | 距 bregma–lambda 颅顶平面的背腹距离         | 向下（腹侧）为正 |
| 上、下缘数字 | 距中线的距离（ML，mediolateral）            | 中线为 0         |
| 左下角大字   | 距内耳线垂直平面的前后距离（Interaural）    |                  |
| 右上角红字   | 距 bregma 垂直平面的前后距离（Bregma）      | 前方为正         |

最小刻度 0.25 mm，每个 1 mm 印一个数字。注射坐标通常写成 `x(ML) = ±… mm，y(AP) = bregma 值，z(DV) = 距 bregma–lambda 平面的深度`。

---

## 脚本用法

```bash
python paxinos_auto.py calibrate --page 43                    # 只做标定，打印零点与残差
python paxinos_auto.py outline   --page 43                    # 打印轮廓极值
python paxinos_auto.py nucleus   --page 43 --abbr AD          # 测量核团并保存标注图与 json
python paxinos_auto.py nucleus   --page 43 --abbr AD AVDM --merge    # 脑区合并
python paxinos_auto.py all       --page 43 --abbr AD --list   # 标定 + 轮廓 + 核团，并列出候选区域
python paxinos_auto.py find      --abbr AD                    # 按缩写在整份 PDF 中查找页面
python paxinos_auto.py find      --abbr AD AVDM --json out/found.json   # 多个缩写并写入 JSON
```

可选参数：

| 参数                    | 说明                                                                  |
| ----------------------- | --------------------------------------------------------------------- |
| `--pdf`                 | 图谱 PDF 路径，默认 `resources/Paxinos脑图谱(第五版)-示意图.pdf`      |
| `--page`                | PDF 页码（从 1 开始），即 Figure 号 + 6                               |
| `--abbr`                | 核团缩写，与页面标签完全一致，如 `AD`、`MD`、`AVDM`                   |
| `--merge`               | 脑区合并：把 `--abbr` 的多个缩写当作一个脑区测量，至少两个           |
| `--dpi`                 | 渲染分辨率，默认 900；区域很小时可提高到 1200                         |
| `--window`              | 标签周围窗口半径（mm），默认 0.8                                      |
| `--min-area/--max-area` | 候选区域面积范围（mm²），默认 0.01 – 1.5                              |
| `--out`                 | 输出目录，默认 `output/`                                              |
| `--list`                | 打印窗口内全部候选区域，便于人工核对                                  |
| `--no-save`             | 只打印结果，不写文件                                                  |

### 输出文件

| 文件                                              | 内容                                                     |
| ------------------------------------------------- | -------------------------------------------------------- |
| `nucleus_<缩写>_p<页码>_<left/right>.png`         | 目标区域着色图，叠加 0.5 mm 网格与外接框                 |
| `measure_<缩写>_p<页码>.json`                      | 标定参数、两侧范围、质心、注射坐标、候选列表             |
| `merge_<缩写1>-<缩写2>_p<页码>_<left/right>.png`  | 合并着色图：实线框为各成员范围，虚线框为并集包络         |
| `measure_merge_<缩写1>-<缩写2>_p<页码>.json`       | 并集包络范围、并集面积、共同质心、各成员面积、候选列表   |

`--merge` 把多个脑区当作一个整体测量：输出并集范围（ML / DV）、并集面积与共同质心，并给出各成员面积及面积之和，重叠处不重复计入。

### 按缩写查找页面（`find`）

不需要 `--page`，在整份 PDF 的全部页面中查找含该标签的图谱页，每命中一页打印一行：

```text
AD  第 43 页  Figure 37  Bregma -0.71 mm  标签 2 处
共扫描 N 页，命中 M 页，用时 T s
```

- 页码为 PDF 页码，`Figure` 为图号（页码减 6）；`Bregma` 为 `-` 表示该页读不出 bregma。
- 整份 PDF 没有标准页匹配而回退为原始文本匹配时，行尾标注 `（非标准页，未按图谱页过滤）`。
- 加 `--json PATH` 可把完整结果（含各命中页的标签框与坐标）写入 JSON 文件。

查找失败时命令直接报错退出，提示内容与界面「出错了」面板一致（措辞可能略有差异）：

- **找不到 PDF**：用「浏览…」选择示意图版 PDF，或把文件放到程序同目录的 `resources/` 下并命名为 `Paxinos脑图谱(第五版)-示意图.pdf`。
- **未找到该缩写**：核对缩写是否与图上标签完全一致（区分大小写，含数字或空格需原样输入）、是否出现在示意图版图谱中、所选 PDF 是否为第五版示意图版。

---

## 图形界面（GUI）

更多内容参见[使用说明.md](../../使用说明.md)

界面使用 **PySide6（Qt）** 实现。Windows 下双击 `run_gui_qt.bat` 启动（优先 `build_env\Scripts\python.exe`，不存在时回退系统 `python`），或执行 `python paxinos_gui_qt.py`。完整操作见上一级目录的 `使用说明.md` / `使用说明.pdf`。旧版 tkinter 界面已归档到 `legacy_tkinter/`，不再运行、不再打包。

**界面布局**

- 上方三张卡片：**测量参数**（图谱 PDF、输出目录、PDF 页码、核团缩写、脑区合并、运行模式）、可折叠的**高级参数**（渲染 dpi、窗口半径、最小 / 最大面积、列出候选区域、只看不保存）、**操作栏**（`查找核团` / `开始测量` / `显示详细日志` / `打开输出目录` / `打开临时目录`，右侧显示状态）。
- 下方左右分栏：左侧「测量结果」卡片，右侧「查找结果」与「标注图」两个页签。

**测量结果**

- 按左侧 / 右侧两列显示 ML 范围、DV 范围与 `x (ML) / y (AP) / z (DV)`，支持「复制坐标」。
- 「展开详细指标」显示面积、质心、脑表面高度与进针深度。
- 合并模式下标签改为「ML 包络 / DV 包络」（单核团仍为「ML 范围 / DV 范围」），悬停 tooltip 说明这是并集包络、含核团之间空白；展开详情中列出各成员的真实范围与面积。
- 顶部汇总显示未找到标签 / 分割失败的提示；某一侧只有失败成员时显示 `-`。

**查找结果与标注图**

- 两个页签共用同一图片查看器：翻页、Ctrl + 滚轮缩放 25%–800%、拖拽平移、聚焦标签、下一个标签。
- 点「查找核团」后命中页显示在「查找结果」并自动回填页码；测量完成后「标注图」显示本次生成的 `nucleus_*` / `merge_*` 图片。
- 输入多个缩写时，命中页按缩写分组全部列出，初始定位以第一个缩写为准。

**提示与日志**

- 参数错误在对应输入框下方内联提示。
- 运行错误显示非阻塞的「出错了」面板（人话说明 + 可展开的技术细节）。
- 诊断日志写入 `%APPDATA%\PaxinosMeasure\logs\`；主参数与面板展开 / 日志显示状态保存在 `%APPDATA%\PaxinosMeasure\config.json`。

---

## 精度与限制

- **精度**：标定残差通常小于 1 pt（约 0.015 mm），零点不确定度约 ±0.02 mm，与人工在图上读数的差异在同一量级。
- **只支持示意图版 PDF**（矢量线条）。染色图版是照片位图，边界无法按颜色与连通域分割。
- **核团须为封闭区域**。某条边界未画出或缺口过大时，区域会与邻居连通，表现为面积异常偏大；此时用 `--list` 查看候选并调整 `--min-area/--max-area`，或改量相邻区域后人工修正。
- **标签画在核团外部（带引线）** 的核团，需要人工把窗口中心改到核团处，或先用 `--list` 定位正确区域。
- **面积与质心是「绘图边界」的量**，不是组织学边界；作图与统计时以范围与质心为准。
- **合并结果是包络**：范围可能含核团之间的空白，不代表单核团实体；相邻核团交界因屏障内缩约有 0.03–0.04 mm 未计入；被线条 / 标签切开的同一核团碎块会自动合并，并集超过最大面积时回退为只算主体块并警告。

---

## 文件说明

| 文件               | 作用                                              |
| ------------------ | ------------------------------------------------- |
| `atlas_core.py`    | 文本/矢量提取、页面标定、轮廓极值、区域渲染       |
| `atlas_nucleus.py` | 核团连通域分割、标签归属选块与碎块合并、合并包络与成员框、坐标换算、标注图输出 |
| `atlas_search.py`  | 按缩写在整个 PDF 中查找页面（整页渲染与标签标记） |
| `paxinos_auto.py`  | 命令行入口（calibrate / outline / nucleus / all / find） |
| `paxinos_gui_qt.py` | PySide6/Qt 图形界面（主界面：参数区、操作栏、结果卡与双查看器、内联校验与错误面板），与命令行共用测量逻辑 |
| `qt_theme.py`      | Qt 主题 / QSS 与控件工厂 |
| `qt_errors.py`     | 错误分类、非阻塞错误面板与诊断日志 |
| `qt_result_card.py` | Qt 测量结果卡片（坐标、范围、详细指标与复制坐标） |
| `paxinos_viewer_qt.py` | Qt 图片查看器（翻页、缩放平移、标签聚焦） |
| `run_gui_qt.bat`   | Windows 启动脚本（优先 `build_env` 的 Python，回退系统 `python`，失败暂停） |
| `build_qt.bat`     | Windows 打包脚本（调用 `build_env\Scripts\python.exe -m PyInstaller --noconfirm PaxinosMeasure_qt.spec`） |
| `PaxinosMeasure_qt.spec` | PySide6 版 onedir 打包配置（入口 `paxinos_gui_qt.py`），构建后会把图谱 PDF 拷到 exe 同级 `resources\` |
| `PaxinosMeasure_qt_onefile.spec` | PySide6 版 onefile 单文件打包配置（入口同上），图谱 PDF 用 `datas` 打进 exe，运行命令 `python -m PyInstaller --noconfirm PaxinosMeasure_qt_onefile.spec` |
| `paxinos_gui.py`、`paxinos_viewer.py`、`gui_theme.py`、`gui_errors.py` | 已归档的 tkinter 界面实现，位于 `legacy_tkinter/`，不再运行、不再打包 |
| `run_gui.bat`      | 已归档的 tkinter 版启动脚本，位于 `legacy_tkinter/` |
| `PaxinosMeasure.spec` | 已归档的 tkinter 版 PyInstaller 打包配置，位于 `legacy_tkinter/`（仅作历史留档） |
| `requirements.txt` | 依赖清单：pymupdf、numpy、opencv-python-headless、pillow、PySide6-Essentials（>=6.8） |

---

## 复现验证（第 43 页 / Figure 37 / Bregma -0.71 mm）

```text
标定: X0=391.54 pt  YR0=21.10 pt  YB0=421.68 pt  MM=69.08 pt/mm
轮廓: 最高点 DV_bregma 0.26 / 内耳 +5.54；中线处 0.42；最低点 DV_bregma 6.01 / 内耳 -0.21
AD   左: ML -0.94 .. -0.49  DV 2.61 .. 3.15  area 0.081 mm²  质心 (-0.70, 2.84)
AD   右: ML +0.52 .. +0.94  DV 2.64 .. 3.16  area 0.078 mm²  质心 (+0.70, 2.86)
     注射坐标: x(ML)=±0.70  y(AP)=-0.71  z(DV)=2.85 mm（左 2.84 / 右 2.86）
     该处脑表面 DV_bregma≈0.3，自脑表面起算深度≈2.56 mm（左 2.57 / 右 2.55）
```

与最初人工流程得到的数值相差不超过 0.02 mm，差异来自标定零点在刻度栅格上的落点（标尺数字中心与刻度线之间有系统偏差）。

---

## 项目结构

```text
Paxinos_auto/
├── paxinos_auto.py
├── paxinos_gui_qt.py
├── paxinos_viewer_qt.py
├── qt_theme.py
├── qt_errors.py
├── qt_result_card.py
├── atlas_core.py
├── atlas_nucleus.py
├── atlas_search.py
├── run_gui_qt.bat
├── build_qt.bat
├── PaxinosMeasure_qt.spec
├── PaxinosMeasure_qt_onefile.spec
├── requirements.txt
├── legacy_tkinter/                         # 已归档的 tkinter 界面层
│   ├── README.md
│   ├── paxinos_gui.py
│   ├── paxinos_viewer.py
│   ├── gui_theme.py
│   ├── gui_errors.py
│   ├── run_gui.bat
│   └── PaxinosMeasure.spec
├── .gitignore
├── docs/
│   ├── README.md
│   ├── README.zh-CN.md
│   ├── README.fr.md
│   └── llms.md
├── resources/
│   └── Paxinos脑图谱(第五版)-示意图.pdf    # 需自行准备，未纳入版本库
└── output/                                 # 运行时生成
```

`使用说明.md`、`使用说明.pdf` 位于上一级目录（对外分发文件），不纳入本仓库。仓库内不附带 `PaxinosMeasure.exe`（产物在父目录），现有两种打包形态：onedir 用 `PaxinosMeasure_qt.spec`（可直接用 `build_qt.bat`，即 `python -m PyInstaller --noconfirm PaxinosMeasure_qt.spec`），产物为父目录 `PaxinosMeasure\` 目录（`PaxinosMeasure.exe` + `_internal\` + `resources\`，其中 `resources\` 内含图谱 PDF），启动最快；单文件用 `PaxinosMeasure_qt_onefile.spec`（`python -m PyInstaller --noconfirm PaxinosMeasure_qt_onefile.spec`），图谱 PDF 通过 `datas` 内置进 exe，产物为父目录 `PaxinosMeasure.exe`（单文件约 140 MB，与 `PaxinosMeasure\` 目录并存），每次启动会解压到临时目录、启动较慢。已归档的 `legacy_tkinter/PaxinosMeasure.spec` 是旧 tkinter 版配置，仅作历史留档，不再用于打包。

`build_env/`、`dist/` 为本地运行 / 打包环境与产物，按 `.gitignore` 排除。
