// Bambu Lab: how your print is going, in a card over your game at its milestones, and a message when it's done.
// An example of api.hud: the card shows only while a game is running.
// The app talks to the printer on your home network (LAN): its IP address, serial number and access code are on the
// printer's screen (Settings › Network, or WLAN / LAN Only). Nothing goes through Bambu's cloud.
UFE.addon({
  id: 'bambu',
  mount(api) {
    let p = null, was = '';
    const left = m => m == null ? '' : m >= 60 ? T('{h} h {m} min', { h: Math.floor(m / 60), m: m % 60 }) : T('{m} min', { m });
    const active = s => ['RUNNING', 'PREPARE', 'PAUSE', 'SLICING'].includes(s);
    const check = async () => {
      try { p = await api.request('/api/bambu'); } catch { return; }
      // a message when a print ends, whichever way
      if (active(was) && p.state === 'FINISH') { api.toast(p.name ? T('Print finished: {name}', { name: p.name }) : T('Print finished'), 6000); api.sound(880, .08); }
      if (active(was) && p.state === 'FAILED') api.toast(p.name ? T('Print stopped: {name}', { name: p.name }) : T('Print stopped'), 6000);
      card();
      was = p.state;
    };
    check();
    api.every(10000, check);
    // over the game: a card in the corner at the print's milestones
    // the picture of what's printing, from the print file on the printer (once per print; none for a print not kept there)
    let pic = { key: '', url: '' };
    const picture = async () => {
      const key = p.name || '';
      if (key === pic.key) return pic.url;
      pic = { key, url: '' };
      try { if ((await fetch('/api/bambu/preview', { cache: 'no-store' })).ok) pic.url = `/api/bambu/preview?k=${encodeURIComponent(key)}`; } catch {}
      return pic.url;
    };
    // the file name as a title: no underscores or .3mf, only Latin letters and numbers ("X2D_&_P2S_全覆盖外排气接口" -> "X2D & P2S")
    const nice = n => (n || '').replace(/\.(gcode\.)?3mf$|\.gcode$/i, '').replace(/[_]+/g, ' ').replace(/[^\p{Script=Latin}\d\s&+\-().,']/gu, ' ')
      .replace(/\s+/g, ' ').replace(/^[\s&+\-.,]+|[\s&+\-.,]+$/g, '').trim() || T('3D print');
    // Only while it prints, and only at the moments that matter: as it starts (0%), at 25%, 50% and 75%, and when it
    // finishes, stops or pauses. Each time the card shows for 10 seconds, then goes again.
    let seen = { key: '', step: -1, state: '' }, showUntil = 0;
    const card = async () => {
      if (!p?.connected) return api.hud(null);
      const key = `${p.name}|${p.layers}`;
      if (key !== seen.key) seen = { key, step: -1, state: '' };  // a new print
      let show = false;
      if (active(p.state) && p.state !== 'PAUSE') {
        const step = Math.min(3, Math.floor((p.percent || 0) / 25));
        if (step > seen.step) { seen.step = step; show = true; }
      }
      if (p.state !== seen.state) {
        if (seen.state && ['FINISH', 'FAILED', 'PAUSE'].includes(p.state)) show = true;
        seen.state = p.state;
      }
      if (show) showUntil = Date.now() + 10000;
      if (Date.now() > showUntil) return api.hud(null);
      const name = nice(p.name), image = await picture(), place = api.settings().place || 'top-left';
      if (p.state === 'FINISH' || p.state === 'FAILED') return api.hud({ place, icon: 'printer', image, text: name, sub: p.state === 'FINISH' ? T('Print finished') : T('Print stopped'), progress: p.state === 'FINISH' ? 100 : null });
      api.hud({ place, icon: 'printer', image, text: name, progress: p.percent,
        sub: [p.state === 'PAUSE' ? T('Paused') : p.state === 'PREPARE' ? T('Getting ready') : `${p.percent ?? 0}%`, p.remaining ? T('{time} left', { time: left(p.remaining) }) : ''].filter(Boolean).join(' · ') });
    };
    api.every(2000, card);
  },
  options(api) {
    const set = patch => api.request('/api/bambu', patch).then(() => { api.toast(T('Saved')); renderPanel(); }).catch(e => api.toast(e.message));
    const PLACES = [['top-left', T('Top left')], ['top', T('Top middle')], ['top-right', T('Top right')], ['bottom-left', T('Bottom left')], ['bottom', T('Bottom middle')], ['bottom-right', T('Bottom right')]];
    const at = Math.max(0, PLACES.findIndex(([k]) => k === (api.settings().place || 'top-left')));
    return [
      { kind: 'row', label: T('Card over the game'), value: PLACES[at][1], sub: T('Where it sits on the screen while you play'),
        act: () => { api.saveSettings({ place: PLACES[(at + 1) % PLACES.length][0] }); renderPanel(); } },
      { kind: 'row', label: T('Printer IP address'), value: api.store.get('ip', '') || T('Not set'), sub: T("On the printer: Settings › Network (it's best to give it a fixed address in your router)"),
        act: () => api.ask(T('Printer IP address'), ip => { api.store.set('ip', ip); set({ ip }); }, 40) },
      { kind: 'row', label: T('Serial number'), value: api.store.get('serial', '') || T('Not set'), sub: T('On the printer: Settings › Device, or on the label on the back'),
        act: () => api.ask(T('Printer serial number'), serial => { api.store.set('serial', serial.toUpperCase()); set({ serial: serial.toUpperCase() }); }, 30) },
      { kind: 'row', label: T('Access code'), value: api.store.get('hasCode', false) ? T('Saved') : T('Not set'), sub: T('On the printer: Settings › Network (WLAN), the 8-character code. Kept on this PC only'),
        act: () => api.ask(T('Printer access code'), code => { api.store.set('hasCode', !!code); set({ code }); }, 20) },
    ];
  },
});
