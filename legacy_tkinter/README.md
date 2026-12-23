# legacy_tkinter：已归档的 tkinter 界面层

本目录保存 0.9.0 早期使用 **tkinter** 实现的界面层及其启动、打包配置，仅作历史留档与行为参考。

| 文件 | 作用 |
| --- | --- |
| `paxinos_gui.py` | 旧 tkinter 主界面 |
| `paxinos_viewer.py` | 旧 tkinter 图片查看器 |
| `gui_theme.py` | 旧界面主题与控件工厂 |
| `gui_errors.py` | 旧错误面板与诊断日志 |
| `run_gui.bat` | 旧版启动脚本 |
| `PaxinosMeasure.spec` | 旧版 PyInstaller 打包配置（入口 `paxinos_gui.py`） |

## 状态

- **不再维护、不再运行、不再打包。**
- 当前界面已改用 **PySide6（Qt）**，源码位于仓库根的 `paxinos_gui_qt.py`、`qt_theme.py`、`qt_errors.py`、`qt_result_card.py`、`paxinos_viewer_qt.py`，启动脚本为 `run_gui_qt.bat`。
- 本目录中的 `PaxinosMeasure-tkinter_gui_0.9.0.exe` 是这套 tkinter 0.9.0 的打包产物，已改名留档（已被 `.gitignore` 排除，不随仓库分发）。

## 为什么归档

- 旧实现存在缩放重影问题，现已由 Qt 版替代。
- 保留旧实现以便对照历史行为（包括未修好的缩放残影处理方式）。

## 不能直接运行

归档后本目录的 `.py` 不能直接启动：业务模块（`atlas_core.py`、`atlas_nucleus.py`、`atlas_search.py`、`paxinos_auto.py`）仍在仓库根，且旧脚本按原布局查找资源与模块。如需临时复核旧版，可自行把仓库根加入 `sys.path`，或把相关文件拷回仓库根后再运行；仅建议作参考，不用于正常分发。
