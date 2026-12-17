// Session-scoped drafts and job IDs are kept separately for each source revision.
const el = id => document.getElementById('lip-' + id);
const base = 'api/video/lipread';
const dialog = el('dialog'), video = el('video'), boxes = el('boxes');
const storageKey = location.pathname + ':lip-drafts-v1';
let drafts = [], current, api, ready = false, loading = false, polling, stopAt, drawing, serial = 0;
let playback, animation, returnFocus = null;
try { drafts = JSON.parse(sessionStorage.getItem(storageKey) || '[]'); } catch {}
const save = () => {
  try { sessionStorage.setItem(storageKey, JSON.stringify(drafts)); }
  catch { message('Draft storage full. Export before leaving.', true); }
};
const post = (url, data) => api(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
const ms = seconds => Math.round(seconds * 1000);
const seconds = time => (time / 1000).toFixed(3);
const range = () => ({start_ms:ms(el('in').valueAsNumber), end_ms:ms(el('out').valueAsNumber)});
const valid = (a,b) => a >= 0 && b <= current.duration && b-a >= 520 && b-a <= 16000;
const sortRows = rows => [...rows].sort((a,b) => a.start_ms-b.start_ms);
const stamp = time => [Math.floor(time/3600000), Math.floor(time/60000)%60, Math.floor(time/1000)%60]
  .map(n => String(n).padStart(2,'0')).join(':') + ',' + String(time%1000).padStart(3,'0');

function message(text, error=false) {
  el('message').textContent = text;
  el('message').classList.toggle('error', error);
}
function update() {
  const job = current?.job, busy = loading || !!job;
  const {start_ms:a,end_ms:b} = range();
  const playable = current && video.readyState >= 1 && current.duration;
  const ok = playable && valid(a,b);
  el('controls').disabled = busy || !playable;
  el('select').disabled = !ready || !ok;
  boxes.inert = busy;
  el('run').disabled = busy || !ready || !ok || !!drawing;
  el('cancel').hidden = !job;
  el('cancel').disabled = !job?.id;
  el('files').disabled = busy || !drafts.length;
  el('import').disabled = busy;
  el('play').disabled = !ok;
  el('next').disabled = !ok || current.duration-b < 520;
  el('length').textContent = !playable ? '' : ok ? seconds(b-a)+' s / 16 s' : 'Choose 0.52–16 s inside the video';
  el('speaker').textContent = current?.speaker ? 'Selected at '+seconds(current.speaker.at_ms)+' s' : 'Automatic · one face';
  for (const id of ['copy','txt','srt']) el(id).disabled = !current?.rows.length;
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
function setRange(a,b) {
  el('in').value = seconds(a);
  el('out').value = seconds(b);
  stopAt = null;
  clearChoice();
  if (current) { current.range = {start_ms:a,end_ms:b}; save(); }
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
  el('files').replaceChildren(...drafts.map((d,i) => new Option(d.name, i, false, d===item)));
  el('picture').hidden = !item;
  el('empty').hidden = !!item;
  el('mouth').hidden = true;
  message('');
  renderRows();
  if (item) {
    if (item.job && !item.job.id) delete item.job;
    video.src = 'api/file?' + new URLSearchParams(item.source);
    if (item.job?.id) poll(item);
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
  const w = Math.min(el('stage').clientWidth, innerHeight*.42*video.videoWidth/video.videoHeight);
  el('picture').style.width = w+'px';
  el('picture').style.height = (w*video.videoHeight/video.videoWidth)+'px';
}
new ResizeObserver(sizePicture).observe(el('stage'));
video.onloadedmetadata = () => {
  if (!current) return;
  current.duration = ms(video.duration);
  const r = current.range;
  if (r && valid(r.start_ms,r.end_ms)) {
    el('in').value = seconds(r.start_ms);
    el('out').value = seconds(r.end_ms);
  } else setRange(0, Math.min(16000,current.duration));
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
video.onpause = () => { cancelAnimationFrame(animation); stopAt = null; };
video.onplay = () => { clearBoxes(); update(); cancelAnimationFrame(animation); tick(); };
video.onseeking = () => { clearBoxes(); update(); };
el('play').onclick = () => play(range().start_ms,range().end_ms);
el('reset').onclick = () => setRange(0, Math.min(16000,current.duration));
el('next').onclick = () => {
  const t = range().end_ms;
  setRange(t, Math.min(current.duration,t+16000));
  video.pause(); video.currentTime = t/1000;
};
for (const id of ['in','out']) {
  el(id).oninput = () => {
    clearChoice();
    if (valid(range().start_ms,range().end_ms)) { current.range = range(); save(); }
  };
  el('set-'+id).onclick = () => { el(id).value = video.currentTime.toFixed(3); el(id).oninput(); };
}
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
el('select').onclick = async () => {
  video.pause();
  const at_ms = ms(video.currentTime), token = serial;
  if (!(at_ms>=range().start_ms && at_ms<range().end_ms)) return message('Seek inside the selected range first.',true);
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
    el('rows').append(node);
  }
}
function changed() { current.dirty=true; save(); update(); }
function finish(draft,record) {
  const {result:r} = record;
  if (record.status==='completed' && r) {
    draft.rows = draft.rows.filter(row => row.end_ms<=r.start_ms || row.start_ms>=r.end_ms);
    draft.rows.push({start_ms:r.start_ms,end_ms:r.end_ms,text:r.estimated_transcript,
                     anchor:r.start_ms,track:r.track});
    renderRows();
    message('Face visible in '+(r.face_coverage*100).toFixed(1)+'% of frames · '+r.elapsed_s+' s processing. '+(r.warnings || []).join(' '));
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
el('retry').onclick = () => { el('retry').hidden=true; poll(current); };
el('run').onclick = async () => {
  const draft = current, r = range();
  if (draft.rows.some(row => row.end_ms>r.start_ms && row.start_ms<r.end_ms) &&
      !confirm('Replace overlapping cues, including their edits, if analysis succeeds?')) return;
  clearBoxes();
  draft.job = {};
  loading = true; update(); message('Preparing…'); el('mouth').hidden=true;
  try {
    draft.job = await post(base,{...draft.source,...r,speaker:draft.speaker || null});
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

async function output(kind) {
  const draft = current, rows = sortRows(draft.rows);
  let end = 0;
  for (const row of rows) {
    if (!(row.start_ms>=end && row.end_ms>row.start_ms && row.end_ms<=draft.duration && row.text.trim()))
      return message('Check cue times, overlaps and empty text before exporting.',true);
    end = row.end_ms;
  }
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
el('close').onclick = () => {
  if (current?.dirty && !confirm('This draft is saved only in this tab. Close without exporting?')) return;
  dialog.close();
};
dialog.oncancel = e => { e.preventDefault(); el('close').click(); };
dialog.onclose = () => {
  serial++;
  clearTimeout(polling);
  cancelAnimationFrame(animation);
  video.pause();
  clearBoxes();
  if (returnFocus?.isConnected) returnFocus.focus();
  returnFocus = null;
};
dialog.onkeydown = e => e.stopPropagation();

export async function openReader(item, request) {
  api = request;
  if (dialog.open) return;
  returnFocus = document.activeElement;
  dialog.showModal();
  ready = false; choose(item);
  el('device').textContent = 'Checking model…';
  try {
    const status = await api(base+'/status');
    ready = status.ready;
    el('device').textContent = ready ? 'Auto-AVSR · '+status.device : 'Missing '+status.missing.join(', ')+'. From plugins/studio run ..\\..\\env\\Scripts\\python.exe lipread.py --setup';
  } catch(err) { el('device').textContent=err.message; }
  update();
}
