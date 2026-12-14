"""GUI launcher for the headless runs (fiveaxis_headless.py).

Every run uses the GUI's active machine profile (``--profile``) and writes to
its own folder ``headless_results/gui/<profile>/<timestamp>_<mode>`` so the
historic results under ``headless_results`` are never overwritten.
"""
from datetime import datetime
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QSpinBox, QVBoxLayout)

MODES = {
    'calibration': 'Kalibrációs kocka',
    'generate': 'Gépállapotok generálása',
    'replay': 'Napló visszajátszása',
    'stl': 'STL ellenőrzése',
}
_OUTPUT_LINES = 400


def run_folder(results_root, profile, mode, now=None):
    stamp = (now or datetime.now()).strftime('%Y%m%d-%H%M%S-%f')[:-3]
    return Path(results_root) / profile / f'{stamp}_{mode}'


def headless_arguments(mode, *, project, profile, out, calibration=None, count=400,
                       logs=(), stl=None, clearance=0.0, collision='pose'):
    """Command-line arguments of fiveaxis_headless.py for one GUI run."""
    if mode not in MODES:
        raise ValueError(f'Ismeretlen headless mód: {mode}')
    args = [str(Path(project) / 'fiveaxis_headless.py'), '--project', str(project),
            '--profile', profile, '--out', str(out)]
    if mode == 'calibration':
        c = calibration or {}
        return args + [
            '--calibration',
            '--calibration-spacing', f'{float(c["spacing_mm"]):g}',
            '--calibration-layer-height', f'{float(c["layer_height"]):g}',
            '--calibration-min-tilt', f'{float(c["min_tilt_deg"]):g}',
            '--calibration-max-tilt', f'{float(c["max_tilt_deg"]):g}',
            '--calibration-tilt-step', f'{float(c["tilt_step_deg"]):g}',
            '--calibration-azimuth-step', f'{float(c["azimuth_step_deg"]):g}']
    args += ['--collision', collision]
    if mode == 'generate':
        return args + ['--generate', str(int(count))]
    if mode == 'stl':
        if stl is None:
            raise ValueError('Az STL-ellenőrzéshez STL fájl kell.')
        return args + ['--generate', str(int(count)), '--stl', str(stl),
                       '--stl-clearance', f'{float(clearance):g}']
    if not logs:
        raise ValueError('A visszajátszáshoz legalább egy .log fájl kell.')
    return args + [str(p) for p in logs]


class HeadlessPanel(QGroupBox):
    """Start, stop and follow the headless runs of the active profile."""

    def __init__(self, window, project):
        super().__init__('Headless futtatás')
        self.window = window
        self.project = Path(project)
        self.results_root = self.project / 'headless_results' / 'gui'
        self.process = None
        self.mode = None
        self.out = None
        self.last_out = None
        layout = QVBoxLayout(self)
        self.buttons = {}
        for mode, label in MODES.items():
            button = QPushButton(label + ('…' if mode in ('replay', 'stl') else ''))
            button.setObjectName(f'headless_{mode}_button')
            button.clicked.connect(lambda _=False, m=mode: self.start(m))
            self.buttons[mode] = button
        layout.addWidget(self.buttons['calibration'])
        layout.addWidget(self.buttons['generate'])
        layout.addWidget(self.buttons['replay'])
        layout.addWidget(self.buttons['stl'])
        form = QFormLayout()
        self.count = QSpinBox()
        self.count.setRange(1, 1_000_000)
        self.count.setValue(400)
        form.addRow('Állapotok száma', self.count)
        self.collision = QComboBox()
        self.collision.addItem('Gépgeometria (pose)', 'pose')
        self.collision.addItem('Csak kinematika', 'none')
        form.addRow('Ütközésvizsgálat', self.collision)
        self.clearance = QDoubleSpinBox()
        self.clearance.setRange(0.0, 100.0)
        self.clearance.setDecimals(2)
        self.clearance.setSuffix(' mm')
        form.addRow('STL ráhagyás', self.clearance)
        layout.addLayout(form)
        row = QHBoxLayout()
        self.stop_button = QPushButton('Leállítás')
        self.stop_button.clicked.connect(self.stop)
        self.stop_button.setEnabled(False)
        self.open_button = QPushButton('Eredménymappa')
        self.open_button.clicked.connect(self.open_results)
        self.open_button.setEnabled(False)
        row.addWidget(self.stop_button)
        row.addWidget(self.open_button)
        layout.addLayout(row)
        self.status = QLabel('Nincs futó headless feladat.')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMaximumBlockCount(_OUTPUT_LINES)
        self.output.setMinimumHeight(140)
        layout.addWidget(self.output)

    # --- state -----------------------------------------------------------------
    @property
    def busy(self):
        return self.process is not None

    def refresh(self):
        """Enable the run buttons only with a valid profile and no running job."""
        error = self.window.profile_error
        runner = self.project / 'fiveaxis_headless.py'
        reason = ''
        if error is not None:
            reason = 'Profilhiba: ' + str(error)
        elif not runner.is_file():
            reason = f'Hiányzik: {runner}'
        for button in self.buttons.values():
            button.setEnabled(not reason and not self.busy)
            button.setToolTip(reason or
                              f'Az aktív profillal fut: {self.window.machine_profile.name}')
        self.stop_button.setEnabled(self.busy)
        self.open_button.setEnabled(self.last_out is not None and self.last_out.is_dir())

    # --- run -------------------------------------------------------------------
    def _choose(self, mode):
        if mode == 'replay':
            files, _ = QFileDialog.getOpenFileNames(
                self, 'Naplók kiválasztása', str(self.project / 'logs'), 'Napló (*.log)')
            return {'logs': [Path(f) for f in files]} if files else None
        if mode == 'stl':
            path, _ = QFileDialog.getOpenFileName(
                self, 'STL kiválasztása', str(self.project), 'STL (*.stl)')
            return {'stl': Path(path)} if path else None
        return {}

    def start(self, mode, **chosen):
        if self.busy:
            return False
        self.refresh()
        if not self.buttons[mode].isEnabled():
            self.status.setText(self.buttons[mode].toolTip())
            return False
        if not chosen:
            chosen = self._choose(mode)
            if chosen is None:
                return False
        profile = self.window.machine_profile.name
        out = run_folder(self.results_root, profile, mode)
        try:
            arguments = headless_arguments(
                mode, project=self.project, profile=profile, out=out,
                calibration=self.window._calibration_form_settings(),
                count=self.count.value(), clearance=self.clearance.value(),
                collision=self.collision.currentData(), **chosen)
        except ValueError as exc:
            self.status.setText(str(exc))
            return False
        self.mode, self.out = mode, out
        self.output.clear()
        self.output.appendPlainText('$ python ' + ' '.join(arguments))
        process = QProcess(self)
        process.setWorkingDirectory(str(self.project))
        process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        process.readyReadStandardOutput.connect(self._read)
        process.errorOccurred.connect(self._error)
        process.finished.connect(self._finished)
        self.process = process
        self.status.setText(f'{MODES[mode]} fut · profil: {profile}')
        self.window._log_event('headless_started', mode=mode, profile=profile, out=str(out))
        self.refresh()
        process.start(sys.executable, arguments)
        return True

    def stop(self):
        if self.process is not None:
            self.status.setText('Leállítás…')
            self.process.kill()

    def _read(self):
        process = self.process
        if process is None:
            return
        text = bytes(process.readAllStandardOutput()).decode('utf-8', errors='replace')
        for line in text.splitlines():
            line = line.rstrip()
            if line:
                self.output.appendPlainText(line)

    def _error(self, error):
        if self.process is not None and error == QProcess.ProcessError.FailedToStart:
            self._done(f'Nem indult el: {self.process.errorString()}')

    def _finished(self, exit_code, exit_status):
        if self.process is None:
            return
        self._read()
        if exit_status != QProcess.ExitStatus.NormalExit:
            self._done('Leállítva.')
        elif exit_code != 0:
            self._done(f'Hiba (kilépési kód {exit_code}) · részletek a kimenetben.')
        else:
            self._done('Kész · ' + str(self.out.relative_to(self.project)
                                       if self.out.is_relative_to(self.project) else self.out),
                       ok=True)

    def _done(self, message, ok=False):
        process, self.process = self.process, None
        if process is not None:
            process.deleteLater()
        self.last_out = self.out
        self.status.setText(f'{MODES[self.mode]}: {message}')
        self.window._log_event('headless_finished' if ok else 'headless_failed',
                               mode=self.mode, out=str(self.out), message=message)
        self.refresh()

    def open_results(self):
        if self.last_out is not None and self.last_out.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_out)))
