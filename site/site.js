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
