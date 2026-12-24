// Home screen: one row of covers, round shortcut buttons, source tabs.
// ---------- language ----------
// Every visible text is written in English inside T() and looked up in the chosen language's dictionary (a downloaded language
// pack, which index.html loads from the helper as window.L10N before this file). A text with no translation stays English.
// tools/lang_check.py keeps the dictionaries in step with the T(), Tn() and N() calls here, in index.html and in server.py.
const LANG = window.L10N?.lang || 'en', DICT = window.L10N?.dict || {};
// The choices in Settings › General, each in its own language ('xx', from ?lang=xx only, accents every text to show what isn't translated)
// English is inside the app; the helper adds the ones downloaded in Settings › General › More languages
const LANGS = [['en', 'English'],
  ...(Array.isArray(window.L10N?.more) ? window.L10N.more.filter(l => Array.isArray(l) && typeof l[0] === 'string' && typeof l[1] === 'string') : [])];
const PSEUDO = { a: 'å', c: 'ç', d: 'ď', e: 'é', g: 'ğ', i: 'ï', l: 'ľ', n: 'ñ', o: 'ö', r: 'ŕ', s: 'š', t: 'ţ', u: 'ü', y: 'ý', z: 'ž', A: 'Å', C: 'Ç', E: 'É', I: 'Ï', N: 'Ñ', O: 'Ö', S: 'Š', U: 'Ü' };
// (placeholders, tags and entities are left as they are)
const pseudo = s => '[' + s.split(/(\{\w+\}|<[^>]*>|&#?\w+;)/).map((p, i) => i % 2 ? p : p.replace(/[a-zA-Z]/g, c => PSEUDO[c] || c)).join('') + ']';
const fill = (s, v) => v ? s.replace(/\{(\w+)\}/g, (m, k) => k in v ? v[k] : m) : s;
// A translated text's English, for the few places that read a label rather than show it (a Settings row's icon, the hint bar)
const SRC = new Map();
// Tv() translates any text, one the helper sent included; T() is the same, for a literal (tools/lang_check.py reads those)
function Tv(en, v) {
  if (typeof en !== 'string' || !en) return en;
  const tr = LANG === 'xx' ? pseudo(en) : DICT[en] || en, out = IS_MAC && tr === en ? macWords(fill(tr, v)) : fill(tr, v);
  if (tr !== en) { if (SRC.size > 4000) SRC.clear(); SRC.set(out, fill(en, v)); }
  return out;
}
const T = Tv;
// On a Mac the English text says Mac where it says PC (not PC Engine or PC-FX: those are consoles)
const macWords = s => s.replace(/\b(this|the|your|a|another) PC\b(?![- ]?(Engine|FX))/g, '$1 Mac').replace(/\bPC games\b/g, 'Mac games').replace(/\bPC game\b/g, 'Mac game');
const enOf = s => SRC.get(s) ?? s;
// One and many: Tn(n, '{n} game', '{n} games'). The language's own rule picks (French counts 0 as one)
const PLURAL = (() => { try { return new Intl.PluralRules(LANG === 'xx' ? 'en' : LANG); } catch { return new Intl.PluralRules('en'); } })();
const Tn = (n, one, other, v) => Tv(PLURAL.select(n) === 'one' ? one : other, { n, ...v });
// N() marks a text that is kept or compared in English (an id, a name the helper sends); Tv() shows such a text translated
const N = s => s;
// Dates, times and numbers: in English exactly as they always were; otherwise in the chosen language's style
const LOC = def => LANG === 'en' || LANG === 'xx' ? def : LANG;
const H12 = LANG === 'en' || LANG === 'xx' ? { hour12: true } : {};
const fixed = (v, d) => LANG === 'en' || LANG === 'xx' ? (d == null ? String(v) : v.toFixed(d)) : v.toLocaleString(LANG, d == null ? {} : { minimumFractionDigits: d, maximumFractionDigits: d });
// index.html's own words (headings, placeholders, labels): translated in place once, as the page starts
function tStatic() {
  if (LANG === 'en') return;
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; (n = walk.nextNode());) { const s = n.nodeValue.trim(); if (/[a-z]/.test(s) && n.parentNode.nodeName !== 'SCRIPT') n.nodeValue = n.nodeValue.replace(s, Tv(s)); }
  document.querySelectorAll('[placeholder],[title],[aria-label]').forEach(e => ['placeholder', 'title', 'aria-label'].forEach(a => { const s = e.getAttribute(a); if (s && /[a-z]/.test(s)) e.setAttribute(a, Tv(s)); }));
}
document.documentElement.lang = LANG === 'xx' ? 'en' : LANG;
tStatic();
// Focus zones (up/down): 0 = game row, 1 = buttons, 2 = source tabs.
const $ = q => document.querySelector(q);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const raf2 = f => requestAnimationFrame(() => requestAnimationFrame(f));


// Games come from the local helper (server.py). Opened as a plain file, the placeholder library.js is used instead.
const API = location.protocol.startsWith('http');
// A Mac: the helper says so in /api/ping ("os"); until it answers, what the page itself reports. Windows-only rows aren't shown there.
var IS_MAC = /^mac/i.test(navigator.platform || '');  // (var: read by Tv above before this line has run)
function setOs(os) {
  if (os !== 'mac' && os !== 'windows' || (os === 'mac') === IS_MAC) return;
  IS_MAC = os === 'mac';
  if (P.open) renderPanel();
  if (SP.open) renderSys();
}
let LIB = [];
let TABS = [{ name: 'All Games', label: T('All Games'), has: () => true }];
let STORE_DOT = 0;  // how many wishlist games have a new or bigger discount: a count on the Store button's corner
let NEWS_DOT = 0;  // how many versions' notes are not seen yet: a count on the News button's corner
// Steam's key page, step by step: the first time, Steam shows a Register form asking for a domain name
const STEAM_KEY_STEPS = [T('1. Choose “Open Steam’s API key page” below and sign in to Steam there.'),
  T('2. The first time, Steam shows “Register Steam Web API Key” and asks for a Domain Name: type localhost (any name works, it isn’t used).'),
  T('3. Tick “I agree to the Steam Web API Terms of Use” and choose Register.'),
  T('4. Copy the Key it shows, come back here, select the box below and choose Paste on the keyboard (or press Ctrl+V), then Connect.'),
  T('Steam only gives keys to accounts that have bought something on Steam.')].join(String.fromCharCode(10));
const BUTTONS = [
  { name: N('Library'), icon: 'library', run: () => openLibraryPage() },
  { name: N('Emulators'), icon: 'pad', run: () => openLibraryPage('emu') },
  { name: N('Album'), icon: 'album', run: () => openAlbum() },
  { name: N('Search'), icon: 'search', run: () => openSearch() },
  { name: N('Store'), icon: 'shopfront', run: () => openStorePage() },
  { name: N('News'), icon: 'news', run: () => openNewsPage() },
  { name: N('Settings'), icon: 'settings', run: () => openPanel() },
];

const S = { dir: 1, tab: 0, tabName: 'All Games', zone: 0, btn: 0, sel: {}, list: [], sound: true, busy: false, pad: false };
try { Object.assign(S, JSON.parse(localStorage.getItem('fe-home') || '{}'), { tab: 0, tabName: 'All Games', zone: 0, busy: false, pad: false }); } catch {}  // (every start is on All Games)
const save = () => { try { localStorage.setItem('fe-home', JSON.stringify({ tabName: TABS[S.tab].name, sel: S.sel, sound: S.sound, uiVolume: S.uiVolume, uiScale: S.uiScale, accent: S.accent, dimMin: S.dimMin, optKey: S.optKey, tabIcons: S.tabIcons, storeBadge: S.storeBadge, statusIcons: S.statusIcons, gameName: S.gameName, hints: S.hints, trailerVolume: S.trailerVolume, recordingVolume: S.recordingVolume, trailerMuted: S.trailerMuted, padMap: S.padMap, lang: S.lang, homeLayout: S.homeLayout, toastAt: S.toastAt })); } catch {} };
// Settings › General › Game name at the top: off hides the highlighted game's name and the line under it
const applyGameName = () => document.body.classList.toggle('no-title', S.gameName === false);
applyGameName();
// Settings › General › UI scale: styles.css sizes every screen by --scale, except the backdrop
const SCALE = { min: .75, max: 1.25, step: .05 };  // past 125% the home row and its title run off a 16:9 screen
const UI_SCALES = Array.from({ length: Math.round((SCALE.max - SCALE.min) / SCALE.step) + 1 }, (_, i) => Math.round((SCALE.min + i * SCALE.step) * 100) / 100);
const uiScale = () => S.uiScale ?? 1;
const applyScale = () => document.documentElement.style.setProperty('--scale', uiScale());
applyScale();
// Settings › General › Accent colour: the highlight and the home backdrop's tints are set by styles.css for each name, under :root[data-accent]
const ACCENTS = [['blue', T('Blue')], ['violet', T('Violet')], ['emerald', T('Emerald')], ['amber', T('Amber')], ['rose', T('Rose')], ['ice', T('Ice white')], ['graphite', T('Graphite')]];
const accentId = () => ACCENTS.some(a => a[0] === S.accent) ? S.accent : 'blue';
const applyAccent = () => document.documentElement.dataset.accent = accentId();
applyAccent();  // here, before the first paint
// Selection is remembered per tab, by game id, so it survives rescans.
const idx = () => SH.on ? shelfIdx() : Math.max(0, S.list.findIndex(g => g.id === S.sel[TABS[S.tab].name]));  // (Shelves: in the focused shelf)
const game = () => S.list[idx()];
const select = i => { if (SH.on) return shelfSelect(i); if (S.list[i]) S.sel[TABS[S.tab].name] = S.list[i].id; };
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const hue = s => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
const colorOf = g => g.color || `hsl(${hue(g.title)},45%,42%)`;

async function api(path, body) {
  let r;
  try { r = await fetch(path, body === undefined ? { headers: { 'X-Lang': LANG } } : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Frontend': '1', 'X-Lang': LANG }, body: JSON.stringify(body) }); }  // (X-Lang: the helper words its own messages in it)
  catch { throw new Error(T('The frontend helper isn’t running. Close Ultra Front End and open it again.')); }
  const j = await r.json().catch(() => ({}));
  if (r.status === 423 && j.locked) lockScreen();  // the profile in use has a PIN that wasn't entered: the helper refuses its data
  if (!r.ok) throw Object.assign(new Error(j.error || T('Something went wrong ({status})', { status: r.status })), { noEmulator: !!j.noEmulator, locked: !!j.locked });  // (the helper flags what the page acts on: its text is translated)
  return j;
}
// ---------- profile: name, icon, time zone ----------
const TIMEZONES = ['America/Los_Angeles', 'America/Denver', 'America/Chicago', 'America/New_York', 'America/Halifax', 'America/Sao_Paulo',
  'Europe/London', 'Europe/Dublin', 'Europe/Lisbon', 'Europe/Paris', 'Europe/Berlin', 'Europe/Madrid', 'Europe/Rome', 'Europe/Athens',
  'Europe/Istanbul', 'Europe/Moscow', 'Africa/Johannesburg', 'Asia/Dubai', 'Asia/Kolkata', 'Asia/Bangkok', 'Asia/Singapore', 'Asia/Shanghai',
  'Asia/Tokyo', 'Asia/Seoul', 'Australia/Perth', 'Australia/Brisbane', 'Australia/Sydney', 'Pacific/Auckland'];
// The picker's zones by region (Europe, Asia...): every zone this browser knows, or the fixed list when it can't say.
// Only names the helper accepts (see /api/profile), so every zone offered can be saved; Etc/GMT+5 style names are left out.
const ZONE_OK = /^[A-Za-z]+(\/[A-Za-z0-9_+-]+){1,2}$/;
const ZONES = (() => {
  let all; try { all = Intl.supportedValuesOf('timeZone'); } catch {}
  const by = {};
  (all?.length ? all : TIMEZONES).filter(z => ZONE_OK.test(z) && !z.startsWith('Etc/')).forEach(z => (by[z.split('/')[0]] = by[z.split('/')[0]] || []).push(z));
  return by;
})();
let PROFILE = { name: '', avatar: '', timezone: 'auto', picture: '', setupDone: true };
const NAME_MAX = 32;  // the helper keeps this much of a name
const localZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;
const zoneName = z => z === 'auto' ? T('Automatic ({zone})', { zone: localZone().split('/').pop().replace(/_/g, ' ') }) : z.split('/').pop().replace(/_/g, ' ');
const timeIn = z => { try { return new Date().toLocaleTimeString(LOC('en-US'), { hour: 'numeric', minute: '2-digit', ...H12, ...(z && z !== 'auto' && { timeZone: z }) }); } catch { return timeIn('auto'); } };
// The profile's time zone as a date option; one this browser doesn't know (an old or hand-edited config) means this PC's
const zoneOpt = (z = PROFILE.timezone) => { if (!z || z === 'auto') return {}; try { Intl.DateTimeFormat('en-US', { timeZone: z }); return { timeZone: z }; } catch { return {}; } };
const dateIn = (z, short) => new Date().toLocaleDateString(LOC('en-US'), { weekday: short ? 'short' : 'long', day: 'numeric', month: short ? 'short' : 'long', ...zoneOpt(z) });  // short: where room is tight
const avatarHTML = (p = PROFILE) => faceHTML(p);
function renderProfile() {
  $('.user .avatar').innerHTML = avatarHTML();
  $('.user .uname').textContent = PROFILE.name || T('Player');
  clock();
}
async function saveProfile(patch) {
  try { PROFILE = await api('/api/profile', patch); } catch (e) { toast(e.message); throw e; }  // callers only move on (or say "saved") once it's saved
  renderProfile();
}
// ---------- profiles: the name at the top left (Up from the row, or a click) ----------
// Each profile has its own accounts, favourites, collections, hidden games and play time; the settings are everyone's.
// The pill only moves between them: adding and removing one are rows in Settings › Profile.
// Choosing another reloads the page, so nothing of the last person's stays on screen.
async function openProfiles() {
  if (!API) return;
  let r;
  try { r = await api('/api/profiles'); } catch (e) { return toast(e.message); }
  pfOpen({ mode: 'pick', list: r.profiles, i: Math.max(0, r.profiles.findIndex(p => p.active)) });
}
// Settings › Profile › Add a profile: its name, then the app moves over to it
const addProfile = () => openSearch(null, name => name.trim() && profileChange('/api/profiles/create', { name, switch: true }), { id: 'newprofile', label: T('Name of the new profile'), max: NAME_MAX });
// Settings › Profile › Remove a profile: which one, then the question below. The first profile and the one in use stay.
async function removeProfilePick() {
  let r;
  try { r = await api('/api/profiles'); } catch (e) { return toast(e.message); }
  const others = r.profiles.filter(p => p.id && !p.active);
  if (!others.length) return toast(T('There’s no other profile to remove'), 3200);
  sysMenu(T('Remove which profile?'), others.map(p => ({ label: p.name || T('Player'), ic: `<span class="avatar">${avatarHTML(p)}</span>`, run: () => removeProfile(p) })));
}
async function profileChange(url, body) {
  try { await api(url, body); } catch (e) { return toast(e.message, body.pin ? 4000 : 2200); }
  profileReload();
}
// A profile with a PIN is switched to with it (the helper checks it)
function profileSwitch(p) {
  if (!p.pin) return profileChange('/api/profiles/switch', { id: p.id });
  pfOpen({ ...PF, mode: 'pin', who: p, label: T('PIN for {name}', { name: p.name || T('Player') }), check: pin => api('/api/profiles/switch', { id: p.id, pin }).then(profileReload) });
}
// A PIN on the number pad, shown as dots: done(pin) once it is 4 to 8 digits (after the pad has closed)
function askPin(label, done) {
  pfOpen({ mode: 'pin', list: [], who: PROFILE, label, done });
}
// ---------- the profile picker and the PIN pad: a card in the middle of the screen, over the dashboard blurred ----------
// pick: the profiles in a row (left and right, A chooses; one with a PIN asks for it). pin: its picture and name, the PIN as
// dots and a 0-9 pad (the d-pad moves, A presses; a keyboard's number keys, Backspace and Enter work too). check(pin) is
// tried with the pad still open, so a wrong PIN clears and shakes it; done(pin) gets it after the pad has closed.
// locked: the lock screen's, which B never closes (from the PIN it goes to the profiles).
const PF = { open: false, mode: 'pick', list: [], i: 0, who: null, pin: '', k: 0, label: '', done: null, check: null, locked: false, busy: false };
const PF_KEYS = ['1', '2', '3', '4', '5', '6', '7', '8', '9', 'del', '0', 'ok'];
function pfOpen(o) {
  Object.assign(PF, { done: null, check: null, locked: false, ...o, open: true, pin: '', k: 0, busy: false });
  if (Q.open) closeQuick();
  let el = $('#pfs');
  if (!el) {
    el = document.createElement('div'); el.id = 'pfs'; el.innerHTML = '<div class="pfs-card"></div>'; document.body.appendChild(el);
    el.addEventListener('click', e => {
      const t = e.target.closest('[data-pf]');
      if (!t) return e.target === el && !PF.locked ? pfClose() : undefined;
      lastSrc = 'mouse'; const [kind, v] = t.dataset.pf.split(':');
      if (kind === 'face') { PF.i = +v; pfChoose(); } else if (kind === 'key') { PF.k = +v; pfPress(); }
    });
  }
  document.body.classList.add('pfs-open'); tick(700, .05); pfRender();
}
function pfClose() { PF.open = false; document.body.classList.remove('pfs-open'); tick(420, .06); }
function pfRender() {
  const card = $('#pfs .pfs-card'); if (!card) return;
  const face = p => `<span class="avatar">${avatarHTML(p || {})}</span>`;
  $('#pfs').classList.toggle('pick', PF.mode === 'pick');
  if (PF.mode === 'pick') {  // full screen: who's playing, the profiles big in a row, Add a profile at the end, and what the buttons do
    PF.add = !LOCK.on;
    const plus = '<svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg>';
    card.innerHTML = `<div class="pfs-title">${esc(LOCK.on ? T('Locked with a PIN') : T('Who’s playing?'))}</div>`
      + `<div class="pfs-sub">${esc(LOCK.on ? T('Choose your profile and enter its PIN') : T('Choose a profile'))}</div><div class="pfs-faces">${PF.list.map((p, j) =>
      `<div class="pfs-face${j === PF.i ? ' on' : ''}${p.active ? ' me' : ''}" data-pf="face:${j}">${face(p)}<span class="pfs-name">${esc(p.name || T('Player'))}</span>`
      + `${p.active && !LOCK.on ? `<span class="pfs-tag">${T('Playing now')}</span>` : ''}${p.pin ? `<span class="pfs-lock">${icon('lock')}</span>` : ''}</div>`).join('')}`
      + (PF.add ? `<div class="pfs-face pfs-add${PF.i === PF.list.length ? ' on' : ''}" data-pf="face:${PF.list.length}"><span class="pfs-plus">${plus}</span><span class="pfs-name">${T('Add a profile')}</span></div>` : '')
      + `</div><div class="pfs-hints"><span>${glyph('a')}${T('Choose')}</span>${PF.locked ? '' : `<span>${glyph('b')}${T('Back')}</span>`}</div>`;
  } else {
    const dots = Array.from({ length: Math.max(4, PF.pin.length) }, (_, j) => `<i class="${j < PF.pin.length ? 'on' : ''}"></i>`).join('');
    card.innerHTML = `<div class="pfs-who">${face(PF.who)}<div class="pfs-label">${esc(PF.label)}</div></div><div class="pfs-dots">${dots}</div>
      <div class="pfs-pad">${PF_KEYS.map((k, j) => `<div class="pfs-key${j === PF.k ? ' on' : ''}${k.length > 1 ? ' fn' : ''}" data-pf="key:${j}">${k === 'del' ? icon('backspace') : k === 'ok' ? icon('check') : k}</div>`).join('')}</div>`;
  }
}
function pfShake() { const c = $('#pfs .pfs-card'); c?.classList.remove('shake'); void c?.offsetWidth; c?.classList.add('shake'); }
function pfChoose() {
  if (PF.add && PF.i === PF.list.length) { pfClose(); return addProfile(); }
  const p = PF.list[PF.i]; if (!p) return;
  if (LOCK.on && p.active) return pfOpen({ ...PF, mode: 'pin', who: p, label: T('PIN for {name}', { name: p.name || T('Player') }), check: pin => api('/api/profiles/unlock', { pin }).then(() => location.reload()) });
  if (p.active) return pfClose();
  if (!p.pin) { pfClose(); return profileChange('/api/profiles/switch', { id: p.id }); }
  profileSwitch(p);
}
function pfType(d) {
  if (PF.busy) return;
  if (d === 'del') PF.pin = PF.pin.slice(0, -1);
  else if (d === 'ok') return pfSubmit();
  else if (PF.pin.length < 8) PF.pin += d;
  tick(760, .04); pfRender();
}
function pfPress() { pfType(PF_KEYS[PF.k]); }
async function pfSubmit() {
  if (!/^[0-9]{4,8}$/.test(PF.pin)) { pfShake(); return toast(T('A PIN is 4 to 8 digits')); }
  const pin = PF.pin;
  if (PF.done) { const done = PF.done; pfClose(); return setTimeout(() => done(pin)); }
  PF.busy = true;
  try { await PF.check(pin); } catch (e) { PF.busy = false; PF.pin = ''; pfRender(); pfShake(); toast(e.message, 4000); }
}
function pfBack() {
  if (PF.mode === 'pin' && PF.list.length) return pfOpen({ ...PF, mode: 'pick' });
  if (!PF.locked) pfClose();
}
function pfInput(action) {
  if (PF.mode === 'pick') {
    const step = { left: -1, right: 1 }[action];
    if (step) { const i = clamp(PF.i + step, 0, PF.list.length - (PF.add ? 0 : 1)); if (i !== PF.i) { PF.i = i; tick(640, .04); pfRender(); } return; }
    if (action === 'ok') return pfChoose();
  } else {
    const d = { left: [-1, 0], right: [1, 0], up: [0, -1], down: [0, 1] }[action];
    if (d) {
      const x = PF.k % 3 + d[0], y = Math.floor(PF.k / 3) + d[1];
      if (x >= 0 && x < 3 && y >= 0 && y < 4) { PF.k = y * 3 + x; tick(640, .04); pfRender(); }
      return;
    }
    if (action === 'ok') return pfPress();
    if (action === 'alt') return pfType('del');
    if (action === 'options' || action === 'start') return pfSubmit();
  }
  if (action === 'back') pfBack();
}
// a keyboard types the digits straight in: Backspace deletes, Enter is ✓
addEventListener('keydown', e => {
  if (!PF.open || PF.mode !== 'pin' || e.ctrlKey || e.altKey || e.metaKey) return;
  const d = /^[0-9]$/.test(e.key) ? e.key : e.key === 'Backspace' ? 'del' : e.key === 'Enter' ? 'ok' : '';
  if (!d) return;
  e.preventDefault(); e.stopImmediatePropagation(); lastSrc = 'key';
  if (d !== 'ok') PF.k = PF_KEYS.indexOf(d);
  pfType(d);
}, true);
// ---------- the lock screen: the profile in use has a PIN that wasn't entered since the helper started ----------
// The helper refuses that profile's data until then (423 {locked}), so nothing of it is here to show: only the backdrop and
// the name at the top left, with this menu over them. The right PIN starts the page again; so does another profile.
const LOCK = { on: false, list: [], me: {}, sub: false };
async function lockScreen() {
  if (LOCK.on) return;
  if (LIB.length || PROFILE.id != null) return location.reload();  // locked while open (a restore chose a profile with a PIN): nothing of it stays
  LOCK.on = true; document.body.classList.add('locked');
  try { LOCK.list = (await api('/api/profiles')).profiles; } catch {}
  LOCK.me = LOCK.list.find(p => p.active) || {};
  Object.assign(PROFILE, { name: LOCK.me.name || '', avatar: LOCK.me.avatar || '', picture: LOCK.me.picture || '' }); renderProfile();
  setInterval(() => { if (!PF.open && !SR.open && !INTRO.open) lockMenu(); }, 400);  // (back if it ever closes)
}
// The PIN pad for the profile in use; B goes to the profiles (when there are others), where another can be chosen
function lockMenu() {
  pfOpen({ mode: 'pick', list: LOCK.list.length > 1 ? LOCK.list : [], i: Math.max(0, LOCK.list.findIndex(p => p.active)), locked: true });
  PF.list.length ? pfChoose() : pfOpen({ ...PF, mode: 'pin', who: LOCK.me, label: T('PIN for {name}', { name: LOCK.me.name || T('Player') }),
    check: pin => api('/api/profiles/unlock', { pin }).then(() => location.reload()) });
}
// While locked a press only reaches the PIN pad and the profiles
function lockInput(action) {
  if (!PF.open) return lockMenu();
  pfInput(action);
}
// ---------- more languages (Settings › General › More languages) ----------
// The languages that aren't inside the app are downloaded one at a time. The helper reads the list (from the app's own
// GitHub project, nowhere else), downloads and checks; the page only ever names a language by its code.
const LGP = { list: null, busy: '' };
// Each language's row has a globe turned to the country it's from, lit up (countryGlobe, in quickaccess.js)
const LANG_COUNTRY = { it: 'IT', ja: 'JP', ru: 'RU', nl: 'NL', pl: 'PL', uk: 'UA', tr: 'TR', cs: 'CZ', sv: 'SE', da: 'DK', nb: 'NO', fi: 'FI', hu: 'HU', ro: 'RO',
  bg: 'BG', el: 'GR', 'pt-PT': 'PT', 'zh-CN': 'CN', 'zh-TW': 'TW', ko: 'KR', th: 'TH', vi: 'VN', id: 'ID', sk: 'SK', hr: 'HR', ca: 'ES', hi: 'IN', ms: 'MY',
  ar: 'SA', he: 'IL', es: 'ES', 'pt-BR': 'BR', fr: 'FR', de: 'DE', en: 'GB' };
const globeIcon = code => countryGlobe(LANG_COUNTRY[code], () => { if (P.open && P.view === 'languages') renderPanel(); });
function langPacksLoad(fresh) {
  const first = !LGP.list;  // nothing to show yet: only "Loading…" and Back are on the page
  api('/api/languages' + (fresh ? '?fresh=1' : '')).then(r => { LGP.list = r; }, e => { if (first) LGP.list = { error: e.message, languages: [] }; })
    .finally(() => {
      if (!P.open || P.view !== 'languages') return;
      if (first) P.focusKey = LGP.list.languages?.[0] ? 'lp-' + LGP.list.languages[0].code : LGP.list.error ? 'lp-again' : '';
      renderPanel();
    });
}
function langPacksOpen() { P.lastFocus = { ...P.lastFocus, languages: 0 }; setView('languages'); langPacksLoad(); }
// use: the page starts again in it once it's here (a newer dictionary for the language on screen starts it again too)
async function langPackGet(l, use) {
  if (LGP.busy) return;
  LGP.busy = l.code; renderPanel();
  try {
    await api('/api/languages/install', { code: l.code });
    if (use) return setLang(l.code);
    l.installed = true; l.update = false;
    toast(T('{name} updated', { name: l.name }), 2500);
  } catch (e) { toast(e.message, 5000); }
  LGP.busy = ''; renderPanel(); langPacksLoad();
}
function langPackRemove(l) {
  api('/api/languages/remove', { code: l.code }).then(() => {
    P.confirm = ''; toast(T('Removed {name}', { name: l.name }));
    const at = LANGS.findIndex(x => x[0] === l.code); if (at >= 0) LANGS.splice(at, 1);  // (and out of the Language row's choices)
    l.installed = false; l.update = false; P.focusKey = 'lp-' + l.code;
    renderPanel(); langPacksLoad();
  }, e => toast(e.message, 4000));
}
function langPackRows() {
  const s = LGP.list, back = { kind: 'row', label: T('Back'), act: () => setView('general') };
  if (!s) return [{ kind: 'note', label: T('Loading…') }, back];
  const all = s.languages || [], here = all.filter(l => l.installed && l.code !== LANG);
  const rows = all.filter(l => l.size || l.installed).map(l => ({ kind: 'row', key: 'lp-' + l.code, ic: globeIcon(l.code), label: l.name,
    sub: [l.english, l.code === LANG ? T('In use') : '', l.update ? T('A newer translation is ready') : l.code === LANG ? '' : l.installed ? T('Select to use it') : T('Select to download and use it')].filter(Boolean).join(' · '),
    value: LGP.busy === l.code ? T('Downloading…') : l.update ? T('Update') : l.code === LANG ? '✓' : l.installed ? T('Use') : T('Download'),
    act: () => l.update ? langPackGet(l, l.code === LANG) : l.code === LANG ? toast(T('In use')) : l.installed ? setLang(l.code) : langPackGet(l, true) }));
  return [
    { kind: 'note', label: T('These translations were made by machine and haven’t been checked by a native speaker yet. Corrections are welcome on the project’s GitHub page.') },
    ...(s.error ? [{ kind: 'note', label: s.error }, { kind: 'row', key: 'lp-again', ic: icon('reset'), label: T('Check again'), act: () => { LGP.list = null; renderPanel(); langPacksLoad(true); } }] : []),
    ...(rows.length ? rows : s.error ? [] : [{ kind: 'note', label: T('No other languages yet.') }]),
    ...(here.length ? [{ kind: 'head', label: T('Downloaded') }, ...here.map(l => { const k = 'lprm-' + l.code; return { kind: 'row', key: k, ic: globeIcon(l.code), label: T('Remove {name}', { name: l.name }), warn: P.confirm === k,
      sub: P.confirm === k ? T('Press {button} again to remove', { button: btn('a', 1) }) : T('Takes it off this PC; download it again any time'), act: () => P.confirm === k ? langPackRemove(l) : (P.confirm = k, renderPanel()) }; })] : []),
    back,
  ];
}
// Another profile is in use: the page starts again. The last person's selected games and wishlist tab aren't kept for the
// next one; sound, volume, size and hints stay with this screen.
// Settings › General › Language: kept with this screen's settings, and the page starts again in it (a ?lang= test language
// in the address is dropped, or it would win again)
function setLang(code) {
  S.lang = code; save();
  if (/[?&]lang=/.test(location.search)) location.replace(location.pathname); else location.reload();
}
function profileReload() {
  S.sel = {}; save();
  try { localStorage.removeItem('fe-wish'); } catch {}
  location.reload();
}
// Its emulator saves are in its folder and go with it: said before the choice that removes it. One with a PIN needs it.
function removeProfile(p) {
  const who = p.name || T('Player');
  const remove = pin => api('/api/profiles/remove', { id: p.id, pin }).then(() => toast(T('Removed {name}', { name: who })), e => toast(e.message, 4000));
  sysMenu(T('Remove {name}?', { name: who }), [{ label: T('Cancel'), ic: icon('back'), run: () => {} }, { label: T('Remove profile'), ic: icon('close'), warn: true,
    run: () => p.pin ? askPin(T('PIN for {name}', { name: who }), remove) : remove() }],
    T('This also deletes {name}’s emulator saves and save states. It can’t be undone.', { name: who }));
}
// Settings › Profile › Profile PIN: set one (typed twice), change it or remove it (the current one first). The helper checks it.
function pinNew(old) {
  askPin(T('New PIN (4 to 8 digits)'), pin => askPin(T('The new PIN again'), again => again === pin
    ? pinSave({ action: 'set', old, new: pin }, old ? T('PIN changed') : T('PIN set')) : toast(T('The two PINs weren’t the same, so nothing changed'), 4000)));
}
const pinChange = () => askPin(T('Your current PIN'), old => api('/api/profiles/unlock', { pin: old }).then(() => pinNew(old), e => toast(e.message, 4000)));
const pinRemove = () => askPin(T('Your current PIN'), old => pinSave({ action: 'remove', old }, T('PIN removed')));
async function pinSave(body, done) {
  const r = await work(api('/api/profiles/pin', body), done, null, true);
  if (r) PROFILE = r;
}
function pinRows(prof) {
  const more = T('A PIN keeps other people in your home out of this profile inside Ultra Front End. It doesn’t encrypt anything: anyone who can open this PC’s files can still read them. Forgot it? Delete pin.json in this profile’s folder to remove the PIN.');  // said in the box beside the list, for each of the PIN's rows
  return [
    { kind: 'row', key: 'pin', more, label: T('Profile PIN'), value: onOff(prof.pin), act: prof.pin ? pinChange : () => pinNew(),
      sub: prof.pin ? T('Asked for when someone switches to this profile or the app starts on it. Select to change it') : T('Ask for a PIN before this profile can be used') },
    ...(prof.pin ? [{ kind: 'row', key: 'pin-sleep', more, label: T('Ask for the PIN after sleep'), value: onOff(prof.pinSleep),
        sub: T('When the PC wakes up, this profile is locked again until its PIN is entered'),
        act: () => work(api('/api/profiles/pin', { action: 'sleep', on: !prof.pinSleep }).then(p => { PROFILE = { ...PROFILE, ...p }; if (P.data) P.data.profile = PROFILE; })) },
      { kind: 'row', key: 'pin-off', more, label: T('Remove PIN'), act: pinRemove },
      { kind: 'row', key: 'pin-folder', more, ic: icon('folder'), label: T('Open this profile’s folder'), sub: T('Where its pin.json is'), act: () => api('/api/profiles/folder', {}).then(() => toast(T('Opened in File Explorer')), e => toast(e.message)) }] : []),
    { kind: 'note', narrow: true, label: more },
  ];
}

// Everything that runs on Windows (Steam, Epic, folders, ports) is "PC"; emulated games use their console's name.
// By maker, as the helper lists them (SYSTEM_GROUPS in server.py)
// PC first, then the systems newest first by when each came out (Arcade, which has no one date, last)
const PLATFORM_ORDER = ['PC', 'Switch 2', 'PS5', 'Switch', 'PS4', 'Wii U', 'PS Vita', '3DS', 'Wii', 'PS3', 'Xbox 360', 'PSP', 'DS', 'N-Gage',
  'Atomiswave', 'Pokemon Mini', 'Xbox', 'ScummVM', 'GameCube', 'GBA', 'NAOMI 2', 'PS2', '64DD', 'WonderSwan', 'Dreamcast', 'Neo Geo Pocket', 'GBC',
  'NAOMI', 'Flash', 'Model 3', 'N64', 'Virtual Boy', 'PC-FX', 'PS1', 'Saturn', '32X', 'Neo Geo CD', 'Atari Jaguar', '3DO', 'Sega CD', 'CD-i', 'SNES',
  'Game Gear', 'Neo Geo', 'Atari Lynx', 'Game Boy', 'PC Engine CD', 'Genesis', 'PC Engine', 'Atari 7800', 'FDS', 'Master System', 'Amiga',
  'Atari ST', 'Amstrad CPC', 'MSX', 'NES', 'SG-1000', 'Vectrex', 'Atari 5200', 'ColecoVision', 'C64', 'ZX Spectrum', 'DOS', 'VIC-20', 'Game & Watch',
  'Atari 8-bit', 'Intellivision', 'Odyssey 2', 'Atari 2600', 'Apple II', 'Arcade'];
const platformOf = g => g.source === 'Emulators' ? (g.system || g.group) : 'PC';
// Platform logos (Simple Icons, Wikimedia Commons) for the tab bar; consoles without a free logo of their own use their maker's.
const SGDB_LOGO = 'steamgriddb.png';  // white-on-transparent version of SteamGridDB's logo
const PLATFORM_LOGO = { PC: 'windows11', PS5: 'playstation5', PS4: 'playstation4', PS3: 'playstation3', PS2: 'playstation2', PS1: 'playstation',
  PSP: 'playstationportable', 'PS Vita': 'playstationvita', Switch: 'nintendoswitch', 'Switch 2': 'nintendoswitch', 'Wii U': 'wiiu', Wii: 'wii', GameCube: 'nintendogamecube',
  '3DS': 'nintendo3ds', N64: 'nintendo64', SNES: 'snes', NES: 'nes', DS: 'nintendods', GBA: 'gameboyadvance', GBC: 'gameboycolor', 'Game Boy': 'gameboy',
  'Xbox 360': 'xbox', Xbox: 'xbox', Dreamcast: 'sega', Saturn: 'sega', Genesis: 'sega',
  '64DD': 'nintendo64dd', FDS: 'fds', 'Pokemon Mini': 'nintendo', 'Game & Watch': 'gameandwatch', 'Virtual Boy': 'virtualboy', '32X': 'sega32x',
  'Master System': 'mastersystem', 'Sega CD': 'sega', 'Game Gear': 'gamegear', 'SG-1000': 'sg1000', NAOMI: 'sega', 'NAOMI 2': 'sega', 'Model 3': 'sega',
  'PC Engine': 'pcengine', 'PC Engine CD': 'nec', 'PC-FX': 'pcfx', 'Neo Geo Pocket': 'neogeopocket', 'Atari Jaguar': 'atarijaguar', 'Atari Lynx': 'atarilynx',
  'Atari 7800': 'atari7800', 'Atari 5200': 'atari5200', 'Atari 2600': 'atari2600', 'Atari ST': 'atarist', 'Atari 8-bit': 'atari', WonderSwan: 'wonderswan',
  Atomiswave: 'atomiswave', '3DO': 'threedo', 'CD-i': 'cdi', Intellivision: 'intellivision', 'N-Gage': 'ngage', C64: 'commodore', 'VIC-20': 'commodore',
  Amiga: 'amiga', 'ZX Spectrum': 'zxspectrum', MSX: 'msx', 'Apple II': 'apple2' };
// Logos that spell the system's name (SNES, PS4, Wii...) stand in for the tab's text. Value: the logo's width ÷ height
// (each file's viewBox is trimmed to the artwork, see assets/platforms), so every wordmark gets the same height.
const WORDMARK = { snes: 4.07, nes: 2.71, nintendo64: 6.91, nintendods: 3.09, nintendo3ds: 4.29, gameboyadvance: 11.19, gameboycolor: 2.45,
  gameboy: 5.71, wii: 2.09, wiiu: 3.36, playstation2: 5.8, playstation3: 4.67, playstation4: 4.68, playstation5: 4.66, playstationportable: 5.8,
  playstationvita: 6, nintendo64dd: 3.27, virtualboy: 3.88, sega32x: 3.63, mastersystem: 5.84, pcfx: 2.24, neogeopocket: 4.58, atarijaguar: 2.78,
  atarilynx: 8.39, threedo: 3.46, cdi: 6.52, intellivision: 6.09, sg1000: 6.65, pcengine: 2.03, fds: 3.77, atari2600: 3.01,
  atari7800: 4.44, atari5200: 3.16, atarist: 5.82, ngage: 8.22, msx: 2.87, zxspectrum: 3.44, apple2: 2.77, amiga: 3.14 };
const isWordmark = name => S.tabIcons !== false && PLATFORM_LOGO[name] in WORDMARK;
const ICON_ALL = '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="3" y="3" width="7.5" height="7.5" rx="1.6"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.6"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.6"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.6"/></svg>';
function tabIcon(name) {
  if (S.tabIcons === false) return '';
  if (name === 'All Games') return `<span class="tsvg">${ICON_ALL}</span>`;
  if (name === 'Favourites') return `<span class="tsvg">${icon('star')}</span>`;
  const logo = PLATFORM_LOGO[name];
  if (logo in WORDMARK) return `<span class="ticon wm ${logo}" style="--logo:url(assets/platforms/${logo}.svg);--r:${WORDMARK[logo]}"></span>`;
  return logo ? `<span class="ticon ${logo}" style="--logo:url(assets/platforms/${logo}.svg)"></span>` : `<span class="tsvg">${icon('pad')}</span>`;
}
let LIB_ERRORS = new Set(), ACC_TOASTED = new Set();
async function loadLibrary() {
  if (API) {
    // (the tile for a game that's nearly out goes once it's been out two days, even with the app left open)
    try {
      const r = await api('/api/library'); LIB = r.games; libStamp = r.scanned; window.addonEmit?.('library', LIB.length);
      // one toast for what's newly wrong, not one for every scan that still has the same problem; an account's failing is said
      // once (again only if it worked in between), in its own words
      const own = new Set(r.accountErrors || []), notes = r.accountToasts || {};
      const fresh = (r.errors || []).filter(e => !LIB_ERRORS.has(e) && !own.has(e)); LIB_ERRORS = new Set(r.errors || []);
      for (const k of [...ACC_TOASTED]) if (!notes[k]) ACC_TOASTED.delete(k);
      const told = Object.keys(notes).filter(k => !ACC_TOASTED.has(k)); told.forEach(k => ACC_TOASTED.add(k));
      const lines = [...told.map(k => notes[k]), ...fresh];
      if (lines.length) toast(lines.length > 1 ? T('{message} (and {n} more in Settings)', { message: lines[0], n: lines.length - 1 }) : lines[0]);
    } catch (e) { if (!e.locked) toast(e.message); }  // (locked: the lock screen says so)
  } else {
    LIB = (window.LIBRARY || []).map(g => ({ ...g, group: g.source === 'Ports' ? 'PC Ports' : g.source, installed: true, lastPlayed: Date.now() / 1000 - g.lastPlayed * 86400 }));
  }
  // Tabs are platforms, PC then newest first (PLATFORM_ORDER); only platforms with games get a tab.
  // Hidden games stay out of every tab; they're listed under Settings > Hidden games.
  const rank = n => (PLATFORM_ORDER.indexOf(n) + 1) || 99;
  const platforms = [...new Set(LIB.filter(g => !g.hidden).map(platformOf))].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  TABS = [{ name: 'All Games', label: T('All Games'), has: g => !g.hidden },
    ...(LIB.some(g => !g.hidden && g.favorite) ? [{ name: 'Favourites', label: T('Favourites'), has: g => !g.hidden && g.favorite }] : []),
    ...platforms.map(n => ({ name: n, has: g => !g.hidden && platformOf(g) === n }))];
  const t = TABS.findIndex(x => x.name === S.tabName);
  S.tab = Math.max(0, t);
  if (t < 0) S.tabName = TABS[0].name;  // a tab that went away isn't jumped back to when it returns
  renderTabs(); drawButtons();
  decodeCoversIdle();
}
// The round buttons, always in this order: Library, Emulators, Album, Search, Store, News, Browser (Windows), Settings
// A store sometimes sends a label's own code name in place of its words ("#category_playable_at_your_own_pace"): read as words
const tagName = t => /^#/.test(t) ? String(t).replace(/^#(category|genre|tag)?_*/i, '').replace(/_+/g, ' ').trim().replace(/^./, c => c.toUpperCase()) : t;
const btnCount = n => n > 0 ? `<i class="btn-dot">${n > 99 ? '99+' : n}</i>` : '';
function drawButtons() {
  $('#buttons').innerHTML = BUTTONS.map((b, i) => `<div class="btn${S.zone === 1 && i === S.btn ? ' sel' : ''}" data-i="${i}"><div class="ring">${icon(b.icon)}${btnCount(b.name === 'News' ? NEWS_DOT : b.name === 'Store' ? STORE_DOT : 0)}</div><span>${Tv(b.name)}</span></div>`).join('');
}
// Every cover decoded in idle time, a few at a time, so a fast scroll through games not seen yet still shows each
// one's art (the browser keeps the bitmaps in its own cache; this only makes sure they're fetched once).
function decodeCoversIdle() {
  if (!S.artBg) return;
  const todo = LIB.filter(g => g.cover && !g.hidden && !BG_READY.has(g.cover)).map(g => g.cover);
  const step = () => { todo.splice(0, 6).forEach(preloadArt); if (todo.length) setTimeout(step, 150); };
  setTimeout(step, 1500);
}
function renderTabs() {
  $('#tabs').innerHTML = TABS.map((t, i) => `<div class="tab${i === S.tab ? ' sel' : ''}" data-i="${i}" title="${esc(t.label || t.name)}">${tabIcon(t.name)}${
    isWordmark(t.name) ? '' : `<span>${esc(t.label || t.name)}</span>`}</div>`).join('');
  tabsInView(false);
}
// More tabs than the screen is wide (a big library on a 4:3 or portrait screen): the bar scrolls to keep the selected one in the middle
function tabsInView(smooth = true) {
  const bar = $('#tabs'), sel = bar.children[S.tab];
  bar.classList.toggle('overflow', bar.scrollWidth > bar.clientWidth + 1);
  if (sel) bar.scrollTo({ left: sel.offsetLeft - (bar.clientWidth - sel.offsetWidth) / 2, behavior: smooth ? 'smooth' : 'auto' });
}

// ---------- sound ----------
let ac;
function tick(f, dur = .05, vol = .03, type = 'sine') {
  const level = S.uiVolume ?? 60;  // Settings > UI sounds: 100 is ten times the old fixed level
  if (!S.sound || !level) return;
  vol = Math.min(.7, vol * level / 10);
  try {
    ac = ac || new AudioContext();
    if (ac.state === 'suspended') ac.resume();
    const o = ac.createOscillator(), g = ac.createGain(), t = ac.currentTime;
    o.type = type; o.frequency.setValueAtTime(f, t);
    g.gain.setValueAtTime(vol, t); g.gain.exponentialRampToValueAtTime(.0001, t + dur);
    o.connect(g).connect(ac.destination); o.start(t); o.stop(t + dur);
  } catch {}
}

// ---------- wallpaper ----------
function rng(seed) { return () => { seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
// The scene's viewBox has the shape of the 112vw-wide layer, so nothing is stretched: 2700 wide on 21:9, wider on 32:9.
// Below about 1.4:1 it stays 1600 wide and the screen shows its middle (SLICE).
let VW = 2700, SLICE = false;
const VH = 1000, SHORE = 600;
// Midpoint-displacement ridge line: returns [[x,y],...]
function ridge(seed, base, amp, rough) {
  const r = rng(seed), n = 256, ys = new Array(n + 1).fill(base);
  ys[0] = base - r() * amp; ys[n] = base - r() * amp;
  for (let step = n, a = amp; step > 1; step /= 2, a *= rough)
    for (let i = step / 2; i < n; i += step) ys[i] = (ys[i - step / 2] + ys[i + step / 2]) / 2 - (r() - .45) * a;
  return ys.map((y, i) => [i / n * VW, y]);
}
const poly = (pts, fill, extra = '') => `<polygon points="${pts.map(p => p.map(v => v.toFixed(1)).join(',')).join(' ')}" fill="${fill}" ${extra}/>`;
const svgUrl = body => `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${VW} ${VH}" preserveAspectRatio="${SLICE ? 'xMidYMax slice' : 'none'}">${body}</svg>`)}")`;
function pine(x, base, h, fill) {
  let s = '';
  for (let k = 0; k < 4; k++) { const y = base - h * (k / 4), w = h * .32 * (1 - k / 5); s += poly([[x - w, y], [x, y - h * .42], [x + w, y]], fill); }
  return s + `<rect x="${x - h * .02}" y="${base - 4}" width="${h * .04}" height="${h * .08}" fill="${fill}"/>`;
}
const SCENERY = false;  // the night scenery (hills, lake, stars) is switched off: Home's backdrop is the soft blue one in styles.css
function buildWallpaper() {
  if (!SCENERY) return;
  const fit = 2700 * innerWidth / innerHeight / (3440 / 1440);
  VW = Math.round(Math.max(1600, fit)); SLICE = fit < 1600;
  const k = VW / 2700;  // places and counts are shares of the 21:9 scene; heights and widths stay in viewBox units
  // Mountains sit high so they show above the cover row, like the mockup.
  // Both ridges dip in the middle so the planet sits in open sky above the title.
  const dip = (pts, d) => pts.map(([x, y]) => [x, y + d * Math.sin(Math.PI * x / VW) ** 2]);
  const haze = dip(ridge(31, 230, 200, .5), 150), far = dip(ridge(11, 320, 180, .52), 110);
  // castle on the far right ridge
  const cx = 2180 * k, cy = far[Math.round(cx / VW * 256)][1];
  let castle = '';
  [[-60, 70, 14], [-30, 120, 18], [0, 180, 22], [34, 110, 16], [64, 80, 12], [96, 60, 10]].forEach(([dx, h, w]) => {
    castle += `<rect x="${cx + dx - w / 2}" y="${cy - h}" width="${w}" height="${h + 20}" fill="#122140"/>` + poly([[cx + dx - w / 2 - 3, cy - h], [cx + dx, cy - h - w * 2.2], [cx + dx + w / 2 + 3, cy - h]], '#122140');
  });
  $('#far').style.backgroundImage = svgUrl(
    `<defs><linearGradient id="h" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2a4474"/><stop offset=".5" stop-color="#172a4d"/></linearGradient></defs>` +
    poly([[0, VH], ...haze, [VW, VH]], 'url(#h)') + poly([[0, VH], ...far, [VW, VH]], '#13223f') + castle);

  // mid hills: high at the edges, low in the middle so the lake opens up
  const mid = ridge(23, 500, 150, .55).map(([x, y]) => [x, y + 110 * Math.sin(Math.PI * x / VW)]);
  let lights = '';
  const r = rng(5);
  for (let c = 0; c < 4; c++) {
    const cx2 = (1450 + c * 210 + r() * 60) * k;
    for (let i = 0; i < 9; i++) lights += `<circle cx="${cx2 + (r() - .5) * 120}" cy="${SHORE - 4 - r() * 22}" r="${1.4 + r() * 1.6}" fill="#ffd27a" opacity="${.45 + r() * .55}"/>`;
  }
  $('#mid').style.backgroundImage = svgUrl(poly([[0, VH], ...mid.map(([x, y]) => [x, Math.min(y, SHORE)]), [VW, VH]], '#0d182e') + lights);

  // lake: gradient + faint mirrored ridge
  const mirror = far.map(([x, y]) => [x, SHORE + (SHORE - y) * .55]);
  $('#lake').style.backgroundImage = svgUrl(
    `<defs><linearGradient id="w" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1b2d52"/><stop offset="1" stop-color="#060c18"/></linearGradient></defs>` +
    `<rect x="0" y="${SHORE}" width="${VW}" height="${VH - SHORE}" fill="url(#w)"/>` +
    poly([[0, SHORE], ...mirror, [VW, SHORE]], '#0f1b33', 'opacity=".55"'));

  // near: rocky ground + pines at both edges
  const rr = rng(9);
  let near = poly([[0, VH], [0, 760], [180 * k, 780], [420 * k, 820], [620 * k, 900], [760 * k, 1000]], '#050a14')
    + poly([[VW, VH], [VW, 780], [2500 * k, 800], [2300 * k, 860], [2120 * k, 1000]], '#050a14');
  for (let i = 0; i < Math.round(18 * k); i++) near += pine(rr() * 520 * k, 790 + rr() * 60, 140 + rr() * 200, '#050a14');
  for (let i = 0; i < Math.round(16 * k); i++) near += pine(2180 * k + rr() * 520 * k, 800 + rr() * 60, 140 + rr() * 200, '#050a14');
  // a few clumps of small trees on the far shore
  for (let c = 0; c < 6; c++) {
    const x0 = (650 + rr() * 1500) * k, n = 2 + Math.floor(rr() * 5);
    for (let i = 0; i < n; i++) near += pine(x0 + (rr() - .5) * 90, SHORE + 8 + rr() * 6, 16 + rr() * 30, '#0a1426');
  }
  $('#near').style.backgroundImage = svgUrl(near);
}

// Stars and water shimmer on canvases (animated).
const sky = $('#sky'), water = $('#water'), sctx = sky.getContext('2d'), wctx = water.getContext('2d');
let stars = [], ripples = [], meteor = null, nextMeteor = performance.now() + 8000;
// The world is drawn 30 times a second (plenty for twinkling and shimmer), and not at all while a page or menu covers it
// or game art fills the screen. Everything that animates stops while another window (a game) has the focus, and picks
// up again on focus or any input.
const COVERS = ['details-open', 'viewer-open', 'reader-open', 'panel-open', 'news-open', 'album-open', 'search-open', 'ach-open', 'lib-open', 'quick-open', 'hub-open'];
const covered = () => COVERS.some(c => document.body.classList.contains(c));
const W = { raf: 0, last: -1e9 };
let awake = true;
function wake() {
  if (awake) return;
  awake = true;
  if (!W.raf) W.raf = requestAnimationFrame(drawWorld);
  if (F.el && !F.raf) { F.last = 0; F.raf = requestAnimationFrame(floatFrame); }
}
addEventListener('blur', () => { awake = false; });
addEventListener('focus', wake);
['keydown', 'pointerdown', 'pointermove'].forEach(e => addEventListener(e, wake, { passive: true }));
function sizeCanvases() {
  W.last = -1e9;
  const d = devicePixelRatio || 1;
  for (const c of [sky, water]) { c.width = innerWidth * d; c.height = innerHeight * d; c.getContext('2d').setTransform(d, 0, 0, d, 0, 0); }
  const r = rng(3);
  stars = Array.from({ length: Math.round(innerWidth * innerHeight / 9000) }, () => ({ x: r() * innerWidth, y: r() * innerHeight * .4, s: r() * 1.3 + .2, p: r() * 6.3, f: .6 + r() * 1.6 }));
  // as many ripples across the lake, and as long, relative to the screen as on 21:9 at 1440 (140 of 10-70px)
  const k = innerHeight / 1440;
  ripples = Array.from({ length: Math.round(140 * innerWidth / innerHeight * 1440 / 3440) }, () => ({ x: r() * innerWidth, y: innerHeight * (.61 + r() * .28), w: (10 + r() * 60) * k, p: r() * 6.3, f: .5 + r() * 1.2 }));
}
function drawWorld(t) {
  if (!SCENERY) return void (W.raf = 0);
  W.raf = awake ? requestAnimationFrame(drawWorld) : 0;
  if (t - W.last < 28 || S.artBg || covered()) return;
  W.last = t;
  const s = t / 1000;
  sctx.clearRect(0, 0, innerWidth, innerHeight * .41 + 2);  // stars and meteors stay in the top 40%
  for (const st of stars) {
    sctx.globalAlpha = .25 + .75 * (.5 + .5 * Math.sin(s * st.f + st.p)) * (1 - st.y / (innerHeight * .62));
    sctx.fillStyle = '#dbe8ff'; sctx.fillRect(st.x, st.y, st.s, st.s);
  }
  if (!meteor && t > nextMeteor) meteor = { x: innerWidth * (.2 + Math.random() * .6), y: innerHeight * .05, t0: t };
  if (meteor) {
    const k = (t - meteor.t0) / 900;
    if (k > 1) { meteor = null; nextMeteor = t + 9000 + Math.random() * 14000; }
    else {
      const x = meteor.x + k * innerWidth * .12, y = meteor.y + k * innerHeight * .12, L = 120 * innerHeight / 1440;  // trail follows the screen height
      const g = sctx.createLinearGradient(x, y, x - L, y - L);
      g.addColorStop(0, 'rgba(220,240,255,.9)'); g.addColorStop(1, 'rgba(220,240,255,0)');
      sctx.globalAlpha = 1 - k; sctx.strokeStyle = g; sctx.lineWidth = Math.max(1, 1.5 * innerHeight / 1440);
      sctx.beginPath(); sctx.moveTo(x, y); sctx.lineTo(x - L, y - L); sctx.stroke();
    }
  }
  sctx.globalAlpha = 1;
  wctx.clearRect(0, innerHeight * .61 - 2, innerWidth, innerHeight * .28 + 4);  // ripples sit between 61% and 89%
  wctx.strokeStyle = '#9cc4ff'; wctx.lineWidth = 1;
  for (const rp of ripples) {
    wctx.globalAlpha = .12 * (.5 + .5 * Math.sin(s * rp.f + rp.p));
    const dx = Math.sin(s * .3 + rp.p) * 6;
    wctx.beginPath(); wctx.moveTo(rp.x + dx, rp.y); wctx.lineTo(rp.x + dx + rp.w, rp.y); wctx.stroke();
  }
  wctx.globalAlpha = 1;
}
function parallax() {
  const p = S.list.length > 1 ? idx() / (S.list.length - 1) - .5 : 0;
  [['#planet', 3], ['#far', 4], ['#mid', 7], ['#lake', 7], ['#near', 11]].forEach(([q, range]) => $(q).style.transform = `translateX(${-p * range}vw)`);
  const g = game();
  $('#tint').style.background = g ? `radial-gradient(ellipse 80% 70% at 50% 40%, ${colorOf(g)}, transparent 75%)` : 'none';
}

// ---------- rendering ----------
const strip = $('#strip');
// Most recently played first, then installed before not-installed, then A-Z. A game added in the last three days and not
// played since counts as played when it arrived, so new games show at the front.
const NEW_FOR = 3 * 86400;
const newAt = g => g.added || g.firstSeen || 0;  // a game just bought (Steam, other stores) has no file date: when it first showed up
const recency = g => Math.max(g.lastPlayed || 0, newAt(g) && Date.now() / 1000 - newAt(g) < NEW_FOR ? newAt(g) : 0);
const byRecent = (a, b) => recency(b) - recency(a) || (b.installed !== false) - (a.installed !== false) || a.title.localeCompare(b.title);
// ---------- games that are already running ----------
let RUN = new Set(), PAUSED = new Set(), QUICK = new Set();  // running; frozen by Quick Resume; games it's switched on for
async function watchRunning() {
  let r;
  try { r = await api('/api/running'); } catch { return; }
  const next = new Set(r.games), paused = new Set(r.paused || []), same = next.size === RUN.size && [...next].every(x => RUN.has(x))
    && paused.size === PAUSED.size && [...paused].every(x => PAUSED.has(x));
  QUICK = new Set(r.quick || []);
  if (same) return;
  if (D.open && D.a === 1 && canPause(D.game) && paused.has(D.game.id)) D.a = 0;  // Pause goes and Close game takes its place: the highlight to Resume
  PAUSED = paused;
  for (const gid of RUN) if (!next.has(gid)) window.addonEmit?.('game:exit', { game: LIB.find(g => g.id === gid) || { id: gid } });
  if ([...next].some(gid => !RUN.has(gid))) sendPadMap();  // a game started: the in-game menu takes the UI scale and sounds from now
  RUN = next;
  if (!RUN.size) pollStatus();  // back from a game: the icons by the clock read again
  window.addonEmit?.('game:running', { games: [...RUN] });
  showRunning();
  if (LIB.length) buildRow(false);
  if (D.open) renderActions();
  if (SP.open) renderSys();
}
function showRunning() {
  const first = LIB.find(g => RUN.has(g.id));
  $('#running').textContent = first ? T('Running: {title}', { title: first.title }) + (RUN.size > 1 ? ` +${RUN.size - 1}` : '') : '';
}
async function resumeGame(g) {
  try { await api('/api/running/resume', { id: g.id }); } catch (e) { toast(e.message); }
}
// Quick Resume: freeze this game and carry on later (Play or Resume wakes it)
const PAUSING = new Set();  // on their way: another press does nothing
async function pauseGame(g) {
  if (PAUSING.has(g.id)) return;
  PAUSING.add(g.id);
  try {
    await api('/api/running/pause', { id: g.id }); toast(T('{title} paused. Save games are safest: a restart closes it.', { title: g.title }), 5000);
    await watchRunning();
  } catch (e) { toast(e.message, 5000); }
  PAUSING.delete(g.id);
}
async function setQuick(g, on) {
  try {
    await api('/api/running/quick', { id: g.id, on });
    on ? QUICK.add(g.id) : QUICK.delete(g.id);
    toast(on ? T('Quick Resume is on. Don’t use it for online games: it can get you disconnected or banned.') : T('Quick Resume is off'), 6000);
    if (D.open) renderActions();
    watchRunning();
  } catch (e) { toast(e.message, 5000); }
}
const canPause = g => RUN.has(g.id) && QUICK.has(g.id) && !PAUSED.has(g.id);
// Close game closes it with one press. It shows as closed at once; the helper answers when it has gone, which takes a few
// seconds when the game saves on its way out
const askClose = g => closeRunning(g);
async function closeRunning(g) {
  RUN.delete(g.id); showRunning(); if (LIB.length) buildRow(false); if (D.open) renderActions();
  try { await api('/api/running/close', { id: g.id }); toast(T('{title} closed', { title: g.title })); }
  catch (e) { toast(e.message); }
  watchRunning();
}
// Animated covers (SteamGridDB) all play, all the time: on the home row, and on the Library or search page while it's open
// (watchAnims; a closed page is hidden, not gone, so its covers would keep playing unseen). The helper serves light copies
// of the animations (server.light_anim): the originals can be 50 MB each. g.cover stays the still first frame, shown where
// only a still will do. On the home row the animation is a layer above the cover, outside .art, so the reflection mirrors
// the still: a mirrored animation had to be redrawn every frame, lagged behind and glitched.
const ANIM_ROOTS = new Map();  // a row or grid -> whether its page is open
function watchAnims(root, live) {
  if (!root) return;
  ANIM_ROOTS.set(root, live);
  animPlan(root);
}
function animPlan(root) {
  const live = ANIM_ROOTS.get(root);
  root.querySelectorAll('img[data-anim]').forEach(im => {
    const want = live ? im.dataset.anim : im.dataset.still || '';
    if (!im.dataset.anim || (im.getAttribute('src') || '') === want) return;  // (unchanged: a playing one isn't restarted)
    if (want) im.src = want; else im.removeAttribute('src');
  });
}
// A game that has to be downloaded before it plays gets a small download badge, on the home row, in Library
// and in Search. Cloud entries (a streaming service's app or site) play with nothing installed, so they are never marked.
const needsInstall = g => g.installed === false && g.source !== 'Cloud';
// While the store is installing it (Install hands the game to it) the badge shows how far it has got: Steam's own figures, read by the
// helper from its manifest (INST, by game id, from the ping). The other stores show no figure, only that it is installing.
let INST = {};
const gbOne = n => { const v = Math.round(n / 107374182.4) / 10; return fixed(v, Number.isInteger(v) ? 0 : 1) + ' GB'; };
function instText(i, g) {
  const store = i.store || g?.source || '', pct = i.pct != null ? `${i.pct}%` : '';
  if (i.state === 'error') return i.text || T('The download stopped');
  if (i.stopping) return T('Stopping…');
  if (i.own) return [T('Downloading'), pct, i.total && T('{done} of {total}', { done: gbOne(i.done), total: gbOne(i.total) })].filter(Boolean).join(' · ');
  return { downloading: [T('Downloading in {store}', { store }), pct, i.total && T('{done} of {total}', { done: gbOne(i.done), total: gbOne(i.total) })],
    staging: [T('Installing in {store}', { store }), pct], paused: [T('Paused in {store}', { store }), pct], queued: [T('Queued in {store}', { store })] }[i.state]?.filter(Boolean).join(' · ')
    || (i.state === 'other' ? T('Finish the install in {store}', { store }) : T('Installing in {store}…', { store }));  // other: a store that keeps no figures, and may still be asking where to put it
}
const dlBadge = g => {
  if (!needsInstall(g)) return '';
  const i = INST[g.id], p = i && ['downloading', 'staging', 'paused'].includes(i.state) ? i.pct : null;
  return `<i class="dl-badge${i ? ' busy' : ''}${i && p == null ? ' wait' : ''}" data-g="${esc(g.id)}" title="${esc(i ? instText(i, g) : T('Not installed'))}">${p == null ? icon('download') : `<span>${p}%</span><u style="width:${p}%"></u>`}</i>`;
};
function paintInstalls() {  // the badges and the game page follow the figures without redrawing the tiles
  document.querySelectorAll('.dl-badge[data-g]').forEach(el => {
    const g = LIB.find(x => x.id === el.dataset.g), t = document.createElement('div');
    t.innerHTML = g ? dlBadge(g) : '';
    if (t.firstChild && t.firstChild.outerHTML !== el.outerHTML) el.replaceWith(t.firstChild);
  });
  renderInstallNote();
}
// Install says Installing while the game is on its way (and Install again once a download stopped)
const installLabel = g => INST[g.id] && INST[g.id].state !== 'error' ? T('Installing') : T('Install');
function renderInstallNote() {  // "Downloading in Steam · 45% · 12.3 GB of 27 GB" under the game page's buttons
  const el = $('#details .d-dlnote'), g = D.open && D.game, i = g && g.installed === false && INST[g.id];
  // with a bar under it: how far it has got, or a moving one while the store gives no figure (and none while paused or queued)
  const p = i && ['downloading', 'staging', 'paused'].includes(i.state) ? i.pct : null, wait = i && p == null && !['queued', 'error'].includes(i.state);
  const btn = g && g.installed === false && !RUN.has(g.id) && $('#details .d-btn.primary span');
  if (btn && btn.textContent !== installLabel(g)) btn.textContent = installLabel(g);
  el.innerHTML = i ? `<span>${esc(instText(i, g))}</span>${p != null ? `<b class="d-dlbar${i.state === 'paused' ? ' paused' : ''}"><i style="width:${p}%"></i></b>` : wait ? '<b class="d-dlbar busy"><i></i></b>' : ''}` : '';
}
// A Steam game the app downloads itself: stop it (what is there stays, and Install carries on from it), or stop it and delete
// that too, which asks first. One stopped before can carry on or be deleted.
function ownDownloadMenu(id, title, stopped = INST[id]?.state === 'error') {
  if (INST[id]?.stopping) return toast(T('Stopping…'));
  const stop = remove => {
    toast(stopped ? T('Deleting…') : T('Stopping…'), 3000);
    return api('/api/downloads/stop', { id, remove }).then(r => {
      INST = r.installs || {}; paintInstalls();
      if (P.open && P.view === 'downloads') renderPanel();
      if (HUB.open && HUB.kind === 'downloads') refreshHub();
      if (remove) toast(T('Deleted what was downloaded of {title}', { title }), 3500);
    }, e => toast(e.message, 5000));
  };
  const sure = () => sysMenu(T('Delete what was downloaded?'), [{ label: T('Cancel'), ic: icon('back'), run: () => {} }, { label: T('Delete'), ic: icon('close'), warn: true, run: () => stop(true) }], title);
  const g = LIB.find(x => x.id === id);
  sysMenu(title, [
    ...(!stopped ? [{ label: T('Stop and keep the files'), ic: icon('bolt'), run: () => stop(false) }] : g ? [{ label: T('Carry on downloading'), ic: icon('download'), run: () => { if (P.open) closePanel(); if (HUB.open) closeHub(); launchGame(g); } }] : []),
    { label: stopped ? T('Delete what was downloaded') : T('Stop and delete'), ic: icon('close'), warn: true, run: sure },
  ]);
}
// The store (or, for an emulated game, the console) as a small logo in the bottom-left corner of a cover: on Home, in Library
// and in Search. Settings › General › Store badge on covers switches it off. A game from a store with no logo gets none.
const STORE_LOGOS = [[/^steam$/i, 'steam'], [/epic/i, 'epicgames'], [/^gog/i, 'gogdotcom'], [/xbox|microsoft/i, 'xbox'], [/^ea\b/i, 'ea'], [/ubisoft/i, 'ubisoft'],
  [/blizzard|battle/i, 'battledotnet'], [/rockstar/i, 'rockstargames']];
const storeLogo = g => g.source === 'Emulators' ? PLATFORM_LOGO[platformOf(g)] : STORE_LOGOS.find(s => s[0].test(g.source || ''))?.[1];
function storeBadge(g) {
  const logo = S.storeBadge === true ? storeLogo(g) : '';  // (off unless switched on)
  return logo ? `<i class="st-badge" title="${esc(g.source === 'Emulators' ? platformOf(g) : g.source)}"><b style="--logo:url(assets/platforms/${logo}.svg);--r:${WORDMARK[logo] || 1}"></b></i>` : '';
}
// A game's completion status, set from its menu and never by itself. The ids are kept (and compared) in English
const STATUS_LIST = [['want', N('Want to play')], ['playing', N('Playing')], ['finished', N('Finished')], ['dropped', N('Dropped')]];
const statusLabel = k => Tv(STATUS_LIST.find(s => s[0] === k)?.[1] || '');
function tileHTML(g, i, animate) {
  // The title card underneath shows whenever a cover is missing or fails to load.
  return `<div class="tile${animate ? ' in' : ''}${needsInstall(g) ? ' dl' : ''}" data-i="${i}" style="animation-delay:${Math.min(Math.abs(i - idx()), 12) * 45}ms;--c:${colorOf(g)}${g.cover ? `;--cover:url(&quot;${esc(g.cover)}&quot;)` : ''}">
    <div class="art"><div class="ph"><span>${esc(g.title)}</span></div>
    ${g.cover ? `<img src="${esc(g.cover)}" alt="" draggable="false" loading="lazy" onerror="coverRetry(this)">` : ''}</div>
    ${g.coverAnim ? `<img class="anim-cover" data-anim="${esc(g.coverAnim)}" alt="" draggable="false" onerror="this.remove()">` : ''}
    ${g.favorite ? `<i class="fav">${icon('star')}</i>` : ''}${dlBadge(g)}${storeBadge(g)}${RUN.has(g.id) ? `<i class="runtag">${PAUSED.has(g.id) ? T('Paused') : T('Running')}</i>` : ''}<div class="mirror"></div><div class="frame"></div></div>`;
}
let rowKey = '';
function buildRow(animate) {
  if (SH.on) return buildShelves(animate);
  S.list = LIB.filter(TABS[S.tab].has).sort(byRecent);
  select(idx());
  // A refresh that changed nothing (back from a game, a rescan) keeps the tiles, so no cover reloads or decodes again
  const key = S.tab + '\n' + S.list.map(g => [g.id, g.title, g.cover, g.installed, g.color, g.favorite, S.storeBadge, RUN.has(g.id), PAUSED.has(g.id)].join('\t')).join('\n');
  if (animate || key !== rowKey) {
    strip.innerHTML = S.list.map((g, i) => tileHTML(g, i, animate)).join('')
      || `<div class="empty"><b>${API ? T('No games yet') : T('No games here yet')}</b>${API ? `<span>${T('Open Settings to add your libraries and accounts.')}</span>` : ''}</div>`;
    STRIP.size = '';
  }
  rowKey = key;
  placeStrip(false);
  update();
}
// The row's entrance animation plays once. If a tile kept its "in" class, the selected tile's "animation: none" switching
// off as you moved on restarted it, so the tile you just left vanished and rose back in.
strip.addEventListener('animationend', e => { if (e.animationName === 'tileIn') e.target.classList.remove('in'); });
// Tile size and gap, read once per window size: reading them on every move forced a layout right after the class changes
const STRIP = { size: '', w: 0, gap: 0 };
function placeStrip(smooth = true) {
  const t = strip.querySelector('.tile');
  if (!t) return;
  if (STRIP.size !== innerWidth + 'x' + innerHeight || !STRIP.w) {
    STRIP.w = t.offsetWidth; STRIP.gap = parseFloat(getComputedStyle(strip).columnGap) || 0; STRIP.size = innerWidth + 'x' + innerHeight;
  }
  const { w, gap } = STRIP;
  const x = innerWidth / 2 - (idx() * (w + gap) + w / 2);
  if (!smooth) { strip.style.transition = 'none'; strip.style.transform = `translateX(${x}px)`; void strip.offsetWidth; strip.style.transition = ''; }
  else strip.style.transform = `translateX(${x}px)`;
}
let lastTitle = null;
function setTitle(text) {
  if (text === lastTitle) return;
  lastTitle = text;
  const box = $('#title');
  box.querySelectorAll('span').forEach(o => { o.classList.add('leave'); setTimeout(() => o.remove(), 450); });
  const n = document.createElement('span');
  n.className = 'enter'; n.textContent = text;
  box.appendChild(n);
  raf2(() => n.classList.remove('enter'));
}
function update() {
  document.body.className = document.body.className.replace(/zone--?\d/g, '').trim() + ` zone-${S.zone}`;
  [...strip.children].forEach((e, i) => {
    e.classList.toggle('sel', i === idx());
    const nearby = Math.abs(i - idx()) <= 10;
    e.classList.toggle('nearby', nearby);
    const image = nearby && e.querySelector('img'), pri = i === idx() ? 'high' : 'auto';
    if (image && image.loading !== 'eager') { image.loading = 'eager'; image.decoding = 'async'; }
    if (image && image.fetchPriority !== pri) image.fetchPriority = pri;
  });
  placeStrip();
  watchAnims(strip, true);
  if (SH.on) shelvesUpdate();
  [...$('#buttons').children].forEach((e, i) => e.classList.toggle('sel', S.zone === 1 && i === S.btn));
  [...$('#tabs').children].forEach((e, i) => e.classList.toggle('sel', i === S.tab));
  const g = game();
  setTitle(S.zone === 1 ? Tv(BUTTONS[S.btn].name) : S.zone === -1 ? T('Profiles') : g ? g.title : shelfMore() ? T('See all: {name}', { name: shelfMore().label }) : LIB.length ? TABS[S.tab].label || TABS[S.tab].name : T('Welcome'));
  parallax();
  if (g && g.id !== lastSel) {  // the new cover pops and catches the light, the background follows
    lastSel = g.id;
    const t = selTile();
    if (t) { t.classList.remove('pop', 'in'); void t.offsetWidth; t.classList.add('pop'); floatTo(t, S.dir); }
    scheduleBackground(g);
    schedulePrefetch(g);
  } else if ((g || shelfMore()) && F.el !== selTile()) floatTo(selTile(), 0);  // row was rebuilt (tab switch)
}

// ---------- Home layout: Shelves (Settings › General › Home layout) ----------
// In place of the one big row, a stack of smaller rows that scrolls up and down: what you play, favourites, what's new,
// your collections, what you're playing through, then each store and console in the tabs' order. The tile is the row's own
// (tileHTML), so covers look and behave the same. The profile, title, buttons and tabs are Classic's; the selected tab
// filters every shelf. S.list is the focused shelf's games, so game(), the background and the menus work as on Classic.
// SH.sel keeps each shelf's selection (by game id, '+more' for its See all tile) while the app runs; SH.off how far each
// shelf has scrolled sideways; SH.at the focused shelf of each tab. Sizes are read once per window size and scale.
const SH = { on: false, box: null, rows: [], r: 0, tabName: '', sel: {}, off: {}, at: {}, key: '', tile: null, sec: null, play: null, size: '', pitch: 0, view: 0, colW: 0, cols: 1, shift: 0, clearKey: '' };
const HOME_LAYOUTS = () => [['classic', T('Classic')], ['shelves', T('Shelves')]];  // (read when shown: the language can change)
const SHELF_MAX = 12;  // covers per shelf; a store's or console's shelf ends with See all
const homeLayout = () => 'classic';  // Shelves was taken out of Settings: everyone has the one row (anyone who had Shelves gets it back too)
const selTile = () => SH.on ? SH.tile : strip.children[idx()];
const shKey = id => TABS[S.tab].name + '\n' + id;
const shCount = row => row.games.length + (row.more ? 1 : 0);
function shelfIdx() {
  const row = SH.rows[SH.r], s = row && SH.sel[shKey(row.id)];
  if (!row) return 0;
  return s === '+more' && row.more ? row.games.length : Math.max(0, row.games.findIndex(g => g.id === s));
}
function shelfSelect(i) {
  const row = SH.rows[SH.r];
  if (row && (row.games[i] || i === row.games.length && row.more)) SH.sel[shKey(row.id)] = row.games[i]?.id ?? '+more';
}
// The See all tile in focus: what it opens (else null)
const shelfMore = () => { const row = SH.on && SH.rows[SH.r]; return row?.more && shelfIdx() === row.games.length ? row.more : null; };
function setHomeLayout(v) {
  S.homeLayout = v; save(); applyHomeLayout(); tick(760, .08); renderPanel();
}
// Switched at once: the other layout's tiles go, so nothing of it stays in memory
function applyHomeLayout() {
  const on = homeLayout() === 'shelves';
  if (on === SH.on) return;
  SH.on = on; document.body.classList.toggle('shelves', on);
  if (on) { shelvesBox(); strip.innerHTML = ''; rowKey = ''; }
  else { SH.box.innerHTML = ''; Object.assign(SH, { rows: [], key: '', tile: null, sec: null, play: null, tabName: '' }); }
  if (LIB.length) buildRow(false);
}
function shelvesBox() {
  if (SH.box) return SH.box;
  const box = SH.box = document.createElement('div');
  box.id = 'shelves'; $('#row').after(box);
  box.addEventListener('animationend', e => { if (e.animationName === 'tileIn') e.target.classList.remove('in'); });
  box.addEventListener('pointermove', e => { if (e.pointerType !== 'touch') F.pointer = { x: e.clientX, y: e.clientY, t: performance.now() }; }, { passive: true });
  // a click picks a cover (on another shelf too), a second click opens it; the right button is its menu, as on the row
  const pick = e => {
    const t = e.target.closest('.tile'), sec = t?.closest('.shelf');
    if (!t || !sec) return null;
    const r = +sec.dataset.r, i = +t.dataset.i, same = S.zone === 0 && r === SH.r && i === idx();
    S.zone = 0; SH.r = r; S.list = SH.rows[r].games; select(i);
    return same;
  };
  box.addEventListener('click', e => {
    if (SWIPE.moved) { SWIPE.moved = false; return; }
    const same = pick(e);
    if (same === null) return;
    if (same) activate(); else { tick(760, .035, .022); save(); update(); }
  });
  box.addEventListener('contextmenu', e => { if (pick(e) === null) return; e.preventDefault(); update(); openQuick(game()); });
  // touch: a drag along a shelf moves a cover per cover-width, a drag up or down a shelf per shelf height
  box.addEventListener('pointerdown', e => {
    SWIPE.moved = false;
    if (e.pointerType !== 'touch' || S.busy) return;
    Object.assign(SWIPE, { id: e.pointerId, x: e.clientX, y: e.clientY });
    const sec = e.target.closest('.shelf');
    if (sec && +sec.dataset.r !== SH.r) { S.zone = 0; shelfMove(0, +sec.dataset.r - SH.r); }
  });
  box.addEventListener('pointermove', e => {
    if (e.pointerId !== SWIPE.id) return;
    const sx = SH.colW * uiScale() || innerWidth / 8, sy = SH.pitch * uiScale() || innerHeight / 4;
    for (let k = 0; k < 20 && (Math.abs(e.clientX - SWIPE.x) >= sx || Math.abs(e.clientY - SWIPE.y) >= sy); k++) {
      if (S.zone !== 0) S.zone = 0;
      SWIPE.moved = true;
      if (Math.abs(e.clientX - SWIPE.x) >= sx) { const d = e.clientX < SWIPE.x ? 1 : -1; SWIPE.x -= d * sx; move(d, 0); }
      else { const d = e.clientY < SWIPE.y ? 1 : -1; SWIPE.y -= d * sy; if (SH.r + d >= 0 && SH.r + d < SH.rows.length) move(0, d); }
    }
  });
  ['pointerup', 'pointercancel'].forEach(t => box.addEventListener(t, e => { if (e.pointerId === SWIPE.id) SWIPE.id = null; }));
  return box;
}
// The shelves for the selected tab, from the library already loaded. Empty ones are left out.
function shelfRows() {
  const tab = TABS[S.tab], base = LIB.filter(tab.has), rows = [];
  const push = (id, label, list, more = null, always = false) => { if (list.length) rows.push({ id, label, games: list.slice(0, SHELF_MAX), more: more && (always || list.length > SHELF_MAX) ? { ...more, label } : null }); };
  push('recent', T('Continue playing'), base.filter(g => g.lastPlayed).sort((a, b) => b.lastPlayed - a.lastPlayed || a.title.localeCompare(b.title)));
  if (tab.name !== 'Favourites') push('fav', T('Favourites'), base.filter(g => g.favorite).sort(byRecent), { cat: 'Favourites' });
  push('new', T('Recently added'), base.filter(g => g.firstSeen).sort((a, b) => b.firstSeen - a.firstSeen || a.title.localeCompare(b.title)));
  [...new Set(base.flatMap(g => g.collections || []))].sort((a, b) => a.localeCompare(b))
    .forEach(n => push('c:' + n, n, base.filter(g => (g.collections || []).includes(n)).sort(byRecent), { cat: n }));
  push('playing', statusLabel('playing'), base.filter(g => g.status === 'playing').sort(byRecent), { f: { status: ['playing'] } });
  // the stores in the Library's order (most games first) where the PC tab is, then the consoles in the tabs' order
  const pc = base.filter(g => g.source !== 'Emulators'), stores = {}, rank = n => (PLATFORM_ORDER.indexOf(n) + 1) || 99;
  pc.forEach(g => lpStores(g).forEach(s => (stores[s] = stores[s] || []).push(g)));
  Object.keys(stores).sort((a, b) => stores[b].length - stores[a].length).forEach(s => push('s:' + s, s, stores[s].sort(byRecent), { cat: s }, true));
  [...new Set(base.filter(g => g.source === 'Emulators').map(platformOf))].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b))
    .forEach(p => push('p:' + p, p, base.filter(g => g.source === 'Emulators' && platformOf(g) === p).sort(byRecent), { cat: p, platform: true }, true));
  return rows;
}
const moreTileHTML = (row, animate, delay) => `<div class="tile sh-more${animate ? ' in' : ''}" data-i="${row.games.length}" style="animation-delay:${delay}ms;--c:var(--accent)">
  <div class="art"><div class="sh-all">${icon('library')}<b>${T('See all')}</b><span>${esc(row.label)}</span></div></div></div>`;
function buildShelves(animate) {
  const tab = TABS[S.tab].name, rows = shelfRows();
  // the shelf it was on (by id) stays focused; another tab comes back to the shelf it had
  const want = SH.tabName === tab ? SH.rows[SH.r]?.id : SH.at[tab];
  let r = rows.findIndex(x => x.id === want);
  if (r < 0) r = SH.tabName === tab ? Math.min(SH.r, rows.length - 1) : 0;
  SH.rows = rows; SH.r = Math.max(0, r); SH.tabName = tab;
  S.list = rows[SH.r]?.games || [];
  // A refresh that changed nothing keeps the tiles (no cover reloads), as the row does
  const key = S.tab + '\n' + rows.map(x => x.id + '\t' + !!x.more + '\n' + x.games.map(g => [g.id, g.title, g.cover, g.installed, g.color, g.favorite, S.storeBadge, RUN.has(g.id), PAUSED.has(g.id)].join('\t')).join('\n')).join('\n\n');
  if (animate || key !== SH.key) {
    const box = shelvesBox(), d = (r, i) => Math.min(Math.max(0, r - SH.r) * 3 + i, 16) * 45;
    box.innerHTML = rows.length ? `<div class="sh-stack">${rows.map((x, r) => `<section class="shelf" data-r="${r}"><h3 class="sh-head">${esc(x.label)}</h3><div class="sh-row">${
      x.games.map((g, i) => tileHTML(g, i, animate).replace(/animation-delay:\d+ms/, `animation-delay:${d(r, i)}ms`)).join('')}${x.more ? moreTileHTML(x, animate, d(r, x.games.length)) : ''}</div></section>`).join('')}</div>`
      : `<div class="empty"><b>${API ? T('No games yet') : T('No games here yet')}</b>${API ? `<span>${T('Open Settings to add your libraries and accounts.')}</span>` : ''}</div>`;
    Object.assign(SH, { tile: null, sec: null, play: null, size: '' });
  }
  SH.key = key;
  select(idx());
  shelvesPlace(false);
  update();
}
// Widths and heights, read once per window size and UI scale: never on a keypress
function shelvesMeasure() {
  const sec = SH.box?.querySelector('.shelf'), t = sec?.querySelector('.tile');
  if (!t) return false;
  const size = innerWidth + 'x' + innerHeight + 'x' + uiScale();
  if (SH.size !== size) {
    const edge = parseFloat(getComputedStyle($('header')).left) || 0;  // the shelves start under the profile picture, and keep that much room on the right
    SH.pitch = sec.offsetHeight; SH.view = SH.box.clientHeight; SH.colW = t.offsetWidth + (parseFloat(getComputedStyle(t.parentElement).columnGap) || 0);
    SH.cols = Math.max(1, Math.floor((innerWidth / uiScale() - 2 * edge + SH.colW - t.offsetWidth) / SH.colW));
    SH.size = size; SH.all = true;
  }
  return true;
}
// How far a shelf is scrolled sideways: the focus keeps a cover of room on each side while there's more that way
function shelfOff(r) {
  const row = SH.rows[r], k = shKey(row.id), n = shCount(row), i = r === SH.r ? idx() : -1;
  let off = SH.off[k] || 0;
  if (i >= 0) { if (i > off + SH.cols - 2) off = i - SH.cols + 2; if (i < off + 1) off = i - 1; }
  return (SH.off[k] = clamp(off, 0, Math.max(0, n - SH.cols)));
}
function shelvesPlace(smooth = true) {
  if (!shelvesMeasure()) return;
  const stack = SH.box.firstElementChild, secs = stack.children, last = SH.rows.length - 1;
  // the focused shelf at the top, with the next below it; the last one shows with the one before it. Its covers always end
  // above the fade at the bottom (a larger UI scale leaves less room): the box's padding, the gap under a shelf and the fade
  // are styles.css's 1.4vh, 2.6vh and 5vh.
  const vh = innerHeight / 100, need = 1.4 * vh + (SH.r + 1) * SH.pitch - 2.6 * vh - (SH.view - 5 * vh);
  const y = clamp(Math.max(Math.min(SH.r, last - 1) * SH.pitch, need), 0, SH.r * SH.pitch), all = SH.all || !smooth;
  const set = () => {
    stack.style.transform = `translateY(${-y}px)`;
    for (let r = 0; r <= last; r++) if (all || r === SH.r) secs[r].lastElementChild.style.transform = `translateX(${-shelfOff(r) * SH.colW - (r === SH.r ? SH.shift : 0)}px)`;
  };
  if (all) { stack.classList.add('still'); set(); void stack.offsetWidth; stack.classList.remove('still'); } else set();
  SH.all = false;
}
// After update() changed the selection: the focus moves to the new tile, its shelf, its animated cover; then the stack follows
function shelvesUpdate() {
  if (!SH.box) return;
  const i = idx(), sec = SH.box.querySelectorAll('.shelf')[SH.r] || null, tile = sec?.lastElementChild.children[i] || null;
  if (SH.tile !== tile) { SH.tile?.classList.remove('sel'); tile?.classList.add('sel'); SH.tile = tile; }
  if (SH.sec !== sec) {
    SH.sec?.classList.remove('on'); SH.sec?.querySelectorAll('.tile').forEach(t => t.classList.remove('nearby'));
    sec?.classList.add('on'); sec?.querySelectorAll('.tile').forEach(t => t.classList.add('nearby'));
    // this shelf's covers and the next two load now; the rest as they come near (lazy), as the row does
    for (const s of [...SH.box.querySelectorAll('.shelf')].slice(Math.max(0, SH.r - 1), SH.r + 3)) s.querySelectorAll('.art img').forEach(im => { if (im.loading !== 'eager') { im.loading = 'eager'; im.decoding = 'async'; } });
    SH.sec = sec;
  }
  const im = tile?.querySelector('img.anim-cover') || null;  // only the focused cover plays its animation
  if (SH.play !== im) {  // (a stopped one is hidden too: an image that loses its src shows as broken)
    if (SH.play) { SH.play.removeAttribute('src'); SH.play.style.display = 'none'; }
    if (im) { im.style.display = ''; im.src = im.dataset.anim; }
    SH.play = im;
  }
  if (SH.rows[SH.r]) SH.at[TABS[S.tab].name] = SH.rows[SH.r].id;
  shelvesPlace();
}
function shelfMove(dx, dy) {
  if (S.zone !== 0 || !SH.rows.length) return false;
  const row = SH.rows[SH.r], i = idx();
  if (dy) {
    const to = SH.rows[SH.r + dy];
    if (!to) return false;  // above the first shelf is the profile, below the last the buttons
    const col = i - (SH.off[shKey(row.id)] || 0);  // the same place across the screen, or the last cover if the shelf is shorter
    SH.r += dy; S.list = to.games;
    select(clamp((SH.off[shKey(to.id)] || 0) + col, 0, shCount(to) - 1));
  } else {
    const n = clamp(i + dx, 0, shCount(row) - 1);
    if (n === i) return true;
    select(n);
  }
  tick(760, .035, .022); save(); update();
  return true;
}
function shelvesOut() {  // the tab is changing: the shelves in view leave as the row's tiles do
  [...(SH.box?.querySelectorAll('.shelf') || [])].slice(Math.max(0, SH.r - 1), SH.r + 3).forEach(s => s.querySelectorAll('.tile').forEach(t => t.classList.add('out')));
}
// See all: the Library, on that store's, console's or collection's category (Playing: filtered to it)
function shelfSeeAll(m) {
  tick(880, .08);
  openLibraryPage();
  if (!LP.open) return;
  if (m.f) LP.f = { ...m.f };
  else { const at = m.platform ? LP.cats.findIndex(c => c.platform && c.name === m.cat) : LP.cats.findLastIndex(c => !c.platform && !c.genre && c.name === m.cat); if (at > 0) LP.cat = at; }
  renderLibraryPage();
}
// A side menu over Home (the game's menu, Quick Access) would hide a cover near the right: its shelf slides left until the
// cover clears the menu, and back when it closes (the menus' own classes on the body say when)
function shelfClear() {
  const b = document.body.classList, menu = b.contains('quick-open') && !$('#quick').classList.contains('pill') ? '#quick .q-inner' : b.contains('sys-open') ? '#syspanel .sp-box' : '';
  const key = menu && menu + SH.r + ':' + idx();
  if (key === SH.clearKey) return;
  SH.clearKey = key; SH.shift = 0;
  if (menu && SH.tile) SH.shift = Math.max(0, (SH.tile.getBoundingClientRect().right + innerHeight * .03 - (innerWidth - $(menu).getBoundingClientRect().width)) / uiScale());
  shelvesPlace();
}
new MutationObserver(() => { if (SH.on) shelfClear(); }).observe(document.body, { attributes: true, attributeFilter: ['class'] });
addEventListener('resize', () => { if (SH.on) shelvesPlace(false); });
new MutationObserver(() => { if (SH.on && SH.size && !SH.size.endsWith('x' + uiScale())) shelvesPlace(false); }).observe(document.documentElement, { attributes: true, attributeFilter: ['style'] });  // a new UI scale
applyHomeLayout();

// ---------- floaty selected cover ----------
// Floaty tiles applied to the selected cover: it rises, sways and bobs,
// leans the way you moved, and a sheen drifts over it. Every value is a damped spring (same stiffness and damping as
// the dashboard), so nothing snaps and it settles with a small overshoot. A mouse over it steers it like the dashboard.
const FLOAT = { stiff: 150, damp: 13, lean: 3, drift: 6, lift: 9, bob: 3, bobS: 3 };
const F = { el: null, s: null, raf: 0, last: 0, pointer: null, mv: { x: 0, y: 0 } };
const spr = (v = 0) => ({ v, vel: 0, to: v });
const calmMotion = matchMedia('(prefers-reduced-motion: reduce)');
function stepSpring(sp, dt, k = FLOAT.stiff, d = FLOAT.damp) {
  const a = k * (sp.to - sp.v) - d * sp.vel; sp.vel += a * dt; sp.v += sp.vel * dt;
  if (!Number.isFinite(sp.v) || !Number.isFinite(sp.vel)) { sp.v = sp.to; sp.vel = 0; }  // never let a bad value stick
}
const FLOAT_VARS = ['--fx', '--fy', '--rx', '--ry', '--sc', '--px', '--py', '--mx', '--my', '--glare'];
function clearFloat(el) { FLOAT_VARS.forEach(v => el.style.removeProperty(v)); el.removeAttribute('data-float'); }
function floatTo(el, dir) {
  if (!el || calmMotion.matches) return;
  if (F.el !== el) {
    if (F.el) clearFloat(F.el);
    // starts at the unselected size so it grows into place on the spring
    F.el = el; F.s = { x: spr(), y: spr(), rx: spr(), ry: spr(), sc: spr(1 / 1.1), px: spr(), py: spr(), mx: spr(50), my: spr(50), glare: spr() };
    el.setAttribute('data-float', '');
  }
  dir = Number(dir) || 0;   // no direction yet at startup
  F.s.ry.vel += dir * 75;   // a push the way you moved: it leans, then springs back
  F.s.x.vel += dir * 220;
  if (!F.raf) F.raf = requestAnimationFrame(floatFrame);
}
function floatFrame(now) {
  F.raf = 0;
  if (!F.el || !F.el.isConnected) { F.el = null; return; }
  if (!awake) return;  // wake() starts it again
  if (covered()) { F.last = now; F.raf = requestAnimationFrame(floatFrame); return; }
  const dt = Math.min(0.05, (now - (F.last || now)) / 1000), t = now / 1000, k = innerHeight / 1440, s = F.s;
  F.last = now;
  const active = S.zone === 0;
  // A slow, wandering "pointer" so the held cover sways; a real mouse over it takes over.
  let px = Math.sin(t * .55) * .5, py = Math.sin(t * .41 + 1) * .4;
  // Steering, strongest first: a mouse right over the tile, the right stick, then mouse motion anywhere
  // (Steam's desktop mode turns the right stick into mouse movement). Let go and it eases back.
  const gp = [...(navigator.getGamepads?.() || [])].find(Boolean);
  const sx = gp?.axes[2] || 0, sy = gp?.axes[3] || 0;
  F.mv.x *= Math.exp(-dt * 2.5); F.mv.y *= Math.exp(-dt * 2.5);
  if (F.pointer && now - F.pointer.t < 2500) {
    const r = F.el.getBoundingClientRect();
    px = clamp((F.pointer.x - r.left) / r.width, 0, 1) * 2 - 1;
    py = clamp((F.pointer.y - r.top) / r.height, 0, 1) * 2 - 1;
  } else if (Math.hypot(sx, sy) > 0.15) {
    px = clamp(sx, -1, 1); py = clamp(sy, -1, 1);
  } else if (Math.hypot(F.mv.x, F.mv.y) > 0.03) {
    px = F.mv.x; py = F.mv.y;
  }
  if (!active) px = py = 0;
  const bob = active ? Math.sin(t * 2 * Math.PI / FLOAT.bobS) * FLOAT.bob * k : 0;
  s.px.to = px; s.py.to = py;
  s.x.to = px * FLOAT.drift * k;
  s.y.to = (active ? -FLOAT.lift * k : 0) + py * FLOAT.drift * k * .6 + bob;
  s.rx.to = -py * FLOAT.lean; s.ry.to = px * FLOAT.lean;
  s.sc.to = active ? 1 : 1.04 / 1.1;
  s.glare.to = active ? 1 : 0;
  s.mx.to = 50 + px * 40; s.my.to = 50 + py * 40;
  for (const [key, sp] of Object.entries(s)) key === 'mx' || key === 'my' ? stepSpring(sp, dt, 90, 16) : stepSpring(sp, dt);  // the sheen trails a little
  const st = F.el.style;
  st.setProperty('--fx', s.x.v.toFixed(2) + 'px'); st.setProperty('--fy', s.y.v.toFixed(2) + 'px');
  st.setProperty('--rx', s.rx.v.toFixed(2) + 'deg'); st.setProperty('--ry', s.ry.v.toFixed(2) + 'deg');
  st.setProperty('--sc', s.sc.v.toFixed(4)); st.setProperty('--px', s.px.v.toFixed(3)); st.setProperty('--py', s.py.v.toFixed(3));
  st.setProperty('--mx', s.mx.v.toFixed(1) + '%'); st.setProperty('--my', s.my.v.toFixed(1) + '%');
  st.setProperty('--glare', clamp(s.glare.v, 0, 1).toFixed(3));
  F.raf = requestAnimationFrame(floatFrame);
}
strip.addEventListener('pointermove', e => { if (e.pointerType !== 'touch') F.pointer = { x: e.clientX, y: e.clientY, t: performance.now() }; }, { passive: true });
// Mouse motion over the empty screen acts like a stick: it tips the tile in the direction moved, then eases back.
// (Not over the buttons, the tabs or the top corner: those answer the mouse themselves, and the cover stays still.)
addEventListener('pointermove', e => {
  if (e.pointerType === 'touch' || e.target.closest?.('#strip, #buttons, footer, header')) return;
  F.mv.x = clamp(F.mv.x + (e.movementX || 0) / 90, -1, 1);
  F.mv.y = clamp(F.mv.y + (e.movementY || 0) / 90, -1, 1);
}, { passive: true });

// ---------- game art background ----------
// With "Home background: Game art", the selected game's wide art fills the screen and follows as you move. The art
// already decoded (the games either side are fetched ahead) swaps at once, so every game you pass shows; a game whose
// hero isn't known yet shows its cover (blurred) straight away and gets the hero when the helper has looked it up.
let lastSel = null, bgTimer = null, bgShown = null;
const HERO_CACHE = {}, HERO_DONE = {};  // id -> promise of the hero URL, and the URL once known ('' = none)
// An animated background comes as its still first frame (hero) plus the animation (heroAnim, kept in HERO_ANIM): the row
// preloads and shows the still, and the animation starts once the selection rests on the game (see animateBackground).
const HERO_ANIM = {};
const heroOf = g => HERO_CACHE[g.id] ??= (API ? api('/api/hero?id=' + encodeURIComponent(g.id)).then(r => { if (r.heroAnim) HERO_ANIM[g.id] = r.heroAnim; else delete HERO_ANIM[g.id]; return r.hero; }).catch(() => '') : Promise.resolve(''))
  .then(h => (HERO_DONE[g.id] = h || ''));
let animTimer = 0;
function animateBackground(g) {
  clearTimeout(animTimer);
  if (!g || !HERO_ANIM[g.id]) return;
  animTimer = setTimeout(() => {
    if (game()?.id !== g.id || !S.artBg) return;
    const url = HERO_ANIM[g.id], img = new Image();  // loaded before it fades in (never kept with the preloads: too big)
    img.src = url;
    img.decode().catch(() => {}).then(() => { if (game()?.id === g.id && S.artBg && img.naturalWidth) showBackground(g, url, true); });
  }, 500);
}
function applyBackgroundMode() {
  document.body.classList.toggle('art-bg', !!S.artBg);
  bgShown = null;
  if (S.artBg && game()) scheduleBackground(game(), 0); prefetchBackgrounds(); decodeCoversIdle();
}
// Images fetched and decoded ahead of time, so moving swaps at once.
const BG_READY = new Map(), BG_DONE = new Set();
function preloadArt(url) {
  if (!url) return Promise.resolve();
  if (!BG_READY.has(url)) {
    const img = new Image(); img.src = url;
    BG_READY.set(url, img.decode().then(() => BG_DONE.add(url)).catch(() => {}));
    if (BG_READY.size > 400) { const old = BG_READY.keys().next().value; BG_READY.delete(old); BG_DONE.delete(old); }
  }
  return BG_READY.get(url);
}
function prefetchBackgrounds() {
  if (!S.artBg) return;
  const i = idx();
  for (let d = 1; d <= 12; d++) for (const n of [S.list[i + d], S.list[i - d]]) {
    if (!n) continue;
    preloadArt(n.cover);  // covers are small: a dozen each side
    if (d <= 6) heroOf(n).then(h => preloadArt(h || n.cover));  // the wide heroes, six each side
  }
}
// One new layer crossfades over the one before it; never more than two alive, so a fast scroll can't pile them up.
function showBackground(g, url, hero) {
  if (url !== HERO_ANIM[g?.id]) animateBackground(g);  // a still on screen: its animation follows once the selection rests
  if (!url || bgShown === url) return;
  bgShown = url;
  const box = $('#gamebg'), layer = document.createElement('div');
  layer.className = 'gb' + (hero ? '' : ' soft');  // a portrait cover is blurred so it doesn't look stretched
  layer.style.backgroundImage = `url("${url}")`;
  const old = [...box.children];
  old.slice(0, -1).forEach(o => o.remove());
  box.appendChild(layer);
  setTimeout(() => { if (layer.isConnected && layer !== box.lastChild) layer.remove(); old.forEach(o => o.remove()); }, 600);
}
function scheduleBackground(g, delay = 120) {
  if (!S.artBg) return;
  clearTimeout(bgTimer);
  preloadArt(g.cover); prefetchBackgrounds();  // start fetching now; a slow hero lookup must not hold the neighbours up
  const hero = HERO_DONE[g.id];
  const best = hero === undefined ? null : hero || g.cover;
  if (best && BG_DONE.has(best)) { showBackground(g, best, !!hero); return; }  // ready: at once
  if (g.cover && BG_DONE.has(g.cover)) showBackground(g, g.cover, false);  // the cover now, the hero when it comes
  bgTimer = setTimeout(async () => {
    const h = await heroOf(g);
    if (game()?.id !== g.id) return;
    const url = h || g.cover;
    if (!url) return;
    if (!BG_DONE.has(g.cover) && g.cover && url !== g.cover) { preloadArt(g.cover).then(() => { if (game()?.id === g.id && bgShown !== url) showBackground(g, g.cover, false); }); }
    await preloadArt(url);
    if (game()?.id !== g.id) return;
    showBackground(g, url, !!h);
    prefetchBackgrounds();
  }, delay);
}

// ---------- actions ----------
function move(dx, dy) {
  if (S.busy) return;
  if (SH.on && shelfMove(dx, dy)) return;  // Shelves: along a shelf and between shelves (leaving the first or last one goes on below)
  if (dy) {
    const z = clamp(S.zone + dy, 0, 2);  // 0 the row, 1 the buttons, 2 the tabs (the profile is on Quick Access's bottom bar)
    if (z === S.zone) return;
    S.zone = z; tick(420, .06); update(); return;
  }
  if (S.zone === -1) return;
  if (S.zone === 0) {
    const n = clamp(idx() + dx, 0, S.list.length - 1);
    if (n === idx() || !S.list.length) return;
    select(n); tick(760, .035, .022);
  } else if (S.zone === 1) {
    const n = clamp(S.btn + dx, 0, BUTTONS.length - 1);
    if (n === S.btn) return;
    S.btn = n; tick(640, .04);
  } else return setTab(S.tab + dx);
  save(); update();
}
// ---------- startup intro: once each time the frontend opens, never on a page refresh ----------
// The intro (opening) and the outro (closing): one switch for both, Settings › Artwork & info › Intro.
function introOn() { try { return localStorage.getItem('fe-intro') !== 'off'; } catch { return true; } }
const outroEnabled = introOn;
function runIntro() {
  const el = $('#intro');
  let seen = false;
  try { seen = !!sessionStorage.getItem('fe-intro-seen'); sessionStorage.setItem('fe-intro-seen', '1'); } catch {}
  if (seen || !API || !introOn()) return el.remove();
  INTRO.open = true;
  el.addEventListener('pointerdown', () => endIntro(true), { once: true });  // a tap or click skips it, like any button
  api('/api/introsound', { play: true }).catch(() => {});
  // just the logo on black now: the wave is gone from the intro (the outro still has it)
  INTRO.timer = setTimeout(endIntro, 3700);
}
// Drawn live, after the look of the Kling test: a flat line of light swells into a wave of hairline contours that
// pinch together at drifting nodes around a soft icy core. Being drawn, it stays sharp at any resolution.
function introWave(c = $('#introwave'), clock = s => s, alive = () => !!$('#intro')) {  // clock: the wave's time from seconds shown (the outro runs it backwards)
  const dpr = devicePixelRatio || 1;
  c.width = Math.round(innerWidth * dpr); c.height = Math.round(innerHeight * dpr);  // device pixels, so the hairlines stay sharp when Windows scales the display
  const gl = c.getContext('webgl', { antialias: false, alpha: false });
  if (!gl) return false;
  const shader = (type, src) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  const prog = gl.createProgram();
  gl.attachShader(prog, shader(gl.VERTEX_SHADER, 'attribute vec2 p; varying vec2 v; void main() { v = p * .5 + .5; gl_Position = vec4(p, 0., 1.); }'));
  gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, `precision highp float; varying vec2 v; uniform float t, aspect, px, k;
    float grain(vec2 q) { return fract(sin(dot(q, vec2(12.9898, 78.233))) * 43758.5453); }
    void main() {
      float x = (v.x - .5) * aspect, y = v.y - .5, xk = x * k;  // xk: screens narrower than 16:9 still show as many crests
      float swell = smoothstep(.42, 1.75, t), A = .17 * swell * swell * (3. - 2. * swell) * (1. + .1 * smoothstep(3.2, 3.8, t));
      float line = 0., a = 0.;
      for (int i = 0; i < 36; i++) {
        float w = -1. + 2. * float(i) / 35.;            // each contour is the same wave at a different height
        a = sin(xk * 4.3 - t * 1.05) + .4 * sin(xk * 2.3 + t * .55 + 1.2);
        float b = .3 * sin(xk * 2.1 + t * .62 + w * 1.15);
        float d = abs(y - A * (w * a + b));
        line += (.35 + .65 * abs(w)) * px * 1.5 / (d + px * 1.5) * exp(-d * 90.);
      }
      float core = A * (.26 * a + .3 * sin(xk * 1.5 + t * .4));
      float d = abs(y - core);
      float body = abs(A * a) + .004, wide = exp(-d * d / (.5 * body * body + .0005)), tight = exp(-d * d / .00004);
      float flow = .6 + .4 * sin(xk * 2.3 - t * 1.4);      // brightness runs along the wave
      float band = exp(-pow((x - (t - 1.6) * 1.05) * 2.4, 2.));
      vec3 c = vec3(.4, .64, .95) * line * .34 + vec3(.28, .52, .9) * wide * .62 * flow + vec3(.86, .95, 1.) * tight * flow * .75;
      c *= 1. + 1.1 * band;
      float open = (t - .36) * aspect * .62;               // opens outward from the centre
      c *= smoothstep(open, open - .7 * min(1., aspect * 9. / 16.), abs(x)) * smoothstep(.36, 1., t);
      c = 1. - exp(-c * 1.5);
      c += (grain(gl_FragCoord.xy + t) - .5) / 255.;       // stops banding in the soft glow
      gl_FragColor = vec4(c, 1.);
    }`));
  gl.bindAttribLocation(prog, 0, 'p');
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return false;
  gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  gl.viewport(0, 0, c.width, c.height);
  gl.uniform1f(gl.getUniformLocation(prog, 'aspect'), c.width / c.height);
  gl.uniform1f(gl.getUniformLocation(prog, 'px'), 1 / c.height);
  gl.uniform1f(gl.getUniformLocation(prog, 'k'), Math.max(1, 16 / 9 / (c.width / c.height)));
  const uT = gl.getUniformLocation(prog, 't'), t0 = performance.now();
  const frame = now => {
    if (!alive()) return;
    gl.uniform1f(uT, clock((now - t0) / 1000));
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    requestAnimationFrame(frame);
  };
  requestAnimationFrame(frame);
  return true;
}
function endIntro(skipped) {
  if (!INTRO.open) return;
  INTRO.open = false; clearTimeout(INTRO.timer); hintsDraw();
  if (skipped === true) api('/api/introsound', { play: false }).catch(() => {});
  $('#intro').classList.add('out');
  setTimeout(() => $('#intro')?.remove(), 700);
}
let tabsPeekT;  // the platform row only shows while it's being used
function setTab(n) {
  n = clamp(n, 0, TABS.length - 1);
  if (n === S.tab || S.busy) return;
  S.tab = n; S.tabName = TABS[n].name; tick(560, .07); save();
  peekTabs();
  [...strip.children].forEach(t => t.classList.add('out'));
  if (SH.on) shelvesOut();
  setTimeout(() => buildRow(true), 180);
  [...$('#tabs').children].forEach((e, i) => e.classList.toggle('sel', i === S.tab));
  tabsInView();
}
function back() { if (S.zone !== 0) { S.zone = 0; tick(420, .06); update(); } else openSys(); }
// B on the home screen: a small menu to leave the frontend
// Beside the choices: the time, the song playing, friends online and the controller's battery. Anything missing is left out.
const infoRow = (label, value, sub) => `<div class="si"><small>${esc(label)}</small><div>${esc(value)}</div>${sub ? `<small>${esc(sub)}</small>` : ''}</div>`;
// The side menu with no game cover beside it
function sysMenu(title, items, meta = '', pill = false) {  // meta: a line under the title; pill: a row of choices beside the profile picture
  $('#quick .sys-info').innerHTML = ''; $('#quick .sys-time').innerHTML = '';
  openQuick({ title, cover: 'icon.png', group: '' });
  Q.items = items;
  $('#quick .q-meta').textContent = meta;
  $('#quick').classList.add('sys');  // no game here: no cover, just the choices
  $('#quick').classList.toggle('pill', pill);
  if (pill) { const r = $('.user .avatar').getBoundingClientRect(), z = innerWidth / document.documentElement.clientWidth || 1, q = $('#quick .q-inner').style; q.setProperty('--px', (r.right / z + r.width * .25) + 'px'); q.setProperty('--py', ((r.top + r.bottom) / 2 / z) + 'px'); }
  $('#quick .q-list').innerHTML = Q.items.map((it, j) => `<div class="q-item${it.warn ? ' warn' : ''}" data-i="${j}" style="animation-delay:${60 + j * 35}ms">${it.ic}<span>${qLabel(it)}</span></div>`).join('');
  quickFocus();
}
function quitFrontend() {
  playOutro(() => {
    if (window.pywebview?.api?.quit) window.pywebview.api.quit();
    else window.close();
  });
}
// The closing animation: the screen goes dark and the intro's wave plays backwards, folding into a line of light that
// closes to the middle, with the closing sound; then the window goes. Off with the Intro switch.
let outroOn = false;
function playOutro(done = () => {}) {
  if (outroOn) return;
  if (!API || !outroEnabled()) return done();
  outroOn = true;
  const el = document.createElement('div');
  el.id = 'outro'; el.innerHTML = '<canvas></canvas>';
  document.body.appendChild(el);
  api('/api/introsound', { play: true, outro: true }).catch(() => {});
  const SHOWN = 1.5, FROM = 2.9;  // the wave from fully open back to nothing, in a second and a half
  const drawn = introWave(el.querySelector('canvas'), s => Math.max(0, FROM * (1 - s / SHOWN)), () => el.isConnected);
  if (!drawn) el.classList.add('flat');  // no WebGL: the still wave fades
  raf2(() => el.classList.add('on'));
  setTimeout(done, SHOWN * 1000 + 250);
}
window.playOutro = playOutro;  // the tray's Exit asks for it too
let toastT;
// The app's own notifications: where they show is a setting (top left unless changed); top right hides the clock meanwhile
const TOAST_PLACES = () => [['top-left', T('Top left')], ['top-right', T('Top right')], ['bottom-left', T('Bottom left')], ['bottom-right', T('Bottom right')], ['bottom', T('Bottom middle')]];
const toastAt = () => TOAST_PLACES().some(([v]) => v === S.toastAt) ? S.toastAt : 'top-left';
const placeToast = () => { document.body.dataset.toast = toastAt(); };
function toast(msg, ms = 2200) {
  const t = $('#toast'); placeToast(); t.innerHTML = padText(esc(msg)); t.classList.add('on'); document.body.classList.add('toast-on');
  clearTimeout(toastT); toastT = setTimeout(() => { t.classList.remove('on'); document.body.classList.remove('toast-on'); }, ms);
}
async function activate() {
  if (S.busy) return;
  if (S.zone === 2) { S.zone = 0; return update(); }
  if (S.zone === -1) return openProfiles();
  if (S.zone === 1) {
    const b = BUTTONS[S.btn];
    tick(880, .08);
    if (b.run) b.run();  // the highlight stays on the button, so B comes back to it
    else toast(T('{name}: coming soon', { name: Tv(b.name) }));
    return;
  }
  const g = game();
  if (!g && shelfMore()) return shelfSeeAll(shelfMore());
  if (!g) return openPanel('libraries');
  openDetails(g);
}
// Unpacking happens after the launch call has answered, so a failure is only known by asking until it's finished.
async function watchUnpack(g) {
  for (;;) {
    await new Promise(res => setTimeout(res, 1500));
    let r;
    try { r = await api('/api/unpack?id=' + encodeURIComponent(g.id)); } catch { return; }
    if (r.error) return toast(T("{title} couldn't start: {error}", { title: g.title, error: r.error }), Math.max(5000, r.error.length * 70));
    if (r.unpacking) continue;
    if (r.note) toast(r.note, 6000);
    return void (g.lastPlayed = Date.now() / 1000);  // played once it's unpacked and started
  }
}
// The launch screen covers everything while it's up: B takes it down (and tells the helper to stop holding it on top)
let LAUNCH = null;
function cancelLaunch() {
  const l = LAUNCH;
  if (!l) return;
  if (API) api('/api/launching/cancel', { id: l.id }).catch(() => {});
  tick(420, .06); l.done();
}
// The program a console's games start in, as the emulator pages name it
async function emulatorName(g) {
  const d = P.data || await api('/api/settings').catch(() => null), p = d?.platforms?.find(x => x.name === g.system);
  if (!p?.emulator) return T('The emulator');
  return p.recommended && p.emulator.toLowerCase().includes(p.recommended.toLowerCase().split(' ')[0]) ? p.recommended : p.emulator;
}
// A console with no emulator yet: its page in Settings › Systems, where one is installed or chosen
async function openEmulatorFor(g) {
  await openPanel('systems');
  if (P.data?.platforms?.some(x => x.name === g.system)) { P.system = g.system; P.side = false; setView('system'); }
}
// The first time a profile plays in an emulator whose saves everyone shares: said before the game starts
function askShared(g, emulator) {
  sysMenu(g.title, [
    { ic: ICON_PLAY, label: T('Play'), run: () => launchGame(g, true) },
    { ic: icon('close'), label: T('Not now'), run: () => {} }],
    T('{emulator} has one set of saves for all profiles. Saving here can replace someone else’s save.', { emulator }));
}
async function launchGame(g, told) {  // told: it was said that the saves are shared, and Play was pressed
  if (S.busy || !g) return;
  if (RUN.has(g.id)) return resumeGame(g);  // never a second copy
  if (g.installed === false && INST[g.id]?.own && INST[g.id].state === 'downloading') return ownDownloadMenu(g.id, g.title);  // (on its way: Install is Stop now)
  // (add-ons hear of a start that is one: for a profile other than the first, once the helper has had nothing to say first)
  const starting = () => window.addonEmit?.('game:start', { game: { id: g.id, title: g.title, platform: g.platform, cover: g.cover } }), asked = API && !told && !!PROFILE.id;
  if (!asked) starting();
  // The game's own logo alone in the middle, over its art dimmed behind; its name in large type until (or unless) a
  // logo is found. Everything already looked up for the details screen is reused, so this is usually instant.
  const L = $('#launch'), bg = L.querySelector('.lbg'), logo = L.querySelector('.llogo'), title = L.querySelector('.lt');
  bg.style.cssText = g.cover ? `background-image:url("${g.cover}")` : `background:${colorOf(g)}`;
  L.classList.remove('has-logo', 'wide');
  logo.removeAttribute('src');
  title.textContent = g.title;
  L.querySelector('.ls').textContent = g.installed === false ? T('Opening install') : T('Launching');
  L.querySelector('.lh').textContent = (g.installed === false ? '' : T('The game is still starting.') + ' ') + T('Press {button} or tap to hide this screen.', { button: btn('b') });
  L.querySelector('.ln').textContent = API ? '' : T("Preview: games don't launch yet");
  heroOf(g).then(h => { if (h && L.classList.contains('on')) { bg.style.cssText = `background-image:url("${h}")`; L.classList.add('wide'); } });
  detailsFor(g)?.info.then(d => {
    if (!d?.logo || !L.classList.contains('on')) return;
    logo.onload = () => L.classList.add('has-logo');
    logo.src = d.logo;
  }).catch(() => {});
  S.busy = true; tick(440, .25, .05, 'triangle'); setTimeout(() => tick(880, .3, .04, 'triangle'), 120);
  L.classList.add('on');
  let over = false;
  const done = () => { if (over) return; over = true; L.classList.remove('on'); S.busy = false; if (LAUNCH?.id === g.id) LAUNCH = null; };
  LAUNCH = { id: g.id, done };
  if (API) {
    try {
      const r = await api('/api/launch', { id: g.id, told: !!told });
      if (r.savesShared) {
        const emulator = await emulatorName(g);
        if (!over) { done(); askShared(g, emulator); }  // (over: B took the launch screen down meanwhile)
        return;
      }
      if (asked) starting();
      if (r.unpacking) {  // a zipped game the emulator can't open: the helper unpacks it once, then starts it
        L.querySelector('.ls').textContent = T('Unpacking');
        watchUnpack(g);
      } else g.lastPlayed = Date.now() / 1000;
      if (r.note) toast(r.note, 6000);  // e.g. the game's display mode couldn't be used
      if (D.open && D.game?.id === g.id) renderStats();
    }
    catch (e) {
      done(); toast(e.message, Math.max(3500, e.message.length * 55));
      if (g.source === 'Emulators' && e.noEmulator) openEmulatorFor(g);
      return;
    }
    // Stays up until the game fills the screen, covering any emulator or launcher windows on the way
    const start = performance.now();
    for (;;) {
      await new Promise(res => setTimeout(res, 300));
      if (over) return;  // B took it down
      let r;
      try { r = await api('/api/launching?id=' + encodeURIComponent(g.id)); } catch { break; }
      if (r.exited) {  // gone at once, with no window: usually a missing BIOS or an emulator never set up
        const name = g.source === 'Emulators' ? await emulatorName(g) : g.title;
        toast(T('{name} closed straight away.', { name }) + ' ' + (g.source === 'Emulators' ? T('It may need a BIOS or first-time setup: open it once from Settings › Systems.') : T('Try starting it again.')), 8000);
      }
      if (r.failed) toast(r.failed, Math.max(5000, r.failed.length * 55));  // a Windows game on a Mac that couldn't start: why
      // (r.step: a Windows game on a Mac whose Steam is still starting, which takes a couple of minutes; the screen says nothing extra)
      if (!r.waiting || performance.now() - start > (r.step ? 660000 : 180000)) break;  // a first-time unpack can take a while
    }
    return done();
  }
  setTimeout(done, 3600);
}
// Refresh after returning from a game (new playtime, newly installed games).
let lastLoad = Date.now();
addEventListener('focus', async () => {
  if (!API || Date.now() - lastLoad < 20000 || P.open) return;
  lastLoad = Date.now();
  await loadLibrary(); buildRow(false);
  if (D.open) { D.game = LIB.find(x => x.id === D.game.id) || D.game; renderStats(); }
});

// Games dropped into the ROMs folder appear by themselves: the helper watches the folders and rescans, and this
// ping (which also keeps the helper alive) notices the new scan time. Waits while a menu is open, then catches up.
let libStamp = 0;
let pageStamp = 0;
let sysStamp = 0;
// ---------- library update progress ----------
// A big batch of ROMs takes a while to read and find covers for, and browsing meanwhile stutters (the helper is busy, and the
// library reloads at the end): a scan running over 2 seconds shows a window with how far it has got. B or A tucks it into a
// small pill in the corner, to keep browsing; the library reloads once, when the scan is done.
const SC = { polling: false, shown: false, mini: false };
const SC_PHASE = { games: T('Reading your games'), covers: T('Finding covers') };
const ACT = { scan: null, work: null, seen: {} };  // what the helper is busy with, for the status line (see statusDraw)
function scanTick() {
  if (SC.polling) return;
  SC.polling = true;
  const step = async () => {
    let p;
    try { p = await api('/api/scan'); } catch { p = { active: false }; }
    ACT.scan = p.active ? p : null;
    if (!p.active) { SC.polling = false; scanHide(); return watchLibrary(); }
    scanShow(p);
    setTimeout(step, 400);
  };
  step();
}
function scanShow(p) {
  // only over the home screen: a menu, a game launching or the intro has the screen to itself (a settings change scans while it says "Working…")
  const blocked = P.open || Q.open || SP.open || V.open || S.busy || INTRO.open || PT.open;
  if (p.seconds < 2 || blocked && !SC.shown) return;
  let box = $('#scanbox');
  if (!box) {
    box = document.createElement('div');
    box.id = 'scanbox';
    box.innerHTML = `<div class="sc-card"><h2>${T('Updating your library')}</h2><div class="sc-line"></div><div class="sc-bar"><i></i></div>
      <div class="sc-foot">${T('Press {a} or {b} to keep browsing while it finishes', { a: btn('a'), b: btn('b') })}</div></div><div class="sc-pill"><span></span><div class="sc-bar"><i></i></div></div>`;
    box.addEventListener('click', e => { e.stopPropagation(); SC.mini = !SC.mini; box.classList.toggle('mini', SC.mini); });
    document.body.appendChild(box);
  }
  SC.shown = true;
  box.classList.toggle('mini', SC.mini);
  const frac = p.total ? p.done / p.total : 0;
  box.querySelector('.sc-line').textContent = `${SC_PHASE[p.phase] || T('Working')}${p.total ? ' · ' + T('{done} of {total}', { done: p.done, total: p.total }) : '…'}`;
  box.querySelector('.sc-pill span').textContent = T('Updating library') + (p.total ? ` · ${Math.round(frac * 100)}%` : '…');
  box.querySelectorAll('.sc-bar').forEach(b => { b.classList.toggle('wait', !p.total); b.firstChild.style.width = `${frac * 100}%`; });
}
function scanHide() {
  SC.shown = false; SC.mini = false;
  $('#scanbox')?.remove();
}
let keyIn = false;  // this page has had the helper's key (then losing it is worth one reload, never more)
async function watchLibrary() {
  let r;
  try { r = await api(document.visibilityState === 'visible' ? '/api/ping?notice=1' : '/api/ping'); } catch { return; }  // (a low battery toast waits while the page is out of view)
  setOs(r.os);
  if (r.in) keyIn = true; else if (keyIn && r.in === false) return location.reload();  // the helper started again: the page gets its new key by opening again
  if (r.notice) toast(r.notice.sub ? `${r.notice.text} · ${r.notice.sub}` : r.notice.text, 8000);  // also over the lock screen: it says nothing about anyone
  if (r.restart) askRestart();  // Windows updates installed from Settings, in the background: Windows wants a restart
  if (r.locked) return lockScreen();
  if (LOCK.on) return location.reload();  // unlocked, or another profile chosen, on another screen
  setWork(r.work);
  if (r.profile != null && PROFILE.id != null && r.profile !== PROFILE.id) return profileReload();  // another screen chose another profile
  if (r.scan?.active) scanTick();
  // New page files: refresh by itself, but only on the plain home screen so nothing is interrupted
  if (r.page && pageStamp && r.page !== pageStamp) {
    if (!S.busy && S.zone === 0 && !document.body.className.match(/-open/)) return location.reload();
  } else pageStamp = r.page || pageStamp;  // a newer page waits for the home screen instead of being forgotten
  if (r.scanned && r.scanned !== sysStamp && P.open && QUEUE_VIEWS.includes(P.view) && !P.working) {  // a system added by itself shows up on an open Systems page
    sysStamp = r.scanned;
    try { P.data = await api('/api/settings'); renderPanel(); } catch {}
  }
  if (!r.scanned || r.scanned === libStamp || P.open || Q.open) return;
  const before = new Set(LIB.map(g => g.id));
  await loadLibrary(); buildRow(false);
  if (D.open) { D.game = LIB.find(x => x.id === D.game.id) || D.game; renderStats(); }
  const added = LIB.filter(g => !before.has(g.id) && !g.hidden);
  if (added.length) toast(added.length === 1 ? T('Added {title}', { title: added[0].title }) : T('Added {n} games', { n: added.length }), 3000);
}

// ---------- status line ----------
// A quiet line at the bottom left, opposite the button hints, while the helper works in the background: a library scan (from the scan's
// own quick poll), and from the ping every few seconds an emulator or launcher being installed or updated, artwork being fetched
// ("120 / 340") and the list of save locations being downloaded. It isn't shown over a page, a menu, the keyboard, a launch or the
// intro, and fades like the hints do. Work the ping saw once only isn't shown yet: a picture or two isn't worth a line.
function setWork(w) {
  const was = JSON.stringify(INST);
  INST = w?.installs || {};
  const dl = Object.values(INST).find(i => i.state === 'downloading') || Object.values(INST).find(i => i.state === 'staging');  // (a game being installed from a store)
  ACT.work = w ? { ...w, dl } : null;
  for (const k of ['install', 'art', 'saveList', 'dl']) ACT.seen[k] = ACT.work?.[k] ? (ACT.seen[k] || 0) + 1 : 0;
  if (JSON.stringify(INST) !== was) { paintInstalls(); if (P.open && P.view === 'downloads') renderPanel(); }
  statusIcons();
}
const statusLine = (what, done, total, pct) => total ? T('{what} {done} / {total}', { what, done, total }) : pct != null ? T('{what} {pct}%', { what, pct }) : T('{what}…', { what });
function statusText() {
  const w = ACT.work, s = ACT.scan, seen = k => ACT.seen[k] >= 2;
  if (s && !SC.shown) return statusLine(s.phase === 'covers' ? T('Finding covers') : T('Scanning libraries'), s.done, s.total);  // (the update window says it itself once it has come up)
  if (w?.install && seen('install')) {
    const i = w.install;
    return statusLine(i.update ? T('Updating {name}', { name: i.name }) : T('Installing {name}', { name: i.name }), 0, 0, i.progress != null ? Math.floor(i.progress) : null);
  }
  // (a game downloading from a store isn't said here: its cover counts up, and the download mark sits at the top right)
  if (w?.art && seen('art')) return statusLine(T('Getting artwork'), w.art.done, w.art.total);
  if (w?.saveList && seen('saveList')) return T('Downloading the list of save locations…');
  return '';
}
let statusHintW = -1;
function statusDraw() {
  const el = $('#status'), text = statusText();
  const away = INTRO.open || S.busy || PT.open || SC.shown && !SC.mini || [...document.body.classList].some(c => /-open$/.test(c) && c !== 'lib-open');  // Home and the Library only
  const on = !!text && !away;
  if (on) {
    if (text !== el.dataset.text) { el.dataset.text = text; el.lastChild.textContent = text; }
    // the hints' width is kept free: the line is cut short with an ellipsis before it gets there
    const bar = $('#hintbar'), w = bar.classList.contains('on') ? Math.ceil(bar.getBoundingClientRect().width / uiScale()) : 0;
    if (w !== statusHintW) { statusHintW = w; document.documentElement.style.setProperty('--hintw', `${w}px`); }
  }
  el.classList.toggle('on', on);
}

// ---------- game details ----------
// Opens on A / Enter: hero art, playtime, Play, trailers/screenshots and the game's news.
// Left column has two rows (buttons, media); right column is the news. The ⋯ button opens a small vertical menu.
const D = { open: false, game: null, data: null, col: 0, row: 0, a: 0, m: 0, n: 0, menu: false, mi: 0 };
const fmtTime = m => m >= 60 ? T('{h} h', { h: fixed(m / 60, m >= 6000 ? 0 : 1) }) : m ? T('{m} min', { m }) : T('Not yet');
// Today, Yesterday... count calendar days in the profile's time zone, not 24-hour periods
function fmtDate(ts) {
  if (!ts) return T('Never');
  const d = new Date(ts * 1000), z = zoneOpt(), ymd = t => new Date(t).toLocaleDateString('en-CA', z);  // YYYY-MM-DD
  const days = Math.round((Date.parse(ymd(Date.now())) - Date.parse(ymd(d))) / 864e5);
  if (days < 1) return T('Today');
  if (days < 2) return T('Yesterday');
  if (days < 7) return T('{n} days ago', { n: days });
  return d.toLocaleDateString(LOC('en-US'), { month: 'short', day: 'numeric', ...z, ...(ymd(d).slice(0, 4) !== ymd(Date.now()).slice(0, 4) && { year: 'numeric' }) });
}
const ICON_PLAY = '<svg viewBox="0 0 24 24" fill="currentColor"><path d="M7 4.5v15l13-7.5z"/></svg>';
const ICON_FILM = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"><rect x="3" y="5" width="18" height="14" rx="2.5"/><path d="M10 9.2v5.6l4.8-2.8z" fill="currentColor"/></svg>';
const ICON_MORE = '<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="5.5" cy="12" r="1.9"/><circle cx="12" cy="12" r="1.9"/><circle cx="18.5" cy="12" r="1.9"/></svg>';
function detailActions() {
  const g = D.game;
  return [
    { label: RUN.has(g.id) ? T('Resume') : g.installed === false ? installLabel(g) : T('Play'), html: ICON_PLAY, primary: true, run: () => launchGame(g) },
    ...(canPause(g) ? [{ label: T('Pause'), html: icon('bolt'), run: () => pauseGame(g) }] : []),
    ...(RUN.has(g.id) ? [{ label: T('Close game'), html: icon('close'), run: () => askClose(g) }] : []),
    ...(D.data?.trailers?.length ? [{ label: T('Watch trailer'), html: ICON_FILM, run: () => openViewer(0) }] : []),
    { label: '', html: ICON_MORE, more: true, run: () => { D.menu = true; D.mi = 0; renderActions(); } },
  ];  // no Back button: B (or Esc) goes back
}
const moreItems = () => gameItems(D.game, true);  // the ⋯ menu on the details page: the same list as the Y menu, and Status
// A game owned on several stores shows once: which store's copy Play and Install act on (the choice is kept)
function playFromMenu(g) {
  sysMenu(T('Play from'), g.copies.map(c => ({ label: `${c.source}${c.installed ? ' · ' + T('Installed') : ''}${c.id === g.id ? '  ✓' : ''}`, ic: icon('pad'), run: () => setPlayFrom(g, c) })));
}
async function setPlayFrom(g, c) {
  if (c.id === g.id) return;
  try { await api('/api/game/playfrom', { id: g.id, copy: c.id }); } catch (e) { return toast(e.message); }
  if (D.open) D.game = { ...D.game, id: c.id };  // the entry shown is now the other copy's
  await afterLibraryChange();
  toast(T('{title} plays from {store}', { title: g.title, store: c.source }));
}
// A resolution and refresh rate of this game's own: set as it starts, put back when it ends
async function gameDisplay(g) {
  let d;
  try { d = await api('/api/gamedisplay?id=' + encodeURIComponent(g.id)); } catch (e) { return toast(e.message); }
  const save = (w, h, hz) => api('/api/gamedisplay', { id: g.id, w, h, hz })
    .then(() => { g.display = w ? { w, h, hz } : null; const l = LIB.find(x => x.id === g.id); if (l) l.display = g.display; })
    .then(() => toast(w ? T('{title}: {w} × {h} at {hz} Hz', { title: g.title, w, h, hz }) : T('{title} keeps your usual display mode', { title: g.title }), 3500), e => toast(e.message));
  const mark = on => icon(on ? 'star' : 'sun');
  sysMenu(d.set ? T('Now {w} × {h}, {hz} Hz', { w: d.set.w, h: d.set.h, hz: d.set.hz }) : T('Display mode'), [
    { label: T('Same as the desktop'), ic: mark(!d.set), run: () => save(0, 0, 0) },
    ...[...d.modes].reverse().map(m => ({ label: `${m.w} × ${m.h}`, ic: mark(d.set?.w === m.w && d.set?.h === m.h),
      run: () => sysMenu(`${m.w} × ${m.h}`, [...m.hz].reverse().map(hz => ({ label: `${hz} Hz`, ic: mark(d.set?.w === m.w && d.set?.h === m.h && d.set?.hz === hz), run: () => save(m.w, m.h, hz) }))) })),
  ]);
}
// ---------- favourites and collections ----------
async function afterLibraryChange() {
  await loadLibrary(); renderTabs(); buildRow(false);
  if (D.open) D.game = LIB.find(x => x.id === D.game.id) || D.game;  // the ⋯ and Y menus read it
  refreshPages();
}
// The Library and Search pages drawn again after a game changed under them (favourite, new name, hidden)
function refreshPages() {
  if (LP.open) lpRefresh();
  if (SR.open && !SR.prompt) searchRun();
}
// A name of your own for a game, typed on the on-screen keyboard (or a real one), starting from the name it has now
// then, which game it is: Wikipedia's games by that name to pick from, so its details come from the right article
function renameGame(g) {
  openSearch(null, text => pickGameName(g, text.trim()), { id: 'rename', label: T('New name for {title}', { title: g.title }), max: 120 });
  $('#srq').value = g.title; searchRun();
}
async function pickGameName(g, typed) {
  if (!typed) return setGameName(g, '');  // empty: back to the game's own name
  toast(T('Looking for games by that name…'), 2500);
  let found = [], why = '';
  try { found = (await api('/api/game/names', { query: typed })).games || []; } catch { why = T('Couldn’t reach Wikipedia'); }
  if (!found.length) {  // nothing found (or no internet): the name as typed, and it says why there's no list
    if (typed === g.title) return toast(T('{reason}. The name is unchanged.', { reason: why || T('No games found by that name') }), 4000);
    await setGameName(g, typed);
    return toast(T('{reason}: renamed to {name} as typed', { reason: why || T('No games found by that name'), name: typed }), 4000);
  }
  sysMenu(T('Which game is it?'), [
    ...found.map(f => ({ label: f.about ? `${f.title} · ${f.about}` : f.title, ic: icon('pad'), run: () => setGameName(g, f.title, f.page) })),
    { label: T('Just call it “{name}”', { name: typed }), ic: icon('keyboard'), run: () => setGameName(g, typed) },
  ]);
}
async function setGameName(g, title, wiki = '') {
  if (title === g.title && wiki === (g.wikiPage || '')) return;
  try { await api('/api/game/rename', { id: g.id, title, wiki }); } catch (e) { return toast(e.message); }
  delete DCACHE[g.id];  // a new name can find other details
  await afterLibraryChange();
  if (D.open) renderDetails();  // its title, now
  toast(title ? T('Renamed to {name}', { name: title }) : T('Original name restored'));
}
async function setFavorite(g, favorite) {
  try { await api('/api/game/favorite', { id: g.id, favorite }); } catch (e) { return toast(e.message); }
  await afterLibraryChange();
  toast(favorite ? T('{title} added to Favourites', { title: g.title }) : T('{title} removed from Favourites', { title: g.title }));
}
const allCollections = () => [...new Set(LIB.flatMap(g => g.collections || []))].sort((a, b) => a.localeCompare(b));
function openCollections(g) {
  const mine = g.collections || [];
  sysMenu(T('Collections'), [
    ...allCollections().map(n => ({ label: n + (mine.includes(n) ? '  ✓' : ''), ic: icon('library'), run: () => setCollection(g, n, !mine.includes(n)) })),
    { label: T('New collection'), ic: icon('star'), run: () => openSearch(null, name => setCollection(g, name, true)) },
    { label: T('Close'), ic: icon('close'), run: () => {} },
  ]);
}
async function setCollection(g, name, member) {
  try { await api('/api/game/collection', { id: g.id, name, member }); } catch (e) { return toast(e.message); }
  await afterLibraryChange();
  toast(member ? T('{title} added to {collection}', { title: g.title, collection: name }) : T('{title} removed from {collection}', { title: g.title, collection: name }));
}
function openStatusMenu(g) {
  const mine = g.status || '', pick = (k, label) => ({ label: label + (mine === k ? '  ✓' : ''), ic: icon('target'), run: () => setStatus(g, k) });
  sysMenu(T('Status'), [pick('', Tv(N('Not set'))), ...STATUS_LIST.map(([k, label]) => pick(k, Tv(label)))], g.title);
}
async function setStatus(g, status) {
  try { await api('/api/game/status', { id: g.id, status }); } catch (e) { return toast(e.message); }
  await afterLibraryChange();
  if (D.open) renderStats();
  toast(status ? T('{title}: {status}', { title: g.title, status: statusLabel(status) }) : T('{title}: no status', { title: g.title }));
}
async function setHidden(g, hidden) {
  if (!API) return toast(T('Start the frontend with Start Frontend.bat to hide games'));
  const i = idx(), from = D.open ? D.from : null;  // the page the details were opened from
  try { await api('/api/game/hide', { id: g.id, hidden }); } catch (e) { return toast(e.message); }
  if (D.open) closeDetails();
  if (P.open) closePanel();
  await loadLibrary();
  buildRow(false);
  if (game()?.id !== g.id || hidden) { select(clamp(i, 0, S.list.length - 1)); update(); }  // stay near where the game was
  toast(hidden ? T('{title} hidden. Bring it back from Settings › Hidden games.', { title: g.title }) : T('{title} is back in your library', { title: g.title }), 3000);
  refreshPages();
  const l = from?.lib || (from?.page === 'lib' && from);
  if (l && hidden) { const shown = LP.shown || [], k = shown.findIndex(x => x.id === g.id); l.id = (shown[k + 1] || shown[k - 1])?.id; }  // the Library comes back on the game beside it
  if (from) backTo(from);
}
// Trailers first, then screenshots.
function mediaItems() {
  const d = D.data || {};
  const shots = d.screenshots || [];
  return [...(d.trailers || []).map(t => ({ kind: 'video', youtube: t.youtube, thumb: t.thumb, src: t.hls || t.mp4, alt: t.mp4, label: t.name || T('Trailer') })),
    ...shots.map(s => ({ kind: 'image', thumb: s.thumb, src: s.full, label: '' }))];
}
function renderActions() {
  D.a = Math.max(0, Math.min(D.a, detailActions().length - 1));  // a button went (the game closed): the highlight stays on one
  $('#details .d-actions').innerHTML = detailActions().map((b, i) => `<div class="d-btn${b.primary ? ' primary' : ''}${b.more ? ' more' : ''}" data-i="${i}">${b.html || ''}${b.label ? `<span>${esc(b.label)}</span>` : ''}${
    b.more && D.menu ? `<div class="d-menu">${moreItems().map((m, j) => `<div class="d-mi" data-j="${j}">${esc(m.label)}</div>`).join('')}</div>` : ''}</div>`).join('');
  // The column scrolls, so it clips the menu: below the buttons when it fits, else on the side with more room, scrolling
  // when even that is too short (many art rows on a 16:9 screen)
  const menu = $('#details .d-menu');
  if (menu) {
    const col = $('#details .d-left').getBoundingClientRect(), b = menu.parentElement.getBoundingClientRect(), z = uiScale();
    const need = menu.getBoundingClientRect().height + innerHeight * .012 * z, edge = innerHeight * .015;
    const below = Math.min(col.bottom, innerHeight) - edge - b.bottom, above = b.top - Math.max(col.top, 0) - edge;
    if (need > below) {
      if (above > below) menu.classList.add('up');
      if (need > Math.max(above, below)) Object.assign(menu.style, { maxHeight: (Math.max(above, below) - innerHeight * .012 * z) / z + 'px', overflowY: 'auto' });
    }
  }
  renderInstallNote();
  detailsFocus();
}
function heroLayer(url, blur, now) {
  const box = $('#details .d-hero'), layer = document.createElement('div');
  layer.className = 'xf' + (blur ? ' blur' : '');
  layer.style.cssText = `position:absolute;inset:0;opacity:${now ? 1 : 0};transition:opacity .9s ease;background:url("${url}") center 30%/cover no-repeat`;
  const old = [...box.children];
  box.appendChild(layer);
  raf2(() => layer.style.opacity = 1);
  setTimeout(() => old.forEach(o => o.remove()), 950);
}
// Details are fetched once per game and kept for 10 minutes; news comes separately so the screen fills in at once.
const DCACHE = {};
function detailsFor(g) {
  if (!API || !g) return null;
  const c = DCACHE[g.id];
  if (c && Date.now() - c.t < 600000) return c;
  const q = encodeURIComponent(g.id);
  const entry = { t: Date.now() };
  entry.info = api('/api/game?id=' + q).then(d => {
    if (!d?.description) entry.t = Date.now() - 540000;  // nothing found yet: asked again after a minute, not ten
    entry.d = d;  // kept, so the page opens with it already drawn (no empty page first)
    [d?.hero, d?.logo].filter(Boolean).forEach(u => { const im = new Image(); im.src = u; });  // in the browser's cache before the page opens
    return d;
  }).catch(e => { delete DCACHE[g.id]; throw e; });
  return DCACHE[g.id] = Object.assign(entry, {
    news: (g.source === 'Emulators' ? Promise.resolve([]) : api('/api/game/news?id=' + q).then(r => r.news).catch(() => [])).then(n => (entry.newsD = n)) });  // emulated games show achievements instead
}
let prefetchTimer;
function schedulePrefetch(g) { clearTimeout(prefetchTimer); prefetchTimer = setTimeout(() => afterSetup(() => detailsFor(g)), 450); }  // while browsing the row (and not before setup is done)
async function openDetails(g, from = null) {  // from: the Library or Search page it was opened on, which B goes back to
  if (!g) return;
  Object.assign(D, { open: true, game: g, data: null, col: 0, row: 0, a: 0, m: 0, n: 0, menu: false, mi: 0, from });
  window.addonEmit?.('game:details', { game: { id: g.id, title: g.title, platform: g.platform, cover: g.cover } });
  clearTimeout(D.closing); document.body.classList.remove('details-closing');
  document.body.classList.add('details-open');
  tick(520, .09);
  const c = detailsFor(g);
  $('#details .d-hero').innerHTML = '';
  // Already fetched (while browsing the row, or opened before): drawn at once with its art, so nothing flashes. Otherwise
  // the blurred cover and the title first, filled in when the details arrive.
  if (c?.d) { D.data = { ...c.d, ...(c.newsD ? { news: c.newsD } : {}) }; heroLayer(c.d.hero || g.cover, c.d.hero ? !!c.d.heroSoft : true, true); }
  else if (g.cover) heroLayer(g.cover, true);
  renderDetails();
  if (!c) return;
  // still this game's page: by id, as a library reload (a rescan, Add to favourites) puts a new copy of the game in D.game
  const still = () => D.open && D.game?.id === g.id;
  c.info.then(d => {
    if (!still()) return;
    const had = D.data;
    D.data = { ...d, news: D.data?.news ?? d.news };
    const same = had && had.hero === d.hero && had.description === d.description;  // drawn with these already: not again
    if (d.hero && !had?.hero) { const im = new Image(); im.onload = () => still() && heroLayer(d.hero, !!d.heroSoft); im.src = d.hero; }
    if (!same) renderDetails();
    if (d.achPending) api('/api/game/achievements?id=' + encodeURIComponent(g.id)).then(r => {
      d.achPending = false; d.achievements = r.achievements;
      if (still()) { D.data.achievements = r.achievements; D.data.achPending = false; renderStats(); renderNews(); }
    }).catch(() => {});
  }).catch(e => toast(e.message));
  c.news.then(news => {
    if (!still() || D.data?.news === news) return;  // drawn with this news already
    D.data = { ...(D.data || {}), news };
    renderNews();
  });
}
function closeDetails() { if (D.open) window.addonEmit?.('game:details:close', { game: D.game ? { id: D.game.id, title: D.game.title } : null }); D.open = false; document.body.classList.remove('details-open'); tick(420, .06);
  // the page fades out over the home screen, which is back at once underneath: a home screen fading in can't draw its
  // buttons' blur until it's fully shown, so they flashed see-through
  document.body.classList.add('details-closing'); clearTimeout(D.closing); D.closing = setTimeout(() => document.body.classList.remove('details-closing'), 450); }
function renderDetails() {
  const g = D.game, d = D.data, root = $('#details');
  const logo = root.querySelector('.d-logo');
  const wantLogo = d?.logo && (!g.renamed || d.logoPicked) ? d.logo : '';  // the game's logo in place of its name (a name of your own stays as text, unless you picked a logo)
  if (logo.dataset.for !== g.id + '|' + wantLogo) {  // only redrawn when it changes, so it doesn't blink
    logo.dataset.for = g.id + '|' + wantLogo;
    const im = wantLogo ? new Image() : null;
    if (im) { im.alt = g.title; im.src = wantLogo; }
    if (im?.complete && im.naturalWidth) { logo.innerHTML = ''; logo.appendChild(im); }  // already loaded: straight in
    else {
      logo.innerHTML = `<h1>${esc(g.title)}</h1>`;
      if (im) im.onload = () => { if (D.game?.id === g.id && logo.dataset.for === g.id + '|' + wantLogo) { logo.innerHTML = ''; logo.appendChild(im); } };
    }
  }
  const metaLine = root.querySelector('.d-meta');
  metaLine.innerHTML = '<span class="d-mt"></span>';  // one line: the words shorten with … when long, the score stays at the end
  metaLine.firstChild.textContent = [g.system || g.group, ...(d?.genres || []), d?.developer].filter(Boolean).join('   ·   ');
  metaLine.insertAdjacentHTML('beforeend', scoreBadges(d));  // at the end of the line, which never shortens them
  root.querySelector('.d-desc').textContent = d?.description || '';
  if (D.row === -2 && !descCut()) D.row = 0;  // the text came out shorter: nothing left to open
  const shots = mediaItems().map((m, i) => `<div class="d-media${m.kind === 'video' ? ' video' : ''}" data-i="${i}"><img src="${esc(m.thumb)}" alt="" loading="lazy">${m.kind === 'video' ? `<span class="pb">${ICON_PLAY}</span>` : ''}</div>`).join('');
  if (root.querySelector('.d-shots').dataset.html !== shots) { root.querySelector('.d-shots').dataset.html = shots; root.querySelector('.d-shots').innerHTML = shots; }  // unchanged: left alone
  renderNews();
  renderStats();
  renderActions();
}
// The scores at the end of a game's line: Metacritic's critics (out of 100) and its players (out of 10), each as Settings › Review scores says
function scoreBadges(d) {
  const mc = S.score !== false && d?.metacritic, us = S.scoreUsers !== false && d?.userScore;
  return (mc ? `<span class="d-mc ${mc >= 75 ? 'good' : mc >= 50 ? 'mixed' : 'bad'}" title="${esc(T('Metacritic score'))}">${mc}<small>Metacritic</small></span>` : '')
    + (us ? `<span class="d-mc ${us >= 7.5 ? 'good' : us >= 5 ? 'mixed' : 'bad'}" title="${esc(T('User score'))}">${(+us).toFixed(1)}<small>${esc(T('User score'))}</small></span>` : '');
}
// Emulated games have no news: that column is their RetroAchievements list.
const isEmu = () => D.game?.source === 'Emulators';
const achList = () => isEmu() && D.data?.achievements?.items?.length ? D.data.achievements.items : null;
function renderNews() {
  const d = D.data, news = $('#details .d-news'), ach = achList();
  const hideSection = isEmu() ? !ach && d?.raConnected !== false : !d?.news?.length;  // with RetroAchievements not connected, it says how
  $('#details .d-right').classList.toggle('no-content', hideSection);
  if (hideSection) {
    news.innerHTML = '';
    $('#details .d-newshead').textContent = '';
    if (D.col === 1) D.col = 0;
    detailsFocus();
    return;
  }
  $('#details .d-newshead').textContent = !isEmu() ? T('News') : ach ? T('Achievements') + ' · ' + T('{done} of {total}', { done: d.achievements.done, total: d.achievements.total }) : T('Achievements');
  news.innerHTML = !API ? `<div class="d-empty">${T('News appears when the frontend is started with Start Frontend.bat.')}</div>`
    : isEmu() && !ach ? `<div class="d-empty">${!d || d.achPending ? T('Loading achievements…')
        : d.raConnected === false ? T('Connect RetroAchievements in Settings › Accounts to see achievements for this game.')
        : T('No RetroAchievements set found for this game.')}</div>`
    : ach ? ach.map((a, i) => `<div class="d-item d-ach${a.earned ? ' got' : ''}" data-i="${i}" style="animation-delay:${Math.min(i, 12) * 50}ms">
        <img src="${esc(a.badge)}" alt="" loading="lazy" onerror="this.replaceWith(Object.assign(document.createElement('span'), { className: 'ap-noicon' }))"><div class="nb"><div class="nt">${esc(a.title)}</div><div class="ns">${esc(a.desc)}</div>
        <div class="nd">${T('{n} points', { n: a.points })}${a.earned ? ' · ' + T('Unlocked {date}', { date: esc(fmtDate(Date.parse(a.earned.replace(' ', 'T') + 'Z') / 1000)) }) + (a.hardcore ? ' · ' + T('Hardcore') : '') : ''}</div></div></div>`).join('')
    : !Array.isArray(d?.news) ? `<div class="d-empty">${T('Loading news…')}</div>`
    : d.news.length ? d.news.map((n, i) => `<div class="d-item" data-i="${i}" style="animation-delay:${i * 70}ms">
        ${newsImage(n, i) ? `<div class="ni" style="background-image:url(&quot;${esc(newsImage(n, i))}&quot;)"></div>` : ''}
        <div class="nb"><div class="nd">${esc(fmtDate(n.date))}${n.source ? ' · ' + esc(n.source) : ''}</div><div class="nt">${esc(n.title)}</div><div class="ns">${esc(n.summary)}</div></div></div>`).join('')
    : `<div class="d-empty">${T('No news found for this game.')}</div>`;
  detailsFocus();
}
function renderStats() {
  const g = D.game, d = D.data;
  const stats = [[N('Playtime'), fmtTime(g.minutes || 0)], [N('Last played'), fmtDate(g.lastPlayed)]];
  if (d?.achievements?.total > 0) stats.push([N('Achievements'), `${d.achievements.done} / ${d.achievements.total}`]);
  if (d?.released) stats.push([N('Released'), d.released]);
  if (g.status) stats.push([N('Status'), statusLabel(g.status)]);
  if (D.players?.id === g.id && D.players.n != null) stats.push([N('Playing now'), D.players.n.toLocaleString(LOC('en-US'))]);
  else if (API && D.players?.id !== g.id) {
    D.players = { id: g.id, n: null };  // Steam's live count, filled in when it arrives
    api('/api/game/players?id=' + encodeURIComponent(g.id)).then(r => { if (D.open && D.game.id === g.id && r.players != null) { D.players.n = r.players; renderStats(); } }).catch(() => {});
  }
  $('#details .d-stats').innerHTML = stats.map(([k, v]) => `<div class="d-stat${k === 'Achievements' && hasAchList() ? ' ach' : ''}"><b>${esc(v)}</b><span>${Tv(k)}</span></div>`).join('');
  detailsFocus();
}
// The description is cut after six lines. When it is, it can be focused (up from the buttons) and A reads it whole
const descCut = () => { const e = $('#details .d-desc'); return !!e && e.scrollHeight > e.clientHeight + 1; };
function openDescription() {
  const text = D.data?.description || '';
  openReader({ title: D.game.title, source: T('About this game'), summary: text, body: text.split(/\n+/).filter(Boolean).map(t => ({ t: 'p', text: t })) });
}
function detailsFocus() {
  const left = D.col === 0 && !D.menu;
  const desc = $('#details .d-desc');
  desc.classList.toggle('cut', descCut());
  desc.classList.toggle('sel', left && D.row === -2);
  document.querySelectorAll('#details .d-btn').forEach((e, i) => e.classList.toggle('sel', left && D.row === 0 && i === D.a));
  $('#details .d-stat.ach')?.classList.toggle('sel', left && D.row === -1);
  document.querySelectorAll('#details .d-btn.more').forEach(e => e.classList.toggle('open', D.menu));
  document.querySelectorAll('#details .d-mi').forEach((e, i) => e.classList.toggle('sel', !!D.menu && i === D.mi));
  const mi = $('#details .d-mi.sel'), menu = mi?.parentElement;  // a menu too tall for the column scrolls inside itself
  if (mi && menu.scrollHeight > menu.clientHeight) menu.scrollTop = clamp(menu.scrollTop, mi.offsetTop + mi.offsetHeight - menu.clientHeight + 8, mi.offsetTop - 8);
  document.querySelectorAll('#details .d-media').forEach((e, i) => e.classList.toggle('sel', left && D.row === 1 && i === D.m));
  document.querySelectorAll('#details .d-item').forEach((e, i) => e.classList.toggle('sel', D.col === 1 && i === D.n));
  $('#details .d-media.sel')?.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' });
  if (left && D.row < 1) {  // a column taller than the screen goes back to the top, unless that would leave Play below it
    const col = $('#details .d-left'), el = D.row === -2 ? null : $(D.row === 0 ? '#details .d-btn.sel' : '#details .d-stat.ach');
    const c = col.getBoundingClientRect(), k = c.height / col.offsetHeight || 1;  // screen pixels per pixel of the (zoomed) column
    if (el && el.getBoundingClientRect().bottom - c.top + col.scrollTop * k > col.clientHeight * k) el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    else col.scrollTo({ top: 0, behavior: 'smooth' });
  }
  $('#details .d-item.sel')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}
const newsCount = () => D.data?.news?.length || achList()?.length || 0;
function detailsMove(dx, dy) {
  const state = () => [D.col, D.row, D.a, D.m, D.n, D.menu, D.mi].join();
  const before = state(), nA = detailActions().length, nM = mediaItems().length, nN = newsCount();
  if (D.menu) {  // vertical ⋯ menu: up/down choose, sideways closes it
    if (dy) D.mi = clamp(D.mi + dy, 0, moreItems().length - 1);
    else { D.menu = false; renderActions(); }
  } else if (D.col === 1) {
    if (dx < 0) D.col = 0;
    else if (dy) D.n = clamp(D.n + dy, 0, nN - 1);
  } else if (D.row === -2) {  // the cut-off description, the top of the column
    if (dy > 0) D.row = hasAchList() ? -1 : 0;
    else if (dx > 0 && nN) D.col = 1;
  } else if (D.row === -1) {  // the Achievements card above the buttons
    if (dy > 0) D.row = 0;
    else if (dy < 0 && descCut()) D.row = -2;
    else if (dx > 0 && nN) D.col = 1;
  } else if (D.row === 0) {
    if (dx) { const n = D.a + dx; if (n >= nA) { if (nN) D.col = 1; } else D.a = clamp(n, 0, nA - 1); }
    else if (dy > 0 && nM) D.row = 1;
    else if (dy < 0 && (hasAchList() || descCut())) D.row = hasAchList() ? -1 : -2;
  } else {
    if (dx) { const n = D.m + dx; if (n >= nM) { if (nN) D.col = 1; } else D.m = clamp(n, 0, nM - 1); }
    else if (dy < 0) D.row = 0;
  }
  if (before !== state()) { tick(D.col ? 700 : 640, .04); detailsFocus(); }
}
function detailsBack() {
  if (D.menu) { D.menu = false; tick(420, .05); return renderActions(); }
  closeDetails();
  backTo(D.from);
}
// The page details were opened from, as it was: its category, order and game, or the search and its result
function backTo(from) {
  const l = from?.lib || (from?.page === 'lib' && from);
  if (l) {
    openLibraryPage(l.mode);
    if (!LP.open) return;
    LP.f = l.f || {}; LP.cat = Math.max(0, LP.cats.findIndex(c => c.name === l.cat)); LP.sort = l.sort; LP.zone = 'grid';
    LP.i = Math.max(0, lpItems().findIndex(g => g.id === l.id));
    renderLibraryPage();
  }
  if (from?.page === 'search') {
    openSearch(from.scope);
    $('#srq').value = from.q; searchRun();
    const r = SR.results.findIndex(g => g.id === from.id);
    if (r >= 0) { SR.zone = 'res'; SR.r = r; searchFocus(); }
  }
}
const lpState = () => ({ page: 'lib', mode: LP.mode, cat: LP.cats[LP.cat]?.name, sort: LP.sort, f: LP.f, id: (LP.shown || lpItems())[LP.i]?.id });
// Posts without a picture borrow one of the game's screenshots.
function newsImage(n, i) {
  const shots = D.data?.screenshots || [];
  return n.image || (shots.length ? shots[i % shots.length].thumb : D.data?.hero || '');
}
function detailsActivate() {
  tick(880, .08);
  if (D.menu) { const it = moreItems()[D.mi]; D.menu = false; renderActions(); return it?.run(); }
  if (D.col === 1) {
    if (achList()) return openAchievements(achList()[D.n]);  // an emulated game's column is its achievements
    const n = D.data?.news?.[D.n]; return n && openReader(n, newsImage(n, D.n));
  }
  if (D.row === 1) return openViewer(D.m);
  if (D.row === -1) return openAchievements();
  if (D.row === -2) return openDescription();
  detailActions()[D.a]?.run();
}

// ---------- achievements page ----------
// Opened from the Achievements card on the details screen: progress, then every achievement (Steam or
// RetroAchievements) with its icon, description and unlock date. LB/RB switch All / Unlocked / Locked.
const AP = { open: false, view: 'all', i: 0 };
const hasAchList = () => !!D.data?.achievements?.items?.length;
const achDate = a => a.earned && a.earned !== 'unlocked' ? fmtDate(Date.parse(a.earned.replace(' ', 'T') + 'Z') / 1000) : '';
function achShown() {
  const items = D.data?.achievements?.items || [];
  const got = items.filter(a => a.earned).sort((a, b) => (b.earned > a.earned) - (b.earned < a.earned)), locked = items.filter(a => !a.earned);
  return AP.view === 'got' ? got : AP.view === 'locked' ? locked : [...got, ...locked];  // newest unlocks first
}
function openAchievements(item) {  // item: the one to highlight
  if (!hasAchList()) return;
  AP.open = true; AP.view = 'all'; AP.i = 0;
  if (item) AP.i = Math.max(0, achShown().indexOf(item));
  document.body.classList.add('ach-open'); tick(600, .07); renderAchievements();
}
function closeAchievements() { AP.open = false; document.body.classList.remove('ach-open'); tick(420, .06); }
function achTab(dir) {
  const views = ['all', 'got', 'locked'], n = clamp(views.indexOf(AP.view) + dir, 0, 2);
  if (views[n] !== AP.view) { AP.view = views[n]; AP.i = 0; tick(760, .04); renderAchievements(); }
}
function renderAchievements() {
  const a = D.data.achievements, g = D.game, pct = a.total ? Math.round(a.done / a.total * 100) : 0;
  const points = a.items.reduce((s, x) => s + (x.points || 0), 0), gotPoints = a.items.filter(x => x.earned).reduce((s, x) => s + (x.points || 0), 0);
  $('#achpage .ap-head').innerHTML = `<div class="ap-title"><h1>${esc(g.title)}</h1><div class="np-sub">${T('{source} achievements', { source: esc(a.source || '') })}${points ? ' · ' + T('{got} of {total} points', { got: gotPoints, total: points }) : ''}</div></div>
    <div class="ap-prog"><div class="ap-count">${T('<b>{done}</b> of {total}', { done: a.done, total: a.total })} · ${pct}%</div><div class="ap-bar"><i style="width:${pct}%"></i></div></div>`;
  const n = { all: a.items.length, got: a.done, locked: a.items.length - a.done };
  $('#achpage .al-tabs').innerHTML = [['all', T('All')], ['got', T('Unlocked')], ['locked', T('Locked')]].map(([k, label]) =>
    `<div class="al-tab${AP.view === k ? ' sel' : ''}" data-k="${k}">${label}<span>${n[k]}</span></div>`).join('');
  const shown = achShown();
  $('#achpage .ap-grid').innerHTML = shown.length ? shown.map((x, i) => `<div class="ap-card${x.earned ? ' got' : ''}" data-i="${i}" style="animation-delay:${Math.min(i, 16) * 25}ms">
      <img src="${esc(x.badge)}" alt="" loading="lazy" onerror="this.replaceWith(Object.assign(document.createElement('span'), { className: 'ap-noicon' }))"><div class="nb"><div class="nt">${esc(x.title)}</div>${x.desc ? `<div class="ns">${esc(x.desc)}</div>` : ''}
      <div class="nd">${[x.earned ? (achDate(x) ? T('Unlocked {date}', { date: esc(achDate(x)) }) : T('Unlocked')) : T('Locked'), x.hardcore ? T('Hardcore') : '', x.points ? T('{n} points', { n: x.points }) : '',
        x.rarity != null ? T('{pct}% of players', { pct: x.rarity < 10 ? fixed(x.rarity, 1) : Math.round(x.rarity) }) : ''].filter(Boolean).join(' · ')}</div></div></div>`).join('')
    : `<div class="d-empty">${AP.view === 'got' ? T('Nothing unlocked yet.') : T('All unlocked!')}</div>`;
  achFocus();
}
function achFocus() {
  document.querySelectorAll('#achpage .ap-card').forEach(e => e.classList.toggle('sel', +e.dataset.i === AP.i));
  $('#achpage .ap-card.sel')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}
function achMove(dx, dy) {
  const cards = [...document.querySelectorAll('#achpage .ap-card')];
  const cols = cards.filter(e => e.offsetTop === cards[0]?.offsetTop).length || 1;
  const n = clamp(AP.i + dx + dy * cols, 0, cards.length - 1);
  if (n !== AP.i) { AP.i = n; tick(700, .03); achFocus(); }
}
$('#achpage').addEventListener('click', e => {
  const t = e.target.closest('.al-tab'), c = e.target.closest('.ap-card');
  if (t) { AP.view = t.dataset.k; AP.i = 0; renderAchievements(); }
  else if (c) { AP.i = +c.dataset.i; achFocus(); }
});
$('#details .d-stats').addEventListener('click', e => { if (e.target.closest('.d-stat.ach')) { D.col = 0; D.row = -1; detailsFocus(); openAchievements(); } });

// ---------- trailer & screenshot viewer ----------
// Left/right flips through trailers and screenshots; A plays/pauses a trailer.
const V = { open: false, i: 0, items: [] };
// A trailer starts quiet (20%) and your own recordings at full volume (100%); each is remembered from one video to the next
const volKey = m => m?.capture ? 'recordingVolume' : 'trailerVolume';
const viewerVol = m => { const v = S[volKey(m)]; return typeof v === 'number' && Number.isFinite(v) ? clamp(v, 0, 1) : m?.capture ? 1 : 0.2; };
function openViewer(i, items = mediaItems()) {  // the details screen's media, or any list (the album)
  V.items = items;
  if (!V.items.length) return;
  V.open = true;
  document.body.classList.add('viewer-open');
  $('#viewer .v-strip').innerHTML = V.items.map((m, j) => `<div class="v-thumb${m.kind === 'video' ? ' video' : ''}" data-i="${j}"><img src="${esc(m.thumb)}" alt="" loading="lazy"></div>`).join('');
  showMedia(i);
}
let youtubeReady;
function loadYouTubePlayer() {
  if (window.YT?.Player) return Promise.resolve();
  if (!youtubeReady) youtubeReady = new Promise((resolve, reject) => {
    window.onYouTubeIframeAPIReady = resolve;
    const script = document.createElement('script');
    script.src = 'https://www.youtube.com/iframe_api';
    script.onerror = e => { youtubeReady = null; script.remove(); reject(e); };  // offline for a moment: tried again next time
    document.head.appendChild(script);
  });
  return youtubeReady;
}
function showMedia(i) {
  V.i = (i + V.items.length) % V.items.length;
  const m = V.items[V.i], stage = $('#viewer .v-stage');
  stopVideo();
  themesQuiet(m.kind === 'video');  // a trailer has its own sound: theme music waits
  if (m.youtube) {
    stage.innerHTML = '<div id="youtube-trailer"></div>';
    loadYouTubePlayer().then(() => {
      if (!V.open || V.items[V.i] !== m) return;
      V.youtube = new YT.Player('youtube-trailer', { host: 'https://www.youtube-nocookie.com', videoId: m.youtube,
        playerVars: { playsinline: 1, rel: 0, origin: location.origin },
        events: {
          onReady: event => { event.target.setVolume(Math.round(viewerVol(m) * 100)); if (S.trailerMuted) event.target.mute(); event.target.playVideo(); },
          onError: () => toast(T('This trailer is unavailable or its publisher has disabled embedded playback.'), 6000),
        } });
    }).catch(() => toast(T('Could not load the trailer player. Check your connection.')));
  } else if (m.kind === 'video') {
    stage.innerHTML = '<video controls autoplay playsinline></video>';
    const v = stage.querySelector('video');
    v.volume = viewerVol(m);
    v.muted = S.trailerMuted === true;
    v.addEventListener('volumechange', () => { S[volKey(m)] = v.volume; S.trailerMuted = v.muted; save(); });
    // Steam streams trailers (HLS); if this browser can't, fall back to the MP4 copy older trailers have.
    v.onerror = () => { if (m.alt && !v.src.includes(m.alt)) v.src = m.alt; else toast(T('This trailer can’t be played here')); };
    v.src = m.src;
  } else {  // fill the stage; small pictures (DS/GBA screenshots) scale up with crisp pixels
    stage.innerHTML = `<img src="${esc(m.src)}" alt="">`;
    const im = stage.querySelector('img');
    im.onload = () => im.classList.toggle('px', im.naturalWidth < 800);
  }
  $('#viewer .v-label').innerHTML = `<span class="v-badge${m.kind === 'video' ? ' video' : ''}">${esc(m.badge || (m.kind === 'video' ? T('Trailer') : T('Screenshot')))}</span>${m.label ? `<span class="v-name">${esc(m.label)}</span>` : ''}${m.capture ? `<button class="v-more" aria-label="${esc(T('Delete this'))}">${icon('more')}</button>` : ''}`;
  document.querySelectorAll('#viewer .v-thumb').forEach((e, j) => e.classList.toggle('sel', j === V.i));
  $('#viewer .v-thumb.sel')?.scrollIntoView({ inline: 'center', block: 'nearest', behavior: 'smooth' });
  tick(660, .05);
}
function stopVideo() {
  if (V.youtube) { try { S.trailerVolume = V.youtube.getVolume() / 100; S.trailerMuted = V.youtube.isMuted(); save(); V.youtube.destroy(); } catch {} V.youtube = null; }
  const v = $('#viewer video');
  if (v) { v.onerror = null; v.pause(); v.removeAttribute('src'); v.load(); }
}
function closeViewer() { stopVideo(); $('#viewer .v-stage').innerHTML = ''; V.open = false; document.body.classList.remove('viewer-open'); themesQuiet(false); tick(420, .06); }
// Theme music (the add-on's) is silent while a video plays here or while any game is running
function themesQuiet(video) {
  const was = document.body.classList.contains('video-playing');
  document.body.classList.toggle('video-playing', video);
  if (was !== video) window.addonEmit?.(video ? 'video:start' : 'video:stop');
}
// While a video plays, up and down set its volume and left and right skip 10 seconds; otherwise left and right browse
function viewerPlaying() {
  if (V.youtube?.getPlayerState) return [1, 3].includes(V.youtube.getPlayerState());  // playing, or buffering
  const v = $('#viewer video');
  return !!v && !v.paused && !v.ended;
}
function viewerChip(html) {
  const c = $('#viewer .v-chip');
  c.innerHTML = html; c.classList.add('on');
  clearTimeout(viewerChip.t); viewerChip.t = setTimeout(() => c.classList.remove('on'), 1200);
}
function viewerSide(dir) {
  if (!viewerPlaying()) return showMedia(V.i + dir);
  const yt = V.youtube?.getPlayerState && V.youtube, v = $('#viewer video');
  if (yt) yt.seekTo(Math.max(0, yt.getCurrentTime() + dir * 10), true);
  else v.currentTime = clamp(v.currentTime + dir * 10, 0, v.duration || v.currentTime + 10);
  viewerChip(`${dir < 0 ? '−' : '+'}10 s`);
}
function viewerVolume(dir) {
  if (!viewerPlaying()) return;
  const m = V.items[V.i], yt = V.youtube?.getPlayerState && V.youtube, v = $('#viewer video');
  const to = clamp(Math.round(((yt ? yt.getVolume() / 100 : v.volume) + dir * .05) * 100) / 100, 0, 1);
  if (yt) {  // (a YouTube player reports no change of its own, so it's kept here)
    yt.setVolume(Math.round(to * 100));
    if (dir > 0 && yt.isMuted()) yt.unMute();
    S[volKey(m)] = to; S.trailerMuted = yt.isMuted(); save();
  } else { v.volume = to; if (dir > 0) v.muted = false; }  // (the video's own volumechange keeps it)
  viewerChip(`${icon('volume')}<div class="hub-bar"><i style="width:${Math.round(to * 100)}%"></i></div><b>${Math.round(to * 100)}</b>`);
}
function viewerToggle() { if (V.youtube?.getPlayerState) { V.youtube.getPlayerState() === 1 ? V.youtube.pauseVideo() : V.youtube.playVideo(); return; } const v = $('#viewer video'); if (v) v.paused ? v.play() : v.pause(); }
// A screenshot's box fills the stage, so the dark beside the picture is still the <img>: a click there closes too
function besidePicture(e) {
  const im = e.target;
  if (!im.matches?.('.v-stage img') || !im.naturalWidth) return false;
  const r = im.getBoundingClientRect(), k = Math.min(r.width / im.naturalWidth, r.height / im.naturalHeight);
  return Math.abs(e.clientX - r.left - r.width / 2) > im.naturalWidth * k / 2 || Math.abs(e.clientY - r.top - r.height / 2) > im.naturalHeight * k / 2;
}
$('#viewer').addEventListener('click', e => {
  const th = e.target.closest('.v-thumb');
  if (e.target.closest('.v-more')) return viewerMore();
  if (th) showMedia(+th.dataset.i);
  else if (e.target.closest('.v-arrow.l')) showMedia(V.i - 1);
  else if (e.target.closest('.v-arrow.r')) showMedia(V.i + 1);
  else if (e.target === $('#viewer') || e.target.classList.contains('v-stage') || besidePicture(e)) closeViewer();
});
async function refreshDetails() {
  if (!D.open || !API) return;
  const g = LIB.find(x => x.id === D.game.id) || D.game;
  delete DCACHE[g.id];
  try {
    const d = await detailsFor(g).info;
    D.game = g; D.data = { ...d, news: D.data?.news ?? d.news };
    if (d.hero) heroLayer(d.hero, !!d.heroSoft);  // a screenshot standing in for art is softened
    else if (g.cover) heroLayer(g.cover, true);  // a background reset to none: the blurred cover, as when details open
    else $('#details .d-hero').innerHTML = '';
    renderDetails();
  } catch (e) { toast(e.message); }
}

// ---------- news reader ----------
// Shows a whole post inside the frontend. The helper sends plain text and image blocks, never Steam's markup.
const R = { open: false };
function openReader(n, image) {
  const body = (n.body || []).filter((b, i) => !(i < 4 && b.t === 'img' && b.src === n.image));
  $('#reader .r-article').innerHTML = `${image ? `<img class="r-hero" src="${esc(image)}" alt="">` : ''}
    <div class="r-meta">${[n.date && fmtDate(n.date), n.source].filter(Boolean).map(esc).join(' · ')}</div>
    <h1 class="r-title">${esc(n.title)}</h1>
    ${n.state === 'update' ? `<button class="r-update" type="button">${T('Update to {version}', { version: esc(n.version) })} <span>${esc(btn('a'))}</span></button>` : ''}
    <div class="r-body">${body.map(b => b.t === 'img' ? `<img src="${esc(b.src)}" alt="" loading="lazy">`
      : b.t === 'h' ? `<h2>${esc(b.text)}</h2>` : b.t === 'li' ? `<li>${esc(b.text)}</li>` : `<p>${esc(b.text)}</p>`).join('') || `<p>${esc(n.summary)}</p>`}</div>`;
  $('#reader .r-scroll').scrollTop = 0;
  readerZoom(0);
  document.querySelectorAll('#reader .r-zoom span').forEach((s, i) => { s.textContent = btnName(i ? 'rb' : 'lb'); });  // the zoom buttons, as this controller (or keyboard) names them
  R.open = true; R.update = n.state === 'update';  // a newer release: A installs it
  document.body.classList.add('reader-open');
  tick(600, .07);
}
// Zoom a post in or out for reading from the sofa: RB in, LB out (the bumpers come through from every controller,
// a Steam Controller's too), Ctrl + the mouse wheel, or the right stick; 100% to 250%. Each post opens at 100%
function readerZoom(by = 0) {
  R.zoom = by === 0 ? 1 : clamp(Math.round(((R.zoom || 1) + by) * 100) / 100, 1, 2.5);
  // eases from the size shown now to the new one, keeping the reading spot steady
  const el = $('#reader'), sc = $('#reader .r-scroll'), from = R.shown || 1, to = R.zoom, t0 = performance.now();
  cancelAnimationFrame(R.zoomRaf);
  const step = t => { const k = Math.min(1, (t - t0) / 260), e = 1 - Math.pow(1 - k, 3), z = from + (to - from) * e;
    const keep = sc && sc.scrollHeight > sc.clientHeight ? sc.scrollTop / (sc.scrollHeight - sc.clientHeight) : 0;
    R.shown = z; el.style.setProperty('--rz', z);
    if (sc && sc.scrollHeight > sc.clientHeight) sc.scrollTop = keep * (sc.scrollHeight - sc.clientHeight);
    if (k < 1) R.zoomRaf = requestAnimationFrame(step); };
  R.zoomRaf = requestAnimationFrame(step);
  $('#reader .r-zoom').lastChild.textContent = R.zoom === 1 ? ' ' + T('Zoom') : ` ${Math.round(R.zoom * 100)}%`;
}
// A post's pictures show once fully loaded (Steam's big ones arrive blurry first, and a slow or cut-off download left them
// that way); one that fails is tried once more
$('#reader').addEventListener('load', e => { if (e.target.tagName === 'IMG') e.target.classList.add('ok'); }, true);
$('#reader').addEventListener('error', e => {
  const im = e.target; if (im.tagName !== 'IMG') return;
  if (im.dataset.retry) return void (im.style.display = 'none');  // still failing: no empty space left in the post
  im.dataset.retry = 1; setTimeout(() => { im.src = im.src + (im.src.includes('?') ? '&' : '?') + 'r=1'; }, 1500);
}, true);
$('#reader').addEventListener('wheel', e => { if (e.ctrlKey) { e.preventDefault(); readerZoom(e.deltaY < 0 ? .1 : -.1); } }, { passive: false });
$('#reader .r-zoom').addEventListener('click', () => readerZoom(0));
function readerUpdate() { closeReader(); updateNow('install'); }
$('#reader').addEventListener('click', e => { if (e.target.closest('.r-update')) readerUpdate(); });
function closeReader() { R.open = false; document.body.classList.remove('reader-open'); tick(420, .06); }
// Scrolling with a controller glides at a steady speed for as long as the direction is held (the presses repeat while
// it's held: each one keeps the glide going), then eases to a stop. A single press moves a short way.
function readerScroll(steps) {
  const el = $('#reader .r-scroll');
  R.dir = Math.sign(steps); R.held = performance.now(); R.speed = Math.max(R.speed || 0, Math.abs(steps) > 1 ? 3 : 1);
  if (R.glide) return;
  let v = 0, last = performance.now();
  const step = now => {
    const dt = Math.min(50, now - last); last = now;
    const holding = now - R.held < 420;  // the first repeat comes about 0.4 s after the press
    const want = holding ? R.dir * innerHeight * 1.1 * R.speed : 0;  // screen heights per second
    v += (want - v) * Math.min(1, dt / (holding ? 120 : 110));
    const before = el.scrollTop;
    el.scrollTop += v * dt / 1000;
    if (!R.open || (!holding && Math.abs(v) < 20) || (el.scrollTop === before && Math.abs(v) > 20 && now - R.held > 60)) { R.glide = 0; R.speed = 0; return; }
    R.glide = requestAnimationFrame(step);
  };
  R.glide = requestAnimationFrame(step);
}
$('#details').addEventListener('click', e => {
  const mi = e.target.closest('.d-mi'), ds = e.target.closest('.d-desc'), b = e.target.closest('.d-btn'), md = e.target.closest('.d-media'), n = e.target.closest('.d-item');
  if (mi) { D.mi = +mi.dataset.j; return detailsActivate(); }
  if (ds && descCut()) { D.menu = false; D.col = 0; D.row = -2; detailsFocus(); return detailsActivate(); }
  if (b) { D.menu = false; D.col = 0; D.row = 0; D.a = +b.dataset.i; detailsFocus(); return detailsActivate(); }
  if (md) { D.menu = false; D.col = 0; D.row = 1; D.m = +md.dataset.i; detailsFocus(); return detailsActivate(); }
  if (n) { D.menu = false; D.col = 1; D.n = +n.dataset.i; detailsFocus(); return detailsActivate(); }
  if (D.menu) { D.menu = false; renderActions(); }
});

// ---------- news page: the latest news across your Steam games, and What's new in Ultra Front End (LB / RB) ----------
const NP = { open: false, items: [], i: 0, tab: 'games', games: null, updates: null, upErr: '', version: '' };
const NEWS_TABS = [['games', T('Game news')], ['new', T('What’s new')]];
// The Store is the same page with its own tabs
const STORE_TABS = [['disc', T('Discover')], ['price', T('Prices')], ['wish', T('Wishlist')], ['cal', T('Calendar')]];
// An empty wishlist has no tab. Remembered, so the tabs don't jump about when the Store opens
let HAS_WISH = false;
try { HAS_WISH = localStorage.getItem('fe-wish') === 'on'; } catch {}
const pageTabs = () => NP.store ? STORE_TABS.filter(t => t[0] !== 'wish' || HAS_WISH) : NEWS_TABS;
const checkWishlist = () => api('/api/wishlist/deals').then(r => {
  if (r.new && r.new !== STORE_DOT) { STORE_DOT = r.new; drawButtons(); }
  if (r.has === HAS_WISH) return;
  HAS_WISH = r.has;
  try { localStorage.setItem('fe-wish', r.has ? 'on' : 'off'); } catch {}
  if (!NP.open || !NP.store) return;
  if (!r.has && NP.tab === 'wish') { NP.tab = 'disc'; NP.i = 0; renderNewsPage(); loadNewsTab(); } else drawPageTabs();
}).catch(() => {});
const drawPageTabs = () => { $('#newspage h1').textContent = NP.store ? T('Store') : T('News');
  $('#newspage').classList.toggle('store', !!NP.store);
  $('#newspage').classList.toggle('prices', !!NP.store && NP.tab === 'price');
  $('#newspage').classList.toggle('cal', !!NP.store && NP.tab === 'cal');
  $('#newspage').classList.toggle('spot', !!NP.store && NP.tab === 'disc');  // the Store's tabs are a nav bar with a search button
  const tabs = pageTabs().map(([k, label]) => `<div class="al-tab${NP.tab === k ? ' sel' : ''}" data-k="${k}">${label}</div>`).join('');
  $('#newspage .al-tabs').innerHTML = NP.store ? `<b class="st-name">${T('Store')}</b>${tabs}<div class="st-find">${btn('y')}&ensp;${T('Search')}</div>` : tabs; };
// Search from anywhere in the Store: the answers are on Prices
function storeSearch() {
  if (NP.tab !== 'price') { NP.tab = 'price'; NP.i = 0; NP.deal = null; renderNewsPage(); loadNewsTab(); }
  if (NP.price?.connected === false) return connectItad();
  openSearch(null, priceSearch, { label: T('Game to price'), max: 80 });
}
const RELEASE_STATE = { installed: T('Installed'), update: T('Update ready') };
let newsReq = null, whatsReq = null;
// After an update the News button has a dot, and News opens on What's new, until its notes have been seen
function openStorePage() {
  if (!API) return toast(T('Start the frontend with Start Frontend.bat to see the store'));
  openPage(true, STORE_DOT && HAS_WISH ? 'wish' : 'disc');
  if (API) checkWishlist();
}
async function openNewsPage(tab) {
  if (!API) return toast(T('Start the frontend with Start Frontend.bat to see news'));
  openPage(false, tab || (NEWS_DOT ? 'new' : 'games'));
}
function openPage(store, tab) {
  NP.store = store; NP.open = true; NP.i = 0; NP.tab = tab; NP.deal = null;
  document.body.classList.add('news-open');
  tick(600, .07);
  renderNewsPage(); loadNewsTab();
}
async function loadNewsTab() {
  const tab = NP.tab;
  if (tab === 'wish') {
    try { NP.wish = await api('/api/wishlist'); if (STORE_DOT) { STORE_DOT = 0; drawButtons(); } } catch (e) { NP.wish = { items: [], error: e.message, connected: true }; }
  } else if (tab === 'disc') {
    try { NP.disc = await api('/api/discover'); } catch (e) { NP.disc = { items: [], error: e.message }; }
  } else if (tab === 'price') {
    try { NP.price = await api('/api/prices'); } catch (e) { NP.price = { items: [], error: e.message, connected: true }; }
  } else if (tab === 'cal') {
    try { NP.cal = await api('/api/calendar'); } catch (e) { NP.cal = { items: [], error: e.message }; }
  } else if (tab === 'new') {
    try {
      whatsReq ??= api('/api/whatsnew').finally(() => setTimeout(() => whatsReq = null, 600000));
      const r = await whatsReq;
      NP.updates = r.items; NP.upErr = r.error || ''; NP.version = r.version || '';
      if (!r.items?.length) whatsReq = null;  // nothing to show (offline, say): asked again next time
      // the dot goes once the notes are actually on screen, not when they couldn't load
      if (NEWS_DOT && r.items?.length && NP.open && NP.tab === 'new') { NEWS_DOT = 0; drawButtons(); api('/api/whatsnew', {}).catch(() => {}); }
    } catch (e) { NP.upErr = e.message; NP.updates ??= []; whatsReq = null; }
  } else {
    try {
      newsReq ??= api('/api/news').finally(() => setTimeout(() => newsReq = null, 600000));
      const r = await newsReq;
      NP.games = r.news; NP.gamesDown = !!r.offline;
      if (r.offline) newsReq = null;  // not kept: asked again next time
    } catch (e) { NP.games ??= []; newsReq = null; toast(e.message); }  // (asked again next time, not in ten minutes)
  }
  if (NP.open && NP.tab === tab) renderNewsPage();
}
// A Store game you already have in any library (Steam, Epic, GOG, Xbox and the rest), by Steam number or by name
const plainName = t => String(t || '').toLowerCase().normalize('NFKD').replace(/[^a-z0-9]/g, '');
function ownedGame(n) {
  const name = plainName(n?.name);
  if (!name) return null;
  const mine = LIB.filter(g => g.source !== 'Emulators' && g.source !== 'Cloud' && ((n.appid && g.appid === n.appid) || plainName(g.title) === name));
  return mine.find(g => g.installed) || mine[0] || null;
}
const ownedNote = g => T('In your {store} library', { store: g.source });
// A Discover row's name: the helper keeps them in English (they're kept on disk and compared), shown in the page's language
const rowName = r => r.startsWith('Because you played ') ? T('Because you played {title}', { title: r.slice(19) }) : Tv(r);
function playOwned(g) { closeNewsPage(); launchGame(g); }
// Shops whose games land in a launcher you already use
const LAUNCHER_SHOPS = { Steam: /^steam$/i, Epic: /epic/i, GOG: /^gog/i, Xbox: /microsoft/i, EA: /^ea\b/i, Ubisoft: /ubisoft/i, 'Battle.net': /blizzard|battle\.net/i, Rockstar: /rockstar/i };
const usedShop = name => LIB.some(g => LAUNCHER_SHOPS[g.source]?.test(name));
// The Store's cards for Steam, GOG and Epic games share one layout: discount on the picture, price below, as on Prices
const steamCard = (n, i, tag, note, good) => { const have = ownedGame(n); return `<div class="np-card pr-game" data-i="${i}" style="animation-delay:${Math.min(i, 16) * 40}ms">
  <div class="ni" style="background-image:url(&quot;${esc(n.image)}&quot;)">${have ? `<span class="pr-tag">${T('Owned')}</span>` : tag ? `<span class="pr-tag">${esc(tag)}</span>` : ''}${n.off ? `<span class="pr-cut">-${n.off}%</span>` : ''}</div>
  <div class="nb"><div class="nt">${esc(n.name)}</div>
    <div class="pr-price">${n.price ? `<span class="pr-now">${esc(Tv(n.price))}</span>` : ''}${n.off && n.was ? `<s>${esc(n.was)}</s>` : ''}</div>
    <div class="pr-shop">${shopLogo(n.shop || 'Steam')}<span>${esc(n.shop || 'Steam')}</span></div>
    <div class="nd${good ? ' pr-low' : ''}">${esc(have ? ownedNote(have) : note || '')}</div></div></div>`; };
// Store › Discover, "Spotlight": the chosen game fills the page, with one of Steam's rows of games along the bottom
const spotting = () => NP.store && NP.tab === 'disc';
const spotRows = () => [...new Set(NP.items.map(n => n.shelf))];
// The "Because you played" rows share one shelf, taking turns; each game keeps its own reason above its name
function spotItems(all) {
  const items = all.filter(n => n.epic || !ownedGame(n));
  const mine = [...new Set(items.map(n => n.row))].filter(r => r.startsWith('Because you played')).map(r => items.filter(n => n.row === r));
  const picked = Array.from({ length: Math.max(0, ...mine.map(r => r.length)) }, (_, k) => mine.map(r => r[k]).filter(Boolean)).flat();
  return [...picked.map(n => ({ ...n, shelf: N('Picked for you') })), ...items.filter(n => !n.row.startsWith('Because you played')).map(n => ({ ...n, shelf: n.row }))];
}
const SPOT_READY = new Map();
function spotPreload(urls) {
  for (const url of urls) if (url && !SPOT_READY.has(url)) { const im = new Image(); im.src = url; im.decode?.().catch(() => {}); SPOT_READY.set(url, im); }
}
const spotArt = n => !n.appid ? `url(&quot;${esc(n.image)}&quot;)` : `${n.hero ? `url(&quot;${esc(n.hero)}&quot;), ` : ''}url(&quot;https://shared.steamstatic.com/store_item_assets/steam/apps/${encodeURIComponent(n.appid)}/library_hero.jpg&quot;), url(&quot;${esc(n.image)}&quot;)`;  // newer games have no wide art: their header shows
function renderDiscover() {
  NP.btn = null;
  const d = NP.disc, grid = $('#newspage .np-grid');
  NP.items = spotItems(d?.items || []);
  NP.i = clamp(NP.i, 0, Math.max(0, NP.items.length - 1));
  $('#newspage .np-sub').textContent = '';
  drawPageTabs();
  if (!NP.items.length) { grid.innerHTML = `<div class="d-empty">${d ? esc(d.error || T('Nothing here yet.')) : T('Finding games…')}</div>`; return; }
  grid.innerHTML = '<div class="spot-back"></div><div class="spot-info"></div><div class="spot-shelf"><h3></h3><div class="spot-tiles"></div><div class="spot-next"></div></div>';
  drawSpot();
}
function drawSpot() {
  const n = NP.items[NP.i], tiles = $('#newspage .spot-tiles');
  if (!n || !tiles) return;
  const back = $('#newspage .spot-back'), art = spotArt(n);
  if (back.dataset.art !== art) { back.dataset.art = art; back.innerHTML = `<div style="background-image:${art}"></div>`; }  // the same game again (onto its buttons, a scroll past the top): no fade, no blink
  const have = ownedGame(n);
  $('#newspage .spot-info').innerHTML = `<div class="spot-why">${esc(have ? ownedNote(have) : n.until ? T('{row} · until {date}', { row: rowName(n.row), date: new Date(n.until + 'T12:00:00').toLocaleDateString(LOC(undefined), { day: 'numeric', month: 'long' }) }) : rowName(n.row))}</div><h2>${esc(n.name)}</h2>
    <div class="pr-price">${n.off ? `<span class="pr-cut">-${n.off}%</span>` : ''}<span class="pr-now">${esc(Tv(n.price) || (n.soon ? T('Coming soon') : ''))}</span>${n.off && n.was ? `<s>${esc(n.was)}</s>` : ''}</div>
    <div class="spot-btns"><button class="spot-btn${NP.btn === 1 ? '' : ' main'}" data-a="steam">${T('View game')}</button><button class="spot-btn${NP.btn === 1 ? ' main' : ''}" data-a="compare">${T('Compare prices')}</button></div>`;
  $('#newspage .spot-btns').classList.toggle('on', NP.btn != null);
  // the neighbours' art, so moving along or between rows shows it at once
  spotPreload([-1, 1, 2, 3, 4].map(k => NP.items[NP.i + k]?.hero).concat(spotRows().map(r => NP.items.find(g => g.shelf === r)?.hero), NP.items.map(g => g.image)));
  $('#newspage .spot-shelf h3').textContent = rowName(n.shelf);
  // the row below peeks in, faded, so there's something to say it's there; a click goes down to it
  const next = $('#newspage .spot-next'), below = spotRows()[spotRows().indexOf(n.shelf) + 1] || '';
  if (next.dataset.row !== below) {
    next.dataset.row = below;
    next.innerHTML = below ? `<h3>${esc(rowName(below))}</h3><div>${NP.items.filter(g => g.shelf === below).slice(0, 10).map(g => `<div class="spot-tile" style="background-image:url(&quot;${esc(g.image)}&quot;)"></div>`).join('')}</div>` : '';
    next.onclick = () => { NP.btn = null; spotMove(0, 1); };
  }
  if (tiles.dataset.row !== n.shelf) {
    tiles.dataset.row = n.shelf;
    tiles.innerHTML = NP.items.map((g, i) => g.shelf === n.shelf ? `<div class="spot-tile" data-i="${i}" style="background-image:url(&quot;${esc(g.image)}&quot;)" aria-label="${esc(g.name)}"></div>` : '').join('') + '<i class="spot-end"></i>';  // room for the last game to reach the start
    tiles.scrollLeft = 0;
  }
  let el = null;
  tiles.querySelectorAll('.spot-tile').forEach(t => { const on = +t.dataset.i === NP.i; t.classList.toggle('sel', on); if (on) el = t; });
  if (el) {  // the row slides so the chosen game is always first. Worked out from its place, as the sizes are still changing
    const first = tiles.firstElementChild, place = [...tiles.children].indexOf(el);
    const other = [...tiles.querySelectorAll('.spot-tile')].find(t => t !== el);
    const step = parseFloat(other ? getComputedStyle(other).flexBasis : getComputedStyle(first).flexBasis) + (parseFloat(getComputedStyle(tiles).columnGap) || 0);
    tiles.scrollTo({ left: place * step, behavior: 'smooth' });
  }
}
// Left and right along the row; up and down to the next row, where you were in it
function spotMove(dx, dy) {
  const n = NP.items[NP.i];
  if (!n) return;
  const rows = spotRows(), at = rows.indexOf(n.shelf);
  if (NP.btn != null) {  // on the buttons: left and right between them, down back to the row, up to the row above
    if (dx) { const b = clamp(NP.btn + dx, 0, 1); if (b !== NP.btn) { NP.btn = b; tick(700, .04); drawSpot(); } return; }
    if (dy > 0) { NP.btn = null; tick(700, .04); return drawSpot(); }
    if (!at) return;
    NP.btn = null;  // and on to the row above
  } else if (dy < 0) { NP.btn = 0; tick(700, .04); return drawSpot(); }
  let to = NP.i;
  if (dx && NP.items[NP.i + dx]?.shelf === n.shelf) to = NP.i + dx;
  if (dy) {
    const row = rows[at + dy];
    if (row) {
      (NP.at ??= {})[n.shelf] = NP.i;
      to = NP.items[NP.at[row]]?.shelf === row ? NP.at[row] : NP.items.findIndex(g => g.shelf === row);
    }
  }
  if (to !== NP.i) { NP.i = to; tick(700, .04); drawSpot(); }
}
// The mouse wheel moves down and up the rows; a sideways swipe, a tilted wheel or Shift+wheel moves along one
let spotWheel = 0;
$('#newspage').addEventListener('wheel', e => {
  if (!spotting()) return;
  e.preventDefault();
  const along = e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY), d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
  if (!d || performance.now() - spotWheel < (along ? 110 : 250)) return;
  spotWheel = performance.now();
  NP.btn = null;
  const at = NP.i, rows = spotRows();
  // (no further up than the first row: from there the buttons are for the keys and controller)
  if (along) spotMove(Math.sign(d), 0);
  else if (rows[rows.indexOf(NP.items[NP.i]?.shelf) + Math.sign(d)]) { NP.btn = d < 0 ? 0 : null; spotMove(0, Math.sign(d)); }
  if (NP.i === at) drawSpot();
}, { passive: false });
// ---------- the Store's own game page: everything about a game here, and the shop only opens when you buy ----------
const GP = { open: false, n: null, d: null, zone: 0, b: 0, m: 0 };
const gpRoot = document.body.appendChild(Object.assign(document.createElement('div'), { id: 'gamepage' }));
const gpMedia = () => [...(GP.d?.trailers || []).map(t => ({ kind: 'video', thumb: t.thumb, src: t.hls || t.mp4, alt: t.mp4, label: t.name || T('Trailer') })),
  ...(GP.d?.screenshots || []).map(s => ({ kind: 'image', thumb: s.thumb, src: s.full, label: '' }))];
function gpButtons() {
  const n = GP.n, have = ownedGame(n), shop = n.epic ? 'Epic' : n.shop || 'Steam';
  return [
    have ? { label: have.installed ? T('Play') : T('Install'), run: () => { closeGamePage(); playOwned(have); } }
      : { label: n.epic ? T('Get it free on Epic') : T('Buy on {store}', { store: shop }), run: () => api(n.epic ? '/api/free' : '/api/wishlist', { id: n.epic || n.appid }).then(() => toast(T('Opening {name} in {store}', { name: n.name, store: shop })), e => toast(e.message)) },
    { label: T('Compare prices'), run: () => { closeGamePage(); comparePrices(n); } },
    { label: T('Back'), run: closeGamePage },
  ];
}
function openGamePage(n) {
  Object.assign(GP, { open: true, n, d: null, zone: 0, b: 0, m: 0 });
  gpRoot.innerHTML = `<div class="gp-back" style="background-image:${spotArt(n)}"></div><div class="gp-info"></div><div class="gp-media"></div>`;
  drawGamePage();
  document.body.classList.add('gp-open');
  tick(600, .07);
  // a GOG or Epic game: Steam's details for the game of the same name, if it sells it
  api(/^\d+$/.test(n.appid || '') ? '/api/storegame?appid=' + n.appid : '/api/storegame?name=' + encodeURIComponent(n.name)).then(d => {
    if (!GP.open || GP.n !== n) return;
    GP.d = d;
    drawGamePage();
  }).catch(() => {});
}
function drawGamePage() {
  const n = GP.n, d = GP.d, have = ownedGame(n), info = gpRoot.querySelector('.gp-info');
  const meta = [...(d?.genres || []), d?.developer, d?.released].filter(Boolean).join('   ·   ');
  info.innerHTML = `<div class="spot-why">${esc(have ? ownedNote(have) : n.row ? rowName(n.row) : '')}</div><h2>${esc(n.name)}</h2>
    <div class="gp-meta">${esc(meta)}${scoreBadges(d)}</div>
    <div class="pr-price">${n.off ? `<span class="pr-cut">-${n.off}%</span>` : ''}<span class="pr-now">${esc(Tv(n.price) || (n.soon ? T('Coming soon') : ''))}</span>${n.off && n.was ? `<s>${esc(n.was)}</s>` : ''}</div>
    <div class="gp-btns">${gpButtons().map((b, i) => `<button class="gp-btn" data-i="${i}">${esc(b.label)}</button>`).join('')}</div>
    <p>${esc(d ? d.description || d.error || '' : T('Loading details…'))}</p>`;
  const strip = gpRoot.querySelector('.gp-media'), shots = gpMedia();
  if (strip.childElementCount !== shots.length) strip.innerHTML = shots.map((m, i) => `<div class="gp-shot${m.kind === 'video' ? ' video' : ''}" data-i="${i}" style="background-image:url(&quot;${esc(m.thumb)}&quot;)">${m.kind === 'video' ? `<span>${ICON_PLAY}</span>` : ''}</div>`).join('');
  gpFocus();
}
function gpFocus() {
  gpRoot.querySelectorAll('.gp-btn').forEach((e, i) => e.classList.toggle('sel', GP.zone === 0 && i === GP.b));
  gpRoot.querySelectorAll('.gp-shot').forEach((e, i) => e.classList.toggle('sel', GP.zone === 1 && i === GP.m));
  gpRoot.querySelector('.gp-shot.sel')?.scrollIntoView({ inline: 'center', block: 'nearest', behavior: 'smooth' });
}
function gpMove(dx, dy) {
  const was = `${GP.zone} ${GP.b} ${GP.m}`;
  if (dy) GP.zone = dy > 0 && gpMedia().length ? 1 : 0;
  else if (GP.zone) GP.m = clamp(GP.m + dx, 0, gpMedia().length - 1);
  else GP.b = clamp(GP.b + dx, 0, gpButtons().length - 1);
  if (was !== `${GP.zone} ${GP.b} ${GP.m}`) { tick(700, .04); gpFocus(); }
}
const gpOk = () => GP.zone ? openViewer(GP.m, gpMedia()) : gpButtons()[GP.b]?.run();
function closeGamePage() { if (!GP.open) return; GP.open = false; document.body.classList.remove('gp-open'); tick(420, .06); }
gpRoot.addEventListener('click', e => {
  const b = e.target.closest('.gp-btn'), s = e.target.closest('.gp-shot');
  if (b) { GP.zone = 0; GP.b = +b.dataset.i; gpFocus(); gpOk(); }
  if (s) { GP.zone = 1; GP.m = +s.dataset.i; gpFocus(); gpOk(); }
});
gpRoot.addEventListener('wheel', e => { const strip = e.target.closest('.gp-media'); if (strip) { e.preventDefault(); strip.scrollLeft += e.deltaY + e.deltaX; } }, { passive: false });

// Compare prices for a game seen elsewhere in the Store: Prices, on that game's shops
async function comparePrices(n) {
  if (!n?.name) return;
  NP.tab = 'price'; NP.i = 0; NP.deal = null; NP.price = null; renderNewsPage();
  try { NP.price = await api('/api/prices?q=' + encodeURIComponent(n.name.replace(/[™®©]/g, ''))); }
  catch (e) { NP.price = { items: [], error: e.message, connected: true }; }
  if (!NP.open || NP.tab !== 'price') return;
  renderPrices();
  const plain = t => t.toLowerCase().replace(/[^a-z0-9]/g, '');
  const hit = NP.price.items.findIndex(g => plain(g.name) === plain(n.name));
  if (hit >= 0) { NP.i = hit + 1; priceOk(); }  // the search card is first; with no exact match, the results are there to choose from
}
// Store › Prices: IsThereAnyDeal's cheapest shop for each game; choosing one lists every shop
const money = m => m ? m.amount.toLocaleString(LOC(undefined), { style: 'currency', currency: m.currency }) : '';
// A shop's logo where the app has one, else its website's own icon, else its initials on its own colour
const SHOP_LOGOS = [[/^steam$/i, 'steam', '#1b4a72'], [/epic/i, 'epicgames', '#2f2f33'], [/^gog/i, 'gogdotcom', '#6b2f8f'], [/microsoft/i, 'windows11', '#0067b8'],
  [/^ea\b/i, 'ea', '#b8302f'], [/ubisoft/i, 'ubisoft', '#2456c7'], [/blizzard|battle/i, 'battledotnet', '#0a6fb5'], [/rockstar/i, 'rockstargames', '#a87400']];
// The shops IsThereAnyDeal lists, by website (it gives no icons). Only the shop's domain is asked for, of Google's
// favicon service; one it has nothing for keeps the initials (shops it is known to have nothing for are left out).
const SHOP_SITES = [[/allyouplay/i, 'allyouplay.com'], [/dreamgame/i, 'dreamgame.com'], [/fanatical/i, 'fanatical.com'], [/fortuna/i, 'fortunadigital.net'],
  [/gamebillet/i, 'gamebillet.com'], [/gamersgate/i, 'gamersgate.com'], [/gamesplanet/i, 'gamesplanet.com'], [/gamesporium/i, 'gamesporium.com'],
  [/greenman/i, 'greenmangaming.com'], [/humble/i, 'humblebundle.com'], [/indiegala/i, 'indiegala.com'], [/joybuggy/i, 'joybuggy.com'], [/nuuvem/i, 'nuuvem.com'],
  [/planetplay/i, 'planetplay.com'], [/playerland/i, 'player.land'], [/playsum/i, 'playsum.live'], [/wingamestore/i, 'wingamestore.com'],
  [/macgamestore/i, 'macgamestore.com'], [/noctre/i, 'noctre.com'], [/^2game/i, '2game.com'], [/dlgamer/i, 'dlgamer.com'], [/etail/i, 'etail.market'],
  [/voidu/i, 'voidu.com'], [/itch/i, 'itch.io']];
function shopLogo(name) {
  const known = SHOP_LOGOS.find(s => s[0].test(name));
  if (known) return `<span class="shop-logo" style="background:${known[2]}"><i style="-webkit-mask-image:url(assets/platforms/${known[1]}.svg)"></i></span>`;
  const words = name.replace(/([a-z])([A-Z])/g, '$1 $2').split(/[^A-Za-z0-9]+/).filter(Boolean);
  const letters = (words.length > 1 ? words.slice(0, 3).map(w => w[0]).join('') : name.slice(0, 2)).toUpperCase();
  const hue = [...name].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);
  const site = SHOP_SITES.find(s => s[0].test(name))?.[1];
  const img = site ? `<img src="https://www.google.com/s2/favicons?domain=${site}&amp;sz=64" alt="" loading="lazy" onerror="this.remove()">` : '';
  return `<span class="shop-logo" style="background:hsl(${hue} 45% 34%)"><b>${esc(letters)}</b>${img}</span>`;
}
const priceTag = n => `<span class="pr-now">${esc(money(n.price))}</span>${n.cut && n.regular ? `<s>${esc(money(n.regular))}</s>` : ''}`;
const cutBadge = n => n.cut ? `<span class="pr-cut">-${n.cut}%</span>` : '';
const priceRow = (i, kind, inner) => `<div class="np-card pr-row ${kind}" data-i="${i}" style="animation-delay:${Math.min(i, 16) * 30}ms">${inner}</div>`;
// The graph beside the price list: a year of the lowest price any shop asked, for the game that's chosen
const HIST = new Map(), INFO = new Map();
// Every listed game's history and details, got before it's highlighted (the helper keeps them, so this is quick)
const AHEAD = { queue: [], busy: 0 };
function fetchSide(id) {
  return Promise.all([[HIST, 'history', { points: [], error: T('Couldn’t get the price history.') }], [INFO, 'info', { error: T('Couldn’t get this game’s details.') }]].map(([kept, what, fail]) =>
    kept.has(id) ? null : api(`/api/prices?${what}=` + encodeURIComponent(id)).catch(() => fail).then(r => {
      kept.set(id, r);
      if (r.error) setTimeout(() => kept.delete(id), 5000);  // asked again another time
      const side = $('#newspage .pl-side');
      if (side?.dataset.id === id) drawPriceSide();
    })));
}
function getAhead(items) {
  AHEAD.queue = items.filter(n => n.id && !(HIST.has(n.id) && INFO.has(n.id))).map(n => n.id);
  const next = () => { const id = AHEAD.queue.shift(); if (id) fetchSide(id).finally(next); else AHEAD.busy--; };
  while (AHEAD.busy < 3 && AHEAD.queue.length) { AHEAD.busy++; next(); }
}
let sideTimer = 0;
// A picture that doesn't fill its box (a square or tall one in a wide box) sits on a blurred copy of itself, and its own
// edges fade into that copy instead of ending in a straight line. The box is told how much of it the picture covers.
const ART_SHAPE = new Map();  // picture -> its width / height, once it has loaded (0 if it can't be)
function artFit() {
  document.querySelectorAll('#newspage :is(.pl-art, .pr-art)').forEach(e => {
    const url = (e.style.backgroundImage.match(/url\("?(.*?)"?\)/) || [])[1];
    if (!url || url === 'undefined' || !e.clientHeight) return;
    if (!ART_SHAPE.has(url)) {
      ART_SHAPE.set(url, 0);
      const im = new Image();
      im.onload = () => { ART_SHAPE.set(url, im.naturalWidth / im.naturalHeight || 0); artFit(); };
      im.src = url;
    }
    const k = ART_SHAPE.get(url) / (e.clientWidth / e.clientHeight);  // under 1: bands at the sides; over 1: above and below
    const side = k && k < .98, top = k > 1.02;
    e.style.setProperty('--fx', side ? k * 100 + '%' : '100%'); e.style.setProperty('--fex', side ? '3vh' : '0px');
    e.style.setProperty('--fy', top ? 100 / k + '%' : '100%'); e.style.setProperty('--fey', top ? '3vh' : '0px');
  });
}
// SteamGridDB's art for the games listed, a few at a time, swapped in as each arrives
const PART = new Map(), PARTQ = { todo: new Set(), busy: 0 };  // name -> picture, '' when it has none
function showArt(name, url) {
  for (const n of [...NP.items, NP.deal]) {
    if (!n || n.name !== name || n.image === url) continue;
    const was = n.image;
    n.image = url;
    document.querySelectorAll('#newspage :is(.pl-thumb, .pr-art, .pl-art)').forEach(e => {
      if (was && e.style.backgroundImage.includes(was)) e.style.backgroundImage = `url("${url}")`;
    });
    artFit();
    if (!was) document.querySelectorAll('#newspage .pr-line').forEach(r => { if (NP.items[+r.dataset.i] === n) r.querySelector('.pl-thumb').style.backgroundImage = `url("${url}")`; });
  }
}
function priceArt() {
  for (const n of [NP.deal, ...NP.items]) {
    if (!n?.name || n.shop) continue;  // (a shop's row in a game's list has no picture of its own)
    if (!PART.has(n.name)) PARTQ.todo.add(n.name); else if (PART.get(n.name)) showArt(n.name, PART.get(n.name));
  }
  const next = () => {
    const name = PARTQ.todo.values().next().value;
    if (name === undefined) return PARTQ.busy--;
    PARTQ.todo.delete(name);
    PART.set(name, '');
    api('/api/priceart?name=' + encodeURIComponent(name)).then(r => { if (r.image) { PART.set(name, r.image); showArt(name, r.image); } })
      .catch(() => PART.delete(name)).finally(next);
  };
  while (PARTQ.busy < 4 && PARTQ.todo.size) { PARTQ.busy++; next(); }
}
// the opened game, else the highlighted one; on the search bar, the first game, so the panel is never empty
const priceGame = () => NP.deal || (NP.items[NP.i]?.id ? NP.items[NP.i] : NP.items.find(n => n.id)) || null;
// A bar for each of the past twelve months: the cheapest it was that month. Green marks the year's best.
function priceChart(points, currency) {
  const cash = (v, short) => v.toLocaleString(LOC(undefined), { style: 'currency', currency, ...(short ? { currencyDisplay: 'narrowSymbol', maximumFractionDigits: 0, minimumFractionDigits: 0 } : {}) });
  const pts = points.map(([t, v]) => [Date.parse(t), v]), now = new Date();
  const months = [...Array(12)].map((_, i) => {
    const from = new Date(now.getFullYear(), now.getMonth() - 11 + i, 1), to = +new Date(from.getFullYear(), from.getMonth() + 1, 1);
    const before = pts.filter(p => p[0] < +from).pop();  // the price it came into the month with
    const seen = [...(before ? [before[1]] : []), ...pts.filter(p => p[0] >= +from && p[0] < to).map(p => p[1])];
    return { name: from.toLocaleDateString(LOC(undefined), { month: 'short' }), price: seen.length ? Math.min(...seen) : null };
  });
  const all = pts.map(p => p[1]), low = Math.min(...all), high = Math.max(...all), top = Math.max(0, ...months.map(m => m.price || 0));
  return `<div class="mbars">${months.map(m => m.price === null ? `<div><span></span><i style="height:0"></i><small>${m.name}</small></div>`
      : `<div class="${m.price <= low ? 'best' : ''}"><span>${esc(cash(m.price, true))}</span><i style="height:${(m.price / (top || 1) * 100).toFixed(1)}%"></i><small>${m.name}</small></div>`).join('')}</div>
    <div class="gh-stats"><div><small>${T('Now')}</small><b>${esc(cash(pts[pts.length - 1][1]))}</b></div><div><small>${T('Lowest')}</small><b class="gh-good">${esc(cash(low))}</b></div><div><small>${T('Highest')}</small><b>${esc(cash(high))}</b></div></div>`;
}

// A description's headings, bullet lists and "Label: value" lines, set out as such
function richText(text) {
  let out = '', list = false;
  for (const line of text.split('\n')) {
    const bullet = line.startsWith('• ');
    if (bullet !== list) { out += bullet ? '<ul>' : '</ul>'; list = bullet; }
    const body = esc(line.replace(/^(## |• )/, '')).replace(/^([^:.]{2,28}:)(?= )/, '<b>$1</b>');
    out += bullet ? `<li>${body}</li>` : line.startsWith('## ') ? `<h4>${body}</h4>` : `<p>${body}</p>`;
  }
  return out + (list ? '</ul>' : '');
}
function priceFacts(info) {
  if (!info) return `<p>${T('Loading details…')}</p>`;
  const NAMES = { Metascore: 'Metacritic', 'Metacritic User Score': T('User score'), Steam: T('Steam reviews') };
  const scores = (info.reviews || []).filter(r => S[{ Metascore: 'score', Steam: 'scoreSteam', 'Metacritic User Score': 'scoreUsers', OpenCritic: 'scoreOpenCritic' }[r.source]] !== false)
    .map(r => `<div class="gs ${r.score >= 75 ? 'good' : r.score >= 50 ? 'mixed' : 'bad'}"><div class="gs-ring" style="--p:${+r.score}"><b>${+r.score}${r.source === 'Steam' ? '<i>%</i>' : ''}</b></div><small>${esc(NAMES[r.source] || r.source)}</small></div>`).join('');
  const out = info.released ? new Date(info.released + 'T12:00:00').toLocaleDateString(LOC(undefined), { day: 'numeric', month: 'short', year: 'numeric' }) : '';
  const rows = [[T('Developer'), info.developer], [T('Publisher'), info.publisher !== info.developer && info.publisher], [T('Released'), out && (info.earlyAccess ? T('{date} (early access)', { date: out }) : out)],
    [T('Playing now'), info.players ? info.players.toLocaleString(LOC(undefined)) : '']].filter(r => r[1]);
  const shops = !NP.deal && info.shops?.length ? `<h3>${T('Where to buy')}</h3><div class="pl-shops">${info.shops.map(d => `<div>${shopLogo(d.shop)}<span>${esc(d.shop)}</span>${d.cut ? `<em>-${d.cut}%</em>` : ''}<b>${d.price.amount ? esc(money(d.price)) : T('Free')}</b></div>`).join('')}</div>` : '';
  const media = infoMedia(info);
  const shots = media.length ? `<div class="pl-media">${media.map((m, i) => `<div class="pl-shot${m.kind === 'video' ? ' video' : ''}" data-i="${i}" style="background-image:url(&quot;${esc(m.thumb)}&quot;)">${m.kind === 'video' ? `<span>${ICON_PLAY}</span>` : ''}</div>`).join('')}</div>` : '';
  const more = [[T('Achievements'), info.achievements], [T('Add-ons'), info.dlc], [T('Controller'), info.controller && (info.controller === 'full' ? T('Full support') : T('Partial support'))]].filter(r => r[1]);
  const block = (title, text) => text ? `<h3>${title}</h3><div class="pl-text">${richText(text)}</div>` : '';
  rows.push(...more);
  return `${shots}${scores ? `<div class="gs-row">${scores}</div>` : ''}${shops}${info.description ? `<p class="pl-desc">${esc(info.description)}</p>` : ''}
    <dl>${rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join('')}</dl>
    ${info.tags?.length ? `<div class="pl-tags">${info.tags.map(t => `<span>${esc(tagName(t))}</span>`).join('')}</div>` : ''}${info.features?.length ? `<h3>${T('Features')}</h3><div class="pl-tags">${info.features.map(t => `<span>${esc(tagName(t))}</span>`).join('')}</div>` : ''}
    ${block(T('About this game'), info.about)}${block(T('Minimum PC requirements'), (info.requirements || '').replace(/^Minimum:\s*/i, ''))}${block(T('Languages'), info.languages)}${info.error ? `<p>${esc(info.error)}</p>` : ''}`;
}
const infoMedia = info => [...(info?.trailers || []).map(t => ({ kind: 'video', thumb: t.thumb, src: t.hls || t.mp4, alt: t.mp4, label: t.name || T('Trailer') })),
  ...(info?.screenshots || []).map(s => ({ kind: 'image', thumb: s.thumb, src: s.full, label: '' }))];
// the panel: right to step into it, up and down to read, left or B to go back to the list
function sideFocus(on) {
  Object.assign(NP, { side: on, sideRow: 0, sideCol: 0 });
  $('#newspage .pl-side')?.classList.toggle('reading', on);
  if (on) $('#newspage .pl-side').scrollTop = 0;
  sideShow();
}
// What can be chosen in the panel: the row of trailers and screenshots, then each shop. Below them it's reading.
function sideRows() {
  const all = q => [...document.querySelectorAll('#newspage .pl-side ' + q)], media = all('.pl-shot');
  return [...(media.length ? [media] : []), ...all('.pl-shops > div').map(d => [d])];
}
function sideShow() {
  document.querySelectorAll('#newspage .pl-side .on').forEach(e => e.classList.remove('on'));
  const el = NP.side && sideRows()[NP.sideRow]?.[NP.sideCol || 0];
  if (!el) return;
  el.classList.add('on');
  el.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'smooth' });
}
function sideMove(dx, dy) {
  const side = $('#newspage .pl-side'), rows = sideRows(), row = rows[NP.sideRow], was = `${NP.sideRow} ${NP.sideCol}`;
  const scroll = way => { side.scrollBy({ top: way * innerHeight * .22, behavior: 'smooth' }); tick(700, .03); };
  if (dx) {
    if (dx < 0 && (!row || !NP.sideCol)) { sideFocus(false); return tick(500, .05); }
    if (row) NP.sideCol = clamp(NP.sideCol + dx, 0, row.length - 1);
  } else if (dy > 0) {
    if (NP.sideRow < rows.length - 1) { NP.sideRow++; NP.sideCol = 0; }
    else { if (NP.sideRow < rows.length) { NP.sideRow = rows.length; NP.sideMark = side.scrollTop; } sideShow(); return scroll(1); }
  } else if (dy < 0) {
    if (NP.sideRow >= rows.length && side.scrollTop > (rows.length ? NP.sideMark + 5 : 0)) return scroll(-1);
    if (NP.sideRow > 0 && rows.length) { NP.sideRow = Math.min(NP.sideRow, rows.length) - 1; NP.sideCol = 0; }
    else side.scrollTo({ top: 0, behavior: 'smooth' });
  }
  if (was !== `${NP.sideRow} ${NP.sideCol}`) { tick(700, .04); sideShow(); }
}
// the top of the list fades out under the tabs once it has been scrolled
$('#newspage').addEventListener('scroll', e => { const t = e.target;
  if (t.matches?.('.pl-list, .pl-side')) t.classList.toggle('scrolled', t.scrollTop > 4);
  // the card grid's fade grows with the first stretch of scrolling (styles.css), so nothing pops
  else if (t.matches?.('.np-grid')) { const s = Math.min(Math.round(t.scrollTop), 200); if (t._s !== s) t.style.setProperty('--s', (t._s = s) + 'px'); } }, true);
$('#newspage').addEventListener('click', e => {
  const shot = e.target.closest('.pl-shot'), shop = e.target.closest('.pl-shops > div');
  if (shot) openViewer(+shot.dataset.i, infoMedia(INFO.get(priceGame()?.id)));
  if (shop) {
    const n = [...shop.parentNode.children].indexOf(shop), name = INFO.get(priceGame()?.id)?.shops?.[n]?.shop;
    api('/api/prices', { id: priceGame().id, n }).then(() => toast(T('Opening {name} in your browser', { name })), x => toast(x.message));
  }
});
function drawPriceSide() {
  const side = $('#newspage .pl-side');
  if (!side) return;
  const n = priceGame();
  if (!n) { side.innerHTML = ''; side.dataset.id = ''; return; }
  const hist = HIST.get(n.id), info = INFO.get(n.id), currency = n.price?.currency || n.low?.currency || NP.deal?.deals?.[0]?.price?.currency;
  if (side.dataset.id !== n.id) { side.scrollTop = 0; side.classList.remove('scrolled'); }
  side.dataset.id = n.id;
  side.innerHTML = `<div class="pl-art" style="background-image:url(&quot;${esc(n.image)}&quot;)"></div><h2>${esc(n.name)}</h2>
    ${hist?.points?.length && hist.points.every(p => !p[1]) ? '' : `<small>${T('Cheapest price at any shop, month by month')}</small>`}
    ${!hist ? `<p>${T('Loading the graph…')}</p>` : hist.points?.length && hist.points.every(p => !p[1]) ? `<p>${T('Free to play.')}</p>` : hist.points?.length && currency ? priceChart(hist.points, currency) : `<p>${esc(hist.error || T('No price history for this game.'))}</p>`}
    ${priceFacts(info)}`;
  artFit();
  sideShow();
  if (hist && info) return;
  clearTimeout(sideTimer);  // (not asked while scrolling past)
  sideTimer = setTimeout(() => fetchSide(n.id), 120);
}
// The mouse over a game shows it in the panel, without a click
$('#newspage').addEventListener('pointermove', e => {
  if (NP.tab !== 'price' || NP.deal || e.pointerType === 'touch') return;
  const row = e.target.closest('.pr-line');
  if (!row || +row.dataset.i === NP.i) return;
  NP.i = +row.dataset.i;
  document.querySelectorAll('#newspage .np-card').forEach((c, i) => c.classList.toggle('sel', i === NP.i));
  drawPriceSide();
});
function renderPrices() {
  NP.side = false;
  const p = NP.price, d = NP.deal, grid = $('#newspage .np-grid');
  const off = p?.connected === false;
  // the list starts with a search bar; a game's shops are cheapest first, so a shop's place is its number
  NP.items = !p || off ? [] : d ? d.deals || [] : [{ search: true }, ...p.items];
  NP.i = clamp(NP.i, 0, Math.max(0, NP.items.length - 1));
  $('#newspage .np-sub').textContent = d ? T('{a} opens the shop · {b} goes back to all games', { a: btn('a'), b: btn('b') }) : T('{button} compares shops for a game', { button: btn('a') });
  drawPageTabs();
  let last = '';
  if (!p) grid.innerHTML = `<div class="d-empty">${T('Comparing prices…')}</div>`;
  else if (off) grid.innerHTML = `<div class="d-empty">${T('Compare prices across shops with a free IsThereAnyDeal key. Press {button} to add it.', { button: btn('a') })}</div>`;
  else if (d) grid.innerHTML = `<div class="pl-list"><div class="pr-head">${d.image ? `<div class="pr-art" style="background-image:url(&quot;${esc(d.image)}&quot;)"></div>` : ''}
      <div><h2>${esc(d.name)}</h2><p>${esc([ownedGame(d) && T('You own this: {store}', { store: ownedGame(d).source }), d.failed ? T('Couldn’t load the shops. Press {button} to try again', { button: btn('a') }) : d.deals ? Tn(d.deals.length, '{n} shop', '{n} shops') : T('Loading shops…'), d.low && T('Lowest ever {price}', { price: money(d.low) })].filter(Boolean).join(' · '))}</p></div></div>`
    + NP.items.map((n, i) => priceRow(i, i ? '' : 'pr-best', `${shopLogo(n.shop)}
      <div class="pr-name"><b>${esc(n.shop)}</b><small>${esc([usedShop(n.shop) && T('In your launchers'), n.drm && T('Activates on {drm}', { drm: n.drm }), n.voucher && T('Use code {code}', { code: n.voucher })].filter(Boolean).join(' · '))}</small></div>
      ${i ? '' : `<span class="pr-flag">${T('Best price')}</span>`}<span class="pr-open">${T('Open shop')}</span>${cutBadge(n)}<div class="pr-price">${priceTag(n)}</div>`)).join('') + '</div><aside class="pl-side"></aside>';
  else grid.innerHTML = '<div class="pl-list">' + NP.items.map((n, i) => {
      if (n.search) return priceRow(i, 'pr-search', `${icon('search')}<span>${T('Search for any game')}</span>`) + (p.error ? `<div class="d-empty">${esc(p.error)}</div>` : '');
      const head = n.row === last ? '' : `<h3 class="np-month">${esc(rowName(last = n.row))}</h3>`;
      return head + priceLine(n, i);
    }).join('') + '</div><aside class="pl-side"></aside>';
  artFit();
  newsFocus();
  if (p && !off) { getAhead(NP.items); priceArt(); }
  if (p && !off && !d) {
    $('#newspage .pl-list')?.addEventListener('scroll', e => { const l = e.target; if (l.scrollTop + l.clientHeight > l.scrollHeight - l.clientHeight) moreDeals(); }, { passive: true });
    if (p.next === undefined) moreDeals();
  }
}
function priceLine(n, i) {
  const lowest = n.low && n.price.amount <= n.low.amount;
  return priceRow(i, 'pr-line', `<div class="pl-thumb" style="background-image:url(&quot;${esc(n.image)}&quot;)"></div>
    <div class="pr-name"><b>${esc(n.name)}</b><small class="${lowest ? 'pr-low' : ''}">${esc([ownedGame(n) && T('Owned'), lowest ? T('Lowest price ever') : n.low && T('Lowest ever {price}', { price: money(n.low) })].filter(Boolean).join(' · '))}</small></div>
    <div class="pl-shop">${shopLogo(n.shop)}<span>${esc(n.shop)}${n.shops > 1 ? ` +${n.shops - 1}` : ''}</span></div>
    <div class="pl-cut">${cutBadge(n)}</div><div class="pr-price">${n.price.amount ? priceTag(n) : `<span class="pr-now">${T('Free')}</span>`}</div>`);
}
// The list carries on with IsThereAnyDeal's hot deals, a page at a time as the end comes near. Not for a search.
async function moreDeals() {
  const p = NP.price;
  if (!p || p.loading || p.next === 0 || p.items[0]?.row === 'Search results' || p.connected === false || Date.now() < (p.retryAt || 0)) return;
  p.loading = true;
  let r;
  try { r = await api('/api/prices?more=' + (p.next || 0)); } catch { r = { items: [], error: true }; }
  p.loading = false;
  const list0 = $('#newspage .pl-list');
  list0?.querySelector('.pl-moreerr')?.remove();
  if (r.error) {  // not asked again for 30 seconds (scrolling at the end would ask on every tick); it says so, then tries again by itself
    p.retryAt = Date.now() + 30000;
    if (NP.open && NP.tab === 'price' && !NP.deal && NP.price === p) {
      list0?.insertAdjacentHTML('beforeend', `<div class="d-empty pl-moreerr">${esc(typeof r.error === 'string' ? r.error : T('Couldn’t load more deals.'))}</div>`);
      setTimeout(() => { if (NP.open && NP.tab === 'price' && !NP.deal && NP.price === p) moreDeals(); }, 30000);
    }
    return;
  }
  const have = new Set(p.items.map(n => n.id)), fresh = r.items.filter(n => !have.has(n.id));
  const first = !p.items.some(n => n.row === 'Hot deals right now');
  p.items = [...p.items, ...fresh];  // (a new list: the saved reply may still be in use)
  p.next = r.next || 0;
  const list = $('#newspage .pl-list');
  if (!NP.open || NP.tab !== 'price' || NP.deal || NP.price !== p || !list) return;
  const from = NP.items.length;
  NP.items.push(...fresh);
  getAhead(NP.items);
  list.insertAdjacentHTML('beforeend', (first && fresh.length ? `<h3 class="np-month">${T('Hot deals right now')}</h3>` : '') + fresh.map((n, k) => priceLine(n, from + k)).join(''));
  list.querySelectorAll('.np-card').forEach((c, i) => { if (i >= from) c.style.animationDelay = `${(i - from) % 16 * 30}ms`; });
  priceArt();
}
function priceOk() {
  const n = NP.items[NP.i], d = NP.deal;
  if (NP.price?.connected === false) return connectItad();
  if (d?.failed) { d.failed = false; d.deals = null; renderPrices(); return loadShops(d); }
  if (!n) return;
  if (n.search) return openSearch(null, priceSearch, { label: T('Game to price'), max: 80 });
  if (d) return api('/api/prices', { id: d.id, n: NP.i }).then(() => toast(T('Opening {name} in your browser', { name: n.shop })), e => toast(e.message));
  const deal = NP.deal = { id: n.id, name: n.name, image: n.image, low: n.low, from: NP.i, deals: null };
  NP.i = 0; renderPrices();
  loadShops(deal);
}
function loadShops(deal) {
  api('/api/prices?game=' + encodeURIComponent(deal.id)).then(r => {
    if (NP.deal !== deal) return;
    deal.deals = r.deals;
    if (NP.open && NP.tab === 'price') renderPrices();
  }, e => {
    toast(e.message);
    if (NP.deal !== deal) return;
    deal.deals = []; deal.failed = true;  // (so the panel says so, and A asks again, instead of "Loading shops…" for good)
    if (NP.open && NP.tab === 'price') renderPrices();
  });
}
function priceBack() { NP.i = NP.deal.from; NP.deal = null; tick(520, .05); renderPrices(); }
async function priceSearch(text) {
  const q = text.trim();
  NP.deal = null; NP.i = 0;
  if (q) { NP.price = null; renderPrices(); }
  try { NP.price = await api('/api/prices' + (q ? '?q=' + encodeURIComponent(q) : '')); }
  catch (e) { NP.price = { items: [], error: e.message, connected: true }; }
  if (NP.open && NP.tab === 'price') renderPrices();
}
async function connectItad() {
  closeNewsPage();
  await openPanel('accounts');
  P.side = false;
  setView('itad');
}
// Store › Calendar: a month grid with each game on its release day, and the chosen day's games listed beside it
const calKey = d => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
const calExact = n => n.date && ['', 'date_full'].includes(n.dated);  // a day of its own; a month, quarter or year isn't one
function calDays() {
  const by = new Map();
  for (const n of NP.cal?.items || []) if (calExact(n)) {
    const k = calKey(new Date(n.date * 1000));
    by.set(k, [...(by.get(k) || []), n]);
  }
  for (const list of by.values()) list.sort((a, b) => !!b.mine - !!a.mine);  // your wishlist's first
  return by;
}
// from this month to the last month anything is dated in
function calRange() {
  const now = new Date(), last = Math.max(Date.now(), ...(NP.cal?.items || []).filter(n => n.date && ['', 'date_full', 'date_month'].includes(n.dated)).map(n => n.date * 1000));
  return [new Date(now.getFullYear(), now.getMonth(), 1), new Date(new Date(last).getFullYear(), new Date(last).getMonth() + 1, 0)];
}
function renderCalendar() {
  const c = NP.cal, grid = $('#newspage .np-grid');
  $('#newspage .np-sub').textContent = '';
  drawPageTabs();
  NP.items = [];
  if (!c || !(c.items || []).length) { grid.innerHTML = `<div class="d-empty">${esc(!c ? T('Loading the calendar…') : c.error || T('Nothing here yet.'))}</div>`; return; }
  const [from, to] = calRange(), today = new Date();
  today.setHours(0, 0, 0, 0);
  if (!c.day || c.day < from || c.day > to) {  // today, else the next day with something out
    c.day = new Date(today);
    const by = calDays();
    for (const d = new Date(today); d <= to; d.setDate(d.getDate() + 1)) if (by.has(calKey(d))) { c.day = new Date(d); break; }
  }
  c.inList = false;
  drawCalendar();
}
function drawCalendar() {
  const c = NP.cal, grid = $('#newspage .np-grid'), by = calDays(), [from, to] = calRange(), day = c.day;
  const y = day.getFullYear(), m = day.getMonth(), blank = (new Date(y, m, 1).getDay() + 6) % 7, days = new Date(y, m + 1, 0).getDate();
  const todayKey = calKey(new Date()), picked = by.get(calKey(day)) || [];
  const noDay = c.items.filter(n => !calExact(n) && (n.dated === 'date_month' && n.date ? new Date(n.date * 1000).getMonth() === m && new Date(n.date * 1000).getFullYear() === y : n.mine));
  NP.items = [...picked, ...noDay];
  NP.i = clamp(NP.i, 0, Math.max(0, NP.items.length - 1));
  const weekdays = [...Array(7)].map((_, i) => new Date(2024, 0, 1 + i).toLocaleDateString(LOC(undefined), { weekday: 'short' }));  // 1 Jan 2024 was a Monday
  const cells = [...Array(blank)].map(() => '<div class="cal-day empty"></div>');
  for (let d = 1; d <= days; d++) {
    const date = new Date(y, m, d), list = by.get(calKey(date)) || [];
    cells.push(`<div class="cal-day${calKey(date) === todayKey ? ' today' : ''}${d === day.getDate() ? ' on' : ''}${list.length ? ' has' : ''}" data-d="${d}">
      ${list.length ? `<div class="cal-art" style="background-image:url(&quot;${esc(list[0].image)}&quot;)"></div>` : ''}
      <b>${d}</b>${list.some(n => n.mine) ? '<i>★</i>' : ''}${list.length > 1 ? `<em>+${list.length - 1}</em>` : ''}</div>`);
  }
  const row = (n, i) => `<div class="np-card cal-game" data-i="${i}"><div class="cal-thumb" style="background-image:url(&quot;${esc(n.image)}&quot;)"></div>
    <div><b>${esc(n.name)}</b><small>${esc([n.mine && T('★ On your wishlist'), ownedGame(n) && T('Owned'), n.price, !calExact(n) && (n.when || (n.dated === 'date_month' ? T('This month') : T('No date yet')))].filter(Boolean).join(' · '))}</small></div></div>`;
  grid.innerHTML = `<div class="cal-month">
      <div class="cal-head"><button class="cal-nav" data-m="-1"${new Date(y, m, 1) <= from ? ' disabled' : ''}>‹</button>
        <h2>${esc(day.toLocaleDateString(LOC(undefined), { month: 'long', year: 'numeric' }))}</h2>
        <button class="cal-nav" data-m="1"${new Date(y, m + 1, 0) >= to ? ' disabled' : ''}>›</button></div>
      <div class="cal-grid">${weekdays.map(w => `<span class="cal-wd">${esc(w)}</span>`).join('')}${cells.join('')}</div></div>
    <aside class="cal-side"><h3>${esc(day.toLocaleDateString(LOC(undefined), { weekday: 'long', day: 'numeric', month: 'long' }))}</h3>
      ${picked.map(row).join('') || `<p>${T('No releases listed for this day.')}</p>`}
      ${noDay.length ? `<h3>${T('No exact day yet')}</h3>${noDay.map((n, i) => row(n, picked.length + i)).join('')}` : ''}</aside>`;
  calFocus();
}
function calFocus() {
  document.querySelectorAll('#newspage .cal-game').forEach((e, i) => e.classList.toggle('sel', !!NP.cal.inList && i === NP.i));
  $('#newspage .cal-game.sel')?.scrollIntoView({ block: 'nearest' });
}
// Move the chosen day; walking off a month's edge turns the page
function calGo(date) {
  const [from, to] = calRange(), d = new Date(clamp(+date, +from, +to));
  d.setHours(0, 0, 0, 0);
  if (+d === +NP.cal.day) return;
  NP.cal.day = d; NP.cal.inList = false; NP.i = 0; tick(700, .04);
  drawCalendar();
}
function calMove(dx, dy) {
  const c = NP.cal;
  if (!c?.day) return;
  if (c.inList) {
    const n = clamp(NP.i + dy, 0, NP.items.length - 1);
    if (dx < 0) calLeave();
    else if (n !== NP.i) { NP.i = n; tick(700, .04); calFocus(); }
    return;
  }
  const d = new Date(c.day);
  d.setDate(d.getDate() + dx + dy * 7);
  calGo(d);
}
function calLeave() { NP.cal.inList = false; tick(500, .05); calFocus(); }
// A on a day: its one game's page, or into the list when there are several
function calOk() {
  const c = NP.cal;
  if (!c?.day || !NP.items.length) return;
  if (c.inList || NP.items.length === 1) return openGamePage(NP.items[NP.i]);
  c.inList = true; NP.i = 0; tick(600, .06); calFocus();
}
$('#newspage').addEventListener('click', e => {
  if (NP.tab !== 'cal' || !NP.cal?.day) return;
  const nav = e.target.closest('.cal-nav'), cell = e.target.closest('.cal-day[data-d]'), game = e.target.closest('.cal-game'), day = NP.cal.day;
  if (nav) calGo(new Date(day.getFullYear(), day.getMonth() + +nav.dataset.m, 1));
  else if (cell) calGo(new Date(day.getFullYear(), day.getMonth(), +cell.dataset.d));
  else if (game) { NP.i = +game.dataset.i; openGamePage(NP.items[NP.i]); }
});
// Store › Wishlist: upcoming games by date, then released ones by discount
function renderWishlist() {
  const w = NP.wish, grid = $('#newspage .np-grid');
  NP.items = w?.items || [];
  NP.i = clamp(NP.i, 0, Math.max(0, NP.items.length - 1));
  $('#newspage .np-sub').textContent = T('Your wishlists');
  drawPageTabs();
  // (fmtDate counts days back from today: a date still to come would read "Today"; same exact/month/year split as calExact)
  const soonDate = n => {
    const d = new Date(n.date * 1000), z = zoneOpt(), year = t => new Date(t).toLocaleDateString('en-CA', z).slice(0, 4);
    return n.dated === 'date_month' ? d.toLocaleDateString(LOC('en-US'), { month: 'long', year: 'numeric', ...z })
      : ['', 'date_full'].includes(n.dated) ? d.toLocaleDateString(LOC('en-US'), { month: 'short', day: 'numeric', ...z, ...(year(d) !== year(Date.now()) && { year: 'numeric' }) })
      : /^date/.test(n.dated) ? d.toLocaleDateString(LOC('en-US'), { year: 'numeric', ...z })
      : T('Date to be announced');  // (the store says only "coming soon": the date it sends along is a placeholder, not one to show)
  };
  const when = n => n.when || (n.date ? soonDate(n) : T('Date to be announced'));
  const group = n => n.soon ? T('Coming soon') : n.off ? T('On sale') : T('Out now');
  let last = '';
  grid.innerHTML = !w ? `<div class="d-empty">${T('Loading your wishlist…')}</div>`
    : NP.items.length ? NP.items.map((n, i) => {
      const head = group(n) === last ? '' : `<h3 class="np-month">${last = group(n)}</h3>`;
      const fresh = !n.soon && n.off && w.fresh?.includes(n.appid);
      return head + steamCard(n, i, fresh ? T('New deal') : '', n.soon ? when(n) : '');
    }).join('')
    : `<div class="d-empty">${esc(w.error || T('Nothing here yet.'))}${w.connected ? '' : T('Connect Steam to see your wishlist (press {button}), or GOG in Settings › Accounts.', { button: btn('a') })}</div>`;
  newsFocus();
}
function renderNewsPage() {
  if (NP.tab === 'price') return renderPrices();
  if (NP.tab === 'wish') return renderWishlist();
  if (NP.tab === 'cal') return renderCalendar();
  if (NP.tab === 'disc') return renderDiscover();
  const games = NP.tab === 'games', list = games ? NP.games : NP.updates, grid = $('#newspage .np-grid');
  NP.items = list || [];
  NP.i = clamp(NP.i, 0, Math.max(0, NP.items.length - 1));
  $('#newspage .np-sub').textContent = games ? T('The latest from your Steam games') : T('Updates to Ultra Front End') + (NP.version ? ' · ' + T('you have version {version}', { version: NP.version }) : '');
  drawPageTabs();
  if (!list) grid.innerHTML = `<div class="d-empty">${games ? T('Loading news from your games…') : T('Loading what’s new…')}</div>`;
  else if (games) grid.innerHTML = list.length ? list.map((n, i) => `<div class="np-card" data-i="${i}" style="animation-delay:${Math.min(i, 16) * 40}ms">
      <div class="ni" style="background-image:url(&quot;${esc(n.image || n.cover)}&quot;)"></div>
      <div class="nb"><div class="ng">${esc(n.game)}</div><div class="nt">${esc(n.title)}</div><div class="ns">${esc(n.summary)}</div><div class="nd">${esc(fmtDate(n.date))}${n.source ? ' · ' + esc(n.source) : ''}</div></div></div>`).join('')
    : NP.gamesDown ? `<div class="d-empty">${T('Couldn’t reach Steam’s news just now. Check your connection, then open News again.')}</div>`
    : `<div class="d-empty">${T('No news yet. Connect Steam or add Steam games to see their news here.')}${LIB.some(g => g.appid) ? '' : `<br>${T('Press {button} to connect Steam.', { button: btn('a') })}`}</div>`;
  else grid.innerHTML = list.length ? list.map(relPicture).map((n, i) => `<div class="np-card np-rel${n.image ? ' own' : ''}" data-i="${i}" style="animation-delay:${Math.min(i, 16) * 40}ms">
      <div class="ni"${n.image ? ` style="background-image:linear-gradient(180deg, rgba(4, 8, 20, 0) 40%, rgba(4, 8, 20, .7)), url(&quot;${esc(n.image)}&quot;)"` : ''}>${n.image ? '' : `<span class="np-ver">${esc(n.version)}</span>`}${n.state ? `<span class="np-state ${n.state}">${RELEASE_STATE[n.state]}</span>` : ''}</div>
      <div class="nb"><div class="ng">Ultra Front End</div><div class="nt">${esc(n.title)}</div><div class="ns">${esc(n.summary)}</div><div class="nd">${esc(fmtDate(n.date))}</div></div></div>`).join('')
    : `<div class="d-empty">${esc(NP.upErr || T('Nothing here yet.'))}</div>`;
  newsFocus();
}
// A release's own picture: the helper names it (image), or it's the first picture in its notes (an older helper)
function relPicture(n) { return n.image ? n : { ...n, image: (n.body || []).find(b => b.t === 'img')?.src || '' }; }
function newsTab(dir) {
  const keys = pageTabs().map(t => t[0]), k = keys[clamp(keys.indexOf(NP.tab) + dir, 0, keys.length - 1)];
  if (k === NP.tab) return;
  NP.tab = k; NP.i = 0; NP.deal = null; tick(760, .04);
  renderNewsPage(); loadNewsTab();
}
// From the pages that need a Steam account: Settings › Accounts, on Connect Steam unless it's connected already
async function connectSteam() {
  if (NP.open) closeNewsPage();
  if (HUB.open) closeHub();
  await openPanel('accounts');
  P.side = false;
  if (P.data && !P.data.accounts?.steam) setView('steam'); else renderPanel();
}
function closeNewsPage() { closeGamePage(); NP.open = false; document.body.classList.remove('news-open'); tick(420, .06); }
function newsFocus() {
  if (spotting()) return drawSpot();
  if (NP.tab === 'price') drawPriceSide();
  document.querySelectorAll('#newspage .np-card').forEach((e, i) => e.classList.toggle('sel', i === NP.i));
  const el = $('#newspage .np-card.sel');
  const list = $('#newspage.prices .pl-list');  // on Prices the list scrolls, the panel stays
  // on the first row, all the way up: a game's title above its shops isn't a row to choose
  glideTo(list || $('#newspage .np-grid'), list && !NP.i ? list.firstElementChild : el);
}
const newsCols = () => { const els = [...document.querySelectorAll('#newspage .np-card')]; return els.filter(e => e.offsetTop === els[0]?.offsetTop).length || 1; };
function newsRow(dy) {
  const across = e => e.getBoundingClientRect().left;
  const els = [...document.querySelectorAll('#newspage .np-card')], at = els[NP.i];
  if (!at) return NP.i;
  const tops = els.map(e => e.offsetTop).filter(t => dy > 0 ? t > at.offsetTop : t < at.offsetTop);
  if (!tops.length) return NP.i;
  const top = dy > 0 ? Math.min(...tops) : Math.max(...tops);
  return els.reduce((best, e, i) => e.offsetTop === top && (best < 0 || Math.abs(across(e) - across(at)) < Math.abs(across(els[best]) - across(at))) ? i : best, -1);
}
function newsMove(dx, dy) {
  if (spotting()) return spotMove(dx, dy);
  if (NP.tab === 'cal') return calMove(dx, dy);
  if (NP.tab === 'price') {
    if (NP.side) return sideMove(dx, dy);
    if (dx > 0) { sideFocus(true); return tick(600, .05); }
    if (dx < 0) return;
  }
  const n = ['cal', 'disc', 'wish', 'price'].includes(NP.tab) && dy ? newsRow(dy) : clamp(NP.i + dx + dy * newsCols(), 0, NP.items.length - 1);
  if (n !== NP.i) { NP.i = n; tick(700, .04); newsFocus(); }
  if (NP.tab === 'price' && !NP.deal && NP.i > NP.items.length - 8) moreDeals();
}
function newsOpen() {
  const n = NP.items[NP.i];
  if (NP.tab === 'price') return NP.side ? sideRows()[NP.sideRow]?.[NP.sideCol]?.click() : priceOk();
  if (NP.tab === 'cal') return calOk();
  if (spotting() && NP.btn === 1) return comparePrices(n);
  if (['disc', 'wish', 'cal'].includes(NP.tab)) {
    if (n) return openGamePage(n);
    return NP.wish?.connected === false ? connectSteam() : undefined;
  }
  if (n && NP.tab === 'new') { const r = relPicture(n); return openReader({ ...r, source: 'Ultra Front End' }, r.image || 'assets/intro-wave.jpg'); }  // its own picture, else the wave
  if (n) openReader(n, n.image || n.cover); else if (NP.tab === 'games' && NP.games && !NP.items.length && !LIB.some(g => g.appid) && API) connectSteam();
}
$('#newspage').addEventListener('click', e => {
  const t = e.target.closest('.al-tab'), c = e.target.closest('.np-card');
  if (e.target.closest('.st-find')) return storeSearch();
  const act = e.target.closest('.spot-btn'), tile = e.target.closest('.spot-tiles .spot-tile');
  if (act || tile) NP.btn = null;
  if (act) return act.dataset.a === 'steam' ? newsOpen() : comparePrices(NP.items[NP.i]);
  if (tile) { if (+tile.dataset.i === NP.i) return newsOpen(); NP.i = +tile.dataset.i; return drawSpot(); }
  if (t) { const keys = pageTabs().map(x => x[0]); return newsTab(keys.indexOf(t.dataset.k) - keys.indexOf(NP.tab)); }
  // a shop in a game's list: a click only picks it, and its Open button (or A) goes to the browser
  if (c && NP.tab !== 'cal') { NP.i = +c.dataset.i; newsFocus(); if (!(NP.tab === 'price' && NP.deal) || e.target.closest('.pr-open')) newsOpen(); } else if (e.target.closest('.d-empty')) newsOpen();
});

// ---------- search ----------
// Type on a keyboard, or with the controller on the on-screen keys (A types, Y deletes). Matching games appear as
// covers; choosing one jumps to it in the row and opens its details.
const SR = { open: false, zone: 'kb', row: 1, col: 0, r: 0, results: [], scope: null, prompt: null, entry: null, shift: false };  // scope: 'pc' / 'emu' from the Library / Emulators page
// laid out like a real keyboard (the rows are staggered in styles.css)
const KB_ROWS = [[...'1234567890', 'Delete'], 'QWERTYUIOP', 'ASDFGHJKL', [...'ZXCVBNM', '#+='], [N('Space'), N('Clear')]];
// searching: #+= gives the symbols game names use (& : ' - and the rest); ABC goes back
const KB_SEARCH_SYM = [[...'1234567890', 'Delete'], [...'!@#$%^&*()'], [...'-_=+[]{}\\|'], [...';:\'"`~<>?', 'ABC'], [',', '.', '/', N('Space'), N('Clear')]];
// Typing into a Settings field (SR.entry) adds Shift, the symbols names and keys use, and Paste
const KB_TEXT = [[...'1234567890', 'Delete'], [...'QWERTYUIOP-'], [..."ASDFGHJKL':"], ['Shift', ...'ZXCVBNM./'], ['#+=', '@', '_', 'Space', 'Clear', N('Paste'), N('Done')]];
// The #+= key swaps the letters for every other symbol (Wi-Fi passwords and keys use them); ABC swaps back. Same five rows, so the highlight stays put.
const KB_SYM = [[...'1234567890', 'Delete'], [...'!@#$%^&*()'], [...'-_=+[]{}\\|'], [...';:\'"`~<>?'], ['ABC', ',', '.', '/', 'Space', 'Clear', 'Paste', 'Done']];
// A secret (password, key) gets a Show / Hide key before Done; on the symbols page Done is last in the same way
const kbRows = () => !SR.entry ? (SR.sym ? KB_SEARCH_SYM : KB_ROWS) : (SR.sym ? KB_SYM : KB_TEXT).map((row, r, all) => r === all.length - 1 && SR.entry.secret ? [...row.slice(0, -1), SR.reveal ? N('Hide') : N('Show'), 'Done'] : row);
// (Done joins only the last row of the naming keyboard: the number row is an array too)
const kbRow = r => { const row = kbRows()[r]; return typeof row === 'string' ? [...row] : SR.prompt && !SR.entry && r === kbRows().length - 1 ? [...row, 'Done'] : row; };
const kbCase = k => SR.shift ? k : k.toLowerCase();
const normT = t => t.toLowerCase().normalize('NFKD').replace(/[^a-z0-9 ]/g, '');
// With a prompt the same keys name something instead of searching: Done hands the text to the prompt.
// With an entry (a Settings or setup text field) they type it exactly as shown, starting from what the field holds.
function openSearch(scope = null, prompt = null, entry = null) {
  const under = SR.open && !SR.prompt ? $('#srq').value : null;  // a search that's open (its game's menu asks for a name): it comes back when this closes
  SR.under = under;
  SR.open = true; SR.zone = 'kb'; SR.row = 1; SR.col = 0; SR.r = 0; SR.scope = scope; SR.prompt = prompt; SR.entry = entry; SR.shift = false; SR.sym = false; SR.reveal = false; SR.typed = false;
  $('#srq').type = entry?.secret ? 'password' : 'text';  // dots until Show is chosen
  $('#srq').placeholder = entry ? entry.label : prompt ? T('Name your collection') : scope === 'pc' ? T('Search your PC games') : scope === 'emu' ? T('Search your ROMs') : T('Search your games');
  document.body.classList.add('search-open'); $('#search').classList.toggle('entry', !!entry); $('#search').classList.toggle('asks', !!(entry || prompt));
  kbDraw();
  $('#srq').value = entry ? val(entry.id) : ''; searchRun(); tick(600, .07);
}
function kbDraw() {
  $('#search .sr-kb').classList.toggle('sym', !!SR.sym);  // (the symbols page has no wide Shift key)
  $('#search .sr-kb').innerHTML = kbRows().map((_, r) => `<div class="sr-krow">${kbRow(r).map((k, c) =>
    `<div class="sr-key${k.length > 1 ? ' wide' : ''}${k === 'Space' ? ' space' : ''}${k === 'Shift' && SR.shift ? ' on' : ''}" data-r="${r}" data-c="${c}">${k === 'Delete' ? '⌫ ' + T('Delete') : k === 'Shift' ? '⇧ ' + T('Shift')
      : k.length > 1 ? Tv(k) : SR.entry ? kbCase(k) : SR.prompt ? k.toLowerCase() : k}</div>`).join('')}</div>`).join('');  // a name types in lower case until Done capitalises it
  const field = $('#search .sr-field'), kb = $('#search .sr-kb');
  requestAnimationFrame(() => { if (field && kb.offsetWidth) { field.style.width = kb.offsetWidth + 'px'; field.style.maxWidth = '100%'; } });  // the box as wide as the keyboard under it
}
function closeSearch() {
  const entry = SR.entry, under = SR.under;
  SR.under = null; SR.open = false; SR.prompt = null; SR.entry = null; document.body.classList.remove('search-open'); tick(420, .06);
  $('#srq').blur();  // (left focused, the hidden box would keep taking Left, Right and letter keys from the home screen)
  watchAnims($('#search .sr-results'), false);  // hidden, not gone: its animated covers would keep playing
  if (entry && P.open) renderPanel();  // back on the field's row
  if (under != null) { openSearch(); $('#srq').value = under; searchRun(); }
}
// A text field in Settings or the setup guide, chosen with a controller or the mouse: Done writes the text into it, B leaves it as it was
function fieldKeyboard(it) {
  openSearch(null, text => { const f = $(`#panel input[data-id="${it.id}"]`); if (f) f.value = text; }, it);
  renderPanel();  // the highlight moves to this row, and its field loses the focus so real keys type on the keyboard
}
async function kbPaste() {
  let t;
  // through the helper: the window would ask permission first, in a prompt a controller can't answer
  try { t = API ? (await api('/api/clipboard', {})).text : await navigator.clipboard.readText(); } catch { return toast(T('Couldn’t read the clipboard')); }
  if (!SR.open) return;
  if (!t) return toast(T('Nothing to paste'));
  $('#srq').value += t; tick(760, .04); searchRun();
}
// A real keyboard types straight in (the box only shows the text, so the D-pad never moves a text cursor); typing
// moves the highlight to the results so Enter opens the best match.
function searchKey(ch) {
  $('#srq').value += ch.toLowerCase(); tick(760, .03); searchRun(); afterKey();
}
// After a real key the highlight is never left on an on-screen key, where Enter would type it: it goes to Done when
// naming something, else to the best match; with no match Enter does nothing until the arrows move the highlight
const kbToDone = () => { SR.zone = 'kb'; SR.row = kbRows().length - 1; SR.col = kbRow(SR.row).indexOf('Done'); };
const afterKey = () => { SR.typed = true; if (SR.prompt) kbToDone(); else if (SR.results.length) { SR.zone = 'res'; SR.r = 0; } searchFocus(); };
function entryKey(ch) { $('#srq').value += ch; tick(760, .03); kbToDone(); searchRun(); }
function searchRun() {
  const q = $('#srq'), max = SR.entry ? SR.entry.max : SR.prompt && 40;  // the longest name the helper keeps
  if (max && q.value.length > max) { q.value = q.value.slice(0, max); toast(T('{n} characters at most', { n: max }), 1600); }
  if (SR.prompt) {
    SR.results = [];
    $('#search .sr-results').innerHTML = SR.entry ? `<div class="d-empty"><b>${esc(SR.entry.label)}</b><br>${T('Type it here, then choose Done.')}</div>`
      : `<div class="d-empty">${T('Type a name, then choose Done.')}</div>`;
    if (SR.entry) q.scrollLeft = q.scrollWidth;  // a long key shows its end, where the typing is
    return searchFocus();
  }
  const words = normT(q.value).split(' ').filter(Boolean);
  const initials = t => normT(t).split(' ').filter(Boolean).map(w => /^\d+$/.test(w) ? w : w[0]).join('');  // "gta" finds Grand Theft Auto
  const hay = g => normT(`${g.title} ${platformOf(g)}`) + ' ' + initials(g.title);
  const inScope = g => !SR.scope || (SR.scope === 'emu') === (g.source === 'Emulators');
  SR.results = !words.length ? [] : LIB.filter(g => !g.hidden && inScope(g) && words.every(w => hay(g).includes(w)))
    .sort((a, b) => (normT(b.title).startsWith(words[0]) - normT(a.title).startsWith(words[0])) || byRecent(a, b));
  SR.r = Math.min(SR.r, Math.max(0, SR.results.length - 1));
  if (!SR.results.length && SR.zone === 'res') SR.zone = 'kb';
  $('#search .sr-results').innerHTML = SR.results.length ? SR.results.map((g, i) => `<div class="sr-hit${needsInstall(g) ? ' dl' : ''}" data-i="${i}">
      <div class="sr-cover">${coverHTML(g)}${dlBadge(g)}${storeBadge(g)}</div>
      <div class="sr-name">${esc(g.title)}</div><div class="sr-plat">${esc(platformOf(g))}</div></div>`).join('')
    : `<div class="d-empty">${words.length ? T('No games match that.') : T('Start typing to find a game.')}</div>`;
  searchFocus();
}
// Y (or a right-click) on a result: that game's menu, the same as on Home
function searchMenu() { const g = SR.zone === 'res' && !SR.prompt && SR.results[SR.r]; if (g) openQuick(g); }
function searchFocus() {
  document.querySelectorAll('#search .sr-key').forEach(e => e.classList.toggle('sel', SR.zone === 'kb' && +e.dataset.r === SR.row && +e.dataset.c === SR.col));
  document.querySelectorAll('#search .sr-hit').forEach(e => e.classList.toggle('sel', SR.zone === 'res' && +e.dataset.i === SR.r));
  $('#search .sr-hit.sel')?.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'smooth' });
  watchAnims($('#search .sr-results'), SR.open);
}
function searchType(k) {
  const q = $('#srq');
  if (k === 'Done' && SR.entry) { SR.prompt(q.value); return closeSearch(); }  // exactly as typed; nothing at all clears the field
  if (k === 'Shift') { SR.shift = !SR.shift; tick(640, .04); kbDraw(); return searchFocus(); }
  if (k === 'Paste') return kbPaste();
  if (k === '#+=' || k === 'ABC') { SR.sym = !SR.sym; SR.col = Math.min(SR.col, kbRow(SR.row).length - 1); tick(640, .04); kbDraw(); return searchFocus(); }
  if (k === 'Show' || k === 'Hide') { SR.reveal = !SR.reveal; q.type = SR.reveal ? 'text' : 'password'; tick(640, .04); kbDraw(); return searchFocus(); }
  if (k === 'Done') {
    const name = q.value.trim().split(' ').filter(Boolean).map(w => w[0].toUpperCase() + w.slice(1)).join(' '), done = SR.prompt;
    if (!name) return toast(T('Type a name first'));
    closeSearch();
    return done(name);
  }
  q.value = k === 'Delete' ? q.value.slice(0, -1) : k === 'Clear' ? '' : q.value + (k === 'Space' ? ' ' : SR.entry ? kbCase(k) : k.toLowerCase());
  tick(k === 'Delete' || k === 'Clear' ? 520 : 760, .04); searchRun();
}
function searchMove(dx, dy) {
  if (SR.zone === 'kb') {
    if (dy > 0 && SR.row === kbRows().length - 1) { if (SR.results.length) SR.zone = 'res'; }  // the results row is below the keys
    else if (dy) { SR.row = clamp(SR.row + dy, 0, kbRows().length - 1); SR.col = Math.min(SR.col, kbRow(SR.row).length - 1); }
    else SR.col = clamp(SR.col + dx, 0, kbRow(SR.row).length - 1);
  } else if (dy < 0) SR.zone = 'kb';
  else if (dx) SR.r = clamp(SR.r + dx, 0, SR.results.length - 1);
  SR.typed = false;
  tick(700, .03); searchFocus();
}
// Enter after typing with no match: nothing (the highlighted key wasn't chosen)
function searchEnter() { if (!(SR.typed && lastSrc === 'key' && SR.zone === 'kb' && !SR.prompt)) searchOk(); }
function searchOk() {
  if (SR.zone === 'kb') return searchType(kbRow(SR.row)[SR.col]);
  const g = SR.results[SR.r];
  if (g) openFromPage(g);
}
// Details for a game chosen on the Search or Library page: the page closes, the game is selected in the row behind, and B comes back
function openFromPage(g) {
  const lib = LP.open ? lpState() : null;
  const from = SR.open ? { page: 'search', scope: SR.scope, q: $('#srq').value, id: g.id, lib } : lib;
  if (!from) return openDetails(g);
  if (SR.open) closeSearch();
  if (LP.open) closeLibraryPage();
  showInRow(g);
  openDetails(g, from);
}
// A game opened from a page is selected in the row behind the details screen; the tab changes only if it isn't there
function showInRow(g) {
  if (!TABS[S.tab].has(g)) { S.tab = 0; S.tabName = 'All Games'; save(); renderTabs(); }
  S.sel[TABS[S.tab].name] = g.id;
  S.zone = 0; buildRow(false);
}
$('#search').addEventListener('contextmenu', e => {
  const h = e.target.closest('.sr-hit'); if (!h || SR.prompt) return;
  e.preventDefault(); SR.zone = 'res'; SR.r = +h.dataset.i; searchFocus(); searchMenu();
});
$('#search').addEventListener('click', e => {
  const k = e.target.closest('.sr-key'), h = e.target.closest('.sr-hit');
  if (k) { SR.zone = 'kb'; SR.row = +k.dataset.r; SR.col = +k.dataset.c; searchOk(); }
  else if (h) { SR.zone = 'res'; SR.r = +h.dataset.i; searchOk(); }
});

// ---------- library / emulators pages ----------
// A full grid of your games, PC and emulated. LB/RB pick a category (installed, a store or console, a genre), X changes
// the order, Y is the game's menu, A opens its details.
const LP = { open: false, cat: 0, sort: 0, i: 0, cats: [], zone: 'grid', h: 0, f: {}, saved: [] };  // zone 'head': the Search / Sort buttons; f: the filter in use, saved: the saved ones
const STATUS_RANK = { playing: 0, want: 1, finished: 2, dropped: 3 };  // Status order: what's being played first, games with no status last
const LP_SORTS = [[T('A–Z'), (a, b) => a.title.localeCompare(b.title)], [T('Recently played'), byRecent],
  [T('Most played'), (a, b) => (b.minutes || 0) - (a.minutes || 0) || a.title.localeCompare(b.title)],
  [T('Recently added'), (a, b) => (b.firstSeen || 0) - (a.firstSeen || 0) || a.title.localeCompare(b.title)],  // when the helper first saw it (0 for games it already had)
  [T('Status'), (a, b) => (STATUS_RANK[a.status] ?? 9) - (STATUS_RANK[b.status] ?? 9) || a.title.localeCompare(b.title)]];
const lpBase = () => LIB.filter(g => !g.hidden && (LP.mode !== 'emu' || g.source === 'Emulators'));  // (the Emulators page: emulated games only)
// Filters: {installed: 'yes'|'no', played: 'yes'|'never', favourites: true, status: [ids], source: [store or console names], collection: [names]}.
// Different kinds must all match; several values of one kind (two stores) match any. Saved ones are kept by the helper with the profile.
const lpStores = g => g.copies ? g.copies.map(c => c.source) : [g.source];  // a game owned on several stores counts for each
const lpMatch = f => g => (!f.installed || (f.installed === 'yes') === (g.installed !== false))
  && (!f.played || (f.played === 'yes') === !!(g.minutes || g.lastPlayed)) && (!f.favourites || !!g.favorite)
  && (!f.status || f.status.includes(g.status)) && (!f.collection || f.collection.some(n => (g.collections || []).includes(n)))
  && (!f.source || f.source.some(s => lpStores(g).includes(s) || g.source === 'Emulators' && platformOf(g) === s));
const lpFilterOn = (f = LP.f) => Object.keys(f).some(k => k !== 'name');
// "Installed · Never played · Steam": the filter in words
const lpSummary = (f = LP.f) => [f.installed && (f.installed === 'yes' ? T('Installed') : T('Not installed')), f.favourites && T('Favourites'), f.played && (f.played === 'yes' ? T('Played') : T('Never played')),
  ...(f.status || []).map(statusLabel), ...(f.source || []), ...(f.collection || [])].filter(Boolean).join(' · ');
function lpCategories() {
  const base = lpBase(), cats = [{ name: 'All', label: T('All'), has: () => true }];
  const count = f => base.filter(f).length;
  if (count(g => g.favorite)) cats.push({ name: 'Favourites', label: T('Favourites'), has: g => g.favorite });
  [...new Set(base.flatMap(g => g.collections || []))].sort((a, b) => a.localeCompare(b)).forEach(n => cats.push({ name: n, has: g => (g.collections || []).includes(n) }));
  if (count(g => g.installed !== false) && count(g => g.installed === false)) cats.push({ name: 'Installed', label: T('Installed'), has: g => g.installed !== false });
  const pc = base.filter(g => g.source !== 'Emulators'), roms = base.filter(g => g.source === 'Emulators');
  const stores = g => g.copies ? g.copies.map(c => c.source) : [g.source];  // a game owned on several stores is listed under each
  [...new Set(pc.flatMap(stores))].sort((a, b) => pc.filter(g => stores(g).includes(b)).length - pc.filter(g => stores(g).includes(a)).length)
    .forEach(src => cats.push({ name: src, has: g => stores(g).includes(src) }));
  const rank = n => (PLATFORM_ORDER.indexOf(n) + 1) || 99;  // then a category for each console
  [...new Set(roms.map(platformOf))].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b)).forEach(sys => cats.push({ name: sys, has: g => g.source === 'Emulators' && platformOf(g) === sys, platform: true }));
  const genres = {};
  base.forEach(g => (g.genres || []).forEach(x => genres[x] = (genres[x] || 0) + 1));
  Object.entries(genres).filter(([, n]) => n >= 2).sort((a, b) => b[1] - a[1]).forEach(([x]) => cats.push({ name: x, has: g => (g.genres || []).includes(x), genre: true }));
  return cats;
}
const lpItems = () => lpBase().filter(lpMatch(LP.f)).filter(LP.cats[LP.cat]?.has || (() => true)).sort(LP_SORTS[LP.sort][1]);
function openLibraryPage(mode) {  // 'emu' (Home's Emulators button): the same page with only the emulated games, a category per console
  if (!LIB.length) return toast(T('No games yet. Open Settings to add your libraries and accounts.'));
  LP.mode = mode === 'emu' ? 'emu' : '';
  const cats = lpCategories(), first = 0;
  if (LP.mode && !lpBase().length) return toast(T('No emulated games yet. Put your games in the console folders inside your ROMs folder (Settings › Systems shows them), and they appear here by themselves'), 6000);
  Object.assign(LP, { open: true, cat: first, i: 0, zone: 'grid', h: 0, cats, f: {} });
  if (API) api('/api/filters').then(r => { LP.saved = r.filters || []; }).catch(() => {});
  document.body.classList.add('lib-open'); tick(600, .07); renderLibraryPage();
}
function closeLibraryPage() {
  LP.open = false; document.body.classList.remove('lib-open'); tick(420, .06);
  watchAnims($('#libpage .lp-grid'), false);  // hidden, not gone: its animated covers would keep playing
}
function lpCat(dir) {
  const n = clamp(LP.cat + dir, 0, LP.cats.length - 1);
  if (n !== LP.cat) { LP.cat = n; LP.i = 0; tick(760, .04); renderLibraryPage(); $('#libpage .lp-grid').scrollTop = 0; }
}
// X (or the Sort button): the order, and Filter at the top, which has its own menu
function lpSort() {
  sysMenu(T('Sort and filter'), [
    { label: T('Filter'), ic: icon('sliders'), run: () => lpFilterMenu() },
    ...LP_SORTS.map(([name], j) => ({ label: name + (j === LP.sort ? '  ✓' : ''), ic: icon('library'), run: () => { LP.sort = j; LP.i = 0; tick(680, .04); renderLibraryPage(); toast(T('Sorted: {order}', { order: name }), 1400); } })),
  ], lpFilterOn() ? lpSummary() : '');
}
const FILTER_ON = '  ✓';
// The filter menu: each row switches one thing on or off and the menu stays open, ticks showing what is on. Choosing the
// other of a pair (Installed only / Not installed) swaps. Saved filters and "Save this filter" are at the top.
function lpFilterItems(base) {
  const f = LP.f, on = (k, v) => v === undefined ? !!f[k] : Array.isArray(f[k]) ? f[k].includes(v) : f[k] === v;
  const flip = (k, v, multi) => { const n = { ...f }; if (multi) { const l = (n[k] || []).includes(v) ? n[k].filter(x => x !== v) : [...(n[k] || []), v]; if (l.length) n[k] = l; else delete n[k]; } else if (v === true ? n[k] : n[k] === v) delete n[k]; else n[k] = v; LP.f = n; };
  const row = (k, v, label, multi, ic = 'sliders') => ({ label: label + (on(k, v === true ? undefined : v) ? FILTER_ON : ''), ic: icon(ic), stay: true, run: () => { flip(k, v, multi); lpFilterChanged(); } });
  const sources = [...new Set(base.flatMap(lpStores).filter(s => s !== 'Emulators').concat(base.filter(g => g.source === 'Emulators').map(platformOf)))],
    names = [...new Set(base.flatMap(g => g.collections || []))].sort((a, b) => a.localeCompare(b));
  return [
    ...(lpFilterOn() ? [{ label: T('Clear filters'), ic: icon('close'), stay: true, run: () => { LP.f = {}; lpFilterChanged(); } },
      { label: T('Save this filter'), ic: icon('star'), run: lpSaveFilter }] : []),
    ...(LP.saved.length ? [{ label: T('Saved filters'), ic: icon('library'), run: () => lpSavedMenu() }] : []),
    row('installed', 'yes', T('Installed only')), row('installed', 'no', T('Not installed')), row('favourites', true, T('Favourites'), false, 'star'),
    row('played', 'never', T('Never played')), row('played', 'yes', T('Played')),
    ...STATUS_LIST.map(([k, label]) => row('status', k, Tv(label), true, 'target')),
    ...sources.map(s => row('source', s, s, true, 'pad')),
    ...names.map(n => row('collection', n, n, true, 'library')),
  ];
}
// (the same menu drawn again in place after a row changed it, the highlight staying on the row it was on even when
// Clear filters and Save this filter appear or go above it)
function lpFilterMenu() {
  const items = lpFilterItems(lpBase()), meta = lpFilterOn() ? lpSummary() : '';
  if (Q.open && Q.game?.lpf) {
    Q.i = clamp(Q.i + items.length - Q.items.length, 0, items.length - 1); Q.items = items;
    $('#quick .q-list').innerHTML = items.map((it, j) => `<div class="q-item${it.warn ? ' warn' : ''}" data-i="${j}">${it.ic}<span>${esc(it.label)}</span></div>`).join('');
    $('#quick .q-meta').textContent = meta;
    return quickFocus();
  }
  sysMenu(T('Filter'), items, meta); Q.game.lpf = true;
}
function lpRedraw() { LP.i = 0; renderLibraryPage(); $('#libpage .lp-grid').scrollTop = 0; }
function lpFilterChanged() { lpRedraw(); lpFilterMenu(); }
async function lpStoreFilters(list) {
  try { LP.saved = (await api('/api/filters', { filters: list })).filters; return true; } catch (e) { toast(e.message); return false; }
}
// "Save this filter": a name from the on-screen keyboard; the same name again replaces that filter
function lpSaveFilter() {
  if (!API) return toast(T('Start the frontend with Start Frontend.bat first'));
  openSearch(null, async text => {
    const name = text.split(/\s+/).filter(Boolean).join(' ');
    if (!name) return toast(T('Type a name first'));
    if (await lpStoreFilters([...LP.saved.filter(s => s.name.toLowerCase() !== name.toLowerCase()), { ...LP.f, name }])) toast(T('Saved the filter {name}', { name }));
  }, { id: 'filtername', label: T('Name this filter'), max: 40 });
}
function lpSavedMenu() {
  sysMenu(T('Saved filters'), LP.saved.map(s => ({ label: s.name, ic: icon('sliders'), run: () => lpSavedActions(s) })));
}
function lpSavedActions(s) {
  sysMenu(s.name, [
    { label: T('Apply'), ic: icon('sliders'), run: () => { const { name, ...f } = s; LP.f = f; lpRedraw(); } },
    { label: T('Rename'), ic: icon('keyboard'), run: () => {
      openSearch(null, async text => {
        const to = text.split(/\s+/).filter(Boolean).join(' ');
        if (!to) return toast(T('Type a name first'));
        if (await lpStoreFilters(LP.saved.filter(x => x.name !== s.name && x.name.toLowerCase() !== to.toLowerCase()).concat({ ...s, name: to }))) toast(T('Renamed to {name}', { name: to }));
      }, { id: 'filtername', label: T('New name for {title}', { title: s.name }), max: 40 });
      $('#srq').value = s.name; searchRun();
    } },
    { label: T('Delete'), ic: icon('close'), warn: true, run: async () => { if (await lpStoreFilters(LP.saved.filter(x => x.name !== s.name))) toast(T('Deleted the filter {name}', { name: s.name })); } },
  ]);
}
function renderLibraryPage() {
  const items = LP.shown = lpItems(), cat = LP.cats[LP.cat];  // (LP.shown: what's drawn, which a rescan doesn't change)
  $('#libpage .lp-head').innerHTML = `<div><h1>${LP.mode === 'emu' ? T('Emulators') : T('Library')}</h1>
      <div class="np-sub">${Tn(items.length, '{n} game', '{n} games')}${cat && cat.name !== 'All' ? ` · ${esc(cat.label || cat.name)}` : ''} · ${T('{lb} and {rb} change category', { lb: btn('lb'), rb: btn('rb') })}</div>
      ${lpFilterOn() ? `<div class="np-sub lp-filt">${esc(lpSummary())} · <u class="lp-clear">${T('Clear filters')}</u></div>` : ''}</div>
    <div class="lp-btns"><div class="lp-btn lp-find">${icon('search')}${T('Search')}</div><div class="lp-btn lp-sort"><b>${btn('x')}</b> ${T('Sort: {order}', { order: LP_SORTS[LP.sort][0] })}</div></div>`;
  $('#libpage .lp-cats').innerHTML = LP.cats.map((c, i) => `${c.genre && !LP.cats[i - 1]?.genre ? '<span class="lp-sep"></span>' : ''}<div class="al-tab${i === LP.cat ? ' sel' : ''}" data-c="${i}">${
      c.platform ? tabIcon(c.name) : ''}${c.platform && isWordmark(c.name) ? '' : `<span class="lp-name">${esc(c.label || c.name)}</span>`}<span>${lpBase().filter(lpMatch(LP.f)).filter(c.has).length}</span></div>`).join('');
  $('#libpage .lp-cats .al-tab.sel')?.scrollIntoView({ inline: 'center', block: 'nearest', behavior: 'smooth' });
  $('#libpage .lp-grid').innerHTML = items.length ? items.map((g, i) => `<div class="sr-hit lp-hit${needsInstall(g) ? ' dl' : ''}" data-i="${i}" style="animation-delay:${Math.min(i, 20) * 18}ms">
      <div class="sr-cover">${coverHTML(g)}${dlBadge(g)}${storeBadge(g)}</div>
      <div class="sr-name">${esc(g.title)}</div><div class="sr-plat">${esc(g.source === 'Emulators' ? platformOf(g) : g.source)}${g.minutes ? ' · ' + fmtTime(g.minutes) : ''}</div></div>`).join('')
    : lpFilterOn() ? `<div class="d-empty"><b>${T('No games match')}</b><br>${T('Press {button} and choose Filter, then Clear filters', { button: btn('x') })}</div>` : `<div class="d-empty">${T('No games here.')}</div>`;
  lpFocus();
}
// A cover over the game's name, which shows when there's no art or it fails to load (as on the home row)
const coverHTML = g => `<span>${esc(g.title)}</span>${g.cover ? `<img src="${esc(g.cover)}"${g.coverAnim ? ` data-anim="${esc(g.coverAnim)}" data-still="${esc(g.cover)}"` : ''} alt="" loading="lazy" onerror="${g.coverAnim ? 'coverFailed(this)' : 'this.remove()'}">` : ''}`;
// An animated cover that won't load: back to its still for good (only a still that fails takes the image away)
function coverFailed(im) {
  if (im.dataset.anim && im.getAttribute('src') === im.dataset.anim) { delete im.dataset.anim; im.src = im.dataset.still; }
  else coverRetry(im);
}
// A cover that didn't load (the helper busy or restarting) tries again twice before its tile shows the name card
function coverRetry(im) {
  // hidden until a retry loads (Mac's web view draws a "?" box for a picture that didn't load; Windows draws nothing)
  im.style.visibility = 'hidden';
  im.onload = () => { im.style.visibility = ''; };
  const n = +(im.dataset.retry || 0);
  if (n >= 2) return im.remove();
  im.dataset.retry = n + 1;
  const src = im.getAttribute('src') || '';
  setTimeout(() => { if (im.isConnected) im.src = src.replace(/([?&])r=\d+&?/, '$1').replace(/[?&]$/, '') + (src.includes('?') ? '&' : '?') + 'r=' + (n + 1); }, 1500 * (n + 1));
}
// Keeps the selected item in view by gliding the list towards it: each move (and the repeats while a direction is held)
// only moves the target, so stepping row after row reads as one smooth scroll, not a jump and a stop per step
function glideTo(box, el, pad = 0.12) {
  if (!box || !el) return;
  const b = box.getBoundingClientRect(), r = el.getBoundingClientRect(), room = b.height * pad, max = box.scrollHeight - box.clientHeight;
  const now = box._glide ? box._target : box.scrollTop;
  let t = now;
  if (r.top - room < b.top) t = now - (b.top + room - r.top);
  else if (r.bottom + room > b.bottom) t = now + (r.bottom + room - b.bottom);
  box._target = clamp(t, 0, max);
  if (box._glide && performance.now() - box._glideAt < 250) return;  // one already running (a stalled one is restarted)
  cancelAnimationFrame(box._glide);
  const step = () => {
    const d = box._target - box.scrollTop, before = box.scrollTop;
    if (Math.abs(d) < 1) { box.scrollTop = box._target; box._glide = 0; return; }
    box._glideAt = performance.now();
    box.scrollTop += Math.sign(d) * Math.max(1, Math.abs(d) * .14);
    if (box.scrollTop === before) { box._glide = 0; return; }
    box._glide = requestAnimationFrame(step);
  };
  box._glideAt = performance.now();
  box._glide = requestAnimationFrame(step);
}
function lpFocus() {
  document.querySelectorAll('#libpage .lp-btn').forEach((e, j) => e.classList.toggle('sel', LP.zone === 'head' && j === LP.h));
  $('#libpage .lp-cats').classList.toggle('focus', LP.zone === 'cats');
  document.querySelectorAll('#libpage .lp-hit').forEach(e => e.classList.toggle('sel', LP.zone === 'grid' && +e.dataset.i === LP.i));
  glideTo($('#libpage .lp-grid'), $('#libpage .lp-hit.sel'));
  watchAnims($('#libpage .lp-grid'), LP.open);
}
function lpMove(dx, dy) {
  const hits = [...document.querySelectorAll('#libpage .lp-hit')];
  const cols = hits.filter(e => e.offsetTop === hits[0]?.offsetTop).length || 1;
  if (LP.zone === 'head') {  // Search / Sort buttons above the grid
    if (dx) LP.h = clamp(LP.h + dx, 0, 1); else if (dy > 0) LP.zone = 'cats';
    tick(700, .03); return lpFocus();
  }
  if (LP.zone === 'cats') {  // the category row: left and right change category straight away
    if (dx) return lpCat(dx);
    LP.zone = dy < 0 ? 'head' : hits.length ? 'grid' : 'cats';
    tick(700, .03); return lpFocus();
  }
  if (dy < 0 && LP.i < cols) { LP.zone = 'cats'; tick(700, .03); return lpFocus(); }
  const n = clamp(LP.i + dx + dy * cols, 0, hits.length - 1);
  if (n !== LP.i) { LP.i = n; tick(700, .03); lpFocus(); }
}
// LT and RT: the highlight moves a screenful (the rows the grid shows) up or down, keeping its column
function lpPage(dir) {
  const hits = [...document.querySelectorAll('#libpage .lp-hit')];
  if (!hits.length) return;
  const cols = hits.filter(e => e.offsetTop === hits[0].offsetTop).length || 1;
  const rowH = hits[cols] ? hits[cols].offsetTop - hits[0].offsetTop : hits[0].offsetHeight;
  const rows = Math.max(1, Math.floor($('#libpage .lp-grid').clientHeight / rowH));
  const n = clamp(LP.i + dir * rows * cols, 0, hits.length - 1);
  if (LP.zone === 'grid' && n === LP.i) return;
  LP.zone = 'grid'; LP.i = n; tick(700, .03); lpFocus();
}
const LP_PAGING = { pageUp: () => lpPage(-1), pageDown: () => lpPage(1) };
function lpOpen() {
  if (LP.zone === 'head') return LP.h === 0 ? openSearch(LP.mode || null) : lpSort();
  if (LP.zone === 'cats') { LP.zone = 'grid'; tick(700, .03); return lpFocus(); }
  const g = lpGame();
  if (g) openFromPage(g);
}
const lpGame = () => (LP.shown || lpItems())[LP.i];  // the game drawn there, even if the library reloaded since
// Y (or a right-click) on a tile: that game's menu, the same as on Home
function lpMenu() { const g = LP.zone === 'grid' && lpGame(); if (g) openQuick(g); }
// The page drawn again after the library changed under it, on the same category if it's still there
function lpRefresh() {
  const name = LP.cats[LP.cat]?.name;
  LP.cats = lpCategories(); LP.cat = Math.max(0, LP.cats.findIndex(c => c.name === name));
  LP.i = clamp(LP.i, 0, Math.max(0, lpItems().length - 1));
  renderLibraryPage();
}
$('#libpage').addEventListener('click', e => {
  const c = e.target.closest('.al-tab'), h = e.target.closest('.lp-hit');
  if (c) { LP.cat = +c.dataset.c; LP.i = 0; renderLibraryPage(); }
  else if (h) { LP.zone = 'grid'; LP.i = +h.dataset.i; lpOpen(); }
  else if (e.target.closest('.lp-clear')) { LP.f = {}; lpRedraw(); }
  else if (e.target.closest('.lp-sort')) lpSort();
  else if (e.target.closest('.lp-find')) openSearch(LP.mode || null);
});
$('#libpage').addEventListener('contextmenu', e => {
  const h = e.target.closest('.lp-hit'); if (!h) return;
  e.preventDefault(); LP.zone = 'grid'; LP.i = +h.dataset.i; lpFocus(); lpMenu();
});

// ---------- album: Still screenshots and recordings taken while playing ----------
// The helper ties every Still capture made during a game to that game. Two views (Screenshots, Gameplay), each
// grouped by game, newest first. LB/RB switch views; A opens the full-screen viewer.
const AL = { open: false, all: [], view: 'screenshot', i: 0, still: true };
const albumItems = () => AL.all.filter(c => c.kind === AL.view);
const fmtClock = s => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}`;
const fmtWhen = t => `${fmtDate(t)} · ${new Date(t * 1000).toLocaleTimeString(LOC([]), { hour: 'numeric', minute: '2-digit', ...H12, ...zoneOpt() })}`;
async function openAlbum() {
  if (!API) return toast(T('Start the frontend with Start Frontend.bat to see your album'));
  AL.open = true; AL.i = 0;
  document.body.classList.add('album-open');
  tick(600, .07);
  try { const r = await api('/api/album'); AL.all = r.captures; AL.still = r.still; } catch (e) { AL.all = []; toast(e.message); }  // (not the last visit's captures)
  if (AL.open) renderAlbum();
}
function closeAlbum() { AL.open = false; document.body.classList.remove('album-open'); tick(420, .06); }
function albumTab(dir) {
  const next = dir > 0 ? 'video' : 'screenshot';
  if (next !== AL.view) { AL.view = next; AL.i = 0; tick(760, .04); renderAlbum(); }
}
function renderAlbum() {
  const count = k => AL.all.filter(c => c.kind === k).length;
  $('#albumpage .al-tabs').innerHTML = [['screenshot', T('Screenshots')], ['video', T('Gameplay')]].map(([k, label]) =>
    `<div class="al-tab${AL.view === k ? ' sel' : ''}" data-k="${k}">${label}<span>${count(k)}</span></div>`).join('');
  const items = albumItems();
  let html = '', game = null;
  items.forEach((c, i) => {
    if (c.game !== game) { game = c.game; html += `<div class="al-game">${esc(c.title)}<span>${items.filter(x => x.game === game).length}</span></div>`; }
    html += `<div class="al-card${c.kind === 'video' ? ' video' : ''}" data-i="${i}" style="animation-delay:${Math.min(i, 16) * 30}ms">
      <div class="al-img"><img src="/api/album/thumb?id=${encodeURIComponent(c.id)}" alt="" loading="lazy" onload="this.classList.add('in')" onerror="this.remove()"></div>
      <div class="al-meta">${esc(fmtWhen(c.created))}${c.kind === 'video' && c.duration ? ` · ${fmtClock(c.duration)}` : ''}</div>
      <button class="al-more" aria-label="${esc(T('More: open or delete'))}">${icon('more')}</button></div>`;
  });
  const how = T('In a game, use the in-game menu, or hold {view} and press {rb} for a screenshot and {view} + {lb} to start or stop recording.', { view: btn('view', 0, 1, 1), rb: btn('rb', 0, 1, 1), lb: btn('lb', 0, 1, 1) });
  $('#albumpage .al-grid').innerHTML = html || `<div class="d-empty">${AL.still ? (AL.view === 'video' ? T('No gameplay recordings yet.') : T('No screenshots yet.')) : T('Take a screenshot or record a video from the in-game menu while you play, and it shows up here.')}</div>`;
  $('#albumpage .np-sub').textContent = how + (items.length ? ' ' + T('Press {button} (or ⋯) to trim, export for sharing or delete one.', { button: btn('y') }) : '');
  albumFocus();
}
function albumFocus() {
  document.querySelectorAll('#albumpage .al-card').forEach(e => e.classList.toggle('sel', +e.dataset.i === AL.i));
  const card = $('#albumpage .al-card.sel'), grid = $('#albumpage .al-grid');
  if (card && card.offsetTop < grid.offsetTop + grid.clientHeight / 2 && card === grid.querySelector('.al-card')) grid.scrollTop = 0;  // keep the first heading
  else card?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}
// ⋯ on a card (or Y): open it or delete it. Deleting asks once more, and moves the file to the Recycle Bin.
function albumMore(i = AL.i) {
  const c = albumItems()[i];
  if (!c) return;
  AL.i = i; albumFocus();
  captureMenu(c, albumOpen);
}
// What can be done with one capture: open it, trim a video, export it for sharing, delete it
function captureMenu(c, open, afterDelete) {
  const video = c.kind === 'video', what = video ? 'video' : 'screenshot';
  sysMenu(video ? T('Gameplay video') : T('Screenshot'), [
    ...(open ? [{ label: video ? T('Play') : T('View'), ic: video ? ICON_PLAY : icon('image'), run: open }] : []),
    ...(video ? [{ label: T('Trim and export'), ic: icon('sliders'), run: () => setTimeout(() => openTrim(c), 0) }] : []),
    { label: video ? T('Export for sharing') : T('Export for sharing'), ic: icon('download'), run: () => setTimeout(() => exportMenu(c), 0) },
    { label: (what === 'video' ? T('Delete this video') : T('Delete this screenshot')), ic: icon('close'), warn: true, run: () => setTimeout(() => albumDelete(c, afterDelete), 0) },
  ]);
}
// The sizes to export in, from the app (the same list it makes them with)
let EXPORT_PRESETS = null;
async function exportMenu(c, range) {
  try { EXPORT_PRESETS ||= await api('/api/album/presets'); } catch (e) { return toast(/404/.test(e.message) ? T('This needs the latest frontend update.') : e.message); }
  const list = EXPORT_PRESETS[c.kind === 'video' ? 'video' : 'screenshot'];
  sysMenu(range ? T('Export {length} clip', { length: fmtClock(range.end - range.start) }) : T('Export as'), list.map(p => ({ label: p.label, ic: icon(c.kind === 'video' ? 'album' : 'image'), run: () => setTimeout(() => exportCapture(c, p, range), 0) })));
}
async function exportCapture(c, preset, range) {
  toast(c.kind === 'video' ? T('Exporting the video… this can take a minute') : T('Exporting…'), 60000);
  let r;
  try { r = await api('/api/album/export', { id: c.id, preset: preset.id, ...(range || {}) }); } catch (e) { return toast(e.message, 5000); }
  toast(T('Saved: {name}', { name: r.name }), 3500);
  const mb = r.size / 1048576;
  sysMenu(T('Saved · {size}', { size: mb >= 1 ? `${fixed(mb, 1)} MB` : `${Math.max(1, Math.round(r.size / 1024))} KB` }), [
    { label: T('Done'), ic: icon('back'), run: () => {} },
    { label: T('Show in folder'), ic: icon('folder'), run: () => api('/api/album/reveal', { path: r.path }).catch(e => toast(e.message)) },
    { label: T('Export another size'), ic: icon('download'), run: () => setTimeout(() => exportMenu(c, range), 0) },
  ]);
}
// ---------- trimming a video, all with the controller ----------
// Left and right move the start or the end (held, it moves faster), up and down choose which, LB and RB jump five
// seconds, A plays the part kept, Y exports it, B goes back.
const TR = { open: false, c: null, dur: 0, start: 0, end: 0, which: 'start', held: 0 };
function openTrim(c) {
  $('#viewer video')?.pause();  // opened from the viewer: the video playing behind it stops
  TR.open = true; TR.c = c; TR.which = 'start'; TR.start = 0; TR.dur = c.duration || 0; TR.end = TR.dur;
  const box = $('#trimmer');
  box.innerHTML = `<div class="tr-head"><h2>${T('Trim')}</h2><span>${esc(c.title)}</span></div>
    <video class="tr-video" src="/api/album/file?id=${encodeURIComponent(c.id)}" preload="auto" playsinline></video>
    <div class="tr-bar"><div class="tr-keep"></div><i class="tr-mark s"></i><i class="tr-mark e"></i><b class="tr-now"></b></div>
    <div class="tr-times"><span class="tr-s"></span><span class="tr-len"></span><span class="tr-e"></span></div>
    <div class="tr-hint">${T('Left and right move it · Up: start, Down: end · {lb} and {rb}: 5 seconds · {a} plays · {y} exports · {b} goes back', { lb: btn('lb'), rb: btn('rb'), a: btn('a'), y: btn('y'), b: btn('b') })}</div>
    <div class="tr-btns"><button class="tr-b" data-a="play">${T('Play')}</button><button class="tr-b" data-a="export">${T('Export')}</button><button class="tr-b" data-a="back">${T('Back')}</button></div>`;
  const v = box.querySelector('video');
  v.addEventListener('loadedmetadata', () => { if (isFinite(v.duration) && v.duration > 0) { TR.dur = v.duration; if (!TR.end || TR.end > TR.dur) TR.end = TR.dur; trimDraw(); } });
  v.addEventListener('timeupdate', () => { if (!v.paused && v.currentTime >= TR.end) v.pause(); trimDraw(); });
  document.body.classList.add('trim-open'); tick(600, .07); trimDraw();
}
function trimRelease() { const v = $('#trimmer video'); if (v) { v.pause(); v.removeAttribute('src'); v.load(); } }  // lets go of the file, so it can be deleted
function closeTrim() { trimRelease(); TR.open = false; document.body.classList.remove('trim-open'); tick(420, .06); }
function trimDraw() {
  const box = $('#trimmer'), d = TR.dur || 1, pct = t => `${(t / d) * 100}%`, v = box.querySelector('video');
  box.querySelector('.tr-keep').style.cssText = `left:${pct(TR.start)};width:${pct(TR.end - TR.start)}`;
  box.querySelector('.tr-mark.s').style.left = pct(TR.start); box.querySelector('.tr-mark.e').style.left = pct(TR.end);
  box.querySelector('.tr-mark.s').classList.toggle('on', TR.which === 'start'); box.querySelector('.tr-mark.e').classList.toggle('on', TR.which === 'end');
  box.querySelector('.tr-now').style.left = pct(v?.currentTime || 0);
  const f = t => `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, '0')}`;
  box.querySelector('.tr-s').textContent = T('Start {time}', { time: f(TR.start) }); box.querySelector('.tr-e').textContent = T('End {time}', { time: f(TR.end) });
  box.querySelector('.tr-len').textContent = T('{time} kept', { time: f(TR.end - TR.start) });
  box.querySelector('.tr-s').classList.toggle('on', TR.which === 'start'); box.querySelector('.tr-e').classList.toggle('on', TR.which === 'end');
}
function trimMove(sec) {
  const now = performance.now(), fast = now - TR.held < 250; TR.held = now;  // repeats while held go faster
  const by = sec * (fast ? 3 : 1), v = $('#trimmer video');
  if (TR.which === 'start') TR.start = clamp(+(TR.start + by).toFixed(2), 0, Math.max(0, TR.end - .5));
  else TR.end = clamp(+(TR.end + by).toFixed(2), Math.min(TR.dur, TR.start + .5), TR.dur);
  if (v) { v.pause(); v.currentTime = TR.which === 'start' ? TR.start : Math.max(0, TR.end - .05); }  // shows the frame there
  tick(700, .03); trimDraw();
}
function trimWhich(w) { if (TR.which !== w) { TR.which = w; tick(760, .04); trimDraw(); } }
function trimPlay() { const v = $('#trimmer video'); if (!v) return; if (!v.paused) return v.pause(); if (v.currentTime < TR.start || v.currentTime >= TR.end - .05) v.currentTime = TR.start; v.play().catch(() => {}); }
function trimExport() { $('#trimmer video')?.pause(); exportMenu(TR.c, { start: TR.start, end: TR.end }); }
$('#trimmer').addEventListener('click', e => {
  const b = e.target.closest('.tr-b'); if (b) return ({ play: trimPlay, export: trimExport, back: closeTrim })[b.dataset.a]();
  const bar = e.target.closest('.tr-bar'); if (!bar) return;
  const r = bar.getBoundingClientRect(), t = clamp((e.clientX - r.left) / r.width, 0, 1) * TR.dur;  // a click moves the nearer end there
  if (Math.abs(t - TR.start) < Math.abs(t - TR.end)) { TR.which = 'start'; TR.start = Math.min(t, TR.end - .5); } else { TR.which = 'end'; TR.end = Math.max(t, TR.start + .5); }
  $('#trimmer video').currentTime = TR.which === 'start' ? TR.start : TR.end; trimDraw();
});
function albumDelete(c = albumItems()[AL.i], after) {
  if (!c) return;
  const what = c.kind === 'video' ? 'video' : 'screenshot';
  sysMenu(what === 'video' ? T('Delete this video?') : T('Delete this screenshot?'), [{ label: T('Cancel'), ic: icon('back'), run: () => {} }, { label: T('Move to Recycle Bin'), ic: icon('close'), warn: true, run: async () => {
    const shown = V.open && c.kind === 'video' && V.items[V.i]?.capture === c.id ? V.items[V.i] : null;
    if (shown) stopVideo();  // a video still playing (or loading) keeps the file open
    trimRelease();
    try { await api('/api/album/delete', { id: c.id }); } catch (e) { if (shown && V.open && V.items[V.i] === shown) showMedia(V.i); return toast(/404/.test(e.message) ? T('This needs the latest frontend update.') : e.message); }
    AL.all = AL.all.filter(x => x.id !== c.id);
    AL.i = clamp(AL.i, 0, Math.max(0, albumItems().length - 1));
    if (AL.open) renderAlbum();
    after?.();
    toast(T('Moved to the Recycle Bin'));
  } }]);
}
// The viewer showing your own captures: ⋯ (or Y) deletes the one on screen, and moves on to the next
function viewerMore() {
  const m = V.items[V.i];
  if (!m?.capture) return;
  const c = AL.all.find(x => x.id === m.capture);
  if (!c) return;
  captureMenu(c, null, () => {
    V.items = V.items.filter(x => x.capture !== c.id);
    if (!V.items.length) return closeViewer();
    openViewer(Math.min(V.i, V.items.length - 1), V.items);
  });
}
// Cards sit in sections (one per game), so up/down goes to the nearest card above or below by position. Rows are told
// apart by half a card's height: the selected card is lifted a little, which isn't a row of its own.
function albumMove(dx, dy) {
  const cards = [...document.querySelectorAll('#albumpage .al-card')];
  const cur = cards.find(e => +e.dataset.i === AL.i);
  if (!cur) return;
  let n = AL.i;
  if (dx) n = clamp(AL.i + dx, 0, cards.length - 1);
  else {
    const r = cur.getBoundingClientRect(), cx = r.left + r.width / 2, half = r.height / 2;
    const rows = cards.map(e => e.getBoundingClientRect()).map((b, j) => ({ j, top: b.top, cx: b.left + b.width / 2 }))
      .filter(b => dy > 0 ? b.top > r.top + half : b.top < r.top - half);
    if (rows.length) {
      const rowTop = dy > 0 ? Math.min(...rows.map(b => b.top)) : Math.max(...rows.map(b => b.top));
      n = rows.filter(b => Math.abs(b.top - rowTop) < half).sort((a, b) => Math.abs(a.cx - cx) - Math.abs(b.cx - cx))[0].j;
    }
  }
  if (n !== AL.i) { AL.i = n; tick(700, .04); albumFocus(); }
}
function albumOpen() {
  const items = albumItems();
  if (!items[AL.i]) return;
  openViewer(AL.i, items.map(c => ({ kind: c.kind === 'video' ? 'video' : 'image', badge: c.kind === 'video' ? T('Gameplay') : T('Screenshot'),
    thumb: `/api/album/thumb?id=${encodeURIComponent(c.id)}`, src: `/api/album/file?id=${encodeURIComponent(c.id)}`,
    label: `${c.title} · ${fmtWhen(c.created)}`, capture: c.id })));
}
$('#albumpage').addEventListener('click', e => {
  const t = e.target.closest('.al-tab'), c = e.target.closest('.al-card');
  if (c && e.target.closest('.al-more')) return albumMore(+c.dataset.i);
  if (t) { AL.view = t.dataset.k; AL.i = 0; renderAlbum(); }
  else if (c) { AL.i = +c.dataset.i; albumFocus(); albumOpen(); }
});

// ---------- quick menu (Y / O / right-click) ----------
// A blurred overlay with the game's cover and a vertical list of big options.
const Q = { open: false, game: null, i: 0, items: [] };
function quickItems(g) {
  const svg = n => n === 'play' ? ICON_PLAY : icon(n);
  return [  // no Play: A on the cover (or the details page) starts a game, so Y then A never starts one by mistake
    ...(canPause(g) ? [{ label: T('Pause game'), ic: svg('bolt'), run: () => pauseGame(g) }] : []),
    ...(RUN.has(g.id) ? [{ label: T('Close game'), ic: svg('close'), warn: true, run: () => askClose(g) }] : []),
    ...(D.open ? [] : [{ label: T('Game details'), ic: svg('info'), run: () => openFromPage(g) }]),
    ...gameItems(g),
  ];
}
// What both game menus offer for a game, in the same words: Y (a side menu, with icons) and ⋯ on the details page (a
// small list that uses the labels). Each adds its own rows around these (Pause, Close game, Game details). Status is
// set on the game's own page only (page).
function gameItems(g, page) {
  const svg = icon;
  return [
    { label: g.favorite ? T('Remove from Favourites') : T('Add to Favourites'), ic: svg('star'), run: () => setFavorite(g, !g.favorite) },
    { label: T('Collections'), ic: svg('library'), run: () => openCollections(g) },
    ...(page ? [{ label: T('Status'), ic: svg('target'), run: () => openStatusMenu(g) }] : []),
    ...(g.copies?.length > 1 ? [{ label: T('Play from'), ic: svg('pad'), run: () => setTimeout(() => playFromMenu(g), 0) }] : []),
    { label: T('Artwork'), ic: svg('image'), run: () => openArtMenu(g) },
    { label: T('Rename'), ic: svg('keyboard'), run: () => renameGame(g) },
    ...(g.renamed ? [{ label: T('Restore original name'), ic: svg('reset'), run: () => setGameName(g, '') }] : []),
    ...(g.source !== 'Emulators' || g.appPath ? [{ label: T('App location'), ic: svg('folder'), run: () => openLocationMenu(g) }] : []),
    ...(API ? [...(IS_MAC ? [] : [{ label: g.display ? T('Display mode: {w} × {h}, {hz} Hz', { w: g.display.w, h: g.display.h, hz: g.display.hz }) : T('Display mode: desktop'), ic: svg('sliders'), run: () => gameDisplay(g) },
      { label: QUICK.has(g.id) ? T('Quick Resume: On') : T('Quick Resume: Off'), ic: svg('bolt'), run: () => setQuick(g, !QUICK.has(g.id)) }]),
      { label: g.launchSet ? T('Launch options: {n} set', { n: g.launchSet }) : T('Launch options'), ic: svg('sliders'), run: () => openLaunchOpts(g) }] : []),
    ...(API && g.sbs && !IS_MAC ? [{ label: T('Play side by side'), sub: T('Experimental'), ic: svg('wide'), run: () => openSbs(g) }] : []),  // PC games, and emulated games RetroArch plays (the helper says which)
    ...(API && savesCovered(g) ? [{ label: saveLabel(g), ic: svg('folder'), run: () => openSaves(g) }] : []),  // a PC game's save folder and backups
    ...addonGameItems(g).map(it => ({ ic: svg('more'), ...it })),  // add-ons' own items (Theme music: Choose theme song)
    { label: g.hidden ? T('Unhide game') : T('Hide game'), ic: svg(g.hidden ? 'eye' : 'eyeoff'), run: () => setHidden(g, !g.hidden) },
  ];
}
function openArtMenu(g) {
  const svg = icon;
  sysMenu(T('Artwork'), [
    { label: T('Change cover'), ic: svg('image'), run: () => openGame(g, 'cover') },
    { label: T('Change logo'), ic: svg('image'), run: () => openGame(g, 'logo') },
    { label: T('Change background'), ic: svg('wide'), run: () => openGame(g, 'hero') },
    ...(g.custom ? [{ label: T('Reset cover'), ic: svg('reset'), run: () => resetArt(g, 'cover') }] : []),
    ...(g.customLogo ? [{ label: T('Reset logo'), ic: svg('reset'), run: () => resetArt(g, 'logo') }] : []),
    ...(g.customHero ? [{ label: T('Reset background'), ic: svg('reset'), run: () => resetArt(g, 'hero') }] : []),
    { label: S.artBg ? T('Full-screen game art: On') : T('Full-screen game art: Off'), ic: svg('wide'), run: toggleArtBg },
  ]);
}
function openLocationMenu(g) {
  sysMenu(T('App location'), [  // emulated games start in their console's emulator (Settings › Systems); an old override can still go
    ...(g.source === 'Emulators' ? [] : [{ label: T('Change app location'), ic: icon('folder'), run: () => changeAppLocation(g) }]),
    ...(g.appPath ? [{ label: T('Restore default location'), ic: icon('reset'), run: () => changeAppLocation(g, true) }] : []),
  ]);
}
// Home background: the selected game's art full screen, or the soft blue backdrop (also in Settings › Artwork & info).
async function toggleArtBg() {
  try { const r = await api('/api/options', { artBackground: !S.artBg }); S.artBg = r.options.artBackground; }
  catch (e) { return toast(e.message); }
  applyBackgroundMode(); toast(S.artBg ? T('Full-screen game art on') : T('Full-screen game art off'));
}
function openQuick(g) {
  if (!g) return;
  const items = quickItems(g);
  Object.assign(Q, { open: true, game: g, i: Math.max(0, items.findIndex(it => !it.warn)), items });  // never on Close game: Y then A would lose what isn't saved
  const cover = $('#quick .q-cover');
  cover.style.setProperty('--c', colorOf(g));
  cover.style.backgroundImage = g.cover ? `url("${g.coverAnim || g.cover}")` : 'none';
  cover.innerHTML = g.cover ? '' : `<div class="ph">${esc(g.title)}</div>`;
  $('#quick .q-meta').textContent = [g.system || g.group, g.installed === false ? T('Not installed') : '', g.minutes ? T('{time} played', { time: fmtTime(g.minutes) }) : ''].filter(Boolean).join(' · ');
  $('#quick .q-title').textContent = g.title;
  $('#quick .q-list').innerHTML = Q.items.map((it, j) => `<div class="q-item${it.warn ? ' warn' : ''}" data-i="${j}" style="animation-delay:${60 + j * 35}ms">${it.ic}<span>${qLabel(it)}</span></div>`).join('');
  $('#quick').classList.add('sys');  // every menu here is the same side panel
  $('#quick').classList.remove('pill');
  $('#quick .sys-info').innerHTML = ''; $('#quick .sys-time').innerHTML = '';
  quickFocus();
  document.body.classList.add('quick-open');
  tick(600, .07);
}
const qLabel = it => esc(it.label) + (it.sub ? `<small>${esc(it.sub)}</small>` : '');  // a row's label, and its small line under it if it has one
function closeQuick() { Q.open = false; document.body.classList.remove('quick-open'); tick(420, .06); }
function quickFocus() {
  document.querySelectorAll('#quick .q-item').forEach((e, j) => e.classList.toggle('sel', j === Q.i));
  $('#quick .q-item.sel')?.scrollIntoView({ block: 'nearest' });
  quickFade();
}
// The list fades out at an edge where rows carry on past it (not the row of choices beside the profile picture)
function quickFade() {
  const l = $('#quick .q-list'), on = l && !$('#quick').classList.contains('pill');
  if (!l) return;
  l.classList.toggle('more-up', on && l.scrollTop > 2); l.classList.toggle('more-down', on && l.scrollTop + l.clientHeight < l.scrollHeight - 2);
}
document.addEventListener('scroll', e => { if (e.target?.classList?.contains('q-list')) quickFade(); }, true);
function quickMove(dy) { const n = clamp(Q.i + dy, 0, Q.items.length - 1); if (n !== Q.i) { Q.i = n; tick(640, .04); quickFocus(); } }
function quickActivate() { const it = Q.items[Q.i]; tick(880, .08); if (it?.stay) return it.run(); closeQuick(); it?.run(); }  // stay: the menu stays open
// The game's menu again with fresh labels (Close game asking for a second press), in place
function quickRelabel() {
  if (!Q.open || !Q.game?.id) return;
  Q.items = quickItems(Q.game);
  document.querySelectorAll('#quick .q-item span').forEach((s, j) => { if (Q.items[j]) s.innerHTML = qLabel(Q.items[j]); });
}
$('#quick').addEventListener('click', e => {
  const it = e.target.closest('.q-item');
  if (it) { Q.i = +it.dataset.i; return quickActivate(); }
  if (!e.target.closest('.q-inner')) closeQuick();
});

// ---------- Downloads and Friends pages ----------
const HUB = { open: false, kind: '', i: 0, items: [], error: '', timer: 0, loading: false, yr: null };  // yr: Play Stats' Your year view
const gb = n => fixed(n / 1073741824, n > 10737418240 ? 0 : 1) + ' GB';
function statsItems() {
  const top = LIB.filter(g => !g.hidden && g.minutes).sort((a, b) => b.minutes - a.minutes).slice(0, 40), most = top[0]?.minutes || 1;  // (share: its play time beside the most played game's, for its bar)
  return top.map(g => ({ id: g.id, title: g.title, cover: g.cover, done: 0, total: 0, share: g.minutes / most, status: `${fmtTime(g.minutes)} · ${platformOf(g)}${g.lastPlayed ? ' · ' + fmtDate(g.lastPlayed) : ''}` }));
}
async function openHub(kind) {
  clearTimeout(HUB.timer);  // a Friends or Downloads refresh still pending would otherwise run as 'stats'
  if (kind === 'stats') {
    Object.assign(HUB, { open: true, kind, i: 0, items: statsItems(), error: '', loading: false, yr: null });
    document.body.classList.add('hub-open'); tick(600, .07);
    return renderHub();
  }
  if (!API) return toast(T('Start the frontend with Start Frontend.bat first'));
  Object.assign(HUB, { open: true, kind, i: 0, items: [], error: '', loading: true, yr: null });
  document.body.classList.add('hub-open'); tick(600, .07); renderHub(); refreshHub();
}
function closeHub() { HUB.open = false; HUB.yr = null; clearTimeout(HUB.timer); document.body.classList.remove('hub-open'); tick(420, .06); }
async function refreshHub() {
  const kind = HUB.kind;
  let r, error = '';
  try { r = await api('/api/' + kind); } catch (e) { error = /404/.test(e.message) ? T('This needs the latest frontend update.') : e.message; }
  if (!HUB.open || kind !== HUB.kind) return;  // closed, or another hub opened meanwhile: this answer (and its next refresh) is over
  if (r) { HUB.items = r.items; HUB.error = r.error || ''; HUB.sleep = !!r.sleepAfter; } else HUB.error = error;
  HUB.loading = false;
  HUB.i = clamp(HUB.i, 0, Math.max(0, HUB.items.length - 1));
  renderHub();
  clearTimeout(HUB.timer);
  HUB.timer = setTimeout(refreshHub, kind === 'downloads' ? 3000 : 60000);
}
function hubRow(it, i) {
  if (HUB.kind === 'friends') return `<div class="hub-row${it.online ? '' : ' off'}" data-i="${i}"><img class="hub-face" src="${esc(it.avatar)}" alt="">
    <div class="hub-text"><div class="hub-name">${esc(it.name)}</div><div class="hub-sub${it.game ? ' playing' : ''}"><span class="hub-dot"></span>${esc(it.status)}</div></div></div>`;
  const pct = it.total ? Math.round(it.done / it.total * 100) : it.pct != null ? Math.round(it.pct) : 0, bar = it.total || it.pct != null;
  return `<div class="hub-row" data-i="${i}"><div class="hub-art">${it.cover ? `<img src="${esc(it.cover)}" alt="">` : icon('download')}</div>
    <div class="hub-text"><div class="hub-name">${esc(it.title)}</div><div class="hub-sub">${esc(Tv(it.status))}${it.total ? ' · ' + T('{done} of {total}', { done: gb(it.done), total: gb(it.total) }) : it.pct != null ? ' · ' + T('{n}%', { n: pct }) : ''}</div>
    ${bar ? `<div class="hub-bar"><i style="width:${pct}%"></i></div>` : it.share ? `<div class="hub-bar share"><i style="width:${Math.max(2, Math.round(it.share * 100))}%"></i></div>` : ''}</div></div>`;
}
function renderHub() {
  const friends = HUB.kind === 'friends', stats = HUB.kind === 'stats', on = HUB.items.filter(f => f.online).length;
  const played = LIB.filter(g => !g.hidden && g.minutes), total = played.reduce((n, g) => n + g.minutes, 0);
  $('#hubpage h1').textContent = friends ? T('Friends') : stats ? T('Play Stats') : T('Downloads');
  $('#hubpage .np-sub').textContent = stats ? T('{hours} hours across {n} games', { hours: Math.round(total / 60).toLocaleString(LOC('en-US')), n: played.length })
    : friends ? (HUB.items.length ? T('{n} online of {total}', { n: on, total: HUB.items.length }) : T('Your Steam friends')) : HUB.items.length ? HUB.items.some(d => d.own) ? T('Press {button} to stop or change a download', { button: btn('a') }) : T('Press {button} to pause, resume or reorder them in Steam', { button: btn('a') }) : T('Steam downloads and games being unpacked');
  if (stats && HUB.yr) $('#hubpage .np-sub').innerHTML = yearHead(HUB.yr);
  if (HUB.kind === 'downloads') $('#hubpage .np-sub').innerHTML = esc($('#hubpage .np-sub').textContent) + `<span class="hub-sleep${HUB.sleep ? ' on' : ''}">${icon('moon')}${esc(HUB.sleep ? T('Sleeps when everything is done') : T('Sleep when done'))} ${btn('y', 0, 1, 1)}</span>`;
  $('#hubpage .hub-grid').innerHTML = stats && HUB.yr ? yearHTML(HUB.yr) : HUB.items.map(hubRow).join('')
    || `<div class="d-empty">${esc(HUB.loading ? T('Loading…') : HUB.error || (friends ? T('No friends to show.') : stats ? T('Play a game and it will show up here.') : T('Nothing is downloading.')))}</div>`;
  hubFocus();
}
// Play Stats › Your year: Y opens it; LB/RB (or left and right) step through the years with play; B goes back to the list.
// The helper does the counting (/api/stats/year, on the profile's time zone) and sends the numbers.
async function openYear(y) {
  if (!API) return toast(T('Start the frontend with Start Frontend.bat first'));
  const Y = HUB.yr = { y: y || 0, years: HUB.yr?.years || [], data: null, loading: true, error: '' };
  renderHub();
  try { Y.data = await api('/api/stats/year' + (y ? '?y=' + y : '')); Y.y = Y.data.year; Y.years = Y.data.years; }
  catch (e) { Y.error = /404/.test(e.message) ? T('This needs the latest frontend update.') : e.message; }
  Y.loading = false;
  if (HUB.yr === Y) renderHub();
}
function yearStep(d) {
  const Y = HUB.yr, n = Y?.years[Y.years.indexOf(Y.y) + d];
  if (n && !Y.loading) { tick(700, .03); openYear(n); }
}
const hubBack = () => { if (!HUB.yr) return closeHub(); HUB.yr = null; tick(420, .06); renderHub(); };
// "Your year  LB 2026 RB": the year being shown, with the buttons that step to the years either side
function yearHead(Y) {
  const i = Y.years.indexOf(Y.y), arrow = (k, on, n) => `<span class="yr-arrow${on ? '' : ' off'}" data-d="${n}">${btnName(k)}</span>`;
  return esc(T('Your year')) + (Y.y ? `<span class="yr-head">${arrow('lb', i > 0, -1)}<b>${Y.y}</b>${arrow('rb', i >= 0 && i < Y.years.length - 1, 1)}</span>` : '');
}
function yearHTML(Y) {
  const d = Y.data;
  if (!d) return `<div class="yr"><div class="d-empty">${esc(Y.loading ? T('Loading…') : Y.error)}</div></div>`;
  const note = `<div class="d-empty">${esc(T('Only play time recorded by this app is counted. Steam’s own total play time has no dates, so it is not in here.'))}</div>`;
  if (!d.total) return `<div class="yr"><div class="d-empty">${esc(T('Nothing played in {year} yet', { year: d.year }))}</div>${note}</div>`;
  const dur = s => fmtTime(Math.max(1, Math.round(s / 60))), pct = f => T('{n}%', { n: Math.round(f * 100) }), best = a => a.indexOf(Math.max(...a));
  const day = n => new Date(2024, 0, 1 + n).toLocaleDateString(LOC('en-US'), { weekday: 'long' }), mon = n => new Date(2024, n, 1).toLocaleDateString(LOC('en-US'), { month: 'short' });
  const part = [T('Morning'), T('Afternoon'), T('Evening'), T('Night')], name = g => g.title || T('A game no longer in your library');
  const card = (v, l, sub) => `<div class="yr-card"><b>${esc(v)}</b><span>${esc(l)}</span><small>${esc(sub || '')}</small></div>`;
  const fact = (l, v) => v ? `<div class="yr-fact"><small>${esc(l)}</small><span>${esc(v)}</span></div>` : '';
  const top = Math.max(...d.months), hot = best(d.months), ST = { Emulators: T('Emulators') };
  return `<div class="yr">
    <div class="yr-cards">${card(dur(d.total), T('Time played'))}${card(fixed(d.games), T('Games played'))}${card(fixed(d.days), T('Days played'))}
      ${card(dur(d.longest?.seconds || 0), T('Longest session'), d.longest && name(d.longest))}${card(Tn(d.streak, '{n} day', '{n} days'), T('Longest streak'))}</div>
    <div class="yr-cols"><div class="yr-box"><h3>${esc(T('Most played'))}</h3>${d.top.map(g => `<div class="yr-game"><div class="hub-art">${g.cover ? `<img src="${esc(g.cover)}" alt="">` : icon('pad')}</div>
        <div class="hub-text"><div class="hub-name">${esc(name(g))}</div><div class="hub-sub">${esc(dur(g.seconds))} · ${esc(pct(g.share))}</div><div class="hub-bar"><i style="width:${Math.round(g.share * 100)}%"></i></div></div></div>`).join('')}</div>
      <div class="yr-side"><div class="yr-box"><h3>${esc(T('Time per month'))}</h3><div class="yr-months">${d.months.map((m, k) => `<div class="yr-m${k === hot ? ' hot' : ''}"><div class="yr-bar"><i style="height:${top ? Math.round(m / top * 100) : 0}%"></i></div><span>${esc(mon(k))}</span></div>`).join('')}</div></div>
        <div class="yr-box"><div class="yr-facts">${fact(T('Most played day'), day(best(d.weekdays)))}${fact(T('Most played time of day'), part[best(d.parts)])}${fact(T('First game of the year'), d.first && name(d.first))}${fact(T('Newest addition played'), d.newest && name(d.newest))}</div>
          ${d.sources.length ? `<h3>${esc(T('Where you played'))}</h3><div class="yr-split">${d.sources.map(r => `<i style="flex:${r.seconds}"></i>`).join('')}</div>
            <div class="yr-key">${d.sources.slice(0, 4).map(r => `<span>${esc(ST[r.name] || r.name)} ${esc(pct(r.share))}</span>`).join('')}</div>` : ''}</div></div></div>
    ${note}</div>`;
}
// Sleep when done: the PC stays awake while anything downloads or installs, then sleeps (the helper watches; never over a game)
async function sleepWhenDone() {
  try { const r = await api('/api/downloads/sleep', { on: !HUB.sleep }); HUB.items = r.items; HUB.sleep = !!r.sleepAfter; } catch (e) { return toast(e.message); }
  tick(760, .05); renderHub(); safely(hintsDraw);
  toast(HUB.sleep ? (HUB.items.length ? T('The PC goes to sleep once everything here is done') : T('Nothing is downloading, so the PC goes to sleep in a few minutes')) : T('The PC won’t go to sleep by itself'), 3500);
}
const hubConnects = () => HUB.kind === 'friends' && !HUB.items.length && !HUB.loading;  // no friends to show: A goes to Steam's account page
function hubFocus() {
  document.querySelectorAll('#hubpage .hub-row').forEach(e => e.classList.toggle('sel', +e.dataset.i === HUB.i));
  $('#hubpage .hub-row.sel')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}
function hubMove(dx, dy) {
  if (HUB.yr) return dx ? yearStep(dx) : $('#hubpage .hub-grid').scrollBy({ top: dy * innerHeight * .2, behavior: 'smooth' });  // (the year view has no rows)
  const rows = [...document.querySelectorAll('#hubpage .hub-row')], cols = rows.filter(e => e.offsetTop === rows[0]?.offsetTop).length || 1;  // 1-3 by screen shape
  const n = clamp(HUB.i + dx + dy * cols, 0, Math.max(0, HUB.items.length - 1));
  if (n !== HUB.i) { HUB.i = n; tick(700, .03); hubFocus(); }
}
function openFriendMenu(f) {
  sysMenu(f.name, [{ label: T('Send message'), ic: icon('news'), run: () => messageFriend(f) }]);
  $('#quick .sys-info').innerHTML = infoRow(T('Status'), f.status);
}
async function messageFriend(f) {
  if (f.platform === 'Epic') return toast(T('Message {name} in the Epic Games Launcher', { name: f.name }), 3500);  // Epic has no chat other apps can open
  try { await api('/api/friends/message', { id: f.id, name: f.name }); toast(T('Opening Steam chat with {name}', { name: f.name }), 3000); }
  catch (e) { toast(/404/.test(e.message) ? T('This needs the latest frontend update.') : e.message); }
}
function hubOpen() {
  if (HUB.yr) return;
  if (hubConnects()) return connectSteam();
  if (HUB.kind === 'friends') { const f = HUB.items[HUB.i]; return f && openFriendMenu(f); }
  if (HUB.kind === 'downloads' && HUB.items[HUB.i]?.own) return ownDownloadMenu(HUB.items[HUB.i].id, HUB.items[HUB.i].title, HUB.items[HUB.i].status === 'Stopped' || undefined);
  // Steam has no way for another app to pause or reorder one download: its own Downloads page does that
  if (HUB.kind === 'downloads') return HUB.items.length && api('/api/steam/downloads', {}).then(() => toast(T('Opened Steam’s Downloads'), 3000), e => toast(e.message));
  const g = HUB.kind !== 'friends' && LIB.find(x => x.id === HUB.items[HUB.i]?.id);
  if (!g) return;
  closeHub(); openDetails(g);
}
$('#hubpage').addEventListener('click', e => { const a = e.target.closest('.yr-arrow'); if (a) return yearStep(+a.dataset.d); const r = e.target.closest('.hub-row'); if (r) { HUB.i = +r.dataset.i; hubFocus(); hubOpen(); } else if (e.target.closest('.d-empty') && hubConnects()) connectSteam(); });

// Quick Access can open over a full page (News, Library, Search, Album...). What it opens takes that page's place: left
// underneath, the page would be drawn over it or take its input.
function closePages() {
  if (SR.open) closeSearch();
  if (R.open) closeReader();
  if (AP.open) closeAchievements();
  if (NP.open) closeNewsPage();
  if (LP.open) closeLibraryPage();
  if (AL.open) closeAlbum();
}
// ---------- Quick Access (quickaccess.js, shared with the in-game menu): what it does in the app ----------
Object.assign(QA_HOST, {
  helper: API, quit: quitFrontend, message: messageFriend,
  me: () => ({ html: avatarHTML(), name: PROFILE.name || T('Player') }),  // the profile, on Quick Access's bottom bar
  profiles: () => { closeSys(); openProfiles(); },  // A on it: the profiles card, to change to another
  games: () => { const now = LIB.find(g => RUN.has(g.id)); return now ? [{ ic: 'pad', label: now.title, sub: T('Running · A resumes'), run: () => { closeSys(); resumeGame(now); } }] : []; },
  // the app's own sounds: their level, and A turns them off and on (changing the level while they're off switches them on)
  ui: { on: () => S.sound, level: () => S.uiVolume ?? 60, toggle: () => { S.sound = !S.sound; save(); }, set: v => { S.uiVolume = v; S.sound = true; save(); } },
  page: id => { if (id === 'tester') return openPadTester(); closePages(); if (id === 'pad') openPanel('pad'); else openPanel(); },
  ask: (n, join) => {
    closeSys();  // the keyboard takes the controller: Quick Access would hold on to it
    openSearch(null, join, { id: 'wifipw', label: T('Password for {name}', { name: n.ssid }), max: 63, secret: true });
  },
  opened: () => {
    api('/api/padraw').then(r => { SP.battery = r.battery; if (SP.open) renderSys(); }).catch(() => {});
    api('/api/downloads').then(r => { SP.active = r?.items?.length || 0; }).catch(() => {});
  },
});

// ---------- libraries & accounts panel ----------
// A focus list driven by the same arrows / A / B as the home screen.
const P = { open: false, view: 'main', focus: 0, items: [], data: null, confirm: null, working: false, setup: false };
// Settings is a full page: categories down the left, that category's options on the right.
// The same panel also shows the artwork picker as a dialog when opened for a game (P.game set).
// In the order people reach for them: how the app behaves first, then who is playing, where the games come from, how
// they are played and shown, and the rarely opened ones last.
const SETTINGS = [
  { id: 'general', label: T('General'), icon: 'sliders', about: T('How the app starts, looks, sounds and behaves') },
  { id: 'profile', label: T('Profile'), icon: 'user', about: T('Your name, picture, PIN and saves') },
  { id: 'accounts', label: T('Accounts'), icon: 'link', about: T('The stores and services you are signed in to') },
  { id: 'libraries', label: T('Libraries'), icon: 'library', about: T('The folders and launchers your games come from') },
  { id: 'systems', label: T('Systems'), icon: 'pad', about: T('Emulators, and the systems they play') },
  { id: 'pad', label: T('Controllers'), icon: 'controllers', about: T('Buttons, vibration and the controllers that are connected') },
  { id: 'artwork', label: T('Artwork & info'), icon: 'image', about: T('Covers, backgrounds, scores and game details') },
  { id: 'hidden', label: T('Hidden games'), icon: 'eyeoff', about: T('Games you have hidden from the library') },
  { id: 'addons', label: T('Add-ons'), icon: 'star', about: T('Extras that add to the app') },
  { id: 'about', label: T('About'), icon: 'info', about: T('Version, updates, your data and licences') },
];
const GAME_SERVICES = [
  { id: 'ea', name: 'EA app', logo: 'ea' },
  { id: 'ubisoft', name: 'Ubisoft Connect', logo: 'ubisoft' },
  { id: 'gog', name: 'GOG', logo: 'gogdotcom' },
  { id: 'rockstar', name: 'Rockstar Games', logo: 'rockstargames' },
  { id: 'battlenet', name: 'Battle.net', logo: 'battledotnet' },
  { id: 'amazon', name: 'Amazon Games', ic: icon('library') }, { id: 'xbox', name: 'Xbox', logo: 'xbox' },
];
const SUB_VIEW = { steam: 'accounts', epic: 'accounts', sgdb: 'accounts', ra: 'accounts', itad: 'accounts', gog: 'accounts', spotify: 'accounts', avatar: 'profile', timezone: 'profile', scores: 'artwork', windows: 'about', system: 'systems', 'add-system': 'systems', downloads: 'systems', shortcuts: 'libraries', service: 'accounts', homeapp: 'general', wake: 'general', 'addon-store': 'addons', languages: 'general' };  // pages opened from a category
const pageMode = () => !P.game && !P.setup;
// Sub-pages (connect Steam, pick an icon...) go back to whatever opened them: a Settings category or a setup step.
const subReturn = () => P.returnTo || SUB_VIEW[P.view] || 'accounts';
const catOf = v => SUB_VIEW[v] && SETTINGS.some(c => c.id === P.returnTo) ? P.returnTo : SUB_VIEW[v] || v;  // SteamGridDB from Artwork & info is under Artwork & info
// Settings > About: this version, and the newer one from the GitHub project's releases when there is one
// While an update is checked for, downloads or installs, About keeps asking how far it is, so its bar moves (whether
// it was started here or found by itself in the background)
let aboutWatching = false;
async function watchUpdate() {
  if (aboutWatching) return;
  aboutWatching = true;
  try {
    while (P.open && P.view === 'about') {
      await new Promise(r => setTimeout(r, 500));
      let u;
      try { u = await api('/api/update'); } catch { break; }
      if (P.data) P.data.update = u;
      if (P.open && P.view === 'about') renderPanel();
      if (!['checking', 'downloading', 'installing'].includes(u.state)) break;
    }
  } finally { aboutWatching = false; }
}
// Settings > About > Windows and drivers: what Windows reports, and its updates and drivers, installed from here
function openWindows() {
  P.win = null; P.winPick = null; setView('windows');
  api('/api/windows').then(r => { P.win = r; }).catch(e => { P.win = { error: e.message }; }).finally(() => { if (P.open && P.view === 'windows') renderPanel(); });
}
// Connecting an account by QR code (Steam, Epic): the phone scans it and approves; the page asks every few seconds until then
const QR_SIGNIN = {
  steam: { api: '/api/accounts/steam/qr', ok: 'Steam connected', title: 'Sign in with the Steam app',
    say: () => T('On your phone, open the Steam app, tap the shield, then Scan a QR code'), scanned: () => T('Scanned. Approve it in the Steam app') },
  epic: { api: '/api/accounts/epic/qr', ok: 'Epic connected', title: 'Sign in with your phone',
    say: q => T('Scan with your phone’s camera, sign in to Epic and confirm.') + (q.code ? '<br>' + T('Or go to epicgames.com/activate and type {code}', { code: `<b class="sqr-pin">${esc(q.code)}</b>` }) : '') },
};
function qrRows(view) {
  if (!API) return [];
  P.qr ||= {};
  if (!P.qr[view]) { P.qr[view] = { svg: '' }; qrStep(view, 'start'); }
  const q = P.qr[view], c = QR_SIGNIN[view];
  return [
    { kind: 'html', html: `<div class="sqr">${q.svg ? `<div class="sqr-code">${q.svg}</div>` : `<div class="sqr-code wait"></div>`}<div class="sqr-say"><b>${T(c.title)}</b>`
      + `<span>${q.error ? esc(q.error) : q.scanned && c.scanned ? c.scanned() : c.say(q)}</span></div></div>` },
  ];
}
async function qrStep(view, action) {
  if (P.view !== view || !P.open) { if (P.qr) P.qr[view] = null; return; }
  const c = QR_SIGNIN[view];
  let r;
  try { r = await api(c.api, { action }); } catch (e) { if (P.qr?.[view]) { P.qr[view].error = e.message; renderPanel(); } setTimeout(() => qrStep(view, 'start'), 8000); return; }
  const q = P.qr?.[view];
  if (!q || P.view !== view) return;
  if (r.done) {  // (a store whose app wasn't on this computer: it's being installed too, so its games can download)
    P.qr[view] = null;
    if (r.launcher) watchQueue();
    return work(Promise.resolve(null), r.launcher ? `${T(c.ok)}. ${T('Installing {name} too, so your games can download.', { name: r.launcher })}` : T(c.ok), subReturn());
  }
  Object.assign(q, { error: '', scanned: !!r.scanned }, r.svg ? { svg: r.svg, code: r.code || '' } : {});
  renderPanel();
  setTimeout(() => qrStep(view, 'poll'), 5000);
}
function windowsRows(w) {
  if (!w) return [{ kind: 'note', label: T('Loading…') }];
  if (w.error) return [{ kind: 'note', label: w.error }];
  const day = s => new Date(s + 'T12:00:00').toLocaleDateString(LOC('en-US'), { year: 'numeric', month: 'short', day: 'numeric' }), os = w.windows || {};
  const open = (what, done) => () => api('/api/windows/open', { what }).then(() => toast(done, 3000)).catch(e => toast(e.message, 4000));
  return [
    { kind: 'head', label: T('Windows') },
    { kind: 'info', label: os.name || T('Windows'), sub: [os.version && T('Version {version}', { version: os.version }), os.build && T('Build {build}', { build: os.build })].filter(Boolean).join(' · ') || T('Not available') },
    { kind: 'info', label: T('Restart'), sub: w.restart ? T('Windows is waiting for a restart to finish installing updates') : T('No restart is waiting') },
    { kind: 'head', label: T('Graphics') },
    ...(w.gpus?.length ? w.gpus.map(g => ({ kind: 'info', label: g.name, sub: [g.version && T('Driver {version}', { version: g.version }), g.date && T('from {date}', { date: day(g.date) })].filter(Boolean).join(' · ') || T('Driver details not available') }))
      : [{ kind: 'info', label: T('Graphics adapter'), sub: T('Not available') }]),
    ...winUpdateRows(w),
    { kind: 'head', label: T('More') },
    { kind: 'row', ic: icon('link'), label: T('Open Windows Update'), sub: T('Windows’ own updates page, in Settings'), act: open('update', T('Opened Windows Update')) },
    ...(w.driverApp ? [{ kind: 'row', ic: icon('link'), label: T('Open {app}', { app: w.driverApp }), sub: T('For the newest graphics drivers'), act: open('driver', T('Opened {app}', { app: w.driverApp })) }] : []),
  ];
}
function askRestart() {
  sysMenu(T('Updates are ready'), [
    { ic: icon('reset'), label: T('Restart now'), run: () => powerAction('restart', T('Restarting in a few seconds')) },
    { ic: icon('close'), label: T('Later'), run: () => toast(T('Restart from Quick Access when you’re ready'), 4000) }],
    T('Restart the PC to finish installing'));
}
// Windows updates and drivers, found and installed from here (through Windows Update; installing asks Windows' permission)
function winUpdateRows(w) {
  const u = w.updates || {}, list = u.list || [];
  const busy = ['checking', 'installing'].includes(u.state);
  if (busy) setTimeout(() => { if (P.open && P.view === 'windows') api('/api/windows').then(r => { P.win = r; renderPanel(); }).catch(() => {}); }, 3000);
  if (!P.winPick) P.winPick = new Set(list.filter(x => x.recommended && !x.licence).map(x => x.id));  // the recommended ones come ticked
  const pick = list.filter(x => P.winPick.has(x.id) && !x.licence);
  const done = { installed: T('Updates installed'), restart: T('Updates installed. Restart the PC to finish'), nothing: T('Those updates need Windows Update in Settings') }[u.done];
  const status = u.state === 'checking' ? T('Looking for updates…') : u.state === 'installing' ? Tn(u.count || pick.length, 'Installing {n} update… You can carry on, it can take a while', 'Installing {n} updates… You can carry on, it can take a while')
    : u.error || done || (u.checked ? (list.length ? Tn(list.length, '{n} update found', '{n} updates found') : T('Everything is up to date')) : T('Look for Windows updates and new drivers'));
  const row = x => ({ kind: 'row', key: 'wu-' + x.id, ic: icon(x.driver ? 'monitor' : 'download'), label: x.title.replace(/\s*\(Version [^)]*\)/, '').replace(/\s*-\s*Current Channel \(Broad\)$/, ''),
    sub: x.licence ? T('Install this one in Windows Update') : [x.driver ? T('Driver') : T('Windows update'), x.recommended ? '' : T('Optional')].filter(Boolean).join(' · '),
    value: x.licence ? '' : P.winPick.has(x.id) ? '✓' : '', act: () => { if (x.licence || busy) return; P.winPick.has(x.id) ? P.winPick.delete(x.id) : P.winPick.add(x.id); tick(760, .05); renderPanel(); } });
  const run = (action, ids) => api('/api/windows/updates', { action, ...(ids ? { ids } : {}) }).then(r => { P.win = r; P.winPick = null; renderPanel(); }).catch(e => toast(e.message, 4000));
  return [
    { kind: 'head', label: T('Updates') },
    { kind: 'info', label: status, sub: u.checked && !busy ? T('Checked {time}', { time: new Date(u.checked * 1000).toLocaleTimeString(LOC('en-US'), { hour: 'numeric', minute: '2-digit' }) }) : '', ...(busy ? { bar: 'busy' } : {}) },
    ...(pick.length && !busy ? [{ kind: 'row', key: 'wu-install', primary: true, ic: icon('download'), label: Tn(pick.length, 'Install {n} update', 'Install {n} updates'),
      sub: T('Windows asks for permission first'), act: () => { toast(T('Answer Windows’ prompt…'), 5000); run('install', pick.map(x => x.id)); } }] : []),
    ...(w.restart && !busy ? [{ kind: 'row', key: 'wu-restart', ic: icon('reset'), warn: P.confirm === 'wu-restart', label: T('Restart now'),
      sub: P.confirm === 'wu-restart' ? T('Press {button} again to restart the PC', { button: btn('a') }) : T('Finishes installing updates'),
      act: () => { if (P.confirm !== 'wu-restart') { P.confirm = 'wu-restart'; return renderPanel(); } P.confirm = null; powerAction('restart', T('Restarting in a few seconds')); } }] : []),
    ...(busy ? [] : [{ kind: 'row', key: 'wu-check', ic: icon('search'), label: u.checked ? T('Check again') : T('Check for updates'), sub: T('Windows updates and drivers'), act: () => run('check') }]),
    ...list.filter(x => !x.driver).map(row),
    ...(list.some(x => x.driver) ? [{ kind: 'head', label: T('Drivers') }, ...list.filter(x => x.driver).map(row)] : []),
  ];
}
function updateRows(u) {
  if (!u) return [];
  if (['checking', 'downloading', 'installing'].includes(u.state)) setTimeout(watchUpdate);
  const ready = u.latest && u.state === 'ready';
  const mb = n => fixed(n / 1048576, n < 10485760 ? 1 : 0);
  const note = u.off || u.error || { checking: T('Checking for a new version…'),
    downloading: u.progress != null ? T('Downloading version {version}… {pct}% ({got} of {size} MB)', { version: u.latest, pct: u.progress, got: mb(u.got), size: mb(u.size) }) : T('Downloading version {version}…', { version: u.latest }),
    ready: IS_MAC ? T('Version {version} is ready. It installs by itself the next time Ultra Front End opens.', { version: u.latest }) : T('Version {version} is ready. It installs by itself when the frontend is closed or left alone for a few minutes.', { version: u.latest }), installing: T('Installing version {version}…', { version: u.latest }),
    installed: T('Version {version} is installed and takes over the next time the frontend opens', { version: u.latest }) }[u.state]
    || (u.latest ? T('Version {version} is available', { version: u.latest }) : u.state === 'current' ? T('This is the newest version') : T('Looks for new versions every few hours'));
  // a bar while it works: how far the download is, or a sliding one while it checks or installs
  const bar = u.error ? null : u.state === 'downloading' ? u.progress ?? 'busy' : ['checking', 'installing'].includes(u.state) ? 'busy' : null;
  // a dev build says so here, and only here (Dev build 5: its number from the Dev build workflow)
  return [{ kind: 'info', label: T('Version {version}', { version: u.version }) + (u.dev ? ' · ' + T('Dev build {n}', { n: u.dev }) : '') + (u.mac ? ' · ' + T('Mac test build {n}', { n: u.mac }) : ''), sub: note, ...(bar != null ? { bar } : {}) },
    // one press: it checks, downloads, and the frontend opens again on the new version (never over a game)
    ...(u.off ? [] : [{ kind: 'row', label: u.latest ? T('Update now to version {version}', { version: u.latest }) : T('Check for updates'),
      sub: u.latest ? T('The frontend closes and opens again on the new version') : T('If there’s a new version, it installs and the frontend opens again on it'),
      act: () => updateNow('install') }]),
    ...devRows(u)];
}
// Dev builds, for supporters and testers: this PC's code goes to the Discord bot's /devkey, its key comes back on the
// clipboard, and the app then updates itself to the dev builds (and back to the normal version when they leave)
function devRows(u) {
  if (!API || u.devCode == null) return [];
  const until = u.devUntil ? new Date(u.devUntil * 1000).toLocaleDateString(LOC('en-US'), { day: 'numeric', month: 'long', year: 'numeric' }) : '';
  const head = { kind: 'head', label: T('Dev builds') };
  if (u.devChannel) return [head,
    { kind: 'info', label: T('You’re on the dev builds'), sub: T('It updates to each new dev build by itself. Your key works until {date}.', { date: until }) },
    { kind: 'row', key: 'dev-leave', label: T('Leave dev builds'), warn: P.confirm === 'dev-leave',
      sub: P.confirm === 'dev-leave' ? T('Press {button} again to go back to the normal version', { button: btn('a') }) : T('Goes back to the normal version. Your games and settings stay as they are'),
      act: () => { if (P.confirm !== 'dev-leave') { P.confirm = 'dev-leave'; return renderPanel(); } P.confirm = null; devAct('leave'); } }];
  return [head,
    // (always shown, not only beside the list: it's how anyone finds out how to get them)
    { kind: 'note', label: T('Try new versions early, for Ko-fi supporters (ko-fi.com/imsammy) and testers. Copy the /devkey command below, paste it in #dev-previews on Discord, then copy the key the bot sends back.') },
    { kind: 'row', key: 'dev-code', lite: true, ic: icon('discord'), label: T('Copy /devkey command'), value: u.devCode, sub: T('Copies /devkey code:{code}, with this PC’s code', { code: u.devCode }), act: () => devAct('copy') },
    { kind: 'row', key: 'dev-key', lite: true, ic: icon('key'), label: T('Use the key I copied'), sub: u.devWhy || (until ? T('Key added. It works on this PC until {date}', { date: until }) : T('Checks the access key on the clipboard')), act: () => devAct('paste') },
    ...(u.devUntil ? [{ kind: 'row', key: 'dev-join', primary: true, label: T('Switch to dev builds'), sub: T('Downloads the newest dev build. The frontend closes and opens again on it'), act: () => devAct('join') }] : [])];
}
async function devAct(action) {
  let r;
  try { r = await api('/api/devkey', { action }); } catch (e) { return toast(e.message); }
  if (P.data) P.data.update = r;
  renderPanel();
  if (!r.ok) return toast(r.error, 6000);
  if (action === 'copy') toast(T('Copied. Paste it in #dev-previews on Discord'), 4000);
  else if (action === 'paste') toast(T('Key added'), 3000);
  else followSwitch(r, action);
}
// Joining or leaving goes all the way by itself (download, then install): About follows it to the end, past the moment
// the download is ready, and says where it's going rather than asking for Update now
async function followSwitch(u, action) {
  toast(action === 'join' ? T('Switching to dev builds…') : T('Going back to the normal version…'), 4000);
  for (let i = 0; i < 480 && ['checking', 'downloading', 'ready', 'installing'].includes(u.state); i++) {
    await new Promise(r => setTimeout(r, 500));
    try { u = await api('/api/update'); } catch { return; }  // the helper is changing over: the new one opens the frontend again
    if (P.data) P.data.update = u;
    if (P.open && P.view === 'about') renderPanel();
  }
  if (u.error) toast(u.error, 6000);
  else if (u.state === 'installed') toast(T('Version {version} takes over the next time the frontend opens', { version: u.latest }), 5000);
  else if (!u.latest) toast(action === 'join' ? T('There’s no dev build newer than this version yet') : T('You have the newest version'), 5000);
}
async function updateNow(action) {
  let u;
  try { u = await api('/api/update', { action }); } catch (e) { return toast(e.message); }
  if (action === 'install') toast(u.latest ? T('Updating to version {version}…', { version: u.latest }) : T('Checking for a new version…'), 4000);
  for (let i = 0; i < 480 && P.open && P.view === 'about' && ['checking', 'downloading', 'installing'].includes(u.state); i++) {  // show progress while About is open
    if (P.data) P.data.update = u;
    renderPanel();
    await new Promise(r => setTimeout(r, 500));  // often enough for the bar to move smoothly
    try { u = await api('/api/update'); } catch { break; }
  }
  if (P.data) P.data.update = u;
  renderPanel();
  // say how it went, so pressing it never looks like nothing happened
  toast(u.error || u.off || { current: T('You have the newest version'), ready: T('Version {version} is ready: choose Update now', { version: u.latest }),
    installed: T('Version {version} takes over the next time the frontend opens', { version: u.latest }), checking: T('Still checking…'), downloading: T('Still downloading version {version}…', { version: u.latest }) }[u.state]
    || (u.latest ? T('Version {version} is available', { version: u.latest }) : T('Couldn’t reach GitHub just now. Try again in a minute')), 5000);
}
// After an update, once: which version this is now
if (API) api('/api/update').then(u => {
  if (!u.updated) return;
  toast(T('Updated to version {version}. See what’s new in News', { version: u.updated.version }), 6000);
  api('/api/update', { action: 'seen' }).catch(() => {});
}).catch(() => {});
// (not before the setup guide's privacy step is answered: finishSetup starts them then)
const afterSetup = fn => firstSettings.then(() => PROFILE.setupDone && fn());
if (API) setTimeout(() => afterSetup(checkWishlist), 8000);
const warmStore = () => api('/api/discover').then(d => {
  if (!d.items?.length) return;
  NP.disc = d;
  const n = spotItems(d.items)[0];
  spotPreload([n?.hero, ...d.items.map(i => i.image), ...spotItems(d.items).slice(1, 8).map(i => i.hero)]);
}).catch(() => {});
if (API) setTimeout(() => afterSetup(warmStore), 2500);
if (API) api('/api/whatsnew/unseen').then(r => { if (r.unseen) { NEWS_DOT = r.count || 1; drawButtons(); } }).catch(() => {});
// An update that arrives while the frontend is open waits for it to close (never mid-game): say so once, with the way to install it now
// and left alone for three minutes with no game running, it updates by itself and opens again (a handheld is rarely closed)
let readyShown = '', lastActive = Date.now();
['pointerdown', 'pointermove', 'keydown', 'wheel'].forEach(t => addEventListener(t, () => { lastActive = Date.now(); }, { passive: true }));
if (API) setInterval(async () => {
  // never over a game, and only while the frontend is in front: left alone
  // behind another app, the user is busy with that app
  if (RUN.size || document.hidden || !document.hasFocus()) return;
  // watching a trailer, a screenshot viewer video or an Album clip is use, though nothing is pressed (the looping preview thumbnails aren't)
  if (V.youtube?.getPlayerState?.() === 1 || [...document.querySelectorAll('video:not([loop])')].some(v => !v.paused && !v.ended)) lastActive = Date.now();
  try {
    const u = await api('/api/update');
    if (u.state !== 'ready' || !u.latest) return;
    if (Date.now() - lastActive > 180000 && !Object.values(INST).some(i => i.own && i.state === 'downloading')) {  // (a game downloading here: the helper lets the update wait for it)
      toast(T('Updating to version {version}…', { version: u.latest }), 4000);
      return api('/api/update', { action: 'install' }).catch(() => {});
    }
    if (readyShown !== u.latest && !(P.open && P.view === 'about')) {
      readyShown = u.latest;
      toast(T('Version {version} is ready. Update now from Settings › About, or it installs when the frontend is left alone', { version: u.latest }), 8000);
    }
  } catch {}
}, 60000);
async function openPanel(view = P.cat || SETTINGS[0].id) {  // the category used last this session, or the first
  if (view === 'main') view = P.cat || SETTINGS[0].id;
  P.open = true; P.view = view; P.focus = 0; P.confirm = null; P.game = null; P.side = true;
  clearTimeout(P.pageOff);
  document.body.classList.toggle('settings-page', pageMode());  // the page's own look from the first frame, not the small dialog's until the settings arrive
  document.body.classList.add('panel-open');
  if (!API) { P.data = null; renderPanel(); return; }
  if (P.data) renderPanel();  // what was read last time, straight away (never the rows of whatever was open before)
  try { P.data = await api('/api/settings'); } catch (e) { toast(e.message); }
  renderPanel(); followQueue();
}
function closePanel() {
  if (BK.done) { BK.done = null; return profileReload(); }  // a restore's note was open: the page starts again with the restored settings
  P.br?.resolve(null); P.br = null; P.open = false; P.game = null; P.mapping = false; P.setup = false; P.returnTo = null; P.lastFocus = {}; P.pick = null; P.listPlain = null;
  document.body.classList.remove('panel-open', 'setup-mode'); document.activeElement?.blur?.();
  clearTimeout(P.pageOff); P.pageOff = setTimeout(() => { if (!P.open) document.body.classList.remove('settings-page'); }, 340);  // (after the fade: the page doesn't turn into the small dialog on its way out)
  // what was typed belongs to this visit: kept, the next game's artwork search opened with this one's name in the box
  document.querySelectorAll('#panel input').forEach(i => i.remove());
}
const onOff = v => v ? T('On') : T('Off');
// A Settings row with several choices declares choices ([{ value, label }]), cur (the value in use) and set(value). Left and right
// then step through them, stopping at the ends unless wrap is set, and A lists them in the side menu with a tick on cur. Optional:
// peek(value), what stepping does instead of set (Language only shows its pick until one is chosen from the list); steps: false,
// for a row that never used left and right (they take you back to the categories). The row's value is cur's label unless it gives its own.
const withChoices = it => {
  if (!it.choices) return it;
  const n = it.choices.length, at = Math.max(0, it.choices.findIndex(c => c.value === it.cur));
  return { ...it, value: it.value ?? it.choices[at].label, act: () => choiceMenu(it),
    ...(it.steps === false ? {} : { adjust: dx => { const to = it.wrap ? (at + dx + n) % n : clamp(at + dx, 0, n - 1); if (to !== at) (it.peek || it.set)(it.choices[to].value); } }) };
};
function choiceMenu(it) {
  sysMenu(it.label, it.choices.map(c => ({ label: c.label, ic: c.value === it.cur ? icon('check') : '<svg viewBox="0 0 24 24"></svg>', run: () => it.set(c.value) })));
  Q.i = Math.max(0, it.choices.findIndex(c => c.value === it.cur)); quickFocus();
}
// ---------- on a Mac ----------
// What only Windows has (its own settings, the in-game overlay, launchers with no Mac version) isn't shown on a Mac: rows go by
// their key or their words, then any heading left with nothing under it. Paste there is ⌘V.
const MAC_HIDE_SERVICES = ['ea', 'ubisoft', 'rockstar', 'amazon', 'xbox'];
const macService = s => !IS_MAC || !MAC_HIDE_SERVICES.includes(s.id);
const MAC_HIDE_KEYS = new Set(['autologon', 'autologon-off', 'homeapp', 'rec', 'replay', 'rec-rm', 'pm', 'pm-mode', 'pm-place', 'pm-app', 'pm-allow', 'lo-buttons', 'lo-hdr', 'lo-fps', 'lo-ingame', 'sv-on', 'sv-keep', 'sv-find', 'sv-open']);  // (save backups: not on a Mac yet)
let MAC_HIDE_LABELS = null;
function macRows(items) {
  if (!IS_MAC) return items;
  MAC_HIDE_LABELS ||= new Set([T('Save backups'), T('Start with Windows'), T('Power mode'), T('Processor limit'), T('Processor boost'), T('Reset to Windows defaults'), T('Stay awake while downloading'),
    T('Open after sleep'), T('What can wake this PC'), T('Game sound in Quick Access'), T('Do not disturb while playing'), T('Keep games on screen'), T('Open with the Xbox button'),
    T('Steam’s own overlay'), T('Windows and drivers'), T('Windows full-screen mode home app')]);
  const paste = s => typeof s === 'string' ? s.replace(/Ctrl\+V/g, '⌘V') : s;
  const kept = items.filter(it => !(it.key && MAC_HIDE_KEYS.has(it.key)) && !(it.kind === 'row' && MAC_HIDE_LABELS.has(it.label)))
    .map(it => it.kind !== 'note' ? it : { ...it, label: Array.isArray(it.label) ? it.label.map(paste) : paste(it.label) });
  return kept.filter((it, i) => it.kind !== 'head' || kept[i + 1] && kept[i + 1].kind !== 'head');
}
function panelItems() {
  if (P.br) return brItems();
  const d = P.data;
  if (P.view === 'pad') return [
    { kind: 'note', narrow: true, label: T('Press buttons on your controller to check it’s detected. {y} opens a game’s quick menu and {a} selects, unless you move them below.', { y: btn('y', 0, 1), a: btn('a', 0, 1) }) },
    { kind: 'row', label: T('Set the quick-menu button'), primary: P.mapping === true,
      sub: P.mapping === true ? T('Press the button you want now (for example {button})…  Esc cancels', { button: btn('y', 0, 1) }) : T('If {button} does nothing, choose this, then press {button}', { button: btn('y', 0, 1) }),
      value: S.optKey ? T('Key: {key}', { key: S.optKey === ' ' ? T('Space') : S.optKey }) : `${btn('y', 0, 1)} / O`, act: () => { P.mapping = true; renderPanel(); } },
    { kind: 'html', html: `<div class="pnote padlive pn-narrow">${T('Checking…')}</div>` },
    ...(API ? [{ kind: 'row', ic: icon('pad'), label: T('Controller tester'), sub: T('See every button, trigger and stick respond live: Steam Controller, Xbox, DualSense, DualShock and others'), act: openPadTester }] : []),
    { kind: 'head', label: T('Buttons') },
    { kind: 'note', narrow: true, label: T('Choose what each button does in Ultra Front End’s own screens. A button that already does something swaps places with it. This never changes the buttons in a game. Keyboard keys stay as they are, and holding View and Start for 3 seconds on Home puts everything back.') },
    ...PAD_ACTS.map(([a, label]) => ({ kind: 'row', key: `pm-${a}`, ic: icon(PAD_ICONS[a]), label, primary: P.mapping === a, vhtml: glyph(PM[a], 1),
      sub: P.mapping === a ? T('Press the button you want…  Esc or {button} cancels', { button: btn('b', 0, 1) }) : PAD_NOTES[a] || '', act: () => { P.mapping = a; renderPanel(); } })),
    { kind: 'row', key: 'pm-swap', ic: icon('swap'), label: T('Swap Select and Back'), sub: T('The usual swap of A and B, for pads whose letters sit the other way round'), vhtml: `${glyph(PM.ok, 1)} ${glyph(PM.back, 1)}`,
      act: () => { setPadMap({ ...PM, ok: PM.back, back: PM.ok }); toast(T('Select is on {ok} and Back on {back}', { ok: btn(PM.ok, 0, 0, 1), back: btn(PM.back, 0, 0, 1) }), 3000); renderPanel(); } },
    { kind: 'row', key: 'pm-reset', ic: icon('reset'), label: T('Reset buttons'), warn: P.confirm === 'pm-reset', sub: P.confirm === 'pm-reset' ? T('Press {button} again to put every button back', { button: btn('a') }) : T('Puts every button back where it started'),
      act: () => { if (P.confirm !== 'pm-reset') { P.confirm = 'pm-reset'; return renderPanel(); } P.confirm = null; setPadMap(null); toast(T('Controller buttons are back to how they started'), 3000); renderPanel(); } },
  ];
  if (P.view === 'about') return [
    { kind: 'head', label: 'Ultra Front End' },
    { kind: 'note', label: T('A free game launcher for Windows that works like a console’s home screen. It puts your PC games, emulators and ROMs in one place, made for playing with a controller.') },
    ...updateRows(P.data?.update),
    ...(P.data ? emuUpdateRows(P.data) : []),  // the emulators it installed, beside the app's own updates
    // information only: these can't be highlighted, so A never seems to do nothing
    { kind: 'info', label: T('Your data'), sub: T('Libraries, accounts, artwork and play history are kept on this PC only, in the frontend’s data folder.') },
    { kind: 'info', label: T('Artwork and info'), sub: T('Steam, Epic, SteamGridDB, libretro and Wikipedia. Descriptions from Wikipedia are under CC BY-SA 4.0') },
    { kind: 'info', label: T('Trademarks'), sub: T('All product names, logos and brands are the property of their owners and are used only to name platforms and stores. Ultra Front End is not affiliated with or endorsed by any of them. Valve, Steam and the Steam logo are trademarks of Valve Corporation.') },
    { kind: 'info', label: T('Open-source licences'), sub: T('GPL-3.0. Built with Python, pywebview, Pillow and pystray (LGPL-3.0), among others: see THIRD_PARTY_NOTICES.md and the licenses folder on the project’s GitHub page. Store prices come from IsThereAnyDeal.com') },
    { kind: 'info', label: T('Helper'), sub: API ? T('Running on this PC ({host})', { host: location.host }) : T('Not running: start the frontend with Start Frontend.bat') },
    ...(API ? [{ kind: 'row', ic: icon('sliders'), label: T('Windows and drivers'), sub: T('Windows version, graphics driver and whether a restart is waiting'), act: openWindows }] : []),
    ...(API ? [{ kind: 'row', label: T('Run the setup guide again'), sub: T('Privacy choices, name, icon, time zone, accounts and games'), act: openSetup }] : []),
    ...backupRows(),
  ];
  if (P.view === 'windows') return windowsRows(P.win);
  if (P.view === 'saves') return saveRows();
  if (P.view === 'launchopts') return launchOptRows();
  if (P.view === 'sbs') return sbsRows();
  if (P.view === 'homeapp') return homeAppRows();
  if (!API) return [{ kind: 'note', label: T('Start the frontend with "Start Frontend.bat" to add libraries and accounts. Opened as a plain file it can only show the demo games.') }];
  if (!d) return [{ kind: 'note', label: T('Loading…') }];
  const acc = d.accounts;
  const prof = d.profile || PROFILE;
  const scoresOn = ['showScore', 'scoreSteam', 'scoreUsers', 'scoreOpenCritic'].filter(k => d.options[k]).length;
  const typeName = { pc: T('PC games folder'), roms: T('ROM folder'), game: T('Single game'), link: T('Game link'), folder: T('Folder') };
  const removable = (key, label, sub, url, body, done = T('Removed {name}', { name: label }), again = T('Press {button} again to remove', { button: btn('a', 1) })) => ({ kind: 'row', key, label, sub: P.confirm === key ? again : sub, warn: P.confirm === key,
    act: () => P.confirm === key ? work(api(url, body), done) : (P.confirm = key, renderPanel()) });
  // An account's row says how its last use went instead of "Connected": an expired sign-in or refused key connects again when selected
  const accountRow = (a, key, label, view, sub, body) => {
    const s = a.status;
    if (s?.kind === 'expired') return { kind: 'row', label, sub: T('{status} · select to reconnect', { status: s.text }), warn: true, act: () => setView(view) };
    const at = new Date(s?.at * 1000), when = Date.now() - at < 120000 ? T('just now') : T('at {time}', { time: at.toLocaleTimeString(LOC([]), { hour: 'numeric', minute: '2-digit' }) });
    return removable(key, label, s ? `${s.text}${s.kind === 'offline' ? ` ${when}` : ''}${s.stale ? ' · ' + T('showing the last list') : ''}` : sub, '/api/accounts/remove', body);
  };
  const disconnect = (name, label) => acc[name] ? [removable('drop-' + name, T('Disconnect {name}', { name: label }), T('Removes this {name} account from Ultra Front End', { name: label }), '/api/accounts/remove', { name }, T('Removed {name}', { name: label }))] : [];
  if (P.view === 'profile') return [
    { kind: 'html', html: `<div class="pprofile"><span class="avatar big">${avatarHTML(prof)}</span><div><div class="pp-name">${esc(prof.name || T('Player'))}</div><div class="pp-sub">${esc(zoneName(prof.timezone))} · ${esc(timeIn(prof.timezone))}</div></div></div>` },
    { kind: 'input', id: 'pname', label: T('Your name'), value: prof.name || '', placeholder: T('Shown in Quick Access'), max: NAME_MAX },
    { kind: 'row', label: T('Save name'), act: () => saveProfile({ name: val('pname') }).then(() => { P.data.profile = PROFILE; toast(T('Name saved')); renderPanel(); }) },
    { kind: 'row', label: T('Profile icon'), sub: T('Pick an icon or your own picture'), value: T('Change'), act: () => setView('avatar') },
    { kind: 'row', label: T('Time zone'), sub: T('Used for the clock'), value: zoneName(prof.timezone), act: () => setView('timezone') },
    { kind: 'row', label: T('Play Stats'), sub: T('Your most played games, and your year'), act: () => { closePanel(); openHub('stats'); } },
    ...(API ? pinRows(prof) : []),
    ...(API ? [{ kind: 'row', key: 'prof-add', ic: icon('friends'), label: T('Add a profile'), sub: T('For someone else: their own accounts, favourites and play time'), act: () => { closePanel(); addProfile(); } }] : []),
    ...(API ? [{ kind: 'row', key: 'prof-remove', ic: icon('close'), label: T('Remove a profile'), sub: T('Another profile, with its emulator saves'), act: () => { closePanel(); removeProfilePick(); } }] : []),
    { kind: 'row', key: 'prof-saves', ic: icon('pad'), label: T('Game saves'), sub: T('Each profile has its own emulator saves and save states in RetroArch, Dolphin, PCSX2, mGBA, MAME, ScummVM, PPSSPP 2.0 or newer, Mednafen, ares v148 or newer and Ruffle; other emulators share one set.') },
    { kind: 'row', key: 'prof-emu', ic: icon('controllers'), label: T('Emulator settings'), sub: T('Dolphin, PCSX2, PPSSPP and ares start each profile with a copy of the first profile’s settings and controls, which it then changes on its own.') },
    { kind: 'row', key: 'prof-pcsaves', ic: icon('monitor'), label: T('PC game saves'), sub: T('PC games keep their saves with the store account signed in on this PC.') },
    ...(prof.saves ? [{ kind: 'row', label: T('Open this profile’s saves folder'), sub: prof.saves, act: () => api('/api/profiles/saves', {}).then(() => toast(T('Opened in File Explorer')), e => toast(e.message)) }] : []),
  ];
  if (P.view === 'avatar') return [
    { kind: 'note', label: T('Choose an icon, or use a picture from your PC.') },
    ...AVATARS.map(([id]) => ({ kind: 'thumb', html: `<span class="av-pick${prof.avatar === id ? ' on' : ''}">${avatarHTML({ avatar: id })}</span>`, act: () => pickAvatar(id) })),
    { kind: 'row', label: T('Use a picture…'), sub: T('PNG, JPG, WEBP or GIF'), act: async () => { const path = await pickPath('file', T('Choose a profile picture'), ['.png', '.jpg', '.jpeg', '.webp', '.gif'], 'image'); if (path === null) return; const r = await work(api('/api/profile/picture', { path })); if (r && !r.cancelled) { PROFILE = r; P.data.profile = r; renderProfile(); setView(subReturn()); } } },
    { kind: 'row', label: T('Use my initial'), act: () => pickAvatar('') },
    { kind: 'row', label: T('Back'), act: () => setView(subReturn()) },
  ];
  if (P.view === 'timezone') return [
    { kind: 'note', label: T('Choose where you are. The clock follows this time zone.') },
    ...zoneRows(prof.timezone, z => saveProfile({ timezone: z }).then(() => { P.data.profile = PROFILE; setView(subReturn()); })),
  ];
  if (P.view === 'downloads') return downloadRows(d);
  if (P.view === 'shortcuts') return shortcutRows();
  if (P.view === 'systems') {
    const mine = d.platforms.filter(p => p.chosen && p.group !== 'Other'), odd = d.platforms.filter(p => p.chosen && p.group === 'Other');
    return [
      downloadsRow(d),
      ...emuUpdateRows(d),  // first, where it's seen: below a long list of systems it was missed
      { kind: 'head', label: T('Your systems') },
      ...(mine.length ? mine.map(p => ({ kind: 'row', key: 'sys-' + p.name, ...sysLogo(p.name), label: p.name,
        sub: [p.emulator ? p.emulator + (p.emulatorVersion ? ` ${p.emulatorVersion}` : '') : p.recommended ? T('{name} not installed', { name: p.recommended }) : T('No emulator yet'), Tn(p.count, '{n} game', '{n} games'), p.bios?.label, jobText(p)].filter(Boolean).join(' · '),
        value: p.job?.state === 'installing' ? jobValue(p.job) : p.emulator ? T('Ready') : p.job?.state === 'waiting' ? T('Waiting') : T('Set up'), ...jobBar(p), act: () => { P.system = p.name; setView('system'); } }))
        : [{ kind: 'note', label: T('No systems yet. Add the ones you play.') }]),
      // a ROMs subfolder named after no system: its games can't start until it's renamed
      ...odd.map(p => ({ kind: 'info', label: T('ROMs › {name}', { name: p.name }), sub: T('Folder not recognised: rename it to a system’s name, for example SNES or Genesis'), value: Tn(p.count, '{n} game', '{n} games') })),
      { kind: 'row', key: 'sys-add', label: T('+ Add a system'), sub: T('Installs its emulator and makes its folders'), act: () => setView('add-system') },
      { kind: 'row', ic: icon('search'), label: T('Find installed emulators'), sub: T('Looks for emulators already on this PC'), act: () => work(api('/api/emulators/find', {})).then(r => r && toast(r.found ? Tn(r.found, 'Found {n} emulator', 'Found {n} emulators') : T('No new emulators found'), 3000)) },
    ];
  }
  if (P.view === 'add-system') {
    const rest = d.platforms.filter(p => !p.chosen && p.group !== 'Other');
    return [
      ...(rest.length ? groupRows(rest, p => ({ kind: 'row', key: 'add-' + p.name, ...sysLogo(p.name), label: p.name, value: T('Add'),
        sub: !p.recommended ? T('Choose its program yourself') : p.emulator ? T('{name} is already here', { name: p.emulator }) : p.install ? T('Installs {name}', { name: p.install }) : T('{name}, from its project page', { name: p.recommended }),
        act: async () => {
          const r = await work(api('/api/systems/add', { system: p.name }));
          if (!r) return;
          const q = r.platforms?.find(x => x.name === p.name);
          toast(q?.job && q.job.state !== 'ready' && !q.emulator ? T('{name} added. Installing {program}…', { name: p.name, program: q.install }) : T('{name} added', { name: p.name }), 4000);
          P.system = p.name; setView('system'); watchQueue();
        } })) : [{ kind: 'note', label: T('Every system is already in your list.') }]),
      { kind: 'row', label: T('Back'), act: () => setView('systems') },
    ];
  }
  if (P.view === 'system') {
    const p = d.platforms.find(x => x.name === P.system);
    if (!p) return [{ kind: 'row', label: T('Back'), act: () => setView('systems') }];
    const b = p.bios || { needs: [], folder: false, label: T('Nothing needed') }, job = p.job && p.job.state !== 'ready' && !p.emulator ? p.job : null;
    return [  // the page title names the system
      { kind: 'info', label: p.emulator ? T('Plays in {name}', { name: p.emulator }) : p.recommended ? T('Emulator: {name}', { name: p.recommended }) : T('No emulator chosen'),
        sub: [p.emulatorVersion && T('Version {version}', { version: p.emulatorVersion }), Tn(p.count, '{n} game', '{n} games'), b.label, job && !p.install && jobText(p)].filter(Boolean).join(' · ') },  // (the Install row says it otherwise)
      ...(!p.emulator && p.install ? [{ kind: 'row', key: 'sys-install', ic: icon('pad'), label: T('Install {name}', { name: p.install }), value: job && job.state !== 'failed' ? jobValue(job) : job ? T('Try again') : T('Install'),
        sub: job ? jobText(p) : T('Downloads it from the emulator’s own project. It can take a few minutes: watch for Windows prompts.'), ...jobBar(p),
        act: () => job && job.state !== 'failed' ? toast(T('It’s on its way'), 2500) : work(api('/api/emulators/install', { system: p.name })).then(r => { if (r) { toast(T('Installing {name}…', { name: p.install }), 3000); watchQueue(); } }) }] : []),
      ...(p.site ? [{ kind: 'row', ic: icon('link'), label: T('{name} project page', { name: p.recommended }), sub: p.site.replace(/^https:\/\/(www\.)?/, '').replace(/\/$/, ''), value: T('Open'),
        act: () => api('/api/emulators/site', { system: p.name }).then(() => toast(T('Opened in your browser'), 3000), e => toast(e.message)) }] : []),
      // where it went: an install from here lands where its maker's installer puts it
      ...(p.emulator && p.emulatorDir ? [{ kind: 'row', key: 'sys-emudir', ic: icon('folder'), label: T('Open emulator folder'), sub: p.emulatorDir, value: T('Open'),
        act: () => api('/api/systems/emulator-folder', { system: p.name }).then(() => toast(T('Opened in File Explorer'), 3000), e => toast(e.message)) }] : []),
      { kind: 'row', key: 'sys-choose', ic: icon('folder'), label: T('Choose program'), sub: p.emulator || T('Select an emulator already on this PC'), value: p.emulator ? T('Change') : T('Choose'),
        act: async () => { const path = await pickProgram(T('Choose the emulator for {name}', { name: p.name })); if (path === null) return; const r = await work(api('/api/emulators/set', { system: p.name, path })); const e = r?.platforms?.find(x => x.name === p.name)?.emulator; if (e) toast(T('{name} games will start in {program}', { name: p.name, program: e }), 3000); } },
      // a second A to stop, like every removal
      ...(p.emulator ? [removable(`stop-${p.name}`, T('Stop using {name}', { name: p.emulator }), T('Its games won’t start until you choose a program again. The emulator stays installed'), '/api/emulators/clear', { system: p.name },
        T('{name} no longer uses {program}', { name: p.name, program: p.emulator }), T('Press {button} again to stop using it', { button: btn('a', 1) }))] : []),
      { kind: 'head', label: T('BIOS and firmware') },
      ...(b.folder ? [
        ...b.needs.map(n => ({ kind: 'info', label: n.file, sub: n.why, value: n.found ? T('✓ Found') : n.req ? T('Needed') : T('Optional') })),
        ...(b.note ? [{ kind: 'note', warn: !b.note.ok, label: b.note.msg }] : []),
        { kind: 'row', key: 'sys-bios', ic: icon('folder'), label: T('Open BIOS folder'), sub: T('Put the files in ROMs › {system} › BIOS and they’re set up for {program}', { system: p.name, program: p.recommended || T('its emulator') }),
          act: () => api('/api/systems/bios', { system: p.name }).then(() => toast(T('Opened in File Explorer'), 3000), e => toast(e.message)) },
      ] : [{ kind: 'info', label: p.recommended ? T('{name} needs no BIOS or firmware', { name: p.recommended }) : T('Its emulator needs no BIOS or firmware'), value: T('Nothing needed') }]),
      ...(p.steps ? [{ kind: 'note', label: p.steps }] : []),
      ...(p.group === 'Other' ? [] : [{ kind: 'row', key: `rm-${p.name}`, warn: P.confirm === `rm-${p.name}`, label: T('Remove this system'),
        sub: P.confirm === `rm-${p.name}` ? T('Press {button} again to remove', { button: btn('a', 1) }) : T('Your games, BIOS files and the emulator stay on this PC'),
        act: () => P.confirm === `rm-${p.name}` ? work(api('/api/systems/remove', { system: p.name }), T('Removed {name}', { name: p.name })).then(r => r && setView('systems')) : (P.confirm = `rm-${p.name}`, renderPanel()) }]),
      { kind: 'row', label: T('Back'), act: () => setView('systems') },
    ];
  }
  if (P.view?.startsWith('setup-')) {  // Next and Back aren't rows: they're in the bottom right corner (RB / LB, E / Q, or a click), see setupNavDraw
    const all = setupItems(d, prof);
    P.setupNext = all.find(r => r.nav === 'next') || null;
    return all.filter(r => r.nav !== 'next');
  }
  if (P.view === 'addons') return addonRows();
  if (P.view === 'addon-store') return addonStoreRows();
  if (P.view === 'languages') return langPackRows();
  if (P.view === 'hidden') {
    const hidden = LIB.filter(g => g.hidden).sort((a, b) => a.title.localeCompare(b.title));
    return [
      { kind: 'note', label: hidden.length ? T('Select a game to put it back in your library.') : T('No hidden games. Hide one from its quick menu (Y / O).') },
      ...hidden.map(g => ({ kind: 'row', label: g.title, sub: g.group, value: T('Unhide'), act: () => unhideFromList(g) })),
    ];
  }
  if (P.view === 'steam') return [  // the Steam on this PC first, no key; then in the order they're done: get the key, fill in both, check privacy, connect
    ...(d.steamSuggestedId && !(acc.steam && !acc.steam.local) ? [
      { kind: 'row', ic: icon('monitor'), label: T('Use the Steam on this PC'), sub: T('Signed in as {name}. Shows the games installed here', { name: d.steamUser || T('this account') }), value: acc.steam?.local ? T('✓ In use') : '', primary: !acc.steam?.local,
        act: () => acc.steam?.local ? setView(subReturn()) : work(api('/api/accounts/steam/local', {}), T('Steam connected'), subReturn()) },
      { kind: 'head', label: T('Also show games that aren’t installed') }]
      : [{ kind: 'note', label: T('Connecting your account shows every game you own on Steam, including ones that aren’t installed. Playing them still needs the Steam app.') }]),
    ...(acc.steam && !acc.steam.local ? [] : qrRows('steam')),  // (already connected: just Disconnect)
    { kind: 'row', key: 'steam-keyway', ic: icon('key'), label: T('Use a Steam Web API key instead'), value: P.steamKey ? T('Hide') : '', act: () => { P.steamKey = !P.steamKey; renderPanel(); } },
    ...(P.steamKey ? [
    { kind: 'note', label: STEAM_KEY_STEPS },
    { kind: 'row', label: T('Open Steam’s API key page'), sub: T('Opens steamcommunity.com/dev/apikey in your web browser'), act: () => api('/api/accounts/steam/open', {}).then(() => toast(T('Opened in your browser'))) },
    { kind: 'input', id: 'profile', label: T('Steam profile link or ID'), value: d.steamSuggestedId || '', placeholder: 'https://steamcommunity.com/id/yourname' },
    { kind: 'input', id: 'key', label: T('Steam Web API key'), secret: true, value: '', placeholder: T('32 letters and numbers') },
    { kind: 'note', label: T('Your game details must be public: Steam › Profile › Edit Profile › Privacy Settings › Game details: Public.') },
    { kind: 'row', label: T('Connect'), primary: true, act: () => work(api('/api/accounts/steam', { profile: val('profile'), key: val('key') }), T('Steam connected'), subReturn()) }] : []),
    ...disconnect('steam', 'Steam'),
    { kind: 'row', ic: icon('back'), label: T('Back'), act: () => setView(subReturn()) },
  ];
  if (P.view === 'ra') return [
    { kind: 'note', label: T('RetroAchievements adds achievements to classic games. Sign in on retroachievements.org (free), then copy the Web API key from your settings page. Sign in to RetroAchievements inside your emulators too (RetroArch, DuckStation, PCSX2, Dolphin…) so they can unlock achievements while you play.') },
    { kind: 'row', label: T('Open RetroAchievements settings'), sub: T('Opens in your web browser; the key is under "Keys"'), act: () => api('/api/accounts/ra/open', {}).then(() => toast(T('Opened in your browser'))) },
    { kind: 'input', id: 'rauser', label: T('Username'), value: '', placeholder: T('Your RetroAchievements username') },
    { kind: 'input', id: 'rakey', label: T('Web API key'), secret: true, value: '', placeholder: T('Paste the key here') },
    { kind: 'row', label: T('Connect'), primary: true, act: () => work(api('/api/accounts/ra', { user: val('rauser'), key: val('rakey') }), T('RetroAchievements connected'), subReturn()) },
    { kind: 'row', label: T('Back'), act: panelBack },
  ];
  if (P.view === 'itad') return [
    { kind: 'note', label: T('Optional. Store › Prices compares shop prices using IsThereAnyDeal.com, with your own free key. Ultra Front End isn’t affiliated with IsThereAnyDeal, and its shop links are opened as they come, affiliate tags included.') },
    { kind: 'note', label: T('1. Choose “Open IsThereAnyDeal” below and sign in.\n2. Register an app, then copy its API key (not the client ID or secret).\n3. Come back here, select the box below and choose Paste (or press Ctrl+V), then Connect.') },
    { kind: 'row', label: T('Open IsThereAnyDeal'), sub: T('Your apps page, in your web browser'), act: () => api('/api/accounts/itad/open', {}).then(() => toast(T('Opened in your browser'))) },
    { kind: 'input', id: 'itadkey', label: T('IsThereAnyDeal API key'), secret: true, value: '', placeholder: T('Paste the key here') },
    { kind: 'row', label: T('Connect'), primary: true, act: () => work(api('/api/accounts/itad', { key: val('itadkey') }), T('IsThereAnyDeal connected'), subReturn()) },
    { kind: 'row', label: T('Back'), act: panelBack },
  ];
  if (P.view === 'spotify') return [
    { kind: 'note', label: T('The + by the song that’s playing in Spotify likes it, so it’s in your Liked Songs.') },
    ...(P.data?.spotifyApp ? [{ kind: 'row', label: T('Sign in to Spotify'), sub: T('Spotify’s sign-in page opens in your web browser'), primary: true, act: () => spotifyConnect('') },
      { kind: 'note', label: T('If Spotify says no: it lets this app connect only a few people. Use a free Spotify app of your own instead (it needs Spotify Premium):') }]
      : [{ kind: 'note', label: T('Spotify needs a free developer app of your own for this, made with a Spotify Premium account. It takes about two minutes:') }]),
    { kind: 'note', label: T('1. Choose “Open Spotify for Developers” below and sign in.\n2. Choose “Create app”. Give it any name and description.\n3. Under Redirect URIs, add {uri}\n4. Tick Web API, agree and save.\n5. Copy the Client ID from the app’s page, paste it below and choose Sign in.', { uri: 'http://127.0.0.1:8137/spotify/callback' }) },
    { kind: 'row', label: T('Open Spotify for Developers'), sub: T('In your web browser'), act: () => api('/api/accounts/spotify/open', {}).then(() => toast(T('Opened in your browser'))) },
    { kind: 'input', id: 'spclient', label: T('Client ID'), value: '', placeholder: T('Paste the Client ID here') },
    { kind: 'row', label: T('Sign in'), primary: !P.data?.spotifyApp, act: () => spotifyConnect(val('spclient')) },
    { kind: 'row', label: T('Back'), act: panelBack },
  ];
  if (P.view === 'sgdb') return [
    ...(P.game ? [{ kind: 'note', label: T('Changing a cover, logo or background uses SteamGridDB, a free artwork site. Connect it once here.') }] : []),
    { kind: 'note', label: T('Optional. Covers already come from Steam for Steam games and from libretro for emulated ones, with no account. SteamGridDB, a free community site, adds a choice of covers, backgrounds and logos for every game, animated covers and backgrounds, and covers for Switch games.') },
    { kind: 'note', label: T('1. Choose “Open SteamGridDB” below. Its API page opens in your web browser.\n2. Sign in there, or make a free account if you don’t have one.\n3. On that page, choose “Generate API Key”, then copy the key.\n4. Come back here, select the box below and choose Paste on the keyboard (or press Ctrl+V), then Connect.') },
    { kind: 'row', label: T('Open SteamGridDB'), sub: T('Its API page, in your web browser'), act: () => api('/api/accounts/sgdb/open', {}).then(() => toast(T('Opened in your browser'))) },
    { kind: 'input', id: 'sgdbkey', label: T('SteamGridDB API key'), secret: true, value: '', placeholder: T('Paste the key here') },
    { kind: 'row', label: T('Connect'), primary: true, act: async () => { const r = await work(api('/api/accounts/sgdb', { key: val('sgdbkey') }), T('SteamGridDB connected'), P.game ? 'game' : subReturn()); if (r && P.game) openArt(P.artKind); } },
    { kind: 'row', label: T('Back'), act: panelBack },
  ];
  if (P.view === 'game') {
    const g = P.game, svg = n => n === 'play' ? ICON_PLAY : icon(n);  // same icons as the quick menu
    return [
      { kind: 'note', label: [g.group, g.installed === false ? T('Not installed') : '', g.minutes ? T('{h} h played', { h: fixed(Math.round(g.minutes / 6) / 10) }) : ''].filter(Boolean).join(' · ') },
      { kind: 'row', ic: svg('play'), label: g.installed === false ? T('Install') : T('Play'), primary: true, act: () => { closePanel(); launchGame(g); } },
      ...(D.open ? [] : [{ kind: 'row', ic: svg('info'), label: T('Game details'), sub: T('Playtime, news and more'), act: () => { closePanel(); openDetails(g); } }]),
      ...(g.source === 'Emulators' ? [] : [{ kind: 'row', ic: svg('folder'), label: T('Change app location'), sub: g.appPath || T('Choose a different game or launcher .exe'), act: () => changeAppLocation(g) }]),
      ...(g.appPath ? [{ kind: 'row', ic: svg('reset'), label: T('Restore default app location'), sub: T('Use the original launch option for this game'), act: () => changeAppLocation(g, true) }] : []),
      { kind: 'row', ic: svg('image'), label: T('Change cover'), sub: T('The art in the game row'), act: () => artOrConnect('cover') },
      { kind: 'row', ic: svg('image'), label: T('Change logo'), sub: T('The title logo on the game details screen'), act: () => artOrConnect('logo') },
      ...(g.customLogo ? [{ kind: 'row', ic: svg('reset'), label: T('Reset logo'), act: () => resetArt(g, 'logo') }] : []),
      { kind: 'row', ic: svg('wide'), label: T('Change background'), sub: T('The art behind the game’s details screen'), act: () => artOrConnect('hero') },
      ...(g.custom ? [{ kind: 'row', ic: svg('reset'), label: T('Reset cover'), act: () => resetArt(g, 'cover') }] : []),
      ...(g.customHero ? [{ kind: 'row', ic: svg('reset'), label: T('Reset background'), act: () => resetArt(g, 'hero') }] : []),
      { kind: 'row', ic: svg(g.hidden ? 'eye' : 'eyeoff'), label: g.hidden ? T('Unhide game') : T('Hide game'), sub: g.hidden ? T('Put it back in your library') : T('Find it again in Settings › Hidden games'), act: () => setHidden(g, !g.hidden) },
      { kind: 'row', ic: svg('back'), label: T('Back'), act: closePanel },
    ];
  }
  if (P.view === 'art') {
    const A = P.art;
    return [
      ...(A.note && !A.loading ? [{ kind: 'note', warn: true, label: A.note }] : []),  // SteamGridDB unreachable: libretro's art only
      ...(A.loading ? [{ kind: 'note', label: T('Loading artwork…') }]
        : A.grids.length ? A.grids.map(a => ({ kind: 'thumb', thumb: a.thumb, badge: a.animated ? T('Animated') : '', label: a.author ? T('by {name}', { name: a.author }) : '', act: () => chooseArt(a.url) }))
        : [{ kind: 'note', label: A.missing ? T('SteamGridDB doesn’t list “{title}” yet. New games often take a few weeks to get artwork there: try again later, or pick another game below.', { title: A.missing })
          : !A.current && A.games.length ? T('Which game is it? Pick it below, or search by name.')
          : (P.artKind === 'logo' ? T('No logos found for this game. Try another name below.') : P.artKind === 'hero' ? T('No backgrounds found for this game. Try another name below.') : T('No covers found for this game. Try another name below.')) }]),
      { kind: 'head', label: A.current ? T('Showing: {title}. Not the right game?', { title: A.current.name + (A.current.year ? ` (${A.current.year})` : '') }) : T('Search') },
      ...A.games.filter(x => !A.current || x.id !== A.current.id).map(x => ({ kind: 'row', label: `${x.name}${x.year ? ` (${x.year})` : ''}`, act: () => loadArt({ sgdbId: x.id, query: A.query }) })),
      { kind: 'input', id: 'artq', label: T('Search by name'), value: A.query || P.game.title, placeholder: T('Game name') },
      { kind: 'row', label: T('Search'), act: () => loadArt({ query: val('artq') }) },
      { kind: 'row', label: T('Back'), act: closePanel },  // as B does
    ];
  }
  if (P.view === 'epic') return [
    { kind: 'note', label: T('Shows every game you own on Epic. You sign in on Epic’s own page; this app never sees your password.') },
    ...(acc.epic ? [] : qrRows('epic')),
    { kind: 'row', key: 'epic-codeway', ic: icon('link'), label: T('Sign in on this PC instead'), value: P.epicCode ? T('Hide') : '', act: () => { P.epicCode = !P.epicCode; renderPanel(); } },
    ...(P.epicCode ? [
    { kind: 'row', label: T('1. Open Epic sign-in'), sub: T('Opens in your web browser'), act: () => api('/api/accounts/epic/open', {}).then(() => toast(T('Opened in your browser'))) },
    { kind: 'note', label: T('After signing in, the page shows a short block of text containing "authorizationCode". Copy it (or the whole page) and paste it below. Codes expire after a few minutes.') },
    { kind: 'input', id: 'code', label: T('2. Paste the code'), secret: true, value: '', placeholder: 'authorizationCode…' },
    { kind: 'row', label: T('Connect'), primary: true, act: () => work(api('/api/accounts/epic', { code: val('code') }), T('Epic connected'), subReturn()) }] : []),
    ...disconnect('epic', 'Epic Games'),
    { kind: 'row', ic: icon('back'), label: T('Back'), act: () => setView(subReturn()) },
  ];
  if (P.view === 'gog') return [
    { kind: 'note', label: T('GOG has no official way to share your wishlist, so this uses GOG Galaxy’s own sign-in. You sign in on GOG’s website; this app never sees your password.') },
    { kind: 'row', label: T('1. Open GOG sign-in'), sub: T('Opens in your web browser'), act: () => api('/api/accounts/gog/open', {}).then(() => toast(T('Opened in your browser'))) },
    { kind: 'note', label: T('After signing in you land on a mostly blank page. Copy its whole address (it contains "code=") and paste it below.') },
    { kind: 'input', id: 'gogcode', label: T('2. Paste the address'), value: '', placeholder: 'https://embed.gog.com/on_login_success?…' },
    { kind: 'row', label: T('Connect'), primary: true, act: () => work(api('/api/accounts/gog', { code: val('gogcode') }), T('GOG connected'), subReturn()) },
    ...disconnect('gog', T('GOG wishlist')),
    { kind: 'row', label: T('Back'), act: () => setView(subReturn()) },
  ];
  if (P.view === 'accounts') return [
    { logo: 'steam', ...(acc.steam?.local ? { kind: 'row', label: 'Steam', sub: T('Steam on this PC · {account}', { account: acc.steam.label }), act: () => setView('steam') }  // (its page has Disconnect, and the key for the rest)
      : acc.steam ? accountRow(acc.steam, 'acc-steam', 'Steam', 'steam', T('Connected · {account} · {n} games', { account: acc.steam.label, n: acc.steam.count }), { name: 'steam' })
      : { kind: 'row', label: T('Connect Steam'), sub: T('Show every game you own on Steam, installed or not'), act: () => setView('steam') }) },
    { logo: 'epicgames', ...(acc.epic ? accountRow(acc.epic, 'acc-epic', 'Epic Games', 'epic', T('Connected · {account} · {n} games', { account: acc.epic.label, n: acc.epic.count }), { name: 'epic' })
      : { kind: 'row', label: T('Connect Epic Games'), sub: T('Show every game you own on Epic'), act: () => setView('epic') }) },
    { logo: 'gogdotcom', ...(acc.gog ? accountRow(acc.gog, 'acc-gog', T('GOG wishlist'), 'gog', T('Connected · shows in the Store'), { name: 'gog' })
      : { kind: 'row', label: T('Connect GOG wishlist'), sub: T('Show your GOG wishlist in the Store'), act: () => setView('gog') }) },
    { img: SGDB_LOGO, ...(acc.sgdb ? accountRow(acc.sgdb, 'acc-sgdb', 'SteamGridDB', 'sgdb', T('Connected · used for covers, backgrounds and logos'), { name: 'sgdb' })
      : { kind: 'row', label: T('Connect SteamGridDB (optional)'), sub: T('Choose any game’s artwork, animated covers and backgrounds, Switch covers'), act: () => setView('sgdb') }) },
    { ic: icon('bag'), ...(acc.itad ? accountRow(acc.itad, 'acc-itad', 'IsThereAnyDeal', 'itad', T('Connected · used for Store › Prices'), { name: 'itad' })
      : { kind: 'row', label: T('Connect IsThereAnyDeal (optional)'), sub: T('Compare game prices across shops'), act: () => setView('itad') }) },
    { ic: icon('crown'), ...(acc.ra ? accountRow(acc.ra, 'acc-ra', 'RetroAchievements', 'ra', T('Connected · {account} · {n} points', { account: acc.ra.label, n: acc.ra.points }), { name: 'ra' })
      : { kind: 'row', label: T('Connect RetroAchievements'), sub: T('Achievements for your ROMs and emulated games'), act: () => setView('ra') }) },
    { ic: icon('music'), ...(acc.spotify ? accountRow(acc.spotify, 'acc-spotify', 'Spotify', 'spotify', T('Connected · the + by the song that’s playing likes it in Spotify'), { name: 'spotify' })
      : { kind: 'row', label: T('Connect Spotify'), sub: T('Like the song that’s playing with the + in Quick Access'), act: () => d.spotifyApp ? spotifyConnect('') : setView('spotify') }) },
    ...GAME_SERVICES.filter(macService).map(service => {
      const libraries = d.libraries.filter(l => l.provider === service.id);
      const found = d.options[service.id + 'Local'] && d.services?.[service.id]?.count;
      const notInst = d.options[service.id + 'Local'] && d.services?.[service.id]?.notInstalled;  // (Amazon Games only: games owned but not installed)
      return { kind: 'row', logo: service.logo, ic: service.ic, label: service.name,
        sub: [found && Tn(found, '{n} installed game found', '{n} installed games found'), notInst && T('{n} not installed', { n: notInst }), libraries.length && Tn(libraries.length, '{n} game source added', '{n} game sources added')].filter(Boolean).join(' · ')
          || (d.services?.[service.id] ? T('Finds games installed on this PC') : T('Add games installed on this PC')),
        value: libraries.length ? T('Manage') : T('Set up'), act: () => { P.service = service.id; setView('service'); } };
    }),
    ...launcherRows(d, false),
    // game streaming services: a tile on the home screen for each one switched on
    { kind: 'head', label: T('Cloud gaming') }, ...[['cloudGeforce', 'GeForce NOW', { logo: 'nvidia' }], ['cloudXbox', 'Xbox Cloud Gaming', { logo: 'xbox' }], ['cloudPs', 'PS Remote Play', { logo: 'playstation' }]].map(([k, name, pic]) => (
      { kind: 'row', ...pic, label: name, value: onOff(d.options[k]), sub: T('On your home screen: opens its app, or its website'), act: () => setOpt(k) })),
    ...(d.moonlight ? [{ kind: 'row', ic: icon('pad'), label: 'Moonlight', value: onOff(d.options.cloudMoonlight), sub: T('On your home screen: opens Moonlight, which streams from another PC. Pair it in Moonlight itself'), act: () => setOpt('cloudMoonlight') }] : []),
    { kind: 'note', label: T('Select a connected account twice to disconnect it.') },
  ];
  if (P.view === 'service') {
    const service = GAME_SERVICES.find(s => s.id === P.service);
    const add = async kind => {
      const paths = await libPaths(kind); if (!paths) return;
      const r = await work(api('/api/libraries/add', { kind, provider: service.id, ...paths }));
      if (r?.added) toast(T('{name} games added', { name: service.name }));
    };
    const auto = d.services?.[service.id];  // EA app, Ubisoft Connect, GOG and Battle.net games are found automatically
    const key = service.id + 'Local';
    return [  // the page title names the service
      ...(auto ? [
        { kind: 'row', logo: service.logo, ic: service.ic, label: T('Find installed games automatically'), value: onOff(d.options[key]),
          sub: !d.options[key] ? T('Off') : auto.count ? T('{n} found on this PC · they start through {name}', { n: auto.count, name: service.name })
            : auto.detected ? T('{name} is installed, but no games from it were found', { name: service.name }) : T('{name} isn’t installed on this PC', { name: service.name }),
          act: () => setOpt(key) },
        { kind: 'note', label: service.id === 'amazon' ? T('Games {name} installs show up by themselves, and so do games it lists that aren’t installed yet (shown when “Show games that aren’t installed” is on): Install opens {name}. Keep it signed in so games can start.', { name: service.name }) : T('Games {name} installs show up by themselves. Your online library (games you own but haven’t installed) isn’t shown, because {name} doesn’t share it. Keep {name} signed in so games can start.', { name: service.name }) },
        { kind: 'head', label: T('Games it doesn’t find') },
      ] : [{ kind: 'note', label: T('Add installed games from this PC. Your online account library is not synced. Keep the service’s launcher signed in for games that require it.') }]),
      { kind: 'row', logo: service.logo, ic: service.ic, label: T('Add games folder'), sub: T('Choose the folder containing your installed games, with one subfolder per game'), act: () => add('pc') },
      { kind: 'row', ic: icon('folder'), label: T('Add a game or launcher'), sub: T('Choose a specific .exe; you can change its app location later'), act: () => add('game') },
      ...d.libraries.filter(l => l.provider === service.id).map(l => removable(l.id, l.type === 'game' ? T('Game or launcher') : T('Games folder'), l.path, '/api/libraries/remove', { id: l.id })),
      { kind: 'row', label: T('Back'), act: () => setView('accounts') },
    ];
  }
  if (P.view === 'libraries') return [
    ...(LIB.length ? [] : [{ kind: 'row', label: T('Run the setup guide again'), sub: T('Your games aren’t set up yet: the guide finds your emulators and games, and connects your accounts'), primary: true, act: openSetup }]),
    { kind: 'head', label: T('ROMs folder') },
    { kind: 'row', ic: icon('folder'), label: d.romRoot ? T('ROMs folder') : T('Set up a ROMs folder'), value: d.romRoot ? T('Change') : T('Choose'),
      sub: d.romRoot || T('One folder with a subfolder for each console. Drop ROMs and ISOs into the matching folder.'), act: chooseRomRoot },
    // set up before 1.2.5: ROMs and the emulators the app downloaded can join everything else in C:\Ultra-Front-End
    ...(d.homeMove && (d.homeMove.roms || d.homeMove.emus.length) ? [(() => {
      const m = d.homeMove, what = m.roms && m.emus.length ? T('your ROMs folder and {list}', { list: m.emus.join(', ') }) : m.roms ? T('your ROMs folder') : m.emus.join(', ');
      return { kind: 'row', key: 'home-move', ic: icon('folder'), warn: P.confirm === 'home-move', label: T('Move into {folder}', { folder: m.home }), value: T('Move'),
        sub: P.confirm === 'home-move' ? T('Press {button} again to move. Close any emulator first', { button: btn('a', 1) })
          : T('Moves {what} there, with every game’s playtime, favourites and artwork', { what }) + (m.why ? `. ${m.why}` : ''),
        act: async () => {
          if (P.confirm !== 'home-move') { P.confirm = 'home-move'; return renderPanel(); }
          P.confirm = null;
          const r = await work(api('/api/home/move', {}));
          if (r) { const v = { moved: (r.moved || []).join(', '), failed: (r.failed || []).join(', ') }, one = r.failed?.length === 1 && !r.failed[0].includes(','); toast(r.failed?.length ? (r.moved.length ? (one ? T('Moved {moved}. {failed} is in use by another program, so that stayed. Restart Windows, then press Move again', v) : T('Moved {moved}. {failed} are in use by another program, so that stayed. Restart Windows, then press Move again', v)) : one ? T('{failed} is in use by another program, so nothing moved. Restart Windows, then press Move again', v) : T('{failed} are in use by another program, so nothing moved. Restart Windows, then press Move again', v)) : T('Moved into {folder}', { folder: m.home }), 9000); await afterLibraryChange(); }
        } };
    })()] : []),
    ...(d.romRoot ? [{ kind: 'row', label: T('Open ROMs folder'), sub: T('Opens it in File Explorer so you can add games'), act: () => api('/api/romroot/open', {}).then(() => toast(T('Opened in File Explorer'))) }] : []),
    { kind: 'head', label: T('Other libraries') },
    ...d.libraries.map(l => removable(l.id, l.type === 'folder' ? T('Folder: {name}', { name: l.path.split(/[\\/]/).filter(Boolean).pop() || l.path }) : l.title || l.name,  // (a game or a link by its title: many can be added at once)
      l.type === 'folder' ? l.path : `${typeName[l.type]} · ${l.path} · ${Tn(l.count, '{n} game', '{n} games')}`, '/api/libraries/remove', { id: l.id })),
    ...(d.libraries.length ? [{ kind: 'note', label: T('Select a library twice to remove it (your files are not touched).') }] : []),
    { kind: 'row', label: T('+ Add a folder of PC games'), sub: T('Each subfolder becomes a game, e.g. decompiled ports or DRM-free games'), act: () => addLib('pc') },
    { kind: 'row', label: T('+ Add a ROM folder and emulator'), sub: T('Pick the ROM folder, then the emulator’s .exe'), act: () => addLib('roms') },
    { kind: 'row', label: T('+ Add a single game'), sub: T('Pick any game’s .exe'), act: () => addLib('game') },
    { kind: 'row', label: T('+ Add games from a folder of shortcuts'), sub: T('Pick a folder, then tick which of its .lnk and .url shortcuts to add'), act: addShortcuts },
    { kind: 'row', label: T('+ Add a folder'), sub: T('A tile that opens a folder in File Explorer, for apps, movies or anything you open often'), act: () => addLib('folder') },
  ];
  if (P.view === 'scores') return [
    { kind: 'row', label: T('Metacritic score'), value: onOff(d.options.showScore), sub: T('On a game’s details page and in the Store'), act: () => setOpt('showScore').then(() => { S.score = P.data.options.showScore; }) },
    ...[['scoreSteam', T('Steam reviews')], ['scoreUsers', T('User score')], ['scoreOpenCritic', T('OpenCritic score')]].map(([k, label]) =>
      ({ kind: 'row', label, value: onOff(d.options[k]), sub: T('Among the scores beside a game on the Store’s Prices page'), act: () => setOpt(k).then(() => { S[k] = P.data.options[k]; }) })),
    { kind: 'row', label: T('Back'), act: () => setView(subReturn()) },
  ];
  if (P.view === 'artwork') return [
    { kind: 'row', ic: icon('bolt'), label: T('Intro'), value: onOff(introOn()), sub: T('The short animation and sound when the frontend opens and closes'),
      act: () => { try { localStorage.setItem('fe-intro', introOn() ? 'off' : 'on'); } catch {} renderPanel(); } },
    { kind: 'row', ic: icon('wide'), label: T('Full-screen game art'), value: onOff(d.options.artBackground), sub: T('The selected game’s art fills the home screen behind the row, instead of the soft backdrop'), act: () => setOpt('artBackground').then(() => { S.artBg = P.data.options.artBackground; applyBackgroundMode(); }) },
    { kind: 'row', label: T('Review scores'), value: scoresOn === 4 ? T('All') : scoresOn ? T('{n} of {total}', { n: scoresOn, total: 4 }) : T('Off'), sub: T('Which scores show beside a game: Metacritic, Steam reviews, user score, OpenCritic'), act: () => setView('scores') },
    { kind: 'row', label: T('Find artwork & info online'), value: onOff(d.options.onlineCovers), sub: T('Covers, logos, backgrounds and descriptions for games that don’t have them'), act: () => setOpt('onlineCovers') },
    { kind: 'row', img: SGDB_LOGO, label: 'SteamGridDB', value: acc.sgdb ? T('Connected') : T('Optional'), sub: T('More artwork to choose from, animated covers and backgrounds'), act: () => acc.sgdb ? toast(T('SteamGridDB is connected')) : setView('sgdb') },
    { kind: 'note', label: lastSrc === 'key' ? T('To change one game’s art, select it and press {button} for its quick menu.', { button: btn('y') }) : T('To change one game’s art, select it and press {button} (or O) for its quick menu.', { button: btn('y') }) },
  ];
  // the devices Windows lets wake the PC: a list only, since changing them needs administrator rights
  if (P.view === 'wake') return [
    { kind: 'note', label: T('Changing which devices can wake this PC needs administrator rights, which Ultra Front End never asks for. In Device Manager, a device’s Properties › Power Management has the switch.') },
    ...(!P.wake ? [{ kind: 'note', label: T('Loading…') }] : P.wake.error ? [{ kind: 'note', warn: true, label: P.wake.error }]
      : !P.wake.devices.length ? [{ kind: 'info', label: T('No device can wake this PC') }] : P.wake.devices.map(name => ({ kind: 'info', label: name }))),
    { kind: 'row', ic: icon('settings'), label: T('Open Device Manager'), sub: T('Windows may ask for permission first'), act: () => api('/api/wake/devices', {}).then(() => toast(T('Device Manager opened')), e => toast(e.message)) },
    { kind: 'row', label: T('Back'), act: () => setView(subReturn()) },
  ];
  return [  // general
    { kind: 'head', label: T('Starting up') },
    { kind: 'row', label: T('Start with Windows'), value: (l => l === T('Don’t start with Windows') ? T('Off') : l)(STARTUP.find(s => s.mode === startupMode(d)).label),
      sub: STARTUP.find(s => s.mode === startupMode(d)).sub, steps: false, choices: STARTUP.map(s => ({ value: s.mode, label: s.label })), cur: startupMode(d), set: setStartup },
    ...autologonRows(d),
    { kind: 'head', label: T('Privacy') },
    { kind: 'row', label: T('Count me as a user'), value: onOff(!!d.options.countMe), sub: T('Once a day, tells the app’s maker that someone is using it: a random number, the app’s version, your Windows version and language. Nothing about your games or accounts. Turn it off and your count is deleted'), act: () => setOpt('countMe') },
    { kind: 'head', label: T('Power') },
    { kind: 'row', label: T('Stay awake while downloading'), value: onOff(d.options.stayAwake !== false), sub: T('The PC doesn’t go to sleep while the app downloads or installs a game, an emulator, a launcher or its own update. The screen can still turn off'), act: () => setOpt('stayAwake') },
    ...powerSettingRows(),
    // only on a PC with a battery (a handheld or a laptop)
    ...(d.battery ? [{ kind: 'row', label: T('Low battery notice'), sub: T('A message when the battery runs down to this level on battery, and again at 5%. In a game it shows as a small card over it'),
      choices: LOW_BATTERY_STEPS.map(v => ({ value: v, label: v ? `${v}%` : T('Off') })), cur: d.options.lowBattery, set: setLowBattery }] : []),
    // Instant on: when the PC wakes with no game left open, the app comes to the front, ready on the home screen
    { kind: 'row', label: T('Open after sleep'), value: onOff(d.options.wakeFront !== false), sub: T('When the PC wakes up, Ultra Front End comes to the front, ready to play (unless a game was left open)'), act: () => setOpt('wakeFront') },
    { kind: 'row', label: T('What can wake this PC'), sub: T('The devices Windows lets wake it from sleep. A controller that can wake it is switched on in Windows’ Device Manager, under the controller’s Power Management'), act: openWake },
    { kind: 'head', label: T('In a game') },
    { kind: 'row', label: T('Game sound in Quick Access'), value: onOff(d.options.menuSound), sub: T('On: the game stays active while Quick Access is open over it, so its sound carries on, played more quietly; the game also still reads the controller. Off: the game is set aside, so it ignores the controller, but many games go silent'), act: () => setOpt('menuSound') },
    { kind: 'row', label: T('Do not disturb while playing'), value: onOff(d.options.dndWhilePlaying), sub: T('Windows’ notification pop-ups stay hidden while a game is running, and come back after'), act: () => setOpt('dndWhilePlaying') },
    { kind: 'row', ic: icon('pad'), label: T('Keep games on screen'), value: onOff(d.options.keepOnScreen),
      sub: T('Games that minimize when the in-game menu opens are asked to stay on screen, so the menu opens without the game pausing. Steam games pick this up after Steam restarts. Games in true fullscreen may still minimize: set them to borderless window in their own settings'),
      act: () => setOpt('keepOnScreen') },
    { kind: 'row', ic: icon('pad'), label: T('Open with the Xbox button'), value: onOff(d.options.guideOpens), sub: T('The Xbox button on a controller opens Ultra Front End, or brings it to the front; so does holding View + Start, which also works through Steam (Steam keeps the Xbox and Steam buttons for itself while it runs). A Steam Controller’s Steam button does it with a double-press or a hold. In a game, they open the overlay.'), act: () => setOpt('guideOpens') },
    ...(d.steamDetected ? [{ kind: 'row', ic: icon('pad'), label: T('Steam’s own overlay'), sub: T('In games Steam starts, Steam shows its own overlay on the Steam and Xbox buttons, and only Steam can switch that off. This opens Steam’s In Game settings: turn off “Enable the Steam Overlay while in-game” and the buttons open Quick Access alone'),
      act: () => api('/api/windows/open', { what: 'steamoverlay' }).then(() => toast(T('Opened Steam’s settings')), e => toast(e.message)) }] : []),
    { kind: 'head', label: T('Library') },
    { kind: 'row', label: T('Installed Steam games'), value: d.steamDetected ? onOff(d.options.steamLocal) : T('Steam not found'),
      sub: !d.steamDetected ? '' : d.options.steamLocal ? T('{n} found on this PC', { n: d.localSteamCount }) : T('Off: your installed Steam games are hidden'), act: () => d.steamDetected && setOpt('steamLocal') },
    { kind: 'row', label: T('Show games that aren’t installed'), value: onOff(d.options.showUninstalled),
      sub: acc.steam || acc.epic ? T('Owned games from your accounts') : T('Owned games from connected accounts (none connected)'), act: () => setOpt('showUninstalled') },
    { kind: 'row', label: T('Show a game once when you own it on several stores'), value: onOff(d.options.groupCopies),
      sub: T('A game from two stores (Steam and Epic, say) is one tile; its menu has Play from to choose the store'), act: () => setOpt('groupCopies') },
    { kind: 'row', label: T('Rescan everything'), sub: T('Look for new games in every library and account'), act: () => work(api('/api/rescan', {}), T('Library updated')) },
    { kind: 'head', label: T('Look and sound') },
    // the language: left and right pick one (shown in the row), A lists them, and choosing from the list switches to it (the page starts again in it); kept with this screen's settings
    { kind: 'row', key: 'lang', ic: icon('globe'), label: T('Language'), value: LANGS.find(l => l[0] === (P.lang || LANG))?.[1] || LANG, sub: T('Press left or right, or {button}, to choose', { button: btn('a') }),
      wrap: true, choices: LANGS.map(([value, label]) => ({ value, label })), cur: P.lang || LANG, peek: v => { P.lang = v; tick(760, .05); renderPanel(); }, set: v => v === LANG ? (P.lang = null, renderPanel()) : setLang(v) },
    ...(API ? [{ kind: 'row', key: 'lang-more', ic: icon('download'), label: T('More languages'), sub: T('Download the app in another language'), act: langPacksOpen }] : []),
    { kind: 'row', label: T('UI scale'), value: `${Math.round(uiScale() * 100)}%`, sub: T('Press left or right to make everything bigger or smaller'), bar: (uiScale() - SCALE.min) / (SCALE.max - SCALE.min) * 100,
      choices: UI_SCALES.map(v => ({ value: v, label: `${Math.round(v * 100)}%` })), cur: Math.round(uiScale() * 100) / 100, set: setUiScale },
    { kind: 'row', ic: `<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8" fill="var(--accent)"/></svg>`, label: T('Accent colour'), sub: T('Press left or right, or {button}, to change the colour of the highlight', { button: btn('a') }),
      wrap: true, choices: ACCENTS.map(([value, label]) => ({ value, label })), cur: accentId(), set: setAccent },
    { kind: 'row', label: T('Dim when idle'), sub: T('Fades the screen to black while nothing is touched, to protect an OLED TV. Any input wakes it'),
      choices: DIM_STEPS.map(v => ({ value: v, label: v ? Tn(v, '{n} minute', '{n} minutes') : T('Off') })), cur: dimMinutes(), set: setDim },
    { kind: 'row', label: T('Platform icons'), value: onOff(S.tabIcons !== false), sub: T('Logos next to All Games, PC, PlayStation, Xbox, Switch… in the bottom bar'), act: () => { S.tabIcons = S.tabIcons === false; save(); renderTabs(); renderPanel(); } },
    { kind: 'row', key: 'toast-at', ic: icon('bell'), label: T('Notification position'), cur: toastAt(), sub: T('Where the app’s own messages show'),
      choices: TOAST_PLACES().map(([value, label]) => ({ value, label })), set: v => { S.toastAt = v; save(); renderPanel(); toast(T('Notifications show here'), 2500); } },
    { kind: 'row', label: T('Status icons by the clock'), value: onOff(S.statusIcons !== false), sub: T('Small icons for downloads, Do not disturb, controllers, the network and the battery'), act: () => { S.statusIcons = S.statusIcons === false; save(); if (S.statusIcons !== false) pollStatus(); statusIcons(); renderPanel(); } },
    { kind: 'row', label: T('Game name at the top'), value: onOff(S.gameName !== false), sub: T('The highlighted game’s name over the covers, with the line under it'), act: () => { S.gameName = S.gameName === false; save(); applyGameName(); renderPanel(); } },
    { kind: 'row', label: T('Store badge on covers'), value: onOff(S.storeBadge === true), sub: T('The store’s or console’s logo in the corner of each cover'), act: () => { S.storeBadge = S.storeBadge !== true; save(); buildRow(false); refreshPages(); renderPanel(); } },
    // one row for the menu sounds, as in Quick Access's mixer: left and right set the volume, A switches them off and on
    { kind: 'row', label: T('UI sounds'), value: S.sound ? `${S.uiVolume ?? 60}` : T('Off'), sub: T('Press left or right to change the volume, {button} to switch them off or on', { button: btn('a') }), bar: S.sound ? S.uiVolume ?? 60 : 0,
      adjust: dx => setUiVolume(dx * 10), act: () => { S.sound = !S.sound; save(); if (S.sound) tick(760, .08); renderPanel(); } },
    ...saveSettingRows(),
    ...(d.extras?.perf?.available || d.extras?.recorder?.available ? [{ kind: 'head', label: T('Extras') }, ...recorderRows(d), ...extraRows(d), ...((d.queue?.jobs || []).some(j => j.state !== 'ready') ? [downloadsRow(d)] : [])] : []),
    { kind: 'head', label: T('Experimental') },
    { kind: 'row', key: 'homeapp', ic: icon('wide'), label: T('Windows full-screen mode home app'), value: HA.s?.registered ? T('Added') : '',
      sub: T('Offer Ultra Front End as the home app of Windows’ full-screen gaming mode. Not supported by Microsoft; needs Developer Mode'), act: () => { HA.s = null; HA.error = ''; setView('homeapp'); } },
    ...d.errors.map(e => ({ kind: 'note', warn: true, label: e })),
  ];
}
// ---------- Settings › General › Windows full-screen mode home app (experimental) ----------
// What the helper reads from Windows (server.py home_app_view: reading changes nothing), and Add / Remove, each pressed
// twice. Developer Mode is only ever turned on by the person, in Windows' own settings. A failure shows Windows' message.
const HA = { s: null, loading: false, busy: '', error: '' };
function homeAppLoad() {
  if (HA.loading) return;
  HA.loading = true;
  api('/api/homeapp').then(s => { HA.s = s; }, e => { HA.error = e.message; })
    .finally(() => { HA.loading = false; if (P.open && P.view === 'homeapp') renderPanel(); });
}
async function homeAppDo(action) {
  HA.busy = action; HA.error = ''; P.confirm = null; renderPanel();
  try {
    HA.s = await api('/api/homeapp', { action });
    if (action === 'install') P.focusKey = 'ha-fs';  // the next step: choosing it in Windows' settings
    toast(action === 'install' ? T('Added. Now open full-screen settings and choose Ultra Front End under “Choose home app”') : T('The home app is removed'), 6000);
  } catch (e) { HA.error = e.message; }
  finally { HA.busy = ''; if (P.open && P.view === 'homeapp') renderPanel(); }
}
function homeAppRows() {
  const back = { kind: 'row', key: 'ha-back', ic: icon('back'), label: T('Back'), act: () => setView(subReturn()) };
  const about = [
    { kind: 'note', warn: true, label: T('Experimental, and not supported by Microsoft. It works only on PCs where Windows offers its full-screen gaming mode with a “Choose home app” setting, and a Windows update can stop it working at any time.') },
    { kind: 'note', label: T('It needs Developer Mode, a Windows security setting: with it on, any app package can be installed on this PC without the Microsoft Store’s checks. Windows needs it on to add the home app, and may stop opening the home app if it’s turned off again. Ultra Front End never turns it on for you, and needs no administrator rights for this.') },
  ];
  if (!API) return [...about, back];
  const s = HA.s;
  if (!s) {
    if (!HA.error) homeAppLoad();
    return [...about, HA.error ? { kind: 'note', warn: true, label: HA.error } : { kind: 'note', label: T('Checking…') }, back];
  }
  const yes = ok => ok ? '✓' : '✗', busy = HA.busy;
  const rows = [...about,
    { kind: 'head', label: T('Checklist') },
    { kind: 'info', label: T('Windows build {build}', { build: s.build }), value: yes(s.buildOk), sub: s.buildOk ? T('Windows 11 24H2 (build 26100) or newer') : T('Needs Windows 11 24H2 (build 26100) or newer') },
    { kind: 'info', label: T('Developer Mode'), value: s.devMode ? T('On') : T('Off'), sub: s.devMode ? T('Turned on in Windows’ settings') : T('Turn it on yourself in Windows’ settings, below, if you accept what it allows') },
    { kind: 'info', label: T('Full-screen mode’s home app setting'), value: s.settingSeen ? T('Seems available') : T('Not seen'),
      sub: s.chosen ? T('Ultra Front End is the chosen home app') : s.settingSeen ? T('Windows keeps a home app choice for your account. Open full-screen settings to be sure “Choose home app” is there') : T('No home app choice found for your account. Windows may not offer the full-screen mode on this PC: open full-screen settings to check') },
    { kind: 'info', label: T('Ultra Front End home app'), value: s.registered ? T('Added') : T('Not added'), sub: s.registered ? T('Added for your Windows account') : T('Nothing is installed until you press Add') },
    { kind: 'head', label: T('Windows settings') },
    { kind: 'row', key: 'ha-dev', ic: icon('settings'), label: T('Open Windows developer settings'), sub: T('Where you can turn Developer Mode on or off yourself. Come back and choose Check again after'),
      act: () => api('/api/homeapp', { action: 'devsettings' }).then(() => toast(T('Opened Windows settings')), e => toast(e.message)) },
    { kind: 'row', key: 'ha-fs', ic: icon('wide'), label: T('Open full-screen settings'), sub: s.registered ? T('Choose Ultra Front End under “Choose home app”') : T('Windows’ full-screen gaming mode page, to see whether it offers “Choose home app”'),
      act: () => api('/api/homeapp', { action: 'fullscreen' }).then(() => toast(T('Opened Windows settings')), e => toast(e.message)) },
    { kind: 'row', key: 'ha-check', ic: icon('bolt'), label: T('Check again'), sub: T('Reads the checklist from Windows again'), act: () => { HA.s = null; HA.error = ''; renderPanel(); } },
    { kind: 'head', label: T('Home app') },
    ...(HA.error || s.error ? [{ kind: 'note', warn: true, label: HA.error || s.error }] : []),  // (Windows' own words, beside the button)
  ];
  if (!s.registered) {
    const sure = P.confirm === 'ha-add';
    rows.push({ kind: 'row', key: 'ha-add', ic: icon('wide'), primary: s.ready && !busy, warn: sure, label: busy === 'install' ? T('Adding…') : T('Add Ultra Front End as a home app'),
      value: s.ready ? '' : T('Not ready'), sub: !s.ready ? s.blockers.join('. ') : sure ? T('Press {button} again to add it', { button: btn('a', 1) }) : T('Registers a small app package for your Windows account. It only opens Ultra Front End'),
      act: () => busy ? null : !s.ready ? toast(s.blockers[0] || T('Not ready'), 4000) : sure ? homeAppDo('install') : (P.confirm = 'ha-add', renderPanel()) });
  }
  if (s.registered || s.leftovers) {
    const sure = P.confirm === 'ha-rm';
    rows.push({ kind: 'row', key: 'ha-rm', warn: sure, label: busy === 'remove' ? T('Removing…') : T('Remove the home app'),
      sub: s.inside ? T('Ultra Front End was started by the full-screen mode, so removing the home app now would close it. Open Ultra Front End from the Start menu or desktop and remove it there')
        : sure ? T('Press {button} again to remove', { button: btn('a', 1) }) : T('Removes the package from Windows and deletes its files. Developer Mode stays as you set it'),
      act: () => busy ? null : s.inside ? toast(T('Open Ultra Front End from the Start menu or desktop to remove it'), 4000) : sure ? homeAppDo('remove') : (P.confirm = 'ha-rm', renderPanel()) });
  }
  if (s.elsewhere) rows.push({ kind: 'note', label: T('The home app opens another copy of Ultra Front End. Remove it and add it again from this one to change that.') });
  rows.push(back);
  return rows;
}
const val = id => $(`#panel input[data-id="${id}"]`)?.value || '';
// ---------- extras: optional tools that install through the emulator queue (Settings › General and the setup guide) ----------
const PM_RIGHTS = { ready: T('Ready'), signout: T('Sign out and back in to finish'), needed: T('Needs permission') };
// Game launchers (Steam, Epic, EA app, Ubisoft Connect, GOG Galaxy, Battle.net, Rockstar): installed through the same queue
// as the emulators when they're missing, from the setup guide's Accounts step and Settings › Accounts.
const LAUNCHER_LOGO = { steam: 'steam', epic: 'epicgames', ea: 'ea', ubisoft: 'ubisoft', gog: 'gogdotcom', battlenet: 'battledotnet', rockstar: 'rockstargames' };
function launcherRows(d, setup) {
  const list = (d.launchers || []).filter(macService);
  if (!list.length) return [];
  const missing = list.filter(l => !l.installed);
  const install = l => l.job && ['waiting', 'installing'].includes(l.job.state) ? toast(T('It’s on its way'), 2500)
    : work(api('/api/launchers/install', { id: l.id })).then(r => { if (r) { toast(T('Installing {name}…', { name: l.name }), 3000); watchQueue(); } });
  return [
    { kind: 'head', label: T('Game launchers') },
    { kind: 'note', label: missing.length ? setup ? T('Don’t have one you use? Press {button} to install it from its maker. Their games then show up here by themselves.', { button: btn('a') }) : T('Press {button} to install it from its maker. Their games then show up here by themselves.', { button: btn('a') })
      : T('Every launcher is installed.') },
    ...list.map(l => {
      const job = !l.installed && l.job && l.job.state !== 'ready' ? l.job : null;
      return { kind: 'row', key: 'launcher-' + l.id, logo: LAUNCHER_LOGO[l.id], label: l.name,
        value: l.installed ? T('✓ Installed') : job ? (job.state === 'failed' ? T('Try again') : jobValue(job)) : T('Install'),
        sub: l.installed ? '' : job?.state === 'failed' ? T('Install failed: {error}', { error: job.error }) : job?.state === 'installing' && job.stage ? progressText(job)
          : job ? T('Waiting to install') : T('Not installed on this PC'),
        ...jobBar({ job }), act: () => l.installed ? toast(T('{name} is installed', { name: l.name }), 2000) : install(l) };
    }),
  ];
}
// Video recording: the app's own copy of FFmpeg, fetched into its data folder. Screenshots need nothing extra.
function recorderRows(d, setup) {
  const rec = d.extras?.recorder;
  if (!rec?.available) return [];
  const job = rec.job && rec.job.state !== 'ready' ? rec.job : null, what = T('Record gameplay with sound from the in-game menu');
  const install = () => job && job.state !== 'failed' ? toast(T('It’s on its way'), 2500)
    : work(api('/api/extras/install', { name: 'recorder' })).then(r => { if (r) { toast(T('Setting up video recording…'), 3000); watchQueue(); } });
  if (!rec.installed) return [{ kind: 'row', key: 'rec', ic: icon('album'), label: T('Video recording'),
    value: job ? (job.state === 'failed' ? T('Try again') : jobValue(job)) : setup ? '' : T('Set up'),
    sub: job?.state === 'failed' ? T('Couldn’t set it up: {error}', { error: job.error }) : job?.state === 'installing' && job.stage ? progressText(job) : job ? T('Downloading FFmpeg (about 80 MB, once)…')
      : setup ? T('Record clips of your games from the in-game menu. A one-time download of about 80 MB') : T('{what}. Downloads FFmpeg (about 80 MB, once)', { what }),
    ...jobBar({ job }), act: install }];
  const rm = P.confirm === 'rec-rm';
  return [
    { kind: 'row', key: 'rec', ic: icon('album'), label: T('Video recording'), value: setup ? '✓' : T('Ready'),
      sub: T('Record video and take screenshots from the in-game menu; they appear in the Album'), act: () => toast(T('Ready: use Record video in the in-game menu'), 3000) },
    // Instant replay: the last moments of a game kept while it runs; View + Y (or the in-game menu) saves them
    ...(setup ? [] : [{ kind: 'row', key: 'replay', ic: icon('record'), label: T('Instant replay'),
      value: d.options?.replay ? T('{n} seconds', { n: d.options.replay }) : T('Off'),
      sub: !d.options?.replayOk ? T('Needs a graphics card that can record video (NVIDIA, AMD or Intel)')
        : d.options?.replay ? T('Keeps the last {n} seconds while you play. {view} + {y} saves them to the Album', { n: d.options.replay, view: btn('view', 0, 1, 1), y: btn('y', 0, 1, 1) })
        : T('Keep the last moments of every game, ready to save with {view} + {y}. Select to change', { view: btn('view', 0, 1, 1), y: btn('y', 0, 1, 1) }),
      act: () => d.options?.replayOk ? replayStep() : toast(T('Needs a graphics card that can record video (NVIDIA, AMD or Intel)'), 3500) }]),
    ...(setup ? [] : [{ kind: 'row', key: 'rec-rm', warn: rm, label: T('Remove video recording'), sub: rm ? T('Press {button} again to remove', { button: btn('a', 1) }) : T('Deletes FFmpeg from the data folder (your videos stay)'),
      act: () => rm ? work(api('/api/extras/remove', { name: 'recorder' }), T('Video recording removed')) : (P.confirm = 'rec-rm', renderPanel()) }]),
  ];
}
async function replayStep() {
  const steps = [0, 15, 30, 60], now = P.data?.options?.replay || 0, next = steps[(steps.indexOf(now) + 1) % steps.length];
  try { P.data = { ...P.data, ...(await api('/api/options', { replay: next })) }; } catch (e) { return toast(e.message); }
  tick(760, .05); renderPanel();
}
function extraRows(d, setup) {  // the performance overlay: the app's own, it only needs Windows' permission to read frame times
  const pm = d.extras?.perf;
  if (!pm?.available) return [];
  const modes = { off: T('Off'), compact: T('Compact'), bar: T('Bar'), detailed: T('Detailed') };
  return [
    { kind: 'row', key: 'pm', ic: icon('bolt'), label: T('Performance overlay'),
      value: setup && pm.rights === 'ready' ? '✓' : PM_RIGHTS[pm.rights], sub: { ready: T('Ready to show in games'), signout: T('Windows gives you the permission at your next sign-in'),
        needed: T('The performance overlay needs Windows’ permission to read frame times') }[pm.rights], act: () => pm.rights === 'needed' ? allowPerf() : toast(PM_RIGHTS[pm.rights], 3000) },
    ...(setup || !pm.mode ? [] : [{ kind: 'row', key: 'pm-mode', label: T('Show in games'), value: modes[pm.mode] || pm.mode[0].toUpperCase() + pm.mode.slice(1),
      sub: T('Off, Compact (FPS), Bar (one line along the edge of the screen) or Detailed (every figure). Press {button} to change', { button: btn('a') }), steps: false,
      choices: Object.entries(modes).map(([value, label]) => ({ value, label })), cur: pm.mode,
      set: v => api('/api/hud', { mode: v }).then(r => { pm.mode = r.mode; renderPanel(); }).catch(e => toast(e.message)) }]),
    ...(setup || !pm.mode || pm.mode === 'off' ? [] : [{ kind: 'row', key: 'pm-place', label: T('Position'), sub: T('Where on the screen the overlay goes'), steps: false,
      value: Object.fromEntries(HUD_PLACES())[hudPlace(pm)], choices: HUD_PLACES().map(([value, label]) => ({ value, label })), cur: hudPlace(pm),
      set: v => api('/api/hud', { place: v }).then(r => { pm.place = r.place; renderPanel(); }).catch(e => toast(e.message)) }]),
    ...(setup || !pm.mode ? [] : [{ kind: 'row', key: 'pm-app', label: T('Show in Ultra Front End too'), value: onOff(d.options.hudInApp), act: () => setOpt('hudInApp'),
      sub: T('The overlay also shows over the app itself, not only over games') }]),
    ...(pm.rights === 'needed' ? [{ kind: 'row', key: 'pm-allow', label: T('Give permission'), value: T('Allow'), act: allowPerf,
      sub: T('Adds you to Windows’ Performance Log Users group. Windows asks first, then you sign out and back in') }] : []),
  ];
}
async function allowPerf() {
  toast(T('Answer Windows’ prompt to give permission…'), 4000);
  const r = await work(api('/api/extras/permission', { name: 'perf' }));
  const now = r?.extras?.perf?.rights;
  if (now && now !== 'needed') toast(now === 'ready' ? T('Ready') : T('Done. Sign out of Windows and back in to finish.'), 6000);
}
// ---------- systems (Settings › Systems and the setup guide) ----------
const sysLogo = name => PLATFORM_LOGO[name] ? { logo: PLATFORM_LOGO[name] } : { ic: icon('pad') };
const jobValue = j => j.state === 'installing' && j.progress != null ? `${Math.floor(j.progress)}%` : ({ waiting: T('Waiting'), installing: T('Installing…'), failed: T('Failed'), ready: T('Ready') })[j.state];
// An emulator install for this system: waiting its turn, installing (how far it's got), or failed (and why)
function jobText(p) {
  const j = p.job;
  if (!j || p.emulator) return '';
  return { waiting: T('Waiting to install'), installing: j.stage ? progressText(j) : T('Installing {name}…', { name: p.install || p.recommended }), failed: T('Install failed: {error}', { error: j.error }), ready: '' }[j.state];
}
// "Downloading 34% · 12 of 35 MB", or the stage alone while there's no telling how far it's got
const mb = n => { const v = n / 1048576; return v < 10 ? fixed(v, 1).replace(/[.,]0$/, '') : Math.round(v); };
function progressText(j) {
  if (j.progress == null) return `${Tv(j.stage)}…`;
  return `${Tv(j.stage)} ${Math.floor(j.progress)}%${j.total ? ' · ' + T('{done} of {total} MB', { done: mb(j.done || 0), total: mb(j.total) }) : ''}`;
}
// While a job installs, its rows get a bar: how far, or a short sliding bar while that isn't known. Nothing otherwise.
const jobBar = p => p.job?.state === 'installing' && !p.emulator ? { bar: p.job.progress ?? 'busy' } : {};
// The setup guide's systems step: which install of how many, and how far the current one is ("Installing 2 of 5 · ares 34%")
function queueLine(q) {
  const batch = (q?.jobs || []).filter(j => j.id >= (q.batch || 0)), now = batch.find(j => j.state === 'installing');
  if (!q?.busy || !now) return [];
  const n = batch.filter(j => ['ready', 'failed'].includes(j.state)).length + 1;
  return [{ kind: 'info', key: 'pick-progress', label: T('Installing {n} of {total} · {name}', { n, total: batch.length, name: now.emulator }) + (now.progress != null ? ` ${Math.floor(now.progress)}%` : ''),
    sub: now.stage ? progressText(now) : T('Starting…'), bar: now.progress ?? 'busy' }];
}
// Rows under a heading per maker, in the helper's order
function groupRows(list, row) {
  const out = [];
  list.forEach((p, i) => { if (p.group !== list[i - 1]?.group) out.push({ kind: 'head', label: Tv(p.group) }); out.push(row(p)); });
  return out;
}
// While emulators install, the open system pages follow along
let queueTimer = 0;
const QUEUE_VIEWS = ['systems', 'system', 'add-system', 'downloads', 'setup-systems', 'general', 'setup-extras', 'accounts', 'setup-accounts'];
const followQueue = () => { if (QUEUE_VIEWS.includes(P.view) && P.data?.queue?.busy) watchQueue(); };  // however the page was reached
const queueStates = q => (q?.jobs || []).map(j => `${j.id}:${j.state}`).join();
function watchQueue() {
  if (queueTimer) return;
  const step = async () => {
    let q;
    try { q = await api('/api/systems/queue'); } catch { q = null; }
    const showing = P.open && QUEUE_VIEWS.includes(P.view);
    if (showing && !P.working && q && P.data) {
      if (queueStates(q) !== queueStates(P.data.queue)) {  // one started, finished or failed: the rows change too
        try { P.data = await api('/api/settings'); } catch {}
      } else {  // only how far it's got: onto the jobs already shown
        const byId = Object.fromEntries(q.jobs.map(j => [j.id, j]));
        P.data.queue = q;
        (P.data.platforms || []).map(p => p.job).forEach(j => { if (j && byId[j.id]) Object.assign(j, byId[j.id]); });
      }
      renderPanel();
    }
    queueTimer = q?.busy && P.open ? setTimeout(step, 500) : 0;
  };
  queueTimer = setTimeout(step, 500);
}
// Game menu (Y / O / right-click on a cover).
async function openGame(g, view) {
  if (!g) return;
  if (!API) return toast(T('Start the frontend with Start Frontend.bat to change artwork'));
  P.open = true; P.game = g; P.view = 'game'; P.focus = 0; P.confirm = null;
  document.body.classList.add('panel-open');
  tick(640, .06);
  try { P.data = await api('/api/settings'); } catch (e) { toast(e.message); }
  if (!P.open || P.game !== g) return;  // closed (or opened for another game) while it loaded
  if (view === 'cover' || view === 'hero' || view === 'logo') return artOrConnect(view);
  renderPanel();
}
async function changeAppLocation(g, reset = false) {
  const path = reset ? undefined : await pickProgram(T('Choose the game or launcher program')); if (path === null) return;
  const r = await work(api('/api/game/app-location', { id: g.id, reset, path }));
  if (!r || r.cancelled) return;
  if (P.open) P.game = LIB.find(game => game.id === g.id) || g;
  renderPanel();
  if (D.open) refreshDetails();
  toast(reset ? T('Default app location restored') : T('App location updated'));
}
// Emulated games also get libretro's box art and screens, so their picker works without SteamGridDB.
// Spotify's sign-in page opens in the browser; this waits for it to come back (the browser lands on the app's own address)
async function spotifyConnect(client) {
  try { await api('/api/accounts/spotify', { client }); } catch (e) { return toast(e.message); }
  toast(T('Finish signing in to Spotify in your browser'), 4000);
  clearInterval(spotifyConnect.t); let n = 0;
  spotifyConnect.t = setInterval(async () => {
    if (++n > 90) return clearInterval(spotifyConnect.t);
    let d; try { d = await api('/api/settings'); } catch { return; }
    if (!d.accounts?.spotify || d.accounts.spotify.status) return;
    clearInterval(spotifyConnect.t); P.data = d; toast(T('Spotify connected'), 2500);
    if (P.view === 'spotify') panelBack(); else renderPanel();
  }, 2000);
}
function artOrConnect(kind) { P.artKind = kind; P.data?.accounts?.sgdb || (P.artKind !== 'logo' && P.game?.source === 'Emulators') ? openArt(kind) : setView('sgdb'); }
function openArt(kind = 'cover') { P.artKind = kind; P.view = 'art'; P.art = { loading: true, games: [], grids: [], current: null }; P.focus = 0; renderPanel(); loadArt({}); }
async function chooseArt(url) {
  const id = P.game.id;
  const r = await work(api('/api/art/set', { id, url, kind: P.artKind }), P.artKind === 'logo' ? T('Logo updated') : P.artKind === 'hero' ? T('Background updated') : T('Cover updated'));
  if (r) { forgetArt(id); closePanel(); refreshDetails(); }
}
async function resetArt(g, kind) {
  await work(api('/api/art/reset', { id: g.id, kind }), kind === 'logo' ? T('Logo reset') : kind === 'hero' ? T('Background reset') : T('Cover reset'));
  forgetArt(g.id); closePanel(); refreshDetails();
}
// New art for a game: drop what this page looked up for it before (its background, its details and logo). Kept, the home
// background, the launch screen and the details screen went on showing the old art until the frontend restarted.
function forgetArt(id) {
  delete HERO_CACHE[id]; delete HERO_DONE[id]; delete HERO_ANIM[id]; delete DCACHE[id];
  if (game()?.id === id) { bgShown = null; scheduleBackground(game(), 0); }
}
async function loadArt(params) {
  P.art = { ...P.art, loading: true, query: params.query || P.art.query }; renderPanel();
  try { P.art = { ...(await api('/api/art/options', { id: P.game.id, kind: P.artKind, ...params })), query: params.query || P.art.query, loading: false }; }
  catch (e) { toast(e.message, 4000); P.art = { ...P.art, loading: false }; }
  P.focus = 0; renderPanel();
}
function setView(v) {
  if (SUB_VIEW[v] && !SUB_VIEW[P.view]) P.returnTo = P.view;  // remember where a sub-page was opened from
  P.lastFocus = { ...P.lastFocus, [P.view]: P.focus };  // and which row, to land on it again on the way back
  // every emulator (and every service) shares one view, and none has a page of its own to come back from: always the top
  if (v === 'systems' && P.view === 'system') P.focusKey = 'sys-' + P.system;  // rows may have come or gone above it since
  P.view = v; P.focus = v === 'system' || v === 'service' ? 0 : P.lastFocus[v] ?? 0; P.confirm = null; P.tzRegion = null; renderPanel();
  followQueue();
}
// The time zone picker (Settings, and the setup guide) in two steps: Automatic and the regions, then the places in the
// chosen one. B goes back from a region to the regions (see panelBack).
// The time zone regions' names (the zones' own first part), shown in the page's language
const TZ_REGION = { Africa: T('Africa'), America: T('America'), Antarctica: T('Antarctica'), Arctic: T('Arctic'), Asia: T('Asia'), Atlantic: T('Atlantic'), Australia: T('Australia'), Europe: T('Europe'), Indian: T('Indian'), Pacific: T('Pacific') };
const zonesOf = region => (ZONES[region] || []).slice().sort((a, b) => zoneName(a).localeCompare(zoneName(b)));
function zoneRows(cur = 'auto', pick) {
  const row = (z, sub) => ({ kind: 'row', key: 'tz-' + z, label: zoneName(z), sub, value: `${cur === z ? '✓  ' : ''}${timeIn(z)}`, act: () => pick(z) });
  if (!ZONES[P.tzRegion]) return [row('auto', T('Follows this PC’s setting')),
    ...Object.keys(ZONES).sort().map(g => ({ kind: 'row', key: 'tz-' + g, label: TZ_REGION[g] || g.replace(/_/g, ' '), sub: T('{n} places', { n: ZONES[g].length }), value: cur.startsWith(g + '/') ? `✓  ${zoneName(cur)}` : '',
      act: () => { P.tzRegion = g; P.focusKey = 'tz-' + (zonesOf(g).includes(cur) ? cur : zonesOf(g)[0]); renderPanel(); } }))];  // (lands on your zone)
  return [{ kind: 'row', key: 'tz-regions', label: T('All regions'), sub: TZ_REGION[P.tzRegion] || P.tzRegion.replace(/_/g, ' '), act: tzRegions },
    ...zonesOf(P.tzRegion).map(z => row(z, z.split('/').slice(1, -1).join(' ').replace(/_/g, ' ')))];
}
function tzRegions() { P.focusKey = 'tz-' + P.tzRegion; P.tzRegion = null; renderPanel(); }
async function pickAvatar(id) {
  await saveProfile({ avatar: id });
  if (P.data) P.data.profile = PROFILE;
  setView(subReturn());
}
async function chooseRomRoot(useDefault) {
  const path = useDefault === true ? undefined : await pickPath('dir', T('Choose your ROMs folder'), null, null, T('A folder for each console goes inside it')); if (path === null) return;
  if (useDefault !== true && path === undefined) toast(T('Choose or create a folder in the window that just opened…'), 4000);
  const r = await work(api(useDefault === true ? '/api/romroot/default' : '/api/romroot/choose', { path }));
  if (!r || r.cancelled) return;
  const has = (r.platforms || []).filter(p => p.count), n = has.reduce((s, p) => s + p.count, 0), emus = r.found ? Tn(r.found, '{n} emulator', '{n} emulators') : '';
  toast(n ? (emus ? Tn(n, 'Found {n} game for {systems} and {emulators}', 'Found {n} games for {systems} and {emulators}', { systems: has.map(p => p.name).join(', '), emulators: emus }) : Tn(n, 'Found {n} game for {systems}', 'Found {n} games for {systems}', { systems: has.map(p => p.name).join(', ') }))
    : (r.made ? T('ROMs folder ready: made {n} console folders. Drop games into the console folders', { n: r.made }) : T('ROMs folder ready. Drop games into the console folders')) + (emus ? '. ' + T('Found {emulators}', { emulators: emus }) : ''), 5000);
}

// ---------- folder and file picker ----------
// The helper's own file dialogs can't be driven with a controller, so choosing a folder or a file lists them in the panel
// instead: A opens a folder or picks a file, B goes up a level (and leaves from the first list). Only the path comes back; the
// helper checks it as it checked the dialog's answer. pickPath gives that path, or null when cancelled.
function pickPath(kind, title, exts, ic, hint) {
  return new Promise(resolve => {
    P.br?.resolve(null);
    P.br = { kind, title, exts, ic, hint, resolve, back: P.focus, path: '', dirs: [], files: [], problem: null };
    brOpen('');
  });
}
// A program: the list shows .exe files
const pickProgram = title => pickPath('file', title, ['.exe'], 'pad');
// The paths a library needs: a folder, a program, or a folder and an emulator; null if cancelled
async function libPaths(kind) {
  const dir = { pc: T('Choose a folder of PC games'), roms: T('Choose a folder of ROMs for one system'), folder: T('Choose a folder to open from the home screen') }[kind];
  const path = dir ? await pickPath('dir', dir, null, null, kind === 'pc' ? T('Each subfolder becomes a game') : '') : await pickProgram(T('Choose the game’s program'));
  if (path === null) return null;
  if (kind !== 'roms') return { path };
  const emulator = await pickProgram(T('Choose the emulator that plays these games'));
  return emulator === null ? null : { path, emulator };
}
async function brOpen(path, from) {
  const b = P.br;
  try {
    const r = await api('/api/browse', { path, exts: b.exts });
    if (P.br !== b) return;
    Object.assign(b, { problem: null }, r);
  } catch (e) { return toast(e.message, 4000); }
  P.focus = 0; P.focusKey = from ? 'br-' + from : null; P.side = false; P.confirm = null; renderPanel();
}
function brDone(path) {
  const b = P.br; if (!b) return;
  P.br = null; P.focus = b.back; P.focusKey = null; tick(path ? 880 : 520, .06); renderPanel();
  b.resolve(path);
}
function brUp() {
  const b = P.br;
  if (b.parent == null) return brDone(null);  // on the first list
  brOpen(b.parent, b.path);
}
// New folder (when picking a folder): asks for a name on the on-screen keyboard, the helper makes it inside this folder, and the list moves into it
function brNewFolder() {
  const b = P.br, parent = b.path;
  openSearch(null, async name => {
    name = name.trim(); if (!name) return;
    try { const r = await api('/api/browse/mkdir', { path: parent, name }); if (P.br === b) brOpen(r.path); }
    catch (e) { toast(e.message, 4000); }
  }, { id: 'newfolder', label: T('Name of the new folder'), max: 100 });
}
function brItems() {
  const b = P.br, folder = f => ({ kind: 'row', key: 'br-' + f.path, ic: icon('folder'), label: f.name, act: () => brOpen(f.path) });
  return [
    { kind: 'note', label: b.path || (b.hint ? T('Choose where it is. {hint}', { hint: b.hint }) : T('Choose where it is')) },
    ...(b.problem ? [{ kind: 'note', warn: true, label: b.problem }] : []),
    ...(b.kind === 'dir' && b.path ? [{ kind: 'row', key: 'br-here', ic: icon('folder'), label: T('Choose this folder'), primary: true, act: () => brDone(b.path) },
      { kind: 'row', key: 'br-new', ic: icon('folder'), label: T('New folder'), act: brNewFolder }] : []),
    ...(b.parent != null ? [{ kind: 'row', key: 'br-up', ic: icon('back'), label: T('Up one level'), act: brUp }] : []),
    ...b.dirs.map(folder),
    ...b.files.map(f => ({ kind: 'row', key: 'br-' + f.path, ic: icon(b.ic || 'image'), label: f.name, act: () => brDone(f.path) })),
    ...(!b.dirs.length && !b.files.length && b.path ? [{ kind: 'note', label: b.kind === 'dir' ? T('No folders in here') : T('No folders or matching files in here') }] : []),
    { kind: 'row', key: 'br-cancel', label: T('Cancel'), act: () => brDone(null) },
  ];
}

// ---------- back up and restore settings (Settings › About) ----------
// A backup is one zip in a folder you choose. Sign-ins are in it only when asked. A restore shows what the file holds and
// asks twice, then the page starts again (the helper keeps what was replaced, so the last restore can be undone).
const BK = { accounts: false, loaded: false, undo: null, path: '', info: null, done: null };
async function bkLoad() {
  BK.loaded = true;
  try { BK.undo = (await api('/api/restore', { action: 'status' })).undo; } catch {}
  if (P.open && P.view === 'about') renderPanel();
}
async function bkMake() {
  const path = await pickPath('dir', T('Choose where to save the backup'), null, null, T('Documents is a good place'));
  if (path === null) return;
  const r = await work(api('/api/backup', { path, accounts: BK.accounts }), null, null, true);
  if (r) toast(T('Saved {name}', { name: r.name }) + (r.accounts ? '. ' + T('It holds your sign-ins, so keep it private') : '') + (r.skipped ? '. ' + Tn(r.skipped, '{n} picture was too big to include', '{n} pictures were too big to include') : ''), 8000);
}
async function bkChoose() {
  const path = await pickPath('file', T('Choose a backup to restore'), ['.zip'], 'folder');
  if (path === null) return;
  try { BK.info = await api('/api/restore', { action: 'inspect', path }); BK.path = path; } catch (e) { return toast(e.message, 6000); }
  P.confirm = null; P.focusKey = 'bk-go'; renderPanel();  // (the rows it adds are below the screen: go to them)
}
// A restore and its undo ask for the profile in use's PIN first, when it has one (the helper checks it)
const pinFirst = (fn, pin) => PROFILE.pin && pin === undefined && (askPin(T('PIN for {name}', { name: PROFILE.name || T('Player') }), fn), true);
async function bkRestore(pin) {
  if (pinFirst(bkRestore, pin)) return;
  const r = await work(api('/api/restore', { action: 'restore', path: BK.path, pin }), null, null, true);
  if (!r) return bkLoad();  // (one that couldn't put everything back can be undone)
  BK.info = null; BK.undo = { at: Date.now() / 1000 };
  const notes = [...(r.accounts ? [] : [T('Your accounts weren’t in the backup: connect them again in Settings › Accounts.')]),
    ...(r.missing.length ? [T('These folders or programs from the backup aren’t on this PC, so set them up again: {list}.', { list: r.missing.slice(0, 6).join('; ') + (r.missing.length > 6 ? ' ' + T('and {n} more', { n: r.missing.length - 6 }) : '') })] : [])];
  if (!notes.length) { toast(T('Settings restored')); return profileReload(); }
  BK.done = { title: T('Settings restored'), notes }; P.focusKey = 'bk-continue'; renderPanel();
}
async function bkUndo(pin) {
  if (pinFirst(bkUndo, pin)) return;
  const r = await work(api('/api/restore', { action: 'undo', pin }), null, null, true);
  if (!r) return;
  if (!r.unfinished) BK.undo = null;
  if (!r.kept && !r.unfinished) { toast(T('Your settings from before the restore are back')); return profileReload(); }
  // (one that couldn't finish says so here, not in a toast: part of it is done, and Continue starts the page again with that)
  BK.done = { title: r.unfinished ? T('Undo the last restore') : T('Your settings from before the restore are back'),
    notes: [...(r.unfinished ? [r.unfinished] : []), ...(r.kept ? [T('What was here until now is kept in {folder}', { folder: r.kept })] : [])] }; P.focusKey = 'bk-continue'; renderPanel();
}
function backupRows() {
  if (!API) return [];
  if (!BK.loaded) bkLoad();
  if (BK.done) return [{ kind: 'head', label: BK.done.title }, ...BK.done.notes.map(label => ({ kind: 'note', label })),
    { kind: 'row', key: 'bk-continue', label: T('Continue'), primary: true, act: profileReload }];
  const i = BK.info, c = P.confirm;
  return [
    { kind: 'head', label: T('Back up and restore') },
    { kind: 'row', key: 'bk-acc', label: T('Include account sign-ins'), value: onOff(BK.accounts), warn: BK.accounts,
      sub: BK.accounts ? T('The backup file then lets anyone who has it use those accounts, so keep it private') : T('Off: after a restore you connect your accounts again'),
      act: () => { BK.accounts = !BK.accounts; renderPanel(); } },
    { kind: 'row', key: 'bk-make', ic: icon('folder'), label: T('Back up settings'), sub: T('Settings, profiles, favourites, play time and the artwork you chose, in one file'), act: bkMake },
    { kind: 'row', key: 'bk-choose', ic: icon('folder'), label: T('Restore settings'), sub: T('Choose a backup file'), act: bkChoose },
    ...(i ? [
      { kind: 'note', label: T('{file}: made {date} by version {version}. Profiles: {profiles}.', { file: BK.path.split(/[\\/]/).pop(), date: i.date, version: i.app, profiles: i.profiles.join(', ') }) + ' ' + (i.accounts ? T('It includes account sign-ins.') : T('It has no account sign-ins.')) },
      { kind: 'row', key: 'bk-go', label: c === 'bk-2' ? T('Replace my settings now') : T('Replace my current settings with this backup'), warn: !!c,
        sub: c === 'bk-2' ? T('Last check: your settings, profiles, favourites and play time here are replaced. Press {button} to restore', { button: btn('a', 1) })
          : c === 'bk-1' ? T('This replaces your current settings. Press {button} again to go on', { button: btn('a', 1) }) : T('Replaces your current settings'),
        act: () => c === 'bk-2' ? (P.confirm = null, bkRestore()) : (P.confirm = c === 'bk-1' ? 'bk-2' : 'bk-1', renderPanel()) },
      { kind: 'row', key: 'bk-no', label: T('Don’t restore'), act: () => { BK.info = null; P.confirm = null; renderPanel(); } },
    ] : []),
    ...(BK.undo ? [{ kind: 'row', key: 'bk-undo', label: T('Undo the last restore'), warn: c === 'bk-undo',
      sub: c === 'bk-undo' ? T('What changed since {when} goes: play time, favourites and the profiles it added. A copy is kept. Press {button} again', { when: fmtWhen(BK.undo.at), button: btn('a', 1) })
        : T('Brings back the settings from before the restore of {when}', { when: fmtWhen(BK.undo.at) }),
      act: () => c === 'bk-undo' ? (P.confirm = null, bkUndo()) : (P.confirm = 'bk-undo', renderPanel()) }] : []),
  ];
}

// ---------- PC game save backups (a game's menu › Save backups, and Settings › General) ----------
// The helper backs a PC game's save folder up by itself after the game closes. Restoring is only ever chosen here: pick a
// backup, two presses say what happens, the third restores (the helper backs the folder up first, so a restore can be undone).
const SV = { info: {}, peeking: {}, game: null, data: null, settings: null, loading: false };
const SAVE_KEEP = [3, 5, 10];
const savesCovered = g => !!g && g.source !== 'Emulators' && g.source !== 'Cloud' && !g.isFolder && !g.system;
const fmtSize = n => n >= 1048576 ? `${fixed(n / 1048576, n >= 104857600 ? 0 : 1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
// The game menu's row: says when no save folder is known. Asked for once in a while, and the open menu relabelled when it's in.
function saveLabel(g) {
  const i = SV.info[g.id];
  if ((!i || Date.now() - i.at > 30000) && API && !SV.peeking[g.id]) {
    SV.peeking[g.id] = true;
    api(`/api/saves?id=${encodeURIComponent(g.id)}`).then(r => { SV.info[g.id] = { ...r, at: Date.now() }; quickRelabel(); }).catch(() => {}).finally(() => { delete SV.peeking[g.id]; });
  }
  return i?.covered && !i.folders.length ? T('No save folder known · choose one') : T('Save backups');
}
async function openSaves(g) {
  if (!API || !g) return;
  P.open = true; P.game = g; P.view = 'saves'; P.focus = 0; P.confirm = null; SV.game = g; SV.data = null;
  document.body.classList.add('panel-open');
  tick(640, .06);
  renderPanel();
  await svLoad();
}
async function svLoad() {
  const g = SV.game;
  try {
    const r = await api(`/api/saves?id=${encodeURIComponent(g.id)}`);
    if (SV.game !== g) return;
    SV.data = r; SV.info[g.id] = { ...r, at: Date.now() };
  } catch (e) { toast(e.message, 4000); }
  if (P.open && P.view === 'saves') renderPanel();
}
async function svFolder(reset) {
  const g = SV.game;
  const path = reset ? null : await pickPath('dir', T('Choose where this game keeps its saves'), null, null, T('Its own save folder, not Documents or AppData itself'));
  if (!reset && path === null) return;
  try {
    SV.data = await api('/api/saves/folder', reset ? { id: g.id, reset: true } : { id: g.id, path });
    SV.info[g.id] = { ...SV.data, at: Date.now() };
    toast(reset ? T('The save folder is found by itself again') : T('Save folder set: it’s backed up after each time you play'), 4000);
  } catch (e) { toast(e.message, 5000); }
  if (P.open && P.view === 'saves') renderPanel();
}
async function svRestore(b) {
  P.working = true; P.workingAt = Date.now(); P.confirm = null; renderPanel();
  try {
    const r = await api('/api/saves/restore', { id: SV.game.id, name: b.name });
    toast(r.failed.length ? Tn(r.restored, 'Restored {n} file; {failed} couldn’t be written. The saves from before are kept as a backup', 'Restored {n} files; {failed} couldn’t be written. The saves from before are kept as a backup', { failed: r.failed.length })
      : T('Saves restored. The ones from before are kept as a backup'), 6000);
  } catch (e) { toast(e.message, Math.max(5000, e.message.length * 60)); }
  finally { P.working = false; }
  await svLoad();
}
function saveRows() {
  const d = SV.data, g = SV.game, c = P.confirm;
  if (!d) return [{ kind: 'note', label: T('Loading…') }];
  if (!d.covered) return [{ kind: 'note', label: T('Save backups are for PC games. Emulated games keep their saves per profile.') }];
  const where = d.folders.join(' · '), from = b => b.folders?.join(' · ') || where;  // (a backup goes back where it was made from)
  const status = d.tooLarge ? d.note : d.missing ? T('The chosen save folder isn’t there: {folder}', { folder: d.chosen }) : !d.folders.length ? T('No save folder known · choose one')
    : !d.on ? T('Backups are off in Settings › General') : d.last ? T('Last backup: {when}', { when: fmtWhen(d.last) }) : T('Backed up after the game is next played and closed');
  return [
    { kind: 'note', warn: d.tooLarge || d.missing, label: status },
    { kind: 'row', key: 'sv-folder', ic: icon('folder'), label: T('Save folder'), value: d.chosen ? T('Chosen') : { steam: T('Steam Cloud'), list: T('Found') }[d.kind] || T('Choose'),
      sub: where || d.chosen || T('No save folder known · choose one'), act: () => svFolder(false) },
    ...(d.chosen ? [{ kind: 'row', key: 'sv-reset', ic: icon('reset'), label: T('Find the save folder by itself'), sub: T('Forgets the folder chosen here'), act: () => svFolder(true) }] : []),
    { kind: 'head', label: T('Backups') },
    ...(d.backups.length ? [] : [{ kind: 'note', label: T('None yet. One is made after the game closes, when its saves changed.') }]),
    ...d.backups.map(b => {
      const k = 'sv-' + b.name, first = c === k + '-1', second = c === k + '-2';
      return { kind: 'row', key: k, ic: icon('reset'), warn: first || second, label: fmtWhen(b.time) + (b.reason === 'before-restore' ? ' · ' + T('before a restore') : ''), value: fmtSize(b.size),
        sub: second ? T("Last check: the save files in {folder} are replaced with this backup's. Press {button} to restore",{ folder: from(b), button: btn('a', 1) })
          : first ? T('This replaces the current save files in {folder}. If the game syncs saves to the cloud, the store may ask which to keep. Press {button} again to go on', { folder: from(b), button: btn('a', 1) })
          : Tn(b.files, '{n} file', '{n} files') + (d.folders.length ? '' : ' · ' + from(b)) + (b.locked ? ' · ' + T('{n} in use were left out', { n: b.locked }) : ''),
        act: () => d.running ? toast(T('Close {title} first, then restore its saves', { title: g.title }), 4000) : b.usable === false ? toast(T('Choose the save folder first') + ': ' + from(b), 6000)
          : second ? svRestore(b) : (P.confirm = first ? k + '-2' : k + '-1', renderPanel()) };
    }),
    { kind: 'row', key: 'sv-back', ic: icon('back'), label: T('Back'), act: closePanel },
  ];
}
// Settings › General: on/off, how many to keep, the list of save locations (off until switched on), the folder
function saveSettingRows() {
  if (!API) return [];
  const s = SV.settings;
  if (!s) {
    if (!SV.loading) { SV.loading = true; api('/api/saves/settings').then(r => { SV.settings = r; if (P.open && P.view === 'general') renderPanel(); }).catch(() => {}).finally(() => { SV.loading = false; }); }
    return [];
  }
  const set = body => api('/api/saves/settings', body).then(r => { SV.settings = r; SV.info = {}; renderPanel(); return r; }, e => toast(e.message));
  return [
    { kind: 'head', label: T('Save backups') },
    { kind: 'row', key: 'sv-on', ic: icon('folder'), label: T('Back up PC game saves'), value: onOff(s.on), sub: T('After a PC game closes, its saves are copied into the frontend’s data folder when they changed. Nothing leaves this PC'),
      act: () => set({ on: !s.on }) },
    { kind: 'row', key: 'sv-keep', ic: icon('sliders'), label: T('Backups kept per game'), value: `${s.keep}`, sub: T('Press left or right, or {button}, to change it. The oldest go first', { button: btn('a') }),
      choices: SAVE_KEEP.map(v => ({ value: v, label: `${v}` })), cur: s.keep, set: v => set({ keep: v }) },
    { kind: 'row', key: 'sv-find', label: T('Find save folders automatically'), value: onOff(s.find), sub: T('Downloads a community list of save locations from GitHub. Nothing about your games is sent'),
      act: () => set({ find: !s.find }).then(r => r?.find && toast(T('Downloading the list of save locations…'), 3000)) },
    { kind: 'row', key: 'sv-open', ic: icon('folder'), label: T('Open the backups folder'), sub: s.folder, act: () => api('/api/saves/open', {}).then(() => toast(T('Opened in File Explorer')), e => toast(e.message)) },
  ];
}

// ---------- a game's launch options (its menu › Launch options) ----------
// Extra arguments (only for a game started here as a program), a program to run before it and one after it, and the
// in-game menu's Select and Back swapped. The helper checks every change, and keeps them on this PC for every profile.
const LO = { game: null, data: null };
async function openLaunchOpts(g) {
  if (!API || !g) return;
  P.open = true; P.game = g; P.view = 'launchopts'; P.focus = 0; P.confirm = null; LO.game = g; LO.data = null;
  document.body.classList.add('panel-open');
  tick(640, .06);
  renderPanel();
  try { const r = await api('/api/launchopts?id=' + encodeURIComponent(g.id)); if (LO.game === g) LO.data = r; } catch (e) { toast(e.message, 4000); }
  if (P.open && P.view === 'launchopts') renderPanel();
}
async function loSet(body, done) {
  const g = LO.game;
  try {
    const r = await api('/api/launchopts', { id: g.id, ...body });
    if (LO.game !== g) return;
    LO.data = r; g.launchSet = r.count;
    const l = LIB.find(x => x.id === g.id); if (l) l.launchSet = r.count;  // the game menu's row says how many
    if (done) toast(done, 3000);
  } catch (e) { toast(e.message, Math.max(4000, e.message.length * 60)); }
  if (P.open && P.view === 'launchopts') renderPanel();
}
// Arguments are typed on the on-screen keyboard (or a real one), starting from what's there; empty clears them
function loType(field, now, label) {
  openSearch(null, text => loSet({ field, value: text.trim() }), { id: 'lo-' + field, label, max: 500 });
  $('#srq').value = now || ''; searchRun();
}
async function loProgram(which) {
  const path = await pickPath('file', which === 'before' ? T('Choose what runs before the game') : T('Choose what runs after the game'), ['.exe', '.bat', '.cmd', '.ps1'], 'pad', T('A program (.exe) or a script (.bat, .cmd or .ps1)'));
  if (path) loSet({ field: which, path });
}
function launchOptRows() {
  const d = LO.data, g = LO.game, c = P.confirm;
  if (!d) return [{ kind: 'note', label: T('Loading…') }];
  const program = which => {
    const h = d[which], before = which === 'before';
    return [
      { kind: 'row', key: 'lo-' + which, ic: icon('pad'), label: before ? T('Run before the game') : T('Run after the game'), value: h ? h.name : T('None'), warn: !!h?.problem,
        sub: h ? h.problem || (h.ps1 ? T('{path} · Windows’ script policy decides whether it may run', { path: h.path }) : h.path)
          : before ? T('A program or script started as the game is launched') : T('A program or script started when the game closes'), act: () => loProgram(which) },
      ...(h ? [
        { kind: 'row', key: `lo-${which}-args`, ic: icon('keyboard'), label: T('Its arguments'), value: h.args ? '' : T('None'), sub: h.args || T('Added after its path, split the way Windows splits them'),
          act: () => loType(which + 'Args', h.args, T('Arguments for {name}', { name: h.name })) },
        ...(before ? [{ kind: 'row', key: 'lo-wait', label: T('Wait for it to finish'), value: onOff(h.wait),
          sub: h.wait ? T('The game starts when it finishes, or after {n} seconds', { n: 60 }) : T('The game starts at the same time'), act: () => loSet({ field: 'wait', value: !h.wait }) }] : []),
        { kind: 'row', key: `lo-${which}-off`, ic: icon('reset'), label: T('Remove this program'), act: () => loSet({ field: which, path: '' }) },
      ] : []),
    ];
  };
  return [
    { kind: 'note', label: T('Kept on this PC for every profile. Settings backups leave them out, so a backup can never set a program to run.') },
    d.direct ? { kind: 'row', key: 'lo-args', ic: icon('keyboard'), label: T('Extra arguments'), value: d.args ? '' : T('None'), sub: d.args || T('Added after the game’s own arguments'),
      act: () => loType('args', d.args, T('Extra arguments for {title}', { title: g.title })) }
      : { kind: 'info', label: T('Extra arguments'), sub: d.via },  // started through its store: that store's own launch options apply
    ...program('before'),
    ...program('after'),
    { kind: 'row', key: 'lo-buttons', ic: icon('pad'), label: T('In-game menu buttons'), value: d.buttons === 'swap' ? T('Swap Select and Back') : T('Same as the app'),
      sub: d.buttons === 'swap' ? T('Select and Back trade buttons in the in-game menu while this game runs') : T('As set in Settings › Controllers'),
      act: () => loSet({ field: 'buttons', value: d.buttons === 'swap' ? 'app' : 'swap' }) },
    // Windows' HDR for this game: switched as it starts (after its display mode) and put back when it ends
    d.hdrSupported || d.hdr ? { kind: 'row', key: 'lo-hdr', ic: icon('monitor'), label: T('HDR'), cur: d.hdr || '', set: v => loSet({ field: 'hdr', value: v }),
      choices: [{ value: '', label: T('Leave as it is') }, { value: 'on', label: T('On for this game') }, { value: 'off', label: T('Off for this game') }],
      sub: !d.hdrSupported ? T('This screen doesn’t report HDR') : d.hdr ? T('Switched as the game starts, and back when it ends') : T('Windows’ HDR setting stays as it is') }
      : { kind: 'info', label: T('HDR'), sub: T('This screen doesn’t report HDR') },
    // NVIDIA's frame-rate limiter for this game's program: set in the driver as it starts, put back when it ends. Only on a PC
    // with an NVIDIA graphics card and driver; experimental (never yet tried against a real driver)
    ...(d.fpsSupported ? [d.fpsProgram || d.fps ? { kind: 'row', key: 'lo-fps', ic: icon('bolt'), label: T('Frame-rate cap (NVIDIA)'), cur: d.fps || 0, set: v => loSet({ field: 'fps', value: v }),
      choices: [0, 30, 40, 60, 90, 120].map(v => ({ value: v, label: v ? T('{n} fps', { n: v }) : T('Off') })),
      sub: !d.fpsProgram ? T('Experimental · only for a game this app starts as its own program') : d.fps ? T('Experimental · set in NVIDIA’s driver as the game starts, and put back when it ends') : T('Experimental · the game runs as fast as NVIDIA’s settings let it') }
      : { kind: 'info', label: T('Frame-rate cap (NVIDIA)'), sub: T('Experimental · only for a game this app starts as its own program') }] : []),
    // The in-game helper: a small DLL of the app's own loaded into this game the first time Quick Access opens over it, so
    // the game keeps its sound and ignores the controller while the menu is up. Never offered where anti-cheat is found
    d.ingameBlock && !d.ingame ? { kind: 'info', label: T('Sound and no input in Quick Access (Experimental)'), sub: d.ingameBlock }
      : { kind: 'row', key: 'lo-ingame', ic: icon('volume'), label: T('Sound and no input in Quick Access (Experimental)'), value: onOff(d.ingame), warn: !!(d.ingameBlock || d.ingameProblem),
        sub: d.ingameBlock || d.ingameProblem || T('Loads a small helper into this game so it keeps playing sound and ignores the controller while Quick Access is open. Never use it with games that have anti-cheat.'),
        act: () => loSet({ field: 'ingame', value: !d.ingame }) },
    ...(d.count ? [{ kind: 'row', key: 'lo-reset', ic: icon('reset'), label: T('Reset launch options'), warn: c === 'lo-reset',
      sub: c === 'lo-reset' ? T('Press {button} again to clear them all', { button: btn('a') }) : T('Clears everything on this page'),
      act: () => c === 'lo-reset' ? (P.confirm = null, loSet({ field: 'reset' }, T('{title}: launch options cleared', { title: g.title }))) : (P.confirm = 'lo-reset', renderPanel()) }] : []),
    { kind: 'row', key: 'lo-back', ic: icon('back'), label: T('Back'), act: closePanel },
  ];
}

// ---------- Play side by side (a PC game's menu, experimental) ----------
// Two copies of the game, one on each half of the screen, for two people who then meet in the game's own LAN or online
// menu. The helper starts the program twice and places the two windows; nothing is put into the game. Kept on this PC.
const SBS = { game: null, data: null, timer: 0 };
async function openSbs(g) {
  if (!API || !g) return;
  P.open = true; P.game = g; P.view = 'sbs'; P.focus = 0; P.confirm = null; SBS.game = g; SBS.data = null;
  document.body.classList.add('panel-open');
  tick(640, .06);
  renderPanel();
  try { const r = await api('/api/sidebyside?id=' + encodeURIComponent(g.id)); if (SBS.game === g) SBS.data = r; } catch (e) { toast(e.message, 4000); }
  if (P.open && P.view === 'sbs') renderPanel();
  sbsWatch();
}
async function sbsSet(body, url = '/api/sidebyside') {
  const g = SBS.game;
  try { const r = await api(url, { id: g.id, ...body }); if (SBS.game === g) SBS.data = r; }
  catch (e) { toast(e.message, Math.max(4000, e.message.length * 60)); }
  if (P.open && P.view === 'sbs') renderPanel();
  sbsWatch();
}
// While the copies start, the page asks how far it has got; how it went is a toast, and stays on the Last result row.
// While they run and the page is open, it asks now and then, so the Start row is back once both have closed.
function sbsWatch() {
  clearTimeout(SBS.timer);
  const g = SBS.game, was = SBS.data;
  if (!g || !(was?.step || was?.running && P.open && P.view === 'sbs')) return;
  SBS.timer = setTimeout(async () => {
    let r;
    try { r = await api('/api/sidebyside?id=' + encodeURIComponent(g.id)); } catch { return; }
    if (SBS.game !== g) return;
    SBS.data = r;
    if (was.step && !r.step && r.last) toast(sbsResult(r.last), 8000);
    if (P.open && P.view === 'sbs') renderPanel();
    sbsWatch();
  }, was.step ? 700 : 2000);
}
const sbsResult = last => [last.text, last.left].filter(Boolean).join('. ');
function sbsType(field, now, label) {
  openSearch(null, text => sbsSet({ field, value: text.trim() }), { id: 'sbs-' + field, label, max: 500 });
  $('#srq').value = now || ''; searchRun();
}
async function sbsProgram() {
  const path = await pickProgram(T('Choose the game’s program'));
  if (path) sbsSet({ field: 'exe', path });
}
function sbsRows() {
  const d = SBS.data, g = SBS.game;
  if (!d) return [{ kind: 'note', label: T('Loading…') }];
  const args = (n, v) => ({ kind: 'row', key: 'sbs-args' + n, ic: icon('keyboard'), label: T('Copy {n} arguments', { n }), value: v ? '' : T('None'), sub: v || T('Added after the program’s own, for example -windowed'),
    act: () => sbsType('args' + n, v, T('Arguments for copy {n} of {title}', { n, title: g.title })) });
  const emu = d.kind === 'emu', ra = d.emu === 'retroarch', mel = d.emu === 'melonds', own = ['mesen', 'azahar'].includes(d.emu);  // own: copy 2 runs from a folder of its own
  const emuName = { melonds: 'melonDS', dolphin: 'Dolphin', mesen: 'Mesen', azahar: 'Azahar' }[d.emu] || '';
  return [
    { kind: 'note', label: emu ? (ra ? T('Experimental. The game twice in RetroArch, one on each half of the screen: player 1 on the first controller, player 2 on the second. Each plays a game of their own.')
      : T('Experimental. The game twice in {emu}, one on each half of the screen. Each player plays a game of their own.', { emu: emuName }))
      : T('Experimental. Two copies of the game, one on each half of the screen, to play together through the game’s own LAN or online menu. Nothing is added to the game: the app only starts it twice and places its windows.') },
    emu ? { kind: 'info', ic: icon('pad'), label: T('Program'), value: d.name, warn: !!d.problem, sub: d.problem || (ra ? T('Copy 2 keeps its saves and save states in a folder of its own, so copy 1’s saves are never written over')
      : own ? T('Copy 2 has a {emu} folder of its own for its saves and save states, with your settings copied in, so copy 1’s saves are never written over', { emu: emuName })
      : mel ? T('melonDS gives its second window save files of its own (ending .2), so copy 1’s saves are never written over. Save states are shared by both windows: use different slots')
      : T('Copy 2 has a Dolphin folder of its own for its memory cards, Wii saves and save states, with your settings copied in, so copy 1’s saves are never written over')) }
    : d.kind === 'direct' ? { kind: 'info', ic: icon('pad'), label: T('Program'), value: d.name, warn: !!d.problem, sub: d.problem || T('Started twice, straight from {path}', { path: d.exe }) }
      : { kind: 'row', key: 'sbs-exe', ic: icon('pad'), label: T('Program'), value: d.name || T('Choose'), warn: !!d.problem,
        sub: d.problem || (d.exe ? T('Both copies start straight from {path}, since a second copy can’t open through {store}', { path: d.exe, store: d.store })
          : T('{store} starts this game, and a second copy can’t open that way. Choose the game’s program once: both copies then start straight from it', { store: d.store })), act: sbsProgram },
    ...(emu ? [] : [args(1, d.args1), args(2, d.args2)]),
    { kind: 'row', key: 'sbs-layout', ic: icon('wide'), label: T('Layout'), cur: d.layout, set: v => sbsSet({ field: 'layout', value: v }),
      choices: [{ value: 'lr', label: T('Left and right') }, { value: 'tb', label: T('Top and bottom') }], sub: d.layout === 'tb' ? T('Copy 1 at the top, copy 2 at the bottom') : T('Copy 1 on the left, copy 2 on the right') },
    { kind: 'row', key: 'sbs-bg', ic: icon('controllers'), label: T('Keep reading controllers in the background'), value: onOff(d.background),
      sub: T('Both copies get SDL’s setting for it, so a game made with SDL still reads its controller while the other copy has the focus'), act: () => sbsSet({ field: 'background', value: !d.background }) },
    { kind: 'info', ic: icon('info'), label: T('How it works'), sub: emu ? (ra ? T('RetroArch runs windowed and keeps playing while the other window has the focus. Connect both controllers before you start: the first one Windows found is player 1’s.')
      : own ? T('{emu} runs windowed and keeps reading its controller while the other window has the focus. Connect both controllers first: copy 2 uses the second one.', { emu: emuName })
      : mel ? T('Connect both controllers first. The first time, choose player 2’s controller in the second window’s Config › Input and hotkeys: melonDS remembers it for that window. Games with local wireless play can find each other.')
      : T('Dolphin runs windowed and keeps reading its controller while the other window has the focus. Connect both controllers first: copy 2 uses the second one.')) : T('Needs a game that allows two copies and runs windowed or borderless. Easiest with one player on keyboard and mouse and one on a controller, or a game that lets each copy pick its controller. Each player may need their own copy of the game to play online.') },
    { kind: 'row', key: 'sbs-start', ic: ICON_PLAY, primary: true, label: d.step || (d.running ? T('Playing side by side') : T('Start side by side')), hint: d.step ? undefined : d.running ? T('Resume') : T('Start'),
      sub: d.step ? T('Each copy has up to {n} seconds to open its window', { n: 25 }) : d.running ? T('Brings copy 1 back to the front. Close the game as usual: both copies close') : T('Starts the first copy, then the second, and puts one on each half of this screen'),
      act: () => d.step ? null : d.running ? resumeGame(g) : sbsSet({}, '/api/sidebyside/start') },
    { kind: 'info', ic: icon(d.last?.ok ? 'check' : 'info'), label: T('Last result'), value: d.last ? fmtDate(d.last.at) : T('None'), warn: !!d.last && !d.last.ok,
      sub: d.last ? sbsResult(d.last) : T('Not started yet') },
    { kind: 'row', key: 'sbs-back', ic: icon('back'), label: T('Back'), act: closePanel },
  ];
}

// ---------- first-time setup guide ----------
// Runs inside the panel as a centred card: welcome, profile, time zone, accounts, games, done.
const SETUP_ALL = ['setup-welcome', 'setup-privacy', 'setup-profile', 'setup-time', 'setup-accounts', 'setup-games', 'setup-systems',
  'setup-extras', 'setup-startup', 'setup-done'];
const setupSteps = () => IS_MAC ? SETUP_ALL.filter(s => s !== 'setup-startup' && s !== 'setup-extras') : SETUP_ALL;  // (starting with Windows, video recording and the overlay are Windows' own)
const SETUP_TITLES = { 'setup-welcome': T('Ultra Front End'), 'setup-privacy': T('Privacy & your PC'), 'setup-profile': T('Your profile'), 'setup-time': T('Time zone'), 'setup-accounts': T('Accounts'),
  'setup-games': T('Emulators & games'), 'setup-systems': T('Your systems'), 'setup-extras': T('Extras'), 'setup-startup': T('Starting up'), 'setup-done': T('All done') };
// Start with Windows: the choices, in Settings and in the setup guide
const STARTUP = [
  { mode: 'background', label: T('Start in the background'), sub: T('Nothing opens, but the controller’s guide button (Xbox or Steam), holding View + Start, or the tray icon brings the frontend up straight away'),
    setupSub: T('The guide button brings it up straight away') },
  { mode: 'open', label: T('Open the frontend'), sub: T('It opens full screen when you sign in, like a console') },
  { mode: 'off', label: T('Don’t start with Windows'), sub: T('Open it yourself when you want it') },
];
const startupMode = d => d?.options?.startup || 'background';
// Signing in to Windows by itself, so the PC goes straight to the frontend. Windows asks for administrator permission;
// an account with a password types it once on the keyboard here: checked with Windows, handed to it, never kept.
function autologonRows(d, setup) {
  const al = d.autologon;
  if (!al?.available) return [];
  const sure = P.confirm === 'autologon';
  const sub = al.on ? T('Windows skips its sign-in screen when the PC starts and when it wakes from sleep')
    : sure ? T('Anyone who turns on this PC is signed in as you. Press {button} again to turn it on', { button: btn('a') })
    : al.other ? T('Windows signs in {other} by itself now. Turn it on to sign in {user} instead', { other: al.other, user: al.user })
    : T('Skip Windows’ sign-in screen, so the PC goes straight to Ultra Front End');
  return [
    { kind: 'row', key: 'autologon', warn: sure, label: T('Sign in to Windows automatically'), value: setup ? (al.on ? '✓' : '') : al.other && !al.on ? T('Another account') : onOff(al.on), sub,
      act: () => al.on || sure ? setAutologon(!al.on, al) : (P.confirm = 'autologon', renderPanel()) },
    ...(al.other && !al.on ? [{ kind: 'row', key: 'autologon-off', label: T('Stop signing in {other} automatically', { other: al.other }), sub: T('Windows asks for the sign-in again'), act: () => setAutologon(false, al) }] : []),
  ];
}
async function setAutologon(on, al, password) {
  P.confirm = null;
  if (on && password !== undefined) toast(T('Answer Windows’ prompt…'), 6000);
  else if (!on) toast(T('Answer Windows’ prompt…'), 6000);
  const r = await work(api('/api/autologon', { on, ...(password ? { password } : {}) }));
  if (!r) return;
  // an account with a password: asked for once, on the keyboard, then Windows' prompt
  if (r.autologonState === 'password') return openSearch(null, pw => { if (pw) setAutologon(true, al, pw); },
    { id: 'winpw', label: T('Your Windows password for {user} (not your PIN)', { user: al.user }), max: 256, secret: true });
  toast(on ? T('Windows will sign you in by itself') : T('Windows will ask you to sign in again'), 4000);
}
// Settings › General › What can wake this PC: the list comes from Windows a moment after the page opens
function openWake() {
  P.wake = null; setView('wake');
  api('/api/wake').then(r => { P.wake = r; }, e => { P.wake = { devices: [], error: e.message }; }).then(() => { if (P.open && P.view === 'wake') renderPanel(); });
}
async function setStartup(mode) {
  try { P.data = { ...P.data, ...(await api('/api/options', { startup: mode })) }; } catch (e) { toast(e.message); }
  renderPanel();
}
// Settings › General › Power: Windows' power mode, and the active power plan's processor limit and boost (plugged in, and on
// battery where there is one). Written to Windows, so they stay after the app closes.
async function powerDo(body) { try { SP.qa = await api('/api/qa', body); } catch (e) { toast(e.message); } renderPanel(); }
function powerSettingRows() {
  const q = SP.qa;
  if (!q) { if (!powerSettingRows.asked) { powerSettingRows.asked = true; api('/api/qa').then(r => { SP.qa = r; if (P.open) renderPanel(); }).catch(() => {}); } return []; }
  const p = q.proc;
  return [
    ...(q.powermode ? [{ kind: 'row', label: T('Power mode'), sub: T('Left and right change it'), choices: Object.entries(powerNames()).map(([value, label]) => ({ value, label })), cur: q.powermode,
      set: v => powerDo({ action: 'powermode', name: v }) }] : []),
    ...(!p ? [] : (p.battery ? [[false, T('Plugged in · saved to power plan')], [true, T('On battery · saved to power plan')]] : [[false, T('Saved to your Windows power plan')]]).flatMap(([dc, sub]) => {
      const max = p[dc ? 'maxDc' : 'maxAc'], boost = p[dc ? 'boostDc' : 'boostAc'];
      const steps = [...new Set([...PROC_LIMITS, ...(max == null ? [] : [max])])].sort((a, b) => a - b);  // Windows' own value (99%, say) stays a choice
      return [...(max == null ? [] : [{ kind: 'row', label: T('Processor limit'), sub, choices: steps.map(v => ({ value: v, label: `${v}%` })), cur: max, set: v => powerDo({ action: 'proc', which: 'max', dc, value: v }) }]),
        ...(boost == null ? [] : [{ kind: 'row', label: T('Processor boost'), value: onOff(boost > 0), sub, act: () => powerDo({ action: 'proc', which: 'boost', dc, value: !(boost > 0) }) }])];
    })),
    ...(p && (p.changed || p.maxAc < 100 || (p.battery && p.maxDc < 100)) ? [{ kind: 'row', label: T('Reset to Windows defaults'), sub: T('Limit 100%, boost as it was before'), act: () => powerDo({ action: 'procreset' }) }] : []),
  ];
}
async function setLowBattery(level) {
  try { P.data = { ...P.data, ...(await api('/api/options', { lowBattery: level })) }; } catch (e) { toast(e.message); }
  renderPanel();
}
async function openSetup() {
  if (P.open) P.lastFocus = { ...P.lastFocus, [P.view]: P.focus };  // run from About: B on Welcome lands on this row again
  P.open = true; P.setup = true; P.game = null; P.view = setupSteps()[0]; P.focus = 0; P.confirm = null; P.returnTo = null; P.pick = null; P.moreSystems = false;
  document.body.classList.add('panel-open', 'setup-mode');
  try { P.data = await api('/api/settings'); } catch (e) { toast(e.message); }
  renderPanel();
}
function setupGo(dir) {
  const i = setupSteps().indexOf(P.view);
  if (i + dir < 0) return;
  if (i + dir >= setupSteps().length) return finishSetup();
  P.returnTo = null; tick(dir > 0 ? 760 : 520, .06); setView(setupSteps()[i + dir]);
}
const setupBack = () => setupGo(-1);
const setupNavOn = () => P.open && P.setup && P.view?.startsWith('setup-') && setupSteps().indexOf(P.view) > 0;
function setupNext() {
  const n = P.setupNext;
  if (!n || (P.working && Date.now() - P.workingAt < 30000)) return;
  tick(880, .08); Promise.resolve(n.act()).catch(e => toast(e.message, 4000));
}
// The setup guide's Back and Next, in the bottom right corner: the pad's own buttons (or the keys, after a key press), and a click works too
function setupNavDraw() {
  let el = $('#setupnav');
  if (!el) {
    el = document.createElement('div'); el.id = 'setupnav'; document.body.appendChild(el);
    el.addEventListener('click', e => { const b = e.target.closest('[data-nav]'); if (b) b.dataset.nav === 'next' ? setupNext() : setupBack(); });
  }
  const on = setupNavOn();
  el.classList.toggle('on', !!on);
  if (!on) return;
  const html = `<i class="sn-dev">${icon(lastSrc === 'key' ? 'keyboard' : 'pad')}</i><span data-nav="back">${glyph('lb')}<b>${T('Back')}</b></span>`
    + (P.setupNext ? `<span data-nav="next" class="go">${glyph('rb')}<b>${esc(P.setupNext.label)}</b></span>` : '');
  if (el.dataset.html !== html) { el.dataset.html = html; el.innerHTML = html; }
  el.dataset.step = P.view;  // its border in the step's colour
}
async function finishSetup(skipped) {
  const mode = startupMode(P.data);
  // skipped or not, the choices (or the defaults) apply; Keep games on screen changes nothing on the PC before this
  if (API) await api('/api/options', { startup: mode, keepOnScreen: P.data?.options?.keepOnScreen !== false }).catch(() => {});
  await saveProfile({ setupDone: true });
  if (API) { warmStore(); checkWishlist(); const g = game(); if (g) schedulePrefetch(g); }  // the lookups held until now
  P.setup = false;
  document.body.classList.remove('setup-mode');
  closePanel();
  // skipped, the start-up step wasn't seen: say what was chosen for it, and where it changes
  if (skipped === true && API && mode !== 'off' && !IS_MAC)
    toast(mode === 'open' ? T('Ultra Front End will open when you sign in to Windows. Change it in Settings › General.') : T('Ultra Front End will start in the background when you sign in to Windows. Change it in Settings › General.'), 6000);
}
// A Mac: Wi-Fi network names in Quick Access need Location access (macOS only shows them to apps with it). Asked here
// once, by macOS's own window; refused before, the row opens Location in System Settings. Ticked once it's allowed.
function setupWifiNames() {
  if (P.wifiLoc === undefined) { P.wifiLoc = null; api('/api/qa').then(r => { P.wifiLoc = r.wifi?.location || 'none'; renderPanel(); }, () => {}); }
  if (P.wifiLoc === 'none') return null;  // (a Mac without Wi-Fi)
  const ask = async () => {
    if (P.wifiLoc === 'ok') return;
    await api('/api/qa', { action: 'wifilocation' }).catch(() => {});
    for (let i = 0; i < 20 && P.view === 'setup-privacy'; i++) {  // (until it's answered: a minute at most)
      await new Promise(r => setTimeout(r, 3000));
      const r = await api('/api/qa').catch(() => null);
      if (r?.wifi?.location && r.wifi.location !== P.wifiLoc) { P.wifiLoc = r.wifi.location; renderPanel(); }
      if (P.wifiLoc === 'ok') return;
    }
  };
  return { kind: 'row', label: T('Show Wi-Fi network names'), value: P.wifiLoc === 'ok' ? '✓' : '', act: ask,
    sub: P.wifiLoc === 'ok' ? T('Quick Access lists Wi-Fi networks') : P.wifiLoc === 'denied' ? T('Quick Access lists Wi-Fi networks. Opens Location in System Settings to allow it') : T('Quick Access lists Wi-Fi networks. Your Mac asks to allow Location') };
}
// The setup guide's welcome: the stores and launchers, each ticked once it's connected or installed on this PC
function storeStrip(d) {
  const acc = d.accounts || {}, on = id => (d.launchers || []).some(l => l.id === id && l.installed);
  const list = [['steam', 'Steam', acc.steam || on('steam')], ['epicgames', 'Epic Games', acc.epic || on('epic')], ['gogdotcom', 'GOG', acc.gog || on('gog')],
    ['xbox', 'Xbox', on('xbox')], ['ea', 'EA app', on('ea')], ['ubisoft', 'Ubisoft Connect', on('ubisoft')], ['battledotnet', 'Battle.net', on('battlenet')], ['rockstargames', 'Rockstar', on('rockstar')]];
  return `<div class="sw-stores">${list.filter(([logo]) => !IS_MAC || !['xbox', 'ea', 'ubisoft', 'rockstargames'].includes(logo)).map(([logo, name, done], i) => `<div class="sw-store${done ? ' done' : ''}" style="--i:${i}"><span class="ticon plogo" style="--logo:url(assets/platforms/${logo}.svg)"></span>${done ? '<b class="sw-tick">✓</b>' : ''}<small>${esc(name)}</small></div>`).join('')}</div>`;
}
function setupItems(d, prof) {
  const acc = d.accounts, next = { kind: 'row', nav: 'next', ic: icon('next'), label: T('Next'), primary: true, act: () => setupGo(1) };
  switch (P.view) {
    case 'setup-welcome': return [
      { kind: 'html', html: `<div class="sw-hero"><img class="sw-logo" src="assets/logo.png" alt=""><div class="sw-big">${T('Welcome')}</div><p>${T('Let’s set up your game library. It takes a minute, and you can change everything later in Settings.')}</p>${storeStrip(d)}</div>` },
      { kind: 'row', ic: icon('next'), label: T('Get started'), primary: true, act: () => setupGo(1) },
      { kind: 'row', ic: icon('exit'), label: T('Skip setup'), act: () => finishSetup(true) },
    ];
    // what reaches the internet and what changes on the PC, before any of it happens (SignPath's code signing terms ask for both)
    case 'setup-privacy': {
      return [
        { kind: 'note', label: T('No account, ads or tracking. Your library stays on this PC.') },
        { kind: 'row', label: T('Find artwork & info online'), value: d.options.onlineCovers ? '✓' : '', act: () => setOpt('onlineCovers'),
          sub: T('Covers and descriptions from Steam, libretro, Wikipedia and Wikidata') },
        { kind: 'row', label: T('Keep games on screen'), value: d.options.keepOnScreen !== false ? '✓' : '', act: () => setOpt('keepOnScreen'),
          sub: T('Stops games vanishing behind the in-game menu. Changes one Windows setting') },
        ...(IS_MAC ? [setupWifiNames()].filter(Boolean) : []),
        // everything else that reaches the internet, one press away rather than a wall of text
        { kind: 'row', key: 'priv-more', ic: icon('globe'), label: T('What else uses the internet'), value: P.privMore ? '▴' : '▾', act: () => { P.privMore = !P.privMore; renderPanel(); } },
        ...(P.privMore ? [{ kind: 'note', label: T('Also: the Store’s lists come from Steam (using tags from games you’ve played) and Epic’s free games, plus IsThereAnyDeal prices and your GOG wishlist if you’ve connected them. Game pages can use Metacritic for scores, the PlayStation Store for screenshots and YouTube for trailers, News shows Steam posts, and shop logos in Prices come from Google’s icon service.') },
          { kind: 'note', label: T('Updates come from GitHub and install when you’re not playing, emulators download from their own projects only when you choose to install them, and accounts you connect (Steam, Epic, GOG, SteamGridDB, RetroAchievements) are only contacted for your own library and artwork. Nothing optional is looked up until you finish this guide.') }] : []),
        next,
      ];
    }
    case 'setup-profile': return [
      { kind: 'html', html: `<div class="pprofile"><span class="avatar big">${avatarHTML(prof)}</span><div><div class="pp-name">${esc(prof.name || T('Your name'))}</div><div class="pp-sub">${T('Shown in Quick Access')}</div></div></div>` },
      { kind: 'input', id: 'pname', label: T('What should we call you?'), value: prof.name || '', placeholder: T('Your name'), max: NAME_MAX },
      { kind: 'row', label: T('Choose a profile icon'), value: T('Pick'), act: () => saveProfile({ name: val('pname') }).then(() => { P.data.profile = PROFILE; setView('avatar'); }) },
      { ...next, act: () => saveProfile({ name: val('pname') }).then(() => { P.data.profile = PROFILE; setupGo(1); }) },
    ];
    case 'setup-time': return [
      { kind: 'note', label: T('Where are you? The clock uses this time zone.') },
      { ...next, sub: T('Keep {zone}', { zone: zoneName(prof.timezone || 'auto') }) },
      ...zoneRows(prof.timezone, z => saveProfile({ timezone: z }).then(() => { P.data.profile = PROFILE; setupGo(1); })),
    ];
    case 'setup-accounts': return [
      { kind: 'note', label: d.steamDetected ? T('Your installed Steam games are already here. Connect your stores to add the rest, now or later in Settings › Accounts.')
        : T('Connect your stores to see every game you own, now or later in Settings › Accounts.') },
      acc.steam ? { kind: 'row', logo: 'steam', label: 'Steam', value: T('✓ Connected'), sub: acc.steam.local ? T('Steam on this PC · {account}', { account: acc.steam.label }) : T('{n} games', { n: acc.steam.count }), act: () => {} } : { kind: 'row', logo: 'steam', label: T('Connect Steam'), sub: T('Every game you own on Steam'), act: () => setView('steam') },
      acc.epic ? { kind: 'row', logo: 'epicgames', label: 'Epic Games', value: T('✓ Connected'), sub: T('{n} games', { n: acc.epic.count }), act: () => {} } : { kind: 'row', logo: 'epicgames', label: T('Connect Epic Games'), sub: T('Every game you own on Epic'), act: () => setView('epic') },
      { kind: 'note', label: T('Optional: more artwork. Your games already get covers without it.') },
      acc.sgdb ? { kind: 'row', img: SGDB_LOGO, label: 'SteamGridDB', value: T('✓ Connected'), sub: T('Choose artwork, animated covers'), act: () => {} } : { kind: 'row', img: SGDB_LOGO, label: T('SteamGridDB (optional)'), sub: T('Choose covers and backgrounds, animated ones too, and Switch covers. Free account'), act: () => setView('sgdb') },
      ...launcherRows(d, true),
      next,
    ];
    case 'setup-games': {
      const withEmu = d.platforms.filter(p => p.emulator), pc = d.libraries.filter(l => l.type === 'pc' && !l.provider);
      return [
        { kind: 'note', label: T('Pick a ROMs folder. A folder for each console goes inside it.') },
        ...(d.romRoot ? [{ kind: 'row', label: T('ROMs folder'), sub: d.romRoot, value: T('✓ Change'), act: chooseRomRoot }]
          : [{ kind: 'row', label: IS_MAC ? T('Use {folder} (recommended)', { folder: '~/Ultra-Front-End/ROMs' }) : T('Use C:\\Ultra-Front-End\\ROMs (recommended)'),
            sub: T('A folder for each system you play goes inside'), value: T('Use'), act: () => chooseRomRoot(true) },
            { kind: 'row', label: T('Choose a different folder'), sub: T('Somewhere else, like another drive'), value: T('Choose'), act: chooseRomRoot }]),
        { kind: 'row', ic: icon('search'), label: T('Find installed emulators'), sub: withEmu.length ? T('Ready: {list}', { list: withEmu.slice(0, 4).map(p => p.name).join(', ') + (withEmu.length > 4 ? ' ' + T('and {n} more', { n: withEmu.length - 4 }) : '') }) : T('Looks for emulators already on this PC'), act: () => work(api('/api/emulators/find', {})).then(r => r && toast(r.found ? Tn(r.found, 'Found {n} emulator', 'Found {n} emulators') : T('No new emulators found'), 3000)) },
        { kind: 'row', label: T('+ Add a folder of PC games'), act: () => addLib('pc'), value: pc.length ? T('✓ Add another') : '',  // what's been added stays on show
          sub: pc.length ? pc.map(l => `${l.path} · ${Tn(l.count, '{n} game', '{n} games')}`).join('; ') : T('Optional: games you installed without a launcher') },
        next,
      ];
    }
    case 'setup-systems': {
      const known = d.platforms.filter(p => p.group !== 'Other');
      if (!P.pick) { P.pick = new Set(); P.unpicked = new Set(); }
      // the ones chosen or with games come ticked, also when they got games after this step was first shown; unticked stays unticked
      known.forEach(p => { if ((p.chosen || p.count) && !P.unpicked.has(p.name)) P.pick.add(p.name); });
      // the ones with games or an emulator come first, then the popular ones (so a new PC has something to tick straight away); the rest wait behind More systems
      const POPULAR = ['PS2', 'PS1', 'PSP', 'Switch', 'GameCube', 'Wii', 'N64', 'SNES', 'NES', 'GBA', 'DS', '3DS', 'Genesis', 'Dreamcast'];
      const mine = known.filter(p => p.count || p.emulator || p.chosen);
      const popular = known.filter(p => !mine.includes(p) && POPULAR.includes(p.name));
      const rest = known.filter(p => !mine.includes(p) && !popular.includes(p));
      const pickRow = p => ({ kind: 'row', key: 'pick-' + p.name, ...sysLogo(p.name), label: p.name, value: P.pick.has(p.name) ? '✓' : '', ...jobBar(p),
        sub: jobText(p) || [p.emulator ? T('{name} · Ready', { name: p.emulator }) : p.recommended, p.count ? Tn(p.count, '{n} game', '{n} games') : ''].filter(Boolean).join(' · '),
        act: () => { const off = P.pick.has(p.name); off ? P.pick.delete(p.name) : P.pick.add(p.name); off ? P.unpicked.add(p.name) : P.unpicked.delete(p.name); tick(760, .05); renderPanel(); } });
      const todo = known.filter(p => P.pick.has(p.name) && !p.emulator && p.install && !['waiting', 'installing'].includes(p.job?.state));
      const save = install => work(api('/api/systems/choose', { systems: [...P.pick], install }));
      const go = { ...next, key: 'pick-next', primary: !todo.length,
        sub: todo.length ? Tn(todo.length, 'Installs the emulators for {n} ticked system', 'Installs the emulators for {n} ticked systems') : P.pick.size ? Tn(P.pick.size, '{n} system ticked', '{n} systems ticked') : '',
        act: async () => { if (await save(todo.length > 0)) { if (todo.length) { toast(T('Installing… Windows may ask once for permission. You can carry on'), 5000); watchQueue(); } setupGo(1); } } };
      return [
        { kind: 'note', label: T('Which consoles do you play? Tick them with {button} and we’ll set them up for you.', { button: btn('a') }) },
        ...queueLine(d.queue),
        ...(todo.length ? [{ kind: 'row', key: 'pick-install', primary: true, label: Tn(todo.length, 'Install emulators for {n} system', 'Install emulators for {n} systems'),
          sub: T('You can carry on while they install'),
          act: async () => { if (await save(true)) { toast(T('Installing… Windows may ask once for permission. You can carry on'), 5000); watchQueue(); } } }] : []),
        ...(mine.length ? [go, { kind: 'head', label: T('On this PC') }, ...mine.map(pickRow)] : []),
        ...(popular.length ? [{ kind: 'head', label: T('Popular') }, ...popular.map(pickRow)] : []),
        // the rest of the systems wait behind one row, so a controller doesn't walk past all of them
        ...(rest.length ? [{ kind: 'row', key: 'pick-more', label: T('More systems'), value: P.moreSystems ? T('Hide') : T('{n} more', { n: rest.length }),
          sub: P.moreSystems ? '' : T('Older consoles, arcade and computers'), act: () => { P.moreSystems = !P.moreSystems; renderPanel(); } }] : []),
        ...(P.moreSystems ? groupRows(rest, pickRow) : []),
        { ...go, key: 'pick-next-end' },
      ];
    }
    case 'setup-extras': {
      const rec = d.extras?.recorder;
      const chosen = rec?.installed || rec?.job && rec.job.state !== 'failed';
      return [
        { kind: 'note', label: T('Optional. Tick one with {button} to install it.', { button: btn('a') }) },
        ...recorderRows(d, true),
        ...extraRows(d, true),
        { ...next, key: 'extras-next', label: chosen ? T('Next') : T('Skip'), sub: chosen ? '' : T('Nothing extra for now') },
      ];
    }
    case 'setup-startup': return [
      { kind: 'note', label: T('Should Ultra Front End start when you sign in to Windows?') },
      ...STARTUP.map(s => ({ kind: 'row', label: s.mode === 'background' ? T('{label} (recommended)', { label: s.label }) : s.label, sub: s.setupSub || s.sub,
        value: startupMode(d) === s.mode ? '✓' : '', act: () => setStartup(s.mode) })),
      ...autologonRows(d, true),
      next,
    ];
    default: return [
      { kind: 'html', html: `<div class="sw-hero"><span class="avatar big">${avatarHTML(prof)}</span><div class="sw-big">${prof.name ? T('You’re all set, {name}', { name: esc(prof.name) }) : T('You’re all set')}</div><p>${T('Press {a} on a game to see its details, {y} for its quick menu, and {lb} / {rb} to switch platforms.', { a: btn('a'), y: btn('y'), lb: btn('lb'), rb: btn('rb') })}</p></div>` },
      { kind: 'row', ic: icon('play'), label: T('Start playing'), primary: true, act: finishSetup },
    ];
  }
}

// Unhide from the Settings list and stay on it, so several games can be brought back in a row.
async function unhideFromList(g) {
  try { await api('/api/game/hide', { id: g.id, hidden: false }); } catch (e) { return toast(e.message); }
  await loadLibrary(); buildRow(false);
  toast(T('{title} is back in your library', { title: g.title }));
  if (!LIB.some(x => x.hidden)) P.side = true;  // the last one: nothing left to highlight here, so back to the categories
  renderPanel();
}
// Only these options change which games there are (the helper rescans for them, and the home row is rebuilt); the rest just save,
// and what they change on screen (the art background, the score badge) is done by the row that toggled them.
const optChangesLibrary = k => /Local$|^cloud|^(onlineCovers|showUninstalled|groupCopies)$/.test(k);
async function setOpt(k) { await work(api('/api/options', { [k]: !P.data.options[k] }), null, null, !optChangesLibrary(k)); }
// Settings › Systems: newer versions of the emulators the app installed. Downloaded ones update by themselves when nothing
// is running; ones with an installer wait here, since their installers may ask Windows for permission.
function emuUpdateRows(d) {
  if (!d.emuUpdates) return [];
  const list = d.emuUpdates.list || [], run = name => api('/api/emulators/update', name ? { name } : {})
    .then(r => { P.data = r; renderPanel(); watchQueue(); toast(name ? T('Updating {name}…', { name }) : T('Updating your emulators…'), 3000); }, e => toast(e.message));
  // each update's own job in the install queue: how far it's got while it runs, and Updated or Failed once it's done
  const jobs = (d.queue?.jobs || []).filter(j => j.update), jobOf = name => [...jobs].reverse().find(j => j.emulator === name);
  const busy = jobs.filter(j => j.state === 'waiting' || j.state === 'installing'), now = jobs.find(j => j.state === 'installing');
  const done = jobs.filter(j => (j.state === 'ready' || j.state === 'failed') && !list.some(u => u.name === j.emulator));
  return [
    { kind: 'head', label: T('Emulator updates') },
    ...list.map(u => { const j = jobOf(u.name), on = j && (j.state === 'waiting' || j.state === 'installing');
      return { kind: on ? 'info' : 'row', key: 'emu-up-' + u.name, ic: icon('download'), label: on ? T('Updating {name}', { name: u.name }) : T('Update {name}', { name: u.name }),
        value: on ? jobValue(j) : j?.state === 'failed' ? T('Try again') : T('Update'),
        sub: on ? (j.state === 'waiting' ? T('Waiting its turn') : j.stage ? progressText(j) : T('Starting…')) : j?.state === 'failed' ? T("Didn't update: {error}", { error: j.error })
          : [u.to && T('New: {version}', { version: u.to }), u.systems.join(', '), u.installer && T('Its installer may ask Windows for permission')].filter(Boolean).join(' · '),
        ...(j?.state === 'installing' ? { bar: j.progress ?? 'busy' } : {}), act: on ? null : () => run(u.name) }; }),
    ...done.map(j => ({ kind: 'info', key: 'emu-done-' + j.emulator, ic: icon(j.state === 'ready' ? 'star' : 'close'), label: j.state === 'ready' ? T('{name} is up to date', { name: j.emulator }) : T("{name} didn't update", { name: j.emulator }),
      value: j.state === 'ready' ? T('Updated') : T('Failed'), sub: j.state === 'ready' ? T('Updated just now') : j.error })),
    ...(list.length > 1 && !busy.length ? [{ kind: 'row', key: 'emu-up-all', label: T('Update all'), value: `${list.length}`, sub: T('One after another, with one Windows prompt for the installers'), act: () => run() }] : []),
    ...(busy.length && jobs.length > 1 ? [{ kind: 'info', key: 'emu-up-progress', label: T('Updating {n} of {total}', { n: jobs.length - busy.length + 1, total: jobs.length }) + (now ? ` · ${now.emulator}` : ''),
      sub: now?.stage ? progressText(now) : T('Starting…'), bar: now?.progress ?? 'busy' }] : []),
    { kind: 'row', key: 'emu-up-check', label: T('Check for emulator updates'),
      sub: d.emuUpdates.checked ? list.length ? T('Checked {when}. Checked every day; downloaded emulators update by themselves', { when: fmtDate(d.emuUpdates.checked) }) : T('Checked {when}: all up to date. Checked every day; downloaded emulators update by themselves', { when: fmtDate(d.emuUpdates.checked) }) : T('Checked every day; downloaded emulators update by themselves'),
      act: () => work(api('/api/emulators/update', { check: true })).then(r => r && toast(r.emuUpdates?.list?.length ? Tn(r.emuUpdates.list.length, '{n} update found', '{n} updates found') : T('Your emulators are up to date'), 3000)) },
  ];
}
// Settings › Systems › Downloads: everything the install queue is doing (emulators, their updates, cores, optional tools,
// launchers, ports): downloading now, waiting in order, done this session, failed. A download can be cancelled but not
// paused: the helper's downloads don't resume (no partial files are kept), so a stopped one would start again from nothing.
const DL_KIND = { update: T('Update'), extra: T('Optional tool'), launcher: T('Game launcher'), emulator: T('Emulator') };
// The games their stores are installing now (INST, from the ping), with their entries in the library
const gameDownloads = () => Object.entries(INST).map(([id, i]) => ({ g: LIB.find(x => x.id === id), i })).filter(x => x.g && needsInstall(x.g));
function downloadsRow(d) {
  const jobs = d.queue?.jobs || [], active = jobs.filter(j => j.state === 'waiting' || j.state === 'installing').length + gameDownloads().filter(x => x.i.state !== 'error').length, failed = downloadsFailed(jobs).length;
  return { kind: 'row', key: 'sys-downloads', ic: icon('download'), label: T('Downloads'), value: active + failed ? String(active + failed) : '',
    sub: [active && Tn(active, '{n} downloading or waiting', '{n} downloading or waiting'), failed && Tn(failed, '{n} failed', '{n} failed')].filter(Boolean).join(' · ') || T('What is installing or updating, and what went wrong'),
    act: () => setView('downloads') };
}
// a failure still shown: not one that has been tried again since (from here or from the system's page)
const downloadsFailed = jobs => jobs.filter(j => j.state === 'failed' && !jobs.some(k => k.id > j.id && k.kind === j.kind && k.emulator === j.emulator));
function downloadRows(d) {
  const jobs = d.queue?.jobs || [], running = jobs.filter(j => j.state === 'installing'), waiting = jobs.filter(j => j.state === 'waiting');
  const done = jobs.filter(j => j.state === 'ready').sort((a, b) => b.finished - a.finished).slice(0, 20), failed = downloadsFailed(jobs);
  const ups = (d.emuUpdates?.list || []).filter(u => !jobs.some(j => j.update === u.name && (j.state === 'waiting' || j.state === 'installing')));
  const cancel = async j => {  // a second A, like every removal
    if (P.confirm !== 'dl-' + j.id) { P.confirm = 'dl-' + j.id; return renderPanel(); }
    const r = await work(api('/api/downloads/cancel', { job: j.id }), null, null, true);
    if (r) { toast(r.result === 'stopping' ? T('Stopping {name}…', { name: j.emulator }) : T('Cancelled {name}', { name: j.emulator }), 3000); watchQueue(); }
  };
  const retry = async j => {
    const r = await work(api('/api/downloads/retry', { job: j.id }), null, null, true);
    if (r) { toast(T('Trying {name} again…', { name: j.emulator }), 3000); watchQueue(); }
  };
  const sure = j => P.confirm === 'dl-' + j.id, again = T('Press {button} again to cancel it. What was downloaded is deleted', { button: btn('a', 1) });
  const row = (j, sub, value) => ({ kind: j.cancellable ? 'row' : 'info', key: 'dl-' + j.id, ic: icon('download'), label: j.emulator, warn: sure(j), value,
    sub: sure(j) ? again : sub, hint: T('Cancel'), act: () => cancel(j) });
  const games = gameDownloads(), none = !running.length && !waiting.length && !done.length && !failed.length && !ups.length;
  return [
    { kind: 'note', label: none && !games.length ? T('Nothing is downloading, waiting or failed right now.') : none ? T('Games download here or in their own store. How far they have got shows here.')
      : T('A download can be cancelled but not paused: one that is stopped starts again from the beginning.') },
    // games handed to their store by Install (or that Steam started by itself): Steam's own figures, the others only that they're installing.
    // One the app downloads itself can be stopped here
    ...(games.length ? [{ kind: 'head', label: T('Games') }, ...games.map(({ g, i }) => ({ kind: 'row', key: 'dlg-' + g.id, ic: icon('pad'), label: g.title,
      value: i.pct != null ? `${i.pct}%` : '', sub: instText(i, g), bar: i.state === 'error' ? undefined : i.pct ?? 'busy', hint: T('Open'), act: () => { if (i.own) return ownDownloadMenu(g.id, g.title); closePanel(); openDetails(g); } }))] : []),
    ...(ups.length ? [{ kind: 'head', label: T('Updates available') }, { kind: 'row', key: 'dl-update-all', ic: icon('download'), label: T('Update all'), value: String(ups.length), hint: T('Update'),
      sub: ups.map(u => u.name).join(', '), act: () => api('/api/emulators/update', {}).then(r => { P.data = r; renderPanel(); watchQueue(); toast(T('Updating your emulators…'), 3000); }, e => toast(e.message)) }] : []),
    ...(running.length ? [{ kind: 'head', label: T('Downloading now') }, ...running.map(j => ({ ...row(j, [DL_KIND[j.kind], j.cancelling ? T('Stopping…') : j.stage ? progressText(j) : T('Starting…'),
      !j.cancellable && !j.cancelling && T('Can’t be stopped just now')].filter(Boolean).join(' · '), j.progress != null ? `${Math.floor(j.progress)}%` : ''), bar: j.progress ?? 'busy' }))] : []),
    ...(waiting.length ? [{ kind: 'head', label: T('Waiting') }, ...waiting.map((j, i) => row(j, [DL_KIND[j.kind], T('Number {n} in line', { n: i + 1 })].join(' · '), T('Waiting')))] : []),
    ...(done.length ? [{ kind: 'head', label: T('Finished this session') }, ...done.map(j => ({ kind: 'info', key: 'dl-' + j.id, ic: icon('star'), label: j.emulator, value: T('Done'),
      sub: j.kind === 'update' ? j.version ? T('Updated to {version}', { version: j.version }) : T('Updated') : T('Installed') }))] : []),
    ...(failed.length ? [{ kind: 'head', label: T('Failed') }, ...failed.map(j => ({ kind: 'row', key: 'dl-' + j.id, ic: icon('close'), label: j.emulator, value: T('Try again'), hint: T('Try again'),
      sub: T('Didn’t finish: {error}', { error: j.error }), act: () => retry(j) }))] : []),
    { kind: 'row', label: T('Back'), act: () => setView(subReturn()) },
  ];
}
// Settings › Libraries › Add games from a folder of shortcuts: the helper lists the .lnk and .url files directly in the chosen
// folder, each with its target (or why it can't be added); the ticked ones are added as if each had been added on its own.
async function addShortcuts() {
  const path = await pickPath('dir', T('Choose a folder of shortcuts'), null, null, T('Only the shortcuts directly in it are listed'));
  if (path === null) return;
  const r = await work(api('/api/shortcuts/list', { path }), null, null, true);
  if (!r || r.cancelled) return;
  P.sc = { ...r, ticked: new Set(r.items.filter(i => i.ok).map(i => i.file)) };
  setView('shortcuts');
}
function shortcutRows() {
  const sc = P.sc, back = { kind: 'row', label: T('Back'), act: () => setView(subReturn()) };
  if (!sc) return [back];
  const n = sc.ticked.size, left = [sc.more && Tn(sc.more, '{n} more shortcut was left out: only the first 300 are listed', '{n} more shortcuts were left out: only the first 300 are listed'),
    sc.web && Tn(sc.web, '{n} web link was left out', '{n} web links were left out')].filter(Boolean);
  const add = async () => {
    if (!n) return toast(T('Tick at least one game first'), 2500);
    const r = await work(api('/api/shortcuts/add', { path: sc.folder, files: [...sc.ticked] }));
    if (!r) return;
    toast(r.added ? Tn(r.added, 'Added {n} game', 'Added {n} games') : T('Nothing was added'), 3000);
    P.sc = null; setView('libraries');
  };
  return [
    { kind: 'note', label: sc.items.length ? T('Shortcuts in {folder}. Press {button} on one to tick or untick it. Nothing is started.', { folder: sc.folder, button: btn('a') }) : T('No .lnk or .url shortcuts directly in {folder}.', { folder: sc.folder }) },
    ...(left.length ? [{ kind: 'note', label: left.join('. ') }] : []),
    ...(sc.items.length ? [
      { kind: 'row', key: 'sc-add', primary: true, ic: icon('library'), label: n ? Tn(n, 'Add {n} game', 'Add {n} games') : T('Add games'), sub: n ? T('To your library, like adding each one on its own') : T('Nothing is ticked'), hint: T('Add'), act: add },
      { kind: 'row', key: 'sc-all', label: n ? T('Untick all') : T('Tick all'), hint: n ? T('Untick all') : T('Tick all'),
        act: () => { sc.ticked = n ? new Set() : new Set(sc.items.filter(i => i.ok).map(i => i.file)); renderPanel(); } },
    ] : []),
    ...sc.items.map(i => ({ kind: 'row', key: 'sc-' + i.file, ic: icon(i.ok ? 'pad' : 'close'), label: i.name, value: sc.ticked.has(i.file) ? '✓' : '',
      sub: i.ok ? i.target : [i.reason, i.target].filter(Boolean).join(' · '), hint: i.ok ? (sc.ticked.has(i.file) ? T('Untick') : T('Tick')) : T('Why not'),
      act: () => { if (!i.ok) return toast(i.reason, 3500); sc.ticked.has(i.file) ? sc.ticked.delete(i.file) : sc.ticked.add(i.file); renderPanel(); } })),
    back,
  ];
}
async function addLib(kind) {
  const paths = await libPaths(kind); if (!paths) return;
  const r = await work(api('/api/libraries/add', { kind, ...paths }));
  if (r?.added) toast(kind === 'folder' ? T('Folder added: Play opens it') : Tn(r.count, 'Added {name}: {n} game', 'Added {name}: {n} games', { name: r.added }), 3000);
}
// Run a request, then refresh the panel and the game row.
async function work(promise, okMsg, nextView, keepRow) {  // keepRow: the games didn't change, so leave the library and home row alone
  P.working = true; P.workingAt = Date.now(); renderPanel();
  try {
    const r = await promise;
    P.data = r && r.options ? r : await api('/api/settings');
    if (okMsg) toast(okMsg);
    if (nextView) P.view = nextView;
    P.confirm = null;
    if (!keepRow) { await loadLibrary(); buildRow(true); }
    return r;
  } catch (e) { toast(e.message, Math.max(4000, e.message.length * 60)); }  // long enough to read
  finally { P.working = false; renderPanel(); }
}
function renderPanel() {
  if (!P.open) return;
  const typed = {};
  document.querySelectorAll('#panel input').forEach(i => typed[i.dataset.id] = i.value);
  // artwork is told apart by its picture: many pieces share a label ("by" the same artist, or libretro)
  const rowKey = it => it && (it.key || it.id || (it.kind === 'thumb' && it.thumb) || it.label);
  const was = P.focusKey || (P.drawn === P.view ? rowKey(P.items?.[P.focusIdx?.[P.focus]]) : null);
  P.focusKey = null;
  P.items = macRows(panelItems()).map(withChoices);
  const focusable = P.items.map((it, i) => ['row', 'input', 'thumb'].includes(it.kind) ? i : -1).filter(i => i >= 0);
  const same = was ? focusable.findIndex(i => rowKey(P.items[i]) === was) : -1;  // the highlight stays on its row when rows come or go
  P.focus = clamp(same >= 0 ? same : P.focus, 0, focusable.length - 1);
  P.drawn = P.view;
  P.focusIdx = focusable;
  const page = pageMode(), inSide = page && P.side;
  document.body.classList.toggle('settings-page', page);
  if (page) {
    if (SETTINGS.some(c => c.id === catOf(P.view))) P.cat = catOf(P.view);  // Settings opens on it again next time
    $('#panel .pside').innerHTML = `<b class="pcat-lr">${btn('lb')}</b>` + SETTINGS.map(c => `<div class="pcat${catOf(P.view) === c.id ? ' cur' : ''}${inSide && catOf(P.view) === c.id ? ' sel' : ''}" data-cat="${c.id}">${icon(c.icon)}<span>${c.label}</span></div>`).join('') + `<b class="pcat-lr">${btn('rb')}</b>`;
    $('#panel .pbox').dataset.word = T('Settings');
    $('#panel .pside .pcat.cur')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });  // on a narrow screen or at a large UI scale the row scrolls
  }
  let title = { steam: T('Connect Steam'), spotify: T('Connect Spotify'), epic: T('Connect Epic Games'), sgdb: T('Connect SteamGridDB'), ra: T('Connect RetroAchievements'), itad: T('Connect IsThereAnyDeal'), gog: T('Connect GOG wishlist'), avatar: T('Profile icon'), 'addon-store': T('Add-on store'), languages: T('More languages'), timezone: T('Time zone'), scores: T('Review scores'), homeapp: T('Windows full-screen mode home app'), windows: T('Windows and drivers'), wake: T('What can wake this PC'), system: P.system, 'add-system': T('Add a system'),
    downloads: T('Downloads'), shortcuts: T('Add games from shortcuts'), service: GAME_SERVICES.find(s => s.id === P.service)?.name, game: P.game?.title, saves: T('Save backups · {title}', { title: P.game?.title }), launchopts: T('Launch options · {title}', { title: P.game?.title }), sbs: T('Play side by side · {title}', { title: P.game?.title }),
    art: `${P.artKind === 'logo' ? T('Logo') : P.artKind === 'hero' ? T('Background') : T('Cover')} · ${P.game?.title}` }[P.view] || SETTINGS.find(c => c.id === P.view)?.label || '';
  if (P.br) title = P.br.title;
  $('#panel .ptitle').innerHTML = P.setup && setupSteps().includes(P.view) && !P.br
    ? `<span class="psteps"><span>${setupSteps().map((s, i) => `<i class="${s === P.view ? 'on' : setupSteps().indexOf(P.view) > i ? 'done' : ''}"></i>`).join('')}</span><em>${T('{done} of {total}', { done: setupSteps().indexOf(P.view) + 1, total: setupSteps().length })}</em></span>${esc(SETUP_TITLES[P.view])}`
    : esc(title);
  $('#panel .pbox').classList.toggle('wide', P.view === 'art');
  $('#panel .pbox').classList.toggle('sub', !!(page && (SUB_VIEW[P.view] || P.br)));  // a page under a category has its own title
  $('#panel .pbox').classList.toggle('hero', !!P.setup && (P.view === 'setup-welcome' || P.view === 'setup-done'));
  if (P.setup && setupSteps().includes(P.view)) $('#panel').dataset.step = P.view; else delete $('#panel').dataset.step;  // each step of the guide has its own colour  // (the card keeps its size; these two sit in the middle of it)
  // Moving the highlight only moves the highlight: rewriting the list restarted every animated preview and redrew every
  // picture, which flickered. The list is written again only when what it shows has changed.
  const selI = inSide ? -1 : focusable[P.focus], list = $('#panel .plist');
  // rows between headings sit together in one box, like a console's settings list
  const inBox = it => it && !['head', 'html', 'note', 'thumb'].includes(it.kind);
  const draw = s => P.items.map((it, i) => {
    const html = drawItem(it, i, s);
    return !inBox(it) ? html : `${inBox(P.items[i - 1]) ? '' : '<div class="pgroup">'}${html}${inBox(P.items[i + 1]) ? '' : '</div>'}`;
  }).join('');
  const drawItem = (it, i, s) => {
    const on = s === i ? ' sel' : '';
    // consecutive thumbs share one grid container
    if (it.kind === 'thumb') return `${P.items[i - 1]?.kind === 'thumb' ? '' : `<div class="pthumbs${P.view === 'avatar' ? ' avatars' : P.artKind === 'logo' ? ' logos' : P.artKind === 'hero' ? ' wide' : ''}">`}<div class="pthumb${on}" data-i="${i}" title="${esc(it.label || '')}">${it.html || (/\.webm(\?|$)/i.test(it.thumb || '')
      // SteamGridDB previews its animated art as short videos: they play here, silent and looping, as the art will
      ? `<video src="${esc(it.thumb)}" muted autoplay loop playsinline preload="auto"></video>`
      : `<img src="${esc(it.thumb)}" alt="" loading="lazy">`)}${it.badge ? `<b class="pbadge">${esc(it.badge)}</b>` : ''}</div>${P.items[i + 1]?.kind === 'thumb' ? '' : '</div>'}`;
    if (it.kind === 'head') return `<div class="phead">${esc(it.label)}</div>`;
    if (it.kind === 'html') return it.html;
    if (it.kind === 'note') return `<div class="pnote${it.warn ? ' warn' : ''}${it.narrow ? ' pn-narrow' : ''}">${esc(it.label)}</div>`;
    if (it.kind === 'input') return `<label class="prow pinput${on}" data-i="${i}"><span>${esc(it.label)}<i class="pkb">${icon('keyboard')}${T('{button} opens the keyboard', { button: btn('a') })}</i></span><input data-id="${it.id}"${it.secret ? ' type="password"' : ''} value="${esc(typed[it.id] ?? it.value)}" placeholder="${esc(it.placeholder)}"${it.max ? ` maxlength="${it.max}"` : ''} spellcheck="false" autocomplete="off"></label>`;
    const logo = it.logo || it.img;  // logos are drawn white through a mask; a name with an extension is used as-is
    const lead = logo ? `<span class="ticon plogo ${logo.split('.')[0]}" style="--logo:url(assets/platforms/${logo.includes('.') ? logo : logo + '.svg'})"></span>`
      : it.ic ? `<span class="pic">${it.ic}</span>` : (it.kind === 'row' || it.kind === 'info') && !it.thumb ? `<span class="pic">${icon(rowIcon(it.label))}</span>` : '';
    const tickd = logo && /✓/.test(it.value || '');  // connected or installed: a tick on its logo too (the setup guide shows it)
    return `<div class="prow${on}${tickd ? ' tickd' : ''}${it.kind === 'info' ? ' info' : ''}${it.primary ? ' primary' : ''}${it.warn ? ' warn' : ''}${it.lite ? ' lite' : ''}" data-i="${i}">${it.bar === 'busy' ? '<div class="pbar busy" style="overflow:hidden"><i style="width:30%"></i></div>' : it.bar != null ? `<div class="pbar"><i style="width:${it.bar}%"></i></div>` : ''}<div class="prow-main">${lead ? `<span class="picon-slot">${lead}</span>` : ''}<div><div class="pl">${esc(it.label)}</div>${it.sub ? `<div class="ps">${esc(it.sub)}</div>` : ''}</div></div>${it.vhtml ? `<div class="pv">${it.vhtml}</div>` : it.value ? `<div class="pv">${esc(it.value)}</div>` : ''}</div>`;
  };
  const plain = padText(draw(-1)), rows = P.items.map((it, i) => padText(drawItem(it, i, -1))), had = P.listPlain && list.children.length ? P.listRows || [] : [];
  // An install counting up changes a row's words and its bar twice a second: those change in place. Writing the list again
  // each time started every row and its highlight afresh, which flickered.
  const inPlace = had.length > 0 && had.length === rows.length && rows.every((r, i) => r === had[i] || (inBox(P.items[i]) && syncRow(list.querySelector(`[data-i="${i}"]`), r)));
  if ((plain === P.listPlain || inPlace) && list.children.length) list.querySelectorAll('[data-i]').forEach(e => e.classList.toggle('sel', +e.dataset.i === selI));
  else list.innerHTML = padText(draw(selI));
  P.listPlain = plain; P.listRows = rows;
  $('#panel .pbusy').classList.toggle('on', P.working);
  // Settings shows one explanation at a time, under the list: the highlighted row's, or the category's while choosing one
  // (a box beside the list on a wide screen, with the row's name, icon and value; a line under it on a narrow one)
  const helpOf = P.items[selI], help = $('#panel .phelp'), helpCat = SETTINGS.find(c => c.id === catOf(P.view));
  const helpNow = helpOf?.vhtml || (helpOf?.value ? esc(helpOf.value) : '');
  const helpIc = inSide || !helpOf ? (helpCat ? icon(helpCat.icon) : '') : helpOf.ic || ((l => l ? `<span class="ticon plogo ${l.split('.')[0]}" style="--logo:url(assets/platforms/${l.includes('.') ? l : l + '.svg'})"></span>` : '')(helpOf.logo || helpOf.img)) || icon(helpOf.kind === 'input' ? 'keyboard' : rowIcon(helpOf.label));  // (a row with a store's logo shows that logo)
  const helpHTML = !page ? '' : padText(inSide || !helpOf
    ? (helpCat ? `${rowPreview(null, helpIc, helpCat.id)}<b class="ph-t">${helpCat.label}</b><span class="ph-d">${esc(helpCat.about || '')}</span>` : '')
    : `${rowPreview(helpOf, helpIc)}<b class="ph-t">${esc(helpOf.label || '')}</b><span class="ph-d">${esc(helpOf.sub || '')}</span>` +
      (P.view === 'pad' && !P.br ? (/^pm-/.test(helpOf.key || '') ? `<span class="ph-x">${esc(T('Choose what each button does in Ultra Front End’s own screens. A button that already does something swaps places with it. This never changes the buttons in a game. Keyboard keys stay as they are, and holding View and Start for 3 seconds on Home puts everything back.'))}</span>` : `<span class="ph-x padlive">${T('Checking…')}</span>`) : '') +
      (helpOf.more ? `<span class="ph-x">${esc(helpOf.more)}</span>` : '') +
      (helpNow ? `<span class="ph-v"><i>${T('Now')}</i><b>${helpNow}</b></span>` : ''));
  // (a row with a bar is counting up: its words change under the picture, and the picture stays as it is instead of starting again)
  const helpAt = helpOf?.bar != null && !inSide ? P.view + '|' + rowKey(helpOf) : '', helpStage = help.querySelector(':scope > .ph-stage');
  if (helpAt && helpAt === P.helpAt && P.helpHTML !== helpHTML && helpStage) {
    const t = document.createElement('template'); t.innerHTML = helpHTML; t.content.querySelector('.ph-stage')?.remove();
    [...help.childNodes].forEach(n => n !== helpStage && n.remove()); help.append(t.content); P.helpHTML = helpHTML;
  } else if (P.helpHTML !== helpHTML || (helpHTML && !help.firstChild)) { help.innerHTML = helpHTML; P.helpHTML = helpHTML; mountPreview(help.querySelector('.ph-stage')); }
  P.helpAt = helpAt;
  help.classList.toggle('warn', !!(page && !inSide && helpOf?.warn));
  // on the page's own clock (startTime 0), so the bar slides on smoothly when the rows are drawn again
  document.querySelectorAll('#panel .pbar.busy i').forEach(i => { if (!i.getAnimations().length) i.animate([{ transform: 'translateX(-100%)' }, { transform: 'translateX(334%)' }], { duration: 1400, iterations: Infinity, easing: 'ease-in-out' }).startTime = 0; });  // (once per bar: a bar kept between draws keeps its own)
  const cur = $('#panel .plist .sel');
  // only when the highlight moved: an install's progress redraws twice a second, and scrolling back each time held the
  // list on its row so it couldn't be scrolled with the mouse or by touch
  const at = P.view + '|' + (selI >= 0 ? rowKey(P.items[selI]) || selI : '');
  if (at !== P.scrolledTo) {
    // on the first or last choice, go right to that end: rows that can't be chosen sit above and below, and a controller has no other way to them
    if (list && cur && !inSide) { if (P.focus === 0) list.scrollTop = 0; else if (P.focus === P.focusIdx.length - 1) list.scrollTop = list.scrollHeight; }
    cur?.scrollIntoView({ block: 'nearest' }); P.scrolledTo = at;
  }
  const input = cur?.querySelector('input');
  if (input && !SR.open) { input.focus(); input.setSelectionRange(input.value.length, input.value.length); }  // typing goes on the end
  else document.activeElement?.blur?.();  // under the on-screen keyboard, real keys type there
}
// The same row with other words or another length of bar: those are changed on the row that is there. False when more
// than that differs (its name, its icon, a bar or a value that came or went), and the list is written again.
function syncRow(el, html) {
  const t = document.createElement('template'); t.innerHTML = html;
  const n = t.content.firstElementChild, part = (e, s) => e.querySelector(s);
  if (!el || !n || [...el.classList].filter(c => c !== 'sel').join(' ') !== n.className.trim()) return false;
  if (['.picon-slot', '.pl'].some(s => part(el, s)?.innerHTML !== part(n, s)?.innerHTML)) return false;
  if (['.pbar', '.ps', '.pv'].some(s => !part(el, s) !== !part(n, s)) || part(el, '.pbar')?.className !== part(n, '.pbar')?.className) return false;
  ['.ps', '.pv'].forEach(s => { const a = part(el, s), b = part(n, s); if (a && a.innerHTML !== b.innerHTML) a.innerHTML = b.innerHTML; });
  const a = part(el, '.pbar:not(.busy) i'), b = part(n, '.pbar:not(.busy) i'); if (a && b) a.style.width = b.style.width;
  return true;
}
function enterContent() {
  if (!P.focusIdx?.length) return;
  P.side = false; P.focus = 0; P.confirm = null; tick(700, .05); renderPanel();
}
const thumbCols = () => { const els = [...document.querySelectorAll('#panel .pthumb')]; return els.filter(e => e.offsetTop === els[0]?.offsetTop).length || 1; };
function focusOn(n) { if (n === P.focus) return; P.focus = n; P.confirm = null; tick(640, .04); renderPanel(); }
function panelMove(dy) {
  P.mapping = false;
  if (pageMode() && P.side) return dy > 0 ? enterContent() : undefined;  // the categories are a row across the top: down goes into the page
  const toCats = () => { P.side = true; P.confirm = null; tick(640, .04); renderPanel(); };
  const cats = pageMode() && dy < 0 && !SUB_VIEW[P.view] && !P.br;  // up from the top of the page goes back to them
  if (!P.focusIdx?.length) return cats ? toCats() : undefined;
  if (cats && (P.focus === 0 || (P.items[P.focusIdx[P.focus]]?.kind === 'thumb' && P.focus < thumbCols() && P.items[P.focusIdx[0]]?.kind === 'thumb'))) return toCats();
  const thumbs = P.focusIdx.map((i, f) => P.items[i].kind === 'thumb' ? f : -1).filter(f => f >= 0);
  const t = thumbs.indexOf(P.focus);
  if (t >= 0) {  // in the artwork grid, up/down moves a whole row
    const cols = thumbCols(), nt = t + dy * cols;
    if (nt >= 0 && nt < thumbs.length) return focusOn(thumbs[nt]);
    if (dy > 0 && Math.floor(t / cols) < Math.floor((thumbs.length - 1) / cols)) return focusOn(thumbs[thumbs.length - 1]);
    return focusOn(clamp((dy > 0 ? thumbs[thumbs.length - 1] : thumbs[0]) + dy, 0, P.focusIdx.length - 1));
  }
  focusOn(clamp(P.focus + dy, 0, P.focusIdx.length - 1));
}
// Settings rows without an icon of their own get one from what they're about, so every row lines up with one (read from the English text, so it's the same icon in every language)
const ROW_ICONS = [[/game name at the top/i, 'eye'], [/profile pin|ask for the pin/i, 'lock'], [/profile icon|use a picture|use my initial/i, 'image'], [/^save name$/i, 'check'], [/^play stats$/i, 'star'],
  [/^power mode$/i, 'bolt'], [/^processor limit$/i, 'sliders'], [/^processor boost$/i, 'rocket'], [/open after sleep/i, 'sun'], [/what can wake/i, 'moon'],  // each its own picture, before the broad words below
  [/disturb|notification/i, 'bellOff'], [/sign in to windows/i, 'user'], [/start with windows|startup|restart|shut ?down|sleep|power/i, 'power'],
  [/keep games on screen|full ?screen|borderless|window/i, 'wide'], [/xbox button|controller|button|gamepad|stick|vibrat|motion/i, 'pad'],
  [/friend/i, 'friends'], [/account|profile|name|sign in|steam id|login/i, 'user'], [/hidden|show games|uninstalled|not installed/i, 'eye'],
  [/installed|steam games|library|libraries|games found|scan/i, 'library'], [/scale|size|zoom/i, 'sliders'], [/icon|logo|art|cover|picture|wallpaper|background|screenshot/i, 'image'],
  [/sound|volume|music|audio|theme song/i, 'volume'], [/update|download|version|install/i, 'download'], [/weather|language|region|time zone|clock/i, 'globe'],
  [/folder|location|path|drive/i, 'folder'], [/record|video|capture|album|clip/i, 'album'], [/performance|fps|overlay|hud/i, 'bolt'],
  [/dark|night|theme|colour|color/i, 'moon'], [/reset|clear|restore|forget|remove|delete/i, 'reset'], [/news/i, 'news'], [/search/i, 'search'],
  [/keyboard|typ/i, 'keyboard'], [/count|usage|stats|about|help|licen/i, 'info'], [/link|connect|web/i, 'link']];
const rowIcon = label => (ROW_ICONS.find(([re]) => re.test(enOf(label || ''))) || [, 'settings'])[1];
function setUiVolume(change) {
  S.uiVolume = clamp((S.uiVolume ?? 60) + change, 0, 100); S.sound = true;  // changing the level while they're off switches them on
  save(); tick(760, .08); renderPanel();  // the tick lets you hear the new level
}
function setAccent(id) {
  S.accent = id;
  applyAccent(); save(); sendPadMap(); tick(760, .08); renderPanel();  // (sendPadMap also tells the helper the colour, for its on-screen display)
}
function setDim(minutes) {
  S.dimMin = minutes;
  save(); tick(760, .08); renderPanel();
}
function setUiScale(value) {
  S.uiScale = value;
  applyScale(); save(); tick(760, .08); renderPanel();
}
// Settings' box beside the list opens with a small live picture of what the highlighted setting does. It is the real
// interface in miniature, not a drawing of it: a copy of the home screen as it is now (the same covers, name, clock and
// tabs), or of Quick Access over the game on the home row, placed in a shadow root with the app's own stylesheets and
// scaled down. Each scene then shows the one thing its setting changes. The copy is inert: nothing in it can be pressed,
// and nothing in it is read by the rest of the app. A row with no scene of its own shows its icon.
// What each Settings row shows in the box beside the list: every row has a picture of its own. A row is known by its key
// first, then by its (English) name; one with neither shows its page's picture, and failing that its category's.
const KEY_SCENES = { autologon: 'signin', homeapp: 'homeapp', lang: 'lang', 'lang-more': 'lang', pin: 'pin', rec: 'rec', pm: 'perf', 'pm-mode': 'perfmode', 'pm-app': 'perfhome',
  'sv-on': 'saves', 'sv-keep': 'keep', 'sv-find': 'findsave', 'sv-open': 'savefolder', 'sys-downloads': 'dlqueue', 'emu-up-check': 'emuup', 'sys-add': 'addsys',
  'pm-ok': 'b-ok', 'pm-back': 'b-back', 'pm-options': 'b-menu', 'pm-alt': 'b-alt', 'pm-prevTab': 'b-prev', 'pm-nextTab': 'b-next', 'pm-pageUp': 'b-up', 'pm-pageDown': 'b-down',
  'pm-system': 'b-qa', 'pm-swap': 'b-swap', 'pm-reset': 'b-reset', 'addon-weather': 'weather', 'addon-bambu': 'printer', 'addon-themes': 'music',
  'bk-acc': 'bkacc', 'bk-make': 'bkmake', 'bk-choose': 'bkrestore', 'tz-auto': 'clock', 'tz-regions': 'back', 'ha-back': 'back',
  'addon-store': 'store', 'store-guide': 'storeguide', 'store-again': 'icon', 'prof-saves': 'profsaves', 'prof-emu': 'profemu', 'prof-pcsaves': 'pcsaves' };
const KEY_PREFIX = [[/^launcher-/, 'launcher'], [/^add-/, 'sysadd'], [/^tz-/, 'tz'], [/^store-/, 'storeitem'], [/^addon-.+-(\d+|remove)$/, 'icon'], [/^addon-/, 'addon']];  // (an add-on's own rows show their icons)
const ROW_SCENES = [[/^intro$/i, 'intro'], [/start with windows/i, 'boot'], [/sign in to windows|stop signing in/i, 'signin'], [/full-screen mode home app|developer settings|full-screen settings/i, 'homeapp'],
  [/low battery/i, 'batt'], [/stay awake/i, 'awake'], [/^downloads$/i, 'dlqueue'], [/game sound|sound and no input/i, 'duck'], [/do not disturb/i, 'dnd'],
  [/keep games on screen/i, 'qa'], [/xbox button/i, 'qaguide'], [/own overlay/i, 'steamov'], [/quick-menu button/i, 'mapbtn'],
  [/several stores/i, 'merge'], [/aren’t installed/i, 'notinst'], [/installed steam/i, 'steaminst'], [/rescan/i, 'rescan'],
  [/use the steam on this pc/i, 'thispc'], [/^(\d\. )?open .*(sign-in|page|settings)$|^open (steamgriddb|isthereanydeal)$|project page/i, 'web'], [/paste|api key|profile link|^username$/i, 'field'], [/^connect$/i, 'connect'],
  [/^(back|cancel|up one level|all regions)$/i, 'back'],
  [/^connect (steam|epic games)$/i, 'acct'], [/gog wishlist/i, 'wish'], [/^connect steamgriddb/i, 'sgdb'], [/^steamgriddb/i, 'sgdbgrid'], [/isthereanydeal/i, 'deal'], [/retroachievements/i, 'ra'],
  [/^(steam|epic games|ea app|ubisoft connect|gog|rockstar games|battle\.net|amazon games|xbox)$/i, 'lib'],
  [/^geforce now$/i, 'gfn'], [/^xbox cloud gaming$/i, 'xcloud'], [/^ps remote play$/i, 'remote'], [/^moonlight$/i, 'moon'],
  [/rom folder and emulator/i, 'romemu'], [/roms folder|use c:.*roms/i, 'roms'], [/folder of pc games|add games folder/i, 'pcfolder'], [/add a single game|add a game or launcher/i, 'single'],
  [/folder of shortcuts/i, 'shortcuts'], [/^\+ add a folder$/i, 'addfolder'], [/find installed emulators/i, 'findemu'], [/^\+ add a system$|^more systems$/i, 'addsys'],
  [/^ui scale/i, 'scale'], [/accent/i, 'accent'], [/home layout/i, 'layout'], [/dim when idle/i, 'dim'], [/platform icons/i, 'tabs'], [/status icons/i, 'status'], [/store badge/i, 'badge'], [/ui sounds/i, 'sound'], [/theme music/i, 'music'],
  [/^performance overlay/i, 'perf'], [/show in games/i, 'perfmode'], [/show in ultra front end/i, 'perfhome'], [/video recording/i, 'rec'],
  [/^power mode$/i, 'powermode'], [/^processor (limit|boost)$/i, 'proc'], [/open after sleep/i, 'boot'],
  [/^your name$/i, 'name'], [/^save name$/i, 'savename'], [/profile icon/i, 'avatar'], [/profile pin/i, 'pin'], [/use a picture/i, 'picture'], [/use my initial/i, 'initial'], [/time zone/i, 'clock'], [/^play stats$/i, 'stats'],
  [/back up pc game saves|^game saves$|^pc game saves$|emulator settings|^your data$/i, 'saves'], [/backups kept/i, 'keep'], [/find save folders|find the save folder/i, 'findsave'], [/backups folder|saves folder/i, 'savefolder'],
  [/include account sign-ins/i, 'bkacc'], [/back up settings/i, 'bkmake'], [/restore settings|undo the last restore/i, 'bkrestore'], [/controller tester/i, 'padtest'], [/reset buttons/i, 'b-reset'], [/swap select/i, 'b-swap'],
  [/review scores/i, 'scores'], [/metacritic/i, 'sc-meta'], [/^steam reviews$/i, 'sc-steam'], [/^user score$/i, 'sc-user'], [/opencritic/i, 'sc-open'], [/find artwork/i, 'findart'], [/full-screen game art|^artwork and info$/i, 'art'],
  [/^weather$/i, 'weather'], [/^bambu lab$/i, 'printer'], [/add-ons folder/i, 'addonfolder'], [/check for emulator updates|^update all$/i, 'emuup'], [/^version /i, 'update'],
  [/windows and drivers/i, 'windrv'], [/setup guide/i, 'setup'], [/what can wake/i, 'wake'], [/device manager/i, 'devmgr'], [/trademarks/i, 'marks'], [/licences/i, 'doc'], [/^language$/i, 'lang']];
const VIEW_SCENES = { steam: 'connect', spotify: 'connect', epic: 'connect', ra: 'connect', itad: 'connect', gog: 'connect', sgdb: 'connect', avatar: 'avatarpick', timezone: 'tz', scores: 'detail', 'add-system': 'sysadd',
  wake: 'wakedev', downloads: 'dlqueue', homeapp: 'homeapp', windows: 'windrv', system: 'system', shortcuts: 'shortcuts', 'addon-store': 'store', languages: 'lang' };
const CAT_ROWS = { accounts: 'lib', libraries: 'folderlib', systems: 'system', hidden: 'hidden', addons: 'addon' };  // a row with nothing of its own, by its category (else its icon in a ring)
const CAT_SCENES = { general: 'home', profile: 'name', accounts: 'lib', libraries: 'folderlib', systems: 'tabs', pad: 'padtest', artwork: 'art', hidden: 'notinst', addons: 'addon', about: 'about' };  // a category itself
const PV_GAME = new Set(['qa', 'duck', 'dnd', 'perf', 'rec', 'batt', 'qaguide', 'b-qa', 'steamov', 'perfmode']);  // shown over a game
// The scenes that show the interface itself (the home screen, Quick Access, the game page, what sits over a game). Every other
// one is a single focused picture in front of the home screen, which sits blurred and dark behind it.
const PV_REAL = new Set([...PV_GAME, 'home', 'perfhome', 'launch', 'detail', 'art', 'intro', 'layout', 'dim', 'boot', 'awake', 'tabs', 'status', 'clock']);
const PV = { css: null, timer: 0, row: null };
function rowPreview(it, ic, cat) {
  const en = it ? enOf(it.label || '') : '', k = it?.key || '';
  let scene = it ? KEY_SCENES[k] || (KEY_PREFIX.find(([re]) => re.test(k)) || [])[1] || (ROW_SCENES.find(([re]) => re.test(en)) || [])[1] || VIEW_SCENES[P.view] || CAT_ROWS[catOf(P.view)] || 'icon' : CAT_SCENES[cat];
  PV.row = it || null;  // (the picture is made for this row: its logo, its key, its value)
  if (scene === 'layout' && SH.on) scene = 'home';
  return `<span class="ph-stage"${scene ? ` data-scene="${scene}"` : ''}><span class="pv-big">${ic}</span></span>`;
}
// The app's stylesheets, once, for the copies: "body" in a selector becomes the copy's own root, so the rules that hang
// off the page's state (a layout, an open menu) work on the copy alone
function pvSheets() {
  return PV.css ||= Promise.all(['styles.css', 'quickaccess.css'].map(u => fetch(u).then(r => r.text()))).then(ts => ts.map(t => {
    const s = new CSSStyleSheet(); s.replaceSync(t.replace(/(^|[\s,>+~(}])body(?=[.:\s,{>\[#])/g, '$1.pvs')); return s;
  }));
}
const pvFit = () => { const h = $('#panel .pv-host'); if (h) h.style.transform = `scale(${h.parentNode.clientHeight / innerHeight})`; };
addEventListener('resize', pvFit);
async function mountPreview(st) {
  clearInterval(PV.timer);
  const scene = st?.dataset.scene;
  if (!scene || !window.CSSStyleSheet || !st.attachShadow || !st.clientHeight) return;  // (no picture on a screen too narrow for the box)
  let sheets; try { sheets = await pvSheets(); } catch { PV.css = null; return; }
  if (!st.isConnected || st.querySelector('.pv-host')) return;
  const host = document.createElement('div'); host.className = 'pv-host';
  const sh = host.attachShadow({ mode: 'open' }); sh.adoptedStyleSheets = sheets;
  const pvs = document.createElement('div'), cam = document.createElement('div');
  pvs.className = `pvs pvs-${scene} ` + [...document.body.classList].filter(c => !/^(settings-page|ptr|touch|idle)$|-open$|^zone-/.test(c)).join(' ') + ' zone-0';  // (the home screen as it is with the covers in focus, wherever the focus was left)
  if (!PV_REAL.has(scene)) pvs.classList.add('pvs-focus');
  pvs.style.fontSize = getComputedStyle(document.body).fontSize;
  cam.className = 'pvc';
  const at = idx(), g = S.list[at] || S.list[0] || LIB[0], ic = st.querySelector('.pv-big')?.innerHTML || '';
  const n = (k, h = '<i></i>') => Array.from({ length: k }, () => h).join('');
  if (PV_GAME.has(scene)) cam.innerHTML = `<div class="pvg" style="--cover:url(&quot;${esc(g?.cover || '')}&quot;)"><i></i></div>`;
  else {
    for (const sel of ['#world', 'header', 'main', 'footer']) { const el = $(sel); if (el) cam.appendChild(el.cloneNode(true)); }
    const skies = [...document.querySelectorAll('#world canvas')];
    cam.querySelectorAll('#world canvas').forEach((c, i) => { try { c.getContext('2d').drawImage(skies[i], 0, 0); } catch { /* a canvas that can't be copied stays clear */ } });
    const strip = !!cam.querySelector('#strip .tile');
    cam.querySelectorAll('.tile').forEach((t, i) => {  // (the home row keeps only the covers in view; each cover knows its place, for the scenes that bring them in one by one)
      if (!strip) { t.style.setProperty('--i', i % 12); return; }
      if (Math.abs(i - at) > 8) { t.innerHTML = ''; return; }
      t.style.setProperty('--i', i - at + 3);
      if (scene === 'badge' && !t.querySelector('.st-badge')) { const logo = S.list[i] && storeLogo(S.list[i]); if (logo) t.querySelector('.mirror')?.insertAdjacentHTML('beforebegin', `<i class="st-badge"><b style="--logo:url(assets/platforms/${logo}.svg);--r:${WORDMARK[logo] || 1}"></b></i>`); }
    });
    cam.querySelectorAll('video, audio').forEach(v => v.remove());
    cam.querySelectorAll('#buttons .sel').forEach(b => b.classList.remove('sel'));
    const cs = cam.querySelector('#strip'), cx = /translateX\((-?[\d.]+)px\)/.exec(cs?.style.transform || '');  // the row was placed for the real screen's width: the copy is 16:9, so it moves across by half the difference
    if (cx) cs.style.transform = `translateX(${+cx[1] - (innerWidth - innerHeight * 16 / 9) / 2}px)`;
    const title = cam.querySelector('#title'); if (title && g) title.innerHTML = `<span>${esc(g.title)}</span>`;
  }
  pvs.appendChild(cam);
  let extra = '';
  if (['qa', 'duck', 'qaguide', 'b-qa'].includes(scene)) {
    // the menu as it is over a game, with everything it lists there: what it reads when it opens (sound, network, controllers) is read first, and the game's own choices are open
    if (!SP.open) try {
      if (!SP.qa) SP.qa = await api('/api/qa').catch(() => null) || SP.qa;
      if (SP.volume === null) { const v = await api('/api/volume').catch(() => null); if (v) { SP.volume = v.volume; SP.muted = v.muted; } }
      if (!st.isConnected || st.querySelector('.pv-host')) return;  // (the highlight moved on while it was read)
      const was = { game: SP.game, cats: SP.cats, view: SP.view, fold: SP.fold, mix: SP.mixOpen };
      SP.game = g ? { title: g.title, cover: g.cover } : null; SP.cats = { Game: true }; SP.view = ''; SP.fold = ''; SP.mixOpen = false;
      SP.rows = sysRows(); renderSys();
      pvs.appendChild($('#syspanel').cloneNode(true));
      Object.assign(SP, { game: was.game, cats: was.cats, view: was.view, fold: was.fold, mixOpen: was.mix }); SP.rows = sysRows(); renderSys();
    } catch { /* shown as it is */ }
    if (!pvs.querySelector('#syspanel')) pvs.appendChild($('#syspanel').cloneNode(true));
    let k = 0; PV.timer = setInterval(() => { pvs.classList.toggle('sys-open', ++k % 12 >= 2 && k % 12 < 9); if (!host.isConnected) clearInterval(PV.timer); }, 500);
  }
  if (scene === 'home') {  // the plain home screen moves too: the highlight walks along the covers and back
    const ts = [...cam.querySelectorAll('.tile')].filter(t => t.innerHTML), from = Math.max(0, ts.findIndex(t => t.classList.contains('sel')));
    let k = 0; if (ts.length > 1) PV.timer = setInterval(() => { const w = Math.min(5, ts.length - from), j = from + (w - 1 - Math.abs(++k % (2 * w - 2 || 1) - (w - 1)));
      ts.forEach((t, i) => t.classList.toggle('sel', i === j)); if (!host.isConnected) clearInterval(PV.timer); }, 1100);
  }
  if (scene === 'launch') {  // the real launching screen, for the game on the home row, coming up and going again
    const L = $('#launch').cloneNode(true); L.classList.remove('on');
    L.querySelector('.lbg').style.backgroundImage = g?.cover ? `url("${g.cover}")` : 'none';
    const logo = L.querySelector('.llogo'); if (g?.cover) { logo.src = g.cover; logo.style.display = 'inline'; } else logo.remove();
    L.querySelector('.lt').textContent = g?.title || ''; L.querySelector('.lh').textContent = ''; L.querySelector('.ln').textContent = '';
    pvs.appendChild(L);
    let k = 0; PV.timer = setInterval(() => { L.classList.toggle('on', ++k % 10 >= 2 && k % 10 < 8); if (!host.isConnected) clearInterval(PV.timer); }, 500);
  }
  if (scene === 'detail' || scene === 'art') {  // the real game page, filled in for the game on the home row
    // (what the app already knows of the game: its art, logo, description, figures, pictures and news. Asked for when it isn't, and drawn when it arrives)
    const D2 = $('#details').cloneNode(true), q = c => D2.querySelector(c), kept = !P.setup && g ? detailsFor(g) : null;
    const fill = (d, news) => {
      const hero = d?.hero || g?.cover || '', logo = d?.logo && (!g?.renamed || d.logoPicked) ? d.logo : '';
      q('.d-hero').innerHTML = hero ? `<div class="xf" style="position:absolute;inset:0;background:url(&quot;${esc(hero)}&quot;) center 30%/cover no-repeat"></div>` : '';
      q('.d-logo').innerHTML = logo ? `<img src="${esc(logo)}" alt="${esc(g?.title || '')}">` : `<h1>${esc(g?.title || '')}</h1>`;
      const mc = S.score !== false && d?.metacritic;
      q('.d-meta').innerHTML = `<span class="d-mt">${esc([g?.system || g?.group, ...(d?.genres || (g?.genres || []).slice(0, 3)), d?.developer].filter(Boolean).join('   ·   '))}</span>`
        + (mc ? scoreBadges(d) : scene === 'detail' ? '<span class="d-mc good">··<small>Metacritic</small></span>' : '');
      q('.d-desc').textContent = d?.description || '';
      q('.d-stats').innerHTML = [[N('Playtime'), fmtTime(g?.minutes || 0)], [N('Last played'), fmtDate(g?.lastPlayed)], ...(d?.achievements?.total > 0 ? [[N('Achievements'), `${d.achievements.done} / ${d.achievements.total}`]] : []),
        ...(d?.released ? [[N('Released'), d.released]] : [])].map(([k, v]) => `<div class="d-stat"><b>${esc(v)}</b><span>${Tv(k)}</span></div>`).join('');
      q('.d-actions').innerHTML = `<div class="d-btn primary sel"><span>${T('Play')}</span></div>`;
      const media = [...(d?.trailers || []).map(t => [t.thumb, 1]), ...(d?.screenshots || []).map(x => [x.thumb, 0])].filter(m => m[0]).slice(0, 6);
      q('.d-shots').innerHTML = media.map(([thumb, video]) => `<div class="d-media${video ? ' video' : ''}"><img src="${esc(thumb)}" alt="">${video ? `<span class="pb">${ICON_PLAY}</span>` : ''}</div>`).join('');
      const list = g?.source !== 'Emulators' && Array.isArray(news) ? news.slice(0, 4) : [], pic = (n, i) => n.image || media.filter(m => !m[1])[i % (media.filter(m => !m[1]).length || 1)]?.[0] || d?.hero || '';
      q('.d-right').classList.toggle('no-content', !list.length);
      q('.d-newshead').textContent = list.length ? T('News') : '';
      q('.d-news').innerHTML = list.map((n, i) => `<div class="d-item">${pic(n, i) ? `<div class="ni" style="background-image:url(&quot;${esc(pic(n, i))}&quot;)"></div>` : ''}
        <div class="nb"><div class="nd">${esc(fmtDate(n.date))}${n.source ? ' · ' + esc(n.source) : ''}</div><div class="nt">${esc(n.title)}</div><div class="ns">${esc(n.summary)}</div></div></div>`).join('');
      const note = q('.d-dlnote'); if (note) note.innerHTML = '';
    };
    fill(kept?.d || (D.game?.id === g?.id ? D.data : null), kept?.newsD || (D.game?.id === g?.id ? D.data?.news : null));
    if (kept && !(kept.d && kept.newsD)) Promise.allSettled([kept.info, kept.news]).then(() => { if (host.isConnected && kept.d) fill(kept.d, kept.newsD); });
    pvs.appendChild(D2); pvs.classList.add('details-open');
  }
  if (scene === 'stats') {  // the games played most, from the real play time
    const top = LIB.filter(x => x.minutes > 0).sort((a, b) => b.minutes - a.minutes).slice(0, 5), max = top[0]?.minutes || 1;
    extra += `<div class="pvx-stats">${top.map((x, i) => `<div class="pvx-stat" style="--i:${i};--w:${Math.max(6, Math.round(x.minutes / max * 100))}%">${x.cover ? `<img src="${esc(x.cover)}" alt="">` : ''}<span><i></i></span><b>${esc(fmtTime(x.minutes))}</b></div>`).join('')}</div>`;
  }
  const day = k => new Date(Date.now() - k * 864e5).toLocaleDateString(LOC('en-US'), { day: 'numeric', month: 'short' });
  if (scene === 'saves') {
    extra += `<div class="pvx-saves">${g?.cover ? `<img src="${esc(g.cover)}" alt="">` : ''}<div>${[0, 1, 2].map(k => `<div class="pvx-save" style="--i:${k + 1}">${ic}<span>${esc(day(k))}</span></div>`).join('')}</div></div>`;
  }
  if (scene === 'padtest') extra += `<div class="pvx-pad">${icon('pad')}<div class="pvx-keys">${['a', 'b', 'x', 'y'].map((b, i) => `<b style="--i:${i}">${btnName(b)}</b>`).join('')}</div></div>`;
  if (scene === 'intro') {  // the app's own intro (its still form: the logo's bars flying in over the wave), played again and again over the home screen
    const play = () => { pvs.querySelector('#intro')?.remove();
      pvs.insertAdjacentHTML('beforeend', '<div id="intro" class="flat"><div id="intrologo"><s class="t1"></s><s class="t2"></s><s class="t3"></s><img class="b1" src="assets/logo-bar1.png" alt=""><img class="b2" src="assets/logo-bar2.png" alt=""><img class="b3" src="assets/logo-bar3.png" alt=""><b></b><i></i></div></div>'); };
    let k = 0; play(); PV.timer = setInterval(() => { k = (k + 1) % 12; if (!k) play(); else if (k === 7) pvs.querySelector('#intro')?.classList.add('out'); if (!host.isConnected) clearInterval(PV.timer); }, 500);
  }
  // the person's own covers, the highlighted game first, for the pictures made of covers
  const pool = [g, ...LIB.filter(x => x !== g)].filter(x => x?.cover).slice(0, 6);
  const sb = (logo, cls = '') => `<i class="pvx-sb ${cls}"><b class="ticon" style="--logo:url(assets/platforms/${logo}.svg)"></b></i>`;
  const cv = (x, i, inner = '', cls = '') => `<div class="pvx-cv ${cls}" style="--i:${i}"><img src="${esc(x.cover)}" alt="">${inner}</div>`;
  const disc = ic ? `<div class="pvx-disc">${ic}<s></s><s></s></div>` : '';
  // What the pictures are made of. A row about one store shows that store's own games (blank tiles carrying its mark when
  // there are none yet), never another store's.
  const row = PV.row || {}, en = enOf(row.label || ''), rkey = row.key || '';
  const lg = (logo, cls = '') => `<b class="ticon ${cls}" style="--logo:url(assets/platforms/${logo}.svg)"></b>`;
  const dsc = (inner, cls = '') => `<div class="pvx-disc ${cls}">${inner}<s></s><s></s></div>`;
  const ch = (inner, i = 0, cls = '') => `<div class="pvx-ch ${cls}" style="--i:${i}">${inner}</div>`;
  const ph = (i, inner = '', cls = '') => `<div class="pvx-cv ph ${cls}" style="--i:${i}">${inner}</div>`;
  const tiles = (list, k, inner = () => '', cls = '', blank = '') => Array.from({ length: k }, (_, i) => list[i] ? cv(list[i], i, inner(i), cls) : ph(i, blank + inner(i), cls)).join('');
  const link = (cls = '') => `<div class="pvx-link ${cls}">${[0, 1, 2].map(i => `<i style="--i:${i}"></i>`).join('')}</div>`;
  const okb = (i = 0) => `<i class="pvx-ok" style="--i:${i}">${icon('check')}</i>`, okr = `<em class="pvx-okr">${icon('check')}</em>`, plus = '<i class="pvx-ok plus">+</i>';
  const bdg = (inner, i = 0, cls = '') => `<i class="pvx-sb ${cls}" style="--i:${i}">${inner}</i>`;
  const G = k => `<span class="pvx-g">${glyph(k, 1)}</span>`, gk = (k, i) => `<span class="pvx-gk" style="--i:${i}">${glyph(k, 1)}</span>`;
  const app = (inner, cls = '', i = 0) => `<div class="pvx-app ${cls}" style="--i:${i}">${inner}</div>`;
  const us = (...w) => w.map(x => `<u style="width:${x}%"></u>`).join('');
  const nm = t => `<b class="pvx-name">${esc(t || '')}</b>`;
  const field = (ico, txt, end = '<i></i>', cls = '') => `<div class="pvx-field ${cls}">${ico}<span>${txt}</span>${end}</div>`;
  const F = (inner, cls = '') => `<div class="pvx-f ${cls}">${inner}</div>`;
  const logoApp = '<img src="assets/logo.png" alt="">', big = g?.cover ? cv(g, 0, '', 'big') : '';
  const STORES = ['steam', 'epicgames', 'ea', 'ubisoft', 'gogdotcom', 'rockstargames', 'battledotnet', 'amazon', 'xbox'];
  const slogo = row.logo || (/amazon/i.test(en) ? 'amazon' : ''), ar = Math.max(0, STORES.indexOf(slogo));
  const own = !PV.row ? pool : slogo === 'amazon' ? LIB.filter(x => x.cover && /amazon/i.test(x.source || '')) : slogo ? LIB.filter(x => x.cover && storeLogo(x) === slogo) : [];
  const vlogo = { steam: 'steam', epic: 'epicgames', gog: 'gogdotcom' }[P.view];  // on a sign-in page, whose page it is
  const vic = vlogo ? lg(vlogo) : P.view === 'sgdb' ? '<span class="ticon plogo steamgriddb" style="--logo:url(assets/platforms/steamgriddb.png)"></span>' : ic;
  const X = {
    // accounts and stores
    lib: () => F(`${disc}<div class="pvx-row${ar === 8 ? ' grid' : ar === 3 ? ' fan' : ''}">${tiles(own, ar === 8 ? 6 : 5, () => '', '', ic)}</div>`, `pvx-lib ar-${ar}`),
    acct: () => F(`<div class="pvx-row">${ch(avatarHTML(), 0, 'av big')}${link()}${dsc(ic)}</div><div class="pvx-row sm">${tiles(own, 5, () => '', 'rise', ic)}</div>`, 'col'),
    steaminst: () => F(`<div class="pvx-row">${tiles(LIB.filter(x => x.cover && storeLogo(x) === 'steam' && x.installed), 4, i => okb(i), 'mid', lg('steam'))}</div>`),
    wish: () => F(`${disc}<div class="pvx-row">${tiles([], 3, i => bdg(icon('heart'), i, 'pop'), '', ic)}</div>`),
    sgdb: () => F(`${dsc(ic, 'sm')}${pool[0] ? cv(pool[0], 0, '', 'big wipe') + `<div class="pvx-wide" style="--i:1"><img src="${esc(pool[0].cover)}" alt=""></div>` : ph(0, icon('image'), 'big')}`),
    sgdbgrid: () => F(`<div class="pvx-row grid2">${tiles(pool, 4, () => '', 'flip', icon('image'))}</div>${dsc(ic, 'sm')}`),
    deal: () => F(`${pool[0] ? cv(pool[0], 0, '<i class="pvx-tag">%</i>', 'big') : ph(0, '<i class="pvx-tag">%</i>', 'big')}${dsc(ic, 'sm')}`, 'wide'),
    ra: () => { const emu = LIB.find(x => x.cover && x.source === 'Emulators');
      return F(`${emu ? cv(emu, 0, '', 'big') : ph(0, icon('pad'), 'big')}<div class="pvx-col" style="--d:2.25s">${[0, 1, 2].map(i => ch(icon('crown'), i, 'pick')).join('')}</div>`); },
    launcher: () => { const has = /✓/.test(String(row.value || ''));
      return F(app(ic + (has ? okb() : bdg(icon('download'), 0, 'pop'))) + (has ? '' : '<span class="pvx-bar"><i></i></span>'), `col pvx-lib ar-${ar}`); },
    gfn: () => F(`${dsc(ic)}${link()}<div class="pvx-scr">${icon('play')}</div>`),
    xcloud: () => F(`${dsc(ic)}${link('v')}${ch(icon('pad'), 0, 'big')}`, 'col tight'),
    remote: () => F(`<div class="pvx-scr">${icon('play')}</div>${link('rev')}${dsc(ic)}`),
    moon: () => F(`${ch(icon('monitor'), 0, 'big')}${link()}${dsc(ic)}${link()}${ch(icon('monitor'), 1, 'big')}`),
    // libraries and systems
    roms: () => F(`<div class="pvx-row">${['nes', 'snes', 'playstation', 'sega'].map((l, i) => ch(lg(l), i, 'big drop')).join('')}</div>${dsc(ic || icon('folder'))}`, 'col'),
    pcfolder: () => F(`${dsc(icon('folder'))}<div class="pvx-row">${tiles([], 4, () => '', 'fromL', lg('windows11'))}</div>`),
    romemu: () => F(`${ch(icon('folder'), 0, 'big')}${link()}${dsc(icon('pad') + okb())}`),
    single: () => F(`<div class="pvx-row">${ph(0, '', 'dimmed')}${ph(1, icon('play') + plus, 'drop')}${ph(2, '', 'dimmed')}</div>`),
    shortcuts: () => F(`<div class="pvx-row">${[0, 1, 2, 3].map(i => app(icon('play') + bdg(icon('link'), i), 'sm pop', i)).join('')}</div>`),
    addfolder: () => F(dsc(icon('folder') + plus, 'big')),
    folderlib: () => F(`${dsc(ic || icon('folder'))}<div class="pvx-row fan" style="--c:1">${tiles([], 3, () => '', '', icon('play'))}</div>`),
    dlqueue: () => F(`<div class="pvx-card">${[0, 1, 2].map(i => `<div class="pvx-q" style="--i:${i}">${icon('download')}<span class="pvx-bar"><i></i></span></div>`).join('')}</div>`),
    emuup: () => F(`${dsc(icon('reset'), 'spin')}<div class="pvx-row">${[0, 1, 2].map(i => ch(icon('pad') + okb(i), i, 'big')).join('')}</div>`),
    addsys: () => F(`<div class="pvx-grid4">${['playstation2', 'nintendo64', 'sega', 'xbox', 'gameboy', 'nintendogamecube', 'playstationportable', 'snes'].map((l, i) => ch(lg(l), i, 'big pick')).join('')}</div>`),
    findemu: () => F(`<div class="pvx-row rel">${[0, 1, 2, 3].map(i => app(icon('pad'), 'sm lit', i)).join('')}<div class="pvx-mag">${icon('search')}</div></div>`),
    system: () => F(`${disc || dsc(icon('pad'))}<div class="pvx-row">${tiles(row.logo ? LIB.filter(x => x.cover && x.source === 'Emulators' && storeLogo(x) === row.logo) : [], 4, () => '', 'rise', ic)}</div>`),
    sysadd: () => F(`${dsc(ic + plus, 'big')}${nm(row.label)}`, 'col'),
    // general
    signin: () => F(`${ch(avatarHTML(), 0, 'av big')}${field(lg('windows11'), '••••••••', okr, 'narrow')}`, 'col'),
    // the profile: its picture and name (it lives on Quick Access's bottom bar now, not in the home screen's corner)
    name: () => F(`${ch(avatarHTML(), 0, 'av big')}${nm(PROFILE.name || T('Player'))}`, 'col'),
    // Windows' power mode: more battery, balanced or more speed, into the PC
    powermode: () => F(`<div class="pvx-col" style="--d:2.25s">${['leaf', 'settings', 'rocket'].map((x, i) => ch(icon(x), i, 'pick')).join('')}</div>${link()}${dsc(icon('bolt'), 'big')}`),
    proc: () => F(`${dsc(icon('bolt'), 'big')}${link()}${dsc(`<b class="pvx-num">${esc(String(row.value ?? '').replace(/<[^>]*>/g, '').trim().slice(0, 4))}</b>`)}`),
    wake: () => F(`<div class="pvx-col" style="--d:2.25s">${['pad', 'keyboard', 'mouse'].map((x, i) => ch(icon(x), i, 'pick')).join('')}</div>${link()}${dsc(icon('moon'), 'big')}`),
    wakedev: () => F(`${ch(ic, 0, 'big pick')}${link()}${dsc(icon('power'))}`),
    devmgr: () => F(`<div class="pvx-card tree">${['monitor', 'keyboard', 'mouse', 'pad'].map((x, i) => `<div class="pvx-q fromR" style="--i:${i}">${icon(x)}<u style="width:${[46, 60, 40, 52][i]}%"></u></div>`).join('')}</div>`),
    mapbtn: () => F(`${dsc(icon('pad'), 'big')}<div class="pvx-col">${['view', 'start', 'y'].map(gk).join('')}</div>`),
    rescan: () => F(`${dsc(icon('reset'), 'sm spin')}<div class="pvx-row rel">${tiles(pool, 5, () => '', 'mid2')}<i class="pvx-sweep"></i></div>`),
    keep: () => F(`${dsc(`<b class="pvx-num">${esc(String(row.value ?? '').replace(/<[^>]*>/g, '').trim().slice(0, 3))}</b>`, 'big')}<div class="pvx-stack">${[0, 1, 2, 3].map(k => `<div class="pvx-save">${icon('upload')}<span>${esc(day(k))}</span></div>`).join('')}</div>`),
    findsave: () => F(`${big}${link()}${dsc(icon('folder') + bdg(icon('search'), 0, 'pop'), 'big')}`),
    savefolder: () => F(`<div class="pvx-row">${[0, 1, 2].map(k => `<div class="pvx-save" style="--i:${k}">${icon('upload')}<span>${esc(day(k))}</span></div>`).join('')}</div>${dsc(icon('folder'))}`, 'col'),
    homeapp: () => F(`${ch(lg('windows11'), 0, 'big')}${link()}${app(logoApp, 'ring')}`),
    // profile
    savename: () => F(field(icon('user'), esc(PROFILE.name || T('Player')), okr)),
    avatar: () => F(`<div class="pvx-grid4 six">${AVATARS.map((a, i) => `<div class="pvx-ch av pick2" style="--i:${i}"><span class="av-ico" style="background:linear-gradient(135deg,${a[1]},${a[2]})">${icon(a[0])}</span></div>`).join('')}</div>`),
    pin: () => F(`${ch(icon('user'), 0, 'big')}<div class="pvx-pin">${n(4)}</div>`, 'col'),
    profsaves: () => F(`${ch(avatarHTML(), 0, 'av big')}${link()}<div class="pvx-stack">${[0, 1, 2].map(k => `<div class="pvx-save">${icon('upload')}<span>${esc(day(k))}</span></div>`).join('')}</div>`),
    profemu: () => F(`${ch(avatarHTML(), 0, 'av big')}${link()}${dsc(icon('pad') + bdg(icon('sliders'), 0, 'pop'), 'big')}`),
    pcsaves: () => F(`${dsc(icon('monitor'), 'big')}${link()}<div class="pvx-doc">${icon('upload')}${us(70, 50)}</div>`),
    avatarpick: () => F(`<div class="pvx-ch av huge">${row.html || avatarHTML()}</div>`),
    picture: () => F(`${dsc(icon('image'), 'big')}${link()}${ch(avatarHTML(), 0, 'av big')}`),
    initial: () => F(`<div class="pvx-ch av huge letter">${esc((PROFILE.name || T('Player')).trim().charAt(0).toUpperCase())}</div>`),
    tz: () => { const z = rkey.slice(3); return F(`${dsc(icon('globe'), 'spinslow')}<div class="pvx-colL">${nm(row.label)}${z.includes('/') ? `<b class="pvx-time">${esc(timeIn(z))}</b>` : link()}</div>`); },
    // controllers: the button that does it now, and what it does
    'b-ok': () => F(`${G(PM.ok)}<div class="pvx-col w">${[0, 1, 2].map(i => `<div class="pvx-pl${i === 1 ? ' press' : ''}">${us(i === 1 ? 55 : 40 + i * 12)}</div>`).join('')}</div>`, 'pvx-bok'),
    'b-back': () => F(`${G(PM.back)}<div class="pvx-two"><div class="pvx-card">${us(50, 80)}</div><div class="pvx-card front">${us(60, 85, 70)}</div></div>`),
    'b-menu': () => F(`${G(PM.options)}${g?.cover ? cv(g, 0, `<div class="pvx-menu">${us(70, 55, 62)}</div>`, 'big') : `<div class="pvx-card" style="width:44vh">${us(70, 55, 62)}</div>`}`, 'menu'),
    'b-alt': () => F(`${G(PM.alt)}<div class="pvx-sort">${[80, 45, 62].map((w, i) => `<u style="width:${w}%;--i:${i}"></u>`).join('')}</div>`),
    'b-prev': () => F(`${G(PM.prevTab)}<div class="pvx-row">${['windows11', 'playstation', 'nintendo', 'xbox'].map((l, i) => ch(lg(l), 3 - i, 'big pick')).join('')}</div>`),
    'b-next': () => F(`<div class="pvx-row">${['windows11', 'playstation', 'nintendo', 'xbox'].map((l, i) => ch(lg(l), i, 'big pick')).join('')}</div>${G(PM.nextTab)}`),
    'b-up': () => F(`${G(PM.pageUp)}<div class="pvx-page up"><div>${us(60, 90, 84, 70, 92, 66, 88, 74, 90, 58, 86, 72)}</div></div>`),
    'b-down': () => F(`${G(PM.pageDown)}<div class="pvx-page"><div>${us(72, 86, 58, 90, 74, 88, 66, 92, 70, 84, 90, 60)}</div></div>`),
    'b-swap': () => F(`<div class="pvx-swap"><span>${G(PM.ok)}</span><span>${G(PM.back)}</span></div>`),
    'b-reset': () => F(`${dsc(icon('reset'), 'spin')}<div class="pvx-row" style="gap:4vh">${['a', 'b', 'x', 'y'].map(gk).join('')}</div>`),
    // artwork and info
    findart: () => F(`${ch(icon('globe'), 0, 'big')}${link()}<div class="pvx-row">${tiles(pool, 3, () => '', 'wipe', icon('image'))}</div>`),
    scores: () => F(`${big}<div class="pvx-col w sc">${[N('Metacritic score'), N('Steam reviews'), N('User score'), N('OpenCritic score')].map((k, i) => `<div class="pvx-pl" style="--i:${i}"><b>${Tv(k)}</b><span class="pvx-bar"><i></i></span></div>`).join('')}</div>`),
    'sc-meta': () => F(`${big}<div class="pvx-colL">${nm(row.label)}<div class="pvx-meta">${n(3)}</div></div>`),
    'sc-steam': () => F(`${big}<div class="pvx-colL">${nm(row.label)}<div class="pvx-row">${lg('steam', 'mk')}<span class="pvx-bar wide"><i></i></span></div></div>`),
    'sc-user': () => F(`${big}<div class="pvx-colL">${nm(row.label)}<div class="pvx-stars">${[0, 1, 2, 3, 4].map(i => `<span style="--i:${i}">${icon('star')}</span>`).join('')}</div></div>`),
    'sc-open': () => F(`${big}<div class="pvx-colL">${nm(row.label)}<svg class="pvx-ring" viewBox="0 0 36 36"><circle cx="18" cy="18" r="15"/><circle class="v" cx="18" cy="18" r="15"/></svg></div>`),
    // add-ons
    weather: () => F(`<div class="pvx-field wx"><span class="wx-i">${icon('sun')}${icon('moon')}</span><b>${esc(timeIn(PROFILE.timezone))}</b></div>`),
    printer: () => F(`${dsc(ic || icon('printer'), 'big')}<div class="pvx-layers">${n(6)}</div>`),
    music: () => F(`<div class="pvx-vinyl">${g?.cover ? `<img src="${esc(g.cover)}" alt="">` : ''}<i></i></div><div class="pvx-notes">${[0, 1, 2].map(i => `<span style="--i:${i}">${icon('music')}</span>`).join('')}</div>`),
    addonfolder: () => F(`<div class="pvx-row">${[0, 1, 2].map(i => app(icon('star'), 'sm drop', i)).join('')}</div>${dsc(ic || icon('folder'))}`, 'col'),
    addon: () => F(`${app(ic, 'pulse')}<div class="pvx-tg"><i></i></div>`, 'col'),
    store: () => F(`${dsc(icon('shopfront'))}<div class="pvx-row">${[0, 1, 2].map(i => app(icon('star') + bdg(icon('download'), i, 'pop'), 'sm fromR', i)).join('')}</div>`),
    storeitem: () => { const has = /✓/.test(String(row.value || '')); return F(app(ic + (has ? okb() : bdg(icon('download'), 0, 'pop')), 'full') + (has ? '' : '<span class="pvx-bar"><i></i></span>'), 'col'); },
    storeguide: () => F(`<div class="pvx-doc">${icon('upload')}${us(70, 50)}</div>${link()}${dsc(icon('shopfront') + okb())}`),
    // about
    about: () => F(app(logoApp, 'big ring pulse')),
    windrv: () => F(`<div class="pvx-card">${['monitor', 'bolt', 'speaker'].map((x, i) => `<div class="pvx-q" style="--i:${i}">${icon(x)}<u style="width:${[52, 40, 46][i]}%"></u>${okr}</div>`).join('')}</div>`),
    setup: () => F(`${dsc(icon('compass'), 'sm')}<div class="pvx-steps">${n(4)}</div>`, 'col'),
    bkacc: () => F(`<div class="pvx-ch big slide">${icon('user')}</div>${app(icon('sliders'))}`),
    bkmake: () => F(`${dsc(icon('sliders'))}${link()}<div class="pvx-doc">${icon('upload')}${us(70, 50)}</div>`),
    bkrestore: () => F(`<div class="pvx-doc">${icon('download')}${us(70, 50)}</div>${link()}${dsc(icon('sliders') + okb())}`),
    update: () => F(`${app(logoApp + bdg(icon('download'), 0, 'pop'))}<span class="pvx-bar"><i></i></span>`, 'col'),
    marks: () => F(`<div class="pvx-row" style="--d:4.2s;--s:.7s">${['steam', 'epicgames', 'gogdotcom', 'xbox', 'playstation', 'nintendo'].map((l, i) => ch(lg(l), i, 'big pick')).join('')}</div>`),
    doc: () => F(`<div class="pvx-page doc"><div>${us(60, 90, 84, 70, 92, 66, 88, 74, 90, 58, 86, 72, 80, 64)}</div></div>`),
    // a sign-in page's steps
    web: () => F(`<div class="pvx-web"><div class="bar"><i></i><i></i><i></i><span>${icon('globe')}<u></u></span></div><div class="body">${vic}${us(70, 90, 55)}</div></div>`),
    field: () => { const secret = /key|code|address/i.test(en); return F(`${dsc(vic, 'sm')}${field(secret ? icon('keyboard') : icon('user'), secret ? '••••••••••••' : us(100, 100, 100, 100))}`); },
    connect: () => F(`${app(logoApp, 'sm')}${link()}${dsc(vic + okb())}`),
    thispc: () => F(`${dsc(lg('steam') + okb())}${link('rev')}${ch(icon('monitor'), 0, 'big')}`),
    back: () => F(dsc(icon('back'), 'big nudge')),
    hidden: () => { const h = LIB.find(x => x.hidden && x.title === row.label); const eyes = bdg(icon('eyeoff'), 0, 'c a') + bdg(icon('eye'), 0, 'c b');
      return F(h?.cover ? cv(h, 0, eyes, 'big hid') : ph(0, eyes, 'big')); },
  };
  if (X[scene]) extra += X[scene]();
  if (scene === 'merge' && pool[0]) extra += `<div class="pvx-f pvx-merge">${cv(pool[0], 0, sb('steam') + sb('epicgames', 'two'), 'a big')}${cv(pool[0], 1, sb('epicgames'), 'b big')}</div>`;  // one game from two stores becomes one tile
  if (scene === 'notinst') extra += `<div class="pvx-f pvx-notinst"><div class="pvx-row">${pool.slice(0, 5).map((x, i) => cv(x, i, i % 2 ? icon('download') : '', i % 2 ? 'ghost' : '')).join('')}</div></div>`;
  if (scene === 'badge') extra += `<div class="pvx-f pvx-badge"><div class="pvx-row">${pool.slice(0, 3).map((x, i) => cv(x, i, sb(storeLogo(x) || 'steam'), 'big')).join('')}</div></div>`;
  if (scene === 'scale') extra += `<div class="pvx-f pvx-scale"><div class="pvx-row">${pool.slice(0, 3).map((x, i) => cv(x, i)).join('')}</div></div>`;
  if (scene === 'accent' && pool[0]) extra += `<div class="pvx-f pvx-accent">${cv(pool[0], 0, '', 'big ring')}<div class="pvx-pill"><i></i><b></b></div></div>`;
  if (scene === 'icon') extra += `<div class="pvx-f">${disc.replace('pvx-disc', 'pvx-disc big')}</div>`;
  if (scene === 'lang') extra += `<div class="pvx-f pvx-lang">${['English', 'Español', 'Português', 'Français', 'Deutsch'].map((l, i) => `<b style="--i:${i}">${l}</b>`).join('')}</div>`;
  if (scene === 'qaguide') extra += `<div class="pvx-guide">${lg('xbox')}</div>`;  // the Xbox button is pressed, and Quick Access opens
  if (scene === 'b-qa') extra += `<div class="pvx-guide">${glyph(PM.system, 1)}</div>`;
  if (scene === 'steamov') extra += `<div class="pvx-sov">${lg('steam')}${us(60, 90, 75, 85)}</div>`;  // Steam's own panel, over the game
  if (scene === 'perfmode') extra += `<div class="pvx-hud m1"><b>118</b><span>FPS</span></div><div class="pvx-hudbar"><b>118</b> FPS<i></i><b>41%</b> CPU<i></i><b>63%</b> GPU</div>` +
    `<div class="pvx-hud m3"><div><span>FPS</span><b>118</b></div><div><span>CPU</span><b>41%</b></div><div><span>GPU</span><b>63%</b></div></div>`;  // Compact, Bar, Detailed in turn
  if (scene === 'duck' || scene === 'sound') extra += `<div class="pvx-bars">${n(7)}</div>`;
  if (scene === 'dnd') extra += `<div class="pvx-note"><b></b><i></i><i></i></div><div class="pvx-chip">${ic}</div>`;
  if (scene === 'perf' || scene === 'perfhome') extra += `<div class="pvx-hud"><b>118</b><span>FPS</span><i></i><b>41%</b><span>CPU</span><i></i><b>63%</b><span>GPU</span></div>`;
  if (scene === 'rec') extra += `<div class="pvx-rec"><i></i><b>0:12</b></div>`;
  if (scene === 'batt') extra += `<div id="toast" class="on">${icon('battery') || ''} 15%</div>`;
  if (scene === 'awake') extra += `<div class="pvx-dl">${ic}<span><i></i></span></div>`;
  if (scene === 'dim') extra += '<div class="pvx-dim"></div>';
  if (scene === 'boot') extra += '<div class="pvx-boot"><i></i></div>';
  if (scene === 'layout') { const cv = LIB.filter(x => x.cover).slice(0, 27); extra += `<div class="pvx-shelves">${[0, 1, 2].map(r => `<div class="pvx-shelf">${cv.slice(r * 9, r * 9 + 9).map(x => `<img src="${esc(x.cover)}" alt="">`).join('')}</div>`).join('')}</div>`; }
  pvs.insertAdjacentHTML('beforeend', extra);
  sh.appendChild(pvs);
  st.appendChild(host);
  pvFit();
}
function catStep(d) {  // the shoulder buttons: the next Settings category, from anywhere on a category's own page
  if (!pageMode() || SUB_VIEW[P.view] || P.br || P.working || P.mapping) return;
  const i = SETTINGS.findIndex(c => c.id === catOf(P.view)), n = clamp(i + d, 0, SETTINGS.length - 1);
  if (n === i) return;
  P.view = SETTINGS[n].id; P.focus = 0; P.confirm = null; P.side = true; tick(640, .04); renderPanel(); followQueue();
}
function panelMoveX(dx) {
  if (!P.side && P.items[P.focusIdx?.[P.focus]]?.adjust) return P.items[P.focusIdx[P.focus]].adjust(dx);
  const onThumb = P.items[P.focusIdx?.[P.focus]]?.kind === 'thumb';
  if (pageMode() && P.side) {  // moving through the categories shows each one straight away
    const i = SETTINGS.findIndex(c => c.id === catOf(P.view)), n = clamp(i + dx, 0, SETTINGS.length - 1);
    if (n !== i) { P.view = SETTINGS[n].id; P.focus = 0; P.confirm = null; tick(640, .04); renderPanel(); followQueue(); }
    return;
  }
  if (!onThumb) return;
  const n = P.focus + dx;
  if (P.items[P.focusIdx[n]]?.kind === 'thumb') focusOn(n);
}
function panelActivate() {
  if (P.working) return;
  if (pageMode() && P.side) return enterContent();
  const it = P.items[P.focusIdx[P.focus]];
  if (!it) return;
  tick(880, .08);
  if (it.kind === 'input') return lastSrc === 'key' ? panelMove(1) : fieldKeyboard(it);  // a real keyboard types straight into the field
  Promise.resolve(it.act?.()).catch(e => toast(e.message, 4000));
}
function panelBack() {
  if (P.working && Date.now() - P.workingAt < 30000) return;  // (a helper that hangs mid-request doesn't keep you here)
  if (P.mapping) { P.mapping = false; return renderPanel(); }
  if (P.br) return brUp();
  if (P.confirm) { P.confirm = null; return renderPanel(); }
  if (P.tzRegion && ['timezone', 'setup-time'].includes(P.view)) return tzRegions();
  if (P.setup && P.view === 'setup-welcome' && PROFILE.setupDone) {  // run again from About: Settings as it was
    P.setup = false; document.body.classList.remove('setup-mode'); return setView('about');
  }
  if (P.setup) return SUB_VIEW[P.view] ? setView(subReturn()) : setupBack();
  if (!pageMode()) return closePanel();  // artwork dialog from the quick menu or details: straight back
  if (SUB_VIEW[P.view]) return setView(subReturn());
  if (!P.side) { P.side = true; tick(420, .05); return renderPanel(); }
  closePanel();
}
function toggleFS() { (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen?.())?.catch(() => {}); }  // refused without a click or key

// ---------- input ----------
// Every key and controller button goes through here to whichever layer is on top: panel, then details, then home.
// ---------- Controller tester (Settings > Controllers) ----------
// A Steam Controller is read through the helper (its own report, so it works without Steam or a game); any other pad through the
// browser's Gamepad API, or the helper's copy of its XInput state when Steam Input hides an Xbox pad from the browser. Every
// control lights up on a drawing; LB / RB switch drawings. Hold B or press Esc to leave (B is being tested too).
// [name, byte, bit, x, y] with x, y in the drawing's 830x615 frame. Bits follow SDL's Steam Controller driver; L stick and R stick are thumb touch, by their place among the bits.
const PT_BITS = [['A', 2, 0, 665, 163], ['B', 2, 1, 711, 122], ['X', 2, 2, 618, 120], ['Y', 2, 3, 664, 77], ['Up', 3, 5, 162, 88], ['Down', 3, 2, 162, 160],
  ['Left', 3, 4, 125, 123], ['Right', 3, 3, 200, 123], ['L1', 4, 3, 175, 20], ['R1', 3, 1, 655, 20], ['L2', 5, 3, 110, 40], ['R2', 4, 7, 720, 40], ['Steam', 4, 0, 414, 118],
  ['View', 3, 6, 270, 66], ['Menu', 2, 6, 558, 66], ['...', 2, 4, 414, 333], ['L3', 3, 7, 292, 170], ['R3', 2, 5, 535, 170], ['L pad', 5, 2, 260, 330], ['R pad', 4, 6, 570, 330],
  ['L4', 4, 1, 40, 320], ['L5', 4, 2, 40, 390], ['R4', 2, 7, 790, 320], ['R5', 3, 0, 790, 390], ['L stick', 5, 0, 292, 215], ['R stick', 4, 4, 535, 215]];
const INTRO = { open: false, timer: 0 };
const PT = { open: false, timer: 0, last: null, change: T('Press something'), bHeld: 0, live: '', drawn: '', pick: null, padId: '', prev: [] };
const ptFoot = live => live === 'steam' ? T('Hold {button} for 2 seconds, or press Esc, to leave', { button: btn('b', 0, 1, 1) })  // (named as the controller in use names them; the tester reads the buttons as they are, not as they are set)
  : live === 'pad' ? T('Hold {button} for 2 seconds, press Esc, or click, to leave · {lb} / {rb} switch drawings', { button: btn('b', 0, 1, 1), lb: btn('lb', 0, 1, 1), rb: btn('rb', 0, 1, 1) })
  : T('Press {button} or Esc, or click, to leave', { button: btn('b', 0, 1) });
const PT_ART = { steam: ['controller-steam.png', 'Steam Controller'], xbox: ['pad-xbox.png', 'Xbox controller'], ps5: ['pad-ps5.png', 'DualSense'],
  ps4: ['pad-ps4.png', 'DualShock 4'], ps3: ['pad-ps3.png', 'DualShock 3'], sw2: ['pad-sw2.png', 'Pro Controller 2'], sw1: ['pad-sw1.png', 'Pro Controller'] };
// Gaming handhelds (the app knows which one it runs on): their own drawing for their built-in controls
const HH_ART = { 'Legion Go': 'legiongo', 'ROG Ally': 'rogally', 'ROG Xbox Ally': 'xboxally', 'MSI Claw': 'claw', 'Steam Deck': 'deck', AYANEO: 'ayaneo',
  'GPD Win': 'gpdwin', OneXPlayer: 'onexplayer', AOKZOE: 'aokzoe' };  // Zotac Zone and AYN Thor: no front picture from their makers yet
Object.entries(HH_ART).forEach(([name, k]) => { PT_ART[k] = [`pad-${k}.png`, name]; });
const PT_PADS = ['xbox', 'ps5', 'ps4', 'ps3', 'sw2', 'sw1', ...Object.values(HH_ART)];
// The standard Gamepad layout's buttons, as pads.json names them (17 is the touchpad on PlayStation pads, Share on Xbox ones)
const PT_STD = ['a', 'b', 'x', 'y', 'lb', 'rb', 'lt', 'rt', 'view', 'menu', 'ls', 'rs', 'dup', 'ddown', 'dleft', 'dright', 'guide', 'touchpad share', 'mic'];
const XI_BITS = [0x1000, 0x2000, 0x4000, 0x8000, 0x100, 0x200, 0, 0, 0x20, 0x10, 0x40, 0x80, 0x1, 0x2, 0x4, 0x8, 0x400];  // XInput's buttons in that order
let PADS_AT = null;  // assets/pads.json: where each control is on each drawing
const pct = (x, y) => `left:${x / 8.3}%;top:${y / 6.15}%`;
function ptName(draw, k) {
  if (draw === 'sw1' || draw === 'sw2')  // Nintendo's letters sit swapped: the bottom button is B, the right one A
    return { dup: 'Up', ddown: 'Down', dleft: 'Left', dright: 'Right', a: 'B', b: 'A', x: 'Y', y: 'X', lb: 'L', rb: 'R', lt: 'ZL', rt: 'ZR', ls: 'L3', rs: 'R3',
      guide: 'Home', view: '−', menu: '+', share: 'Capture' }[k] || '';
  if (Object.values(HH_ART).includes(draw)) return { dup: 'Up', ddown: 'Down', dleft: 'Left', dright: 'Right', a: 'A', b: 'B', x: 'X', y: 'Y', lb: draw === 'deck' ? 'L1' : 'LB',
    rb: draw === 'deck' ? 'R1' : 'RB', lt: draw === 'deck' ? 'L2' : 'LT', rt: draw === 'deck' ? 'R2' : 'RT', ls: 'LS', rs: 'RS', guide: draw === 'deck' ? 'Steam' : 'Home',
    view: 'View', menu: 'Menu', share: 'Share' }[k] || '';
  const ps = draw !== 'xbox';
  return { dup: 'Up', ddown: 'Down', dleft: 'Left', dright: 'Right', a: ps ? '✕' : 'A', b: ps ? '○' : 'B', x: ps ? '□' : 'X', y: ps ? '△' : 'Y',
    lb: ps ? 'L1' : 'LB', rb: ps ? 'R1' : 'RB', lt: ps ? 'L2' : 'LT', rt: ps ? 'R2' : 'RT', ls: ps ? 'L3' : 'LS', rs: ps ? 'R3' : 'RS', guide: ps ? 'PS' : 'Xbox',
    view: { xbox: 'View', ps5: 'Create', ps4: 'Share', ps3: 'Select' }[draw], menu: { xbox: 'Menu', ps3: 'Start' }[draw] || 'Options',
    share: 'Share', touchpad: 'Touchpad', mic: 'Mic' }[k] || '';
}
// The drawing for a pad, from the browser's id ('DualSense Wireless Controller (STANDARD GAMEPAD Vendor: 054c Product: 0ce6)')
function padDrawing(id) {
  const m = id.match(/vendor:?\s*([0-9a-f]{4}).*?product:?\s*([0-9a-f]{4})/i) || id.match(/^([0-9a-f]{1,4})-([0-9a-f]{1,4})-/i);
  const vp = m ? `${m[1].padStart(4, '0')}:${m[2].padStart(4, '0')}`.toLowerCase() : '';
  if (!vp && IS_MAC) return /dualsense/i.test(id) ? 'ps5' : /dualshock|^wireless controller$/i.test(id) ? 'ps4' : /pro controller|joy-?con/i.test(id) ? 'sw2' : 'xbox';  // (a Mac may give the name alone)
  if (/^057e:/.test(vp)) return vp === '057e:2009' ? 'sw1' : 'sw2';  // Nintendo: the first Pro Controller, else the newer one
  return /^054c:(0ce6|0df2)$/.test(vp) ? 'ps5' : /^054c:(05c4|09cc)$/.test(vp) ? 'ps4' : vp === '054c:0268' ? 'ps3' : 'xbox';
}
const padKnown = id => /xinput|xbox|045e/i.test(id) || padDrawing(id) !== 'xbox';
const padName = id => id.replace(/\s*\([^()]*(STANDARD GAMEPAD|Vendor:|XInput)[^()]*\)\s*$/i, '').replace(/^[0-9a-f]{1,4}-[0-9a-f]{1,4}-/i, '').trim() || T('Controller');
function ptBuild(box, draw) {
  const [file, name] = PT_ART[draw];
  PT.drawn = draw;
  const marks = draw === 'steam'
    ? PT_BITS.map(([n, , , x, y]) => `<i class="pt-dot" data-n="${n}" style="${pct(x, y)}"><b>${n}</b></i>`).join('')
      + `<i class="pt-stick" data-axis="l" style="${pct(292, 170)}"></i><i class="pt-stick" data-axis="r" style="${pct(535, 170)}"></i>`
      + `<i class="pt-zone" data-pad="l" style="${pct(260, 330)}"><u></u></i><i class="pt-zone" data-pad="r" style="${pct(570, 330)}"><u></u></i>`
    : Object.entries(PADS_AT?.[draw] || {}).map(([k, c]) => {
      const w = c.r ? c.r * 2 : c.w, h = c.r ? c.r * 2 : c.h, trig = k === 'lt' || k === 'rt';
      return `<i class="pt-ctl${c.r ? ' round' : ''}${trig ? ' pt-trig' : ''}" data-k="${k}" style="left:${(c.x - w / 2) / 8.3}%;top:${(c.y - h / 2) / 6.15}%;width:${w / 8.3}%;height:${h / 6.15}%">`
        + `${trig ? '<u></u>' : ''}<b>${esc(ptName(draw, k))}</b></i>${k === 'ls' || k === 'rs' ? `<i class="pt-stick" data-axis="${k}" style="${pct(c.x, c.y)}"></i>` : ''}`;
    }).join('');
  box.querySelector('.pt-pic').innerHTML = `<img src="assets/${file}" alt="${name}" draggable="false">${marks}`;
}
async function openPadTester() {
  PT.open = true; PT.last = null; PT.bHeld = 0; PT.change = T('Press something'); PT.live = ''; PT.drawn = ''; PT.pick = null; PT.padId = ''; PT.prev = [];
  const box = document.createElement('div');
  box.id = 'padtester';
  box.addEventListener('click', () => PT.last || closePadTester());  // a Steam Controller's pads click like a mouse: while one is in use, Esc or holding B
  box.innerHTML = `<h2>${T('Controller tester')}</h2><div class="pt-pic"></div>
    <div class="pt-info"><span id="pt-state">${T('Waiting for a controller…')}</span><span id="pt-change"></span></div>
    <div class="pt-foot">${ptFoot('')}</div>`;
  document.body.appendChild(box);
  addEventListener('keydown', padTesterKey, true);
  if (!PADS_AT) PADS_AT = await fetch('assets/pads.json').then(r => r.json()).catch(() => null);
  if (!SP.qa) api('/api/qa').then(r => { SP.qa = r; }).catch(() => {});  // which handheld this is, for its drawing
  if (PT.open) padTesterTick();
}
function padTesterKey(e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); closePadTester(); } }
function closePadTester() {
  PT.open = false; clearTimeout(PT.timer);
  removeEventListener('keydown', padTesterKey, true);
  $('#padtester')?.remove();
}
function steamTick(box, b) {
  if (PT.drawn !== 'steam') ptBuild(box, 'steam');
  PT_BITS.forEach(([n, byte, bit]) => box.querySelector(`[data-n="${n}"]`).classList.toggle('on', !!(b[byte] >> bit & 1)));
  const word = i => { const v = b[i] | b[i + 1] << 8; return v > 32767 ? v - 65536 : v; };
  const lx = word(10) / 32768, ly = word(12) / 32768;
  // reach is in vh of the full-size 66vh drawing; --ph is its real height
  const nudge = (el, x, y, reach) => { el.style.transform = `translate(calc(-50% + ${x * reach / 66} * var(--ph)), calc(-50% + ${-y * reach / 66} * var(--ph)))`; };
  nudge(box.querySelector('[data-axis="l"]'), lx, ly, 3.4);
  if (b.length >= 30) {
    nudge(box.querySelector('[data-axis="r"]'), word(14) / 32768, word(16) / 32768, 3.4);
    // Touch bits and finger position: the zones light while a finger is on the pad, whether or not it is pressed in
    [['l', 5, 1, 18, 22], ['r', 4, 5, 24, 28]].forEach(([side, byte, bit, at, force]) => {
      const zone = box.querySelector(`[data-pad="${side}"]`), on = !!(b[byte] >> bit & 1);
      zone.classList.toggle('on', on);
      if (on) nudge(zone.firstChild, word(at) / 32768, word(at + 2) / 32768, 5);
      zone.title = on ? T('Pressure {n}', { n: word(force) }) : '';
    });
  }
  box.querySelector('#pt-state').textContent = T('Steam Controller connected: left stick {x}, {y}', { x: Math.round(lx * 100), y: Math.round(ly * 100) });
  if (PT.last) for (let i = 2; i < 6; i++) for (let k = 0; k < 8; k++) {
    const was = PT.last[i] >> k & 1, now = b[i] >> k & 1;
    if (was !== now && now) {
      const hit = PT_BITS.find(x => x[1] === i && x[2] === k);
      PT.change = T('Last pressed: {button} (byte {byte}, bit {bit})', { button: hit ? hit[0] : T('not mapped yet'), byte: i, bit: k });
    }
  }
  PT.last = b;
  PT.bHeld = b[2] >> 1 & 1 ? PT.bHeld || performance.now() : 0;
}
// Any other pad, in the standard Gamepad layout: buttons, trigger pressure and both sticks
function padTick(box, pad) {
  if (pad.id !== PT.padId) { PT.padId = pad.id; PT.pick = null; PT.prev = []; PT.change = T('Press something'); }
  const hh = HH_ART[SP.qa?.handheld], auto = hh && PADS_AT?.[hh] && padDrawing(pad.id) === 'xbox' ? hh : padDrawing(pad.id), on = i => !!pad.pressed[i];
  // LB / RB read here rather than as menu actions: for an Xbox pad those also come through the helper
  [[4, -1], [5, 1]].forEach(([i, dir]) => { if (on(i) && !PT.prev[i]) PT.pick = PT_PADS[(PT_PADS.indexOf(PT.pick || auto) + dir + PT_PADS.length) % PT_PADS.length]; });
  const draw = PT.pick || auto, at = PADS_AT?.[draw] || {}, key = i => (PT_STD[i] || '').split(' ').find(k => at[k]);
  if (PT.drawn !== draw) ptBuild(box, draw);
  PT_STD.forEach((_, i) => {
    const el = key(i) && box.querySelector(`[data-k="${key(i)}"]`);
    if (!el) return;
    const v = pad.buttons[i] || 0, trig = i === 6 || i === 7;
    el.classList.toggle('on', on(i) || trig && v > .04);
    if (trig) el.style.setProperty('--v', v.toFixed(3));
  });
  [['ls', 0], ['rs', 2]].forEach(([k, a]) => {
    const c = at[k], el = box.querySelector(`[data-axis="${k}"]`);
    if (c && el) { el.style.left = `${(c.x + (pad.axes[a] || 0) * c.r * .7) / 8.3}%`; el.style.top = `${(c.y + (pad.axes[a + 1] || 0) * c.r * .7) / 6.15}%`; }
  });
  const hit = pad.pressed.findIndex((p, i) => p && !PT.prev[i]);
  if (hit >= 0) PT.change = T('Last pressed: {button} (button {n})', { button: ptName(draw, key(hit)) || T('not on this drawing'), n: hit });
  PT.prev = pad.pressed.slice();
  const name = pad.slot != null ? T('Xbox controller (XInput, player {n})', { n: pad.slot + 1 })
    : /^wireless controller$/i.test(padName(pad.id)) ? PT_ART[auto][1] : padName(pad.id);  // Sony's DualShock 4 is just 'Wireless Controller'
  box.querySelector('#pt-state').textContent = T('Detected: {name}', { name }) + (draw !== auto ? ' · ' + T('showing the {name} drawing', { name: PT_ART[draw][1] })
    : !padKnown(pad.id) ? ' · ' + T('a layout this doesn’t know, shown as an Xbox controller') : '')
    + ' · ' + T('left stick {x}, {y}', { x: Math.round((pad.axes[0] || 0) * 100), y: Math.round(-(pad.axes[1] || 0) * 100) });
  PT.bHeld = on(1) ? PT.bHeld || performance.now() : 0;
}
// The browser's pad (standard layout first), or else the helper's XInput copy
async function testerPad() {
  const gp = [...(navigator.getGamepads?.() || [])].filter(Boolean).sort((a, b) => (b.mapping === 'standard') - (a.mapping === 'standard'))[0];
  if (gp) return { id: gp.id, buttons: gp.buttons.map(x => x.value || +x.pressed), pressed: gp.buttons.map(x => x.pressed), axes: [...gp.axes] };
  const x = API ? (await api('/api/xinput').catch(() => null))?.pads?.[0] : null;
  if (!x) return null;
  const buttons = XI_BITS.map((bit, i) => i === 6 ? x.lt / 255 : i === 7 ? x.rt / 255 : +!!(x.buttons & bit));
  return { id: 'xinput', slot: x.slot, buttons, pressed: buttons.map((v, i) => i === 6 || i === 7 ? v > .5 : !!v), axes: [x.lx / 32767, -x.ly / 32767, x.rx / 32767, -x.ry / 32767] };
}
async function padTesterTick() {
  if (!PT.open) return;
  try {
    const r = API ? await api('/api/padraw').catch(() => null) : null, box = $('#padtester');
    const b = (r?.hex?.match(/../g) || []).map(h => parseInt(h, 16));
    if (box && b.length && r.age < 2) { PT.live = 'steam'; steamTick(box, b); }
    else if (box) {
      PT.last = null;  // none (or it went to sleep): one B, Esc or a click leaves again
      const pad = await testerPad();
      PT.live = pad ? 'pad' : '';
      if (pad) padTick(box, pad);
      else {
        PT.bHeld = 0;
        if (!PT.drawn) ptBuild(box, 'xbox');
        box.querySelector('#pt-state').textContent = T('No controller found. Press a button on it, or check it’s plugged in, or paired and switched on.');
      }
    }
    if (PT.bHeld && performance.now() - PT.bHeld > 2000) return closePadTester();
    if (box) { box.querySelector('#pt-change').textContent = PT.live ? PT.change : ''; box.querySelector('.pt-foot').textContent = ptFoot(PT.live); }
  } catch {}
  PT.timer = setTimeout(padTesterTick, 40);
}
function input(action) {
  if (LOCK.on && !SR.open && !INTRO.open) return lockInput(action);  // the lock screen: nothing else (add-ons included) gets a press
  if (window.addonEmit?.('input', action)) return;  // an add-on took this press
  if (action.startsWith('zoom') && !R.open) return;  // the right stick only zooms a post; elsewhere it does nothing
  if (INTRO.open) return endIntro(true);  // any button skips the intro
  // The launch screen is over everything: B takes it down; nothing else may reach the menus hidden under it
  if (S.busy) return action === 'back' ? cancelLaunch() : undefined;
  if (PT.open) return action === 'back' && !PT.live ? closePadTester() : undefined;  // a controller in use is being tested: its B is held 2 s instead
  if (SC.shown && !SC.mini) {  // the library update window: A or B tucks it away; nothing else reaches the screen under it
    if (action === 'back' || action === 'ok') { SC.mini = true; $('#scanbox')?.classList.add('mini'); }
    return;
  }
  if (PF.open) return pfInput(action);  // the profile picker or the PIN pad
  if (SP.open) return sysAct(action);
  if (action === 'system') return Q.open || V.open || P.open ? undefined : openSys();
  if (action === 'profiles') return Q.open || V.open || P.open ? undefined : openProfiles();  // the name at the top left, clicked
  const kb = { up: () => searchMove(0, -1), down: () => searchMove(0, 1), left: () => searchMove(-1, 0), right: () => searchMove(1, 0), ok: searchEnter, back: closeSearch,
    options: searchMenu, alt: () => searchType('Delete') };
  const layers = SR.entry ? kb  // the keyboard is over the panel, typing into one of its fields
    : P.open && !Q.open  // (a Settings row's list of choices is over the panel)
    ? { up: () => panelMove(-1), down: () => panelMove(1), left: () => panelMoveX(-1), right: () => panelMoveX(1), ok: panelActivate, back: panelBack,
        prevTab: () => setupNavOn() ? setupBack() : catStep(-1), nextTab: () => setupNavOn() ? setupNext() : catStep(1) }
    : Q.open
      ? { up: () => quickMove(-1), down: () => quickMove(1), left: () => $('#quick.pill') && quickMove(-1), right: () => $('#quick.pill') && quickMove(1), ok: quickActivate, back: closeQuick, options: closeQuick }
    : TR.open
      ? { left: () => trimMove(-.5), right: () => trimMove(.5), up: () => trimWhich('start'), down: () => trimWhich('end'), prevTab: () => trimMove(-5), nextTab: () => trimMove(5),
          ok: trimPlay, options: trimExport, back: closeTrim }
    : V.open
      ? { up: () => viewerVolume(1), down: () => viewerVolume(-1), left: () => viewerSide(-1), right: () => viewerSide(1), ok: viewerToggle, back: closeViewer, prevTab: () => showMedia(V.i - 1), nextTab: () => showMedia(V.i + 1), options: viewerMore }
    : R.open
      ? { up: () => readerScroll(-1), down: () => readerScroll(1), ok: () => R.update ? readerUpdate() : readerScroll(3), back: closeReader, zoomIn: () => readerZoom(.03), zoomOut: () => readerZoom(-.03), zoomReset: () => readerZoom(0), prevTab: () => readerZoom(-.15), nextTab: () => readerZoom(.15) }
    : AP.open
      ? { up: () => achMove(0, -1), down: () => achMove(0, 1), left: () => achMove(-1, 0), right: () => achMove(1, 0), back: closeAchievements,
          prevTab: () => achTab(-1), nextTab: () => achTab(1) }
    : GP.open
      ? { up: () => gpMove(0, -1), down: () => gpMove(0, 1), left: () => gpMove(-1, 0), right: () => gpMove(1, 0), ok: gpOk, back: closeGamePage }
    : NP.open
      ? { up: () => newsMove(0, -1), down: () => newsMove(0, 1), left: () => newsMove(-1, 0), right: () => newsMove(1, 0), ok: newsOpen, back: () => NP.tab === 'price' && NP.side ? sideFocus(false) : NP.tab === 'price' && NP.deal ? priceBack() : NP.tab === 'cal' && NP.cal?.inList ? calLeave() : closeNewsPage(),
          prevTab: () => newsTab(-1), nextTab: () => newsTab(1), options: () => NP.store && storeSearch(), alt: () => spotting() && comparePrices(NP.items[NP.i]) }
    : SR.open
      ? kb
    : HUB.open
      ? { up: () => hubMove(0, -1), down: () => hubMove(0, 1), left: () => hubMove(-1, 0), right: () => hubMove(1, 0), ok: hubOpen, back: hubBack,
          prevTab: () => HUB.yr && yearStep(-1), nextTab: () => HUB.yr && yearStep(1), options: () => HUB.kind === 'stats' ? !HUB.yr && openYear() : HUB.kind === 'downloads' && sleepWhenDone() }
    : LP.open
      ? { up: () => lpMove(0, -1), down: () => lpMove(0, 1), left: () => lpMove(-1, 0), right: () => lpMove(1, 0), ok: lpOpen, back: closeLibraryPage,
          prevTab: () => lpCat(-1), nextTab: () => lpCat(1), options: lpMenu, alt: lpSort }
    : AL.open
      ? { up: () => albumMove(0, -1), down: () => albumMove(0, 1), left: () => albumMove(-1, 0), right: () => albumMove(1, 0), ok: albumOpen, back: closeAlbum,
          prevTab: () => albumTab(-1), nextTab: () => albumTab(1), options: () => albumMore() }
    : D.open
      ? { up: () => detailsMove(0, -1), down: () => detailsMove(0, 1), left: () => detailsMove(-1, 0), right: () => detailsMove(1, 0), ok: detailsActivate, back: detailsBack, options: () => openQuick(D.game) }
      : { up: () => move(0, -1), down: () => move(0, 1), left: () => move(-1, 0), right: () => move(1, 0), ok: activate, back,
          options: () => openQuick(game()), prevTab: () => setTab(S.tab - 1), nextTab: () => setTab(S.tab + 1) };
  if (layers.back === closeLibraryPage && LP_PAGING[action]) return LP_PAGING[action]();  // LT and RT page the Library's grid
  layers[action]?.();
}
// ---------- button hints: the bar at the bottom right ----------
// hintsFor() says what the buttons do right now, for whatever is focused. It follows input() above layer by layer, in the
// same order, and reads the same state: the two must be kept in step. When a button changes in input() or in a page's own
// handler, change its line here, or the bar tells people something untrue.
function hintsFor() {
  if (INTRO.open || S.busy || PT.open || SC.shown && !SC.mini || R.open) return [];  // (the reader has its own Zoom chip, in the same corner)
  const ok = l => ['a', l], back = (l = T('Back')) => ['b', l], tabs = l => [['lb', 'rb'], l], y = l => ['y', l], x = l => ['x', l];
  const kb = () => [ok(SR.zone === 'res' ? T('Open') : T('Type')), ...(SR.zone === 'res' ? [y(T('Menu'))] : []), x(T('Delete')), back(SR.entry || SR.prompt ? T('Cancel') : T('Back'))];
  if (SP.open) return [];  // Quick Access fills that corner: no bar over its rows
  if (SR.entry) return kb();
  if (LOCK.on) return Q.open ? [ok(T('Select')), ...(LOCK.sub ? [back()] : [])] : [];  // (as lockInput)
  if (P.open && !Q.open) return P.mapping ? [back(T('Cancel'))] : P.confirm ? [ok(T('Confirm')), back(T('Cancel'))] : [ok(P.side ? T('Open') : P.items[P.focusIdx?.[P.focus]]?.hint || (P.items[P.focusIdx?.[P.focus]]?.choices ? T('Choose') : T('Select'))), back()];
  if (Q.open) return [ok(T('Select')), back(T('Close'))];
  if (TR.open) return [ok(T('Play')), y(T('Export')), tabs(T('Skip 5 s')), back()];
  if (V.open) return document.body.classList.contains('video-playing') ? [] : [tabs(T('Browse')), ...(V.items[V.i]?.capture ? [y(T('More'))] : []), back(T('Close'))];
  if (AP.open) return [tabs(T('Filter')), back()];
  if (GP.open) return [ok(GP.zone ? T('View') : T('Select')), back()];
  if (NP.open) {
    const store = NP.store, n = NP.items[NP.i];
    const a = NP.tab === 'price' ? (NP.price?.connected === false ? T('Connect') : NP.side ? T('Open') : NP.deal ? T('Open shop') : n?.search ? T('Search') : T('Compare'))
      : spotting() ? (NP.btn === 1 ? T('Compare') : T('Open')) : NP.tab === 'cal' || NP.tab === 'disc' || NP.tab === 'wish' ? T('Open') : T('Read');
    return [ok(a), ...(spotting() && n ? [['x', T('Compare')]] : []), ...(store ? [y(T('Search'))] : []), tabs(T('Tabs')), back()];
  }
  if (SR.open) return kb();
  if (HUB.open && HUB.yr) return [tabs(T('Year')), back()];
  if (HUB.open) return [...(HUB.items.length || hubConnects() ? [ok(hubConnects() ? T('Connect') : T('Open'))] : []), ...(HUB.kind === 'stats' ? [y(T('Your year'))] : HUB.kind === 'downloads' ? [y(HUB.sleep ? T('Don’t sleep') : T('Sleep when done'))] : []), back()];
  if (LP.open) return [ok(LP.zone === 'head' ? (LP.h ? T('Sort and filter') : T('Search')) : LP.zone === 'cats' ? T('Browse') : T('Open')), ...(LP.zone === 'grid' && lpGame() ? [y(T('Menu'))] : []), x(T('Sort and filter')), tabs(T('Category')), back()];
  if (AL.open) return [...(albumItems().length ? [ok(T('Open')), y(T('More'))] : []), tabs(T('Views')), back()];
  if (D.open) {
    if (D.menu) return [ok(T('Select')), back(T('Close'))];
    const act = detailActions()[D.a], text = act?.more ? T('More') : /^Press/.test(enOf(act?.label || '')) ? T('Confirm') : act?.label || T('Select');
    return [ok(D.col ? (achList() ? T('Open') : T('Read')) : D.row === 1 ? T('View') : D.row === -1 ? T('Open') : D.row === -2 ? T('Read') : text), y(T('Menu')), back()];
  }
  const tab = TABS.length > 1 ? [tabs(T('Tabs'))] : [];
  if (S.zone === 2) return [ok(T('Done')), ...tab, back()];
  if (S.zone === -1) return [ok(T('Profiles')), back()];
  if (S.zone === 1) return [ok(T('Open')), ...tab, back()];
  return game() ? [ok(T('Open')), y(T('Menu')), ...tab, ['view', T('Quick Access')]] : shelfMore() ? [ok(T('See all')), ...tab] : [ok(T('Add games')), ...tab];
}
// Which pad is in use, from the browser's id as the tester knows it (Xbox when the helper reads it: it only reads XInput)
let padKind = 'xbox', padSeen = '';
const KEY_OF = { a: 'Enter', b: 'Esc', x: 'X', y: 'O', lb: 'Q', rb: 'E', view: 'F2' };  // the key that does what each button does (KEYS and LETTER_KEYS below)
const PS_OF = { a: 'Cross', b: 'Circle', x: 'Square', y: 'Triangle', lb: 'L1', rb: 'R1', lt: 'L2', rt: 'R2', view: 'Create', start: 'Options' };
// The buttons the app's own screens use can be moved (Settings › Controllers). Each action lives on one button, and a button
// is named by its place: a b x y (the face), lb rb, lt rt, view (the small one on the left) and start. PM says where each
// action is now. The d-pad, the sticks and the Guide button stay put, and so does the keyboard.
const PAD_BTNS = ['a', 'b', 'x', 'y', 'lb', 'rb', 'lt', 'rt', 'view', 'start'];  // in the browser's numbering for a standard pad
const PAD_ACTS = [['ok', T('Select'), 'a'], ['back', T('Back'), 'b'], ['options', T('Game menu'), 'y'], ['alt', T('Second action'), 'x'], ['prevTab', T('Previous tab'), 'lb'],
  ['nextTab', T('Next tab'), 'rb'], ['pageUp', T('Page up'), 'lt'], ['pageDown', T('Page down'), 'rt'], ['system', T('Quick Access'), 'view']];
const PAD_ICONS = { ok: 'check', back: 'back', options: 'more', alt: 'backspace', prevTab: 'tabPrev', nextTab: 'tabNext', pageUp: 'pageUp', pageDown: 'pageDown', system: 'grid' };  // each its own
const PAD_NOTES = { options: T('A game’s quick menu'), alt: T('Sorts the Library, deletes a letter on the keyboard'), system: T('Opens Quick Access'), pageUp: T('A page up a long list'), pageDown: T('A page down a long list') };
const PAD_DEFAULT = Object.fromEntries(PAD_ACTS.map(([a, , b]) => [a, b]));
const ACT_OF = { a: 'ok', b: 'back', x: 'alt', y: 'options', lb: 'prevTab', rb: 'nextTab', lt: 'pageUp', rt: 'pageDown', view: 'system' };  // what btn('a') and the others stand for
const SRV_BTN = { ok: 'a', back: 'b', alt: 'x', options: 'y', start: 'start', prevTab: 'lb', nextTab: 'rb', pageUp: 'lt', pageDown: 'rt', system: 'view' };  // the helper names a press by the button it was
// One button for each of the nine actions, none twice: anything else (a stored mapping gone wrong) is not used
const padMapOk = m => !!m && typeof m === 'object' && Object.keys(m).length === PAD_ACTS.length && PAD_ACTS.every(([a]) => PAD_BTNS.includes(m[a])) && new Set(Object.values(m)).size === PAD_ACTS.length;
let PM = padMapOk(S.padMap) ? S.padMap : PAD_DEFAULT;
// A button's name for the pad in use ('a' gives A, or Cross on a PlayStation pad), or its key when the last press was on the
// keyboard. Buttons are named by place: a face button is 'a' at the bottom, 'b' to the right, 'x' left, 'y' at the top.
// both: a text that also names the key for people on a keyboard ("A / Enter") says so; the keyboard's own name stands alone.
function btnName(k, both, padOnly, raw) {  // padOnly: a text about something only a controller does (never the keyboard's key); raw: k is the button itself, not the action it usually does (a game's own combos)
  const key = k === 'y' && S.optKey ? S.optKey.toUpperCase() : KEY_OF[k];
  if (lastSrc === 'key' && !padOnly && !raw) return key;
  const p = raw ? k : PM[ACT_OF[k]] || k;  // the button that does it now
  const name = padKind.startsWith('ps') ? (p === 'view' ? { ps4: 'Share', ps3: 'Select' }[padKind] || 'Create' : p === 'start' && padKind === 'ps3' ? 'Start' : PS_OF[p])
    : padKind.startsWith('sw') ? { a: 'B', b: 'A', x: 'Y', y: 'X', lb: 'L', rb: 'R', lt: 'ZL', rt: 'ZR', view: '−', start: '+' }[p]  // Nintendo's letters sit swapped
    : { a: 'A', b: 'B', x: 'X', y: 'Y', lb: 'LB', rb: 'RB', lt: 'LT', rt: 'RT', view: 'View', start: 'Menu' }[p];
  return both ? `${name} / ${key}` : name;
}
// The face buttons of a PlayStation pad are drawn as their shapes; the others are a round chip with the letter, or a pill
const PS_SHAPES = { a: '<path d="M7 7l10 10M17 7L7 17"/>', b: '<circle cx="12" cy="12" r="5.6"/>', x: '<rect x="6.6" y="6.6" width="10.8" height="10.8" rx="1.2"/>', y: '<path d="M12 5.8l6.4 11.2H5.6z"/>' };
// A button named in a sentence: its name, marked (invisibly) so that padText() can draw it as the pad's own coloured button
// where the sentence is shown as HTML. Anywhere else the marks show nothing and the plain letter stays.
const BTN_HTML = new Map();
function btn(k, both, padOnly, raw) {
  const n = btnName(k, both, padOnly, raw);
  if (both || (lastSrc === 'key' && !padOnly && !raw)) return n;
  BTN_HTML.set(n, glyph(k, raw || padOnly));
  return '\u2063' + n + '\u2063';
}
const padText = html => String(html).replace(/\u2063([^\u2063]*)\u2063/g, (m, n) => BTN_HTML.get(n) || n);
function glyph(k, raw) {  // raw, as for btn(): drawn as the pad's button even when the keyboard was used last
  const pad = raw || lastSrc !== 'key', p = raw ? k : PM[ACT_OF[k]] || k, ps = pad && padKind.startsWith('ps'), face = pad && 'abxy'.includes(p);
  return `<i class="hg${face ? ` face ${ps ? 'p' : padKind.startsWith('sw') ? 'n' : 'x'}-${p}` : ''}">${face && ps ? `<svg viewBox="0 0 24 24">${PS_SHAPES[p]}</svg>` : esc(btnName(k, 0, 0, raw))}</i>`;
}
// Drawn after each press and when a page opens or closes, and only when what it would say has changed
// The bar of button hints at the bottom right is no longer shown (hintsFor is kept: it still says what each button does).
function hintsDraw() { safely(statusDraw); safely(setupNavDraw); }
// A page opening or closing shows in the body's classes (the launch screen in its own)
let hintsBody = '';
new MutationObserver(() => { if (document.body.className !== hintsBody) { hintsBody = document.body.className; safely(hintsDraw); } })
  .observe(document.body, { attributes: true, attributeFilter: ['class'] });
new MutationObserver(() => safely(hintsDraw)).observe($('#launch'), { attributes: true, attributeFilter: ['class'] });
setInterval(() => safely(hintsDraw), 500);  // and what loads without a press (a page's list arriving): the bar follows within half a second
const KEYS = { arrowup: 'up', arrowdown: 'down', arrowleft: 'left', arrowright: 'right', enter: 'ok', escape: 'back', f2: 'system' };
const LETTER_KEYS = { w: 'up', s: 'down', a: 'left', d: 'right', ' ': 'ok', backspace: 'back', o: 'options', x: 'alt', contextmenu: 'options',
  q: 'prevTab', e: 'nextTab', pageup: 'prevTab', pagedown: 'nextTab' };
const PANEL_TAB_KEYS = { q: 'prevTab', e: 'nextTab', pageup: 'prevTab', pagedown: 'nextTab' };
// Directions repeat on our own timer while the key is down. Controllers that Steam turns into keyboard
// presses (Steam Input "desktop" mode) never auto-repeat, so the OS repeat can't be relied on.
const DIRS = new Set(['up', 'down', 'left', 'right']);
const keyHold = {};
function stopKeyHolds() { Object.values(keyHold).forEach(clearTimeout); for (const k in keyHold) delete keyHold[k]; }
const recentKeys = [];
addEventListener('keydown', e => {
  const k = e.key.toLowerCase(), typing = e.target.tagName === 'INPUT' && !SR.entry;
  if (!e.repeat) { recentKeys.unshift(e.key === ' ' ? 'Space' : e.key); recentKeys.length = Math.min(recentKeys.length, 6); }
  if (P.mapping && !e.repeat) {  // Controllers screen is waiting for the quick-menu button
    e.preventDefault();
    if (P.mapping !== true) { if (k === 'escape') { P.mapping = false; renderPanel(); } return; }  // (or for a pad button: only Esc, which cancels)
    P.mapping = false;
    if (k !== 'escape' && !KEYS[k]) { S.optKey = k; save(); toast(T('Quick menu set to that button ({key})', { key: e.key === ' ' ? T('Space') : e.key })); }
    return renderPanel();
  }
  if ((e.ctrlKey || IS_MAC && e.metaKey) && ['+', '-', '=', '0'].includes(e.key)) return e.preventDefault();  // no page zoom: Settings › General › UI scale does that
  if (S.busy) {  // the launch screen: only B (Esc, Backspace) does anything
    const a = KEYS[k] || LETTER_KEYS[k];
    if (a) { e.preventDefault(); if (!e.repeat) inputFrom('key', a); }
    return;
  }
  // Quick Access over the Library page or Search takes the keys itself
  if (LP.open && !SR.open && !P.open && !SP.open && !e.ctrlKey && !e.altKey && !e.metaKey && e.key.length === 1 && /[a-z0-9]/i.test(e.key)
      && k !== S.optKey) { e.preventDefault(); openSearch(LP.mode || null); return searchKey(e.key); }  // typing on the Library page searches it, W A S D Q E O X included
  if (SR.open && !SP.open && !e.ctrlKey && !e.altKey && !e.metaKey) {
    if (e.key === 'Backspace') { e.preventDefault(); searchType('Delete'); return afterKey(); }
    if (SR.entry && e.key.length === 1 && k !== S.optKey) { e.preventDefault(); return entryKey(e.key); }
    if (e.key.length === 1 && /[a-z0-9 ]/i.test(e.key) && k !== S.optKey) { e.preventDefault(); return searchKey(e.key); }
  }
  if (SR.entry && (e.ctrlKey || IS_MAC && e.metaKey) && k === 'v') { e.preventDefault(); kbToDone(); searchFocus(); return searchType('Paste'); }
  if (IS_MAC && e.metaKey) return;  // the Mac's own ⌘ shortcuts (⌘Q, ⌘H…) stay the Mac's
  if (!typing && S.optKey && k === S.optKey && (!P.open || SR.entry)) { e.preventDefault(); if (!e.repeat) input('options'); return; }
  // While typing in a field, only up/down/Enter/Esc belong to the panel; everything else types.
  let act = KEYS[k] || (!typing && (P.open ? (k === ' ' ? 'ok' : PANEL_TAB_KEYS[k] || null) : LETTER_KEYS[k]));  // (in a panel: Space, and Q / E / Page up / Page down for the tabs and the setup guide's Back and Next)
  if (typing && (k === 'arrowleft' || k === 'arrowright')) act = null;
  if (act && DIRS.has(act)) {
    e.preventDefault();
    if (e.repeat || keyHold[k]) return;
    const start = performance.now();
    inputFrom('key', act);
    const again = () => { inputFrom('key', act); keyHold[k] = setTimeout(again, performance.now() - start > 1500 ? 55 : 105); };
    keyHold[k] = setTimeout(again, 340);
  } else if (act) { e.preventDefault(); if (!e.repeat) inputFrom('key', act); }
  else if (!typing && !P.open && k === 'f') toggleFS();
  else if (!typing && !P.open && k === 'm') { S.sound = !S.sound; save(); toast(S.sound ? T('Sound on') : T('Sound off')); }
  S.pad = false;
});
addEventListener('keyup', e => { const k = e.key.toLowerCase(); clearTimeout(keyHold[k]); delete keyHold[k]; });
addEventListener('blur', stopKeyHolds);
let wheelAt = 0;
addEventListener('wheel', e => {
  if (e.ctrlKey) return e.preventDefault();  // Ctrl + wheel (and a touchpad pinch) would zoom the page
  if (P.open || D.open || R.open || V.open || Q.open || NP.open || AL.open || SR.open || LP.open || HUB.open || SP.open) return;  // only the home row, not under a page or menu
  const now = performance.now(); if (now - wheelAt < 90) return; wheelAt = now;
  if (S.zone !== 0) { S.zone = 0; update(); }
  move(Math.sign(e.deltaY || e.deltaX), 0);
}, { passive: false });
// No pinch zoom either (styles.css touch-action says so too, but a window doesn't always honour it)
addEventListener('touchmove', e => { if (e.touches.length > 1) e.preventDefault(); }, { passive: false });
// Touch: a sideways drag over the covers moves along the row, one cover per cover-width dragged. The tap that ends a
// drag doesn't open anything.
const SWIPE = { id: null, x: 0, moved: false };
strip.addEventListener('pointerdown', e => { SWIPE.moved = false; if (e.pointerType === 'touch' && !S.busy) Object.assign(SWIPE, { id: e.pointerId, x: e.clientX }); });
strip.addEventListener('pointermove', e => {
  if (e.pointerId !== SWIPE.id) return;
  const step = (STRIP.w + STRIP.gap) * uiScale() || innerWidth / 8;  // the row is scaled with the UI
  while (Math.abs(e.clientX - SWIPE.x) >= step) {
    const d = e.clientX < SWIPE.x ? 1 : -1;
    SWIPE.x -= d * step; SWIPE.moved = true;
    if (S.zone !== 0) S.zone = 0;
    move(d, 0);
  }
});
['pointerup', 'pointercancel'].forEach(t => strip.addEventListener(t, e => { if (e.pointerId === SWIPE.id) SWIPE.id = null; }));
strip.addEventListener('click', e => {
  if (SWIPE.moved) { SWIPE.moved = false; return; }
  const t = e.target.closest('.tile'); if (!t) return;
  const i = +t.dataset.i;
  S.zone = 0;
  if (i === idx()) activate(); else { select(i); tick(760, .035, .022); save(); update(); }
});
// ---------- idle dimming (Settings › General › Dim when idle) ----------
// lastActive (above) is the last press, touch, mouse move or wheel turn, from the controller helper, the browser's pad or the keys.
// The first input after dimming only wakes: it is kept from the page, and a pad press that was already down is ignored a moment.
const DIM_STEPS = [0, 2, 5, 10, 20];
const dimMinutes = () => DIM_STEPS.includes(S.dimMin) ? S.dimMin : 5;
let dimmed = false, dimWokeAt = -1e9, dimMove = 0, dimVideos = [];
const dimBusy = () => RUN.size || P.setup || P.working || S.busy || SC.shown || queueTimer || INTRO.open || PT.open;
function dimOn() {
  dimmed = true; awake = false;  // the scenery and the floating cover stop drawing
  const c = $('#dimclock'), r = $('#clock').getBoundingClientRect();
  c.style.transition = 'none'; c.style.transform = `translate(${r.left}px, ${r.top}px)`; c.offsetWidth; c.style.transition = '';  // starts where the clock was
  const drift = () => { c.style.transform = `translate(${5 + Math.random() * 82}vw, ${6 + Math.random() * 86}vh)`; };
  setTimeout(drift, 50); dimMove = setInterval(drift, 60000);
  dimVideos = [...document.querySelectorAll('video')].filter(v => !v.paused); dimVideos.forEach(v => v.pause());
  document.body.classList.add('dim'); clearTimeout(idleT); hidePointer();
}
function dimOff(byInput) {
  if (!dimmed) return;
  dimmed = false; clearInterval(dimMove); document.body.classList.remove('dim');
  if (byInput) dimWokeAt = performance.now();
  dimVideos.forEach(v => v.play?.().catch(() => {})); dimVideos = [];
  lastActive = Date.now(); wake();
}
setInterval(() => {
  if (dimmed) return void (dimBusy() && dimOff());  // a game started, or something to watch began
  const m = dimMinutes();
  if (!m || dimBusy() || document.hidden || !document.hasFocus()) return;
  if (V.youtube?.getPlayerState?.() === 1 || [...document.querySelectorAll('video:not([loop])')].some(v => !v.paused && !v.ended)) lastActive = Date.now();  // watching is use
  if (Date.now() - lastActive > m * 60000) dimOn();
}, 5000);
// Any input while dimmed wakes the screen and goes no further (capture: before every other handler)
['keydown', 'keyup', 'pointerdown', 'pointerup', 'mousedown', 'mouseup', 'click', 'dblclick', 'contextmenu', 'wheel', 'touchstart', 'touchend'].forEach(t => addEventListener(t, e => {
  if (!dimmed && performance.now() - dimWokeAt > 400) return;
  if (dimmed && !/^(key|mouse|pointer|touch)up$/.test(t)) dimOff(true);
  e.stopImmediatePropagation(); e.preventDefault();
}, { capture: true, passive: false }));
addEventListener('focus', () => dimOff());  // coming back to the window
let idleT;
let mouseAt = null;  // a window opening under a still pointer fires one move: only real movement shows it
// Hiding it: the page's cursor: none only takes once the mouse moves, so the window nudges the pointer a pixel and back (moves
// it doesn't count as use for a moment)
let nudgedAt = -1e9;
function hidePointer() {
  document.body.classList.add('idle');
  if (window.pywebview?.api?.hide_pointer) { nudgedAt = performance.now(); window.pywebview.api.hide_pointer(); }
}
addEventListener('pywebviewready', () => { if (document.body.classList.contains('idle')) hidePointer(); });
addEventListener('mousemove', e => { const at = e.screenX + ',' + e.screenY, first = !mouseAt, same = at === mouseAt; mouseAt = at; if (first || same || performance.now() - nudgedAt < 400) return; pointerUsed(true); dimOff(true); document.body.classList.remove('idle'); clearTimeout(idleT); idleT = setTimeout(hidePointer, 2500); });
// The mouse's own Back button works like B everywhere, so a mouse can leave pages that have nothing to click to close them
addEventListener('mouseup', e => { if (e.button === 3) { e.preventDefault(); safely(() => inputFrom('mouse', 'back')); } });
// Touch and mouse: one round back button over every page and menu, doing what B does on the top one. It shows once a
// pointer is used and goes again with the controller or the keys, so a controller-only screen never has it.
const pointerUsed = on => document.body.classList.toggle('ptr', on);
$('#backbtn').addEventListener('click', () => inputFrom('mouse', 'back'));  // exactly B: the page on top decides what that closes
$('#launch').addEventListener('click', e => { if (S.busy && e.detail < 2) cancelLaunch(); });  // a tap hides the launch screen as B does (not the second click of the double-click that started the game)
hidePointer();  // no pointer at start: it shows once the mouse moves
addEventListener('pointerdown', e => { pointerUsed(true); document.body.classList.toggle('touch', e.pointerType === 'touch'); }, { capture: true, passive: true });  // (the on-screen back button is for fingers only: a mouse has Esc and the keyboard beside it)
// The corner with the name and the clock opens Quick Access (the controller's View or Steam button), for touch
$('header').addEventListener('click', e => { if (e.target.closest('.user, .status')) inputFrom('mouse', e.target.closest('.user') ? 'profiles' : 'system'); });
// The platform tabs fade when not in use and can't be tapped then: a touch or the mouse at the bottom brings them back
function peekTabs() { document.body.classList.add('tabs-peek'); clearTimeout(tabsPeekT); tabsPeekT = setTimeout(() => document.body.classList.remove('tabs-peek'), 2500); }
let tabsWereHidden = false;  // the touch that brings them back doesn't also pick one
$('footer').addEventListener('pointerdown', () => { tabsWereHidden = !document.body.matches('.zone-2, .tabs-peek'); peekTabs(); });
$('footer').addEventListener('pointermove', e => { if (e.pointerType === 'mouse') peekTabs(); });
// Settings by mouse: the right button goes back as B does (not in a text field, which keeps its own menu), and a click
// beside a dialog (the artwork picker) closes it
$('#panel').addEventListener('contextmenu', e => { if (e.target.closest('input')) return; e.preventDefault(); if (!SR.open) inputFrom('mouse', 'back'); });
$('#panel').addEventListener('click', e => { if (e.target.id === 'panel' && !P.setup && !pageMode()) panelBack(); });
let wallT;  // the scenery is redrawn for the new shape once resizing settles
addEventListener('resize', () => { sizeCanvases(); placeStrip(false); tabsInView(false); clearTimeout(wallT); wallT = setTimeout(buildWallpaper, 250); });
document.addEventListener('fullscreenchange', () => setTimeout(() => placeStrip(false), 50));

// Gamepad (standard mapping): d-pad / left stick with key-repeat, A select, B back, LB/RB source, Start fullscreen.
const held = {};
// Holding a direction repeats after a short pause, and speeds up after holding for a while.
function rep(k, on, t, fn) {
  if (!on) return void delete held[k];
  const h = held[k];
  if (!h) { held[k] = { next: t + 340, start: t }; safely(fn); }
  else if (t >= h.next) { h.next = t + (t - h.start > 1500 ? 55 : 105); safely(fn); }
}
function edge(k, on, fn) { if (on && !held[k]) { held[k] = 1; safely(fn); } else if (!on) delete held[k]; }
// A failing handler must never stop the polling loop, or the controller goes dead until a reload.
function safely(fn) { try { const r = fn(); r?.catch?.(e => console.error(e)); } catch (e) { console.error(e); } }
// ---------- controller through the helper ----------
// The helper reads XInput itself (Xbox pads, and a Steam Controller or any pad Steam Input presents as an Xbox pad) and
// sends each action here, so the controller works even when the browser's gamepad support doesn't see it.
const HP = { live: false, seq: 1e12, pads: 0 };
async function helperPad() {
  for (;;) {
    try {
      if (!HP.mapSent) { HP.mapSent = true; sendPadMap(); }  // the helper's overlay learns the buttons from the helper: tell it again after it restarts
      const r = await (await fetch(`/api/pad?after=${HP.seq}`, { cache: 'no-store' })).json();
      HP.live = true; HP.pads = r.pads;
      // Every page open on the helper hears the controller: only Ultra Front End's own window acts on it, or a browser tab
      // you're looking at. A tab in the background (or a test page) pressing along opened program pickers by itself.
      const mine = window.pywebview || (document.visibilityState === 'visible' && document.hasFocus());
      if (mine) r.actions.forEach(a => { S.pad = true; padAction(a); });
      HP.seq = r.seq;
    } catch {
      HP.live = false; HP.mapSent = false;
      await new Promise(res => setTimeout(res, 3000));
    }
  }
}
// One press can arrive twice: from the helper and as a key Steam Input types for the same controller. Count it once.
const LAST_INPUT = {};
let lastSrc = null;  // 'key', 'xinput', 'pad' or 'mouse': A on a text field opens the on-screen keyboard unless it came from a real keyboard
function inputFrom(src, act) {
  if (dimmed) return dimOff(true);  // the first press only wakes the screen
  if (performance.now() - dimWokeAt < 350) return;  // and a pad button that was already down doesn't act
  if (P.mapping && P.mapping !== true && (src === 'pad' || src === 'xinput')) return;  // waiting for a button to give an action: the d-pad and sticks don't move the list
  wake(); lastActive = Date.now();
  const now = performance.now(), last = LAST_INPUT[act];
  if (last && last.src !== src && now - last.t < 220) return;
  const wasKey = lastSrc === 'key', wasKind = padKind;
  LAST_INPUT[act] = { src, t: now }; lastSrc = src;
  if (src !== 'mouse') { pointerUsed(false); if (!document.body.classList.contains('idle')) hidePointer(); }  // a controller or the keyboard: the mouse pointer goes until the mouse moves
  if (src === 'pad' || src === 'xinput') padKind = src === 'pad' ? padDrawing(padSeen) : 'xbox';  // what the hint bar and the texts call the buttons
  safely(() => input(act));
  // switched between the keyboard and a controller (or to another kind of pad): the open menu's texts name the new buttons
  if (src !== 'mouse' && (wasKey !== (src === 'key') || wasKind !== padKind)) safely(() => { if (SP.open) renderSys(); if (P.open) renderPanel(); });
  safely(hintsDraw);
}
// Where a pad button becomes an action, for the browser's pad (poll) and the helper's (padAction): the one place PM is read.
// While Settings › Controllers waits for a button the press goes there instead, and nothing else happens.
function padPress(src, p) {
  if (P.mapping && P.mapping !== true) { lastActive = Date.now(); return padAssign(p); }
  if (p === 'start' && held['p-view'] || p === 'view' && held['p-start']) return;  // View and Start held together is the reset below, not two presses
  const act = PAD_ACTS.find(([a]) => PM[a] === p)?.[0] || (p === 'start' ? 'options' : '');  // Start is the game's menu until it is given another job
  if (act) inputFrom(src, act);
}
// A press from the helper, which names each button after what it did before they could be moved
function padAction(a) {
  if (a === 'padReset') return padResetHold();
  if (SRV_BTN[a]) return padPress('xinput', SRV_BTN[a]);
  inputFrom('xinput', a === 'guide' ? 'system' : a);  // the Guide button, the d-pad and the sticks are not moved
}
// Button p was pressed for the action P.mapping names. A button another action had changes places with it, so every action keeps one.
// The button on Back cancels, like Esc (Swap Select and Back is the way to give Select that button).
function padAssign(p) {
  const act = P.mapping; P.mapping = false;
  if (p !== PM.back) {
    const m = { ...PM }, other = PAD_ACTS.find(([a]) => PM[a] === p)?.[0], name = a => PAD_ACTS.find(x => x[0] === a)[1];
    if (other) m[other] = m[act];
    m[act] = p;
    if (m[act] !== PM[act]) {
      toast(other && other !== act ? T('{action} is on {button}, and {other} moved to {otherButton}', { action: name(act), button: btn(p, 0, 0, 1), other: name(other), otherButton: btn(m[other], 0, 0, 1) }) : T('{action} is on {button}', { action: name(act), button: btn(p, 0, 0, 1) }), 3500);
      setPadMap(m);
    }
  }
  renderPanel();
}
function setPadMap(m) { if (m && !padMapOk(m)) return; if (m) S.padMap = PM = m; else { delete S.padMap; PM = PAD_DEFAULT; } save(); sendPadMap(); safely(hintsDraw); }
// The in-game menu is its own page: the helper keeps the buttons for it (null: as they came). The accent colour goes along, for the helper's on-screen display.
const sendPadMap = () => { if (API) api('/api/padmap', { map: PM === PAD_DEFAULT ? null : PM, accent: accentId(), scale: uiScale(), sound: S.sound ? S.uiVolume ?? 60 : 0 }).catch(() => { HP.mapSent = false; }); };
// Holding View and Start for 3 seconds puts the buttons back, from Home (or the Quick Access or quick menu those buttons opened)
let chordAt = 0;
function padChord(on, t) {
  if (!on) return void (chordAt = 0);
  if (!chordAt) chordAt = t;
  else if (chordAt > 0 && t - chordAt > 3000) { chordAt = -1; padResetHold(); }
}
function padResetHold() {
  if (S.busy || [INTRO, PT, R, P, TR, V, AP, GP, NP, SR, HUB, LP, AL, D].some(x => x.open)) return;
  if (Q.open) closeQuick();
  if (SP.open) closeSys();
  setPadMap(null); toast(T('Controller buttons are back to how they started'), 3500);
}
function poll() {
  requestAnimationFrame(poll);
  const t = performance.now();
  // XInput pads already come through the helper; the browser handles the rest (DualSense, Switch Pro). On a Mac the browser reads them all
  // Only while this window has the focus: a browser reads the pad even behind a game, so B there opened the Exit menu here
  const gp = !document.hasFocus() ? null : [...(navigator.getGamepads?.() || [])].find(p => p && !(!IS_MAC && HP.live && HP.pads && /xinput|xbox/i.test(p.id)));
  if (gp) {
    const b = n => !!gp.buttons[n]?.pressed, ax = n => gp.axes[n] || 0;
    padSeen = gp.id;
    if (gp.buttons.some(x => x.pressed) || gp.axes.some(a => Math.abs(a) > .5)) { lastActive = Date.now(); dimOff(true); }  // any pad activity counts, mapped or not, and wakes a dimmed screen
    if (!S.pad && (gp.buttons.some(x => x.pressed) || gp.axes.some(a => Math.abs(a) > .5))) S.pad = true;
    rep('u', b(12) || ax(1) < -.55, t, () => inputFrom('pad', 'up'));
    rep('d', b(13) || ax(1) > .55, t, () => inputFrom('pad', 'down'));
    rep('l', b(14) || ax(0) < -.55, t, () => inputFrom('pad', 'left'));
    rep('r', b(15) || ax(0) > .55, t, () => inputFrom('pad', 'right'));
    PAD_BTNS.forEach((p, i) => edge('p-' + p, b(i), () => padPress('pad', p)));  // the buttons: what each one does is PM's say (padPress)
    padChord(b(8) && b(9), t);
    edge('L3R3', b(10) && b(11), () => inputFrom('pad', 'zoomReset'));
    if (IS_MAC) edge('p-guide', b(16), () => inputFrom('pad', 'system'));  // the guide button (on Windows the helper hears it)
    if (Math.abs(ax(3)) > .35 && t - (poll.zoomT || 0) > 50) { poll.zoomT = t; inputFrom('pad', ax(3) < 0 ? 'zoomIn' : 'zoomOut'); }
  }
  if (P.open && P.view === 'pad') padLive();
}
// Controllers screen: shows what the browser sees, to sort out controllers with unusual button layouts.
const PAD_NAMES = ['A', 'B', 'X', 'Y', 'LB', 'RB', 'LT', 'RT', 'View', 'Menu', 'L3', 'R3', 'Up', 'Down', 'Left', 'Right', 'Guide'];
function padLive() {
  const els = document.querySelectorAll('#panel .padlive'); if (!els.length) return;
  const pads = [...(navigator.getGamepads?.() || [])].filter(Boolean);
  const keys = `<br><br><b>${T('Keys received:')}</b> ${recentKeys.length ? recentKeys.map(esc).join(', ') : T('none yet')}`;
  const html = !pads.length
    ? T('<b>No controller seen directly.</b> If pressing its buttons adds entries below, Steam is turning your controller into keyboard keys (Steam Input desktop mode). Add the frontend to Steam as a non-Steam game and open it from there, or use “Set the quick-menu button” above for Y.') + keys
    : pads.map(p => {
      const down = p.buttons.map((x, i) => x.pressed ? `${i}${p.mapping === 'standard' && PAD_NAMES[i] ? ` (${PAD_NAMES[i]})` : ''}` : null).filter(Boolean);
      return `<b>${esc(p.id)}</b><br>${p.mapping === 'standard' ? T('Standard layout') : T('Non-standard layout: buttons may be mixed up')} · ${T('{n} buttons', { n: p.buttons.length })}<br>${T('Pressed now: {list}', { list: down.length ? down.join(', ') : T('nothing') })}`;
    }).join('<br><br>') + keys;
  els.forEach(el => { if (el.innerHTML !== html) el.innerHTML = html; });
}
function clock() { $('#clock').textContent = $('#dimclock').textContent = timeIn(PROFILE.timezone); }
// ---------- status icons by the clock ----------
// Small line icons left of the clock, only for what has something to say: a download or install under way, Do not disturb, a
// controller (marked when its battery is low), the Wi-Fi (struck through when a site couldn't be reached and there is no Wi-Fi to
// show), and the battery of a handheld or laptop. They come from /api/status, the reads Quick Access already does, polled every 30
// seconds and never while a game runs. Wired networks can't be told apart, so they show nothing. Switch: Settings › General.
const STI = { data: null, html: '' };
const stiBattery = (b, hh) => {
  // its level as a bar inside; while charging the bar is faint and a bolt sits on it
  const bar = `<rect x="4.5" y="9.5" width="${(12 * clamp(b.level, 0, 100) / 100).toFixed(1)}" height="5" rx=".8" fill="currentColor" stroke="none"${b.charging ? ' opacity=".3"' : ''}/>${b.charging ? '<path d="M11.7 8.2l-3.6 4.4h2.9l-1 3.2 3.7-4.5h-3z" fill="currentColor" stroke="none"/>' : ''}`;
  return `${icon('battery').replace('</svg>', bar + '</svg>')}${hh ? `<small>${b.level}%</small>` : ''}`;
};
function statusIcons() {
  const el = $('#sticons'), s = STI.data, out = [];
  if (!el) return;
  if (S.statusIcons !== false) {
    if (ACT.seen.install >= 2 || ACT.seen.dl >= 2) out.push(icon('download'));
    if (s?.dnd) out.push(icon('bellOff'));
    if (s?.pads && s.padLow) out.push(icon('padLow'));  // a controller only when its battery is low
    const w = s?.wifi;
    if (w?.connected && !w.off) out.push(icon(w.signal == null || w.signal > 66 ? 'wifi' : w.signal > 33 ? 'wifi2' : 'wifi1'));
    else if (s?.down) out.push(icon('wifiOff'));
    if (s?.power) out.push(`<span class="sti-batt">${stiBattery(s.power, true)}</span>`);  // a handheld's or a laptop's
  }
  const html = out.join('');
  if (html !== STI.html) { STI.html = html; el.innerHTML = html; }
}
async function pollStatus() {
  if (!API || RUN.size || S.statusIcons === false) return;
  try { STI.data = await api('/api/status'); } catch { return; }
  statusIcons();
}

// ---------- boot ----------
drawButtons();
// The home buttons lean towards the mouse and catch the light, as the chosen game's cover does
$('#buttons').addEventListener('pointermove', e => {
  const ring = e.target.closest('.btn')?.querySelector('.ring');
  if (!ring || e.pointerType === 'touch') return;
  const r = ring.getBoundingClientRect(), x = clamp((e.clientX - r.left) / r.width, 0, 1), y = clamp((e.clientY - r.top) / r.height, 0, 1);
  for (const [k, v] of [['--rx', `${(.5 - y) * 22}deg`], ['--ry', `${(x - .5) * 22}deg`], ['--mx', `${x * 100}%`], ['--my', `${y * 100}%`]]) ring.style.setProperty(k, v);
});
$('#buttons').addEventListener('click', e => { const b = e.target.closest('.btn'); if (b) { S.zone = 1; S.btn = +b.dataset.i; update(); activate(); } });
$('#tabs').addEventListener('click', e => { const t = e.target.closest('.tab'); if (t && !tabsWereHidden) setTab(+t.dataset.i); tabsWereHidden = false; });
strip.addEventListener('contextmenu', e => {
  const t = e.target.closest('.tile'); if (!t) return;
  e.preventDefault(); S.zone = 0; select(+t.dataset.i); update(); openQuick(game());
});
$('#panel .pside').addEventListener('click', e => {
  const c = e.target.closest('.pcat'); if (!c) return;
  if (P.br) brDone(null);
  P.view = c.dataset.cat; P.focus = 0; P.confirm = null; P.side = false; tick(640, .04); renderPanel(); followQueue();
});
$('#panel .plist').addEventListener('click', e => {
  const r = e.target.closest('.prow, .pthumb'); if (!r || SR.open || r.classList.contains('info')) return;
  if (r.classList.contains('pinput')) e.preventDefault();  // the label would pass the click on to its field and focus it under the keyboard
  P.side = false;
  P.focus = P.focusIdx.indexOf(+r.dataset.i); P.confirm = P.confirm && P.items[+r.dataset.i]?.key === P.confirm ? P.confirm : null;
  lastSrc = 'mouse'; panelActivate();
});
buildWallpaper();
sizeCanvases();
clock(); setInterval(clock, 5000);
setTimeout(pollStatus, 1500); setInterval(pollStatus, 30000);
W.raf = requestAnimationFrame(drawWorld);
requestAnimationFrame(poll);
// The helper quits a while after the UI is closed (when started by Start Frontend.bat); the ping also picks up new games.
if (API) setInterval(watchLibrary, 5000);
if (API) api('/api/ping').then(r => setOs(r.os)).catch(() => {});  // Windows or a Mac, before the first full ping

if (API) setInterval(watchRunning, 3000);
// A quiet warning when the controller runs low, once per charge
let lowWarned = false;
if (API) setInterval(async () => {
  const b = (await api('/api/padraw').catch(() => ({}))).battery;
  if (b == null) return;
  if (b > 20) lowWarned = false;
  else if (b <= 15 && !lowWarned) { lowWarned = true; toast(T('Controller battery low: {n}%', { n: b }), 6000); }
}, 60000);
if (API) helperPad();
renderProfile();
runIntro();
// Nothing shows until the games and background are ready, then it all fades in together. The timer means it can never stay dark.
const pageReady = () => document.body.classList.add('ready');
setTimeout(pageReady, 4000);
const firstRow = loadLibrary().then(() => buildRow(true));
let firstSettings = Promise.resolve();
if (API) {
  firstSettings = api('/api/settings').then(d => {
    PROFILE = d.profile; renderProfile();
    S.artBg = d.options.artBackground; applyBackgroundMode(); S.score = d.options.showScore; for (const k of ['scoreSteam', 'scoreUsers', 'scoreOpenCritic']) S[k] = d.options[k];
    if (!PROFILE.setupDone) openSetup();  // first launch: the setup guide
  }).catch(() => {});
}
Promise.all([firstRow, firstSettings]).then(() => {
  const t0 = performance.now();
  const wait = () => !S.artBg || $('#gamebg').children.length || performance.now() - t0 > 1200 ? pageReady() : setTimeout(wait, 40);
  wait();
}).catch(pageReady);
