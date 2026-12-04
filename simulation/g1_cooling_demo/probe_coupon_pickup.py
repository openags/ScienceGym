"""Contact feasibility probe: source Dex3, passive tweezer and free bare coupon.

The wrist has explicit external support: either a prescribed mocap boundary
or an externally servoed free body with native velocity. The latter avoids
mocap's missing relative-velocity contribution during carrying. This component
probe cannot qualify humanoid balance, arm control,
perception or a complete manipulation task. Fingers use bounded native motors;
the tool, coupon and ordinary glass slide remain free, without attachments.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from build_tool_station import absolve_assets, numbers
from check_measurement_reach import body_pose
from device_contact_scope import sha
from frozen_collision_plugins import load

HERE=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','reach','tool_run','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--align-after-settle',action='store_true',help='Explicit offline wrist correction inferred from the failed first component; no object state changes')
    parser.add_argument('--supported-approach',action='store_true',help='Settle the held tool 20 mm clear of the specimen, then approach before closing')
    parser.add_argument('--dynamic-wrist',action='store_true',help='Use an externally servoed free wrist with native contact velocity, not a mocap pose boundary')
    parser.add_argument('--finger-kp',type=float,default=3.)
    parser.add_argument('--finger-kd',type=float,default=.08)
    parser.add_argument('--close-duration',type=float,default=1.)
    parser.add_argument('--lift-duration',type=float,default=1.)
    parser.add_argument('--lift-overlap',type=float,default=0.,help='Begin the lift this many seconds before the source closing path ends; explicit probe schedule')
    parser.add_argument('--settle-after-close',type=float,default=0.,help='Declared waiting period at the final hand force target before lifting')
    parser.add_argument('--abort-on-contact-violation',action='store_true',help='Evaluator stops and retains a failed probe once the fixed 20 micrometre contact bound is exceeded; never feeds a corrective action')
    parser.add_argument('--stiff-coupon-support',action='store_true',help='Explicit candidate contact law for copper on glass: use the same numerical stiffness as the metal tweezer contact; original geometry and acceptance remain unchanged')
    parser.add_argument('--open-duration',type=float,default=None,help='Independent release-force ramp, instead of reusing the closing duration')
    parser.add_argument('--settle-after-open',type=float,default=0.,help='Wait after the release ramp before withdrawing the tool; no object feedback or state changes')
    parser.add_argument('--hold-wrist-during-release',action='store_true',help='Keep the completed closure compensation until withdrawal, avoiding a wrist translation while opening on the support')
    parser.add_argument('--release-speed-scale',type=float,default=1.,help='Bounded own-hand speed multiplier during opening; force and motor limits are unchanged')
    parser.add_argument('--split-step',action='store_true',help='Use native mj_step1/mj_step2 to avoid recomputing forward dynamics before each integration')
    parser.add_argument('--physics-timestep',type=float,choices=[.00005,.0001],default=.0001,
        help='Explicit component integration step; own-hand load observer remains at 1 ms')
    parser.add_argument('--tip-contact-time-constant',type=float,default=None,
        help='Explicit numerical contact-law candidate for the two metal tips on copper; geometry, friction and acceptance are unchanged')
    parser.add_argument('--reference-contact-solver',action='store_true',
        help='Copy cone and friction impedance from the verified tool run; retain this component physics timestep')
    parser.add_argument('--reference-hand-contact',action='store_true',
        help='Copy the verified tool run explicit finger/tool contact pairs instead of inheriting steel priority at that interface')
    parser.add_argument('--replay-closure',action='store_true',help='Follow the recorded completed squeeze command path instead of interpolating its endpoints')
    parser.add_argument('--force-feedback',action='store_true',help='Regulate own-hand inferred loads and tangent motion; no specimen or contact feedback')
    parser.add_argument('--grip-force',type=float,default=2.65,help='Thumb normal-load target; opposed targets keep source proportions and every target stays below the original 4 N abort bound')
    parser.add_argument('--boost-on-lift',action='store_true',help='Retain the source squeeze target while supported; ramp added grip force during the start of lifting')
    parser.add_argument('--tilt-pickup-degrees',type=float,default=0.,help='Authored tool-wrist arc about the initially supported far copper edge, then lift; objects remain free')
    parser.add_argument('--closure-wrist-offset',type=float,nargs=3,default=[0.,0.,0.],help='Author-side wrist translation during closure, inferred from prior retained contact probe; never specimen feedback')
    parser.add_argument('--extra-approach-offset',type=float,nargs=3,default=[0.,0.,0.],help='Explicit inferred wrist correction in work XYZ metres; only this component probe')
    a=parser.parse_args();scene,reach,run,out=[getattr(a,n).resolve() for n in ['scene','reach','tool_run','output']]
    if not (np.isfinite(a.finger_kp) and 0<a.finger_kp<=30 and np.isfinite(a.finger_kd) and 0<a.finger_kd<=.5):
        parser.error('Invalid bounded finger-controller gains')
    if not np.isfinite(a.extra_approach_offset).all() or np.linalg.norm(a.extra_approach_offset)>.002:
        parser.error('Component approach correction must be finite and within 2 mm')
    if not np.isfinite(a.closure_wrist_offset).all() or np.linalg.norm(a.closure_wrist_offset)>.002:
        parser.error('Closure wrist correction must be finite and within 2 mm')
    if not (1<=a.close_duration<=15 and 1<=a.lift_duration<=5):
        parser.error('Closing duration must be 1–15 s; lifting duration must be 1–5 s')
    if not (0<=a.lift_overlap<=a.close_duration/2):parser.error('Invalid lift/closure overlap')
    if not 0<=a.settle_after_close<=5 or (a.settle_after_close and a.lift_overlap):parser.error('Use either closure overlap or a bounded post-closure wait')
    if a.open_duration is None:a.open_duration=a.close_duration
    if not 0<=a.settle_after_open<=5:parser.error('Post-release waiting period must be between 0 and 5 s')
    if a.tip_contact_time_constant is not None and not 2*a.physics_timestep<=a.tip_contact_time_constant<=.001:
        parser.error('Metal-tip time constant must be at least twice the physics step')
    if not .5<=a.open_duration<=15 or not 1<=a.release_speed_scale<=4:parser.error('Invalid bounded release schedule')
    if not (1.2<a.grip_force<4.):parser.error('Grip force must remain inside the original development bound')
    if not 0<=a.tilt_pickup_degrees<=85 or (a.tilt_pickup_degrees and not a.dynamic_wrist):parser.error('Tilt pickup requires a dynamic wrist and angle 0–85 degrees')
    b=json.loads((scene/'binding.json').read_text());rr=json.loads((reach/'review.json').read_text())
    if sha(scene/'world.xml')!=rr['world_sha256'] or sha(scene/'binding.json')!=rr['binding_sha256']:
        raise ValueError('Scene binding changed')
    load(b['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    full=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));fd=mujoco.MjData(full)
    with np.load(reach/'authored_candidates.npz') as z:fd.qpos[:]=z['qpos'][0]
    mujoco.mj_forward(full,fd)
    wrist=body_pose(fd,full.body('right_wrist_yaw_link').id)
    source=ET.parse(scene/'world.xml').getroot();absolve_assets(source,scene/'world.xml')
    xml=ET.Element('mujoco',model='dex3_coupon_contact_component')
    for tag in ['compiler','option','default']:
        if source.find(tag) is not None:xml.append(deepcopy(source.find(tag)))
    xml.find('option').set('timestep',str(a.physics_timestep))
    contact_solver_revision = None
    if a.reference_contact_solver:
        reference_contract = json.loads((run/'contract.json').read_text())
        if sha(run/'world.xml') != reference_contract['model_sha256']:
            raise ValueError('Reference tool model changed')
        reference_option = ET.parse(run/'world.xml').find('option')
        contact_solver_revision = dict(reference_model_sha256=sha(run/'world.xml'),
            before={k:xml.find('option').get(k) for k in ['cone','impratio']},
            selected={k:reference_option.get(k) for k in ['cone','impratio']},
            physics_timestep_s=a.physics_timestep, qualification_transfer_allowed=False)
        if None in contact_solver_revision['selected'].values():
            raise ValueError('Expected explicit reference contact solver profile')
        for key,value in contact_solver_revision['selected'].items():
            xml.find('option').set(key,value)
    asset=ET.SubElement(xml,'asset');world=ET.SubElement(xml,'worldbody')
    for name in ['right_wrist_yaw_link','tweezer','optical_witness_white','materials_glass_slide']:
        node=deepcopy(source.find(".//body[@name='"+name+"']"))
        if node is None:raise ValueError('Missing source component '+name)
        if name=='right_wrist_yaw_link':
            for joint in list(node.findall('joint')):node.remove(joint)
            if a.dynamic_wrist:ET.SubElement(node,'freejoint',name='probe_wrist_free')
            else:node.set('mocap','true')
            node.set('pos',numbers(wrist[:3,3]))
            node.set('quat',numbers(Rotation.from_matrix(wrist[:3,:3]).as_quat(scalar_first=True)))
        world.append(node)
    local=np.array(b['placements']['materials']['component_to_work'])
    bench_pos=local[:3,:3]@np.array([.0125-.6,0.,-.025])+local[:3,3]
    ET.SubElement(world,'geom',name='existing_worktop_envelope',type='box',size='.6 1.3 .025',
        pos=numbers(bench_pos),quat=numbers(Rotation.from_matrix(local[:3,:3]).as_quat(scalar_first=True)),
        friction='.3 .002 .0001',solref='.002 1',solimp='.99 .99 .0001',rgba='.15 .2 .23 1')
    mesh_names={g.get('mesh') for g in world.iter('geom') if g.get('mesh')}
    material_names={g.get('material') for g in world.iter('geom') if g.get('material')}
    materials=[x for x in source.findall('asset/material') if x.get('name') in material_names]
    textures={x.get('texture') for x in materials}
    for node in source.find('asset'):
        if ((node.tag=='mesh' and node.get('name') in mesh_names) or
            (node.tag=='material' and node.get('name') in material_names) or
            (node.tag=='texture' and node.get('name') in textures)):
            asset.append(deepcopy(node))
    bodies={n.get('name') for n in world.iter('body')};geoms={n.get('name') for n in world.iter('geom')}
    contact=ET.SubElement(xml,'contact')
    for node in source.find('contact'):
        if ((node.tag=='exclude' and node.get('body1') in bodies and node.get('body2') in bodies) or
            (node.tag=='pair' and node.get('geom1') in geoms and node.get('geom2') in geoms)):
            contact.append(deepcopy(node))
    reference_hand_contact_revision = None
    if a.reference_hand_contact:
        reference_contract = json.loads((run/'contract.json').read_text())
        if sha(run/'world.xml') != reference_contract['model_sha256']:
            raise ValueError('Reference tool model changed')
        expected = {frozenset(row['parts']) for row in reference_contract['hand_tool_compliance_revision']['interfaces']}
        existing = {frozenset((n.get('geom1'),n.get('geom2'))):n for n in contact.findall('pair')}
        copied = []
        for node in ET.parse(run/'world.xml').findall('contact/pair'):
            key = frozenset((node.get('geom1'),node.get('geom2')))
            if key in expected and key <= geoms:
                if key in existing:contact.remove(existing[key])
                contact.append(deepcopy(node));copied.append(dict(node.attrib))
        if {frozenset((n['geom1'],n['geom2'])) for n in copied} != expected:
            raise ValueError('The component does not contain every verified gripping interface')
        reference_hand_contact_revision = dict(reference_model_sha256=sha(run/'world.xml'),
            interfaces=copied, exact_reference_pairs=True, hardware_calibration_claimed=False,
            qualification_transfer_allowed=False)
    if a.stiff_coupon_support:
        ET.SubElement(contact,'pair',name='declared_copper_glass_support',
            geom1='optical_copper_witness',geom2='materials_glass_slide_contact',
            condim='3',friction='.3 .3 .002 .0001 .0001',solref='.001 1',solimp='.9999 .9999 .00001')
    if a.tip_contact_time_constant is not None:
        for side in ['negative', 'positive']:
            ET.SubElement(contact, 'pair', name='declared_'+side+'_tip_copper',
                geom1=side+'_steel_arm_22', geom2='optical_copper_witness',
                condim='4', friction='.225 .225 .002 .0001 .0001',
                solref=f'{a.tip_contact_time_constant} 1', solimp='.9999 .9999 .00001')
    actuators=ET.SubElement(xml,'actuator')
    for motor in source.find('actuator'):
        if motor.get('joint','').startswith('right_hand_'):actuators.append(deepcopy(motor))
    out.mkdir(parents=True,exist_ok=False);ET.indent(xml);ET.ElementTree(xml).write(out/'world.xml',encoding='unicode')
    shutil.copyfile(__file__,out/Path(__file__).name)
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    for j in range(m.njnt):
        name=m.joint(j).name
        if name!='probe_wrist_free':d.joint(name).qpos[:]=fd.joint(name).qpos
    mujoco.mj_forward(m,d)
    if m.neq!=0 or m.nu!=7 or m.nmocap!=(0 if a.dynamic_wrist else 1):raise ValueError('Unexpected component boundary')
    names=[m.joint(int(j)).name for j in m.actuator_trnid[:,0]]
    qa=m.jnt_qposadr[m.actuator_trnid[:,0]];va=m.jnt_dofadr[m.actuator_trnid[:,0]]
    tm=mujoco.MjModel.from_xml_path(str(run/'world.xml'));td=mujoco.MjData(tm)
    with np.load(run/'trace.npz') as z:times,q,v,u=z['time'],z['qpos'],z['qvel'],z['ctrl']
    # Select the closing command from the recorded physical tool-only stroke.
    # This is a deterministic command reuse, not specimen-truth feedback.
    source_ids=[tm.actuator(n+'_torque').id for n in names]
    opening_time=rr.get('source_loaded_frame_time_s',62.42)
    events=json.loads((run/'events.json').read_text())
    closed_event=next(e for e in events if e.get('kind')=='tool_force_target_reached' and e.get('operation')=='tool_squeeze')
    open_i=int(np.argmin(abs(times-opening_time)))
    closed_i=int(np.searchsorted(times,closed_event['time_s'],side='right')-1)
    if closed_i<=open_i:raise ValueError('Completed squeeze must follow the selected open state')
    source_indices=np.unique(np.r_[np.linspace(open_i,closed_i,100,dtype=int) if a.replay_closure else [open_i,closed_i]])
    targets=[]
    for index in source_indices:
        td.qpos[:],td.qvel[:],td.ctrl[:]=q[index],v[index],u[index];mujoco.mj_forward(tm,td)
        tq=np.array([td.joint(n).qpos[0] for n in names]);tv=np.array([td.joint(n).qvel[0] for n in names])
        bias=td.qfrc_bias[tm.jnt_dofadr[tm.actuator_trnid[source_ids,0]]]
        targets.append(tq+(u[index,source_ids]-bias+.08*tv)/a.finger_kp)
    low=m.jnt_range[m.actuator_trnid[:,0],0];high=m.jnt_range[m.actuator_trnid[:,0],1]
    targets=np.array([np.clip(t,low,high) for t in targets])
    path_fraction=(times[source_indices]-times[open_i])/(times[closed_i]-times[open_i])
    regulator=None;grip_history=[];open_force=None;controller_failure=None
    motor_sum=np.zeros(m.nu);motor_samples=0
    if a.force_feedback:
        from dex3_grip_regulator import Dex3GripRegulator
        if not a.dynamic_wrist:raise ValueError('Feedback probe requires the native dynamic wrist')
        own=deepcopy(xml);own_world=own.find('worldbody')
        for node in list(own_world):
            if node.tag!='body' or node.get('name')!='right_wrist_yaw_link':own_world.remove(node)
        own_bodies={n.get('name') for n in own_world.iter('body')};own_geoms={n.get('name') for n in own_world.iter('geom')}
        own_contacts=own.find('contact')
        for node in list(own_contacts):
            if not ((node.tag=='exclude' and node.get('body1') in own_bodies and node.get('body2') in own_bodies) or
                    (node.tag=='pair' and node.get('geom1') in own_geoms and node.get('geom2') in own_geoms)):
                own_contacts.remove(node)
        ET.ElementTree(own).write(out/'own_hand_model.xml',encoding='unicode')
        prior_path=run/'policy_source/tool_prior.json';prior=json.loads(prior_path.read_text())
        source_contract=json.loads((run/'contract.json').read_text())
        if sha(prior_path)!=source_contract['controller_prior_sha256']:raise ValueError('Source prior changed')
        own_model=mujoco.MjModel.from_xml_path(str(out/'own_hand_model.xml'));own_data=mujoco.MjData(own_model)
        regulator=Dex3GripRegulator(own_model,prior,targets[0],a.finger_kp,a.finger_kd)
        shutil.copyfile(HERE/'dex3_grip_regulator.py',out/'dex3_grip_regulator.py')
        shutil.copyfile(prior_path,out/'tool_prior.json')
        source_force=np.array(prior['tool_squeeze_force_proxy_n']);goal_force=source_force.copy()
        goal_force*=a.grip_force/goal_force[0]
    initial_coupon=d.body('optical_witness_white').xpos.copy();root=m.body('tweezer').id
    tool={root}
    for bid in range(m.nbody):
        if int(m.body_parentid[bid]) in tool:tool.add(bid)
    coupon=m.body('optical_witness_white').id;slide=m.body('materials_glass_slide').id
    def smooth(value):
        value=float(np.clip(value,0,1));return value*value*(3-2*value)
    rows=[];peak=0.;paint=set();maximum_lift=0.;unsupported_hold=0.;final_support=0.;peak_speed=0.
    selected=next(r for r in rr['rows'] if r['passed_static_full_body'])
    angle=np.deg2rad(selected['pitch_degrees'])
    axis=local[:3,:3]@Rotation.from_euler('z',selected.get('yaw_degrees',0.),degrees=True).apply([np.cos(angle),0,np.sin(angle)])
    if a.supported_approach and a.align_after_settle:raise ValueError('Choose a single explicit approach schedule')
    if a.supported_approach:
        # Authored initial condition only: begin outside the insertion zone.
        if a.dynamic_wrist:d.joint('probe_wrist_free').qpos[:3]+=axis*.02
        else:d.mocap_pos[0]+=axis*.02
        d.joint('tweezer_free').qpos[:3]+=axis*.02
        mujoco.mj_forward(m,d)
    controls=[];boundaries=[];external=[]
    initial_qpos=d.qpos.copy();initial_qvel=d.qvel.copy()
    wrist_dofs=np.arange(m.joint('probe_wrist_free').dofadr[0],m.joint('probe_wrist_free').dofadr[0]+6) if a.dynamic_wrist else None
    close_start=2. if a.supported_approach else 3. if a.align_after_settle else 1.
    close_end=close_start+a.close_duration;lift_start=close_end+a.settle_after_close-a.lift_overlap;lift_end=lift_start+a.lift_duration
    hold_end=lift_end+1.5;lower_end=hold_end+a.lift_duration
    open_end=lower_end+a.open_duration;retreat_start=open_end+a.settle_after_open
    retreat_end=retreat_start+1.;end=retreat_end+1.
    evaluation_abort=None
    for step in range(round(end/m.opt.timestep)):
        actual_t=float(d.time)
        delay=1. if a.supported_approach else 2. if a.align_after_settle else 0.
        t=max(0.,actual_t-delay)
        closure=smooth((actual_t-close_start)/a.close_duration) if actual_t<lower_end else 1-smooth((actual_t-lower_end)/a.open_duration)
        height=.01*smooth((actual_t-lift_start)/a.lift_duration) if actual_t<hold_end else .01*(1-smooth((actual_t-hold_end)/a.lift_duration))
        retreat=.02*smooth(actual_t-retreat_start)
        correction=np.zeros(3)
        if a.align_after_settle:
            horizontal=axis.copy();horizontal[2]=0.;horizontal/=np.linalg.norm(horizontal)
            correction=(.001*smooth((actual_t-1.)/.5)-.00175*smooth((actual_t-2.)/.5))*horizontal
            correction[2]=-.0006*smooth((actual_t-1.5)/.5)
        if a.supported_approach:
            horizontal=axis.copy();horizontal[2]=0.;horizontal/=np.linalg.norm(horizontal)
            u=smooth(actual_t-1.)
            correction=(.02*(1-u))*axis+3/a.finger_kp*(-.00075*u*horizontal+np.array([0,0,-.0006*u]))
            correction+=u*np.asarray(a.extra_approach_offset)
        wrist_closure=1. if a.hold_wrist_during_release and actual_t>=lower_end else closure
        wrist_target=wrist[:3,3]+[0,0,height]+retreat*axis+correction+wrist_closure*np.array(a.closure_wrist_offset)
        wrist_rotation_target=wrist[:3,:3]
        if a.tilt_pickup_degrees:
            lift_fraction=height/.01
            turn=Rotation.from_rotvec([0,np.deg2rad(a.tilt_pickup_degrees)*smooth(lift_fraction/.7),0]).as_matrix()
            # Fixed authored path datum, never the live specimen pose. The
            # actual sample must rotate and leave support through native contact.
            pivot=initial_coupon+np.array([.0125,0,-.00061])
            wrist_target=pivot+turn@(wrist_target-[0,0,height]-pivot)+[0,0,.01*smooth((lift_fraction-.7)/.3)]
            wrist_rotation_target=turn@wrist_rotation_target
        if not a.dynamic_wrist:d.mocap_pos[0]=wrist_target
        desired=np.array([np.interp(closure,path_fraction,targets[:,i]) for i in range(m.nu)])
        if a.split_step:mujoco.mj_step1(m,d)
        else:mujoco.mj_forward(m,d)
        if a.dynamic_wrist:
            position=d.body('right_wrist_yaw_link').xpos
            rotation=d.body('right_wrist_yaw_link').xmat.reshape(3,3)
            error=rotation.T@Rotation.from_matrix(wrist_rotation_target@rotation.T).as_rotvec()
            correction_wrench=np.r_[10000*(wrist_target-position)-150*d.qvel[wrist_dofs[:3]],
                                     5*error-.3*d.qvel[wrist_dofs[3:]]]
            d.qfrc_applied[wrist_dofs]=d.qfrc_bias[wrist_dofs]+correction_wrench
        if regulator is None:
            d.ctrl[:]=np.clip(d.qfrc_bias[va]+a.finger_kp*(desired-d.qpos[qa])-a.finger_kd*d.qvel[va],m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])
        elif step%round(.001/m.opt.timestep)==0:
            for j in range(own_model.njnt):
                name=own_model.joint(j).name
                own_data.joint(name).qpos[:]=d.joint(name).qpos
                own_data.joint(name).qvel[:]=d.joint(name).qvel
            try:
                if actual_t>=close_start and open_force is None:
                    open_force=regulator.force_proxy.copy()
                    if min(open_force)<=.02:raise RuntimeError('No initial three-finger load')
                requested=source_force+(goal_force-source_force)*smooth((actual_t-lift_start)/.5) if a.boost_on_lift else goal_force
                target=None if open_force is None else open_force+closure*(requested-open_force)
                mean_motor=motor_sum/motor_samples if motor_samples else np.zeros(m.nu)
                regulator.update(own_data.qpos,own_data.qvel,mean_motor,target,
                    motion_scale=a.release_speed_scale if actual_t>=lower_end else 1.)
                motor_sum[:]=0.;motor_samples=0
                grip_history.append(np.r_[actual_t,regulator.force_proxy,regulator.command])
            except (ValueError,RuntimeError) as error:
                controller_failure=str(error);break
        if regulator is not None:
            # The inner motor loop follows the declared physics step. Its
            # measured interval-average torque feeds the fixed 1 ms load
            # observer; holding the high-gain torque for 1 ms destabilized trial 13.
            bias=(regulator.d.qfrc_bias-regulator.d.qfrc_passive)[regulator.va]
            d.ctrl[:]=np.clip(bias+a.finger_kp*(regulator.command-d.qpos[qa])-a.finger_kd*d.qvel[va],
                             m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])
            motor_sum+=d.ctrl;motor_samples+=1
        controls.append(d.ctrl.copy());boundaries.append(np.r_[wrist_target,Rotation.from_matrix(wrist_rotation_target).as_quat(scalar_first=True)])
        if a.dynamic_wrist:external.append(d.qfrc_applied[wrist_dofs].copy())
        if a.split_step:mujoco.mj_step2(m,d)
        else:mujoco.mj_step(m,d)
        support=False;tool_contact=False
        for ci,c in enumerate(d.contact):
            bids=[int(m.geom_bodyid[g]) for g in c.geom]
            if coupon not in bids:continue
            peak=max(peak,-float(c.dist));f=np.zeros(6);mujoco.mj_contactForce(m,d,ci,f)
            if f[0]>.001:
                parts=[m.geom(int(g)).name for g in c.geom]
                if any('paint' in n for n in parts):paint.add(tuple(parts))
                support |= slide in bids or 0 in bids
                tool_contact |= bool(tool.intersection(bids))
        lift=float(d.body(coupon).xpos[2]-initial_coupon[2]);maximum_lift=max(maximum_lift,lift)
        peak_speed=max(peak_speed,float(np.linalg.norm(d.joint('optical_witness_white_free').qvel[:3])))
        if lift_end<actual_t<hold_end and lift>.005 and tool_contact and not support:unsupported_hold+=m.opt.timestep
        if actual_t>retreat_end and support:final_support+=m.opt.timestep
        if step%round(.002/m.opt.timestep)==0:rows.append(np.r_[d.time,d.qpos,d.qvel,lift,float(support),float(tool_contact)])
        if a.abort_on_contact_violation and peak>.00002:
            evaluation_abort='Fixed coupon penetration bound exceeded';break
        if step%round(2/m.opt.timestep)==0:print(json.dumps(dict(probe_seconds=round(float(d.time),4),maximum_coupon_lift_m=maximum_lift)),flush=True)
    final=d.body(coupon).xpos.copy()
    checks=dict(coupon_lifted=maximum_lift>.005,held_by_tool_without_support=unsupported_hold>1.,
        coupon_contact_bound=peak<=.00002,paint_untouched=not paint,returned_to_support=final_support>.9,
        final_position=np.linalg.norm(final-initial_coupon)<.001,
        finite=bool(np.isfinite(d.qpos).all()),no_numerical_warnings=not np.any(d.warning.number),
        controller_completed=controller_failure is None and evaluation_abort is None and d.time>=end-1e-8)
    np.savez_compressed(out/'component_trace.npz',samples=np.array(rows),motor_controls=np.array(controls),
        prescribed_wrist_poses=np.array(boundaries),external_wrist_generalized_forces=np.array(external),
        initial_qpos=initial_qpos,initial_qvel=initial_qvel,own_hand_feedback=np.array(grip_history))
    result=dict(scope=__doc__,checks={k:bool(v) for k,v in checks.items()},passed_component=all(checks.values()),
        world_sha256=sha(out/'world.xml'),source_scene_sha256=b['world_sha256'],
        source_reach_review_sha256=sha(reach/'review.json'),source_trace_sha256=sha(run/'trace.npz'),
        source_events_sha256=sha(run/'events.json'),
        source_command_frames_s=[float(times[open_i]),float(times[closed_i])],
        replay_completed_closure_path=a.replay_closure,
        own_hand_force_feedback=a.force_feedback,controller_failure=controller_failure,
        evaluator_abort=evaluation_abort,abort_on_contact_violation=a.abort_on_contact_violation,
        coupon_glass_contact_revision=(dict(solref=[.001,1.],solimp=[.9999,.9999,.00001],
            uncalibrated_development_parameters=True,geometry_or_friction_changed=False,
            contact_acceptance_unchanged=True,full_scene_adopted=False) if a.stiff_coupon_support else None),
        declared_post_closure_wait_s=a.settle_after_close,
        release_ramp_s=a.open_duration,hold_wrist_during_release=a.hold_wrist_during_release,
        post_release_wait_s=a.settle_after_open,
        release_speed_scale=a.release_speed_scale,native_split_step=a.split_step,
        contact_solver_revision=contact_solver_revision,
        reference_hand_contact_revision=reference_hand_contact_revision,
        tip_copper_contact_revision=(dict(solref=[a.tip_contact_time_constant,1.],
            previous_solref=[.001,1.], interfaces=['negative_steel_arm_22','positive_steel_arm_22'],
            uncalibrated_development_parameters=True,geometry_or_friction_changed=False,
            contact_acceptance_unchanged=True,full_scene_adopted=False)
            if a.tip_contact_time_constant is not None else None),
        initial_held_force_proxy_n=None if open_force is None else open_force.tolist(),
        requested_held_force_proxy_n=goal_force.tolist() if a.force_feedback else None,
        extra_force_ramped_at_lift=a.boost_on_lift,
        authored_tool_tilt_degrees=a.tilt_pickup_degrees,
        completed_seconds=float(d.time),
        schedule_s=dict(close_start=close_start,close_end=close_end,lift_start=lift_start,lift_end=lift_end,hold_end=hold_end,lower_end=lower_end,open_end=open_end,retreat_end=retreat_end,end=end),
        component_trace_sha256=sha(out/'component_trace.npz'),builder_sha256=sha(__file__),
        prescribed_wrist_boundary=not a.dynamic_wrist,externally_servoed_free_wrist=a.dynamic_wrist,
        wrist_force_or_humanoid_balance_qualified=False,
        wrist_boundary_reference='https://mujoco.readthedocs.io/en/latest/modeling.html#mocap-bodies',
        inferred_post_settle_wrist_correction=a.align_after_settle,
        starts_with_clear_tool_approach=a.supported_approach,
        finger_controller=dict(kp=a.finger_kp,kd=a.finger_kd,source_motor_limits_preserved=True),
        motor_loop_period_s=float(m.opt.timestep),force_observer_period_s=.001 if a.force_feedback else None,
        extra_inferred_approach_offset_work_m=a.extra_approach_offset,
        inferred_closure_wrist_offset_work_m=a.closure_wrist_offset,
        approach_correction_work_m=(3/a.finger_kp*(-.00075*np.r_[axis[:2]/np.linalg.norm(axis[:2]),0.]+[0,0,-.0006])).tolist() if a.supported_approach else None,
        correction_basis='First probe: tip drifts 0.626 mm outward and 0.552 mm upward during settling; prescribed retreat/lower/advance is author-side only' if a.align_after_settle else None,
        maximum_coupon_lift_m=maximum_lift,unsupported_tool_hold_s=unsupported_hold,
        maximum_coupon_penetration_m=peak,maximum_coupon_speed_m_s=peak_speed,
        final_supported_s=final_support,final_coupon_displacement_m=float(np.linalg.norm(final-initial_coupon)),
        painted_face_contacts=sorted([list(p) for p in paint]),dynamic_full_robot_pickup_qualified=False)
    (out/'review.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ['checks','passed_component','completed_seconds',
        'maximum_coupon_lift_m','unsupported_tool_hold_s','maximum_coupon_penetration_m',
        'final_coupon_displacement_m','painted_face_contacts','controller_failure']},indent=2))


if __name__=='__main__':main()
