"""Compare executed tool grasps with the specimen diagnostic's held-tool prior.

This is a kinematic compatibility inspection. It does not move a live plant,
transfer component success, or establish a continuous tool/specimen operation.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def measured(model,qpos):
    d=mujoco.MjData(model);d.qpos[:]=qpos;mujoco.mj_kinematics(model,d)
    wrist=d.site('right_wrist_reference');rotation=wrist.xmat.reshape(3,3)
    points={name:(rotation.T@(d.body(name).xpos-wrist.xpos)).tolist()
            for name in ['tweezer','positive_beam_19','negative_beam_19']}
    return dict(tool_in_wrist_m=points['tweezer'],
        tool_rotation_in_wrist=(rotation.T@d.body('tweezer').xmat.reshape(3,3)).tolist(),
        tip_bodies_in_wrist_m=points,
        hand_joints={model.joint(j).name:float(d.qpos[model.jnt_qposadr[j]])
                     for j in range(model.njnt) if model.joint(j).name.startswith('right_hand_')})


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['tool_run','specimen_run','output']:p.add_argument(n,type=Path)
    p.add_argument('--times',type=float,nargs='+',default=[55.5,86.15])
    a=p.parse_args();tool,specimen,out=[getattr(a,n).resolve() for n in ['tool_run','specimen_run','output']]
    c=json.loads((tool/'contract.json').read_text());s=json.loads((specimen/'contract.json').read_text())
    tr=json.loads((tool/'result.json').read_text());sr=json.loads((specimen/'review.json').read_text())
    assert tr['failure'] is None and c['model_sha256']==sha(tool/'world.xml')
    assert tr['trace_sha256']==sha(tool/'trace.npz') and s['world_sha256']==sha(specimen/'world.xml')
    assert sr['passed_full_body_development_probe'] and sr['contract_sha256']==sha(specimen/'contract.json')
    for contract in [c,s]:load(contract.get('collision_plugins',[]),sha(HERE/'frozen_collision_plugins.py'))
    tm=mujoco.MjModel.from_xml_path(str(tool/'world.xml'));sm=mujoco.MjModel.from_xml_path(str(specimen/'world.xml'))
    source=measured(sm,s['initial_qpos']);rows=[]
    with np.load(tool/'trace.npz') as z:
        times=z['time'];positions=z['qpos']
        for requested in a.times:
            index=int(np.searchsorted(times,requested));assert index<len(times) and times[index]-requested<.0011
            observed=measured(tm,positions[index])
            aR=np.array(observed['tool_rotation_in_wrist']);bR=np.array(source['tool_rotation_in_wrist'])
            delta={name:observed['hand_joints'][name]-value for name,value in source['hand_joints'].items()}
            rows.append(dict(recorded_time_s=float(times[index]),observed=observed,
                tool_translation_difference_m=float(np.linalg.norm(np.array(observed['tool_in_wrist_m'])-source['tool_in_wrist_m'])),
                tool_rotation_difference_rad=float(np.linalg.norm(Rotation.from_matrix(aR@bR.T).as_rotvec())),
                hand_joint_difference_rad=delta,maximum_hand_joint_difference_rad=max(map(abs,delta.values()))))
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result=dict(scope=__doc__,specimen_authored_grasp=source,executed_tool_grasps=rows,
        source_tool_contract_sha256=sha(tool/'contract.json'),source_tool_trace_sha256=sha(tool/'trace.npz'),
        source_specimen_contract_sha256=sha(specimen/'contract.json'),source_sha256=sha(out/Path(__file__).name),
        continuous_tool_specimen_qualified=False,geometry_or_dynamics_modified=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps([{k:v for k,v in row.items() if k not in ['observed','hand_joint_difference_rad']} for row in rows]),flush=True)


if __name__=='__main__':main()
