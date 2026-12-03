"""Follow an active RGB-D inspection with production stance/sample controllers.

All transitions use the live preceding own-state estimate and torque. The
native plant is owned by the caller and is never reset by this controller.
This diagnostic adapter does not qualify the source episode's earlier route.
"""
from pathlib import Path

import numpy as np
import trimesh

from observed_distal_surfaces import ObservedSurfaceDistalObservation
from observed_rim_planning import observed_memory
from pickup_groot_actor import ToolActor
from retained_rim_observation import RetainedRimObservation


class ActiveInspectionSampleSuffix:
    def __init__(self, model, inspection, prior, shape, request):
        self.m=model;self.inspection=inspection;self.stand_request=request
        self.shape=Path(shape);self.prior=dict(prior,tool_shape_path=str(shape))
        self.scene=trimesh.load(shape,force='scene',process=False)
        self.request=request['sample_approach'];self.actor=None
        self.finished=False;self.stage='active_tool_inspection';self.events=[]
        self.sample_rgbd_requested=False;self.observation=None;self.observation_points=None
        self.observation_pixels=None;self.observation_inputs=None
        self.opening_request=self.request.get('open_tool_before_observation')
        self.opening_started=None;self.preparation_started=0.;self.observation_wait_started=None
        self.preparation_events=[]
        self.duration=inspection.duration+1.+request['motion_seconds']+4.+\
            self.request['work_motion_seconds']+self.request['hover_motion_seconds']+8.+62.
        settling=self.request['retained_cycle'].get('load_settling')
        if settling is not None:self.duration+=float(settling['deadline_s'])-25.
        if self.opening_request is not None:
            self.duration+=float(self.opening_request['load_settling']['deadline_s'])+1.

    @property
    def d(self):
        if self.actor is None:return self.inspection.d
        a=self.actor
        for controller in [a.sample_cycle,a.sample_approach,a.stand]:
            if controller is not None:return controller.d
        return self.inspection.d

    @property
    def cycle(self):return None if self.actor is None else self.actor.sample_cycle

    def torque(self, packet, images=None):
        now=float(packet['time_s'])
        if self.actor is None:
            torque=self.inspection.torque(dict(packet,time_s=now-self.preparation_started))
            self.sample_rgbd_requested=(self.inspection.finished if self.opening_started is not None
                else now>=self.inspection.duration-1.)
            if not self.inspection.finished:return torque
            if self.opening_request is not None and self.opening_started is None:
                from retained_tool_opening import RetainedToolOpening
                preceding=self.inspection
                self.inspection=RetainedToolOpening(self.m,preceding.d,torque,self.prior,
                    self.opening_request,self.request['retained_cycle'])
                preceding.close();self.opening_started=now;self.preparation_started=now
                self.stage='retained_tool_opening';self.sample_rgbd_requested=False
                self.preparation_events.append(dict(kind='sensor_based_retained_tool_opening',time_s=now,
                    request=self.opening_request,plant_reset=False,object_pose_input=False))
                return self.inspection.torque(dict(packet,time_s=0.))
            if self.observation_wait_started is None:self.observation_wait_started=now
            if now-self.observation_wait_started>1.:
                raise RuntimeError('Active inspection did not resolve both tips and specimen')
            if images is None:return torque
            observer=RetainedRimObservation(self.m,self.prior,self.scene,self.request['worktop_geom'])
            observer.distal=ObservedSurfaceDistalObservation(self.scene,self.request['retained_cycle']['planar_flexure_prior'])
            result,points,pixels,_=observer.detect(self.inspection.d,images['head_rgb'],images['head_depth'],robust_depth_edges=True)
            if not result['distal_observation']['both_visible'] or not result['specimen_observation']['candidate_found']:
                return torque
            memory=observed_memory(result)
            if self.opening_request is not None:
                tips=np.asarray(memory['observed_tip_positions_in_wrist_m'])
                gap=float(np.linalg.norm(tips[1]-tips[0]))
                if gap<float(self.opening_request['minimum_observed_gap_m']):
                    raise RuntimeError('Observed tweezer gap is too narrow for specimen insertion')
                self.preparation_events.append(dict(kind='sensor_based_open_tool_observation',time_s=now,
                    observed_tip_gap_m=gap,load_gate=self.inspection.settled_gate.last,
                    plant_reset=False,object_pose_input=False,sample_grasp_qualified=False))
            self.observation=result;self.observation_points=points;self.observation_pixels=pixels
            self.observation_inputs=dict(**images,map_head_depth=packet['depth'],
                estimated_xy_m=self.inspection.d.qpos[:2].copy(),
                **{k:packet[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']})
            actor_type=ToolActor
            if self.request['retained_cycle'].get('load_settling') is not None:
                from settled_grasp_gate import SettledCycleToolActor
                actor_type=SettledCycleToolActor
            if self.request['retained_cycle'].get('load_balance') is not None:
                if self.request['retained_cycle'].get('load_settling') is None:
                    raise ValueError('Balanced closing requires the declared settling gate')
                from gravity_balanced_grip import GravityBalancedCycleToolActor
                actor_type=GravityBalancedCycleToolActor
            if self.request['retained_cycle'].get('closure_centering') is not None:
                if self.request['retained_cycle'].get('load_balance') is None:
                    raise ValueError('Closure centering requires the public gravity/load reference')
                from centered_grip_cycle import CenteredCycleToolActor
                actor_type=CenteredCycleToolActor
            if self.request['retained_cycle'].get('wrench_balance') is True:
                if self.request['retained_cycle'].get('load_balance') is None:
                    raise ValueError('Wrench policy requires the public gravity/load reference')
                from wrench_sample_actor import WrenchSampleActor
                actor_type=WrenchSampleActor
            if self.request['retained_cycle'].get('adaptive_completion') and not self.request['retained_cycle'].get('wrench_balance'):
                raise ValueError('Adaptive completion requires the declared wrench-cycle factory')
            a=actor_type.__new__(actor_type);self.actor=a
            a.m=self.m;a.arm_prior=self.prior;a.mesh=self.scene.to_geometry()
            a.arm=self.inspection;a.stand_request=self.stand_request;a.rim_request=self.request
            a.rim_memory=memory
            a.rim_event=dict(kind='sensor_based_active_rim_observation',time_s=now,observation=result,
                memory=memory,plant_reset=False,object_pose_input=False)
            a.stand=None;a.stand_started=None;a.stand_events=[]
            a.sample_approach=None;a.sample_started=None;a.sample_events=[]
            a.sample_cycle=None;a.sample_cycle_started=None;a.sample_cycle_events=[]
            a.poses=[];a.groot_started=None
            preceding=torque;events=self.preparation_events+[a.rim_event]
        else:preceding=None;events=None
        obs={k:packet[k] for k in ['time_s','joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        obs.update(head_depth=packet['depth'],sample_head_rgb=None,sample_head_depth=None)
        if images is not None:obs.update(sample_head_rgb=images['head_rgb'],sample_head_depth=images['head_depth'])
        a=self.actor
        if a.sample_cycle is not None:response=a.cycle_update(obs,None,None)
        elif a.sample_approach is not None:response=a.sample_update(obs,None,None)
        else:response=a.stand_update(obs,preceding,events)
        self.events=response['events'];self.stage=response['phase'];self.finished=response['complete']
        self.sample_rgbd_requested=response.get('sample_rgbd_requested',False)
        return response['torque']

    def close(self):
        self.inspection.close()
        if self.actor is not None:
            for controller in [self.actor.stand,self.actor.sample_approach,self.actor.sample_cycle]:
                if controller is not None:controller.close()
