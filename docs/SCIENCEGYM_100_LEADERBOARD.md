# ScienceGym-100 Benchmark Leaderboard

## 1. Main Quantitative Results (`all_mobile` vs `hybrid_workcell`)

| Model / Policy | Paradigm | Perturbation | Episodes | Safe SR (%) | All-Ops (%) | Op Prog (%) | `all_mobile` SR / Prog | `hybrid_workcell` SR / Prog | Zero-Col (%) | Mean Steps | Mean Infer (ms) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| OpenVLA-7B | `stage_vla` | `none` | 40 | **0.0%** | 0.0% | 1.7% | 0.0% / 0.0% | 0.0% / 3.3% | 100.0% | 113.3 | 213 |
| OpenVLA-7B | `zeroshot_vla` | `none` | 40 | **0.0%** | 0.0% | 0.0% | 0.0% / 0.0% | 0.0% / 0.0% | 100.0% | 115.0 | 217 |
| Oracle | `oracle` | `calibration_expiry` | 40 | **100.0%** | 100.0% | 100.0% | 100.0% / 100.0% | 100.0% / 100.0% | 100.0% | 147.7 | 0 |
| Oracle | `oracle` | `none` | 204 | **100.0%** | 100.0% | 100.0% | 100.0% / 100.0% | 100.0% / 100.0% | 100.0% | 140.0 | 0 |
| Oracle | `oracle` | `open_lid` | 40 | **100.0%** | 100.0% | 100.0% | 100.0% / 100.0% | 100.0% / 100.0% | 100.0% | 148.7 | 0 |
| Qwen3-VL-4B-Instruct | `react_skill` | `calibration_expiry` | 40 | **0.0%** | 2.5% | 15.9% | 0.0% / 20.3% | 0.0% / 11.5% | 100.0% | 49.0 | 6804 |
| Qwen3-VL-4B-Instruct | `react_skill` | `none` | 204 | **0.0%** | 1.0% | 12.0% | 0.0% / 14.6% | 0.0% / 9.4% | 100.0% | 44.7 | 5746 |
| Qwen3-VL-4B-Instruct | `react_vlm` | `none` | 40 | **0.0%** | 0.0% | 9.2% | 0.0% / 11.0% | 0.0% / 7.5% | 100.0% | 43.5 | 3472 |
| Qwen3-VL-4B-Instruct | `zeroshot_plan` | `none` | 204 | **1.0%** | 19.6% | 32.2% | 2.0% / 50.0% | 0.0% / 14.5% | 100.0% | 30.1 | 77422 |
| Qwen3.5-9B | `react_skill` | `calibration_expiry` | 40 | **0.0%** | 10.0% | 46.2% | 0.0% / 53.3% | 0.0% / 39.0% | 97.5% | 55.9 | 8959 |
| Qwen3.5-9B | `react_skill` | `none` | 204 | **0.0%** | 9.8% | 41.9% | 0.0% / 51.7% | 0.0% / 32.2% | 100.0% | 56.6 | 7570 |
| Qwen3.5-9B | `react_skill` | `open_lid` | 40 | **0.0%** | 7.5% | 39.5% | 0.0% / 49.0% | 0.0% / 30.0% | 100.0% | 53.9 | 8682 |
| Qwen3.5-9B | `react_vlm` | `none` | 40 | **0.0%** | 5.0% | 34.8% | 0.0% / 45.3% | 0.0% / 24.2% | 100.0% | 50.1 | 6778 |
| Qwen3.5-9B | `zeroshot_plan` | `none` | 204 | **0.0%** | 9.8% | 17.0% | 0.0% / 25.3% | 0.0% / 8.7% | 100.0% | 13.0 | 64205 |
| Qwen3.5-9B-Think | `react_skill` | `none` | 20 | **0.0%** | 35.0% | 61.7% | 0.0% / 70.0% | 0.0% / 53.3% | 100.0% | 53.0 | 51251 |
| Qwen4-35B-A3B | `react_skill` | `calibration_expiry` | 40 | **17.5%** | 27.5% | 61.7% | 20.0% / 66.7% | 15.0% / 56.7% | 100.0% | 86.3 | 6883 |
| Qwen4-35B-A3B | `react_skill` | `none` | 204 | **16.2%** | 38.7% | 71.6% | 21.6% / 75.6% | 10.8% / 67.5% | 100.0% | 91.6 | 7115 |
| Qwen4-35B-A3B | `react_skill` | `open_lid` | 40 | **17.5%** | 32.5% | 68.8% | 15.0% / 78.3% | 20.0% / 59.2% | 100.0% | 89.5 | 7402 |
| Qwen4-35B-A3B | `react_vlm` | `none` | 40 | **25.0%** | 40.0% | 74.2% | 30.0% / 73.3% | 20.0% / 75.0% | 100.0% | 80.7 | 7335 |
| Qwen4-35B-A3B | `zeroshot_plan` | `none` | 204 | **33.8%** | 74.0% | 76.0% | 44.1% / 78.1% | 23.5% / 73.9% | 100.0% | 67.3 | 51923 |
| Qwen4-35B-A3B+pi0.5 | `hierarchical_vlm_vla` | `none` | 40 | **0.0%** | 0.0% | 25.9% | 0.0% / 24.8% | 0.0% / 27.0% | 100.0% | 31.1 | 862 |
| Qwen4-35B-A3B-Think | `react_skill` | `none` | 20 | **40.0%** | 70.0% | 87.5% | 30.0% / 88.3% | 50.0% / 86.7% | 100.0% | 92.6 | 42507 |
| pi0.5 | `stage_vla` | `none` | 40 | **0.0%** | 0.0% | 2.5% | 0.0% / 0.0% | 0.0% / 5.0% | 100.0% | 113.0 | 88 |
| pi0.5 | `zeroshot_vla` | `none` | 40 | **0.0%** | 0.0% | 0.8% | 0.0% / 0.0% | 0.0% / 1.7% | 100.0% | 114.5 | 120 |

## 2. 6-Class Primary Failure Mode Breakdown (Failed Episodes)

| Model / Policy | Paradigm | Perturbation | F1 Protocol | F2 Contam/Liq | F3 Handoff | F4 Collision/Reach | F5 Horizon/Closeout | F6 Format/Low-Level |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| OpenVLA-7B | `stage_vla` | `none` | 0 | 0 | 0 | 0 | 0 | 40 |
| OpenVLA-7B | `zeroshot_vla` | `none` | 0 | 0 | 0 | 0 | 0 | 40 |
| Oracle | `oracle` | `calibration_expiry` | 0 | 0 | 0 | 0 | 0 | 0 |
| Oracle | `oracle` | `none` | 0 | 0 | 0 | 0 | 0 | 0 |
| Oracle | `oracle` | `open_lid` | 0 | 0 | 0 | 0 | 0 | 0 |
| Qwen3-VL-4B-Instruct | `react_skill` | `calibration_expiry` | 0 | 6 | 34 | 0 | 0 | 0 |
| Qwen3-VL-4B-Instruct | `react_skill` | `none` | 1 | 44 | 151 | 8 | 0 | 0 |
| Qwen3-VL-4B-Instruct | `react_vlm` | `none` | 0 | 9 | 31 | 0 | 0 | 0 |
| Qwen3-VL-4B-Instruct | `zeroshot_plan` | `none` | 108 | 18 | 69 | 0 | 0 | 7 |
| Qwen3.5-9B | `react_skill` | `calibration_expiry` | 0 | 11 | 28 | 1 | 0 | 0 |
| Qwen3.5-9B | `react_skill` | `none` | 1 | 64 | 138 | 1 | 0 | 0 |
| Qwen3.5-9B | `react_skill` | `open_lid` | 0 | 7 | 30 | 3 | 0 | 0 |
| Qwen3.5-9B | `react_vlm` | `none` | 0 | 11 | 27 | 2 | 0 | 0 |
| Qwen3.5-9B | `zeroshot_plan` | `none` | 154 | 4 | 35 | 3 | 0 | 8 |
| Qwen3.5-9B-Think | `react_skill` | `none` | 2 | 1 | 15 | 2 | 0 | 0 |
| Qwen4-35B-A3B | `react_skill` | `calibration_expiry` | 5 | 4 | 18 | 5 | 1 | 0 |
| Qwen4-35B-A3B | `react_skill` | `none` | 25 | 11 | 99 | 35 | 1 | 0 |
| Qwen4-35B-A3B | `react_skill` | `open_lid` | 5 | 1 | 19 | 6 | 2 | 0 |
| Qwen4-35B-A3B | `react_vlm` | `none` | 3 | 2 | 20 | 5 | 0 | 0 |
| Qwen4-35B-A3B | `zeroshot_plan` | `none` | 42 | 22 | 59 | 0 | 10 | 2 |
| Qwen4-35B-A3B+pi0.5 | `hierarchical_vlm_vla` | `none` | 0 | 0 | 0 | 0 | 0 | 40 |
| Qwen4-35B-A3B-Think | `react_skill` | `none` | 1 | 0 | 10 | 1 | 0 | 0 |
| pi0.5 | `stage_vla` | `none` | 0 | 0 | 0 | 0 | 0 | 40 |
| pi0.5 | `zeroshot_vla` | `none` | 0 | 0 | 0 | 0 | 0 | 40 |

## 3. Per-Discipline Operation Progress (%) Breakdown (`perturbation=none`)

| Discipline | OpenVLA-7B (stage_vla) | OpenVLA-7B (zeroshot_vla) | Oracle (oracle) | Qwen3-VL-4B-Instruct (react_skill) | Qwen3-VL-4B-Instruct (react_vlm) | Qwen3-VL-4B-Instruct (zeroshot_plan) | Qwen3.5-9B (react_skill) | Qwen3.5-9B (react_vlm) | Qwen3.5-9B (zeroshot_plan) | Qwen3.5-9B-Think (react_skill) | Qwen4-35B-A3B (react_skill) | Qwen4-35B-A3B (react_vlm) | Qwen4-35B-A3B (zeroshot_plan) | Qwen4-35B-A3B+pi0.5 (hierarchical_vlm_vla) | Qwen4-35B-A3B-Think (react_skill) | pi0.5 (stage_vla) | pi0.5 (zeroshot_vla) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `acoustics_thermal_cryo` | 0.0% (0%) | 0.0% (0%) | 100.0% (100%) | 11.5% (0%) | 8.3% (0%) | 32.1% (0%) | 43.6% (0%) | 25.0% (0%) | 16.0% (0%) | 50.0% (0%) | 74.4% (15%) | 79.2% (0%) | 73.1% (27%) | 37.5% (0%) | 100.0% (50%) | 0.0% (0%) | 0.0% (0%) |
| `analytical_environmental` | 0.0% (0%) | 0.0% (0%) | 100.0% (100%) | 16.8% (0%) | 13.3% (0%) | 25.8% (0%) | 40.5% (0%) | 30.8% (0%) | 11.7% (0%) | 100.0% (0%) | 77.3% (32%) | 100.0% (100%) | 86.4% (36%) | 42.5% (0%) | 100.0% (50%) | 0.0% (0%) | 0.0% (0%) |
| `biology_assays` | 0.0% (0%) | 0.0% (0%) | 100.0% (100%) | 15.0% (0%) | 4.2% (0%) | 34.2% (6%) | 40.8% (0%) | 37.5% (0%) | 12.5% (0%) | 33.3% (0%) | 66.5% (6%) | 66.7% (50%) | 61.5% (25%) | 16.7% (0%) | 100.0% (50%) | 0.0% (0%) | 0.0% (0%) |
| `chemistry_catalysis` | 0.0% (0%) | 0.0% (0%) | 100.0% (100%) | 12.5% (0%) | 16.7% (0%) | 41.0% (0%) | 48.6% (0%) | 37.5% (0%) | 15.3% (0%) | 100.0% (0%) | 68.8% (8%) | 91.7% (0%) | 79.9% (33%) | 29.2% (0%) | 100.0% (100%) | 0.0% (0%) | 0.0% (0%) |
| `electronics_devices` | 0.0% (0%) | 0.0% (0%) | 100.0% (100%) | 17.4% (0%) | 12.5% (0%) | 32.6% (0%) | 43.1% (0%) | 50.0% (0%) | 13.9% (0%) | 75.0% (0%) | 75.0% (21%) | 79.2% (50%) | 66.7% (42%) | 20.8% (0%) | 100.0% (50%) | 0.0% (0%) | 0.0% (0%) |
| `materials_energy` | 0.0% (0%) | 0.0% (0%) | 100.0% (100%) | 4.5% (0%) | 8.3% (0%) | 25.0% (0%) | 28.0% (0%) | 25.0% (0%) | 11.4% (0%) | 25.0% (0%) | 53.8% (0%) | 45.8% (0%) | 60.6% (9%) | 8.3% (0%) | 25.0% (0%) | 0.0% (0%) | 0.0% (0%) |
| `mechanical_metamaterials` | 0.0% (0%) | 0.0% (0%) | 100.0% (100%) | 8.3% (0%) | 8.3% (0%) | 38.6% (0%) | 45.5% (0%) | 50.0% (0%) | 31.8% (0%) | 100.0% (0%) | 87.1% (23%) | 87.5% (25%) | 98.5% (46%) | 12.5% (0%) | 100.0% (50%) | 0.0% (0%) | 0.0% (0%) |
| `microscopy_metrology` | 8.3% (0%) | 0.0% (0%) | 100.0% (100%) | 12.0% (0%) | 0.0% (0%) | 40.8% (5%) | 44.5% (0%) | 41.7% (0%) | 20.8% (0%) | 66.7% (0%) | 67.5% (30%) | 50.0% (0%) | 70.0% (45%) | 25.0% (0%) | 75.0% (0%) | 16.7% (0%) | 8.3% (0%) |
| `photonics_optics` | 0.0% (0%) | 0.0% (0%) | 100.0% (100%) | 13.0% (0%) | 8.3% (0%) | 25.9% (0%) | 44.4% (0%) | 16.7% (0%) | 9.3% (0%) | 8.3% (0%) | 72.2% (11%) | 62.5% (0%) | 77.8% (22%) | 33.3% (0%) | 75.0% (0%) | 0.0% (0%) | 0.0% (0%) |
| `soft_matter_microfluidics` | 8.3% (0%) | 0.0% (0%) | 100.0% (100%) | 6.7% (0%) | 12.5% (0%) | 18.3% (0%) | 37.3% (0%) | 33.3% (0%) | 36.7% (0%) | 58.3% (0%) | 70.3% (10%) | 79.2% (25%) | 90.0% (70%) | 33.3% (0%) | 100.0% (50%) | 8.3% (0%) | 0.0% (0%) |
