"""Continue an active sample pickup into a freshly observed retained turn.

The preceding suffix owns its original inspection/pickup history. After a
fresh accepted lift image, the same public sensor packet and motor command
enter the turn controller. No physical model or recording is accepted here.
Completion means retained hover, not placement or the complete experiment.
"""
import copy

from observed_sample_flip_handoff import start


class ObservedFlipSampleSuffix:
    def __init__(self, pickup, recipe):
        self.pickup=pickup;self.recipe=copy.deepcopy(recipe)
        self.flip=None;self.flip_started=None;self.finished=False
        self.stage=pickup.stage;self.events=[];self.sample_rgbd_requested=False
        self.duration=pickup.duration+60.;self.prefix_events=[]

    @property
    def d(self):return self.pickup.d if self.flip is None else self.flip.d

    @property
    def cycle(self):return self.pickup.cycle

    def torque(self, packet, images=None):
        now=float(packet['time_s'])
        if self.flip is None:
            torque=self.pickup.torque(packet,images)
            self.stage=self.pickup.stage;self.events=list(self.pickup.events)
            self.sample_rgbd_requested=self.pickup.sample_rgbd_requested
            cycle=self.pickup.cycle
            fresh=(None if cycle is None else next((event for event in reversed(cycle.observation_events)
                if event.get('accepted') and event.get('phase')=='level'),None))
            actor=self.pickup.actor
            if fresh is not None and abs(fresh['time_s']-(now-actor.sample_cycle_started))<1e-8:
                local=dict(packet,time_s=now-actor.sample_cycle_started)
                self.flip,torque=start(cycle,local,torque,actor.arm_prior,actor.rim_memory,self.recipe)
                self.flip_started=now
                self.prefix_events=self.events+[dict(kind='sensor_based_observed_flip_handoff',time_s=now,
                    request=self.recipe,handoff=self.flip.handoff_report,planning=self.flip.plan_review,
                    plant_reset=False,object_pose_input=False,complete_demo_qualified=False)]
                self.events=list(self.prefix_events);self.stage='sample_observed_flip'
                self.sample_rgbd_requested=True
                self.duration=now+self.flip.duration+8.
            elif self.pickup.finished:
                raise RuntimeError('Pickup finished without the fresh lift observation required for turning')
            return torque
        relative=now-self.flip_started
        torque=self.flip.torque(dict(packet,time_s=relative))
        if images is not None:self.flip.observe_back(relative,images)
        self.events=self.prefix_events+[dict(event,kind='sensor_based_copper_back_observation',
            time_s=event['time_s']+self.flip_started) for event in self.flip.back_events]
        self.finished=self.flip.finished
        self.stage='sample_retained_hover' if self.finished else 'sample_observed_flip'
        self.sample_rgbd_requested=True
        self.duration=self.flip_started+self.flip.duration+8.
        if self.finished:
            if self.flip.back_observation is None:
                raise RuntimeError('Turning ended without a qualified fresh copper-back observation')
            self.events.append(dict(kind='sensor_based_retained_hover',time_s=now,
                sample_released=False,placement_qualified=False,complete_demo_qualified=False))
        return torque

    def close(self):
        try:
            if self.flip is not None:self.flip.close()
        finally:self.pickup.close()
