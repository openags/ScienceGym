"""Bind an existing independent physics replay to byte-identical new run output.

This does not execute another simulation. A fresh controller run must produce
the exact same world, initial state, motor commands, saved states and phase log.
Changing any physical byte or acceptance condition requires a new native replay.
"""
import argparse
import json
from pathlib import Path
import shutil

import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['prior_run','prior_replay','new_run','output']:p.add_argument(n,type=Path)
    a=p.parse_args();prior,replay,new,out=[getattr(a,n).resolve() for n in ['prior_run','prior_replay','new_run','output']]
    oldc=json.loads((prior/'contract.json').read_text());newc=json.loads((new/'contract.json').read_text())
    oldr=json.loads((prior/'review.json').read_text());newr=json.loads((new/'review.json').read_text())
    verified=json.loads((replay/'review.json').read_text())
    assert verified['passed_independent_open_close_probe']
    assert verified['source_review_sha256']==sha(prior/'review.json')
    assert verified['source_contract_sha256']==sha(prior/'contract.json')==oldr['contract_sha256']
    assert verified['source_world_sha256']==sha(prior/'world.xml')==oldc['world_sha256']
    assert verified['source_trace_sha256']==sha(prior/'trace.npz')==oldr['trace_sha256']
    assert sha(replay/'verify_measurement_cover_push.py')==verified['verifier_sha256']
    assert sha(replay/'loads.npz')==verified['loads_sha256']
    assert newr['passed_development_diagnostic'] and newr['contract_sha256']==sha(new/'contract.json')
    for name,digest in newc['source_sha256'].items():assert sha(new/name)==digest
    assert sha(new/'world.xml')==newc['world_sha256']==sha(prior/'world.xml')
    assert sha(new/'trace.npz')==newr['trace_sha256']==sha(prior/'trace.npz')
    conditions=['motion','initial_qpos','initial_qvel','thresholds','intended_source_parts','lifting_finger_bodies',
        'physics_timestep_s','planned_duration_s','prefix_duration_s','bridge_duration_s','plant_state_resets_after_initialization']
    for key in conditions:assert newc[key]==oldc[key],key
    with np.load(new/'trace.npz') as z:
        assert np.array_equal(z['initial_qpos'],newc['initial_qpos'])
        assert np.array_equal(z['initial_qvel'],newc['initial_qvel'])
        native_steps=len(z['motor_controls']);samples=len(z['samples'])
    assert native_steps==verified['steps_replayed'] and samples==verified['samples_compared']
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    shutil.copyfile(replay/'review.json',out/'prior_physical_replay.json')
    report=dict(verified)
    report.update(scope=__doc__,validation_method='Exact physical bytes and acceptance conditions bound to an existing independent replay',
        source_review_sha256=sha(new/'review.json'),source_contract_sha256=sha(new/'contract.json'),
        source_world_sha256=sha(new/'world.xml'),source_trace_sha256=sha(new/'trace.npz'),
        prior_independent_review_sha256=sha(out/'prior_physical_replay.json'),
        prior_run_review_sha256=sha(prior/'review.json'),binder_sha256=sha(out/Path(__file__).name),
        fresh_steps_replayed=0,verified_native_steps=native_steps,all_phases_live_own_state_control=newc['all_phases_live_own_state_control'],
        physical_byte_identity=True,initial_state_identity=True,acceptance_conditions_identical=True)
    del report['steps_replayed'];del report['wall_seconds'];del report['verifier_sha256'];del report['loads_sha256']
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed_independent_open_close_probe'],verified_native_steps=native_steps,
        fresh_steps_replayed=0,all_phases_live_own_state_control=newc['all_phases_live_own_state_control'])),flush=True)


if __name__=='__main__':main()
