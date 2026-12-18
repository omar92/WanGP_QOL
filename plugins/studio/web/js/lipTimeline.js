// Milliseconds in source time throughout. The upper lane owns analysis bounds,
// the lower lane only seeks to existing, independently editable subtitles.
export function createTimeline(el, video, {read, commit, seek, play, limit}) {
  const track = el('track'), lane = el('clips'), wave = el('wave');
  const ctx = wave.getContext('2d');
  let duration = 0, drag, request, cues = [], active, lastTime;
  const clamp = (n,min,max) => Math.max(min,Math.min(max,n));
  const percent = t => clamp(t / duration,0,1)*100 + '%';
  const clock = t => Math.floor(t/60000)+':'+String(Math.floor(t/1000)%60).padStart(2,'0');
  const timeAt = event => {
    const r = track.getBoundingClientRect();
    return clamp(Math.round((event.clientX-r.left)*duration/r.width),0,duration);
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
    if (drag || el('timeline').disabled || e.button!==0) return;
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
  function update(enabled,valid) {
    el('timeline').disabled = !enabled || duration<520;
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
  function position() {
    if (!duration) return;
    const t = Math.round(video.currentTime*1000);
    if (t===lastTime) return;
    lastTime=t;
    el('head').style.left=percent(t);
    el('clock').textContent=clock(t)+'.'+String(t%1000).padStart(3,'0')+' / '+clock(duration)+'.'+String(duration%1000).padStart(3,'0');
    const row=cues.find(c=>c.start_ms<=t && t<c.end_ms);
    if (row===active) return;
    active=row;
    el('caption').textContent=row?.text || '';
    el('caption').hidden=!row || el('cc').getAttribute('aria-pressed')!=='true';
    Array.from(lane.children).forEach((node,i)=>{
      const selected=cues[i]===row;
      node.setAttribute('aria-current',selected);
      el('rows').children[i]?.classList.toggle('lr-current',selected);
    });
  }
  function rows(items) {
    cues=items;
    lane.replaceChildren();
    active=null; lastTime=null;
    if (!duration) return;
    for (const cue of cues) {
      const b=document.createElement('button');
      b.textContent=cue.text;
      b.title='Play '+clock(cue.start_ms)+' · '+cue.text;
      b.style.left=percent(cue.start_ms);
      b.style.width=percent(cue.end_ms-cue.start_ms);
      b.onclick=()=>play(cue.start_ms,cue.end_ms,cue);
      lane.append(b);
    }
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
    ctx.clearRect(0,0,wave.width,wave.height);
    duration=item?.duration || 0;
    el('clock').textContent='';
    el('caption').hidden=true;
    el('ruler').replaceChildren();
    if (!duration) return;
    for (let i=0;i<=8;i++) {
      const label=document.createElement('span'), t=duration*i/8;
      label.textContent=duration<16000 ? (t/1000).toFixed(2)+'s' : clock(t);
      el('ruler').append(label);
    }
    if (item.has_audio!==false) {
      request=new AbortController();
      waveform(video.src,request.signal).catch(()=>{});
    }
  }
  el('cc').onclick=()=>{
    const show=el('cc').getAttribute('aria-pressed')!=='true';
    el('cc').setAttribute('aria-pressed',show);
    el('caption').hidden=!show || !active;
  };
  return {update,position,rows,reset};
}
