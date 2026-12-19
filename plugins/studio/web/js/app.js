const STORAGE_OVERRIDES = 'studio.overridesByModel.v1';
const STORAGE_MODELS = 'studio.lastModelByMode.v1';
const STORAGE_THEME = 'studio.theme.v1';
const STORAGE_PROMPT_HISTORY = 'studio.promptHistory.v1';
const STORAGE_POSTPROCESS_LAST = 'studio.postprocess.last.v1';
const STORAGE_ENHANCE_STRENGTH = 'studio.enhance.strength.v1';
const STORAGE_JOB_RECOVERY = 'studio.jobRecovery.v1';

const STANDARD_RES = {
  '16:9': { '480p': '832x480', '720p': '1280x720', '1080p': '1920x1088' },
  '9:16': { '480p': '480x832', '720p': '720x1280', '1080p': '1088x1920' },
  '1:1': { '480p': '720x720', '720p': '1024x1024', '1080p': '1440x1440' },
  '4:3': { '480p': '832x624', '720p': '1104x832', '1080p': '1440x1088' },
  '2.39:1': { '480p': '1152x480', '720p': '1280x544', '1080p': '1920x832' },
};

const soundtrackTask = 'Create audio for video';
const CAP_REQUIREMENTS = [
  ['image_guide', 'inpaint', 'Source image'],
  ['image_mask', 'inpaint', 'Mask'],
  ['video_guide', 'remake', 'Source video'],
  ['video_mask', 'video_mask', 'Video mask'],
  ['image_start', 'start_frame', 'Start Frame'],
  ['image_end', 'end_frame', 'End Frame'],
  ['image_refs', 'ref_images', 'Reference Images'],
  ['video_source', 'source_video', 'Source Video'],
  ['audio_guide', 'audio_drive', 'Audio Drive'],
  ['audio_guide2', 'audio_drive', 'Reference 2'],
  ['audio_guide3', 'audio_drive', 'Reference 3'],
  ['custom_guide', 'audio_drive', 'ABC score'],
];

const editTasks = {'AI Edit':'ai_edit','Character Swap':'character_swap','Style Transfer':'style_transfer',
  'Layer Decomposition':'layers','Remove Background':'matting'};
function editKind() { return editTasks[task?.[0]]; }
function slotCapKey(slot, targetTask = task) {
  if (slot === 'image_refs' && editTasks[targetTask?.[0]]) return editTasks[targetTask[0]];
  if (slot === 'video_guide') {
    if (targetTask?.[0] === 'Remake a video') return 'remake';
    if (targetTask?.[0] === 'Outpaint a video') return 'video_outpaint';
    return 'video_edit';
  }
  if (slot === 'image_guide') {
    if (targetTask?.[0] === 'AI Upscale') return 'ai_upscale';
    if (targetTask?.[0] === 'Outpaint image') return 'image_outpaint';
    if (targetTask?.[0] === 'Image to image') return 'image_edit';
    return 'inpaint';
  }
  return CAP_REQUIREMENTS.find(row => row[0] === slot)?.[1];
}

const state = {
  mode: 'video',
  models: [],
  schemas: new Map(),
  lastModelByMode: loadJson(STORAGE_MODELS, {}),
  activeModel: null,
  referenceMode: '',
  attachments: { image_start: null, image_end: null, image_refs: [], video_source: null, audio_guide: null },
  loras: [],
  presetId: '',
  overridesByModel: loadJson(STORAGE_OVERRIDES, {}),
  jobs: [],
  gallery: [],
  galleryLimit: 60,
  galleryTotal: 0,
  galleryFilteredTotal: 0,
  galleryHasMore: false,
  selectMode: false,
  selectedPaths: new Set(),
  lastSelectedId: null,
  lightboxItem: null,
  pendingAttachSlot: 'image_start',
};

const $ = (id) => document.getElementById(id);

function loadJson(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function saveJson(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // ignore storage quota errors
  }
}

async function api(path, opts = {}) {
  let res = await fetch(path, opts);
  if (res.status === 503 && !opts.method && (path === 'api/catalog' || path.startsWith('api/models/'))) {
    toast('Waiting for WanGP to start…');
    for (let attempt = 0; attempt < 3 && res.status === 503; attempt++) {
      await new Promise(resolve => setTimeout(resolve, 2000));
      res = await fetch(path, opts);
    }
  }
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const msg = (data && data.detail) || (typeof data === 'string' && data) || `Request failed (${res.status})`;
    throw new Error(msg);
  }
  return data;
}

function toast(message, kind = 'info', actions = []) {
  const stack = $('toast-stack');
  const el = document.createElement('div');
  el.className = `toast ${kind === 'error' ? 'error' : ''}`;
  const removeToast = () => {
    el.remove();
    if (!stack.childElementCount && typeof stack.hidePopover === 'function') {
      try {
        if (stack.matches(':popover-open')) stack.hidePopover();
      } catch {
        // ignore if popover is not open
      }
    }
  };
  const text = document.createElement('span');
  text.textContent = message;
  el.appendChild(text);
  if (actions.length) {
    const row = document.createElement('div');
    row.className = 'toast-actions';
    for (const action of actions) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'small-btn toast-btn';
      btn.textContent = action.label;
      btn.addEventListener('click', () => {
        removeToast();
        action.onClick?.();
      });
      row.appendChild(btn);
    }
    el.appendChild(row);
  }
  stack.appendChild(el);
  if (typeof stack.showPopover === 'function') {
    try {
      if (stack.matches(':popover-open')) stack.hidePopover();
      stack.showPopover();
    } catch {
      // ignore if popover API is unsupported
    }
  }
  const ttl = actions.length ? 6800 : 4200;
  let timer = setTimeout(removeToast, ttl);
  el.addEventListener('mouseenter', () => clearTimeout(timer));
  el.addEventListener('mouseleave', () => {
    clearTimeout(timer);
    timer = setTimeout(removeToast, 2400);
  });
  return el;
}

function openStudioModal({ title, message = '', input = false, placeholder = '', value = '', okLabel = 'Continue', cancelLabel = 'Cancel', danger = false }) {
  const dlg = $('studio-prompt-dialog');
  $('studio-dialog-title').textContent = title;
  const msgEl = $('studio-dialog-message');
  msgEl.textContent = message;
  msgEl.classList.toggle('hidden', !message);
  const inputEl = $('studio-dialog-input');
  inputEl.classList.toggle('hidden', !input);
  inputEl.required = input;
  inputEl.placeholder = placeholder;
  inputEl.value = value;
  const okBtn = $('studio-dialog-ok');
  okBtn.textContent = okLabel;
  okBtn.classList.toggle('danger-btn', danger);
  $('studio-dialog-cancel').textContent = cancelLabel;
  return new Promise((resolve) => {
    let settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      dlg.removeEventListener('cancel', onCancel);
      dlg.removeEventListener('close', onClose);
      $('studio-dialog-form').onsubmit = null;
      $('studio-dialog-cancel').onclick = null;
      if (dlg.open) dlg.close();
      resolve(result);
    };
    const onCancel = (e) => { e.preventDefault(); finish(input ? null : false); };
    const onClose = () => finish(input ? null : false);
    $('studio-dialog-cancel').onclick = () => finish(input ? null : false);
    $('studio-dialog-form').onsubmit = (e) => {
      e.preventDefault();
      finish(input ? inputEl.value : true);
    };
    dlg.addEventListener('cancel', onCancel);
    dlg.addEventListener('close', onClose);
    dlg.showModal();
    if (input) { inputEl.focus(); inputEl.select(); }
    else okBtn.focus();
  });
}
const studioConfirm = (title, message = '', okLabel = 'Continue', danger = false) =>
  openStudioModal({ title, message, okLabel, danger });
const studioPrompt = (title, placeholder = '', value = '', okLabel = 'Save') =>
  openStudioModal({ title, input: true, placeholder, value, okLabel });

// Theme preference
function applyTheme() {
  const theme = localStorage.getItem(STORAGE_THEME) || 'dark';
  document.documentElement.dataset.theme = theme;
  $('theme-toggle').textContent = theme === 'dark' ? 'Dark' : 'Light';
}

$('theme-toggle').addEventListener('click', () => {
  const cur = document.documentElement.dataset.theme;
  const next = cur === 'dark' ? 'light' : 'dark';
  localStorage.setItem(STORAGE_THEME, next);
  applyTheme();
});

// Native <dialog> wiring + light-dismiss fallback when closedBy is unsupported
function setupDialogs() {
  document.querySelectorAll('[data-close-dialog]').forEach((btn) => {
    btn.addEventListener('click', () => $(btn.dataset.closeDialog)?.close());
  });
  for (const dialog of document.querySelectorAll('dialog[closedby="any"]')) {
    dialog.addEventListener('close', () => {
      dialog.returnValue = '';
    });
    if (!('closedBy' in HTMLDialogElement.prototype)) {
      const outside = (e) => {
        const r = dialog.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      let pressedOutside = false;
      dialog.addEventListener('pointerdown', (e) => {
        pressedOutside = outside(e);
      });
      dialog.addEventListener('pointerup', (e) => {
        if (pressedOutside && outside(e)) dialog.close();
      });
    }
  }
}

const tasks = {
  video: [
    ['Text to video', [], ['audio_guide']],
    ['Animate an image', ['image_start'], ['image_end', 'image_refs', 'audio_guide']],
    ['First and last frame', ['image_start', 'image_end'], ['audio_guide']],
    ['Reference to video', ['image_refs'], ['image_start', 'audio_guide']],
    ['Edit a video', ['video_guide'], ['video_mask', 'image_refs', 'audio_guide']],
    ['Outpaint a video', ['video_guide'], ['video_mask', 'image_refs', 'audio_guide']],
    ['Remake a video', ['video_guide', 'image_refs'], ['video_mask', 'audio_guide']],
    ['Extend a video', ['video_source'], ['image_end', 'audio_guide']],
    ['Audio-driven video', ['audio_guide'], ['image_start', 'image_refs']],
  ],
  image: [
    ['Text to image', [], []],
    ...Object.keys(editTasks).map(name => [name, ['image_refs'], []]),
    ['Edit with references', ['image_refs'], []],
    ['AI Upscale', ['image_guide'], []],
    ['Image to image', ['image_guide'], ['image_refs']],
    ['Inpaint', ['image_guide', 'image_mask'], []],
    ['Outpaint image', ['image_guide'], []],
  ],
  audio: [['Music', [], []], ['Sound effects', [], []], ['Audio variation', ['audio_guide'], []], [soundtrackTask, ['video_source'], []]],
  speech: [['Text to speech', [], []], ['Voice reference', ['audio_guide'], []]],
  '3d': [['Image to 3D', ['image_refs'], []], ['Text to 3D', [], []]],
};
const draftFields = ['music-style','audio-duration','audio-strength','image-framing','editor-size','editor-strength','prompt-input', 'neg-prompt-input', 'aspect-select', 'res-tier-select',
  'duration-select', 'duration-custom', 'quality-select', 'seed-input', 'batch-select',
  'extend-keep-frames', 'video-edit-mode', 'video-edit-strength',
  'outpaint-ratio', 'outpaint-anchor', 'outpaint-top', 'outpaint-bottom', 'outpaint-left', 'outpaint-right'];
const mediaMetaCache = new Map();
function seedMediaMeta(item) {
  if (!item?.path) return;
  const prev = mediaMetaCache.get(item.path) || {};
  const next = { ...prev };
  for (const k of ['dimensions', 'duration_s', 'fps', 'frames']) {
    if (item[k] != null) next[k] = item[k];
  }
  if (Object.keys(next).length) mediaMetaCache.set(item.path, next);
}
function formatChipMeta(path) {
  const m = mediaMetaCache.get(path);
  if (!m) return '';
  const parts = [];
  if (m.dimensions) parts.push(m.dimensions);
  if (m.duration_s != null) parts.push(`${Number(m.duration_s).toFixed(1)}s`);
  return parts.join(' · ');
}
async function ensureMediaMeta(path, onReady) {
  if (!path) return null;
  if (mediaMetaCache.has(path)) return mediaMetaCache.get(path);
  mediaMetaCache.set(path, null);
  try {
    const meta = await api('api/media-meta?path=' + encodeURIComponent(path));
    if (meta && Object.keys(meta).length) mediaMetaCache.set(path, meta);
    else mediaMetaCache.delete(path);
    onReady?.(meta);
    return meta;
  } catch {
    mediaMetaCache.delete(path);
    return null;
  }
}
const initial = Object.fromEntries(draftFields.map(id => [id, $(id).value]));
const drafts = loadJson('studio.drafts.v2', {});
const favorites = new Set(loadJson('studio.favorites', []));
let task;
let outpaintMode = 'ratio';
let submitting = false;
let enhancing = false;
let undoEnhancement;
let uploading = 0;

function saveDraft() {
  if (!task) return;
  drafts[task[0]] = {
    audio: audioSnapshot(),
    attachments: state.attachments,
    restored: state.restored,
    referenceMode: state.referenceMode,
    customInstructions, dismissedUnmentioned,
    upscale: isUpscale() ? upscaleValues() : undefined,
    outpaintMode,
    values: Object.fromEntries(draftFields.map(id => [id, $(id).value || $(id).dataset.pending || ''])),
  };
  drafts.last = { mode: state.mode, name: task[0] };
  saveJson('studio.drafts.v2', drafts);
}

function hasInput(slot) {
  const input = state.attachments[slot];
  return slot === 'image_refs' ? input.length > 0 && input.every(item => item.path) : !!input?.path;
}

let customInstructions = false;
function ensureRefUid(ref) {
  if (ref && typeof ref === 'object' && !ref.uid) {
    ref.uid = Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8,"0")).join("");
  }
  return ref;
}

function verifiedRefLimit(model = getActiveModelRecord()) {
  if (!model) return null;
  if (model.capabilities?.single_reference) return 1;
  if (editKind() && model.editor?.route?.includes('V')) return 1;
  if (editKind() && model.editor?.limit && model.editor?.limit_verified !== false) return model.editor.limit;
  if (model.reference_limit != null) return model.reference_limit;
  if (editKind() && model.editor?.limit && model.editor.limit < 16) return model.editor.limit;
  return null;
}

function referenceLimit(model = getActiveModelRecord()) {
  return verifiedRefLimit(model) || model?.editor?.limit || 16;
}

function announceTray(msg) {
  const el = $('tray-live');
  if (!el || !msg) return;
  el.textContent = '';
  requestAnimationFrame(() => { el.textContent = msg; });
}

function isRefPinned(idx, kind = editKind()) {
  if (!kind) return false;
  if (idx === 0) return true;
  if (kind === 'style_transfer' && idx === 1) return true;
  return false;
}

const MENTION_EXCLUDED_TASKS = new Set([
  'Remove Background',
  'Layer Decomposition',
  'Image to 3D',
]);
const MENTION_EDITOR_TASKS = new Set(['AI Edit', 'Style Transfer', 'Character Swap']);
const MENTION_TOKEN_RE = /(^|[^\w@])@Image([1-9]\d*)(?![\w])/g;
let draftRevision = 0;
let dismissedUnmentioned = false;
let mentionPickerState = { open: false, start: 0, end: 0, items: [], index: 0 };

function mentionsEnabledForTask(targetTask = task) {
  if (!targetTask || MENTION_EXCLUDED_TASKS.has(targetTask[0])) return false;
  if (tasks.speech?.some(row => row[0] === targetTask[0])) return false;
  return [...(targetTask[1] || []), ...(targetTask[2] || [])].includes('image_refs');
}

function modelAcceptsRefs(model = getActiveModelRecord(), targetTask = task) {
  const capKey = slotCapKey('image_refs', targetTask);
  return Boolean(model && capKey && model.capabilities?.[capKey]);
}

function mentionsSupportedByModel(model = getActiveModelRecord(), targetTask = task) {
  return mentionsEnabledForTask(targetTask) && modelAcceptsRefs(model, targetTask);
}

function parseMentions(text) {
  const out = [];
  if (!text) return out;
  MENTION_TOKEN_RE.lastIndex = 0;
  let m;
  while ((m = MENTION_TOKEN_RE.exec(text)) !== null) {
    const start = m.index + m[1].length;
    const raw = text.slice(start, MENTION_TOKEN_RE.lastIndex);
    out.push({ index: Number(m[2]), start, end: MENTION_TOKEN_RE.lastIndex, raw });
  }
  return out;
}

function hasMentions(text) {
  return parseMentions(text).length > 0;
}

function resolveMentions(text) {
  if (!text) return text;
  return text.replace(MENTION_TOKEN_RE, (_, lead, num) => `${lead}image ${num}`);
}

function removeToken(token) {
  const clean = text => (text || '').replace(/(?<![\w@])@(?:Missing)?Image\d+\b/g, hit => hit === token ? '' : hit);
  $('prompt-input').value = clean($('prompt-input').value);
  patch.prompts.prompt = clean(patch.prompts.prompt);
  inputsChanged();
}

function mutateRefs(op) {
  const refs = state.attachments.image_refs;
  const input = $('prompt-input');
  const old = structuredClone(refs.map(ensureRefUid));
  const text = input.value;
  const preset = patch.prompts.prompt;
  const mode = customInstructions;
  draftRevision++;
  $('enhance-review').hidden = true;
  if (op.refs) refs.splice(0, refs.length, ...structuredClone(op.refs));
  op.change?.(refs);
  const seen = new Set();
  for (const ref of refs) {
    if (seen.has(ref.uid)) delete ref.uid;
    seen.add(ensureRefUid(ref).uid);
  }
  if (op.type === 'restore') return;
  if (mentionsEnabledForTask()) {
    input.value = remapText(op.text ?? text, op.origin ?? old, refs);
    patch.prompts.prompt = remapText(preset, op.presetOrigin ?? old, refs);
    if (hasMentions(op.text) || (op.presetOrigin && hasMentions(preset))) customInstructions = true;
  } else if (op.text != null) input.value = op.text;
  if (op.type === 'append' && refs.length === 2 && mentionsSupportedByModel() && !loadJson('studio.mentionTip', false)) {
    toast('Type @ to mention a reference, or click its badge.');
    saveJson('studio.mentionTip', true);
  }
  if (op.quiet || op.type === 'append') return;
  const message = op.type === 'replace' ? 'Image ' + (op.index + 1) + ' replaced — mentions now point to the new image'
    : op.type === 'move' ? 'References reordered — mentions updated'
    : 'References updated' + (composePrompt().errors.length ? ' — repair missing mentions' : '');
  const owner = state.attachments;
  const revision = draftRevision;
  const actions = [{label:'Undo', onClick:async () => {
    if (owner !== state.attachments || draftRevision !== revision) return toast('Draft changed. Undo unavailable.');
    if (input.value !== after && !await studioConfirm('Undo reference change', 'Discard later text edits?', 'Undo')) return;
    mutateRefs({type:'restore', refs:old});
    input.value = text;
    patch.prompts.prompt = preset;
    customInstructions = mode;
    inputsChanged();
  }}];
  const after = input.value;
  const token = '@MissingImage' + (op.index + 1);
  if (op.type === 'remove' && composePrompt().errors.includes(token))
    actions.push({label:'Remove @Image' + (op.index + 1) + ' from prompt', onClick:() => {
      if (owner === state.attachments) removeToken(token);
    }});
  toast(message, 'info', actions);
}

function closeMentionPicker() {
  mentionPickerState.open = false;
  const picker = $('mention-picker');
  const input = $('prompt-input');
  if (picker) {
    picker.classList.add('hidden');
    picker.replaceChildren();
  }
  if (input) {
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
  }
}

function insertAtCaret(pos) {
  const input = $('prompt-input');
  const space = input.selectionStart && !/\s/.test(input.value[input.selectionStart-1]) ? ' ' : '';
  input.setRangeText(space + '@', input.selectionStart, input.selectionEnd, 'end');
  input.focus();
  updateMentionPicker();
  if (pos) insertMentionToken(pos);
  else saveDraft();
}

function findMention(pos) {
  const inputs = [$('prompt-input'), document.querySelector('#preset-prompts textarea[aria-label="Preset prompt"]')].filter(Boolean);
  const hits = inputs.flatMap(el => parseMentions(el.value).filter(m => m.index === pos).map(m => ({...m,el})));
  if (!hits.length) return;
  const hit = hits[(findMention.next?.pos === pos ? findMention.next.at : 0) % hits.length];
  findMention.next = {pos, at:hits.indexOf(hit)+1};
  hit.el.focus();
  hit.el.setSelectionRange(hit.start, hit.end);
  hit.el.scrollIntoView({block:'nearest'});
  updateMentionBadgesAndHighlight();
}

function insertMentionToken(pos) {
  const input = $('prompt-input');
  if (!input || !mentionPickerState.open) return;
  const token = `@Image${pos} `;
  const before = input.value.slice(0, mentionPickerState.start);
  const after = input.value.slice(mentionPickerState.end);
  draftRevision++;
  input.value = before + token + after;
  const nextCaret = before.length + token.length;
  input.setSelectionRange(nextCaret, nextCaret);
  customInstructions = true;
  closeMentionPicker();
  saveDraft();
  renderActiveModelBar();
  updateMentionBadgesAndHighlight();
  input.focus();
}

function updateMentionPicker() {
  const input = $('prompt-input');
  const picker = $('mention-picker');
  if (!input || !picker || !mentionsSupportedByModel() || !state.attachments.image_refs.length) {
    closeMentionPicker();
    return;
  }
  const caret = input.selectionStart ?? input.value.length;
  const upto = input.value.slice(0, caret);
  const match = /(^|[\s(\[{"',;:])@([\p{L}\p{N}_.-]*)$/u.exec(upto);
  if (!match) {
    closeMentionPicker();
    return;
  }
  const q = match[2].toLowerCase();
  const candidates = state.attachments.image_refs.map((ref, idx) => {
    const pos = idx + 1;
    const roleLabel = editKind() ? editLabel(idx) : (ref.role || 'Reference');
    const count = parseMentions(composePrompt().raw).filter(m => m.index === pos).length;
    const detail = [ref.label, roleLabel, ref.role !== roleLabel && ref.role, ref.who, ref.name, 'mentioned ×' + count].filter(Boolean).join(' · ');
    return { pos, ref, detail, hay: `image${pos} @image${pos} ${detail}`.toLowerCase() };
  }).filter(item => !q || item.hay.includes(q));
  if (!candidates.length) {
    closeMentionPicker();
    return;
  }
  mentionPickerState = {
    open: true,
    start: caret - match[2].length - 1,
    end: caret,
    items: candidates,
    index: Math.min(mentionPickerState.index || 0, candidates.length - 1),
  };
  picker.replaceChildren();
  candidates.forEach((item, i) => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'mention-opt-' + i;
    btn.className = 'mention-option' + (i === mentionPickerState.index ? ' active' : '');
    btn.setAttribute('role', 'option');
    btn.setAttribute('aria-selected', String(i === mentionPickerState.index));
    if (item.ref.path) {
      const thumb = document.createElement('img');
      thumb.src = 'api/file?path=' + encodeURIComponent(item.ref.path);
      thumb.alt = '';
      btn.append(thumb);
    }
    const textWrap = document.createElement('span');
    textWrap.innerHTML = `<strong>@Image${item.pos}</strong> <span class="muted">${escapeHtml(item.detail)}</span>`;
    btn.append(textWrap);
    btn.addEventListener('mousedown', (e) => {
      e.preventDefault();
      insertMentionToken(item.pos);
    });
    picker.appendChild(btn);
  });
  const footer = document.createElement('small');
  footer.textContent = '↑ ↓ Choose · Enter / Tab Insert · Esc Close';
  picker.append(footer);
  picker.classList.remove('hidden');
  input.setAttribute('aria-expanded', 'true');
  input.setAttribute('aria-activedescendant', 'mention-opt-' + mentionPickerState.index);
}

function updateMentionBadgesAndHighlight() {
  const input = $('prompt-input');
  const statusEl = $('mention-status');
  const container = $('attachment-chips');
  if (!input || !container) return;
  const enabled = mentionsEnabledForTask();
  const modelSupportsRefs = mentionsSupportedByModel();
  const refs = state.attachments.image_refs;
  const composition = composePrompt();
  const mentions = enabled ? parseMentions(composition.raw) : [];
  const counts = new Map();
  if (modelSupportsRefs) {
    for (const m of mentions) counts.set(m.index, (counts.get(m.index) || 0) + 1);
  }
  const selStart = input.selectionStart ?? -1;
  const selEnd = input.selectionEnd ?? -1;
  const focusedInPrompt = document.activeElement === input;
  const activeMentionIdx = (focusedInPrompt && modelSupportsRefs)
    ? parseMentions(input.value).find(m => selStart <= m.end && selEnd >= m.start)?.index || null
    : null;

  refs.forEach((ref, idx) => {
    const card = ref.uid ? container.querySelector(`[data-tray-key="${CSS.escape(ref.uid)}"]`) : null;
    if (!card) return;
    const pos = idx + 1;
    if (activeMentionIdx === pos && !card.classList.contains('mention-active')) {
      const bounds = container.getBoundingClientRect(), box = card.getBoundingClientRect();
      if (box.top < bounds.top || box.bottom > bounds.bottom) container.scrollTop += box.top - bounds.top;
    }
    card.classList.toggle('mention-active', activeMentionIdx === pos);
    const {badge, rm} = card._els;
    if (rm) rm.title = counts.has(pos) ? 'Removing @Image' + pos + ' breaks its mentions' : 'Remove ' + card.slotLabel;
    if (enabled) {
      badge.tabIndex = modelSupportsRefs && ref.path ? 0 : -1;
      badge.setAttribute('role','button');
      badge.title = 'Insert ' + cardName(ref,idx);
      badge.onclick = () => { if (modelSupportsRefs && ref.path) insertAtCaret(pos); };
      badge.onkeydown = e => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); badge.click(); }
      };
    }
    const notesRow = card._els?.notesRow;
    if (notesRow) {
      const existing = notesRow.querySelector('.ref-mention-badge');
      const cnt = counts.get(pos) || 0;
      if (!cnt) existing?.remove();
      if (cnt > 0) {
        const badge = existing || document.createElement('button');
        badge.type = 'button';
        badge.title = 'Find next mention';
        badge.onclick = () => findMention(pos);
        badge.className = 'ref-mention-badge';
        badge.textContent = 'Find · mentioned ×' + cnt;
        if (!existing) notesRow.append(badge);
      }
    }
  });

  const showHint = modelSupportsRefs && refs.length > 0;
  $('mention-hint').hidden = !showHint;
  if (showHint) {
    if (!input.dataset.beforeHint) input.dataset.beforeHint = input.placeholder;
    input.placeholder = 'Describe… type @ to mention a reference';
  } else if (input.dataset.beforeHint) {
    if (input.placeholder.includes('type @')) input.placeholder = input.dataset.beforeHint;
    delete input.dataset.beforeHint;
  }
  if (!statusEl) return;
  if (enabled && mentions.length && !modelSupportsRefs) {
    const tokens = [...new Set(mentions.map(m => `@Image${m.index}`))];
    const modelLabel = getActiveModelRecord()?.name || 'Selected model';
    const text = `Broken mention${mentions.length > 1 ? 's' : ''}: ${modelLabel} does not accept reference images (${tokens.join(', ')} will not be resolved)`;
    const sig = `nomodel|${text}|${tokens.join(',')}`;
    if (statusEl.dataset.sig !== sig) {
      statusEl.dataset.sig = sig;
      statusEl.replaceChildren();
      const msg = document.createElement('span');
      msg.textContent = text;
      statusEl.append(msg);
      for (const token of tokens) {
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'small-btn';
        remove.textContent = 'Remove ' + token;
        remove.onclick = () => removeToken(token);
        statusEl.append(remove);
      }
    }
    statusEl.classList.remove('hidden');
    return;
  }
  const broken = composition.errors;
  const unmentioned = (enabled && mentions.length && !dismissedUnmentioned)
    ? refs.map((r, i) => ({ r, pos: i + 1 })).filter(({ r, pos }) => !isRefPinned(pos - 1) && r.path && !counts.has(pos)).map(({ pos }) => `@Image${pos}`)
    : [];
  if (!broken.length && !unmentioned.length && !counts.size) {
    delete statusEl.dataset.sig;
    statusEl.replaceChildren();
    statusEl.classList.add('hidden');
    return;
  }
  const parts = [];
  if (!broken.length && counts.size) parts.push(counts.size + (counts.size === 1 ? ' reference used' : ' references used') + ' · All mentions linked');
  if (broken.length) parts.push(`Broken mention${broken.length > 1 ? 's' : ''}: ${broken.join(', ')} not attached`);
  if (unmentioned.length) parts.push(`Unmentioned reference${unmentioned.length > 1 ? 's' : ''}: ${unmentioned.join(', ')}`);
  const text = parts.join(' · ');
  const sig = `status|${text}|${broken.join(',')}|${unmentioned.length}`;
  if (statusEl.dataset.sig === sig) {
    statusEl.classList.remove('hidden');
    return;
  }
  statusEl.dataset.sig = sig;
  statusEl.replaceChildren();
  const msg = document.createElement('span');
  msg.textContent = text;
  statusEl.append(msg);
  for (const token of broken) {
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'small-btn';
    remove.textContent = 'Remove ' + token;
    remove.onclick = () => removeToken(token);
    statusEl.append(remove);
  }
  if (!broken.length && unmentioned.length) {
    const dis = document.createElement('button');
    dis.type = 'button';
    dis.className = 'small-btn';
    dis.textContent = 'Dismiss';
    dis.onclick = () => {
      dismissedUnmentioned = true;
      saveDraft();
      updateMentionBadgesAndHighlight();
    };
    statusEl.append(dis);
  }
  statusEl.classList.remove('hidden');
}

function canMoveRefCard(from, to, refs = state.attachments.image_refs, kind = editKind()) {
  if (from < 0 || to < 0 || from >= refs.length || to >= refs.length || from === to) return false;
  if (isRefPinned(from, kind) || isRefPinned(to, kind)) return false;
  return true;
}

function moveReferenceCard(from, to) {
  const refs = state.attachments.image_refs;
  if (!canMoveRefCard(from, to, refs)) return false;
  const hadFirstChange = !editKind() && (from === 0 || to === 0);
  mutateRefs({type:'move', change:list => list.splice(to, 0, list.splice(from, 1)[0])});
  announceTray(`Moved to position ${to + 1}`);
  inputsChanged();
  if (hadFirstChange && $('image-framing')?.value !== 'manual' && task?.[0] === 'Edit with references') {
    toast('Image 1 sets output size and aspect in Match original framing.');
  }
  return true;
}

function addReference(item, replace = null) {
  const refs = state.attachments.image_refs;
  const entry = ensureRefUid({ ...item, uid:null });
  const index = replace ? refs.indexOf(replace) : refs.findIndex(ref => ref.missing);
  if (index >= 0) {
    const prev = refs[index];
    mutateRefs({type:'replace', index, change:list => {
      list[index] = {...entry, uid:prev.uid, role:prev.role, who:prev.who, label:prev.label};
    }});
    announceTray(`Updated ${editKind() ? editLabel(index) : `Image ${index + 1}`}`);
  } else if (refs.length >= referenceLimit()) {
    toast('Reference limit reached. Switch models to add more images.', 'error');
    return false;
  } else {
    mutateRefs({type:'append', change:list => list.push(entry)});
    announceTray(`Added Image ${refs.length}`);
  }
  return true;
}

function modelCompatibility(model) {
  const caps = model.capabilities;
  const missing = [];
  if (!!caps.soundtrack !== (task[0] === soundtrackTask)) missing.push(caps.soundtrack ? 'Use ' + soundtrackTask : 'Requires a video soundtrack processor');
  if (task[0] === 'Text to speech' && model.audio_controls?.sources.every(s => Object.keys(s.slots).length))
    missing.push('Use Voice reference');
  if (task[0] === 'Music' && !caps.music_text) missing.push('Choose a music composer');
  if (task[0] === 'Sound effects' && caps.music) missing.push('Use Music');
  if (editKind() && !caps[editKind()]) missing.push('Does not support ' + task[0]);
  if (task[0] === 'Text to image' && caps.character_swap) missing.push('Use Character Swap');
  if (task[0] === 'Text to 3D' && caps.ref_images) missing.push('Image reconstruction model');
  // ABC is required only for source modes that expose the score slot.
  if (caps.required_file && !model.audio_controls?.sources.some(s => s.slots.custom_guide))
    missing.push('Requires a specialized input file');
  if (caps.remake && !task[1].includes('video_guide')) missing.push('Requires original video');
  if (!task[1].length && caps.text === false) missing.push('Requires media');
  for (const [slot, , label] of CAP_REQUIREMENTS) {
    if (model.audio_controls && audioSlots.includes(slot)) {
      if (['Audio variation','Voice reference'].includes(task[0]) && !caps.audio_drive && slot === 'audio_guide') missing.push('Requires audio input');
      continue;
    }
    const key = slotCapKey(slot);
    if (!(editKind() && slot === 'image_refs') && (task[1].includes(slot) || hasInput(slot)) && !caps[key]) missing.push(key === 'ai_upscale' ? 'No plain control or selected-size reference mode' : 'No ' + label);
  }
  const verifiedLim = verifiedRefLimit(model);
  if (verifiedLim && state.attachments.image_refs.length > verifiedLim) {
    missing.push(verifiedLim === 1
      ? 'This model accepts only 1 image'
      : `Maximum ${verifiedLim} images${editKind() ? ' including original' : ''}`);
  }
  return { compatible: !missing.length, missing };
}

function isModelAvailable(model) {
  return model?.availability?.status === 'available';
}

function availabilityLabel(model) {
  const status = model?.availability?.status;
  if (status === 'available') return 'Installed';
  const size = model?.download_size_bytes > 0 ? formatBytes(model.download_size_bytes) : '';
  if (status === 'partial') return 'Partially installed' + (size ? ' \u00b7 ' + size + ' remaining' : '');
  if (!status || status === 'unknown') return 'Unknown';
  return 'Download needed' + (size ? ' \u00b7 ' + size : '');
}

const visibleDownloads = new Set();
const loadingDownloads = new Set();
const downloadModels = new WeakMap();
const downloadObserver = new IntersectionObserver(entries => {
  for (const {target, isIntersecting} of entries) {
    if (isIntersecting && target.isConnected) visibleDownloads.add(target);
    else visibleDownloads.delete(target);
  }
  loadVisibleDownloads();
});

function resetDownloadObserver() {
  downloadObserver.disconnect();
  visibleDownloads.clear();
}
$('model-picker').addEventListener('close', resetDownloadObserver);

function ensureModelDownloadSize(model) {
  if (!model || !['missing', 'partial'].includes(model.availability?.status)
      || model.download_size_bytes || loadingDownloads.has(model)
      || model.retrySizeAfter > Date.now()) return;
  loadingDownloads.add(model);
  fetchDownloadSize(model);
}

function loadVisibleDownloads() {
  if (!$('model-picker').open) return;
  for (const card of visibleDownloads) {
    if (loadingDownloads.size >= 4) break;
    const model = downloadModels.get(card);
    if (!card.isConnected || !card.closest('details')?.open || loadingDownloads.has(model)
        || model.download_size_bytes || model.retrySizeAfter > Date.now()) continue;
    loadingDownloads.add(model);
    fetchDownloadSize(model);
  }
}

async function fetchDownloadSize(model) {
  try {
    const result = await api('api/models/' + encodeURIComponent(model.model_type) + '/download-size');
    if (result.download_size_bytes > 0) {
      model.download_size_bytes = result.download_size_bytes;
      for (const card of $('model-list').querySelectorAll('.model-card')) {
        if (downloadModels.get(card) === model)
          card.querySelector('.model-badges .badge').textContent = availabilityLabel(model);
      }
      if (state.activeModel === model.model_type) {
        $('active-model-meta').textContent = availabilityLabel(model);
        if (editKind()) renderEditorPanel();
      }
    }
  } catch {
    // A size estimate is optional and must never block selection.
  } finally {
    model.retrySizeAfter = Date.now() + 30000;
    loadingDownloads.delete(model);
    loadVisibleDownloads();
  }
}

function isFastModel(model) {
  return Boolean(
    (model?.accelerated && model.accelerated !== 'none')
    || /turbo|distill|fast|lightning|flash|schnell/i.test(`${model?.model_type || ''} ${model?.name || ''}`),
  );
}

function modelsForMode(mode = state.mode) {
  return state.models.filter(m => m.media_type === mode);
}

function outpaintMethod(caps) {
  if (!caps.image_outpaint) return 'Unsupported';
  if (caps.image_outpaint_native) return 'Native outpaint';
  return caps.image_outpaint_editor ? 'AI editor · Experimental' : 'Masked outpaint';
}

function pickDefaultModel() {
  const candidates = modelsForMode().filter(m => modelCompatibility(m).compatible);
  const remembered = state.lastModelByMode[task[0]];
  if (candidates.some(m => m.model_type === remembered)) return remembered;
  const score = m => 8 * isModelAvailable(m)
    + (task[0] === 'Outpaint image' && !m.capabilities.image_outpaint_editor ? 5 : 0)
    + 3 * (isUpscale() && recommendedUpscaler(m)) + 4 * isFastModel(m) + 2 * favorites.has(m.model_type) + Number(m.availability?.status === 'partial');
  return candidates.sort((a, b) => score(b) - score(a))[0]?.model_type || null;
}

function remapText(text, before, after) {
  return (text || '').replace(MENTION_TOKEN_RE, (_, lead, n) => {
    const uid = before[n - 1]?.uid;
    const pos = uid ? after.findIndex(r => r.uid === uid) : -1;
    return lead + (pos < 0 ? '@MissingImage' + n : '@Image' + (pos + 1));
  });
}

function composePrompt() {
  const authored = $('prompt-input').value;
  const preset = patch.prompts.prompt?.trim() || '';
  const enabled = mentionsEnabledForTask();
  const refs = state.attachments.image_refs;
  const auto = enabled && !customInstructions && (editKind() === 'character_swap' ||
    (editKind() && refs.slice(1).some(r => r.role)));
  const instructions = auto ? buildEditPrompt() : '';
  const raw = [...new Set([instructions, authored.trim(), preset].filter(Boolean))].join(' ');
  const bindings = {};
  const errors = new Set();
  if (enabled) {
    for (const m of parseMentions(raw)) {
      const ref = refs[m.index - 1];
      if (!mentionsSupportedByModel() || !ref?.path || ref.missing) errors.add(m.raw);
      else bindings[m.index] = ensureRefUid(ref).uid;
    }
    for (const token of raw.match(/(?<![\w@])@MissingImage\d+\b/g) || []) errors.add(token);
  }
  return {authored, preset, instructions, raw, bindings, custom:customInstructions,
    errors:[...errors], resolved:enabled && !errors.size ? resolveMentions(raw) : raw};
}

function inputsChanged() {

  saveDraft();
  rememberWork();
  renderPresetPrompts(activeProfile() || defaultProfile);
  const current = getActiveModelRecord();
  if (!current || !modelCompatibility(current).compatible) {
    const next = pickDefaultModel();
    if (next) {
      selectModel(next, { save: false });
      toast('Matched ' + getActiveModelRecord().name);
      return;
    }
  }
  renderAttachmentChips();
  syncVideoEditMode();
  saveDraft();
  renderActiveModelBar();
  renderReadout();
}

function getActiveModelRecord() {
  return state.models.find((m) => m.model_type === state.activeModel) || null;
}

async function selectModel(modelType, { save = true } = {}) {
  state.activeModel = modelType;
  if (save && modelType) {
    state.lastModelByMode[task[0]] = modelType;
    saveJson(STORAGE_MODELS, state.lastModelByMode);
  }
  const tuning = loadJson('studio.tuning.' + modelType, {});
  state.presetId = tuning.presets?.[task[0]] || '';
  state.loras = tuning.byTask?.[task[0]] || tuning.loras || [];
  for (const section of document.querySelectorAll('.inspector-section:not(#queue-section)')) {
    section.classList.add('hidden');
  }
  closeMentionPicker();
  renderActiveModelBar();
  renderAttachmentChips();
  renderTaskControls();

  if (!modelType) {
    schemaRequest++;
    state.loadingProfiles = false;
    renderActiveModelBar();
    return;
  }
  await loadSchema(modelType);
}

const TASK_GROUPS = {
  video: [
    ['Create', ['Text to video', 'Animate an image', 'First and last frame', 'Reference to video']],
    ['Edit & Extend', ['Edit a video', 'Outpaint a video', 'Extend a video', 'Remake a video']],
    ['Audio', ['Audio-driven video']],
  ],
  image: [
    ['Create', ['Text to image']],
    ['AI Edit', ['AI Edit', 'Character Swap', 'Style Transfer', 'Layer Decomposition', 'Remove Background', 'Edit with references']],
    ['Canvas & Upscale', ['AI Upscale', 'Image to image', 'Inpaint', 'Outpaint image']],
  ],
};

let pipelines;
function setMode(mode, name, restoredDraft) {
  pipelines?.leave();
  saveDraft();
  const previousTask = task?.[0];
  if (name === 'Text to audio') name = 'Sound effects';
  task = tasks[mode].find(t => t[0] === name) || tasks[mode][0];
  const options = tasks[mode].filter(t => {
    if (t[0] === 'Music') return modelsForMode(mode).some(m => m.capabilities.music_text);
    if (t[0] === 'Sound effects') return modelsForMode(mode).some(m => !m.capabilities.music && !m.capabilities.soundtrack);
    return true;
  }).filter((t) => t[1].every(slot => {
    const capability = slotCapKey(slot, t);
    return modelsForMode(mode).some(model => model.capabilities[capability]);
  }));
  if (options.length && !options.includes(task)) task = options[0];
  const visible = options.length ? options : [task];
  const groups = TASK_GROUPS[mode];
  if (groups) {
    const used = new Set();
    const nodes = [];
    for (const [groupLabel, names] of groups) {
      const matched = visible.filter(([label]) => names.includes(label));
      if (!matched.length) continue;
      const og = document.createElement('optgroup');
      og.label = groupLabel;
      for (const [label] of matched) {
        used.add(label);
        og.appendChild(new Option(label, label));
      }
      nodes.push(og);
    }
    for (const [label] of visible) {
      if (!used.has(label)) nodes.push(new Option(label, label));
    }
    $('task').replaceChildren(...nodes);
  } else {
    $('task').replaceChildren(...visible.map(([label]) => new Option(label, label)));
  }
  if (previousTask !== task[0] || state.mode !== mode) $('model-search-input').value = '';
  $('task').value = task[0];
  pipelines?.options(mode);
  undoEnhancement = null;
  $('undo-enhance').classList.add('hidden');
  const draft = restoredDraft || drafts[task[0]] || (task[0] === 'Sound effects' ? drafts['Text to audio'] : undefined);
  pendingAudio = draft?.audio;
  audioSource = null;
  state.restored = draft?.restored;
  if (isUpscale()) restoreUpscale(draft?.upscale);
  state.referenceMode = draft?.referenceMode || '';
  outpaintMode = draft?.outpaintMode || 'ratio';
  const size = $('res-tier-select');
  size.querySelector('[data-exact]')?.remove();
  const exact = draft?.values['res-tier-select'];
  if (/^\d+x\d+$/.test(exact)) {
    const option = new Option(exact, exact);
    option.dataset.exact = 'true';
    size.add(option);
  }
  const dur = $('duration-select');
  dur.querySelector('[data-exact]')?.remove();
  const allowAutoDur = matchSourceDurationTask();
  const autoOpt = dur.querySelector('option[value="auto"]');
  if (autoOpt) {
    autoOpt.classList.toggle('hidden', !allowAutoDur);
    autoOpt.disabled = !allowAutoDur;
  }
  const exactDur = draft?.values['duration-select'];
  if (exactDur && ![...dur.options].some(o => o.value === String(exactDur))) {
    const option = new Option(Number(Number(exactDur).toFixed(3)) + 's', String(exactDur));
    option.dataset.exact = 'true';
    dur.add(option);
  }
  draftRevision++;
  dismissedUnmentioned = !!draft?.dismissedUnmentioned;
  customInstructions = !!(draft?.customInstructions ?? draft?.builtPrompt);
  closeMentionPicker();
  state.attachments = structuredClone(draft?.attachments || { image_refs: [] });
  if (!Array.isArray(state.attachments.image_refs)) state.attachments.image_refs = [];
  mutateRefs({type:'restore'});
  for (const id of draftFields) $(id).value = draft?.values[id] ?? initial[id];
  if (allowAutoDur && !draft?.values['duration-select']) dur.value = 'auto';
  else if (!allowAutoDur && dur.value === 'auto') dur.value = '5';

  const editSel = $('video-edit-mode');
  if (draft?.values['video-edit-mode']) editSel.dataset.pending = draft.values['video-edit-mode'];
  else delete editSel.dataset.pending;
  $('neg-prompt-input').classList.toggle('hidden', !$('neg-prompt-input').value);
  $('prompt-input').placeholder = mode === 'speech' ? 'Enter the words to speak…'
    : mode === 'video' ? 'Describe the scene, movement and camera…' : 'Describe what you want to create…';
  state.mode = mode;
  document.querySelectorAll('.mode-tab').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.mode === mode);
  });
  document.querySelectorAll('[data-for-modes]').forEach((el) => {
    const allowed = el.dataset.forModes.split(',');
    el.classList.toggle('hidden', !allowed.includes(mode));
  });
  renderTaskControls();
  saveDraft();
  const nextModel = restoredDraft?.restored.model || pickDefaultModel();
  const prior = getActiveModelRecord();
  if (!restoredDraft && prior?.media_type === mode && nextModel && prior.model_type !== nextModel) {
    const why = modelCompatibility(prior).missing.join(', ') || 'Preferred model for this task';
    toast(`Switched to ${state.models.find(m => m.model_type === nextModel)?.name || nextModel} · ${why}`);
  }
  return selectModel(nextModel, { save: !!restoredDraft });
}

function renderActiveModelBar() {
  const m = getActiveModelRecord();
  const negative = m?.capabilities.negative !== false;
  $('quality-select').disabled = Boolean(['character_swap','matting'].includes(editKind()) || m?.capabilities.fixed_steps || (m?.audio_controls && !currentSchema()?.fields.some(f => f.key === 'num_inference_steps')) || state.presetId ||
    state.overridesByModel[tuningKey()]?.num_inference_steps != null);
  $('quality-select').title = $('quality-select').disabled ? 'Step count set by the model, preset or advanced controls' : '';
  $('neg-toggle-btn').disabled = !negative;
  $('neg-toggle-btn').classList.toggle('hidden', (!!m?.audio_controls || !!m?.capabilities.soundtrack) && !negative);
  if (!negative) $('neg-prompt-input').classList.add('hidden');
  $('neg-prompt-input').disabled = !negative;
  const missing = CAP_REQUIREMENTS.filter(([slot]) => task[1].includes(slot) && !hasInput(slot))
    .map(row => audioSource?.slots[row[0]] ? [row[0],row[1],audioSource.slots[row[0]]] : row);
  if (m && m.capabilities?.ref_needed && task?.[2]?.includes('image_refs') && !hasInput('image_refs')) {
    missing.push(['image_refs', '', 'a reference image']);
  }
  if (m?.audio_controls?.required && !$('music-style').value.trim()) missing.push(['','','voice description']);
  const conflict = m && modelCompatibility(m).missing.join(' · ');
  const missingMask = state.attachments.video_mask?.missing;
  const lost = missingMask || state.attachments.image_refs.some(item => item.missing);
  renderProfileBar();
  const issue = state.loadingProfiles ? 'Reading presets…' : currentSchema() ? profileFailure(activeProfile()) || (missingLora(activeProfile()) ? 'Remove or replace missing LoRAs in Settings.' : '') : '';
  const needsPrompt = task && (!task[1].length || (editKind() === 'ai_edit' && !state.attachments.image_refs.slice(1).some(ref => ref.role))) && !$('prompt-input').value.trim() && !patch.prompts.prompt?.trim();
  const editIssue = editKind() && hasInput('image_refs') && state.attachments.image_refs.length < 2
    ? ({character_swap:'Add a character sheet.',style_transfer:'Add a style reference.'}[editKind()] || '') : '';
  const seconds = state.attachments.video_source?.duration_s;
  const tooShort = task[0] === soundtrackTask && seconds != null && seconds < 1;
  const message = issue || editIssue || (tooShort ? 'Choose a video at least one second long.' : '') || (missingMask ? 'Missing video mask · Replace or remove it.' : lost ? 'Missing reference · Select a replacement or remove the missing slot.' :
    !m ? 'No matching model' : conflict || (missing.length
    ? 'Add ' + missing.map(row => row[2].toLowerCase()).join(' and ')
    : needsPrompt ? 'Write a prompt first' : ''));
  $('attention').textContent = uploading ? 'Uploading…' : message;
  refreshPromptPreview();
  $('instruction-row').hidden = !mentionsEnabledForTask() || !editKind();
  $('instruction-mode').checked = customInstructions;
  $('instruction-label').textContent = customInstructions ? 'Custom instructions · roles are labels only' : 'Automatic instructions';
  syncSongTools();
  $('enhance-btn').disabled = task[0] === soundtrackTask || !!editIssue || (editKind() && (!hasInput('image_refs') || !!conflict)) ||
    enhancing || uploading > 0 || !!issue || lost || !state.schemas.has(state.activeModel) || !!composePrompt().errors.length;
  $('enhance-btn').title = 'Expand your description. Check image relationships after enhancement.';
  updateMentionBadgesAndHighlight();
  $('generate-btn').disabled = Boolean(composePrompt().errors.length || enhancing || submitting || uploading || message || (isUpscale() && !upscaleReady) || !state.schemas.has(state.activeModel));
  $('model-picker-btn').title = m?.description || 'Choose a model';
  $('active-model-name').textContent = m?.name || 'Choose model';
  $('active-model-meta').textContent = m ? availabilityLabel(m) : '';
  if (m) ensureModelDownloadSize(m);
}

let previewTimer, previewRequest = 0;
function refreshPromptPreview() {
  const id = ++previewRequest;
  clearTimeout(previewTimer);
  const matte = editKind() === 'matting';
  $('fixed-prompt').hidden = !matte;
  if (!matte && !$('submitted').open) return;
  const target = matte ? $('fixed-prompt') : $('submitted-text');
  target.textContent = 'Preparing prompt…';
  if (!state.schemas.has(state.activeModel)) return;
  previewTimer = setTimeout(async () => {
    try {
      const c = composePrompt();
      if (c.errors.length) {
        target.textContent = 'Repair ' + c.errors.join(', ') + ' to preview.';
        return;
      }
      const result = await api('api/prompt-preview', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(generationPayload()),
      });
      if (id !== previewRequest) return;
      target.textContent = result.prompt || '(empty prompt)';
      if (matte) return;
      const parts = document.createElement('dl');
      for (const [name, value] of [['Task',result.task],['Reference instructions',c.instructions],
          ['Yours',c.authored],['Preset',c.preset]]) {
        if (!value) continue;
        const label = document.createElement('dt'), body = document.createElement('dd');
        label.textContent = name;
        body.textContent = mentionsEnabledForTask() ? resolveMentions(value) : value;
        parts.append(label, body);
      }
      target.append(parts);
    } catch (error) {
      if (id === previewRequest) target.textContent = error.message;
    }
  }, 180);
}

function effectiveDurationSeconds() {
  const val = $('duration-select').value;
  if (val === 'custom') return Math.max(0.1, parseFloat($('duration-custom').value || '5') || 5);
  if (val === 'auto') return 5;
  return parseFloat(val || '5') || 5;
}

function outputRequest() {
  const taskName = task?.[0] || '';
  const durMode = matchSourceDurationTask() && $('duration-select').value === 'auto' ? 'auto' : 'manual';
  const payload = {
    model_type: state.activeModel,
    task_name: taskName,
    aspect: $('aspect-select').value,
    resolution_tier: $('res-tier-select').value,
    video_length: restoredFrames(),
    duration_s: effectiveDurationSeconds(),
    ...audioRequest(),
    duration_mode: durMode,
  };
  if (taskName === soundtrackTask) {
    const clip = state.attachments.video_source;
    payload.video_source_revision = clip?.revision;
    payload.soundtrack_mode = clip?.soundMode || 'auto';
    payload.soundtrack_volume = clip?.soundVolume ?? 35;
    payload.attachments = {video_source:state.attachments.video_source?.path};
  }
  if (sourceFraming() || matchSourceDurationTask()) {
    if (sourceFraming()) payload.image_framing = $('image-framing').value;
    payload.attachments = {
      image_refs: state.attachments.image_refs.map(r => r.path),
      image_guide: state.attachments.image_guide?.path,
      image_start: state.attachments.image_start?.path,
      video_guide: state.attachments.video_guide?.path,
      video_source: state.attachments.video_source?.path,
    };
  }
  if (editKind()) {
    payload.attachments = {image_refs:state.attachments.image_refs.map(ref => ref.path)};
    payload.edit_size = $('editor-size').value;
    if (getActiveModelRecord()?.editor?.route?.includes('G')) payload.denoising_strength = +$('editor-strength').value;
  }
  if (isUpscale()) {
    payload.attachments = { image_guide: state.attachments.image_guide?.path };
    payload.upscale_scale = upscaleScale();
    payload.upscale_tiled = $('upscale-tiled').checked;
    payload.upscale_detail = $('upscale-detail').value;
    payload.upscale_preserve = preserveKeys.filter(key => $('upscale-' + key).checked);
    if (getActiveModelRecord()?.upscale_route?.includes('G')) payload.denoising_strength = +$('upscale-strength').value;
  }
  if (taskName === 'Outpaint a video' || taskName === 'Outpaint image') {
    payload.video_outpaint_mode = outpaintMode;
    if (outpaintMode === 'ratio') {
      payload.video_outpaint_ratio = $('outpaint-ratio').value;
      payload.video_outpaint_margins = $('outpaint-anchor').value;
    } else {
      const m = ['top', 'bottom', 'left', 'right'].map(side => Math.max(0, parseInt($('outpaint-' + side).value || '0', 10) || 0));
      payload.video_outpaint_margins = m.join(' ');
    }
  }
  return payload;
}

let readoutVersion = 0;
const requestReadout = debounce(async (version, body, fps) => {
  try {
    const result = await api('api/output-size', {method:'POST', headers:{'Content-Type':'application/json'}, body});
    if (version !== readoutVersion) return;
    if (isUpscale()) {
      const tiles = result.count ? ' · ' + result.count + (result.count === 1 ? ' tile at ' : ' tiles at ') + result.tile.join('×') : '';
      const warnings = result.warnings || [];
      $('upscale-size').classList.toggle('warn', warnings.length > 0);
      $('upscale-size').textContent = result.source + ' → ' + result.resolution + tiles +
        (warnings.length ? ' · Warning: ' + warnings.join(' ') : '');
      upscaleReady = true;
      renderActiveModelBar();
      return;
    }
    const parts = [result.source ? result.source + ' → ' + result.resolution + ' target' : result.resolution];
    if (result.adjusted_from) parts.push('Adjusted from ' + result.adjusted_from);
    if (result.video_length) {
      const durSec = (result.video_length / Math.max(1, result.fps || fps)).toFixed(1);
      const lockedNote = result.video_length_locked ? ' (locked)' : '';
      parts.push(`${result.video_length}f @ ${result.fps || fps}fps (${durSec}s)${lockedNote}`);
    }
    if (result.warnings?.length) parts.push(...result.warnings);
    const readout = $('computed-readout');
    readout.classList.toggle('warn', Boolean(result.warnings?.length));
    readout.textContent = parts.join(' · ');
  } catch (err) {
    if (version !== readoutVersion) return;
    const el = $(isUpscale() ? 'upscale-size' : 'computed-readout');
    el.textContent = err.message;
    el.classList.add('warn');
  }
}, 80);

function renderReadout() {
  const version = ++readoutVersion;
  if (isUpscale()) {
    upscaleReady = false;
    $('generate-btn').disabled = true;
    $('upscale-size').classList.remove('warn');
    $('upscale-size').textContent = hasInput('image_guide') ? 'Checking size…' : 'Add a source image.';
    if (!hasInput('image_guide')) return;
    if (!(upscaleScale() > 1 && Number.isFinite(upscaleScale()))) {
      $('upscale-size').textContent = 'Choose a scale above 1×.';
      $('upscale-size').classList.add('warn');
      return;
    }
    const path = state.attachments.image_guide.path;
    if (!upscaleDimensions.has(path)) {
      upscaleDimensions.set(path, null);
      loadImageSize(path).then(dims => {
        upscaleDimensions.set(path, dims);
        if (isUpscale() && $('model-picker').open) renderModelPickerList();
      });
    }
  }
  const model = getActiveModelRecord();
  const readout = $('computed-readout');
  readout.classList.remove('warn');
  readout.textContent = '';
  if (task?.[0] === soundtrackTask) {
    const clip = state.attachments.video_source;
    renderSoundtrack(clip);
    readout.textContent = clip?.path
      ? [clip.dimensions, clip.duration_s && clip.duration_s + ' s', 'Preview before saving'].filter(Boolean).join(' · ')
      : 'Add a video of at least 1 second. The original stays unchanged.';
    return;
  }
  if (model && ['audio','speech'].includes(state.mode)) {
    const slider = model.duration_slider;
    const seconds = $('audio-duration').value;
    readout.textContent = !slider ? 'Length set by model' : !seconds ? 'Default duration' :
      seconds === '0' ? 'Automatic duration' : audioDurationLabel(model) + ' · ' + seconds + ' s';
    return;
  }
  if (!model || !['image','video'].includes(state.mode)) return;
  if (editKind() && !hasInput('image_refs')) return;
  if (sourceFraming() && $('image-framing').value !== 'manual' && !hasInput(task[1][0])) {
    const label = CAP_REQUIREMENTS.find(r => r[0] === task[1][0])?.[2] || 'source media';
    readout.textContent = `Add ${label.toLowerCase()} to match original framing`;
    return;
  }
  const request = outputRequest();
  if (request.video_outpaint_mode === 'margins' || task[0] === 'Outpaint image') {
    const key = state.mode + '_guide';
    request.attachments = { [key]: state.attachments[key]?.path };
  }
  requestReadout(version, JSON.stringify(request), model.fps || 16);
}

const trayCardCache = new Map();

function renderAttachmentChips() {
  renderEditor();
  const container = $('attachment-chips');
  if (task?.[0] === 'Outpaint a video' || task?.[0] === 'Outpaint image') renderOutpaintPreview();
  const model = getActiveModelRecord();
  const caps = model?.capabilities || {};
  const recovery = state.restored?.source;
  const acceptsRefs = Boolean(task && [...task[1], ...task[2]].includes('image_refs'));
  $('recover-references').classList.toggle('hidden', !acceptsRefs);
  $('save-references').classList.toggle('hidden', !recovery);
  $('save-set').disabled = !hasInput('image_refs') || uploading > 0 || (editKind() === 'character_swap' && state.attachments.image_refs.length < 2);
  $('save-references').disabled = !hasInput('image_refs') || !caps.ref_images || uploading > 0;

  const refs = state.attachments.image_refs;
  refs.forEach(ensureRefUid);
  const vLimit = verifiedRefLimit(model);
  const capLim = referenceLimit(model);
  const head = $('ref-tray-head');
  const titleEl = $('ref-tray-title');
  const countEl = $('ref-tray-count');
  const singleSlots = task ? [...task[1], ...task[2]].filter(s => s !== 'image_refs' && s !== 'image_mask' && s !== 'video_mask') : [];
  if (acceptsRefs) {
    head.classList.remove('hidden');
    titleEl.textContent = editKind() ? 'Images' : 'References';
    if (editKind()) {
      countEl.textContent = vLimit
        ? `${refs.length} of ${vLimit} ${vLimit === 1 ? 'image' : 'images'} including the original`
        : `${refs.length} ${refs.length === 1 ? 'image' : 'images'} including the original`;
    } else {
      countEl.textContent = vLimit
        ? `${refs.length} of ${vLimit} reference${vLimit === 1 ? '' : 's'}`
        : `${refs.length} reference${refs.length === 1 ? '' : 's'}`;
    }
    if (!vLimit) countEl.textContent += ' · Studio limit ' + capLim + ' (model limit unknown)';
  } else if (singleSlots.length) {
    head.classList.remove('hidden');
    titleEl.textContent = 'Inputs';
    const filledCount = singleSlots.filter(s => hasInput(s)).length;
    countEl.textContent = filledCount ? `${filledCount} attached` : '';
  } else {
    head.classList.add('hidden');
  }

  $('ref-tools').hidden = !acceptsRefs;
  $('ref-empty').hidden = !acceptsRefs || !!refs.length;
  $('ref-empty').textContent = 'Drop, paste or add images.' + (mentionsSupportedByModel() ? ' Type @ to mention one.' : '');
  $('add-files').disabled = refs.length >= capLim && !refs.some(r=>r.missing);
  const activeFocus = container.contains(document.activeElement) ? document.activeElement : null;
  const focusCardKey = activeFocus?.closest('[data-tray-key]')?.dataset.trayKey || null;
  const focusRole = activeFocus?.dataset.ctrl || null;
  const nextChildren = [];
  const usedKeys = new Set();

  const buildSingleMaskOverlay = (maskSlot, label) => {
    if (!task) return null;
    const supported = task[1].includes(maskSlot) || (task[2].includes(maskSlot) && (maskSlot !== 'video_mask' || caps.video_mask));
    const maskObj = state.attachments[maskSlot];
    if (!supported && !maskObj) return null;
    const maskCapKey = slotCapKey(maskSlot);
    const maskIgnored = Boolean(model && !caps[maskCapKey]);
    const bar = document.createElement('div');
    bar.className = 'ref-mask-overlay' + (maskObj?.missing ? ' missing' : '') + (maskIgnored ? ' ignored' : '');
    const status = document.createElement('span');
    status.textContent = maskObj?.missing
      ? `Missing ${label.toLowerCase()}`
      : maskObj?.path ? `${label}: ${maskObj.name}` : `No ${label.toLowerCase()}`;
    bar.append(status);
    if (maskIgnored) {
      const ig = document.createElement('span');
      ig.className = 'badge warn';
      ig.textContent = 'Ignored';
      bar.append(ig);
    }
    if (maskSlot === 'image_mask') {
      const paint = document.createElement('button');
      paint.type = 'button';
      paint.className = 'small-btn';
      paint.textContent = maskObj?.path ? 'Repaint' : 'Paint mask';
      paint.onclick = (e) => { e.stopPropagation(); openMaskPainter(); };
      bar.append(paint);
    }
    const up = document.createElement('button');
    up.type = 'button';
    up.className = 'small-btn';
    up.dataset.attachSlot = maskSlot;
    up.textContent = maskObj?.missing ? 'Replace' : maskObj?.path ? '↺' : '+ Mask';
    up.title = maskObj?.missing ? `Choose ${label}` : `Upload ${label}`;
    up.onclick = (e) => {
      e.stopPropagation();
      state.pendingReplacement = maskObj?.missing ? maskObj : null;
      chooseAttachment(maskSlot);
    };
    bar.append(up);
    if (maskObj) {
      const rm = document.createElement('button');
      rm.type = 'button';
      rm.className = 'small-btn';
      rm.setAttribute('aria-label', `Remove ${label}`);
      rm.textContent = '×';
      rm.onclick = (e) => {
        e.stopPropagation();
        state.attachments[maskSlot] = null;
        inputsChanged();
      };
      bar.append(rm);
    }
    return bar;
  };

  const makeAddTile = (slot, title, required = false, disabled = false, hint = '') => {
    const tile = document.createElement('button');
    tile.type = 'button';
    tile.className = 'ref-add-tile' + (required ? ' required' : '');
    tile.dataset.attachSlot = slot;
    tile.textContent = title;
    tile.disabled = Boolean(disabled);
    if (hint) tile.title = hint;
    tile.onclick = () => {
      state.pendingReplacement = null;
      chooseAttachment(slot);
    };
    return tile;
  };

  const createOrReuseCard = ({ key, label, slot, capKey, fileObj, idx = -1, onRemove }) => {
    usedKeys.add(key);
    const kind = editKind();
    const isRef = slot === 'image_refs';
    const isMedia = slot.startsWith('video') || slot.startsWith('audio_guide');
    const signature = [slot, fileObj.path || '', fileObj.missing ? '1' : '0', kind || '', isMedia ? 'm' : 'i'].join('|');
    let card = trayCardCache.get(key);
    if (!card || card._sig !== signature || card.attachment !== fileObj) {
      card = document.createElement('div');
      card._sig = signature;
      card.dataset.trayKey = key;
      card.setAttribute('role', 'listitem');
      card.tabIndex = 0;
      card.className = 'attach-chip visual ref-card';
      if (fileObj.missing || slot === 'custom_guide') {
        if (fileObj.missing) card.classList.add('missing');
        const headRow = document.createElement('div');
        headRow.className = 'ref-card-head';
        const badge = document.createElement('span');
        badge.className = 'ref-badge';
        const act = document.createElement('div');
        act.className = 'ref-card-actions';
        const rm = document.createElement('button');
        rm.type = 'button';
        rm.dataset.ctrl = 'remove';
        rm.textContent = '×';
        act.append(rm);
        headRow.append(badge, act);
        const rep = document.createElement('button');
        rep.type = 'button';
        rep.className = 'small-btn';
        rep.dataset.ctrl = 'replace';
        const nameEl = document.createElement('span');
        nameEl.className = 'chip-meta';
        nameEl.textContent = fileObj.name || '';
        card.append(headRow, rep, nameEl);
        card._els = { badge, rm, rep, nameEl };
      } else if (slot.startsWith('audio_guide')) {
        card.classList.add('visual-audio');
        const url = 'api/file?path=' + encodeURIComponent(fileObj.path);
        const headRow = document.createElement('div');
        headRow.className = 'ref-card-head';
        const badge = document.createElement('span');
        badge.className = 'ref-badge';
        const act = document.createElement('div');
        act.className = 'ref-card-actions';
        const swap = document.createElement('button');
        swap.type = 'button';
        swap.dataset.ctrl = 'replace';
        swap.textContent = '↺';
        const rm = document.createElement('button');
        rm.type = 'button';
        rm.dataset.ctrl = 'remove';
        rm.textContent = '×';
        act.append(swap, rm);
        headRow.append(badge, act);
        const box = document.createElement('div');
        box.className = 'ref-media-box';
        box.style.height = 'auto';
        box.style.background = 'transparent';
        const audio = document.createElement('audio');
        audio.controls = true;
        audio.preload = 'none';
        audio.src = url;
        audio.onerror = () => {
          if (!card.isConnected) return;
          fileObj.missing = true;
          delete fileObj.path;
          renderAttachmentChips();
          renderActiveModelBar();
          saveDraft();
        };
        box.append(audio);
        const metaEl = document.createElement('span');
        metaEl.className = 'chip-meta';
        card.append(headRow, box, metaEl);
        card._els = { badge, swap, rm, metaEl, notesRow: null };
      } else {
        const url = 'api/file?path=' + encodeURIComponent(fileObj.path);
        const headRow = document.createElement('div');
        headRow.className = 'ref-card-head';
        const drag = document.createElement('button');
        drag.type = 'button';
        drag.className = 'ref-drag-handle';
        drag.draggable = true;
        drag.textContent = '⋮⋮';
        drag.title = 'Drag to reorder';
        drag.setAttribute('aria-label', 'Drag to reorder');
        const badge = document.createElement('span');
        badge.className = 'ref-badge';
        const act = document.createElement('div');
        act.className = 'ref-card-actions';
        const left = document.createElement('button');
        left.type = 'button';
        left.dataset.ctrl = 'left';
        left.textContent = '←';
        const right = document.createElement('button');
        right.type = 'button';
        right.dataset.ctrl = 'right';
        right.textContent = '→';
        const swap = document.createElement('button');
        swap.type = 'button';
        swap.dataset.ctrl = 'replace';
        swap.textContent = '↺';
        const rm = document.createElement('button');
        rm.type = 'button';
        rm.dataset.ctrl = 'remove';
        rm.textContent = '×';
        act.append(left, right, swap, rm);
        headRow.append(drag, badge, act);

        const box = document.createElement('div');
        box.className = 'ref-media-box';
        if (slot.startsWith('video')) {
          const video = document.createElement('video');
          video.src = url;
          video.muted = true;
          video.loop = true;
          video.playsInline = true;
          video.preload = 'none';
          video.tabIndex = 0;
          video.setAttribute('role', 'button');
          video.addEventListener('mouseenter', () => video.play().catch(() => {}));
          video.addEventListener('mouseleave', () => { video.pause(); video.currentTime = 0; });
          video.onclick = () => openRefPreview('video', url, `${card.slotLabel}: ${fileObj.name}`);
          video.onkeydown = e => { if (e.key === 'Enter') video.click(); };
          video.onerror = () => {
            if (!card.isConnected) return;
            fileObj.missing = true;
            delete fileObj.path;
            renderAttachmentChips();
            renderActiveModelBar();
            saveDraft();
          };
          box.append(video);
        } else {
          const img = document.createElement('img');
          img.src = url;
          img.loading = 'lazy';
          img.draggable = false;
          img.alt = label;
          img.tabIndex = 0;
          img.setAttribute('role', 'button');
          img.onclick = () => openRefPreview('image', url, `${card.slotLabel}: ${fileObj.name}`);
          img.onkeydown = e => { if (e.key === 'Enter') img.click(); };
          img.onload = () => {
            if (!card.isConnected) return;
            const bad = editKind() === 'character_swap' && state.attachments.image_refs.indexOf(card.attachment) > 0
              && img.naturalHeight > 0 && Math.abs(img.naturalWidth / img.naturalHeight - 1.5) > 0.06;
            if (Boolean(card._badSwapRatio) !== bad) {
              card._badSwapRatio = bad;
              renderAttachmentChips();
            }
          };
          img.onerror = () => {
            if (!card.isConnected) return;
            fileObj.missing = true;
            delete fileObj.path;
            renderAttachmentChips();
            renderActiveModelBar();
            saveDraft();
          };
          box.append(img);
        }
        const metaEl = document.createElement('span');
        metaEl.className = 'chip-meta';
        const notesRow = document.createElement('div');
        notesRow.className = 'ref-card-notes';
        let fieldEl = null;
        if (isRef && (kind === 'character_swap')) {
          fieldEl = document.createElement('input');
          fieldEl.type = 'text';
          fieldEl.className = 'ref-field';
          fieldEl.placeholder = 'Who to replace…';
          fieldEl.value = fileObj.who || '';
          fieldEl.setAttribute('aria-label', 'Who to replace');
          fieldEl.oninput = () => { fileObj.who = fieldEl.value; saveDraft(); rememberWork(); renderActiveModelBar(); };
        } else if (isRef && mentionsEnabledForTask()) {
          fieldEl = document.createElement('select');
          fieldEl.className = 'ref-field';
          fieldEl.setAttribute('aria-label', 'Reference role');
          for (const value of ['visual reference', 'character', 'style', 'background', 'object']) {
            fieldEl.add(new Option(value, value));
          }
          fieldEl.value = fileObj.role || 'visual reference';
          fieldEl.onchange = () => { fileObj.role = fieldEl.value; saveDraft(); rememberWork(); renderAttachmentChips(); renderActiveModelBar(); };
        }
        card.append(headRow, box, metaEl, notesRow);
        if (fieldEl) {
          const name = document.createElement('input');
          name.className = 'ref-field ref-label';
          name.maxLength = 80;
          name.placeholder = 'Label (optional)';
          name.setAttribute('aria-label', 'Reference label');
          name.value = fileObj.label || '';
          name.oninput = () => {
            fileObj.label = name.value;
            saveDraft();
            rememberWork();
            badge.textContent = cardName(fileObj, state.attachments.image_refs.indexOf(fileObj));
          };
          card.append(name, fieldEl);
        }
        card._els = { drag, badge, left, right, swap, rm, metaEl, notesRow, fieldEl, box };

        drag.addEventListener('dragstart', e => {
          const curIdx = state.attachments.image_refs.indexOf(card.attachment);
          if (curIdx < 0 || isRefPinned(curIdx)) { e.preventDefault(); return; }
          e.dataTransfer.setData('application/x-studio-index', String(curIdx));
          e.dataTransfer.effectAllowed = 'move';
        });
        card.addEventListener('keydown', e => {
          if (e.altKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight') && card.slotName === 'image_refs') {
            e.preventDefault();
            const curIdx = state.attachments.image_refs.indexOf(card.attachment);
            moveReferenceCard(curIdx, curIdx + (e.key === 'ArrowLeft' ? -1 : 1));
          }
        });
      }

      card.addEventListener('dragover', e => {
        const dt = e.dataTransfer;
        if (!dt) return;
        const isReorder = dt.types.includes('application/x-studio-index');
        const isExternal = dt.types.includes('Files') || dt.types.includes('application/x-studio-gallery');
        if (!isReorder && !isExternal) return;
        e.preventDefault();
        e.stopPropagation();
        container.classList.remove('drop-append');
        card.classList.remove('drop-replace', 'drop-insert-before', 'drop-insert-after');
        if (isReorder) {
          const curIdx = state.attachments.image_refs.indexOf(card.attachment);
          if (card.slotName !== 'image_refs' || curIdx < 0 || isRefPinned(curIdx)) return;
          const rect = card.getBoundingClientRect();
          const after = e.clientX >= rect.left + rect.width / 2;
          card.dataset.insertAfter = after ? '1' : '';
          card.classList.add(after ? 'drop-insert-after' : 'drop-insert-before');
        } else {
          card.dataset.dropHint = `Replace ${card.slotLabel}`;
          card.classList.add('drop-replace');
        }
      });
      card.addEventListener('dragleave', e => {
        if (!card.contains(e.relatedTarget)) {
          card.classList.remove('drop-replace', 'drop-insert-before', 'drop-insert-after');
        }
      });
      card.addEventListener('drop', e => {
        card.classList.remove('drop-replace', 'drop-insert-before', 'drop-insert-after');
        const dt = e.dataTransfer;
        if (!dt) return;
        const isReorder = dt.types.includes('application/x-studio-index');
        const isGallery = dt.types.includes('application/x-studio-gallery');
        const isFiles = dt.types.includes('Files');
        if (!isReorder && !isGallery && !isFiles) return;
        e.preventDefault();
        e.stopPropagation();
        $('composer-dock').classList.remove('drag-over');
        if (isReorder) {
          const from = Number(dt.getData('application/x-studio-index'));
          const to = state.attachments.image_refs.indexOf(card.attachment);
          const after = card.dataset.insertAfter === '1';
          const dest = after ? to + 1 : to;
          const finalTo = from < dest ? dest - 1 : dest;
          moveReferenceCard(from, finalTo);
        } else if (isGallery) {
          const gPath = dt.getData('application/x-studio-gallery');
          const item = state.gallery.find(media => media.path === gPath);
          if (item) receiveMedia(null, item, card.slotName, card.attachment);
        } else if (isFiles) {
          const dropped = dt.files?.[0];
          if (dropped) receiveMedia(dropped, null, card.slotName, card.attachment);
        }
      });
      trayCardCache.set(key, card);
    }

    card.slotName = slot;
    card.slotLabel = label;
    card.attachment = fileObj;
    const ignored = Boolean(model && !caps[capKey]);
    const overLimit = Boolean(isRef && vLimit && idx >= vLimit);
    card.classList.toggle('ignored', ignored);
    card.classList.toggle('over-limit', overLimit);

    const els = card._els;
    const badgeText = isRef && mentionsEnabledForTask() ? cardName(fileObj, idx) : label;
    els.badge.textContent = badgeText;
    els.badge.title = badgeText;
    if (els.rm) {
      els.rm.setAttribute('aria-label', `Remove ${label}`);
      els.rm.onclick = (e) => { e.stopPropagation(); onRemove(); };
    }
    if (fileObj.missing || slot === 'custom_guide') {
      els.rep.textContent = !fileObj.missing ? 'Replace score' : isRef && !kind ? `Missing Image ${idx + 1}` : `Missing ${label}`;
      els.rep.title = 'Choose replacement';
      els.rep.onclick = () => { state.pendingReplacement = fileObj; chooseAttachment(slot); };
      els.nameEl.textContent = fileObj.name || '';
      return card;
    }

    if (els.swap) {
      els.swap.title = 'Replace ' + label;
      els.swap.setAttribute('aria-label', 'Replace ' + label);
      els.swap.onclick = (e) => { e.stopPropagation(); state.pendingReplacement = fileObj; chooseAttachment(slot); };
    }
    if (isMedia && !mediaMetaCache.has(fileObj.path)) {
      seedMediaMeta(fileObj);
      ensureMediaMeta(fileObj.path, () => { if (card.isConnected) renderAttachmentChips(); });
    }
    const metaText = formatChipMeta(fileObj.path);
    els.metaEl.textContent = isRef ? fileObj.name : metaText || fileObj.name;
    card.title = [fileObj.name, metaText].filter(Boolean).join(' · ');

    if (els.drag) {
      const pinned = !isRef || isRefPinned(idx, kind);
      els.drag.classList.toggle('hidden', pinned);
      els.left.classList.toggle('hidden', !isRef || pinned);
      els.right.classList.toggle('hidden', !isRef || pinned);
      if (isRef && !pinned) {
        els.left.disabled = !canMoveRefCard(idx, idx - 1, refs, kind);
        els.right.disabled = !canMoveRefCard(idx, idx + 1, refs, kind);
        els.left.title = 'Move left (Alt+←)';
        els.right.title = 'Move right (Alt+→)';
        els.left.setAttribute('aria-label', `Move ${label} left`);
        els.right.setAttribute('aria-label', `Move ${label} right`);
        els.left.onclick = (e) => { e.stopPropagation(); moveReferenceCard(refs.indexOf(fileObj), refs.indexOf(fileObj) - 1); };
        els.right.onclick = (e) => { e.stopPropagation(); moveReferenceCard(refs.indexOf(fileObj), refs.indexOf(fileObj) + 1); };
      }
    }
    if (els.fieldEl) {
      const hideField = !isRef || (kind && idx === 0) || (kind === 'style_transfer' && idx === 1);
      els.fieldEl.classList.toggle('hidden', hideField);
      if (!hideField) {
        if (kind === 'character_swap' && els.fieldEl.value !== (fileObj.who || '')) els.fieldEl.value = fileObj.who || '';
        else if (kind !== 'character_swap' && els.fieldEl.value !== (fileObj.role || 'visual reference')) els.fieldEl.value = fileObj.role || 'visual reference';
      }
    }
    if (els.notesRow) {
      els.notesRow.replaceChildren();
      if (isRef && isRefPinned(idx, kind)) {
        const pin = document.createElement('small');
        pin.textContent = editLabel(idx) + ' — always Image ' + (idx + 1);
        els.notesRow.append(pin);
      }
      if (ignored) {
        const ig = document.createElement('span');
        ig.className = 'badge warn';
        ig.textContent = 'Ignored';
        els.notesRow.append(ig);
      }
      if (overLimit) {
        const ol = document.createElement('span');
        ol.className = 'badge warn';
        ol.textContent = 'Over limit';
        els.notesRow.append(ol);
      }
      if (card._badSwapRatio) {
        const sr = document.createElement('span');
        sr.className = 'badge warn';
        sr.textContent = 'Check 3:2';
        sr.title = 'Expected 3:2 sheet layout (e.g. 1536x1024)';
        els.notesRow.append(sr);
      }
      if (slot.startsWith('video') && metaText) {
        const durBadge = document.createElement('span');
        durBadge.className = 'badge';
        durBadge.textContent = metaText;
        els.notesRow.append(durBadge);
      }
    }
    card.querySelector('.ref-mask-overlay')?.remove();
    if (slot === 'image_guide') {
      const overlay = buildSingleMaskOverlay('image_mask', 'Mask');
      if (overlay) card.append(overlay);
    } else if (slot === 'video_guide') {
      const overlay = buildSingleMaskOverlay('video_mask', 'Video mask');
      if (overlay) card.append(overlay);
    }
    return card;
  };

  for (const [slot, , fallback] of CAP_REQUIREMENTS) {
    const label = audioSource?.slots[slot] || fallback;
    if (slot === 'image_refs' || slot === 'image_mask' || slot === 'video_mask') continue;
    const allowed = task && (task[1].includes(slot) || task[2].includes(slot));
    if (!allowed) continue;
    const capKey = slotCapKey(slot);
    if (state.attachments[slot]) {
      nextChildren.push(createOrReuseCard({
        key: `slot:${slot}`,
        label,
        slot,
        capKey,
        fileObj: state.attachments[slot],
        onRemove: () => {
          state.attachments[slot] = null;
          if (slot === 'image_guide') state.attachments.image_mask = null;
          if (slot === 'video_guide') state.attachments.video_mask = null;
          announceTray(`Removed ${label}`);
          inputsChanged();
        },
      }));
    } else {
      nextChildren.push(makeAddTile(slot, `+ ${label}`, task[1].includes(slot)));
    }
  }

  // If a task supports mask without guide attached yet, still expose its slot tile.
  if (!state.attachments.image_guide && task && (task[1].includes('image_mask') || task[2].includes('image_mask')) && !task[1].includes('image_guide')) {
    const m = state.attachments.image_mask;
    if (m) nextChildren.push(createOrReuseCard({ key: 'slot:image_mask', label: 'Mask', slot: 'image_mask', capKey: 'inpaint', fileObj: m, onRemove: () => { state.attachments.image_mask = null; inputsChanged(); } }));
    else nextChildren.push(makeAddTile('image_mask', '+ Mask', task[1].includes('image_mask')));
  }
  if (!state.attachments.video_guide && task && task[2].includes('video_mask') && caps.video_mask) {
    const vm = state.attachments.video_mask;
    if (vm) nextChildren.push(createOrReuseCard({ key: 'slot:video_mask', label: 'Video mask', slot: 'video_mask', capKey: 'video_mask', fileObj: vm, onRemove: () => { state.attachments.video_mask = null; inputsChanged(); } }));
  }

  if (acceptsRefs) {
    refs.forEach((fileObj, idx) => {
      const label = editKind() ? editLabel(idx) : `Image ${idx + 1}`;
      nextChildren.push(createOrReuseCard({
        key: fileObj.uid,
        label,
        slot: 'image_refs',
        capKey: slotCapKey('image_refs'),
        fileObj,
        idx,
        onRemove: () => {
          mutateRefs({type:'remove', index:idx, change:list => {
            if (editKind() && idx < (editKind() === 'style_transfer' ? 2 : 1) && list.length > idx + 1)
              list[idx] = {missing:true, name:editLabel(idx)};
            else list.splice(idx, 1);
          }});
          announceTray('Removed Image ' + (idx + 1));
          inputsChanged();
        },
      }));
    });
    const atLimit = refs.length >= capLim && !refs.some(ref => ref.missing);
    const kind = editKind();
    const addLabel = !kind ? '+ Reference'
      : !refs.length ? '+ Original picture'
      : kind === 'character_swap' ? '+ Character sheet'
      : (kind === 'style_transfer' && refs.length === 1) ? '+ Style image'
      : '+ Reference';
    nextChildren.push(makeAddTile(
      'image_refs',
      atLimit ? `Limit (${capLim}/${capLim})` : addLabel,
      task[1].includes('image_refs') && !refs.length,
      atLimit,
      atLimit ? 'Reference limit reached for this model' : 'Click or drop images to append',
    ));
  }

  for (const key of [...trayCardCache.keys()]) {
    if (!usedKeys.has(key)) trayCardCache.delete(key);
  }
  const activeChildIdx = activeFocus
    ? [...container.children].indexOf(activeFocus.closest('.ref-card, .ref-add-tile'))
    : -1;
  container.replaceChildren(...nextChildren);
  if (focusCardKey && !activeFocus?.isConnected) {
    const sameCard = container.querySelector(`[data-tray-key="${CSS.escape(focusCardKey)}"]`);
    const neighborCard = !sameCard && activeChildIdx >= 0
      ? (container.children[Math.min(activeChildIdx, container.children.length - 1)] || null)
      : null;
    const host = sameCard || neighborCard;
    const targetCtrl = host && focusRole ? (host.querySelector(`[data-ctrl="${focusRole}"]`) || host) : host;
    (targetCtrl || container.querySelector('[data-attach-slot]') || container)?.focus();
  }
  if (typeof updateMentionBadgesAndHighlight === 'function') updateMentionBadgesAndHighlight();
}

function inactiveAudioSetting(key) {
  if (state.mode === 'audio' && ['inpaint_start_seconds','inpaint_end_seconds'].includes(key))
    return audioSource?.code !== 'AI';
  if (!getActiveModelRecord()?.audio_controls) return false;
  const cache = $('t3-skip_steps_cache_type')?.value;
  return (key === 'skip_steps_multiplier' && cache !== 'first_block') ||
    (key === 'skip_steps_start_step_perc' && !cache);
}

function filterSettings() {
  const query = $('settings-search').value.trim().toLowerCase();
  const changed = $('settings-modified').checked;
  const box = $('tier3-fields');
  let count = 0;
  for (const field of box.querySelectorAll('.tier3-field')) {
    const show = !inactiveAudioSetting(field.dataset.key) && (!changed || field.classList.contains('modified')) && field.dataset.search.includes(query);
    field.classList.toggle('hidden', !show);
    if (show) count++;
  }
  const details = box.querySelector('details');
  if (details) {
    const matches = details.querySelectorAll('.tier3-field:not(.hidden)').length;
    details.classList.toggle('hidden', !matches);
    if (query || changed) details.open = true;
    details.querySelector('summary').textContent = `Advanced settings (${matches})`;
  }
  $('settings-matches').textContent = query || changed ? (count ? count + ' found' : 'No matching settings') : '';
}
$('settings-search').oninput = $('settings-modified').onchange = filterSettings;

function renderInspectorModel(schema) {
  $('tier3-model-label').textContent = schema.name || schema.model_type;

  const profile = activeProfile() || defaultProfile;
  const locked = profile.inherited || profile.files;
  renderInherited(profile);
  renderPresetPrompts(profile);

  // LoRAs
  const loraBox = $('lora-box');
  const loraSel = $('lora-select');
  loraSel.innerHTML = '';
  const supportsLora = Boolean(schema.capabilities?.loras);
  loraBox.classList.toggle('hidden', !supportsLora);
  if (supportsLora) {
    const available = schema.loras || [];
    $('lora-support-note').textContent = available.length ? `${available.length} available` : 'None installed';
    for (const name of available) {
      const opt = document.createElement('option');
      opt.value = name;
      opt.textContent = name + (locked.some(f => f.file === name) ? ' (preset)' : '');
      loraSel.appendChild(opt);
    }
    $('lora-add-btn').disabled = available.length === 0;
  }
  renderActiveLoras();

  // Tier 3 model-specific fields with per-model memory
  const CORE_FIELDS = new Set([
    'num_inference_steps', 'guidance_scale', 'denoising_strength',
    'flow_shift', 'seed', 'frames_per_second',
  ]);
  const overrides = state.overridesByModel[tuningKey()] || {};
  const container = $('tier3-fields');
  container.innerHTML = '';
  const fields = (schema.fields || []).filter(field => !sliderOwns(field.key));
  if (!fields.length) {
    container.innerHTML = '<p class="muted">No additional engine settings exposed for this model.</p>';
  }
  const hasCore = fields.some(f => CORE_FIELDS.has(f.key));
  const coreFields = hasCore ? fields.filter(f => CORE_FIELDS.has(f.key)) : fields.slice(0, 3);
  const advFields = hasCore ? fields.filter(f => !CORE_FIELDS.has(f.key)) : fields.slice(3);

  const renderField = (field, targetParent) => {
    const hasOverride = Object.prototype.hasOwnProperty.call(overrides, field.key);
    const base = Object.hasOwn(profile.values,field.key) ? profile.values[field.key] : field.default;
    const val = hasOverride ? overrides[field.key] : base;
    const wrap = document.createElement('div');
    wrap.dataset.key = field.key;
    wrap.dataset.search = [field.key, field.label, field.description].join(' ').toLowerCase();
    wrap.className = `tier3-field ${hasOverride ? 'modified' : ''}`;
    const head = document.createElement('div');
    head.className = 'tier3-head';
    head.innerHTML = `<label class="field-label" for="t3-${field.key}">${escapeHtml(field.label || field.key)}</label>` +
      (Object.hasOwn(profile.values,field.key) ? '<span class="badge delta">Preset</span>' : '') +
      (field.custom ? '<span class="badge">Custom</span>' : '');
    const undo = document.createElement('button');
    undo.className = 'small-btn field-undo';
    undo.textContent = 'Override · Reset to ' + fmt(base);
    undo.onclick = () => {
      delete state.overridesByModel[tuningKey()][field.key];
      saveJson(STORAGE_OVERRIDES,state.overridesByModel);
      renderInspectorModel(schema); renderActiveModelBar();
    };
    head.append(undo);
    wrap.appendChild(head);

    let input;
    if (Array.isArray(field.choices) && field.choices.length) {
      input = document.createElement('select');
      for (const ch of field.choices) {
        const opt = document.createElement('option');
        const [label, value] = Array.isArray(ch) ? ch : [ch, ch];
        opt.value = String(value);
        opt.textContent = String(label || '(default)');
        input.appendChild(opt);
      }
      input.value = val == null ? '' : String(val);
      if (input.selectedIndex < 0) input.add(new Option(fmt(val),val,false,true));
    } else if (field.type === 'boolean') {
      input = document.createElement('input');
      input.type = 'checkbox';
      input.checked = Boolean(val);
    } else if (field.type === 'integer' || field.type === 'number') {
      input = document.createElement('input');
      input.type = 'number';
      if (field.min != null) input.min = String(field.min);
      if (field.max != null) input.max = String(field.max);
      if (field.step != null) input.step = String(field.step);
      input.value = val == null ? '' : String(val);
    } else {
      input = document.createElement('input');
      input.type = 'text';
      input.value = val == null ? '' : String(val);
    }
    input.id = `t3-${field.key}`;
    if (field.readonly) {
      input.disabled = true;
      input.title = 'Fixed by the model';
    }
    if (field.type !== 'boolean') input.className = 'tier3-control';

    input.addEventListener('change', () => {
      const choice = field.choices?.[input.selectedIndex];
      const nextVal = choice !== undefined ? (Array.isArray(choice) ? choice[1] : choice)
        : field.type === 'boolean'
        ? input.checked
        : field.type === 'integer'
          ? parseInt(input.value, 10)
          : field.type === 'number'
            ? parseFloat(input.value)
            : input.value;
      const curMap = { ...(state.overridesByModel[tuningKey()] || {}) };
      if (nextVal === base || (Number.isNaN(nextVal) && field.type !== 'string')) {
        delete curMap[field.key];
        if (Number.isNaN(nextVal)) input.value = base == null ? '' : String(base);
        wrap.classList.remove('modified');
      } else {
        curMap[field.key] = nextVal;
        wrap.classList.add('modified');
      }
      if (Object.keys(curMap).length) state.overridesByModel[tuningKey()] = curMap;
      else delete state.overridesByModel[tuningKey()];
      saveJson(STORAGE_OVERRIDES, state.overridesByModel);
      updateModifiedBadge(schema.model_type);
      filterSettings();
      renderActiveModelBar();
    });
    wrap.appendChild(input);
    if (field.description) {
      const desc = document.createElement('div');
      desc.className = 'muted';
      desc.textContent = field.description;
      wrap.appendChild(desc);
    }
    targetParent.appendChild(wrap);
  };

  if (getActiveModelRecord()?.audio_controls && schema.locked_audio_steps) {
    const fixed = document.createElement('span');
    fixed.textContent = 'Inference Steps · ' + schema.locked_audio_steps + ' (fixed)';
    container.appendChild(fixed);
  }
  for (const field of coreFields) renderField(field, container);
  if (advFields.length) {
    const details = document.createElement('details');
    details.className = 'advanced-fields';
    details.open = advFields.some(f => Object.hasOwn(overrides, f.key));
    const summary = document.createElement('summary');
    summary.textContent = `Advanced settings (${advFields.length})`;
    details.appendChild(summary);
    for (const field of advFields) renderField(field, details);
    container.appendChild(details);
  }
  updateModifiedBadge(schema.model_type);
  filterSettings();
}

function updateSettingsNavBadge() {
  const overridesCount = Object.keys(state.overridesByModel[tuningKey()] || {}).filter(k => !sliderOwns(k)).length;
  const loraCount = state.loras.length + patch.edits.length;
  const total = overridesCount + loraCount;
  const navBadge = $('inspector-badge');
  navBadge.textContent = total ? String(total) : '';
  navBadge.classList.toggle('hidden', total === 0);
}

function updateModifiedBadge(modelType) {
  const count = Object.keys(state.overridesByModel[tuningKey()] || {}).filter(k => !sliderOwns(k)).length;
  const badge = $('modified-badge');
  badge.textContent = `${count} modified`;
  badge.classList.toggle('hidden', count === 0);
  updateSettingsNavBadge();
}

function renderActiveLoras() {
  const list = $('active-loras');
  list.innerHTML = '';
  const profile = activeProfile();
  if (profile) for (const f of inheritedRows(profile)) list.appendChild(presetLoraRow(profile, f));
  state.loras.forEach((entry, idx) => {
    const row = document.createElement('div');
    row.className = 'lora-row';
    row.dataset.origin = activeProfile()?.loras?.some(l => l.file === entry.file) ? 'preset' : 'added';
    row.innerHTML = `
      <div class="section-head">
        <span class="media-title">${escapeHtml(entry.file)}</span>
        <button type="button" class="small-btn" aria-label="Remove LoRA">×</button>
      </div>
      <span class="muted"></span>`;
    const old = activeProfile()?.loras?.find(l=>l.file===entry.file);
    const label = row.querySelector('.muted');
    const update = () => {
      label.textContent = (!currentSchema().loras.includes(entry.file) ? 'Missing · ' : '') +
        (old ? 'Preset' : 'Custom') + (state.presetId && old?.multiplier !== entry.multiplier ? ' · Override' : '');
    };
    update();
    if (old) row.classList.add('preset-part');
    if (Number.isFinite(Number(entry.multiplier)))
      strengthControls(row,entry.multiplier,v => {entry.multiplier=v; update(); saveTuning();});
    else label.textContent += ' · Schedule ' + entry.multiplier;
    if (old) {
      const reset = document.createElement('button');
      reset.className = 'small-btn'; reset.textContent = 'Reset to ' + old.multiplier;
      reset.onclick = () => {entry.multiplier=old.multiplier; renderActiveLoras(); saveTuning();};
      row.append(reset);
    }
    row.querySelector('button').addEventListener('click', () => {
      state.loras.splice(idx, 1);
      renderActiveLoras();
    });
    list.appendChild(row);
  });
  updateSettingsNavBadge();
}

// Model Picker Dialog
function openModelPicker() {
  renderModelPickerList();
  $('model-picker').showModal();
  $('model-search-input').focus();
}

function renderModelPickerList() {
  resetDownloadObserver();
  const query = $('model-search-input').value.trim().toLowerCase();
  const showIncompat = $('show-incompatible-toggle').checked;
  const candidates = modelsForMode(state.mode)
    .map((m) => ({ model: m, ...modelCompatibility(m), available: isModelAvailable(m) }));
  const items = candidates
    .filter(({ model, compatible }) => {
      if ($('installed').checked && !isModelAvailable(model)) return false;
      if ($('favorites').checked && !favorites.has(model.model_type)) return false;
      if (!showIncompat && !compatible) return false;
      if (!query) return true;
      const hay = `${model.name} ${model.model_type} ${model.family_label} ${model.description}`.toLowerCase();
      return hay.includes(query);
    })
    .sort((a, b) => {
      if (a.compatible !== b.compatible) return a.compatible ? -1 : 1;
      if (a.available !== b.available) return a.available ? -1 : 1;
      const fa = isFastModel(a.model), fb = isFastModel(b.model);
      if (fa !== fb) return fa ? -1 : 1;
      return String(a.model.name).localeCompare(String(b.model.name));
    });

  const useRecommended = !query && !showIncompat && !$('favorites').checked
    && !editKind() && !isUpscale() && task[0] !== 'Outpaint image';
  const recItems = useRecommended
    ? items
      .filter(i => i.compatible && i.available)
      .sort((a, b) => {
        const score = (i) => 4 * isFastModel(i.model) + 2 * favorites.has(i.model.model_type)
          + (i.model.model_type === state.lastModelByMode[task[0]] ? 3 : 0);
        return score(b) - score(a);
      })
      .slice(0, 3)
    : [];
  const recSet = new Set(recItems.map(i => i.model.model_type));

  const groupMap = new Map();
  for (const item of items) {
    if (recSet.has(item.model.model_type)) continue;
    const family = editKind() ? editorGroup(item.model, item.compatible) : isUpscale() ? upscaleGroup(item.model, item.compatible)
      : task[0] === 'Outpaint image' ? outpaintMethod(item.model.capabilities)
      : item.model.family_label || item.model.family || 'Other';
    let group = groupMap.get(family);
    if (!group) {
      group = { family, items: [], installedCount: 0, hasActive: false, hasFavorite: false };
      groupMap.set(family, group);
    }
    group.items.push(item);
    if (item.available) group.installedCount += 1;
    if (item.model.model_type === state.activeModel) group.hasActive = true;
    if (favorites.has(item.model.model_type)) group.hasFavorite = true;
  }

  const groups = [...groupMap.values()].sort((a, b) => {
    const ai = a.installedCount > 0, bi = b.installedCount > 0;
    if (ai !== bi) return ai ? -1 : 1;
    if (isUpscale() && a.family.startsWith('Recommended') !== b.family.startsWith('Recommended'))
      return a.family.startsWith('Recommended') ? -1 : 1;
    if (a.hasActive !== b.hasActive) return a.hasActive ? -1 : 1;
    if (a.hasFavorite !== b.hasFavorite) return a.hasFavorite ? -1 : 1;
    return a.family.localeCompare(b.family);
  });
  if (recItems.length) {
    groups.unshift({
      family: 'Recommended for this task',
      items: recItems,
      installedCount: recItems.length,
      hasActive: recItems.some(i => i.model.model_type === state.activeModel),
      hasFavorite: recItems.some(i => favorites.has(i.model.model_type)),
      isRecommended: true,
    });
  }

  $('model-picker-subtitle').textContent =
    isUpscale() ? `${items.length} models · ${items.filter(i => i.available).length} installed · grouped by editing method` :
    `${items.length} ${state.mode} model(s) across ${groups.length} ${groups.length === 1 ? 'family' : 'families'}`;

  const list = $('model-list');
  list.innerHTML = '';
  for (const group of groups) {
    const details = document.createElement('details');
    details.className = 'model-group';
    details.open = Boolean(
      query || $('installed').checked || $('favorites').checked
      || group.hasActive || group.installedCount > 0 || groups.length <= 2,
    );
    details.addEventListener('toggle', () => {
      if (details.open) requestAnimationFrame(() => loadVisibleDownloads());
    });
    const summary = document.createElement('summary');
    summary.className = 'model-group-head';
    const countLabel = group.installedCount > 0
      ? `${group.installedCount} installed / ${group.items.length}`
      : `${group.items.length}`;
    summary.innerHTML = `<span class="model-group-title">${escapeHtml(group.family)}</span>` +
      `<span class="badge ${group.installedCount > 0 ? 'ok' : ''}">${escapeHtml(countLabel)}</span>`;
    const grid = document.createElement('div');
    grid.className = 'model-group-grid';

    for (const { model, compatible, missing, available } of group.items) {
      const card = document.createElement('button');
      card.type = 'button';
      card.className = `model-card ${model.model_type === state.activeModel ? 'selected' : ''} ${compatible ? '' : 'incompatible'}`;
      const caps = model.capabilities || {};
      const badges = [];
      if (!editKind() && !isUpscale() && state.mode === 'image') {
        const limits = model.upscale_limits;
        if (limits) badges.push('<span class="badge">' + (limits.pixels / 1e6).toFixed(2) + (limits.fallback ? ' MP default' : ' MP recommended') + '</span>');
        if (task[0] === 'Outpaint image' && compatible)
          badges.push('<span class="badge">' + outpaintMethod(caps) + '</span>');
        if (caps.single_reference && caps.ref_images) badges.push('<span class="badge">One reference</span>');
      }
      if (editKind()) {
        card.disabled = !compatible;
        if (compatible) {
          if (model.editor?.limit) badges.push('<span class="badge">' + model.editor.limit + ' images max</span>');
          if (model.upscale_limits?.pixels) badges.push('<span class="badge">' + (model.upscale_limits.pixels / 1e6).toFixed(2) + ' MP</span>');
        }
      }
      if (isUpscale()) {
        card.disabled = !compatible;
        if (compatible) {
          const limits = model.upscale_limits || {pixels:model.max_pixels, width:model.max_width, height:model.max_height};
          const budget = [
            limits.pixels && (limits.pixels / 1e6).toFixed(2) + (limits.fallback ? ' MP WanGP default' : ' MP recommended'),
            limits.width && 'W ≤ ' + limits.width,
            limits.height && 'H ≤ ' + limits.height,
          ].filter(Boolean).join(' · ');
          if (budget) badges.push('<span class="badge">' + escapeHtml(budget) + '</span>');
          badges.push('<span class="badge">' + ((model.upscale_route || '').includes('G') ? 'Denoising' : 'Prompt guidance') + '</span>');
          const dims = upscaleDimensions.get(state.attachments.image_guide?.path);
          if (dims) {
            const block = model.vae_block_size;
            const [w,h] = dims.map(n => Math.max(1, Math.round(n * upscaleScale() / block)) * block);
            const outside = (limits.pixels && w*h > limits.pixels) ||
              (limits.width && w > limits.width) || (limits.height && h > limits.height);
            const fixed = limits.allowed && !limits.allowed.includes(w + 'x' + h);
            const issue = fixed ? 'Outside fixed sizes' : w*h < limits.minimum ? 'Below recommended size' :
              outside ? 'Tiles recommended' : '';
            badges.push('<span class="badge ' + (issue ? 'warn' : 'ok') + '">' +
              (issue || 'Fits single pass') + '</span>');
          }
        }
      }
      if (caps.start_frame) badges.push('<span class="badge">Start</span>');
      if (caps.end_frame) badges.push('<span class="badge">End</span>');
      if (caps.ref_images) badges.push('<span class="badge">Refs</span>');
      if (caps.audio_drive) badges.push('<span class="badge">Audio</span>');
      if (caps.video_edit) badges.push('<span class="badge">V2V Edit</span>');
      if (caps.image_edit) badges.push('<span class="badge">Img2Img</span>');
      if (caps.video_outpaint || caps.image_outpaint) badges.push('<span class="badge">Outpaint</span>');
      if (caps.loras) badges.push('<span class="badge">LoRA</span>');
      if (model.accelerated && model.accelerated !== 'none') badges.push('<span class="badge ok">Fast</span>');
      card.disabled = !compatible;
      badges.unshift(`<span class="badge ${available ? 'ok' : 'warn'}">${availabilityLabel(model)}</span>`);
      if (['missing', 'partial'].includes(model.availability?.status) && !model.download_size_bytes) {
        downloadModels.set(card, model);
        downloadObserver.observe(card);
      }
      if (!compatible) badges.push(`<span class="badge warn">${escapeHtml(missing.join(', '))}</span>`);
      card.innerHTML = `
        <div class="media-title">${escapeHtml(model.name || model.model_type)}</div>
        <div class="model-badges">${badges.join('')}</div>
      `;
      card.addEventListener('click', () => {
        selectModel(model.model_type);
        $('model-picker').close();
      });
      const star = document.createElement('button');
      star.type = 'button';
      star.className = 'small-btn star';
      star.textContent = favorites.has(model.model_type) ? '★' : '☆';
      star.title = 'Toggle favorite';
      star.onclick = () => {
        if (favorites.has(model.model_type)) favorites.delete(model.model_type);
        else favorites.add(model.model_type);
        saveJson('studio.favorites', [...favorites]);
        renderModelPickerList();
      };
      const row = document.createElement('div');
      row.className = 'model-row';
      row.append(card, star);
      grid.appendChild(row);
    }

    details.append(summary, grid);
    list.appendChild(details);
  }
  if (!groups.length) {
    const compatible = candidates.filter(item => item.compatible);
    if (compatible.length) {
      const count = compatible.length;
      const reset = document.createElement('button');
      reset.type = 'button';
      reset.className = 'small-btn';
      reset.textContent = 'Clear filters';
      reset.onclick = () => {
        $('model-search-input').value = '';
        $('installed').checked = $('favorites').checked = $('show-incompatible-toggle').checked = false;
        renderModelPickerList();
        $('model-search-input').focus();
      };
      list.append(`Filters hide ${count} compatible model${count === 1 ? '' : 's'} for ${task[0]}. `, reset);
      return;
    }
    const anyForMode = modelsForMode(state.mode).length;
    const anyInstalled = modelsForMode(state.mode).some(isModelAvailable);
    list.textContent = !anyForMode
      ? 'No ' + state.mode + ' models in your WanGP install yet. Add one from WanGP model download / finetune settings, then reopen Studio.'
      : !anyInstalled
        ? 'No installed ' + state.mode + ' model yet — models here need a download first. Pick one and Studio will warn you before downloading.'
        : 'No matching models. Try clearing a filter.';
  }
}

// Gallery & Lightbox
let previewItem;
let compareItem;
function canCompareItem(item) {
  return Boolean(item && ['image', 'video'].includes(item.kind));
}
function releaseMediaElements(container) {
  if (!container) return;
  for (const el of container.querySelectorAll('video, audio')) {
    el.pause();
    el.removeAttribute('src');
    el.removeAttribute('poster');
    el.load();
  }
}
function isLivePreviewVisible() {
  return !$('live-preview').classList.contains('hidden') || !$('live-preview-video').classList.contains('hidden');
}

function renderLivePreview() {
  const active = state.jobs.find(j => j.preview && isActiveJob(j));
  const job = $('follow').checked && active;
  const mini = $('live-mini');
  mini.classList.toggle('hidden', !active || !!job);
  if (active && !job) {
    const poster = mini.querySelector('img');
    poster.classList.toggle('hidden', !active.preview.image);
    if (active.preview.image) poster.src = active.preview.image;
    else poster.removeAttribute('src');
    mini.querySelector('span').textContent = 'Live · ' + active.progress + '%';
  } else mini.querySelector('img').removeAttribute('src');
  const image = $('live-preview');
  const liveVideo = $('live-preview-video');
  const showVideo = !!(job && job.preview && job.preview.video);
  image.classList.toggle('hidden', !job || showVideo);
  liveVideo.classList.toggle('hidden', !showVideo);
  const kind = !job ? previewItem?.kind : null;
  document.querySelectorAll('.image-actions .image-only').forEach(button => {
    button.classList.toggle('hidden', kind !== 'image');
  });
  document.querySelectorAll('.image-actions .video-only').forEach(button => {
    button.classList.toggle('hidden', kind !== 'video');
  });
  document.querySelectorAll('.image-actions .audio-only').forEach(button => {
    button.classList.toggle('hidden', kind !== 'audio');
  });
  if (job) closeActionMenus();
  document.querySelectorAll('.image-actions .restore-image, .image-actions .delete-image').forEach(button => {
    button.classList.toggle('hidden', !!job || !previewItem);
  });
  for (const id of ['star-result', 'download-result']) $(id).classList.toggle('hidden', !!job || !previewItem);
  if (previewItem) {
    updateImageActions(document.querySelector('.image-actions'), previewItem);
    $('download-result').href = 'api/file?download=true&path=' + encodeURIComponent(previewItem.path);
    $('star-result').textContent = starred.has(previewItem.path) ? '★' : '☆';
  }
  $('preview-video-info').textContent = job ? '' : videoSummary(previewItem);
  $('preview-title').textContent = job ? `${job.phase === 'tiles' ? job.status_text : 'Generating'} · ${job.progress}%` : 'Preview';
  $('inspect').disabled = !!job || !previewItem;
  $('compare').disabled = !!job || (!compareItem && !canCompareItem(previewItem));
  updateView();
  if (!showVideo && liveVideo.hasAttribute('src')) {
    liveVideo.pause();
    liveVideo.removeAttribute('src');
    liveVideo.removeAttribute('poster');
    liveVideo.load();
  }
  if (!job || showVideo) image.removeAttribute('src');
  if (!job) return;
  if (showVideo) {
    if (job.preview.image) liveVideo.poster = job.preview.image;
    else liveVideo.removeAttribute('poster');
    if (liveVideo.getAttribute('src') !== job.preview.video) {
      liveVideo.src = job.preview.video;
      liveVideo.play().catch(() => {});
    }
  } else if (image.getAttribute('src') !== job.preview.image) image.src = job.preview.image;
  $('preview').querySelectorAll('video:not(#live-preview-video), audio').forEach(el => el.pause());
}

function preview(item) {
  const changedItem = previewItem?.path !== item?.path;
  previewItem = item;
  if (changedItem) closeActionMenus();
  if (videoCompareController) {
    videoCompareController.destroy();
    videoCompareController = null;
  }
  const panel = $('preview');
  resetComparison();
  $('divider').value = '50';
  releaseMediaElements(panel);
  panel.replaceChildren();
  panel.classList.remove('wiping');
  fitView();
  renderLivePreview();
  $('compare').disabled = isLivePreviewVisible() || (!compareItem && !canCompareItem(item));
  $('compare').textContent = compareItem ? 'Exit comparison' : 'Compare with another…';
  if (!item) {
    panel.textContent = state.gallery.length ? 'No matching media' : 'Your preview will appear here';
    return;
  }
  if (compareItem?.path === item.path) compareItem = item;
  const sources = [...new Set([compareItem, item])].filter(Boolean);
  const videoPair = sources.length === 2 && sources.every(s => s.kind === 'video');
  for (const source of sources) {
    if (source.kind === '3d' && sources.length === 1) {
      renderMeshPreview(source, panel);
      continue;
    }
    const url = 'api/file?path=' + encodeURIComponent(source.path);
    const kind = { image: 'img', audio: 'audio', video: 'video' }[source.kind];
    const element = document.createElement(kind || 'a');
    if (kind) {
      element.src = url;
      if (kind === 'audio' || kind === 'video') element.controls = true;
      if (kind === 'img') element.alt = source.name;
    } else {
      element.href = url + '&download=1';
      element.textContent = source.name;
    }
    if (kind === 'img' || (kind === 'video' && videoPair)) {
      const frame = document.createElement('div');
      frame.className = 'image-frame';
      if (kind === 'img') {
        element.onload = updateView;
        element.draggable = false;
      }
      frame.append(element);
      panel.append(frame);
    } else panel.append(element);
  }
  if (videoPair) {
    const vids = [...panel.querySelectorAll('.image-frame > video')];
    if (vids.length === 2) videoCompareController = syncVideoPair(vids[0], vids[1]);
  }
  updateView();
  for (const card of $('gallery-grid').children) {
    card.classList.toggle('selected', card.dataset.id === item.id || card.dataset.id === compareItem?.id);
  }
}

const KIND_ICONS = {
  video: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13l11-6.5z"/></svg>',
  image: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="8.5" cy="10" r="1.6" fill="currentColor" stroke="none"/><path d="M3 17l5-4 4 3 3-2 6 4"/></svg>',
  audio: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="3" y="10" width="2.4" height="4" rx="1.2"/><rect x="7.5" y="7" width="2.4" height="10" rx="1.2"/><rect x="12" y="4" width="2.4" height="16" rx="1.2"/><rect x="16.5" y="8" width="2.4" height="8" rx="1.2"/><rect x="21" y="10.5" width="2" height="3" rx="1"/></svg>',
  '3d': '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M12 12l8-4.5M12 12L4 7.5M12 12v9"/></svg>',
};
const KIND_LABELS = { video: 'Video', image: 'Image', audio: 'Audio', '3d': '3D' };

function formatBytes(bytes) {
  if (!Number.isFinite(bytes) || bytes < 0) return '';
  if (bytes < 1024) return `${bytes} B`;
  const units = ['KB', 'MB', 'GB'];
  let val = bytes / 1024;
  let u = 0;
  while (val >= 1024 && u < units.length - 1) {
    val /= 1024;
    u++;
  }
  return `${val >= 10 ? Math.round(val) : val.toFixed(1)} ${units[u]}`;
}

function formatDateTime(mtime) {
  if (!Number.isFinite(mtime) || mtime <= 0) return '';
  try {
    return new Date(mtime * 1000).toLocaleString();
  } catch {
    return '';
  }
}

async function reusePromptAndSeed(item) {
  const s = item?.settings;
  if (!s?.prompt && s?.seed == null) return toast('No saved prompt or seed.');
  const found = state.models.find(m => m.model_type === s.model_type);
  if (found && found.media_type !== state.mode) await setMode(found.media_type);
  if (found && modelCompatibility(found).compatible) await selectModel(found.model_type);
  mutateRefs({type:'reuse', text:s.prompt || '', origin:s.attachments?.image_refs || [], quiet:true});
  $('neg-prompt-input').value = s.negative_prompt || '';
  $('neg-prompt-input').classList.toggle('hidden', !s.negative_prompt);
  $('seed-input').value = String(s.seed ?? -1);
  saveDraft();
  if ($('lightbox').open) $('lightbox').close();
  renderActiveModelBar();
  toast('Loaded prompt and seed.');
}

function compareWithOriginal(item) {
  const lin = item?.lineage;
  if (!lin?.source) return toast('No source link recorded for this item.');
  if (!lin.source_exists) return toast(`Original source “${lin.source_name || 'file'}” has been deleted or moved.`, 'error');
  if (!['image', 'video'].includes(item.kind)) return toast('Comparison is only supported for image and video results.');
  if ($('lightbox').open) $('lightbox').close();
  const srcMatch = state.gallery.find(g => g.path === lin.source);
  compareItem = srcMatch || {
    kind: /\.(mp4|webm|mov|mkv|avi|gif)$/i.test(lin.source) ? 'video' : 'image',
    name: lin.source_name || 'Original',
    path: lin.source,
  };
  browse(item);
  $('preview').classList.add('wiping');
  $('divider').value = '50';
  updateView();
}

async function showSource(item) {
  const lin = item?.lineage;
  if (!lin || (!lin.source && !lin.source_name)) return toast('No source link recorded for this item.');
  if (!lin.source_exists || !lin.source) {
    return toast(`Original source “${lin.source_name || 'file'}” has been deleted or moved.`, 'error');
  }
  if (lin.source_is_upload) {
    toast(`Source “${lin.source_name}” is an uploaded attachment (not in History).`);
    const body = $('ref-view-body');
    const url = `api/file?path=${encodeURIComponent(lin.source)}`;
    const isVid = /\.(mp4|webm|mov|mkv|avi|gif)$/i.test(lin.source);
    const el = document.createElement(isVid ? 'video' : 'img');
    el.src = url;
    if (isVid) el.controls = true;
    el.alt = lin.source_name || 'Source';
    $('ref-view-title').textContent = `Source · ${lin.source_name || lin.source}`;
    body.replaceChildren(el);
    $('ref-view').showModal();
    return;
  }
  let found = state.gallery.find(g => g.path === lin.source);
  if (!found && state.galleryHasMore) {
    state.galleryLimit = Math.min(1000, Math.max(state.galleryLimit + 120, 200));
    await refreshGallery();
    found = state.gallery.find(g => g.path === lin.source);
  }
  if (!found) {
    return toast(`Original source “${lin.source_name || lin.source}” is not in the loaded gallery filters.`, 'error');
  }
  if ($('lightbox').open) {
    browse(found);
    openLightbox(found);
  } else {
    browse(found);
  }
}

async function sendMultipleImagesToRefs(items) {
  const images = (items || []).filter(i => i?.kind === 'image');
  if (!images.length) return toast('Select at least one image first.', 'error');
  setFocus(false);
  showComposer(true);
  await setMode('image', 'Edit with references');
  if (images.length > referenceLimit()) return toast('Too many images for this model.', 'error');
  mutateRefs({type:'bulk', refs:images.map(({path,name}) => ({path,name}))});
  renderTaskControls();
  inputsChanged();
  toast(`Attached ${images.length} image${images.length > 1 ? 's' : ''} as references.`);
}

function selectedGalleryItems() {
  return state.gallery.filter(item => state.selectedPaths.has(item.path));
}

function updateBulkBar() {
  const bar = $('gallery-bulk-bar');
  const stage = $('stage');
  const toggle = $('gallery-select-toggle');
  const items = selectedGalleryItems();
  const count = items.length;
  stage.classList.toggle('select-mode', state.selectMode);
  toggle.setAttribute('aria-pressed', String(state.selectMode));
  toggle.textContent = state.selectMode ? 'Done' : 'Select';
  bar.classList.toggle('hidden', !state.selectMode);
  if (!state.selectMode) return;
  $('bulk-count').textContent = `${count} selected`;
  const hasImages = items.some(i => i.kind === 'image');
  $('bulk-star').disabled = !count;
  $('bulk-download').disabled = !count;
  $('bulk-delete').disabled = !count;
  $('bulk-edit-refs').disabled = !hasImages || !modelsForMode('image').some(m => m.capabilities.ref_images);
}

function toggleCardSelection(item, { range = false } = {}) {
  if (!item) return;
  if (range && state.lastSelectedId) {
    const a = visibleItems.findIndex(i => i.id === state.lastSelectedId);
    const b = visibleItems.findIndex(i => i.id === item.id);
    if (a >= 0 && b >= 0) {
      const [lo, hi] = a <= b ? [a, b] : [b, a];
      for (let i = lo; i <= hi; i++) state.selectedPaths.add(visibleItems[i].path);
    } else if (!state.selectedPaths.delete(item.path)) {
      state.selectedPaths.add(item.path);
    }
  } else if (!state.selectedPaths.delete(item.path)) {
    state.selectedPaths.add(item.path);
  }
  state.lastSelectedId = item.id;
  updateBulkBar();
  renderGallery();
}

function menuFocusableItems(container) {
  return [...container.querySelectorAll('button[role="menuitem"]')].filter(
    b => !b.disabled && !b.classList.contains('hidden') && !b.closest('.hidden')
  );
}

function moveMenuFocus(container, delta, edge = null) {
  const items = menuFocusableItems(container);
  if (!items.length) return false;
  if (edge === 'start') { items[0].focus(); return true; }
  if (edge === 'end') { items.at(-1).focus(); return true; }
  const idx = items.indexOf(document.activeElement);
  const next = idx < 0 ? (delta > 0 ? 0 : items.length - 1) : (idx + delta + items.length) % items.length;
  items[next].focus();
  return true;
}

function closeCardContextMenu() {
  const menu = $('card-context-menu');
  if (!menu) return false;
  const wasOpen = !menu.classList.contains('hidden');
  menu.classList.add('hidden');
  menu.replaceChildren();
  return wasOpen;
}

function openCardContextMenu(item, x, y) {
  if (!item) return;
  closeActionMenus();
  closeCardContextMenu();
  const menu = $('card-context-menu');
  const canRestore = Boolean(item.lineage?.pipeline || item.settings?.model_type || item.lineage?.postprocess || item.lineage?.enhance || item.lineage?.has_crop);
  const canRemix = Boolean(item.settings?.prompt || item.settings?.seed != null);
  const canCompareSrc = Boolean(item.lineage?.source && item.lineage?.source_exists && ['image', 'video'].includes(item.kind));
  const hasSource = Boolean(item.lineage?.source || item.lineage?.source_name);
  const rows = [
    { label: starred.has(item.path) ? '★ Remove favorite' : '☆ Favorite', fn: () => {
      if (!starred.delete(item.path)) starred.add(item.path);
      saveJson('studio.starred', [...starred]);
      if (previewItem?.path === item.path) $('star-result').textContent = starred.has(item.path) ? '★' : '☆';
      renderGallery();
    }},
    { label: 'Copy prompt', disabled: !item.settings?.prompt, fn: () => {
      navigator.clipboard.writeText(item.settings.prompt).then(() => toast('Prompt copied.'));
    }},
  ];
  if (item.kind === 'image') {
    const canAiEdit = modelsForMode('image').some(m => m.capabilities.ai_edit);
    const canAnimate = modelsForMode('video').some(m => m.capabilities.start_frame);
    const canRefs = modelsForMode('image').some(m => m.capabilities.ref_images);
    const canSwap = modelsForMode('image').some(m => m.capabilities.character_swap);
    const canViggle = Boolean(viggleBase());
    const canStyle = modelsForMode('image').some(m => m.capabilities.style_transfer);
    const canImg2Img = modelsForMode('image').some(m => m.capabilities.image_edit);
    const canLayers = modelsForMode('image').some(m => m.capabilities.layers);
    const canMatting = modelsForMode('image').some(m => m.capabilities.matting);
    const canAiUpscale = modelsForMode('image').some(m => m.capabilities.ai_upscale);
    const canEndFrame = modelsForMode('video').some(m => m.capabilities.end_frame);
    const canRefVideo = modelsForMode('video').some(m => m.capabilities.ref_images);
    const canTo3d = modelsForMode('3d').some(m => m.capabilities.ref_images);
    const canAppendRef = Boolean(task && [...task[1], ...task[2]].includes('image_refs'));
    const canInpaint = modelsForMode('image').some(m => m.capabilities.inpaint);
    const canOutpaint = modelsForMode('image').some(m => m.capabilities.image_outpaint);
    rows.push(
      { label: 'Animate', disabled: !canAnimate, fn: () => sendImageToTask(item, 'video', 'Animate an image', 'image_start') },
      { head: 'Edit' },
      { label: 'AI Edit', disabled: !canAiEdit, fn: () => openEditor(item, 'AI Edit') },
      { label: 'Edit with references', disabled: !canRefs, fn: () => sendImageToTask(item, 'image', 'Edit with references', 'image_refs') },
      { label: 'Character Swap', disabled: !canSwap, fn: () => openEditor(item, 'Character Swap') },
      { label: 'Quick Edit (Viggle Turbo)', disabled: !canViggle, fn: () => runViggleTurbo(item) },
      { label: 'Style Transfer', disabled: !canStyle, fn: () => openEditor(item, 'Style Transfer') },
      { label: 'Inpaint', disabled: !canInpaint, fn: () => sendImageToTask(item, 'image', 'Inpaint', 'image_guide', true) },
      { label: 'Outpaint canvas', disabled: !canOutpaint, fn: () => sendImageToTask(item, 'image', 'Outpaint image', 'image_guide') },
      { label: 'Image to image / Control', disabled: !canImg2Img, fn: () => sendImageToTask(item, 'image', 'Image to image', 'image_guide') },
      { label: 'Crop & Resize', fn: () => openCropDialog(item) },
      { label: 'Remove Background', disabled: !canMatting, fn: () => openEditor(item, 'Remove Background') },
      { label: 'Layer Decomposition', disabled: !canLayers, fn: () => openEditor(item, 'Layer Decomposition') },
      { head: 'Enhance' },
      { label: 'Enhance quality', customSub: (subEl) => renderEnhanceQualitySubmenu(subEl, () => item, closeCardContextMenu) },
      { label: 'Upscale & Post-Process', fn: () => openUpscaleDialog(item) },
      { label: 'AI Upscale', disabled: !canAiUpscale, fn: () => sendImageToAiUpscale(item) },
      { head: 'Use in' },
      { label: 'Add as reference', disabled: !canAppendRef, fn: () => receiveMedia(null, item, 'image_refs', null) },
      { label: 'Use as end frame', disabled: !canEndFrame, fn: () => sendImageToTask(item, 'video', 'First and last frame', 'image_end', false, false) },
      { label: 'Reference to video', disabled: !canRefVideo, fn: () => sendImageToTask(item, 'video', 'Reference to video', 'image_refs', false, true) },
      { label: 'Turn into 3D', disabled: !canTo3d, fn: () => sendImageToTask(item, '3d', 'Image to 3D', 'image_refs') },
    );
  } else if (item.kind === 'video') {
    const canEditLast = modelsForMode('image').some(m => m.capabilities.ai_edit);
    rows.push(
      { label: 'Extend', disabled: !modelsForMode('video').some(m => m.capabilities.source_video), fn: () => sendVideoToTask(item, 'Extend a video', 'video_source') },
      { head: 'Edit' },
      { label: 'Edit / Restyle video', disabled: !modelsForMode('video').some(m => m.capabilities.video_edit), fn: () => sendVideoToTask(item, 'Edit a video', 'video_guide') },
      { label: 'Remake a video', disabled: !modelsForMode('video').some(m => m.capabilities.remake), fn: () => sendVideoToTask(item, 'Remake a video', 'video_guide') },
      { label: 'Outpaint canvas', disabled: !modelsForMode('video').some(m => m.capabilities.video_outpaint), fn: () => sendVideoToTask(item, 'Outpaint a video', 'video_guide') },
      { label: 'Crop, resize & trim', fn: () => openCut(item) },
      { head: 'Enhance' },
      { label: 'Upscale resolution', fn: () => openUpscaleDialog(item) },
      { label: 'Generate audio', disabled: !modelsForMode('audio').some(m => m.capabilities.soundtrack), fn: () => sendVideoToTask(item, soundtrackTask, 'video_source') },
      { label: 'Lip Reading…', fn: () => openLipRead(item) },
      { label: 'Voice & Audio tools\u2026', fn: () => openUpscaleDialog(item, null, 'voice_replacement') },
      { label: 'Interpolate frames', fn: () => openUpscaleDialog(item, null, 'interpolate') },
      { head: 'Frames' },
      { label: 'Choose frame\u2026', fn: () => chooseFrame(item) },
      { label: 'Animate last frame', disabled: !modelsForMode('video').some(m => m.capabilities.start_frame), fn: () => useLastFrame(item) },
      { label: 'AI Edit last frame', disabled: !canEditLast, fn: () => useLastFrame(item, 'ai-edit') },
    );
  } else if (item.kind === 'audio') {
    rows.push(
      { label: 'Audio tools\u2026', fn: () => openUpscaleDialog(item, null, 'audio_edit') },
      { head: 'Use in' },
      { label: 'Use as audio reference', fn: () => receiveMedia(null, item, null, null) },
    );
  }
  rows.push(
    { head: 'Load' },
    { label: 'Load settings', disabled: !canRestore, fn: () => imageAction(null, false, item) },
    { label: 'Load with new seed', disabled: !item.settings?.model_type, fn: () => imageAction(null, true, item) },
    { label: 'Load prompt + seed', disabled: !canRemix, fn: () => reusePromptAndSeed(item) },
    { head: 'Compare' },
    { label: compareItem?.path === item.path ? 'Exit comparison' : 'Compare with another\u2026', disabled: compareItem?.path !== item.path && !canCompareItem(item), fn: () => {
      if (compareItem?.path === item.path) { compareItem = null; preview(previewItem || item); }
      else if (!previewItem || previewItem.path === item.path) { compareItem = item; preview(item); }
      else { compareItem = item; preview(previewItem); }
    }},
  );
  if (hasSource) rows.push(
    { label: 'Compare with original', disabled: !canCompareSrc, fn: () => compareWithOriginal(item) },
    { label: 'Show source', fn: () => showSource(item) },
  );
  if (item.kind === 'video') rows.push(
    { label: 'Export copy\u2026', fn: () => openExport(item) },
  );
  rows.push(
    { label: 'Download', fn: () => {
      const a = document.createElement('a');
      a.href = `api/file?path=${encodeURIComponent(item.path)}&download=1`;
      a.download = item.name;
      a.click();
    }},
    { sep: true },
    { label: 'Delete', fn: () => imageAction(null, false, item, true) },
  );
  const grouped = [];
  for (const row of rows) {
    if (row.head) grouped.push({ label: row.head, sub: [] });
    else if (row.sep) grouped.push(row);
    else if (grouped.length && grouped[grouped.length - 1].sub) grouped[grouped.length - 1].sub.push(row);
    else grouped.push(row);
  }
  for (const row of grouped) {
    if (row.sub) {
      if (!row.sub.length) continue;
      const wrap = document.createElement('div');
      wrap.className = 'menu-sub-wrap';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.setAttribute('role', 'menuitem');
      btn.setAttribute('aria-haspopup', 'menu');
      btn.innerHTML = `${escapeHtml(row.label)}<span class="menu-sub-arrow">\u203a</span>`;
      const sub = document.createElement('div');
      sub.className = 'menu-popover menu-sub hidden';
      sub.setAttribute('role', 'menu');
      for (const child of row.sub) {
        if (child.customSub) {
          const cwrap = document.createElement('div');
          cwrap.className = 'menu-sub-wrap enhance-quality-sub-wrap';
          const cbtn = document.createElement('button');
          cbtn.type = 'button';
          cbtn.setAttribute('role', 'menuitem');
          cbtn.setAttribute('aria-haspopup', 'menu');
          cbtn.setAttribute('aria-expanded', 'false');
          cbtn.innerHTML = `${escapeHtml(child.label)}<span class="menu-sub-arrow">\u203a</span>`;
          const csub = document.createElement('div');
          csub.className = 'menu-popover menu-sub enhance-quality-sub hidden';
          csub.setAttribute('role', 'menu');
          const openChildSub = () => {
            menu.querySelectorAll('.menu-sub').forEach(el => { if (el !== csub && !el.contains(cwrap)) el.classList.add('hidden'); });
            csub.classList.remove('hidden');
            cbtn.setAttribute('aria-expanded', 'true');
            child.customSub(csub);
            positionSubmenu(cwrap, csub);
          };
          cwrap.addEventListener('mouseenter', openChildSub);
          cbtn.addEventListener('click', (ev) => { ev.stopPropagation(); openChildSub(); });
          cwrap.append(cbtn, csub);
          sub.appendChild(cwrap);
          continue;
        }
        const cbtn = document.createElement('button');
        cbtn.type = 'button';
        cbtn.setAttribute('role', 'menuitem');
        cbtn.textContent = child.label;
        cbtn.disabled = Boolean(child.disabled);
        cbtn.addEventListener('click', (ev) => {
          ev.stopPropagation();
          closeCardContextMenu();
          child.fn();
        });
        sub.appendChild(cbtn);
      }
      const openSub = () => {
        menu.querySelectorAll('.menu-sub').forEach(el => { if (el !== sub && !el.contains(wrap)) el.classList.add('hidden'); });
        sub.classList.remove('hidden');
        positionSubmenu(wrap, sub);
      };
      wrap.addEventListener('mouseenter', openSub);
      btn.addEventListener('click', (ev) => { ev.stopPropagation(); openSub(); });
      wrap.append(btn, sub);
      menu.appendChild(wrap);
      continue;
    }
    if (row.head) {
      const head = document.createElement('div');
      head.className = 'menu-head';
      head.textContent = row.head;
      menu.appendChild(head);
      continue;
    }
    if (row.sep) {
      const hr = document.createElement('div');
      hr.className = 'menu-sep';
      hr.setAttribute('role', 'separator');
      menu.appendChild(hr);
      continue;
    }
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.setAttribute('role', 'menuitem');
    btn.textContent = row.label;
    btn.disabled = Boolean(row.disabled);
    btn.addEventListener('click', (ev) => {
      ev.stopPropagation();
      closeCardContextMenu();
      row.fn();
    });
    menu.appendChild(btn);
  }
  menu.style.left = '0px';
  menu.style.top = '0px';
  menu.classList.remove('hidden');
  const rect = menu.getBoundingClientRect();
  const left = Math.max(8, Math.min(x, window.innerWidth - rect.width - 8));
  const top = Math.max(8, Math.min(y, window.innerHeight - rect.height - 8));
  menu.style.left = `${left}px`;
  menu.style.top = `${top}px`;
  menu.onkeydown = (e) => {
    const activeSub = e.target.closest('.menu-sub');
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      if (activeSub) moveMenuFocus(activeSub, e.key === 'ArrowDown' ? 1 : -1);
      else moveTopMenuFocus(menu, e.key === 'ArrowDown' ? 1 : -1);
    } else if (e.key === 'Home' || e.key === 'End') {
      e.preventDefault();
      const targetBox = activeSub || menu;
      if (activeSub) moveMenuFocus(activeSub, 1, e.key === 'Home' ? 'start' : 'end');
      else moveTopMenuFocus(targetBox, 1, e.key === 'Home' ? 'start' : 'end');
    } else if (e.key === 'ArrowRight') {
      const wrap = e.target.closest('.menu-sub-wrap');
      const sub = wrap?.querySelector('.menu-sub');
      if (wrap && sub && !activeSub) {
        e.preventDefault();
        wrap.querySelector('button[aria-haspopup="menu"]')?.click();
        moveMenuFocus(sub, 1, 'start');
      }
    } else if (e.key === 'ArrowLeft' && activeSub) {
      e.preventDefault();
      activeSub.classList.add('hidden');
      activeSub.parentElement?.querySelector('button[aria-haspopup="menu"]')?.focus();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      if (activeSub) {
        activeSub.classList.add('hidden');
        activeSub.parentElement?.querySelector('button[aria-haspopup="menu"]')?.focus();
      } else closeCardContextMenu();
    }
  };
  moveTopMenuFocus(menu, 1, 'start');
}

function moveTopMenuFocus(menu, delta, edge = null) {
  const items = [...menu.querySelectorAll(':scope > button[role="menuitem"], :scope > .menu-sub-wrap > button[role="menuitem"]')].filter(b => !b.disabled);
  if (!items.length) return false;
  if (edge === 'start') { items[0].focus(); return true; }
  if (edge === 'end') { items.at(-1).focus(); return true; }
  const idx = items.indexOf(document.activeElement);
  const next = idx < 0 ? (delta > 0 ? 0 : items.length - 1) : (idx + delta + items.length) % items.length;
  items[next].focus();
  return true;
}

const hoverObserver = new IntersectionObserver(entries => {
  for (const entry of entries) if (!entry.isIntersecting) entry.target.pause();
});

function renderGallery() {
  hoverObserver.disconnect();
  const grid = $('gallery-grid');
  const onlyStars = $('only-stars').getAttribute('aria-pressed') === 'true';
  const query = $('gallery-search').value.trim().toLowerCase();
  const kindFilter = $('gallery-filter').value;
  const items = state.gallery.filter((item) => {
    if (onlyStars && !starred.has(item.path)) return false;
    if (kindFilter !== 'all' && item.kind !== kindFilter) return false;
    if (!query) return true;
    const linTask = item.lineage?.task || '';
    const hay = `${item.name} ${item.settings?.prompt || ''} ${item.settings?.model_type || ''} ${linTask}`.toLowerCase();
    return hay.includes(query);
  });
  $('gallery-empty').classList.toggle('hidden', items.length > 0);
  const total = state.galleryTotal || state.gallery.length;
  const loaded = state.gallery.length;
  const filteredTotal = state.galleryFilteredTotal || loaded;
  $('gallery-count').textContent = total
    ? (onlyStars
      ? `${items.length} ★ in ${loaded} of ${total}`
      : (query || kindFilter !== 'all')
        ? `${filteredTotal} match${filteredTotal === 1 ? '' : 'es'} (${loaded}/${filteredTotal})`
        : (loaded < total ? `Showing ${loaded} of ${total}` : `${total} item${total === 1 ? '' : 's'}`))
    : '';
  const showFooter = state.galleryHasMore || (onlyStars && loaded < total);
  $('gallery-footer').classList.toggle('hidden', !showFooter);
  if (showFooter) {
    $('gallery-load-more').classList.toggle('hidden', !state.galleryHasMore);
    $('gallery-scope-note').textContent = onlyStars && loaded < total
      ? `Favorites filtered within loaded ${loaded} of ${total} items — click Load more to include older items.`
      : `Showing ${loaded} of ${filteredTotal} items`;
  }
  grid.innerHTML = '';

  for (const item of items) {
    const card = document.createElement('article');
    card.className = 'media-card' + (state.selectedPaths.has(item.path) ? ' bulk-selected' : '');
    card.dataset.id = item.id;
    card.tabIndex = 0;
    if (item.kind === 'image' || item.kind === 'video') {
      card.draggable = true;
      card.ondragstart = e => e.dataTransfer.setData('application/x-studio-gallery', item.path);
    }
    const url = `api/file?path=${encodeURIComponent(item.path)}`;
    const thumb = document.createElement('div');
    thumb.className = 'media-thumb';
    if (state.selectMode) {
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.className = 'card-select-check';
      check.checked = state.selectedPaths.has(item.path);
      check.setAttribute('aria-label', `Select ${item.name}`);
      check.addEventListener('click', (e) => {
        e.stopPropagation();
        toggleCardSelection(item, { range: e.shiftKey });
      });
      thumb.appendChild(check);
    }
    if (item.kind === 'video') {
      const video = document.createElement('video');
      video.src = url;
      video.muted = true;
      video.loop = true;
      video.playsInline = true;
      video.preload = 'metadata';
      hoverObserver.observe(video);
      card.addEventListener('mouseenter', () => video.play().catch(() => {}));
      card.addEventListener('mouseleave', () => {
        video.pause();
        video.currentTime = 0;
      });
      thumb.appendChild(video);
    } else if (item.kind === 'image') {
      const img = document.createElement('img');
      img.src = url;
      img.draggable = false;
      img.alt = item.name;
      img.loading = 'lazy';
      thumb.appendChild(img);
    } else if (item.kind === '3d' && item.preview_path) {
      const img = document.createElement('img');
      img.src = `api/file?path=${encodeURIComponent(item.preview_path)}`;
      img.draggable = false;
      img.alt = item.name;
      img.loading = 'lazy';
      img.onerror = () => {
        if (img.parentNode === thumb) img.replaceWith(Object.assign(document.createElement('span'), { className: 'badge', textContent: '3D' }));
      };
      thumb.appendChild(img);
    } else {
      thumb.innerHTML = `<span class="badge">${escapeHtml(item.kind.toUpperCase())}</span>`;
    }
    const kindIcon = document.createElement('span');
    kindIcon.className = 'kind-icon';
    kindIcon.title = KIND_LABELS[item.kind] || item.kind;
    kindIcon.setAttribute('aria-label', kindIcon.title);
    kindIcon.innerHTML = KIND_ICONS[item.kind] || KIND_ICONS.image;
    thumb.appendChild(kindIcon);
    const cardActions = document.createElement('div');
    cardActions.className = 'card-quick-actions';
    const starBtn = document.createElement('button');
    starBtn.type = 'button';
    const isStarred = starred.has(item.path);
    starBtn.className = 'card-quick-btn' + (isStarred ? ' is-starred' : '');
    starBtn.title = isStarred ? 'Remove favorite' : 'Favorite';
    starBtn.setAttribute('aria-label', starBtn.title);
    starBtn.textContent = isStarred ? '★' : '☆';
    starBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (!starred.delete(item.path)) starred.add(item.path);
      saveJson('studio.starred', [...starred]);
      if (previewItem?.path === item.path) $('star-result').textContent = starred.has(item.path) ? '★' : '☆';
      renderGallery();
    });
    const cmpBtn = document.createElement('button');
    cmpBtn.type = 'button';
    const isCompared = compareItem?.path === item.path;
    cmpBtn.className = 'card-quick-btn' + (isCompared ? ' active' : '');
    cmpBtn.title = isCompared ? 'Exit comparison' : 'Compare';
    cmpBtn.setAttribute('aria-label', cmpBtn.title);
    cmpBtn.disabled = !isCompared && !canCompareItem(item);
    cmpBtn.textContent = '⇔';
    cmpBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      if (compareItem?.path === item.path) {
        compareItem = null;
        preview(previewItem || item);
      } else if (!previewItem || previewItem.path === item.path) {
        compareItem = item;
        preview(item);
      } else {
        compareItem = item;
        preview(previewItem);
      }
    });
    const moreBtn = document.createElement('button');
    moreBtn.type = 'button';
    moreBtn.className = 'card-quick-btn card-menu-btn';
    moreBtn.title = 'More actions';
    moreBtn.setAttribute('aria-label', `Actions for ${item.name}`);
    moreBtn.textContent = '⋮';
    moreBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const r = moreBtn.getBoundingClientRect();
      openCardContextMenu(item, r.left, r.bottom + 4);
    });
    cardActions.append(starBtn, cmpBtn, moreBtn);
    thumb.appendChild(cardActions);
    const metaParts = [];
    if (item.kind === 'video' || item.kind === 'audio') {
      if (item.duration_s != null) metaParts.push(`${Number(item.duration_s).toFixed(1)}s`);
      if (item.dimensions) metaParts.push(item.dimensions);
      if (item.fps) metaParts.push(`${item.fps}fps`);
      if (metaParts.length) {
        const pill = document.createElement('span');
        pill.className = 'media-meta-pill';
        pill.textContent = item.duration_s != null ? `${Number(item.duration_s).toFixed(1)}s` : item.dimensions;
        thumb.appendChild(pill);
      }
    } else if (item.dimensions) {
      metaParts.push(item.dimensions);
    }
    const foot = document.createElement('div');
    foot.className = 'media-card-foot';
    const cardTitle = [item.settings?.prompt || item.name, metaParts.join(' · ')].filter(Boolean).join(' — ');
    foot.innerHTML = `
      <span class="media-title" title="${escapeHtml(cardTitle)}">${escapeHtml(item.settings?.prompt || item.name)}</span>
      <span class="badge">${escapeHtml(item.settings?.model_type || item.kind)}</span>
    `;
    card.append(thumb, foot);
    card.addEventListener('click', (e) => {
      if (state.selectMode || e.shiftKey || e.ctrlKey || e.metaKey) {
        if (!state.selectMode) state.selectMode = true;
        toggleCardSelection(item, { range: e.shiftKey });
        return;
      }
      if ($('stage').classList.contains('gallery-expanded')) {
        setGalleryExpanded(false);
        browse(item);
        return;
      }
      if (previewItem === item && !isLivePreviewVisible()) openLightbox(item);
      else browse(item);
    });
    card.addEventListener('contextmenu', (e) => {
      e.preventDefault();
      e.stopPropagation();
      openCardContextMenu(item, e.clientX, e.clientY);
    });
    let pressTimer = null;
    card.addEventListener('pointerdown', (e) => {
      if (e.pointerType !== 'touch') return;
      pressTimer = setTimeout(() => openCardContextMenu(item, e.clientX, e.clientY), 480);
    });
    const cancelPress = () => { if (pressTimer) { clearTimeout(pressTimer); pressTimer = null; } };
    card.addEventListener('pointerup', cancelPress);
    card.addEventListener('pointercancel', cancelPress);
    card.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        openLightbox(item);
      }
    });
    grid.appendChild(card);
  }
  visibleItems = items;
  updateBulkBar();
  const selected = items.find(item => item.path === previewItem?.path);
  if (selected && selected.revision === previewItem.revision &&
      $('preview').childElementCount === (compareItem && compareItem.path !== selected.path ? 2 : 1)) {
    previewItem = selected;
    for (const card of grid.children) card.classList.toggle('selected', [selected.id, compareItem?.id].includes(card.dataset.id));
  } else preview(selected || items[0]);
}

function updateImageActions(container, item) {
  const canRestore = Boolean(item.lineage?.pipeline || item.settings?.model_type || item.lineage?.postprocess || item.lineage?.enhance || item.lineage?.has_crop);
  const missingModel = !item.settings?.model_type;
  for (const button of container.querySelectorAll('.restore-image')) {
    button.disabled = !canRestore;
    button.title = item.lineage?.has_crop ? 'Reopen the crop editor with the saved settings' : canRestore
      ? (item.lineage?.enhance ? 'Restore Enhance quality preset and strength'
        : item.lineage?.postprocess ? 'Reopen Upscale & Post-Process with the same processor and settings'
        : 'Load the full model, prompt, task and settings that made this')
      : 'No generation or post-process settings in this media. Use Edit instead.';
  }
  for (const button of container.querySelectorAll('[data-image-action="variation"],[data-video-action="variation"],#preview-variation-btn,#lb-variation-btn')) {
    button.disabled = missingModel;
    button.title = missingModel ? 'No generation settings in this media. Use Edit instead.' : 'Reuse model and settings with a random seed';
  }
  const canRemix = Boolean(item.settings?.prompt || item.settings?.seed != null);
  for (const button of container.querySelectorAll('.remix-btn,#lb-remix-btn')) {
    button.disabled = !canRemix;
    button.title = canRemix ? 'Copy only prompt and seed without changing your current task' : 'No saved prompt or seed in this media.';
  }
  const lin = item.lineage;
  const canCmpSrc = Boolean(lin?.source && lin?.source_exists && ['image', 'video'].includes(item.kind));
  for (const button of container.querySelectorAll('.compare-source-btn')) {
    button.disabled = !canCmpSrc;
    button.title = !lin?.source && !lin?.source_name
      ? 'No original source recorded for this item'
      : !lin?.source_exists
        ? `Original source “${lin.source_name || 'file'}” has been deleted`
        : !['image', 'video'].includes(item.kind)
          ? 'Comparison is only available for image and video results'
          : `Compare with ${lin.source_name || 'original'}`;
  }
  const hasSrc = Boolean(lin?.source || lin?.source_name);
  for (const button of container.querySelectorAll('.show-source-btn')) {
    button.disabled = !hasSrc;
    button.title = !hasSrc
      ? 'No original source recorded for this item'
      : !lin?.source_exists
        ? `Original source “${lin.source_name || 'file'}” is missing or deleted`
        : lin?.source_is_upload
          ? `Preview uploaded source (${lin.source_name})`
          : `Open source (${lin.source_name || lin.source})`;
  }
}

function openLightbox(item) {
  updateImageActions($('lightbox'), item);
  $('lb-copy-prompt-btn').disabled = !item.settings?.prompt;
  state.lightboxItem = item;
  const idx = visibleItems.findIndex(i => i.path === item.path);
  $('lb-prev-btn').disabled = idx <= 0;
  $('lb-next-btn').disabled = idx < 0 || idx >= visibleItems.length - 1;
  const isStarred = starred.has(item.path);
  $('lb-star-btn').textContent = isStarred ? '★' : '☆';
  $('lb-star-btn').classList.toggle('is-starred', isStarred);
  $('lb-compare-btn').textContent = compareItem?.path === item.path ? 'Exit compare' : 'Compare';
  $('lb-compare-btn').disabled = !compareItem && !canCompareItem(item);
  const url = `api/file?path=${encodeURIComponent(item.path)}`;
  $('lb-video-info').textContent = videoSummary(item);
  $('lightbox-title').textContent = item.name;
  const media = $('lightbox-media');
  releaseMediaElements(media);
  media.innerHTML = '';
  if (item.kind === 'video') {
    const v = document.createElement('video');
    v.src = url;
    v.controls = true;
    const preview = previewItem?.path === item.path && [...$('preview').querySelectorAll('video')].at(-1);
    const position = preview?.currentTime || 0;
    document.querySelectorAll('#preview video, #preview audio').forEach(el => el.pause());
    v.autoplay = true;
    v.loop = true;
    if (position) v.onloadedmetadata = () => { v.currentTime = position; };
    media.appendChild(v);
  } else if (item.kind === 'image') {
    const img = document.createElement('img');
    img.src = url;
    img.alt = item.name;
    media.appendChild(img);
  } else if (item.kind === 'audio') {
    const a = document.createElement('audio');
    a.src = url;
    a.controls = true;
    media.appendChild(a);
  } else if (item.kind === '3d') {
    renderMeshPreview(item, media);
  } else {
    media.innerHTML = `<span class="badge">${escapeHtml(item.name)}</span>`;
  }

  const s = item.settings || {};
  const lin = item.lineage;
  const frames = item.frames ?? s.video_length;
  const dateStr = formatDateTime(item.mtime);
  const sizeStr = formatBytes(item.size);
  const srcLabel = lin?.source_name
    ? `${lin.source_name}${lin.source_exists ? (lin.source_is_upload ? ' (upload)' : '') : ' (deleted)'}`
    : '';
  const meshDesc = item.kind === '3d' ? meshSummaryText(item) : '';
  $('lightbox-details').innerHTML = `
    ${lin?.task ? `<div><strong>Task:</strong> ${escapeHtml(lin.task)}</div>` : ''}
    ${srcLabel ? `<div><strong>Source:</strong> ${escapeHtml(srcLabel)}</div>` : ''}
    <div><strong>Model:</strong> ${escapeHtml(s.model_type || lin?.enhance?.engine_label || lin?.postprocess?.label || 'Unknown')}</div>
    ${meshDesc ? `<div><strong>3D Geometry:</strong> ${escapeHtml(meshDesc)}</div>` : ''}
    ${item.viewer_options?.navigation ? `<div><strong>Navigation:</strong> ${escapeHtml(item.viewer_options.navigation)}</div>` : ''}
    ${(item.dimensions || s.resolution) ? `<div><strong>Dimensions:</strong> ${escapeHtml(item.dimensions || s.resolution)}</div>` : ''}
    ${item.duration_s != null ? `<div><strong>Duration:</strong> ${escapeHtml(`${Number(item.duration_s).toFixed(2)}s`)}</div>` : ''}
    ${item.fps != null ? `<div><strong>FPS:</strong> ${escapeHtml(String(item.fps))}</div>` : ''}
    ${frames != null ? `<div><strong>Frames:</strong> ${escapeHtml(String(frames))}</div>` : ''}
    ${sizeStr ? `<div><strong>File size:</strong> ${escapeHtml(sizeStr)}</div>` : ''}
    ${dateStr ? `<div><strong>Date:</strong> ${escapeHtml(dateStr)}</div>` : ''}
    ${s.seed != null ? `<div><strong>Seed:</strong> ${escapeHtml(String(s.seed))}</div>` : ''}
    ${loraSummary(s) ? `<div><strong>LoRAs:</strong> ${escapeHtml(loraSummary(s))}</div>` : ''}
    ${s.prompt ? `<div><strong>Prompt:</strong><p class="muted">${escapeHtml(s.prompt)}</p></div>` : ''}
    ${s.negative_prompt ? `<div><strong>Negative prompt:</strong><p class="muted">${escapeHtml(s.negative_prompt)}</p></div>` : ''}
    ${s.num_inference_steps != null ? `<div><strong>Steps:</strong> ${escapeHtml(String(s.num_inference_steps))}</div>` : ''}
    ${s.guidance_scale != null ? `<div><strong>Guidance (CFG):</strong> ${escapeHtml(String(s.guidance_scale))}</div>` : ''}
    ${lin?.references?.length ? `<div><strong>References:</strong><div class="ref-thumbs">${lin.references.map((ref, i) => ref.exists && ref.path
      ? `<figure><img src="api/file?path=${encodeURIComponent(ref.path)}" alt="@Image${i + 1}" title="@Image${i + 1} - ${escapeHtml(ref.name)}"><figcaption>@Image${i + 1}</figcaption></figure>`
      : `<figure class="ref-missing"><span>Missing</span><figcaption>@Image${i + 1} ${escapeHtml(ref.name)}</figcaption></figure>`).join('')}</div></div>` : ''}
  `;
  const isImage = item.kind === 'image';
  const isVideo = item.kind === 'video';
  if (isVideo) addStreamDetails(item);
  document.querySelectorAll('#lightbox .video-only').forEach(button => {
    button.classList.toggle('hidden', !isVideo);
  });
  document.querySelectorAll('#lightbox .image-only').forEach(button => {
    button.classList.toggle('hidden', !isImage);
  });
  document.querySelectorAll('#lightbox .audio-only').forEach(button => {
    button.classList.toggle('hidden', item.kind !== 'audio');
  });
  $('lb-variation-btn').classList.toggle('hidden', isImage || isVideo);
  closeActionMenus();
  $('lb-download-link').href = `${url}&download=1`;
  $('lightbox').showModal();
}

function loraSummary(s) {
  const files = Array.isArray(s.activated_loras) ? s.activated_loras : [];
  if (!files.length) return '';
  const weights = String(s.loras_multipliers || '').split(/[\s,;]+/).filter(Boolean);
  return files.map((file, i) => {
    const name = String(file).split(/[\\/]/).pop().replace(/\.(safetensors|pt|bin)$/i, '');
    return weights[i] != null ? `${name} (${weights[i]})` : name;
  }).join(', ');
}

function formatElapsed(createdAt, finishedAt) {
  if (!createdAt) return '';
  const end = finishedAt || Date.now() / 1000;
  const secs = Math.max(0, Math.round(end - createdAt));
  if (secs < 60) return `${secs}s`;
  const mins = Math.floor(secs / 60);
  return `${mins}m ${String(secs % 60).padStart(2, '0')}s`;
}

async function openJobResult(job) {
  const outName = job.outputs?.[0]?.split(/[\\/]/).pop();
  if (!outName) return;
  let item = state.gallery.find(g => g.name === outName || g.path === outName);
  if (!item) {
    await refreshGallery(outName);
    item = state.gallery.find(g => g.name === outName || g.path === outName);
  }
  if (!item) return toast('Output is no longer in the gallery.');
  browse(item);
}

// Jobs / Queue rendering
const recovery = new Map(Object.entries(loadJson(STORAGE_JOB_RECOVERY, {}) || {}));
const clearedJobs = new Set();
let jobsLoaded = false;

function saveRecovery() {
  const entries = [...recovery.entries()].slice(-30);
  if (entries.length < recovery.size) {
    recovery.clear();
    for (const [k, v] of entries) recovery.set(k, v);
  }
  saveJson(STORAGE_JOB_RECOVERY, Object.fromEntries(entries));
}

function recordLocalJobRecovery(jobs, entry) {
  for (const job of jobs || []) {
    if (job?.id) recovery.set(job.id, entry);
  }
  saveRecovery();
}

async function queueRequest(snapshot) {
  const result = await api('api/generate', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(snapshot.payload),
  });
  for (const [index, job] of (result.jobs || []).entries()) {
    const seed = job.seed ?? (snapshot.payload.seed >= 0 ? snapshot.payload.seed + index : -1);
    recovery.set(job.id, { kind: 'generate', ...snapshot, payload:{...snapshot.payload, seed, batch_size:1} });
    upsertJob(job);
  }
  saveRecovery();
  renderJobs();
  if (result.error) toast(result.error, 'error');
  else toast(`Queued ${result.jobs?.length || 1} job(s).`);
}

async function recoverGeneration(id, retry, adjustment) {
  const saved = recovery.get(id);
  if (!saved || submitting) return;
  if (saved.kind === 'postprocess') {
    if (retry) {
      submitting = true;
      try {
        const res = await api('api/postprocess', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(saved.payload),
        });
        recordLocalJobRecovery(res.jobs, saved);
        for (const job of res.jobs || []) upsertJob(job);
        toast('Post-process queued.');
      } catch (err) {
        toast(err.message, 'error');
      } finally {
        submitting = false;
      }
      return;
    }
    return openUpscaleDialog(saved.item, saved.preset, saved.action || 'upscale');
  }
  if (saved.kind === 'enhance') {
    if (retry) {
      submitting = true;
      try {
        const res = await api('api/enhance-quality', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(saved.payload),
        });
        recordLocalJobRecovery(res.jobs, saved);
        for (const job of res.jobs || []) upsertJob(job);
        toast('Enhance queued.');
      } catch (err) {
        toast(err.message, 'error');
      } finally {
        submitting = false;
      }
      return;
    }
    return openEnhanceQualityMenu(saved.item, saved.preset);
  }
  if (saved.kind === 'cut') {
    if (retry) {
      submitting = true;
      try {
        const res = await api('api/video/cut', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(saved.payload),
        });
        recordLocalJobRecovery(res.jobs, saved);
        for (const job of res.jobs || []) upsertJob(job);
        toast('Video cut queued.');
      } catch (err) {
        toast(err.message, 'error');
      } finally {
        submitting = false;
      }
      return;
    }
    return openCut(saved.item, saved.payload);
  }
  if (saved.kind === 'export') {
    if (retry) {
      submitting = true;
      try {
        const res = await api('api/video/export', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(saved.payload),
        });
        recordLocalJobRecovery(res.jobs, saved);
        for (const job of res.jobs || []) upsertJob(job);
        toast('Export queued.');
      } catch (err) {
        toast(err.message, 'error');
      } finally {
        submitting = false;
      }
      return;
    }
    return openExport(saved.item, saved.payload);
  }
  const {payload, mode, draft, preset, tuning, overrides} = saved;
  submitting = true;
  try {
    if (retry) {
      const retryModel = state.models.find(m => m.model_type === payload.model_type);
      const retrySize = retryModel?.download_size_bytes > 0 ? ' (~' + formatBytes(retryModel.download_size_bytes) + ')' : '';
      if (payload.soundtrack_download && !await studioConfirm('Download needed',
          'Retrying may download ' + (retryModel?.name || 'soundtrack files') + retrySize + ' and its dependencies. Continue?')) return;
      const paths = Object.values(payload.attachments).flat().filter(Boolean);
      await Promise.all(paths.map(path => api('api/media-meta?path=' + encodeURIComponent(path))));
      await queueRequest(saved);
      return;
    }
    const restored = structuredClone(draft);
    restored.values['seed-input'] = String(payload.seed);
    restored.values['batch-select'] = '1';
    if (adjustment === '720p') {
      restored.values['res-tier-select'] = '720p';
      if (restored.restored) delete restored.restored.resolution;
    }
    if (adjustment === 'tile') restored.upscale['upscale-tiled'] = true;
    restored.restored = {...restored.restored, model:payload.model_type};
    await setMode(mode, payload.task_name, restored);
    if (state.activeModel !== payload.model_type || task[0] !== payload.task_name)
      throw Error('The original task or model is unavailable.');
    state.presetId = preset;
    patch = structuredClone(tuning);
    state.loras = structuredClone(payload.loras);
    state.overridesByModel[tuningKey()] = structuredClone(overrides);
    saveJson(STORAGE_OVERRIDES, state.overridesByModel);
    saveTuning();
    renderInspectorModel(currentSchema());
    inputsChanged();
    showComposer(true);
    showPanel('settings');
    toast('Job settings restored. Review inputs before generating.');
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    submitting = false;
    renderActiveModelBar();
  }
}

$('cancel-all-jobs').onclick = async () => {
  const btn = $('cancel-all-jobs');
  btn.disabled = true;
  try {
    const res = await api('api/jobs/cancel-all', { method: 'POST' });
    if (Array.isArray(res.jobs)) {
      state.jobs = reconcileJobs(res.jobs, new Map(state.jobs.map(j => [j.id, j])), pendingPreviews);
      renderJobs();
    }
    toast(res.count ? `Cancelled ${res.count} job(s).` : 'No active jobs to cancel.');
  } catch (err) {
    toast(err.message, 'error');
    renderJobs();
  }
};

$('clear-finished').onclick = () => {
  for (const job of state.jobs.filter(j => !isActiveJob(j) && !j.soundtrack_ready)) {
    clearedJobs.add(job.id);
    recovery.delete(job.id);
  }
  saveRecovery();
  renderJobs();
};

function renderJobs() {
  pipelines?.progress();
  renderLivePreview();
  const active = state.jobs.filter(isActiveJob);
  const activeCount = active.length;
  const running = active.find(j => j.status === 'running') || active[0];
  const pct = running ? Math.max(0, Math.min(100, Math.round(Number(running.progress || 0)))) : 0;
  $('queue-pill-label').textContent = activeCount > 0 ? `Queue (${activeCount}) · ${pct}%` : 'Queue (0)';
  const pill = $('queue-pill');
  pill.classList.toggle('active', activeCount > 0);
  pill.style.setProperty('--queue-progress', activeCount > 0 ? `${pct}%` : '0%');
  $('queue-summary').textContent = activeCount > 0 ? `${activeCount} active` : 'Idle';

  const list = $('job-list');
  list.innerHTML = '';
  const finished = state.jobs.filter(j => !isActiveJob(j) && !clearedJobs.has(j.id));
  const cancelAllBtn = $('cancel-all-jobs');
  cancelAllBtn.classList.toggle('hidden', activeCount === 0);
  cancelAllBtn.disabled = !active.some(j => j.status !== 'cancelling');
  $('clear-finished').disabled = !finished.some(j => !j.soundtrack_ready);
  $('sound-last').classList.toggle('hidden', !finished.some(j => j.soundtrack_ready));
  if (!active.length && !finished.length) {
    list.innerHTML = '<div class="muted">No jobs submitted yet.</div>';
    return;
  }
  const recent = finished.filter((j,i) => i < 8 || j.soundtrack_ready);
  if (jobsLoaded) {
    const retained = new Set([...active, ...recent].map(job => job.id));
    let pruned = false;
    for (const id of [...recovery.keys()]) {
      if (!retained.has(id)) {
        recovery.delete(id);
        pruned = true;
      }
    }
    if (pruned) saveRecovery();
  }
  for (const job of [...active, ...recent]) {
    const card = document.createElement('div');
    card.className = 'job-card';
    const isActive = isActiveJob(job);
    const canOpen = job.status === 'done' && Boolean(job.outputs?.length);
    const elapsed = formatElapsed(job.created_at, isActive ? null : job.finished_at);
    card.innerHTML = `
      <div class="job-head">
        <strong class="media-title">${escapeHtml(job.model_name || job.model_type)}</strong>
        <span class="badge ${job.status === 'error' ? 'warn' : job.status === 'done' ? 'ok' : ''}">${escapeHtml(job.status)}</span>
      </div>
      <div class="job-context">${escapeHtml([job.task_name, job.seed >= 0 ? 'Seed ' + job.seed : '', job.prompt?.slice(0,100)].filter(Boolean).join(' · '))}</div>
      <div class="muted">${escapeHtml(job.error || job.status_text || job.phase || '')}</div>
      ${(elapsed || canOpen) ? `<div class="job-meta"><span>${escapeHtml(elapsed)}</span>${canOpen ? '<span class="job-open">View result →</span>' : ''}</div>` : ''}
      ${isActive ? `<div class="progress-bar"><div class="progress-fill" style="width:${Number(job.progress || 0)}%"></div></div>` : ''}
    `;
    if (job.pipeline_id) pipelines?.jobButtons(card, job);
    if (job.soundtrack_ready) {
      const review = document.createElement('button');
      review.type = 'button';
      review.className = 'small-btn';
      review.textContent = 'Review soundtrack';
      review.onclick = () => reviewSoundtrack(job);
      card.append(review);
    } else if (!isActive) {
      const dismissBtn = document.createElement('button');
      dismissBtn.type = 'button';
      dismissBtn.className = 'job-dismiss';
      dismissBtn.textContent = '\u00d7';
      dismissBtn.title = 'Dismiss';
      dismissBtn.setAttribute('aria-label', 'Dismiss this job card');
      dismissBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        clearedJobs.add(job.id);
        recovery.delete(job.id);
        saveRecovery();
        renderJobs();
      });
      card.querySelector('.job-head').appendChild(dismissBtn);
    }
    if (canOpen) {
      card.classList.add('clickable');
      card.tabIndex = 0;
      card.setAttribute('role', 'button');
      card.title = 'Show generated result in Preview';
      card.addEventListener('click', () => openJobResult(job));
      card.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          openJobResult(job);
        }
      });
    }
    if (isActive && job.status !== 'cancelling') {
      const cancelBtn = document.createElement('button');
      cancelBtn.type = 'button';
      cancelBtn.className = 'small-btn';
      cancelBtn.textContent = 'Cancel';
      cancelBtn.style.marginTop = '6px';
      cancelBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        api(`api/jobs/${job.id}/cancel`, { method: 'POST' }).catch((err) => toast(err.message, 'error'));
      });
      card.appendChild(cancelBtn);
    } else if (['error','cancelled'].includes(job.status) && recovery.has(job.id)) {
      const row = document.createElement('div');
      row.className = 'job-actions';
      const actions = [['Edit settings', false], ['Retry', true]];
      const saved = recovery.get(job.id);
      if (saved?.draft && /out of memory|oom|cuda|vram|allocation|memory|too large|exceeds/i.test(job.error || job.status_text)) {
        if (saved.draft.upscale && !saved.draft.upscale['upscale-tiled'])
          actions.push(['Enable tiled upscale', false, 'tile']);
        else if (saved.draft.values?.['res-tier-select'] === '1080p')
          actions.push(['Switch to 720p', false, '720p']);
      }
      for (const [label, retry, adjustment] of actions) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'small-btn';
        button.textContent = label;
        button.onclick = () => recoverGeneration(job.id, retry, adjustment);
        row.appendChild(button);
      }
      card.appendChild(row);
    }
    list.appendChild(card);
  }
}

// Upload & Generation
// Keep file picker filters and drop routing aligned with Studio's upload suffixes.
const uploadExtensions = {
  custom: ['.abc'],
  image: ['.png', '.jpg', '.jpeg', '.webp', '.bmp', '.avif'],
  video: ['.mp4', '.webm', '.mov', '.mkv', '.avi', '.gif'],
  audio: ['.mp3', '.wav', '.ogg', '.flac', '.m4a', '.aac'],
};

function uploadKind(file) {
  const name = file.name.toLowerCase();
  const kind = Object.keys(uploadExtensions).find(key => uploadExtensions[key].some(ext => name.endsWith(ext)));
  const mime = file.type?.split('/')[0];
  // WanGP treats animated GIFs as video even when browsers identify them as images.
  if (name.endsWith('.gif') && mime === 'image') return 'video';
  return Object.hasOwn(uploadExtensions, mime) && mime !== kind ? null : kind;
}

function setAttachment(target, slot, file) {
  if (slot === 'image_guide' && target.image_guide?.path && target.image_guide.path !== file.path)
    target.image_mask = null;
  target[slot] = file;
}

async function uploadFilesForSlot(files, slot, replace = null) {
  const list = [...(files || [])].filter(Boolean);
  if (!list.length) return;
  if (list.length === 1 || slot !== 'image_refs' || replace) {
    return uploadFileForSlot(list[0], slot, replace);
  }
  const target = state.attachments;
  let added = 0;
  let limitHit = false;
  const failures = [];
  for (const file of list) {
    if (target !== state.attachments) {
      toast('Task changed. Stopped remaining uploads.');
      break;
    }
    const fKind = uploadKind(file);
    if (fKind !== 'image') {
      failures.push(`${file.name} (not an image)`);
      continue;
    }
    const refs = state.attachments.image_refs;
    if (refs.length >= referenceLimit() && !refs.some(r => r.missing)) {
      limitHit = true;
      break;
    }
    try {
      await uploadFileForSlot(file, 'image_refs', null);
      added++;
    } catch (err) {
      failures.push(`${file.name}: ${err.message}`);
    }
  }
  if (limitHit) toast(`Added ${added} of ${list.length} — reference limit reached.`, 'error');
  else if (failures.length) toast(`Skipped/failed: ${failures.join('; ')}`, 'error');
}

async function uploadFileForSlot(file, slot, replace = null) {
  if (!task || ![...task[1], ...task[2]].includes(slot)) {
    toast('Choose a task that accepts this input.', 'error');
    return;
  }
  if (!slotKinds(slot).includes(uploadKind(file))) {
    toast('Choose a supported ' + slotKinds(slot).join(' or ') + ' file.', 'error');
    throw new Error('Wrong file type for ' + slot);
  }
  if (slot === 'image_refs' && !replace) {
    const refs = state.attachments.image_refs;
    if (refs.length >= referenceLimit() && !refs.some(r => r.missing)) {
      toast('Reference limit reached. Switch models to add more images.', 'error');
      return;
    }
  }
  const target = state.attachments;
  const form = new FormData();
  form.append('file', file);
  uploading++;
  renderActiveModelBar();
  try {
    const uploaded = await api('api/upload', { method: 'POST', body: form });
    seedMediaMeta(uploaded);
    if (target !== state.attachments) return toast('Task changed. Drop the file again.');
    if (slot === 'image_refs') addReference(uploaded, replace);
    else setAttachment(target, slot, uploaded);
  } finally {
    uploading--;
    inputsChanged();
  }
}

function restoredFrames() {
  const saved = state.restored;
  return state.mode === 'video' && saved?.model === state.activeModel &&
    $('duration-select').value !== 'auto' &&
    Math.abs(effectiveDurationSeconds() - Number(saved.duration)) < 0.02 ? saved.frames : undefined;
}

function sliderOwns(key) {
  return key === 'denoising_strength' && ['Edit a video', 'Image to image', 'AI Upscale'].includes(task?.[0]);
}

function generationPayload() {
  const changes = {...activeProfile()?.fields, ...state.overridesByModel[tuningKey()]};
  for (const field of currentSchema()?.fields || []) if (field.readonly) delete changes[field.key];
  const taskName = task?.[0] || '';
  const payload = {
    ...outputRequest(),
    image_controls: state.restored?.model === state.activeModel ? state.restored.controls : {},
    reference_mode: state.referenceMode
      || (state.restored?.model === state.activeModel ? state.restored.referenceMode : ''),
    prompt: $('prompt-input').value,
    ...(!$('neg-prompt-input').disabled && (!audioSource || negativeEdited) && {negative_prompt:$('neg-prompt-input').value}),
    quality: state.presetId ? 'balanced' : $('quality-select').value,
    seed: parseInt($('seed-input').value || '-1', 10),
    batch_size: parseInt($('batch-select').value || '1', 10),
    preset_id: (activeProfile()?.base ?? state.presetId) || null,
    preset_revision: activeProfile()?.revision || null,
    attachments: Object.fromEntries(CAP_REQUIREMENTS.map(([slot]) => [
      slot, slot === 'image_refs' ? state.attachments.image_refs.map(x => x.path) : state.attachments[slot]?.path,
    ])),
    image_ref_meta: state.attachments.image_refs.map(r => ({
      role: r.role || undefined,
      who: r.who || undefined,
      uid: ensureRefUid(r).uid, label: r.label || undefined,
    })),
    loras: state.loras,
    preset_lora_edits: patch.edits,
    advanced_overrides: Object.fromEntries(state.schemas.get(state.activeModel).fields
      .filter(field => !field.readonly && !inactiveAudioSetting(field.key) && !sliderOwns(field.key) && Object.hasOwn(changes, field.key))
      .map(field => [field.key, changes[field.key]])),
  };
  if (editKind() && getActiveModelRecord()?.editor?.route?.includes('G')) delete payload.advanced_overrides.denoising_strength;
  const composed = composePrompt();
  payload.prompt = composed.resolved;
  if (mentionsEnabledForTask()) {
    payload.prompt_raw = composed.raw;
    const {authored, preset, instructions, custom, bindings} = composed;
    payload.prompt_parts = {authored, preset, instructions, custom, bindings};
  }
  if (taskName === 'Extend a video') {
    const keepRaw = $('extend-keep-frames').value.trim();
    if (keepRaw) payload.keep_frames_video_source = parseInt(keepRaw, 10);
  } else if (taskName === 'Edit a video') {
    if ($('video-edit-mode').value) payload.video_edit_mode = $('video-edit-mode').value;
    if ($('video-edit-mode').value.includes('G')) payload.denoising_strength = parseFloat($('video-edit-strength').value || '0.75');
  } else if (taskName === 'Edit with references' && !payload.reference_mode) {
    const mode = $('image-framing').value === 'manual' ? 'I' : 'KI';
    if (getActiveModelRecord().image_reference_modes?.includes(mode)) payload.reference_mode = mode;
  } else if (taskName === 'Image to image') {
    if ($('video-edit-mode').value) payload.image_edit_mode = $('video-edit-mode').value;
    if (payload.image_edit_mode?.includes('G')) payload.denoising_strength = parseFloat($('video-edit-strength').value || '0.75');
  }
  return payload;
}

// These looser spellings are only accepted inside an enhancer response.
function recoverMentions(original, result, size) {
  const counts = new Map(), hits = new Map(), review = new Set();
  for (const {index} of parseMentions(original)) counts.set(index, (counts.get(index) || 0) + 1);
  const literals = new Set();
  const pattern = /(?<![\w@])(?:@(?:image|img)\s*([1-9]\d*)|\[image\s+([1-9]\d*)\]|image\s*#\s*([1-9]\d*)|(?:image|picture|photo|reference)\s+([1-9]\d*)|<image\s*([1-9]\d*)>)(?!\w|[.:]\d|\s*(?:px|pixels?|cm|mm|inches|seconds?|fps|mp|dpi|mm|kg|ms|s|x)\b|%)/gi;
  for (const match of original.replace(MENTION_TOKEN_RE, '$1').matchAll(pattern))
    literals.add(Number(match.slice(1).find(Boolean)));
  const enhanced = result.replace(pattern, (match,a,b,c,d,visual) => {
    const n = Number(a || b || c || d || visual);
    if (literals.has(n)) {
      if (counts.has(n)) review.add(n);
      return match;
    }
    if (!counts.has(n) || n > size) {
      review.add(n);
      return '@MissingImage' + n;
    }
    hits.set(n, (hits.get(n) || 0) + 1);
    return '@Image' + n;
  });
  const missing = [...counts.keys()].filter(n => !hits.has(n));
  missing.forEach(n => review.add(n));
  const changed = [...counts].some(([n,count]) => hits.get(n) !== count);
  return {enhanced, missing, review:[...review], changed, count:parseMentions(enhanced).length};
}

const songStyles = {
  'Calm piano':'felt piano, gentle arpeggios, soft cello, calm, 68 BPM, instrumental',
  'Epic trailer':'orchestral trailer, rising strings, huge brass, thunderous drums, epic, 132 BPM',
  'Egyptian pop':'Egyptian dance pop, oud riffs, darbuka groove, bright synths, Egyptian Arabic hook, 108 BPM',
  'Lo-fi chill':'lo-fi hip hop, jazzy electric piano, dusty drums, vinyl crackle, calm, 76 BPM',
  'Kids happy':'children’s singalong, ukulele, bells, handclaps, happy, 118 BPM',
  'Wedding romantic':'romantic ballad, grand piano, sweeping strings, soft guitar, 78 BPM',
  'Game boss battle':'symphonic metal, distorted guitars, rapid strings, double kick drums, epic, 160 BPM',
  'Instrumental cinematic':'cinematic score, layered strings, French horns, rolling timpani, 96 BPM, instrumental',
};
const songGroups = {
  Mood:{Happy:'happy', Sad:'sad', Calm:'calm', Epic:'epic'},
  Tempo:{Slow:'70 BPM', Medium:'105 BPM', Fast:'145 BPM'},
  Vocals:{Male:'male vocals', Female:'female vocals', Instrumental:'instrumental'},
};
function syncSongTools() {
  const tokens = $('music-style').value.toLowerCase().split(',').map(t => t.trim());
  for (const button of $('song-chips').querySelectorAll('button'))
    button.setAttribute('aria-pressed', tokens.includes(button.value.toLowerCase()));
  $('song-write').disabled = enhancing || !state.schemas.has(state.activeModel) || !$('song-idea').value.trim();
}
function initSongTools() {
  const style = $('music-style'), lyrics = $('prompt-input'), idea = $('song-idea');
  const set = (field, text) => {
    field.value = text;
    field.dispatchEvent(new Event('input', {bubbles:true}));
  };
  function button(parent, label, value, click) {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = label;
    b.value = b.title = value;
    b.onclick = click;
    parent.append(b);
  }
  function applyStyle(value) {
    set(style, value);
    if (/\binstrumental\b/i.test(value) && !lyrics.value.trim()) set(lyrics, '[Instrumental]');
    else if (!/\binstrumental\b/i.test(value) && lyrics.value.trim() === '[Instrumental]') set(lyrics, '');
  }
  for (const [name, recipe] of Object.entries(songStyles))
    button($('song-cards'), name, recipe, () => applyStyle(recipe));
  for (const [group, choices] of Object.entries(songGroups)) {
    const row = document.createElement('div');
    row.append(group);
    $('song-chips').append(row);
    for (const [name, value] of Object.entries(choices))
      button(row, name, value, () => {
        const parts = style.value.split(',').map(t => t.trim()).filter(Boolean);
        const keep = parts.filter(t => !Object.values(choices).some(v => v.toLowerCase() === t.toLowerCase())
          && !(group === 'Tempo' && /^\d+\s*bpm$/i.test(t)));
        if (!parts.some(t => t.toLowerCase() === value.toLowerCase())) keep.push(value);
        applyStyle(keep.join(', '));
      });
  }
  style.addEventListener('input', syncSongTools);
  idea.oninput = syncSongTools;
  $('song-write').onclick = async () => {
    if (!state.schemas.has(state.activeModel)) return;
    const original = idea.value, revision = draftRevision;
    const signature = JSON.stringify(generationPayload());
    const {prompt_parts, prompt_raw, ...request} = JSON.parse(signature);
    enhancing = true;
    syncSongTools();
    renderActiveModelBar();
    $('song-write').textContent = 'Writing…';
    try {
      const song = await api('api/enhance', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({...request, prompt:original.trim(), song_draft:true})});
      if (original !== idea.value || revision !== draftRevision || signature !== JSON.stringify(generationPayload()))
        return toast('Draft changed. Try writing again.');
      set(style, song.alt_prompt ?? '');
      set(lyrics, song.prompt ?? '');
      saveDraft();
    } catch (error) { toast(error.message); }
    finally {
      enhancing = false;
      $('song-write').textContent = 'Write lyrics & style';
      syncSongTools();
      renderActiveModelBar();
    }
  };
}
async function enhancePrompt() {
  const input = $('prompt-input');
  const button = $('enhance-btn');
  if (button.disabled) return;
  if (!input.value.trim()) {
    input.focus();
    return toast('Enter a prompt to enhance.');
  }
  const original = input.value;
  const refs = structuredClone(state.attachments.image_refs);
  const revision = draftRevision;
  const signature = JSON.stringify(generationPayload());
  const {prompt_parts, prompt_raw, ...request} = JSON.parse(signature);
  const linked = mentionsSupportedByModel() && refs.length && hasMentions(original);
  request.prompt = linked ? resolveMentions(original) : original;
  const current = () => revision === draftRevision && state.schemas.has(state.activeModel) &&
    signature === JSON.stringify(generationPayload());
  const panel = $('enhance-review');
  panel.hidden = true;
  enhancing = true;
  button.textContent = 'Enhancing…';
  renderActiveModelBar();
  try {
    const result = await api('api/enhance', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(request),
    });
    if (!current()) return toast('The draft changed. Enhance again to use the current inputs.');
    const recovered = linked || (mentionsEnabledForTask() && hasMentions(result.prompt))
      ? recoverMentions(original, result.prompt, refs.length)
      : {enhanced:result.prompt, review:[], count:0};
    const apply = enhanced => {
      panel.hidden = true;
      if (!current()) return toast('Draft changed. Enhance again.');
      undoEnhancement = {original, enhanced, refs, customInstructions};
      input.value = enhanced;
      $('undo-enhance').classList.remove('hidden');
      draftRevision++;
      saveDraft();
      renderActiveModelBar();
      toast(recovered.review.length ? 'Review reference links before generating.'
        : recovered.changed ? 'Enhanced — mention counts changed'
        : linked ? 'Enhanced — ' + recovered.count + ' mentions kept' : 'Enhanced');
    };
    if (!recovered.review.length) return apply(recovered.enhanced);
    const names = recovered.review.map(n => '@Image' + n).join(', ');
    panel.textContent = 'Missing, new or ambiguous references: ' + names;
    const preview = document.createElement('p');
    preview.textContent = recovered.enhanced;
    panel.append(preview);
    const action = (label, fn) => {
      const btn = document.createElement('button');
      btn.className = 'small-btn';
      btn.textContent = label;
      btn.onclick = fn;
      panel.append(btn);
    };
    action('Apply anyway', () => apply(recovered.enhanced + recovered.missing.map(n => ' @MissingImage' + n).join('')));
    if (recovered.missing.length) {
      const tokens = recovered.missing.map(n => '@Image' + n).join(', ');
      action('Insert ' + tokens, () => apply(recovered.enhanced + '\nUse ' + tokens + ' as reference.'));
    }
    action('Keep original prompt', () => { panel.hidden = true; input.focus(); });
    panel.hidden = false;
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    enhancing = false;
    button.textContent = editKind() === 'character_swap' ? '✦ Enhance swap prompt' : '✦ Enhance prompt';
    renderActiveModelBar();
  }
}

let promptHistory = loadJson(STORAGE_PROMPT_HISTORY, []);

function renderPromptHistory() {
  const menu = $('prompt-history-list');
  if (!menu) return;
  menu.replaceChildren();
  if (!promptHistory.length) {
    const empty = document.createElement('div');
    empty.className = 'muted';
    empty.style.padding = '6px 10px';
    empty.textContent = 'No recent prompts yet.';
    menu.appendChild(empty);
    return;
  }
  for (const entry of promptHistory) {
    const text = entry.text ?? entry;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.setAttribute('role', 'menuitem');
    const refs = entry.refs || [];
    btn.title = text;
    btn.textContent = refs.length ? 'Use text only · ' + text : text;
    const recall = restore => {
      mutateRefs({type:'history', text, origin:refs, refs:restore ? refs : null, quiet:true});
      inputsChanged();
      closeActionMenus();
      $('prompt-input').focus();
    };
    btn.onclick = () => recall(false);
    menu.appendChild(btn);
    if (refs.length && task && entry.task === task[0] && mentionsEnabledForTask()) {
      const restore = btn.cloneNode(false);
      restore.textContent = 'Restore with references · ' + refs.map(r => r.label || r.name || r.path).join(', ');
      restore.onclick = async () => {
        if (await checkSavedRefs(refs)) recall(true);
      };
      menu.appendChild(restore);
    }
  }
}

function recordPromptHistory(entry) {
  if (!entry.text) return;
  promptHistory = [entry, ...promptHistory.filter(p => JSON.stringify(p) !== JSON.stringify(entry))].slice(0, 20);
  saveJson(STORAGE_PROMPT_HISTORY, promptHistory);
  renderPromptHistory();
}

async function submitGeneration() {
  if (pipelines?.active()) return;
  if (!state.activeModel) {
    toast('Select a model first.', 'error');
    return;
  }
  const btn = $('generate-btn');
  if (btn.disabled || submitting) return;
  const selected = getActiveModelRecord();
  const activePreset = activeProfile();
  const presetNeedsDl = activePreset?.files.some(f => f.status === 'download');
  if ((!isModelAvailable(selected) || presetNeedsDl) &&
      !(await studioConfirm('Download needed', task[0] === soundtrackTask
        ? 'WanGP needs to download ' + selected.name + (selected.download_size_bytes > 0 ? ' (~' + formatBytes(selected.download_size_bytes) + ')' : '') + ' or its dependencies before generating a preview. Continue?'
        : (() => {
            const parts = [];
            if (!isModelAvailable(selected)) parts.push('model' + (selected.download_size_bytes > 0 ? ' (~' + formatBytes(selected.download_size_bytes) + ')' : ''));
            if (presetNeedsDl) parts.push('preset files' + (activePreset.download_size_bytes > 0 ? ' (~' + formatBytes(activePreset.download_size_bytes) + ')' : ''));
            return 'The ' + parts.join(' and ') + ' may need downloads. Continue with generation?';
          })(), 'Continue'))) return;
  if (selected !== getActiveModelRecord()) return;
  submitting = true;
  btn.disabled = true;
  try {
    const payload = generationPayload();
    if (payload.task_name === soundtrackTask) payload.soundtrack_download = !isModelAvailable(getActiveModelRecord());
    const historyEntry = {text:$('prompt-input').value.trim(), refs:structuredClone(state.attachments.image_refs), task:task[0]};
    if (composePrompt().errors.length) return toast('Repair broken mentions before generating.', 'error');
    if (!audioSource && !$('neg-prompt-input').disabled)
      payload.negative_prompt = [...new Set([payload.negative_prompt, patch.prompts.negative_prompt].map(s=>s?.trim()).filter(Boolean))].join(' ');
    saveDraft();
    await queueRequest(structuredClone({payload, mode:state.mode, draft:drafts[task[0]],
      preset:state.presetId, tuning:patch, overrides:state.overridesByModel[tuningKey()] || {}}));
    recordPromptHistory(historyEntry);
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    submitting = false;
    renderActiveModelBar();
  }
}

function upsertJob(job) {
  const idx = state.jobs.findIndex((j) => j.id === job.id);
  if (idx >= 0 && job.pipeline_id && job.attempt > state.jobs[idx].attempt) {
    state.jobs[idx] = job;
    renderJobs();
    return;
  }
  if (idx >= 0 && ['done', 'error', 'cancelled'].includes(state.jobs[idx].status) &&
      !(state.jobs[idx].soundtrack_ready && job.soundtrack_ready === false)) return;
  if (idx >= 0 && (job.status === 'queued' ||
      (state.jobs[idx].status === 'cancelling' && job.status === 'running'))) return;
  if (idx >= 0 && ['running', 'cancelling'].includes(job.status)) job.preview = state.jobs[idx].preview;
  if (job.status === 'error') toast(job.error || 'Generation failed', 'error', [
    {label:'View queue', onClick:() => showPanel('queue')},
  ]);
  if (!isActiveJob(job)) job.finished_at ??= Date.now() / 1000;
  if (job.status === 'done' && ['image', 'video'].includes(job.media_type) && $('follow').checked) compareItem = null;
  continueCut(job).catch(err => toast(err.message, 'error'));
  if (idx >= 0) state.jobs[idx] = job;
  else state.jobs.unshift(job);
  renderJobs();
  if (job.soundtrack_ready) {
    if ($('follow').checked && task?.[0] === soundtrackTask && !document.querySelector('dialog[open]')) reviewSoundtrack(job);
    else toast('Soundtrack preview ready', 'info', [{label:'Review', onClick:()=>reviewSoundtrack(job)}]);
  }
}

async function refreshGallery(outputName) {
  try {
    const query = $('gallery-search')?.value.trim() || '';
    const kind = $('gallery-filter')?.value || 'all';
    const data = await api(
      `api/gallery?limit=${state.galleryLimit}&q=${encodeURIComponent(query)}&kind=${encodeURIComponent(kind)}`,
    );
    state.gallery = data.items || [];
    state.galleryTotal = data.total ?? state.gallery.length;
    state.galleryFilteredTotal = data.filtered_total ?? state.gallery.length;
    state.galleryHasMore = Boolean(data.has_more);
    const livePaths = new Set(state.gallery.map(i => i.path));
    for (const p of [...state.selectedPaths]) {
      if (!livePaths.has(p)) state.selectedPaths.delete(p);
    }
    for (const item of state.gallery) seedMediaMeta(item);
    renderGallery();
    const output = state.gallery.find(item => item.name === outputName);
    if (output && $('follow').checked && visibleItems.includes(output)) {
      const job = state.jobs.find(j => (j.upscale_source || j.edit_source) && j.outputs?.some(f => f.split(/[\\/]/).pop() === outputName));
      if (job) {
        const original = job.upscale_source || job.edit_source;
        const fallbackKind = /\.(mp4|webm|mov|mkv|avi|gif)$/i.test(original) ? 'video' : 'image';
        compareItem = state.gallery.find(i => i.path === original) ||
          { kind: fallbackKind, name: 'Original', path: original };
      }
      // A gallery notification can arrive after the crop response has opened comparison.
      if (!job && output.path===previewItem?.path && compareItem && $('preview').classList.contains('wiping')) return;
      browseOutput(output);
      if (job) {
        $('preview').classList.add('wiping');
        $('divider').value = '50';
        updateView();
      }
    }
  } catch {
    toast('Could not refresh recent generations.', 'error');
  }
}

function debounce(fn, delay = 120) {
  let timer;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}

function isActiveJob(job) {
  return ['queued', 'running', 'cancelling'].includes(job.status);
}

// The snapshot owns membership. Keep jobs added or updated while it was in flight.
// Preview events can arrive before the first snapshot containing their job.
function reconcileJobs(incoming, before, previews) {
  const jobs = new Map(incoming.map(job => [job.id, job]));
  for (const local of state.jobs) {
    const remote = jobs.get(local.id);
    if (before.get(local.id) === local || (remote && !isActiveJob(remote))) continue;
    if (remote?.status === 'cancelling' && isActiveJob(local)) continue;
    jobs.set(local.id, {...local, preview: isActiveJob(local) ? local.preview ?? remote?.preview : null});
  }
  for (const [id, preview] of previews) {
    const job = jobs.get(id);
    if (job && isActiveJob(job)) job.preview = preview;
  }
  return [...jobs.values()].sort((a, b) => b.created_at - a.created_at);
}

let wsConnectedOnce = false;
function connectEvents() {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const basePath = location.pathname.endsWith('/') ? location.pathname : `${location.pathname}/`;
  const ws = new WebSocket(`${proto}//${location.host}${basePath}api/events`);
  let pendingPreviews = new Map();
  ws.addEventListener('open', async () => {
    const reconnected = wsConnectedOnce;
    wsConnectedOnce = true;
    const before = new Map(state.jobs.map(job => [job.id, job]));
    try {
      const data = await api('api/jobs');
      if (ws.readyState !== WebSocket.OPEN) return;
      state.jobs = reconcileJobs(data.jobs, before, pendingPreviews);
      jobsLoaded = true;
      renderJobs();
      if (reconnected) refreshGallery();
    } catch {
      ws.close(); // Retry the snapshot on a new connection.
    } finally {
      pendingPreviews = null;
    }
  });
  ws.addEventListener('message', (ev) => {
    try {
      const msg = JSON.parse(ev.data);
      if (msg.type === 'preview') {
        const preview = {image: msg.image || null, video: msg.video || null};
        pendingPreviews?.set(msg.id, preview);
        const job = state.jobs.find(j => j.id === msg.id);
        if (job && ['queued', 'running'].includes(job.status)) {
          job.preview = preview;
          renderLivePreview();
          pipelines?.progress();
        }
      }
      if (msg.type === 'job' && msg.job) upsertJob(msg.job);
      if (msg.type === 'deleted') removeGalleryImage(msg.path);
      if (msg.type === 'gallery') refreshGallery(msg.image);
    } catch {
      // ignore malformed event
    }
  });
  ws.addEventListener('close', () => setTimeout(connectEvents, 2500));
}

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function saveTuning() {
  if (!state.activeModel) return;
  const key = 'studio.tuning.' + state.activeModel;
  const { presets = {}, byTask = {} } = loadJson(key, {});
  presets[task[0]] = state.presetId;
  byTask[task[0]] = state.loras;
  saveJson(key, { presets, byTask });
  rememberWork();
  renderProfileBar();
}

function removeGalleryImage(path) {
  if (state.lightboxItem?.path === path) $('lightbox').close();
  if (compareItem?.path === path) compareItem = null;
  state.selectedPaths.delete(path);
  if (starred.delete(path)) saveJson('studio.starred', [...starred]);
  for (const ref of state.attachments.image_refs) {
    if (ref.path === path) {
      ref.missing = true;
      delete ref.path;
    }
  }
  for (const [slot, file] of Object.entries(state.attachments)) {
    if (slot === 'image_refs' || file?.path !== path) continue;
    state.attachments[slot] = slot === 'video_mask' ? {missing:true, name:file.name} : null;
    if (slot === 'image_guide') state.attachments.image_mask = null;
  }
  if (task) {
    renderAttachmentChips();
    renderActiveModelBar();
    renderReadout();
    saveDraft();
  }
  const existed = state.gallery.some(item => item.path === path);
  state.gallery = state.gallery.filter(item => item.path !== path);
  if (existed) {
    if (state.galleryTotal > 0) state.galleryTotal -= 1;
    if (state.galleryFilteredTotal > 0) state.galleryFilteredTotal -= 1;
  }
  renderGallery();
}

async function restoreSettings(saved, item) {
  if (saved.kind === 'pipeline') return pipelines.restore(saved.recipe);
  const savedAttachments = saved.attachments || {};
  const savedFields = saved.fields || {};
  const savedLoras = Array.isArray(saved.loras) ? saved.loras : [];
  if (saved.task === soundtrackTask && savedAttachments.video_source) {
    savedAttachments.video_source.soundMode = saved.soundtrack_mode;
    savedAttachments.video_source.soundVolume = saved.soundtrack_volume;
  }
  const model = state.models.find(m => m.model_type === saved.model_type);
  if (!model) throw new Error('The saved model is unavailable.');
  const targetMode = saved.media_type || model.media_type;
  const schema = state.schemas.get(model.model_type) || await api('api/models/' + encodeURIComponent(model.model_type));
  state.schemas.set(model.model_type, schema);
  const needsRes = targetMode === 'image' || targetMode === 'video';
  const resolution = [saved.resolution, schema.defaults?.resolution, STANDARD_RES['16:9']['720p']]
    .find(value => typeof value === 'string' && /^\d{2,5}x\d{2,5}$/.test(value)
      && value.split('x').every(n => Number(n) >= 16 && Number(n) <= 16384));
  const [width, height] = resolution.split('x').map(Number);
  const distance = aspect => {
    const [w, h] = aspect.split(':').map(Number);
    return Math.abs(width / height - w / h);
  };
  const aspect = Object.keys(STANDARD_RES).sort((a, b) => distance(a) - distance(b))[0];
  const tier = Object.keys(STANDARD_RES[aspect]).find(key => STANDARD_RES[aspect][key] === resolution);
  const durPreset = targetMode === 'video' && saved.duration_s
    ? ([...$('duration-select').options].find(o => o.value !== 'auto' && o.value !== 'custom' && Math.abs(Number(o.value) - saved.duration_s) < 0.05)?.value || 'custom')
    : initial['duration-select'];
  const values = {
    ...initial,
    'music-style': saved.alt_prompt || '',
    'audio-duration': saved.duration_s ?? '',
    'audio-strength': saved.audio_scale ?? 0.5,
    'image-framing': 'manual',
    'editor-size': saved.edit_size || 'source',
    'prompt-input': saved.prompt_parts?.authored ?? saved.prompt ?? '',
    'neg-prompt-input': saved.negative_prompt || '',
    'seed-input': String(saved.seed ?? -1),
    'aspect-select': aspect,
    'res-tier-select': targetMode === 'video' ? resolution : needsRes ? (tier || resolution) : initial['res-tier-select'],
    'duration-select': durPreset,
    'duration-custom': targetMode === 'video' && saved.duration_s ? String(Number(saved.duration_s.toFixed(2))) : initial['duration-custom'],
    'extend-keep-frames': saved.keep_frames_video_source != null ? String(saved.keep_frames_video_source) : '',
    'video-edit-mode': saved.video_edit_mode || saved.image_edit_mode || '',
    'video-edit-strength': saved.denoising_strength != null ? String(saved.denoising_strength) : initial['video-edit-strength'],
  };
  let restoredOutpaintMode = 'ratio';
  if (saved.task === 'Outpaint a video' || saved.task === 'Outpaint image') {
    restoredOutpaintMode = saved.video_outpaint_mode || 'ratio';
    if (restoredOutpaintMode === 'ratio') {
      if (saved.video_outpaint_ratio) values['outpaint-ratio'] = saved.video_outpaint_ratio;
      if (saved.video_outpaint_margins && [...$('outpaint-anchor').options].some(o => o.value === saved.video_outpaint_margins)) {
        values['outpaint-anchor'] = saved.video_outpaint_margins;
      }
    } else if (saved.video_outpaint_margins) {
      const parts = String(saved.video_outpaint_margins).split(/\s+/);
      if (parts.length === 4) {
        ['outpaint-top', 'outpaint-bottom', 'outpaint-left', 'outpaint-right'].forEach((id, i) => {
          values[id] = parts[i];
        });
      }
    }
  }
  const overrides = {};
  for (const field of schema.fields || []) {
    if (!sliderOwns(field.key) && savedFields[field.key] != null) overrides[field.key] = savedFields[field.key];
  }
  state.overridesByModel[model.model_type] = overrides;
  saveJson(STORAGE_OVERRIDES, state.overridesByModel);
  const restored = { model: model.model_type, controls: saved.controls || {}, referenceMode: saved.reference_mode };
  if (targetMode === 'video') {
    restored.frames = saved.video_length;
    restored.duration = saved.duration_s;
  }
  const refsList = Array.isArray(savedAttachments.image_refs) ? savedAttachments.image_refs : [];
  if (refsList.length || ['Edit with references', 'Reference to video', 'Remake a video', 'Image to 3D'].includes(saved.task)) {
    const nextRefs = refsList.length ? refsList : [{ missing: true, name: '' }];
    savedAttachments.image_refs = nextRefs;
    if (nextRefs.some(ref => ref.missing)) {
      restored.source = { path: item.path, revision: item.revision };
    }
  }
  const audioValues = { ...values };
  if (saved.audio_scale != null) audioValues['audio-strength'] = saved.audio_scale;
  if (saved.duration_s != null) audioValues['audio-duration'] = saved.duration_s;
  const restoredAudio = {
    model: saved.model_type,
    flags: saved.audio_prompt_type,
    mode: saved.model_mode,
    negative: saved.negative_prompt != null,
    values: audioValues,
  };
  await setMode(targetMode, saved.task, {
    upscale: saved.task === 'AI Upscale' ? {
      'upscale-scale': [...$('upscale-scale').options].some(o => o.value === String(saved.upscale_scale))
        ? String(saved.upscale_scale) : 'custom',
      'upscale-custom': saved.upscale_scale,
      'upscale-detail': saved.upscale_detail,
      'upscale-strength': saved.denoising_strength,
      'upscale-tiled': saved.upscale_tiled,
      ...Object.fromEntries(preserveKeys.map(key => ['upscale-' + key, saved.upscale_preserve?.includes(key)])),
    } : undefined,
    audio: restoredAudio,
    customInstructions: saved.prompt_parts?.custom ?? !!saved.prompt,
    values,
    restored,
    outpaintMode: restoredOutpaintMode,
    attachments: { image_refs: [], ...savedAttachments },
  });
  state.presetId = '';
  patch = presetBase(defaultProfile);
  patch.prompts.prompt = saved.prompt_parts?.preset || "";
  if (model.audio_controls) initAudio(schema, defaultProfile, restoredAudio);
  state.loras = savedLoras.filter(lora => (schema.loras || []).includes(lora.file));
  saveTuning();
  renderInspectorModel(schema);
  renderActiveModelBar();
  const missing = savedLoras.filter(lora => !(schema.loras || []).includes(lora.file));
  const notices = [saved.variation ? 'Variation ready · Press Generate to use a random seed' : 'Settings restored'];
  if (needsRes && saved.resolution && resolution !== saved.resolution) notices.push('Using fallback size ' + resolution);
  if (missing.length) notices.push('Missing LoRAs: ' + missing.map(l => l.file).join(', '));
  if ($('attention').textContent) notices.push($('attention').textContent);
  toast(notices.join(' · '));
}

async function imageAction(button, isVariation = false, explicitItem = null, forceDelete = false) {
  const item = explicitItem || (button?.closest('#lightbox') ? state.lightboxItem : previewItem);
  if (!item) return;
  const deleting = forceDelete || Boolean(button?.classList.contains('delete-image'));
  if (!item.revision) return toast('Restart Wan2GP to load the new Studio gallery actions.', 'error');
  if (button) button.disabled = true;
  try {
    const data = await api('api/gallery/' + (deleting ? 'delete' : 'settings'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: item.path, revision: item.revision }),
    });
    if (deleting) {
      if ($('lightbox').open) $('lightbox').close();
      removeGalleryImage(item.path);
      const undoActions = data.trash_id ? [{
        label: 'Undo',
        onClick: async () => {
          try {
            const restored = await api('api/gallery/restore-trash', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ trash_id: data.trash_id }),
            });
            await refreshGallery(restored.restored);
            const found = state.gallery.find(g => g.name === restored.restored || g.path === restored.restored);
            if (found) browse(found);
            toast('Restored “' + restored.restored + '”.');
          } catch (err) {
            toast(err.message, 'error');
          }
        },
      }] : [];
      toast('Moved “' + item.name + '” to trash.', 'info', undoActions);
    } else if (data.kind === 'export_video') {
      await openExport(data.recipe, data.recipe);
    } else if (data.kind === 'crop_image') {
      openMediaEditor(data.recipe, null, data.recipe);
    } else if (data.kind === 'crop_video') {
      if (isVariation) return toast('Open the source to create a variation.');
      await openCut(data.recipe, data.recipe);
    } else if (data.kind === 'enhance' && !isVariation) {
      if ($('lightbox').open) $('lightbox').close();
      const srcPath = data.source && !data.source.missing ? data.source.path : null;
      const srcItem = srcPath ? state.gallery.find(g => g.path === srcPath) || (data.source.revision ? data.source : null) : null;
      const target = srcItem || item;
      const label = [data.preset_label, data.engine_label].filter(Boolean).join(' · ') || 'Enhance quality';
      await openEnhanceQualityMenu(target, { preset: data.preset, engine: data.engine, strength: data.strength });
      toast(`Restored ${label} (${Math.round(Number(data.strength ?? 100))}%). Pick a method to run again.`);
    } else if (data.kind === 'postprocess' && !isVariation) {
      if ($('lightbox').open) $('lightbox').close();
      const srcPath = data.source && !data.source.missing ? data.source.path : null;
      const srcItem = srcPath ? state.gallery.find(g => g.path === srcPath) || (data.source.revision ? data.source : null) : null;
      const target = srcItem || (srcPath
        ? { path: srcPath, name: data.source.name || srcPath, kind: data.media_type || item.kind, revision: item.revision }
        : item);
      if (!srcItem && srcPath) {
        if (!await openUpscaleDialog(item, { processId: data.process_id, parameters: data.parameters, secondary:data.secondary })) return;
        toast(`Reopened ${data.label || data.process_id} (source “${data.source.name}” not in History).`);
      } else if (data.source?.missing) {
        if (!await openUpscaleDialog(item, { processId: data.process_id, parameters: data.parameters, secondary:data.secondary })) return;
        toast(`Original source “${data.source.name || 'file'}” is missing; preselected ${data.label || data.process_id} on current item.`);
      } else {
        if (!await openUpscaleDialog(target, { processId: data.process_id, parameters: data.parameters, secondary:data.secondary })) return;
        toast(`Preselected ${data.label || data.process_id} on source “${target.name}”.`);
      }
    } else {
      if (isVariation || button?.id === 'variation') Object.assign(data, {seed:-1, variation:true});
      setFocus(false);
      showComposer(true);
      await restoreSettings(data, item);
      $('lightbox').close();
    }
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    if (button) button.disabled = false;
  }
}

function slotKinds(slot) {
  return slot === 'video_mask' ? ['image', 'video'] : [slot.split('_')[0]];
}

function chooseAttachment(slot) {
  state.pendingAttachSlot = slot;
  const input = $('attach-file-input');
  input.value = '';
  input.multiple = slot === 'image_refs' && !state.pendingReplacement;
  input.accept = slotKinds(slot).flatMap(kind => [kind + '/*', ...uploadExtensions[kind]]).join(',');
  input.click();
}

function bindEvents() {
  document.querySelectorAll('.restore-image, .delete-image').forEach(button => {
    button.onclick = () => imageAction(button);
  });
  document.querySelectorAll('.remix-btn').forEach(button => {
    button.onclick = () => {
      closeActionMenus();
      reusePromptAndSeed(button.closest('#lightbox') ? state.lightboxItem : previewItem);
    };
  });
  document.querySelectorAll('.compare-source-btn').forEach(button => {
    button.onclick = () => {
      closeActionMenus();
      compareWithOriginal(button.closest('#lightbox') ? state.lightboxItem : previewItem);
    };
  });
  document.querySelectorAll('.show-source-btn').forEach(button => {
    button.onclick = () => {
      closeActionMenus();
      showSource(button.closest('#lightbox') ? state.lightboxItem : previewItem);
    };
  });
  $('inspect').onclick = () => openLightbox(previewItem);
  document.addEventListener('mouseover', (e) => {
    const wrap = e.target.closest('.action-menu .menu-sub-wrap');
    if (!wrap) return;
    const sub = wrap.querySelector(':scope > .menu-sub');
    if (!sub) return;
    if (wrap.classList.contains('enhance-quality-sub-wrap')) {
      const inLightbox = Boolean(wrap.closest('#lightbox'));
      renderEnhanceQualitySubmenu(sub, () => (inLightbox ? state.lightboxItem : previewItem), closeActionMenus);
    }
    if (!sub.classList.contains('hidden')) return;
    document.querySelectorAll('.action-menu .menu-sub').forEach(el => {
      if (el !== sub && !el.contains(wrap)) el.classList.add('hidden');
    });
    sub.classList.remove('hidden');
    wrap.querySelector(':scope > button')?.setAttribute('aria-expanded', 'true');
    positionSubmenu(wrap, sub);
  });
  document.querySelectorAll('.image-actions > button[data-image-action="variation"], .image-actions > button[data-video-action="variation"]')
    .forEach(btn => btn.onclick = () => imageAction(btn, true));
  $('preview-variation-btn').onclick = () => { closeActionMenus(); imageAction($('preview-variation-btn'), true); };
  $('lb-variation-btn').onclick = () => imageAction($('lb-variation-btn'), true);
  $('audio-use-ref-btn').onclick = () => previewItem && receiveMedia(null, previewItem, null, null);
  $('lb-audio-use-ref-btn').onclick = async () => {
    if (!state.lightboxItem) return;
    $('lightbox').close();
    await receiveMedia(null, state.lightboxItem, null, null);
  };
  $('preview-copy-prompt').onclick = () => {
    if (previewItem?.settings?.prompt)
      navigator.clipboard.writeText(previewItem.settings.prompt).then(() => toast('Prompt copied.'));
    else toast('No prompt saved for this result.', 'error');
  };
  $('compare').onclick = () => {
    closeActionMenus();
    if (!compareItem && !canCompareItem(previewItem)) {
      return toast('Comparison is only supported for image and video results.');
    }
    compareItem = compareItem ? null : previewItem;
    if (compareItem) toast('Choose a second result below.');
    preview(previewItem);
  };
  $('lightbox').addEventListener('cancel', (e) => {
    const openTrigger = $('lightbox').querySelector('.action-menu .menu-trigger[aria-expanded="true"]');
    if (openTrigger) {
      e.preventDefault();
      closeActionMenus();
      openTrigger.focus();
    }
  });
  $('lightbox').onclose = () => {
    const video = $('lightbox-media').querySelector('video');
    const previewEl = [...$('preview').querySelectorAll('video')].at(-1);
    if (video && previewEl && state.lightboxItem?.path === previewItem?.path) previewEl.currentTime = video.currentTime;
    releaseMediaElements($('lightbox-media'));
    $('lightbox-media').replaceChildren();
  };
  $('upscale-controls').oninput = event => {
    if (event.target.id === 'upscale-detail') {
      $('upscale-strength').value = {faithful:0.2, balanced:0.3, creative:0.55}[event.target.value];
    }
    renderUpscaleControls();
    saveDraft();
    if (['upscale-tiled','upscale-scale','upscale-custom'].includes(event.target.id)) renderReadout();
  };
  $('editor-size').onchange = renderReadout;
  $('image-framing').onchange = () => {
    state.referenceMode = '';
    if (state.restored) delete state.restored.referenceMode;
    renderTaskControls();
    saveDraft();
  };
  $('submitted').ontoggle = refreshPromptPreview;
  document.addEventListener('input', refreshPromptPreview);
  document.addEventListener('change', refreshPromptPreview);
  $('instruction-mode').onchange = e => {
    customInstructions = e.target.checked;
    inputsChanged();
  };
  $('build-edit').onclick = async () => {
    const instructions = buildEditPrompt().replace(/\bimage (\d+)\b/gi, '@Image$1');
    if (!await studioConfirm('Insert reference instructions?', instructions, 'Insert')) return;
    const input = $('prompt-input');
    input.value = [instructions, input.value].filter(Boolean).join(' ');
    customInstructions = true;
    inputsChanged();
    input.focus();
  };
  $('neg-prompt-input').addEventListener('input', () => { negativeEdited = true; });
  $('music-style').addEventListener('input', renderActiveModelBar);
  $('audio-duration').oninput = renderReadout;
  $('task').onchange = () => {
    if ($('task').value.startsWith('pipe:')) return pipelines.select($('task').value.slice(5));
    setMode(state.mode, $('task').value);
  };
  for (const id of draftFields) $(id).addEventListener('input', () => {
    saveDraft(); rememberWork(); renderProfileBar();
  });
  for (const id of ['installed', 'favorites']) $(id).onchange = renderModelPickerList;
  $('inspector').addEventListener('change', saveTuning);
  $('lora-box').addEventListener('click', () => { saveTuning(); renderActiveModelBar(); });
  document.querySelectorAll('.mode-tab').forEach((btn) => {
    btn.addEventListener('click', () => setMode(btn.dataset.mode));
  });
  $('model-picker-btn').addEventListener('click', openModelPicker);
  $('model-search-input').addEventListener('input', debounce(renderModelPickerList));
  $('show-incompatible-toggle').addEventListener('change', renderModelPickerList);
  $('aspect-select').addEventListener('change', () => {
    clearExactSize();
    saveDraft();
    renderReadout();
  });
  $('res-tier-select').addEventListener('change', renderReadout);
  $('duration-select').addEventListener('change', () => {
    renderTaskControls();
    saveDraft();
  });
  $('duration-custom').addEventListener('input', () => {
    saveDraft();
    renderReadout();
  });
  $('ref-view').addEventListener('close', () => $('ref-view-body').replaceChildren());
  $('gallery-search').addEventListener('input', debounce(() => refreshGallery(), 180));
  $('gallery-filter').addEventListener('change', () => refreshGallery());
  $('neg-toggle-btn').addEventListener('click', () => $('neg-prompt-input').classList.toggle('hidden'));
  $('enhance-btn').onclick = enhancePrompt;
  initSongTools();
  $('undo-enhance').onclick = async () => {
    const snapshot = undoEnhancement;
    if (!snapshot) return;
    const input = $('prompt-input');
    const refs = state.attachments.image_refs;
    if (input.value !== remapText(snapshot.enhanced, snapshot.refs, refs) &&
        !await studioConfirm('Undo Enhance', 'Discard edits since enhancement?', 'Undo')) return;
    if (snapshot !== undoEnhancement) return;
    input.value = remapText(snapshot.original, snapshot.refs, refs);
    customInstructions = snapshot.customInstructions;
    draftRevision++;
    undoEnhancement = null;
    $('undo-enhance').classList.add('hidden');
    saveDraft();
    renderActiveModelBar();
  };
  $('prompt-input').addEventListener('input', (e) => {
    draftRevision++;
    $('enhance-review').hidden = true;
    if (mentionsEnabledForTask() && hasMentions(e.target.value)) { customInstructions = true; saveDraft(); }
    if (!e.isComposing) updateMentionPicker();
    renderActiveModelBar();
  });
  $('prompt-input').addEventListener('compositionend', () => {
    updateMentionPicker();
    renderActiveModelBar();
  });
  for (const ev of ['keyup', 'click', 'select', 'blur']) {
    $('prompt-input').addEventListener(ev, () => {
      if (ev === 'blur') setTimeout(() => { if (document.activeElement !== $('prompt-input')) closeMentionPicker(); }, 120);
      updateMentionBadgesAndHighlight();
    });
  }
  $('generate-btn').addEventListener('click', submitGeneration);
  $('seed-random-btn').addEventListener('click', () => {
    $('seed-input').value = '-1';
    saveDraft();
    rememberWork();
    renderProfileBar();
    toast('Seed set to random (-1).');
  });
  $('prompt-input').addEventListener('keydown', (e) => {
    if (e.isComposing) return;
    if (mentionPickerState.open) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        const n = mentionPickerState.items.length;
        mentionPickerState.index = (mentionPickerState.index + (e.key === 'ArrowDown' ? 1 : n - 1)) % n;
        const buttons = [...$('mention-picker').querySelectorAll('.mention-option')];
        buttons.forEach((b, i) => {
          b.classList.toggle('active', i === mentionPickerState.index);
          b.setAttribute('aria-selected', String(i === mentionPickerState.index));
          if (i === mentionPickerState.index) b.scrollIntoView({block:'nearest'});
        });
        $('prompt-input').setAttribute('aria-activedescendant', 'mention-opt-' + mentionPickerState.index);
        return;
      }
      if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault();
        const picked = mentionPickerState.items[mentionPickerState.index];
        if (picked) insertMentionToken(picked.pos);
        return;
      }
      if (e.key === 'Escape' || e.key === ' ') {
        if (e.key === 'Escape') e.preventDefault();
        closeMentionPicker();
        return;
      }
    }
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      e.preventDefault();
      submitGeneration();
    }
  });

  setupWorkspace();

  setupProfiles();
  $('lora-add-btn').addEventListener('click', () => {
    const file = $('lora-select').value;
    if (!file) return;
    const profile = activeProfile();
    const presetRow = profile && inheritedRows(profile).find(f => f.file === file);
    if (presetRow) {
      // Adding a LoRA that is part of the preset overrides that preset entry
      // in place (strength kept) instead of creating a duplicate row.
      patch.edits = patch.edits.filter(e => e.index !== presetRow.index);
      patch.edits.push({index:presetRow.index, file, strength:presetRow.strength});
      rememberWork();
      renderActiveLoras();
      renderActiveModelBar();
      toast('Preset LoRA overridden: ' + file + ' (strength kept, adjust or reset it below)');
      return;
    }
    if (state.loras.some((l) => l.file === file)) {
      toast('LoRA already added: ' + file);
      return;
    }
    state.loras.push({ file, multiplier: 1.0 });
    renderActiveLoras();
  });
  $('reset-overrides-btn').addEventListener('click', () => {
    if (!state.activeModel) return;
    delete state.overridesByModel[tuningKey()];
    state.restored = null;
    saveDraft();
    saveJson(STORAGE_OVERRIDES, state.overridesByModel);
    const schema = state.schemas.get(state.activeModel);

    saveTuning();
    if (schema) renderInspectorModel(schema);
    renderActiveModelBar();
  });

  // Attachment upload triggers + drag-and-drop
  $('mention-hint').onclick = () => insertAtCaret();
  $('add-files').onclick = () => { state.pendingReplacement = null; chooseAttachment('image_refs'); };
  $('browse-uploads').onclick = () => browseReferences('uploads');
  $('browse-history').onclick = () => browseReferences('history');
  async function browseReferences(source) {
    const list = $('previous-uploads');
    if (list.childNodes.length && list.dataset.source === source) return list.replaceChildren();
    list.dataset.source = source;
    list.replaceChildren();
    try {
      const {items} = source === 'uploads' ? await api('api/reference-uploads')
        : {items:state.gallery.filter(i=>i.kind === 'image')};
      if (list.dataset.source !== source) return;
      if (!items.length) list.textContent = 'No images available.';
      for (const item of items) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'small-btn';
        const img = document.createElement('img');
        img.src = 'api/file?path=' + encodeURIComponent(item.path);
        img.draggable = false;
        img.alt = item.name;
        img.loading = 'lazy';
        button.append(img);
        button.onclick = () => {
          addReference({path:item.path, name:item.name});
          inputsChanged();
        };
        list.append(button);
      }
    } catch (error) {
      toast(error.message, 'error');
    }
  };
  $('save-references').onclick = async () => {
    const restored = state.restored;
    if (!restored?.source || !hasInput('image_refs')) return;
    try {
      await api('api/gallery/link', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...restored.source, references: state.attachments.image_refs.map(ref => ref.path) }),
      });
      delete restored.source;
      saveDraft();
      renderAttachmentChips();
      toast('References saved for this image.');
    } catch (error) {
      toast(error.message, 'error');
    }
  };
  $('attach-file-input').addEventListener('change', async (e) => {
    const files = [...(e.target.files || [])];
    if (!files.length) return;
    try {
      await uploadFilesForSlot(files, state.pendingAttachSlot, state.pendingReplacement);
    } catch (err) {
      if (err?.message && !err.message.startsWith('Wrong file type')) toast(err.message, 'error');
    }
  });
  const trayEl = $('attachment-chips');
  trayEl.addEventListener('dragover', e => {
    const dt = e.dataTransfer;
    if (!dt || e.target.closest('.ref-card')) return;
    const isExternal = dt.types.includes('Files') || dt.types.includes('application/x-studio-gallery');
    if (!isExternal) return;
    e.preventDefault();
    e.stopPropagation();
    trayEl.querySelectorAll('.drop-append').forEach(el => el.classList.remove('drop-append'));
    const tile = e.target.closest('.ref-add-tile');
    (tile || trayEl).classList.add('drop-append');
  });
  trayEl.addEventListener('dragleave', e => {
    if (!trayEl.contains(e.relatedTarget)) {
      trayEl.classList.remove('drop-append');
      trayEl.querySelectorAll('.drop-append').forEach(el => el.classList.remove('drop-append'));
    }
  });
  trayEl.addEventListener('drop', e => {
    const dt = e.dataTransfer;
    trayEl.classList.remove('drop-append');
    trayEl.querySelectorAll('.drop-append').forEach(el => el.classList.remove('drop-append'));
    if (!dt || e.target.closest('.ref-card')) return;
    const isGallery = dt.types.includes('application/x-studio-gallery');
    const isFiles = dt.types.includes('Files');
    if (!isGallery && !isFiles) return;
    e.preventDefault();
    e.stopPropagation();
    $('composer-dock').classList.remove('drag-over');
    const targetSlot = e.target.closest('[data-attach-slot]')?.dataset.attachSlot
      || (task && [...task[1], ...task[2]].includes('image_refs') ? 'image_refs' : null);
    if (isGallery) {
      const item = state.gallery.find(media => media.path === dt.getData('application/x-studio-gallery'));
      if (item) receiveMedia(null, item, targetSlot, null);
    } else if (isFiles) {
      const files = [...(dt.files || [])];
      if (!files.length) return;
      if (files.length > 1 && targetSlot === 'image_refs') uploadFilesForSlot(files, 'image_refs', null);
      else receiveMedia(files[0], null, targetSlot, null);
    }
  });
  const dock = $('composer-dock');
  dock.addEventListener('dragover', (e) => {
    e.preventDefault();
    dock.classList.add('drag-over');
  });
  dock.addEventListener('dragleave', (e) => {
    if (!dock.contains(e.relatedTarget)) dock.classList.remove('drag-over');
  });
  dock.addEventListener('drop', e => {
    e.preventDefault();
    dock.classList.remove('drag-over');
    const path = e.dataTransfer.getData('application/x-studio-gallery');
    const item = state.gallery.find(media => media.path === path);
    const files = [...(e.dataTransfer.files || [])];
    if (!item && !files.length) return;
    const card = e.target.closest('.ref-card');
    const slot = card?.slotName || e.target.closest('[data-attach-slot]')?.dataset.attachSlot;
    if (files.length > 1 && (!slot || slot === 'image_refs') && !card) {
      receiveMultiFiles(files);
    } else {
      receiveMedia(files[0], item, slot, card?.attachment);
    }
  });
  const stage = $('stage');
  const isExternalFileDrop = (e) => !document.querySelector('dialog[open]')
    && e.dataTransfer?.types?.includes('Files')
    && !e.dataTransfer.types.includes('application/x-studio-gallery')
    && !e.dataTransfer.types.includes('application/x-studio-index');
  stage.addEventListener('dragover', (e) => {
    if (!isExternalFileDrop(e)) return;
    e.preventDefault();
    stage.classList.add('drag-over');
  });
  stage.addEventListener('dragleave', (e) => {
    if (!stage.contains(e.relatedTarget)) stage.classList.remove('drag-over');
  });
  stage.addEventListener('drop', (e) => {
    stage.classList.remove('drag-over');
    if (!isExternalFileDrop(e)) return;
    const files = [...(e.dataTransfer.files || [])];
    if (!files.length) return;
    e.preventDefault();
    setFocus(false);
    showComposer(true);
    if (files.length > 1) receiveMultiFiles(files);
    else receiveMedia(files[0]);
  });
  document.addEventListener('paste', e => {
    if (document.querySelector('dialog[open]')) return;
    const files = [...e.clipboardData.files].filter(f => uploadKind(f) === 'image');
    if (!files.length) return;
    e.preventDefault();
    setFocus(false);
    showComposer(true);
    if (files.length > 1) receiveMultiFiles(files);
    else receiveMedia(files[0]);
  });

  $('lb-copy-prompt-btn').addEventListener('click', async () => {
    const text = state.lightboxItem?.settings?.prompt;
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      toast('Prompt copied to clipboard.');
    } catch {
      toast('Clipboard unavailable.', 'error');
    }
  });
  $('shortcuts-btn').addEventListener('click', () => $('shortcuts-dialog').showModal());
  // Prompt history needs the selected task. renderTaskControls populates it after startup.
  // Lightbox actions
  $('lb-remix-btn').addEventListener('click', () => reusePromptAndSeed(state.lightboxItem));
  $('lb-prev-btn').addEventListener('click', () => {
    const idx = visibleItems.findIndex(i => i.path === state.lightboxItem?.path);
    if (idx > 0) {
      const target = visibleItems[idx - 1];
      browse(target);
      openLightbox(target);
    }
  });
  $('lb-next-btn').addEventListener('click', () => {
    const idx = visibleItems.findIndex(i => i.path === state.lightboxItem?.path);
    if (idx >= 0 && idx < visibleItems.length - 1) {
      const target = visibleItems[idx + 1];
      browse(target);
      openLightbox(target);
    }
  });
  $('lb-star-btn').addEventListener('click', () => {
    const item = state.lightboxItem;
    if (!item) return;
    if (!starred.delete(item.path)) starred.add(item.path);
    saveJson('studio.starred', [...starred]);
    const isStarred = starred.has(item.path);
    $('lb-star-btn').textContent = isStarred ? '★' : '☆';
    $('lb-star-btn').classList.toggle('is-starred', isStarred);
    if (previewItem?.path === item.path) $('star-result').textContent = isStarred ? '★' : '☆';
    renderGallery();
  });
  $('lb-compare-btn').addEventListener('click', () => {
    const item = state.lightboxItem;
    if (!item) return;
    $('lightbox').close();
    compareItem = compareItem?.path === item.path ? null : item;
    if (compareItem) toast('Choose a second result in History.');
    preview(item);
  });
}

const workspace = document.querySelector('.workspace');
let visibleItems = [];
const view = { scale: 1, x: 0, y: 0 };
let videoCompareController = null;
const secondView = {...view};
let swapped = false, blinking = false, activePane = 0, dividerMoved = false;

function resetComparison() {
  swapped = blinking = dividerMoved = false;
  activePane = 0;
  $('compare-align').value = 'auto';
  $('compare-link').checked = true;
  $('compare-difference').checked = $('compare-magnify').checked = false;
  $('compare-lens').hidden = true;
  showInspect(false);
}

function showInspect(open) {
  $('compare-settings').classList.toggle('hidden', !open);
  $('compare-options').setAttribute('aria-expanded', String(open));
}

function mediaSize(media, item) {
  const [w, h] = (item?.dimensions || '').split('x').map(Number);
  return [
    media.naturalWidth || media.videoWidth || (Number.isFinite(w) ? w : 0) || 0,
    media.naturalHeight || media.videoHeight || (Number.isFinite(h) ? h : 0) || 0,
  ];
}

// The outer image defines the coordinate system. Undo the crop's rotation
// then flip about the crop centre, even when the saved result was resized.
function comparisonGeometry(items, sizes) {
  const result = items.findIndex((item,i) => item?.lineage?.source === items[1-i]?.path && item?.lineage?.alignment);
  if (result < 0) return null;
  const {kind, box, rotate = 0, flip} = items[result].lineage.alignment;
  if (!['crop','outpaint'].includes(kind) || !Array.isArray(box) || box.length !== 4 ||
      !box.every(Number.isFinite) || ![0,90,180,270].includes(rotate)) return null;
  const inner = kind === 'crop' ? result : 1-result;
  const [w,h] = sizes[1-inner], [x,y,bw,bh] = box;
  if (!(x>=0 && y>=0 && bw>0 && bh>0 && x+bw<=w+.01 && y+bh<=h+.01)) return null;
  return {inner, box, rotate, flip, w, h, kind};
}

function layoutPair(frames, sizes, geometry, mode) {
  const overlap = mode === 'overlap';
  const rect = geometry?.box;
  const [cw,ch] = overlap ? rect.slice(2) : geometry ? [geometry.w, geometry.h] : sizes[1];
  const camera = overlap ? rect : [0,0,cw,ch];
  frames.forEach((frame,i) => {
    const media = frame.firstElementChild;
    const v = i ? secondView : view;
    const W = frame.clientWidth, H = frame.clientHeight;
    const inner = geometry?.inner === i;
    const rotate = inner ? geometry.rotate : 0;
    const flip = inner && geometry.flip;
    const [x,y,w,h] = inner ? rect : [0,0,geometry?.w || cw,geometry?.h || ch];
    const fit = cw > 0 && ch > 0 ? Math.min(W/cw, H/ch) : 1;
    // Keep the same point centered when switching layouts or fullscreen.
    const previous = frame._projection?.canvasFit;
    if (previous > 0 && fit > 0 && Number.isFinite(fit) && fit !== previous) {
      v.x *= fit/previous;
      v.y *= fit/previous;
    }
    const project = Boolean(geometry) || (mode === 'aligned' && cw>0 && ch>0);
    const dx = project ? (x+w/2-camera[0]-cw/2)*fit : 0;
    const dy = project ? (y+h/2-camera[1]-ch/2)*fit : 0;
    const width = project ? (rotate%180 ? h : w)*fit : W;
    const height = project ? (rotate%180 ? w : h)*fit : H;
    const tx = v.x + dx*v.scale, ty = v.y + dy*v.scale;
    const transform = (tx || ty ? 'translate('+tx+'px,'+ty+'px) ' : '') +
      'scale('+v.scale+')' + (flip ? ' scaleX(-1)' : '') + (rotate ? ' rotate(-'+rotate+'deg)' : '');
    Object.assign(media.style, {
      width: width+'px', height: height+'px', left: (W-width)/2+'px', top: (H-height)/2+'px',
      objectFit: project ? 'fill' : 'contain', transform,
      clipPath: overlap && !inner ? 'inset('+[rect[1]/h,1-(rect[0]+rect[2])/w,1-(rect[1]+rect[3])/h,rect[0]/w]
        .map(n=>Math.max(0,n)*100+'%').join(' ')+')' : ''
    });
    frame.dataset.label = i ? 'B' : 'A';
    frame.classList.toggle('front', i === (swapped !== blinking ? 0 : 1));
    frame._clip = overlap && !inner ? [rect[0]/w,rect[1]/h,rect[2]/w,rect[3]/h] : null;
    const [sw, sh] = sizes[i];
    const baseFit = project
      ? (sw > 0 ? width / sw : 1)
      : (sw > 0 && sh > 0 ? Math.min(W / sw, H / sh) : 1);
    frame._projection = {rotate, flip, project, canvasFit: fit, fit: Number.isFinite(baseFit) && baseFit > 0 ? baseFit : 1};
  });
}

function formatCompareClock(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00';
  const total = Math.floor(seconds);
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${mins}:${String(secs).padStart(2, '0')}.${String(Math.floor(seconds*1000)%1000).padStart(3,'0')}`;
}

function clampVideoTime(video, t) {
  const target = Math.max(0, Number(t) || 0);
  if (Number.isFinite(video.duration) && video.duration > 0) {
    return Math.min(target, Math.max(0, video.duration - 0.01));
  }
  return target;
}

function syncVideoPair(v1, v2) {
  const programmaticSeek = new WeakMap();
  const playBtn = $('video-compare-play');
  const seekInput = $('video-compare-seek');
  const timeLabel = $('video-compare-time');
  const rateBtn = $('video-compare-rate');
  const rates = [0.5, 1, 1.5, 2];
  let scrubbing = false;
  let destroyed = false;

  const audio = $('compare-audio'), relative = $('compare-relative'), loop = $('compare-loop'), zoomBtn = $('compare-zoom');
  const before = compareItem, after = previewItem;
  const offsets = new Map([[v1, after?.lineage?.source === before?.path ? after.lineage.trim_offset || 0 : 0],
                           [v2, before?.lineage?.source === after?.path ? before.lineage.trim_offset || 0 : 0]]);
  const duration = v => Number.isFinite(v.duration) ? Math.max(0,v.duration-offsets.get(v)) : 0;
  let proportional = false, repeating = false;
  const factor = v => proportional && duration(v2) && duration(v1) ? duration(v)/duration(v2) : 1;
  const elapsed = v => Math.max(0,(v.currentTime-offsets.get(v))/factor(v));
  const position = (v,t) => offsets.get(v) + t*factor(v);
  const aligned = (src,dst) => position(dst,elapsed(src));
  audio.textContent = 'Audio B';
  relative.textContent = offsets.get(v1) || offsets.get(v2) ? 'Trim aligned' : 'Time';
  relative.title = 'Switch between matching seconds and matching relative progress';
  zoomBtn.textContent = 'Fit';
  for (const btn of [relative,loop]) btn.setAttribute('aria-pressed','false');
  v1.muted = true;
  v2.muted = false;

  const isProgrammaticSeek = (video, eventType) => {
    const entry = programmaticSeek.get(video);
    if (!entry) return false;
    if (performance.now() > entry.expires) {
      programmaticSeek.delete(video);
      return false;
    }
    if (Math.abs((video.currentTime || 0) - entry.time) <= 0.04) {
      if (eventType === 'seeked') programmaticSeek.delete(video);
      return true;
    }
    programmaticSeek.delete(video);
    return false;
  };

  const setVideoTime = (video, t) => {
    const target = clampVideoTime(video, t);
    if (Math.abs((video.currentTime || 0) - target) <= 0.0001 && video.readyState >= 1) return;
    programmaticSeek.set(video, { time: target, expires: performance.now() + 250 });
    if (video.readyState < 1) {
      video._pendingSyncTime = target;
      try { video.currentTime = target; } catch {}
      return;
    }
    video.currentTime = target;
  };

  const updateBar = () => {
    if (destroyed) return;
    const d1 = Number.isFinite(v1.duration) && v1.duration > 0 ? v1.duration : 0;
    const d2 = Number.isFinite(v2.duration) && v2.duration > 0 ? v2.duration : 0;
    const maxDur = d1 && d2 ? (proportional ? duration(v2) : Math.min(duration(v1),duration(v2))) : 0;
    const active = !v2.paused ? v2 : (!v1.paused ? v1 : v2);
    const cur = elapsed(active);
    if (seekInput) {
      seekInput.max = String(maxDur > 0 ? maxDur : 1);
      if (!scrubbing) seekInput.value = String(maxDur > 0 ? Math.min(cur, maxDur) : 0);
    }
    if (timeLabel) {
      timeLabel.textContent = `${formatCompareClock(cur)} / ${formatCompareClock(maxDur)}`;
    }
    const playing = !v1.paused || !v2.paused;
    if (playBtn) {
      playBtn.textContent = playing ? '❚❚' : '▶';
      playBtn.setAttribute('aria-label', playing ? 'Pause both videos' : 'Play both videos');
    }
    if (rateBtn) {
      const rate = Number(v2.playbackRate || v1.playbackRate || 1);
      rateBtn.textContent = `${rate}×`;
    }
  };

  const ac = new AbortController();
  const sig = { signal: ac.signal };

  audio.addEventListener('click', () => {
    const side = !v2.muted ? 'Off' : !v1.muted ? 'B' : 'A';
    v1.muted = side !== 'A';
    v2.muted = side !== 'B';
    audio.textContent = 'Audio ' + side;
  }, sig);
  relative.addEventListener('click', () => {
    proportional = !proportional;
    relative.textContent = proportional ? 'Relative' : offsets.get(v1) || offsets.get(v2) ? 'Trim aligned' : 'Time';
    relative.setAttribute('aria-pressed', String(proportional));
    setVideoTime(v1,aligned(v2,v1));
    matchRate(v2,v1);
    updateBar();
  }, sig);
  loop.addEventListener('click', () => {
    repeating = !repeating;
    loop.setAttribute('aria-pressed',String(repeating));
  }, sig);
  zoomBtn.addEventListener('click', () => {
    const scale = (activePane ? secondView : view).scale;
    if (scale >= 4) fitView();
    else zoomBy((scale < 2 ? 2 : 4)/scale);
  }, sig);
  for (const [id,step] of [['compare-prev',-1],['compare-next',1]]) {
    const button = $(id);
    const fps = Number(after.fps);
    button.disabled = !(fps > 0);
    button.title = fps > 0 ? (step>0?'Next':'Previous')+' frame at B rate ('+fps+' fps)' : 'B frame rate unavailable';
    button.addEventListener('click', () => {
      v1.pause();
      v2.pause();
      const target = Math.max(0,Math.min(Number(seekInput.max),elapsed(v2)+step/fps));
      for (const v of [v1,v2]) setVideoTime(v,position(v,target));
      updateBar();
    },sig);
  }
  function matchRate(src,dst) {
    const rate = Math.min(16, Math.max(.0625,src.playbackRate * factor(dst)/factor(src)));
    if (Math.abs(dst.playbackRate-rate) > 0.001) dst.playbackRate = rate;
  }
  function rewind() {
    for (const v of [v1,v2]) setVideoTime(v,offsets.get(v));
  }

  for (const [src, dst] of [[v1, v2], [v2, v1]]) {
    src.addEventListener('play', () => {
      if (destroyed) return;
      if (!dst.paused) return updateBar();
      const srcDur = Number.isFinite(src.duration) && src.duration > 0 ? src.duration : 0;
      if ((src.ended || (srcDur && src.currentTime >= srcDur - 0.05)) && dst.ended) {
        rewind();
      } else {
        setVideoTime(dst, aligned(src,dst));
      }
      matchRate(src,dst);
      dst.play().catch(() => {}).finally(updateBar);
      updateBar();
    }, sig);

    src.addEventListener('pause', () => {
      if (destroyed) return;
      if (!dst.paused) dst.pause();
      if (Math.abs((dst.currentTime || 0) - clampVideoTime(dst, aligned(src,dst))) > 0.05) {
        setVideoTime(dst, aligned(src,dst));
      }
      updateBar();
    }, sig);

    const syncFromSeek = (event) => {
      if (destroyed || isProgrammaticSeek(src, event.type)) return updateBar();
      setVideoTime(dst, aligned(src,dst));
      updateBar();
    };
    src.addEventListener('seeking', syncFromSeek, sig);
    src.addEventListener('seeked', syncFromSeek, sig);

    src.addEventListener('timeupdate', () => {
      if (destroyed) return;
      if (!src.paused && !dst.paused) {
        const expected = clampVideoTime(dst, aligned(src,dst));
        if (Math.abs((dst.currentTime || 0) - expected) > 0.18) {
          setVideoTime(dst, aligned(src,dst));
        }
      }
      updateBar();
    }, sig);

    src.addEventListener('ratechange', () => {
      if (destroyed) return;
      matchRate(src,dst);
      updateBar();
    }, sig);

    src.addEventListener('ended', () => {
      if (destroyed) return;
      if (repeating) {
        rewind();
        for (const v of [src,dst]) v.play().catch(() => {});
        return;
      }
      const dstDur = Number.isFinite(dst.duration) && dst.duration > 0 ? dst.duration : 0;
      const dstAtEnd = dst.ended || (dstDur > 0 && (dst.currentTime || 0) >= dstDur - 0.05);
      if (dstAtEnd) {
        if (!v1.paused) v1.pause();
        if (!v2.paused) v2.pause();
      }
      updateBar();
    }, sig);

    src.addEventListener('loadedmetadata', () => {
      if (destroyed) return;
      updateView();
      if (offsets.get(src)) setVideoTime(src,offsets.get(src));
      if (src._pendingSyncTime != null) {
        const pending = src._pendingSyncTime;
        src._pendingSyncTime = null;
        setVideoTime(src, pending);
      }
      updateBar();
    }, sig);
  }

  if (playBtn) {
    playBtn.onclick = () => {
      if (destroyed) return;
      if (!v1.paused || !v2.paused) {
        v1.pause();
        v2.pause();
        updateBar();
        return;
      }
      const d1 = Number.isFinite(v1.duration) && v1.duration > 0 ? v1.duration : 0;
      const d2 = Number.isFinite(v2.duration) && v2.duration > 0 ? v2.duration : 0;
      const bothEnded = (v1.ended || (d1 > 0 && v1.currentTime >= d1 - 0.05))
        && (v2.ended || (d2 > 0 && v2.currentTime >= d2 - 0.05));
      if (bothEnded || v1.ended || v2.ended) {
        rewind();
      }
      v1.play().catch(() => {}).finally(updateBar);
      v2.play().catch(() => {}).finally(updateBar);
      updateBar();
    };
  }

  if (seekInput) {
    seekInput.onpointerdown = () => { scrubbing = true; };
    seekInput.onpointerup = () => { scrubbing = false; };
    seekInput.oninput = () => {
      if (destroyed) return;
      const target = Number(seekInput.value) || 0;
      setVideoTime(v1, position(v1,target));
      setVideoTime(v2, position(v2,target));
      const maxDur = Number(seekInput.max) || 0;
      if (timeLabel) timeLabel.textContent = `${formatCompareClock(target)} / ${formatCompareClock(maxDur)}`;
    };
    seekInput.onchange = () => { scrubbing = false; updateBar(); };
  }

  if (rateBtn) {
    rateBtn.onclick = () => {
      if (destroyed) return;
      const cur = Number(v2.playbackRate || v1.playbackRate || 1);
      const idx = rates.findIndex(r => Math.abs(r - cur) < 0.05);
      const next = rates[(idx + 1) % rates.length];
      v2.playbackRate = next;
      matchRate(v2,v1);
      updateBar();
    };
  }

  updateBar();
  return {
    destroy() {
      destroyed = true;
      ac.abort();
      if (playBtn) playBtn.onclick = null;
      if (seekInput) {
        seekInput.onpointerdown = null;
        seekInput.onpointerup = null;
        seekInput.oninput = null;
        seekInput.onchange = null;
      }
      if (rateBtn) rateBtn.onclick = null;
    },
  };
}

function updateView() {
  const panel = $('preview');
  const frames = [...panel.querySelectorAll('.image-frame')];
  const images = [...panel.querySelectorAll('img')];
  const videos = [...panel.querySelectorAll('.image-frame > video')];
  const ready = frames.length === panel.children.length && !isLivePreviewVisible();
  const pair = ready && frames.length === 2 && (images.length === 2 || videos.length === 2);
  const videoPair = pair && videos.length === 2;
  const items = [compareItem, previewItem];
  const sizes = pair ? frames.map((f,i)=>mediaSize(f.firstElementChild,items[i])) : [];
  const geometry = pair && !videoPair && comparisonGeometry(items,sizes);
  const select = $('compare-align');
  select.querySelector('[value=overlap]').disabled = !geometry;
  if (!geometry && select.value === 'overlap') select.value = 'auto';
  const mode = select.value;
  const aligned = mode !== 'fit' && geometry;
  const validSizes = pair && sizes[0][0] > 0 && sizes[0][1] > 0 && sizes[1][0] > 0 && sizes[1][1] > 0;
  const matches = !videoPair || !validSizes || Math.abs(sizes[0][0]/sizes[0][1]-sizes[1][0]/sizes[1][1]) < .01;
  const canWipe = pair && (matches || ['manual','aligned'].includes(mode));
  if (!canWipe) panel.classList.remove('wiping');
  const difference = pair && $('compare-difference').checked && !blinking;
  const wiping = canWipe && panel.classList.contains('wiping') && !difference;
  panel.classList.toggle('paired',pair);
  panel.classList.toggle('difference',difference);
  panel.classList.toggle('registered',Boolean(aligned));
  $('zoom-tools').classList.toggle('hidden', !(ready && images.length && images.length === frames.length));
  $('video-compare-bar').classList.toggle('hidden', !videoPair);
  $('compare-tools').classList.toggle('hidden', !pair);
  if (!pair) {
    showInspect(false);
    $('compare-lens').hidden = true;
    if (document.fullscreenElement === panel.parentElement && !compareItem) document.exitFullscreen().catch(()=>{});
  }
  for (const v of videos) v.controls = false;
  $('divider').classList.toggle('hidden', !wiping);
  $('compare-mode-btn').classList.toggle('hidden', !canWipe);
  $('compare-mode-btn').textContent = wiping ? 'Side by side' : 'Slider';
  $('compare-options').textContent = difference ? 'Difference \u25be' : 'Inspect \u25be';
  $('compare-banner').classList.toggle('hidden', !compareItem || isLivePreviewVisible());
  if (compareItem) {
    const summary = items.map((item,i)=>[i?'B':'A',item?.dimensions,item?.fps && item.fps+' fps'].filter(Boolean).join(' ')).join(' / ');
    $('compare-banner-text').textContent = pair ? summary + (matches ? '' : ' / Different framing') :
      'Compare active - pick a second '+compareItem.kind+' in History';
    $('compare-banner-text').title = items.map(item=>item?.name).join(' / ');
  }
  if (wiping && !dividerMoved) {
    // A one-sided extension can leave the original completely outside a 50% wipe.
    let split = 50;
    if (aligned && mode !== 'overlap' && panel.clientWidth) {
      const fit = Math.min(panel.clientWidth/aligned.w, panel.clientHeight/aligned.h);
      split += 100*(aligned.box[0]+aligned.box[2]/2-aligned.w/2)*fit/panel.clientWidth;
    }
    $('divider').value = Math.min(97,Math.max(3,split));
  }
  panel.style.setProperty('--split', $('divider').value + '%');
  if (pair) {
    $('compare-hint').textContent = !$('compare-link').checked ? 'Drag or zoom either side independently. Link to move together.' :
      aligned ? 'Using saved '+geometry.kind+' placement.' : mode === 'aligned' ? 'Stretch both to B framing.' :
      matches ? 'Fit each item to its pane.' : 'Different framing. Choose Manual or Aligned for Slider.';
    layoutPair(frames,sizes,aligned,mode);
    $('compare-zoom').textContent = Math.round((activePane ? secondView : view).scale*100)+'%';
  } else for (const img of images) {
    img.style.transform = 'translate(' + view.x + 'px,' + view.y + 'px) scale(' + view.scale + ')';
  }
  const img = images.at(-1);
  if (img?.naturalWidth && img.naturalHeight && img.clientWidth && img.clientHeight) {
    const fit = pair ? frames[1]?._projection?.fit : Math.min(img.clientWidth/img.naturalWidth,img.clientHeight/img.naturalHeight);
    if (Number.isFinite(fit) && fit > 0) $('actual').textContent = Math.round(100 * fit * (pair ? secondView : view).scale) + '%';
  }
}

function cameras() {
  if (!$('preview').classList.contains('paired') || $('compare-link').checked) return [view,secondView];
  return [activePane ? secondView : view];
}

function zoomBy(factor, x=0, y=0) {
  for (const v of cameras()) {
    const scale = Math.min(64,Math.max(.1,v.scale*factor));
    v.x = x+(v.x-x)*scale/v.scale;
    v.y = y+(v.y-y)*scale/v.scale;
    v.scale = scale;
  }
  updateView();
}

function fitView() {
  for (const v of [view,secondView]) Object.assign(v,{scale:1,x:0,y:0});
  updateView();
}

function showComposer(open) {
  workspace.classList.toggle('fold-create', !open);
  $('compose-toggle').setAttribute('aria-expanded', open);
  if (open && matchMedia('(max-width:720px)').matches) $('composer-dock').scrollIntoView();
}

function showPanel(name, { persist = true } = {}) {
  workspace.classList.toggle('inspector-collapsed', !name);
  $('inspector-toggle').setAttribute('aria-expanded', !!name);
  if (persist) saveJson('studio.inspectorOpen.v1', Boolean(name));
  if (!name) return;
  $('inspector').classList.toggle('show-queue', name === 'queue');
  for (const tab of ['queue', 'settings']) $(tab + '-tab').setAttribute('aria-pressed', tab === name);
  $('inspector').scrollTop = 0;
  if (matchMedia('(max-width:720px)').matches) $('inspector').scrollIntoView();
}

function setFocus(active) {
  $('stage').classList.toggle('focus', active);
  $('focus-stage').textContent = active ? 'Exit focus' : 'Focus';
  $('composer-dock').inert = $('inspector').inert = document.querySelector('.topbar').inert = active;
}

function browse(item) {
  if (!item) return;
  if (isLivePreviewVisible()) $('follow').checked = false;
  browseOutput(item);
}

function browseOutput(item) {
  preview(item);
  [...$('gallery-grid').children].find(card => card.dataset.id === item.id)?.scrollIntoView({block:'nearest',inline:'nearest'});
}

const starred = new Set(loadJson('studio.starred', []));
async function checkSavedRefs(refs) {
  const revision = draftRevision, model = state.activeModel;
  if (!modelAcceptsRefs() || refs.length > referenceLimit()) {
    toast('This model accepts up to ' + (modelAcceptsRefs() ? referenceLimit() : 0) + ' references.', 'error');
    return false;
  }
  try {
    await Promise.all(refs.map(async ref => {
      if (!ref.path || ref.missing) throw Error('Missing reference');
      await api('api/media-meta?path=' + encodeURIComponent(ref.path));
    }));
  } catch {
    toast('A saved reference is unavailable. The tray has not changed.', 'error');
    return false;
  }
  return revision === draftRevision && model === state.activeModel;
}

const refSets = loadJson('studio.referenceSets', []);

function setGalleryExpanded(expanded) {
  $('stage').classList.toggle('gallery-expanded', expanded);
  const btn = $('gallery-layout-toggle');
  btn.setAttribute('aria-pressed', String(expanded));
  btn.textContent = expanded ? 'Strip' : 'Grid';
  saveJson('studio.galleryLayout.v1', expanded ? 'grid' : 'strip');
}

function setupLibrary() {
  setGalleryExpanded(loadJson('studio.galleryLayout.v1', 'strip') === 'grid');
  $('gallery-layout-toggle').onclick = () => setGalleryExpanded(!$('stage').classList.contains('gallery-expanded'));
  $('compare-exit-btn').onclick = () => { compareItem = null; preview(previewItem); };
  $('gallery-load-more').onclick = () => {
    state.galleryLimit = Math.min(1000, state.galleryLimit + 60);
    refreshGallery();
  };
  $('gallery-select-toggle').onclick = () => {
    state.selectMode = !state.selectMode;
    if (!state.selectMode) {
      state.selectedPaths.clear();
      state.lastSelectedId = null;
    }
    renderGallery();
  };
  $('bulk-select-all').onclick = () => {
    for (const item of visibleItems) state.selectedPaths.add(item.path);
    renderGallery();
  };
  $('bulk-clear').onclick = () => {
    state.selectMode = false;
    state.selectedPaths.clear();
    state.lastSelectedId = null;
    renderGallery();
  };
  $('bulk-star').onclick = () => {
    const items = selectedGalleryItems();
    if (!items.length) return;
    const allStarred = items.every(i => starred.has(i.path));
    for (const item of items) {
      if (allStarred) starred.delete(item.path);
      else starred.add(item.path);
    }
    saveJson('studio.starred', [...starred]);
    if (previewItem) $('star-result').textContent = starred.has(previewItem.path) ? '★' : '☆';
    renderGallery();
  };
  $('bulk-edit-refs').onclick = () => sendMultipleImagesToRefs(selectedGalleryItems());
  $('bulk-download').onclick = () => {
    const items = selectedGalleryItems();
    if (!items.length) return;
    for (const item of items) {
      const a = document.createElement('a');
      a.href = `api/file?path=${encodeURIComponent(item.path)}&download=1`;
      a.download = item.name;
      a.click();
    }
    toast(`Downloading ${items.length} file${items.length > 1 ? 's' : ''}…`);
  };
  $('bulk-delete').onclick = async () => {
    const items = selectedGalleryItems().filter(i => i.revision);
    if (!items.length) return;
    try {
      const res = await api('api/gallery/delete-batch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: items.map(i => ({ path: i.path, revision: i.revision })) }),
      });
      state.selectedPaths.clear();
      state.selectMode = false;
      state.lastSelectedId = null;
      for (const name of res.deleted || []) removeGalleryImage(name);
      await refreshGallery();
      const undoActions = res.trash_id ? [{
        label: 'Undo',
        onClick: async () => {
          try {
            const restored = await api('api/gallery/restore-trash', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ trash_id: res.trash_id }),
            });
            await refreshGallery(restored.restored);
            toast(`Restored ${restored.count || 1} item${(restored.count || 1) > 1 ? 's' : ''}.`);
          } catch (err) {
            toast(err.message, 'error');
          }
        },
      }] : [];
      toast(`Moved ${res.count || items.length} items to trash.`, 'info', undoActions);
    } catch (err) {
      toast(err.message, 'error');
    }
  };
  document.addEventListener('click', (e) => {
    if (!e.target.closest('#card-context-menu, .card-menu-btn')) closeCardContextMenu();
  });
  $('star-result').onclick = () => {
    if (!previewItem) return;
    if (!starred.delete(previewItem.path)) starred.add(previewItem.path);
    saveJson('studio.starred', [...starred]);
    renderLivePreview();
    if ($('only-stars').getAttribute('aria-pressed') === 'true') renderGallery();
  };
  $('only-stars').onclick = e => {
    const enabled = e.currentTarget.getAttribute('aria-pressed') !== 'true';
    e.currentTarget.setAttribute('aria-pressed', enabled);
    e.currentTarget.textContent = enabled ? '★' : '☆';
    renderGallery();
  };
  const strip = $('gallery-grid');
  strip.addEventListener('wheel', e => {
    if (e.deltaX || e.ctrlKey || !e.deltaY) return;
    const old = strip.scrollLeft;
    strip.scrollLeft += e.deltaY;
    if (old !== strip.scrollLeft) e.preventDefault();
  }, {passive:false});
  const picker = $('ref-sets');
  for (const set of refSets) set.refs.forEach(ensureRefUid);
  function selectSet() {
    for (const id of ['load-set','rename-set','update-set','remove-set'])
      $(id).classList.toggle('hidden', !picker.value);
  }
  function listSets(selected) {
    saveJson('studio.referenceSets', refSets);
    picker.replaceChildren(new Option('Choose set…', ''), ...refSets.map((set,i) => new Option(set.name, i)));
    picker.classList.toggle('hidden', !refSets.length);
    picker.value = selected ? String(refSets.indexOf(selected)) : '';
    selectSet();
  }
  picker.onchange = selectSet;
  listSets();
  function captureSet(name) {
    const sheets = editKind() === 'character_swap';
    const refs = state.attachments.image_refs.slice(sheets ? 1 : 0)
      .map(ensureRefUid).map(({name,path,role,who,label,uid}) => ({name,path,role,who,label,uid}));
    if (!refs.length || refs.some(r => !r.path)) {
      toast('Fill the reference slots before saving.', 'error');
      return;
    }
    return {name,refs,sheets,task:task[0]};
  }
  async function nameSet(set) {
    const name = (await studioPrompt(set ? 'Rename reference set' : 'Save references', 'Set name'))?.trim();
    if (!name) return;
    if (refSets.some(other => other !== set && other.name === name)) return toast('Choose a different set name.', 'error');
    if (set) set.name = name;
    else {
      set = captureSet(name);
      if (!set) return;
      refSets.push(set);
    }
    listSets(set);
  }
  $('save-set').onclick = () => nameSet();
  $('rename-set').onclick = () => nameSet(refSets[picker.value]);
  $('update-set').onclick = async () => {
    const set = refSets[picker.value];
    const next = captureSet(set.name);
    if (next && await studioConfirm('Update ' + set.name + '?', 'Replace the saved cards with the current ' + next.task + ' selection?', 'Update')) {
      Object.assign(set,next);
      listSets(set);
    }
  };
  $('load-set').onclick = async () => {
    const set = refSets[picker.value];
    const refs = structuredClone(set.refs);
    const swap = editKind() === 'character_swap';
    if (set.sheets && !swap) return toast('Open Character Swap to load sheets.', 'error');
    if (swap && set.sheets) refs.unshift(state.attachments.image_refs[0] || {missing:true});
    if (!await checkSavedRefs(refs)) return;
    const raw = composePrompt().raw;
    if (hasMentions(raw) || set.task !== task[0]) {
      const names = refs.map((r,i) => cardName(r,i) + ' — ' + (r.name || r.path));
      const preview = remapText(raw,state.attachments.image_refs,refs);
      if (!await studioConfirm('Load ' + set.name + '?', [
        (set.task || 'Older set') + ' → ' + task[0],
        editKind() ? 'First card becomes Original.' : '',
        swap ? 'Remaining cards become sheets.' : editKind() === 'style_transfer' ? 'Second card becomes Style.' : '',
        ...names, preview && 'Current text after relinking: ' + preview
      ].filter(Boolean).join('\n'), 'Load')) return;
    }
    mutateRefs({type:'set', refs});
    inputsChanged();
  };
  $('remove-set').onclick = async () => {
    if (!picker.value || !(await studioConfirm('Forget this set?', 'Original files will stay in your outputs.', 'Forget', true))) return;
    refSets.splice(Number(picker.value), 1);
    saveJson('studio.referenceSets', refSets);
    listSets();
  };
}

function setupWorkspace() {
  setupLibrary();
  matchMedia('(max-width:1060px)').addEventListener('change', e => { if (e.matches) showPanel(null, { persist: false }); });
  $('compose-toggle').onclick = () => showComposer(workspace.classList.contains('fold-create'));
  $('queue-pill').onclick = $('queue-tab').onclick = () => showPanel('queue');
  $('settings-tab').onclick = () => showPanel('settings');
  $('close-panel').onclick = () => showPanel(null);
  $('inspector-toggle').onclick = () => showPanel(workspace.classList.contains('inspector-collapsed') ||
    $('inspector').classList.contains('show-queue') ? 'settings' : null);
  for (const side of ['left','right']) {
    const grip = $(side + '-grip');
    const key = side === 'left' ? '--create-width' : '--settings-width';
    const saved = loadJson('studio.' + key, null);
    if (saved) workspace.style.setProperty(key, saved);
    grip.onpointerdown = e => grip.setPointerCapture(e.pointerId);
    grip.onpointermove = e => {
      if (!grip.hasPointerCapture(e.pointerId)) return;
      const rect = workspace.getBoundingClientRect();
      const w = side === 'left' ? e.clientX - rect.left : rect.right - e.clientX;
      workspace.style.setProperty(key, w + 'px');
    };
    grip.onlostpointercapture = () => saveJson('studio.' + key, workspace.style.getPropertyValue(key));
    grip.ondblclick = () => { workspace.style.removeProperty(key); saveJson('studio.' + key, null); };
  }
  $('focus-stage').onclick = () => setFocus(!$('stage').classList.contains('focus'));
  $('follow').onchange = renderLivePreview;
  $('live-mini').onclick = () => { $('follow').checked = true; renderLivePreview(); };
  const panel = $('preview');
  new ResizeObserver(updateView).observe(panel);
  $('fit').onclick = $('compare-fit').onclick = fitView;
  panel.ondblclick = e => { if (panel.classList.contains('paired') || e.target.closest('.image-frame')) fitView(); };
  $('zoom-in').onclick = () => zoomBy(1.25);
  $('zoom-out').onclick = () => zoomBy(.8);
  $('actual').onclick = () => {
    const img = [...panel.querySelectorAll('img')].at(-1);
    if (!img?.naturalWidth) return;
    activePane = 1;
    fitView();
    zoomBy(1/(img.parentElement._projection?.fit || Math.min(img.clientWidth/img.naturalWidth,img.clientHeight/img.naturalHeight)));
  };
  $('compare-mode-btn').onclick = () => {
    if ($('compare-difference').checked) panel.classList.add('wiping');
    else panel.classList.toggle('wiping');
    $('compare-difference').checked = false;
    updateView();
  };
  $('divider').oninput = () => {
    dividerMoved = true;
    panel.style.setProperty('--split', $('divider').value+'%');
  };
  $('compare-options').onclick = () => showInspect($('compare-settings').classList.contains('hidden'));
  document.addEventListener('pointerdown', e => {
    if (!e.target.closest('#compare-options,#compare-settings')) showInspect(false);
  });
  $('compare-align').onchange = e => {
    $('compare-link').checked = e.target.value !== 'manual';
    fitView();
  };
  $('compare-difference').onchange = updateView;
  $('compare-link').onchange = updateView;
  $('compare-swap').onclick = () => { swapped = !swapped; updateView(); };
  $('compare-full').onclick = async () => {
    try {
      if (document.fullscreenElement === panel.parentElement) await document.exitFullscreen();
      else await panel.parentElement.requestFullscreen();
    } catch { toast('Fullscreen unavailable here. Open standalone Studio or use Focus.', 'error'); }
  };
  document.addEventListener('fullscreenchange', () => {
    const full = document.fullscreenElement === panel.parentElement;
    $('compare-full').setAttribute('aria-pressed',String(full));
    $('compare-full').title = full ? 'Exit fullscreen' : 'Fullscreen comparison';
    $('compare-full').setAttribute('aria-label',$('compare-full').title);
    updateView();
  });

  // A small canvas samples only the area under the pointer, including video
  // in motion. Use the same orientation and clipping as the displayed pane.
  const lens = $('compare-lens');
  let pointer, lensFrame;
  function paintLens() {
    cancelAnimationFrame(lensFrame);
    lens.hidden = true;
    if (drag || !pointer || !$('compare-magnify').checked || !panel.classList.contains('paired')) return;
    const {x,y} = pointer, rect = panel.getBoundingClientRect();
    if (x<rect.left || x>rect.right || y<rect.top || y>rect.bottom) return;
    const ctx = lens.getContext('2d');
    const diff = panel.classList.contains('difference');
    const panes = diff ? [...panel.children] : [document.elementFromPoint(x,y)?.closest('.image-frame')];
    if (!panes[0]) return;
    ctx.fillStyle = '#111';
    ctx.fillRect(0,0,192,192);
    for (const [index,pane] of panes.entries()) {
      const m = pane.firstElementChild, r = m.getBoundingClientRect();
      if (!(m.naturalWidth || m.readyState>=2) || !pane._projection) continue;
      const {rotate,flip,project,fit} = pane._projection;
      const [sw,sh] = mediaSize(m);
      const scale = pane === panel.firstElementChild ? view.scale : secondView.scale;
      const w = project ? (rotate%180 ? r.height : r.width) : sw*fit*scale;
      const h = project ? (rotate%180 ? r.width : r.height) : sh*fit*scale;
      ctx.save();
      ctx.translate(96,96);
      ctx.scale(3,3);
      ctx.translate(r.left+r.width/2-x,r.top+r.height/2-y);
      ctx.scale(flip ? -1 : 1,1);
      ctx.rotate(-rotate*Math.PI/180);
      if (index) ctx.globalCompositeOperation = 'difference';
      if (pane._clip) {
        const [left,top,width,height] = pane._clip;
        ctx.beginPath();
        ctx.rect((left-.5)*w,(top-.5)*h,width*w,height*h);
        ctx.clip();
      }
      ctx.drawImage(m,-w/2,-h/2,w,h);
      ctx.restore();
    }
    lens.hidden = false;
    lens.style.left = x-rect.left+'px';
    lens.style.top = y-rect.top+'px';
    if (panel.querySelector('video')) lensFrame = requestAnimationFrame(paintLens);
  }
  $('compare-magnify').onchange = paintLens;
  panel.onpointerleave = () => { pointer = null; paintLens(); };
  function pickPane(e) {
    const frame = e.target.closest('.image-frame');
    if (!frame || (!panel.classList.contains('paired') && $('zoom-tools').classList.contains('hidden'))) return;
    activePane = Number(frame !== panel.firstElementChild);
    return frame;
  }
  panel.onwheel = e => {
    const frame = pickPane(e);
    if (!frame) return;
    e.preventDefault();
    const box = frame.getBoundingClientRect();
    zoomBy(Math.exp(-e.deltaY * .0015 * (e.deltaMode ? 16 : 1)),e.clientX-box.left-box.width/2,e.clientY-box.top-box.height/2);
    paintLens();
  };
  let drag;
  panel.onpointerdown = e => {
    if (e.button !== 0 || !pickPane(e)) return;
    e.preventDefault();
    document.activeElement?.blur();
    panel.setPointerCapture(e.pointerId);
    panel.classList.add('dragging');
    drag = {x:e.clientX,y:e.clientY};
  };
  panel.onlostpointercapture = () => { drag=null; panel.classList.remove('dragging'); paintLens(); };
  panel.onpointermove = e => {
    pointer = {x:e.clientX,y:e.clientY};
    if (drag && panel.hasPointerCapture(e.pointerId)) {
      for (const v of cameras()) {
        v.x += e.clientX-drag.x;
        v.y += e.clientY-drag.y;
      }
      drag = pointer;
      updateView();
    }
    paintLens();
  };
  function endBlink() {
    if (blinking) { blinking=false; updateView(); }
  }
  window.addEventListener('blur',endBlink);
  document.addEventListener('keyup', e => { if (e.code === 'Space') endBlink(); });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !$('compare-settings').classList.contains('hidden')) {
      showInspect(false);
      $('compare-options').focus();
      return;
    }
    if (e.key === 'Escape') {
      if (closeCardContextMenu()) return;
      const openTrigger = !document.querySelector('dialog[open]')
        ? document.querySelector('.action-menu .menu-trigger[aria-expanded="true"]')
        : null;
      if (openTrigger && closeActionMenus()) {
        openTrigger.focus();
        return;
      }
      if (!document.querySelector('dialog[open]') && closeActionMenus()) return;
    }
    if ($('crop-dialog').open || $('frame-picker').open || $('video-cut').open || $('video-export').open) return;
    if ($('lightbox').open && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (e.target.closest('input,textarea,select,video,audio,[contenteditable]')) return;
      if (['ArrowLeft', 'ArrowRight'].includes(e.key)) {
        e.preventDefault();
        const idx = visibleItems.findIndex(i => i.path === state.lightboxItem?.path);
        const next = visibleItems[idx + (e.key === 'ArrowLeft' ? -1 : 1)];
        if (next) {
          browse(next);
          openLightbox(next);
        }
      }
      return;
    }
    if (document.querySelector('dialog[open]') || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === 'Escape') setFocus(false);
    if (e.target.closest('input,textarea,select,video,audio,[contenteditable]')) return;
    if (e.key === '?') {
      e.preventDefault();
      $('shortcuts-dialog').showModal();
      return;
    }
    if (e.key === ' ' && !e.target.closest('button,.media-card')) {
      e.preventDefault();
      if (panel.classList.contains('paired')) {
        if (!blinking && ![...panel.querySelectorAll('video')].some(v=>!v.paused)) {
          blinking=true;
          updateView();
        }
      } else $('focus-stage').click();
    }
    if (['ArrowLeft','ArrowRight'].includes(e.key)) {
      if (e.target.closest('.action-menu, .ref-card, [role="menu"], [role="option"], [role="listbox"], dialog')) return;
      e.preventDefault();
      browse(visibleItems[visibleItems.indexOf(previewItem) + (e.key === 'ArrowLeft' ? -1 : 1)]);
    }
  });
  for (const btn of [$('animate'), $('lb-animate-btn')]) {
    btn.disabled = true;
    btn.dataset.modeRequired = 'video';
    btn.dataset.capRequired = 'start_frame';
    btn.onclick = () => {
      const item = btn.closest('#lightbox') ? state.lightboxItem : previewItem;
      sendImageToTask(item, 'video', 'Animate an image', 'image_start');
    };
  }
  $('extend-video-btn').onclick = () => sendVideoToTask(previewItem, 'Extend a video', 'video_source');
  $('lb-extend-video-btn').onclick = () => sendVideoToTask(state.lightboxItem, 'Extend a video', 'video_source');
  setupActionMenus();
  setupTaskControls();

  setupMaskPainter();
  setupUpscaleDialog();
  const paths = {
    'compose-toggle':'M3 4h18v16H3z M10 4v16', 'inspector-toggle':'M3 4h18v16H3z M14 4v16',
    animate:'M5 4l15 8-15 8z',
    inspect:'M3 9V3h6 M15 3h6v6 M21 15v6h-6 M9 21H3v-6',
    'generate-btn':'M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3z',
  };
  for (const [id,path] of Object.entries(paths)) {
    $(id).insertAdjacentHTML('afterbegin', '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.7"><path d="' + path + '"/></svg>');
  }
}

function openRefPreview(kind, url, title) {
  $('ref-view-title').textContent = title || 'Preview';
  const body = $('ref-view-body');
  body.replaceChildren();
  const el = document.createElement(kind === 'video' ? 'video' : kind === 'audio' ? 'audio' : 'img');
  el.src = url;
  if (kind === 'video' || kind === 'audio') {
    el.controls = true;
    el.autoplay = true;
    if (kind === 'video') el.loop = true;
  } else {
    el.alt = title || 'Reference preview';
  }
  body.appendChild(el);
  $('ref-view').showModal();
}

function taskSupports(mode, taskName) {
  const target = tasks[mode]?.find(t => t[0] === taskName);
  if (!target) return false;
  return target[1].every(slot => modelsForMode(mode).some(m => m.capabilities[slotCapKey(slot, target)]));
}

async function receiveMultiFiles(files) {
  const list = [...(files || [])].filter(Boolean);
  if (!list.length) return;
  if (list.length === 1) return receiveMedia(list[0]);
  const imgs = [];
  const others = [];
  const unsupported = [];
  for (const f of list) {
    const k = uploadKind(f);
    if (k === 'image') imgs.push(f);
    else if (k === 'video' || k === 'audio') others.push({ file: f, kind: k });
    else unsupported.push(f.name || 'file');
  }
  const currentSlots = task ? [...task[1], ...task[2]] : [];
  if (imgs.length && !currentSlots.includes('image_refs')) {
    const targetTask = state.mode === '3d' && taskSupports('3d', 'Image to 3D')
      ? ['3d', 'Image to 3D']
      : taskSupports('image', 'Edit with references') ? ['image', 'Edit with references'] : ['image', 'AI Edit'];
    if (taskSupports(targetTask[0], targetTask[1])) {
      await setMode(targetTask[0], targetTask[1]);
    }
  }
  if (imgs.length && task && [...task[1], ...task[2]].includes('image_refs')) {
    await uploadFilesForSlot(imgs, 'image_refs', null);
  } else if (imgs.length) {
    await receiveMedia(imgs[0]);
    if (imgs.length > 1) toast(`Current task accepts only one image — kept ${imgs[0].name}.`, 'error');
  }
  const afterSlots = task ? [...task[1], ...task[2]] : [];
  const skipped = [];
  for (const { file, kind } of others) {
    if (kind === 'video' && afterSlots.includes('video_guide') && !hasInput('video_guide')) {
      await uploadFileForSlot(file, 'video_guide', null);
    } else if (kind === 'video' && afterSlots.includes('video_source') && !hasInput('video_source')) {
      await uploadFileForSlot(file, 'video_source', null);
    } else if (kind === 'audio' && afterSlots.some(slot => slot.startsWith('audio_guide') && !hasInput(slot))) {
      await uploadFileForSlot(file, afterSlots.find(slot => slot.startsWith('audio_guide') && !hasInput(slot)), null);
    } else {
      skipped.push(file.name);
    }
  }
  if (unsupported.length || skipped.length) {
    toast(`Unsupported or unused files skipped: ${[...unsupported, ...skipped].join(', ')}`, 'error');
  }
}

async function receiveMedia(file, item, slot, replacement) {
  if (pipelines?.active() && !slot) {
    const zones = document.querySelectorAll('#pipeline-form .pipe-image');
    if (zones.length !== 1) return toast('Choose an image field in the pipeline.', 'info');
    const transfer = new DataTransfer();
    if (file) transfer.items.add(file);
    else if (item) transfer.setData('application/x-studio-gallery', item.path);
    zones[0].dispatchEvent(new DragEvent('drop', {dataTransfer:transfer}));
    return;
  }
  if (!task) return;
  const kind = item?.kind || uploadKind(file);
  if (!kind) return toast('Choose a supported image, video or audio file.', 'error');
  const currentSlots = [...task[1], ...task[2]];
  let autoSwitched = null;

  if (!slot) {
    if (kind === 'video') {
      if (currentSlots.includes('video_guide')) slot = 'video_guide';
      else if (currentSlots.includes('video_source')) slot = 'video_source';
      else {
        const targetTask = taskSupports('video', 'Edit a video') ? 'Edit a video' : 'Extend a video';
        slot = targetTask === 'Edit a video' ? 'video_guide' : 'video_source';
        autoSwitched = { mode: 'video', taskName: targetTask };
      }
    } else if (kind === 'audio') {
      if (currentSlots.some(s => s.startsWith('audio_guide'))) slot = currentSlots.find(s => s.startsWith('audio_guide') && !hasInput(s)) || currentSlots.find(s => s.startsWith('audio_guide'));
      else {
        const targetMode = state.mode === 'speech' ? 'speech'
          : state.mode === 'audio' ? 'audio'
          : taskSupports('video', 'Audio-driven video') ? 'video' : 'audio';
        const targetTask = targetMode === 'speech' ? 'Voice reference'
          : targetMode === 'audio' ? 'Audio variation' : 'Audio-driven video';
        slot = 'audio_guide';
        autoSwitched = { mode: targetMode, taskName: targetTask };
      }
    } else {
      if (currentSlots.includes('image_guide')) slot = (task[1].includes('image_mask') && hasInput('image_guide')) ? 'image_mask' : 'image_guide';
      else if (currentSlots.includes('image_refs')) slot = 'image_refs';
      else if (currentSlots.includes('image_start') || currentSlots.includes('image_end')) {
        slot = (hasInput('image_start') && currentSlots.includes('image_end')) ? 'image_end' : 'image_start';
      } else if (state.mode === 'video') {
        slot = 'image_start';
        autoSwitched = { mode: 'video', taskName: 'Animate an image' };
      } else if (state.mode === '3d' && taskSupports('3d', 'Image to 3D')) {
        slot = 'image_refs';
        autoSwitched = { mode: '3d', taskName: 'Image to 3D' };
      } else {
        const targetTask = taskSupports('image', 'AI Edit') ? 'AI Edit' : 'Edit with references';
        slot = 'image_refs';
        autoSwitched = { mode: 'image', taskName: targetTask };
      }
    }
  }
  if (!slotKinds(slot).includes(kind)) return toast('Wrong media type for this input.', 'error');
  if (autoSwitched) {
    if (!taskSupports(autoSwitched.mode, autoSwitched.taskName)) {
      return toast(`No ${autoSwitched.mode} model supports "${autoSwitched.taskName}".`, 'error');
    }
    await setMode(autoSwitched.mode, autoSwitched.taskName);
  }
  if (![...task[1], ...task[2]].includes(slot)) return toast('Choose a task that accepts this input.', 'error');

  let attached = null;
  if (item) {
    attached = { path: item.path, name: item.name, revision:item.revision, has_audio:item.has_audio, duration_s:item.duration_s, dimensions:item.dimensions };
    if (slot === 'image_refs') addReference(attached, replacement);
    else setAttachment(state.attachments, slot, attached);
    inputsChanged();
  } else {
    try {
      await uploadFileForSlot(file, slot, replacement);
      attached = slot === 'image_refs' ? state.attachments.image_refs.at(-1) : state.attachments[slot];
    } catch (error) {
      toast(error.message, 'error');
      return;
    }
  }

  if (autoSwitched && attached?.path) {
    const actions = [];
    if (kind === 'image') {
      if (autoSwitched.taskName !== 'Edit with references' && taskSupports('image', 'Edit with references')) {
        actions.push({ label: 'Edit with refs', onClick: () => sendImageToTask(attached, 'image', 'Edit with references', 'image_refs', false, true) });
      }
      if (taskSupports('image', 'Inpaint')) {
        actions.push({ label: 'Inpaint', onClick: () => sendImageToTask(attached, 'image', 'Inpaint', 'image_guide', true, true) });
      }
      if (taskSupports('image', 'AI Upscale')) {
        actions.push({ label: 'AI Upscale', onClick: () => sendImageToAiUpscale(attached) });
      }
      if (autoSwitched.taskName !== 'Animate an image' && taskSupports('video', 'Animate an image')) {
        actions.push({ label: 'Animate', onClick: () => sendImageToTask(attached, 'video', 'Animate an image', 'image_start', false, true) });
      }
      if (autoSwitched.taskName === 'Animate an image' && taskSupports('video', 'Reference to video')) {
        actions.push({ label: 'Ref to video', onClick: () => sendImageToTask(attached, 'video', 'Reference to video', 'image_refs', false, true) });
      }
    } else if (kind === 'video') {
      const alt = autoSwitched.taskName === 'Edit a video'
        ? ['Extend a video', 'video_source', 'Extend instead']
        : ['Edit a video', 'video_guide', 'Edit instead'];
      if (taskSupports('video', alt[0])) {
        actions.push({ label: alt[2], onClick: () => sendVideoToTask({ ...attached, kind: 'video' }, alt[0], alt[1]) });
      }
    }
    toast(`Switched to ${autoSwitched.taskName}`, 'info', actions);
  }
}

// The server owns native profile contents. Personal presets only store a base ID,
// exposed field values, creative LoRAs and explicitly selected draft inputs.
const profileStore = 'studio.personal.v1';
const profileStars = new Set(loadJson('studio.profileStars', []));
const personal = loadJson(profileStore, []);
let inspecting = '', comparison = null, editing = null, schemaRequest = 0;
const defaultProfile = {id:'', name:'Model defaults', type:'default', values:{}, files:[]};
const profileTypes = {'accelerator profile':'Accelerator', preset:'Built-in', 'user settings':'WanGP user', personal:'My preset', default:'Default'};
const currentSchema = () => state.schemas.get(state.activeModel);
const tuningKey = () => state.presetId ? JSON.stringify([state.activeModel, state.presetId]) : state.activeModel;
const profileKey = id => JSON.stringify([state.activeModel, id]);
const profileLabel = key => currentSchema()?.fields.find(field => field.key === key)?.label || key.replaceAll('_',' ');
const fmt = value => value == null || value === '' ? 'Default' : String(value);

const promptKeys = {'prompt-input':'prompt','neg-prompt-input':'negative_prompt'};
const working = loadJson('studio.working.v1', {});
let patch = {prompts:{}, edits:[]};
function presetBase(p) {
  const prompts = {};
  for (const [id,key] of Object.entries(promptKeys)) prompts[key] = p.draft?.[id] ?? p.prompts?.[key] ?? '';
  return {prompts, edits:structuredClone(p.edits || [])};
}
function rememberWork() {
  const p = activeProfile();
  if (!p || state.loadingProfiles) return;
  const values = {};
  for (const id of Object.keys(p.draft || {})) if (!promptKeys[id]) values[id] = $(id).value;
  if (sliderOwns('denoising_strength')) values['video-edit-strength'] = $('video-edit-strength').value;
  const refs = mentionsEnabledForTask() ? state.attachments.image_refs : undefined;
  working[tuningKey()] = structuredClone({patch, loras:state.loras, values, refs, task:task[0], revision:p.revision});
  saveJson('studio.working.v1', working);
}
function restoreWork(p, reset=false) {
  const w = working[tuningKey()];
  const saved = !reset && w?.revision === p.revision ? w : null;
  patch = structuredClone(saved?.patch || presetBase(p));
  state.loras = structuredClone(saved?.loras ?? p.loras ?? []);
  const origin = (saved?.task === task[0] ? saved.refs : null) ?? p.refs ?? [];
  origin.forEach(ensureRefUid);
  if (mentionsEnabledForTask()) {
    const refs = !editKind() && (p.refs?.length || (!state.attachments.image_refs.length && origin.length)) ? origin : null;
    mutateRefs({type:'preset', refs, presetOrigin:origin, quiet:true});
  }
  return {...p.draft,...saved?.values};
}
function inheritedRows(p) {
  return (p.inherited || p.files).map((f,index) => {
    const edit = patch.edits.find(e => e.index === index && e.file === f.file);
    const scheduled = /[,;:]/.test(f.multiplier);
    const original = scheduled ? 1 : Number(f.multiplier);
    return {...f,index,scheduled,original,removed:!!edit?.removed,strength:edit?.strength ?? original};
  });
}
function missingLora(p) {
  return p && (inheritedRows(p).some(f => !f.removed && f.status === 'missing') ||
    state.loras.some(f => !currentSchema().loras.includes(f.file)));
}
function differences(p) {
  if (!p) return [];
  const lines = [];
  const base = presetBase(p);
  for (const key of Object.values(promptKeys)) if (patch.prompts[key] !== base.prompts[key])
    lines.push(key.replace('_',' ') + (patch.prompts[key] ? ' edited' : ' removed'));
  for (const f of inheritedRows(p)) {
    const old = base.edits.find(e => e.index === f.index && e.file === f.file);
    const a = old?.removed ? 'removed' : old?.strength ?? f.original;
    const b = f.removed ? 'removed' : f.strength;
    if (a !== b) lines.push(f.file + '  ' + a + ' → ' + b);
  }
  const old = p.loras || [];
  for (const file of new Set([...old,...state.loras].map(l => l.file))) {
    const a = old.find(l => l.file === file)?.multiplier;
    const b = state.loras.find(l => l.file === file)?.multiplier;
    if (a !== b) lines.push(file + '  ' + (a ?? 'added') + ' → ' + (b ?? 'removed'));
  }
  for (const [k,v] of Object.entries(state.overridesByModel[tuningKey()] || {}))
    if (!sliderOwns(k)) lines.push(profileLabel(k) + '  ' + fmt(p.values[k] ?? currentSchema().defaults[k]) + ' → ' + v);
  const draft = {...p.draft};
  if (sliderOwns('denoising_strength') && p.values.denoising_strength != null)
    draft['video-edit-strength'] = String(p.values.denoising_strength);
  for (const [id,v] of Object.entries(draft)) if (!promptKeys[id] && $(id).value !== v)
    lines.push(id + '  ' + v + ' → ' + $(id).value);
  if (p.refs?.length && JSON.stringify(p.refs.map(r=>r.path)) !== JSON.stringify(state.attachments.image_refs.map(r=>r.path)))
    lines.push('Reference images changed');
  return lines;
}
function renderPresetPrompts(p) {
  const box = $('preset-prompts');
  box.replaceChildren();
  const base = presetBase(p);
  for (const key of Object.values(promptKeys)) {
    if (key === 'negative_prompt' && (audioSource || $('neg-prompt-input').disabled)) continue;
    if (!base.prompts[key] && !patch.prompts[key]) continue;
    const row = document.createElement('div');
    row.className = 'preset-part';
    const name = key === 'prompt' ? 'Preset prompt' : 'Preset negative prompt';
    row.innerHTML = '<div class="section-head"><span></span><button class="small-btn" type="button">×</button></div><textarea rows="2"></textarea>';
    const input = row.querySelector('textarea'), btn = row.querySelector('button');
    input.setAttribute('aria-label',name);
    input.value = patch.prompts[key];
    function update() {
      row.querySelector('span').textContent = name + (input.value !== base.prompts[key] ? ' · Override' : '');
      btn.textContent = input.hidden ? 'Restore' : '×';
      btn.title = input.hidden ? 'Restore ' + name : 'Remove ' + name;
    }
    input.hidden = !input.value;
    input.oninput = () => { patch.prompts[key] = input.value;
      if (key === 'prompt' && hasMentions(input.value)) customInstructions = true;
      update(); rememberWork(); renderProfileBar(); renderActiveModelBar(); saveDraft(); };
    btn.onclick = () => {
      patch.prompts[key] = input.hidden ? (key === 'prompt' && mentionsEnabledForTask()
        ? remapText(base.prompts[key], p.refs || [], state.attachments.image_refs) : base.prompts[key]) : '';
      renderActiveModelBar();
      rememberWork(); renderPresetPrompts(p); renderProfileBar();
    };
    update(); box.append(row);
  }
}
function renderInherited(p) {
  $('profile-info').textContent = p.name;
}
function presetLoraRow(p, f) {
    const base = presetBase(p);
    const row = document.createElement('div');
    row.className = 'lora-row preset-part';
    row.dataset.origin = 'preset';
    const old = base.edits.find(e => e.index === f.index && e.file === f.file);
    const initialValue = old?.strength ?? f.original;
    const edit = patch.edits.find(e => e.index === f.index && e.file === f.file);
    const changed = !!old?.removed !== f.removed || (!f.removed && initialValue !== f.strength) ||
      (!!edit && !edit.removed && !old) || (!!edit && !!old && edit.strength !== old.strength);
    row.innerHTML = '<div class="section-head"><span></span><button class="small-btn" type="button"></button></div><strong></strong><div class="muted"></div>';
    row.querySelector('span').textContent = 'Preset · ' + (f.removed ? 'Removed' : f.status) + (changed ? ' · Override' : '');
    row.querySelector('strong').textContent = f.file;
    row.querySelector('.muted').textContent = f.scheduled ? 'Schedule gain × (' + f.multiplier + ')' : 'Strength';
    function set(edit, redraw=true) {
      patch.edits = patch.edits.filter(e => e.index !== f.index);
      if (edit) patch.edits.push({index:f.index,file:f.file,...edit});
      rememberWork();
      if (redraw) renderActiveLoras();
      renderActiveModelBar();
    }
    const remove = row.querySelector('button');
    remove.textContent = f.removed ? 'Restore' : '×';
    remove.title = f.removed ? 'Restore LoRA' : 'Remove preset LoRA';
    remove.onclick = () => {
      if (!f.removed && (p.accelerator || p.type === 'accelerator profile'))
        toast('Accelerator removed. You may need more sampling steps.', 'error');
      set(f.removed ? null : {removed:true});
    };
    if (!f.removed) {
      strengthControls(row,f.strength, v => {
        set(v === f.original && !edit ? null : {strength:v},false);
        row.querySelector('span').textContent = 'Preset · ' + f.status + ' · Override';
      });
    }
    const reset = document.createElement('button');
    reset.className = 'small-btn';
    reset.textContent = 'Reset to ' + (old?.removed ? 'removed' : initialValue);
    reset.onclick = () => set(old);
    row.append(reset);
    return row;
}
function strengthControls(row,value,change) {
  const group = document.createElement('div');
  group.className = 'strength-controls';
  group.innerHTML = '<input type="range" min="-5" max="5" step="0.05" aria-label="Strength"><input type="number" min="-5" max="5" step="any" aria-label="Exact strength">';
  const [slider,number] = group.children;
  slider.value = number.value = value;
  slider.oninput = () => { number.value = slider.value; change(+slider.value); };
  number.oninput = () => { if (number.value && number.validity.valid) {slider.value = number.value; change(+number.value);} };
  number.onchange = () => { if (!number.value || !number.validity.valid) number.value = slider.value; };
  row.append(group);
}

function profiles() {
  const schema = currentSchema();
  const native = [defaultProfile, ...(schema?.presets || [])];
  const mine = personal.filter(p => p.model === state.activeModel).map(p => {
    const base = native.find(row => row.id === p.base);
    const files = (p.loras || []).map(l => ({...l, status:schema.loras.includes(l.file) ? 'installed' : 'missing'}));
    const unknown = Object.keys(p.fields || {}).filter(k => !schema.fields.some(field => field.key === k));
    const error = !base ? 'Base preset unavailable' : base.error || (unknown.length ? 'Unsupported settings: ' + unknown.join(', ') : '');
    return {...p, type:'personal', error, values:{...base?.values, ...p.fields}, files:[...base?.files || [], ...files],
      download_size_bytes:base?.download_size_bytes || null,
      prompts:base?.prompts, accelerator:base?.type === "accelerator profile", baseName:base?.name, revision:base?.revision, inherited:base?.files || []};
  });
  return [...native,...mine];
}

function activeProfile() {
  return currentSchema() && profiles().find(p => p.id === state.presetId);
}

function profileFailure(p) {
  if (!p) return 'Preset unavailable. Choose another preset.';
  if (p.error) return p.error;

  if (p.refs?.length && ![...task[1],...task[2]].includes('image_refs')) return 'Choose a task that accepts references.';
  return '';
}

const loadingPresetDownloads = new Set();
const presetSizeRetryAfter = new Map();
function presetDownloadBaseId(p) {
  return p?.type === 'personal' ? p.base : p?.id;
}
function ensurePresetDownloadSize(modelType, profile) {
  if (!modelType || !profile) return;
  const files = profile.files.filter((f, index) => !profile.edits?.some(e => e.index === index && e.file === f.file && e.removed));
  if (!files.some(f => f.status === 'download')) return;
  const baseId = presetDownloadBaseId(profile);
  if (!baseId) return;
  const schema = state.schemas.get(modelType);
  const target = schema?.presets?.find(row => row.id === baseId);
  if (!target || target.download_size_bytes > 0 || profile.download_size_bytes > 0) return;
  const key = `${modelType}::${baseId}`;
  if (loadingPresetDownloads.has(key) || (presetSizeRetryAfter.get(key) || 0) > Date.now() || loadingPresetDownloads.size >= 3) return;
  loadingPresetDownloads.add(key);
  api('api/models/' + encodeURIComponent(modelType) + '/presets/' + encodeURIComponent(baseId) + '/download-size')
    .then(res => {
      if (res.download_size_bytes > 0) {
        const freshTarget = state.schemas.get(modelType)?.presets?.find(row => row.id === baseId);
        if (freshTarget) freshTarget.download_size_bytes = res.download_size_bytes;
        target.download_size_bytes = res.download_size_bytes;
        profile.download_size_bytes = res.download_size_bytes;
        if (state.activeModel === modelType) {
          renderProfileBar();
          if (editKind()) renderEditorPanel();
          if ($('profiles').open) renderProfileBrowser();
        }
      }
    })
    .catch(() => {})
    .finally(() => {
      presetSizeRetryAfter.set(key, Date.now() + 30000);
      loadingPresetDownloads.delete(key);
    });
}

function fileStatus(p) {
  const files = p.files.filter((f,index) => !p.edits?.some(e=>e.index===index && e.file===f.file && e.removed));
  if (profileFailure(p)) return profileFailure(p);
  if (files.some(f => f.status === 'missing')) return 'Missing LoRA';
  if (files.some(file => file.status === 'download')) {
    return 'Download needed' + (p.download_size_bytes > 0 ? ' \u00b7 ' + formatBytes(p.download_size_bytes) : '');
  }
  return 'Ready';
}

function profileSummary(values, count) {
  const schema = currentSchema();
  const audio = getActiveModelRecord()?.audio_controls;
  const steps = audio && !schema?.fields.some(f => f.key === 'num_inference_steps')
    ? schema?.locked_audio_steps : values.num_inference_steps;
  return [steps && steps + ' steps', values.sample_solver,
    values.guidance_scale != null && 'CFG ' + values.guidance_scale, count && count + ' LoRA' + (count > 1 ? 's' : '')]
    .filter(Boolean).join(' · ') || 'Use model settings';
}

function renderProfileBar() {
  const schema = currentSchema();
  const p = activeProfile();
  $('profile-open').disabled = $('manage-profiles').disabled = !schema;
  $('profile-save').disabled = !p || !!p.error;
  $('profile-current').textContent = p?.name || (schema ? 'Choose another preset' : 'Loading presets…');
  const overrides = state.overridesByModel[tuningKey()] || {};
  const diff = differences(p);
  $('preset-actions').hidden = !p?.id || !diff.length;
  $('profile-state').textContent = p ? (diff.length ? diff.length + (diff.length===1?' override':' overrides') : fileStatus(p)) : '';
  $('profile-state').classList.toggle('notice',!!diff.length);
  if (p && state.activeModel) ensurePresetDownloadSize(state.activeModel, p);
  const values = {...schema?.defaults,...p?.values,...overrides};
  $('profile-summary').textContent = p ? profileSummary(values,inheritedRows(p).filter(f=>!f.removed).length + state.loras.length) : '';
  for (const id of draftFields) {
    const value = id === 'video-edit-strength' && sliderOwns('denoising_strength') ? p?.values?.denoising_strength : p?.draft?.[id];
    const changed = !promptKeys[id] && value != null && String(value) !== $(id).value;
    $(id).classList.toggle('preset-changed',changed);
    let badge = $('override-' + id);
    if (changed && !badge) {
      badge = document.createElement('button');
      badge.type = 'button'; badge.className = 'small-btn field-undo';
      badge.id = 'override-' + id;
      $(id).after(badge);
    }
    if (changed) {
      badge.textContent = 'Override · Reset to ' + value;
      badge.onclick = event => {
        event.preventDefault();
        $(id).value = value;
        $(id).dispatchEvent(new Event('input',{bubbles:true}));
        $(id).dispatchEvent(new Event('change',{bubbles:true}));
      };
    } else badge?.remove();
  }
}

function rememberProfiles(schema) {
  const key = 'studio.seen.' + state.activeModel;
  const previous = loadJson(key, null);
  const next = {};
  for (const p of schema.presets || []) {
    if (previous && p.revision && previous[p.id] !== p.revision)
      p.change = previous[p.id] ? 'Updated' : 'New';
    else p.change = currentSchema()?.presets?.find(old => old.id === p.id)?.change;
    next[p.id] = p.revision;
  }
  saveJson(key, next);
}

function profileNotes(p) {
  const steps = p.values.num_inference_steps;
  const base = currentSchema().defaults.num_inference_steps;
  const lines = [];
  if (p.recommended) lines.push('WanGP recommends this accelerator for the selected model.');
  if (p.baseName) lines.push('Based on ' + p.baseName + '.');
  if (steps && base && base !== steps) lines.push('Uses ' + steps + ' sampling steps instead of ' + base +
    (steps < base ? '. Fewer steps can shorten generation. Actual speed depends on the model and hardware.' : '. More sampling steps may take longer.'));
  if (p.type === 'accelerator profile' && p.files.length) lines.push('The accelerator pairs its sampling settings with the listed LoRAs. Changing the step count may affect results.');
  if (p.files.some(f => f.status === 'download')) lines.push('WanGP may download these files' + (p.download_size_bytes > 0 ? ' (~' + formatBytes(p.download_size_bytes) + ')' : '') + ' when you generate.');
  if (p.type === 'personal' && p.baseRevision && p.baseRevision !== p.revision) lines.push('The linked profile has changed since this copy was saved.');
  if (p.type === 'default') lines.push('Uses this model’s defaults. The Quality control can adjust the step count.');
  if (p.type === 'user settings') lines.push('This WanGP configuration may contain additional saved job settings.');
  if (p.notes) lines.unshift(p.notes);
  return lines.join(' ');
}

function profileDetails(p, other) {
  const schema = currentSchema();
  const defaults = {...schema.defaults, ...schema.defaults.custom_settings};
  const keys = new Set([...Object.keys(other?.values || {}), ...Object.keys(p.values)]);
  const explanations = {
    num_inference_steps:'Number of sampling iterations.',
    guidance_scale:'How strongly the prompt guides sampling.',
    flow_shift:'Changes the timing of the denoising steps.',
    sample_solver:'Method used to update the sample each step.',
    custom_sigmas:'Custom sequence of noise levels.',
    merge_loras:'When adapter weights are combined with the model.',
    skip_steps_cache_type:'Reuses calculations across sampling steps.',
  };
  const rows = [...keys].map(k => {
    const before = other?.values[k] ?? defaults[k];
    const after = p.values[k] ?? defaults[k];
    const tip = Object.hasOwn(explanations,k) ? explanations[k] : '';
    return '<tr><td>' + escapeHtml(profileLabel(k)) + (tip ? '<small>' + tip + '</small>' : '') + '</td><td>' + escapeHtml(fmt(before)) +
      '</td><td class="' + (before !== after ? 'delta' : '') + '">' + escapeHtml(fmt(after)) + '</td></tr>';
  }).join('');
  const files = row => row.files.map(f => '<div class="file-line">' + escapeHtml(f.file) +
    '<br><b>× ' + escapeHtml(f.multiplier) + ' · ' + escapeHtml(f.status) + '</b></div>').join('') || 'None';
  const options = [...Object.keys(p.draft || {}), ...(p.refs?.length ? [p.refs.length + ' reference(s)'] : [])];
  return '<h2>' + escapeHtml(p.name) + '</h2><p>' + escapeHtml(profileNotes(p)) + '</p>' +
    (rows ? '<table><thead><tr><th>Setting</th><th>' + escapeHtml(other?.name || 'Default') +
      '</th><th>Selected</th></tr></thead><tbody>' + rows + '</tbody></table>' : '') +
    '<h3>LoRAs</h3>' + files(p) + (other ? '<h3>' + escapeHtml(other.name) + ' · LoRAs</h3>' + files(other) : '') +
    (options.length ? '<p>Also applies ' + escapeHtml(options.join(', ')) + '</p>' : '');
}

function renderProfileBrowser() {
  const all = profiles();
  let p = all.find(row => row.id === inspecting) || defaultProfile;
  const category = $('profile-filter').value;
  const recent = loadJson('studio.recent.' + state.activeModel, []);
  const term = $('profile-search').value.trim().toLowerCase();
  const rows = all.filter(row => {
    const match = !category || category === row.type || (category === 'favorites' && profileStars.has(profileKey(row.id))) ||
      (category === 'recent' && recent.includes(row.id)) || (category === 'changed' && row.change);
    return match && [row.name,row.notes,row.values.sample_solver,...row.files.map(f => f.file)].join(' ').toLowerCase().includes(term);
  });
  if (category === 'recent') rows.sort((a,b) => recent.indexOf(a.id) - recent.indexOf(b.id));
  if (rows.length && !rows.includes(p)) p = rows[0];
  inspecting = p.id;
  const list = $('profile-list');
  list.replaceChildren();
  if (!rows.length) list.textContent = 'No matching presets.';
  for (const row of rows) {
    ensurePresetDownloadSize(state.activeModel, row);
    const card = document.createElement('div');
    card.className = 'profile-row' + (row.id === inspecting ? ' chosen' : '');
    const star = profileStars.has(profileKey(row.id));
    const status = fileStatus(row);
    card.innerHTML = '<button type="button" class="profile-pick"><small>' + escapeHtml(profileTypes[row.type]) +
      (row.recommended ? ' · Recommended' : '') + (row.id === state.presetId ? ' · Active' : '') + (row.change ? ' · ' + row.change : '') +
      '</small><strong>' + escapeHtml(row.name) + '</strong><span>' +
      escapeHtml(profileSummary({...currentSchema().defaults,...row.values},row.files.length)) +
      '</span><small class="' + (status === 'Ready' ? 'delta' : 'notice') + '">' + escapeHtml(status) +
      '</small></button><button type="button" aria-label="Favorite preset" class="profile-star">' + (star ? '★' : '☆') + '</button>';
    card.firstChild.onclick = () => {
      inspecting = row.id;
      renderProfileBrowser();
      $('profile-details').scrollTop = 0;
    };
    card.lastChild.onclick = () => {
      const key = profileKey(row.id);
      if (star) profileStars.delete(key); else profileStars.add(key);
      saveJson('studio.profileStars', [...profileStars]);
      renderProfileBrowser();
    };
    list.append(card);
  }
  const other = comparison === p.id ? null : all.find(row => row.id === comparison);
  const details = $('profile-details');
  if (!rows.length) {
    details.replaceChildren();
    $('profile-message').textContent = 'Clear the search or choose a different category.';
    $('apply-profile').disabled = true;
    return;
  }
  details.innerHTML = profileDetails(p, other);
  const tools = document.createElement('div');
  tools.className = 'profile-tools';
  details.append(tools);
  function action(label, fn) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'small-btn';
    btn.textContent = label;
    btn.onclick = fn;
    tools.append(btn);
  }
  action(comparison === null ? 'Compare' : 'Clear comparison', () => {
    comparison = comparison === null ? p.id : null;
    renderProfileBrowser();
  });
  if (!p.error) action('Duplicate', () => editProfile(p, 'duplicate'));
  if (p.type === 'personal') {
    action('Edit', () => editProfile(p, 'edit'));
    action('Export', () => exportPersonal(p.id));
    action('Delete', async () => {
      if (!(await studioConfirm('Delete this personal preset?', 'This removes the preset from browser storage.', 'Delete', true))) return;
      const next = personal.filter(item => item.id !== p.id);
      if (!storePersonal(next)) return;
      if (state.presetId === p.id) applyProfile(defaultProfile);
      inspecting = '';
      renderProfileBrowser();
    });
  }
  $('profile-message').textContent = profileFailure(p) ||
    (comparison === p.id ? 'Choose a second preset to compare.' : 'Applies to ' + currentSchema().name);
  $('apply-profile').disabled = !!profileFailure(p) || !!state.loadingProfiles;
}
function personalId() {
  return 'personal:' + crypto.getRandomValues(new Uint32Array(4)).join('-');
}

function storePersonal(next) {
  try {
    localStorage.setItem(profileStore, JSON.stringify(next));
    personal.splice(0, personal.length, ...next);
    return true;
  } catch {
    alert('Preset storage is full or unavailable. Export older presets before removing any.');
    return false;
  }
}

function applyProfile(p, keepDraft = false, reset = false) {
  const schema = currentSchema();
  if (!schema || !p || profileFailure(p)) return;
  state.presetId = p.id;
  state.restored = null;
  if (reset || keepDraft) {
    delete state.overridesByModel[tuningKey()];
    saveJson(STORAGE_OVERRIDES, state.overridesByModel);
  }
  const draft = restoreWork(p,reset || keepDraft);
  state.loras = state.loras.filter(l => !(p.inherited || p.files).some(f => f.file === l.file));
  if (!keepDraft) {
    if (sliderOwns('denoising_strength') && p.values?.denoising_strength != null) {
      $('video-edit-strength').value = p.values.denoising_strength;
      $('video-edit-strength-val').textContent = Number($('video-edit-strength').value).toFixed(2);
    }

    for (const [key,value] of Object.entries(draft)) {
      if (promptKeys[key]) continue;
      if (key === 'res-tier-select' && /^\d+x\d+$/.test(value)) {
        $(key).querySelector('[data-exact]')?.remove();
        const option = new Option(value,value);
        option.dataset.exact = 'true';
        $(key).add(option);
      }
      $(key).value = value;
    }
    $('video-edit-strength-val').textContent = Number($('video-edit-strength').value).toFixed(2);
    $('neg-prompt-input').classList.toggle('hidden', !$('neg-prompt-input').value);
  }
  if (!keepDraft) initAudio(schema,p,p.audio);
  const key = 'studio.recent.' + state.activeModel;
  saveJson(key, [p.id, ...loadJson(key, []).filter(id => id !== p.id)].slice(0,10));
  saveTuning();
  saveDraft();
  renderAttachmentChips();
  renderInspectorModel(schema);
  renderActiveModelBar();
  renderReadout();
}

const draftGroups = {size:['aspect-select','res-tier-select'], duration:['duration-select'],
  prompt:['prompt-input','neg-prompt-input'], seed:['seed-input']};

function editProfile(p, mode) {
  if (!p || p.error) return;
  const mine = personal.find(row => row.id === p.id);
  const live = ['version','override','new'].includes(mode) || (mode === 'edit' && p.id === state.presetId);
  const schema = currentSchema();
  const fields = {...p.fields, ...(live ? state.overridesByModel[tuningKey()] : {})};
  if (live && sliderOwns('denoising_strength') && schema.fields.some(f => f.key === 'denoising_strength')) {
    fields.denoising_strength = Number($('video-edit-strength').value);
  }
  if (live && !p.id && schema.fields.some(field => field.key === 'num_inference_steps') && !$('quality-select').disabled && $('quality-select').value !== 'balanced') {
    const steps = schema.defaults.num_inference_steps || 20;
    fields.num_inference_steps = $('quality-select').value === 'fast' ? Math.max(4,Math.round(steps*.6)) : Math.min(80,Math.round(steps*1.4));
  }
  editing = {
    id:mode === 'edit' ? p.id : personalId(),
    model:state.activeModel, base:p.base ?? p.id, baseRevision:p.revision,
    fields, loras:live ? state.loras : mine?.loras || [],
    refs:live ? state.attachments.image_refs : mine?.refs || [],
    audio:live ? audioSnapshot() : mine?.audio,
    draft:live ? Object.fromEntries(draftFields.map(key => [key,$(key).value])) : mine?.draft || {},
    edits:structuredClone(live ? patch.edits : mine?.edits || []),
    live,
  };
  if (live && p.id) for (const [id,key] of Object.entries(promptKeys)) {
    if (p.prompts?.[key] || p.draft?.[id] != null) editing.draft[id] = patch.prompts[key];
    else if (p.prompts?.prompt || p.prompts?.negative_prompt) editing.draft[id] = '';
  }
  $('editor-title').textContent = mode === 'edit' ? 'Edit preset' : 'Create preset';
  $('profile-name').value = mode === 'edit' ? p.name : mode === 'duplicate' ? p.name + ' copy' : '';
  if (mode === 'version' || mode === 'override') {
    let n = 2;
    let name = mode === 'override' ? p.name + ' (personal)' : p.name + ' v2';
    while (personal.some(x=>x.model===editing.model && x.name===name)) name = p.name + ' v' + (++n);
    $('profile-name').value = name;
    $('editor-title').textContent = mode === 'override' ? 'Update as personal preset' : 'Create new version';
  }
  $('profile-notes').value = p.notes || '';
  $('profile-base').textContent = 'Linked to ' + (p.baseName || p.name) + '. The original WanGP file stays unchanged. ' +
    (live ? 'Uses your current adjustments.' : 'Apply first to adjust settings in the inspector.');
  for (const box of $('profile-parts').querySelectorAll('input')) {
    const keys = draftGroups[box.value];
    box.disabled = box.value === 'refs' ? !editing.refs.length || editing.refs.some(r => !r.path) :
      keys ? !keys.every(key => key in editing.draft) || (box.value === 'duration' && state.mode !== 'video') ||
        (box.value === 'size' && !['image','video'].includes(state.mode)) : false;
    box.checked = !box.disabled && (box.value === 'prompt' && live && p.id ?
      !!(p.prompts?.prompt || p.prompts?.negative_prompt || mine?.draft?.['prompt-input'] != null) : keys ? keys.some(k => k in (mine?.draft || {})) :
      box.value === 'refs' ? !!mine?.refs?.length : true);
  }
  $('profile-editor').showModal();
  $('profile-name').focus();
}

function savePersonal(e) {
  e.preventDefault();
  const name = $('profile-name').value.trim();
  if (!name || personal.some(p => p.model === editing.model && p.id !== editing.id && p.name.toLowerCase() === name.toLowerCase()))
    return alert('Choose a unique preset name.');
  const {id, model, base, baseRevision} = editing;
  const record = {id, model, base, baseRevision, name, notes:$('profile-notes').value.trim(), draft:{}};
  for (const box of $('profile-parts').querySelectorAll('input:checked')) {
    const keys = draftGroups[box.value];
    if (keys) for (const key of keys) record.draft[key] = editing.draft[key];
    else record[box.value] = structuredClone(editing[box.value]);
  }
  if (editing.audio && record.fields) {
    record.audio = structuredClone(editing.audio);
    if (!Object.hasOwn(record.draft,'prompt-input')) {
      delete record.audio.values['music-style'];
      delete record.audio.values['neg-prompt-input'];
      record.audio.negative = false;
    }
  }
  if (record.loras) record.edits = editing.edits;
  if (!storePersonal([...personal.filter(p => p.id !== id), record])) return;
  if (!editing.live) {
    delete working[JSON.stringify([model,id])];
    saveJson('studio.working.v1',working);
  }
  $('profile-editor').close();
  inspecting = id;
  const p = profiles().find(item => item.id === id);
  if (editing.live) applyProfile(p, true);
  if ($('profiles').open) {
    $('profile-search').value = $('profile-filter').value = '';
    renderProfileBrowser();
  }
  toast('Saved ' + name);
}

function exportPersonal(id) {
  const p = personal.find(row => row.id === id);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(p,null,2)],{type:'application/json'}));
  a.download = p.name + '.studio.json';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

async function importPersonal(file) {
  try {
    if (!file || file.size > 512000) throw Error();
    const raw = JSON.parse(await file.text());
    const schema = currentSchema();
    if (raw.model !== state.activeModel || ![defaultProfile,...schema.presets].some(p => p.id === raw.base)) throw Error();
    const fields = raw.fields || {};
    const loras = raw.loras || [];
    const refs = raw.refs || [];
    const draft = raw.draft || {};
    for (const [key,value] of Object.entries(fields)) {
      const f = schema.fields.find(field => field.key === key);
      if (!f || !['boolean','number','string'].includes(typeof value)) throw Error();
    }
    if (!Array.isArray(loras) || !loras.every(l => typeof l.file === 'string' && Number.isFinite(Number(l.multiplier)))) throw Error();
    if (!Array.isArray(refs) || !refs.every(r => typeof r.path === 'string' && typeof r.name === 'string')) throw Error();
    for (const [key,value] of Object.entries(draft)) {
      if (!Object.values(draftGroups).flat().includes(key) || typeof value !== 'string') throw Error();
      if ($(key).tagName === 'SELECT' && ![...$(key).options].some(opt => opt.value === value) &&
        !(key === 'res-tier-select' && /^\d+x\d+$/.test(value))) throw Error();
    }
    const edits = raw.edits || [];
    if (!Array.isArray(edits) || !edits.every(e=>Number.isInteger(e.index) && typeof e.file==='string' &&
      (e.removed === true || (Number.isFinite(e.strength) && Math.abs(e.strength)<=5)))) throw Error();
    const audio = raw.audio;
    if (audio && (audio.model !== state.activeModel || typeof audio.flags !== 'string' ||
        !audio.values || Object.values(audio.values).some(v => typeof v !== 'string'))) throw Error();
    const item = {audio,edits,id:personalId(), model:raw.model, base:raw.base, fields, draft,
      name:String(raw.name || 'Imported').slice(0,80), notes:String(raw.notes || '').slice(0,500),
      refs:refs.map(({path,name,uid,label,role,who}) => ({path,name,uid,label,role,who})), loras:loras.map(({file,multiplier}) => ({file,multiplier:Number(multiplier)}))};
    if (personal.some(p => p.name === item.name && p.model === item.model)) item.name += ' copy';
    if (!storePersonal([...personal,item])) return;
    inspecting = item.id;
    $('profile-search').value = $('profile-filter').value = '';
    renderProfileBrowser();
  } catch { alert('Choose a Studio JSON preset for this model with an available base profile.'); }
}

async function loadSchema(model, refresh = false) {
  const request = ++schemaRequest;
  state.loadingProfiles = true;
  renderActiveModelBar();
  $('profile-refresh').disabled = $('apply-profile').disabled = true;
  try {
    const schema = await api('api/models/' + encodeURIComponent(model), {cache:'no-store'});
    const prevSizes = new Map((state.schemas.get(model)?.presets || []).filter(p => p.download_size_bytes > 0).map(p => [p.id, p.download_size_bytes]));
    schema.presets = (schema.presets || []).filter(p => p.values && p.files).map(p =>
      p.download_size_bytes > 0 ? p : {...p, download_size_bytes: prevSizes.get(p.id) ?? p.download_size_bytes ?? null});
    if (request !== schemaRequest || model !== state.activeModel) return;
    rememberProfiles(schema);
    state.schemas.set(model, schema);
    const p = activeProfile();
    if (!refresh && p && !state.restored) {
      if (p.id || working[tuningKey()]) {
        const draft = restoreWork(p);
        for (const [id,value] of Object.entries(draft)) if (!promptKeys[id]) $(id).value = value;
      } else patch = presetBase(p);
      renderAttachmentChips();
    } else if (!p || state.restored) patch = presetBase(p || defaultProfile);
    initAudio(schema,p || defaultProfile,pendingAudio || p?.audio);
    pendingAudio = null;
    renderInspectorModel(schema);
    document.querySelectorAll('.inspector-section').forEach(el => el.classList.remove('hidden'));
    if (schema.capabilities?.soundtrack) {
      $('lora-add-btn').closest('.inspector-section')?.classList.add('hidden');
    }
    if (!p) toast('The selected preset is unavailable. Choose another preset.', 'error');
  } catch (error) {
    if (request !== schemaRequest) return;
    if (refresh) alert('Could not refresh presets. ' + error.message);
    else {
      const attention = $('attention');
      attention.textContent = '';
      const span = document.createElement('span');
      span.textContent = 'Could not load model settings: ' + error.message + ' ';
      const retry = document.createElement('button');
      retry.type = 'button'; retry.className = 'small-btn'; retry.textContent = 'Retry';
      retry.onclick = () => loadSchema(model);
      attention.append(span, retry);
      toast(error.message, 'error');
    }
  } finally {
    if (request === schemaRequest) {
      state.loadingProfiles = false;
      if (editKind()) renderEditor();
      $('profile-refresh').disabled = false;
      renderActiveModelBar();
      if ($('profiles').open) renderProfileBrowser();
    }
  }
}

function setupProfiles() {
  $('preset-update').onclick = () => {
    const p = activeProfile();
    editProfile(p,p.type === 'personal' ? 'edit' : 'override');
  };
  $('preset-version').onclick = () => editProfile(activeProfile(),'version');
  $('preset-reset').onclick = () => applyProfile(activeProfile(),false,true);
  $('preset-diff').onclick = () => alert(differences(activeProfile()).join('\n'));
  $('manage-profiles').onclick = $('profile-open').onclick = () => {
    inspecting = state.presetId;
    comparison = null;
    $('profile-search').value = $('profile-filter').value = '';
    $('profile-model').textContent = currentSchema().name;
    renderProfileBrowser();
    $('profiles').showModal();
    $('profile-list').querySelector('.chosen')?.scrollIntoView({block:'nearest'});
    loadSchema(state.activeModel,true);
  };
  $('profile-refresh').onclick = () => loadSchema(state.activeModel,true);
  $('profile-search').oninput = $('profile-filter').onchange = renderProfileBrowser;
  $('apply-profile').onclick = () => {
    const p = profiles().find(row => row.id === inspecting);
    if (!p || profileFailure(p) || state.loadingProfiles) return;
    applyProfile(p);
    $('profiles').close();
    toast('Applied ' + p.name);
  };
  $('profile-new').onclick = $('profile-save').onclick = () => editProfile(activeProfile() || defaultProfile,'new');
  $('profile-form').onsubmit = savePersonal;
  $('profile-import').onclick = () => $('profile-file').click();
  $('profile-file').onchange = e => {
    const file = e.target.files[0];
    if (file) importPersonal(file);
    e.target.value = '';
  };
}

// Inpaint Mask Painter ------------------------------------------------------------------------------------------------
const maskState = { mode: 'brush', history: [], pointer: null, zoom: 1, panX: 0, panY: 0, space: false, panPointer: null, panOrigin: null, baseline: document.createElement('canvas') };

function applyMaskTransform() {
  maskState.zoom = Math.max(1, Math.min(6, maskState.zoom || 1));
  if (maskState.zoom <= 1.001) { maskState.zoom = 1; maskState.panX = 0; maskState.panY = 0; }
  const wrap = $('mask-canvas-wrap');
  if (wrap) wrap.style.transform = `translate(${maskState.panX}px, ${maskState.panY}px) scale(${maskState.zoom})`;
  const label = $('mask-zoom-label');
  if (label) label.textContent = Math.round(maskState.zoom * 100) + '%';
  $('mask-zoom-out').disabled = maskState.zoom <= 1.001;
  $('mask-zoom-in').disabled = maskState.zoom >= 5.999;
  $('mask-zoom-fit').disabled = maskState.zoom <= 1.001 && !maskState.panX && !maskState.panY;
}

function hideMaskCursor() {
  $('mask-cursor')?.classList.add('hidden');
}

function updateMaskCursor(e = null) {
  const cursor = $('mask-cursor');
  const draw = $('mask-draw-canvas');
  if (!cursor || !draw || !$('mask-painter').open || maskState.space || maskState.panPointer != null) return hideMaskCursor();
  const size = Math.max(4, Number($('mask-size').value));
  cursor.style.width = size + 'px';
  cursor.style.height = size + 'px';
  if (e) {
    cursor.style.left = e.clientX + 'px';
    cursor.style.top = e.clientY + 'px';
    cursor.classList.remove('hidden');
  }
}

// Work in strips to avoid allocating full-size pixel buffers for large images.
function maskPixels(ctx, operation) {
  let painted = false;
  const {width, height} = ctx.canvas;
  for (let y = 0; y < height; y += 128) {
    const pixels = ctx.getImageData(0, y, width, Math.min(128, height - y));
    const d = pixels.data;
    for (let i = 0; i < d.length; i += 4) {
      if (operation === 'export') {
        d[i] = d[i+1] = d[i+2] = d[i+3] > 20 ? 255 : 0;
        painted ||= d[i] === 255;
        d[i+3] = 255;
      } else {
        const selected = operation === 'invert' ? d[i+3] <= 20 :
          d[i+3] > 20 && d[i] + d[i+1] + d[i+2] >= 384;
        d[i] = 239;
        d[i+1] = d[i+2] = 68;
        d[i+3] = selected ? 255 : 0;
      }
    }
    ctx.putImageData(pixels, 0, y);
  }
  return painted;
}

async function openMaskPainter() {
  const target = state.attachments;
  if (!target.image_guide?.path) return toast('Add a source image first.', 'error');
  const base = $('mask-base-canvas');
  const draw = $('mask-draw-canvas');
  const load = async file => {
    const img = new Image();
    img.src = 'api/file?path=' + encodeURIComponent(file.path);
    await img.decode();
    return img;
  };
  const source = target.image_guide;
  const mask = target.image_mask;
  try {
    const [img, previous] = await Promise.all([load(source), mask?.path ? load(mask) : null]);
    if (target !== state.attachments || source !== target.image_guide || mask !== target.image_mask || $('mask-painter').open) return;
    base.width = draw.width = maskState.baseline.width = img.naturalWidth;
    base.height = draw.height = maskState.baseline.height = img.naturalHeight;
    base.getContext('2d').drawImage(img, 0, 0);
    const ctx = draw.getContext('2d');
    if (previous) {
      ctx.drawImage(previous, 0, 0, draw.width, draw.height);
      maskPixels(ctx, 'import');
      maskState.baseline.getContext('2d').drawImage(draw, 0, 0);
    }
    maskState.history = [];
    maskState.pointer = null;
    maskState.redo = [];
    maskState.zoom = 1;
    maskState.panX = 0;
    maskState.panY = 0;
    maskState.space = false;
    maskState.panPointer = null;
    applyMaskTransform();
    hideMaskCursor();
    $('mask-undo-btn').disabled = $('mask-redo-btn').disabled = true;
    $('mask-brush-btn').click();
    $('mask-painter').showModal();
  } catch {
    toast('Could not open the source or existing mask. Check the attachments.', 'error');
  }
}

function setupMaskPainter() {
  const draw = $('mask-draw-canvas');
  const ctx = draw.getContext('2d', {willReadFrequently:true});
  const baseline = maskState.baseline.getContext('2d', {willReadFrequently:true});
  const dialog = $('mask-painter');
  dialog.onclose = () => {
    maskState.history = [];
    maskState.redo = [];
    maskState.pointer = null;
    maskState.panPointer = null;
    maskState.space = false;
    maskState.zoom = 1;
    maskState.panX = 0;
    maskState.panY = 0;
    $('mask-stage').classList.remove('panning');
    hideMaskCursor();
    applyMaskTransform();
    draw.width = maskState.baseline.width = $('mask-base-canvas').width = 0;
  };
  dialog.oncancel = e => { if ($('mask-apply-btn').disabled) e.preventDefault(); };
  for (const mode of ['brush', 'eraser']) {
    $('mask-' + mode + '-btn').onclick = () => {
      maskState.mode = mode;
      for (const tool of ['brush','eraser']) {
        const button = $('mask-' + tool + '-btn');
        button.classList.toggle('active', mode === tool);
        button.setAttribute('aria-pressed', String(mode === tool));
      }
    };
  }

  function paint(context, action, start = 0) {
    if (action.mode === 'clear') return context.clearRect(0,0,draw.width,draw.height);
    if (action.mode === 'invert') return maskPixels(context, 'invert');
    const pts = action.points;
    context.save();
    context.globalCompositeOperation = action.mode === 'eraser' ? 'destination-out' : 'source-over';
    context.lineWidth = action.width;
    context.lineCap = context.lineJoin = 'round';
    context.fillStyle = context.strokeStyle = '#ef4444';
    if (!start) {
      context.beginPath();
      context.arc(pts[0],pts[1],action.width / 2,0,Math.PI * 2);
      context.fill();
    }
    if (pts.length > 2) {
      context.beginPath();
      context.moveTo(pts[start], pts[start+1]);
      for (let i = start + 2; i < pts.length; i += 2) context.lineTo(pts[i],pts[i+1]);
      context.stroke();
    }
    context.restore();
  }

  $('mask-size').oninput = e => {
    $('brush-size-label').textContent = e.target.value + ' px';
    updateMaskCursor();
  };
  $('mask-opacity').oninput = e => { draw.style.opacity = e.target.value / 100; };
  $('mask-zoom-in').onclick = () => { maskState.zoom *= 1.25; applyMaskTransform(); };
  $('mask-zoom-out').onclick = () => { maskState.zoom /= 1.25; applyMaskTransform(); };
  $('mask-zoom-fit').onclick = () => { maskState.zoom = 1; maskState.panX = 0; maskState.panY = 0; applyMaskTransform(); };
  $('mask-stage').addEventListener('wheel', e => {
    e.preventDefault();
    maskState.zoom *= e.deltaY < 0 ? 1.2 : 1 / 1.2;
    applyMaskTransform();
  }, { passive: false });
  dialog.addEventListener('keydown', e => {
    if (e.code === 'Space' && !e.target.closest('button,input,select,textarea')) {
      e.preventDefault();
      if (!maskState.space) {
        maskState.space = true;
        $('mask-stage').classList.add('panning');
        hideMaskCursor();
      }
      return;
    }
    if (!(e.ctrlKey || e.metaKey) || !['z','y'].includes(e.key.toLowerCase())) return;
    e.preventDefault();
    $(e.key.toLowerCase() === 'y' || e.shiftKey ? 'mask-redo-btn' : 'mask-undo-btn').click();
  });
  dialog.addEventListener('keyup', e => {
    if (e.code === 'Space') {
      maskState.space = false;
      $('mask-stage').classList.remove('panning');
    }
  });
  function historyButtons() {
    $('mask-undo-btn').disabled = !maskState.history.length;
    $('mask-redo-btn').disabled = !maskState.redo.length;
  }
  function record(action) {
    maskState.redo = [];
    const history = maskState.history;
    // Fold old operations into one baseline, regardless of the source resolution.
    while (history.length >= 25 || history.reduce((n,a) => n + (a.points?.length || 0), 0) > 200000)
      paint(baseline, history.shift());
    history.push(action);
    historyButtons();
    paint(ctx, action);
  }
  const point = e => {
    const r = draw.getBoundingClientRect();
    return [(e.clientX-r.left)*draw.width/r.width, (e.clientY-r.top)*draw.height/r.height];
  };
  draw.onpointerdown = e => {
    if ((e.button === 1 || (e.button === 0 && maskState.space)) && maskState.panPointer == null) {
      e.preventDefault();
      draw.setPointerCapture(e.pointerId);
      maskState.panPointer = e.pointerId;
      maskState.panOrigin = { x: e.clientX - maskState.panX, y: e.clientY - maskState.panY };
      $('mask-stage').classList.add('panning');
      hideMaskCursor();
      return;
    }
    if (e.button !== 0 || maskState.pointer != null || maskState.panPointer != null) return;
    draw.setPointerCapture(e.pointerId);
    maskState.pointer = e.pointerId;
    record({mode:maskState.mode, width:Number($('mask-size').value)*draw.width/draw.getBoundingClientRect().width, points:point(e)});
    updateMaskCursor(e);
  };
  draw.onpointermove = e => {
    if (maskState.panPointer === e.pointerId && maskState.panOrigin) {
      maskState.panX = e.clientX - maskState.panOrigin.x;
      maskState.panY = e.clientY - maskState.panOrigin.y;
      applyMaskTransform();
      return;
    }
    updateMaskCursor(e);
    if (maskState.pointer !== e.pointerId) return;
    const action = maskState.history.at(-1);
    const start = action.points.length - 2;
    action.points.push(...point(e));
    paint(ctx, action, start);
  };
  draw.onpointerleave = () => { if (maskState.pointer == null) hideMaskCursor(); };
  draw.onlostpointercapture = draw.onpointerup = draw.onpointercancel = e => {
    if (maskState.panPointer === e.pointerId) {
      maskState.panPointer = null;
      maskState.panOrigin = null;
      if (!maskState.space) $('mask-stage').classList.remove('panning');
    }
    if (maskState.pointer === e.pointerId) maskState.pointer = null;
  };
  $('mask-undo-btn').onclick = () => {
    if (maskState.pointer != null || !maskState.history.length) return;
    maskState.redo.push(maskState.history.pop());
    historyButtons();
    ctx.clearRect(0,0,draw.width,draw.height);
    ctx.drawImage(maskState.baseline,0,0);
    for (const action of maskState.history) paint(ctx,action);
  };
  $('mask-redo-btn').onclick = () => {
    if (maskState.pointer != null || !maskState.redo.length) return;
    const action = maskState.redo.pop();
    maskState.history.push(action);
    paint(ctx, action);
    historyButtons();
  };
  for (const mode of ['clear','invert']) {
    $('mask-' + mode + '-btn').onclick = () => {
      if (maskState.pointer == null) record({mode});
    };
  }
  $('mask-apply-btn').onclick = async () => {
    const controls = dialog.querySelectorAll('button');
    controls.forEach(b => b.disabled = true);
    const out = document.createElement('canvas');
    try {
      out.width = draw.width;
      out.height = draw.height;
      const output = out.getContext('2d', {willReadFrequently:true});
      output.drawImage(draw,0,0);
      if (!maskPixels(output,'export')) throw Error('Paint an area to regenerate before applying the mask.');
      const blob = await new Promise(resolve => out.toBlob(resolve,'image/png'));
      if (!blob) throw Error('Failed to encode mask PNG.');
      await uploadFileForSlot(new File([blob], 'inpaint-mask.png', {type:'image/png'}), 'image_mask');
      dialog.close();
      toast('Mask applied.');
    } catch (error) {
      alert(error.message);
    } finally {
      out.width = 0;
      controls.forEach(b => b.disabled = false);
      historyButtons();
    }
  };
}

// Video Tools, Framing & Action Menus ----------------------------------------------------------------------------
function closeActionMenus() {
  let closed = false;
  for (const menu of document.querySelectorAll('.action-menu')) {
    const trigger = menu.querySelector('.menu-trigger');
    const popover = menu.querySelector('.menu-popover');
    if (popover && !popover.classList.contains('hidden')) closed = true;
    trigger?.setAttribute('aria-expanded', 'false');
    if (popover) {
      popover.classList.add('hidden');
      popover.style.position = '';
      popover.style.left = '';
      popover.style.top = '';
      popover.style.right = '';
      popover.style.bottom = '';
    }
  }
  return closed;
}

function positionMenuPopover(trigger, popover) {
  popover.style.position = 'fixed';
  popover.style.left = '0px';
  popover.style.top = '0px';
  popover.style.right = 'auto';
  popover.style.bottom = 'auto';
  const tr = trigger.getBoundingClientRect();
  const pr = popover.getBoundingClientRect();
  const spaceBelow = window.innerHeight - tr.bottom - 8;
  const spaceAbove = tr.top - 8;
  const preferDown = Boolean(popover.classList.contains('prompt-history-popover')
    || (!popover.closest('.lightbox-actions') && !popover.closest('.image-actions')));
  const openDown = preferDown
    ? (spaceBelow >= pr.height || spaceBelow >= spaceAbove)
    : (spaceAbove < pr.height && spaceBelow > spaceAbove);
  const top = openDown
    ? Math.min(tr.bottom + 6, Math.max(8, window.innerHeight - pr.height - 8))
    : Math.max(8, tr.top - pr.height - 6);
  const alignRight = tr.left + pr.width > window.innerWidth - 8;
  const left = alignRight
    ? Math.max(8, tr.right - pr.width)
    : Math.min(tr.left, Math.max(8, window.innerWidth - pr.width - 8));
  popover.style.top = `${Math.round(top)}px`;
  popover.style.left = `${Math.round(left)}px`;
}

async function runViggleTurbo(item) {
  const model = viggleBase();
  if (!model) return toast('Qwen Image 2.1 base is unavailable.', 'error');
  await sendImageToTask(item, 'image', 'AI Edit', 'image_refs', false, true);
  if (task?.[0] !== 'AI Edit') return;
  const original = state.attachments;
  await selectModel(model.model_type);
  if (state.attachments !== original || state.activeModel !== model.model_type) return;
  const turbo = profiles().find(p => p.type === 'accelerator profile' && /viggle/i.test(p.name) && p.values.num_inference_steps === 6);
  if (turbo && !profileFailure(turbo)) applyProfile(turbo, true);
  else toast('Viggle six-step profile unavailable. Check the preset picker.', 'error');
  mutateRefs({type:'restore', refs:[{path:item.path,name:item.name}]});
  $('prompt-input').value = $('neg-prompt-input').value = '';
  inputsChanged();
  $('editor-panel').scrollIntoView({block:'center'});
}

function setupActionMenus() {
  document.addEventListener('click', async (e) => {
    const trigger = e.target.closest('.action-menu .menu-trigger');
    if (trigger) {
      e.stopPropagation();
      const menu = trigger.closest('.action-menu');
      const popover = menu.querySelector('.menu-popover');
      const open = popover.classList.contains('hidden');
      closeActionMenus();
      if (open) {
        popover.classList.remove('hidden');
        trigger.setAttribute('aria-expanded', 'true');
        positionMenuPopover(trigger, popover);
        moveMenuFocus(popover, 1, 'start');
      }
      return;
    }
    const subBtn = e.target.closest('.action-menu .menu-sub-wrap > button');
    if (subBtn) {
      e.stopPropagation();
      const wrap = subBtn.parentElement;
      const sub = wrap.querySelector(':scope > .menu-sub');
      if (!sub) return;
      if (wrap.classList.contains('enhance-quality-sub-wrap')) {
        const inLightbox = Boolean(wrap.closest('#lightbox'));
        renderEnhanceQualitySubmenu(sub, () => (inLightbox ? state.lightboxItem : previewItem), closeActionMenus);
      }
      const opening = sub.classList.contains('hidden');
      document.querySelectorAll('.action-menu .menu-sub').forEach(el => {
        if (el !== sub && !el.contains(wrap)) el.classList.add('hidden');
      });
      if (opening) {
        sub.classList.remove('hidden');
        subBtn.setAttribute('aria-expanded', 'true');
        positionSubmenu(wrap, sub);
      } else {
        subBtn.setAttribute('aria-expanded', 'false');
      }
      return;
    }
    const videoBtn = e.target.closest('.action-menu .menu-popover button[data-video-action]');
    if (videoBtn) {
      e.stopPropagation();
      const action = videoBtn.dataset.videoAction;
      const inLightbox = Boolean(videoBtn.closest('#lightbox'));
      const item = inLightbox ? state.lightboxItem : previewItem;
      closeActionMenus();
      if (!item) return;
      if (action === 'edit') sendVideoToTask(item, 'Edit a video', 'video_guide');
      else if (action === 'outpaint') sendVideoToTask(item, 'Outpaint a video', 'video_guide');
      else if (action === 'remake') sendVideoToTask(item, 'Remake a video', 'video_guide');
      else if (action === 'soundtrack') sendVideoToTask(item, soundtrackTask, 'video_source');
      else if (action === 'export') openExport(item);
      else if (action === 'lipread') openLipRead(item);
      else if (action === 'cut') openCut(item);
      else if (action === 'frames') chooseFrame(item, inLightbox);
      else if (action === 'grab-frame') grabVideoFrame(item, inLightbox, 'animate');
      else if (action === 'grab-frame-edit') grabVideoFrame(item, inLightbox, 'ai-edit');
      else if (action === 'last-frame') useLastFrame(item);
      else if (action === 'last-frame-edit') useLastFrame(item, 'ai-edit');
      else if (action === 'continue-current') continueFromHere(item, inLightbox, false);
      else if (action === 'save-frame') saveCurrentFrame(item, inLightbox);
      else if (action === 'continue-last') continueFromHere(item, inLightbox, true);
      else if (action === 'variation') imageAction(videoBtn, true);
      else if (action === 'interpolate') openUpscaleDialog(item, null, action);
      else if (action === 'voice-tools') openUpscaleDialog(item, null, 'voice_replacement');
      else if (action === 'upscale') openUpscaleDialog(item);
      return;
    }
    const imgBtn = e.target.closest('.action-menu .menu-popover button[data-image-action]');
    if (imgBtn) {
      e.stopPropagation();
      const action = imgBtn.dataset.imageAction;
      const inLightbox = Boolean(imgBtn.closest('#lightbox'));
      const item = inLightbox ? state.lightboxItem : previewItem;
      closeActionMenus();
      if (!item) return;
      if (action === 'viggle-turbo') await runViggleTurbo(item);
      else if (Object.hasOwn(editTasks, action)) await openEditor(item, action);
      else if (action === 'add-ref') receiveMedia(null, item, 'image_refs', null);
      else if (action === 'edit-refs') sendImageToTask(item, 'image', 'Edit with references', 'image_refs');
      else if (action === 'inpaint') sendImageToTask(item, 'image', 'Inpaint', 'image_guide', true);
      else if (action === 'outpaint') sendImageToTask(item, 'image', 'Outpaint image', 'image_guide');
      else if (action === 'img2img') sendImageToTask(item, 'image', 'Image to image', 'image_guide');
      else if (action === 'end-frame') sendImageToTask(item, 'video', 'First and last frame', 'image_end', false, false);
      else if (action === 'ref-video') sendImageToTask(item, 'video', 'Reference to video', 'image_refs', false, true);
      else if (action === 'to-3d') sendImageToTask(item, '3d', 'Image to 3D', 'image_refs');
      else if (action === 'variation') imageAction(imgBtn, true);
      else if (action === 'upscale') openUpscaleDialog(item);
      else if (action === 'ai-upscale') sendImageToAiUpscale(item);
      else if (action === 'crop') openCropDialog(item);
      return;
    }
    if (!e.target.closest('.action-menu')) closeActionMenus();
  });
  document.addEventListener('keydown', (e) => {
    const trigger = e.target.closest('.action-menu .menu-trigger');
    if (trigger && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      e.preventDefault();
      const popover = trigger.closest('.action-menu')?.querySelector('.menu-popover');
      if (popover?.classList.contains('hidden')) trigger.click();
      else if (popover) moveMenuFocus(popover, e.key === 'ArrowDown' ? 1 : -1, e.key === 'ArrowDown' ? 'start' : 'end');
      return;
    }
    const popover = e.target.closest('.action-menu .menu-popover');
    if (!popover || popover.classList.contains('hidden')) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      moveMenuFocus(popover, e.key === 'ArrowDown' ? 1 : -1);
    } else if (e.key === 'Home' || e.key === 'End') {
      e.preventDefault();
      moveMenuFocus(popover, 1, e.key === 'Home' ? 'start' : 'end');
    } else if (e.key === 'Escape') {
      e.preventDefault();
      const btn = popover.closest('.action-menu')?.querySelector('.menu-trigger');
      closeActionMenus();
      btn?.focus();
    }
  });
}

async function openEditor(item, action) {
  if (!item) return;
  await sendImageToTask(item, 'image', action, 'image_refs', false, true);
  if (task?.[0] !== action) return;
  $('prompt-input').value = $('neg-prompt-input').value = '';
  $('neg-prompt-input').classList.add('hidden');
  renderActiveModelBar();
  saveDraft();
  $('editor-panel').scrollIntoView({block:'center'});
}

function viggleBase() {
  return modelsForMode('image').find(m => m.capabilities.ai_edit && m.model_type === 'qwen_image_21_7B');
}

function cardName(ref, idx) {
  const secondary = editKind() && (isRefPinned(idx) || editKind() === 'character_swap')
    ? editLabel(idx) : ref.role;
  return ['@Image' + (idx + 1), ref.label, secondary].filter(Boolean).join(' · ');
}

function editLabel(i) {
  if (!i) return 'Original';
  if (editKind() === 'character_swap') return 'Sheet ' + i;
  if (editKind() === 'style_transfer' && i === 1) return 'Style';
  return 'Ref ' + (i + 1);
}

function editorGroup(model, compatible) {
  if (!compatible) return 'Unsupported';
  if (editKind() === 'character_swap') return 'Viggle Image Swap';
  if (editKind() === 'matting') return 'Background removal';
  if (editKind() === 'layers') return 'Layer decomposition';
  if (model.editor.route.includes('V')) return 'Control image';
  if (model.upscale_limits.pixels >= 3840 * 2160) return 'High resolution';
  return isFastModel(model) ? 'Fast editors' : 'Reference editors';
}

function buildEditPrompt() {
  const refs = state.attachments.image_refs.slice(1);
  if (editKind() === 'character_swap') {
    const template = getActiveModelRecord()?.editor?.swap_prompt;
    const person = template?.person || 'Replace {who} in image 1 with the character from image {image}.';
    return [...refs.map((ref,i) => person.replace('{image}', i + 2).replace('{who}', () =>
      ref.who?.trim() || (refs.length === 1 ? 'the person' : 'person ' + (i + 1) + ' from the left'))),
      template?.end || 'Preserve the pose, expression, lighting and background.'].join(' ');
  }
  const roles = refs.map((ref,i) => 'Use image ' + (i+2) + ' as the ' + (ref.role || 'visual reference') + '.');
  if (editKind() === 'style_transfer') roles.shift();
  return [editKind() === 'style_transfer' ? 'Apply the style of image 2 to image 1. Preserve the composition and subjects of image 1.' :
    'Edit image 1.', ...roles].filter(Boolean).join(' ');
}

function renderEditor() {
  const kind = editKind();
  const refs = state.attachments.image_refs;
  const swap = kind === 'character_swap';
  const model = getActiveModelRecord();
  const editor = model?.editor;
  const general = kind === 'ai_edit' || kind === 'style_transfer';
  $('editor-panel').classList.toggle('hidden', !kind);
  $('save-set').textContent = swap ? 'Save sheets' : 'Save set';
  if (!enhancing) $('enhance-btn').textContent = swap ? '✦ Enhance swap prompt' : '✦ Enhance prompt';
  document.querySelector('.prompt-row').classList.toggle('hidden', kind === 'matting');
  if (!kind) return;
  $('editor-title').textContent = swap ? 'Viggle · Character Swap' : task[0];
  $('editor-help').textContent = {
    character_swap:'Add the original first, then one 3:2 sheet per person (1536×1024). Portrait on the left, front, side and back views on the right. A face photo alone won’t work. Non-commercial research and evaluation only.',
    style_transfer:'Image 1 supplies the scene. Image 2 supplies the style. Add further references only if needed.',
    ai_edit:'Describe the change to the original. Add optional references and assign their roles directly on their cards above.',
    layers:'Add one picture. Describe visible layers from front to back, or leave the prompt empty for the model default.',
    matting:'Add one picture for a transparent PNG cutout. The model supplies its own prompt.'
  }[kind];
  $('prompt-input').placeholder = swap ? 'Describe who to replace or build the prompt above…' :
    kind === 'layers' ? 'Optional layer instructions…' : kind === 'matting' ? 'Fixed background removal prompt' : 'What should change?';
  const availability = availabilityLabel(model);
  $('editor-model').textContent = !editor?.route ? 'Choose an editor' :
    [availability, swap ? '6 steps · CFG 1 · Viggle Turbo' : editor.route.includes('V') ? 'Control image' : 'Original aspect',
      verifiedRefLimit(model) ? `${refs.length}/${verifiedRefLimit(model)} images` : `${refs.length} images`,
      (model.upscale_limits.pixels / 1e6).toFixed(2) + ' MP recommended'].join(' · ');
  $('editor-size-row').classList.toggle('hidden', !general);
  $('editor-strength-row').classList.toggle('hidden', !editor?.route?.includes('G'));
  if (general && /viggle/i.test(activeProfile()?.name || '')) {
    $('editor-model').textContent += ' · Viggle Turbo is best for simple edits with up to three images. 2K is unverified.';
  }
  $('build-edit').classList.toggle('hidden', !(swap || general) || refs.length < 2);
  $('build-edit').textContent = swap ? 'Build swap prompt' : 'Add reference instructions';
  const fast = $('editor-fast');
  fast.replaceChildren();
  if (general && currentSchema()) {
    for (const profile of profiles().filter(p => /viggle|pruna/i.test(p.name) && p.type !== 'personal')) {
      ensurePresetDownloadSize(state.activeModel, profile);
      const btn = document.createElement('button');
      btn.className = 'small-btn';
      btn.type = 'button';
      btn.textContent = profile.name + ' · ' + fileStatus(profile);
      btn.disabled = !!profileFailure(profile) || missingLora(profile);
      btn.onclick = () => applyProfile(profile);
      fast.append(btn);
    }
  }
}

function sourceFraming() {
  return ['Inpaint', 'Image to image', 'Edit with references',
    'Animate an image', 'First and last frame', 'Edit a video', 'Remake a video', 'Extend a video'].includes(task?.[0]);
}

function matchSourceDurationTask() {
  return ['Edit a video', 'Remake a video', 'Outpaint a video'].includes(task?.[0]);
}

function renderImageWorkflow() {
  const name = task?.[0];
  const model = getActiveModelRecord();
  const caps = model?.capabilities || {};
  const strength = $('video-edit-mode').value.includes('G');
  $('video-edit-strength').closest('label').classList.toggle('hidden', ['Image to image', 'Edit a video'].includes(name) && !strength);
  const guide = {
    'Text to image':'Describe the subject, scene and lighting. Use the generation preset to change speed or quality.',
    'Edit with references':'Add the main image first. Drag the remaining images into prompt order. Some models keep the first image’s proportions.',
    'Image to image':strength ? 'Lower strength preserves more of the input. Higher strength gives the model more freedom.' :
      'This control mode does not use adjustable denoising. Choose a mode that supports it to change strength.',
    'Inpaint':'Paint the region to replace, then describe what should appear there. Reopen Paint mask to refine it.',
    'Outpaint image':outpaintMethod(caps) + ' · ' + (caps.image_outpaint_editor
      ? 'The editor fills blurred borders. Studio blends the original back in. Edges may show seams.'
      : caps.image_outpaint_native ? 'The model extends the canvas directly.' : 'Studio masks the new area for inpainting.') +
      ' Pick a direction for 50% more space or adjust the framing.',
    'Image to 3D':'Use a clear subject with a simple background. Include the full silhouette and avoid cropped edges.',
    'Animate an image':'The picture becomes the first frame. Describe subject motion, camera movement and timing.',
    'First and last frame':'Interpolate motion between Start Frame and End Frame while matching source framing.',
    'Edit a video':'Restyle or guide generation from Original video. Match original preserves aspect and clip length by default.',
    'Remake a video':'Attach Original video and painted reference frame(s) to remake the scene.',
    'Extend a video':'Continue from Source Video with optional overlap frames and end frame.',
  }[name];
  $('image-workflow').classList.toggle('hidden', !guide);
  if (!guide) return;
  const limits = state.mode === 'image' ? model?.upscale_limits : null;
  $('image-workflow-title').textContent = [name, limits && (limits.pixels / 1e6).toFixed(2) +
    (limits.fallback ? ' MP default' : ' MP recommended'), caps.single_reference && name === 'Edit with references' && 'One image only'].filter(Boolean).join(' · ');
  $('image-workflow-help').textContent = guide;
  $('image-frame-row').classList.toggle('hidden', !sourceFraming());
}

const audioPanels = ['song-tools','audio-options','music-style-field','lyrics-buttons','duration-chips',
  'audio-duration-field','audio-strength-field','reset-negative'];
const audioSlots = ['audio_guide','audio_guide2','audio_guide3','custom_guide'];
let audioSource, pendingAudio, negativeEdited;

function audioRequest() {
  const m = getActiveModelRecord(), c = m?.audio_controls;
  if (!audioSource || !c) return {};
  const duration = $('audio-duration').value;
  return {
    audio_prompt_type:audioSource.code + ($('audio-option').checked ? c.option.flag : ''),
    ...(c.modes.choices?.length && {model_mode:$('audio-mode').value}),
    ...(!$('music-style-field').classList.contains('hidden') && {alt_prompt:$('music-style').value}),
    ...(m.duration_slider && duration !== '' && {audio_duration:Number(duration)}),
    ...(audioSource.strength && {audio_scale:Number($('audio-strength').value)}),
  };
}

function audioSnapshot() {
  if (!audioSource) return pendingAudio;
  const request = audioRequest();
  return {model:state.activeModel, flags:request.audio_prompt_type, mode:request.model_mode,
    negative:negativeEdited, values:Object.fromEntries(['music-style','audio-duration','audio-strength',
      'neg-prompt-input'].map(id => [id,$(id).value]))};
}

function audioDurationLabel(model) {
  if (audioSource?.code === 'AC') return 'Total including source (seconds)';
  if (model.base_model_type === 'minimax_h3_tts_ref2va_pruned') return 'Duration (seconds, frame-aligned)';
  const slider = model.duration_slider;
  return slider.label || slider.name || (state.mode === 'speech' ? 'Maximum duration (seconds)' : 'Target duration (seconds)');
}

function initAudio(schema, profile, snapshot) {
  const model = getActiveModelRecord(), c = model?.audio_controls;
  if (!c) return;
  if (snapshot?.model !== state.activeModel) snapshot = null;
  const values = {...schema.defaults,...profile.values,...profile.prompts};
  const fields = snapshot?.values || {};
  const music = model.capabilities.music, slider = model.duration_slider;
  const guided = ['Voice reference','Audio variation'].includes(task[0]);
  const sources = c.sources.filter(s => !guided || Object.keys(s.slots).length);
  if (!sources.length) return;
  const flags = String(snapshot?.flags ?? profile.values?.audio_prompt_type ??
    (task[0] === 'Text to speech' && c.sources.some(s => s.code === '') && values.audio_prompt_type?.includes('A')
      ? (c.option.flag && values.audio_prompt_type.includes(c.option.flag) ? c.option.flag : '')
      : !guided && c.default == null && c.sources[0].code === '' && schema.defaults.audio_prompt_type === 'A'
      ? '' : values.audio_prompt_type ?? c.default ?? ''));
  const code = c.option.flag ? flags.replace(c.option.flag,'') : flags;
  function choices(id,label,items,value) {
    const select = $(id);
    select.parentElement.classList.toggle('hidden',!items.length);
    select.previousElementSibling.textContent = label;
    select.replaceChildren(...items.map(item => Array.isArray(item) ? new Option(...item) : new Option(item,item)));
    if (items.some(item => String(Array.isArray(item) ? item[1] : item) === String(value))) select.value = value;
    select.title = select.selectedOptions[0]?.text || '';
  }
  $('audio-options').classList.remove('hidden');
  choices('audio-source',c.label || 'Audio source',sources.map(s => [s.label,s.code]),code);
  choices('audio-mode',c.modes.label || 'Mode',c.modes.choices || [],snapshot?.mode ?? values.model_mode ?? c.modes.default);
  $('option-label').textContent = c.option.label || '';
  $('audio-option').parentElement.classList.toggle('hidden',!c.option.flag);
  $('audio-option').checked = !!c.option.flag && flags.includes(c.option.flag);
  $('alt-label').textContent = (c.alt.label || 'Music style') + (c.required ? ' (required)' : '');
  $('music-style').required = c.required;
  $('music-style').placeholder = music ? 'Genre, BPM, key, vocal style (e.g. soul, 90 BPM, D minor, warm alto)' : c.alt.placeholder || '';
  $('music-style').value = fields['music-style'] ?? profile.prompts?.alt_prompt ?? (c.required ? '' : values.alt_prompt ?? '');
  $('audio-strength').value = fields['audio-strength'] ?? values.audio_scale ?? 0.5;
  $('audio-duration-field').classList.toggle('hidden',!slider);
  if (slider) Object.assign($('audio-duration'),{min:slider.min,max:slider.max,step:slider.increment || 'any',
    value:fields['audio-duration'] ?? values.duration_seconds ?? slider.default ?? slider.min});
  const neg = $('neg-prompt-input');
  negativeEdited = !!snapshot?.negative;
  neg.value = negativeEdited ? fields['neg-prompt-input'] : values.negative_prompt ?? '';
  neg.classList.toggle('hidden',!model.capabilities.negative || !neg.value);
  $('reset-negative').classList.toggle('hidden',!model.capabilities.negative);
  $('reset-negative').onclick = () => {
    neg.value = values.negative_prompt ?? '';
    negativeEdited = false;
    neg.classList.remove('hidden');
    saveDraft();
  };
  function buttons(id,items,action) {
    $(id).classList.toggle('hidden',!music || !items.length);
    $(id).replaceChildren(...items.map(item => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'small-btn';
      button.textContent = typeof item === 'number' ? item + 's' : item;
      button.disabled = typeof item === 'number' && (item < slider.min || item > slider.max ||
        !!(slider.increment && (item-slider.min)%slider.increment));
      button.onclick = () => action(item);
      return button;
    }));
  }
  buttons('lyrics-buttons',['[Verse]','[Chorus]','[Instrumental]'],tag => {
    const input = $('prompt-input');
    input.focus();
    input.setRangeText((input.selectionStart && input.value[input.selectionStart-1] !== '\n' ? '\n' : '') + tag + '\n',
      input.selectionStart,input.selectionEnd,'end');
    input.dispatchEvent(new Event('input',{bubbles:true}));
  });
  buttons('duration-chips',slider ? [30,60,120,240] : [],seconds => {
    $('audio-duration').value = seconds;
    $('audio-duration').dispatchEvent(new Event('input',{bubbles:true}));
  });
  function strength() {
    $('strength-label').textContent = c.scale + ' · ' + Number($('audio-strength').value).toFixed(2) +
      (audioSource.code === 'AE' ? ' (higher changes more)' : ' (higher follows source more closely)');
  }
  function changeSource() {
    audioSource = sources.find(s => s.code === $('audio-source').value) || sources[0];
    task = [task[0],Object.keys(audioSource.slots),[]];
    filterSettings();
    for (const key of audioSlots) if (!task[1].includes(key)) delete state.attachments[key];
    $('audio-source').title = audioSource.label;
    $('audio-help').textContent = model.base_model_type === 'minimax_h3_tts_ref2va_pruned'
      ? 'For speech, start each turn with Speaker 1: or Speaker 2: and put directions in brackets. Plain descriptions can produce music or sounds. Each reference needs at least 2 seconds.'
      : audioSource.code === 'AI' ? 'Set inpaint start and end in Advanced settings.' :
      audioSource.code === 'AC' ? 'Total duration must exceed the recording.' :
      audioSource.label.length > 35 ? audioSource.label : c.modes.description || c.alt.description || '';
    $('music-style-field').classList.toggle('hidden',!(music || Object.keys(c.alt).length) ||
      !!(c.alt.audio_prompt_type && !audioSource.code.includes(c.alt.audio_prompt_type)));
    $('song-tools').classList.toggle('hidden', task[0] !== 'Music' || !music ||
      $('music-style-field').classList.contains('hidden'));
    syncSongTools();
    $('audio-strength-field').classList.toggle('hidden',!audioSource.strength);
    if (slider) $('audio-duration-label').textContent = audioDurationLabel(model);
    strength();
    renderAttachmentChips();
    renderActiveModelBar();
    renderReadout();
    saveDraft();
  }
  $('audio-strength').oninput = strength;
  $('audio-source').onchange = changeSource;
  $('audio-option').onchange = saveDraft;
  $('audio-mode').onchange = event => {
    event.target.title = event.target.selectedOptions[0].text;
    saveDraft();
  };
  changeSource();
}

function syncVideoEditMode() {
  const name = task?.[0] || '';
  if (name !== 'Edit a video' && name !== 'Image to image') return;
  const sel = $('video-edit-mode');
  const prev = sel.value || sel.dataset.pending || '';
  const modes = name === 'Image to image'
    ? (getActiveModelRecord()?.image_edit_modes || [])
    : (getActiveModelRecord()?.video_edit_modes || []);
  const fallbackLabel = name === 'Image to image' ? 'Control Image' : 'Control Video';
  const options = modes.length ? modes : [{ label: fallbackLabel, value: 'V' }];
  sel.replaceChildren(...options.map(m => new Option(m.label, m.value)));
  const hasRefs = Boolean(state.attachments.image_refs?.length);
  const hasUvPair = name !== 'Image to image'
    && options.some(m => m.value === 'UV')
    && options.some(m => m.value === 'UVI');
  const mismatchedPrev = hasUvPair && ((prev === 'UVI' && !hasRefs) || (prev === 'UV' && hasRefs));
  if (prev && !mismatchedPrev && options.some(m => m.value === prev)) {
    sel.value = prev;
    delete sel.dataset.pending;
  } else if (hasUvPair) {
    sel.value = hasRefs ? 'UVI' : 'UV';
    delete sel.dataset.pending;
  } else {
    const preferred = name === 'Image to image' ? ['V', 'VG', 'UV'] : ['GV', 'VGI', 'UVI', 'VU', 'VG', 'V'];
    const def = preferred.find(v => options.some(m => m.value === v));
    sel.value = def || options[0].value;
  }
  $('video-edit-strength-val').textContent = Number($('video-edit-strength').value || 0.75).toFixed(2);
}

function renderTaskControls() {
  renderPromptHistory();
  const name = task?.[0] || '';
  const isEditTask = name === 'Edit a video' || name === 'Image to image';
  const isOutpaintTask = name === 'Outpaint a video' || name === 'Outpaint image';
  $('extend-controls').classList.toggle('hidden', name !== 'Extend a video');
  $('video-edit-controls').classList.toggle('hidden', !isEditTask);
  $('video-outpaint-controls').classList.toggle('hidden', !isOutpaintTask);
  $('video-outpaint-controls').classList.toggle('image-canvas', name === 'Outpaint image');
  $('outpaint-directions').classList.toggle('hidden', name !== 'Outpaint image');
  const automatic = sourceFraming() && $('image-framing').value !== 'manual';
  $('aspect-select').closest('.chip-control')?.classList.toggle('hidden', automatic || isOutpaintTask || isUpscale() || !!editKind() || !['video','image'].includes(state.mode));
  $('res-tier-select').closest('.chip-control').classList.toggle('hidden', automatic || isUpscale() || !!editKind() || !['video','image'].includes(state.mode));
  const model = getActiveModelRecord();
  const music = model?.capabilities.music && state.mode === 'audio';
  if (!model?.audio_controls || !['audio','speech'].includes(state.mode)) {
    for (const id of audioPanels) $(id).classList.add('hidden');
  }
  const soundtrack = name === soundtrackTask;
  $('soundtrack-note').classList.toggle('hidden', !soundtrack);
  $('generate-btn').textContent = soundtrack ? 'Generate preview' : 'Generate';
  if (soundtrack) $('prompt-input').placeholder = 'Footsteps on gravel, birds in the trees, light wind…';
  document.querySelector('label[for="prompt-input"]').textContent = soundtrack ? 'Sound description (optional)' : music ? 'Lyrics or [Instrumental]' : 'Prompt';
  if (music) $('prompt-input').placeholder = 'Enter lyrics or [Instrumental]';
  const fps = model?.fps || 16;
  const minF = model?.frames_minimum || 17;
  const maxF = model?.frames_maximum || 337;
  const lockedF = model?.video_length_locked;
  const durSelect = $('duration-select');
  const durCustom = $('duration-custom');
  durCustom.min = String(Math.max(0.1, Number((minF / fps).toFixed(2))));
  durCustom.max = String(Math.max(Number(durCustom.min), Number((maxF / fps).toFixed(2))));
  durSelect.disabled = Boolean(lockedF);
  durCustom.disabled = Boolean(lockedF);
  $('duration-custom-label').classList.toggle('hidden', state.mode !== 'video' || durSelect.value !== 'custom');
  $('upscale-controls').classList.toggle('hidden', !isUpscale());
  $('upscale-size').classList.toggle('hidden', !isUpscale());
  $('computed-readout').classList.toggle('hidden', isUpscale());
  if (isUpscale()) renderUpscaleControls();
  if (editKind()) renderEditor();

  if (isEditTask) {
    syncVideoEditMode();
  }
  renderImageWorkflow();
  if (isOutpaintTask) {
    $('outpaint-mode-ratio').classList.toggle('active', outpaintMode === 'ratio');
    $('outpaint-mode-ratio').setAttribute('aria-pressed', String(outpaintMode === 'ratio'));
    $('outpaint-mode-margins').classList.toggle('active', outpaintMode === 'margins');
    $('outpaint-mode-margins').setAttribute('aria-pressed', String(outpaintMode === 'margins'));
    $('outpaint-ratio-fields').classList.toggle('hidden', outpaintMode !== 'ratio');
    $('outpaint-margin-fields').classList.toggle('hidden', outpaintMode !== 'margins');
    renderOutpaintPreview();
  }
  renderReadout();
}

const outpaintSourceAspects = new Map();
function outpaintSourceAspect() {
  const slot = task?.[0] === 'Outpaint image' ? 'image_guide' : 'video_guide';
  const path = state.attachments[slot]?.path;
  if (path && outpaintSourceAspects.get(path)) return outpaintSourceAspects.get(path);
  if (path && !outpaintSourceAspects.has(path)) {
    outpaintSourceAspects.set(path, null);
    const done = (w, h) => {
      if (w > 0 && h > 0) { outpaintSourceAspects.set(path, w / h); renderOutpaintPreview(); }
    };
    const url = 'api/file?path=' + encodeURIComponent(path);
    if (slot === 'image_guide') {
      const img = new Image();
      img.onload = () => done(img.naturalWidth, img.naturalHeight);
      img.src = url;
    } else {
      const video = document.createElement('video');
      video.preload = 'metadata';
      video.onloadedmetadata = () => done(video.videoWidth, video.videoHeight);
      video.src = url;
    }
  }
  const [aw, ah] = ($('aspect-select').value || '16:9').split(':').map(Number);
  return aw > 0 && ah > 0 ? aw / ah : 16 / 9;
}

function renderOutpaintPreview() {
  const canvas = $('outpaint-preview');
  const inner = $('outpaint-preview-inner');
  const image = task?.[0] === 'Outpaint image';
  const path = image && state.attachments.image_guide?.path;
  inner.textContent = path ? '' : image ? 'Image' : 'Video';
  inner.style.backgroundImage = path ? 'url("api/file?path=' + encodeURIComponent(path) + '")' : '';
  const src = outpaintSourceAspect(); // source width/height
  const fit = (outerW, outerH) => {
    const scale = Math.min((image ? 118 : 82) / outerW, (image ? 104 : 72) / outerH);
    canvas.style.width = Math.max(image ? 1 : 18, Math.round(outerW * scale)) + 'px';
    canvas.style.height = Math.max(image ? 1 : 18, Math.round(outerH * scale)) + 'px';
  };
  if (outpaintMode === 'margins') {
    const top = Math.max(0, parseInt($('outpaint-top').value || '0', 10) || 0);
    const bottom = Math.max(0, parseInt($('outpaint-bottom').value || '0', 10) || 0);
    const left = Math.max(0, parseInt($('outpaint-left').value || '0', 10) || 0);
    const right = Math.max(0, parseInt($('outpaint-right').value || '0', 10) || 0);
    // Margins are % of the source dimensions; inner box keeps the source aspect.
    const outerW = src * (1 + (left + right) / 100);
    const outerH = 1 + (top + bottom) / 100;
    fit(outerW, outerH);
    inner.style.left = (100 * src * left / 100 / outerW).toFixed(1) + '%';
    inner.style.top = (100 * top / 100 / outerH).toFixed(1) + '%';
    inner.style.width = (100 * src / outerW).toFixed(1) + '%';
    inner.style.height = (100 / outerH).toFixed(1) + '%';
    return;
  }
  const [rw, rh] = ($('outpaint-ratio').value || '16:9').split(':').map(Number);
  const ratio = (rw > 0 && rh > 0) ? rw / rh : 16 / 9;
  fit(ratio, 1);
  // Source fitted inside the target canvas, preserving its real aspect.
  const innerW = Math.min(src, ratio);
  const innerH = innerW / src;
  const anchor = $('outpaint-anchor').value;
  const x = anchor === '0 0 0 100' ? 0 : anchor === '0 0 100 0' ? ratio - innerW : (ratio - innerW) / 2;
  const y = anchor === '0 100 0 0' ? 0 : anchor === '100 0 0 0' ? 1 - innerH : (1 - innerH) / 2;
  inner.style.left = (100 * x / ratio).toFixed(1) + '%';
  inner.style.top = (100 * y).toFixed(1) + '%';
  inner.style.width = (100 * innerW / ratio).toFixed(1) + '%';
  inner.style.height = (100 * innerH).toFixed(1) + '%';
}
function clearExactSize() {
  const size = $('res-tier-select');
  if (size.selectedOptions[0]?.hasAttribute('data-exact')) size.value = '720p';
  size.querySelector('[data-exact]')?.remove();
}

function setupTaskControls() {
  $('video-edit-mode').addEventListener('change', () => {
    delete $('video-edit-mode').dataset.pending;
    renderImageWorkflow();
    saveDraft();
  });
  $('video-edit-strength').addEventListener('input', () => {
    $('video-edit-strength-val').textContent = Number($('video-edit-strength').value || 0.75).toFixed(2);
    saveDraft();
    renderProfileBar();
  });
  for (const [id, mode] of [['outpaint-mode-ratio', 'ratio'], ['outpaint-mode-margins', 'margins']]) {
    $(id).addEventListener('click', () => {
      if (mode !== outpaintMode) clearExactSize();
      outpaintMode = mode;
      renderTaskControls();
      saveDraft();
    });
  }
  for (const id of ['outpaint-ratio', 'outpaint-anchor', 'outpaint-top', 'outpaint-bottom', 'outpaint-left', 'outpaint-right']) {
    $(id).addEventListener('input', () => {
      if (id !== 'outpaint-anchor') clearExactSize();
      renderOutpaintPreview(); renderReadout(); saveDraft();
    });
  }
  for (const btn of document.querySelectorAll('[data-outpaint-preset]')) {
    btn.addEventListener('click', () => {
      clearExactSize();
      outpaintMode = 'margins';
      const parts = btn.dataset.outpaintPreset.split(' ');
      ['outpaint-top', 'outpaint-bottom', 'outpaint-left', 'outpaint-right'].forEach((id, i) => {
        $(id).value = parts[i];
      });
      renderTaskControls();
      saveDraft();
    });
  }
}

const preserveKeys = ['composition','style','identity'];
const upscaleDimensions = new Map();
let upscaleReady = false;
function isUpscale() { return task?.[0] === 'AI Upscale'; }
function upscaleScale() {
  const scale = $('upscale-scale').value;
  return Number(scale === 'custom' ? $('upscale-custom').value : scale);
}
function upscaleValues() {
  return Object.fromEntries([...$('upscale-controls').querySelectorAll('input,select')].map(el =>
    [el.id, el.type === 'checkbox' ? el.checked : el.value]));
}
function restoreUpscale(values) {
  for (const el of $('upscale-controls').querySelectorAll('input,select')) {
    if (el.type === 'checkbox') el.checked = values?.[el.id] ?? el.defaultChecked;
    else el.value = values?.[el.id] ?? (el.options ? [...el.options].find(o => o.defaultSelected).value : el.defaultValue);
  }
}
function recommendedUpscaler(model) {
  return model.upscale_route === 'I' && isFastModel(model);
}
function upscaleGroup(model, compatible) {
  if (!compatible) return 'Unsupported';
  if (recommendedUpscaler(model)) return 'Recommended · fast reference editor';
  if (model.upscale_route === 'I') return 'Reference editors';
  if (model.upscale_route === 'V') return 'Experimental · plain control';
  return 'Image to image · adjustable denoising';
}
function renderUpscaleControls() {
  const model = getActiveModelRecord();
  const route = model?.upscale_route || '';
  $('prompt-input').placeholder = 'Optional detail instructions…';
  $('upscale-custom-label').classList.toggle('hidden', $('upscale-scale').value !== 'custom');
  $('upscale-strength-row').classList.toggle('hidden', !route.includes('G'));
  $('upscale-value').textContent = Number($('upscale-strength').value).toFixed(2);
  $('upscale-hint').textContent = (model ? upscaleGroup(model, !!route) + ' · ' : '') +
    'Preservation uses prompt guidance. Details may change.' +
    ($('upscale-tiled').checked ? ' Tiles take longer and may show seams.' : '');
}
async function sendImageToAiUpscale(item) {
  const current = getActiveModelRecord();
  if (!state.lastModelByMode['AI Upscale'] && current?.capabilities.ai_upscale && !current.capabilities.required_file) {
    state.lastModelByMode['AI Upscale'] = current.model_type;
  }
  await sendImageToTask(item, 'image', 'AI Upscale', 'image_guide', false, true);
  if (isUpscale()) {
    $('upscale-controls').scrollIntoView({block:'center'});
    $('neg-prompt-input').classList.add('hidden');
    $('prompt-input').value = '';
    $('neg-prompt-input').value = '';
    inputsChanged();
  }
}

function loadImageSize(path) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve([img.naturalWidth, img.naturalHeight]);
    img.onerror = () => resolve(null);
    img.src = 'api/file?path=' + encodeURIComponent(path);
  });
}

function resetComposerForSource(taskName, slot, path, clearOthers = false) {
  const priorSource = slot === 'image_refs' ? state.attachments.image_refs[0] : state.attachments[slot];
  if (clearOthers || priorSource?.path !== path) {
    if (sourceFraming()) $('image-framing').value = 'source';
    if (sourceFraming() || taskName === 'Outpaint image') clearExactSize();
    if (matchSourceDurationTask()) {
      $('duration-select').querySelector('[data-exact]')?.remove();
      $('duration-select').value = 'auto';
    }
    // A fresh setup for this media: stale inputs from the task draft
    // (an old mask, guide or references) must not hijack the generation.
    mutateRefs({type:'reset', refs:[], quiet:true});
    state.attachments = { image_refs: [] };
    state.restored = undefined;
    state.referenceMode = '';
  }
}

async function sendImageToTask(item, mode, taskName, slot, openMask = false, clearOthers = false) {
  if (!item || !task) return;
  const capKey = slotCapKey(slot, [taskName]);
  if (!modelsForMode(mode).some(m => m.capabilities[capKey])) {
    return toast(`No ${mode} model supports "${taskName}".`, 'error');
  }
  const keepExisting = !clearOthers && taskName === 'First and last frame' && task?.[0] === 'First and last frame';
  setFocus(false);
  showComposer(true);
  await setMode(mode, taskName);
  if (task?.[0] !== taskName) return;
  if (!keepExisting) resetComposerForSource(taskName, slot, item.path, clearOthers);
  const file = { path: item.path, name: item.name };
  if (slot === 'image_refs') addReference(file, state.attachments.image_refs[0]);
  else setAttachment(state.attachments, slot, file);
  renderTaskControls();
  inputsChanged();
  if ($('lightbox').open) $('lightbox').close();
  if (openMask) openMaskPainter();
  else $('prompt-input').focus();
}

function openCropDialog(item) {
  if (item?.kind === 'image') return openMediaEditor(item);
}
async function openLipRead(item) {
  try {
    const {openReader} = await import('./lipread.js');
    openReader(item, api, {
      sendToSpeech(text) {
        if ($('lightbox').open) $('lightbox').close();
        setMode('speech', 'Text to speech');
        $('prompt-input').value = text;
        inputsChanged();
        $('prompt-input').focus();
        toast('Transcript sent to Speech composer.');
      },
      onDubQueued(job) {
        if (job) upsertJob(job);
        toast('Video dubbing queued.');
      },
    });
  } catch (err) { toast(err.message, 'error'); }
}

async function openCut(item, recipe) {
  try {
    const info = await api('api/video/details?' + new URLSearchParams({path:item.path, revision:item.revision}));
    openMediaEditor(item, info, recipe);
  } catch (err) { toast(err.message, 'error'); }
}

// Work in displayed pixels. Convert the selection back to source coordinates only at export.
function turnCrop({x,y,w,h}, height) {
  return {x:height-y-h, y:x, w:h, h:w};
}
function sourceCrop(s, W, H) {
  let r = s.rect;
  for (let angle = s.rotate; angle < 360 && s.rotate; angle += 90)
    r = turnCrop(r, angle % 180 ? W : H);
  return {x:s.flip ? W-r.x-r.w : r.x, y:r.y, width:r.w, height:r.h};
}

function openMediaEditor(item, info, recipe) {
  const video = !!info, prefix = video ? 'cut' : 'crop';
  const dialog = $(video ? 'video-cut' : 'crop-dialog');
  if (dialog.open) return;
  dialog.replaceChildren($('media-editor-template').content.cloneNode(true));
  const ui = Object.fromEntries([...dialog.querySelectorAll('[data-el]')].map(el => [el.dataset.el, el]));
  if (!video) {
    ui.timeline.remove();
    ui.sound.remove();
    ui.resolution.remove();
  }
  const media = document.createElement(video ? 'video' : 'img');
  media.playsInline = true;
  media.draggable = false;
  media.id = prefix+'-media';
  ui.media.append(media);
  for (const key of ['width','height','reset','lock','note','save'])
    ui[key].id = prefix+'-'+(key === 'save' && !video ? 'save-btn' : key);
  ui.title.textContent = video ? 'Crop, resize & trim' : 'Crop & resize';
  ui.source.textContent = item.name || item.path;
  ui.save.disabled = true;
  ui.note.textContent = 'Loading preview…';
  dialog.querySelector('.me-main').inert = true;
  const url = 'api/file?' + new URLSearchParams({path:item.path,revision:item.revision});
  const controller = new AbortController();
  const {signal} = controller;
  const min = video ? 2 : 16;
  const clamp = (n,a,b) => Math.max(a,Math.min(b,n));
  const align = n => video ? Math.max(2,Math.round(n/2)*2) : Math.max(1,Math.round(n));
  let W,H,s,initial,scale,zoom=1,panX=0,panY=0,preview=false,space=false,saving=false,timeline;
  const undo=[], redo=[];
  const width = () => s.rotate%180 ? H : W;
  const height = () => s.rotate%180 ? W : H;
  const fit = () => { zoom=1; panX=panY=0; };
  function checkpoint() {
    if (undo.length >= 80) undo.shift();
    undo.push(structuredClone(s));
    redo.length=0;
  }
  function change(fn) {
    if (!s || saving) return;
    checkpoint();
    fn();
    render();
  }
  function restore(from,to) {
    if (!from.length || saving) return;
    to.push(s);
    s=from.pop();
    fit();
    render();
  }
  ui.undo.onclick=()=>restore(undo,redo);
  ui.redo.onclick=()=>restore(redo,undo);
  function size() {
    const {w,h}=s.rect;
    if (!s.axis) { s.ow=align(w); s.oh=align(h); }
    else if (s.lock) {
      if (s.axis==='ow') s.oh=align(s.ow*h/w);
      else s.ow=align(s.oh*w/h);
    }
  }
  function setSize(axis,n) {
    s.axis=axis;
    s[axis]=align(n);
    size();
  }
  for (const [key,axis] of [['width','ow'],['height','oh']]) {
    ui[key].onchange=()=>{
      const raw = Number(ui[key].value);
      if (Number.isFinite(raw) && raw > 0) change(()=>setSize(axis, raw));
      else render();
    };
  }
  ui.lock.onclick=()=>change(()=>{ s.lock=!s.lock; size(); });
  ui.clearSize.onclick=()=>change(()=>{ s.axis=null; s.lock=true; size(); });
  for (const b of dialog.querySelectorAll('[data-scale]')) b.onclick=()=>change(()=>{
    s.ow=align(s.rect.w*b.dataset.scale);
    s.oh=align(s.rect.h*b.dataset.scale);
    s.axis=+b.dataset.scale===1 ? null : 'ow';
  });
  ui.resolution.onchange=()=>change(()=>{
    if (ui.resolution.value) {
      s.lock=true;
      setSize(s.rect.w>=s.rect.h?'oh':'ow',parseInt(ui.resolution.value));
    }
  });
  const ratios=['Free','Original','16:9','9:16','1:1','4:3','4:5','3:2','2.39:1','Custom'];
  const custom=[...ui.custom.querySelectorAll('input')];
  function selectRatio(label) {
    const [a,b]=label==='Custom' ? custom.map(el=>+el.value) : label.split(':').map(Number);
    const ratio=label==='Original' ? width()/height() : label==='Free' ? 0 : a/b;
    if (label!=='Free' && (!(ratio>0) || ratio*min>width() || min/ratio>height())) {
      ui.note.textContent='This ratio does not fit the source.';
      return;
    }
    change(()=>{
      s.label=label;
      s.ratio=ratio;
      s.custom=custom.map(el=>el.value);
      if (!ratio) return;
      const r=s.rect;
      const w=Math.round(Math.min(width(),height()*ratio));
      const h=Math.round(Math.min(height(),width()/ratio));
      s.rect={x:clamp(Math.round(r.x+(r.w-w)/2),0,width()-w),
        y:clamp(Math.round(r.y+(r.h-h)/2),0,height()-h),w,h};
      size();
    });
  }
  for (const el of custom) el.onchange=()=>selectRatio('Custom');
  for (const label of ratios) {
    const b=document.createElement('button');
    b.dataset[prefix+'Aspect']=label;
    const [x,y]=label.split(':').map(Number);
    if (y) {
      const icon=document.createElement('i');
      icon.style.width=14*Math.min(1,x/y)+'px';
      icon.style.height=14*Math.min(1,y/x)+'px';
      b.append(icon);
    }
    b.append(label);
    b.onclick=()=>selectRatio(label);
    ui.ratios.append(b);
  }
  ui.clearCrop.onclick=()=>change(()=>{
    s.rect={x:0,y:0,w:width(),h:height()};
    s.label='Free'; s.ratio=0; fit(); size();
  });
  function transform(turns,mirror=false) {
    change(()=>{
      for (let i=0;i<turns;i++) {
        s.rect=turnCrop(s.rect,height());
        s.rotate=(s.rotate+90)%360;
      }
      if (mirror) {
        s.rect.x=width()-s.rect.x-s.rect.w;
        s.flip=!s.flip;
        s.rotate=(360-s.rotate)%360;
      }
      if (turns%2) {
        [s.ow,s.oh]=[s.oh,s.ow];
        if (s.axis) s.axis=s.axis==='ow'?'oh':'ow';
        if (s.ratio) {
          s.ratio=1/s.ratio;
          if (s.label!=='Original') {
            const reversed=s.label.split(':').reverse().join(':');
            if (s.label!=='Custom') s.custom=s.label.split(':');
            s.custom.reverse();
            s.label=ratios.includes(reversed)?reversed:'Custom';
          }
        }
      }
      fit();
    });
  }
  ui.left.onclick=()=>transform(3);
  ui.right.onclick=()=>transform(1);
  ui.horizontal.onclick=()=>transform(0,true);
  ui.vertical.onclick=()=>transform(2,true);
  const exact={};
  for (const [k,name] of Object.entries({x:'Left',y:'Top',w:'Crop width',h:'Crop height'})) {
    const label=document.createElement('label'), input=document.createElement('input');
    input.type='number'; input.min='xy'.includes(k)?0:min;
    label.append(name,input); ui.exact.append(label); exact[k]=input;
    input.onchange=()=>{
      const raw = Number(input.value);
      if (!Number.isFinite(raw)) { render(); return; }
      change(()=>{
        const r=s.rect, value=Math.round(raw);
        if (k==='x') r.x=clamp(value,0,width()-r.w);
        if (k==='y') r.y=clamp(value,0,height()-r.h);
        if (k==='w'||k==='h') resize(r,k==='w'?'e':'s',value-r.w,value-r.h);
      });
    };
  }
  function resize(r,dir,dx,dy) {
    const west=dir.includes('w'), north=dir.includes('n');
    const maxW=west?r.x+r.w:width()-r.x, maxH=north?r.y+r.h:height()-r.y;
    let w=clamp(r.w+(/[we]/.test(dir)?(west?-dx:dx):0),min,maxW);
    let h=clamp(r.h+(/[ns]/.test(dir)?(north?-dy:dy):0),min,maxH);
    if (s.ratio) {
      const q=s.ratio;
      const wanted=dir==='n'||dir==='s'||(dir.length===2 && Math.abs(dy*q)>Math.abs(dx))?h*q:w;
      w=clamp(wanted,Math.max(min,min*q),Math.min(maxW,maxH*q));
      h=Math.min(maxH,Math.round(w/q));
      w=Math.min(maxW,Math.round(w));
    }
    s.rect={x:r.x+(west?r.w-w:0),y:r.y+(north?r.h-h:0),w,h};
    size();
  }
  function layout() {
    if (!s || !dialog.open) return;
    const r=s.rect, vw=ui.view.clientWidth-32, vh=ui.view.clientHeight-32;
    const w=preview?s.ow:width(), h=preview?s.oh:height();
    scale=Math.max(.001,Math.min(vw/w,vh/h))*(preview?1:zoom);
    const sx=preview?scale*w/r.w:scale, sy=preview?scale*h/r.h:scale;
    const fw=width()*sx, fh=height()*sy;
    panX=clamp(panX,-fw/2,fw/2); panY=clamp(panY,-fh/2,fh/2);
    Object.assign(ui.frame.style,{width:fw+'px',height:fh+'px',
      left:(ui.view.clientWidth-fw)/2+(preview?(width()/2-r.x-r.w/2)*sx:panX)+'px',
      top:(ui.view.clientHeight-fh)/2+(preview?(height()/2-r.y-r.h/2)*sy:panY)+'px'});
    Object.assign(media.style,{width:(s.rotate%180?fh:fw)+'px',height:(s.rotate%180?fw:fh)+'px',
      transform:'translate(-50%,-50%) rotate('+s.rotate+'deg) scaleX('+(s.flip?-1:1)+')'});
    ui.media.style.clipPath=preview?'inset('+[r.y*sy,(width()-r.x-r.w)*sx,(height()-r.y-r.h)*sy,r.x*sx].map(n=>n+'px').join(' ')+')':'';
    ui.box.hidden=preview;
    Object.assign(ui.box.style,{left:r.x*sx+'px',top:r.y*sy+'px',width:r.w*sx+'px',height:r.h*sy+'px'});
    ui.zoom.textContent=Math.round(scale*100)+'%';
    ui.badge.textContent=r.w+' × '+r.h;
  }
  for (const dir of ['nw','n','ne','e','se','s','sw','w']) {
    const handle=document.createElement('i');
    handle.dataset.dir=dir;
    Object.assign(handle.style,{left:dir.includes('w')?'0':dir.includes('e')?'100%':'50%',
      top:dir.includes('n')?'0':dir.includes('s')?'100%':'50%',cursor:dir+'-resize'});
    ui.box.append(handle);
  }
  let drag;
  ui.view.onpointerdown=e=>{
    if (preview || drag || e.button>1) return;
    const bounds=ui.frame.getBoundingClientRect();
    const x=Math.round((e.clientX-bounds.left)/scale), y=Math.round((e.clientY-bounds.top)/scale);
    const pan=space || e.button===1 || x<0 || x>width() || y<0 || y>height();
    const draw=!pan && !ui.box.contains(e.target);
    drag={x:e.clientX,y:e.clientY,pan,panX,panY,dir:e.target.dataset.dir,draw,
      r:draw?{x,y,w:0,h:0}:{...s.rect}};
    ui.view.setPointerCapture(e.pointerId);
  };
  ui.view.onpointermove=e=>{
    if (!drag || !ui.view.hasPointerCapture(e.pointerId)) return;
    const d=drag, r=d.r;
    const dx=Math.round((e.clientX-d.x)/scale), dy=Math.round((e.clientY-d.y)/scale);
    if (d.pan) {
      panX=d.panX+e.clientX-d.x; panY=d.panY+e.clientY-d.y; layout(); return;
    }
    if (!d.moved) { checkpoint(); d.moved=true; ui.box.classList.add('moving'); }
    if (d.draw) {
      const maxW=dx<0?r.x:width()-r.x, maxH=dy<0?r.y:height()-r.y;
      if (maxW<min || maxH<min || (s.ratio && (maxW<min*s.ratio || maxH<min/s.ratio))) return;
      resize(r,(dy<0?'n':'s')+(dx<0?'w':'e'),dx,dy);
    } else if (d.dir) resize(r,d.dir,dx,dy);
    else s.rect={...r,x:clamp(r.x+dx,0,width()-r.w),y:clamp(r.y+dy,0,height()-r.h)};
    render();
  };
  ui.view.onlostpointercapture=()=>{drag=null; ui.box.classList.remove('moving');};
  ui.view.onblur=()=>{space=false;};
  function magnify(n) { zoom=clamp(n,.1,Math.max(12,zoom/scale)); layout(); }
  ui.view.onwheel=e=>{ e.preventDefault(); if (!preview) magnify(zoom*(e.deltaY>0?.85:1.18)); };
  ui.more.onclick=()=>magnify(zoom*1.25);
  ui.less.onclick=()=>magnify(zoom/1.25);
  ui.zoom.onclick=()=>magnify(zoom/scale);
  ui.fit.onclick=()=>{fit(); layout();};
  ui.grid.onclick=()=>ui.grid.setAttribute('aria-pressed',String(!ui.box.classList.toggle('no-grid')));
  ui.preview.onclick=()=>{
    preview=!preview;
    ui.preview.setAttribute('aria-pressed',String(preview));
    for (const b of [ui.grid,ui.fit,ui.zoom,ui.more,ui.less]) b.disabled=preview;
    layout();
  };
  const panels=[...dialog.querySelectorAll('[data-panel]')];
  for (const b of panels) b.onclick=()=>{
    for (const tab of panels) tab.setAttribute('aria-pressed',String(tab===b));
    for (const g of dialog.querySelectorAll('[data-group]')) g.classList.toggle('current',g.dataset.group===b.dataset.panel);
    b.parentElement.parentElement.scrollTop=0;
  };
  panels[0].click();
  function render() {
    const r=s.rect;
    for (const b of ui.ratios.children) b.setAttribute('aria-pressed',String(b.dataset[prefix+'Aspect']===s.label));
    ui.custom.hidden=s.label!=='Custom';
    custom.forEach((el,i)=>el.value=s.custom[i]);
    ui.width.value=s.ow; ui.height.value=s.oh;
    ui.lock.setAttribute('aria-pressed',String(s.lock));
    ui.lock.textContent=s.lock?'🔗':'↕';
    ui.resolution.value=[...ui.resolution.options].find(o=>s.lock && parseInt(o.value)===Math.min(s.ow,s.oh))?.value||'';
    for (const [key,input] of Object.entries(exact)) input.value=r[key];
    const duration=s.end-s.start;
    const invalid=video && (!(duration>0)||duration>600) ? 'Keep a range longer than zero and up to 600 seconds.'
      : video && (s.ow*s.oh>4096**2 || Math.max(s.ow,s.oh)>8192) ? 'Use up to 16 megapixels and 8192 px per side.'
      : !video && s.ow*s.oh>100000000 ? 'Use up to 100 megapixels.' : '';
    ui.result.textContent=s.ow+' × '+s.oh+(video?' · '+duration.toFixed(3)+' s · MP4':' · PNG');
    ui.note.textContent=invalid || [s.ow>align(r.w)||s.oh>align(r.h)?'Enlarging may soften details.':
      video && !s.axis && (s.ow!==r.w||s.oh!==r.h)?'Rounded to even pixels for MP4.':'',
      !s.lock && Math.abs(s.ow*r.h/r.w-s.oh)>1?'Unlocked size will stretch the crop.':'',...(info?.warnings||[])].filter(Boolean).join(' ');
    ui.save.disabled=ui.options.disabled=!!invalid||saving;
    ui.undo.disabled=!undo.length; ui.redo.disabled=!redo.length;
    timeline?.render();
    layout();
  }
  ui.expand.onclick=()=>ui.expand.setAttribute('aria-pressed',String(dialog.classList.toggle('expanded')));
  ui.reset.onclick=()=>change(()=>{
    s=structuredClone(initial);
    if (preview) ui.preview.click();
    timeline?.reset(); fit();
  });
  const showMenu=open=>{
    ui.actions.hidden=!open;
    ui.options.setAttribute('aria-expanded',String(open));
    if (open) ui.actions.firstElementChild?.focus();
  };
  ui.options.onclick=()=>showMenu(ui.actions.hidden);
  dialog.onpointerdown=e=>{if (!e.target.closest('.me-split')) showMenu(false);};
  dialog.oncancel=e=>{
    if (saving || !ui.actions.hidden) { e.preventDefault(); showMenu(false); ui.options.focus(); }
  };
  const actions=video ? [['edit','Edit'],['extend','Extend'],['outpaint','Outpaint'],['upscale','Upscale'],['interpolate','Interpolate']]
    : [['edit','AI Edit','image','ai_edit'],['animate','Animate','video','start_frame'],['upscale','Upscale']];
  for (const [key,name,mode,cap] of actions) {
    const required=video?cutTasks[key]?.[2]:cap;
    if (required && !modelsForMode(mode||'video').some(m=>m.capabilities[required])) continue;
    const b=document.createElement('button');
    b.textContent='Save & '+name;
    b.onclick=()=>save(key);
    ui.actions.append(b);
  }
  ui.save.onclick=()=>save('');
  async function save(next) {
    if (!s || saving || ui.save.disabled) return;
    showMenu(false);
    saving=true;
    dialog.inert=true;
    ui.note.textContent='Saving copy…';
    const spec={path:item.path,revision:item.revision,...sourceCrop(s,W,H),
      output_width:s.ow,output_height:s.oh,rotate:s.rotate,flip:s.flip};
    if (video) Object.assign(spec,{start:s.start,end:s.end,audio:s.audio});
    try {
      const result=await api(video?'api/video/cut':'api/gallery/crop',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(spec)});
      dialog.close();
      if ($('lightbox').open) $('lightbox').close();
      if (video) {
        const job=result.jobs[0];
        recordLocalJobRecovery(result.jobs, { kind: 'cut', payload: spec, item: { path: item.path, revision: item.revision, name: item.name, kind: item.kind } });
        if (next) cutDestinations.set(job.id,next);
        upsertJob(job);
        const known=state.jobs.find(j=>j.id===job.id);
        if (known && !isActiveJob(known)) await continueCut(known);
        toast('Saving video copy. Check Queue for progress.');
      } else await finishImageCrop(item,result,next);
    } catch (err) {
      if (dialog.open) ui.note.textContent=err.message;
      else toast(err.message,'error');
    } finally { saving=false; dialog.inert=false; }
  }
  let panned=false;
  dialog.onkeydown=e=>{
    e.stopPropagation();
    if (!s || e.target.closest('input,select,textarea')) return;
    const k=e.key.toLowerCase();
    if ((e.ctrlKey||e.metaKey) && ['z','y'].includes(k)) {
      e.preventDefault(); (k==='y'||e.shiftKey?ui.redo:ui.undo).click();
    } else if (e.code==='Space' && !e.target.closest('button,summary')) {
      e.preventDefault();
      if (!e.repeat) {space=true; panned=false;}
    } else if (e.target===ui.view && (!video || e.altKey) && k.startsWith('arrow') && !preview) {
      e.preventDefault();
      change(()=>{
        const r=s.rect, n=e.shiftKey?10:1;
        r.x=clamp(r.x+n*((k==='arrowright')-(k==='arrowleft')),0,width()-r.w);
        r.y=clamp(r.y+n*((k==='arrowdown')-(k==='arrowup')),0,height()-r.h);
      });
    } else timeline?.key(e);
  };
  dialog.onkeyup=e=>{
    if (e.code==='Space' && space) {
      space=false;
      if (!panned && video) $('cut-play').click();
    }
  };
  ui.view.addEventListener('pointermove',()=>{if (drag && space) panned=true;});
  const observer=new ResizeObserver(layout);
  observer.observe(ui.view);
  ui.close.onclick=ui.cancel.onclick=()=>dialog.close();
  dialog.onclose=()=>{
    controller.abort(); observer.disconnect();
    dialog.classList.remove('expanded');
    if (video) {media.pause(); media.removeAttribute('src'); media.load();}
    dialog.replaceChildren();
  };
  media.onerror=()=>{if (!signal.aborted) ui.note.textContent='Cannot load this preview. Check the source file and browser format support.';};
  media[video?'onloadedmetadata':'onload']=()=>{
    if (signal.aborted) return;
    [W,H]=video?info.display_size:[media.naturalWidth,media.naturalHeight];
    if (Math.min(W,H)<min || (video&&!Number.isFinite(media.duration))) {
      ui.note.textContent='Source is too small or has no readable duration.'; return;
    }
    const duration=video?+media.duration.toFixed(3):0;
    initial={rect:{x:0,y:0,w:W,h:H},rotate:0,flip:false,label:'Free',ratio:0,custom:['3','2'],
      axis:null,lock:true,ow:align(W),oh:align(H),start:0,end:duration,audio:!!info?.audio.length};
    s=structuredClone(initial);
    if (recipe) {
      let {x,y,width:w,height:h,rotate=0,flip=false,output_width:ow,output_height:oh,start,end,audio}=recipe;
      let rect={x:flip?W-x-w:x,y,w,h};
      for (let a=0;a<rotate;a+=90) rect=turnCrop(rect,a%180?W:H);
      Object.assign(s,{rect,rotate,flip,ow,oh,start:start??0,end:end??duration,audio:s.audio&&audio!==false,axis:'ow',
        lock:Math.abs(ow*rect.h/rect.w-oh)<=1});
    }
    const [rate,base]=(info?.video.avg_frame_rate||'').split('/').map(Number);
    const fps=base && rate ? ' · '+Number((rate/base).toFixed(2))+' fps' : '';
    ui.source.textContent=(item.name||item.path)+' · '+W+' × '+H+fps+(video?' · '+duration+' s · MP4 re-encode':'');
    if (video) timeline=setupTrim(media,info,item,url,signal,()=>s,change,checkpoint,render);
    dialog.querySelector('.me-main').inert=false;
    ui.view.focus({preventScroll:true});
    render();
  };
  ui.reset.disabled=ui.options.disabled=ui.undo.disabled=ui.redo.disabled=true;
  media.addEventListener(video?'loadedmetadata':'load',()=>{ui.reset.disabled=!s;});
  document.querySelectorAll('#preview video,#lightbox-media video').forEach(el=>el.pause());
  dialog.showModal();
  media.src=url;
}

async function finishImageCrop(item,cropped,next) {
  await refreshGallery(cropped.name);
  if (next==='edit') return openEditor(cropped,'AI Edit');
  if (next==='upscale') return openUpscaleDialog(cropped);
  if (next==='animate') {
    await sendImageToTask(cropped,'video','Animate an image','image_start');
    return toast('Cropped image set as Start Frame.');
  }
  if ($('follow').checked) {
    compareItem=state.gallery.find(i=>i.path===item.path)||item;
    browseOutput(state.gallery.find(i=>i.path===cropped.path)||cropped);
    $('preview').classList.add('wiping');
    $('divider').value='50';
    updateView();
  }
  toast('Saved cropped image.');
}

const soundPresets = {
  'Rain ambience':'Steady rainfall on nearby surfaces, soft wind and distant thunder. Natural outdoor ambience.',
  'Footsteps':'Footsteps in sync with each visible step, subtle fabric movement and quiet surroundings.',
  'City street':'Passing traffic, distant voices and crosswalk sounds, matching the movement on screen.',
  'Epic soundtrack':'Cinematic orchestral score with rising strings and deep percussion following the action, no vocals.',
};
for (const [name, prompt] of Object.entries(soundPresets)) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'small-btn';
  button.textContent = name;
  button.onclick = () => {
    $('prompt-input').value = prompt;
    $('prompt-input').dispatchEvent(new Event('input', {bubbles:true}));
    $('prompt-input').focus();
    saveDraft();
  };
  $('sound-presets').append(button);
}

function renderSoundtrack(clip) {
  const canMix = !!clip?.has_audio;
  const mode = $('sound-mode');
  mode.disabled = !canMix;
  mode.value = canMix ? clip.soundMode || 'mix' : 'replace';
  $('sound-level').classList.toggle('hidden', mode.value !== 'mix');
  $('sound-volume').value = clip?.soundVolume ?? 35;
  $('sound-percent').textContent = $('sound-volume').value + '%';
  $('sound-info').textContent = !clip?.path ? 'Duration follows the video. Pick a starting prompt or describe your own sound.'
    : !canMix ? 'No original audio track. Generate a new one.'
    : mode.value === 'mix' ? 'Mix with the first audio track. Audio-only saves the generated track by itself.'
    : 'Replace the soundtrack in a new copy. The original is unchanged.';
}
$('sound-mode').onchange = $('sound-volume').oninput = () => {
  const clip = state.attachments.video_source;
  if (!clip) return;
  clip.soundMode = $('sound-mode').value;
  clip.soundVolume = Number($('sound-volume').value);
  renderSoundtrack(clip);
  saveDraft();
};

const soundReview = $('sound-review');
function reviewSoundtrack(job) {
  if (!job?.soundtrack_ready) return;
  soundReview.dataset.job = job.id;
  $('sound-summary').textContent = job.model_name + ' · ' + (job.soundtrack_mode === 'mix'
    ? 'Mix · generated volume ' + job.soundtrack_volume + '%' : 'Replace audio');
  $('sound-message').textContent = 'Save one version or return to this preview from Queue before restarting WanGP.';
  for (const kind of ['video','audio']) $('sound-' + kind).src = 'api/soundtracks/' + job.id + '/' + kind;
  soundReview.showModal();
}
$('sound-last').onclick = () => reviewSoundtrack(state.jobs.find(j => j.soundtrack_ready));
$('sound-video').onplay = () => $('sound-audio').pause();
$('sound-audio').onplay = () => $('sound-video').pause();
function releaseSoundPreview() {
  for (const media of [$('sound-video'), $('sound-audio')]) {
    media.pause();
    media.removeAttribute('src');
    media.load();
  }
}
soundReview.addEventListener('close', releaseSoundPreview);
$('sound-actions').onclick = async event => {
  const action = event.target.dataset.soundSave;
  if (!action) return;
  const id = soundReview.dataset.job;
  if (action === 'discard' && !await studioConfirm('Discard soundtrack preview?', 'The original video stays unchanged.', 'Discard', true)) return;
  const buttons = soundReview.querySelectorAll('button');
  buttons.forEach(b => b.disabled = true);
  releaseSoundPreview();
  try {
    const result = await api('api/soundtracks/' + id + '/' + action, {method:'POST'});
    soundReview.close();
    upsertJob(result.job);
    if (action !== 'discard') await openJobResult(result.job);
    toast(action === 'discard' ? 'Preview discarded' : 'Saved to History');
  } catch (err) {
    $('sound-message').textContent = err.message;
    for (const kind of ['video','audio']) $('sound-' + kind).src = 'api/soundtracks/' + id + '/' + kind;
  } finally {
    buttons.forEach(b => b.disabled = false);
  }
};

async function sendVideoToTask(item, taskName, slot, clearOthers = true) {
  if (!item || item.kind !== 'video') return;
  const mode = taskName === soundtrackTask ? 'audio' : 'video';
  const capKey = slotCapKey(slot, [taskName]);
  if (!modelsForMode(mode).some(m => m.capabilities[capKey])) {
    if (mode === 'audio') return toast('Restart WanGP to load the soundtrack processors.', 'error');
    return toast(`No video model supports "${taskName}".`, 'error');
  }
  setFocus(false);
  showComposer(true);
  await setMode(mode, taskName);
  if (task?.[0] !== taskName) return;
  resetComposerForSource(taskName, slot, item.path, clearOthers);
  const file = { path: item.path, name: item.name, revision:item.revision, has_audio:item.has_audio };
  if (item.dimensions) file.dimensions = item.dimensions;
  if (item.duration_s != null) file.duration_s = item.duration_s;
  setAttachment(state.attachments, slot, file);
  renderTaskControls();
  inputsChanged();
  if ($('lightbox').open) $('lightbox').close();
  $('prompt-input').focus();
}

async function openExport(item, recipe) {
  const dialog = $('video-export'), select = $('export-preset'), note = $('export-note');
  const run = $('export-run'), quality = $('export-quality');
  const send = (route, settings={}) => api('api/video/' + route, {method:'POST',
    headers:{'Content-Type':'application/json'}, body:JSON.stringify({path:item.path,revision:item.revision,...settings})});
  $('export-form').reset();
  $('export-advanced').open = false;
  $('export-advanced').hidden = true;
  $('export-original').href = 'api/file?download=true&path=' + encodeURIComponent(item.path);
  select.replaceChildren();
  run.disabled = true;
  note.textContent = 'Checking encoders…';
  dialog.showModal();
  const messages = {
    compatible:'H.264 with AAC audio where present. Re-encoded for sharing.',
    quality:'Higher quality, usually a larger file. Re-encoded with H.264.',
    small:'More compression. Some detail may be lost. File size depends on the source.',
    gif:'First 15 seconds, up to 640 pixels wide, 12 fps, no sound. Colors are limited.',
    silent:'Removes all audio. Re-encodes the video as H.264.',
    audio:'Extracts the first audio track as uncompressed WAV. No video.'
  };
  try {
    const {choices,warnings} = await send('export-options');
    if (!dialog.open) return;
    select.replaceChildren(...Object.entries(choices).map(([id,title]) => new Option(title,id)));
    if (recipe) select.value = recipe.preset;
    select.onchange = () => {
      quality.value = '';
      quality.disabled = !select.value || ['gif','audio'].includes(select.value);
      $('export-advanced').hidden = quality.disabled;
      note.textContent = [messages[select.value] || 'No supported preset selected.',...warnings].join(' ');
      run.disabled = !select.value;
    };
    select.onchange();
    quality.value = recipe?.quality ?? '';
    $('export-form').onsubmit = async e => {
      e.preventDefault();
      run.disabled = true;
      try {
        const expSettings = { preset:select.value, quality:quality.disabled ? null : Number(quality.value)||null };
        const result = await send('export', expSettings);
        recordLocalJobRecovery(result.jobs, { kind: 'export', payload: { path: item.path, revision: item.revision, ...expSettings }, item: { path: item.path, revision: item.revision, name: item.name, kind: item.kind } });
        for (const job of result.jobs) upsertJob(job);
        dialog.close();
        if ($('lightbox').open) $('lightbox').close();
        toast('Export queued. The new copy will appear in History.');
      } catch (err) { note.textContent = err.message; run.disabled = false; }
    };
  } catch (err) { note.textContent = err.message; }
}

const cutDestinations = new Map();
const cutTasks = {extend:['Extend a video','video_source','source_video'], edit:['Edit a video','video_guide','video_edit'], outpaint:['Outpaint a video','video_guide','video_outpaint']};

async function continueCut(job) {
  const next = cutDestinations.get(job.id);
  if (!next || isActiveJob(job)) return;
  cutDestinations.delete(job.id);
  if (job.status !== 'done') return;
  const name = job.outputs?.[0]?.split(/[\\/]/).pop();
  if (!name) return;
  const {items} = await api('api/gallery?limit=1&q=' + encodeURIComponent(name));
  const item = items.find(i => i.name === name);
  if (!item) return toast('Open the saved video in History to continue.', 'error');
  const proceed = () => {
    if (cutTasks[next]) return sendVideoToTask(item, ...cutTasks[next].slice(0,2));
    return openUpscaleDialog(item, null, next);
  };
  if (document.querySelector('dialog[open]') || !$('follow').checked)
    toast('Copy ready.', 'info', [{label:'Continue',onClick:proceed}]);
  else await proceed();
}

function setupTrim(v,info,item,url,signal,stateNow,change,checkpoint,render) {
  const field=k=>$('cut-'+k);
  const track=field('track'), scroll=field('scroll'), loop=field('loop'), audio=field('audio');
  const duration=+v.duration.toFixed(3);
  const time=t=>+Math.min(duration,Math.max(0,t)).toFixed(3);
  const percent=t=>100*t/duration+'%';
  let times=[], zoom=1, animation, drag;
  const [num,den]=(info.video.avg_frame_rate||'').split('/').map(Number);
  const fps=num/den || 24;
  api('api/gallery/frame-times',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({path:item.path,revision:item.revision})})
    .then(result=>{times=result.times||[];}).catch(()=>{}); // Average-rate stepping remains available.
  function slider(el,n,min,max) {
    el.style.left=percent(n);
    el.setAttribute('aria-valuenow',n);
    el.setAttribute('aria-valuemin',min);
    el.setAttribute('aria-valuemax',max);
    el.setAttribute('aria-valuetext',n.toFixed(3)+' seconds');
  }
  function read() {
    if (signal.aborted) return;
    const t=time(v.currentTime);
    field('time').textContent=t.toFixed(3)+' s';
    slider(field('playhead'),t,0,duration);
  }
  function tick() {
    if (signal.aborted || v.paused) return;
    const {start,end}=stateNow();
    if (v.currentTime>=end) {
      if (loop.checked && end>start) v.currentTime=start;
      else { v.pause(); v.currentTime=end; return; }
    }
    read();
    animation=requestAnimationFrame(tick);
  }
  v.ontimeupdate=read;
  v.onplay=()=>{field('play').textContent='Pause'; tick();};
  v.onpause=()=>{cancelAnimationFrame(animation); if (!signal.aborted) field('play').textContent='Play';};
  v.onended=()=>{if (!signal.aborted && loop.checked) field('play').click();};
  field('play').onclick=()=>{
    if (!v.paused) return v.pause();
    const {start,end}=stateNow();
    if (v.currentTime<start || v.currentTime>=end-.001) v.currentTime=start;
    v.play().catch(err=>{if (!signal.aborted) field('note').textContent=err.message;});
  };
  function seek(n) { v.pause(); v.currentTime=time(n); read(); }
  function step(n,at=v.currentTime) {
    if (!times.length) return time(at+n/fps);
    const i=at>=duration ? times.length : times.findLastIndex(t=>t<=at+.00051);
    const index=Math.max(0,Math.min(times.length,i+n));
    return index===times.length ? duration : time(times[index]+Math.min(.001,((times[index+1]??duration)-times[index])/2));
  }
  field('prev-frame').onclick=()=>seek(step(-1));
  field('next-frame').onclick=()=>seek(step(1));
  field('clear').onclick=()=>change(()=>{Object.assign(stateNow(),{start:0,end:duration}); seek(0);});
  audio.disabled=!info.audio.length;
  audio.onchange=()=>change(()=>stateNow().audio=audio.checked);
  function trim(key,n) {
    const s=stateNow();
    s[key]=time(key==='start'?Math.min(n,s.end):Math.max(n,s.start));
    seek(s[key]);
  }
  for (const key of ['start','end']) {
    const input=field(key);
    input.max=duration;
    input.onchange=()=>{
      const raw = Number(input.value);
      if (!Number.isFinite(raw)) { render(); return; }
      change(()=>trim(key, raw));
    };
    field(key==='start'?'in':'out').onclick=()=>change(()=>trim(key,v.currentTime));
  }
  const at=e=>{
    const bounds=track.getBoundingClientRect();
    return time((e.clientX-bounds.left)*duration/bounds.width);
  };
  track.onpointerdown=e=>{
    if (drag) return;
    const key=e.target===field('kept') && e.clientY-track.getBoundingClientRect().top>10
      ? 'seek' : e.target.id.split('-').pop();
    const {start,end}=stateNow();
    drag={key,x:at(e),start,end};
    track.setPointerCapture(e.pointerId);
    if (key==='start'||key==='end'||key==='kept') { v.pause(); checkpoint(); }
    else seek(drag.x);
  };
  track.onpointermove=e=>{
    if (!drag || !track.hasPointerCapture(e.pointerId)) return;
    const t=at(e),{key,x,start,end}=drag;
    if (key==='kept') {
      const delta=Math.min(duration-end,Math.max(-start,t-x));
      Object.assign(stateNow(),{start:time(start+delta),end:time(end+delta)});
      seek(start+delta);
    } else if (key==='start'||key==='end') trim(key,t);
    else return seek(t);
    render();
  };
  track.onlostpointercapture=()=>{drag=null;};
  function setZoom(n) {
    zoom=n;
    track.style.width='calc('+zoom*100+'% - 28px)';
    field('zoom').textContent=zoom+'×';
    scroll.scrollLeft=track.clientWidth*v.currentTime/duration-scroll.clientWidth/2;
  }
  field('zoom').onclick=()=>setZoom(zoom===8?1:zoom*2);
  seek(stateNow().start);
  drawTrimStrip(field('strip'),url,duration,info,signal);
  return {
    reset(){setZoom(1); loop.checked=false; seek(0);},
    key(e) {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const k=e.key.toLowerCase();
      if (k==='i'||k==='o') field(k==='i'?'in':'out').click();
      if (!['arrowleft','arrowright','home','end'].includes(k)) return;
      if (!e.target.closest?.('.me-view, #cut-track, [data-el="timeline"]')) return;
      e.preventDefault();
      const delta=(k==='arrowleft'?-1:1)*(e.shiftKey?10:1);
      const target=t=>k==='home'?0:k==='end'?duration:step(delta,t);
      const key=e.target.id.split('-').pop();
      if (key==='start'||key==='end') change(()=>trim(key,target(stateNow()[key])));
      else seek(target(v.currentTime));
    },
    render() {
      const s=stateNow();
      v.muted=!s.audio;
      audio.checked=s.audio;
      field('play').disabled=s.end<=s.start;
      for (const key of ['start','end']) {
        field(key).value=s[key].toFixed(3);
        slider(field('handle-'+key),s[key],key==='start'?0:s.start,key==='end'?duration:s.end);
      }
      field('kept').style.left=percent(s.start);
      field('kept').style.width=percent(s.end-s.start);
      field('length').textContent=(s.end-s.start).toFixed(3)+' s';
      read();
    },
  };
}

// Use a separate muted decoder so seeking thumbnails never changes the user's playhead.
function drawTrimStrip(canvas,url,duration,info,signal) {
  const ctx=canvas.getContext('2d'), thumb=document.createElement('video');
  thumb.muted=true;
  let i=0;
  function release() {
    thumb.onseeked=thumb.onloadedmetadata=thumb.onerror=null;
    thumb.removeAttribute('src'); thumb.load();
  }
  signal.addEventListener('abort',release,{once:true});
  const sample=()=>{thumb.currentTime=duration*(i+.5)/12;};
  thumb.onloadedmetadata=sample;
  thumb.onerror=release;
  thumb.onseeked=()=>{
    const w=thumb.videoWidth,h=thumb.videoHeight,scale=Math.min(w/80,h/64);
    ctx.drawImage(thumb,(w-80*scale)/2,(h-64*scale)/2,80*scale,64*scale,i*80,0,80,64);
    if (++i<12) return sample();
    release();
    // Browser decoding is optional. Bound both compressed and decoded audio memory.
    if (info.audio.length && info.size>0 && info.size<=24*1024**2 && duration<=120)
      waveform().catch(()=>{}); // Unsupported containers still have a usable filmstrip.
  };
  thumb.src=url;
  async function waveform() {
    const buffer=await (await fetch(url,{signal})).arrayBuffer();
    const audio=await new OfflineAudioContext(1,1,12000).decodeAudioData(buffer);
    if (signal.aborted) return;
    const samples=audio.getChannelData(0);
    ctx.fillStyle='#0009'; ctx.fillRect(0,38,960,26);
    ctx.fillStyle='#9af6ff';
    for (let x=0;x<960;x++) {
      let peak=0;
      for (let j=Math.floor(x*samples.length/960);j<(x+1)*samples.length/960;j++)
        peak=Math.max(peak,Math.abs(samples[j]));
      ctx.fillRect(x,51-peak*12,1,Math.max(1,peak*24));
    }
  }
}

async function chooseFrame(item, lightbox = false) {
  const dialog = $('frame-picker'), video = $('frame-video'), use = $('frame-use');
  const status = $('frame-status'), destination = $('frame-destination');
  const player = lightbox ? $('lightbox-media').querySelector('video')
    : previewItem?.path === item.path ? [...$('preview').querySelectorAll('video')].at(-1) : null;
  const start = player?.currentTime || 0;
  document.querySelectorAll('#preview video, #lightbox-media video, #preview audio').forEach(el => el.pause());
  const url = 'api/file?path=' + encodeURIComponent(item.path) + '&revision=' + item.revision;
  const request = (action, timestamp) => api('api/gallery/' + action, {
    method:'POST', headers:{'Content-Type':'application/json'},
    body:JSON.stringify({path:item.path, revision:item.revision, timestamp}),
  });
  const thumb = document.createElement('video');
  const strip = $('frame-strip');
  strip.replaceChildren();
  status.textContent = 'Reading frame timestamps…';
  $('frame-time').textContent = '';
  use.disabled = true;
  destination.value = 'save-frame';
  for (const option of destination.options) {
    const supports = key => modelsForMode('video').some(m => m.capabilities[key]);
    option.disabled = option.value === 'edit' ? !modelsForMode('image').some(m => m.capabilities.ai_edit)
      : option.value === 'animate' ? !supports('start_frame')
      : option.value.startsWith('image_') && !modelsForMode('video').some(m => m.capabilities.start_frame && m.capabilities.end_frame);
  }
  video.ontimeupdate = null;
  video.src = url;
  $('frame-loop').onchange = () => { video.loop = $('frame-loop').checked; };
  $('frame-rate').onchange = () => { video.playbackRate = Number($('frame-rate').value); };
  let active = true;
  dialog.onclose = () => {
    active = false;
    if (player?.isConnected && video.readyState) player.currentTime = video.currentTime;
    for (const el of [video, thumb]) { el.pause(); el.removeAttribute('src'); el.load(); }
  };
  const buttons = ['first','prev','next','last'].map(id => $('frame-' + id));
  buttons.forEach(b => b.disabled = true);
  dialog.onkeydown = null;
  dialog.showModal();
  try {
    const [{times}] = await Promise.all([request('frame-times'), new Promise((resolve, reject) => {
      video.onloadedmetadata = resolve;
      video.onerror = () => reject(Error('This video cannot play in your browser.'));
    })]);
    if (!active) return;
    const index = () => Math.max(0, times.findLastIndex(t => t <= video.currentTime + 0.000001));
    const read = () => { $('frame-time').textContent = `${index()+1}/${times.length} · ${times[index()].toFixed(3)} s`; };
    // Seek inside the presentation interval. Browsers round exact boundaries down.
    const inside = i => times[i] + Math.min(0.001, Math.max(0, (times[i+1] ?? video.duration) - times[i]) / 2);
    function seek(i) {
      video.pause();
      video.currentTime = inside(Math.min(times.length - 1, Math.max(i, 0)));
      read();
    }
    video.ontimeupdate = read;
    video.currentTime = start;
    $('frame-rate').onchange();
    $('frame-loop').onchange();
    read();
    buttons.forEach((b,i) => {
      b.disabled = false;
      b.onclick = () => seek([0,index()-1,index()+1,times.length-1][i]);
    });
    dialog.onkeydown = e => {
      if (!['ArrowLeft','ArrowRight'].includes(e.key) || e.target.closest('select,input')) return;
      e.preventDefault();
      seek(index() + (e.key === 'ArrowLeft' ? -1 : 1));
    };
    status.textContent = '';
    use.disabled = false;
    use.onclick = async () => {
      video.pause();
      use.disabled = true;
      const intent = destination.value;
      try {
        const frame = await request(intent === 'save-frame' ? intent : 'frame', times[index()]);
        if (!active) return;
        dialog.close();
        if (intent === 'download') {
          const link = document.createElement('a');
          link.href = 'api/file?download=true&path=' + encodeURIComponent(frame.path);
          link.download = frame.name;
          link.click();
        } else if (intent === 'save-frame') {
          if ($('lightbox').open) $('lightbox').close();
          await refreshGallery(frame.name);
          toast('Frame saved to History.');
        } else if (intent === 'edit') await openEditor(frame, 'AI Edit');
        else if (intent === 'animate') await sendImageToTask(frame,'video','Animate an image','image_start',false,true);
        else await sendImageToTask(frame,'video','First and last frame',intent);
      } catch (err) {
        if (dialog.open) status.textContent = err.message;
        else toast(err.message,'error');
      } finally { if (active) use.disabled = false; }
    };
    const picks = Array.from({length:Math.min(8, times.length)}, (_,i) =>
      Math.round(i * (times.length-1) / Math.max(1, Math.min(7,times.length-1))));
    thumb.muted = true;
    thumb.onloadedmetadata = () => { thumb.currentTime = inside(picks[0]); };
    thumb.onseeked = () => {
      if (!active || !picks.length) return;
      const i = picks.shift();
      const button = document.createElement('button'), canvas = document.createElement('canvas');
      canvas.width = 128;
      canvas.height = 72;
      const scale = Math.min(128/thumb.videoWidth,72/thumb.videoHeight);
      const w = scale*thumb.videoWidth, h = scale*thumb.videoHeight;
      canvas.getContext('2d').drawImage(thumb,(128-w)/2,(72-h)/2,w,h);
      button.className = 'small-btn';
      button.setAttribute('aria-label', 'Frame ' + (i+1));
      button.onclick = () => seek(i);
      button.append(canvas);
      strip.append(button);
      if (picks.length) thumb.currentTime = inside(picks[0]);
    };
    thumb.src = url;
  } catch (err) { if (active) status.textContent = err.message; }
}

async function grabVideoFrame(item, fromLightbox, mode = 'animate') {
  if (!item || item.kind !== 'video') return;
  try {
    if (mode === 'ai-edit') {
      if (!modelsForMode('image').some(m => m.capabilities.ai_edit)) {
        throw Error('No image model supports AI Edit.');
      }
    } else if (!modelsForMode('video').some(m => m.capabilities.start_frame)) {
      throw Error('No video model accepts a start frame.');
    }
    const videoEl = fromLightbox
      ? $('lightbox-media').querySelector('video')
      : [...$('preview').querySelectorAll('video')].at(-1);
    const timestamp = videoEl && Number.isFinite(videoEl.currentTime) ? videoEl.currentTime : 0;
    const frame = await api('api/gallery/frame', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: item.path, revision: item.revision, timestamp }),
    });
    if (mode === 'ai-edit') {
      await openEditor(frame, 'AI Edit');
      toast(`Grabbed frame (${timestamp.toFixed(1)}s) for AI Edit.`);
    } else {
      await sendImageToTask(frame, 'video', 'Animate an image', 'image_start', false, true);
      toast(`Grabbed frame (${timestamp.toFixed(1)}s) as Start Frame.`);
    }
  } catch (err) {
    toast(err.message, 'error');
  }
}

async function saveCurrentFrame(item, fromLightbox) {
  if (!item || item.kind !== 'video') return;
  try {
    const videoEl = fromLightbox
      ? $('lightbox-media').querySelector('video')
      : [...$('preview').querySelectorAll('video')].at(-1);
    const timestamp = videoEl && Number.isFinite(videoEl.currentTime) ? videoEl.currentTime : 0;
    await api('api/gallery/frame', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: item.path, revision: item.revision, timestamp }),
    });
    await refreshGallery();
    toast(`Saved frame (${timestamp.toFixed(1)}s) as PNG in History.`);
  } catch (err) {
    toast(err.message, 'error');
  }
}

async function useLastFrame(item, mode = 'animate') {
  if (!item || item.kind !== 'video') return;
  try {
    if (mode === 'ai-edit') {
      if (!modelsForMode('image').some(m => m.capabilities.ai_edit))
        throw Error('No image model supports AI Edit.');
    } else if (!modelsForMode('video').some(m => m.capabilities.start_frame)) {
      throw Error('No video model accepts a start frame.');
    }
    const frame = await api('api/gallery/last-frame', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ path: item.path, revision: item.revision }),
    });
    if (mode === 'ai-edit') {
      await openEditor(frame, 'AI Edit');
      toast('Extracted last frame for AI Edit.');
    } else {
      await sendImageToTask(frame, 'video', 'Animate an image', 'image_start', false, true);
      toast('Extracted last frame as Start Frame.');
    }
  } catch (err) {
    toast(err.message, 'error');
  }
}

async function continueFromHere(item, fromLightbox, atEnd) {
  if (!item || item.kind !== 'video') return;
  try {
    if (!modelsForMode('video').some(m => m.capabilities.source_video))
      throw Error('No video model supports Extend.');
    if (atEnd) {
      await sendVideoToTask(item, 'Extend a video', 'video_source');
      return;
    }
    const videoEl = fromLightbox
      ? $('lightbox-media').querySelector('video')
      : [...$('preview').querySelectorAll('video')].at(-1);
    const end = videoEl && Number.isFinite(videoEl.currentTime) ? videoEl.currentTime : 0;
    if (end <= 0.05) throw Error('Move to the moment you want to continue from first.');
    const info = await api('api/video/details?' + new URLSearchParams({path:item.path, revision:item.revision}));
    const [W, H] = info.display_size;
    const even = n => Math.max(2, Math.round(n / 2) * 2);
    const spec = {path:item.path, revision:item.revision, start:0, end,
      x:0, y:0, width:W, height:H, output_width:even(W), output_height:even(H),
      rotate:0, flip:false, audio:Boolean(info.audio?.length)};
    const result = await api('api/video/cut', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(spec)});
    const job = result.jobs[0];
    recordLocalJobRecovery(result.jobs, { kind: 'cut', payload: spec, item: { path: item.path, revision: item.revision, name: item.name, kind: item.kind } });
    cutDestinations.set(job.id, 'extend');
    upsertJob(job);
    const known = state.jobs.find(j => j.id === job.id);
    if (known && !isActiveJob(known)) await continueCut(known);
    toast(`Cutting at ${end.toFixed(1)}s, then Extend opens with the trimmed video.`);
  } catch (err) {
    toast(err.message, 'error');
  }
}


// Curated guidance for known WanGP upscalers: what each is good for, speed,
// quality and generation. Unknown processors fall back to their catalog
// description and land in "Other" so new WanGP additions still appear.
const UPSCALER_GUIDE = [
  { match: /seedvr2 7b/i, group: 'quality', rank: 1, tags: 'high quality · slow', quality: 5, best: 'Best detail recovery for degraded/compressed images and video. The quality pick when time does not matter.' },
  { match: /seedvr2/i, group: 'recommended', rank: 1, tags: 'balanced · medium speed', quality: 4, best: 'Great all-rounder: restores detail and removes compression artifacts. Start here for most images.' },
  { match: /flashvsr.*two pass/i, group: 'quality', rank: 3, tags: 'high quality · slow', quality: 5, best: 'FlashVSR with a second pass to reduce banding. For final renders.' },
  { match: /flashvsr/i, group: 'recommended', rank: 2, tags: 'balanced · modest VRAM', quality: 4, best: 'Learned detail recovery optimized for modest VRAM. Reliable for video and images.' },
  { match: /relayvsr/i, group: 'fast', rank: 1, tags: 'very fast · new', quality: 4, best: 'Fast generative video upscaling, several times faster than FlashVSR Turbo. Best speed/quality for video.' },
  { match: /dlss 5|dlss.*neural/i, group: 'fast', rank: 2, tags: 'very fast · RTX · new', quality: 3, best: 'NVIDIA neural refine + upscale, near real-time on RTX. Windows + RTX GPU required.' },
  { match: /pid/i, group: 'quality', rank: 2, tags: 'x4 diffusion · slow', quality: 5, best: 'Dedicated x4 diffusion upsampler, strong detail recovery. Slow, high quality.' },
  { match: /chain-of-zoom/i, group: 'quality', rank: 4, tags: 'x2–x16 · slowest', quality: 4, best: 'Extreme zoom up to x16 with tiled diffusion. Slowest option; may invent detail at high magnification.' },
  { match: /ltx/i, group: 'recommended', rank: 3, tags: 'video x2 · motion-safe', quality: 4, best: 'LTX video x2 that preserves motion and conditions on source audio. For LTX-generated clips.' },
  { match: /kandinsky/i, group: 'classic', rank: 2, tags: 'older · video', quality: 2, best: 'Older latent video super-resolution. Mostly superseded by FlashVSR/SeedVR2.' },
  { match: /lanczos/i, group: 'fast', rank: 3, tags: 'instant · CPU · classic', quality: 1, best: 'Instant CPU resize, no AI detail recovery. Quick previews and plain resizing only.' },
  { match: /face refiner|taomate/i, group: 'face', rank: 1, tags: 'faces only', quality: 4, best: 'Restores faces (lips, teeth, detail) without changing resolution. For close-ups and talking heads.' },
  { match: /rife/i, group: 'fps', rank: 1, tags: 'fast · more FPS', quality: 4, best: 'Frame interpolation: smoother motion at x2–x4 FPS. Does not change resolution.' },
  { match: /frame generation/i, group: 'fps', rank: 2, tags: 'RTX · more FPS', quality: 4, best: 'DLSS frame generation for smoother video. RTX GPU required; resolution unchanged.' },
];
const UPSCALER_GROUPS = [
  ['recommended', 'Recommended — start here'],
  ['fast', 'Fast & light'],
  ['quality', 'Maximum quality (slow)'],
  ['face', 'Face refinement'],
  ['fps', 'Frame interpolation (more FPS, same resolution)'],
  ['classic', 'Classic / older'],
  ['other', 'Other processors'],
];
function upscalerGuide(proc) {
  const label = proc.label || proc.id || '';
  const known = UPSCALER_GUIDE.find(g => g.match.test(label));
  if (known && (known.group === 'fps') === (proc.type === 'temporal_upsampling')) return known;
  if (proc.type === 'temporal_upsampling') return { group: 'fps', rank: 9, tags: 'more FPS', best: '' };
  if (/refiner/i.test(proc.category || label)) return { group: 'face', rank: 9, tags: 'refine', best: '' };
  return { group: 'other', rank: 9, tags: '', best: '' };
}
function renderUpscaleOptions(list, preferredProcessId = null, presetParams = null) {
  const select = $('upscale-process');
  const cards = $('upscale-cards');
  select.replaceChildren(...list.map(proc => new Option(proc.label || proc.id, proc.id)));
  cards.replaceChildren();
  const byGroup = new Map(UPSCALER_GROUPS.map(([key]) => [key, []]));
  for (const proc of list) byGroup.get(upscalerGuide(proc).group).push(proc);
  const choose = (proc, card, paramsOverride = null) => {
    select.value = proc.id;
    for (const el of cards.querySelectorAll('.upscale-card')) {
      el.classList.toggle('selected', el === card);
      el.setAttribute('aria-selected', String(el === card));
    }
    renderUpscaleParams(list, paramsOverride);
  };
  for (const [key, title] of UPSCALER_GROUPS) {
    const items = byGroup.get(key).sort((a, b) =>
      (upscalerGuide(b).quality || 0) - (upscalerGuide(a).quality || 0) ||
      upscalerGuide(a).rank - upscalerGuide(b).rank ||
      (a.label || a.id).localeCompare(b.label || b.id));
    if (!items.length) continue;
    const head = document.createElement('div');
    head.className = 'upscale-group-head';
    head.setAttribute('role', 'presentation');
    head.textContent = title;
    cards.appendChild(head);
    for (const proc of items) {
      const guide = upscalerGuide(proc);
      const card = document.createElement('button');
      card.type = 'button';
      card.className = 'upscale-card';
      card.dataset.processId = proc.id;
      card.setAttribute('role', 'option');
      card.setAttribute('aria-selected', 'false');
      const qualityWords = {5:'Best output quality',4:'High output quality',3:'Good output quality',2:'Basic output quality',1:'No detail recovery'};
      const stars = guide.quality
        ? '<span class="upscale-stars" title="Output quality ' + guide.quality + ' of 5">' +
          '★'.repeat(guide.quality) + '<span class="upscale-stars-off">' + '☆'.repeat(5 - guide.quality) + '</span></span>' +
          '<span class="upscale-quality-word">' + qualityWords[guide.quality] + '</span>'
        : '';
      const best = guide.quality === 5 ? '<span class="upscale-best">BEST QUALITY</span>' : '';
      const download = proc.download_needed === true
        ? '<span class="upscale-download">' + escapeHtml(postprocessDownloadLabel(proc)) + '</span>'
        : proc.download_needed === false ? '<span class="upscale-installed">Installed</span>'
        : upscaleTarget.kind === 'video' ? '<span class="upscale-tags">Unknown</span>' : '';
      const tags = guide.tags ? '<span class="upscale-tags">' + escapeHtml(guide.tags) + '</span>' : '';
      card.innerHTML =
        '<span class="upscale-card-top"><span class="upscale-name">' + escapeHtml(proc.label || proc.id) + '</span>' + best + download + '</span>' +
        '<span class="upscale-card-meta">' + stars + tags + '</span>' +
        (guide.best ? '<span class="upscale-best-for">' + escapeHtml(guide.best) + '</span>' : '');
      card.onclick = () => choose(proc, card, proc.id === preferredProcessId ? presetParams : null);
      cards.appendChild(card);
    }
  }
  const preferredCard = preferredProcessId
    ? [...cards.querySelectorAll('.upscale-card')].find(el => el.dataset.processId === preferredProcessId)
    : null;
  const installed = upscaleTarget?.kind === 'image' && cards.querySelector('.upscale-installed')?.closest('.upscale-card');
  (preferredCard || installed || cards.querySelector('.upscale-card'))?.click();
  cards.scrollTop = 0;
}
let upscaleTarget = null;
let processorList = [];
let processorKey = 'image';
let processorRequest = 0;

function addStreamDetails(item) {
  const box = document.createElement('details');
  const title = document.createElement('summary');
  title.textContent = 'Video and audio streams';
  box.append(title);
  $('lightbox-details').append(box);
  box.ontoggle = async () => {
    if (!box.open || box.children.length > 1) return;
    const body = document.createElement('div');
    box.append(body);
    body.textContent = 'Reading streams…';
    try {
      const data = await api('api/video/details?' + new URLSearchParams({path:item.path, revision:item.revision}));
      const v = data.video;
      const lines = [data.display_size.join(' × ') + ' display', v.avg_frame_rate && v.avg_frame_rate !== '0/0' && v.avg_frame_rate + ' fps average',
        data.rotation && data.rotation + '° rotation', [v.pix_fmt, v.color_primaries, v.color_transfer].filter(Boolean).join(' '),
        ...data.audio.map((a,i) => [`Track ${i+1}`, a.codec_name, a.channels && a.channels + ' ch',
          a.sample_rate && a.sample_rate + ' Hz', a.start_time && 'starts at ' + a.start_time + ' s'].filter(Boolean).join(' · ')),
        ...data.warnings];
      body.replaceChildren(...lines.filter(Boolean).map(text => {
        const row = document.createElement('div');
        row.textContent = text;
        return row;
      }));
    } catch (err) { body.textContent = err.message; }
  };
}

function meshSummaryText(item) {
  if (item?.kind !== '3d') return '';
  const m = item.mesh_summary;
  const parts = [];
  if (m?.kind === 'splats') {
    parts.push('Gaussian Splats');
    if (m.gaussians != null) parts.push(`${Number(m.gaussians).toLocaleString()} gaussians`);
  } else if (m?.kind === 'mesh') {
    parts.push('3D Mesh');
    if (m.faces != null) parts.push(`${Number(m.faces).toLocaleString()} faces`);
    if (m.vertices != null) parts.push(`${Number(m.vertices).toLocaleString()} vertices`);
    if (m.textured) parts.push('Textured');
    if (m.frame_count > 1) parts.push(`${m.frame_count} frames${m.fps ? ` · ${m.fps} fps` : ''}`);
  } else {
    parts.push('3D Asset');
  }
  if (item.has_cameras) parts.push('Cameras');
  if (item.size) parts.push(formatBytes(item.size));
  return parts.join(' · ');
}

function renderMeshPreview(item, container) {
  const wrap = document.createElement('div');
  wrap.className = 'mesh-preview';
  const stage = document.createElement('div');
  stage.className = 'mesh-preview-stage';
  const img = document.createElement('img');
  img.alt = item.name;
  img.draggable = false;
  const status = document.createElement('div');
  status.className = 'mesh-preview-status muted hidden';
  stage.append(img, status);

  const bar = document.createElement('div');
  bar.className = 'mesh-angle-bar';
  bar.setAttribute('role', 'toolbar');
  bar.setAttribute('aria-label', '3D view angles');
  const angles = [];
  if (item.preview_path) angles.push({ id: 'preview', label: 'Preview' });
  angles.push(
    { id: 'front', label: 'Front' },
    { id: 'three_quarter', label: '3/4' },
    { id: 'left', label: 'Left' },
    { id: 'right', label: 'Right' },
    { id: 'back', label: 'Back' },
    { id: 'top', label: 'Top' },
  );
  const buttons = [];
  const selectAngle = (id) => {
    for (const btn of buttons) {
      const active = btn.dataset.angle === id;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', String(active));
    }
    const nextUrl = id === 'preview' && item.preview_path
      ? `api/file?path=${encodeURIComponent(item.preview_path)}`
      : `api/3d/view?path=${encodeURIComponent(item.path)}&revision=${encodeURIComponent(item.revision || '')}&angle=${encodeURIComponent(id)}&resolution=512`;
    status.textContent = id === 'preview' ? '' : 'Rendering 3D view…';
    status.classList.toggle('hidden', id === 'preview');
    img.classList.remove('hidden');
    img.onload = () => { status.textContent = ''; status.classList.add('hidden'); };
    img.onerror = () => {
      img.classList.add('hidden');
      status.textContent = `3D angle preview unavailable (${item.name}). Use Download to open locally.`;
      status.classList.remove('hidden');
    };
    img.src = nextUrl;
  };
  for (const ang of angles) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'small-btn mesh-angle-btn';
    btn.dataset.angle = ang.id;
    btn.textContent = ang.label;
    btn.onclick = () => selectAngle(ang.id);
    buttons.push(btn);
    bar.append(btn);
  }
  const dl = document.createElement('a');
  dl.className = 'small-btn';
  dl.href = `api/file?path=${encodeURIComponent(item.path)}&download=1`;
  dl.download = item.name;
  dl.textContent = 'Download';
  bar.append(dl);

  wrap.append(stage, bar);
  container.append(wrap);
  selectAngle(item.preview_path ? 'preview' : 'front');
}

function videoSummary(item) {
  if (item?.kind === '3d') return meshSummaryText(item);
  if (item?.kind !== 'video') return '';
  const audio = item.audio_codec === null ? 'No audio' : item.audio_codec;
  return [item.dimensions, item.fps && item.fps + ' fps', item.duration_s && item.duration_s + ' s',
    item.codec, audio, item.size && formatBytes(item.size)].filter(Boolean).join(' · ');
}

async function openUpscaleDialog(item, preset = null, action = 'upscale') {
  if (!item || !['image', 'video', 'audio'].includes(item.kind)) return;
  const request = ++processorRequest;
  try {
    const catalog = await api('api/postprocess/catalog', {cache:'no-store'});
    if (request !== processorRequest) return;
    if (catalog.error) return toast(catalog.error, 'error');
    const video = item.kind === 'video';
    const audio = item.kind === 'audio';
    const available = (catalog[item.kind] || []).filter(p => p.status !== 'disabled');
    const saved = available.find(p => p.id === (preset?.processId || preset?.process_id));
    const voiceOrSound = video && (preset ? ['voice_replacement', 'soundtrack'].includes(saved?.type) : action === 'voice_replacement');
    const temporal = video && !voiceOrSound && (preset ? saved?.type === 'temporal_upsampling' : action === 'interpolate');
    const type = audio ? 'audio_edit' : voiceOrSound ? 'voice_replacement' : temporal ? 'temporal_upsampling' : 'spatial_upsampling';
    const list = audio
      ? available
      : voiceOrSound
        ? available.filter(p => p.type === 'voice_replacement' || p.type === 'soundtrack')
        : video
          ? available.filter(p => p.type === type)
          : available;
    if ((video || audio) && preset && !list.includes(saved)) return toast('Saved processor is unavailable.', 'error');
    const title = audio ? 'Audio tools' : voiceOrSound ? 'Voice & Audio tools' : !video ? 'Upscale & Post-Process' : temporal ? 'Interpolate frames' : 'Upscale resolution';
    if (!list.length) return toast(`No enabled processors for ${title}.`, 'error');
    upscaleTarget = item;
    processorList = list;
    processorKey = audio ? 'audio' : video ? 'video_' + type : 'image';
    $('upscale-form').classList.toggle('video-process', video);
    $('upscale-title').textContent = title;
    $('processor-filter-label').textContent = (video || audio) ? 'Hide known downloads' : 'Installed only';
    const last = loadJson(STORAGE_POSTPROCESS_LAST, {});
    const previous = last[processorKey] || (video && !voiceOrSound && last.video);
    const remembered = list.some(p => p.id === previous?.processId) ? previous : null;
    const activePreset = preset || remembered;
    $('processor-search').value = '';
    $('processor-installed').checked = false;
    $('upscale-target-name').textContent = [videoSummary(item) || item.dimensions, item.name].filter(Boolean).join(' · ');
    preparePair(available, type, preset?.secondary);
    renderUpscaleOptions(list, activePreset?.processId || activePreset?.process_id || null, activePreset?.parameters || null);
    filterProcessors();
    $('upscale-dialog').showModal();
    fetchPostprocessDownloadSizes(item.kind, list);
    return true;
  } catch (err) {
    toast(err.message, 'error');
  }
}

const loadingPostprocessDownloads = new Set();
function postprocessDownloadLabel(proc) {
  return '\u2b07 Download needed' + (proc?.download_size_bytes > 0 ? ' \u00b7 ' + formatBytes(proc.download_size_bytes) : '');
}
async function fetchPostprocessDownloadSizes(kind, procs) {
  if (!kind || !Array.isArray(procs)) return;
  const pending = procs.filter(p => p?.download_needed === true && !p.download_size_bytes
    && !(p.retrySizeAfter > Date.now()) && !loadingPostprocessDownloads.has(`${kind}:${p.id}`));
  if (!pending.length) return;
  const queue = [...pending];
  const workers = Array.from({ length: Math.min(3, queue.length) }, async () => {
    while (queue.length) {
      const proc = queue.shift();
      const key = `${kind}:${proc.id}`;
      loadingPostprocessDownloads.add(key);
      try {
        const res = await api('api/postprocess/' + encodeURIComponent(kind) + '/' + encodeURIComponent(proc.id) + '/download-size');
        if (res.download_size_bytes > 0) {
          proc.download_size_bytes = res.download_size_bytes;
          for (const card of $('upscale-cards').querySelectorAll('.upscale-card')) {
            if (card.dataset.processId === proc.id) {
              const badge = card.querySelector('.upscale-download');
              if (badge) badge.textContent = postprocessDownloadLabel(proc);
            }
          }
          if ($('upscale-process').value === proc.id) {
            $('upscale-run-btn').textContent = 'Download (' + formatBytes(proc.download_size_bytes) + ') & run';
          }
        }
      } catch {
        // Optional size estimate
      } finally {
        proc.retrySizeAfter = Date.now() + 30000;
        loadingPostprocessDownloads.delete(key);
      }
    }
  });
  await Promise.all(workers);
}

function renderUpscaleParams(list, presetParams = null) {
  const proc = list.find(p => p.id === $('upscale-process').value) || list[0];
  const guide = proc ? upscalerGuide(proc) : null;
  const qualityLine = guide?.quality
    ? 'Quality ' + '★'.repeat(guide.quality) + '☆'.repeat(5 - guide.quality) + (guide.quality === 5 ? ' — among the best quality available. ' : '. ')
    : '';
  $('upscale-run-btn').textContent = proc?.download_needed
    ? (proc.download_size_bytes > 0 ? 'Download (' + formatBytes(proc.download_size_bytes) + ') & run' : 'Download & run')
    : 'Run';
  const motion = proc?.type === 'temporal_upsampling';
  $('upscale-desc').textContent = motion
    ? 'Adds frames between existing ones. Fast or complex motion may warp. For slow motion or a new clip from two stills, use a different workflow.'
    : qualityLine + [guide?.best, proc?.description].filter(Boolean).join(' ');
  $('upscale-desc').dataset.single = $('upscale-desc').textContent;
  renderProcessorFields($('upscale-params'),proc,presetParams);
  updateProcessorOutput();
}

const AUDIO_PARAM_NAMES = new Set(['audio_media_id', 'voice_sample_media_id', 'voice_sample2_media_id']);

function renderProcessorFields(box, proc, presetParams) {
  box.innerHTML = '';
  for (const param of proc?.parameters || []) {
    const isAudioParam = param.media_type === 'audio' || AUDIO_PARAM_NAMES.has(param.name);
    if (param.media_type && param.media_type !== 'image' && !isAudioParam) continue;
    const presetVal = presetParams && Object.hasOwn(presetParams, param.name) ? presetParams[param.name] : undefined;
    const wrap = document.createElement('label');
    wrap.className = 'field-stack';
    const title = document.createElement('span');
    title.className = 'field-label';
    title.textContent = param.name.replaceAll('_', ' ');
    let input;
    if (isAudioParam) {
      input = document.createElement('input');
      input.type = 'file';
      input.accept = uploadExtensions.audio.join(',');
      input.required = param.required !== false;
      input.dataset.mediaKind = 'audio';
      title.textContent += input.required ? ' (required audio)' : ' (optional audio)';
    } else if (param.media_type === 'image') {
      input = document.createElement('input');
      input.type = 'file';
      input.multiple = param.type === 'array';
      input.accept = uploadExtensions.image.join(',');
      input.required = param.required !== false;
      input.dataset.mediaKind = 'image';
      title.textContent += input.required ? ' (required)' : ' (optional)';
    } else if (Array.isArray(param.enum) && param.enum.length) {
      input = document.createElement('select');
      for (const val of param.enum) input.add(new Option(String(val), String(val)));
      if (presetVal != null) input.value = String(presetVal);
      else if (param.default != null) input.value = String(param.default);
    } else if (param.type === 'boolean') {
      input = document.createElement('input');
      input.type = 'checkbox';
      input.checked = presetVal != null ? Boolean(presetVal) : Boolean(param.default);
    } else if (param.type === 'number' || param.type === 'integer') {
      input = document.createElement('input');
      input.type = 'number';
      if (param.minimum != null) input.min = String(param.minimum);
      if (param.maximum != null) input.max = String(param.maximum);
      input.step = param.type === 'integer' ? '1' : 'any';
      if (presetVal != null) input.value = String(presetVal);
      else if (param.default != null) input.value = String(param.default);
    } else {
      input = document.createElement('input');
      input.type = 'text';
      if (presetVal != null) input.value = String(presetVal);
      else if (param.default != null) input.value = String(param.default);
    }
    if (param.name === 'multiplier' && presetVal == null && proc.type !== 'temporal_upsampling' && param.default == null && param.enum?.includes(2))
      input.value = '2';
    if (param.description) input.title = param.description;
    if (param.required !== false && input.type !== 'checkbox') input.required = true;
    input.dataset.paramName = param.name;
    input.dataset.paramType = param.type || 'string';
    wrap.append(title, input);
    box.appendChild(wrap);
  }
}

let secondaryChoices = [];

function preparePair(available, type, saved) {
  const pairable = upscaleTarget.kind === 'video' && ['spatial_upsampling', 'temporal_upsampling'].includes(type);
  const otherType = type === 'temporal_upsampling' ? 'spatial_upsampling' : 'temporal_upsampling';
  secondaryChoices = pairable ? available.filter(p => p.type === otherType && p.category !== 'refiner') : [];
  const select = $('pair-select'), toggle = $('pair-toggle');
  $('pair-row').classList.toggle('hidden', !pairable);
  $('pair-label').textContent = otherType === 'temporal_upsampling' ? 'Also interpolate frames' : 'Also upscale resolution';
  select.replaceChildren(...secondaryChoices.map(p => new Option((p.label || p.id) +
    (p.download_needed === true ? ' · Download' : p.download_needed === false ? ' · Installed' : ' · Unknown'),p.id)));
  const preset = saved || loadJson(STORAGE_POSTPROCESS_LAST, {})['video_' + otherType];
  const id = preset?.process_id || preset?.processId;
  if (secondaryChoices.some(p => p.id === id)) select.value = id;
  else if (saved) throw Error('Second processor unavailable. Open each tool separately.');
  toggle.checked = !!saved;
  select.onchange = () => {
    const proc = secondaryChoices.find(p => p.id === select.value);
    renderProcessorFields($('pair-params'),proc, id === proc?.id ? preset?.parameters : null);
    updateProcessorOutput();
  };
  toggle.onchange = updateProcessorOutput;
  $('pair-params').oninput = updateProcessorOutput;
  $('pair-options').disabled = true;
  $('pair-options').classList.add('hidden');
  $('pair-params').replaceChildren();
  const initial = secondaryChoices.find(p => p.id === select.value);
  if (initial) renderProcessorFields($('pair-params'), initial, initial.id === id ? preset?.parameters : null);
}

function syncPair(proc) {
  const toggle = $('pair-toggle'), select = $('pair-select');
  toggle.disabled = !secondaryChoices.length || proc?.category === 'refiner';
  $('pair-note').textContent = toggle.disabled ? 'No compatible pair. Use separate passes.' : '';
  const enabled = toggle.checked && !toggle.disabled;
  $('pair-options').disabled = !enabled;
  $('pair-options').classList.toggle('hidden', !enabled);
  return enabled && secondaryChoices.find(p => p.id === select.value);
}

function updateProcessorOutput() {
  const output = $('processor-output');
  const scale = Number($('upscale-params').querySelector('[data-param-name="multiplier"]')?.value);
  const dims = upscaleTarget?.dimensions?.split('x').map(Number);
  output.textContent = '';
  if (upscaleTarget.kind === 'audio') {
    const proc = processorList.find(p => p.id === $('upscale-process').value);
    $('upscale-run-btn').textContent = proc?.download_needed ? 'Download & run' : 'Run';
    output.textContent = proc ? `${proc.label || proc.id} · outputs a processed audio copy.` : '';
    return;
  }
  if (upscaleTarget.kind === 'video') {
    const proc = processorList.find(p => p.id === $('upscale-process').value);
    const {fps, frames} = upscaleTarget;
    const parts = [];
    const second = syncPair(proc);
    if (second) $('upscale-desc').textContent = 'WanGP handles both processors. If the combination fails, uncheck the second tool and run separate passes.';
    else $('upscale-desc').textContent = $('upscale-desc').dataset.single || '';
    $('upscale-run-btn').textContent = proc?.download_needed || second?.download_needed ? 'Download & run' : 'Run';
    if (proc && ['voice_replacement', 'soundtrack'].includes(proc.type)) {
      output.textContent = `${proc.label || proc.id} · updates the video soundtrack and keeps original video resolution.`;
      return;
    }
    if (second) {
      const other = Number($('pair-params').querySelector('[data-param-name="multiplier"]')?.value);
      const [spatial,motion] = proc.type === 'temporal_upsampling' ? [other,scale] : [scale,other];
      if (dims && spatial) parts.push(dims.join(' × ') + ' → ≈ ' + dims.map(d => Math.round(d*spatial)).join(' × '));
      if (fps && motion) parts.push(fps + ' → ≈ ' + Number((fps*motion).toFixed(2)) + ' fps');
      parts.push('One job · approximately the same duration. Fast motion may warp.');
    } else if (proc?.type === 'temporal_upsampling') {
      if (scale > 0 && fps) parts.push(`${fps} → ≈ ${Number((fps * scale).toFixed(2))} fps`);
      if (scale > 0 && frames) {
        const count = proc.id === 'rife' ? (frames - 1) * scale + 1 : Math.round(frames * scale);
        parts.push(`${frames} → ≈ ${count} frames`);
      }
      parts.push('Smoother motion, same resolution and playback speed, approximately the same duration.');
    } else {
      if (scale > 0 && dims) parts.push(`${dims.join(' × ')} → ≈ ${dims.map(d => Math.round(d * scale)).join(' × ')} (${scale}×)`);
      else if (proc && upscalerGuide(proc).group === 'face') parts.push('Face refinement');
      parts.push('Frame rate and duration stay the same.');
      if (scale > 1) parts.push('Larger frames can require more memory and processing time.');
    }
    output.textContent = parts.join(' · ');
  } else if (scale && dims && upscaleTarget.kind === 'image') {
    output.textContent = dims.join(' × ') + ' → ≈ ' + dims.map(d => Math.round(d * scale)).join(' × ') +
      (scale === 1 ? ' · No enlargement' : ' px');
  }
}

function filterProcessors() {
  const query = $('processor-search').value.trim().toLowerCase();
  const cards = [...$('upscale-cards').querySelectorAll('.upscale-card')];
  let visible = 0;
  for (const card of cards) {
    const show = (!$('processor-installed').checked || (upscaleTarget?.kind === 'video'
      ? !card.querySelector('.upscale-download') : card.querySelector('.upscale-installed'))) &&
      card.textContent.toLowerCase().includes(query);
    card.classList.toggle('hidden', !show);
    if (show) visible++;
  }
  for (const head of $('upscale-cards').querySelectorAll('.upscale-group-head')) {
    let card = head.nextElementSibling;
    while (card?.matches('.upscale-card.hidden')) card = card.nextElementSibling;
    head.classList.toggle('hidden', !card?.matches('.upscale-card'));
  }
  if (!cards.some(card => card.matches('.selected:not(.hidden)'))) cards.find(card => !card.classList.contains('hidden'))?.click();
  $('processor-count').textContent = visible ? visible + ' of ' + cards.length + ' processors' : 'No matches. Clear search or Installed only.';
  $('upscale-run-btn').disabled = !visible;
  for (const id of ['upscale-params','upscale-desc','processor-output']) $(id).classList.toggle('hidden', !visible);
}

function processorParameters(box, files) {
    const params = {};
    for (const el of box.querySelectorAll('[data-param-name]')) {
      const name = el.dataset.paramName;
      const type = el.dataset.paramType;
      if (el.type === 'file') {
        const mediaKind = el.dataset.mediaKind || 'image';
        const single = !el.multiple;
        for (const file of el.files) files.push({name, file, params, mediaKind, single});
        continue;
      }
      if (!el.required && el.value === '' && el.type !== 'checkbox') continue;
      if (el.type === 'checkbox') params[name] = el.checked;
      else if (type === 'integer') params[name] = parseInt(el.value, 10);
      else if (type === 'number') params[name] = parseFloat(el.value);
      else params[name] = el.value;
    }
    return params;
}


// Enhance quality: same-size cleanup presets exposed as cascading submenus.
let enhanceQualityCatalog = null;
let enhanceQualityCatalogAt = 0;
let enhanceQualityLoading = null;
let enhanceQualityStrength = (() => {
  try {
    const raw = Number(localStorage.getItem(STORAGE_ENHANCE_STRENGTH));
    return Number.isFinite(raw) && raw >= 10 && raw <= 100 ? raw : 100;
  } catch { return 100; }
})();

function setEnhanceQualityStrength(value) {
  const clamped = Math.max(10, Math.min(100, Math.round(Number(value) || 100)));
  enhanceQualityStrength = clamped;
  try { localStorage.setItem(STORAGE_ENHANCE_STRENGTH, String(clamped)); } catch {}
  document.querySelectorAll('.enhance-menu-strength input[type="range"]').forEach(input => {
    input.value = String(clamped);
  });
  document.querySelectorAll('.enhance-menu-strength-val').forEach(el => {
    el.textContent = clamped + '%';
  });
}

function positionSubmenu(anchor, sub) {
  const r = anchor.getBoundingClientRect();
  const left = r.right + sub.offsetWidth > window.innerWidth ? r.left - sub.offsetWidth : r.right;
  const top = Math.max(8, Math.min(r.top, window.innerHeight - sub.offsetHeight - 8));
  sub.style.left = left + 'px';
  sub.style.top = top + 'px';
}

async function loadEnhanceQualityCatalog(force = false) {
  if (!force && enhanceQualityCatalog && (Date.now() - enhanceQualityCatalogAt) < 15000) {
    return enhanceQualityCatalog;
  }
  if (!enhanceQualityLoading) {
    enhanceQualityLoading = api('api/enhance-quality/catalog', { cache: 'no-store' })
      .then(data => {
        enhanceQualityCatalog = data;
        enhanceQualityCatalogAt = Date.now();
        return data;
      })
      .finally(() => { enhanceQualityLoading = null; });
  }
  return enhanceQualityLoading;
}

function enhanceEngineBadgeHtml(engine) {
  if (engine.available === false) {
    return '<span class="enhance-menu-badge unavailable">' + escapeHtml(engine.note || 'Unavailable') + '</span>';
  }
  if (engine.download_needed === true) {
    return '<span class="enhance-menu-badge download">' + escapeHtml(postprocessDownloadLabel(engine)) + '</span>';
  }
  if (engine.download_needed === false) {
    return '<span class="enhance-menu-badge installed">Installed</span>';
  }
  return '';
}

function buildEnhanceStrengthRow() {
  const box = document.createElement('div');
  box.className = 'enhance-menu-strength';
  box.setAttribute('role', 'presentation');
  box.innerHTML =
    '<div class="enhance-menu-strength-row"><span>Strength</span><strong class="enhance-menu-strength-val">' +
    enhanceQualityStrength + '%</strong></div>' +
    '<input type="range" min="10" max="100" step="5" value="' + enhanceQualityStrength +
    '" aria-label="Enhance quality strength">';
  const input = box.querySelector('input');
  const stop = (ev) => ev.stopPropagation();
  box.addEventListener('click', stop);
  box.addEventListener('pointerdown', stop);
  box.addEventListener('keydown', stop);
  input.addEventListener('input', () => setEnhanceQualityStrength(input.value));
  return box;
}

function renderEnhanceQualitySubmenu(container, getItem, onClose, highlightPreset = '') {
  const populate = (catalog) => {
    const presets = catalog?.presets || [];
    if (!presets.length) {
      container.innerHTML = '<div class="enhance-menu-note">Enhance presets are unavailable. Restart WanGP to load them.</div>';
      return;
    }
    const nodes = presets.map(preset => {
      const wrap = document.createElement('div');
      wrap.className = 'menu-sub-wrap';
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.setAttribute('role', 'menuitem');
      btn.setAttribute('aria-haspopup', 'menu');
      btn.setAttribute('aria-expanded', 'false');
      btn.title = preset.best || '';
      btn.dataset.enhancePreset = preset.id;
      btn.innerHTML = '<span>' + escapeHtml(preset.label) + '</span><span class="menu-sub-arrow">\u203a</span>';
      const sub = document.createElement('div');
      sub.className = 'menu-popover menu-sub enhance-quality-sub hidden';
      sub.setAttribute('role', 'menu');
      sub.setAttribute('aria-label', preset.label + ' enhance methods');
      for (const engine of preset.engines || []) {
        const ebtn = document.createElement('button');
        ebtn.type = 'button';
        ebtn.className = 'enhance-menu-engine';
        ebtn.setAttribute('role', 'menuitem');
        ebtn.dataset.enhanceEngine = engine.id;
        ebtn.disabled = engine.available === false;
        ebtn.title = [engine.best, engine.note].filter(Boolean).join(' ');
        ebtn.innerHTML =
          '<span class="enhance-menu-engine-label">' + escapeHtml(engine.label) + '</span>' +
          enhanceEngineBadgeHtml(engine);
        ebtn.addEventListener('click', (ev) => {
          ev.stopPropagation();
          if (ebtn.disabled) return;
          const item = typeof getItem === 'function' ? getItem() : null;
          if (typeof onClose === 'function') onClose();
          runEnhanceQuality(item, preset.id, engine, enhanceQualityStrength);
        });
        sub.appendChild(ebtn);
      }
      if (preset.best) {
        const note = document.createElement('div');
        note.className = 'enhance-menu-note';
        note.textContent = preset.best;
        sub.appendChild(note);
      }
      const openPresetSub = () => {
        container.querySelectorAll('.menu-sub').forEach(el => {
          if (el !== sub && !el.contains(wrap)) el.classList.add('hidden');
        });
        container.querySelectorAll(':scope > .menu-sub-wrap > button').forEach(b => {
          b.setAttribute('aria-expanded', b === btn ? 'true' : 'false');
        });
        sub.classList.remove('hidden');
        positionSubmenu(wrap, sub);
      };
      wrap.addEventListener('mouseenter', openPresetSub);
      btn.addEventListener('click', (ev) => { ev.stopPropagation(); openPresetSub(); });
      wrap.append(btn, sub);
      if (highlightPreset && preset.id === highlightPreset) {
        requestAnimationFrame(openPresetSub);
      }
      return wrap;
    });
    const sep = document.createElement('div');
    sep.className = 'menu-sep';
    sep.setAttribute('role', 'separator');
    container.replaceChildren(...nodes, sep, buildEnhanceStrengthRow());
  };

  if (enhanceQualityCatalog) {
    populate(enhanceQualityCatalog);
    if ((Date.now() - enhanceQualityCatalogAt) >= 15000) {
      loadEnhanceQualityCatalog(true).then(data => {
        if (!container.classList.contains('hidden')) populate(data);
      }).catch(() => {});
    }
    return;
  }
  container.innerHTML = '<div class="menu-head">Loading presets&hellip;</div>';
  loadEnhanceQualityCatalog().then(data => {
    populate(data);
    const parentWrap = container.closest('.menu-sub-wrap');
    if (parentWrap && !container.classList.contains('hidden')) positionSubmenu(parentWrap, container);
  }).catch(err => {
    container.innerHTML = '<div class="enhance-menu-note">' + escapeHtml(err.message || 'Could not load enhance presets.') + '</div>';
  });
}

async function runEnhanceQuality(item, presetId, engine, strength = enhanceQualityStrength) {
  if (!item || item.kind !== 'image') return;
  const payload = {
    path: item.path,
    revision: item.revision,
    preset: presetId,
    engine: engine?.id || '',
    strength: Number(strength),
  };
  try {
    const res = await api('api/enhance-quality', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    recordLocalJobRecovery(res.jobs, {
      kind: 'enhance',
      payload,
      item: { path: item.path, revision: item.revision, name: item.name, kind: item.kind, dimensions: item.dimensions },
      preset: { preset: payload.preset, engine: payload.engine, strength: payload.strength },
    });
    for (const job of res.jobs || []) upsertJob(job);
    if ($('lightbox').open) $('lightbox').close();
    toast('Enhance queued.');
  } catch (err) {
    toast(err.message, 'error');
  }
}

async function openEnhanceQualityMenu(item, preset = null) {
  if (!item || item.kind !== 'image') return false;
  if (preset?.strength != null) setEnhanceQualityStrength(preset.strength);
  if (previewItem?.path !== item.path && typeof preview === 'function') preview(item);
  closeActionMenus();
  const menu = $('image-enhance-menu');
  if (!menu) return false;
  const trigger = menu.querySelector('.menu-trigger');
  const popover = menu.querySelector('.menu-popover');
  const eqWrap = menu.querySelector('.enhance-quality-sub-wrap');
  const eqSub = eqWrap?.querySelector(':scope > .menu-sub');
  if (!trigger || !popover || !eqWrap || !eqSub) return false;
  popover.classList.remove('hidden');
  trigger.setAttribute('aria-expanded', 'true');
  positionMenuPopover(trigger, popover);
  await loadEnhanceQualityCatalog().catch(() => null);
  renderEnhanceQualitySubmenu(eqSub, () => previewItem, closeActionMenus, preset?.preset || '');
  eqSub.classList.remove('hidden');
  eqWrap.querySelector(':scope > button')?.setAttribute('aria-expanded', 'true');
  positionSubmenu(eqWrap, eqSub);
  return true;
}

function setupUpscaleDialog() {
  $('audio-enhance-btn').onclick = () => previewItem && openUpscaleDialog(previewItem, null, 'audio_edit');
  $('lb-audio-tools-btn').onclick = () => state.lightboxItem && openUpscaleDialog(state.lightboxItem, null, 'audio_edit');
  $('upscale-cards').addEventListener('keydown', (e) => {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return;
    const cards = [...$('upscale-cards').querySelectorAll('.upscale-card')].filter(el => !el.classList.contains('hidden'));
    if (!cards.length) return;
    e.preventDefault();
    const cur = cards.indexOf(document.activeElement);
    const next = e.key === 'Home' ? 0
      : e.key === 'End' ? cards.length - 1
      : cur < 0 ? 0 : (cur + (e.key === 'ArrowDown' ? 1 : cards.length - 1)) % cards.length;
    cards[next].focus();
    cards[next].click();
  });
  $('upscale-params').oninput = updateProcessorOutput;
  $('processor-search').oninput = $('processor-installed').onchange = filterProcessors;
  $('upscale-process').onchange = () => {
    if (processorList.length) renderUpscaleParams(processorList);
  };
  $('upscale-form').onsubmit = async (e) => {
    e.preventDefault();
    if (!upscaleTarget || $('upscale-run-btn').disabled) return;
    const target = upscaleTarget;
    const processId = $('upscale-process').value;
    const key = processorKey;
    if (!processorList.some(p => p.id === processId)) return;
    const files = [];
    const params = processorParameters($('upscale-params'),files);
    const second = $('pair-options').disabled ? null : secondaryChoices.find(p => p.id === $('pair-select').value);
    const secondary = second && {process_id:second.id, parameters:processorParameters($('pair-params'),files)};
    const btn = $('upscale-run-btn');
    btn.disabled = true;
    $('upscale-process').disabled = true;
    $('upscale-cards').inert = $('processor-search').disabled = $('processor-installed').disabled = true;
    try {
      for (const {name, file, params, mediaKind = 'image', single = false} of files) {
        if (uploadKind(file) !== mediaKind) {
          throw Error(mediaKind === 'audio' ? 'Choose a supported audio file.' : 'Choose a supported reference image.');
        }
        const body = new FormData();
        body.append('file',file);
        const uploaded = await api('api/upload', {method:'POST',body});
        if (upscaleTarget !== target || !$('upscale-dialog').open) return;
        if (single) params[name] = uploaded.path;
        else (params[name] ??= []).push(uploaded.path);
      }
      const ppPayload = {
        path: target.path,
        revision: target.revision,
        process_id: processId,
        parameters: params,
        ...(secondary ? {secondary} : {}),
      };
      const res = await api('api/postprocess', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(ppPayload),
      });
      const last = loadJson(STORAGE_POSTPROCESS_LAST, {});
      last[key] = { processId, parameters: params };
      if (secondary) last['video_' + second.type] = {processId:second.id,parameters:secondary.parameters};
      saveJson(STORAGE_POSTPROCESS_LAST, last);
      recordLocalJobRecovery(res.jobs, {
        kind: 'postprocess',
        payload: ppPayload,
        item: { path: target.path, revision: target.revision, name: target.name, kind: target.kind, dimensions: target.dimensions, fps: target.fps, duration_s: target.duration_s, codec: target.codec, audio_codec: target.audio_codec, size: target.size },
        action: key === 'video_temporal_upsampling' ? 'interpolate' : key === 'video_voice_replacement' ? 'voice_replacement' : key === 'audio' ? 'audio_edit' : 'upscale',
        preset: { processId, parameters: params, ...(secondary ? { secondary } : {}) },
      });
      for (const job of res.jobs || []) upsertJob(job);
      $('upscale-dialog').close();
      if ($('lightbox').open) $('lightbox').close();
      toast('Post-process queued.');
    } catch (err) {
      if ($('upscale-dialog').open) alert(err.message);
      else toast(err.message, 'error');
    } finally {
      $('upscale-process').disabled = false;
      $('upscale-cards').inert = $('processor-search').disabled = $('processor-installed').disabled = false;
      btn.disabled = false;
    }
  };
}

async function init() {
  applyTheme();
  const savedInspector = loadJson('studio.inspectorOpen.v1', null);
  const openInspector = savedInspector === null ? false : Boolean(savedInspector) && !matchMedia('(max-width: 1060px)').matches;
  if (!openInspector) showPanel(null, { persist: false });
  setupDialogs();
  bindEvents();
  try {
    refreshGallery();
    const catData = await api('api/catalog');
    state.models = catData.models || [];
    for (const btn of document.querySelectorAll('[data-image-action="viggle-turbo"]')) btn.disabled = !viggleBase();
    if (!state.models.some(m => m.capabilities.ai_upscale)) {
      for (const button of document.querySelectorAll('[data-image-action="ai-upscale"]')) {
        button.disabled = true;
        button.title = state.models.some(m => Object.hasOwn(m, 'upscale_route'))
          ? 'No compatible image editor found' : 'Restart WanGP to load AI Upscale support';
      }
    }
    const actionCaps = {'edit-refs':'ref_images',inpaint:'inpaint',outpaint:'image_outpaint',img2img:'image_edit','to-3d':'ref_images'};
    for (const button of document.querySelectorAll('[data-image-action]')) {
      const action = button.dataset.imageAction;
      if (actionCaps[action]) {
        button.dataset.capRequired = actionCaps[action];
        button.dataset.modeRequired = action === 'to-3d' ? '3d' : 'image';
      }
    }
    for (const button of document.querySelectorAll('[data-cap-required]')) {
      button.disabled = !modelsForMode(button.dataset.modeRequired).some(m => m.capabilities[button.dataset.capRequired]);
      if (button.disabled) button.title = 'No compatible model available';
    }

    renderJobs();
    setMode(drafts.last?.mode || 'video', drafts.last?.name);
    connectEvents();
    import('./pipelines.js').then(({setupPipelines}) => {
      pipelines = setupPipelines({state, api, toast, setMode, renderProcessorFields, showPanel, favorites, isFastModel});
    }).catch(err => toast('Pipelines: ' + err.message, 'error'));
  } catch (err) {
    const attention = $('attention');
    attention.textContent = '';
    const span = document.createElement('span');
    span.textContent = `Studio failed to load: ${err.message} `;
    const retry = document.createElement('button');
    retry.type = 'button'; retry.className = 'small-btn'; retry.textContent = 'Retry';
    retry.onclick = () => location.reload();
    attention.append(span, retry);
    toast(`Studio failed to load: ${err.message}`, 'error');
  }
}

init();
