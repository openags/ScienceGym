![ScienceGym — From scientific papers to robot experiments. Conceptual FTIR sample assembly.](docs/sciencegym.svg)

<p align="center">
  <a href="docs/ScienceGym_paper.pdf"><strong>Read the paper</strong></a>
  &nbsp; · &nbsp;
  <a href="viewer/task_explorer_v1/README.md">Task Explorer</a>
  &nbsp; · &nbsp;
  <a href="tasks/directional_cooling_demo_v1/measurement_contract.json">FTIR protocol</a>
  &nbsp; · &nbsp;
  <a href="assets/cooling_scene_assets_v2/README.md">Instrument gallery</a>
</p>

**Can a robot follow a published experiment from sample preparation to a defensible measurement?** ScienceGym turns scientific papers into tasks that specify what a robot must do, which controls it must run, and what evidence would support the result.

> [**Manuscript draft · 17 December 2026 · 20 pages**](docs/ScienceGym_paper.pdf)
>
> The draft reports an earlier 102-paper benchmark. The task collection and the ongoing FTIR study below have separate evaluation criteria.

## Inside the task collection

| Task families | Inspection routes | Operation definitions |
| :---: | :---: | :---: |
| **44** | **994** | **3,262** |

The [interactive explorer](viewer/task_explorer_v1/) covers 41 paper-level designs and 3 bounded subsets. Select a route to trace sample history, inspect dependencies and see which parameters the authors left unspecified. These counts describe static specifications.

```sh
git clone https://github.com/openags/ScienceGym.git
cd ScienceGym
python -m http.server 8000 --bind 127.0.0.1 --directory viewer/task_explorer_v1
```

Open [localhost:8000](http://localhost:8000/) in your browser. The explorer runs locally without a GPU.

## Featured experiment · Directional radiative cooling

Based on [Bhatia et al., *Nature Communications* (2018)](https://doi.org/10.1038/s41467-018-07293-9), this study asks a **Unitree G1 (29 DoF) with two Dex3 hands** to perform a Fourier-transform infrared (FTIR) measurement in MuJoCo.

| Prepare | Measure | Restore |
| --- | --- | --- |
| Pick up the tweezers, turn the specimen and stage it on glass. | Record a gold reference, exchange it for the specimen and acquire the spectrum. | Unload the specimen, return the tools and close the instrument. |
| [Handling method](tasks/directional_cooling_demo_v1/rim_flip_transfer_method.json) | [12 stages · 34 actions](tasks/directional_cooling_demo_v1/measurement_contract.json) | [Closeout verifier](simulation/g1_cooling_demo/verify_public_stage11_12.py) |

**Experimental status** · Individual segments have been replayed independently. Physical unloading and two uninterrupted runs through all 12 stages remain open. The [simulation code](simulation/g1_cooling_demo/) and [instrument dimensions](assets/cooling_scene_assets_v2/dimensions.json) document the implementation.

---

[Contributing](CONTRIBUTING.md) · [Apache 2.0](LICENSE) · [Earlier project notes](https://github.com/openags/ScienceGym/blob/18dceb4f4794306bda425d79b2fd31447f4fd163/README.md)

Third-party assets and publications retain their respective licenses.
