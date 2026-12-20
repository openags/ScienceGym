# Directional cooling: reconstruction pilot v3

This is a reviewable reconstruction of the entire reported physical program in
[Bhatia et al. (2018)](https://doi.org/10.1038/s41467-018-07293-9), not a completed
robot experiment or an accepted gold-standard example.

Start with the [complete manipulation dossier](MANIPULATION_REVIEW.md), [TASK_DESIGN.md](TASK_DESIGN.md), the [portable package](package.json),
the [source inventory](source_inventory.json) and the [open review gates](review.json).
The [3D revision](../../assets/cooling_scene_assets_v2/README.md) contains original
metric geometry and rendered inspection views. Historical v2 and its frozen viewer
records remain unchanged; this revision does not add another paper to the count.

The contract contains 64 operation definitions and 352 observable reference steps
(200 manipulation steps and 152 context/check/process steps)
across 11 physical branch definitions. A deliberately synthetic work order expands
them to 365 planned occurrences, including transport, repetitions, optical specimen
lineage and configuration restoration. **365 is a fixture-dependent planning count,
not an experiment count.** No observations or successful robot attempts are supplied.

Build the [static scene](../../assets/cooling_scene_assets_v2/README.md) from
the repository root before checking the published task. Set the same parent
directory for Blender, Python and the tests.

```bash
export SCIENCEGYM_ASSET_BUILD_ROOT=/path/to/asset_builds
blender -b --factory-startup --python-exit-code 1 -P assets/cooling_scene_assets_v2/build_scene.py
python3 tasks/directional_cooling_operations_v3/validate.py
python3 -m unittest discover -s tasks/directional_cooling_operations_v3/tests -v
```

An explicit root selects its `cooling_scene_assets_v2` subdirectory for the
parts list, native scene, GLB and cavity checks together. The earlier 634-part
scene lacks the full terminal and thermal-map geometry. The authoring command
`python3 tasks/directional_cooling_operations_v3/rebuild.py` regenerates the task
and review inputs in place. The symbolic planner tests can run separately
with `python3 -m unittest discover -s tasks/directional_cooling_operations_v3/tests -p test_pilot.py`.

Validation uses Python 3, `jsonschema` and the precomputed solar path. Only
recomputing the solar path requires NumPy, `pvlib==0.16.1` and time zone data. `operations.schema.json` checks the serialized
operation contract, while `validate.py` checks cross-file semantics. The
authoring scripts produce portable JSON; `planner.py` also implements
a limited symbolic transition checker and an actor-input allowlist. There is no
device driver, observation verifier, robot controller or dynamics simulation.
Reference JSON is trusted author/evaluator material and must not be loaded as an
actor instruction bundle. Qualified cards must come from a trusted loader; the
allowlist does not sanitize arbitrary free-text content. Qualified episode inputs and remaining geometry are
listed explicitly; missing values are not assigned hidden execution defaults.

The October 17 revision adds explicit contact/tool/support/recovery fields to every
manipulation step, a source-to-action crosswalk, exact geometry variant links,
USB-TC channel/polarity/transition requirements, and seven source-related thermal
map locations. It corrects angular-reference ordering and supplies block drilling,
bath filling, reference/sample exchanges and supported underside access.

Of the 33 interfaces in `interaction_contracts.json`, 27 have partial named
geometry and 6 still lack geometry. Interaction qualification remains open.
The five-port U30-NRC is a reconstruction choice. The U30 logs four weather
channels every five minutes. The shielded P-L air probe has a separate stream
whose readout and sampling interval remain unknown.

The two ColorMaster cans are catalog selections with loosened caps. The backing
seats fit emitter disks only. Each layer requires separate evidence of application.
Pressing the tip cannot establish coverage, thickness or cure.

The two KHR-2/2-P heaters remain on separate supports. Attachment is blocked
at `HEATER_ATTACH.07`. The 50.8 mm nominal outline overhangs the 50 mm
emitter by 0.4 mm radially. Omega M1249 requires full-face contact.
Subsequent PID steps describe a conditional plan.
The previous published review is retained in `review_history/2026-10-15/`.
Step IDs are scoped to the reconstruction revision and content hashes; earlier
observations must never be attached to a replaced step definition.

The selected simulation scenario is now concrete:
[14 input cards](selected_reconstruction.json) contain 109 values with separate
source and inference provenance. [The loader](episode_inputs.py) rejects missing
values, unsupported qualification claims, channel aliasing and resized commercial
parts. [The solar path](selected_solar_path.json) contains 241 commands derived
from the selected site/date and a one-second geometric shadow check. These inputs
are design selections, not historical measurements or successful robot actions.

```bash
python selected_reconstruction.py
python -m pip install pvlib==0.16.1 tzdata
python selected_solar_path.py
python episode_inputs.py
```

This package reconstructs the full paper at the symbolic level. The current
[Unitree G1 29DoF with dual Dex3 demonstration](../../docs/FTIR_POLICY_INTERFACE.md)
covers selected FTIR operations only. The earlier
[cooling_v1 simulation](../../simulation/cooling_v1/README.md) is a historical archive.
