/* Всё, что меняет пользователь, сохраняется — и после перезагрузки страницы, и при переезде на другой сервер.
   1. Настройки интерфейса (window.PBStore): выбранный объект в шапке, фильтры и колонки списков, последний объект
      в «Доход / Расход». На сервере — в базе (/api/settings/), на сайте по ссылке — в этом браузере.
      Значения, которые раньше лежали только в браузере, при первом обращении переносятся в базу.
   2. Черновики форм: начатая и ещё не сохранённая форма пишется по ходу ввода (на сервере — /api/drafts/).
      Перезагрузили страницу, закрыли вкладку, пропала связь — при следующем открытии поля заполнятся снова,
      с кнопкой «Отменить». После сохранения формы черновик удаляется (core.userstate.DraftCleanupMiddleware).
   Подключается до остальных скриптов страницы. */
(function () {
  'use strict';
  var el = document.getElementById('pbState'), state = null;
  try { state = el ? JSON.parse(el.textContent) : null; } catch (e) { state = null; }
  var SERVER = !!state, prefs = (state && state.settings) || {}, drafts = (state && state.drafts) || {};
  var meta = document.querySelector('meta[name="pb-api"]');
  var API = meta ? {settings: meta.getAttribute('data-settings'), drafts: meta.getAttribute('data-drafts'), csrf: meta.getAttribute('data-csrf')} : null;
  if (SERVER && !API) SERVER = false;

  /* ---------- браузер (сайт по ссылке и перенос старых значений) ---------- */
  function lsGet(k) {
    var raw = null;
    try { raw = localStorage.getItem(k); } catch (e) { return null; }
    if (raw === null) return null;
    try { return JSON.parse(raw); } catch (e) { return raw; }
  }
  function lsSet(k, v) {
    try { if (v === null || v === undefined) localStorage.removeItem(k); else localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* приватный режим */ }
  }

  /* ---------- сервер ---------- */
  function post(url, body, tries) {
    var json = JSON.stringify(body);
    return fetch(url, {method: 'POST', credentials: 'same-origin', keepalive: json.length < 60000,
      headers: {'Content-Type': 'application/json', 'X-CSRFToken': API.csrf}, body: json})
      .then(function (r) { if (!r.ok && r.status >= 500) throw new Error(r.status); return r.ok; })
      .catch(function () {  // нет связи или сбой сервера — повторяем, правка не должна потеряться
        tries = (tries || 0) + 1;
        if (tries < 5) return new Promise(function (ok) { setTimeout(ok, 1500 * tries); }).then(function () { return post(url, body, tries); });
        return false;
      });
  }

  function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }

  /* ---------- настройки ---------- */
  window.PBStore = {
    server: SERVER,
    get: function (k) {
      if (!SERVER) return lsGet(k);
      if (Object.prototype.hasOwnProperty.call(prefs, k)) return prefs[k];
      var old = lsGet(k);  // было сохранено только в браузере — переносим в базу
      if (old !== null) { prefs[k] = old; post(API.settings, {key: k, value: old}).then(function (ok) { if (ok) lsSet(k, null); }); }
      return old;
    },
    set: function (k, v) {
      if (v === undefined) v = null;
      if (!SERVER) { lsSet(k, v); return; }
      if (same(prefs[k], v)) return;
      if (v === null) delete prefs[k]; else prefs[k] = v;
      queued[k] = true;  // частые правки (поиск в фильтре) — одна запись после паузы
      clearTimeout(prefTimer); prefTimer = setTimeout(flushPrefs, 600);
    }
  };
  var queued = {}, prefTimer = 0;
  function flushPrefs() {
    clearTimeout(prefTimer); prefTimer = 0;
    Object.keys(queued).forEach(function (k) {
      delete queued[k];
      post(API.settings, {key: k, value: Object.prototype.hasOwnProperty.call(prefs, k) ? prefs[k] : null});
    });
  }
  window.addEventListener('pagehide', function () { if (prefTimer) flushPrefs(); });

  /* ---------- черновики форм ---------- */
  var SKIP_NAME = /^(csrfmiddlewaretoken|_draft_page|_draft_form)$/;
  var SKIP_TYPE = /^(password|file|submit|button|reset|image|hidden)$/;
  var TEXTY = /^(text|number|date|datetime-local|time|month|email|tel|url|search|textarea|select-one|select-multiple)$/;
  // карточки новых записей сайта по ссылке (…/local/…) — одна страница на много записей: черновик у каждой свой
  var page = location.pathname + (/\/local\//.test(location.pathname) ? location.hash.replace(/&?(id|local)=[^&]*/g, '') : '');

  function fieldsOf(f) {
    return Array.prototype.filter.call(f.elements, function (x) { return x.name && !SKIP_NAME.test(x.name) && !SKIP_TYPE.test(x.type || ''); });
  }
  function draftable(f) {
    if ((f.getAttribute('method') || '').toLowerCase() !== 'post') return false;
    if (f.hasAttribute('data-nodraft') || (f.closest && f.closest('dialog'))) return false;
    if (/logout|login/.test(f.getAttribute('action') || '')) return false;
    return fieldsOf(f).some(function (x) { return TEXTY.test(x.type); });
  }
  function collect(f) {
    var d = {};
    fieldsOf(f).forEach(function (x) {
      if (x.disabled) return;
      var a = d[x.name] || (d[x.name] = []);
      if (x.type === 'checkbox' || x.type === 'radio') { if (x.checked) a.push(x.value); }
      else if (x.type === 'select-multiple') Array.prototype.forEach.call(x.options, function (o) { if (o.selected) a.push(o.value); });
      else a.push(x.value);
    });
    return d;
  }
  function apply(f, d) {
    var seen = {};
    fieldsOf(f).forEach(function (x) {
      if (x.disabled || !Object.prototype.hasOwnProperty.call(d, x.name)) return;
      var vals = d[x.name] || [], before;
      if (x.type === 'checkbox' || x.type === 'radio') { before = x.checked; x.checked = vals.indexOf(x.value) >= 0; if (before === x.checked) return; }
      else if (x.type === 'select-multiple') Array.prototype.forEach.call(x.options, function (o) { o.selected = vals.indexOf(o.value) >= 0; });
      else {
        var i = seen[x.name] || 0; seen[x.name] = i + 1;
        if (i >= vals.length || x.value === vals[i]) return;
        if (x.tagName === 'SELECT' && !Array.prototype.some.call(x.options, function (o) { return o.value === vals[i]; })) return;
        x.value = vals[i];
      }
      x.dispatchEvent(new Event('input', {bubbles: true}));
      x.dispatchEvent(new Event('change', {bubbles: true}));
    });
  }
  function localKey(k) { return 'pb:draft:' + page + '#' + k; }
  function store(k, d) {
    if (SERVER) return post(API.drafts, {path: page, form: k, data: d});
    lsSet(localKey(k), d ? {data: d, at: new Date().toISOString().slice(0, 16)} : null);
  }
  function when(at) {
    var m = /^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d)/.exec(at || '');
    return m ? m[3] + '.' + m[2] + ' в ' + m[4] + ':' + m[5] : '';
  }

  function init() {
    var forms = Array.prototype.filter.call(document.forms, draftable);
    forms.forEach(function (f, i) {
      var key = f.id || ('f' + i), initial = collect(f), timer = 0, last = null;
      var saved = SERVER ? drafts[key] : lsGet(localKey(key));
      function save() {
        clearTimeout(timer); timer = 0;
        var d = collect(f);
        if (same(d, last)) return;
        last = d;
        store(key, same(d, initial) ? null : d);
      }
      function later() { clearTimeout(timer); timer = setTimeout(save, 700); }
      f.addEventListener('input', later);
      f.addEventListener('change', later);
      window.addEventListener('pagehide', function () { if (timer) save(); });
      document.addEventListener('visibilitychange', function () { if (document.visibilityState === 'hidden' && timer) save(); });
      f.addEventListener('submit', function () {
        if (timer) save();
        [['_draft_page', page], ['_draft_form', key]].forEach(function (p) {
          var h = f.querySelector('input[type=hidden][name="' + p[0] + '"]');
          if (!h) { h = document.createElement('input'); h.type = 'hidden'; h.name = p[0]; f.appendChild(h); }
          h.value = p[1];
        });
        // На сайте по ссылке каждая форма сохраняет запись в браузере сама (docstore.js, sitestore.js) — черновик больше не нужен
        if (!SERVER) lsSet(localKey(key), null);
      });
      if (saved && saved.data && !same(saved.data, initial)) {
        apply(f, saved.data);
        last = collect(f);
        var bar = document.createElement('div');
        bar.className = 'pb-draft';
        bar.setAttribute('role', 'status');
        bar.innerHTML = '<span>Восстановлены несохранённые правки' + (when(saved.at) ? ' от ' + when(saved.at) : '') +
          '. Проверьте и нажмите «Сохранить».</span><button type="button" class="btn btn-ghost">Отменить</button>';
        bar.querySelector('button').addEventListener('click', function () {
          apply(f, initial); last = collect(f); store(key, null); bar.remove();
        });
        f.insertBefore(bar, f.firstChild);
      }
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
