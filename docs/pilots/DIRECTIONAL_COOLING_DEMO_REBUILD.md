# 首篇论文 demo：操作范围与交付清单

本清单记录 2026-11-06 用户纠正后的执行范围：**模拟机器人完成论文所需的物理操作；设备内部光学、电路、热学和精细机构不作为模拟目标。** 不提供工期或完成百分比。状态以同目录 `directional_cooling_demo_rebuild.json` 及对应证据为准。

## 最新执行状态

**记录版本 0.90：30 项任务已关闭 14 项，16 项未关闭；完整测量连续验收 0/2，完整论文分支 0/11。** 不提供工期估计，分别初始化的片段不计为完整实验。

[进展页面](../../viewer/cooling_lab_runtime_v1/index.html)新增本轮原实验室中的全身与接触近景，取自实际取放轨迹；独立原生复验通过后才自动生成并展示完整 68.55 秒片段录像，画面无叠字、不插值。旧遮挡视角已保留为被替换的预览，不用于新录像。

新的连续翻面版本通过 10 项准备检查、78 项控制交接检查和 7 项隔离启动检查；[执行队列](../../simulation/g1_cooling_demo/analysis/measurement_flat_continuous_refined_flip_advance_02/pipeline.json)等待当前翻面诊断及独立复验通过，随后从工具区原初态执行，不恢复诊断状态。第 10 轮连续取放的 543.476 秒失败记录已保存，未重复启动同一失败版本。

后续换吸笔所需的临时放镊也完成初步筛查：[原镊子与空出的原材料玻片](../../simulation/g1_cooling_demo/analysis/measurement_flat_passive_tool_parking_01/review.json)的 6 个无驱动支撑工况通过，最大穿入深度 5.146 微米，没有添加支架。直接小范围调整不适用；[抬高后转向再下降的 89 状态路径](../../simulation/g1_cooling_demo/analysis/measurement_flat_public_tool_parking_02/review.json)通过机器人与静态地图检查。该路径从翻面前的公开姿态假设出发，尚须接到实际放样末态，并验证手、镊子、玻片的接触及松手；不计放镊成功。

**取放修正版已通过运行与控制指令重放。** [第 04 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_opened_sample_cycle_04/review.json)完成 68.547 秒夹起、抬升、放回及撤镊，样片抬升 10.513 毫米、无外部支撑持有 6.479 秒，末段支撑保持约 1 秒，归位偏差 0.104 毫米；原接触、涂层保护与指力限制通过。68,547 条指令、137 帧相机输入与事件重放一致；独立原生物理复验正在执行，尚不计闭环任务关闭。

视觉校正第 01 轮在移动前发现原下降末端不可达，500 条指令与 40,000 个原生步精确重现该失败。[第 02 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_visual_refined_flip_delivery_02/pipeline.json)增加 5 毫米下蹲，保持双脚框架重新筛查和执行校正路径。[放置执行队列](../../simulation/g1_cooling_demo/analysis/measurement_flat_observed_support_placement_delivery_01/pipeline.json)已冻结源码，等待翻面运行、控制重放和原生复验均通过，再导出持片观测并执行放置与撤手；不拼接为连续实验。

**当前实际阻塞与修正：** 带载翻面第 05 轮在 36.001 秒因背面视觉确认超时而停止；原接触界限、三指保持和双侧夹持检查通过，最大工具滑移 0.922 毫米，最大指力 3.404 N。首次稳定图像中心偏差 1.534 毫米、法向偏差 0.04048 弧度，超过原 1 毫米 / 0.03 弧度要求。36,001 条指令重放一致，独立原生复验正在执行；此前等待该轮通过的连续翻面队列未启动。

[新的视觉校正诊断](../../simulation/g1_cooling_demo/analysis/measurement_flat_visual_refined_flip_delivery_01/pipeline.json)从公开前段重放 32,001 条指令后启动，前段指令误差为零。仅允许一次基于新 RGB-D 的校正，重新筛查手腕调整与剩余路径，并要求另一张新图像满足原验收范围才继续搬移。原接触限值未更改。这是分别初始化的诊断，不计路线连续性或翻面成功。原初态取放第 10 轮也因松夹负载收敛超时结束，正在保存记录；延长等待的初始化第 04 轮随后通过运行与控制重放，正在独立物理复验。

**新增放置控制器，尚未执行机器人放置。** [公开路径准备](../../simulation/g1_cooling_demo/analysis/measurement_flat_support_placement_preparation_03/review.json)检查了校正、下降、撤镊、抬手与侧移观察的 105 个机器人状态。先测稳定持片载荷，下降出现卸载迹象即停住，持续确认后才请求松夹；身份仍由独立原生接触判定。撤手后要求两张新图像确认样片稳定。[13 项载荷门槛检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_support_unload_gate_02/review.json)和[13 项图像门槛检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_placed_back_gate_01/review.json)通过，均不计物理成功。

放置候选已拒绝 0.1–0.6 毫米直接松夹的落片方案；原铜片、玻璃与台面的接触参数不变。新的[放置请求](../../simulation/g1_cooling_demo/analysis/measurement_flat_support_placement_proposal_02/request.json)绑定 18 个组件工况（0/10/20 微米间隙、两个方向的正负微小倾角），最大穿入深度 19.412 微米，保持原 20 微米上限；机器人仍须实际达到并确认支撑。新[支撑验收检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_support_placement_audit_01/review.json)重算休眠后的原生接触力，72,000 步验证中执行状态未变，并拒绝提前松夹、重复事件和漏步。该修正目前属于新放置验收器，未修改在跑的旧夹样验收。

[内侧像素拟合铜片平面](../../simulation/g1_cooling_demo/analysis/measurement_flat_copper_back_precision_02/review.json)改善了选定观察姿态的法向估计。侧移 6 厘米的放置后视角仍可识别完整背面；另一个侧移 10 厘米的旧可见候选被更严格方法拒绝，没有替换在跑翻面的检测器。这里使用的是规划图像，不代表实拍标定或机器人放置已经通过。

**本轮新增：连续翻面执行器已准备，尚未执行完整物理链。** 从实际张镊后抬片状态重放 32,501 条指令，78 项[控制交接检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_opened_live_flip_handoff_01/review.json)通过。独立源码阶段通过 10 项[准备检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_continuous_flip_candidate_01_inputs/preparation_review.json)、7 项[隔离启动检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_continuous_flip_actor_start_01/review.json)和 10 项[原生验收边界检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_retained_flip_outcome_01/review.json)。新增观察阶段的相机采样和持片悬停验收，继续检查原碰撞、指力、滑移及涂层保护；不将悬停当作放片或测量完成。[连续执行队列](../../simulation/g1_cooling_demo/analysis/measurement_flat_continuous_flip_advance_02/pipeline.json)设定为仅在初始化翻面第 04 轮通过运行、控制和独立物理复验后启动。该前提随后失败，因此没有启动新的连续运行。

**带载翻面第 04 轮失败：** 在实际张镊后抬片状态初始化的版本，于 16.97635 秒触发正侧镊尖/铜片 21.6421 微米穿入深度，超过原 20 微米限值；三指及双侧镊尖接触仍保持，未完成背面观察。16,977 条控制指令重放一致；原生物理复验也精确重现失败，位置、速度、传感器、深度与 RGB 误差为零。[失败末态几何](../../simulation/g1_cooling_demo/analysis/measurement_flat_tip_rotation_final_04/review.json)确认存在实际交叠，整体旋转后交叠深度保持不变；没有据此更换碰撞算法或放宽验收。[原生内存复制](../../simulation/g1_cooling_demo/analysis/measurement_flat_native_data_copy_01/review.json)在 8,000 步前段后复制并对照 2,000 步，状态、接触、传感器与原记录误差为零。[完整前段重放及失败窗口对照](../../simulation/g1_cooling_demo/analysis/measurement_flat_native_failure_window_04/review.json)已完成：原 12.5 微秒基线精确复现失败；同一原生内存状态、同一指令的最后 0.47635 秒窗口在 6.25 / 3.125 微秒下未违反原接触界限。这不是闭环成功，生产步长未据此更改。

**接触响应候选已进入新的带载测试。** [夹具对照](../../simulation/g1_cooling_demo/analysis/measurement_flat_tip_response_fixture_01/review.json)中，仅将两处镊尖/铜片响应时间从 0.2 毫秒改为 0.1 毫秒，原工具在 12.5 微秒步长下的最大穿入深度为 16.091 微米，通过原 20 微米门槛；25 / 50 微秒仍失败。因此保留原步长和原 46 个弹性坐标，[翻面第 05 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_observed_loaded_flip_delivery_05/pipeline.json)已完成本轮原生运行，但在背面视觉确认处失败；独立源码阶段继续复验这两处响应改动。41 项编译参数保留检查通过，外形、质量、摩擦、工具弹簧与原限值不变。这是未经过硬件标定的新接触模型，不继承旧执行资格；必须重新通过完整运行及独立复验。 对应的新连续候选已通过 10 项[准备检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_continuous_flip_candidate_03_inputs/preparation_review.json)和 7 项[隔离启动检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_continuous_flip_actor_start_03/review.json)；[第 04 执行队列](../../simulation/g1_cooling_demo/analysis/measurement_flat_continuous_flip_advance_04/pipeline.json)因本轮带载翻面视觉验收失败而未启动；重新通过前提后才从原工具区运行，终点仍只到持片悬停。

**静态场景加速候选：** 保留全部形状，将 7,018 个固定几何直接挂到世界坐标；48 个细小框架变换存在编译差异的几何保留原挂接。[几何](../../simulation/g1_cooling_demo/analysis/measurement_flat_world_static_geometry_03/review.json)与[接口检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_world_static_interfaces_01/review.json)通过，7,629 个接触用途分类、2,239 个公开设备几何不变。[两个短窗口共 3,200 个原生步](../../simulation/g1_cooling_demo/analysis/measurement_flat_world_static_cost_01/review.json)的位置、速度、接触数量完全一致，当前并行负载下物理计算快约 6%–11%；未验证整段轨迹，也未替换在跑模型。另一次[积分方法对照](../../simulation/g1_cooling_demo/analysis/measurement_flat_flexure_integrator_compare_01/review.json)的 6 个工具/铜片接触工况全部超过原限值，候选均拒绝。

第 11 轮后段已结束：原生记录确认**未有效抬片、悬空持有 0 秒、归位误差 1.729 毫米**，样片验收失败。这与[原始 RGB-D 测高](../../simulation/g1_cooling_demo/analysis/measurement_flat_actual_arrival_visual_height_11_01/review.json)显示的原支撑高度一致。带张镊的[第 12 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_actual_arrival_sample_suffix_12/review.json)在 129.871925 秒因镊尖/铜片穿透 22.606 微米超过原 20 微米上限而停止；129,872 条控制指令重放一致，但不计物理成功。相同配置的连续第 08 轮已主动停止并保存 130.0494 秒前段，该前段本身未观测到上述夹样越界。

**样片已实际抬起和悬空持有，但放回撤镊失败。** [夹样第 09 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_sample_cycle_09/review.json)与[第 10 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_sample_cycle_10/review.json)分别抬高 10.292 / 10.294 毫米、无台面支撑持有约 6.389 秒；随后撤镊带动样片约 3.35 毫米，在 55.586 / 55.569 秒触发玻璃/铜片原 20 微米接触界限。原始 RGB-D 也观察到约 10.2 毫米抬升。55,586 / 55,570 条控制指令均重放一致；独立原生物理重放尚未完成，完整取放不通过。两轮均为初始化组件，不继承前段路线连续性。

使用实际张镊到站状态的[修正第 01 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_opened_sample_delivery_01/pipeline.json)将平均夹持目标调至原范围内的 3.3 N，但闭合阶段在 18.0688 秒仍以 20.019 微米超过原 20 微米界限；控制器与独立物理重放均精确重现失败，原接触验收仍不通过。[修正第 02 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_opened_sample_delivery_02/pipeline.json)因此将整个夹样周期设为 12.5 微秒，而非只在抬升后细化。两轮均有视觉抬升判断，实际指力仍限 4 N，闲置吸笔只允许接触唤醒休眠。

**[连续第 10 轮已从原工具区执行，松夹收敛超时](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_chain_delivery_10/pipeline.json)。** 10 项准备检查和 18 项控制器交接检查通过；取镊、跨工位、张镊观察、样片外侧下降及夹样在同一次运行中执行，3.3 N 指令及整个样片阶段 12.5 微秒步长均显式声明。视觉判断要求原样片抬高超过 5 毫米才可进入放回；它不替代物理验收。该连续版本未启用吸笔休眠，不把初始化测试的结果当作本轮成功。当前交付录像仍是已通过的 403.4 秒携物组件。


**后续翻面路径：** [新镊子与现有玻璃支撑的候选](../../simulation/g1_cooling_demo/analysis/measurement_flat_actual_rim_flip_screen_05/review.json)先把样片移至右前方并抬高 18 厘米，再翻面、横移和配合 12 厘米下蹲下降。[801 个加密状态](../../simulation/g1_cooling_demo/analysis/measurement_flat_actual_rim_flip_dense_01/review.json)在把工具/样片绑定到实际规划手腕后通过几何检查，足部位置最大变化 0.143 毫米；[81 个姿态的静态平衡](../../simulation/g1_cooling_demo/analysis/measurement_flat_actual_rim_flip_balance_02/review.json)在原电机和足部约束内可行，计入工具与样片重量。原两片玻璃没有添加或挪动。已查看规划全身与近景图，**这些是离线规划，不是实际翻面录像，也未检查释放**。公开输入规划器已用[28,501 条指令重放导出的实际抬片观测](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_observed_lift_inputs_10_02/review.json)验证：更正沿工具纵轴的翻转方向后，[81 个机器人姿态](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_public_flip_plan_10_05/review.json)、[801 个加密几何状态](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_public_flip_dense_10_05/review.json)与[81 个静态平衡姿态](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_public_flip_balance_10_05/review.json)通过。终点明确为原玻璃上方 1 毫米的持片悬停，后续还须观察下降、接触与释放，不能据此算作已经放好样片。

[带载翻面第 01 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_observed_loaded_flip_01/review.json)已结束并失败：继承实际抬片观测、手指目标、负载估计器记忆和首条电机指令，以电机力矩执行抬高、翻面、横移、下蹲和持片悬停。使用原完整实验室及原样片，不进行运行时物体位置赋值。该轮是记录位置/速度初始化的新组件，不继承旧轨迹资格；12 厘米下蹲明确列入目标姿态，原 5 厘米高度误差限围绕该目标检查。在 20.4791 秒，正侧镊尖/铜片穿入深度达到 20.1987 微米，超过原 20 微米限值；停止前仍保持双侧夹持。20,480 条电机指令重放一致，独立原生物理重放也已完成：位置、速度和传感器误差为零，精确复现原接触越界，判定失败。未调整限值，未计为翻面通过。

**翻面后观察已补入控制流程。** 原直线翻面姿态中手掌遮住大半样片，规划原始相机帧未通过背面识别。改为抬高后侧转 −30°、观察完成再恢复方向并下降：[801 个几何状态](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_public_flip_dense_10_10/review.json)与[81 个静态平衡姿态](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_public_flip_balance_10_10/review.json)通过。[背面识别评估](../../simulation/g1_cooling_demo/analysis/measurement_flat_flipped_coupon_visibility_10/review.json)在该规划视角的中心误差为 0.191 毫米、法向误差 0.00272 弧度；空图、无深度、错误半径及半片遮挡均拒绝。下降后的手仍遮挡样片，因此只将抬高后的视角用于当前观察关卡，未声称全程可见或实际感知已通过。

[带载翻面第 03 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_observed_loaded_flip_delivery_03/pipeline.json)已在 16.9643 秒失败：负侧镊尖/铜片穿透 20.7694 微米超过原上限，尚未达到背面观察关卡。16,965 条指令及独立原生重放均已完成，位置、速度和传感器误差为零，精确复现接触越界。该控制方案要求：翻面后先停稳，必须用新的 RGB-D 确认铜片背面位置和朝向，才可横移及下降。前一次第 02 轮在 XML 初始化时失败，0 个原生步；同一份未修改场景文件可独立正常加载，调整模型编译与渲染初始化顺序后第 03 轮开始运行。第 01 轮已在翻面中途触发原接触限值，结果如下。所有结果仍待独立控制与物理复验，悬停不计为放样、撤镊或完整实验完成。

张镊后第 01 轮失败的独立物理重放已结束，位置/速度误差为零，原接触与样片指标仍判失败。[第 03 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_opened_sample_delivery_03/pipeline.json)在同一实际到站状态以 3.0 N、12.5 微秒步长对照第 02 轮的 3.3 N；两轮都保留视觉抬升判断和原物理限值。


**连续控制器交接已接入。** [直接交接](../../simulation/g1_cooling_demo/analysis/measurement_flat_live_flip_handoff_02/review.json)通过 72 项检查；[经实际任务后段路由的交接](../../simulation/g1_cooling_demo/analysis/measurement_flat_live_flip_suffix_handoff_03/review.json)通过 78 项检查，重放 28,501 条原始传感器对应的前段指令，随后检查交接和下一控制包。保留手指负载估计、足部定位记忆和首条电机指令，重置的仅是子控制器相对时钟，不读取或重置物理场景。该检查未执行新的连续物理链；现有连续第 10 轮仍执行其启动时冻结的取放策略。

实际抬片的[涂层朝上图像对照](../../simulation/g1_cooling_demo/analysis/measurement_flat_copper_back_front_rejection_01/review.json)被背面识别器拒绝，避免把裸铜边圈误认为铜片背面。张镊后第 02 / 03 轮都已通过新的视觉抬升确认，两轮随后均在张镊负载收敛前超时，未执行撤镊。第 03 轮抬片 10.378 毫米、无支撑持有 6.408 秒、放回误差 0.111 毫米，尚不计完整取放通过。

**后续放片控制：** 翻面后若直接使用翻面前的张镊受力参考，公开质量/姿态模型中的法向合力偏差可达 0.239 N。[朝向补偿的张镊目标](../../simulation/g1_cooling_demo/analysis/measurement_flat_oriented_open_targets_01/review.json)在 81 个规划姿态中通过 12 项目标与记忆保留检查；未执行实际释放。后续版本的背面观察还要求每个 1 毫秒控制包都保持位姿合格满 0.5 秒，补查两帧相机之间的扰动；6 个边界/中途扰动/缺包检查通过，正在运行或复验的旧束保持冻结。

**翻面失败归因尚未完成。** 两组失败时样片倾角接近，但[提取原镊尖与铜片几何的旋转对照](../../simulation/g1_cooling_demo/analysis/measurement_flat_tip_rotation_invariance_01/review.json)中相对位置不变时接触深度稳定，没有据此认定碰撞算法有误。[短时间窗口](../../simulation/g1_cooling_demo/analysis/measurement_flat_loaded_flip_contact_window_01/review.json)未精确复现原失败，不能用它选择更小步长或新的 CCD 设置。完整数据序列化的候选也因睡眠体碰撞缓存错误失败，未接入运行器；已有完整轨迹与从起点开始的独立重放继续保留。

**实际张镊到站后的夹样第 02 轮结果：** 抬高 10.513 毫米、无台面支撑持有 6.479 秒、放回位置误差 0.104 毫米，未触发原接触上限；两侧镊尖已卸载。然而张镊负载误差在原等待期限末仍为 0.0567 N，未达到原 0.04 N、连续 0.5 秒的条件，故未执行最终撤镊。完整取放仍失败，最终支撑验收时间窗也未达到，独立物理重放正在进行。[第 04 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_opened_sample_delivery_04/pipeline.json)在独立源码目录中把等待截止由动作时钟 47 秒延至 55 秒；指令、收敛门槛和物理限值不变，已开始从同一实际张镊到站状态重新执行。

[新的实际抬片公开输入](../../simulation/g1_cooling_demo/analysis/measurement_flat_opened_observed_lift_inputs_02/review.json)已重放 32,501 条指令，误差为零。其翻面路径通过 801 个几何状态及 81 个静态平衡姿态；[带载翻面第 04 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_observed_loaded_flip_delivery_04/pipeline.json)从这次实际抬片状态启动，采用逐控制包连续停稳判断和新的背面图像确认。仍属于单独初始化组件，未获得前段路线连续性或放片资格。

从下方用原吸笔接近裸铜背面的备选方案也已做几何筛查：原笔身/套环与台面下缘相交，12 个候选均拒绝，未更改实验室或执行该方案。另对同一水平持镊姿态直接放入 FTIR 的 32 个角度/高度候选做筛查，均碰到原样品仓侧壁；没有据此删除仪器外壳或跳过换工具环节。


为检查工具内部弹性自由度能否进一步简化，已比较保留全部外观、接触面及惯性的候选：[20 组非线性静力对照](../../simulation/g1_cooling_demo/analysis/measurement_flat_reduced_flexure_static_01/review.json)中，46 → 16 个弹性自由度的界面最大差约 9.75 微米。然而[固定端接触对照](../../simulation/g1_cooling_demo/analysis/measurement_flat_reduced_flexure_contact_03/review.json)仍未通过原穿透界限，因此**没有替换生产模型，也不计任何操作通过**。前两次机械夹具的适用限制已分别记录。

**当前可核对的新增结果：** 第 09 轮从原初态连续完成 **403.4 秒**取镊、跨工位、收手入站和工作姿态调整，已通过 [66 项独立原生物理检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_pickup_work_stance_09/physical_review.json)、控制器重放与官方电机限值检查。403,401 个传感器包及 91 帧相机数据重放一致，位置、速度、传感器和图像误差均为零；长程持镊最大腕部相对漂移 **2.229 毫米**，最大指力 **1.975 N**，无原接触上限越界。[全景录像](../../simulation/g1_cooling_demo/analysis/measurement_flat_pickup_work_stance_09/overview.mp4)和[操作近景](../../simulation/g1_cooling_demo/analysis/measurement_flat_pickup_work_stance_09/contact.mp4)已生成，403.4 秒、720p、24 fps；无叠加文字、无物理状态插值。这是一次连续携物组件通过，尚未包含样片取放，不代表完整实验或重复运行验收通过。

使用第 09 轮自身到站状态的[主动观察第 10 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_inspection_10/physical_review.json)完成 16 秒初始化动作，12 项独立原生检查通过。抬手 8 厘米、转腕 15°后，[两侧镊尖](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_inspection_observation_10_surfaces/review.json)分别获得 277 / 120 个有效表面点，原识别门槛不变；6 厘米候选的下侧仅 98 点，按原门槛拒绝。根据这次实际观察进行的[工作站姿、接近与悬停筛查](../../simulation/g1_cooling_demo/analysis/measurement_flat_actual_arrival_sample_screen_09/review.json)通过 3 条路径、每条 61 个静态状态；仍需实际控制和接触验证。

## 既往执行记录（各轮当时状态；当前结果以上方最新状态为准）

**夹样仍未通过。** [闭合微调第 01 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_centered_sample_cycle_01/review.json)在 43.1266 秒接触越界；[合力与力矩平衡第 02 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_sample_cycle_02/review.json)将局部持镊漂移降至 0.0415 毫米，但在 19.8323 秒仍出现下侧钢镊尖/铜片接触深度 20.578 微米，超过原 20 微米界限，尚未提起。43,127 / 19,833 条控制指令分别重放一致，失败轨迹保留。现用相同失败前轨迹比较两处钢镊尖/铜片的接触响应时间；不修改几何、质量、摩擦、时间步长或验收上限，短时开环诊断不计样片操作成功。

接触检查缓存已用于新的初始化诊断，1.00055 秒短段的独立原生位置、速度和传感器重放误差为零，1,001 条控制指令重放一致；它没有执行完整样片周期，按原要求仍判不合格。第 09 轮交付保留了对应冻结源码。

三组开环接触响应短对照均越过原接触深度上限，未据此选择完整场景模型。[夹样第 03 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_sample_advance_03/pipeline.json)保留原物理模型，在 18.339 秒发出提起动作，18.7383 秒仍因下侧镊尖接触越界而失败，样片未实际提起；18,739 条控制指令重放一致。等待门槛属于控制器提起决策，不是物理成功标准。第 04/05 轮闭环比较仅两处钢镊尖/铜片接触的 0.2 / 0.1 毫秒响应时间，分别在 20.4082 / 20.3642 秒失败：样片中心曾升高约 4 毫米，但仍绕玻璃支撑边缘旋转，随后滑落，稳定离台夹持均为 0 秒。20,409 / 20,365 条控制指令重放一致。[姿态诊断](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_hold_geometry_05/review.json)确认这不是稳定提起。第 06/07 轮的 2.2 / 3.0 N 夹紧指令仍分别在 19.2084 / 13.65755 秒发生镊尖接触越界，均未提起样片；19,209 / 13,658 条指令重放一致。

**当前修复：先在样片外侧下降，再水平进入裸铜边缘。** 真实到站后段第 09/10 轮都在闭合前触发工具力矩检查；[记录几何诊断](../../simulation/g1_cooling_demo/analysis/measurement_flat_actual_approach_geometry_09/review.json)发现旧悬停点位于样片边缘内侧，下降时下侧镊尖已将样片顶歪。第 11 轮改为边缘外 2 毫米悬停，随后下降和水平插入，正在原到站状态初始化验证。56 / 76 秒姿态的后处理视角不能同时识别两侧镊尖，未冒称完成近距离重新观察。第 09 轮虽有 84,000 条电机指令重放一致，但拒绝末包未记录、末帧未消费，完整控制器重放仍不通过；新执行器已将传感器记录移到控制器调用之前。

外侧下降的[10 项规划/控制器交接检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_outside_rim_descent_01/review.json)通过：垂直下降全过程保持边缘外 2 毫米，下降完成后再水平进入，不改变自身状态或原碰撞边界。这仍不是实际接触通过。另补齐了搬运后的张镊步骤：第 12 轮在保持腕部姿态时将运输夹紧放松到原工具保持负载（平均 0.9 N），待负载稳定并用新 RGB-D 确认至少 2 毫米张口后才接近样片。该轮正在初始化验证，原开合成功不直接转移到这次动作。

**数值接触仍未解决完整夹样。** 第 08 轮在 25 微秒步长下完成负载等待并发出抬升，26.361875 秒时镊尖接触深度 22.6404 微米超过原 20 微米上限，稳定离台夹持仍为 0 秒；26,362 条指令重放一致。以相同失败前状态和电机指令重算最后 0.36185 秒，12.5 微秒步长最大接触深度为 0.237 微米，未越界。这是开环数值对照；第 09 轮闭环夹样正使用 12.5 微秒步长验证，尚未通过。

**当前运行补充：** 第 11 轮外侧下降已越过旧失败位置并进入闭合；第 12 轮张镊后通过新图像的两侧镊尖、样片及至少 2 毫米张口检查，已进入样片周期，均尚未判定成功。第 10 轮局部夹样试验只在公开抬升决策后将 25 微秒细化为 12.5 微秒；[6 项原生时序检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_native_lift_period_transition_01/review.json)和 [12 项记录边界检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_lift_period_record_check_01/review.json)通过，26,520 个原生状态精确重放。带张镊步骤的连续第 07 候选已通过 10 项准备检查，尚未执行。

**连续候选第 05 轮已保留轨迹并主动替换：** 发现上述接近错误后，在 117.7796 秒停止沿用旧路径的[连续候选](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_chain_candidate_05/supersession.json)，避免重复同一错误。原初态、部分轨迹和停止原因均保留；新后段修正通过后再完整执行。原生时序、控制器和物理边界仍按原要求检查，不计完整实验通过。


**新的连续第 08 轮已启动：** 使用上述张镊、重新观察和边缘外下降修正，通过 10 项准备检查后，从工具区原始状态重新执行取镊、跨工位和样片操作。独立控制、物理、电机检查与录像已排队；未拼接初始化短段，也未计为成功或完整实验。

保留的第 03 连续候选已准备“实际到站 → 抬手 8 厘米主动观察 → 工作站姿 → 夹样 → 放回撤镊”，[10 项准备检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_chain_candidate_03_inputs/preparation_review.json)、6 项隔离首包、[14 项夹样交接及退出时序检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_wrench_handoff_check_01/review.json)和[9 项本次实际到站交接检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_pickup_boundary_02/review.json)通过。动态结束时间保留完整 5 秒撤出/抬手及 2 秒稳定，并在最后 1 秒仍要求至少 0.5 秒实际支撑；缺失释放事件不会缩短等待。第 03 候选未执行完整连续链；第 05 轮后因接近错误主动替换，见上文。

下列记录保留此前的准备和失败过程；“已启动”等历史描述不代表当前进程状态。

**本轮修复的工作流缺口：控制器的公开地图原先只有建筑与台面，遗漏 Cary 等固定仪器；只检查身体中心路线还会漏掉支撑换脚造成的侧向摆动。** 新的[固定设备地图](../../simulation/g1_cooling_demo/analysis/measurement_public_static_equipment_map_03/review.json)显式声明 13 组固定设备、2,239 个静态几何，9 项结构检查通过；机器人自由度、关节和惯性未变，物理场景未增加动力学。散放工具、样片及盖/按键的实时状态不导出。[7 项隔离检查](../../simulation/g1_cooling_demo/analysis/measurement_public_static_equipment_isolation_01/review.json)通过，包括实际文件、进程和网络访问拒绝测试。该改动尚未获得完整路线资格。

补齐地图并纳入支撑摆动范围后，原入站姿态被几何检查拒绝；向身体收回 6 厘米的候选通过 234 个扫掠状态检查。第一次初始化入站试验在 25.8764 秒遇到腕部/掌部自身接触，穿透 20.26 微米超过原 20 微米界限；失败保留。第 02 轮继续使用原有的 0.8 毫米腕部避碰约束，**72.33 秒收手、转向、靠近与站稳已通过 [19 项独立原生检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_arrival_tuck_02/physical_review.json)及 [72,330 条控制指令重放](../../simulation/g1_cooling_demo/analysis/measurement_flat_arrival_tuck_02/controller_replay.json)**；位置、速度、传感器及指令误差均为零。最大局部镊子滑移 0.166 毫米，最大指力 1.649 N，到站位置误差 2.389 毫米，未发生原接触边界越界。该段从第 08 轮记录状态独立初始化，不继承此前路线资格。

**第 09 轮已从原初态启动取镊、携物跨工位、收手入站和工作姿态调整。** [9 项准备检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_mapped_preparation_09_inputs/preparation_review.json)、[5 项隔离启动检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_mapped_actor_start_09/review.json)及 [10 项隔离衔接检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_mapped_entry_boundary_09/review.json)通过；物理模型、初始位置/速度、接触和持物限值与第 08 轮相同。修改为声明固定设备地图、传感器驱动的收手规划以及继续启用腕部避碰约束。[流水线](../../simulation/g1_cooling_demo/analysis/measurement_flat_mapped_review_09/pipeline.json)绑定源码，通过实际执行后才进行整段独立重放和录像；这轮尚未获得完整路线或样片操作资格。

入站段的 [72.33 秒全景录像](../../simulation/g1_cooling_demo/analysis/measurement_flat_arrival_tuck_video_02/overview.mp4)与[持镊近景](../../simulation/g1_cooling_demo/analysis/measurement_flat_arrival_tuck_video_02/contact.mp4)已生成，均为 1280×720、24 fps、1,736 帧。相机保留原完整实验室，无字幕和物理插值；页面同时绑定物理、控制器和渲染证据，17 项访问与证据拒绝检查通过。它不代表前段取镊或完整实验通过。

新增的[16 秒主动观察动作](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_inspection_01/physical_review.json)已通过 12 项独立原生检查，位置和速度重放误差均为零。机器人实际抬手 6 厘米并转腕 15°，全过程三指接触保持，最大相对滑移 0.182 毫米、最大指力 1.660 N。该段从第 05 轮第 370.4 秒记录状态初始化，不继承其此前路线连续性或资格。 已生成 16 秒、1280×720、24 fps 的[全身短片](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_inspection_video_02/overview.mp4)与[持镊近景](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_inspection_video_02/contact.mp4)，保留完整实验室，无字幕叠加或物理状态插值。

原识别器按未受力 CAD 的左右符号分割点云，会把受握持变形后靠拢的镊臂分错。[新的表面分组诊断](../../simulation/g1_cooling_demo/analysis/measurement_flat_observed_split_02/review.json)仅使用原始 RGB-D、机器人自身状态及公开形状/平面结构：新视角两侧分别有 266 / 118 个独立表面点，两侧末端边缘均被实际观察到；100 点、0.7 毫米表面残差、90% 内点和 6 毫米末端修正门槛保持不变。空图和单侧表面对照均被拒绝。事后私有评估中的两尖端位置误差约 0.545 / 0.644 毫米，不是硬件精度承诺或夹片成功证据。

同一初始化物理场景中的“主动观察 → 工作站姿 → 样片接近 → 夹取放回”第 01 轮在 95.3557 秒失败：铜片与负侧镊臂穿透 22.49 微米，超过原 20 微米界限；实际最大抬片仅 0.070 毫米，未出现无支撑持有。95,356 个控制包及 190 帧图像重放一致。事后几何检查发现，开始抬片时只有上侧镊尖接触铜片，下侧仍有间隙；负载稳定不等于夹住样片。

**夹片第 02 轮在 121.001 秒因负载未稳定而停止，未进入提起步骤。** 未发生接触越界，121,001 条控制指令和 242 帧图像重放一致；样片在支撑面上倾斜，最大中心抬升 2.009 毫米、无支撑持有 0 秒，仍不合格。[公开输入受力检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_sample_gravity_balance_05/review.json)显示，旧闭合目标的三指法向合力为零，但当前姿态的已知镊子重力分量约 0.11955 N；末次三指最大目标误差 0.0347 N，未满足 0.015 N 门槛。这是目标设计诊断，不是接触力真值。

**夹片第 03 轮在 113.12245 秒、仍处于闭合时失败**：铜样与上侧镊臂穿透 22.47 微米，超过原 20 微米限值。尚未触发提起，最大中心抬升 0.101 毫米、无支撑持有 0 秒；[113,123 条控制指令重放](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_sample_controller_replay_04/review.json)误差为零。重力补偿保持平均对向夹紧目标 1.85 N，但不能独立解决上下镊尖未同时接触的问题。事后受力诊断还修正了编码器与电机排列顺序混用的问题；旧报告保留，新报告中的重力投影约 0.11955 N。该诊断错误没有进入运行控制器。

[闭合居中短试验](../../simulation/g1_cooling_demo/analysis/measurement_flat_centered_sample_cycle_01/contract.json)已启动：从声明的记录位置和速度单独初始化，仅根据自身手指负载的不平衡调整手腕，最大位移 0.5 毫米、最大速度 0.03 毫米/秒。公开输入由 76,001 个传感器包重放提取，9 项控制边界检查通过；仍须验证双侧夹持、离台持有和放回，不继承之前路线资格。

连续执行器已接入“到站 → 主动观察 → 工作站姿 → 样片操作”的传感器状态交接。[10 项准备检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_active_chain_candidate_02_inputs/preparation_review.json)、6 项隔离首包检查和 9 项交接检查通过；这是准备结果，尚未执行，夹持修正也未合入。新第 09 轮到站后将使用它自身的实际图像和握持状态复核，不以旧初始化姿态代替。

接触检查的重复读取已提出独立缓存实现，[1,000 个原生步与拒绝对照](../../simulation/g1_cooling_demo/analysis/measurement_flat_cached_contacts_check_01/review.json)的 9 项检查通过，接触越界、涂层保护、非预期支撑和力读取结果一致；仅检查部分耗时约缩短至原来的 1/4.53。没有删除碰撞对或修改验收限值，尚未替换当前运行，也不是整体仿真加速倍数。

第 08 轮从原初态完成长通道行走，但在工位前转身的第 341.8684 秒，右手与 Cary 仪器外壳碰撞，穿透 28.71 微米超过原 20 微米界限，整条路线失败。正在检查持物姿态在转身时的扫掠空间并设计到站前收手动作。此前[80 秒初始化诊断](../../simulation/g1_cooling_demo/analysis/measurement_flat_carry_lateral_correction_01/review.json)已完成，无原生接触越界或数值警告；最大相对滑移 **1.758 毫米**，末次记录 **1.381 毫米**。已通过之前碰撞的台脚位置，[8,000 个记录状态的几何检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_lateral_bench_clearance_01/review.json)中脚底球与该台脚最近约 **0.586 米**；不等于完整空间或连续任务验收。

新执行的 18 项准备检查、8 项变更核对、5 项隔离首包检查和 9 项启动前提均通过。物理模型、摩擦、质量、求解参数与全部接触/滑移限值不变；长通道控制器的仿真阶段超时从 120 调至 160 秒，以容纳限速下的横向纠偏，不代表交付时间估计。本次样片衔接受前段失败阻止，未执行样片取放；不会生成合格长程视频。

第 04 轮独立原生重放已结束：**57 项检查通过 56 项**，唯一失败项为长程持物滑移，最大 8.434 毫米超过 3 毫米门槛。位置、速度和传感器重放误差为零，控制器及官方电机检查均通过；这轮仍不合格，不生成验收视频。

第 06 轮已在 **32.1002 秒**主动停止并保留完整已执行前段。原因是同时进行的更长初始化携物诊断，在源时间 **176.1246 秒**发生右脚踝与 FTIR 台脚接触，穿透 35.34 微米超过 20 微米界限；镊子仍被三指持有，该诊断最大相对滑移为 1.758 毫米。第 06 轮前段自身未观测到这个碰撞，不能把另一诊断的失败冒记到其物理轨迹。其样片流水线因主动停止而结束，尚未执行夹片。

正在验证横向路线修正：旧速度指令将横向误差除以到远端目标的总距离，长通道中的侧向纠偏不足。新短段仅以自身里程计和公开路线增加有界横向反馈，模型、摩擦、质量、求解参数及接触限值不变；[8 项控制边界检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_lateral_feedback_check_02/review.json)通过，其 80 秒运行结果见上文。此前集成转腕控制的 1.35 N、40 秒初始化短段无运行失败，最大滑移 1.676 毫米；这些短段不能代替整条路线验收。

本轮第 04 轮已从原初态完成 **389.000 秒**取镊、携物行走、精确到位、工具检查和工作姿态调整，运行层面没有报错。但[记录几何复核](../../simulation/g1_cooling_demo/analysis/measurement_flat_carry_retention_geometry_04/review.json)发现，从 GR00T 交接开始至末态的镊子相对腕部位移为 **8.434 毫米**，超过原定 **3 毫米**限值，因此不能计为合格携物。完整原生物理、控制器和电机复核已启动；几何复核不替代独立原生重放。实际到位图像未能同时确认两侧镊尖的末端边缘，[样片衔接](../../simulation/g1_cooling_demo/analysis/measurement_flat_sample_advance_04/pipeline.json)已停止，未执行夹片。第 05 轮以 1.7 N 搬运预紧从原初态完成 390.600 秒；独立物理复核 57 项中通过 56 项，唯一失败仍为持物滑移，最大 4.456 毫米超过原 3 毫米限值。原生位置、速度和传感器重放误差均为零，仍不合格。

此前[20 秒闭环数值对照](../../simulation/g1_cooling_demo/analysis/measurement_flat_carry_solver_comparison_06/review.json)无运行异常，但漂移仍为 2.076 / 1.244 毫米，确认只改求解参数不足。独立手部保持与原有负载反馈的短段对照均比基线漂移更大，未采用。第 03 轮在 222.44 秒失去全部三指接触，222.8262 秒碰到地板，穿透 85.31 微米超过 20 微米界限，失败记录保留。以下历史记录中的“运行/排队”不代表当前仍在执行。

设备过程接口 A05 已按原范围完成[验收核对](../../simulation/g1_cooling_demo/analysis/ftir_interface_acceptance_01/review.json)：18 项接口测试、真实按键/背景过程重放以及原样片正反安装条件检查均有当前源码绑定。10 项证据核对通过；这是接口与独立评估边界的完成，不新增物理运行，不关闭样片装卸、SAMPLE 采集或整条流程。

**新平头镊子的 101.327 秒操作段已通过全部四类独立检查。** [第 05 轮](../../simulation/g1_cooling_demo/analysis/measurement_flat_tool_stroke_05/result.json)从原初态完成观察、接近、抓取、抬起、闭合、张开、放回、松手、撤离及静置；[19 项物理检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_tool_stroke_05/physical_review.json)、101,328 个控制包重放、官方电机限值与 [12 项镊尖开合检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_tool_actuation_05/review.json)全部通过。原生位置、速度及传感器重放误差为零。实际抬升约 28.22 mm，最大指力约 1.836 N，最终三指接触力为零、托盘支撑约 0.11952 N；没有非预期接触。完整开合间隙约 3.76 → 0.36 → 3.54 mm。[全身录像](../../simulation/g1_cooling_demo/analysis/measurement_flat_tool_stroke_05/overview.mp4)与[接触近景](../../simulation/g1_cooling_demo/analysis/measurement_flat_tool_stroke_05/contact.mp4)均已生成，1280×720、24 fps、无字幕叠加；页面 8 项证据与访问检查通过。单次工具操作通过不等于样片操作或完整实验通过。

此前第 04 轮在 96.5988 秒因拇指与托盘穿透 20.0554 微米而失败；原 20 微米界限保留。第 05 轮仅取消拇指额外 0.04 rad 张开，另两指保持原释放幅度，修复该碰撞。失败记录和未通过的休眠状态序列化恢复均保留，后者未用于本次执行。

跨工位第 01 轮在 65.468 秒取起工具后停止：固定抬高手腕的规划会产生腕部自身碰撞，较低抬升候选又不满足原 80 mrad 终点关节余量。它没有执行后撤，不计携物通过；依赖该轮的样片流水线已停止并保存失败。65,469 个传感器包重放误差为零，已用同一控制器估计状态复现问题。[新的约束规划](../../simulation/g1_cooling_demo/analysis/measurement_flat_carry_exit_screen_02/review.json)保留 5 cm 抬升高度，利用手臂冗余满足 0.8 mm 腕部间隙与原终点余量，原失败规划复现误差为零。第 02 轮实际完成抬手，但在 68.770 秒切换行走时，因尚未创建平衡器便写入约束而失败。已把约束交接移至首次求解前的初始化后钩子，6 项生命周期回归检查通过。加密规划还发现插值裕量不足及首个参考姿态跳变；修正后 [1,100 个姿态检查](../../simulation/g1_cooling_demo/analysis/measurement_flat_carry_exit_dense_02/review.json)全部通过，最小腕部间隙 0.801843 mm、首段参考变化为零，终点仍保留原 80 mrad 余量。第 03 轮从原初态重跑；旧失败不重判，静态和回归检查不计搬运成功。

修复后的隔离控制器通过 [68,771 个真实传感器包重放](../../simulation/g1_cooling_demo/analysis/measurement_flat_carry_handoff_replay_01/review.json)，拾取前段 65,468 包误差为零，首次行走交接返回正常电机指令。[25 秒后撤短段](../../simulation/g1_cooling_demo/analysis/measurement_flat_carry_suffix_01/result.json)实际执行到 90.468 秒，未报接触越界或物理警告。此短段从旧握持记录初始化，状态恢复不是精确原生历史，明确不计前段连续性或搬运资格；新第三轮继续从原初态独立执行。

**当前接续工作：**[新工具跨工位流水线](../../simulation/g1_cooling_demo/analysis/measurement_flat_pickup_work_stance_03_delivery/pipeline.json)已启动新的“取镊 → 携物穿过原实验室 → 到达材料工位 → 工作姿态”。其 10 项准备检查及 5 项隔离控制器启动检查通过；尚不继承旧工具的搬运资格。合并场景保留原实验室、原样片及候选 08 六件器材；官方 43 路机器人电机与始终关闭的吸笔通道分离。

[样片衔接流水线](../../simulation/g1_cooling_demo/analysis/measurement_flat_sample_advance_03/pipeline.json)已排队：使用新跨工位运行自身的相机记录与控制器定位事件，观察样片和两侧镊尖，再保留该终态执行接近诊断。它明确不计前段连续性，也尚未夹取样片。另已准备绑定新工具开合证据的 1.85 N 夹片候选，并修正“抬升前等待旧工具固定 3.3 N”的控制错误；工具配置与等待条件共 8 项回归测试通过，仍需实际接触验证。连续样片版本的 10 项准备检查确认原场景、初态、前段控制与验收限值一致；[接续执行器](../../simulation/g1_cooling_demo/analysis/measurement_flat_sample_chain_advance_03/pipeline.json)将在接近诊断、样片短段及其独立重放通过后，启动新的同次取镊、跨工位及样片取放。

现有可观看录像：

- [101.3 秒：新平头镊子抓取、开合与放回](../../simulation/g1_cooling_demo/analysis/measurement_flat_tool_stroke_05/overview.mp4)。四类独立检查通过，场景包括新增器材；无样片操作。
- [10 秒：新增器材场景中吸笔取放](../../simulation/g1_cooling_demo/analysis/measurement_apparatus_pen_pickup_video_02/overview.mp4)。21 项独立检查通过；机器人在笔旁预置，使用自身根部真值辅助平衡，吸力关闭。
- [382.8 秒：旧镊子取用、跨实验室移动与工作姿态](../../simulation/g1_cooling_demo/analysis/measurement_pickup_work_stance_02/overview.mp4)。56 项物理检查、控制器及电机检查通过；尚未取样片。
- [54 秒：保留旧持镊状态的原铜片夹起和归还](../../simulation/g1_cooling_demo/analysis/measurement_retained_specimen_video_19/overview.mp4)。27 项独立检查及控制重放通过；与前段不是同一次执行。

后续顺序：新工具跨工位与实际样片取放 → 翻面、工具交接和携样移动 → 样片装卸与 SAMPLE/ENTER → 收尾 → 两次完整连续运行、独立检查及干净视频。场景仍待用户验收。具体条件见下方任务清单和 [JSON 账本](directional_cooling_demo_rebuild.json)；[localhost 展示页](../../viewer/cooling_lab_runtime_v1/index.html)按实际运行记录更新。

## 既往执行记录（运行状态以以上最新记录和 JSON 账本为准）

### 本轮之前与本轮诊断详情（历史状态，不代表仍在运行）

最新可查看的两段录像：[382.8 秒取镊、跨实验室移动和工作姿态](../../simulation/g1_cooling_demo/analysis/measurement_pickup_work_stance_02/overview.mp4)通过 56 项独立物理检查、控制重放与官方电机限值；[54 秒原铜片夹取、观察放回和松镊](../../simulation/g1_cooling_demo/analysis/measurement_retained_specimen_video_19/overview.mp4)通过 27 项独立物理检查及 54,000 个控制包重放。两段不拼接为完整实验。

实际新悬停的第 21—24 轮分别尝试末段进给、载荷等待、加深进入和减小闭合力，均未修复尖头镊子的夹片滑脱。第 24 轮在 18.92795 秒停止，最大抬升 3.508 毫米；18,928 个控制包、37 帧相机重放一致，但物理操作失败。接续流水线 03 因此前提失败而结束，没有启动后续连续夹片或原初态长链。原失败和全部接触门槛保留。

**新增可观看结果：**[10 秒 G1 在候选 08 器材场景取放吸笔](../../simulation/g1_cooling_demo/analysis/measurement_apparatus_pen_pickup_video_02/overview.mp4)通过 [21 项独立原生重放检查](../../simulation/g1_cooling_demo/analysis/measurement_apparatus_pen_pickup_replay_02/review.json)，完成三指夹持、抬升约 52.76 毫米、放回自由受力停放座与松手。候选 08 的所有非机器人初始物件状态保留；机器人在笔旁预置，使用自身根部真值辅助平衡，吸力始终关闭。这是器材取放部件通过，不计自主走近、样片搬运或完整实验。

**当前夹片修复方向：**根据[厂家尺寸与用途](https://www.ideal-tek.com/public/upload/PDS/2A.SA.0.IT.pdf)另建 Ideal-tek 2A.SA.0 平头镊子候选，长度 120 毫米、尖端宽 1.90 毫米、厚 0.11 毫米；内部截面和材料参数明确标作推断，并非厂家 CAD。原托盘上的 16 项静置支撑检查通过，6 个 Dex3 静态握持候选通过。原深色工具识别规则将银灰镊子与托盘混为一体，已修正为显式银灰材质亮度先验，单帧识别通过。新的原生整机试验已完成连续四帧观察并进入伸手接近阶段，后续抓取、开合与归还尚待结果。新工具不继承旧镊子的运行资格，也尚未替换正式场景。 新工具约 12.19 g，原执行器固定 0.15 N 放回支撑门槛高于其自重，因此第 02 轮在 22.8778 秒接近阶段保存并停止。第 03 轮在运行前按模型自重的 80% 定义 0.09566 N 支撑门槛，并由真实终端网格测量 7 mm 初始夹口；旧记录不重判，原接触、负载和电机限值不变。 第 03 轮在 39.675 秒因腕部/掌部自身接触超过 20 微米而失败，尚未取镊。第 04 轮加入仅由自身编码器计算的 0.8 mm 腕部避碰约束，并在加入候选 08 全部六件器材的场景中运行。合并初态 6 项检查通过，43 路机器人电机与保持关闭的 1 路外部吸笔接触通道分离；这不计新工具或整条实验通过。

2026-11-08，记录版本 0.45：**30 项任务已关闭 13 项，仍有 17 项未关闭；完整测量连续验收 0/2，完整论文分支 0/11。** 桌面视觉取镊、跨实验室移动、相机到位与腕部检查已在同次运行中连续完成 362.6 秒，控制器重放及官方电机限值检查通过，干净的全身/接触录像已编码。全程 49 项独立原生物理检查已通过，位置与速度重放误差均为零；[6 分 2.6 秒连续全身录像](../../simulation/g1_cooling_demo/analysis/measurement_pickup_inspection_03/overview.mp4)及接触视角已在验收页开放。此段没有取样片，不计完整实验。

实际保留的持镊姿态已完成工作台接近和铜片边缘悬停，两段分别通过 24 和 23 项独立检查。夹取第 07、09 轮完成全部命令、涂层未接触，但未真正提起铜片，均判失败。离线接触诊断显示闭合过程中样片被推离浅夹持区；第 09 轮的 0.4 毫米腕部补偿未解决此问题。第 08 轮把物理步长从 200 微秒缩小到 50 微秒后，样片抬升 3.104 毫米但仍滑脱，镊尖相互穿透 20.89 微米，判失败。第 10 轮相对第 09 轮增加未涂覆边缘内的进入深度；第 11 轮进一步修正控制阶段参数交接：夹片反馈增益采用原成功组件的 0.0009，而非携物阶段缺省的 0.0003。模型中的涂层禁触、20 微米接触穿透和 4 N 指部负载限制保持不变。各次失败与候选均保留，不迁移旧组件资格。

此前工位候选 05 的新增吸笔与四片玻片通过 13 项静置支撑检查；三段既有动作的 12,003 个采样姿态未与新增物件产生接触候选，这不是连续路径或新器材取放验证。[场景验收页](../../viewer/cooling_lab_runtime_v1/apparatus.html)已提供实际渲染和厂家资料。与该候选对应的 **16 阶段、44 动作**定义已通过持物、支撑状态和场景对象名称检查；候选未替换正式场景，也未获用户验收。

候选 08 进展：原横放吸笔方案的 135 个整机姿态均有碰撞，已拒绝作为可用取笔布局。吸笔改在空闲台面以自制、可自由受力的实体停放座竖直停放；135 个姿态中 50 个通过静态无碰撞检查，其中 18 个的笔身中心位于声明的头部相机视锥内。这仍不等于相机识别成功、动态夹持或连续路径通过。新增六件物品通过 13 项独立重放支撑检查，最大穿透 10.29 微米；候选 08 重新检查三段既有动作的 12,003 个采样姿态，未产生新增器材接触。原样片、原仪器及机器人状态与参数保留，新增吸笔的初始停放位置有明确变更记录。

实际夹片第 12 轮仍失败：已形成上下双面接触，但提起时铜片倾斜并退出夹持区，最大中心抬升仅 2.698 毫米；第 13 轮加入 0.4 毫米闭合末段进给补偿后，仍在 18.70475 秒滑脱，最大抬升 2.615 毫米，判失败。第 14 轮的 CAD 面筛选错误发生在初始化阶段，错误记录保留，没有运行物理仿真。修正面筛选后，第 15 轮使用双侧观察推算的 1.712° 姿态修正，仍在 18.5209 秒滑脱，最大抬升 1.919 毫米。离线诊断发现上侧法向观察误差 5.01°，直接平均使夹持中面的对齐误差由 1.91° 增至 2.44°。第 16 轮引入与原 CAD 哈希一致的公开平面弯曲模型约束，用观察残差更小的一侧确定共同轴；不读取原生工具关节状态，不修改接触模型和限值。该轮提起原铜片 8.705 毫米，无外部支撑保持 3.838 秒，但在 24.6676 秒放回、开始松开时，上镊尖/铜片穿透达到 26.399 微米，超过 20 微米门槛，整轮仍判失败。24,668 个传感器控制包和 49 帧深度输入的控制器重放已通过，电机命令误差为零；这不是独立物理成功。所有接触与涂层限制不变，不能把新图或静态检查算作完整操作。

连续流程准备：新的纯传感器观察接口通过 7 项检查，原观察结果逐项一致，并拒绝包含工具/样片真值的原生模型。6 分 2.6 秒前段的实际终态重新生成原生 1280×720 图像后，原样片与两侧镊尖均被观察到；基于该终态的新工作站姿态路径通过 61 个状态检查。上述是接口、观察和静态规划证据，不计新的连续操作。

连续执行器已加入从腕部观察到整机工作姿态的在线规划交接。13 项软件交接检查通过，初始化自身状态误差为零；另有 7 项准备检查确认原实验室模型、初始状态及前段控制先验保持一致。新的 `measurement_pickup_work_stance_02` 从台面视觉取镊开始运行，物理、控制器、电机检查及录像流水线已排队；尚不计执行通过，也不包含取样片。

放回修正第 17 轮的实现：保持第 16 轮的初始状态、夹取目标和全部接触门槛，夹起后使用原生 RGB-D 观察铜片，先调平，再重新观察持物相对手腕的位置，规划落回原玻片上方 0.2 毫米后松镊。7 项软件预检查通过，尚不计物理放回成功。边缘深度一致性筛选仅保留 131 个原始点中的 122 个，不生成补点，原平面、圆周及可见弧门槛不变；修正离线评分中的网格轴误用后，该保存帧的法向误差为 0.206°，不代表硬件感知精度。在线悬停规划接口重建原路径，9 项等价检查通过，仍待实际连续执行。

第 17 轮结果：两次在线观察、调平和落回已执行，但第 30 秒开始撤镊时，铜片仍受上下镊尖各约 0.21 N 的夹持。样片被拖移，在 33.7691 秒与玻片接触穿透 24.831 微米，超过 20 微米门槛；最终位置偏差 3.101 毫米，整轮失败。33,770 个控制包和 67 帧相机的控制器重放一致。200 微秒步长的第 18 轮在 14.6546 秒因两镊尖互穿 21.021 微米失败，不采用较大步长进行此接触段。第 19 轮使用 50 微秒步长，改为指部负载回到原持镊水平、误差不超过 0.04 N 且保持 0.5 秒后再撤镊；最大等待至第 47 秒，尚待物理结果。

连续执行扩展已加入本次相机观察、工作接近、悬停和可选夹片阶段。7 项准备检查、8 项观察接口检查通过；前 2,000 个隔离控制包与原前段指令完全一致。固定躯干的静态预演能到工作姿态，但最终悬停仍有约 4.4 毫米位置残差，未通过；运行时必须在实际接近终态重新规划，不能把静态预测当作已执行路径。

新的 `measurement_pickup_sample_cycle_01` 已从原桌面取镊初态启动，将跨实验室移动、本次样片观察、工作姿态、在线接近、夹起调平和负载恢复后放回接入同一次执行。7 项准备检查确认原场景与初态一致；移动段保持 200 微秒原生步长，进入夹片段切换至 50 微秒，控制周期保持 1 毫秒且不重置状态。步长切换的 5,945 步原生重放通过，错开一步的对照被拒绝；新执行循环的前 10,000 步状态及已执行命令与旧前段完全一致。这些是接口及数值检查，新的完整取放执行仍待结果，也尚未包含翻面、换工具、样品安装、采集和收尾。

工作姿态连续运行 `measurement_pickup_work_stance_02` 已完成 **382.8 秒**，运行时未报错，官方电机限值检查通过；控制器和原生物理复核正在进行。其真实终态的工作接近路径通过 61 个状态检查。针对固定腰部时悬停残差约 4.4 毫米的问题，新增最多 0.05 弧度的腰部调整候选；静态路径实际最大调整 0.03594 弧度，工作前段路径完全一致，原碰撞、间隙和目标精度门槛不变。已启动从该真实终态初始化的短段诊断，记忆来自同一次源运行第 362.6 秒的实际图像；该诊断不计此前连续执行，也未替换正在运行的长链版本。

第 19 轮已完成 **54 秒** 原铜片夹起、在线调平、放回和撤镊，8 项运行时检查通过；抬升 8.705 毫米、无外部支撑保持 5.9385 秒、最终归位误差 0.267 毫米，最终支撑超过 1 秒，未触碰涂层。第 40.435 秒指部负载稳定恢复后开始撤镊，原先拖片失败未再发生。54,000 个控制包、107 帧相机以及两次观察计划和卸力事件已重放一致；独立物理复核正在进行，尚无新的已验收视频。

从新的 382.8 秒运行终态初始化的接近/悬停诊断已完成 **40 秒**，实际腕部目标误差 0.940 毫米、姿态误差 0.00415 弧度。实际工作接近改变了身体姿态，交接时固定腰部规划即能通过，因此前述腰部调整仅保留为静态备用候选，不计其动态成功。第 20 轮已从该新的真实悬停终态开始夹片；完整保留其所有位置和速度，但明确不转移此前资格，也不将这些分别初始化的诊断拼成连续长链。真正同次执行的 `measurement_pickup_sample_cycle_01` 仍在运行。

第 20 轮在 18.54335 秒提起时滑脱，最大抬升 1.991 毫米；两镊尖相互接触穿透 23.016 微米，超过原有 20 微米门槛，整轮失败。这说明第 19 轮成功尚不能直接迁移到新的实际持镊几何。已请求长链 01 在样片阶段之前保存记录并停止，用短段修复该交接；这不是证明长链本身已发生相同失败。382.8 秒工作姿态运行的隔离控制器重放也已通过。

成本检查发现，闲置金参考件与保护杯产生 128 个接触。仅允许这两件物品由原生接触机制休眠/唤醒的 2 秒、40,000 步对照，将稳定接触总数从 154 降至 22，原生重放耗时从 48.37 秒降至 31.86 秒；机器人、镊子和原样片状态误差为零，其他状态差异仅在浮点尾数。几何、质量、摩擦、接触规则和休眠阈值保持不变，没有脚本唤醒或移除碰撞。候选开关已接入执行器，现有运行未更改；该短段结果不计整条任务速度或参考件操作通过。单独允许闲置按键休眠未得到加速，其对照结果也保留。

下一步依次是：通过实际取镊后的铜片夹取；完成翻面、工具交接与跨工位搬运；接通样品装卸、SAMPLE/ENTER、收尾；将这些动作整合到无重置执行器；跑完两次完整流程并冻结录像与重放包。后续检查以对应运行报告为准，不以执行脚本结束或视频长度代替验收。

### 更早的执行记录

2026-11-08：**162.644 秒持镊跨实验室路线通过 20 项独立原生检查**，包含退出 FTIR 工位、转向、沿通道移动和材料区粗略停靠，[162.667秒全身录像](../../simulation/g1_cooling_demo/analysis/measurement_groot_full_corridor_video_01/overview.mp4)已发布。初态已持镊，末端位置误差 98.85 毫米，尚不计精确操作到位。真实桌面视觉拾取接入同一路线的第01轮在首次停靠超时，原因是行走/站立控制在方向阈值附近反复切换；修正停车方向目标与切换滞回后，9.908秒短段通过20项独立检查，第02轮正在执行取镊、长路线和相机到位。24.806 秒短路线录像已发布。

头部深度图与公开场景地图匹配，将保留帧的平面定位误差由 64.07 毫米降至 0.0063 毫米；这只是保留帧检查。定位已接入控制器，等待新相机帧时保留站立与持物指令，再以短步到达公开工作姿态，9 项交接软件检查通过。[实际到位试验](../../simulation/g1_cooling_demo/analysis/measurement_materials_arrival_delivery_01/pipeline.json)已完成95.28秒运行，双脚中心误差6.568毫米，20项独立复核通过，[完整录像](../../simulation/g1_cooling_demo/analysis/measurement_materials_arrival_video_01/overview.mp4)已发布。该段从此前保留的持镊终态初始化，不计此前拾取和长路线连续性。

样片撤镊失败的原因是过早停止张开，同时横向撤退拖动样片。持续张开、原地释放后的 10.49995 秒后段诊断通过，最终位置误差 0.166 毫米；[第04轮](../../simulation/g1_cooling_demo/analysis/measurement_coupon_flip_g1_delivery_04/pipeline.json)已从原始台面样片完成完整58秒流程，最终位置误差0.157毫米，21项独立检查通过，[58秒录像](../../simulation/g1_cooling_demo/analysis/measurement_coupon_flip_g1_video_04/overview.mp4)已发布。[第05轮](../../simulation/g1_cooling_demo/analysis/measurement_coupon_flip_g1_delivery_05/pipeline.json)和第06轮用编码器/IMU估计身体状态时均发生涂层接触，失败记录保留；第07轮相机地图修正后出现腕部与掌部自接触，第08轮加入自身几何分离约束并继续验证，不改变接触边界；不能把原真值平衡版本视作自主感知成功。以上均是已持镊、两片支撑玻璃预置的部件实验。

吸笔第12轮完成抬片、放回、释放与撤出，最终位置误差0.549毫米、姿态误差0.004215弧度，但稳定支撑计数失败，保留失败记录。诊断确认样片休眠后静态支撑接触不再计算。[第13轮](../../simulation/g1_cooling_demo/analysis/measurement_vacuum_pen_suction_g1_job_13/status.json)仅把正在操作的样片设置为保持动力学计算；外观、质量、摩擦、接触响应与验收条件不变，闲置设备仍可休眠。第13轮28秒运行及27项独立检查通过，[录像](../../simulation/g1_cooling_demo/analysis/measurement_vacuum_pen_suction_g1_video_13/overview.mp4)已发布；第14轮传感器平衡在17.1164秒运行过程中发生非预期接触越界。第15轮采用官方足部几何和头部深度地图定位，仍在16.8963秒运行过程中发生吸笔后环与食指近节接触越界，未通过；失败记录和验收条件保留。外部吸力模型仍为未标定候选，不模拟内部泵，也不计原始样片运输成功。

本轮更新：从桌面视觉取镊到持物姿态、再切换官方 GR00T 的第 05 轮完成 116.031 秒，**31 项独立物理检查、控制器重放、官方电机限值检查全部通过**；GR00T 携物段移动 0.675 米，连续录像已生成。355.699 秒背景流程的 27 项独立检查及录像已完成；622.486 秒返回、开盖、回收参考件的 [32 项独立复核](../../simulation/g1_cooling_demo/analysis/measurement_reference_background_return_replay_07/review.json)全部通过，[622.486 秒录像](../../simulation/g1_cooling_demo/analysis/measurement_reference_background_return_video_07/overview.mp4)已发布。D03 在这一范围关闭；前段原生电机重放不计新的自主执行，白色样片和完整 demo 未通过。

裸样片背面吸取和禁用吸力对照已通过部件检查；Ideal-tek UVO 草稿的 Dex3 夹持、抬升、放回、释放通过 15 项手部夹具独立检查。双手按钮接近、按压路径已转成自由 G1 的实际电机操作：第 04 轮完成 9.5 秒持笔、按下、松开和退出，23 项独立检查通过，录像已发布；最大按钮位移 1.824 毫米、按压力 0.291 N。该段尚未吸起样片。完整自由 G1 的第 07 轮在原实验室完成 10 秒取笔、抬升、悬空保持、重新对准支架、放回和松手，19 项独立检查通过，录像已发布。该部件从手已接近笔的初态执行，使用自身根部位置真值辅助平衡；不计视觉接近、按钮或样片任务成功。早期返回支架的碰撞和接触力失败记录均保留。所有候选保留原始证据，未改变选定 demo 的样片初态，也不计完整实验成功。

C01 已关闭为“原始裸样片夹取、翻面和支撑放置方法可行”：见[操作方法与推断依据](../../tasks/directional_cooling_demo_v1/rim_flip_transfer_method.json)。这不包含预置玻璃的机器人摆放、后续再次取样、跨工位运输或场景验收。

当时清单 **13/30 项完成，17 项未闭合；完整 demo 0/2，整篇论文 0/11**。下方详细历史记录保留各轮结果，不能将其中过去的“正在运行”理解为当前状态。

- C04 已完成当前预连接场景下的一次连续参考件操作：[123.738 秒开盖、保护杯取出、安装、取回、保护杯放回](../../simulation/g1_cooling_demo/analysis/measurement_cover_reference_sequence_03/review.json)，[18 项独立原生复验](../../simulation/g1_cooling_demo/analysis/measurement_cover_reference_replay_01/review.json)通过。该流程未包含关盖后的背景采集；D03 已由最新 622.486 秒连续记录和 32 项独立检查补齐采集后重新开盖、取件。
- [预持镊后退](../../simulation/g1_cooling_demo/analysis/measurement_payload_retreat_01/review.json)完成四步和 0.123 米位移，33.280 秒三指持续接触，[17 项独立检查](../../simulation/g1_cooling_demo/analysis/measurement_payload_retreat_replay_01/review.json)通过。此组件从已记录持镊状态初始化，不计取工具或之前的连续性；携物转身、长距离运输、暂存和重抓仍待完成。
- 连续行走与按键[第 03 轮](../../simulation/g1_cooling_demo/analysis/measurement_station_key_sequence_03/review.json)从初态完成 236.121 秒、22 步、BACKGROUND 与 ENTER 实际操作，[24 项独立检查](../../simulation/g1_cooling_demo/analysis/measurement_station_key_sequence_replay_03/review.json)通过，[连续录像](../../simulation/g1_cooling_demo/analysis/measurement_station_key_sequence_video_03/overview.mp4)已生成。此诊断没有参考件准备条件，设备拒绝采集请求，不计背景采集。
- 背景长链第 03 轮以退出码 143 中断，最后记录为 214.006 秒，SIGTERM 来源未确定；保留[中断记录](../../simulation/g1_cooling_demo/analysis/measurement_reference_background_sequence_03/interruption.json)，不计物理成功或失败。第 04 轮记录揭示大盖关闭后滑窗仍开启，已主动中止并保留轨迹片段。原摩擦上限 0.8 N 大于重力沿滑轨分量，默认柔性约束仍使窗口缓慢滑动；保持摩擦上限、质量和行程不变的数值响应候选通过 600 秒被动保持。第 05 轮从原始初态重跑，并在离开工位前检查大盖和滑窗都关闭。返回路线第 06 轮完成 179.60 秒、24 步，[20 项独立检查](../../simulation/g1_cooling_demo/analysis/measurement_station_return_replay_06/review.json)通过，[连续录像](../../simulation/g1_cooling_demo/analysis/measurement_station_return_video_06/overview.mp4)已发布。
- 携物转向第 06 轮连续运行 115.09 秒，三指持续夹持，最大工具相对手腕漂移 0.415 毫米，[19 项独立重放检查](../../simulation/g1_cooling_demo/analysis/measurement_payload_turn_replay_06/review.json)通过，录像已发布。这是已持工具初态及摩擦求解比 100 的数值候选，不计工具拾取或原场景资格。从台面视觉拾取开始的连续运行也已通过 29 项原生物理检查、控制器重放及官方电机限值检查，见下文。
- 原样片抓法和一种换握假设的[测量口接近筛查](../../simulation/g1_cooling_demo/analysis/measurement_specimen_port_access_01/review.json)尚未找到通过路径。涂层朝向转换时，手、镊子和仓壁的相对位置需要重新规划；换握仅为候选，不计为已执行操作。安装和卸载必须继续进行实际接触验证。

从台面视觉拾取开始的连续携物第 02 轮完成 210.531 秒，[29 项原生物理检查](../../simulation/g1_cooling_demo/analysis/measurement_pickup_transport_02/physical_review.json)、控制器重放和官方电机限值检查全部通过。位置、速度、传感器、RGB 和深度记录重现误差均为零；携物路线中工具相对手腕最大漂移 0.638 毫米，终点双脚中心偏差 0.343 毫米。[210.542 秒连续录像](../../simulation/g1_cooling_demo/analysis/measurement_pickup_transport_presentation_03/overview.mp4)已生成并核对哈希与时长；新机位能看清全身和双脚，使用原始已验证轨迹，无插值、重置或字幕覆盖。官方 GR00T 的另一次已持镊测试在 12 秒内后退 0.563 米，[17 项独立检查](../../simulation/g1_cooling_demo/analysis/measurement_groot_neutral_payload_replay_02/review.json)通过；这不计真实拾取。新交接控制器对 12,000 个传感器包逐一重现原电机命令，实际“拾取→持物姿态→GR00T 行走”完成 116.031 秒运行，但独立电机检查发现右手食指在 105.639 秒达到 13.187 rad/s，超过官方 12 rad/s 上限，因此不能算通过。控制器重放通过，但物理复核发现手与托盘接触、随后丢失夹持；该分支明确判失败，不发布为成功演示。

针对 GR00T 交接超速，用原生记录的持物状态单独复现了 1.607 秒处的食指超速。将交接延长到 4 秒仍出现拇指超速，候选未采用；独立手指调节的三个阻尼候选也未消除超速。短诊断显式预置持物状态，不记前段取工具或完整流程成功。新的完整运行在每个原生物理步检查官方关节速度；一次无插件场景的初始化错误在执行前被修复，准备检查已通过，未计作物理试验。

第 05 轮背景长链已从原始初态完成 **355.699 秒**：开盖、安装金参考、大盖及滑窗保持关闭、走到面板并实际触发 BACKGROUND/ENTER，16 项运行检查通过，模拟背景流程完成。原生独立复核正在进行；复核后在同一 `MjData` 上继续返回、开盖和回收，前段电机重放不计新的自主控制。完整 demo 成功次数仍为 0。

屈膝交接的短诊断消除了手指超速和接触越界，但 35 毫米 COM 下调候选的总身体下降为 55.109 毫米，超过短组件原 50 毫米限值，因此仅 15/16 项通过，不放宽条件或转移资格。第 03 轮在 96.031 秒的抓取／携物交接处遇到新增参数字段未保存的实现异常，尚未进入 GR00T；运行证据保留，冗余整段复核已停止。修复后用同一记录的自身机器人状态复现旧异常，并验证默认和 −20 毫米 COM 两种参数的实际携物控制器初始化／首个力矩计算通过；该检查前段是桩函数，不计物理执行。第 04 轮已从原始场景重新开始，使用 −20 毫米携物 COM 目标、原 2 秒交接和新增外部接触停止检查；完整拾取分支原有验收条件不变。后续运行新增原生逐步外部接触停止检查，在 43 个已通过轨迹状态上不误停，在 3 个旧手／托盘碰撞状态上正确停止；不向机器人控制器提供接触真值，独立评估仍保留。

滑窗状态的[原始轨迹审计](../../simulation/g1_cooling_demo/analysis/measurement_slider_state_audit_01/review.json)表明，历史 106 秒大盖关闭子流程不能充当“样品仓已关闭”的采集前提；D02 尚未完成。500 微秒积分的参考件安装候选在 72.46 秒因指部负载 6.626 N 超过原 4 N 上限失败，已保留记录，未采用。

返回后的再次开盖准备路径已完成 [209 状态几何预检查](../../simulation/g1_cooling_demo/analysis/measurement_return_reopening_screen_01/review.json)，保留 3 毫米外部间隙。这是组合两个记录状态的离线假设，实际返回后仍需重新规划和执行，不计连续操作。返回及取回执行器新增分阶段轨迹保存，并在返回阶段即时检查滑窗关闭；记录不作为恢复执行的起点。GR00T 持物航点控制已实现转向、后退、侧移、到位停稳及超时失败处理，7 项状态机检查通过；已持物的实际路线诊断在第一航点超时；虽然未超过接触与夹持边界，位置和朝向未到位，仍判失败。

localhost 页面增加直接读取运行文件的状态区，记录会自动刷新；刷新时间不代表进程存活或成功。准备状态、采集回执和完整实验资格仍由对应运行证据决定。

## 当前交付边界

首条连续演示沿用已确定的一次白色见证样片 FTIR 测量：在既有完整实验室内，宇树 G1 29DoF + 官方 Dex3 双手取工具、到材料工位取样、携物返回、使用金参考件采集背景、换入样片、触发采集、取回样片、保护参考件、归还工具和关闭设备。Cary 旁工作台用于备料，不计作 Cary 测量。动作顺序可以为可达性调整，但必须保留参考/样品顺序、前置条件和对象身份。

起点为已制备样片及已安装的仪器附件；其来源、连线和软件准备状态必须明示并检查，不计作机器人已完成的制样或装机。第一条演示不替代整篇论文全部 11 分支。完整 benchmark 的技能 19/20、分支 9/10、完整 campaign 连续 3 次目标继续保留；单条演示和单次技能通过不获得这些资格。

早期 `pilot_contract.json` 和旧演示 JSON 保留各自历史配置；本清单及机器可读记录描述当前重建工作，不把旧 Inspire 手部动作计为当前 Dex3 的成功。用户此前已授权场景与操作同步开发；场景验收仍待用户对具体版本确认。

首条 demo 需要 **两次从独立初始状态开始的完整成功运行**。当前为 0 次；旧视频、几何查询和单技能成功不计入这两次。

## 当前实现证据

已生成 [12 阶段、34 节点的操作规范](../../tasks/directional_cooling_demo_v1/measurement_contract.json)，包含来源定位、推断声明、对象及支撑 ID、每步所需状态和应被观察到的结果。[规范一致性检查](../../simulation/g1_cooling_demo/analysis/measurement_contract_check_06/review.json)通过并冻结对应规范；这完成 A02/A03 的定义工作，不代表实际对象追踪或操作执行已完成。

设备过程接口和独立操作评估通过 [18 项测试](../../simulation/g1_cooling_demo/analysis/ftir_process_tests_03/review.json)。仪器界面只接收电源、软件、配置及物理按键状态；样片身份、安装、仓盖和附件选择由独立评估核查，不冒充仪器自带的材料识别或仓盖传感器。新增[原生接触安装判定](../../simulation/g1_cooling_demo/analysis/ftir_mount_audit_05/review.json)，核查方向、位置、支撑、撤手和连续稳定时间；能够区分金参考已安装、仍在保护杯内、悬空及观察中断。[样片安装五个正反例](../../simulation/g1_cooling_demo/analysis/specimen_mount_02/review.json)已通过：中心及偏置放置被识别，偏离位置和翻面被拒绝；休眠物件的支撑力在独立评估数据中重新求解，确认不会改动实际场景。接口 A05 已按页首最新记录完成验收核对；完整执行器的样片装卸和采集接入仍由 D04、D05、E04 验收。平面样片的测量口外缘支撑与工具夹持分开规定：夹持只能接触裸铜；测量区域内不能承载接触；外围涂层接触支撑已通过被动组件检查，仍未执行机器人安装。

早期基础开发场景为[场景 09](../../simulation/g1_cooling_demo/analysis/measurement_scene_09/binding.json)，继续使用原完整房间、G1 / Dex3、普通载玻片和保护杯内的金参考初态。[独立几何检查](../../simulation/g1_cooling_demo/analysis/external_support_geometry_02/review.json)确认 6,659 个可见几何保持一致，机器人参数、测量口、金表面凹陷及保护杯空腔保留。外部碰撞近似的孔径误差和保护杯接触参数单独记录，不声称厂家标定。[六个新支撑测试](../../simulation/g1_cooling_demo/analysis/reference_seats_native_04/review.json)和[整机场景站立／五物件支撑检查](../../simulation/g1_cooling_demo/analysis/measurement_standing_07/review.json)均通过；站立仍使用机器人自身根部位姿，不能视为隔离控制器或任务执行通过。B03 的外部碰撞模型实现完成，初始接线、软件准备和用户场景验收仍未完成。

[相同初态的碰撞成本对照](../../simulation/g1_cooling_demo/analysis/measurement_collision_cost_03/review.json)：中位查询耗时从 45.10 毫秒降至 1.48 毫秒，约 30.5 倍；未关闭外部碰撞。这只是碰撞查询的测量，不代表整条任务的运行速度。场景 05 的保护杯支撑、场景 07 的分块接触力、场景 08 的偏置光学区域接触失败均保留；场景 08 的填平凹陷碰撞包络没有被采用。旧开环站立失败保留在[独立复核](../../simulation/g1_cooling_demo/analysis/measurement_initial_support_postcheck_01/review.json)。

样片组件第 30 轮使用选定场景 09 的原始 21.6 毫米涂层，取放及 17 项独立重放检查通过：抬升 9.71 毫米、悬空持有 1.5 秒、归位偏移 0.214 毫米，最大穿透 14.3 微米，未碰涂层。组件显式使用外部支撑手腕，不等于 G1 整机成功。整机第 02 轮抬升 2.2 毫米后滑落；第 04 轮在闭合时碰到涂层而停止。整机第 05 轮完成抬升与悬空保持，但放回时样片尚未完全着地，撤镊阶段碰撞越界；第 06 轮把接触支撑安排在张开镊子之前，已完成 25.5 秒取放诊断：抬升 10.25 毫米、悬空持有 1.5 秒、归位偏移 0.267 毫米、最大样片穿透 12.61 微米，未碰涂层。[独立重放](../../simulation/g1_cooling_demo/analysis/measurement_specimen_whole_g1_replay_01/review.json)通过 19 项检查，510,000 个原生步、25,500 个保存状态的位置和速度完全重现。该诊断起点预置持镊，使用机器人自身根部位姿与预录手指目标，不计作视觉再抓取或连续实验。C03 保持进行中，早期失败记录保留。

[仓盖开启第 15 轮](../../simulation/g1_cooling_demo/analysis/measurement_cover_push_dynamic_15/review.json)首次通过：17 秒内由 G1 双指接近、抬盖、撤手，盖最终保持约 61°；合计指部负载最大 2.11 N，预定操作面最大穿透 77.9 微米，无其他机器人碰撞越界。[独立重放](../../simulation/g1_cooling_demo/analysis/measurement_cover_push_replay_01/review.json)通过 15 项检查，34,000 个原生步和 17,000 个保存状态完全重现。该候选把未标定的旧铰链阻力 0.65 Nm 改为明确声明的 0.3 Nm 被动操作近似，仍超过盖重力矩并能停留；这不是厂家动力学标定。场景 09 原文件未改写。[关盖第 02 轮](../../simulation/g1_cooling_demo/analysis/measurement_cover_close_dynamic_02/review.json)及 15 项独立重放通过，17 秒内从上方按压把手、关盖并撤手，最大负载 1.73 N。

[连续开关盖第 02 轮](../../simulation/g1_cooling_demo/analysis/measurement_cover_sequence_02/review.json)完成 44.851 秒开盖、撤手、换姿态、重新接触、关盖与撤离，三个阶段均实时使用机器人自身状态计算电机指令，阶段切换不重置场景。其全部场景和轨迹字节与第 01 轮相同，[独立证据绑定](../../simulation/g1_cooling_demo/analysis/measurement_cover_sequence_replay_02/review.json)因此复用第 01 轮 89,702 步、18 项检查的物理重放；没有把证据绑定冒充另一轮重放。自身根部位姿仍为显式输入，尚未接入视觉观察或完整测量执行器。D01 的操作子流程已跑通；整条测量与重复验收没有增加通过次数。

金参考件已有一个三指几何抓法和 12 条整机接近路径，均避开光学面和保护杯。首次实际夹取抬升 12.79 毫米并保持 2 秒，但下降时手指穿透 0.252 毫米，超过 0.250 毫米上限，记录仍判失败。后续接触参数和控制试验保留独立版本。第 09 轮已完成 23 秒整机抓取、抬升 15.03 毫米、悬空保持 2 秒、保护杯支撑、松手与撤离：最大指部负载 2.59 N，接触穿透 3.22 微米，归位偏移 0.821 毫米，未触碰光学面；[独立原生重放](../../simulation/g1_cooling_demo/analysis/measurement_reference_grasp_replay_02/review.json)已通过 20 项检查，230,000 个原生步、23,000 个保存状态的位置和速度完全重现。第 08 轮启用目标物体休眠，导致末段支撑未被执行器记录，原失败保留；第 09 轮使正在使用的参考件与保护杯保持原生接触求解。0.5 和 0.25 毫秒步长的新试验均在放回时超过 4 N，未采用。两指抓法第 13 轮完成取放：抬升 14.85 毫米、归位偏移 0.426 毫米、最大指部负载 2.31 N；接触模型明确启用了原模型的有限接触面扭转摩擦近似。对应的杯口到测量口路径通过 173 个全身几何状态检查，实际安装执行正在运行；取放和几何路径不计作安装成功。场景 10 的前沿备料候选与原仪器底盘相交，已拒绝，场景 09 仍为选定版本。

两指取放的 [20 项独立重放](../../simulation/g1_cooling_demo/analysis/measurement_reference_grasp_replay_03/review.json)已通过。安装第 03/04 轮修正重心跟踪后到达测量口，但撤手碰到探测器外壳。第 05 轮把撤手与最后一段松指重叠，已完成搬运、支撑落座及无碰撞撤手；中心偏差 0.900 毫米仍超过 0.5 毫米要求，保留失败，不计安装成功。另一种三指抓法第 06 轮到达 0.384 毫米中心偏差，但松手与抬手重叠时指部负载 5.648 N 超过 4 N 上限；第 07 轮缩小步长仍出现 4.149 N 力峰值。第 08 轮先松手再抬手，安装判定通过 200 个连续观察点：中心偏差 0.430 毫米、面间距 50 微米、支撑 0.923 N，参考件稳定且无手接触。但取回接近到 44.431 秒时，中指近端与样品仓侧壁穿透 20.13 微米，超过 20 微米上限；整段仍失败，未取得安装/移除资格。正在修正取回路径，全部接触、负载与安装门槛保持不变。

按键路径使用保留凹轮廓的 18 块外壳碰撞模型；原 6,659 个可见几何不变。头部深度图的遮挡曾使规划漏掉一块外壳，现通过观察到的四个键帽注册不含世界位姿的外壳先验。控制器仍只接收原生图像、编码器及 IMU。指端形变补偿已同时作用于逆运动学和手腕控制目标；默认手指与小键帽的接触参数混合过软，现为四个原有键帽与指尖显式保留键帽已有的求解参数，几何、质量、弹簧、摩擦和验收阈值不变。[模型差异检查](../../simulation/g1_cooling_demo/analysis/measurement_key_contact_revision_02/review.json)通过；这些接触参数仍是未标定近似。

[SAMPLE 第 15 轮](../../simulation/g1_cooling_demo/runs/measurement_ftir_sample_key_15/physical_press_review.json)已完成 **36.79 秒**接近、按下、保持、撤手及返回，15 项独立物理重放检查通过：实际最大键程 0.287 毫米，有效接触保持 1.0135 秒，键帽回弹，无其他按键触发或碰撞越界。[隔离控制器重放](../../simulation/g1_cooling_demo/runs/measurement_ftir_sample_key_15/controller_replay.json)的 36,791 个控制包及 368 帧图像完全一致，43 个电机速度/力矩检查通过。[干净录像](../../simulation/g1_cooling_demo/runs/measurement_ftir_sample_key_15/press.mp4)直接来自同次轨迹。BACKGROUND 第 02 轮完成 42.18 秒操作，ENTER 第 03 轮完成 26.06 秒操作；两者均通过 15 项独立物理检查、隔离控制器重放与 43 个电机限值检查。ENTER 使用腰部与右臂共同规划，对非接触手指增加外壳避让距离。[三个按键的证据汇总](../../simulation/g1_cooling_demo/analysis/measurement_keys_01/review.json)绑定相同物理模型与各自轨迹。这是三次独立启动的操作；随后完成的同次 BACKGROUND→ENTER 交接见下文。准备状态和完整采集链尚未接通，D05 保持进行中。

[连续 BACKGROUND→ENTER 第 01 轮](../../simulation/g1_cooling_demo/analysis/measurement_key_sequence_01/review.json)完成 57.15 秒无重置操作，16 项独立物理检查、57,151 个隔离控制响应、572 帧原生图像与 43 个电机限值检查通过。[连续录像](../../simulation/g1_cooling_demo/runs/measurement_ftir_background_enter_sequence_01/press.mp4)来自同一条轨迹。按键触发顺序使用已有的 50 微米回弹门槛解除锁存：仅跌回触发位移以下不会产生第二次触发。最初将连续接触区间当作多次按键的失败判定原样保留；修正后的审计重新完成原生物理和传感器重放，未更改物理轨迹或阈值。仪器准备与实际采集仍未完成。

参考件控制已抽成可接入连续执行器的 [ReferenceController](../../simulation/g1_cooling_demo/reference_controller.py)。原两指取放记录的 [23,000 次控制输出对照](../../simulation/g1_cooling_demo/analysis/measurement_reference_controller_check_02/review.json)误差为零；这一证据只确认原取放控制的重构一致性，不代表新的搬运、重心跟随或完整实验成功。共同站位 [5.93, -5.25] 米的开盖、三指杯内取物、173 状态搬运路径和 33 状态松手撤离路径已通过几何检查。第 09 轮使用新的末节张手姿态，在松手时出现 4.274 N 负载越界，失败保留；第 10 轮在共同站位先卸去夹持力，再张开手指。合并模型把工具、样片、参考件与按键的外部接触配置同时固定，并移除五个未被几何引用的旧 SDF 插件声明；外观、质量和机器人参数保持一致。合并模型初始支撑首轮发现载玻片与台面下陷 31 微米，超过 20 微米门槛；新候选显式保留载玻片已有的接触求解参数；[第二次整机场景检查](../../simulation/g1_cooling_demo/analysis/measurement_operating_start_02/review.json)中 G1 站立与五个物件的初始支撑全部通过。旧单动作资格不自动转移到合并模型。

[闲置物体原生休眠对照](../../simulation/g1_cooling_demo/analysis/measurement_idle_object_sleep_01/review.json)保持几何、质量、摩擦、接触和电机不变；与原始三秒记录的最大位置差为 4.17e-9、最大速度差为 5.99e-7。[参考件/保护杯接触唤醒](../../simulation/g1_cooling_demo/analysis/measurement_reference_wake_02/review.json)检查通过：被动诊断球接触前休眠、接触时自动唤醒，无脚本唤醒或外部力。它只减少闲置计算，不给予机器人操作资格。

新版整机工具运行 `measurement_tool_stroke_01` 在开合时丢失握持，失败记录保留。核查发现迁移时遗漏了原通过版本的 elliptic / impratio=10 求解配置。`run_measurement_tool.py` 现从冻结的通过记录读取控制和求解参数；[第二次运行的独立汇总](../../simulation/g1_cooling_demo/analysis/measurement_tool_component_01/review.json)已通过：94.285 秒连续视觉取镊、悬空开合、放回、松手及撤离，18 项物理检查、12 项开合检查、隔离控制器与官方电机限值检查均通过；94,286 个传感/控制包及 19 帧相机回放一致。由新执行证据关闭 C02，当时 30 项中 7 项完成、23 项未闭合。该动作没有处理样片，也不计作完整实验成功。

[新录像](../../simulation/g1_cooling_demo/runs/measurement_tool_stroke_02/overview.mp4)与[接触近景](../../simulation/g1_cooling_demo/runs/measurement_tool_stroke_02/contact.mp4)来自同一条真实记录轨迹。连续开关盖已有新的独立检查与录像；完整测量实验仍在推进。

## 模型规则

- 视觉、外部碰撞、操作状态分别建模。来源模型、比例、材质、场景布局保持可追溯。
- 外壳保留障碍作用；开盖、滑窗、按键、样品支撑/安装面及本任务使用的连接口保留必要接触几何。不得用整体包围盒封死开口。
- 仪器内部相互碰撞可由受限关节和操作状态替代；不会关闭机器人、工具、样品、线缆与仪器外表面的碰撞。
- 需要操作的盖、滑窗和按钮保留可接触运动；设备自动过程只改变明确的准备/忙碌/完成/失败状态，不隐藏人工步骤，不生成伪造科学结果。
- 装饰、内部零件和紧固件不逐个建立动力学；普通托架、工具及推断尺寸均记录来源/推断。停止将螺丝级凸分解作为样品操作的前置工作。
- 任何碰撞模型更改都生成新版本；旧模型上的成功不自动转移。接触精度按抓取、支撑、插入等具体用途预先规定，不为通过一次失败而临时修改阈值。

## 六组、三十项工作

“完成”必须满足右列条件；已有片段仅作复用依据。任务数量是交付管理划分，不是工作量百分比。

| ID | 任务 | 完成条件 |
|---|---|---|
| A01 | 固定当前交付范围和配置 | 单条测量、11 分支后续目标、G1/Dex3、开发授权与待验收事项写入同一当前记录 |
| A02 | 逐步绑定论文与仪器使用依据 | 每个操作可追到论文/补充材料/手册；推断步骤单独标注，缺失步骤有明确重建方案 |
| A03 | 定义对象身份与状态 | 样片、金参考、保护盖、工具及支撑位置有稳定 ID；持有者、支撑者、安装状态和前后条件明确 |
| A04 | 检查实际初始条件 | 样片制备来源、附件安装、必要线缆、OMNIC 和仪器配置有检查记录；不把预置条件当作已执行动作 |
| A05 | 实现设备过程状态接口 | BACKGROUND/SAMPLE/ENTER 顺序和盖/样品条件由独立评估核查；界面不使用隐藏物料真值，自动过程无伪造光谱 |
| B01 | 列出碰撞用途和成本 | 区分静态外壳、外部操作面、内部机构、纯视觉；逐设备记录现有碰撞数量 |
| B02 | 移除仪器内部无关碰撞计算 | 实现独立候选版本；外部碰撞规则、外观、关节和机器人保持一致并有检查证据 |
| B03 | 简化外部碰撞几何 | 合并不影响操作的细节；保留按键井、盖/滑窗通道、样品开口和连接口；几何误差与适用范围明确 |
| B04 | 检查机器人工作空间 | 全身、双手、携物及开盖状态均可到达；跨工位路线和应急停放点可用 |
| B05 | 提交可验收的资产场景版本 | localhost 可看真实参考、模型、布局和操作空间；保存用户对具体版本的验收结果 |
| C01 | 确定样品可操作的摆放和取放方式 | 工具能插入、夹持、放下和退出；不夹持涂层功能面；普通支撑来源与推断明确 |
| C02 | 复用并适配工具抓握/开合/归还 | 在选定新模型上运行，靠真实接触持有工具，松手后有稳定支撑 |
| C03 | 完成白色样片取放 | 从实际备料状态取起、运输姿态持有、放至支撑及再次取起；无瞬移或隐形绑定 |
| C04 | 完成金参考和保护盖操作 | 取出、安装、移除、保护和放回全过程可操作；参考面不被误触 |
| C05 | 完成携物保持与工位暂存 | 起步/转向/停止/放置时对象不丢失，暂存后能重新识别和取起 |
| D01 | 完成 Dex3 开关样品盖 | 当前手部从接近、接触到开关盖和撤离完整执行，保留可用开口 |
| D02 | 完成实际需要的滑窗操作 | 按访问方式执行滑窗开闭；不需要滑窗的路径也明确状态和依据，不重复做无意义动作 |
| D03 | 完成参考件安装与移除 | 正确朝向、支撑与安装位置可确认；能够关闭样品仓并完成随后取出 |
| D04 | 完成样片安装与卸载 | 样片身份、朝向、支撑和姿态连续；测量后能取回到指定清洁支撑 |
| D05 | 完成按键与采集触发 | 正确触发 BACKGROUND、SAMPLE、ENTER；成功来自实际操作和设备状态响应 |
| E01 | 实现单次连续任务执行器 | 动作共用一个运行状态；前一步真实终态作为下一步起点；保留可观察的完成/失败条件 |
| E02 | 接入跨工位移动和到位 | 从工具区到材料区再到 FTIR，使用机器人观察定位；到位后操作可达 |
| E03 | 接通动作交接与对象追踪 | 行走、操作、暂存、再抓取之间不重置场景、样品或机器人，不拼接独立成功片段 |
| E04 | 跑完一次背景与样品测量 | 准备→金参考背景→样片替换→样品采集→卸载的顺序在同一次运行中成立 |
| E05 | 完成收尾与失败处理 | 样片归位、参考件受保护、工具归还、仓盖关闭；失败可安全停下并保留真实记录 |
| F01 | 独立检查整条运行 | 检查外部穿透、抓取、支撑、对象连续性、关节限制及动作顺序；模型适用范围不冒充实机证据 |
| F02 | 冻结可复现运行包 | 源码/模型/配置哈希、启动命令、传感器与状态轨迹齐全；重放与新运行证据分开 |
| F03 | 生成干净的连续视频 | 既有完整实验室中展示移动、关键接触和收尾；镜头切换不掩盖失败或状态重置 |
| F04 | 完成 localhost 验收入口 | 视频、场景、步骤状态、模型依据、实际通过/未通过项目可直接查看 |
| F05 | 同步代码和交付记录 | 更新已授权 GitHub 工作分支/PR，记录未完成范围；之后据真实结果更新 manuscript |

## 依赖与推进顺序

`A01–A04 → B01/B02/B03 + C01 → C02–C05、D01–D05 → E01–E05 → F01–F05`。
已完成的设备过程接口 A05 随 D05 接入完整操作链；B04 随实际工具/样品方案检查；B05 在有具体场景版本时请求验收，不阻断已授权的开发。

首先消除仪器内部无关计算并验证外部接触仍有效，随后解决样品的可操作取放。已有按键/抓工具动作只按新模型的必要变化复验。优先接通真实终态之间的流程；只有出现新失败或模型变化才扩大局部试验。

## 后续整篇论文 benchmark 工作

以下每个分支还须补齐实际人工操作、连续运行和原定重复验收；未因完成首条 FTIR 演示而计为通过：

1. BUILD_PAIR：白/黑装置的备料、制备、涂覆前后装卸、薄膜和反射器装配。
2. CALIBRATE：温度传感器安装、校准连接、操作和拆卸。
3. OPT_HEMISPHERICAL：各规定材料和参考件的完整光学测量操作。
4. OPT_ANGULAR：样片安装、角度/偏振切换与参考测量操作。
5. ENVIRONMENT：环境传感设备布置、连接和启动。
6. TRACKED_STAGNATION：成对装置布置、温度连接、盖板操作和跟踪调整。
7. PID_POWER：加热器、测温和供电连接、设定与安全关闭。
8. FIXED_LDPE：固定配置、薄膜/遮罩切换、检查与恢复。
9. MAP_CLEAR_DAY：晴天日间规定位置的布置、调整和回收。
10. MAP_CLEAR_NIGHT：夜间对应布置、调整和回收。
11. MAP_HAZY_NOON：雾霾正午对应布置、调整和回收。

完整 benchmark 还需共享备料、跨分支配置恢复、扰动登记、全部失败记录和原定重复成功率证据。稿件中的方法图和结果表随实际交付更新；不报告不存在的实验成功率或科学结果。

共同站位上的[开盖执行](../../simulation/g1_cooling_demo/analysis/measurement_common_station_cover_dynamic_01/review.json)完成 17 秒操作，独立重放尚待完成。[开盖到参考件接近的交接路径](../../simulation/g1_cooling_demo/analysis/measurement_cover_reference_handoff_02/review.json)通过 133 个几何状态，后续连续执行在同一次初始化的场景中实时控制三个阶段，不复位机器人、物件或设备。共同站位的[关盖路径](../../simulation/g1_cooling_demo/analysis/measurement_common_station_close_02/review.json)也通过 32 个几何状态。[17 秒接触执行](../../simulation/g1_cooling_demo/analysis/measurement_common_station_close_dynamic_01/review.json)及 [15 项独立重放](../../simulation/g1_cooling_demo/analysis/measurement_common_station_close_replay_01/review.json)均通过：85,000 个原生步和 17,000 个保存状态完全重现，最大负载 1.75 N；[录像](../../simulation/g1_cooling_demo/analysis/measurement_common_station_close_video_01/overview.mp4)已上线。几何路径不计作动态执行成功。

[连续按键到设备服务的记录检查](../../simulation/g1_cooling_demo/analysis/measurement_key_sequence_process_01/review.json)检测到 BACKGROUND、ENTER 两次实际接触。准备状态仍未知，因此两次请求均正确拒绝，未产生采集回执；该检查没有补写软件、连线或参考件安装状态。[可移植场景包](../../simulation/g1_cooling_demo/analysis/measurement_portable_scene_02.zip)包含 8,804 个唯一网格/纹理文件，独立加载与哈希检查通过，不包含完整实验控制器。

[连续开盖—参考件第 01 轮](../../simulation/g1_cooling_demo/analysis/measurement_cover_reference_sequence_01/review.json)在同一次初始化中完成开盖、空手姿态交接和参考件搬运，未使用重置或录制动作前缀。72.46 秒落座后的卸力阶段指部负载达到 4.265 N，超过 4 N 上限，整段失败；无非预期碰撞越界。该段不能计作安装或完整实验成功，正在修正卸力控制。

[工位内空手退步第 03 轮](../../simulation/g1_cooling_demo/analysis/measurement_station_step_03/review.json)完成 33.3502 秒、四次迈步，双脚中心到目标误差 0.520 毫米。[16 项独立检查](../../simulation/g1_cooling_demo/analysis/measurement_station_step_replay_01/review.json)通过：166,751 个原生步、33,351 个保存状态与原生传感器均重现一致，电机/支撑/碰撞检查通过。第 01/02 轮失败保留；两项集成问题已修正：关节编码器顺序不能用电机顺序代替，初始站位不能引用估计器临时改写的数组视图。当前位置已知、地面水平和空手起步均为声明条件，不计跨工位视觉携物导航。连续的后退、侧移、转向与靠近按键候选正在运行。

[预连接工位场景 04](../../simulation/g1_cooling_demo/analysis/measurement_prepared_scene_04/prepared_station.json)在合并场景中添加普通控制电脑、外置电源、插排、墙面插座和七条服务线。新增 261 个可见/碰撞几何，其中 168 个保留外部碰撞，零新增动力学自由度；既有几何、质量、关节和接触参数逐项保持一致。Nicolet 手册的直连 USB、外置电源及 PIKE 手册的探测器连接构成操作依据；新设施外形、尺寸和布线均为明确声明的重建，不冒充厂家 CAD 或插针兼容验证。

[几何检查](../../simulation/g1_cooling_demo/analysis/measurement_prepared_scene_check_05/review.json)通过 65 个仓盖角度、线缆间交叉与七处连接外形接触；[四段记录动作的 12,454 个姿态检查](../../simulation/g1_cooling_demo/analysis/measurement_prepared_motion_02/review.json)未发现新设施与运动部件相交。该检查以 10 毫秒间隔采样，仅是重建后的可用空间筛查，不转移旧模型的物理运行资格。预连接、热机、附件安装和软件配置都只作为初始条件；模拟服务代替软件交互状态，不运行真实 OMNIC、不产生光谱。新场景的[站立与五物件初始支撑检查](../../simulation/g1_cooling_demo/analysis/measurement_prepared_start_01/review.json)通过；其三秒物理轨迹与添加服务设施之前的记录字节相同。

[准备条件检查 02](../../simulation/g1_cooling_demo/analysis/measurement_prepared_readiness_02/review.json)通过 14 项检查，绑定新场景、初始状态、服务设施、物件支撑和过程模块源码。加载器拒绝失败检查、场景改变、软件快照改变及不匹配配置；原生安装评估仍独立运行，初始状态不包含已安装参考件或已完成采集。A04 在这一仿真范围内完成，当前 30 项中 8 项完成、22 项未闭合。真实 OMNIC、电子电路和仪器内部科学过程没有执行或模拟；它们由明确声明的模拟过程接口表示。完整实验仍为 0/2。

参考件[第 10 轮杯→测量口→杯](../../simulation/g1_cooling_demo/analysis/measurement_reference_install_dynamic_10/review.json)完成 92.9787 秒，200 个稳定安装观察点通过，取回悬空保持 29.34 秒，最大指部负载 3.716 N，放回偏差 0.871 毫米；独立物理复验正在进行。新服务设施下的[9,299 个参考件姿态筛查](../../simulation/g1_cooling_demo/analysis/measurement_prepared_reference_motion_01/review.json)及[参考件撤手到关盖的 102 状态路径](../../simulation/g1_cooling_demo/analysis/measurement_reference_close_handoff_01/review.json)通过；关盖尚未连续执行。

连续开盖—参考件第 02 轮通过安装与撤手，但在 96.9052 秒取回途中指部负载 4.540 N 超过 4 N，整段仍失败。第 03 轮在新预连接场景内运行，预先固定从支撑交接到全部取回使用 50 微秒积分；不改变物理参数和验收门槛。工位路线第 01 轮完成后退、侧移和转身，在 136.47 秒最终靠近时重心未稳定而停止，没有碰撞越界；第 02 轮缩小靠近步长并调整转向顺序，仍从独立初态连续运行。

连续执行器已增加“安装后关盖”模式：开盖、空手交接、参考件安装、撤手、关盖交接和实际关盖共用一个物理场景；设备过程状态接口在同一时钟更新。新候选 `measurement_reference_close_sequence_01` 已启动，仍待完成。其关盖交接使用第 02 轮失败之前 77.74805 秒的真实安装姿态做离线规划，98 个状态通过；仅借此规划路径，不把源运行的失败改成通过。

[关盖到行走准备姿态的路径](../../simulation/g1_cooling_demo/analysis/measurement_close_walk_handoff_01/review.json)通过 158 个姿态的几何检查，仍需在连续执行中检验。[行走到按键控制器](../../simulation/g1_cooling_demo/station_key_controller.py)继承行走终态的编码器／IMU 估计和脚底锚点，随后使用原生 RGB-D 寻找按键，不恢复到旧按键片段的预置姿势。前 100 个行走控制包与已有记录的电机命令完全一致；这只验证接口兼容性，完整“走到按键→实际按下”运行尚未通过。

[自动后处理程序](../../simulation/g1_cooling_demo/postprocess_measurement_run.py)已等待当前三条参考件运行：源运行通过后执行独立原生重放，重放通过后再渲染视频。程序保留失败和日志，不修改完整任务资格；既有完整实验成功计数仍为 0/2。

工位路线第 02 轮在 170.3038 秒、完成 23 步后失败：最后转身时躯干与 FTIR 工作台接触，穿入 23.30 微米，超过固定的 20 微米非预期接触上限。不会把失败计为到位；后续候选先退开终点并筛查按键可见性和可达性，再实际执行。

连续执行器已支持“安装并关盖→收手→行走→BACKGROUND/ENTER→等待背景完成”。按键必须由实际接触触发，设备等待期间持续检查参考件安装与仓盖状态；背景记录不包含科学光谱。该扩展尚未运行通过，现有测试只通过软件回归和接口检查。

[后退站位的原生相机与路径筛查](../../simulation/g1_cooling_demo/analysis/measurement_retreat_station_key_view_01/review.json)通过三个按键；第 03 轮路线把双脚中心目标从 x=5.97 m 调整到 x=5.92 m，重新从初态执行。[完整行走控制包复核](../../simulation/g1_cooling_demo/analysis/measurement_station_key_controller_check_01/review.json)对照 33,351 个已记录的传感器包，电机命令误差为零；该记录恰在下一阶段切换之前结束，因此尚未检验按键交接。后续程序将等待路线通过，先检查实际终态的 RGB-D 与按键可达性，再从初态执行同一次连续行走和按键操作，最后独立重放。

[连续参考件安装与关盖第 01 轮](../../simulation/g1_cooling_demo/analysis/measurement_reference_close_sequence_01/review.json)现已完成 106.354 秒，14 项运行检查通过：开盖、取参考件、携物安装、释放、关盖交接、关盖和撤手只有一次物理初始化。200 个安装观察点与关盖期间 5,721 个稳定安装观察点通过；最大参考件指部负载 1.852 N、关盖负载 2.102 N，无非预期接触越界。设备服务没有收到虚构按键或采集结果。独立重放已启动，尚不计完整测量成功。

基于该次实际终态重新得到[178 状态的收手／行走准备路径](../../simulation/g1_cooling_demo/analysis/measurement_close_walk_handoff_02/review.json)，未修改机器人或参考件的物理状态。背景连续运行的启动程序已等待第 03 轮路线及其实际终态按键筛查；满足条件后从头执行“开盖→安装→关盖→行走→按键→等待背景”，不拼接已有录像或轨迹。

[第 03 轮工位路线](../../simulation/g1_cooling_demo/analysis/measurement_station_route_03/review.json)完成 171.34 秒、22 步，双脚中心到目标误差 0.2006 毫米，未发现非预期碰撞越界。独立物理重放与实际终态的原生 RGB-D／按键可达性检查已启动；当前仍是空手局部移动的运行结果，未计入携物跨工位或完整实验资格。

[实际行走终态的按键检查](../../simulation/g1_cooling_demo/analysis/measurement_station_route_key_view_01/review.json)已通过：保留记录中的根部和全身关节姿态，三个按键均能从原生 RGB-D 规划接近路径。`measurement_station_key_sequence_01` 已从初态执行连续行走与按键；`measurement_reference_background_sequence_01` 同时从开盖开始执行参考件安装、关盖、行走和背景请求。二者均仍在运行，不计作通过；软件等待和独立安装审计留在同一时钟中。

背景长链第 01 轮在进入行走之前主动中止：接触检查复用了关节名变量，后续读取原生编码器会失败。已保留中止原因及冻结源码，第 02 轮修正变量隔离、增加启动时传感器绑定核查后，从原始初态重新执行；未复用中止状态。

新增 `continue_background_return.py`，通过独立原生电机重放抵达背景采集终态，再将同一个物理场景交给编码器/IMU 行走控制器返回样品仓工位。它不加载中间终态，也不重置对象；前段明确为电机指令重放，不能计作新的自主前段成功。返回路线与独立复核接口已实现，尚未执行通过，完整实验仍为 0/2。

连续参考件安装与关盖已通过 [22 项独立原生重放](../../simulation/g1_cooling_demo/analysis/measurement_reference_close_replay_01/review.json)，对应 [106.375 秒干净录像](../../simulation/g1_cooling_demo/analysis/measurement_reference_close_video_01/overview.mp4) 已发布。D01 在当前预连接场景的单条连续开关盖范围内完成；清单为 9/30，仍有 21 项未闭合，完整实验为 0/2。参考件往返的 [23 项复验](../../simulation/g1_cooling_demo/analysis/measurement_reference_install_replay_01/review.json) 和工位路线的 [19 项复验](../../simulation/g1_cooling_demo/analysis/measurement_station_route_replay_01/review.json) 也已通过并发布各自录像。

连续移动与按键第 01 轮在 176.341 秒失败：行走已完成，随后没有接收到可用于规划的图像。检查原始 50 帧发现全部可识别；实际问题是按键控制器只在自身 10 毫秒平衡时刻处理图像，而走路交接改变了本地时钟起点，导致每个相机输入都被跳过。现已改为逐帧接收，并用真实记录的 [21 帧做前后对照](../../simulation/g1_cooling_demo/analysis/measurement_station_key_camera_regression_01/review.json)：旧版接收 0 帧，新版接收 21 帧且完成规划。背景长链第 02 轮因此提前中止并保存原因；第 03 轮及移动按键第 02 轮已从初态重新执行。

返回工位后重新开盖、取回参考件的执行器已实现，包含现场姿态下的几何规划及独立原生复验。提取后的规划器与已通过的 178 状态路径逐项一致，未改变输入物理模型；取回控制器初始化保留原抓握坐标系。两者只是接口/几何检查，返回与取回后段尚未实际通过。后续程序会先验证真实按键终态的返回路线，再连续执行背景前段的原生电机重放、传感器行走、开盖和取件；前段重放不计作新的自主控制成功。

裸样片工具备选记录见 [PEN-VAC 官方依据与缺项](../../simulation/g1_cooling_demo/analysis/measurement_bare_specimen_tool_options_01/source_review.json)：已找到厂家明确的按键吸取／释放步骤和吸盘尺寸图，但部分整笔规格存在冲突，尚未建模、验证或采用。原始裸样片初态和待确认的预装载架边界保持不变。


### 本轮连续衔接与验证更新（revision 0.29）

任务口径仍为 13/30 完成、17 项未闭合；整条测量运行 0/2，整篇论文 0/11。

- `measurement_pickup_arrival_02` 从原台面视觉拾取开始，完成实验室通道与头部深度定位后的小步到站，原生连续时间 346.460 秒，运行无失败。独立控制器重放与官方电机限制检查通过，完整原生物理重放尚在进行。
- 独立物理检查原来逐步重复构造接触类别。新的 `tool_replay_contacts.py` 保留每个相关接触、原生接触力及同样的限制；240 个实际记录状态、63 种接触对的所有指标与原实现完全相同。仅接触记账耗时下降约 8.6 倍，不能作为整体仿真提速。旧慢速重放已明确停止并保留日志，新缓存重放继续逐步比对 qpos/qvel。另已验证五个状态的 0/4 原生工作线程结果一致；后续重放按原运行线程数执行。
- `measurement_pickup_inspection_03` 是新的从头运行：同一隔离控制器与物理状态继续取镊、长路线、视觉到站和实时规划手臂观察。它尚在运行。手臂交接的 12 项软件检查通过，既有手臂规划重构前后路径逐元素相同。
- 58 秒 `measurement_coupon_flip_g1_08` 的 1,160,000 步独立物理重放中 qpos、qvel、编码器/IMU、原生深度误差均为零，接触/电机/朝向/支撑/释放检查通过。旧报告仅因辅助 RGB 最大 1/255 差异失败并保留原状。`review_specimen_depth_inputs.py` 逐项绑定旧报告并检查冻结源码：RGB 只存档、不参与控制；新的深度输入复核保留全部物理阈值，另记录辅助 RGB 差异。新的复核与干净视频在 `measurement_coupon_flip_g1_depth_review_08`、`measurement_coupon_flip_g1_video_depth_08`，最终位置误差 0.1832 mm、转角误差 0.003554 rad。此段仍以已持镊、两片玻璃预置开始，不计拾取或完整实验。
- `measurement_materials_inspection_02` 和 `_03` 分别完成 16 秒的持镊移动/转动，均独立通过。原 640×480 部分表面拟合不能稳定确定镊尖轴向位置；1280×720 原生深度增加可见尖端边界约束后，观察 06 两尖误差约 0.45/0.09 mm。另一角度只看见一侧，未凭猜测补齐。以上是理想仿真观测诊断，未宣称实物精度或接触定位资格。
- 发现行走末端 pelvis 高度约 0.730 m，而独立夹片配方初态约 0.791 m。新增持物工作姿态规划，固定脚与持工具手腕，空手随躯干移动，计划升高 55 mm 并调整腰部。61 个规划状态已通过；原生 `measurement_materials_stand_04` 仍待完成和独立检查。官方小腿/踝部连接件的视觉网格在关节孔内有结构重叠，单独记录了有限的关节区域分类；每个规划点仍检查该区域边界，全部原生自碰撞、地面、环境接触阈值保持不变。
- 吸笔 16 完成 28 秒操作，提起并悬空保持 1.5 秒，接触力与深度限制通过；最终放回误差 2.234 mm / 0.05540 rad，未通过，未发布为成功。头部深度 XYZ 高度修正假设被离线证据否定，未采用。后续检查实际持笔姿态漂移的可观测性；不扩大放回容差。

下一步仍是工作姿态→观察实际工具→样片操作的连续衔接，以及样片/吸笔运输、FTIR 装卸与 SAMPLE/ENTER、收尾。局部视频、离线检查和保留状态初始化均不代替两次新的完整运行。

### 持物操作衔接更新（revision 0.30）

任务计数仍为 13/30，完整测量 0/2。本节覆盖上一节仍在等待的局部结果，旧失败记录不改写。

- `measurement_materials_stand_04` 已通过 23 项独立检查并完成视频：持镊升高约 55 mm，工具相对手腕漂移 0.164 mm。它仍是从保留状态开始的开发组件。
- 直接插值手腕姿态不可达，改为对关节路径逐段做加密检查；`measurement_materials_work_approach_plan_06` 的 61 个控制节点及 600 个细分检查状态通过。原关节限位、碰撞间隙和源模型均保留。
- 执行 05、06 分别因最终位置误差 3.143、3.422 mm 超过原来的 3 mm 失败。06 的估计坐标系内手腕误差只有约 1 μm，说明真正问题是足部里程计在身体晃动中累计偏差。07 加入 2 Hz 原生头部深度地图定位后，真实终点误差降为 6.292 μm；独立原生重放的 39 帧深度逐元素一致，接触、工具保持、关节和电机检查通过，但身体最终朝向仍超限，因此整段独立验收未通过。08 继续加入有界 IMU 朝向积分修正，保留原验收限制。
- 当前操作视角遮挡了样片边缘及一侧夹尖。11 号观测中，直条表面拟合的残差虽小，尖端轴向却误差约 10.9 mm。现在必须同时有可见且修正量有界的终端深度边缘，才返回尖端候选；不把表面拟合残差当成尖端精度。继续规划保持握持、调整躯干的观察姿态。
- 吸笔 19 与失败的 16 使用逐字节相同的世界模型，只在按钮释放前增大握持预载；在 11.1072 s 触及原 0.5 N 近节辅助接触上限而停止。17、18 请求时误带了旧柔性吸杯选项，不能归因于单一握力变量；这些不同模型的失败记录保留。新增 `--unchanged-world-from` 在执行前拒绝接触模型不一致的控制对比。
- `compose_manipulation_apparatus.py` 生成明确待验收的组合场景：原样片仍在原玻璃上、涂层朝上，原机器人、参考件、仪器和工具状态按关节名逐项保持；增加材料区及卸载区的普通玻璃支撑、水平放置的吸笔。04 已无新增物初始穿插，独立静置支撑检查尚未全部通过。该候选未替换选定场景，不计机器人备料、资产验收或完整实验。

当前优先项是实际持镊状态下的样片识别、夹取与翻面衔接。其后仍需吸笔取用、携片运输、FTIR 装卸、SAMPLE/ENTER、清理及两次新的完整运行。
### 历史继续推进记录（revision 0.31）

30 项任务中 13 项关闭、17 项仍开放；完整测量流程仍为 0/2，完整论文分支仍为 0/11。以下局部进展不改变完整流程的验收结果。

- 工作姿态 `measurement_materials_work_approach_08` 的 24 项独立检查通过；先前 07 的航向失败保留。`measurement_observed_rim_hover_01` 的 23 项独立检查通过，已提供干净录像；它只到无接触悬停位置。
- 早期原生 RGB-D 记录 `measurement_arrived_tool_observation_13` 同时看到原铜片和两侧镊尖。后续遮挡期间保留观测记忆，明确依赖“样片未移动、工具仍被握持”的假设；不声称遮挡后的端点持续可见。
- 新的 `probe_retained_specimen.py` 从已验证悬停记录保留全部关节和对象的位置、速度，按观测几何接近铜边，尝试夹取、抬升、放回。旧夹具只提供相对手指指令，不替换手姿、工具形变或样片状态。01 在 0.0052 秒因手指高增益导致接触力越界而失败；02 改回已验证的惯性限幅握持控制器，原失败保留。
- `measurement_pickup_inspection_03` 已连续运行 362.6 秒，覆盖原始台面视觉拾取、完整实验室路线、相机到位和工具检查。独立重放尚在执行；原检查因相机工作区文件已改变而拒绝运行。修正后验证器读取录像保存且哈希匹配的相机与深度辅助代码，另外输出 `physical_review_frozen_camera.json`，不覆盖旧流水线和失败日志。
- 另修复保留握持判据：初次拾取仍必须满足原始抬升高度；跨工位后用原有三指载荷、无额外支撑、滑移和穿透上限判定保留握持。不能用原托盘高度否定另一工位较低的持物姿态。旧 arrival02 失败报告未被改写；新记录须完整原生重放后才能通过。相机版本及阶段判据的两个回归测试通过。
- 合并场景候选 05 中四片玻片与一支吸笔的 13 项静置支撑检查通过；原有对象状态和几何/动力学参数一致。新增物件最大接触穿透 1.69 微米。可在 `viewer/cooling_lab_runtime_v1/apparatus.html` 查看材料台、吸笔、卸样台及来源。它尚未替换正式场景，也未获得资产验收或机器人布置操作通过。

下一步优先完成实际持镊下的样片夹取闭环，再接工具交换、转移、安装、样品采集触发、卸载和清理。随后将已验证动作串入无重置执行器，完成两次新初态重复运行、完整录像与可复现包。

