import {createTimeline} from './lipTimeline.js';
import {
  UNASSIGNED_COLOR,
  activeSpeaker,
  cloneAnchor,
  cloneSpeakers,
  createSpeaker,
  cueCountBySpeaker,
  ensureDraftSpeakers,
  formatSpeakerExport,
  setSpeakerAnchor,
  speakerAnchor,
  speakerById,
  syncSpeakerSeq,
} from './lipSpeakers.js';

// Session-scoped drafts and job IDs are kept separately for each source revision.
const el = id => document.getElementById('lip-' + id);
const base = 'api/video/lipread';
const dialog = el('dialog'), video = el('video'), boxes = el('boxes');
const dlDialog = el('download-dialog');
const dubDialog = el('dub-dialog');
const rmDialog = el('speaker-remove-dialog');
const storageKey = location.pathname + ':lip-drafts-v1';
let drafts = [], current, api, statusInfo = null, loading = false, polling, stopAt, drawing, serial = 0;
let playback, animation, returnFocus = null, callbacks = {}, dubVoice = null;
let selectedId = null, cueSeq = 0;
let pointerDownInRows = false, pendingReorderRowId = null;
let speakerPanelOpen = false, showCaptionNames = true;
let dubModels = [], dubVoiceTargetId = null, dubMissingRefs = new Set();
let queueCancelRequested = false;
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
syncSpeakerSeq(drafts);
for (const d of drafts) ensureDraftSpeakers(d, drafts);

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
function captureState(draft = current) {
  return {
    rows: cloneRows(draft?.rows || []),
    speakers: cloneSpeakers(draft?.speakers || []),
    activeSpeakerId: draft?.activeSpeakerId || null,
  };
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
function pushUndo(before) {
  if (!current) return;
  const h = getHistory(current);
  const snap = Array.isArray(before)
    ? {rows: cloneRows(before), speakers: cloneSpeakers(current.speakers), activeSpeakerId: current.activeSpeakerId}
    : {
        rows: cloneRows(before.rows),
        speakers: cloneSpeakers(before.speakers ?? current.speakers),
        activeSpeakerId: before.activeSpeakerId ?? current.activeSpeakerId,
      };
  h.undo.push(snap);
  if (h.undo.length > 50) h.undo.shift();
  h.redo.length = 0;
}
function syncTimelineRows() {
  timeline.rows(sortRows(current?.rows || []), selectedId, current?.speakers || [], {showCaptionNames});
}
function filteredRows(draft = current) {
  const rows = sortRows(draft?.rows || []);
  const filter = el('filter')?.value || 'all';
  if (filter === 'selected') {
    const actId = activeSpeaker(draft)?.id;
    return rows.filter(r => r.speaker_id === actId);
  }
  if (filter === 'unassigned') {
    return rows.filter(r => !r.speaker_id);
  }
  return rows;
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
    const before = captureState();
    const bRow = before.rows.find(r => r.id === id);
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
    const sortedIds = filteredRows(current).map(r => r.id);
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
  el('subtitles').textContent = formatSpeakerExport(sortRows(current.rows), current.speakers || [], 'srt', {
    includeSpeakers: !!el('export-names')?.checked || (current.speakers?.length || 0) > 1,
    stamp,
  });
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
  if (!e.target.closest('#lip-export') || e.target.closest('#lip-export button')) el('export').open=false;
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
function validateCueRange(row, startMs, endMs, speakerId = row?.speaker_id) {
  if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return 'Enter valid start and end timestamps.';
  if (startMs < 0) return 'Start time cannot be negative.';
  if (current?.duration > 0 && endMs > current.duration) return 'End time exceeds the video duration.';
  if (endMs <= startMs) return 'End time must follow start time.';
  const targetSid = speakerId ?? null;
  for (const other of current?.rows || []) {
    if (other !== row && other.id !== row?.id && (other.speaker_id ?? null) === targetSid
        && startMs < other.end_ms && endMs > other.start_ms) {
      return 'Subtitle times cannot overlap another cue for the same speaker.';
    }
  }
  return null;
}
function updateRowInPlace(row) {
  const rowEl = findRowNode(row.id);
  if (!rowEl) return;
  const spk = speakerById(current, row.speaker_id);
  rowEl.style.setProperty('--cue', spk ? spk.color : UNASSIGNED_COLOR);
  const inputs = rowEl.querySelectorAll('input');
  if (inputs[0]) { inputs[0].value = seconds(row.start_ms); inputs[0].removeAttribute('aria-invalid'); }
  if (inputs[1]) { inputs[1].value = seconds(row.end_ms); inputs[1].removeAttribute('aria-invalid'); }
  const sel = rowEl.querySelector('.lr-cue-speaker');
  if (sel) sel.value = row.speaker_id || '';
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
  else if (target.tagName === 'SELECT' && target.classList.contains('lr-cue-speaker')) control = 'speaker';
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
    else if (desc.control === 'speaker') target = rowNode.querySelector('.lr-cue-speaker');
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
  const allRows = sortRows(current?.rows || []);
  const visRows = filteredRows(current);
  if (selectedId && !allRows.some(r => r.id === selectedId)) selectedId = visRows[0]?.id || allRows[0]?.id || null;
  if (!selectedId && allRows.length) selectedId = visRows[0]?.id || allRows[0].id;
  const row = allRows.find(r => r.id === selectedId) || null;
  const vIdx = visRows.findIndex(r => r.id === selectedId);
  const prevRow = vIdx > 0 ? visRows[vIdx - 1] : null;
  const nextRow = vIdx >= 0 && vIdx < visRows.length - 1 ? visRows[vIdx + 1] : null;
  const samePrev = !!(row && prevRow && (prevRow.speaker_id ?? null) === (row.speaker_id ?? null));
  const sameNext = !!(row && nextRow && (nextRow.speaker_id ?? null) === (row.speaker_id ?? null));
  const h = getHistory(current);

  el('add').disabled = busy || !playable;
  el('split').disabled = busy || !canSplitRow(row);
  el('merge-prev').disabled = busy || !samePrev;
  el('merge-next').disabled = busy || !sameNext;
  el('delete').disabled = busy || !row;
  el('replay').disabled = !row;
  el('undo').disabled = busy || !h.undo.length;
  el('redo').disabled = busy || !h.redo.length;
}
function renderSpeakers() {
  if (!current) {
    el('speaker-pills').replaceChildren();
    el('speaker-panel').hidden = true;
    el('speaker-edit').setAttribute('aria-expanded', 'false');
    el('filter').hidden = true;
    el('run-all').hidden = true;
    el('cc-names').hidden = true;
    return;
  }
  ensureDraftSpeakers(current, drafts);
  const counts = cueCountBySpeaker(current.rows);
  const act = activeSpeaker(current);
  const multi = current.speakers.length > 1 || counts.unassigned > 0;

  const pills = current.speakers.map(spk => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'lr-speaker-pill';
    btn.dataset.speakerId = spk.id;
    btn.setAttribute('aria-pressed', String(spk.id === act?.id));
    btn.style.setProperty('--spk', spk.color);
    const sw = document.createElement('span');
    sw.className = 'lr-swatch';
    const nameEl = document.createElement('span');
    nameEl.className = 'lr-spk-text';
    nameEl.textContent = spk.name;
    btn.append(sw, nameEl);
    const n = counts.bySpeaker.get(spk.id) || 0;
    if (n > 0) {
      const cnt = document.createElement('span');
      cnt.className = 'lr-pill-count';
      cnt.textContent = String(n);
      btn.append(cnt);
    }
    if (spk.muted) {
      const mut = document.createElement('span');
      mut.className = 'lr-note';
      mut.textContent = '🔇';
      btn.title = spk.name + ' (muted in dubbing)';
      btn.append(mut);
    }
    btn.onclick = () => {
      if (!current || current.activeSpeakerId === spk.id) return;
      current.activeSpeakerId = spk.id;
      current.speaker = cloneAnchor(speakerAnchor(spk));
      clearBoxes();
      renderSpeakers();
      if (el('filter').value === 'selected') renderRows();
      save();
      update();
    };
    return btn;
  });
  el('speaker-pills').replaceChildren(...pills);

  el('speaker-edit').setAttribute('aria-expanded', String(speakerPanelOpen));
  el('speaker-panel').hidden = !speakerPanelOpen;
  if (speakerPanelOpen && act) {
    if (document.activeElement !== el('speaker-name')) el('speaker-name').value = act.name;
    el('speaker-color').value = act.color;
    el('speaker-vis').checked = act.visible !== false;
    el('speaker-mute').checked = !!act.muted;
    el('speaker-remove').disabled = current.speakers.length <= 1;
  }

  el('filter').hidden = !multi;
  if (!multi && el('filter').value !== 'all') el('filter').value = 'all';
  el('run-all').hidden = current.speakers.length <= 1;
  el('cc-names').hidden = !multi;
  el('cc-names').setAttribute('aria-pressed', String(showCaptionNames));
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
  el('speaker-add').disabled = busy || !playable;
  el('speaker-edit').disabled = busy || !playable;
  for (const id of ['speaker-name', 'speaker-color', 'speaker-vis', 'speaker-mute']) {
    el(id).disabled = busy || !playable;
  }
  el('speaker-remove').disabled = busy || !playable || (current?.speakers?.length || 0) <= 1;
  for (const pill of el('speaker-pills').children) {
    pill.disabled = !playable || loading;
  }
  el('select').disabled = !statusInfo || !ok || mode === 'audio';
  el('clear').disabled = mode === 'audio';
  boxes.inert = busy;
  el('run').disabled = busy || !statusInfo || !ok || !!drawing;
  el('run-all').disabled = busy || !statusInfo || !ok || !!drawing || (current?.speakers?.length || 0) <= 1;
  el('cancel').hidden = !job;
  el('cancel').disabled = !job?.id;
  el('files').disabled = busy || !drafts.length;
  el('import').disabled = busy;
  el('play').disabled = !ok || busy;
  el('next').disabled = !ok || current.duration-b < 520;
  el('length').textContent = !playable ? ''
    : ok ? (chunks > 1 ? seconds(b-a)+' s · '+chunks+' chunks' : seconds(b-a)+' s')
    : 'Choose 0.52–' + Math.round(maxMs()/1000) + ' s inside the video';
  const act = activeSpeaker(current);
  const anc = speakerAnchor(act);
  el('speaker').textContent = mode === 'audio'
    ? 'Whole soundtrack · assigned to Unassigned'
    : (anc ? (act.name + ' · Selected at ' + seconds(anc.at_ms) + ' s')
      : (current?.speakers?.length > 1 ? (act.name + ' · Automatic face') : 'Automatic · one face'));
  if (!statusInfo) {
    el('mode-note').textContent = '';
  } else if (!info.ready) {
    el('mode-note').textContent = 'Download needed (' + formatBytes(info.download_bytes) + ') on first run';
  } else if (mode === 'audio') {
    el('mode-note').textContent = 'Audio only does not isolate speakers; results go to Unassigned for manual assignment.';
  } else if (mode === 'lip' && current?.has_audio) {
    el('mode-note').textContent = 'Audio detected. Switch modes to transcribe sound.';
  } else if (current && current.has_audio === false) {
    el('mode-note').textContent = 'Silent video · lip motion only';
  } else {
    el('mode-note').textContent = '';
  }
  if (mode === 'audiovisual') {
    el('mode-note').textContent += (el('mode-note').textContent ? ' ' : '')
      + 'Whisper transcribes the whole soundtrack. Face tracking does not isolate a speaker and cannot isolate a voice.';
  }
  const noRows = !current?.rows.length;
  for (const id of ['copy','txt','srt','json','to-speech','dub-open']) el(id).disabled = noRows;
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
  const act = activeSpeaker(current);
  if (act) setSpeakerAnchor(act, null);
  if (current) current.speaker = null;
  update();
}
function setRange(a,b,preview=false) {
  el('in').value = seconds(a);
  el('out').value = seconds(b);
  stopAt = null;
  if (preview) { clearBoxes(); update(); return; }
  const act = activeSpeaker(current);
  const anc = speakerAnchor(act);
  if (anc && a <= anc.at_ms && anc.at_ms < b) {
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
  queueCancelRequested = false;
  speakerPanelOpen = false;
  el('retry').hidden = true;
  video.pause();
  clearBoxes();
  playback = null;
  stopAt = null;
  current = item;
  if (item) {
    ensureDraftSpeakers(item, drafts);
    ensureRowIds(item.rows);
    item.speaker = cloneAnchor(speakerAnchor(activeSpeaker(item)));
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
  renderSpeakers();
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
    ensureDraftSpeakers(draft, drafts);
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
  syncTimelineRows();
  const r = current.range;
  if (r && valid(r.start_ms,r.end_ms)) {
    el('in').value = seconds(r.start_ms);
    el('out').value = seconds(r.end_ms);
  } else setRange(0, Math.min(maxMs(),current.duration));
  sizePicture();
  renderSpeakers();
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
  const t = ms(video.currentTime);
  if (stopAt != null && t >= stopAt) {
    video.pause(); stopAt = null; return;
  }
  if (!drawing && current) {
    boxes.replaceChildren();
    const drawCueBox = row => {
      if (!row?.track?.length) return;
      const frame = Math.floor((t - (row.anchor ?? row.start_ms)) / 40);
      const box = row.track[frame];
      if (!box) return;
      const spk = speakerById(current, row.speaker_id);
      if (spk && spk.visible === false) return;
      const color = spk ? spk.color : UNASSIGNED_COLOR;
      const label = spk && (current.speakers.length > 1 || !row.speaker_id) ? spk.name : '';
      const outline = mark(box, label, color);
      outline.disabled = true;
      outline.style.pointerEvents = 'none';
      outline.setAttribute('aria-hidden', 'true');
    };
    if (playback?.track?.length) {
      drawCueBox(playback);
    } else {
      for (const r of sortRows(current.rows)) {
        if (t >= r.start_ms && t < r.end_ms) drawCueBox(r);
      }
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
    const r = range();
    const anc = speakerAnchor(activeSpeaker(current));
    if (anc && !(r.start_ms <= anc.at_ms && anc.at_ms < r.end_ms)) clearChoice();
    else update();
    if (valid(r.start_ms, r.end_ms)) { current.range = r; save(); }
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

function mark(box,label,color=null) {
  const button = document.createElement('button');
  button.textContent = label;
  ['left','top','width','height'].forEach((p,i) => button.style[p] = 100*box[i]+'%');
  if (color) {
    button.style.borderColor = color;
    button.style.background = color + '22';
  }
  boxes.append(button);
  return button;
}
function pick(box) {
  if (Math.min(box[2],box[3])<.025) return;
  const act = activeSpeaker(current);
  const anchor = {at_ms:drawing.at_ms,box};
  if (act) setSpeakerAnchor(act, anchor);
  current.speaker = cloneAnchor(anchor);
  clearBoxes();
  const label = act && current.speakers.length > 1 ? '✓ ' + act.name : '✓';
  mark(box, label, act?.color).onclick = () => el('clear').click();
  save(); update(); message((act?.name || 'Speaker') + ' selected. The tracker will follow this face in both directions.');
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
  const sorted = filteredRows(current);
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
  const allSorted = sortRows(current?.rows || []);
  ensureRowIds(allSorted);
  if (current) ensureDraftSpeakers(current, drafts);
  const visible = filteredRows(current);
  if (visible.length && (!selectedId || !visible.some(r => r.id === selectedId))) {
    selectedId = visible[0].id;
  } else if (!visible.length && allSorted.length && !allSorted.some(r => r.id === selectedId)) {
    selectedId = allSorted[0].id;
  }
  const showSpeakerSelect = !!current && (current.speakers.length > 1 || allSorted.some(r => !r.speaker_id));
  for (const row of visible) {
    const node = document.createElement('article');
    node.dataset.cueId = row.id;
    const rowSpk = speakerById(current, row.speaker_id);
    node.style.setProperty('--cue', rowSpk ? rowSpk.color : UNASSIGNED_COLOR);
    node.classList.toggle('lr-selected', row.id === selectedId);
    node.innerHTML = '<div class="lr-bar"><button class="small-btn" aria-label="Play cue">▶</button><input type="number" min="0" step=".001" aria-label="Cue start seconds">–<input type="number" min="0" step=".001" aria-label="Cue end seconds"><select class="lr-cue-speaker" aria-label="Cue speaker"></select><span class="lr-timing" hidden></span><button class="small-btn" aria-label="Remove cue">×</button></div><textarea aria-label="Estimated speech"></textarea>';
    const [listen, remove] = node.querySelectorAll('button');
    const spkSelect = node.querySelector('.lr-cue-speaker');
    spkSelect.hidden = !showSpeakerSelect;
    spkSelect.replaceChildren(
      new Option('Unassigned', '', false, !row.speaker_id),
      ...(current?.speakers || []).map(s => new Option(s.name, s.id, false, row.speaker_id === s.id)),
    );
    spkSelect.value = row.speaker_id || '';
    spkSelect.onchange = () => {
      const nextSid = spkSelect.value || null;
      if ((row.speaker_id ?? null) === nextSid) return;
      const err = validateCueRange(row, row.start_ms, row.end_ms, nextSid);
      if (err) {
        spkSelect.value = row.speaker_id || '';
        message(err, true);
        return;
      }
      const before = captureState();
      row.speaker_id = nextSid;
      pushUndo(before);
      current.dirty = true;
      renderSpeakers();
      renderRows();
      save();
      update();
    };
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
      if (!e.target.closest('button,input,textarea,select')) seek(row.start_ms);
    };
    listen.onclick = () => play(row.start_ms, row.end_ms, row);
    remove.onclick = () => {
      if (!confirm('Remove this subtitle?')) return;
      const before = captureState();
      current.rows = current.rows.filter(r => r.id !== row.id);
      pushUndo(before);
      renderSpeakers();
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
        beforeState: captureState(),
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
      syncTimelineRows();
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
        pushUndo(pairTxn.beforeState);
        current.dirty = true;
        current.rows = sortRows(current.rows);
        const timelineOrder = Array.from(el('clips').querySelectorAll('.lr-clip')).map(n => n.dataset.cueId);
        const sortedOrder = current.rows.map(r => r.id);
        const sameTimeline = timelineOrder.length === sortedOrder.length && timelineOrder.every((v, i) => v === sortedOrder[i]);
        if (!sameTimeline) syncTimelineRows();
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
        syncTimelineRows();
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
    text.onfocus = () => { beforeText = captureState(); textDirty = false; };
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
      for (const id of ['copy','txt','srt','json','to-speech','dub-open']) el(id).disabled = !current?.rows.length;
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
          const before = captureState();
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
  if (syncTimeline) syncTimelineRows();
  restoreFocus(focusDesc);
  refreshPreview();
}
function changed() {
  current.dirty = true;
  syncTimelineRows();
  refreshPreview();
  save();
  update();
}
function applyResultToSpeaker(draft, r, targetSpeakerId, analyzeRange = null) {
  const cues = r.cues?.length ? r.cues : [r];
  const assignedSpeakerId = r.mode === 'audio' ? null
    : (targetSpeakerId && speakerById(draft, targetSpeakerId) ? targetSpeakerId : null);
  const rStart = analyzeRange?.start_ms ?? cues[0].start_ms;
  const rEnd = analyzeRange?.end_ms ?? cues[cues.length - 1].end_ms;
  const kept = [];
  for (const row of draft.rows) {
    const sameSpeaker = (row.speaker_id ?? null) === (assignedSpeakerId ?? null);
    if (!sameSpeaker) {
      kept.push(row);
      continue;
    }
    const overlapping = cues.filter(cue => row.end_ms > cue.start_ms && row.start_ms < cue.end_ms);
    if (!overlapping.length) {
      kept.push(row);
      continue;
    }
    // Preserve segments extending outside the analyzed range instead of deleting them outright.
    const minNewStart = Math.min(...overlapping.map(c => c.start_ms));
    const maxNewEnd = Math.max(...overlapping.map(c => c.end_ms));
    const leftEnd = Math.min(row.end_ms, minNewStart);
    const rightStart = Math.max(row.start_ms, maxNewEnd);
    const keepLeft = row.start_ms < rStart && (leftEnd - row.start_ms) >= 200;
    const keepRight = row.end_ms > rEnd && (row.end_ms - rightStart) >= 200;
    if (keepLeft && keepRight) {
      const rightPart = {
        ...row,
        id: nextId(),
        start_ms: rightStart,
        end_ms: row.end_ms,
        alternatives: [],
        track: [],
        timing_source: 'manual',
      };
      delete rightPart.words;
      kept.push(rightPart);
    }
    if (keepLeft) {
      const leftRow = {
        ...row,
        end_ms: leftEnd,
        alternatives: [],
        timing_source: 'manual',
      };
      delete leftRow.words;
      kept.push(leftRow);
    } else if (keepRight) {
      const rightRow = {
        ...row,
        start_ms: rightStart,
        alternatives: [],
        anchor: rightStart,
        track: [],
        timing_source: 'manual',
      };
      delete rightRow.words;
      kept.push(rightRow);
    }
  }
  draft.rows = kept;
  let firstAdded = null;
  for (const cue of cues) {
    const item = {
      id: nextId(),
      speaker_id: assignedSpeakerId,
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
  return {firstAdded, cues};
}
async function startNextBatchSpeaker(draft) {
  const batch = draft.batch;
  while (batch && batch.index < batch.ids.length && !queueCancelRequested) {
    const spkId = batch.ids[batch.index];
    const spk = speakerById(draft, spkId);
    if (!spk) {
      batch.index++;
      continue;
    }
    const anc = speakerAnchor(spk);
    const inRange = anc && batch.range.start_ms <= anc.at_ms && anc.at_ms < batch.range.end_ms;
    const payload = {
      ...draft.source,
      ...batch.range,
      speaker: inRange ? anc : null,
      mode: batch.mode,
    };
    if (batch.language) payload.language = batch.language;
    loading = true;
    draft.job = {mode: batch.mode, targetSpeakerId: spk.id, range: {...batch.range}, label: spk.name};
    update();
    message(spk.name + ' (' + (batch.index + 1) + '/' + batch.ids.length + '): Preparing…');
    try {
      const started = await post(base, payload);
      draft.job = {...started, mode: batch.mode, targetSpeakerId: spk.id, range: {...batch.range}, label: spk.name};
      save();
      loading = false;
      update();
      if (current === draft && dialog.open) poll(draft);
      return true;
    } catch (err) {
      batch.failed.push(spk.name + ': ' + err.message);
      batch.index++;
    }
  }
  loading = false;
  delete draft.job;
  const doneCount = batch?.done || 0;
  const fails = batch?.failed || [];
  delete draft.batch;
  queueCancelRequested = false;
  save();
  update();
  if (fails.length) {
    message('Completed ' + doneCount + ' speaker(s). Failed: ' + fails.join('; '), true);
  } else {
    message('Analyzed ' + doneCount + ' speaker(s).');
  }
  return false;
}
function finish(draft,record) {
  const {result:r} = record;
  const jobMeta = draft.job || {};
  const batch = draft.batch;
  if (record.status==='completed' && r) {
    const before = captureState(draft);
    const targetSid = (r.mode || jobMeta.mode) === 'audio' ? null : (jobMeta.targetSpeakerId ?? draft.activeSpeakerId ?? null);
    const {firstAdded, cues} = applyResultToSpeaker(draft, r, targetSid, jobMeta.range || null);
    if (firstAdded) selectedId = firstAdded;
    if (current === draft) pushUndo(before);
    else getHistory(draft).undo.push(before);
    draft.dirty = true;
    if (batch) batch.done = (batch.done || 0) + 1;
    if (current === draft) {
      showPanel(false);
      renderSpeakers();
      renderRows();
    }
    const cov = r.face_coverage != null ? 'Face visible in '+(r.face_coverage*100).toFixed(1)+'% of frames · ' : '';
    const multi = cues.length > 1 ? cues.length + ' subtitles · ' : '';
    const who = jobMeta.label ? jobMeta.label + ': ' : '';
    message(who + multi + cov + r.elapsed_s + ' s processing. ' + (r.warnings || []).join(' '));
  } else {
    const errText = record.error || (record.status === 'cancelled' || queueCancelRequested ? 'Analysis cancelled.' : 'Analysis failed.');
    if (batch && !queueCancelRequested && record.status !== 'cancelled') {
      batch.failed.push((jobMeta.label || 'Speaker') + ': ' + errText);
    } else {
      message(errText, !!(record.error && !queueCancelRequested));
    }
  }
  delete draft.job;
  if (batch) {
    if (queueCancelRequested || record.status === 'cancelled') {
      const doneCount = batch.done || 0;
      delete draft.batch;
      queueCancelRequested = false;
      save(); update();
      message('Batch cancelled. Kept ' + doneCount + ' completed speaker(s).', false);
      return;
    }
    batch.index++;
    if (batch.index < batch.ids.length) {
      startNextBatchSpeaker(draft);
      return;
    }
    const doneCount = batch.done || 0;
    const fails = batch.failed || [];
    delete draft.batch;
    queueCancelRequested = false;
    save(); update();
    if (fails.length) message('Completed ' + doneCount + ' speaker(s). Failed: ' + fails.join('; '), true);
    else if (doneCount > 1) message('Analyzed ' + doneCount + ' speakers.');
    return;
  }
  queueCancelRequested = false;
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

  const before = captureState();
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
  const rows = filteredRows(current);
  const idx = rows.findIndex(r => r.id === selectedId);
  const targetIdx = idx + dir;
  if (idx < 0 || targetIdx < 0 || targetIdx >= rows.length) return;
  const first = dir < 0 ? rows[targetIdx] : rows[idx];
  const second = dir < 0 ? rows[idx] : rows[targetIdx];
  if ((first.speaker_id ?? null) !== (second.speaker_id ?? null)) return;

  const before = captureState();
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
  renderSpeakers();
  renderRows();
  save();
  update();
}

function addCueAtPlayhead() {
  if (!current || !current.duration) return;
  const act = activeSpeaker(current);
  const targetSid = act?.id || null;
  const rows = sortRows(current.rows.filter(r => (r.speaker_id ?? null) === targetSid));
  const t = clamp(ms(video.currentTime), 0, Math.max(0, current.duration - 200));

  let slot = null;
  // Build free intervals inside the active speaker's lane.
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
    message('No empty space in ' + (act?.name || 'this') + ' track around playhead.', true);
    return;
  }
  const before = captureState();
  const item = {
    id: nextId(),
    speaker_id: targetSid,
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
  renderSpeakers();
  renderRows();
  save();
  update();
  findRowNode(item.id)?.querySelector('textarea')?.focus();
}

function deleteSelected() {
  if (!current || !selectedId) return;
  const visBefore = filteredRows(current);
  const visIdx = visBefore.findIndex(r => r.id === selectedId);
  const allBefore = sortRows(current.rows);
  const idx = allBefore.findIndex(r => r.id === selectedId);
  if (idx < 0) return;
  const before = captureState();
  current.rows = current.rows.filter(r => r.id !== selectedId);
  const remainingVis = filteredRows(current);
  const remainingAll = sortRows(current.rows);
  selectedId = remainingVis[Math.min(Math.max(0, visIdx), remainingVis.length - 1)]?.id
    || remainingAll[Math.min(idx, remainingAll.length - 1)]?.id
    || null;
  pushUndo(before);
  current.dirty = true;
  renderSpeakers();
  renderRows();
  save();
  update();
}

function replaySelected() {
  if (!current || !selectedId) return;
  const row = current.rows.find(r => r.id === selectedId);
  if (row) play(row.start_ms, row.end_ms, row);
}

function applySnapshot(snap) {
  current.rows = cloneRows(snap.rows || []);
  if (Array.isArray(snap.speakers) && snap.speakers.length) {
    current.speakers = cloneSpeakers(snap.speakers);
    current.activeSpeakerId = snap.activeSpeakerId ?? current.speakers[0].id;
  }
  ensureDraftSpeakers(current, drafts);
  ensureRowIds(current.rows);
  current.speaker = cloneAnchor(speakerAnchor(activeSpeaker(current)));
  current.dirty = true;
  renderSpeakers();
  renderRows();
  save();
  update();
}
function undo() {
  if (!current) return;
  const h = getHistory(current);
  if (!h.undo.length) return;
  h.redo.push(captureState());
  applySnapshot(h.undo.pop());
}

function redo() {
  if (!current) return;
  const h = getHistory(current);
  if (!h.redo.length) return;
  h.undo.push(captureState());
  applySnapshot(h.redo.pop());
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
  const act = activeSpeaker(draft);
  const targetSpeakerId = mode === 'audio' ? null : (act?.id || null);
  const hasOverlap = draft.rows.some(row =>
    row.end_ms > r.start_ms && row.start_ms < r.end_ms
    && (row.speaker_id ?? null) === (targetSpeakerId ?? null));
  if (hasOverlap) {
    const label = mode === 'audio' ? 'Unassigned' : (act?.name || 'this speaker');
    if (!confirm('Replace overlapping cues for ' + label + ', including their edits, if analysis succeeds?')) return;
  }
  if (!(await ensureModelReady(mode))) return;
  clearBoxes();
  queueCancelRequested = false;
  draft.job = {mode, targetSpeakerId, range: {...r}, label: mode === 'audio' ? 'Unassigned' : act?.name};
  loading = true; update(); message('Preparing…'); el('mouth').hidden=true;
  try {
    const anc = speakerAnchor(act);
    const inRange = anc && r.start_ms <= anc.at_ms && anc.at_ms < r.end_ms;
    const payload = {...draft.source, ...r, speaker: mode==='audio' ? null : (inRange ? anc : null), mode};
    if (language) payload.language = language;
    const started = await post(base, payload);
    draft.job = {...started, mode, targetSpeakerId, range: {...r}, label: draft.job.label};
    save();
    if (current===draft && dialog.open) poll(draft);
  } catch(err) {
    delete draft.job; save();
    if (current===draft) message(err.message,true);
  } finally { loading=false; update(); }
};
el('run-all').onclick = async () => {
  const draft = current, r = range(), mode = selectedMode(), language = selectedLang();
  if (!draft || draft.speakers.length <= 1) return;
  if (mode !== 'lip') {
    // Whisper only processes the full soundtrack once; never run Whisper per speaker.
    el('run').click();
    return;
  }
  const hasAnyOverlap = draft.rows.some(row =>
    row.end_ms > r.start_ms && row.start_ms < r.end_ms && row.speaker_id != null);
  if (hasAnyOverlap && !confirm('Analyze all speakers in range and replace overlapping cues for each speaker if analysis succeeds?')) return;
  if (!(await ensureModelReady(mode))) return;
  clearBoxes();
  queueCancelRequested = false;
  el('mouth').hidden = true;
  draft.batch = {
    ids: draft.speakers.map(s => s.id),
    index: 0,
    mode,
    language,
    range: {...r},
    done: 0,
    failed: [],
  };
  await startNextBatchSpeaker(draft);
};
el('cancel').onclick = async () => {
  const draft = current;
  queueCancelRequested = true;
  try { await post(base+'/'+draft.job.id+'/cancel',{}); }
  catch(err) { if (draft===current) message(err.message,true); }
};

function validatedCues(draft) {
  const rows = sortRows(draft?.rows || []);
  if (!rows.length) {
    message('Analyze speech first.', true);
    return null;
  }
  const lastEndBySpeaker = new Map();
  for (const row of rows) {
    const key = row.speaker_id || '__unassigned__';
    const prevEnd = lastEndBySpeaker.get(key) ?? 0;
    if (!(row.start_ms >= prevEnd && row.end_ms > row.start_ms && row.end_ms <= draft.duration && row.text.trim())) {
      message('Check cue times, same-speaker overlaps and empty text before continuing.', true);
      return null;
    }
    lastEndBySpeaker.set(key, row.end_ms);
  }
  return rows;
}
async function output(kind) {
  const draft = current, rows = validatedCues(draft);
  if (!rows) return;
  const includeSpeakers = !!el('export-names')?.checked;
  const scope = el('export-scope')?.value || 'all';
  const text = formatSpeakerExport(rows, draft.speakers || [], kind, {
    includeSpeakers,
    scope,
    activeSpeakerId: activeSpeaker(draft)?.id || null,
    stamp,
  });
  if (!text.trim()) {
    message('No subtitles match the selected export filter.', true);
    return;
  }
  if (kind==='copy') {
    try { await navigator.clipboard.writeText(text); message('Transcript copied.'); }
    catch { message('Clipboard unavailable. Export TXT instead.',true); }
    return;
  }
  const link = document.createElement('a');
  const mime = kind === 'json' ? 'application/json;charset=utf-8' : 'text/plain;charset=utf-8';
  link.href = URL.createObjectURL(new Blob([text+'\n'],{type:mime}));
  link.download = draft.name.replace(/\.[^.]+$/,'')+'.'+kind;
  link.click(); setTimeout(() => URL.revokeObjectURL(link.href),5000);
  draft.dirty=false; save();
}
for (const kind of ['copy','srt','txt','json']) el(kind).onclick = () => output(kind);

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
function selectedDubModel() {
  return dubModels.find(m => m.model_type === el('dub-model').value) || null;
}
function updateDubDialogUI() {
  if (!current) return;
  ensureDraftSpeakers(current, drafts);
  const rows = sortRows(current.rows);
  const counts = cueCountBySpeaker(rows);
  const mutedIds = new Set(current.speakers.filter(s => s.muted).map(s => s.id));
  const activeRows = rows.filter(r => !(r.speaker_id && mutedIds.has(r.speaker_id)));
  const mutedCues = rows.length - activeRows.length;
  const multi = current.speakers.length > 1 || counts.unassigned > 0 || mutedIds.size > 0;
  const model = selectedDubModel();
  const supportsVoice = model?.capabilities?.audio_drive !== false;
  const hasMissing = [...dubMissingRefs].some(id => !mutedIds.has(id) && (counts.bySpeaker.get(id) || 0) > 0);

  el('dub-single-voice').hidden = multi;
  el('dub-speakers').hidden = !multi;
  el('dub-srt-names-wrap').hidden = !multi || !el('dub-srt').checked;

  if (!multi) {
    const spk0 = current.speakers[0];
    const ref = spk0?.voice_reference || dubVoice;
    const missing0 = ref?.path && dubMissingRefs.has(spk0?.id || '_single');
    el('dub-voice-btn').disabled = !supportsVoice;
    el('dub-voice-clear').disabled = !supportsVoice;
    el('dub-voice-name').textContent = !supportsVoice
      ? 'Voice cloning not supported by selected model'
      : (missing0 ? (ref.name + ' (missing / expired — re-upload or clear)') : (ref?.name || 'Default model voice'));
    el('dub-voice-name').classList.toggle('error', !!missing0 && supportsVoice);
    el('dub-voice-clear').hidden = !ref || !supportsVoice;
  } else {
    const list = [];
    for (const spk of current.speakers) {
      const rowEl = document.createElement('div');
      rowEl.className = 'lr-dub-spk';
      rowEl.dataset.speakerId = spk.id;
      const head = document.createElement('div');
      head.className = 'lr-dub-spk-head';
      const sw = document.createElement('span');
      sw.className = 'lr-swatch';
      sw.style.background = spk.color;
      const title = document.createElement('strong');
      title.textContent = spk.name;
      const cnt = document.createElement('span');
      cnt.className = 'lr-note';
      cnt.textContent = (counts.bySpeaker.get(spk.id) || 0) + ' cues';
      const muteLbl = document.createElement('label');
      muteLbl.className = 'lr-check';
      muteLbl.style.marginLeft = 'auto';
      const muteCb = document.createElement('input');
      muteCb.type = 'checkbox';
      muteCb.checked = !!spk.muted;
      muteCb.onchange = () => {
        spk.muted = muteCb.checked;
        renderSpeakers();
        save();
        updateDubDialogUI();
      };
      muteLbl.append(muteCb, ' Mute');
      head.append(sw, title, cnt, muteLbl);

      const voiceBar = document.createElement('div');
      voiceBar.className = 'lr-bar';
      const vBtn = document.createElement('button');
      vBtn.type = 'button';
      vBtn.className = 'small-btn lr-dub-spk-voice';
      vBtn.textContent = 'Voice reference…';
      vBtn.disabled = !supportsVoice;
      vBtn.onclick = () => {
        dubVoiceTargetId = spk.id;
        el('dub-speaker-voice-file').click();
      };
      const vClr = document.createElement('button');
      vClr.type = 'button';
      vClr.className = 'small-btn lr-dub-spk-clear';
      vClr.textContent = 'Clear';
      vClr.hidden = !spk.voice_reference || !supportsVoice;
      vClr.onclick = () => {
        spk.voice_reference = null;
        dubMissingRefs.delete(spk.id);
        save();
        updateDubDialogUI();
      };
      const vName = document.createElement('span');
      vName.className = 'lr-note lr-dub-spk-name';
      const isMissing = !!(spk.voice_reference?.path && dubMissingRefs.has(spk.id));
      vName.classList.toggle('error', isMissing && supportsVoice);
      vName.textContent = !supportsVoice
        ? 'Default voice (voice reference not supported by model)'
        : (isMissing ? (spk.voice_reference.name + ' (missing / expired — re-upload or clear)')
          : (spk.voice_reference ? spk.voice_reference.name : 'Default model voice'));
      voiceBar.append(vBtn, vClr, vName);
      rowEl.append(head, voiceBar);
      list.push(rowEl);
    }
    if (counts.unassigned > 0) {
      const note = document.createElement('div');
      note.className = 'lr-note';
      note.textContent = 'Unassigned (' + counts.unassigned + ' cues): uses default model voice.';
      list.push(note);
    }
    el('dub-speakers').replaceChildren(...list);
  }

  const limit = maxDubCues();
  el('dub-count').textContent = activeRows.length + ' / ' + limit + ' subtitles'
    + (mutedCues ? ' (' + mutedCues + ' muted excluded)' : '');
  let blockedReason = '';
  if (!activeRows.length) {
    blockedReason = 'All speakers are muted. Unmute at least one speaker to dub.';
  } else if (activeRows.length > limit) {
    blockedReason = 'Dubbing supports at most ' + limit + ' subtitles. Merge or shorten cues first.';
  } else if (supportsVoice && hasMissing) {
    blockedReason = 'One or more voice references are missing or expired. Re-upload or clear them first.';
  }
  el('dub-msg').textContent = blockedReason;
  el('dub-run').disabled = !!blockedReason;
}
async function verifyDubVoiceRefs() {
  dubMissingRefs = new Set();
  if (!current) return;
  const checks = [];
  for (const spk of current.speakers || []) {
    if (!spk.voice_reference?.path) continue;
    checks.push((async () => {
      try {
        const res = await fetch('api/file?' + new URLSearchParams({path: spk.voice_reference.path}), {
          headers: {Range: 'bytes=0-0'},
        });
        if (!res.ok) dubMissingRefs.add(spk.id);
      } catch {
        dubMissingRefs.add(spk.id);
      }
    })());
  }
  if (!current.speakers?.length && dubVoice?.path) {
    checks.push((async () => {
      try {
        const res = await fetch('api/file?' + new URLSearchParams({path: dubVoice.path}), {
          headers: {Range: 'bytes=0-0'},
        });
        if (!res.ok) dubMissingRefs.add('_single');
      } catch {
        dubMissingRefs.add('_single');
      }
    })());
  }
  if (checks.length) await Promise.all(checks);
}
el('dub-mix').onchange = syncDubMix;
el('dub-model').onchange = updateDubDialogUI;
el('dub-srt').onchange = updateDubDialogUI;
el('dub-voice-btn').onclick = () => el('dub-voice-file').click();
el('dub-voice-clear').onclick = () => {
  dubVoice = null;
  if (current?.speakers?.[0]) current.speakers[0].voice_reference = null;
  dubMissingRefs.clear();
  save();
  updateDubDialogUI();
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
    if (current?.speakers?.[0]) current.speakers[0].voice_reference = {name: item.name, path: item.path};
    dubMissingRefs.clear();
    save();
    updateDubDialogUI();
  } catch (err) {
    el('dub-msg').textContent = err.message;
  }
};
el('dub-speaker-voice-file').onchange = async e => {
  const file = e.target.files[0];
  const spkId = dubVoiceTargetId;
  dubVoiceTargetId = null;
  if (!file || !spkId || !current) return;
  e.target.value = '';
  const spk = speakerById(current, spkId);
  if (!spk) return;
  const data = new FormData();
  data.append('file', file);
  el('dub-msg').textContent = 'Uploading voice reference for ' + spk.name + '…';
  try {
    const item = await api('api/upload', {method:'POST', body:data});
    if (item.kind !== 'audio') throw Error('Select an audio file.');
    spk.voice_reference = {name: item.name, path: item.path};
    dubMissingRefs.delete(spk.id);
    save();
    updateDubDialogUI();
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
    dubModels = speechModels;
    el('dub-model').replaceChildren(...speechModels.map(m => new Option(
      m.name + (m.availability?.status === 'available' ? '' : ' (needs download)'),
      m.model_type,
    )));
    const mixOpt = el('dub-mix').querySelector('option[value="mix"]');
    if (mixOpt) mixOpt.disabled = current?.has_audio !== true;
    if (current?.has_audio !== true) el('dub-mix').value = 'replace';
    syncDubMix();
    await verifyDubVoiceRefs();
    updateDubDialogUI();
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
  ensureDraftSpeakers(current, drafts);
  const model = selectedDubModel();
  const supportsVoice = model?.capabilities?.audio_drive !== false;
  const mutedIds = new Set(current.speakers.filter(s => s.muted).map(s => s.id));
  const counts = cueCountBySpeaker(rows);
  const multi = current.speakers.length > 1 || counts.unassigned > 0 || mutedIds.size > 0;
  const activeRows = rows.filter(r => !(r.speaker_id && mutedIds.has(r.speaker_id)));
  if (!activeRows.length) {
    el('dub-msg').textContent = 'All speakers are muted.';
    return;
  }
  el('dub-run').disabled = true;
  el('dub-msg').textContent = '';
  try {
    const payload = {
      ...current.source,
      cues: activeRows.map(r => ({
        start_ms: r.start_ms,
        end_ms: r.end_ms,
        text: r.text.trim(),
        ...(multi || r.speaker_id ? {speaker_id: r.speaker_id ?? null} : {}),
      })),
      model_type: modelType,
      audio_guide: supportsVoice ? ((current.speakers[0]?.voice_reference?.path || dubVoice?.path) || null) : null,
      mix_mode: el('dub-mix').value || 'replace',
      original_volume: Number(el('dub-vol').value || 20),
      attach_subtitles: el('dub-srt').checked,
    };
    if (multi) {
      payload.speakers = current.speakers.map(s => ({
        id: s.id,
        name: s.name,
        audio_guide: supportsVoice ? (s.voice_reference?.path || null) : null,
        muted: !!s.muted,
      }));
      payload.include_speaker_labels = el('dub-srt').checked && el('dub-srt-names').checked;
      payload.audio_guide = null;
    }
    const res = await post(base + '/dub', payload);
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

el('cc-names').onclick = () => {
  showCaptionNames = !showCaptionNames;
  el('cc-names').setAttribute('aria-pressed', String(showCaptionNames));
  if (current) syncTimelineRows();
};
el('filter').onchange = () => {
  if (!current) return;
  renderRows();
  updateEditButtons();
};
el('speaker-add').onclick = () => {
  if (!current) return;
  const before = captureState();
  createSpeaker(current, drafts);
  current.speaker = null;
  pushUndo(before);
  speakerPanelOpen = true;
  current.dirty = true;
  clearBoxes();
  renderSpeakers();
  renderRows();
  save();
  update();
  el('speaker-name').select();
};
el('speaker-edit').onclick = () => {
  speakerPanelOpen = !speakerPanelOpen;
  renderSpeakers();
};
{
  let spkNameBefore = null;
  el('speaker-name').onfocus = () => { spkNameBefore = captureState(); };
  el('speaker-name').oninput = () => {
    const act = activeSpeaker(current);
    if (!act) return;
    if (!spkNameBefore) spkNameBefore = captureState();
    act.name = el('speaker-name').value;
    const pillText = el('speaker-pills').querySelector(`[data-speaker-id="${CSS.escape(act.id)}"] .lr-spk-text`);
    if (pillText) pillText.textContent = act.name.trim() || act.id;
    current.dirty = true;
    syncTimelineRows();
  };
  el('speaker-name').onblur = () => {
    const act = activeSpeaker(current);
    if (!act) { spkNameBefore = null; return; }
    const idx = current.speakers.indexOf(act);
    act.name = act.name.trim() || ('Speaker ' + (idx + 1));
    if (spkNameBefore) {
      const oldName = spkNameBefore.speakers.find(s => s.id === act.id)?.name;
      if (oldName !== act.name) pushUndo(spkNameBefore);
      spkNameBefore = null;
    }
    renderSpeakers();
    renderRows();
    save();
    update();
  };
  el('speaker-name').onkeydown = e => {
    if (e.key === 'Enter') { e.preventDefault(); el('speaker-name').blur(); }
  };
}
{
  let spkColorBefore = null;
  el('speaker-color').onfocus = () => { spkColorBefore = captureState(); };
  el('speaker-color').oninput = () => {
    const act = activeSpeaker(current);
    if (!act) return;
    if (!spkColorBefore) spkColorBefore = captureState();
    act.color = el('speaker-color').value;
    current.dirty = true;
    renderSpeakers();
    renderRows();
  };
  el('speaker-color').onchange = () => {
    const act = activeSpeaker(current);
    if (act && spkColorBefore) {
      const oldCol = spkColorBefore.speakers.find(s => s.id === act.id)?.color;
      if (oldCol !== act.color) pushUndo(spkColorBefore);
    }
    spkColorBefore = null;
    save();
    update();
  };
}
el('speaker-vis').onchange = () => {
  const act = activeSpeaker(current);
  if (!act) return;
  const before = captureState();
  act.visible = el('speaker-vis').checked;
  pushUndo(before);
  current.dirty = true;
  renderSpeakers();
  syncTimelineRows();
  save();
  update();
};
el('speaker-mute').onchange = () => {
  const act = activeSpeaker(current);
  if (!act) return;
  const before = captureState();
  act.muted = el('speaker-mute').checked;
  pushUndo(before);
  current.dirty = true;
  renderSpeakers();
  save();
  update();
};
el('speaker-remove').onclick = () => {
  const act = activeSpeaker(current);
  if (!current || !act || current.speakers.length <= 1) return;
  const others = current.speakers.filter(s => s.id !== act.id);
  const count = current.rows.filter(r => r.speaker_id === act.id).length;
  el('rm-target').replaceChildren(...others.map(s => new Option(s.name, s.id)));
  el('rm-target').closest('label').hidden = !others.length || count === 0;
  el('rm-reassign').hidden = !others.length || count === 0;
  el('rm-unassign').hidden = count === 0;
  el('rm-body').textContent = count > 0
    ? (act.name + ' has ' + count + ' subtitle(s). Reassign them, move them to Unassigned, or delete them with the speaker.')
    : ('Remove ' + act.name + '? (No subtitles are assigned to this speaker.)');
  const finishRemove = mode => {
    el('rm-cancel').onclick = null;
    el('rm-reassign').onclick = null;
    el('rm-unassign').onclick = null;
    el('rm-delete').onclick = null;
    rmDialog.oncancel = null;
    if (rmDialog.open) rmDialog.close();
    if (!mode || !current) return;
    const targetId = el('rm-target').value;
    if (mode === 'reassign' && targetId) {
      const targetSpk = speakerById(current, targetId);
      const actCues = current.rows.filter(r => r.speaker_id === act.id);
      const targetCues = current.rows.filter(r => r.speaker_id === targetId);
      const hasOverlap = actCues.some(a => targetCues.some(b => a.start_ms < b.end_ms && a.end_ms > b.start_ms));
      if (hasOverlap) {
        message('Cannot reassign to ' + (targetSpk?.name || 'target speaker') + ': subtitle times overlap.', true);
        return;
      }
    }
    const before = captureState();
    if (mode === 'reassign' && targetId) {
      for (const r of current.rows) if (r.speaker_id === act.id) r.speaker_id = targetId;
    } else if (mode === 'unassign') {
      for (const r of current.rows) if (r.speaker_id === act.id) r.speaker_id = null;
    } else if (mode === 'delete') {
      current.rows = current.rows.filter(r => r.speaker_id !== act.id);
    }
    current.speakers = current.speakers.filter(s => s.id !== act.id);
    current.activeSpeakerId = current.speakers[0]?.id || null;
    current.speaker = cloneAnchor(speakerAnchor(activeSpeaker(current)));
    speakerPanelOpen = false;
    pushUndo(before);
    current.dirty = true;
    clearBoxes();
    renderSpeakers();
    renderRows();
    save();
    update();
  };
  el('rm-cancel').onclick = () => finishRemove(null);
  el('rm-reassign').onclick = () => finishRemove('reassign');
  el('rm-unassign').onclick = () => finishRemove('unassign');
  el('rm-delete').onclick = () => finishRemove('delete');
  rmDialog.oncancel = e => { e.preventDefault(); finishRemove(null); };
  rmDialog.showModal();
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
rmDialog.onkeydown = e => e.stopPropagation();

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
