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

**ScienceGym turns scientific papers into robotic experiments.** Our goal is to translate **1,000 papers** across experimental disciplines into a shared laboratory where autonomous generalist scientists can learn to act, measure and reason.

## From paper to experiment

![Concept illustration of two agent groups translating papers into task graphs, simulated laboratories and robot policies, with failure analysis feeding back into task design](docs/sciencegym-overview.png)

Two groups of agents build and refine the experiments together. [Experiment builders](sciencegym/pipeline/antigravity_paper2robot_workflow.py) reconstruct instruments, translate methods into task graphs and [define the evidence for success](sciencegym/pipeline/verifier_gate.py). Research agents run robot policies and [trace failures](sciencegym/eval/failure_taxonomy.py) to a decision, a missing step or a flaw in the simulated lab.

## Humanoid experiments

![Unitree G1 with two Dex3 hands at the FTIR spectrometer in MuJoCo, shown from two synchronized cameras](docs/ftir-g1.png)

In a [directional cooling experiment](https://doi.org/10.1038/s41467-018-07293-9), turning a sample over changes what the spectrometer measures. The [FTIR protocol](tasks/directional_cooling_demo_v1/measurement_contract.json) challenges a **Unitree G1 with dual Dex3 hands** to orient the sample, acquire a gold reference and exchange it for the sample in MuJoCo.

## Instrument reconstructions

![Seven by seven atlas of 49 ScienceGym CAD models for experimental science](docs/instrument-gallery.png)

[Control panels](docs/instrument-panels.png) &nbsp; · &nbsp; [Agilent 5900 autosampler](docs/instruments/agilent-autosampler.png) &nbsp; · &nbsp; [Bruker ESR5000 sample port](docs/instruments/bruker-sample-port.png)

## Acknowledgements

[Hooke](https://github.com/RobotEurekaLab/Hooke) · [RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo) · [Scaling Laws in Scientific Discovery with AI and Robot Scientists](https://arxiv.org/abs/2503.22444)

---

[Contributing](CONTRIBUTING.md) · [Apache 2.0](LICENSE) · [Project archive](https://github.com/openags/ScienceGym/blob/18dceb4f4794306bda425d79b2fd31447f4fd163/README.md)
