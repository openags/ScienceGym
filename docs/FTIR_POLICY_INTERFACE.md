# Record and score a G1 FTIR policy

Run from `simulation/g1_cooling_demo` with MuJoCo 3.16.0, NumPy and SciPy. The host owns one G1 29DoF plant with two Dex3 hands for the whole episode. It sends the policy only permitted observations such as encoders, IMU and head RGB-D. Keep simulation state, contact forces and scoring inputs private.

## Inputs

Use a fresh writable episode directory `ROOT` for each attempt. Provide the same prepared inputs and simulation time limit for every policy.

| File | Purpose |
| --- | --- |
| `ROOT/world.xml` and its referenced assets | Compile the 44-channel scene for recording. The recorder embeds the compiled plant for replay. |
| `ROOT/contract.json` | Initial positions and velocities, model and import hashes, handling limits and specimen support geometry. |
| `ROOT/laboratory_import.json` | Map laboratory parts to contact geometry. |
| `ROOT/placement/stage78/contract.json` | Instrument configuration, contact surfaces and setup hash. Override with `--instrument-contract FILE`. |
| `prepared_setup_review.json` beside the instrument contract | Prepared instrument state matching that hash. Override with `--setup FILE`. |

## Host loop

The host sets `budget_s` in whole milliseconds before recording. Use the same value for replay. If the task contract already defines `episode_budget_s`, both calls can use that default. The reference controller's initial segment limit `duration_limit_s` applies only to that segment.

```python
import json
from pathlib import Path
import mujoco
from laboratory_actuation import ftir_motor_ids
from native_chain_replay import NativeChain, episode_budget_steps, state

def record(root, budget_s, observe, policy):
    root = Path(root)
    c = json.loads((root / "contract.json").read_bytes())
    m = mujoco.MjModel.from_xml_path(str(root / "world.xml"))
    d = mujoco.MjData(m)
    d.qpos[:] = c["initial_qpos"]
    d.qvel[:] = c["initial_qvel"]
    before = state(m, d)
    mujoco.mj_forward(m, d)
    run = NativeChain(root, m, d, 0, before, budget_s=budget_s)
    names = [m.actuator(int(i)).name for i in ftir_motor_ids(m)]
    for _ in range(episode_budget_steps(c, budget_s) // 80):
        torques, done = policy(observe(d), names)
        run.policy_step(torques)
        if done:
            break
    run.finish()
```

Supply a host observation adapter and a policy returning 43 finite motor torques in `ftir_motor_ids(m)` order and a stop flag for **after** this command. Each `policy_step` advances 1 ms in 80 native steps of 12.5 µs. Button travel and cup contact gate suction at every native step. The host records this device channel separately. No stage labels or waypoints are needed.

## Replay and interpret

Set `ROOT` and `BUDGET_S` to the episode directory and host time limit. To use the contract's `episode_budget_s`, pass `None` to `record` for the budget and omit `--budget-s` on replay.

```sh
python native_chain_replay.py "$ROOT/native_chain.zip" "$ROOT/result.json" \
  --evidence "$ROOT" --budget-s "$BUDGET_S"
```

- `native_replay_exact` checks continuous numerical replay. Inspect `physical` for the following separate judgments.
- `measurement_component` checks the linked gold background and white witness acquisition, including physical mounting and configuration.
- `task_outcome` also requires safe handling, release onto stable supports, coating up, closure and withdrawal. Missing evidence cannot earn a pass.
- `reference_demo.evaluated` stays false for independent policies. The separate `--reference-dir` path requires demonstration-specific code and inputs outside this release.

Run `python -B -m unittest test_ftir_process` for 23 interface and process tests. The 160-step miniature fixture replays exactly and fails task scoring because it lacks instrument evidence. It provides no full FTIR completion credit.
