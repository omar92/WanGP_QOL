// Visual Library cards, large media viewer (zoom/video/compare), and Publish diff / Conflict dialogs.
import { svgIcon } from './pipelines-icons.js';

export function openMediaViewer(parentDialog, { title, url, isVideo, compareUrl, onUseAsFixed, onSaveHistory }) {
  const existing = parentDialog.querySelector('.pipe-viewer-backdrop');
  if (existing) existing.remove();

  const backdrop = document.createElement('div');
  backdrop.className = 'pipe-viewer-backdrop';
  backdrop.setAttribute('role', 'dialog');
  backdrop.setAttribute('aria-modal', 'true');
  backdrop.setAttribute('aria-label', title || 'Media preview');

  const box = document.createElement('div');
  box.className = 'pipe-viewer-box';
  backdrop.append(box);

  const head = document.createElement('div');
  head.className = 'pipe-viewer-head';
  const h = document.createElement('strong');
  h.textContent = title || 'Preview';
  head.append(h);

  const tools = document.createElement('div');
  tools.className = 'pipe-viewer-tools';
  let zoom = 1;
  let compareMode = false;

  const mkBtn = (label, icon, fn, cls = 'small-btn') => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = cls;
    if (icon) b.append(svgIcon(icon, 14));
    const s = document.createElement('span');
    s.textContent = label;
    b.append(s);
    b.onclick = fn;
    return b;
  };

  const body = document.createElement('div');
  body.className = 'pipe-viewer-body';

  function renderMedia() {
    body.replaceChildren();
    if (isVideo) {
      const v = document.createElement('video');
      v.src = url;
      v.controls = true;
      v.autoplay = true;
      v.loop = true;
      v.className = 'pipe-viewer-media';
      body.append(v);
      return;
    }
    if (compareMode && compareUrl) {
      const wrap = document.createElement('div');
      wrap.className = 'pipe-compare';
      const before = document.createElement('img');
      before.src = compareUrl;
      before.alt = 'Before';
      before.className = 'pipe-compare-img';
      const afterWrap = document.createElement('div');
      afterWrap.className = 'pipe-compare-after';
      afterWrap.style.clipPath = 'inset(0 50% 0 0)';
      const after = document.createElement('img');
      after.src = url;
      after.alt = 'After';
      after.className = 'pipe-compare-img';
      afterWrap.append(after);
      const divider = document.createElement('div');
      divider.className = 'pipe-compare-line';
      divider.style.left = '50%';
      const slider = document.createElement('input');
      slider.type = 'range';
      slider.min = '0';
      slider.max = '100';
      slider.value = '50';
      slider.className = 'pipe-compare-range';
      slider.setAttribute('aria-label', 'Compare before and after');
      slider.oninput = () => {
        const pct = slider.value;
        afterWrap.style.clipPath = `inset(0 ${100 - pct}% 0 0)`;
        divider.style.left = pct + '%';
      };
      wrap.append(before, afterWrap, divider, slider);
      body.append(wrap);
      return;
    }
    const img = document.createElement('img');
    img.src = url;
    img.alt = title || 'Preview';
    img.className = 'pipe-viewer-media';
    img.style.transform = `scale(${zoom})`;
    body.append(img);
  }

  if (!isVideo) {
    tools.append(mkBtn('−', null, () => { zoom = Math.max(0.5, zoom - 0.25); renderMedia(); }));
    tools.append(mkBtn('100%', null, () => { zoom = 1; renderMedia(); }));
    tools.append(mkBtn('+', null, () => { zoom = Math.min(4, zoom + 0.25); renderMedia(); }));
    if (compareUrl) {
      const cmp = mkBtn('Compare', 'compare', () => {
        compareMode = !compareMode;
        cmp.setAttribute('aria-pressed', String(compareMode));
        cmp.classList.toggle('is-active', compareMode);
        renderMedia();
      });
      cmp.setAttribute('aria-pressed', 'false');
      tools.append(cmp);
    }
  }
  if (onUseAsFixed) tools.append(mkBtn('Use as fixed input', 'pin', () => { onUseAsFixed(); close(); }));
  if (onSaveHistory) tools.append(mkBtn('Save to History', 'save', async () => { await onSaveHistory(); }, 'small-btn primary-btn'));
  tools.append(mkBtn('Close', 'close', close));

  head.append(tools);
  box.append(head, body);

  function close() {
    window.removeEventListener('keydown', onKey, true);
    backdrop.remove();
  }
  function onKey(e) {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
  }
  backdrop.onclick = e => { if (e.target === backdrop) close(); };
  window.addEventListener('keydown', onKey, true);
  parentDialog.append(backdrop);
  renderMedia();
}

export function openPublishSummaryDialog(parentDialog, { name, summary, issues, onConfirm }) {
  const existing = parentDialog.querySelector('.pipe-modal-backdrop');
  if (existing) existing.remove();

  const backdrop = document.createElement('div');
  backdrop.className = 'pipe-modal-backdrop';
  backdrop.setAttribute('role', 'dialog');
  backdrop.setAttribute('aria-modal', 'true');
  backdrop.setAttribute('aria-label', 'Publish summary');

  const card = document.createElement('div');
  card.className = 'pipe-modal-card';
  backdrop.append(card);

  const head = document.createElement('div');
  head.className = 'pipe-modal-head';
  const h = document.createElement('h3');
  h.textContent = summary.isFirstPublish ? `Publish "${name}"` : `Publish changes to "${name}"`;
  head.append(h);
  card.append(head);

  const body = document.createElement('div');
  body.className = 'pipe-modal-body';
  card.append(body);

  if (issues?.length) {
    const err = document.createElement('div');
    err.className = 'pipe-summary-block is-error';
    const t = document.createElement('strong');
    t.textContent = `Fix ${issues.length} issue${issues.length === 1 ? '' : 's'} before publishing:`;
    err.append(t);
    const ul = document.createElement('ul');
    for (const iss of issues) {
      const li = document.createElement('li');
      li.textContent = iss.text;
      ul.append(li);
    }
    err.append(ul);
    body.append(err);
  } else {
    const list = document.createElement('div');
    list.className = 'pipe-summary-grid';
    const addStat = (label, value) => {
      const cell = document.createElement('div');
      cell.className = 'pipe-summary-stat';
      const v = document.createElement('strong');
      v.textContent = value;
      const l = document.createElement('small');
      l.textContent = label;
      cell.append(v, l);
      list.append(cell);
    };
    if (summary.isFirstPublish) {
      addStat('Release', 'First publish');
    } else {
      addStat('Added', String(summary.addedNodes.length));
      addStat('Removed', String(summary.removedNodes.length));
      addStat('Updated', String(summary.changedNodes.length));
      addStat('Wire edits', String(summary.wireChanges));
    }
    body.append(list);

    if (summary.inputChanges.length) {
      const p = document.createElement('p');
      p.className = 'pipe-summary-note';
      p.textContent = `Exposed inputs updated: ${summary.inputChanges.join(', ')}.`;
      body.append(p);
    }

    if (summary.dependencies.length) {
      const depWrap = document.createElement('div');
      depWrap.className = 'pipe-summary-block';
      const t = document.createElement('strong');
      t.textContent = 'Dependencies';
      depWrap.append(t);
      const ul = document.createElement('ul');
      for (const d of summary.dependencies) {
        const li = document.createElement('li');
        li.textContent = `${d.kind === 'pipeline' ? 'Sub-pipeline' : 'Model'}: ${d.name} (${d.status})`;
        ul.append(li);
      }
      depWrap.append(ul);
      body.append(depWrap);
    }

    for (const w of summary.warnings) {
      const warn = document.createElement('p');
      warn.className = 'pipe-summary-warn';
      warn.textContent = w;
      body.append(warn);
    }
  }

  const foot = document.createElement('div');
  foot.className = 'pipe-modal-foot';
  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.className = 'small-btn';
  cancel.textContent = 'Cancel';
  cancel.onclick = close;
  foot.append(cancel);

  const pub = document.createElement('button');
  pub.type = 'button';
  pub.className = 'primary-btn';
  pub.textContent = 'Publish to Studio';
  pub.disabled = !!issues?.length;
  pub.onclick = async () => {
    pub.disabled = true;
    try { await onConfirm?.(); close(); }
    finally { pub.disabled = false; }
  };
  foot.append(pub);
  card.append(foot);

  function close() {
    window.removeEventListener('keydown', onKey, true);
    backdrop.remove();
  }
  function onKey(e) {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
  }
  backdrop.onclick = e => { if (e.target === backdrop) close(); };
  window.addEventListener('keydown', onKey, true);
  parentDialog.append(backdrop);
}

export function renderStarterChainDiagram(parent, chain) {
  const wrap = document.createElement('div');
  wrap.className = 'pipe-starter-diagram';
  chain.forEach((step, idx) => {
    if (idx > 0) {
      const arrow = document.createElement('span');
      arrow.className = 'pipe-starter-arrow';
      arrow.textContent = '→';
      wrap.append(arrow);
    }
    const chip = document.createElement('span');
    chip.className = 'pipe-starter-chip';
    chip.textContent = step;
    wrap.append(chip);
  });
  parent.append(wrap);
}

export function openConflictBanner(host, { deleted = false, onLoadServer, onOverwrite, onDismiss }) {
  host.querySelector('.pipe-conflict-banner')?.remove();
  const bar = document.createElement('div');
  bar.className = 'pipe-conflict-banner';
  bar.setAttribute('role', 'alert');
  const txt = document.createElement('span');
  txt.textContent = deleted
    ? 'Draft conflict: this pipeline was deleted elsewhere.'
    : 'Draft conflict: this pipeline was updated elsewhere.';
  bar.append(txt);
  const mk = (label, fn, cls = 'small-btn') => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = cls;
    b.textContent = label;
    b.onclick = () => { bar.remove(); fn?.(); };
    bar.append(b);
  };
  mk(deleted ? 'Back to Library' : 'Load server copy', onLoadServer);
  mk('Overwrite with mine', onOverwrite, 'small-btn primary-btn');
  mk('Dismiss', onDismiss);
  host.prepend(bar);
}

export function openConfirmDialog(parentDialog, {
  title = 'Confirm action',
  message = '',
  note = '',
  warningTitle = '',
  warningItems = [],
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  danger = false,
  onConfirm,
}) {
  const existing = parentDialog.querySelector('.pipe-modal-backdrop');
  if (existing) existing.remove();

  const backdrop = document.createElement('div');
  backdrop.className = 'pipe-modal-backdrop';
  backdrop.setAttribute('role', 'dialog');
  backdrop.setAttribute('aria-modal', 'true');
  backdrop.setAttribute('aria-label', title);

  const card = document.createElement('div');
  card.className = 'pipe-modal-card';
  backdrop.append(card);

  const head = document.createElement('div');
  head.className = 'pipe-modal-head';
  const h = document.createElement('h3');
  h.textContent = title;
  head.append(h);
  card.append(head);

  const body = document.createElement('div');
  body.className = 'pipe-modal-body';
  if (message) {
    const p = document.createElement('p');
    p.style.margin = '0';
    p.textContent = message;
    body.append(p);
  }
  if (warningItems?.length) {
    const warn = document.createElement('div');
    warn.className = 'pipe-summary-block is-error';
    const strong = document.createElement('strong');
    strong.textContent = warningTitle || 'Referenced by other pipelines:';
    warn.append(strong);
    const ul = document.createElement('ul');
    for (const item of warningItems) {
      const li = document.createElement('li');
      li.textContent = item;
      ul.append(li);
    }
    warn.append(ul);
    body.append(warn);
  }
  if (note) {
    const n = document.createElement('p');
    n.className = 'pipe-summary-note';
    n.textContent = note;
    body.append(n);
  }
  card.append(body);

  const foot = document.createElement('div');
  foot.className = 'pipe-modal-foot';
  const cancel = document.createElement('button');
  cancel.type = 'button';
  cancel.className = 'small-btn';
  cancel.textContent = cancelLabel;
  cancel.onclick = close;
  foot.append(cancel);

  const ok = document.createElement('button');
  ok.type = 'button';
  ok.className = danger ? 'small-btn pipe-btn-danger' : 'primary-btn';
  ok.textContent = confirmLabel;
  ok.onclick = async () => {
    ok.disabled = true;
    try {
      await onConfirm?.();
      close();
    } finally {
      ok.disabled = false;
    }
  };
  foot.append(ok);
  card.append(foot);

  function close() {
    window.removeEventListener('keydown', onKey, true);
    backdrop.remove();
  }
  function onKey(e) {
    if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      close();
    }
  }
  backdrop.onclick = e => { if (e.target === backdrop) close(); };
  window.addEventListener('keydown', onKey, true);
  parentDialog.append(backdrop);
  cancel.focus();
}
