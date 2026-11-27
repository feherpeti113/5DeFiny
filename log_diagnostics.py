"""Classify calibration samples from runtime JSONL logs into diagnostic states.

Read-only: writes only the CSV and JSON outputs requested on the command line.
Statuses follow the TASK-02 vocabulary. A sample is CLEAR only when the log
proves it: a solved pose, a collision check that ran, and no orientation error.
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

ORIENTATION_TOLERANCE_DEG = 1e-3
LIMIT_MARKERS = ('határon', 'kívül esik')


def classify(event):
    error = event.get('error')
    if error and any(marker in str(error) for marker in LIMIT_MARKERS):
        return 'LIMIT_VIOLATION', str(error)
    if error:
        return 'UNVERIFIED', str(error)
    orientation_error = event.get('orientation_error_deg')
    if orientation_error is not None and orientation_error > ORIENTATION_TOLERANCE_DEG:
        return 'UNVERIFIED', f'orientation mismatch {orientation_error:.3f} deg'
    collision = event.get('collision')
    if collision is None:
        # No recorded collision result (older logs, or the check did not run).
        return 'UNVERIFIED', 'no collision check recorded in log'
    return ('COLLISION' if collision else 'CLEAR'), ''


def analyse(path):
    samples = []
    with open(path, encoding='utf-8') as handle:
        for number, line in enumerate(handle, 1):
            if '"calibration_sample"' not in line:
                continue
            event = json.loads(line)
            status, reason = classify(event)
            key = (tuple(event.get('local_position', ())),
                   event.get('requested_tilt'), event.get('requested_azimuth'))
            samples.append({
                'log': Path(path).name, 'line': number, 'index': event.get('index'),
                'config_id': f"{Path(path).stem}:{event.get('index')}",
                'x': event.get('local_position', [None] * 3)[0],
                'y': event.get('local_position', [None] * 3)[1],
                'tilt_deg': event.get('requested_tilt'),
                'azimuth_deg': event.get('requested_azimuth'),
                'status': status, 'reason': reason, 'duplicate_key': str(key),
            })
    seen = Counter(s['duplicate_key'] for s in samples)
    for sample in samples:
        sample['repeat_count'] = seen[sample['duplicate_key']]
    return samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('logs', nargs='+', type=Path)
    parser.add_argument('--csv', required=True, type=Path)
    parser.add_argument('--json', required=True, type=Path)
    args = parser.parse_args()
    rows, per_log = [], {}
    for log in args.logs:
        found = analyse(log)
        rows.extend(found)
        per_log[log.name] = dict(Counter(s['status'] for s in found), total=len(found))
    fields = list(rows[0].keys()) if rows else []
    with args.csv.open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    summary = {'per_log': per_log,
               'total_status': dict(Counter(r['status'] for r in rows)),
               'repeated_configurations': sum(1 for r in rows if r['repeat_count'] > 1),
               'distinct_configurations': len({r['duplicate_key'] for r in rows})}
    args.json.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(summary, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()
