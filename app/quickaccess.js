// Quick Access: the side panel of quick settings, music and power. One panel for both pages: the app (index.html) and the
// in-game menu (overlay.html, a window of its own over the game, which adds a Game group on top). Its rows, drawing, input,
// styles (quickaccess.css) and calls to the helper are all here. Each page loads this file before its own script and gives:
//  - these small helpers, by name: $, T, Tv, N, esc, clamp, btn, onOff, api, toast, tick, timeIn, dateIn, PROFILE (its time zone)
//  - QA_HOST: what differs between the two pages. Each is left out where it doesn't apply.
//      helper         the helper is there (false for a page opened as a plain file)
//      quit()         Exit, among the power choices: closes the app
//      leave(action)  the in-game menu goes back to the game ('resume'), or does a game action that takes it away
//      stay(action)   a game action that keeps the menu open (save and load state)
//      games()        the app's running game, as a row on top
//      ui             the app's own sounds, for UI Volume: on(), level(), toggle(), set(level)
//      message(f)     Friends, folded under its row: messages a friend
//      page(id)       opens one of the app's pages: 'tester', 'pad' (controller settings) or 'settings'
//      ask(n, join)   the on-screen keyboard, for a Wi-Fi network's password
//      opened()       the page's own reads as the panel opens
const QA_HOST = {};
// The line icons, the app's and the in-game menu's
// where on the screen the performance overlay goes; none chosen: the bar along the top edge, the others top right
const HUD_PLACES = () => [['top-left', T('Top left')], ['top', T('Top')], ['top-right', T('Top right')], ['bottom-left', T('Bottom left')], ['bottom', T('Bottom')], ['bottom-right', T('Bottom right')]];
const hudPlace = pm => pm.place || (pm.mode === 'bar' ? 'top' : 'top-right');
// the profile icons to choose from (Settings › Profile), shared with Quick Access over a game, which shows the profile too
const AVATARS = [
  ['pad', '#38bdf8', '#1d4ed8'], ['star', '#fbbf24', '#ea580c'], ['bolt', '#a3e635', '#15803d'], ['heart', '#fb7185', '#be123c'],
  ['moon', '#a5b4fc', '#4338ca'], ['flame', '#fb923c', '#b91c1c'], ['crown', '#fde047', '#a16207'], ['ghost', '#e2e8f0', '#64748b'],
  ['planet', '#5eead4', '#0f766e'], ['rocket', '#f0abfc', '#7e22ce'], ['cat', '#fcd34d', '#c2410c'], ['leaf', '#86efac', '#166534'],
];
// a profile's picture, icon or first letter
function faceHTML(p) {
  if (p.avatar === 'picture' && p.picture) return `<img src="${esc(p.picture)}" alt="">`;
  const a = AVATARS.find(x => x[0] === p.avatar);
  if (a) return `<span class="av-ico" style="background:linear-gradient(135deg,${a[1]},${a[2]})">${icon(a[0])}</span>`;
  return esc((p.name || T('Player')).trim().charAt(0).toUpperCase());
}
const ICONS = {
  play: '<path d="M7 4.5v15l13-7.5z" fill="currentColor"/>',
  upload: '<path d="M12 15V4"/><path d="M7 8.5l5-5 5 5"/><path d="M5 20h14"/>',
  record: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3.5" fill="currentColor"/>',
  home: '<path d="M4 11l8-6.5 8 6.5"/><path d="M6 10v9h12v-9"/>',
  pause: '<path d="M9 5v14M15 5v14"/>',
  speaker: '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M16.5 8.5a5 5 0 0 1 0 7"/><path d="M19 6a8.5 8.5 0 0 1 0 12"/>',
  headset: '<path d="M4 15v-3a8 8 0 0 1 16 0v3"/><rect x="3" y="14" width="4" height="6" rx="1.5"/><rect x="17" y="14" width="4" height="6" rx="1.5"/>',
  wifi: '<path d="M2.5 9a14 14 0 0 1 19 0"/><path d="M5.5 12.5a9.5 9.5 0 0 1 13 0"/><path d="M8.7 16a5 5 0 0 1 6.6 0"/><circle cx="12" cy="19.3" r="1"/>',
  bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
  bellOff: '<path d="M6 16V11a6 6 0 0 1 9.5-4.9"/><path d="M18 11v5l1.5 2H8"/><path d="M10 20a2 2 0 0 0 4 0"/><path d="M4 4l16 16"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  back: '<path d="M15 5l-7 7 7 7"/>',
  exit: '<path d="M14 4h5v16h-5"/><path d="M4 12h10"/><path d="M10 8l4 4-4 4"/>',
  power: '<path d="M12 3v9"/><path d="M6.3 6.8a8 8 0 1 0 11.4 0"/>',
  printer: '<path d="M7 9V4h10v5"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M7 14h10v6H7z"/>',
  download: '<path d="M12 4v11"/><path d="M7 10.5l5 5 5-5"/><path d="M5 20h14"/>',
  more: '<circle cx="5.5" cy="12" r="1.3" fill="currentColor"/><circle cx="12" cy="12" r="1.3" fill="currentColor"/><circle cx="18.5" cy="12" r="1.3" fill="currentColor"/>',
  friends: '<circle cx="9" cy="8.5" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M15.5 5.3a3.5 3.5 0 0 1 0 6.4"/><path d="M18 14.6a6.5 6.5 0 0 1 3.5 5.4"/>',
  volume: '<path d="M4 9.5v5h4l5 4v-13l-5 4z"/><path d="M16.5 9a4 4 0 0 1 0 6"/><path d="M19 6.5a8 8 0 0 1 0 11"/>',
  mute: '<path d="M4 9.5v5h4l5 4v-13l-5 4z"/><path d="M17 9.5l5 5"/><path d="M22 9.5l-5 5"/>',
  music: '<path d="M9 18V6l11-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="17.5" cy="16" r="2.5"/>',
  news: '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 7h8M8 11h8M8 15h5"/>',
  library: '<path d="M4 4v16M8 4v16"/><rect x="11" y="4" width="4" height="16" rx="1"/><path d="M17.5 5.5l3 14"/>',
  pad: '<rect x="2" y="7" width="20" height="11" rx="5.5"/><path d="M7 10.5v4M5 12.5h4"/><circle cx="15.5" cy="11.5" r=".9" fill="currentColor"/><circle cx="18" cy="13.8" r=".9" fill="currentColor"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21"/>',
  keyboard: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M6 14h.01M18 14h.01M9.5 14h5"/>',
  shopfront: '<path d="M4.5 3h15L21.5 8.5H2.5zM2.5 8.5a3.17 3 0 0 0 6.33 0 3.17 3 0 0 0 6.34 0 3.17 3 0 0 0 6.33 0M4.5 11.5V21h15v-9.5M9.5 21v-5.5h5V21"/>',
  webglobe: '<circle cx="12" cy="12" r="10"/><ellipse cx="12" cy="12" rx="4.6" ry="10"/><path d="M12 2v20M2 12h20M4.7 5.2C9 8 15 8 19.3 5.2M4.7 18.8C9 16 15 16 19.3 18.8"/>',
  compass: '<circle cx="12" cy="12" r="9"/><path d="M15.8 8.2l-2.3 5.3-5.3 2.3 2.3-5.3z"/>',
  bag: '<path d="M5 8h14l-1 12H6z"/><path d="M9 8V6.5a3 3 0 0 1 6 0V8"/>',
  album: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="9.5" r="1.6"/><path d="M3 17l5-4.5 4 3.5 3-2.5 6 5"/>',
  monitor: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M9 20h6M12 16v4"/>',
  speakerbox: '<rect x="6" y="3" width="12" height="18" rx="2"/><circle cx="12" cy="14" r="3"/><circle cx="12" cy="7.5" r=".8" fill="currentColor"/>',
  bluetooth: '<path d="M7 7l10 10-5 5V2l5 5L7 17"/>',
  target: '<circle cx="12" cy="12" r="7"/><circle cx="12" cy="12" r="2"/><path d="M12 2v4M12 18v4M2 12h4M18 12h4"/>',
  mouse: '<rect x="7" y="3" width="10" height="18" rx="5"/><path d="M12 7v4"/>',
  controllers: '<path d="M6.5 8h11a4.5 4.5 0 0 1 4.3 5.8l-1 3.4a2.2 2.2 0 0 1-3.8.8L15 16H9l-2 2a2.2 2.2 0 0 1-3.8-.8l-1-3.4A4.5 4.5 0 0 1 6.5 8z"/><path d="M8 11v3M6.5 12.5h3"/><circle cx="16" cy="12" r=".8" fill="currentColor"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.5"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  globe: '<circle cx="12" cy="12" r="9.5"/><ellipse cx="12" cy="12" rx="4.4" ry="9.5"/><path d="M12 2.5v19M2.5 12h19M4.3 6.6C8.5 8.4 15.5 8.4 19.7 6.6M4.3 17.4C8.5 15.6 15.5 15.6 19.7 17.4"/>',  // gridded: meridians and three latitudes
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  star: '<path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
  bolt: '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
  next: '<path d="M9.5 5.5L16 12l-6.5 6.5"/>',
  battery: '<rect x="2" y="7" width="17" height="10" rx="2.5"/><path d="M21.5 10.5v3"/>',  // (its level is a bar drawn inside, by the status icons)
  wifi1: '<path d="M8.7 16a5 5 0 0 1 6.6 0"/><circle cx="12" cy="19.3" r="1"/>',
  wifi2: '<path d="M5.5 12.5a9.5 9.5 0 0 1 13 0"/><path d="M8.7 16a5 5 0 0 1 6.6 0"/><circle cx="12" cy="19.3" r="1"/>',
  wifiOff: '<path d="M2.5 9a14 14 0 0 1 4.6-3"/><path d="M12 5.5a14 14 0 0 1 9.5 3.5"/><path d="M5.5 12.5a9.5 9.5 0 0 1 3.2-2"/><path d="M15 11a9.5 9.5 0 0 1 3.5 1.5"/><path d="M8.7 16a5 5 0 0 1 6.6 0"/><circle cx="12" cy="19.3" r="1"/><path d="M4 4l16 16"/>',
  padLow: '<rect x="2" y="8" width="20" height="11" rx="5.5"/><path d="M7 11.5v4M5 13.5h4"/><circle cx="15.5" cy="12.5" r=".9" fill="currentColor"/><circle cx="18" cy="14.8" r=".9" fill="currentColor"/><circle cx="19.5" cy="4.5" r="1.7" fill="currentColor" stroke="none"/>',
  heart: '<path d="M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z"/>',
  moon: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
  flame: '<path d="M12 22a7 7 0 0 0 7-7c0-4-3-6-4-9-1 2-2 3-3 3 0-2-1-4-3-6 0 4-4 6-4 12a7 7 0 0 0 7 7z"/>',
  crown: '<path d="M3 8l4 4 5-7 5 7 4-4-2 11H5z"/>',
  ghost: '<path d="M5 21V10a7 7 0 0 1 14 0v11l-3-2-2 2-2-2-2 2-2-2z"/><circle cx="9.5" cy="10" r=".9" fill="currentColor"/><circle cx="14.5" cy="10" r=".9" fill="currentColor"/>',
  planet: '<circle cx="12" cy="12" r="5"/><path d="M3.5 16c2.5 2 15.5-4.5 17-9"/>',
  rocket: '<path d="M12 2c4 3 5 8 4 13H8C7 10 8 5 12 2z"/><path d="M8 15l-3 4h4M16 15l3 4h-4"/><circle cx="12" cy="9" r="1.5"/>',
  cat: '<path d="M5 4l3 4h8l3-4v10a7 7 0 0 1-14 0z"/><circle cx="9.5" cy="12" r=".9" fill="currentColor"/><circle cx="14.5" cy="12" r=".9" fill="currentColor"/>',
  leaf: '<path d="M5 19C5 9 12 4 20 4c0 8-5 15-15 15z"/><path d="M5 19l8-8"/>',
  sliders: '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
  image: '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="10" r="1.5"/><path d="M3 16l5-4 4 3 3-2 6 5"/>',
  wide: '<rect x="2" y="7" width="20" height="10" rx="2"/><path d="M2 14l5-3 4 2.5 4-3 7 4"/>',
  reset: '<path d="M4 4v6h6"/><path d="M5 15a8 8 0 1 0 2-9l-3 4"/>',
  eyeoff: '<path d="M3 3l18 18"/><path d="M10.6 6.1A9.8 9.8 0 0 1 12 6c5 0 9 6 9 6a17 17 0 0 1-3 3.6M6.6 7.6C4.2 9.2 3 12 3 12s4 6 9 6a9 9 0 0 0 4.4-1.2"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
  eye: '<path d="M3 12s4-6 9-6 9 6 9 6-4 6-9 6-9-6-9-6z"/><circle cx="12" cy="12" r="3"/>',
  close: '<path d="M6 6l12 12M18 6L6 18"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7"/>',
  tabPrev: '<path d="M12 6l-6 6 6 6"/><path d="M18 6l-6 6 6 6"/>',
  tabNext: '<path d="M6 6l6 6-6 6"/><path d="M12 6l6 6-6 6"/>',
  pageUp: '<path d="M5 4.5h14"/><path d="M12 20V9"/><path d="M7 13l5-5 5 5"/>',
  pageDown: '<path d="M5 19.5h14"/><path d="M12 4v11"/><path d="M7 11l5 5 5-5"/>',
  swap: '<path d="M4 8.5h14"/><path d="M15 5l3.5 3.5L15 12"/><path d="M20 15.5H6"/><path d="M9 12l-3.5 3.5L9 19"/>',
  key: '<circle cx="8" cy="14" r="4"/><path d="M11 11l8-8"/><path d="M16 6l2.5 2.5"/><path d="M13.5 8.5l2 2"/>',
  grid: '<rect x="4" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5"/>',
  discord: '<path transform="translate(2.4 2.4) scale(.8)" fill="currentColor" stroke="none" d="M20.317 4.3698a19.7913 19.7913 0 00-4.8851-1.5152.0741.0741 0 00-.0785.0371c-.211.3753-.4447.8648-.6083 1.2495-1.8447-.2762-3.68-.2762-5.4868 0-.1636-.3933-.4058-.8742-.6177-1.2495a.077.077 0 00-.0785-.037 19.7363 19.7363 0 00-4.8852 1.515.0699.0699 0 00-.0321.0277C.5334 9.0458-.319 13.5799.0992 18.0578a.0824.0824 0 00.0312.0561c2.0528 1.5076 4.0413 2.4228 5.9929 3.0294a.0777.0777 0 00.0842-.0276c.4616-.6304.8731-1.2952 1.226-1.9942a.076.076 0 00-.0416-.1057c-.6528-.2476-1.2743-.5495-1.8722-.8923a.077.077 0 01-.0076-.1277c.1258-.0943.2517-.1923.3718-.2914a.0743.0743 0 01.0776-.0105c3.9278 1.7933 8.18 1.7933 12.0614 0a.0739.0739 0 01.0785.0095c.1202.099.246.1981.3728.2924a.077.077 0 01-.0066.1276 12.2986 12.2986 0 01-1.873.8914.0766.0766 0 00-.0407.1067c.3604.698.7719 1.3628 1.225 1.9932a.076.076 0 00.0842.0286c1.961-.6067 3.9495-1.5219 6.0023-3.0294a.077.077 0 00.0313-.0552c.5004-5.177-.8382-9.6739-3.5485-13.6604a.061.061 0 00-.0312-.0286zM8.02 15.3312c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9555-2.4189 2.157-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.9555 2.4189-2.1569 2.4189zm7.9748 0c-1.1825 0-2.1569-1.0857-2.1569-2.419 0-1.3332.9554-2.4189 2.1569-2.4189 1.2108 0 2.1757 1.0952 2.1568 2.419 0 1.3332-.946 2.4189-2.1568 2.4189Z"/>',  // its own logo, filled
  lock: '<rect x="5" y="11" width="14" height="9.5" rx="2.2"/><path d="M8.2 11V8a3.8 3.8 0 0 1 7.6 0v3"/>',
  backspace: '<path d="M9 5.5h10.5a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H9L3 12z"/><path d="M11.5 9.5l5 5m0-5l-5 5"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
};
const icon = n => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">${ICONS[n]}</svg>`;

// ---------- a country's globe (beside each language in Settings): turned to the country, which is lit up; the rest of the land fainter, the sea fainter still ----------
// Drawn here from one flat map (assets/globes/world.png: each country is its own grey, numbered in world.json; made by
// tools/lang_globes.py). The picture is only how much shows, so the globe takes the colour of the text round it, as an
// icon does. Until the map is here, and for a country it doesn't know, it's the plain globe icon.
const GLOBES = { map: null, places: null, done: {}, wait: null, ready: [] };
function globesLoad() {
  if (GLOBES.wait) return;
  GLOBES.wait = Promise.all([fetch('assets/globes/world.json').then(r => r.json()),
    fetch('assets/globes/world.png').then(r => r.blob()).then(b => createImageBitmap(b, { colorSpaceConversion: 'none', premultiplyAlpha: 'none' }))])
    .then(([places, bmp]) => {
      const c = document.createElement('canvas'); c.width = bmp.width; c.height = bmp.height;
      const g = c.getContext('2d', { willReadFrequently: true }); g.drawImage(bmp, 0, 0);
      GLOBES.map = { w: c.width, h: c.height, px: g.getImageData(0, 0, c.width, c.height).data }; GLOBES.places = places;
      GLOBES.ready.splice(0).forEach(f => { try { f(); } catch {} });
    }).catch(() => {});
}
function globePicture(code) {
  if (GLOBES.done[code]) return GLOBES.done[code];
  const place = GLOBES.places[code], { w, h, px } = GLOBES.map, n = 128, r = n / 2 - 2, rad = Math.PI / 180;
  const [id, lon0, lat0] = place, p0 = lat0 * rad, sin0 = Math.sin(p0), cos0 = Math.cos(p0);
  const c = document.createElement('canvas'); c.width = c.height = n;
  const g = c.getContext('2d'), img = g.createImageData(n, n), d = img.data;
  let mine = 0, sx = 0, sy = 0;
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const u = (x - n / 2 + .5) / r, v = -(y - n / 2 + .5) / r, rho = Math.hypot(u, v), o = (y * n + x) * 4;
    d[o] = d[o + 1] = d[o + 2] = 255;
    if (rho > 1 + 1 / r) continue;
    if (rho > 1 - 1.6 / r) { d[o + 3] = 150; continue; }  // the rim
    const cc = Math.asin(rho), sc = Math.sin(cc), ccos = Math.cos(cc);
    const lat = Math.asin(ccos * sin0 + (rho ? v * sc * cos0 / rho : 0)), lon = lon0 * rad + Math.atan2(u * sc, rho * ccos * cos0 - v * sc * sin0);
    const mx = Math.min(w - 1, Math.floor(((((lon / rad + 180) % 360) + 360) % 360) / 360 * w)), my = Math.min(h - 1, Math.max(0, Math.floor((90 - lat / rad) / 180 * h)));
    const k = px[(my * w + mx) * 4];
    if (k === id) { d[o + 3] = 255; mine++; sx += x; sy += y; }
    else d[o + 3] = k ? 125 * (1 - .3 * rho ** 6) : 34;
  }
  g.putImageData(img, 0, 0);
  if (mine && mine < 110) {  // a small country gets a ring round it, so it can be found at the size of an icon
    g.strokeStyle = '#fff'; g.lineWidth = 2.6; g.beginPath(); g.arc(sx / mine, sy / mine, 11, 0, 2 * Math.PI); g.stroke();
  }
  return (GLOBES.done[code] = c.toDataURL());
}
// The globe as an icon (an svg, so it's sized as the others are). again: run when the map arrives, to draw it then.
function countryGlobe(code, again) {
  code = String(code || '').toUpperCase();
  if (!GLOBES.map) { globesLoad(); if (again && !GLOBES.ready.includes(again)) GLOBES.ready.push(again); return icon('globe'); }
  if (!GLOBES.places[code]) return icon('globe');
  return `<svg class="cglobe" viewBox="0 0 24 24"><defs><mask id="cg-${code}" style="mask-type:alpha"><image href="${globePicture(code)}" width="24" height="24"/></mask></defs>`
    + `<rect width="24" height="24" fill="currentColor" mask="url(#cg-${code})"/></svg>`;
}

// ---------- Quick Access: the Steam button (double-press or hold) or View, on the frontend; View + Start over a game ----------
// Quick Access's last row: left and right pick one, A does it. Restart and Shut down ask for a second A.
// (Made when first asked for: this file loads before the page's T() is there.)
let POWER = null;
// On a Mac (the app's IS_MAC; the in-game menu is Windows only) Bluetooth, the sound output and mixer, the screen,
// Do not disturb, the overlay and the batteries Windows reads aren't shown. Wi-Fi network names need Location access there (asked once)
const qaMac = () => typeof IS_MAC !== 'undefined' && !!IS_MAC;
const QA_WIN_ONLY = ['outputs', 'bt', 'btOff', 'btPads', 'hdr', 'perf', 'display', 'brightness', 'mixer', 'batteries', 'pods', 'pads', 'padmouse', 'steamBattery', 'dnd', 'powermode', 'proc'];
function qaMacOnly() { if (qaMac() && SP.qa && QA_WIN_ONLY.some(k => k in SP.qa)) { SP.qa = { ...SP.qa }; QA_WIN_ONLY.forEach(k => delete SP.qa[k]); } }
const powerChoices = () => (POWER ||= [{ id: 'sleep', ic: 'moon', label: T('Sleep'), done: T('Going to sleep') }, { id: 'restart', ic: 'reset', label: T('Restart'), confirm: true },
  { id: 'shutdown', ic: 'power', label: T('Shut down'), confirm: true }, { id: 'exit', ic: 'exit', label: T('Exit') }]).filter(p => p.id === 'exit' ? QA_HOST.quit : QA_HOST.helper);
function powerPick(p) {
  if (p.id === 'exit') return QA_HOST.quit();
  if (p.confirm && SP.confirm !== p.id) {
    SP.confirm = p.id; renderSys();
    clearTimeout(SP.confirmT); SP.confirmT = setTimeout(() => { SP.confirm = null; if (SP.open) renderSys(); }, 4000);
    return;
  }
  closeSys(); powerAction(p.id, p.done || T('{action} in a few seconds', { action: p.label }));
}
async function powerAction(action, message) {
  try { await api('/api/system', { action }); toast(message, 4000); } catch (e) { toast(e.message); }
}
// game: the game the in-game menu is over ({ title, cover, stats, savestate, pause, recording }), null in the app
const SP = { open: false, i: 0, rows: [], volume: null, muted: false, song: null, active: 0, p: 0, m: 1, confirm: null, battery: null, friends: '', game: null };
// The music controls (previous, play/pause, next), as in the in-game menu: Windows' media keys, so any player answers them.
// The player's album art stands in for the note when it has some.
const ICON_MUSIC = icon('music');
const MEDIA_ICONS = [
  '<svg viewBox="0 0 24 24"><path d="M6 5h2v14H6zM20 5v14L9 12z"/></svg>',
  ['<svg viewBox="0 0 24 24"><path d="M7 4v16l13-8z"/></svg>', '<svg viewBox="0 0 24 24"><path d="M6 4h4v16H6zM14 4h4v16h-4z"/></svg>'],
  '<svg viewBox="0 0 24 24"><path d="M16 5h2v14h-2zM4 5v14l11-7z"/></svg>',
  // the + likes a song playing in Spotify; a tick once it's liked
  ['<svg viewBox="0 0 24 24"><path d="M11 5h2v6h6v2h-6v6h-2v-6H5v-2h6z"/></svg>', '<svg viewBox="0 0 24 24"><path d="M9.5 16.2 5.3 12l-1.4 1.4 5.6 5.6L20.1 8.4 18.7 7z"/></svg>']];
// the + by a song playing in Spotify: likes it there (Settings › Accounts › Connect Spotify), or takes the like off
async function songLike() {
  let r; try { r = await api('/api/spotify/like', {}); } catch (e) { return toast(e.message, 3500); }
  SP.song.liked = r.liked; tick(760, .05); renderSys();
  toast(r.liked ? T('Added to Liked Songs in Spotify') : T('Removed from Liked Songs in Spotify'), 2500);
}
// the track line under the song: how far in, and the time left, moving on by itself between the player's updates
function songPos() {
  const g = SP.song; if (!g?.dur) return null;
  g.t0 ||= Date.now();
  return Math.min(g.dur, g.pos + (g.playing === false ? 0 : (Date.now() - g.t0) / 1000));
}
const clockText = sec => { sec = Math.max(0, Math.round(sec)); const h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, x = String(sec % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${x}` : `${m}:${x}`; };
function songTime() {
  const p = songPos(); if (p == null) return '';
  return `<div class="sp-track"><div class="hub-bar"><i style="width:${(p / SP.song.dur * 100).toFixed(2)}%"></i></div><span>-${clockText(SP.song.dur - p)}</span></div>`;
}
setInterval(() => {
  if (!SP.open || !SP.song?.dur || SP.song.playing === false) return;
  const p = songPos(), el = document.querySelector('#syspanel .sp-music .sp-track');
  if (el) { el.querySelector('i').style.width = `${(p / SP.song.dur * 100).toFixed(2)}%`; el.querySelector('span').textContent = `-${clockText(SP.song.dur - p)}`; }
  if (p >= SP.song.dur && !SP.song.ended) {  // the song has ended: what's playing now
    SP.song.ended = true;
    setTimeout(() => api('/api/nowplaying').then(s => { if (SP.open) { SP.song = s?.title ? s : null; renderSys(); } }).catch(() => {}), 1500);
  }
}, 1000);
// the bottom bar's stops: the profile first (where the app can change profile), then the power buttons
const barMe = () => QA_HOST.profiles ? 1 : 0;
const barSize = () => barMe() + powerChoices().length;
async function sysMedia() {
  if (SP.m === 3) return SP.song?.spotify && songLike();
  const action = ['media-prev', 'media-play', 'media-next'][SP.m];
  try { await api('/api/overlay', { action }); } catch (e) { return toast(e.message); }
  if (action === 'media-play' && SP.song) { const p = songPos(); if (p != null) { SP.song.pos = p; SP.song.t0 = Date.now(); } SP.song.playing = !SP.song.playing; renderSys(); }  // shown at once; Windows' word follows
  clearTimeout(sysMedia.t);
  sysMedia.t = setTimeout(() => api('/api/nowplaying').then(s => { if (SP.open) { SP.song = s?.title ? s : null; renderSys(); } }).catch(() => {}), 900);
}
function sysRows() {
  qaMacOnly();
  // Friends opens inside Quick Access, like a console's friends list: A messages one, B goes back
  const back = { ic: 'back', label: T('Back'), run: () => sysView('') };
  if (SP.view === 'output') return [{ head: T('Sound output') }, ...(SP.qa?.outputs || []).map(o => ({ ic: /head|ear|airpod|buds|bose|qc/i.test(o.name) ? 'headset' : 'speaker',
    label: shortDev(o.name), value: o.on ? '✓' : '', run: () => o.on ? sysView('') : qaDo({ action: 'output', id: o.id }).then(() => toast(T('Sound plays on {device}', { device: shortDev(o.name) }), 2500)) })), back];
  if (SP.view === 'bt') return [{ head: T('Bluetooth audio · paired devices') },
    { ic: 'bluetooth', label: T('Bluetooth is on'), value: T('On'), sub: SP.confirm === 'btoff' ? T('Press {button} again. Bluetooth controllers stop working', { button: btn('a') }) : T('{button} turns it off', { button: btn('a') }),
      run: () => SP.confirm === 'btoff' ? btRadio(false) : (SP.confirm = 'btoff', renderSys()) }, ...(SP.qa?.bt || []).map(d => ({ ic: d.kind === 'speaker' ? 'speaker' : 'headset', label: devName(d.name), value: d.connected ? T('Connected') : '',
    sub: SP.confirm === 'forget' + d.addr ? T('Press {button} again to forget it', { button: btn('y') }) : d.connected ? T('Paired and connected · {a} disconnects · {y} forgets', { a: btn('a'), y: btn('y') }) : T('Paired · {a} connects · {y} forgets', { a: btn('a'), y: btn('y') }),
    run: () => btToggle(d), opt: () => SP.confirm === 'forget' + d.addr ? qaDo({ action: 'btforget', addr: d.addr }).then(() => toast(T('Forgot {name}: search to pair it again', { name: d.name }), 3500)) : (SP.confirm = 'forget' + d.addr, renderSys()) })),
    ...(SP.btFound === undefined ? [] : SP.btFound === null ? [{ ic: 'search', label: T('Searching for devices…'), sub: T('Put it in pairing mode now') }]
      : SP.btFound.length ? SP.btFound.map(d => ({ ic: d.kind === 'speaker' ? 'speaker' : 'headset', over: T('New'), label: devName(d.name), sub: T('A pairs and connects it'), run: () => btPair(d) }))
      : [{ ic: 'headset', label: T('Nothing new found'), sub: T('Check it’s in pairing mode, then search again') }]),
    ...(SP.btFound === null ? [] : [{ ic: 'search', label: SP.btFound ? T('Search again') : T('Search for new devices'), sub: T('Pairs headphones and speakers right here'), run: btScan }]), back];  // one row while it searches
  // Bluetooth controllers: the paired ones (Y twice forgets one), and a search that pairs new ones in pairing mode
  if (SP.view === 'btpad') return [{ head: T('Bluetooth controllers') },
    ...(SP.btPads == null ? [{ ic: 'pad', label: T('Loading…') }] : SP.btPads.map(d => ({ ic: 'pad', label: devName(d.name), value: d.connected ? T('Connected') : '',
      sub: SP.confirm === 'padforget' + d.id ? T('Press {button} again to forget it', { button: btn('y') }) : d.connected ? T('Connected · {y} forgets', { y: btn('y') }) : T('Paired · turn it on to connect · {y} forgets', { y: btn('y') }),
      run: () => {}, opt: () => SP.confirm === 'padforget' + d.id ? padForget(d) : (SP.confirm = 'padforget' + d.id, renderSys()) }))),
    ...(SP.padFound === undefined ? [] : SP.padFound === null ? [{ ic: 'search', label: T('Searching for devices…'), sub: T('Put it in pairing mode now') }]
      : SP.padFound.length ? SP.padFound.map(d => ({ ic: 'pad', over: T('New'), label: devName(d.name), sub: T('A pairs and connects it'), run: () => padPair(d) }))
      : [{ ic: 'pad', label: T('Nothing new found'), sub: T('Check it’s in pairing mode, then search again') }]),
    ...(SP.padFound === null ? [] : [{ ic: 'search', label: SP.padFound ? T('Search again') : T('Search for new devices'), sub: T('Pairs controllers right here'), run: padScan }]), back];
  if (SP.view === 'wifi') return [{ head: 'Wi-Fi' },
    { ic: 'wifi', label: SP.qa?.wifi?.off ? T('Wi-Fi is off') : T('Wi-Fi is on'), value: SP.qa?.wifi?.off ? T('Off') : T('On'), sub: SP.qa?.wifi?.off ? T('{button} turns it on', { button: btn('a') }) : T('{button} turns it off', { button: btn('a') }),
      run: () => { SP.networks = SP.qa?.wifi?.off ? null : []; renderSys(); qaDo({ action: 'wifiradio', on: !!SP.qa?.wifi?.off }); } },
    // a Mac: network names only with Location access, asked here (or its page in System Settings, once refused)
    ...(!SP.qa?.wifi?.off && qaMac() && SP.qa?.wifi?.location && SP.qa.wifi.location !== 'ok' ? [{ ic: 'wifi', label: T('Show Wi-Fi network names'),
      sub: SP.qa.wifi.location === 'ask' ? T('{button}: your Mac asks to allow Location', { button: btn('a') }) : T('{button} opens Location in System Settings', { button: btn('a') }),
      run: () => { qaDo({ action: 'wifilocation' }); setTimeout(() => { SP.networks = null; renderSys(); qaDo({ action: 'wifiscan' }); }, 8000); } }] : []),  // (looked again once it's answered)
    ...(SP.qa?.wifi?.off ? [] : SP.networks == null ? [{ ic: 'wifi', label: T('Looking for networks…') }]
      : SP.networks.length ? SP.networks.map(n => ({ ic: 'wifi', label: n.ssid, value: n.on ? '✓' : `${n.signal}%`,
          sub: n.on ? T('Connected') : n.saved ? T('Saved · A joins') : n.secure ? (QA_HOST.ask ? T('A joins: you type its password') : T('Open Ultra Front End to type its password')) : T('Open network · A joins'), run: () => n.on ? sysView('') : wifiJoin(n) }))
        .concat([{ ic: 'reset', label: T('Look again'), run: () => { SP.networks = null; renderSys(); qaDo({ action: 'wifiscan' }); } }])
      : [{ ic: 'wifi', label: T('No networks in range'), sub: T('A looks again'), run: () => { SP.networks = null; renderSys(); qaDo({ action: 'wifiscan' }); } }]), back];
  if (SP.view === 'friends') return [{ head: T('Friends · {n} online', { n: (SP.friendItems || []).filter(f => f.online).length }) },
    ...(SP.friendItems == null ? [{ ic: 'friends', label: T('Loading friends…') }] : !SP.friendItems.length ? [SP.friendsError && /\. /.test(SP.friendsError)  // ("Steam signed you out. Sign in again in …": the first sentence, then the rest under it)
      ? { ic: 'friends', label: SP.friendsError.split('. ')[0], sub: SP.friendsError.split('. ').slice(1).join('. ') }
      : { ic: 'friends', label: SP.friendsError || T('No friends to show yet'), sub: T('Connect Steam or Epic in Settings › Accounts') }]
      : SP.friendItems.map(f => ({ face: f.avatar, ic: 'user', label: f.name, sub: f.status, dim: !f.online, run: () => QA_HOST.message(f) }))),
    { ic: 'back', label: T('Back'), run: () => sysView('') }];
  const fold = v => { if (SP.fold !== v) return []; SP.view = v; const r = sysRows(); SP.view = ''; return r.slice(1, -1).map(x => ({ ...x, fold: true })); };
  const chev = v => SP.fold === v ? '▴' : '▾';
  // grouped like a console's quick menu: a heading over each set, skipped when moving
  // each kind of setting folds under one row (A opens or closes it); all start closed
  SP.cats = SP.cats || {};
  const CAT_IC = { ...(window.addonQaIcons?.() || {}), Game: 'pad', Sound: 'music', Batteries: 'battery', Controller: 'pad', Network: 'webglobe', Display: 'monitor', 'Network and display': 'webglobe', More: 'settings', Power: 'power' };
  const group = (head, rows, more) => !rows.length ? [] : head === 'Games' ? rows : [
    { id: 'cat-' + head, ic: CAT_IC[head] || 'settings', label: Tv(head), value: SP.cats[head] ? '▴' : '▾', ...more,
      run: () => { SP.cats[head] = !SP.cats[head]; SP.catFresh = SP.cats[head] ? head : ''; tick(700, .04); renderSys(); SP.catFresh = ''; } },
    ...(SP.cats[head] ? rows.map(r => ({ ...r, cat: head })) : [])];  // in line with Volume, which isn't indented
  return [
    // over a game (the in-game menu): the game's own choices, its cover and its name on the group's row
    ...group(N('Game'), gameRows(), SP.game && { cover: SP.game.cover, sub: [SP.game.title, SP.game.stats].filter(Boolean).join(' · ') }),
    ...group(N('Games'), QA_HOST.games?.() || []),  // the app's running game
    ...group(N('Sound'), [
    ...(SP.volume === null ? [] : [{ id: 'volume', run: () => { SP.mixOpen = !SP.mixOpen; SP.mixFresh = SP.mixOpen; tick(700, .04); renderSys(); SP.mixFresh = false; } }]),  // A opens the game, music and app volumes under it
    // each kind of sound on its own, like a console's mixer: only the ones playing right now
    ...(!SP.mixOpen ? [] : [
      ...[['media', T('Music Volume')], ['game', T('Game Volume')]].filter(([k]) => SP.qa?.mixer?.[k] != null).map(([k, label]) => ({ id: 'mix-' + k, mix: k, label, run: () => {} })),
      // the app's own sounds: their level, and A turns them off and on
      ...(QA_HOST.ui ? [{ id: 'mix-ui', mix: 'ui', label: T('UI Volume'), run: () => { QA_HOST.ui.toggle(); if (QA_HOST.ui.on()) tick(760, .08); renderSys(); } }] : [])]),
    // where the sound plays: A opens the list of speakers, headsets and TVs (left and right still step through them)
    ...(SP.qa?.outputs?.length ? [{ ic: /head|ear|airpod|buds|bose|qc/i.test(SP.qa.outputs.find(o => o.on)?.name || '') ? 'headset' : 'speakerbox', label: T('Sound output'),
      id: 'fold-output', sub: shortDev(SP.qa.outputs.find(o => o.on)?.name || T('Choose one')), value: chev('output'), run: () => sysView('output') }, ...fold('output')] : []),
    // paired Bluetooth headphones and speakers: A opens them, and A on one connects or disconnects it
    // Windows' Bluetooth switched off: the row stays, and A turns it on
    ...(SP.qa?.btOff ? [{ ic: 'bluetooth', id: 'fold-bt', label: T('Bluetooth audio'), value: T('Off'), sub: T('{button} turns it on', { button: btn('a') }), run: () => btRadio(true) }] : []),
    ...(SP.qa?.bt ? [{ ic: 'bluetooth', label: T('Bluetooth audio'), sub: devName(SP.qa.bt.find(d => d.connected)?.name) || (SP.qa.bt.length ? T('{n} paired', { n: SP.qa.bt.length }) : T('Nothing paired yet')), id: 'fold-bt', value: chev('bt'), run: () => sysView('bt') }, ...fold('bt')] : []),
    ]),
    ...group(N('Batteries'), [  // (its icon: the computer's own battery, when it has one)
    // each controller's battery; a wireless Xbox-style one can be turned off from here
    ...(SP.qa?.pads || []).map((p, n) => ({ ic: 'pad', label: SP.qa.handheld ? (SP.qa.detach ? T('{device} controllers', { device: SP.qa.handheld }) : T('{device} controls', { device: SP.qa.handheld })) : (SP.qa.pads.length > 1 ? T('Controller {n}', { n: n + 1 }) : T('Controller')), value: p.battery ? { empty: T('Empty'), low: T('Low'), medium: T('Medium'), full: T('Full'), wired: T('Wired') }[p.battery] || p.battery[0].toUpperCase() + p.battery.slice(1) : '',
      sub: p.wireless ? (SP.confirm === 'pad' + p.slot ? T('Press {button} again to turn it off', { button: btn('a') }) : T('{button} turns it off', { button: btn('a') })) : p.battery === 'wired' ? T('Plugged in') : '',
      run: p.wireless ? () => SP.confirm === 'pad' + p.slot ? qaDo({ action: 'padoff', slot: p.slot }).then(() => toast(T('Controller turned off'))) : (SP.confirm = 'pad' + p.slot, renderSys()) : null })),
    // the handheld's (or laptop's) own battery
    ...(SP.qa?.power ? [{ ic: 'bolt', ich: battIcon(SP.qa.power), label: SP.qa.handheld || T('This PC'), value: `${SP.qa.power.level}%`, sub: SP.qa.power.charging ? T('Charging') : T('Battery') }] : []),
    ...(SP.qa?.steamBattery != null ? [{ ic: 'pad', label: 'Steam Controller', value: `${SP.qa.steamBattery}%`, sub: T('Battery') }] : []),
    // AirPods: from what they broadcast nearby (while the case is open or they're in use)
    ...(SP.qa?.pods ? [{ ic: 'headset', label: SP.qa.pods.model, value: [SP.qa.pods.left, SP.qa.pods.right].filter(v => v != null).length ? `${Math.min(...[SP.qa.pods.left, SP.qa.pods.right].filter(v => v != null))}%` : '',
      sub: [[T('L'), 'left'], [T('R'), 'right'], [T('Case'), 'case']].filter(([, k]) => SP.qa.pods[k] != null).map(([n, k]) => `${n} ${SP.qa.pods[k]}%${SP.qa.pods.charging[k] ? ' ⚡' : ''}`).join(' · ') }] : []),
    // Bluetooth headphones and controllers that report their battery to Windows (AirPods don't)
    ...(SP.qa?.batteries || []).map(b => ({ ic: /controller|gamepad|pad/i.test(b.name) ? 'pad' : 'headset', label: devName(b.name), value: `${b.level}%`, sub: T('Battery') })),
    ], SP.qa?.power && { ich: battIcon(SP.qa.power) }),
    // the controller's own things, folded under one row like the other categories
    ...group(N('Controller'), [
      // Bluetooth controllers: A opens the paired ones and the search for new ones; with Windows' Bluetooth off, A turns it on
      ...(SP.qa?.btOff ? [{ ic: 'bluetooth', id: 'fold-btpad', label: T('Bluetooth controllers'), value: T('Off'), sub: T('{button} turns it on', { button: btn('a') }), run: () => btRadio(true) }]
        : SP.qa?.bt ? [{ ic: 'bluetooth', id: 'fold-btpad', label: T('Bluetooth controllers'), value: chev('btpad'),
          sub: SP.btPads ? devName(SP.btPads.find(d => d.connected)?.name) || (SP.btPads.length ? T('{n} paired', { n: SP.btPads.length }) : T('Pair a new one here')) : '',
          run: () => { sysView('btpad'); if (SP.fold === 'btpad') padsLoad(); } }, ...fold('btpad')] : []),
      ...(SP.qa?.padmouse != null ? [{ ic: 'mouse', label: T('Controller mouse'), value: onOff(SP.qa.padmouse), sub: T('For launcher windows and sign-ins'), run: () => qaDo({ action: 'padmouse' }) }] : []),
      ...(QA_HOST.page && QA_HOST.helper ? [{ ic: 'target', label: T('Controller tester'), sub: T('See every button and stick respond'), run: () => { closeSys(); QA_HOST.page('tester'); } }] : []),
      ...(QA_HOST.page ? [{ ic: 'sliders', label: T('Controller settings'), sub: T('The quick-menu button and more'), run: () => { closeSys(); QA_HOST.page('pad'); } }] : []),
    ]),
    ...group(N('Network'), [
    ...(SP.qa?.wifi ? [{ ic: 'wifi', id: 'fold-wifi', label: 'Wi-Fi', value: SP.qa.wifi.off ? T('Off') : chev('wifi'),
      sub: SP.qa.wifi.off ? T('{button} turns it on', { button: btn('a') }) : SP.qa.wifi.connected ? `${SP.qa.wifi.name || T('Connected')}${SP.qa.wifi.signal != null ? ' · ' + T('{n}% signal', { n: SP.qa.wifi.signal }) : ''}` : T('Not connected · {button} shows networks', { button: btn('a') }),
      run: () => { sysView('wifi'); if (SP.fold === 'wifi') qaDo(SP.qa.wifi.off ? { action: 'wifiradio', on: true } : { action: 'wifiscan' }); } }, ...fold('wifi')] : []),
    ]),
    // the screen: brightness, its mode, HDR and the performance overlay
    ...group(N('Display'), [
    ...(SP.qa?.brightness != null ? [{ id: 'bright', ic: 'sun', label: T('Brightness'), value: `${SP.qa.brightness}%`, sub: T('Left and right change it'), run: () => {} }] : []),
    ...displayRows(),
    // Windows' HDR switch for the screen the app is on, when that screen reports HDR
    ...(SP.qa?.hdr?.supported ? [{ id: 'hdr', ic: 'monitor', label: T('HDR'), value: onOff(SP.qa.hdr.on), sub: SP.qa.hdr.on ? T('{button} turns it off', { button: btn('a') }) : T('{button} turns it on', { button: btn('a') }),
      run: () => qaDo({ action: 'hdr', on: !SP.qa.hdr.on }) }] : []),
    // the FPS display over games: A steps through off, compact, bar and detailed
    ...(SP.qa?.perf ? [{ id: 'hud', ic: 'bolt', label: T('Performance overlay'), value: { off: T('Off'), compact: T('Compact'), bar: T('Bar'), detailed: T('Detailed') }[SP.qa.perf.mode] || SP.qa.perf.mode,
      sub: T('Off, Compact (FPS), Bar (one line along the edge of the screen) or Detailed (every figure). Press {button} to change', { button: btn('a') }),
      run: () => api('/api/hud', {}).then(r => { SP.qa.perf = { mode: r.mode, place: r.place }; tick(760, .05); renderSys(); }).catch(e => toast(e.message)) }] : []),
    // where it goes: A steps through the corners and edges
    ...(SP.qa?.perf && SP.qa.perf.mode !== 'off' ? (() => {
      const places = HUD_PLACES(), now = hudPlace(SP.qa.perf), i = places.findIndex(([v]) => v === now);
      return [{ id: 'hud-place', ic: 'monitor', label: T('Overlay position'), value: places[i]?.[1] || '', sub: T('Press {button} to move it', { button: btn('a') }),
        run: () => api('/api/hud', { place: places[(i + 1) % places.length][0] }).then(r => { SP.qa.perf = { ...SP.qa.perf, place: r.place }; tick(760, .05); renderSys(); }).catch(e => toast(e.message)) }];
    })() : []),
    ]),
    // each add-on's rows fold under a row of their own, like the other categories
    ...(window.addonQaGroups?.() || []).flatMap(g => group(g.title, g.rows)),
    // Friends and Settings on their own, outside the categories
    ...(QA_HOST.message ? [{ ic: 'friends', id: 'fold-friends', label: T('Friends'), sub: SP.friends || '', value: chev('friends'), run: () => sysView('friends') }  /* always inside Quick Access, never the full page */, ...fold('friends')] : []),
    ...(QA_HOST.page ? [{ ic: 'settings', label: T('Settings'), run: () => { closeSys(); QA_HOST.page('settings'); } }] : []),
    // the power choices, like the in-game menu; Restart and Shut down ask for A twice
    ...(SP.song ? [{ id: 'music', foot: true, run: sysMedia }] : []),  // the song that's playing, pinned to the bottom
    { id: 'power', foot: true, run: () => SP.p < barMe() ? QA_HOST.profiles() : powerPick(powerChoices()[SP.p - barMe()]) },  // the bottom bar: the profile, and the power buttons on its right (left and right pick one)
  ];
}
// Over a game (the in-game menu): its own choices, in the order that menu always had them. Close game closes it at once.
function gameRows() {
  const g = SP.game;
  if (!g) return [];
  const leave = (action, ic, label) => ({ id: 'game-' + action, ic, label, run: () => QA_HOST.leave(action) });
  const stay = (action, ic, label, done) => ({ id: 'game-' + action, ic, label: SP.done === action ? done : label, run: () => {  // the menu stays open, saying it happened
    QA_HOST.stay(action); SP.done = action; renderSys();
    clearTimeout(SP.doneT); SP.doneT = setTimeout(() => { SP.done = null; if (SP.open) renderSys(); }, 1500);
  } });
  return [leave('resume', 'play', T('Back to game')),
    ...(g.savestate ? [stay('savestate', 'download', T('Save state'), T('State saved')), stay('loadstate', 'upload', T('Load state'), T('State loaded'))] : []),
    leave('screenshot', 'image', T('Take screenshot')), ...(g.replay ? [leave('replay', 'record', T('Save the last {n} seconds', { n: g.replay }))] : []), leave('record', 'record', g.recording ? T('Stop recording') : T('Record video')),
    ...(g.pause ? [leave('pause', 'pause', T('Pause game'))] : []),
    leave('frontend', 'home', T('Go to Home menu')),
    { id: 'game-close', ic: 'close', warn: true, label: T('Close game'), run: () => QA_HOST.leave('close') }];
}
// The time line: Do not disturb is the bell up by the time; Y (or a click) turns it on and off
function sysClock() {
  const z = PROFILE.timezone;
  $('#syspanel .sp-time').innerHTML = `<span class="sp-dnd${SP.qa?.dnd ? ' on' : ''}"${qaMac() ? ' hidden' : ''} title="${esc(T('Do not disturb ({button})', { button: btn('y') }))}">${icon(SP.qa?.dnd ? 'bellOff' : 'bell')}<small>${SP.qa?.dnd ? T('Do not disturb') : ''}</small></span><b>${esc(timeIn(z))}</b><span>${esc(dateIn(z, !!SP.qa?.power))}</span>${qaBattery()}`;  // (a shorter date beside a battery)
  $('#syspanel .sp-dnd').onclick = sysDnd;
  $('#syspanel .sp-dnd').classList.toggle('sel', !!SP.bell);
}
function renderSys() {
  SP.rows = sysRows();
  SP.i = clamp(SP.i, 0, SP.rows.length - 1);
  while (SP.rows[SP.i]?.head && SP.i < SP.rows.length - 1) SP.i++;
  sysClock();
  SP.p = clamp(SP.p || 0, 0, barSize() - 1);
  if (SP.m > 2 && !SP.song?.spotify) SP.m = 2;  // the + is only there for a song playing in Spotify
  const html = SP.rows.map((r, i) => r.head ? `<div class="sp-head">${esc(r.head)}</div>` : r.mix
    ? (() => { const ui = r.mix === 'ui', v = ui ? QA_HOST.ui.level() : SP.qa.mixer[r.mix], on = !ui || QA_HOST.ui.on();
        return `<div class="sp-row sp-vol sp-mix${SP.mixFresh ? ' fresh' : ''}${!on ? ' off' : ''}" data-i="${i}" data-mix="${r.mix}">${icon(r.mix === 'game' ? 'pad' : r.mix === 'media' ? 'music' : 'volume')}<div class="sp-text"><div>${esc(r.label)}<b>${ui ? `${v}<em class="sp-toggle${on ? ' on' : ''}"><i></i></em>` : v}</b></div><div class="hub-bar"><i style="width:${!on ? 0 : v}%"></i></div></div></div>`; })()
    : r.id === 'volume'
    ? `<div class="sp-row sp-vol${SP.mixOpen ? ' open' : ''}" data-i="${i}">${icon(SP.muted ? 'mute' : 'volume')}<div class="sp-text"><div>${T('Volume')}<b>${SP.muted ? T('Muted') : SP.volume}<em class="sp-chev">${SP.mixOpen ? '▴' : '▾'}</em></b></div><div class="hub-bar"><i style="width:${SP.muted ? 0 : SP.volume}%"></i></div></div></div>`
    : r.id === 'music'
    ? `<div class="sp-row sp-music${SP.song.art ? ' has-art' : ''}" data-i="${i}">${SP.song.art ? `<div class="sp-blur" style="background-image:url('${esc(SP.song.art)}')"></div>` : ''}${SP.song.art ? `<img class="sp-art" src="${esc(SP.song.art)}" alt="" onerror="this.replaceWith(document.createRange().createContextualFragment(ICON_MUSIC))">` : icon('music')}<div class="sp-text"><div>${esc(SP.song.title)}</div><small>${esc([SP.song.playing === false ? T('Paused') : T('Now playing'), SP.song.artist].filter(Boolean).join(' · '))}</small></div>`
      + `<div class="sp-mbtns">${[MEDIA_ICONS[0], MEDIA_ICONS[1][SP.song.playing === false ? 0 : 1], MEDIA_ICONS[2], ...(SP.song.spotify ? [MEDIA_ICONS[3][SP.song.liked ? 1 : 0]] : [])].map((svg, j) => `<span class="sp-mb${j === SP.m ? ' on' : ''}" data-j="${j}">${svg}</span>`).join('')}</div>${songTime()}</div>`
    : r.id === 'power'
    ? (() => { const me = QA_HOST.me?.(), pc = powerChoices(), off = barMe(), p = pc[SP.p - off], warn = SP.confirm === p?.id;
        // the profile on the left (A on it changes profile); while a power button is picked the words name it (they're icons only)
        const words = warn ? T('Press {button} again', { button: btn('a') }) : SP.i === i && p ? p.label : me?.name || '';
        return `<div class="sp-row sp-power sp-bar${warn ? ' asking' : ''}" data-i="${i}"><div class="sp-me${off && SP.p === 0 ? ' on' : ''}" data-j="0">${me ? `<span class="sp-av">${me.html}</span>` : ''}<span class="sp-me-name">${esc(words)}</span></div>`
          + `<div class="sp-pws">${pc.map((x, j) => `<div class="sp-pw${j + off === SP.p ? ' on' : ''}${SP.confirm === x.id ? ' warn' : ''}" data-j="${j + off}" title="${esc(x.label)}">${icon(x.ic)}</div>`).join('')}</div></div>`; })()
    : `<div class="sp-row${r.warn ? ' warn' : ''}${r.fold ? ' sp-fold' + (SP.foldFresh ? ' fresh' : '') : ''}${r.run ? '' : ' info'}${r.cover ? ' sp-game' : ''}${r.face ? ' sp-friend' : ''}${r.dim ? ' off' : ''}" data-i="${i}">${r.cover || r.face ? `<img class="sp-art" src="${esc(r.cover || r.face)}" alt="">` : (r.ich || icon(r.ic))}<div class="sp-text">${r.over ? `<small>${esc(r.over)}</small>` : ''}<div>${esc(r.label)}</div>${r.sub ? `<small>${esc(r.sub)}</small>` : ''}</div>${r.value ? `<b class="sp-value">${esc(r.value)}</b>` : ''}</div>`);
  // the power choices and the song stay put at the bottom; the rest scrolls above them
  $('#syspanel .sp-list').innerHTML = (typeof padText === 'function' ? padText : x => x)(html.filter((h, i) => !SP.rows[i].foot).join(''));
  $('#syspanel .sp-foot').innerHTML = html.filter((h, i) => SP.rows[i].foot).join('');
  // a new song: its art and name fade in
  const songKey = SP.song ? `${SP.song.title}|${SP.song.artist}` : '';
  if (songKey && SP.songKey && songKey !== SP.songKey) document.querySelectorAll('#syspanel .sp-music .sp-art, #syspanel .sp-music .sp-text, #syspanel .sp-music .sp-blur').forEach(e => e.classList.add('song-in'));
  SP.songKey = songKey;
  // a category just opened: its rows fade in one after another
  if (SP.catFresh || SP.foldFresh) { let n = 0; document.querySelectorAll('#syspanel .sp-row').forEach(e => { const r = SP.rows[+e.dataset.i];
    if (r && (SP.catFresh ? r.cat === SP.catFresh : r.fold)) { e.classList.add('fade-in'); e.style.animationDelay = `${n++ * 35}ms`; } }); }
  sysFocus();
}
function sysDnd() { const on = !SP.qa?.dnd; if (SP.qa) SP.qa.dnd = on; tick(700, .04); renderSys(); toast(on ? T('Do not disturb is on') : T('Do not disturb is off'), 2000); qaDo({ action: 'dnd', on }); }
// This PC's own battery by the time (a handheld's or a laptop's): its level, a bolt while charging, and after it the time Windows estimates is left
// The battery icon filled to the computer's own level, with a bolt while it charges
function battIcon(b) {
  const bar = `<rect x="4.5" y="9.5" width="${(12 * clamp(b.level, 0, 100) / 100).toFixed(1)}" height="5" rx=".8" fill="currentColor" stroke="none"${b.charging ? ' opacity=".3"' : ''}/>${b.charging ? '<path d="M11.7 8.2l-3.6 4.4h2.9l-1 3.2 3.7-4.5h-3z" fill="currentColor" stroke="none"/>' : ''}`;
  return icon('battery').replace('</svg>', bar + '</svg>');
}
function qaBattery() {
  const b = SP.qa?.power;
  if (!b) return '';  // (a desktop has none)
  const span = m => m >= 60 ? T('{h} h {m} min', { h: Math.floor(m / 60), m: m % 60 }) : T('{n} min', { n: m });
  const left = b.minutes ? span(b.minutes) : b.toFull ? T('{time} to full', { time: span(b.toFull) }) : '';  // on battery: time left; charging: time until full
  return `<span class="sp-batt">${battIcon(b)}<small>${b.level}%</small>${left ? `<small class="sp-left">· ${esc(left)}</small>` : ''}</span>`;
}
function sysFocus() { $('#syspanel .sp-dnd')?.classList.toggle('sel', !!SP.bell); document.querySelectorAll('#syspanel .sp-row').forEach(e => e.classList.toggle('sel', !SP.bell && +e.dataset.i === SP.i)); $('#syspanel .sp-row.sel')?.scrollIntoView({ block: 'nearest' }); sysFade(); }
// More rows above or below what fits: that edge of the list fades out, so a row is never cut off sharply
function sysFade() { const l = $('#syspanel .sp-list'); if (!l) return; l.classList.toggle('more-up', l.scrollTop > 2); l.classList.toggle('more-down', l.scrollTop + l.clientHeight < l.scrollHeight - 2); }
async function openSys() {
  window.addonEmit?.('quickaccess:open');
  SP.open = true; SP.i = 0; SP.p = 0; SP.confirm = null; SP.view = ''; SP.fold = ''; SP.bell = false; SP.mixOpen = false; SP.dm = null;
  document.body.classList.add('sys-open'); tick(600, .07); renderSys();
  QA_HOST.opened?.();
  api('/api/qa').then(r => { SP.qa = r; if (SP.open) renderSys(); }).catch(() => {});
  // battery levels (Bluetooth devices, AirPods) are read in the background and arrive a few seconds later: ask again
  setTimeout(() => SP.open && api('/api/qa').then(r => { if (SP.open) { SP.qa = { ...r, networks: SP.qa?.networks }; renderSys(); } }).catch(() => {}), 7000);
  if (QA_HOST.message) api('/api/friends').then(r => {
    const on = (r.items || []).filter(f => f.online), busy = on.find(f => f.game);
    SP.friends = !r.items?.length ? '' : busy ? T('{name} is playing {game}', { name: busy.name, game: busy.game }) : on.length ? T('{n} online', { n: on.length }) : T('Nobody online');
    SP.friendItems = (r.items || []).slice().sort((x, y) => (y.online - x.online) || (!!y.game - !!x.game));
    SP.friendsError = r.error || '';
    if (SP.open) renderSys();
  }).catch(() => { SP.friendItems ||= []; if (SP.open) renderSys(); });
  const [vol, song] = await Promise.all([api('/api/volume').catch(() => null), api('/api/nowplaying').catch(() => null)]);
  if (!SP.open) return;
  if (vol) { SP.volume = vol.volume; SP.muted = vol.muted; }
  SP.song = song?.title ? song : null;
  renderSys();
}
function closeSys() {
  if (QA_HOST.leave) return QA_HOST.leave('resume');  // over a game the panel is the whole window: closing it is going back to the game
  if (SP.open) window.addonEmit?.('quickaccess:close');
  SP.open = false; document.body.classList.remove('sys-open'); tick(420, .06);
}
// A press, from the page's own controller and keyboard handling
function sysAct(action) {
  return ({ up: () => sysMove(-1), down: () => sysMove(1), left: () => sysSide(-1), right: () => sysSide(1), ok: sysOk, back: () => SP.view || SP.fold ? sysView('') : closeSys(), system: closeSys,
    options: () => SP.rows[SP.i]?.opt ? SP.rows[SP.i].opt() : !qaMac() && sysDnd() })[action]?.();
}
function sysMove(dir) {
  // up from the first row reaches the Do not disturb bell by the time; down comes back
  if (SP.bell) { if (dir > 0) { SP.bell = false; tick(700, .03); sysFocus(); } return; }
  if (dir < 0 && SP.i === 0 && !qaMac()) { SP.bell = true; tick(700, .03); sysFocus(); return; }
  let n = clamp(SP.i + dir, 0, SP.rows.length - 1);
  while (SP.rows[n]?.head && n > 0 && n < SP.rows.length - 1) n += dir;  // headings aren't stops
  if (SP.rows[n]?.head) n = SP.i;
  if (n !== SP.i) { SP.i = n; tick(700, .03); if (SP.confirm) { SP.confirm = null; renderSys(); } else sysFocus(); }
}
async function setSound(change) {
  try { const r = await api('/api/volume', change); SP.volume = r.volume; SP.muted = r.muted; renderSys(); tick(700, .03); } catch (e) { toast(e.message); }
}
async function mixDo(group, delta) {
  try { const r = await api('/api/qa', { action: 'mix', group, delta }); if (SP.qa) SP.qa.mixer = r.mixer; renderSys(); } catch (e) { toast(e.message); }
}
// 1 a step; held (repeats close together), 2, then 4
function volStep(dir, row) {
  const t = performance.now();
  SP.volRun = t - (SP.volAt || 0) < 320 && SP.volDir === dir && SP.volRow === row ? (SP.volRun || 0) + 1 : 0;
  SP.volAt = t; SP.volDir = dir; SP.volRow = row;
  return SP.volRun < 6 ? 1 : SP.volRun < 16 ? 2 : 4;
}
function sysSide(dir) {
  const row = SP.rows[SP.i]?.id;
  if (row === 'mix-ui') { QA_HOST.ui.set(clamp(QA_HOST.ui.level() + dir * volStep(dir, row), 0, 100)); tick(760, .05); return renderSys(); }
  if (row?.startsWith('mix-')) return mixDo(row.slice(4), dir * volStep(dir, row));
  if (row === 'volume') {  // 1 at a time; held, it speeds up (2, then 4 a step)
    return setSound({ delta: dir * volStep(dir, row) });
  }
  if (row === 'fold-output') return sysOutput(dir);  // (the row's id is also how sysView finds it, so it can't be plain 'output')
  if (row === 'bright') return qaDo({ action: 'brightness', level: clamp((SP.qa.brightness || 0) + dir * 10, 5, 100) });
  if (row === 'res' || row === 'hz') return displayStep(row, dir);
  if (row === 'powermode') { const keys = Object.keys(powerNames()); return qaDo({ action: 'powermode', name: keys[clamp(keys.indexOf(SP.qa.powermode) + dir, 0, 2)] }); }
  if (row?.startsWith('proc-max-')) {  // the next limit up or down from the one set now (which may be one of Windows' own, like 99%)
    const dc = row.endsWith('-dc'), now = SP.qa.proc[dc ? 'maxDc' : 'maxAc'];
    const to = dir > 0 ? PROC_LIMITS.find(v => v > now) : [...PROC_LIMITS].reverse().find(v => v < now);
    return to == null ? undefined : qaDo({ action: 'proc', which: 'max', dc, value: to });
  }
  if (row?.startsWith('proc-boost-')) return SP.rows[SP.i].run();
  if (row === 'lowbatt') { const s = LOW_BATTERY_STEPS, to = s[clamp(s.indexOf(SP.qa.lowBattery) + dir, 0, s.length - 1)]; return to === SP.qa.lowBattery ? undefined : qaDo({ action: 'lowbattery', value: to }); }
  if (row === 'music') { const n = clamp(SP.m + dir, 0, SP.song?.spotify ? 3 : 2); if (n !== SP.m) { SP.m = n; tick(700, .03); renderSys(); } return; }
  if (row !== 'power') return;
  const n = clamp(SP.p + dir, 0, barSize() - 1);
  if (n !== SP.p) { SP.p = n; SP.confirm = null; tick(700, .03); renderSys(); }
}
// Sound output, Bluetooth, Wi-Fi and Friends fold open under their row, like Volume, instead of a page of their own
function sysView(v) {
  { const was = SP.fold; SP.fold = v && SP.fold !== v ? v : ''; SP.view = '';
    if (!SP.fold) { const k = SP.rows.findIndex(r => r.id === 'fold-' + was); if (k >= 0) SP.i = k; } else SP.i = SP.rows.findIndex(r => r.id === 'fold-' + v);
    if (SP.fold === 'wifi') SP.networks = null; if (SP.fold === 'bt') SP.btFound = undefined; if (SP.fold === 'btpad') SP.padFound = undefined; SP.foldFresh = !!SP.fold; tick(700, .04); renderSys(); SP.foldFresh = false; return; }
  SP.view = v; SP.i = 0; if (v === 'wifi') SP.networks = null; if (v === 'bt') SP.btFound = undefined; if (v === 'btpad') { SP.padFound = undefined; padsLoad(); } tick(700, .05); renderSys(); }
// A device's own name, tidied: "Sam’s AirPods Pro - Find My" -> "AirPods Pro" (no owner, no Find My)
const devName = n => (n || '').replace(/\s*-\s*Find My\s*$/i, '').replace(/^[^’'\s]+[’']s\s+/, '').trim() || n;
const shortDev = n => {  // "Speakers (EDIFIER QR65)" -> "EDIFIER QR65"; "2 - LG TV (AMD High Definition Audio Device)" -> "LG TV"
  const m = n.replace(/^\d+\s*-\s*/, '').match(/^(.*?)\s*\(([^)]*)\)\s*$/);
  return devName(!m ? n : /^(speakers?|headphones?|headset( earphone)?|digital audio.*|realtek.*)$/i.test(m[1]) ? m[2].replace(/^\d+\s*-\s*/, '') : m[1]);
};
async function btToggle(d) {
  toast(d.connected ? T('Disconnecting {name}…', { name: d.name }) : T('Connecting {name}…', { name: d.name }), 3000);
  await qaDo({ action: 'bt', addr: d.addr, connect: !d.connected });
  setTimeout(() => api('/api/qa').then(r => { SP.qa = r; if (SP.open) renderSys(); }).catch(() => {}), 4000);  // its sound output appears once it's connected
}
async function wifiJoin(n) {
  const join = async body => {
    toast(T('Joining {name}…', { name: n.ssid }), 8000);
    try { const r = await api('/api/qa', body); SP.qa = r; if (r.joined === 'password') return askWifiPassword(n); toast(T('Connected to {name}', { name: n.ssid }), 3000); sysView(''); }
    catch (e) { toast(e.message, 4000); }
  };
  if (!n.saved && n.secure) return askWifiPassword(n, join);
  join({ action: 'wifijoin', ssid: n.ssid });
}
// The password, typed on the app's keyboard. The in-game menu has no keyboard: there it says where to type it.
function askWifiPassword(n, join) {
  if (!QA_HOST.ask) return toast(T('Open Ultra Front End to type its password'), 4000);
  QA_HOST.ask(n, pw => (join || (b => api('/api/qa', b).then(r => { SP.qa = r; toast(T('Connected to {name}', { name: n.ssid }), 3000); sysView(''); }, e => toast(e.message, 4000))))({ action: 'wifinew', ssid: n.ssid, password: pw }));
}
// Windows' Bluetooth switch: on, the paired headphones and speakers show under the row; off, the row says so
async function btRadio(on) {
  toast(on ? T('Turning Bluetooth on…') : T('Turning Bluetooth off…'), 4000);
  if (!on && SP.fold === 'bt') SP.fold = '';
  await qaDo({ action: 'btradio', on });
  if (on && !SP.qa?.bt) toast(T('Bluetooth didn’t turn on. Try it from Windows’ Bluetooth settings'), 4000);
}
async function btScan() {
  SP.btFound = null; renderSys();
  try { const r = await api('/api/qa', { action: 'btscan' }); SP.qa = r; SP.btFound = r.found || []; } catch (e) { SP.btFound = []; toast(e.message); }
  if (SP.open) renderSys();
}
async function btPair(d) {
  toast(T('Pairing {name}…', { name: d.name }), 8000);
  await qaDo({ action: 'btpair', addr: d.addr });
  SP.btFound = (SP.btFound || []).filter(x => x.addr !== d.addr);
  setTimeout(() => api('/api/qa').then(r => { SP.qa = r; if (SP.open) renderSys(); }).catch(() => {}), 4000);
}
async function padsLoad() {
  if (SP.btPads === null) return;
  SP.btPads = null; if (SP.open) renderSys();
  try { const r = await api('/api/qa', { action: 'btpads' }); SP.qa = r; SP.btPads = r.btPads || []; } catch (e) { SP.btPads = []; toast(e.message); }
  if (SP.open) renderSys();
}
async function padScan() {
  SP.padFound = null; renderSys();
  try { const r = await api('/api/qa', { action: 'btpadscan' }); SP.qa = r; SP.padFound = r.padFound || []; } catch (e) { SP.padFound = []; toast(e.message); }
  if (SP.open) renderSys();
}
async function padPair(d) {
  toast(T('Pairing {name}…', { name: devName(d.name) }), 30000);
  try {
    const r = await api('/api/qa', { action: 'btpadpair', id: d.id }); SP.qa = r; SP.btPads = r.btPads || [];
    SP.padFound = (SP.padFound || []).filter(x => x.id !== d.id); toast(T('Connected to {name}', { name: devName(d.name) }), 3000);
  } catch (e) { toast(e.message, 4000); }
  if (SP.open) renderSys();
}
async function padForget(d) {
  SP.confirm = null;
  try { const r = await api('/api/qa', { action: 'btpadforget', id: d.id }); SP.qa = r; SP.btPads = r.btPads || []; toast(T('Forgot {name}: search to pair it again', { name: devName(d.name) }), 3500); }
  catch (e) { toast(e.message); }
  if (SP.open) renderSys();
}
async function qaDo(body) {
  try { const r = await api('/api/qa', body); SP.qa = r; if (r.networks) SP.networks = r.networks; SP.confirm = null; tick(700, .03); renderSys(); } catch (e) { toast(e.message); }
}
// Resolution and refresh rate: left and right choose, A applies it, and A again keeps it (else it changes back by itself)
let POWER_NAMES = null;
const powerNames = () => POWER_NAMES ||= { saver: T('Efficiency'), balanced: T('Balanced'), performance: T('Performance') };
// The processor's limit and boost: written to the active Windows power plan, so the rows say they stay after the app closes
const PROC_LIMITS = [50, 60, 70, 80, 90, 100];
const LOW_BATTERY_STEPS = [0, 10, 15, 20, 25, 30];  // the low battery notice's levels (0: off), as the helper's; Settings › General uses them too
function procRows() {
  const p = SP.qa?.proc;
  if (!p) return [];
  return [
    ...(p.battery ? [[false, T('Plugged in · saved to power plan')], [true, T('On battery · saved to power plan')]] : [[false, T('Saved to your Windows power plan')]]).flatMap(([dc, sub]) => {
      const max = p[dc ? 'maxDc' : 'maxAc'], boost = p[dc ? 'boostDc' : 'boostAc'], k = dc ? 'dc' : 'ac';
      return [{ id: 'proc-max-' + k, ic: 'bolt', label: T('Processor limit'), value: max == null ? '' : `${max}%`, sub, run: () => {} },
        { id: 'proc-boost-' + k, ic: 'bolt', label: T('Processor boost'), value: boost == null ? '' : onOff(boost > 0), sub,
          run: () => boost != null && qaDo({ action: 'proc', which: 'boost', dc, value: !(boost > 0) }) }];
    }),
    ...(p.changed || p.maxAc < 100 || (p.battery && p.maxDc < 100) ? [{ id: 'proc-reset', ic: 'reset', label: T('Reset to Windows defaults'),
      sub: T('Limit 100%, boost as it was before'), run: () => qaDo({ action: 'procreset' }) }] : []),
  ];
}
const displayPick = () => SP.dm || SP.qa.display.current;
function displayRows() {
  const d = SP.qa?.display;
  if (!d?.modes?.length) return [];
  const p = displayPick(), keep = d.keep > 0, changed = p.w !== d.current.w || p.h !== d.current.h || p.hz !== d.current.hz;
  const sub = keep ? T('Press {button} to keep it, or it changes back', { button: btn('a') }) : changed ? T('Press {button} to apply', { button: btn('a') }) : T('Left and right choose');
  const run = () => keep ? qaDo({ action: 'displaykeep' }).then(() => toast(T('Display mode kept'))) : changed ? displayApply(p) : null;
  return [{ id: 'res', ic: 'monitor', label: T('Resolution'), value: `${p.w} × ${p.h}`, sub, run }, { id: 'hz', ic: 'reset', label: T('Refresh rate'), value: `${p.hz} Hz`, sub, run }];
}
function displayStep(row, dir) {
  const d = SP.qa?.display;
  if (!d || d.keep > 0) return;
  const p = displayPick(), at = d.modes.findIndex(m => m.w === p.w && m.h === p.h), mode = d.modes[at];
  if (row === 'res') {
    const n = d.modes[clamp(at + dir, 0, d.modes.length - 1)];  // (the nearest refresh rate that size has)
    SP.dm = { w: n.w, h: n.h, hz: n.hz.reduce((a, b) => Math.abs(b - p.hz) < Math.abs(a - p.hz) ? b : a) };
  } else if (mode) SP.dm = { w: p.w, h: p.h, hz: mode.hz[clamp(mode.hz.indexOf(p.hz) + dir, 0, mode.hz.length - 1)] };
  tick(700, .03); renderSys();
}
async function displayApply(p) {
  await qaDo({ action: 'display', w: p.w, h: p.h, hz: p.hz });
  SP.dm = null; renderSys();
  toast(T('Press {button} on Resolution to keep it', { button: btn('a') }), 6000);
  // once the time to keep it has passed, show what the screen is now
  setTimeout(async () => { try { SP.qa = await api('/api/qa'); renderSys(); } catch {} }, 16000);
}
function sysOutput(dir) {
  const o = SP.qa?.outputs || [], at = o.findIndex(x => x.on), next = o[(at + dir + o.length) % o.length];
  if (next) qaDo({ action: 'output', id: next.id }).then(() => toast(T('Sound plays on {device}', { device: next.name.replace(/\s*\([^)]*\)\s*$/, '') }), 2500));
}
function sysOk() { if (SP.bell) return sysDnd(); const r = SP.rows[SP.i]; if (r?.run) { tick(880, .08); r.run(); } }
// (the page's $ isn't there yet as this file loads)
document.getElementById('syspanel').addEventListener('wheel', e => {
  e.preventDefault();
  const t = performance.now();
  if (Math.abs(e.deltaY) <= 4) return;
  const mix = e.target.closest('.sp-mix')?.dataset.mix;
  if (mix === 'ui') { QA_HOST.ui.set(clamp(QA_HOST.ui.level() + (e.deltaY < 0 ? 1 : -1), 0, 100)); return renderSys(); }
  if (mix) return mixDo(mix, e.deltaY < 0 ? 1 : -1);
  if (e.target.closest('.sp-vol')) return setSound({ delta: e.deltaY < 0 ? 1 : -1 });  // over the volume: the wheel turns it up and down
  if (t - (SP.wheelAt || 0) > 90) { SP.wheelAt = t; sysMove(Math.sign(e.deltaY)); }  // elsewhere it moves like up and down
}, { passive: false });  // the mouse wheel moves like up and down
document.getElementById('syspanel').addEventListener('click', e => {
  const r = e.target.closest('.sp-row');
  const pw = e.target.closest('.sp-pw, .sp-bar .sp-me'), bar = e.target.closest('.sp-vol:not(.sp-mix)') && !e.target.closest('svg') && $('#syspanel .sp-vol:not(.sp-mix) .hub-bar')?.getBoundingClientRect();  // (the mixer's rows do their own thing on A)
  if (pw) SP.p = +pw.dataset.j;
  const mb = e.target.closest('.sp-mb');
  if (mb) SP.m = +mb.dataset.j;
  if (bar && r) {  // a tap on the bar sets the level there (as a step from now, which every helper understands); on the icon, mute
    SP.i = +r.dataset.i; sysFocus();
    return setSound({ delta: Math.round(clamp((e.clientX - bar.left) / bar.width, 0, 1) * 100) - SP.volume, ...(SP.muted && { mute: false }) });
  }
  if (r) { SP.i = +r.dataset.i; sysFocus(); sysOk(); } else if (e.target.id === 'syspanel') closeSys();
});
