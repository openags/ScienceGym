"""Bind an independently checked pen component to its clean recorded videos.

Publishing here makes a local review-page entry available. It never marks a
component as a complete experiment or uploads it to an external service.
"""
import argparse
import json
from pathlib import Path
import subprocess

from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['run','replay','video','output']:parser.add_argument(name,type=Path)
    parser.add_argument('--button',action='store_true')
    parser.add_argument('--suction-cycle',action='store_true')
    a=parser.parse_args();run,replay,video,out=[getattr(a,n).resolve() for n in ['run','replay','video','output']]
    r=json.loads((run/'review.json').read_text());v=json.loads((replay/'review.json').read_text())
    receipt=json.loads((video/'render_receipt.json').read_text())
    runtime_key='passed_development_suction_cycle' if a.suction_cycle else 'passed_development_button' if a.button else 'passed_development_component'
    independent_key='passed_independent_suction_cycle' if a.suction_cycle else 'passed_independent_button' if a.button else 'passed_independent_full_body_probe'
    checks=dict(runtime_passed=r.get(runtime_key) is True,
        independent_passed=v.get(independent_key) is True,
        all_independent_checks=all(x is True for x in v['checks'].values()),
        source_review_bound=receipt['source_review_sha256']==v['source_review_sha256']==sha(run/'review.json'),
        independent_review_bound=receipt['independent_review_sha256']==sha(replay/'review.json'),
        source_world_bound=receipt['world_sha256']==v['source_world_sha256']==r['world_sha256']==sha(run/'world.xml'),
        source_trace_bound=receipt['trace_sha256']==v['source_trace_sha256']==r['trace_sha256']==sha(run/'trace.npz'),
        no_physics_interpolation=receipt['physics_interpolation'] is False,
        clean_frames=receipt['overlays'] is False and receipt['preview_only'] is False)
    files={}
    for name in ['overview','contact']:
        path=video/(name+'.mp4')
        info=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
            '-show_entries','stream=width,height,nb_frames,duration','-of','json',str(path)]))['streams'][0]
        indices=receipt['frame_to_trace_index'][name]
        checks[name+'_hash']=sha(path)==receipt['outputs'][name+'.mp4']
        checks[name+'_timing']=abs(float(info['duration'])-r['simulated_seconds'])<1./receipt['fps'] and int(info['nb_frames'])==len(indices)
        checks[name+'_ordered_states']=all(y>x for x,y in zip(indices,indices[1:]))
        files[name]=dict(sha256=sha(path),duration_s=float(info['duration']),frames=int(info['nb_frames']),resolution=[info['width'],info['height']])
    result=dict(passed=all(checks.values()),checks=checks,files=files,
        render_receipt_sha256=sha(video/'render_receipt.json'),qualified_complete_experiment=False)
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'delivery_check.json').write_text(json.dumps(result,indent=2)+'\n')
    pipeline=dict(status='verified_and_rendered' if result['passed'] else 'delivery_failed',run=str(run),
        independent_review_sha256=sha(replay/'review.json'),render_receipt_sha256=sha(video/'render_receipt.json'),
        delivery_check_sha256=sha(out/'delivery_check.json'),qualified_complete_experiment=False)
    (out/'pipeline.json').write_text(json.dumps(pipeline,indent=2)+'\n');print(json.dumps(result))
    raise SystemExit(0 if result['passed'] else 1)


if __name__=='__main__':main()
