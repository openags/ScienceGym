"""Authored robot commands from a screened flip path, never object feedback.

The planning copy supplies robot postures and wrist poses. Object poses in that
copy are hypotheses only and are never assigned to the running plant.
"""
import json
from pathlib import Path

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation, Slerp

from device_contact_scope import sha


class CouponFlipCommands:
    start=18.
    end=56.
    release_start=48.
    release_end=50.
    exit_end=55.

    def __init__(self, path, candidate, robot):
        path=Path(path);review=json.loads((path/'review.json').read_text())
        assert review['release_and_exit_checked'] and review['passing_paths']>0
        assert review['world_sha256']==sha(path/'world.xml')
        assert review['paths_sha256']==sha(path/'offline_paths.npz')
        assert review['targets_sha256']==sha(path/'wrist_targets.npz')
        with np.load(path/'offline_paths.npz') as z:q=z[candidate]
        with np.load(path/'wrist_targets.npz') as z:targets=z[candidate]
        assert len(q)==len(targets)==117
        self.extended_release=review.get('release_source_time_s',22.51)>23.
        if self.extended_release:
            self.release_end=52.;self.exit_end=57.;self.end=58.
        times=np.r_[np.linspace(18.,22.,9),np.linspace(22.,32.,37)[1:],
            np.linspace(32.,38.,13)[1:],np.linspace(38.,46.,25)[1:],
            np.linspace(48.,self.release_end,17)[1:],np.linspace(self.release_end,self.exit_end,21)[1:]]
        # Hold on the support before opening; preserve all screened targets.
        self.times=np.insert(times,81,48.)
        q=np.insert(q,81,q[80],axis=0);targets=np.insert(targets,81,targets[80],axis=0)
        self.positions=targets[:,:3,3]
        self.rotations=Slerp(self.times,Rotation.from_matrix(targets[:,:3,:3]))
        model=mujoco.MjModel.from_xml_path(str(path/'world.xml'))
        names=[robot.joint(int(j)).name for j in robot.actuator_trnid[:,0]]
        addresses=[model.joint(n).qposadr[0] for n in names]
        self.postures=q[:,addresses]
        rd=mujoco.MjData(robot);heights=[]
        for state in q:
            for j in range(robot.njnt):
                name=robot.joint(j).name;a=int(model.joint(name).qposadr[0]);n=len(rd.joint(j).qpos)
                rd.joint(j).qpos[:]=state[a:a+n]
            mujoco.mj_forward(robot,rd)
            heights.append(float(rd.subtree_com[robot.body('pelvis').id,2]))
        self.com_heights=np.asarray(heights)
        self.root_heights=q[:,2]
        # Final specimen target is for the private evaluator only.
        address=int(model.joint('optical_witness_white_free').qposadr[0])
        self.final_coupon_qpos=q[-1,address:address+7].copy()
        self.review_sha256=sha(path/'review.json')

    def at(self,time):
        t=float(np.clip(time,self.start,self.times[-1]))
        position=np.array([np.interp(t,self.times,self.positions[:,i]) for i in range(3)])
        posture=np.array([np.interp(t,self.times,self.postures[:,i]) for i in range(self.postures.shape[1])])
        rotation=self.rotations(t).as_quat(scalar_first=True)
        com_delta=float(np.interp(t,self.times,self.com_heights)-self.com_heights[0])
        root_delta=float(np.interp(t,self.times,self.root_heights)-self.root_heights[0])
        return np.r_[position,rotation],posture,com_delta,root_delta

    def finger_source_time(self,time):
        if time<self.start:return time
        return 18. if time<self.release_start else 21.5+np.clip((time-self.release_start)/2.,0.,4. if self.extended_release else 1.)
