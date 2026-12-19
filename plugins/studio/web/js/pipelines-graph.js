// Pure graph helpers for Studio Pipelines: layout, alignment, diffs, groups, copy/paste, starters.

export const CARD_WIDTH = 224;
export const GRID_SIZE = 16;

export const snapValue = (v, enabled = true) => (enabled ? Math.round(v / GRID_SIZE) * GRID_SIZE : Math.round(v));

export const STARTERS = [
  {
    id: 'blank',
    name: 'Blank canvas',
    desc: 'Build a custom workflow from scratch.',
    chain: ['Start'],
    category: 'blank',
    out: 'any',
  },
  {
    id: 'animate-generated',
    name: 'Animate a generated image',
    desc: 'Generate a scene from text, animate it, then upscale to crisp video.',
    chain: ['Text', 'Image', 'Video', 'Upscale', 'Video'],
    category: 'video',
    out: 'video',
    which: 1,
  },
  {
    id: 'restore-animate-portrait',
    name: 'Restore and animate a portrait',
    desc: 'Restore facial detail in a photo, animate motion, and upscale the clip.',
    chain: ['Portrait', 'Restore', 'Video', 'Upscale', 'Video'],
    category: 'video',
    out: 'video',
    which: 2,
  },
  {
    id: 'generate-larger',
    name: 'Generate a larger image',
    desc: 'Create an image from a prompt and enlarge it with standard upscaling.',
    chain: ['Text', 'Image', 'Upscale', 'Image'],
    category: 'image',
    out: 'image',
    which: 3,
  },
  {
    id: 'edit-enlarge',
    name: 'Edit and enlarge an image',
    desc: 'Edit an existing image with AI instructions and upscale the result.',
    chain: ['Image', 'AI Edit', 'Upscale', 'Image'],
    category: 'image',
    out: 'image',
    which: 4,
  },
  {
    id: 'portrait-enhancement',
    name: 'Portrait enhancement',
    desc: 'Enhance lighting and texture in a portrait, then sharpen with AI upscale.',
    chain: ['Portrait', 'Restore', 'AI Upscale', 'Image'],
    category: 'image',
    out: 'image',
    which: 5,
  },
  {
    id: 'cinematic-scene',
    name: 'Cinematic scene',
    desc: 'Enhance your prompt, generate a widescreen still, animate, and smooth motion.',
    chain: ['Idea', 'Enhance', 'Image', 'Video', 'Smooth'],
    category: 'video',
    out: 'video',
    which: 6,
  },
  {
    id: 'ai-editor',
    name: 'AI editor',
    desc: 'Precision multi-reference AI editing with optional prompt guidance.',
    chain: ['Photo', 'Instruction', 'AI Edit', 'Image'],
    category: 'image',
    out: 'image',
    which: 7,
  },
  {
    id: 'bg-removal',
    name: 'Background removal',
    desc: 'Cut out subjects cleanly into a transparent PNG.',
    chain: ['Photo', 'Cutout', 'Image'],
    category: 'image',
    out: 'image',
    which: 8,
  },
];

export function groupHue(name) {
  return [...String(name || '')].reduce((h, c) => (h * 31 + c.codePointAt(0)) % 360, 0);
}

export function groupBounds(nodes, cardElFn, pad = 22, headH = 38) {
  const byGroup = new Map();
  for (const n of nodes) {
    if (typeof n.group !== 'string' || !n.group.trim()) continue;
    if (!byGroup.has(n.group)) byGroup.set(n.group, []);
    byGroup.get(n.group).push(n);
  }
  const out = [];
  for (const [name, members] of byGroup) {
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const n of members) {
      const el = cardElFn?.(n.id);
      const w = el?.offsetWidth || CARD_WIDTH;
      const h = el?.offsetHeight || 160;
      minX = Math.min(minX, n.x);
      minY = Math.min(minY, n.y);
      maxX = Math.max(maxX, n.x + w);
      maxY = Math.max(maxY, n.y + h);
    }
    out.push({
      name,
      members,
      hue: groupHue(name),
      x: minX - pad,
      y: minY - pad - headH,
      w: Math.max(220, maxX - minX + pad * 2),
      h: Math.max(110, maxY - minY + pad * 2 + headH),
    });
  }
  return out;
}

export function tidyLayout(graph, nodeHeightFn = () => 180) {
  if (!graph.nodes.length) return;
  const byId = new Map(graph.nodes.map(n => [n.id, n]));
  const depth = new Map();
  const visiting = new Set();
  function level(n) {
    if (depth.has(n.id)) return depth.get(n.id);
    if (visiting.has(n.id)) return 0;
    visiting.add(n.id);
    const parents = Object.values(n.links || {}).map(id => byId.get(id)).filter(Boolean);
    const d = parents.length ? Math.max(...parents.map(level)) + 1 : 0;
    visiting.delete(n.id);
    depth.set(n.id, d);
    return d;
  }
  for (const n of graph.nodes) level(n);
  const maxCol = Math.max(0, ...depth.values());
  for (const n of graph.nodes) if (n.type.startsWith('out.')) depth.set(n.id, maxCol);
  const cols = new Map();
  for (const n of graph.nodes) {
    const c = depth.get(n.id) || 0;
    if (!cols.has(c)) cols.set(c, []);
    cols.get(c).push(n);
  }
  const colGap = 290;
  const rowGap = 36;
  for (const [c, list] of [...cols.entries()].sort((a, b) => a[0] - b[0])) {
    list.sort((a, b) => a.y - b.y || a.x - b.x);
    let y = 0;
    for (const n of list) {
      n.x = snapValue(c * colGap);
      n.y = snapValue(y);
      y += Math.max(120, nodeHeightFn(n.id)) + rowGap;
    }
  }
}

export function alignNodes(nodes, mode, sizeFn) {
  if (nodes.length < 2) return;
  const rects = nodes.map(n => {
    const s = sizeFn(n.id);
    return { n, x: n.x, y: n.y, w: s.w || CARD_WIDTH, h: s.h || 140 };
  });
  if (mode === 'left') {
    const t = Math.min(...rects.map(r => r.x));
    rects.forEach(r => { r.n.x = snapValue(t); });
  } else if (mode === 'center') {
    const t = rects.reduce((s, r) => s + r.x + r.w / 2, 0) / rects.length;
    rects.forEach(r => { r.n.x = snapValue(t - r.w / 2); });
  } else if (mode === 'right') {
    const t = Math.max(...rects.map(r => r.x + r.w));
    rects.forEach(r => { r.n.x = snapValue(t - r.w); });
  } else if (mode === 'top') {
    const t = Math.min(...rects.map(r => r.y));
    rects.forEach(r => { r.n.y = snapValue(t); });
  } else if (mode === 'middle') {
    const t = rects.reduce((s, r) => s + r.y + r.h / 2, 0) / rects.length;
    rects.forEach(r => { r.n.y = snapValue(t - r.h / 2); });
  } else if (mode === 'bottom') {
    const t = Math.max(...rects.map(r => r.y + r.h));
    rects.forEach(r => { r.n.y = snapValue(t - r.h); });
  }
}

export function distributeNodes(nodes, axis) {
  if (nodes.length < 3) return;
  const sorted = [...nodes].sort((a, b) => a[axis] - b[axis]);
  const lo = sorted[0][axis];
  const hi = sorted[sorted.length - 1][axis];
  const step = (hi - lo) / (sorted.length - 1);
  sorted.forEach((n, i) => { n[axis] = snapValue(lo + step * i); });
}

export function remapNodes(nodes, uidFn, dx = 40, dy = 60) {
  const idMap = new Map(nodes.map(n => [n.id, uidFn()]));
  const copies = nodes.map(raw => {
    const n = structuredClone(raw);
    n.id = idMap.get(raw.id);
    n.x = snapValue((n.x || 0) + dx);
    n.y = snapValue((n.y || 0) + dy);
    const nextLinks = {};
    for (const [k, src] of Object.entries(n.links || {})) {
      if (idMap.has(src)) nextLinks[k] = idMap.get(src);
    }
    n.links = nextLinks;
    if (n.show_if && idMap.has(n.show_if)) n.show_if = idMap.get(n.show_if);
    return n;
  });
  return copies;
}

export function diffPipeline(draft, published, records, models) {
  const summary = {
    isFirstPublish: !published,
    addedNodes: [],
    removedNodes: [],
    changedNodes: [],
    wireChanges: 0,
    inputChanges: [],
    dependencies: [],
    warnings: [],
  };
  const dNodes = draft?.nodes || [];
  const pNodes = published?.nodes || [];
  const dById = new Map(dNodes.map(n => [n.id, n]));
  const pById = new Map(pNodes.map(n => [n.id, n]));
  const mById = new Map((models || []).map(m => [m.model_type, m]));
  const rById = new Map((records || []).map(r => [r.id, r]));

  for (const n of dNodes) {
    if (!pById.has(n.id)) summary.addedNodes.push(n.label || n.type);
    else {
      const old = pById.get(n.id);
      if (JSON.stringify(old.links || {}) !== JSON.stringify(n.links || {})) summary.wireChanges++;
      const changedLocal = JSON.stringify(old.local || {}) !== JSON.stringify(n.local || {}) ||
        old.label !== n.label || old.type !== n.type || old.required !== n.required ||
        old.section !== n.section || old.help !== n.help || old.show_if !== n.show_if;
      if (changedLocal) summary.changedNodes.push(n.label || n.type);
      if (n.type.startsWith('input.') && (old.label !== n.label || old.required !== n.required || old.type !== n.type)) {
        summary.inputChanges.push(n.label || n.id);
      }
    }
    if (n.local?.model_type) {
      const m = mById.get(n.local.model_type);
      const status = m?.availability?.status || 'unknown';
      if (!summary.dependencies.some(d => d.id === n.local.model_type)) {
        summary.dependencies.push({ kind: 'model', id: n.local.model_type, name: m?.name || n.local.model_type, status });
      }
      if (status === 'missing' || status === 'partial') {
        summary.warnings.push(`${m?.name || n.local.model_type} (${status}) may need a download before running.`);
      }
    }
    if (n.type === 'pipeline' && n.local?.pipeline_id) {
      const child = rById.get(n.local.pipeline_id);
      summary.dependencies.push({
        kind: 'pipeline',
        id: n.local.pipeline_id,
        name: child?.published?.name || child?.draft?.name || n.local.pipeline_id,
        status: child?.published ? (n.local.child_revision && n.local.child_revision !== child.revision ? 'outdated' : 'ready') : 'missing',
      });
    }
  }
  for (const n of pNodes) {
    if (!dById.has(n.id)) summary.removedNodes.push(n.label || n.type);
  }
  return summary;
}

export function bezierPath(x1, y1, x2, y2) {
  const dist = Math.abs(x2 - x1);
  const bend = Math.max(36, Math.min(130, dist * 0.5));
  const c1x = x1 + (x2 >= x1 ? bend : Math.max(60, bend));
  const c2x = x2 - (x2 >= x1 ? bend : Math.max(60, bend));
  return `M${x1} ${y1} C${c1x} ${y1} ${c2x} ${y2} ${x2} ${y2}`;
}
