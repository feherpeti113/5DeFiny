"""GUI launcher for the headless runs (fiveaxis_headless.py).

Every run uses the GUI's active machine profile (``--profile``) and writes to
its own folder ``headless_results/gui/<profile>/<timestamp>_<mode>`` so the
historic results under ``headless_results`` are never overwritten.

GUI-01.2: the machine comes from the window's validated profile snapshot
(``MainWindow.profile_snapshot``), the same one MAIN and layer generation use. Before the
run the folder gets ``gui_profile_selection.json`` (stored profile IDs and revisions, the
identity, the arguments); after it ``gui_profile_parity.json`` compares the run's own profile
record with that identity. The headless program and its result files are unchanged.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from time import perf_counter

from PySide6.QtCore import QProcess, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QSpinBox, QVBoxLayout)

from core.model_files import model_directory
from core.ui import headless_log

MODES = {
    'calibration': 'Kalibrációs kocka',
    'generate': 'Gépállapotok generálása',
    'replay': 'Napló visszajátszása',
    'stl': 'STL ellenőrzése',
}
_OUTPUT_LINES = 400
SELECTION_FILE = 'gui_profile_selection.json'
PARITY_FILE = 'gui_profile_parity.json'
# what the run's machine_profile record must share with the GUI snapshot
PARITY_KEYS = ('machine_profile', 'profile_config_id', 'config_sha256',
               'profile_machine_fingerprint', 'machine_fingerprint', 'world_fingerprint')
MATCH, MISMATCH = 'MATCH', 'MISMATCH'


def _write_new_json(path, data):
    """Write a new file atomically; never overwrites one that exists."""
    try:
        from core.machine.profile_store import atomic_create
    except ImportError:                       # pragma: no cover - standalone use
        Path(path).write_text(json.dumps(data, indent=1, ensure_ascii=False), 'utf-8')
        return
    atomic_create(Path(path), data)


def write_selection(out, snapshot, mode, arguments):
    """GUI-01.2: what the GUI selected for this run (before it starts)."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    data = {'contract': 'FIVEAXIS_HEADLESS_GUI_SELECTION_V1',
            'written_utc': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
            'mode': mode, 'arguments': [str(a) for a in arguments], **snapshot}
    _write_new_json(out / SELECTION_FILE, data)
    return out / SELECTION_FILE


def profile_parity(snapshot, mode, out):
    """GUI-01.2: MATCH if the run's own profile record has the GUI snapshot's identity."""
    from core.ui import headless_log
    summary_name = headless_log.SUMMARIES[mode]
    try:
        summary = json.loads((Path(out) / summary_name).read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        used, problem = None, f'az összegzés nem olvasható: {exc}'
    else:
        used = summary.get('machine_profile_identity' if mode == 'replay'
                           else 'machine_profile')
        problem = None if isinstance(used, dict) else 'az összegzésben nincs gépprofil-rekord'
    identity = snapshot['identity']
    differences = {}
    if problem is None:
        for key in PARITY_KEYS:
            run = used.get(key)
            if key == 'world_fingerprint':       # the registered world (STL runs add one)
                run = used.get('profile_world_fingerprint', run)
            if key == 'profile_machine_fingerprint' and key not in used:
                run = used.get('machine_fingerprint')
            if run != identity.get(key):
                differences[key] = {'gui': identity.get(key), 'headless': run}
    return {'contract': 'FIVEAXIS_HEADLESS_PROFILE_PARITY_V1',
            'verdict': MATCH if problem is None and not differences else MISMATCH,
            'summary': summary_name, 'compared': list(PARITY_KEYS),
            'differences': differences, 'problem': problem,
            'gui_machine': snapshot.get('machine'), 'gui_slicing': snapshot.get('slicing')}


def run_folder(results_root, profile, mode, now=None):
    stamp = (now or datetime.now()).strftime('%Y%m%d-%H%M%S-%f')[:-3]
    return Path(results_root) / profile / f'{stamp}_{mode}'


def headless_arguments(mode, *, project, profile, out, calibration=None, count=400,
                       logs=(), stl=None, clearance=0.0, collision='pose',
                       geometry_mode='legacy'):
    """Command-line arguments of fiveaxis_headless.py for one GUI run.

    GEOMETRY-INTEGRATION-01: ``geometry_mode`` (the GUI's geometry mode) is passed to an STL
    run as ``--geometry-mode`` unless it is ``legacy`` (then the arguments are unchanged).
    """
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
        args += ['--generate', str(int(count)), '--stl', str(stl),
                 '--stl-clearance', f'{float(clearance):g}']
        if geometry_mode not in (None, 'legacy'):
            args += ['--geometry-mode', str(geometry_mode)]
        return args
    if not logs:
        raise ValueError('A visszajátszáshoz legalább egy .log fájl kell.')
    return args + [str(p) for p in logs]


class HeadlessPanel(QGroupBox):
    """Start, stop and follow the headless runs of the active profile."""

    availability_changed = Signal(bool, str)

    def __init__(self, window, project):
        super().__init__('Headless futtatás')
        self.window = window
        self.project = Path(project)
        self.results_root = self.project / 'headless_results' / 'gui'
        self.process = None
        self.mode = None
        self.out = None
        self.last_out = None
        self.started = None             # RUNTIME-LOG-01: perf_counter of the running job
        self.snapshot = None            # GUI-01.2: the profile snapshot of the running job
        self.parity = None              # GUI-01.2: the last run's profile parity record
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
        self.options_form = form            # GUI-01.1: the main window moves two rows out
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
        available = not reason and not self.busy
        tooltip = reason or f'Az aktív profillal fut: {self.window.machine_profile.name}'
        for button in self.buttons.values():
            button.setEnabled(available)
            button.setToolTip(tooltip)
        self.stop_button.setEnabled(self.busy)
        self.open_button.setEnabled(self.last_out is not None and self.last_out.is_dir())
        self.availability_changed.emit(available, tooltip)

    # --- run -------------------------------------------------------------------
    def _choose(self, mode):
        if mode == 'replay':
            files, _ = QFileDialog.getOpenFileNames(
                self, 'Naplók kiválasztása', str(self.project / 'logs'), 'Napló (*.log)')
            return {'logs': [Path(f) for f in files]} if files else None
        if mode == 'stl':
            path, _ = QFileDialog.getOpenFileName(
                self, 'STL kiválasztása', str(model_directory(self.project)), 'STL (*.stl)')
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
        if mode == 'stl':                    # GEOMETRY-INTEGRATION-01: the GUI's mode
            chosen.setdefault('geometry_mode', getattr(self.window, 'geometry_mode', 'legacy'))
        # GUI-01.2: the validated snapshot of the window, passed explicitly (--profile)
        snapshot = (self.window.profile_snapshot()
                    if hasattr(self.window, 'profile_snapshot') else None)
        profile = (snapshot['machine']['machine_profile'] if snapshot is not None
                   else self.window.machine_profile.name)
        out = run_folder(self.results_root, profile, mode)
        try:
            arguments = headless_arguments(
                mode, project=self.project, profile=profile, out=out,
                calibration=self.window._calibration_form_settings(),
                count=self.count.value(), clearance=self.clearance.value(),
                collision=self.collision.currentData(), **chosen)
        except ValueError as exc:
            self.status.setText(str(exc))
            self.window._log_event('headless_rejected', mode=mode, message=str(exc))
            return False
        if snapshot is not None:
            try:
                write_selection(out, snapshot, mode, arguments)
            except OSError as exc:
                message = f'A futás profiladatai nem írhatók: {exc}'
                self.status.setText(message)
                self.window._log_event('headless_rejected', mode=mode, message=message)
                return False
        self.snapshot, self.parity = snapshot, None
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
        self.started = perf_counter()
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
        elif not self._check_parity():
            diff = ', '.join(self.parity['differences']) or self.parity['problem']
            self._done(f'HIBA – a futás gépprofilja eltér a GUI-étól ({diff}); az eredmény a '
                       f'mappában maradt: {self.out}')
        else:
            self._done('Kész · ' + str(self.out.relative_to(self.project)
                                       if self.out.is_relative_to(self.project) else self.out),
                       ok=True)

    def _check_parity(self):
        """GUI-01.2: True unless the finished run used another machine than the GUI."""
        if self.snapshot is None:
            return True
        self.parity = profile_parity(self.snapshot, self.mode, self.out)
        try:
            _write_new_json(self.out / PARITY_FILE, self.parity)
        except OSError as exc:
            self.parity['write_error'] = str(exc)
        self.window._log_event('headless_profile_parity', mode=self.mode, out=str(self.out),
                               verdict=self.parity['verdict'],
                               differences=sorted(self.parity['differences']))
        return self.parity['verdict'] == MATCH

    def _done(self, message, ok=False):
        process, self.process = self.process, None
        if process is not None:
            process.deleteLater()
        self.last_out = self.out
        self.status.setText(f'{MODES[self.mode]}: {message}')
        self._log_end(message, ok)
        self.refresh()

    def _log_end(self, message, ok):
        """RUNTIME-LOG-01: how many points are good, or the end of the output of a failure."""
        fields = {'mode': self.mode, 'out': str(self.out), 'message': message}
        if self.started is not None:
            fields['seconds'] = round(perf_counter() - self.started, 1)
        if ok:
            try:
                fields.update(headless_log.result_fields(self.mode, MODES[self.mode], self.out))
            except Exception as exc:         # the log never stops the panel
                fields['message'] += (' · az eredmény nem olvasható: '
                                      f'{type(exc).__name__}: {exc}')
        else:
            fields['output_tail'] = self.output.toPlainText().splitlines()[-20:]
        self.window._log_event('headless_finished' if ok else 'headless_failed', **fields)

    def open_results(self):
        if self.last_out is not None and self.last_out.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_out)))
