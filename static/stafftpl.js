/* Кадровый документ по шаблону (карточка сотрудника объекта → «Создать по шаблону»).
   Человек заполняет только поля — текст собирается из шаблона сам (как fill() в objects/stafftemplates.py),
   его можно поправить перед сохранением. Предпросмотр на бланке, PDF, Word, JPEG и печать — в браузере
   (static/blank.js). На сервере документ сохраняется формой; на сайте по ссылке (демо) — в этом браузере
   и показывается в карточке сотрудника. */
(function () {
  'use strict';
  var LS = 'pb:staffdocs:v1', TOAST = 'pb:staffdocs:toast';
  function $(s, r) { return (r || document).querySelector(s); }
  function $$(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function load() { try { return JSON.parse(localStorage.getItem(LS) || '{}') || {}; } catch (e) { return {}; } }
  function store(x) { try { localStorage.setItem(LS, JSON.stringify(x)); return true; } catch (e) { return false; } }
  function fdate(v) { var m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(v || ''); return m ? m[3] + '.' + m[2] + '.' + m[1] : (v || ''); }
  function toast(text) {
    var main = $('main'); if (!main || !text) return;
    var t = document.createElement('div'); t.className = 'toast'; t.textContent = text; main.prepend(t);
  }
  try { var msg = sessionStorage.getItem(TOAST); if (msg) { sessionStorage.removeItem(TOAST); toast(msg); } } catch (e) { /* не важно */ }

  /* ---------- Карточка сотрудника на сайте по ссылке: документы, сохранённые в браузере ---------- */
  var slots = $$('[data-st-local]');
  if (slots.length) {
    // новый сотрудник, сохранённый в браузере (static/sitestore.js), — ключ «L:<id записи>»
    var empMatch = /\/staff\/(\d+|local)\/?(index\.html)?$/.exec(location.pathname), all = load();
    if (empMatch && window.PBCtx && PBCtx.empKey) empMatch[1] = PBCtx.empKey;
    var mine = empMatch ? all[empMatch[1]] || [] : [];
    slots.forEach(function (box) {
      var kind = box.getAttribute('data-st-local'), card = box.closest('.st-slot');
      var link = card && card.querySelector('a[href*="/template/"]');
      mine.filter(function (r) { return r.kind === kind; }).forEach(function (r) {
        var el = document.createElement('div'); el.className = 'st-doc';
        el.innerHTML = '<span class="st-thumb st-ext">PDF</span><div class="st-doc-b"><b>' + esc(r.name) + '</b> <span class="dst t-gray" data-sf-chip="loc:' + esc(r.id) + '">Создан</span>' +
          '<small class="muted block">от ' + esc(fdate(r.date)) + '</small>' +
          '<small class="block">Рег. № <b>' + esc(r.number || '—') + '</b> · сохранён в этом браузере (сайт по ссылке)</small>' +
          '<div class="st-doc-a"><a class="btn-dl" href="doc/local/#id=' + esc(r.id) + '">Карточка документа: печать, подписанный скан, статус</a>' +
          '<a class="btn-dl" href="' + esc((link ? link.getAttribute('href') : '#') + '#saved=' + r.id) + '">Открыть, скачать PDF / Word / JPEG</a>' +
          '<button type="button" class="btn-dl" data-st-del="' + esc(r.id) + '">Удалить</button></div></div>';
        box.appendChild(el);
        if (card) { card.classList.add('has'); card.classList.remove('need'); var chip = card.querySelector('.st-chip'); if (chip) { chip.className = 'st-chip ok'; chip.textContent = '✓ есть'; } }
      });
    });
    document.addEventListener('click', function (e) {
      var b = e.target.closest('[data-st-del]'); if (!b || !empMatch) return;
      var x = load(); x[empMatch[1]] = (x[empMatch[1]] || []).filter(function (r) { return r.id !== b.getAttribute('data-st-del'); });
      store(x); location.reload();
    });
  }

  /* ---------- Форма документа по шаблону ---------- */
  var form = document.getElementById('stTplForm');
  if (!form || !window.PBBlank) return;
  var B = window.PBBlank, D = B.data(), T = D.tpl || {};
  if (window.PBCtx && PBCtx.empKey) T.employee = PBCtx.empKey;
  var demo = form.hasAttribute('data-demo');
  var tpl = (T.templates || []).filter(function (t) { return t.id === T.current; })[0] || (T.templates || [])[0];
  if (!tpl) return;
  var body = tpl.body;
  // Сайт по ссылке: шаблон, изменённый в «Документы → Шаблоны», хранится в этом браузере
  if (demo) {
    try {
      var ds = JSON.parse(localStorage.getItem('pb:docs:v1') || 'null'), e = ds && ds.edits && ds.edits['templates/staff/' + tpl.id + '/'];
      if (e && e.f && typeof e.f.body === 'string' && e.f.body.trim()) body = e.f.body;
    } catch (err) { /* как на сервере */ }
  }
  var PH = /\{\{\s*([^{}]+?)\s*\}\}/g;
  function norm(n) { return String(n).trim().toLowerCase().replace(/ё/g, 'е').replace(/ /g, '_'); }
  function names(b) {
    var seen = {}, out = [], m; PH.lastIndex = 0;
    while ((m = PH.exec(b || ''))) { var k = norm(m[1]); if (!seen[k]) { seen[k] = 1; out.push(m[1].trim()); } }
    return out;
  }
  function spec(name) {
    var s = (T.specs || {})[norm(name)];
    if (s) return s;
    var label = name.replace(/_/g, ' ').trim();
    return ['other', label.charAt(0).toUpperCase() + label.slice(1), /^дата/.test(norm(name)) ? 'date' : 'text'];
  }
  // Поле, которого нет в форме (шаблон изменили) — добавляем в «Другие поля шаблона»
  names(body).forEach(function (name) {
    var key = norm(name);
    if (form.querySelector('[data-key="' + key + '"]')) return;
    var sp = spec(name), grp = $('[data-group="other"] .fgrid', form);
    if (!grp) {
      var g = document.createElement('div'); g.className = 'fgroup'; g.setAttribute('data-group', 'other');
      g.innerHTML = '<div class="fgroup-h"><h3>Другие поля шаблона</h3></div><div class="fgrid"></div>';
      $('#stFields').appendChild(g); grp = $('.fgrid', g);
    }
    var f = document.createElement('div'); f.className = 'field';
    var def = (T.defaults || {})[key] || (sp[2] === 'date' ? (T.defaults || {}).date : '') || '';
    f.innerHTML = '<label for="f_' + esc(key) + '">' + esc(sp[1]) + '</label><input id="f_' + esc(key) + '" name="f_' + esc(key) + '" data-key="' + esc(key) + '" data-type="' + esc(sp[2] === 'date' ? 'date' : 'text') + '"' + (sp[2] === 'date' ? ' type="date"' : '') + ' value="' + esc(def) + '">';
    grp.appendChild(f);
  });

  function value(name) {
    var key = norm(name), els = $$('[data-key="' + key + '"]', form);
    if (!els.length) return '';
    if (els[0].hasAttribute('data-fio')) return els.map(function (x) { return x.value.trim(); }).filter(Boolean).join(' ');
    var el = els[0], v = el.value.trim(), type = el.getAttribute('data-type');
    if (type === 'date') return fdate(v);
    if (type === 'object') return ((T.objects || {})[v] || [''])[0];
    if (type === 'person') return (T.persons || {})[v] || '';
    return v;
  }
  function fill() {
    var vals = {};
    names(body).forEach(function (n) { vals[norm(n)] = value(n); });
    return body.replace(PH, function (all, n) { return vals[norm(n)] || T.blank || '________'; });
  }

  var text = $('#stText'), note = $('#stTextNote'), manual = false;
  function regen() {
    text.value = fill(); manual = false; note.hidden = true;
    $$('[data-fio-out]', form).forEach(function (o) { o.textContent = value(o.getAttribute('data-fio-out')); });
  }
  text.addEventListener('input', function () { manual = true; note.hidden = false; update(); });
  $('#stRegen').addEventListener('click', function () { regen(); update(); });
  form.addEventListener('input', function (e) {
    if (e.target === text || !e.target.hasAttribute('data-key')) return;
    if (!manual) regen(); else $$('[data-fio-out]', form).forEach(function (o) { o.textContent = value(o.getAttribute('data-fio-out')); });
    update();
  });
  form.addEventListener('change', function (e) {
    var el = e.target;
    if (el.getAttribute('data-type') === 'object') { // город — из выбранного объекта
      var city = form.querySelector('[data-type="city"]'), o = (T.objects || {})[el.value];
      if (city && o && o[1]) city.value = o[1];
    }
    if (el.hasAttribute('data-key') && el !== text) { if (!manual) regen(); update(); }
    if (el.name === 'author') update();
  });

  // Дата документа — первое поле-дата из блока «Информация о приказе», иначе сегодня
  function docDate() {
    var d = $('[data-group="order"] [data-type="date"]', form) || $('[data-type="date"]', form);
    return d && d.value ? d.value : form.elements.doc_date.value;
  }
  var number = D.number || '';
  if (demo) { // на сайте по ссылке номер идёт дальше по сохранённым в браузере документам
    var count = 0, all = load();
    Object.keys(all).forEach(function (k) { (all[k] || []).forEach(function (r) { if (r.kind === T.kind) count++; }); });
    var mm = /(\d+)(\D*)$/.exec(number);
    if (mm && count) number = number.slice(0, mm.index) + String(+mm[1] + count).padStart(mm[1].length, '0') + mm[2];
  }

  /* ---------- Сохранённый в браузере документ (сайт по ссылке): открыть снова ---------- */
  var savedId = (/saved=([\w-]+)/.exec(location.hash) || [])[1], saved = null;
  if (savedId) {
    saved = (load()[T.employee] || []).filter(function (r) { return r.id === savedId; })[0] || null;
    if (saved) {
      text.value = saved.text; manual = true; note.hidden = false; number = saved.number || number;
      if (saved.author !== undefined && form.elements.author) form.elements.author.value = saved.author;
    }
  }
  var numInput = form.querySelector('[data-type="number"]');
  if (numInput && number !== D.number) {
    numInput.value = number;
    if (!manual) regen();
  }
  form.elements.number_preview.value = number;

  /* ---------- Предпросмотр, PDF, Word, JPEG, печать ---------- */
  var box = $('#pbOrder'), pagesBox = $('#stPages'), useSign = $('#pbUseSign'), useSeal = $('#pbUseSeal');
  if (saved) { useSign.checked = saved.sign !== false; useSeal.checked = saved.seal !== false; }
  function hidden(name, v) {
    var el = form.querySelector('input[type=hidden][name="' + name + '"]');
    if (!el) { el = document.createElement('input'); el.type = 'hidden'; el.name = name; form.appendChild(el); }
    if (v !== undefined) el.value = v;
    return el;
  }
  var marksInput = hidden('marks', saved && saved.marks ? JSON.stringify(saved.marks) : '');
  function syncStamp() { hidden('stamp_form', '1'); hidden('use_sign', useSign.checked ? '1' : ''); hidden('use_seal', useSeal.checked ? '1' : ''); }
  function doc() {
    var ex = (D.people || {})[form.elements.author ? form.elements.author.value : ''] || ['', ''];
    var plain = tpl.blank === 'plain';
    return {kind: 'template', blank: !plain, text: text.value, number: number, date: fdate(docDate()),
            blankNumber: plain ? '' : D.blank_number || '', executor: ex[0], executorPhone: ex[1],
            sign: useSign.checked, seal: useSeal.checked, signerId: D.director_id || '', title: tpl.name,
            keepAnchored: tpl.blank === 'letter'};
  }
  var signPaper = document.createElement('div'), signCanvas = document.createElement('canvas');
  signPaper.className = 'df-a4 df-a4c'; signCanvas.width = 1240; signCanvas.height = 1754;
  signCanvas.setAttribute('role', 'img'); signCanvas.setAttribute('aria-label', 'Лист документа с подписью и печатью');
  signPaper.appendChild(signCanvas);
  var info = {pages: 1, signPage: 0};
  var ed = B.editor(signPaper, signCanvas, function () { var d = doc(); d.page = info.signPage; return d; }, marksInput, function () { files(); });
  var drawTimer = 0, filesTimer = 0, urls = [];
  function render() {
    info = B.templateInfo(doc());
    var wraps = $$('.df-paperwrap', pagesBox);
    while (wraps.length > info.pages) wraps.pop().remove();
    while (wraps.length < info.pages) {
      var w = document.createElement('div'); w.className = 'df-paperwrap df-blankpv st-page';
      pagesBox.appendChild(w); wraps.push(w);
    }
    wraps.forEach(function (w, i) {
      if (i === info.signPage) { if (signPaper.parentNode !== w) { w.innerHTML = ''; w.appendChild(signPaper); } return; }
      if (w.contains(signPaper)) w.innerHTML = '';
      var c = w.querySelector('canvas');
      if (!c) { var p = document.createElement('div'); p.className = 'df-a4 df-a4c'; c = document.createElement('canvas'); c.width = 1240; c.height = 1754; c.setAttribute('role', 'img'); c.setAttribute('aria-label', 'Лист ' + (i + 1)); p.appendChild(c); w.appendChild(p); }
      var d = doc(); d.page = i; d.marks = ed.marks(); B.draw(c, d, 1);
    });
    return ed.redraw();
  }
  function update() { if (box.hidden) return; clearTimeout(drawTimer); drawTimer = setTimeout(render, 120); files(); }
  function link(id, blob, name) {
    var a = document.getElementById(id); if (!a) return;
    var u = URL.createObjectURL(blob); urls.push(u); a.href = u; a.hidden = false;
    if (name) a.setAttribute('download', name);
  }
  function files() { clearTimeout(filesTimer); filesTimer = setTimeout(build, 300); }
  function build() {
    var d = doc(); d.marks = ed.marks();
    urls.forEach(function (u) { URL.revokeObjectURL(u); }); urls = [];
    var name = (tpl.name + ' — ' + (value('ФИО_сотрудника') || value('ФИО') || '')).replace(/[\\/:*?"<>|]+/g, ' ').trim().slice(0, 90);
    B.pdfBlob(Object.assign({}, d)).then(function (b) { link('pbOrderPdf', b, name + '.pdf'); link('pbOrderPrint', b); });
    B.jpegBlob(Object.assign({}, d)).then(function (b) { if (b) link('pbOrderJpg', b, name + '.jpg'); });
    var assets = document.getElementById('pbAssets'), url = assets ? assets.getAttribute('data-docx-src') : '';
    B.docxBlob(Object.assign({}, d), url).then(function (b) { link('pbOrderDocx', b, name + '.docx'); })
      .catch(function () { var a = $('#pbOrderDocx'); if (a) a.hidden = true; });
  }
  function show() {
    if (!text.value.trim()) regen();
    box.hidden = false;
    render().then(function () { box.scrollIntoView({behavior: 'smooth', block: 'start'}); });
    build();
  }
  $('#pbOrderPrint').addEventListener('click', function (e) {
    e.preventDefault(); var a = e.currentTarget; if (!a.href || /#$/.test(a.href)) return;
    var w = window.open(a.href, '_blank'); if (w) w.addEventListener('load', function () { try { w.print(); } catch (x) { /* печать из окна PDF */ } });
  });
  syncStamp();
  [useSign, useSeal].forEach(function (c) { c.addEventListener('change', function () { syncStamp(); update(); }); });
  $('#pbOrderReset').addEventListener('click', function () { ed.reset(); update(); });
  $('#pbOrderPreview').addEventListener('click', show);
  if (saved) show();

  form.addEventListener('submit', function (e) {
    form.elements.doc_date.value = docDate();
    syncStamp();
    if (!text.value.trim()) { e.preventDefault(); regen(); show(); return; }
    if (!demo) return; // на сервере документ регистрируется и собирается там же
    e.preventDefault();
    var x = load(), list = x[T.employee] = x[T.employee] || [];
    var rec = saved || {id: 'S' + Date.now().toString(36), kind: T.kind, created: Date.now()};
    rec.tpl = tpl.id; rec.name = tpl.name; rec.text = text.value; rec.number = number; rec.date = docDate();
    rec.sign = useSign.checked; rec.seal = useSeal.checked; rec.marks = ed.marks(); rec.author = form.elements.author ? form.elements.author.value : '';
    // для карточки документа, Единого журнала и истории (static/staffflow.js)
    var back0 = $('.form-actions a[href]', form);
    rec.cardHref = back0 ? back0.href.split('#')[0] : ''; rec.ctx = window.PBCtx ? PBCtx.hash : ''; rec.empName = T.emp_name || ''; rec.objName = T.obj_name || '';
    rec.objId = String(T.obj_id || ''); rec.kindLabel = T.label || ''; rec.journal = T.journal || ''; rec.who = T.who || '';
    var dd = doc(); dd.marks = ed.marks(); rec.d = dd;
    if (!saved) list.push(rec);
    if (!store(x)) { toast('Не удалось сохранить: в браузере закончилось место.'); return; }
    try { sessionStorage.setItem(TOAST, '«' + tpl.name + '» создан, рег. № ' + (number || '—') + '. Распечатайте его, получите подпись сотрудника и загрузите подписанный скан.'); } catch (err) { /* не важно */ }
    var back = $('.form-actions a[href]', form); // относительная ссылка — сайт по ссылке лежит в подпапке
    var dest = (back ? back.href.split('#')[0] : T.card) + (saved ? '' : 'doc/local/#id=' + rec.id);
    location.href = window.PBCtx ? PBCtx.link(dest) : dest;
  });
})();
