"""Geometry regressions for the external vacuum-tool operating envelope.

These are offline contact hypotheses with assigned button states, not physical
robot executions. They check that the device cannot arm from air, over an edge,
on the painted face or at excessive tilt. The separate native run must prove
actual button operation, bounded-force specimen lift and release.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from vacuum_pen_interface import NativeVacuumPen
from ftir_mount_audit import NativeMountAudit


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['world','path','output']:parser.add_argument(n,type=Path)
    a=parser.parse_args();out=a.output.resolve();out.mkdir(parents=True,exist_ok=False)
    m=mujoco.MjModel.from_xml_path(str(a.world));d=mujoco.MjData(m)
    audit=NativeMountAudit(m)
    paint_face=min(audit._local_vertices(m.geom('optical_paint_coat_'+str(i)).id)[:,2].min() for i in [1,2,3])
    initial=np.load(a.path)['33'][0];assert len(initial)==m.nq
    rows=[]
    for scenario in ['flat_back','air','within_release_layer','over_edge','outside_round_outline','excessive_tilt','painted_face']:
        mujoco.mj_resetData(m,d);d.qpos[:]=initial;mujoco.mj_forward(m,d)
        gate=NativeVacuumPen(m,contact_interface=True);specimen=d.body('optical_witness_white')
        R=specimen.xmat.reshape(3,3).copy();origin=specimen.xpos.copy();lip=np.array([0.,0.,gate.copper_bounds[1,2]-.000002])
        cup_rotation=R.copy()
        if scenario=='air':lip[2]+=.001
        if scenario=='within_release_layer':lip[2]+=.00005
        if scenario=='over_edge':lip[0]=gate.copper_bounds[1,0]-.001
        if scenario=='outside_round_outline':lip[:2]=[.008,.008]
        if scenario=='excessive_tilt':
            cup_rotation=R@Rotation.from_euler('y',10.,degrees=True).as_matrix()
            lip[2]+=.00295*np.sin(np.deg2rad(10.))
        if scenario=='painted_face':
            cup_rotation=R@Rotation.from_euler('x',180.,degrees=True).as_matrix()
            lip[2]=paint_face+.000002
        d.joint('vacuum_pen_free').qpos[:]=np.r_[origin+R@lip+cup_rotation@[0.,0.,.03],Rotation.from_matrix(cup_rotation).as_quat(scalar_first=True)]
        d.joint('vacuum_pen_button_slide').qpos[0]=-.002;mujoco.mj_forward(m,d);pressed=gate.update(d)
        d.joint('vacuum_pen_button_slide').qpos[0]=0.;mujoco.mj_forward(m,d);released=gate.update(d)
        expected=scenario=='flat_back'
        row=dict(scenario=scenario,pressed=pressed,released=released,command=float(d.ctrl[gate.actuator]),
            passed=not pressed['adhesion_active'] and released['adhesion_active']==expected)
        if scenario in ['flat_back','over_edge','outside_round_outline','excessive_tilt','painted_face']:row['passed']&=released['lip_contacts']>0
        if scenario=='painted_face':row['passed']&=released['invalid_surface']
        rows.append(row)
    if gate.release_gap:
        mujoco.mj_resetData(m,d);d.qpos[:]=initial;mujoco.mj_forward(m,d);gate=NativeVacuumPen(m,contact_interface=True)
        pen=d.joint('vacuum_pen_free');pen.qpos[2]-=.00002
        d.joint('vacuum_pen_button_slide').qpos[0]=-.002;mujoco.mj_forward(m,d);gate.update(d)
        d.joint('vacuum_pen_button_slide').qpos[0]=0.;mujoco.mj_forward(m,d);captured=gate.update(d)
        pen.qpos[2]+=.00005;mujoco.mj_forward(m,d);retained=gate.update(d)
        pen.qpos[2]+=.0002;mujoco.mj_forward(m,d);lost=gate.update(d)
        rows.append(dict(scenario='bounded_release_layer',captured=captured,retained=retained,lost=lost,
            passed=captured['adhesion_active'] and retained['adhesion_active'] and retained['lip_contacts']==0 and not lost['adhesion_active']))
        mujoco.mj_resetData(m,d);d.qpos[:]=initial;mujoco.mj_forward(m,d);gate=NativeVacuumPen(m,contact_interface=True)
        pen=d.joint('vacuum_pen_free');pen.qpos[2]-=.00002
        d.joint('vacuum_pen_button_slide').qpos[0]=-.002;mujoco.mj_forward(m,d);pressed=gate.update(d)
        pen.qpos[2]+=.00005;mujoco.mj_forward(m,d);buffered=gate.update(d)
        d.joint('vacuum_pen_button_slide').qpos[0]=0.;mujoco.mj_forward(m,d);captured=gate.update(d)
        rows.append(dict(scenario='contact_during_press_before_release',pressed=pressed,buffered=buffered,captured=captured,
            passed=pressed['lip_contacts']>0 and not pressed['adhesion_active'] and not buffered['adhesion_active']
                and buffered['lip_contacts']==0 and captured['adhesion_active']))
    result=dict(scope=__doc__,passed=all(r['passed'] for r in rows),rows=rows,
        world_sha256=sha(a.world),source_path_sha256=sha(a.path),interface_sha256=sha(Path(__file__).with_name('vacuum_pen_interface.py')),
        physical_execution_qualified=False,complete_experiment_qualified=False)
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'vacuum_pen_interface.py').write_bytes(Path(__file__).with_name('vacuum_pen_interface.py').read_bytes())
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result));raise SystemExit(0 if result['passed'] else 1)


if __name__=='__main__':main()
