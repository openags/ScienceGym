"""Finish after the actual sensed release, retreat, and original support hold.

The maximum original schedule remains the timeout. Once release is observed,
execute all five seconds of withdrawal/raising and two seconds of settling.
No sample outcome, native support or contact force enters this timing rule.
"""
from centered_grip_cycle import CenteredGripCycle
from settled_grasp_gate import SettledGraspGatedRimReturn


class CompletionAfterRetreat:
    def torque(self,packet):
        command=super().torque(packet)
        if self.release_time is not None:
            actual_retreat=self.release_time+self.lift_time-17.
            self.duration=min(self.duration,actual_retreat+7.)
            self.finished=float(packet['time_s'])>=self.duration-1e-8
        return command

    def schedule(self):
        value=super().schedule()
        value['completion_after_sensed_retreat']=dict(withdraw_and_raise_seconds=5.,settle_seconds=2.,
            minimum_final_support_seconds=.5,native_support_input=False,initial_end_is_maximum_timeout=True)
        return value


class AdaptiveCenteredCycle(CompletionAfterRetreat,CenteredGripCycle):
    pass


class AdaptiveSettledCycle(CompletionAfterRetreat,SettledGraspGatedRimReturn):
    pass


def enable(cycle):
    cls=AdaptiveCenteredCycle if isinstance(cycle,CenteredGripCycle) else AdaptiveSettledCycle
    own=cls.__new__(cls);own.__dict__=cycle.__dict__.copy()
    return own
