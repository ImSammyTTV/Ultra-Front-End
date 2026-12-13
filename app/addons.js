// ---------- Add-ons ----------
// Small extras people can install from Settings › Add-ons. Each add-on is one script that calls UFE.addon({...}).
// The catalogue (addons/catalog.json) lists what can be installed: id, title, description, author, icon, script.
// Each add-on gets its own api (see ADDONS.md): places to draw, events, the library, the song playing, sound, its own
// settings and storage, its own rows in Quick Access and Settings. Everything it adds through the api (listeners,
// timers, styles, rows, elements) is taken away again when it's removed, so a removed add-on leaves nothing behind.
const ADDONS = { catalog: [], loaded: {}, defs: {}, ctx: {}, events: {}, qa: {}, gm: {} };
// items add-ons put in a game's ⋯ menu: api.gameMenu(game => [{ label, run }])
const addonGameItems = game => Object.values(ADDONS.gm).flatMap(fn => { try { return fn(game) || []; } catch (e) { console.error(e); return []; } });
const addonState = () => { try { return JSON.parse(localStorage.getItem('fe-addons') || '{}'); } catch { return {}; } };
const addonSave = st => { try { localStorage.setItem('fe-addons', JSON.stringify(st)); } catch {} };
// An add-on's own words in the page's language: its translations ({ de: { 'English text': 'Deutsch' } }, in UFE.addon() and in its
// addon.json for the title and description), else the app's own dictionary where the English is the same, else the English.
// A built-in add-on's texts are in the language packs like the rest of the app's; nothing is ever translated for an add-on written by someone else.
const addonText = (id, text, v) => {
  const own = ADDONS.defs[id]?.translations?.[LANG]?.[text] ?? ADDONS.catalog.find(a => a.id === id)?.translations?.[LANG]?.[text];
  return typeof own === 'string' && own ? fill(own, v) : Tv(text, v);
};
// the title or description in the Add-ons list: the built-in ones from the dictionaries, one from your folder as its addon.json translates it
const addonWord = (a, field) => a.translations?.[LANG]?.[a[field]] || (a.own ? a[field] : Tv(a[field]));

// events: the app calls addonEmit; add-ons listen with api.on(name, fn)
function addonEmit(name, data) {
  let used = false;
  for (const fn of [...(ADDONS.events[name] || [])]) { try { if (fn(data) === true) used = true; } catch (e) { console.error(e); } }
  return used;  // for 'input': true when an add-on took the press
}
// the song playing, asked for only while an add-on listens for 'song'
let addonSongKey = null;
setInterval(async () => {
  if (!ADDONS.events.song?.length || typeof api !== 'function') return;
  try {
    const s = await api('/api/nowplaying'), key = s?.title ? `${s.title}|${s.artist}|${s.playing}` : '';
    if (key !== addonSongKey) { addonSongKey = key; addonEmit('song', s?.title ? s : null); }
  } catch {}
}, 5000);

// one add-on's own api: the same for every add-on, but what it adds is remembered so it can be taken away
function addonApi(id) {
  const own = { off: [], timers: [], els: [], styles: [] };
  const ctx = {
    id, version: 2, lang: LANG,  // lang: the page's language code ('en', 'es', 'pt-BR', 'fr', 'de')
    // text in the page's language: api.T('Hello {name}', { name }) uses this add-on's translations, then the app's own words
    T: (text, v) => addonText(id, text, v),
    // where it can draw: 'header' (by the clock), 'home' (a layer over the home screen), 'quickaccess' (top of Quick Access)
    slot: name => document.querySelector(`[data-addon-slot="${name}"]`),
    add(slotName, el) { const s = ctx.slot(slotName); if (!s || !el) return null; slotName === 'header' && s.querySelector('#clock') ? s.querySelector('#clock').before(el) : s.append(el); own.els.push(el); return el; },
    css(text) { const st = document.createElement('style'); st.dataset.addon = id; st.textContent = text; document.head.append(st); own.styles.push(st); return st; },
    // events: 'game:details' {game} (a game's page opens), 'game:details:close', 'game:start' {game}, 'game:running' {games}, 'game:exit' {game}, 'song' {title, artist, playing, art} or null,
    // 'quickaccess:open', 'quickaccess:close', 'input' (the button pressed: return true to take it), 'library' (games list)
    on(name, fn) { (ADDONS.events[name] ||= []).push(fn); const off = () => { ADDONS.events[name] = (ADDONS.events[name] || []).filter(f => f !== fn); }; own.off.push(off); return off; },
    // items for a game's ⋯ menu: fn(game) returns [{ label, run }] (asked each time the menu opens)
    gameMenu: fn => { ADDONS.gm[id] = fn; },
    every(ms, fn) { const t = setInterval(fn, Math.max(1000, ms)); own.timers.push(t); return t; },  // at most once a second
    after(ms, fn) { const t = setTimeout(fn, ms); own.timers.push(t); return t; },
    // the library and what's running
    games: () => LIB.map(g => ({ id: g.id, title: g.title, platform: g.platform, cover: g.cover, installed: g.installed !== false, lastPlayed: g.lastPlayed || 0, favorite: !!g.favorite })),
    game: gid => ctx.games().find(g => g.id === gid) || null,
    running: () => ctx.games().filter(g => RUN.has(g.id)),
    launch: gid => { const g = LIB.find(x => x.id === gid); if (g) launchGame(g); },
    // the song Windows is playing, and its controls: 'play', 'next', 'prev'
    nowPlaying: () => api('/api/nowplaying').then(s => s?.title ? s : null).catch(() => null),
    media: action => api('/api/overlay', { action: { play: 'media-play', next: 'media-next', prev: 'media-prev' }[action] }).catch(() => {}),
    volume: () => api('/api/volume').catch(() => null),
    setVolume: delta => api('/api/volume', { delta }).catch(() => null),
    // the person and the app
    profile: () => ({ name: PROFILE.name, avatar: PROFILE.avatar, timezone: PROFILE.timezone }),
    timezone: () => PROFILE.timezone,
    // talking to them
    toast: (text, ms) => toast(String(text), ms),
    ask: (label, done, max = 60) => openSearch(null, text => done(text.trim()), { id: 'addon', label, max }),  // the on-screen keyboard
    sound: (pitch = 760, level = .06) => tick(pitch, level),
    openSettings: () => { closeSys?.(); openPanel(); },
    // its own saved things: settings (shown in its Settings page) and a small store for anything else
    settings: (aid = id) => addonState()[aid]?.settings || {},
    saveSettings(aid, patch) { if (typeof aid === 'object') { patch = aid; aid = id; } const st = addonState(); st[aid] = { ...(st[aid] || {}), settings: { ...(st[aid]?.settings || {}), ...patch } }; addonSave(st); addonRefresh(aid); if (typeof P !== 'undefined' && P.open && P.view === 'addons') renderPanel(); },  // (its row shows the new value at once)
    store: {
      get: (key, fallback = null) => { try { const v = localStorage.getItem(`fe-addon-${id}-${key}`); return v == null ? fallback : JSON.parse(v); } catch { return fallback; } },
      set: (key, value) => { try { localStorage.setItem(`fe-addon-${id}-${key}`, JSON.stringify(value)); } catch {} },
      remove: key => { try { localStorage.removeItem(`fe-addon-${id}-${key}`); } catch {} },
    },
    // rows of its own in Quick Access: rows() returns [{ icon, label, sub, value, run }], asked each time it's drawn
    // opts: { title, icon } for the row they fold under (the add-on's own title if not given)
    quickAccess(rows, opts = {}) { ADDONS.qa[id] = rows; ADDONS.qaOpts = { ...(ADDONS.qaOpts || {}), [id]: opts }; return () => delete ADDONS.qa[id]; },
    refresh: () => { if (typeof SP !== 'undefined' && SP.open) renderSys(); },
    icon: name => icon(name),
    // a card of its own over the game, in the corner: { icon, text, sub, progress 0-100 }, or null to take it away.
    // Shown only while a game runs; send it again at least every two minutes, or it's taken away (the add-on stopped).
    hud: item => { own.hud = !!item; return api('/api/addon-hud', { id, item: item || null }).catch(() => {}); },
    // the app's own server, for an add-on that has a part there (like Bambu Lab's printer connection)
    request: (path, body) => api(path, body),
    // YouTube's search: [{ id, title, channel, seconds }] (results kept a week)
    youtube: query => api('/api/youtube/search?q=' + encodeURIComponent(query)).then(r => r.results || []).catch(() => []),
    // YouTube's player (its IFrame API, window.YT), loaded once for the whole app
    youtubePlayer: () => loadYouTubePlayer(),
    // files in its own folder (an add-on in your Add-ons folder): their names, and an address to load one
    ownFiles: () => api('/api/addons/files?dir=' + encodeURIComponent(ADDONS.dirs?.[id] || id)).then(r => r.files || []).catch(() => []),
    fileUrl: name => `/api/addons/file?dir=${encodeURIComponent(ADDONS.dirs?.[id] || id)}&f=${encodeURIComponent(name)}`,
  };
  ctx._cleanup = () => {
    own.off.forEach(f => f()); own.timers.forEach(t => { clearInterval(t); clearTimeout(t); });
    own.els.forEach(e => e.remove()); own.styles.forEach(s => s.remove()); delete ADDONS.qa[id]; delete ADDONS.gm[id];
    if (own.hud) api('/api/addon-hud', { id, item: null }).catch(() => {});
    own.off = []; own.timers = []; own.els = []; own.styles = [];
  };
  return ctx;
}

// What an add-on script sees globally: UFE.addon registers it. The rest is kept so older add-ons still work.
const UFE = {
  version: 2,
  addon(def) { ADDONS.defs[def.id] = def; if (addonState()[def.id]?.installed) addonMount(def.id); },
  slot: name => document.querySelector(`[data-addon-slot="${name}"]`),
  settings: aid => addonState()[aid]?.settings || {},
  saveSettings: (aid, patch) => addonApi(aid).saveSettings(aid, patch),
  timezone: () => PROFILE.timezone,
  ask: (label, done, max = 60) => openSearch(null, text => done(text.trim()), { id: 'addon', label, max }),
  toast: (text, ms) => toast(text, ms),
};

function addonMount(id) {
  const def = ADDONS.defs[id];
  if (!def || ADDONS.loaded[id]) return;
  const ctx = ADDONS.ctx[id] = addonApi(id);
  try { ADDONS.loaded[id] = true; def.mount?.call(def, ctx); } catch (e) { console.error(e); }
}
function addonUnmount(id) {
  const def = ADDONS.defs[id];
  if (!ADDONS.loaded[id]) return;
  try { def?.unmount?.call(def, ADDONS.ctx[id]); } catch (e) { console.error(e); }
  ADDONS.ctx[id]?._cleanup();
  ADDONS.loaded[id] = false;
}
function addonRefresh(id) { if (ADDONS.loaded[id]) { addonUnmount(id); addonMount(id); } }
function addonLoad(entry) {
  if (entry.dir) ADDONS.dirs = { ...(ADDONS.dirs || {}), [entry.id]: entry.dir };  // its folder, for ownFiles/fileUrl
  if (entry.locked) return;  // a supporters' add-on without a good access key: off until a new key is added
  if (ADDONS.defs[entry.id]) return addonMount(entry.id);
  const s = document.createElement('script');
  s.src = entry.script;
  s.dataset.addonScript = entry.id;
  document.head.appendChild(s);  // the script registers itself with UFE.addon
}
// A changed add-on (its file is newer) is taken down and its script loaded again, so edits show at once
function addonReload(entry) {
  const on = ADDONS.loaded[entry.id];
  addonUnmount(entry.id);
  delete ADDONS.defs[entry.id];
  document.querySelectorAll(`script[data-addon-script="${entry.id}"]`).forEach(x => x.remove());
  if (on || addonState()[entry.id]?.installed) addonLoad(entry);
}
function addonSet(entry, installed) {
  const st = addonState();
  st[entry.id] = { ...(st[entry.id] || {}), installed };
  addonSave(st);
  if (installed) addonLoad(entry); else addonUnmount(entry.id);
  toast(installed ? T('{name} installed', { name: addonWord(entry, 'title') }) : T('{name} removed', { name: addonWord(entry, 'title') }), 2500);
  renderPanel();
}
// Quick Access rows from add-ons, each add-on's under its own title, turned into the app's own row shape
const addonTitle = id => ADDONS.qaOpts?.[id]?.title || (a => a ? addonWord(a, 'title') : id)(ADDONS.catalog.find(a => a.id === id));
function addonQaGroups() {
  return Object.entries(ADDONS.qa).map(([id, fn]) => {
    let rows = [];
    try { rows = (fn() || []).map(r => ({ ic: r.icon || 'settings', label: String(r.label || ''), sub: r.sub ? String(r.sub) : '', value: r.value != null ? String(r.value) : '', run: r.run ? () => { try { r.run(); } catch (e) { console.error(e); } } : null })); }
    catch (e) { console.error(e); }
    return { title: addonTitle(id), rows };
  });
}
function addonQaIcons() { return Object.fromEntries(Object.keys(ADDONS.qa).map(id => [addonTitle(id), ADDONS.qaOpts?.[id]?.icon || 'settings'])); }
// Settings › Add-ons
function addonRows() {
  const st = addonState();
  const folder = ADDONS.folder ? [{ kind: 'head', label: T('Your own') }, { kind: 'row', ic: icon('folder'), label: T('Add-ons folder'),
    sub: T('Put an add-on in its own folder here (addon.json and its script). It shows up at once, and edits reload by themselves'),
    act: () => api('/api/addons/open', {}).catch(e => toast(e.message)) }] : [];
  const store = ADDONS.folder ? [{ kind: 'head', label: T('Add-on store') }, { kind: 'row', key: 'addon-store', ic: icon('shopfront'), label: T('Browse the add-on store'),
    sub: T('Add-ons made by other people. Each one is read and approved before it is listed'), act: addonStoreOpen }] : [];
  if (!ADDONS.catalog.length) return [...store, { kind: 'note', label: T('No add-ons yet.') }, ...folder];
  return [...store, ...ADDONS.catalog.flatMap(a => {
    const on = !!st[a.id]?.installed;
    return [
      { kind: 'head', label: addonWord(a, 'title') },
      // installed: A opens or closes its settings (and Remove, at the end of them); not installed: A installs it
      { kind: 'row', key: 'addon-' + a.id, ic: `<span class="paddon-t">${icon('star')}<img class="paddon" src="${esc(a.icon)}" alt=""></span>`, label: addonWord(a, 'title'),
        sub: a.locked ? T('Turned off: it’s for Ko-fi supporters, and this PC has no access key now. Add a new one in Settings › About › Dev builds to turn it back on')
          : `${addonWord(a, 'description')} · ${T('by {name}', { name: a.author })}${a.supporters ? ' · ' + T('for supporters') : a.store ? ' · ' + T('from the add-on store') : a.own ? ' · ' + T('from your add-ons folder') : ''}`,
        value: a.locked ? T('Off') : on ? (ADDONS.open === a.id ? '▴' : '▾') : T('Install'),
        act: () => { if (!on) return addonSet(a, true); ADDONS.open = ADDONS.open === a.id ? '' : a.id; renderPanel(); } },
      ...(on && ADDONS.open === a.id ? [
        // each row its own key, so the highlight stays put as they redraw (a row named like the add-on would pull it back up)
        ...(!a.locked && ADDONS.defs[a.id]?.options ? ADDONS.defs[a.id].options(ADDONS.ctx[a.id] || UFE) : []).map((r, i) => ({ key: `addon-${a.id}-${i}`, ...r })),
        { kind: 'row', key: `addon-${a.id}-remove`, ic: icon('close'), label: T('Remove {name}', { name: addonWord(a, 'title') }), warn: true, sub: a.store ? T('Takes it off this PC; install it again from the store any time') : T('Takes it off; install it again any time'),
          act: () => {
            ADDONS.open = '';
            if (a.store) ADDONS.catalog = ADDONS.catalog.filter(x => x.id !== a.id);  // its files go with it, so it leaves this list at once (it's in the store to install again)
            P.focusKey = a.store ? 'addon-store' : 'addon-' + a.id;
            addonSet(a, false);
            if (a.store) api('/api/addons/store/remove', { id: a.id }).catch(e => toast(e.message, 4000)).finally(() => { ADDONS.store = null; addonScan(false); });
          } },
      ] : []),
    ];
  }), ...folder];
}
// ---------- The add-on store ----------
// Add-ons other people made, each one read and approved before it is listed. The helper reads the list (from the app's own
// GitHub project, nowhere else) and does the downloading and checking; the page only ever names an add-on by its id.
function addonStoreLoad(fresh) {
  const first = !ADDONS.store;  // nothing to show yet: only "Loading…" and Back are on the page
  api('/api/addons/store' + (fresh ? '?fresh=1' : '')).then(r => { ADDONS.store = r; }, e => { if (first) ADDONS.store = { error: e.message, addons: [] }; })
    .finally(() => {
      if (typeof P === 'undefined' || !P.open || P.view !== 'addon-store') return;
      const s = ADDONS.store;  // the highlight goes to the first thing in the list, not to Back, where it was waiting
      if (first) P.focusKey = s.addons?.[0] ? 'store-' + s.addons[0].id : s.error ? 'store-again' : 'store-guide';
      renderPanel();
    });
}
// (the list read last time shows at once, and is read again behind it)
function addonStoreOpen() { P.lastFocus = { ...P.lastFocus, 'addon-store': 0 }; setView('addon-store'); addonStoreLoad(); }
// An add-on's own rows in Settings › Add-ons: its settings and Remove
function addonStoreShow(a) { ADDONS.open = a.id; P.focusKey = 'addon-' + a.id; setView('addons'); }
async function addonStoreInstall(a) {
  if (ADDONS.busy) return;
  ADDONS.busy = a.id; renderPanel();
  try {
    await api('/api/addons/store/install', { id: a.id });
    await addonScan(false);  // it's in the add-ons folder now, like one of your own
    const entry = ADDONS.catalog.find(x => x.id === a.id);
    if (entry && !addonState()[a.id]?.installed) addonSet(entry, true);  // (and switched on)
    else toast(T('{name} updated', { name: a.title }), 2500);
    const row = ADDONS.store?.addons?.find(x => x.id === a.id);
    if (row) { row.installed = true; row.update = false; }  // (shown as installed at once; the list is read again behind it)
  } catch (e) { toast(e.message, 5000); }
  ADDONS.busy = ''; renderPanel(); addonStoreLoad();
}
function addonStoreRows() {
  const s = ADDONS.store, back = { kind: 'row', label: T('Back'), act: () => setView('addons') };
  if (!s) return [{ kind: 'note', label: T('Loading…') }, back];
  // a supporters' add-on: everyone sees it, with an access key it installs (Settings › About › Dev builds says how to get one)
  const needKey = a => a.supporters && !s.keyOk;
  const keyNote = a => a.installed ? T('For Ko-fi supporters and testers. Add a new access key in Settings › About › Dev builds to turn it back on')
    : T('For Ko-fi supporters and testers. Add your access key in Settings › About › Dev builds to install it');
  const rows = (s.addons || []).map(a => ({ kind: 'row', key: 'store-' + a.id, ic: `<span class="paddon-t">${icon('star')}${a.icon ? `<img class="paddon" src="${esc(a.icon)}" alt="">` : ''}</span>`, label: Tv(a.title),
    sub: [needKey(a) ? keyNote(a) : a.supporters && T('For supporters'), Tv(a.description), a.author && T('by {name}', { name: a.author }), a.version && T('Version {version}', { version: a.version }), a.taken && T('Your add-ons folder already has one with this name'),
      a.installed && !a.update && !needKey(a) && T('Select to open its settings')].filter(Boolean).join(' · '),
    value: ADDONS.busy === a.id ? T('Installing…') : a.taken ? '' : needKey(a) ? (a.installed ? T('Off') : T('Supporters')) : a.update ? T('Update') : a.installed ? '✓ ' + T('Installed') : T('Install'),
    act: () => a.taken ? toast(T('Your add-ons folder already has one with this name'), 4000) : needKey(a) ? toast(keyNote(a), 5000) : a.installed && !a.update ? addonStoreShow(a) : addonStoreInstall(a) }));
  return [
    { kind: 'note', label: T('Add-ons made by other people. Each one is read and approved before it is listed') },
    ...(s.error ? [{ kind: 'note', label: s.error }, { kind: 'row', key: 'store-again', ic: icon('reset'), label: T('Check again'), act: () => { ADDONS.store = null; renderPanel(); addonStoreLoad(true); } }] : []),
    ...(rows.length ? [{ kind: 'head', label: T('In the store') }, ...rows] : s.error ? [] : [{ kind: 'note', label: T('Nothing in the store yet.') }]),
    { kind: 'head', label: T('Made one yourself?') },
    { kind: 'row', key: 'store-guide', ic: icon('upload'), label: T('Offer an add-on for the store'), sub: T('Add-ons are offered on the project’s GitHub page, and listed here once they have been read and approved'), value: T('Open'),
      act: () => api('/api/addons/store/guide', {}).then(() => toast(T('Opened in your browser'), 3000), e => toast(e.message)) },
    back,
  ];
}
// every installed add-on starts with the page: the built-in catalogue, then your own from the data folder, which is
// looked at again every few seconds so a new or edited add-on works without restarting
let BUILTIN = [];
async function addonScan(first) {
  let own = [];
  try { own = (await api('/api/addons')).addons; ADDONS.folder = true; } catch {}
  const before = new Map(ADDONS.catalog.map(a => [a.id, a]));
  ADDONS.catalog = [...BUILTIN.filter(b => !own.some(o => o.id === b.id)), ...own];
  const st = addonState();
  for (const a of ADDONS.catalog) {
    const old = before.get(a.id);
    if (a.locked) { if (ADDONS.loaded[a.id]) addonUnmount(a.id); continue; }  // its key ran out: it stops
    if (first || !old) { if (st[a.id]?.installed) addonLoad(a); }
    else if (old.locked) { if (st[a.id]?.installed) addonLoad(a); }  // a new key: it runs again
    else if (a.stamp && old.stamp !== a.stamp) { addonReload(a); if (st[a.id]?.installed) toast(T('{name} reloaded', { name: addonWord(a, 'title') }), 1600); }
  }
  for (const [id] of before) if (!ADDONS.catalog.some(a => a.id === id)) addonUnmount(id);  // its folder was deleted
  if (!first && typeof P !== 'undefined' && P.open && ADDONS.catalog.length !== before.size) renderPanel();
}
// Weather, Bambu Lab and Theme music came with the app until 1.3.2 and are in the add-on store now. One that was switched on
// is fetched from the store by itself, once, with its settings kept; offline, it's tried again at the next start.
const ADDONS_MOVED = ['weather', 'bambu', 'themes'];
async function addonMoved() {
  let got = false;
  for (const id of ADDONS_MOVED) {
    const st = addonState();
    if (!ADDONS.folder || !st[id]?.installed || st[id].moved || ADDONS.catalog.some(a => a.id === id)) continue;
    try { await api('/api/addons/store/install', { id }); got = true; const now = addonState(); now[id] = { ...(now[id] || {}), moved: true }; addonSave(now); }
    catch (e) { console.error(e); }
  }
  if (got) await addonScan(false);
}
fetch('addons/catalog.json').then(r => r.json()).catch(() => []).then(list => { BUILTIN = list; return addonScan(true); })
  .then(addonMoved)
  .then(() => setInterval(() => { if (document.visibilityState !== 'hidden') addonScan(false); }, 3000));
// An add-on whose picture can't be loaded shows the tile's own mark instead of a broken image
document.addEventListener('error', e => { if (e.target?.classList?.contains('paddon')) e.target.classList.add('gone'); }, true);
