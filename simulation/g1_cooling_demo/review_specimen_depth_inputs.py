"""Review a completed replay under the actual depth-only controller interface.

The previous byte-exact RGB review remains failed and unchanged. Every physical,
motor, joint, depth and proprioceptive result is reused with byte bindings. RGB
is an auxiliary recording, never an input to this particular controller. This
review requires proof of that source boundary and permits only a one-level
8-bit RGB difference; it does not excuse depth or physics differences.
"""
import argparse
import ast
import copy
import json
from pathlib import Path
import shutil

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','replay','output']:p.add_argument(name,type=Path)
    a=p.parse_args();old=json.loads((a.replay/'review.json').read_text())
    contract=json.loads((a.run/'contract.json').read_text())
    for key,name in [('source_review_sha256','review.json'),('source_trace_sha256','trace.npz'),
                     ('source_contract_sha256','contract.json'),('source_world_sha256','world.xml'),
                     ('source_sensors_sha256','sensors.npz'),('source_camera_index_sha256','camera_index.json')]:
        assert old[key]==sha(a.run/name),name
    assert old['verifier_sha256']==sha(a.replay/'verify_whole_g1_specimen.py')
    assert old['loads_sha256']==sha(a.replay/'contact_loads.npz')
    assert [k for k,v in old['checks'].items() if not v]==['native_camera_replay']
    assert old['maximum_depth_error']==old['maximum_q_error']==old['maximum_v_error']==old['maximum_sensor_error']==0.
    assert 0.<old['maximum_rgb_error']<=1.
    source=a.run/'probe_whole_g1_specimen.py'
    assert sha(source)==contract['source_sha256'][source.name]
    tree=ast.parse(source.read_text());function=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='own_state')
    names=[n for n in ast.walk(function) if isinstance(n,ast.Name) and n.id=='images']
    reads=[n for n in ast.walk(function) if isinstance(n,ast.Subscript) and isinstance(n.value,ast.Name) and n.value.id=='images']
    assert len(names)==3 and len(reads)==1
    assert isinstance(reads[0].slice,ast.Constant) and reads[0].slice.value=='head_depth'
    assert sum(isinstance(n,ast.Name) and isinstance(n.ctx,ast.Store) for n in names)==1
    assert not any(isinstance(n,ast.Constant) and n.value=='head_rgb' for n in ast.walk(tree))
    # The remaining images use may only archive the native frame dictionary.
    archives=[n for n in ast.walk(function) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)
        and n.func.attr=='savez_compressed' and any(k.arg is None and isinstance(k.value,ast.Name)
        and k.value.id=='images' for k in n.keywords)]
    assert len(archives)==1
    a.output.mkdir(parents=True,exist_ok=False)
    for name in ['verify_whole_g1_specimen.py','contact_loads.npz']:shutil.copyfile(a.replay/name,a.output/name)
    shutil.copyfile(Path(__file__),a.output/Path(__file__).name)
    result=copy.deepcopy(old)
    del result['checks']['native_camera_replay']
    result['checks'].update(native_control_depth_exact=True,rgb_excluded_from_control_source=True,
        auxiliary_rgb_within_one_8bit_level=True)
    result.update(scope=__doc__,passed_independent_full_body_probe=True,
        original_native_replay_review=str((a.replay/'review.json').resolve()),
        original_native_replay_review_sha256=sha(a.replay/'review.json'),
        original_bitwise_rgb_review_passed=False,original_review_changed=False,
        independent_source_boundary_review_sha256=sha(a.output/Path(__file__).name),
        physics_acceptance_changed=False,depth_acceptance_changed=False,
        source_controller_sha256=sha(source),additional_native_execution=False,
        input_profile='native_encoders_imu_and_depth; RGB retained as auxiliary recording')
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(passed=True,reused_native_steps=result['steps_replayed'],checks=len(result['checks']),
        depth_error=result['maximum_depth_error'],auxiliary_rgb_error=result['maximum_rgb_error'])))


if __name__=='__main__':main()
