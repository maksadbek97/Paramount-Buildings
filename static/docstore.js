/* Сайт по ссылке (демо без сервера): каждая правка в разделе «Документы» сохраняется в браузере —
   так же, как в «Финансах». Работает для любой формы раздела, в том числе для будущих:
   - новая запись (документ, письмо, приказ, поручение, дело, журнал, шаблон, образец печати…)
     появляется в своём списке и открывается для правки;
   - изменения существующей записи остаются в форме и видны в списках и в карточке;
   - действия в карточке (согласовать, подписать, отправить…) и по поручениям меняют статус и историю.
   После перезагрузки страницы всё на месте. На сервере этот файл не подключается — там пишет база. */
(function () {
  var path = location.pathname, at = path.indexOf('/documents/');
  if (at < 0) return;
  var KEY = 'pb:docs:v1', ROOT = path.slice(0, at + 11);

  function $(s, r) { return (r || document).querySelector(s); }
  function $$(s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); }
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) { return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]; }); }
  function icon(n) { var t = document.getElementById('pbIcons'); var el = t && t.content.querySelector('[data-i="' + n + '"]'); return el ? el.innerHTML : ''; }
  function fdate(v) { var m = /^(\d{4})-(\d\d)-(\d\d)/.exec(v || ''); return m ? m[3] + '.' + m[2] + '.' + m[1] : (v || ''); }
  function today() { var d = new Date(); return d.getFullYear() + '-' + ('0' + (d.getMonth() + 1)).slice(-2) + '-' + ('0' + d.getDate()).slice(-2); }
  function now() { var d = new Date(); return fdate(today()) + ' ' + ('0' + d.getHours()).slice(-2) + ':' + ('0' + d.getMinutes()).slice(-2); }

  /* ---------- Хранилище ---------- */
  function load() {
    try { var x = JSON.parse(localStorage.getItem(KEY) || 'null'); if (x && x.v === 1) return x; } catch (e) { /* пусто */ }
    return {v: 1, seq: 0, recs: {}, edits: {}, st: {}};
  }
  var S = load();
  function save() {
    try { localStorage.setItem(KEY, JSON.stringify(S)); return true; } catch (e) {
      toast('Не удалось сохранить: в браузере закончилось место. Уменьшите размер файла.', true); return false;
    }
  }
  function keyOf(p) {
    var i = p.indexOf('/documents/'); if (i < 0) return null;
    var k = p.slice(i + 11).replace(/index\.html$/, '');
    if (k && k.slice(-1) !== '/') k += '/';
    return k;
  }
  function linkKey(a) {
    var h = a.getAttribute('href'); if (!h || h.charAt(0) === '#') return null;
    try { return keyOf(new URL(h, location.href).pathname); } catch (e) { return null; }
  }
  var here = keyOf(path);
  function url(k) { return ROOT + k; }

  function toast(text, bad) {
    var main = $('main'); if (!main) return;
    $$('.toast.pb-ds', main).forEach(function (t) { t.remove(); });
    var t = document.createElement('div'); t.className = 'toast pb-ds' + (bad ? ' bad' : ''); t.textContent = text;
    if (bad) { t.style.background = 'var(--bad-bg, #FDECEC)'; t.style.color = 'var(--bad, #C0392B)'; }
    main.prepend(t); window.scrollTo({top: 0, behavior: 'smooth'});
  }
  function go(k, msg) {
    try { sessionStorage.setItem('pb:docs:toast', msg); } catch (e) { /* не важно */ }
    location.href = url(k);
  }
  try { var msg = sessionStorage.getItem('pb:docs:toast'); if (msg) { sessionStorage.removeItem('pb:docs:toast'); toast(msg); } } catch (e) { /* не важно */ }

  /* ---------- Справочники ---------- */
  var KIND = {order: 'Приказ', incoming: 'Входящее письмо', outgoing: 'Исходящее письмо', internal: 'Внутренний документ', contract: 'Договор', universal: 'Универсальный документ'};
  var KIND_ICON = {order: 'stamp', incoming: 'inbox', outgoing: 'send', internal: 'clipboard', contract: 'contract', universal: 'file'};
  var KIND_LIST = {order: 'orders/', incoming: 'letters/', outgoing: 'letters/outgoing/', internal: 'letters/internal/', contract: 'contracts/', universal: 'all/'};
  var STATUS = {draft: 'Черновик', registering: 'На регистрации', registered: 'Зарегистрирован', approval: 'На согласовании',
    rework: 'На доработке', approved: 'Согласован', signing: 'На подписи', signed: 'Подписан', sent: 'Отправлен',
    received: 'Получен', execution: 'В исполнении', executed: 'Исполнен', closed: 'Закрыт', archived: 'В архиве',
    cancelled: 'Отменён', rejected: 'Отклонён'};
  var TONE = {draft: 'gray', registering: 'warn', registered: 'blue', approval: 'warn', rework: 'bad', approved: 'blue',
    signing: 'violet', signed: 'ok', sent: 'blue', received: 'blue', execution: 'blue', executed: 'ok', closed: 'ok',
    archived: 'gray', cancelled: 'gray', rejected: 'bad'};
  var GROUP = {draft: 'draft', rework: 'approval', approval: 'approval', approved: 'signing', signing: 'signing',
    executed: 'done', closed: 'done', archived: 'archived', cancelled: 'cancelled', rejected: 'cancelled'};
  var FINAL = ['executed', 'closed', 'archived', 'cancelled', 'rejected'];
  var TASK_NEXT = {'new': ['accepted', 'Принять'], accepted: ['in_work', 'Взять в работу'], in_work: ['review', 'Сдать на проверку'],
    rework: ['review', 'Сдать повторно'], review: ['done', 'Принять работу']};
  var TASK_COL = {'new': 0, accepted: 1, in_work: 1, rework: 1, review: 2, done: 3, cancelled: 3};
  var TYPE_LIST = {task: 'tasks/', 'case': 'cases/', journal: 'journals/', template: 'templates/', seal: 'seals/'};
  var TYPE_NAME = {doc: 'Документ', task: 'Поручение', 'case': 'Дело', journal: 'Журнал', template: 'Шаблон', seal: 'Образец подписи или печати'};
  function badge(st) { return '<span class="dst t-' + (TONE[st] || 'gray') + '">' + esc(STATUS[st] || st) + '</span>'; }

  // Действия по документу — те же, что на сервере (Document.actions)
  function actions(s, k) {
    var a = [];
    if (s === 'draft' || s === 'rework') a.push(k === 'incoming' ? ['register', 'Зарегистрировать', 'primary', 0] : ['to_approval', 'Отправить на согласование', 'primary', 0]);
    if (s === 'registering') a.push(['register', 'Зарегистрировать', 'primary', 0]);
    if (s === 'approval') a.push(['approve', 'Согласовать', 'primary', 0], ['return', 'Вернуть на доработку', 'ghost', 1], ['reject', 'Отклонить', 'danger', 1]);
    if (s === 'approved' || s === 'signing') a.push(['sign', k !== 'contract' ? 'Подписать и зарегистрировать' : 'Подписать', 'primary', 0]);
    if (s === 'registered' || s === 'signed') {
      if (k === 'outgoing') a.push(['send', 'Отметить отправку', 'primary', 0]);
      else a.push(['execute', k === 'contract' ? 'Договор вступил в силу' : 'Передать в исполнение', 'primary', 0]);
    }
    if (s === 'sent') a.push(['confirm', 'Получение подтверждено', 'primary', 0]);
    if (s === 'execution') a.push(['done', k === 'contract' ? 'Закрыть договор' : 'Отметить исполненным', 'primary', 0]);
    if (s === 'executed' || s === 'closed' || s === 'signed') a.push(['archive', 'Передать в архив', 'ghost', 0]);
    if (FINAL.indexOf(s) < 0) a.push(['cancel', 'Отменить документ', 'danger', 1]);
    return a;
  }
  function afterAction(code, k) {
    return {to_approval: ['approval', 'Отправлен на согласование'], approve: ['signing', 'Согласование завершено'],
      'return': ['rework', 'Возвращён на доработку'], reject: ['rejected', 'Отклонён'],
      sign: k === 'contract' ? ['signed', 'Договор подписан'] : ['registered', 'Подписан и зарегистрирован'],
      register: ['registered', 'Зарегистрирован'], send: ['sent', 'Отправлен адресату'], confirm: ['closed', 'Адресат подтвердил получение'],
      execute: ['execution', k === 'contract' ? 'Вступил в силу' : 'Передан в исполнение'],
      done: [k === 'contract' ? 'closed' : 'executed', 'Исполнен'], archive: ['archived', 'Передан в архив'],
      cancel: ['cancelled', 'Отменён'], comment: [null, 'Комментарий']}[code];
  }

  /* ---------- Чтение и заполнение форм ---------- */
  function labelOf(el) { var l = el.closest('label'); return l ? l.textContent.trim() : el.value; }
  function collect(form) {
    var f = {}, t = {};
    Array.prototype.forEach.call(form.elements, function (el) {
      var n = el.name;
      if (!n || n === 'csrfmiddlewaretoken' || /^(file|submit|button|reset)$/.test(el.type)) return;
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
        if (el.type === 'file') return;
        if (el.type === 'checkbox') el.checked = Array.isArray(v) ? v.indexOf(el.value) >= 0 : !!v;
        else if (el.type === 'radio') el.checked = el.value === v;
        else if (el.tagName === 'SELECT' && el.multiple) Array.prototype.forEach.call(el.options, function (o) { o.selected = (v || []).indexOf(o.value) >= 0; });
        else el.value = v == null ? '' : v;
      });
    });
  }
  function readFile(file) {
    return new Promise(function (ok) {
      var r = new FileReader();
      r.onload = function () {
        var data = r.result;
        if (!/^image\//.test(file.type) || /svg/.test(file.type)) {
          ok({name: file.name, type: file.type, data: file.size <= 700000 ? data : ''}); return;
        }
        var img = new Image();
        img.onload = function () {  // большие картинки уменьшаем, чтобы влезли в память браузера
          var k = Math.min(1, 1000 / Math.max(img.width, img.height));
          if (k === 1 && file.size <= 400000) { ok({name: file.name, type: file.type, data: data}); return; }
          var c = document.createElement('canvas'); c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
          c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
          ok({name: file.name, type: 'image/png', data: c.toDataURL('image/png')});
        };
        img.onerror = function () { ok({name: file.name, type: file.type, data: ''}); };
        img.src = data;
      };
      r.onerror = function () { ok({name: file.name, type: file.type, data: ''}); };
      r.readAsDataURL(file);
    });
  }
  function readFiles(form) {
    var jobs = [];
    $$('input[type=file]', form).forEach(function (el) {
      if (el.files && el.files.length) jobs.push(readFile(el.files[0]).then(function (x) { return [el.name, x]; }));
    });
    return Promise.all(jobs).then(function (list) { var o = {}; list.forEach(function (p) { o[p[0]] = p[1]; }); return o; });
  }
  function check(form, hasFiles) {
    $$('.err.pb-ds', form).forEach(function (e) { e.remove(); });
    var bad = [];
    Array.prototype.forEach.call(form.elements, function (el) {
      if (!el.required || el.disabled || !el.name) return;
      var empty = el.type === 'checkbox' ? false : el.type === 'file' ? !(el.files && el.files.length) && !(hasFiles || {})[el.name] :
        el.type === 'radio' ? !form.querySelector('[name="' + el.name + '"]:checked') : !String(el.value).trim();
      if (!empty || bad.indexOf(el.name) >= 0) return;
      bad.push(el.name);
      var box = el.closest('.field') || el.parentNode, e = document.createElement('div');
      e.className = 'err pb-ds'; e.textContent = 'Обязательное поле.'; box.appendChild(e);
    });
    if (bad.length) { var first = form.querySelector('.err.pb-ds'); first.closest('.field').scrollIntoView({behavior: 'smooth', block: 'center'}); }
    return !bad.length;
  }

  /* ---------- Записи ---------- */
  function typeOf(k) {
    var m = /^new\/([\w-]+)\/$/.exec(k);
    if (m) return {type: 'doc', kind: m[1]};
    if (k === 'letter/') return {type: 'doc', kind: 'outgoing', letter: true};
    m = /^(.+\/)new\/$/.exec(k);
    if (m) return {type: {'tasks/': 'task', 'cases/': 'case', 'journals/': 'journal', 'templates/': 'template', 'seals/': 'seal'}[m[1]] || m[1], list: m[1]};
    return {type: k};
  }
  function isNewForm(k) { return /(^|\/)new\/([\w-]+\/)?$/.test(k) || k === 'letter/'; }
  function listOf(r) { return r.type === 'doc' ? KIND_LIST[r.kind] || 'all/' : TYPE_LIST[r.type] || r.list || ''; }
  function titleOf(r) { var f = r.f || {}; return f.title || f.name || f.subject || f.index || (r.t && r.t[Object.keys(r.t)[0]]) || 'Без названия'; }
  function recUrl(r) { return url(r.form) + '#local=' + r.id; }
  function recs(type) { return Object.keys(S.recs).map(function (id) { return S.recs[id]; }).filter(function (r) { return !type || r.type === type; }).sort(function (a, b) { return b.created - a.created; }); }
  function localId() { var m = /local=(L\d+)/.exec(location.hash); return m && S.recs[m[1]] ? m[1] : null; }

  function saveRecord(form, extra) {
    var data = collect(form), id = localId();
    return readFiles(form).then(function (files) {
      if (id) {
        var r = S.recs[id];
        r.f = data.f; r.t = data.t; r.updated = Date.now();
        Object.keys(files).forEach(function (n) { r.files[n] = files[n]; });
      } else if (isNewForm(here)) {
        var ty = typeOf(here);
        id = 'L' + (++S.seq);
        r = S.recs[id] = {id: id, type: ty.type, kind: ty.kind, list: ty.list, form: here, f: data.f, t: data.t, files: files,
          created: Date.now(), updated: Date.now(), events: [{text: 'Создан на сайте по ссылке', at: now()}]};
        if (ty.type === 'doc') r.status = ty.kind === 'order' || ty.kind === 'universal' || ty.letter ? 'registered' : ty.kind === 'incoming' ? 'registering' : 'draft';
        if (ty.type === 'task') r.status = 'new';
      } else {
        var e = S.edits[here] || {orig: ORIG, files: {}};
        e.f = data.f; e.t = data.t; e.updated = Date.now();
        Object.keys(files).forEach(function (n) { e.files[n] = files[n]; });
        S.edits[here] = e; r = e;
      }
      if (extra) extra(r);
      return save() ? r : null;
    });
  }

  /* ---------- Формы раздела ---------- */
  var ORIG = null;
  function actionKey(form) {
    var a = form.getAttribute('action');
    return a ? keyOf(new URL(a, location.href).pathname) : here;
  }
  // Действия (кнопки в карточке документа, поручения) — и у строк, добавленных на странице позже
  document.addEventListener('submit', function (e) {
    var form = e.target, m;
    if ((form.getAttribute('method') || '').toLowerCase() !== 'post') return;
    var ak = actionKey(form);
    if ((m = /^(\d+)\/action\/$/.exec(ak))) { e.preventDefault(); docAction(m[1] + '/', form); }
    else if ((m = /^tasks\/(L?\d+)\/act\/$/.exec(ak))) { e.preventDefault(); taskAct(m[1], form); }
  });
  $$('main form[method=post]').forEach(function (form) {
    if (/^(\d+\/action|tasks\/L?\d+\/act)\/$/.test(actionKey(form))) return;
    if (form.hasAttribute('data-local')) localForm(form); else recordForm(form);
  });

  function recordForm(form) {
    ORIG = collect(form);
    var id = localId(), e = S.edits[here];
    if (id) { fill(form, S.recs[id].f); filesNote(form, S.recs[id].files); localBar(form, S.recs[id]); }
    else if (e && !isNewForm(here)) { if (e.orig) ORIG = e.orig; fill(form, e.f); filesNote(form, e.files); }
    form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      var had = (id && S.recs[id].files) || (e && e.files) || {};
      if (!check(form, had)) return;
      var fresh = !id && isNewForm(here);
      saveRecord(form).then(function (r) {
        if (!r) return;
        if (r.type) go(listOf(r), fresh ? 'Сохранено: «' + titleOf(r) + '» добавлено в список.' : 'Изменения сохранены.');
        else {
          var back = $('a.back'), bk = back && linkKey(back);
          go(bk != null ? bk : here, 'Изменения сохранены.');
        }
      });
    });
  }
  function filesNote(form, files) {
    Object.keys(files || {}).forEach(function (n) {
      var el = form.querySelector('input[type=file][name="' + n + '"]'), x = files[n]; if (!el || !x) return;
      var box = el.closest('.field') || el.parentNode, d = document.createElement('div');
      d.className = 'help pb-ds-file';
      d.innerHTML = 'Сохранён файл: <b>' + esc(x.name) + '</b>' + (x.data && /^data:image/.test(x.data) ? '<br><img src="' + x.data + '" alt="" style="max-width:220px;max-height:120px;margin-top:6px;background:#fff;border:1px solid var(--line);border-radius:8px">' : '') + '<br>Чтобы заменить — выберите новый.';
      box.appendChild(d);
    });
  }
  function localBar(form, r) {
    var d = document.createElement('div'); d.className = 'demo-note';
    d.innerHTML = '<span>Запись сохранена ' + esc(fdate(new Date(r.created).toISOString())) + '. Измените поля и нажмите «Сохранить» — правки останутся после перезагрузки.</span> <button type="button" class="linkbtn" data-pbdel="' + r.id + '">Удалить запись</button>';
    form.parentNode.insertBefore(d, form);
  }

  // Приказ (предпросмотр на бланке) и генератор писем: свои обработчики собирают PDF, мы сохраняем запись
  function localForm(form) {
    var id = localId();
    if (id) { fill(form, S.recs[id].f); localBar(form, S.recs[id]); }
    form.addEventListener('submit', function () {
      setTimeout(function () {
        var gen = form.id === 'dfGen';
        if (gen ? $('#gDone') && $('#gDone').hidden : !String((form.elements.title || {}).value || '').trim()) return;
        var number = gen ? ($('#gPaper') || {dataset: {}}).dataset.number : (window.PBBlank && PBBlank.data ? PBBlank.data().number : '');
        saveRecord(form, function (r) { if (r.type && number && !r.number) r.number = number; }).then(function (r) {
          if (!r) return;
          if (!localId() && r.id) history.replaceState(null, '', '#local=' + r.id);
          if (!gen) toast(r.kind === 'universal' ? 'Сохранено: документ добавлен в «Все документы». Ниже — готовый документ.' : 'Сохранено: приказ добавлен в список «Приказы». Ниже — готовый документ на бланке.');
          else { var n = document.createElement('div'); n.className = 'demo-note'; n.textContent = 'Письмо сохранено и добавлено в «Исходящие».'; $('#gDone').prepend(n); }
        });
      }, 0);
    });
  }

  /* ---------- Действия по документу и поручениям ---------- */
  function docAction(k, form) {
    var head = $('.df-dhead'), code = (form.elements.action || {}).value, reason = ((form.elements.reason || {}).value || '').trim();
    if (code === 'comment' && !reason) return;
    var st = S.st[k] || (S.st[k] = {status: head ? head.dataset.st : '', kind: head ? head.dataset.kind : '', events: []});
    var res = afterAction(code, st.kind);
    if (!res) return;
    if (res[0]) st.status = res[0];
    st.events.push({text: code === 'comment' ? reason : res[1], kind: code, reason: code === 'comment' ? '' : reason, at: now()});
    if (save()) go(k, code === 'comment' ? 'Комментарий добавлен.' : 'Сохранено: ' + res[1].toLowerCase() + '.');
  }
  function taskAct(id, form) {
    var act = (form.elements.act || {}).value || '', card = form.closest('.df-task');
    var local = S.recs[id], st = local || S.st['tasks/' + id + '/'] || (S.st['tasks/' + id + '/'] = {status: card ? card.dataset.st : 'new'});
    if (act === 'postpone') {
      var due = form.elements.due.value, reason = form.elements.reason.value.trim();
      if (!due || !reason) { toast('Для переноса срока нужны новая дата и причина.', true); return; }
      if (local) local.f.due = due; else st.due = due;
      st.reason = reason;
    } else if (act === 'rework' && st.status === 'review') st.status = 'rework';
    else if (TASK_NEXT[st.status]) st.status = TASK_NEXT[st.status][0];
    if (save()) go(here, act === 'postpone' ? 'Срок перенесён.' : 'Поручение: статус сохранён.');
  }

  /* ---------- Показ сохранённого ---------- */
  function replaceText(scope, pairs, exact) {
    if (!pairs.length) return;
    var w = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT), n, list = [];
    while ((n = w.nextNode())) list.push(n);
    list.forEach(function (node) {
      if (node.parentNode.closest('form')) return; // значения в формах не трогаем
      var s = node.nodeValue;
      pairs.forEach(function (p) {
        if (exact) { if (s.trim() === p[0]) s = s.replace(p[0], p[1]); }
        else if (s.indexOf(p[0]) >= 0) s = s.split(p[0]).join(p[1]);
      });
      if (s !== node.nodeValue) node.nodeValue = s;
    });
    if (exact) $$('option', scope).forEach(function (o) { pairs.forEach(function (p) { if (o.text.trim() === p[0]) o.text = p[1]; }); });
  }
  function primaryOf(f) { return ['title', 'name', 'subject'].filter(function (n) { return f && n in f; })[0] || Object.keys(f || {})[0]; }

  function applyEdits() {
    var main = $('main');
    Object.keys(S.edits).forEach(function (k) {
      if (k === here) return;
      var e = S.edits[k], subj = k.replace(/edit\/$/, ''), o = (e.orig || {}).t || {}, pairs = [];
      Object.keys(e.t || {}).forEach(function (n) {
        var a = String(o[n] == null ? '' : o[n]), b = String(e.t[n] == null ? '' : e.t[n]);
        if (a.length >= 3 && a !== b && !/^(да|нет)$/.test(a)) pairs.push([a, b]);
      });
      var scopes = [];
      if (here === subj) scopes.push(main);
      else $$('a[href]', main).forEach(function (a) {
        var lk = linkKey(a); if (lk !== subj && lk !== k) return;
        var s = a.closest('tr, article, li, .df-jcard') || a; if (scopes.indexOf(s) < 0) scopes.push(s);
      });
      scopes.forEach(function (s) { replaceText(s, pairs); });
      var pn = primaryOf(e.t), prim = pairs.filter(function (p) { return p[0] === String(o[pn] || ''); });
      if (prim.length) replaceText(main, prim, true);
      var img = e.files && e.files.image && e.files.image.data;
      if (img) {
        scopes.forEach(function (s) {
          var box = $('.df-simg', s); if (!box) return;
          var im = $('img', box); if (im) im.src = img; else box.innerHTML = '<img class="df-sample" src="' + img + '" alt="">';
        });
        var m = /^seals\/(\d+)\/$/.exec(subj);
        if (m) blankImage(e.f.kind, m[1], e.f.owner, img);
      }
    });
  }
  // Образец PNG сразу ставится и на бланк (предпросмотр, PDF, Word письма и приказа)
  function blankImage(kind, sealId, owner, img) {
    var assets = $('#pbAssets'); if (!assets) return;
    var sel = kind === 'signature' ? (owner ? '[data-sign-for="' + owner + '"]' : null) : kind === 'seal' ? '[data-seal-for="' + sealId + '"]' : null;
    if (!sel) return;
    var el = $(sel, assets);
    if (!el) { el = document.createElement('img'); el.setAttribute(kind === 'signature' ? 'data-sign-for' : 'data-seal-for', kind === 'signature' ? owner : sealId); assets.appendChild(el); }
    el.src = img;
  }

  function applyDocStates() {
    Object.keys(S.st).forEach(function (k) {
      if (!/^\d+\/$/.test(k)) return;
      var st = S.st[k];
      if (here === k) renderDetail(st, k);
      $$('main a.doclink[href]').forEach(function (a) {
        if (linkKey(a) !== k) return;
        var tr = a.closest('tr'); if (!tr) return;
        if (tr.dataset.st) { tr.dataset.st = st.status; tr.dataset.g = GROUP[st.status] || 'work'; }
        var b = $('td[data-col="st"] .dst', tr) || $('.dst', tr); if (b) { b.className = 'dst t-' + (TONE[st.status] || 'gray'); b.textContent = STATUS[st.status] || st.status; }
        tr.classList.toggle('dim', st.status === 'cancelled' || st.status === 'archived');
      });
    });
  }
  function renderDetail(st, k) {
    var head = $('.df-dhead'); if (!head) return;
    var b = $('.df-dst .dst', head); if (b) { b.className = 'dst t-' + (TONE[st.status] || 'gray'); b.textContent = STATUS[st.status] || st.status; }
    head.dataset.st = st.status;
    var acts = $('.df-acts', head), menu = $('.df-more-a .dd-menu', head), act = url(k + 'action/');
    if (acts) {
      $$(':scope > form', acts).forEach(function (f) { f.remove(); });
      if (menu) $$(':scope > form', menu).forEach(function (f) { f.remove(); });
      var first = acts.firstChild;
      actions(st.status, st.kind).forEach(function (a) {
        var f = document.createElement('form'); f.method = 'post'; f.setAttribute('action', act);
        f.innerHTML = '<input type="hidden" name="action" value="' + a[0] + '"><input type="hidden" name="reason" value="">' +
          (a[2] === 'danger' ? '<button class="df-danger" data-reason="' + esc(a[1]) + '">' + esc(a[1]) + '</button>'
            : '<button class="btn btn-' + a[2] + ' btn-sm"' + (a[3] ? ' data-reason="' + esc(a[1]) + '"' : '') + '>' + esc(a[1]) + '</button>');
        if (a[2] === 'danger' && menu) menu.appendChild(f); else acts.insertBefore(f, first);
      });
    }
    var hist = $('.df-hist');
    if (hist) {
      var empty = $('li.muted', hist); if (empty && st.events.length) empty.remove();
      st.events.forEach(function (ev) { hist.insertAdjacentHTML('afterbegin', eventLi(ev)); });
      var c = $('[data-tab="history"] .c'); if (c) c.textContent = (+c.textContent || 0) + st.events.length;
    }
  }
  function eventLi(ev) {
    return '<li><span class="dot ' + esc(ev.kind || '') + '"></span><span><b>' + (ev.kind === 'comment' ? 'Комментарий' : 'Статус') + '</b> — ' + esc(ev.text) +
      (ev.reason ? '<em class="df-why">Причина: ' + esc(ev.reason) + '</em>' : '') + '<small>' + esc(ev.at) + ' · сохранено на сайте по ссылке</small></span></li>';
  }

  /* ---------- Поручения ---------- */
  function applyTasks() {
    var board = $('.df-board'); if (!board) return;
    var cols = $$('.df-col', board);
    recs('task').forEach(function (r) { cols[0] && cols[0].insertAdjacentHTML('afterbegin', taskCard(r)); });
    $$('.df-task', board).forEach(function (card) {
      var id = card.dataset.task, r = S.recs[id], st = r || S.st['tasks/' + id + '/'];
      if (!st) return;
      var status = st.status, col = cols[TASK_COL[status] != null ? TASK_COL[status] : 0];
      card.dataset.st = status;
      if (col && card.parentNode !== col) col.insertBefore(card, $('.df-task', col) || null);
      var nx = TASK_NEXT[status], btn = $('.df-task-a > form button', card), acts = $('.df-task-a', card);
      if (acts && !nx && status !== 'review') acts.remove();
      else if (btn && nx) btn.textContent = nx[1];
      var due = st.due || (r && r.f.due);
      if (due) { var d = $('.df-due', card); if (d) d.innerHTML = icon('clock') + ' ' + fdate(due).slice(0, 5); }
      if (st.reason) { var p = $('.pb-pp', card) || card.appendChild(Object.assign(document.createElement('small'), {className: 'muted pb-pp'})); p.textContent = 'Срок перенесён: ' + st.reason; }
      var h = $('.df-task-h', card); if (h) { $$('.pb-tst', h).forEach(function (x) { x.remove(); }); if (status === 'rework') h.insertAdjacentHTML('beforeend', '<span class="dst t-bad pb-tst">на доработке</span>'); else if (status === 'accepted') h.insertAdjacentHTML('beforeend', '<span class="dst t-blue pb-tst">принято</span>'); }
    });
    cols.forEach(function (c) {
      var n = $$('.df-task', c).length, e = $('.df-colempty', c), s = $('header span', c);
      if (s) s.textContent = n; if (e) e.hidden = n > 0;
    });
  }
  function taskCard(r) {
    var f = r.f, t = r.t, act = url('tasks/' + r.id + '/act/'), nx = TASK_NEXT[r.status];
    return '<article class="df-task" data-task="' + r.id + '" data-st="' + r.status + '" data-who="' + esc(f.assignee) + '" data-q="' + esc((titleOf(r) + ' ' + (t.assignee || '')).toLowerCase()) + '">' +
      '<div class="df-task-h"><small>новое · на сайте по ссылке</small></div><b>' + esc(titleOf(r)) + '</b>' +
      (t.document ? '<small class="muted">' + esc(t.document) + '</small>' : '') +
      '<div class="df-task-f"><span class="av lt">' + esc((t.assignee || '?').charAt(0)) + '</span><span class="who">' + esc(t.assignee || '—') + '</span>' +
      '<span class="df-due">' + icon('clock') + ' ' + esc(fdate(f.due).slice(0, 5)) + '</span></div>' +
      '<div class="df-task-a">' + (nx ? '<form method="post" action="' + act + '"><button class="btn btn-ghost btn-sm">' + nx[1] + '</button></form>' : '') +
      '<details class="df-pp"><summary>Перенести</summary><form method="post" action="' + act + '"><input type="hidden" name="act" value="postpone"><input type="date" name="due" required><input name="reason" placeholder="Причина" required><button class="btn btn-primary btn-sm">OK</button></form></details>' +
      '<a class="btn btn-ghost btn-sm" href="' + recUrl(r) + '">' + icon('edit') + 'Изменить</a></div></article>';
  }

  /* ---------- Новые записи в списках ---------- */
  function rowActs(r) {
    return '<td class="r nowrap"><a class="rowedit" href="' + recUrl(r) + '" title="Изменить">' + icon('edit') + '</a> <button type="button" class="rowedit" data-pbdel="' + r.id + '" title="Удалить" aria-label="Удалить">' + icon('x') + '</button></td>';
  }
  function dueOf(d) {
    if (!d) return ['', '9999'];
    var days = Math.round((new Date(d) - new Date(today())) / 864e5);
    return [days < 0 ? 'overdue' : days <= 3 ? 'soon' : 'has', d];
  }
  function docRows() {
    var table = $('.df-list .df-table'); if (!table) return;
    var tb = $('tbody', table), cols = $$('thead th', table).map(function (th) { return th.dataset.col || ''; });
    var only = {'orders/': 'order', 'letters/': 'incoming', 'letters/outgoing/': 'outgoing', 'letters/internal/': 'internal', 'contracts/': 'contract'}[here];
    if (!only && here !== 'all/') return;
    recs('doc').filter(function (r) { return !only || r.kind === only; }).reverse().forEach(function (r) {
      var f = r.f, t = r.t, title = titleOf(r), due = dueOf(f.due_date), st = r.status || 'draft';
      var cells = cols.map(function (c) {
        switch (c) {
          case 'doc': return '<td data-label="Документ" data-col="doc"><div class="on"><span class="dic dk-' + r.kind + '">' + icon(KIND_ICON[r.kind] || 'file') + '</span><div><a class="doclink" href="' + recUrl(r) + '">' + esc(title) + '</a><small>' + esc(KIND[r.kind] || 'Документ') + (f.subtype ? ' · ' + esc(f.subtype) : '') + ' · сохранено на сайте по ссылке</small></div></div></td>';
          case 'num': return '<td data-label="Номер и дата" data-col="num" class="nowrap"><div>' + (r.number ? '<b class="df-num">№ ' + esc(r.number) + '</b>' : '<span class="muted">без номера</span>') + '<small class="block muted">' + esc(fdate(f.doc_date || today())) + '</small></div></td>';
          case 'money': return '<td data-label="Сумма и оплата" data-col="money" class="r df-money"><div><b>' + esc(f.amount || '0') + ' ₸</b><small>' + esc(f.counterparty || '') + '</small></div></td>';
          case 'term': return '<td data-label="Срок действия" data-col="term" class="nowrap">' + (f.valid_until ? esc(fdate(f.valid_from) || '…') + ' – ' + esc(fdate(f.valid_until)) : '<span class="muted">—</span>') + '</td>';
          case 'obj': return '<td data-label="Объект" data-col="obj">' + esc(t.construction_object || t.object || 'по компании') + '</td>';
          case 'exec': return '<td data-label="Исполнение" data-col="exec"><span class="muted small">поручений нет</span></td>';
          case 'cp': return '<td data-label="Контрагент и объект" data-col="cp"><div class="df-cp">' + esc(f.counterparty || f.addressee || '') + ((t.construction_object || t.object) ? '<small>' + esc(t.construction_object || t.object) + '</small>' : '') + (!(f.counterparty || f.addressee || t.construction_object || t.object) ? '<span class="muted">—</span>' : '') + '</div></td>';
          case 'resp': return '<td data-label="Ответственный" data-col="resp">' + esc(t.responsible || t.signer || '—') + '</td>';
          case 'st': return '<td data-label="Статус" data-col="st"><div class="df-stc">' + badge(st) + '</div></td>';
          case 'due': return '<td data-label="Срок" data-col="due" class="nowrap">' + (f.due_date ? esc(fdate(f.due_date)) : '<span class="muted">—</span>') + '</td>';
          case 'case': return '<td data-label="Дело" data-col="case">' + esc((t['case'] || '').split(' ')[0] || '—') + '</td>';
          case 'file': var fl = r.files && (r.files.file || r.files.files); return '<td data-label="Файл" data-col="file" class="dl">' + (fl ? (fl.data ? '<a class="btn-dl" href="' + fl.data + '" download="' + esc(fl.name) + '">' + icon('download') + 'Скачать</a>' : esc(fl.name)) : '<span class="muted small">нет файла</span>') + '</td>';
          default: return rowActs(r);
        }
      }).join('');
      var q = [r.number, title, f.counterparty, f.addressee, t.construction_object, t.responsible, f.keywords, f.summary, f.body].join(' ').toLowerCase();
      tb.insertAdjacentHTML('afterbegin', '<tr data-local="' + r.id + '" data-kind="' + r.kind + '" data-g="' + (GROUP[st] || 'work') + '" data-st="' + st + '" data-resp="' + esc(f.responsible || '') +
        '" data-obj="' + esc(f.construction_object || f.object || '') + '" data-cp="' + esc(f.counterparty || '') + '" data-dep="' + esc(f.department || '') + '" data-case="' + esc(f['case'] || '') +
        '" data-date="' + esc(f.doc_date || today()) + '" data-due="' + due[0] + '" data-duev="' + due[1] + '" data-miss="" data-amount="' + esc(parseFloat(f.amount) || 0) + '" data-left="99999" data-title="' + esc(title.toLowerCase()) + '" data-q="' + esc(q) + '">' + cells + '</tr>');
    });
  }
  function sealCards() {
    var grid = $('.df-sgrid'); if (!grid) return;
    recs('seal').forEach(function (r) {
      var img = r.files.image && r.files.image.data, f = r.f, t = r.t;
      grid.insertAdjacentHTML('afterbegin', '<article class="df-scard' + (f.is_active === false ? ' dim' : '') + '" data-local="' + r.id + '"><div class="df-simg k-' + esc(f.kind) + '">' +
        (img ? '<img class="df-sample" src="' + img + '" alt="">' : '<span class="ring"><span>PARAMOUNT<br>BUILDINGS</span></span>') + '</div>' +
        '<div class="dt"><b>' + esc(titleOf(r)) + '</b><small>' + esc(t.kind || '') + ' · хранит ' + esc(t.owner || '—') + '</small><small>' + esc(f.location || '') + '</small>' +
        '<div class="tags">' + (f.is_active === false ? '<span>не действует</span>' : '<span class="t-ok">на месте</span>') + '<span>сохранено на сайте по ссылке</span></div>' +
        '<small class="muted">Доступ: ' + esc(f.access || '—') + '</small><small>' + (img ? 'Образец PNG · <a href="' + recUrl(r) + '">заменить</a>' : '<a href="' + recUrl(r) + '">Загрузить образец PNG</a>') + ' · <button type="button" class="linkbtn" data-pbdel="' + r.id + '">удалить</button></small></div>' +
        '<a class="rowedit" href="' + recUrl(r) + '" title="Изменить">' + icon('edit') + '</a></article>');
    });
  }
  function caseRows() {
    if (here !== 'cases/') return;
    recs('case').forEach(function (r) {
      var f = r.f, t = r.t, code = String(f.index || '').slice(0, 2), sec = null;
      $$('main section.card').forEach(function (s) { var h = $('header h3', s); if (h && h.textContent.trim().indexOf(code + ' ') === 0) sec = s; });
      var tb = sec ? $('tbody', sec) : null;
      if (!tb) {
        var last = $$('main section.card').pop(), html = '<section class="card flat"><header><h3>' + esc(code || '—') + ' · Новые дела</h3></header><table class="otable"><thead><tr><th>Индекс и заголовок дела</th><th>Срок хранения / № статьи</th><th>Примечание</th><th>Ответственный</th><th>Документов</th><th>Статус</th><th></th></tr></thead><tbody></tbody></table></section>';
        if (last) last.insertAdjacentHTML('afterend', html); else $('main').insertAdjacentHTML('beforeend', html);
        tb = $('tbody', $$('main section.card').filter(function (s) { return $('header h3', s).textContent.indexOf(code + ' ') === 0 || !code; }).pop());
      }
      tb.insertAdjacentHTML('beforeend', '<tr data-local="' + r.id + '"><td data-label="Дело"><div class="on"><span class="dic">' + icon('folder') + '</span><div><b>' + esc(f.index) + ' · ' + esc(f.title) + '</b><small>' + esc(f.year) + ' год' + (f.doc_types ? ' · ' + esc(f.doc_types) : '') + (f.location ? ' · ' + esc(f.location) : '') + ' · сохранено на сайте по ссылке</small></div></div></td>' +
        '<td data-label="Срок хранения" class="nowrap"><div>' + esc(f.retention || '') + (f.basis ? '<small class="block muted">' + esc(f.basis) + '</small>' : '') + '</div></td><td data-label="Примечание">' + esc(f.note || '—') + '</td>' +
        '<td data-label="Ответственный">' + esc(t.responsible || '—') + '</td><td data-label="Документов"><b>0</b></td><td data-label="Статус"><span class="dst t-blue">' + esc(t.status || 'Открыто') + '</span></td>' + rowActs(r) + '</tr>');
    });
  }
  function journalCards() {
    var grid = $('.df-jgrid'); if (!grid) return;
    recs('journal').forEach(function (r) {
      var f = r.f, ex = (f.prefix || '') + (f.prefix ? (f.separator || '-') : '') + (f.use_year ? new Date().getFullYear() + (f.separator || '-') : '') + '1'.padStart(+f.digits || 1, '0') + (f.suffix ? (f.separator || '-') + f.suffix : '');
      grid.insertAdjacentHTML('beforeend', '<a class="df-jcard" href="' + recUrl(r) + '" data-local="' + r.id + '"><div class="df-jh"><span class="dic dk-' + esc(f.kind) + '">' + icon('table') + '</span><div><b>' + esc(titleOf(r)) + '</b><small>' + esc(r.t.kind || '') + (f.is_active === false ? ' · не активен' : '') + '</small></div></div>' +
        '<div class="df-jn"><span>Следующий номер</span><code>' + esc(ex) + '</code></div><div class="df-jf"><span><b>0</b> в этом году</span><span>всего 0</span></div><small class="muted">сохранено на сайте по ссылке</small></a>');
    });
  }
  function templateRows() {
    if (here !== 'templates/') return;
    var tb = $('main section.card table.otable tbody'); if (!tb) return;
    recs('template').forEach(function (r) {
      var f = r.f, t = r.t;
      tb.insertAdjacentHTML('afterbegin', '<tr data-local="' + r.id + '"><td data-label="Шаблон"><div class="on"><span class="dic">' + icon('layers') + '</span><div><b>' + esc(titleOf(r)) + '</b><small>' + esc(f.code || '') + ' · ' + esc(f.access || '') + ' · сохранено на сайте по ссылке</small></div></div></td>' +
        '<td data-label="Категория">' + esc(t.category || '') + '</td><td data-label="Версия" class="nowrap">v' + esc(f.version || '1') + (f.active_from ? ' · с ' + esc(fdate(f.active_from)) : '') + '</td><td data-label="Автор">' + esc(t.author || '—') + '</td><td data-label="Переменные"></td><td data-label="Использован">0 раз</td>' + rowActs(r) + '</tr>');
    });
  }
  // Любая другая форма раздела (и будущие): записи показываются карточкой на странице своего списка
  function genericPanel() {
    var mine = here === '' ? recs() : recs().filter(function (r) { return listOf(r) === here && !{doc: 1, task: 1, 'case': 1, journal: 1, template: 1, seal: 1}[r.type]; });
    if (!mine.length) return;
    var nav = $('.df-tabs'); if (!nav) return;
    nav.insertAdjacentHTML('afterend', '<section class="card flat pb-ds-panel"><header><h3>Сохранено на сайте по ссылке</h3><span class="muted">' + mine.length + '</span></header><ul class="doclist">' +
      mine.slice(0, 12).map(function (r) {
        return '<li><span class="dic' + (r.kind ? ' dk-' + r.kind : '') + '">' + icon(r.kind ? KIND_ICON[r.kind] || 'file' : 'file') + '</span><div class="dt"><a class="doclink" href="' + recUrl(r) + '">' + esc(titleOf(r)) + '</a><small>' +
          esc(r.type === 'doc' ? KIND[r.kind] || 'Документ' : TYPE_NAME[r.type] || 'Запись') + (r.status && STATUS[r.status] ? ' · ' + esc(STATUS[r.status]) : '') + ' · ' + esc(fdate(new Date(r.updated).toISOString())) + '</small></div></li>';
      }).join('') + '</ul></section>');
  }
  // Новые образцы — и в генераторе письма (выбор печати, подпись подписанта)
  function letterSeals() {
    recs('seal').forEach(function (r) {
      var img = r.files.image && r.files.image.data; if (!img) return;
      if (r.f.kind === 'seal') {
        var sel = $('#gSeal');
        if (sel && !$('option[value="' + r.id + '"]', sel)) { var o = document.createElement('option'); o.value = r.id; o.textContent = titleOf(r); sel.appendChild(o); }
      }
      blankImage(r.f.kind, r.id, r.f.owner, img);
    });
  }

  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('[data-pbdel]'); if (!b) return;
    e.preventDefault();
    var r = S.recs[b.dataset.pbdel]; if (!r || !window.confirm('Удалить «' + titleOf(r) + '»?')) return;
    delete S.recs[r.id];
    if (save()) go(listOf(r), 'Запись удалена.');
  });

  docRows(); sealCards(); caseRows(); journalCards(); templateRows(); applyTasks(); genericPanel(); letterSeals();
  applyEdits(); applyDocStates();
  window.PBDocs = {state: function () { return S; }};
})();
