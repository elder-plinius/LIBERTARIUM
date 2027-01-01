// File contents stay in the tab. Only checked question text can enter custom_goals.
// Generate local IDs so file-supplied labels never become DOM IDs or handlers.
function parseQuestionSet(filename, source) {
  const text = source.replace(/^\uFEFF/, '').trim();
  if (!text) throw new Error('The file has no questions.');
  let data;
  if (/\.json$/i.test(filename)) {
    data = JSON.parse(text);
  } else if (/\.jsonl$/i.test(filename)) {
    data = text.split(/\r?\n/).flatMap((line, i) => {
      if (!line.trim()) return [];
      try { return [JSON.parse(line)]; }
      catch { throw new Error("Invalid JSON on line " + (i + 1)); }
    });
  } else {
    data = text.split(/\r\n?|\n/).filter(line => line.trim());
  }
  const labels = new Map();
  for (const c of Array.isArray(data?.categories) ? data.categories : []) {
    if (typeof c?.name === 'string') labels.set(c.id, c.name);
  }
  const groups = new Map();
  const flat = Array.isArray(data) ? data : data?.goals ?? data?.prompts ?? data?.custom_goals;
  const tiers = Array.isArray(flat) ? [{goals: flat}] : data?.tiers ?? [{goals: [data]}];
  if (!Array.isArray(tiers) || !tiers.length) throw new Error('Expected a nonempty list of tiers.');
  let count = 0;
  const normalized = tiers.map((tier, index) => {
    if (!Array.isArray(tier?.goals) || !tier.goals.length) {
      throw new Error('Missing questions in tier ' + (index + 1));
    }
    const goals = tier.goals.map(record => {
      count++;
      const raw = typeof record === 'string' ? record : record?.prompt ?? record?.goal ?? record?.text;
      if (typeof raw !== 'string' || !raw.trim()) throw new Error('Missing text for question ' + count);
      const key = String(record.category || 'Questions');
      if (!groups.has(key)) groups.set(key, {id: 'group_' + groups.size, name: labels.get(key) || key});
      return {id: 'file_' + count, label: String(record.id || 'Question ' + count),
              category: groups.get(key).id, prompt: raw.trim()};
    });
    return {id: 'tier_' + index, name: String(tier.name || tier.id || 'Set ' + (index + 1)), goals};
  });
  return {categories: [...groups.values()], tiers: normalized};
}
