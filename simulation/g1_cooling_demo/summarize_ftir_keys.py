"""Bind separately verified hardware key operations without acquisition credit."""
import argparse
import json
from pathlib import Path
import shutil

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('output',type=Path);p.add_argument('runs',type=Path,nargs=3)
    a=p.parse_args();rows=[]
    for folder in map(Path.resolve,a.runs):
        documents={n:json.loads((folder/n).read_text()) for n in [
            'contract.json','result.json','physical_press_review.json','controller_replay.json','source_limit_review.json']}
        c,r,physical,controller,limits=[documents[n] for n in documents]
        assert r['failure'] is None and r['contract_sha256']==sha(folder/'contract.json')
        assert physical['passed'] and controller['passed'] and limits['passed']
        assert sha(folder/'world.xml')==c['model_sha256']==physical['model_sha256']==limits['world_sha256']
        assert sha(folder/'trace.npz')==r['trace_sha256']==physical['trace_sha256']==limits['trace_sha256']
        assert controller['source_result_sha256']==sha(folder/'result.json')
        assert physical['verifier_sha256']==sha(folder/'verify_dex3_ftir_press.py')
        assert len(c.get('intended_key_sequence',[c['target_key_label']]))==1
        rows.append(dict(run=str(folder.relative_to(Path(__file__).resolve().parent)),
            key=c['target_key_label'],duration_s=r['simulated_seconds'],
            physical_checks=len(physical['checks']),controller_packets=controller['responses_compared'],
            camera_frames=controller['camera_frames_replayed'],motor_limits=len(limits['rows']),
            maximum_key_travel_m=physical['maximum_key_travel_m'],
            longest_pressed_with_pad_contact_s=physical['longest_pressed_with_pad_contact_s'],
            actor_source_sha256=c['source_sha256']['dex3_ftir_actor.py'],
            planned_waist_joints=c.get('planned_waist_joints',False),
            world_sha256=c['model_sha256'],trace_sha256=r['trace_sha256'],
            evidence_sha256={n:sha(folder/n) for n in documents}))
    assert {r['key'] for r in rows}=={'SAMPLE','BACKGROUND','OK / ENTER'}
    assert len({r['world_sha256'] for r in rows})==1
    out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    shutil.copyfile(__file__,out/Path(__file__).name)
    report=dict(scope=__doc__,passed=True,independently_verified_keys=3,independent_component_starts=3,
        same_physical_world=True,rows=rows,
        actuator_only=True,authored_stationary_start=True,navigation_credited=False,
        prepared_instrument_qualified=False,continuous_background_sample_acquisition_qualified=False,
        complete_demo_successes=0,whole_paper_branches_qualified=0,
        source_sha256=sha(out/Path(__file__).name))
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
