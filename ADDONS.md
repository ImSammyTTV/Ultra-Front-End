# Writing an add-on for Ultra Front End

An add-on is one JavaScript file that the app loads when someone installs it from **Settings › Add-ons**. It can draw
by the clock, over the home screen or at the top of Quick Access, add its own rows to Quick Access and Settings, react
to games starting and stopping, to the song playing and to the controller, and keep its own settings and data.

Everything an add-on adds through its `api` (listeners, timers, styles, elements, rows) is taken away when it's
removed, so it leaves nothing behind.

## Your own add-ons, loaded live

You don't need to rebuild the app to try one. In **Settings › Add-ons**, choose **Add-ons folder**: it opens
`dataddons` next to the app. Give each add-on a folder of its own there, with:

- `addon.json`: the same entry as in the catalogue below, with `script` and `icon` as file names in that folder
- the script, and its icon if it has one

It shows up in Settings › Add-ons within a few seconds. Install it there, and from then on every time you save the
script it's taken down and loaded again by itself, so you see your changes at once.

## The catalogue

`app/addons/catalog.json` lists the add-ons people can install:

```json
{
  "id": "weather",
  "title": "Weather",
  "description": "What it does, in one or two sentences.",
  "author": "Your name",
  "version": "1.0",
  "icon": "addons/weather.png",
  "script": "addons/weather.js"
}
```

The icon is a square picture (256 × 256 works well).

## The script

```js
UFE.addon({
  id: 'weather',                  // the same id as in the catalogue
  mount(api) { /* draw it */ },   // runs when it's installed, and every time the app starts
  unmount(api) { /* tidy up */ }, // runs when it's removed, and before a settings change redraws it
  options(api) { return [ /* rows for its page in Settings › Add-ons */ ]; },
});
```

## What `api` gives you

### Places to draw

| | |
|---|---|
| `api.add('header', element)` | puts your element next to the clock |
| `api.add('home', element)` | a layer over the home screen (hidden while a menu or page is open); position your element yourself |
| `api.add('quickaccess', element)` | under the time at the top of Quick Access |
| `api.slot(name)` | the place itself, if you'd rather add to it yourself (then remove your element in `unmount`) |
| `api.css(text)` | adds a stylesheet; give your classes your add-on's id as a prefix |
| `api.icon(name)` | one of the app's own icons as SVG text (`'music'`, `'pad'`, `'wifi'`, `'bell'`, `'star'`, ...) |

### Quick Access rows

```js
api.quickAccess(() => [
  { icon: 'music', label: 'Lyrics', sub: 'Shows the words to the song', value: 'Off', run: () => { ... } },
]);
api.refresh();  // redraws Quick Access, after something in your rows changed
```

Your rows fold under one row of their own, like Sound and Batteries. Give it a title and icon with
`api.quickAccess(rows, { title: '3D printer', icon: 'printer' })` (your add-on's title if you don't).
`rows()` is asked for each time Quick Access is drawn. Rows without `run` are just information.

### A card over the game

```js
api.hud({ icon: 'printer', text: 'Benchy', sub: '42% · 1 h 10 min left', progress: 42 });
// place: 'top-left' (the default), 'top', 'top-right', 'bottom-left', 'bottom' or 'bottom-right'
// image: a picture from the app's own server (a path starting /api/) shown in place of the icon
api.hud(null);  // takes it away
```

A small card over the game (top left unless you give it a `place`; let people choose it in your options) you're playing. It never takes the focus or the clicks, so the
game keeps the controller. It's only there while a game is running, and hides while the in-game menu is open. Send
it again at least every two minutes (an `api.every` does it), or it's taken away. Icons: `printer`, `bolt`, `music`,
`clock`, `pad`, `bell`, `star`. The Bambu Lab add-on (`addon-store/bambu/addon.js`) is a full example.

### Events

```js
api.on('game:start', ({ game }) => { ... });
```

| Event | What comes with it |
|---|---|
| `game:details` | `{ game }`: a game's page opened |
| `game:details:close` | `{ game }`: its page closed |
| `game:start` | `{ game }`: a game was launched from the app |
| `game:running` | `{ games }`: the ids of the games running now, whenever that changes |
| `game:exit` | `{ game }`: a game stopped |
| `song` | `{ title, artist, playing, art }`, or `null` when nothing is playing (checked every 5 seconds while you listen) |
| `quickaccess:open` / `quickaccess:close` | |
| `input` | the action pressed: `'up'`, `'down'`, `'left'`, `'right'`, `'ok'`, `'back'`, `'options'`, `'system'`, ... Return `true` to take the press, so the app doesn't act on it (only do that while your own thing is on screen) |
| `library` | the number of games, when the library has loaded |

`api.on` returns a function that stops listening.

### Games

| | |
|---|---|
| `api.games()` | every game: `{ id, title, platform, cover, installed, lastPlayed, favorite }` |
| `api.game(id)` | one game, or `null` |
| `api.running()` | the games running now |
| `api.launch(id)` | starts a game, with the app's own launch screen |

### Music and sound

| | |
|---|---|
| `await api.nowPlaying()` | the song Windows is playing, or `null` |
| `api.media('play' \| 'next' \| 'prev')` | the media controls |
| `await api.volume()` / `api.setVolume(delta)` | the PC's volume (`{ volume, muted }`), and turning it up or down |
| `api.sound(pitch, level)` | one of the app's small interface sounds |
| `await api.youtube(query)` | YouTube search results: `[{ id, title, channel, seconds }]` |
| `await api.youtubePlayer()` | loads YouTube's player (`window.YT`), to play a video or its sound |

### The person and the app

| | |
|---|---|
| `api.profile()` | `{ name, avatar, timezone }` |
| `api.timezone()` | the time zone chosen in Settings › Profile |
| `api.toast(text, ms)` | a short message at the bottom of the screen |
| `api.ask(label, done)` | the on-screen keyboard, for typing something in |
| `api.openSettings()` | opens Settings |
| `await api.request(path, body)` | the app's own server (GET without a body, POST with one), for an add-on with a part on the server, like Bambu Lab's `/api/bambu` |

### Saving things

| | |
|---|---|
| `api.settings()` | your saved settings |
| `api.saveSettings({ ... })` | saves settings; your add-on is redrawn with them |
| `api.store.get(key, fallback)` / `api.store.set(key, value)` / `api.store.remove(key)` | a small store for anything else (lists, the last reading); values are saved as JSON |

### Timers

`api.every(ms, fn)` (at most once a second) and `api.after(ms, fn)` work like `setInterval` and `setTimeout`, but are
stopped for you when the add-on is removed.

### Items in a game's ⋯ menu

`api.gameMenu(game => [{ label: 'Do something', run: () => {} }])` adds items to the ⋯ menu on a game's page. The function
is asked each time the menu opens, and may return an empty list. They are taken away when the add-on is removed.

### Rows in Settings

A row in `options()` looks like `{ kind: 'row', label: 'Show humidity', value: 'On', act: () => { ... } }`.

### Your add-on's language

The app speaks English, Spanish (`es`), Brazilian Portuguese (`pt-BR`), French (`fr`) and German (`de`). `api.lang` is the
code of the one in use. Write your texts in English, and give `api.T` the ones people read:

```js
UFE.addon({
  id: 'today',
  translations: {                       // optional: your own translations, by language code
    de: { 'Games started today': 'Heute gestartete Spiele', '{n} today': '{n} heute' },
    fr: { 'Games started today': 'Jeux lancés aujourd’hui' },
  },
  mount(api) {
    api.quickAccess(() => [{ icon: 'pad', label: api.T('Games started today'), value: api.T('{n} today', { n: 3 }) }]);
  },
});
```

`api.T(text, { name: value })` looks your text up in your `translations` for the language in use, then in the app's own
words (so `'Cancel'`, `'On'` and `'Off'` are translated for you), and shows your English text when neither has it. Keep
`{placeholders}` exactly as they are. The text is the key, so write it the same everywhere you use it.

The title and description people see in **Settings › Add-ons** are translated the same way, from a `translations` entry in
`addon.json` (or `catalog.json`): `"translations": { "de": { "Weather": "Wetter", "What it does, in one sentence.": "Was es tut, in einem Satz." } }`.
An add-on with no translations stays in the language you wrote it in. The app never translates an add-on written by
someone else. Add-ons that ship with the app keep their texts in the language packs (`lang/<code>.json` and `lang-packs/`) like the rest of the app
(`python tools/lang_check.py` reads their scripts and `catalog.json`; write their texts as `T('...')`).

## An example

A small add-on that counts how many games you've started today and shows it by the clock:

```js
UFE.addon({
  id: 'today',
  mount(api) {
    const el = document.createElement('span');
    el.className = 'today-count';
    api.add('header', el);
    const day = () => new Date().toDateString();
    const draw = () => { const s = api.store.get('count', { day: day(), n: 0 }); el.textContent = s.day === day() ? `${s.n} today` : ''; };
    api.on('game:start', () => {
      const s = api.store.get('count', { day: day(), n: 0 });
      api.store.set('count', s.day === day() ? { ...s, n: s.n + 1 } : { day: day(), n: 1 });
      draw();
    });
    api.quickAccess(() => [{ icon: 'pad', label: 'Games started today', value: String(api.store.get('count', { n: 0 }).n) }]);
    draw();
  },
});
```

## The add-on store

**Settings › Add-ons › Browse the add-on store** lists add-ons other people have made. Every one of them is read and
approved before it's listed: the store is the [`addon-store/`](addon-store) folder of
[the project](https://github.com/ImSammyTTV/Ultra-Front-End), and an add-on is in the store once its pull request has
been merged there. Nothing reaches the store any other way.

### Offering yours

1. Get it working from your own Add-ons folder first (see "Your own add-ons, loaded live" above).
2. Fork the project and add a folder `addon-store/<your-id>/` with:
   - `addon.json`: `id` (the same as the folder's name: 2 to 40 of `a-z`, `0-9` and `-`), `title`, `description`,
     `author`, `version`, `script` and `icon` (file names in that folder), and `translations` if you have them
   - your script (one `.js` file), and a square PNG icon (256 × 256 works well)
   - anything else it needs (pictures, sounds, a stylesheet). No folders inside it, at most 40 files, 3 MB a file and
     12 MB in all, of these kinds: `js json css png jpg jpeg webp gif txt md mp3 ogg wav`
3. Run `python tools/addon_store.py`. It checks your add-on and writes `addon-store/store.json`, the store's list, with
   the size and SHA-256 of every file. Include that file in your pull request.
4. Open the pull request. Say what the add-on does and which sites it talks to, if any.

[`addon-store/break-reminder`](addon-store/break-reminder) is a small one to copy from.

### What gets approved

- It does what its description says, and the description names every site it talks to.
- It uses only free services that need no account, and sends nothing about the person or their games anywhere else.
- All of its code is in the pull request, written to be read: nothing minified or obfuscated, and no script loaded
  from another site while it runs.
- It tidies up after itself (everything added through `api` is taken away for you; anything else in `unmount`).

### How installing works

The app asks for an add-on by its id only. It downloads the files from the project's `addon-store/` folder, checks
each one's size and SHA-256 against the list, and installs nothing if any of them differs. The add-on lands in the
person's Add-ons folder with a note of what the store put there (`.store.json`); only those files are replaced by an
update or taken away when it's removed, and a folder of the person's own is never written over.

To update your add-on, change it, raise `version` in `addon.json`, run `python tools/addon_store.py` again and open a
new pull request. People who have it see **Update** in the store once that is merged.

### Add-ons for supporters

An add-on can be kept for Ko-fi supporters and testers: put `"supporters": true` in its `addon.json` and run
`python tools/addon_store.py`. Everyone still sees it in the store, tagged for supporters, but only a PC with an access
key (Settings › About › Dev builds, from the Discord bot's `/devkey`) can install it. If that key runs out, the add-on
stays installed but is turned off, and it runs again as soon as a new key is added. This is for the project's own
add-ons; its files are still in the open in this folder like every other add-on's.

### The app's own add-ons

Weather, Theme music and Bambu Lab are in the store too (`addon-store/weather`, `themes` and `bambu`), and their words are in the
app's own dictionaries. Until 1.3.2 they came with the app; one that was switched on is fetched from the store by itself.
`app/addons/catalog.json` lists add-ons that ship inside the app: none now.
