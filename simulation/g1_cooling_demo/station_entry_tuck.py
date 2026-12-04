"""Sensor-only entry-arm preparation for the continuous pickup/carry actor."""
import numpy as np

from arrival_carry_clearance import plan
from carry_station_localization import localize_station
from held_arm_approach import HeldArmApproach


def advance(actor,obs,preceding_torque,events):
    """Return readiness, inherited torque/events and an optional live response."""
    now=float(obs['time_s'])
    packet={k:obs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
    packet.update(time_s=0.,depth=obs['head_depth'])
    if getattr(actor,'entry_arm',None) is None and not getattr(actor,'entry_checked',False):
        if obs['head_depth'] is None:
            return False,preceding_torque,events,dict(torque=preceding_torque,error=None,failure=None,
                phase='station_localize',complete=False,events=events,hold_phase_entered=True,tool_return_credited=False)
        own,localization=localize_station(actor.m,dict(packet,depth=None),obs['head_depth'],actor.groot.navigation.position)
        path,evidence=plan(actor.m,own,actor.arm_prior,actor.mesh,actor.arrival_request)
        if evidence['required'] and path is None:raise RuntimeError('No source-clear station entry arm posture')
        actor.entry_checked=True
        actor.entry_events=list(events)+[dict(kind='sensor_based_station_entry_arm_plan',time_s=now,
            localization=localization,plan=evidence,plant_reset=False,object_pose_input=False)]
        if path is None:return True,preceding_torque,actor.entry_events,None
        actor.entry_arm=HeldArmApproach(actor.m,own.qpos.copy(),own.qvel.copy(),preceding_torque,None,None,
            actor.tool_mass,actor.tool_com,authored_path=path,motion_seconds=12.,visual_map_feedback=True)
        actor.entry_started=now
    if getattr(actor,'entry_arm',None) is None:return True,preceding_torque,events,None
    packet['time_s']=now-actor.entry_started
    command=actor.entry_arm.torque(packet);events=actor.entry_events
    if actor.entry_arm.finished and obs['head_depth'] is not None:
        if not np.isfinite(command).all():raise RuntimeError('Nonfinite entry motor command')
        return True,command,events,None
    phase='station_entry_tuck' if not actor.entry_arm.finished else 'station_entry_localize'
    return False,command,events,dict(torque=command,error=None,failure=None,phase=phase,complete=False,
        events=events,hold_phase_entered=True,tool_return_credited=False,
        accepted_tool_frames=len(actor.poses),groot_started_s=actor.groot_started)
