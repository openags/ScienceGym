"""Live reopening and reference recovery after the robot returns to the bay.

Geometry planning uses a private scene copy and explicit instrument priors.
Execution uses own-robot state and joint motors; the passive reference is never
attached, moved by a state assignment, or restored from a recorded checkpoint.
"""
import json
from pathlib import Path

import mujoco
import numpy as np

from cover_opening_controller import CoverOpeningController
from device_contact_scope import sha
from empty_hand_handoff import plan
from ftir_process_adapter import NativeInstrumentAdapter
from motor_handoff_controller import MotorHandoffController
from partial_trajectory import PartialTrajectory
from reference_controller import ReferenceRetrievalController,make_recipe

HERE=Path(__file__).resolve().parent
MODULES=[Path(__file__).name,'empty_hand_handoff.py','cover_opening_controller.py',
    'motor_handoff_controller.py','reference_controller.py','balance.py','conic_balance.py',
    'dex3_ftir_hand.py','ftir_hand.py','device_contact_scope.py','ftir_mount_audit.py',
    'ftir_process_adapter.py','ftir_process.py','partial_trajectory.py']
SOURCE_BYTES={n:(HERE/n).read_bytes() for n in MODULES}


def execute(state,out,cm,qmap,contract):
    m,d=state['model'],state['data'];process=state['process'];audit=state['mount_audit']
    setup=state['setup'];adapter=NativeInstrumentAdapter(m)
    source=state['source_run'];rc=json.loads((source/'reference_contract.json').read_text())
    oc=json.loads((source/'opening_contract.json').read_text());screen=json.loads((source/'opening_screen.json').read_text())
    paths=dict(np.load(source/'controller_paths.npz'))
    vmap=[]
    for j in range(cm.njnt):
        joint=m.joint(cm.joint(j).name)
        width=6 if cm.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
        vmap.extend(range(joint.dofadr[0],joint.dofadr[0]+width))
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floor_names=[x['geom'] for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}]
    floors={m.geom(n).id for n in floor_names};robot={m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:robot.add(b)
    robot_geom=np.isin(m.geom_bodyid,list(robot));ref=m.body('pike_reference').id;cup=m.body('pike_reference_cap').id
    relevant=robot_geom|(m.geom_bodyid==ref)
    reference_fingers={m.body(n).id for n in contract['reference_finger_bodies']}
    opening_fingers={m.body(n).id for n in contract['opening_finger_bodies']}
    opening_parts={m.geom(n).id for n in contract['opening_intended_parts']}
    qa=m.jnt_qposadr[m.actuator_trnid[:,0]];ranges=m.jnt_range[m.actuator_trnid[:,0]]
    rows=[];controls=[];phase_rows=[];timesteps=[];events=[];violations=[];plans=[]
    peaks=dict(other=0.,intended=0.,sole=0.,finger_force=0.,cover_force=0.,joint=0.,tilt=0.,drop=0.)
    force=np.zeros(6);cup_tail=[];return_hold=0.;failure=None;completed=[]
    elapsed_us=round(float(d.time)*1e6)
    root_z=float(contract['initial_qpos'][2]);publication=-2.
    prior=mujoco.MjData(m);prior.qpos[:]=contract['initial_qpos'];mujoco.mj_kinematics(m,prior)
    cup_reference_position=prior.body(ref).xpos.copy()
    source_dir=out/'recovery_source';source_dir.mkdir()
    for name,content in SOURCE_BYTES.items():(source_dir/name).write_bytes(content)
    contract.update(reference_recovery_continuation=True,
        recovery_source_sha256={n:sha(source_dir/n) for n in SOURCE_BYTES})
    for stage in ['reopen_handoff','reopen','retrieval_handoff','retrieve_reference']:
        if failure:break
        if stage in ['reopen_handoff','retrieval_handoff']:
            target=np.array(oc['initial_qpos']) if stage=='reopen_handoff' else d.qpos.copy()
            if stage=='retrieval_handoff':target[qmap]=paths['closing_bridge'][0]
            path,review=plan(m,d.qpos,target,floor_names)
            prefix=out/(stage+'_plan');np.savez_compressed(str(prefix)+'.npz',qpos=path)
            review['path_sha256']=sha(str(prefix)+'.npz')
            Path(str(prefix)+'.json').write_text(json.dumps(review,indent=2)+'\n')
            plans.append(dict(stage=stage,review_sha256=sha(str(prefix)+'.json'),passed=review['passed_geometry']))
            if not review['passed_geometry']:
                failure=stage+' has no clear path from the actual returned state';break
            actor=MotorHandoffController(cm,d.qpos[qmap],path[:,qmap]);duration=actor.duration
        elif stage=='reopen':
            actor=CoverOpeningController(cm,d.qpos[qmap],paths['opening'],screen,oc)
            duration=oc['planned_duration_s']
        else:
            actor=ReferenceRetrievalController(cm,d.qpos[qmap],paths['reference_approach'],make_recipe(rc),
                paths['reference_transfer'],np.array(rc['initial_qpos'])[qmap])
            duration=rc['planned_duration_s']-actor.time_origin
        begin_us=((elapsed_us+999)//1000)*1000
        end_us=begin_us+int(np.ceil(duration*1000))*1000
        contract['phases'][-1]['end_s']=begin_us/1e6
        contract['phases'].append(dict(name=stage,begin_s=begin_us/1e6,end_s=end_us/1e6))
        phase_index=len(contract['phases'])-1
        if stage=='retrieve_reference':
            contract['numerical_timestep_schedule'].append(dict(name='returned_reference_retrieval',
                begin_us=begin_us,end_us=end_us,timestep_s=.00005))
            contract['retrieval_controller_time_origin_s']=float(actor.time_origin)
        contract['planned_duration_s']=end_us/1e6
        (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
        stage_contract=out/(stage+'_partial_contract.json')
        stage_contract.write_bytes((out/'contract.json').read_bytes())
        journal=PartialTrajectory(out/(stage+'_partial_trace'),sha(stage_contract))
        first_control=len(controls);first_sample=len(rows)
        next_journal_time=float(d.time)+5.
        def flush_stage():
            journal.flush(rows[first_sample:],controls[first_control:],timesteps[first_control:],
                phase_rows[first_sample:],[-1]*(len(controls)-first_control),[],d.time)
        events.append(dict(time_s=begin_us/1e6,phase=stage,plant_reset=False))
        while elapsed_us<end_us:
            active=elapsed_us>=begin_us;control_tick=elapsed_us%1000==0
            dt=.00005 if stage=='retrieve_reference' and active else .0002
            m.opt.timestep=dt
            if active and control_tick:
                try:d.ctrl[:]=actor.torque(d.qpos[qmap],d.qvel[vmap],float(d.time)-begin_us/1e6)
                except (ValueError,RuntimeError) as error:failure=str(error);break
            controls.append(d.ctrl.copy());timesteps.append(dt);mujoco.mj_step(m,d)
            if control_tick:
                rows.append(np.r_[d.time,d.qpos,d.qvel]);phase_rows.append(phase_index if active else phase_index-1)
            loads={b:0. for b in reference_fingers};cover_load=0.;held=supported=False
            for ci in np.flatnonzero(np.any(relevant[d.contact.geom],axis=1)):
                contact=d.contact[int(ci)];g=list(map(int,contact.geom));bodies=set(map(int,m.geom_bodyid[g]))
                parts=[m.geom(n).name for n in g];mujoco.mj_contactForce(m,d,int(ci),force)
                if ref in bodies and force[0]>.001:
                    held|=bool(reference_fingers.intersection(bodies));supported|=cup in bodies
                    if 'pike_reference_optical_face' in parts:failure='Optical face touched during retrieval'
                    for body in reference_fingers.intersection(bodies):loads[body]+=float(force[0])
                sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
                cover_touch=stage=='reopen' and active and bool(opening_parts.intersection(g)) and bool(opening_fingers.intersection(bodies))
                ref_touch=stage=='retrieve_reference' and active and 'pike_reference_holder' in parts and bool(reference_fingers.intersection(bodies))
                kind='sole' if sole else 'intended' if cover_touch or ref_touch else 'other'
                peaks[kind]=max(peaks[kind],-float(contact.dist))
                bound=.001 if sole else .00025 if cover_touch or ref_touch else .00002
                if contact.dist<-bound:violations.append(dict(time_s=float(d.time),parts=parts,depth_m=-float(contact.dist)))
                if cover_touch:cover_load+=max(0.,float(force[0]))
            peaks['finger_force']=max(peaks['finger_force'],max(loads.values()))
            peaks['cover_force']=max(peaks['cover_force'],cover_load)
            peaks['joint']=max(peaks['joint'],float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
            peaks['tilt']=max(peaks['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
            peaks['drop']=max(peaks['drop'],root_z-float(d.qpos[2]))
            if stage in ['retrieval_handoff','retrieve_reference'] and float(d.joint('nicolet_cover_hinge').qpos[0])>-.95:
                failure='Sample bay did not remain open during recovery'
            if elapsed_us%5000==0:
                observation=audit.observe(d);process.update(adapter.observe(d,setup=setup,mount=observation))
                if stage!='retrieve_reference' and not (observation.valid and observation.object_id=='pike_reference'):
                    failure='Reference installation changed before retrieval'
            if stage=='retrieve_reference' and active:
                t=actor.core.motion_time(float(d.time)-begin_us/1e6+actor.time_origin)
                schedule=rc['return_schedule']
                if schedule['return_begin_s']+1.<t<schedule['cup_settle_s'] and held and not supported:return_hold+=dt
                if t>schedule['cup_retreat_s']+2.:cup_tail.append(supported and not held)
            if violations or peaks['finger_force']>4. or peaks['cover_force']>4. or peaks['joint']>.01 or peaks['tilt']>.2 or peaks['drop']>.05 or np.any(d.warning.number):
                failure=failure or 'Recovery physical boundary violation'
            if np.any(d.qfrc_applied) or np.any(d.xfrc_applied):failure='Unexpected external force'
            elapsed_us+=round(dt*1e6)
            if float(d.time)>=next_journal_time:
                flush_stage();next_journal_time=float(d.time)+5.
            if failure:break
            if float(d.time)-publication>=2.:
                print(json.dumps(dict(time_s=float(d.time),phase=stage,maximum_finger_force_n=peaks['finger_force'])),flush=True);publication=float(d.time)
        flush_stage()
        if not failure:completed.append(stage)
    error=float(np.linalg.norm(d.body(ref).xpos-cup_reference_position))
    checks=dict(all_stages_completed=len(completed)==4 and failure is None,
        reference_carried=return_hold>1.,reference_protected=bool(cup_tail) and all(cup_tail),
        reference_returned=error<.002,contacts=not violations,
        background_preserved=bool(process.background) and len(process.receipts)==1)
    report=dict(scope=__doc__,passed=bool(all(checks.values())),checks=checks,failure=failure,peaks=peaks,
        completed_stages=completed,plans=plans,return_hold_s=return_hold,cup_support_samples=len(cup_tail),
        replacement_error_m=error,violations=violations[:10],qualified_complete_experiment=False)
    (out/'reference_recovery.json').write_text(json.dumps(report,indent=2)+'\n')
    return dict(controls=np.asarray(controls).reshape((-1,m.nu)),
        samples=np.asarray(rows).reshape((-1,1+m.nq+m.nv)),phases=np.asarray(phase_rows,dtype=int),
        timesteps=np.asarray(timesteps),events=events,report=report)
