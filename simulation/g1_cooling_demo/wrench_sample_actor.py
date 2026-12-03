"""Continue from a live sample approach using an explicitly selected grip policy."""
from adaptive_cycle_completion import enable
from centered_grip_cycle import CenteredGripCycle
from gravity_balanced_grip import GravityBalancedCycleToolActor
from wrench_balanced_grip import WrenchBalancedGrip


class WrenchSampleActor(GravityBalancedCycleToolActor):
    def cycle_update(self, obs, preceding_torque, events):
        first = self.sample_cycle is None
        response = super().cycle_update(obs, preceding_torque, events)
        if first:
            request = self.rim_request['retained_cycle']
            if request.get('wrench_balance') is not True:
                raise ValueError('The force-and-moment policy must be explicitly selected')
            self.sample_cycle.grip_feedback = WrenchBalancedGrip.inherit(
                self.sample_cycle.grip_feedback, self.arm_prior['known_tool_mass_kg'],
                request['load_balance'], self.arm_prior['known_tool_com_in_wrist_m'],
                mean_squeeze=request.get('mean_squeeze_n'))
            if request.get('closure_centering') is not None:
                self.sample_cycle = CenteredGripCycle.inherit(self.sample_cycle, request['closure_centering'])
            if request.get('adaptive_completion') is True:
                self.sample_cycle = enable(self.sample_cycle)
            if request.get('require_observed_lift') is True:
                from observed_sample_lift_gate import enable as require_lift
                self.sample_cycle = require_lift(self.sample_cycle)
            for event in self.sample_cycle_events:
                if event.get('kind') == 'sensor_based_sample_cycle_handoff':
                    event['schedule_s'] = self.sample_cycle.schedule()
        return response
