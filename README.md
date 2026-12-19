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

**In ScienceGym, agents autonomously build the benchmark from scientific papers.** Our goal is to turn **1,000 papers** across experimental disciplines into a shared laboratory for autonomous generalist scientists.

![From paper to experiment. Experiment builders autonomously construct the benchmark. Research agents test robot policies and report task defects.](docs/sciencegym-overview.png)

[Experiment builders](sciencegym/pipeline/antigravity_paper2robot_workflow.py) translate a paper’s methods into a simulated laboratory, a sequence of robot actions and [criteria for success](sciencegym/pipeline/verifier_gate.py). Research agents run the experiment and [trace failures](sciencegym/eval/failure_taxonomy.py). A missed grasp can prompt a new policy. An unreachable sample can send the task back to its builders.

## Humanoid experiments

![Unitree G1 with two Dex3 hands at the FTIR spectrometer in MuJoCo, shown from two synchronized cameras](docs/ftir-g1.png)

How can a robot measure the correct face of a cooling material? In a MuJoCo reconstruction of a [directional cooling study](https://doi.org/10.1038/s41467-018-07293-9), a **Unitree G1 with dual Dex3 hands** must position a gold reference, exchange it for the sample and preserve its orientation throughout the [FTIR measurement](tasks/directional_cooling_demo_v1/measurement_contract.json).

## Instrument reconstructions

![Seven by seven atlas of 49 ScienceGym CAD models for experimental science](docs/instrument-gallery.png)

[Control panels](docs/instrument-panels.png) &nbsp; · &nbsp; [Agilent 5900 autosampler](docs/instruments/agilent-autosampler.png) &nbsp; · &nbsp; [Bruker ESR5000 sample port](docs/instruments/bruker-sample-port.png)

## Acknowledgements

[Hooke](https://github.com/RobotEurekaLab/Hooke) · [RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo) · [Scaling Laws in Scientific Discovery with AI and Robot Scientists](https://arxiv.org/abs/2503.22444)

---

[Contributing](CONTRIBUTING.md) · [Apache 2.0](LICENSE) · [Project archive](https://github.com/openags/ScienceGym/blob/18dceb4f4794306bda425d79b2fd31447f4fd163/README.md)
