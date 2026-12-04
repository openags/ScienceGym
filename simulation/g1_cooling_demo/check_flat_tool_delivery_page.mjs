// Exercise the real localhost evidence gate. This is not browser layout testing.
import fs from 'node:fs/promises';
import vm from 'node:vm';
import crypto from 'node:crypto';
import path from 'node:path';
import {fileURLToPath} from 'node:url';

const here=path.dirname(fileURLToPath(import.meta.url));
const source=await fs.readFile(path.resolve(here,'../../viewer/cooling_lab_runtime_v1/latest_videos.js'),'utf8');
const base='http://127.0.0.1:8769/viewer/cooling_lab_runtime_v1/';
const [output,selection='tool']=process.argv.slice(2);
if(!output)throw Error('Output directory required');
if(!['tool','route'].includes(selection))throw Error('Selection must be tool or route');
const entryId=selection==='route'?'flat-tool-work-stance':'flat-tool-pickup';
const run=selection==='route'?'measurement_flat_pickup_work_stance_09':'measurement_flat_tool_stroke_05';
class Element {constructor(tag){this.tag=tag;this.children=[];}append(...items){this.children.push(...items);}}
async function evaluate(tamper) {
  const context=vm.createContext({document:{getElementById:()=>new Element('container'),createElement:tag=>new Element(tag)},
    crypto:crypto.webcrypto,TextDecoder,Uint8Array,setTimeout:()=>{},fetch:async (url,options)=>{
      const response=await fetch(new URL(url,base),options);
      if(tamper && url.endsWith(tamper)) {
        const changed=await response.json();changed.tampered=true;
        return new Response(JSON.stringify(changed));
      }
      return response;
    }});
  return vm.runInContext(source.replace(/refresh\(\);\s*$/,'')+
    '; entry(runs.find(item=>item.id==='+JSON.stringify(entryId)+'));',context);
}
const section=await evaluate();
const checks={verified_component_video_visible:section.id===entryId};
const evidence=['physical_review.json','controller_replay.json','source_limit_review.json'].map(name=>run+'/'+name);
if(selection==='tool')evidence.push('measurement_flat_tool_actuation_05/review.json');
for(const suffix of evidence) {
  let rejected=false;
  try {await evaluate(suffix);}catch {rejected=true;}
  checks['changed_'+suffix.split('/')[0]+'_'+path.basename(suffix)+'_rejected']=rejected;
}
const videoBase=new URL('../../simulation/g1_cooling_demo/analysis/'+run+'/',base);
const receipt=await (await fetch(new URL('render_receipt.json',videoBase))).json();
for(const name of ['overview.mp4','contact.mp4']) {
  const response=await fetch(new URL(name,videoBase));
  const bytes=await response.arrayBuffer();
  checks[name+'_http_and_hash']=response.ok && crypto.createHash('sha256').update(new Uint8Array(bytes)).digest('hex')===receipt.outputs[name];
}
checks.clean_recorded_rendering=receipt.overlays===false && receipt.physics_interpolation===false;
if(!Object.values(checks).every(Boolean))throw Error('Delivery checks failed: '+JSON.stringify(checks));
const report={scope:'Real localhost frontend evidence checks with a minimal DOM; no browser layout qualification.',
  passed:true,checks,selection,video:section.children.find(e=>e.tag==='video').src,
  frontend_sha256:crypto.createHash('sha256').update(source).digest('hex'),
  recorded_duration_s:receipt.recorded_duration_s,complete_demo_qualified:false};
await fs.mkdir(output);await fs.copyFile(fileURLToPath(import.meta.url),path.join(output,'check.mjs'));
await fs.writeFile(path.join(output,'review.json'),JSON.stringify(report,null,2)+'\n');
console.log(JSON.stringify(report));
