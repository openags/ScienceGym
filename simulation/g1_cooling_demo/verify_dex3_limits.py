"""Check recorded G1/three-finger commands and speeds against pinned sources."""
import argparse
import hashlib
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

HERE=Path(__file__).resolve().parent
SOURCE=HERE/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
BUILDER_SHA=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(folder):
    folder=Path(folder).resolve();result=json.loads((folder/'result.json').read_text())
    contract=json.loads((folder/'contract.json').read_text())
    assert contract['hand_kind']=='unitree_three_finger'
    assert sha(folder/'trace.npz')==result['trace_sha256']
    assert sha(folder/'world.xml')==contract['model_sha256']
    if contract.get('collision_plugins'):
        from frozen_collision_plugins import load
        load(contract['collision_plugins'],contract['source_sha256']['frozen_collision_plugins.py'])
    m=mujoco.MjModel.from_xml_path(str(folder/'world.xml'));trace=np.load(folder/'trace.npz')
    qvel=trace['qvel'];commands=trace['ctrl'];source=ET.parse(SOURCE).getroot();rows=[]
    assert commands.shape[1]==m.nu
    device_review=None
    if contract.get('laboratory_actuation'):
        from laboratory_actuation import LaboratoryActuation
        public=mujoco.MjModel.from_xml_path(str(folder/'controller_model/world.xml'))
        mapping=LaboratoryActuation(m,public,vacuum_contact=True)
        declared=contract['laboratory_actuation']
        assert declared['device_mode']=='idle_only' and declared['robot_motor_ids']==mapping.motor_ids.tolist()
        assert declared['device_contact_channels']==mapping.device_ids
        assert sha(folder/'source_snapshot/laboratory_actuation.py')==declared['source_sha256']
        motor_ids=mapping.motor_ids
        device_review=dict(mode='idle_only',all_recorded_device_commands_zero=bool(
            np.all(commands[:,list(mapping.device_ids.values())]==0.)),channels=mapping.device_ids,
            interface_sha256=sha(Path(__file__).with_name('laboratory_actuation.py')))
    else:
        assert m.nu==43;motor_ids=np.arange(m.nu)
    assert len(motor_ids)==43
    for a in motor_ids:
        j=int(m.actuator_trnid[a,0])
        name=m.joint(j).name;limit=source.find(f"joint[@name='{name}']/limit")
        assert limit is not None and m.jnt_type[j]==mujoco.mjtJoint.mjJNT_HINGE
        speed=float(limit.get('velocity'));effort=float(limit.get('effort'))
        peak_speed=float(np.max(abs(qvel[:,m.jnt_dofadr[j]])))
        peak_motor=float(np.max(abs(commands[:,a]*m.actuator_gear[a,0])))
        peak_command_excess=float(max(np.max(m.actuator_ctrlrange[a,0]-commands[:,a]),np.max(commands[:,a]-m.actuator_ctrlrange[a,1]),0.))
        rows.append(dict(joint=name,source_velocity_rad_s=speed,source_effort_nm=effort,
                         maximum_recorded_speed_rad_s=peak_speed,maximum_commanded_torque_nm=peak_motor,
                         command_range_excess=peak_command_excess,
                         velocity_passed=peak_speed<=speed+1e-3,
                         torque_passed=peak_motor<=effort+1e-9 and peak_command_excess<=1e-9))
    report=dict(scope=__doc__,passed=all(r['velocity_passed'] and r['torque_passed'] for r in rows),
                source_urdf_sha256=sha(SOURCE),trace_sha256=result['trace_sha256'],world_sha256=sha(folder/'world.xml'),
                rows=rows,velocity_tolerance_rad_s=.001,torque_tolerance_nm=1e-9,verifier_sha256=BUILDER_SHA,
                controller_only_motor_commands=True,actual_motor_dynamics_calibrated=False,qualified_grasp=False)
    if device_review is not None:
        report['device_contact_channels']=device_review
        report['passed'] &= device_review['all_recorded_device_commands_zero']
    (folder/'source_limit_review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed'],failures=[r for r in rows if not(r['velocity_passed'] and r['torque_passed'])])),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder');run(p.parse_args().folder)
