"""Compare GUI-format sequence exports with the three ADAPT-01.5 reference runs."""
import csv, io, json, zipfile, hashlib, sys
from pathlib import Path

def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()

def extract(path):
    with zipfile.ZipFile(path) as z:
        def read(name):
            key, = [k for k in z.namelist() if k.split('/')[-1] == name and not k.startswith('__MACOSX')]
            return z.read(key)
        s=json.loads(read('LAYER_SEQUENCE.json'))
        v=json.loads(read('LAYER_VALIDATION.json'))
        rows=list(csv.DictReader(io.StringIO(read('LAYER_METRICS.csv').decode('utf-8-sig'))))
    if not s['complete'] or s['cancelled'] or not len(rows)==len(v['layers'])==len(s['layer_records'])==s['layer_count']:
        raise ValueError('Incomplete run')
    key=digest([s['mesh_sha256'],s['params'],rows[0]['machine_fingerprint']])
    hashes=[]
    for a,b,c in zip(s['layer_records'],v['layers'],rows):
        if not all(a[k]==b[k]==c[k] for k in ('layer_id','geometric_status','slice_status')):
            raise ValueError(a['layer_id'])
        hashes.append(digest([a[k] for k in ('plane_origin','plane_normal','geometric_status','warning_flags','contours')]))
    print(path,s['sequence_id'][:14],s['layers'],s['pairs'],s['layer_distance_mm'],s['layer_records'][0]['azimuth_deg'])
    return key,dict(hashes=hashes,pairs=s['pairs'],violations=s['nonadjacent_violations'],layers=s['layers'])

if __name__=='__main__':
    ref=json.loads(Path(__file__).with_name('baseline.json').read_text())
    seen=set()
    for path in sys.argv[1:]:
        k,r=extract(path)
        if k not in ref: sys.exit('Unknown input/profile')
        expected=ref[k]
        if r!=expected:
            print('Different layers (1-based)',[i for i,(a,b) in enumerate(zip(r['hashes'],expected['hashes']),1) if a!=b][:30])
            sys.exit('Geometry, status, count or pair summary differs. Inspect raw data.')
        seen.add(k)
    if seen!=set(ref): sys.exit('Supply all three matching exports')
    print('PASS: three serialized GUI geometry baselines')
