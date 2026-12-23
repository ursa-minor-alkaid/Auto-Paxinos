<h1 align="center">Paxinos Atlas Automatic Measurement Tool</h1>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="python">
  <img src="https://img.shields.io/badge/segmentation-OpenCV-5C3EE8?logo=opencv&logoColor=white" alt="OpenCV">
  <img src="https://img.shields.io/badge/version-1.0.0-blue" alt="version">
  <a href="https://github.com/ursa-minor-alkaid/Auto-Paxinos/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-MITNC--1.0-red.svg" alt="License: MITNC-1.0"></a>
</p>

<p align="center">
  <b>English</b> ·
  <a href="README.zh-CN.md">简体中文</a> ·
  <a href="README.fr.md">Français</a>
</p>

Reads the stereotaxic coordinates of a nucleus (origin at bregma) directly from the schematic PDF of *Paxinos and Franklin's The Mouse Brain in Stereotaxic Coordinates (5th edition)*, and writes an annotated millimetre-grid image and a JSON file.

---

## Coordinate system

The atlas preface (page xi) defines the rulers printed along the four page margins:

| Position                | Meaning                                                       | Positive direction  |
| ----------------------- | ------------------------------------------------------------- | ------------------- |
| Black numbers 0–5, left | Dorsoventral distance from the horizontal interaural plane     | Up (dorsal)         |
| Red numbers 1–6, right  | Dorsoventral distance from the bregma–lambda skull-top plane   | Down (ventral)      |
| Numbers, top and bottom | Distance from the midline (ML, mediolateral)                   | Midline = 0         |
| Large number, bottom-left | Anteroposterior distance from the vertical interaural plane (Interaural) |           |
| Red number, top-right   | Anteroposterior distance from the vertical bregma plane (Bregma) | Anterior          |

The finest tick is 0.25 mm and every 1 mm carries a number. Injection coordinates are usually written as `x(ML) = ±… mm, y(AP) = bregma value, z(DV) = depth from the bregma–lambda plane`.

---

## How it works

The algorithm steps, thresholds and internal conventions for calibration, outline extremes, nucleus segmentation and region merge are documented in [llms.md](llms.md) (Chinese).

---

## Script usage

```bash
python paxinos_auto.py calibrate --page 43                    # calibration only: zero points and residuals
python paxinos_auto.py outline   --page 43                    # outline extremes
python paxinos_auto.py nucleus   --page 43 --abbr AD          # measure the nucleus, save image and JSON
python paxinos_auto.py nucleus   --page 43 --abbr AD AVDM --merge    # region merge
python paxinos_auto.py all       --page 43 --abbr AD --list   # calibration + outline + nucleus, list candidates
python paxinos_auto.py find      --abbr AD                    # search every PDF page for the abbreviation
python paxinos_auto.py find      --abbr AD AVDM --json out/found.json   # several abbreviations, write JSON
```

Optional arguments:

| Argument                | Description                                                                    |
| ----------------------- | ------------------------------------------------------------------------------ |
| `--pdf`                 | Atlas PDF path, default `resources/Paxinos脑图谱(第五版)-示意图.pdf`           |
| `--page`                | PDF page number (1-based), i.e. figure number + 6                              |
| `--abbr`                | Nucleus abbreviation, exactly as printed on the page, e.g. `AD`, `MD`, `AVDM`  |
| `--merge`               | Region merge: measure the `--abbr` abbreviations as one region; at least two   |
| `--dpi`                 | Render resolution, default 900; raise to 1200 for very small regions           |
| `--window`              | Window radius around the label (mm), default 0.8                                |
| `--min-area/--max-area` | Candidate area range (mm²), default 0.01 – 1.5                                 |
| `--out`                 | Output directory, default `output/`                                             |
| `--list`                | Print all candidates in the window for manual checking                          |
| `--no-save`             | Print results only, write no files                                              |

### Output files

| File                                          | Contents                                                                       |
| --------------------------------------------- | ------------------------------------------------------------------------------ |
| `nucleus_<abbr>_p<page>_<left/right>.png`     | Target region coloured, with a 0.5 mm grid and the bounding box overlaid       |
| `measure_<abbr>_p<page>.json`                 | Calibration parameters, ranges on both sides, centroids, injection coordinates, candidate list |
| `merge_<abbr1>-<abbr2>_p<page>_<left/right>.png` | Merge overlay: solid boxes for each member's range, dashed box for the union envelope |
| `measure_merge_<abbr1>-<abbr2>_p<page>.json`  | Union envelope range, union area, common centroid, member areas, candidate list |

`--merge` measures several regions as one: it reports the union range (ML / DV), the union area and the common centroid, plus each member's area and the sum of member areas; overlaps are not counted twice.

### Finding pages by abbreviation (`find`)

Takes no `--page`; it searches every page of the PDF for the abbreviation and prints one line per hit page:

```text
AD  第 43 页  Figure 37  Bregma -0.71 mm  标签 2 处
共扫描 N 页，命中 M 页，用时 T s
```

- The page is the PDF page number and `Figure` is the figure number (page minus 6); `Bregma -` means bregma could not be read on that page.
- If no standard page matches in the whole PDF and the search falls back to raw text matching, the line ends with `（非标准页，未按图谱页过滤）` (non-standard page, not filtered by figure page).
- `--json PATH` writes the full result (label boxes and coordinates of each hit) to a JSON file.

When the search fails the command exits with an error; the message gives the same guidance as the error panel in the GUI (the wording may differ slightly):

- **PDF not found**: pick the schematic PDF with "Browse…", or put the file under `resources/` next to the program as `Paxinos脑图谱(第五版)-示意图.pdf`.
- **Abbreviation not found**: check that the abbreviation matches the printed label exactly (case-sensitive; digits and spaces must be typed as printed), that it appears in the schematic atlas, and that the PDF is the 5th-edition schematic one.

---

## Graphical interface (GUI)

For more, see [使用说明.md](../../使用说明.md)

The interface is implemented with **PySide6 (Qt)**. On Windows, double-click `run_gui_qt.bat` (it prefers `build_env\Scripts\python.exe` and falls back to the system `python`), or run `python paxinos_gui_qt.py`. The full manual is `使用说明.md` / `使用说明.pdf` one level above. The old tkinter interface is archived in `legacy_tkinter/`; it is no longer run or packaged.

**Layout**

- Three cards on top: **measurement parameters** (atlas PDF, output directory, PDF page, nucleus abbreviation, region merge, run mode), a collapsible **advanced parameters** card (render dpi, window radius, min / max area, list candidates, no save) and an **action bar** (`查找核团` / `开始测量` / `显示详细日志` / `打开输出目录` / `打开临时目录`, status on the right).
- Below, split left / right: the **measurement result** card on the left, the **search results** and **annotated image** tabs on the right.

**Measurement result**

- Two columns (left / right) show the ML range, DV range and `x (ML) / y (AP) / z (DV)`, with "copy coordinates".
- The expandable details show area, centroid, brain-surface height and depth.
- In merge mode the labels become **ML envelope / DV envelope** (Chinese UI: `ML 包络 / DV 包络`; single-nucleus mode keeps "ML range / DV range"), with a tooltip explaining that the envelope includes blank space between nuclei; the expanded details list each member's true range and area.
- The top of the card summarises missing-label / segmentation-failure notices; a side with only failed members shows `-`.

**Search results and annotated image**

- Both tabs share one image viewer: paging, Ctrl + wheel zoom 25%–800%, drag to pan, focus on labels, next label.
- "Find nucleus" renders the hit pages in the search-results tab and fills in the page number; after a measurement the annotated-image tab shows the generated `nucleus_*` / `merge_*` files.
- With several abbreviations, hits are grouped by abbreviation and initial positioning starts from the first abbreviation.

**Messages and logs**

- Invalid parameters show an inline message under the corresponding field.
- Runtime errors open a non-blocking error panel with a plain-language explanation and expandable technical details.
- Diagnostics are written to `%APPDATA%\PaxinosMeasure\logs\`; main parameters and panel / log states are stored in `%APPDATA%\PaxinosMeasure\config.json`.

---

## Accuracy and limitations

- **Accuracy**: calibration residuals are usually below 1 pt (about 0.015 mm) and the zero-point uncertainty is about ±0.02 mm, the same order as the difference from manual reading on the figure.
- **Schematic PDF only** (vector lines). The stained plates are photographic bitmaps whose boundaries cannot be segmented by colour and connected components.
- **The nucleus must be a closed region.** If a boundary is not drawn or the gap is too large, the region merges with a neighbour and its area becomes abnormally large; use `--list` to inspect the candidates and adjust `--min-area/--max-area`, or measure the adjacent region and correct manually.
- **Labels drawn outside the nucleus (with a leader line)** require moving the window centre to the nucleus by hand, or locating the correct region with `--list`.
- **Area and centroid describe the drawn boundary**, not the histological boundary; use ranges and centroids for plotting and statistics.
- **The merged result is an envelope**: the range may include blank space between nuclei and is not the extent of any single nucleus; adjacent nuclei lose about 0.03–0.04 mm at a shared boundary because of the barrier inset; a nucleus cut into fragments by its label or by atlas lines is merged automatically, and if the union exceeds the maximum area the measurement falls back to the main block with a warning.

---

## Files

| File               | Purpose                                                              |
| ------------------ | -------------------------------------------------------------------- |
| `atlas_core.py`    | Text/vector extraction, page calibration, outline extremes, region rendering |
| `atlas_nucleus.py` | Nucleus connected-component segmentation, label-ownership block selection and fragment merging, coordinate conversion, merge envelope and member boxes, annotated images |
| `atlas_search.py`  | Search the whole PDF for pages by abbreviation, full-page rendering and label marking |
| `paxinos_auto.py`  | Command-line entry point (calibrate / outline / nucleus / all / find) |
| `paxinos_gui_qt.py` | PySide6/Qt GUI (main window: parameter cards, action bar, result card and two-tab viewers, inline validation, error panel); shares the measurement logic with the CLI |
| `qt_theme.py`      | Qt theme / QSS and widget factories |
| `qt_errors.py`     | Error classification, non-blocking error panel and diagnostic logs |
| `qt_result_card.py` | Qt measurement result card (coordinates, ranges, detailed metrics, copy coordinates) |
| `paxinos_viewer_qt.py` | Qt image viewer (paging, zoom and pan, label focus) |
| `run_gui_qt.bat`   | Windows launcher (prefers the Python in `build_env`, falls back to system `python`, pauses on failure) |
| `build_qt.bat`     | Windows packaging script (calls `build_env\Scripts\python.exe -m PyInstaller --noconfirm PaxinosMeasure_qt.spec`) |
| `PaxinosMeasure_qt.spec` | PySide6 onedir PyInstaller build spec (entry `paxinos_gui_qt.py`); copies the atlas PDF next to the exe afterwards |
| `PaxinosMeasure_qt_onefile.spec` | PySide6 onefile (single-file) build spec (same entry point); embeds the atlas PDF in the exe via `datas`; run with `python -m PyInstaller --noconfirm PaxinosMeasure_qt_onefile.spec` |
| `paxinos_gui.py`, `paxinos_viewer.py`, `gui_theme.py`, `gui_errors.py` | Archived tkinter interface implementation, under `legacy_tkinter/`; no longer run or packaged |
| `run_gui.bat`      | Archived tkinter launcher, under `legacy_tkinter/` |
| `PaxinosMeasure.spec` | Archived tkinter PyInstaller build spec, under `legacy_tkinter/` (kept for historical reference only) |
| `requirements.txt` | Dependencies: pymupdf, numpy, opencv-python-headless, pillow, PySide6-Essentials (>=6.8) |

---

## Reproduction check (page 43 / Figure 37 / Bregma -0.71 mm)

```text
calibration: X0=391.54 pt  YR0=21.10 pt  YB0=421.68 pt  MM=69.08 pt/mm
outline:     highest point DV_bregma 0.26 / interaural +5.54; at midline 0.42; lowest point DV_bregma 6.01 / interaural -0.21
AD   left:   ML -0.94 .. -0.49  DV 2.61 .. 3.15  area 0.081 mm²  centroid (-0.70, 2.84)
AD   right:  ML +0.52 .. +0.94  DV 2.64 .. 3.16  area 0.078 mm²  centroid (+0.70, 2.86)
     injection: x(ML)=±0.70  y(AP)=-0.71  z(DV)=2.85 mm (left 2.84 / right 2.86)
     brain surface at this ML: DV_bregma≈0.3, depth from surface≈2.56 mm (left 2.57 / right 2.55)
```

The values agree with the original manual procedure to within 0.02 mm; the difference comes from where the calibration zero lands on the tick grid (systematic offset between the centres of the ruler numbers and the tick marks).

---

## Project structure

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
├── legacy_tkinter/                         # archived tkinter interface layer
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
│   └── Paxinos脑图谱(第五版)-示意图.pdf    # to be provided separately, not tracked
└── output/                                 # generated at runtime
```

`使用说明.md` and `使用说明.pdf` live one level above (release files) and are not tracked in this repository. No `PaxinosMeasure.exe` is committed to the repository (build outputs live in the parent directory). Two packaging forms are available: onedir uses `PaxinosMeasure_qt.spec` (via `build_qt.bat`, i.e. `python -m PyInstaller --noconfirm PaxinosMeasure_qt.spec`) and produces the parent-directory folder `PaxinosMeasure\` (`PaxinosMeasure.exe` + `_internal\` + `resources\` containing the atlas PDF), with the fastest startup; single-file uses `PaxinosMeasure_qt_onefile.spec` (`python -m PyInstaller --noconfirm PaxinosMeasure_qt_onefile.spec`), embeds the atlas PDF in the exe via `datas` and produces the parent-directory `PaxinosMeasure.exe` (single file, about 140 MB, coexisting with `PaxinosMeasure\`); it extracts to a temporary directory on every launch and therefore starts more slowly. The archived `legacy_tkinter/PaxinosMeasure.spec` is the old tkinter spec and is kept for historical reference only; it is no longer used for packaging.

`build_env/` and `dist/` are the local runtime / packaging environment and build output, excluded by `.gitignore`.
