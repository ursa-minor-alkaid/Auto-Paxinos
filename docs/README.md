<h1 align="center">Paxinos Atlas Automatic Measurement Tool</h1>

<p align="center">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="python">
  <img src="https://img.shields.io/badge/segmentation-OpenCV-5C3EE8?logo=opencv&logoColor=white" alt="OpenCV">
  <img src="https://img.shields.io/badge/version-0.9.0-blue" alt="version">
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

### Page calibration (atlas_core.calibrate)

The schematic PDF is a vector file: text has a text layer and lines have a path layer, so the linear relation between PDF points and atlas millimetres can be recovered exactly:

1. `get_text('dict')` returns every text span with its bounding box and font size; three groups of ruler numbers (top edge, left edge, right edge) are picked by position. The number values are the millimetre values.
2. Each group is fitted by least squares as `coordinate = zero + points per mm × mm value`. The median of the three slopes is used as the scale (about 69.08 pt/mm for this atlas).
3. `get_drawings()` collects the short tick marks on the four page margins, from which the finest tick is inferred to be 0.25 mm and the tick grid is obtained.
4. The centres of the number boxes sit about 1 pt away from the tick marks because of font metrics, and glyph strokes can be mistaken for ticks. The grid phase is therefore fixed in two steps: a strict tolerance (0.35 pt) first removes false ticks such as strokes, then among the candidate phases the one minimizing the mean distance from number centres to the nearest grid point is chosen.
5. Zero = the fitted intercept snapped to the nearest point of that grid.

Calibration yields three zero points (midline `X0`, bregma zero `YR0`, interaural zero `YB0`) and the scale `MM`.

### Outline extremes (atlas_core.outline_extremes)

The page is rendered to a bitmap and pixels matching the colour of the section outline (dark blue, RGB≈(16,103,153), detected automatically from the vector stroke colour) are selected. The highest and lowest points are measured and converted into both DV coordinates. This answers questions such as where the top of the brain lies and why 0 is not at the bottom of the brain, and it also gives the injection depth measured from the brain surface.

### Nucleus region segmentation (atlas_nucleus.measure)

1. **Locate the label**: search the text layer for the span identical to the abbreviation (excluding the smaller abbreviation list at the bottom of the page), take its centre, and split it into a left and a right instance across the midline.
2. **Render a window**: take a rectangle centred on the label with radius `--window` (default 0.8 mm) and render it at `--dpi` (default 900).
3. **Build barriers**: the interior of the nucleus is white and its boundary is a solid or dashed line. Non-white pixels are treated as barriers. Dashed lines have gaps (1.44 pt in this atlas), which are closed by morphological dilation with a radius of `gap / 2 + 4` pixels, so that 2K exceeds the gap width.
4. **Connected components**: label the remaining white space with `connectedComponentsWithStats` and filter by area (`--min-area` to `--max-area`) to obtain candidates.
5. **Select the target**: labels and atlas lines cut one nucleus into several white fragments, and the bounding box of a neighbouring nucleus can also enclose the label point, so candidate ownership is judged from the page text spans rather than by nearest centroid alone:
   - **Label ownership**: a candidate belongs to the label when its mask distance to the current label is ≤ 0.10 mm (about one character height) and it is not clearly closer to another label (if it is closer to another label by 0.015 mm and within 0.12 mm of that other label, it is treated as a neighbour's fragment).
   - **Hard foreign exclusion**: a candidate containing another nucleus's label text — or one touching the window border and adjacent to a foreign-label block — is excluded outright, neither as the main block nor as a merged fragment; if no usable block remains, the code falls back to the closest non-foreign candidate with a warning.
   - **Main block and fragment merging**: the largest owned candidate within 0.10 mm of the label is the main block. Other owned fragments whose area ratio to the main block is 0.2–2.5 and which satisfy "mask distance to the label ≤ 0.10 mm **or** mask distance to the current union ≤ `2k + 4` pixels" (k = barrier dilation radius) are merged iteratively; area, range and centroid are computed from the union. At most 4 extra blocks are merged besides the main block; reaching the cap appends `已并入 4 块，其余相邻块未并入` to the warning.
   - **Fallbacks and warnings**: if the union area exceeds `--max-area`, the code falls back to the main block only with a warning; if no suitable owned block exists near the label, it falls back to the closest-centroid candidate with a warning. Merging fragments emits a warning such as `标签附近有 N 块被线条切开的区域，已合并计算` ("N regions near the label were cut by lines and have been merged").
   - `_segment` / `measure` / `measure_merged` gained an optional `gap_pt` argument (default `None`, meaning the page's dashed-line barrier parameters); it is not exposed on the CLI or in the GUI. The barrier cannot be disabled: disabling it lets dashed gaps leak and areas explode.
6. **Convert and output**: convert the bounding rectangle and centroid from pixels to millimetres to obtain `ML range / DV range / area / centroid`, and combine them into bregma-centred coordinates `x(ML), y(AP), z(DV)`. The brain-surface height at that ML is reported as well, which gives the depth from the brain surface. Each side result carries `selected_ids` (IDs of the selected / merged candidate blocks; inside each `members[]` entry for merges). Annotated images outline every candidate block in the window with a grey 1 px contour and ID number; only selected blocks are tinted and use a darker ID, so selection spill-over can be checked by eye. Merged overlays skip duplicate IDs whose block overlaps an already tinted member region.

### Region merge (atlas_nucleus.measure_merged)

With "region merge" enabled (`--merge` on the command line) and several abbreviations given, each member is segmented first; on each side the member masks are placed on one common pixel grid and unioned. The union gives the range, the union area and the common centroid, while each member's own area and the sum of member areas are reported too. Overlapping members are not counted twice in the union area. At least two abbreviations are required for `--merge`; passing several abbreviations without `--merge` is an error.

- **Envelope range**: the merged range is an **envelope** — the bounding range of the union of the members, including blank space between non-adjacent nuclei; each member's true range is in its entry in the `members` list. Each side entry gains `envelope: true` and `failed_members`; top-level `failed` items gain `side` (`left` / `right`); `missing` still means there is no label for that abbreviation on the page. Existing JSON keys are unchanged, only additions.
- **Failure visibility**: the result distinguishes "no label on this page for these abbreviations" from "label present but the region could not be segmented" (with side and reason). Even if all members on one side fail, a side entry is still emitted with empty `abbreviations` / `members`, numeric fields `null` and an explanatory warning; the GUI shows a dash instead of silently skipping the side. The CLI prints the two reasons separately, with the left/right side.
- **Warnings**: the side warning states that the range is the envelope of the union and contains blank space between nuclei, and that the member list gives each member's true range. When same-side members' masks or bounding boxes are too close, the warning appends `与 X 交界处约 … mm 未计入（屏障内缩）` ("about … mm at the boundary with X is not counted (barrier inset)"); the numbers are unchanged. Because the barrier is dilated per member, adjacent nuclei lose about 0.03–0.04 mm at the shared boundary and their area is slightly smaller.
- **Merged overlay**: in the `merge_*` PNG each member keeps its colour, with its own solid box in the member colour; the union box is now dashed and labelled `包络` (envelope), so the box is not mistaken for a nucleus extent. Every candidate block in each member's window is also outlined in grey 1 px with its ID; IDs overlapping an already tinted member region are skipped.

### Page search by abbreviation (atlas_search.search_pdf)

Searches the text layer of every page of the atlas PDF for the abbreviation and returns the page number, figure number, Bregma / Interaural values and the list of labels. The GUI uses it to render each hit page in full into the "search results" pane with the labels boxed. Only figure pages whose bregma value can be read by `page_ap` are kept; if that filter yields no hit but raw text matches exist, the search falls back to unfiltered matching (hits are flagged as non-standard). Hits are grouped in the order of the input abbreviations and sorted by page number within each group.

---

## Usage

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

| Argument                | Description                                                                                 |
| ----------------------- | ------------------------------------------------------------------------------------------- |
| `--pdf`                 | Atlas PDF path; defaults to `resources/Paxinos脑图谱(第五版)-示意图.pdf` in this directory |
| `--page`                | PDF page number (1-based), i.e. the figure number plus 6                                     |
| `--abbr`                | Nucleus abbreviation, exactly as printed on the page, e.g. `AD`, `MD`, `AVDM`                |
| `--merge`               | Region merge: measure the abbreviations given to `--abbr` as one region; requires at least two |
| `--dpi`                 | Render resolution for segmentation, default 900; raise to 1200 for very small regions        |
| `--window`              | Window radius around the label (mm), default 0.8                                             |
| `--min-area/--max-area` | Candidate area range (mm²), default 0.01 to 1.5                                              |
| `--out`                 | Output directory, default `output/` in this directory                                        |
| `--list`                | Print all candidates in the window for manual checking                                       |
| `--no-save`             | Print results only, write no files                                                           |

The output directory contains:

- `nucleus_<abbr>_p<page>_<left/right>.png`: the target region coloured, with a 0.5 mm grid and the bounding box overlaid
- `measure_<abbr>_p<page>.json`: calibration parameters, ranges on both sides, centroids, injection coordinates, candidate list and the selected candidate IDs `selected_ids`
- `merge_<abbr1>-<abbr2>_p<page>_<left/right>.png`: the merged overlay; each member region is kept in its own colour with a solid box in that colour, and the union envelope is a dashed box labelled `包络` (envelope)
- `measure_merge_<abbr1>-<abbr2>_p<page>.json`: merge result (union envelope range, union area, common centroid, member areas and member ranges, `envelope`, `failed_members`, `failed[].side`, `selected_ids` inside member entries, candidate list)

With a region merge (`--merge`) the members are measured as one region: the union envelope range (ML / DV), the union area and the common centroid are reported, together with each member's area and the sum of member areas. Overlapping members are not counted twice in the union area.

The `find` subcommand does not take `--page`; it searches every page of the PDF for the abbreviation and prints one line per hit page:

```text
AD  第 43 页  Figure 37  Bregma -0.71 mm  标签 2 处
共扫描 N 页，命中 M 页，用时 T s
```

The page is the PDF page number, `Figure` is the figure number (page minus 6), and `Bregma -` means bregma could not be read on that page. If the whole PDF has no standard-page match and the search falls back to raw text matching, the line ends with `（非标准页，未按图谱页过滤）` (non-standard page, not filtered by figure page). `--json PATH` writes the full result (including the label boxes and coordinates of each hit) to a JSON file.

When the search fails the command exits with an error; the message gives the same guidance as the error panel in the GUI (the wording may differ slightly). If the PDF path is empty or the PDF is missing or cannot be opened, it asks you to pick the schematic PDF with "Browse…", or to put the file under `resources/` next to the program as `Paxinos脑图谱(第五版)-示意图.pdf`. If the abbreviation is not found anywhere in the PDF, it asks you to check that the abbreviation matches the printed label exactly (case-sensitive; digits and spaces must be typed as printed), that the abbreviation really appears in the schematic atlas, and that the PDF is the 5th-edition schematic one.

### Graphical interface

On Windows, double-click `run_gui.bat` (it prefers `build_env\Scripts\python.exe` and falls back to the system `python`), or run `python paxinos_gui.py`. The full manual is `使用说明.md` / `使用说明.pdf` one level above.

- Three cards on top: **measurement parameters** (atlas PDF, output directory, PDF page, nucleus abbreviation, region merge, run mode), a collapsible **advanced parameters** card (render dpi, window radius, min / max area, list candidates, no save) and an **action bar** (`查找核团` / `开始测量` / `显示详细日志` / `打开输出目录` / `打开临时目录`, with the status on the right).
- Below, split left/right: the **measurement result** card lists the ML range, DV range and `x (ML) / y (AP) / z (DV)` in left and right columns, with "copy coordinates" and expandable details (area, centroid, brain-surface height, depth); on the right are two tabs, **search results** and **annotated image**, sharing one image viewer (paging, Ctrl+wheel zoom 25%–800%, drag to pan, focus on labels, next label). "Find nucleus" renders hit pages in the search-results tab and fills in the page number; after a measurement the annotated-image tab shows the generated `nucleus_*` / `merge_*` files. With several abbreviations, "Find nucleus" groups and lists all hits by abbreviation, and initial positioning starts from the first hit page of the first abbreviation.
- In merge mode the result-card labels become **ML envelope / DV envelope** (Chinese UI: `ML 包络 / DV 包络`), with a tooltip explaining that the envelope includes blank space between nuclei and that member ranges are in the expanded details; the expanded details list each member's actual ML / DV range and area. Single-nucleus labels remain "ML range / DV range". The top of the result card summarises missing-label / segmentation-failure notices, and a side with only failed members safely renders a dash with a notice. The display layer rewrites technical flag names (e.g. `--window`, `--min-area`) into plain UI wording and dedupes by abbreviation, while logs, JSON and CLI output keep the original technical text.
- Invalid parameters show inline red messages under the input; runtime errors open a non-blocking error panel with a plain-language explanation and expandable technical details; diagnostics are written under `%APPDATA%\PaxinosMeasure\logs\`.
- Main parameters plus the advanced-panel and log-panel states are stored in `%APPDATA%\PaxinosMeasure\config.json` (old fields remain readable).

---

## Accuracy and limitations

- Calibration residuals are usually below 1 pt (about 0.015 mm); after grid snapping the zero-point uncertainty is about ±0.02 mm, the same order as the difference from manual reading on the figure.
- Only the schematic PDF is supported (vector lines). The stained plates are photographic bitmaps whose boundaries cannot be segmented by colour and connected components.
- The nucleus must be a closed region in the drawing. If a boundary is not drawn or the gap is too large, the region merges with a neighbour and its area becomes abnormally large. In that case use `--list` to inspect the candidates and adjust `--min-area/--max-area`, or measure the adjacent region and correct manually.
- For nuclei whose labels are drawn outside the nucleus with a leader line, the window centre has to be moved to the nucleus by hand, or the correct region located with `--list`.
- Area and centroid describe the drawn boundary, not the histological boundary. Use ranges and centroids for plotting and statistics.
- The merged range is an envelope of the union of its members; it may include blank space between nuclei and is not the extent of any single nucleus. Use the `members` list for each member's true range.
- Because each member's region is dilated by the dashed-line barrier, adjacent nuclei lose about 0.03–0.04 mm at a shared boundary and their areas are slightly smaller.
- A nucleus cut into fragments by its label or by atlas lines is merged automatically; if the merged union exceeds `--max-area`, the measurement falls back to the main block only and emits a warning.

---

## Files

| File               | Purpose                                                              |
| ------------------ | -------------------------------------------------------------------- |
| `atlas_core.py`    | Text/vector extraction, page calibration, outline extremes, region rendering |
| `atlas_nucleus.py` | Nucleus connected-component segmentation, label-ownership block selection and fragment merging, coordinate conversion, merge envelope and member boxes, annotated images |
| `atlas_search.py`  | Search the whole PDF for pages by abbreviation, full-page rendering and label marking |
| `paxinos_auto.py`  | Command-line entry point (calibrate / outline / nucleus / all / find) |
| `paxinos_viewer.py` | Image viewer component shared by the two display panes (search results and annotated image) |
| `paxinos_gui.py`   | tkinter GUI (result card, two-tab viewer, inline validation, plain-language error panel); shares the measurement logic with the CLI and is the PyInstaller entry point |
| `gui_theme.py`     | UI theme and widget factories (colours, fonts, cards, field rows, tooltips, icons) |
| `gui_errors.py`    | Translates exceptions into plain-language error panels and writes diagnostic logs |
| `run_gui.bat`      | Windows launcher (prefers the Python in `build_env`, falls back to system `python`) |
| `requirements.txt` | Dependencies: pymupdf, numpy, opencv-python, pillow                  |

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
│   └── Paxinos脑图谱(第五版)-示意图.pdf    # to be provided separately, not tracked
└── output/                                 # generated at runtime
```

`使用说明.md` and `使用说明.pdf` live one level above (release files) and are not tracked in this repository. No `PaxinosMeasure.exe` is shipped; build one yourself with PyInstaller using `PaxinosMeasure.spec` if needed.

`build_env/` and `dist/` are the local runtime / packaging environment and build output, excluded by `.gitignore`.
