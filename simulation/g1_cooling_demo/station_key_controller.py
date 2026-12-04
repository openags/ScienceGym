"""Walk to the FTIR controls, then observe and operate them without pose resets.

The declared starting station and route are priors. Only encoders, IMU and
native RGB-D enter the live controller. The stationary actor inherits the
walking estimate and its sole anchors, never the physical plant root pose.
Actual switch activation and instrument readiness are evaluated separately.
"""
import copy

import numpy as np

from dex3_ftir_actor import Dex3FTIRActor
from observations import robot_joints
from probe_station_step import EmptyHandWalker


class StationKeyController:
    fields = Dex3FTIRActor.fields

    def __init__(self, model, initial_qpos, route, key_setup):
        self.m = model
        self.route = copy.deepcopy(route)
        self.template = copy.deepcopy(key_setup)
        self.walk = EmptyHandWalker(model, initial_qpos,
                                   route[-1]['goal_xy_m'], route=route)
        self.actor = None
        self.phase = 'walk'
        self.events = []
        self.key_begin = None
        self.last_time = None
        self.handoff_setup = None

    def update(self, packet):
        if set(packet) != self.fields:
            raise ValueError('Station sequence accepts only native sensor fields')
        t = float(packet['time_s'])
        if self.last_time is not None and abs(t-self.last_time-.001)>1e-8:
            raise ValueError('Station sequence requires consecutive 1 ms packets')
        self.last_time = t
        if self.phase == 'walk':
            torque = self.walk.torque({k:v for k,v in packet.items() if k!='rgb'})
            walker = self.walk.walker
            if walker.finished and t-walker.parking_time>=2.:
                if np.linalg.norm(walker.d.qvel[:6])>=.03:
                    if t-walker.parking_time>8.:
                        raise RuntimeError('Walking-to-key handoff did not settle')
                else:
                    if not np.all(walker.estimate.support):
                        raise RuntimeError('Key operation requires two declared stance soles')
                    own = walker.d
                    setup = copy.deepcopy(self.template)
                    setup.update(root_qpos=own.qpos[:7].tolist(),
                        joints={self.m.joint(j).name:float(own.qpos[self.m.jnt_qposadr[j]])
                                for j in robot_joints(self.m)},
                        com_target_mode='initial', com_lowering_m=0.,
                        scope='Actual encoder/IMU terminal estimate of continuous station walking')
                    self.actor = Dex3FTIRActor(self.m, setup)
                    self.actor.estimate.anchors = walker.estimate.anchors.copy()
                    self.handoff_setup = setup
                    # This packet was already used by the walking controller.
                    # Start the new actor on the next native controller tick.
                    self.key_begin = t+.001
                    self.phase = 'keys'
                    self.events.append(dict(time_s=t,kind='walking_to_key_handoff',
                        estimated_root_m=own.qpos[:3].tolist(),
                        sole_anchors_m=walker.estimate.anchors.tolist(),
                        completed_steps=walker.steps,plant_reset=False,
                        source='encoders_IMU_and_declared_floor_stance_estimate'))
            return dict(torque=torque,error=None,policy_complete=False,
                        policy_failure=None,policy_state='walk_'+walker.phase,
                        active_key_label=None,completed_key_sequence=[])
        key_packet=dict(packet,time_s=t-self.key_begin)
        result=self.actor.update(key_packet)
        if result['policy_failure']:
            raise RuntimeError(result['policy_failure'])
        return result

    def record(self):
        return dict(route_events=self.walk.walker.events,
                    handoff_events=self.events,
                    key_events=[] if self.actor is None else self.actor.events,
                    accepted_key_observations=0 if self.actor is None else len(self.actor.observations),
                    last_key_detection=None if self.actor is None else self.actor.last_detection,
                    key_time_origin_s=self.key_begin,
                    key_setup_from_own_estimate=self.handoff_setup)
