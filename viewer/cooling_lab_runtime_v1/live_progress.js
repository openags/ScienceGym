// Read the actual pipeline files. A recent browser refresh is not evidence
// that a simulation process is alive, so this panel always says "record".
const root = '../../simulation/g1_cooling_demo/analysis/';
const pipelines = [
  {name:'连续视觉校正版本：交接与隔离启动检查通过，等待本轮物理验收',folder:'measurement_flat_continuous_refined_flip_advance_02',log:'runtime.log'},
  {name:'放置与撤手队列：等待翻面运行、控制及原生复验通过',folder:'measurement_flat_observed_support_placement_delivery_01',log:'runtime.log'},
  {name:'视觉校正第 02 轮：增加 5 毫米下蹲，校正后重新观察',folder:'measurement_flat_visual_refined_flip_delivery_02',log:'runtime.log'},
  {name:'带载翻面第 05 轮：接触保持，背面姿态确认失败；指令重放一致',folder:'measurement_flat_observed_loaded_flip_delivery_05',log:'runtime.log'},
  {name:'连续抬片翻面新候选：视觉验收前提失败，未启动',folder:'measurement_flat_continuous_flip_advance_04',log:'runtime.log'},
  {name:'连续抬片翻面执行器：准备通过；带载前提失败，未启动',folder:'measurement_flat_continuous_flip_advance_02',log:'runtime.log'},
  {name:'取放第 04 轮：运行通过，68,547 条指令一致；原生复验中',folder:'measurement_flat_opened_sample_delivery_04',log:'runtime.log'},
  {name:'带载翻面第 04 轮：约 17 秒处接触越界，独立复验精确重现',folder:'measurement_flat_observed_loaded_flip_delivery_04',log:'runtime.log'},
  {name:'实际到站后抬片交接翻面：32,501 条前段指令重放一致',folder:'measurement_flat_opened_live_flip_handoff_01',record:'review.json',flipHandoffDiagnostic:true},
  {name:'带载翻面第 03 轮：接触越界已被独立重放精确复现',folder:'measurement_flat_observed_loaded_flip_delivery_03',log:'runtime.log'},
  {name:'背面观察姿态：侧转 30° 后规划图像可识别，尚待实际执行',folder:'measurement_flat_flipped_coupon_visibility_10',record:'review.json',backViewDiagnostic:true},
  {name:'带载翻面第 01 轮：翻面中途接触越界，失败已保存',folder:'measurement_flat_observed_loaded_flip_01',record:'contract.json',flipRuntimeDiagnostic:true},
  {name:'公开观测驱动的翻面路径：801 个几何状态通过，终点为持片悬停',folder:'measurement_flat_wrench_public_flip_dense_10_05',record:'review.json',flipGeometryDiagnostic:true},
  {name:'连续样片链第 10 轮：原初态执行后松夹收敛超时，保存失败记录',folder:'measurement_flat_active_chain_delivery_10',
    executionMonitor:'measurement_flat_active_chain_candidate_10/monitor.jsonl'},
  {name:'张镊后的夹样第 02 轮：抬片放回后负载收敛超时，尚未撤镊',folder:'measurement_flat_opened_sample_delivery_02',log:'runtime.log'},
  {name:'张镊后的夹样第 03 轮：抬片放回后负载收敛超时，尚未撤镊',folder:'measurement_flat_opened_sample_delivery_03',log:'runtime.log'},
  {name:'张镊后的夹样第 01 轮：闭合接触越界，失败已独立重现',folder:'measurement_flat_opened_sample_delivery_01',log:'runtime.log'},
  {name:'连续样片链第 08 轮：主动停止，保留 130.05 秒前段',folder:'measurement_flat_active_chain_delivery_08',
    executionMonitor:'measurement_flat_active_chain_candidate_08/monitor.jsonl',
    executionStopReport:'measurement_flat_active_chain_candidate_08/supersession.json'},
  {name:'真实到站后段第 12 轮：抬升初段接触越界，129,872 条控制指令重放一致',folder:'measurement_flat_actual_arrival_sample_advance_12',log:'runtime.log'},
  {name:'真实到站后段第 11 轮：未有效抬片，原样片验收失败',folder:'measurement_flat_actual_arrival_sample_advance_11',log:'runtime.log'},
  {name:'夹样第 10 轮：抬高 10.29 毫米、悬空持片 6.39 秒，撤镊拖片失败',folder:'measurement_flat_wrench_sample_advance_10',log:'runtime.log'},
  {name:'夹样第 09 轮：抬高 10.29 毫米、悬空持片 6.39 秒，撤镊拖片失败',folder:'measurement_flat_wrench_sample_advance_09',log:'runtime.log'},

  {name:'连续样片链第 05 轮：发现接近路径错误后主动替换，117.8 秒部分轨迹保留',folder:'measurement_flat_active_chain_delivery_05',
    executionMonitor:'measurement_flat_active_chain_candidate_05/monitor.jsonl',
    executionStopReport:'measurement_flat_active_chain_candidate_05/supersession.json'},
  {name:'第 09 轮：403.4 秒连续取镊与跨工位，66 项物理复验通过，录像已生成',folder:'measurement_flat_mapped_review_09',
    executionMonitor:'measurement_flat_pickup_work_stance_09/monitor.jsonl'},
  {name:'72.33 秒收手与小步靠近',folder:'measurement_flat_arrival_tuck_02',
    record:'physical_review.json',entryDiagnostic:true,videoFolder:'measurement_flat_arrival_tuck_video_02'},
  {name:'固定设备地图：补齐控制器原先看不到的仪器外形',folder:'measurement_public_static_equipment_map_03',record:'review.json',equipmentMapDiagnostic:true},
  {name:'设备地图隔离检查：仅公开固定设备，不提供操作对象状态',folder:'measurement_public_static_equipment_isolation_01',record:'review.json',mapBoundaryDiagnostic:true},
  {name:'第 08 轮：长通道已走完，到站转身碰到 Cary 外壳，记录失败',folder:'measurement_flat_lateral_carry_advance_08',
    executionMonitor:'measurement_flat_pickup_work_stance_08/monitor.jsonl'},
  {name:'第 08 轮样片衔接：等待本次到站后的观察与接近',folder:'measurement_flat_sample_advance_08',
    sampleApproachLog:'measurement_flat_sample_advance_08/initialized_sample_approach.log'},
  {name:'第 08 轮连续样片链：通过本次前提检查后接续执行',folder:'measurement_flat_sample_chain_advance_08'},
  {name:'主动观察短段：抬手与转腕，保持原物理边界',folder:'measurement_flat_active_inspection_01',
    record:'physical_review.json',inspectionDiagnostic:true,videoFolder:'measurement_flat_active_inspection_video_02'},
  {name:'主动观察后的镊尖识别：原始深度表面分组',folder:'measurement_flat_observed_split_02',
    record:'review.json',surfaceDiagnostic:true},
  {name:'第 09 轮实际到站姿态：抬手 8 厘米并转腕 15°，单独初始化验证',folder:'measurement_flat_active_inspection_10',
    record:'physical_review.json',inspectionDiagnostic:true},
  {name:'新到站视角：两侧镊尖 277 / 120 个表面点通过原识别门槛',folder:'measurement_flat_active_inspection_observation_10_surfaces',
    record:'review.json',surfaceDiagnostic:true},
  {name:'夹样第 08 轮：抬升初段接触越界，失败保留',folder:'measurement_flat_wrench_sample_advance_08',log:'runtime.log'},
  {name:'真实到站后段第 10 轮：闭合前力矩检查失败，记录保留',folder:'measurement_flat_actual_arrival_sample_advance_10',log:'runtime.log'},
  {name:'真实到站后段第 09 轮：下降时提前碰样，闭合前停止',folder:'measurement_flat_actual_arrival_sample_advance_09',log:'runtime.log'},
  {name:'夹样第 07 轮：50 微秒下闭合接触越界，失败保留',folder:'measurement_flat_wrench_sample_advance_07',log:'runtime.log'},
  {name:'夹样第 06 轮：闭合时镊尖接触越界，失败保留',folder:'measurement_flat_wrench_sample_advance_06',log:'runtime.log'},
  {name:'接触响应第 04 轮：样片绕支撑边缘翘起后滑落，失败保留',folder:'measurement_flat_wrench_sample_advance_04',log:'runtime.log'},
  {name:'接触响应第 05 轮：样片绕支撑边缘翘起后滑落，失败保留',folder:'measurement_flat_wrench_sample_advance_05',log:'runtime.log'},
  {name:'负载等待策略第 03 轮：发出提起后接触越界，失败保留',folder:'measurement_flat_wrench_sample_advance_03',log:'runtime.log'},
  {name:'合力与力矩平衡第 02 轮：单独初始化，闭合时接触越界失败',folder:'measurement_flat_wrench_sample_advance_02',log:'runtime.log'},
  {name:'夹样闭合微调第 01 轮：单独初始化，闭合时接触越界失败',folder:'measurement_flat_centered_sample_advance_01',log:'runtime.log'},
  {name:'夹片后段第 03 轮：闭合时仍为单侧接触，接触越界失败',folder:'measurement_flat_active_sample_advance_04',log:'runtime.log'},
  {name:'夹片后段第 02 轮：闭合负载未稳定，在提起前停止',folder:'measurement_flat_active_sample_advance_03',log:'runtime.log'},
  {name:'夹片后段第 01 轮：单侧接触后过早抬起，接触越界失败',folder:'measurement_flat_active_sample_advance_01',log:'runtime.log'},
  {name:'第 06 轮：因另一路线诊断碰到台脚，已在 32.1 秒主动停止并保留前段',folder:'measurement_flat_carry_alignment_advance_06',
    executionMonitor:'measurement_flat_pickup_work_stance_06/monitor.jsonl',
    executionStopReport:'measurement_flat_pickup_work_stance_06/supersession.json'},
  {name:'第 06 轮样片衔接：前段主动停止，样片操作未执行',folder:'measurement_flat_sample_advance_06',
    sampleApproachLog:'measurement_flat_sample_advance_06/initialized_sample_approach.log'},
  {name:'第 06 轮连续样片链：随前段停止，尚未执行',folder:'measurement_flat_sample_chain_advance_06'},
  {name:'第 04 轮：独立物理复核失败，携物滑移 8.43 mm 超限',folder:'measurement_flat_carry_preload_advance_04',
    executionMonitor:'measurement_flat_pickup_work_stance_04/monitor.jsonl'},
  {name:'第 05 轮：独立物理复核失败，携物滑移 4.46 mm 超限',folder:'measurement_flat_carry_preload_advance_05',
    executionMonitor:'measurement_flat_pickup_work_stance_05/monitor.jsonl'},
  {name:'第 04 轮样片衔接：未同时观察到两侧镊尖，已停止',folder:'measurement_flat_sample_advance_04',
    sampleApproachLog:'measurement_flat_sample_advance_04/initialized_sample_approach.log'},
  {name:'第 04 轮连续样片链：观察前提失败，尚未执行',folder:'measurement_flat_sample_chain_advance_04'},
  {name:'第 03 轮：222.826 秒时镊子滑脱落地，失败保留',folder:'measurement_flat_pickup_work_stance_03_delivery',
    executionMonitor:'measurement_flat_pickup_work_stance_03/monitor.jsonl'},
  {name:'第 02 轮：行走平衡器交接错误，失败已保留',folder:'measurement_flat_pickup_work_stance_02_delivery'},
  {name:'新工具连续样片链：短段验证后从原初态完整执行',folder:'measurement_flat_sample_chain_advance_03'},
  {name:'新工具样片衔接：本次图像观察与实际接近',folder:'measurement_flat_sample_advance_03',
    sampleApproachLog:'measurement_flat_sample_advance_03/initialized_sample_approach.log'},
  {name:'新工具跨工位第 01 轮：取起后抬手规划未通过，记录保留',folder:'measurement_flat_pickup_work_stance_01_delivery'},
  {name:'平头镊子第 05 轮：修正拇指释放幅度，从原初态完整重跑',folder:'measurement_flat_tool_delivery_05',
    executionMonitor:'measurement_flat_tool_stroke_05/monitor.jsonl'},
  {name:'平头镊子第 04 轮：取起和开合后，松手碰到托盘，失败保留',folder:'measurement_flat_tool_delivery_04',
    executionMonitor:'measurement_flat_tool_stroke_04/monitor.jsonl'},
  {name:'新增器材场景吸笔取放：21 项独立检查通过、录像已生成',folder:'measurement_apparatus_pen_pickup_delivery_02'},
  {name:'样片衔接：前提夹片失败，后续长链未启动',folder:'measurement_sample_handoff_continuation_03'},
  {name:'减小闭合力试验：提起时仍滑脱，失败保留',folder:'measurement_retained_specimen_delivery_24',
    nativeExecutionLog:'measurement_retained_specimen_delivery_24/runtime.log'},
  {name:'加深裸边进入试验：抬升后仍滑脱，失败保留',folder:'measurement_retained_specimen_delivery_23',
    nativeExecutionLog:'measurement_retained_specimen_delivery_23/runtime.log'},
  {name:'载荷等待试验：提起前样片被挤出，失败保留',folder:'measurement_retained_specimen_delivery_22',
    nativeExecutionLog:'measurement_retained_specimen_delivery_22/runtime.log'},
  {name:'新实际悬停后的夹片：进给补偿后仍滑脱，诊断记录保留',folder:'measurement_retained_specimen_delivery_21',
    nativeExecutionLog:'measurement_retained_specimen_delivery_21/runtime.log'},
  {name:'长链 01：取镊、跨实验室、观察与样片操作',folder:'measurement_pickup_sample_cycle_delivery_01',
    executionLog:'measurement_pickup_sample_cycle_delivery_01/runtime.log',log:'physics.log',physicsLog:true,
    executionStopReport:'measurement_pickup_sample_cycle_01/supersession.json'},
  {name:'新实际悬停后的夹片：提起时滑脱，正在修正交接',folder:'measurement_retained_specimen_delivery_20'},
  {name:'连续工作姿态验证：视觉取镊、跨实验室与腕部检查',folder:'measurement_pickup_work_stance_delivery_02',
    executionLog:'measurement_pickup_work_stance_delivery_02/runtime.log',log:'physics.log',physicsLog:true},
  {name:'实际持镊夹取：等待负载恢复后再撤镊',folder:'measurement_retained_specimen_delivery_19',
    nativeExecutionLog:'measurement_retained_specimen_delivery_19/runtime.log'},
  {name:'保留的第 17 轮：放回后撤镊拖动样片',folder:'measurement_retained_specimen_delivery_17'},
  {name:'保留的第 16 轮：已提起，放回接触超限',folder:'measurement_retained_specimen_delivery_16'},
  {name:'实际持镊夹取：较小物理步长对照',folder:'measurement_retained_specimen_delivery_08'},
  {name:'实际持镊夹取：腕部补偿对照（未提起样片）',folder:'measurement_retained_specimen_delivery_09'},
  {name:'362.6 秒视觉取镊、跨实验室到位与工具检查',folder:'measurement_pickup_inspection_delivery_04',record:'continuation.json'},
  {name:'观察记忆引导的铜片边缘悬停',folder:'measurement_observed_rim_hover_delivery_01'},
  {name:'行走 → BACKGROUND → ENTER', folder:'measurement_station_key_delivery_03', log:'continuous_walk_keys.log'},
  {name:'开盖 → 参考件安装 → 关盖 → 背景采集', folder:'measurement_reference_background_delivery_05', log:'continuous_reference_background.log'},
  {name:'返回样品仓 → 开盖 → 取回参考件', folder:'measurement_reference_background_return_delivery_07',
    log:'continuous_background_return.log'},
  {name:'视觉取工具 → 携物转向与侧移', folder:'measurement_pickup_transport_postprocess_02', log:'physics.log', physicsLog:true},
  {name:'视觉取工具 → 抬高手腕并调整朝向 → 官方策略携物行走', folder:'measurement_pickup_groot_transport_postprocess_05',
    executionLog:'measurement_pickup_groot_transport_delivery_05/runtime.log',
    independentFailureReport:'measurement_pickup_groot_transport_05/source_limit_review.json'},
  {name:'保留的旧行走交接失败', folder:'measurement_pickup_groot_transport_postprocess_01',
    executionLog:'measurement_pickup_groot_transport_delivery_01/execution.log',
    independentFailureReport:'measurement_pickup_groot_transport_01/source_limit_review.json'}
];
const labels = {
  waiting_for_public_handoff:'等待实际到站的公开观测与控制器交接检查',
  runtime:'执行初始化夹样测试，尚未通过',
  controller_replay:'重放本次控制器指令，尚待独立物理检查',
  verified_initialized_component:'初始化组件通过控制器和物理重放，仍不计完整实验',
  reviewed_failure:'本次组件测试未通过，控制器和物理复核记录已保留',
  waiting_for_station_entry_review:'等待入站物理、控制器及衔接检查；尚未启动新路线',
  fresh_mapped_flat_tool_corridor:'从原初态执行取镊、携物跨工位与收手入站，尚待本轮独立验证',
  continuous_active_inspection_sample:'在同一初始化场景中执行观察到样片操作的连续后段，不计此前跨工位连续性',
  verified_initialized_inspection_sample:'初始化后段通过独立原生重放，仍须接入从取镊开始的新完整运行',
  waiting_for_flat_sample_approach:'等待本次到站、观察与接近验证；夹片和连续样片链尚未执行',
  waiting_for_new_corridor_independent_review:'样片短段已通过，等待本次跨工位独立验收后执行连续链',
  waiting_for_new_corridor_execution:'等待新镊子实际跨工位结束，尚未执行样片操作',
  observe_retained_rim:'从本次跨工位记录观察原样片和两侧镊尖',
  observe_arrived_stance:'观察本次到达终态并定位工作区',
  initialized_sample_approach:'保留本次终态诊断样片接近；不计此前连续执行',
  approach_diagnostic_finished_pending_independent_review:'样片接近诊断结束，尚待独立复核，不计样片取放',
  waiting_for_flat_tool_delivery:'等待本轮新工具操作的独立验收通过；后续路线尚未开始',
  fresh_flat_tool_corridor:'从原初态连续取镊、携物穿过实验室并调整工作姿态',
  waiting_for_release_diagnostic:'等待保留完整物理状态的松手测试结果',
  fresh_visual_pickup_release:'从原初态重新执行视觉取镊、开合与放回',
  independent_checks_and_video:'执行独立物理、控制器、电机及开合检查，通过后生成录像',
  waiting_for_grasp_correction:'等待夹持修正试验结果',
  waiting_for_correction_checks:'等待夹持修正的控制器与独立物理复核',
  continuous_work_sample_suffix:'连续执行工作区接近、悬停与样片取放',
  independent_suffix_replay:'独立重放接近到样片操作的连续交接',
  fresh_pickup_corridor_sample:'从原初态执行取镊、跨工位移动与样片取放',
  full_run_checks_and_video:'复核取镊到样片取放的连续运行并生成录像',
  verified_sample_chain_rendered:'取镊到样片取放的连续链已复核并生成录像，仍非完整实验',
  waiting_for_run:'等待该次操作试验结束',
  waiting_for_independent_physics:'独立物理重放的完成记录尚未生成',
  continuous_walk_keys:'连续行走和按键', continuous_reference_background:'连续安装和背景请求',
  continuous_background_return:'独立复核背景前段，随后连续返回与取件',
  verified_background_and_station_return:'背景与返回流程通过独立复核，录像已生成',
  waiting_for_measurement_station_key_sequence_02:'等待行走和按键通过',
  waiting_for_measurement_station_key_sequence_03:'等待行走和按键通过',
  waiting_for_measurement_reference_background_sequence_03:'等待参考件背景采集通过',
  waiting_for_measurement_reference_background_sequence_04:'等待参考件背景采集通过',
  waiting_for_measurement_reference_background_sequence_05:'等待修复滑窗保持后的背景采集',
  waiting_for_execution:'等待实际连续运行结束', independent_checks:'检查物理、控制器与电机限值',
  return_component:'检查按键终态的返回路线', interrupted:'运行中断，记录已保留', superseded:'已由新运行接替',
  independent_replay:'独立物理复验', independent_native_replay:'独立物理复验',
  native_replay:'独立物理复验', render:'生成录像', rendering:'生成录像',
  waiting_for_delegated_replay:'前段独立物理复核正在进行，完成后继续返回与取回',
  station_keys_verified:'连续行走和按键已通过独立复验',
  verified_and_rendered:'独立复验通过，录像已生成',
  complete:'该子流程完成', completed:'该子流程完成', failed:'该子流程失败，记录已保留',
  return_route_component:'检查实际按键终态的返回路线',
  continuous_reference_return:'连续返回和参考件回收'
};
const phases = {walk:'行走',keys:'操作按键',reference:'操作参考件',close_handoff:'换姿态准备关盖',
  arrival_arm_tuck:'持镊手向身体收回',station_entry_tuck:'持镊手向身体收回',
  station_entry_localize:'收手后重新定位工位',station_arrival:'转向并小步靠近工位',
  active_tool_inspection:'主动转腕观察',station_work_stance:'调整工作站姿',
  sample_work_approach:'接近样片工位',sample_hover_approach:'接近样片边缘',sample_rim_cycle:'夹取与放回原样片',
  close:'关盖',walk_handoff:'收手准备行走',station_keys:'工位移动与按键',
  open:'开盖',opening:'开盖',handoff:'操作交接',return_walk:'返回样品仓'};
const container = document.getElementById('live-pipelines');
async function load(item) {
  const recordPath=item.folder+'/'+(item.record||'pipeline.json');
  const response = await fetch(root+recordPath,{cache:'no-store'});
  if (!response.ok) throw new Error('记录不可用');
  const recordText=await response.text();
  let record = JSON.parse(recordText);
  let entryControllerDigest=null;
  if (record.status==='postprocess') {
    const nested=await fetch(root+item.folder+'/postprocess/pipeline.json',{cache:'no-store'});
    if (nested.ok) record=await nested.json();
  }
  let detail = labels[record.status] || '查看流水线记录';
  if (record.status==='waiting_for_loaded_turn_reviews') detail='连续执行器已准备；须先通过本次带载翻面的运行、控制与物理复验，随后从工具区原初态执行';
  if (record.status==='not_started_prerequisite_failed') detail=`前提试验未通过，未启动后续运行：${record.failure||'查看原始记录'}`;
  if (record.status==='waiting_for_verified_retained_turn') detail='放置程序已准备；等待持片翻面的运行、控制重放和独立物理复验通过后执行';
  if (record.status==='public_export') detail='正在从公开传感器记录重建持片观测与握持记忆，准备放置';
  if (record.status==='verified_initialized_placement') detail='初始化放置与撤手通过运行、控制及物理复验；仍须接入从原初态开始的完整实验';
  if (record.status==='continuous_original_start_execution') detail='正在原初态执行取镊、跨工位、抬片与观察翻面；终点是持片悬停，不计放片或完整实验完成';
  if (record.status==='independent_checks_and_render') detail='连续组件正在独立检查与生成录像，尚未交付完整实验';
  if (record.status==='verified_retained_hover_component') detail='连续取镊、跨工位、抬片、观察翻面与悬停组件已复验；放片和后续测量仍未完成';
  if (record.status==='continuous_trial_or_review_failed') detail='连续组件执行或独立复验失败，原始轨迹和日志保留';
  if (record.status==='native_replay') detail='正在逐个原生步独立重放物理、传感器与原始相机记录';
  if (record.status==='verified_initialized_turn') detail='初始化带载翻面与悬停通过控制、物理重放；未执行放样释放，不计前段路线或完整实验通过';
  if (record.status==='runtime_exited_without_review') detail='运行在生成结果前退出，原始日志与已有文件保留';
  if (item.flipHandoffDiagnostic) detail=record.passed===true
    ? `${Object.values(record.checks).filter(Boolean).length} 项控制交接检查通过；重放 ${record.replayed_prefix_commands.toLocaleString()} 条前段指令，保持首条交接指令及握持记忆。未执行新的连续物理链`
    : '控制交接检查未通过，不能用于连续任务';
  if (item.backViewDiagnostic) {
    const visible=record.frames?.find(x=>x.observation?.candidate_found);
    detail=record.passed_planning_camera_observation===true && visible
      ? `抬高侧转的规划视角中，铜片中心误差 ${(visible.private_evaluation_position_error_m*1000).toFixed(3)} 毫米，遮挡等对照被拒绝；尚未获得实际感知资格`
      : '当前规划视角尚未可靠观察到铜片背面';
  }
  if (item.flipGeometryDiagnostic) detail=record.passed_dense_geometry===true
    ? `${record.states_checked} 个加密姿态通过原接触界限；足部最大位置变化 ${(record.maximum_sole_position_change_m*1000).toFixed(3)} 毫米。仅为几何规划，尚未证明带载翻面或释放`
    : '翻面路径尚未通过几何检查';
  if (item.flipRuntimeDiagnostic) {
    detail='初始化带载执行已登记；继承手指目标与负载记忆，终点为悬停，尚无已完成的独立验收结果';
    const result=await fetch(root+item.folder+'/review.json',{cache:'no-store'});
    if(result.ok) {
      const runtime=await result.json();
      detail=runtime.passed_runtime_diagnostic===true
        ? `${runtime.simulated_seconds.toFixed(2)} 秒运行完成，仍须独立物理与控制重放；不计释放或完整实验通过`
        : `运行未通过：${runtime.failure||'任务指标未满足'}；失败记录保留`;
    }
  }
  if (record.status==='continuous_station_entry_tuck') detail='从已声明的记录状态初始化，连续收手、转向和到站；不计此前路线通过';
  if (record.status==='continuous_initialized_sample_cycle') detail='单独验证闭合微调、提起与放回；不计此前路线或完整实验通过';
  if (record.status==='verified_initialized_sample_cycle') detail='初始化样片动作的原生物理重放通过；仍须控制器重放和从原初态执行前后衔接';
  if (record.status==='verified_initialized_station_entry') detail='初始化入站动作通过独立物理与控制重放，仍须接入从原初态开始的整条路线';
  if (item.equipmentMapDiagnostic) detail=record.passed===true
    ? `已公开 ${record.declared_fixed_equipment_bodies.length} 组固定仪器的静态几何；机器人自由度、关节和惯性不变；新的行走与操作仍需验证`
    : '固定设备地图尚未通过结构检查';
  if (item.mapBoundaryDiagnostic) detail=record.passed===true
    ? '模型绑定、拒绝实时状态和散放物件位置、实际隔离访问检查通过；不代表物理操作成功'
    : '设备地图尚未通过隔离检查';
  if (item.inspectionDiagnostic) {
    detail=record.passed===true
      ? `已完成 ${record.simulated_seconds.toFixed(1)} 秒初始化动作的独立物理重放；${Object.values(record.checks).filter(Boolean).length} 项检查通过，最大镊子相对滑移 ${(record.maximum_tool_drift_m*1000).toFixed(3)} mm；不计此前路线或样片操作通过`
      : '主动观察动作尚未通过独立物理检查';
  }
  if (item.entryDiagnostic) {
    detail='入站动作尚未同时核对物理与控制器证据';
    if(record.passed===true) {
      const response=await fetch(root+item.folder+'/controller_replay.json',{cache:'no-store'});
      if(response.ok) {
        const raw=await response.text();const controller=JSON.parse(raw);
        if(controller.passed===true && controller.source_contract_sha256===record.source_contract_sha256 &&
           controller.source_trace_sha256===record.source_trace_sha256 &&
           controller.source_review_sha256===record.source_review_sha256) {
          entryControllerDigest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(raw))))
            .map(x=>x.toString(16).padStart(2,'0')).join('');
          detail=`${record.simulated_seconds.toFixed(2)} 秒初始化入站通过 ${Object.values(record.checks).filter(Boolean).length} 项独立物理检查和 ${controller.compared_commands.toLocaleString('en-US')} 条控制指令重放，最大局部持物滑移 ${(record.maximum_tool_drift_m*1000).toFixed(3)} mm；仍须从原初态验证前后衔接`;
        }
      }
    }
  }
  if (item.surfaceDiagnostic) {
    const distal=record.observation?.distal_observation;
    detail=record.passed_input_and_negative_checks===true && distal?.both_visible===true
      ? '本帧两个镊尖及末端边缘均通过原识别门槛；空图和单侧表面对照被拒绝，尚未证明夹取样片成功'
      : '当前图像尚未可靠识别两个镊尖';
  }
  if (item.executionMonitor && ['waiting_for_execution','fresh_flat_tool_corridor','fresh_mapped_flat_tool_corridor'].includes(record.status)) {
    const monitor=await fetch(root+item.executionMonitor,{cache:'no-store'});
    if (monitor.ok) {
      for (const line of (await monitor.text()).trim().split('\n').reverse()) {
        try {
          const sample=JSON.parse(line);
          if (!Number.isFinite(sample.time_s)) continue;
          const phase={observe:'观察工具',approach:'伸手接近',close:'夹持工具',lift:'抬起工具',
            hold:'保持工具',carry_raise:'持镊抬高手腕',carry_walk_out:'持镊小步后撤',carry_pause:'携物站稳',loaded_station_route:'调整携物姿态',groot_loaded_transport:'沿实验室通道携物行走',station_arrival:'到站定位与靠近',station_arm_inspection:'转腕观察工具',station_work_stance:'调整实验工作姿态',tool_squeeze:'闭合镊尖',tool_reopen:'张开镊尖',lower:'放回托盘',
            release:'松手',withdraw:'撤手',finished:'执行结束，等待检查'};
          detail=`最近记录 ${sample.time_s.toFixed(1)} 秒：${phase[sample.phase]||phases[sample.phase]||sample.phase}；尚待本轮结果与独立检查`;
          break;
        } catch { /* The writer may still be completing the last JSON line. */ }
      }
    }
  }
  if (item.executionLog && ['waiting_for_execution','fresh_flat_tool_corridor'].includes(record.status)) {
    const log=await fetch(root+item.executionLog,{cache:'no-store'});
    if(log.ok) {
      const match=[...(await log.text()).matchAll(/^tool ([\d.]+) (\S+) wall_s/gm)].at(-1);
      const action={observe:'观察工具',approach:'接近工具',close:'夹持',lift:'抬起',
        carry_raise:'携物抬升',carry_walk_out:'携物退步',carry_pause:'持物停稳',
        loaded_station_route:'调整持物姿态',groot_loaded_transport:'官方策略携物行走',
        station_arrival:'观察工位并精确到位',station_arm_localize:'定位腕部工作区域',
        station_arm_inspection:'腕部检查',station_rim_observe:'观察原样片与镊尖',
        station_work_stance:'调整工作姿态',sample_work_approach:'接近样片工作区',
        sample_hover_approach:'接近观察到的铜片边缘',sample_rim_cycle:'原铜片夹取与放回'};
      if(match) detail=`已记录到 ${Number(match[1]).toFixed(1)} 秒，${action[match[2]]||'执行中间阶段'}`;
    }
  }
  if (item.sampleApproachLog && record.status==='initialized_sample_approach') {
    const log=await fetch(root+item.sampleApproachLog,{cache:'no-store'});
    if(log.ok) {
      for(const line of (await log.text()).trim().split('\n').reverse()) {
        try {
          const value=JSON.parse(line);
          if(Number.isFinite(value.time_s)) {
            detail+=`；已记录 ${value.time_s.toFixed(1)} 秒`;
            break;
          }
        } catch { /* Keep the last complete runtime record. */ }
      }
    }
  }
  if (item.nativeExecutionLog && record.status==='waiting_for_run') {
    const log=await fetch(root+item.nativeExecutionLog,{cache:'no-store'});
    if(log.ok) {
      for(const line of (await log.text()).trim().split('\n').reverse()) {
        try {
          const value=JSON.parse(line);
          if(Number.isFinite(value.time_s)) {
            detail=`夹片试验已记录到 ${value.time_s.toFixed(1)} 秒，尚待本轮结果与独立复核`;
            break;
          }
        } catch { /* Preserve the last complete record while the log is written. */ }
      }
    }
  }
  if (item.physicsLog && record.status==='independent_checks') {
    const log=await fetch(root+item.folder+'/'+item.log,{cache:'no-store'});
    if(log.ok) {
      const match=[...(await log.text()).matchAll(/^verify_tool ([\d.]+) wall_s/gm)].at(-1);
      if(match) detail+=`；物理重放已记录到 ${Number(match[1]).toFixed(1)} 秒`;
    }
  }
  if (item.log && (record.status.startsWith('continuous_') || record.status==='runtime')) {
    const log = await fetch(root+item.folder+'/'+item.log,{cache:'no-store'});
    if (log.ok) {
      const lines = (await log.text()).trim().split('\n').reverse();
      for (const line of lines) {
        try {
          const value = JSON.parse(line);
          if (Number.isFinite(value.time_s)) {
            const phase=value.maximum_q_error!==undefined?'原生物理重放':
              (value.motion_clock_s!==undefined ? (value.lift_start_s===null?'接近与闭合夹持':'提起与放回阶段') : (phases[value.phase] || '执行中间阶段'));
            detail += `；已记录到 ${value.time_s.toFixed(1)} 秒，${phase}`;
            break;
          }
        } catch { /* An incomplete log line does not change the last valid state. */ }
      }
    }
  }
  if (item.independentFailureReport && record.status==='independent_checks') {
    const verdict=await fetch(root+item.independentFailureReport,{cache:'no-store'});
    if (verdict.ok && (await verdict.json()).passed===false)
      detail='官方关节速度检查未通过，失败记录保留；其余物理复核仍在完成';
  }
  if (item.executionStopReport && record.status!=='verified_and_rendered') {
    const stop=await fetch(root+item.executionStopReport,{cache:'no-store'});
    if(stop.ok && (await stop.json()).status==='superseded_before_sample_stage')
      detail='此版本已保存部分轨迹并停止，正在修正移动后的夹片交接';
  }
  const row = document.createElement('p');
  const title = document.createElement('strong'); title.textContent=item.name+'：'; row.append(title);
  row.append(document.createTextNode(detail+'。'));
  const link = document.createElement('a'); link.href=root+recordPath; link.textContent='运行记录'; row.append(link);
  if(item.videoFolder && (item.inspectionDiagnostic || item.entryDiagnostic) && record.passed===true) {
    try {
      const response=await fetch(root+item.videoFolder+'/render_receipt.json',{cache:'no-store'});
      if(response.ok) {
        const receipt=await response.json();
        const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(recordText))))
          .map(x=>x.toString(16).padStart(2,'0')).join('');
        if(receipt.independent_review_sha256===digest && receipt.trace_sha256===record.source_trace_sha256 &&
           (!item.entryDiagnostic || (entryControllerDigest && receipt.controller_review_sha256===entryControllerDigest)) &&
           receipt.original_complete_room===true && receipt.overlays===false && receipt.physics_interpolation===false) {
          for(const [file,label] of [['overview.mp4','全身短片'],['contact.mp4','持镊近景']]) {
            if(!receipt.outputs?.[file]) continue;
            const video=document.createElement('a');video.href=root+item.videoFolder+'/'+file;
            video.textContent=label;row.append(document.createTextNode(' · '),video);
          }
        }
      }
    } catch { /* A missing or mismatched receipt cannot publish a video link. */ }
  }
  return row;
}
async function refresh() {
  const results = await Promise.allSettled(pipelines.map(load));
  const fragment = document.createDocumentFragment();
  results.forEach((result,i)=>{
    if(result.status==='fulfilled') fragment.append(result.value);
    else {const p=document.createElement('p');p.textContent=pipelines[i].name+'：暂时无法读取记录。';fragment.append(p);}
  });
  const note=document.createElement('p');note.className='note';
  note.textContent='以上为文件中的最新执行记录，每 15 秒读取一次；子流程完成不代表完整实验通过。';
  fragment.append(note);container.replaceChildren(fragment);
  setTimeout(refresh,15000);
}
refresh();
