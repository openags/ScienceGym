![ScienceGym — Toward an autonomous generalist scientist](docs/sciencegym.svg)

<p align="center">
  <a href="docs/ScienceGym_paper.pdf" title="Read the paper"><img src="docs/paper.svg" width="30" height="30" align="middle" alt="Paper (PDF)"></a>
  &nbsp;&nbsp; · &nbsp;&nbsp;
  <a href="viewer/task_explorer_v1/README.md">Task Explorer</a>
  &nbsp;&nbsp; · &nbsp;&nbsp;
  <a href="assets/cooling_scene_assets_v2/README.md">Instrument Gallery</a>
  &nbsp;&nbsp; · &nbsp;&nbsp;
  <a href="tasks/directional_cooling_demo_v1/measurement_contract.json">Experiment Protocol</a>
</p>

**ScienceGym is building a benchmark for autonomous scientific research.** Our goal is to translate **1,000 published papers** into long-horizon robotic experiments and ultimately extend the benchmark across **all experimental disciplines**.

A spectrometer can return a plausible reading even when the wrong face of a specimen is exposed. Could a robot catch that mistake, decide which measurements to repeat, and apply the same judgment in an unfamiliar laboratory? **Our central research question is how experimental judgment transfers across disciplines.**

## How experiments and agents co-evolve

**From papers to laboratories.** One group of agents reconstructs the experiment from the paper and its supplementary material. It traces each sample through the procedure, identifies the required controls, and models the surfaces a robot must manipulate using instrument manuals.

**From experiments to better policies.** A second group evaluates robot policies on unseen protocols. When a measurement fails, the trajectory can reveal a missing control, an inaccurate instrument model, or a limitation of the policy. The two groups use these findings to refine future tasks and test new strategies.

## In the lab · Directional radiative cooling

In [Bhatia et al. (2018)](https://doi.org/10.1038/s41467-018-07293-9), a surface’s optical properties help explain how it stays cool under sunlight. Our [FTIR study](simulation/g1_cooling_demo/) isolates one measurement from that work. A simulated **Unitree G1 with 29 DoF and two Dex3 hands** must turn a delicate specimen, measure a gold reference, exchange the samples, and restore the instrument.

The [protocol](tasks/directional_cooling_demo_v1/measurement_contract.json) spans **12 stages and 34 actions**. Individual segments have passed independent replay. Physical unloading and repeatable end-to-end execution remain open.

## Explore the collection

The [Task Explorer](viewer/task_explorer_v1/) maps **44 task families** to **994 routes** and **3,262 operation definitions**. Follow a sample across instruments, inspect a control branch, or trace an operation to its source.

```sh
git clone https://github.com/openags/ScienceGym.git
cd ScienceGym
python -m http.server 8000 --bind 127.0.0.1 --directory viewer/task_explorer_v1
```

Open [localhost:8000](http://localhost:8000/) in your browser.

---

[Contributing](CONTRIBUTING.md) · [Apache 2.0](LICENSE) · [Project archive](https://github.com/openags/ScienceGym/blob/18dceb4f4794306bda425d79b2fd31447f4fd163/README.md)
