"""GUI-01.1: the settings dialog of the main window (seven tabs, save and load).

The dialog does not create parameters of its own. The main window hands over its existing
widgets (spin boxes, combo boxes, check boxes, whole group boxes); they keep their signal
connections, so a change here acts exactly as it did in the old sidebars. Each saved value is
a ``Setting``: key, tab, the widget, its kind, where it lived before GUI-01.1 and what reads it.

Saved file (``FIVEAXIS_GUI_SETTINGS_V1``)::

    {"contract": ..., "software_version": ..., "saved_utc": ..., "values": {key: value}}

Loading is all or nothing: an unknown key, a value of the wrong type, out of range or not in
the list rejects the whole file and nothing changes. A missing key keeps the current value.
The machine profile is applied first (it sets the ranges of the other fields).

GUI-01.2: the dialog also shows the stored profiles (``set_header``: the main window's slicing
profile bar above the tabs), says when any saved value changes (``changed``) and gives the
slicing / UI values without the machine (``slicing_values``) for a slicing profile.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import math
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractButton, QComboBox, QDialog, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout,
                               QWidget)

SETTINGS_CONTRACT = 'FIVEAXIS_GUI_SETTINGS_V1'
MACHINE_KEY = 'machine_profile'           # the machine reference of the 29 values
TABS = (('machine', 'Gép'), ('extrusion', 'Extrudálás'), ('layers', 'Rétegek'),
        ('strategy', 'Stratégia'), ('rendering', 'Megjelenítés'), ('knowledge', 'Tudás'),
        ('network', 'Hálózat'))
# ADAPT-01: saved for a short time as settings, now always on; a file that has them still loads
RETIRED_KEYS = ('unite_small_overlaps', 'resample_coplanar')
KINDS = ('float', 'int', 'bool', 'choice', 'text', 'profile')


class SettingsError(ValueError):
    """A settings file that cannot be applied; nothing was changed."""


@dataclass
class Setting:
    key: str
    tab: str
    label: str
    widget: QWidget
    kind: str
    source: str          # where the widget lived before GUI-01.1
    used_by: str         # what reads the value

    def value(self, window):
        w = self.widget
        if self.kind == 'float':
            return float(w.value())
        if self.kind == 'int':
            return int(w.value())
        if self.kind == 'bool':
            return bool(w.isChecked())
        if self.kind == 'choice':
            return w.currentData()
        if self.kind == 'text':
            return w.currentText()
        profile = window.machine_profile
        return None if profile is None else profile.name

    def check(self, value):
        """The reason ``value`` cannot be set, or None."""
        w = self.widget
        if self.kind in ('float', 'int'):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return f'szám kell, nem {type(value).__name__}'
            if self.kind == 'int' and not isinstance(value, int):
                return 'egész szám kell'
            if not math.isfinite(value):
                return 'nem véges szám'
            if not w.minimum() <= value <= w.maximum():
                return f'a tartományon kívül ({w.minimum():g} … {w.maximum():g})'
            return None
        if self.kind == 'bool':
            return None if isinstance(value, bool) else 'true vagy false kell'
        if self.kind == 'choice':
            return None if w.findData(value) >= 0 else f'nincs ilyen választás: {value!r}'
        if self.kind == 'text':
            return None if isinstance(value, str) and w.findText(value) >= 0 else \
                f'nincs ilyen választás: {value!r}'
        if not isinstance(value, str) or w.findData(value) < 0:
            return f'ismeretlen gépprofil: {value!r}'
        return None

    def set(self, window, value):
        w = self.widget
        if self.kind in ('float', 'int'):
            w.setValue(value)
        elif self.kind == 'bool':
            w.setChecked(value)
        elif self.kind == 'choice':
            w.setCurrentIndex(w.findData(value))
        elif self.kind == 'text':
            w.setCurrentText(value)
        elif not window.set_machine_profile(value):
            raise SettingsError(f'A(z) {value} gépprofil nem állítható be most '
                                '(fut egy háttérfeladat, vagy a profil hibás).')


class SettingsDialog(QDialog):
    """Seven tabs; the widgets belong to the main window's existing functions."""

    changed = Signal()                   # GUI-01.2: a saved value changed (any source)

    def __init__(self, window, settings_dir=None):
        super().__init__(window)
        self.window = window
        self.settings_dir = Path(settings_dir) if settings_dir else Path.home()
        self.setObjectName('settings_dialog')
        self.setWindowTitle('Beállítások')
        self.setModal(False)
        self.settings = {}               # key -> Setting, in the order they are applied
        self.notes = {}                  # tab -> text of what the tab does not have yet
        self.defaults = None
        self.tabs = QTabWidget()
        self.tabs.setObjectName('settings_tabs')
        self.pages = {}
        for key, title in TABS:
            page = QWidget()
            page.setObjectName(f'settings_tab_{key}')
            box = QVBoxLayout(page)
            box.setContentsMargins(8, 8, 8, 8)
            box.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setWidget(page)
            self.pages[key] = page
            self.tabs.addTab(scroll, title)
        self.status = QLabel('')
        self.status.setObjectName('settings_status')
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        buttons = QHBoxLayout()
        self.load_button = QPushButton('Betöltés…')
        self.load_button.setObjectName('settings_load')
        self.load_button.clicked.connect(self.choose_and_load)
        self.save_button = QPushButton('Mentés…')
        self.save_button.setObjectName('settings_save')
        self.save_button.clicked.connect(self.choose_and_save)
        self.defaults_button = QPushButton('Alapértékek')
        self.defaults_button.setObjectName('settings_defaults')
        self.defaults_button.setToolTip('Az indításkori értékek visszaállítása.')
        self.defaults_button.clicked.connect(self.restore_defaults)
        self.close_button = QPushButton('Bezárás')
        self.close_button.clicked.connect(self.close)
        for b in (self.load_button, self.save_button, self.defaults_button):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        self.header = None                   # GUI-01.2: the profile bar above the tabs
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.status)
        layout.addLayout(buttons)
        self.resize(560, 640)

    # -- building ----------------------------------------------------------------------
    def _insert(self, tab, widget):
        box = self.pages[tab].layout()
        box.insertWidget(box.count() - 1, widget)       # above the closing stretch
        return widget

    def add_widget(self, tab, widget):
        """A whole existing group (e.g. the profile or the Klipper group)."""
        return self._insert(tab, widget)

    def add_group(self, tab, title, rows, *, name=None):
        """A group of ``rows``: Setting, (label, widget), a widget or a text (note)."""
        group = QGroupBox(title)
        if name:
            group.setObjectName(name)
        form = QFormLayout(group)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        for row in rows:
            if isinstance(row, Setting):
                self.register(row)
                if isinstance(row.widget, QAbstractButton) and row.kind == 'bool':
                    form.addRow(row.widget)
                else:
                    form.addRow(row.label, row.widget)
            elif isinstance(row, tuple):
                form.addRow(row[0], row[1])
            elif isinstance(row, str):
                note = QLabel(row)
                note.setWordWrap(True)
                note.setStyleSheet('color: #555;')
                form.addRow(note)
            else:
                form.addRow(row)
        return self._insert(tab, group)

    def add_note(self, tab, text, *, name=None):
        note = QLabel(text)
        note.setWordWrap(True)
        note.setStyleSheet('color: #555;')
        if name:
            note.setObjectName(name)
        self.notes[tab] = text
        return self._insert(tab, note)

    def register(self, setting):
        if setting.kind not in KINDS or setting.tab not in self.pages:
            raise ValueError(f'hibás beállítás: {setting.key}')
        if setting.key in self.settings:
            raise ValueError(f'kétszer regisztrált beállítás: {setting.key}')
        self.settings[setting.key] = setting
        w = setting.widget                   # GUI-01.2: one 'changed' for every value
        signal = (getattr(w, 'valueChanged', None) if setting.kind in ('float', 'int') else
                  getattr(w, 'toggled', None) if setting.kind == 'bool' else
                  getattr(w, 'currentIndexChanged', None))
        if signal is not None:
            signal.connect(lambda *_: self.changed.emit())
        return setting

    def set_header(self, widget):
        """GUI-01.2: a widget above the tabs (the slicing profile bar)."""
        self.layout().insertWidget(0, widget)
        self.header = widget
        return widget

    def finish(self):
        """Remember the values at start-up (the 'Alapértékek' button)."""
        self.defaults = self.values()

    # -- values --------------------------------------------------------------------------
    def values(self):
        return {k: s.value(self.window) for k, s in self.settings.items()}

    def slicing_values(self):
        """GUI-01.2: the values of a slicing profile (everything but the machine)."""
        return {k: v for k, v in self.values().items() if k != MACHINE_KEY}

    def default_slicing_values(self):
        """The start-up values without the machine (slicing profile 000)."""
        return {k: v for k, v in (self.defaults or {}).items() if k != MACHINE_KEY}

    def mapping(self):
        """One row per saved parameter (the parameter mapping of GUI-01.1)."""
        titles = dict(TABS)
        rows = []
        for s in self.settings.values():
            rows.append({'key': s.key, 'tab': s.tab, 'tab_title': titles[s.tab],
                         'label': s.label, 'kind': s.kind,
                         'widget': type(s.widget).__name__,
                         'object_name': s.widget.objectName() or None,
                         'source': s.source, 'used_by': s.used_by})
        return rows

    def check_values(self, values):
        """Every problem of ``values`` (dict key -> reason); empty if it can be applied."""
        if not isinstance(values, dict):
            return {'values': 'objektum (kulcs → érték) kell'}
        problems = {}
        for key, value in values.items():
            if key in RETIRED_KEYS:
                continue
            setting = self.settings.get(key)
            if setting is None:
                problems[key] = 'ismeretlen beállítás'
                continue
            reason = setting.check(value)
            if reason:
                problems[key] = reason
        return problems

    def apply_values(self, values):
        """Apply all of ``values`` or nothing. Returns the report; raises SettingsError."""
        problems = self.check_values(values)
        before = self.values()
        profile_keys = [k for k, s in self.settings.items() if s.kind == 'profile']
        switching = any(k in values and values[k] != before[k] for k in profile_keys)
        # a range problem may disappear with the new profile (it sets the tilt ranges):
        # those are checked again after the switch, everything else rejects the file now
        hard = {k: r for k, r in problems.items()
                if not (switching and k not in profile_keys
                        and r.startswith('a tartományon kívül'))}
        if hard:
            raise SettingsError(self._problem_text(hard))
        changed, unchanged = [], []
        for key in profile_keys:
            if key in values:
                self._set(key, values[key], before, changed, unchanged)
        problems = self.check_values({k: v for k, v in values.items() if k not in profile_keys})
        if problems:
            for key in changed:                         # undo the profile switch
                self.settings[key].set(self.window, before[key])
            raise SettingsError(self._problem_text(problems))
        for key, setting in self.settings.items():
            if key in values and setting.kind != 'profile':
                self._set(key, values[key], before, changed, unchanged)
        missing = [k for k in self.settings if k not in values]
        return {'changed': changed, 'unchanged': unchanged, 'missing': missing}

    def _set(self, key, value, before, changed, unchanged):
        if before[key] == value:
            unchanged.append(key)
            return
        self.settings[key].set(self.window, value)
        changed.append(key)

    @staticmethod
    def _problem_text(problems):
        return 'Nem töltöttem be semmit: ' + '; '.join(f'{k}: {r}' for k, r in problems.items())

    # -- files -----------------------------------------------------------------------
    def document(self):
        return {'contract': SETTINGS_CONTRACT,
                'software_version': getattr(self.window, 'software_version', None),
                'saved_utc': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                'values': self.values()}

    def save(self, path):
        path = Path(path)
        text = json.dumps(self.document(), indent=1, ensure_ascii=False) + '\n'
        path.write_text(text, encoding='utf-8')
        self.status.setText(f'Mentve: {path}')
        self.window._log_event('settings_saved', path=str(path), values=len(self.settings))
        return path

    def load(self, path):
        """Read ``path`` and apply it (all or nothing). Returns the report."""
        path = Path(path)
        try:
            doc = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise SettingsError(f'Nem olvasható: {exc}') from exc
        if not isinstance(doc, dict) or doc.get('contract') != SETTINGS_CONTRACT:
            raise SettingsError(f'Nem {SETTINGS_CONTRACT} beállításfájl.')
        report = self.apply_values(doc.get('values'))
        self.status.setText(
            f'Betöltve: {path.name} · {len(report["changed"])} érték változott, '
            f'{len(report["unchanged"])} azonos'
            + (f', {len(report["missing"])} hiányzott a fájlból (maradt)'
               if report['missing'] else ''))
        self.window._log_event('settings_loaded', path=str(path), **{
            k: len(v) for k, v in report.items()})
        return report

    def restore_defaults(self):
        if self.defaults is None:
            return None
        try:
            report = self.apply_values(dict(self.defaults))
        except SettingsError as exc:
            self.status.setText(str(exc))
            return None
        self.status.setText(f'Alapértékek: {len(report["changed"])} érték változott.')
        return report

    def choose_and_save(self):
        path, _ = QFileDialog.getSaveFileName(
            self, 'Beállítások mentése', str(self.settings_dir / 'fiveaxis-beallitasok.json'),
            'Beállítások (*.json)')
        if path:
            try:
                self.save(path)
            except OSError as exc:
                self.status.setText(f'A mentés nem sikerült: {exc}')

    def choose_and_load(self):
        path, _ = QFileDialog.getOpenFileName(
            self, 'Beállítások betöltése', str(self.settings_dir), 'Beállítások (*.json)')
        if path:
            try:
                self.load(path)
            except SettingsError as exc:
                self.status.setText(str(exc))
                self.window._log_event('settings_rejected', path=str(path), message=str(exc))
