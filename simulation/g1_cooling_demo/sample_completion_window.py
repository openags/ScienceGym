"""Derive a support-review window from the declared, sensed release clock.

All five seconds of withdrawal/raising and two seconds of settling remain.
Native support and object pose are not timing inputs. The separate evaluator
still requires at least 0.5 seconds of actual support in the final second.
"""
import math


def end_from_release(events, maximum_end):
    releases = [e for e in events if e.get('kind') == 'sensor_based_release_feedback']
    if not releases:
        return float(maximum_end)
    if len(releases) != 1:
        raise ValueError('Expected one sensed release event')
    release = releases[0]
    start = float(release['retreat_start_s'])
    end = start + 7.
    if not math.isfinite(end) or start <= 0 or end > maximum_end + 1e-8:
        raise ValueError('Sensed retreat is outside the original maximum schedule')
    if release.get('native_contact_input') is not False:
        raise ValueError('Release timing must not consume native contacts')
    return end
