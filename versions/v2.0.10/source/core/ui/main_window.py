"""Interactive 3D view of the TriPointBed and fixed-level cup head."""
import copy
import csv
from dataclasses import replace
from bisect import bisect_right
from functools import partial
import math
from pathlib import Path
import time
import numpy as np
from PySide6.QtCore import QPoint, Qt, QTimer, QThread, QSignalBlocker
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
    QHBoxLayout, QLabel,
    QMainWindow, QPushButton, QSlider, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QHeaderView, QMessageBox, QFormLayout, QScrollArea,
    QSizePolicy, QProgressBar, QGroupBox)
from core.machine import CollisionWorld, MachineSimulator
from core.machine.calibration import (calibration_mesh, generate_calibration_path,
                                     generate_mesh_raster_segments)
from core.machine.path_follower import ToolpathFollower
from core.path import build_island_records
from core.ui.calibration_dialog import CalibrationDialog
from core.ui.model_jobs import ModelJob
from core.ui.optimization_dialog import OptimizationDialog


try:
    from core.ui.viewport_gl import MachineViewer
except ImportError:
    # Headless test sessions use the cached Matplotlib fallback.
    from core.ui.viewport import MachineViewer


class MainWindow(QMainWindow):
    def __init__(self, runtime_log=None):
        super().__init__()
        self.setWindowTitle('FiveAxis Slicer v2.0.10')
        self.resize(1120, 720)
        self.runtime_log = runtime_log
        self.setAcceptDrops(True)
        self.machine = MachineSimulator()
        self.collision_world = CollisionWorld()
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
        self.follow_nozzle_z = 0.0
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
        self.import_button = QPushButton('STL importálása')
        self.import_button.clicked.connect(self.import_stl)
        controls.addWidget(self.import_button)
        self.calibration_button = QPushButton('Kockateszt indítása · 10 × 10 × 10 mm')
        self.calibration_button.clicked.connect(self.run_calibration_test)
        controls.addWidget(self.calibration_button)
        self.calibration_controls = QGroupBox('Asztaldőlés ellenőrzése')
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
        calibration_form.addRow(self.calibration_step_button)
        controls.addWidget(self.calibration_controls)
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
        controls.addLayout(scale_row)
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
        controls.addWidget(self.slicer_controls)
        self.slice_button = QPushButton('STL szeletelése')
        self.slice_button.clicked.connect(self.generate_toolpath)
        controls.addWidget(self.slice_button)
        self.optimize_button = QPushButton('Generációs optimalizálás')
        self.optimize_button.clicked.connect(self.optimize_toolpath)
        controls.addWidget(self.optimize_button)
        view_row = QHBoxLayout()
        view_row.addWidget(self._label('3D nézet'))
        self.view_selector = QComboBox()
        self.view_selector.addItems(['Munkatér', 'Fej közelről', 'Teljes gép'])
        self.view_selector.setCurrentText('Teljes gép')
        view_row.addWidget(self.view_selector)
        controls.addLayout(view_row)
        render_row = QHBoxLayout()
        self.lightweight_toggle = QCheckBox('Könnyített mód')
        self.lightweight_toggle.setChecked(True)
        render_row.addWidget(self.lightweight_toggle)
        self.render_mode_selector = QComboBox()
        self.render_mode_selector.addItems([
            'Gyors megjelenítés', 'Részletes megjelenítés'])
        render_row.addWidget(self.render_mode_selector)
        self.profile_toggle = QCheckBox('Teljesítményprofil')
        self.profile_toggle.setChecked(False)
        render_row.addWidget(self.profile_toggle)
        self.virtual_z_toggle = QCheckBox('Demó: virtuális fej-Z korrekció')
        self.virtual_z_toggle.setChecked(False)
        render_row.addWidget(self.virtual_z_toggle)
        controls.addLayout(render_row)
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
        controls.addLayout(path_mode_row)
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
        controls.addLayout(follow_row)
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
        controls.addLayout(speed_row)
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
        self.x = self._spin(0, 300, 20); self.y = self._spin(0, 300, 20)
        self.tilt_angle = self._spin(0, max_tilt, 0, .5)
        self.tilt_angle.setDecimals(6)
        self.rotation_angle = self._spin(0, 360, 0, .5)
        self.rotation_angle.setDecimals(6)
        z_min = self.machine.bed.actuator_min
        z_max = self.machine.bed.actuator_max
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
            ('X', self.x, 0, 300), ('Y', self.y, 0, 300),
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
        self.status = self._label(''); controls.addWidget(self.status)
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
        self.viewer = MachineViewer()
        self.viewer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self.viewer, 1)
        self.overrun_label = QLabel('OVERRUN', self)
        self.overrun_label.setStyleSheet(
            'background-color:#c62828;color:white;font-size:10px;'
            'font-weight:bold;padding:1px 6px;border-radius:3px;')
        self.overrun_label.hide()
        layout.setStretch(0, 0)
        layout.setStretch(1, 1)
        self.view_selector.currentTextChanged.connect(self.change_view)
        self.lightweight_toggle.toggled.connect(self.change_render_settings)
        self.render_mode_selector.currentTextChanged.connect(self.change_render_settings)
        self.profile_toggle.toggled.connect(self.change_profiling)
        self.virtual_z_toggle.toggled.connect(
            lambda enabled: self._log_event(
                'virtual_z_mode_changed', enabled=bool(enabled)))
        self.viewer.set_view_preset(self.view_selector.currentText(), self.machine)
        self.load_calibration_cube()
        self.render_scene()
        self.render_timer.start()

    # Image and performance events are not motion data; keep them out of the log.
    _NON_MOTION_EVENT_PREFIXES = ('visualization_', 'render_', 'fps_')

    def _log_event(self, name, **fields):
        if self.runtime_log is None:
            return
        if str(name).startswith(self._NON_MOTION_EVENT_PREFIXES):
            return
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
        self._log_event('visualization_view_changed', view=name)
        self.viewer.set_view_preset(name, self.machine)
        self.update_scene()

    def change_profiling(self, enabled):
        self._log_event('visualization_profiling_changed', enabled=bool(enabled))
        self.viewer.set_profiling(enabled)
        self.request_render()

    def change_render_settings(self):
        """Change only preview detail; simulation coordinates stay untouched."""
        self._log_event(
            'visualization_settings_changed',
            lightweight=self.lightweight_toggle.isChecked(),
            render_mode=self.render_mode_selector.currentText())
        self.viewer.set_lightweight(self.lightweight_toggle.isChecked())
        self.viewer.set_render_mode(self.render_mode_selector.currentText())
        self.request_render()

    def request_render(self):
        if self._render_pending:
            self.viewer.record_skipped_frame()
        self._render_pending = True

    def render_pending(self):
        if self._render_pending and not self._render_busy:
            self.render_scene()

    def _set_overrun(self, active):
        self.overrun_label.setVisible(bool(active))
        self._place_overrun_label()

    def _place_overrun_label(self):
        self.overrun_label.move(self.viewer.mapTo(self, QPoint(8, 8)))
        self.overrun_label.raise_()

    def render_scene(self):
        """Render at the display rate, independently of simulation timers."""
        self._place_overrun_label()
        if self._render_busy:
            self.viewer.record_skipped_frame()
            return
        self._render_busy = True
        try:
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
            try:
                elapsed_ms = self.viewer.render_frame(
                    self.machine, self.mesh, self.mesh_scale.value(), self.segments,
                    path_index, collision_report=self.collision_report,
                    deposited_points=self.deposited_local_points,
                    support_points=self.support_local_points,
                    active_local_point=active_local_point)
            except Exception as exc:
                if not type(self.viewer).__module__.endswith('viewport_gl'):
                    raise
                self._switch_to_cpu_viewer(exc)
                elapsed_ms = self.viewer.render_frame(
                    self.machine, self.mesh, self.mesh_scale.value(), self.segments,
                    path_index, collision_report=self.collision_report,
                    deposited_points=self.deposited_local_points,
                    support_points=self.support_local_points,
                    active_local_point=active_local_point)
            self._log_event(
                'visualization_rendered', elapsed_ms=float(elapsed_ms),
                backend=type(self.viewer).__module__,
                mesh_loaded=self.mesh is not None,
                segment_count=len(self.segments),
                path_index=path_index,
                visual_preview=(self.visual_preview_active
                                or self.visual_preview_finished),
                collision=(self.collision_report.collided
                           if self.collision_report is not None else False),
                minimum_collision_distance_mm=(
                    self.collision_report.minimum_distance_mm
                    if self.collision_report is not None else None))
            self._render_pending = False
        finally:
            self._render_busy = False

    def _switch_to_cpu_viewer(self, reason):
        """Keep STL/slicing usable if a runtime OpenGL context is unavailable."""
        from core.ui.viewport import MachineViewer as CpuMachineViewer
        previous = self.viewer
        replacement = CpuMachineViewer()
        replacement.set_lightweight(self.lightweight_toggle.isChecked())
        replacement.set_render_mode(self.render_mode_selector.currentText())
        replacement.set_profiling(self.profile_toggle.isChecked())
        replacement.set_view_preset(self.view_selector.currentText(), self.machine)
        self.main_layout.replaceWidget(previous, replacement)
        previous.setParent(None)
        previous.deleteLater()
        self.viewer = replacement
        self.path_status.setText(
            f'OpenGL fallback aktiválva: {type(reason).__name__}')
        self._render_pending = True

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
        self.update_scene()

    def update_scene(self):
        started = time.perf_counter()
        if self.follow_world_xy is None:
            self.machine.set_head_xy(self.x.value(), self.y.value())
            self.machine.head.z = 0.0
        elif self.csv_frames:
            self.machine.set_head_xy(*self.follow_world_xy)
            self.machine.head.z = 0.0
        else:
            self.machine.set_head_xy(*self.follow_world_xy)
            self.machine.head.z = self.follow_nozzle_z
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
        self.viewer.record_gui_tick((time.perf_counter() - started) * 1000.0)
        self._log_event(
            'scene_calculated', x=float(self.machine.head.x),
            y=float(self.machine.head.y), z=float(self.machine.head.z),
            bed_tilt=float(snap['tilt_angle']),
            bed_rotation=float(snap['rotation_angle']),
            state_valid=bool(snap['state_valid']))
        self.request_render()

    def _start_model_job(self, operation, payload):
        """Run STL IO/slicing off the GUI thread and report progress in Qt."""
        if self._job_thread is not None:
            self.path_status.setText('Egy modellművelet már folyamatban van.')
            return False
        self._job_kind = operation
        thread = QThread(self)
        worker = ModelJob(operation, payload)
        worker.moveToThread(thread)
        self._job_thread, self._job_worker = thread, worker
        thread.started.connect(worker.run)
        worker.succeeded.connect(self._model_job_succeeded)
        worker.failed.connect(self._model_job_failed)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(self._model_job_finished)
        thread.finished.connect(thread.deleteLater)
        self.import_button.setEnabled(False)
        self.calibration_button.setEnabled(False)
        self.slice_button.setEnabled(False)
        self.optimize_button.setEnabled(False)
        self.start_button.setEnabled(False)
        self.mesh_scale.setEnabled(False)
        self.mesh_scale_slider.setEnabled(False)
        self.model_progress.show()
        self.path_status.setText(
            'STL betöltése folyamatban…' if operation == 'load' else
            'Szeletelés folyamatban… A kezelőfelület közben használható.')
        self._log_event(
            'model_job_started', operation=operation,
            filename=(Path(str(payload)).name if operation == 'load' else None))
        thread.start()
        return True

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
            self.request_render()
        except Exception as exc:
            self._model_job_failed(f'{type(exc).__name__}: {exc}')

    def _model_job_failed(self, message):
        self._job_start_after_slice = False
        action = 'STL import' if self._job_kind == 'load' else 'Szeletelés'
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
        self.slice_button.setEnabled(True)
        self.optimize_button.setEnabled(not self._is_calibration_model())
        self.start_button.setEnabled(True)
        self.mesh_scale.setEnabled(not self._is_calibration_model())
        self.mesh_scale_slider.setEnabled(not self._is_calibration_model())
        self.model_progress.hide()
        if start_after_slice:
            self.start_path()

    def closeEvent(self, event):
        if self._job_thread is not None and self._job_thread.isRunning():
            event.ignore()
            self.path_status.setText(
                'A háttérfeldolgozás még fut. Várd meg a befejezését a bezárás előtt.')
            return
        self._log_event('window_closed')
        super().closeEvent(event)

    def _is_calibration_model(self):
        return (self.mesh is not None and self.mesh is self._calibration_mesh
                and (self._calibration_path is None
                     or self.segments is self._calibration_path.segments))

    def _replace_model(self, mesh):
        if self._calibration_dialog is not None and self._is_calibration_model():
            self._calibration_dialog.set_status('Modellváltás · a teszt leállt')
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
        self.calibration_controls.setVisible(calibration)
        self.slicer_controls.setVisible(not calibration)
        self.mesh_scale.setEnabled(not calibration)
        self.mesh_scale_slider.setEnabled(not calibration)
        self.optimize_button.setEnabled(not calibration)
        self.path_mode_selector.setEnabled(not calibration)
        self.path_speed.setEnabled(not calibration)
        self.path_speed_slider.setEnabled(not calibration)
        if not calibration:
            self.path_mode_selector.setCurrentIndex(
                self.path_mode_selector.findData('full'))
        self.slice_button.setText(
            'Tesztkocka újramintavétele' if calibration else 'STL szeletelése')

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
        if self._job_thread is not None:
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

    def _reset_calibration_progress(self):
        self._calibration_index = -1
        self._calibration_failures = 0
        self._calibration_max_tilt_error = None

    def _prepare_calibration_path(self, refresh=False):
        settings = {
            'spacing_mm': self.calibration_spacing.currentData(),
            'layer_height': self.calibration_layer_height.value(),
            'min_tilt_deg': self.calibration_min_tilt.value(),
            'max_tilt_deg': self.calibration_max_tilt.value(),
            'tilt_step_deg': self.calibration_tilt_step.value(),
            'azimuth_step_deg': self.calibration_azimuth_step.value(),
        }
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
        if self._job_thread is not None or not self._is_calibration_model():
            return
        self.pause_path()
        if self._prepare_calibration_path():
            self._advance_calibration()

    def _advance_calibration(self):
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
        self.follow_nozzle_z = float(world[2])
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
        if error is not None:
            self._calibration_failures += 1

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
        self.update_scene()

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

    def optimize_toolpath(self):
        """Search the imported mesh, then slice only the explicitly selected winner."""
        if self._job_thread is not None:
            return
        if self.mesh is None:
            QMessageBox.information(self, 'Nincs STL', 'Előbb importálj egy STL modellt.')
            return
        self.path_timer.stop()
        self.csv_timer.stop()
        self.visual_preview_timer.stop()
        self.visual_preview_active = False
        self.visual_preview_finished = False
        self.follower.pause()
        self.collision_report = None
        self._collision_report_override = False
        self.failed_path_message = None
        scale = self.mesh_scale.value()
        model = self.mesh if scale == 1.0 else self.mesh.copy().apply_scale(scale)
        dialog = OptimizationDialog(
            model, self.layer_height.value(), self.infill.value(),
            self.infill_angle.value(), self.follow_bed_tilt_deg, self,
            runtime_log=self.runtime_log, segment_generator=partial(
                generate_mesh_raster_segments,
                bed_rotation_deg=self.follow_bed_rotation_deg))
        if dialog.exec() and dialog.best_parameters is not None:
            params = dialog.best_parameters
            self.layer_height.setValue(params['layer_height'])
            self.infill.setValue(params['infill'])
            self.infill_angle.setValue(params['infill_angle_deg'])
            self.follow_bed_tilt_deg = float(params['bed_tilt_deg'])
            self.tilt_angle.setValue(params['bed_tilt_deg'])
            self.generate_toolpath()
        dialog.deleteLater()

    def start_path(self):
        if self._job_thread is not None or self.path_timer.isActive():
            return
        self.fault_log = []
        self._set_overrun(False)
        if self._is_calibration_model():
            if not self._prepare_calibration_path():
                return
            self.csv_timer.stop()
            if self._calibration_index + 1 == len(self._calibration_path.targets):
                self._reset_calibration_progress()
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
        self._clear_path_playback()
        if self._calibration_dialog is not None and self._is_calibration_model():
            self._calibration_dialog.set_status('Teszt leállítva')
        self.path_status.setText(
            'Tesztkocka leállítva; készen áll az újraindításra.'
            if self._is_calibration_model() else
            'Pályakövetés leállítva; készen áll az újraindításra.')
        self.update_scene()

    def _clear_path_playback(self):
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
        self.follow_nozzle_z = 0.0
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
        self._log_event(
            'visualization_preview_advanced',
            index=self.visual_preview_index, layer=target.layer,
            segment_id=target.segment_id,
            segment_kind=target.segment_kind,
            motion_type=target.motion_type,
            extruding=target.extruding)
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
                float(np.clip(self.follow_bed_tilt_deg, 0.0, 45.0)))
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
                    local, requested_normal, nozzle_z=0.0,
                    auto_nozzle_z=self.virtual_z_toggle.isChecked())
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
                        orientation_error, solved_target['nozzle_z'])
            except (ValueError, FloatingPointError):
                restore_machine_state(old_motors, old_head)
                raise

        start_motors = self.machine.bed.motors.copy()
        start_head = self.machine.nozzle_position()
        try:
            (world, actual_local, (tilt, rotation), position_error,
             orientation_error, nozzle_z) = solve(requested_normal)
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
        self.follow_nozzle_z = float(nozzle_z)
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
            nozzle_z=float(nozzle_z), orientation_defaulted=orientation_defaulted,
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
            kinematic_mode=('demo_virtual_z'
                            if self.virtual_z_toggle.isChecked()
                            else 'physical_fixed_z'),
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
        if self.virtual_z_toggle.isChecked() and abs(self.follow_nozzle_z) > 1e-6:
            suffix += f' | Demó fej-Z korrekció: {self.follow_nozzle_z:.2f} mm'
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

