/* Жизненный цикл кадрового документа (заявление, приказ…): печать, подписанная копия, статусы, история.
   На сервере всё делают формы и ссылки страницы (objects/staffflow.py); здесь — только печать с записью в историю.
   На сайте по ссылке (демо) сервера нет: статус, история и загруженный скан хранятся в этом браузере
   (localStorage + IndexedDB) и показываются в карточке документа, в карточке сотрудника и в Едином журнале. */
(function () {
  'use strict';
  var FLOW = 'pb:staffflow:v1', DOCS = 'pb:staffdocs:v1';
  var LABEL = {created: 'Создан', awaiting: 'Ожидает подписи', signed: 'Подписан и загружен',
               registered: 'Зарегистрирован', rejected: 'Отклонён'};
  var TONE = {created: 'gray', awaiting: 'warn', signed: 'blue', registered: 'ok', rejected: 'bad'};
  var KIND = {create: 'Создание', file: 'Файл', download: 'Скачивание', status: 'Смена статуса', register: 'Регистрация'};
  var TRACK = {view: 'Открыл предпросмотр документа', pdf: 'Скачал PDF документа', print: 'Распечатал документ',
               word: 'Скачал документ в Word', jpeg: 'Скачал документ картинкой JPEG'};
  var EXT = ['pdf', 'jpg', 'jpeg', 'png'];
  function $(s, r) { return (r || document).querySelector(s); }
  function $$(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function read(k) { try { return JSON.parse(localStorage.getItem(k) || '{}') || {}; } catch (e) { return {}; } }
  function write(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { return false; } }
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function dt(ts) { var d = new Date(ts); return pad(d.getDate()) + '.' + pad(d.getMonth() + 1) + '.' + d.getFullYear() + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()); }
  function day(ts) { return dt(ts).slice(0, 10); }
  function toast(text) { var m = $('main'); if (!m) return; var t = document.createElement('div'); t.className = 'toast'; t.textContent = text; m.prepend(t); setTimeout(function () { t.remove(); }, 6000); }

  // на карточке документа режим указан в разметке; в карточку сотрудника и журнал файл подключается только в демо
  var root = $('#sfDoc'), demo = root ? root.hasAttribute('data-demo') : true;

  /* ---------- Печать с записью в историю (сервер и демо) ---------- */
  document.addEventListener('click', function (e) {
    var a = e.target.closest('[data-sf-print]'); if (!a) return;
    e.preventDefault();
    var log = a.getAttribute('data-sf-log');
    if (log && window.fetch) fetch(log, {credentials: 'same-origin', redirect: 'manual'}).then(function () {}, function () {});
    var w = window.open(a.href, '_blank');
    if (w) w.addEventListener('load', function () { try { w.print(); } catch (x) { /* печать из окна PDF */ } });
    if (log && !demo) setTimeout(function () { location.reload(); }, 1500);
  });

  if (!demo) return;

  /* ---------- Демо: хранилище ---------- */
  function idb() {
    return new Promise(function (ok, no) {
      if (!window.indexedDB) { no(new Error('no idb')); return; }
      var r = indexedDB.open('pbStaffFlow', 1);
      r.onupgradeneeded = function () { r.result.createObjectStore('files'); };
      r.onsuccess = function () { ok(r.result); }; r.onerror = function () { no(r.error); };
    });
  }
  function putFile(key, blob) { return idb().then(function (db) { return new Promise(function (ok, no) { var t = db.transaction('files', 'readwrite'); t.objectStore('files').put(blob, key); t.oncomplete = function () { ok(); }; t.onerror = function () { no(t.error); }; }); }); }
  function getFile(key) { return idb().then(function (db) { return new Promise(function (ok) { var r = db.transaction('files').objectStore('files').get(key); r.onsuccess = function () { ok(r.result || null); }; r.onerror = function () { ok(null); }; }); }, function () { return null; }); }

  function state(key) { return read(FLOW)[key] || null; }
  function save(key, st) { var all = read(FLOW); all[key] = st; write(FLOW, all); }
  function event(st, kind, text, who, extra) {
    st.history = st.history || [];
    st.history.push(Object.assign({kind: kind, text: text, at: Date.now(), who: who || ''}, extra || {}));
  }
  function setStatus(st, status, who, reason, note) {
    if (st.status === status) return false;
    event(st, 'status', note || 'Статус: «' + LABEL[status] + '»', who, {old: LABEL[st.status] || '', new: LABEL[status], reason: reason || ''});
    st.status = status;
    if (status === 'registered' && !st.regDate) { st.regDate = Date.now(); event(st, 'register', 'Зарегистрирован в Едином журнале, дата регистрации ' + day(st.regDate), who); }
    return true;
  }
  function localRecs() {
    var all = read(DOCS), out = [];
    Object.keys(all).forEach(function (emp) { (all[emp] || []).forEach(function (r) { out.push(Object.assign({emp: emp}, r)); }); });
    return out;
  }
  function chip(el, status) { if (!el || !LABEL[status]) return; el.className = el.className.replace(/\bt-\w+/, '') + ' t-' + TONE[status]; el.textContent = LABEL[status]; }

  /* ---------- Демо: карточка сотрудника и Единый журнал — статусы из браузера ---------- */
  $$('[data-sf-chip]').forEach(function (el) { var st = state(el.getAttribute('data-sf-chip')); if (st) chip(el, st.status); });
  var table = $('#ujTable');
  if (table) {
    $$('tr[data-sf-row]', table).forEach(function (tr) {
      var key = tr.getAttribute('data-sf-row'), st = state(key); if (!st) return;
      tr.setAttribute('data-status', st.status);
      if (st.regDate) $('[data-sf-regdate]', tr).textContent = day(st.regDate);
      if (st.signed) $('[data-sf-signedcell]', tr).innerHTML = '<span class="btn-dl" title="Скан сохранён в этом браузере">✓ ' + esc(st.signed.name) + '</span><small class="block muted">' + esc(dt(st.signed.at)) + '</small>';
    });
    var body = $('tbody', table), empty = $('td[colspan]', body);
    localRecs().forEach(function (r) {
      var st = state('loc:' + r.id) || {status: 'created'};
      if (empty) { empty.parentNode.remove(); empty = null; }
      var tr = document.createElement('tr');
      var ctx = r.ctx ? r.ctx.replace(/^#/, '&') : '', link = r.cardHref ? r.cardHref + 'doc/local/#id=' + r.id + ctx : '#';
      tr.setAttribute('data-kind', r.journal || 'internal'); tr.setAttribute('data-obj', r.objId || '');
      tr.setAttribute('data-year', (r.date || '').slice(0, 4)); tr.setAttribute('data-status', st.status);
      tr.setAttribute('data-q', ((r.number || '') + ' ' + (r.name || '') + ' ' + (r.empName || '')).toLowerCase());
      tr.innerHTML = '<td data-label="Рег. номер" class="nowrap"><a class="df-num" href="' + esc(link) + '">' + esc(r.number || '—') + '</a><small class="block muted">в этом браузере</small></td>' +
        '<td data-label="Дата создания" class="nowrap">' + esc(day(r.created || Date.now())) + '</td>' +
        '<td data-label="Дата рег." class="nowrap">' + (st.regDate ? esc(day(st.regDate)) : '—') + '</td>' +
        '<td data-label="Тип">' + esc(r.kindLabel || '') + '</td>' +
        '<td data-label="Название"><a class="doclink" href="' + esc(link) + '">' + esc((r.name || '') + (r.empName ? ': ' + r.empName : '')) + '</a></td>' +
        '<td data-label="ФИО сотрудника">' + (r.cardHref ? '<a href="' + esc(r.cardHref + (r.ctx || '')) + '">' + esc(r.empName || '') + '</a>' : esc(r.empName || '')) + '</td>' +
        '<td data-label="Объект">' + esc(r.objName || '') + '</td>' +
        '<td data-label="Ответственный">' + esc(r.who || '—') + '</td>' +
        '<td data-label="Статус"><span class="dst t-' + TONE[st.status] + '">' + LABEL[st.status] + '</span></td>' +
        '<td data-label="Исходный документ" class="dl uj-file"><a class="btn-dl" href="' + esc(link) + '">Открыть</a></td>' +
        '<td data-label="Подписанная копия" class="dl uj-file">' + (st.signed ? '<a class="btn-dl" href="' + esc(link) + '">✓ ' + esc(st.signed.name) + '</a>' : '<span class="muted">—</span>') + '</td>';
      body.insertBefore(tr, body.firstChild);
    });
  }

  if (!root) return;

  /* ---------- Демо: карточка документа ---------- */
  var who = root.getAttribute('data-who') || '', key, rec = null;
  if (root.hasAttribute('data-local')) {
    var id = (/id=([\w-]+)/.exec(location.hash) || [])[1];
    rec = ((read(DOCS)[(window.PBCtx && PBCtx.empKey) || root.getAttribute('data-emp')] || []).filter(function (r) { return r.id === id; }))[0] || null;
    if (!rec) { $('[data-sf-name]').textContent = 'Документ не найден в этом браузере'; return; }
    key = 'loc:' + rec.id;
    $('[data-sf-name]').textContent = rec.name; $('[data-sf-crumb]').textContent = rec.name;
    $('[data-sf-number]').textContent = rec.number || '—';
    $('[data-sf-uid]').textContent = 'LOC-' + rec.id;
    $('[data-sf-created]').textContent = dt(rec.created || Date.now());
    $('[data-sf-author]').textContent = rec.who || who || '—';
    $('[data-sf-resp]').textContent = rec.who || who || '—';
    var kindEl = $('[data-sf-kind]'); if (kindEl) kindEl.textContent = rec.kindLabel || '';
  } else {
    key = root.getAttribute('data-key');
  }
  var st = state(key);
  if (!st) {
    st = {status: root.getAttribute('data-status') || 'created', history: []};
    if (rec) { event(st, 'create', 'Создан по шаблону «' + rec.name + '» в карточке сотрудника', rec.who || who); event(st, 'status', 'Статус: «Создан». Предварительная запись в Едином журнале, № ' + (rec.number || '—'), rec.who || who, {new: 'Создан'}); }
    if (rec) save(key, st);
  }
  function persist() { save(key, st); render(); }
  function render() {
    chip($('[data-sf-status]'), st.status);
    if (st.regDate) $('[data-sf-regdate]').textContent = day(st.regDate);
    var sel = $('[data-sf-statusform] select'); if (sel && LABEL[st.status]) sel.value = st.status;
    var ul = $('[data-sf-history]');
    $$('[data-sf-local]', ul).forEach(function (x) { x.remove(); });
    var none = $('[data-sf-empty]', ul); if (none && (st.history || []).length) none.remove();
    (st.history || []).forEach(function (h) {
      var li = document.createElement('li'); li.setAttribute('data-sf-local', '');
      li.innerHTML = '<span class="dot ' + esc(h.kind) + '"></span><span><b>' + esc(KIND[h.kind] || h.kind) + '</b> — ' + esc(h.text) +
        (h.old || h.new ? '<em class="df-chg">' + esc(h.old || '—') + ' → ' + esc(h.new || '—') + '</em>' : '') +
        (h.reason ? '<em class="df-why">Причина: ' + esc(h.reason) + '</em>' : '') +
        '<small>' + esc(dt(h.at)) + ' · ' + esc(h.who || '') + ' · в этом браузере</small></span>';
      ul.appendChild(li);
    });
    if (st.signed) {
      var box = $('[data-sf-signed]');
      box.innerHTML = '<div class="st-doc"><span class="st-thumb st-ext">' + esc(st.signed.ext.toUpperCase()) + '</span><div class="st-doc-b"><b>Подписанная копия</b>' +
        '<small class="muted block">Загружена ' + esc(dt(st.signed.at)) + ' · ' + esc(st.signed.by || '') + ' · ' + esc(st.signed.name) + '</small>' +
        '<div class="st-doc-a"><a class="btn-dl" href="#" data-sf-open>Открыть</a><a class="btn-dl" href="#" data-sf-dl>Скачать</a></div></div></div>';
      getFile(key).then(function (blob) {
        if (!blob) return;
        var u = URL.createObjectURL(blob), o = $('[data-sf-open]', box), d = $('[data-sf-dl]', box);
        o.href = u; o.target = '_blank'; d.href = u; d.setAttribute('download', st.signed.name);
        if (/^image\//.test(blob.type)) { var th = $('.st-thumb', box); th.outerHTML = '<a class="st-thumb" href="' + u + '" target="_blank"><img src="' + u + '" alt="Подписанная копия"></a>'; }
      });
    }
  }
  function track(action) {
    event(st, 'download', TRACK[action] || action, who);
    if (action !== 'view' && st.status === 'created') setStatus(st, 'awaiting', who, '', 'Документ передан на подпись сотруднику — «Ожидает подписи»');
    persist();
  }
  root.addEventListener('click', function (e) {
    var a = e.target.closest('[data-sf-track]'); if (a) track(a.getAttribute('data-sf-track'));
  });
  var up = $('[data-sf-upload]');
  if (up) up.addEventListener('submit', function (e) {
    e.preventDefault();
    var f = up.elements.signed.files[0]; if (!f) return;
    var ext = (f.name.split('.').pop() || '').toLowerCase();
    if (EXT.indexOf(ext) < 0) { toast('Загрузите скан в формате PDF, JPG, JPEG или PNG.'); return; }
    if (st.status === 'rejected') { toast('Документ отклонён — сначала верните ему статус.'); return; }
    putFile(key, f).then(function () {
      var replaced = !!st.signed;
      st.signed = {name: f.name, ext: ext, at: Date.now(), by: who, size: f.size};
      event(st, 'file', (replaced ? 'Заменил' : 'Загрузил') + ' подписанную копию (' + ext.toUpperCase() + ', ' + Math.max(1, Math.round(f.size / 1024)) + ' КБ); исходный документ не изменён', who);
      if (st.status !== 'registered') setStatus(st, 'signed', who);
      persist(); up.reset();
      toast('Подписанная копия загружена, статус — «Подписан и загружен». Исходный документ сохранён без изменений.');
    }, function () { toast('Не удалось сохранить файл в этом браузере.'); });
  });
  var sf = $('[data-sf-statusform]');
  if (sf) sf.addEventListener('submit', function (e) {
    e.preventDefault();
    var v = sf.elements.status.value, reason = sf.elements.reason.value.trim();
    if (v === 'signed' && !st.signed) { toast('Сначала загрузите подписанную копию — статус поменяется сам.'); return; }
    if (v === 'rejected' && !reason) { toast('Укажите причину отклонения.'); return; }
    if (setStatus(st, v, who, reason)) { persist(); toast('Статус: «' + LABEL[v] + '»'); }
    sf.elements.reason.value = '';
  });

  /* ---------- Демо: документ из браузера — листы, PDF и печать собираются здесь же ---------- */
  if (rec && rec.d && window.PBBlank) build(); else if (rec) window.addEventListener('load', function () { if (window.PBBlank && rec.d) build(); });
  var built = false;
  function build() {
    if (built) return; built = true;
    var B = window.PBBlank, d = Object.assign({}, rec.d), pages = $('#sfPages'), acts = $('[data-sf-original]');
    var info = B.templateInfo(d);
    for (var i = 0; i < info.pages; i++) {
      var w = document.createElement('div'); w.className = 'df-paperwrap df-blankpv st-page';
      var p = document.createElement('div'); p.className = 'df-a4 df-a4c'; var c = document.createElement('canvas'); c.width = 1240; c.height = 1754;
      p.appendChild(c); w.appendChild(p); pages.appendChild(w);
      var di = Object.assign({}, d, {page: i}); B.draw(c, di, 1);
    }
    var name = (rec.name + ' — ' + (rec.empName || '')).replace(/[\\/:*?"<>|]+/g, ' ').trim().slice(0, 90);
    B.pdfBlob(Object.assign({}, d)).then(function (blob) {
      var u = URL.createObjectURL(blob);
      acts.innerHTML = '<a class="btn btn-ghost" href="#sfPages" data-sf-track="view">Предварительный просмотр</a>' +
        '<a class="btn btn-primary" href="' + u + '" download="' + esc(name) + '.pdf" data-sf-track="pdf">Скачать PDF</a>' +
        '<a class="btn btn-ghost" href="' + u + '" data-sf-print data-sf-track="print">Печать</a>';
    });
  }
  render();
})();
