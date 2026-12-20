# ScienceGym Task Explorer

Explore how research papers become experimental tasks: operations, dependencies, specimen histories, instrument interfaces and completion criteria.

The collection contains **44 task families**: 41 paper-level designs and 3 bounded subsets, with **3,262 operation definitions** and **994 inspection views**. These counts describe static task specifications; robot execution results are reported separately.

## Explore

Open [index.html](index.html) from a local checkout. The viewer runs in a browser with no server or external libraries. GitHub displays the HTML source; [family guides](docs/) and [SVG maps](diagrams/) can be read directly on GitHub.

1. Select a family and a route.
2. Select an operation to inspect its objects, preconditions, outcomes, evidence and recovery options.
3. Open **Dependencies & choices** for ordering and resource constraints, or **Acceptance & unknowns** for completion criteria and missing inputs.
4. Search within a route. Previous/Next and browser history preserve repeated operation occurrences.

| Example | Task guide | Diagram |
| --- | --- | --- |
| Directional radiative cooling | [Experimental branches](docs/cooling.md) | [Map](diagrams/cooling.svg) |
| Acoustic scattering | [Force and orientation comparisons](docs/scattering.md) | [Map](diagrams/scattering.svg) |
| Frictional fluid dynamics | [Flow regimes and measurement records](docs/frictional.md) | [Map](diagrams/frictional.svg) |
| Microsphere optical imaging | [Imaging conditions and controls](docs/microsphere.md) | [Map](diagrams/microsphere.svg) |
| Graphene quantum Hall arrays | [Metrology comparisons](docs/qha.md) | [Map](diagrams/qha.svg) |

## Read a task graph

A route shows the source package's experimental structure. Explicit dependencies determine required order; list membership alone does not. Alternative branches remain alternatives, and a loop shows its template rather than claiming that repetitions have been performed. Robot trajectories are chosen during execution.

Each operation distinguishes source-reported conditions, authored robot interfaces, required observations and unresolved inputs. Numerical analysis and external laboratory services retain their own roles. A static instrument illustration describes an interface; its physical behavior must be validated in the execution environment.

## Sources and files

- `data/<family>.json` contains the inspectable task projection; the matching `.js` file loads it locally.
- `docs/` and `diagrams/` provide Markdown and SVG views.
- `manifest.json` records family scopes and source revisions. Each family includes source links and file hashes; historical archive identifiers retain their original meaning.
- `build.py` and the family adapters generate these views from the task packages. [Adapter notes](docs/ADAPTERS.md) describe the mapping.

The task packages under [`tasks/`](../../tasks/) remain authoritative. Source-publication rights and asset licenses are documented with each package; the repository [license](../../LICENSE) covers the original project code and materials as specified there.

## Build a selected family

From this directory, use a full source commit already published on `origin/main` and an output directory outside the repository:

```sh
python -B build.py --only scattering --source-commit bd55c7c5825b51fb60cc609455b17ad8e2471e93 --output F:/ScienceGym_hub/asset_builds/viewer_scattering
```

The selected task JSON and paired asset sources must match that revision. The command produces its JSON, JavaScript, Markdown and SVG without rebuilding other families.

For development checks, set `SCIENCEGYM_TASKS` to the repository's task directory, then run:

```sh
python -B -m unittest discover -s tests -v
node tests/test_app.js
```

Tests that require optional historical archives or source packages report those dependencies separately.
