"""Test a bounded suction-contact candidate on the unchanged bare coupon.

This is a one-axis laboratory test fixture, NOT a robot or commercial pen
asset. The original sample and open port geometry are retained. An authored
dimensioned cup lip uses native MuJoCo adhesion with finite force and zero gap.
The internal pump is excluded; a declared button request and geometric seal
gate select the contact force. No poses are assigned after initialization.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from build_tool_station import absolve_assets
from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit


def blend(u):
    u=float(np.clip(u,0.,1.));return u*u*u*(10.+u*(-15.+6.*u))


class SuctionInterface:
    """Explicit device response, never robot observation or pose attachment."""
    def __init__(self):self.armed=False;self.active=False

    def update(self,pressed,sealed):
        if pressed:self.armed=True;self.active=False
        elif self.armed and sealed:self.active=True;self.armed=False
        if self.active and not sealed:self.active=False
        return float(self.active)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--adhesion-force',type=float,default=.08)
    parser.add_argument('--disable-suction',action='store_true')
    parser.add_argument('--cup-lip-diameter',type=float,choices=[.00635,.0065],default=.00635)
    args=parser.parse_args();source=args.scene.resolve();out=args.output.resolve()
    if not 0.<=args.adhesion_force<=.2:parser.error('Candidate force must be between 0 and 0.2 N')
    original=ET.parse(source/'world.xml');absolve_assets(original.getroot(),source/'world.xml')
    m0=mujoco.MjModel.from_xml_path(str(source/'world.xml'));audit=NativeMountAudit(m0)
    coupon=deepcopy(original.find(".//body[@name='optical_witness_white']"))
    panel=deepcopy(original.find(".//body[@name='installed_pike_panel_source_frame']"))
    panel.set('pos','0 0 0');panel.set('quat','1 0 0 0')
    vertices=np.vstack([audit._local_vertices(g) for g in range(m0.ngeom) if m0.geom_bodyid[g]==m0.body('optical_witness_white').id])
    specimen_z=audit.plane-float(vertices[:,2].min())+.00001
    back_z=specimen_z+float(vertices[:,2].max());xy=np.asarray(audit.center_xy)
    coupon.set('pos',' '.join(map(str,[*xy,specimen_z])))
    root=ET.Element('mujoco',model='bare_coupon_suction_interface_candidate')
    ET.SubElement(root,'compiler',angle='radian',autolimits='true')
    ET.SubElement(root,'option',timestep='.0001',integrator='implicitfast',cone='elliptic',impratio='100')
    assets=ET.SubElement(root,'asset');needed={g.get('mesh') for b in [coupon,panel] for g in b.iter('geom') if g.get('mesh')}
    for node in original.findall('asset/mesh'):
        if node.get('name') in needed:assets.append(deepcopy(node))
    world=ET.SubElement(root,'worldbody');world.append(panel);world.append(coupon)
    fixture=ET.SubElement(world,'body',name='test_cup_fixture',pos=' '.join(map(str,[*xy,back_z+.005])))
    ET.SubElement(fixture,'joint',name='fixture_vertical',type='slide',axis='0 0 1',range='-.02 .05',damping='0')
    ET.SubElement(fixture,'inertial',mass='.03',pos='0 0 .003',diaginertia='1e-6 1e-6 1e-6')
    ET.SubElement(fixture,'geom',name='cup_visual_envelope',type='cylinder',size='.002 .002',pos='0 0 .003',
        rgba='.12 .14 .16 1',contype='0',conaffinity='0')
    lip=ET.SubElement(fixture,'body',name='cup_contact_lip')
    for i in range(8):
        a=2*np.pi*i/8;radius=args.cup_lip_diameter/2-.0003
        ET.SubElement(lip,'geom',name=f'cup_lip_{i}',type='sphere',size='.0003',
            pos=' '.join(map(str,[radius*np.cos(a),radius*np.sin(a),.0003])),
            mass='.00001',rgba='.08 .09 .10 1',friction='.5 .001 .00001',
            solref='.002 1',solimp='.99 .99 .0001',margin='0',gap='0')
    act=ET.SubElement(root,'actuator')
    ET.SubElement(act,'motor',name='diagnostic_fixture_motor',joint='fixture_vertical',ctrlrange='-2 2')
    ET.SubElement(act,'adhesion',name='bounded_cup_adhesion',body='cup_contact_lip',gain=str(args.adhesion_force),ctrlrange='0 1')
    ET.SubElement(root,'sensor')
    out.mkdir(parents=True,exist_ok=False);ET.indent(root);ET.ElementTree(root).write(out/'world.xml',encoding='unicode')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m);mujoco.mj_forward(m,d)
    assert m.neq==m.nmocap==0 and m.nu==2
    fixture_j=m.joint('fixture_vertical');qa=int(fixture_j.qposadr[0]);va=int(fixture_j.dofadr[0])
    coupon_body=m.body('optical_witness_white').id;lip_body=m.body('cup_contact_lip').id
    paint_geoms=np.array(['paint' in m.geom(g).name for g in range(m.ngeom)])
    initial_q=d.qpos.copy();initial_v=d.qvel.copy();interface=SuctionInterface()
    controls=[];states=[];seal_records=[];events=[];last_mode=None;failure=None
    peaks=dict(coupon_penetration_m=0.,cup_penetration_m=0.,lift_m=0.,adhesion_n=0.)
    start_z=float(d.body('optical_witness_white').xpos[2]);held=0.;released=0.
    # The specimen settles from its initial 10 um clearance. A small,
    # force-limited approach beyond the nominal surface establishes contact;
    # targeting the initial back height alone leaves the cup floating above it.
    contact_target=-.00505
    # Fixture servo is explicit and cannot be credited as a robot hand.
    for step in range(65000):
        t=float(d.time)
        if t<.4:target=0.
        elif t<1.4:target=contact_target*blend((t-.4)/1.)
        elif t<1.7:target=contact_target
        elif t<2.7:target=contact_target+.015*blend((t-1.7)/1.)
        elif t<3.2:target=contact_target+.015
        elif t<4.2:target=contact_target+.015*(1.-blend((t-3.2)/1.))
        elif t<4.6:target=contact_target
        elif t<5.6:target=contact_target+.015*blend((t-4.6)/1.)
        else:target=contact_target+.015
        # Keep the vent button depressed until the lip has cleared the sample.
        # Releasing it while still sealed reactivates suction, as run 02 showed.
        pressed=.4<=t<1.5 or 4.3<=t<5.6
        gs=d.contact.geom;bs=m.geom_bodyid[gs]
        lip_contacts=np.any(bs==lip_body,axis=1)&(d.contact.dist<=0.)
        touching=gs[lip_contacts][bs[lip_contacts]==lip_body]
        bad_surface=np.any(~np.any(bs[lip_contacts]==coupon_body,axis=1)) or np.any(paint_geoms[gs[lip_contacts]])
        sealed=len(np.unique(touching))>=6 and not bad_surface
        active=interface.update(pressed,sealed)
        if args.disable_suction:active=0.
        mode=(pressed,sealed,bool(active))
        if mode!=last_mode:events.append(dict(time_s=t,pressed=pressed,sealed=sealed,active=bool(active)));last_mode=mode
        d.ctrl[0]=np.clip(5000.*(target-d.qpos[qa])-8.*d.qvel[va]+d.qfrc_bias[va],-2.,2.)
        d.ctrl[1]=active
        controls.append(d.ctrl.copy());mujoco.mj_step(m,d)
        if step%10==0:states.append(np.r_[d.time,d.qpos,d.qvel]);seal_records.append([pressed,sealed,active])
        gs=d.contact.geom;bs=m.geom_bodyid[gs];depth=-d.contact.dist
        coupon_contacts=np.any(bs==coupon_body,axis=1);lip_contacts=np.any(bs==lip_body,axis=1)
        peaks['coupon_penetration_m']=max(peaks['coupon_penetration_m'],float(np.max(depth[coupon_contacts],initial=0.)))
        peaks['cup_penetration_m']=max(peaks['cup_penetration_m'],float(np.max(depth[lip_contacts],initial=0.)))
        if np.any(paint_geoms[gs[lip_contacts]]):failure='Cup touched paint'
        lift=float(d.body('optical_witness_white').xpos[2])-start_z;peaks['lift_m']=max(peaks['lift_m'],lift)
        peaks['adhesion_n']=max(peaks['adhesion_n'],abs(float(d.actuator_force[1])))
        if 2.7<=t<3.2 and lift>.012:held+=m.opt.timestep
        if t>5.6 and abs(lift)<.0002 and np.linalg.norm(d.qvel[:6])<.005:released+=m.opt.timestep
        if np.any(d.qfrc_applied) or np.any(d.xfrc_applied) or np.any(d.warning.number):failure='Unexpected external force or numerical warning'
        if failure:break
    np.savez_compressed(out/'trace.npz',samples=np.asarray(states),motor_controls=np.asarray(controls),
        initial_qpos=initial_q,initial_qvel=initial_v,device_state=np.asarray(seal_records))
    checks=dict(completed=failure is None and len(controls)==65000,
        no_pose_attachment=m.neq==0,no_external_forces=not np.any(d.qfrc_applied) and not np.any(d.xfrc_applied),
        finite_adhesion=peaks['adhesion_n']<=args.adhesion_force+1e-12,
        cup_did_not_touch_paint=failure!='Cup touched paint',held_above_port=held>.49,
        released_back_to_port=released>.8,contact_penetration=peaks['coupon_penetration_m']<=.00002)
    if args.disable_suction:
        del checks['held_above_port']
        checks['disabled_suction_cannot_lift']=peaks['lift_m']<.001
    report=dict(scope=__doc__,passed_component=all(checks.values()),checks=checks,failure=failure,peaks=peaks,
        hold_s=held,released_support_s=released,events=events,disable_suction=args.disable_suction,
        fixture_control=True,commercial_pen_asset=False,robot_execution=False,initial_specimen_preplaced=True,
        source_scene_sha256=sha(source/'world.xml'),world_sha256=sha(out/'world.xml'),
        source_sha256=sha(out/Path(__file__).name),trace_sha256=sha(out/'trace.npz'),
        cup_dimensions_source=('https://virtualindustries.com/wp-content/uploads/2026/02/CUPS-ESD.pdf' if args.cup_lip_diameter==.00635 else
            'https://www.ideal-tek.com/scheda.php?c=Vacuum+Tools&f=1&idp=4480&l=3&m=2'),
        cup_lip_diameter_m=args.cup_lip_diameter,lip_contact_discretization='Eight 0.3 mm spheres; authored approximation, not manufacturer CAD',
        adhesion_force_n=args.adhesion_force,force_is_calibrated=False,
        vent_held_during_withdrawal=True,contact_target_m=contact_target,
        selected_demo_changed=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
