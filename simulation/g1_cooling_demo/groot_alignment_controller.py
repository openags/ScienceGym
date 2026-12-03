"""Optional public-geometry arm alignment during sensor-driven GR00T carrying."""
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from device_contact_scope import sha
from gravity_aligned_carry import GravityAlignedCarry
from groot_payload_controller import GrootPayloadController


def validate_request(request):
    if set(request)!={'tilt_degrees','motion_seconds','start_after_s'}:
        raise ValueError('Unexpected carrying arm-alignment request fields')
    tilt,motion,start=[float(request[k]) for k in ['tilt_degrees','motion_seconds','start_after_s']]
    if not np.isfinite([tilt,motion,start]).all() or not 0.<tilt<=90. or not 8.<=motion<=20. or not 0.<=start<=2.:
        raise ValueError('Invalid bounded carrying arm-alignment request')
    return dict(tilt_degrees=tilt,motion_seconds=motion,start_after_s=start)


class AlignedGrootPayloadController(GrootPayloadController):
    def __init__(self, model, policy_directory, packet, initial_torque, *,
                 alignment_request, alignment_prior, **kwargs):
        self.alignment_request=validate_request(alignment_request)
        self.alignment_prior=alignment_prior
        self.alignment=None;self.alignment_started=None;self.alignment_event=None
        super().__init__(model,policy_directory,packet,initial_torque,**kwargs)

    def torque(self, packet):
        time_s=float(packet['time_s'])
        if self.alignment is not None:
            self.actor.posture_target[:]=self.alignment.target(time_s-self.alignment_started)
        command=super().torque(packet)
        if self.alignment is None and time_s>=self.alignment_request['start_after_s']-1e-8:
            model=self.actor.m;own=mujoco.MjData(model)
            own.qpos[:]=self.actor.d.qpos;own.qvel[:]=self.actor.d.qvel
            if self.navigation is not None:
                own.qpos[:3]=self.navigation.odometry.d.qpos[:3]
                own.qvel[:3]=self.navigation.odometry.d.qvel[:3]
            mujoco.mj_forward(model,own)
            prior=self.alignment_prior
            shape=Path(prior.get('tool_shape_path','/model/known_objects/tool_shape.glb'))
            if sha(shape)!=prior['tool_shape_sha256']:raise ValueError('Unposed tool shape changed')
            mesh=trimesh.load(shape,force='scene',process=False).to_geometry()
            self.alignment=GravityAlignedCarry(model,own,prior,mesh,
                self.actor.posture_motors,self.actor.posture_target,
                tilt_degrees=self.alignment_request['tilt_degrees'],
                motion_seconds=self.alignment_request['motion_seconds'])
            self.alignment_started=time_s
            if not np.array_equal(self.alignment.target(0.),self.actor.posture_target):
                raise RuntimeError('Carrying arm-reference handoff is discontinuous')
            self.alignment_event=dict(kind='sensor_based_gravity_carry_alignment',time_s=time_s,
                request=self.alignment_request,plan=self.alignment.evidence,
                arm_path=self.alignment.path.tolist(),reference_handoff_error_rad=0.,
                source_tool_shape_sha256=sha(shape),plant_reset=False,object_pose_input=False)
        return command
