# -*- coding: utf-8 -*-
"""图片查看器组件（PySide6）。

从旧版 tkinter ImageViewer 移植而来：以 QGraphicsView + QGraphicsScene +
QGraphicsPixmapItem 渲染整张 PIL 图像，缩放/平移只改视图变换（不重采样、
不重建 pixmap），避免旧版缩放残影与卡顿。

- 顶部标题（过长自动省略 + tooltip）与自动换行工具栏：
  上一页 / 下一页 / 缩小 / 放大 / 100% / 适应 / 定位到核团 / 下一个标签
- 画布：左键拖拽平移，滚轮垂直滚动，Shift+滚轮水平滚动，
  Ctrl+滚轮以光标位置为中心缩放，左右方向键翻页
- 翻页保持当前缩放比例；item 提供 focus 时把该点置于视图中心
- 缩放范围 0.25–8.0，步进 1.25；自动适配在 set_items/fit 时打开，
  手动缩放、拖拽、滚轮平移、focus_to 时关闭
- loader 懒加载，按 index 缓存最近 3 张 PIL 图像；loader 异常不外泄
- 全部公共 API 与 loader 均在主线程调用
"""
from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor, QFont, QGuiApplication, QIcon, QImage, QPainter, QPalette,
    QPen, QPixmap, QTransform,
)
from PySide6.QtWidgets import (
    QGraphicsEllipseItem, QGraphicsLineItem, QGraphicsPixmapItem,
    QGraphicsScene, QGraphicsView, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

# ---------------- 主题依赖 ----------------
_THEME_REQUIRED = (
    'COLOR_CANVAS_BG', 'COLOR_CARD_BG', 'COLOR_TEXT', 'COLOR_TEXT_MUTED',
    'COLOR_BORDER', 'COLOR_PRIMARY', 'make_font', 'icon_glyph', 'icon_font',
    'tooltip',
)
_THEME_SOURCE = 'qt_theme'
try:
    import qt_theme as _qt_theme
    if not all(hasattr(_qt_theme, _n) for _n in _THEME_REQUIRED):
        raise ImportError('qt_theme 缺少约定符号')
    COLOR_CANVAS_BG = _qt_theme.COLOR_CANVAS_BG
    COLOR_CARD_BG = _qt_theme.COLOR_CARD_BG
    COLOR_TEXT = _qt_theme.COLOR_TEXT
    COLOR_TEXT_MUTED = _qt_theme.COLOR_TEXT_MUTED
    COLOR_BORDER = _qt_theme.COLOR_BORDER
    COLOR_PRIMARY = _qt_theme.COLOR_PRIMARY
    make_font = _qt_theme.make_font
    icon_glyph = _qt_theme.icon_glyph
    icon_font = _qt_theme.icon_font
    tooltip = _qt_theme.tooltip
except Exception:  # qt_theme 未就绪时用契约数值兜底
    _qt_theme = None
    _THEME_SOURCE = 'fallback'
    COLOR_CANVAS_BG = '#EEF2F7'
    COLOR_CARD_BG = '#FFFFFF'
    COLOR_TEXT = '#0F172A'
    COLOR_TEXT_MUTED = '#475569'
    COLOR_BORDER = '#CBD5E1'
    COLOR_PRIMARY = '#2563EB'

    _FALLBACK_GLYPHS = {
        'search': '\uE721', 'play': '\uE768', 'folder': '\uE8B7',
        'zoom_in': '\uE8A3', 'zoom_out': '\uE71F', 'fit': '\uE9A6',
        'prev': '\uE76B', 'next': '\uE76C', 'target': '\uE7B3',
        'image': '\uE8B9', 'refresh': '\uE72C',
    }
    _FALLBACK_FONT_SIZES = {
        'body': (10, False), 'body_bold': (10, True), 'hint': (9, False),
        'subtitle': (11, True), 'section': (13, True), 'title': (16, True),
        'mono': (10, False), 'mono_bold': (10, True),
    }

    def _fallback_font(kind):
        size, bold = _FALLBACK_FONT_SIZES.get(kind, _FALLBACK_FONT_SIZES['body'])
        f = QFont('Microsoft YaHei UI')
        f.setPointSize(size)
        f.setBold(bool(bold))
        return f

    def make_font(kind):
        return _fallback_font(kind)

    def icon_glyph(name):
        return _FALLBACK_GLYPHS.get(name, '')

    def icon_font(size=None):
        f = QFont('Segoe MDL2 Assets')
        if size:
            f.setPointSize(int(size))
        return f

    def tooltip(widget, text):
        try:
            widget.setToolTip(text or '')
        except Exception:
            pass

COLOR_TEXT_DISABLED = (
    getattr(_qt_theme, 'COLOR_TEXT_DISABLED', '#94A3B8')
    if _qt_theme is not None else '#94A3B8'
)
COLOR_WARNING = (
    getattr(_qt_theme, 'COLOR_WARNING', '#D97706')
    if _qt_theme is not None else '#D97706'
)

# ---------------- 常量 ----------------
_MIN_SCALE = 0.25
# 「适应」允许缩到更小，使大页图在视口内完整显示；手动缩放仍钳在 _MIN_SCALE
_MIN_FIT_SCALE = 0.05
_MAX_SCALE = 8.0
_ZOOM_STEP = 1.25
_CACHE_SIZE = 3
_MIN_CANVAS_H = 180
_NO_IMAGE_HINT = '该项没有图片'
_FAIL_PREFIX = '该页渲染失败：'
_FAIL_TITLE_SUFFIX = '（渲染失败）'

# 标记点绘制参数（屏幕像素，随缩放换算）
_FOCUS_RADIUS = 10
_LABEL_RADIUS = 5
_LABEL_RADIUS_ACTIVE = 7

_SPACE_XS = 4
_SPACE_SM = 8
_SPACE_MD = 12
_ICON_PX = 16
_BUTTON_H = 30


def _clamp(value, low, high):
    return max(low, min(high, value))


def _field(item, name, default=None):
    """兼容 dict 与对象两种 item 形态，只读字段。"""
    if item is None:
        return default
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def _safe_font(kind):
    try:
        f = make_font(kind)
        if isinstance(f, QFont):
            return QFont(f)
        if f is not None:
            try:
                return QFont(f)
            except Exception:
                pass
    except Exception:
        pass
    return _fallback_font(kind) if '_fallback_font' in globals() else QFont()


def _glyph_font(px):
    try:
        f = icon_font(px)
        if isinstance(f, QFont):
            f = QFont(f)
            f.setPixelSize(int(px))
            return f
    except Exception:
        pass
    f = QFont('Segoe MDL2 Assets')
    f.setPixelSize(int(px))
    return f


def _pil_to_pixmap(img):
    """PIL.Image -> QPixmap；失败抛异常，由 show() 统一退化为失败占位。"""
    if img is None:
        raise ValueError('图像为空')
    if not hasattr(img, 'convert') or not hasattr(img, 'tobytes'):
        raise TypeError('不支持的图像类型: %s' % type(img).__name__)
    src = img
    if src.mode != 'RGBA':
        src = src.convert('RGBA')
    w, h = int(src.width), int(src.height)
    if w <= 0 or h <= 0:
        raise ValueError('图像尺寸无效')
    data = src.tobytes('raw', 'RGBA')
    qimg = QImage(data, w, h, w * 4, QImage.Format.Format_RGBA8888)
    if qimg.isNull():
        raise ValueError('图像转换为 QImage 失败')
    pix = QPixmap.fromImage(qimg)
    if pix.isNull():
        raise ValueError('图像转换为 QPixmap 失败')
    return pix


class _FlowBar(QWidget):
    """按可用宽度贪心换行的工具栏容器，高度随行数自适应，避免按钮横向被裁切。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._widgets = []
        self._total_h = 0
        self._in_layout = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def add_widget(self, widget):
        self._widgets.append(widget)
        widget.setParent(self)
        widget.show()
        self.relayout(force=True)

    def relayout(self, width=None, force=False):
        if self._in_layout:
            return
        w = self.width() if width is None else width
        if w <= 0:
            w = 640
        gap_x = _SPACE_XS + 2
        gap_y = _SPACE_XS
        rows = []
        row = []
        x = 0
        for widget in self._widgets:
            if widget.isHidden():
                # 隐藏控件（例如空标题）不占位
                continue
            hint = widget.sizeHint()
            min_hint = widget.minimumSizeHint()
            ww = max(hint.width(), min_hint.width())
            hh = max(hint.height(), min_hint.height())
            if row and x + ww > w:
                rows.append(row)
                row = []
                x = 0
            row.append((widget, x, ww, hh))
            x += ww + gap_x
        if row:
            rows.append(row)
        y = 0
        for r in rows:
            rh = max(cell[3] for cell in r)
            for widget, cx, ww, hh in r:
                widget.setGeometry(cx, y + (rh - hh) // 2, ww, hh)
            y += rh + gap_y
        total = max(0, y - gap_y)
        if total != self._total_h or self.minimumHeight() != total or force:
            self._in_layout = True
            try:
                self._total_h = total
                self.setFixedHeight(total)
            finally:
                self._in_layout = False

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.relayout(event.size().width())

    def sizeHint(self):
        return QSize(320, max(self._total_h, _BUTTON_H))

    def minimumSizeHint(self):
        mw = 0
        for widget in self._widgets:
            if widget.isHidden():
                continue
            mw = max(mw, widget.minimumSizeHint().width())
        return QSize(mw, self._total_h)


class _GraphicsView(QGraphicsView):
    """把滚轮/拖拽/方向键事件转交 ImageViewerQt，并报告视口尺寸变化。"""

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self._owner = owner
        self._drag_pos = None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        owner = self._owner
        if owner is not None and getattr(owner, '_ui_ready', False):
            owner._on_view_resized()

    def mousePressEvent(self, event):
        owner = self._owner
        if (event.button() == Qt.MouseButton.LeftButton and owner is not None
                and owner._index >= 0 and owner._pil is not None):
            self._drag_pos = event.position().toPoint()
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None:
            pos = event.position().toPoint()
            dx = pos.x() - self._drag_pos.x()
            dy = pos.y() - self._drag_pos.y()
            self._drag_pos = pos
            if dx or dy:
                self._owner._pan_by(dx, dy)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag_pos is not None:
            self._drag_pos = None
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        owner = self._owner
        if owner is None or owner._index < 0 or owner._pil is None:
            event.accept()
            return
        mods = event.modifiers()
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.angleDelta().x()
        if mods & Qt.KeyboardModifier.ControlModifier:
            pos = event.position()
            owner._on_ctrl_wheel(delta, pos.x(), pos.y())
        elif mods & Qt.KeyboardModifier.ShiftModifier:
            owner._on_shift_wheel(delta)
        else:
            owner._on_wheel(delta)
        event.accept()

    def keyPressEvent(self, event):
        owner = self._owner
        key = event.key()
        if owner is not None and key == Qt.Key.Key_Left:
            owner._step(-1)
            event.accept()
            return
        if owner is not None and key == Qt.Key.Key_Right:
            owner._step(1)
            event.accept()
            return
        super().keyPressEvent(event)


class ImageViewerQt(QWidget):
    """带标题与自动换行工具栏的图片查看器。"""

    def __init__(self, parent=None, empty_hint='无图片', on_index_change=None,
                 initial_scale=None):
        super().__init__(parent)
        self._empty_hint = empty_hint
        self._on_index_change = on_index_change
        # 可选初始聚焦缩放：None 时沿用整页 fit；给定值时首次显示取
        # max(整页 fit, initial_scale) 并以 item.focus 居中（翻页保持该缩放）
        try:
            self._initial_scale = (None if initial_scale is None
                                   else float(initial_scale))
        except (TypeError, ValueError):
            self._initial_scale = None

        self._items = []
        self._index = -1
        self._pil = None
        self._pixmap = None
        self._scale = 1.0
        self._center = None
        self._focus_point = None
        self._label_points = []
        self._label_cursor = -1
        self._auto_fit = False
        self._refit_pending = False
        self._placeholder = None
        self._render_failed = False
        self._title_full = ''
        self._loader_cache = OrderedDict()
        self._marker_items = []
        self._applying_view = False
        self._resize_scheduled = False
        self._icon_cache = {}
        self._ui_ready = False

        self._build_ui()
        self._ui_ready = True
        self._render()
        self._update_toolbar()

    # ---------------- 界面构建 ----------------
    def _build_ui(self):
        self.setAutoFillBackground(True)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Window, QColor(COLOR_CARD_BG))
        self.setPalette(pal)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(_SPACE_MD, _SPACE_MD, _SPACE_MD, _SPACE_MD)
        outer.setSpacing(_SPACE_SM)

        # 标题行：过长省略 + tooltip
        self._title_label = QLabel(self)
        self._title_label.setFont(_safe_font('section'))
        self._title_label.setStyleSheet(
            'color: %s; background: transparent;' % COLOR_TEXT)
        self._title_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                        QSizePolicy.Policy.Fixed)
        self._title_label.setMinimumWidth(0)
        self._title_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.NoTextInteraction)
        self._title_label.installEventFilter(self)
        self._title_label.hide()
        outer.addWidget(self._title_label)

        # 自动换行工具栏
        self._bar = _FlowBar(self)
        outer.addWidget(self._bar)

        self._prev_btn = self._make_button('上一页', 'prev',
                                           lambda _c=False: self._step(-1))
        self._next_btn = self._make_button('下一页', 'next',
                                           lambda _c=False: self._step(1))
        self._count_label = QLabel('0 / 0', self)
        self._count_label.setFont(_safe_font('hint'))
        self._count_label.setStyleSheet(
            'color: %s; background: transparent;' % COLOR_TEXT_MUTED)
        self._count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._count_label.setMinimumWidth(48)

        self._zoom_out_btn = self._make_button('缩小', 'zoom_out',
                                               lambda _c=False: self._zoom_out())
        self._zoom_in_btn = self._make_button('放大', 'zoom_in',
                                              lambda _c=False: self._zoom_in())
        self._zoom_label = QLabel('100%', self)
        self._zoom_label.setFont(_safe_font('hint'))
        self._zoom_label.setStyleSheet(
            'color: %s; background: transparent;' % COLOR_TEXT_MUTED)
        self._zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._zoom_label.setMinimumWidth(44)

        self._one_btn = self._make_button('100%', '', self._zoom_one)
        self._fit_btn = self._make_button('适应', 'fit', self.fit)
        self._focus_btn = self._make_button('定位到核团', 'target',
                                            self._on_focus_item)
        self._label_btn = self._make_button('下一个标签', 'search',
                                            self._on_next_label)

        for widget in (self._prev_btn, self._next_btn, self._count_label,
                       self._zoom_out_btn, self._zoom_in_btn, self._zoom_label,
                       self._one_btn, self._fit_btn, self._focus_btn,
                       self._label_btn):
            self._bar.add_widget(widget)

        # 画布：QGraphicsView 只做视图变换，不重采样/不重建 pixmap
        self._view = _GraphicsView(self, self)
        self._view.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._view.setMinimumHeight(_MIN_CANVAS_H)
        self._view.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform)
        self._view.setBackgroundBrush(QColor(COLOR_CANVAS_BG))
        self._view.setStyleSheet(
            'QGraphicsView { border: 1px solid %s; background-color: %s; }'
            % (COLOR_BORDER, COLOR_CANVAS_BG))
        self._view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._view.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._view.setTransformationAnchor(
            QGraphicsView.ViewportAnchor.NoAnchor)
        self._view.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        vpal = self._view.viewport().palette()
        vpal.setColor(QPalette.ColorRole.Base, QColor(COLOR_CANVAS_BG))
        self._view.viewport().setPalette(vpal)
        self._view.viewport().setAutoFillBackground(True)

        self._scene = QGraphicsScene(self)
        self._pixmap_item = QGraphicsPixmapItem()
        self._pixmap_item.setTransformationMode(
            Qt.TransformationMode.SmoothTransformation)
        self._scene.addItem(self._pixmap_item)
        self._view.setScene(self._scene)

        self._empty_label = QLabel(self._view.viewport())
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setWordWrap(True)
        self._empty_label.setFont(_safe_font('body'))
        self._empty_label.setStyleSheet(
            'color: %s; background: transparent;' % COLOR_TEXT_MUTED)
        self._empty_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._empty_label.hide()

        self._view.horizontalScrollBar().valueChanged.connect(
            self._on_scrollbar_changed)
        self._view.verticalScrollBar().valueChanged.connect(
            self._on_scrollbar_changed)

        outer.addWidget(self._view, 1)

    def _make_button(self, text, glyph_name, slot):
        btn = QPushButton(text, self)
        btn.setAutoDefault(False)
        btn.setDefault(False)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFixedHeight(_BUTTON_H)
        if glyph_name:
            icon = self._glyph_icon(glyph_name)
            if not icon.isNull():
                btn.setIcon(icon)
                btn.setIconSize(QSize(_ICON_PX, _ICON_PX))
        btn.clicked.connect(slot)
        return btn

    def _glyph_icon(self, name):
        cached = self._icon_cache.get(name)
        if cached is not None:
            return cached
        ch = ''
        try:
            ch = icon_glyph(name) or ''
        except Exception:
            ch = ''
        if not ch:
            try:
                ch = _FALLBACK_GLYPHS.get(name, '')
            except Exception:
                ch = ''
        icon = QIcon()
        if ch:
            try:
                icon.addPixmap(self._render_glyph(ch, COLOR_PRIMARY),
                               QIcon.Mode.Normal, QIcon.State.Off)
                icon.addPixmap(self._render_glyph(ch, COLOR_TEXT_DISABLED),
                               QIcon.Mode.Disabled, QIcon.State.Off)
            except Exception:
                icon = QIcon()
        self._icon_cache[name] = icon
        return icon

    @staticmethod
    def _render_glyph(ch, color):
        size = _ICON_PX
        try:
            screen = QGuiApplication.primaryScreen()
            dpr = float(screen.devicePixelRatio()) if screen is not None else 1.0
        except Exception:
            dpr = 1.0
        if dpr <= 0:
            dpr = 1.0
        pm = QPixmap(int(size * dpr), int(size * dpr))
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(dpr)
        painter = QPainter(pm)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setFont(_glyph_font(14))
            painter.setPen(QPen(QColor(color)))
            painter.drawText(QRectF(0, 0, size, size),
                             Qt.AlignmentFlag.AlignCenter, ch)
        finally:
            painter.end()
        return pm

    # ---------------- 公共接口 ----------------
    @property
    def index(self) -> int:
        return self._index

    @property
    def count(self) -> int:
        return len(self._items)

    def set_items(self, items, start=0) -> None:
        self._reset()
        self._items = list(items or [])
        if not self._items:
            self._render()
            self._update_toolbar()
            return
        self._refit_pending = True
        self._auto_fit = True
        try:
            start = int(start)
        except Exception:
            start = 0
        if start < 0:
            start = 0
        elif start >= len(self._items):
            start = len(self._items) - 1
        self.show(start)

    def show(self, index) -> None:
        if not self._items:
            self.clear()
            return
        try:
            index = int(index)
        except Exception:
            index = 0
        index = int(_clamp(index, 0, len(self._items) - 1))
        # 同一 index 重复 show 不触发回调是有意为之：契约是翻页时回调
        changed = index != self._index
        item = self._items[index]

        pil, error, cacheable = self._resolve_image(index, item)

        new_scale = self._scale
        new_center = self._center
        new_refit_pending = self._refit_pending
        new_focus = None
        if pil is not None:
            fit_applied = False
            if new_refit_pending:
                fs = self._fit_scale(pil)
                if fs is not None:
                    initial = self._initial_scale
                    if initial is not None:
                        # 聚焦型初始视图：取 max(整页 fit, 初始缩放)，不进入整页自动适配
                        new_scale = _clamp(max(fs, initial),
                                           _MIN_SCALE, _MAX_SCALE)
                        self._auto_fit = False
                    else:
                        new_scale = fs
                        fit_applied = True
                    new_refit_pending = False
            new_scale = _clamp(
                new_scale,
                _MIN_FIT_SCALE if fit_applied else _MIN_SCALE,
                _MAX_SCALE)
            focus = _field(item, 'focus')
            if focus is not None:
                try:
                    new_focus = (float(focus[0]), float(focus[1]))
                    new_center = new_focus
                except Exception:
                    new_focus = None
            if new_focus is None:
                if new_center is None:
                    new_center = (pil.width / 2.0, pil.height / 2.0)
                else:
                    new_center = (
                        _clamp(float(new_center[0]), 0.0, float(pil.width)),
                        _clamp(float(new_center[1]), 0.0, float(pil.height)),
                    )

        if pil is not None:
            placeholder = None
        elif error is not None:
            placeholder = _FAIL_PREFIX + error
        else:
            placeholder = _NO_IMAGE_HINT

        self._index = index
        self._pil = pil
        self._placeholder = placeholder
        self._render_failed = error is not None
        self._scale = new_scale
        self._center = new_center
        self._refit_pending = new_refit_pending
        self._focus_point = new_focus
        self._label_points = list(_field(item, 'label_points') or [])
        self._label_cursor = -1
        try:
            self._render()
        except Exception as exc:
            # 图像本身无法渲染时同样退化为失败占位，保持状态自洽
            self._pil = None
            self._render_failed = True
            self._placeholder = _FAIL_PREFIX + self._error_summary(exc)
            self._render()
        else:
            if cacheable and pil is not None:
                self._cache_put(index, pil)
        self._update_toolbar()
        if changed and self._on_index_change is not None:
            self._on_index_change(index, item)

    def clear(self) -> None:
        self._reset()
        self._render()
        self._update_toolbar()

    def focus_to(self, x_px, y_px) -> None:
        if self._index < 0 or self._pil is None:
            return
        try:
            x = float(x_px)
            y = float(y_px)
        except Exception:
            return
        self._auto_fit = False
        self._center = (x, y)
        self._focus_point = self._center
        self._apply_view()
        self._update_markers()

    def fit(self) -> None:
        if self._index < 0 or self._pil is None:
            return
        self._apply_fit()

    # ---------------- 内部状态 ----------------
    def _reset(self):
        self._items = []
        self._index = -1
        self._pil = None
        self._pixmap = None
        self._scale = 1.0
        self._center = None
        self._focus_point = None
        self._label_points = []
        self._label_cursor = -1
        self._auto_fit = False
        self._refit_pending = False
        self._placeholder = None
        self._render_failed = False
        self._loader_cache.clear()
        self._clear_markers()
        try:
            self._pixmap_item.setPixmap(QPixmap())
            self._scene.setSceneRect(QRectF())
        except Exception:
            pass
        self._set_title('')

    def _resolve_image(self, index, item):
        """解析图像，返回 (pil, error, cacheable)；loader 异常不得向外传播。"""
        img = _field(item, 'image')
        if img is not None:
            return img, None, False
        loader = _field(item, 'loader')
        if loader is None:
            return None, None, False
        if index in self._loader_cache:
            img = self._loader_cache.pop(index)
            self._loader_cache[index] = img
            return img, None, False
        try:
            img = loader()
        except Exception as exc:
            return None, self._error_summary(exc), False
        if img is None:
            # 契约：loader 返回 None 视为「该项没有图片」，不算渲染失败
            return None, None, False
        return img, None, True

    @staticmethod
    def _error_summary(exc):
        msg = str(exc).strip()
        return msg or type(exc).__name__

    def _cache_put(self, index, img):
        self._loader_cache.pop(index, None)
        self._loader_cache[index] = img
        while len(self._loader_cache) > _CACHE_SIZE:
            self._loader_cache.popitem(last=False)

    def _step(self, delta):
        if not self._items:
            return
        self.show(self._index + delta)

    def _apply_fit(self):
        if self._index < 0 or self._pil is None:
            return
        # 聚焦型初始视图（如查找结果）的「适应」只在点击当下生效，不保持
        # 自动适配：之后的布局 resize（测量时提示文字/结果卡/页签变化）
        # 不得把用户当前缩放重置回整页 fit。
        self._auto_fit = self._initial_scale is None
        fs = self._fit_scale(self._pil)
        self._refit_pending = fs is None and self._initial_scale is None
        if fs is not None:
            self._scale = fs
            item = self._items[self._index]
            focus = _field(item, 'focus')
            focus_ok = False
            if focus is not None:
                try:
                    fx, fy = float(focus[0]), float(focus[1])
                    self._center = (fx, fy)
                    self._focus_point = (fx, fy)
                    focus_ok = True
                except Exception:
                    focus_ok = False
            if not focus_ok:
                self._center = (self._pil.width / 2.0, self._pil.height / 2.0)
                self._focus_point = None
        self._apply_view()
        self._update_markers()
        self._update_toolbar()

    def _fit_scale(self, pil):
        cw, ch = self._canvas_size()
        if cw <= 1 or ch <= 1 or pil.width <= 0 or pil.height <= 0:
            return None
        return _clamp(min(cw / float(pil.width), ch / float(pil.height)),
                      _MIN_FIT_SCALE, _MAX_SCALE)

    def _zoom_in(self):
        self._zoom_at(self._scale * _ZOOM_STEP)

    def _zoom_out(self):
        self._zoom_at(self._scale / _ZOOM_STEP)

    def _zoom_one(self):
        self._zoom_at(1.0)

    def _zoom_at(self, new_scale, view_x=None, view_y=None):
        if self._index < 0 or self._pil is None or self._center is None:
            return
        cw, ch = self._canvas_size()
        if cw <= 1 or ch <= 1:
            return
        new_scale = _clamp(float(new_scale), _MIN_SCALE, _MAX_SCALE)
        self._auto_fit = False
        self._refit_pending = False
        if abs(new_scale - self._scale) < 1e-12:
            self._update_toolbar()
            return
        if view_x is None:
            view_x = cw / 2.0
        if view_y is None:
            view_y = ch / 2.0
        cx, cy = self._center
        old_scale = self._scale
        px = cx + (view_x - cw / 2.0) / old_scale
        py = cy + (view_y - ch / 2.0) / old_scale
        self._scale = new_scale
        self._center = (
            px - (view_x - cw / 2.0) / new_scale,
            py - (view_y - ch / 2.0) / new_scale,
        )
        self._apply_view()
        self._update_markers()
        self._update_toolbar()

    def _on_focus_item(self):
        if self._index < 0:
            return
        focus = _field(self._items[self._index], 'focus')
        if focus is None:
            return
        try:
            x, y = float(focus[0]), float(focus[1])
        except Exception:
            return
        self.focus_to(x, y)

    def _on_next_label(self):
        if self._index < 0:
            return
        points = _field(self._items[self._index], 'label_points') or []
        if len(points) < 2:
            return
        self._label_cursor = (self._label_cursor + 1) % len(points)
        pt = points[self._label_cursor]
        try:
            x, y = float(pt[0]), float(pt[1])
        except Exception:
            return
        self.focus_to(x, y)

    def _pan_by(self, dx, dy):
        if self._index < 0 or self._pil is None or self._center is None:
            return
        if dx == 0 and dy == 0:
            return
        s = self._scale
        if s <= 0:
            return
        self._auto_fit = False
        cx, cy = self._center
        self._center = (cx - dx / s, cy - dy / s)
        self._apply_view()

    def _scroll_center(self, d_img_x, d_img_y):
        if self._index < 0 or self._pil is None or self._center is None:
            return
        if d_img_x == 0 and d_img_y == 0:
            return
        self._auto_fit = False
        cx, cy = self._center
        self._center = (cx + d_img_x, cy + d_img_y)
        self._apply_view()

    def _on_ctrl_wheel(self, delta, x, y):
        if self._index < 0 or self._pil is None:
            return
        if delta > 0:
            new_scale = self._scale * _ZOOM_STEP
        elif delta < 0:
            new_scale = self._scale / _ZOOM_STEP
        else:
            return
        self._zoom_at(new_scale, x, y)

    def _on_wheel(self, delta):
        if self._index < 0 or self._pil is None or self._center is None:
            return
        if not delta:
            return
        cw, ch = self._canvas_size()
        if cw <= 1 or ch <= 1:
            return
        # 滚轮一格约滚动 30% 视口高度（与旧版 3 units 行为接近）
        shift_px = (delta / 120.0) * 3.0 * 0.1 * ch
        self._scroll_center(0.0, -shift_px / self._scale)

    def _on_shift_wheel(self, delta):
        if self._index < 0 or self._pil is None or self._center is None:
            return
        if not delta:
            return
        cw, ch = self._canvas_size()
        if cw <= 1 or ch <= 1:
            return
        shift_px = (delta / 120.0) * 3.0 * 0.1 * cw
        self._scroll_center(-shift_px / self._scale, 0.0)

    def _on_scrollbar_changed(self, _value):
        if self._applying_view:
            return
        if self._index < 0 or self._pil is None:
            return
        vw = self._view.viewport().width()
        vh = self._view.viewport().height()
        if vw <= 1 or vh <= 1:
            return
        try:
            p = self._view.mapToScene(self._view.viewport().rect().center())
            self._center = (float(p.x()), float(p.y()))
        except Exception:
            pass

    # ---------------- 渲染 ----------------
    def _canvas_size(self):
        try:
            return (self._view.viewport().width(),
                    self._view.viewport().height())
        except Exception:
            return (0, 0)

    def _clear_markers(self):
        try:
            for item in self._marker_items:
                try:
                    self._scene.removeItem(item)
                except Exception:
                    pass
        finally:
            self._marker_items = []

    def _render(self):
        if self._index < 0 or self._pil is None:
            self._clear_markers()
            try:
                self._pixmap_item.setPixmap(QPixmap())
                self._scene.setSceneRect(QRectF())
                self._view.setTransform(QTransform())
            except Exception:
                pass
            self._pixmap = None
            self._show_empty_state()
            return
        self._hide_empty_state()
        pix = _pil_to_pixmap(self._pil)
        # 保留 QPixmap 引用，避免被 GC 后在视图中失效
        self._pixmap = pix
        self._pixmap_item.setPixmap(pix)
        w, h = int(self._pil.width), int(self._pil.height)
        self._scene.setSceneRect(QRectF(0, 0, w, h))
        self._apply_view()
        self._update_markers()

    def _apply_view(self):
        """只改视图变换与场景范围，实现缩放/平移而不重采样。"""
        if self._pil is None or self._center is None:
            return
        vw, vh = self._canvas_size()
        if vw <= 1 or vh <= 1:
            return
        s = max(1e-9, float(self._scale))
        cx, cy = float(self._center[0]), float(self._center[1])
        w, h = float(self._pil.width), float(self._pil.height)
        half_w = vw / (2.0 * s)
        half_h = vh / (2.0 * s)
        left = min(0.0, cx - half_w)
        top = min(0.0, cy - half_h)
        right = max(w, cx + half_w)
        bottom = max(h, cy + half_h)
        self._applying_view = True
        try:
            self._view.setTransform(QTransform.fromScale(s, s))
            self._view.setSceneRect(QRectF(left, top, right - left, bottom - top))
            self._view.centerOn(QPointF(cx, cy))
        finally:
            self._applying_view = False

    def _update_markers(self):
        """绘制焦点十字与标签点（场景坐标随缩放换算，描边为屏幕像素宽度）。"""
        self._clear_markers()
        if self._pil is None or self._scale <= 0:
            return
        s = self._scale
        if self._focus_point is not None:
            try:
                fx, fy = float(self._focus_point[0]), float(self._focus_point[1])
                r = _FOCUS_RADIUS / s
                pen = QPen(QColor(COLOR_PRIMARY))
                pen.setCosmetic(True)
                pen.setWidthF(2.0)
                line_h = QGraphicsLineItem(fx - r, fy, fx + r, fy)
                line_h.setPen(pen)
                line_h.setZValue(10)
                self._scene.addItem(line_h)
                self._marker_items.append(line_h)
                line_v = QGraphicsLineItem(fx, fy - r, fx, fy + r)
                line_v.setPen(pen)
                line_v.setZValue(10)
                self._scene.addItem(line_v)
                self._marker_items.append(line_v)
            except Exception:
                pass
        for i, pt in enumerate(self._label_points):
            try:
                x = float(pt[0])
                y = float(pt[1])
            except Exception:
                continue
            if i == self._label_cursor:
                r = _LABEL_RADIUS_ACTIVE / s
                pen = QPen(QColor(COLOR_WARNING))
                pen.setWidthF(3.0)
            else:
                r = _LABEL_RADIUS / s
                pen = QPen(QColor(COLOR_PRIMARY))
                pen.setWidthF(2.0)
            pen.setCosmetic(True)
            ell = QGraphicsEllipseItem(x - r, y - r, 2.0 * r, 2.0 * r)
            ell.setPen(pen)
            ell.setBrush(Qt.BrushStyle.NoBrush)
            ell.setZValue(11)
            self._scene.addItem(ell)
            self._marker_items.append(ell)

    def _show_empty_state(self):
        text = self._placeholder if self._placeholder is not None else self._empty_hint
        self._empty_label.setText(text or '')
        try:
            self._empty_label.setGeometry(self._view.viewport().rect())
            self._empty_label.show()
            self._empty_label.raise_()
        except Exception:
            pass

    def _hide_empty_state(self):
        try:
            self._empty_label.hide()
        except Exception:
            pass

    def _set_title(self, title):
        title = title or ''
        if title == self._title_full:
            return
        self._title_full = title
        if not title:
            self._title_label.setText('')
            try:
                self._title_label.setToolTip('')
            except Exception:
                pass
            self._title_label.hide()
            return
        self._title_label.show()
        self._apply_title_ellipsis()
        try:
            tooltip(self._title_label, title)
        except Exception:
            try:
                self._title_label.setToolTip(title)
            except Exception:
                pass

    def _apply_title_ellipsis(self):
        text = self._title_full
        if not text:
            return
        try:
            avail = self._title_label.width()
        except Exception:
            return
        if avail <= _SPACE_XS:
            shown = text if len(text) <= 40 else text[:40] + '…'
        else:
            try:
                fm = self._title_label.fontMetrics()
                shown = fm.elidedText(text, Qt.TextElideMode.ElideRight, avail)
            except Exception:
                shown = text if len(text) <= 40 else text[:40] + '…'
        if self._title_label.text() != shown:
            self._title_label.setText(shown)

    def _update_toolbar(self):
        n = len(self._items)
        item = self._items[self._index] if 0 <= self._index < n else None
        changed = False

        count_text = f'{self._index + 1} / {n}' if item is not None else '0 / 0'
        if self._count_label.text() != count_text:
            self._count_label.setText(count_text)
            changed = True

        zoom_text = f'{int(round(self._scale * 100))}%'
        if self._zoom_label.text() != zoom_text:
            self._zoom_label.setText(zoom_text)
            changed = True

        title = str(_field(item, 'title') or '') if item is not None else ''
        if item is not None and self._render_failed:
            title += _FAIL_TITLE_SUFFIX
        self._set_title(title)

        has_img = item is not None and self._pil is not None
        self._prev_btn.setEnabled(self._index > 0)
        self._next_btn.setEnabled(0 <= self._index < n - 1)
        for btn in (self._zoom_out_btn, self._zoom_in_btn, self._fit_btn,
                    self._one_btn):
            btn.setEnabled(has_img)
        focus = _field(item, 'focus') if item is not None else None
        label_points = (_field(item, 'label_points') or []) if item is not None else []
        self._focus_btn.setEnabled(has_img and focus is not None)
        self._label_btn.setEnabled(has_img and len(label_points) >= 2)

        if changed:
            self._bar.relayout()

    # ---------------- 事件 / 尺寸 ----------------
    def _on_view_resized(self):
        try:
            if not self._empty_label.isHidden():
                self._empty_label.setGeometry(self._view.viewport().rect())
        except Exception:
            pass
        if not self._ui_ready or self._resize_scheduled:
            return
        self._resize_scheduled = True
        QTimer.singleShot(0, self._flush_resize)

    def _flush_resize(self):
        self._resize_scheduled = False
        if not self._ui_ready or self._items is None:
            return
        if self._index < 0 or self._pil is None:
            return
        if self._initial_scale is not None:
            # 聚焦型初始视图：仅首次布局就绪时套用 max(整页 fit, 初始缩放)；
            # 之后的布局变化（测量、页签切换等）只重算视图，不改缩放
            if self._refit_pending:
                fs = self._fit_scale(self._pil)
                if fs is not None:
                    self._scale = _clamp(max(fs, self._initial_scale),
                                         _MIN_SCALE, _MAX_SCALE)
                    self._refit_pending = False
                    self._auto_fit = False
                    self._apply_view()
                    self._update_markers()
                    self._update_toolbar()
                    return
            self._apply_view()
            return
        if self._auto_fit or self._refit_pending:
            self._apply_fit()
        else:
            self._apply_view()

    def eventFilter(self, obj, event):
        if obj is getattr(self, '_title_label', None):
            if event.type() == QEvent.Type.Resize:
                try:
                    self._apply_title_ellipsis()
                except Exception:
                    pass
        return super().eventFilter(obj, event)
