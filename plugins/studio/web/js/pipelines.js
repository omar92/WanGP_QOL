// Pipeline authoring is isolated from the live composer. The backend owns execution.
const $ = id => document.getElementById(id);
const uid = () => 'n' + crypto.getRandomValues(new Uint32Array(3)).join('_');
const clone = structuredClone;
const names = {t2i:'Text to Image',i2i:'Image to Image',ai_edit:'AI Edit',remove_bg:'Remove Background',
  char_swap:'Character Swap',style_transfer:'Style Transfer',ai_upscale:'AI Upscale',outpaint:'Outpaint',
  t2v:'Text to Video',i2v:'Image to Video',upscale:'Standard Upscale',interpolate:'Frame Interpolation',
  soundtrack:'Add Soundtrack',grab_frame:'Grab Frame',enhance_prompt:'Prompt Enhancer',
  pipeline:'Sub-pipeline',combine:'Combine Text','out.image':'Image Output','out.video':'Video Output'};
const MODEL_NODES = ['t2i','i2i','ai_edit','remove_bg','char_swap','style_transfer','ai_upscale','t2v','i2v'];
const types = ['image','text','size','seed','choice','number','toggle'];
const BYPASSABLE = ['upscale','interpolate','ai_upscale','soundtrack','outpaint','remove_bg','enhance_prompt'];
for (const k of types) {
  const name = k[0].toUpperCase()+k.slice(1);
  names['input.'+k] = name+' Input';
  names['fixed.'+k] = 'Fixed '+name;
}
const mediaUrl = path => 'api/file?path='+encodeURIComponent(path);
const fileKind = g => g.nodes.find(n => n.type.startsWith('out.'))?.type.split('.')[1];
function stepChain(g) {
  const short = {t2i:'Image',i2i:'Image',ai_edit:'AI Edit',remove_bg:'Cutout',char_swap:'Swap',
    style_transfer:'Style',ai_upscale:'AI Upscale',outpaint:'Outpaint',t2v:'Video',i2v:'Video',upscale:'Upscale',
    interpolate:'Interpolate',soundtrack:'Soundtrack',grab_frame:'Frame',enhance_prompt:'Enhance',pipeline:'Sub-pipeline',combine:'Combine'};
  const seen = new Set(), out = [];
  function walk(n) {
    if (!n || seen.has(n.id)) return;
    seen.add(n.id);
    for (const id of Object.values(n.links || {})) walk(g.nodes.find(v => v.id === id));
    if (n.type.startsWith('input.')) out.push(n.type.split('.')[1].replace(/^./, c => c.toUpperCase()));
    else if (short[n.type]) out.push(short[n.type]);
  }
  const end = g.nodes.find(n => n.type.startsWith('out.'));
  if (end) walk(end);
  return out.length ? out.join(' → ') : 'Empty';
}
function el(tag, parent, text, cls) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  parent?.append(e);
  return e;
}
function row(parent) {return el('div',parent,null,'pipe-row');}
function title(parent, text) {return el('h3', parent, text);}
function button(parent, text, fn, cls='small-btn') {
  const b = el('button', parent, text, cls);
  b.type='button';
  b.onclick = async e => {
    e.stopPropagation();
    try {await fn(e);} catch (err) {report(err);}
  };
  return b;
}
function report(err) {
  const msg = $('pipe-message');
  if (msg && $('pipeline-editor').open) {
    msg.textContent = err.message;
    msg.classList.add('pipe-error');
  } else window.alert(err.message);
}
function field(parent,label,value,change,options='text') {
  const wrap = el('label',parent,null,'pipe-field');
  el('span',wrap,label);
  const select = Array.isArray(options);
  const input = el(select?'select':options==='textarea'?'textarea':'input',wrap);
  if (select) for (const item of options) {
    const [v,name] = Array.isArray(item)?item:[item,item];
    input.add(new Option(name,String(v)));
  }
  if (input.tagName==='INPUT') input.type=options;
  if (input.type==='checkbox') input.checked=!!value;
  else input.value=value??'';
  input.onchange=()=> {
    try {change(input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value);}
    catch (err) {report(err);}
  };
  return input;
}
const defaultSize = {aspect:'16:9',resolution_tier:'720p',image_framing:'manual'};
function sizeFields(parent,value,set) {
  const data={...defaultSize,...value};
  for (const [key,label,choices] of [
    ['aspect','Aspect',['16:9','9:16','1:1','4:3','2.39:1']],
    ['resolution_tier','Resolution',['480p','720p','1080p']],
    ['image_framing','Framing',[['manual','Selected size'],['source','Match source'],['model','Model default']]]]) {
    field(parent,label,data[key],v=>{data[key]=v;set({...data});},choices);
  }
}
function reachable(g,target) {
  const seen=new Set();
  function walk(n) {
    if (!n || seen.has(n.id)) return;
    seen.add(n.id);
    for (const id of Object.values(n.links || {})) walk(g.nodes.find(v=>v.id===id));
  }
  walk(g.nodes.find(n=>target?n.id===target:n.type.startsWith('out.')));
  return g.nodes.filter(n=>seen.has(n.id));
}

export function setupPipelines({state,api,toast,setMode,renderProcessorFields,showPanel,favorites,isFastModel}) {
  const dialog=$('pipeline-editor'), form=$('pipeline-form'), task=$('task');
  let records=[], catalog={}, graph, selected, history=[], future=[], saved='', connected='', runner;
  let stage, canvas, inspector, zoom=1, pan=[40,60], runId, activeValues={}, currentView='library', originId=null, snapshotMode=false;
  const drafts = new Map();
  const command = data=>api('api/pipelines',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  const node = id=>graph.nodes.find(n=>n.id===id);
  const record = id=>records.find(r=>r.id===id);
  const jobFor = id=>state.jobs.find(j=>j.pipeline_id===id);
  // A queue snapshot can be opened as a new draft with the same node IDs.
  // Only show results for the wiring and settings actually submitted.
  const runConfig = g=>JSON.stringify(g.nodes.map(({id,type,links,local,refs})=>({id,type,links,local,refs})));
  let submittedConfig;
  const err = e=>toast(e.message,'error');
  function options(mode) {
    const previous=task.value;
    task.querySelector('optgroup[data-pipelines]')?.remove();
    const group=el('optgroup');
    group.label='My Pipelines';
    group.dataset.pipelines='true';
    for (const r of records) if (r.enabled && fileKind(r.published)===mode)
      group.append(new Option(r.published.name,'pipe:'+r.id));
    if (group.children.length) task.append(group);
    if ([...task.options].some(o=>o.value===previous)) task.value=previous;
    else if (runner) leave();
  }
  function needsDownload(g,target,seen=new Set()){
    if(seen.has(g.id))return false;
    seen.add(g.id);
    return reachable(g,target).some(n=>{
      if(n.type==='pipeline'){
        const child=record(n.local.pipeline_id)?.published;
        return child && needsDownload(child,null,seen);
      }
      const m=modelOf(n);
      if(m && ['missing','partial'].includes(m.availability?.status))return true;
      if(n.local.preset_id)return true;
      if(n.type==='interpolate')return !catalog.video||temporalProcessors().some(p=>p.id===n.local.process_id&&p.download_needed!==false);
      return n.type==='upscale'&&(!catalog.image||['image','video'].some(k=>processors(k).some(p=>p.id===n.local.process_id&&p.download_needed!==false)));
    });
  }
  async function refresh() {
    records=await api('api/pipelines');
    options(state.mode);
    if(runner && task.value.startsWith('pipe:') && runner!==record(runner.id)?.published){
      select(runner.id);
    }
  }
  refresh().catch(err);
  function compatible(t) {
    if (t==='soundtrack') return state.models.filter(m=>m.capabilities?.soundtrack);
    if (t==='outpaint') return state.models.filter(m=>m.capabilities?.image_outpaint||m.capabilities?.video_outpaint);
    const remembered=state.lastModelByMode[{t2i:'Text to image',i2i:'Image to image',ai_edit:'AI Edit',
      remove_bg:'Remove Background',char_swap:'Character Swap',style_transfer:'Style Transfer',
      ai_upscale:'AI Upscale',t2v:'Text to video',i2v:'Animate an image'}[t]];
    const cap={i2i:'image_edit',ai_edit:'ai_edit',remove_bg:'matting',char_swap:'character_swap',
      style_transfer:'style_transfer',ai_upscale:'ai_upscale',i2v:'start_frame'}[t]||'text';
    const score=m=>16*(m.model_type===remembered)+8*(m.availability?.status==='available')+
      4*isFastModel(m)+2*favorites.has(m.model_type)+Number(m.availability?.status==='partial');
    return state.models.filter(m=>{
      const c=m.capabilities||{};
      const blocked=['matting','layers','character_swap','required_file'].some(k=>k!==cap&&c[k]);
      return m.media_type===(t.endsWith('v')?'video':'image') && !blocked && c[cap];
    }).sort((a,b)=>score(b)-score(a));
  }
  function processors(kind) {
    return (catalog[kind]||[]).filter(p=>p.type==='spatial_upsampling' && p.status!=='disabled' && p.category!=='refiner');
  }
  function temporalProcessors() {
    return (catalog.video||[]).filter(p=>p.type==='temporal_upsampling' && p.status!=='disabled');
  }
  function make(type,x,y,label) {
    const local={};
    if (MODEL_NODES.includes(type)) {
      const m=compatible(type).find(m=>m.availability?.status==='available');
      Object.assign(local,{model_type:m?.model_type||'',seed:-1,quality:'balanced',prompt:''});
      if(['ai_edit','char_swap','style_transfer'].includes(type))local.edit_size='source';
      else if(type==='ai_upscale')Object.assign(local,{upscale_detail:'balanced',upscale_scale:2});
      else if(type!=='remove_bg')local.size={...defaultSize};
      if(type.endsWith('v'))local.duration_s=5;
      if (type==='i2i') local.image_edit_mode=m?.image_edit_modes?.[0]?.value||'';
    }
    if (type==='grab_frame') Object.assign(local,{position:'last',percent:50});
    if (type==='enhance_prompt') Object.assign(local,{mode:'image',prompt:'',instruction:'',model_type:''});
    if (type==='soundtrack') {
      const m=compatible('soundtrack').find(m=>m.availability?.status==='available')||compatible('soundtrack')[0];
      Object.assign(local,{model_type:m?.model_type||'',prompt:'',negative_prompt:'',seed:-1,soundtrack_mode:'replace',soundtrack_volume:35});
    }
    if (type==='outpaint') {
      const m=compatible('outpaint').find(m=>m.availability?.status==='available')||compatible('outpaint')[0];
      Object.assign(local,{model_type:m?.model_type||'',prompt:'',negative_prompt:'',seed:-1,video_outpaint_mode:'ratio',video_outpaint_ratio:'16:9',video_outpaint_margins:'0 0 50 50'});
    }
    if (type==='combine') Object.assign(local,{parts:['',''],separator:' '});
    if (type.endsWith('.choice')) Object.assign(local,{choices:['Option 1','Option 2'],value:'Option 1'});
    if (type.endsWith('.number')) Object.assign(local,{min:0,max:10,step:0.5,value:5});
    if (type.endsWith('.toggle')) local.value=true;
    if (type.endsWith('.seed')) local.value=-1;
    if (type.endsWith('.size')) local.value={...defaultSize};
    return {id:uid(),type,label:label||names[type],x,y,local,links:{},required:type.startsWith('input.')};
  }
  function setProcessor(n,p) {
    n.local.process_id=p?.id||'';
    n.local.parameters={};
    for (const param of p?.parameters||[]) {
      const v=param.default??(param.name==='multiplier' && param.enum?.includes(2)?2:param.enum?.[0]);
      if (v!=null) n.local.parameters[param.name]=v;
    }
  }
  function starter(which,label) {
    const g={id:uid(),name:label,description:'',nodes:[]};
    if (!which) return edit(g);
    if (which===4) {
      const src=make('input.image',0,0,'Source image');
      const prompt=make('input.text',0,220,'Edit instruction');
      const ed=make('ai_edit',250,0);
      ed.links={image_guide:src.id,prompt:prompt.id};
      const up=make('upscale',500,0), out=make('out.image',750,0);
      up.links.media=ed.id;
      setProcessor(up,processors('image')[0]);
      out.links.media=up.id;
      g.nodes.push(src,prompt,ed,up,out);
      return edit(g);
    }
    const portrait=which===2, video=which!==3;
    const a=make(portrait?'input.image':'input.text',0,0,portrait?'Portrait':'Scene description');
    const b=make(portrait?'i2i':'t2i',250,0);
    b.links[portrait?'image_guide':'prompt']=a.id;
    if (portrait) b.local.prompt='Preserve the face, pose and colours. Restore fine detail.';
    g.nodes.push(a,b);
    let last=b;
    if (video) {
      const motion=make('input.text',250,310,'Motion description'), anim=make('i2v',500,0);
      anim.links={image_start:b.id,prompt:motion.id};
      g.nodes.push(motion,anim);
      last=anim;
    } else {
      const size=make('input.size',0,210,'Output size');
      b.links.size=size.id;
      g.nodes.push(size);
    }
    const up=make('upscale',last.x+250,0), out=make(video?'out.video':'out.image',last.x+500,0);
    up.links.media=last.id;
    setProcessor(up,processors(video?'video':'image')[0]);
    out.links.media=up.id;
    g.nodes.push(up,out);
    edit(g);
  }
  function dirty() {return currentView==='edit' && JSON.stringify(graph)!==saved;}
  function close() {
    if (!dirty() || confirm('Discard unsaved changes?')) dialog.close();
  }
  dialog.oncancel=e=>{
    e.preventDefault();
    if (currentView==='edit' && connected) {connected='';draw();message('Connection cancelled');return;}
    if (currentView==='edit' && selected) {selected=null;draw();inspect();return;}
    close();
  };
  $('pipelines').onclick=()=>library().catch(err);
  async function library() {
    if (dialog.open && dirty() && !confirm('Discard unsaved changes?')) return;
    await refresh();
    if (!dialog.open) dialog.showModal();
    currentView='library';
    dialog.replaceChildren();
    const top=row(dialog);
    title(top,'Studio Pipelines');
    const impLabel=el('label',top,'Import JSON','small-btn pipe-browse');
    const impInput=el('input',impLabel);impInput.type='file';impInput.accept='application/json,.json';impInput.hidden=true;
    impInput.onchange=async()=>{
      const file=impInput.files[0];if(!file)return;
      try {
        const envelope=JSON.parse(await file.text());
        const res=await command({action:'import',envelope});
        catalog=await api('api/postprocess/catalog');
        await refresh();
        edit(res.graph,true);
        if(res.children)toast('Imported '+res.children+' child drafts. Publish children before the parent.');
        if(res.missing_models?.length) showImportBanner(res.missing_models,res.remapped_suggestions||{});
        else message('Imported draft'+(res.stripped_paths?' · cleared '+res.stripped_paths+' local path(s)':''));
      } catch(e){report(e);}
      finally {impInput.value='';}
    };
    button(top,'Back to Studio',close);
    const body=el('div',dialog,null,'pipe-home');
    title(body,'Start a new pipeline');
    el('p',body,'Choose an editable draft. Publish when you are ready to use it in Studio.');
    const grid=el('div',body,null,'pipe-grid');
    ['Blank canvas','Animate a generated image','Restore and animate a portrait','Generate a larger image','Edit and enlarge an image'].forEach((name,i)=>{
      const b=button(grid,name,async()=>{
        catalog=await api('api/postprocess/catalog');
        starter(i,i?name:'Untitled pipeline');
      },'pipe-starter');
      el('small',b,['Build from scratch','Text → Image → Video → Upscale','Portrait → Restore → Video → Upscale','Text → Image → Upscale','Image → AI Edit → Upscale'][i]);
    });
    title(body,'My pipelines');
    if (!records.length) el('p',body,'Your saved drafts and published tasks will appear here.');
    for (const r of records) {
      const line=row(body);
      line.classList.add('pipe-lib-row');
      const recent=state.jobs.find(j=>j.pipeline_id===r.id&&j.status==='done'&&j.outputs?.length);
      const cover=r.draft.cover||recent?.outputs[0];
      if(cover){
        const thumb=el(!r.draft.cover&&recent?.media_type==='video'?'video':'img',line,null,'pipe-cover');
        thumb.muted=true;thumb.preload='metadata';thumb.loading='lazy';
        thumb.onerror=()=>thumb.remove();
        thumb.src=mediaUrl(cover);
      }
      const info=el('div',line,null,'pipe-lib-info');
      const titleLine=el('div',info,null,'pipe-lib-title');
      el('strong',titleLine,r.draft.name);
      const outKind=fileKind(r.published||r.draft);
      if (outKind) el('span',titleLine,outKind==='video'?'Video':'Image','pipe-badge pipe-badge-kind');
      const statusCls=r.enabled?'is-enabled':r.published?'is-disabled':'is-draft';
      el('span',titleLine,r.enabled?'Enabled':r.published?'Disabled':'Draft','pipe-status-pill '+statusCls);
      if (r.published && JSON.stringify(r.draft)!==JSON.stringify(r.published))
        el('span',titleLine,'Unpublished changes','pipe-status-pill is-dirty');
      el('small',info,stepChain(r.draft),'pipe-chain');
      button(line,'Edit',async()=>{catalog=await api('api/postprocess/catalog');edit(clone(r.draft),true);});
      button(line,'Export JSON',()=>exportPipeline({id:r.id},r.draft.name));
      button(line,'Duplicate',async()=>{
        catalog=await api('api/postprocess/catalog');
        edit({...clone(r.draft),id:uid(),name:r.draft.name+' copy'});
      });
      if (r.published) button(line,r.enabled?'Disable':'Enable',async()=>{
        await command({id:r.id,action:'toggle'});await library();
      });
      button(line,'Delete',async()=>{
        if (confirm('Delete '+r.draft.name+'?')) {await command({id:r.id,action:'delete'});await library();}
      });
    }
  }
  async function exportPipeline(payload,name){
    const env=await command({action:'export',...payload});
    const blob=new Blob([JSON.stringify(env,null,2)],{type:'application/json'});
    const a=el('a');
    a.href=URL.createObjectURL(blob);
    a.download=((name||'pipeline').replace(/[^a-z0-9_-]+/gi,'-').toLowerCase()||'pipeline')+'.pipeline.json';
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),1000);
    if(env.stripped_paths)toast('Exported (stripped '+env.stripped_paths+' local image path(s)).','info');
  }
  function showImportBanner(missing,suggestions){
    const foot=$('pipe-progress');
    if(!foot)return;
    const banner=el('span',null,'Missing model(s): '+missing.join(', '));
    banner.className='pipe-error';
    message('Missing model(s): '+missing.join(', '));
    const fixable=Object.entries(suggestions);
    if(fixable.length){
      button(foot,'Use recommended installed models',()=>{
        change(()=>{
          for(const n of graph.nodes)if(n.local?.model_type&&suggestions[n.local.model_type])
            n.local.model_type=suggestions[n.local.model_type];
        });
        message('Remapped missing models to installed alternatives');
      });
    }
    foot.prepend(banner);
  }
  function updateStatusPill() {
    const pill=$('pipe-status-pill');
    if (!pill || !graph) return;
    const r=record(graph.id);
    if (snapshotMode && originId && !r) {
      pill.textContent='Run snapshot (copy)';
      pill.className='pipe-status-pill is-copy';
    } else if (!r) {
      pill.textContent='New draft';
      pill.className='pipe-status-pill is-draft';
    } else if (!r.published) {
      pill.textContent='Draft';
      pill.className='pipe-status-pill is-draft';
    } else if (dirty() || JSON.stringify(graph)!==JSON.stringify(r.published)) {
      pill.textContent='Unpublished changes';
      pill.className='pipe-status-pill is-dirty';
    } else {
      pill.textContent='Published';
      pill.className='pipe-status-pill is-enabled';
    }
  }
  function snapshot() {
    history.push(clone(graph));
    if (history.length>60) history.shift();
    future=[];
    message('Unsaved');
    updateStatusPill();
  }
  function message(text) {
    const m=$('pipe-message');
    if (m) {m.className='';m.textContent=text;}
  }
  function undo(from,to) {
    if (!from.length) return;
    to.push(graph);graph=from.pop();selected=null;connected='';
    const nameInput=$('pipe-name');
    if (nameInput && nameInput.value!==graph.name) nameInput.value=graph.name;
    message(dirty()?'Unsaved':'Saved'); draw();inspect();updateStatusPill();renderIssues();
  }
  function change(fn, redraw=true) {
    snapshot();fn();draw();if(redraw)inspect();updateStatusPill();renderIssues();
  }
  async function save(action) {
    const before=JSON.stringify(graph);
    const r=await command({action,graph});
    await refresh();
    if (before===JSON.stringify(graph)) {
      graph=r.draft;saved=JSON.stringify(graph);snapshotMode=false;originId=null;
      const origBtn=dialog.querySelector('.pipe-edit-orig');
      if (origBtn) origBtn.remove();
      message(action==='publish'?'Published in '+fileKind(graph):'Saved draft');
      draw();inspect();updateStatusPill();
    }
  }
  function edit(g,existing=false,jobId=null,origId=null) {
    if (!dialog.open) dialog.showModal();
    currentView='edit';graph=g;selected=null;connected='';history=[];future=[];activeValues={};
    originId=origId||null;snapshotMode=Boolean(jobId&&origId);
    saved=existing?JSON.stringify(g):'';
    runId=jobId||jobFor(g.id)?.id;
    submittedConfig=jobId?runConfig(g):null;
    if(runId && !jobId){
      const requested=runId;
      api('api/pipelines/'+requested).then(snapshot=>{
        if(runId!==requested)return;
        submittedConfig=runConfig(snapshot);
        progress();
      }).catch(()=>{ /* Old jobs may no longer have a snapshot. */ });
    }
    dialog.innerHTML='<div class="pipe-bar"></div><div class="pipe-work"><aside class="pipe-library"></aside><section class="pipe-stage"><div class="pipe-canvas"></div></section><aside class="pipe-inspect"></aside></div><div class="pipe-foot"><span id="pipe-message" role="status"></span><div id="pipe-issues"></div><div id="pipe-progress"></div></div>';
    const bar=dialog.querySelector('.pipe-bar'), lib=dialog.querySelector('.pipe-library');
    stage=dialog.querySelector('.pipe-stage');canvas=stage.firstChild;inspector=dialog.querySelector('.pipe-inspect');
    inspector.onchange=null;
    button(bar,'‹ Library',library);
    const name=el('input',bar,null,'pipe-name-input');
    name.id='pipe-name';name.type='text';name.value=g.name;name.setAttribute('aria-label','Pipeline name');
    name.onchange=()=>change(()=>{graph.name=name.value;},false);
    const pill=el('span',bar,'','pipe-status-pill');pill.id='pipe-status-pill';
    if (originId && record(originId)) {
      const orig=button(bar,'Edit original',()=>{
        if (!dirty() || confirm('Discard unsaved changes?')) edit(clone(record(originId).draft),true);
      });
      orig.classList.add('pipe-edit-orig');
    }
    button(bar,'Undo',()=>undo(history,future));button(bar,'Redo',()=>undo(future,history));
    button(bar,'Tidy',tidy);
    button(bar,'Fit',fit);
    for (const [name,factor] of [['−',.8],['+',1.25]]) {
      button(bar,name,()=>{
        const old=zoom;
        zoom=Math.min(2,Math.max(.2,zoom*factor));
        pan=pan.map((v,i)=>v+(v-(i?stage.clientHeight:stage.clientWidth)/2)*(zoom/old-1));
        transform();
      }).title=factor>1?'Zoom in':'Zoom out';
    }
    button(bar,'Run draft',previewForm);
    button(bar,'Export JSON',()=>exportPipeline({graph},graph.name));
    button(bar,'Save draft',()=>save('save'));
    button(bar,'Publish',()=>save('publish'),'primary-btn');
    button(bar,'Close',close);
    title(lib,'Add node');
    const search=el('input',lib);search.placeholder='Find a node';search.type='search';
    const libGroups=[
      ['Inputs',['input.image','input.text','input.choice','input.number','input.toggle','input.size','input.seed']],
      ['Processing',['t2i','i2i','ai_edit','remove_bg','char_swap','style_transfer','ai_upscale','outpaint','t2v','i2v','upscale','interpolate','soundtrack']],
      ['Utilities',['grab_frame','enhance_prompt','combine','fixed.image','fixed.text','fixed.choice','fixed.number','fixed.toggle','fixed.size','fixed.seed']],
      ['Outputs',['out.image','out.video']],
    ];
    for (const [heading,keys] of libGroups) {
      const grp=el('div',lib,null,'pipe-lib-group');
      el('h4',grp,heading);
      for (const key of keys) {
        const b=button(grp,names[key],()=>add(key));
        b.draggable=true;
        b.ondragstart=e=>e.dataTransfer.setData('application/x-pipeline-node',key);
      }
    }
    const pubSubs=records.filter(r=>r.published&&r.id!==g.id);
    if(pubSubs.length){
      const subGrp=el('div',lib,null,'pipe-lib-group pipe-lib-subs');
      el('h4',subGrp,'My Pipelines');
      for(const r of pubSubs){
        const b=button(subGrp,r.published.name,()=>{
          change(()=>{
            const k=graph.nodes.length;
            const n={id:uid(),type:'pipeline',label:r.published.name,x:(k%4)*250,y:Math.floor(k/4)*300,
              local:{pipeline_id:r.id,child_revision:r.revision},links:{},required:false};
            graph.nodes.push(n);selected=n.id;
          });
        });
        b.draggable=true;
        b.ondragstart=e=>e.dataTransfer.setData('application/x-pipeline-sub',r.id);
      }
    }
    search.oninput=()=>{
      const q=search.value.toLowerCase();
      lib.querySelectorAll('.pipe-lib-group').forEach(grp=>{
        let any=false;
        grp.querySelectorAll('button').forEach(b=>{
          const hide=!b.textContent.toLowerCase().includes(q);
          b.hidden=hide;
          if(!hide)any=true;
        });
        grp.hidden=!any;
      });
    };
    stage.ondragover=e=>e.preventDefault();
    stage.ondrop=e=>{
      e.preventDefault();
      const subId=e.dataTransfer.getData('application/x-pipeline-sub');
      if(subId&&record(subId)?.published){
        const [x,y]=point(e),r=record(subId);
        change(()=>{
          const n={id:uid(),type:'pipeline',label:r.published.name,x,y,local:{pipeline_id:subId,child_revision:record(subId)?.revision},links:{},required:false};
          graph.nodes.push(n);selected=n.id;
        });
        return;
      }
      const t=e.dataTransfer.getData('application/x-pipeline-node');
      if (Object.hasOwn(names,t)) add(t,...point(e));
    };
    stage.onpointerdown=startDrag;
    stage.addEventListener('pointermove',e=>{
      if(!connected)return;
      drawLiveWire(point(e));
    });
    stage.onwheel=e=>{
      e.preventDefault();const p=point(e),old=zoom;
      zoom=Math.max(.2,Math.min(2,zoom*(e.deltaY<0?1.12:.89)));
      pan=pan.map((v,i)=>v+p[i]*(old-zoom));transform();
    };
    message(existing?'Saved':'New draft');draw();fit();inspect();progress();updateStatusPill();
  }
  function point(e) {
    const r=stage.getBoundingClientRect();
    return [(e.clientX-r.left-pan[0])/zoom,(e.clientY-r.top-pan[1])/zoom];
  }
  function add(type,x,y) {
    change(()=>{
      const k=graph.nodes.length;
      const n=make(type,x??(k%4)*250,y??Math.floor(k/4)*300);
      graph.nodes.push(n);selected=n.id;
    });
  }
  function transform(){canvas.style.transform='translate('+pan[0]+'px,'+pan[1]+'px) scale('+zoom+')';}
  function fit(){
    const nodes=graph.nodes;
    const minX=Math.min(...nodes.map(n=>n.x),0),minY=Math.min(...nodes.map(n=>n.y),0);
    zoom=Math.min(1,Math.max(.2,(stage.clientWidth-50)/(Math.max(0,...nodes.map(n=>n.x))+210-minX)),
      Math.max(.2,(stage.clientHeight-40)/(Math.max(0,...nodes.map(n=>n.y))+285-minY)));
    if(stage.clientWidth<600 && !canvas.dataset.fitted)zoom=Math.max(.76,zoom);
    canvas.dataset.fitted='1';
    pan=[24-minX*zoom,22-minY*zoom];transform();
  }
  function startDrag(e) {
    if(e.target.closest('button,summary,details,video'))return;
    const item=e.target.closest('.pipe-card'), n=item && node(item.dataset.id);
    const p=[...pan];
    const moving=n?graph.nodes.filter(a=>a===n||(n.group&&a.group===n.group&&!e.shiftKey))
      .map(a=>({a,x:a.x,y:a.y,card:$('pipe-node-'+a.id)})):[];
    let moved=false;
    stage.setPointerCapture(e.pointerId);
    stage.onpointermove=m=>{
      const dx=m.clientX-e.clientX,dy=m.clientY-e.clientY;
      if (!moved && Math.hypot(dx,dy)<3) return;
      if(n && !moved)snapshot();
      moved=true;
      if(n){
        for(const {a,x,y,card} of moving){
          a.x=x+dx/zoom;a.y=y+dy/zoom;card.style.left=a.x+'px';card.style.top=a.y+'px';
        }
        lines();
      }
      else {pan=[p[0]+dx,p[1]+dy];transform();}
    };
    stage.onpointerup=stage.onpointercancel=()=>{
      stage.onpointermove=stage.onpointerup=stage.onpointercancel=null;
      if(n || !moved){selected=n?.id;connected='';draw();inspect();}
    };
  }

  function kind(n) {
    if (!n) return '';
    if (n.type==='pipeline') {
      const child=record(n.local?.pipeline_id)?.published||record(n.local?.pipeline_id)?.draft;
      return child?fileKind(child)||'media':'media';
    }
    if (n.type==='upscale'||n.type==='outpaint') return kind(node(n.links.media))||'media';
    if (n.type==='interpolate'||n.type==='soundtrack') return 'video';
    if (n.type==='grab_frame') return 'image';
    if (n.type==='combine'||n.type==='enhance_prompt') return 'text';
    if (n.type.includes('.')) {
      const sub=n.type.split('.')[1];
      return sub==='choice'?'text':sub;
    }
    return n.type.endsWith('v')?'video':'image';
  }
  const modelOf=n=>state.models.find(m=>m.model_type===n.local.model_type);
  function subInputs(n) {
    const child=record(n.local?.pipeline_id)?.published||record(n.local?.pipeline_id)?.draft;
    if(!child)return [];
    return reachable(child).filter(c=>c.type.startsWith('input.'));
  }
  function ports(n) {
    const t=n.type;
    if(t==='pipeline'){
      const out={};
      for(const inp of subInputs(n)){
        const raw=inp.type.split('.')[1];
        out['in_'+inp.id]=raw==='choice'?'text':raw;
      }
      return out;
    }
    if(t.startsWith('out.'))return {media:kind(n)};
    let result={};
    if(t==='upscale')result={media:'media'};
    else if(t==='interpolate'||t==='grab_frame')result={media:'video'};
    else if(t==='enhance_prompt')result={prompt:'text'};
    else if(t==='soundtrack')result={media:'video',prompt:'text',negative_prompt:'text',seed:'seed'};
    else if(t==='outpaint')result={media:'media',prompt:'text',negative_prompt:'text',seed:'seed'};
    else if(t==='remove_bg'||t==='ai_upscale')result={image_guide:'image',seed:'seed'};
    else if(t==='char_swap'||t==='style_transfer')result={image_guide:'image',ref0:'image',prompt:'text',seed:'seed'};
    else if(t==='combine')return Object.fromEntries(n.local.parts.map((_,i)=>['part'+i,'text']));
    else if(t.includes('.'))return {};
    else {
      const caps=modelOf(n)?.capabilities||{};
      if(t==='i2i'||t==='ai_edit')result.image_guide='image';
      if(t==='i2v'){result.image_start='image';if(caps.end_frame)result.image_end='image';}
      if(t==='ai_edit')for(let i=0;i<(n.refs||0);i++)result['ref'+i]='image';
      else if(t.startsWith('i')&&caps.ref_images)for(let i=0;i<(n.refs||0);i++)result['ref'+i]='image';
      result.prompt='text';
      if(caps.negative)result.negative_prompt='text';
      if(t==='t2v'||t==='i2v')result.duration_s='number';
      if(t==='i2i')result.denoising_strength='number';
      if(t!=='ai_edit')result.size='size';
      result.seed='seed';
    }
    if(BYPASSABLE.includes(t))result.enabled='toggle';
    return result;
  }
  function portLabel(key, nodeType, ownerNode) {
    if(nodeType==='pipeline'&&key.startsWith('in_')&&ownerNode){
      const cid=key.slice(3);
      const inp=subInputs(ownerNode).find(c=>c.id===cid);
      return inp?.label||key;
    }
    if(key==='ref0'&&nodeType==='char_swap')return 'Character sheet';
    if(key==='ref0'&&nodeType==='style_transfer')return 'Style reference';
    return ({image_guide:'Source image',image_start:'Start frame',image_end:'End frame',negative_prompt:'Negative prompt',
      media:'Media',prompt:'Prompt',size:'Size',seed:'Seed',enabled:'Enabled',duration_s:'Duration (s)',
      denoising_strength:'Strength'})[key]||key.replace(/^(part|ref)(\d+)$/,(_,t,i)=>(t==='part'?'Part ':'Reference ')+(+i+1));
  }
  function valid(src,target,type) {
    if(!src||src===target||src.type.startsWith('out.'))return false;
    const seen=new Set();
    function depends(n){
      if(seen.has(n.id))return false;
      seen.add(n.id);
      return n===target||Object.values(n.links).some(id=>node(id)&&depends(node(id)));
    }
    return !depends(src) && (type==='media'?['image','video'].includes(kind(src)):type===kind(src));
  }
  function connect(n,port,id) {
    if(id&&!valid(node(id),n,ports(n)[port]))throw Error('Choose a compatible source without a circular link.');
    change(()=>{
      if(id)n.links[port]=id;else delete n.links[port];
      selected=n.id;connected='';
    });
  }
  function tidy(){
    if(!graph.nodes.length)return;
    const depth=new Map();
    const visiting=new Set();
    function level(n){
      if(depth.has(n.id))return depth.get(n.id);
      if(visiting.has(n.id))return 0;
      visiting.add(n.id);
      const parents=Object.values(n.links||{}).map(node).filter(Boolean);
      const d=parents.length?Math.max(...parents.map(level))+1:0;
      visiting.delete(n.id);
      depth.set(n.id,d);
      return d;
    }
    for(const n of graph.nodes)level(n);
    const maxCol=Math.max(0,...depth.values());
    for(const n of graph.nodes)if(n.type.startsWith('out.'))depth.set(n.id,maxCol);
    const cols=new Map();
    for(const n of graph.nodes){
      const c=depth.get(n.id)||0;
      if(!cols.has(c))cols.set(c,[]);
      cols.get(c).push(n);
    }
    change(()=>{
      for(const [c,list] of [...cols.entries()].sort((a,b)=>a[0]-b[0])){
        list.sort((a,b)=>a.y-b.y||a.x-b.x);
        list.forEach((n,row)=>{n.x=c*260;n.y=row*260;});
      }
    });
    fit();
  }
  function nodeCat(n){
    if(n.type.startsWith('input.'))return 'input';
    if(n.type.startsWith('fixed.'))return 'fixed';
    if(n.type.startsWith('out.'))return 'output';
    if(n.type==='pipeline')return 'pipeline';
    if(n.type==='combine')return 'utility';
    return 'process';
  }
  function validateDraft(g){
    const issues=[];
    const outputs=g.nodes.filter(n=>n.type.startsWith('out.'));
    if(!outputs.length)issues.push({nodeId:null,text:'Connect one Image Output or Video Output.'});
    else if(outputs.length>1)issues.push({nodeId:outputs[1].id,text:'Keep only one Output node.'});
    const active=outputs.length===1?reachable(g):g.nodes;
    for(const n of active){
      const t=n.type,l=n.local||{};
      if(MODEL_NODES.includes(t)){
        const m=modelOf(n);
        if(!m)issues.push({nodeId:n.id,text:n.label+' — choose a model.'});
        else {
          const cap={i2v:'start_frame',i2i:'image_edit',ai_edit:'ai_edit',remove_bg:'matting',
            char_swap:'character_swap',style_transfer:'style_transfer',ai_upscale:'ai_upscale'}[t]||'text';
          const want=t.endsWith('v')?'video':'image';
          if(m.media_type!==want||!m.capabilities?.[cap])issues.push({nodeId:n.id,text:n.label+' — incompatible model.'});
        }
        if(t==='ai_edit'){
          if(!n.links.prompt&&!String(l.prompt||'').trim())issues.push({nodeId:n.id,text:n.label+' — describe the change.'});
          for(let i=0;i<(n.refs||0);i++)if(!n.links['ref'+i])issues.push({nodeId:n.id,text:n.label+' — connect or remove reference '+(i+1)+'.'});
        }
        if(t==='char_swap'){
          if(!n.links.ref0)issues.push({nodeId:n.id,text:n.label+' — connect a character sheet.'});
          if(!n.links.prompt&&!String(l.prompt||'').trim())issues.push({nodeId:n.id,text:n.label+' — describe who to replace.'});
        }
        if(t==='style_transfer'&&!n.links.ref0)issues.push({nodeId:n.id,text:n.label+' — connect a style reference.'});
        if(['i2i','ai_edit','i2v','remove_bg','char_swap','style_transfer','ai_upscale'].includes(t)){
          const slot=t==='i2v'?'image_start':'image_guide';
          if(!n.links[slot]&&!l[slot])issues.push({nodeId:n.id,text:n.label+' — connect a source image.'});
        }
      }else if(t==='upscale'){
        if(!l.process_id)issues.push({nodeId:n.id,text:n.label+' — choose an enlargement method.'});
        if(!n.links.media)issues.push({nodeId:n.id,text:n.label+' — connect an image or video.'});
      }else if(t==='interpolate'){
        if(!l.process_id)issues.push({nodeId:n.id,text:n.label+' — choose an interpolation method.'});
        if(!n.links.media)issues.push({nodeId:n.id,text:n.label+' — connect a video.'});
      }else if(t==='grab_frame'){
        if(!n.links.media)issues.push({nodeId:n.id,text:n.label+' — connect a video.'});
      }else if(t==='enhance_prompt'){
        if(!n.links.prompt&&!String(l.prompt||'').trim())issues.push({nodeId:n.id,text:n.label+' — enter a prompt to enhance.'});
      }else if(t==='soundtrack'){
        if(!modelOf(n))issues.push({nodeId:n.id,text:n.label+' — choose a soundtrack model.'});
        if(!n.links.media)issues.push({nodeId:n.id,text:n.label+' — connect a video.'});
      }else if(t==='outpaint'){
        if(!modelOf(n))issues.push({nodeId:n.id,text:n.label+' — choose an outpaint model.'});
        if(!n.links.media)issues.push({nodeId:n.id,text:n.label+' — connect an image or video.'});
      }else if(t==='pipeline'){
        const cid=l.pipeline_id;
        if(!cid)issues.push({nodeId:n.id,text:n.label+' — choose a published pipeline.'});
        else if(cid===g.id)issues.push({nodeId:n.id,text:n.label+' — cannot reference itself.'});
        else if(record(cid)?.published&&l.child_revision&&l.child_revision!==record(cid).revision)
          issues.push({nodeId:n.id,text:n.label+' — review the updated child version.'});
        else if(!record(cid)?.published)issues.push({nodeId:n.id,text:n.label+' — referenced pipeline is missing or unpublished.'});
      }else if(t==='fixed.image'&&!l.value){
        issues.push({nodeId:n.id,text:n.label+' — choose a fixed image.'});
      }
    }
    return issues;
  }
  function renderIssues(){
    const host=$('pipe-issues');
    if(!host||!graph)return;
    host.replaceChildren();
    const issues=validateDraft(graph);
    if(!issues.length){
      el('span',host,'Ready to publish','pipe-status-pill is-enabled');
      return;
    }
    const det=el('details',host,null,'pipe-issues-pop');
    el('summary',det,issues.length===1?'1 issue':issues.length+' issues');
    const list=el('ul',det);
    for(const item of issues){
      const li=el('li',list);
      const b=button(li,item.text,()=>{
        det.open=false;
        if(!item.nodeId)return;
        const n=node(item.nodeId);if(!n)return;
        selected=n.id;
        pan=[stage.clientWidth/2-(n.x+103)*zoom,stage.clientHeight/2-(n.y+90)*zoom];
        transform();draw();inspect();
      },'pipe-issue-link');
      b.dataset.nodeId=item.nodeId||'';
    }
  }
  function draw() {
    canvas.replaceChildren();
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    canvas.append(svg);
    if(!graph.nodes.length)el('p',canvas,'Add a node from the library to begin.','pipe-empty');
    const hasOutput=graph.nodes.some(n=>n.type.startsWith('out.'));
    const used=hasOutput?new Set(reachable(graph).map(n=>n.id)):null;
    for(const n of graph.nodes) {
      const card=el('article',canvas,null,'pipe-card');
      card.dataset.id=n.id;card.id='pipe-node-'+n.id;
      card.dataset.cat=nodeCat(n);
      card.style.left=n.x+'px';card.style.top=n.y+'px';
      card.classList.toggle('chosen',n.id===selected);
      const isUnused=Boolean(used&&!used.has(n.id));
      card.classList.toggle('pipe-unused',isUnused);
      card.tabIndex=0;
      card.onkeydown=e=>{if(e.key==='Enter'&&e.target===card){selected=n.id;draw();inspect();}};
      if(typeof n.group==='string'&&n.group){
        const tag=el('small',card,n.group,'pipe-group-tag');
        tag.title='Drag to move the group. Shift-drag to move this node.';
        tag.style.setProperty('--group-hue',String([...n.group].reduce((h,c)=>(h*31+c.codePointAt(0))%360,0)));
      }
      el('strong',card,n.label);
      el('small',card,[names[n.type],modelOf(n)?.name||n.local.process_id].filter(Boolean).join(' · '));
      if(isUnused)el('small',card,'Unused','pipe-meta');
      if(MODEL_NODES.includes(n.type)&&!modelOf(n))el('small',card,'Choose a model','pipe-error');
      for(const [port,type] of Object.entries(ports(n))) {
        const linked=Boolean(n.links[port]);
        const portRow=el('div',card,null,'pipe-in-row');
        const pl=portLabel(port,n.type,n);
        const b=button(portRow,(linked?'● ':'○ ')+pl,()=>{
          if(connected)connect(n,port,connected);
          else {selected=n.id;draw();inspect();inspector.querySelector('[data-port="'+port+'"]')?.focus();}
        },'pipe-in');
        b.dataset.port=port;
        b.dataset.type=type;
        if(connected){
          const ok=valid(node(connected),n,type);
          b.disabled=!ok;
          b.classList.toggle('can-connect',ok);
        }
        if(linked&&!connected){
          const x=button(portRow,'×',()=>connect(n,port,''),'pipe-unwire');
          x.title='Disconnect '+portLabel(port);
          x.setAttribute('aria-label','Disconnect '+portLabel(port));
        }
      }
      if(!n.type.startsWith('out.')){
        const outBtn=button(card,kind(n)+' ●',()=>{
          connected=connected===n.id?'':n.id;draw();
          message(connected?'Select a highlighted input to connect':'Connection cancelled');
        },'pipe-out');
        outBtn.dataset.type=kind(n);
      }
      el('small',card,'','pipe-state');
    }
    lines();progress();renderIssues();
  }
  function offsetY(nodeEl,stop){
    let y=nodeEl.offsetHeight/2;
    for(let p=nodeEl;p&&p!==stop;p=p.offsetParent)y+=p.offsetTop;
    return y;
  }
  function drawLiveWire(pt){
    const svg=canvas?.firstChild;if(!svg)return;
    svg.querySelector('.pipe-wire-live')?.remove();
    const src=node(connected),from=$('pipe-node-'+connected)?.querySelector('.pipe-out');
    if(!src||!from)return;
    const x=src.x+206,y=src.y+offsetY(from,$('pipe-node-'+connected));
    const bend=Math.max(24,Math.min(120,Math.abs(pt[0]-x)*.5));
    const line=document.createElementNS(svg.namespaceURI,'path');
    line.setAttribute('class','pipe-wire-live');
    line.setAttribute('data-type',kind(src));
    line.setAttribute('d','M'+x+' '+y+' C'+(x+bend)+' '+y+' '+(pt[0]-bend)+' '+pt[1]+' '+pt[0]+' '+pt[1]);
    svg.append(line);
  }
  function lines() {
    const svg=canvas.firstChild;svg.replaceChildren();
    for(const n of graph.nodes)for(const [key,id] of Object.entries(n.links)) {
      const src=node(id),srcCard=$('pipe-node-'+id),dstCard=$('pipe-node-'+n.id);
      const from=srcCard?.querySelector('.pipe-out');
      const to=dstCard?.querySelector('[data-port="'+key+'"]');
      if(!from||!to)continue;
      const x=src.x+206,y=src.y+offsetY(from,srcCard),b=n.y+offsetY(to,dstCard);
      const bend=Math.max(22,Math.min(100,(n.x-x)*.5));
      const d='M'+x+' '+y+' C'+(x+bend)+' '+y+' '+(n.x-bend)+' '+b+' '+n.x+' '+b;
      const wireType=to.dataset.type||kind(src);
      const hit=document.createElementNS(svg.namespaceURI,'path');
      hit.setAttribute('class','pipe-wire-hit');
      hit.setAttribute('d',d);
      const titleEl=document.createElementNS(svg.namespaceURI,'title');
      titleEl.textContent='Click to disconnect '+portLabel(key);
      hit.append(titleEl);
      const line=document.createElementNS(svg.namespaceURI,'path');
      line.setAttribute('class','pipe-wire');
      line.setAttribute('data-type',wireType);
      line.setAttribute('d',d);
      const onClick=e=>{e.stopPropagation();connect(n,key,'');};
      hit.addEventListener('click',onClick);
      line.addEventListener('click',onClick);
      svg.append(hit,line);
    }
  }
  function bind(parent,label,obj,key,opts,redraw=false) {
    return field(parent,label,obj[key],v=>change(()=>obj[key]=v,redraw),opts);
  }
  function valueField(box,type,label,value,update,meta={}) {
    if(type==='size')return sizeFields(box,value,update);
    if(type==='choice'){
      const opts=(meta.choices||[]).map(c=>[c,c]);
      return field(box,label,value??opts[0]?.[0]??'',update,opts.length?opts:[['','(no choices)']]);
    }
    if(type==='number'){
      const lo=Number(meta.min??0),hi=Number(meta.max??100),step=Number(meta.step??1);
      const wrap=el('label',box,null,'pipe-field');
      el('span',wrap,label);
      const rowEl=el('div',wrap,null,'pipe-number-row');
      const range=el('input',rowEl);range.type='range';range.min=lo;range.max=hi;range.step=step;range.value=value??lo;
      const num=el('input',rowEl);num.type='number';num.min=lo;num.max=hi;num.step=step;num.value=value??lo;
      range.oninput=()=>{num.value=range.value;};
      range.onchange=()=>{num.value=range.value;try{update(Number(range.value));}catch(err){report(err);}};
      num.onchange=()=>{range.value=num.value;try{update(Number(num.value));}catch(err){report(err);}};
      return num;
    }
    if(type==='toggle'){
      return field(box,label,value!==false,update,'checkbox');
    }
    if(type==='image') {
      const zone=el('div',box,null,'pipe-image');
      el('strong',zone,label);
      const preview=el('img',zone);
      const tools=el('div',zone,null,'pipe-image-tools');
      const browse=el('label',tools,'Upload','small-btn pipe-browse');
      const picker=el('input',browse);picker.type='file';picker.accept='image/*';picker.hidden=true;
      const hist=field(tools,'From History','',v=>set(v),[['','Choose image…'],...state.gallery.filter(m=>m.kind==='image').map(m=>[m.path,m.name])]);
      hist.parentElement.classList.add('pipe-hist-field');
      const clearBtn=button(tools,'×',()=>set(''),'small-btn pipe-clear-btn');
      clearBtn.title='Clear image';clearBtn.setAttribute('aria-label','Clear image');
      const render=v=>{preview.hidden=!v;clearBtn.hidden=!v;if(v)preview.src=mediaUrl(v);};
      render(value);
      const set=v=>{update(v);render(v);};
      const upload=async file=>{
        if(!file?.type.startsWith('image/'))throw Error('Choose an image.');
        const body=new FormData();body.append('file',file);
        set((await api('api/upload',{method:'POST',body})).path);
      };
      picker.onchange=()=>upload(picker.files[0]).catch(report);
      zone.tabIndex=0;
      zone.ondragover=e=>e.preventDefault();
      zone.ondrop=e=>{
        e.preventDefault();e.stopPropagation();$('composer-dock').classList.remove('drag-over');
        const path=e.dataTransfer.getData('application/x-studio-gallery');
        if(path) {
          if(state.gallery.some(m=>m.path===path&&m.kind==='image'))set(path);
          else report(Error('Choose an image.'));
        }else upload(e.dataTransfer.files[0]).catch(report);
      };
      zone.onpaste=e=>{if(e.clipboardData.files.length){e.preventDefault();e.stopPropagation();upload(e.clipboardData.files[0]).catch(report);}};
    } else if(type==='seed') {
      const wrap=el('label',box,null,'pipe-field');
      el('span',wrap,label);
      const seedRow=el('div',wrap,null,'pipe-seed-row');
      const input=el('input',seedRow);input.type='number';input.value=value??-1;
      input.onchange=()=>{try{update(Number(input.value));}catch(err){report(err);}};
      const dice=button(seedRow,'🎲',()=>{
        const cur=Number(input.value);
        const next=cur===-1?Math.floor(Math.random()*2147483647):-1;
        input.value=String(next);
        update(next);
      },'small-btn pipe-seed-btn');
      dice.title='Toggle random (-1) / fixed seed';
      dice.setAttribute('aria-label','Randomize seed');
    } else field(box,label,value,update,'textarea');
  }
  function property(n,port,type) {
    const box=el('div',inspector,null,'pipe-prop'),label=portLabel(port,n.type,n);
    const src=node(n.links[port]);
    const choices=graph.nodes.filter(s=>valid(s,n,type)).map(s=>[s.id,s.label]);
    const select=field(box,label,src?.id||'',v=>connect(n,port,v),[['','No connection'],...choices]);
    select.dataset.port=port;
    const part=port.startsWith('part'),obj=part?n.local.parts:n.local,k=part?+port.slice(4):port;
    if(src){
      const actions=row(box);
      button(actions,'Go to source',()=>{selected=src.id;draw();inspect();});
      button(actions,'Disconnect',()=>connect(n,port,''));
      return;
    }
    if(!types.includes(type)||port==='media')return;
    if(!port.startsWith('ref'))valueField(box,type,'Local '+label,obj[k],v=>change(()=>obj[k]=v,false));
    if(port==='prompt'&&(['ai_edit','char_swap','style_transfer','i2i','i2v'].includes(n.type))&&(n.type==='ai_edit'||['char_swap','style_transfer'].includes(n.type)||(n.refs||0)>0)){
      const count=n.type==='ai_edit'?1+(n.refs||0):['char_swap','style_transfer'].includes(n.type)?2:(n.refs||0);
      const chips=el('div',box,null,'pipe-mention-chips');
      const area=box.querySelector('textarea');
      for(let i=1;i<=count;i++){
        const token='@Image'+i;
        button(chips,token,()=>{
          if(!area)return;
          const sep=area.value&&!/\s$/.test(area.value)?' ':'';
          area.value=area.value+sep+token;
          area.dispatchEvent(new Event('change'));
          area.focus();
        },'small-btn pipe-mention-chip');
      }
    }
    const actions=row(box);
    for(const exposed of [true,false])button(actions,exposed?'Expose to Studio':'Create fixed value',()=>{
      change(()=>{
        const input=make((exposed?'input.':'fixed.')+type,n.x-255,n.y+Object.keys(n.links).length*190,label);
        if(obj[k]!=null && !(exposed&&type==='image'))input.local.value=clone(obj[k]);
        graph.nodes.push(input);n.links[port]=input.id;selected=input.id;
      });
      fit();
    });
  }
  function singleSetting(box,f,values,defaults) {
    const value=values[f.key]??defaults[f.key]??f.default;
    const choices=f.choices?.map(c=>Array.isArray(c)?[c[1],c[0]]:[c,c]);
    const input=field(box,f.label||f.key,value,v=>change(()=>{
      values[f.key]=choices?.find(c=>String(c[0])===v)?.[0]??v;
    },false),choices?.length?choices:f.type==='boolean'?'checkbox':['integer','number'].includes(f.type)?'number':'text');
    for (const attr of ['min','max','step'])if(f[attr]!=null)input[attr]=f[attr];
    input.disabled=!!f.readonly;
  }
  async function settings(n,box) {
    const l=n.local,key=l.model_type;
    if(!key)return;
    const schema=state.schemas.get(key)||await api('api/models/'+encodeURIComponent(key));
    if(!box.isConnected||key!==l.model_type)return;
    const preset=schema.presets.find(p=>p.id===l.preset_id);
    const sourcePort=n.type==='i2v'?'image_start':'image_guide';
    const sizeReadout=el('small',box);
    button(box,'Check output size',async()=>{
      const input=node(n.links[sourcePort]);
      const size=node(n.links.size);
      const path=activeValues[input?.id]??input?.local.value??l[sourcePort];
      if(['ai_edit','remove_bg','char_swap','style_transfer'].includes(n.type)){
        if(!path){sizeReadout.textContent=input?'Size depends on the upstream image.':'Choose a source image first.';return;}
        const taskName={ai_edit:'AI Edit',remove_bg:'Remove Background',char_swap:'Character Swap',style_transfer:'Style Transfer'}[n.type];
        const payload={model_type:key,task_name:taskName,edit_size:n.type==='remove_bg'?'source':l.edit_size||'source',attachments:{image_refs:[path]}};
        const result=await api('api/output-size',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
        sizeReadout.textContent=[result.resolution,result.video_length&&result.video_length+' frames',...(result.warnings||[])].filter(Boolean).join(' · ');
        return;
      }
      if(n.type==='ai_upscale'){
        if(!path){sizeReadout.textContent=input?'Size depends on the upstream image.':'Choose a source image first.';return;}
        const payload={model_type:key,task_name:'AI Upscale',upscale_scale:Number(l.upscale_scale||2),upscale_detail:l.upscale_detail||'balanced',attachments:{image_guide:path}};
        const result=await api('api/output-size',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
        sizeReadout.textContent=[result.resolution,result.video_length&&result.video_length+' frames',...(result.warnings||[])].filter(Boolean).join(' · ');
        return;
      }
      if(input&&!path){sizeReadout.textContent='Size depends on the upstream image.';return;}
      const payload={model_type:key,task_name:({t2i:'Text to image',i2i:'Image to image',i2v:'Animate an image',t2v:'Text to video'})[n.type],
        duration_s:l.duration_s,attachments:{[sourcePort]:path},...(activeValues[size?.id]??size?.local.value??l.size)};
      const result=await api('api/output-size',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
      sizeReadout.textContent=[result.resolution,result.video_length&&result.video_length+' frames',...(result.warnings||[])].filter(Boolean).join(' · ');
    });
    field(box,'Preset',l.preset_id||'',id=>change(()=>{
      const p=schema.presets.find(p=>p.id===id);
      l.preset_id=id;l.preset_revision=p?.revision;l.preset_lora_edits=[];
      if(p?.prompts)Object.assign(l,p.prompts);
    }),[['','Model defaults'],...schema.presets.map(p=>[p.id,p.name||p.id])]);
    bind(box,'Quality',l,'quality',['fast','balanced','high']);
    if(kind(n)==='video')bind(box,'Duration (seconds)',l,'duration_s','number');
    if(['char_swap','style_transfer'].includes(n.type))bind(box,'Canvas',l,'edit_size',[['source','Source size if it fits'],['model','Model budget']]);
    if(n.type==='ai_upscale'){
      bind(box,'Scale',l,'upscale_scale',[['1.5','1.5×'],['2','2×'],['4','4×']]);
      bind(box,'Detail',l,'upscale_detail',[['faithful','Faithful'],['balanced','Balanced'],['creative','Creative']]);
    }
    if(n.type==='ai_edit')bind(box,'Canvas',l,'edit_size',[['source','Source size if it fits'],['model','Model budget']]);
    if(n.type==='i2i'){
      bind(box,'Edit mode',l,'image_edit_mode',schema.image_edit_modes.map(m=>[m.value,m.label]),true);
      if(l.image_edit_mode?.includes('G')){
        const f=field(box,'Strength',l.denoising_strength??.75,v=>change(()=>l.denoising_strength=v,false),'number');
        f.min=.05;f.max=1;f.step=.05;
      }
    }
    const loras=el('details',box);el('summary',loras,'LoRAs');
    for(const [index,item] of (preset?.files||[]).entries()){
      const edit=l.preset_lora_edits?.find(e=>e.index===index);
      const apply=patch=>change(()=>{
        const edits=l.preset_lora_edits??=[];
        if(edit)Object.assign(edit,patch);
        else edits.push({file:item.file,index,strength:Number(item.multiplier)||1,...patch});
      },false);
      field(loras,item.file+' (preset)',!edit?.removed,v=>apply({removed:!v}),'checkbox');
      field(loras,'Strength',edit?.strength??(Number(item.multiplier)||1),v=>apply({strength:v}),'number').step='any';
    }
    field(loras,'Add LoRA','',file=>{if(file)change(()=>(l.loras??=[]).push({file,multiplier:1}));},
      [['','Select…'],...schema.loras.filter(file=>!l.loras?.some(a=>a.file===file))]);
    for(const entry of l.loras||[]){
      bind(loras,entry.file,entry,'multiplier','number').step='any';
      button(loras,'Remove',()=>change(()=>l.loras.splice(l.loras.indexOf(entry),1)));
    }
    const adv=el('details',box);el('summary',adv,'Advanced settings');
    button(adv,'Reset overrides',()=>change(()=>l.advanced_overrides={}));
    const defaults={...schema.defaults,...preset?.values};
    for(const f of schema.fields)if(!(f.key==='denoising_strength'&&(['ai_edit','remove_bg','char_swap','style_transfer','ai_upscale'].includes(n.type)||l.image_edit_mode?.includes('G'))))
      singleSetting(adv,f,l.advanced_overrides??={},defaults);
  }
  function inspect() {
    inspector.onchange=null;
    inspector.replaceChildren();
    const n=node(selected);
    if(!n){
      title(inspector,'Pipeline settings');
      field(inspector,'Name',graph.name,v=>change(()=>{graph.name=v;const ni=$('pipe-name');if(ni)ni.value=v;},false));
      bind(inspector,'Description',graph,'description','textarea');
      field(inspector,'Library thumbnail',graph.cover||'',v=>change(()=>graph.cover=v,false),
        [['','Latest result'],...state.gallery.filter(m=>m.kind==='image').map(m=>[m.path,m.name])]);
      for(const group of new Set(graph.nodes.map(a=>a.group).filter(Boolean))){
        const members=graph.nodes.filter(a=>a.group===group);
        const bar=row(inspector);
        button(bar,group+' · '+members.length,()=>{selected=members[0].id;draw();inspect();});
        button(bar,'Ungroup',()=>change(()=>members.forEach(a=>delete a.group)));
      }
      title(inspector,'Studio fields');
      const inputs=reachable(graph).filter(a=>a.type.startsWith('input.'));
      for(const a of inputs){
        const r=row(inspector);
        button(r,a.label,()=>{selected=a.id;draw();inspect();});
        for(const dir of [-1,1])button(r,dir<0?'↑':'↓',()=>{
          const other=inputs[inputs.indexOf(a)+dir];
          if(other)change(()=>{const i=graph.nodes.indexOf(a),j=graph.nodes.indexOf(other);graph.nodes[i]=other;graph.nodes[j]=a;});
        });
      }
      button(inspector,'Preview Studio form',previewForm);
      return;
    }
    title(inspector,names[n.type]);
    bind(inspector,'Node name',n,'label');
    const group=field(inspector,'Group',n.group||'',v=>change(()=>n.group=v.trim(),false));
    group.placeholder='Name a group or choose one';
    const groups=el('datalist',inspector);groups.id='pipe-groups';
    for(const name of new Set(graph.nodes.map(a=>a.group).filter(Boolean)))el('option',groups).value=name;
    group.setAttribute('list',groups.id);
    if(!n.type.includes('.')&&n.type!=='combine'){
      const actions=row(inspector);
      button(actions,'Run up to here',()=>previewForm({until:n.id}));
      button(actions,'Force regenerate',()=>previewForm({force:n.id})).disabled=!reachable(graph).includes(n);
    }
    const r=row(inspector);
    button(r,'Duplicate',()=>change(()=>{
      const copy={...clone(n),id:uid(),x:n.x+35,y:n.y+90};graph.nodes.push(copy);selected=copy.id;
    }));
    button(r,'Delete',()=>change(()=>{
      graph.nodes=graph.nodes.filter(a=>a!==n);
      for(const a of graph.nodes)for(const k in a.links)if(a.links[k]===n.id)delete a.links[k];
      selected=null;
    }));
    if(n.type.startsWith('input.')||n.type.startsWith('fixed.')){
      const exposed=n.type.startsWith('input.');
      const rawType=n.type.split('.')[1];
      if(exposed){
        bind(inspector,'Required',n,'required','checkbox');
        bind(inspector,'Help text',n,'help');
        bind(inspector,'Section',n,'section');
        if(rawType!=='toggle')bind(inspector,'Show when enabled',n,'show_if',
          [['','Always'],...reachable(graph).filter(a=>a.type==='input.toggle').map(a=>[a.id,a.label])]);
      }
      if(rawType==='choice'){
        field(inspector,'Choices (one per line)',(n.local.choices||[]).join('\n'),v=>change(()=>{
          const list=v.split('\n').map(s=>s.trim()).filter(Boolean);
          n.local.choices=list;
          if(!list.includes(n.local.value))n.local.value=list[0]||'';
        }),'textarea');
      }
      if(rawType==='number'){
        field(inspector,'Min',n.local.min??0,v=>change(()=>n.local.min=Number(v)),'number');
        field(inspector,'Max',n.local.max??100,v=>change(()=>n.local.max=Number(v)),'number');
        field(inspector,'Step',n.local.step??1,v=>change(()=>n.local.step=Number(v)),'number');
      }
      valueField(inspector,rawType,exposed?'Default':'Value',n.local.value,v=>change(()=>n.local.value=v,false),n.local);
      button(inspector,exposed?'Make fixed':'Expose to Studio',()=>change(()=>n.type=(exposed?'fixed.':'input.')+rawType));
      return;
    }
    if(n.type==='combine'){
      bind(inspector,'Separator',n.local,'separator');
      button(inspector,'Add part',()=>change(()=>n.local.parts.push(''))).disabled=n.local.parts.length>=32;
      button(inspector,'Remove last part',()=>change(()=>{
        n.local.parts.pop();delete n.links['part'+n.local.parts.length];
      })).disabled=n.local.parts.length<=1;
      const preview=el('p',inspector);
      const text=(s)=>s.type==='combine'?s.local.parts.map((p,i)=>{
        const linked=node(s.links['part'+i]);
        return linked?text(linked):p;
      }).filter(Boolean).join(s.local.separator):activeValues[s.id]??s.local.value??'';
      inspector.onchange=()=>preview.textContent=text(n);
      preview.textContent=text(n);
    }else if(n.type==='interpolate'){
      const list=temporalProcessors();
      const proc=list.find(p=>p.id===n.local.process_id);
      field(inspector,'Interpolation method',proc?.id||'',v=>change(()=>setProcessor(n,list.find(p=>p.id===v))),
        [['','Select method…'],...list.map(p=>[p.id,p.label+(p.download_needed?' · Download':'')])]);
      const box=el('div',inspector);
      renderProcessorFields(box,proc,n.local.parameters);
      box.onchange=e=>{
        const f=e.target;
        const v=f.type==='checkbox'?f.checked:['integer','number'].includes(f.dataset.paramType)?+f.value:f.value;
        change(()=>n.local.parameters[f.dataset.paramName]=v,false);
      };
    }else if(n.type==='pipeline'){
      const pub=records.filter(r=>r.published&&r.id!==graph.id);
      field(inspector,'Sub-pipeline',n.local.pipeline_id,v=>change(()=>{
        n.local={pipeline_id:v,child_revision:record(v)?.revision};n.links={};
      }),[['','Select pipeline…'],...pub.map(r=>[r.id,r.published.name])]);
      const targetRec=record(n.local.pipeline_id);
      if(targetRec?.published){
        if(n.local.child_revision&&n.local.child_revision!==targetRec.revision){
          el('p',inspector,'A newer version is published. Check input connections before running.','pipe-error');
          button(inspector,'Use latest version',()=>change(()=>n.local.child_revision=targetRec.revision));
        }
        const nested=el('details',inspector);
        el('summary',nested,'Child steps');
        for(const child of reachable(targetRec.published))el('div',nested,child.label+' · '+names[child.type]);
      }else el('p',inspector,'Publish this child draft first.','pipe-error');
      if(targetRec?.draft)button(inspector,'Open sub-pipeline',async()=>{
        if(!dirty()||confirm('Discard unsaved changes?')){
          catalog=await api('api/postprocess/catalog');
          edit(clone(targetRec.draft),true);
        }
      });
    }else if(n.type==='grab_frame'){
      bind(inspector,'Frame position',n.local,'position',[['first','First frame'],['last','Last frame'],['percent','By percentage']],true);
      if(n.local.position==='percent'){
        const pf=bind(inspector,'Percent (0–100)',n.local,'percent','number');
        pf.min=0;pf.max=100;pf.step=1;
      }
    }else if(n.type==='enhance_prompt'){
      bind(inspector,'Mode',n.local,'mode',[['image','Image prompt'],['video','Video prompt']]);
      bind(inspector,'Guidance (optional)',n.local,'instruction','textarea');
    }else if(n.type==='soundtrack'){
      const models=compatible('soundtrack');
      bind(inspector,'Soundtrack model',n.local,'model_type',[['','Select model…'],...models.map(m=>[m.model_type,m.name+' · '+m.availability?.status])]);
      bind(inspector,'Audio mode',n.local,'soundtrack_mode',[['replace','Replace audio'],['mix','Mix with original'],['auto','Auto']],true);
      if(['mix','auto'].includes(n.local.soundtrack_mode)){
        const vf=bind(inspector,'Volume (0–100)',n.local,'soundtrack_volume','number');
        vf.min=0;vf.max=100;vf.step=5;
      }
    }else if(n.type==='outpaint'){
      const mediaKind=kind(node(n.links.media));
      const models=compatible('outpaint').filter(m=>!['image','video'].includes(mediaKind)||m.media_type===mediaKind);
      if(mediaKind&&!models.some(m=>m.model_type===n.local.model_type))
        el('p',inspector,'Choose a model for this '+mediaKind+' input.','pipe-error');
      bind(inspector,'Outpaint model',n.local,'model_type',[['','Select model…'],...models.map(m=>[m.model_type,m.name+' · '+m.availability?.status])]);
      bind(inspector,'Outpaint mode',n.local,'video_outpaint_mode',[['ratio','Target aspect ratio'],['margins','Custom margins']],true);
      if((n.local.video_outpaint_mode||'ratio')==='ratio')
        bind(inspector,'Target aspect',n.local,'video_outpaint_ratio',['16:9','9:16','1:1','4:3','2.39:1']);
      else
        bind(inspector,'Margins (top bottom left right)',n.local,'video_outpaint_margins');
    }else if(n.type==='upscale'){
      const list=processors(kind(n));
      const proc=list.find(p=>p.id===n.local.process_id);
      field(inspector,'Spatial enlargement',proc?.id||'',v=>change(()=>setProcessor(n,list.find(p=>p.id===v))),
        [['','Select method…'],...list.map(p=>[p.id,p.label+(p.download_needed?' · Download':'')])]);
      const box=el('div',inspector);
      renderProcessorFields(box,proc,n.local.parameters);
      for(const option of box.querySelectorAll('[data-param-name=multiplier] option'))if(+option.value<=1)option.disabled=true;
      box.onchange=e=>{
        const f=e.target;
        const v=f.type==='checkbox'?f.checked:['integer','number'].includes(f.dataset.paramType)?+f.value:f.value;
        change(()=>n.local.parameters[f.dataset.paramName]=v,false);
      };
    }else if(!n.type.includes('.')){
      el('h4',inspector,'Model & Options','pipe-section-head');
      const models=compatible(n.type);
      const picker=field(inspector,'Model',n.local.model_type,v=>change(()=>{
        if(v===n.local.model_type)return;
        const perModel=n.tuning??={};
        const keys=['preset_id','preset_revision','preset_lora_edits','loras','advanced_overrides','image_edit_mode','denoising_strength'];
        perModel[n.local.model_type]=Object.fromEntries(keys.map(k=>[k,n.local[k]]));
        for (const k of keys) delete n.local[k];
        n.local.model_type=v;
        const m=modelOf(n);
        if(n.type==='i2i')n.local.image_edit_mode=m?.image_edit_modes?.[0]?.value||'';
        if(perModel[v])Object.assign(n.local,perModel[v]);
      }),[['','Select model…'],...models.map(m=>[m.model_type,m.name+' · '+m.availability?.status])]);
      const search=field(inspector,'Find a model','',()=>{});
      const filters=row(inspector);
      const installed=field(filters,'Installed',false,filter,'checkbox');
      const stars=field(filters,'Favorites',false,filter,'checkbox');
      function filter(){
        for(const [i,m] of models.entries())picker.options[i+1].hidden=
          !picker.options[i+1].text.toLowerCase().includes(search.value.toLowerCase()) ||
          (installed.checked&&m.availability?.status!=='available')||(stars.checked&&!favorites.has(m.model_type));
      }
      search.oninput=filter;
      const box=el('div',inspector);
      settings(n,box).catch(report);
      const m=modelOf(n);
      const maxRefs=n.type==='ai_edit'?Math.max(0,(m?.editor?.limit||1)-1):
        (['i2i','i2v'].includes(n.type)&&m?.capabilities.ref_images?(m.capabilities.single_reference?1:m.reference_limit||32):0);
      if(maxRefs>0)
        button(inspector,'Add reference',()=>change(()=>n.refs=(n.refs||0)+1)).disabled=(n.refs||0)>=maxRefs;
      if(n.refs)button(inspector,'Remove last reference',()=>change(()=>delete n.links['ref'+(--n.refs)]));
    }
    if(Object.keys(ports(n)).length)el('h4',inspector,'Inputs & Wiring','pipe-section-head');
    for(const [port,type] of Object.entries(ports(n)))property(n,port,type);
    for(const port in n.links)if(!ports(n)[port])button(inspector,'Remove incompatible '+port,()=>connect(n,port,''));
  }

  function previewForm(options={}){
    inspector.onchange=null;
    selected=null;draw();
    runForm(inspector,graph,activeValues,null,options);
    button(inspector,'Back to settings',inspect);
  }
  function runForm(parent,g,values,revision,{until,force}={}) {
    parent.replaceChildren();
    title(parent,g.name);
    if(g.description)el('p',parent,g.description);
    if(until)el('p',parent,'Preview through '+node(until).label+'. No History entry will be created.');
    if(force)el('p',parent,'Run the full pipeline and regenerate '+node(force).label+' even if unchanged.');
    const inputs=reachable(g,until).filter(n=>n.type.startsWith('input.'));
    const sections=new Map(),boxes=new Map();
    const visibility=()=>{
      for(const [n,box] of boxes){
        const toggle=n.type!=='input.toggle'&&inputs.find(a=>a.id===n.show_if&&a.type==='input.toggle');
        box.hidden=!!toggle&&!(values[toggle.id]??toggle.local.value);
      }
      for(const section of sections.values())section.hidden=![...section.querySelectorAll('.pipe-prop')].some(b=>!b.hidden);
    };
    for(const n of inputs){
      if(n.section&&!sections.has(n.section)){
        const section=el('section',parent,null,'pipe-section');
        title(section,n.section);sections.set(n.section,section);
      }
      const box=el('div',sections.get(n.section)||parent,null,'pipe-prop');
      boxes.set(n,box);
      const type=n.type.split('.')[1];
      const label=n.label+(n.required?' *':'');
      if(type==='size')el('strong',box,label);
      valueField(box,type,label,values[n.id]??n.local.value,v=>{values[n.id]=v;visibility();},n.local);
      if(n.help)el('small',box,n.help);
    }
    visibility();
    const download=field(parent,'Allow required downloads for this run',false,()=>{},'checkbox');
    download.parentElement.hidden=!needsDownload(g,until);
    const run=button(parent,until?'Run preview':force?'Regenerate and run':parent===inspector?'Run pipeline':'Generate',async()=>{
      run.disabled=true;
      try {
        const submitted=runConfig(g);
        const job=await command({action:revision?'run':'test',id:g.id,revision,graph:revision?undefined:g,
          values,until,force,download:download.checked});
        if(parent===inspector){runId=job.id;submittedConfig=submitted;message('Queued');progress();}
        else showPanel('queue');
      }finally{run.disabled=false;download.checked=false;}
    },'primary-btn');
  }
  function leave(){
    runner=null;
    $('composer-dock').classList.remove('pipe-active');
    form.hidden=true;form.replaceChildren();
  }
  function select(id) {
    const r=record(id);if(!r?.enabled)return;
    runner=r.published;
    const key=id+r.revision;
    if(!drafts.has(key))drafts.set(key,{});
    $('composer-dock').classList.add('pipe-active');
    form.hidden=false;
    runForm(form,runner,drafts.get(key),r.revision);
    const head=row(form);head.classList.add('pipe-runner-head');
    el('small',head,stepChain(runner),'pipe-chain');
    button(head,'Edit pipeline',async()=>{catalog=await api('api/postprocess/catalog');edit(clone(r.draft),true);});
    form.prepend(head);
    showPanel('queue',{persist:false});
  }
  function restore(recipe){
    const g=clone(recipe.graph);
    const origId=g.id;
    setMode(fileKind(g));
    for(const n of g.nodes){
      if(n.type.endsWith('.seed'))n.local.value=recipe.seeds[n.id]??n.local.value;
      if(n.local.seed!=null)n.local.seed=recipe.seeds[n.id]??n.local.seed;
    }
    runner=g;
    task.add(new Option(g.name+' · History','saved:'+g.id,true,true));
    $('composer-dock').classList.add('pipe-active');
    form.hidden=false;
    const values=clone(recipe.values);
    for(const n of g.nodes)if(n.type==='input.seed')values[n.id]=recipe.seeds[n.id];
    runForm(form,g,values);
    const actions=row(form);
    button(actions,'Open as draft',async()=>{
      catalog=await api('api/postprocess/catalog');
      edit({...g,id:uid(),name:g.name+' (copy)'},false,null,origId);
    });
    if (record(origId)) button(actions,'Edit original',async()=>{
      catalog=await api('api/postprocess/catalog');
      edit(clone(record(origId).draft),true);
    });
    showPanel('queue',{persist:false});
  }
  function progress(){
    if(!dialog.open||currentView!=='edit')return;
    const job=state.jobs.find(j=>j.id===runId);
    const footer=$('pipe-progress');
    if(!footer)return;
    footer.replaceChildren();
    if(!job||!submittedConfig||submittedConfig!==runConfig(graph)){
      for(const area of canvas.querySelectorAll('.pipe-state:not(:empty)'))area.replaceChildren();
      if(job&&submittedConfig)footer.textContent='Settings changed since this run. Run draft to test changes.';
      return;
    }
    el('span',footer,job.error||job.task_name+' · '+job.status_text+' · '+job.progress+'%');
    if(job.retryable)button(footer,'Retry from failed step',()=>command({action:'retry',job:job.id}));
    if(['queued','running'].includes(job.status))
      button(footer,'Cancel',()=>api('api/jobs/'+job.id+'/cancel',{method:'POST'}));
    const byCard=new Map();
    for(const [id,step] of Object.entries(job.pipeline_steps||{})){
      const owner=node(id)?id:job.pipeline_groups?.[id];
      if(!owner)continue;
      if(!byCard.has(owner))byCard.set(owner,[]);
      byCard.get(owner).push({id,...step});
    }
    function showStep(area,step){
      const duration=step.seconds==null?'':' · '+step.seconds+' s';
      el('span',area,step.state+duration);
      if(step.text)el('p',area,step.text,'pipe-text-preview');
      const url=step.path?mediaUrl(step.path):step.state==='Running'&&(job.preview?.video||job.preview?.image);
      if(url){
        const video=step.path?/\.(mp4|mov|webm|avi|mkv)$/i.test(step.path):url.startsWith('data:video');
        const view=el(video?'video':'img',area);
        view.src=url;
        if(video){view.muted=true;view.loop=true;view.autoplay=true;view.controls=true;}
      }
    }
    for(const card of canvas.querySelectorAll('.pipe-card')){
      const id=card.dataset.id,steps=byCard.get(id);
      const area=card.querySelector('.pipe-state');
      const opened=area.querySelector('details')?.open;
      if(steps&&!steps.some(s=>s.state==='Running')&&area.childElementCount&&area.dataset.rendered===JSON.stringify(steps))continue;
      area.dataset.rendered=JSON.stringify(steps||[]);
      area.replaceChildren();
      if(!steps)continue;
      if(node(id)?.type!=='pipeline'){showStep(area,steps[0]);continue;}
      const details=el('details',area);
      const seconds=steps.reduce((sum,s)=>sum+(s.seconds||0),0);
      el('summary',details,steps.at(-1).state+' · '+steps.length+' steps · '+seconds.toFixed(2)+' s');
      details.open=!!opened;
      details.ontoggle=()=>lines();
      for(const step of steps){
        const entry=el('div',details,null,'pipe-child-step');
        el('b',entry,job.pipeline_labels?.[step.id]||step.id);
        showStep(entry,step);
      }
    }
    lines();
  }
  function jobButtons(card,job){
    button(card,'View pipeline',async()=>{
      catalog=await api('api/postprocess/catalog');
      const g=await api('api/pipelines/'+job.id);
      edit({...g,id:uid(),name:g.name+' (copy)'},false,job.id,g.id);
      saved=JSON.stringify(graph);
      message('Run snapshot · Edit original to update it, or Save/Publish to keep a copy');
    });
    if(job.retryable)button(card,'Retry from failed step',()=>command({action:'retry',job:job.id}));
  }
  dialog.addEventListener('keydown',e=>{
    if(currentView!=='edit'||e.target.closest('input,textarea,select'))return;
    if((e.ctrlKey||e.metaKey)&&['z','y'].includes(e.key.toLowerCase())){
      e.preventDefault();e.stopPropagation();
      if(e.shiftKey||e.key==='y')undo(future,history);else undo(history,future);
      return;
    }
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='d'&&selected){
      const n=node(selected);if(!n)return;
      e.preventDefault();e.stopPropagation();
      change(()=>{const copy={...clone(n),id:uid(),x:n.x+35,y:n.y+90};graph.nodes.push(copy);selected=copy.id;});
      return;
    }
    if((e.key==='Delete'||e.key==='Backspace')&&selected){
      const n=node(selected);if(!n)return;
      e.preventDefault();e.stopPropagation();
      change(()=>{
        graph.nodes=graph.nodes.filter(a=>a!==n);
        for(const a of graph.nodes)for(const k in a.links)if(a.links[k]===n.id)delete a.links[k];
        selected=null;
      });
      return;
    }
    if(e.key==='f'||e.key==='F'||e.key==='0'){e.preventDefault();fit();return;}
    if(e.key==='+'||e.key==='='){
      e.preventDefault();const old=zoom;zoom=Math.min(2,zoom*1.25);
      pan=pan.map((v,i)=>v+(v-(i?stage.clientHeight:stage.clientWidth)/2)*(zoom/old-1));transform();return;
    }
    if(e.key==='-'){
      e.preventDefault();const old=zoom;zoom=Math.max(.2,zoom*.8);
      pan=pan.map((v,i)=>v+(v-(i?stage.clientHeight:stage.clientWidth)/2)*(zoom/old-1));transform();
    }
  });
  return {options,leave,select,restore,progress,jobButtons,active:()=>!!runner};
}
