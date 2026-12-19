// Studio Pipelines Phase 4A–G. Isolated from native composer; backend owns execution.
import { svgIcon, nodeIconName, typeIconName } from './pipelines-icons.js';
import {
  loadPrefs, savePrefs, rememberRecent, forgetRecent, saveViewport, getViewport,
  isSectionOpen, setSectionOpen, isGroupCollapsed, setGroupCollapsed,
} from './pipelines-prefs.js';
import {
  CARD_WIDTH, STARTERS, snapValue, groupBounds, tidyLayout,
  alignNodes, distributeNodes, remapNodes, diffPipeline, bezierPath,
} from './pipelines-graph.js';
import { closeCanvasPopover, openContextMenu, openQuickAddMenu, renderMinimap } from './pipelines-canvas.js';
import { openMediaViewer, openPublishSummaryDialog, renderStarterChainDiagram, openConflictBanner, openConfirmDialog } from './pipelines-views.js';

const $ = id => document.getElementById(id);
const uid = () => 'n' + crypto.getRandomValues(new Uint32Array(3)).join('_');
const clone = structuredClone;

const names = {
  t2i: 'Text to Image', i2i: 'Image to Image', ai_edit: 'AI Edit', remove_bg: 'Remove Background',
  char_swap: 'Character Swap', style_transfer: 'Style Transfer', ai_upscale: 'AI Upscale', outpaint: 'Outpaint',
  t2v: 'Text to Video', i2v: 'Image to Video', upscale: 'Standard Upscale', interpolate: 'Frame Interpolation',
  soundtrack: 'Add Soundtrack', grab_frame: 'Grab Frame', enhance_prompt: 'Prompt Enhancer',
  pipeline: 'Sub-pipeline', combine: 'Combine Text', 'out.image': 'Image Output', 'out.video': 'Video Output',
};
const MODEL_NODES = ['t2i', 'i2i', 'ai_edit', 'remove_bg', 'char_swap', 'style_transfer', 'ai_upscale', 't2v', 'i2v'];
const types = ['image', 'text', 'size', 'seed', 'choice', 'number', 'toggle'];
const BYPASSABLE = ['upscale', 'interpolate', 'ai_upscale', 'soundtrack', 'outpaint', 'remove_bg', 'enhance_prompt'];
for (const k of types) {
  const name = k[0].toUpperCase() + k.slice(1);
  names['input.' + k] = name + ' Input';
  names['fixed.' + k] = 'Fixed ' + name;
}
const NODE_GROUPS = [
  ['Inputs', ['input.image', 'input.text', 'input.choice', 'input.number', 'input.toggle', 'input.size', 'input.seed']],
  ['Processing', ['t2i', 'i2i', 'ai_edit', 'remove_bg', 'char_swap', 'style_transfer', 'ai_upscale', 'outpaint', 't2v', 'i2v', 'upscale', 'interpolate', 'soundtrack']],
  ['Utilities', ['grab_frame', 'enhance_prompt', 'combine', 'fixed.image', 'fixed.text', 'fixed.choice', 'fixed.number', 'fixed.toggle', 'fixed.size', 'fixed.seed']],
  ['Outputs', ['out.image', 'out.video']],
];
const ALL_NODE_TYPES = NODE_GROUPS.flatMap(([g, keys]) => keys.map(k => ({ type: k, group: g })));
const mediaUrl = path => 'api/file?path=' + encodeURIComponent(path);
const fileKind = g => g?.nodes?.find(n => n.type.startsWith('out.'))?.type.split('.')[1];
const isVideoPath = p => /\.(mp4|mov|webm|avi|mkv)$/i.test(String(p || ''));

function stepChain(g) {
  if (!g?.nodes) return 'Empty';
  const short = {
    t2i: 'Image', i2i: 'Image', ai_edit: 'AI Edit', remove_bg: 'Cutout', char_swap: 'Swap',
    style_transfer: 'Style', ai_upscale: 'AI Upscale', outpaint: 'Outpaint', t2v: 'Video', i2v: 'Video',
    upscale: 'Upscale', interpolate: 'Interpolate', soundtrack: 'Soundtrack', grab_frame: 'Frame',
    enhance_prompt: 'Enhance', pipeline: 'Sub-pipeline', combine: 'Combine',
  };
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
function row(parent, cls = 'pipe-row') { return el('div', parent, null, cls); }
function title(parent, text) { return el('h3', parent, text); }
function button(parent, text, fn, cls = 'small-btn', icon = null) {
  const b = el('button', parent, null, cls);
  b.type = 'button';
  if (icon) b.append(svgIcon(icon, 14));
  if (text != null && text !== '') el('span', b, text);
  b.onclick = async e => {
    e.stopPropagation();
    try { await fn(e); } catch (err) { report(err); }
  };
  return b;
}
function report(err) {
  const msg = $('pipe-message');
  if (msg && $('pipeline-editor').open) {
    msg.textContent = err.message || String(err);
    msg.className = 'pipe-error';
  } else window.alert(err.message || String(err));
}
function field(parent, label, value, change, options = 'text') {
  const wrap = el('label', parent, null, 'pipe-field');
  el('span', wrap, label);
  const select = Array.isArray(options);
  const input = el(select ? 'select' : options === 'textarea' ? 'textarea' : 'input', wrap);
  if (select) for (const item of options) {
    const [v, name] = Array.isArray(item) ? item : [item, item];
    input.add(new Option(name, String(v)));
  }
  if (input.tagName === 'INPUT') input.type = options;
  if (input.type === 'checkbox') input.checked = !!value;
  else input.value = value ?? '';
  input.onchange = () => {
    try { change(input.type === 'checkbox' ? input.checked : input.type === 'number' ? Number(input.value) : input.value); }
    catch (err) { report(err); }
  };
  return input;
}
const defaultSize = { aspect: '16:9', resolution_tier: '720p', image_framing: 'manual' };
function sizeFields(parent, value, set) {
  const data = { ...defaultSize, ...value };
  for (const [key, label, choices] of [
    ['aspect', 'Aspect', ['16:9', '9:16', '1:1', '4:3', '2.39:1']],
    ['resolution_tier', 'Resolution', ['480p', '720p', '1080p']],
    ['image_framing', 'Framing', [['manual', 'Selected size'], ['source', 'Match source'], ['model', 'Model default']]],
  ]) {
    field(parent, label, data[key], v => { data[key] = v; set({ ...data }); }, choices);
  }
}
function reachable(g, target) {
  const seen = new Set();
  function walk(n) {
    if (!n || seen.has(n.id)) return;
    seen.add(n.id);
    for (const id of Object.values(n.links || {})) walk(g.nodes.find(v => v.id === id));
  }
  walk(g.nodes.find(n => target ? n.id === target : n.type.startsWith('out.')));
  return g.nodes.filter(n => seen.has(n.id));
}

function collapsible(parent, key, heading, defaultOpen = true) {
  const det = el('details', parent, null, 'pipe-details');
  det.open = isSectionOpen(key, defaultOpen);
  el('summary', det, heading);
  det.ontoggle = () => setSectionOpen(key, det.open);
  const body = el('div', det, null, 'pipe-details-body');
  return { det, body };
}

export function setupPipelines({ state, api, toast, setMode, renderProcessorFields, showPanel, favorites, isFastModel }) {
  const dialog = $('pipeline-editor'), form = $('pipeline-form'), task = $('task');
  let records = [], catalog = {}, graph, selected = null, selectedSet = new Set();
  let history = [], future = [], saved = '', savedLocal = '', draftRev = null, connected = '', runner;
  let stage, canvas, wiresSvg, inspector, inspBody, minimapHost, drawerBody, alignBar;
  let zoom = 1, pan = [40, 60], runId, activeValues = {}, currentView = 'library';
  let editorTab = 'graph'; // 'graph' | 'form' | 'run'
  let originId = null, snapshotMode = false, clipboard = [];
  let hoveredNodeId = null, selectedStepId = null, autosaveTimer = null, autosaveState = 'saved', libSearch = '';
  let vpSaveTimer = null, inspScrollTop = 0, lastInspNodeId = null;
  let editSessionId = 0, savedExists = false, saveChain = Promise.resolve();
  let compactDrawer = null; // null | 'lib' | 'insp'
  let reconnecting = null; // { origNode, origPort, srcId, cleanup }
  const compactQuery = window.matchMedia('(max-width: 860px)');
  const isCompactViewport = () => compactQuery.matches;
  compactQuery.addEventListener?.('change', () => {
    if (currentView !== 'edit' || !dialog.open) return;
    compactDrawer = null;
    applyLayoutPrefs();
    requestAnimationFrame(() => { lines(); updateMinimap(); });
  });
  const drafts = new Map();
  const prefs = loadPrefs();

  async function command(data) {
    const res = await fetch('api/pipelines', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    });
    const text = await res.text();
    let payload = {};
    try { payload = text ? JSON.parse(text) : {}; } catch { payload = { detail: text }; }
    if (res.status === 409 && payload.conflict) {
      const e = new Error(payload.detail || 'Draft conflict');
      e.conflict = true;
      e.payload = payload;
      throw e;
    }
    if (!res.ok) throw new Error(payload.detail || `Request failed (${res.status})`);
    return payload;
  }

  const node = id => graph?.nodes?.find(n => n.id === id);
  const record = id => records.find(r => r.id === id);
  const jobFor = id => state.jobs.find(j => j.pipeline_id === id);
  const runConfig = g => JSON.stringify((g?.nodes || []).map(({ id, type, links, local, refs }) => ({ id, type, links, local, refs })));
  let submittedConfig;
  const err = e => toast(e.message, 'error');

  function options(mode) {
    const previous = task.value;
    task.querySelector('optgroup[data-pipelines]')?.remove();
    const group = el('optgroup');
    group.label = 'My Pipelines';
    group.dataset.pipelines = 'true';
    for (const r of records) if (r.enabled && fileKind(r.published) === mode)
      group.append(new Option(r.published.name, 'pipe:' + r.id));
    if (group.children.length) task.append(group);
    if ([...task.options].some(o => o.value === previous)) task.value = previous;
    else if (runner) leave();
  }

  function needsDownload(g, target, seen = new Set()) {
    if (!g || seen.has(g.id)) return false;
    seen.add(g.id);
    return reachable(g, target).some(n => {
      if (n.type === 'pipeline') {
        const child = record(n.local?.pipeline_id)?.published;
        return child && needsDownload(child, null, seen);
      }
      const m = modelOf(n);
      if (m && ['missing', 'partial'].includes(m.availability?.status)) return true;
      if (n.local?.preset_id) return true;
      if (n.type === 'interpolate') return !catalog.video || temporalProcessors().some(p => p.id === n.local?.process_id && p.download_needed !== false);
      return n.type === 'upscale' && (!catalog.image || ['image', 'video'].some(k => processors(k).some(p => p.id === n.local?.process_id && p.download_needed !== false)));
    });
  }

  async function refresh() {
    records = await api('api/pipelines');
    options(state.mode);
    if (runner && task.value.startsWith('pipe:') && runner !== record(runner.id)?.published) {
      select(runner.id);
    }
  }
  refresh().catch(err);

  function compatible(t) {
    if (t === 'soundtrack') return state.models.filter(m => m.capabilities?.soundtrack);
    if (t === 'outpaint') return state.models.filter(m => m.capabilities?.image_outpaint || m.capabilities?.video_outpaint);
    const remembered = state.lastModelByMode[{
      t2i: 'Text to image', i2i: 'Image to image', ai_edit: 'AI Edit',
      remove_bg: 'Remove Background', char_swap: 'Character Swap', style_transfer: 'Style Transfer',
      ai_upscale: 'AI Upscale', t2v: 'Text to video', i2v: 'Animate an image',
    }[t]];
    const cap = {
      i2i: 'image_edit', ai_edit: 'ai_edit', remove_bg: 'matting', char_swap: 'character_swap',
      style_transfer: 'style_transfer', ai_upscale: 'ai_upscale', i2v: 'start_frame',
    }[t] || 'text';
    const score = m => 16 * (m.model_type === remembered) + 8 * (m.availability?.status === 'available') +
      4 * isFastModel(m) + 2 * favorites.has(m.model_type) + Number(m.availability?.status === 'partial');
    return state.models.filter(m => {
      const c = m.capabilities || {};
      const blocked = ['matting', 'layers', 'character_swap', 'required_file'].some(k => k !== cap && c[k]);
      return m.media_type === (t.endsWith('v') ? 'video' : 'image') && !blocked && c[cap];
    }).sort((a, b) => score(b) - score(a));
  }
  function processors(kind) {
    return (catalog[kind] || []).filter(p => p.type === 'spatial_upsampling' && p.status !== 'disabled' && p.category !== 'refiner');
  }
  function temporalProcessors() {
    return (catalog.video || []).filter(p => p.type === 'temporal_upsampling' && p.status !== 'disabled');
  }
  function make(type, x, y, label) {
    const local = {};
    if (MODEL_NODES.includes(type)) {
      const m = compatible(type).find(m => m.availability?.status === 'available');
      Object.assign(local, { model_type: m?.model_type || '', seed: -1, quality: 'balanced', prompt: '' });
      if (['ai_edit', 'char_swap', 'style_transfer'].includes(type)) local.edit_size = 'source';
      else if (type === 'ai_upscale') Object.assign(local, { upscale_detail: 'balanced', upscale_scale: 2 });
      else if (type !== 'remove_bg') local.size = { ...defaultSize };
      if (type.endsWith('v')) local.duration_s = 5;
      if (type === 'i2i') local.image_edit_mode = m?.image_edit_modes?.[0]?.value || '';
    }
    if (type === 'grab_frame') Object.assign(local, { position: 'last', percent: 50 });
    if (type === 'enhance_prompt') Object.assign(local, { mode: 'image', prompt: '', instruction: '', model_type: '' });
    if (type === 'soundtrack') {
      const m = compatible('soundtrack').find(m => m.availability?.status === 'available') || compatible('soundtrack')[0];
      Object.assign(local, { model_type: m?.model_type || '', prompt: '', negative_prompt: '', seed: -1, soundtrack_mode: 'replace', soundtrack_volume: 35 });
    }
    if (type === 'outpaint') {
      const m = compatible('outpaint').find(m => m.availability?.status === 'available') || compatible('outpaint')[0];
      Object.assign(local, { model_type: m?.model_type || '', prompt: '', negative_prompt: '', seed: -1, video_outpaint_mode: 'ratio', video_outpaint_ratio: '16:9', video_outpaint_margins: '0 0 50 50' });
    }
    if (type === 'combine') Object.assign(local, { parts: ['', ''], separator: ' ' });
    if (type.endsWith('.choice')) Object.assign(local, { choices: ['Option 1', 'Option 2'], value: 'Option 1' });
    if (type.endsWith('.number')) Object.assign(local, { min: 0, max: 10, step: 0.5, value: 5 });
    if (type.endsWith('.toggle')) local.value = true;
    if (type.endsWith('.seed')) local.value = -1;
    if (type.endsWith('.size')) local.value = { ...defaultSize };
    return {
      id: uid(), type, label: label || names[type],
      x: snapValue(x, prefs.snapToGrid), y: snapValue(y, prefs.snapToGrid),
      local, links: {}, required: type.startsWith('input.'),
    };
  }
  function setProcessor(n, p) {
    n.local.process_id = p?.id || '';
    n.local.parameters = {};
    for (const param of p?.parameters || []) {
      const v = param.default ?? (param.name === 'multiplier' && param.enum?.includes(2) ? 2 : param.enum?.[0]);
      if (v != null) n.local.parameters[param.name] = v;
    }
  }

  function starter(which, label) {
    const g = { id: uid(), name: label, description: '', nodes: [] };
    if (!which) return edit(g);
    if (which === 4 || which === 7) {
      const src = make('input.image', 0, 0, 'Source image');
      const prompt = make('input.text', 0, 220, 'Edit instruction');
      const ed = make('ai_edit', 288, 0);
      ed.links = { image_guide: src.id, prompt: prompt.id };
      g.nodes.push(src, prompt, ed);
      if (which === 4) {
        const up = make('upscale', 576, 0), out = make('out.image', 864, 0);
        up.links.media = ed.id;
        setProcessor(up, processors('image')[0]);
        out.links.media = up.id;
        g.nodes.push(up, out);
      } else {
        const out = make('out.image', 576, 0);
        out.links.media = ed.id;
        g.nodes.push(out);
      }
      return edit(g);
    }
    if (which === 5) {
      const src = make('input.image', 0, 0, 'Portrait');
      const restore = make('i2i', 288, 0, 'Restore portrait');
      restore.local.prompt = 'Enhance facial detail, natural lighting and skin texture. Preserve identity.';
      restore.links.image_guide = src.id;
      const up = make('ai_upscale', 576, 0, 'AI Upscale');
      up.links.image_guide = restore.id;
      const out = make('out.image', 864, 0);
      out.links.media = up.id;
      g.nodes.push(src, restore, up, out);
      return edit(g);
    }
    if (which === 6) {
      const idea = make('input.text', 0, 0, 'Scene idea');
      const enh = make('enhance_prompt', 272, 0, 'Enhance prompt');
      enh.local.mode = 'video';
      enh.links.prompt = idea.id;
      const img = make('t2i', 544, 0, 'Key frame');
      img.links.prompt = enh.id;
      const vid = make('i2v', 816, 0, 'Animate shot');
      vid.links = { image_start: img.id, prompt: enh.id };
      const interp = make('interpolate', 1088, 0, 'Smooth motion');
      interp.links.media = vid.id;
      setProcessor(interp, temporalProcessors()[0]);
      const out = make('out.video', 1360, 0);
      out.links.media = interp.id;
      g.nodes.push(idea, enh, img, vid, interp, out);
      return edit(g);
    }
    if (which === 8) {
      const src = make('input.image', 0, 0, 'Photo');
      const cut = make('remove_bg', 288, 0, 'Remove Background');
      cut.links.image_guide = src.id;
      const out = make('out.image', 576, 0);
      out.links.media = cut.id;
      g.nodes.push(src, cut, out);
      return edit(g);
    }
    const portrait = which === 2, video = which !== 3;
    const a = make(portrait ? 'input.image' : 'input.text', 0, 0, portrait ? 'Portrait' : 'Scene description');
    const b = make(portrait ? 'i2i' : 't2i', 288, 0);
    b.links[portrait ? 'image_guide' : 'prompt'] = a.id;
    if (portrait) b.local.prompt = 'Preserve the face, pose and colours. Restore fine detail.';
    g.nodes.push(a, b);
    let last = b;
    if (video) {
      const motion = make('input.text', 288, 288, 'Motion description'), anim = make('i2v', 576, 0);
      anim.links = { image_start: b.id, prompt: motion.id };
      g.nodes.push(motion, anim);
      last = anim;
    } else {
      const size = make('input.size', 0, 224, 'Output size');
      b.links.size = size.id;
      g.nodes.push(size);
    }
    const up = make('upscale', last.x + 288, 0), out = make(video ? 'out.video' : 'out.image', last.x + 576, 0);
    up.links.media = last.id;
    setProcessor(up, processors(video ? 'video' : 'image')[0]);
    out.links.media = up.id;
    g.nodes.push(up, out);
    edit(g);
  }

  function dirty() {
    if (currentView !== 'edit') return false;
    const cur = JSON.stringify(graph);
    return cur !== saved && (!savedLocal || cur !== savedLocal);
  }
  function close() {
    clearTimeout(autosaveTimer);
    closeCanvasPopover();
    if (!dirty() || confirm('Discard unsaved changes?')) {
      if (reconnecting) { reconnecting.cleanup(); reconnecting = null; }
      editSessionId++;
      compactDrawer = null;
      dialog.close();
    }
  }
  dialog.oncancel = e => {
    e.preventDefault();
    if (dialog.querySelector('.pipe-viewer-backdrop')) { dialog.querySelector('.pipe-viewer-backdrop').remove(); return; }
    if (dialog.querySelector('.pipe-modal-backdrop')) { dialog.querySelector('.pipe-modal-backdrop').remove(); return; }
    if (dialog.querySelector('.pipe-popover')) { closeCanvasPopover(); return; }
    if (reconnecting) { reconnecting.cleanup(); reconnecting = null; connected = ''; draw(); message('Reconnection cancelled'); return; }
    if (currentView === 'edit' && isCompactViewport() && compactDrawer) { compactDrawer = null; applyLayoutPrefs(); lines(); return; }
    if (currentView === 'edit' && connected) { connected = ''; draw(); message('Connection cancelled'); return; }
    if (currentView === 'edit' && (selected || selectedSet.size)) { selected = null; selectedSet.clear(); draw(); inspect(); return; }
    close();
  };
  $('pipelines').onclick = () => library().catch(err);

  function isRunningPipeline(id) {
    return state.jobs.some(j => j.pipeline_id === id && ['queued', 'running'].includes(j.status));
  }

  function findDependents(pid) {
    const found = [];
    for (const parent of records) {
      if (parent.id === pid) continue;
      const branches = [];
      for (const branch of ['draft', 'published']) {
        if ((parent[branch]?.nodes || []).some(n => n.type === 'pipeline' && n.local?.pipeline_id === pid)) {
          branches.push(branch);
        }
      }
      if (branches.length) {
        found.push({ id: parent.id, name: parent.draft?.name || parent.published?.name || parent.id, branches });
      }
    }
    return found;
  }

  function finishDeleteCleanup(id) {
    forgetRecent(id);
    if (graph?.id === id) {
      clearTimeout(autosaveTimer);
      editSessionId++;
      savedExists = false;
      draftRev = null;
    }
  }

  function requestDeleteDraft(r, serverDeps = null) {
    if (isRunningPipeline(r.id)) {
      toast('Wait for the current run to finish before deleting this draft.', 'error');
      return;
    }
    const deps = serverDeps ?? findDependents(r.id);
    const warningItems = deps.map(d => `${d.name} (${d.branches.join(' & ')})`);
    openConfirmDialog(dialog, {
      title: `Delete draft "${r.draft.name}"?`,
      message: `This removes the unpublished draft "${r.draft.name}" from My Drafts.`,
      warningTitle: 'Warning: other pipelines reference this draft:',
      warningItems,
      note: deps.length
        ? 'Deleting it may break the dependent pipelines listed above. Generated media and History items are preserved.'
        : 'Generated media and History items are preserved.',
      confirmLabel: 'Delete draft',
      cancelLabel: 'Cancel',
      danger: true,
      onConfirm: async () => {
        try {
          await command({
            id: r.id,
            action: 'delete_draft',
            expected_draft_rev: r.draft_rev || null,
            confirm_dependents: deps.length > 0,
            confirmed_dependent_ids: deps.map(d => d.id),
          });
        } catch (e) {
          if (e.conflict && e.payload?.has_dependents) {
            setTimeout(() => requestDeleteDraft(r, e.payload.dependents || []), 0);
            return;
          }
          if (e.conflict) {
            await library();
            const msgText = e.payload?.published
              ? 'This draft was published elsewhere and was not deleted. Review it in Published pipelines.'
              : e.payload?.deleted
                ? 'This draft was already deleted elsewhere.'
                : 'This draft was updated elsewhere and was not deleted. Review the latest copy first.';
            toast(msgText, 'error');
            return;
          }
          throw e;
        }
        finishDeleteCleanup(r.id);
        await library();
      },
    });
  }

  function requestDiscardDraft(r) {
    if (isRunningPipeline(r.id)) {
      toast('Wait for the current run to finish before discarding draft changes.', 'error');
      return;
    }
    openConfirmDialog(dialog, {
      title: `Discard draft changes for "${r.draft.name}"?`,
      message: 'This restores the draft to the last published revision.',
      note: 'The published revision, enabled state, pipeline ID, and existing dependencies are preserved.',
      confirmLabel: 'Discard draft changes',
      cancelLabel: 'Cancel',
      danger: true,
      onConfirm: async () => {
        await command({
          id: r.id,
          action: 'discard_draft',
          expected_draft_rev: r.draft_rev || null,
          expected_exists: true,
        });
        await library();
      },
    });
  }

  function requestDeletePipeline(r, serverDeps = null) {
    if (isRunningPipeline(r.id)) {
      toast('Wait for the current run to finish before deleting this pipeline.', 'error');
      return;
    }
    const deps = serverDeps ?? findDependents(r.id);
    const warningItems = deps.map(d => `${d.name} (${d.branches.join(' & ')})`);
    openConfirmDialog(dialog, {
      title: `Delete pipeline "${r.draft.name}"?`,
      message: r.published
        ? `This removes "${r.draft.name}" (both its published version and draft) from Studio.`
        : `This removes the draft "${r.draft.name}" from My Drafts.`,
      warningTitle: 'Warning: other pipelines reference this pipeline:',
      warningItems,
      note: deps.length
        ? 'Deleting it may break the dependent pipelines listed above. Generated media and History items are preserved.'
        : 'Generated media and History items are preserved.',
      confirmLabel: r.published ? 'Delete pipeline' : 'Delete draft',
      cancelLabel: 'Cancel',
      danger: true,
      onConfirm: async () => {
        try {
          await command({
            id: r.id,
            action: 'delete',
            expected_draft_rev: r.draft_rev || null,
            expected_revision: r.revision || null,
            confirm_dependents: deps.length > 0,
            confirmed_dependent_ids: deps.map(d => d.id),
          });
        } catch (e) {
          if (e.conflict && e.payload?.has_dependents) {
            setTimeout(() => requestDeletePipeline(r, e.payload.dependents || []), 0);
            return;
          }
          if (e.conflict) {
            await library();
            const msgText = e.payload?.deleted
              ? 'This pipeline was already deleted elsewhere.'
              : 'This pipeline was updated elsewhere and was not deleted. Review the latest copy first.';
            toast(msgText, 'error');
            return;
          }
          throw e;
        }
        finishDeleteCleanup(r.id);
        await library();
      },
    });
  }

  // === 4F: Visual Library ===
  async function library() {
    clearTimeout(autosaveTimer);
    closeCanvasPopover();
    if (dialog.open && dirty() && !confirm('Discard unsaved changes?')) return;
    if (reconnecting) { reconnecting.cleanup(); reconnecting = null; }
    editSessionId++;
    savedExists = false;
    savedLocal = '';
    compactDrawer = null;
    await refresh();
    if (!dialog.open) dialog.showModal();
    dialog.classList.toggle('is-fullscreen', !!prefs.fullscreen);
    currentView = 'library';
    dialog.replaceChildren();

    const top = el('div', dialog, null, 'pipe-home-bar');
    const h = el('h3', top);
    h.append(svgIcon('pipeline', 18), document.createTextNode('Studio Pipelines'));
    const actions = el('div', top, null, 'pipe-home-actions');

    const impLabel = el('label', actions, null, 'pipe-icon-btn');
    impLabel.append(svgIcon('upload', 14), el('span', null, 'Import JSON'));
    const impInput = el('input', impLabel);
    impInput.type = 'file'; impInput.accept = 'application/json,.json'; impInput.hidden = true;
    impInput.onchange = async () => {
      const file = impInput.files[0]; if (!file) return;
      try {
        const envelope = JSON.parse(await file.text());
        const res = await command({ action: 'import', envelope });
        catalog = await api('api/postprocess/catalog');
        await refresh();
        edit(res.graph, true);
        if (res.children) toast('Imported ' + res.children + ' child drafts. Publish children before the parent.');
        if (res.missing_models?.length) showImportBanner(res.missing_models, res.remapped_suggestions || {});
        else message('Imported draft' + (res.stripped_paths ? ' · cleared ' + res.stripped_paths + ' local path(s)' : ''));
      } catch (e) { report(e); }
      finally { impInput.value = ''; }
    };
    button(actions, 'Back to Studio', close, 'pipe-icon-btn', 'close');

    const body = el('div', dialog, null, 'pipe-home');

    // Recent strip
    const recents = (prefs.recent || []).map(id => record(id)).filter(Boolean).slice(0, 4);
    if (recents.length) {
      title(body, 'Recent');
      const recRow = el('div', body, null, 'pipe-filter-row');
      for (const r of recents) {
        button(recRow, r.draft.name, async () => {
          catalog = await api('api/postprocess/catalog');
          edit(clone(r.draft), true, null, null, r.draft_rev);
        }, 'pipe-filter-chip', fileKind(r.published || r.draft) === 'video' ? 'video' : 'image');
      }
    }

    // Shared library toolbar (search, sort, grid/list view)
    const tb = el('div', body, null, 'pipe-lib-toolbar');
    const search = el('input', tb, null, 'pipe-lib-search');
    search.type = 'search';
    search.placeholder = 'Search templates, drafts & pipelines…';
    search.value = libSearch;
    search.setAttribute('aria-label', 'Search pipelines');

    const sortSel = el('select', tb, null, 'pipe-lib-sort');
    sortSel.setAttribute('aria-label', 'Sort pipelines');
    for (const [v, l] of [['updated', 'Sort: Recent'], ['name', 'Sort: Name'], ['status', 'Sort: Status']])
      sortSel.add(new Option(l, v));
    sortSel.value = prefs.libSort;

    const viewGrid = button(tb, '', () => { savePrefs({ libView: 'grid' }); renderAll(); viewGrid.classList.add('is-active'); viewList.classList.remove('is-active'); }, 'pipe-icon-btn pipe-icon-only' + (prefs.libView === 'grid' ? ' is-active' : ''), 'cards');
    viewGrid.title = 'Grid view'; viewGrid.setAttribute('aria-label', 'Grid view');
    const viewList = button(tb, '', () => { savePrefs({ libView: 'list' }); renderAll(); viewList.classList.add('is-active'); viewGrid.classList.remove('is-active'); }, 'pipe-icon-btn pipe-icon-only' + (prefs.libView === 'list' ? ' is-active' : ''), 'list');
    viewList.title = 'List view'; viewList.setAttribute('aria-label', 'List view');

    // === Section 1: Drafts & Studio Templates ===
    title(body, 'Templates & Drafts');
    const draftFilterRow = el('div', body, null, 'pipe-filter-row pipe-draft-filters');
    const draftFilterChips = new Map();
    for (const [fid, flabel] of [['all', 'All'], ['templates', 'Studio Templates'], ['mine', 'My Drafts']]) {
      const chip = button(draftFilterRow, flabel, () => {
        savePrefs({ draftSourceFilter: fid });
        draftFilterChips.forEach((b, k) => b.classList.toggle('is-active', k === fid));
        renderDraftsAndTemplates();
      }, 'pipe-filter-chip' + ((prefs.draftSourceFilter || 'all') === fid ? ' is-active' : ''));
      chip.dataset.draftFilter = fid;
      draftFilterChips.set(fid, chip);
    }
    const draftsWrap = el('div', body, null, 'pipe-lib-cards pipe-drafts-wrap');

    // === Section 2: Published Pipelines ===
    title(body, 'Published pipelines');
    const pubFilterRow = el('div', body, null, 'pipe-filter-row');
    const pubFilters = [
      ['all', 'All'], ['enabled', 'Enabled'], ['disabled', 'Disabled'],
      ['dirty', 'Unpublished changes'], ['favorites', 'Favorites'], ['image', 'Image'], ['video', 'Video'],
    ];
    for (const [fid, flabel] of pubFilters) {
      const active = prefs.libFilter === fid || (fid === 'all' && prefs.libFilter === 'draft');
      const chip = button(pubFilterRow, flabel, () => {
        savePrefs({ libFilter: fid });
        pubFilterRow.querySelectorAll('.pipe-filter-chip').forEach(c => c.classList.toggle('is-active', c === chip));
        renderPublished();
      }, 'pipe-filter-chip' + (active ? ' is-active' : ''));
      chip.dataset.pubFilter = fid;
    }
    const pubWrap = el('div', body, null, 'pipe-lib-cards pipe-published-wrap');

    function buildRecordCard(r, container, { isDraftCard = false } = {}) {
      const line = el('article', container, null, 'pipe-lib-row');
      line.dataset.pipelineId = r.id;
      const thumbWrap = el('div', line, null, 'pipe-lib-thumb-wrap');
      const recent = state.jobs.find(j => j.pipeline_id === r.id && j.status === 'done' && j.outputs?.length);
      const cover = r.draft.cover || recent?.outputs[0];
      if (cover) {
        const thumb = el(!r.draft.cover && recent?.media_type === 'video' ? 'video' : 'img', thumbWrap, null, 'pipe-cover');
        thumb.muted = true; thumb.preload = 'metadata'; thumb.loading = 'lazy';
        thumb.onerror = () => { thumb.remove(); thumbWrap.append(svgIcon('pipeline', 28, 'pipe-icon pipe-lib-thumb-placeholder')); };
        thumb.src = mediaUrl(cover);
      } else {
        thumbWrap.append(svgIcon(fileKind(r.published || r.draft) === 'video' ? 'video' : 'image', 28, 'pipe-icon pipe-lib-thumb-placeholder'));
      }
      const favBtn = button(thumbWrap, '', async () => {
        await command({ id: r.id, action: 'favorite' });
        await library();
      }, 'pipe-fav-btn' + (r.favorite ? ' is-fav' : ''), r.favorite ? 'starFilled' : 'star');
      favBtn.title = r.favorite ? 'Remove from favorites' : 'Add to favorites';
      favBtn.setAttribute('aria-label', favBtn.title);

      const info = el('div', line, null, 'pipe-lib-info');
      const titleLine = el('div', info, null, 'pipe-lib-title');
      el('strong', titleLine, r.draft.name);
      const outKind = fileKind(r.published || r.draft);
      if (outKind) el('span', titleLine, outKind === 'video' ? 'Video' : 'Image', 'pipe-badge pipe-badge-kind');
      const statusCls = r.enabled ? 'is-enabled' : r.published ? 'is-disabled' : 'is-draft';
      el('span', titleLine, r.enabled ? 'Enabled' : r.published ? 'Disabled' : 'Draft', 'pipe-status-pill ' + statusCls);
      const isDirty = r.published && JSON.stringify(r.draft) !== JSON.stringify(r.published);
      if (isDirty) el('span', titleLine, 'Unpublished changes', 'pipe-status-pill is-dirty');
      el('small', info, stepChain(r.draft), 'pipe-chain');

      const act = el('div', line, null, 'pipe-lib-card-actions');
      if (r.enabled && r.published) {
        button(act, 'Run', async () => {
          const mode = fileKind(r.published);
          if (mode && state.mode !== mode) setMode(mode);
          options(state.mode);
          task.value = 'pipe:' + r.id;
          select(r.id);
          editSessionId++;
          compactDrawer = null;
          dialog.close();
        }, 'small-btn primary-btn', 'play');
      }
      button(act, 'Edit', async () => {
        catalog = await api('api/postprocess/catalog');
        edit(clone(r.draft), true, null, null, r.draft_rev);
      }, 'small-btn', 'edit');

      if (isDraftCard) {
        const running = isRunningPipeline(r.id);
        const delBtn = button(act, '', () => requestDeleteDraft(r), 'pipe-icon-btn pipe-icon-only pipe-delete-btn', 'trash');
        delBtn.disabled = running;
        delBtn.title = running ? 'Wait for the current run to finish' : 'Delete draft';
        delBtn.setAttribute('aria-label', 'Delete draft ' + r.draft.name);
      }

      const more = button(act, '', e => {
        const items = [
          { label: 'Export JSON', icon: 'download', action: () => exportPipeline({ id: r.id }, r.draft.name) },
          {
            label: 'Duplicate', icon: 'copy', action: async () => {
              catalog = await api('api/postprocess/catalog');
              edit({ ...clone(r.draft), id: uid(), name: r.draft.name + ' copy' });
            },
          },
        ];
        if (r.published) {
          items.push({
            label: r.enabled ? 'Disable in Studio' : 'Enable in Studio',
            icon: r.enabled ? 'eye' : 'check',
            action: async () => { await command({ id: r.id, action: 'toggle' }); await library(); },
          });
          if (isDirty) {
            items.push({
              label: 'Discard draft changes',
              icon: 'undo',
              danger: true,
              disabled: isRunningPipeline(r.id),
              action: () => requestDiscardDraft(r),
            });
          }
        }
        items.push('-', {
          label: r.published ? 'Delete pipeline' : 'Delete draft',
          icon: 'trash',
          danger: true,
          disabled: isRunningPipeline(r.id),
          action: () => r.published ? requestDeletePipeline(r) : requestDeleteDraft(r),
        });
        openContextMenu(dialog, e.clientX, e.clientY, items);
      }, 'pipe-icon-btn pipe-icon-only', 'more');
      more.title = 'More actions'; more.setAttribute('aria-label', 'More actions for ' + r.draft.name);
    }

    function renderDraftsAndTemplates() {
      draftsWrap.replaceChildren();
      draftsWrap.classList.toggle('is-list', prefs.libView === 'list');
      const q = libSearch.trim().toLowerCase();
      const myDrafts = records.filter(r => !r.published);
      const matchTemplates = STARTERS.filter(st => !q || `${st.name} ${st.desc} ${(st.chain || []).join(' ')} studio template`.toLowerCase().includes(q));
      const matchDrafts = myDrafts.filter(r => !q || `${r.draft.name} ${r.draft.description || ''} ${stepChain(r.draft)}`.toLowerCase().includes(q));
      if (prefs.libSort === 'name') matchDrafts.sort((a, b) => a.draft.name.localeCompare(b.draft.name));
      else matchDrafts.sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));

      draftFilterChips.get('all').textContent = `All (${matchTemplates.length + matchDrafts.length})`;
      draftFilterChips.get('templates').textContent = `Studio Templates (${matchTemplates.length})`;
      draftFilterChips.get('mine').textContent = `My Drafts (${matchDrafts.length})`;

      const srcFilter = prefs.draftSourceFilter || 'all';
      const showTemplates = srcFilter === 'all' || srcFilter === 'templates';
      const showMine = srcFilter === 'all' || srcFilter === 'mine';
      let rendered = 0;

      if (showTemplates) {
        for (const st of matchTemplates) {
          rendered++;
          const card = el('article', draftsWrap, null, 'pipe-starter pipe-template-card');
          card.dataset.templateId = st.id;
          const head = el('div', card, null, 'pipe-lib-title');
          head.append(svgIcon(st.out === 'video' ? 'video' : st.out === 'image' ? 'image' : 'spark', 15));
          el('strong', head, st.name);
          el('span', head, 'Studio Template', 'pipe-badge pipe-badge-template');
          el('small', card, st.desc);
          renderStarterChainDiagram(card, st.chain);
          const act = el('div', card, null, 'pipe-lib-card-actions pipe-template-actions');
          const useBtn = button(act, 'Use Template', async () => {
            catalog = await api('api/postprocess/catalog');
            starter(st.which || 0, st.which ? st.name : 'Untitled pipeline');
          }, 'small-btn primary-btn', 'plus');
          card.onclick = e => {
            if (e.target.closest('button')) return;
            useBtn.click();
          };
        }
      }

      if (showMine) {
        for (const r of matchDrafts) {
          rendered++;
          buildRecordCard(r, draftsWrap, { isDraftCard: true });
        }
      }

      if (!rendered) {
        const msgText = srcFilter === 'mine'
          ? (q ? 'No drafts match your search.' : 'No drafts yet. Use a Studio Template or Import JSON to create one.')
          : srcFilter === 'templates'
            ? 'No Studio Templates match your search.'
            : 'No templates or drafts match your search.';
        el('p', draftsWrap, msgText, 'pipe-chain pipe-empty-state');
      }
    }

    function renderPublished() {
      pubWrap.replaceChildren();
      pubWrap.classList.toggle('is-list', prefs.libView === 'list');
      const q = libSearch.trim().toLowerCase();
      const pubRecords = records.filter(r => !!r.published);
      let list = pubRecords.filter(r => {
        const outKind = fileKind(r.published || r.draft);
        const isDirty = r.published && JSON.stringify(r.draft) !== JSON.stringify(r.published);
        if (q && !`${r.draft.name} ${r.draft.description || ''} ${stepChain(r.draft)}`.toLowerCase().includes(q)) return false;
        const f = prefs.libFilter === 'draft' ? 'all' : prefs.libFilter;
        if (f === 'enabled') return !!r.enabled;
        if (f === 'disabled') return !r.enabled;
        if (f === 'dirty') return !!isDirty;
        if (f === 'favorites') return !!r.favorite;
        if (f === 'image' || f === 'video') return outKind === f;
        return true;
      });
      if (prefs.libSort === 'name') list.sort((a, b) => a.draft.name.localeCompare(b.draft.name));
      else if (prefs.libSort === 'status') list.sort((a, b) => (b.enabled ? 2 : 1) - (a.enabled ? 2 : 1));
      else list.sort((a, b) => (b.updated_at || 0) - (a.updated_at || 0));

      if (!list.length) {
        el('p', pubWrap, pubRecords.length ? 'No published pipelines match your filter.' : 'Published pipelines appear here and in Studio task menus.', 'pipe-chain pipe-empty-state');
        return;
      }
      for (const r of list) buildRecordCard(r, pubWrap, { isDraftCard: false });
    }

    function renderAll() {
      renderDraftsAndTemplates();
      renderPublished();
    }

    search.oninput = () => { libSearch = search.value; renderAll(); };
    sortSel.onchange = () => { savePrefs({ libSort: sortSel.value }); renderAll(); };
    renderAll();
  }

  async function exportPipeline(payload, name) {
    const env = await command({ action: 'export', ...payload });
    const blob = new Blob([JSON.stringify(env, null, 2)], { type: 'application/json' });
    const a = el('a');
    a.href = URL.createObjectURL(blob);
    a.download = ((name || 'pipeline').replace(/[^a-z0-9_-]+/gi, '-').toLowerCase() || 'pipeline') + '.pipeline.json';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    if (env.stripped_paths) toast('Exported (stripped ' + env.stripped_paths + ' local image path(s)).', 'info');
  }

  function showImportBanner(missing, suggestions) {
    const foot = $('pipe-progress');
    if (!foot) return;
    const banner = el('span', null, 'Missing model(s): ' + missing.join(', '));
    banner.className = 'pipe-error';
    message('Missing model(s): ' + missing.join(', '));
    const fixable = Object.entries(suggestions);
    if (fixable.length) {
      button(foot, 'Use recommended installed models', () => {
        change(() => {
          for (const n of graph.nodes) if (n.local?.model_type && suggestions[n.local.model_type])
            n.local.model_type = suggestions[n.local.model_type];
        });
        message('Remapped missing models to installed alternatives');
      });
    }
    foot.prepend(banner);
  }

  function updateStatusPill() {
    const pill = $('pipe-status-pill');
    if (!pill || !graph) return;
    const r = record(graph.id);
    if (snapshotMode && originId && !r) {
      pill.textContent = 'Run snapshot (copy)';
      pill.className = 'pipe-status-pill is-copy';
    } else if (!r) {
      pill.textContent = 'New draft';
      pill.className = 'pipe-status-pill is-draft';
    } else if (!r.published) {
      pill.textContent = 'Draft';
      pill.className = 'pipe-status-pill is-draft';
    } else if (dirty() || (JSON.stringify(graph) !== JSON.stringify(r.published) && !(savedLocal && JSON.stringify(graph) === savedLocal && saved === JSON.stringify(r.published)))) {
      pill.textContent = 'Unpublished changes';
      pill.className = 'pipe-status-pill is-dirty';
    } else {
      pill.textContent = 'Published';
      pill.className = 'pipe-status-pill is-enabled';
    }
  }

  function updateSaveState(stateKey, text) {
    autosaveState = stateKey;
    const elState = $('pipe-save-state');
    if (!elState) return;
    elState.className = 'pipe-save-state is-' + stateKey;
    elState.textContent = text;
  }

  function scheduleAutosave() {
    if (currentView !== 'edit' || snapshotMode || !graph) return;
    // Only autosave existing saved drafts (never spam new unsaved starters or snapshots)
    if (!savedExists) {
      updateSaveState('unsaved', 'Unsaved');
      return;
    }
    updateSaveState('unsaved', 'Unsaved');
    clearTimeout(autosaveTimer);
    autosaveTimer = setTimeout(() => {
      if (dirty() && !snapshotMode && savedExists) save('save', { silent: true }).catch(() => {});
    }, 1800);
  }

  function snapshot() {
    history.push(clone(graph));
    if (history.length > 60) history.shift();
    future = [];
    message('Unsaved');
    updateStatusPill();
    scheduleAutosave();
  }
  function message(text) {
    const m = $('pipe-message');
    if (m) { m.className = ''; m.textContent = text; }
  }
  function undo(from, to) {
    if (!from.length) return;
    to.push(graph); graph = from.pop();
    if (selected && !node(selected)) selected = null;
    selectedSet = new Set([...selectedSet].filter(id => node(id)));
    connected = '';
    const nameInput = $('pipe-name');
    if (nameInput && nameInput.value !== graph.name) nameInput.value = graph.name;
    message(dirty() ? 'Unsaved' : 'Saved');
    draw(); inspect(); updateStatusPill(); renderIssues(); scheduleAutosave();
  }
  function change(fn, redraw = true) {
    snapshot(); fn(); draw(); if (redraw) inspect(); updateStatusPill(); renderIssues();
  }

  function save(action, opts = {}) {
    clearTimeout(autosaveTimer);
    const callSession = editSessionId;
    const callGraphId = graph?.id;
    const run = async () => {
      if (callSession !== editSessionId || graph?.id !== callGraphId || !graph) return null;
      return performSave(action, opts, callSession, callGraphId);
    };
    const next = saveChain.then(run, run);
    saveChain = next.catch(() => {});
    return next;
  }

  async function performSave(action, { silent = false, forceOverwrite = false } = {}, callSession, callGraphId) {
    if (silent && !dirty()) return null;
    const snapshotGraph = clone(graph);
    const before = JSON.stringify(snapshotGraph);
    if (silent) updateSaveState('saving', 'Saving…');
    try {
      const payload = { action, graph: snapshotGraph };
      if (!forceOverwrite) {
        payload.expected_draft_rev = draftRev || null;
        payload.expected_exists = savedExists;
      }
      const r = await command(payload);
      await refresh();
      if (callSession !== editSessionId || graph?.id !== callGraphId) return r;
      draftRev = r.draft_rev || null;
      savedExists = true;
      if (before === JSON.stringify(graph)) {
        if (!silent) {
          graph = r.draft;
          savedLocal = '';
        } else {
          // Keep local graph intact so focused inputs aren't interrupted; record normalized
          // server graph in `saved` and matching local snapshot in `savedLocal` so keep_images()
          // path normalization leaves the graph clean instead of stuck as dirty.
          savedLocal = before;
        }
        saved = JSON.stringify(r.draft);
        snapshotMode = false; originId = null;
        dialog.querySelector('.pipe-edit-orig')?.remove();
        updateSaveState('saved', 'Saved');
        if (!silent) {
          message(action === 'publish' ? 'Published in ' + fileKind(graph) : 'Saved draft');
          draw(); inspect();
        }
        updateStatusPill();
        rememberRecent(graph.id);
      } else {
        saved = JSON.stringify(r.draft);
        savedLocal = '';
        updateSaveState('unsaved', 'Unsaved');
        if (currentView === 'edit' && !snapshotMode && savedExists) scheduleAutosave();
      }
      return r;
    } catch (e) {
      if (callSession !== editSessionId || graph?.id !== callGraphId) return null;
      if (e.conflict) {
        const deleted = !!e.payload?.deleted;
        updateSaveState('error', deleted ? 'Deleted elsewhere' : 'Conflict');
        openConflictBanner(dialog, {
          deleted,
          onLoadServer: () => {
            if (deleted) { library().catch(err); return; }
            if (e.payload?.server_draft) {
              graph = clone(e.payload.server_draft);
              saved = JSON.stringify(graph);
              savedLocal = '';
              draftRev = e.payload.server_draft_rev || null;
              savedExists = true;
              updateSaveState('saved', 'Loaded server copy');
              draw(); inspect(); updateStatusPill();
            }
          },
          onOverwrite: () => save(action, { forceOverwrite: true }),
          onDismiss: () => {},
        });
        return null;
      }
      updateSaveState('error', 'Save failed');
      if (!silent) throw e;
      return null;
    }
  }

  function requestPublish() {
    const issues = validateDraft(graph);
    const r = record(graph.id);
    const summary = diffPipeline(graph, r?.published, records, state.models);
    openPublishSummaryDialog(dialog, {
      name: graph.name,
      summary,
      issues,
      onConfirm: () => save('publish'),
    });
  }

  function toggleLibPanel(forceOpen) {
    if (isCompactViewport()) {
      const next = forceOpen != null ? forceOpen : compactDrawer !== 'lib';
      compactDrawer = next ? 'lib' : null;
    } else {
      const next = forceOpen != null ? forceOpen : !!prefs.libCollapsed;
      savePrefs({ libCollapsed: !next });
    }
    applyLayoutPrefs();
    requestAnimationFrame(() => lines());
  }

  function toggleInspPanel(forceOpen) {
    if (isCompactViewport()) {
      const next = forceOpen != null ? forceOpen : compactDrawer !== 'insp';
      compactDrawer = next ? 'insp' : null;
    } else {
      const next = forceOpen != null ? forceOpen : !!prefs.inspCollapsed;
      savePrefs({ inspCollapsed: !next });
    }
    applyLayoutPrefs();
    requestAnimationFrame(() => lines());
  }

  function applyLayoutPrefs() {
    const lib = dialog.querySelector('.pipe-library');
    const insp = dialog.querySelector('.pipe-inspect');
    const rL = dialog.querySelector('.pipe-resizer-l');
    const rR = dialog.querySelector('.pipe-resizer-r');
    const reopenLib = dialog.querySelector('.pipe-reopen-lib');
    const reopenInsp = dialog.querySelector('.pipe-reopen-insp');
    const backdrop = dialog.querySelector('.pipe-drawer-backdrop');
    const compact = isCompactViewport();
    const libHidden = compact ? compactDrawer !== 'lib' : !!prefs.libCollapsed;
    const inspHidden = compact ? compactDrawer !== 'insp' : !!prefs.inspCollapsed;
    if (lib) {
      lib.style.setProperty('--pipe-lib-w', prefs.libWidth + 'px');
      lib.classList.toggle('is-collapsed', libHidden);
      lib.classList.toggle('is-drawer-open', compact && compactDrawer === 'lib');
    }
    if (insp) {
      insp.style.setProperty('--pipe-insp-w', prefs.inspWidth + 'px');
      insp.classList.toggle('is-collapsed', inspHidden);
      insp.classList.toggle('is-drawer-open', compact && compactDrawer === 'insp');
    }
    if (rL) rL.classList.toggle('is-hidden', compact || libHidden);
    if (rR) rR.classList.toggle('is-hidden', compact || inspHidden);
    if (reopenLib) reopenLib.hidden = !libHidden;
    if (reopenInsp) reopenInsp.hidden = !inspHidden;
    if (backdrop) backdrop.classList.toggle('is-open', compact && !!compactDrawer);
    if (stage) {
      stage.classList.toggle('density-compact', prefs.density === 'compact');
      stage.classList.toggle('density-expanded', prefs.density === 'expanded');
    }
    if (minimapHost) minimapHost.hidden = !prefs.showMinimap;
    if (drawerBody) {
      drawerBody.hidden = !prefs.drawerOpen;
      drawerBody.style.setProperty('--pipe-drawer-h', prefs.drawerHeight + 'px');
    }
    dialog.classList.toggle('is-fullscreen', !!prefs.fullscreen);
  }

  function wireSidebarResizer(handle, side) {
    handle.onpointerdown = e => {
      e.preventDefault();
      handle.classList.add('is-dragging');
      const startX = e.clientX;
      const startW = side === 'left' ? prefs.libWidth : prefs.inspWidth;
      handle.setPointerCapture(e.pointerId);
      handle.onpointermove = m => {
        const dx = m.clientX - startX;
        const next = side === 'left'
          ? Math.max(160, Math.min(360, startW + dx))
          : Math.max(250, Math.min(540, startW - dx));
        if (side === 'left') prefs.libWidth = next;
        else prefs.inspWidth = next;
        applyLayoutPrefs();
        lines();
      };
      handle.onpointerup = handle.onpointercancel = () => {
        handle.classList.remove('is-dragging');
        handle.onpointermove = handle.onpointerup = handle.onpointercancel = null;
        savePrefs(side === 'left' ? { libWidth: prefs.libWidth } : { inspWidth: prefs.inspWidth });
      };
    };
  }

  function switchEditorTab(tab) {
    editorTab = tab;
    dialog.querySelectorAll('.pipe-view-tab').forEach(b => {
      const on = b.dataset.tab === tab;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-selected', String(on));
    });
    const work = dialog.querySelector('.pipe-work');
    const formView = dialog.querySelector('.pipe-form-view');
    const runView = dialog.querySelector('.pipe-run-view');
    if (work) work.hidden = tab !== 'graph';
    if (formView) formView.hidden = tab !== 'form';
    if (runView) runView.hidden = tab !== 'run';
    if (tab === 'form') renderFormBuilder(formView);
    if (tab === 'run') renderRunView(runView);
    if (tab === 'graph') requestAnimationFrame(() => { lines(); updateMinimap(); });
  }

  // === 4A: Editor Shell ===
  function edit(g, existing = false, jobId = null, origId = null, existingDraftRev = null) {
    if (!dialog.open) dialog.showModal();
    clearTimeout(autosaveTimer);
    closeCanvasPopover();
    editSessionId++;
    const session = editSessionId;
    compactDrawer = null;
    currentView = 'edit'; editorTab = 'graph';
    graph = g; selected = null; selectedSet.clear(); connected = '';
    history = []; future = []; activeValues = {};
    originId = origId || null; snapshotMode = Boolean(jobId && origId);
    saved = existing ? JSON.stringify(g) : '';
    savedLocal = '';
    savedExists = Boolean(existing && record(g.id));
    draftRev = existingDraftRev || record(g.id)?.draft_rev || null;
    runId = jobId || jobFor(g.id)?.id;
    submittedConfig = jobId ? runConfig(g) : null;
    if (existing) rememberRecent(g.id);

    if (runId && !jobId) {
      const requested = runId;
      api('api/pipelines/' + requested).then(snap => {
        if (runId !== requested) return;
        submittedConfig = runConfig(snap);
        progress();
      }).catch(() => {});
    }

    dialog.replaceChildren();
    // Header
    const bar = el('header', dialog, null, 'pipe-bar');
    const left = el('div', bar, null, 'pipe-bar-left');
    const center = el('div', bar, null, 'pipe-bar-center');
    const right = el('div', bar, null, 'pipe-bar-right');

    button(left, 'Library', library, 'pipe-icon-btn', 'back');
    const name = el('input', left, null, 'pipe-name-input');
    name.id = 'pipe-name'; name.type = 'text'; name.value = g.name;
    name.setAttribute('aria-label', 'Pipeline name');
    name.onchange = () => change(() => { graph.name = name.value; }, false);
    const pill = el('span', left, '', 'pipe-status-pill'); pill.id = 'pipe-status-pill';
    const saveState = el('span', left, existing ? 'Saved' : 'New draft', 'pipe-save-state');
    saveState.id = 'pipe-save-state';
    if (originId && record(originId)) {
      const orig = button(left, 'Edit original', () => {
        if (!dirty() || confirm('Discard unsaved changes?')) edit(clone(record(originId).draft), true);
      }, 'pipe-icon-btn pipe-edit-orig');
      orig.title = 'Edit the original pipeline draft';
    }

    // Center view switcher
    const tabs = el('div', center, null, 'pipe-view-tabs');
    tabs.setAttribute('role', 'tablist');
    for (const [tid, tlabel, icon] of [['graph', 'Graph', 'pipeline'], ['form', 'Studio Form', 'form'], ['run', 'Run', 'play']]) {
      const tb = button(tabs, tlabel, () => switchEditorTab(tid), 'pipe-view-tab' + (tid === 'graph' ? ' is-active' : ''), icon);
      tb.dataset.tab = tid; tb.setAttribute('role', 'tab'); tb.setAttribute('aria-selected', String(tid === 'graph'));
    }

    // Right primary actions
    const undoBtn = button(right, '', () => undo(history, future), 'pipe-icon-btn pipe-icon-only', 'undo');
    undoBtn.title = 'Undo (Ctrl+Z)'; undoBtn.setAttribute('aria-label', 'Undo');
    const redoBtn = button(right, '', () => undo(future, history), 'pipe-icon-btn pipe-icon-only', 'redo');
    redoBtn.title = 'Redo (Ctrl+Y)'; redoBtn.setAttribute('aria-label', 'Redo');
    button(right, 'Save draft', () => save('save'), 'pipe-icon-btn', 'save');
    button(right, 'Run draft', () => { switchEditorTab('run'); }, 'pipe-icon-btn', 'play');
    button(right, 'Publish', requestPublish, 'primary-btn');

    const overflow = button(right, '', e => {
      openContextMenu(dialog, e.clientX, e.clientY, [
        { label: 'Export JSON', icon: 'download', action: () => exportPipeline({ graph }, graph.name) },
        {
          label: 'Toggle left sidebar', icon: 'collapseLeft',
          action: () => toggleLibPanel(),
        },
        {
          label: 'Toggle Inspector', icon: 'collapseRight',
          action: () => toggleInspPanel(),
        },
        '-',
        { label: 'Cards: Compact', action: () => { savePrefs({ density: 'compact' }); applyLayoutPrefs(); draw(); } },
        { label: 'Cards: Normal', action: () => { savePrefs({ density: 'normal' }); applyLayoutPrefs(); draw(); } },
        { label: 'Cards: Expanded', action: () => { savePrefs({ density: 'expanded' }); applyLayoutPrefs(); draw(); } },
        '-',
        {
          label: prefs.fullscreen ? 'Exit fullscreen' : 'Fullscreen', icon: 'fullscreen',
          action: () => { savePrefs({ fullscreen: !prefs.fullscreen }); applyLayoutPrefs(); lines(); },
        },
        { label: 'Close editor', icon: 'close', action: close },
      ]);
    }, 'pipe-icon-btn pipe-icon-only', 'more');
    overflow.title = 'More actions'; overflow.setAttribute('aria-label', 'More actions');

    // Workspace
    const work = el('div', dialog, null, 'pipe-work');
    const lib = el('aside', work, null, 'pipe-library');
    const resL = el('div', work, null, 'pipe-resizer pipe-resizer-l');
    stage = el('section', work, null, 'pipe-stage');
    canvas = el('div', stage, null, 'pipe-canvas');
    const reopenLib = button(stage, 'Nodes', () => toggleLibPanel(true), 'pipe-icon-btn pipe-drawer-toggle pipe-reopen-lib', 'plus');
    reopenLib.title = 'Open Nodes library'; reopenLib.setAttribute('aria-label', 'Open Nodes library');
    const reopenInsp = button(stage, 'Inspector', () => toggleInspPanel(true), 'pipe-icon-btn pipe-drawer-toggle pipe-reopen-insp', 'info');
    reopenInsp.title = 'Open Inspector'; reopenInsp.setAttribute('aria-label', 'Open Inspector');
    const drawerBackdrop = el('div', work, null, 'pipe-drawer-backdrop');
    drawerBackdrop.onclick = () => { compactDrawer = null; applyLayoutPrefs(); lines(); };
    const resR = el('div', work, null, 'pipe-resizer pipe-resizer-r');
    inspector = el('aside', work, null, 'pipe-inspect');

    wireSidebarResizer(resL, 'left');
    wireSidebarResizer(resR, 'right');

    // Floating canvas toolbar
    const floatBar = el('div', stage, null, 'pipe-float-bar');
    const mkFloat = (lbl, icon, fn, titleText, active = false) => {
      const b = button(floatBar, lbl, fn, 'pipe-icon-btn' + (lbl ? '' : ' pipe-icon-only') + (active ? ' is-active' : ''), icon);
      b.title = titleText; b.setAttribute('aria-label', titleText);
      return b;
    };
    mkFloat('', 'minus', () => zoomBy(0.8), 'Zoom out');
    const zoomRead = el('span', floatBar, '100%', 'pipe-zoom-readout'); zoomRead.id = 'pipe-zoom-readout';
    mkFloat('', 'plus', () => zoomBy(1.25), 'Zoom in');
    el('span', floatBar, '', 'pipe-float-sep');
    mkFloat('', 'fit', fit, 'Fit to view (F)');
    mkFloat('', 'tidy', tidy, 'Auto-tidy layout');
    const snapBtn = mkFloat('', 'grid', () => {
      savePrefs({ snapToGrid: !prefs.snapToGrid });
      snapBtn.classList.toggle('is-active', prefs.snapToGrid);
    }, 'Snap to grid', prefs.snapToGrid);
    const mmBtn = mkFloat('', 'minimap', () => {
      savePrefs({ showMinimap: !prefs.showMinimap });
      mmBtn.classList.toggle('is-active', prefs.showMinimap);
      applyLayoutPrefs(); updateMinimap();
    }, 'Toggle minimap', prefs.showMinimap);

    // Alignment bar (multi-select)
    alignBar = el('div', stage, null, 'pipe-align-bar');
    alignBar.hidden = true;

    // Minimap
    minimapHost = el('div', stage, null, 'pipe-minimap');
    minimapHost.hidden = !prefs.showMinimap;

    // Secondary views
    const formView = el('div', dialog, null, 'pipe-form-view'); formView.hidden = true;
    const runView = el('div', dialog, null, 'pipe-run-view'); runView.hidden = true;

    // 4E: Expandable Execution Drawer
    const drawer = el('div', dialog, null, 'pipe-drawer');
    const grip = el('div', drawer, null, 'pipe-drawer-grip');
    grip.title = 'Drag to resize run drawer';
    grip.onpointerdown = e => {
      e.preventDefault();
      const startY = e.clientY, startH = prefs.drawerHeight;
      grip.setPointerCapture(e.pointerId);
      grip.onpointermove = m => {
        prefs.drawerHeight = Math.max(120, Math.min(460, startH - (m.clientY - startY)));
        drawerBody.style.setProperty('--pipe-drawer-h', prefs.drawerHeight + 'px');
      };
      grip.onpointerup = grip.onpointercancel = () => {
        grip.onpointermove = grip.onpointerup = grip.onpointercancel = null;
        savePrefs({ drawerHeight: prefs.drawerHeight });
      };
    };
    const foot = el('div', drawer, null, 'pipe-foot');
    const footL = el('div', foot, null, 'pipe-foot-left');
    const msg = el('span', footL, '', ''); msg.id = 'pipe-message'; msg.setAttribute('role', 'status');
    const prog = el('div', footL, null, ''); prog.id = 'pipe-progress';
    const footR = el('div', foot, null, 'pipe-foot-right');
    const issuesEl = el('div', footR, null, ''); issuesEl.id = 'pipe-issues';
    const followBtn = button(footR, 'Follow', () => {
      savePrefs({ followStep: !prefs.followStep });
      followBtn.classList.toggle('is-active', prefs.followStep);
    }, 'pipe-icon-btn' + (prefs.followStep ? ' is-active' : ''), 'eye');
    followBtn.title = 'Follow active step preview';
    const drawerToggle = button(footR, 'Run details', () => {
      savePrefs({ drawerOpen: !prefs.drawerOpen });
      drawerBody.hidden = !prefs.drawerOpen;
      drawerToggle.classList.toggle('is-active', prefs.drawerOpen);
      if (prefs.drawerOpen) progress();
    }, 'pipe-icon-btn' + (prefs.drawerOpen ? ' is-active' : ''), 'chevronUp');

    drawerBody = el('div', drawer, null, 'pipe-drawer-body');
    drawerBody.hidden = !prefs.drawerOpen;

    // Populate Left Library Sidebar
    const libHead = el('div', lib, null, 'pipe-lib-head');
    el('h3', libHead, 'Nodes');
    const closeLibBtn = button(libHead, '', () => toggleLibPanel(false), 'pipe-icon-btn pipe-icon-only', 'collapseLeft');
    closeLibBtn.title = 'Collapse library'; closeLibBtn.setAttribute('aria-label', 'Collapse library');
    const search = el('input', lib); search.placeholder = 'Find a node…'; search.type = 'search';
    search.setAttribute('aria-label', 'Filter nodes');
    for (const [heading, keys] of NODE_GROUPS) {
      const grp = el('details', lib, null, 'pipe-lib-group');
      grp.open = isSectionOpen('lib:' + heading, true);
      grp.ontoggle = () => setSectionOpen('lib:' + heading, grp.open);
      el('summary', grp, heading);
      for (const key of keys) {
        const b = el('button', grp, null, 'pipe-node-chip');
        b.type = 'button';
        b.dataset.cat = key.startsWith('input.') ? 'input' : key.startsWith('fixed.') ? 'fixed' : key.startsWith('out.') ? 'output' : key === 'combine' ? 'utility' : 'process';
        b.append(svgIcon(nodeIconName(key), 14), el('span', null, names[key]));
        b.onclick = () => add(key);
        b.draggable = true;
        b.ondragstart = e => e.dataTransfer.setData('application/x-pipeline-node', key);
      }
    }
    const pubSubs = records.filter(r => r.published && r.id !== g.id);
    if (pubSubs.length) {
      const subGrp = el('details', lib, null, 'pipe-lib-group pipe-lib-subs');
      subGrp.open = true;
      el('summary', subGrp, 'My Pipelines');
      for (const r of pubSubs) {
        const b = el('button', subGrp, null, 'pipe-node-chip');
        b.type = 'button'; b.dataset.cat = 'pipeline';
        b.append(svgIcon('pipeline', 14), el('span', null, r.published.name));
        b.onclick = () => change(() => {
          const k = graph.nodes.length;
          const n = {
            id: uid(), type: 'pipeline', label: r.published.name,
            x: snapValue((k % 4) * 260, prefs.snapToGrid), y: snapValue(Math.floor(k / 4) * 220, prefs.snapToGrid),
            local: { pipeline_id: r.id, child_revision: r.revision }, links: {}, required: false,
          };
          graph.nodes.push(n); selected = n.id; selectedSet = new Set([n.id]);
        });
        b.draggable = true;
        b.ondragstart = e => e.dataTransfer.setData('application/x-pipeline-sub', r.id);
      }
    }
    search.oninput = () => {
      const q = search.value.toLowerCase();
      lib.querySelectorAll('.pipe-lib-group').forEach(grp => {
        let any = false;
        grp.querySelectorAll('button').forEach(b => {
          const hide = !b.textContent.toLowerCase().includes(q);
          b.hidden = hide; if (!hide) any = true;
        });
        grp.hidden = !any;
      });
    };

    // Stage interactions
    stage.ondragover = e => e.preventDefault();
    stage.ondrop = e => {
      e.preventDefault();
      const subId = e.dataTransfer.getData('application/x-pipeline-sub');
      if (subId && record(subId)?.published) {
        const [x, y] = point(e), r = record(subId);
        change(() => {
          const n = {
            id: uid(), type: 'pipeline', label: r.published.name,
            x: snapValue(x, prefs.snapToGrid), y: snapValue(y, prefs.snapToGrid),
            local: { pipeline_id: subId, child_revision: r.revision }, links: {}, required: false,
          };
          graph.nodes.push(n); selected = n.id; selectedSet = new Set([n.id]);
        });
        return;
      }
      const t = e.dataTransfer.getData('application/x-pipeline-node');
      if (Object.hasOwn(names, t)) add(t, ...point(e));
    };
    stage.ondblclick = e => {
      if (e.target.closest('.pipe-card,.pipe-float-bar,.pipe-align-bar,.pipe-minimap,.pipe-popover,.pipe-group-head')) return;
      const [gx, gy] = point(e);
      openQuickAddMenu(stage, e.clientX, e.clientY, {
        heading: 'Add node',
        placeholder: 'Search nodes…',
        items: ALL_NODE_TYPES.map(it => ({ ...it, label: names[it.type], hint: it.group, icon: nodeIconName(it.type) })),
        onPick: it => add(it.type, gx, gy),
      });
    };
    stage.oncontextmenu = e => {
      if (e.target.closest('.pipe-card,.pipe-popover,.pipe-float-bar,.pipe-align-bar,.pipe-minimap')) return;
      e.preventDefault();
      const [gx, gy] = point(e);
      openContextMenu(stage, e.clientX, e.clientY, [
        {
          label: 'Add node…', icon: 'plus',
          action: () => openQuickAddMenu(stage, e.clientX, e.clientY, {
            heading: 'Add node',
            items: ALL_NODE_TYPES.map(it => ({ ...it, label: names[it.type], hint: it.group, icon: nodeIconName(it.type) })),
            onPick: it => add(it.type, gx, gy),
          }),
        },
        { label: 'Paste nodes', icon: 'copy', shortcut: 'Ctrl+V', disabled: !clipboard.length, action: () => pasteSelection(gx, gy) },
        '-',
        { label: 'Fit to view', icon: 'fit', shortcut: 'F', action: fit },
        { label: 'Auto-tidy layout', icon: 'tidy', action: tidy },
      ]);
    };
    stage.onpointerdown = startDrag;
    stage.addEventListener('pointermove', e => {
      if (!connected) return;
      drawLiveWire(point(e));
    });
    stage.onwheel = e => {
      e.preventDefault();
      const p = point(e), old = zoom;
      zoom = Math.max(0.2, Math.min(2, zoom * (e.deltaY < 0 ? 1.12 : 0.89)));
      pan = pan.map((v, i) => v + p[i] * (old - zoom));
      transform();
    };

    applyLayoutPrefs();
    message(existing ? 'Saved' : 'New draft');
    draw();
    const savedVp = existing ? getViewport(g.id) : null;
    if (savedVp) { zoom = savedVp.zoom; pan = savedVp.pan; transform({ persist: false }); }
    else fit({ persist: false });
    inspect(); progress(); updateStatusPill();
    requestAnimationFrame(() => {
      if (session !== editSessionId || currentView !== 'edit' || !stage) return;
      if (!savedVp) fit({ persist: false });
      lines();
      updateMinimap();
    });
  }

  function point(e) {
    const r = stage.getBoundingClientRect();
    return [(e.clientX - r.left - pan[0]) / zoom, (e.clientY - r.top - pan[1]) / zoom];
  }
  function zoomBy(factor) {
    const old = zoom;
    zoom = Math.min(2, Math.max(0.2, zoom * factor));
    pan = pan.map((v, i) => v + (v - (i ? stage.clientHeight : stage.clientWidth) / 2) * (zoom / old - 1));
    transform();
  }
  function add(type, x, y) {
    change(() => {
      const k = graph.nodes.length;
      const n = make(type, x ?? (k % 4) * 260, y ?? Math.floor(k / 4) * 220);
      graph.nodes.push(n); selected = n.id; selectedSet = new Set([n.id]);
    });
    if (isCompactViewport()) { compactDrawer = 'insp'; applyLayoutPrefs(); }
  }
  function transform({ persist = true } = {}) {
    if (!canvas) return;
    canvas.style.transform = `translate(${pan[0]}px,${pan[1]}px) scale(${zoom})`;
    const zr = $('pipe-zoom-readout');
    if (zr) zr.textContent = Math.round(zoom * 100) + '%';
    updateMinimap();
    if (persist && graph?.id && currentView === 'edit') {
      clearTimeout(vpSaveTimer);
      const vpGraphId = graph.id;
      const vpZoom = zoom, vpPan = [...pan];
      vpSaveTimer = setTimeout(() => saveViewport(vpGraphId, vpZoom, vpPan), 350);
    }
  }
  function updateMinimap() {
    if (!minimapHost || minimapHost.hidden || !graph || !stage) return;
    renderMinimap(minimapHost, graph, stage, zoom, pan, selectedSet.size ? selectedSet : new Set(selected ? [selected] : []), (gx, gy) => {
      pan = [stage.clientWidth / 2 - gx * zoom, stage.clientHeight / 2 - gy * zoom];
      transform();
    });
  }
  function fit({ persist = true } = {}) {
    if (!stage || !graph) return;
    const nodes = graph.nodes;
    if (!nodes.length) { zoom = 1; pan = [48, 48]; transform({ persist }); return; }
    const padX = isCompactViewport() ? 24 : 48;
    const padY = isCompactViewport() ? 64 : 60;
    const dims = n => {
      const c = $('pipe-node-' + n.id);
      return { w: c?.offsetWidth || CARD_WIDTH, h: c?.offsetHeight || 220 };
    };
    const minX = Math.min(...nodes.map(n => n.x)), minY = Math.min(...nodes.map(n => n.y));
    const maxX = Math.max(...nodes.map(n => n.x + dims(n).w)), maxY = Math.max(...nodes.map(n => n.y + dims(n).h));
    const availW = Math.max(120, stage.clientWidth - padX * 2);
    const availH = Math.max(120, stage.clientHeight - padY * 2);
    zoom = Math.max(0.15, Math.min(1, availW / Math.max(200, maxX - minX), availH / Math.max(160, maxY - minY)));
    pan = [(stage.clientWidth - (maxX - minX) * zoom) / 2 - minX * zoom,
      (stage.clientHeight - (maxY - minY) * zoom) / 2 - minY * zoom];
    transform({ persist });
  }

  function renderAlignBar() {
    if (!alignBar) return;
    const selNodes = graph.nodes.filter(n => selectedSet.has(n.id));
    if (selNodes.length < 2) { alignBar.hidden = true; return; }
    alignBar.hidden = false;
    alignBar.replaceChildren();
    el('span', alignBar, selNodes.length + ' selected', 'pipe-align-count');
    const sizeFn = id => { const c = $('pipe-node-' + id); return { w: c?.offsetWidth || CARD_WIDTH, h: c?.offsetHeight || 140 }; };
    for (const [m, icon, lbl] of [['left', 'alignLeft', 'Align left'], ['center', 'alignCenter', 'Align center'], ['right', 'alignRight', 'Align right'], ['top', 'alignTop', 'Align top'], ['middle', 'alignMid', 'Align middle'], ['bottom', 'alignBottom', 'Align bottom']]) {
      const b = button(alignBar, '', () => change(() => alignNodes(selNodes, m, sizeFn)), 'pipe-icon-btn pipe-icon-only', icon);
      b.title = lbl; b.setAttribute('aria-label', lbl);
    }
    if (selNodes.length >= 3) {
      el('span', alignBar, '', 'pipe-float-sep');
      button(alignBar, '', () => change(() => distributeNodes(selNodes, 'x')), 'pipe-icon-btn pipe-icon-only', 'distH').title = 'Distribute horizontally';
      button(alignBar, '', () => change(() => distributeNodes(selNodes, 'y')), 'pipe-icon-btn pipe-icon-only', 'distV').title = 'Distribute vertically';
    }
    el('span', alignBar, '', 'pipe-float-sep');
    button(alignBar, 'Group', () => groupSelected(), 'pipe-icon-btn', 'group');
  }

  function groupSelected() {
    const selNodes = graph.nodes.filter(n => selectedSet.has(n.id) || n.id === selected);
    if (!selNodes.length) return;
    const name = prompt('Group name:', selNodes[0].group || 'Group');
    if (!name || !name.trim()) return;
    change(() => selNodes.forEach(n => { n.group = name.trim(); }));
  }
  function copySelection() {
    const ids = selectedSet.size ? selectedSet : new Set(selected ? [selected] : []);
    clipboard = graph.nodes.filter(n => ids.has(n.id)).map(n => clone(n));
    if (clipboard.length) message(`Copied ${clipboard.length} node${clipboard.length === 1 ? '' : 's'}`);
  }
  function pasteSelection(atX, atY) {
    if (!clipboard.length) return;
    const minX = Math.min(...clipboard.map(n => n.x || 0));
    const minY = Math.min(...clipboard.map(n => n.y || 0));
    const dx = atX != null ? atX - minX : 48;
    const dy = atY != null ? atY - minY : 64;
    change(() => {
      const copies = remapNodes(clipboard, uid, dx, dy);
      graph.nodes.push(...copies);
      selectedSet = new Set(copies.map(c => c.id));
      selected = copies[0]?.id || null;
    });
  }

  function startDrag(e) {
    if (e.button !== 0 && e.button !== 1) return;
    if (e.target.closest('button,summary,details,video,.pipe-float-bar,.pipe-align-bar,.pipe-minimap,.pipe-popover')) return;
    closeCanvasPopover();

    // Drag group frame header to move all group members
    const grpHead = e.target.closest('.pipe-group-head');
    if (grpHead) {
      const gName = grpHead.dataset.group;
      const members = graph.nodes.filter(a => a.group === gName).map(a => ({ a, x: a.x, y: a.y, card: $('pipe-node-' + a.id) }));
      let moved = false;
      stage.setPointerCapture(e.pointerId);
      stage.onpointermove = m => {
        const dx = m.clientX - e.clientX, dy = m.clientY - e.clientY;
        if (!moved && Math.hypot(dx, dy) < 3) return;
        if (!moved) snapshot();
        moved = true;
        for (const { a, x, y, card } of members) {
          a.x = snapValue(x + dx / zoom, prefs.snapToGrid);
          a.y = snapValue(y + dy / zoom, prefs.snapToGrid);
          if (card) { card.style.left = a.x + 'px'; card.style.top = a.y + 'px'; }
        }
        renderGroupFrames(); lines(); updateMinimap();
      };
      stage.onpointerup = stage.onpointercancel = () => {
        stage.onpointermove = stage.onpointerup = stage.onpointercancel = null;
        if (moved) scheduleAutosave();
      };
      return;
    }

    const item = e.target.closest('.pipe-card'), n = item && node(item.dataset.id);
    if (n && e.shiftKey) {
      if (selectedSet.has(n.id)) selectedSet.delete(n.id);
      else selectedSet.add(n.id);
      selected = n.id;
      draw(); inspect();
      return;
    }
    // Marquee selection when dragging blank stage with Shift (or left-drag empty area)
    if (!n && e.shiftKey) {
      const r = stage.getBoundingClientRect();
      const sx = e.clientX - r.left, sy = e.clientY - r.top;
      const box = el('div', stage, null, 'pipe-marquee');
      stage.setPointerCapture(e.pointerId);
      stage.onpointermove = m => {
        const cx = m.clientX - r.left, cy = m.clientY - r.top;
        const x = Math.min(sx, cx), y = Math.min(sy, cy), w = Math.abs(cx - sx), h = Math.abs(cy - sy);
        Object.assign(box.style, { left: x + 'px', top: y + 'px', width: w + 'px', height: h + 'px' });
      };
      stage.onpointerup = stage.onpointercancel = m => {
        stage.onpointermove = stage.onpointerup = stage.onpointercancel = null;
        const cx = m.clientX - r.left, cy = m.clientY - r.top;
        const x1 = (Math.min(sx, cx) - pan[0]) / zoom, y1 = (Math.min(sy, cy) - pan[1]) / zoom;
        const x2 = (Math.max(sx, cx) - pan[0]) / zoom, y2 = (Math.max(sy, cy) - pan[1]) / zoom;
        box.remove();
        selectedSet = new Set(graph.nodes.filter(a => a.x + CARD_WIDTH >= x1 && a.x <= x2 && a.y + 120 >= y1 && a.y <= y2).map(a => a.id));
        selected = [...selectedSet][0] || null;
        draw(); inspect();
      };
      return;
    }

    const p = [...pan];
    const moving = n
      ? (selectedSet.has(n.id) && selectedSet.size > 1
        ? graph.nodes.filter(a => selectedSet.has(a.id))
        : graph.nodes.filter(a => a === n || (n.group && a.group === n.group && !e.shiftKey))
      ).map(a => ({ a, x: a.x, y: a.y, card: $('pipe-node-' + a.id) }))
      : [];
    let moved = false;
    if (!n) stage.classList.add('is-panning');
    stage.setPointerCapture(e.pointerId);
    stage.onpointermove = m => {
      const dx = m.clientX - e.clientX, dy = m.clientY - e.clientY;
      if (!moved && Math.hypot(dx, dy) < 3) return;
      if (n && !moved) snapshot();
      moved = true;
      if (n) {
        for (const { a, x, y, card } of moving) {
          a.x = snapValue(x + dx / zoom, prefs.snapToGrid);
          a.y = snapValue(y + dy / zoom, prefs.snapToGrid);
          if (card) { card.style.left = a.x + 'px'; card.style.top = a.y + 'px'; }
        }
        renderGroupFrames(); lines(); updateMinimap();
      } else { pan = [p[0] + dx, p[1] + dy]; transform(); }
    };
    stage.onpointerup = stage.onpointercancel = () => {
      stage.classList.remove('is-panning');
      stage.onpointermove = stage.onpointerup = stage.onpointercancel = null;
      if (n || !moved) {
        selected = n?.id || null;
        if (!n) selectedSet.clear();
        else if (!selectedSet.has(n.id)) selectedSet = new Set([n.id]);
        connected = '';
        if (n && !moved && isCompactViewport()) { compactDrawer = 'insp'; applyLayoutPrefs(); }
        draw(); inspect();
      }
      if (moved && n) scheduleAutosave();
    };
  }

  function kind(n) {
    if (!n) return '';
    if (n.type === 'pipeline') {
      const child = record(n.local?.pipeline_id)?.published || record(n.local?.pipeline_id)?.draft;
      return child ? fileKind(child) || 'media' : 'media';
    }
    if (n.type === 'upscale' || n.type === 'outpaint') return kind(node(n.links.media)) || 'media';
    if (n.type === 'interpolate' || n.type === 'soundtrack') return 'video';
    if (n.type === 'grab_frame') return 'image';
    if (n.type === 'combine' || n.type === 'enhance_prompt') return 'text';
    if (n.type.includes('.')) {
      const sub = n.type.split('.')[1];
      return sub === 'choice' ? 'text' : sub;
    }
    return n.type.endsWith('v') ? 'video' : 'image';
  }
  const modelOf = n => state.models.find(m => m.model_type === n?.local?.model_type);
  function subInputs(n) {
    const child = record(n.local?.pipeline_id)?.published || record(n.local?.pipeline_id)?.draft;
    if (!child) return [];
    return reachable(child).filter(c => c.type.startsWith('input.'));
  }
  function ports(n) {
    const t = n.type;
    if (t === 'pipeline') {
      const out = {};
      for (const inp of subInputs(n)) {
        const raw = inp.type.split('.')[1];
        out['in_' + inp.id] = raw === 'choice' ? 'text' : raw;
      }
      return out;
    }
    if (t.startsWith('out.')) return { media: kind(n) };
    let result = {};
    if (t === 'upscale') result = { media: 'media' };
    else if (t === 'interpolate' || t === 'grab_frame') result = { media: 'video' };
    else if (t === 'enhance_prompt') result = { prompt: 'text' };
    else if (t === 'soundtrack') result = { media: 'video', prompt: 'text', negative_prompt: 'text', seed: 'seed' };
    else if (t === 'outpaint') result = { media: 'media', prompt: 'text', negative_prompt: 'text', seed: 'seed' };
    else if (t === 'remove_bg' || t === 'ai_upscale') result = { image_guide: 'image', seed: 'seed' };
    else if (t === 'char_swap' || t === 'style_transfer') result = { image_guide: 'image', ref0: 'image', prompt: 'text', seed: 'seed' };
    else if (t === 'combine') return Object.fromEntries(n.local.parts.map((_, i) => ['part' + i, 'text']));
    else if (t.includes('.')) return {};
    else {
      const caps = modelOf(n)?.capabilities || {};
      if (t === 'i2i' || t === 'ai_edit') result.image_guide = 'image';
      if (t === 'i2v') { result.image_start = 'image'; if (caps.end_frame) result.image_end = 'image'; }
      if (t === 'ai_edit') for (let i = 0; i < (n.refs || 0); i++) result['ref' + i] = 'image';
      else if (t.startsWith('i') && caps.ref_images) for (let i = 0; i < (n.refs || 0); i++) result['ref' + i] = 'image';
      result.prompt = 'text';
      if (caps.negative) result.negative_prompt = 'text';
      if (t === 't2v' || t === 'i2v') result.duration_s = 'number';
      if (t === 'i2i') result.denoising_strength = 'number';
      if (t !== 'ai_edit') result.size = 'size';
      result.seed = 'seed';
    }
    if (BYPASSABLE.includes(t)) result.enabled = 'toggle';
    return result;
  }
  function portLabel(key, nodeType, ownerNode) {
    if (nodeType === 'pipeline' && key.startsWith('in_') && ownerNode) {
      const cid = key.slice(3);
      const inp = subInputs(ownerNode).find(c => c.id === cid);
      return inp?.label || key;
    }
    if (key === 'ref0' && nodeType === 'char_swap') return 'Character sheet';
    if (key === 'ref0' && nodeType === 'style_transfer') return 'Style reference';
    return ({
      image_guide: 'Source image', image_start: 'Start frame', image_end: 'End frame', negative_prompt: 'Negative prompt',
      media: 'Media', prompt: 'Prompt', size: 'Size', seed: 'Seed', enabled: 'Enabled', duration_s: 'Duration (s)',
      denoising_strength: 'Strength',
    })[key] || key.replace(/^(part|ref)(\d+)$/, (_, t, i) => (t === 'part' ? 'Part ' : 'Reference ') + (+i + 1));
  }
  function valid(src, target, type) {
    if (!src || src === target || src.type.startsWith('out.')) return false;
    const seen = new Set();
    function depends(n) {
      if (seen.has(n.id)) return false;
      seen.add(n.id);
      return n === target || Object.values(n.links).some(id => node(id) && depends(node(id)));
    }
    return !depends(src) && (type === 'media' ? ['image', 'video'].includes(kind(src)) : type === kind(src));
  }
  function connect(n, port, id) {
    if (id && !valid(node(id), n, ports(n)[port])) throw Error('Choose a compatible source without a circular link.');
    change(() => {
      if (id) n.links[port] = id; else delete n.links[port];
      selected = n.id; selectedSet = new Set([n.id]); connected = '';
    });
  }
  function compatibleNextNodes(srcNode) {
    const outKind = kind(srcNode);
    const matches = [];
    for (const { type: t, group } of ALL_NODE_TYPES) {
      if (t.startsWith('input.') || t.startsWith('fixed.')) continue;
      const probe = make(t, 0, 0);
      const pMap = ports(probe);
      const firstMatch = Object.entries(pMap).find(([, ptype]) => ptype === outKind || (ptype === 'media' && ['image', 'video'].includes(outKind)));
      if (firstMatch) matches.push({ type: t, port: firstMatch[0], group, label: names[t], hint: '→ ' + portLabel(firstMatch[0], t, probe), icon: nodeIconName(t) });
    }
    return matches;
  }

  function compatibleSourceNodes(targetType) {
    const matches = [];
    for (const { type: t, group } of ALL_NODE_TYPES) {
      if (t.startsWith('out.')) continue;
      const probe = make(t, 0, 0);
      const outKind = kind(probe);
      if (targetType === 'media' ? ['image', 'video'].includes(outKind) : outKind === targetType) {
        matches.push({ type: t, group, label: names[t], hint: outKind, icon: nodeIconName(t) });
      }
    }
    return matches;
  }
  function tidy() {
    if (!graph.nodes.length) return;
    change(() => tidyLayout(graph, id => $('pipe-node-' + id)?.offsetHeight || 180));
    fit();
  }
  function nodeCat(n) {
    if (n.type.startsWith('input.')) return 'input';
    if (n.type.startsWith('fixed.')) return 'fixed';
    if (n.type.startsWith('out.')) return 'output';
    if (n.type === 'pipeline') return 'pipeline';
    if (n.type === 'combine') return 'utility';
    return 'process';
  }
  function nodeSummary(n) {
    const l = n.local || {};
    if (n.type.startsWith('input.') || n.type.startsWith('fixed.')) {
      const t = n.type.split('.')[1];
      if (t === 'size') return `${l.value?.aspect || '16:9'} · ${l.value?.resolution_tier || '720p'}`;
      if (t === 'image') return l.value ? 'Image set' : (n.type.startsWith('input.') ? (n.required ? 'Required' : 'Optional') : 'No image');
      if (t === 'toggle') return l.value === false ? 'Off' : 'On';
      if (t === 'seed') return Number(l.value ?? -1) === -1 ? 'Random seed' : 'Seed ' + l.value;
      return String(l.value ?? '').slice(0, 60) || (n.required ? 'Required' : 'Optional');
    }
    if (n.type === 'combine') return `${l.parts?.length || 0} parts · sep "${l.separator ?? ' '}"`;
    if (n.type === 'grab_frame') return l.position === 'percent' ? `At ${l.percent ?? 50}%` : `${l.position || 'last'} frame`;
    if (n.type === 'soundtrack') return `${l.soundtrack_mode || 'replace'} · vol ${l.soundtrack_volume ?? 35}`;
    if (n.type === 'outpaint') return l.video_outpaint_mode === 'margins' ? `Margins ${l.video_outpaint_margins || ''}` : `Ratio ${l.video_outpaint_ratio || '16:9'}`;
    const parts = [];
    if (l.quality && MODEL_NODES.includes(n.type)) parts.push(l.quality);
    if (l.duration_s && n.type.endsWith('v')) parts.push(l.duration_s + 's');
    if (!n.links.seed && l.seed != null && Number(l.seed) !== -1) parts.push('seed ' + l.seed);
    if (!n.links.prompt && l.prompt) parts.push('"' + String(l.prompt).slice(0, 36) + (String(l.prompt).length > 36 ? '…' : '') + '"');
    return parts.join(' · ');
  }

  function validateDraft(g) {
    const issues = [];
    const outputs = g.nodes.filter(n => n.type.startsWith('out.'));
    if (!outputs.length) issues.push({ nodeId: null, text: 'Connect one Image Output or Video Output.' });
    else if (outputs.length > 1) issues.push({ nodeId: outputs[1].id, text: 'Keep only one Output node.' });
    const active = outputs.length === 1 ? reachable(g) : g.nodes;
    for (const n of active) {
      const t = n.type, l = n.local || {};
      if (MODEL_NODES.includes(t)) {
        const m = modelOf(n);
        if (!m) issues.push({ nodeId: n.id, text: n.label + ' — choose a model.' });
        else {
          const cap = {
            i2v: 'start_frame', i2i: 'image_edit', ai_edit: 'ai_edit', remove_bg: 'matting',
            char_swap: 'character_swap', style_transfer: 'style_transfer', ai_upscale: 'ai_upscale',
          }[t] || 'text';
          const want = t.endsWith('v') ? 'video' : 'image';
          if (m.media_type !== want || !m.capabilities?.[cap]) issues.push({ nodeId: n.id, text: n.label + ' — incompatible model.' });
        }
        if (t === 'ai_edit') {
          if (!n.links.prompt && !String(l.prompt || '').trim()) issues.push({ nodeId: n.id, text: n.label + ' — describe the change.' });
          for (let i = 0; i < (n.refs || 0); i++) if (!n.links['ref' + i]) issues.push({ nodeId: n.id, text: n.label + ' — connect or remove reference ' + (i + 1) + '.' });
        }
        if (t === 'char_swap') {
          if (!n.links.ref0) issues.push({ nodeId: n.id, text: n.label + ' — connect a character sheet.' });
          if (!n.links.prompt && !String(l.prompt || '').trim()) issues.push({ nodeId: n.id, text: n.label + ' — describe who to replace.' });
        }
        if (t === 'style_transfer' && !n.links.ref0) issues.push({ nodeId: n.id, text: n.label + ' — connect a style reference.' });
        if (['i2i', 'ai_edit', 'i2v', 'remove_bg', 'char_swap', 'style_transfer', 'ai_upscale'].includes(t)) {
          const slot = t === 'i2v' ? 'image_start' : 'image_guide';
          if (!n.links[slot] && !l[slot]) issues.push({ nodeId: n.id, text: n.label + ' — connect a source image.' });
        }
      } else if (t === 'upscale') {
        if (!l.process_id) issues.push({ nodeId: n.id, text: n.label + ' — choose an enlargement method.' });
        if (!n.links.media) issues.push({ nodeId: n.id, text: n.label + ' — connect an image or video.' });
      } else if (t === 'interpolate') {
        if (!l.process_id) issues.push({ nodeId: n.id, text: n.label + ' — choose an interpolation method.' });
        if (!n.links.media) issues.push({ nodeId: n.id, text: n.label + ' — connect a video.' });
      } else if (t === 'grab_frame') {
        if (!n.links.media) issues.push({ nodeId: n.id, text: n.label + ' — connect a video.' });
      } else if (t === 'enhance_prompt') {
        if (!n.links.prompt && !String(l.prompt || '').trim()) issues.push({ nodeId: n.id, text: n.label + ' — enter a prompt to enhance.' });
      } else if (t === 'soundtrack') {
        if (!modelOf(n)) issues.push({ nodeId: n.id, text: n.label + ' — choose a soundtrack model.' });
        if (!n.links.media) issues.push({ nodeId: n.id, text: n.label + ' — connect a video.' });
      } else if (t === 'outpaint') {
        if (!modelOf(n)) issues.push({ nodeId: n.id, text: n.label + ' — choose an outpaint model.' });
        if (!n.links.media) issues.push({ nodeId: n.id, text: n.label + ' — connect an image or video.' });
      } else if (t === 'pipeline') {
        const cid = l.pipeline_id;
        if (!cid) issues.push({ nodeId: n.id, text: n.label + ' — choose a published pipeline.' });
        else if (cid === g.id) issues.push({ nodeId: n.id, text: n.label + ' — cannot reference itself.' });
        else if (record(cid)?.published && l.child_revision && l.child_revision !== record(cid).revision)
          issues.push({ nodeId: n.id, text: n.label + ' — review the updated child version.' });
        else if (!record(cid)?.published) issues.push({ nodeId: n.id, text: n.label + ' — referenced pipeline is missing or unpublished.' });
      } else if (t === 'fixed.image' && !l.value) {
        issues.push({ nodeId: n.id, text: n.label + ' — choose a fixed image.' });
      }
    }
    return issues;
  }

  function renderIssues() {
    const host = $('pipe-issues');
    if (!host || !graph) return;
    host.replaceChildren();
    const issues = validateDraft(graph);
    if (!issues.length) {
      el('span', host, 'Ready to publish', 'pipe-status-pill is-enabled');
      return;
    }
    const det = el('details', host, null, 'pipe-issues-pop');
    el('summary', det, issues.length === 1 ? '1 issue' : issues.length + ' issues');
    const list = el('ul', det);
    for (const item of issues) {
      const li = el('li', list);
      const b = button(li, item.text, () => {
        det.open = false;
        if (!item.nodeId) return;
        const n = node(item.nodeId); if (!n) return;
        selected = n.id; selectedSet = new Set([n.id]);
        if (isCompactViewport()) { compactDrawer = 'insp'; applyLayoutPrefs(); }
        pan = [stage.clientWidth / 2 - (n.x + CARD_WIDTH / 2) * zoom, stage.clientHeight / 2 - (n.y + 90) * zoom];
        transform(); draw(); inspect();
      }, 'pipe-issue-link');
      b.dataset.nodeId = item.nodeId || '';
    }
  }

  function renderGroupFrames() {
    if (!canvas || !graph) return;
    canvas.querySelectorAll('.pipe-group-frame').forEach(el => el.remove());
    const groups = groupBounds(graph.nodes, id => $('pipe-node-' + id));
    for (const grp of groups) {
      const collapsed = isGroupCollapsed(graph.id, grp.name);
      const frame = el('div', null, null, 'pipe-group-frame' + (collapsed ? ' is-collapsed' : ''));
      frame.dataset.group = grp.name;
      frame.style.left = grp.x + 'px';
      frame.style.top = grp.y + 'px';
      frame.style.width = grp.w + 'px';
      frame.style.height = grp.h + 'px';
      frame.style.setProperty('--group-hue', String(grp.hue));
      const head = el('div', frame, null, 'pipe-group-head');
      head.dataset.group = grp.name;
      el('span', head, grp.name, 'pipe-group-title');
      el('span', head, String(grp.members.length), 'pipe-group-count');
      const colBtn = button(head, '', () => {
        setGroupCollapsed(graph.id, grp.name, !collapsed);
        draw();
      }, 'pipe-group-btn', collapsed ? 'chevronDown' : 'chevronUp');
      colBtn.title = collapsed ? 'Expand group' : 'Collapse group';
      colBtn.setAttribute('aria-label', collapsed ? 'Expand group' : 'Collapse group');
      const ungBtn = button(head, '', () => {
        change(() => grp.members.forEach(m => delete m.group));
      }, 'pipe-group-btn', 'close');
      ungBtn.title = 'Ungroup';
      if (collapsed) {
        const memberIds = new Set(grp.members.map(m => m.id));
        const extIns = [];
        for (const m of grp.members) {
          for (const [port, srcId] of Object.entries(m.links || {})) {
            const src = node(srcId);
            if (!src || memberIds.has(srcId)) continue;
            extIns.push({
              nodeId: m.id, port, srcId,
              type: ports(m)[port] || kind(src),
              label: `${m.label}.${portLabel(port, m.type, m)}`,
              title: `${src.label} → ${m.label}.${portLabel(port, m.type, m)}`,
            });
          }
        }
        const extOuts = new Map();
        for (const dst of graph.nodes) {
          if (memberIds.has(dst.id)) continue;
          for (const [port, srcId] of Object.entries(dst.links || {})) {
            if (!memberIds.has(srcId)) continue;
            const src = node(srcId);
            if (!src) continue;
            if (!extOuts.has(srcId)) {
              extOuts.set(srcId, {
                nodeId: srcId,
                type: kind(src),
                label: src.label,
                targets: [],
              });
            }
            extOuts.get(srcId).targets.push(`${dst.label}.${portLabel(port, dst.type, dst)}`);
          }
        }
        if (extIns.length || extOuts.size) {
          const proxies = el('div', frame, null, 'pipe-group-proxies');
          const inCol = el('div', proxies, null, 'pipe-group-proxy-col is-in');
          for (const p of extIns) {
            const item = el('span', inCol, null, 'pipe-group-proxy is-in');
            item.dataset.proxyIn = `${p.nodeId}:${p.port}`;
            item.dataset.type = p.type;
            item.title = p.title;
            el('span', item, null, 'pipe-port-dot is-linked');
            el('span', item, p.label);
          }
          const outCol = el('div', proxies, null, 'pipe-group-proxy-col is-out');
          for (const p of extOuts.values()) {
            const item = el('span', outCol, null, 'pipe-group-proxy is-out');
            item.dataset.proxyOut = p.nodeId;
            item.dataset.type = p.type;
            item.title = `${p.label} → ${p.targets.join(', ')}`;
            el('span', item, p.label);
            el('span', item, null, 'pipe-port-dot is-linked');
          }
        }
      }
      canvas.prepend(frame);
      for (const m of grp.members) {
        const card = $('pipe-node-' + m.id);
        if (card) card.classList.toggle('is-group-collapsed', collapsed);
      }
    }
  }

  function draw() {
    if (!canvas || !graph) return;
    canvas.replaceChildren();
    wiresSvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    wiresSvg.setAttribute('class', 'pipe-wires');
    canvas.append(wiresSvg);
    if (!graph.nodes.length) el('p', canvas, 'Double-click the canvas or drag a node from the left to begin.', 'pipe-empty');
    const hasOutput = graph.nodes.some(n => n.type.startsWith('out.'));
    const used = hasOutput ? new Set(reachable(graph).map(n => n.id)) : null;

    for (const n of graph.nodes) {
      const card = el('article', canvas, null, 'pipe-card');
      card.dataset.id = n.id; card.id = 'pipe-node-' + n.id;
      card.dataset.cat = nodeCat(n);
      card.style.left = n.x + 'px'; card.style.top = n.y + 'px';
      card.classList.toggle('chosen', n.id === selected);
      card.classList.toggle('is-multi', selectedSet.has(n.id) && selectedSet.size > 1);
      const isUnused = Boolean(used && !used.has(n.id));
      card.classList.toggle('pipe-unused', isUnused);
      card.tabIndex = 0;
      card.onmouseenter = () => { hoveredNodeId = n.id; highlightWires(); };
      card.onmouseleave = () => { if (hoveredNodeId === n.id) { hoveredNodeId = null; highlightWires(); } };
      card.onkeydown = e => {
        if (e.key === 'Enter' && e.target === card) { selected = n.id; selectedSet = new Set([n.id]); draw(); inspect(); }
      };
      card.oncontextmenu = e => {
        e.preventDefault(); e.stopPropagation();
        selected = n.id; if (!selectedSet.has(n.id)) selectedSet = new Set([n.id]);
        openNodeMenu(n, e.clientX, e.clientY);
      };

      const head = el('div', card, null, 'pipe-card-head');
      head.append(svgIcon(nodeIconName(n.type), 15, 'pipe-icon pipe-card-icon'));
      const titles = el('div', head, null, 'pipe-card-titles');
      el('strong', titles, n.label);
      el('span', titles, names[n.type], 'pipe-card-type');
      const more = button(head, '', e => openNodeMenu(n, e.clientX, e.clientY), 'pipe-card-more', 'more');
      more.title = 'Node actions'; more.setAttribute('aria-label', 'Actions for ' + n.label);

      const body = el('div', card, null, 'pipe-card-body');
      const modelLabel = modelOf(n)?.name || n.local.process_id;
      if (modelLabel) el('span', body, modelLabel, 'pipe-card-model');
      const sum = nodeSummary(n);
      if (sum) el('span', body, sum, 'pipe-card-summary');
      if (isUnused) el('small', card, 'Unused (not connected to output)', 'pipe-meta');
      if (MODEL_NODES.includes(n.type) && !modelOf(n)) el('small', card, 'Choose a model', 'pipe-card-error');

      const portWrap = el('div', card, null, 'pipe-card-ports');
      for (const [port, type] of Object.entries(ports(n))) {
        const linked = Boolean(n.links[port]);
        const portRow = el('div', portWrap, null, 'pipe-in-row');
        const pl = portLabel(port, n.type, n);
        const b = button(portRow, null, e => {
          if (connected) { connect(n, port, connected); return; }
          if (linked) {
            selected = n.id; selectedSet = new Set([n.id]);
            if (isCompactViewport()) { compactDrawer = 'insp'; applyLayoutPrefs(); }
            draw(); inspect();
            inspBody?.querySelector('[data-port="' + port + '"]')?.focus();
            return;
          }
          const items = [];
          const canLocal = types.includes(type) && port !== 'media';
          if (canLocal) {
            items.push({
              label: 'Edit local value', icon: 'edit',
              action: () => {
                selected = n.id; selectedSet = new Set([n.id]);
                toggleInspPanel(true);
                draw(); inspect();
                inspBody?.querySelector('[data-port="' + port + '"]')?.focus();
              },
            });
            items.push({
              label: 'Expose to Studio', icon: 'form',
              action: () => exposePortNode(n, port, type, true),
            });
            items.push({
              label: 'Create fixed value', icon: 'pin',
              action: () => exposePortNode(n, port, type, false),
            });
            items.push('-');
          }
          const existingSources = graph.nodes.filter(s => valid(s, n, type));
          items.push({
            label: 'Connect existing node…', icon: 'link',
            disabled: !existingSources.length,
            action: () => openQuickAddMenu(stage, e.clientX, e.clientY, {
              heading: `Connect to ${pl}`,
              placeholder: 'Search compatible nodes…',
              items: existingSources.map(s => ({ id: s.id, label: s.label, hint: names[s.type], icon: nodeIconName(s.type) })),
              onPick: it => connect(n, port, it.id),
            }),
          });
          const createChoices = compatibleSourceNodes(type);
          items.push({
            label: 'Create compatible node…', icon: 'plus',
            disabled: !createChoices.length,
            action: () => openQuickAddMenu(stage, e.clientX, e.clientY, {
              heading: `Create node for ${pl}`,
              placeholder: 'Search node types…',
              items: createChoices,
              onPick: it => change(() => {
                const srcNode = make(it.type, snapValue(n.x - 272, prefs.snapToGrid), snapValue(n.y + Object.keys(n.links).length * 140, prefs.snapToGrid));
                graph.nodes.push(srcNode);
                n.links[port] = srcNode.id;
                selected = srcNode.id; selectedSet = new Set([srcNode.id]);
              }),
            }),
          });
          openContextMenu(stage, e.clientX, e.clientY, items);
        }, 'pipe-in');
        const dot = el('span', b, null, 'pipe-port-dot' + (linked ? ' is-linked' : ''));
        dot.setAttribute('aria-hidden', 'true');
        el('span', b, pl);
        b.dataset.port = port;
        b.dataset.type = type;
        b.title = linked ? 'Click to inspect · Drag to reconnect' : `Click for options or connect ${type} to ${pl}`;
        if (connected) {
          const ok = valid(node(connected), n, type);
          b.disabled = !ok;
          b.classList.toggle('can-connect', ok);
        }
        // Drag an existing connected input endpoint to reconnect to another compatible port.
        if (linked && !connected) {
          b.onpointerdown = e => {
            if (e.button !== 0) return;
            e.stopPropagation();
            const srcId = n.links[port];
            if (!srcId || !node(srcId)) return;
            let dragging = false;
            const sx = e.clientX, sy = e.clientY;
            const cleanup = () => {
              window.removeEventListener('pointermove', onMove);
              window.removeEventListener('pointerup', onUp);
              window.removeEventListener('pointercancel', onCancel);
              wiresSvg?.querySelector('.pipe-wire-live')?.remove();
              wiresSvg?.querySelectorAll('.pipe-wire.is-reconnecting').forEach(w => w.classList.remove('is-reconnecting'));
              canvas?.querySelectorAll('.pipe-in').forEach(btn => { btn.classList.remove('can-connect'); btn.disabled = false; });
              connected = '';
            };
            const suppressDragClick = () => {
              const block = ev => { ev.preventDefault(); ev.stopPropagation(); };
              b.addEventListener('click', block, { capture: true, once: true });
              setTimeout(() => b.removeEventListener('click', block, { capture: true }), 0);
            };
            const onMove = m => {
              if (!dragging && Math.hypot(m.clientX - sx, m.clientY - sy) < 6) return;
              if (!dragging) {
                dragging = true;
                connected = srcId;
                reconnecting = { origNode: n, origPort: port, srcId, cleanup };
                wiresSvg?.querySelectorAll(`.pipe-wire[data-src="${CSS.escape(srcId)}"][data-dst="${CSS.escape(n.id)}"]`).forEach(w => w.classList.add('is-reconnecting'));
                canvas?.querySelectorAll('.pipe-in').forEach(btn => {
                  const dstCard = btn.closest('.pipe-card');
                  const dstNode = dstCard && node(dstCard.dataset.id);
                  const ok = dstNode && valid(node(srcId), dstNode, ports(dstNode)[btn.dataset.port]);
                  btn.classList.toggle('can-connect', !!ok);
                  btn.disabled = !ok;
                });
              }
              drawLiveWire(point(m));
            };
            const onCancel = () => {
              const wasDragging = dragging;
              cleanup();
              reconnecting = null;
              if (wasDragging) {
                suppressDragClick();
                draw();
                message('Reconnection cancelled');
              }
            };
            const onUp = m => {
              const wasDragging = dragging;
              cleanup();
              reconnecting = null;
              if (!wasDragging) return;
              suppressDragClick();
              const hitEl = document.elementFromPoint(m.clientX, m.clientY);
              const inBtn = hitEl?.closest?.('.pipe-in');
              if (inBtn) {
                const dstCard = inBtn.closest('.pipe-card');
                const dstNode = dstCard && node(dstCard.dataset.id);
                const dstPort = inBtn.dataset.port;
                if (dstNode && dstPort && !(dstNode === n && dstPort === port) && valid(node(srcId), dstNode, ports(dstNode)[dstPort])) {
                  change(() => {
                    delete n.links[port];
                    dstNode.links[dstPort] = srcId;
                    selected = dstNode.id;
                    selectedSet = new Set([dstNode.id]);
                  });
                  return;
                }
              }
              draw();
            };
            window.addEventListener('pointermove', onMove);
            window.addEventListener('pointerup', onUp);
            window.addEventListener('pointercancel', onCancel);
          };
        }
        if (linked && !connected) {
          const x = button(portRow, '×', () => connect(n, port, ''), 'pipe-unwire');
          x.title = 'Disconnect ' + pl;
          x.setAttribute('aria-label', 'Disconnect ' + pl);
        }
      }

      if (!n.type.startsWith('out.')) {
        const outBtn = button(card, null, () => {
          connected = connected === n.id ? '' : n.id; draw();
          message(connected ? 'Select a highlighted input port (or click blank to create)' : 'Connection cancelled');
        }, 'pipe-out');
        outBtn.dataset.type = kind(n);
        el('span', outBtn, kind(n));
        outBtn.append(el('span', null, null, 'pipe-port-dot is-linked'));
        // 4D: Drag output port to target port OR blank space (opens compatible next-node menu)
        outBtn.onpointerdown = e => {
          if (e.button !== 0) return;
          e.stopPropagation();
          let dragging = false;
          const sx = e.clientX, sy = e.clientY;
          const onMove = m => {
            if (!dragging && Math.hypot(m.clientX - sx, m.clientY - sy) < 6) return;
            dragging = true;
            connected = n.id;
            drawLiveWire(point(m));
          };
          const onUp = m => {
            window.removeEventListener('pointermove', onMove);
            window.removeEventListener('pointerup', onUp);
            if (!dragging) return;
            const hitEl = document.elementFromPoint(m.clientX, m.clientY);
            const inBtn = hitEl?.closest?.('.pipe-in');
            if (inBtn) {
              const dstCard = inBtn.closest('.pipe-card');
              const dstNode = dstCard && node(dstCard.dataset.id);
              if (dstNode && valid(n, dstNode, ports(dstNode)[inBtn.dataset.port])) {
                connect(dstNode, inBtn.dataset.port, n.id);
                return;
              }
            }
            // Dropped on blank stage -> compatible next-node quick menu!
            if (!hitEl?.closest?.('.pipe-card')) {
              const [gx, gy] = point(m);
              const nextChoices = compatibleNextNodes(n);
              connected = ''; draw();
              if (nextChoices.length) {
                openQuickAddMenu(stage, m.clientX, m.clientY, {
                  heading: `Connect ${kind(n)} to…`,
                  placeholder: 'Compatible next node…',
                  items: nextChoices,
                  onPick: it => change(() => {
                    const dst = make(it.type, gx, gy);
                    dst.links[it.port] = n.id;
                    graph.nodes.push(dst);
                    selected = dst.id; selectedSet = new Set([dst.id]);
                  }),
                });
              }
              return;
            }
            connected = ''; draw();
          };
          window.addEventListener('pointermove', onMove);
          window.addEventListener('pointerup', onUp);
        };
      }
      el('small', card, '', 'pipe-state');
    }

    renderGroupFrames();
    renderAlignBar();
    lines();
    progress();
    renderIssues();
    updateMinimap();
  }

  function openNodeMenu(n, cx, cy) {
    const items = [
      { label: 'Inspect', icon: 'info', action: () => { selected = n.id; toggleInspPanel(true); inspect(); } },
      { label: 'Duplicate', icon: 'copy', shortcut: 'Ctrl+D', action: () => change(() => { const c = { ...clone(n), id: uid(), x: snapValue(n.x + 40, prefs.snapToGrid), y: snapValue(n.y + 80, prefs.snapToGrid) }; graph.nodes.push(c); selected = c.id; selectedSet = new Set([c.id]); }) },
    ];
    if (!n.type.includes('.') && n.type !== 'combine') {
      items.push(
        '-',
        { label: 'Run up to here', icon: 'play', action: () => { switchEditorTab('run'); renderRunView(dialog.querySelector('.pipe-run-view'), { until: n.id }); } },
        { label: 'Force regenerate', icon: 'refresh', disabled: !reachable(graph).includes(n), action: () => { switchEditorTab('run'); renderRunView(dialog.querySelector('.pipe-run-view'), { force: n.id }); } },
      );
    }
    items.push(
      '-',
      { label: 'Add to group…', icon: 'group', action: groupSelected },
      {
        label: 'Delete', icon: 'trash', danger: true, shortcut: 'Del',
        action: () => deleteNodes(selectedSet.has(n.id) ? [...selectedSet] : [n.id]),
      },
    );
    openContextMenu(stage, cx, cy, items);
  }

  function deleteNodes(ids) {
    if (!ids.length) return;
    const drop = new Set(ids);
    change(() => {
      graph.nodes = graph.nodes.filter(a => !drop.has(a.id));
      for (const a of graph.nodes) for (const k in a.links) if (drop.has(a.links[k])) delete a.links[k];
      selected = null; selectedSet.clear();
    });
  }

  function portPos(elRef) {
    if (!elRef || !canvas) return null;
    const cr = canvas.getBoundingClientRect();
    const er = elRef.getBoundingClientRect();
    return [(er.left + er.width / 2 - cr.left) / zoom, (er.top + er.height / 2 - cr.top) / zoom];
  }

  function drawLiveWire(pt) {
    if (!wiresSvg) return;
    wiresSvg.querySelector('.pipe-wire-live')?.remove();
    const src = node(connected), from = $('pipe-node-' + connected)?.querySelector('.pipe-out .pipe-port-dot');
    const p1 = portPos(from);
    if (!src || !p1) return;
    const line = document.createElementNS(wiresSvg.namespaceURI, 'path');
    line.setAttribute('class', 'pipe-wire-live');
    line.setAttribute('data-type', kind(src));
    line.setAttribute('d', bezierPath(p1[0], p1[1], pt[0], pt[1]));
    wiresSvg.append(line);
  }

  function highlightWires() {
    if (!wiresSvg) return;
    const focusId = hoveredNodeId || selected;
    wiresSvg.querySelectorAll('.pipe-wire').forEach(w => {
      if (!focusId) { w.classList.remove('is-highlighted', 'is-dimmed'); return; }
      const hit = w.dataset.src === focusId || w.dataset.dst === focusId;
      w.classList.toggle('is-highlighted', hit);
      w.classList.toggle('is-dimmed', !hit);
    });
  }

  function lines() {
    if (!wiresSvg || !graph) return;
    wiresSvg.replaceChildren();
    for (const n of graph.nodes) {
      const dstCollapsed = Boolean(n.group && isGroupCollapsed(graph.id, n.group));
      for (const [key, id] of Object.entries(n.links || {})) {
        const src = node(id);
        if (!src) continue;
        const srcCollapsed = Boolean(src.group && isGroupCollapsed(graph.id, src.group));
        // Hide wires strictly internal to the same collapsed group.
        if (srcCollapsed && dstCollapsed && src.group === n.group) continue;
        const fromDot = srcCollapsed
          ? canvas?.querySelector(`.pipe-group-frame[data-group="${CSS.escape(src.group)}"] [data-proxy-out="${CSS.escape(id)}"] .pipe-port-dot`)
          : $('pipe-node-' + id)?.querySelector('.pipe-out .pipe-port-dot');
        const toDot = dstCollapsed
          ? canvas?.querySelector(`.pipe-group-frame[data-group="${CSS.escape(n.group)}"] [data-proxy-in="${CSS.escape(n.id + ':' + key)}"] .pipe-port-dot`)
          : $('pipe-node-' + n.id)?.querySelector(`[data-port="${key}"] .pipe-port-dot`);
        const p1 = portPos(fromDot), p2 = portPos(toDot);
        if (!p1 || !p2) continue;
        const d = bezierPath(p1[0], p1[1], p2[0], p2[1]);
        const wireType = $('pipe-node-' + n.id)?.querySelector(`[data-port="${key}"]`)?.dataset.type || ports(n)[key] || kind(src);
        const hit = document.createElementNS(wiresSvg.namespaceURI, 'path');
        hit.setAttribute('class', 'pipe-wire-hit');
        hit.setAttribute('d', d);
        const tEl = document.createElementNS(wiresSvg.namespaceURI, 'title');
        tEl.textContent = `${src.label} → ${n.label}.${portLabel(key, n.type, n)} (Click for options)`;
        hit.append(tEl);
        const line = document.createElementNS(wiresSvg.namespaceURI, 'path');
        line.setAttribute('class', 'pipe-wire');
        line.setAttribute('data-type', wireType);
        line.setAttribute('data-src', id);
        line.setAttribute('data-dst', n.id);
        line.setAttribute('d', d);
        const onWireClick = e => {
          e.stopPropagation();
          openContextMenu(stage, e.clientX, e.clientY, [
            { label: 'Disconnect wire', icon: 'unlink', danger: true, action: () => connect(n, key, '') },
            { label: 'Go to source', icon: 'back', action: () => { selected = id; selectedSet = new Set([id]); draw(); inspect(); } },
            {
              label: 'Insert node on wire…', icon: 'plus',
              action: () => {
                const midX = (src.x + n.x) / 2, midY = (src.y + n.y) / 2;
                const candidates = compatibleNextNodes(src).filter(it => {
                  const pr = make(it.type, 0, 0);
                  const pk = kind(pr);
                  const need = ports(n)[key];
                  return need === 'media' ? ['image', 'video'].includes(pk) : pk === need;
                });
                openQuickAddMenu(stage, e.clientX, e.clientY, {
                  heading: 'Insert between nodes',
                  items: candidates,
                  onPick: it => change(() => {
                    const mid = make(it.type, midX, midY);
                    mid.links[it.port] = id;
                    n.links[key] = mid.id;
                    graph.nodes.push(mid);
                    selected = mid.id; selectedSet = new Set([mid.id]);
                  }),
                });
              },
            },
          ]);
        };
        hit.addEventListener('click', onWireClick);
        line.addEventListener('click', onWireClick);
        wiresSvg.append(hit, line);
      }
    }
    highlightWires();
  }

  function bind(parent, label, obj, key, opts, redraw = false) {
    return field(parent, label, obj[key], v => change(() => obj[key] = v, redraw), opts);
  }
  function valueField(box, type, label, value, update, meta = {}) {
    if (type === 'size') return sizeFields(box, value, update);
    if (type === 'choice') {
      const opts = (meta.choices || []).map(c => [c, c]);
      return field(box, label, value ?? opts[0]?.[0] ?? '', update, opts.length ? opts : [['', '(no choices)']]);
    }
    if (type === 'number') {
      const lo = Number(meta.min ?? 0), hi = Number(meta.max ?? 100), step = Number(meta.step ?? 1);
      const wrap = el('label', box, null, 'pipe-field');
      el('span', wrap, label);
      const rowEl = el('div', wrap, null, 'pipe-number-row');
      const range = el('input', rowEl); range.type = 'range'; range.min = lo; range.max = hi; range.step = step; range.value = value ?? lo;
      const num = el('input', rowEl); num.type = 'number'; num.min = lo; num.max = hi; num.step = step; num.value = value ?? lo;
      range.oninput = () => { num.value = range.value; };
      range.onchange = () => { num.value = range.value; try { update(Number(range.value)); } catch (e) { report(e); } };
      num.onchange = () => { range.value = num.value; try { update(Number(num.value)); } catch (e) { report(e); } };
      return num;
    }
    if (type === 'toggle') return field(box, label, value !== false, update, 'checkbox');
    if (type === 'image') {
      const zone = el('div', box, null, 'pipe-image');
      el('strong', zone, label);
      const preview = el('img', zone);
      const tools = el('div', zone, null, 'pipe-image-tools');
      const browse = el('label', tools, 'Upload', 'small-btn pipe-browse');
      const picker = el('input', browse); picker.type = 'file'; picker.accept = 'image/*'; picker.hidden = true;
      const hist = field(tools, 'From History', '', v => set(v), [['', 'Choose image…'], ...state.gallery.filter(m => m.kind === 'image').map(m => [m.path, m.name])]);
      hist.parentElement.classList.add('pipe-hist-field');
      const clearBtn = button(tools, '×', () => set(''), 'small-btn pipe-clear-btn');
      clearBtn.title = 'Clear image'; clearBtn.setAttribute('aria-label', 'Clear image');
      const render = v => { preview.hidden = !v; clearBtn.hidden = !v; if (v) preview.src = mediaUrl(v); };
      render(value);
      const set = v => { update(v); render(v); };
      const upload = async file => {
        if (!file?.type.startsWith('image/')) throw Error('Choose an image.');
        const body = new FormData(); body.append('file', file);
        set((await api('api/upload', { method: 'POST', body })).path);
      };
      picker.onchange = () => upload(picker.files[0]).catch(report);
      zone.tabIndex = 0;
      zone.ondragover = e => e.preventDefault();
      zone.ondrop = e => {
        e.preventDefault(); e.stopPropagation(); $('composer-dock').classList.remove('drag-over');
        const path = e.dataTransfer.getData('application/x-studio-gallery');
        if (path) {
          if (state.gallery.some(m => m.path === path && m.kind === 'image')) set(path);
          else report(Error('Choose an image.'));
        } else upload(e.dataTransfer.files[0]).catch(report);
      };
      zone.onpaste = e => { if (e.clipboardData.files.length) { e.preventDefault(); e.stopPropagation(); upload(e.clipboardData.files[0]).catch(report); } };
    } else if (type === 'seed') {
      const wrap = el('label', box, null, 'pipe-field');
      el('span', wrap, label);
      const seedRow = el('div', wrap, null, 'pipe-seed-row');
      const input = el('input', seedRow); input.type = 'number'; input.value = value ?? -1;
      input.onchange = () => { try { update(Number(input.value)); } catch (e) { report(e); } };
      const dice = button(seedRow, '🎲', () => {
        const cur = Number(input.value);
        const next = cur === -1 ? Math.floor(Math.random() * 2147483647) : -1;
        input.value = String(next); update(next);
      }, 'small-btn pipe-seed-btn');
      dice.title = 'Toggle random (-1) / fixed seed'; dice.setAttribute('aria-label', 'Randomize seed');
    } else {
      const inp = field(box, label, value, update, 'textarea');
      if (meta.placeholder) inp.placeholder = meta.placeholder;
      return inp;
    }
  }

  function exposePortNode(n, port, type, exposed) {
    const label = portLabel(port, n.type, n);
    const part = port.startsWith('part'), obj = part ? n.local.parts : n.local, k = part ? +port.slice(4) : port;
    change(() => {
      const input = make((exposed ? 'input.' : 'fixed.') + type, n.x - 272, n.y + Object.keys(n.links).length * 176, label);
      if (obj[k] != null && !(exposed && type === 'image')) input.local.value = clone(obj[k]);
      graph.nodes.push(input);
      n.links[port] = input.id;
      selected = input.id; selectedSet = new Set([input.id]);
    });
    fit();
  }

  function property(parent, n, port, type) {
    const box = el('div', parent, null, 'pipe-prop');
    const label = portLabel(port, n.type, n);
    const src = node(n.links[port]);
    box.classList.toggle('is-linked', !!src);
    const part = port.startsWith('part'), obj = part ? n.local.parts : n.local, k = part ? +port.slice(4) : port;
    const canLocal = types.includes(type) && port !== 'media';
    const head = el('div', box, null, 'pipe-prop-head');
    el('strong', head, label);
    if (src) {
      const chip = button(head, src.label, () => { selected = src.id; selectedSet = new Set([src.id]); draw(); inspect(); }, 'pipe-link-chip', 'link');
      chip.title = 'Go to source node';
    }
    const menuItems = [];
    if (src) {
      menuItems.push(
        { label: 'Go to source', icon: 'back', action: () => { selected = src.id; selectedSet = new Set([src.id]); draw(); inspect(); } },
        { label: 'Disconnect', icon: 'unlink', danger: true, action: () => connect(n, port, '') },
      );
      if (canLocal) {
        menuItems.push(
          '-',
          { label: 'Expose to Studio', icon: 'form', action: () => exposePortNode(n, port, type, true) },
          { label: 'Create fixed value', icon: 'pin', action: () => exposePortNode(n, port, type, false) },
        );
      }
    } else if (canLocal) {
      menuItems.push(
        { label: 'Expose to Studio', icon: 'form', action: () => exposePortNode(n, port, type, true) },
        { label: 'Create fixed value', icon: 'pin', action: () => exposePortNode(n, port, type, false) },
      );
    }
    if (menuItems.length) {
      const menuBtn = button(head, '', e => openContextMenu(dialog, e.clientX, e.clientY, menuItems), 'pipe-icon-btn pipe-icon-only pipe-prop-menu', 'more');
      menuBtn.title = `Actions for ${label}`;
      menuBtn.setAttribute('aria-label', `Actions for ${label}`);
    }
    const choices = graph.nodes.filter(s => valid(s, n, type)).map(s => [s.id, s.label]);
    const select = field(box, 'Source', src?.id || '', v => connect(n, port, v), [['', 'No connection (local)'], ...choices]);
    select.dataset.port = port;
    if (src) {
      // Allow viewing and editing the local fallback without removing the connection.
      if (canLocal && !port.startsWith('ref')) {
        const fb = el('details', box, null, 'pipe-fallback');
        el('summary', fb, 'Local fallback (restored on disconnect)');
        const fbBody = el('div', fb, null, 'pipe-fallback-body');
        valueField(fbBody, type, 'Local ' + label, obj[k], v => change(() => obj[k] = v, false));
      }
      return;
    }
    if (!canLocal) return;
    if (!port.startsWith('ref')) valueField(box, type, 'Local ' + label, obj[k], v => change(() => obj[k] = v, false));
    if (port === 'prompt' && ['ai_edit', 'char_swap', 'style_transfer', 'i2i', 'i2v'].includes(n.type) && (n.type === 'ai_edit' || ['char_swap', 'style_transfer'].includes(n.type) || (n.refs || 0) > 0)) {
      const count = n.type === 'ai_edit' ? 1 + (n.refs || 0) : ['char_swap', 'style_transfer'].includes(n.type) ? 2 : (n.refs || 0);
      const chips = el('div', box, null, 'pipe-mention-chips');
      const area = box.querySelector('textarea');
      for (let i = 1; i <= count; i++) {
        const token = '@Image' + i;
        button(chips, token, () => {
          if (!area) return;
          const sep = area.value && !/\s$/.test(area.value) ? ' ' : '';
          area.value = area.value + sep + token;
          area.dispatchEvent(new Event('change'));
          area.focus();
        }, 'small-btn pipe-mention-chip');
      }
    }
  }

  function renderModelCards(parent, n, models, onPick) {
    const wrap = el('div', parent, null, 'pipe-model-picker');
    const search = el('input', wrap); search.type = 'search'; search.placeholder = 'Search compatible models…';
    const filters = el('div', wrap, null, 'pipe-model-filters');
    let onlyInstalled = false, onlyFav = false;
    const fInst = button(filters, 'Installed', () => { onlyInstalled = !onlyInstalled; fInst.classList.toggle('is-active', onlyInstalled); paint(); }, 'pipe-filter-chip');
    const fFav = button(filters, 'Favorites', () => { onlyFav = !onlyFav; fFav.classList.toggle('is-active', onlyFav); paint(); }, 'pipe-filter-chip', 'star');
    const list = el('div', wrap, null, 'pipe-model-list');
    function paint() {
      list.replaceChildren();
      const q = search.value.trim().toLowerCase();
      const filtered = models.filter(m => {
        if (onlyInstalled && m.availability?.status !== 'available') return false;
        if (onlyFav && !favorites.has(m.model_type)) return false;
        if (q && !`${m.name} ${m.model_type} ${m.description || ''}`.toLowerCase().includes(q)) return false;
        return true;
      });
      if (!filtered.length) { el('small', list, 'No matching models.', 'pipe-chain'); return; }
      filtered.forEach((m, idx) => {
        const sel = m.model_type === n.local.model_type;
        const card = el('button', list, null, 'pipe-model-card' + (sel ? ' is-selected' : ''));
        card.type = 'button';
        const top = el('div', card, null, 'pipe-model-card-top');
        const left = el('span', top);
        const dot = el('span', left, null, 'pipe-avail-dot is-' + (m.availability?.status || 'unknown'));
        dot.style.marginRight = '6px';
        el('strong', left, m.name);
        const badges = el('span', top, null, 'pipe-model-badges');
        if (idx === 0 && !q) el('span', badges, 'Recommended', 'pipe-badge');
        if (favorites.has(m.model_type)) el('span', badges, '★', 'pipe-badge');
        if (m.availability?.status && m.availability.status !== 'available')
          el('span', badges, m.availability.status === 'partial' ? 'Partial' : 'Download', 'pipe-badge');
        if (m.description) el('small', card, m.description.slice(0, 90));
        card.onclick = () => onPick(m.model_type);
      });
    }
    search.oninput = paint;
    paint();
  }

  function singleSetting(box, f, values, defaults) {
    const isOver = Object.hasOwn(values, f.key) && values[f.key] !== defaults[f.key];
    const value = values[f.key] ?? defaults[f.key] ?? f.default;
    const choices = f.choices?.map(c => Array.isArray(c) ? [c[1], c[0]] : [c, c]);
    const input = field(box, (f.label || f.key) + (isOver ? ' •' : ''), value, v => change(() => {
      values[f.key] = choices?.find(c => String(c[0]) === v)?.[0] ?? v;
    }, false), choices?.length ? choices : f.type === 'boolean' ? 'checkbox' : ['integer', 'number'].includes(f.type) ? 'number' : 'text');
    for (const attr of ['min', 'max', 'step']) if (f[attr] != null) input[attr] = f[attr];
    input.disabled = !!f.readonly;
    if (isOver) input.parentElement.classList.add('is-override');
  }

  async function settings(n, box) {
    const l = n.local, key = l.model_type;
    if (!key) return;
    const schema = state.schemas.get(key) || await api('api/models/' + encodeURIComponent(key));
    if (!box.isConnected || key !== l.model_type) return;
    const preset = schema.presets.find(p => p.id === l.preset_id);
    const sourcePort = n.type === 'i2v' ? 'image_start' : 'image_guide';
    const sizeReadout = el('small', box, '', 'pipe-chain');
    button(box, 'Check output size', async () => {
      const input = node(n.links[sourcePort]);
      const size = node(n.links.size);
      const path = activeValues[input?.id] ?? input?.local.value ?? l[sourcePort];
      if (['ai_edit', 'remove_bg', 'char_swap', 'style_transfer'].includes(n.type)) {
        if (!path) { sizeReadout.textContent = input ? 'Size depends on the upstream image.' : 'Choose a source image first.'; return; }
        const taskName = { ai_edit: 'AI Edit', remove_bg: 'Remove Background', char_swap: 'Character Swap', style_transfer: 'Style Transfer' }[n.type];
        const payload = { model_type: key, task_name: taskName, edit_size: n.type === 'remove_bg' ? 'source' : l.edit_size || 'source', attachments: { image_refs: [path] } };
        const result = await api('api/output-size', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
        sizeReadout.textContent = [result.resolution, result.video_length && result.video_length + ' frames', ...(result.warnings || [])].filter(Boolean).join(' · ');
        return;
      }
      if (n.type === 'ai_upscale') {
        if (!path) { sizeReadout.textContent = input ? 'Size depends on the upstream image.' : 'Choose a source image first.'; return; }
        const payload = { model_type: key, task_name: 'AI Upscale', upscale_scale: Number(l.upscale_scale || 2), upscale_detail: l.upscale_detail || 'balanced', attachments: { image_guide: path } };
        const result = await api('api/output-size', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
        sizeReadout.textContent = [result.resolution, result.video_length && result.video_length + ' frames', ...(result.warnings || [])].filter(Boolean).join(' · ');
        return;
      }
      if (input && !path) { sizeReadout.textContent = 'Size depends on the upstream image.'; return; }
      const payload = {
        model_type: key,
        task_name: ({ t2i: 'Text to image', i2i: 'Image to image', i2v: 'Animate an image', t2v: 'Text to video' })[n.type],
        duration_s: l.duration_s, attachments: { [sourcePort]: path }, ...(activeValues[size?.id] ?? size?.local.value ?? l.size),
      };
      const result = await api('api/output-size', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
      sizeReadout.textContent = [result.resolution, result.video_length && result.video_length + ' frames', ...(result.warnings || [])].filter(Boolean).join(' · ');
    });
    field(box, 'Preset', l.preset_id || '', id => change(() => {
      const p = schema.presets.find(p => p.id === id);
      l.preset_id = id; l.preset_revision = p?.revision; l.preset_lora_edits = [];
      if (p?.prompts) Object.assign(l, p.prompts);
    }), [['', 'Model defaults'], ...schema.presets.map(p => [p.id, p.name || p.id])]);
    bind(box, 'Quality', l, 'quality', ['fast', 'balanced', 'high']);
    if (kind(n) === 'video') bind(box, 'Duration (seconds)', l, 'duration_s', 'number');
    if (['char_swap', 'style_transfer', 'ai_edit'].includes(n.type))
      bind(box, 'Canvas', l, 'edit_size', [['source', 'Source size if it fits'], ['model', 'Model budget']]);
    if (n.type === 'ai_upscale') {
      bind(box, 'Scale', l, 'upscale_scale', [['1.5', '1.5×'], ['2', '2×'], ['4', '4×']]);
      bind(box, 'Detail', l, 'upscale_detail', [['faithful', 'Faithful'], ['balanced', 'Balanced'], ['creative', 'Creative']]);
    }
    if (n.type === 'i2i') {
      bind(box, 'Edit mode', l, 'image_edit_mode', schema.image_edit_modes.map(m => [m.value, m.label]), true);
      if (l.image_edit_mode?.includes('G')) {
        const f = field(box, 'Strength', l.denoising_strength ?? 0.75, v => change(() => l.denoising_strength = v, false), 'number');
        f.min = 0.05; f.max = 1; f.step = 0.05;
      }
    }
    const lorasSec = collapsible(box, 'insp:loras', 'LoRAs', false);
    for (const [index, item] of (preset?.files || []).entries()) {
      const edit = l.preset_lora_edits?.find(e => e.index === index);
      const apply = patch => change(() => {
        const edits = l.preset_lora_edits ??= [];
        if (edit) Object.assign(edit, patch);
        else edits.push({ file: item.file, index, strength: Number(item.multiplier) || 1, ...patch });
      }, false);
      field(lorasSec.body, item.file + ' (preset)', !edit?.removed, v => apply({ removed: !v }), 'checkbox');
      field(lorasSec.body, 'Strength', edit?.strength ?? (Number(item.multiplier) || 1), v => apply({ strength: v }), 'number').step = 'any';
    }
    field(lorasSec.body, 'Add LoRA', '', file => { if (file) change(() => (l.loras ??= []).push({ file, multiplier: 1 })); },
      [['', 'Select…'], ...schema.loras.filter(file => !l.loras?.some(a => a.file === file))]);
    for (const entry of l.loras || []) {
      bind(lorasSec.body, entry.file, entry, 'multiplier', 'number').step = 'any';
      button(lorasSec.body, 'Remove', () => change(() => l.loras.splice(l.loras.indexOf(entry), 1)));
    }
    const advSec = collapsible(box, 'insp:adv', 'Advanced settings', false);
    button(advSec.body, 'Reset overrides', () => change(() => l.advanced_overrides = {}));
    const defaults = { ...schema.defaults, ...preset?.values };
    for (const f of schema.fields) if (!(f.key === 'denoising_strength' && (['ai_edit', 'remove_bg', 'char_swap', 'style_transfer', 'ai_upscale'].includes(n.type) || l.image_edit_mode?.includes('G'))))
      singleSetting(advSec.body, f, l.advanced_overrides ??= {}, defaults);
  }

  // === 4C: Inspector (Settings / Preview / Info) ===
  function inspect() {
    if (!inspector || !graph) return;
    if (inspBody && lastInspNodeId === selected) inspScrollTop = inspBody.scrollTop;
    else inspScrollTop = 0;
    lastInspNodeId = selected;
    inspector.replaceChildren();

    const n = node(selected);
    const head = el('div', inspector, null, 'pipe-insp-head');
    const titleRow = el('div', head, null, 'pipe-insp-title-row');
    if (n) titleRow.append(svgIcon(nodeIconName(n.type), 16, 'pipe-icon pipe-card-icon'));
    el('h3', titleRow, n ? n.label : 'Pipeline settings');
    const closeInspBtn = button(titleRow, '', () => toggleInspPanel(false), 'pipe-icon-btn pipe-icon-only', 'collapseRight');
    closeInspBtn.title = 'Collapse Inspector'; closeInspBtn.setAttribute('aria-label', 'Collapse Inspector');

    if (n) {
      const sticky = el('div', head, null, 'pipe-insp-actions');
      if (!n.type.includes('.') && n.type !== 'combine') {
        button(sticky, 'Run up to here', () => { switchEditorTab('run'); renderRunView(dialog.querySelector('.pipe-run-view'), { until: n.id }); }, 'small-btn', 'play');
        button(sticky, 'Force', () => { switchEditorTab('run'); renderRunView(dialog.querySelector('.pipe-run-view'), { force: n.id }); }, 'small-btn', 'refresh').disabled = !reachable(graph).includes(n);
      }
      button(sticky, '', () => change(() => {
        const copy = { ...clone(n), id: uid(), x: snapValue(n.x + 36, prefs.snapToGrid), y: snapValue(n.y + 84, prefs.snapToGrid) };
        graph.nodes.push(copy); selected = copy.id; selectedSet = new Set([copy.id]);
      }), 'pipe-icon-btn pipe-icon-only', 'copy').title = 'Duplicate';
      button(sticky, '', () => deleteNodes([n.id]), 'pipe-icon-btn pipe-icon-only', 'trash').title = 'Delete';

      const tabs = el('div', head, null, 'pipe-insp-tabs');
      for (const [tid, tlabel] of [['settings', 'Settings'], ['preview', 'Preview'], ['info', 'Info']]) {
        const b = el('button', tabs, tlabel, 'pipe-insp-tab' + (prefs.inspectorTab === tid ? ' is-active' : ''));
        b.type = 'button';
        b.onclick = () => { savePrefs({ inspectorTab: tid }); inspect(); };
      }
    }

    inspBody = el('div', inspector, null, 'pipe-insp-body');
    inspBody.onchange = null;

    if (!n) {
      field(inspBody, 'Name', graph.name, v => change(() => { graph.name = v; const ni = $('pipe-name'); if (ni) ni.value = v; }, false));
      bind(inspBody, 'Description', graph, 'description', 'textarea');
      field(inspBody, 'Library thumbnail', graph.cover || '', v => change(() => graph.cover = v, false),
        [['', 'Latest result'], ...state.gallery.filter(m => m.kind === 'image').map(m => [m.path, m.name])]);
      const groups = [...new Set(graph.nodes.map(a => a.group).filter(Boolean))];
      if (groups.length) {
        const sec = collapsible(inspBody, 'insp:groups', 'Groups', true);
        for (const group of groups) {
          const members = graph.nodes.filter(a => a.group === group);
          const bar = row(sec.body);
          button(bar, group + ' · ' + members.length, () => { selected = members[0].id; selectedSet = new Set(members.map(m => m.id)); draw(); inspect(); });
          button(bar, 'Ungroup', () => change(() => members.forEach(a => delete a.group)));
        }
      }
      const fSec = collapsible(inspBody, 'insp:fields', 'Studio fields', true);
      const inputs = reachable(graph).filter(a => a.type.startsWith('input.'));
      for (const a of inputs) {
        const r = row(fSec.body);
        button(r, a.label, () => { selected = a.id; selectedSet = new Set([a.id]); draw(); inspect(); });
        for (const dir of [-1, 1]) button(r, dir < 0 ? '↑' : '↓', () => {
          const other = inputs[inputs.indexOf(a) + dir];
          if (other) change(() => { const i = graph.nodes.indexOf(a), j = graph.nodes.indexOf(other); graph.nodes[i] = other; graph.nodes[j] = a; });
        });
      }
      button(inspBody, 'Edit Studio Form', () => switchEditorTab('form'), 'small-btn', 'form');
      button(inspBody, 'Preview & Run', () => switchEditorTab('run'), 'primary-btn', 'play');
      return;
    }

    if (prefs.inspectorTab === 'preview') {
      const job = state.jobs.find(j => j.id === runId);
      const step = job?.pipeline_steps?.[n.id];
      if (!step) {
        el('p', inspBody, 'No execution result yet for this node. Run the draft to preview its output.', 'pipe-chain');
      } else {
        el('span', inspBody, step.state + (step.seconds != null ? ' · ' + step.seconds + ' s' : ''), 'pipe-state-pill');
        if (step.reason) el('p', inspBody, step.reason, 'pipe-chain');
        if (step.text) el('pre', inspBody, step.text, 'pipe-text-preview');
        if (step.path) {
          const url = mediaUrl(step.path);
          const v = isVideoPath(step.path);
          const media = el(v ? 'video' : 'img', inspBody);
          media.src = url; media.style.width = '100%'; media.style.borderRadius = '8px';
          if (v) { media.controls = true; media.muted = true; media.loop = true; }
          button(inspBody, 'Open large viewer', () => openStepViewer(job, n.id, step), 'small-btn', 'expand');
        }
      }
      return;
    }

    if (prefs.inspectorTab === 'info') {
      el('p', inspBody, `ID: ${n.id}`, 'pipe-chain');
      el('p', inspBody, `Type: ${names[n.type]} (${n.type})`, 'pipe-chain');
      el('p', inspBody, `Position: ${Math.round(n.x)}, ${Math.round(n.y)}`, 'pipe-chain');
      const incoming = Object.keys(n.links || {}).length;
      const outgoing = graph.nodes.filter(a => Object.values(a.links || {}).includes(n.id)).length;
      el('p', inspBody, `Connections: ${incoming} in · ${outgoing} out`, 'pipe-chain');
      const issues = validateDraft(graph).filter(i => i.nodeId === n.id);
      if (issues.length) {
        el('h4', inspBody, 'Validation issues', 'pipe-section-head');
        issues.forEach(i => el('p', inspBody, i.text, 'pipe-error'));
      } else el('span', inspBody, 'No issues on this node', 'pipe-status-pill is-enabled');
      return;
    }

    // Settings tab
    bind(inspBody, 'Node name', n, 'label');
    const group = field(inspBody, 'Group', n.group || '', v => change(() => n.group = v.trim(), false));
    group.placeholder = 'Name a group or choose one';
    const groups = el('datalist', inspBody); groups.id = 'pipe-groups';
    for (const gname of new Set(graph.nodes.map(a => a.group).filter(Boolean))) el('option', groups).value = gname;
    group.setAttribute('list', groups.id);

    if (n.type.startsWith('input.') || n.type.startsWith('fixed.')) {
      const exposed = n.type.startsWith('input.');
      const rawType = n.type.split('.')[1];
      if (exposed) {
        bind(inspBody, 'Required', n, 'required', 'checkbox');
        bind(inspBody, 'Help text', n, 'help');
        if (rawType === 'text') bind(inspBody, 'Placeholder', n, 'placeholder');
        bind(inspBody, 'Section', n, 'section');
        if (rawType !== 'toggle') bind(inspBody, 'Show when enabled', n, 'show_if',
          [['', 'Always'], ...reachable(graph).filter(a => a.type === 'input.toggle').map(a => [a.id, a.label])]);
      }
      if (rawType === 'choice') {
        field(inspBody, 'Choices (one per line)', (n.local.choices || []).join('\n'), v => change(() => {
          const list = v.split('\n').map(s => s.trim()).filter(Boolean);
          n.local.choices = list;
          if (!list.includes(n.local.value)) n.local.value = list[0] || '';
        }), 'textarea');
      }
      if (rawType === 'number') {
        field(inspBody, 'Min', n.local.min ?? 0, v => change(() => n.local.min = Number(v)), 'number');
        field(inspBody, 'Max', n.local.max ?? 100, v => change(() => n.local.max = Number(v)), 'number');
        field(inspBody, 'Step', n.local.step ?? 1, v => change(() => n.local.step = Number(v)), 'number');
      }
      valueField(inspBody, rawType, exposed ? 'Default' : 'Value', n.local.value, v => change(() => n.local.value = v, false), n.local);
      button(inspBody, exposed ? 'Make fixed' : 'Expose to Studio', () => change(() => n.type = (exposed ? 'fixed.' : 'input.') + rawType));
    } else if (n.type === 'combine') {
      bind(inspBody, 'Separator', n.local, 'separator');
      button(inspBody, 'Add part', () => change(() => n.local.parts.push(''))).disabled = n.local.parts.length >= 32;
      button(inspBody, 'Remove last part', () => change(() => { n.local.parts.pop(); delete n.links['part' + n.local.parts.length]; })).disabled = n.local.parts.length <= 1;
      const preview = el('p', inspBody, '', 'pipe-text-preview');
      const text = s => s.type === 'combine' ? s.local.parts.map((p, i) => {
        const linked = node(s.links['part' + i]);
        return linked ? text(linked) : p;
      }).filter(Boolean).join(s.local.separator) : activeValues[s.id] ?? s.local.value ?? '';
      inspBody.onchange = () => preview.textContent = text(n);
      preview.textContent = text(n);
    } else if (n.type === 'interpolate') {
      const list = temporalProcessors();
      const proc = list.find(p => p.id === n.local.process_id);
      field(inspBody, 'Interpolation method', proc?.id || '', v => change(() => setProcessor(n, list.find(p => p.id === v))),
        [['', 'Select method…'], ...list.map(p => [p.id, p.label + (p.download_needed ? ' · Download' : '')])]);
      const box = el('div', inspBody);
      renderProcessorFields(box, proc, n.local.parameters);
      box.onchange = e => {
        const f = e.target;
        const v = f.type === 'checkbox' ? f.checked : ['integer', 'number'].includes(f.dataset.paramType) ? +f.value : f.value;
        change(() => n.local.parameters[f.dataset.paramName] = v, false);
      };
    } else if (n.type === 'pipeline') {
      const pub = records.filter(r => r.published && r.id !== graph.id);
      field(inspBody, 'Sub-pipeline', n.local.pipeline_id, v => change(() => {
        n.local = { pipeline_id: v, child_revision: record(v)?.revision }; n.links = {};
      }), [['', 'Select pipeline…'], ...pub.map(r => [r.id, r.published.name])]);
      const targetRec = record(n.local.pipeline_id);
      if (targetRec?.published) {
        if (n.local.child_revision && n.local.child_revision !== targetRec.revision) {
          el('p', inspBody, 'A newer version is published. Check input connections before running.', 'pipe-error');
          button(inspBody, 'Use latest version', () => change(() => n.local.child_revision = targetRec.revision));
        }
        const nested = collapsible(inspBody, 'insp:childsteps', 'Child steps', false);
        for (const child of reachable(targetRec.published)) el('div', nested.body, child.label + ' · ' + names[child.type]);
      } else el('p', inspBody, 'Publish this child draft first.', 'pipe-error');
      if (targetRec?.draft) button(inspBody, 'Open sub-pipeline', async () => {
        if (!dirty() || confirm('Discard unsaved changes?')) {
          catalog = await api('api/postprocess/catalog');
          edit(clone(targetRec.draft), true);
        }
      });
    } else if (n.type === 'grab_frame') {
      bind(inspBody, 'Frame position', n.local, 'position', [['first', 'First frame'], ['last', 'Last frame'], ['percent', 'By percentage']], true);
      if (n.local.position === 'percent') {
        const pf = bind(inspBody, 'Percent (0–100)', n.local, 'percent', 'number');
        pf.min = 0; pf.max = 100; pf.step = 1;
      }
    } else if (n.type === 'enhance_prompt') {
      bind(inspBody, 'Mode', n.local, 'mode', [['image', 'Image prompt'], ['video', 'Video prompt']]);
      bind(inspBody, 'Guidance (optional)', n.local, 'instruction', 'textarea');
    } else if (n.type === 'soundtrack') {
      const models = compatible('soundtrack');
      renderModelCards(inspBody, n, models, v => change(() => n.local.model_type = v));
      bind(inspBody, 'Audio mode', n.local, 'soundtrack_mode', [['replace', 'Replace audio'], ['mix', 'Mix with original'], ['auto', 'Auto']], true);
      if (['mix', 'auto'].includes(n.local.soundtrack_mode)) {
        const vf = bind(inspBody, 'Volume (0–100)', n.local, 'soundtrack_volume', 'number');
        vf.min = 0; vf.max = 100; vf.step = 5;
      }
    } else if (n.type === 'outpaint') {
      const mediaKind = kind(node(n.links.media));
      const models = compatible('outpaint').filter(m => !['image', 'video'].includes(mediaKind) || m.media_type === mediaKind);
      if (mediaKind && !models.some(m => m.model_type === n.local.model_type))
        el('p', inspBody, 'Choose a model for this ' + mediaKind + ' input.', 'pipe-error');
      renderModelCards(inspBody, n, models, v => change(() => n.local.model_type = v));
      bind(inspBody, 'Outpaint mode', n.local, 'video_outpaint_mode', [['ratio', 'Target aspect ratio'], ['margins', 'Custom margins']], true);
      if ((n.local.video_outpaint_mode || 'ratio') === 'ratio')
        bind(inspBody, 'Target aspect', n.local, 'video_outpaint_ratio', ['16:9', '9:16', '1:1', '4:3', '2.39:1']);
      else bind(inspBody, 'Margins (top bottom left right)', n.local, 'video_outpaint_margins');
    } else if (n.type === 'upscale') {
      const list = processors(kind(n));
      const proc = list.find(p => p.id === n.local.process_id);
      field(inspBody, 'Spatial enlargement', proc?.id || '', v => change(() => setProcessor(n, list.find(p => p.id === v))),
        [['', 'Select method…'], ...list.map(p => [p.id, p.label + (p.download_needed ? ' · Download' : '')])]);
      const box = el('div', inspBody);
      renderProcessorFields(box, proc, n.local.parameters);
      for (const option of box.querySelectorAll('[data-param-name=multiplier] option')) if (+option.value <= 1) option.disabled = true;
      box.onchange = e => {
        const f = e.target;
        const v = f.type === 'checkbox' ? f.checked : ['integer', 'number'].includes(f.dataset.paramType) ? +f.value : f.value;
        change(() => n.local.parameters[f.dataset.paramName] = v, false);
      };
    } else if (!n.type.includes('.')) {
      const modelSec = collapsible(inspBody, 'insp:model', 'Model', true);
      const models = compatible(n.type);
      renderModelCards(modelSec.body, n, models, v => change(() => {
        if (v === n.local.model_type) return;
        const perModel = n.tuning ??= {};
        const keys = ['preset_id', 'preset_revision', 'preset_lora_edits', 'loras', 'advanced_overrides', 'image_edit_mode', 'denoising_strength'];
        perModel[n.local.model_type] = Object.fromEntries(keys.map(k => [k, n.local[k]]));
        for (const k of keys) delete n.local[k];
        n.local.model_type = v;
        const m = modelOf(n);
        if (n.type === 'i2i') n.local.image_edit_mode = m?.image_edit_modes?.[0]?.value || '';
        if (perModel[v]) Object.assign(n.local, perModel[v]);
      }));
      const optSec = collapsible(inspBody, 'insp:opts', 'Model options', true);
      settings(n, optSec.body).catch(report);
      const m = modelOf(n);
      const maxRefs = n.type === 'ai_edit' ? Math.max(0, (m?.editor?.limit || 1) - 1) :
        (['i2i', 'i2v'].includes(n.type) && m?.capabilities.ref_images ? (m.capabilities.single_reference ? 1 : m.reference_limit || 32) : 0);
      if (maxRefs > 0)
        button(optSec.body, 'Add reference', () => change(() => n.refs = (n.refs || 0) + 1)).disabled = (n.refs || 0) >= maxRefs;
      if (n.refs) button(optSec.body, 'Remove last reference', () => change(() => delete n.links['ref' + (--n.refs)]));
    }

    const pEntries = Object.entries(ports(n));
    if (pEntries.length) {
      const pSec = collapsible(inspBody, 'insp:ports', 'Inputs & Wiring', true);
      for (const [port, type] of pEntries) property(pSec.body, n, port, type);
      for (const port in n.links) if (!ports(n)[port]) button(pSec.body, 'Remove incompatible ' + port, () => connect(n, port, ''));
    }

    if (inspScrollTop) inspBody.scrollTop = inspScrollTop;
  }

  // === 4F: Studio Form Builder (drag reorder across sections + live preview) ===
  function renderFormBuilder(host) {
    if (!host || !graph) return;
    host.replaceChildren();
    const left = el('div', host, null, 'pipe-form-panel');
    title(left, 'Form Builder');
    el('p', left, 'Drag inputs between sections or to Unsectioned. Edit labels, defaults, help text, placeholders, sections and conditions.', 'pipe-chain');
    const inputs = reachable(graph).filter(a => a.type.startsWith('input.'));
    if (!inputs.length) el('p', left, 'No exposed inputs yet. Expose a node property or add an Input node in the Graph view.', 'pipe-chain');

    const sectionOrder = [''];
    const grouped = new Map([['', []]]);
    for (const inp of inputs) {
      const sec = (inp.section || '').trim();
      if (!grouped.has(sec)) { grouped.set(sec, []); sectionOrder.push(sec); }
      grouped.get(sec).push(inp);
    }

    const moveInput = (fromId, targetSection, beforeNode = null, after = false) => {
      const fromNode = node(fromId);
      if (!fromNode || fromNode === beforeNode) return;
      change(() => {
        fromNode.section = targetSection;
        const fromIdx = graph.nodes.indexOf(fromNode);
        if (fromIdx >= 0) graph.nodes.splice(fromIdx, 1);
        if (beforeNode) {
          const targetIdx = graph.nodes.indexOf(beforeNode);
          graph.nodes.splice(after ? targetIdx + 1 : targetIdx, 0, fromNode);
        } else {
          const sameSec = graph.nodes.filter(n => n.type.startsWith('input.') && (n.section || '').trim() === targetSection);
          if (sameSec.length) {
            const lastIdx = graph.nodes.indexOf(sameSec[sameSec.length - 1]);
            graph.nodes.splice(lastIdx + 1, 0, fromNode);
          } else {
            graph.nodes.push(fromNode);
          }
        }
      }, false);
      renderFormBuilder(host);
    };

    for (const secName of sectionOrder) {
      const secInputs = grouped.get(secName) || [];
      if (!secInputs.length && secName !== '') continue;
      const secWrap = el('div', left, null, 'pipe-fb-section');
      secWrap.dataset.section = secName;
      el('div', secWrap, secName || 'Unsectioned', 'pipe-fb-section-head');
      secWrap.ondragover = e => { e.preventDefault(); if (e.dataTransfer) e.dataTransfer.dropEffect = 'move'; secWrap.classList.add('is-drag-over'); };
      secWrap.ondragleave = e => { if (!secWrap.contains(e.relatedTarget)) secWrap.classList.remove('is-drag-over'); };
      secWrap.ondrop = e => {
        if (e.target.closest('.pipe-fb-item')) return;
        e.preventDefault(); secWrap.classList.remove('is-drag-over');
        const fromId = e.dataTransfer.getData('application/x-pipe-fb-id');
        if (fromId) moveInput(fromId, secName);
      };
      if (!secInputs.length) {
        el('div', secWrap, 'Drop an input here to unsection it.', 'pipe-fb-section-empty');
      }
      for (const inp of secInputs) {
        const idx = inputs.indexOf(inp);
        const item = el('div', secWrap, null, 'pipe-fb-item');
        item.dataset.nodeId = inp.id;
        item.draggable = true;
        item.ondragstart = e => { e.dataTransfer.setData('application/x-pipe-fb-id', inp.id); e.dataTransfer.effectAllowed = 'move'; };
        item.ondragover = e => { e.preventDefault(); e.stopPropagation(); if (e.dataTransfer) e.dataTransfer.dropEffect = 'move'; item.classList.add('is-drag-over'); };
        item.ondragleave = () => item.classList.remove('is-drag-over');
        item.ondrop = e => {
          e.preventDefault(); e.stopPropagation(); item.classList.remove('is-drag-over');
          secWrap.classList.remove('is-drag-over');
          const fromId = e.dataTransfer.getData('application/x-pipe-fb-id');
          if (!fromId || fromId === inp.id) return;
          const fromIdx = inputs.findIndex(a => a.id === fromId);
          moveInput(fromId, (inp.section || '').trim(), inp, fromIdx >= 0 && fromIdx < idx);
        };
        const rawType = inp.type.split('.')[1];
        const head = el('div', item, null, 'pipe-fb-head');
        head.append(svgIcon(typeIconName(rawType), 14));
        el('strong', head, inp.label);
        el('span', head, rawType, 'pipe-badge');
        field(item, 'Label', inp.label, v => { change(() => inp.label = v, false); renderPreview(); });
        field(item, 'Section', inp.section || '', v => { change(() => inp.section = v.trim(), false); renderFormBuilder(host); });
        valueField(item, rawType, 'Default value', inp.local.value, v => { change(() => inp.local.value = v, false); renderPreview(); }, { ...inp.local, placeholder: inp.placeholder });
        field(item, 'Help text', inp.help || '', v => { change(() => inp.help = v, false); renderPreview(); });
        if (inp.type === 'input.text') field(item, 'Placeholder', inp.placeholder || '', v => { change(() => inp.placeholder = v, false); renderPreview(); });
        field(item, 'Required', !!inp.required, v => { change(() => inp.required = v, false); renderPreview(); }, 'checkbox');
        if (inp.type !== 'input.toggle') {
          field(item, 'Show when enabled', inp.show_if || '', v => { change(() => inp.show_if = v, false); renderPreview(); },
            [['', 'Always'], ...inputs.filter(a => a.type === 'input.toggle').map(a => [a.id, a.label])]);
        }
      }
    }

    const right = el('div', host, null, 'pipe-form-panel');
    const previewHead = el('div', right, null, 'pipe-row');
    title(previewHead, 'Live Studio Preview');
    button(previewHead, 'Reset defaults', () => { activeValues = {}; renderPreview(); }, 'small-btn', 'refresh');
    const previewBody = el('div', right);
    function renderPreview() {
      runForm(previewBody, graph, activeValues, null, { isPreview: true });
    }
    renderPreview();
  }

  function renderRunView(host, options = {}) {
    if (!host || !graph) return;
    host.replaceChildren();
    const card = el('div', host, null, 'pipe-run-card');
    runForm(card, graph, activeValues, null, options);
  }

  function runForm(parent, g, values, revision, { until, force, isPreview } = {}) {
    parent.replaceChildren();
    title(parent, g.name);
    if (g.description) el('p', parent, g.description, 'pipe-chain');
    if (until) el('p', parent, 'Preview through ' + (node(until)?.label || until) + '. No History entry will be created.');
    if (force) el('p', parent, 'Run the full pipeline and regenerate ' + (node(force)?.label || force) + ' even if unchanged.');
    const inputs = reachable(g, until).filter(n => n.type.startsWith('input.'));
    const sections = new Map(), boxes = new Map();
    const visibility = () => {
      for (const [n, box] of boxes) {
        const toggle = n.type !== 'input.toggle' && inputs.find(a => a.id === n.show_if && a.type === 'input.toggle');
        box.hidden = !!toggle && !(values[toggle.id] ?? toggle.local.value);
      }
      for (const sec of sections.values()) {
        sec.det.hidden = ![...sec.body.querySelectorAll('.pipe-prop')].some(b => !b.hidden);
      }
    };
    for (const n of inputs) {
      if (n.section && !sections.has(n.section)) {
        const det = el('details', parent, null, 'pipe-details pipe-section');
        det.dataset.section = n.section;
        det.open = isSectionOpen('form:' + g.id + ':' + n.section, true);
        det.ontoggle = () => setSectionOpen('form:' + g.id + ':' + n.section, det.open);
        el('summary', det, n.section);
        const sBody = el('div', det, null, 'pipe-details-body');
        sections.set(n.section, { det, body: sBody });
      }
      const box = el('div', sections.get(n.section)?.body || parent, null, 'pipe-prop');
      boxes.set(n, box);
      const type = n.type.split('.')[1];
      const label = n.label + (n.required ? ' *' : '');
      if (type === 'size') el('strong', box, label);
      valueField(box, type, label, values[n.id] ?? n.local.value, v => { values[n.id] = v; visibility(); }, { ...n.local, placeholder: n.placeholder });
      if (n.help) el('small', box, n.help, 'pipe-chain');
    }
    visibility();
    const download = field(parent, 'Allow required downloads for this run', false, () => {}, 'checkbox');
    download.parentElement.hidden = !needsDownload(g, until);
    if (isPreview) return;
    const run = button(parent, until ? 'Run preview' : force ? 'Regenerate and run' : parent === form ? 'Generate' : 'Run pipeline', async () => {
      run.disabled = true;
      try {
        const submitted = runConfig(g);
        const job = await command({
          action: revision ? 'run' : 'test', id: g.id, revision, graph: revision ? undefined : g,
          values, until, force, download: download.checked,
        });
        if (parent !== form) {
          runId = job.id; submittedConfig = submitted;
          savePrefs({ drawerOpen: true });
          if (drawerBody) drawerBody.hidden = false;
          switchEditorTab('graph');
          message('Queued'); progress();
        } else showPanel('queue');
      } finally { run.disabled = false; download.checked = false; }
    }, 'primary-btn', 'play');
  }

  function leave() {
    runner = null;
    $('composer-dock').classList.remove('pipe-active');
    form.hidden = true; form.replaceChildren();
  }
  function select(id) {
    const r = record(id); if (!r?.enabled) return;
    runner = r.published;
    const key = id + r.revision;
    if (!drafts.has(key)) drafts.set(key, {});
    $('composer-dock').classList.add('pipe-active');
    form.hidden = false;
    runForm(form, runner, drafts.get(key), r.revision);
    const head = row(form); head.classList.add('pipe-runner-head');
    el('small', head, stepChain(runner), 'pipe-chain');
    button(head, 'Edit pipeline', async () => { catalog = await api('api/postprocess/catalog'); edit(clone(r.draft), true, null, null, r.draft_rev); });
    form.prepend(head);
    showPanel('queue', { persist: false });
  }
  function restore(recipe) {
    const g = clone(recipe.graph);
    const origId = g.id;
    setMode(fileKind(g));
    for (const n of g.nodes) {
      if (n.type.endsWith('.seed')) n.local.value = recipe.seeds[n.id] ?? n.local.value;
      if (n.local.seed != null) n.local.seed = recipe.seeds[n.id] ?? n.local.seed;
    }
    runner = g;
    task.add(new Option(g.name + ' · History', 'saved:' + g.id, true, true));
    $('composer-dock').classList.add('pipe-active');
    form.hidden = false;
    const values = clone(recipe.values);
    for (const n of g.nodes) if (n.type === 'input.seed') values[n.id] = recipe.seeds[n.id];
    runForm(form, g, values);
    const actions = row(form);
    button(actions, 'Open as draft', async () => {
      catalog = await api('api/postprocess/catalog');
      edit({ ...g, id: uid(), name: g.name + ' (copy)' }, false, null, origId);
    });
    if (record(origId)) button(actions, 'Edit original', async () => {
      catalog = await api('api/postprocess/catalog');
      edit(clone(record(origId).draft), true);
    });
    showPanel('queue', { persist: false });
  }

  // === 4E: Viewer + Explicit Save Intermediate to History ===
  function openStepViewer(job, stepId, step) {
    if (!step?.path) return;
    const url = mediaUrl(step.path);
    const isVid = isVideoPath(step.path);
    const label = job.pipeline_labels?.[stepId] || node(stepId)?.label || stepId;
    // Try finding immediate upstream image for before/after compare slider
    let compareUrl = null;
    if (!isVid) {
      const n = node(stepId);
      const srcId = n && Object.values(n.links || {}).find(id => job.pipeline_steps?.[id]?.path && !isVideoPath(job.pipeline_steps[id].path));
      if (srcId) compareUrl = mediaUrl(job.pipeline_steps[srcId].path);
    }
    openMediaViewer(dialog, {
      title: `${label} (${step.state})`,
      url,
      isVideo: isVid,
      compareUrl,
      onUseAsFixed: !isVid ? () => {
        change(() => {
          const n = make('fixed.image', 0, 0, label + ' (fixed)');
          n.local.value = step.path;
          graph.nodes.push(n); selected = n.id; selectedSet = new Set([n.id]);
        });
        toast('Added fixed image node to graph', 'info');
      } : null,
      onSaveHistory: async () => {
        const res = await api('api/pipelines/save-intermediate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ job_id: job.id, step_id: stepId }),
        });
        toast(`Saved ${res.name} to History`, 'info');
      },
    });
  }

  function renderDrawer(job) {
    if (!drawerBody || drawerBody.hidden) return;
    drawerBody.replaceChildren();
    if (!job) {
      el('p', drawerBody, 'No run active for this draft. Click Run draft to execute and inspect steps here.', 'pipe-chain');
      return;
    }
    const list = el('div', drawerBody, null, 'pipe-step-list');
    const preview = el('div', drawerBody, null, 'pipe-step-preview-pane');
    const entries = Object.entries(job.pipeline_steps || {});
    if (!selectedStepId || !job.pipeline_steps?.[selectedStepId]) {
      const running = entries.find(([, s]) => s.state === 'Running');
      selectedStepId = (running || entries[entries.length - 1])?.[0] || null;
    }
    for (const [id, step] of entries) {
      const label = job.pipeline_labels?.[id] || node(id)?.label || id;
      const btn = el('button', list, null, 'pipe-step-item' + (id === selectedStepId ? ' is-selected' : ''));
      btn.type = 'button';
      const stCls = step.state === 'Reused' ? 'is-reused' : step.state === 'Failed' ? 'is-failed' : step.state === 'Skipped' ? 'is-skipped' : '';
      el('span', btn, step.state, 'pipe-state-pill ' + stCls);
      const info = el('div', btn, null, 'pipe-step-info');
      el('strong', info, label);
      const sub = [step.seconds != null ? step.seconds + ' s' : '', step.reason || ''].filter(Boolean).join(' · ');
      if (sub) el('small', info, sub);
      btn.onclick = () => { selectedStepId = id; renderDrawer(job); };
      btn.ondblclick = () => openStepViewer(job, id, step);
    }
    const cur = selectedStepId && job.pipeline_steps?.[selectedStepId];
    if (cur) {
      const label = job.pipeline_labels?.[selectedStepId] || node(selectedStepId)?.label || selectedStepId;
      const head = el('div', preview, null, 'pipe-row');
      el('strong', head, label);
      if (cur.path) {
        button(head, 'Open viewer', () => openStepViewer(job, selectedStepId, cur), 'small-btn', 'expand');
        button(head, 'Save to History', async () => {
          const res = await api('api/pipelines/save-intermediate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ job_id: job.id, step_id: selectedStepId }),
          });
          toast(`Saved ${res.name} to History`, 'info');
        }, 'small-btn', 'save');
      }
      if (cur.reason) el('small', preview, cur.reason, 'pipe-chain');
      if (cur.text) el('pre', preview, cur.text, 'pipe-text-preview');
      if (cur.path) {
        const isVid = isVideoPath(cur.path);
        const media = el(isVid ? 'video' : 'img', preview);
        media.src = mediaUrl(cur.path);
        if (isVid) { media.muted = true; media.loop = true; media.autoplay = true; media.controls = true; }
        media.ondblclick = () => openStepViewer(job, selectedStepId, cur);
      } else if (cur.state === 'Running' && (job.preview?.video || job.preview?.image)) {
        const url = job.preview.video || job.preview.image;
        const isVid = url.startsWith('data:video');
        const media = el(isVid ? 'video' : 'img', preview);
        media.src = url;
        if (isVid) { media.muted = true; media.loop = true; media.autoplay = true; }
      }
    }
  }

  function progress() {
    if (!dialog.open || currentView !== 'edit') return;
    const job = state.jobs.find(j => j.id === runId);
    const footer = $('pipe-progress');
    if (!footer) return;
    footer.replaceChildren();
    if (!job || !submittedConfig || submittedConfig !== runConfig(graph)) {
      for (const area of canvas?.querySelectorAll('.pipe-state:not(:empty)') || []) area.replaceChildren();
      if (job && submittedConfig) footer.textContent = 'Settings changed since this run. Run draft to test changes.';
      renderDrawer(null);
      return;
    }
    el('span', footer, job.error || job.task_name + ' · ' + job.status_text + ' · ' + job.progress + '%');
    if (job.retryable) button(footer, 'Retry from failed step', () => command({ action: 'retry', job: job.id }), 'small-btn', 'refresh');
    if (['queued', 'running'].includes(job.status))
      button(footer, 'Cancel', () => api('api/jobs/' + job.id + '/cancel', { method: 'POST' }), 'small-btn', 'close');

    const byCard = new Map();
    for (const [id, step] of Object.entries(job.pipeline_steps || {})) {
      const owner = node(id) ? id : job.pipeline_groups?.[id];
      if (!owner) continue;
      if (!byCard.has(owner)) byCard.set(owner, []);
      byCard.get(owner).push({ id, ...step });
    }
    function showStep(area, step) {
      const duration = step.seconds == null ? '' : ' · ' + step.seconds + ' s';
      const stCls = step.state === 'Reused' ? 'is-reused' : step.state === 'Failed' ? 'is-failed' : step.state === 'Skipped' ? 'is-skipped' : '';
      const r = el('div', area, null, 'pipe-state-row');
      el('span', r, step.state + duration, 'pipe-state-pill ' + stCls);
      if (step.reason) el('small', area, step.reason, 'pipe-chain');
      if (step.text) el('p', area, step.text, 'pipe-text-preview');
      const url = step.path ? mediaUrl(step.path) : step.state === 'Running' && (job.preview?.video || job.preview?.image);
      if (url) {
        const video = step.path ? isVideoPath(step.path) : url.startsWith('data:video');
        const view = el(video ? 'video' : 'img', area);
        view.src = url;
        if (video) { view.muted = true; view.loop = true; view.autoplay = true; view.controls = true; }
        if (step.path) view.ondblclick = e => { e.stopPropagation(); openStepViewer(job, step.id, step); };
      }
    }
    for (const card of canvas?.querySelectorAll('.pipe-card') || []) {
      const id = card.dataset.id, steps = byCard.get(id);
      const area = card.querySelector('.pipe-state');
      const opened = area.querySelector('details')?.open;
      if (steps && !steps.some(s => s.state === 'Running') && area.childElementCount && area.dataset.rendered === JSON.stringify(steps)) continue;
      area.dataset.rendered = JSON.stringify(steps || []);
      area.replaceChildren();
      if (!steps) continue;
      if (node(id)?.type !== 'pipeline') { showStep(area, steps[0]); continue; }
      const details = el('details', area);
      const seconds = steps.reduce((sum, s) => sum + (s.seconds || 0), 0);
      el('summary', details, steps.at(-1).state + ' · ' + steps.length + ' steps · ' + seconds.toFixed(2) + ' s');
      details.open = !!opened;
      details.ontoggle = () => lines();
      for (const step of steps) {
        const entry = el('div', details, null, 'pipe-child-step');
        el('b', entry, job.pipeline_labels?.[step.id] || step.id);
        showStep(entry, step);
      }
    }
    if (prefs.followStep) {
      const running = Object.entries(job.pipeline_steps || {}).find(([, s]) => s.state === 'Running');
      if (running) selectedStepId = running[0];
    }
    renderDrawer(job);
    lines();
  }

  function jobButtons(card, job) {
    button(card, 'View pipeline', async () => {
      catalog = await api('api/postprocess/catalog');
      const g = await api('api/pipelines/' + job.id);
      edit({ ...g, id: uid(), name: g.name + ' (copy)' }, false, job.id, g.id);
      saved = JSON.stringify(graph);
      message('Run snapshot · Edit original to update it, or Save/Publish to keep a copy');
    });
    if (job.retryable) button(card, 'Retry from failed step', () => command({ action: 'retry', job: job.id }));
  }

  dialog.addEventListener('keydown', e => {
    if (currentView !== 'edit' || e.target.closest('input,textarea,select,[contenteditable]')) return;
    const key = e.key.toLowerCase();
    if ((e.ctrlKey || e.metaKey) && ['z', 'y'].includes(key)) {
      e.preventDefault(); e.stopPropagation();
      if (e.shiftKey || key === 'y') undo(future, history); else undo(history, future);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && key === 'c') { e.preventDefault(); copySelection(); return; }
    if ((e.ctrlKey || e.metaKey) && key === 'v') { e.preventDefault(); pasteSelection(); return; }
    if ((e.ctrlKey || e.metaKey) && key === 'g') { e.preventDefault(); groupSelected(); return; }
    if ((e.ctrlKey || e.metaKey) && key === 'd' && (selected || selectedSet.size)) {
      e.preventDefault(); e.stopPropagation();
      copySelection(); pasteSelection();
      return;
    }
    if ((e.key === 'Delete' || e.key === 'Backspace') && (selected || selectedSet.size)) {
      e.preventDefault(); e.stopPropagation();
      deleteNodes(selectedSet.size ? [...selectedSet] : [selected]);
      return;
    }
    if (key === 'f' || key === '0') { e.preventDefault(); fit(); return; }
    if (e.key === '+' || e.key === '=') { e.preventDefault(); zoomBy(1.25); return; }
    if (e.key === '-') { e.preventDefault(); zoomBy(0.8); }
  });

  return { options, leave, select, restore, progress, jobButtons, active: () => !!runner };
}
