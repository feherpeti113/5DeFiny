"""EVOLVE-02A – master report (EVOLVE-02A_REPORT.md) from the gate / run JSON files."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def rj(p):
    p = Path(p)
    return json.loads(p.read_text(encoding='utf-8')) if p.is_file() else None


def rel(p):
    try:
        return str(Path(p).resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def f(v, nd=4):
    if v is None:
        return '–'
    if isinstance(v, float):
        if v != 0 and (abs(v) < 1e-3 or abs(v) >= 1e6):
            return f'{v:.3e}'
        return f'{v:.{nd}f}'
    return str(v)


def pf(b):
    return 'PASS' if b else 'FAIL'


OBJ_HU = {'rel_path_len_mm': 'relatív fúvóka–asztal út (mm)',
          'axis_travel_norm': 'tengelyút (normált)', 'turn_deg': 'irányváltás (°)',
          'waypoints': 'waypointok', 'slack_capped_mm': 'igazolt hézagtartalék (cap 1 mm)',
          'act_margin_capped_mm': 'aktuátormargó (cap 5 mm)'}


def write_report(out_base, gates):
    out_base, gates = Path(out_base), Path(gates)
    pre = rj(out_base / 'PREFLIGHT.json')
    g1, g2, it = rj(gates / 'gate1.json'), rj(gates / 'gate2.json'), rj(gates / 'interrupt.json')
    fr, g3 = rj(gates / 'final_runs.json'), rj(gates / 'gate3.json')
    full, ver = rj(gates / 'full_regression.json'), rj(gates / 'VERIFY.json')
    s1 = g1['status'] if g1 else 'NOT_RUN'
    s2 = g2['status'] if g2 else 'NOT_RUN'
    s3 = g3['status'] if g3 else 'NOT_RUN'
    runs = list((fr or {}).get('runs', {}).values())
    quality = {}
    for r in runs:
        quality[r['result']] = quality.get(r['result'], 0) + 1
    overall = 'PASS' if s1 == s2 == s3 == 'PASS' else ('BLOCKED' if pre and
                                                       pre['status'] != 'OK' else 'FAIL')
    L = []
    A = L.append
    A('# EVOLVE-02A – Folyamatos, kis adattárú evolúciós 5D pályaoptimalizáló')
    A('')
    A(f'- **Fejlesztési funkció: {overall}** · I. kapu: **{s1}** · II. kapu: **{s2}** · '
      f'III. kapu: **{s3}**')
    A(f"- Minőségjavulás (végső futások): {', '.join(f'{k}: {v}' for k, v in quality.items())}"
      ' – külön mért eredmény, nem előre feltételezett')
    if pre:
        idn = pre['identity']
        A(f"- Gép: `{idn['machine_profile']}`, gépazonosító `{idn['machine_fingerprint']}`, "
          f"profil SHA-256 `{idn['config_sha256']}`")
        A(f"- Validáló: `{pre['method']['method']}`, motor SHA-256 `{pre['engine_sha256']}` "
          f"(= TASK-02.7.6B: {pre['engine_sha256'] == pre['engine_sha256_6b']})")
    A('- **Fizikai minősítés: NOT_QUALIFIED · vezérlő-végrehajtás: NOT_ESTABLISHED.** A '
      '`FEASIBLE_MODEL` csak a modellezett gépre vonatkozik, sosem fizikai mozgási engedély. '
      'Nincs G-code, nincs gépmozgás, nincs nyomtatás.')
    A('- Csak nem extrudáló, E = 0 `TRAVEL` pályák (`JOINT_LINEAR_5D`). A teljes '
      'munkadarab-geometria ütközésellenőrzése nincs tanúsítva.')
    A('- Változatlan: v1.2 profil, kinematika, geometria, TASK-02.7.6B validáló '
      '(`motion_5d.py`, `motion_5d_bound.py`), Klipper-fájlok, korábbi referenciák. '
      'Commit nem készült; EVOLVE-02B / PATH-POST-01 nem indult.')
    A('')
    # 0 summary
    A('## 0. Összefoglaló')
    A('')
    A('- **Új modulok:** `core/learning/evolve_path.py` (PathCandidate, azonosító, '
      'célfüggvény, Pareto-elit, cache-ek, optimalizáló, checkpoint), '
      '`core/learning/evolve_operators.py` (mutáció, keresztezés, shortcut, javítás, '
      'determinisztikus RNG), `core/learning/test_evolve_path.py` (egységtesztek), '
      '`scripts/evolve_02a.py` (headless kampány), `scripts/evolve_02a_report.py`.')
    A('- Minden jelölt minden szegmense a változatlan 02.7.6B motorral ellenőrzött '
      '(folyamatonként egy újrahasznált motor); elfogadás csak ha **minden** szegmens '
      '`NO_DETECTED_VIOLATION` és mind a négy igazolás True.')
    A('- Mindhárom szintetikus feladatban a **közvetlen** start→cél mozgás '
      '`CLEARANCE_VIOLATION` (belső hézagsértés) – az optimalizáló ezt nem feltételezte '
      'megfelelőnek; a felhasználói stílusú „lesüllyesztés–átvitel–visszaemelés” seedek '
      'ellenőrzés után indultak.')
    if runs:
        A('- Végső futások (≤ 500 jelölt / 30 perc, futásonként): ' +
          '; '.join(f"{k.split('|')[0]} s{k.split('|')[1]}: F {f(r['baseline_F'])} → "
                    f"{f(r['best_F'])}, relatív út "
                    f"{f(r['objective_change']['rel_path_len_mm']['baseline'], 1)} → "
                    f"{f(r['objective_change']['rel_path_len_mm']['best'], 1)} mm"
                    for k, r in sorted(fr['runs'].items())))
    A('')
    # 1 preflight
    A('## 1. Read-only előellenőrzés (1. kapu feltétele)')
    A('')
    if pre:
        A(f"Állapot: **{pre['status']}**.")
        A('')
        A('| Ellenőrzés | Eredmény |')
        A('|---|---|')
        for k, v in pre['checks'].items():
            A(f'| {k} | {pf(v)} |')
        A('')
        A('| Forrás | Útvonal | SHA-256 |')
        A('|---|---|---|')
        for k, v in pre['inspected'].items():
            A(f"| {k} | `{v['path']}` | `{v['sha256']}` |")
        A('')
        pm = pre['physical_model']
        A(f"- Híd: {pm['beam_rule']}; profilérték `{pm['beam']}`.")
        A(f"- Hídellenőrzések: " + ', '.join(f'{k}: {pf(v)}' for k, v in
                                               pm['beam_checks'].items()) + '.')
        A(f"- Aktuátorhatár {pm['actuator_limits_mm']} mm, dőléshatár {pm['max_tilt_deg']}°, "
          f"munkatér X/Y {pm['workspace_mm']} mm, fúvókacsúcs világ-Z "
          f"{pm['nozzle_tip_world_z_mm']} mm.")
        A(f"- Hiányzó geometria (7): {', '.join(pm['missing_geometry'])}.")
        A(f"- {pm['klipper_note']}.")
        A(f"- Numerikus feltételek: F1 – {pre['numeric_conditions']['F1']}; F2 – "
          f"{pre['numeric_conditions']['F2']}.")
        A(f"- API: `m5.engine_for().segment(q0, q1, rule, clearance_mm, extrusion_mm=0.0)` + "
          f"`engine.evaluate(seg)` (= `evaluate_motion_5d(seg, engine=…)`); ellenőrzések: "
          + ', '.join(f'{k}: {pf(v)}' for k, v in pre['api']['api_checks'].items()) + '.')
    A('')
    # 2 model
    A('## 2. Pálya-adatmodell')
    A('')
    A('```')
    A('PathCandidate(start_q, goal_q, waypoints ≤ 12, context, identity_sha256)')
    A('  context = PathContext(kind="TRAVEL", extrusion_mm=0.0, rule="JOINT_LINEAR_5D",')
    A('                        clearance_mm=0.0 → a nyilvántartás 5 mm-es hézaga)')
    A('  candidate_id = "pc-" + sha256({start, goal, waypoints: float.hex (veszteségmentes),')
    A('                                 context, identity_sha256})[:24]')
    A('  segments = egymást követő csomópontpárok; mindegyik ugyanazt a 02.7.6B API-t hívja')
    A('identity = sha256({evolve-verzió, profil, gépazonosító, profil-SHA, geometria-')
    A('  (registry) ujjlenyomat, módszer, motor-SHA, motorbeállítások, aktuátor/munkatér/dőlés-')
    A('  határok, numerikus feltételek (tűrés, EVAL_MARGIN, F1/F2), szabály, clearance,')
    A('  relatív mérőszám, objective-hash})')
    A('```')
    A('')
    A('- Szerkezeti kemény ellenőrzés: végpontok bitre egyeznek (`float.hex`), kontextus/szabály '
      'változatlan, E = 0 és TRAVEL, ≤ 12 waypoint, egyező identitás, véges 5D csomópontok, '
      'folytonos csomópontlánc (szegmenshatárok bitazonosak).')
    A('- `model_coverage` (minden jelölt örökli): 7 hiányzó geometria + kizárt párok + ismert '
      'hiányok (hídvégtámasz/sín, valódi fejkocsi, névleges fűtőblokk, fúvóka–munkadarab '
      'kontaktus, munkadarab-ütközés nem tanúsított, időzített mozgásprofil, profiladat-határok, '
      'F1/F2); `physical_motion_permit = False`.')
    A('')
    # 3 constraints / 4 objectives
    A('## 3. Kemény elfogadás és célfüggvény')
    A('')
    A('**FEASIBLE_MODEL** ⇔ szerkezetileg érvényes ∧ minden szegmens `NO_DETECTED_VIOLATION` ∧ '
      '`GEOMETRY_OK ∧ ACTUATOR_OK ∧ MECHANICS_OK ∧ INTERPOLATION_CHECKED` ∧ a címkék '
      '`NOT_QUALIFIED` / `NOT_ESTABLISHED` ∧ a mérőszám kiszámítható. Bármely más státusz '
      '(`CLEARANCE_VIOLATION`, `INTERSECTION`, `ACTUATOR_LIMIT`, `AXIS_LIMIT`, '
      '`MECHANICAL_LIMIT`, `UNRESOLVED`, `INVALID_SEGMENT`) elutasítás, fitness nélkül.')
    A('')
    A('| Cél | Definíció | Irány | ε |')
    A('|---|---|---|---|')
    eps = {'rel_path_len_mm': 0.05, 'axis_travel_norm': 1e-3, 'turn_deg': 0.5, 'waypoints': 0.5,
           'slack_capped_mm': 1e-3, 'act_margin_capped_mm': 1e-3}
    defs = {
        'rel_path_len_mm': 'fúvókacsúcs útja az asztal (munkadarab) koordinátarendszerében: '
                           'p(u) = Rᵀ(u)(tip(u) − t(u)), (R, t) = profil-FK; 64 lépéses '
                           'poligon szegmensenként (`NOZZLE_TIP_IN_PLATE_FRAME_POLYLINE_64`)',
        'axis_travel_norm': 'Σ|ΔX|/420 + Σ|ΔY|/420 + Σ|ΔZk|/293 (mm/mm); tengelyenként mm-ben '
                            'külön riportolva',
        'turn_deg': 'a relatív pálya irányváltásainak összege a waypointokon '
                    '(geometriai simasági proxy, nem dinamikai garancia)',
        'waypoints': 'belső csomópontok száma (bonyolultság)',
        'slack_capped_mm': 'min. `certified_slack_lb_mm` a szegmenseken, 1 mm-nél levágva '
                           '(azonos certifikációs beállítás minden jelöltre)',
        'act_margin_capped_mm': 'min. Z1–Z3 távolság a 7/300 mm-es határtól, 5 mm-nél levágva',
    }
    for k in OBJ_HU:
        A(f"| `{k}` | {defs[k]} | {'min' if k not in ('slack_capped_mm', 'act_margin_capped_mm') else 'max'} | {eps[k]} |")
    A('')
    A('```')
    A('F = 1.0·L/L0 + 0.5·T/T0 + 0.1·turn/180 + 0.05·n/12 − 0.1·slack/1 − 0.05·act/5')
    A('    (L0, T0 = a validált baseline seed értékei; a run_config.json-ban rögzítve)')
    A('Elitbe kerülés (Pareto + ε, determinisztikus):')
    A('  1. c.id nincs az elitben                              (különben DUPLICATE)')
    A('  2. ∄ e ∈ elit: ∀k  e_k ≤ c_k + ε_k  (min.-alak)        (különben DOMINATED –')
    A('     semleges vagy romló jelölt is ide esik)')
    A('  3. F(c) ≤ F(best) + 0.25                             (különben DEGRADED)')
    A('  → c által szigorúan dominált tagok törlése; ha |elit| > 16: a legnagyobb F-ű')
    A('    (sosem a best) törlődik, döntetlennél a nagyobb kanonikus ID')
    A('best-so-far csak akkor cserélődik, ha F(c) < F(best) − 1e-6  → sosem romlik')
    A('```')
    A('')
    A('A célok súlya, az ε-k, a levágások és a normalizáció a futás `run_config.json` '
      'fájljában rögzítettek; eltérő objective-hash mellett a folytatás elutasított.')
    A('')
    # 5 search
    A('## 4. Keresés, operátorok, determinizmus, tárolás')
    A('')
    A('- Steady-state: generációnként 8 utód az elit generációeleji állapotából; szülő: a '
      'best (p = 0,4) vagy egyenletesen az elitből (rendezett lista).')
    A('- Operátorok (súly): perturb 3 (Gauss-lépés σ = 15 mm XY / 4 mm Z, skála 1 / 0,3 / 0,1), '
      'coord_step 2 (±0,5…10 mm egy tengelyen), z_shift 1,5 (közös Z1–Z3 eltolás = '
      'asztalmagasság dőlésváltozás nélkül), insert 1,5, delete 1, merge 0,75, shortcut 1,5, '
      'crossover 1,5 (A előtag + B utótag; az új összekötő szegmens mindig újraellenőrzött). '
      'Keresési doboz X/Y 0…420, Z 7…150 mm, kerekítés 1e-3 mm. Végpont, szabály, E = 0, '
      'profil kötött.')
    A('- Javítás: elbukott mozgató/beszúró utód → második hullámban ugyanabból a megfelelő '
      'szülőből fél lépéssel; a hibás jelölt sosem szülő.')
    A('- RNG: `PCG64(SeedSequence([seed, generáció, utódindex]))` → az állapot (seed, következő '
      'generáció); a szegmensek egy generáción belül egyszerre értékelődnek (sorosan vagy '
      'folyamatkészletben, `map` sorrendtartó), majd az utódok indexsorrendben dolgozódnak fel.')
    A('- Cache: szegmens-LRU ≤ 4096 (kulcs: q0/q1 `float.hex`, irány, szabály, clearance, E, teljes '
      'identitás, mérőszám-verzió; csak RAM), elutasítás-cache ≤ 1024 azonosító, 8 generációs '
      'lejárattal (csak id + ok + lejárat; identitásváltáskor ürül).')
    A('- Tartós: BASELINE, run_config, ≤ 16 elitpálya, best, tömör tanúsítványok, checkpoint '
      '(állapot + RNG-leíró + elutasítás-cache), összesített metrikák; JSON, atomikus írás '
      '(temp + fsync + rename + könyvtár-fsync + visszaolvasott hash). Az elkészült checkpoint '
      '(`complete = true`) a legutolsó írás. SQLite/FXCB nem kellett (a teljes futás néhány '
      '100 KB).')
    A('')
    # gate I
    A('## 5. I. kapu – API / feasibility')
    A('')
    if g1:
        A(f"**{g1['status']}**")
        A('')
        A('| Elem | Eredmény |')
        A('|---|---|')
        for k, v in g1['items'].items():
            A(f'| {k} | {pf(v)} |')
        A('')
        t = g1['detail']['targeted_regression']
        A(f"- Célzott rögzített fejű regresszió ({t['evaluations']} értékelés, "
          f"{f(t['seconds'], 1)} s): " + ', '.join(f'{k} = {v}' for k, v in t['targets'].items())
          + f"; státuszeltérés {t['status_differences']}; = 02.7.6B rekord: "
            f"{t['equals_6b_record']}; max |Δ min. tartalék| {f(t['max_abs_min_slack_diff_mm'])} mm.")
        n_pt = len(g1['detail']['pass_through'])
        A(f"- Átvétel: {n_pt} 02.7.6B lépcsőeset (X/Y/Z/szimultán, JOINT + POSE) – státusz, "
          'igazolások, flag-bitek, szegmens-ID, igazolt és megfigyelt tartalék bitazonos; '
          '`profile_mismatch` kihagyva (az adapter mindig a motor identitását bélyegzi; az '
          'idegen identitást a szerkezeti ellenőrzés utasítja el).')
        h = g1['detail']['hidden_interior']
        A(f"- `hidden_interior_clearance`: közvetlen → {h['direct']['status']} "
          f"({h['direct']['reason']}); beágyazva (emelt vég – rejtett szegmens – emelt vég) → "
          f"{h['embedded']['status']} ({h['embedded']['segment_status']}); elitbe: "
          f"{h['archive_admission']}.")
        u = g1['detail']['unresolved_missing_identity']
        A(f"- UNRESOLVED / hiányzó geometria / identitás: POSE ±180° → {u['pose_ambiguous']}; "
          f"szigorú hiányzó-geometria mód → {u['strict_missing_geometry']} (ugyanaz alapból: "
          f"{u['same_move_default_settings']}); hibás identitás → {u['wrong_identity']}; "
          f"egyik sem került elitbe.")
        x = g1['detail']['fixed_ends_e0_duplicates_bounds']
        A(f"- Kötött végek / E = 0 / határok / duplikátum: vég 1e-6 mm-rel elmozdítva → "
          f"{x['endpoint_moved_1e-6']}; E = 0,1 → {x['extrusion_0.1']}; 13 waypoint → "
          f"{x['13_waypoints']}; X = 430 → {x['x_430']}; ismételt jelölt → {x['duplicate']}.")
        A(f"- Egységtesztek (`test_evolve_path.py`): {g1['detail']['unit_tests']['ran']}, kód "
          f"{g1['detail']['unit_tests']['returncode']}.")
    A('')
    # gate II
    A('## 6. II. kapu – evolúciós működés (20 és 100 jelölt)')
    A('')
    if g2:
        A(f"**{g2['status']}**")
        A('')
        A('| Feladat | Futás | Eredmény | Megállás | Gen. | Jelölt | Szegmens | Cache-hit | '
          'F baseline → best | Elit | Friss ell. |')
        A('|---|---|---|---|---|---|---|---|---|---|---|')
        for name, d in g2['problems'].items():
            for tag, s in d['runs'].items():
                c = s['counters']
                A(f"| {name} | {tag} | {s['result']} | {s['stop_reason']} | {s['generations']} "
                  f"| {c['candidate_evaluations']} | {c['segment_evaluations']} | "
                  f"{c['cache_hits']} | {f(s['baseline_F'])} → {f(s['best_F'])} | "
                  f"{s['elite_count']} | {pf(s['verification_passed'])} |")
        A('')
        A('| Feladat | soros = párhuzamos (3 folyamat) | operátorok |')
        A('|---|---|---|')
        for name, d in g2['problems'].items():
            A(f"| {name} | {d['serial_equals_parallel']} | {', '.join(d['operators_used'])} |")
        A('')
        bad = [k for k, v in g2['items'].items() if not v]
        A(f"Ellenőrzött elemek ({len(g2['items'])}): seed-validálás, best-monotonitás, "
          f"elit ≤ 16, friss újraellenőrzés, nincs tartósan tárolt elutasított pálya, mutáció + "
          f"keresztezés + shortcut használat, kötelező fájlok – hibás: {bad or 'nincs'}.")
    A('')
    # gate III
    A('## 7. III. kapu – megbízhatóság és teljesítmény (≤ 500 jelölt)')
    A('')
    if g3:
        A(f"**{g3['status']}**")
        A('')
        A('| Elem | Eredmény |')
        A('|---|---|')
        for k, v in g3['items'].items():
            A(f'| {k} | {pf(v)} |')
        A('')
    if runs:
        A('A felhasználó kérésére („sok generáció”) minden feladat három független RNG-seeddel '
          'futott; minden futás külön a 500 jelölt / 30 perc / patience 25 kereten belül, '
          'automatikus folytatás nélkül.')
        A('')
        A('| Feladat | Seed | Eredmény | Megállás | Gen. | Jelölt | Szegmens | Fal s | Pálya/s '
          '| F baseline → best | Elit | Tárolt bájt | Friss ell. |')
        A('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
        for k, r in sorted(fr['runs'].items()):
            c = r['counters']
            A(f"| {k.split('|')[0]} | {r['seed']} | {r['result']} | {r['stop_reason']} | "
              f"{r['generations']} | {c['candidate_evaluations']} | {c['segment_evaluations']} | "
              f"{f(r['wall_s'], 1)} | {f(r['paths_per_s'], 2)} | {f(r['baseline_F'])} → "
              f"{f(r['best_F'])} | {r['elite_count']} | {r['stored_bytes_total']} | "
              f"{pf(r['verification_passed'])} |")
        A('')
        A('**Célonkénti változás (baseline seed → best), végső futások:**')
        A('')
        A('| Feladat | Seed | ' + ' | '.join(OBJ_HU[k] for k in OBJ_HU) + ' |')
        A('|---|---|' + '---|' * len(OBJ_HU))
        for k, r in sorted(fr['runs'].items()):
            cells = []
            for o in OBJ_HU:
                v = r['objective_change'][o]
                cells.append(f"{f(v['baseline'], 2)} → {f(v['best'], 2)} ({v['change']})")
            A(f"| {k.split('|')[0]} | {r['seed']} | " + ' | '.join(cells) + ' |')
        A('')
        # benchmark detail from metrics files
        A('**Teljesítmény (futásonként, metrics.json):**')
        A('')
        A('| Feladat | Seed | Szegm./s | Cache-hit arány | CPU fő/gyerek s | RSS fő/gyerek MB | '
          'Elutasítás státusz szerint |')
        A('|---|---|---|---|---|---|---|')
        for k, r in sorted(fr['runs'].items()):
            met = rj(ROOT / r['run_dir'] / 'metrics.json')
            cpu = met['cpu']
            rej = met['counters']['rejected_by_status']
            A(f"| {k.split('|')[0]} | {r['seed']} | {f(met['segment_evaluations_per_s'], 2)} | "
              f"{f(met['cache']['segment_cache_hit_rate'], 3)} | {f(cpu['cpu_self_s'], 1)} / "
              f"{f(cpu['cpu_children_s'], 1)} | {cpu['rss_peak_self_mb']} / "
              f"{cpu['rss_peak_children_mb']} | "
              + ', '.join(f'{a}: {b}' for a, b in sorted(rej.items())) + ' |')
        A('')
        A('**Best-so-far idősor (F, generációnként; minden 5. generáció):**')
        A('')
        for k, r in sorted(fr['runs'].items()):
            ser = r['best_series']
            pts = [f'{i}:{ser[i]:.4f}' for i in range(0, len(ser), 5)]
            if (len(ser) - 1) % 5:
                pts.append(f'{len(ser) - 1}:{ser[-1]:.4f}')
            A(f"- {k.split('|')[0]} s{r['seed']}: " + ' '.join(pts))
        A('')
        best_runs = {}
        for k, r in fr['runs'].items():
            p = k.split('|')[0]
            if p not in best_runs or r['best_F'] < best_runs[p][1]['best_F']:
                best_runs[p] = (k, r)
        A('**Legjobb végleges pályák (feladatonként a legkisebb F):**')
        A('')
        for p, (k, r) in sorted(best_runs.items()):
            bp = rj(ROOT / r['run_dir'] / 'best_path.json')
            c = bp['candidate']
            A(f"- {p} (seed {r['seed']}, `{c['candidate_id']}`, F {f(r['best_F'])}, "
              f"futás `{r['run_dir']}`):")
            A('')
            A('```')
            A(f"start {c['start_q']}")
            for w in c['waypoints']:
                A(f"  wp  {[round(v, 3) for v in w]}")
            A(f"goal  {c['goal_q']}")
            A('```')
            A('')
    if it:
        A(f"**Megszakítás / folytatás: {it['status']}** – SIGINT a(z) "
          f"{it['interrupted']['signal_at_generation']}. generációnál → kód "
          f"{it['interrupted']['exit_code']}, checkpoint `{it['interrupted']['checkpoint_status']}`"
          f" (complete = {it['interrupted']['checkpoint_complete']}); idegen gépazonosító → kód "
          f"{it['exit_codes']['foreign']}; módosított cél-súly → {it['exit_codes']['objective']}; "
          f"POSE szabály → {it['exit_codes']['rule']} (mindhárom elutasítva, a checkpoint "
          f"érintetlen: {it['items']['refusals_left_checkpoint_untouched']}); folytatás → kód "
          f"{it['exit_codes']['resume']}; a folytatott futás elitje, legjobbja és F-idősora "
          f"azonos a megszakítás nélkülivel: {it['items']['resumed_equals_uninterrupted']}. "
          f"{it['note']}.")
        A('')
    if full:
        A('**Teljes projektregresszió** (`scripts/run_tests.py` csomagonként, kilépési kóddal):')
        A('')
        A('| Csomag | Kód | Futás |')
        A('|---|---|---|')
        for k, v in full['suites'].items():
            A(f"| {k} | {v['exit_code']} | {v['ran']} |")
        A('')
        A(f"Forrásfa a futás alatt változatlan: {full['source_unchanged_during_tests']}; "
          f"könyvtár `{full['directory']}`. A `learning` csomag a 20 új EVOLVE-02A teszttel "
          'bővült; a többi csomag tesztszáma a 02.7.6B-hez képest változatlan.')
        A('')
    if ver:
        A('**Változatlansági ellenőrzés (VERIFY):** ' + ', '.join(
            f'{k}: {pf(v)}' for k, v in ver['checks'].items()) +
          f". Megváltozott egyéb forrás: {ver['changed_sources'] or 'nincs'}.")
        A('')
    # limits
    A('## 8. Korlátok és nyitott tételek')
    A('')
    A('- A relatív pályahossz poligon-közelítés (64 lépés/szegmens; alsó közelítés), '
      'rangsoroláshoz egységes szabállyal; nem tanúsított mennyiség.')
    A('- Az irányváltás- és tengelyút-célok geometriai simasági/bonyolultsági proxyk; '
      'sebesség, gyorsulás, rántás, lépésvesztés, szinkronizáció nincs igazolva.')
    A('- A `slack_capped_mm` a 02.7.6B adaptív alsó korlátja; azonos beállításokkal mért, 1 mm-nél '
      'levágott, kis súlyú cél – a numerikus bizonyítási szorosság nem kap korlátlan jutalmat.')
    A('- A szegmens-cache RAM-ban él, ezért folytatás után a `cache_hits` / '
      '`segment_evaluations` számláló eltérhet; a keresés eredménye nem.')
    A('- A falióra-korlát természeténél fogva nem determinisztikus megállási ok; a determinizmus-'
      'próbák jelöltkerettel állnak meg.')
    A('- Hiányzó gépalkatrészek (vázoszlopok, 3 Z-kocsi, 3 teleszkóp), a valódi fejkocsi, a híd '
      'végtámaszai, a munkadarab geometriája: nincs modellezve / nincs tanúsítva.')
    A('- `POSE_LINEAR_5D` kampány nem futott (csak az elutasítási teszt); a két szabály '
      'eredményei nem hasonlíthatók azonosként.')
    A('')
    A('## 9. Folytatásra kész API')
    A('')
    A('```python')
    A('from core.learning import evolve_path as ep')
    A('from core.machine import motion_5d as m5')
    A('eng = m5.engine_for()                                  # egy motor / folyamat')
    A("prob = ep.PathProblem('név', start_q, goal_q, seeds=(wp_lista, ...))   # E = 0 TRAVEL")
    A("cfg = ep.default_run_config('név', seed=…, candidate_budget=≤500)")
    A('opt = ep.Optimizer(eng, prob, cfg, ep.PoolEvaluator(eng, 3))  # vagy SerialEvaluator')
    A('recs, feas = opt.baseline()                            # seedek + közvetlen mozgás ellenőrzése')
    A("cfg['objective']['normalisation'] = ep.baseline_normalisation(feas, prob.max_waypoints)[2]")
    A('opt.start(feas)                                        # NO_FEASIBLE_SEED, ha üres')
    A('while opt.stop_check(wall_s, stop_flag) is None and opt.step(): ...')
    A('opt.state() / opt.load_state(st) / opt.compatible(st)  # checkpoint')
    A('```')
    A('')
    A('Headless: `python3 scripts/evolve_02a.py run --problem P1_hidden_interior --budget 100 '
      '--processes 3 [--resume]`; kapuk: `preflight`, `gate1`, `gate2`, `interrupt`, `final`, '
      '`tests`, `gate3`, `report`.')
    A('')
    A('## 10. Fájlok')
    A('')
    A('Új: `versions/v2.0.11/source/core/learning/evolve_path.py`, '
      '`versions/v2.0.11/source/core/learning/evolve_operators.py`, '
      '`versions/v2.0.11/source/core/learning/test_evolve_path.py`, `scripts/evolve_02a.py`, '
      '`scripts/evolve_02a_report.py`. Más forrásfájl nem változott.')
    A('')
    A(f"Kimenet: `{rel(out_base)}/` – `PREFLIGHT.json`, `gates/` (gate1, gate2, interrupt, "
      'final_runs, full_regression, VERIFY, gate3), futásonként `<run_id>/` a kötelező '
      'fájlokkal (BASELINE, run_config, elite_paths, best_path, progress_summary, metrics, '
      'checkpoint, verification, EVOLVE-02A_REPORT.md).')
    A('')
    A('**A munka itt megáll.** EVOLVE-02B és PATH-POST-01 nem indult; Git-commit nem készült.')
    A('')
    text = '\n'.join(L)
    (out_base / 'EVOLVE-02A_REPORT.md').write_text(text, encoding='utf-8')
    (ROOT / 'EVOLVE-02A_REPORT.md').write_text(text, encoding='utf-8')
    print('report:', rel(out_base / 'EVOLVE-02A_REPORT.md'), '+ EVOLVE-02A_REPORT.md')
    return 0
