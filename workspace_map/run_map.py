"""Run the full spiral map twice: with and without the legacy frame posts."""
import csv, json, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
sys.path.insert(0, str(ROOT / 'versions' / f'v{VERSION}' / 'source'))
from core.machine import CollisionWorld
from core.machine.workspace_map import MapConfig, sweep

FIELDS = ['x', 'y', 'tilt', 'azimuth', 'status', 'error', 'min_distance_mm', 'z1', 'z2', 'z3']
variants = {'with_frame_posts': CollisionWorld(),
            'no_frame_posts': CollisionWorld(machine_structure_bounds=())}
out_dir = ROOT / 'workspace_map'
for name, world in variants.items():
    counts, started = {}, time.time()
    path = out_dir / f'map_{name}.csv'
    with path.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for row in sweep(MapConfig(), world=world):
            writer.writerow(row)
            counts[row['status']] = counts.get(row['status'], 0) + 1
    summary = {'variant': name, 'counts': counts,
               'seconds': round(time.time() - started, 1), 'csv': str(path)}
    (out_dir / f'map_{name}_summary.json').write_text(json.dumps(summary, indent=1), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False), flush=True)
