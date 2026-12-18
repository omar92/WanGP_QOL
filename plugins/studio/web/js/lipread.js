import {createTimeline} from './lipTimeline.js';

// Session-scoped drafts and job IDs are kept separately for each source revision.
const el = id => document.getElementById('lip-' + id);
const base = 'api/video/lipread';
const dialog = el('dialog'), video = el('video'), boxes = el('boxes');
const dlDialog = el('download-dialog');
const dubDialog = el('dub-dialog');
const storageKey = location.pathname + ':lip-drafts-v1';
let drafts = [], current, api, statusInfo = null, loading = false, polling, stopAt, drawing, serial = 0;
let playback, animation, returnFocus = null, callbacks = {}, dubVoice = null;
try { drafts = JSON.parse(sessionStorage.getItem(storageKey) || '[]'); } catch {}
const save = () => {
  try { sessionStorage.setItem(storageKey, JSON.stringify(drafts)); }
  catch { message('Draft storage full. Export before leaving.', true); }
};
const post = (url, data) => api(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
const ms = seconds => Math.round(seconds * 1000);
const seconds = time => (time / 1000).toFixed(3);
const maxMs = () => statusInfo?.max_ms || 600000;
const chunkMs = () => statusInfo?.chunk_ms || 16000;
const range = () => ({start_ms:ms(el('in').valueAsNumber), end_ms:ms(el('out').valueAsNumber)});
const valid = (a,b) => a >= 0 && b <= current.duration && b-a >= 520 && b-a <= maxMs();
const sortRows = rows => [...rows].sort((a,b) => a.start_ms-b.start_ms);
const timeline = createTimeline(el,video,{read:range,commit:setRange,seek,play,limit:maxMs});
const modeButtons = [...dialog.querySelectorAll('[data-lr-mode]')];
for (const button of modeButtons) button.onclick=()=>{
  el('mode').value=button.dataset.lrMode;
  el('mode').onchange();
};
function seek(t) {
  video.pause();
  stopAt=null;
  playback=null;
  video.currentTime=t/1000;
}
function showPanel(preview) {
  el('edit').setAttribute('aria-pressed',!preview);
  el('preview').setAttribute('aria-pressed',preview);
  el('rows').hidden=preview;
  el('subtitles').hidden=!preview;
  if (preview) el('subtitles').textContent=sortRows(current.rows).map((r,i)=>
    (i+1)+'\n'+stamp(r.start_ms)+' --> '+stamp(r.end_ms)+'\n'+r.text.trim()).join('\n\n');
}
el('edit').onclick=()=>showPanel(false);
el('preview').onclick=()=>showPanel(true);
el('toggle').onclick=()=>video.paused ? video.play().catch(e=>message(e.message,true)) : video.pause();
video.onclick=()=>el('toggle').click();
el('mute').onclick=()=>{ video.muted=!video.muted; el('mute').textContent=video.muted?'Unmute':'Mute'; };
for (const id of ['prev','forward']) el(id).onclick=()=>{
  const rows=sortRows(current.rows);
  const t=ms(video.currentTime);
  const cue=id==='prev'?rows.reverse().find(c=>c.start_ms<t-50):rows.find(c=>c.start_ms>t+50);
  if (cue) seek(cue.start_ms);
  else seek(id==='prev'?0:current.duration);
};
dialog.addEventListener('click',e=>{
  if (!e.target.closest('#lip-export summary')) el('export').open=false;
});
const stamp = time => [Math.floor(time/3600000), Math.floor(time/60000)%60, Math.floor(time/1000)%60]
  .map(n => String(n).padStart(2,'0')).join(':') + ',' + String(time%1000).padStart(3,'0');

function modeInfo(mode) {
  if (statusInfo?.modes?.[mode]) return statusInfo.modes[mode];
  if (mode === 'lip') {
    return {
      label: 'Lip motion only',
      ready: !!statusInfo?.ready,
      missing: statusInfo?.missing || [],
      download_bytes: statusInfo?.ready ? 0 : 1050000000,
    };
  }
  return {
    label: mode === 'audio' ? 'Audio only (Whisper)' : 'Audio with face tracking',
    ready: false,
    missing: ['Whisper'],
    download_bytes: 0,
  };
}
function formatBytes(bytes) {
  if (!bytes) return 'required files';
  if (bytes >= 1e9) return '~' + (bytes / 1e9).toFixed(1) + ' GB';
  if (bytes >= 1e6) return '~' + Math.max(1, Math.round(bytes / 1e6)) + ' MB';
  return '~' + Math.max(1, Math.round(bytes / 1e3)) + ' KB';
}
const selectedMode = () => el('mode').value || 'lip';
const selectedLang = () => selectedMode() === 'lip' ? null : (el('lang').value || 'auto');

function message(text, error=false) {
  el('message').textContent = text;
  el('message').classList.toggle('error', error);
}
function syncModeOptions() {
  const hasAudio = current?.has_audio;
  for (const opt of el('mode').options) {
    if (opt.value === 'lip') continue;
    opt.disabled = hasAudio !== true;
  }
  if (hasAudio !== true && selectedMode() !== 'lip') el('mode').value = 'lip';
  const mode = selectedMode();
  el('lang').hidden = mode === 'lip';
  const langLabel = el('lang').selectedOptions[0]?.textContent || 'Auto-detect';
  el('badge').textContent = mode === 'lip'
    ? 'English · Lip motion only'
    : (langLabel + (mode === 'audio' ? ' · Audio only' : ' · Audio with face tracking'));
}
function update() {
  syncModeOptions();
  const job = current?.job, busy = loading || !!job;
  const mode = selectedMode();
  const info = modeInfo(mode);
  const {start_ms:a,end_ms:b} = range();
  const playable = current && video.readyState >= 1 && current.duration;
  const ok = playable && valid(a,b);
  timeline.update(playable && !busy,ok);
  for (const button of modeButtons) {
    button.disabled=button.dataset.lrMode!=='lip' && !current?.has_audio;
    button.setAttribute('aria-pressed',button.dataset.lrMode===mode);
  }
  el('mute').hidden=!current?.has_audio;
  el('toggle').disabled=!playable;
  el('preview').disabled=!current?.rows.length;
  el('prev').disabled=el('forward').disabled=!current?.rows.length;
  const chunks = ok && b - a > chunkMs() ? Math.ceil((b - a) / 15000) : 1;
  if (statusInfo) {
    const engine = mode === 'lip' ? 'Auto-AVSR' : 'Whisper';
    el('device').textContent = info.ready ? engine + ' · ' + statusInfo.device : engine + ' · Setup required';
  }
  el('controls').disabled = busy || !playable;
  el('select').disabled = !statusInfo || !ok || mode === 'audio';
  el('clear').disabled = mode === 'audio';
  boxes.inert = busy;
  el('run').disabled = busy || !statusInfo || !ok || !!drawing;
  el('cancel').hidden = !job;
  el('cancel').disabled = !job?.id;
  el('files').disabled = busy || !drafts.length;
  el('import').disabled = busy;
  el('play').disabled = !ok || busy;
  el('next').disabled = !ok || current.duration-b < 520;
  el('length').textContent = !playable ? ''
    : ok ? (chunks > 1 ? seconds(b-a)+' s · '+chunks+' chunks' : seconds(b-a)+' s')
    : 'Choose 0.52–' + Math.round(maxMs()/1000) + ' s inside the video';
  el('speaker').textContent = mode === 'audio'
    ? 'Ignored in audio-only mode'
    : (current?.speaker ? 'Selected at '+seconds(current.speaker.at_ms)+' s' : 'Automatic · one face');
  if (!statusInfo) {
    el('mode-note').textContent = '';
  } else if (!info.ready) {
    el('mode-note').textContent = 'Download needed (' + formatBytes(info.download_bytes) + ') on first run';
  } else if (mode === 'lip' && current?.has_audio) {
    el('mode-note').textContent = 'Audio detected. Switch modes to transcribe sound.';
  } else if (current && current.has_audio === false) {
    el('mode-note').textContent = 'Silent video · lip motion only';
  } else {
    el('mode-note').textContent = '';
  }
  if (mode === 'audiovisual') {
    el('mode-note').textContent += ' Whisper transcribes the whole soundtrack. Face selection tracks movement only and cannot isolate a voice.';
  }
  const noRows = !current?.rows.length;
  for (const id of ['copy','txt','srt','to-speech','dub-open']) el(id).disabled = noRows;
  el('rows').inert = busy;
}
function clearBoxes() {
  drawing = null;
  boxes.replaceChildren();
  boxes.classList.remove('drawing');
}
function clearChoice() {
  playback = null;
  clearBoxes();
  if (current) current.speaker = null;
  update();
}
function setRange(a,b,preview=false) {
  el('in').value = seconds(a);
  el('out').value = seconds(b);
  stopAt = null;
  if (preview) { clearBoxes(); update(); return; }
  if (current?.speaker && a<=current.speaker.at_ms && current.speaker.at_ms<b) {
    clearBoxes(); update();
  } else clearChoice();
  if (current) { current.range = {start_ms:a,end_ms:b}; save(); }
}
async function probeSource(item) {
  const token = serial;
  try {
    const info = await post(base + '/probe', item.source);
    if (token !== serial || current !== item) return;
    item.has_audio = !!info.has_audio;
    item.videoDuration = info.duration_ms;
    update();
  } catch {}
}
function select(item) {
  clearTimeout(polling);
  serial++;
  loading = false;
  el('retry').hidden = true;
  video.pause();
  clearBoxes();
  playback = null;
  stopAt = null;
  current = item;
  if (item) item.duration = 0;
  timeline.reset(null);
  showPanel(false);
  el('export').open=false;
  video.muted=true;
  el('mute').textContent='Unmute';
  el('files').replaceChildren(...drafts.map((d,i) => new Option(d.name, i, false, d===item)));
  el('picture').hidden = !item;
  el('empty').hidden = !!item;
  el('mouth').hidden = true;
  message('');
  renderRows();
  if (item) {
    if (item.job && !item.job.id) delete item.job;
    video.src = 'api/file?' + new URLSearchParams(item.source);
    sourceProbe = probeSource(item);
    if (item.job?.id) {
      if (item.job.setup) watchSetup(item);
      else poll(item);
    }
  } else video.removeAttribute('src');
  update();
}
function choose(item) {
  if (!item) return select(drafts.find(d => d.job) || drafts[0]);
  let draft = drafts.find(d => d.source.path===item.path && d.source.revision===item.revision);
  if (!draft) {
    draft = {name:item.name || item.path, source:{path:item.path,revision:item.revision},rows:[]};
    drafts.unshift(draft);
  }
  select(draft);
  save();
}
function sizePicture() {
  if (!video.videoWidth) return;
  const w = Math.min(el('stage').clientWidth, innerHeight*.33*video.videoWidth/video.videoHeight);
  el('picture').style.width = w+'px';
  el('picture').style.height = (w*video.videoHeight/video.videoWidth)+'px';
}
new ResizeObserver(sizePicture).observe(el('stage'));
let sourceProbe;
video.onloadedmetadata = async () => {
  const token = serial;
  await sourceProbe;
  if (!current || token !== serial) return;
  // A longer audio track can extend the container past the final video frame.
  current.duration = Math.min(ms(video.duration), current.videoDuration || Infinity);
  timeline.reset(current);
  timeline.rows(sortRows(current.rows));
  const r = current.range;
  if (r && valid(r.start_ms,r.end_ms)) {
    el('in').value = seconds(r.start_ms);
    el('out').value = seconds(r.end_ms);
  } else setRange(0, Math.min(maxMs(),current.duration));
  sizePicture();
  update();
};
video.onerror = () => { if (dialog.open) message('Cannot preview this video. Try a browser-compatible MP4.', true); };
function play(a,b,row) {
  clearBoxes();
  playback = row || current.rows.find(c => c.start_ms===a && c.end_ms===b);
  stopAt = b;
  video.currentTime = a/1000;
  video.play().catch(e => message(e.message,true));
}
function tick() {
  timeline.position();
  if (stopAt != null && ms(video.currentTime) >= stopAt) {
    video.pause(); stopAt = null; return;
  }
  if (playback?.track && !drawing) {
    const frame = Math.floor((ms(video.currentTime)-playback.anchor)/40);
    const box = playback.track[frame];
    boxes.replaceChildren();
    if (box) {
      const outline = mark(box,'');
      outline.disabled = true;
      outline.style.pointerEvents = 'none';
      outline.setAttribute('aria-hidden','true');
    }
  }
  if (!video.paused) animation = requestAnimationFrame(tick);
}
function transport() {
  el('toggle').textContent=video.paused?'▶':'Ⅱ';
  el('toggle').setAttribute('aria-label',video.paused?'Play video':'Pause video');
}
video.ontimeupdate=video.onseeked=timeline.position;
video.onpause = () => { transport(); cancelAnimationFrame(animation); stopAt = null; };
video.onplay = () => { transport(); clearBoxes(); update(); cancelAnimationFrame(animation); tick(); };
video.onseeking = () => { clearBoxes(); update(); };
el('play').onclick = () => play(range().start_ms,range().end_ms);
el('reset').onclick = () => { clearChoice(); setRange(0, Math.min(maxMs(),current.duration)); seek(0); };
el('next').onclick = () => {
  const t = range().end_ms;
  setRange(t, Math.min(current.duration,t+chunkMs()));
  video.pause(); video.currentTime = t/1000;
};
for (const id of ['in','out']) {
  el(id).oninput = () => {
    clearChoice();
    if (valid(range().start_ms,range().end_ms)) { current.range = range(); save(); }
  };
  el('set-'+id).onclick = () => { el(id).value = video.currentTime.toFixed(3); el(id).oninput(); };
}
el('mode').onchange = () => {
  if (selectedMode() === 'audio') clearBoxes();
  update();
};
el('lang').onchange = () => update();
el('clear').onclick = () => { clearChoice(); save(); message(''); };
el('files').onchange = () => select(drafts[+el('files').value]);
el('import').onclick = () => el('file').click();
el('file').onchange = async e => {
  const file = e.target.files[0];
  if (!file) return;
  e.target.value = '';
  const data = new FormData(), token = serial;
  data.append('file', file);
  loading = true; update(); message('Uploading to Studio…');
  try {
    const item = await api('api/upload',{method:'POST',body:data});
    if (token!==serial) return;
    if (item.kind!=='video') throw Error('Select a video file.');
    choose(item);
  } catch(err) { if (token===serial) message(err.message,true); }
  finally { if (token===serial) { loading=false; update(); } }
};

function mark(box,label) {
  const button = document.createElement('button');
  button.textContent = label;
  ['left','top','width','height'].forEach((p,i) => button.style[p] = 100*box[i]+'%');
  boxes.append(button);
  return button;
}
function pick(box) {
  if (Math.min(box[2],box[3])<.025) return;
  current.speaker = {at_ms:drawing.at_ms,box};
  clearBoxes();
  mark(box,'✓').onclick = () => el('clear').click();
  save(); update(); message('Speaker selected. The tracker will follow this face in both directions.');
}
async function refreshStatus() {
  const status = await api(base + '/status');
  statusInfo = status;
  const prevLang = el('lang').value;
  const langs = status.languages || [{code:'auto',label:'Auto-detect'},{code:'en',label:'English'},{code:'ar',label:'Arabic'}];
  el('lang').replaceChildren(...langs.map(l => new Option(l.label, l.code, false, l.code === (prevLang || 'auto'))));
  return status;
}
function confirmDownload(target) {
  const info = modeInfo(target);
  if (info.ready) return Promise.resolve(true);
  const parts = [];
  if (info.missing?.length) parts.push('Missing: ' + info.missing.join(', ') + '.');
  if (info.reuses_local_weights) parts.push('Reuses local ckpts/whisper-large-v3 weights.');
  parts.push('Download size: ' + formatBytes(info.download_bytes) + '.');
  el('dl-title').textContent = 'Download ' + info.label + '?';
  el('dl-body').textContent = parts.join(' ');
  return new Promise(resolve => {
    const finishDl = ok => {
      el('dl-confirm').onclick = null;
      el('dl-cancel').onclick = null;
      dlDialog.oncancel = null;
      if (dlDialog.open) dlDialog.close();
      resolve(ok);
    };
    el('dl-confirm').onclick = () => finishDl(true);
    el('dl-cancel').onclick = () => finishDl(false);
    dlDialog.oncancel = e => { e.preventDefault(); finishDl(false); };
    dlDialog.showModal();
  });
}
async function ensureModelReady(target) {
  const info = modeInfo(target);
  if (info.ready) return true;
  const approved = await confirmDownload(target);
  if (!approved) return false;
  const draft = current, token = serial;
  draft.job = {};
  loading = true; update(); message('Preparing download…');
  try {
    const started = await post(base + '/setup', {target});
    draft.job = {...started,setup:target};
    save();
    if (serial !== token) return false;
    loading = false; update();
    return watchSetup(draft);
  } catch (err) {
    delete draft.job;
    save();
    if (token === serial) { loading = false; update(); message(err.message,true); }
    return false;
  }
}

async function watchSetup(draft) {
  const token = serial, {id,setup} = draft.job;
  el('retry').hidden = true;
  try {
    while (true) {
      const record = await api(base + '/' + id);
      if (serial !== token || draft.job?.id !== id) return false;
      if (record.setup_target !== setup) throw Error('Unexpected download job.');
      if (!['running', 'cancelling'].includes(record.status)) {
        if (record.status !== 'completed') {
          delete draft.job; save(); update();
          message(record.error || 'Download cancelled.', !!record.error);
          return false;
        }
        await refreshStatus();
        if (serial !== token || draft.job?.id !== id) return false;
        delete draft.job; save(); update();
        if (!modeInfo(setup).ready) { message('Setup incomplete. Check missing files and retry.',true); return false; }
        message('Model ready. You can analyze the selected range.');
        return true;
      }
      message((record.stage || 'Downloading') + '…');
      await new Promise(r => setTimeout(r, 650));
    }
  } catch (err) {
    if (serial !== token) return false;
    if (err.message.includes('expired')) { delete draft.job; save(); update(); }
    else el('retry').hidden = false;
    message(err.message, true);
    return false;
  }
}

el('select').onclick = async () => {
  video.pause();
  const at_ms = ms(video.currentTime), token = serial;
  if (!(at_ms>=range().start_ms && at_ms<range().end_ms)) return message('Seek inside the selected range first.',true);
  if (!(await ensureModelReady('lip'))) return;
  clearChoice(); save(); loading = true; update(); message('Looking for faces…');
  try {
    const result = await post(base+'/faces',{...current.source,at_ms});
    if (token!==serial) return;
    if (ms(video.currentTime)!==at_ms) return message('Frame changed. Select face again.');
    drawing = {at_ms};
    boxes.classList.add('drawing');
    result.boxes.forEach((box,i) => { mark(box,'Face '+(i+1)).onclick = () => pick(box); });
    message(result.boxes.length ? 'Choose a face or drag a box around the speaker.' : 'No face found. Try another frame or draw a box.');
    boxes.firstChild?.focus();
  } catch(err) { if (token===serial) message(err.message,true); }
  finally { if (token===serial) { loading=false; update(); } }
};
function point(e) {
  const r = boxes.getBoundingClientRect();
  return [(e.clientX-r.left)/r.width,(e.clientY-r.top)/r.height].map(v => Math.max(0,Math.min(1,v)));
}
boxes.onpointerdown = e => {
  if (!drawing || e.target!==boxes) return;
  boxes.setPointerCapture(e.pointerId);
  drawing.start = point(e);
  drawing.temp = mark([0,0,0,0],'');
};
boxes.onpointermove = e => {
  if (!drawing?.start) return;
  const [x,y] = drawing.start, [u,v] = point(e);
  drawing.box = [Math.min(x,u),Math.min(y,v),Math.abs(x-u),Math.abs(y-v)];
  drawing.temp.remove();
  drawing.temp = mark(drawing.box,'');
};
boxes.onpointerup = () => {
  if (!drawing?.start) return;
  drawing.temp.remove(); drawing.start = null;
  if (drawing.box) pick(drawing.box);
};

function renderRows() {
  el('rows').replaceChildren();
  for (const row of sortRows(current?.rows || [])) {
    const node = document.createElement('article');
    node.innerHTML = '<div class="lr-bar"><button class="small-btn" aria-label="Play cue">▶</button><input type="number" min="0" step=".001" aria-label="Cue start seconds">–<input type="number" min="0" step=".001" aria-label="Cue end seconds"><button class="small-btn" aria-label="Remove cue">×</button></div><textarea aria-label="Estimated speech"></textarea>';
    const [listen,remove] = node.querySelectorAll('button');
    listen.onclick = () => play(row.start_ms,row.end_ms,row);
    remove.onclick = () => {
      if (!confirm('Remove this subtitle?')) return;
      current.rows.splice(current.rows.indexOf(row),1); renderRows(); changed();
    };
    node.querySelectorAll('input').forEach((input,i) => {
      const key = i ? 'end_ms':'start_ms';
      input.value = seconds(row[key]);
      input.oninput = () => { row[key] = input.value ? ms(input.valueAsNumber) : -1; changed(); };
    });
    const text = node.querySelector('textarea');
    text.value = row.text;
    text.oninput = () => { row.text = text.value; changed(); };
    if (row.alternatives?.length) {
      const alts = document.createElement('div');
      alts.className = 'lr-alts';
      const label = document.createElement('span');
      label.className = 'lr-note';
      label.textContent = 'Alternatives:';
      alts.append(label);
      for (const alt of row.alternatives) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'small-btn lr-alt';
        btn.textContent = alt;
        btn.onclick = () => {
          row.text = alt;
          text.value = alt;
          changed();
        };
        alts.append(btn);
      }
      node.append(alts);
    }
    el('rows').append(node);
  }
  timeline.rows(sortRows(current?.rows || []));
}
function changed() { current.dirty=true; timeline.rows(sortRows(current.rows)); save(); update(); }
function finish(draft,record) {
  const {result:r} = record;
  if (record.status==='completed' && r) {
    const cues = r.cues?.length ? r.cues : [r];
    draft.rows = draft.rows.filter(row => !cues.some(cue =>
      row.end_ms > cue.start_ms && row.start_ms < cue.end_ms));
    for (const cue of cues) {
      draft.rows.push({
        start_ms: cue.start_ms,
        end_ms: cue.end_ms,
        text: cue.estimated_transcript,
        alternatives: cue.alternatives || [],
        mode: cue.mode || r.mode || 'lip',
        language: cue.language || r.language || null,
        anchor: cue.start_ms,
        track: cue.track || [],
      });
    }
    showPanel(false);
    renderRows();
    const cov = r.face_coverage != null ? 'Face visible in '+(r.face_coverage*100).toFixed(1)+'% of frames · ' : '';
    const multi = cues.length > 1 ? cues.length + ' chunks merged · ' : '';
    message(multi+cov+r.elapsed_s+' s processing. '+(r.warnings || []).join(' '));
    draft.dirty = true;
  } else message(record.error || 'Analysis cancelled.',!!record.error);
  delete draft.job;
  save(); update();
}
async function poll(draft) {
  const token = serial, id = draft.job.id;
  clearTimeout(polling);
  try {
    const record = await api(base+'/'+id);
    if (serial!==token || draft.job?.id!==id) return;
    if (record.path!==draft.source.path || record.revision!==draft.source.revision) throw Error('Source changed. Reopen the video.');
    if (record.mouth) {
      el('mouth').src = 'data:image/png;base64,' + record.mouth;
      el('mouth').hidden = false;
    }
    if (!['running','cancelling'].includes(record.status)) return finish(draft,record);
    message(record.stage+'…');
    polling = setTimeout(() => poll(draft),650);
  } catch(err) {
    if (serial!==token) return;
    if (err.message.includes('expired')) return finish(draft,{error:err.message});
    message(err.message,true); el('retry').hidden=false;
  }
}
el('retry').onclick = () => {
  el('retry').hidden=true;
  if (current.job?.setup) watchSetup(current);
  else poll(current);
};
el('run').onclick = async () => {
  const draft = current, r = range(), mode = selectedMode(), language = selectedLang();
  if (draft.rows.some(row => row.end_ms>r.start_ms && row.start_ms<r.end_ms) &&
      !confirm('Replace overlapping cues, including their edits, if analysis succeeds?')) return;
  if (!(await ensureModelReady(mode))) return;
  clearBoxes();
  draft.job = {};
  loading = true; update(); message('Preparing…'); el('mouth').hidden=true;
  try {
    const payload = {...draft.source,...r,speaker:mode==='audio' ? null : (draft.speaker || null),mode};
    if (language) payload.language = language;
    draft.job = await post(base,payload);
    save();
    if (current===draft && dialog.open) poll(draft);
  } catch(err) {
    delete draft.job; save();
    if (current===draft) message(err.message,true);
  } finally { loading=false; update(); }
};
el('cancel').onclick = async () => {
  const draft = current;
  try { await post(base+'/'+draft.job.id+'/cancel',{}); }
  catch(err) { if (draft===current) message(err.message,true); }
};

function validatedCues(draft) {
  const rows = sortRows(draft?.rows || []);
  if (!rows.length) {
    message('Analyze speech first.', true);
    return null;
  }
  let end = 0;
  for (const row of rows) {
    if (!(row.start_ms>=end && row.end_ms>row.start_ms && row.end_ms<=draft.duration && row.text.trim())) {
      message('Check cue times, overlaps and empty text before continuing.', true);
      return null;
    }
    end = row.end_ms;
  }
  return rows;
}
async function output(kind) {
  const draft = current, rows = validatedCues(draft);
  if (!rows) return;
  const text = rows.map((r,i) => kind==='srt'
    ? (i+1)+'\n'+stamp(r.start_ms)+' --> '+stamp(r.end_ms)+'\n'+r.text.trim().replace(/\n{2,}/g,'\n')
    : r.text.trim()).join(kind==='srt'?'\n\n':'\n');
  if (kind==='copy') {
    try { await navigator.clipboard.writeText(text); message('Transcript copied.'); }
    catch { message('Clipboard unavailable. Export TXT instead.',true); }
    return;
  }
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([text+'\n'],{type:'text/plain;charset=utf-8'}));
  link.download = draft.name.replace(/\.[^.]+$/,'')+'.'+kind;
  link.click(); setTimeout(() => URL.revokeObjectURL(link.href),5000);
  draft.dirty=false; save();
}
for (const kind of ['copy','srt','txt']) el(kind).onclick = () => output(kind);

el('to-speech').onclick = () => {
  const rows = validatedCues(current);
  if (!rows) return;
  const text = rows.map(r => r.text.trim()).join('\n');
  current.dirty = false; save();
  dialog.close();
  callbacks.sendToSpeech?.(text);
};

function syncDubMix() {
  el('dub-vol-wrap').hidden = el('dub-mix').value !== 'mix';
}
el('dub-mix').onchange = syncDubMix;
el('dub-voice-btn').onclick = () => el('dub-voice-file').click();
el('dub-voice-clear').onclick = () => {
  dubVoice = null;
  el('dub-voice-name').textContent = 'Default model voice';
  el('dub-voice-clear').hidden = true;
};
el('dub-voice-file').onchange = async e => {
  const file = e.target.files[0];
  if (!file) return;
  e.target.value = '';
  const data = new FormData();
  data.append('file', file);
  el('dub-msg').textContent = 'Uploading voice reference…';
  try {
    const item = await api('api/upload', {method:'POST', body:data});
    if (item.kind !== 'audio') throw Error('Select an audio file.');
    dubVoice = item;
    el('dub-voice-name').textContent = item.name;
    el('dub-voice-clear').hidden = false;
    el('dub-msg').textContent = '';
  } catch (err) {
    el('dub-msg').textContent = err.message;
  }
};
el('dub-open').onclick = async () => {
  const rows = validatedCues(current);
  if (!rows) return;
  el('dub-msg').textContent = '';
  try {
    const catalog = await api('api/catalog');
    const speechModels = (catalog.models || []).filter(m => m.media_type === 'speech')
      .sort((a, b) => (b.availability?.status === 'available') - (a.availability?.status === 'available'));
    if (!speechModels.length) {
      message('No Speech (TTS) model is available in Studio.', true);
      return;
    }
    el('dub-model').replaceChildren(...speechModels.map(m => new Option(
      m.name + (m.availability?.status === 'available' ? '' : ' (needs download)'),
      m.model_type,
    )));
    const mixOpt = el('dub-mix').querySelector('option[value="mix"]');
    if (mixOpt) mixOpt.disabled = current?.has_audio !== true;
    if (current?.has_audio !== true) el('dub-mix').value = 'replace';
    syncDubMix();
    dubDialog.showModal();
  } catch (err) {
    message(err.message, true);
  }
};
el('dub-cancel').onclick = () => { if (dubDialog.open) dubDialog.close(); };
dubDialog.oncancel = e => { e.preventDefault(); el('dub-cancel').click(); };
el('dub-run').onclick = async () => {
  const rows = validatedCues(current);
  if (!rows) return;
  const modelType = el('dub-model').value;
  if (!modelType) return;
  el('dub-run').disabled = true;
  el('dub-msg').textContent = '';
  try {
    const res = await post(base + '/dub', {
      ...current.source,
      cues: rows.map(r => ({start_ms: r.start_ms, end_ms: r.end_ms, text: r.text.trim()})),
      model_type: modelType,
      audio_guide: dubVoice?.path || null,
      mix_mode: el('dub-mix').value || 'replace',
      original_volume: Number(el('dub-vol').value || 20),
      attach_subtitles: el('dub-srt').checked,
    });
    current.dirty = false; save();
    if (dubDialog.open) dubDialog.close();
    dialog.close();
    callbacks.onDubQueued?.(res.jobs?.[0]);
  } catch (err) {
    el('dub-msg').textContent = err.message;
  } finally {
    el('dub-run').disabled = false;
  }
};

el('close').onclick = () => {
  if (current?.dirty && !confirm('This draft is saved only in this tab. Close without exporting?')) return;
  dialog.close();
};
dialog.oncancel = e => { e.preventDefault(); el('close').click(); };
dialog.onclose = () => {
  timeline.reset(null);
  serial++;
  clearTimeout(polling);
  cancelAnimationFrame(animation);
  video.pause();
  clearBoxes();
  if (returnFocus?.isConnected) returnFocus.focus();
  returnFocus = null;
};
dialog.onkeydown = e => e.stopPropagation();
dlDialog.onkeydown = e => e.stopPropagation();
dubDialog.onkeydown = e => e.stopPropagation();

export async function openReader(item, request, hooks = {}) {
  api = request;
  callbacks = hooks;
  if (dialog.open) return;
  returnFocus = document.activeElement;
  dialog.showModal();
  statusInfo = null; choose(item);
  el('device').textContent = 'Checking model…';
  try {
    await refreshStatus();
  } catch(err) { el('device').textContent=err.message; }
  update();
}
