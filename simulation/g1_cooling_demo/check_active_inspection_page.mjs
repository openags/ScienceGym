// Check actual localhost diagnostic links, including mismatched evidence.
import fs from 'node:fs/promises';
import vm from 'node:vm';
import crypto from 'node:crypto';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const here=path.dirname(fileURLToPath(import.meta.url));
const source=await fs.readFile(path.resolve(here,'../../viewer/cooling_lab_runtime_v1/live_progress.js'),'utf8');
const base='http://127.0.0.1:8769/viewer/cooling_lab_runtime_v1/';
const [output]=process.argv.slice(2);
if(!output)throw Error('Output directory required');
class Element {constructor(tag){this.tag=tag;this.children=[];}append(...items){this.children.push(...items);}}
async function evaluate(selection,tamper) {
  const context=vm.createContext({document:{getElementById:()=>new Element('container'),
    createElement:tag=>new Element(tag),createTextNode:text=>({textContent:text})},
    crypto:crypto.webcrypto,TextEncoder,Uint8Array,setTimeout:()=>{},fetch:async (url,options)=>{
      const response=await fetch(new URL(url,base),options);
      if(tamper && url.endsWith(tamper.file)) {
        const changed=await response.json();tamper.change(changed);
        return new Response(JSON.stringify(changed));
      }
      return response;
    }});
  return vm.runInContext(source.replace(/refresh\(\);\s*$/,'')+
    '; load(pipelines.find(item=>'+selection+'));',context);
}
const videoLinks=row=>row.children.filter(e=>e.tag==='a' && e.href.endsWith('.mp4'));
const row=await evaluate('item.inspectionDiagnostic');
const checks={verified_initialization_video_links:videoLinks(row).length===2};
const entry=await evaluate('item.entryDiagnostic');
checks.verified_entry_video_links=videoLinks(entry).length===2;
checks.entry_keeps_initialization_scope=entry.children.some(e=>e.textContent?.includes('仍须从原初态验证前后衔接'));
for(const [name,file,change] of [
  ['entry_changed_physics_rejected','measurement_flat_arrival_tuck_02/physical_review.json',d=>{d.tampered=true;}],
  ['entry_changed_controller_rejected','measurement_flat_arrival_tuck_02/controller_replay.json',d=>{d.tampered=true;}],
  ['entry_failed_controller_rejected','measurement_flat_arrival_tuck_02/controller_replay.json',d=>{d.passed=false;}],
  ['entry_wrong_trace_rejected','measurement_flat_arrival_tuck_video_02/render_receipt.json',d=>{d.trace_sha256='changed';}]
]) checks[name]=videoLinks(await evaluate('item.entryDiagnostic',{file,change})).length===0;
for(const [name,file,change] of [
  ['changed_independent_review_rejected','measurement_flat_active_inspection_01/physical_review.json',d=>{d.tampered=true;}],
  ['changed_trace_receipt_rejected','measurement_flat_active_inspection_video_02/render_receipt.json',d=>{d.trace_sha256='changed';}],
  ['overlaid_render_rejected','measurement_flat_active_inspection_video_02/render_receipt.json',d=>{d.overlays=true;}]
]) checks[name]=videoLinks(await evaluate('item.inspectionDiagnostic',{file,change})).length===0;
const observation=await evaluate('item.surfaceDiagnostic');
checks.observation_still_scoped_to_single_frame=observation.children.some(e=>e.textContent?.includes('本帧')) &&
  observation.children.some(e=>e.textContent?.includes('尚未证明夹取样片成功'));
const route=await evaluate('item.folder==="measurement_flat_lateral_carry_advance_08"');
const routeRecord=await (await fetch(new URL('../../simulation/g1_cooling_demo/analysis/measurement_flat_lateral_carry_advance_08/pipeline.json',base))).json();
checks.fresh_corridor_terminal_state_matches=routeRecord.status==='failed'
  ? route.children.some(e=>e.textContent?.includes('失败')) && !route.children.some(e=>e.textContent?.includes('尚待本轮结果'))
  : route.children.some(e=>e.textContent?.includes('最近记录'));
const failedSample=await evaluate('item.folder==="measurement_flat_active_sample_advance_01"');
checks.failed_sample_not_displayed_as_running=failedSample.children.some(e=>e.textContent?.includes('失败')) &&
  !failedSample.children.some(e=>e.textContent?.includes('已记录到'));
const failedBalanced=await evaluate('item.folder==="measurement_flat_active_sample_advance_04"');
checks.failed_balanced_grip_not_displayed_as_running=failedBalanced.children.some(e=>e.textContent?.includes('失败')) &&
  !failedBalanced.children.some(e=>e.textContent?.includes('已记录到'));
const centered=await evaluate('item.folder==="measurement_flat_centered_sample_advance_01"');
checks.centered_trial_scope_visible=centered.children.some(e=>e.textContent?.includes('单独初始化'));
const centeredFailure=await evaluate('item.folder==="measurement_flat_centered_sample_advance_01"',{
  file:'measurement_flat_centered_sample_advance_01/pipeline.json',change:d=>{d.status='failed';d.failure='fixture';}});
checks.centered_failure_not_displayed_as_running=centeredFailure.children.some(e=>e.textContent?.includes('失败')) &&
  !centeredFailure.children.some(e=>e.textContent?.includes('已记录到'));
const wrench=await evaluate('item.folder==="measurement_flat_wrench_sample_advance_02"');
checks.wrench_failure_not_displayed_as_running=wrench.children.some(e=>e.textContent?.includes('失败')) &&
  !wrench.children.some(e=>e.textContent?.includes('已记录到'));
const arrived=await evaluate('item.folder==="measurement_flat_active_inspection_10"');
checks.arrived_inspection_keeps_initialization_scope=arrived.children.some(e=>e.textContent?.includes('初始化')) &&
  arrived.children.some(e=>e.textContent?.includes('不计此前路线或样片操作通过'));
const arrivedSurface=await evaluate('item.folder==="measurement_flat_active_inspection_observation_10_surfaces"');
checks.arrived_surface_is_not_sample_success=arrivedSurface.children.some(e=>e.textContent?.includes('本帧')) &&
  arrivedSurface.children.some(e=>e.textContent?.includes('尚未证明夹取样片成功'));
const folder=new URL('../../simulation/g1_cooling_demo/analysis/measurement_flat_active_inspection_video_02/',base);
const receipt=await (await fetch(new URL('render_receipt.json',folder))).json();
for(const name of ['overview.mp4','contact.mp4']) {
  const response=await fetch(new URL(name,folder));const bytes=await response.arrayBuffer();
  checks[name+'_http_and_hash']=response.ok && crypto.createHash('sha256').update(new Uint8Array(bytes)).digest('hex')===receipt.outputs[name];
}
const entryFolder=new URL('../../simulation/g1_cooling_demo/analysis/measurement_flat_arrival_tuck_video_02/',base);
const entryReceipt=await (await fetch(new URL('render_receipt.json',entryFolder))).json();
for(const name of ['overview.mp4','contact.mp4']) {
  const response=await fetch(new URL(name,entryFolder));const bytes=await response.arrayBuffer();
  checks['entry_'+name+'_http_and_hash']=response.ok && crypto.createHash('sha256').update(new Uint8Array(bytes)).digest('hex')===entryReceipt.outputs[name];
}
if(!Object.values(checks).every(Boolean))throw Error('Evidence checks failed: '+JSON.stringify(checks));
const report={scope:'Real localhost diagnostic evidence and video checks with a minimal DOM; no browser layout qualification.',
  passed:true,checks,frontend_sha256:crypto.createHash('sha256').update(source).digest('hex'),
  source_receipt_sha256:crypto.createHash('sha256').update(await fs.readFile(path.join(here,'analysis/measurement_flat_active_inspection_video_02/render_receipt.json'))).digest('hex'),
  complete_demo_qualified:false};
await fs.mkdir(output);await fs.copyFile(fileURLToPath(import.meta.url),path.join(output,'check.mjs'));
await fs.writeFile(path.join(output,'review.json'),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report));
