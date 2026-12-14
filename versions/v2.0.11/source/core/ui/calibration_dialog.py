"""Live readings from a simulated calibration cube test."""

import math

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QGridLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QProgressBar, QScrollArea,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)


_AXES = (
    ('X', 'mm'), ('Y', 'mm'), ('A', 'mm'), ('B', 'mm'),
    ('Z1', 'mm'), ('Z2', 'mm'), ('Z3', 'mm'), ('Z ALL', 'mm'),
    ('Dőlés', '°'), ('Dőlésirány', '°'), ('Yaw', '°'),
    ('R1', 'mm'), ('R2', 'mm'), ('R3', 'mm'),
)
_RADIAL_AXES = ('R1', 'R2', 'R3')
_DETAILS = (
    ('Célpont az asztalon', 'mm', 'target'),
    ('Célpont gépi helyzete', 'mm', 'target_world'),
    ('Fúvóka az asztalon', 'mm', 'local'),
    ('Fúvóka gépi helyzete', 'mm', 'world'),
    ('Asztalközéppont', 'mm', 'center'),
    ('Asztal Z a fúvóka alatt', 'mm', 'bed_z'),
    ('Kért normál', '', 'requested_normal'),
    ('Asztalnormál', '', 'normal'),
    ('Kért dőlés és irány', '°', 'requested_angles'),
    ('Fúvóka tengelye', '', 'tool_axis'),
    ('Fúvóka és asztal szöge', '°', 'tool_angle'),
    ('Teleszkóphossz T1 / T2 / T3', 'mm', 'lengths'),
    ('Pozícióhiba', 'mm', 'position_error'),
    ('Orientációhiba', '°', 'orientation_error'),
)
_BAR_STYLE = '''
    QProgressBar {
        background: #eaf1f5;
        border: 1px solid #b4c8d4;
        border-radius: 5px;
        color: #102c3d;
        text-align: center;
    }
    QProgressBar::chunk {
        background: #70c7c9;
        border-radius: 4px;
    }
'''


def _format(value, unit='', *, signed=False, precision=3):
    if value is None:
        return '—'
    values = np.atleast_1d(value)
    if not np.isfinite(values).all():
        return '—'
    spec = f'{"+" if signed else ""}.{precision}f'
    parts = [
        format(0.0 if abs(item) < 0.5 * 10 ** -precision else item, spec)
        for item in values
    ]
    return ' / '.join(parts) + (f' {unit}' if unit else '')


def _capture(machine):
    snapshot = machine.snapshot()
    state = snapshot['kinematic_state']
    world = snapshot['nozzle_position']
    center = None if state is None else state.reference_point_world
    local = None if state is None else (world - center) @ state.basis
    motors = machine.bed.motors
    axes = {
        'X': snapshot['x'], 'Y': snapshot['y'],
        'A': snapshot['motor_a'], 'B': snapshot['motor_b'],
        'Z1': motors[0], 'Z2': motors[1], 'Z3': motors[2],
        'Z ALL': motors.mean(),
        'Dőlés': snapshot['tilt_angle'], 'Dőlésirány': snapshot['rotation_angle'],
        'Yaw': snapshot['yaw_deg'],
        **dict(zip(_RADIAL_AXES, snapshot['slider_positions'])),
    }
    details = {
        'world': world, 'local': local, 'center': center,
        'bed_z': snapshot['bed_z'], 'normal': snapshot['bed_normal'],
        'tool_axis': snapshot['tool_axis'],
        'tool_angle': snapshot['head_angle_to_bed'],
        'lengths': None if state is None else state.spherical_joint_distances,
    }
    return snapshot, axes, details


class CalibrationDialog(QDialog):
    """A nonmodal, live view of axis travel and sample-level diagnostics."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Kockateszt · Élő szimuláció')
        self.resize(1080, 650)
        self._initial_axes = None
        self._initial_details = None
        self._ranges = {}

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        self.status = QLabel('Teszt indítására vár')
        title_font = self.status.font()
        title_font.setBold(True)
        title_font.setPointSize(title_font.pointSize() + 3)
        self.status.setFont(title_font)
        self.sample = QLabel()
        self.sample.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.status, 1)
        header.addWidget(self.sample)
        layout.addLayout(header)

        self.progress = QProgressBar()
        self.progress.setStyleSheet(_BAR_STYLE)
        self.progress.setAccessibleName('A kockateszt előrehaladása')
        self.progress.setMinimumHeight(20)
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        panels = QHBoxLayout()
        self._axis_gauges = {}
        panels.addWidget(self._axis_panel(), 5)
        panels.addWidget(self._details_panel(), 6)
        layout.addLayout(panels, 1)

        self.diagnostics = QLabel()
        self.diagnostics.setWordWrap(True)
        self.diagnostics.setTextFormat(Qt.TextFormat.PlainText)
        self.diagnostics.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.diagnostics)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('Bezárás')
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

    def _axis_panel(self):
        panel = QGroupBox('Tengelyhelyzetek')
        container = QVBoxLayout(panel)
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(0, 0, 3, 0)
        grid.setColumnStretch(1, 1)
        for column, heading in enumerate(('Tengely', '0–100%', 'Érték', 'Változás')):
            grid.addWidget(QLabel(heading), 0, column)
        for row, (name, _) in enumerate(_AXES, 1):
            bar = QProgressBar()
            bar.setStyleSheet(_BAR_STYLE)
            bar.setRange(0, 100)
            bar.setValue(0)
            bar.setMinimumSize(95, 19)
            bar.setAccessibleName(f'{name} tengelyhelyzet százalékban')
            value = QLabel('—')
            change = QLabel('—')
            grid.addWidget(QLabel(name), row, 0)
            grid.addWidget(bar, row, 1)
            grid.addWidget(value, row, 2, Qt.AlignmentFlag.AlignRight)
            grid.addWidget(change, row, 3, Qt.AlignmentFlag.AlignRight)
            self._axis_gauges[name] = (bar, value, change)
        grid.setRowStretch(len(_AXES) + 1, 1)
        scroll.setWidget(content)
        container.addWidget(scroll)
        note = QLabel('Az R1–R3 sávja a futás során bejárt tartományt mutatja. '
                      'A változás a kezdőhelyzethez képest értendő.')
        note.setWordWrap(True)
        container.addWidget(note)
        return panel

    def _details_panel(self):
        panel = QGroupBox('Póz és mérési adatok')
        layout = QVBoxLayout(panel)
        self.details = QTableWidget(len(_DETAILS), 3)
        self.details.setHorizontalHeaderLabels(('Mért érték', 'Aktuális', 'Változás'))
        self.details.verticalHeader().hide()
        self.details.verticalHeader().setDefaultSectionSize(25)
        self.details.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.details.setAlternatingRowColors(True)
        header = self.details.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for row, (label, _, _) in enumerate(_DETAILS):
            for column, text in enumerate((label, '—', '—')):
                self.details.setItem(row, column, QTableWidgetItem(text))
        layout.addWidget(self.details)
        return panel

    def set_status(self, text):
        self.status.setText(text)

    def start_run(self, machine, total):
        snapshot, axes, details = _capture(machine)
        self._initial_axes = axes
        self._initial_details = details
        x_min, x_max = machine.workspace_x
        y_min, y_max = machine.workspace_y
        self._ranges = {
            'X': machine.workspace_x, 'Y': machine.workspace_y,
            'A': (x_min + y_min, x_max + y_max),
            'B': (x_min - y_max, x_max - y_min),
            **dict.fromkeys(('Z1', 'Z2', 'Z3', 'Z ALL'), machine.bed.actuator_limits),
            'Dőlés': (0, 90), 'Dőlésirány': (0, 360), 'Yaw': (-180, 180),
        }
        self.set_status('Teszt előkészítve')
        self._show_sample_number(0, total, 0)
        self._show_measurements(axes, details)
        self._show_diagnostics(snapshot, None, None, None)

    def update_sample(self, machine, *, index, total, target, valid, failures=0,
                      error=None, collision_report=None):
        if self._initial_axes is None:
            self.start_run(machine, total)
        snapshot, axes, details = _capture(machine)
        requested_point = np.array((target.x, target.y, target.z))
        requested_normal = np.array((target.nx, target.ny, target.nz))
        state = snapshot['kinematic_state']
        nx, ny, nz = requested_normal
        requested_tilt = math.degrees(math.atan2(math.hypot(nx, ny), nz))
        requested_direction = math.degrees(math.atan2(ny, nx)) % 360.0
        current_normal = details['normal']
        current_point = details['local']
        details.update(
            target=requested_point,
            target_world=None if state is None else
            state.reference_point_world + state.basis @ requested_point,
            requested_normal=requested_normal,
            requested_angles=(requested_tilt, requested_direction),
            position_error=None if current_point is None else
            float(np.linalg.norm(current_point - requested_point)),
            orientation_error=math.degrees(math.atan2(
                np.linalg.norm(np.cross(current_normal, requested_normal)),
                np.dot(current_normal, requested_normal))),
        )
        self._show_sample_number(index + 1, total, failures, target.layer + 1)
        self._show_measurements(axes, details)
        self._show_diagnostics(snapshot, valid, error, collision_report)

    def _show_sample_number(self, processed, total, failures, layer=None):
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(processed)
        layer_text = '' if layer is None else f'  ·  {layer}. réteg'
        self.sample.setText(f'Minta {processed:,} / {total:,}{layer_text}'
                            f'  ·  Hibás minták {failures:,}')

    def _show_measurements(self, axes, details):
        for name, unit in _AXES:
            bar, value_label, change_label = self._axis_gauges[name]
            value = axes[name]
            previous = self._initial_axes[name]
            value_label.setText(_format(value, unit))
            change = None if value is None or previous is None else value - previous
            if change is not None and name in ('Dőlésirány', 'Yaw'):
                change = (change + 180.0) % 360.0 - 180.0
            change_label.setText(_format(change, unit, signed=True))
            if value is None or not math.isfinite(value):
                bar.setValue(0)
                bar.setFormat('—')
                bar.setToolTip('A tengelyhelyzet jelenleg nem számítható.')
                continue
            if name in _RADIAL_AXES:
                low, high = self._ranges.get(name, (value, value))
                self._ranges[name] = (min(low, value), max(high, value))
            low, high = self._ranges[name]
            fraction = 0.0 if high <= low else (value - low) / (high - low)
            percent = round(100 * min(1.0, max(0.0, fraction)), 9)
            bar.setValue(int(percent + 0.5))
            bar.setFormat('%p%')
            bar.setToolTip(f'{_format(low, unit)} – {_format(high, unit)}')

        for row, (_, unit, key) in enumerate(_DETAILS):
            value = details.get(key)
            initial = self._initial_details.get(key)
            change = None if value is None or initial is None else np.subtract(value, initial)
            precision = 6 if key in ('position_error', 'orientation_error') else 3
            self.details.item(row, 1).setText(_format(value, unit, precision=precision))
            self.details.item(row, 2).setText(_format(change, unit, signed=True,
                                                     precision=precision))

    def _show_diagnostics(self, snapshot, valid, error, collision_report):
        kinematic = '—' if valid is None else 'Elérhető' if valid else 'Hibás minta'
        collision = '—'
        if collision_report is not None:
            collision = ('Érintkezés — ' + ', '.join(dict.fromkeys(
                contact.kind for contact in collision_report.contacts
                if not contact.allowed))) if collision_report.collided else 'Szabad'
            distance = collision_report.minimum_distance_mm
            if distance is not None and math.isfinite(distance):
                collision += f' ({_format(distance, "mm")})'
        detail = error or '; '.join(snapshot['validation_errors'])
        status = (f'Kinematika  {kinematic}  ·  Ütközés  {collision}  ·  '
                  f'Fizikai minősítés  {snapshot["mechanical_status"]}')
        self.diagnostics.setText(status + (f'\n{detail}' if detail else ''))
