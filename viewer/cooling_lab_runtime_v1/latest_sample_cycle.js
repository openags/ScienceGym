const base = '../../simulation/g1_cooling_demo/analysis/';
const run = 'measurement_flat_opened_sample_cycle_04';
const preview = `${run}_preview02`;
const video = `${run}_video02`;
const host = document.getElementById('latest-sample-cycle');
let displayed = null;

async function read(path) {
  const response = await fetch(base + path, {cache: 'no-store'});
  return response.ok ? response.json() : null;
}

async function refresh() {
  const results = await Promise.allSettled([
    read(`${run}/review.json`), read(`${run}/physical_review.json`),
    read(`${video}/pipeline.json`), read(`${preview}/render_receipt.json`),
  ]);
  const [runtime, physics, pipeline, stills] = results.map(r => r.status === 'fulfilled' ? r.value : null);
  if (!runtime?.passed_runtime_diagnostic || !stills) return;
  const ready = physics?.passed === true && pipeline?.status === 'verified_component_video_complete';
  const state = ready ? 'video' : physics?.passed === false ? 'review_failed' : physics?.passed ? 'rendering' : 'reviewing';
  if (state === displayed) return;
  displayed = state;
  host.replaceChildren();
  const title = document.createElement('h3');
  title.textContent = '最新取放记录 · 夹起、抬升、放回与撤镊';
  const caption = document.createElement('p');
  caption.textContent = `本段 ${runtime.simulated_seconds.toFixed(2)} 秒。样片抬高 ${(runtime.sample_cycle.peak_lift_m * 1000).toFixed(2)} 毫米，放回偏差 ${(runtime.sample_cycle.final_position_error_m * 1000).toFixed(3)} 毫米。` +
    (ready ? '运行与独立复验通过，下面是原始轨迹录像。' : state === 'review_failed' ? '独立复验未通过，保留下方运行帧供检查。' : state === 'rendering' ? '独立复验通过，正在生成录像。' : '运行及控制指令重放通过，独立物理复验进行中；下方为实际运行帧。') +
    '这是单独初始化的取放片段，尚未完成整篇论文的连续实验。';
  host.append(title, caption);
  const gallery = document.createElement('div');
  gallery.style.cssText = 'display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px';
  for (const [view, label] of [['overview', '原实验室中的 G1 与工作台'], ['contact', '原铜片、镊尖和玻璃支撑近景']]) {
    const figure = document.createElement('figure'); figure.style.margin = '0';
    const media = document.createElement(ready ? 'video' : 'img');
    media.style.cssText = 'display:block;width:100%;border-radius:6px';
    if (ready) {
      media.controls = true; media.preload = 'metadata'; media.playsInline = true;
      media.src = base + `${video}/${view}.mp4`;
      media.poster = base + `${preview}/${view}_0780.png`;
    } else {
      media.src = base + `${preview}/${view}_0780.png`; media.alt = label;
    }
    const text = document.createElement('figcaption'); text.textContent = label;
    figure.append(media, text); gallery.append(figure);
  }
  const links = document.createElement('div'); links.className = 'links';
  for (const [label, path] of [['运行记录', `${run}/review.json`], ['独立复验进展', 'measurement_flat_opened_sample_delivery_04/pipeline.json']]) {
    const link = document.createElement('a'); link.textContent = label; link.href = base + path; links.append(link);
  }
  host.append(gallery, links);
}

refresh();
setInterval(refresh, 30000);
