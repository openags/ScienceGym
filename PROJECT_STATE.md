# ScienceGym 项目实时总控看板（PROJECT_STATE）

> **单一事实源**（就地更新，不建历史副本） | 最后更新：2026-12-15  
> 本地总控目录：`F:\ScienceGym_hub\` | 本地主代码库：`F:\ScienceGym\` | 4090 工作区：`10.5.174.93:/home/amax/data/media/xyl_ps/scigym`

---

## 1. 当前唯一北极星目标（千篇论文 × 双物理引擎 × 异构机器人 ScienceGym）

- **战略定位（2026-12-14 升级定型：Method + Benchmark 双核贡献）**：
  1. **核心方法（Method）**：构建 **Antigravity 原生 5-Agent `Paper-to-Robot-Experiment` 闭环自动编译框架**（`sciencegym/pipeline/`），直接精读真实顶刊 OA 论文完整 `Methods` 全文，经“协议提取 → 实验室装配与技能编译 → 双模式物理/契约零穿模校验与闭环自修复 → 科学保真度与反模板评审”，首批高质量产出 **100 篇精品长时程论文任务**（跑顺后可扩展至 **1,000 篇**）；
  2. **核心基准（Benchmark）**：每篇论文提供**双实验室部署范式**——**`all_mobile`**（全流程由可移动/人形机器人执行）与 **`hybrid_workcell`**（结构化高密度工位部署后置固定 `Franka Emika Panda` 机械臂，跨工位搬运与柔性工位由移动/人形机器人通过物理交接台 `Handoff Bay` 协同完成）；支持 **双物理引擎（MuJoCo 3.16 + Isaac Sim 4.5 OpenUSD）**、**4 类真机 CAD 异构机器人** 与 **零穿模硬门控（`robot_env_collision_count == 0`）**。
- **最新里程碑（2026-12-15 — Milestone 23：ScienceGym 完整 13 页顶会级论文手稿 + 6 张矢量出版主图 + 6 张自动同步 LaTeX 表格编译与逐页视觉 QA 零警告通关！）**：
  - **Milestone 23（完整 LaTeX 手稿 + 矢量出版图表全自动生成管线，归档于 `F:\ScienceGym_hub\milestones\23_paper_manuscript\` 与 `F:\ScienceGym_hub\paper\`）**：
    - **可复现论文资产生成脚本**（`F:\ScienceGym\scripts\generate_paper_assets.py`）：单命令直读已归档原始 JSON/JSONL（`compiled_100/*.json`、`21_benchmark_100_papers/*.json`、`22_benchmark_leaderboard/raw_jsonl/*.jsonl`），确定性生成全部 6 张高分矢量主图（PDF + 300 DPI PNG）与 5 张正文 `booktabs` LaTeX 表格 + 自动宏 `macros.tex`（零手抄数字漂移）；
    - **6 张出版级矢量主图**（`F:\ScienceGym_hub\paper\figures\`）：`fig1_overview_and_gallery`（5-Agent 闭环编译器架构 + 4 张真实零碰撞 MuJoCo 3.16 CAD 渲染）、`fig2_corpus_and_dualmode`（10 学科语料 + 5-Agent/Critic 消融 + 双模式物理权衡）、`fig3_main_leaderboard_scaling`（4 梯队能力阶梯 + 跨控制层双模式性能反转）、`fig4_failure_and_ablations`（6 类失败归因堆叠 + 严格配对 Thinking/RGB 消融 + 双扰动自愈）、`fig5_discipline_heatmap`（10 学科 × 11 模型能力热图）、`fig6_vla_hierarchical_gap`（纯 VLA → 分层 `Qwen4+π0.5` → 技能 VLM 五阶段桥接与对数时延 Pareto 前沿）；
    - **13 页双栏投稿级手稿与逐页视觉 QA**（`F:\ScienceGym_hub\paper\build\ScienceGym_paper.pdf`，旧版 v0.3 安全备份至 `paper_v0.3_backup\`）：涵盖 Introduction、Related Work、5-Agent Compiler、Dual-Engine Simulation & Corpus、Unified Evaluation Protocol、Results & 6 Core Findings、Discussion/Limitations、Conclusion、16 篇参考文献与完整 Appendix（15-Skill API 表 6、不可逆安全故障与 6 类归因、复现与算力清单）；TeX Live 2025 `pdflatex + bibtex` 编译 **0 错误、0 警告、0 溢行（0 Overfull Hboxes）**，13/13 页 PNG 逐页肉眼 QA 零重叠、零裁切、零孤行。
- **前序里程碑（2026-12-14 — Milestone 22：ScienceGym-100 统一多模型基准评测框架上线 + 2,068 局全物理 MuJoCo 3.16 主排行榜正式封榜！）**：
  - **Milestone 22（全栈多范式评测框架 `sciencegym/eval/` + 2,068 局双服务器 4090/5090 实测总榜，归档于 `F:\ScienceGym_hub\milestones\22_benchmark_leaderboard\` 与 `docs/SCIENCEGYM_100_LEADERBOARD.md`）**：
    - **统一评测架构与零作弊约束**：新增 `sciencegym/eval/`（`failure_taxonomy.py` 6 类自动归因、`task_splits.py` 确定性分层切分、`skill_agents.py` 零作弊 OpenAI 协议 LLM/VLM ReAct 与扰动注入器、`vla_eval.py` 40 Hz 连续 7-DoF RGB-D VLA 与分层 VLM+VLA 评测器、`leaderboard.py` 论文级聚合器）及 `scripts/eval_benchmark.py` / `scripts/serve_openvla.py` / `scripts/serve_qwen_openai.py` / `scripts/test_eval_benchmark.py`（3/3 单测全绿）；所有模型严格仅见论文公开 Methods 与实时状态，绝不泄露 `op.skills`；
    - **跨机零外网流量部署**：3 款 Qwen 开源模型（`Qwen3-VL-4B-Instruct` 8.89 GB、`Qwen3.5-9B` 19.33 GB、`unsloth/Qwen4-35B-A3B-GGUF` `UD-Q4_K_M` + `mmproj-BF16` 36.09 GB，共 64.3 GB）全部本地下载并经 SHA-256 校验后走内网 SFTP 传抵 5090 `/root/autodl-tmp/sciencegym_rt/`（0 字节 AutoDL 外网流量）；前两款在 5090 CPU 无损转 BF16 GGUF+mmproj，三款统一由原生编译 Blackwell `sm_120a` CUDA 12.8 `llama-server`（FlashAttention + Continuous Batching，单路最高 `182 tok/s`）托管于 GPU 1（GPU 0 保活进程全程零干扰），4090 端复用本地缓存 `pi05_libero` 与 `openvla-7b-finetuned-libero-spatial`（0 新增下载，完结后 `_scratch_runs/` 清理回 `4.0K`）；
    - **2,068 局全物理主排行榜核心实证**（`all_mobile` vs `hybrid_workcell` × 10 大学科 × 6 类失败归因 × 实时视觉 × 双扰动 × 思考消融 × 分层 VLM+VLA）：
      - **Oracle 上界**（284 局：204 常规 + 40 `calibration_expiry` + 40 `open_lid`）：**`100.0%`** Safe SR、**`100.0%`** 零碰撞；
      - **2026.12 旗舰 `Qwen4-35B-A3B`**（548 局）：`zeroshot_plan` 204 局达 **`33.8%` 严苛 Safe SR**（`all_mobile 44.1%` / `hybrid_workcell 23.5%`，All-Ops **`74.0%`**，进度 `76.0%`）；闭环 `react_skill` 204 局 **`16.2%`** Safe SR / `71.6%` 进度；接入实时相机视觉 **`react_vlm`**（40 局）跃升至 **`25.0%` Safe SR**（`+8.8%`）/ `74.2%` 进度；双突发扰动 **`calibration_expiry` 与 `open_lid`** 严苛零故障自愈率均达 **`17.5%`**（4B/9B 均为 `0.0%`）；开启深度思考 **`Qwen4-35B-A3B-Think`**（`reasoning_effort=high`，20 局）飙升至 **`40.0%` Safe SR**（**`hybrid_workcell 50.0%`** 反超 `all_mobile 30.0%`）、**`87.5%` 进度**、0 跨试剂污染；
      - **`Qwen3.5-9B`**（548 局）：`zeroshot_plan` `17.0%` → `react_skill` **`41.9%`**（`all_mobile 51.7%` vs `hybrid_workcell 32.2%`）→ **`Qwen3.5-9B-Think`** 飙升至 **`61.7%` 进度 / `35.0%` All-Ops**，因试错触碰不可逆仪器安全故障而 `0.0%` 严苛 Safe SR；
      - **`Qwen3-VL-4B-Instruct`**（488 局）：`zeroshot_plan` `1.0%` Safe SR / `32.2%` 进度，`react_skill` `0.0%` / `12.0%`，`react_vlm` `0.0%` / `9.2%`；
      - **纯低层 VLA（4090 实机闭环，160 局）**：$\pi_{0.5}$（`stage_vla` `2.5%`、`hybrid_workcell` **`5.0%`** vs `all_mobile 0.0%`，`88 ms`）与 OpenVLA-7B（`stage_vla` `1.7%`、`hybrid_workcell` **`3.3%`** vs `all_mobile 0.0%`，`213 ms`）端到端 Safe SR 均为 `0.0%`（100% `F6`、100% 零碰撞）；
      - **分层 `Qwen4-35B-A3B + π0.5`**（40 局）：将纯 VLA 操作进度拉升 **10×**（`2.5% → 25.9%`，`hybrid_workcell 27.0%`，100% 零碰撞），同时精准量化“高层科学推理 vs 零样本台面仪器物理接触”的最后一公里断层（`71.6% → 25.9%`）。
- **前序里程碑（2026-12-14 — Milestone 21：ScienceGym-100 正式完工！102 篇真实顶刊论文全量通关双物理引擎 204/204 零穿模验收！）**：
  - **Milestone 21（102 篇真实同行评审 OA 顶刊论文 × 双模式 `all_mobile / hybrid_workcell` 双引擎 100% 零穿模认证，归档于 `F:\ScienceGym_hub\milestones\21_benchmark_100_papers\` 与 `F:\ScienceGym\tasks\compiled_100\`）**：
    - **基准规模与纯度**：Antigravity 原生 5-Agent 闭环框架 6 批次累计产出 **102 篇**（**100 篇 2026 最新顶刊** + 2 篇 2025，含 *Nature Communications* 56 篇、*Science Advances* 17 篇、*Chemical Science* 9 篇、*Communications Chemistry* 5 篇、*Light: Science & Applications* 3 篇、*Communications Materials* 3 篇、*Nature Materials* 3 篇、*ACS Central Science* 2 篇、*Nature Chemistry* 1 篇、*Nature Energy* 1 篇等），横跨全部 **10 大学科**，累计 **608** 个结构化实验阶段、**12,735** 步物理操作技能（篇均 `124.9` 步，零正则模板套壳）；
    - **5-Agent 闭环消融实证**：**Pass@1 = `80/102`（78.4%）** → 经 Agent 4 确定性双模式自修复后 **Pass@k = `102/102`（100.0%，`+21.6%`）**；**Agent 5 科学评审器**对配对 `n = 44` 篇定向精修论文将科学保真度由 **`2.64 → 3.39`（`+0.75` / `+28.4%`）**、反模板评分由 **`3.32 → 3.89`（`+0.57`）**，全库均分 `3.44 / 3.89`；
    - **底层运动规划与抓取物理突破**：在 `mujoco_backend.py` 实现基于 MuJoCo 3.16 原生 `geom_margin` 的 **$C^1$ 平滑有符号距离 CBF 关节滤波器**、**全段滞后限幅伺服跟踪（`kp=800, kv=52`, `lag <= 0.10 rad`）**、**零冲击动态相对位姿抓取 `<weld>`** 与 **持握态夹爪碰撞掩码切换**，彻底消除异步肩腕滞后角切与器皿碰撞翻倒；
    - **4090 双物理引擎全量验收**：
      - **MuJoCo 3.16**（102 篇 × 双模式 = **204 组长时程物理仿真**）：**`204 / 204 PASS (100.0%)`**，**`204 / 204` 零穿模（`robot_env_collision_count == 0`）**，8 核并行总耗时 `192.69 s`；
      - **Isaac Sim 4.5 OpenUSD (`pxr`)**：**`204 / 204 PASS (100.0%)`**（`6.41 s`，0 摩擦/材质绑定错配），并一键合成 `heterogeneous_parallel_102papers.usda`（`104` prims，`55.5 KB`，`pxr` 解析通过）；
      - **双模式部署定量对比（MuJoCo 3.16 实测）**：`hybrid_workcell` 自动将 **`65.2%`** 操作卸载至 1–2 台后置固定 Franka Panda 机械臂（99 篇双臂 + 3 篇单臂，篇均 `9.12` 次物理交接），使移动机器人导航总里程降低 **`-21.3%`**（`22.05 m → 17.34 m`，全库净省 `480.2 m`），同时揭示 `+8.4%` 物理交接协同时间开销（`184.8 s → 200.3 s`）；
      - **视觉 QA 与回归全绿**：4 篇跨学科/跨形态新任务 `960×720` 高清渲染肉眼验收零穿模，本地 4 套回归测试套件 **12/12 全绿**，4090 `_scratch_runs/` 已清理至 `4.0 KB`。
- **前序里程碑（2026-12-14 — Milestone 19 + Milestone 20：零穿模双模式架构 + 22 组 CAD 仪器 + Antigravity 5-Agent 框架上线与首批 18 篇 2026 顶刊双引擎 100% 零穿模通关！）**：
  - **Milestone 19（零穿模硬门控 + 多机 `hybrid_workcell` 双模式 + 22 组真实 Blender CAD 仪器，归档于 `F:\ScienceGym_hub\milestones\19_dual_mode_zero_clipping\`）**：
    - 为全部 4 类真机 CAD 机器人加入不自碰、专检台面/仪器碰撞的隐形碰撞代理胶囊（`contype="2" conaffinity="4"` vs 静态障碍 `contype="4" conaffinity="3"`），升级零空间抬肘 IK、三段式抬臂越障运动规划、UR5e 紧凑收纳姿态、器皿自适应指尖抓取偏置，并将 `zero_robot_env_collisions` 写进 `ExperimentVerifier` 与 `RuntimePhysicsAudit` 硬门槛；
    - 升级 `LabSceneIR`、MuJoCo、Isaac Sim OpenUSD、Kinematic 三后端与 `ScienceGymEnv` 原生支持多机器人协同，新增自动双模式分配器 `sciencegym/schema/deployment_allocator.py`（后置 Franka Panda 固定臂 + 前通道移动/人形机器人 + 物理 Handoff Bay 交接台）；
    - 将真实 Blender `.glb` CAD 仪器库从 11 组扩充至 **22 组**（新增 AFM、SEM/TEM、低温恒温器、真空烘箱、光学台、溅射蒸发仪、拉曼、酶标仪、分析天平、电化学池、热台），清除激光机残留文字并修复开放式 CAD 仪器悬浮盖；
    - **4090 双引擎验收**：3 篇 Flagship 双模式矩阵 **MuJoCo 3.16 `9/9 PASS` 且全部 `0.0000 m` 零穿模（`16.51 s`）**、**Isaac Sim 4.5 OpenUSD `9/9 PASS`（`0.44 s`）**、全部 48 篇既有任务双模式 **`48/48 all_mobile` + `48/48 hybrid_workcell` PASS**，8 组 `960×720` GIF 与 24 张关键帧已肉眼视觉验收；本地 4 套测试套件 **12/12 全绿**。
  - **Milestone 20（Antigravity 原生 5-Agent 闭环转换框架 + 首批 18 篇 2026 顶刊长时程任务，归档于 `F:\ScienceGym_hub\milestones\20_multi_agent_pilot_8\` 与 `tasks/compiled_100/`）**：
    - 建成 `sciencegym/pipeline/`（`pmc_fetcher.py`, `protocol_schema.py`, `verifier_gate.py`, `cli_helper.py`, `antigravity_paper2robot_workflow.py`）并完成前两批跨 10 大学科实跑：
    - 产出 **18 篇 2026 顶刊论文可执行长时程任务**（*Nature Communications* 8 篇、*Science Advances* 6 篇、*Chemical Science* 2 篇、*Light: Science & Applications* 2 篇，覆盖全部 10 大学科），每篇含 **6 个真实阶段、76–165 步具体物理操作技能**，**Pass@1 = `13/18`（72.2%）、经 Agent 4 闭环自修复后 Pass@2 = `18/18`（100%）**；`hybrid_workcell` 自动将均值 ~70% 操作分配给 2 台固定 Panda 臂并编排 1–12 次物理交接；
    - **4090 真实双引擎全检（18 篇 × 双模式 = 36 组长时程仿真）**：**MuJoCo 3.16 `36/36 PASS` 且 `36/36` 全部 `0.0000 m` 零穿模（`105.6 s`）**，**Isaac Sim 4.5 OpenUSD `36/36 PASS`（`1.6 s`）**，并完成全钙钛矿叠层电池与自主 AFM 两篇 2026 *Nat. Commun.* 新任务的 `960×720` 高清视觉验收。
- **战略定位（2026-12-06 历史奠基）**：跳出“单篇论文 12.5 µs 微米接触力学死磕”，回归 **ScienceGym 初心**——将 **1,000 篇** *Nature/Science* 实验论文中所有动手操作提炼成完整论文级可执行实验流程，支持 **双物理引擎（MuJoCo + Isaac Sim）** 与 **4 类异构机器人本体（传统机械臂 / 可移动机械臂 / 轮式人形 / 足式人形）**，并兼容 **XPolicyLab Client/Server 协议** 面向主流 LLM/Memory Agent 与 VLA 策略统一评测。
- **高保真锚点封存**：此前辐射制冷 12.5 µs / 20 µm 级零误差重放证据包（M1–M3c，共 13 条零误差记录，Stage 7–12 累计 `1,208.51 s`）完整保留作为**高保真深度物理对照锚点**，不再继续消耗算力在单篇微米调参上。
- **最新里程碑（2026-12-06 — 统一 `sciencegym/` 核心包上线并双后端实机验收）**：
  - 全新四轴解耦主包 `F:\ScienceGym\sciencegym\`（架构文档见 `docs/ARCHITECTURE.md`）：
    1. **统一可执行 Schema + 后端无关 `LabSceneIR` + 自动编译器**（`sciencegym/schema/`）：一次性将存量全部 **44 篇冻结家族 + `microplate_workflow` 共 45 篇论文**（含辐射制冷全部 11 分支 + `FULL_PAPER_ALL_11_BRANCHES`）编译为可执行实验流程与自动布局实验室场景；
    2. **18 类模块化科研仪器数字孪生库**（`sciencegym/devices/`）：FTIR、UV-Vis、显微镜、移液/微孔板工作站、培养箱、热台、天平、真空烘箱、离心机、力学拉伸机、旋涂机、光学台、电学探针台、声学台、清洗槽、制备台、户外测试台、储物准备台；
    3. **4 类异构机器人统一适配器**（`sciencegym/embodiments/`）：`fixed_arm`（+ 导轨变体 `fixed_arm_rail`）、`mobile_manipulator`、`wheeled_humanoid`、`legged_humanoid`；
    4. **双物理引擎 + 运行时防漂移核验（规避 RoboDojo Issue #83）**（`sciencegym/backends/`）：
       - `MuJoCoBackend`（MuJoCo 3.16，`dt = 4 ms` / 250 Hz，辅助抓取 `<weld>`、铰链仪盖、多视角 RGB 渲染、实时核验 `m.geom_friction`）；
       - `IsaacSimBackend`（OpenUSD `pxr.Usd / UsdPhysics / UsdShade` 预绑定摩擦材质防漂移核验 + 异构多论文并行 `.usda` 场景合成，兼容 Isaac Sim 4.5/5.1 PhysX 5）；
    5. **XPolicyLab 兼容 WebSocket + MessagePack Client/Server 协议**（`sciencegym/protocol/`）与通用 **Oracle 求解验收器**（含受控中途校准失效中断恢复验证）；
  - **最新里程碑（2026-12-06 — 精品化返工落地：4 类官方真机 CAD 精模 + 11 套真实 Blender `.glb` 仪器资产 + 3 篇零模板精品标杆任务双引擎 100% 验收！）**：
    - **主动纠偏与去水**：撤回此前 955 篇正则模板快编分片（`tasks/corpus_1000/` 已移除，仅将 955 个独立顶刊 DOI/PMCID 降级保存在 `tasks/paper_candidates/oa_candidate_pool.json` 作为“未编译原始候选文献池”，绝不充数），正式基准坚持 **宁缺毋滥、每篇精品**（当前共 **`48` 篇精校正式任务** = `3` 篇手写精品标杆 + `45` 篇存量深度拆解金标）；
    - **4 类官方真机 CAD 精模全部上线**（`sciencegym/embodiments/real_robots.py`，172 份 Menagerie 官方 STL/OBJ 网格同步至 `F:\ScienceGym_hub\robot_models_menagerie\` 与 4090）：
      - `fixed_arm`：**Franka Emika Panda 7-DoF + Franka Hand**
      - `mobile_manipulator`：**Universal Robots UR5e 6-DoF + Robotiq 2F-85**（搭载全向轮式底盘）
      - `wheeled_humanoid`：**Unitree G1 双 7-DoF 臂上身 + 双 Dex3-1 三指手**（搭载轮式升降底座）
      - `legged_humanoid`：**全尺寸 Unitree G1 29-DoF 双足人形 + 双 Dex3-1 三指手**
    - **11 套真实 Blender `.glb` 实验室仪器精模接入 MuJoCo**（`sciencegym/assets/glb_extractor.py`，70 个多材质 PBR `.obj` 子网格，自动保留倒角与材质、剥离静态文字标牌）：真实 **Thermo Nicolet 6700 FTIR + IntegratIR**（78K 面）、**Agilent Cary 5000 UV-Vis-NIR**（54K 面）、**Keithley 2425**（113K 面）、**Thermo A25 恒温槽**、**辐射制冷实验台**、**Instron 压测机**、**激光切割机**、**透明手套箱/环境腔**、**移液台**、**试剂瓶架**、**光学显微立柱**；
    - **3 篇手写精品标杆任务（零通用模板套壳，`sciencegym/schema/flagship_tasks.py`）**：
      1. `flagship_radiative_cooling_ftir`（热学/光学，*Nat. Commun.* 2018，101 步物理技能：旋涂 → Nicolet 6700 FTIR 金参比/白样/黑对照 → Cary 5000 UV-Vis → 户外辐射制冷热采）；
      2. `flagship_microplate_ligand_assay`（湿实验生物，69 步：新增真实液体处理原语 `change_tip / aspirate / dispense`、逐器皿 µL 体积/组分追踪与**交叉污染强制拦截门控** → 离心消泡 → 37 °C CO₂ 培养 → 空白对照与 485/535 nm 荧光读数）；
      3. `flagship_origami_mechanical_testing`（力学超材料，*Nature* 2021，78 步：500 g 砝码天平去皮称重 → 激光折痕刻蚀 → Instron 载荷清零 → 锁定态/未锁定对照双模式循环压测 → 光学显微折痕复检）；
    - **4090 双引擎全检 + `960×720` 演播室级高清视觉 QA 全绿**（完整证据、12 份 `.usda` 与 6 组 `960×720` GIF/近景关键帧归档于 `F:\ScienceGym_hub\milestones\18_flagship_cad_assets\`）：
      - **MuJoCo 3.16**：**`12/12` 精品矩阵 PASS**（3 篇标杆 × 4 类真机 CAD）、**`48/48` 全部精校任务 PASS**、**`48/48` 运行时摩擦核验全绿**、**0 `QACC` 警告**（`52.00 s`）；
      - **Isaac Sim 4.5 OpenUSD (`pxr`)**：**`12/12` 精品矩阵 + `48/48` 精校任务 PASS**（`1.79 s`）；
      - 本地 4 套测试套件 **11/11 全绿**（含湿实验体积组分断言 + 脏枪头交叉污染拦截实测）。
  - **Phase 2 里程碑（2026-12-06 — 实机 $\pi_{0.5}$ 闭环 VLA 评测完成 + MuJoCo 弧度/真 IK 底层修复）**：
    - **底层 MuJoCo 核心修复（由实机 $\pi_{0.5}$ 诊断牵引发现并彻底修复）**：补齐 `<compiler angle="radian"/>`（解除 MuJoCo 默认角度编译对关节/翻盖 `±2°` 锁定）并将 `_solve_arm_ik` 从 `mj_kinematics`（零雅可比）修复为 `mj_fwdPosition` + 临界阻尼伺服增益，4 类异构形态实测 IK 追踪全部 `< 32 mm`（理论 2.7 mm），全量 45 篇论文 MuJoCo 3.16 回归复验 **45/45 PASS、45/45 运行时摩擦核验全绿、0 `QACC` 警告**（耗时 `32.59 s`）；
    - **官方 Physical Intelligence $\pi_{0.5}$ (`openpi / pi05_libero`) 实时闭环评测**（4090 GPU 5 实机推理 `87–143 ms/chunk`，完整三轮诊断对照归档于 `F:\ScienceGym_hub\milestones\16_pi05_vla_eval\`，含 `SUMMARY.md`、JSON 与全部双视角外视|腕部 GIF/关键帧）：
      - 新增 `sciencegym/env/vla_wrapper.py`、`sciencegym/protocol/openpi_client.py`、`scripts/eval_pi05_vla.py` 与 `scripts/test_vla_wrapper.py`（1/1 全绿）；
      - **Run 1（未校准原型）→ Run 2（LIBERO 统计分布对齐）→ Run 3（真全关节可动 MuJoCo 3.16 + LIBERO 对齐）** 完整 26 回合实测（全部 26/26 运行时物理审计通过）：
        - **`fixed_arm` 紧凑桌面零样本**：**`1/8 (12.5%)` 严格通关**（`T01_cooling_ftir_open_lid` 末端精准逼近至 **3 mm** 并真实推开 FTIR 翻盖 80°）、**4/8 次翻盖触发**、`mean_min_dist` 从 `0.608 m` 砍半至 **`0.307 m`**；其中 **`T03_cooling_ftir_press_bg` 末端已实测逼近按钮 19 mm**，却因纯反应式 VLA 未满足“关盖 + 已装载金参比”的科学前置约束而被仪器数字孪生拒绝——实证揭示纯反应式 VLA 的科学协议短板；
        - **多实验台异构跨形态（`mobile_manipulator` / `wheeled_humanoid` / `legged_humanoid`）**：纯零样本均困于初始工位（`0/9`，均距 `0.79–0.81 m`）；加入高层站位导航（`hierarchical_vla`）后三类形态目标逼近误差直降 **`-56.6%` ~ `-60.0%`**（`0.33–0.35 m`，足式人形 `T04` 最近 `0.195 m`），但完整成功率仍为 `0/9`（与 Oracle `100%` 形成鲜明梯度，验证 ScienceGym 无饱和区分度）。
  - **Phase 1 实机验证战果**（45 篇全量 JSON、45 篇异构并行 OpenUSD 场景及 4 本体高清 GIF/关键帧已归档至 `F:\ScienceGym_hub\milestones\15_phase1_articulated_45papers\`）：
    - **全部 4 类本体升级为真实多关节运动学链 + `mj_jacSite` 阻尼最小二乘 IK + 18 类多部件可辨识 3D 仪器装配 + 227 条真实多分支实验路由**；
    - 本地 `scripts/test_sciencegym.py` **5/5 全绿**；
    - **4090 全量 45 篇双后端验收 100% 全绿**：
      - **MuJoCo 3.16 实机**：`45/45 PASS`、`45/45` 运行时摩擦核验全绿、`227` 条编译分支、零数值不稳定警告，**全量 45 篇总耗时仅 `19.29 s`**（单篇 `0.43 s`，推演 1,000 篇单线程仅 ~7 分钟、并行 < 15 秒）；25 组跨本体高清矩阵 `18/25 PASS + 5 固定臂移动边界 + 2 单臂双持边界，0 意外失败`；
      - **Isaac Sim 4.5 OpenUSD (`pxr.Usd / UsdPhysics / UsdShade`)**：`45/45 PASS`、`45/45` 预绑定摩擦材质核验全绿（耗时 `1.83 s`），并已合成 `heterogeneous_parallel_45papers.usda`（45 篇异构并行场景）；25 组跨本体矩阵与 MuJoCo **100% 逐项一致**；
      - *宿主机 Vulkan 诊断记录*：查明宿主机 `/usr/lib/x86_64-linux-gnu/libGLX_nvidia.so.0` 仍指向旧驱动 `535.230.02`（内核驱动已升级至 `595.112.13`），导致宿主机直接启动 Isaac Sim Vulkan 报无设备；OpenUSD `pxr` 已在宿主机跑通，完整 Isaac Sim GPU 照片级渲染后续走容器运行时挂载匹配的 `595` 驱动库即可。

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
6. **Paper 1 实验 A 完成 — 120 条留出历史语义契约 FAR/FRR 评测（彻底清零论文 `\pending{}` #2）**：
   - 新增可复现评测套件 `scripts/eval_semantic_contracts.py` 与回归测试 `scripts/test_eval_semantic_contracts.py`（已推送至 GitHub `feat/g1-dex3-ftir` 提交 `4bf05c2`；完整 JSON/LaTeX 表/图归档于 `F:\ScienceGym_hub\audits\semantic_contract_eval\`），在 120 条确定性留出历史（80 条跨 8 类故障的无效历史 + 40 条含合法替代顺序与负科学观测的有效历史，覆盖 64 操作 v3 战役与 12 阶段 FTIR `FTIRProcedureAudit`）上对比五类评测器：
     - **Final-state only**：`FAR = 68/80 (85.0%, 95% CI [75.6, 91.2]%)`，`FRR = 0/40 (0.0%)`
     - **Final-state + op checklist**：`FAR = 58/80 (72.5%, [61.9, 81.1]%)`，`FRR = 0/40 (0.0%)`
     - **Rigid canonical order + outcome gate**：`FAR = 0/80 (0.0%)`，`FRR = 37/40 (92.5%, [80.1, 97.4]%)`（误拒 10/10 合法替代顺序与 6/6 合法负科学观测）
     - **ScienceGym v3 shipped contract**：`FAR = 3/80 (3.8%, [1.3, 10.5]%)`，`FRR = 0/40 (0.0%)`——且实证揭露出 v3 原型全局集合检查的 3 处真实漏洞（`F-A04` 跳过 `W_white` 的 `COAT_RUN`、`F-A23` 漏掉 `MAP_CLEAR_NIGHT` 的 `LID_BASELINE`、`F-A24` 漏掉 `FIXED_LDPE` 的 `STAG_LOG`）
     - **ScienceGym hardened contract**：补全逐样片涂覆收据与逐分支基线/采集绑定后达成 **`FAR = 0/80 (0.0%, [0.0, 4.6]%)`**、**`FRR = 0/40 (0.0%, [0.0, 8.8]%)`**。
7. **Overleaf v0.3 编译零警告通过（已同步 M1 + M2 + 实验 A 表格与图 8，待刷新授权推送）**：
   - `F:\ScienceGym_hub\paper\` 已同步 M1（11/11）、M2（19/19）与实验 A（Section 7.7、Table 4、Figure 8）并同步至 4090 `sciencegym-overleaf`（提交 **`de3339e`**），`python3 scripts/build.py` 零警告零溢行通过（**26 页**，最新预览 PDF 见 `F:\ScienceGym_hub\paper\build\ScienceGym_v0.3_preview.pdf`）。
   - 因 4090 上 Overleaf Git 凭证缓存已于 11-05 过期，待用户刷新 Overleaf Git Token 后即可一键 `git push origin main`。
8. **M3a 里程碑正式锁定 — 266.90 s 零特权 Stage 9a 金参考回收 13/13 通过 + 无控制器零误差重放 18/18 签章**：
   - 新增 `public_stage9a_recovery.py` 与无控制器独立重放校验器 `verify_public_stage9a.py`（已推送至 GitHub `feat/g1-dex3-ftir` 提交 `668d270`；`physical_review.json` 等签章收据已归档至 `F:\ScienceGym_hub\milestones\11_public_stage9a_verified\`），逐比特无缝续接 M2 `measurement_public_stage78_01` 终态与公开根部估计（Stage 7 → 8 → 9a 连续无重置跨度达 **`617.50 s` > 10 分钟**）：
     - **逐比特零误差复现**：`2,024,352` 步（`679 MB`）、`maximum_q_error = 0.0`、`maximum_v_error = 0.0`、`maximum_sensor_error = 0.0`（`266,902` 包）、`175 / 175` 帧头部深度 ICP SHA-256 全匹配、`parent_stage78_state_continuity = true`；
     - **全程零特权与零违规**：4 段返程步行（`179.58 s`）`pre_ICP_err = 1.246 mm` → 头部深度 ICP 收敛至 `0.032 mm`（峰值 `0.0897 mm`）、重开样品室盖 `-1.068 rad`、三指空运金参考件 `30.394 s` 并精准放回保护盖 **`0.867 mm < 2.0 mm`**（连续被动支撑 `20,006` 样本）、`port_empty_and_ready_for_sample = true`、非预期接触穿透 `8.87 µm < 20 µm`、最大指力 `3.716 N <= 4.0 N`。
9. **M3b 里程碑正式锁定 — 272.51 s 零特权 Stage 10 白样片关盖 + `SAMPLE → OK / ENTER` + 12 s 采集 12/12 通过 + 无控制器零误差重放 17/17 签章**：
   - 新增 `public_stage10_sample_acquire.py` 与无控制器独立重放校验器 `verify_public_stage10.py`（已推送至 GitHub `feat/g1-dex3-ftir` 提交 `54d3fc7`；`physical_review.json`、`device_process.json` 等签章收据已归档至 `F:\ScienceGym_hub\milestones\12_public_stage10_verified\`），基于已验证 Stage 9a 终态与 `specimen_mount_02` 孔位落座（不借记前置 Stage 9b 真空笔搬运）并继承 Stage 8 金参考背景收据，零特权连续贯通 4 阶段（`close_handoff → close → walk_handoff → station_keys ['SAMPLE', 'OK / ENTER']`）：
     - **逐比特零误差复现**：`1,362,546` 步（`1.1 GB`）、`maximum_q_error = 0.0`、`maximum_v_error = 0.0`、`maximum_sensor_error = 0.0`（`272,510` 包）、`95 / 95` 帧头部深度 ICP SHA-256 全匹配、`536 / 536` 帧工位 RGB-D `maximum_rgb_error = 0.0` & `maximum_depth_error = 0.0`；
     - **首个物理合格白样片 FTIR 收据与零违规**：`t=0` 视觉 ICP 将 21.7 mm 先验误差收敛至 **`0.001 mm`**（峰值 `0.079 mm`）、全程非预期接触穿透 **`0.0 µm`**、白样片穿透 **`3.04 nm`**（低于 `20 µm` 上限 6,500 倍）、`54,502 / 54,502` 样本持续通过 `NativeMountAudit`、实机按下 `['SAMPLE', 'ENTER']` 并完成 12.00 s 采集，由 `FTIRProcedureAudit` 签发 `kind = 'sample', object_id = 'optical_witness_white', qualified_background_sequence = 0, physical_procedure_valid = true, phase = 'complete'`。
   - **Overleaf v0.3 最新编排**：已同步 M1（11/11）+ M2（19/19）+ M3a（18/18）+ M3b（17/17）+ M3c（16/16）+ 实验 A（120 历史 FAR/FRR 表 4 与图 8）+ 44-Family 全库结构审计与 Study #1 工具链（Appendix A/C 同步），4090 `sciencegym-overleaf` 提交至 **`b292465`**（零警告零溢行编译通过，`BUILD_RC=0`），最新预览见 `F:\ScienceGym_hub\paper\build\ScienceGym_v0.3_preview.pdf`。
10. **M3c 里程碑正式锁定 — 318.50 s 零特权 Stage 11–12 返程重开盖、终闭盖与退台收尾 12/12 通过 + 无控制器零误差重放 16/16 签章**：
    - 新增 `public_stage11_12_closeout.py` 与无控制器独立重放校验器 `verify_public_stage11_12.py`（已合入 GitHub `main`；`physical_review.json` 等签章收据已归档至 `F:\ScienceGym_hub\milestones\13_public_stage11_12_verified\`），逐比特无缝续接 M3b `measurement_public_stage10_01` 终态与公开根部估计（初始误差 `0.437 mm`，Stage 10 → 11–12 连续无重置跨度达 **`591.01 s` ≈ 9 min 51 s**；Stage 7–12 零特权总跨度 **`1,208.51 s` > 20 分钟**）：
      - **逐比特零误差复现**：`1,592,521` 步（恒定 `dt = 0.2 ms`，`780 MB`）、`maximum_q_error = 0.0`、`maximum_v_error = 0.0`、`maximum_sensor_error = 0.0`（`318,505` 包）、`159 / 159` 帧头部深度 ICP SHA-256 全匹配、`parent_stage10_state_continuity = true`；
      - **全程零特权与零违规**：4 段返程步行（`179.58 s`）`pre_ICP_err = 0.770 mm` → 头部深度 ICP 收敛至 `0.017 mm`（全程峰值 **`0.048 mm`**）、重开样品室盖至 `-1.068 rad`（展示物理 `open_for_unload`）、重新闭合至 **`9.47e-8 rad`**（峰值盖力 `2.105 N <= 4.0 N`）、向后退出实验台 **`262.8 mm >= 200 mm`**（落足误差 `0.286 mm < 20 mm`）、全程非预期接触穿透 **`0.0 µm`**、白样片穿透 **`3.07 nm`**、`63,701 / 63,701` 样本持续稳定未扰动（严格声明 `specimen_unload_from_port_executed = false`）。
11. **Paper 1 Study #1（源文献双盲重构审计工具链 + 全库 44-Family 事实结构审计）完成**：
    - 新增可复现工具套件 `scripts/build_source_audit_packet.py`、`scripts/score_source_audit.py` 与回归测试 `scripts/test_source_audit_toolkit.py`（2/2 全绿；完整产物归档于 `F:\ScienceGym_hub\audits\source_to_task_audit\`）：
      - **全库 44-Family 事实结构审计**（严格过滤显式缺失提示，零误报）：44 家族横跨 4 个就绪层（`25` 完整契约、`3` 受限子集、`9` 中级契约、`7` 早期草案），显式记录 **`702` 个未知参数门控**、**`297` 条文献冲突**、**`325` 个对照实验包**、`37/44` 份契约测试；全部 `3,262` 操作中隐式搬运/收尾/校准/对照占 **`1,981`（60.7%）**，核心制备与测量占 `1,051`（32.2%）。
      - **预注册 8 篇跨学科双盲审计包**（排除 `cooling` 试点，覆盖 4 就绪层 × 8 学科：`bianisotropic`, `emvp`, `thermal_jamming`, `varactor`, `sucrose_metrology`, `arcmorph`, `thermalmeta`, `microscopy`）：自动生成线性 `direct_procedural` 基线 vs `sciencegym_full` 随机盲化 `Variant X/Y` 对比包、密封盲码键 `blinding_key.json`、双评委 CSV 评分表，以及支持 Cohen's $\kappa$、Krippendorff's $\alpha$、论文级配对符号翻转检验与 LaTeX 表格一键生成的评分脚本（严格不伪造人工评分，待两位评委人工打分后 1 条命令即可出表）。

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
| 9 | 开盖换下金参考、装白样片 | 🟢 Stage 9a 零误差独立重放 **18/18 通过** (`668d270`) | 🟢 9a 已无缝续接 Stage 7–8（617.50 s）；9b 真空笔装样待串联 | `measurement_public_stage9a_01` 266.90s / 2,024,352 步零误差复现（`0.09 mm` ICP、`0.867 mm` 归位保护盖、孔位清空）；真空笔组件 `pen_pickup_replay_02` (21/21) & `specimen_mount_02` 已通过 |
| 10 | 关盖并按 `SAMPLE / ENTER` | 🟢 公开传感器独立重放 **17/17 通过** (`54d3fc7`) | 🟢 零特权 4 阶段连续打通（`0.0 µm` 非预期接触） | `measurement_public_stage10_01` 272.51s / 1,362,546 步严格 `0.0` 误差复现（`536/536` RGB-D、`95/95` ICP、`SAMPLE → ENTER` + 12 s 采集、首个 `optical_witness_white` 物理合格样片收据 `phase=complete`） |
| 11–12 | 卸载白样片 + 归还工具/关盖收尾 | 🟢 公开传感器独立重放 **16/16 通过** | 🟢 零特权 7 阶段无缝续接 Stage 10（`591.01 s`）；实机真空笔卸载待串联 | `measurement_public_stage11_12_01` 318.50s / 1,592,521 步严格 `0.0` 误差复现（`0.048 mm` ICP、重开 `-1.068 rad` → 终闭 `9.5e-8 rad` → 退台 `262.8 mm`、`0.0 µm` 非预期接触；诚实声明 `specimen_unload_from_port_executed=false`） |

**完整连续 Demo 通关计数**：`0 / 2`（完整 11 分支：`0 / 11`）。

---

## 4. 待用户确认 / 处理事项

1. **Overleaf 推送授权（12 小时内存缓存超时）**：v0.3 稿件已在 4090 `/home/amax/data/media/xyl_ps/scigym/sciencegym-overleaf` 编译零警告通过并提交（领先 `origin/main` 共 7 个提交至 `b292465`，含 M1/M2/M3a/M3b/M3c、实验 A、44-Family 结构审计与 Appendix A/C 完整同步）。在 4090 执行 `git push origin main` 并粘贴 Overleaf Git Token 即可一次性同步。
2. **GitHub 治理与最新代码同步（`main` 全干净）**：`F:\ScienceGym` 与 GitHub `openags/ScienceGym` `main` 已完全同步，包含 M1/M2/M3a/M3b/M3c 全部纯代码、实验 A（120 历史 FAR/FRR）与 Study #1（44-Family 结构审计 + 8 篇双盲审计工具链），零 `>5 MB` 文件，0 个开放 PR。
3. **下一步最高性价比推进**：
   - **路线 A（Paper 1 投稿清零最后 1 处人工 `\pending{}`）**：使用 `F:\ScienceGym_hub\audits\source_to_task_audit\` 现成的 8 篇双盲审计包（`README_AUDIT_PROTOCOL.md` + `reviewer_A/B_template.csv`），与合作者花 1–2 小时独立打分后运行 `python scripts/score_source_audit.py --audit-dir F:\ScienceGym_hub\audits\source_to_task_audit` 一键产出 Study #1 表格与统计检验；
   - **路线 B（M4 单株 12 阶段大合龙）**：将已全部各自通过零误差重放的 Stage 1–6、Stage 7–9a（617.50 s）、Stage 9b 真空笔孔位搬运、与 Stage 10–12（591.01 s）串成单株不断开轨迹，冲刺 `1 / 2` 完整连续 Demo 通关。

---

## 5. 核心资产与唯一权威入口

- **静态任务库（44 族 / 3,262 操作）**：`F:\ScienceGym\tasks\`（Git `main` 已同步，22 MB）
- **Overleaf 论文手稿（本地 v0.3）**：`F:\ScienceGym_hub\paper\`
- **Research Proposal 定稿（英文 v5，3 页）**：`F:\ScienceGym_hub\proposal\`
- **已验收里程碑视频与证据**：`F:\ScienceGym_hub\milestones\`（含最新 `09_active_placement_blocker\placement_pass_final.png` & `placement_pass_summary.json`）
- **全景诊断与 Stage 7–12 蓝图**：`F:\ScienceGym_hub\audits\`
