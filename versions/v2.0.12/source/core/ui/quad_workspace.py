"""TASK-02.7.6B.VIS-02 (+ GUI-LAYOUT-01) – four view panes inside the main window.

Layouts
-------
``1+3`` (default)  one large main view on the left, the other three stacked in a column on
                   the right; a click into a small view moves it to the large place (the
                   previous main view takes its place in the column).
``2x2``            the original four equal quarters.

A pane can be maximised (the other three are hidden, not destroyed) and the layout restored
with the previous proportions. The panes are positioned by geometry only – they are never
re-parented, so OpenGL / matplotlib views keep their contexts when views are swapped. The
two divider handles can be dragged. GUI only.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

PANE_ORDER = ('slice3d', 'uv', 'xy', 'machine')     # 2x2: top-left, top-right, bottom-left, -right
LAYOUT_FOCUS = '1+3'
LAYOUT_GRID = '2x2'
LAYOUTS = (LAYOUT_FOCUS, LAYOUT_GRID)
LAYOUT_TITLES = {LAYOUT_FOCUS: '1 + 3 (nagy fő nézet)', LAYOUT_GRID: '2 × 2'}
HANDLE_PX = 5
FOCUS_RATIO = 0.72          # main view share of the width in 1+3
MIN_PANE_PX = 60


class ViewPane(QFrame):
    """A titled container with a maximise / restore button."""

    maximize_requested = Signal(str)
    promote_requested = Signal(str)

    def __init__(self, name, title, parent=None):
        super().__init__(parent)
        self.name = name
        self.setObjectName(f'pane_{name}')
        self.setFrameShape(QFrame.StyledPanel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(1)
        header = QHBoxLayout()
        header.setContentsMargins(4, 0, 0, 0)
        self.title = QLabel(title)
        self.title.setObjectName(f'pane_title_{name}')
        self.title.setStyleSheet('font-weight: bold;')
        header.addWidget(self.title, 1)
        self.max_button = QToolButton()
        self.max_button.setObjectName(f'pane_max_{name}')
        self.max_button.setText('⤢')
        self.max_button.setToolTip('Nézet maximalizálása / elrendezés visszaállítása')
        self.max_button.clicked.connect(lambda: self.maximize_requested.emit(self.name))
        header.addWidget(self.max_button)
        layout.addLayout(header)
        self.content = None
        self.small = False                   # True while shown in the 1+3 side column

    def set_content(self, widget):
        """Put ``widget`` into the pane (replacing the previous content in place)."""
        layout = self.layout()
        if self.content is not None:
            self.content.removeEventFilter(_CLICK)
            layout.replaceWidget(self.content, widget)
            self.content.setParent(None)
        else:
            layout.addWidget(widget, 1)
        widget.setParent(self)
        widget.show()
        widget.installEventFilter(_CLICK)
        self.content = widget
        return widget

    def set_small(self, small):
        self.small = bool(small)
        self.setToolTip('Kattints a nézetre: a nagy helyre kerül' if self.small else '')
        self.setCursor(Qt.PointingHandCursor if self.small else Qt.ArrowCursor)
        if self.content is not None:
            self.content.setCursor(Qt.PointingHandCursor if self.small else Qt.ArrowCursor)

    def mousePressEvent(self, event):
        if self.small and event.button() == Qt.LeftButton:
            self.promote_requested.emit(self.name)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.position().y() <= self.title.geometry().bottom() + 2:
            self.maximize_requested.emit(self.name)
        else:
            super().mouseDoubleClickEvent(event)


class _ClickToPromote(QObject):
    """A left click inside the CONTENT of a small pane promotes the pane (the click is
    consumed, so a small 3D view is not rotated by it)."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            pane = obj.parentWidget()
            if isinstance(pane, ViewPane) and pane.small:
                pane.promote_requested.emit(pane.name)
                return True
        return False


_CLICK = _ClickToPromote()


class _Handle(QFrame):
    """Draggable divider; reports the new position (board coordinates)."""

    def __init__(self, orientation, callback, parent):
        super().__init__(parent)
        self.orientation = orientation
        self.callback = callback
        self.setObjectName('quad_handle_' + ('v' if orientation == Qt.Vertical else 'h'))
        self.setCursor(Qt.SplitHCursor if orientation == Qt.Vertical else Qt.SplitVCursor)
        self.setStyleSheet('background: palette(mid);')

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            p = self.mapToParent(event.position().toPoint())
            self.callback(p.x() if self.orientation == Qt.Vertical else p.y())


class _Ratios:
    """``sizes()`` / ``setSizes()`` view of one divider (QSplitter-like API kept for the
    existing callers and tests)."""

    def __init__(self, ws, key):
        self.ws, self.key = ws, key

    def sizes(self):
        total = self.ws._span(self.key)
        a = int(round(total * self.ws.ratios[self.ws.mode][self.key]))
        return [a, total - a]

    def setSizes(self, sizes):
        s = [max(0, int(v)) for v in sizes]
        if len(s) == 2 and sum(s) > 0:
            self.ws.ratios[self.ws.mode][self.key] = s[0] / sum(s)
            self.ws._relayout()


class QuadWorkspace(QWidget):
    maximized_changed = Signal(object)      # pane name or None
    main_changed = Signal(str)
    layout_changed = Signal(str)

    def __init__(self, titles, parent=None, mode=LAYOUT_FOCUS, main=PANE_ORDER[0]):
        super().__init__(parent)
        self.setObjectName('quad_workspace')
        if mode not in LAYOUTS or main not in PANE_ORDER:
            raise ValueError((mode, main))
        self.mode, self.main = mode, main
        self.ratios = {LAYOUT_FOCUS: {'x': FOCUS_RATIO, 'y': 0.5},
                       LAYOUT_GRID: {'x': 0.5, 'y': 0.5}}
        self.panes = {}
        for name in PANE_ORDER:
            pane = ViewPane(name, titles[name], self)
            pane.maximize_requested.connect(self.toggle_maximize)
            pane.promote_requested.connect(self.set_main)
            self.panes[name] = pane
        self.handle_x = _Handle(Qt.Vertical, self._drag_x, self)
        self.handle_y = _Handle(Qt.Horizontal, self._drag_y, self)
        self.rows = _Ratios(self, 'x')           # main/side (1+3) or left/right (2x2)
        self.cols = _Ratios(self, 'y')           # top/bottom (2x2)
        self.maximized = None
        self._saved = None
        self.setMinimumSize(2 * MIN_PANE_PX, 2 * MIN_PANE_PX)
        self._relayout()

    # -- geometry --------------------------------------------------------------------
    def _span(self, key):
        return max(self.width() if key == 'x' else self.height(), 1)

    def side_order(self):
        return [n for n in PANE_ORDER if n != self.main]

    def _relayout(self):
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        for n, p in self.panes.items():
            p.set_small(self.mode == LAYOUT_FOCUS and self.maximized is None and n != self.main)
        if self.maximized is not None:
            for n, p in self.panes.items():
                p.setVisible(n == self.maximized)
            self.panes[self.maximized].setGeometry(0, 0, w, h)
            self.handle_x.hide()
            self.handle_y.hide()
            return
        r = self.ratios[self.mode]
        hp = HANDLE_PX
        x = int(round((w - hp) * r['x']))
        x = min(max(x, MIN_PANE_PX), max(MIN_PANE_PX, w - hp - MIN_PANE_PX))
        for p in self.panes.values():
            p.setVisible(True)
        self.handle_x.setGeometry(x, 0, hp, h)
        self.handle_x.show()
        if self.mode == LAYOUT_FOCUS:
            self.handle_y.hide()
            self.panes[self.main].setGeometry(0, 0, x, h)
            side = self.side_order()
            sx, sw = x + hp, w - x - hp
            gap = 2
            ph = (h - gap * (len(side) - 1)) / len(side)
            for i, n in enumerate(side):
                y0 = int(round(i * (ph + gap)))
                y1 = int(round(i * (ph + gap) + ph))
                self.panes[n].setGeometry(sx, y0, sw, max(1, y1 - y0))
        else:
            y = int(round((h - hp) * r['y']))
            y = min(max(y, MIN_PANE_PX), max(MIN_PANE_PX, h - hp - MIN_PANE_PX))
            self.handle_y.setGeometry(0, y, w, hp)
            self.handle_y.show()
            boxes = ((0, 0, x, y), (x + hp, 0, w - x - hp, y),
                     (0, y + hp, x, h - y - hp), (x + hp, y + hp, w - x - hp, h - y - hp))
            for n, b in zip(PANE_ORDER, boxes):
                self.panes[n].setGeometry(*b)
        self.handle_x.raise_()
        self.handle_y.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._relayout()

    def showEvent(self, event):
        super().showEvent(event)
        self._relayout()

    def _drag_x(self, px):
        self.ratios[self.mode]['x'] = min(max(px / max(self.width() - HANDLE_PX, 1), 0.1), 0.9)
        self._relayout()

    def _drag_y(self, py):
        self.ratios[self.mode]['y'] = min(max(py / max(self.height() - HANDLE_PX, 1), 0.1), 0.9)
        self._relayout()

    # -- public API --------------------------------------------------------------------
    def equalize(self):
        """Default proportions of the current layout."""
        self.ratios[self.mode] = ({'x': FOCUS_RATIO, 'y': 0.5} if self.mode == LAYOUT_FOCUS
                                  else {'x': 0.5, 'y': 0.5})
        self._relayout()

    def set_layout_mode(self, mode):
        if mode not in LAYOUTS:
            raise ValueError(mode)
        if self.maximized is not None:
            self.restore()
        if mode != self.mode:
            self.mode = mode
            self._relayout()
            self.layout_changed.emit(mode)

    def set_main(self, name):
        """Move ``name`` to the large place (1+3); the previous main view goes to the
        column. In 2x2 / maximised state only the choice is remembered."""
        if name not in self.panes:
            raise KeyError(name)
        if name == self.main:
            return
        self.main = name
        self._relayout()
        self.main_changed.emit(name)

    def toggle_maximize(self, name):
        if self.maximized == name:
            self.restore()
        else:
            self.maximize(name)

    def maximize(self, name):
        if name not in self.panes:
            raise KeyError(name)
        self.maximized = name
        for n, pane in self.panes.items():
            pane.max_button.setText('⤡' if n == name else '⤢')
        self._relayout()
        self.maximized_changed.emit(name)

    def restore(self):
        self.maximized = None
        for pane in self.panes.values():
            pane.max_button.setText('⤢')
        self._relayout()
        self.maximized_changed.emit(None)

    def all_visible(self):
        return all(p.isVisible() and p.width() > 0 and p.height() > 0
                   for p in self.panes.values())
