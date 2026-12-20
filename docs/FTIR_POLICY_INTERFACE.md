# Record and score a G1 FTIR policy

The host owns one G1 29DoF plant with two Dex3 hands for the whole episode. It sends the policy only permitted observations such as encoders, IMU and head RGB-D. Keep simulation state, contact forces and scoring inputs private.

## Install the public recording and replay tools

Use Linux x86-64 and CPython 3.12. The [NumPy 2.5.2 wheel](https://pypi.org/project/numpy/2.5.2/) requires Python 3.12 or later. The commands below install the three direct dependencies with the repository pins, including MuJoCo 3.16.0 and SciPy 1.16.2. Start at the repository root.

```sh
cd simulation/g1_cooling_demo
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -c requirements.txt mujoco numpy scipy
python -B run_ftir_policy.py --help
python -B native_chain_replay.py --help
```

Recording requires [bubblewrap](https://github.com/containers/bubblewrap) (`bwrap` on PATH), permission to create unprivileged namespaces and a working EGL driver for head RGB-D. On a headless host, set `export MUJOCO_GL=egl` before recording. The policy runs under the same Python environment, so install its additional dependencies there. Keep the episode and model cache outside that environment and both actor mounts. Native replay of a recorded archive requires neither a policy process nor camera rendering.

## Inputs

Use a fresh writable episode directory `ROOT` for each attempt. Provide the same prepared inputs and simulation time limit for every policy.

Obtain the private episode inputs and matching public robot bundle from the experiment provider. A clean checkout supports the CLI and interface tests but does not include the prepared FTIR scene. [Unitree's G1 description](https://github.com/unitreerobotics/unitree_ros/tree/master/robots/g1_description) provides the upstream [29DoF hand model](https://github.com/unitreerobotics/unitree_ros/blob/master/robots/g1_description/g1_29dof_with_hand_rev_1_0.urdf) and meshes. The recorder needs a 44-channel laboratory scene and a separate 43-motor public model with a matching isolation receipt.

| File | Purpose |
| --- | --- |
| `ROOT/world.xml` and its referenced assets | Compile the 44-channel scene for recording. The policy host caches each distinct compiled plant once. |
| `ROOT/contract.json` | Initial positions and velocities, model and import hashes, handling limits and specimen support geometry. |
| `ROOT/laboratory_import.json` | Map laboratory parts to contact geometry. |
| `ROOT/placement/stage78/contract.json` | Instrument configuration, contact surfaces and setup hash. Override with `--instrument-contract FILE`. |
| `prepared_setup_review.json` beside the instrument contract | Prepared instrument state matching that hash. Override with `--setup FILE`. |

### Move prepared inputs between hosts

On the preparation host, choose a new directory outside the repository and both actor mounts. Run `python -B package_manipulation_scene.py "$PREPARED" "$OUT" --policy-model "$PUBLIC_MODEL_DIR"`. For a separately prepared instrument, add `--instrument-contract "$INSTRUMENT"` and optionally `--setup "$SETUP"`. The exporter checks the relocated plant against the original compiled arrays and copies only the required assets and input records.

Transfer `$OUT` as a unit. Use the relocated directory as the prepared input for `evaluate_ftir_policies.py` and its `actor_bundle/model` as the public model. When `manifest.json` lists `replay_options`, pass `--instrument-contract "$OUT/placement/stage78/contract.json"` to evaluation or native replay. Start a fresh shared model cache for the relocated plant. The package contains no policy, recordings or model cache.

## Run an external policy

On Linux, use the existing prepared `actor_bundle/model` directory and its `../../actor_isolation.json` receipt. Its source model must match the task contract's public equipment map. The policy sees this public robot model, its own directory and sensor packets. It cannot read the private episode inputs.

```sh
MODEL_CACHE="$ROOT/../native_models"
python run_ftir_policy.py "$ROOT" "$POLICY_DIR" "$PUBLIC_MODEL_DIR" \
  --budget-s "$BUDGET_S" --response-timeout-s 10 --model-cache "$MODEL_CACHE" \
  2>"$ROOT/policy_stderr.log"
```

Place the policy entry point at `POLICY_DIR/main.py`. Read one JSON line from standard input and reply with `{"torque": [43 numbers], "done": false}` on standard output. Send diagnostics to standard error. The host executes the command before honoring `done`; stopping never declares task success. Motor commands outside the declared ranges are rejected before integration.

Every packet contains `time_s`, joint position/velocity, IMU quaternion/gyro and `head_rgb`/`head_depth`. All arrays use `{dtype, shape, data}`, where `data` is base64 of contiguous array bytes. Decode with `np.frombuffer(base64.b64decode(a["data"]), dtype=a["dtype"]).reshape(a["shape"])`. Joint and IMU observations arrive each millisecond; 640×480 RGB-D arrives every 200 ms, with `null` camera fields between exposures. First-packet `metadata` declares joint and motor ordering, control ranges and sensor periods. No object poses, contact forces or reference stages are transmitted.

The host defaults to `ROOT/../native_models`. Keep this private directory outside the policy and public model mounts. Each small `native_chain.zip` contains episode data and a model digest. The corresponding `<sha256>.mjb` lives in the shared cache and counts toward the temporary storage quota. When moving a run, transfer the matching MJB alongside the ZIP and task inputs. Pass the destination cache directory to replay.

`policy_record.json` gives the recording status, cache path and model digest. Run the scoring command below after recording. Use the same simulation budget, response timeout, prepared public model and sensor schedule for each compared policy.

## Compare external policies

On Linux, use a private external output directory and a unique label for each policy version. Each policy receives one fresh episode with the same prepared scene, public model, sensor schedule, simulated time budget and response timeout. Policies choose their own actions and stopping time.

```sh
python -B evaluate_ftir_policies.py "$ROOT" "$PUBLIC_MODEL_DIR" "$OUTPUT_DIR" \
  --policy baseline-v1 "$BASELINE_DIR" --policy candidate-v2 "$CANDIDATE_DIR" \
  --budget-s "$BUDGET_S" --response-timeout-s 10 --model-cache "$MODEL_CACHE"
```

The runner processes policies sequentially. Each `episodes/LABEL/` contains links to the prepared XML and contract, a recording receipt and, after successful recording and replay, `native_chain.zip` and `result.json`. Keep the prepared inputs and shared model cache available. The optional `--instrument-contract` and `--setup` apply to every policy.

`summary.json` counts a pass only for exact native replay with a complete passing `physical.task_outcome`. It records failed checks or the error for each episode. A zero exit code means all episodes were scored. Read `passed` for task success. Missing evidence and recording errors earn no credit.

Repeat the command to skip fully scored episodes and score completed recordings awaiting replay. The runner refuses changed comparison inputs and never resumes interrupted motion. Start a new output directory after a recording failure or when changing policies. The comparison records paths, entry-point hashes and the `native_chain_replay.py` source digest. Changing this replay implementation requires a new output directory. Give changed weights, imported policy code or configuration a new label and directory because the runner does not hash entire model trees.

## Embed the host loop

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
    run.finish(model_cache=root.parent / "native_models")
```

Supply a host observation adapter and a policy returning 43 finite motor torques in `ftir_motor_ids(m)` order and a stop flag for **after** this command. Each `policy_step` advances 1 ms in 80 native steps of 12.5 µs. Button travel and cup contact gate suction at every native step. The host records this device channel separately. No stage labels or waypoints are needed.

## Replay and interpret

Set `ROOT`, `BUDGET_S` and `MODEL_CACHE` to the episode directory, host time limit and private model cache. For a self-contained milestone archive, the low-level `NativeChain.finish()` default embeds the model and replay needs no cache. To use the contract's `episode_budget_s`, pass `None` to `record` for the budget and omit `--budget-s` on replay.

```sh
python native_chain_replay.py "$ROOT/native_chain.zip" "$ROOT/result.json" \
  --evidence "$ROOT" --budget-s "$BUDGET_S" --model-cache "$MODEL_CACHE"
```

- `native_replay_exact` checks continuous numerical replay. Inspect `physical` for the following separate judgments.
- `measurement_component` checks the linked gold background and white witness acquisition, including physical mounting and configuration.
- `task_outcome` also requires safe handling, release onto stable supports, coating up, closure and withdrawal. Missing evidence cannot earn a pass.
- `reference_demo.evaluated` stays false for independent policies. The separate `--reference-dir` path requires demonstration-specific code and inputs outside this release.

The independent observer assigns the same contact limits to corresponding distal finger pads on either hand: index pads for keys and the pen button, and the declared grip pads for the barrel, reference holder, cover and tweezers. Other surfaces and specimen protection retain their existing limits. This changes contact eligibility, not the simulated contact parameters; prepared scenes may still contain side-specific solver pairs, so symmetric scoring alone does not establish symmetric dynamics.

Independent scoring measures withdrawal from the FTIR worktop footprint. For this scene, the pelvis must finish at least 0.35 m away in the horizontal plane, with no robot contact with the worktop or instrument. This reconstruction criterion combines the 0.15 m working clearance and a 0.20 m exit allowance; it does not depend on the route or when the cover closed. The task outcome reports the worktop identity and the measured and required clearances.

The reference must remain released and stably supported by its protective cap for the final second, independently of when the compartment closes. This interval is a task design choice derived from the reference return window. Cap support requires its own measured load, low reference velocity and no remaining port contact; the optical face remains protected throughout the episode.

The reference's 2 mm seating tolerance is measured in the protective cap's frame. Its holder must rest on the rim, with the optical face clear inside the cap. The cap itself must remain upright, released and stably supported by the designated FTIR worktop. This permits return at another supported location on that worktop.

The pen is parked when its front collar carries its weight on the stand and its suction lip is inside the bore, with low velocity, no hand support, suction or button pressure. Placements can differ in yaw and lateral offset within the bore. The final 0.99 s must remain settled and released; the stand must remain within 1 mm of its assigned location.

Run `python -B -m unittest test_ftir_process test_ftir_policy_host test_policy_io` on Linux for the process, host and pipe tests. The 160-step miniature fixture replays exactly and fails task scoring because it lacks instrument evidence. A separate real-scene integration check receives RGB-D in an isolated policy process, records 80 native steps and replays exactly; task scoring correctly rejects the unfinished experiment. Neither check provides full FTIR completion credit.

The released coating-up witness must bridge both designated unload slides on the FTIR worktop for the final 0.5 s. Its center of mass spans the gap and its copper footprint stays within both slide lengths. The landing point along the slides is free. Both slides must support the specimen through their top faces and remain supported by the worktop. Existing coating, contact-depth, load, orientation and velocity limits still apply.

## Render a native replay

Add `--video-dir NEW_EXTERNAL_DIRECTORY` to the replay command to encode a 24 fps video with synchronized overview, side and hand views. Install Pillow and provide `ffmpeg` on PATH or install `imageio-ffmpeg`. Rendering uses a separate display state and does not supply observations to the policy.

`synchronized.mp4` labels the simulation time and recorded reference phase; independent policies have no reference-phase label. `render_receipt.json` maps every frame to its native step and identifies the source archive. The original replay result remains the source of task scores. An interrupted render retains the `.rendering.mp4` suffix and an incomplete receipt.
