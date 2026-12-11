/* Ultra Front End site. No dependencies, no network requests. */
(function () {
  'use strict';

  var root = document.documentElement;
  root.classList.add('js');

  /* Header: add a border once the page has scrolled. */
  var header = document.querySelector('.site-header');
  function onScroll() {
    if (header) header.classList.toggle('is-scrolled', window.scrollY > 8);
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  /* Reveal sections as they come into view. */
  var items = Array.prototype.slice.call(document.querySelectorAll('.reveal'));
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduce || !('IntersectionObserver' in window)) {
    items.forEach(function (el) { el.classList.add('is-in'); });
  } else {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-in');
          io.unobserve(entry.target);
        }
      });
    }, { rootMargin: '0px 0px -8% 0px', threshold: 0.08 });
    items.forEach(function (el) { io.observe(el); });
  }

  /* The Discover recording: shown still for anyone who asks for less motion. */
  if (reduce) {
    Array.prototype.forEach.call(document.querySelectorAll('.hero-shot video'), function (v) {
      v.removeAttribute('autoplay'); v.pause();
    });
  }

  /* Launch: shows the Ultra Front End on this PC full screen over the page, so the address stays ultrafrontend.app.
     The app's own service (on this PC only) lets this one website show it. Nothing on this PC is looked for until
     someone presses Launch, so visitors aren't asked about reaching apps on their device. */
  var APP = localStorage.getItem('ufe-test-app') || 'http://127.0.0.1:8137';  // (a test copy of the service on another port)
  var launcher = document.getElementById('launcher');
  var frame = document.getElementById('launcher-frame');
  var msg = document.getElementById('launcher-msg');
  var title = document.getElementById('launcher-title');
  var text = document.getElementById('launcher-text');
  var actions = document.getElementById('launcher-actions');
  var opener = null;
  var pageTitle = document.title;

  // A picture only versions that can be shown here have (embed.png), then one every version has (icon.png)
  function probe(path) {
    return new Promise(function (resolve) {
      var img = new Image(), done = false;
      var end = function (ok) { if (!done) { done = true; resolve(ok); } };
      img.onload = function () { end(true); };
      img.onerror = function () { end(false); };
      setTimeout(function () { end(false); }, 4000);
      img.src = APP + path + '?t=' + Date.now();
    });
  }

  function say(head, body, buttons) {
    msg.hidden = false; frame.hidden = true; launcher.classList.remove('is-app', 'peek');
    title.textContent = head; text.textContent = body; actions.hidden = !buttons;
  }

  function find() {
    if (!/Windows/.test(navigator.userAgent)) {
      return say('Ultra Front End runs on Windows', 'Open ultrafrontend.app on your Windows PC with Ultra Front End installed, and press Launch there.', true);
    }
    say('Looking for Ultra Front End on this PC', 'This takes a moment. Your browser may ask to let ultrafrontend.app reach apps on this device: choose Allow.', false);
    probe('/embed.png').then(function (ok) {
      if (ok) {
        msg.hidden = true; frame.hidden = false; launcher.classList.add('is-app');
        frame.src = APP + '/';
        frame.onload = function () { try { frame.focus(); } catch (e) {} };
        return;
      }
      probe('/icon.png').then(function (old) {
        if (old) say('Update Ultra Front End', 'Your version can\'t open here yet. Update it in Settings › About, then try again.', true);
        else say('Ultra Front End isn\'t running', 'If it\'s installed, open it from the Start menu (or let it start with Windows), then try again. If your browser asked whether this site can reach apps on this device, choose Allow (or turn it back on from the icon beside the address). If it isn\'t installed, download it first.', true);
      });
    });
  }

  function open(e) {
    opener = e && e.currentTarget;
    launcher.hidden = false;
    document.title = 'Ultra Front End';  // the name the service looks for to bring this window back with the Xbox button
    document.documentElement.style.overflow = 'hidden';
    if (launcher.requestFullscreen) {
      launcher.requestFullscreen().then(function () {
        // Esc is Back in the app: held down, it still leaves full screen
        if (navigator.keyboard && navigator.keyboard.lock) navigator.keyboard.lock(['Escape']).catch(function () {});
      }).catch(function () {});
    }
    find();
  }

  function close() {
    if (document.fullscreenElement && document.exitFullscreen) document.exitFullscreen().catch(function () {});
    frame.src = 'about:blank'; frame.hidden = true;
    launcher.hidden = true;
    document.title = pageTitle;
    document.documentElement.style.overflow = '';
    if (opener) opener.focus();
  }

  Array.prototype.forEach.call(document.querySelectorAll('[data-launch]'), function (b) { b.addEventListener('click', open); });
  // on a Mac or Linux the button waits for their version: "Available soon"
  var ua = navigator.userAgent, other = /Android|iPhone|iPad/.test(ua) ? '' : /Mac/.test(ua) ? 'macOS' : /Linux|X11/.test(ua) ? 'Linux' : '';
  if (other) Array.prototype.forEach.call(document.querySelectorAll('[data-launch]'), function (b) {
    b.disabled = true;
    b.setAttribute('aria-label', 'Launch in your browser: available soon on ' + other);
    var tag = document.createElement('span'); tag.className = 'badge'; tag.textContent = 'Available soon'; b.appendChild(tag);
  });
  // ultrafrontend.app/?launch: how the Ultra Front End service opens this page (the Xbox button): straight into the app,
  // and the address goes back to plain ultrafrontend.app
  if (/[?&]launch\b/.test(location.search)) {
    history.replaceState(null, '', location.pathname + location.hash);
    open(null);
  }
  launcher.querySelector('[data-launch-retry]').addEventListener('click', find);
  launcher.querySelector('[data-launch-close]').addEventListener('click', close);
  // the mouse at the top right corner over the app brings the close button back for a few seconds
  var peekTimer = 0, closeBtn = launcher.querySelector('[data-launch-close]');
  function peek() {
    launcher.classList.add('peek'); clearTimeout(peekTimer);
    peekTimer = setTimeout(function () { if (!closeBtn.matches(':hover')) launcher.classList.remove('peek'); }, 2500);
  }
  launcher.querySelector('.launcher-peek').addEventListener('mousemove', peek);
  closeBtn.addEventListener('mouseleave', peek);
  // Exit in the app's Quick Access comes back to the website
  window.addEventListener('message', function (e) {
    if (e.origin === APP && e.data === 'ufe:exit') close();
  });

  /* Copy-to-clipboard buttons. */
  var status = document.getElementById('copy-status');

  function fallbackCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }

  function showResult(button, ok) {
    var label = button.querySelector('.copy-label');
    if (label) label.textContent = ok ? 'Copied' : 'Press Ctrl+C';
    button.classList.toggle('is-done', ok);
    if (status) status.textContent = ok ? 'Command copied.' : 'Could not copy. Select the command and press Ctrl+C.';
    clearTimeout(button._t);
    button._t = setTimeout(function () {
      if (label) label.textContent = 'Copy';
      button.classList.remove('is-done');
      if (status) status.textContent = '';
    }, 2200);
  }

  Array.prototype.forEach.call(document.querySelectorAll('[data-copy]'), function (button) {
    button.addEventListener('click', function () {
      var text = button.getAttribute('data-copy');
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(
          function () { showResult(button, true); },
          function () { showResult(button, fallbackCopy(text)); }
        );
      } else {
        showResult(button, fallbackCopy(text));
      }
    });
  });
})();
