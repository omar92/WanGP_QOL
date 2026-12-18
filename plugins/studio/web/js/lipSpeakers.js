// Speaker metadata, migration, anchor storage, and multi-speaker export helpers.

export const SPEAKER_COLORS = [
  '#14b8a6',
  '#f59e0b',
  '#6366f1',
  '#ec4899',
  '#10b981',
  '#f97316',
  '#0ea5e9',
  '#a855f7',
];

export const UNASSIGNED_COLOR = '#94a3b8';

let speakerSeq = 1;

export function syncSpeakerSeq(list) {
  for (const d of list || []) {
    for (const s of d?.speakers || []) {
      const m = typeof s?.id === 'string' && /^spk-(\d+)$/.exec(s.id);
      if (m) speakerSeq = Math.max(speakerSeq, Number(m[1]));
    }
  }
}

function nextSpeakerId(draft, drafts = []) {
  const used = new Set();
  for (const d of drafts || []) {
    for (const s of d?.speakers || []) if (s?.id) used.add(s.id);
  }
  for (const s of draft?.speakers || []) if (s?.id) used.add(s.id);
  let id;
  do {
    id = 'spk-' + (++speakerSeq);
  } while (used.has(id));
  return id;
}

export function cloneAnchor(anchor) {
  if (!anchor || !Array.isArray(anchor.box)) return null;
  return {at_ms: Number(anchor.at_ms) || 0, box: [...anchor.box]};
}

export function speakerAnchor(speaker) {
  return speaker?.anchors?.[0] || null;
}

export function setSpeakerAnchor(speaker, anchor) {
  if (!speaker) return;
  const copy = cloneAnchor(anchor);
  speaker.anchors = copy ? [copy] : [];
}

export function cloneSpeakers(speakers) {
  return (speakers || []).map(s => ({
    id: s.id,
    name: s.name,
    color: s.color,
    anchors: (s.anchors || []).map(cloneAnchor).filter(Boolean),
    voice_reference: s.voice_reference ? {name: s.voice_reference.name, path: s.voice_reference.path} : null,
    muted: !!s.muted,
    visible: s.visible !== false,
  }));
}

export function speakerById(draft, id) {
  if (!id || !draft?.speakers) return null;
  return draft.speakers.find(s => s.id === id) || null;
}

export function activeSpeaker(draft) {
  if (!draft?.speakers?.length) return null;
  return speakerById(draft, draft.activeSpeakerId) || draft.speakers[0];
}

export function nextSpeakerColor(speakers) {
  const used = new Set((speakers || []).map(s => s.color));
  return SPEAKER_COLORS.find(c => !used.has(c)) || SPEAKER_COLORS[(speakers || []).length % SPEAKER_COLORS.length];
}

export function ensureDraftSpeakers(draft, drafts = []) {
  if (!draft) return;
  syncSpeakerSeq([draft, ...(drafts || [])]);
  const legacyAnchor = cloneAnchor(draft.speaker);
  if (!Array.isArray(draft.speakers) || !draft.speakers.length) {
    const firstId = 'spk-1';
    draft.speakers = [{
      id: firstId,
      name: 'Speaker 1',
      color: SPEAKER_COLORS[0],
      anchors: legacyAnchor ? [legacyAnchor] : [],
      voice_reference: null,
      muted: false,
      visible: true,
    }];
    draft.activeSpeakerId = firstId;
  } else {
    const seen = new Set();
    draft.speakers = draft.speakers.map((raw, idx) => {
      let id = typeof raw?.id === 'string' && raw.id.trim() ? raw.id.trim() : '';
      if (!id || seen.has(id)) id = nextSpeakerId(draft, drafts);
      seen.add(id);
      const anchors = Array.isArray(raw?.anchors)
        ? raw.anchors.map(cloneAnchor).filter(Boolean)
        : (idx === 0 && legacyAnchor ? [legacyAnchor] : []);
      return {
        id,
        name: String(raw?.name || '').trim() || ('Speaker ' + (idx + 1)),
        color: raw?.color || SPEAKER_COLORS[idx % SPEAKER_COLORS.length],
        anchors,
        voice_reference: raw?.voice_reference?.path
          ? {name: String(raw.voice_reference.name || raw.voice_reference.path), path: String(raw.voice_reference.path)}
          : null,
        muted: !!raw?.muted,
        visible: raw?.visible !== false,
      };
    });
    if (!speakerById(draft, draft.activeSpeakerId)) {
      draft.activeSpeakerId = draft.speakers[0].id;
    }
  }
  const validIds = new Set(draft.speakers.map(s => s.id));
  for (const row of draft.rows || []) {
    if (row.speaker_id === undefined) {
      row.speaker_id = draft.speakers[0].id;
    } else if (row.speaker_id !== null && !validIds.has(row.speaker_id)) {
      row.speaker_id = null;
    }
  }
}

export function createSpeaker(draft, drafts = [], customName = '') {
  ensureDraftSpeakers(draft, drafts);
  const id = nextSpeakerId(draft, drafts);
  const num = draft.speakers.length + 1;
  const spk = {
    id,
    name: String(customName || '').trim() || ('Speaker ' + num),
    color: nextSpeakerColor(draft.speakers),
    anchors: [],
    voice_reference: null,
    muted: false,
    visible: true,
  };
  draft.speakers.push(spk);
  draft.activeSpeakerId = spk.id;
  return spk;
}

export function cueCountBySpeaker(rows) {
  const bySpeaker = new Map();
  let unassigned = 0;
  for (const row of rows || []) {
    if (row.speaker_id) {
      bySpeaker.set(row.speaker_id, (bySpeaker.get(row.speaker_id) || 0) + 1);
    } else {
      unassigned++;
    }
  }
  return {total: (rows || []).length, unassigned, bySpeaker};
}

export function formatSpeakerExport(rows, speakers, kind, {
  includeSpeakers = false,
  scope = 'all',
  activeSpeakerId = null,
  stamp,
} = {}) {
  const names = new Map((speakers || []).map(s => [s.id, s.name]));
  const filtered = (rows || []).filter(r => {
    if (scope === 'selected') return r.speaker_id === activeSpeakerId;
    if (scope === 'unassigned') return !r.speaker_id;
    return true;
  });
  if (kind === 'json') {
    return JSON.stringify({
      speakers: (speakers || []).map(s => ({id: s.id, name: s.name, color: s.color, muted: !!s.muted})),
      cues: filtered.map(r => ({
        id: r.id,
        start_ms: r.start_ms,
        end_ms: r.end_ms,
        speaker_id: r.speaker_id ?? null,
        speaker: r.speaker_id ? (names.get(r.speaker_id) || 'Unknown') : 'Unassigned',
        text: r.text.trim(),
        timing_source: r.timing_source || 'estimated',
      })),
    }, null, 2);
  }
  const labelFor = row => {
    if (!includeSpeakers) return '';
    const who = row.speaker_id ? (names.get(row.speaker_id) || 'Unknown') : 'Unassigned';
    return who + ': ';
  };
  if (kind === 'srt') {
    return filtered.map((r, i) =>
      (i + 1) + '\n' + stamp(r.start_ms) + ' --> ' + stamp(r.end_ms) + '\n'
      + labelFor(r) + r.text.trim().replace(/\n{2,}/g, '\n'),
    ).join('\n\n');
  }
  return filtered.map(r => labelFor(r) + r.text.trim()).join('\n');
}
