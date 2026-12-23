{
const $ = id => document.getElementById(id);
const stage = $('stage'), panel = $('panel'), curtain = $('curtain');
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const seed = Date.now(), seen = new Set();
const filters = { types: new Set(), genres: new Set() };
try { const f = JSON.parse(localStorage.cinecascade); f.types.forEach(x => filters.types.add(x)); f.genres.forEach(x => filters.genres.add(x)); } catch { }

const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
const grad = c => `linear-gradient(145deg,${c[1]},${c[0]})`;
const typeName = t => t.type === 'series' ? 'Series' : 'Movie';
const colorOf = t => (VIBES.find(v => v.id === t.themes[0]) || VIBES.find(v => v.seeds.includes(t.genres[0])) || VIBES[0]).colors;

// ---- Posters arrive in packs of a dozen; a pack is fetched the first time one of its titles is near ----
const packs = new Map(), urls = new Map();
function pack(n) {
  if (!packs.has(n)) packs.set(n, fetch(`posters/${n}.json`).then(r => { if (!r.ok) throw 0; return r.json(); }).then(list => {
    for (const [id, data] of list) urls.set(id, URL.createObjectURL(new Blob([Uint8Array.from(atob(data), c => c.charCodeAt(0))], { type: 'image/webp' })));
  }).catch(() => { setTimeout(() => packs.delete(n), 5000); }));
  return packs.get(n);
}
async function show(img, item) {
  if (!urls.has(item.id)) await pack(item.pack);
  if (urls.has(item.id)) img.src = urls.get(item.id);
}
const wanted = new WeakMap();
const near = new IntersectionObserver(list => list.forEach(e => {
  if (e.isIntersecting) { near.unobserve(e.target); show(...wanted.get(e.target)); }
}), { root: stage, rootMargin: '40px 120px' });

// ---- Cascade: levels[active] is the big row, the one above is history, the one below a preview ----
let levels = [], active = 0;
const current = () => levels[active];
const chosen = l => l.items[l.index];
const makeRoot = () => ({ root: true, items: Engine.vibes(filters, seed), index: 0 });
function childOf(level, depth) {
  const parent = chosen(level);
  const path = new Set(levels.slice(1, depth + 1).map(l => chosen(l).id));
  const items = level.root ? Engine.shelf(parent, filters) : Engine.similar(parent, filters, path, seen);
  return items.length ? { parent, items, index: 0 } : null;
}

// ---- Geometry: every value is interpolated between the slots, so rows glide and resize together ----
let W = 0, slots = [];
function measure() {
  W = stage.clientWidth;
  const H = stage.clientHeight, k = Math.min(1.45, Math.max(.6, H / 520)), x = Math.max(0, H - 520 * k);
  const s = (top, w, h, gap, r, alpha, d, b, focus) => ({ top, w: w * k, h: h * k, gap, r, alpha, d, b, focus });
  const a = s(x * .2, 44, 64, 6, 8, .85, 0, 0, 0), m = s(102 * k + x * .45, 138, 204, 14, 16, 1, 1, 1, 1), z = s(358 * k + x * .7, 85, 124, 10, 12, .95, 0, 1, 0);
  slots = [{ ...a, top: a.top - 130, alpha: 0 }, a, m, z, { ...z, top: z.top + 200, alpha: 0 }];
  $('prev').style.top = $('next').style.top = m.top + 24 + m.h / 2 - 22 + 'px';
}
function slotAt(p) {
  const q = Math.min(4, Math.max(0, p + 2)), i = Math.min(3, Math.floor(q)), t = q - i, a = slots[i], b = slots[i + 1], o = {};
  for (const n in a) o[n] = a[n] + (b[n] - a[n]) * t;
  return o;
}

// ---- Rows ----
function card(item, level) {
  const c = el('button', 'card');
  if (level.root) {
    c.style.background = grad(item.colors);
    c.append(el('span', 'emo', item.emoji));
    const cap = el('span', 'cap'); cap.append(el('b', '', item.name), el('i', '', item.mood)); c.append(cap);
    c.setAttribute('aria-label', item.name);
    return c;
  }
  c.setAttribute('aria-label', `${item.title}, ${item.year}`);
  const img = el('img'); img.alt = ''; c.style.background = grad(colorOf(item));
  if (urls.has(item.id)) show(img, item); else { wanted.set(c, [img, item]); near.observe(c); }
  const cap = el('span', 'cap'); cap.append(el('b', '', item.title), el('i', '', `${item.year} · ${typeName(item)}`));
  c.append(img, cap, el('span', 'tag', '★ ' + item.rating.toFixed(1)));
  if (level.parent?.sim && Engine.aiWhy(level.parent, item)) c.append(el('span', 'tag ai', '✦ AI'));
  return c;
}
function mount(level) {
  const row = el('section', 'row in'), head = el('button', 'head'), track = el('div', 'track');
  level.row = row; level.track = track; level.head = head;
  track.append(...level.items.map((item, i) => {
    const c = card(item, level);
    c.onclick = () => { if (!dragged) tap(level, i); };
    return c;
  }));
  head.onclick = () => { const n = levels.indexOf(level); if (n < active) go(n); };
  track.addEventListener('scroll', () => onScroll(level), { passive: true });
  row.append(head, track);
  stage.append(row);
  mark(level);
}
function mark(level) { [...level.track.children].forEach((c, i) => c.classList.toggle('sel', i === level.index)); }
function unmount(level) {
  const row = level.row;
  if (!row) return;
  level.row = null;
  row.className = 'row out';
  setTimeout(() => row.remove(), 180);
}
function place(level, position, resting) {
  const s = slotAt(position), st = level.row.style, step = s.w + s.gap;
  st.transform = `translateY(${s.top}px)`; st.opacity = s.alpha;
  st.setProperty('--w', s.w + 'px'); st.setProperty('--h', s.h + 'px'); st.setProperty('--g', s.gap + 'px');
  st.setProperty('--r', s.r + 'px'); st.setProperty('--p', (W - s.w) / 2 + 'px'); st.setProperty('--d', s.d); st.setProperty('--b', s.b);
  level.step = step; level.focus = s.focus;
  level.row.classList.toggle('still', resting);
  if (!level.gliding) level.track.scrollLeft = level.index * step;
  scaleCards(level);
}
function scaleCards(level) {
  const at = level.track.scrollLeft / level.step;
  [...level.track.children].forEach((c, i) => {
    const near = Math.max(0, 1 - Math.abs(i - at));
    c.style.transform = `scale(${1 + (.94 + .11 * near - 1) * level.focus})`;
  });
}

// ---- One spring moves the whole stack; a vertical drag pushes the same number ----
let pos = 0, speed = 0, drag = 0, frame = 0, last = 0;
const moving = () => Math.abs(active - pos) > .001 || Math.abs(speed) > .01 || drag !== 0;
function paint() {
  const rest = !moving();
  if (rest) pos = active;
  levels.forEach((l, i) => {
    const p = i - pos - drag, visible = Math.abs(i - active) <= 1 || Math.abs(p) < 1.95;
    if (!visible) { if (l.row) { l.row.remove(); l.row = null; } return; }
    if (!l.row) mount(l);
    const role = Math.max(-2, Math.min(2, i - active));
    if (l.row.dataset.role !== String(role)) {
      l.row.dataset.role = role;
      l.row.inert = Math.abs(role) > 1;
    }
    l.head.textContent = role < 0 ? '▲ ' + (l.root ? chosen(l).name : chosen(l).title)
      : l.root ? 'Choose your vibe'
      : l.parent.name ? (role ? 'Up next in ' : 'Your picks in ') + l.parent.name
      : (role ? 'Up next, like ' : 'Because you picked ') + l.parent.title;
    place(l, p, rest);
  });
}
function tick(now) {
  const dt = Math.min(.032, (now - last) / 1000 || .016); last = now;
  if (calm.matches) { pos = active; speed = 0; }
  else for (let i = 0; i < 2; i++) { speed += ((active - pos) * 210 - speed * 25) * dt / 2; pos += speed * dt / 2; }
  paint();
  frame = moving() && !pointer ? requestAnimationFrame(tick) : 0;
}
function animate() { if (!frame) { last = performance.now(); frame = requestAnimationFrame(tick); } }

// ---- Actions ----
let pending = 0;
function grow() { // the row below follows the focused card
  clearTimeout(pending); pending = 0;
  levels.splice(active + 1).forEach(unmount);
  const next = childOf(current(), active);
  if (next) levels.push(next);
  animate();
}
function onScroll(level) {
  if (!level.row?.classList.contains('still') || level !== current()) return;
  scaleCards(level);
  const i = Math.max(0, Math.min(level.items.length - 1, Math.round(level.track.scrollLeft / level.step)));
  if (i === level.index) return;
  level.index = i;
  mark(level); describe();
  try { navigator.vibrate?.(8); } catch { }
  clearTimeout(pending); pending = setTimeout(grow, 110);
}
function go(n) {
  if (pending) grow();
  if (n < 0 || n >= levels.length) return animate();
  active = n;
  const l = current();
  if (!l.root) seen.add(chosen(l).id);
  if (!levels[n + 1]) { const next = childOf(l, n); if (next) levels.push(next); }
  describe(); animate();
}
function tap(level, i) {
  const n = levels.indexOf(level);
  if (n < 0) return;
  if (n === active) return i === level.index ? go(active + 1) : slide(i);
  if (i !== level.index) {
    level.index = i; mark(level);
    levels.splice(n + 1).forEach(unmount);
  }
  go(n);
}
function slide(i) {
  const l = current();
  if (i < 0 || i >= l.items.length || !l.row) return;
  l.track.scrollTo({ left: i * l.step, behavior: calm.matches ? 'auto' : 'smooth' });
}
function start(keep) {
  const old = keep && levels.length ? chosen(levels[0]).id : null;
  clearTimeout(pending); pending = 0;
  levels.forEach(unmount);
  levels = [makeRoot()]; active = 0; pos = 0; speed = 0;
  levels[0].index = Math.max(0, levels[0].items.findIndex(v => v.id === old));
  go(0);
}

// ---- Info card ----
function describe() {
  const l = current(), item = chosen(l);
  const box = el('div'), out = [];
  if (l.root) {
    document.documentElement.style.setProperty('--accent', item.colors[1]);
    const big = el('div', 'big', item.emoji); big.style.background = grad(item.colors);
    out.push(big);
    box.append(el('h2', '', item.name), el('p', 'clamp', item.text), el('p', '', 'Swipe up or tap the card to dive in'));
  } else {
    document.documentElement.style.setProperty('--accent', colorOf(item)[1]);
    const img = el('img'); img.alt = ''; img.style.background = grad(colorOf(item)); show(img, item);
    out.push(img);
    const p = el('p', 'one'), a = el('a');
    a.href = `https://www.imdb.com/title/${item.id}/`; a.target = '_blank'; a.rel = 'noopener';
    a.append(el('b', '', 'IMDb'), ' ', el('strong', '', '★ ' + item.rating.toFixed(1)));
    p.append(a, ` · ${item.year} · ${typeName(item)}${item.runtime ? ' · ' + item.runtime : ''}`);
    const who = [item.director && (item.type === 'series' ? 'By ' : 'Dir. ') + item.director, item.cast.slice(0, 2).join(', ')].filter(Boolean).join(' · ');
    box.append(el('h2', 'one', item.title), p, el('p', 'one', who));
    if (l.parent.sim) {
      const ai = Engine.aiWhy(l.parent, item);
      const why = ai ? '✦ ' + ai : Engine.score(l.parent, item).why.slice(0, 3).join(' · ');
      if (why) box.append(el('p', 'one why', why));
    }
    box.append(el('p', 'clamp', item.plot));
  }
  panel.replaceChildren(...out, box);
}

// ---- Vertical swipe, mouse drag, wheel and keys ----
let pointer = null, dragged = false;
stage.addEventListener('pointerdown', e => {
  if (e.button || e.target.closest('.step')) return;
  pointer = { id: e.pointerId, x: e.clientX, y: e.clientY, mouse: e.pointerType === 'mouse', left: current()?.track?.scrollLeft, axis: '' };
  dragged = false;
});
addEventListener('pointermove', e => {
  if (!pointer || e.pointerId !== pointer.id) return;
  const dx = e.clientX - pointer.x, dy = e.clientY - pointer.y;
  if (!pointer.axis && Math.hypot(dx, dy) > 8) { pointer.axis = Math.abs(dy) > Math.abs(dx) ? 'y' : 'x'; dragged = pointer.axis === 'y' || pointer.mouse; }
  if (pointer.axis === 'y') {
    const edge = dy < 0 ? active + 1 >= levels.length && !pending : active === 0;
    drag = Math.max(-.45, Math.min(.45, -dy / 420)) * (edge ? .25 : 1);
    paint();
  } else if (pointer.axis === 'x' && pointer.mouse) {
    current().track.style.scrollSnapType = 'none';
    current().track.scrollLeft = pointer.left - dx;
  }
});
function release(e) {
  if (!pointer || e.pointerId !== pointer.id) return;
  const p = pointer, dy = e.clientY - p.y; pointer = null;
  if (p.axis === 'y') {
    pos += drag; drag = 0;
    if (e.type === 'pointerup' && Math.abs(dy) > 55) go(active + (dy < 0 ? 1 : -1)); else animate();
  } else if (p.axis === 'x' && p.mouse) {
    const l = current(); slide(l.index);
    setTimeout(() => { l.track.style.scrollSnapType = ''; }, 350);
  }
  setTimeout(() => { dragged = false; }, 0);
}
addEventListener('pointerup', release); addEventListener('pointercancel', release);
let wheelAt = 0;
stage.addEventListener('wheel', e => {
  if (Math.abs(e.deltaY) <= Math.abs(e.deltaX) || e.shiftKey) return;
  e.preventDefault();
  const fresh = e.timeStamp - wheelAt > 420;
  if (fresh && Math.abs(e.deltaY) > 8) { wheelAt = e.timeStamp; go(active + Math.sign(e.deltaY)); }
}, { passive: false });
addEventListener('keydown', e => {
  if (e.key === 'Escape') return openCurtain(null);
  if (curtain.classList.contains('open') || !levels.length) return;
  const act = { ArrowLeft: () => slide(current().index - 1), ArrowRight: () => slide(current().index + 1), ArrowDown: () => go(active + 1), ArrowUp: () => go(active - 1) }[e.key];
  if (act) { e.preventDefault(); act(); }
});
$('prev').onclick = () => slide(current().index - 1);
$('next').onclick = () => slide(current().index + 1);

// ---- Filters ----
let open = null, genres = [];
const matching = f => Engine.all.filter(t => Engine.matches(t, f)).length;
function pills() {
  const t = [...filters.types], g = [...filters.genres];
  $('fmt').firstChild.textContent = t.length === 1 ? (t[0] === 'movie' ? 'Movies' : 'Series') : 'Format';
  $('gen').firstChild.textContent = g.length === 1 ? g[0] : g.length ? `Genres (${g.length})` : 'Genres';
  $('fmt').classList.toggle('on', t.length > 0); $('gen').classList.toggle('on', g.length > 0);
  $('count').textContent = matching(filters) + ' titles match';
}
function openCurtain(which) {
  open = which;
  curtain.classList.toggle('open', !!which);
  $('fmt').setAttribute('aria-expanded', which === 'types'); $('gen').setAttribute('aria-expanded', which === 'genres');
  if (!which) return;
  curtain.querySelector('h2').textContent = which === 'types' ? 'What do you want to watch?' : 'Show titles in any of these genres';
  const list = which === 'types' ? [['movie', 'Movies'], ['series', 'Series']] : genres.map(g => [g, g]);
  $('chips').replaceChildren(...list.map(([value, label]) => {
    const b = el('button', 'chip'); b.append(el('span', '', label)); b.setAttribute('aria-pressed', filters[which].has(value));
    b.onclick = () => { const s = filters[which]; s.has(value) ? s.delete(value) : s.add(value); b.setAttribute('aria-pressed', s.has(value)); changed(); };
    return b;
  }));
}
function changed() {
  try { localStorage.cinecascade = JSON.stringify({ types: [...filters.types], genres: [...filters.genres] }); } catch { }
  pills(); start(true);
}
$('fmt').onclick = () => openCurtain(open === 'types' ? null : 'types');
$('gen').onclick = () => openCurtain(open === 'genres' ? null : 'genres');
$('done').onclick = () => openCurtain(null);
$('clear').onclick = () => { filters[open]?.clear(); openCurtain(open); changed(); };
stage.addEventListener('pointerdown', () => open && openCurtain(null));

// ---- Start ----
fetch('titles.json').then(r => { if (!r.ok) throw 0; return r.json(); }).then(titles => {
  Engine.load(titles);
  const n = {}; titles.forEach(t => t.genres.forEach(g => n[g] = (n[g] || 0) + 1));
  genres = Object.keys(n).filter(g => n[g] >= 4).sort();
  for (const g of filters.genres) if (!genres.includes(g)) filters.genres.delete(g);
  if (!matching(filters)) { filters.types.clear(); filters.genres.clear(); }
  $('msg').remove(); $('prev').hidden = $('next').hidden = false;
  measure(); pills(); start();
  new ResizeObserver(() => { if (stage.clientWidth) { measure(); paint(); } }).observe(stage);
}).catch(() => { $('msg').textContent = 'The film library could not be loaded. Reload the page to try again.'; });
}
