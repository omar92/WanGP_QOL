// Canvas overlay UI helpers: context menus, quick-add / compatible-node search, floating toolbar, minimap.
import { svgIcon } from './pipelines-icons.js';

let activePopover = null;

export function closeCanvasPopover() {
  if (!activePopover) return;
  activePopover.cleanup?.();
  activePopover.el?.remove();
  activePopover = null;
}

function positionPopover(el, host, x, y) {
  const rect = host.getBoundingClientRect();
  let left = x - rect.left;
  let top = y - rect.top;
  host.append(el);
  const pr = el.getBoundingClientRect();
  if (left + pr.width > rect.width - 8) left = Math.max(8, rect.width - pr.width - 8);
  if (top + pr.height > rect.height - 8) top = Math.max(8, rect.height - pr.height - 8);
  el.style.left = Math.max(8, left) + 'px';
  el.style.top = Math.max(8, top) + 'px';
}

export function openContextMenu(host, clientX, clientY, items) {
  closeCanvasPopover();
  const menu = document.createElement('div');
  menu.className = 'pipe-popover pipe-context-menu';
  menu.setAttribute('role', 'menu');
  for (const item of items) {
    if (item === '-') {
      const hr = document.createElement('div');
      hr.className = 'pipe-menu-sep';
      menu.append(hr);
      continue;
    }
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'pipe-menu-item' + (item.danger ? ' is-danger' : '');
    b.setAttribute('role', 'menuitem');
    b.disabled = !!item.disabled;
    if (item.icon) b.append(svgIcon(item.icon, 14));
    const lbl = document.createElement('span');
    lbl.textContent = item.label;
    b.append(lbl);
    if (item.shortcut) {
      const k = document.createElement('kbd');
      k.textContent = item.shortcut;
      b.append(k);
    }
    b.onclick = e => {
      e.stopPropagation();
      closeCanvasPopover();
      item.action?.();
    };
    menu.append(b);
  }
  positionPopover(menu, host, clientX, clientY);
  const onDown = e => { if (!menu.contains(e.target)) closeCanvasPopover(); };
  const onKey = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closeCanvasPopover(); } };
  setTimeout(() => {
    window.addEventListener('pointerdown', onDown, true);
    window.addEventListener('keydown', onKey, true);
  }, 0);
  activePopover = {
    el: menu,
    cleanup: () => {
      window.removeEventListener('pointerdown', onDown, true);
      window.removeEventListener('keydown', onKey, true);
    },
  };
  menu.querySelector('button:not(:disabled)')?.focus();
}

export function openQuickAddMenu(host, clientX, clientY, { heading = 'Add node', placeholder = 'Search nodes…', items = [], onPick }) {
  closeCanvasPopover();
  const pop = document.createElement('div');
  pop.className = 'pipe-popover pipe-quick-add';
  pop.setAttribute('role', 'dialog');
  pop.setAttribute('aria-label', heading);

  const head = document.createElement('div');
  head.className = 'pipe-qa-head';
  head.textContent = heading;
  pop.append(head);

  const search = document.createElement('input');
  search.type = 'search';
  search.placeholder = placeholder;
  search.className = 'pipe-qa-search';
  pop.append(search);

  const list = document.createElement('div');
  list.className = 'pipe-qa-list';
  pop.append(list);

  let visible = [];
  let cursor = 0;

  function render() {
    list.replaceChildren();
    const q = search.value.trim().toLowerCase();
    visible = items.filter(it => !q || `${it.label} ${it.group || ''} ${it.hint || ''}`.toLowerCase().includes(q));
    cursor = Math.min(cursor, Math.max(0, visible.length - 1));
    if (!visible.length) {
      const empty = document.createElement('div');
      empty.className = 'pipe-qa-empty';
      empty.textContent = 'No matching nodes';
      list.append(empty);
      return;
    }
    visible.forEach((it, idx) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'pipe-menu-item pipe-qa-item' + (idx === cursor ? ' is-active' : '');
      if (it.icon) b.append(svgIcon(it.icon, 14));
      const info = document.createElement('span');
      info.className = 'pipe-qa-meta';
      const title = document.createElement('strong');
      title.textContent = it.label;
      info.append(title);
      if (it.hint) {
        const sub = document.createElement('small');
        sub.textContent = it.hint;
        info.append(sub);
      }
      b.append(info);
      b.onmouseenter = () => { cursor = idx; list.querySelectorAll('.pipe-qa-item').forEach((el, i) => el.classList.toggle('is-active', i === cursor)); };
      b.onclick = e => {
        e.stopPropagation();
        closeCanvasPopover();
        onPick?.(it);
      };
      list.append(b);
    });
  }

  search.oninput = () => { cursor = 0; render(); };
  search.onkeydown = e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); cursor = Math.min(visible.length - 1, cursor + 1); render(); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); cursor = Math.max(0, cursor - 1); render(); }
    else if (e.key === 'Enter' && visible[cursor]) {
      e.preventDefault();
      e.stopPropagation();
      const chosen = visible[cursor];
      closeCanvasPopover();
      onPick?.(chosen);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      e.stopPropagation();
      closeCanvasPopover();
    }
  };

  render();
  positionPopover(pop, host, clientX, clientY);
  const onDown = e => { if (!pop.contains(e.target)) closeCanvasPopover(); };
  setTimeout(() => window.addEventListener('pointerdown', onDown, true), 0);
  activePopover = {
    el: pop,
    cleanup: () => window.removeEventListener('pointerdown', onDown, true),
  };
  search.focus();
}

export function renderMinimap(host, graph, stage, zoom, pan, selectedIds, onJump) {
  if (!host) return;
  host.replaceChildren();
  const nodes = graph?.nodes || [];
  if (!nodes.length) return;
  const W = host.clientWidth || 176;
  const H = host.clientHeight || 112;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const n of nodes) {
    minX = Math.min(minX, n.x);
    minY = Math.min(minY, n.y);
    maxX = Math.max(maxX, n.x + 224);
    maxY = Math.max(maxY, n.y + 150);
  }
  const pad = 60;
  minX -= pad; minY -= pad; maxX += pad; maxY += pad;
  const spanX = Math.max(400, maxX - minX);
  const spanY = Math.max(260, maxY - minY);
  const s = Math.min(W / spanX, H / spanY);
  const ox = (W - spanX * s) / 2;
  const oy = (H - spanY * s) / 2;

  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('width', String(W));
  svg.setAttribute('height', String(H));

  for (const n of nodes) {
    const r = document.createElementNS(ns, 'rect');
    r.setAttribute('x', String(ox + (n.x - minX) * s));
    r.setAttribute('y', String(oy + (n.y - minY) * s));
    r.setAttribute('width', String(Math.max(6, 224 * s)));
    r.setAttribute('height', String(Math.max(4, 120 * s)));
    r.setAttribute('rx', '2');
    r.setAttribute('class', selectedIds?.has(n.id) ? 'pipe-mm-node is-sel' : 'pipe-mm-node');
    svg.append(r);
  }

  // Viewport frame
  const vx = (-pan[0]) / zoom;
  const vy = (-pan[1]) / zoom;
  const vw = (stage?.clientWidth || 800) / zoom;
  const vh = (stage?.clientHeight || 500) / zoom;
  const vp = document.createElementNS(ns, 'rect');
  vp.setAttribute('x', String(ox + (vx - minX) * s));
  vp.setAttribute('y', String(oy + (vy - minY) * s));
  vp.setAttribute('width', String(Math.max(8, vw * s)));
  vp.setAttribute('height', String(Math.max(6, vh * s)));
  vp.setAttribute('rx', '2');
  vp.setAttribute('class', 'pipe-mm-vp');
  svg.append(vp);

  const jump = e => {
    const rect = host.getBoundingClientRect();
    const gx = (e.clientX - rect.left - ox) / s + minX;
    const gy = (e.clientY - rect.top - oy) / s + minY;
    onJump?.(gx, gy);
  };
  host.onpointerdown = e => {
    e.stopPropagation();
    jump(e);
    const onMove = m => jump(m);
    const onUp = () => { window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp); };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };
  host.append(svg);
}
