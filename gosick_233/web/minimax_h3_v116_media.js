// Non-destructive asset editor. Only v1.16 calls this module.
import { closeOnOutsideClick } from './minimax_h3_v116_dialog.js';

let activeClose = null;
const copy = value => JSON.parse(JSON.stringify(value));
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));
const url = asset => `/view?${new URLSearchParams({filename: asset.filename, subfolder: asset.subfolder || '', type: 'input'})}`;

async function request(endpoint, body) {
  const response = await fetch(`/minimax_h3/v116/media/${endpoint}`, {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok || !data.ok) throw new Error(data.error || '素材处理失败');
  return data;
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

async function saveVideoFrame(video, info, filename) {
  video.pause();
  const canvas = element('canvas');
  canvas.width = info.width;
  canvas.height = info.height;
  canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
  const name = `${filename.replace(/\.[^.]+$/, '')}_${Math.round(video.currentTime * 1000)}ms.png`;
  // Desktop handles ordinary downloads with its native Save As dialog.
  const picker = !window.__comfyDesktop2 && typeof window.showSaveFilePicker === 'function';
  const handle = picker ? await window.showSaveFilePicker({
    suggestedName: name,
    types: [{description: 'PNG 图片', accept: {'image/png': ['.png']}}],
  }) : null;
  const png = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
  if (!png) throw new Error('无法导出当前帧');
  if (handle) {
    const file = await handle.createWritable();
    await file.write(png);
    await file.close();
    return '已保存原尺寸 PNG。';
  }
  const link = element('a');
  link.href = URL.createObjectURL(png);
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  return '已打开 PNG 下载。';
}

function styles() {
  if (document.getElementById('h3-v116-media-style')) return;
  const style = element('style');
  style.id = 'h3-v116-media-style';
  style.textContent = `
    .h3-v116-media-dialog{--ed-bg:#101b20;--ed-fg:#e9f5f8;--ed-muted:#b2c6cd;--ed-line:#47616b;--ed-accent:#67e8f9;box-sizing:border-box;width:min(1100px,calc(100vw - 32px));max-height:calc(100dvh - 32px);padding:20px;border:1px solid var(--ed-line);border-radius:14px;background:var(--ed-bg);color:var(--ed-fg);font:14px/1.5 system-ui,sans-serif;overflow:auto}
    .h3-v116-media-dialog::backdrop{background:#02090dcc}
    .h3-v116-media-dialog:has(video){padding-block:12px}
    .h3-v116-media-dialog *{box-sizing:border-box}
    .h3-v116-media-dialog h2{font-size:20px;margin:0}.h3-v116-media-dialog header{display:flex;gap:16px;justify-content:space-between;align-items:center;margin-bottom:8px}
    .h3-v116-media-dialog button{padding:9px 14px;min-height:40px;border:1px solid var(--ed-line);border-radius:7px;background:#20343c;color:var(--ed-fg);cursor:pointer;transition:background .15s}.h3-v116-media-dialog button:hover{background:#304c57}.h3-v116-media-dialog button:disabled{opacity:.5;cursor:wait}
    .h3-v116-media-dialog button.primary{background:var(--ed-accent);color:#082027;border-color:var(--ed-accent);font-weight:650}
    .h3-v116-media-dialog :focus-visible{outline:2px solid var(--ed-accent);outline-offset:3px}
    .h3-v116-media-meta{color:var(--ed-muted);overflow-wrap:anywhere;margin-bottom:12px}
    .h3-v116-media-stage{display:flex;justify-content:center;align-items:center;min-height:150px;border-radius:8px;padding:8px;background:#050c10;border:1px solid var(--ed-line);overflow:hidden}
    .h3-v116-media-image-wrap{position:relative;display:inline-flex;max-width:100%;touch-action:none;overflow:hidden;cursor:crosshair;user-select:none}
    .h3-v116-media-image-wrap img{display:block;width:100%;height:auto;max-height:52vh;object-fit:contain;pointer-events:none}
    .h3-v116-media-crop{position:absolute;border:2px solid var(--ed-accent);box-shadow:0 0 0 3000px #0008;cursor:move;touch-action:none}
    .h3-v116-media-crop-handle{position:absolute;width:14px;height:14px;background:var(--ed-accent);border:2px solid #07252e;border-radius:2px}
    .h3-v116-media-crop-handle[data-handle=nw]{left:-7px;top:-7px;cursor:nwse-resize}.h3-v116-media-crop-handle[data-handle=ne]{right:-7px;top:-7px;cursor:nesw-resize}.h3-v116-media-crop-handle[data-handle=sw]{left:-7px;bottom:-7px;cursor:nesw-resize}.h3-v116-media-crop-handle[data-handle=se]{right:-7px;bottom:-7px;cursor:nwse-resize}
    .h3-v116-media-stage video{display:block;width:80%;max-height:41.6vh;background:#000}
    .h3-v116-media-fields{display:flex;flex-wrap:wrap;align-items:end;gap:12px;margin:14px 0}.h3-v116-media-fields label{display:flex;flex-direction:column;gap:5px;color:var(--ed-muted);flex:1;min-width:120px}
    .h3-v116-media-dialog input[type=number]{width:100%;padding:8px;min-height:40px;border:1px solid var(--ed-line);border-radius:6px;background:#071217;color:var(--ed-fg);font:inherit}
    .h3-v116-media-duration{display:block;min-height:40px;padding:8px;border:1px solid var(--ed-line);border-radius:6px;background:#071217;color:var(--ed-accent);font:inherit}
    .h3-v116-media-switches{display:flex;flex:0 0 100%;flex-wrap:wrap;gap:0 24px}
    .h3-v116-media-fields .h3-v116-media-switches label{flex-direction:row;align-items:center;flex:0 0 auto;min-height:40px;color:var(--ed-fg)}.h3-v116-media-dialog input[type=checkbox]{width:20px;height:20px;accent-color:var(--ed-accent);cursor:pointer;margin:0 8px 0 0}
    .h3-v116-media-timeline{position:relative;height:46px;margin:16px 12px 8px;border:1px solid var(--ed-line);border-radius:7px;background:repeating-linear-gradient(90deg,#1a2c33 0,#1a2c33 calc(10% - 1px),#49616b calc(10% - 1px),#49616b 10%);touch-action:none;cursor:crosshair}
    .h3-v116-media-selection{position:absolute;top:0;bottom:0;background:#22d3ee35;border-top:2px solid var(--ed-accent);border-bottom:2px solid var(--ed-accent);pointer-events:none}
    .h3-v116-media-time-handle{position:absolute;top:-5px;bottom:-5px;width:18px;transform:translateX(-50%);padding:0!important;min-height:0!important;background:var(--ed-accent)!important;border-color:#05252d!important;cursor:ew-resize!important;touch-action:none}
    .h3-v116-media-cursor{position:absolute;top:0;bottom:0;width:2px;background:#fff;pointer-events:none}
    .h3-v116-media-seek{width:100%;accent-color:var(--ed-accent);cursor:pointer}
    .h3-v116-media-tools,.h3-v116-media-footer{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:12px}.h3-v116-media-footer{justify-content:flex-end;padding-top:12px;border-top:1px solid var(--ed-line)}
    .h3-v116-media-result{color:var(--ed-accent);margin:8px 0}.h3-v116-media-status{margin:8px 0;min-height:22px;color:var(--ed-muted)}.h3-v116-media-status[data-error=true]{color:#fda4af}
    @media(max-width:600px){.h3-v116-media-dialog{padding:12px;width:calc(100vw - 16px);max-height:calc(100dvh - 16px)}.h3-v116-media-fields label{min-width:100px}.h3-v116-media-dialog h2{font-size:17px}}
    @media(prefers-reduced-motion:reduce){.h3-v116-media-dialog button{transition:none}}
  `;
  document.head.append(style);
}

export function openMediaEditor(asset, mediaType, commit, owner, {referenceVideo = false, applyDuration} = {}) {
  if (!['image', 'video'].includes(mediaType)) return;
  activeClose?.();
  styles();
  const original = copy(asset.original || {filename: asset.filename, subfolder: asset.subfolder || '', storage_type: 'input'});
  const snapshot = copy(asset);
  const deferredVideo = mediaType === 'video' && snapshot.edit_pending === true;
  const dialog = element('dialog', 'h3-v116-media-dialog');
  dialog.setAttribute('aria-label', mediaType === 'image' ? '图片裁剪与缩小' : '视频裁剪与缩小');
  const header = element('header');
  const title = element('h2', '', mediaType === 'image' ? '图片 · 裁剪与缩小' : '视频 · 时间裁剪与缩小');
  const closeButton = element('button', '', '关闭');
  header.append(title, closeButton);
  const meta = element('div', 'h3-v116-media-meta', `原素材：${original.filename}`);
  const stage = element('div', 'h3-v116-media-stage');
  const fields = element('div', 'h3-v116-media-fields');
  const result = element('div', 'h3-v116-media-result');
  const status = element('div', 'h3-v116-media-status', '正在读取原素材…');
  status.setAttribute('role', 'status');
  const footer = element('div', 'h3-v116-media-footer');
  const restore = element('button', '', '还原原素材');
  const cancel = element('button', '', '取消');
  const apply = element('button', 'primary', '应用编辑');
  apply.disabled = true;
  restore.disabled = true;
  footer.append(restore, cancel, apply);
  dialog.append(header, meta, stage, fields, result, status, footer);
  let busy = false, closed = false, info, edit, media, update, resetEditor, isOriginalEdit;
  let sourceReady = false;
  const setBusy = value => {
    busy = value;
    for (const control of dialog.querySelectorAll('button,input')) control.disabled = value;
  };
  const close = () => {
    if (busy || closed) return;
    closed = true;
    if (mediaType === 'video' && media) { media.pause(); media.removeAttribute('src'); media.load(); }
    dialog.close(); dialog.remove();
    if (activeClose === close) activeClose = null;
    if (owner?.__h3V116MediaClose === close) delete owner.__h3V116MediaClose;
  };
  activeClose = close;
  if (owner) owner.__h3V116MediaClose = close;
  closeButton.onclick = cancel.onclick = close;
  dialog.addEventListener('cancel', event => { event.preventDefault(); close(); });
  const outsideDialog = event => {
    if (event.target !== dialog) return false;
    const bounds = dialog.getBoundingClientRect();
    return event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom;
  };
  closeOnOutsideClick(dialog, close, outsideDialog);
  restore.onclick = async () => {
    setBusy(true);
    try {
      await commit({...copy(original), id: snapshot.id, media_type: mediaType});
      delete snapshot.edit; delete snapshot.original;
      resetEditor?.();
      setBusy(false);
      status.dataset.error = 'false';
      status.textContent = '已还原原素材，可直接继续裁剪。';
    } catch (error) { status.textContent = error.message; status.dataset.error = 'true'; setBusy(false); }
  };
  const inputs = {};
  const field = (key, label, min, max, step, change) => {
    const labelNode = element('label', '', label);
    const input = element('input');
    input.type = 'number'; input.min = min; input.max = max; input.step = step;
    input.value = edit[key]; input.dataset.field = key;
    input.addEventListener('change', () => {
      const value = Number(input.value);
      if (!Number.isFinite(value) || input.value === '') { update(); return; }
      if (value === edit[key]) return;
      edit[key] = clamp(value, min, max); change?.(key); update();
    });
    labelNode.append(input); fields.append(labelNode); inputs[key] = input;
    return input;
  };
  const fail = error => { status.textContent = error.message; status.dataset.error = 'true'; };
  apply.onclick = async () => {
    if (!info || !sourceReady) return;
    // Capture all fields before update() rewrites the other inputs.
    const pending = Object.values(inputs).map(input => [input, input.value]);
    for (const [input, value] of pending) {
      input.value = value;
      input.dispatchEvent(new Event('change'));
    }
    // HTML stepMismatch is not an invalid cut: duration may end between the
    // advertised frame steps, and typed scale values need not be multiples of .1.
    if (!Object.values(inputs).every(input => {
      const value = Number(input.value);
      return input.value !== '' && Number.isFinite(value) && !input.validity.badInput
        && value >= Number(input.min) - 1e-9 && value <= Number(input.max) + 1e-9;
    })) { fail(new Error('请输入范围内的有效数字')); return; }
    setBusy(true); status.dataset.error = 'false'; status.textContent = deferredVideo ? '正在保存本片段的视频编辑设置…' : '正在处理素材，请稍候…';
    media?.pause?.();
    try {
      if (isOriginalEdit()) {
        await commit({...copy(original), media_type: mediaType, id: snapshot.id});
      } else if (deferredVideo) {
        await commit({...copy(original), original:copy(original), media_type:mediaType, id:snapshot.id, edit:copy(edit), edit_pending:true});
      } else {
        const data = await request('edit', {source: original, media_type: mediaType, edit: copy(edit)});
        if (edit.force_24_fps && data.asset.edit?.force_24_fps !== true) {
          throw new Error('请保存工作流并重启 ComfyUI，再应用 24 FPS 转换。');
        }
        await commit({...data.asset, id: snapshot.id});
      }
      setBusy(false);
      status.textContent = '已应用编辑，可继续调整或关闭窗口。';
    } catch (error) { fail(error); setBusy(false); }
  };
  document.body.append(dialog); dialog.showModal();
  request('info', {source: original, media_type: mediaType}).then(data => {
    if (closed) return;
    info = data.info;
    meta.textContent = `原素材：${original.filename} · ${info.width} × ${info.height}${mediaType === 'video' ? ` · ${info.duration.toFixed(3)} 秒 · ${info.fps.toFixed(3)} FPS` : ''}`;
    const loaded = () => { sourceReady = true; apply.disabled = false; restore.disabled = false; status.dataset.error = 'false'; status.textContent = deferredVideo ? '应用后保存本片段的视频编辑设置；生成时再处理视频，原文件保留。' : '应用后生成新素材；原文件保留，可还原或再次重新裁剪。'; };
    if (mediaType === 'image') {
      edit = {...{x: 0, y: 0, width: info.width, height: info.height, scale: 1}, ...snapshot.edit};
      isOriginalEdit = () => edit.x === 0 && edit.y === 0 && edit.width === info.width && edit.height === info.height && edit.scale === 1;
      const wrap = element('div', 'h3-v116-media-image-wrap');
      wrap.style.width = `min(100%, ${52*info.width/info.height}vh)`;
      media = element('img'); media.alt = original.filename; media.draggable = false;
      const selection = element('div', 'h3-v116-media-crop');
      let drawMode = !snapshot.edit;
      const imageTools = element('div', 'h3-v116-media-tools');
      const redraw = element('button', '', '重新框选');
      const moveCrop = element('button', '', '移动选框');
      redraw.onclick = () => { drawMode = true; update(); };
      moveCrop.onclick = () => { drawMode = false; update(); };
      imageTools.append(redraw, moveCrop); fields.after(imageTools);
      for (const handle of ['nw','ne','sw','se']) {
        const h = element('span', 'h3-v116-media-crop-handle'); h.dataset.handle = handle; selection.append(h);
      }
      wrap.append(media, selection); stage.append(wrap);
      const normalize = key => {
        edit.x = clamp(Math.round(edit.x), 0, info.width - 1);
        edit.y = clamp(Math.round(edit.y), 0, info.height - 1);
        edit.width = clamp(Math.round(edit.width), 1, info.width - edit.x);
        edit.height = clamp(Math.round(edit.height), 1, info.height - edit.y);
      };
      update = () => {
        normalize();
        Object.entries(inputs).forEach(([key,input]) => { input.value = edit[key]; });
        Object.assign(selection.style, {left: `${100*edit.x/info.width}%`, top: `${100*edit.y/info.height}%`, width: `${100*edit.width/info.width}%`, height: `${100*edit.height/info.height}%`});
        const width = Math.max(1, Math.floor(edit.width * edit.scale)), height = Math.max(1, Math.floor(edit.height * edit.scale));
        result.textContent = `裁剪 ${edit.width} × ${edit.height} · 输出 ${width} × ${height} 像素 · 倍率 ${edit.scale}（1 为原尺寸；0.5 为宽高各减半） · ${drawMode ? '在图片上拖动可重画区域' : '拖动选框可移动，四角可调整大小；重新框选可重画区域'}`;
        redraw.setAttribute('aria-pressed',String(drawMode)); moveCrop.setAttribute('aria-pressed',String(!drawMode));
      };
      resetEditor = () => {
        edit = {x:0, y:0, width:info.width, height:info.height, scale:1};
        drawMode = true; update();
      };
      for (const [key,label,max,min] of [['x','左侧 X',info.width-1,0],['y','顶部 Y',info.height-1,0],['width','宽度',info.width,1],['height','高度',info.height,1]]) field(key,label,min,max,1,normalize);
      const scaleInput = field('scale','分辨率缩小倍率',0.000001,1,0.1);
      scaleInput.min = '0'; scaleInput.max = '1.0';
      let drag;
      const point = event => { const r = media.getBoundingClientRect(); return {x:clamp((event.clientX-r.left)/r.width*info.width,0,info.width), y:clamp((event.clientY-r.top)/r.height*info.height,0,info.height)}; };
      wrap.addEventListener('pointerdown', event => {
        if (busy || !sourceReady || event.button !== 0) return;
        event.preventDefault(); event.stopPropagation();
        const p = point(event);
        drag = {p, before:copy(edit), handle:event.target.dataset.handle, move:!drawMode && event.target === selection};
        wrap.setPointerCapture(event.pointerId);
      });
      wrap.addEventListener('pointermove', event => {
        if (!drag) return;
        const p = point(event), b = drag.before;
        if (drag.move) {
          edit.x = clamp(b.x+p.x-drag.p.x,0,info.width-b.width); edit.y = clamp(b.y+p.y-drag.p.y,0,info.height-b.height);
        } else {
          const anchor = drag.handle ? {x:drag.handle.includes('w') ? b.x+b.width : b.x, y:drag.handle.includes('n') ? b.y+b.height : b.y} : drag.p;
          edit.x = Math.min(p.x,anchor.x); edit.y = Math.min(p.y,anchor.y);
          edit.width = Math.max(1,Math.abs(p.x-anchor.x)); edit.height = Math.max(1,Math.abs(p.y-anchor.y));
        }
        update();
      });
      for (const event of ['pointerup','pointercancel','lostpointercapture']) wrap.addEventListener(event, () => { if(drag){drawMode=false;drag=null;update();} });
      media.onload = loaded; media.onerror = () => fail(new Error('图片无法预览，请检查原文件是否存在'));
      media.src = url(original); update();
    } else {
      const frame = 1/info.fps, duration = info.duration;
      edit = {start:0, end:duration, scale:1, keep_audio:true, ...snapshot.edit};
      isOriginalEdit = () => edit.start === 0 && edit.end === duration && edit.scale === 1 && edit.keep_audio && !edit.force_24_fps;
      media = element('video'); media.controls = true; media.playsInline = true; media.preload = 'metadata';
      media.onloadedmetadata = () => { media.currentTime = edit.start; loaded(); };
      media.onerror = () => { restore.disabled = false; fail(new Error('此视频编码无法在浏览器预览，可还原原素材；请使用 H.264 MP4')); };
      stage.append(media);
      const timeline = element('div', 'h3-v116-media-timeline');
      timeline.setAttribute('aria-label','视频时间轴');
      const selection = element('div', 'h3-v116-media-selection');
      const cursor = element('div', 'h3-v116-media-cursor');
      timeline.append(selection,cursor);
      const snap = time => clamp(Math.round(time*info.fps)/info.fps,0,duration);
      const normalize = key => {
        if (key === 'start') edit.start = Math.min(snap(edit.start),Math.max(0,edit.end-frame));
        if (key === 'end') edit.end = Math.max(edit.end >= duration ? duration : snap(edit.end),Math.min(duration,edit.start+frame));
        edit.start = clamp(edit.start,0,Math.max(0,duration-frame));
        edit.end = clamp(edit.end,Math.min(duration,edit.start+frame),duration);
        // Scale is a user-entered decimal; never compound with the edited file.
        if (!(edit.scale > 0 && edit.scale <= 1)) edit.scale = 1;
      };
      const handles = {};
      for (const [key,label] of [['start','裁剪起点'],['end','裁剪终点']]) {
        const h = element('button','h3-v116-media-time-handle'); h.dataset.boundary = key;
        h.setAttribute('aria-label',label); h.setAttribute('role','slider');
        h.setAttribute('aria-valuemin','0'); h.setAttribute('aria-valuemax',String(duration));
        let dragging = false;
        const move = event => {
          const r=timeline.getBoundingClientRect(); edit[key]=snap((event.clientX-r.left)/r.width*duration); normalize(key); media.currentTime=edit[key]; update();
        };
        h.addEventListener('pointerdown',event=>{event.preventDefault();event.stopPropagation();if(busy)return;dragging=true;media.pause();h.setPointerCapture(event.pointerId);move(event);});
        h.addEventListener('pointermove',event=>{if(dragging)move(event);});
        for(const event of ['pointerup','pointercancel','lostpointercapture'])h.addEventListener(event,()=>{dragging=false;});
        timeline.append(h); handles[key]=h;
      }
      const seek = element('input','h3-v116-media-seek'); seek.type='range';seek.min=0;seek.max=duration;seek.step=frame;seek.value=edit.start;seek.setAttribute('aria-label','预览播放位置');
      seek.oninput=()=>{media.pause();media.currentTime=Number(seek.value);};
      timeline.addEventListener('click',event=>{if(event.target!==timeline)return;const r=timeline.getBoundingClientRect();media.currentTime=snap((event.clientX-r.left)/r.width*duration);});
      fields.before(timeline,seek);
      field('start','起点（秒）',0,duration,frame,key=>{normalize(key);media.currentTime=edit.start;});
      field('end','终点（秒）',0,duration,frame,key=>{normalize(key);media.currentTime=Math.max(edit.start,edit.end-frame);});
      const durationLabel=element('label','','裁剪时长（秒）');
      const selectedDuration=element('output','h3-v116-media-duration');
      durationLabel.append(selectedDuration);fields.append(durationLabel);
      const scaleInput=field('scale','分辨率缩小倍率',0.000001,1,0.1);
      // A zero step base gives native spinner arrows .1 increments; actual
      // scale normalization still requires a positive value.
      scaleInput.min='0';scaleInput.max='1.0';
      const switches=element('div','h3-v116-media-switches');
      const audioLabel=element('label');
      const audioSwitch=element('input');audioSwitch.type='checkbox';audioSwitch.checked=edit.keep_audio;
      audioSwitch.dataset.field='keep_audio';audioSwitch.setAttribute('role','switch');
      const audioText=element('span','','保留参考视频音频');
      audioLabel.append(audioSwitch,audioText);switches.append(audioLabel);
      audioSwitch.onchange=()=>{edit.keep_audio=audioSwitch.checked;media.muted=!edit.keep_audio;update();};
      let fpsSwitch;
      if (referenceVideo) {
        const fpsLabel = element('label');
        fpsSwitch = element('input');
        fpsSwitch.type = 'checkbox';
        fpsSwitch.onchange = () => { edit.force_24_fps = fpsSwitch.checked; update(); };
        fpsLabel.append(fpsSwitch, element('span', '', '转换为 24 FPS'));
        switches.append(fpsLabel);
      }
      fields.append(switches);
      const tools=element('div','h3-v116-media-tools');
      const tool=(text,action)=>{const b=element('button','',text);b.onclick=action;tools.append(b);return b;};
      tool('前一帧',()=>{media.pause();media.currentTime=snap(media.currentTime-frame);});
      tool('后一帧',()=>{media.pause();media.currentTime=snap(media.currentTime+frame);});
      tool('当前帧设为起点',()=>{edit.start=snap(media.currentTime);normalize('start');update();});
      tool('当前帧设为终点',()=>{edit.end=snap(media.currentTime);normalize('end');update();});
      tool('播放选中片段',()=>{media.currentTime=edit.start;media.play().catch(fail);});
      if (referenceVideo) {
        let saving = false;
        const exportFrame = tool('导出当前帧画面', async () => {
          if (media.seeking || media.readyState < HTMLMediaElement.HAVE_CURRENT_DATA || saving) return;
          saving = true;
          refreshExport();
          try {
            const message = await saveVideoFrame(media, info, original.filename);
            status.dataset.error = 'false';
            status.textContent = message;
          } catch (error) {
            if (error.name !== 'AbortError') fail(error);
          } finally {
            saving = false;
            refreshExport();
          }
        });
        exportFrame.title = '保存原视频分辨率的 PNG';
        const refreshExport = () => {
          exportFrame.disabled = busy || saving || media.seeking || media.readyState < HTMLMediaElement.HAVE_CURRENT_DATA;
        };
        for (const event of ['loadeddata', 'seeking', 'seeked']) media.addEventListener(event, refreshExport);
        refreshExport();
      }
      if (applyDuration) {
        tool('将裁剪时长应用到主界面', () => {
          try {
            const {seconds, frames} = applyDuration(edit.end - edit.start);
            status.dataset.error = 'false';
            status.textContent = `已应用到主界面：${seconds.toFixed(3)} 秒 · ${frames} 帧。`;
          } catch (error) { fail(error); }
        });
      }
      fields.after(tools);
      const time=element('span');tools.append(time);
      update=()=>{
        normalize();
        Object.entries(inputs).forEach(([key,input])=>{input.value=edit[key];});
        selectedDuration.value=(edit.end-edit.start).toFixed(3);
        audioSwitch.checked=edit.keep_audio;media.muted=!edit.keep_audio;
        if (fpsSwitch) fpsSwitch.checked = edit.force_24_fps === true;
        Object.assign(selection.style,{left:`${100*edit.start/duration}%`,width:`${100*(edit.end-edit.start)/duration}%`});
        for(const key of ['start','end']){handles[key].style.left=`${100*edit[key]/duration}%`;handles[key].setAttribute('aria-valuenow',String(edit[key]));}
        const width=Math.max(2,Math.floor(info.width*edit.scale/2)*2),height=Math.max(2,Math.floor(info.height*edit.scale/2)*2);
        result.textContent=`选中 ${(edit.end-edit.start).toFixed(3)} 秒 · 输出 ${width} × ${height}${edit.force_24_fps ? ' · 24 FPS' : ''} · 倍率 ${edit.scale}（1 为原尺寸；例如 0.5 为宽高各减半） · ${!edit.keep_audio ? '移除音轨，进入模型的参考视频无声' : info.has_audio ? '保留音轨' : '原视频无音轨'}`;
      };
      resetEditor = () => {
        edit = {start:0, end:duration, scale:1, keep_audio:true};
        media.pause(); media.currentTime=0; seek.value=0; update();
      };
      media.addEventListener('timeupdate',()=>{
        seek.value=media.currentTime;cursor.style.left=`${100*media.currentTime/duration}%`;
        time.textContent=`当前位置 ${media.currentTime.toFixed(3)} 秒`;
        if(!media.paused&&media.currentTime>=edit.end){media.pause();media.currentTime=edit.end;}
      });
      media.src=url(original);update();
    }
  }).catch(fail);
  return close;
}
