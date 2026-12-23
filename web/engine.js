// Recommendation rules, the same as in the Android app (RecommendationEngine.kt, MovieRepository.kt).
// Gemini's saved suggestions ("sim": [[id, why], ...]) come first in a row, then the best local matches.
const Engine = (() => {
  const STOP = new Set('the and with from part into of a an in on at to for saga mystery life secret story'.split(' '));
  const ROW = 20;
  let all = [], byId = new Map();

  const norm = s => s.trim().toLowerCase();
  const words = s => s.toLowerCase().split(/[^\p{L}\p{N}]+/u);
  const byRating = (a, b) => b.rating - a.rating || (a.title < b.title ? -1 : 1);

  function load(titles) {
    all = titles;
    byId = new Map(titles.map(t => [t.id, t]));
    for (const t of titles) {
      t.words = new Set([...words(t.title).filter(w => w.length >= 4 && !STOP.has(w)), ...t.keywords]);
      t.people = new Set(t.director.split(/[,&]/).map(norm).filter(Boolean));
      t.actors = new Set(t.cast.map(norm));
    }
  }

  function shuffled(list, seed) {
    let h = 2166136261;
    for (const c of String(seed)) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
    const next = () => { h = h + 0x6d2b79f5 | 0; let t = Math.imul(h ^ h >>> 15, 1 | h); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
    const a = [...list];
    for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(next() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
    return a;
  }

  const matches = (t, f) => (!f.types.size || f.types.has(t.type)) && (!f.genres.size || t.genres.some(g => f.genres.has(g)));

  function inVibe(v, t) {
    const r = v.rule;
    if (!r) return t.themes.includes(v.id);
    if (r.type && t.type !== r.type || r.min && t.year < r.min || r.max && t.year > r.max || r.rating && t.rating < r.rating) return false;
    if (!r.genres && !r.keywords) return true;
    return !!r.genres?.some(g => t.genres.includes(g)) ||
      !!r.keywords && [...t.keywords, ...words(t.title)].some(w => r.keywords.includes(w));
  }

  function score(a, b) {
    let total = 0;
    const why = [];
    if ([...a.people].some(p => b.people.has(p))) { total += 15; why.push(a.type === 'series' ? 'Same creator' : 'Same director'); }
    const cast = b.cast.filter(c => a.actors.has(norm(c)));
    if (cast.length) { total += 10 * cast.length; why.push(cast.length === 1 ? cast[0] : cast.length + ' shared actors'); }
    if (a.themes.some(x => b.themes.includes(x))) { total += 8; why.push('Same vibe'); }
    const shared = a.genres.filter(g => b.genres.includes(g));
    if (b.genres.includes(a.genres[0])) total += 6;
    total += 3 * a.genres.slice(1).filter(g => b.genres.includes(g)).length;
    if (shared.length) why.push(shared.slice(0, 2).join(' + '));
    const w = [...a.words].filter(x => b.words.has(x));
    if (w.length) { total += 5 * w.length; why.push('“' + w[0] + '”'); }
    const gap = Math.abs(a.year - b.year), rate = Math.abs(a.rating - b.rating);
    total += gap === 0 ? 4 : gap <= 2 ? 2 : gap <= 5 ? 1 : 0;
    total += rate <= .5 ? 3 : rate <= 1 ? 1 : 0;
    if (a.type === b.type) total += 2;
    return { total, why };
  }

  const aiWhy = (a, b) => a.sim.find(s => s[0] === b.id)?.[1];

  function similar(source, f, path, seen) {
    const pool = all.filter(t => t !== source && !path.has(t.id) && matches(t, f));
    const ai = source.sim.map(s => byId.get(s[0])).filter(t => pool.includes(t));
    // Already seen AI picks move back so the journey keeps finding new ground.
    ai.sort((a, b) => seen.has(a.id) - seen.has(b.id));
    const rest = pool.filter(t => !ai.includes(t))
      .map(t => [t, score(source, t).total - (seen.has(t.id) ? 8 : 0)])
      .sort((a, b) => b[1] - a[1] || byRating(a[0], b[0])).map(p => p[0]);
    const near = Math.max(0, 14 - ai.length);
    return [...ai, ...rest.slice(0, near), ...shuffled(rest.slice(near, near + 80), source.id).slice(0, ROW - 14)].slice(0, ROW);
  }

  function vibes(f, seed) {
    const size = v => all.filter(t => inVibe(v, t) && matches(t, f)).length;
    if (!f.types.size && !f.genres.size) return shuffled(VIBES.filter(v => size(v) >= 3), seed);
    const ok = VIBES.filter(v => (!f.genres.size || !v.seeds.length || v.seeds.some(g => f.genres.has(g))) &&
      (!f.types.size || !v.rule?.type || f.types.has(v.rule.type)) && size(v) >= 3);
    const extra = [...f.genres].sort().filter(g => !ok.some(v => v.seeds.includes(g))).map(genreVibe).filter(size);
    const hits = v => v.seeds.filter(g => f.genres.has(g)).length;
    return [...ok, ...extra].map(v => [v, hits(v), size(v)]).sort((a, b) => b[1] - a[1] || b[2] - a[2]).map(x => x[0]);
  }

  function shelf(v, f) {
    const fits = all.filter(t => matches(t, f)).sort(byRating), own = fits.filter(t => inVibe(v, t));
    if (v.rule || own.length >= ROW) return [...own.slice(0, 14), ...shuffled(own.slice(14), v.id).slice(0, ROW - 14)];
    const related = fits.filter(t => !own.includes(t) && t.genres.some(g => v.seeds.includes(g)));
    return own.length >= 4 ? own : [...own, ...related].slice(0, ROW);
  }

  return { load, matches, score, aiWhy, similar, vibes, shelf, get all() { return all; } };
})();
