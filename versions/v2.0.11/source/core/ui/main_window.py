"""Interactive 3D view of the TriPointBed and fixed-level cup head."""
import copy
import csv
from dataclasses import replace
from bisect import bisect_right
import json
import math
import os
import re
import sys
from pathlib import Path
import time
import numpy as np
from PySide6.QtCore import QPoint, Qt, QTimer, QThread, QSignalBlocker
from PySide6.QtGui import QGuiApplication
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog,
    QHBoxLayout, QLabel,
    QMainWindow, QPushButton, QSlider, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QHeaderView, QMessageBox, QFormLayout, QScrollArea,
    QSizePolicy, QProgressBar, QGroupBox, QToolButton, QPlainTextEdit, QSplitter)
from core.machine import CollisionWorld, MachineSimulator
from core.machine import machine_profiles as mp
from core.machine.calibration import calibration_mesh, generate_calibration_path
from core.machine.path_follower import ToolpathFollower
from core.path import build_island_records
from core.ui.calibration_dialog import CalibrationDialog
from core.ui.headless_panel import HeadlessPanel
from core.ui.model_jobs import ModelJob


_CALIBRATION_LOG_INTERVAL = 1000
_PROJECT_ROOT = Path(__file__).resolve().parents[5]


def _software_version():
    try:
        return (_PROJECT_ROOT / 'VERSION').read_text(encoding='utf-8').strip()
    except OSError:
        return '2.0.11'


try:
    from core.ui.viewport_gl import MachineViewer
except ImportError:
    # Headless test sessions use the cached Matplotlib fallback.
    from core.ui.viewport import MachineViewer


SCREEN_FRACTION = 0.88          # GUI-LAYOUT-01: initial window size / available screen
SLICE_SIDEBAR_PX = 330          # initial width of the slice control sidebar


class MainWindow(QMainWindow):
    def __init__(self, runtime_log=None, machine_profile=None):
        super().__init__()
        self.setWindowTitle('FiveAxis Slicer v2.0.11')
        self.resize(1120, 720)          # replaced by fit_to_screen() at the end of __init__
        self.runtime_log = runtime_log
        # FAST-CUBE-01: every fast cube sample goes to the EVOLVE-01 learning DB
        # and to one JSONL file per run next to the application log.
        self.learning_db_path = Path(os.environ.get('FIVEAXIS_LEARNING_DB') or (
            _PROJECT_ROOT / 'learning_db' / 'fiveaxis_learning.sqlite'))
        log_path = getattr(runtime_log, 'path', None)
        self.detail_log_dir = (Path(log_path).parent if log_path is not None
                               else _PROJECT_ROOT / 'logs')
        self.last_fast_calibration = None
        self.setAcceptDrops(True)
        # GUI-PROFILE-01: machine, collision world and every motion limit come
        # from one active machine profile. A broken profile is never replaced
        # silently by built-in limits: motion stays locked until a valid
        # profile is selected explicitly.
        requested = mp.resolve_profile_name(machine_profile)   # shared selection rule
        self.profile_error = None
        try:
            profile = mp.load_active_profile(requested)
        except mp.ProfileError as exc:
            self.profile_error = str(exc)
            profile = mp.load_active_profile(mp.LEGACY)   # display only, motion locked
        self.requested_profile_name = requested
        self.machine_profile = profile
        self.machine = profile.machine
        self.collision_world = profile.world
        self.collision_report = None
        self.collision_report_hypothetical = False
        self._collision_report_override = False
        self.deposited_local_points = []
        self.deposited_local_segments = []
        self.support_local_points = []
        self._last_follow_target = None
        self.mesh = None
        self._calibration_mesh = None
        self._calibration_path = None
        self._calibration_settings = None
        self._calibration_dialog = None
        self._reset_calibration_progress()
        self.segments = []
        self.islands = ()
        self._job_thread = None
        self._job_worker = None
        self._job_kind = None
        self._job_slice_settings = None
        self._job_start_after_slice = False
        self._slice_settings = None
        self._slicing_in_progress = False
        self._max_preview_layers = 10  # Limit layers during/after slicing
        self.follower = ToolpathFollower()
        self._loaded_path_mode = None
        self.csv_frames = []
        self.csv_index = 0
        self.csv_source = ''
        self.csv_started_at = None
        self.csv_timeline = []
        self.path_timer = QTimer(self)
        self.path_timer.setInterval(50)
        self.path_timer.timeout.connect(self.advance_path)
        self.visual_preview_timer = QTimer(self)
        self.visual_preview_timer.setInterval(50)
        self.visual_preview_timer.timeout.connect(self.advance_visual_preview)
        self.csv_timer = QTimer(self)
        self.csv_timer.setInterval(50)
        self.csv_timer.timeout.connect(self.advance_csv)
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
        self.follow_bed_tilt_deg = 0.0
        # Faulty motion is stored here; playback continues and shows OVERRUN.
        self.fault_log = []
        self.follow_bed_rotation_deg = 0.0
        self.path_orientation_defaulted = False
        self.failed_follow_target = None
        self.failed_path_message = None
        self._path_batch_refresh = False
        self.visual_preview_active = False
        self.visual_preview_finished = False
        self.visual_preview_index = 0
        self._syncing_axes = False
        root = QWidget(); self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        self.main_layout = layout
        layout.setContentsMargins(0, 0, 0, 0)
        controls = QVBoxLayout()
        self.profile_group = QGroupBox('Gépprofil')
        profile_layout = QVBoxLayout(self.profile_group)
        self.profile_selector = QComboBox()
        self.profile_selector.setObjectName('machine_profile_selector')
        for name in mp.PROFILES:
            self.profile_selector.addItem(name, name)
        self.profile_selector.setCurrentIndex(self.profile_selector.findData(profile.name))
        self.profile_selector.activated.connect(
            lambda index: self.set_machine_profile(self.profile_selector.itemData(index)))
        profile_layout.addWidget(self.profile_selector)
        self.profile_label = QLabel()
        self.profile_label.setObjectName('machine_profile_limits')
        self.profile_label.setWordWrap(True)
        self.profile_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        profile_layout.addWidget(self.profile_label)
        controls.addWidget(self.profile_group)
        self._build_klipper_group(controls)
        # Simplified sidebar: profile, headless launcher, view and manual axes are
        # always shown; slicing, playback and the in-GUI cube tests sit in the
        # collapsed "Haladó" section (same widgets, same behaviour).
        # TASK-02.7.6B.VIS-01/02: reference plane slicing views, integrated in the main
        # window (read-only: never moves the machine or changes the profile).
        self.reference_plane_button = QPushButton('Négymezős szeletelési nézet')
        self.reference_plane_button.setObjectName('reference_plane_preview_button')
        self.reference_plane_button.setToolTip(
            'Reference Plane Slicing: 36 sík / 72 dőlésirány – 3D, U–V, XY és gépnézet '
            'egy ablakban (csak vizuális ellenőrzés).')
        self.reference_plane_button.clicked.connect(self.open_reference_plane_preview)
        controls.addWidget(self.reference_plane_button)
        self.reference_plane_preview = None
        self.headless_panel = HeadlessPanel(self, _PROJECT_ROOT)
        controls.addWidget(self.headless_panel)
        self.advanced_toggle = QToolButton()
        self.advanced_toggle.setText('Haladó: szeletelés, lejátszás, GUI-kockateszt')
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.advanced_toggle.setArrowType(Qt.RightArrow)
        self.advanced_box = QWidget()
        advanced = QVBoxLayout(self.advanced_box)
        advanced.setContentsMargins(0, 0, 0, 0)
        self.advanced_box.setVisible(False)
        self.advanced_toggle.toggled.connect(self._toggle_advanced)
        self.import_button = QPushButton('STL importálása')
        self.import_button.clicked.connect(self.import_stl)
        advanced.addWidget(self.import_button)
        self.calibration_button = QPushButton('Kockateszt · élő nézet')
        self.calibration_button.clicked.connect(self.run_calibration_test)
        self.fast_calibration_button = QPushButton('Kockateszt · gyors mérés')
        self.fast_calibration_button.clicked.connect(self.run_fast_calibration_test)
        self.fast_calibration_button.setToolTip(
            'A kijelölt rács összes pontjának kinematikai ellenőrzése.')
        calibration_row = QHBoxLayout()
        calibration_row.addWidget(self.calibration_button)
        calibration_row.addWidget(self.fast_calibration_button)
        advanced.addLayout(calibration_row)
        self.fast_calibration_cancel_button = QPushButton('Gyors mérés leállítása')
        self.fast_calibration_cancel_button.clicked.connect(self.cancel_fast_calibration)
        self.fast_calibration_cancel_button.hide()
        advanced.addWidget(self.fast_calibration_cancel_button)
        self.sphere_fast_button = QPushButton('Gömb STL · gyorskalibráció')
        self.sphere_fast_button.setObjectName('sphere_fast_calibration_button')
        self.sphere_fast_button.clicked.connect(self.start_sphere_fast_calibration)
        self.headless_panel.layout().insertWidget(4, self.sphere_fast_button)
        self.sphere_fast_status = QLabel()
        self.sphere_fast_status.setWordWrap(True)
        self.sphere_fast_status.hide()
        self.headless_panel.layout().insertWidget(5, self.sphere_fast_status)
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
        advanced.addWidget(self.calibration_step_button)
        # The cube settings drive both the headless cube and the GUI cube tests.
        self.headless_panel.layout().insertWidget(6, self.calibration_controls)
        scale_row = QHBoxLayout()
        scale_row.addWidget(self._label('STL méret'))
        self.mesh_scale = self._spin(.01, 10.0, 1.0, .01)
        self.mesh_scale.setSuffix(' ×')
        self.mesh_scale.valueChanged.connect(self._mesh_scale_changed)
        scale_row.addWidget(self.mesh_scale)
        self.mesh_scale_slider = QSlider(Qt.Horizontal)
        self.mesh_scale_slider.setRange(1, 1000)
        self.mesh_scale_slider.setValue(100)
        self.mesh_scale_slider.valueChanged.connect(
            lambda value: self.mesh_scale.setValue(value / 100.0))
        scale_row.addWidget(self.mesh_scale_slider)
        advanced.addLayout(scale_row)
        self.slicer_controls = QWidget()
        slicer_form = QFormLayout(self.slicer_controls)
        slicer_form.setContentsMargins(0, 0, 0, 0)
        self.layer_height = self._spin(.05, 5.0, .25, .05)
        self.infill = self._spin(0.0, 100.0, 20.0, 5.0)
        self.layer_height.setDecimals(6)
        self.infill.setDecimals(6)
        self.infill.setSuffix(' %')
        self.infill_angle = self._spin(0.0, 180.0, 0.0, 5.0)
        self.infill_angle.setDecimals(6)
        self.infill_angle.setSuffix(' °')
        slicer_form.addRow(self._label('Rétegmagasság'), self.layer_height)
        slicer_form.addRow(self._label('Infill'), self.infill)
        slicer_form.addRow(self._label('Infill szög'), self.infill_angle)
        advanced.addWidget(self.slicer_controls)
        self.slice_button = QPushButton('STL szeletelése')
        self.slice_button.clicked.connect(self.generate_toolpath)
        advanced.addWidget(self.slice_button)
        view_row = QHBoxLayout()
        view_row.addWidget(self._label('3D nézet'))
        self.view_selector = QComboBox()
        self.view_selector.addItems(['Munkatér', 'Fej közelről', 'Teljes gép'])
        self.view_selector.setCurrentText('Teljes gép')
        view_row.addWidget(self.view_selector)
        controls.addLayout(view_row)
        path_mode_row = QHBoxLayout()
        path_mode_row.addWidget(self._label('Lejátszási mód'))
        self.path_mode_selector = QComboBox()
        self.path_mode_selector.addItem(
            'Csak periméterkövetés', 'perimeter')
        self.path_mode_selector.addItem(
            'Teljes építési pálya', 'full')
        self.path_mode_selector.currentIndexChanged.connect(
            self._path_mode_changed)
        path_mode_row.addWidget(self.path_mode_selector)
        advanced.addLayout(path_mode_row)
        follow_row = QHBoxLayout()
        self.start_button = QPushButton('Start')
        self.start_button.clicked.connect(self.start_path)
        self.pause_button = QPushButton('Pause')
        self.pause_button.clicked.connect(self.pause_path)
        self.stop_button = QPushButton('Stop')
        self.stop_button.clicked.connect(self.stop_path)
        follow_row.addWidget(self.start_button)
        follow_row.addWidget(self.pause_button)
        follow_row.addWidget(self.stop_button)
        advanced.addLayout(follow_row)
        speed_row = QHBoxLayout()
        speed_row.addWidget(self._label('Pályasebesség'))
        self.path_speed = self._spin(1, 50, 5, 1)
        self.path_speed.setSuffix(' pont/tick')
        self.path_speed_slider = QSlider(Qt.Horizontal)
        self.path_speed_slider.setRange(1, 50)
        self.path_speed_slider.setValue(5)
        self.path_speed_slider.valueChanged.connect(
            lambda value: self.path_speed.setValue(value))
        self.path_speed.valueChanged.connect(
            lambda value: self.path_speed_slider.setValue(round(value)))
        speed_row.addWidget(self.path_speed)
        speed_row.addWidget(self.path_speed_slider)
        advanced.addLayout(speed_row)
        self.path_status = QLabel('Nincs szeletelt kontúrpálya.')
        self.path_status.setWordWrap(True)
        controls.addWidget(self.path_status)
        self.model_progress = QProgressBar()
        self.model_progress.setRange(0, 0)
        self.model_progress.setTextVisible(False)
        self.model_progress.hide()
        controls.addWidget(self.model_progress)
        self.target_status = QLabel('Célpozíció: —\nTényleges fúvóka: —\n3D pozícióhiba: —\nOrientáció: —\nGépállapot: —')
        self.target_status.setWordWrap(True)
        controls.addWidget(self.target_status)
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
        self.status = self._label(''); controls.addWidget(self.status)
        controls.addWidget(self.advanced_toggle)
        controls.addWidget(self.advanced_box)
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
        self._log_event('machine_profile_activated', **self._profile_log_fields())
        # Az asztal indításkor üres: a kalibrációs kocka csak a kockateszttel kerül fel.
        self._replace_model(None)
        self.view_selector.setCurrentText('Munkatér')
        self.update_scene()
        self.render_scene()
        self.fit_to_screen()

    # --- machine profile (GUI-PROFILE-01) ---------------------------------------
    def profile_limits(self):
        """The motion limits of the active profile (the single source of truth)."""
        return mp.motion_limits(self.machine_profile)

    def profile_report(self):
        """Identity, fingerprints and limits of the active profile (shared service)."""
        return mp.profile_report(self.machine_profile, self.machine)

    def _profile_log_fields(self):
        from core.machine import path_point_evaluator as ppe
        limits = self.profile_limits()
        return {'profile': limits['profile'],
                'profile_config_id': mp.profile_identity(
                    self.machine_profile, self.machine)['profile_config_id'],
                'actuator_mm': list(limits['actuator_mm']),
                'workspace_x_mm': list(limits['workspace_x_mm']),
                'workspace_y_mm': list(limits['workspace_y_mm']),
                'max_tilt_deg': limits['max_tilt_deg'],
                'plate_top_above_joints_mm': limits['plate_top_above_joints_mm'],
                'machine_fingerprint': ppe.machine_config_fingerprint(self.machine),
                'world_fingerprint': ppe.world_fingerprint(self.collision_world),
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
        self.reference_plane_preview = ReferencePlanePreview(
            parent=self, embedded=True, profile_name=self.machine_profile.name,
            max_tilt_deg=float(self.machine.bed.max_tilt),
            export_root=_PROJECT_ROOT / 'headless_results' / 'task_02_07_06b_vis_02',
            import_handler=self.import_stl)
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
        self.classic_mode_toggle = QToolButton()
        self.classic_mode_toggle.setObjectName('classic_mode_toggle')
        self.classic_mode_toggle.setCheckable(True)
        self.classic_mode_toggle.setText('Klasszikus gépnézet')
        self.classic_mode_toggle.setToolTip(
            'A régi munkamód (STL + pálya a gépen): a gépnézet kitölti a munkaterületet és a betöltött STL-t, '
            'a szeletelt pályát és a munkadarab-ütközéseket is mutatja.')
        self.classic_mode_toggle.toggled.connect(lambda on: self.set_quad_mode(not on))
        bar.addWidget(self.classic_mode_toggle)
        self.quad_restore_button = QPushButton('Nézetek')
        self.quad_restore_button.setToolTip('A négy nézet visszaállítása (maximalizált nézet / '
                                            'klasszikus mód után)')
        self.quad_restore_button.setObjectName('quad_restore_button')
        self.quad_restore_button.clicked.connect(self.open_reference_plane_preview)
        bar.addWidget(self.quad_restore_button)
        # GUI-LAYOUT-01: 1 + 3 (default) or 2 × 2; the slice controls live in a sidebar
        self.layout_selector = QComboBox()
        self.layout_selector.setObjectName('layout_selector')
        for key, text in LAYOUT_TITLES.items():
            self.layout_selector.addItem(text, key)
        self.layout_selector.setToolTip('Nézetelrendezés. 1 + 3: kattints egy kis nézetre, '
                                        'és a nagy helyre kerül.')
        self.layout_selector.currentIndexChanged.connect(
            lambda _: self.quad.set_layout_mode(self.layout_selector.currentData()))
        self.quad.layout_changed.connect(self._sync_layout_selector)
        bar.addWidget(self.layout_selector)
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
        self.workspace_split = QSplitter(Qt.Horizontal)
        self.workspace_split.setObjectName('workspace_split')
        self.workspace_split.setChildrenCollapsible(False)
        self.workspace_split.addWidget(self.quad)
        self.workspace_split.addWidget(self.slice_sidebar)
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
        self.quad_mode = True
        self._set_sidebar_visible(False)
        self._update_machine_model_status()

    # -- CONFIG-SYNC-01: read-only Klipper configuration ----------------------------
    def _build_klipper_group(self, controls):
        """Read-only Klipper printer.cfg import and comparison with the active profile.
        Nothing is written to the printer or to the configuration files."""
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
        controls.addWidget(self.klipper_group)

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
        if self.klipper_config is None:
            self.klipper_sync = None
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
        """Collapse the 410 px sidebar (profile, headless, axes, Haladó); hiding it
        never stops running background work."""
        self.sidebar_scroll.setVisible(bool(shown))
        with QSignalBlocker(self.sidebar_toggle):
            self.sidebar_toggle.setChecked(bool(shown))
        self.sidebar_toggle.setText('◀ Gépvezérlés' if shown else '▶ Gépvezérlés')
        self.sidebar_toggle.setToolTip('Bal oldalsáv: gépprofil, headless futások, tengelyek, '
                                       'Haladó beállítások')

    def set_slice_sidebar_visible(self, shown):
        """GUI-LAYOUT-01: show / hide the slice control sidebar (right side)."""
        shown = bool(shown)
        if not shown and self.slice_sidebar.isVisible():
            self._slice_sidebar_width = max(self.slice_sidebar.width(),
                                            self.slice_sidebar.minimumWidth())
        self.slice_sidebar.setVisible(shown)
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
            side = max(self.slice_sidebar.minimumWidth(),
                       min(self._slice_sidebar_width, total // 3))
            self.workspace_split.setSizes([max(total - side, 1), side])

    def set_quad_mode(self, on):
        """Quad visualisation mode (machine view without workpiece) or the classic
        machine view (STL, path, workpiece collisions on the machine)."""
        self.quad_mode = bool(on)
        with QSignalBlocker(self.classic_mode_toggle):
            self.classic_mode_toggle.setChecked(not self.quad_mode)
        self.quad.panes['machine'].title.setText(
            '4 · Virtuális gép (csak gépgeometria)' if self.quad_mode
            else 'Virtuális gép – klasszikus nézet (STL, pálya, munkadarab-ütközés)')
        if self.quad_mode:
            self.quad.restore()
        else:
            self.quad.maximize('machine')
        self.viewer.invalidate_geometry()
        self.request_render()

    def open_reference_plane_preview(self):
        """VIS-02: activate the integrated four-pane workspace (no separate window);
        the embedded controller is re-used, never re-created."""
        if not self.quad_mode:
            self.set_quad_mode(True)
        else:
            self.quad.restore()
        self._sync_reference_plane_model()
        return self.reference_plane_preview

    def _sync_reference_plane_model(self):
        """The main window is the only model source: loaded STL × display scale."""
        preview = getattr(self, 'reference_plane_preview', None)
        if preview is None:
            return
        preview.profile_name = self.machine_profile.name
        preview.max_tilt_deg = float(self.machine.bed.max_tilt)
        if self.mesh is None:
            preview.set_mesh(None)
            return
        name = ('kalibrációs kocka' if self.mesh is self._calibration_mesh
                else getattr(self, '_loading_model_name', None) or 'betöltött STL')
        preview.set_mesh(self.mesh, name, scale=float(self.mesh_scale.value()))

    def _toggle_advanced(self, shown):
        self.advanced_box.setVisible(shown)
        self.advanced_toggle.setArrowType(Qt.DownArrow if shown else Qt.RightArrow)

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
        if not (project / 'modellsphere.stl').is_file():
            return False, 'Hiányzik a modellsphere.stl a projekt főmappájából.'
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
        if self.profile_error is not None:
            lines = [f'HIBA – a kért „{self.requested_profile_name}” profil nem használható; '
                     f'a mozgás tiltva, csak megjelenítés.', self.profile_error, ''] + lines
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
        self.setWindowTitle(f'FiveAxis Slicer v2.0.11 · {self.machine_profile.name}'
                            + (' · PROFILHIBA' if self.profile_error else ''))
        self.profile_label.setText(self._profile_text())
        self.profile_label.setStyleSheet('color:#c62828;' if self.profile_error else '')
        with QSignalBlocker(self.profile_selector):
            self.profile_selector.setCurrentIndex(
                self.profile_selector.findData(self.machine_profile.name))
        self._apply_motion_lock()

    def set_machine_profile(self, name):
        """Activate a machine profile for GUI, kinematics, paths and collisions.

        Returns True on success. On failure the current profile stays active
        and the error is shown (never a silent fallback to default limits).
        """
        if name == self.machine_profile.name and self.profile_error is None:
            return True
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
            self.path_status.setText(f'Profilváltás sikertelen, marad: '
                                     f'{self.machine_profile.name}. {message}')
            self._apply_profile_to_controls()
            if self.isVisible():
                QMessageBox.warning(self, 'Gépprofil hiba', message)
            return False
        self.pause_path()
        self._clear_path_playback()
        self.csv_frames, self.csv_timeline = [], []
        self.requested_profile_name = name
        self.profile_error = None
        self.machine_profile = profile
        self.machine = profile.machine
        self.collision_world = profile.world
        self._calibration_settings = None      # re-sample the cube on next use
        self.viewer.invalidate_geometry()
        self.viewer.set_view_preset(self.view_selector.currentText(), self.machine)
        # TASK-02.6.1: the view draws the beam from the collision registry itself.
        self.viewer.set_machine_parts(getattr(self.collision_world, 'component_geometry', None))
        self._apply_profile_to_controls()
        self._log_event('machine_profile_activated', **self._profile_log_fields())
        self.path_status.setText(f'Aktív gépprofil: {profile.name}')
        self._sync_reference_plane_model()
        self._compare_klipper_config()            # CONFIG-SYNC-01: per profile, never merged
        self.update_scene()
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
        sphere = project / 'modellsphere.stl'
        self.sphere_fast_status.show()
        capable, reason = self._sphere_fast_capability()
        if not capable:
            self.sphere_fast_status.setText(reason)
            return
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
                collisions=counts.get('POSE_COLLISIONS_TOTAL', 0))
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self._complete_sphere_fast_calibration(error=str(exc))

    def _complete_sphere_fast_calibration(self, *, points=0, reachable=0,
                                          collisions=0, error=None):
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
        self._log_event(
            'sphere_fast_finished', points=points, reachable=reachable,
            pose_collisions=collisions, profile=self._sphere_fast_profile[0],
            report=f'headless_results/{folder}/sphere_calibration_summary.json')

    def _log_event(self, name, **fields):
        if self.runtime_log is not None:
            self.runtime_log.event(name, **fields)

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
            path_index = (self.visual_preview_index
                          if (self.visual_preview_active
                              or self.visual_preview_finished)
                          else self.follower.index)
            if (not self.follower.running and path_index == 0
                    and not self._is_calibration_model()):
                # Before playback starts the whole sliced path stays visible.
                path_index = None
            active_local_point = (
                self.desired_local_position if self._is_calibration_model() else None)
            # During slicing, limit rendered layers to speed up visualization
            segments_to_render = self.segments
            if self._slicing_in_progress and segments_to_render:
                # Show only first N layers during slicing to avoid slowdown
                max_layer = max(s.points[0].layer if s.points else -1 for s in segments_to_render)
                visible_layers = min(self._max_preview_layers, max_layer + 1)
                segments_to_render = [s for s in segments_to_render
                                     if not s.points or s.points[0].layer < visible_layers]
            if self.quad_mode:
                # VIS-02: the machine view shows the machine's own geometry only.
                args = (self.machine, None, 1.0, None, None)
                kwargs = dict(collision_report=None, deposited_points=None,
                              support_points=None, active_local_point=None)
            else:
                args = (self.machine, self.mesh, self.mesh_scale.value(), segments_to_render,
                        path_index)
                kwargs = dict(collision_report=self.collision_report,
                              deposited_points=self.deposited_local_points,
                              support_points=self.support_local_points,
                              active_local_point=active_local_point)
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
            self.visual_preview_timer.stop()
            self.visual_preview_active = False
            self.visual_preview_finished = False
            self.follow_world_xy = None
            self.desired_world_position = None
            self.desired_local_position = None
            self.actual_local_position = None
            self.desired_surface_normal = None
            self.desired_orientation = None
            self.actual_bed_orientation = None
            self.orientation_error_deg = None
            self.tracking_valid = None
            self.failed_follow_target = None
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
                if name == 'Dőlés':
                    self.follow_bed_tilt_deg = self.tilt_angle.value()
                else:
                    self.follow_bed_rotation_deg = self.rotation_angle.value()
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
        if self.segments and not self._is_calibration_model():
            self._clear_path_playback()
            self.segments = []
            self.islands = ()
            self.follower.load_segments(())
            self._slice_settings = None
            self._loaded_path_mode = None
            self.viewer.invalidate_geometry()
            self.path_status.setText('Az STL mérete megváltozott. Szeleteld újra a modellt.')
        self.collision_report = None
        self._collision_report_override = False
        self.collision_report_hypothetical = False
        self._sync_reference_plane_model()        # VIS-02: slice the scaled model
        self.update_scene()

    def update_scene(self, *, log_scene=True):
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
                deposited_points=self.deposited_local_points,
                deposited_segments=self.deposited_local_segments,
                support_points=self.support_local_points,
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
        elif self.desired_local_position is None:
            target = self.desired_world_position
            target_text = (f'Cél fúvókapozíció: '
                           f'[{target[0]:.2f}, {target[1]:.2f}, {target[2]:.2f}] mm')
            actual_text = 'Tényleges munkadarab-koordináta: CSV-minta'
            error_text = f'3D pozícióhiba: {self.position_error_mm:.4f} mm'
            desired_tilt, desired_rotation = self.desired_orientation
            actual_tilt, actual_rotation = snap['tilt_angle'], snap['rotation_angle']
            orientation_text = (f'Asztalorientáció kívánt/tényleges: '
                                f'{desired_tilt:.2f}°/{actual_tilt:.2f}°, '
                                f'{desired_rotation:.2f}°/{actual_rotation:.2f}°')
            if self.desired_surface_normal is not None:
                normal = self.desired_surface_normal
                orientation_text += (f' | Felületnormál: '
                                     f'[{normal[0]:.3f}, {normal[1]:.3f}, '
                                     f'{normal[2]:.3f}]')
            validity = 'GÉPÁLLAPOT: ' + ('ÉRVÉNYES' if self.tracking_valid else 'HIBÁS')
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
        """Run background model processing and report progress in Qt."""
        if self._job_thread is not None:
            self.path_status.setText('Egy modellművelet már folyamatban van.')
            return False
        self._job_kind = operation
        if operation == 'load':
            self._loading_model_name = Path(str(payload)).name
        thread = QThread(self)
        worker = ModelJob(operation, payload)
        worker.moveToThread(thread)
        self._job_thread, self._job_worker = thread, worker
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._model_job_succeeded)
        worker.failed.connect(self._model_job_failed)
        worker.progress.connect(self._calibration_job_progress)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(self._model_job_finished)
        thread.finished.connect(thread.deleteLater)
        self.import_button.setEnabled(False)
        self.calibration_button.setEnabled(False)
        self.fast_calibration_button.setEnabled(False)
        self.slice_button.setEnabled(False)
        self.start_button.setEnabled(False)
        self.mesh_scale.setEnabled(False)
        self.mesh_scale_slider.setEnabled(False)
        self.model_progress.setRange(0, 0)
        self.model_progress.show()
        if operation == 'calibration':
            self.fast_calibration_cancel_button.setEnabled(True)
            self.fast_calibration_cancel_button.show()
        self.path_status.setText({
            'load': 'STL betöltése folyamatban…',
            'slice': 'Szeletelés folyamatban… A kezelőfelület közben használható.',
            'calibration': 'Gyors kinematikai mérés előkészítése…',
        }.get(operation, 'Háttérfeldolgozás folyamatban…'))
        self._log_event(
            'model_job_started', operation=operation,
            filename=(Path(str(payload)).name if operation == 'load' else None))
        thread.start()
        return True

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
                self._replace_model(result)
                self.path_status.setText(
                    f'STL betöltve: {len(result.faces):,} háromszög. '
                    'Indítsd az STL szeletelését.')
                self._log_event('stl_loaded', triangles=len(result.faces),
                                vertices=len(result.vertices))
                self.status.setText(
                    f'STL beolvasva | Méretek: '
                    f'{result.extents[0]:.2f} × {result.extents[1]:.2f} × '
                    f'{result.extents[2]:.2f} mm')
            elif self._job_kind == 'slice':
                self._slicing_in_progress = False
                scale = self._job_slice_settings[0]
                islands = tuple(
                    replace(island, remaining_material_length_mm=(
                        island.remaining_material_length_mm * scale))
                    for island in build_island_records(result))
                self._clear_path_playback()
                self.segments = result
                self.islands = islands
                self._slice_settings = self._job_slice_settings
                self._load_follower_targets()
                layer_count = len({point.layer for segment in result
                                   for point in segment.points})
                self.path_status.setText(
                    f'Kontúrpontok: {self.follower.total:,} | '
                    f'Összes szakasz: {len(result):,} | '
                    f'Szeletelt szintek: {layer_count} | Szeletelés kész')
                self._log_event(
                    'slicing_finished', segments=len(result),
                    path_points=sum(len(segment.points) for segment in result),
                    follower_points=self.follower.total,
                    layer_count=layer_count,
                    island_count=len(self.islands))
            elif self._job_kind == 'calibration':
                self._show_fast_calibration_result(result)
                return
            self.request_render()
        except Exception as exc:
            self._model_job_failed(f'{type(exc).__name__}: {exc}')

    def _model_job_failed(self, message):
        self._slicing_in_progress = False
        self._job_start_after_slice = False
        action = {
            'load': 'STL import',
            'slice': 'Szeletelés',
            'calibration': 'Gyors kinematikai mérés',
        }.get(self._job_kind, 'Háttérfeldolgozás')
        self._log_event('model_job_failed', operation=self._job_kind,
                        error=message)
        self.path_status.setText(f'{action} hiba: {message}')
        QMessageBox.critical(self, f'{action} hiba', message)

    def _model_job_finished(self):
        start_after_slice = self._job_start_after_slice
        self._job_start_after_slice = False
        self._job_slice_settings = None
        self._job_thread = None
        self._job_worker = None
        self._job_kind = None
        self.import_button.setEnabled(True)
        self.calibration_button.setEnabled(True)
        self.fast_calibration_button.setEnabled(True)
        self.slice_button.setEnabled(True)
        self.start_button.setEnabled(True)
        self.mesh_scale.setEnabled(not self._is_calibration_model())
        self.mesh_scale_slider.setEnabled(not self._is_calibration_model())
        self.model_progress.hide()
        self.fast_calibration_cancel_button.hide()
        self._apply_motion_lock()
        if start_after_slice:
            self.start_path()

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
        if self._job_thread is not None and self._job_thread.isRunning():
            event.ignore()
            self.path_status.setText(
                'A háttérfeldolgozás még fut. Várd meg a befejezését a bezárás előtt.')
            return
        self.reference_plane_preview.shutdown()   # VIS-02: no timer left running
        self._finish_live_calibration_log('window_closed')
        self._log_event('window_closed')
        super().closeEvent(event)

    def _is_calibration_model(self):
        return (self.mesh is not None and self.mesh is self._calibration_mesh
                and (self._calibration_path is None
                     or self.segments is self._calibration_path.segments))

    def _replace_model(self, mesh):
        if self._calibration_dialog is not None and self._is_calibration_model():
            self._calibration_dialog.set_status('Modellváltás · a teszt leállt')
        self._finish_live_calibration_log('model_replaced')
        self.mesh = mesh
        self.segments = []
        self.islands = ()
        self.follower.load_segments(())
        self._loaded_path_mode = None
        self._slice_settings = None
        self._calibration_path = None
        self._calibration_settings = None
        self.csv_frames = []
        self.csv_source = ''
        self.csv_timeline = []
        self._clear_path_playback()
        with QSignalBlocker(self.mesh_scale), QSignalBlocker(self.mesh_scale_slider):
            self.mesh_scale.setValue(1.0)
            self.mesh_scale_slider.setValue(100)
        self.viewer.invalidate_geometry()
        calibration = self._is_calibration_model()
        self.calibration_controls.setVisible(True)   # also the headless cube settings
        self.slicer_controls.setVisible(not calibration)
        self.mesh_scale.setEnabled(not calibration)
        self.mesh_scale_slider.setEnabled(not calibration)
        self.path_mode_selector.setEnabled(not calibration)
        self.path_speed.setEnabled(not calibration)
        self.path_speed_slider.setEnabled(not calibration)
        if not calibration:
            self.path_mode_selector.setCurrentIndex(
                self.path_mode_selector.findData('full'))
        self.slice_button.setText(
            'Tesztkocka újramintavétele' if calibration else 'STL szeletelése')
        self._sync_reference_plane_model()        # VIS-02: all slice views follow

    def load_calibration_cube(self):
        if self._job_thread is not None:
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
        if (self.path_timer.isActive() or self.csv_timer.isActive()
                or self.visual_preview_timer.isActive()):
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
            elapsed_seconds=round(time.perf_counter() - self._calibration_started_at, 3))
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
        if (explicit_step or index == 0 or done or first_failure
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
                    else self.collision_report.minimum_distance_mm))
        if done:
            self._finish_live_calibration_log('completed')
        self.update_scene(log_scene=False)

    def _stl_slice_settings(self):
        return (self.mesh_scale.value(), self.layer_height.value(),
                self.infill.value(), math.radians(self.infill_angle.value()),
                self.follow_bed_tilt_deg, self.follow_bed_rotation_deg)

    def generate_toolpath(self, *, start_after=False):
        """Start nonblocking STL slicing and preserve old geometry on failure."""
        if self._job_thread is not None:
            return
        if self._is_calibration_model():
            if self._prepare_calibration_path(refresh=True) and self._calibration_dialog:
                self._calibration_dialog.set_status('Újramintavételezve · indításra kész')
            return
        if self.mesh is None:
            QMessageBox.information(self, 'Nincs STL', 'Előbb importálj egy STL modellt.')
            return
        settings = self._stl_slice_settings()
        scale, layer_height, infill, angle, tilt, rotation = settings
        layer_count = math.ceil(float(self.mesh.extents[2]) * scale / layer_height)
        if layer_count > 2500:
            QMessageBox.warning(
                self, 'Túl sok réteg',
                f'{layer_count:,} réteg keletkezne. Növeld a rétegmagasságot '
                'vagy csökkentsd az STL méretét a feldolgozás előtt.')
            return
        if self._start_model_job('slice', (self.mesh, scale, {
                'layer_height': layer_height, 'infill': infill,
                'infill_angle': angle, 'bed_tilt_deg': tilt,
                'bed_rotation_deg': rotation,
        })):
            self._slicing_in_progress = True
            self._job_slice_settings = settings
            self._job_start_after_slice = start_after

    def _current_path_mode(self):
        """Return the selected playback mode without depending on display text."""
        return self.path_mode_selector.currentData() or 'perimeter'

    def _load_follower_targets(self):
        """Load either perimeter-only or the complete explicit motion stream."""
        mode = self._current_path_mode()
        if mode == 'full':
            has_explicit_travel = any(
                getattr(segment, 'motion_type', None) == 'TRAVEL'
                or getattr(segment, 'kind', None) == 'travel'
                for segment in self.segments)
            self.follower.load_segments(
                self.segments, kind=None,
                include_travel=not has_explicit_travel)
        else:
            self.follower.load_segments(
                self.segments, kind='external_perimeter',
                include_travel=False)
        self._loaded_path_mode = mode
        return mode

    def _path_mode_changed(self):
        """Reload targets when playback is idle and keep motion state stable."""
        if not hasattr(self, 'follower') or self._is_calibration_model():
            return
        if self.follower.running:
            self.path_status.setText(
                'A lejátszási mód futás közben nem váltható át. Állítsd meg '
                'a pályát, majd válassz új módot.')
            self.path_mode_selector.blockSignals(True)
            if self._loaded_path_mode == 'full':
                self.path_mode_selector.setCurrentIndex(1)
            else:
                self.path_mode_selector.setCurrentIndex(0)
            self.path_mode_selector.blockSignals(False)
            return
        if self.segments:
            mode = self._load_follower_targets()
            self.visual_preview_index = 0
            self.visual_preview_finished = False
            self._log_event('path_mode_changed', mode=mode,
                            total_targets=self.follower.total)
            self.path_status.setText(
                f'Lejátszási mód: {self.path_mode_selector.currentText()} | '
                f'Célpontok: {self.follower.total:,}')
            self.request_render()



    def start_path(self):
        if self._job_thread is not None or self.path_timer.isActive():
            return
        if not self._motion_allowed():
            return
        self.fault_log = []
        self._set_overrun(False)
        if self._is_calibration_model():
            if not self._prepare_calibration_path():
                return
            self.csv_timer.stop()
            if self._calibration_index + 1 == len(self._calibration_path.targets):
                self._reset_calibration_progress()
            if self._calibration_started_at is None:
                self._calibration_started_at = time.perf_counter()
                self._log_event(
                    'calibration_live_started',
                    settings=self._calibration_settings,
                    total_points=len(self._calibration_path.targets),
                    processed_points=self._calibration_index + 1,
                    sample_log_interval=_CALIBRATION_LOG_INTERVAL)
            if self._calibration_dialog is not None and self._calibration_dialog.isVisible():
                if self._calibration_index < 0:
                    self._calibration_dialog.start_run(
                        self.machine, len(self._calibration_path.targets))
                self._calibration_dialog.set_status('Teszt fut')
            self.path_timer.start()
            self._advance_calibration()
            return
        if not self.segments or (self._slice_settings is not None
                                 and self._slice_settings != self._stl_slice_settings()):
            self.generate_toolpath(start_after=True)
            return
        self._log_event('path_started', total_targets=self.follower.total,
                        path_mode=self._current_path_mode())
        self.visual_preview_timer.stop()
        self.visual_preview_active = False
        self.visual_preview_finished = False
        self.visual_preview_index = 0
        self.failed_path_message = None
        self.collision_report = None
        self._collision_report_override = False
        self.collision_report_hypothetical = False
        self.deposited_local_points = []
        self.deposited_local_segments = []
        self.support_local_points = []
        self._last_follow_target = None
        if not self.follower.total or self._loaded_path_mode != self._current_path_mode():
            self._load_follower_targets()
        if not self.follower.total:
            return
        self.follower.start()
        if not self.apply_follow_target(self.follower.current):
            return
        self.path_timer.start()

    @staticmethod
    def _build_csv_timeline(frames):
        """Create cumulative seconds from XYZ/Z123 distance and F feed."""
        timeline = [0.0]
        for previous, current in zip(frames, frames[1:]):
            delta = np.array([
                current['x'] - previous['x'], current['y'] - previous['y'],
                current['z1'] - previous['z1'], current['z2'] - previous['z2'],
                current['z3'] - previous['z3'],
            ], dtype=float)
            distance = float(np.linalg.norm(delta))
            feed = max(float(current.get('feed', 0.0)), 1.0)
            # A stationary sample still receives a small temporal slot; a
            # moving sample uses F in mm/min and is not tied to render FPS.
            duration = max(distance * 60.0 / feed, 0.01) if distance else 0.05
            timeline.append(timeline[-1] + duration)
        return timeline

    def load_csv_path(self):
        """Load XY/Z1/Z2/Z3/tilt/rotation frames for viewer playback."""
        default_dir = '/Users/macbookpro/Downloads/FiveAxis-Slicer 2/examples'
        filename, _ = QFileDialog.getOpenFileName(
            self, 'CSV pálya megnyitása', default_dir,
            'CSV pálya (*.csv)')
        if not filename:
            return
        try:
            required = {'x_mm', 'y_mm', 'z1_mm', 'z2_mm', 'z3_mm',
                        'bed_tilt_deg', 'bed_rotation_deg'}
            with open(filename, newline='', encoding='utf-8-sig') as stream:
                reader = csv.DictReader(stream)
                missing = required - set(reader.fieldnames or ())
                if missing:
                    raise ValueError('Hiányzó CSV oszlopok: ' + ', '.join(sorted(missing)))
                frames = []
                for line_number, row in enumerate(reader, 2):
                    try:
                        frames.append({
                            'x': float(row['x_mm']), 'y': float(row['y_mm']),
                            'z1': float(row['z1_mm']), 'z2': float(row['z2_mm']),
                            'z3': float(row['z3_mm']),
                            'tilt': float(row['bed_tilt_deg']),
                            'rotation': float(row['bed_rotation_deg']),
                            'feed': float(row.get('feed_mm_min') or 0.0),
                        })
                    except (TypeError, ValueError) as exc:
                        raise ValueError(f'Hibás CSV sor: {line_number}') from exc
            if not frames:
                raise ValueError('A CSV nem tartalmaz mozgási mintát.')
            self.csv_frames = frames
            self.csv_index = 0
            self.csv_started_at = None
            self.csv_timeline = self._build_csv_timeline(frames)
            self.csv_source = filename
            self.follower.pause()
            self.path_timer.stop()
            self.visual_preview_timer.stop()
            self.visual_preview_active = False
            self.visual_preview_finished = False
            self.apply_csv_frame(self.csv_frames[0])
            self.path_status.setText(
                f'CSV betöltve: {len(frames)} minta | {filename}')
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, 'CSV betöltési hiba', str(exc))

    def play_csv(self):
        if not self._motion_allowed():
            return
        if not self.csv_frames:
            self.load_csv_path()
        if not self.csv_frames:
            return
        self.path_timer.stop()
        self.visual_preview_timer.stop()
        self.visual_preview_active = False
        self.visual_preview_finished = False
        self.follower.pause()
        if len(self.csv_timeline) != len(self.csv_frames):
            self.csv_timeline = self._build_csv_timeline(self.csv_frames)
        if self.csv_index >= len(self.csv_frames):
            self.csv_index = 0
        self.csv_started_at = time.perf_counter() - self.csv_timeline[self.csv_index]
        if not self.apply_csv_frame(self.csv_frames[self.csv_index]):
            return
        self.csv_timer.start()

    def advance_csv(self):
        if self.csv_started_at is None:
            self.csv_started_at = time.perf_counter()
        elapsed = time.perf_counter() - self.csv_started_at
        target_index = min(len(self.csv_frames) - 1,
                           max(0, bisect_right(self.csv_timeline, elapsed) - 1))
        if target_index <= self.csv_index:
            return
        while self.csv_index < target_index:
            self.csv_index += 1
            refresh = self.csv_index == target_index
            if not self.apply_csv_frame(self.csv_frames[self.csv_index], refresh=refresh):
                self.csv_timer.stop()
                return
        if self.csv_index >= len(self.csv_frames) - 1:
            self.csv_timer.stop()
            self.path_status.setText('CSV lejátszás kész.')

    def apply_csv_frame(self, frame, refresh=True):
        """Apply/validate one CSV frame; optionally defer expensive Qt updates."""
        old_head = self.machine.nozzle_position()
        old_motors = self.machine.bed.motors.copy()
        try:
            self.machine.set_head_xy(frame['x'], frame['y'])
            self.machine.head.z = 0.0
            self.machine.bed.set_actuators([frame['z1'], frame['z2'], frame['z3']])
            state_valid, errors = self.machine.validate_state()
            if not state_valid:
                raise ValueError('; '.join(errors))
            self.collision_report = self.collision_world.check_motion(
                self.machine, old_motors, self.machine.bed.motors.copy(),
                old_head, self.machine.nozzle_position(),
                future_workpiece=self.mesh,
                deposited_points=self.deposited_local_points,
                deposited_segments=self.deposited_local_segments,
                support_points=self.support_local_points,
                mesh_scale=self.mesh_scale.value())
            if self.collision_report.collided:
                raise ValueError(
                    'Ütközésvizsgálat: '
                    + ', '.join(contact.kind
                                for contact in self.collision_report.contacts)
                    + f' | minimális távolság: '
                    f'{self.collision_report.minimum_distance_mm:.3f} mm')
            self.collision_report_hypothetical = False
            self._collision_report_override = False
        except (ValueError, FloatingPointError) as exc:
            self.machine.bed.motors[:] = old_motors
            self.machine.set_head_xy(old_head[0], old_head[1])
            self.machine.head.z = old_head[2]
            self.csv_timer.stop()
            self.tracking_valid = False
            self._log_collision_events(self.collision_report,
                                       index=self.csv_index)
            self._collision_report_override = bool(
                self.collision_report is not None
                and self.collision_report.collided)
            self.path_status.setText(f'CSV aktuátorhiba: {exc}')
            self.update_scene()
            return False
        actual_tilt, actual_rotation = self.machine.bed.orientation()
        rotation_error = abs((actual_rotation - frame['rotation'] + 180.0) % 360.0 - 180.0)
        self.desired_world_position = np.array([frame['x'], frame['y'], 0.0])
        self.desired_orientation = (frame['tilt'], frame['rotation'])
        self.follow_world_xy = (frame['x'], frame['y'])
        self.position_error_mm = float(np.linalg.norm(
            self.machine.nozzle_position() - self.desired_world_position))
        self.tracking_valid = bool(
            state_valid and abs(actual_tilt - frame['tilt']) <= 0.01
            and rotation_error <= 0.01)
        self._log_event(
            'csv_frame_validated', index=self.csv_index,
            collision=bool(self.collision_report.collided
                            if self.collision_report is not None else False),
            future_collision=bool(self.collision_report.future_contacts
                                   if self.collision_report is not None else False),
            minimum_collision_distance_mm=(
                self.collision_report.minimum_distance_mm
                if self.collision_report is not None else None),
            kinematic_mode='physical_fixed_z')
        if not self.tracking_valid:
            self.machine.bed.motors[:] = old_motors
            self.machine.set_head_xy(old_head[0], old_head[1])
            self.machine.head.z = old_head[2]
            self.csv_timer.stop()
            self.path_status.setText(
                'CSV célállapot hibás: ' + ('; '.join(errors) or
                                            'orientáció eltérés'))
            self.update_scene()
            return False
        if not refresh:
            # Every simulation sample is validated; only the newest visible
            # sample updates Qt widgets and requests a render.
            return self.tracking_valid
        self._syncing_axes = True
        self._set_axis_value('X', frame['x'])
        self._set_axis_value('Y', frame['y'])
        for name, value in zip(('Z1', 'Z2', 'Z3'),
                               (frame['z1'], frame['z2'], frame['z3'])):
            self._set_axis_value(name, value)
        self._set_axis_value('Z ALL', np.mean(self.machine.bed.motors))
        self._set_axis_value('Dőlés', frame['tilt'])
        self._set_axis_value('Forgás', frame['rotation'])
        self._syncing_axes = False
        self.path_status.setText(
            f'CSV lejátszás: {self.csv_index + 1}/{len(self.csv_frames)} | '
            f'feed: {frame["feed"]:.0f} mm/min')
        self.update_scene()
        return self.tracking_valid

    def pause_path(self):
        self._job_start_after_slice = False
        self._log_event('path_paused', index=self.follower.index)
        self.follower.pause()
        self.path_timer.stop()
        self.visual_preview_timer.stop()
        self.visual_preview_active = False
        self.visual_preview_finished = False
        self.csv_timer.stop()
        if self._calibration_dialog is not None and self._is_calibration_model():
            self._calibration_dialog.set_status('Teszt szünetel')

    def stop_path(self):
        self._job_start_after_slice = False
        self._log_event('path_stopped', index=self.follower.index)
        self._finish_live_calibration_log('stopped')
        self._clear_path_playback()
        if self._calibration_dialog is not None and self._is_calibration_model():
            self._calibration_dialog.set_status('Teszt leállítva')
        self.path_status.setText(
            'Tesztkocka leállítva; készen áll az újraindításra.'
            if self._is_calibration_model() else
            'Pályakövetés leállítva; készen áll az újraindításra.')
        self.update_scene()

    def _clear_path_playback(self):
        self._finish_live_calibration_log('reset')
        self._reset_calibration_progress()
        self.follower.stop()
        self.path_timer.stop()
        self.visual_preview_timer.stop()
        self.visual_preview_active = False
        self.visual_preview_finished = False
        self.visual_preview_index = 0
        self.csv_timer.stop()
        self.csv_index = 0
        self.csv_started_at = None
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
        self.path_orientation_defaulted = False
        self.failed_follow_target = None
        self.failed_path_message = None
        self.collision_report = None
        self._collision_report_override = False
        self.collision_report_hypothetical = False
        self.deposited_local_points = []
        self.deposited_local_segments = []
        self.support_local_points = []
        self._last_follow_target = None

    def advance_path(self):
        if self._is_calibration_model():
            self._advance_calibration()
            return
        self._path_batch_refresh = True
        failed = False
        try:
            for _ in range(max(1, int(self.path_speed.value()))):
                target = self.follower.advance(1)
                if target is None:
                    self.path_timer.stop()
                    return
                if not self.apply_follow_target(target):
                    # Stored as a fault; the visualization keeps moving on.
                    continue
                self._log_event('path_advanced', index=self.follower.index,
                                layer=target.layer,
                                segment_id=target.segment_id,
                                segment_kind=target.segment_kind,
                                motion_type=target.motion_type,
                                extruding=target.extruding)
                if not self.follower.running:
                    break
        finally:
            self._path_batch_refresh = False
            if not failed:
                self.update_scene()
        if not failed and not self.follower.running:
            self.path_timer.stop()
            self._log_event(
                'path_completed', total_targets=self.follower.total,
                path_mode=self._current_path_mode(),
                deposited_points=len(self.deposited_local_points),
                deposited_segments=len(self.deposited_local_segments))
            self.path_status.setText(
                f'Teljes pálya elkészült: {self.follower.total:,} célpont | '
                f'Anyagszakaszok: {len(self.deposited_local_segments):,}')

    def advance_visual_preview(self):
        """Animate the complete sliced contour without changing machine state."""
        if not self.visual_preview_active or not self.follower.total:
            self.visual_preview_timer.stop()
            self.visual_preview_active = False
            return
        self.visual_preview_index = min(
            self.visual_preview_index + max(1, int(self.path_speed.value())),
            self.follower.total - 1)
        target = self.follower.targets[self.visual_preview_index]
        self.path_status.setText(
            f'Vizualizációs előnézet: {self.visual_preview_index + 1}/'
            f'{self.follower.total} | Réteg: {target.layer} | '
            'gépi pályakövetés megállt')
        self.request_render()
        if self.visual_preview_index >= self.follower.total - 1:
            self.visual_preview_timer.stop()
            self.visual_preview_active = False
            self.visual_preview_finished = True
            self.path_status.setText(
                f'Teljes szeletelt pálya megjelenítve: '
                f'{self.follower.total} kontúrpont, '
                f'{len({point.layer for point in self.follower.targets})} szint | '
                f'Gépi pályakövetés megállt | Hiba: '
                f'{self.failed_path_message or "ismeretlen hiba"}')

    def _diagnose_unreachable_collision(self, local, requested_normal,
                                        start_motors, start_head):
        """Probe an unreachable target without changing the real machine state."""
        try:
            hypothetical = copy.deepcopy(self.machine)
            hypothetical.bed.actuator_min = -float('inf')
            hypothetical.apply_local_target(
                local, requested_normal, nozzle_z=0.0, auto_nozzle_z=False)
            return self.collision_world.check_motion(
                hypothetical, start_motors,
                hypothetical.bed.motors.copy(), start_head,
                hypothetical.nozzle_position(),
                future_workpiece=self.mesh,
                deposited_points=self.deposited_local_points,
                deposited_segments=self.deposited_local_segments,
                support_points=self.support_local_points,
                mesh_scale=self.mesh_scale.value())
        except (ValueError, FloatingPointError, TypeError):
            return None

    @staticmethod
    def _same_printing_segment(previous, current):
        """Return whether two targets are adjacent points of one extrusion."""
        previous_id = getattr(previous, 'segment_id', None)
        current_id = getattr(current, 'segment_id', None)
        if previous_id is None or current_id is None:
            return False
        if previous_id != current_id:
            return False
        previous_island = getattr(previous, 'island_id', None)
        current_island = getattr(current, 'island_id', None)
        if (previous_island is not None and current_island is not None
                and previous_island != current_island):
            return False
        previous_layer = getattr(previous, 'layer_id', None)
        current_layer = getattr(current, 'layer_id', None)
        if previous_layer is None:
            previous_layer = previous.layer
        if current_layer is None:
            current_layer = current.layer
        return (previous_layer == current_layer
                and getattr(previous, 'motion_type', None)
                == getattr(current, 'motion_type', None)
                and bool(getattr(previous, 'extruding', False))
                and bool(getattr(current, 'extruding', False)))

    def _record_deposited_material(self, target, length_mm):
        """Advance island material bookkeeping after a validated extrusion."""
        island_id = getattr(target, 'island_id', None)
        layer_id = getattr(target, 'layer_id', getattr(target, 'layer', None))
        if island_id is None or not self.islands:
            return
        updated = []
        for island in self.islands:
            if island.island_id == island_id and island.layer_id == layer_id:
                completed = min(
                    island.completed_material_length_mm + float(length_mm),
                    island.completed_material_length_mm
                    + island.remaining_material_length_mm)
                remaining = max(
                    0.0,
                    island.remaining_material_length_mm - float(length_mm))
                island = replace(
                    island,
                    completed_material_length_mm=completed,
                    remaining_material_length_mm=remaining)
            updated.append(island)
        self.islands = tuple(updated)

    def apply_follow_target(self, target):
        """Map one geometric contour target to the executable machine state."""
        model_bounds = np.asarray(self.mesh.bounds, dtype=float)
        local = np.array([
            target.x - (model_bounds[0, 0] + model_bounds[1, 0]) / 2.0,
            target.y - (model_bounds[0, 1] + model_bounds[1, 1]) / 2.0,
            target.z - model_bounds[0, 2],
        ], dtype=float) * self.mesh_scale.value()

        raw_normal = np.array([target.nx, target.ny, target.nz], dtype=float)
        orientation_defaulted = False
        if np.isfinite(raw_normal).all():
            normal_length = float(np.linalg.norm(raw_normal))
        else:
            normal_length = 0.0
        if normal_length > 1e-9 and raw_normal[2] >= 0.0:
            normal = raw_normal / normal_length
        else:
            default_tilt = np.radians(
                float(np.clip(self.follow_bed_tilt_deg, 0.0,
                              float(self.machine.bed.max_tilt))))  # profile (legacy: 45)
            default_rotation = np.radians(float(self.rotation_angle.value()) % 360.0)
            normal = np.array([
                np.sin(default_tilt) * np.cos(default_rotation),
                np.sin(default_tilt) * np.sin(default_rotation),
                np.cos(default_tilt),
            ], dtype=float)
            orientation_defaulted = True
        requested_normal = normal.copy()
        previous_target = self._last_follow_target
        raw_extruding = getattr(target, 'extruding', None)
        if raw_extruding is None:
            raw_extruding = getattr(target, 'motion_type', 'PERIMETER') != 'TRAVEL'
        is_extruding = bool(raw_extruding)
        travel_required = bool(
            previous_target is not None
            and (not is_extruding
                 or not self._same_printing_segment(previous_target, target)))

        def restore_machine_state(motors, head):
            self.machine.bed.motors[:] = motors
            self.machine.set_head_xy(head[0], head[1])
            self.machine.head.z = head[2]

        def solve(requested_normal):
            """Solve and validate a target using actuator forward kinematics."""
            old_motors = self.machine.bed.motors.copy()
            old_head = self.machine.nozzle_position()
            try:
                solved_target = self.machine.apply_local_target(
                    local, requested_normal)
                actual_world = self.machine.nozzle_position()
                actual_local = self.machine.bed.world_to_local(actual_world)
                actual_normal = self.machine.bed.normal()
                target_tilt, target_rotation = (
                    solved_target['tilt'], solved_target['rotation'])
                position_error = float(np.linalg.norm(actual_local - local))
                orientation_error = float(np.degrees(np.arctan2(
                    np.linalg.norm(np.cross(actual_normal, requested_normal)),
                    np.dot(actual_normal, requested_normal))))
                snapshot = self.machine.snapshot()
                valid = bool(
                    snapshot['state_valid']
                    and position_error <= 1e-6
                    and orientation_error <= 1e-5)
                if not valid:
                    details = '; '.join(snapshot['validation_errors'])
                    raise ValueError(
                        details or
                        f'Pozícióhiba {position_error:.6f} mm, '
                        f'orientációhiba {orientation_error:.6f}°')
                desired_world = self.machine.bed.local_to_world(local)
                return (np.array(desired_world, dtype=float),
                        np.array(actual_local, dtype=float),
                        (target_tilt, target_rotation), position_error,
                        orientation_error)
            except (ValueError, FloatingPointError):
                restore_machine_state(old_motors, old_head)
                raise

        start_motors = self.machine.bed.motors.copy()
        start_head = self.machine.nozzle_position()
        try:
            (world, actual_local, (tilt, rotation), position_error,
             orientation_error) = solve(requested_normal)
            self.collision_report = self.collision_world.check_motion(
                self.machine, start_motors, self.machine.bed.motors.copy(),
                start_head, self.machine.nozzle_position(),
                future_workpiece=self.mesh,
                deposited_points=self.deposited_local_points,
                deposited_segments=self.deposited_local_segments,
                support_points=self.support_local_points,
                mesh_scale=self.mesh_scale.value())
            if self.collision_report.collided:
                restore_machine_state(start_motors, start_head)
                self._collision_report_override = True
                raise ValueError(
                    'Ütközésvizsgálat: '
                    + ', '.join(contact.kind
                                for contact in self.collision_report.contacts)
                    + f' | minimális távolság: '
                    f'{self.collision_report.minimum_distance_mm:.3f} mm')
            self.collision_report_hypothetical = False
            self._collision_report_override = False
        except (ValueError, FloatingPointError) as exc:
            self.tracking_valid = False
            self.fault_log.append({'index': self.follower.index,
                                   'layer': target.layer, 'error': str(exc)})
            self._set_overrun(True)
            self.failed_follow_target = target
            diagnostic_report = self._diagnose_unreachable_collision(
                local, requested_normal, start_motors, start_head)
            collision_details = []
            if diagnostic_report is not None and diagnostic_report.collided:
                self.collision_report = diagnostic_report
                self.collision_report_hypothetical = True
                self._collision_report_override = True
                collision_kinds = ', '.join(
                    contact.kind for contact in diagnostic_report.contacts)
                collision_details = [
                    {
                        'object_a': contact.object_a,
                        'object_b': contact.object_b,
                        'distance_mm': float(contact.distance_mm),
                        'penetration_depth_mm': float(
                            contact.penetration_depth_mm),
                        'nearest_point_a_world': list(contact.nearest_point_a),
                        'nearest_point_b_world': list(contact.nearest_point_b),
                    }
                    for contact in diagnostic_report.contacts]
                collision_note = (
                    f'Hipotetikus célállapot ütközés: {collision_kinds}; '
                    f'minimális távolság: '
                    f'{diagnostic_report.minimum_distance_mm:.3f} mm')
            else:
                collision_note = ''
            self._log_collision_events(
                diagnostic_report, index=self.follower.index,
                layer=target.layer)
            fallback_note = ('Pályaorientáció hiányzott, alapérték használva; '
                             if orientation_defaulted else '')
            failure_message = (
                f'Pályakövetés megállt a {self.follower.index + 1}. pontnál '
                f'(réteg {target.layer}, '
                f'X={target.x:.3f}, Y={target.y:.3f}, Z={target.z:.3f}): '
                f'{fallback_note}{exc}'
                + (f' | {collision_note}' if collision_note else '')
                + ' | '
                'A teljes szeletelt pálya vizualizációja folytatódik.')
            self.failed_path_message = failure_message
            self.path_status.setText(failure_message)
            self._log_event(
                'path_target_failed', index=self.follower.index,
                layer=target.layer, segment_kind=target.segment_kind,
                error=str(exc), orientation_defaulted=orientation_defaulted,
                hypothetical_collision=bool(collision_note),
                collision_contacts=collision_details,
                surface_normal=[float(value) for value in requested_normal],
                nx=float(target.nx) if np.isfinite(target.nx) else None,
                ny=float(target.ny) if np.isfinite(target.ny) else None,
                nz=float(target.nz) if np.isfinite(target.nz) else None)
            self.update_scene()
            self._collision_report_override = bool(
                self.collision_report is not None
                and self.collision_report.collided)
            return False

        self.desired_world_position = world
        self.desired_local_position = local.copy()
        self.actual_local_position = actual_local
        self.desired_surface_normal = requested_normal
        self.desired_orientation = (tilt, rotation)
        self.actual_bed_orientation = self.machine.bed.orientation()
        self.orientation_error_deg = orientation_error
        actual_world = self.machine.nozzle_position()
        self.follow_world_xy = (float(actual_world[0]), float(actual_world[1]))
        self.position_error_mm = position_error
        self.tracking_valid = True
        self.path_orientation_defaulted = orientation_defaulted
        self.failed_follow_target = None
        self.failed_path_message = None
        self._collision_report_override = False
        deposited_segment_added = False
        if (is_extruding and self._same_printing_segment(previous_target, target)
                and self.deposited_local_points):
            length_mm = float(np.linalg.norm(
                local - self.deposited_local_points[-1]))
            self.deposited_local_segments.append(
                (self.deposited_local_points[-1].copy(), local.copy()))
            deposited_segment_added = True
            self._record_deposited_material(target, length_mm)
        if is_extruding:
            self.deposited_local_points.append(local.copy())
        self._last_follow_target = target
        if travel_required:
            self._log_event(
                'travel_motion_checked',
                from_segment_id=(getattr(previous_target, 'segment_id', None)
                                 if previous_target is not None else None),
                to_segment_id=getattr(target, 'segment_id', None),
                layer=getattr(target, 'layer_id', target.layer),
                motion_type=getattr(target, 'motion_type', 'TRAVEL'),
                collision=bool(self.collision_report.collided
                                if self.collision_report is not None else False))
        self._log_event(
            'path_target_solved', index=self.follower.index,
            layer=target.layer, segment_kind=target.segment_kind,
            segment_id=getattr(target, 'segment_id', None),
            island_id=getattr(target, 'island_id', None),
            layer_id=getattr(target, 'layer_id', target.layer),
            motion_type=getattr(target, 'motion_type', None),
            extruding=is_extruding,
            deposited_segment_added=deposited_segment_added,
            bed_tilt=float(tilt), bed_rotation=float(rotation),
            nozzle_z=float(actual_world[2]),
            orientation_defaulted=orientation_defaulted,
            surface_normal=[float(value) for value in requested_normal],
            actual_bed_tilt=float(self.actual_bed_orientation[0]),
            actual_bed_rotation=float(self.actual_bed_orientation[1]),
            position_error_mm=float(position_error),
            orientation_error_deg=float(orientation_error),
            collision=bool(self.collision_report.collided
                            if self.collision_report is not None else False),
            future_collision=bool(self.collision_report.future_contacts
                                   if self.collision_report is not None else False),
            minimum_collision_distance_mm=(
                self.collision_report.minimum_distance_mm
                if self.collision_report is not None else None),
            kinematic_mode='physical_fixed_z',
            x=float(actual_world[0]), y=float(actual_world[1]),
            z1=float(self.machine.bed.motors[0]),
            z2=float(self.machine.bed.motors[1]),
            z3=float(self.machine.bed.motors[2]))
        self._syncing_axes = True
        # set_tilt() calculates the three actuator lengths.  Synchronise the
        # controls from the machine model; copying the old spinbox values here
        # would immediately overwrite the calculated pose on the next redraw.
        for index, motor_value in enumerate(self.machine.bed.motors):
            self._set_axis_value(f'Z{index + 1}', float(motor_value))
        self._set_axis_value('X', float(actual_world[0]))
        self._set_axis_value('Y', float(actual_world[1]))
        self._set_axis_value('Z ALL', float(np.mean(self.machine.bed.motors)))
        self._set_axis_value('Dőlés', tilt)
        self._set_axis_value('Forgás', rotation)
        self._syncing_axes = False
        suffix = (' | Pályaorientáció hiányzott, alapérték használva'
                  if orientation_defaulted else '')
        self.path_status.setText(
            f'Pályakövetés: {self.follower.index + 1}/{self.follower.total} | '
            f'Réteg: {target.layer} | Szakasz: {target.segment_kind} | '
            f'Mozgás: {target.motion_type} | '
            f'Extrudálás: {"igen" if is_extruding else "nem"}{suffix}')
        if not self._path_batch_refresh:
            self.update_scene()
        return True

    def import_stl(self):
        """Queue STL loading so large files do not block the Qt event loop."""
        if self._job_thread is not None:
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, 'STL modell megnyitása', '',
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

