// Break reminder: how long you've been playing, in Quick Access, and a nudge to take a break if you want one.
// It talks to no site and keeps nothing but the time the session started.
UFE.addon({
  id: 'break-reminder',
  translations: {
    de: { 'Break reminder': 'Pausen-Erinnerung', 'Playing for': 'Spielzeit', 'Nothing running': 'Nichts läuft', 'Remind me to take a break': 'An eine Pause erinnern',
      'Every {time}': 'Alle {time}', '{n} min': '{n} Min.', '{h} h {m} min': '{h} Std. {m} Min.', '{h} h': '{h} Std.', 'Time for a break?': 'Zeit für eine Pause?', 'You’ve been playing for {time}': 'Du spielst seit {time}',
      'A card over your game, and a sound, each time that much play time has passed': 'Eine Karte über deinem Spiel und ein Ton, jedes Mal wenn so viel Spielzeit vergangen ist' },
    es: { 'Break reminder': 'Recordatorio de descanso', 'Playing for': 'Tiempo de juego', 'Nothing running': 'Nada en marcha', 'Remind me to take a break': 'Recordarme hacer un descanso',
      'Every {time}': 'Cada {time}', '{n} min': '{n} min', '{h} h {m} min': '{h} h {m} min', 'Time for a break?': '¿Hora de un descanso?', 'You’ve been playing for {time}': 'Llevas jugando {time}',
      'A card over your game, and a sound, each time that much play time has passed': 'Una tarjeta sobre tu juego y un sonido cada vez que pasa ese tiempo de juego' },
    fr: { 'Break reminder': 'Rappel de pause', 'Playing for': 'Temps de jeu', 'Nothing running': 'Rien en cours', 'Remind me to take a break': 'Me rappeler de faire une pause',
      'Every {time}': 'Toutes les {time}', '{n} min': '{n} min', '{h} h {m} min': '{h} h {m} min', 'Time for a break?': 'Une petite pause ?', 'You’ve been playing for {time}': 'Tu joues depuis {time}',
      'A card over your game, and a sound, each time that much play time has passed': 'Une carte par-dessus ton jeu et un son, chaque fois que ce temps de jeu est écoulé' },
    'pt-BR': { 'Break reminder': 'Lembrete de pausa', 'Playing for': 'Tempo de jogo', 'Nothing running': 'Nada em execução', 'Remind me to take a break': 'Lembrar de fazer uma pausa',
      'Every {time}': 'A cada {time}', '{n} min': '{n} min', '{h} h {m} min': '{h} h {m} min', 'Time for a break?': 'Hora de uma pausa?', 'You’ve been playing for {time}': 'Você está jogando há {time}',
      'A card over your game, and a sound, each time that much play time has passed': 'Um cartão sobre o jogo e um som, cada vez que esse tempo de jogo passar' },
  },
  CHOICES: [0, 30, 60, 90, 120],  // minutes between reminders; 0 is off
  span(api, m) { return m < 60 ? api.T('{n} min', { n: m }) : m % 60 ? api.T('{h} h {m} min', { h: Math.floor(m / 60), m: m % 60 }) : api.T('{h} h', { h: m / 60 }); },
  mount(api) {
    const every = () => +api.settings().every || 0;
    let since = +api.store.get('since', 0) || 0;
    const minutes = () => since ? Math.max(0, Math.floor((Date.now() - since) / 60000)) : 0;
    let told = every() ? Math.floor(minutes() / every()) : 0;  // (the app starting again part way through a session doesn't remind at once)
    const start = () => { if (!since) { since = Date.now(); told = 0; api.store.set('since', since); api.refresh(); } };
    const stop = () => { if (since) { since = 0; api.store.remove('since'); api.hud(null); api.refresh(); } };
    api.on('game:start', start);
    api.on('game:running', ({ games }) => { if (games && games.length) start(); else stop(); });
    api.on('game:exit', () => { if (!api.running().length) stop(); });
    if (api.running().length) start(); else stop();
    api.every(30000, () => {
      const e = every(), m = minutes();
      if (!since || !e || Math.floor(m / e) <= told) return;
      told = Math.floor(m / e);
      const text = api.T('You’ve been playing for {time}', { time: this.span(api, m) });
      api.hud({ icon: 'bell', text: api.T('Time for a break?'), sub: text });  // over the game, where you are looking
      api.after(20000, () => api.hud(null));
      api.toast(`${api.T('Time for a break?')} ${text}`, 8000);
      api.sound(660, .08);
    });
    api.quickAccess(() => [{ icon: 'bell', label: api.T('Playing for'), value: since ? this.span(api, minutes()) : api.T('Nothing running') }], { title: api.T('Break reminder'), icon: 'bell' });
  },
  options(api) {
    const cur = +api.settings().every || 0, at = Math.max(0, this.CHOICES.indexOf(cur));
    return [{ kind: 'row', label: api.T('Remind me to take a break'), sub: api.T('A card over your game, and a sound, each time that much play time has passed'),
      value: cur ? api.T('Every {time}', { time: this.span(api, cur) }) : api.T('Off'),
      act: () => api.saveSettings({ every: this.CHOICES[(at + 1) % this.CHOICES.length] }) }];
  },
});
