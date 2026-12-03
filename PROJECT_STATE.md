# ScienceGym 项目实时总控看板（PROJECT_STATE）

> **单一事实源**（就地更新，不建历史副本） | 最后更新：2026-12-03  
> 本地总控目录：`F:\ScienceGym_hub\` | 本地主代码库：`F:\ScienceGym\` | 4090 工作区：`10.5.174.93:/home/amax/data/media/xyl_ps/scigym`

---

## 1. 当前唯一北极星目标（Paper 1 闭环）

- **主线硬件**：**Unitree G1 29DoF + 双 Dex3-1 三指手**（Panda / H2 / Inspire 全部归档为历史记录）。
- **核心交付**：在现有完整实验室中，从声明初态出发，**不断开地连续完成 1 次（目标 2 次）定向辐射制冷白色见证样片的 12 阶段 FTIR 测量物理闭环**（无 grasp weld、无状态重置、独立零误差物理重放通过），同步 Overleaf 论文 **v0.3** 并瘦身统一 GitHub `main`。
- **当前暂停**：暂停追加 `PAPER_CANDIDATES.md`（已有 441 篇）；Proposal 的细胞微孔板 6 场景与跨月记忆评测归为 **Stage 2 / Future Work**。

---

## 2. 本轮治理与核心突破（2026-12-02 ~ 12-03）

1. **建立 `F:\` 本地总控与防膨胀治理**：建好 `F:\ScienceGym_hub\`（含 `AGENTS.md` 硬护栏、`PROJECT_STATE.md`、Overleaf 手稿、EN v5 3 页 Proposal、全部已验证里程碑视频/JSON）。
2. **清理 4090 过度膨胀存储**：归档根目录 1,269 个散落文件至 `_archive_logs_202611/`；审计 2,584 个仿真目录并安全清理 1,603 个无引用失败试次，**立省 125.25 GB**（`simulation/` 从 319 GB → 202 GB）；新建 `_scratch_runs/` 严格控制在 **324 KB**。
3. **抢救 11-07~11-09 纯代码并推送轻量干净分支 `feat/g1-dex3-ftir`**：
   - 4090 `dev/g1-dex3-ftir-clean-20261202` 保持原子干净提交（工作区脏文件 275,000 → **0**）：
     - `7e66dedd`：抢救 544 个纯代码/文档/小资产文件 + 防膨胀 `.gitignore` 与 `AGENTS.md`
     - `6186cc3f`：修复 `verify_tool_grasp.py` 中 3 项滞后阶段边界断言（**零物理放宽**）：实测 `candidate_02` 开镊前漂移 `2.155 mm <= 3.0 mm`、主动检测 `16.000 s`（手腕误差 `0.026 mm`）、终态顺序严格单调
     - `b4156e7d`：彻底修复 `ObservedSupportPlacement` 4 项根因缺陷 + `HeldArmApproach` 对称左肩分离保护
     - `2b9b2054`：新增可独立哈希验证的 2 对玻片刚度声明模块 `staging_slide_contact_revision.py`、5.5× 加速且逐比特等价的 `support_placement_audit.py`、以及无 650 文件冗余拷贝的正式恒定 `12.5 µs` 运行器 `run_observed_support_placement.py`
   - **GitHub 瘦身分支已上线**：基于干净 `main` (`f3f1a6f9`) 打包 1,000 个纯代码/文档/任务文件（未压缩 9.79 MB、零 `>5 MB` 文件、零大二进制历史），在 `F:\ScienceGym` 提交为 **`a91ac174`** 并推送至 `origin/feat/g1-dex3-ftir`；同步删除了远端 3 个废弃分支（`wip/runtime-evidence-upload-b95b175a`、`docs/paper-to-robot-workflow-755a258`、`pilot/directional-cooling-reconstruction`）。
4. **M1 里程碑正式锁定 — 恒定 `12.5 µs` 支撑放置全检通过 + 独立零误差重放 11/11 签章**：
   - 4090 正式包 `analysis/measurement_flat_observed_support_placement_02`（`657 MB`，零 650 文件冗余）以恒定 `dt = 12.5 µs` 连续跑通 **`4,800,001` 步（`60.00 s`）**，随后经 `verify_observed_support_placement.py` **无控制器独立物理重放 11/11 全过**（耗时 `1h 59m`，`physical_review.json` + 3 张关键帧已归档至 `F:\ScienceGym_hub\milestones\09_placement_12p5us_verified\`）：
     - **逐比特零误差复现**：`maximum_q_error = 0.0`、`maximum_v_error = 0.0`、`maximum_sensor_error = 0.0`（60,001 包）、`maximum_depth_error = 0.0`、`maximum_rgb_error = 0.0`（120 帧 1280×720 RGB-D）、`native_report_reproduced = true`、`staging_slide_contact_revision.verify()` 双向校验通过；
     - **双玻片均载与零放宽边界**：`staging_a = 0.010723 N`、`staging_b = 0.011047 N`（总和与样片自重 `0.021770 N` 吻合至 11 位有效数字）、残余工具力 **`0.0 N`**、最大指力 `3.406 N <= 4.0 N`、工具漂移 `1.346 mm <= 3.0 mm`、足底漂移 `80.9 nm`、面位误差 **`0.409 mm`**、倾角 **`0.526 µrad`**、最大穿透 **`80.65 nm`**（低于 `20 µm` 上限 248 倍）、零涂层接触、开夹前连续支撑 **`11.767 s`**、终态连续稳定支撑 **`28.062 s`**；
     - **新鲜 RGB-D 双帧确认**：`59.50 s`（误差 `0.382 mm`）与 `60.00 s`（误差 `0.405 mm`）均绑定原生重放帧通过，帧间位移 **`34.9 µm <= 300 µm`**。
5. **M2 里程碑正式锁定 — 350.60 s 公开传感器 Stage 7–8 连续运行 17/17 通过 + 独立零误差重放 19/19 签章**：
   - **关键几何结论**：实测三指持镊状态下 `right_hand_thumb_2_link` 低于镊底 `10.36 mm`，无法在 `1.0 mm` 贴台 `materials_glass_slide` 上平放或斜放（`≥ 10°` 释放穿透 `90.5 µm > 20 µm`）；而契约规定的 **`carrier_tray`** 高出台面 `50 mm`（`max_z = 0.900 m`），后续整链将按契约回归 `carrier_tray` 归还路径。
   - **零特权 root 连续贯通 Stage 7–8**：新增统一编排器 `ftir_continuous_orchestrator.py` 与独立无控制器重放校验器 `verify_public_stage78.py`，以纯原生编码器 + IMU（`RollingFootOdometry`）+ 2 Hz 头部深度投影 ICP（`MapLocalization`）一口气跑通 7 个连续阶段（`open` → `handoff` → `reference` → `close_handoff` → `close` → `walk_handoff` → `station_keys` 5 段步行 + `BACKGROUND → ENTER` + 12 s 背景采集），正式包 `analysis/measurement_public_stage78_01`（`1.3 GB`，`1,850,496` 步）经无控制器独立重放 **19/19 全过**（`physical_review.json` + 2 张关键帧已归档至 `F:\ScienceGym_hub\milestones\10_public_stage78_verified\`）：
     - **逐比特零误差复现**：`maximum_q_error = 0.0`、`maximum_v_error = 0.0`、`maximum_sensor_error = 0.0`（350,600 包）、`248 / 248` 帧 `head_depth` SHA-256 全匹配、`554 / 554` 帧工位 RGB-D `maximum_rgb_error = 0.0` & `maximum_depth_error = 0.0`、`slider_retention_review.json`（600 s 保持校验、0.8 N 摩擦上限零改动）双向校验通过；
     - **全程零特权与零违规**：公开根部定位最大水平误差 **`0.623 mm`**（阶段交接 `0.000–0.007 mm`）、非预期接触穿透 **`0.0 µm`**、最大指力 `2.79 N <= 4.0 N`、金参考 `54,570 / 54,570` 审计样本持续稳定装入、`BACKGROUND` (`309.54 s`) → `ENTER` (`337.28 s`) → 12 s 采集完成 (`349.28 s`，`physical_procedure_valid = true`)。
6. **Overleaf v0.3 编译零警告通过（已同步 M1 + M2 双里程碑重放签章，待刷新授权推送）**：
   - `F:\ScienceGym_hub\paper\` 已同步 M1（11/11）与 M2（19/19）独立重放签章结果并同步到 4090 `sciencegym-overleaf`，`python3 scripts/build.py` 零警告通过（24 页，预览 PDF 见 `F:\ScienceGym_hub\paper\build\ScienceGym_v0.3_preview.pdf`）。
   - 因 4090 上 Overleaf Git 凭证缓存已于 11-05 过期，待用户刷新 Overleaf Git Token 后即可一键 `git push origin main`。

---

## 3. 首个完整 FTIR Demo（12 阶段）状态表

| 阶段 | 内容 | 单段验证状态 | 连续主链接入状态 | 关键证据 / 备注 |
| :---: | :--- | :---: | :---: | :--- |
| 1 | 初始检查（对象/设备就绪） | 🟢 通过 | 🟢 已接入 | 初始场景与无碰撞检查通过 |
| 2 | 接近并抓取镊子 | 🟢 通过 | 🟢 已接入 | `dex3_groot_station_approach_01` (8/8), `dex3_visual_carry_08` (27/27) |
| 3 | 携镊跨工位到材料工位 | 🟢 通过 | 🟢 校验已修 (`6186cc3f`) | `candidate_02` 9m28.5s：开镊前漂移 2.155 mm、检测 16.000 s |
| 4 | 夹取白色见证样片 + 翻面 | 🟢 通过 | 🟢 悬停已过 (19/19) | `opened_sample_cycle_04` (19/19, 0.104 mm)；`candidate_02` 翻面悬停 (19/19, 0.435 mm) |
| 5–6 | 携样放置到双玻片 + 工具暂存 | 🟢 恒定 `12.5 µs` 独立重放 **11/11 通过** (`2b9b2054`) | 🟡 放置已锁；工具归还路径明确为 `carrier_tray` | `placement_02` 60.00s / 4,800,001 步严格 `0.0` 误差复现（`0.409 mm`, `80.65 nm`, 2/2 RGB-D）；实测 `1 mm` 玻片不可平放，后续按契约走 `carrier_tray`（`+50 mm`） |
| 7 | 开盖、取保护盖、装金参考件 | 🟢 公开传感器独立重放 **19/19 通过** | 🟢 已连续贯通 Stage 7–8（零特权 root） | `measurement_public_stage78_01` 350.60s / 1,850,496 步严格 `0.0` 误差复现（`0.623 mm` 公开定位误差，`0.0 µm` 非预期接触） |
| 8 | 关盖并按 `BACKGROUND / ENTER` | 🟢 公开传感器独立重放 **19/19 通过** | 🟢 已与 Stage 7 无重置连续打通 | 5 段空手步行 + RGB-D 识别 + `BACKGROUND` (`309.54s`) → `ENTER` (`337.28s`) → 12 s 采集完成（`physical_procedure_valid = true`） |
| 9 | 开盖换下金参考、装白样片 | 🟡 子技能齐备 | 🔴 待串入编排器 | 复用 Stage 4/6/7 + `ReferenceRetrievalController` |
| 10 | 关盖并按 `SAMPLE / ENTER` | 🟢 通过 | 🔴 待接 Stage 9 | `measurement_ftir_sample_key_15` **15/15 通过**（36.79s） |
| 11–12 | 卸载白样片 + 归还工具/关盖收尾 | 🟡 复用 Stage 2/4/7 | 🔴 待串入编排器 | 详见 `audits/STAGE7_12_INTEGRATION_PLAN.md` |

**完整连续 Demo 通关计数**：`0 / 2`（完整 11 分支：`0 / 11`）。

---

## 4. 待用户确认 / 处理事项

1. **Overleaf 推送授权刷新**：v0.3 稿件已在 4090 `/home/amax/data/media/xyl_ps/scigym/sciencegym-overleaf` 编译零警告通过并提交（`d613173`），但 Overleaf Git Token 缓存已过期。请在 4090 执行 `git push origin main` 输入 Overleaf Git Token，或直接将 `F:\ScienceGym_hub\paper\` 中更新的 7 个 `.tex` 文件上传到 Overleaf 网页端。
2. **GitHub 历史 Draft PR 与遗留大分支处理**：`feat/g1-dex3-ftir` 已作为干净替代分支推送上线，确认是否关闭 Draft PR #3（`pilot/manipulation-refinement`）与 Draft PR #4（旧 36 GB `wip/cooling-contact-runtime`）并删除这两条远端旧分支。
3. **下一步 M3 规划**：M1（恒定 `12.5 µs` 放置 11/11）与 M2（350.60 s 零特权 Stage 7–8 19/19）均已独立零误差重放锁定；下一阶段推进 **M3**（在 `ftir_continuous_orchestrator.py` 中续接 Stage 9–12：返回开盖卸载金参考 → `carrier_tray` 工具交接与白样片装入 IntegratIR → `SAMPLE / ENTER` + 卸载归位）。

---

## 5. 核心资产与唯一权威入口

- **静态任务库（44 族 / 3,262 操作）**：`F:\ScienceGym\tasks\`（Git `main` 已同步，22 MB）
- **Overleaf 论文手稿（本地 v0.3）**：`F:\ScienceGym_hub\paper\`
- **Research Proposal 定稿（英文 v5，3 页）**：`F:\ScienceGym_hub\proposal\`
- **已验收里程碑视频与证据**：`F:\ScienceGym_hub\milestones\`（含最新 `09_active_placement_blocker\placement_pass_final.png` & `placement_pass_summary.json`）
- **全景诊断与 Stage 7–12 蓝图**：`F:\ScienceGym_hub\audits\`
