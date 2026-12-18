// Milliseconds in source time throughout. The upper lane owns analysis bounds,
// the lower lane lets users select, drag, resize, zoom, and seek subtitles independently.
export function createTimeline(el, video, {read, commit, seek, play, limit, onSelectCue, onEditCue, onCommitCue, onDeleteCue}) {
  const track = el('track'), lane = el('clips'), wave = el('wave');
  const scrollWrap = el('lanes-scroll'), lanesInner = el('lanes-inner');
  const ctx = wave.getContext('2d');
  let duration = 0, drag, clipDrag, request, cues = [], speakers = [], timelineOpts = {}, activeKey = '', lastTime, selectedId = null, zoom = 1;
  const collapsed = new Set();
  const clamp = (n,min,max) => Math.max(min,Math.min(max,n));
  const percent = t => clamp(t / duration,0,1)*100 + '%';
  const clock = t => Math.floor(t/60000)+':'+String(Math.floor(t/1000)%60).padStart(2,'0');
  const clockMs = t => clock(t)+'.'+String(Math.max(0,Math.round(t))%1000).padStart(3,'0');
  const timeAt = event => {
    const r = track.getBoundingClientRect();
    return clamp(Math.round((event.clientX-r.left)*duration/Math.max(1,r.width)),0,duration);
  };
  function bounds(edge) {
    const {start_ms:a,end_ms:b} = read();
    return edge==='start' ? [Math.max(0,b-limit()),b-520] : [a+520,Math.min(duration,a+limit())];
  }
  function select(a,b) {
    if (drag) drag.selection = [a,b];
    commit(a,b,!!drag);
  }
  function edit(edge,time) {
    const [min,max] = bounds(edge);
    if (!Number.isFinite(min+max) || max<min) return;
    const t = clamp(time,min,max);
    const {start_ms:a,end_ms:b} = read();
    if (edge==='start') select(t,b); else select(a,t);
    seek(t);
  }
  for (const edge of ['start','end']) {
    el(edge).onkeydown = e => {
      const [min,max] = bounds(edge);
      const t = read()[edge+'_ms'], step = e.shiftKey ? 1000 : 40;
      const key = {ArrowLeft:t-step,ArrowDown:t-step,ArrowRight:t+step,ArrowUp:t+step,Home:min,End:max}[e.key];
      if (key==null) return;
      e.preventDefault(); edit(edge,key);
    };
  }
  track.onpointerdown = e => {
    if (drag || clipDrag || el('timeline').disabled || e.button!==0) return;
    e.preventDefault();
    video.pause();
    const edge = e.target===el('start') ? 'start' : e.target===el('end') ? 'end' : null;
    const t = timeAt(e);
    drag = {id:e.pointerId,edge,t,x:e.clientX,base:edge ? read()[edge+'_ms'] : t};
    track.setPointerCapture(e.pointerId);
    if (edge) el(edge).focus({preventScroll:true});
    else seek(t);
  };
  track.onpointermove = e => {
    if (!drag || drag.id!==e.pointerId || el('timeline').disabled) return;
    const t = timeAt(e);
    if (drag.edge) return edit(drag.edge,drag.base+t-drag.t);
    if (Math.abs(e.clientX-drag.x)<3) return;
    const length = clamp(Math.abs(t-drag.t),520,Math.min(duration,limit()));
    const a = clamp(t<drag.t ? drag.t-length : drag.t,0,duration-length);
    select(a,a+length);
    seek(t<drag.t ? a : a+length);
  };
  track.onlostpointercapture = () => {
    if (drag?.selection) commit(...drag.selection);
    drag=null;
  };

  function renderRuler() {
    el('ruler').replaceChildren();
    if (!duration) return;
    const ticks = Math.min(48, Math.max(8, Math.round(8 * zoom)));
    for (let i=0;i<=ticks;i++) {
      const label=document.createElement('span'), t=duration*i/ticks;
      label.textContent=duration<16000 || zoom>=4 ? (t/1000).toFixed(2)+'s' : clock(t);
      el('ruler').append(label);
    }
  }
  function setZoom(next, anchorRatio=null) {
    const clamped = clamp(Math.round(next * 10) / 10, 1, 20);
    const viewW = scrollWrap.clientWidth || 1;
    const focusFrac = anchorRatio ?? (duration ? clamp(Math.round(video.currentTime*1000) / duration, 0, 1) : 0);
    zoom = clamped;
    lanesInner.style.width = (zoom * 100) + '%';
    el('zoom-level').textContent = (Number.isInteger(zoom) ? zoom : zoom.toFixed(1)) + '×';
    el('zoom-out').disabled = !duration || zoom <= 1;
    el('zoom-in').disabled = !duration || zoom >= 20;
    el('zoom-fit').disabled = !duration || zoom <= 1;
    renderRuler();
    if (zoom > 1) {
      const totalW = lanesInner.scrollWidth || viewW * zoom;
      scrollWrap.scrollLeft = clamp(focusFrac * totalW - viewW / 2, 0, Math.max(0, totalW - viewW));
    } else scrollWrap.scrollLeft = 0;
  }
  el('zoom-in').onclick = () => setZoom(zoom * 1.5);
  el('zoom-out').onclick = () => setZoom(zoom / 1.5);
  el('zoom-fit').onclick = () => setZoom(1);
  scrollWrap.addEventListener('wheel', e => {
    if (!e.ctrlKey || !duration) return;
    e.preventDefault();
    const rect = lanesInner.getBoundingClientRect();
    const frac = clamp((e.clientX - rect.left) / Math.max(1, rect.width), 0, 1);
    setZoom(e.deltaY < 0 ? zoom * 1.25 : zoom / 1.25, frac);
  }, {passive: false});

  function update(enabled,valid) {
    el('timeline').disabled = !enabled || duration<520;
    el('zoom-out').disabled = !enabled || !duration || zoom <= 1;
    el('zoom-in').disabled = !enabled || !duration || zoom >= 20;
    el('zoom-fit').disabled = !enabled || !duration || zoom <= 1;
    if (!duration) return;
    const {start_ms:a,end_ms:b} = read();
    el('selection').hidden = !valid;
    for (const edge of ['start','end']) {
      const handle=el(edge), t=edge==='start'?a:b;
      handle.hidden=!valid;
      if (!valid) continue;
      const [min,max]=bounds(edge);
      handle.style.left=percent(t);
      for (const [name,n] of Object.entries({min,max,now:t,text:(t/1000).toFixed(3)+' seconds'}))
        handle.setAttribute('aria-value'+name,n);
    }
    if (valid) {
      el('selection').style.left=percent(a);
      el('selection').style.width=percent(b-a);
    }
  }
  function clipNodes() {
    return Array.from(lane.querySelectorAll('.lr-clip'));
  }
  function clipNode(id) {
    return clipNodes().find(n => n.dataset.cueId === id) || null;
  }
  function focusCue(id) {
    const nodes = clipNodes();
    const node = nodes.find(n => n.dataset.cueId === id)
      || nodes.find(n => n.dataset.cueId === selectedId)
      || nodes[0]
      || null;
    if (node) node.focus({preventScroll: true});
  }
  function setSelected(id) {
    selectedId = id;
    clipNodes().forEach(node => {
      const sel = node.dataset.cueId === selectedId;
      node.setAttribute('aria-selected', sel ? 'true' : 'false');
    });
  }
  function speakerInfoFor(cue) {
    if (!cue?.speaker_id) return {id: null, name: 'Unassigned', color: '#94a3b8'};
    return speakers.find(s => s.id === cue.speaker_id) || {id: cue.speaker_id, name: 'Unassigned', color: '#94a3b8'};
  }
  function renderCaption(activeRows) {
    const cap = el('caption');
    const show = el('cc').getAttribute('aria-pressed') === 'true';
    cap.replaceChildren();
    if (!activeRows.length) {
      cap.hidden = true;
      return;
    }
    const useNames = !!timelineOpts.showCaptionNames && (speakers.length > 1 || cues.some(c => !c.speaker_id));
    if (activeRows.length === 1 && !useNames) {
      cap.textContent = activeRows[0].text || '';
    } else {
      for (const row of activeRows) {
        const line = document.createElement('div');
        line.className = 'lr-cap-line';
        if (useNames) {
          const spk = speakerInfoFor(row);
          const tag = document.createElement('strong');
          tag.className = 'lr-cap-name';
          tag.style.color = spk.color;
          tag.textContent = spk.name + ': ';
          line.append(tag);
        }
        const span = document.createElement('span');
        span.textContent = row.text || '';
        line.append(span);
        cap.append(line);
      }
    }
    cap.hidden = !show;
  }
  function position() {
    if (!duration) return;
    const t = Math.round(video.currentTime*1000);
    if (t===lastTime) return;
    lastTime=t;
    el('head').style.left=percent(t);
    el('clock').textContent=clock(t)+'.'+String(t%1000).padStart(3,'0')+' / '+clock(duration)+'.'+String(duration%1000).padStart(3,'0');
    const activeRows = cues.filter(c => c.start_ms <= t && t < c.end_ms);
    const nextKey = activeRows.map(r => r.id).join(',');
    if (nextKey === activeKey) return;
    activeKey = nextKey;
    const activeIds = new Set(activeRows.map(r => r.id));
    renderCaption(activeRows);
    clipNodes().forEach(node => {
      node.setAttribute('aria-current', activeIds.has(node.dataset.cueId) ? 'true' : 'false');
    });
    let scrolled = false;
    Array.from(el('rows').children).forEach(rowNode => {
      const playing = activeIds.has(rowNode.dataset.cueId);
      rowNode.classList.toggle('lr-current', playing);
      if (playing && !scrolled && !['TEXTAREA','INPUT'].includes(document.activeElement?.tagName)) {
        scrolled = true;
        rowNode.scrollIntoView({block:'nearest',behavior:'smooth'});
      }
    });
  }
  function clipBounds(cueId) {
    const target = cues.find(c => c.id === cueId);
    const sid = target?.speaker_id || null;
    const sameLane = cues.filter(c => (c.speaker_id || null) === sid).sort((a, b) => a.start_ms - b.start_ms);
    const idx = sameLane.findIndex(c => c.id === cueId);
    if (idx < 0) return [0, duration];
    return [idx > 0 ? sameLane[idx - 1].end_ms : 0, idx < sameLane.length - 1 ? sameLane[idx + 1].start_ms : duration];
  }
  function updateCueBounds(id, startMs, endMs) {
    const curIdx = cues.findIndex(c => c.id === id);
    if (curIdx < 0) return;
    cues[curIdx].start_ms = startMs;
    cues[curIdx].end_ms = endMs;
    const node = clipNode(id);
    if (node) {
      node.style.left = percent(startMs);
      node.style.width = percent(endMs - startMs);
      const spk = speakerInfoFor(cues[curIdx]);
      const prefix = speakers.length > 1 || !cues[curIdx].speaker_id ? `${spk.name} · ` : '';
      node.title = `${prefix}${clockMs(startMs)} – ${clockMs(endMs)} · ${cues[curIdx].text}`;
    }
    lastTime = null;
    activeKey = '';
    position();
  }
  function buildClipBox(cue, useMultiColor) {
    const cueId = cue.id;
    const box = document.createElement('div');
    box.className = 'lr-clip';
    box.dataset.cueId = cueId;
    box.tabIndex = 0;
    box.setAttribute('role', 'option');
    box.setAttribute('aria-selected', cueId === selectedId ? 'true' : 'false');
    const spk = speakerInfoFor(cue);
    if (useMultiColor) box.style.setProperty('--cue', spk.color);
    const prefix = useMultiColor ? `${spk.name} · ` : '';
    box.title = `${prefix}${clockMs(cue.start_ms)} – ${clockMs(cue.end_ms)} · ${cue.text}`;
    box.style.left = percent(cue.start_ms);
    box.style.width = percent(cue.end_ms - cue.start_ms);

    const leftH = document.createElement('span');
    leftH.className = 'lr-clip-l';
    leftH.title = 'Drag left edge to trim start';
    const body = document.createElement('span');
    body.className = 'lr-clip-body';
    body.textContent = cue.text;
    const rightH = document.createElement('span');
    rightH.className = 'lr-clip-r';
    rightH.title = 'Drag right edge to trim end';
    box.append(leftH, body, rightH);

    box.onpointerdown = e => {
      if (e.button !== 0 || el('timeline').disabled) return;
      const curCue = cues.find(c => c.id === cueId);
      if (!curCue) return;
      e.preventDefault();
      e.stopPropagation();
      video.pause();
      onSelectCue?.(cueId);
      setSelected(cueId);
      const edge = e.target === leftH ? 'start' : e.target === rightH ? 'end' : 'move';
      const [minS, maxE] = clipBounds(cueId);
      clipDrag = {
        id: e.pointerId,
        node: box,
        cue: curCue,
        cueId,
        edge,
        x: e.clientX,
        origS: curCue.start_ms,
        origE: curCue.end_ms,
        curS: curCue.start_ms,
        curE: curCue.end_ms,
        minS,
        maxE,
        moved: false,
      };
      box.setPointerCapture(e.pointerId);
      box.focus({preventScroll:true});
    };
    box.onpointermove = e => {
      if (!clipDrag || clipDrag.id !== e.pointerId) return;
      const dx = e.clientX - clipDrag.x;
      if (!clipDrag.moved && Math.abs(dx) < 3) return;
      clipDrag.moved = true;
      const pxW = Math.max(1, lanesInner.getBoundingClientRect().width);
      const dt = Math.round(dx * duration / pxW);
      const minDur = 200;
      let ns = clipDrag.origS, ne = clipDrag.origE;
      if (clipDrag.edge === 'move') {
        const span = clipDrag.origE - clipDrag.origS;
        ns = clamp(clipDrag.origS + dt, clipDrag.minS, clipDrag.maxE - span);
        ne = ns + span;
      } else if (clipDrag.edge === 'start') {
        ns = clamp(clipDrag.origS + dt, clipDrag.minS, clipDrag.origE - minDur);
      } else {
        ne = clamp(clipDrag.origE + dt, clipDrag.origS + minDur, clipDrag.maxE);
      }
      clipDrag.curS = ns;
      clipDrag.curE = ne;
      clipDrag.node.style.left = percent(ns);
      clipDrag.node.style.width = percent(ne - ns);
      const curSpk = speakerInfoFor(clipDrag.cue);
      const pfx = speakers.length > 1 || !clipDrag.cue.speaker_id ? `${curSpk.name} · ` : '';
      clipDrag.node.title = `${pfx}${clockMs(ns)} – ${clockMs(ne)} · ${clipDrag.cue.text}`;
      onEditCue?.(clipDrag.cueId, ns, ne);
    };
    const finishClipDrag = () => {
      if (!clipDrag) return;
      const d = clipDrag;
      clipDrag = null;
      if (d.moved && (d.curS !== d.origS || d.curE !== d.origE)) {
        onCommitCue?.(d.cueId, d.origS, d.origE, d.curS, d.curE);
      } else if (!d.moved) {
        seek(d.origS);
      }
    };
    box.onpointerup = finishClipDrag;
    box.onlostpointercapture = finishClipDrag;
    box.ondblclick = () => {
      const curCue = cues.find(c => c.id === cueId);
      if (curCue) play(curCue.start_ms, curCue.end_ms, curCue);
    };
    box.onkeydown = e => {
      if (el('timeline').disabled || e.ctrlKey || e.metaKey) return;
      const curCue = cues.find(c => c.id === cueId);
      if (!curCue) return;
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        e.stopPropagation();
        play(curCue.start_ms, curCue.end_ms, curCue);
        return;
      }
      if (e.key === 'Delete' || e.key === 'Backspace') {
        e.preventDefault();
        e.stopPropagation();
        onDeleteCue?.(cueId);
        return;
      }
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault();
        e.stopPropagation();
        const [minS, maxE] = clipBounds(cueId);
        const step = (e.key === 'ArrowLeft' ? -1 : 1) * (e.shiftKey ? 500 : 40);
        const span = curCue.end_ms - curCue.start_ms;
        let ns = curCue.start_ms, ne = curCue.end_ms;
        if (e.altKey) {
          ne = clamp(curCue.end_ms + step, curCue.start_ms + 200, maxE);
        } else {
          ns = clamp(curCue.start_ms + step, minS, maxE - span);
          ne = ns + span;
        }
        if (ns !== curCue.start_ms || ne !== curCue.end_ms) {
          onCommitCue?.(cueId, curCue.start_ms, curCue.end_ms, ns, ne, {inPlace: true});
          seek(ns);
        }
      }
    };
    return box;
  }
  function rows(items, selId=selectedId, spkList=speakers, opts=timelineOpts) {
    const focusedClipId = document.activeElement?.closest?.('#lip-clips .lr-clip')?.dataset?.cueId || null;
    const prevScrollLeft = scrollWrap.scrollLeft;
    cues = items || [];
    if (Array.isArray(spkList)) speakers = spkList;
    if (opts) timelineOpts = opts;
    selectedId = selId;
    lane.replaceChildren();
    activeKey = ''; lastTime = null;
    if (!duration) {
      lane.classList.remove('lr-multilane');
      return;
    }
    const visibleSpeakers = speakers.filter(s => s.visible !== false);
    const hasUnassigned = cues.some(c => !c.speaker_id);
    const multiLane = speakers.length > 1 || hasUnassigned;
    lane.classList.toggle('lr-multilane', multiLane);
    if (!multiLane) {
      cues.forEach(cue => lane.append(buildClipBox(cue, false)));
    } else {
      const lanesToRender = visibleSpeakers.map(s => ({
        key: s.id,
        name: s.name,
        color: s.color,
        muted: !!s.muted,
        cues: cues.filter(c => c.speaker_id === s.id),
      }));
      if (hasUnassigned) {
        lanesToRender.push({
          key: '__unassigned__',
          name: 'Unassigned',
          color: '#94a3b8',
          muted: false,
          cues: cues.filter(c => !c.speaker_id),
        });
      }
      for (const spec of lanesToRender) {
        const laneEl = document.createElement('div');
        laneEl.className = 'lr-lane';
        laneEl.dataset.speakerId = spec.key;
        const isCollapsed = collapsed.has(spec.key);
        laneEl.classList.toggle('collapsed', isCollapsed);

        const header = document.createElement('div');
        header.className = 'lr-lane-label';
        const toggle = document.createElement('button');
        toggle.type = 'button';
        toggle.className = 'small-btn lr-lane-toggle';
        toggle.title = isCollapsed ? `Expand ${spec.name} lane` : `Collapse ${spec.name} lane`;
        toggle.setAttribute('aria-expanded', isCollapsed ? 'false' : 'true');
        toggle.textContent = isCollapsed ? '▸' : '▾';
        toggle.onclick = () => {
          if (collapsed.has(spec.key)) collapsed.delete(spec.key);
          else collapsed.add(spec.key);
          const nowCollapsed = collapsed.has(spec.key);
          laneEl.classList.toggle('collapsed', nowCollapsed);
          toggle.setAttribute('aria-expanded', nowCollapsed ? 'false' : 'true');
          toggle.title = nowCollapsed ? `Expand ${spec.name} lane` : `Collapse ${spec.name} lane`;
          toggle.textContent = nowCollapsed ? '▸' : '▾';
        };
        const swatch = document.createElement('span');
        swatch.className = 'lr-swatch';
        swatch.style.background = spec.color;
        const nameEl = document.createElement('span');
        nameEl.className = 'lr-lane-name';
        nameEl.textContent = spec.name + (spec.muted ? ' (muted)' : '') + ' · ' + spec.cues.length;
        header.append(toggle, swatch, nameEl);

        const trackEl = document.createElement('div');
        trackEl.className = 'lr-lane-track';
        for (const cue of spec.cues) trackEl.append(buildClipBox(cue, true));
        laneEl.append(header, trackEl);
        lane.append(laneEl);
      }
    }
    if (prevScrollLeft) scrollWrap.scrollLeft = prevScrollLeft;
    if (focusedClipId) focusCue(focusedClipId);
    position();
  }
  async function waveform(url,signal) {
    // Limit the browser's decode budget. Silent or unsupported sources keep the ruler.
    if (duration>600000) return;
    const response=await fetch(url,{signal});
    const bytes=Number(response.headers.get('content-length'));
    if (!response.ok || !bytes || bytes>96*1024*1024) return;
    const audio=await new OfflineAudioContext(1,1,12000).decodeAudioData(await response.arrayBuffer());
    if (signal.aborted) return;
    const samples=audio.getChannelData(0);
    ctx.fillStyle=getComputedStyle(wave).color;
    for (let x=0;x<wave.width;x+=4) {
      let peak=0;
      for (let j=Math.floor(x*samples.length/wave.width);j<(x+4)*samples.length/wave.width;j++)
        peak=Math.max(peak,Math.abs(samples[j]));
      const h=Math.max(2,Math.sqrt(peak)*wave.height);
      ctx.fillRect(x,(wave.height-h)/2,2.6,h);
    }
  }
  function reset(item) {
    request?.abort();
    drag=null;
    clipDrag=null;
    ctx.clearRect(0,0,wave.width,wave.height);
    duration=item?.duration || 0;
    el('clock').textContent='';
    el('caption').hidden=true;
    el('ruler').replaceChildren();
    setZoom(1);
    if (!duration) return;
    renderRuler();
    if (item.has_audio!==false) {
      request=new AbortController();
      waveform(video.src,request.signal).catch(()=>{});
    }
  }
  el('cc').onclick=()=>{
    const show=el('cc').getAttribute('aria-pressed')!=='true';
    el('cc').setAttribute('aria-pressed',show);
    el('caption').hidden=!show || !activeKey;
  };
  function refreshCaption() {
    lastTime = null;
    activeKey = '';
    position();
  }
  function updateCueText(id, text) {
    const idx = cues.findIndex(c => c.id === id);
    if (idx < 0) return;
    cues[idx].text = text;
    const node = clipNode(id);
    if (!node) return;
    const body = node.querySelector('.lr-clip-body');
    if (body) body.textContent = text;
    const spk = speakerInfoFor(cues[idx]);
    const prefix = speakers.length > 1 || !cues[idx].speaker_id ? `${spk.name} · ` : '';
    node.title = `${prefix}${clockMs(cues[idx].start_ms)} – ${clockMs(cues[idx].end_ms)} · ${text}`;
    if (activeKey && activeKey.split(',').includes(id)) refreshCaption();
  }
  return {update,position,rows,reset,setSelected,setZoom,updateCueText,updateCueBounds,focusCue,refreshCaption};
}
