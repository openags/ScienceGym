"""Measure physics-only compilation without changing the render/source model.

Replays retained motor commands in the full and discardvisual models. This is a
bounded equivalence/performance diagnostic, not a new qualified robot episode.
Camera images must still be rendered from the full source model if adopted.
"""
import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['run','replay','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--seconds',type=float,default=5.)
    a=parser.parse_args();run,replay,out=a.run,a.replay,a.output
    r=json.loads((run/'review.json').read_text());independent=json.loads((replay/'review.json').read_text())
    assert r['passed_development_diagnostic'] and independent['passed_independent_payload']
    assert r['trace_sha256']==independent['source_trace_sha256']==sha(run/'trace.npz')
    assert independent['source_world_sha256']==sha(run/'world.xml')
    if not 0.<a.seconds<=r['simulated_seconds']:parser.error('Duration outside source trace')
    out.mkdir(parents=True,exist_ok=False);xml=ET.parse(run/'world.xml')
    xml.find('compiler').set('discardvisual','true');xml.write(out/'physics.xml',encoding='unicode')
    original=mujoco.MjModel.from_xml_path(str(run/'world.xml'))
    compact=mujoco.MjModel.from_xml_path(str(out/'physics.xml'))
    checks={}
    for key in ['nbody','njnt','nq','nv','nu','nsensor','npair','neq','ntendon','nflex']:
        checks[key+'_unchanged']=getattr(original,key)==getattr(compact,key)
    for key in ['body_mass','body_inertia','body_ipos','body_iquat','jnt_pos','jnt_axis','jnt_range',
                'dof_damping','dof_frictionloss','qpos0','actuator_gainprm','actuator_biasprm','actuator_ctrlrange','actuator_gear']:
        checks[key+'_unchanged']=np.array_equal(getattr(original,key),getattr(compact,key))
    # Sensor outputs that depend on discarded visual surfaces are not safe to
    # transfer. This scene uses encoders and IMU; cameras are rendered separately.
    checks['no_native_rangefinders']=not np.any(original.sensor_type==mujoco.mjtSensor.mjSENS_RANGEFINDER)
    assert all(checks.values()),checks
    with np.load(run/'trace.npz') as z:
        q0=z['initial_qpos'];v0=z['initial_qvel'];controls=z['motor_controls'][:round(a.seconds/original.opt.timestep)]
    references=None;timings=[];errors=dict(qpos=0.,qvel=0.,sensors=0.);states=0
    for model in [original,compact]:
        data=mujoco.MjData(model);data.qpos[:]=q0;data.qvel[:]=v0;mujoco.mj_forward(model,data)
        rows=[];started=time.monotonic()
        for i,u in enumerate(controls):
            data.ctrl[:]=u;mujoco.mj_step(model,data)
            if i%5==0:
                state=np.r_[data.qpos,data.qvel,data.sensordata]
                if references is None:rows.append(state)
                else:
                    difference=abs(state-references[i//5]);errors['qpos']=max(errors['qpos'],float(difference[:model.nq].max()))
                    errors['qvel']=max(errors['qvel'],float(difference[model.nq:model.nq+model.nv].max()))
                    errors['sensors']=max(errors['sensors'],float(difference[model.nq+model.nv:].max()));states+=1
        timings.append(time.monotonic()-started)
        if references is None:references=np.asarray(rows)
    checks['exact_sampled_qpos']=errors['qpos']==0.;checks['exact_sampled_qvel']=errors['qvel']==0.
    checks['exact_sampled_sensors']=errors['sensors']==0.
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed=bool(all(checks.values())),checks=checks,errors=errors,
        source_geoms=original.ngeom,physics_geoms=compact.ngeom,source_meshes=original.nmesh,physics_meshes=compact.nmesh,
        duration_s=len(controls)*original.opt.timestep,steps_each=len(controls),states_compared=states,
        full_wall_s=timings[0],physics_wall_s=timings[1],step_loop_speedup=timings[0]/timings[1],
        end_to_end_speedup_claimed=False,source_world_sha256=sha(run/'world.xml'),source_trace_sha256=sha(run/'trace.npz'),
        physics_world_sha256=sha(out/'physics.xml'),source_code_sha256=sha(out/Path(__file__).name),
        documentation='https://mujoco.readthedocs.io/en/stable/XMLreference.html#compiler-discardvisual',
        selected_scene_changed=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))


if __name__=='__main__':main()
