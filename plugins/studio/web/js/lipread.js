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
let selectedId = null, cueSeq = 0;
let pointerDownInRows = false, pendingReorderRowId = null;
const historyMap = new WeakMap();

el('rows').addEventListener('pointerdown', () => { pointerDownInRows = true; }, true);
const finishRowsPointer = () => {
  if (!pointerDownInRows && !pendingReorderRowId) return;
  pointerDownInRows = false;
  if (pendingReorderRowId) {
    const id = pendingReorderRowId;
    pendingReorderRowId = null;
    setTimeout(() => moveRowNode(id), 0);
  }
};
window.addEventListener('pointerup', finishRowsPointer, true);
window.addEventListener('pointercancel', finishRowsPointer, true);
try { drafts = JSON.parse(sessionStorage.getItem(storageKey) || '[]'); } catch {}
const save = () => {
  try { sessionStorage.setItem(storageKey, JSON.stringify(drafts)); }
  catch {
    try {
      const slim = drafts.map(d => ({
        ...d,
        rows: (d.rows || []).map(({track, ...rest}) => rest),
      }));
      sessionStorage.setItem(storageKey, JSON.stringify(slim));
    } catch {
      message('Draft storage full. Export before leaving.', true);
    }
  }
};
const post = (url, data) => api(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
const ms = seconds => Math.round(seconds * 1000);
const seconds = time => (time / 1000).toFixed(3);
const clamp = (n, min, max) => Math.max(min, Math.min(max, n));
const maxMs = () => statusInfo?.max_ms || 600000;
const chunkMs = () => statusInfo?.chunk_ms || 16000;
const maxDubCues = () => statusInfo?.max_dub_cues || 600;
const range = () => ({start_ms:ms(el('in').valueAsNumber), end_ms:ms(el('out').valueAsNumber)});
const valid = (a,b) => a >= 0 && b <= current.duration && b-a >= 520 && b-a <= maxMs();
const sortRows = rows => [...rows].sort((a,b) => a.start_ms-b.start_ms);

function syncCueSeq(rows) {
  for (const r of rows || []) {
    const m = typeof r?.id === 'string' && /^c(\d+)$/.exec(r.id);
    if (m) cueSeq = Math.max(cueSeq, Number(m[1]));
  }
}
for (const d of drafts) syncCueSeq(d?.rows);

function usedIds() {
  const seen = new Set();
  for (const d of drafts) {
    for (const r of d?.rows || []) if (r?.id) seen.add(r.id);
  }
  for (const r of current?.rows || []) if (r?.id) seen.add(r.id);
  return seen;
}
function nextId(extraUsed = null) {
  const seen = usedIds();
  let id;
  do {
    id = 'c' + (++cueSeq);
  } while (seen.has(id) || extraUsed?.has(id));
  if (extraUsed) extraUsed.add(id);
  return id;
}
function ensureRowIds(rows) {
  syncCueSeq(rows);
  const seen = new Set();
  for (const r of rows || []) {
    if (!r.id || seen.has(r.id)) {
      r.id = nextId(seen);
    } else {
      seen.add(r.id);
    }
    if (!Array.isArray(r.alternatives)) r.alternatives = [];
  }
}
function cloneRows(rows) {
  return (rows || []).map(r => ({
    ...r,
    alternatives: [...(r.alternatives || [])],
    words: r.words ? r.words.map(w => ({...w})) : undefined,
  }));
}
function getHistory(draft) {
  if (!draft) return {undo: [], redo: []};
  let h = historyMap.get(draft);
  if (!h) {
    h = {undo: [], redo: []};
    historyMap.set(draft, h);
  }
  return h;
}
function pushUndo(beforeRows) {
  if (!current) return;
  const h = getHistory(current);
  h.undo.push(cloneRows(beforeRows));
  if (h.undo.length > 50) h.undo.shift();
  h.redo.length = 0;
}

const timeline = createTimeline(el, video, {
  read: range,
  commit: setRange,
  seek,
  play,
  limit: maxMs,
  onSelectCue(id) {
    selectedId = id;
    syncSelectedRow();
    updateEditButtons();
  },
  onEditCue(id, ns, ne) {
    if (!current) return;
    const row = current.rows.find(r => r.id === id);
    if (!row) return;
    row.start_ms = ns;
    row.end_ms = ne;
    const rowEl = findRowNode(id);
    if (rowEl) {
      const inputs = rowEl.querySelectorAll('input');
      if (inputs[0]) inputs[0].value = seconds(ns);
      if (inputs[1]) inputs[1].value = seconds(ne);
    }
    refreshPreview();
  },
  onCommitCue(id, origS, origE, curS, curE, opts = {}) {
    if (!current) return;
    const before = cloneRows(current.rows);
    const bRow = before.find(r => r.id === id);
    if (bRow) { bRow.start_ms = origS; bRow.end_ms = origE; }
    const row = current.rows.find(r => r.id === id);
    if (!row) return;
    if (row.words?.length && curE - curS === origE - origS) {
      const delta = curS - origS;
      row.words = row.words.map(w => ({...w, start_ms: w.start_ms + delta, end_ms: w.end_ms + delta}));
    } else {
      delete row.words;
    }
    row.timing_source = 'manual';
    row.start_ms = curS;
    row.end_ms = curE;
    pushUndo(before);
    selectedId = id;
    current.dirty = true;
    const domIds = Array.from(el('rows').children).map(n => n.dataset.cueId);
    const sortedIds = sortRows(current.rows).map(r => r.id);
    const sameOrder = opts.inPlace && domIds.length === sortedIds.length && domIds.every((v, i) => v === sortedIds[i]);
    if (sameOrder) {
      timeline.updateCueBounds(id, curS, curE);
      updateRowInPlace(row);
      syncSelectedRow();
      refreshPreview();
      save();
      update();
      return;
    }
    renderRows();
    save();
    update();
  },
  onDeleteCue(id) {
    selectedId = id;
    deleteSelected();
  },
});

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
function refreshPreview() {
  if (el('subtitles').hidden || !current) return;
  el('subtitles').textContent = sortRows(current.rows).map((r,i)=>
    (i+1)+'\n'+stamp(r.start_ms)+' --> '+stamp(r.end_ms)+'\n'+r.text.trim()).join('\n\n');
}
function showPanel(preview) {
  el('edit').setAttribute('aria-pressed',!preview);
  el('preview').setAttribute('aria-pressed',preview);
  el('rows').hidden=preview;
  el('subtitles').hidden=!preview;
  if (preview) refreshPreview();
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
  if (cue) { selectedId = cue.id; syncSelectedRow(); updateEditButtons(); seek(cue.start_ms); }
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
function findRowNode(id) {
  return Array.from(el('rows').children).find(n => n.dataset.cueId === id) || null;
}
function validateCueRange(row, startMs, endMs) {
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return 'Enter valid start and end timestamps.';
  if (startMs < 0) return 'Start time cannot be negative.';
  if (current?.duration > 0 && endMs > current.duration) return 'End time exceeds the video duration.';
  if (endMs <= startMs) return 'End time must follow start time.';
  for (const other of current?.rows || []) {
    if (other !== row && other.id !== row.id && startMs < other.end_ms && endMs > other.start_ms) {
      return 'Subtitle times cannot overlap another cue.';
    }
  }
  return null;
}
function updateRowInPlace(row) {
  const rowEl = findRowNode(row.id);
  if (!rowEl) return;
  const inputs = rowEl.querySelectorAll('input');
  if (inputs[0]) { inputs[0].value = seconds(row.start_ms); inputs[0].removeAttribute('aria-invalid'); }
  if (inputs[1]) { inputs[1].value = seconds(row.end_ms); inputs[1].removeAttribute('aria-invalid'); }
  const badge = rowEl.querySelector('.lr-timing');
  if (badge) applyTimingBadge(badge, row.timing_source);
}
function describeFocus(target) {
  if (!target || target === document.body) return null;
  const clip = target.closest?.('#lip-clips .lr-clip');
  if (clip?.dataset?.cueId) return {kind: 'clip', cueId: clip.dataset.cueId};
  const rowNode = target.closest?.('#lip-rows article');
  if (!rowNode?.dataset?.cueId) return null;
  let control = 'row';
  if (target.tagName === 'TEXTAREA') control = 'textarea';
  else if (target.tagName === 'INPUT') {
    const inputs = rowNode.querySelectorAll('input');
    control = target === inputs[0] ? 'start' : 'end';
  } else if (target.tagName === 'BUTTON') {
    const buttons = rowNode.querySelectorAll('button');
    control = target === buttons[0] ? 'play' : target === buttons[1] ? 'remove' : 'alt';
  }
  return {kind: 'row', cueId: rowNode.dataset.cueId, control};
}
function restoreFocus(desc) {
  if (!desc) return;
  if (desc.kind === 'clip') {
    timeline.focusCue(desc.cueId);
    return;
  }
  if (desc.kind === 'row') {
    const rowNode = findRowNode(desc.cueId);
    if (!rowNode) return;
    let target = null;
    if (desc.control === 'textarea') target = rowNode.querySelector('textarea');
    else if (desc.control === 'start') target = rowNode.querySelectorAll('input')[0];
    else if (desc.control === 'end') target = rowNode.querySelectorAll('input')[1];
    else if (desc.control === 'play') target = rowNode.querySelectorAll('button')[0];
    else if (desc.control === 'remove') target = rowNode.querySelectorAll('button')[1];
    target?.focus({preventScroll: true});
  }
}
function syncSelectedRow() {
  Array.from(el('rows').children).forEach(node => {
    node.classList.toggle('lr-selected', node.dataset.cueId === selectedId);
  });
  timeline.setSelected(selectedId);
}
function canSplitRow(row) {
  if (!row) return false;
  const words = row.text.trim().split(/\s+/).filter(Boolean);
  return words.length >= 2 && (row.end_ms - row.start_ms) >= 400;
}
function updateEditButtons() {
  const job = current?.job, busy = loading || !!job;
  const playable = current && video.readyState >= 1 && current.duration;
  const rows = sortRows(current?.rows || []);
  if (selectedId && !rows.some(r => r.id === selectedId)) selectedId = rows[0]?.id || null;
  if (!selectedId && rows.length) selectedId = rows[0].id;
  const idx = rows.findIndex(r => r.id === selectedId);
  const row = idx >= 0 ? rows[idx] : null;
  const h = getHistory(current);

  el('add').disabled = busy || !playable;
  el('split').disabled = busy || !canSplitRow(row);
  el('merge-prev').disabled = busy || idx <= 0;
  el('merge-next').disabled = busy || idx < 0 || idx >= rows.length - 1;
  el('delete').disabled = busy || !row;
  el('replay').disabled = !row;
  el('undo').disabled = busy || !h.undo.length;
  el('redo').disabled = busy || !h.redo.length;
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
  updateEditButtons();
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
  if (item) {
    ensureRowIds(item.rows);
    item.duration = 0;
    selectedId = sortRows(item.rows)[0]?.id || null;
  } else {
    selectedId = null;
  }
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
  timeline.rows(sortRows(current.rows), selectedId);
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
  if (playback?.id) { selectedId = playback.id; syncSelectedRow(); updateEditButtons(); }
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

function timingBadgeText(source) {
  if (source === 'whisper_word') return ['Timed', true, 'Word-level Whisper timestamps'];
  if (source === 'visual_estimated') return ['Est. visual', false, 'Estimated from lip movement and pauses'];
  if (source === 'audio_estimated') return ['Est. audio', false, 'Estimated from audio pauses'];
  if (source === 'proportional_estimated') return ['Est. prop.', false, 'Estimated proportionally by text length'];
  if (source === 'manual') return ['Edited', false, 'Manually adjusted timing'];
  return ['', false, ''];
}

function applyTimingBadge(badge, source) {
  const [badgeLabel, isTimed, badgeTitle] = timingBadgeText(source);
  if (badgeLabel) {
    badge.hidden = false;
    badge.textContent = badgeLabel;
    badge.classList.toggle('timed', isTimed);
    badge.title = badgeTitle;
  } else {
    badge.hidden = true;
    badge.textContent = '';
    badge.classList.remove('timed');
    badge.title = '';
  }
}

function moveRowNode(movedId = null) {
  const container = el('rows');
  const sorted = sortRows(current?.rows || []);
  const nodes = Array.from(container.children);
  if (nodes.length !== sorted.length || sorted.some(r => !nodes.some(n => n.dataset.cueId === r.id))) {
    renderRows();
    return;
  }
  const domOrder = nodes.map(n => n.dataset.cueId);
  const targetOrder = sorted.map(r => r.id);
  if (domOrder.every((id, idx) => id === targetOrder[idx])) {
    syncSelectedRow();
    refreshPreview();
    return;
  }
  const focusDesc = describeFocus(document.activeElement);
  const moveEl = (node, refNode) => {
    if (typeof container.moveBefore === 'function') {
      try {
        container.moveBefore(node, refNode);
        return;
      } catch {}
    }
    container.insertBefore(node, refNode);
  };
  if (movedId) {
    const targetIdx = targetOrder.indexOf(movedId);
    const movedNode = findRowNode(movedId);
    if (targetIdx >= 0 && movedNode) {
      const others = Array.from(container.children).filter(n => n !== movedNode);
      const refNode = others[targetIdx] || null;
      if (movedNode.nextElementSibling !== refNode) moveEl(movedNode, refNode);
    }
  }
  const afterNodes = Array.from(container.children).map(n => n.dataset.cueId);
  if (!afterNodes.every((id, idx) => id === targetOrder[idx])) {
    for (let i = 0; i < sorted.length; i++) {
      const want = findRowNode(sorted[i].id);
      const currentAt = container.children[i] || null;
      if (want && want !== currentAt) moveEl(want, currentAt);
    }
  }
  syncSelectedRow();
  restoreFocus(focusDesc);
  refreshPreview();
}

function renderRows(focusTarget = null, {syncTimeline = true} = {}) {
  pendingReorderRowId = null;
  const focusDesc = describeFocus(focusTarget || document.activeElement);
  el('rows').replaceChildren();
  const sorted = sortRows(current?.rows || []);
  ensureRowIds(sorted);
  if (sorted.length && (!selectedId || !sorted.some(r => r.id === selectedId))) {
    selectedId = sorted[0].id;
  }
  for (const row of sorted) {
    const node = document.createElement('article');
    node.dataset.cueId = row.id;
    node.classList.toggle('lr-selected', row.id === selectedId);
    node.innerHTML = '<div class="lr-bar"><button class="small-btn" aria-label="Play cue">▶</button><input type="number" min="0" step=".001" aria-label="Cue start seconds">–<input type="number" min="0" step=".001" aria-label="Cue end seconds"><span class="lr-timing" hidden></span><button class="small-btn" aria-label="Remove cue">×</button></div><textarea aria-label="Estimated speech"></textarea>';
    const [listen, remove] = node.querySelectorAll('button');
    const badge = node.querySelector('.lr-timing');
    applyTimingBadge(badge, row.timing_source);
    node.onfocusin = () => {
      if (selectedId !== row.id) {
        selectedId = row.id;
        syncSelectedRow();
        updateEditButtons();
      }
    };
    node.onclick = e => {
      if (selectedId !== row.id) {
        selectedId = row.id;
        syncSelectedRow();
        updateEditButtons();
      }
      if (!e.target.closest('button,input,textarea')) seek(row.start_ms);
    };
    listen.onclick = () => play(row.start_ms, row.end_ms, row);
    remove.onclick = () => {
      if (!confirm('Remove this subtitle?')) return;
      const before = cloneRows(current.rows);
      current.rows = current.rows.filter(r => r.id !== row.id);
      pushUndo(before);
      renderRows();
      changed();
    };
    const timeInputs = node.querySelectorAll('input');
    const [startInput, endInput] = timeInputs;
    startInput.value = seconds(row.start_ms);
    endInput.value = seconds(row.end_ms);
    let pairTxn = null, pairDirty = false, committingPair = false;
    const captureTxn = () => {
      if (pairTxn) return;
      pairTxn = {
        beforeRows: cloneRows(current.rows),
        start_ms: row.start_ms,
        end_ms: row.end_ms,
        timing_source: row.timing_source,
        words: row.words ? row.words.map(w => ({...w})) : undefined,
        dirty: !!current.dirty,
      };
    };
    const clearTimeError = () => {
      startInput.removeAttribute('aria-invalid');
      endInput.removeAttribute('aria-invalid');
      message('');
    };
    const parsePair = () => [
      startInput.value.trim() ? ms(startInput.valueAsNumber) : NaN,
      endInput.value.trim() ? ms(endInput.valueAsNumber) : NaN,
    ];
    const rollbackTimePair = (errorMsg = '', {keepTxn = false} = {}) => {
      if (!pairTxn) return;
      row.start_ms = pairTxn.start_ms;
      row.end_ms = pairTxn.end_ms;
      row.timing_source = pairTxn.timing_source;
      if (pairTxn.words) row.words = pairTxn.words.map(w => ({...w}));
      else delete row.words;
      current.dirty = pairTxn.dirty;
      startInput.value = seconds(row.start_ms);
      endInput.value = seconds(row.end_ms);
      startInput.removeAttribute('aria-invalid');
      endInput.removeAttribute('aria-invalid');
      applyTimingBadge(badge, row.timing_source);
      timeline.rows(sortRows(current.rows), selectedId);
      refreshPreview();
      save();
      update();
      message(errorMsg, !!errorMsg);
      pairDirty = false;
      if (!keepTxn) pairTxn = null;
    };
    const commitTimePair = (nextTarget = null) => {
      if (committingPair || !pairDirty || !pairTxn) {
        if (!nextTarget || (nextTarget !== startInput && nextTarget !== endInput)) {
          pairTxn = null; pairDirty = false;
        }
        return;
      }
      committingPair = true;
      try {
        const [candStart, candEnd] = parsePair();
        const err = validateCueRange(row, candStart, candEnd);
        if (err) {
          rollbackTimePair(err + ' Reverted to previous valid timestamps.');
          return;
        }
        clearTimeError();
        if (candStart === pairTxn.start_ms && candEnd === pairTxn.end_ms) {
          rollbackTimePair('');
          return;
        }
        row.start_ms = candStart;
        row.end_ms = candEnd;
        delete row.words;
        row.timing_source = 'manual';
        applyTimingBadge(badge, row.timing_source);
        pushUndo(pairTxn.beforeRows);
        current.dirty = true;
        current.rows = sortRows(current.rows);
        const timelineOrder = Array.from(el('clips').children).map(n => n.dataset.cueId);
        const sortedOrder = current.rows.map(r => r.id);
        const sameTimeline = timelineOrder.length === sortedOrder.length && timelineOrder.every((v, i) => v === sortedOrder[i]);
        if (!sameTimeline) timeline.rows(current.rows, selectedId);
        else timeline.setSelected(selectedId);
        if (pointerDownInRows) {
          pendingReorderRowId = row.id;
          syncSelectedRow();
          refreshPreview();
        } else {
          moveRowNode(row.id);
        }
        save();
        update();
      } finally {
        pairTxn = null; pairDirty = false;
        committingPair = false;
      }
    };
    timeInputs.forEach(input => {
      input.onfocus = captureTxn;
      input.oninput = () => {
        captureTxn();
        pairDirty = true;
        const [candStart, candEnd] = parsePair();
        const err = validateCueRange(row, candStart, candEnd);
        if (err) {
          startInput.setAttribute('aria-invalid', 'true');
          endInput.setAttribute('aria-invalid', 'true');
          message(err, true);
          return;
        }
        clearTimeError();
        row.start_ms = candStart;
        row.end_ms = candEnd;
        delete row.words;
        row.timing_source = 'manual';
        applyTimingBadge(badge, row.timing_source);
        timeline.rows(sortRows(current.rows), selectedId);
        refreshPreview();
        updateEditButtons();
      };
      input.onkeydown = e => {
        if (e.key === 'Enter') {
          e.preventDefault();
          commitTimePair(input);
        } else if (e.key === 'Escape') {
          e.preventDefault();
          e.stopPropagation();
          rollbackTimePair('', {keepTxn: true});
        }
      };
      input.onblur = e => {
        if (e.relatedTarget === startInput || e.relatedTarget === endInput) return;
        commitTimePair(e.relatedTarget || null);
      };
    });
    const text = node.querySelector('textarea');
    text.value = row.text;
    let beforeText = null, textDirty = false;
    text.onfocus = () => { beforeText = cloneRows(current.rows); textDirty = false; };
    const trackCursor = () => { row._cursor = text.selectionStart; };
    text.onkeyup = trackCursor;
    text.onmouseup = trackCursor;
    text.onselect = trackCursor;
    text.oninput = () => {
      textDirty = true;
      row.text = text.value;
      row._cursor = text.selectionStart;
      if (row.words || row.timing_source === 'whisper_word') {
        delete row.words;
        row.timing_source = 'manual';
        applyTimingBadge(badge, row.timing_source);
      }
      current.dirty = true;
      timeline.updateCueText(row.id, row.text);
      refreshPreview();
      save();
      updateEditButtons();
      for (const id of ['copy','txt','srt','to-speech','dub-open']) el(id).disabled = !current?.rows.length;
      el('preview').disabled = !current?.rows.length;
    };
    text.onblur = () => {
      if (textDirty && beforeText) pushUndo(beforeText);
      beforeText = null; textDirty = false;
      updateEditButtons();
    };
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
          const before = cloneRows(current.rows);
          row.text = alt;
          text.value = alt;
          delete row.words;
          if (row.timing_source === 'whisper_word') {
            row.timing_source = row.mode === 'lip' ? 'visual_estimated' : 'audio_estimated';
            applyTimingBadge(badge, row.timing_source);
          }
          pushUndo(before);
          changed();
        };
        alts.append(btn);
      }
      node.append(alts);
    }
    el('rows').append(node);
  }
  if (syncTimeline) timeline.rows(sorted, selectedId);
  restoreFocus(focusDesc);
  refreshPreview();
}
function changed() {
  current.dirty = true;
  timeline.rows(sortRows(current.rows), selectedId);
  refreshPreview();
  save();
  update();
}
function finish(draft,record) {
  const {result:r} = record;
  if (record.status==='completed' && r) {
    const before = cloneRows(draft.rows);
    const cues = r.cues?.length ? r.cues : [r];
    draft.rows = draft.rows.filter(row => !cues.some(cue =>
      row.end_ms > cue.start_ms && row.start_ms < cue.end_ms));
    let firstAdded = null;
    for (const cue of cues) {
      const item = {
        id: nextId(),
        start_ms: cue.start_ms,
        end_ms: cue.end_ms,
        text: cue.estimated_transcript,
        alternatives: cue.alternatives || [],
        mode: cue.mode || r.mode || 'lip',
        language: cue.language || r.language || null,
        anchor: cue.start_ms,
        track: cue.track || [],
        timing_source: cue.timing_source || 'estimated',
        ...(cue.words ? {words: cue.words} : {}),
      };
      if (!firstAdded) firstAdded = item.id;
      draft.rows.push(item);
    }
    if (firstAdded) selectedId = firstAdded;
    pushUndo(before);
    showPanel(false);
    renderRows();
    const cov = r.face_coverage != null ? 'Face visible in '+(r.face_coverage*100).toFixed(1)+'% of frames · ' : '';
    const multi = cues.length > 1 ? cues.length + ' subtitles · ' : '';
    message(multi+cov+r.elapsed_s+' s processing. '+(r.warnings || []).join(' '));
    draft.dirty = true;
  } else message(record.error || 'Analysis cancelled.',!!record.error);
  delete draft.job;
  save(); update();
}

// Subtitle editing operations -------------------------------------------------------------------------------------------
function splitSelected() {
  if (!current) return;
  const rows = sortRows(current.rows);
  const row = rows.find(r => r.id === selectedId);
  if (!canSplitRow(row)) return;
  const wordsText = row.text.trim().split(/\s+/).filter(Boolean);
  const dur = row.end_ms - row.start_ms;
  const playMs = ms(video.currentTime);
  const playInside = playMs > row.start_ms + 200 && playMs < row.end_ms - 200;

  // Compute cumulative character weight fractions per word boundary 1..N-1.
  const weights = [0];
  for (const w of wordsText) weights.push(weights[weights.length - 1] + w.length + 1);
  const totalW = weights[weights.length - 1] || 1;

  let splitIdx = 1;
  let splitMs = row.start_ms + Math.round(dur / 2);

  if (playInside) {
    if (row.words?.length === wordsText.length) {
      let bestDist = Infinity;
      for (let k = 1; k < wordsText.length; k++) {
        const mid = (row.words[k - 1].end_ms + row.words[k].start_ms) / 2;
        const d = Math.abs(mid - playMs);
        if (d < bestDist) { bestDist = d; splitIdx = k; }
      }
      const boundary = Math.round((row.words[splitIdx - 1].end_ms + row.words[splitIdx].start_ms) / 2);
      splitMs = clamp(Math.abs(boundary - playMs) <= 250 ? boundary : playMs, row.start_ms + 200, row.end_ms - 200);
    } else {
      const targetFrac = (playMs - row.start_ms) / dur;
      let bestDist = Infinity;
      for (let k = 1; k < wordsText.length; k++) {
        const d = Math.abs(weights[k] / totalW - targetFrac);
        if (d < bestDist) { bestDist = d; splitIdx = k; }
      }
      splitMs = playMs;
    }
  } else {
    const cursor = typeof row._cursor === 'number' && row._cursor > 0 && row._cursor < row.text.length
      ? row._cursor : null;
    if (cursor !== null) {
      const prefixWords = row.text.slice(0, cursor).trim().split(/\s+/).filter(Boolean).length;
      splitIdx = clamp(prefixWords, 1, wordsText.length - 1);
    } else {
      let bestDist = Infinity;
      for (let k = 1; k < wordsText.length; k++) {
        const d = Math.abs(weights[k] / totalW - 0.5);
        if (d < bestDist) { bestDist = d; splitIdx = k; }
      }
    }
    if (row.words?.length === wordsText.length) {
      const boundary = Math.round((row.words[splitIdx - 1].end_ms + row.words[splitIdx].start_ms) / 2);
      splitMs = clamp(boundary, row.start_ms + 200, row.end_ms - 200);
    } else {
      const frac = weights[splitIdx] / totalW;
      splitMs = clamp(row.start_ms + Math.round(dur * frac), row.start_ms + 200, row.end_ms - 200);
    }
  }

  const leftWords = wordsText.slice(0, splitIdx).join(' ');
  const rightWords = wordsText.slice(splitIdx).join(' ');
  if (!leftWords || !rightWords || splitMs <= row.start_ms || splitMs >= row.end_ms) return;

  const before = cloneRows(current.rows);
  const origEnd = row.end_ms;
  const fullTrack = row.track || [];
  const anchor = row.anchor ?? row.start_ms;
  const splitFrame = Math.max(0, Math.round((splitMs - anchor) / 40));
  const leftTrack = fullTrack.slice(0, splitFrame);
  const rightTrack = fullTrack.slice(splitFrame);

  const clampSliceWords = (slice, lo, hi) => {
    if (!slice?.length) return null;
    const out = [];
    for (const w of slice) {
      const ws = clamp(w.start_ms, lo, hi);
      const we = clamp(w.end_ms, ws, hi);
      if (we <= ws) return null;
      out.push({...w, start_ms: ws, end_ms: we});
    }
    return out;
  };
  const hasWords = row.words?.length === wordsText.length;
  const leftWordsMeta = hasWords ? clampSliceWords(row.words.slice(0, splitIdx), row.start_ms, splitMs) : null;
  const rightWordsMeta = hasWords ? clampSliceWords(row.words.slice(splitIdx), splitMs, origEnd) : null;

  const rightRow = {
    ...row,
    id: nextId(),
    start_ms: splitMs,
    end_ms: origEnd,
    text: rightWords,
    alternatives: [],
    anchor: splitMs,
    track: rightTrack,
    timing_source: rightWordsMeta ? row.timing_source : (row.timing_source === 'whisper_word' ? 'manual' : row.timing_source),
    ...(rightWordsMeta ? {words: rightWordsMeta} : {}),
  };
  if (!rightWordsMeta) delete rightRow.words;

  if (leftWordsMeta) {
    row.words = leftWordsMeta;
  } else {
    delete row.words;
    if (row.timing_source === 'whisper_word') row.timing_source = 'manual';
  }
  row.end_ms = splitMs;
  row.text = leftWords;
  row.alternatives = [];
  row.track = leftTrack;
  delete row._cursor;

  current.rows.push(rightRow);
  pushUndo(before);
  selectedId = rightRow.id;
  current.dirty = true;
  renderRows();
  save();
  update();
}

function joinCueText(a, b) {
  const left = a.trim();
  const right = b.trim();
  if (!left) return right;
  if (!right) return left;
  return left + ' ' + right;
}

function mergeSelected(dir) {
  if (!current) return;
  const rows = sortRows(current.rows);
  const idx = rows.findIndex(r => r.id === selectedId);
  const targetIdx = idx + dir;
  if (idx < 0 || targetIdx < 0 || targetIdx >= rows.length) return;
  const first = dir < 0 ? rows[targetIdx] : rows[idx];
  const second = dir < 0 ? rows[idx] : rows[targetIdx];

  const before = cloneRows(current.rows);
  const gap = second.start_ms - first.end_ms;
  first.text = joinCueText(first.text, second.text);
  first.end_ms = second.end_ms;
  first.alternatives = [];
  if (first.words && second.words) {
    first.words = [...first.words.map(w => ({...w})), ...second.words.map(w => ({...w}))];
  } else {
    delete first.words;
    if (first.timing_source === 'whisper_word') first.timing_source = 'manual';
  }
  if (gap >= 0 && gap <= 40 && first.track?.length && second.track?.length) {
    first.track = [...first.track, ...second.track];
  } else {
    first.track = [];
  }
  current.rows = current.rows.filter(r => r.id !== second.id);
  pushUndo(before);
  selectedId = first.id;
  current.dirty = true;
  renderRows();
  save();
  update();
}

function addCueAtPlayhead() {
  if (!current || !current.duration) return;
  const rows = sortRows(current.rows);
  const t = clamp(ms(video.currentTime), 0, Math.max(0, current.duration - 200));

  let slot = null;
  // Build free intervals between existing cues.
  const gaps = [];
  let cursor = 0;
  for (const r of rows) {
    if (r.start_ms - cursor >= 200) gaps.push([cursor, r.start_ms]);
    cursor = Math.max(cursor, r.end_ms);
  }
  if (current.duration - cursor >= 200) gaps.push([cursor, current.duration]);

  const enclosing = gaps.find(([gs, ge]) => t >= gs && t <= ge - 200);
  if (enclosing) {
    const [gs, ge] = enclosing;
    const start = clamp(t, gs, ge - 200);
    slot = [start, Math.min(ge, start + 2000)];
  } else {
    const nextGap = gaps.find(([, ge]) => ge > t);
    if (nextGap) slot = [nextGap[0], Math.min(nextGap[1], nextGap[0] + 2000)];
  }
  if (!slot) {
    message('No empty timeline space around playhead to add a cue.', true);
    return;
  }
  const before = cloneRows(current.rows);
  const item = {
    id: nextId(),
    start_ms: slot[0],
    end_ms: slot[1],
    text: 'New subtitle',
    alternatives: [],
    timing_source: 'manual',
    track: [],
  };
  current.rows.push(item);
  pushUndo(before);
  selectedId = item.id;
  current.dirty = true;
  showPanel(false);
  renderRows();
  save();
  update();
  findRowNode(item.id)?.querySelector('textarea')?.focus();
}

function deleteSelected() {
  if (!current || !selectedId) return;
  const rows = sortRows(current.rows);
  const idx = rows.findIndex(r => r.id === selectedId);
  if (idx < 0) return;
  const before = cloneRows(current.rows);
  current.rows = current.rows.filter(r => r.id !== selectedId);
  const remaining = sortRows(current.rows);
  selectedId = remaining[Math.min(idx, remaining.length - 1)]?.id || null;
  pushUndo(before);
  current.dirty = true;
  renderRows();
  save();
  update();
}

function replaySelected() {
  if (!current || !selectedId) return;
  const row = current.rows.find(r => r.id === selectedId);
  if (row) play(row.start_ms, row.end_ms, row);
}

function undo() {
  if (!current) return;
  const h = getHistory(current);
  if (!h.undo.length) return;
  h.redo.push(cloneRows(current.rows));
  current.rows = h.undo.pop();
  ensureRowIds(current.rows);
  current.dirty = true;
  renderRows();
  save();
  update();
}

function redo() {
  if (!current) return;
  const h = getHistory(current);
  if (!h.redo.length) return;
  h.undo.push(cloneRows(current.rows));
  current.rows = h.redo.pop();
  ensureRowIds(current.rows);
  current.dirty = true;
  renderRows();
  save();
  update();
}

el('add').onclick = addCueAtPlayhead;
el('split').onclick = splitSelected;
el('merge-prev').onclick = () => mergeSelected(-1);
el('merge-next').onclick = () => mergeSelected(1);
el('delete').onclick = deleteSelected;
el('replay').onclick = replaySelected;
el('undo').onclick = undo;
el('redo').onclick = redo;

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
    const limit = maxDubCues();
    el('dub-count').textContent = rows.length + ' / ' + limit + ' subtitles';
    if (rows.length > limit) {
      el('dub-msg').textContent = 'Dubbing supports at most ' + limit + ' subtitles. Merge or shorten cues first.';
      el('dub-run').disabled = true;
    } else {
      el('dub-run').disabled = false;
    }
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
dialog.onkeydown = e => {
  e.stopPropagation();
  if (loading || current?.job) return;
  const activeTag = document.activeElement?.tagName;
  const inText = ['TEXTAREA', 'INPUT', 'SELECT'].includes(activeTag);
  const mod = e.ctrlKey || e.metaKey;
  if (mod && !inText) {
    const k = e.key.toLowerCase();
    if (k === 'z' && !e.shiftKey) { e.preventDefault(); undo(); return; }
    if (k === 'y' || (k === 'z' && e.shiftKey)) { e.preventDefault(); redo(); return; }
  }
  if (!inText && !mod && !e.altKey) {
    if (e.key.toLowerCase() === 's') { e.preventDefault(); splitSelected(); return; }
    if (e.key === ' ' && activeTag !== 'BUTTON' && !document.activeElement?.classList.contains('lr-clip')) {
      e.preventDefault();
      el('toggle').click();
    }
  }
};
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
