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

**ScienceGym turns published methods into experiments a robot can perform.** Our aim is to bring **1,000 papers** across experimental disciplines into a shared laboratory for autonomous generalist scientists.

![Experiment builders compile a radiative cooling paper into a task graph. Research agents run the G1 policy and report defects.](docs/sciencegym-overview.png)

[Experiment builders](sciencegym/pipeline/antigravity_paper2robot_workflow.py) reconstruct the lab and [define what counts as success](sciencegym/pipeline/verifier_gate.py). Research agents [trace failures](sciencegym/eval/failure_taxonomy.py) to the policy or the task, keeping [held-out tasks](sciencegym/eval/task_splits.py) fixed.

## Humanoid experiments · Infrared spectroscopy

![Simultaneous wide and close views of a Unitree G1 reaching for the spectrometer in MuJoCo](docs/ftir-g1.png)

*MuJoCo simulation · Unitree G1 (29 DoF) with two Dex3 hands. The two cameras show the same instant.*

A spectrometer can return a plausible reading even when the wrong face of a sample is exposed. In our [directional cooling study](simulation/g1_cooling_demo/), inspired by [Bhatia et al. (2018)](https://doi.org/10.1038/s41467-018-07293-9), the robot must orient the sample, record a gold reference and exchange the two at the measurement port. Individual segments have passed independent replay. Continuous execution of the [12-stage protocol](tasks/directional_cooling_demo_v1/measurement_contract.json) through unloading remains in development.

## Instrument reconstructions

![Four instrument models with views of the controls and cover](docs/instrument-panels.png)

We checked these four CAD models against manufacturer photos and manuals. Their closed dimensions match the published specifications. Control positions are estimated from images. Physical actuation remains unverified.

<details>
<summary><strong>Explore 48 earlier CAD studies</strong> · Scale and control layouts under review</summary>

![Spectroscopy, microscopy, chromatography and materials processing models](docs/instrument-gallery.png)

![Sample handling, thermal analysis and laboratory equipment models](docs/instrument-gallery-extended.png)

**Inspect the interfaces** · [Agilent 5900](docs/instruments/agilent-5900.png) / [Autosampler](docs/instruments/agilent-autosampler.png) &nbsp; · &nbsp; [Bruker ESR5000](docs/instruments/bruker-esr5000.png) / [Sample port](docs/instruments/bruker-sample-port.png)

</details>

## Trace an experiment

Follow a sample through the [Task Explorer](viewer/task_explorer_v1/), inspect a control branch, or trace an operation back to its source.

```sh
git clone https://github.com/openags/ScienceGym.git
cd ScienceGym
python -m http.server 8000 --bind 127.0.0.1 --directory viewer/task_explorer_v1
```

Open [localhost:8000](http://localhost:8000/) in your browser.

## Acknowledgements

[Hooke](https://github.com/RobotEurekaLab/Hooke) · [RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo) · [Scaling Laws in Scientific Discovery with AI and Robot Scientists](https://arxiv.org/abs/2503.22444)

---

[Contributing](CONTRIBUTING.md) · [Apache 2.0](LICENSE) · [Project archive](https://github.com/openags/ScienceGym/blob/18dceb4f4794306bda425d79b2fd31447f4fd163/README.md)
