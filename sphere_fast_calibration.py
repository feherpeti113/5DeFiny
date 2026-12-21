#!/usr/bin/env python3
"""FiveAxis STL sphere surface calibration without GUI or motion.

Samples actual triangles of modellsphere.stl (not arbitrary workspace points).
Collision classification is a static approximate machine-pose test + a vertical
nozzle-tip/STL projection; it is NOT a certified swept tool-body collision test.

TASK-02.4: the machine and collision world come from the selected machine
profile (``--profile`` / ``FIVEAXIS_MACHINE_PROFILE``, default ``config-v1.2``).
Non-legacy profiles write to ``headless_results/sphere_fast_<profile>``.
"""
import argparse
from bisect import bisect_left
from collections import Counter
import csv
import json
import math
from pathlib import Path
import sys
import time

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parent
# Read (as text) by the GUI before it enables the sphere button: this runner
# accepts --profile / a MachineProfile / a machine object (TASK-02.4.2).
SPHERE_CAPABILITIES = ('machine_profile', 'machine_object', 'profile_report', 'nozzle_z_marking')
sys.path.insert(0, str(ROOT))
from fiveaxis_headless import (STLHeightIndex, calculate, ProfileBackend, LEGACY_PROFILE,
                               discover_project, halton, add_stl_check,
                               machine_geometry, backend_version)


# GEOMETRY-CLOSEOUT-01: the models live in stl/; a root-level file is the legacy place.
DEFAULT_STL = next((p for p in (ROOT/'stl'/'modellsphere.stl', ROOT/'modellsphere.stl')
                    if p.is_file()), ROOT/'stl'/'modellsphere.stl')


def sphere_points(path, offset, count, gap):
    mesh = trimesh.load(str(path), force='mesh', process=False)
    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.faces) == 0:
        raise ValueError('A modellsphere.stl nem használható háromszögháló.')
    vertices = np.asarray(mesh.vertices, dtype=float).copy()
    vertices[:, 2] -= vertices[:, 2].min()  # same bed normalization as STL index
    vertices += np.asarray(offset, dtype=float)
    triangles = vertices[mesh.faces]
    e1, e2 = triangles[:, 1]-triangles[:, 0], triangles[:, 2]-triangles[:, 0]
    crosses = np.cross(e1, e2)
    areas = 0.5*np.linalg.norm(crosses, axis=1)
    good = np.isfinite(areas) & (areas > 1e-12)
    if not good.any():
        raise ValueError('Az STL háromszögei degeneráltak')
    ids = np.flatnonzero(good)
    cumulative = np.cumsum(areas[ids]); total = float(cumulative[-1])
    center = (vertices.min(axis=0)+vertices.max(axis=0))/2
    for i in range(count):
        idx = int(ids[min(bisect_left(cumulative, halton(i+1, 2)*total), len(ids)-1)])
        a, b = halton(i+1, 3), halton(i+1, 5)
        ra = math.sqrt(a)
        bary = (1-ra, ra*(1-b), ra*b)
        point = sum(bary[j]*triangles[idx, j] for j in range(3))
        normal = crosses[idx]/(2*areas[idx])
        # Ensure normals face away from the center even if STL windings are reversed.
        if np.dot(normal, point-center) < 0:
            normal = -normal
        tip = point + gap*normal
        yield i, point, tip, normal


def run_sphere_calibration(stl=DEFAULT_STL, *, profile=None, machine=None,
                           world=None, project=ROOT, out=None, points=2000, clearance=0.5,
                           offset=(0.0, 0.0, 0.0), collision='pose', virtual_z=False,
                           progress=200, verbose=True):
    """Sphere surface calibration on an explicit machine profile or machine object.

    ``profile``: a profile name (``None`` → $FIVEAXIS_MACHINE_PROFILE → config-v1.2,
    the shared selection rule) or a loaded ``MachineProfile``. ``machine`` (and
    ``world``): a loaded machine object; it is copied, never moved. Every
    computed point is checked against the machine's actuator limits; points
    that cannot be reached are marked (status), never adjusted silently.
    Returns the summary dict (also written as JSON next to the CSV).
    """
    if points < 1 or points > 500000 or not 0 <= clearance <= 100:
        raise ValueError('Pontszám 1..500000, ráhagyás 0..100 mm')
    if not all(math.isfinite(x) for x in [*offset, clearance]):
        raise ValueError('Véges paraméterek szükségesek')
    if collision not in ('pose', 'none'):
        raise ValueError(f'Ismeretlen ütközési mód: {collision}')
    stl = Path(stl).expanduser().resolve()
    if not stl.is_file():
        raise FileNotFoundError(f'STL nem található: {stl}')
    project = discover_project(project)
    if profile is None or isinstance(profile, str):
        if machine is None:
            backend = ProfileBackend(project, profile)
        else:
            backend = ProfileBackend(project, profile, machine=machine, world=world)
    else:
        backend = ProfileBackend(project, profile=profile, machine=machine, world=world)
    if collision == 'pose' and backend.world is None:
        raise RuntimeError('CollisionWorld nem áll rendelkezésre')
    machine = backend.new_machine(); world = backend.world if collision == 'pose' else None
    index = STLHeightIndex(stl, tuple(offset))
    if out is None:
        folder = 'sphere_fast' if backend.name == LEGACY_PROFILE else f'sphere_fast_{backend.name}'
        out = ROOT/'headless_results'/folder
    out = Path(out).expanduser().resolve(); out.mkdir(parents=True, exist_ok=True)
    if verbose:
        print(f'Gépprofil: {backend.name} | Z {list(machine.bed.actuator_limits)} mm', flush=True)
    columns=['index','x_mm','y_mm','z_mm','tip_x_mm','tip_y_mm','tip_z_mm',
             'surface_nx','surface_ny','surface_nz','requested_tilt_deg','requested_azimuth_deg',
             'status','kinematic_ok','collision_checked','pose_collision','stl_checked',
             'stl_tip_collision','collision','collision_kinds','minimum_distance_mm',
             'position_error_mm','orientation_error_deg','z1_mm','z2_mm','z3_mm',
             'stl_tip_local_z_mm','stl_surface_min_z_mm','stl_surface_max_z_mm','error','stl_error']
    counts=Counter();start=time.perf_counter()
    pose_collision_kinds = Counter()
    pose_checked_points = 0
    csvpath=out/'sphere_calibration_points.csv'
    with csvpath.open('w',encoding='utf-8',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns,extrasaction='ignore');writer.writeheader()
        for i, surface, tip, normal in sphere_points(stl,offset,points,clearance):
            # Physical lower-hemisphere faces are not magically accessible: track
            # requested surface normal and reject orientations above bed tilt.
            normal_angle=math.degrees(math.acos(max(-1., min(1.,float(normal[2])))))
            upward=normal if normal[2]>=0 else -normal
            tilt=math.degrees(math.acos(max(-1., min(1.,float(upward[2])))))
            az=(math.degrees(math.atan2(float(upward[1]),float(upward[0])))+360)%360
            row={'index':i, 'x_mm':float(surface[0]),'y_mm':float(surface[1]),'z_mm':float(surface[2]),
                 'tip_x_mm':float(tip[0]),'tip_y_mm':float(tip[1]),'tip_z_mm':float(tip[2]),
                 'surface_nx':float(normal[0]),'surface_ny':float(normal[1]),'surface_nz':float(normal[2]),
                 'requested_tilt_deg':tilt,'requested_azimuth_deg':az,
                 'kinematic_ok':False,'collision_checked':False,'stl_checked':False,
                 'status':'UNKNOWN','collision':'','error':'','stl_error':''}
            if normal_angle > 90.0 + 1e-8:
                row.update(status='SURFACE_INACCESSIBLE',error='Alsó félgömb: felülről a fúvóka nem érheti el a kifelé mutató felületnormált')
            elif tilt > float(machine.bed.max_tilt)+1e-7:
                row.update(status='TILT_OUT_OF_LIMITS',error='A felületnormál dőlése meghaladja az asztal határértékét')
            else:
                params=(float(tip[0]),float(tip[1]),float(tip[2]),tilt,az)
                result=calculate(machine,world,params,virtual_z,collision,np)
                row.update(result)
                if result['collision_checked']:
                    pose_checked_points += 1
                if result['pose_collision']:
                    pose_collision_kinds.update(result['collision_kinds'].split('; '))
                if row['kinematic_ok']:
                    add_stl_check(row,machine,index,clearance)
            counts[row['status']]+=1
            if row.get('kinematic_ok'):counts['KINEMATIC_OK_TOTAL']+=1
            if row.get('pose_collision') is True:counts['POSE_COLLISIONS_TOTAL']+=1
            if row.get('stl_tip_collision') is True:counts['STL_TIP_COLLISIONS_TOTAL']+=1
            if row.get('stl_checked'):counts['STL_CHECKED_TOTAL']+=1
            writer.writerow(row)
            if progress and (i+1)%progress==0:
                print(f'[Gömb] {i+1}/{points} | {time.perf_counter()-start:.1f} s',flush=True)
    seconds=time.perf_counter()-start
    # EXFIX-01: the backend that actually ran (was a fixed '2.0.11' label).
    summary={'version':backend_version(project) or 'ismeretlen','model':str(stl),'triangles':index.faces,
             'normalized_local_bounds_mm':index.bounds,'stl_offset_mm':offset,
             'clearance_mm':clearance,'points':points,'collision_mode':collision,
             'virtual_z_enabled': virtual_z,
             'pose_checked_points': pose_checked_points,
             'pose_collision_kinds': dict(sorted(pose_collision_kinds.items())),
             **machine_geometry(machine),
             'machine_profile': backend.metadata(machine),
             'elapsed_seconds':round(seconds,3),'points_per_second':round(points/max(seconds,1e-9),2),
             'counts':dict(counts),'csv':str(csvpath),
             'limitations':['A gépmodell és a statikus ütközések közelítőek.',
                'Az STL ellenőrzése függőleges fúvókacsúcs-vetület, nem teljes fejgeometria.',
                'A felülethez közeli szándékos kontaktust a választott ráhagyás befolyásolja.',
                'Nincs mozgáspálya- vagy nyomtatási szimuláció. A rossz pontok megmaradnak a CSV-ben.',
                'A modellen kívüli geometriák (fejtest, sínek, támasz) még nincsenek teljes körűen ellenőrizve.']}
    path=out/'sphere_calibration_summary.json';path.write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf-8')
    if verbose:
        print('KÉSZ |',points,'pont |',round(seconds,2),'s | eredmények:',path,flush=True)
        print('Állapotok:',dict(counts),flush=True)
    return summary



def main(argv=None):
    p = argparse.ArgumentParser(description='FiveAxis STL-felület numerikus gyorskalibráció')
    p.add_argument('--stl', type=Path, default=DEFAULT_STL)
    p.add_argument('--project', type=Path, default=ROOT)
    p.add_argument('--out', type=Path, default=None,
                   help='Kimeneti mappa (alap: headless_results/sphere_fast; nem legacy '
                        'profilnál headless_results/sphere_fast_<profil>)')
    p.add_argument('--profile', default=None,
                   help='Gépprofil (sorrend: --profile → $FIVEAXIS_MACHINE_PROFILE → '
                        'config-v1.2; a legacy csak kifejezett választással)')
    p.add_argument('--points', type=int, default=2000)
    p.add_argument('--clearance', type=float, default=0.5)
    p.add_argument('--offset', type=float, nargs=3, default=(0.0, 0.0, 0.0),
                   help='STL eltolása a tárgyasztal lokális rendszerében [mm]')
    p.add_argument('--collision', choices=['pose','none'], default='pose')
    p.add_argument('--virtual-z', action='store_true',
                   help='A fúvóka Z-jének virtuális állítása az aktuátorhatárokon')
    p.add_argument('--progress', type=int, default=200)
    args=p.parse_args(argv)
    if args.points < 1 or args.points > 500000 or not 0 <= args.clearance <= 100:
        p.error('Pontszám 1..500000, ráhagyás 0..100 mm')
    if not all(math.isfinite(x) for x in [*args.offset,args.clearance]):
        p.error('Véges paraméterek szükségesek')
    run_sphere_calibration(args.stl, profile=args.profile, project=args.project, out=args.out,
                           points=args.points, clearance=args.clearance, offset=args.offset,
                           collision=args.collision, virtual_z=args.virtual_z,
                           progress=args.progress)
    return 0

if __name__=='__main__':
    try: sys.exit(main())
    except Exception as exc:
        print(f'HIBA: {type(exc).__name__}: {exc}',file=sys.stderr,flush=True)
        sys.exit(1)
