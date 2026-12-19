![ScienceGym — Toward Autonomous Generalist Scientists](docs/sciencegym.svg)

<p align="center">
  <a href="docs/ScienceGym_paper.pdf"><strong>Paper</strong></a>
  &nbsp;&nbsp; · &nbsp;&nbsp;
  <a href="viewer/task_explorer_v1/README.md">Task Explorer</a>
  &nbsp;&nbsp; · &nbsp;&nbsp;
  <a href="#instrument-reconstructions">Instrument Gallery</a>
  &nbsp;&nbsp; · &nbsp;&nbsp;
  <a href="tasks/directional_cooling_demo_v1/measurement_contract.json">Experiment Protocol</a>
</p>

**ScienceGym is a multi-agent framework for turning scientific papers into robotic experiments.** Its central idea is to automate the design of the experiments themselves, from reconstructing a laboratory to deciding what evidence would count as success.

We aim to convert **1,000 papers** into long-horizon experiments. Our long-term goal is an autonomous generalist scientist capable of working across **all experimental disciplines**.

## Instrument reconstructions

| [![Agilent 5900 with the access door open](docs/instruments/agilent-5900.png)](docs/instruments/agilent-5900.png) | [![Bruker ESR5000 with the sample port exposed](docs/instruments/bruker-esr5000.png)](docs/instruments/bruker-esr5000.png) |
| :---: | :---: |
| **Agilent 5900** · ICP-OES | **Bruker ESR5000** · EPR |
| [Inspect the autosampler ↗](docs/instruments/agilent-autosampler.png) | [Inspect the sample port ↗](docs/instruments/bruker-sample-port.png) |

*Work-in-progress CAD renders. The rack slots and tube opening define where a robot can insert a sample.*

## Two groups of agents, one research loop

**Experiment builders** read a paper, trace each sample through the procedure, and identify the instruments, controls and measurements the work requires. They [compile a simulated laboratory and a robot task](sciencegym/pipeline/antigravity_paper2robot_workflow.py) together with the criteria for success. A critic checks the reconstruction against the source. Failed [verification checks](sciencegym/pipeline/verifier_gate.py) guide the next revision.

**Research agents** test robot policies in those laboratories. They use [execution failures](sciencegym/eval/failure_taxonomy.py) to distinguish a policy error from a flaw in the experiment. They refine the policy when a strategy fails and send reconstruction errors back to the builders. [Held-out tasks](sciencegym/eval/task_splits.py) stay fixed during policy development.

## One experiment · Directional radiative cooling

![Unitree G1 at the FTIR station, with a synchronized close-up of the Dex3 hand](docs/ftir-g1.png)

*MuJoCo simulation · Unitree G1 at the FTIR station, with a synchronized view of the Dex3 hand.*

A spectrometer can return a plausible reading even when the wrong face of a specimen is exposed. How should an agent detect that mistake?

Our [FTIR study](simulation/g1_cooling_demo/) draws on [Bhatia et al. (2018)](https://doi.org/10.1038/s41467-018-07293-9). An experimental protocol must specify which face to measure, when to acquire a gold reference and what evidence confirms the exchange. A simulated **Unitree G1 with 29 DoF and two Dex3 hands** must then perform the [12-stage procedure](tasks/directional_cooling_demo_v1/measurement_contract.json). Individual segments have passed independent replay. Continuous execution through unloading remains in development.

## Trace an experiment

Follow a sample through the [Task Explorer](viewer/task_explorer_v1/), inspect a control branch, or trace an operation back to its source.

```sh
git clone https://github.com/openags/ScienceGym.git
cd ScienceGym
python -m http.server 8000 --bind 127.0.0.1 --directory viewer/task_explorer_v1
```

Open [localhost:8000](http://localhost:8000/) in your browser.

## Acknowledgements

ScienceGym continues our work on robotic laboratory simulation in [Hooke](https://github.com/RobotEurekaLab/Hooke). We thank the [RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo) team for sharing their approach to reproducible robot policy evaluation across simulation and real-world experiments.

---

[Contributing](CONTRIBUTING.md) · [Apache 2.0](LICENSE) · [Project archive](https://github.com/openags/ScienceGym/blob/18dceb4f4794306bda425d79b2fd31447f4fd163/README.md)
