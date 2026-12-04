# AGENTS.md — ScienceGym 工程与存储红线（强制生效）

> 适用范围：所有参与 ScienceGym 的人类开发者与 AI Agent（包括 Codex、Antigravity、Claude Code 等）。  
> 生效日期：2026-12-02。目标：**彻底杜绝“过度防御式垃圾文件膨胀”和“代码与大二进制混入 Git”**。

---

## 一、核心原则（唯一北极星）

1. **当前唯一主线**：**Paper 1 交付** = 44 族静态论文任务规范 + 商业仪器交互面建模 + 定向辐射制冷（Bhatia 2018）**Unitree G1 29DoF + 双 Dex3** 完整 12 阶段 FTIR 连续物理闭环。
2. **唯一活跃机器人构型**：`Unitree G1 29DoF + 双 Dex3`。Franka Panda（`cooling_v1`）、Unitree H2（`humanoid_v1`）、G1+Inspire 为历史归档参考，**禁止继续维护或在主文档中混写**。
3. **仪器仿真边界**：只模拟机器人物理操作（manipulation）涉及的接触与交互面（盖子、滑窗、按键、样片、托盘、镊子）；**严禁将仪器内部光学/电路/装饰零件（如数千个非交互几何）加入物理碰撞计算**。
4. **暂停低 ROI 扩张**：在 Paper 1 的 FTIR Demo 闭环前，停止继续往 `PAPER_CANDIDATES.md` 追加候选论文。

---

## 二、存储与 Git 红线（违反即回滚）

1. **严禁大文件入 Git**：
   - 单个文件 **> 5 MB** 禁止 `git add`；
   - 以下路径/扩展名**永久禁止入 Git**：`runs/`、`analysis/`、`camera_frames/`、`attempt_archives/`、`attempts_extended/`、`*.npz`、`*.pkl`、`*.mp4`（除非经 owner 特批放入 `milestones` 外部存储）、`*.zip`、`__pycache__/`。
2. **严禁复制 `source_snapshot/`**：
   - 任何运行目录禁止拷贝整套 Python 源码作为快照；
   - 溯源只需在 `run_meta.json` 中记录 `git_commit`、`git_dirty` 和（若 dirty）一份轻量 `git_diff.patch`（< 100 KB）。
3. **三级存储与硬配额**：
   - **Tier 1（Git 仓库）**：纯代码 + 任务规范 JSON + 精简文档，目标 `< 500 MB`。
   - **Tier 2（临时调试区 `_scratch_runs/`）**：**总配额 ≤ 20 GB，最多保留最近 10 次调试**。默认只落盘标量曲线 + 失败码 JSON + 抽帧 5~10 张图（单次 `< 50 MB`）。超过配额必须先清理旧失败记录再启动新实验。
   - **Tier 3（里程碑归档区）**：仅对**独立验收全通过**或**论文图表直接引用**的版本保存完整录像与关键复现数据，并同步留底至本地 `F:\ScienceGym_hub\milestones\`。
4. **本地数据唯一存放盘符（Windows 本机）**：ScienceGym 一切本地仓库、数据、视频、缓存和报告一律存放在 `F:\` 下，严禁写入 C 盘临时目录。

---

## 三、代码与脚本纪律

1. **禁止“一轮调参一个新脚本”**：调参数只改配置文件（YAML/JSON）或命令行参数；禁止在 `simulation/g1_cooling_demo/` 根目录继续平铺 `screen_*` / `diagnose_*` / `probe_*` / `advance_*` / `finish_*` 一次性脚本。
2. **临时排查脚本用完即清**：放入 `scratch/` 目录，问题定位后即删除，不进入主模块。
3. **根目录保持洁净**：严禁在 `/home/amax/data/media/xyl_ps/scigym/` 根目录直接输出 `.log`、`.json` 或临时 `.py` 脚本。

---

## 四、实验迭代与报告规范

1. **先写 3 行假设再跑仿真**：每次启动仿真前说明：① 改了什么、② 预期修复哪个指标、③ 失败看哪个物理量。
2. **耗时熔断**：任何预计墙钟耗时 **> 20 分钟** 的仿真运行，或涉及核心架构变更的操作，启动前必须先汇报原因与预期收益，不得盲目连跑数十轮。
3. **禁止“审计废话”**：README、看板与回复只写事实、核心数据、明确限制与下一步行动；禁止跨章节反复粘贴冗长的免责声明；唯一进度看板为 `PROJECT_STATE.md`（严格 ≤ 2 页，就地更新，不生成日期副本）。
