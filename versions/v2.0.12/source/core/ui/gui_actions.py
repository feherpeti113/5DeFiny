"""GUI-01.2: inventory of every interactive control of the main window, with its decision.

Decisions for the controls that existed before GUI-01.2:

* KEEP            – stays where the user works with it (place given).
* MERGE           – the same function is reached through another control (``merged_into``);
                    the duplicate control is gone, the backend function stays (the
                    profile selector: two lists merged into this one control).
* DEVELOPER       – diagnostic / calibration tool: moved unchanged to the developer dialog.
* REMOVE_FROM_GUI – the control is gone from the window; nothing it did is lost.

Controls added by GUI-01.2 have the decision NEW. The 29 saved settings are generated from the
settings dialog's registry (KEEP in their tab). ``test_main_window_actions`` checks that every
interactive widget of a built window is listed exactly once and sits where its entry says, and
``headless_results/gui_01_2/action_inventory.py`` writes the report table with source lines.
"""
from dataclasses import dataclass, field
from typing import Optional, Tuple

KEEP, MERGE, DEVELOPER, REMOVE, NEW = 'KEEP', 'MERGE', 'DEVELOPER', 'REMOVE_FROM_GUI', 'NEW'
DECISIONS = (KEEP, MERGE, DEVELOPER, REMOVE, NEW)
MW, PV, HP, SD, QW, DD = ('core/ui/main_window.py', 'core/ui/reference_plane_preview.py',
                          'core/ui/headless_panel.py', 'core/ui/settings_dialog.py',
                          'core/ui/quad_workspace.py', 'core/ui/developer_dialog.py')
PLACES = {
    'top_bar': 'felső sáv', 'workspace_bar': 'munkaterület-sáv (a nézetek fölött)',
    'quad_pane': 'nézetpanel fejléce', 'left_sidebar': 'bal oldalsáv (Gépvezérlés)',
    'page:main': 'MAIN lap', 'page:headless': 'HEADLESS lap', 'page:results': 'Eredmények lap',
    'settings:profiles': 'Beállítások · szeletelési profil sáv',
    'settings:buttons': 'Beállítások · alsó gombsor', 'developer': 'Fejlesztői eszközök',
    'gone': '– (nincs a felületen)'}


@dataclass(frozen=True)
class Action:
    path: str                       # attribute path from the main window ('' = gone)
    decision: str
    place: str                      # key of PLACES or 'settings:<tab>'
    was: str                        # where it was before GUI-01.2
    does: str                       # signal → slot / backend (what it depends on)
    reason: str
    evidence: Tuple[Tuple[str, str], ...] = field(default=())   # (file, regex) source lines
    merged_into: Optional[str] = None
    lazy: bool = False              # created only when used (not in a fresh window)


def _a(path, decision, place, was, does, reason, *evidence, merged_into=None, lazy=False):
    return Action(path, decision, place, was, does, reason, tuple(evidence), merged_into, lazy)


_PROFILE = 'Beállítások → Gép'
ACTIONS = (
    # -- top bar ---------------------------------------------------------------------------
    _a('stl_button', KEEP, 'top_bar', 'felső sáv (GUI-01.1)',
       'clicked → ReferencePlanePreview._choose_stl → import_handler = MainWindow.import_stl '
       '→ ModelJob(load) háttérszál', 'Az egyetlen STL-import gomb; a foglaltságot most ez '
       'jelzi (régen az import_button).',
       (PV, r'self\.load_button\.clicked\.connect'), (MW, r'import_handler=self\.import_stl'),
       (MW, r'load_button\.setEnabled\(False\)')),
    _a('import_button', MERGE, 'gone', 'bal oldalsáv · Haladó', 'clicked → import_stl',
       'Ugyanazt a MainWindow.import_stl-t hívta, mint a felső sáv STL-gombja; '
       'a foglaltságjelzés átkerült oda.', (MW, r'def import_stl'),
       merged_into='stl_button'),
    _a('model_cancel_button', KEEP, 'top_bar', 'felső sáv (GUI-01.1)',
       'clicked → cancel_model_load (ModelJob.request_cancel)', 'Csak betöltés közben látszik.',
       (MW, r'self\.model_cancel_button\.clicked\.connect')),
    _a('mesh_scale', KEEP, 'top_bar', 'felső sáv (GUI-01.1)',
       'valueChanged → _mesh_scale_changed → _sync_reference_plane_model, update_scene',
       'A modell megjelenítési mérete (szeletelés a méretezett modellen).',
       (MW, r'self\.mesh_scale\.valueChanged\.connect')),
    _a('mesh_scale_slider', KEEP, 'top_bar', 'felső sáv (GUI-01.1)',
       'valueChanged → mesh_scale.setValue', 'Gyors durva állítás ugyanarra az értékre.',
       (MW, r'self\.mesh_scale_slider\.valueChanged\.connect')),
    _a('page_buttons[main]', KEEP, 'top_bar', 'felső sáv (GUI-01.1)', 'clicked → show_page',
       'Lapváltás.', (MW, r'button\.clicked\.connect\(lambda _=False, k=key: self\.show_page')),
    _a('page_buttons[headless]', KEEP, 'top_bar', 'felső sáv (GUI-01.1)',
       'clicked → show_page', 'Lapváltás.',
       (MW, r'button\.clicked\.connect\(lambda _=False, k=key: self\.show_page')),
    _a('page_buttons[results]', KEEP, 'top_bar', 'felső sáv (GUI-01.1)',
       'clicked → show_page → refresh_results', 'Lapváltás.',
       (MW, r'button\.clicked\.connect\(lambda _=False, k=key: self\.show_page')),
    _a('settings_button', KEEP, 'top_bar', 'felső sáv (GUI-01.1)',
       'clicked → open_settings', 'A beállítások és profilok ablaka.',
       (MW, r'self\.settings_button\.clicked\.connect')),
    _a('developer_button', NEW, 'top_bar', '–', 'clicked → open_developer_tools',
       'A fejlesztői eszközök egy kattintással elérhetők maradnak.',
       (MW, r'self\.developer_button\.clicked\.connect')),
    # -- workspace bar and panes ------------------------------------------------------------
    _a('sidebar_toggle', KEEP, 'workspace_bar', 'munkaterület-sáv',
       'toggled → _set_sidebar_visible', 'A kézi gépvezérlés sávja.',
       (MW, r'self\.sidebar_toggle\.toggled\.connect')),
    _a('slice_sidebar_toggle', KEEP, 'workspace_bar', 'munkaterület-sáv',
       'toggled → set_slice_sidebar_visible', 'A jobb oldali lapok elrejtése.',
       (MW, r'self\.slice_sidebar_toggle\.toggled\.connect')),
    _a('quad_restore_button', MERGE, 'gone', 'munkaterület-sáv ("Nézetek")',
       'clicked → open_reference_plane_preview → QuadWorkspace.restore',
       'Minden nézetpanel saját ⤢ gombja maximalizál és vissza is állítja az elrendezést; '
       'az open_reference_plane_preview API megmaradt.', (MW, r'def open_reference_plane_preview'),
       (QW, r'self\.max_button\.clicked\.connect'), merged_into='quad.panes[slice3d].max_button'),
    *(_a(f'quad.panes[{n}].max_button', KEEP, 'quad_pane', 'nézetpanel fejléce',
         'clicked → maximize_requested → QuadWorkspace.toggle_maximize',
         'Maximalizálás / visszaállítás (átvette a „Nézetek” gombot).',
         (QW, r'self\.max_button\.clicked\.connect'),
         (QW, r'pane\.maximize_requested\.connect')) for n in ('slice3d', 'uv', 'xy', 'machine')),
    # -- left sidebar: manual machine control ------------------------------------------------
    _a('axis_table', KEEP, 'left_sidebar', 'bal oldalsáv',
       'cellák: tengelyértékek és csúszkák', 'Kézi gépvezérlés.',
       (MW, r'self\.axis_table = QTableWidget')),
    *(_a(path, KEEP, 'left_sidebar', 'bal oldalsáv · tengelytáblázat',
         'valueChanged → _axis_spin_changed → bed.set_actuators / set_tilt, update_scene',
         'Kézi gépvezérlés (a profil határaival).',
         (MW, r'spin\.valueChanged\.connect\(lambda value, axis=name')) for path in (
        'x', 'y', 'axis_spins[Z1]', 'axis_spins[Z2]', 'axis_spins[Z3]', 'z_all', 'tilt_angle',
        'rotation_angle')),
    *(_a(f'axis_sliders[{n}]', KEEP, 'left_sidebar', 'bal oldalsáv · tengelytáblázat',
         'valueChanged → _axis_slider_changed → a tengely spinje', 'Kézi gépvezérlés.',
         (MW, r'slider\.valueChanged\.connect\(lambda value, axis=name'))
      for n in ('X', 'Y', 'Z1', 'Z2', 'Z3', 'Z ALL', 'Dőlés', 'Forgás')),
    _a('update_button', KEEP, 'left_sidebar', 'bal oldalsáv',
       'clicked → update_scene', 'Bizonytalan, ezért marad: a tengelyváltozás magától is '
       'frissít, de a gomb a mozgászár része és a jelenet újraszámolását kéri.',
       (MW, r"update = QPushButton\('Szimuláció frissítése'\); update\.clicked\.connect")),
    _a('advanced_toggle', REMOVE, 'gone', 'bal oldalsáv · „Haladó” lenyitó',
       'toggled → _toggle_advanced', 'A tartalma (STL-import, GUI-kockateszt) a felső sávba és '
       'a fejlesztői ablakba került; üres doboz nem marad.',
       (MW, r'GUI-01\.2: the GUI cube tests, the sphere calibration')),
    # -- MAIN page -------------------------------------------------------------------------
    _a('model_headless_button', KEEP, 'page:main', 'MAIN lap',
       'clicked → _run_loaded_stl_headless → HeadlessPanel.start(stl) → fiveaxis_headless.py',
       'A betöltött STL ellenőrzése; a HEADLESS lapra vált.',
       (MW, r'self\.model_headless_button\.clicked\.connect')),
    _a('reference_plane_preview.plane_spin', KEEP, 'page:main', 'MAIN lap',
       'valueChanged → _plane_changed', 'Bizonytalan összevonás (sík / irány / azimut ugyanazt '
       'az irányt mutatja), ezért mind a három marad.',
       (PV, r'self\.plane_spin\.valueChanged\.connect')),
    _a('reference_plane_preview.direction_spin', KEEP, 'page:main', 'MAIN lap',
       'valueChanged → _direction_changed', 'Navigáció; S1/S2 iránya is.',
       (PV, r'self\.direction_spin\.valueChanged\.connect')),
    _a('reference_plane_preview.azimuth_spin', KEEP, 'page:main', 'MAIN lap',
       'valueChanged → _azimuth_changed', 'Bizonytalan összevonás, marad (lásd sík).',
       (PV, r'self\.azimuth_spin\.valueChanged\.connect')),
    _a('reference_plane_preview.tilt_spin', KEEP, 'page:main', 'MAIN lap',
       'valueChanged → update_view', 'Navigáció; S2 céldőlése is.',
       (PV, r'self\.tilt_spin\.valueChanged\.connect')),
    _a('reference_plane_preview.z_spin', KEEP, 'page:main', 'MAIN lap',
       'valueChanged → _z_changed', 'Navigáció.', (PV, r'self\.z_spin\.valueChanged\.connect')),
    _a('reference_plane_preview.prev_button', KEEP, 'page:main', 'MAIN lap', 'clicked → step(-1)',
       'Léptetés.', (PV, r'self\.prev_button\.clicked\.connect')),
    _a('reference_plane_preview.play_button', KEEP, 'page:main', 'MAIN lap',
       'clicked → set_playing(True)', 'Léptetés.', (PV, r'self\.play_button\.clicked\.connect')),
    _a('reference_plane_preview.pause_button', KEEP, 'page:main', 'MAIN lap',
       'clicked → set_playing(False)', 'Léptetés.',
       (PV, r'self\.pause_button\.clicked\.connect')),
    _a('reference_plane_preview.next_button', KEEP, 'page:main', 'MAIN lap', 'clicked → step(+1)',
       'Léptetés.', (PV, r'self\.next_button\.clicked\.connect')),
    _a('reference_plane_preview.step_mode', KEEP, 'page:main', 'MAIN lap',
       'currentIndexChanged → redraw', 'A lejátszó része.',
       (PV, r'self\.step_mode\.currentIndexChanged\.connect')),
    _a('reference_plane_preview.speed_spin', KEEP, 'page:main', 'MAIN lap',
       'valueChanged → _speed_changed', 'A lejátszó része.',
       (PV, r'self\.speed_spin\.valueChanged\.connect')),
    _a('reference_plane_preview.export_button', KEEP, 'page:main', 'MAIN lap',
       'clicked → export_current (PNG + JSON, profile_selection kulccsal)', 'Metszetexport.',
       (PV, r'self\.export_button\.clicked\.connect')),
    _a('reference_plane_preview.reset_button', KEEP, 'page:main', 'MAIN lap',
       'clicked → reset_view', 'Kamera visszaállítása.',
       (PV, r'self\.reset_button\.clicked\.connect')),
    _a('reference_plane_preview.generate_button', KEEP, 'page:main', 'MAIN lap',
       'clicked → start_layer_generation (rls.LayerSequenceBuilder, háttérben)',
       'Generálás; a gép a GUI pillanatképéből (profile_identity, max. dőlés).',
       (PV, r'self\.generate_button\.clicked\.connect')),
    _a('reference_plane_preview.cancel_button', KEEP, 'page:main', 'MAIN lap',
       'clicked → cancel_layer_generation', 'Generálás megszakítása.',
       (PV, r'self\.cancel_button\.clicked\.connect')),
    _a('reference_plane_preview.layer_spin', KEEP, 'page:main', 'MAIN lap',
       'valueChanged → set_active_layer', 'Aktív réteg.',
       (PV, r'self\.layer_spin\.valueChanged\.connect')),
    _a('reference_plane_preview.export_layers_button', KEEP, 'page:main', 'MAIN lap',
       'clicked → export_layer_sequence (LAYER_* fájlok, profile_selection kulccsal)',
       'Rétegexport.', (PV, r'self\.export_layers_button\.clicked\.connect')),
    # -- HEADLESS page ------------------------------------------------------------------------
    _a('headless_panel.buttons[stl]', KEEP, 'page:headless', 'HEADLESS lap',
       'clicked → HeadlessPanel.start(stl) → fiveaxis_headless.py --profile --stl',
       'A termék része: tetszőleges STL ellenőrzése a kiválasztott géppel.',
       (HP, r'button\.clicked\.connect\(lambda _=False, m=mode: self\.start')),
    _a('headless_panel.count', KEEP, 'page:headless', 'HEADLESS lap',
       'value → --generate N', 'A futás mérete a futás gombjaihoz tartozik.',
       (HP, r'self\.count = QSpinBox')),
    _a('headless_panel.stop_button', KEEP, 'page:headless', 'HEADLESS lap',
       'clicked → HeadlessPanel.stop (QProcess.kill)', 'Futás leállítása.',
       (HP, r'self\.stop_button\.clicked\.connect')),
    _a('headless_panel.open_button', KEEP, 'page:headless', 'HEADLESS lap',
       'clicked → open_results', 'Eredménymappa.', (HP, r'self\.open_button\.clicked\.connect')),
    # -- Eredmények page -----------------------------------------------------------------------
    _a('results_list', KEEP, 'page:results', 'Eredmények lap',
       'itemActivated → open_selected_result', 'Csak olvas.',
       (MW, r'self\.results_list\.itemActivated\.connect')),
    _a('results_refresh_button', KEEP, 'page:results', 'Eredmények lap',
       'clicked → refresh_results', 'Csak olvas.',
       (MW, r'self\.results_refresh_button\.clicked\.connect')),
    _a('results_open_button', KEEP, 'page:results', 'Eredmények lap',
       'clicked → open_selected_result', 'Csak olvas.',
       (MW, r'self\.results_open_button\.clicked\.connect')),
    # -- settings dialog: machine profile, Klipper, profile bar, buttons ------------------------
    _a('profile_selector', MERGE, 'settings:machine', f'{_PROFILE} (GUI-01.1: nevek)',
       'activated → _machine_record_chosen → set_machine_record → machine_profiles.'
       'load_active_profile', 'A régi névválasztó és a gépprofil-rekordok egy listában: '
       'ID · név; az elem adata továbbra is a machine_profiles neve.',
       (MW, r'self\.profile_selector\.activated\.connect'),
       merged_into='profile_selector'),           # the names merged into this very list
    _a('machine_new_button', NEW, 'settings:machine', '–',
       'clicked → create_machine_record (machine_profiles validálja)', 'Létrehozás.',
       (MW, r'self\.machine_new_button\.clicked\.connect')),
    _a('machine_duplicate_button', NEW, 'settings:machine', '–',
       'clicked → duplicate_machine_record', 'Duplikálás.',
       (MW, r'self\.machine_duplicate_button\.clicked\.connect')),
    _a('machine_edit_button', NEW, 'settings:machine', '–',
       'clicked → edit_machine_record (új revízió; védett rekord nem)', 'Szerkesztés, mentés.',
       (MW, r'self\.machine_edit_button\.clicked\.connect')),
    _a('klipper_load_button', KEEP, 'settings:machine', f'{_PROFILE}',
       'clicked → choose_klipper_config → klipper_config / klipper_profile_sync (csak olvas)',
       'Művelet, nem beállítás.', (MW, r'self\.klipper_load_button\.clicked\.connect')),
    _a('slicing_selector', NEW, 'settings:profiles', '–',
       'activated → _slicing_chosen → set_slicing_record → SettingsDialog.apply_values',
       'Szeletelési profil választása (mindent vagy semmit).',
       (MW, r'self\.slicing_selector\.activated\.connect')),
    *(_a(f'slicing_buttons[{k}]', NEW, 'settings:profiles', '–', f'clicked → {slot}', reason,
         (MW, rf"\('{k}', ")) for k, slot, reason in (
        ('save', 'save_slicing_profile', 'Kifejezett mentés (új revízió); a 000 védett.'),
        ('save_as', 'save_slicing_profile_as', 'Új profil a jelenlegi értékekből.'),
        ('duplicate', 'duplicate_slicing_profile', 'Másolat a tárolt értékekből.'),
        ('rename', 'rename_slicing_profile', 'Átnevezés (új revízió).'),
        ('import', 'import_slicing_profile', 'FIVEAXIS_GUI_SETTINGS_V1 fájl profilként.'))),
    _a('settings_dialog.load_button', KEEP, 'settings:buttons', 'Beállítások (GUI-01.1)',
       'clicked → choose_and_load → load (V1 fájl, mindent vagy semmit)',
       'Régi fájlok közvetlen betöltése; változatlan szemantika.',
       (SD, r'self\.load_button\.clicked\.connect')),
    _a('settings_dialog.save_button', KEEP, 'settings:buttons', 'Beállítások (GUI-01.1)',
       'clicked → choose_and_save → save (V1 fájl)', 'Export V1 fájlba.',
       (SD, r'self\.save_button\.clicked\.connect')),
    _a('settings_dialog.defaults_button', KEEP, 'settings:buttons', 'Beállítások (GUI-01.1)',
       'clicked → restore_defaults', 'Indításkori értékek (nem ment).',
       (SD, r'self\.defaults_button\.clicked\.connect')),
    _a('settings_dialog.close_button', KEEP, 'settings:buttons', 'Beállítások (GUI-01.1)',
       'clicked → close', 'Bezárás.', (SD, r'self\.close_button\.clicked\.connect')),
    # -- developer dialog ---------------------------------------------------------------------
    _a('calibration_button', DEVELOPER, 'developer', 'bal oldalsáv · Haladó',
       'clicked → run_calibration_test → generate_calibration_path, CalibrationDialog',
       'GUI-kockateszt: kalibrációs eszköz.', (MW, r'self\.calibration_button\.clicked\.connect')),
    _a('fast_calibration_button', DEVELOPER, 'developer', 'bal oldalsáv · Haladó',
       'clicked → run_fast_calibration_test → ModelJob(calibration) → tanuló-adatbázis',
       'Gyors kinematikai mérés: kalibrációs eszköz.',
       (MW, r'self\.fast_calibration_button\.clicked\.connect')),
    _a('fast_calibration_cancel_button', DEVELOPER, 'developer', 'bal oldalsáv · Haladó',
       'clicked → cancel_fast_calibration', 'A gyors mérés része.',
       (MW, r'self\.fast_calibration_cancel_button\.clicked\.connect')),
    _a('calibration_step_button', DEVELOPER, 'developer', 'bal oldalsáv · Haladó',
       'clicked → step_calibration', 'A GUI-kockateszt része.',
       (MW, r'self\.calibration_step_button\.clicked\.connect')),
    _a('start_button', DEVELOPER, 'developer', 'bal oldalsáv · Haladó', 'clicked → start_path',
       'A GUI-kockateszt lejátszója.', (MW, r'self\.start_button\.clicked\.connect')),
    _a('pause_button', DEVELOPER, 'developer', 'bal oldalsáv · Haladó', 'clicked → pause_path',
       'A GUI-kockateszt lejátszója.', (MW, r'self\.pause_button\.clicked\.connect')),
    _a('stop_button', DEVELOPER, 'developer', 'bal oldalsáv · Haladó', 'clicked → stop_path',
       'A GUI-kockateszt lejátszója.', (MW, r'self\.stop_button\.clicked\.connect')),
    _a('developer_cube_settings_button', NEW, 'developer', '–',
       "clicked → open_settings('strategy')", 'A kocka beállításai a Stratégia fülön maradtak.',
       (MW, r'cube_settings\.clicked\.connect')),
    _a('headless_panel.buttons[calibration]', DEVELOPER, 'developer', 'HEADLESS lap',
       'clicked → HeadlessPanel.start(calibration) → fiveaxis_headless.py --calibration',
       'Kalibrációs futás; a kimenet a HEADLESS lapon.',
       (HP, r'button\.clicked\.connect\(lambda _=False, m=mode: self\.start'),
       (MW, r'button\.clicked\.connect\(self\._show_headless_if_running\)')),
    _a('headless_panel.buttons[generate]', DEVELOPER, 'developer', 'HEADLESS lap',
       'clicked → HeadlessPanel.start(generate) → fiveaxis_headless.py --generate',
       'Véletlen gépállapotok: diagnosztika.',
       (HP, r'button\.clicked\.connect\(lambda _=False, m=mode: self\.start')),
    _a('headless_panel.buttons[replay]', DEVELOPER, 'developer', 'HEADLESS lap',
       'clicked → HeadlessPanel.start(replay) → fiveaxis_headless.py <log>',
       'Napló-visszajátszás: diagnosztika.',
       (HP, r'button\.clicked\.connect\(lambda _=False, m=mode: self\.start')),
    _a('sphere_fast_button', DEVELOPER, 'developer', 'HEADLESS lap',
       'clicked → start_sphere_fast_calibration → sphere_fast_calibration.py --profile',
       'Gömbkalibráció: kalibrációs eszköz.',
       (MW, r'self\.sphere_fast_button\.clicked\.connect')),
    _a('developer_dialog.close_button', NEW, 'developer', '–', 'clicked → close', 'Bezárás.',
       (DD, r'close\.clicked\.connect')),
    _a('_calibration_dialog', DEVELOPER, 'developer', 'a kockateszt nyitja',
       'CalibrationDialog: rejected → close', 'Csak az élő kockateszt nyitja meg.',
       ('core/ui/calibration_dialog.py', r'buttons\.rejected\.connect'), lazy=True),
)

# Signals and callbacks that are not controls (all KEEP): the window's own infrastructure.
INFRASTRUCTURE = (
    ('timers', 'path_timer, render_timer, _scale_log_timer, _job_cancel_timer; preview: timer, '
     'gen_timer', 'lejátszás, rajzolási ütem, naplózás, betöltés megszakítása'),
    ('model jobs', 'ModelJob succeeded / failed / progress, ModelJobThread.finished (queued)',
     'STL-betöltés és gyors mérés háttérszálon'),
    ('headless process', 'QProcess readyRead / errorOccurred / finished; '
     'HeadlessPanel.availability_changed', 'headless futások, gombállapotok, Eredmények lap'),
    ('sphere process', 'QProcess readyReadStandardOutput / errorOccurred / finished',
     'gömbkalibráció'),
    ('views', 'QuadWorkspace maximized_changed / layout_changed, pane click (event filter), '
     'slice3d scroll_event', 'nézetek elrendezése, nagyítás'),
    ('slicing', 'ReferencePlanePreview.layers_finished → _collect_layer_validity',
     'tudástár-gyűjtés (csak bekapcsolva)'),
    ('settings', 'SettingsDialog.changed → _refresh_profile_texts (GUI-01.2)',
     'módosítva-jelzés'),
    ('window', 'dragEnterEvent / dropEvent (STL ráhúzás), closeEvent, _watch_for_errors '
     '(pressed → runtime_log.action)', 'betöltés, biztonságos bezárás, hibanapló'),
)


def setting_actions(window, skip=()):
    """The saved settings (KEEP in their tab), from the settings dialog's registry; widgets
    with an entry of their own in ACTIONS (``skip``) are left out."""
    out = []
    for key, s in window.settings_dialog.settings.items():
        if any(s.widget is w for w in skip):
            continue
        out.append(Action(f'settings[{key}]', KEEP, f'settings:{s.tab}', s.source,
                          f'{type(s.widget).__name__} → {s.used_by}',
                          'Mentett beállítás (FIVEAXIS_GUI_SETTINGS_V1, szeletelési profil).',
                          ((MW, rf"'{key}'"),)))
    return out


def inventory(window):
    """All entries: the controls above and the saved settings (in their order)."""
    own = [w for w in (resolve(window, a.path) for a in ACTIONS) if w is not None]
    return list(ACTIONS) + setting_actions(window, own)


def resolve(window, path):
    """The widget of an attribute path (None if it does not exist)."""
    if path.startswith('settings['):
        setting = window.settings_dialog.settings.get(path[9:-1])
        return None if setting is None else setting.widget
    obj = window
    for part in path.split('.'):
        name, _, key = part.partition('[')
        obj = getattr(obj, name, None)
        if obj is None:
            return None
        if key:
            obj = obj.get(key[:-1]) if isinstance(obj, dict) else None
            if obj is None:
                return None
    return obj


def place_of(window, widget):
    """Where ``widget`` is in the window now (a PLACES key or 'settings:<tab>')."""
    d = window.settings_dialog
    if window.developer_dialog.isAncestorOf(widget):
        return 'developer'
    if d.isAncestorOf(widget):
        if d.header is not None and d.header.isAncestorOf(widget):
            return 'settings:profiles'
        for key, page in d.pages.items():
            if page.isAncestorOf(widget):
                return f'settings:{key}'
        return 'settings:buttons'
    if window.app_bar.isAncestorOf(widget):
        return 'top_bar'
    for key, page in window.side_pages.items():
        if page.isAncestorOf(widget):
            return f'page:{key}'
    if window.sidebar_scroll.isAncestorOf(widget):
        return 'left_sidebar'
    if any(p.isAncestorOf(widget) for p in window.quad.panes.values()):
        return 'quad_pane'
    if window.workspace.isAncestorOf(widget):
        return 'workspace_bar'
    return 'unplaced'


def interactive_widgets(window):
    """Every interactive widget of the main window, its settings dialog and its developer
    dialog, without Qt's own parts (scroll bars, the line edit of a spin box / combo box, the
    item list of a combo box popup, table headers and corner button, a tab widget's tab bar,
    a tab bar's scroll arrows)."""
    from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider,
                                   QAbstractSpinBox, QComboBox, QHeaderView, QLineEdit,
                                   QScrollBar, QTabBar, QTabWidget, QWidget)
    kinds = (QAbstractButton, QComboBox, QAbstractSpinBox, QLineEdit, QAbstractSlider,
             QAbstractItemView, QTabBar)

    def qt_part(x):
        parent = x.parentWidget()
        if isinstance(x, QScrollBar) or type(x) is QAbstractButton:
            return True
        if isinstance(x, QLineEdit) and isinstance(parent, (QAbstractSpinBox, QComboBox)):
            return True
        if isinstance(x, QHeaderView) or (isinstance(x, QTabBar)
                                          and isinstance(parent, QTabWidget)):
            return True
        if x.objectName() in ('ScrollLeftButton', 'ScrollRightButton'):
            return True
        while parent is not None:                       # a combo box popup's list
            if isinstance(parent, QComboBox):
                return True
            parent = parent.parentWidget()
        return False

    seen = {}
    for root in (window, window.settings_dialog, window.developer_dialog):
        for x in [root, *root.findChildren(QWidget)]:
            if isinstance(x, kinds) and not qt_part(x):
                seen.setdefault(id(x), x)
    return list(seen.values())
