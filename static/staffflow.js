/* Кадровый документ по шаблону (заявление, приказ…): бланк для сотрудника и загруженный подписанный файл.
   Бланк не регистрируется. Регистрируется только загруженный подписанный файл: рег. номер и запись
   в Едином журнале. На сервере всё делают формы страницы (objects/staffflow.py); здесь — печать.
   На сайте по ссылке (демо) сервера нет: загруженный файл, номер и дата регистрации хранятся в этом браузере
   (localStorage + IndexedDB) и показываются в карточке документа, в карточке сотрудника и в Едином журнале. */
(function () {
  'use strict';
  var FLOW = 'pb:staffflow:v2', DOCS = 'pb:staffdocs:v1';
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

  var root = $('#sfDoc'), demo = root ? root.hasAttribute('data-demo') : true;

  /* ---------- Печать бланка (сервер и демо) ---------- */
  document.addEventListener('click', function (e) {
    var a = e.target.closest('[data-sf-print]'); if (!a) return;
    e.preventDefault();
    if (!a.href || /#$/.test(a.href)) return;
    var w = window.open(a.href, '_blank');
    if (w) w.addEventListener('load', function () { try { w.print(); } catch (x) { /* печать из окна PDF */ } });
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
  // следующий номер по журналу: предварительный номер сервера + уже зарегистрированные в этом браузере
  function nextNumber(base) {
    var all = read(FLOW), n = Object.keys(all).filter(function (k) { return all[k] && all[k].number; }).length;
    var m = /(\d+)(\D*)$/.exec(base || '');
    if (!m) return base || ('ДЕМО-' + pad(n + 1));
    return base.slice(0, m.index) + String(+m[1] + n).padStart(m[1].length, '0') + m[2];
  }
  function chip(el, registered) {
    if (!el) return;
    el.className = el.className.replace(/\bt-\w+/, '') + ' t-' + (registered ? 'ok' : 'gray');
    el.textContent = registered ? 'Зарегистрирован' : 'Не зарегистрирован';
  }

  /* ---------- Демо: карточка сотрудника — номер загруженного файла ---------- */
  $$('[data-sf-chip]').forEach(function (el) {
    var key = el.getAttribute('data-sf-chip'), st = state(key); if (!st || !st.number) return;
    chip(el, true);
    var line = $('[data-sf-regline="' + key + '"]');
    if (line) line.textContent = 'Рег. № ' + st.number + ' · подписанный файл загружен в этом браузере';
  });

  /* ---------- Демо: Единый журнал — подписанные файлы, зарегистрированные в этом браузере ---------- */
  var table = $('#ujTable');
  if (table) {
    var body = $('tbody', table), empty = $('td[colspan]', body), all = read(FLOW);
    Object.keys(all).forEach(function (key) {
      var st = all[key]; if (!st || !st.number || !st.info) return;
      if ($('tr[data-sf-row="' + key + '"]', table)) return;
      var r = st.info, link = r.link || '#';
      if (empty) { empty.parentNode.remove(); empty = null; }
      var tr = document.createElement('tr');
      tr.setAttribute('data-kind', r.journal || 'internal'); tr.setAttribute('data-obj', r.objId || '');
      tr.setAttribute('data-year', String(new Date(st.regDate).getFullYear())); tr.setAttribute('data-status', 'registered');
      tr.setAttribute('data-q', (st.number + ' ' + (r.name || '') + ' ' + (r.empName || '')).toLowerCase());
      tr.innerHTML = '<td data-label="Рег. номер" class="nowrap"><a class="df-num" href="' + esc(link) + '">' + esc(st.number) + '</a><small class="block muted">в этом браузере</small></td>' +
        '<td data-label="Дата создания" class="nowrap">' + esc(day(st.signed.at)) + '</td>' +
        '<td data-label="Дата рег." class="nowrap">' + esc(day(st.regDate)) + '</td>' +
        '<td data-label="Тип">' + esc(r.kindLabel || '') + '</td>' +
        '<td data-label="Название"><a class="doclink" href="' + esc(link) + '">' + esc((r.name || '') + (r.empName ? ': ' + r.empName : '')) + '</a></td>' +
        '<td data-label="ФИО сотрудника">' + (r.card ? '<a href="' + esc(r.card) + '">' + esc(r.empName || '') + '</a>' : esc(r.empName || '')) + '</td>' +
        '<td data-label="Объект">' + esc(r.objName || '') + '</td>' +
        '<td data-label="Ответственный">' + esc(st.signed.by || '—') + '</td>' +
        '<td data-label="Статус"><span class="dst t-ok">Зарегистрирован</span></td>' +
        '<td data-label="Исходный документ" class="dl uj-file"><a class="btn-dl" href="' + esc(link) + '">✓ ' + esc(st.signed.name) + '</a></td>' +
        '<td data-label="Подписанная копия" class="dl uj-file"><a class="btn-dl" href="' + esc(link) + '">Открыть</a></td>';
      body.insertBefore(tr, body.firstChild);
    });
  }

  if (!root) return;

  /* ---------- Демо: карточка документа ---------- */
  var who = root.getAttribute('data-who') || '', key, rec = null, base = root.getAttribute('data-regnum') || '', info;
  if (root.hasAttribute('data-local')) {
    var id = (/id=([\w-]+)/.exec(location.hash) || [])[1];
    rec = ((read(DOCS)[(window.PBCtx && PBCtx.empKey) || root.getAttribute('data-emp')] || []).filter(function (r) { return r.id === id; }))[0] || null;
    if (!rec) { $('[data-sf-name]').textContent = 'Документ не найден в этом браузере'; return; }
    key = 'loc:' + rec.id; base = rec.regPreview || rec.number || '';
    $('[data-sf-name]').textContent = rec.name; $('[data-sf-crumb]').textContent = rec.name;
    $('[data-sf-author]').textContent = rec.who || who || '—';
    $('[data-sf-created]').textContent = ' · ' + dt(rec.created || Date.now());
    var kindEl = $('[data-sf-kind]'); if (kindEl) kindEl.textContent = rec.kindLabel || '';
    info = {name: rec.name, empName: rec.empName, objName: rec.objName, objId: rec.objId, kindLabel: rec.kindLabel,
            journal: rec.journal, card: rec.cardHref ? rec.cardHref + (rec.ctx || '') : '',
            link: rec.cardHref ? rec.cardHref + 'doc/local/#id=' + rec.id + (rec.ctx ? rec.ctx.replace(/^#/, '&') : '') : ''};
  } else {
    key = root.getAttribute('data-key');
    info = {name: root.getAttribute('data-name'), empName: root.getAttribute('data-emp-name'), objName: root.getAttribute('data-obj-name'),
            objId: root.getAttribute('data-obj-id'), kindLabel: root.getAttribute('data-kind-label'), card: root.getAttribute('data-card'),
            link: location.pathname};
  }
  var st = state(key) || {};
  function render() {
    if (!st.number) return;
    chip($('[data-sf-status]'), true);
    $('[data-sf-number]').textContent = st.number;
    $('[data-sf-regdate]').textContent = day(st.regDate);
    $('[data-sf-uploaded]').textContent = (st.signed.by || '—') + ' · ' + dt(st.signed.at);
    var box = $('[data-sf-signed]');
    box.innerHTML = '<div class="st-doc"><span class="st-thumb st-ext">' + esc(st.signed.ext.toUpperCase()) + '</span><div class="st-doc-b"><b>Подписанный документ</b> · рег. № ' + esc(st.number) +
      '<small class="muted block">Загрузил ' + esc(st.signed.by || '—') + ' · ' + esc(dt(st.signed.at)) + ' · ' + esc(st.signed.name) + ' · в этом браузере</small>' +
      '<div class="st-doc-a"><a class="btn-dl" href="#" data-sf-open>Открыть</a><a class="btn-dl" href="#" data-sf-dl>Скачать</a></div></div></div>';
    getFile(key).then(function (blob) {
      if (!blob) return;
      var u = URL.createObjectURL(blob), o = $('[data-sf-open]', box), d = $('[data-sf-dl]', box);
      o.href = u; o.target = '_blank'; d.href = u; d.setAttribute('download', st.signed.name);
      if (/^image\//.test(blob.type)) { var th = $('.st-thumb', box); th.outerHTML = '<a class="st-thumb" href="' + u + '" target="_blank"><img src="' + u + '" alt="Подписанный документ"></a>'; }
    });
  }
  var up = $('[data-sf-upload]');
  if (up) up.addEventListener('submit', function (e) {
    e.preventDefault();
    var f = up.elements.signed.files[0]; if (!f) return;
    var ext = (f.name.split('.').pop() || '').toLowerCase();
    if (EXT.indexOf(ext) < 0) { toast('Загрузите файл в формате PDF, JPG, JPEG или PNG.'); return; }
    putFile(key, f).then(function () {
      st.signed = {name: f.name, ext: ext, at: Date.now(), by: who, size: f.size};
      if (!st.number) { st.number = nextNumber(base); st.regDate = Date.now(); }
      st.info = info;
      save(key, st); render(); up.reset();
      toast('Подписанный файл загружен и зарегистрирован в Едином журнале: № ' + st.number + '.');
    }, function () { toast('Не удалось сохранить файл в этом браузере.'); });
  });

  /* ---------- Демо: бланк из браузера — листы, PDF / Word / JPEG и печать собираются здесь же ---------- */
  var built = false;
  if (rec && rec.d && window.PBBlank) build(); else if (rec) window.addEventListener('load', function () { if (window.PBBlank && rec.d) build(); });
  function build() {
    if (built) return; built = true;
    var B = window.PBBlank, d = Object.assign({}, rec.d), pages = $('#sfPages'), acts = $('[data-sf-original]');
    var n = B.templateInfo(d).pages;
    for (var i = 0; i < n; i++) {
      var w = document.createElement('div'); w.className = 'df-paperwrap df-blankpv st-page';
      var p = document.createElement('div'); p.className = 'df-a4 df-a4c'; var c = document.createElement('canvas'); c.width = 1240; c.height = 1754;
      p.appendChild(c); w.appendChild(p); pages.appendChild(w);
      B.draw(c, Object.assign({}, d, {page: i}), 1);
    }
    var name = (rec.name + ' — ' + (rec.empName || '')).replace(/[\\/:*?"<>|]+/g, ' ').trim().slice(0, 90);
    acts.innerHTML = '<a class="btn btn-ghost" href="#sfPages">Просмотр</a>' +
      '<div class="dlm" data-dlm><button type="button" class="btn btn-primary" data-dlm-btn aria-haspopup="true" aria-expanded="false">Скачать</button>' +
      '<div class="dlm-pop" data-dlm-pop role="menu" hidden><div class="dlm-h">В каком формате скачать?</div>' +
      '<a role="menuitem" data-f="pdf">PDF</a><a role="menuitem" data-f="docx">Word</a><a role="menuitem" data-f="jpg">JPEG</a></div></div>' +
      '<a class="btn btn-ghost" data-sf-print>Печать</a>';
    function set(f, blob) {
      var u = URL.createObjectURL(blob), a = $('[data-f="' + f + '"]', acts);
      a.href = u; a.setAttribute('download', name + '.' + f);
      if (f === 'pdf') $('[data-sf-print]', acts).href = u;
    }
    function hide(f) { var a = $('[data-f="' + f + '"]', acts); if (a) a.hidden = true; }
    B.pdfBlob(Object.assign({}, d)).then(function (b) { set('pdf', b); });
    B.jpegBlob(Object.assign({}, d)).then(function (b) { if (b) set('jpg', b); else hide('jpg'); }, function () { hide('jpg'); });
    var assets = document.getElementById('pbAssets'), url = assets ? assets.getAttribute('data-docx-src') : '';
    B.docxBlob(Object.assign({}, d), url).then(function (b) { set('docx', b); }, function () { hide('docx'); });
  }
  render();
})();
