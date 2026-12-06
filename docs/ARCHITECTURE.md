# ScienceGym Architecture

ScienceGym turns published experimental programs from scientific papers into executable, verifiable long-horizon robot manipulation environments across simulators, robot morphologies, and policy stacks.

## Core Design Principles

1. **Four-Axis Decoupling ($O(P + B + E + N)$ instead of $O(P \cdot B \cdot E \cdot N)$)**
   - **Paper Tasks (`sciencegym/schema/`)**: Backend-agnostic, embodiment-agnostic `PaperTaskSpec` and `LabSceneIR` defining every hands-on step, experimental branch, specimen lineage, device configuration, control requirement, and closeout obligation.
   - **Simulator Backends (`sciencegym/backends/`)**:
     - `MuJoCoBackend` (MuJoCo 3.16, `dt = 4 ms` / 250 Hz, assisted grasp attachment, multi-camera rendering, multi-process batching).
     - `IsaacSimBackend` (Isaac Sim 4.5/5.1 + PhysX 5, native OpenUSD compilation from the same `LabSceneIR`, GPU heterogeneous parallel layout).
     - `KinematicBackend` (dependency-free pure-NumPy physics-consistent runner for fast CI and 1,000-paper compiler verification).
   - **Heterogeneous Robot Embodiments (`sciencegym/embodiments/`)**:
     - `fixed_arm` (tabletop single/dual fixed-base manipulator, plus optional linear rail variant)
     - `mobile_manipulator` (omnidirectional mobile base + articulated manipulator arm)
     - `wheeled_humanoid` (wheeled pedestal + elevating torso + dual arms)
     - `legged_humanoid` (bipedal humanoid torso + legs + dual arms/hands, e.g., Unitree G1)
   - **Unified Evaluation Protocol (`sciencegym/protocol/`)**: XPolicyLab-compatible WebSocket client/server (`HELLO`, `PREPARE_CASE`, `RESET`, `INFER`, `TRIAL_END`, `HEARTBEAT`, `CLOSE`) supporting both **skill-level LLM/Memory Agents** and **low-level VLA policies** with full environment/dependency isolation.

2. **Pragmatic Experiment-Focused Simulation Fidelity**
   - The benchmark evaluates whether a robot can complete full paper-level experimental workflows (multi-step planning, cross-station transport, instrument setup, sample identity tracking, calibration/control integrity, interruption recovery, and closeout), rather than micrometer contact-mechanics tuning.
   - Standard physics timesteps (`2–5 ms`), assisted grasp attachment within physical reach envelopes, and collision-checked navigation allow full multi-station paper executions in seconds to minutes instead of hours, enabling scale toward 1,000 papers while preserving prior high-fidelity `12.5 µs` G1/Dex3 records as deep physical anchors.

3. **Runtime Physics & State Verification (Avoiding Silent Config Drift)**
   - Informed by community physics audits of modern simulation benchmarks (e.g., RoboDojo Issue #83 where post-init USD material bindings silently fell back to default friction), every backend implements `audit_runtime_physics()` by querying live physics engine state directly (`MjModel`/`MjData` in MuJoCo; pre-registration `UsdPhysics.MaterialAPI` + live PhysX state inspection in Isaac Sim).
   - Independent experimental verification (`ExperimentVerifier`) reads only ground-truth simulator and device twin states, enforcing strict separation between actor observations and evaluator state.

## Package Layout

```text
sciencegym/
├── schema/
│   ├── task_spec.py       # PaperTaskSpec, BranchSpec, OperationSpec, SkillStep, ContractSpec
│   ├── lab_scene.py       # Backend-agnostic LabSceneIR (compiled to MJCF and USD)
│   └── paper_compiler.py  # Compiles all 44 existing tasks/* + new papers into executable specs
├── devices/
│   ├── base.py            # DeviceTwin state machine (doors, ports, calibration, runs, faults)
│   └── catalog.py         # 18 modular laboratory instrument & apparatus twins
├── embodiments/
│   ├── base.py            # BaseEmbodiment capability & kinematic contract
│   └── catalog.py         # fixed_arm, mobile_manipulator, wheeled_humanoid, legged_humanoid
├── backends/
│   ├── base.py            # SimBackend ABC & RuntimePhysicsAudit
│   ├── kinematic_backend.py
│   ├── mujoco_backend.py  # Auto MJCF compiler, assisted grasp welds, RGB renderer, runtime audit
│   └── isaacsim_backend.py# Auto OpenUSD compiler, pre-init PhysX material binding, heterogeneous grid
├── env/
│   ├── verifier.py        # Specimen lineage, calibration, controls, and closeout verifier
│   ├── sciencegym_env.py  # Unified Gym-style environment + interruption injection
│   └── oracle_solver.py   # Generic skill-based solvability verifier across embodiments
└── protocol/
    └── xpolicylab_adapter.py # XPolicyLab-compatible WebSocket (MsgPack/JSON) client & server
```
