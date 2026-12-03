"""Native visual pickup, carrying posture and GR00T transport in one actor."""
import argparse
import json
from pathlib import Path
import pickle
import sys

import mujoco
import numpy as np

from groot_payload_controller import GrootPayloadController
from pickup_transport_actor import ToolActor as PickupTransport


class ToolActor(PickupTransport):
    def __init__(self, model, prior):
        super().__init__(model, prior)
        self.groot_request=prior['groot_loaded_transport']
        self.groot=None;self.groot_started=None;self.preceding_events=[]
        self.arrival_request=prior.get('carrying_station_arrival')
        self.arrival=None;self.arrival_started=None;self.arrival_events=[]
        self.arm_request=prior.get('carrying_station_arm')
        self.arm=None;self.arm_started=None;self.arm_events=[]
        self.stand_request=prior.get('carrying_station_stand')
        self.stand=None;self.stand_started=None;self.stand_events=[]
        self.rim_request=None if self.stand_request is None else self.stand_request.get('sample_approach')
        self.rim_memory=None;self.rim_event=None;self.rim_wait_started=None
        self.sample_approach=None;self.sample_started=None;self.sample_events=[]
        self.sample_cycle=None;self.sample_cycle_started=None;self.sample_cycle_events=[]
        if self.rim_request is not None:self.fields=set(self.fields)|{'sample_head_rgb','sample_head_depth'}
        self.arm_prior=prior
        self.policy_directory=Path(prior['groot_policy_directory'])

    def observe_rim(self,obs):
        from observed_rim_planning import observed_memory
        from retained_rim_observation import RetainedRimObservation
        import trimesh
        now=float(obs['time_s'])
        if self.rim_wait_started is None:self.rim_wait_started=now
        if now-self.rim_wait_started>1.:
            raise RuntimeError('Native RGB-D did not resolve the specimen and both tool tips before the observation deadline')
        if obs['sample_head_depth'] is None:return False
        if obs['head_depth'] is None:raise ValueError('Rim images require a simultaneous map-depth frame')
        shape=Path(self.arm_prior.get('tool_shape_path','/model/known_objects/tool_shape.glb'))
        scene=trimesh.load(shape,force='scene',process=False)
        observer=RetainedRimObservation(self.m,self.arm_prior,scene,self.rim_request['worktop_geom'])
        result,_,_,_=observer.detect(self.arm.d,obs['sample_head_rgb'],obs['sample_head_depth'])
        if not result['distal_observation']['both_visible'] or not result['specimen_observation']['candidate_found']:return False
        self.rim_memory=observed_memory(result)
        self.rim_event=dict(kind='sensor_based_rim_observation',time_s=now,observation=result,
            memory=self.rim_memory,plant_reset=False,object_pose_input=False)
        return True

    def sample_update(self,obs,preceding_torque,events):
        from retained_sample_approach import RetainedSampleApproach
        now=float(obs['time_s'])
        if self.sample_approach is None:
            if self.rim_memory is None:raise RuntimeError('Sample approach requires an observation from the same episode')
            self.sample_approach=RetainedSampleApproach(self.m,self.stand.d,preceding_torque,
                self.arm_prior,self.mesh,self.rim_memory,self.rim_request)
            self.sample_started=now;self.sample_events=list(events)
        packet={k:obs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        packet.update(time_s=now-self.sample_started,depth=obs['head_depth'])
        torque=self.sample_approach.torque(packet);complete=self.sample_approach.finished
        self.phase='finished' if complete else 'sample_'+self.sample_approach.stage+'_approach'
        events=list(self.sample_events)+[dict(e,time_s=e['time_s']+self.sample_started) for e in self.sample_approach.events]
        if complete and self.rim_request.get('retained_cycle') is not None:
            return self.cycle_update(obs,torque,events)
        if complete:events.append(dict(phase='finished',time_s=now,tool_return_credited=False,sample_pickup_credited=False))
        return dict(torque=torque,error=None,failure=None,phase=self.phase,complete=complete,
            events=events,hold_phase_entered=True,tool_return_credited=False,
            accepted_tool_frames=len(self.poses),groot_started_s=self.groot_started)

    def cycle_update(self,obs,preceding_torque,events):
        from observed_rim_alignment import infer_alignment
        from observed_rim_return import ObservedRimReturn
        now=float(obs['time_s'])
        if self.sample_cycle is None:
            request=self.rim_request['retained_cycle'];own=self.sample_approach.d
            shape=Path(self.arm_prior.get('tool_shape_path','/model/known_objects/tool_shape.glb'))
            alignment=infer_alignment(self.rim_event['observation'],shape,
                own.site('right_wrist_reference').xmat.reshape(3,3),request['planar_flexure_prior'])
            actor_type=ObservedRimReturn
            if request.get('load_gated_release'):
                from load_gated_rim_return import LoadGatedRimReturn
                actor_type=LoadGatedRimReturn
            if request.get('load_gated_lift'):
                from grasp_gated_rim_return import GraspGatedRimReturn
                actor_type=GraspGatedRimReturn
            cycle_prior=self.arm_prior
            if request.get('retained_grip_profile') is not None:
                cycle_prior=dict(self.arm_prior,retained_grip_profile=request['retained_grip_profile'])
            self.sample_cycle=actor_type(self.m,own,preceding_torque,cycle_prior,self.rim_memory,None,
                worktop_geom=self.rim_request['worktop_geom'],return_clearance_m=request['return_clearance_m'],
                grip_feedback=True,rim_inset_m=request['rim_inset_m'],lift_start_s=17.,
                closure_wrist_rise_m=request['closure_wrist_rise_m'],grip_gain=request['grip_gain'],
                closed_thumb_target_n=request.get('closed_thumb_target_n',3.3),
                closure_wrist_advance_m=request.get('closure_wrist_advance_m',0.),plane_alignment=alignment)
            self.sample_cycle_started=now
            self.sample_cycle_events=list(events)+[dict(kind='sensor_based_sample_cycle_handoff',time_s=now,
                request=request,alignment=alignment,schedule_s=self.sample_cycle.schedule(),
                plant_reset=False,object_pose_input=False)]
        relative=now-self.sample_cycle_started
        packet={k:obs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        packet.update(time_s=relative,depth=obs['head_depth'])
        torque=self.sample_cycle.torque(packet)
        if obs['sample_head_depth'] is not None:
            self.sample_cycle.observe_sample(relative,dict(head_rgb=obs['sample_head_rgb'],head_depth=obs['sample_head_depth']))
        complete=self.sample_cycle.finished;self.phase='finished' if complete else 'sample_rim_cycle'
        events=list(self.sample_cycle_events)+[dict(e,kind='sensor_based_held_sample_observation',time_s=e['time_s']+self.sample_cycle_started)
            for e in self.sample_cycle.observation_events]
        events.extend(dict(e,kind='sensor_based_release_feedback',time_s=e['time_s']+self.sample_cycle_started)
            for e in getattr(self.sample_cycle,'release_events',[]))
        events.extend(dict(e,kind='sensor_based_grasp_feedback',time_s=e['time_s']+self.sample_cycle_started)
            for e in getattr(self.sample_cycle,'grasp_events',[]))
        if complete:events.append(dict(phase='finished',time_s=now,tool_return_credited=False,sample_operation_pending_independent_review=True))
        return dict(torque=torque,error=None,failure=None,phase=self.phase,complete=complete,events=events,
            sample_rgbd_requested=self.sample_cycle.wants_sample_image(relative+.001),
            hold_phase_entered=True,tool_return_credited=False,accepted_tool_frames=len(self.poses),groot_started_s=self.groot_started)

    def stand_update(self,obs,preceding_torque,events):
        from carry_station_localization import localize_station
        from held_stance_transition import HeldStanceTransition
        now=float(obs['time_s'])
        packet={k:obs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        packet.update(time_s=0.,depth=None)
        if self.stand is None:
            if obs['head_depth'] is None:
                self.phase='station_stand_localize'
                return dict(torque=preceding_torque,error=None,failure=None,phase=self.phase,
                    complete=False,events=events,hold_phase_entered=True,tool_return_credited=False)
            own,record=localize_station(self.m,packet,obs['head_depth'],self.arm.d.qpos[:2])
            self.stand=HeldStanceTransition(self.m,own,preceding_torque,self.arm_prior,self.mesh,self.stand_request)
            self.stand_started=now
            self.stand_events=list(events)+[dict(kind='sensor_based_station_stand_handoff',time_s=now,
                plant_reset=False,object_pose_input=False,localization=record,plan=self.stand.plan_evidence)]
        packet.update(time_s=now-self.stand_started,depth=obs['head_depth'])
        torque=self.stand.torque(packet);complete=self.stand.finished
        if complete and getattr(self,'rim_request',None) is not None:
            return self.sample_update(obs,torque,list(self.stand_events))
        self.phase='finished' if complete else 'station_work_stance'
        events=list(self.stand_events)
        if complete:events.append(dict(phase='finished',time_s=now,tool_return_credited=False))
        return dict(torque=torque,error=None,failure=None,phase=self.phase,complete=complete,
            events=events,hold_phase_entered=True,tool_return_credited=False,
            accepted_tool_frames=len(self.poses),groot_started_s=self.groot_started)

    def arm_update(self,obs,preceding_torque,events):
        from carry_station_localization import localize_station
        from held_arm_planning import screen_paths
        from held_arm_approach import HeldArmApproach
        now=float(obs['time_s'])
        packet={k:obs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        packet.update(time_s=0.,depth=None)
        if self.arm is None:
            if obs['head_depth'] is None:
                self.phase='station_arm_localize'
                return dict(torque=preceding_torque,error=None,failure=None,phase=self.phase,
                    complete=False,events=events,hold_phase_entered=True,tool_return_credited=False)
            own,record=localize_station(self.m,packet,obs['head_depth'],self.arrival.d.qpos[:2])
            height=float(self.arm_request['height_above_target_m'])
            target=self.arm_request['authored_wrist_pose']
            roll=self.arm_request['inspection_roll_degrees'];joint_space=False
            if self.arm_request.get('restore_pre_alignment_orientation'):
                from scipy.spatial.transform import Rotation
                alignment=getattr(self.groot,'alignment',None)
                if alignment is None:raise RuntimeError('Inspection restoration requires the executed carrying alignment')
                original=np.asarray(alignment.evidence['original_wrist_in_pelvis_rotation'])
                rotation=own.body('pelvis').xmat.reshape(3,3)@original
                tool_axis=rotation@np.linalg.inv(self.arm_prior['grasp_geometry']['source_tool_from_wrist'])[:3,0]
                rotation=Rotation.from_rotvec(np.radians(roll)*tool_axis).as_matrix()@rotation
                target=np.r_[np.asarray(target)[:3],Rotation.from_matrix(rotation).as_quat(scalar_first=True)]
                roll=None;joint_space=True
            paths,rows=screen_paths(self.m,own,self.arm_prior,self.mesh,target,
                heights=[height],inspection_roll_degrees=roll,joint_space=joint_space)
            key=f'{height:.3f}'
            if key not in paths:raise RuntimeError('Observed arrival has no clear inspection arm path: '+str(rows[0]['failure']))
            self.arm=HeldArmApproach(self.m,own.qpos.copy(),own.qvel.copy(),preceding_torque,None,
                key,self.tool_mass,self.tool_com,motion_seconds=self.arm_request['motion_seconds'],authored_path=paths[key])
            final=mujoco.MjData(self.m);final.qpos[:]=paths[key][-1];mujoco.mj_forward(self.m,final)
            wrist=final.site('right_wrist_reference')
            self.arm_started=now
            self.arm_events=list(events)+[dict(kind='sensor_based_station_arm_handoff',time_s=now,
                plant_reset=False,object_pose_input=False,localization=record,request=self.arm_request,
                screened_states=len(paths[key]),target_position_m=wrist.xpos.tolist(),
                target_rotation_matrix=wrist.xmat.reshape(3,3).tolist())]
        packet['time_s']=now-self.arm_started
        torque=self.arm.torque(packet);complete=self.arm.finished
        if complete and getattr(self,'stand_request',None) is not None:
            events=list(self.arm_events)
            if getattr(self,'rim_request',None) is not None:
                if self.rim_memory is None and not self.observe_rim(obs):
                    self.phase='station_rim_observe'
                    return dict(torque=torque,error=None,failure=None,phase=self.phase,complete=False,
                        events=events,hold_phase_entered=True,tool_return_credited=False)
                events.append(self.rim_event)
            return self.stand_update(obs,torque,events)
        self.phase='finished' if complete else 'station_arm_inspection'
        events=list(self.arm_events)
        if complete:events.append(dict(phase='finished',time_s=now,tool_return_credited=False))
        return dict(torque=torque,error=None,failure=None,phase=self.phase,complete=complete,
            events=events,hold_phase_entered=True,tool_return_credited=False,
            accepted_tool_frames=len(self.poses),groot_started_s=self.groot_started)

    def arrival_update(self,obs,preceding_torque,events):
        from carry_station_localization import localize_station,station_route
        from payload_station_controller import PayloadStationController
        now=float(obs['time_s'])
        if self.arrival is None and self.arrival_request.get('prepare_carried_arm_entry'):
            from station_entry_tuck import advance
            ready,preceding_torque,events,response=advance(self,obs,preceding_torque,events)
            if not ready:
                self.phase=response['phase'];return response
        packet={k:obs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        packet.update(time_s=0.,depth=None)
        if self.arrival is None:
            if obs['head_depth'] is None:
                self.phase='station_localize'
                return dict(torque=preceding_torque,error=None,failure=None,phase=self.phase,
                    complete=False,events=events,hold_phase_entered=True,tool_return_credited=False)
            seed=(self.entry_arm.d.qpos[:2] if getattr(self,'entry_arm',None) is not None else self.groot.navigation.position)
            own,record=localize_station(self.m,packet,obs['head_depth'],seed)
            route=station_route(self.m,own,self.arrival_request)
            self.arrival=PayloadStationController(self.m,own.qpos.copy(),own.qvel.copy(),
                preceding_torque,route,self.tool_mass,self.tool_com,
                protect_retained_wrist=bool(self.arrival_request.get('prepare_carried_arm_entry')))
            self.arrival_started=now
            self.arrival_events=list(events)+[dict(kind='sensor_based_station_arrival_handoff',
                time_s=now,plant_reset=False,object_pose_input=False,localization=record,route=route)]
        packet['time_s']=now-self.arrival_started
        torque=self.arrival.torque(packet);walker=self.arrival.walker
        complete=bool(walker.finished and packet['time_s']-walker.parking_time>=2.)
        if not complete and packet['time_s']>self.arrival_request.get('timeout_s',180.):
            raise RuntimeError('Fine station arrival exceeded its declared duration')
        self.phase='finished' if complete else 'station_arrival'
        events=self.arrival_events+[dict(e,time_s=e['time_s']+self.arrival_started) for e in walker.events]
        if complete and self.arm_request is not None:return self.arm_update(obs,torque,events)
        if complete:events.append(dict(phase='finished',time_s=now,tool_return_credited=False))
        return dict(torque=torque,error=None,failure=None,phase=self.phase,complete=complete,
            events=events,hold_phase_entered=True,tool_return_credited=False,
            accepted_tool_frames=len(self.poses),groot_started_s=self.groot_started)

    def update(self, obs):
        if set(obs)!=self.fields:raise ValueError('Unexpected sensor fields')
        now=float(obs['time_s'])
        if getattr(self,'sample_cycle',None) is not None:return self.cycle_update(obs,None,None)
        if getattr(self,'sample_approach',None) is not None:return self.sample_update(obs,None,None)
        if self.stand is not None:return self.stand_update(obs,None,None)
        if self.arm is not None:return self.arm_update(obs,None,None)
        if self.arrival is not None:return self.arrival_update(obs,None,None)
        if getattr(self,'entry_arm',None) is not None:return self.arrival_update(obs,None,None)
        if self.groot is None:
            response=super().update(obs)
            if response.get('failure') or response.get('error') or self.loaded is None or now-self.loaded_started<8.:
                return response
            packet={k:obs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
            packet.update(time_s=0.,depth=None)
            route=self.groot_request.get('navigation_request')
            origin=self.loaded.d.qpos[:2].copy() if route is not None else None
            controller=GrootPayloadController;alignment_kwargs={}
            if self.groot_request.get('arm_alignment') is not None:
                from groot_alignment_controller import AlignedGrootPayloadController
                controller=AlignedGrootPayloadController
                alignment_kwargs=dict(alignment_request=self.groot_request['arm_alignment'],alignment_prior=self.arm_prior)
            self.groot=controller(self.m,self.policy_directory,packet,response['torque'],
                backward_speed=self.groot_request['backward_speed_m_s'],duration=self.groot_request['duration_s'],
                handoff_seconds=self.groot_request.get('handoff_seconds',2.),
                heading_gain=self.groot_request.get('heading_gain',1.2),
                navigation_request=route,initial_map_xy=origin,
                heading_integral_gain=self.groot_request.get('heading_integral_gain',0.),
                contact_point_odometry=self.groot_request.get('contact_point_odometry',False),
                settle_position_feedback=self.groot_request.get('settle_position_feedback',False),
                stationary_support=self.groot_request.get('stationary_support',False),
                stationary_heading_target=self.groot_request.get('stationary_heading_target',False),**alignment_kwargs)
            self.groot_started=now
            self.preceding_events=list(response['events'])
            self.preceding_events.append(dict(kind='sensor_based_groot_loaded_handoff',time_s=now,
                request=self.groot_request,plant_reset=False,**self.groot.handoff))
            if route is not None:
                self.preceding_events[-1].update(estimated_origin_xy_m=origin.tolist(),
                    route=self.groot.navigation.goals,origin_source='Preceding encoder/IMU stance estimate')
        packet={k:obs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        packet.update(time_s=now-self.groot_started,depth=None)
        torque=self.groot.torque(packet)
        alignment_event=getattr(self.groot,'alignment_event',None)
        if alignment_event is not None and not any(e.get('kind')==alignment_event['kind'] for e in self.preceding_events):
            self.preceding_events.append(dict(alignment_event,time_s=alignment_event['time_s']+self.groot_started))
        navigation=self.groot.navigation
        complete=(bool(navigation.finished) if navigation is not None
            else packet['time_s']>=self.groot_request['duration_s']-1e-8)
        if not complete and packet['time_s']>=self.groot_request['duration_s']:
            raise RuntimeError('Continuous carrying route exceeded its declared duration')
        self.phase='finished' if complete else 'groot_loaded_transport'
        events=list(self.preceding_events)
        if navigation is not None:
            events.extend(dict(e,time_s=e['time_s']+self.groot_started) for e in navigation.events)
            if self.groot.parking is not None:
                events.extend(dict(e,time_s=e['time_s']+self.groot_started) for e in self.groot.parking.events)
        if complete and self.arrival_request is not None:
            return self.arrival_update(obs,torque,events)
        if complete:events.append(dict(phase='finished',time_s=now,tool_return_credited=False))
        return dict(torque=torque,error=None,failure=None,phase=self.phase,complete=complete,
            events=events,hold_phase_entered=True,accepted_tool_frames=len(self.poses),
            tool_return_credited=False,groot_started_s=self.groot_started)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model',required=True);p.add_argument('--prior',default='/model/policy/tool_prior.json')
    a=p.parse_args();actor=ToolActor(mujoco.MjModel.from_xml_path(a.model),json.loads(Path(a.prior).read_text()))
    while True:
        try:packet=pickle.load(sys.stdin.buffer)
        except EOFError:break
        try:response=actor.update(packet)
        except Exception as error:
            response=dict(torque=np.zeros(actor.m.nu),error=str(error),phase=actor.phase)
            if actor.groot is not None and actor.groot.navigation is not None:
                nav=actor.groot.navigation
                response['navigation_diagnostic']=dict(phase=nav.phase,index=nav.index,
                    estimated_xy_m=nav.position.tolist(),estimated_velocity_m_s=nav.velocity.tolist(),
                    goal=nav.goals[min(nav.index,len(nav.goals)-1)],controller_clock_s=nav.last_time,
                    parking_weight=None if actor.groot.parking is None else actor.groot.parking.weight)
        pickle.dump(response,sys.stdout.buffer,protocol=5);sys.stdout.buffer.flush()
        if response['error']:break


if __name__=='__main__':main()
