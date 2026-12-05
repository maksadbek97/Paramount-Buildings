/* Сайт по ссылке (демо без сервера): каждая правка во всех разделах сохраняется в этом браузере — так же,
   как в «Документах» (static/docstore.js) и «Финансах» (static/fingrid.js):
   - новая запись любой формы (объект, сотрудник, документ сотрудника, документ ОТ и ТБ, задача, заявка, отчёт,
     замечание, запись «Моей компании»…) появляется в своём списке и открывается для правки;
   - у нового объекта и нового сотрудника есть своя карточка со всеми вкладками и формами (страницы-заготовки
     /objects/local/… и /objects/<id>/staff/local/…, их собирает build_static);
   - правки существующих записей остаются в форме и видны в списках и карточках;
   - действия (выполнить задачу, перенести срок, приостановить объект, принять заявку…) запоминаются;
   - загруженные файлы, сканы и фото лежат в IndexedDB браузера (без ограничения 5 МБ у localStorage).
   В меню пользователя — «Скачать копию данных», «Загрузить копию», «Очистить»: перенос в другой браузер.
   Подключается в демо-сборке в конце страницы, до остальных скриптов. На сервере не подключается — там пишет база. */
(function () {
  'use strict';
  var brand = document.querySelector('a.brand'); if (!brand) return;
  var ROOT = new URL(brand.getAttribute('href'), location.href).pathname;
  if (ROOT.slice(-1) !== '/') ROOT += '/';

  function $(s, r) { return (r || document).querySelector(s); }
  function $$(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function today() { var d = new Date(); return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()); }
  function fdate(v) { var m = /^(\d{4})-(\d\d)-(\d\d)/.exec(v || ''); return m ? m[3] + '.' + m[2] + '.' + m[1] : (v || ''); }
  function now() { var d = new Date(); return fdate(today()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()); }
  function keyOf(p) {
    if (p.indexOf(ROOT) !== 0) return null;
    var k = p.slice(ROOT.length).replace(/index\.html$/, '');
    if (k && k.slice(-1) !== '/') k += '/';
    return k;
  }
  function url(k) { return ROOT + k; }
  function linkKey(h) {
    if (!h || h.charAt(0) === '#' || /^(mailto|tel|blob|data|javascript):/.test(h)) return null;
    try { return keyOf(new URL(h, location.href).pathname); } catch (e) { return null; }
  }
  var here = keyOf(location.pathname);
  if (here === null) return;

  /* ---------- Хранилище: записи — localStorage, файлы — IndexedDB ---------- */
  var KEY = 'pb:site:v1';
  function load() {
    try { var x = JSON.parse(localStorage.getItem(KEY) || 'null'); if (x && x.v === 1) return x; } catch (e) { /* пусто */ }
    return {v: 1, seq: 0, recs: {}, edits: {}, acts: {}};
  }
  var S = load();
  function save() {
    try { localStorage.setItem(KEY, JSON.stringify(S)); return true; } catch (e) {
      toast('Не удалось сохранить: в браузере закончилось место.', true); return false;
    }
  }
  var dbp = null;
  function idb() {
    if (!dbp) dbp = new Promise(function (ok, no) {
      if (!window.indexedDB) { no(new Error('no idb')); return; }
      var r = indexedDB.open('pbSite', 1);
      r.onupgradeneeded = function () { r.result.createObjectStore('files'); };
      r.onsuccess = function () { ok(r.result); }; r.onerror = function () { no(r.error); };
    });
    return dbp;
  }
  function tx(db, mode, fn) {
    return new Promise(function (ok, no) {
      var t = db.transaction('files', mode), res = fn(t.objectStore('files'));
      t.oncomplete = function () { ok(res && 'result' in res ? res.result : undefined); };
      t.onerror = function () { no(t.error); };
    });
  }
  function putFile(id, blob) { return idb().then(function (db) { return tx(db, 'readwrite', function (s) { s.put(blob, id); }); }); }
  function getFile(id) { return idb().then(function (db) { return tx(db, 'readonly', function (s) { return s.get(id); }); }).then(function (b) { return b || null; }, function () { return null; }); }
  function delFile(id) { return idb().then(function (db) { return tx(db, 'readwrite', function (s) { s['delete'](id); }); }).catch(function () {}); }
  var urls = {};
  function fileUrl(meta) {
    if (!meta) return Promise.resolve('');
    if (meta.data) return Promise.resolve(meta.data);
    if (urls[meta.fid]) return Promise.resolve(urls[meta.fid]);
    return getFile(meta.fid).then(function (b) { return b ? (urls[meta.fid] = URL.createObjectURL(b)) : ''; });
  }
  function storeFile(file) {
    var fid = 'F' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
    var meta = {name: file.name, type: file.type, size: file.size, fid: fid, at: Date.now()};
    return putFile(fid, file).then(function () { return meta; }, function () {
      return new Promise(function (ok) {  // нет IndexedDB (старый браузер) — небольшой файл прямо в записи
        if (file.size > 700000) { ok(Object.assign(meta, {data: ''})); return; }
        var r = new FileReader(); r.onload = function () { ok(Object.assign(meta, {data: r.result})); };
        r.onerror = function () { ok(Object.assign(meta, {data: ''})); }; r.readAsDataURL(file);
      });
    });
  }
  function extOf(meta) { return ((meta && meta.name || '').split('.').pop() || '').toLowerCase(); }
  function isImg(meta) { return meta && (/^image\//.test(meta.type || '') || /^(jpe?g|png|gif|webp|bmp)$/.test(extOf(meta))); }

  /* ---------- Сообщения ---------- */
  function toast(text, bad) {
    var main = $('main'); if (!main) return;
    $$('.toast.pb-ss', main).forEach(function (t) { t.remove(); });
    var t = document.createElement('div'); t.className = 'toast pb-ss' + (bad ? ' bad' : ''); t.textContent = text;
    if (bad) { t.style.background = 'var(--bad-bg, #FDECEC)'; t.style.color = 'var(--bad, #C0392B)'; }
    main.prepend(t); window.scrollTo({top: 0, behavior: 'smooth'});
  }
  function go(href, msg) {
    try { if (msg) sessionStorage.setItem('pb:site:toast', msg); } catch (e) { /* не важно */ }
    var same = href.split('#')[0] === location.href.split('#')[0];
    location.href = href;
    if (same) location.reload();
  }
  try { var msg0 = sessionStorage.getItem('pb:site:toast'); if (msg0) { sessionStorage.removeItem('pb:site:toast'); toast(msg0); } } catch (e) { /* не важно */ }

  /* ---------- Копия данных браузера: скачать, загрузить, очистить (во всех разделах) ---------- */
  function b64(blob) { return new Promise(function (ok) { var r = new FileReader(); r.onload = function () { ok(r.result); }; r.onerror = function () { ok(''); }; r.readAsDataURL(blob); }); }
  function unb64(s) { return fetch(s).then(function (r) { return r.blob(); }); }
  function dumpDb(name) {
    return new Promise(function (ok) {
      if (!window.indexedDB) { ok({}); return; }
      var r = indexedDB.open(name, 1);
      r.onupgradeneeded = function () { r.result.createObjectStore('files'); };
      r.onerror = function () { ok({}); };
      r.onsuccess = function () {
        var db = r.result, out = {}, jobs = [], t = db.transaction('files'), st = t.objectStore('files'), c = st.openCursor();
        c.onsuccess = function () {
          var cur = c.result; if (!cur) return;
          var k = cur.key, v = cur.value;
          jobs.push(v instanceof Blob ? b64(v).then(function (d) { out[k] = {blob: d, name: v.name || ''}; }) : Promise.resolve(out[k] = {value: v}));
          cur['continue']();
        };
        t.oncomplete = function () { Promise.all(jobs).then(function () { ok(out); }); };
        t.onerror = function () { ok(out); };
      };
    });
  }
  function fillDb(name, data) {
    var keys = Object.keys(data || {}); if (!keys.length || !window.indexedDB) return Promise.resolve();
    return Promise.all(keys.map(function (k) { return data[k].blob ? unb64(data[k].blob).then(function (b) { return [k, b]; }) : Promise.resolve([k, data[k].value]); }))
      .then(function (list) {
        return new Promise(function (ok) {
          var r = indexedDB.open(name, 1);
          r.onupgradeneeded = function () { r.result.createObjectStore('files'); };
          r.onerror = function () { ok(); };
          r.onsuccess = function () { var t = r.result.transaction('files', 'readwrite'); list.forEach(function (p) { t.objectStore('files').put(p[1], p[0]); }); t.oncomplete = t.onerror = function () { ok(); }; };
        });
      });
  }
  var DBS = ['pbSite', 'pbStaffFlow'];
  function exportAll() {
    var ls = {};
    for (var i = 0; i < localStorage.length; i++) { var k = localStorage.key(i); if (/^pb:/.test(k)) ls[k] = localStorage.getItem(k); }
    return Promise.all(DBS.map(dumpDb)).then(function (dbs) {
      var out = {app: 'paramount-buildings-demo', v: 1, saved: new Date().toISOString(), localStorage: ls, files: {}};
      DBS.forEach(function (n, i) { out.files[n] = dbs[i]; });
      var blob = new Blob([JSON.stringify(out)], {type: 'application/json'}), a = document.createElement('a');
      a.href = URL.createObjectURL(blob); a.download = 'paramount-demo-' + today() + '.json';
      document.body.appendChild(a); a.click(); setTimeout(function () { a.remove(); }, 1000);
    });
  }
  function importAll(file) {
    var r = new FileReader();
    r.onload = function () {
      var x = null; try { x = JSON.parse(r.result); } catch (e) { x = null; }
      if (!x || x.app !== 'paramount-buildings-demo') { toast('Это не файл копии данных Paramount Buildings.', true); return; }
      Object.keys(x.localStorage || {}).forEach(function (k) { try { localStorage.setItem(k, x.localStorage[k]); } catch (e) { /* место */ } });
      Promise.all(DBS.map(function (n) { return fillDb(n, (x.files || {})[n]); })).then(function () { go(location.href, 'Копия данных загружена в этот браузер.'); });
    };
    r.readAsText(file);
  }
  function clearAll() {
    if (!window.confirm('Удалить из этого браузера всё, что сохранено на сайте по ссылке (записи, правки, файлы)?')) return;
    var ks = []; for (var i = 0; i < localStorage.length; i++) { var k = localStorage.key(i); if (/^pb:/.test(k)) ks.push(k); }
    ks.forEach(function (k) { localStorage.removeItem(k); });
    Promise.all(DBS.map(function (n) { return new Promise(function (ok) { if (!window.indexedDB) { ok(); return; } var d = indexedDB.deleteDatabase(n); d.onsuccess = d.onerror = d.onblocked = function () { ok(); }; }); }))
      .then(function () { go(url(''), 'Данные сайта по ссылке удалены из этого браузера.'); });
  }
  (function backupMenu() {
    var menu = $('.umenu'); if (!menu) return;
    var box = document.createElement('div'); box.className = 'pb-ss-menu';
    box.innerHTML = '<div class="nh">Данные в этом браузере</div>' +
      '<button type="button" data-ss="export">Скачать копию данных</button>' +
      '<label class="pb-ss-imp">Загрузить копию<input type="file" accept=".json,application/json" hidden></label>' +
      '<button type="button" data-ss="clear">Очистить</button>';
    var form = $('form', menu); menu.insertBefore(box, form || null);
    box.addEventListener('click', function (e) {
      var b = e.target.closest('[data-ss]'); if (!b) return;
      if (b.dataset.ss === 'export') exportAll(); else clearAll();
    });
    $('input[type=file]', box).addEventListener('change', function () { if (this.files[0]) importAll(this.files[0]); });
  })();

  // «Документы» сохраняет static/docstore.js — у него своё хранилище и свои формы
  if (here.indexOf('documents/') === 0) return;

  /* ---------- Контекст страниц-заготовок: #obj=L1&emp=L2 ---------- */
  function params(h) {
    var o = {};
    String(h || '').replace(/^#/, '').split('&').forEach(function (p) { var i = p.indexOf('='); if (i > 0) o[p.slice(0, i)] = decodeURIComponent(p.slice(i + 1)); });
    return o;
  }
  var HP = params(location.hash), CTX = {};
  if (/^objects\/local\//.test(here) && HP.obj) CTX.obj = HP.obj;
  if (/staff\/local\//.test(here) && HP.emp) CTX.emp = HP.emp;
  function ctxFor(k, base) {  // какой контекст нужен странице k
    var c = {}; base = base || CTX;
    if (/^objects\/local\//.test(k) && base.obj) c.obj = base.obj;
    if (/staff\/local\//.test(k) && base.emp) c.emp = base.emp;
    return c;
  }
  function hashOf(c, extra) {
    var o = Object.assign({}, c, extra || {}), parts = Object.keys(o).filter(function (k) { return o[k]; }).map(function (k) { return k + '=' + encodeURIComponent(o[k]); });
    return parts.length ? '#' + parts.join('&') : '';
  }
  function sameCtx(a, b) { a = a || {}; b = b || {}; return (a.obj || '') === (b.obj || '') && (a.emp || '') === (b.emp || ''); }
  function link(k, c, extra) { return url(k) + hashOf(c || {}, extra); }
  // Ссылки внутри карточки нового объекта / сотрудника ведут на заготовки — добавляем, чью карточку открыть
  function withCtx(h) {
    var k = linkKey(h); if (k === null) return h;
    var c = ctxFor(k); if (!c.obj && !c.emp) return h;
    var u = new URL(h, location.href), p = params(u.hash);
    Object.keys(c).forEach(function (n) { if (!p[n]) p[n] = c[n]; });
    return u.pathname + u.search + hashOf(p);
  }
  window.PBCtx = {obj: CTX.obj || '', emp: CTX.emp || '', hash: hashOf(CTX), link: withCtx,
    empKey: CTX.emp ? 'L:' + CTX.emp : ''};
  if (CTX.obj || CTX.emp) {
    document.addEventListener('click', function (e) {
      var a = e.target.closest && e.target.closest('a[href]'); if (!a || a.hasAttribute('download')) return;
      var h = a.getAttribute('href'), n = withCtx(h); if (n !== h) a.setAttribute('href', n);
    }, true);
  }

  /* ---------- Формы: чтение, заполнение, проверка ---------- */
  function labelOf(el) { var l = el.closest('label'); return l ? l.textContent.trim() : el.value; }
  function collect(form) {
    var f = {}, t = {};
    Array.prototype.forEach.call(form.elements, function (el) {
      var n = el.name;
      if (!n || n === 'csrfmiddlewaretoken' || /^_draft_/.test(n) || /^(file|submit|button|reset)$/.test(el.type)) return;
      if (el.type === 'checkbox') {
        if (form.querySelectorAll('input[type=checkbox][name="' + n + '"]').length > 1) {
          f[n] = f[n] || []; t[n] = t[n] || [];
          if (el.checked) { f[n].push(el.value); t[n].push(labelOf(el)); }
        } else { f[n] = el.checked; t[n] = el.checked ? 'да' : 'нет'; }
      } else if (el.type === 'radio') {
        if (el.checked) { f[n] = el.value; t[n] = labelOf(el); } else if (!(n in f)) { f[n] = ''; t[n] = ''; }
      } else if (el.tagName === 'SELECT') {
        var sel = Array.prototype.filter.call(el.options, function (o) { return o.selected; });
        if (el.multiple) { f[n] = sel.map(function (o) { return o.value; }); t[n] = sel.map(function (o) { return o.text.trim(); }); }
        else { f[n] = el.value; t[n] = sel[0] && el.value ? sel[0].text.trim() : ''; }
      } else { f[n] = el.value; t[n] = el.value; }
    });
    Object.keys(t).forEach(function (n) { if (Array.isArray(t[n])) t[n] = t[n].join(', '); });
    return {f: f, t: t};
  }
  function fill(form, f) {
    Object.keys(f || {}).forEach(function (n) {
      var v = f[n];
      $$('[name="' + n + '"]', form).forEach(function (el) {
        if (el.type === 'file' || el.type === 'hidden' && n === 'action') return;
        if (el.type === 'checkbox') el.checked = Array.isArray(v) ? v.indexOf(el.value) >= 0 : !!v;
        else if (el.type === 'radio') el.checked = el.value === v;
        else if (el.tagName === 'SELECT' && el.multiple) Array.prototype.forEach.call(el.options, function (o) { o.selected = (v || []).indexOf(o.value) >= 0; });
        else el.value = v == null ? '' : v;
      });
    });
  }
  function readFiles(form) {
    var jobs = [];
    $$('input[type=file]', form).forEach(function (el) {
      if (el.files && el.files.length) jobs.push(storeFile(el.files[0]).then(function (m) { return [el.name, m]; }));
    });
    return Promise.all(jobs).then(function (list) { var o = {}; list.forEach(function (p) { o[p[0]] = p[1]; }); return o; });
  }
  function check(form, had, light) {
    $$('.err.pb-ss', form).forEach(function (e) { e.remove(); });
    var bad = [];
    Array.prototype.forEach.call(form.elements, function (el) {
      if (light && !/^(name|title|full_name)$/.test(el.name)) return;  // «Сохранить черновик» — нужно только название
      var req = el.required || (function () { var f = el.closest('.field'); return f && $('.req', f) && el.name && !/^(hidden|checkbox)$/.test(el.type); })();
      if (!req || el.disabled || !el.name || el.type === 'hidden') return;
      var alt = form.elements['new_' + el.name]; if (alt && alt.value && String(alt.value).trim()) return;  // «или новый заказчик»
      var f = el.closest('.field'); if (f && f.offsetParent === null && f.style.display === 'none') return;
      var empty = el.type === 'checkbox' ? false : el.type === 'file' ? !$$('input[type=file]', form).some(function (x) { return x.name === el.name && x.files && x.files.length; }) && !(had || {})[el.name] :
        el.type === 'radio' ? !form.querySelector('[name="' + el.name + '"]:checked') : !String(el.value).trim();
      if (!empty || bad.indexOf(el.name) >= 0) return;
      bad.push(el.name);
      var box = f || el.parentNode, e = document.createElement('div');
      e.className = 'err pb-ss'; e.textContent = 'Обязательное поле.'; box.appendChild(e);
    });
    if (bad.length) { var first = form.querySelector('.err.pb-ss'); (first.closest('.field') || first).scrollIntoView({behavior: 'smooth', block: 'center'}); }
    return !bad.length;
  }

  /* ---------- Какая форма что создаёт ---------- */
  function typeOf(k) {
    var m;
    if (k === 'objects/new/') return {type: 'object'};
    if ((m = /\/staff\/(\d+|local)\/upload\/([\w-]+)\/$/.exec(k))) return {type: 'empdoc', kind: m[2]};
    if ((m = /\/staff\/(\d+|local)\/create\/([\w-]+)\/$/.exec(k))) return {type: 'empdoc', kind: m[2], gen: true};
    if ((m = /\/safety\/upload\/([\w-]+)\/$/.exec(k))) return {type: 'safetydoc', kind: m[1]};
    if ((m = /^objects\/(\d+|local)\/new\/([\w-]+)\/$/.exec(k))) return {type: m[2]};
    if ((m = /^(.*\/)new\/$/.exec(k))) return {type: m[1].replace(/\/$/, '').replace(/\//g, '-')};
    return null;
  }
  var TYPE_NAME = {object: 'Объект', employee: 'Сотрудник', empdoc: 'Документ сотрудника', safetydoc: 'Документ ОТ и ТБ',
    task: 'Задача', purchase: 'Заявка', report: 'Отчёт', remark: 'Замечание', doc: 'Документ', photo: 'Фото',
    work: 'Объём работ', output: 'Выработка', payment: 'Платёж', expense: 'Расход', movement: 'Движение материалов',
    transport: 'Техника', safety: 'Охрана труда', 'company-accounts': 'Банковский счёт', 'company-docs': 'Документ компании',
    'company-structure': 'Подразделение', 'company-staff': 'Сотрудник компании', 'company-schedule': 'Штатная единица',
    'finance-cash': 'Операция'};
  var OBJ_ST = {planned: 'Черновик', preparing: 'Подготовка', in_progress: 'Активный', paused: 'Приостановлен',
    finishing: 'Завершение', acceptance: 'Приёмка', done: 'Закрыт', archive: 'Архив'};
  function titleOf(r) {
    var f = r.f || {};
    return f.title || f.name || f.full_name || f.subject || f.description && String(f.description).slice(0, 80) || r.label || TYPE_NAME[r.type] || 'Запись';
  }
  function recs(filter) {
    return Object.keys(S.recs).map(function (id) { return S.recs[id]; }).filter(filter || function () { return true; })
      .sort(function (a, b) { return b.created - a.created; });
  }
  function objPrefix(k) { var m = /^objects\/(\d+|local)\//.exec(k || ''); return m ? m[0] : ''; }
  // Где открыть запись: у объекта и сотрудника — своя карточка, у остальных — форма с сохранёнными полями
  function cardOf(r) {
    if (r.type === 'object') return link('objects/local/', {obj: r.id});
    if (r.type === 'employee') { var p = objPrefix(r.form); return link(p + 'staff/local/', {obj: r.ctx && r.ctx.obj, emp: r.id}); }
    return editOf(r);
  }
  function editOf(r) {
    if (r.type === 'object') return link('objects/local/edit/', {obj: r.id});
    if (r.type === 'employee') { var p = objPrefix(r.form); return link(p + 'staff/local/edit/', {obj: r.ctx && r.ctx.obj, emp: r.id}); }
    return link(r.form, r.ctx, {local: r.id});
  }
  function editTarget() {
    if (HP.local && S.recs[HP.local]) return S.recs[HP.local];
    if (here === 'objects/local/edit/' && CTX.obj) return S.recs[CTX.obj] || null;
    if (/staff\/local\/edit\/$/.test(here) && CTX.emp) return S.recs[CTX.emp] || null;
    return null;
  }
  function backOf(form) {
    var a = $('a.back') || $('.form-actions a[href]', form) || $('a[data-leave]', form);
    var k = a ? linkKey(a.getAttribute('href')) : null;
    return k !== null ? k : here.replace(/[^/]+\/$/, '');
  }
  function editKey() { return here + hashOf(ctxFor(here)); }

  /* ---------- Сохранение формы ---------- */
  function saveRecord(form, extra) {
    var data = collect(form), target = editTarget(), ty = typeOf(here);
    return readFiles(form).then(function (files) {
      var r;
      if (target) {
        r = target; r.f = Object.assign({}, r.f, data.f); r.t = Object.assign({}, r.t, data.t); r.updated = Date.now();
        Object.keys(files).forEach(function (n) { if (r.files[n]) delFile(r.files[n].fid); r.files[n] = files[n]; });
        r.events.push({text: 'Изменено', at: now()});
      } else if (ty) {
        var id = 'L' + (++S.seq), h1 = $('main h1');
        r = S.recs[id] = {id: id, type: ty.type, kind: ty.kind || '', form: here, ctx: ctxFor(here), list: backOf(form),
          label: h1 ? h1.textContent.trim() : '', f: data.f, t: data.t, files: files, created: Date.now(), updated: Date.now(),
          events: [{text: 'Создано на сайте по ссылке', at: now()}]};
        if (ty.type === 'object' && !r.f.status) r.f.status = 'planned';
      } else {
        var k = editKey(), e = S.edits[k] || {orig: ORIG[form.dataset.ssIdx], files: {}};
        e.f = data.f; e.t = data.t; e.updated = Date.now();
        Object.keys(files).forEach(function (n) { e.files[n] = files[n]; });
        S.edits[k] = e; r = e;
      }
      if (extra) extra(r);
      return save() ? r : null;
    });
  }

  var ORIG = [];
  function actionKey(form) {
    var a = form.getAttribute('action');
    return a ? linkKey(a) : here;
  }
  function skip(form) {
    return form.id === 'stTplForm' || form.hasAttribute('data-sf-upload') || form.hasAttribute('data-sf-statusform') ||
      /logout\/$/.test(form.getAttribute('action') || '') || form.closest('.umenu, .appbar');
  }

  // Обычные формы записи (создание и правка)
  $$('main form[method=post]').forEach(function (form, i) {
    if (skip(form) || actionKey(form) !== here) return;
    form.dataset.ssIdx = i;
    ORIG[i] = collect(form);
    if (form.hasAttribute('data-local')) { blankForm(form); return; }
    var target = editTarget(), e = S.edits[editKey()];
    if (target) { fill(form, target.f); filesNote(form, target.files); recordBar(form, target); }
    else if (e && !typeOf(here)) { if (e.orig) ORIG[i] = e.orig; fill(form, e.f); filesNote(form, e.files); }
    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      var tg = editTarget(), had = (tg && tg.files) || (e && e.files) || {};
      var sub = ev.submitter, act = sub && sub.name === 'action' ? sub.value : '';
      if (!check(form, had, sub && sub.formNoValidate)) return;
      saveRecord(form, function (r) { if (act === 'draft' && r.type === 'object') r.f.status = 'planned'; }).then(function (r) {
        if (!r) return;
        if (r.type && !tg) {
          var open = act === 'create_open' || r.type === 'employee';
          go(open ? cardOf(r) : link(r.list, r.ctx), 'Сохранено в этом браузере: «' + titleOf(r) + '».');
        } else if (r.type) go(r.type === 'object' || r.type === 'employee' ? cardOf(r) : link(r.list, r.ctx), 'Изменения сохранены.');
        else go(link(backOf(form), ctxFor(backOf(form))), 'Изменения сохранены.');
      });
    });
  });

  // Приказ и договор сотрудника на бланке: blank.js показывает документ, мы сохраняем его в карточку
  function blankForm(form) {
    var target = editTarget();
    if (target) { fill(form, target.f); recordBar(form, target); }
    form.addEventListener('submit', function () {
      setTimeout(function () {
        if (!String((form.elements.title || {}).value || '').trim() && !String((form.elements.body || {}).value || '').trim()) return;
        var number = window.PBBlank && PBBlank.data ? PBBlank.data().number : '';
        saveRecord(form, function (r) { if (number && !r.number) r.number = number; }).then(function (r) {
          if (!r) return;
          if (!editTarget()) history.replaceState(null, '', hashOf(CTX, {local: r.id}));
          toast('Сохранено в этом браузере и добавлено в карточку сотрудника. Ниже — готовый документ.');
        });
      }, 0);
    });
  }
  function filesNote(form, files) {
    Object.keys(files || {}).forEach(function (n) {
      var el = form.querySelector('input[type=file][name="' + n + '"]'), x = files[n]; if (!el || !x) return;
      el.required = false;
      var box = el.closest('.field') || el.parentNode, d = document.createElement('div');
      d.className = 'help pb-ss-file';
      d.innerHTML = 'Сохранён файл: ' + fileLinks(x, x.name) + (isImg(x) ? '<br><img data-pbimg="' + esc(x.fid) + '" alt="" style="max-width:220px;max-height:120px;margin-top:6px;background:#fff;border:1px solid var(--line);border-radius:8px">' : '') + '<br>Чтобы заменить — выберите новый.';
      box.appendChild(d);
    });
  }
  function recordBar(form, r) {
    var d = document.createElement('div'); d.className = 'demo-note';
    d.innerHTML = '<span>Запись сохранена в этом браузере ' + esc(fdate(new Date(r.created).toISOString())) + '. Измените поля и нажмите «Сохранить» — правки останутся после перезагрузки.</span> <button type="button" class="linkbtn" data-ssdel="' + r.id + '">Удалить запись</button>';
    form.parentNode.insertBefore(d, form);
  }

  /* ---------- Действия: выполнить задачу, перенести срок, статус объекта, приёмка… ---------- */
  var ACT_DONE = {pause: 'Объект приостановлен', resume: 'Объект возобновлён', archive: 'Объект отправлен в архив',
    reopen: 'Объект открыт повторно', close: 'Объект закрыт', activate: 'Объект переведён в работу'};
  document.addEventListener('submit', function (e) {
    var form = e.target;
    if ((form.getAttribute('method') || '').toLowerCase() !== 'post') return;
    if (/logout\/$/.test(form.getAttribute('action') || '')) { e.preventDefault(); toast('На сайте по ссылке вход и выход не нужны.'); return; }
    if (e.defaultPrevented || skip(form) || form.hasAttribute('data-local')) return;
    var ak = actionKey(form);
    if (ak === null || ak === here) return;
    e.preventDefault();
    var data = collect(form), sub = e.submitter, label = sub ? (sub.getAttribute('title') || sub.textContent || '').trim() : '';
    if (sub && sub.name) { data.f[sub.name] = sub.value; data.t[sub.name] = label; }
    readFiles(form).then(function (files) {
      var c = ctxFor(ak), k = ak + hashOf(c), msg = 'Сохранено в этом браузере.';
      var m = /status\/$/.test(ak) ? (data.f.action || '') : '';
      if (m && c.obj && S.recs[c.obj]) {  // новый объект из браузера — меняем статус прямо в записи
        var r = S.recs[c.obj], st = r.f.status;
        r.f.status = m === 'pause' ? 'paused' : m === 'resume' ? (r.f.before_pause || 'in_progress') : m === 'archive' ? 'archive' :
          m === 'reopen' ? 'finishing' : m === 'close' ? 'done' : m === 'activate' ? 'in_progress' : st;
        if (m === 'pause') r.f.before_pause = st;
        r.t.status = OBJ_ST[r.f.status]; r.events.push({text: ACT_DONE[m] || m, reason: data.f.reason || '', at: now()});
      } else {
        (S.acts[k] = S.acts[k] || []).push({f: data.f, t: data.t, label: label, files: files, at: now(), page: here});
      }
      if (m) msg = (ACT_DONE[m] || 'Статус изменён') + ' — сохранено в этом браузере.';
      else if (/^tasks\/\d+\/done\/$/.test(ak)) msg = 'Задача отмечена выполненной — сохранено в этом браузере.';
      else if (/postpone\/$/.test(ak)) msg = 'Срок перенесён — сохранено в этом браузере.';
      if (save()) go(location.href, msg);
    });
  });
  function applyActs() {
    Object.keys(S.acts).forEach(function (k) {
      var list = S.acts[k], ak = k.split('#')[0], last = list[list.length - 1], m;
      if ((m = /^tasks\/(\d+)\/done\/$/.exec(ak))) {
        $$('form.tick').forEach(function (f) { if (actionKey(f) === ak) { var li = f.closest('li, tr'); if (li) li.remove(); } });
        return;
      }
      if ((m = /^tasks\/(\d+)\/postpone\/$/.exec(ak))) {
        $$('form').forEach(function (f) {
          if (actionKey(f) !== ak) return;
          var li = f.closest('li.task'), td = li && $('.td', li);
          if (td) { td.classList.remove('bad'); td.textContent = fdate(last.f.due_date).slice(0, 5); li.classList.remove('late'); td.title = 'Срок перенесён: ' + (last.f.reason || ''); }
        });
        return;
      }
      if ((m = /^objects\/(\d+)\/status\/$/.exec(ak))) { objStatus(m[1], list); return; }
      var subj = ak.replace(/[^/]+\/$/, '');
      if (here === subj) actsNote(list);
    });
  }
  function objStatus(pk, list) {
    var st = null;
    list.forEach(function (a) {
      var code = a.f.action;
      st = code === 'pause' ? 'paused' : code === 'resume' ? 'in_progress' : code === 'archive' ? 'archive' : code === 'reopen' ? 'finishing' :
        code === 'close' ? 'done' : code === 'activate' ? 'in_progress' : st;
    });
    if (!st) return;
    objBadge(pk, st);
    if (here.indexOf('objects/' + pk + '/') === 0) actsNote(list, 'Статус объекта');
  }
  function objBadge(pk, st) {
    var mine = here.indexOf('objects/' + pk + '/') === 0;
    $$(mine ? '.obhead .badge' : '[data-id="' + pk + '"] .badge').forEach(function (b) { b.className = 'badge ' + st; b.textContent = OBJ_ST[st]; });
    $$('[data-id="' + pk + '"]').forEach(function (el) { el.dataset.st = st; el.dataset.group = /^(preparing|in_progress|finishing|acceptance|paused)$/.test(st) ? 'working' : st; });
  }
  function actsNote(list, head) {
    var main = $('main'); if (!main) return;
    var box = document.createElement('section'); box.className = 'card flat pb-ss-panel';
    box.innerHTML = '<header><h3>' + esc(head || 'Действия') + ' — сохранено в этом браузере</h3><span class="muted">' + list.length + '</span></header><ul class="doclist">' +
      list.slice().reverse().map(function (a) {
        var what = ACT_DONE[a.f.action] || a.label || a.t.status || a.t.action || 'Действие';
        var why = a.f.reason || a.f.comment || a.f.note || '';
        return '<li><div class="dt"><b>' + esc(what) + '</b><small>' + esc(a.at) + (why ? ' · ' + esc(why) : '') + '</small>' +
          Object.keys(a.files || {}).map(function (n) { return ' ' + fileLinks(a.files[n], a.files[n].name); }).join('') + '</div></li>';
      }).join('') + '</ul>';
    place(box);
  }

  /* ---------- Показ сохранённого ---------- */
  function fileLinks(meta, text) {
    if (!meta) return '';
    var ext = extOf(meta);
    return '<a class="btn-dl" href="#" data-pbfile="' + esc(meta.fid) + '" data-preview data-ext="' + esc(ext) + '" data-name="' + esc(meta.name) + '">' + esc(text || 'Просмотр') + '</a>' +
      ' <a class="btn-dl" href="#" data-pbfile="' + esc(meta.fid) + '" download="' + esc(meta.name) + '">Скачать</a>';
  }
  function allFiles() {
    var o = {};
    recs().forEach(function (r) { Object.keys(r.files || {}).forEach(function (n) { o[r.files[n].fid] = r.files[n]; }); });
    Object.keys(S.edits).forEach(function (k) { Object.keys(S.edits[k].files || {}).forEach(function (n) { var x = S.edits[k].files[n]; o[x.fid] = x; }); });
    Object.keys(S.acts).forEach(function (k) { S.acts[k].forEach(function (a) { Object.keys(a.files || {}).forEach(function (n) { o[a.files[n].fid] = a.files[n]; }); }); });
    return o;
  }
  function hydrate() {
    var metas = allFiles();
    $$('[data-pbfile], [data-pbimg]').forEach(function (el) {
      var fid = el.getAttribute('data-pbfile') || el.getAttribute('data-pbimg'), meta = metas[fid];
      fileUrl(meta).then(function (u) {
        if (!u) { if (el.tagName === 'A') { el.removeAttribute('href'); el.title = 'Файл не найден в этом браузере'; } return; }
        if (el.tagName === 'IMG') el.src = u; else el.href = u;
      });
    });
  }
  function place(box) {
    var anchor = $('.tabhead') || $('.dh') || $('.page-head') || $('.st-head') || $('.ch');
    if (anchor) anchor.parentNode.insertBefore(box, anchor.nextSibling);
    else { var main = $('main'); main.insertBefore(box, $('.toast', main) ? $('.toast', main).nextSibling : main.firstChild); }
  }
  function mineHere(r) { return r.list === here && sameCtx(r.ctx && ctxFor(here, r.ctx), ctxFor(here)); }
  var shown = {};
  function delBtn(r, cls) { return '<button type="button" class="' + (cls || 'btn-dl') + '" data-ssdel="' + r.id + '">Удалить</button>'; }

  // Объекты: плитка и строка таблицы
  function objectTiles() {
    if (here !== 'objects/') return;
    var tiles = $('#obTiles'), tb = $('#obTable tbody');
    recs(function (r) { return r.type === 'object'; }).forEach(function (r) {
      shown[r.id] = 1;
      var f = r.f, st = f.status || 'planned', grp = /^(preparing|in_progress|finishing|acceptance|paused)$/.test(st) ? 'working' : st, href = cardOf(r);
      var photo = r.files.photo, q = [f.name, f.code, r.t.client, f.city, f.address, r.t.general_contractor].join(' ').toLowerCase();
      var attrs = ' data-id="' + r.id + '" data-group="' + grp + '" data-st="' + st + '" data-manager="' + esc(f.manager || '') + '" data-client="' + esc(f.client || '') + '" data-city="' + esc(f.city || '') + '" data-kind="' + esc(f.kind || '') + '" data-start="' + esc(f.start_date || '') + '" data-end="' + esc(f.end_date || '') + '" data-q="' + esc(q) + '"';
      var img = photo && isImg(photo) ? '<img data-pbimg="' + esc(photo.fid) + '" alt="">' : '<img src="' + url('static/img/objects/' + (1 + (+r.id.slice(1)) % 4) + '.svg') + '" alt="">';
      if (tiles) tiles.insertAdjacentHTML('afterbegin', '<a class="ob-tile" href="' + href + '"' + attrs + '><span class="ob-tile-img">' + img + '<span class="badge ' + st + '">' + esc(OBJ_ST[st] || st) + '</span></span>' +
        '<span class="ob-tile-body"><b class="ob-tile-name">' + esc(f.name || 'Новый объект') + '</b><small>' + esc([f.code, f.city].filter(Boolean).join(' · ')) + (f.code || f.city ? ' · ' : '') + 'в этом браузере</small></span></a>');
      if (tb) tb.insertAdjacentHTML('afterbegin', '<tr' + attrs + '><td data-label="Объект"><a class="on ob-name" href="' + href + '">' + img + '<div><b>' + esc(f.name) + '</b><small>' + (f.code ? '<b class="code">' + esc(f.code) + '</b> · ' : '') + esc(r.t.kind || 'тип не указан') + (f.city ? ' · ' + esc(f.city) : '') + '</small><small class="cl">' + esc(r.t.client || 'заказчик не указан') + '</small></div></a></td>' +
        '<td data-label="Ответственные">' + esc(r.t.manager || '—') + '</td><td data-label="Статус и сроки" class="dates"><div><span class="badge ' + st + '">' + esc(OBJ_ST[st] || st) + '</span><span class="block ob-dt">' + esc(fdate(f.start_date) || '…') + ' – ' + esc(fdate(f.end_date) || '…') + '</span></div></td>' +
        '<td data-label="Готовность"><span class="muted small">нет объёмов</span></td><td data-label="Бюджет / факт" class="r ob-money"><div>' + (f.budget ? '<b>' + esc(f.budget) + ' ₸</b>' : '<span class="muted small">бюджет не задан</span>') + '</div></td>' +
        '<td data-label="Задачи"><div class="tags"><span>в этом браузере</span></div></td><td class="r ob-act"><a class="rowedit" href="' + editOf(r) + '" title="Изменить">✎</a> ' + delBtn(r, 'rowedit') + '</td></tr>');
      var empty = $('#obList > .empty-s:not(#obNone)'); if (empty) empty.remove();
    });
    // счётчики на чипах статуса
    $$('.fchip[data-status]').forEach(function (b) {
      var s = b.dataset.status, n = recs(function (r) { return r.type === 'object' && (s === 'all' || (s === 'working' ? /^(preparing|in_progress|finishing|acceptance|paused)$/.test(r.f.status) : r.f.status === s)); }).length;
      var sp = $('span', b); if (sp && n) sp.textContent = (+sp.textContent || 0) + n;
    });
  }
  // Сотрудники объекта: строки таблицы
  function employeeRows() {
    if (!/^objects\/(\d+|local)\/staff\/$/.test(here)) return;
    var mine = recs(function (r) { return r.type === 'employee' && mineHere(r); });
    if (!mine.length) return;
    var sec = $('main .obbody section.card'), tb = sec && $('.st-table tbody', sec);
    if (!tb && sec) {
      var empty = $('.empty-s', sec); if (empty) empty.remove();
      sec.insertAdjacentHTML('beforeend', '<table class="otable st-table"><thead><tr><th>Сотрудник</th><th>Должность</th><th>Принят</th><th>Документы</th><th></th></tr></thead><tbody></tbody></table>');
      tb = $('.st-table tbody', sec);
    }
    if (!tb) return;
    mine.forEach(function (r) {
      shown[r.id] = 1;
      var f = r.f, href = cardOf(r), n = recs(function (x) { return x.type === 'empdoc' && x.ctx && x.ctx.emp === r.id; }).length + staffDocs('L:' + r.id).length;
      tb.insertAdjacentHTML('afterbegin', '<tr' + (f.status === 'fired' ? ' class="st-off"' : '') + '><td data-label="Сотрудник"><div class="on"><span class="av">' + esc((f.full_name || '?').charAt(0)) + '</span><div><a class="doclink" href="' + href + '">' + esc(f.full_name) + '</a><small class="muted block">' + esc(f.status === 'fired' ? 'уволен' : f.phone || '') + (f.phone || f.status === 'fired' ? ' · ' : '') + 'в этом браузере</small></div></div></td>' +
        '<td data-label="Должность">' + esc(f.position || '—') + '</td><td data-label="Принят" class="nowrap">' + esc(fdate(f.hired_at) || '—') + '</td>' +
        '<td data-label="Документы"><small class="muted">' + (n ? 'документов: ' + n : 'документов пока нет — откройте карточку') + '</small></td>' +
        '<td class="r"><a class="btn-dl" href="' + href + '">Открыть</a> ' + delBtn(r) + '</td></tr>');
    });
    var h = $('header .muted', sec); if (h) h.textContent = $$('tbody tr', sec).length;
  }
  function staffDocs(emp) { try { return (JSON.parse(localStorage.getItem('pb:staffdocs:v1') || '{}') || {})[emp] || []; } catch (e) { return []; } }
  // Карточка сотрудника: загруженные документы — в своих ячейках комплекта
  function employeeDocs() {
    if (!/^objects\/(\d+|local)\/staff\/(\d+|local)\/$/.test(here)) return;
    recs(function (r) { return r.type === 'empdoc' && mineHere(r); }).forEach(function (r) {
      var box = $('[data-st-local="' + r.kind + '"]'); if (!box) return;
      shown[r.id] = 1;
      var f = r.f, file = r.files.file || r.files[Object.keys(r.files)[0]], card = box.closest('.st-slot');
      var thumb = file && isImg(file) ? '<a class="st-thumb" href="#" data-pbfile="' + esc(file.fid) + '" data-preview data-ext="' + esc(extOf(file)) + '" data-name="' + esc(titleOf(r)) + '"><img data-pbimg="' + esc(file.fid) + '" alt=""></a>'
        : '<span class="st-thumb st-ext">' + esc(file ? extOf(file).toUpperCase() : (r.number ? 'PDF' : '—')) + '</span>';
      var el = document.createElement('div'); el.className = 'st-doc';
      el.innerHTML = thumb + '<div class="st-doc-b"><b>' + esc(f.title || r.label || 'Документ') + '</b>' +
        '<small class="muted block">от ' + esc(fdate(f.doc_date || new Date(r.created).toISOString())) + (f.valid_until ? ' · до ' + esc(fdate(f.valid_until)) : '') + '</small>' +
        '<small class="block">' + (r.number ? 'Рег. № <b>' + esc(r.number) + '</b> · ' : '') + 'сохранён в этом браузере (сайт по ссылке)</small>' +
        '<div class="st-doc-a">' + (file ? fileLinks(file, 'Просмотр') : '') + '<a class="btn-dl" href="' + editOf(r) + '">' + (r.type === 'empdoc' && /create\//.test(r.form) ? 'Открыть, PDF / Word' : 'Изменить') + '</a>' + delBtn(r) + '</div></div>';
      box.appendChild(el);
      if (card) { card.classList.add('has'); card.classList.remove('need'); var chip = $('header .st-chip', card); if (chip) { chip.className = 'st-chip ok'; chip.textContent = '✓ есть'; } }
    });
  }
  // Охрана труда: документы объекта в строках чек-листа
  function safetyDocs() {
    if (!/^objects\/(\d+|local)\/safety\/$/.test(here)) return;
    recs(function (r) { return r.type === 'safetydoc' && mineHere(r); }).forEach(function (r) {
      var row = null;
      $$('.sf-table tbody tr').forEach(function (tr) { var a = $('a.btn-dl', tr); if (a && linkKey(a.getAttribute('href')) === r.form) row = tr; });
      if (!row) return;
      shown[r.id] = 1;
      var cell = row.children[1], f = r.f, file = r.files.file;
      var none = $('span.muted', cell); if (none && cell.children.length === 1) none.remove();
      cell.insertAdjacentHTML('beforeend', '<div class="sf-doc"><b>' + esc(f.title || r.label) + '</b><small class="muted"> · от ' + esc(fdate(f.doc_date || today())) + (f.valid_until ? ' · до ' + esc(fdate(f.valid_until)) : '') + ' · в этом браузере</small> ' +
        (file ? fileLinks(file, 'Просмотр') : '') + ' <a class="btn-dl" href="' + editOf(r) + '">Изменить</a> ' + delBtn(r) + '</div>');
      var chip = $('td .st-chip', row); if (chip) { chip.className = 'st-chip ok'; chip.textContent = '✓ есть'; }
    });
  }
  // Любая другая форма: записи — карточкой на странице, куда ведёт «Назад»
  function genericPanel() {
    var mine = recs(function (r) { return !shown[r.id] && mineHere(r); });
    if (!mine.length) return;
    var box = document.createElement('section'); box.className = 'card flat pb-ss-panel';
    box.innerHTML = '<header><h3>Сохранено в этом браузере</h3><span class="muted">' + mine.length + '</span></header><ul class="doclist">' +
      mine.map(function (r) {
        var t = r.t || {}, bits = Object.keys(t).filter(function (n) { return t[n] && !/^(title|name|full_name|subject|status|action|change_reason|construction_object)$/.test(n) && String(t[n]).length < 80 && !/^(да|нет)$/.test(t[n]); }).slice(0, 3).map(function (n) { return t[n]; });
        var files = Object.keys(r.files || {}).map(function (n) { return fileLinks(r.files[n], r.files[n].name); }).join(' ');
        return '<li><div class="dt"><a class="doclink" href="' + cardOf(r) + '">' + esc(titleOf(r)) + '</a><small>' + esc(TYPE_NAME[r.type] || r.label || 'Запись') + (t.status ? ' · ' + esc(t.status) : '') +
          (bits.length ? ' · ' + esc(bits.join(' · ')) : '') + ' · ' + esc(fdate(new Date(r.updated).toISOString())) + '</small>' + (files ? '<div class="st-doc-a">' + files + '</div>' : '') + '</div>' +
          '<span class="nowrap"><a class="btn-dl" href="' + editOf(r) + '">Изменить</a> ' + delBtn(r) + '</span></li>';
      }).join('') + '</ul>';
    place(box);
  }

  /* ---------- Правки существующих записей — в списках и карточках ---------- */
  function replaceText(scope, pairs, exact, inForms) {
    if (!pairs.length || !scope) return;
    var w = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT), n, list = [];
    while ((n = w.nextNode())) list.push(n);
    list.forEach(function (node) {
      if (node.parentNode.closest(inForms ? 'script, textarea' : 'form, script, textarea')) return;
      var s = node.nodeValue;
      pairs.forEach(function (p) {
        if (exact) { if (s.trim() === p[0]) s = s.replace(p[0], p[1]); }
        else if (s.indexOf(p[0]) >= 0) s = s.split(p[0]).join(p[1]);
      });
      if (s !== node.nodeValue) node.nodeValue = s;
    });
  }
  function applyEdits() {
    var main = $('main');
    Object.keys(S.edits).forEach(function (k) {
      var e = S.edits[k], path = k.split('#')[0];
      if (k === editKey()) return;
      var subj = path.replace(/edit\/$/, ''), o = (e.orig || {}).t || {}, pairs = [];
      Object.keys(e.t || {}).forEach(function (n) {
        if (n === 'change_reason') return;
        var a = String(o[n] == null ? '' : o[n]), b = String(e.t[n] == null ? '' : e.t[n]);
        if (a.length >= 3 && a !== b && !/^(да|нет)$/.test(a)) pairs.push([a, b]);
      });
      var scopes = [];
      if (here === subj || (here.indexOf(subj) === 0 && subj.split('/').length > 2)) scopes.push(main);
      else $$('a[href]', main).forEach(function (a) {
        var lk = linkKey(a.getAttribute('href')); if (lk !== subj && lk !== path) return;
        var s = a.closest('tr, article, li, .ob-tile, .st-doc, .card') || a; if (scopes.indexOf(s) < 0) scopes.push(s);
      });
      scopes.forEach(function (s) { replaceText(s, pairs); });
      var pn = ['name', 'full_name', 'title'].filter(function (n) { return n in (e.t || {}); })[0];
      var prim = pairs.filter(function (p) { return pn && p[0] === String(o[pn] || ''); });
      if (prim.length) { replaceText(document.body, prim, true); $$('a[data-name]').forEach(function (a) { if (a.dataset.name === prim[0][0]) a.dataset.name = prim[0][1]; }); }
      var m = /^objects\/(\d+)\/edit\/$/.exec(path);
      if (m && e.f.status && OBJ_ST[e.f.status]) objBadge(m[1], e.f.status);
    });
  }

  /* ---------- Карточки нового объекта и нового сотрудника (страницы-заготовки) ---------- */
  var MONTHS_GEN = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
  // склонение ФИО — как objects/stafftemplates.py (decline, decline_short, short_name)
  function female(p) { var mid = (p[2] || '').toLowerCase(), last = (p[0] || '').toLowerCase(); return /(вна|кызы|қызы|гызы)$/.test(mid) || (!mid && /(ова|ева|ина|ына|ская)$/.test(last)); }
  function surname(w, fem, c) {
    var l = w.toLowerCase();
    if (fem) { if (/(ова|ева|ина|ына)$/.test(l)) return w.slice(0, -1) + 'ой'; if (/ская$/.test(l)) return w.slice(0, -2) + 'ой'; return w; }
    if (/(ов|ев|ёв|ин|ын)$/.test(l)) return w + (c === 'gen' ? 'а' : 'у');
    if (/ский$/.test(l)) return w.slice(0, -2) + (c === 'gen' ? 'ого' : 'ому');
    return w;
  }
  function first(w, fem, c) {
    var l = w.toLowerCase(), prev = l.slice(-2, -1);
    if (fem) {
      if (/ия$/.test(l)) return w.slice(0, -1) + 'и';
      if (/я$/.test(l)) return w.slice(0, -1) + (c === 'gen' ? 'и' : 'е');
      if (/а$/.test(l)) return w.slice(0, -1) + (c === 'gen' ? ('гкхжчшщ'.indexOf(prev) >= 0 && prev ? 'и' : 'ы') : 'е');
      return w;
    }
    if (/[йь]$/.test(l)) return w.slice(0, -1) + (c === 'gen' ? 'я' : 'ю');
    if (/[ая]$/.test(l)) return w.slice(0, -1) + (c === 'gen' ? ('гкхжчшщя'.indexOf(prev) >= 0 && prev ? 'и' : 'ы') : 'е');
    if (/[бвгджзклмнпрстфхцчшщ]$/.test(l)) return w + (c === 'gen' ? 'а' : 'у');
    return w;
  }
  function middle(w, fem, c) {
    var l = w.toLowerCase();
    if (/(улы|ұлы|кызы|қызы|оглы|гызы)$/.test(l)) return w;
    if (fem && /вна$/.test(l)) return w.slice(0, -1) + (c === 'gen' ? 'ы' : 'е');
    if (!fem && /ич$/.test(l)) return w + (c === 'gen' ? 'а' : 'у');
    return w;
  }
  function words(s) { return String(s || '').split(/\s+/).filter(Boolean); }
  function decline(full, c) { var p = words(full); if (!p.length) return ''; var fem = female(p), out = [surname(p[0], fem, c)]; if (p[1]) out.push(first(p[1], fem, c)); if (p[2]) out.push(middle(p[2], fem, c)); return out.concat(p.slice(3)).join(' '); }
  function shortName(full) { var p = words(full); return p.length ? p[0] + (p.length > 1 ? ' ' + p.slice(1, 3).map(function (x) { return x[0] + '.'; }).join(' ') : '') : ''; }
  function declineShort(full, c) { var p = words(full); return p.length ? surname(p[0], female(p), c) + (p.length > 1 ? ' ' + p.slice(1, 3).map(function (x) { return x[0] + '.'; }).join(' ') : '') : ''; }

  var EMP_TOK = 'Zzов Zzон Zzич';
  function empPairs(r) {
    var f = r.f, fio = f.full_name || '', p = words(fio), hired = f.hired_at || '';
    return [[decline(EMP_TOK, 'gen'), decline(fio, 'gen')], [decline(EMP_TOK, 'dat'), decline(fio, 'dat')],
      [declineShort(EMP_TOK, 'dat'), declineShort(fio, 'dat')], [shortName(EMP_TOK), shortName(fio)], [EMP_TOK, fio],
      ['Zzов', p[0] || ''], ['Zzон', p[1] || ''], ['Zzич', p.slice(2).join(' ')],
      ['Zzиин', f.iin || ''], ['Zzдолжность', f.position || ''], ['Zzтел', f.phone || ''], ['Zzжильё', f.address || ''], ['Zzпримечание', f.note || ''],
      ['1901-01-01', hired || today()], ['01.01.1901', fdate(hired || today())],
      ['«01» января 1901 г.', (function (d) { var m = /^(\d{4})-(\d\d)-(\d\d)/.exec(d); return m ? '«' + m[3] + '» ' + MONTHS_GEN[+m[2] - 1] + ' ' + m[1] + ' г.' : ''; })(hired || today())]];
  }
  function objPairs(r) {
    var f = r.f;
    return [['Zzобъект', f.name || 'Новый объект'], ['ZZ-000', f.code || ''], ['Zzадрес', f.address || '']];
  }
  function swapAll(pairs) {
    pairs = pairs.filter(function (p) { return p[0] !== p[1]; });
    var main = document.body;
    replaceText(main, pairs, false, true);
    $$('input, textarea').forEach(function (el) {
      if (el.type === 'file' || el.type === 'hidden' && el.name === 'csrfmiddlewaretoken') return;
      var v = el.value, s = v; pairs.forEach(function (p) { if (s.indexOf(p[0]) >= 0) s = s.split(p[0]).join(p[1]); });
      if (s !== v) { el.value = s; if (el.tagName === 'TEXTAREA') el.textContent = s; }
      if (el.defaultValue && el.defaultValue !== s && el.tagName === 'INPUT') { var d = el.defaultValue, t = d; pairs.forEach(function (p) { t = t.split(p[0]).join(p[1]); }); el.defaultValue = t; }
    });
    $$('option').forEach(function (o) { var s = o.text, t = s; pairs.forEach(function (p) { t = t.split(p[0]).join(p[1]); }); if (t !== s) o.text = t; });
    $$('[data-name]').forEach(function (a) { var s = a.dataset.name, t = s; pairs.forEach(function (p) { t = t.split(p[0]).join(p[1]); }); if (t !== s) a.dataset.name = t; });
    $$('script[type="application/json"]').forEach(function (sc) {
      var x; try { x = JSON.parse(sc.textContent); } catch (e) { return; }
      var y = (function walk(v) {
        if (typeof v === 'string') { pairs.forEach(function (p) { v = v.split(p[0]).join(p[1]); }); return v; }
        if (Array.isArray(v)) return v.map(walk);
        if (v && typeof v === 'object') { var o = {}; Object.keys(v).forEach(function (k) { o[k] = walk(v[k]); }); return o; }
        return v;
      })(x);
      sc.textContent = JSON.stringify(y).replace(/</g, '\\u003c');
    });
    document.title = pairs.reduce(function (s, p) { return s.split(p[0]).join(p[1]); }, document.title);
  }
  function localPages() {
    var pairs = [];
    if (/^objects\/local\//.test(here)) {
      var o = S.recs[CTX.obj];
      if (!o) { missing('Объект не найден в этом браузере. Его можно создать заново в разделе «Объекты».'); return false; }
      pairs = pairs.concat(objPairs(o));
      var st = o.f.status || 'planned';
      $$('.obhead .badge').forEach(function (b) { b.className = 'badge ' + st; b.textContent = OBJ_ST[st] || st; });
      var sub = $('.obhead .sub');
      if (sub) sub.innerHTML = (o.f.code ? '<b class="code">' + esc(o.f.code) + '</b> · ' : '') + esc(o.t.kind || 'Тип не указан') + (o.f.city ? ' · ' + esc(o.f.city) : '') + (o.f.address ? ', ' + esc(o.f.address) : '');
      var meta = $$('.obh-meta dd');
      if (meta[0]) meta[0].textContent = o.t.client || o.f.new_client || '—';
      if (meta[1]) meta[1].textContent = o.t.manager || 'не назначен';
      if (meta[2]) meta[2].textContent = fdate(o.f.end_date) || '—';
      var photo = o.files.photo; if (photo && isImg(photo)) $$('.obh-thumb').forEach(function (im) { im.setAttribute('data-pbimg', photo.fid); });
      $$('.obnote.info').forEach(function (n) { if (st !== 'planned') n.remove(); });
      if (here === 'objects/local/') {
        var note = document.createElement('div'); note.className = 'demo-note';
        note.innerHTML = '<span>Объект сохранён в этом браузере (сайт по ссылке). Вкладки и формы работают, новые записи сохраняются здесь же.</span> <button type="button" class="linkbtn" data-ssdel="' + o.id + '">Удалить объект</button>';
        var head = $('.obhead'); if (head) head.parentNode.insertBefore(note, head);
      }
    } else {
      // карточки обычных объектов: временную заготовку не показываем в списках выбора объекта
      $$('a[data-obj]').forEach(function (a) { if (a.dataset.name === 'Zzобъект') a.remove(); });
      $$('option').forEach(function (op) { if (op.text.indexOf('Zzобъект') >= 0) op.remove(); });
    }
    if (/staff\/local\//.test(here)) {
      var w = S.recs[CTX.emp];
      if (!w) { missing('Сотрудник не найден в этом браузере. Его можно добавить заново во вкладке «Сотрудники» объекта.'); return false; }
      pairs = empPairs(w).concat(pairs);
      var dd = $$('.st-meta dd');
      if (dd[3] && !w.f.hired_at) dd[3].textContent = '—';
      if (dd[4]) dd[4].textContent = +w.f.salary ? w.f.salary + ' ₸' : '—';
      $$('a[href^="tel:"]').forEach(function (a) { a.href = 'tel:' + (w.f.phone || ''); });
      $$('.st-av, .av').forEach(function (a) { if (a.textContent.trim() === 'Z') a.textContent = (w.f.full_name || '?').charAt(0); });
      if (w.f.status === 'fired') { var h1 = $('.st-who h1'); if (h1) h1.insertAdjacentHTML('beforeend', ' <span class="badge paused">Уволен</span>'); }
      if (here.match(/staff\/local\/$/)) {
        var nt = document.createElement('div'); nt.className = 'demo-note';
        nt.innerHTML = '<span>Сотрудник сохранён в этом браузере (сайт по ссылке). Документы, сканы, заявление и приказ сохраняются здесь же.</span> <button type="button" class="linkbtn" data-ssdel="' + w.id + '">Удалить сотрудника</button>';
        var sh = $('.st-head'); if (sh) sh.parentNode.insertBefore(nt, sh);
      }
    }
    if (pairs.length) swapAll(pairs);
    // пустые поля карточки сотрудника — прочерк, как на сервере
    $$('.st-meta dd').forEach(function (d) { if (!d.textContent.trim()) d.textContent = '—'; });
    return true;
  }
  function missing(text) {
    var main = $('main'); if (!main) return;
    main.innerHTML = '<div class="empty-s" style="margin:24px">' + esc(text) + '<br><a class="btn btn-primary" href="' + url('objects/') + '">К объектам</a></div>';
  }

  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-ssdel]'); if (!b) return;
    e.preventDefault();
    var r = S.recs[b.dataset.ssdel]; if (!r || !window.confirm('Удалить «' + titleOf(r) + '» из этого браузера?')) return;
    var gone = [r.id];
    recs(function (x) { return x.ctx && (x.ctx.obj === r.id || x.ctx.emp === r.id); }).forEach(function (x) { gone.push(x.id); });
    gone.forEach(function (id) { Object.keys(S.recs[id].files || {}).forEach(function (n) { delFile(S.recs[id].files[n].fid); }); delete S.recs[id]; });
    var back = r.type === 'employee' ? link(objPrefix(r.form) + 'staff/', r.ctx) : r.type === 'object' ? url('objects/') : link(r.list, r.ctx);
    if (save()) go(back, 'Запись удалена.');
  });

  // Комплект документов сотрудника — с учётом документов, сохранённых в браузере (после stafftpl.js)
  function progress() {
    var bar = $('.st-progress'); if (!bar || !$('.st-slot')) return;
    var m = /(\d+)\s+из\s+(\d+)/.exec(bar.textContent); if (!m) return;
    var total = +m[2], need = $$('.st-slot.need').map(function (s) { return $('header h3', s).textContent.trim(); });
    if (+m[1] === total - need.length) return;
    bar.className = 'st-progress ' + (need.length ? 'warn' : 'ok');
    var ic = bar.querySelector('svg'); bar.innerHTML = '';
    if (ic) bar.appendChild(ic);
    bar.insertAdjacentHTML('beforeend', need.length ? '<span><b>Комплект: ' + (total - need.length) + ' из ' + total + '.</b> Не хватает: ' + esc(need.join(', ')) + '.</span>'
      : '<span><b>Комплект документов полный</b> — все обязательные документы (' + total + ') на месте.</span>');
  }
  window.addEventListener('load', progress);

  if (localPages() === false) return;
  objectTiles(); employeeRows(); employeeDocs(); safetyDocs(); genericPanel();
  applyEdits(); applyActs(); hydrate();
  window.PBSite = {state: function () { return S; }};
})();
