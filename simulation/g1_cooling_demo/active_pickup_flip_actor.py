"""Continuous pickup/carry/sample-lift/observed-turn actor.

The runtime must explicitly request this variant and retain the original
contact guards while using a retained-hover outcome contract. The existing
sample-return runner cannot qualify this different terminal state.
"""
import argparse
import json
from pathlib import Path
import pickle
import sys

import mujoco
import numpy as np

from active_pickup_sample_actor import ToolActor as PickupActor
from observed_flip_sample_suffix import ObservedFlipSampleSuffix


class ToolActor(PickupActor):
    def __init__(self,model,prior):
        super().__init__(model,prior)
        self.flip_recipe=self.rim_request['observed_flip']
        if not self.rim_request['retained_cycle'].get('require_observed_lift'):
            raise ValueError('Continuous turning requires the public visual lift gate')

    def start_active_inspection(self,obs,torque,events):
        super().start_active_inspection(obs,torque,events)
        self.active_suffix=ObservedFlipSampleSuffix(self.active_suffix,self.flip_recipe)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--model',required=True)
    p.add_argument('--prior',default='/model/policy/tool_prior.json');a=p.parse_args()
    actor=ToolActor(mujoco.MjModel.from_xml_path(a.model),json.loads(Path(a.prior).read_text()))
    try:
        while True:
            try:packet=pickle.load(sys.stdin.buffer)
            except EOFError:break
            try:response=actor.update(packet)
            except Exception as error:response=dict(torque=np.zeros(actor.m.nu),error=str(error),phase=actor.phase)
            pickle.dump(response,sys.stdout.buffer,protocol=5);sys.stdout.buffer.flush()
            if response['error']:break
    finally:
        if actor.active_suffix is not None:actor.active_suffix.close()


if __name__=='__main__':main()
