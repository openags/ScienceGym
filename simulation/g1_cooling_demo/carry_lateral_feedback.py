"""Bound lateral route correction independently of a distant forward goal."""
import numpy as np


def corrected_command(command, goal, estimated_xy, heading, phase):
    result=np.array(command,dtype=float,copy=True)
    gain=goal.get('lateral_position_gain_per_s')
    if gain is None or phase!='translate':return result
    gain=float(gain)
    if not np.isfinite(gain) or not .4<=gain<=1.2:raise ValueError('Lateral position gain must remain within 0.4–1.2 per second')
    angle=float(np.arctan2(np.sin(goal['yaw_rad']-heading),np.cos(goal['yaw_rad']-heading)))
    if abs(angle)>=.12:return result
    position=np.asarray(estimated_xy,dtype=float);error=np.asarray(goal['xy_m'],dtype=float)-position
    if position.shape!=(2,) or not np.isfinite(error).all():raise ValueError('Invalid estimated route position')
    rotation=np.array([[np.cos(heading),-np.sin(heading)],[np.sin(heading),np.cos(heading)]])
    local=rotation.T@error;speed=float(goal['speed_m_s'])
    velocity=np.clip([.8*local[0],gain*local[1]],-speed,speed)
    norm=float(np.linalg.norm(velocity))
    if norm>0.:velocity*=np.clip(norm,.065,speed)/norm
    result[:2]=velocity
    return result
