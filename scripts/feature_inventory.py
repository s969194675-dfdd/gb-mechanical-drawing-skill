"""Read-only STEP triage. Keep qualified and partial results distinct."""
from pathlib import Path
import json,argparse
import turned_step
from step_views import sha
from bore_probe import inventory


def analyze(path):
    sig=sha(path)
    result=dict(file=path.name,sha256=sig)
    try:
        result['axis']=turned_step.analyze(path)
    except (ValueError,RuntimeError):
        try:result['axis']=turned_step.hex_envelope(path)
        except (ValueError,RuntimeError):result['axis']=None
    try:result.update(inventory(path))
    except (ValueError,RuntimeError) as e:
        result.update(bores=[],review=[dict(reason=str(e))])
    if sha(path)!=sig:raise RuntimeError('changed source')
    return result


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source',type=Path)
    args=ap.parse_args()
    p=args.source
    paths=sorted(f for f in p.rglob('*') if f.suffix.lower() in ['.step','.stp']) if p.is_dir() else [p]
    if not paths:raise ValueError('empty source')
    print(json.dumps([analyze(f) for f in paths],ensure_ascii=False,allow_nan=False,indent=2))
