"""Separate official robot motor commands from declared external device contacts.

An apparatus scene contains 43 G1/Dex3 motors and one native vacuum-cup contact
channel. The robot policy still outputs only its 43 motor commands. The cup is
owned by the existing button/contact device interface and defaults to off;
its presence must never be mistaken for another robot joint or an attachment.
"""
import mujoco
import numpy as np


def ftir_motor_ids(model):
    """Return the 43 robot motor slots in plant order, excluding cup adhesion."""
    motor_ids = np.flatnonzero(model.actuator_trntype == mujoco.mjtTrn.mjTRN_JOINT)
    if motor_ids.size != 43 or model.nu not in (43, 44):
        raise ValueError('Expected 43 G1/Dex3 motors and at most one device')
    joints = model.actuator_trnid[motor_ids, 0]
    pelvis = model.body('pelvis').id
    if len(set(joints)) != 43:
        raise ValueError('Duplicate G1/Dex3 motor joint')
    for joint in joints:
        body = model.jnt_bodyid[joint]
        while body and body != pelvis:
            body = model.body_parentid[body]
        if body != pelvis or model.jnt_type[joint] != mujoco.mjtJoint.mjJNT_HINGE:
            raise ValueError('Non-robot joint in G1/Dex3 motor set')
    if model.nu == 44:
        slot = int(np.flatnonzero(model.actuator_trntype != mujoco.mjtTrn.mjTRN_JOINT)[0])
        if (model.actuator(slot).name != 'vacuum_pen_suction' or
                model.actuator_trntype[slot] != mujoco.mjtTrn.mjTRN_BODY or
                model.body(model.actuator_trnid[slot, 0]).name != 'vacuum_pen_lip' or
                not np.array_equal(model.actuator_ctrlrange[slot], [0., 1.]) or
                not np.isclose(model.actuator_gainprm[slot, 0], .08, rtol=0., atol=1e-12)):
            raise ValueError('Unrecognized FTIR device channel')
    return motor_ids


class LaboratoryActuation:
    def __init__(self,plant,robot,*,vacuum_contact=False):
        self.plant=plant;self.robot=robot
        owned={plant.body('pelvis').id}
        for body in range(plant.nbody):
            if int(plant.body_parentid[body]) in owned:owned.add(body)
        motor_ids=[]
        for i in range(robot.nu):
            name=robot.actuator(i).name
            j=plant.actuator(name).id
            if robot.actuator_trntype[i]!=mujoco.mjtTrn.mjTRN_JOINT or plant.actuator_trntype[j]!=mujoco.mjtTrn.mjTRN_JOINT:
                raise ValueError('Official motor transmission differs: '+name)
            pj=int(plant.actuator_trnid[j,0]);rj=int(robot.actuator_trnid[i,0])
            if int(plant.jnt_bodyid[pj]) not in owned or plant.joint(pj).name!=robot.joint(rj).name:
                raise ValueError('A policy motor does not belong to the expected robot joint: '+name)
            for field in ['actuator_ctrlrange','actuator_forcerange','actuator_gear','actuator_gaintype',
                          'actuator_biastype','actuator_dyntype','actuator_gainprm','actuator_biasprm','actuator_dynprm']:
                if not np.array_equal(getattr(plant,field)[j],getattr(robot,field)[i]):
                    raise ValueError('Official motor parameters differ: '+name+' '+field)
            motor_ids.append(j)
        if len(set(motor_ids))!=robot.nu:raise ValueError('Duplicate robot motor ownership')
        self.motor_ids=np.asarray(motor_ids,dtype=int);self.device_ids={}
        others=set(range(plant.nu))-set(motor_ids)
        if vacuum_contact:
            actuator=plant.actuator('vacuum_pen_suction');i=actuator.id
            if i not in others or plant.actuator_trntype[i]!=mujoco.mjtTrn.mjTRN_BODY:
                raise ValueError('Expected a separate native external-contact adhesion channel')
            if plant.body(int(plant.actuator_trnid[i,0])).name!='vacuum_pen_lip':
                raise ValueError('Vacuum contact channel must belong to the physical cup lip')
            if not np.array_equal(plant.actuator_ctrlrange[i],[0.,1.]) or not np.isclose(plant.actuator_gainprm[i,0],.08,atol=1e-12,rtol=0.):
                raise ValueError('Vacuum contact channel differs from the declared 0.08 N source model')
            self.device_ids['vacuum_pen_suction']=i;others.remove(i)
        if others:raise ValueError('Undeclared non-robot actuation channels: '+str(sorted(others)))

    def write_robot(self,data,command):
        values=np.asarray(command,dtype=float)
        if values.shape!=(self.robot.nu,) or not np.isfinite(values).all():
            raise ValueError('Policy must supply exactly the official robot motor vector')
        limits=self.robot.actuator_ctrlrange
        if np.any(values<limits[:,0]) or np.any(values>limits[:,1]):
            raise ValueError('Policy command exceeds the official motor range')
        data.ctrl[self.motor_ids]=values

    def idle_devices(self,data):
        """Only the host's device interface may later activate contact adhesion."""
        for i in self.device_ids.values():data.ctrl[i]=0.

    def describe(self):
        return dict(scope=__doc__,robot_motor_count=len(self.motor_ids),
            robot_motor_ids=self.motor_ids.tolist(),device_contact_channels=self.device_ids,
            policy_owns_device_contacts=False,device_default='off',
            runtime_integration_qualified=False,complete_demo_qualified=False)
