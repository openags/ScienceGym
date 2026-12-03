"""Correct the carrying controller's map estimate from native head depth.

This boundary accepts only encoders, IMU, raw depth, the preceding estimated XY
and the public robot/static map. It never receives physical object/root poses.
The output belongs to a controller model; physical simulation state is untouched.
"""
import mujoco
import numpy as np

from map_localization import MapLocalization
from rolling_foot_odometry import RollingFootOdometry


def station_route(model, data, request):
    """Convert a public work pose into a settle, turn and short-step route."""
    goal=np.asarray(request['foot_center_xy_m'],dtype=float)
    target_yaw=float(request['heading_rad'])
    step=float(request.get('step_length_m',.04))
    if goal.shape!=(2,) or not np.isfinite(goal).all() or not np.isfinite(target_yaw) or not 0.<step<=.08:
        raise ValueError('Invalid precise station work pose')
    center=np.mean([data.site(s+'_sole').xpos[:2] for s in ['left','right']],axis=0)
    if np.linalg.norm(goal-center)>.4:
        raise ValueError('Precise arrival is limited to the final 40 cm')
    forward=data.body('pelvis').xmat.reshape(3,3)[:,0]
    yaw=float(np.arctan2(forward[1],forward[0]))
    delta=float(np.arctan2(np.sin(target_yaw-yaw),np.cos(target_yaw-yaw)))
    route=[dict(kind='walk',goal_xy_m=center.tolist(),step_length_m=step)]
    if abs(delta)>.001:route.append(dict(kind='turn',relative_yaw_rad=delta))
    route.append(dict(kind='walk',goal_xy_m=goal.tolist(),step_length_m=step))
    return route


def localize_station(model, packet, depth, estimated_xy):
    if set(packet) != {'time_s','joint_position','joint_velocity','imu_quaternion','imu_gyro','depth'}:
        raise ValueError('Station localization accepts only native proprioception')
    depth=np.asarray(depth)
    if depth.shape != (480,640):
        raise ValueError('Expected the declared native 640 x 480 head depth frame')
    data=mujoco.MjData(model)
    odometry=RollingFootOdometry(model,data,np.asarray(estimated_xy,dtype=float))
    initial=odometry.update(packet)
    mujoco.mj_camlight(model,data)
    registration=MapLocalization(model,data,width=640,height=480,pixel_center=.5,
        translation_axes=(0,1))
    try:
        result=registration.register(depth,iterations=12,max_depth_difference_m=.12,huber_scale_m=.008)
    finally:
        registration.close()
    if not result['accepted']:
        raise RuntimeError('Head depth could not resolve the station map position: '+result.get('reason','residual'))
    mujoco.mj_forward(model,data)
    record=dict(registration=result,initial_estimated_position_m=initial.tolist(),
        corrected_estimated_position_m=data.qpos[:3].tolist(),
        translation_axes=[0,1],height_source='Encoder/IMU level-floor foot-sphere estimate',
        physical_state_reset=False,object_pose_input=False)
    return data,record
