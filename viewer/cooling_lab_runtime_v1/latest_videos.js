// Show completed, independently reviewed runs as their pipelines finish.
// Keep existing video elements intact while polling so playback is uninterrupted.
const root = '../../simulation/g1_cooling_demo/analysis/';
const runs = [
  {id:'flat-tool-continuous-sample',kind:'pickup',run:'measurement_flat_active_chain_candidate_10',
    pipeline:'measurement_flat_active_chain_delivery_10',
    title:'连续取镊 → 跨工位 → 张镊与观察 → 夹样与归位',
    scope:'仅在本次连续运行的物理、控制器、电机检查及录像全部通过后显示。夹样阶段显式采用 12.5 微秒步长与视觉抬升判断；仍须接入背景、样品测量和清理。'},
  {id:'flat-tool-work-stance',kind:'pickup',run:'measurement_flat_pickup_work_stance_09',
    pipeline:'measurement_flat_pickup_work_stance_09_delivery',
    title:'完整器材场景：视觉取平头镊子 → 跨工位移动 → 工作姿态',
    scope:'仅在本轮独立物理、控制器及官方电机限值检查通过后显示。使用新工具自身的握持参数，原场景对象保持连续；此段尚未取样片，不计完整实验。'},
  {id:'flat-tool-pickup', kind:'tool', run:'measurement_flat_tool_stroke_05',
    pipeline:'measurement_flat_tool_delivery_05',actuation:'measurement_flat_tool_actuation_05',
    title:'完整器材场景：视觉取平头镊子 → 开合 → 放回托盘',
    scope:'只有本轮独立物理、隔离控制器、官方电机限值及真实镊尖开合检查全部通过才显示。此段仅验证新工具操作，尚未取样片，不计完整实验。'},
  {id:'apparatus-pen-pickup', kind:'pen', run:'measurement_apparatus_pen_pickup_02',
    pipeline:'measurement_apparatus_pen_pickup_delivery_02',
    replay:'measurement_apparatus_pen_pickup_replay_02',video:'measurement_apparatus_pen_pickup_video_02',
    title:'新增器材场景：取起吸笔 → 抬升 → 放回停放座 → 松手',
    scope:'候选 08 的器材初始状态保持一致，吸笔与停放座均自由受力，吸力始终关闭。机器人初始已在笔旁，使用自身根部真值辅助平衡；不计自主走近、换工具、样片搬运或完整实验。'},
  {id:'fresh-pickup-work-stance', kind:'pickup', run:'measurement_pickup_work_stance_02',
    pipeline:'measurement_pickup_work_stance_delivery_02',
    title:'连续取镊 → 穿过实验室 → 检查工具 → 调整工作姿态',
    scope:'从原始台面拾取开始，在同一场景中连续执行；仅在物理、控制器和官方电机检查及录像全部完成后开放。本段止于工作姿态，尚未取样片。'},
  {id:'retained-copper-return', kind:'retained_specimen', run:'measurement_retained_specimen_19',
    pipeline:'measurement_retained_specimen_delivery_19',
    replay:'measurement_retained_specimen_replay_19',video:'measurement_retained_specimen_video_19',
    controller:'measurement_retained_rim_controller_replay_19/review.json',
    title:'实际持镊状态下：夹起原铜片 → 观察调平 → 放回 → 松开撤出',
    scope:'54 秒连续样片取放；初态保留已记录的工具握持和形变。仅在独立物理与控制重放通过后开放，不计此前取镊、移动的连续性，也不计完整实验。'},
  {id:'fresh-pickup-corridor', kind:'pickup', run:'measurement_pickup_inspection_03',
    pipeline:'measurement_pickup_inspection_delivery_04/postprocess',physicsReport:'physical_review_frozen_camera.json',
    title:'6 分 2.6 秒连续操作：视觉取镊 → 穿过实验室 → 到位检查',
    scope:'49 项独立物理检查、控制器重放和官方电机限值检查通过。从原始台面拾取开始，连续跨工位移动和检查，无状态重置。结束仍持工具，样片操作和完整实验尚未接通。'},
  {id:'observed-rim-hover', kind:'payload', run:'measurement_observed_rim_hover_01',
    pipeline:'measurement_observed_rim_hover_delivery_01',
    replay:'measurement_observed_rim_hover_replay_01',video:'measurement_observed_rim_hover_video_01',
    title:'保留实际握持 → 按先前观测接近铜片外缘',
    scope:'23 项独立检查通过；保留此前工具形变，按已观测的样品和两侧镊尖位置移动。止于无接触悬停，尚未完成样片夹取。'},
  {id:'materials-work-approach', kind:'payload', run:'measurement_materials_work_approach_08',
    pipeline:'measurement_materials_work_approach_delivery_08',
    replay:'measurement_materials_work_approach_replay_08',video:'measurement_materials_work_approach_video_08',
    title:'持镊进入材料台工作姿态',
    scope:'使用头部深度、编码器和 IMU 控制；初态来自已验证的持工具状态。未与台面拾取串成同一次运行，也不计样片操作。'},
  {id:'materials-inspection', kind:'payload', run:'measurement_materials_inspection_02',
    pipeline:'measurement_materials_inspection_delivery_02',
    replay:'measurement_materials_inspection_replay_02',video:'measurement_materials_inspection_video_02',
    title:'到站持镊状态 → 移动手臂 → 转动工具观察',
    scope:'从已验证到站录像的保留状态初始化，保留握持与工具变形；用相机、编码器和 IMU 控制手臂。尚未与此前行走连续执行，也未开始夹取样片。'},
  {id:'materials-arrival', kind:'payload', run:'measurement_materials_arrival_01',
    pipeline:'measurement_materials_arrival_delivery_01/postprocess',
    replay:'measurement_materials_arrival_replay_01',video:'measurement_materials_arrival_video_01',
    title:'携物到站 → 头部深度定位 → 小步靠近材料台',
    scope:'从已验证路线末端持镊状态开始；用头部深度、编码器、IMU与公开地图控制。不计此前拾取和长路线的连续执行或完整实验。'},
  {id:'coupon-flip-sensors', kind:'specimen', run:'measurement_coupon_flip_g1_08',
    pipeline:'measurement_coupon_flip_g1_delivery_depth_08',
    replay:'measurement_coupon_flip_g1_depth_review_08',video:'measurement_coupon_flip_g1_video_depth_08',
    title:'相机与自身传感器定位：夹取原始样片 → 翻面 → 放置与撤出',
    scope:'初态已持镊、两片玻璃预置、初始位置已知；运行时用头部深度、编码器和 IMU 估计身体位置。本段不计工具拾取、玻璃摆放或完整实验。'},
  {id:'carrying-stops', kind:'payload', run:'measurement_groot_coarse_route_07',
    pipeline:'measurement_groot_coarse_route_delivery_07',
    replay:'measurement_groot_coarse_route_replay_07',video:'measurement_groot_coarse_route_video_07',
    title:'G1 持镊后退 → 转向 → 横移 → 三次停靠',
    scope:'使用官方 GR00T 行走和电机平衡接管；20 项独立检查通过。初态已持镊，尚不计工具拾取、长距离跨工位到位或完整实验。'},
  {id:'full-corridor', kind:'payload', run:'measurement_groot_full_corridor_01',
    pipeline:'measurement_groot_full_corridor_delivery_01',
    replay:'measurement_groot_full_corridor_replay_01',video:'measurement_groot_full_corridor_video_01',
    title:'G1 持镊离开 FTIR → 沿实验室通道移动 → 到达材料区',
    scope:'同一场景连续行走与停靠；初态已持镊，初始位置已知。只计粗略路线到达，尚不计材料台视觉定位、样片操作或完整实验。'},
  {id:'vacuum-pen-suction', kind:'pen_suction', run:'measurement_vacuum_pen_suction_g1_13',
    pipeline:'measurement_vacuum_pen_suction_g1_delivery_13',
    replay:'measurement_vacuum_pen_suction_g1_replay_13',video:'measurement_vacuum_pen_suction_g1_video_13',
    title:'G1 双手操作吸笔 → 提起样片 → 放回与释放',
    scope:'样片预置在测量口，手已接近吸笔；使用有限接触吸力的外部操作模型，参数未做实物标定。本段不计原始样片准备、跨工位运输或完整实验。'},
  {id:'coupon-flip', kind:'specimen', run:'measurement_coupon_flip_g1_04',
    pipeline:'measurement_coupon_flip_g1_delivery_04',
    replay:'measurement_coupon_flip_g1_replay_04',video:'measurement_coupon_flip_g1_video_04',
    title:'原始台面样片夹取 → 翻面 → 放置与撤出',
    scope:'同一物理状态连续执行；初态已持镊，两片普通支撑玻璃预先摆放，使用自身位置真值辅助平衡。本段不计工具拾取、支撑玻璃摆放或完整实验。'},
  {id:'vacuum-pen-button', kind:'pen_button', run:'measurement_vacuum_pen_button_g1_04',
    pipeline:'measurement_vacuum_pen_button_g1_delivery_04',
    replay:'measurement_vacuum_pen_button_g1_replay_04',video:'measurement_vacuum_pen_button_g1_video_04',
    title:'G1 右手持吸笔 → 左手按下按钮 → 松开与退出',
    scope:'原完整实验室中的双手接触操作，23 项独立检查通过。工具与手从预设接近状态开始；本段尚未吸起样片，不计完整实验。'},
  {id:'fresh-pickup-groot', kind:'pickup', run:'measurement_pickup_groot_transport_05',
    pipeline:'measurement_pickup_groot_transport_postprocess_05',
    title:'台面视觉取镊 → 持物姿态 → 官方 GR00T 行走',
    scope:'从台面拾取开始，使用同一场景和同一控制器进程。结束时仍持工具，不计样片操作或工具归还。'},
  {id:'vacuum-pen-pickup', kind:'pen', run:'measurement_vacuum_pen_whole_g1_07',
    pipeline:'measurement_vacuum_pen_whole_g1_delivery_07',
    replay:'measurement_vacuum_pen_whole_g1_replay_07',video:'measurement_vacuum_pen_whole_g1_video_07',
    title:'G1 三指取起吸笔 → 悬空保持 → 对准支架 → 放回与松手',
    scope:'原完整实验室中的自由 G1，仅用自身电机和真实接触；手已在工具附近，支架为未验收的自制候选。使用自身位置真值辅助平衡，不计视觉接近、按钮、样片操作或完整实验。'},
  {id:'fresh-pickup-route', kind:'pickup', run:'measurement_pickup_transport_02',
    pipeline:'measurement_pickup_transport_postprocess_02',
    presentation:'measurement_pickup_transport_presentation_03',
    title:'台面视觉取镊 → 携物后退、转向与侧移',
    scope:'连续记录真实拾取及携物路线。结束时仍持工具，后续跨工位、暂存和归还尚未完成。'},
  {id:'prepared-background', kind:'reference', run:'measurement_reference_background_sequence_05',
    pipeline:'measurement_reference_background_delivery_05/postprocess',
    replay:'measurement_reference_background_replay_05', video:'measurement_reference_background_video_05',
    title:'开盖 → 安装参考件 → 关闭样品仓 → 行走与背景采集',
    scope:'同一次运行完成参考件准备和模拟仪器的背景流程；不生成科学光谱，尚不包含白色样片测量。'},
  {id:'background-return', kind:'reference', run:'measurement_reference_background_return_07',
    pipeline:'measurement_reference_background_return_delivery_07/postprocess',
    replay:'measurement_reference_background_return_replay_07', video:'measurement_reference_background_return_video_07',
    title:'背景流程 → 返回样品仓 → 重新开盖 → 参考件归还',
    scope:'前段从原始初态原生重放电机指令，后段在同一个物理状态上实时控制；不计新的自主前段执行或白色样片测量。'}
];
const container = document.getElementById('latest-continuous-videos');
async function json(path, expectedHash) {
  const response = await fetch(root+path,{cache:'no-store'});
  if (!response.ok) throw new Error('Evidence unavailable');
  const bytes = await response.arrayBuffer();
  if (expectedHash) {
    const hash = [...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))]
      .map(value=>value.toString(16).padStart(2,'0')).join('');
    if (hash!==expectedHash) throw new Error('Evidence changed');
  }
  return JSON.parse(new TextDecoder().decode(bytes));
}
function requireEvidence(condition) {if (!condition) throw new Error('Evidence not complete');}
async function entry(item) {
  const pipeline = await json(item.pipeline+'/pipeline.json');
  requireEvidence(pipeline.status==='verified_and_rendered');
  const contract = await json(item.run+(item.kind.startsWith('pen')?'/review.json':'/contract.json'));
  const pickup = item.kind==='pickup' || item.kind==='tool';
  const report = await json(item.run+(pickup?'/result.json':'/review.json'));
  const receipt = await json((item.video||item.run)+'/render_receipt.json',pipeline.render_receipt_sha256);
  requireEvidence(receipt.trace_sha256===report.trace_sha256 &&
    receipt.world_sha256===(contract.world_sha256||contract.model_sha256));
  requireEvidence(receipt.outputs['overview.mp4'] && receipt.outputs['contact.mp4']);
  let checks, reviewPath;
  if (pickup) {
    const physicsReport=item.physicsReport||'physical_review.json';
    const stages={[physicsReport]:'physics','controller_replay.json':'controller','source_limit_review.json':'source_limits'};
    const reports = await Promise.all([physicsReport,'controller_replay.json','source_limit_review.json'].map(name=>{
      const recorded=pipeline.commands.find(command=>command.report_sha256 &&
        command.stage===stages[name]);
      requireEvidence(recorded && pipeline.checks[name]===true);
      return json(item.run+'/'+name,recorded.report_sha256);
    }));
    requireEvidence(report.failure===null && reports.every(value=>value.passed===true));
    requireEvidence(reports[0].source_trace_sha256===report.trace_sha256 && reports[2].trace_sha256===report.trace_sha256);
    requireEvidence(reports[0].source_model_sha256===receipt.world_sha256 && reports[2].world_sha256===receipt.world_sha256);
    if (item.kind==='tool') {
      const recorded=pipeline.commands.find(command=>command.stage==='tool_actuation');
      requireEvidence(recorded && recorded.exit_code===0 && pipeline.checks.tool_actuation===true);
      const stroke=await json(item.actuation+'/review.json',recorded.report_sha256);
      requireEvidence(stroke.passed_recorded_tool_stroke===true &&
        Object.values(stroke.checks).every(value=>value===true) && stroke.material_tip_measurement &&
        stroke.source_trace_sha256===report.trace_sha256 && stroke.source_contract_sha256===report.contract_sha256);
    }
    checks=reports[0].checks;reviewPath=item.run+'/'+physicsReport;
  } else {
    const review=await json(item.replay+'/review.json',pipeline.independent_review_sha256);
    requireEvidence(item.kind==='pen_suction'
      ? report.passed_development_suction_cycle===true && review.passed_independent_suction_cycle===true
      : item.kind==='specimen'
      ? report.passed_full_body_development_probe===true && review.passed_independent_full_body_probe===true
      : item.kind==='pen_button'
      ? report.passed_development_button===true && review.passed_independent_button===true
      : item.kind==='pen'
      ? report.passed_development_component===true && review.passed_independent_full_body_probe===true
      : item.kind==='payload'
      ? report.passed_development_diagnostic===true && review.passed_independent_payload===true
      : item.kind==='retained_specimen'
      ? report.passed_development_diagnostic===true && review.passed_independent_retained_specimen===true
      : report.passed_development_diagnostic===true && review.passed_independent_cover_reference===true);
    if (item.controller) {
      const control=await json(item.controller);
      requireEvidence(control.passed===true && control.source_trace_sha256===report.trace_sha256 &&
        control.source_contract_sha256===report.contract_sha256);
    }
    requireEvidence(review.source_trace_sha256===report.trace_sha256 && review.source_world_sha256===receipt.world_sha256);
    checks=review.checks;reviewPath=item.replay+'/review.json';
  }
  requireEvidence(checks && Object.values(checks).every(value=>value===true));
  let overviewFolder=item.video||item.run;
  if (item.presentation) {
    try {
      const review=await json(item.presentation+'/presentation_review.json');
      requireEvidence(review.passed===true && review.source_render_receipt_sha256===pipeline.render_receipt_sha256);
      const alternate=await json(item.presentation+'/render_receipt.json',review.render_receipt_sha256);
      requireEvidence(alternate.trace_sha256===receipt.trace_sha256 && alternate.world_sha256===receipt.world_sha256 &&
        alternate.movie===true && alternate.overlays===false && alternate.physics_interpolation===false &&
        alternate.outputs['overview.mp4']===review.video_sha256);
      overviewFolder=item.presentation;
    } catch { /* Keep the original verified video until the new camera is checked. */ }
  }
  const section=document.createElement('section');section.id=item.id;
  const title=document.createElement('h3');title.textContent=item.title;
  const description=document.createElement('p');
  description.textContent=`${report.simulated_seconds.toFixed(2)} 秒连续记录，${Object.keys(checks).length} 项独立物理检查通过。${item.scope}`;
  const video=document.createElement('video');video.controls=true;video.playsInline=true;video.preload='metadata';
  video.src=root+overviewFolder+'/overview.mp4';
  video.poster=root+overviewFolder+(pickup?'/overview_initial.png':'/overview_0000.png');
  const links=document.createElement('div');links.className='links';
  for (const [label,path] of [['下载连续录像',overviewFolder+'/overview.mp4'],
    ['接触近景',(item.video||item.run)+'/contact.mp4'],['独立检查',reviewPath]]) {
    const link=document.createElement('a');link.href=root+path;link.textContent=label;links.append(link);
  }
  section.append(title,description,video,links);return section;
}
async function refresh() {
  const missing=runs.filter(item=>!document.getElementById(item.id));
  const results=await Promise.allSettled(missing.map(entry));
  results.forEach(result=>{if(result.status==='fulfilled')container.append(result.value);});
  if (runs.some(item=>!document.getElementById(item.id))) setTimeout(refresh,15000);
}
refresh();
