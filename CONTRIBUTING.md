# Contributing to ScienceGym

Help turn scientific papers into source-linked robot tasks and build the instruments those tasks require. The release includes static task families and MuJoCo manipulation models for a Unitree G1 with two Dex3 hands. The [instrument guide](docs/instrument-reconstructions.md) explains how to rebuild assets and load them into a robot scene; each task or model states its implemented scope.

## Start with one bounded contribution

1. Read the repository [README](README.md) and one relevant task's TASK_DESIGN.md. Paper converters must follow the [conversion workflow](docs/contributing/PAPER_TO_ROBOT_WORKFLOW.md), including causal planning, physical decomposition, the saved package role map and visibility/adapter processing. For a safe mechanical example, use [directional cooling](tasks/directional_cooling_operations_v2/TASK_DESIGN.md).
   Equipment contributors must also read the [equipment reconstruction standard](docs/contributing/EQUIPMENT_MODELING_STANDARD.md), search the actual product's resources before modeling, and plan the required reference comparisons and robot interactions.
2. Search open and closed issues, pull requests and `tasks/` for the DOI, title and device name. A preprint, journal version and correction usually belong to one source family, not three independent tasks.
3. Open or join an issue. State the DOI or asset ID, exact deliverable, affected branches, access status, likely gaps and what another contributor can do in parallel. Use the paper or asset issue template. Claim ownership by agreement in that issue; an assignment or comment does not grant repository permissions.
4. Choose the smallest reviewable unit: a source audit, one preparation branch with coverage dispositions, an asset with affordances, a task binding, or evaluator tests. Identify interfaces before collaborators edit overlapping files.
5. Submit a focused pull request with evidence and limitations. A complete task-design submission needs a whole-paper coverage map even when some branches remain gated or deferred. A branch-only PR must say so.

## Contribution tracks

- **Task only:** evidence, complete coverage inventory, robot operations, dependencies, controls, lineage and explicit unknowns. List unbuilt assets; do not wait for CAD
- **Assets only:** licensed or original geometry plus scale, states, interaction metadata, screenshots and limitations. Equipment must follow the real product or documented custom apparatus, with identity/resource research, reference comparison and operation coverage under the equipment standard
- **Task binding:** map stable task IDs to concrete asset instances, stations, controls and observations; demonstrate representative interactions at the claimed level
- **Evaluator and tests:** add trusted completion contracts and positive/negative tests, keeping agent and evaluator visibility separate
- **Documentation and review:** improve onboarding, audit source claims, test instructions or record reproducible defects

## Roles and handoffs

Roles describe responsibilities, not assigned people or promised permissions. One contributor may hold several roles, but an independent review should examine consequential source and evaluation claims.

| Role | Owns | Handoff evidence |
| --- | --- | --- |
| Source reviewer | Access, version, rights, source locators | Source audit and coverage dispositions |
| Task author | Robot actions, branches, lineage and gaps | Task package and operation walkthrough |
| Asset author | Geometry, states, affordances and provenance | Asset record and screenshots |
| Integrator | Task-to-scene mappings and interface compatibility | Binding map and exercised cases |
| Evaluator reviewer | Completion predicates and leakage checks | Positive and negative tests |
| Maintainer | Scope, review resolution and release decision | Recorded acceptance at a stated readiness level |

Agree on IDs, coordinate conventions and ownership in the issue before parallel work. Use small linked PRs when assets, task design and bindings have different readiness. Unresolved decisions should name the affected files, a proposed next step and the person who has agreed to resolve them. If work is paused, leave a handoff with current status; do not silently duplicate someone else's draft.

## Branches and pull requests

Use a fork if you lack write access, or an authorized feature branch such as `task/cooling-cover-handling` or `asset/film-holder`. Keep generated renders, source downloads, secrets and local paths out of unrelated diffs. Do not rewrite historical review receipts to make them describe a new revision; add a dated receipt and reference the tested revision.

A PR should link its issue, summarize the exact scope, distinguish source facts from authored choices, list gaps and readiness claims, and include commands with actual results. Explain changes to stable IDs, visibility or acceptance rules. If an interface breaks compatibility, record the migration and affected consumers. A merged draft remains a draft until the stronger gate is independently evidenced. Merge authority belongs to the repository's maintainers.

## Run the checks that exist

From the repository root, with Python 3.9+ and Node.js on PATH:

```sh
python3 -B scripts/verify_release.py
```

This checks JSON syntax, English hygiene, verifier regressions, explorer semantics, JavaScript/mock-DOM display contracts and frozen image hashes. It does not discover every task package's tests, enforce a universal task/asset schema, use a real browser or execute a robot. Run relevant package tests separately; the paper guide gives a verified example. Record failed or unavailable checks honestly. Do not claim CI ran unless an actual CI result exists.

## Acceptance and reviewer decisions

Use the [readiness rubric and PR checklist](docs/contributing/REVIEW_CHECKLIST.md). Reviewers should request changes for generic “prepare sample” steps with hidden manipulation; omitted controls or destructive allocation; invented source procedures; unknowns converted into defaults; evaluator answers exposed to the actor; unlicensed source/CAD/texture redistribution; or attractive assets with no task-relevant affordances.

The [mandatory paper-conversion review](docs/contributing/REVIEW_CHECKLIST.md#mandatory-paper-conversion-review) requires a complete declared-scope planning walkthrough and an artifact-role map: goals and initial resources must support explicit robot operations, dependencies, conditions, sample histories and recovery. Save authoritative source JSON/Markdown separately from derived viewer records and filtered actor inputs. A new schema requires an explicit adapter and validation before claiming viewer/runtime support.

The [mandatory equipment review](docs/contributing/REVIEW_CHECKLIST.md#mandatory-equipment-review) applies to new equipment and substantive revisions. Missing product/resource evidence, generic replacement geometry, wrong scale, absent operating parts or missing reference/model comparisons block acceptance as faithful equipment. A static release pass does not clear that review. Reviewers must inspect the real references and model evidence and record decisions against the exact revision; the current verifier does not automate visual fidelity assessment.

When the paper omits hands-on detail, authors must [reconstruct the missing operation chain](docs/contributing/PAPER_TASK_GUIDE.md#reconstruct-omitted-physical-work), documenting assumptions, reasoning and alternatives separately from source-reported facts. Unknown parameters and execution qualification remain explicit; they do not justify hiding required manual work in an unnamed service.

A draft with visible execution gaps can be accepted as a design contribution. A missing source dependency that prevents defensible extraction blocks a stronger source-complete claim. A missing grasp or calibration input blocks affected execution, not unrelated evidence review. Every acceptance should name its scope and readiness level rather than calling the task simply “done.”

Draft acceptance does not grant equipment fidelity or functional readiness. Historical scenes and frozen receipts retain their original scope; a redesigned asset needs a new version and a new equipment review rather than a rewritten historical approval.
