"""Reference Plane Slicing Preview (TASK-02.7.6B.VIS-01, embedded in VIS-02).

One controller for the reference plane system (36 full planes / 72 tilt directions,
``core.slicing.reference_plane_slicing``) and three views drawn from ONE SliceResult:

* ``slice3d`` – 3D: model, active plane, normal, neighbouring planes, the 72-direction
  rose and the section contours (mouse: drag = rotate, wheel / right drag = zoom);
* ``uv``      – the true shape of the section in the plane's own (u, v) coordinates;
* ``xy``      – the same contours projected to the model XY plane (``points[:, :2]``):
  model coordinates, NOT the machine world nozzle path.

A geometric state change (model, direction, tilt, Z) makes exactly one section; display
toggles, camera moves and resizes only redraw.

ADAPT-01.6 – with ``background_sections`` (the main window) a section that is not in
``plane_cache`` is computed in another process (``core.ui.section_jobs``). At most one
section runs and one request waits: a newer one replaces it and stops the running one. Until
the outcome is there ``result`` is None, so nothing can be exported; the status line says it.

v2.0.12: the widget itself is the control sidebar of the main window (titled groups,
vertical); the three canvases are placed by the main window into its four-view workspace
and the main window owns the model (``set_mesh``). The former standalone preview window
(VIS-01) is removed. Nothing here moves the machine, changes the profile or generates
toolpaths.

VIS-03 – layer sequences: ``Rétegek generálása`` builds a whole reference layer sequence
(``core.slicing.reference_layer_sequence``, modes S0 / S1 / S2) in a background thread
(``core.ui.layer_jobs``; cancellable, cached). Selecting / playing a layer only redraws: the 3D and XY
views keep their artists and only restyle them; the U–V view shows the active layer and
optionally the previous layer projected onto the active plane. Colours: active red,
earlier geometry-checked layers green, next layer blue, geometrically invalid orange,
not checkable grey – green is a geometric check only, never a manufacturability claim.
"""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import time
import traceback

import numpy as np
from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal, Slot
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QSpinBox, QVBoxLayout, QWidget)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.collections import LineCollection
from matplotlib.colors import to_rgba
from matplotlib.figure import Figure
from matplotlib.layout_engine import ConstrainedLayoutEngine
from matplotlib.lines import Line2D
from mpl_toolkits.mplot3d.art3d import Line3DCollection, Poly3DCollection

from core.mesh_identity import context_sha256, representation_sha256
from core.slicing import geometry_integration as gi
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.slicing import section_corrections as sc
from core.slicing import section_service as ss
from core.slicing import section_worker
from core.ui import layer_jobs, layer_log, layer_outlines, model_jobs, section_jobs

STEP_MODES = {'direction': 'Irány (1–72)', 'plane': 'Sík (1–36)', 'z': 'Z-szint (2 mm)',
              'tilt': 'Dőlés (5°)', 'layer': 'Réteg (rétegsorozat)'}
STATUS_COLORS = {rps.VISIBLE_SLICE: '#1b7f3b', rps.MULTI_CONTOUR_SLICE: '#1f5fbf',
                 rps.EMPTY_SLICE: '#8a8a8a', rps.DEGENERATE_SLICE: '#c0392b'}
CONTOUR_COLORS = ('#d62728', '#9467bd', '#ff7f0e', '#17becf', '#e377c2', '#8c564b')
MAX_DRAWN_FACES = 6000
# VIS-02 GUI ranges (the slicing module accepts any finite Z; its VIS-01 reference grid
# Z_LEVELS_MM stays unchanged).
Z_RANGE_MM = (0, 300)
Z_STEP_MM = 2
TILT_STEP_DEG = 5.0
DEFAULT_CAMERA = (22.0, -60.0)
VIEW_TITLES = {'slice3d': '1 · Referenciasíkos 3D szeletelés',
               'uv': '2 · U–V metszeti kontúr (valódi alak)',
               'xy': '3 · XY vetület (modellkoordináták)',
               'machine': '4 · Virtuális gép (csak gépgeometria)'}


# VIS-03 layer sequence
SEQUENCE_MODE_TITLES = {rls.S0_PLANAR_XY: 'S0 · PLANAR_XY (vízszintes)',
                        rls.S1_FIXED_TILT: 'S1 · FIXED_TILT (állandó irány/dőlés)',
                        rls.S2_VARIABLE_TILT: 'S2 · VARIABLE_TILT (változó dőlés)'}
S2_PRESET_TITLES = {'model': 'S2: modellhez igazított rámpa',
                    'ramp': 'S2: rámpa (0→dőlés, majd azimutforgatás)',
                    'crossing': 'S2: szándékosan kereszteződő (teszt)'}
LAYER_DISPLAY_MODES = {'active': 'Csak az aktív réteg', 'neighbours': 'Előző + következő',
                       'previous': 'Összes korábbi', 'all': 'Teljes rétegsorozat',
                       'invalid': 'Aktív + hibás / nem igazolt'}
LAYER_COLORS = {'active': '#d62728', 'ok': '#2ca02c', 'next': '#1f77b4', 'later': '#aec7e8',
                'invalid': '#ff7f0e', 'unresolved': '#8c8c8c'}
LAYER_STATUS_COLORS = {rls.GEOMETRY_OK: LAYER_COLORS['ok'],
                       rls.GEOMETRY_INVALID: LAYER_COLORS['invalid'],
                       rls.UNRESOLVED: LAYER_COLORS['unresolved'],
                       rls.NOT_VALIDATED: LAYER_COLORS['unresolved']}
GENERATION_BUDGET_MS = 25.0           # max. time of one batch of ``generate_layers_now``
GENERATION_POLL_MS = 50               # how often the panel looks at the background job
DEFAULT_STL_ALPHA_PCT = 18
PENDING_DRAW_MS = 200                 # a section faster than this replaces the old one at once
PENDING_VIEW_MS = 60                  # between two views without a section
PENDING_TEXT = 'Metszet számítása…'
MAX_CONTOUR_LINES = 20                # contours of one section drawn and named one by one


def contour_label(i, contour):
    if not contour.closed:
        return f'#{i + 1} nyitott'
    return f'#{i + 1} {"lyuk" if contour.nesting_depth % 2 else "külső"}'


def _canvas(name, three_d=False):
    fig = Figure(figsize=(5, 4), layout=None if three_d else 'constrained')
    if three_d:
        fig.subplots_adjust(left=0.0, right=1.0, bottom=0.08, top=0.93)
    canvas = FigureCanvasQTAgg(fig)
    canvas.setObjectName(f'view_{name}')
    canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
    canvas.setMinimumSize(120, 100)
    ax = fig.add_subplot(111, projection='3d') if three_d else fig.add_subplot(111)
    return fig, canvas, ax


class ReferencePlanePreview(QWidget):
    """Controller + compact panel of the reference plane slicing views."""

    layers_finished = Signal(object)         # the LayerSequence, also a cancelled one

    def __init__(self, mesh=None, model_name='', *, profile_name='config-v1.2',
                 profile_identity=None, max_tilt_deg=rps.DEFAULT_MAX_TILT_DEG,
                 export_root=None, parent=None, import_handler=None, headless_button=None,
                 log_handler=None, settings_split=False, background_sections=False):
        super().__init__(parent)
        self.setObjectName('reference_plane_preview')
        # GUI-01.1: with ``settings_split`` the setting rows (layer sequence, extrusion,
        # display) are left out of the panel and offered in ``settings_rows`` for the main
        # window's settings dialog; the STL import button is placed by the main window too.
        self.settings_split = bool(settings_split)
        self.settings_rows = {}
        # EXFIX-01: the main window hands over the active profile's identity ({} = no
        # valid profile); the bare name is only the label of a standalone preview.
        self._profile_name = profile_name
        self.profile_identity = None if profile_identity is None else dict(profile_identity)
        # GUI-01.2: the main window's stored profile IDs / revisions (a dict or a callable
        # giving one at export); None = standalone, the exports are unchanged
        self.profile_selection = None
        self.max_tilt_deg = float(max_tilt_deg)
        self.export_root = Path(export_root) if export_root else None
        self.import_handler = import_handler
        self.log_handler = log_handler       # RUNTIME-LOG-01: callable(name, **fields)
        self.mesh_data = None
        self.model_name = ''
        self.model_id = None
        self.result = None
        self.state_id = None
        self.slice_calls = 0
        # GEOMETRY-INTEGRATION-01: unified section validity of the geometry mode (None =
        # legacy: the native rps status alone, unchanged); set by the main window
        self.section_validator = None
        self.plane_cache = ss.SectionCache()
        self.background_sections = bool(background_sections)     # ADAPT-01.6
        self._section_generation = 0         # changes with every state: older jobs are obsolete
        self._section_wanted = None          # SectionRequest whose outcome the views wait for
        self._section_job = None             # the running one, perhaps obsolete (one at a time)
        self.section_error = None
        self.section_worker = section_worker.SectionWorker()     # its process starts when needed
        self._pending_timer = QTimer(self)
        self._pending_timer.setSingleShot(True)
        self._pending_timer.timeout.connect(self._draw_pending)
        self._pending_views = []
        self.section_validity = None
        self.layer_section_validity = None
        self.drawn = {}                      # view → (state_id, id(result))
        self._draw_faces = None
        self._base = None                    # (input representation SHA-256, unit-scale MeshData)
        self._layer_job = None               # background job of ``builder``, once it has begun
        self._reset_camera = True
        # VIS-03 layer sequence state
        self.sequence = None                 # validated rls.LayerSequence
        self.builder = None                  # running rls.LayerSequenceBuilder
        self.active_layer = 0
        self.view_mode = 'plane'             # 'plane' (single reference plane) / 'layers'
        self.layer_cache = rls.SliceCache()
        self.layer_export_root = ((self.export_root.parent if self.export_root
                                   else Path.cwd() / 'headless_results')
                                  / 'task_02_07_06b_vis_03')
        self.render_stats = {'full_3d': 0, 'incremental_3d': 0, 'full_xy': 0,
                             'incremental_xy': 0, 'uv': 0}
        self.generation_stats = {}
        self._layer_art = {}
        self._outlines = None                # LayerOutlines of a sequence with too many points
        self.gen_timer = QTimer(self)
        self.gen_timer.setInterval(0)
        self.gen_timer.timeout.connect(self._poll_generation)
        self.timer = QTimer(self)
        self.timer.setInterval(700)
        self.timer.timeout.connect(self._play_step)
        self.fig3d, self.canvas3d, self.ax3d = _canvas('slice3d', three_d=True)
        self.fig_uv, self.canvas_uv, self.ax2d = _canvas('uv')
        self.fig_xy, self.canvas_xy, self.ax_xy = _canvas('xy')
        self.views = {'slice3d': self.canvas3d, 'uv': self.canvas_uv, 'xy': self.canvas_xy}
        self.canvas = self.canvas3d          # VIS-01 name
        self.canvas3d.mpl_connect('scroll_event', self._on_scroll)
        self._build_panel(headless_button)
        self.set_playing(False)
        if mesh is not None:
            self.set_mesh(mesh, model_name)
        else:
            self.update_view()

    # -- compact panel -----------------------------------------------------------
    def _build_panel(self, headless_button):
        self.panel = self
        self.panel.setObjectName('slice_control_panel')
        self._panel_rows = {}

        self.load_button = QPushButton('STL-import…')
        self.load_button.setObjectName('slice_stl_import')
        self.load_button.clicked.connect(self._choose_stl)
        self.model_label = QLabel('Nincs modell')
        self.model_label.setObjectName('slice_model_label')
        self.plane_spin = QSpinBox()
        self.plane_spin.setObjectName('plane_index')
        self.plane_spin.setRange(1, rps.PLANE_COUNT)
        self.direction_spin = QSpinBox()
        self.direction_spin.setObjectName('direction_index')
        self.direction_spin.setRange(1, rps.DIRECTION_COUNT)
        self.azimuth_spin = QSpinBox()
        self.azimuth_spin.setObjectName('azimuth')
        self.azimuth_spin.setRange(0, int(360 - rps.ANGLE_STEP_DEG))
        self.azimuth_spin.setSingleStep(int(rps.ANGLE_STEP_DEG))
        self.azimuth_spin.setSuffix(' °')
        self.azimuth_spin.setKeyboardTracking(False)
        self.tilt_spin = QDoubleSpinBox()
        self.tilt_spin.setObjectName('tilt_angle')
        self.tilt_spin.setRange(*rps.TILT_RANGE_DEG)
        self.tilt_spin.setSingleStep(1.0)
        self.tilt_spin.setDecimals(1)
        self.tilt_spin.setSuffix(' °')
        self.tilt_spin.setKeyboardTracking(False)
        self.z_spin = QSpinBox()
        self.z_spin.setObjectName('z_level')
        self.z_spin.setRange(*Z_RANGE_MM)
        self.z_spin.setSingleStep(Z_STEP_MM)
        self.z_spin.setSuffix(' mm')
        self.z_spin.setKeyboardTracking(False)
        self._panel_rows['plane'] = [
            self.load_button, ('Sík', self.plane_spin), ('Irány', self.direction_spin),
            ('Azimut', self.azimuth_spin), ('Dőlés', self.tilt_spin), ('Z', self.z_spin),
            self.model_label]
        if headless_button is not None:
            self._panel_rows['plane'].insert(1, headless_button)

        self.prev_button = QPushButton('◀ Előző')
        self.prev_button.clicked.connect(lambda: self.step(-1))
        self.play_button = QPushButton('▶ Lejátszás')
        self.play_button.setObjectName('play_button')
        self.play_button.clicked.connect(lambda: self.set_playing(True))
        self.pause_button = QPushButton('❚❚ Szünet')
        self.pause_button.setObjectName('pause_button')
        self.pause_button.clicked.connect(lambda: self.set_playing(False))
        self.next_button = QPushButton('Következő ▶')
        self.next_button.clicked.connect(lambda: self.step(+1))
        self.step_mode = QComboBox()
        self.step_mode.setObjectName('step_mode')
        for key, text in STEP_MODES.items():
            self.step_mode.addItem(text, key)
        self.step_mode.currentIndexChanged.connect(lambda _: self.redraw())
        self.speed_spin = QDoubleSpinBox()
        self.speed_spin.setObjectName('play_speed')
        self.speed_spin.setRange(0.2, 10.0)
        self.speed_spin.setSingleStep(0.2)
        self.speed_spin.setDecimals(1)
        self.speed_spin.setValue(1.4)
        self.speed_spin.setSuffix(' lépés/s')
        self.speed_spin.valueChanged.connect(self._speed_changed)
        self.export_button = QPushButton('Metszetexport')
        self.export_button.clicked.connect(
            lambda: self._logged_export('slice_exported', self.export_current))
        self.reset_button = QPushButton('Nézet visszaállítása')
        self.reset_button.clicked.connect(self.reset_view)
        self._panel_rows['play'] = [
            self.prev_button, self.play_button, self.pause_button, self.next_button,
            ('Léptetés', self.step_mode), ('Sebesség', self.speed_spin), self.export_button,
            self.reset_button]

        toggles = []
        self.show_contour = QCheckBox('Kontúr')
        self.show_plane = QCheckBox('Sík')
        self.show_normal = QCheckBox('Normálvektor')
        self.show_neighbours = QCheckBox('Előző/következő sík')
        self.show_rose = QCheckBox('72 irány')
        for cb, name in ((self.show_contour, 'show_contour'), (self.show_plane, 'show_plane'),
                         (self.show_normal, 'show_normal'),
                         (self.show_neighbours, 'show_neighbours'),
                         (self.show_rose, 'show_rose')):
            cb.setObjectName(name)
            cb.setChecked(True)
            cb.toggled.connect(lambda _=None: self.redraw())
            toggles.append(cb)
        self.status_line = QLabel('–')
        self.status_line.setObjectName('slice_status_line')
        self.status_line.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._panel_rows['toggles'] = toggles
        # the individual values (VIS-01 keys), shown compactly in the two status lines
        self.status_labels = {k: QLabel('–') for k in (
            'plane', 'direction', 'tilt', 'z', 'contours', 'length', 'empty', 'usable',
            'status', 'warning', 'profile', 'model', 'state_id', 'layer')}
        self.warning_line = QLabel('–')
        self.warning_line.setObjectName('slice_warning_line')
        self.warning_line.setStyleSheet('color: #666;')
        self._build_layer_rows()
        self._layout_panel()

        self.plane_spin.valueChanged.connect(self._plane_changed)
        self.direction_spin.valueChanged.connect(self._direction_changed)
        self.azimuth_spin.valueChanged.connect(self._azimuth_changed)
        self.z_spin.valueChanged.connect(self._z_changed)
        self.tilt_spin.valueChanged.connect(lambda _: self.update_view())

    def _build_layer_rows(self):
        """VIS-03: layer sequence controls (two groups of the common panel)."""
        self.seq_mode = QComboBox()
        self.seq_mode.setObjectName('sequence_mode')
        for key, text in SEQUENCE_MODE_TITLES.items():
            self.seq_mode.addItem(text, key)
        self.seq_mode.setToolTip('S1/S2: az irány és a dőlés a fenti Irány / Dőlés mezőből '
                                 '(S2: céldőlés és kezdőirány).')
        self.s2_preset = QComboBox()
        self.s2_preset.setObjectName('s2_preset')
        for key, text in S2_PRESET_TITLES.items():
            self.s2_preset.addItem(text, key)
        self.seq_step_spin = QDoubleSpinBox()
        self.seq_step_spin.setObjectName('sequence_step')
        self.seq_step_spin.setRange(0.2, 20.0)
        self.seq_step_spin.setSingleStep(0.2)
        self.seq_step_spin.setDecimals(1)
        self.seq_step_spin.setValue(2.0)
        self.seq_step_spin.setSuffix(' mm')
        self.seq_step_spin.setToolTip('Vizualizációs metszetköz a síknormális mentén – '
                                      'nem gyártási rétegvastagság.')
        self.max_layers_spin = QSpinBox()
        self.max_layers_spin.setObjectName('max_layers')
        self.max_layers_spin.setRange(0, rls.HARD_LAYER_CAP)
        self.max_layers_spin.setSpecialValueText('auto')
        self.generate_button = QPushButton('Rétegek generálása')
        self.generate_button.setObjectName('generate_layers')
        self.generate_button.clicked.connect(self.start_layer_generation)
        self.cancel_button = QPushButton('Megszakítás')
        self.cancel_button.setObjectName('cancel_layers')
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(lambda: self.cancel_layer_generation())
        self.layer_spin = QSpinBox()
        self.layer_spin.setObjectName('active_layer')
        self.layer_spin.setRange(1, 1)
        self.layer_spin.setEnabled(False)
        self.layer_spin.setKeyboardTracking(False)
        self.layer_spin.valueChanged.connect(lambda v: self.set_active_layer(v - 1))
        self.layer_count_label = QLabel('0 réteg')
        self.layer_count_label.setObjectName('layer_count')
        self.layer_info = QLabel('Nincs rétegsorozat')
        self._repairs = ''
        self.layer_info.setObjectName('layer_info')
        self._panel_rows['layers'] = [
            ('Rétegsorozat', self.seq_mode), ('S2-ütemezés', self.s2_preset),
            ('Lépésköz', self.seq_step_spin), ('Max. réteg', self.max_layers_spin),
            self.generate_button, self.cancel_button, ('Aktív réteg', self.layer_spin),
            self.layer_count_label, self.layer_info]

        self.layer_display = QComboBox()
        self.layer_display.setObjectName('layer_display')
        for key, text in LAYER_DISPLAY_MODES.items():
            self.layer_display.addItem(text, key)
        self.layer_display.setCurrentIndex(self.layer_display.findData('previous'))
        self.layer_display.currentIndexChanged.connect(lambda _: self._layer_style_changed())
        self.show_invalid = QCheckBox('Hibás rétegek kiemelése')
        self.show_invalid.setObjectName('show_invalid_layers')
        self.show_invalid.setChecked(True)
        self.show_invalid.toggled.connect(lambda _: self._layer_style_changed())
        self.show_prev_projection = QCheckBox('Előző réteg vetülete (U–V)')
        self.show_prev_projection.setObjectName('show_prev_projection')
        self.show_prev_projection.setChecked(True)
        self.show_prev_projection.toggled.connect(lambda _: self._layer_style_changed())
        self.stl_alpha_spin = QSpinBox()
        self.stl_alpha_spin.setObjectName('stl_opacity')
        self.stl_alpha_spin.setRange(0, 100)
        self.stl_alpha_spin.setSingleStep(5)
        self.stl_alpha_spin.setValue(DEFAULT_STL_ALPHA_PCT)
        self.stl_alpha_spin.setSuffix(' %')
        self.stl_alpha_spin.valueChanged.connect(lambda _: self._stl_alpha_changed())
        self.extrusion_width_spin = QDoubleSpinBox()
        self.extrusion_width_spin.setObjectName('extrusion_width')
        self.extrusion_width_spin.setRange(0.1, 2.0)
        self.extrusion_width_spin.setDecimals(2)
        self.extrusion_width_spin.setSingleStep(0.05)
        self.extrusion_width_spin.setValue(0.4)
        self.extrusion_width_spin.setSuffix(' mm')
        self.layer_height_spin = QDoubleSpinBox()
        self.layer_height_spin.setObjectName('layer_height')
        self.layer_height_spin.setRange(0.05, 1.0)
        self.layer_height_spin.setDecimals(2)
        self.layer_height_spin.setSingleStep(0.05)
        self.layer_height_spin.setValue(0.2)
        self.layer_height_spin.setSuffix(' mm')
        self.overhang_spin = QSpinBox()
        self.overhang_spin.setObjectName('max_overhang_ratio')
        self.overhang_spin.setRange(0, 100)
        self.overhang_spin.setValue(30)
        self.overhang_spin.setSuffix(' %')
        self.overhang_label = QLabel()
        self.overhang_label.setObjectName('overhang_label')
        for w in (self.extrusion_width_spin, self.layer_height_spin, self.overhang_spin):
            w.valueChanged.connect(lambda _: self._update_overhang_label())
        self.export_layers_button = QPushButton('Rétegsorozat exportja')
        self.export_layers_button.setObjectName('export_layers')
        self.export_layers_button.setEnabled(False)
        self.export_layers_button.clicked.connect(
            lambda: self._logged_export('layers_exported', self.export_layer_sequence))
        self._panel_rows['layer_view'] = [
            ('Rétegnézet', self.layer_display), self.show_invalid, self.show_prev_projection,
            ('STL átlátszóság', self.stl_alpha_spin),
            ('Extrudálási szél.', self.extrusion_width_spin),
            ('Rétegmag.', self.layer_height_spin), ('Max. túlnyúlás', self.overhang_spin),
            self.overhang_label, self.export_layers_button]
        # GUI-01.1: what the next 'Rétegek generálása' uses, in one line (split panel)
        self.layer_settings_label = QLabel()
        self.layer_settings_label.setObjectName('layer_settings_summary')
        self.layer_settings_label.setStyleSheet('color: #555;')
        for combo in (self.seq_mode, self.s2_preset):
            combo.currentIndexChanged.connect(lambda _: self._update_layer_settings_label())
        for spin in (self.seq_step_spin, self.max_layers_spin, self.extrusion_width_spin,
                     self.layer_height_spin, self.overhang_spin):
            spin.valueChanged.connect(lambda _: self._update_layer_settings_label())
        self._update_overhang_label()
        self._update_layer_settings_label()

    def _update_layer_settings_label(self):
        e = self.extrusion_params()
        layers = self.max_layers_spin.value()
        self.layer_settings_label.setText(
            f'Beállítás: {self.seq_mode.currentText()} · {self.s2_preset.currentText()} · '
            f'lépésköz {self.seq_step_spin.value():.1f} mm · max. '
            f'{layers if layers else "auto"} réteg · szál {e.extrusion_width_mm:.2f} × '
            f'{e.layer_height_mm:.2f} mm')

    def _layout_panel(self):
        """The control sidebar (GUI-LAYOUT-01): a narrow vertical column of titled groups
        – no row may force a wide main window; long texts wrap."""
        rows = self._panel_rows
        box = QVBoxLayout(self.panel)
        box.setContentsMargins(4, 4, 4, 4)
        box.setSpacing(6)
        for lab in (self.model_label, self.status_line, self.warning_line, self.layer_info,
                    self.overhang_label, self.layer_count_label, self.layer_settings_label):
            lab.setWordWrap(True)
            lab.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            lab.setMinimumWidth(0)
        for combo in (self.step_mode, self.seq_mode, self.s2_preset, self.layer_display):
            # long item texts must not widen the sidebar (the full text is in the list)
            combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(10)

        def group(title, items, buttons_per_row=2):
            g = QGroupBox(title)
            form = QFormLayout(g)
            form.setContentsMargins(6, 4, 6, 4)
            form.setSpacing(4)
            form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
            pending = []

            def flush():
                if not pending:
                    return
                h = QHBoxLayout()
                h.setSpacing(4)
                for w in pending:
                    h.addWidget(w, 1)
                form.addRow(h)
                pending.clear()
            for it in items:
                if isinstance(it, tuple):
                    flush()
                    form.addRow(it[0], it[1])
                elif isinstance(it, (QPushButton, QCheckBox)):
                    pending.append(it)
                    if len(pending) == buttons_per_row:
                        flush()
                else:
                    flush()
                    form.addRow(it)
            flush()
            box.addWidget(g)
            return g
        if self.settings_split:
            # GUI-01.1: actions, navigation and state stay here; the settings go to the
            # main window's dialog (the same widgets, see ``settings_rows``)
            layer_settings = rows['layers'][:4]
            self.settings_rows = {
                'layers': layer_settings,
                'extrusion': rows['layer_view'][4:8],
                'display': rows['toggles'] + rows['layer_view'][:4]}
            self.panel_groups = {
                'plane': group('Modell és referenciasík',
                               [it for it in rows['plane'] if it is not self.load_button]),
                'play': group('Léptetés', rows['play']),
                'layers': group('Rétegsorozat',
                                [self.layer_settings_label] + rows['layers'][4:]),
                'layer_view': group('Rétegexport', rows['layer_view'][8:], 1),
            }
        else:
            self.panel_groups = {
                'plane': group('Modell és referenciasík', rows['plane']),
                'play': group('Léptetés', rows['play']),
                'display': group('Megjelenítés', rows['toggles']),
                'layers': group('Rétegsorozat', rows['layers']),
                'layer_view': group('Rétegnézet és extrudálási paraméterek',
                                    rows['layer_view'], 1),
            }
        status = QGroupBox('Állapot')
        sl = QVBoxLayout(status)
        sl.setContentsMargins(6, 4, 6, 4)
        sl.addWidget(self.status_line)
        sl.addWidget(self.warning_line)
        box.addWidget(status)
        self.panel_groups['status'] = status
        box.addStretch(1)
        self.panel.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)

    # -- state -----------------------------------------------------------------
    def state(self):
        return {'direction_index': self.direction_spin.value(),
                'plane_index': self.plane_spin.value(),
                'azimuth_deg': float(rps.direction_azimuth(self.direction_spin.value())),
                'tilt_deg': float(self.tilt_spin.value()), 'z_level_mm': float(self.z_spin.value())}

    def _sync_direction_widgets(self, direction):
        for w, v in ((self.direction_spin, direction),
                     (self.plane_spin, rps.plane_of_direction(direction)),
                     (self.azimuth_spin, int(rps.direction_azimuth(direction)))):
            with QSignalBlocker(w):
                w.setValue(v)

    def set_state(self, *, direction=None, plane=None, tilt=None, z=None, azimuth=None):
        """Set controls programmatically; exactly one slice computation."""
        blockers = [QSignalBlocker(w) for w in (self.plane_spin, self.direction_spin,
                                                self.azimuth_spin, self.z_spin, self.tilt_spin)]
        if azimuth is not None:
            direction = self._direction_of_azimuth(azimuth)
        if direction is not None:
            self._sync_direction_widgets(int(direction))
        if plane is not None:
            self._sync_direction_widgets(rps.direction_for_plane(int(plane),
                                                                 self.direction_spin.value()))
        if tilt is not None:
            self.tilt_spin.setValue(float(tilt))
        if z is not None:
            self.z_spin.setValue(self._snap_z(z))
        for b in blockers:
            b.unblock()
        self.update_view()

    @staticmethod
    def _direction_of_azimuth(azimuth):
        return int(round(float(azimuth) / rps.ANGLE_STEP_DEG)) % rps.DIRECTION_COUNT + 1

    @staticmethod
    def _snap_z(value):
        return int(min(max(round(float(value) / Z_STEP_MM) * Z_STEP_MM, Z_RANGE_MM[0]),
                       Z_RANGE_MM[1]))

    def _plane_changed(self, plane):
        self._sync_direction_widgets(rps.direction_for_plane(plane, self.direction_spin.value()))
        self.update_view()

    def _direction_changed(self, direction):
        self._sync_direction_widgets(direction)
        self.update_view()

    def _azimuth_changed(self, azimuth):
        self._sync_direction_widgets(self._direction_of_azimuth(azimuth))
        self.update_view()

    def _z_changed(self, value):
        snapped = self._snap_z(value)
        if snapped != value:
            with QSignalBlocker(self.z_spin):
                self.z_spin.setValue(snapped)
        self.update_view()

    def _neighbour_states(self):
        mode = self.step_mode.currentData()
        if mode == 'layer':
            return []
        s = self.state()
        return [self._stepped(s, mode, k) for k in (-1, +1)]

    @staticmethod
    def _stepped(s, mode, k):
        s = dict(s)
        if mode == 'direction':
            s['direction_index'] = (s['direction_index'] - 1 + k) % rps.DIRECTION_COUNT + 1
        elif mode == 'plane':
            p = (s['plane_index'] - 1 + k) % rps.PLANE_COUNT + 1
            s['direction_index'] = rps.direction_for_plane(p, s['direction_index'])
        elif mode == 'z':
            z = s['z_level_mm'] + Z_STEP_MM * k
            if not Z_RANGE_MM[0] <= z <= Z_RANGE_MM[1]:
                z = Z_RANGE_MM[0] if k > 0 else Z_RANGE_MM[1]
            s['z_level_mm'] = float(z)
        elif mode == 'tilt':
            t = s['tilt_deg'] + TILT_STEP_DEG * k
            if not rps.TILT_RANGE_DEG[0] <= t <= rps.TILT_RANGE_DEG[1] + 1e-9:
                t = rps.TILT_RANGE_DEG[0] if k > 0 else rps.TILT_RANGE_DEG[1]
            s['tilt_deg'] = t
        s['plane_index'] = rps.plane_of_direction(s['direction_index'])
        s['azimuth_deg'] = float(rps.direction_azimuth(s['direction_index']))
        return s

    def step(self, k=1):
        if self.step_mode.currentData() == 'layer':        # VIS-03: layer replay
            if self.sequence is not None and self.sequence.layers:
                n = len(self.sequence.layers)
                self.set_active_layer((self.active_layer + int(k)) % n)
            return
        n = self._stepped(self.state(), self.step_mode.currentData(), int(k))
        self.set_state(direction=n['direction_index'], tilt=n['tilt_deg'], z=n['z_level_mm'])

    def _play_step(self):
        """Playback shows every plane: it waits for the one being computed."""
        if not self.section_pending:
            self.step(+1)

    def set_playing(self, playing):
        if playing and self.mesh_data is not None:
            self.timer.start()
        else:
            self.timer.stop()
        self.play_button.setEnabled(not self.timer.isActive())
        self.pause_button.setEnabled(self.timer.isActive())

    def _speed_changed(self, value):
        self.timer.setInterval(max(50, int(round(1000.0 / float(value)))))

    def shutdown(self):
        """Stop the playback timer, a section and a running layer generation (window close)."""
        self.set_playing(False)
        self._drop_section()
        self.section_worker.kill()
        self._drop_generation('az ablak bezárult')
        self.gen_timer.stop()

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)

    # -- model -----------------------------------------------------------------
    def _choose_stl(self):
        if self.import_handler is not None:          # the main window loads the model
            self.import_handler()
            return
        filename, _ = QFileDialog.getOpenFileName(self, 'STL modell megnyitása', '',
                                                  'STL mesh (*.stl *.STL);;Minden fájl (*)')
        if filename:
            from core.mesh_io import load_stl
            self.set_mesh(load_stl(filename), Path(filename).name)

    def use_prepared(self, prepared):
        """(representation SHA-256, ``rps.prepare_mesh``) of the model that ``set_mesh`` gets
        next, from the thread that loaded it: on a big model this takes seconds."""
        self._base = prepared

    def set_mesh(self, mesh, model_name='', scale=1.0):
        """Use ``mesh`` × ``scale``; None clears every view. The prepared mesh is re-used
        when only the scale changes."""
        self.clear_layers()                  # a layer sequence belongs to one model state
        if mesh is None:
            self.mesh_data, self._draw_faces, self._base = None, None, None
            self.model_name, self.model_id = '', None
            self.model_label.setText('Nincs modell')
            self.set_playing(False)
            self.update_view()
            return
        scale = float(scale)
        key = representation_sha256(mesh)
        if self._base is None or self._base[0] != key:
            self._base = (key, rps.prepare_mesh(mesh))
        base = self._base[1]
        md = base if scale == 1.0 else base.scaled(scale)
        self.mesh_data = md
        self.model_name = model_name or 'modell'
        self.model_id = 'mdl-' + md.representation_sha256
        faces = md.faces
        if len(faces) > MAX_DRAWN_FACES:
            faces = faces[np.linspace(0, len(faces) - 1, MAX_DRAWN_FACES).astype(int)]
        self._draw_faces = md.vertices[faces]
        size = md.bounds[1] - md.bounds[0]
        self.model_label.setText(
            f'{self.model_name}: {len(md.faces)} △, {size[0]:.1f}×{size[1]:.1f}×{size[2]:.1f} mm'
            + (f', ×{scale:g}' if scale != 1.0 else ''))
        self._reset_camera = True
        self.update_view()

    # -- compute and draw ----------------------------------------------------------
    def _compute_state_id(self):
        s = self.state()
        return 'slc-' + context_sha256(self.mesh_data.representation_sha256, parameters={
            'operation': 'reference_plane_slice',
            'direction_index': s['direction_index'],
            'tilt_deg': s['tilt_deg'],
            'z_level_mm': s['z_level_mm'],
            'max_tilt_deg': self.max_tilt_deg,
        })

    def update_view(self):
        """Geometric state change: one section, then all three views."""
        self._pending_timer.stop()
        self._section_generation += 1        # what was asked before is obsolete
        self._section_wanted = None
        self.view_mode = 'plane'             # a single-plane change leaves the layer view
        self.result = self.state_id = self.section_validity = self.section_error = None
        if self.mesh_data is None:
            self._drop_section()
        else:
            request = self._section_request()
            self.slice_calls += 1
            outcome = None
            if not self.background_sections:
                outcome = request.compute(self.plane_cache)
            elif request.key in self.plane_cache:
                outcome = self.plane_cache.get(request.key)
            if outcome is None:
                self._want_section(request)
                return
            self._drop_section()
            self._take_section(request, outcome)
        self._show_section()

    def _section_request(self):
        """The section at exactly the plane of the panel, under the rules of the geometry mode,
        corrected as the layers are (ADAPT-01.5) if it has a defined section there."""
        s, validator = self.state(), self.section_validator
        return section_worker.SectionRequest(
            self.mesh_data, rps.ReferencePlane.make(
                s['direction_index'], s['tilt_deg'], s['z_level_mm'], self.mesh_data.pivot_xy),
            mode=gi.LEGACY if validator is None else validator.mode,
            policy=getattr(validator, 'policy', None), corrections=sc.AUTOMATIC,
            max_tilt_deg=self.max_tilt_deg)

    def _take_section(self, request, outcome, **details):
        self.result = outcome.section
        self.state_id = self._compute_state_id()
        if self.section_validator is not None:          # GEOMETRY-INTEGRATION-01
            self.section_validity = (request.service().revalidated(outcome.section)
                                     if outcome.corrected else outcome.validity)
            self.result = gi.apply_to_slice_result(self.result, self.section_validity)
        if outcome.records:                             # evidence in the log only
            self._log('plane_section_checked', 'Egysíkos metszet: ' + (
                'javítva' if outcome.corrected else 'nem ellenőrizhető'), **outcome.evidence(),
                **details)

    def _show_section(self):
        self._pending_timer.stop()
        self.export_button.setEnabled(not self.section_pending)
        self._update_labels()
        self.redraw()

    # -- ADAPT-01.6: the section in the background -------------------------------------
    @property
    def section_pending(self):
        """The views wait for a section."""
        return self._section_wanted is not None

    def _want_section(self, request):
        """Make ``request`` the one that is shown next; everything older is obsolete."""
        self._section_wanted = request
        job = self._section_job
        if job is None:
            self._start_section()
        elif job.request.key == request.key and not job.cancel_requested:
            job.generation = self._section_generation   # it is being computed already
        else:
            job.request_cancel()                        # ``_section_ended`` starts this one
        self.export_button.setEnabled(False)
        self._update_labels()
        self._pending_views = [self._draw_uv, self._draw_xy, self._draw_3d]
        self._pending_timer.start(PENDING_DRAW_MS)      # the views, if it takes longer

    def _draw_pending(self):
        """The views without a section, one at a time: the window answers in between."""
        if len(self._pending_views) == 3:
            self._layer_art = {}
            self._set_2d_layout_frozen(False)
        self._pending_views.pop(0)()
        if self._pending_views:
            self._pending_timer.start(PENDING_VIEW_MS)

    def _drop_section(self):
        """Nobody waits for a section any more. The running job keeps its place until it has
        ended, so there are never two."""
        self._pending_timer.stop()
        if self._section_wanted is not None or self._section_job is not None:
            self._section_generation += 1
        self._section_wanted = None
        self.export_button.setEnabled(True)
        if self._section_job is not None:
            self._section_job.request_cancel()

    def _start_section(self):
        self._section_job = section_jobs.SectionJob(
            self._section_wanted, self._section_generation, self.section_worker,
            self.plane_cache)
        thread = model_jobs.ModelJobThread(self._section_job)
        thread.finished.connect(self._section_ended, Qt.QueuedConnection)
        thread.launch()

    @Slot()
    def _section_ended(self):
        """GUI thread: the job has ended. Its outcome is shown only if it is the newest request
        and still what the panel stands for."""
        job, self._section_job = self._section_job, None
        model_jobs.reap()
        wanted = self._section_wanted
        if job is None or wanted is None:
            return
        if job.generation != self._section_generation or job.cancel_requested:
            self._start_section()
            return
        if not job.request.key == wanted.key == self._section_request().key:
            self.update_view()               # e.g. other rules since then: ask again
            return
        self._section_wanted = None
        if job.error is None:
            self._take_section(wanted, job.outcome, seconds=round(job.seconds, 3))
        else:                                # kept nowhere: asking again computes again
            self.section_error = job.error
            self._log('plane_section_failed', f'Az egysíkos metszet számítása hibával leállt: '
                      f'{job.error}', error=job.error, traceback=job.error_traceback,
                      plane=wanted.plane.to_json())
        self._show_section()

    def status_text(self):
        """Displayed status values (also used by tests and exports)."""
        return {k: lab.text() for k, lab in self.status_labels.items()}

    def _update_labels(self):
        s = self.state()
        lab = self.status_labels
        lab['plane'].setText(f"{s['plane_index']} / {rps.PLANE_COUNT} "
                             f"(sík azimutja {rps.plane_azimuth(s['plane_index']):g}°)")
        lab['direction'].setText(f"{s['direction_index']} / {rps.DIRECTION_COUNT} – "
                                 f"{s['azimuth_deg']:g}°")
        lab['tilt'].setText(f"{s['tilt_deg']:g}°")
        lab['z'].setText(f"{s['z_level_mm']:g} mm")
        if not self.profile_name:
            prof = 'nincs érvényes gépprofil'
        else:
            prof = f'{self.profile_name} (max. dőlés {self.max_tilt_deg:g}°)'
            if self.profile_name != 'config-v1.2':
                prof += ' – FIGYELEM: nem a config-v1.2 aktív'
        lab['profile'].setText(prof)
        for key, identity in (('model', self.model_id), ('state_id', self.state_id)):
            prefix, suffix, layer = (identity or '–').partition('-L')
            shown = prefix if len(prefix) <= 16 else prefix[:16] + '…'
            lab[key].setText(shown + suffix + layer)
            lab[key].setToolTip(identity or '')
        r = self.result
        if r is None:
            for k in ('contours', 'length', 'empty', 'usable', 'status'):
                lab[k].setText('–')
            if self.mesh_data is not None:              # ADAPT-01.6: no section (yet)
                text = PENDING_TEXT if self.section_pending else \
                    f'A metszet számítása hibával leállt: {self.section_error}'
                lab['warning'].setText('–')
                self.status_line.setText(text)
                self.status_line.setStyleSheet('' if self.section_pending else
                                               f'color: {STATUS_COLORS[rps.DEGENERATE_SLICE]}; '
                                               'font-weight: bold;')
                self.warning_line.setText(prof)
                lab['layer'].setText('–')
                return
            lab['warning'].setText('Nincs modell – tölts be egy STL-t.')
            self.status_line.setText('Nincs modell')
            self.status_line.setStyleSheet('')
            self.warning_line.setText(f'{prof} · Nincs modell – tölts be egy STL-t.')
            return
        lab['contours'].setText(str(r.contour_count) + (f' (+{r.open_chains} nyitott)'
                                                        if r.open_chains else ''))
        lab['length'].setText(f'{r.total_length_mm:.2f} mm')
        lab['empty'].setText('igen – a sík nem metszi a modellt' if r.empty else 'nem')
        lab['usable'].setText('igen' if r.usable else 'nem')
        lab['status'].setText(r.status)
        lab['warning'].setText('; '.join(r.warnings) if r.warnings else '–')
        self.status_line.setText(
            f"{r.status} · {lab['contours'].text()} kontúr · {r.total_length_mm:.2f} mm · "
            f"üres: {'igen' if r.empty else 'nem'} · használható: "
            f"{'igen' if r.usable else 'nem'} · {lab['state_id'].text()}")
        self.status_line.setStyleSheet(f'color: {STATUS_COLORS[r.status]}; font-weight: bold;')
        v = self.section_validity                # GEOMETRY-INTEGRATION-01
        if v is not None:
            self.status_line.setText(self.status_line.text() + f" · {v['mode']}: {v['verdict']}"
                                     + (f" ({v['reason']})" if v['reason'] else ''))
            if v['verdict'] == 'REJECTED':
                self.status_line.setStyleSheet(
                    f'color: {STATUS_COLORS[rps.DEGENERATE_SLICE]}; font-weight: bold;')
        self.warning_line.setText(f"{prof} · figyelmeztetés: {lab['warning'].text()}")
        lab['layer'].setText('–')
        if self.view_mode == 'layers' and self.sequence is not None and self.sequence.layers:
            self._update_layer_labels()

    def reset_view(self, redraw=True):
        self._reset_camera = True
        if redraw:
            self.redraw()

    def _default_limits(self):
        lo, hi = self.mesh_data.bounds
        c, r = (lo + hi) / 2.0, float(np.max(hi - lo)) / 2.0 * 1.15
        r = max(r, 1.0)
        return [(float(c[i] - r), float(c[i] + r)) for i in range(3)]

    def _on_scroll(self, event):
        if self.mesh_data is None or event.inaxes is not self.ax3d:
            return
        f = 0.85 if event.button == 'up' else 1.0 / 0.85
        lims = [self.ax3d.get_xlim3d(), self.ax3d.get_ylim3d(), self.ax3d.get_zlim3d()]
        new = [((a + b) / 2 - (b - a) / 2 * f, (a + b) / 2 + (b - a) / 2 * f) for a, b in lims]
        self.ax3d.set_xlim3d(*new[0])
        self.ax3d.set_ylim3d(*new[1])
        self.ax3d.set_zlim3d(*new[2])
        self.canvas3d.draw_idle()

    def redraw(self):
        """Draw the three views from the current SliceResult (no slicing here)."""
        self._pending_timer.stop()
        if self.view_mode == 'layers' and self.sequence is not None and self.sequence.layers:
            self._draw_layers()
            return
        self._layer_art = {}
        self._set_2d_layout_frozen(False)
        self._draw_3d()
        self._draw_uv()
        self._draw_xy()

    def _mark(self, view):
        self.drawn[view] = (self.state_id, id(self.result) if self.result is not None else None)

    @staticmethod
    def _empty(ax, canvas, text='Nincs modell'):
        put = getattr(ax, 'text2D', ax.text)          # 3D axes need text2D
        put(0.5, 0.5, text, transform=ax.transAxes, ha='center', va='center',
            fontsize=13, color='#888888')
        canvas.draw_idle()

    def _draw_3d(self):
        ax = self.ax3d
        keep = None
        if not self._reset_camera and self.mesh_data is not None and self.drawn.get('slice3d'):
            keep = ((ax.elev, ax.azim), (ax.get_xlim3d(), ax.get_ylim3d(), ax.get_zlim3d()))
        ax.cla()
        self._mark('slice3d')
        if self.mesh_data is None:
            ax.set_axis_off()
            self._empty(ax, self.canvas3d)
            return
        ax.set_axis_on()
        r, md = self.result, self.mesh_data
        ax.add_collection3d(Poly3DCollection(self._draw_faces, facecolor='#9fb3c8',
                                             alpha=self._stl_alpha(), edgecolor='#7d8fa3',
                                             linewidth=0.15))
        plane = self._section_request().plane if r is None else r.plane
        quad_half = 0.75 * max(md.diagonal / 2.0, 1.0)
        if self.show_neighbours.isChecked():
            for n in self._neighbour_states():
                p = rps.ReferencePlane.make(n['direction_index'], n['tilt_deg'], n['z_level_mm'],
                                            md.pivot_xy)
                ax.add_collection3d(Poly3DCollection([p.quad(quad_half)], facecolor='#999999',
                                                     alpha=0.07, edgecolor='#aaaaaa',
                                                     linewidth=0.5, linestyle='--'))
        if self.show_plane.isChecked():
            ax.add_collection3d(Poly3DCollection([plane.quad(quad_half)], facecolor='#f2c14e',
                                                 alpha=0.28, edgecolor='#b8860b', linewidth=1.0))
        o = np.asarray(plane.origin)
        if self.show_rose.isChecked():
            # the 72 directed tilt directions around the pivot at the Z level
            r0, r1 = 0.62 * quad_half, 0.70 * quad_half
            segs = []
            for j in range(1, rps.DIRECTION_COUNT + 1):
                a = np.radians(rps.direction_azimuth(j))
                d = np.array([np.cos(a), np.sin(a), 0.0])
                tip = r1 + (0.06 * quad_half if (j - 1) % 18 == 0 else 0.0)
                segs.append([o + r0 * d, o + tip * d])
            ax.add_collection3d(Line3DCollection(segs, colors='#9aa3ad', linewidths=0.7))
            a = np.radians(plane.azimuth_deg)
            d = np.array([np.cos(a), np.sin(a), 0.0])
            ax.add_collection3d(Line3DCollection([[o, o + r1 * d]], colors='#2ca02c',
                                                 linewidths=2.0))
            ax.add_collection3d(Line3DCollection([[o, o - r1 * d]], colors='#2ca02c',
                                                 linewidths=1.0, linestyles='--'))
        if self.show_normal.isChecked():
            n = np.asarray(plane.normal)
            L = 0.35 * max(md.diagonal, 1.0)
            ax.quiver(*o, *(n * L), color='#2ca02c', linewidth=2.0, arrow_length_ratio=0.15)
            ax.scatter(*o, color='#2ca02c', s=12)
        if self.show_contour.isChecked() and r is not None:
            segs, colors = [], []
            for i, ctr in enumerate(r.contours):
                pts = np.vstack([ctr.points, ctr.points[:1]]) if ctr.closed else ctr.points
                segs.append(pts)
                colors.append(CONTOUR_COLORS[i % len(CONTOUR_COLORS)])
            if segs:
                ax.add_collection3d(Line3DCollection(segs, colors=colors, linewidths=2.4))
        if keep is None:
            ax.view_init(*DEFAULT_CAMERA)
            lims = self._default_limits()
            self._reset_camera = False
        else:
            ax.view_init(*keep[0])
            lims = keep[1]
        ax.set_xlim3d(*lims[0])
        ax.set_ylim3d(*lims[1])
        ax.set_zlim3d(*lims[2])
        ax.set_box_aspect((1, 1, 1))
        ax.set_xlabel('X [mm]')
        ax.set_ylabel('Y [mm]')
        ax.set_zlabel('Z [mm]')
        ax.set_title(f'Sík {plane.plane_index}/36 · irány {plane.direction_index}/72 '
                     f'({plane.azimuth_deg:g}°) · dőlés {plane.tilt_deg:g}° · '
                     f'Z {plane.z_level_mm:g} mm', fontsize=8)
        self.canvas3d.draw_idle()

    def _draw_contours_2d(self, ax, key):
        r = self.result
        more = []
        for i, ctr in enumerate(r.contours):
            pts = ctr.points_2d if key == 'uv' else ctr.points[:, :2]
            p2 = np.vstack([pts, pts[:1]]) if ctr.closed else pts   # open: never closed
            if i >= MAX_CONTOUR_LINES:
                more.append(p2)
                continue
            col = CONTOUR_COLORS[i % len(CONTOUR_COLORS)]
            label = contour_label(i, ctr) + (f' {ctr.length_mm:.1f} mm' if ctr.closed else '')
            ax.plot(p2[:, 0], p2[:, 1], color=col, linewidth=1.8,
                    linestyle='-' if ctr.closed else '--', label=label)
            if ctr.closed:
                ax.fill(p2[:, 0], p2[:, 1], color=col, alpha=0.08)
        self._draw_more_contours(ax, more, CONTOUR_COLORS[0])
        if r.contours:
            ax.legend(fontsize=7, loc='upper right')

    @staticmethod
    def _draw_more_contours(ax, lines, color, **style):
        """The contours after the first ``MAX_CONTOUR_LINES``, drawn together: a thousand
        separate lines would take many seconds."""
        if lines:
            ax.add_collection(LineCollection(lines, colors=color, **{
                'linewidths': 1.2, 'label': f'további {len(lines)} kontúr', **style}))
            ax.autoscale_view()

    def _draw_2d(self, ax, canvas, key, xlabel, ylabel, title):
        ax.cla()
        self._mark(key)
        if self.result is None:
            ax.set_axis_off()
            if self.mesh_data is None:
                self._empty(ax, canvas)
            else:
                self._empty(ax, canvas, PENDING_TEXT if self.section_pending else 'Nincs metszet')
            return
        ax.set_axis_on()
        r = self.result
        ax.set_aspect('equal', adjustable='datalim')
        ax.grid(True, color='#e3e3e3', linewidth=0.6)
        ax.axhline(0, color='#cccccc', linewidth=0.8)
        ax.axvline(0, color='#cccccc', linewidth=0.8)
        if key == 'xy':
            lo, hi = self.mesh_data.bounds
            ax.plot([lo[0], hi[0], hi[0], lo[0], lo[0]], [lo[1], lo[1], hi[1], hi[1], lo[1]],
                    color='#bbbbbb', linewidth=0.8, linestyle=':', label='_bbox')
        self._draw_contours_2d(ax, key)
        if not r.contours:
            half = max(self.mesh_data.diagonal / 2.0, 1.0)
            ax.text(0.5, 0.5, 'NINCS METSZET' if r.status == rps.EMPTY_SLICE else r.status,
                    transform=ax.transAxes, ha='center', va='center', fontsize=13,
                    color=STATUS_COLORS[r.status])
            if key == 'uv':
                ax.set_xlim(-half, half)
                ax.set_ylim(-half, half)
        ax.set_xlabel(xlabel)
        ax.set_ylabel(ylabel)
        ax.set_title(title.format(r=r), fontsize=8, color=STATUS_COLORS[r.status])
        canvas.draw_idle()

    def _draw_uv(self):
        self._draw_2d(self.ax2d, self.canvas_uv, 'uv', 'u [mm] (dőlésirány mentén)',
                      'v [mm] (vízszintes)',
                      '{r.status} · {r.contour_count} kontúr · {r.total_length_mm:.2f} mm')

    def _draw_xy(self):
        self._draw_2d(self.ax_xy, self.canvas_xy, 'xy', 'X [mm] (modell)', 'Y [mm] (modell)',
                      'XY vetület, modellkoordináták – nem gépi fejpálya · '
                      '{r.contour_count} kontúr')

    # -- VIS-03: layer sequence ----------------------------------------------------
    def extrusion_params(self):
        return rls.ExtrusionParams(float(self.extrusion_width_spin.value()),
                                   float(self.layer_height_spin.value()),
                                   self.overhang_spin.value() / 100.0)

    def _update_overhang_label(self):
        e = self.extrusion_params()
        self.overhang_label.setText(f'névl. túlnyúlás {e.nominal_overhang_mm:.3f} mm · '
                                    f'gyárthatóság: {rls.NOT_EVALUATED}')

    def sequence_params(self):
        """Layer sequence parameters from the panel (S1/S2 use the Irány / Dőlés fields)."""
        return rls.SequenceParams(
            mode=self.seq_mode.currentData(), step_mm=float(self.seq_step_spin.value()),
            direction_index=int(self.direction_spin.value()),
            tilt_deg=float(self.tilt_spin.value()), s2_preset=self.s2_preset.currentData(),
            max_layers=int(self.max_layers_spin.value()), extrusion=self.extrusion_params(),
            corrections=sc.AUTOMATIC)            # ADAPT-01: always, evidence in the log only

    # -- RUNTIME-LOG-01 ------------------------------------------------------------
    def _log(self, name, message, **fields):
        if self.log_handler is not None:
            self.log_handler(name, message=message, model=self.model_name or None, **fields)

    def _log_result(self, sequence, seconds):
        if self.log_handler is None:
            return
        try:
            fields = layer_log.result_fields(sequence, seconds)
        except Exception as exc:             # the log never stops the slicing
            fields = {'message': f'A rétegek összegzése nem sikerült: '
                                 f'{type(exc).__name__}: {exc}', 'layers': len(sequence)}
        self._log('layers_cancelled' if sequence.cancelled else 'layers_finished', **fields)

    def _logged_export(self, name, export):
        started = time.perf_counter()
        files = export()
        if files:
            folder = next(iter(files.values())).parent
            self._log(name, f'Export kész: {len(files)} fájl', directory=str(folder),
                      seconds=round(time.perf_counter() - started, 3))
        return files

    def _drop_generation(self, reason):
        builder, self.builder = self.builder, None
        job, self._layer_job = self._layer_job, None
        if job is not None:
            job.request_cancel()
            if not job.ended:                # it may still be using the cache
                self.layer_cache = rls.SliceCache()
        if builder is not None:
            builder.cancel()
            self._log('layers_dropped', f'Szeletelés eldobva, mert {reason}: '
                      f'{len(builder.sequence)} réteg készült el',
                      sequence_id=builder.sequence.sequence_id, layers=len(builder.sequence))

    def clear_layers(self):
        """Forget the layer sequence (model change) and stop a running generation."""
        self._drop_generation('a modell vagy a mérete megváltozott')
        self.gen_timer.stop()
        self.sequence = None
        self.active_layer = 0
        self._layer_art = {}
        self._outlines = None
        self._set_2d_layout_frozen(False)
        if self.view_mode == 'layers':
            self.view_mode = 'plane'
        with QSignalBlocker(self.layer_spin):
            self.layer_spin.setRange(1, 1)
            self.layer_spin.setValue(1)
        self.layer_spin.setEnabled(False)
        self.export_layers_button.setEnabled(False)
        self.generate_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.layer_count_label.setText('0 réteg')
        self.layer_info.setText('Nincs rétegsorozat')
        self.layer_info.setStyleSheet('')

    def start_layer_generation(self):
        """Start building a layer sequence; the event loop then does it in the background."""
        if self.mesh_data is None:
            self.layer_info.setText('Nincs modell – tölts be egy STL-t.')
            self._log('layers_rejected', 'Szeletelés nem indult: nincs modell')
            return False
        try:
            params = self.sequence_params()
        except ValueError as exc:
            self.layer_info.setText(f'Hibás paraméter: {exc}')
            self._log('layers_rejected', f'Szeletelés nem indult: hibás paraméter: {exc}')
            return False
        self.set_playing(False)
        self.clear_layers()
        self.builder = rls.LayerSequenceBuilder(self.mesh_data, self.model_id, params,
                                                max_tilt_deg=self.max_tilt_deg,
                                                cache=self.layer_cache)
        self.generation_stats = {'sequence_id': self.builder.sequence.sequence_id,
                                 'mode': params.mode, 'ticks': 0, 'max_tick_ms': 0.0,
                                 'total_tick_ms': 0.0, 'budget_ms': GENERATION_BUDGET_MS,
                                 'started': time.perf_counter()}
        self.generate_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.layer_info.setText('Generálás…')
        self.layer_info.setStyleSheet('')
        ramp = self.builder.model_ramp
        self._log('layers_started', sequence_id=self.builder.sequence.sequence_id,
                  **layer_log.start_fields(params, ramp and ramp.tilt_rate_deg))
        self.gen_timer.start(0)
        return True

    def _poll_generation(self):
        """The timer of a generation: its first turn starts the background job, the next ones
        show how far it is and take the result."""
        if self.builder is None:
            self.gen_timer.stop()
            return
        job = self._layer_job
        if job is None:
            self._layer_job = layer_jobs.LayerJob(self.builder, self.section_validator)
            model_jobs.ModelJobThread(self._layer_job).launch()
            self.gen_timer.start(GENERATION_POLL_MS)
            return
        self.generation_stats['ticks'] += 1
        if not job.ended:
            n = len(self.builder.sequence)
            self.layer_count_label.setText(f'{n} réteg')
            self.layer_info.setText(
                f'Generálás… {n} réteg kész' if job.checked is None
                else f'{n} réteg ellenőrzése… {100 * job.checked:.0f}%')
            self.cancel_button.setEnabled(not self.builder.done)
            return
        self._layer_job = None
        model_jobs.reap()
        if job.error is None:
            self._finish_generation(job)
        else:
            self._generation_failed(job.error, job.error_traceback)

    def _generation_failed(self, error, trace):
        """A program error ends the generation; its layers are not shown."""
        self.gen_timer.stop()
        b, self.builder = self.builder, None
        n = len(b.sequence)
        where = 'az ellenőrzésben' if b.done else f'a(z) {n + 1}. rétegnél'
        self.generate_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.layer_info.setText(f'A szeletelés hibával leállt {where}: {error}')
        self.layer_info.setStyleSheet(f'color: {LAYER_COLORS["invalid"]}; font-weight: bold;')
        self._log('layers_failed', f'Szeletelés hibával leállt {where}: {error}',
                  sequence_id=b.sequence.sequence_id, layers=n, error=error, traceback=trace)

    def _generation_tick(self):
        """One batch in this thread (``generate_layers_now``)."""
        b = self.builder
        if b is None:
            self.gen_timer.stop()
            return
        t0 = time.perf_counter()
        more = True
        try:
            while more:
                more = b.step(1)
                if (time.perf_counter() - t0) * 1e3 >= GENERATION_BUDGET_MS:
                    break
        except Exception as exc:
            self._generation_failed(f'{type(exc).__name__}: {exc}',
                                    traceback.format_exc().splitlines())
            raise
        dt = (time.perf_counter() - t0) * 1e3
        g = self.generation_stats
        g['ticks'] += 1
        g['max_tick_ms'] = max(g['max_tick_ms'], dt)
        g['total_tick_ms'] += dt
        self.layer_count_label.setText(f'{len(b.sequence)} réteg')
        self.layer_info.setText(f'Generálás… {len(b.sequence)} réteg kész')
        if not more:
            self._finish_generation()

    def _finish_generation(self, job=None):
        """Take the layers: checked by the background ``job``, or else check them here."""
        self.gen_timer.stop()
        b, self.builder = self.builder, None
        if b is None:
            return None
        if job is None:
            job = layer_jobs.LayerJob(b, self.section_validator)
            try:
                job.check()                  # validation (no further slicing after cancel)
            except Exception as exc:
                self.builder = b
                self._generation_failed(f'{type(exc).__name__}: {exc}',
                                        traceback.format_exc().splitlines())
                raise
        seq, self.layer_section_validity = b.sequence, job.validity
        g = self.generation_stats
        g['finish_ms'] = job.check_seconds * 1e3
        g['wall_s'] = time.perf_counter() - g.pop('started', time.perf_counter())
        g.update(layers=len(seq.layers), slice_calls=seq.slice_calls,
                 cache_hits=seq.cache_hits, validation_s=seq.validation_s,
                 cancelled=seq.cancelled, complete=seq.complete)
        self.sequence = seq
        self._repairs = layer_log.repair_text(seq)       # GEOMETRY-REPAIR-03: the same for every layer
        self._log_result(seq, g['wall_s'])
        self.layers_finished.emit(seq)
        self.generate_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        n = len(seq.layers)
        self.layer_count_label.setText(f'{n} réteg')
        if not n:
            self.layer_info.setText('Nem keletkezett réteg (a modell vékonyabb a lépésköznél?)')
            return seq
        with QSignalBlocker(self.layer_spin):
            self.layer_spin.setRange(1, n)
        self.layer_spin.setEnabled(True)
        self.export_layers_button.setEnabled(True)
        with QSignalBlocker(self.step_mode):
            self.step_mode.setCurrentIndex(self.step_mode.findData('layer'))
        self._layer_art = {}
        self.set_active_layer(0)
        return seq

    def cancel_layer_generation(self):
        """Stop generating; the layers computed so far are kept and validated (in the
        background, if it has begun: None is returned then)."""
        if self.builder is None:
            return None
        self.builder.cancel()
        if self._layer_job is None:
            return self._finish_generation()
        self.cancel_button.setEnabled(False)
        return None

    def generate_layers_now(self):
        """Synchronous generation through the same batches (scripts and tests)."""
        if not self.start_layer_generation():
            return None
        while self.builder is not None:
            self._generation_tick()
        return self.sequence

    def set_active_layer(self, index):
        """Show layer ``index`` in the three views – no slicing, only redrawing."""
        seq = self.sequence
        if seq is None or not seq.layers:
            return
        i = int(min(max(int(index), 0), len(seq.layers) - 1))
        self._drop_section()                 # the views show layers now
        self.active_layer = i
        self.view_mode = 'layers'
        with QSignalBlocker(self.layer_spin):
            self.layer_spin.setValue(i + 1)
        layer = seq.layers[i]
        self.result = layer.slice_result
        self.state_id = layer.layer_id
        self._update_labels()
        self.redraw()

    def _update_layer_labels(self):
        seq, i = self.sequence, self.active_layer
        l = seq.layers[i]
        r = l.slice_result
        n = len(seq.layers)
        lab = self.status_labels
        lab['plane'].setText(f'{l.plane_id} / {rps.PLANE_COUNT} '
                             f'(sík azimutja {rps.plane_azimuth(l.plane_id):g}°)')
        lab['direction'].setText(f'{l.direction_id} / {rps.DIRECTION_COUNT} – {l.azimuth_deg:g}°')
        lab['tilt'].setText(f'{l.tilt_deg:g}°')
        lab['z'].setText(f'{l.z_level_mm:.3f} mm')
        lab['layer'].setText(f'{i + 1} / {n} · {l.layer_id} · {l.geometric_status}')
        pair = seq.pairs[i - 1] if 0 < i <= len(seq.pairs) else None
        dist = ''
        if pair is not None and pair.min_distance_mm is not None:
            dist = (f' · rétegtáv. az előzőtől {pair.min_distance_mm:.3f}…'
                    f'{pair.max_distance_mm:.3f} mm ({pair.status})')
        self.status_line.setText(
            f"RÉTEG {i + 1}/{n} · {l.geometric_status} · {r.status} · "
            f"{lab['contours'].text()} kontúr · {r.total_length_mm:.2f} mm · irány "
            f"{l.direction_id} ({l.azimuth_deg:g}°) · dőlés {l.tilt_deg:g}° · "
            f"Z {l.z_level_mm:.2f} mm{dist}")
        self.status_line.setStyleSheet(
            f'color: {LAYER_STATUS_COLORS[l.geometric_status]}; font-weight: bold;')
        pc = seq.pair_counts()
        status = seq.status()
        self.warning_line.setText(
            f"{seq.params.mode} · {seq.sequence_id} · {status}"
            f"{' (MEGSZAKÍTVA, részleges)' if seq.cancelled else ''} · rétegpárok: "
            f"{pc[rls.PAIR_VALID]} igazolt / {pc[rls.GEOMETRY_INVALID]} hibás / "
            f"{pc[rls.UNRESOLVED]} nem igazolt · nem szomszédos kereszteződés: "
            f"{len(seq.nonadjacent_violations)} · rétegjelzők: "
            f"{', '.join(l.warning_flags) or '–'} · gyárthatóság: {rls.NOT_EVALUATED}")
        self.layer_info.setText(f'{status} · {n} réteg' +
                                (' · MEGSZAKÍTVA' if seq.cancelled else '') +
                                (f' · {self._repairs}' if self._repairs else '') +
                                (f' · {tilt}' if (tilt := layer_log.tilt_text(seq)) else ''))
        self.layer_info.setStyleSheet(
            f'color: {LAYER_STATUS_COLORS.get(status, "#333333")}; font-weight: bold;')

    def _stl_alpha(self):
        return self.stl_alpha_spin.value() / 100.0

    def _stl_alpha_changed(self):
        if self.view_mode == 'layers' and self._layer_art:
            self._style_layers_3d(count=True)
        else:
            self.redraw()

    def _layer_style_changed(self):
        """Display mode / highlight / projection toggles: restyle, never re-slice."""
        if self.view_mode == 'layers' and self.sequence is not None and self.sequence.layers:
            self.redraw()

    def layer_styles(self):
        """Per-layer RGBA, line width and role for the current active layer and display
        mode (role None = hidden)."""
        seq, a = self.sequence, self.active_layer
        mode = self.layer_display.currentData()
        highlight = self.show_invalid.isChecked()
        n = len(seq.layers)
        rgba, lw, roles = np.zeros((n, 4)), np.zeros(n), []
        for l in seq.layers:
            i, st = l.index, l.geometric_status
            if i == a:
                role, w, vis = 'active', 2.8, True
            elif i == a + 1:
                role, w, vis = 'next', 1.6, mode in ('neighbours', 'all')
            elif i < a:
                role = {rls.GEOMETRY_OK: 'ok', rls.GEOMETRY_INVALID: 'invalid'}.get(st,
                                                                                  'unresolved')
                w = 1.0
                vis = mode in ('previous', 'all') or (mode == 'neighbours' and i == a - 1)
            else:
                role, w, vis = 'later', 0.6, mode == 'all'
            if i != a and st != rls.GEOMETRY_OK and (highlight or mode == 'invalid'):
                role = 'invalid' if st == rls.GEOMETRY_INVALID else 'unresolved'
                w, vis = max(w, 1.6), True
            if mode == 'invalid' and i != a and st == rls.GEOMETRY_OK:
                vis = False
            rgba[i] = to_rgba(LAYER_COLORS[role], 1.0 if vis else 0.0)
            lw[i] = w if vis else 0.0
            roles.append(role if vis else None)
        return rgba, lw, roles

    def _layer_segments(self, dims):
        if self._outlines is not None:
            owner = self._outlines.choose(self.layer_styles()[2], self.active_layer)
            segs = [self._outlines.line(i)[:, :dims] for i in owner]
            return (segs, np.array(owner, dtype=int)) if segs else (
                [np.zeros((2, dims))], np.array([-1]))
        segs, owner = [], []
        for l in self.sequence.layers:
            for c in l.slice_result.contours:
                pts = c.points[:, :dims]
                segs.append(np.vstack([pts, pts[:1]]) if c.closed else pts)
                owner.append(l.index)
        if not segs:                          # keep one invisible segment (empty sequence)
            segs, owner = [np.zeros((2, dims))], [-1]
        return segs, np.array(owner, dtype=int)

    def _styled(self, owner):
        rgba, lw, _ = self.layer_styles()
        rgba = np.vstack([rgba, [0.0, 0.0, 0.0, 0.0]])     # owner −1 → transparent
        lw = np.append(lw, 0.0)
        return rgba[owner], lw[owner]

    def _set_2d_layout_frozen(self, frozen):
        """Constrained layout costs ~60 ms per 2D draw. While stepping layers the 2D axes
        keep the positions computed at the last full build (fractions of the figure);
        the single-plane view and every full build use the constrained layout again."""
        for fig in (self.fig_uv, self.fig_xy):
            constrained = isinstance(fig.get_layout_engine(), ConstrainedLayoutEngine)
            if frozen and constrained:
                fig.set_layout_engine('none')
            elif not frozen and not constrained:
                fig.set_layout_engine('constrained')

    def _draw_layers(self):
        full = (not self._layer_art or self._layer_art.get('seq') is not self.sequence
                or self._reset_camera)
        if full:
            self._set_2d_layout_frozen(False)
            self._outlines = (layer_outlines.LayerOutlines(self.sequence)
                              if layer_outlines.crowded(self.sequence) else None)
            self._build_layers_3d()
            self._build_layers_xy()
        self._style_layers_3d(count=not full)
        self._style_layers_xy(count=not full)
        self._draw_layers_uv()
        if full:                              # lay out once, then keep the positions
            self.canvas_xy.draw()
            self.canvas_uv.draw()
            self._set_2d_layout_frozen(True)

    def _build_layers_3d(self):
        ax = self.ax3d
        keep = None
        if not self._reset_camera and self.drawn.get('slice3d'):
            keep = ((ax.elev, ax.azim), (ax.get_xlim3d(), ax.get_ylim3d(), ax.get_zlim3d()))
        ax.cla()
        ax.set_axis_on()
        md, seq = self.mesh_data, self.sequence
        mesh = Poly3DCollection(self._draw_faces, facecolor='#9fb3c8', edgecolor='#7d8fa3',
                                linewidth=0.15, alpha=self._stl_alpha())
        ax.add_collection3d(mesh)
        segs, owner = self._layer_segments(3)
        lines = Line3DCollection(segs, linewidths=1.0)
        ax.add_collection3d(lines)
        quad_half = 0.75 * max(md.diagonal / 2.0, 1.0)
        plane = Poly3DCollection([seq.layers[self.active_layer].slice_result.plane.quad(
            quad_half)], facecolor='#f2c14e', alpha=0.22, edgecolor='#b8860b', linewidth=0.8)
        ax.add_collection3d(plane)
        cross = [np.array(p.line_bbox_segment) for p in seq.pairs
                 if p.status == rls.GEOMETRY_INVALID and p.line_bbox_segment is not None]
        cross_coll = Line3DCollection(cross or [np.zeros((2, 3))],
                                      colors=LAYER_COLORS['invalid'] if cross else 'none',
                                      linewidths=1.0, linestyles='--')
        ax.add_collection3d(cross_coll)
        if keep is None:
            ax.view_init(*DEFAULT_CAMERA)
            lims = self._default_limits()
            self._reset_camera = False
        else:
            ax.view_init(*keep[0])
            lims = keep[1]
        ax.set_xlim3d(*lims[0])
        ax.set_ylim3d(*lims[1])
        ax.set_zlim3d(*lims[2])
        ax.set_box_aspect((1, 1, 1))
        ax.set_xlabel('X [mm]')
        ax.set_ylabel('Y [mm]')
        ax.set_zlabel('Z [mm]')
        self._layer_art.update(seq=seq, mesh3d=mesh, lines3d=lines, owner3d=owner,
                               plane3d=plane, cross3d=cross_coll, quad_half=quad_half)
        self.render_stats['full_3d'] += 1

    def _style_layers_3d(self, count=True):
        art, seq, i = self._layer_art, self.sequence, self.active_layer
        if self._outlines is not None:
            segs, art['owner3d'] = self._layer_segments(3)
            art['lines3d'].set_segments(segs)
        colors, widths = self._styled(art['owner3d'])
        art['lines3d'].set_color(colors)
        art['lines3d'].set_linewidth(widths)
        art['mesh3d'].set_alpha(self._stl_alpha())
        l = seq.layers[i]
        art['plane3d'].set_verts([l.slice_result.plane.quad(art['quad_half'])])
        art['cross3d'].set_visible(self.show_invalid.isChecked())
        self.ax3d.set_title(
            f'Réteg {i + 1}/{len(seq.layers)} · {seq.params.mode} · irány {l.direction_id} '
            f'({l.azimuth_deg:g}°) · dőlés {l.tilt_deg:g}° · Z {l.z_level_mm:.2f} mm · '
            f'{l.geometric_status}', fontsize=8, color=LAYER_STATUS_COLORS[l.geometric_status])
        self._mark('slice3d')
        if count:
            self.render_stats['incremental_3d'] += 1
        self.canvas3d.draw_idle()

    def _layer_legend(self, ax, roles=None):
        names = {'active': 'aktív réteg', 'ok': 'korábbi, geometriailag ellenőrzött',
                 'next': 'következő réteg', 'later': 'későbbi rétegek',
                 'invalid': 'geometriailag hibás', 'unresolved': 'nem ellenőrizhető'}
        shown = [k for k in names if roles is None or k in roles]
        ax.legend(handles=[Line2D([], [], color=LAYER_COLORS[k], lw=2, label=names[k])
                           for k in shown], fontsize=6, loc='upper right')

    def _build_layers_xy(self):
        ax = self.ax_xy
        ax.cla()
        ax.set_axis_on()
        lo, hi = self.mesh_data.bounds
        ax.set_aspect('equal', adjustable='datalim')
        ax.grid(True, color='#e3e3e3', linewidth=0.6)
        ax.plot([lo[0], hi[0], hi[0], lo[0], lo[0]], [lo[1], lo[1], hi[1], hi[1], lo[1]],
                color='#bbbbbb', linewidth=0.8, linestyle=':', label='_bbox')
        segs, owner = self._layer_segments(2)
        lc = LineCollection(segs, linewidths=1.0)
        ax.add_collection(lc)
        pad = 0.08 * max(hi[0] - lo[0], hi[1] - lo[1], 1.0)
        ax.set_xlim(lo[0] - pad, hi[0] + pad)
        ax.set_ylim(lo[1] - pad, hi[1] + pad)
        ax.set_xlabel('X [mm] (modell)')
        ax.set_ylabel('Y [mm] (modell)')
        self._layer_art.update(lines_xy=lc, owner_xy=owner)
        self.render_stats['full_xy'] += 1

    def _style_layers_xy(self, count=True):
        art, seq, i = self._layer_art, self.sequence, self.active_layer
        if self._outlines is not None:
            segs, art['owner_xy'] = self._layer_segments(2)
            art['lines_xy'].set_segments(segs)
        colors, widths = self._styled(art['owner_xy'])
        art['lines_xy'].set_color(colors)
        art['lines_xy'].set_linewidth(widths)
        roles = [role for role in self.layer_styles()[2] if role is not None]
        self._layer_legend(self.ax_xy, set(roles))
        l = seq.layers[i]
        thinned = (f' · ritkított rajz: {len(art["owner_xy"])}/{len(roles)} réteg'
                   if self._outlines is not None else '')
        self.ax_xy.set_title(f'XY vetület (modellkoordináták, nem gépi pálya) · aktív '
                             f'L{i + 1} · {l.contour_count} kontúr{thinned}', fontsize=8,
                             color=LAYER_STATUS_COLORS[l.geometric_status])
        self._mark('xy')
        if count:
            self.render_stats['incremental_xy'] += 1
        self.canvas_xy.draw_idle()

    def _draw_layers_uv(self):
        ax = self.ax2d
        ax.cla()
        self._mark('uv')
        ax.set_axis_on()
        seq, i = self.sequence, self.active_layer
        l = seq.layers[i]
        r = l.slice_result
        ax.set_aspect('equal', adjustable='datalim')
        ax.grid(True, color='#e3e3e3', linewidth=0.6)
        ax.axhline(0, color='#cccccc', linewidth=0.8)
        ax.axvline(0, color='#cccccc', linewidth=0.8)
        more = []
        for k, c in enumerate(r.contours):
            p2 = np.vstack([c.points_2d, c.points_2d[:1]]) if c.closed else c.points_2d
            if k >= MAX_CONTOUR_LINES:
                more.append(p2)
                continue
            hole = c.closed and c.nesting_depth % 2 == 1
            ax.plot(p2[:, 0], p2[:, 1], color=LAYER_COLORS['active'], linewidth=1.8,
                    linestyle='-.' if hole else ('-' if c.closed else '--'),
                    label=f'L{i + 1} ' + contour_label(k, c) +
                    (f' {c.length_mm:.1f} mm' if c.closed else ''))
            if c.closed and not hole:
                ax.fill(p2[:, 0], p2[:, 1], color=LAYER_COLORS['active'], alpha=0.06)
        self._draw_more_contours(ax, more, LAYER_COLORS['active'])
        if self.show_prev_projection.isChecked() and i > 0:
            prev = seq.layers[i - 1]
            col = LAYER_STATUS_COLORS[prev.geometric_status]
            more = []
            for k, c in enumerate(prev.slice_result.contours):
                p2 = r.plane.to_plane_coords(c.points)
                if c.closed:
                    p2 = np.vstack([p2, p2[:1]])
                if k >= MAX_CONTOUR_LINES:
                    more.append(p2)
                    continue
                ax.plot(p2[:, 0], p2[:, 1], color=col, linewidth=1.1, linestyle=(0, (4, 2)),
                        label=(f'L{i} (előző) – merőleges vetület az aktív síkra'
                               if k == 0 else '_nolegend_'))
            self._draw_more_contours(ax, more, col, linewidths=1.1, linestyles=[(0, (4, 2))],
                                     label='_nolegend_')
        if r.contours or (self.show_prev_projection.isChecked() and i > 0 and
                          seq.layers[i - 1].slice_result.contours):
            ax.legend(fontsize=6, loc='upper right')
        if not r.contours:
            half = max(self.mesh_data.diagonal / 2.0, 1.0)
            ax.text(0.5, 0.5, 'NINCS METSZET' if r.status == rps.EMPTY_SLICE else r.status,
                    transform=ax.transAxes, ha='center', va='center', fontsize=13,
                    color=STATUS_COLORS[r.status])
            ax.set_xlim(-half, half)
            ax.set_ylim(-half, half)
        ax.set_xlabel('u [mm] (az aktív sík dőlésiránya mentén)')
        ax.set_ylabel('v [mm] (vízszintes)')
        ax.set_title(f'Réteg {i + 1}/{len(seq.layers)} · {l.geometric_status} · {r.status} · '
                     f'{r.contour_count} kontúr · {r.total_length_mm:.2f} mm', fontsize=8,
                     color=LAYER_STATUS_COLORS[l.geometric_status])
        self.render_stats['uv'] += 1
        self.canvas_uv.draw_idle()

    def export_layer_sequence(self, directory=None, stem='layers', *, window_png=True, dpi=110):
        """LAYER_SEQUENCE.json, LAYER_METRICS.csv, LAYER_VALIDATION.json and the
        fixed-camera views of the active layer."""
        seq = self.sequence
        if seq is None or not seq.layers:
            return None
        if directory is None:
            directory = (self.layer_export_root / 'gui_exports' /
                         datetime.now().strftime('%Y%m%d-%H%M%S'))
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        files = self.export_current(directory, f'{stem}_active', window_png=window_png,
                                    dpi=dpi) or {}
        state = self.gui_state()
        p = directory / 'LAYER_SEQUENCE.json'
        p.write_text(json.dumps({'gui_state': state, **seq.to_json(contours=True)},
                                ensure_ascii=False))
        files['layer_sequence'] = p
        p = directory / 'LAYER_METRICS.csv'
        rls.write_metrics_csv(seq.metric_rows(), p, profile_identity=self.profile_identity)
        files['layer_metrics'] = p
        p = directory / 'LAYER_VALIDATION.json'
        validation = rls.validation_record(seq)
        if self.profile_identity is not None:
            validation['machine_profile_identity'] = self.profile_identity
        selection = self.current_profile_selection()
        if selection is not None:                  # GUI-01.2: added key, nothing else changes
            validation['profile_selection'] = selection
        p.write_text(json.dumps(validation, indent=1, ensure_ascii=False), encoding='utf-8')
        files['layer_validation'] = p
        return files

    @property
    def profile_name(self):
        """Profile shown and exported: the identity's profile ('' = no valid profile)."""
        if self.profile_identity is not None:
            return self.profile_identity.get('machine_profile') or ''
        return self._profile_name

    @profile_name.setter
    def profile_name(self, value):
        self._profile_name = value
        self.profile_identity = None

    def current_profile_selection(self):
        """GUI-01.2: the stored profile IDs / revisions at this moment (None = standalone)."""
        source = self.profile_selection
        return source() if callable(source) else source

    # -- export ------------------------------------------------------------------
    def gui_state(self):
        state = self._gui_state()
        selection = self.current_profile_selection()
        if selection is not None:                  # GUI-01.2: added key, nothing else changes
            state['profile_selection'] = selection
        return state

    def _gui_state(self):
        s = self.state()
        return {'plane_index': s['plane_index'], 'direction_index': s['direction_index'],
                'azimuth_deg': s['azimuth_deg'], 'tilt_deg': s['tilt_deg'],
                'z_level_mm': s['z_level_mm'], 'model_id': self.model_id,
                'model_name': self.model_name, 'slice_state_id': self.state_id,
                'status': self.result.status if self.result is not None else None,
                'section_validity': self.section_validity,      # GEOMETRY-INTEGRATION-01
                'coordinate_systems': {
                    'slice3d': 'modellkoordináták (mm), Z = 0 a modell legalsó pontja',
                    'uv': 'a metszősík saját bázisa: v = (−sin φ, cos φ, 0), u = v × n; '
                          'origó a pivot (modell XY-közép, Z-szint)',
                    'xy': 'modellkoordináták X, Y (points[:, :2]); nem gépi világkoordináta',
                    'machine': f'gépi keret ({self.profile_name or "nincs gépprofil"}), '
                               'modell nélkül'},
                'profile': self.profile_name, 'max_tilt_deg': self.max_tilt_deg,
                'machine_profile_identity': self.profile_identity,
                'view_mode': self.view_mode,
                'layer_sequence': None if self.sequence is None else {
                    'sequence_id': self.sequence.sequence_id,
                    'mode': self.sequence.params.mode,
                    'layer_count': len(self.sequence.layers),
                    'active_layer_index': self.active_layer,
                    'active_layer_id': (self.sequence.layers[self.active_layer].layer_id
                                        if self.sequence.layers else None),
                    'sequence_status': self.sequence.status(),
                    'display_mode': self.layer_display.currentData(),
                    'show_invalid': self.show_invalid.isChecked(),
                    'show_prev_projection': self.show_prev_projection.isChecked(),
                    'stl_opacity_pct': self.stl_alpha_spin.value(),
                    'extrusion': self.extrusion_params().to_json()}}

    def export_current(self, directory=None, stem=None, *, window_png=True,
                       fixed_camera=True, dpi=110):
        """Save the three views (PNG; fixed camera for reproducible comparison), the
        slice (JSON) and optionally the screenshot of the window containing the panel."""
        if self.result is None:
            return None
        if directory is None:
            base = self.export_root or Path.cwd() / 'headless_results' / 'task_02_07_06b_vis_02'
            directory = base / 'gui_exports' / datetime.now().strftime('%Y%m%d-%H%M%S')
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        s = self.state()
        stem = stem or (f"slice_d{s['direction_index']:02d}_t{s['tilt_deg']:04.1f}_"
                        f"z{int(s['z_level_mm']):03d}")
        files = {}
        if window_png:                         # what the user sees, before the fixed export
            win_path = directory / f'{stem}_window.png'
            self.window().grab().save(str(win_path))
            files['window_png'] = win_path
        keep = None
        if fixed_camera and self.drawn.get('slice3d'):
            ax = self.ax3d
            keep = ((ax.elev, ax.azim), (ax.get_xlim3d(), ax.get_ylim3d(), ax.get_zlim3d()))
            self._reset_camera = True
            if self.view_mode == 'layers' and self.sequence is not None and self.sequence.layers:
                self._draw_layers()
            else:
                self._draw_3d()
        sizes = {}
        for name, fig in (('view3d_png', self.fig3d), ('uv_png', self.fig_uv),
                          ('xy_png', self.fig_xy)):
            sizes[name] = fig.get_size_inches().copy()
            fig.set_size_inches(6, 5)           # fixed export size
            p = directory / f'{stem}_{name[:-4]}.png'
            fig.savefig(p, dpi=dpi)
            fig.set_size_inches(*sizes[name], forward=False)
            files[name] = p
        if keep is not None:                    # give the user their camera back
            self.ax3d.view_init(*keep[0])
            self.ax3d.set_xlim3d(*keep[1][0])
            self.ax3d.set_ylim3d(*keep[1][1])
            self.ax3d.set_zlim3d(*keep[1][2])
        for c in self.views.values():
            c.draw_idle()
        out = {'model': self.model_name, 'gui_state': self.gui_state(),
               'displayed_status': self.status_text(),
               'fixed_camera': {'elev_azim_deg': list(DEFAULT_CAMERA),
                                'limits_mm': [list(v) for v in self._default_limits()],
                                'figure_inches': [6, 5], 'dpi': dpi} if fixed_camera else None,
               **self.result.to_json()}
        json_path = directory / f'{stem}.json'
        json_path.write_text(json.dumps(out, indent=1, ensure_ascii=False))
        files['json'] = json_path
        return files
