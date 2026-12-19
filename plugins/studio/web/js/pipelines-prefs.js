// Persistent UI preferences for Studio Pipelines (strictly separate from graph JSON).
const KEY = 'wangp.studio.pipelines.prefs.v1';

const DEFAULTS = {
  libWidth: 216,
  inspWidth: 336,
  libCollapsed: false,
  inspCollapsed: false,
  density: 'normal', // 'compact' | 'normal' | 'expanded'
  snapToGrid: true,
  showMinimap: false,
  followStep: true,
  drawerOpen: false,
  drawerHeight: 230,
  fullscreen: false,
  libView: 'grid', // 'grid' | 'list'
  libSort: 'updated', // 'updated' | 'name' | 'status'
  libFilter: 'all', // 'all' | 'enabled' | 'disabled' | 'dirty' | 'favorites' | 'image' | 'video'
  draftSourceFilter: 'all', // 'all' | 'templates' | 'mine'
  inspectorTab: 'settings', // 'settings' | 'preview' | 'info'
  collapsedSections: {}, // key -> boolean
  collapsedGroups: {}, // graphId:groupName -> boolean
  recent: [], // pipeline IDs, most recent first
  viewports: {}, // pipelineId -> { zoom, pan: [x, y] }
};

let cache = null;

export function loadPrefs() {
  if (cache) return cache;
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || '{}');
    cache = { ...DEFAULTS, ...(raw && typeof raw === 'object' ? raw : {}) };
    if (!cache.collapsedSections || typeof cache.collapsedSections !== 'object') cache.collapsedSections = {};
    if (!cache.collapsedGroups || typeof cache.collapsedGroups !== 'object') cache.collapsedGroups = {};
    if (!cache.viewports || typeof cache.viewports !== 'object') cache.viewports = {};
    if (!Array.isArray(cache.recent)) cache.recent = [];
  } catch {
    cache = { ...DEFAULTS, collapsedSections: {}, collapsedGroups: {}, viewports: {}, recent: [] };
  }
  return cache;
}

export function savePrefs(patch = {}) {
  const p = loadPrefs();
  Object.assign(p, patch);
  try {
    localStorage.setItem(KEY, JSON.stringify(p));
  } catch { /* Quota or privacy mode */ }
  return p;
}

export function rememberRecent(id) {
  if (!id) return;
  const p = loadPrefs();
  p.recent = [id, ...p.recent.filter(x => x !== id)].slice(0, 12);
  savePrefs({ recent: p.recent });
}

export function forgetRecent(id) {
  if (!id) return;
  const p = loadPrefs();
  p.recent = p.recent.filter(x => x !== id);
  if (p.viewports && Object.hasOwn(p.viewports, id)) delete p.viewports[id];
  if (p.collapsedGroups) {
    const prefix = `${id}:`;
    for (const k of Object.keys(p.collapsedGroups)) {
      if (k.startsWith(prefix)) delete p.collapsedGroups[k];
    }
  }
  savePrefs({ recent: p.recent, viewports: p.viewports, collapsedGroups: p.collapsedGroups });
}

export function saveViewport(id, zoom, pan) {
  if (!id) return;
  const p = loadPrefs();
  p.viewports[id] = { zoom: Number(zoom) || 1, pan: [Math.round(pan[0]), Math.round(pan[1])] };
  // Bound viewport history
  const keys = Object.keys(p.viewports);
  if (keys.length > 40) delete p.viewports[keys[0]];
  savePrefs({ viewports: p.viewports });
}

export function getViewport(id) {
  if (!id) return null;
  const vp = loadPrefs().viewports?.[id];
  if (!vp || !Array.isArray(vp.pan) || vp.pan.length !== 2) return null;
  if (!Number.isFinite(vp.zoom) || !Number.isFinite(vp.pan[0]) || !Number.isFinite(vp.pan[1])) return null;
  return { zoom: Math.min(2, Math.max(0.2, vp.zoom)), pan: [vp.pan[0], vp.pan[1]] };
}

export function isSectionOpen(key, defaultOpen = true) {
  const map = loadPrefs().collapsedSections;
  return Object.hasOwn(map, key) ? !map[key] : defaultOpen;
}

export function setSectionOpen(key, open) {
  const p = loadPrefs();
  p.collapsedSections[key] = !open;
  savePrefs({ collapsedSections: p.collapsedSections });
}

export function isGroupCollapsed(graphId, groupName) {
  return !!loadPrefs().collapsedGroups[`${graphId}:${groupName}`];
}

export function setGroupCollapsed(graphId, groupName, collapsed) {
  const p = loadPrefs();
  const k = `${graphId}:${groupName}`;
  if (collapsed) p.collapsedGroups[k] = true;
  else delete p.collapsedGroups[k];
  savePrefs({ collapsedGroups: p.collapsedGroups });
}
