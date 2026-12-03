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
3. **抢救 11-07~11-09 纯代码并落地干净分支**：4090 仓库在 `dev/g1-dex3-ftir-clean-20261202` 上完成 3 个干净原子提交（工作区脏文件 275,000 → **0**）：
   - `7e66dedd`：抢救 544 个纯代码/文档/小资产文件 + 新增防膨胀 `.gitignore` 与 `AGENTS.md`
   - `6186cc3f`：修复 `verify_tool_grasp.py` 中 3 项滞后阶段边界断言（**零物理放宽**）：实测 `candidate_02` 开镊前闭环携物漂移 `2.155 mm <= 3.0 mm`、主动检测时长精确 `16.000 s`（手腕误差 `0.026 mm`）、终态 `sensor_based_retained_hover` 顺序严格单调
   - `b4156e7d`：彻底修复 `ObservedSupportPlacement` 4 项根因缺陷（保留交接 COM 防止 `+28°` 弯腰偏移导致相机偏离和左肩擦碰、按实际 FK 规划终点判收敛、仅对运动阶段启用 8s 超时、慢速下探增加 `25 µm` 最小步长防惯性误触发）+ `HeldArmApproach` 对称左肩分离保护
4. **攻克支撑放置核心卡点（端到端 100% 通过诊断）**：`placement_live_test_13` 从 `t = 0.00 s` 连续跑通至 `60.50 s`（`stage = placed_back_observed`，`passed_runtime_diagnostic = True`）：
   - 双玻片精准均载：`staging_a = 0.01072 N`、`staging_b = 0.01105 N`（总和精确匹配样片重量 `0.02177 N`），剩余工具力 **`0.0 N`**；
   - 几何与安全：面位误差 **`0.415 mm`**（`< 1.0 mm`）、倾角 **`0.52 µrad`**（`0.00003°`）、最大穿透 **`80.6 nm`**（低于 `20 µm` 上限 248 倍）、零涂层接触、足底漂移 `81 nm`、最终连续稳定支撑 **`28.32 s`**；
   - 视觉确认：**2/2 帧新鲜 RGB-D 铜背检测通过**（`60.00s` 误差 `0.449 mm`、`60.50s` 误差 `0.411 mm`，帧间位移 `38.8 µm <= 300 µm`）；
   - *诚实边界*：本诊断使用 `dt = 50 µs` 臂段 + 原生 `dt = 12.5 µs` 松夹窗口 + 与 `check_coupon_support_settling` 一致的双玻片接触刚度（`solref=[0.002,1], solimp=[0.99,0.99,1e-4]`），尚未完成全程恒定 `12.5 µs` 独立物理重放与连续主链合入。
5. **完成 Stage 7–12 集成蓝图与 Overleaf v0.3 本地升级**：已输出 `audits/STAGE7_12_INTEGRATION_PLAN.md`，并将 `F:\ScienceGym_hub\paper\` 升级至 **v0.3**（待用户确认后同步 Overleaf）。

---

## 3. 首个完整 FTIR Demo（12 阶段）状态表

| 阶段 | 内容 | 单段验证状态 | 连续主链接入状态 | 关键证据 / 备注 |
| :---: | :--- | :---: | :---: | :--- |
| 1 | 初始检查（对象/设备就绪） | 🟢 通过 | 🟢 已接入 | 初始场景与无碰撞检查通过 |
| 2 | 接近并抓取镊子 | 🟢 通过 | 🟢 已接入 | `dex3_groot_station_approach_01` (8/8), `dex3_visual_carry_08` (27/27) |
| 3 | 携镊跨工位到材料工位 | 🟢 通过 | 🟢 校验已修 (`6186cc3f`) | `candidate_02` 9m28.5s：开镊前漂移 2.155 mm、检测 16.000 s |
| 4 | 夹取白色见证样片 + 翻面 | 🟢 通过 | 🟢 悬停已过 (19/19) | `opened_sample_cycle_04` (19/19, 0.104 mm)；`candidate_02` 翻面悬停 (19/19, 0.435 mm) |
| 5–6 | 携样放置到双玻片 + 工具暂存 | 🟢 放置诊断通过 (`b4156e7d`) | 🟡 待合入主链 + `park_tool` | `placement_live_test_13` 60.50s 全过（`0.415 mm`, `80.6 nm`, 2/2 RGB-D）；待补恒定 `12.5 µs` 重放与空镊暂放 |
| 7 | 开盖、取保护盖、装金参考件 | 🟢 局部通过 | 🔴 待接公开定位 | `cover_reference_replay_01` (18/18), `reference_close_replay_01` (22/22) |
| 8 | 关盖并按 `BACKGROUND / ENTER` | 🟢 通过 | 🔴 待接 Stage 7 | `measurement_ftir_background_enter_sequence_01` **16/16 通过**（57.15s） |
| 9 | 开盖换下金参考、装白样片 | 🟡 子技能齐备 | 🔴 待串入编排器 | 复用 Stage 4/6/7 + `ReferenceRetrievalController` |
| 10 | 关盖并按 `SAMPLE / ENTER` | 🟢 通过 | 🔴 待接 Stage 9 | `measurement_ftir_sample_key_15` **15/15 通过**（36.79s） |
| 11–12 | 卸载白样片 + 归还工具/关盖收尾 | 🟡 复用 Stage 2/4/7 | 🔴 待串入编排器 | 详见 `audits/STAGE7_12_INTEGRATION_PLAN.md` |

**完整连续 Demo 通关计数**：`0 / 2`（完整 11 分支：`0 / 11`）。

---

## 4. 待决策事项（需用户拍板）

1. **GitHub 远端分支与 36 GB `.git` 瘦身策略**：`dev/g1-dex3-ftir-clean-20261202` 已有 3 个干净提交（`7e66dedd` → `6186cc3f` → `b4156e7d`），但父提交 `wip/cooling-contact-runtime` 历史里含多 GB `trace.npz.partNNN` 分片。建议选择：(A) 直接推送当前分支或新建从 `main` 切出的无大文件干净分支 `feat/g1-dex3-ftir`；(B) 清理远端废弃分支（如 `wip/runtime-evidence-upload-b95b175a`）。
2. **是否立即把 `F:\ScienceGym_hub\paper\` (v0.3) 推送同步到 Overleaf**，还是等恒定 `12.5 µs` 放置重放 / Stage 7–12 串通后再一起推送。
3. **下一步 4090 执行优先级**：(A) 跑一次恒定 `dt = 12.5 µs` 放置独立重放包以锁定 M1 正式验收；(B) 直接推进 M2（`park_tool` + Stage 7–8 `CoverOpening` + `Reference` + `BACKGROUND/ENTER` 无重置串联）。

---

## 5. 核心资产与唯一权威入口

- **静态任务库（44 族 / 3,262 操作）**：`F:\ScienceGym\tasks\`（Git `main` 已同步，22 MB）
- **Overleaf 论文手稿（本地 v0.3）**：`F:\ScienceGym_hub\paper\`
- **Research Proposal 定稿（英文 v5，3 页）**：`F:\ScienceGym_hub\proposal\`
- **已验收里程碑视频与证据**：`F:\ScienceGym_hub\milestones\`（含最新 `09_active_placement_blocker\placement_pass_final.png` & `placement_pass_summary.json`）
- **全景诊断与 Stage 7–12 蓝图**：`F:\ScienceGym_hub\audits\`
