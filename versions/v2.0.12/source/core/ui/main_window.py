"""Interactive 3D view of the TriPointBed and fixed-level cup head."""
import copy
import json
import math
import os
import re
import sqlite3
import sys
from pathlib import Path
import time
import traceback
import numpy as np
from datetime import datetime
from PySide6.QtCore import QPoint, Qt, QTimer, QSignalBlocker, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QCheckBox, QComboBox,
    QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMainWindow, QPushButton, QSlider, QStackedWidget, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QHeaderView, QMessageBox, QFormLayout, QScrollArea,
    QSizePolicy, QProgressBar, QGroupBox, QToolButton, QPlainTextEdit, QSplitter)
from core.machine import CollisionWorld, MachineSimulator
from core.machine import machine_profiles as mp
from core.machine import profile_store as ps
from core.machine.calibration import calibration_mesh, generate_calibration_path
from core.model_files import find_model, model_directory
from core.ui.calibration_dialog import CalibrationDialog
from core.ui.headless_panel import HeadlessPanel
from core.ui import headless_log, model_jobs, model_log


_CALIBRATION_LOG_INTERVAL = 1000
_PROJECT_ROOT = Path(__file__).resolve().parents[5]
# GUI-01.2: the stored machine / slicing profiles live in the project data root (next to
# logs/, learning_db/, geometry_knowledge/, headless_results/). The application entry
# point passes it; a window made without ``profile_root`` (tests, tools) only has the
# built-in profiles and writes nothing.
DEFAULT_PROFILE_ROOT = _PROJECT_ROOT / 'profiles'
PROFILE_SELECTION_CONTRACT = 'FIVEAXIS_PROFILE_SELECTION_V1'
RECORD_ID_ROLE = Qt.UserRole + 1          # profile_selector: the machine record's ID
PROFILE_SOURCES = {'explicit': 'kifejezett választás (indítási paraméter)',
                   'environment': f'környezeti változó (${mp.PROFILE_ENV})',
                   'default': 'alapértelmezés (nincs mentett választás)',
                   'store': 'mentett választás (profiles/active_profiles.json)',
                   'gui': 'kiválasztva a GUI-ban'}


def _software_version():
    try:
        return (_PROJECT_ROOT / 'VERSION').read_text(encoding='utf-8').strip()
    except OSError:
        return '2.0.12'


try:
    from core.ui.viewport_gl import MachineViewer
except ImportError:
    # Headless test sessions use the cached Matplotlib fallback.
    from core.ui.viewport import MachineViewer


SCREEN_FRACTION = 0.88          # GUI-LAYOUT-01: initial window size / available screen
SLICE_SIDEBAR_PX = 330          # initial width of the slice control sidebar
LOAD_CANCEL_LIMIT_MS = 10000    # GEOMETRY-CLOSEOUT-02: a cancelled STL load may take this long
SCALE_LOG_DELAY_MS = 1000       # RUNTIME-LOG-01: the scale is logged when it stops changing
# GUI-01.1: the pages of the right-hand sidebar, chosen in the top bar
PAGES = {'main': 'MAIN', 'headless': 'HEADLESS', 'results': 'Eredmények'}
RESULTS_LIMIT = 40              # newest result folders listed on the Eredmények page
# GEOMETRY-CLOSEOUT-02: what a failed STL load says about the model (core.model_errors)
LOAD_ERROR_NOTES = {
    'GEOMETRY': 'A modell geometriája miatt nem tölthető be.',
    'INPUT': 'A fájl nem használható STL-fájl.',
    'IO': 'Fájlhiba; a modell geometriájáról nem mond semmit.',
    'STORAGE': 'Tárolási hiba; a modell geometriájáról nem mond semmit.',
    'PROGRAM': 'Váratlan programhiba; a modell geometriájáról nem mond semmit.'}


def _record_log(record):
    """Log fields of a stored profile record (``name`` is taken by the event name)."""
    return {'profile_kind': record.kind, 'profile_id': record.id,
            'profile_name': record.name, 'revision': record.revision}


def _builtin_identity(name):
    """Identity of a built-in machine record when it is first written (shared service)."""
    try:
        return mp.profile_identity(mp.load_active_profile(name))
    except mp.ProfileError:
        return None


class MainWindow(QMainWindow):
    def __init__(self, runtime_log=None, machine_profile=None, profile_root=None):
        super().__init__()
        self.setWindowTitle('FiveAxis Slicer v2.0.12')
        self.resize(1120, 720)          # replaced by fit_to_screen() at the end of __init__
        self.runtime_log = runtime_log
        self.software_version = _software_version()
        # FAST-CUBE-01: every fast cube sample goes to the EVOLVE-01 learning DB
        # and to one JSONL file per run next to the application log.
        self.learning_db_path = Path(os.environ.get('FIVEAXIS_LEARNING_DB') or (
            _PROJECT_ROOT / 'learning_db' / 'fiveaxis_learning.sqlite'))
        log_path = getattr(runtime_log, 'path', None)
        self.detail_log_dir = (Path(log_path).parent if log_path is not None
                               else _PROJECT_ROOT / 'logs')
        self.last_fast_calibration = None
        self.setAcceptDrops(True)
        # Keep the selector available on startup errors. The empty view has
        # no active profile, collision world or mathematical results.
        # GUI-01.2: the stored profiles. The shared rule decides first (explicit argument →
        # $FIVEAXIS_MACHINE_PROFILE); only where it falls to its default does the last
        # selection of the profile store apply. A missing or broken selection is an error.
        self.profile_store = ps.ProfileStore(profile_root,
                                             software_version=self.software_version)
        self.profile_store_error = None
        self.slicing_error = None
        self.slicing_notice = None
        self.active_slicing_record = None
        self._selection, self._selection_error = self._read_profile_selection()
        requested, self.profile_source, record, record_error = \
            self._startup_machine_selection(machine_profile)
        self.profile_error = record_error
        profile = None
        if record_error is None:
            try:
                profile = mp.load_active_profile(requested)
            except mp.ProfileError as exc:
                self.profile_error = str(exc)
        self.requested_profile_name = requested
        self.requested_machine_record = record
        self.active_machine_record = record if profile is not None else None
        self.machine_profile = profile
        self._machine_identity = (mp.profile_identity(profile) if profile is not None
                                  else None)
        self.machine = profile.machine if profile is not None else MachineSimulator()
        self.collision_world = profile.world if profile is not None else None
        self.collision_report = None
        self.collision_report_hypothetical = False
        self._collision_report_override = False
        self.mesh = None
        self._model_stl_path = None
        self._loading_stl_path = None
        # GEOMETRY-INTEGRATION-01: geometry mode of STL loads ('legacy' = unchanged behaviour),
        # the preparation of the current model and the read-only knowledge store lookup
        self.geometry_mode = 'legacy'
        self.geometry_preparation = None
        self._pending_preparation = None
        self.geometry_knowledge_path = (_PROJECT_ROOT / 'geometry_knowledge'
                                        / 'geometry_knowledge.sqlite')
        self._calibration_mesh = None
        self._calibration_path = None
        self._calibration_settings = None
        self._calibration_dialog = None
        self._reset_calibration_progress()
        self.segments = []          # the calibration cube path (cube test only)
        self._job_thread = None
        self._job_worker = None
        self._job_kind = None
        self._job_done = False              # its result or error has been handled
        self._job_started = None            # RUNTIME-LOG-01: perf_counter
        self._logged_scale = 1.0
        self._scale_log_timer = QTimer(self)
        self._scale_log_timer.setSingleShot(True)
        self._scale_log_timer.setInterval(SCALE_LOG_DELAY_MS)
        self._scale_log_timer.timeout.connect(self._log_scale)
        self._close_after_job = False
        self._job_cancel_timer = QTimer(self)
        self._job_cancel_timer.setSingleShot(True)
        self._job_cancel_timer.setInterval(LOAD_CANCEL_LIMIT_MS)
        self._job_cancel_timer.timeout.connect(self._abandon_model_job)
        self.path_timer = QTimer(self)
        self.path_timer.setInterval(50)
        self.path_timer.timeout.connect(self.advance_path)
        self.render_timer = QTimer(self)
        self.render_timer.setInterval(33)  # target 30 FPS, independent of simulation
        self.render_timer.setSingleShot(True)
        self.render_timer.timeout.connect(self.render_pending)
        self._render_pending = True
        self._render_busy = False
        self.follow_world_xy = None
        self.desired_world_position = None
        self.desired_local_position = None
        self.actual_local_position = None
        self.desired_surface_normal = None
        self.desired_orientation = None
        self.actual_bed_orientation = None
        self.orientation_error_deg = None
        self.position_error_mm = None
        self.tracking_valid = None
        # Faulty motion is stored here; playback continues and shows OVERRUN.
        self.fault_log = []
        self._syncing_axes = False
        # GUI-01.1: top bar (STL, MAIN / HEADLESS / Eredmények, Beállítások), the body (left
        # machine-control bar, model preview, right page) and a status strip under it
        root = QWidget(); self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.outer_layout = outer
        layout = QHBoxLayout()
        outer.addLayout(layout, 1)
        self.main_layout = layout
        layout.setContentsMargins(0, 0, 0, 0)
        controls = QVBoxLayout()
        self.profile_group = QGroupBox('Gépprofil')
        profile_layout = QVBoxLayout(self.profile_group)
        # GUI-01.2: one item per stored machine record (ID · name); the item data stays the
        # machine_profiles name, the record ID is in RECORD_ID_ROLE
        self.profile_selector = QComboBox()
        self.profile_selector.setObjectName('machine_profile_selector')
        self._fill_machine_selector()
        self.profile_selector.activated.connect(self._machine_record_chosen)
        profile_layout.addWidget(self.profile_selector)
        self.profile_label = QLabel()
        self.profile_label.setObjectName('machine_profile_limits')
        self.profile_label.setWordWrap(True)
        self.profile_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        profile_layout.addWidget(self.profile_label)
        self._build_klipper_group()
        # GUI-01.1: the left sidebar holds manual machine control only (axes, simulation).
        # Profile and Klipper are in Beállítások → Gép, the headless runs on the HEADLESS
        # page, slicing on the MAIN page (right sidebar).
        # GUI-01.2: the GUI cube tests, the sphere calibration and the headless diagnostic
        # runs are placed in the developer dialog (``_build_developer_dialog``); the old
        # 'Haladó' box and its duplicate 'STL importálása' button (= the top bar's STL
        # selection, the same ``import_stl``) are gone.
        self.reference_plane_preview = None
        self.headless_panel = HeadlessPanel(self, _PROJECT_ROOT)
        self.calibration_button = QPushButton('Kockateszt · élő nézet')
        self.calibration_button.clicked.connect(self.run_calibration_test)
        self.fast_calibration_button = QPushButton('Kockateszt · gyors mérés')
        self.fast_calibration_button.clicked.connect(self.run_fast_calibration_test)
        self.fast_calibration_button.setToolTip(
            'A kijelölt rács összes pontjának kinematikai ellenőrzése.')
        self.fast_calibration_cancel_button = QPushButton('Gyors mérés leállítása')
        self.fast_calibration_cancel_button.clicked.connect(self.cancel_fast_calibration)
        self.fast_calibration_cancel_button.hide()
        self.sphere_fast_button = QPushButton('Gömb STL · gyorskalibráció')
        self.sphere_fast_button.setObjectName('sphere_fast_calibration_button')
        self.sphere_fast_button.clicked.connect(self.start_sphere_fast_calibration)
        self.sphere_fast_status = QLabel()
        self.sphere_fast_status.setWordWrap(True)
        self.sphere_fast_status.hide()
        self._sphere_fast_process = None
        self.calibration_controls = QGroupBox('Kalibrációs kocka beállításai')
        calibration_form = QFormLayout(self.calibration_controls)
        self.calibration_spacing = QComboBox()
        self.calibration_spacing.addItem('5 mm', 5.0)
        self.calibration_spacing.addItem('2 mm', 2.0)
        self.calibration_spacing.addItem('1 mm', 1.0)
        calibration_form.addRow('XY-pontköz', self.calibration_spacing)
        self.calibration_layer_height = self._spin(.1, 10, 2, .5)
        self.calibration_layer_height.setSuffix(' mm')
        calibration_form.addRow('Rétegmagasság', self.calibration_layer_height)
        max_tilt = self.machine.bed.max_tilt
        self.calibration_min_tilt = self._spin(0, max_tilt, 0, .5)
        self.calibration_max_tilt = self._spin(0, max_tilt, 20, .5)
        self.calibration_tilt_step = self._spin(.1, max_tilt, 5, .5)
        self.calibration_azimuth_step = self._spin(1, 120, 30, 5)
        for label, spin in (
            ('Minimum dőlés', self.calibration_min_tilt),
            ('Maximum dőlés', self.calibration_max_tilt),
            ('Dőlési lépés', self.calibration_tilt_step),
            ('Irányszög lépése', self.calibration_azimuth_step),
        ):
            spin.setSuffix(' °')
            calibration_form.addRow(label, spin)
        self.calibration_step_button = QPushButton('Következő minta')
        self.calibration_step_button.clicked.connect(self.step_calibration)
        # The cube settings drive both the headless cube and the GUI cube tests
        # (GUI-01.1: Beállítások → Stratégia).
        self.mesh_scale = self._spin(.01, 10.0, 1.0, .01)       # GUI-01.1: in the top bar
        self.mesh_scale.setSuffix(' ×')
        self.mesh_scale.setObjectName('mesh_scale')
        self.mesh_scale.valueChanged.connect(self._mesh_scale_changed)
        self.mesh_scale_slider = QSlider(Qt.Horizontal)
        self.mesh_scale_slider.setRange(1, 1000)
        self.mesh_scale_slider.setValue(100)
        self.mesh_scale_slider.valueChanged.connect(
            lambda value: self.mesh_scale.setValue(value / 100.0))
        self.view_selector = QComboBox()          # GUI-01.1: Beállítások → Megjelenítés
        self.view_selector.setObjectName('machine_view_selector')
        self.view_selector.addItems(['Munkatér', 'Fej közelről', 'Teljes gép'])
        self.view_selector.setCurrentText('Teljes gép')
        self.start_button = QPushButton('Start')         # GUI cube test playback
        self.start_button.clicked.connect(self.start_path)
        self.pause_button = QPushButton('Pause')
        self.pause_button.clicked.connect(self.pause_path)
        self.stop_button = QPushButton('Stop')
        self.stop_button.clicked.connect(self.stop_path)
        # GUI-01.1: path_status and model_progress in the status strip, target_status and
        # status on the Eredmények page
        self.path_status = QLabel('Kész. A szeletelés a négynézetes munkaterületen történik.')
        self.path_status.setObjectName('path_status')
        self.path_status.setWordWrap(True)
        self.model_progress = QProgressBar()
        self.model_progress.setRange(0, 0)
        self.model_progress.setTextVisible(False)
        self.model_progress.hide()
        self.target_status = QLabel('Célpozíció: —\nTényleges fúvóka: —\n3D pozícióhiba: —\nOrientáció: —\nGépállapot: —')
        self.target_status.setObjectName('target_status')
        self.target_status.setWordWrap(True)
        workspace_x = self.machine.workspace_x
        workspace_y = self.machine.workspace_y
        self.x = self._spin(*workspace_x, self.machine.head.x)
        self.y = self._spin(*workspace_y, self.machine.head.y)
        self.tilt_angle = self._spin(0, max_tilt, 0, .5)
        self.tilt_angle.setDecimals(6)
        self.rotation_angle = self._spin(0, 360, 0, .5)
        self.rotation_angle.setDecimals(6)
        z_min, z_max = self.machine.bed.actuator_limits
        self.bed_spins = [self._spin(z_min, z_max, 0, .1) for _ in range(3)]
        self.z_all = self._spin(z_min, z_max, 0, .1)
        for spin in (*self.bed_spins, self.z_all):
            spin.setDecimals(6)
        self.axis_sliders = {}
        self.axis_spins = {}
        self.axis_table = QTableWidget(8, 3)
        self.axis_table.setHorizontalHeaderLabels(['Tengely', 'Érték', 'Csúszka'])
        self.axis_table.verticalHeader().setVisible(False)
        self.axis_table.setMinimumHeight(315)
        self.axis_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.axis_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.axis_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        controls.addWidget(self._label('Tengelyvezérlés — táblázatból vagy csúszkával'))
        controls.addWidget(self.axis_table)
        axis_specs = [
            ('X', self.x, *workspace_x), ('Y', self.y, *workspace_y),
            ('Z1', self.bed_spins[0], z_min, z_max),
            ('Z2', self.bed_spins[1], z_min, z_max),
            ('Z3', self.bed_spins[2], z_min, z_max),
            ('Z ALL', self.z_all, z_min, z_max),
            ('Dőlés', self.tilt_angle, 0, max_tilt),
            ('Forgás', self.rotation_angle, 0, 360),
        ]
        for row, (name, spin, low, high) in enumerate(axis_specs):
            self._add_axis_row(row, name, spin, low, high)
        update = QPushButton('Szimuláció frissítése'); update.clicked.connect(self.update_scene); controls.addWidget(update)
        self.update_button = update
        self.status = self._label('')
        self.status.setObjectName('simulation_status')
        self.status.setWordWrap(True)
        controls.addStretch()
        sidebar = QWidget()
        sidebar.setLayout(controls)
        sidebar.setFixedWidth(410)
        sidebar_scroll = QScrollArea()
        sidebar_scroll.setFixedWidth(410)
        sidebar_scroll.setWidgetResizable(True)
        sidebar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sidebar_scroll.setWidget(sidebar)
        layout.addWidget(sidebar_scroll, 0)
        self.sidebar_scroll = sidebar_scroll
        self.viewer = MachineViewer(self.machine)
        self.viewer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        # TASK-02.7.6B.VIS-02: one window, 2 × 2 workspace (slice 3D, U–V, XY, machine).
        self._build_quad_workspace(layout)
        self.overrun_label = QLabel('OVERRUN', self)
        self.overrun_label.setStyleSheet(
            'background-color:#c62828;color:white;font-size:10px;'
            'font-weight:bold;padding:1px 6px;border-radius:3px;')
        self.overrun_label.hide()
        layout.setStretch(0, 0)
        layout.setStretch(1, 1)
        self.view_selector.currentTextChanged.connect(self.change_view)
        self.viewer.set_view_preset(self.view_selector.currentText(), self.machine)
        # TASK-02.6.1: the view draws the beam from the collision registry itself.
        self.viewer.set_machine_parts(getattr(self.collision_world, 'component_geometry', None))
        self._apply_profile_to_controls()
        if self.profile_error is not None:
            self._log_event('machine_profile_error', requested=requested,
                            error=self.profile_error)
        else:
            self._log_event('machine_profile_activated', **self._profile_log_fields())
        # Az asztal indításkor üres: a kalibrációs kocka csak a kockateszttel kerül fel.
        self._replace_model(None)
        self.view_selector.setCurrentText('Munkatér')
        self.update_scene()
        self.render_scene()
        self._build_app_bar()                     # GUI-01.1
        self._build_status_strip()
        self._build_settings_dialog()
        self._build_developer_dialog()            # GUI-01.2
        self._apply_startup_slicing()             # GUI-01.2: after the defaults are known
        self._refresh_profile_views()
        self.fit_to_screen()
        self._watch_for_errors()

    # --- machine profile (GUI-PROFILE-01) ---------------------------------------
    def profile_limits(self):
        """The motion limits of the active profile (the single source of truth)."""
        if self.machine_profile is not None:
            return mp.motion_limits(self.machine_profile)

    def profile_report(self):
        """Identity, fingerprints and limits of the active profile (shared service)."""
        if self.machine_profile is not None:
            return mp.profile_report(self.machine_profile, self.machine)

    def _profile_log_fields(self):
        limits = self.profile_limits()
        return {**mp.profile_identity(self.machine_profile, self.machine),
                'profile': limits['profile'],
                'actuator_mm': list(limits['actuator_mm']),
                'workspace_x_mm': list(limits['workspace_x_mm']),
                'workspace_y_mm': list(limits['workspace_y_mm']),
                'max_tilt_deg': limits['max_tilt_deg'],
                'plate_top_above_joints_mm': limits['plate_top_above_joints_mm'],
                'motion_locked': self.profile_error is not None}

    def _motion_allowed(self):
        if self.profile_error is None:
            return True
        self.path_status.setText('Mozgás tiltva: ' + self.profile_error)
        return False

    def _build_quad_workspace(self, layout):
        """TASK-02.7.6B.VIS-02: the 2 × 2 workspace and the compact slice panel.

        Top left: reference plane 3D slicing, top right: U–V contour, bottom left: XY
        projection (model coordinates), bottom right: the existing machine viewer
        (``self.viewer``). The slice controller is embedded (no own window) and owned
        by this window; the main window is the only model source.
        """
        from core.ui.quad_workspace import QuadWorkspace
        from core.ui.reference_plane_preview import VIEW_TITLES, ReferencePlanePreview
        self.model_headless_button = QPushButton('Headless')
        self.model_headless_button.setObjectName('slice_headless')
        self.model_headless_button.clicked.connect(self._run_loaded_stl_headless)
        self.headless_panel.availability_changed.connect(self._refresh_loaded_stl_headless)
        self.reference_plane_preview = ReferencePlanePreview(
            parent=self, profile_identity=(mp.profile_identity(self.machine_profile)
                                           if self.machine_profile is not None else {}),
            max_tilt_deg=float(self.machine.bed.max_tilt),
            export_root=_PROJECT_ROOT / 'headless_results' / 'task_02_07_06b_vis_02',
            import_handler=self.import_stl, headless_button=self.model_headless_button,
            log_handler=self._log_slicing, settings_split=True,       # GUI-01.1
            background_sections=True)                                 # ADAPT-01.6
        self._build_geometry_mode_selector()       # GEOMETRY-INTEGRATION-01
        from core.ui.quad_workspace import LAYOUT_TITLES
        self.quad = QuadWorkspace(VIEW_TITLES)
        for name, view in self.reference_plane_preview.views.items():
            self.quad.panes[name].set_content(view)
        self.quad.panes['machine'].set_content(self.viewer)
        self.quad.maximized_changed.connect(lambda _: self._place_overrun_label())
        bar = QHBoxLayout()
        bar.setContentsMargins(4, 2, 4, 0)
        self.sidebar_toggle = QToolButton()
        self.sidebar_toggle.setObjectName('sidebar_toggle')
        self.sidebar_toggle.setCheckable(True)
        self.sidebar_toggle.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.sidebar_toggle.toggled.connect(self._set_sidebar_visible)
        bar.addWidget(self.sidebar_toggle)
        # GUI-01.2: no separate 'Nézetek' button – every pane's own ⤢ button maximises it and
        # restores the layout (QuadPane.max_button → QuadWorkspace.toggle_maximize)
        # GUI-LAYOUT-01: 1 + 3 (default) or 2 × 2 (GUI-01.1: Beállítások → Megjelenítés)
        self.layout_selector = QComboBox()
        self.layout_selector.setObjectName('layout_selector')
        for key, text in LAYOUT_TITLES.items():
            self.layout_selector.addItem(text, key)
        self.layout_selector.setToolTip('Nézetelrendezés. 1 + 3: kattints egy kis nézetre, '
                                        'és a nagy helyre kerül.')
        self.layout_selector.currentIndexChanged.connect(
            lambda _: self.quad.set_layout_mode(self.layout_selector.currentData()))
        self.quad.layout_changed.connect(self._sync_layout_selector)
        self.slice_sidebar_toggle = QToolButton()
        self.slice_sidebar_toggle.setObjectName('slice_sidebar_toggle')
        self.slice_sidebar_toggle.setCheckable(True)
        self.slice_sidebar_toggle.setChecked(True)
        self.slice_sidebar_toggle.toggled.connect(self.set_slice_sidebar_visible)
        # CONFIG-SYNC-01: what the fourth view is built from (profile, parts, Klipper sync)
        self.machine_model_status = QLabel()
        self.machine_model_status.setObjectName('machine_model_status')
        self.machine_model_status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.machine_model_status.setStyleSheet('color: #555;')
        # never widen the window: short text here, the full part list in the tooltip
        self.machine_model_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.machine_model_status.setMinimumWidth(0)
        bar.addWidget(self.machine_model_status, 1)
        bar.addWidget(self.slice_sidebar_toggle)
        self.slice_sidebar = QScrollArea()
        self.slice_sidebar.setObjectName('slice_sidebar')
        self.slice_sidebar.setWidgetResizable(True)
        self.slice_sidebar.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # the scroll area never clips the panel horizontally (vertical scrolling only)
        self.slice_sidebar.setMinimumWidth(max(
            240, self.reference_plane_preview.minimumSizeHint().width() + 18))
        self.slice_sidebar.setWidget(self.reference_plane_preview)
        # GUI-01.1: the right sidebar is a stack of three pages (MAIN = the slice panel,
        # HEADLESS = the headless runs, Eredmények = machine state and result folders)
        self.headless_page = self._scroll_page('headless_page', self.headless_panel)
        self.results_page = self._scroll_page('results_page', self._build_results_panel())
        self.side_stack = QStackedWidget()
        self.side_stack.setObjectName('side_pages')
        self.side_pages = {'main': self.slice_sidebar, 'headless': self.headless_page,
                           'results': self.results_page}
        for page in self.side_pages.values():
            self.side_stack.addWidget(page)
        self.side_stack.setMinimumWidth(self.slice_sidebar.minimumWidth())
        self.workspace_split = QSplitter(Qt.Horizontal)
        self.workspace_split.setObjectName('workspace_split')
        self.workspace_split.setChildrenCollapsible(False)
        self.workspace_split.addWidget(self.quad)
        self.workspace_split.addWidget(self.side_stack)
        self.workspace_split.setStretchFactor(0, 1)
        self.workspace_split.setStretchFactor(1, 0)
        self._slice_sidebar_width = SLICE_SIDEBAR_PX
        self._workspace_split_sized = False
        self.workspace = QWidget()
        self.workspace.setObjectName('main_workspace')
        box = QVBoxLayout(self.workspace)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        box.addLayout(bar)
        box.addWidget(self.workspace_split, 1)
        layout.addWidget(self.workspace, 1)
        self.set_slice_sidebar_visible(True)
        self._set_sidebar_visible(False)
        self._update_machine_model_status()

    # -- GUI-01.1: top bar, pages, status strip, settings dialog -----------------------
    @staticmethod
    def _scroll_page(name, content):
        """One page of the right sidebar: ``content`` in a vertical scroll area."""
        holder = QWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(4, 4, 4, 4)
        box.addWidget(content)
        box.addStretch(1)
        page = QScrollArea()
        page.setObjectName(name)
        page.setWidgetResizable(True)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        page.setWidget(holder)
        return page

    def _build_app_bar(self):
        """STL selection and scale, the three pages and the settings dialog, in one row."""
        pv = self.reference_plane_preview
        bar = QWidget()
        bar.setObjectName('app_bar')
        row = QHBoxLayout(bar)
        row.setContentsMargins(6, 4, 6, 2)
        row.setSpacing(6)
        self.stl_button = pv.load_button          # the same button and the same import path
        self.stl_button.setText('STL kiválasztása…')
        self.stl_button.setToolTip('STL-fájl megnyitása (ráhúzással is). A betöltés a háttérben '
                                   'fut, a beállított geometria-móddal.')
        row.addWidget(self.stl_button)
        self.model_title = QLabel('Nincs modell')
        self.model_title.setObjectName('model_title')
        self.model_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.model_title.setMinimumWidth(0)
        self.model_title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.model_title, 1)
        row.addWidget(self.model_cancel_button)
        row.addWidget(QLabel('Méret'))
        row.addWidget(self.mesh_scale)
        self.mesh_scale_slider.setFixedWidth(100)
        row.addWidget(self.mesh_scale_slider)
        line = QFrame()
        line.setFrameShape(QFrame.VLine)
        line.setFrameShadow(QFrame.Sunken)
        row.addWidget(line)
        self.page_buttons = {}
        self.page_group = QButtonGroup(self)
        self.page_group.setExclusive(True)
        tips = {'main': 'Szeletelés a GUI-ban: referenciasík, rétegsorozat, léptetés, export.',
                'headless': 'Headless futások az aktív gépprofillal (külön folyamatban).',
                'results': 'Gépállapot és a legutóbbi eredménymappák.'}
        for key, text in PAGES.items():
            button = QToolButton()
            button.setObjectName(f'page_{key}')
            button.setText(text)
            button.setCheckable(True)
            button.setToolTip(tips[key])
            button.setToolButtonStyle(Qt.ToolButtonTextOnly)
            button.clicked.connect(lambda _=False, k=key: self.show_page(k))
            self.page_group.addButton(button)
            self.page_buttons[key] = button
            row.addWidget(button)
        self.settings_button = QPushButton('Beállítások…')
        self.settings_button.setObjectName('settings_button')
        self.settings_button.setToolTip('Gép, extrudálás, rétegek, stratégia, megjelenítés, '
                                        'tudás, hálózat; mentés és betöltés.')
        self.settings_button.clicked.connect(lambda: self.open_settings())
        # GUI-01.2: the active machine and slicing profile (ID · name · revision)
        self.profile_badge = QLabel()
        self.profile_badge.setObjectName('profile_badge')
        self.profile_badge.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.profile_badge.setMinimumWidth(0)
        self.profile_badge.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.profile_badge, 1)
        row.addWidget(self.settings_button)
        self.developer_button = QToolButton()
        self.developer_button.setObjectName('developer_button')
        self.developer_button.setText('Fejlesztő…')
        self.developer_button.setToolTip('Fejlesztői eszközök: GUI-kockateszt, gömbkalibráció, '
                                         'headless diagnosztika (GUI-01.2).')
        self.developer_button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.developer_button.clicked.connect(lambda: self.open_developer_tools())
        row.addWidget(self.developer_button)
        self.app_bar = bar
        self.outer_layout.insertWidget(0, bar)
        self.page_buttons['main'].setChecked(True)
        self._sync_reference_plane_model()

    def _build_status_strip(self):
        strip = QWidget()
        strip.setObjectName('status_strip')
        row = QHBoxLayout(strip)
        row.setContentsMargins(6, 2, 6, 4)
        self.path_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.path_status.setMinimumWidth(0)
        self.path_status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.path_status, 1)
        self.model_progress.setFixedWidth(160)
        row.addWidget(self.model_progress)
        self.status_strip = strip
        self.outer_layout.addWidget(strip)

    def show_page(self, name):
        """Show one page of the right sidebar (MAIN, HEADLESS or Eredmények)."""
        page = self.side_pages[name]
        self.side_stack.setCurrentWidget(page)
        buttons = getattr(self, 'page_buttons', None)
        if buttons:
            buttons[name].setChecked(True)
        if self.side_stack.isHidden():
            self.set_slice_sidebar_visible(True)
        if name == 'results':
            self.refresh_results()
        return page

    def current_page(self):
        for name, page in self.side_pages.items():
            if self.side_stack.currentWidget() is page:
                return name

    def _build_results_panel(self):
        panel = QWidget()
        panel.setObjectName('results_panel')
        box = QVBoxLayout(panel)
        box.setContentsMargins(0, 0, 0, 0)
        state = QGroupBox('Gépállapot')
        state_box = QVBoxLayout(state)
        state_box.addWidget(self.target_status)
        state_box.addWidget(self.status)
        box.addWidget(state)
        files = QGroupBox('Eredménymappák (a legújabb elöl)')
        files_box = QVBoxLayout(files)
        self.results_list = QListWidget()
        self.results_list.setObjectName('results_list')
        self.results_list.setMinimumHeight(220)
        self.results_list.itemActivated.connect(lambda _: self.open_selected_result())
        files_box.addWidget(self.results_list)
        row = QHBoxLayout()
        self.results_refresh_button = QPushButton('Frissítés')
        self.results_refresh_button.setObjectName('results_refresh')
        self.results_refresh_button.clicked.connect(self.refresh_results)
        self.results_open_button = QPushButton('Megnyitás')
        self.results_open_button.setObjectName('results_open')
        self.results_open_button.clicked.connect(self.open_selected_result)
        row.addWidget(self.results_refresh_button)
        row.addWidget(self.results_open_button)
        files_box.addLayout(row)
        note = QLabel('Headless futások, metszet- és rétegexportok mappái. Csak olvasás: a lap '
                      'semmit nem töröl és nem ír.')
        note.setWordWrap(True)
        note.setStyleSheet('color: #555;')
        files_box.addWidget(note)
        box.addWidget(files)
        self.headless_panel.availability_changed.connect(
            lambda *_: self.refresh_results() if self.current_page() == 'results' else None)
        return panel

    def result_roots(self):
        pv = self.reference_plane_preview
        return [('Headless', self.headless_panel.results_root, 2),
                ('Metszetexport', getattr(pv, 'export_root', None), 1),
                ('Rétegexport', getattr(pv, 'layer_export_root', None), 1)]

    def refresh_results(self):
        """List the newest result folders (read only). Returns the number of entries."""
        entries = []
        for title, root, depth in self.result_roots():
            if root is None or not Path(root).is_dir():
                continue
            level = [Path(root)]
            for _ in range(depth):
                level = [c for p in level for c in sorted(p.iterdir())
                         if c.is_dir() and not c.name.startswith('.')]
            for path in level:
                try:
                    entries.append((path.stat().st_mtime, title, path,
                                    path.relative_to(root)))
                except OSError:
                    continue
        entries.sort(key=lambda e: e[0], reverse=True)
        self.results_list.clear()
        for mtime, title, path, short in entries[:RESULTS_LIMIT]:
            item = QListWidgetItem(
                f'{datetime.fromtimestamp(mtime):%Y-%m-%d %H:%M} · {title} · {short}')
            item.setData(Qt.UserRole, str(path))
            item.setToolTip(str(path))
            self.results_list.addItem(item)
        if not entries:
            item = QListWidgetItem('Még nincs eredmény.')
            item.setFlags(Qt.NoItemFlags)
            self.results_list.addItem(item)
        self.results_open_button.setEnabled(bool(entries))
        return len(entries)

    def open_selected_result(self):
        item = self.results_list.currentItem()
        path = item.data(Qt.UserRole) if item is not None else None
        if path and Path(path).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            return path
        return None

    def open_settings(self, tab=None):
        dialog = self.settings_dialog
        if tab is not None:
            from core.ui.settings_dialog import TABS
            dialog.tabs.setCurrentIndex([k for k, _ in TABS].index(tab))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def _build_settings_dialog(self):
        """GUI-01.1: the existing parameters, by subject, in seven tabs (save / load)."""
        from core.ui.settings_dialog import Setting as S, SettingsDialog
        pv = self.reference_plane_preview
        hp = self.headless_panel
        d = SettingsDialog(self, settings_dir=_PROJECT_ROOT)
        # Gép
        d.register(S('machine_profile', 'machine', 'Gépprofil', self.profile_selector,
                     'profile', 'bal oldalsáv · Gépprofil',
                     'kinematika, ütközési világ, szeletelés (profilazonosító), headless --profile'))
        d.add_widget('machine', self.profile_group)
        d.add_widget('machine', self.klipper_group)
        d.add_note('machine', 'A Klipper printer.cfg beolvasása egy művelet (csak olvasás, '
                   'összevetés az aktív profillal); a beállításfájl nem tartalmazza.')
        # Extrudálás
        d.add_group('extrusion', 'Szál és túlnyúlás (rétegsorozat)', [
            S('extrusion_width_mm', 'extrusion', 'Extrudálási szélesség',
              pv.extrusion_width_spin, 'float',
              'jobb oldalsáv · Rétegnézet és extrudálási paraméterek',
              'rétegsorozat: ExtrusionParams, névleges túlnyúlás'),
            S('layer_height_mm', 'extrusion', 'Rétegmagasság', pv.layer_height_spin, 'float',
              'jobb oldalsáv · Rétegnézet és extrudálási paraméterek',
              'rétegsorozat: ExtrusionParams, névleges túlnyúlás'),
            S('max_overhang_pct', 'extrusion', 'Max. túlnyúlás', pv.overhang_spin, 'int',
              'jobb oldalsáv · Rétegnézet és extrudálási paraméterek',
              'rétegsorozat: ExtrusionParams (30 %-os szabály, a gyárthatóságot nem értékeli)'),
            pv.overhang_label], name='settings_extrusion')
        d.add_note('extrusion', 'A headless pályatervezés (SLICE-TRIAL: 0,4 mm szál, 1,75 mm '
                   'filament, 20 % kitöltés, állandó sebességek) saját alapértékekkel dolgozik; '
                   'ezeket a GUI még nem állítja.')
        # Rétegek
        d.add_group('layers', 'Rétegsorozat', [
            S('sequence_mode', 'layers', 'Rétegsorozat', pv.seq_mode, 'choice',
              'jobb oldalsáv · Rétegsorozat', 'Rétegek generálása (SequenceParams.mode)'),
            S('s2_preset', 'layers', 'S2-ütemezés', pv.s2_preset, 'choice',
              'jobb oldalsáv · Rétegsorozat', 'Rétegek generálása (SequenceParams.s2_preset)'),
            S('sequence_step_mm', 'layers', 'Lépésköz', pv.seq_step_spin, 'float',
              'jobb oldalsáv · Rétegsorozat',
              'Rétegek generálása (vizualizációs metszetköz, nem gyártási rétegvastagság)'),
            S('max_layers', 'layers', 'Max. réteg (0 = auto)', pv.max_layers_spin, 'int',
              'jobb oldalsáv · Rétegsorozat', 'Rétegek generálása (SequenceParams.max_layers)'),
        ], name='settings_layers')
        d.add_note('layers', 'Az S1/S2 iránya és dőlése a MAIN lap Irány és Dőlés mezőjéből '
                   'jön; a generálás és az aktív réteg is ott van.')
        # Stratégia
        d.add_group('strategy', 'Geometria', [
            S('geometry_mode', 'strategy', 'Geometria-mód', self.geometry_mode_combo, 'choice',
              'jobb oldalsáv · Modell és referenciasík',
              'STL-betöltés előfeldolgozása, metszet-érvényesség, headless STL --geometry-mode'),
        ], name='settings_geometry')
        calibration = (
            ('calibration_spacing_mm', 'XY-pontköz', self.calibration_spacing, 'choice'),
            ('calibration_layer_height_mm', 'Rétegmagasság', self.calibration_layer_height,
             'float'),
            ('calibration_min_tilt_deg', 'Minimum dőlés', self.calibration_min_tilt, 'float'),
            ('calibration_max_tilt_deg', 'Maximum dőlés', self.calibration_max_tilt, 'float'),
            ('calibration_tilt_step_deg', 'Dőlési lépés', self.calibration_tilt_step, 'float'),
            ('calibration_azimuth_step_deg', 'Irányszög lépése', self.calibration_azimuth_step,
             'float'))
        for key, label, widget, kind in calibration:
            d.register(S(key, 'strategy', label, widget, kind,
                         'bal oldalsáv · Headless futtatás · Kalibrációs kocka beállításai',
                         'kalibrációs kocka: headless futás és GUI-kockateszt'))
        d.add_widget('strategy', self.calibration_controls)
        form = hp.options_form                    # the run size stays on the HEADLESS page
        for widget in (hp.collision, hp.clearance):
            taken = form.takeRow(widget)
            label = taken.labelItem.widget() if taken.labelItem is not None else None
            if label is not None:                 # hidden at once: deleteLater may wait
                label.hide()
                label.setParent(None)
                label.deleteLater()
        d.add_group('strategy', 'Headless ellenőrzés', [
            S('headless_collision', 'strategy', 'Ütközésvizsgálat', hp.collision, 'choice',
              'bal oldalsáv · Headless futtatás', 'headless --collision'),
            S('headless_stl_clearance_mm', 'strategy', 'STL ráhagyás', hp.clearance, 'float',
              'bal oldalsáv · Headless futtatás', 'headless STL --stl-clearance'),
        ], name='settings_headless')
        # Megjelenítés
        d.add_group('rendering', 'Elrendezés és gépnézet', [
            S('view_layout', 'rendering', 'Nézetelrendezés', self.layout_selector, 'choice',
              'munkaterület-sáv', 'négynézetes munkaterület (1 + 3 / 2 × 2)'),
            S('machine_view', 'rendering', '3D gépnézet', self.view_selector, 'text',
              'bal oldalsáv · 3D nézet', 'gépnézet kameraállása'),
        ], name='settings_layout')
        display = [
            ('show_contour', 'Kontúr', pv.show_contour),
            ('show_plane', 'Sík', pv.show_plane),
            ('show_normal', 'Normálvektor', pv.show_normal),
            ('show_neighbours', 'Előző/következő sík', pv.show_neighbours),
            ('show_rose', '72 irány', pv.show_rose)]
        rows = [S(key, 'rendering', label, widget, 'bool', 'jobb oldalsáv · Megjelenítés',
                  'szeletnézetek (3D, U–V, XY)') for key, label, widget in display]
        rows += [
            S('layer_display', 'rendering', 'Rétegnézet', pv.layer_display, 'choice',
              'jobb oldalsáv · Rétegnézet és extrudálási paraméterek', 'rétegek rajzolása'),
            S('show_invalid_layers', 'rendering', 'Hibás rétegek kiemelése', pv.show_invalid,
              'bool', 'jobb oldalsáv · Rétegnézet és extrudálási paraméterek',
              'rétegek rajzolása'),
            S('show_prev_projection', 'rendering', 'Előző réteg vetülete (U–V)',
              pv.show_prev_projection, 'bool',
              'jobb oldalsáv · Rétegnézet és extrudálási paraméterek', 'U–V nézet'),
            S('stl_opacity_pct', 'rendering', 'STL átlátszóság', pv.stl_alpha_spin, 'int',
              'jobb oldalsáv · Rétegnézet és extrudálási paraméterek', '3D szeletnézet')]
        d.add_group('rendering', 'Szeletnézetek', rows, name='settings_slice_views')
        d.add_note('rendering', 'Új megjelenítés és pályamegjelenítés még nincs; itt csak a '
                   'meglévő nézetek beállításai vannak.')
        # Tudás
        store = QLabel(str(self.geometry_knowledge_path))
        learning = QLabel(str(self.learning_db_path))
        for label in (store, learning):
            label.setWordWrap(True)
            label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        d.add_group('knowledge', 'Geometriai tudástár', [
            S('geometry_collect', 'knowledge', 'Geometriai tudás gyűjtése',
              self.geometry_collect, 'bool', 'jobb oldalsáv · Modell és referenciasík',
              'STL-betöltés, elutasított STL, kész rétegsorozat → tudástár (csak bekapcsolva)'),
            ('Tudástár', store), ('Tanuló-adatbázis', learning)], name='settings_knowledge')
        d.add_note('knowledge', 'Kikapcsolt gyűjtésnél a tudástárat a GUI csak olvassa. A '
                   'tanuló-adatbázisba a gyors kockamérés ír; az útvonalak itt nem állíthatók.')
        # Hálózat
        d.add_note('network', 'Hálózati funkció (távoli gép, Klipper/Moonraker-kapcsolat) még '
                   'nincs, ezért ezen a lapon nincs beállítás. A Klipper-konfiguráció a Gép '
                   'lapon fájlból olvasható be.', name='network_note')
        d.finish()
        self.settings_dialog = d
        self._build_profile_controls()            # GUI-01.2
        return d

    # -- GUI-01.2: stored machine and slicing profiles ------------------------------------
    def _read_profile_selection(self):
        """(selection, error) of profiles/active_profiles.json; writes missing built-ins."""
        store = self.profile_store
        if not store.writable:
            return None, None
        try:
            created = store.ensure_layout(identity_of=_builtin_identity)
        except (ps.ProfileStoreError, OSError) as exc:
            self.profile_store_error = f'A profiltár nem hozható létre: {exc}'
            return None, None
        if created:
            self._log_event('profile_store_created', root=str(store.root),
                            paths=[str(p) for p in created])
        try:
            return store.read_active(), None
        except ps.ProfileStoreError as exc:
            return None, str(exc)

    def _startup_machine_selection(self, explicit):
        """(machine_profiles name, source, record, error) of the machine to start with.

        The shared rule of ``machine_profiles`` decides (explicit argument → environment);
        only its default is replaced by the stored selection. A selected record that is
        missing or invalid, or an unreadable selection file, is an error: no other machine.
        """
        name, source = mp.resolve_profile_selection(explicit)
        store = self.profile_store
        if source != mp.SELECTED_DEFAULT:
            return name, source, store.machine_record_for(name), None
        if self._selection_error is not None:
            return name, 'store', None, ('A mentett profilválasztás hibás, ezért nincs aktív '
                                         f'gépprofil: {self._selection_error}')
        rid = (self._selection or {}).get('machine_id')
        if rid is None:
            return name, source, store.machine_record_for(name), None
        try:
            record = store.get(ps.MACHINE, rid)
        except ps.ProfileStoreError as exc:
            return f'gépprofil {rid}', 'store', None, (
                f'A kiválasztott gépprofil ({rid}) nem használható: {exc}')
        return record.machine_profile, 'store', record, None

    def _apply_startup_slicing(self):
        """The stored slicing selection, after the dialog knows the start-up values."""
        if self._selection_error is not None:
            self.slicing_error = ('A mentett profilválasztás hibás, ezért nincs aktív '
                                  f'szeletelési profil: {self._selection_error}')
            return
        rid = (self._selection or {}).get('slicing_id') or ps.DEFAULT_ID
        try:
            record = self.profile_store.get(ps.SLICING, rid)
        except ps.ProfileStoreError as exc:
            self.slicing_error = f'A kiválasztott szeletelési profil ({rid}) nem használható: {exc}'
            return
        error = self._apply_slicing_values(record)
        if error is not None:
            self.slicing_error = f'A(z) {record.label()} szeletelési profil nem alkalmazható: {error}'
            return
        self.active_slicing_record = record
        if record.values is not None:
            self._log_event('slicing_profile_activated', **_record_log(record))

    def _apply_slicing_values(self, record):
        """Apply a slicing record (all or nothing); the error text or None."""
        from core.ui.settings_dialog import SettingsError
        d = self.settings_dialog
        values = record.values if record.values is not None else d.default_slicing_values()
        try:
            d.apply_values(values)
        except SettingsError as exc:
            return str(exc)
        self._update_slicing_notice(record)
        return None

    def _update_slicing_notice(self, record):
        ref = record.machine_ref if record is not None else None
        active = self.active_machine_record
        self.slicing_notice = None
        if ref and self.machine_profile is not None and (
                ref.get('machine_profile') != self.machine_profile.name
                or (active is not None and ref.get('id') not in (None, active.id))):
            self.slicing_notice = (f'A(z) {record.label()} a(z) {ref.get("id") or "?"} · '
                                   f'{ref.get("machine_profile")} géphez készült; az aktív gép: '
                                   + (active.label() if active else self.machine_profile.name))

    def _profile_failure(self, message):
        self.path_status.setText(message)
        dialog = getattr(self, 'settings_dialog', None)
        if dialog is not None:
            dialog.status.setText(message)
        self._log_event('profile_action_failed', message=message)
        self._refresh_profile_views()
        return False

    def _persist_selection(self):
        """Write the selected record IDs (atomic). A launch override is never saved."""
        store = self.profile_store
        if not store.writable:
            return None
        machine = (self.active_machine_record.id if self.active_machine_record is not None
                   and self.profile_source not in (mp.SELECTED_EXPLICIT,
                                                   mp.SELECTED_ENVIRONMENT) else None)
        slicing = self.active_slicing_record.id if self.active_slicing_record else None
        if machine is None or slicing is None:      # keep the saved ID of the other side
            try:
                saved = store.read_active() or {}
            except ps.ProfileStoreError:
                saved = {}
            machine = machine or saved.get('machine_id')
            slicing = slicing or saved.get('slicing_id')
        try:
            store.write_active(machine, slicing)
        except (ps.ProfileStoreError, OSError) as exc:
            self.profile_store_error = f'A profilválasztás nem menthető: {exc}'
            self.path_status.setText(self.profile_store_error)
            return False
        kept = getattr(store, 'kept_invalid_selection', None)
        if kept is not None:
            self._log_event('profile_selection_invalid_kept', path=str(kept))
            self.path_status.setText(f'A hibás profilválasztás megőrizve: {kept.name}')
        self._selection = {'machine_id': machine, 'slicing_id': slicing}
        self._selection_error = None
        return True

    def slicing_modified(self):
        """True if the settings differ from the active slicing record's stored values."""
        record = self.active_slicing_record
        dialog = getattr(self, 'settings_dialog', None)
        if record is None or dialog is None:
            return False
        expected = record.values if record.values is not None else \
            dialog.default_slicing_values()
        from core.ui.settings_dialog import RETIRED_KEYS
        current = dialog.slicing_values()
        return any(current.get(k) != v for k, v in expected.items() if k not in RETIRED_KEYS)

    def _machine_ref(self):
        if self.machine_profile is None:
            return None
        record = self.active_machine_record
        return {'id': record.id if record is not None else None,
                'machine_profile': self.machine_profile.name}

    def profile_selection(self):
        """GUI-01.2: the active stored profiles (IDs, names, revisions; JSON-safe)."""
        m, s = self.active_machine_record, self.active_slicing_record
        return {'contract': PROFILE_SELECTION_CONTRACT,
                'machine': None if self.machine_profile is None else {
                    'id': m.id if m else None, 'name': m.name if m else None,
                    'revision': m.revision if m else None,
                    'machine_profile': self.machine_profile.name,
                    'source': self.profile_source},
                'slicing': None if s is None else {**s.summary(),
                                                   'modified': self.slicing_modified()},
                'store': str(self.profile_store.root) if self.profile_store.writable else None}

    def profile_snapshot(self):
        """GUI-01.2: the validated machine snapshot shared by MAIN, the GUI-launched HEADLESS
        runs and layer generation: the selection and the identity taken at activation."""
        if self.machine_profile is None or self._machine_identity is None:
            return None
        return {**self.profile_selection(), 'identity': dict(self._machine_identity)}

    # machine records -----------------------------------------------------------------
    def _fill_machine_selector(self):
        selector = self.profile_selector
        with QSignalBlocker(selector):
            selector.clear()
            for record in self.profile_store.records(ps.MACHINE):
                selector.addItem(record.label(), record.machine_profile)
                index = selector.count() - 1
                selector.setItemData(index, record.id, RECORD_ID_ROLE)
                selector.setItemData(
                    index, f'{record.label()} · revízió {record.revision} · machine_profiles: '
                    f'{record.machine_profile}' + (' · védett' if record.protected else ''),
                    Qt.ToolTipRole)
        self._machine_store_problems = list(self.profile_store.problems)
        self._select_machine_item()

    def _select_machine_item(self):
        selector = self.profile_selector
        index = -1
        if self.machine_profile is not None:
            record = self.active_machine_record
            if record is not None:
                index = next((i for i in range(selector.count())
                              if selector.itemData(i, RECORD_ID_ROLE) == record.id), -1)
            if index < 0:
                index = selector.findData(self.machine_profile.name)
        with QSignalBlocker(selector):
            selector.setCurrentIndex(index)

    def _machine_record_chosen(self, index):
        rid = self.profile_selector.itemData(index, RECORD_ID_ROLE)
        if rid is None:
            return self.set_machine_profile(self.profile_selector.itemData(index))
        return self.set_machine_record(rid)

    def _validated_identity(self, name):
        """Identity of a machine_profiles name from the shared service (ProfileError)."""
        if self.machine_profile is not None and name == self.machine_profile.name:
            return dict(self._machine_identity)
        return mp.profile_identity(mp.load_active_profile(name))

    def create_machine_record(self, name, machine_profile, description=''):
        """A new machine record naming a machine_profiles profile (validated by it)."""
        try:
            identity = self._validated_identity(machine_profile)
            record = self.profile_store.create(ps.MACHINE, name, {
                'machine_profile': machine_profile, 'description': description or '',
                'identity_at_save': identity})
        except (mp.ProfileError, ps.ProfileStoreError, OSError) as exc:
            return self._profile_failure(f'A gépprofil nem hozható létre: {exc}')
        self._log_event('machine_record_created', **_record_log(record),
                        machine_profile=machine_profile)
        self._profile_message(f'Létrehozva: {record.label()} (válaszd ki a listából).')
        return record

    def duplicate_machine_record(self, name):
        record = self.active_machine_record
        if record is None:
            return self._profile_failure('Nincs aktív gépprofil-rekord a duplikáláshoz.')
        try:
            new = self.profile_store.duplicate(ps.MACHINE, record.id, name)
        except (ps.ProfileStoreError, OSError) as exc:
            return self._profile_failure(f'A duplikálás nem sikerült: {exc}')
        self._log_event('machine_record_created', **_record_log(new),
                        derived_from=record.id)
        self._profile_message(f'Duplikálva: {new.label()} (válaszd ki a listából).')
        return new

    def edit_machine_record(self, rid, *, name=None, machine_profile=None, description=None):
        """Explicit save of a machine record (new revision; protected records refused)."""
        try:
            current = self.profile_store.get(ps.MACHINE, rid)
            base = machine_profile or current.machine_profile
            changes = {'machine_profile': base,
                       'identity_at_save': self._validated_identity(base)}
            if description is not None:
                changes['description'] = description
            record = self.profile_store.save(ps.MACHINE, rid, current.revision, name=name,
                                             changes=changes)
        except (mp.ProfileError, ps.ProfileStoreError, OSError) as exc:
            return self._profile_failure(f'A gépprofil nem menthető: {exc}')
        self._log_event('machine_record_saved', **_record_log(record), machine_profile=base)
        active = self.active_machine_record
        if active is not None and active.id == rid:
            if base != self.machine_profile.name:
                self._switch_machine(base, record)
            else:
                self.active_machine_record = record
        self._profile_message(f'Mentve: {record.label()} · revízió {record.revision}.')
        return record

    # slicing records -----------------------------------------------------------------
    def set_slicing_record(self, rid):
        """Activate a stored slicing profile: its values, all or nothing."""
        try:
            record = self.profile_store.get(ps.SLICING, rid)
        except ps.ProfileStoreError as exc:
            return self._profile_failure(f'Szeletelési profil nem választható: {exc}')
        error = self._apply_slicing_values(record)
        if error is not None:
            return self._profile_failure(f'A(z) {record.label()} nem alkalmazható, a beállítások '
                                         f'nem változtak: {error}')
        self.active_slicing_record = record
        self.slicing_error = None
        self._persist_selection()
        self._log_event('slicing_profile_activated', **_record_log(record))
        self._log_event('profile_selection_changed', **self.profile_selection())
        self._profile_message(f'Szeletelési profil: {record.label()} · revízió {record.revision}.')
        return True

    def save_slicing_profile(self):
        """Explicit save of the current settings into the active slicing record."""
        record = self.active_slicing_record
        if record is None:
            return self._profile_failure('Nincs aktív szeletelési profil; mentsd új profilként.')
        try:
            new = self.profile_store.save(ps.SLICING, record.id, record.revision, changes={
                'values': self.settings_dialog.slicing_values(),
                'machine_ref': self._machine_ref()})
        except (ps.ProfileStoreError, OSError) as exc:
            return self._profile_failure(f'A szeletelési profil nem menthető: {exc}')
        self.active_slicing_record = new
        self._update_slicing_notice(new)
        self._log_event('slicing_profile_saved', **_record_log(new))
        self._profile_message(f'Mentve: {new.label()} · revízió {new.revision}.')
        return new

    def save_slicing_profile_as(self, name):
        """The current settings as a new slicing record, which becomes the active one."""
        store = self.profile_store
        try:
            new = store.create(ps.SLICING, name, store.slicing_body(
                self.settings_dialog.slicing_values(), self._machine_ref(),
                derived_from=(self.active_slicing_record.summary()
                              if self.active_slicing_record else None)))
        except (ps.ProfileStoreError, OSError) as exc:
            return self._profile_failure(f'A szeletelési profil nem hozható létre: {exc}')
        self.active_slicing_record = new
        self.slicing_error = None
        self._update_slicing_notice(new)
        self._persist_selection()
        self._log_event('slicing_profile_saved', **_record_log(new))
        self._profile_message(f'Új szeletelési profil: {new.label()} (aktív).')
        return new

    def duplicate_slicing_profile(self, name):
        record = self.active_slicing_record
        if record is None:
            return self._profile_failure('Nincs aktív szeletelési profil a duplikáláshoz.')
        try:
            new = self.profile_store.duplicate(ps.SLICING, record.id, name)
        except (ps.ProfileStoreError, OSError) as exc:
            return self._profile_failure(f'A duplikálás nem sikerült: {exc}')
        self._log_event('slicing_profile_saved', **_record_log(new), derived_from=record.id)
        self._profile_message(f'Duplikálva a tárolt értékekkel: {new.label()} (válaszd ki a '
                              'listából).')
        return new

    def rename_slicing_profile(self, name):
        record = self.active_slicing_record
        if record is None:
            return self._profile_failure('Nincs aktív szeletelési profil.')
        try:
            new = self.profile_store.save(ps.SLICING, record.id, record.revision, name=name)
        except (ps.ProfileStoreError, OSError) as exc:
            return self._profile_failure(f'Az átnevezés nem sikerült: {exc}')
        self.active_slicing_record = new
        self._log_event('slicing_profile_saved', **_record_log(new))
        self._profile_message(f'Átnevezve: {new.label()} · revízió {new.revision}.')
        return new

    def import_slicing_profile(self, path, name=None):
        """A FIVEAXIS_GUI_SETTINGS_V1 file as a new slicing record (the file is only read)."""
        try:
            record = self.profile_store.import_settings_file(path, name)
        except (ps.ProfileStoreError, OSError) as exc:
            return self._profile_failure(f'Az importálás nem sikerült: {exc}')
        self._log_event('slicing_profile_imported', **_record_log(record), path=str(path))
        self._profile_message(f'Importálva: {record.label()} (válaszd ki a listából).')
        return record

    def _profile_message(self, text):
        self.path_status.setText(text)
        dialog = getattr(self, 'settings_dialog', None)
        if dialog is not None:
            dialog.status.setText(text)
        self._refresh_profile_views()

    def _fill_slicing_selector(self):
        selector = self.slicing_selector
        with QSignalBlocker(selector):
            selector.clear()
            for record in self.profile_store.records(ps.SLICING):
                selector.addItem(record.label(), record.id)
                selector.setItemData(selector.count() - 1,
                                     f'{record.label()} · revízió {record.revision}'
                                     + (' · védett' if record.protected else ''),
                                     Qt.ToolTipRole)
            record = self.active_slicing_record
            selector.setCurrentIndex(selector.findData(record.id) if record else -1)
        self._slicing_store_problems = list(self.profile_store.problems)

    def _slicing_chosen(self, index):
        rid = self.slicing_selector.itemData(index)
        record = self.active_slicing_record
        if rid is None or (record is not None and rid == record.id
                           and not self.slicing_modified()):
            return None
        if self.slicing_modified() and self.isVisible() and QMessageBox.question(
                self.settings_dialog, 'Szeletelési profil',
                'A nem mentett módosítások elvesznek. Folytatod?') != QMessageBox.Yes:
            self._fill_slicing_selector()
            return False
        return self.set_slicing_record(rid)

    # dialogs of the profile buttons (tests replace these two) ------------------------------
    def _ask_text(self, title, label, text=''):
        value, ok = QInputDialog.getText(self.settings_dialog, title, label,
                                         QLineEdit.Normal, text)
        return value if ok else None

    def _ask_machine_fields(self, title, name='', machine_profile=None, description=''):
        dialog = QDialog(self.settings_dialog)
        dialog.setWindowTitle(title)
        form = QFormLayout(dialog)
        name_edit = QLineEdit(name)
        base = QComboBox()
        for key in mp.PROFILES:
            base.addItem(key, key)
        base.setCurrentIndex(max(0, base.findData(machine_profile or mp.DEFAULT_PROFILE)))
        note = QLineEdit(description)
        form.addRow('Név', name_edit)
        form.addRow('Gépprofil (machine_profiles)', base)
        form.addRow('Megjegyzés', note)
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(dialog.accept)
        box.rejected.connect(dialog.reject)
        form.addRow(box)
        if dialog.exec() != QDialog.Accepted:
            return None
        return {'name': name_edit.text(), 'machine_profile': base.currentData(),
                'description': note.text()}

    def _new_machine_clicked(self):
        fields = self._ask_machine_fields('Új gépprofil')
        if fields:
            self.create_machine_record(fields['name'], fields['machine_profile'],
                                       fields['description'])

    def _duplicate_machine_clicked(self):
        record = self.active_machine_record
        name = self._ask_text('Gépprofil duplikálása', 'Az új profil neve:',
                              f'{record.name} (másolat)' if record else '')
        if name is not None:
            self.duplicate_machine_record(name)

    def _edit_machine_clicked(self):
        record = self.active_machine_record
        if record is None:
            return
        fields = self._ask_machine_fields('Gépprofil szerkesztése', record.name,
                                          record.machine_profile,
                                          record.data.get('description') or '')
        if fields:
            self.edit_machine_record(record.id, name=fields['name'],
                                     machine_profile=fields['machine_profile'],
                                     description=fields['description'])

    def _save_slicing_as_clicked(self):
        name = self._ask_text('Mentés új szeletelési profilként', 'A profil neve:')
        if name is not None:
            self.save_slicing_profile_as(name)

    def _duplicate_slicing_clicked(self):
        record = self.active_slicing_record
        name = self._ask_text('Szeletelési profil duplikálása', 'Az új profil neve:',
                              f'{record.name} (másolat)' if record else '')
        if name is not None:
            self.duplicate_slicing_profile(name)

    def _rename_slicing_clicked(self):
        record = self.active_slicing_record
        name = self._ask_text('Szeletelési profil átnevezése', 'Új név:',
                              record.name if record else '')
        if name is not None:
            self.rename_slicing_profile(name)

    def _import_slicing_clicked(self):
        path, _ = QFileDialog.getOpenFileName(
            self.settings_dialog, 'FIVEAXIS_GUI_SETTINGS_V1 fájl importálása profilként',
            str(_PROJECT_ROOT), 'Beállítások (*.json)')
        if path:
            name = self._ask_text('Importálás szeletelési profilként', 'A profil neve:',
                                  Path(path).stem)
            if name is not None:
                self.import_slicing_profile(path, name)

    # what the window shows of the profiles ------------------------------------------------
    def _build_profile_controls(self):
        """Machine record buttons (Gép tab) and the slicing profile bar (above the tabs)."""
        self.machine_record_info = QLabel()
        self.machine_record_info.setObjectName('machine_record_info')
        self.machine_record_info.setWordWrap(True)
        self.machine_record_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row = QHBoxLayout()
        self.machine_new_button = QPushButton('Új…')
        self.machine_new_button.setObjectName('machine_record_new')
        self.machine_new_button.clicked.connect(self._new_machine_clicked)
        self.machine_duplicate_button = QPushButton('Duplikálás…')
        self.machine_duplicate_button.setObjectName('machine_record_duplicate')
        self.machine_duplicate_button.clicked.connect(self._duplicate_machine_clicked)
        self.machine_edit_button = QPushButton('Szerkesztés…')
        self.machine_edit_button.setObjectName('machine_record_edit')
        self.machine_edit_button.clicked.connect(self._edit_machine_clicked)
        for b in (self.machine_new_button, self.machine_duplicate_button,
                  self.machine_edit_button):
            row.addWidget(b)
        box = self.profile_group.layout()
        box.insertWidget(1, self.machine_record_info)
        box.insertLayout(2, row)

        bar = QGroupBox('Szeletelési profil')
        bar.setObjectName('slicing_profile_bar')
        layout = QVBoxLayout(bar)
        self.slicing_selector = QComboBox()
        self.slicing_selector.setObjectName('slicing_profile_selector')
        self.slicing_selector.activated.connect(self._slicing_chosen)
        layout.addWidget(self.slicing_selector)
        self.slicing_info = QLabel()
        self.slicing_info.setObjectName('slicing_profile_info')
        self.slicing_info.setWordWrap(True)
        self.slicing_info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.slicing_info)
        buttons = QHBoxLayout()
        self.slicing_buttons = {}
        for key, text, slot, tip in (
                ('save', 'Mentés', self.save_slicing_profile,
                 'A jelenlegi beállítások mentése az aktív profilba (új revízió).'),
                ('save_as', 'Mentés újként…', self._save_slicing_as_clicked,
                 'A jelenlegi beállítások új profilként; az lesz az aktív.'),
                ('duplicate', 'Duplikálás…', self._duplicate_slicing_clicked,
                 'Az aktív profil tárolt értékeinek másolata új azonosítóval.'),
                ('rename', 'Átnevezés…', self._rename_slicing_clicked,
                 'Az aktív profil új neve (új revízió).'),
                ('import', 'Importálás…', self._import_slicing_clicked,
                 'FIVEAXIS_GUI_SETTINGS_V1 fájl új profilként; a fájl nem változik.')):
            button = QPushButton(text)
            button.setObjectName(f'slicing_profile_{key}')
            button.setToolTip(tip)
            button.clicked.connect(lambda _=False, f=slot: f())
            self.slicing_buttons[key] = button
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.settings_dialog.set_header(bar)
        self.slicing_profile_bar = bar
        self.settings_dialog.changed.connect(self._refresh_profile_texts)

    def _refresh_profile_views(self):
        if not hasattr(self, 'slicing_selector'):
            return
        self._update_slicing_notice(self.active_slicing_record)
        self._fill_machine_selector()
        self._fill_slicing_selector()
        self._refresh_profile_texts()

    def _refresh_profile_texts(self):
        if not hasattr(self, 'slicing_info'):
            return
        store = self.profile_store
        writable = store.writable
        m, s = self.active_machine_record, self.active_slicing_record
        problems = list(getattr(self, '_machine_store_problems', [])) + list(
            getattr(self, '_slicing_store_problems', []))
        lines = []
        if self.machine_profile is None:
            lines.append(f'Nincs aktív gépprofil – {self.profile_error}')
        elif m is None:
            lines.append(f'Aktív: {self.machine_profile.name} (nincs hozzá gépprofil-rekord)')
        else:
            lines.append(f'Aktív gépprofil: {m.label()} · revízió {m.revision}'
                         + (' · védett' if m.protected else ''))
            saved = (m.data.get('identity_at_save') or {}).get('profile_config_id')
            now = (self._machine_identity or {}).get('profile_config_id')
            if saved and now and saved != now:
                lines.append(f'FIGYELEM: a mentéskori konfigurációazonosító ({saved}) eltér a '
                             f'mostanitól ({now}).')
        if self.machine_profile is not None:
            lines.append(f'machine_profiles: {self.machine_profile.name} · '
                         f'{(self._machine_identity or {}).get("profile_config_id")}')
        lines.append('Forrás: ' + PROFILE_SOURCES.get(self.profile_source, self.profile_source))
        lines.append('Profiltár: ' + (str(store.root) if writable else
                                       'nincs megadva – csak a beépített profilok, nem ír'))
        for text in (self.profile_store_error, *problems):
            if text:
                lines.append('HIBA: ' + text)
        self.machine_record_info.setText('\n'.join(lines))
        bad = self.machine_profile is None or bool(self.profile_store_error or problems)
        self.machine_record_info.setStyleSheet('color:#c62828;' if bad else '')
        modified = self.slicing_modified()
        if s is None:
            text = 'Nincs aktív szeletelési profil' + (f' – {self.slicing_error}'
                                                       if self.slicing_error else '')
        else:
            ref = s.machine_ref
            text = (f'Aktív: {s.label()} · revízió {s.revision}'
                    + (' · védett' if s.protected else '')
                    + (' · MÓDOSÍTVA (nincs mentve)' if modified else '')
                    + (f' · gép: {ref.get("id") or "?"} · {ref.get("machine_profile")}'
                       if ref else ' · bármely géphez'))
            if self.slicing_notice:
                text += '\n' + self.slicing_notice
        self.slicing_info.setText(text)
        self.slicing_info.setStyleSheet('color:#c62828;' if s is None else
                                        ('color:#b35900;' if modified or self.slicing_notice
                                         else ''))
        active = m is not None
        self.machine_new_button.setEnabled(writable)
        self.machine_duplicate_button.setEnabled(writable and active)
        self.machine_edit_button.setEnabled(writable and active and not m.protected)
        self.machine_edit_button.setToolTip('' if not (active and m.protected) else
                                            'A beépített profil védett; duplikáld.')
        b = self.slicing_buttons
        b['save'].setEnabled(writable and s is not None and not s.protected)
        b['save'].setToolTip('A jelenlegi beállítások mentése az aktív profilba (új revízió).'
                             if not (s and s.protected) else
                             'Az alapértelmezett profil védett: Mentés újként…')
        b['save_as'].setEnabled(writable)
        b['duplicate'].setEnabled(writable and s is not None and s.values is not None)
        b['rename'].setEnabled(writable and s is not None and not s.protected)
        b['import'].setEnabled(writable)
        self._update_profile_badge(modified)

    def _update_profile_badge(self, modified=None):
        badge = getattr(self, 'profile_badge', None)
        if badge is None:
            return
        # ID, revision and state first: a narrow window cuts only the end of the name
        m, s = self.active_machine_record, self.active_slicing_record
        override = self.profile_source in (mp.SELECTED_EXPLICIT, mp.SELECTED_ENVIRONMENT)
        if self.machine_profile is None:
            machine = 'Gép: HIBA – nincs aktív gépprofil'
        elif m is None:
            machine = (f'Gép: nincs rekord{" · felülírva" if override else ""} · '
                       f'{self.machine_profile.name}')
        else:
            machine = (f'Gép: {m.id} · r{m.revision}{" · felülírva" if override else ""}'
                       f' · {m.name}')
        if s is None:
            slicing = 'Szeletelés: HIBA – nincs aktív profil' if self.slicing_error else \
                'Szeletelés: nincs aktív profil'
        else:
            modified = self.slicing_modified() if modified is None else modified
            slicing = (f'Szeletelés: {s.id} · r{s.revision}{" · módosítva" if modified else ""}'
                       f' · {s.name}')
        badge.setText(f'{machine}\n{slicing}')
        badge.setToolTip(self.machine_record_info.text() + '\n\n' + self.slicing_info.text()
                         if hasattr(self, 'slicing_info') else '')
        error = self.machine_profile is None or s is None and self.slicing_error
        badge.setStyleSheet('color:#c62828; font-size: 11px;' if error else 'font-size: 11px;')

    # -- GUI-01.2: developer dialog -------------------------------------------------------
    def _build_developer_dialog(self):
        """Diagnostic and calibration tools, moved here unchanged (same widgets, signals)."""
        from core.ui.developer_dialog import DeveloperDialog
        d = DeveloperDialog(self)
        cube_settings = QPushButton('Kockabeállítások…')
        cube_settings.setObjectName('developer_cube_settings')
        cube_settings.setToolTip('A kalibrációs kocka mintavétele: Beállítások → Stratégia.')
        cube_settings.clicked.connect(lambda: self.open_settings('strategy'))
        self.developer_cube_settings_button = cube_settings
        d.add_group('cube', 'GUI-kockateszt (a gépnézetben)', [
            [self.calibration_button, self.fast_calibration_button],
            self.fast_calibration_cancel_button, self.calibration_step_button,
            [self.start_button, self.pause_button, self.stop_button], cube_settings],
            note='Az eredmény az állapotsorban és az Eredmények lap Gépállapot részén látszik; '
                 'a gyors mérés a tanuló-adatbázisba ír.')
        panel = self.headless_panel
        runs = [panel.buttons[mode] for mode in ('calibration', 'generate', 'replay')]
        for button in runs:
            panel.layout().removeWidget(button)
            button.clicked.connect(self._show_headless_if_running)
        d.add_group('headless', 'Headless diagnosztika (külön folyamatban)', runs,
                    note='Az aktív gépprofillal futnak. A kimenet, a leállítás és az '
                         'eredménymappa a HEADLESS lapon van; az állapotok száma és az '
                         'ütközésvizsgálat ugyanaz, mint az STL-ellenőrzésé.')
        d.add_group('sphere', 'Gömbkalibráció', [self.sphere_fast_button,
                                                  self.sphere_fast_status])
        note = QLabel('Kalibrációs és diagnosztikai futások: Fejlesztő… (felső sáv).')
        note.setObjectName('headless_developer_note')
        note.setWordWrap(True)
        note.setStyleSheet('color: #555;')
        panel.layout().insertWidget(0, note)
        self.developer_dialog = d
        return d

    def _show_headless_if_running(self, *_):
        if self.headless_panel.busy:
            self.show_page('headless')

    def open_developer_tools(self):
        dialog = self.developer_dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    # -- CONFIG-SYNC-01: read-only Klipper configuration ----------------------------
    def _build_klipper_group(self):
        """Read-only Klipper printer.cfg import and comparison with the active profile.
        Nothing is written to the printer or to the configuration files (GUI-01.1: shown in
        Beállítások → Gép)."""
        self.klipper_config = None
        self.klipper_sync = None
        self.klipper_group = QGroupBox('Klipper-konfiguráció (csak olvasás)')
        box = QVBoxLayout(self.klipper_group)
        self.klipper_load_button = QPushButton('printer.cfg megnyitása…')
        self.klipper_load_button.setObjectName('klipper_load_button')
        self.klipper_load_button.setToolTip(
            'A printer.cfg és az include-olt fájlok beolvasása, összevetés az aktív gépprofillal. '
            'A Klipper-konfigurációt és a gépprofilt nem módosítja.')
        self.klipper_load_button.clicked.connect(self.choose_klipper_config)
        box.addWidget(self.klipper_load_button)
        self.klipper_summary = QLabel('Nincs betöltve.')
        self.klipper_summary.setObjectName('klipper_summary')
        self.klipper_summary.setWordWrap(True)
        self.klipper_summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.addWidget(self.klipper_summary)
        self.klipper_details = QPlainTextEdit()
        self.klipper_details.setObjectName('klipper_details')
        self.klipper_details.setReadOnly(True)
        self.klipper_details.setMaximumHeight(220)
        self.klipper_details.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.klipper_details.setVisible(False)
        box.addWidget(self.klipper_details)

    def choose_klipper_config(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, 'Klipper printer.cfg megnyitása (csak olvasás)', '',
            'Klipper config (*.cfg);;Minden fájl (*)')
        if filename:
            self.load_klipper_config(filename)

    def load_klipper_config(self, path):
        """Read ``path`` (+ includes, SAVE_CONFIG) and compare with the active profile."""
        from core.machine import klipper_config as kc
        try:
            self.klipper_config = kc.load_klipper_config(path)
        except (OSError, ValueError) as exc:
            self._log_event('klipper_config_failed', path=str(path),
                            error=f'{type(exc).__name__}: {exc}')
            self.klipper_config = self.klipper_sync = None
            self.klipper_summary.setText(f'Nem olvasható: {exc}')
            self.klipper_details.setVisible(False)
            self._update_machine_model_status()
            return None
        self._log_event('klipper_config_read', path=str(path),
                        status=self.klipper_config.import_status)
        return self._compare_klipper_config()

    def _compare_klipper_config(self):
        from core.machine import klipper_profile_sync as ks
        if self.klipper_config is None or self.machine_profile is None:
            self.klipper_sync = None
            if self.klipper_config is not None:
                self.klipper_summary.setText('Az összevetéshez válassz érvényes gépprofilt.')
                self.klipper_details.setVisible(False)
            self._update_machine_model_status()
            return None
        # The FiveAxis profile stays primary; the comparison is informational only and is
        # never consulted by the virtual motion (axis table, simulation, collision).
        rep = ks.compare(self.klipper_config, self.machine_profile)
        self.klipper_sync = rep
        ic = rep.interpreted_counts()
        missing = [f.pattern for f in self.klipper_config.files if f.status == 'MISSING']
        self.klipper_summary.setText(
            f'{Path(self.klipper_config.root).name} · import: {rep.import_status}'
            + (f" (hiányzó include: {', '.join(missing)})" if missing else '')
            + f' · elsődleges: {rep.profile} profil · szinkron: {rep.config_sync_status}'
            + f' · várt eltérés {ic[ks.EXPECTED_CONFIG_DIFFERENCE]}, szinkronhiba '
              f'{ic[ks.SYNC_ERROR]}, hiányzó definíció {ic[ks.MISSING_DEFINITION]}, csak '
              f'vezérlési {ic[ks.CONTROL_ONLY]}, fizikai ellenőrzés '
              f'{ic[ks.PHYSICAL_VERIFICATION]}'
            + ' · virtuális mozgás: a Klippertől független'
            + f' · fizikai végrehajtás: {rep.physical_execution}')
        bad = rep.config_sync_status in (ks.SYNC_FAILED, ks.SYNC_IMPORT_ERROR)
        self.klipper_summary.setStyleSheet(
            'color: #b00020; font-weight: bold;' if bad else
            ('color: #b35900;' if rep.config_sync_status != ks.SYNC_OK else ''))
        lines = [f'{r.interpretation:<27} ({r.status}) {r.key}: Klipper={r.klipper!s} | '
                 f'profil={r.profile!s}' + (f'  – {r.note}' if r.note else '')
                 for r in rep.rows]
        self.klipper_details.setPlainText('\n'.join(lines))
        self.klipper_details.setVisible(True)
        self._update_machine_model_status()
        return rep

    def _update_machine_model_status(self):
        label = getattr(self, 'machine_model_status', None)
        if label is None:
            return
        if self.machine_profile is None:
            label.setText('Gépmodell: nincs érvényes gépprofil')
            label.setToolTip(self.profile_error)
            return
        from core.ui.render_geometry import machine_view_parts, part_status_text
        from core.ui.render_geometry import UNKNOWN
        registry = getattr(self.collision_world, 'component_geometry', None)
        parts = machine_view_parts(registry, self.machine)
        drawn = sum(1 for p in parts.values() if p.drawn)
        unknown = sum(1 for p in parts.values() if p.status == UNKNOWN)
        short = (f'Gépmodell: {self.machine_profile.name} · '
                 + (f'{drawn} rajzolt alkatrész, {unknown} UNKNOWN' if parts
                    else 'nincs alkatrész-nyilvántartás (legacy)'))
        full = f'Gépmodell: {self.machine_profile.name}\n' + part_status_text(parts)
        sync = getattr(self, 'klipper_sync', None)
        if sync is None:
            short += ' · Klipper: nincs betöltve'
            full += '\nKlipper: nincs betöltve'
        else:
            verdict = ('fizikai végrehajtás igazolható' if sync.full_motion_safe_claim_allowed
                       else 'fizikai végrehajtásra NEM igazolt')
            short += f' · Klipper-szinkron: {sync.config_sync_status} · {verdict}'
            full += (f'\nKlipper ({sync.import_status}): szinkron {sync.config_sync_status}; '
                     f'várt konfigurációs eltérés: {len(sync.expected_differences())}; '
                     'szinkronhiba: ' + (', '.join(r.key for r in sync.sync_errors()) or '–')
                     + '; hiányzó definíció: '
                     + (', '.join(r.key for r in sync.missing_definitions()) or '–')
                     + '\nVirtuális gépmozgás: csak a FiveAxis-profilból (Klippertől független)'
                     f'\nFizikai végrehajtás: {sync.physical_execution} – {verdict}; nyitott: '
                     + ', '.join(r.key for r in sync.safety_blockers()))
        label.setText(short)
        label.setToolTip(full)

    def _set_sidebar_visible(self, shown):
        """Collapse the 410 px machine-control sidebar (axes, Haladó); hiding it never
        stops running background work."""
        self.sidebar_scroll.setVisible(bool(shown))
        with QSignalBlocker(self.sidebar_toggle):
            self.sidebar_toggle.setChecked(bool(shown))
        self.sidebar_toggle.setText('◀ Gépvezérlés' if shown else '▶ Gépvezérlés')
        self.sidebar_toggle.setToolTip('Bal oldalsáv: kézi tengelyvezérlés és szimuláció '
                                       '(GUI-01.2: a GUI-kockateszt a Fejlesztő… ablakban)')

    def set_slice_sidebar_visible(self, shown):
        """GUI-LAYOUT-01: show / hide the slice control sidebar (right side)."""
        shown = bool(shown)
        if not shown and self.side_stack.isVisible():
            self._slice_sidebar_width = max(self.side_stack.width(),
                                            self.side_stack.minimumWidth())
        self.side_stack.setVisible(shown)          # GUI-01.1: the whole page stack
        with QSignalBlocker(self.slice_sidebar_toggle):
            self.slice_sidebar_toggle.setChecked(shown)
        self.slice_sidebar_toggle.setText('Vezérlők elrejtése ▶' if shown else '◀ Vezérlők')
        if shown and self._workspace_split_sized:
            total = sum(self.workspace_split.sizes())
            self.workspace_split.setSizes([max(total - self._slice_sidebar_width, 1),
                                           self._slice_sidebar_width])

    def _sync_layout_selector(self, mode):
        i = self.layout_selector.findData(mode)
        if i >= 0 and i != self.layout_selector.currentIndex():
            with QSignalBlocker(self.layout_selector):
                self.layout_selector.setCurrentIndex(i)

    def fit_to_screen(self, fraction=SCREEN_FRACTION):
        """GUI-LAYOUT-01: open at ~88 % of the available screen area, centred (not
        full screen); never larger than the screen."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return None
        avail = screen.availableGeometry()
        w = max(min(int(avail.width() * fraction), avail.width()), 320)
        h = max(min(int(avail.height() * fraction), avail.height()), 240)
        self.resize(w, h)
        self.move(avail.x() + (avail.width() - w) // 2, avail.y() + (avail.height() - h) // 2)
        return w, h

    def showEvent(self, event):
        super().showEvent(event)
        if not self._workspace_split_sized and self.workspace_split.width() > 0:
            self._workspace_split_sized = True
            total = sum(self.workspace_split.sizes()) or self.workspace_split.width()
            side = max(self.side_stack.minimumWidth(),
                       min(self._slice_sidebar_width, total // 3))
            self.workspace_split.setSizes([max(total - side, 1), side])


    def open_reference_plane_preview(self):
        """VIS-02: activate the integrated four-pane workspace (no separate window);
        the embedded controller is re-used, never re-created."""
        self.quad.restore()
        self._sync_reference_plane_model()
        return self.reference_plane_preview

    def _sync_reference_plane_model(self):
        """The main window is the only model source: loaded STL × display scale."""
        preview = getattr(self, 'reference_plane_preview', None)
        if preview is None:
            return
        # GUI-01.2: the identity snapshot of the activation (= the shared service's identity
        # of this profile and machine) and the stored profile IDs / revisions, read at export
        preview.profile_identity = (dict(self._machine_identity)
                                    if self.machine_profile is not None else {})
        preview.profile_selection = self.profile_selection
        preview.max_tilt_deg = float(self.machine.bed.max_tilt)
        title = getattr(self, 'model_title', None)       # GUI-01.1: top bar
        if self.mesh is None or self.machine_profile is None:
            preview.set_mesh(None)
            if title is not None:
                title.setText('Nincs modell')
            return
        if self.mesh is self._calibration_mesh:
            name = 'kalibrációs kocka'
        elif self._model_stl_path is not None:
            name = self._model_stl_path.name
        else:
            name = getattr(self, '_loading_model_name', None) or 'betöltött STL'
        preview.set_mesh(self.mesh, name, scale=float(self.mesh_scale.value()))
        if title is not None:
            title.setText(f'{name} · {len(self.mesh.faces):,} háromszög')
            title.setToolTip(str(self._model_stl_path or name))

    def _refresh_loaded_stl_headless(self, available, tooltip):
        model_ready = self._model_stl_path is not None and self._loading_stl_path is None
        self.model_headless_button.setEnabled(available and model_ready)
        if self._loading_stl_path is not None:
            tooltip = 'STL betöltése folyamatban…'
        elif self._model_stl_path is None:
            tooltip = 'Előbb importálj egy STL-fájlt.'
        elif self.headless_panel.busy:
            tooltip = 'Egy headless futás már folyamatban van.'
        elif available:
            tooltip = 'Az importált STL-fájl ellenőrzése az eredeti méretében.'
        self.model_headless_button.setToolTip(tooltip)

    def _run_loaded_stl_headless(self):
        panel = self.headless_panel
        if self._model_stl_path is not None and panel.start('stl', stl=self._model_stl_path):
            self.show_page('headless')                 # GUI-01.1: the HEADLESS page
            self.headless_page.ensureWidgetVisible(panel.status)

    # -- GEOMETRY-INTEGRATION-01: geometry mode, preparation, knowledge lookup ----------
    def _build_geometry_mode_selector(self):
        """Geometry mode of the next STL load, the knowledge collection switch and the load
        cancel button (GUI-01.1: placed by the settings dialog and the top bar)."""
        from core.slicing.geometry_integration import MODE_LABELS, MODES
        combo = QComboBox()
        combo.setObjectName('geometry_mode')
        for key in MODES:
            combo.addItem(MODE_LABELS[key], key)
        combo.setCurrentIndex(combo.findData(self.geometry_mode))
        combo.setToolTip('Geometriai előfeldolgozás és metszet-érvényesség. Eredeti: a korábbi '
                         'működés; Normalizált: GR-01 szabályok; Robusztus: GR-02 kapuk, '
                         'kanyarodási konszenzus és egzakt elrendezés (a kétértelmű anyag '
                         'elutasítva). Váltáskor a betöltött STL újra betöltődik.')
        combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(10)
        combo.currentIndexChanged.connect(self._geometry_mode_changed)
        self.geometry_mode_combo = combo          # GUI-01.1: Beállítások → Stratégia
        # GEOMETRY-CLOSEOUT-01: off by default; the store is then only read (gi.lookup)
        # (GUI-01.1: Beállítások → Tudás)
        self.geometry_collect = QCheckBox('Geometriai tudás gyűjtése')
        self.geometry_collect.setObjectName('geometry_collect')
        self.geometry_collect.setToolTip(
            'Bekapcsolva a befejezett normalizált és robusztus kiértékelések (STL-betöltés, '
            'elutasított STL, kész rétegsorozat) a geometriai tudástárba kerülnek, ismétlés '
            'nélkül. Csak geometriai adat; a tanuló-adatbázis nem változik.')
        # GEOMETRY-CLOSEOUT-02: shown only while an STL is loading (GUI-01.1: in the top
        # bar, next to the STL selection)
        self.model_cancel_button = QPushButton('STL-betöltés megszakítása')
        self.model_cancel_button.setObjectName('model_cancel_button')
        self.model_cancel_button.clicked.connect(self.cancel_model_load)
        self.model_cancel_button.hide()
        self.reference_plane_preview.layers_finished.connect(self._collect_layer_validity)

    def _geometry_mode_changed(self, _index=None):
        from core.slicing.geometry_integration import MODE_LABELS
        mode = self.geometry_mode_combo.currentData()
        if mode == self.geometry_mode:
            return
        self.geometry_mode = mode
        self._log_event('geometry_mode_changed', mode=mode)
        if self._model_stl_path is not None and self._job_thread is None:
            self._start_model_job('load', self._model_stl_path)    # prepare it in this mode
        else:
            self.path_status.setText(f'Geometria-mód: {MODE_LABELS[mode]} – a következő '
                                     'STL-betöltésre érvényes.')

    def _accept_geometry_preparation(self, result):
        """Worker result of a load: a bare mesh (legacy) or a GeometryPreparation."""
        mesh = getattr(result, 'mesh', None)
        if mesh is not None and hasattr(result, 'record') and hasattr(result, 'mode'):
            self._pending_preparation = result
            return mesh
        self._pending_preparation = None
        return result

    def _apply_geometry_preparation(self, mesh):
        """The preparation belongs to exactly this mesh; any other model (calibration cube)
        gets none, and the slice views their native validity (legacy)."""
        prep = self._pending_preparation
        self._pending_preparation = None
        if prep is not None and prep.mesh is not mesh:
            prep = None
        self.geometry_preparation = prep
        self.reference_plane_preview.section_validator = (
            None if prep is None else prep.reference_plane_validator())

    def _report_geometry_preparation(self):
        prep = self.geometry_preparation
        if prep is None:
            return
        from core.slicing import geometry_integration as gi
        text = prep.summary_text()
        original = (prep.record.get('original') or {}).get('geometry_sha256')
        known = gi.lookup(self.geometry_knowledge_path, original) if original else None
        if known:
            text += (f' Tudástár: {known["observations"]} korábbi megfigyelés '
                     f'({", ".join(known["tasks"])}).')
        source = prep.record.get('source') or {}
        text += self._collect_geometry(
            gi.collect, prep, model=source.get('file'), status=prep.decision,
            source_ref=f'gui:load:{prep.mode}:{source.get("file_sha256")}')
        self.path_status.setText(self.path_status.text() + ' ' + text)
        self._log_event('geometry_prepared', mode=prep.mode, decision=prep.decision,
                        policy_sha256=prep.policy_sha256, original_geometry_sha256=original,
                        prepared_geometry_sha256=(prep.record.get('prepared') or {}).get(
                            'geometry_sha256'),
                        max_mesh_deviation_mm=prep.record.get('max_mesh_deviation_mm'),
                        known_observations=known['observations'] if known else 0)

    def _collect_geometry(self, collect, *args, **kwargs):
        """GEOMETRY-CLOSEOUT-01: store one completed evaluation (``gi.collect`` or
        ``gi.collect_rejection``; one transaction) if the user asked for it. Returns the status
        text; a storage fault is reported there and never stops the GUI."""
        if not self.geometry_collect.isChecked():
            return ''
        from core.slicing import geometry_integration as gi
        from core.slicing import geometry_knowledge as gk
        path = Path(self.geometry_knowledge_path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with gk.GeometryKnowledgeStore(path) as store:
                result = collect(store, *args, task='fiveaxis_gui', tool='main_window',
                                 code={'geometry_integration_sha256': gi.module_sha256()},
                                 **kwargs)
        except (gk.KnowledgeStoreError, sqlite3.Error, OSError) as exc:
            self._log_event('geometry_knowledge_failed', error=f'{type(exc).__name__}: {exc}')
            return f' Tudástár: a mentés nem sikerült ({exc}).'
        self._log_event('geometry_knowledge_collected', **{
            k: result[k] for k in ('collection_id', 'observations', 'observations_added')})
        return (f' Tudástár: {result["observations_added"]} új megfigyelés mentve, '
                f'{result["observations_already_known"]} már ismert.')

    def _collect_layer_validity(self, sequence):
        """A complete layer sequence of the loaded, unscaled model with its section validity."""
        prep = self.geometry_preparation
        validity = self.reference_plane_preview.layer_section_validity
        if (prep is None or not validity or not sequence.complete
                or self.mesh_scale.value() != 1.0):
            return
        from core.slicing import geometry_integration as gi
        text = self._collect_geometry(
            gi.collect, prep, validity=validity, status=prep.decision,
            model=(prep.record.get('source') or {}).get('file'),
            source_ref=f'gui:layers:{prep.mode}:{sequence.sequence_id}')
        if text:
            self.path_status.setText(text.strip())

    def _sphere_fast_unavailable_reason(self):
        return 'Mozgás tiltva: ' + str(self.profile_error)

    def _apply_motion_lock(self):
        allowed = self.profile_error is None
        busy = self._job_thread is not None
        for widget in (self.start_button, self.calibration_button,
                       self.fast_calibration_button, self.calibration_step_button,
                       self.axis_table, self.update_button):
            widget.setEnabled(allowed and (not busy or widget in (
                self.axis_table, self.update_button, self.calibration_step_button)))
        self.headless_panel.refresh()
        capable, reason = self._sphere_fast_capability()
        if self._sphere_fast_process is None:
            self.sphere_fast_button.setEnabled(capable)
        self.sphere_fast_button.setToolTip(
            f'Az aktív profillal fut: {self.machine_profile.name}' if capable else reason)

    sphere_fast_project = Path(__file__).resolve().parents[5]

    def _sphere_fast_capability(self):
        """(available, reason): everything the sphere run needs for this profile."""
        if self.profile_error is not None:
            return False, self._sphere_fast_unavailable_reason()
        project = Path(self.sphere_fast_project)
        runner = project / 'sphere_fast_calibration.py'
        if not runner.is_file():
            return False, f'Hiányzik a gömbkalibráció szkriptje: {runner.name}'
        if find_model(project, 'modellsphere.stl') is None:
            return False, 'Hiányzik a modellsphere.stl a projekt stl/ mappájából.'
        try:
            text = runner.read_text(encoding='utf-8', errors='replace')
        except OSError as exc:
            return False, f'A szkript nem olvasható: {exc}'
        if not re.search(r"SPHERE_CAPABILITIES\s*=.*'machine_profile'", text):
            return False, ('A gömbkalibráció szkriptje nem ismeri a gépprofilokat '
                           '(--profile); csak régi, legacy-only változat érhető el.')
        if self.collision_world is None:
            return False, 'Az aktív profilhoz nincs ütközési világ (pose ellenőrzés).'
        if (self.machine_profile.config is not None
                and not Path(self.machine_profile.config.path).is_file()):
            return False, 'Az aktív profil konfigurációs fájlja nem érhető el a szkript számára.'
        return True, ''

    def _profile_text(self):
        if self.machine_profile is None:
            return (f'HIBA – a kért „{self.requested_profile_name}” profil nem használható.\n'
                    f'{self.profile_error}\nVálassz érvényes gépprofilt.')
        limits = self.profile_limits()
        low, high = limits['actuator_mm']
        (x0, x1), (y0, y1) = limits['workspace_x_mm'], limits['workspace_y_mm']
        lines = [
            f'Aktív profil: {limits["profile"]}',
            f'Z1–Z3 (gömbcsukló): {low:+.2f} … {high:.2f} mm',
            f'X: {x0:g} … {x1:g} mm | Y: {y0:g} … {y1:g} mm',
            f'Max. dőlés: {limits["max_tilt_deg"]:g}°'
            + (' (kényszerítve)' if limits['max_tilt_enforced'] else ' (UI-tartomány)'),
            f'Gömbcsukló → asztalfelület: {limits["plate_top_above_joints_mm"]:g} mm',
            f'Forrás: {Path(limits["source"]).name if self.machine_profile.config else limits["source"]}',
        ]
        return '\n'.join(lines)

    def _sync_axes_from_machine(self):
        bed = self.machine.bed
        for index, motor in enumerate(bed.motors, 1):
            self._set_axis_value(f'Z{index}', float(motor))
        self._set_axis_value('Z ALL', float(np.mean(bed.motors)))
        self._set_axis_value('X', float(self.machine.head.x))
        self._set_axis_value('Y', float(self.machine.head.y))
        tilt, rotation = bed.orientation()
        self._set_axis_value('Dőlés', tilt)
        self._set_axis_value('Forgás', rotation)

    def _apply_profile_to_controls(self):
        """Push the active profile's limits into every control, then its state."""
        limits = self.profile_limits()
        self.profile_label.setText(self._profile_text())
        self.profile_label.setStyleSheet('color:#c62828;' if self.profile_error else '')
        if limits is None:
            self.setWindowTitle('FiveAxis Slicer v2.0.12 · PROFILHIBA')
            self._select_machine_item()
            self._sync_axes_from_machine()
            self._apply_motion_lock()
            return
        z_min, z_max = limits['actuator_mm']
        max_tilt = limits['max_tilt_deg']
        ranges = {'X': limits['workspace_x_mm'], 'Y': limits['workspace_y_mm'],
                  'Z1': (z_min, z_max), 'Z2': (z_min, z_max), 'Z3': (z_min, z_max),
                  'Z ALL': (z_min, z_max), 'Dőlés': (0.0, max_tilt)}
        self._syncing_axes = True
        try:
            for name, (low, high) in ranges.items():
                spin, slider = self.axis_spins[name], self.axis_sliders[name]
                with QSignalBlocker(spin), QSignalBlocker(slider):
                    spin.setRange(low, high)
                    slider.setRange(round(low * 100), round(high * 100))
            for spin in (self.calibration_min_tilt, self.calibration_max_tilt,
                         self.calibration_tilt_step):
                with QSignalBlocker(spin):
                    spin.setMaximum(max_tilt)
            self._sync_axes_from_machine()
        finally:
            self._syncing_axes = False
        self.setWindowTitle(f'FiveAxis Slicer v2.0.12 · {self.machine_profile.name}'
                            + (' · PROFILHIBA' if self.profile_error else ''))
        self._select_machine_item()
        self._apply_motion_lock()

    def set_machine_profile(self, name):
        """Activate a machine profile for GUI, kinematics, paths and collisions.

        Returns True on success. On failure the current profile stays active
        and the error is shown (never a silent fallback to default limits).
        GUI-01.2: ``name`` is a machine_profiles name; its built-in record (000 config-v1.2,
        001 legacy) becomes the active machine record. An active record with this name stays.
        """
        if self.profile_error is None and name == self.machine_profile.name:
            return True
        return self._switch_machine(name, self.profile_store.machine_record_for(name))

    def set_machine_record(self, rid):
        """GUI-01.2: activate a stored machine record (its machine_profiles name)."""
        try:
            record = self.profile_store.get(ps.MACHINE, rid)
        except ps.ProfileStoreError as exc:
            return self._profile_failure(f'Gépprofil-váltás sikertelen: {exc}')
        current = self.active_machine_record
        if self.profile_error is None and current is not None and current.id == record.id:
            self.active_machine_record = record          # (a newer revision of it)
            if self.profile_source != 'gui':             # the running machine, chosen in the
                self.profile_source = 'gui'              # GUI: an explicit selection, saved
                self._persist_selection()
                self._log_event('profile_selection_changed', **self.profile_selection())
            self._refresh_profile_views()
            return True
        return self._switch_machine(record.machine_profile, record)

    def _switch_machine(self, name, record):
        if (self._job_thread is not None or self._sphere_fast_process is not None
                or self.headless_panel.busy):
            self.path_status.setText('Profilváltás csak futó háttérfeladat nélkül lehetséges.')
            self._apply_profile_to_controls()
            return False
        try:
            profile = mp.load_active_profile(name)
        except mp.ProfileError as exc:
            message = str(exc)
            self._log_event('machine_profile_error', requested=name, error=message)
            current = self.machine_profile.name if self.machine_profile else 'nincs aktív profil'
            self.path_status.setText(f'Profilváltás sikertelen, marad: {current}. {message}')
            self._apply_profile_to_controls()
            self._refresh_profile_views()
            if self.isVisible():
                QMessageBox.warning(self, 'Gépprofil hiba', message)
            return False
        self.pause_path()
        self._clear_path_playback()
        self.requested_profile_name = name
        self.profile_error = None
        self.machine_profile = profile
        # GUI-01.2: the record, its source and the identity snapshot of this activation
        self.active_machine_record = self.requested_machine_record = record
        self.profile_source = 'gui'
        self._machine_identity = mp.profile_identity(profile)
        self.machine = profile.machine
        self.collision_world = profile.world
        self._calibration_settings = None      # re-sample the cube on next use
        self.viewer.invalidate_geometry()
        self.viewer.set_view_preset(self.view_selector.currentText(), self.machine)
        # TASK-02.6.1: the view draws the beam from the collision registry itself.
        self.viewer.set_machine_parts(getattr(self.collision_world, 'component_geometry', None))
        self._apply_profile_to_controls()
        self._log_event('machine_profile_activated', **self._profile_log_fields())
        self.path_status.setText(f'Aktív gépprofil: {profile.name}'
                                 + (f' ({record.label()} · r{record.revision})' if record else ''))
        self._sync_reference_plane_model()
        self._compare_klipper_config()            # CONFIG-SYNC-01: per profile, never merged
        self.update_scene()
        if record is not None:                    # GUI-01.2
            self._persist_selection()
        self._log_event('profile_selection_changed', **self.profile_selection())
        self._refresh_profile_views()
        return True

    def start_sphere_fast_calibration(self):
        """Run the bundled sphere test in the current Python environment."""
        if self._sphere_fast_process is not None:
            return
        if not self._motion_allowed():
            self.sphere_fast_status.show()
            self.sphere_fast_status.setText(self._sphere_fast_unavailable_reason())
            return
        project = Path(self.sphere_fast_project)
        runner = project / 'sphere_fast_calibration.py'
        self.sphere_fast_status.show()
        capable, reason = self._sphere_fast_capability()
        if not capable:
            self.sphere_fast_status.setText(reason)
            return
        sphere = find_model(project, 'modellsphere.stl')
        # TASK-02.4: the script runs on the active profile; legacy keeps its folder.
        profile = self.machine_profile.name
        folder = 'sphere_fast' if profile == mp.LEGACY else f'sphere_fast_{profile}'
        destination = project / 'headless_results' / folder
        self._sphere_fast_report = destination / 'sphere_calibration_summary.json'
        identity = mp.profile_identity(self.machine_profile, self.machine)
        self._sphere_fast_profile = (profile, identity['machine_fingerprint'],
                                     identity['profile_config_id'])
        self.sphere_fast_button.setEnabled(False)
        self.sphere_fast_status.setText('Gömbkalibráció folyamatban…')
        process = QProcess(self)
        process.setWorkingDirectory(str(project))
        process.readyReadStandardOutput.connect(self._sphere_fast_progress)
        process.errorOccurred.connect(self._sphere_fast_process_error)
        process.finished.connect(self._sphere_fast_finished)
        self._sphere_fast_process = process
        self._log_event('sphere_fast_started', model=sphere.name, points=2000, profile=profile)
        process.start(sys.executable, [
            str(runner), '--stl', str(sphere), '--project', str(project),
            '--out', str(destination), '--points', '2000', '--collision', 'pose',
            '--profile', profile,
        ])

    def _sphere_fast_progress(self):
        process = self._sphere_fast_process
        if process is None:
            return
        while process.canReadLine():
            line = bytes(process.readLine()).decode('utf-8', errors='replace').strip()
            if line.startswith('[Gömb]'):
                self.sphere_fast_status.setText(line)

    def _sphere_fast_process_error(self, error):
        process = self._sphere_fast_process
        if process is not None and error == QProcess.ProcessError.FailedToStart:
            self._complete_sphere_fast_calibration(error=process.errorString())

    def _sphere_fast_finished(self, exit_code, exit_status):
        process = self._sphere_fast_process
        if process is None:
            return
        if exit_code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
            error = bytes(process.readAllStandardError()).decode(
                'utf-8', errors='replace').strip()
            self._complete_sphere_fast_calibration(error=error or process.errorString())
            return
        try:
            report = json.loads(self._sphere_fast_report.read_text(encoding='utf-8'))
            counts = report['counts']
            profile, fingerprint, config_id = self._sphere_fast_profile
            used = report.get('machine_profile') or {}
            if (used.get('machine_profile') != profile
                    or used.get('machine_fingerprint') != fingerprint
                    or used.get('profile_config_id') != config_id):
                raise ValueError(
                    f'a jelentés gépprofilja ({used.get("machine_profile")}, '
                    f'{used.get("machine_fingerprint")}, {used.get("profile_config_id")}) '
                    f'nem az indításkori ({profile}, {fingerprint}, {config_id})')
            self._complete_sphere_fast_calibration(
                points=report['points'], reachable=counts.get('KINEMATIC_OK_TOTAL', 0),
                collisions=counts.get('POSE_COLLISIONS_TOTAL', 0), groups=headless_log.point_counts(
                    {k: n for k, n in counts.items() if not k.endswith('_TOTAL')}))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self._complete_sphere_fast_calibration(error=str(exc))

    def _complete_sphere_fast_calibration(self, *, points=0, reachable=0,
                                          collisions=0, groups=None, error=None):
        process = self._sphere_fast_process
        self._sphere_fast_process = None
        process.deleteLater()
        self.sphere_fast_button.setEnabled(True)
        if error is not None:
            self.sphere_fast_status.setText('Gömbkalibráció sikertelen · ' + error[-600:])
            self._log_event('sphere_fast_failed', error=error[-600:])
            return
        folder = self._sphere_fast_report.parent.name
        self.sphere_fast_status.setText(
            f'Gömbkalibráció kész · {points:,} minta · profil: {self._sphere_fast_profile[0]}\n'
            f'{reachable:,} elérhető · {collisions:,} jelzett pózütközés\n'
            f'headless_results/{folder}')
        fields = {'points': points}
        if groups and groups['points'] == points:               # RUNTIME-LOG-01
            fields.update(groups, message='Gömbkalibráció kész: '
                          + headless_log.counts_text(groups, True))
        self._log_event(
            'sphere_fast_finished', **fields, reachable=reachable,
            pose_collisions=collisions, profile=self._sphere_fast_profile[0],
            report=f'headless_results/{folder}/sphere_calibration_summary.json')

    def _log_event(self, name, **fields):
        if self.runtime_log is not None:
            self.runtime_log.event(name, **fields)

    # -- RUNTIME-LOG-01 ------------------------------------------------------------------
    def _log_slicing(self, name, **fields):
        """Events of the slice panel, with what only this window knows about the model."""
        self._log_event(name, **fields, geometry_mode=self._model_geometry_mode(),
                        scale=float(self.mesh_scale.value()))

    def _model_geometry_mode(self):
        """Mode the current model was loaded in (the selector may already show another)."""
        return 'legacy' if self.geometry_preparation is None else self.geometry_preparation.mode

    def _job_seconds(self):
        return round(time.perf_counter() - self._job_started, 1)

    def _log_loaded_model(self, mesh, display_seconds):
        fields = {'triangles': len(mesh.faces), 'vertices': len(mesh.vertices),
                  'seconds': self._job_seconds(), 'display_seconds': round(display_seconds, 3)}
        try:
            job = self._job_worker
            fields.update(job.load_seconds, **model_log.loaded_fields(
                self._model_stl_path.name, mesh, self.geometry_preparation, job.file_facts))
            fields['message'] += f'; {fields["seconds"]:.1f} s'
        except Exception as exc:             # the log never stops the load
            fields['message'] = (f'A betöltött modell összegzése nem sikerült: '
                                 f'{type(exc).__name__}: {exc}')
        self._log_event('stl_loaded', **fields)

    def _log_scale(self):
        self._scale_log_timer.stop()
        scale = float(self.mesh_scale.value())
        if self.mesh is None or scale == self._logged_scale:
            return
        self._logged_scale = scale
        name = self.reference_plane_preview.model_name or None
        size = [round(float(v) * scale, 3) for v in self.mesh.extents]
        self._log_event('model_scaled', message=f'Modell méretezve: {name}, ×{scale:g}, '
                        f'{model_log.size_text(size)}', model=name, scale=scale, size_mm=size)

    def _watch_for_errors(self):
        """Let the log's error events tell what happened just before (nothing else is logged:
        the buttons are only remembered, ``pressed`` comes before the slot that may fail)."""
        if self.runtime_log is None:
            return
        self.runtime_log.state_source = self._error_state
        for button in self.findChildren(QAbstractButton):
            button.pressed.connect(lambda b=button: self.runtime_log.action(
                b.text() or b.objectName() or type(b).__name__))

    def _error_state(self):
        preview = self.reference_plane_preview
        return {'model': preview.model_name or None, 'scale': float(self.mesh_scale.value()),
                'geometry_mode': self._model_geometry_mode(),
                'machine_profile': getattr(self.machine_profile, 'name', None),
                'plane': preview.state(), 'view': preview.view_mode,
                'layer_mode': preview.seq_mode.currentData(),
                'layer_step_mm': float(preview.seq_step_spin.value()),
                'generating_layer': (None if preview.builder is None
                                     else len(preview.builder.sequence) + 1),
                'active_layer': (None if preview.sequence is None
                                 else preview.active_layer + 1),
                'background_job': self._job_kind, 'headless_running': self.headless_panel.busy}

    def _log_collision_events(self, report, index=None, layer=None):
        if report is None or self.runtime_log is None:
            return
        for contact in report.contacts:
            self._log_event(
                contact.kind, index=index, layer=layer,
                object_a=contact.object_a, object_b=contact.object_b,
                distance_mm=float(contact.distance_mm),
                penetration_depth_mm=float(contact.penetration_depth_mm),
                nearest_point_a_world=list(contact.nearest_point_a),
                nearest_point_b_world=list(contact.nearest_point_b))
        for contact in report.future_contacts:
            self._log_event(
                'future_collision', index=index, layer=layer,
                object_a=contact.object_a, object_b=contact.object_b,
                distance_mm=float(contact.distance_mm),
                penetration_depth_mm=float(contact.penetration_depth_mm),
                nearest_point_a_world=list(contact.nearest_point_a),
                nearest_point_b_world=list(contact.nearest_point_b))

    @staticmethod
    def _label(text):
        label = QLabel(text)
        label.setWordWrap(True)
        return label

    def change_view(self, name):
        """Apply a user-selected camera preset without changing geometry."""
        self.viewer.set_view_preset(name, self.machine)
        self.update_scene()

    def request_render(self):
        self._render_pending = True
        if not self._render_busy and not self.render_timer.isActive():
            self.render_timer.start()

    def render_pending(self):
        if self._render_pending and not self._render_busy:
            self.render_scene()

    def _set_overrun(self, active):
        self._overrun_active = bool(active)
        self._place_overrun_label()

    def _place_overrun_label(self):
        self.overrun_label.setVisible(bool(getattr(self, '_overrun_active', False))
                                      and self.viewer.isVisible())
        self._place_overrun_label_at_viewer()

    def _place_overrun_label_at_viewer(self):
        self.overrun_label.move(self.viewer.mapTo(self, QPoint(8, 8)))
        self.overrun_label.raise_()

    def render_scene(self):
        """Render at the display rate, independently of simulation timers."""
        if self._render_busy:
            return
        self.render_timer.stop()
        self._render_busy = True
        self._render_pending = False
        try:
            self._place_overrun_label()
            if self._is_calibration_model():
                # GUI cube test: the cube, its sample path and the active target point.
                path_index = (self._calibration_index if self.path_timer.isActive()
                              or self._calibration_index >= 0 else None)
                args = (self.machine, self.mesh, 1.0, self.segments, path_index)
                kwargs = dict(collision_report=None, deposited_points=None,
                              support_points=None,
                              active_local_point=self.desired_local_position)
            else:
                # the machine view shows the machine's own geometry only
                args = (self.machine, None, 1.0, None, None)
                kwargs = dict(collision_report=None, deposited_points=None,
                              support_points=None, active_local_point=None)
            try:
                self.viewer.render_frame(*args, **kwargs)
            except Exception as exc:
                if not type(self.viewer).__module__.endswith('viewport_gl'):
                    raise
                self._switch_to_cpu_viewer(exc)
                self.viewer.render_frame(*args, **kwargs)
        finally:
            self._render_busy = False
            if self._render_pending:
                self.request_render()

    def _switch_to_cpu_viewer(self, reason):
        """Keep STL/slicing usable if a runtime OpenGL context is unavailable."""
        from core.ui.viewport import MachineViewer as CpuMachineViewer
        previous = self.viewer
        replacement = CpuMachineViewer(self.machine)
        replacement.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        replacement.set_view_preset(self.view_selector.currentText(), self.machine)
        replacement.set_machine_parts(getattr(self.collision_world, 'component_geometry', None))
        # VIS-02: the viewer lives in the bottom-right pane of the 2 × 2 workspace.
        self.quad.panes['machine'].set_content(replacement)
        previous.deleteLater()
        self.viewer = replacement
        self.path_status.setText(
            f'OpenGL fallback aktiválva: {type(reason).__name__}')
        self._log_event('viewer_fallback', error=f'{type(reason).__name__}: {reason}')

    @staticmethod
    def _spin(low, high, value, step=1):
        spin = QDoubleSpinBox(); spin.setRange(low, high); spin.setDecimals(2); spin.setSingleStep(step); spin.setValue(value); return spin

    def _add_axis_row(self, row, name, spin, low, high):
        """Add one editable value cell and one slider for an axis."""
        label = QTableWidgetItem(name)
        label.setFlags(label.flags() & ~Qt.ItemIsEditable)
        self.axis_table.setItem(row, 0, label)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(round(low * 100), round(high * 100))
        slider.setValue(round(spin.value() * 100))
        if name in ('Z1', 'Z2', 'Z3'):
            slider.setEnabled(True)
            slider.setToolTip('A Z-szár külön is kézzel állítható.')
        slider.valueChanged.connect(lambda value, axis=name: self._axis_slider_changed(axis, value))
        spin.valueChanged.connect(lambda value, axis=name: self._axis_spin_changed(axis, value))
        self.axis_table.setCellWidget(row, 1, spin)
        self.axis_table.setCellWidget(row, 2, slider)
        self.axis_sliders[name] = slider
        self.axis_spins[name] = spin

    def _axis_slider_changed(self, name, slider_value):
        if self._syncing_axes:
            return
        self.axis_spins[name].setValue(slider_value / 100.0)

    def _axis_spin_changed(self, name, value):
        if self._syncing_axes:
            return
        if not self._motion_allowed():
            self._syncing_axes = True
            try:
                self._sync_axes_from_machine()
            finally:
                self._syncing_axes = False
            return
        self._collision_report_override = False
        self.collision_report = None
        self.collision_report_hypothetical = False
        if name in ('X', 'Y'):
            self.follow_world_xy = None
            self.desired_world_position = None
            self.desired_local_position = None
            self.actual_local_position = None
            self.desired_surface_normal = None
            self.desired_orientation = None
            self.actual_bed_orientation = None
            self.orientation_error_deg = None
            self.tracking_valid = None
            self._collision_report_override = False
        self._syncing_axes = True
        bed = self.machine.bed
        try:
            self.axis_sliders[name].setValue(round(value * 100))
            if name == 'Z ALL':
                delta = value - float(np.mean(bed.motors))
                bed.set_actuators(np.clip(
                    bed.motors + delta, bed.actuator_min, bed.actuator_max))
            elif name in ('Z1', 'Z2', 'Z3'):
                motors = bed.motors.copy()
                motors[int(name[1]) - 1] = value
                bed.set_actuators(motors)
            elif name in ('Dőlés', 'Forgás'):
                bed.set_tilt(self.tilt_angle.value(), self.rotation_angle.value())
        except ValueError as exc:
            self.path_status.setText(str(exc))
            self._show_bed_axes()
        else:
            if name in ('Z ALL', 'Z1', 'Z2', 'Z3'):
                self._show_bed_axes()
            elif name in ('Dőlés', 'Forgás'):
                # At zero tilt the azimuth is undefined; keep the user's input.
                self._show_bed_axes(show_angles=False)
        finally:
            self._syncing_axes = False
        self.update_scene()

    def _show_bed_axes(self, show_angles=True):
        bed = self.machine.bed
        for index, motor in enumerate(bed.motors, 1):
            self._set_axis_value(f'Z{index}', motor)
        self._set_axis_value('Z ALL', np.mean(bed.motors))
        if show_angles:
            tilt, rotation = bed.orientation()
            self._set_axis_value('Dőlés', tilt)
            self._set_axis_value('Forgás', rotation)

    def _set_axis_value(self, name, value):
        """Synchronize a table value and its slider during a grouped update."""
        self.axis_spins[name].setValue(float(value))
        self.axis_sliders[name].setValue(round(float(value) * 100))

    def _mesh_scale_changed(self):
        self.mesh_scale_slider.setValue(round(self.mesh_scale.value() * 100))
        self.collision_report = None
        self._collision_report_override = False
        self.collision_report_hypothetical = False
        self._sync_reference_plane_model()        # VIS-02: slice the scaled model
        self._scale_log_timer.start()             # RUNTIME-LOG-01
        self.update_scene()

    def update_scene(self, *, log_scene=True):
        if self.machine_profile is None:
            self.status.setText('Válassz érvényes gépprofilt.')
            self.request_render()
            return
        if self.follow_world_xy is None:
            self.machine.set_head_xy(self.x.value(), self.y.value())
        else:
            self.machine.set_head_xy(*self.follow_world_xy)
        self.machine.head.z = 0.0
        if (self.mesh is not None and self.collision_report is None
                and not self._collision_report_override
                and not self._is_calibration_model()):
            self.collision_report = self.collision_world.check_pose(
                self.machine, future_workpiece=self.mesh,
                mesh_scale=self.mesh_scale.value())
        snap = self.machine.snapshot()
        self.status.setText(f"CoreXY A/B: {snap['motor_a']:.1f} / {snap['motor_b']:.1f} mm\n"
                            f"Asztalsík a fej alatt: Z={snap['bed_z']:.2f} mm\n"
                            f"Z1: {self.machine.bed.motors[0]:.2f} | Z2: {self.machine.bed.motors[1]:.2f} | Z3: {self.machine.bed.motors[2]:.2f} mm\n"
                            f"Fejtengely: [{', '.join(f'{v:.2f}' for v in snap['tool_axis'])}]\n"
                            f"Dőlés: {snap['tilt_angle']:.2f}° | Forgás: {snap['rotation_angle']:.2f}°\n"
                            f"Legkisebb fej–asztal bezárt szög: {snap['head_angle_to_bed']:.2f}°\n"
                            f"Fej alatti asztalsík: Z={snap['head_projection_z']:.2f} mm\n"
                            f"Eltérés az asztal normáljától: {snap['head_deviation_from_bed_normal']:.2f}°")
        actual = snap['nozzle_position']
        if self.desired_world_position is None:
            target_text = 'Célpozíció: —'
            actual_text = 'Tényleges munkadarab-koordináta: —'
            error_text = '3D pozícióhiba: —'
            orientation_text = 'Orientáció: kézi vezérlés'
            validity = 'KÉZI ÁLLAPOT — ' + ('ÉRVÉNYES' if snap['state_valid'] else 'HIBÁS')
        else:
            target = self.desired_local_position
            actual_local = self.actual_local_position
            target_text = (f'Cél munkadarab-koordináta: '
                           f'[{target[0]:.3f}, {target[1]:.3f}, {target[2]:.3f}] mm')
            actual_text = (f'Tényleges munkadarab-koordináta: '
                           f'[{actual_local[0]:.3f}, {actual_local[1]:.3f}, '
                           f'{actual_local[2]:.3f}] mm')
            error_text = (f'Pozícióhiba: {self.position_error_mm:.4f} mm | '
                          f'Orientációhiba: {self.orientation_error_deg:.4f}°')
            desired_tilt, desired_rotation = self.desired_orientation
            actual_tilt, actual_rotation = snap['tilt_angle'], snap['rotation_angle']
            rotation = round(actual_rotation, 6) % 360.0
            orientation_text = (f'Asztalorientáció kívánt/tényleges: '
                                f'{desired_tilt:.6f}°/{actual_tilt:.6f}°, '
                                f'{desired_rotation:.6f}°/{rotation:.6f}°')
            validity = 'GÉPÁLLAPOT: ' + ('ÉRVÉNYES' if self.tracking_valid else 'HIBÁS')
        collision_text = 'Ütközésvizsgálat: nincs modell'
        if self._is_calibration_model():
            collision_text = 'Tesztkocka: kinematikai mérés a szimulátorban'
        if self.collision_report is not None:
            if self.collision_report.collided:
                collision_label = ('Hipotetikus célállapot ütközése'
                                   if self.collision_report_hypothetical
                                   else 'ÜTKÖZÉS')
                collision_text = (
                    f'{collision_label} | minimális távolság: '
                    f'{self.collision_report.minimum_distance_mm:.3f} mm')
            elif self.collision_report.future_contacts:
                collision_text = (
                    f'Jövőbeli STL-ütközés | aktuális anyag: szabad | '
                    f'min. jövőbeli távolság: '
                    f'{self.collision_report.future_minimum_distance_mm:.3f} mm')
            else:
                distance = self.collision_report.minimum_distance_mm
                future_distance = self.collision_report.future_minimum_distance_mm
                if future_distance is not None:
                    collision_text = (
                        'Ütközésvizsgálat: szabad | '
                        f'lerakott min.: {distance:.3f} mm | '
                        f'jövőbeli STL min.: {future_distance:.3f} mm'
                        if distance is not None else
                        f'Ütközésvizsgálat: szabad | '
                        f'jövőbeli STL min.: {future_distance:.3f} mm')
                else:
                    collision_text = ('Ütközésvizsgálat: szabad | '
                                      f'minimális távolság: '
                                      f'{distance:.3f} mm' if distance is not None
                                      else 'Ütközésvizsgálat: szabad')
        self.target_status.setText('\n'.join((
            target_text,
            f'Tényleges fúvókapozíció: [{actual[0]:.2f}, {actual[1]:.2f}, {actual[2]:.2f}] mm',
            actual_text, error_text, orientation_text, validity,
            collision_text)))
        if log_scene:
            self._log_event(
                'scene_calculated', x=float(self.machine.head.x),
                y=float(self.machine.head.y), z=float(self.machine.head.z),
                bed_tilt=float(snap['tilt_angle']),
                bed_rotation=float(snap['rotation_angle']),
                state_valid=bool(snap['state_valid']))
        self.request_render()

    def _start_model_job(self, operation, payload):
        """Run background model processing and report progress in Qt.

        The job and its thread stay GUI thread objects (``core.ui.model_jobs``); their
        signals are queued, so every slot below runs in the GUI thread."""
        if self._job_thread is not None:
            self.path_status.setText('Egy modellművelet már folyamatban van.')
            return False
        self._job_kind = operation
        self._job_started = time.perf_counter()
        if operation == 'load':
            payload = Path(payload).absolute()
            self._loading_stl_path = payload
            self.headless_panel.refresh()
        worker = model_jobs.ModelJob(
            operation, payload, self.geometry_mode if operation == 'load' else None)
        self.geometry_mode_combo.setEnabled(False)      # GEOMETRY-INTEGRATION-01
        thread = model_jobs.ModelJobThread(worker)
        self._job_thread, self._job_worker, self._job_done = thread, worker, False
        worker.succeeded.connect(self._job_succeeded, Qt.QueuedConnection)
        worker.failed.connect(self._job_failed, Qt.QueuedConnection)
        worker.progress.connect(self._job_progress, Qt.QueuedConnection)
        thread.finished.connect(self._job_thread_finished, Qt.QueuedConnection)
        self.reference_plane_preview.load_button.setEnabled(False)   # GUI-01.2: was import_button
        self.calibration_button.setEnabled(False)
        self.fast_calibration_button.setEnabled(False)
        self.start_button.setEnabled(False)
        self.mesh_scale.setEnabled(False)
        self.mesh_scale_slider.setEnabled(False)
        self.model_progress.setRange(0, 0)
        self.model_progress.show()
        if operation == 'calibration':
            self.fast_calibration_cancel_button.setEnabled(True)
            self.fast_calibration_cancel_button.show()
        self.model_cancel_button.setEnabled(True)
        self.model_cancel_button.setVisible(operation == 'load')
        self.path_status.setText({
            'load': 'STL betöltése folyamatban…',
            'calibration': 'Gyors kinematikai mérés előkészítése…',
        }.get(operation, 'Háttérfeldolgozás folyamatban…'))
        self._log_event(
            'model_job_started', operation=operation,
            filename=(Path(str(payload)).name if operation == 'load' else None))
        thread.launch()
        return True

    # -- GEOMETRY-CLOSEOUT-02: queued results, bounded cancel and close ------------------
    def _job_wanted(self, job):
        """Not the late result of an abandoned load, nor of one that was cancelled."""
        return job is self._job_worker and not (
            job.operation == 'load' and job.cancel_requested)

    def _job_succeeded(self, job, result):
        if self._job_wanted(job):
            self._job_done = True
            self._model_job_succeeded(result)

    def _job_failed(self, job, message):
        if self._job_wanted(job):
            self._job_done = True
            self._model_job_failed(message)
        else:
            self._log_event('model_job_failed_after_cancel', operation=job.operation,
                            error=message, category=job.error_category)

    def _job_progress(self, job, counts):
        if self._job_wanted(job):
            self._calibration_job_progress(counts)

    def _job_thread_finished(self):
        model_jobs.reap()
        if self._job_thread is not None and not model_jobs.is_live(self._job_thread):
            self._model_job_finished()

    def cancel_model_load(self):
        """Cancel the running STL load; the current model stays. The load stops after its
        current step, or is abandoned after ``LOAD_CANCEL_LIMIT_MS``."""
        if self._job_kind != 'load' or self._job_worker is None:
            return False
        if not self._job_done:
            self._job_worker.request_cancel()
            self.path_status.setText('STL-betöltés megszakítása…')
        self.model_cancel_button.setEnabled(False)
        if not self._job_cancel_timer.isActive():
            self._job_cancel_timer.start()
        return True

    def _abandon_model_job(self):
        """The load did not stop in time. Its thread goes on unseen (it only reads files) and
        its result is dropped; the window is free again."""
        if self._job_thread is not None:
            self._log_event('model_job_abandoned', operation=self._job_kind,
                            filename=getattr(self._loading_stl_path, 'name', None),
                            seconds=self._job_seconds())
            self._model_job_finished()

    def _calibration_job_progress(self, counts):
        if self._job_kind != 'calibration':
            return
        processed, total = counts[:2]
        persisted = counts[2] if len(counts) > 2 else None
        self.model_progress.setRange(0, 100)
        self.model_progress.setValue(100 * processed // max(1, total))
        text = f'Gyors kinematikai mérés | Feldolgozva: {processed:,}/{total:,}'
        if persisted is not None:
            text += f' | Tartósan mentve: {persisted:,}'
        self.path_status.setText(text)

    def cancel_fast_calibration(self):
        """Stop the fast sweep; stored samples stay, the run stays unfinished."""
        if self._job_kind == 'calibration' and self._job_worker is not None:
            self._job_worker.request_cancel()
            self.fast_calibration_cancel_button.setEnabled(False)
            self.path_status.setText('Gyors kinematikai mérés leállítása…')

    def _show_fast_calibration_result(self, result):
        """Show counts and the detail log; success only for a complete, stored run."""
        self.last_fast_calibration = result
        persistence = result.get('persistence')
        stored_ok = persistence is None or persistence.get('state') == 'COMPLETED'
        complete = bool(result.get('completed', True)) and stored_ok
        if complete:
            title = 'Gyors kinematikai mérés kész'
        elif result.get('cancelled'):
            title = 'Gyors kinematikai mérés MEGSZAKÍTVA – részleges, nem befejezett futás'
        else:
            title = 'Gyors kinematikai mérés HIBA – a minták mentése hiányos'
        lines = [
            title,
            f'Feldolgozva: {result["processed_points"]:,}/{result["total_points"]:,} '
            f'| Elérhető: {result["kinematic_ok"]:,} '
            f'| Hibás: {result["failure_count"]:,} '
            f'| Idő: {result["elapsed_seconds"]:.2f} s']
        if persistence is not None:
            lines.append(
                f'Tartósan mentve: {persistence["persisted_samples"]:,}/'
                f'{persistence["planned_samples"]:,} minta '
                f'({persistence["state"]}) · biztonsági besorolás: UNKNOWN')
            lines.append(f'Részletes napló: {persistence["detail_log"]}')
            if persistence.get('error'):
                lines.append(f'Hiba: {persistence["error"]}')
        self.path_status.setText('\n'.join(lines))
        self._log_event('calibration_fast_finished' if complete
                        else 'calibration_fast_incomplete', **result)
        if not complete and not result.get('cancelled'):
            QMessageBox.warning(self, 'Gyors kinematikai mérés', '\n'.join(lines))

    def _model_job_succeeded(self, result):
        """Worker results arrive on the GUI thread and update widgets here."""
        try:
            if self._job_kind == 'load':
                shown = time.perf_counter()
                result = self._accept_geometry_preparation(result)   # GEOMETRY-INTEGRATION-01
                self.reference_plane_preview.use_prepared(self._job_worker.slicing_mesh)
                self._replace_model(result, stl_path=self._loading_stl_path)
                self.path_status.setText(
                    f'STL betöltve: {len(result.faces):,} háromszög. '
                    'A szeletelési nézetek a négynézetes munkaterületen frissültek.')
                self._log_loaded_model(result, time.perf_counter() - shown)
                self._report_geometry_preparation()         # GEOMETRY-INTEGRATION-01
                self.status.setText(
                    f'STL beolvasva | Méretek: '
                    f'{result.extents[0]:.2f} × {result.extents[1]:.2f} × '
                    f'{result.extents[2]:.2f} mm')
            elif self._job_kind == 'calibration':
                self._show_fast_calibration_result(result)
                return
            self.request_render()
        except Exception as exc:
            self._model_job_failed(f'{type(exc).__name__}: {exc}',
                                   traceback.format_exc().splitlines())

    def _model_job_failed(self, message, trace=None):
        action = {
            'load': 'STL import',
            'calibration': 'Gyors kinematikai mérés',
        }.get(self._job_kind, 'Háttérfeldolgozás')
        category = getattr(self._job_worker, 'error_category', None) or 'PROGRAM'
        note = LOAD_ERROR_NOTES[category] if self._job_kind == 'load' else ''
        trace = trace or getattr(self._job_worker, 'error_traceback', None)
        self._log_event('model_job_failed', operation=self._job_kind,
                        error=message, category=category,
                        filename=getattr(self._loading_stl_path, 'name', None),
                        geometry_mode=getattr(self._job_worker, 'geometry_mode', None),
                        seconds=self._job_seconds(),
                        **({'traceback': trace} if category == 'PROGRAM' else {}))
        rejected = getattr(self._job_worker, 'rejection', None)     # GEOMETRY-CLOSEOUT-01
        if rejected is not None:
            from core.slicing import geometry_integration as gi
            collected = self._collect_geometry(
                gi.collect_rejection, rejected, source_ref='gui:load:{}:{}'.format(
                    rejected['mode'], rejected['source']['file_sha256']))
        else:
            collected = ''
        self.path_status.setText(f'{action} hiba: {message}{collected}')
        QMessageBox.critical(self, f'{action} hiba', f'{message}\n\n{note}'.strip())

    def _model_job_finished(self):
        cancelled = (self._job_kind == 'load' and not self._job_done
                     and self._job_worker.cancel_requested)
        cancelled_name = getattr(self._loading_stl_path, 'name', None)
        self._job_cancel_timer.stop()
        self._job_thread = None
        self._job_worker = None
        self._job_kind = None
        self._loading_stl_path = None
        self.reference_plane_preview.load_button.setEnabled(True)    # GUI-01.2: was import_button
        self.geometry_mode_combo.setEnabled(True)       # GEOMETRY-INTEGRATION-01
        self.calibration_button.setEnabled(True)
        self.fast_calibration_button.setEnabled(True)
        self.start_button.setEnabled(True)
        self.mesh_scale.setEnabled(not self._is_calibration_model())
        self.mesh_scale_slider.setEnabled(not self._is_calibration_model())
        self.model_progress.hide()
        self.fast_calibration_cancel_button.hide()
        self.model_cancel_button.hide()
        self._apply_motion_lock()
        if cancelled:
            self._log_event('model_job_cancelled', operation='load', filename=cancelled_name,
                            seconds=self._job_seconds(), message='STL-betöltés megszakítva: '
                            f'{cancelled_name}, {self._job_seconds():.1f} s után')
            self.path_status.setText('Az STL betöltése megszakítva; az előző modell maradt.')
        if self._close_after_job:
            self._close_after_job = False
            self.close()

    def closeEvent(self, event):
        if self.headless_panel.busy:
            event.ignore()
            self.headless_panel.status.setText(
                'A headless futás még tart. Állítsd le vagy várd meg a bezárás előtt.')
            return
        if self._sphere_fast_process is not None:
            event.ignore()
            self.sphere_fast_status.setText('A gömbkalibráció még fut.')
            return
        if self._job_thread is not None and self._job_kind == 'load':
            event.ignore()                       # GEOMETRY-CLOSEOUT-02: closes by itself
            self._close_after_job = self.cancel_model_load()
            self.path_status.setText(
                'Az STL betöltésének megszakítása; utána az ablak bezárul…')
            return
        if self._job_thread is not None:
            event.ignore()
            self.path_status.setText(
                'A háttérfeldolgozás még fut. Várd meg a befejezését a bezárás előtt.')
            return
        self.reference_plane_preview.shutdown()   # VIS-02: no timer left running
        self._finish_live_calibration_log('window_closed')
        self._log_scale()
        self._log_event('window_closed')
        super().closeEvent(event)

    def _is_calibration_model(self):
        return (self.mesh is not None and self.mesh is self._calibration_mesh
                and (self._calibration_path is None
                     or self.segments is self._calibration_path.segments))

    def _replace_model(self, mesh, *, stl_path=None):
        self._apply_geometry_preparation(mesh)          # GEOMETRY-INTEGRATION-01
        if self._calibration_dialog is not None and self._is_calibration_model():
            self._calibration_dialog.set_status('Modellváltás · a teszt leállt')
        self._finish_live_calibration_log('model_replaced')
        self.mesh = mesh
        self._model_stl_path = stl_path
        self.segments = []
        self._calibration_path = None
        self._calibration_settings = None
        self._clear_path_playback()
        with QSignalBlocker(self.mesh_scale), QSignalBlocker(self.mesh_scale_slider):
            self.mesh_scale.setValue(1.0)
            self.mesh_scale_slider.setValue(100)
        self._scale_log_timer.stop()              # RUNTIME-LOG-01
        self._logged_scale = 1.0
        self.viewer.invalidate_geometry()
        calibration = self._is_calibration_model()
        self.calibration_controls.setVisible(True)   # also the headless cube settings
        self.mesh_scale.setEnabled(not calibration)
        self.mesh_scale_slider.setEnabled(not calibration)
        self._sync_reference_plane_model()        # VIS-02: all slice views follow
        self.headless_panel.refresh()

    def load_calibration_cube(self):
        if self._job_thread is not None or not self._motion_allowed():
            return
        if self._calibration_mesh is None:
            self._calibration_mesh = calibration_mesh()
        self._replace_model(self._calibration_mesh)
        self.view_selector.setCurrentText('Munkatér')
        if not self._prepare_calibration_path():
            self.update_scene()

    def run_calibration_test(self):
        if self._job_thread is not None or not self._motion_allowed():
            return
        if self._is_calibration_model():
            if not self._prepare_calibration_path(refresh=True):
                return
        else:
            self.load_calibration_cube()
        if self._calibration_path is None:
            return
        if self._calibration_dialog is None:
            self._calibration_dialog = CalibrationDialog(self)
        self._calibration_dialog.show()
        self._calibration_dialog.raise_()
        self.start_path()

    def run_fast_calibration_test(self):
        """Check the cube in a worker without moving the current machine."""
        if self._job_thread is not None or not self._motion_allowed():
            return
        if self.path_timer.isActive():
            self.pause_path()
        if self._calibration_mesh is None:      # a nézetbe nem kerül fel
            self._calibration_mesh = calibration_mesh()
        self._start_model_job('calibration', (
            self._calibration_mesh, copy.deepcopy(self.machine),
            self._calibration_form_settings(), self._fast_calibration_recording()))

    def _fast_calibration_recording(self):
        """Where the worker stores every sample (None disables storage)."""
        if self.learning_db_path is None:
            return None
        return {'database': str(self.learning_db_path),
                'log_dir': str(self.detail_log_dir),
                'software_version': _software_version()}

    def _reset_calibration_progress(self):
        self._calibration_index = -1
        self._calibration_failures = 0
        self._calibration_max_tilt_error = None
        self._calibration_first_failure = None
        self._calibration_poses_checked = 0
        self._calibration_collisions = 0
        self._calibration_started_at = None

    def _calibration_form_settings(self):
        return {
            'spacing_mm': self.calibration_spacing.currentData(),
            'layer_height': self.calibration_layer_height.value(),
            'min_tilt_deg': self.calibration_min_tilt.value(),
            'max_tilt_deg': self.calibration_max_tilt.value(),
            'tilt_step_deg': self.calibration_tilt_step.value(),
            'azimuth_step_deg': self.calibration_azimuth_step.value(),
        }

    def _finish_live_calibration_log(self, reason):
        if self._calibration_started_at is None:
            return
        processed = self._calibration_index + 1
        self._log_event(
            'calibration_live_finished', reason=reason,
            total_points=len(self._calibration_path.targets),
            processed_points=processed,
            kinematic_ok=processed - self._calibration_failures,
            failure_count=self._calibration_failures,
            first_failure=self._calibration_first_failure,
            poses_checked=self._calibration_poses_checked,
            collisions=self._calibration_collisions,
            elapsed_seconds=round(time.perf_counter() - self._calibration_started_at, 3),
            **self._profile_log_fields())
        self._calibration_started_at = None

    def _prepare_calibration_path(self, refresh=False):
        settings = self._calibration_form_settings()
        if not refresh and settings == self._calibration_settings:
            return True
        try:
            path = generate_calibration_path(self.mesh, **settings)
        except ValueError as exc:
            self.path_timer.stop()
            self.path_status.setText(str(exc))
            return False
        self._clear_path_playback()
        self._calibration_path = path
        self._calibration_settings = settings
        self.segments = path.segments
        self.viewer.invalidate_geometry()
        self.path_status.setText(
            f'Tesztkocka | Rétegek: {len(path.segments)} | '
            f'Rácspontok: {len(path.targets) // path.samples_per_point:,} | '
            f'Orientációs minták: {len(path.targets):,}')
        self.update_scene()
        return True

    def step_calibration(self):
        if (self._job_thread is not None or not self._is_calibration_model()
                or not self._motion_allowed()):
            return
        self.pause_path()
        if self._prepare_calibration_path():
            self._advance_calibration(explicit_step=True)

    def _advance_calibration(self, *, explicit_step=False):
        path = self._calibration_path
        if path is None:
            return
        index = self._calibration_index + 1
        if index >= len(path.targets):
            self.path_timer.stop()
            return
        self._calibration_index = index
        target = path.targets[index]
        requested = path.orientations[index % path.samples_per_point]
        local = np.array((target.x, target.y, target.z))
        normal = np.array((target.nx, target.ny, target.nz))
        error = None
        try:
            self.machine.apply_local_target(local, normal)
        except (ValueError, FloatingPointError) as exc:
            error = str(exc)

        world = self.machine.nozzle_position()
        actual_local = self.machine.bed.world_to_local(world)
        actual_normal = self.machine.bed.normal()
        self.follow_world_xy = tuple(world[:2])
        self.desired_world_position = self.machine.bed.local_to_world(local)
        self.desired_local_position = local
        self.actual_local_position = actual_local
        self.desired_surface_normal = normal
        self.desired_orientation = requested
        self.actual_bed_orientation = self.machine.bed.orientation()
        self.position_error_mm = float(np.linalg.norm(actual_local - local))
        self.orientation_error_deg = math.degrees(math.atan2(
            np.linalg.norm(np.cross(actual_normal, normal)),
            np.dot(actual_normal, normal)))
        tilt_error = abs(self.actual_bed_orientation[0] - requested[0])
        if error is None:
            self._calibration_max_tilt_error = max(
                self._calibration_max_tilt_error or 0.0, tilt_error)
            if max(self.position_error_mm, self.orientation_error_deg) > 1e-6:
                error = 'A pozíció vagy orientáció eltér a kért értéktől.'
        self.tracking_valid = error is None
        self.collision_report = None
        dialog = self._calibration_dialog
        if dialog is not None and dialog.isVisible():
            self.collision_report = self.collision_world.check_pose(
                self.machine, check_future=False)
            self._calibration_poses_checked += 1
            self._calibration_collisions += int(self.collision_report.collided)
        first_failure = error is not None and self._calibration_first_failure is None
        if error is not None:
            self._calibration_failures += 1
            if first_failure:
                self._calibration_first_failure = {'index': index, 'error': error}

        self._syncing_axes = True
        try:
            self._show_bed_axes()
            self._set_axis_value('X', world[0])
            self._set_axis_value('Y', world[1])
        finally:
            self._syncing_axes = False
        done = index + 1 == len(path.targets)
        if done:
            self.path_timer.stop()
        if dialog is not None and dialog.isVisible():
            dialog.update_sample(
                self.machine, index=index, total=len(path.targets), target=target,
                valid=self.tracking_valid, failures=self._calibration_failures,
                error=error, collision_report=self.collision_report)
            if done:
                dialog.set_status('Teszt befejezve')
        progress = 'Vizsgálat kész' if done else 'Tesztkocka'
        max_error = self._calibration_max_tilt_error
        max_error_text = '—' if max_error is None else f'{max_error:.6f}°'
        self.path_status.setText(
            f'{progress} | Minta: {index + 1:,}/{len(path.targets):,} | '
            f'Réteg: {target.layer + 1}/{len(path.segments)} | '
            f'Hibás minták: {self._calibration_failures:,}\n'
            f'Max. dőlési hiba az elért mintákon: {max_error_text}'
            + (f'\n{error}' if error else ''))
        if self.runtime_log is not None and (explicit_step or index == 0 or done or first_failure
                                             or (index + 1) % _CALIBRATION_LOG_INTERVAL == 0):
            self._log_event(
                'calibration_sample', index=index, layer=target.layer,
                local_position=local.tolist(), requested_tilt=requested[0],
                requested_azimuth=requested[1],
                actual_tilt=self.actual_bed_orientation[0],
                actual_azimuth=self.actual_bed_orientation[1],
                orientation_error_deg=self.orientation_error_deg,
                position_error_mm=self.position_error_mm, error=error,
                collision=(None if self.collision_report is None
                           else bool(self.collision_report.collided)),
                collision_checked=self.collision_report is not None,
                collision_contacts=(
                    [] if self.collision_report is None
                    else [contact.kind for contact in self.collision_report.contacts]),
                minimum_distance_mm=(
                    None if self.collision_report is None
                    else self.collision_report.minimum_distance_mm),
                **self._profile_log_fields())
        if done:
            self._finish_live_calibration_log('completed')
        self.update_scene(log_scene=False)


    def start_path(self):
        """Start (or continue) the GUI cube test playback."""
        if self._job_thread is not None or self.path_timer.isActive():
            return
        if not self._motion_allowed():
            return
        if not self._is_calibration_model():
            self.path_status.setText('A lejátszás a GUI-kockateszthez tartozik: indítsd a '
                                     '„Kockateszt · élő nézet” gombbal.')
            return
        self.fault_log = []
        self._set_overrun(False)
        if not self._prepare_calibration_path():
            return
        if self._calibration_index + 1 == len(self._calibration_path.targets):
            self._reset_calibration_progress()
        if self._calibration_started_at is None:
            self._calibration_started_at = time.perf_counter()
            self._log_event(
                'calibration_live_started',
                settings=self._calibration_settings,
                total_points=len(self._calibration_path.targets),
                processed_points=self._calibration_index + 1,
                sample_log_interval=_CALIBRATION_LOG_INTERVAL,
                **self._profile_log_fields())
        if self._calibration_dialog is not None and self._calibration_dialog.isVisible():
            if self._calibration_index < 0:
                self._calibration_dialog.start_run(
                    self.machine, len(self._calibration_path.targets))
            self._calibration_dialog.set_status('Teszt fut')
        self.path_timer.start()
        self._advance_calibration()

    def pause_path(self):
        self._log_event('path_paused', index=self._calibration_index)
        self.path_timer.stop()
        if self._calibration_dialog is not None and self._is_calibration_model():
            self._calibration_dialog.set_status('Teszt szünetel')

    def stop_path(self):
        self._log_event('path_stopped', index=self._calibration_index)
        self._finish_live_calibration_log('stopped')
        self._clear_path_playback()
        if self._calibration_dialog is not None and self._is_calibration_model():
            self._calibration_dialog.set_status('Teszt leállítva')
        self.path_status.setText('Tesztkocka leállítva; készen áll az újraindításra.')
        self.update_scene()

    def _clear_path_playback(self):
        self._finish_live_calibration_log('reset')
        self._reset_calibration_progress()
        self.path_timer.stop()
        self.follow_world_xy = None
        self.desired_world_position = None
        self.desired_local_position = None
        self.actual_local_position = None
        self.desired_surface_normal = None
        self.desired_orientation = None
        self.actual_bed_orientation = None
        self.orientation_error_deg = None
        self.position_error_mm = None
        self.tracking_valid = None
        self.collision_report = None
        self._collision_report_override = False
        self.collision_report_hypothetical = False

    def advance_path(self):
        """One GUI cube test step per timer tick."""
        if self._is_calibration_model():
            self._advance_calibration()
        else:
            self.path_timer.stop()

    def import_stl(self):
        """Queue STL loading so large files do not block the Qt event loop."""
        if self._job_thread is not None:
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, 'STL modell megnyitása', str(model_directory(_PROJECT_ROOT)),
            'STL mesh (*.stl *.STL);;Minden fájl (*)')
        if filename:
            self._start_model_job('load', filename)

    def dragEnterEvent(self, event):
        """Accept dropped STL files anywhere over the main window."""
        if event.mimeData().hasUrls() and any(
                url.toLocalFile().lower().endswith('.stl')
                for url in event.mimeData().urls()):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event):
        """Load the first dropped STL through the same background worker."""
        if self._job_thread is not None:
            event.ignore()
            return
        for url in event.mimeData().urls():
            filename = url.toLocalFile()
            if filename.lower().endswith('.stl'):
                self._log_event('stl_drop_import_requested',
                                filename=Path(filename).name)
                self._start_model_job('load', filename)
                event.acceptProposedAction()
                return
        event.ignore()

