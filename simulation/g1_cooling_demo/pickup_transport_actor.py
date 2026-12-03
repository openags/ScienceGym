"""Visual pickup followed by a sensor-driven loaded station route.

The source tray is observed by the pickup controller. The carrying controller
inherits its own estimated robot state and motor command in the same episode.
No plant pose, contact verdict, recorded terminal state, or attachment is used.
This component ends holding the tool; it does not credit tool return or sample
handling.
"""
import argparse
import json
from pathlib import Path
import pickle
import sys

import mujoco
import numpy as np

from carry_tool_actor import ToolActor as Pickup
from payload_station_controller import PayloadStationController


def materialize_route(request, origin):
    route = []
    if not request or request[0]['kind'] != 'walk' or request[-1]['kind'] != 'walk':
        raise ValueError('Loaded route must start and end with walking')
    for segment in request:
        if segment['kind'] == 'walk':
            offset = np.asarray(segment['goal_offset_xy_m'], dtype=float)
            step = float(segment.get('step_length_m', .06))
            if offset.shape != (2,) or not np.isfinite(offset).all() or not 0 < step <= .12:
                raise ValueError('Invalid relative waypoint')
            route.append(dict(kind='walk', goal_xy_m=(origin + offset).tolist(), step_length_m=step))
        elif segment['kind'] == 'turn':
            yaw = float(segment['relative_yaw_rad'])
            if not np.isfinite(yaw) or not 0 < abs(yaw) <= np.pi:
                raise ValueError('Invalid heading change')
            route.append(dict(kind='turn', relative_yaw_rad=yaw))
        else:
            raise ValueError('Unknown loaded route segment')
    return route


class ToolActor(Pickup):
    def __init__(self, model, prior):
        super().__init__(model, prior)
        self.request = prior['loaded_station_route']
        materialize_route(self.request, np.zeros(2))
        self.tool_mass = float(prior['known_tool_mass_kg'])
        self.tool_com = np.asarray(prior['known_tool_com_in_wrist_m'], dtype=float)
        self.carrying_com_height_change = float(prior.get('carrying_com_height_change_m', .015))
        self.carrying_wrist_height = float(prior.get('carrying_wrist_height_m', .30))
        if not 0 < self.tool_mass < .5 or self.tool_com.shape != (3,) or not np.isfinite(self.tool_com).all():
            raise ValueError('Invalid public tool inertial prior')
        self.loaded = None
        self.loaded_started = None
        self.loaded_route = None

    def update(self, obs):
        if set(obs) != self.fields:
            raise ValueError('Unexpected sensor fields')
        now = float(obs['time_s'])
        if self.loaded is None:
            response = super().update(obs)
            if self.failure or self.phase != 'carry_pause' or now - self.phase_started < .5:
                return response
            origin = np.mean([self.d.site(side + '_sole').xpos[:2] for side in ['left', 'right']], axis=0)
            self.loaded_route = materialize_route(self.request, origin)
            # self.d belongs to the isolated controller. It contains a stance
            # estimate made from encoders and IMU, never simulation truth.
            self.loaded = PayloadStationController(self.m, self.d.qpos.copy(),
                self.d.qvel.copy(), response['torque'], self.loaded_route,
                self.tool_mass, self.tool_com, carrying_posture=True,
                carrying_com_height_change=self.carrying_com_height_change,
                carrying_wrist_height=self.carrying_wrist_height)
            self.loaded.walker.estimate.anchors = self.estimate.anchors.copy()
            self.loaded_started = now
            self.events.append(dict(kind='sensor_based_loaded_route_handoff', time_s=now,
                estimated_origin_xy_m=origin.tolist(), route=self.loaded_route,
                plant_reset=False, object_pose_input=False))
        packet = {k: obs[k] for k in ['joint_position', 'joint_velocity', 'imu_quaternion', 'imu_gyro']}
        packet.update(time_s=now - self.loaded_started, depth=None)
        torque = self.loaded.torque(packet)
        walker = self.loaded.walker
        complete = bool(walker.finished and packet['time_s'] - walker.parking_time >= 2.)
        self.phase = 'finished' if complete else 'loaded_station_route'
        events = self.events + [dict(event, time_s=float(event['time_s']) + self.loaded_started)
                                for event in walker.events]
        if complete:
            events.append(dict(phase='finished', time_s=now, tool_return_credited=False))
        return dict(torque=torque, error=None, failure=None, phase=self.phase, complete=complete,
            events=events, hold_phase_entered=True, walk_steps=walker.steps,
            walk_phase=walker.phase, loaded_route_started_s=self.loaded_started,
            accepted_tool_frames=len(self.poses), tool_return_credited=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', required=True)
    parser.add_argument('--prior', default='/model/policy/tool_prior.json')
    args = parser.parse_args()
    actor = ToolActor(mujoco.MjModel.from_xml_path(args.model), json.loads(Path(args.prior).read_text()))
    while True:
        try:
            packet = pickle.load(sys.stdin.buffer)
        except EOFError:
            break
        try:
            response = actor.update(packet)
        except Exception as error:
            response = dict(torque=np.zeros(actor.m.nu), error=str(error))
        pickle.dump(response, sys.stdout.buffer, protocol=5)
        sys.stdout.buffer.flush()
        if response['error']:
            break


if __name__ == '__main__':
    main()
