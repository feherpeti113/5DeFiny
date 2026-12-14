"""Generational slicer search with cancellable background evaluation."""
from threading import Event

from PySide6.QtCore import QObject, QThread, Signal, Slot, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QProgressBar,
    QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from core.optimization import (
    EvolutionConfig, ParameterRange, export_results, optimize_mesh,
)
from core.slicer import FIXED_TOOL_TILT_DEG


class OptimizationWorker(QObject):
    generation = Signal(object)
    succeeded = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, mesh, parameters, config, initial, objective, cancel):
        super().__init__()
        self.mesh = mesh
        self.parameters = parameters
        self.config = config
        self.initial = initial
        self.objective = objective
        self.cancel = cancel

    @Slot()
    def run(self):
        try:
            result = optimize_mesh(
                self.mesh, self.parameters, self.config, initial=self.initial,
                objective=self.objective, on_generation=self.generation.emit,
                should_cancel=self.cancel.is_set)
        except Exception as exc:
            self.failed.emit(f'{type(exc).__name__}: {exc}')
        else:
            self.succeeded.emit(result)
        finally:
            self.finished.emit()


class OptimizationDialog(QDialog):
    """Keep trial settings separate until the user applies a completed winner."""

    def __init__(self, mesh, layer_height, infill, infill_angle_deg,
                 bed_tilt_deg=0.0, parent=None, runtime_log=None):
        super().__init__(parent)
        self.setWindowTitle('Generációs optimalizálás')
        self.resize(1200, 700)
        self.mesh = mesh
        self.runtime_log = runtime_log
        self.initial = dict(layer_height=layer_height, infill=infill,
                            infill_angle_deg=infill_angle_deg,
                            bed_tilt_deg=bed_tilt_deg)
        self.best_parameters = None
        self.result = None
        self._thread = None
        self._worker = None
        self._cancel = Event()
        self._close_pending = False

        layout = QVBoxLayout(self)
        description = QLabel(
            'A legjobb jelöltek változatlanul továbbjutnak. A többi új jelölt '
            'keresztezéssel és mutációval készül. A nagyobb pontszám jobb.\n'
            'Az alapértelmezett pontozás a két első kontúrréteg átfedését és az '
            'asztal dőlésszögét értékeli; fizikai nyomatminőséget nem mér. '
            f'A {FIXED_TOOL_TILT_DEG:g}°-os technológiai szerszámdőlés rögzített, '
            'az optimalizált '
            'paraméter az asztal dőlése.')
        description.setWordWrap(True)
        layout.addWidget(description)

        self.settings = QWidget()
        settings_layout = QVBoxLayout(self.settings)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.population = self._integer(2, 1000, 20)
        self.generations = self._integer(1, 1000, 10)
        self.elites = self._integer(1, 19, 4)
        self.population.valueChanged.connect(self._population_changed)
        self.mutation = self._decimal(0, 100, 25, 1, 1)
        self.mutation.setSuffix(' %')
        self.seed = self._integer(0, 2147483647, 42)
        self.objective = QComboBox()
        self.objective.addItem('Legjobb rétegátfedés', 'overlap')
        self.objective.addItem('Kiegyensúlyozott: pályahossz és részletesség', 'balanced')
        self.objective.addItem('Minél rövidebb pálya', 'shortest')
        self.objective.addItem('Minél finomabb rétegek', 'detail')
        form.addRow('Populáció / generáció', self.population)
        form.addRow('Generációk száma', self.generations)
        form.addRow('Változatlanul továbbvitt legjobbak', self.elites)
        form.addRow('Mutáció esélye paraméterenként', self.mutation)
        form.addRow('Véletlenmag (megismételhető futás)', self.seed)
        form.addRow('Cél', self.objective)
        settings_layout.addLayout(form)

        bounds = QGridLayout()
        bounds.addWidget(QLabel('Keresési tartomány'), 0, 0)
        bounds.addWidget(QLabel('Minimum'), 0, 1)
        bounds.addWidget(QLabel('Maximum'), 0, 2)
        self.ranges = {}
        specs = (
            ('layer_height', 'Rétegmagasság (mm)', .05, 5, layer_height, layer_height, .05),
            ('infill', 'Infill (%)', 0, 100, infill, infill, 5),
            ('infill_angle_deg', 'Infill szög (°)', 0, 180, 0, 180, 5),
            ('bed_tilt_deg', 'Asztal dőlésszög (°)', 0, 45, 0, 45, .5),
        )
        for row, (name, label, low, high, start, end, step) in enumerate(specs, 1):
            minimum = self._decimal(low, high, start, step)
            maximum = self._decimal(low, high, end, step)
            self.ranges[name] = (minimum, maximum)
            bounds.addWidget(QLabel(label), row, 0)
            bounds.addWidget(minimum, row, 1)
            bounds.addWidget(maximum, row, 2)
        settings_layout.addLayout(bounds)
        note = QLabel('Azonos minimum és maximum esetén a paraméter rögzített. '
                      'Az infill minimuma az elfogadható legkisebb kitöltés.')
        note.setWordWrap(True)
        settings_layout.addWidget(note)
        layout.addWidget(self.settings)

        buttons = QHBoxLayout()
        self.run_button = QPushButton('Tesztelés indítása')
        self.run_button.clicked.connect(self.start_search)
        self.cancel_button = QPushButton('Megszakítás')
        self.cancel_button.clicked.connect(self.cancel_search)
        self.cancel_button.setEnabled(False)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)
        self.progress = QProgressBar()
        self.progress.setRange(0, self.generations.value())
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.table = QTableWidget(0, 15)
        self.table.setHorizontalHeaderLabels(
            ['Generáció', 'Legjobb pontszám', 'Átfedés',
             'Érvényes jelöltek', 'Elutasított jelöltek',
             'Z1 min/max', 'Z2 min/max', 'Z3 min/max',
             'Max asztaldőlés (°)', 'Virtuális fej-Z', 'Első hibás pont',
             'Réteg (mm)', 'Infill (%)', 'Szög (°)', 'Asztal dőlés (°)'])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        layout.addWidget(self.table)
        self.status = QLabel('Állítsd be a keresést, majd indítsd a tesztelést.')
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)
        footer = QHBoxLayout()
        self.export_button = QPushButton('Összes eredmény mentése CSV-be')
        self.export_button.clicked.connect(self.save_results)
        self.export_button.setEnabled(False)
        self.apply_button = QPushButton('Legjobb alkalmazása és szeletelés')
        self.apply_button.clicked.connect(self.apply_best)
        self.apply_button.setEnabled(False)
        self.close_button = QPushButton('Bezárás')
        self.close_button.clicked.connect(self.reject)
        footer.addWidget(self.export_button)
        footer.addWidget(self.apply_button)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

    def _log_event(self, name, **fields):
        if self.runtime_log is not None:
            self.runtime_log.event(name, **fields)

    @staticmethod
    def _integer(low, high, value):
        widget = QSpinBox()
        widget.setRange(low, high)
        widget.setValue(value)
        return widget

    @staticmethod
    def _decimal(low, high, value, step, decimals=6):
        widget = QDoubleSpinBox()
        widget.setDecimals(decimals)
        widget.setRange(low, high)
        widget.setSingleStep(step)
        widget.setValue(value)
        return widget

    def _population_changed(self, value):
        self.elites.setMaximum(value - 1)

    def start_search(self):
        if self._thread is not None:
            return
        parameters = []
        initial = {}
        try:
            for name, (minimum, maximum) in self.ranges.items():
                low, high = minimum.value(), maximum.value()
                if low > high:
                    raise ValueError('A minimum nem lehet nagyobb a maximumnál.')
                parameters.append(ParameterRange(name, low, high))
                initial[name] = min(high, max(low, self.initial[name]))
            config = EvolutionConfig(
                population_size=self.population.value(),
                generations=self.generations.value(), elite_count=self.elites.value(),
                mutation_rate=self.mutation.value() / 100, seed=self.seed.value())
        except ValueError as exc:
            self.status.setText(str(exc))
            return

        self.result = None
        self.best_parameters = None
        self.table.setRowCount(0)
        self.progress.setRange(0, config.generations)
        self.progress.setValue(0)
        self._cancel = Event()
        self._close_pending = False
        thread = QThread(self)
        worker = OptimizationWorker(
            self.mesh, parameters, config, initial, self.objective.currentData(), self._cancel)
        worker.moveToThread(thread)
        self._thread, self._worker = thread, worker
        thread.started.connect(worker.run)
        worker.generation.connect(self._generation_completed)
        worker.succeeded.connect(self._search_completed)
        worker.failed.connect(self._search_failed)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(self._thread_finished)
        thread.finished.connect(thread.deleteLater)
        self.settings.setEnabled(False)
        self.run_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.export_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self._log_event(
            'optimization_started', population=config.population_size,
            generations=config.generations, elite_count=config.elite_count,
            mutation_rate=config.mutation_rate, objective=self.objective.currentData())
        self.status.setText(
            f'Tesztelés folyamatban: {config.generations} generáció, '
            f'{config.population_size} jelölt generációnként…')
        thread.start()

    def _generation_completed(self, generation):
        row = self.table.rowCount()
        self.table.insertRow(row)
        best = generation.best
        candidates = list(generation.population)
        valid_count = sum(candidate.score is not None for candidate in candidates)
        rejected_count = len(candidates) - valid_count
        failed_candidate = next(
            (candidate for candidate in candidates
             if candidate.metrics.get('first_invalid_point') is not None), None)
        diagnostic_candidate = best or failed_candidate or next(
            (candidate for candidate in candidates if candidate.metrics), None)
        metrics = diagnostic_candidate.metrics if diagnostic_candidate else {}
        failed_metrics = failed_candidate.metrics if failed_candidate else {}
        first_invalid_point = (failed_metrics.get('first_invalid_point')
                               or metrics.get('first_invalid_point'))
        virtual_z_required = any(
            bool(candidate.metrics.get('virtual_z_required'))
            for candidate in candidates)

        def range_text(name):
            minimum = metrics.get(f'min_{name}')
            maximum = metrics.get(f'max_{name}')
            if minimum is None or maximum is None:
                return '—'
            return f'{minimum:.2f}..{maximum:.2f}'

        values = [str(generation.index)]
        if best is None:
            values.extend(['—', '—'])
        else:
            values.extend([
                f'{best.score:.6f}',
                f'{best.metrics.get("overlap", 0.0):.6f}',
            ])
        values.extend([
            str(valid_count),
            str(rejected_count),
            range_text('z1'),
            range_text('z2'),
            range_text('z3'),
            (f'{metrics["max_bed_tilt_deg"]:.2f}'
             if metrics.get('max_bed_tilt_deg') is not None else '—'),
            ('igen' if virtual_z_required else 'nem'),
            str(first_invalid_point or '—'),
        ])
        if best is None:
            values.extend(['—'] * 4)
        else:
            values.extend([
                f'{best.parameters["layer_height"]:.6f}',
                f'{best.parameters["infill"]:.6f}',
                f'{best.parameters["infill_angle_deg"]:.6f}',
                f'{best.parameters["bed_tilt_deg"]:.6f}',
            ])
        failures = [candidate for candidate in candidates if candidate.error]
        self._log_event(
            'optimization_generation', generation=generation.index,
            population=len(candidates), valid_candidates=valid_count,
            rejected_candidates=rejected_count,
            best_score=(float(best.score) if best is not None else None),
            overlap=(float(best.metrics.get('overlap', 0.0))
                     if best is not None else None),
            failures=len(failures), first_invalid_point=first_invalid_point,
            max_bed_tilt_deg=metrics.get('max_bed_tilt_deg'),
            virtual_z_required=virtual_z_required)
        for column, value in enumerate(values):
            item = QTableWidgetItem(value)
            if column == 10 and failures:
                item.setToolTip(failures[0].error)
            self.table.setItem(row, column, item)
        self.table.scrollToBottom()
        self.progress.setValue(generation.index)
        if not self._cancel.is_set():
            self.status.setText(
                f'{generation.index}. generáció kész. '
                + (f'Legjobb pontszám: {best.score:.6f} | '
                   f'Átfedés: {best.metrics.get("overlap", 0.0):.6f} | '
                   f'Érvényes/elutasított: {valid_count}/{rejected_count}'
                   if best else
                   f'Nincs sikeres jelölt. Elutasított: {rejected_count}.'))

    def _search_completed(self, result):
        self.result = result
        self._log_event(
            'optimization_finished', evaluations=result.evaluations,
            cancelled=bool(result.cancelled),
            best_score=(float(result.best.score)
                        if result.best is not None else None),
            overlap=(float(result.best.metrics.get('overlap', 0.0))
                     if result.best is not None else None))
        state = 'Megszakítva' if result.cancelled else 'Befejezve'
        text = f'{state}. Tényleges kiértékelések: {result.evaluations}.'
        if result.best is not None:
            text += (f' Legjobb pontszám: {result.best.score:.6f}.'
                     f' Átfedés: {result.best.metrics.get("overlap", 0.0):.6f}.')
        else:
            text += ' Nincs alkalmazható eredmény.'
            errors = [candidate.error for generation in result.history
                      for candidate in generation.population if candidate.error]
            if errors:
                text += f' Első hiba: {errors[0]}'
        self.status.setText(text)

    def _search_failed(self, message):
        self.status.setText(f'Optimalizálási hiba: {message}')

    def _thread_finished(self):
        self._thread = None
        self._worker = None
        self.settings.setEnabled(True)
        self.run_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.export_button.setEnabled(self.result is not None and bool(self.result.history))
        self.apply_button.setEnabled(self.result is not None and self.result.best is not None)
        if self._close_pending:
            super().reject()

    def cancel_search(self):
        if self._thread is None:
            return
        self._log_event('optimization_cancel_requested')
        self._cancel.set()
        self.cancel_button.setEnabled(False)
        self.status.setText('Megszakítás kérve. Az aktuális jelölt kiértékelése még befejeződik…')

    def save_results(self):
        if self.result is None or self._thread is not None:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, 'Optimalizálási eredmények mentése', 'optimalizalas.csv', 'CSV (*.csv)')
        if not filename:
            return
        try:
            export_results(self.result, filename)
        except Exception as exc:
            self.status.setText(f'Mentési hiba: {type(exc).__name__}: {exc}')
        else:
            self.status.setText(f'Eredmények mentve: {filename}')

    def apply_best(self):
        if self._thread is None and self.result is not None and self.result.best is not None:
            self.best_parameters = dict(self.result.best.parameters)
            self.accept()

    def reject(self):
        if self._thread is not None:
            self._close_pending = True
            self.cancel_search()
            return
        super().reject()

    def closeEvent(self, event):
        if self._thread is not None:
            event.ignore()
            self.reject()
            return
        super().closeEvent(event)
