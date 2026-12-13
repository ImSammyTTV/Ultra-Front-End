const images = {"quick.jpg": "img/fe-quickaccess.jpg", "menu.jpg": "img/fe-gamemenu.jpg", "home.jpg": "img/fe-home.jpg", "library.jpg": "img/fe-library.jpg", "details.jpg": "img/fe-details.jpg", "store.jpg": "img/discover.jpg"};
"use strict";
const find = selector => document.querySelector(selector);
const all = selector => Array.from(document.querySelectorAll(selector));
const toggle = find('.nav-toggle');
const nav = find('nav');
function menu(open) {
  toggle.setAttribute('aria-expanded', String(open));
  toggle.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
  nav.classList.toggle('open', open);
}
toggle.onclick = () => menu(!nav.classList.contains('open'));
document.addEventListener('click', event => {
  if (!toggle.contains(event.target)) menu(false);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && nav.classList.contains('open')) {
    menu(false);
    toggle.focus();
  }
});
const shots = [
  ['home','Home screen','A row of games over the selected game’s artwork, with shortcuts along the bottom.'],
  ['library','Game library','The library grid with filters and the option to sort games by name.'],
  ['details','Game details','A game’s page: playtime, achievements, trailers and recent news.'],
  ['menu','Game menu','Options to change artwork, add games to collections and set favourites.'],
  ['quick','Quick Access','Sound, batteries, Wi-Fi, Bluetooth and power controls in Quick Access.'],
  ['store','Store','The Discover screen with game recommendations and a price comparison option.']
];
const dialog = find('#tour');
const photo = find('.large');
let index = 0;
let timer;
let startX;
const pause = find('#pause');
const thumbs = find('.gallery');
const dots = find('.dots');
for (const [i, [file, title]] of shots.entries()) {
  const card = document.createElement('button');
  card.type = 'button';
  card.className = 'thumb';
  card.innerHTML = '<span><img loading="lazy" width="1920" height="1080" alt="" src="' + images[file + '.jpg'] + '"></span>';
  card.append(title);
  card.setAttribute('aria-label','Enlarge ' + title);
  card.onclick = () => show(i);
  thumbs.append(card);
  const dot = document.createElement('button');
  dot.type = 'button';
  dot.setAttribute('aria-label',title);
  dot.onclick = () => display(i);
  dots.append(dot);
}
function display(number, keepPlaying = false) {
  if (!keepPlaying) run(false);
  index = (number + shots.length) % shots.length;
  const [file, title, description] = shots[index];
  photo.src = images[file + '.jpg'];
  photo.alt = description;
  find('#caption').textContent = title;
  all('.dots button').forEach((element, i) => element.setAttribute('aria-current', String(i === index)));
}
function run(active) {
  clearInterval(timer);
  timer = active ? setInterval(() => display(index + 1, true), 4700) : undefined;
  pause.textContent = active ? 'Pause' : 'Play tour';
}
function show(i, play = false) {
  display(i);
  dialog.showModal();
  run(play && !matchMedia('(prefers-reduced-motion: reduce)').matches);
  find('#close').focus({preventScroll:true});
}
pause.onclick = () => run(!timer);
find('#close').onclick = () => dialog.close();
find('#prev').onclick = () => display(index - 1);
find('#next').onclick = () => display(index + 1);
all('[data-tour]').forEach(el => el.onclick = () => show(0,true));
dialog.onclose = () => run(false);
dialog.onclick = e => { if (e.target === dialog) dialog.close(); };
dialog.onkeydown = e => {
  if (e.key === 'ArrowRight') display(index + 1);
  if (e.key === 'ArrowLeft') display(index - 1);
};
photo.ontouchstart = e => { startX = e.changedTouches[0].clientX; };
photo.ontouchend = e => {
  const delta = startX - e.changedTouches[0].clientX;
  if (Math.abs(delta) > 42) display(index + Math.sign(delta));
};
const features = all('.feature-list details');
const shotButton = find('.focus-shot');
let current = 2;
features.forEach((section, n) => {
  section.ontoggle = () => {
    if (!section.open) return;
    features.forEach(item => { if (item !== section) item.open = false; });
    current = [2,3,4,0][n];
    const [file,title,description] = shots[current];
    shotButton.querySelector('img').src = images[file + '.jpg'];
    shotButton.querySelector('img').alt = description;
    shotButton.setAttribute('aria-label','Enlarge ' + title);
  };
});
shotButton.onclick = () => show(current);

const preview = find('#launcher-tour');
const playback = find('.playback');
const motion = matchMedia('(prefers-reduced-motion: reduce)');
function updatePlayback() {
  const label = preview.paused ? 'Play animation' : 'Pause animation';
  playback.setAttribute('aria-label', label);
  playback.title = label;
  playback.querySelector('path').setAttribute('d',preview.paused ? 'M6 3v18l14-9z' : 'M6 4h4v16H6zm8 0h4v16h-4z');
}
function playPreview() {
  preview.muted = true;
  preview.play().catch(updatePlayback);
}
function setMotion() {
  preview.autoplay = !motion.matches;
  if (motion.matches) preview.pause();
  else playPreview();
  updatePlayback();
}
preview.onplay = preview.onpause = updatePlayback;
playback.onclick = () => preview.paused ? playPreview() : preview.pause();
motion.addEventListener('change',setMotion);
setMotion();
