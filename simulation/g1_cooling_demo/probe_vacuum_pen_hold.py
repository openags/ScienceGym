"""Motor-driven Dex3 pen pickup in an explicitly one-axis wrist test fixture.

The pen starts upright on a visible support plane. Official hand geometry,
inertia, joint ranges and motor limits are retained. The fixture moves the
wrist, so this does not establish whole-G1 balance or autonomous acquisition.
The pen is passive: no suction, equality, object-pose updates or external force.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation
from scipy.optimize import least_squares
import trimesh

from build_tool_station import absolve_assets
from device_contact_scope import sha
from fit_reference_grasp import SOURCE,NAMES,SourceHand


def smooth(value):
    x=float(np.clip(value,0.,1.));return x*x*x*(10.+x*(-15.+6.*x))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['asset','grasp','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--candidate',type=int,default=0)
    parser.add_argument('--explicit-grip-response',action='store_true',
        help='Declare the existing pen contact response for the three barrel/finger pairs; unchanged acceptance and source geometry')
    parser.add_argument('--ring-support',action='store_true',
        help='Use a visible authored bored support under the pen collar; no manufacturer or selected-scene claim')
    parser.add_argument('--support-bore-radius',type=float,default=.0045)
    parser.add_argument('--release-opening',type=float,default=0.,
        help='Authored fingertip withdrawal distance in metres, executed by joint feedback')
    args=parser.parse_args();asset,grasp,out=[getattr(args,n).resolve() for n in ['asset','grasp','output']]
    if not .004<=args.support_bore_radius<=.006:parser.error('Support bore must retain a physical collar ledge')
    if not 0.<=args.release_opening<=.008:parser.error('Opening distance must be between zero and 8 mm')
    report=json.loads((grasp/'review.json').read_text());proposal=report['candidates'][args.candidate]
    assert report['source_asset_sha256']==sha(asset/'source.json') and all(proposal['checks'].values())
    hand=SourceHand();xml=ET.parse(SOURCE/'hand_inspection.xml').getroot();absolve_assets(xml,SOURCE/'hand_inspection.xml')
    option=xml.find('option')
    if option is None:option=ET.SubElement(xml,'option')
    option.set('timestep','.0001');option.set('integrator','implicitfast');option.set('cone','elliptic');option.set('impratio','100')
    wrist=xml.find('worldbody/body');wrist.set('pos',' '.join(map(str,proposal['wrist_in_pen_position_m'])))
    wrist.set('quat',' '.join(map(str,Rotation.from_matrix(proposal['wrist_in_pen_rotation']).as_quat(scalar_first=True))))
    ET.SubElement(wrist,'joint',name='test_fixture_vertical',type='slide',axis='0 0 1',range='-.01 .05')
    # A slide axis is expressed in the rotated wrist frame; choose its local
    # coordinates so the physical test fixture translates along world +Z.
    wrist.find("joint[@name='test_fixture_vertical']").set('axis',' '.join(map(str,np.array(proposal['wrist_in_pen_rotation']).T@[0.,0.,1.])))
    act=ET.SubElement(xml,'actuator')
    ET.SubElement(act,'motor',name='test_fixture_motor',joint='test_fixture_vertical',ctrlrange='-20 20')
    for name in NAMES:
        limit=hand.limits[name]['effort_nm']
        ET.SubElement(act,'motor',name=name+'_motor',joint=name,ctrlrange=f'{-limit} {limit}')
    # The predictor contains the fixture/hand only. Free pen state never
    # enters this controller model or its gravity/load compensation.
    predictor=deepcopy(xml)
    pen=ET.parse(asset/'model.xml').getroot();absolve_assets(pen,asset/'model.xml')
    for node in pen.find('asset'):xml.find('asset').append(deepcopy(node))
    xml.find('worldbody').append(deepcopy(pen.find('worldbody/body')))
    if args.explicit_grip_response:
        contacts=xml.find('contact')
        if contacts is None:contacts=ET.SubElement(xml,'contact')
        for c in proposal['contacts']:
            body=xml.find(f".//body[@name='{c['part']}']")
            surfaces=[g for g in body.findall('geom') if g.get('contype','1')!='0']
            assert len(surfaces)==1
            name='hand_contact_'+c['part'];surfaces[0].set('name',name)
            original_geom=next(g for g in range(hand.model.ngeom) if hand.model.geom_bodyid[g]==hand.model.body(c['part']).id and hand.model.geom_contype[g])
            friction=np.maximum(hand.model.geom_friction[original_geom],[.6,.002,.0001])[[0,0,1,2,2]]
            ET.SubElement(contacts,'pair',geom1=name,geom2='vacuum_pen_barrel',condim='3',
                friction=' '.join(map(str,friction)),solref='.002 1',solimp='.99 .99 .0001')
    out.mkdir(parents=True,exist_ok=False)
    ET.SubElement(xml.find('worldbody'),'geom',name='test_support_plane',type='plane',size='.25 .25 .01',
        pos='0 0 -.035' if args.ring_support else '0 0 -.030005',rgba='.72 .72 .72 1',
        solref='.002 1',solimp='.99 .99 .0001',friction='.5 .001 .0001')
    if args.ring_support:
        for i in range(16):
            angles=np.array([i,i+1])*2*np.pi/16
            vertices=np.array([[radius*np.cos(angle),radius*np.sin(angle),z]
                for z in [-.035,.00499] for radius in [args.support_bore_radius,.025] for angle in angles])
            mesh=trimesh.convex.convex_hull(vertices);file=out/f'authored_support_{i}.stl';mesh.export(file)
            name=f'authored_support_{i}';ET.SubElement(xml.find('asset'),'mesh',name=name,file=str(file))
            ET.SubElement(xml.find('worldbody'),'geom',name=name,type='mesh',mesh=name,
                rgba='.18 .21 .24 1',solref='.002 1',solimp='.99 .99 .0001',friction='.5 .001 .0001')
    for name,tree in [('world.xml',xml),('controller_model.xml',predictor)]:
        ET.indent(tree);ET.ElementTree(tree).write(out/name,encoding='unicode')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(out/'controller_model.xml'));cd=mujoco.MjData(cm)
    assert m.nu==cm.nu==8 and m.neq==m.nmocap==0
    for n in NAMES:d.joint(n).qpos[0]=proposal['q'][n]
    mujoco.mj_forward(m,d);q0=d.qpos.copy();v0=d.qvel.copy()
    qmap=np.array([m.joint(cm.joint(j).name).qposadr[0] for j in range(cm.njnt)])
    vmap=np.array([m.joint(cm.joint(j).name).dofadr[0] for j in range(cm.njnt)])
    cqa=np.array([cm.joint(n).qposadr[0] for n in NAMES]);cva=np.array([cm.joint(n).dofadr[0] for n in NAMES])
    qa=np.array([m.joint(n).qposadr[0] for n in NAMES]);va=np.array([m.joint(n).dofadr[0] for n in NAMES])
    fj=m.joint('test_fixture_vertical');fqa=int(fj.qposadr[0]);fva=int(fj.dofadr[0])
    bid=m.body('vacuum_pen').id;pen_bodies={bid,m.body('vacuum_pen_button').id,m.body('vacuum_pen_lip').id}
    fingers={m.body(c['part']).id for c in proposal['contacts']}
    supports={m.geom('test_support_plane').id}|{g for g in range(m.ngeom) if m.geom(g).name.startswith('authored_support_')}
    features=[]
    for c in proposal['contacts']:
        normal=-np.r_[c['pen_contact_m'][:2],0.];normal/=np.linalg.norm(normal)
        features.append((cm.body(c['part']).id,np.array(c['hand_local_point_m']),normal))
    normals=np.array([f[2] for f in features]);_,_,vh=np.linalg.svd(normals[:,:2].T)
    weights=vh[-1];weights*=np.sign(weights.sum())
    assert np.min(weights)>0.;weights*=2./weights.max()
    target=np.array([proposal['q'][n] for n in NAMES]);selector=np.eye(cm.nv)[:,cva]
    opened=target.copy();opening_error=0.
    if args.release_opening:
        cd.qpos[:]=d.qpos[qmap];mujoco.mj_forward(cm,cd)
        desired=[cd.xpos[b]+cd.xmat[b].reshape(3,3)@pt-normal*args.release_opening for b,pt,normal in features]
        def opening_residual(values):
            cd.qpos[cqa]=values;mujoco.mj_kinematics(cm,cd)
            return np.r_[np.concatenate([(cd.xpos[b]+cd.xmat[b].reshape(3,3)@pt-goal)/.001
                for (b,pt,_),goal in zip(features,desired)]),.001*(values-target)]
        bounds=np.array([hand.limits[n]['intersection'] for n in NAMES])
        fit=least_squares(opening_residual,target,bounds=(bounds[:,0]+.005,bounds[:,1]-.005),max_nfev=120)
        opened=fit.x.copy();opening_error=float(np.linalg.norm(opening_residual(opened)[:9])*.001)
    controls=[];samples=[];failure=None;held=0.;released=0.;force=np.zeros(6)
    peaks=dict(pen_height_m=0.,finger_force_n=0.,other_penetration_m=0.,grip_penetration_m=0.,
        joint_speed_rad_s=0.,held_pen_drift_m=0.)
    speed_limits=np.array([hand.limits[n]['velocity_rad_s'] for n in NAMES])
    first_relative=None
    for step in range(80000):
        t=float(d.time)
        if step%10==0:
            cd.qpos[:]=d.qpos[qmap];cd.qvel[:]=d.qvel[vmap];mujoco.mj_forward(cm,cd)
            grip=smooth((t-.2)/.6)*(1.-smooth((t-5.2)/.6))
            raised=.02*(smooth((t-1.5)/1.)-smooth((t-4.)/1.))
            fixture_target=raised+.04*smooth((t-6.)/1.)
            hand_load=np.zeros(len(NAMES))
            for (body_id,point,normal),weight in zip(features,weights):
                world=cd.xpos[body_id]+cd.xmat[body_id].reshape(3,3)@point
                jp=np.zeros((3,cm.nv));jr=np.zeros((3,cm.nv));mujoco.mj_jac(cm,cd,jp,jr,world,body_id)
                vector=grip*(normal*weight+np.array([0.,0.,.073*9.81/3.]))
                hand_load+=jp[:,cva].T@vector
            mass=np.empty((cm.nv,cm.nv));mujoco.mj_fullM(cm,cd,mass)
            values,axes=np.linalg.eigh(np.linalg.inv(selector.T@np.linalg.solve(mass,selector)))
            kp=np.minimum(3.,.25*values/.001**2);kd=np.minimum(2*np.sqrt(kp*values),.4*values/.001)
            position_target=target+(opened-target)*smooth((t-5.2)/.6)
            d.ctrl[1:]=(cd.qfrc_bias-cd.qfrc_passive)[cva]+hand_load+axes@(
                kp*(axes.T@(position_target-cd.qpos[cqa]))-kd*(axes.T@cd.qvel[cva]))
            d.ctrl[0]=2000.*(fixture_target-d.qpos[fqa])-10.*d.qvel[fva]+d.qfrc_bias[fva]
            d.ctrl[:]=np.clip(d.ctrl,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])
        controls.append(d.ctrl.copy());mujoco.mj_step(m,d)
        if step%10==0:samples.append(np.r_[d.time,d.qpos,d.qvel])
        loads={b:0. for b in fingers};support=0.;other=False
        for ci,c in enumerate(d.contact):
            gs=list(map(int,c.geom));bs=set(map(int,m.geom_bodyid[gs]));mujoco.mj_contactForce(m,d,ci,force)
            grip_contact=bool(bs&pen_bodies) and bool(bs&fingers)
            if grip_contact:
                for b in bs&fingers:loads[b]+=max(0.,float(force[0]))
            if bs&pen_bodies:
                if supports.intersection(gs):
                    sign=1. if int(m.geom_bodyid[gs[1]]) in pen_bodies else -1.
                    support+=sign*float((c.frame.reshape(3,3).T@force[:3])[2])
                elif not grip_contact and force[0]>.001:other=True
            key='grip_penetration_m' if grip_contact else 'other_penetration_m'
            peaks[key]=max(peaks[key],-float(c.dist))
        peaks['finger_force_n']=max(peaks['finger_force_n'],max(loads.values()))
        peaks['pen_height_m']=max(peaks['pen_height_m'],float(d.xpos[bid,2]))
        peaks['joint_speed_rad_s']=max(peaks['joint_speed_rad_s'],float(np.max(abs(d.qvel[va]))))
        if 2.5<=t<4.:
            relative=d.xpos[bid]-d.body(wrist.get('name')).xpos
            if first_relative is None:first_relative=relative.copy()
            peaks['held_pen_drift_m']=max(peaks['held_pen_drift_m'],float(np.linalg.norm(relative-first_relative)))
            if min(loads.values())>.05 and support<.001 and not other and d.xpos[bid,2]>.015:held+=m.opt.timestep
        if t>7. and support>.8*.073*9.81 and max(loads.values())<.001:released+=m.opt.timestep
        excess=np.maximum(m.jnt_range[[m.joint(n).id for n in NAMES],0]-d.qpos[qa],d.qpos[qa]-m.jnt_range[[m.joint(n).id for n in NAMES],1])
        if np.max(excess)>.01:failure='Official hand range exceeded'
        if np.any(abs(d.qvel[va])>speed_limits+.001):failure='Official hand speed exceeded'
        if np.any(d.warning.number) or not np.isfinite(d.qpos).all():failure='Numerical failure'
        if np.any(d.qfrc_applied) or np.any(d.xfrc_applied):failure='Unexpected external force'
        if peaks['other_penetration_m']>.00002 or peaks['grip_penetration_m']>.00025:failure='Contact bound exceeded'
        if failure:break
    np.savez_compressed(out/'trace.npz',samples=np.asarray(samples),motor_controls=np.asarray(controls),initial_qpos=q0,initial_qvel=v0)
    checks=dict(completed=failure is None and len(controls)==80000,three_finger_supported_lift=held>1.49,
        passive_support_after_release=released>.99,held_drift=peaks['held_pen_drift_m']<.002,
        finger_force=peaks['finger_force_n']<=4.,no_pose_attachment=m.neq==0,
        no_suction_actuator=not any(m.actuator_trntype==mujoco.mjtTrn.mjTRN_BODY))
    result=dict(scope=__doc__,passed_component=all(checks.values()),checks=checks,failure=failure,
        simulated_seconds=float(d.time),held_s=held,released_s=released,peaks=peaks,
        source_asset_sha256=sha(asset/'source.json'),source_grasp_sha256=sha(grasp/'review.json'),candidate=args.candidate,
        world_sha256=sha(out/'world.xml'),trace_sha256=sha(out/'trace.npz'),source_sha256=sha(out/Path(__file__).name),
        wrist_fixture=True,full_g1_execution=False,button_operation=False,selected_demo_changed=False,qualified_complete_experiment=False)
    result['explicit_grip_response_candidate']=bool(args.explicit_grip_response)
    result['contact_response_is_calibrated']=False
    result['release_opening_m']=args.release_opening
    result['opened_finger_positions']=opened.tolist()
    result['opening_fit_error_m']=opening_error
    result['authored_ring_support']=dict(enabled=bool(args.ring_support),inner_radius_m=args.support_bore_radius,
        outer_radius_m=.025,height_m=.03999,manufacturer_asset=False,selected_scene_changed=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    raise SystemExit(0 if result['passed_component'] else 1)


if __name__=='__main__':main()
