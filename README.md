![ScienceGym — Experiment builders translate papers into simulated robot tasks. Research agents evaluate policies and report task defects to the builders.](docs/sciencegym-overview.png)

<p align="center">
  <a href="docs/ScienceGym_paper.pdf"><strong>Paper</strong></a>
  &nbsp;&nbsp; · &nbsp;&nbsp;
  <a href="viewer/task_explorer_v1/README.md">Task Explorer</a>
  &nbsp;&nbsp; · &nbsp;&nbsp;
  <a href="#instrument-reconstructions">Instrument Gallery</a>
  &nbsp;&nbsp; · &nbsp;&nbsp;
  <a href="tasks/directional_cooling_demo_v1/measurement_contract.json">Experiment Protocol</a>
</p>

**ScienceGym turns scientific papers into robotic experiments through two groups of agents.** [Experiment builders](sciencegym/pipeline/antigravity_paper2robot_workflow.py) reconstruct the laboratory, compile the procedure and [verify the task](sciencegym/pipeline/verifier_gate.py). Research agents test policies, [trace failures](sciencegym/eval/failure_taxonomy.py) and return defects to the builders. [Held-out tasks](sciencegym/eval/task_splits.py) stay fixed during policy development.

Our goal is to translate **1,000 papers** into long-horizon experiments and advance autonomous generalist scientists across **all experimental disciplines**.

## Humanoid experiments · Infrared spectroscopy

![Simultaneous wide and close views of a Unitree G1 reaching for the spectrometer in MuJoCo](docs/ftir-g1.png)

*MuJoCo simulation · Unitree G1 (29 DoF) with two Dex3 hands. The two cameras show the same instant.*

A spectrometer can return a plausible reading even when the wrong face of a sample is exposed. In our [directional cooling study](simulation/g1_cooling_demo/), inspired by [Bhatia et al. (2018)](https://doi.org/10.1038/s41467-018-07293-9), the robot must orient the sample, record a gold reference and exchange the two at the measurement port. Individual segments have passed independent replay. Continuous execution of the [12-stage protocol](tasks/directional_cooling_demo_v1/measurement_contract.json) through unloading remains in development.

## Instrument reconstructions

![Thirty instrument models for spectroscopy, microscopy, chromatography, materials processing and sample handling](docs/instrument-gallery.png)

<details>
<summary><strong>Explore 20 more instruments</strong> · Thermal analysis, surface treatment and laboratory equipment</summary>

![Twenty additional laboratory models, from vacuum ovens to thermal cyclers](docs/instrument-gallery-extended.png)

</details>

**Inspect the interfaces** · [Agilent 5900](docs/instruments/agilent-5900.png) / [Autosampler](docs/instruments/agilent-autosampler.png) &nbsp; · &nbsp; [Bruker ESR5000](docs/instruments/bruker-esr5000.png) / [Sample port](docs/instruments/bruker-sample-port.png)

*These CAD renders show the modeled equipment. Robot interaction tests are ongoing.*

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
