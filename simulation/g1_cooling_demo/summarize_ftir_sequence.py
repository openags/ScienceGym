"""Bind a continuous hardware-key exercise, with no preparation/acquisition credit."""
import argparse
import json
from pathlib import Path
import shutil
from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--physical-review',default='physical_press_review_v2.json')
    a=p.parse_args();run,out=a.run.resolve(),a.output.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'result.json').read_text())
    physical=json.loads((run/a.physical_review).read_text())
    controller=json.loads((run/'controller_replay.json').read_text())
    limits=json.loads((run/'source_limit_review.json').read_text())
    video=json.loads((run/'press_video.json').read_text())
    assert r['contract_sha256']==sha(run/'contract.json') and r['failure'] is None
    assert physical['passed'] and controller['passed'] and limits['passed']
    assert c['model_sha256']==physical['model_sha256']==limits['world_sha256']==sha(run/'world.xml')
    assert r['trace_sha256']==physical['trace_sha256']==limits['trace_sha256']==video['trace_sha256']==sha(run/'trace.npz')
    assert controller['source_result_sha256']==video['result_sha256']==sha(run/'result.json')
    assert c['plant_initializations']==1 and c['plant_resets_after_initialization']==0
    assert [e['key_index'] for e in physical['native_switch_activations']]==c['intended_key_sequence']
    assert len(c['intended_key_sequence'])>1
    assert physical['verifier_sha256']==sha(run/(Path(a.physical_review).stem+'.verifier.py'))
    assert physical['switch_audit_sha256']==sha(run/(Path(a.physical_review).stem+'.switch_audit.py'))
    assert video['video_sha256']==sha(run/'press.mp4') and video['physics_interpolation'] is False
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    files=['contract.json','result.json',a.physical_review,'controller_replay.json','source_limit_review.json','press_video.json']
    report=dict(scope=__doc__,passed=True,simulated_seconds=r['simulated_seconds'],
        plant_initializations=1,plant_resets_after_initialization=0,key_sequence=c['intended_key_sequence'],
        native_switch_activations=physical['native_switch_activations'],physical_checks=len(physical['checks']),
        isolated_responses=controller['responses_compared'],camera_frames=controller['camera_frames_replayed'],
        official_motors_checked=len(limits['rows']),video_duration_s=video['duration_s'],
        run=str(run.relative_to(Path(__file__).resolve().parent)),
        evidence_sha256={name:sha(run/name) for name in files},
        world_sha256=c['model_sha256'],trace_sha256=r['trace_sha256'],source_sha256=sha(out/Path(__file__).name),
        authored_station_start=True,navigation_credited=False,prepared_instrument_qualified=False,
        acquisition_qualified=False,complete_demo_successes=0,
        interval_audit_correction='Activation uses the existing 50 um release hysteresis: a dip below the press threshold alone does not re-arm a key. The original interval-count verdict remains preserved.')
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
