<h1 align="center">Paxinos 图谱自动测量工具</h1>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="python">
  <img src="https://img.shields.io/badge/segmentation-OpenCV-5C3EE8?logo=opencv&logoColor=white" alt="OpenCV">
  <img src="https://img.shields.io/badge/output-PNG%20%7C%20JSON-brightgreen" alt="output">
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

## 原理

### 页面标定（atlas_core.calibrate）

示意图 PDF 是矢量文件，文字有文本层、线条有路径层，因此可以精确反解出「PDF 点」与「图谱毫米」之间的线性关系：

1. 用 `get_text('dict')` 取出全部文字片段及其边框与字号，按位置挑出三组标尺数字（上缘、左缘、右缘），数字值就是毫米值。
2. 对每组数字做最小二乘拟合 `坐标 = 零点 + 每毫米点数 × 毫米值`。三条标尺斜率的中位数作为比例尺（本图谱约 69.08 pt/mm）。
3. 用 `get_drawings()` 取出四条页边上的短刻度线，推断最小刻度是 0.25 mm，得到刻度栅格。
4. 数字边框的中心与刻度线之间有约 1 pt 的系统偏差（字体度量造成），且文字笔画可能被误判成刻度。因此栅格相位按两步确定：先用严格容差（0.35 pt）筛掉笔画这类假刻度，再在候选相位中取「数字中心到最近栅格点平均距离」最小的那个。
5. 零点 = 数字拟合截距吸附到该栅格上最近的点。

标定完成后即得三个零点（中线 `X0`、bregma 零点 `YR0`、内耳零点 `YB0`）与比例尺 `MM`。

### 轮廓极值（atlas_core.outline_extremes）

把页面渲染成位图，按切片轮廓线的颜色（深蓝 RGB≈(16,103,153)，由矢量描边颜色自动识别）筛选像素，统计最高点与最低点，换算成两套 DV 坐标，用于回答「脑顶在哪里」「0 为什么不在脑底」这类问题，也用于计算从脑表面起算的进针深度。

### 核团区域分割（atlas_nucleus.measure）

1. **定位标签**：在文本层中查找与缩写完全相同的片段（排除页面底部字号更小的缩略语表），得到标签中心，按中线分成左右两处。
2. **取窗口渲染**：以标签为中心、半径 `--window`（默认 0.8 mm）取矩形区域，按 `--dpi`（默认 900）渲染成位图。
3. **构造屏障**：核团内部是白色，边界是实线或虚线。把非白色像素视为屏障；虚线有缺口（本图谱为 1.44 pt），用形态学膨胀把缺口封住，膨胀半径按 `虚线间隙 / 2 + 4` 像素计算，保证 2K 大于缺口宽度。
4. **连通域标记**：对剩余空白做连通域分析（`connectedComponentsWithStats`），按面积筛选（`--min-area` 至 `--max-area`），得到候选区域。
5. **选中目标**：取标签附近（半径 0.2 mm）出现过、且质心离标签最近的候选区域。这一步利用「图谱标签画在对应核团内部或紧邻处」这一约定，实现自动定位。若标签附近没有尺寸合适的区域，则退回「质心最近」并给出警告。
6. **换算输出**：区域外接矩形与质心由像素坐标换算成 mm，得到 `ML 范围 / DV 范围 / 面积 / 质心`，并组合出以 bregma 为原点的坐标 `x(ML)、y(AP)、z(DV)`；同时给出该 ML 处脑表面高度，得到自脑表面起算的深度。

### 脑区合并（atlas_nucleus.measure_merged）

勾选「脑区合并」（命令行 `--merge`）并给出多个缩写时，逐个分割各成员，把同一侧的成员区域掩膜放到同一像素网格上取并集，由并集得到范围、并集面积与共同质心，同时给出各成员自身的面积与面积之和。成员之间有重叠时，并集面积不会重复计入。命令行要求 `--merge` 至少给出两个缩写；给了多个缩写却不加 `--merge` 会报错。

### 按缩写查找页面（atlas_search.search_pdf）

按缩写在图谱 PDF 的全部页面中查找标签，返回页码、Figure 编号、Bregma / Interaural 与标签列表，界面据此把命中页整页渲染到「查找结果」显示框并标出标签。只保留 `page_ap` 能读出 bregma 的图页；若过滤后 0 命中但存在原始文本匹配，则回退为不过滤（命中条目标记为非标准页）。命中按输入缩写顺序分组，组内按页码升序。

---

## 用法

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

| 参数                    | 说明                                                                             |
| ----------------------- | -------------------------------------------------------------------------------- |
| `--pdf`                 | 图谱 PDF 路径，默认使用本目录的 `resources/Paxinos脑图谱(第五版)-示意图.pdf` |
| `--page`                | PDF 页码（从 1 开始），即图中的 Figure 号加 6                                    |
| `--abbr`                | 核团缩写，与页面标签完全一致，如 `AD`、`MD`、`AVDM`                              |
| `--merge`               | 脑区合并：把 `--abbr` 给出的多个缩写当作一个脑区测量，至少两个缩写               |
| `--dpi`                 | 分割用的渲染分辨率，默认 900；区域很小时可提高到 1200                            |
| `--window`              | 标签周围窗口半径（mm），默认 0.8                                                 |
| `--min-area/--max-area` | 候选区域面积范围（mm²），默认 0.01 至 1.5                                        |
| `--out`                 | 输出目录，默认本目录下 `output/`                                                 |
| `--list`                | 打印窗口内全部候选区域，便于人工核对                                             |
| `--no-save`             | 只打印结果，不写文件                                                             |

输出目录内会生成：

- `nucleus_<缩写>_p<页码>_<左/右>.png`：目标区域着色图，叠加 0.5 mm 网格与外接框
- `measure_<缩写>_p<页码>.json`：标定参数、两侧区域范围、质心、注射坐标、候选列表
- `merge_<缩写1>-<缩写2>_p<页码>_<左/右>.png`：脑区合并时的并集着色图
- `measure_merge_<缩写1>-<缩写2>_p<页码>.json`：脑区合并结果（并集范围、并集面积、共同质心、成员面积、候选列表）

脑区合并（`--merge`）时把多个脑区当作一个整体测量，输出并集范围（ML / DV）、并集面积与共同质心，同时给出各成员的面积及面积之和；成员区域有重叠时并集面积不重复计入。

`find` 子命令不要求 `--page`，按缩写在整份 PDF 的全部页面中查找含该标签的图谱页，每命中一页打印一行：

```text
AD  第 43 页  Figure 37  Bregma -0.71 mm  标签 2 处
共扫描 N 页，命中 M 页，用时 T s
```

页码为 PDF 页码，`Figure` 为图号（页码减 6），`Bregma` 为 `-` 表示该页读不出 bregma；若整份 PDF 没有标准页匹配而回退为原始文本匹配，行尾会标注 `（非标准页，未按图谱页过滤）`。加 `--json PATH` 会把完整结果（含各命中页的标签框与坐标）写入 JSON 文件。

查找失败时命令直接报错退出，提示内容与界面「出错了」面板中的说明一致（措辞可能略有差异）：PDF 路径为空、PDF 不存在或无法打开时，提示用「浏览…」选择示意图版 PDF，或把文件放到程序同目录的 `resources/` 下并命名为 `Paxinos脑图谱(第五版)-示意图.pdf`；整份 PDF 未找到该缩写时，提示核对缩写是否与图上标签完全一致（区分大小写，含数字或空格的需原样输入）、该缩写是否出现在示意图版图谱中、所选 PDF 是否为第五版示意图版。

### 图形界面

Windows 下双击 `run_gui.bat` 启动（优先使用 `build_env\Scripts\python.exe`，该环境不存在时回退到系统 `python`），或执行 `python paxinos_gui.py`。完整操作见上一级目录的 `使用说明.md` / `使用说明.pdf`。

- 上方三张卡片：**测量参数**（图谱 PDF、输出目录、PDF 页码、核团缩写、脑区合并、运行模式）、可折叠的**高级参数**（渲染 dpi、窗口半径、最小 / 最大面积、列出候选区域、只看不保存）与**操作栏**（`查找核团` / `开始测量` / `显示详细日志` / `打开输出目录` / `打开临时目录`，右侧显示状态）。
- 下方左右分栏：左侧「测量结果」卡片按左侧 / 右侧两列显示 ML 范围、DV 范围与 `x (ML) / y (AP) / z (DV)`，支持「复制坐标」与「展开详细指标」（面积、质心、脑表面高度、进针深度）；右侧为「查找结果」与「标注图」两个页签，共用同一图片查看器（翻页、Ctrl+滚轮缩放 25%–800%、拖拽平移、聚焦标签、下一个标签）。点「查找核团」后命中页显示在「查找结果」并自动回填页码；测量完成后「标注图」显示本次生成的 `nucleus_*` / `merge_*` 图片。
- 参数错误在对应输入框下方内联提示；运行错误显示非阻塞的「出错了」面板（人话说明 + 可展开的技术细节），诊断日志写入 `%APPDATA%\PaxinosMeasure\logs\`。
- 主参数与面板展开 / 日志显示状态保存在 `%APPDATA%\PaxinosMeasure\config.json`（兼容旧字段）。

---

## 精度与限制

- 标定残差通常小于 1 pt（约 0.015 mm），配合刻度吸附后零点不确定度约 ±0.02 mm。与人工在图上读数的差异在同一量级。
- 只适用于示意图版 PDF（矢量线条）。染色图版是照片位图，边界无法按颜色与连通域分割。
- 前提是核团在图上是封闭区域；若某条边界未画出或缺口过大，区域会与邻居连通，表现为面积异常偏大，此时用 `--list` 查看候选并调整 `--min-area/--max-area`，或改用量取相邻区域后人工修正。
- 标签画在核团外部（带引线）的核团，需要人工把窗口中心改到核团处，或先用 `--list` 定位正确区域。
- 面积与质心是「绘图边界」的量，不是组织学边界；作图与统计时以范围与质心为准。

---

## 文件说明

| 文件               | 作用                                              |
| ------------------ | ------------------------------------------------- |
| `atlas_core.py`    | 文本/矢量提取、页面标定、轮廓极值、区域渲染       |
| `atlas_nucleus.py` | 核团连通域分割、区域选择、坐标换算、标注图输出    |
| `atlas_search.py`  | 按缩写在整个 PDF 中查找页面（整页渲染与标签标记） |
| `paxinos_auto.py`  | 命令行入口（calibrate / outline / nucleus / all / find） |
| `paxinos_viewer.py` | 「查找结果」与「标注图」两个显示框共用的图片查看器组件 |
| `paxinos_gui.py`   | tkinter 图形界面（测量结果卡片、双页签查看器、内联校验与人话报错），与命令行共用测量逻辑，也是 PyInstaller 打包入口 |
| `gui_theme.py`     | 界面主题与控件工厂（配色、字体、卡片、字段行、提示与图标） |
| `gui_errors.py`    | 把异常翻译成人话的报错面板与诊断日志 |
| `run_gui.bat`      | Windows 启动脚本（优先 `build_env` 的 Python，回退系统 `python`） |
| `requirements.txt` | 依赖清单：pymupdf、numpy、opencv-python、pillow   |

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
├── paxinos_gui.py
├── paxinos_viewer.py
├── gui_theme.py
├── gui_errors.py
├── atlas_core.py
├── atlas_nucleus.py
├── atlas_search.py
├── run_gui.bat
├── requirements.txt
├── PaxinosMeasure.spec
├── .gitignore
├── docs/
│   ├── README.md
│   ├── README.zh-CN.md
│   └── README.fr.md
├── resources/
│   └── Paxinos脑图谱(第五版)-示意图.pdf    # 需自行准备，未纳入版本库
└── output/                                 # 运行时生成
```

`使用说明.md`、`使用说明.pdf` 位于上一级目录（对外分发文件），不纳入本仓库。仓库不附带 `PaxinosMeasure.exe`；如需单文件分发，可用 `PaxinosMeasure.spec` 以 PyInstaller 自行打包。

`build_env/`、`dist/` 为本地运行 / 打包环境与产物，按 `.gitignore` 排除。
