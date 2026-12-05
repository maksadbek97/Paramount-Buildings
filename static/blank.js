/* Документ на фирменном бланке в браузере: предпросмотр, PDF и DOCX из того, что ввёл человек.
   Раскладка страницы повторяет docflow/pdf.py (A4 = 1240 × 1754 точек при 150 dpi), DOCX — docflow/blank_docx.py:
   берём файл утверждённого бланка (шапка, логотип, водяной знак) и подставляем в тело номер, дату и текст.
   Весь текст документа — Arial 12 pt. Работает и в статической демо-версии, без сервера. */
(function () {
  var W = 1240, H = 1754, M = 88, PT = 25, HEAD = 16, LH = 38, SUBJECT_TOP = 150, PLAIN_TOP = 150;
  var INK = 'rgb(40,48,66)', SEAL = 'rgb(36,74,170)', LINE = 'rgb(47,74,110)', GRAY = 'rgb(110,120,140)';
  var FONT = 'Arial, "Liberation Sans", Helvetica, sans-serif';
  var MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'];
  var DOCX_MIME = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';

  function font(size, bold, italic) { return (italic ? 'italic ' : '') + (bold ? 'bold ' : '') + size + 'px ' + FONT; }
  var EXEC_PT = 23; // строка исполнителя «Исп: … Тел: …» — 11 pt курсивом (как EXEC_PT в pdf.py)

  function data() {
    var el = document.getElementById('pbBlankData');
    try { return el ? JSON.parse(el.textContent) : {}; } catch (e) { return {}; }
  }

  /* ---------- Текст ---------- */
  function dateWords(dt) {
    var p = String(dt || '').split('.');
    if (p.length !== 3 || !MONTHS[+p[1] - 1]) return dt || '';
    return '«' + p[0] + '» ' + MONTHS[+p[1] - 1] + ' ' + p[2] + ' г.';
  }
  function shortName(full) { // Балтаев Нурбек Шарипжанулы -> Балтаев Н. Ш.
    var p = String(full || '').trim().split(/\s+/).filter(Boolean);
    if (!p.length) return '';
    return p[0] + (p.length > 1 ? ' ' + p.slice(1, 3).map(function (x) { return x[0] + '.'; }).join(' ') : '');
  }
  function orderText(summary) { // как order_text() на сервере: основание и пункты «1. …»
    var basis = [], points = [];
    String(summary || '').split('\n').forEach(function (line) {
      line = line.trim();
      if (!line || ['ПРИКАЗЫВАЮ', 'БҰЙЫРАМЫН'].indexOf(line.replace(/:+$/, '').toUpperCase()) >= 0) return;
      var m = line.match(/^\d+[.)]\s*(.+)$/);
      if (m) points.push(m[1]); else if (points.length) points.push(line); else basis.push(line);
    });
    if (!points.length) { points = basis; basis = []; }
    return {basis: basis.join(' '), points: points};
  }
  function plain(t) { return String(t || '').replace(/\*\*/g, ''); } // тема и адресат и так жирные
  function boldWords(text) { // **так** — жирным, звёздочки не печатаются (как bold_words в pdf.py)
    var out = [];
    String(text).split('**').forEach(function (seg, k) {
      seg.split(/\s+/).filter(Boolean).forEach(function (w) { out.push([w, k % 2 === 1]); });
    });
    return out;
  }
  function wrap(ctx, text, fnt, width) {
    ctx.font = fnt;
    var rows = [];
    String(text).split('\n').forEach(function (para) {
      var line = '';
      para.split(/\s+/).filter(Boolean).forEach(function (word) {
        var test = (line + ' ' + word).trim();
        if (ctx.measureText(test).width <= width) line = test;
        else { if (line) rows.push(line); line = word; }
      });
      rows.push(line);
    });
    return rows;
  }

  /* ---------- Картинки бланка ---------- */
  function loaded(el) {
    if (!el) return Promise.resolve(null);
    if (!el._pbReady) el._pbReady = new Promise(function (ok) {
      if (el.complete) return ok(el.naturalWidth ? el : null);
      el.addEventListener('load', function () { ok(el); });
      el.addEventListener('error', function () { ok(null); });
    });
    return el._pbReady;
  }
  function img(id) { return loaded(document.getElementById(id)); }
  // Образцы подписи и печати (PNG с прозрачным фоном) из «Образцов подписи и печати»
  function signImg(doc) {
    var el = doc.sign && doc.signerId ? document.querySelector('[data-sign-for="' + doc.signerId + '"]') : null;
    return loaded(el);
  }
  function sealImg(doc) {
    if (!doc.seal) return Promise.resolve(null);
    var el = (doc.sealId && document.querySelector('[data-seal-for="' + doc.sealId + '"]')) || document.querySelector('[data-seal-default]');
    return loaded(el);
  }
  // Центр и наибольший размер образцов на листе — как SEAL_BOX / SIGN_BOX в pdf.py
  var PLACES = {seal: [M + 330, 10, 250, 250], sign: [W - M - 445, -10, 300, 200]};
  // Документ по шаблону: подпись и печать у строки с ____ (как TPL_PLACES в pdf.py)
  var TPL_PLACES = {sign: [M + 215, 2, 260, 160], seal: [M + 560, 8, 240, 240]};
  var TPL_TOP = 440, TPL_NEXT_TOP = 130, TPL_BOTTOM = H - 200;
  // Место, куда образец перетащили в предпросмотре: [x, y, ширина, высота] в точках листа (как mark_box в pdf.py)
  function markBox(doc, key) {
    var b = doc.marks && doc.marks[key];
    if (!b || b.length !== 4 || b.some(function (v) { return typeof v !== 'number' || !isFinite(v); })) return null;
    return b[2] >= 10 && b[3] >= 10 ? b : null;
  }
  // Где стоит образец: {x, dy, w, h, page}; page — dy отсчитан от верха листа, иначе от строки подписи
  function fit(el, key, doc) {
    var places = doc && doc.kind === 'template' ? TPL_PLACES : PLACES;
    var m = doc && markBox(doc, key), b = m ? [m[0] + m[2] / 2, m[1] + m[3] / 2, m[2], m[3]] : places[key];
    var k = Math.min(b[2] / el.naturalWidth, b[3] / el.naturalHeight);
    var w = el.naturalWidth * k, h = el.naturalHeight * k;
    return {x: b[0] - w / 2, dy: b[1] - h / 2, w: w, h: h, page: !!m};
  }
  function fontsReady() { return document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve(); }

  /* ---------- Рисование страницы ---------- */
  function text(ctx, t, x, y, size, bold, align, color, italic) {
    ctx.font = font(size, bold, italic); ctx.fillStyle = color || INK; ctx.textAlign = align || 'left';
    ctx.fillText(t, x, y);
  }
  function letterhead(ctx, d, logo, mark) {
    if (mark) { var w = 1750; ctx.drawImage(mark, -128, 475, w, w * mark.naturalHeight / mark.naturalWidth); }
    if (logo) ctx.drawImage(logo, M - 8, 70, 590, 590 * logo.naturalHeight / logo.naturalWidth);
    (d.header || []).forEach(function (col) {
      var y = 240;
      col[1].forEach(function (t, i) { text(ctx, t, col[0], y, HEAD, i === 0 && col[0] !== 552, 'left', 'rgb(20,24,36)'); y += 25; });
    });
    ctx.strokeStyle = LINE; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(M, 366); ctx.lineTo(W - M, 366); ctx.stroke(); // линия ровно по полям текста
    return 410;
  }
  function numberLine(ctx, x, y, number, dt) {
    text(ctx, '№ ' + (number || '___________________'), x, y, PT);
    text(ctx, dt ? dateWords(dt) : '«___» ___________ 20__ г.', x, y + LH, PT);
  }
  function body(ctx, y, paras, maxY) { // абзацы по ширине между полями, красная строка (как _body в pdf.py)
    ctx.font = font(PT); var space = ctx.measureText(' ').width, width = W - 2 * M;
    function measure(w, b) { ctx.font = font(PT, b); return ctx.measureText(w).width; }
    for (var k = 0; k < paras.length; k++) {
      var para = paras[k]; if (!para || !String(para).trim()) continue;
      var words = boldWords(para), wholeBold = /^\s*\*\*/.test(para) && words.every(function (x) { return x[1]; });
      var indent = wholeBold ? 0 : 40, lines = [], cur = [], curW = 0;
      words.forEach(function (x) {
        var w = measure(x[0], x[1]), avail = width - (lines.length ? 0 : indent);
        if (cur.length && curW + space + w > avail) { lines.push([lines.length ? 0 : indent, cur, true]); cur = []; curW = 0; }
        cur.push([x[0], x[1], w]); curW += (cur.length > 1 ? space : 0) + w;
      });
      if (cur.length) lines.push([lines.length ? 0 : indent, cur, false]);
      for (var i = 0; i < lines.length; i++) {
        if (y > maxY) { text(ctx, '…', M, y, PT); return y + 36; }
        var x0 = lines[i][0], row = lines[i][1], gaps = row.length - 1, sum = 0;
        row.forEach(function (r) { sum += r[2]; });
        var extra = lines[i][2] && gaps ? (width - x0 - sum - space * gaps) / gaps : 0, x = M + x0;
        row.forEach(function (r) { text(ctx, r[0], x, y, PT, r[1]); x += r[2] + space + extra; });
        y += Math.floor(PT * 1.5);
      }
      y += 16;
    }
    return y;
  }
  function signature(ctx, x, y) {
    ctx.strokeStyle = SEAL; ctx.lineCap = 'round'; ctx.lineJoin = 'round'; ctx.lineWidth = 4; ctx.beginPath();
    for (var i = 0; i < 60; i++) {
      var t = i / 59, px = x + t * 210, py = y + 22 * Math.sin(t * 9) * (1 - t * .6) - t * 18;
      if (i) ctx.lineTo(px, py); else ctx.moveTo(px, py);
    }
    ctx.stroke(); ctx.lineWidth = 3; ctx.beginPath(); ctx.moveTo(x + 40, y + 26); ctx.lineTo(x + 230, y - 8); ctx.stroke();
  }
  function seal(ctx, cx, cy, d) {
    var r = 118, col = 'rgba(36,74,170,.8)';
    ctx.save(); ctx.translate(cx, cy); ctx.rotate(12 * Math.PI / 180);
    ctx.strokeStyle = col; ctx.fillStyle = col;
    [[r, 6], [r - 16, 2], [52, 2]].forEach(function (c) { ctx.lineWidth = c[1]; ctx.beginPath(); ctx.arc(0, 0, c[0], 0, 2 * Math.PI); ctx.stroke(); });
    var s = String(d.company || '').toUpperCase() + ' · БИН ' + (d.bin || '') + ' · АСТАНА · ';
    ctx.font = font(17, true); ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    for (var i = 0; i < s.length; i++) {
      var a = 2 * Math.PI * i / s.length - Math.PI / 2;
      ctx.save(); ctx.translate((r - 32) * Math.cos(a), (r - 32) * Math.sin(a)); ctx.rotate(a + Math.PI / 2); ctx.fillText(s[i], 0, 0); ctx.restore();
    }
    ctx.font = font(18, true); ctx.fillText('PARAMOUNT', 0, -12); ctx.fillText('BUILDINGS', 0, 12);
    ctx.restore(); ctx.textBaseline = 'top';
  }
  function signAndSeal(ctx, d, y, doc) {
    doc._boxes = {};
    [['seal', doc._sealImg], ['sign', doc._signImg]].forEach(function (m) {
      var key = m[0], el = m[1];
      if (!doc[key]) return;
      if (!el) { if (key === 'seal') seal(ctx, M + 330, y + 10, d); else signature(ctx, W - M - 560, y + 6); return; }
      var f = fit(el, key, doc), top = f.page ? f.dy : y + f.dy;
      doc._boxes[key] = {x: f.x, y: top, w: f.w, h: f.h, src: el.src};
      if (!doc.liveMarks) ctx.drawImage(el, f.x, top, f.w, f.h); // в редакторе образцы лежат поверх листа отдельно
    });
  }
  function blankNo(ctx, doc) { if (doc.blankNumber) text(ctx, doc.blankNumber, W - M, H - 112, PT, false, 'right'); }

  // Письмо и универсальный документ; doc.blank === false — чистый лист без шапки бланка (как letterhead=False в pdf.py)
  function drawLetter(ctx, d, doc) {
    var plainSheet = doc.blank === false, y = plainSheet ? PLAIN_TOP : letterhead(ctx, d, doc._logo, doc._mark), ay = y;
    numberLine(ctx, M, y, doc.number, doc.date);
    wrap(ctx, plain(doc.addressee), font(PT, true), 470).forEach(function (row) { text(ctx, row, W - M - 470, ay, PT, true); ay += LH; });
    y = Math.max(y + SUBJECT_TOP, ay + 50); // тема — с отступом от номера, даты и адресата
    wrap(ctx, plain(doc.subject), font(PT, true), W - 2 * M).forEach(function (row) { text(ctx, row, W / 2, y, PT, true, 'center'); y += LH; }); // тема по центру
    y = body(ctx, y + LH, doc.paragraphs || [], H - 470); // пустая строка между темой и текстом
    var att = doc.attachments || [];
    if (att.length) {
      y += 6; text(ctx, 'Приложения:', M, y, PT, true); y += LH;
      att.forEach(function (a, i) { wrap(ctx, (i + 1) + '. ' + a, font(PT), W - 2 * M - 20).forEach(function (row) { text(ctx, row, M + 20, y, PT); y += LH; }); });
    }
    y = Math.max(y + 50, H - 450);
    text(ctx, doc.signerPos || '', M, y, PT, true);
    text(ctx, doc.signerName || '', W - M, y, PT, true, 'right');
    signAndSeal(ctx, d, y, doc);
    if (!plainSheet) blankNo(ctx, doc);
    if (doc.executor) text(ctx, 'Исп: ' + doc.executor, M, H - 150, EXEC_PT, false, 'left', INK, true);
    if (doc.executorPhone) text(ctx, 'Тел: ' + doc.executorPhone.replace(/[\s-]/g, ''), M, H - 112, EXEC_PT, false, 'left', INK, true);
  }
  function drawOrder(ctx, d, doc) {
    var y = letterhead(ctx, d, doc._logo, doc._mark) + 30;
    text(ctx, 'БҰЙРЫҚ', M, y, PT, true); text(ctx, 'ПРИКАЗ', W - M, y, PT, true, 'right');
    numberLine(ctx, M, y + 58, doc.number, doc.date);
    y += 190;
    wrap(ctx, plain(doc.title), font(PT, true), 760).forEach(function (row) { text(ctx, row, M + 60, y, PT, true); y += LH; });
    var paras = (doc.basis ? [doc.basis] : []).concat(['**ПРИКАЗЫВАЮ:'], (doc.points || []).map(function (p, i) { return (i + 1) + '. ' + p; }));
    y = body(ctx, y + LH, paras, H - 470);
    y = Math.max(y + 60, H - 430);
    text(ctx, doc.signerPos || '', M + 60, y, PT, true);
    text(ctx, doc.signerName || '', W - M, y, PT, true, 'right');
    signAndSeal(ctx, d, y, doc);
    blankNo(ctx, doc);
  }

  /* ---------- Документ по шаблону (кадровые документы): строки как в шаблоне, несколько страниц ---------- */
  // Разметка — как parse() в objects/stafftemplates.py
  var RIGHT_BLOCK = 520; // ширина шапки справа (<div align="right">), как RIGHT_BLOCK в stafftemplates.py
  var LETTER_RE = /[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]/;
  function parseTemplate(t) {
    var out = [], align = null, signed = false;
    String(t || '').replace(/\r/g, '').split('\n').forEach(function (raw) {
      var line = raw.trim(), m = /^<div\s+align\s*=\s*["']?(center|right|left)["']?\s*>/i.exec(line);
      if (m) { align = m[1].toLowerCase(); line = line.slice(m[0].length).trim(); }
      var close = /<\/div>\s*$/i.test(line);
      line = line.replace(/<\/div>\s*$/i, '').replace(/<\/?(?:div|p|b|strong|center|br)\b[^>]*>/gi, '').trim();
      if (!line) { if (!m && !close) out.push({gap: true}); if (close) align = null; return; }
      var bare = line.replace(/\*\*/g, ''), upper = LETTER_RE.test(bare) && bare === bare.toUpperCase() && !/^[№\d«"]/.test(bare) && !/\d/.test(bare);
      var it = {text: line, align: 'left', bold: false, indent: false, sign: false};
      if (align) { it.align = align; it.bold = align === 'center' || align === 'right'; }
      else if (upper) { it.bold = true; it.align = /:$/.test(bare) ? 'left' : 'center'; }
      else if (/^\d+[.)]\s/.test(bare) || bare.length > 70) { it.align = 'both'; it.indent = true; }
      if (!signed && /_{10,}/.test(bare)) it.sign = signed = true;
      out.push(it);
      if (close) align = null;
    });
    return out;
  }
  function layoutWords(words, measure, space, width, first) { // как layout() в pdf.py
    var lines = [], cur = [], curW = 0;
    words.forEach(function (x) {
      var w = measure(x[0], x[1]), avail = width - (lines.length ? 0 : first);
      if (cur.length && curW + space + w > avail) { lines.push([lines.length ? 0 : first, cur, true]); cur = []; curW = 0; }
      cur.push([x[0], x[1], w]); curW += (cur.length > 1 ? space : 0) + w;
    });
    if (cur.length) lines.push([lines.length ? 0 : first, cur, false]);
    return lines;
  }
  function layoutTemplate(ctx, doc) { // как template_layout() в pdf.py
    ctx.font = font(PT); var space = ctx.measureText(' ').width, lh = Math.floor(PT * 1.5);
    function measure(w, b) { ctx.font = font(PT, b); return ctx.measureText(w).width; }
    var pages = [], cur = [], y = doc.blank === false ? PLAIN_TOP : TPL_TOP, signAt = null;
    parseTemplate(doc.text).forEach(function (it) {
      if (it.gap) { y += Math.floor(lh / 2) + 8; return; }
      var words = boldWords(it.text);
      if (it.bold) words = words.map(function (x) { return [x[0], true]; });
      // <div align="right"> — блок шапки справа: строки по левому краю блока (как template_layout() в pdf.py)
      var block = it.align === 'right', width = block ? RIGHT_BLOCK : W - 2 * M, shift = block ? W - 2 * M - RIGHT_BLOCK : 0;
      layoutWords(words, measure, space, width, it.indent ? 40 : 0).forEach(function (l, i) {
        if (y + lh > TPL_BOTTOM && cur.length) { pages.push(cur); cur = []; y = TPL_NEXT_TOP; }
        if (it.sign && i === 0 && !signAt) signAt = [pages.length, y];
        cur.push({y: y, x0: l[0] + shift, row: l[1], justify: l[2] && it.align === 'both', align: block ? 'left' : it.align});
        y += lh;
      });
      y += 8;
    });
    pages.push(cur);
    return {pages: pages, signAt: signAt, space: space};
  }
  function drawTemplate(ctx, d, doc) {
    var L = layoutTemplate(ctx, doc), page = Math.min(doc.page || 0, L.pages.length - 1), plainSheet = doc.blank === false;
    doc._pages = L.pages.length; doc._signPage = L.signAt ? L.signAt[0] : -1; doc._boxes = {};
    if (page === 0 && !plainSheet) letterhead(ctx, d, doc._logo, doc._mark);
    L.pages[page].forEach(function (r) {
      var gaps = r.row.length - 1, total = L.space * gaps;
      r.row.forEach(function (x) { total += x[2]; });
      var extra = r.justify && gaps ? (W - 2 * M - r.x0 - total) / gaps : 0;
      var x = r.align === 'center' ? (W - total) / 2 : r.align === 'right' ? W - M - total : M + r.x0;
      r.row.forEach(function (w) { text(ctx, w[0], x, r.y, PT, w[1]); x += w[2] + L.space + extra; });
    });
    if (L.signAt && L.signAt[0] === page) {
      var y = L.signAt[1];
      [['seal', doc._sealImg], ['sign', doc._signImg]].forEach(function (m) {
        var key = m[0], el = m[1];
        if (!doc[key]) return;
        if (!el) { var c = TPL_PLACES[key]; if (key === 'seal') seal(ctx, c[0], y + c[1], d); else signature(ctx, c[0] - 115, y + c[1] + 6); return; }
        var f = fit(el, key, doc), top = f.page ? f.dy : y + f.dy;
        doc._boxes[key] = {x: f.x, y: top, w: f.w, h: f.h, src: el.src};
        if (!doc.liveMarks) ctx.drawImage(el, f.x, top, f.w, f.h);
      });
    }
    if (page === L.pages.length - 1) {
      if (doc.executor) text(ctx, 'Исп: ' + doc.executor, M, H - 150, EXEC_PT, false, 'left', INK, true);
      if (doc.executorPhone) text(ctx, 'Тел: ' + doc.executorPhone.replace(/[\s-]/g, ''), M, H - 112, EXEC_PT, false, 'left', INK, true);
    }
    if (page === 0 && !plainSheet) blankNo(ctx, doc);
  }
  // Сколько страниц и где подпись — без рисования
  function templateInfo(doc) {
    var ctx = document.createElement('canvas').getContext('2d'), L = layoutTemplate(ctx, doc);
    return {pages: L.pages.length, signPage: L.signAt ? L.signAt[0] : 0};
  }

  function draw(canvas, doc, scale) {
    var d = data();
    scale = scale || 1;
    return Promise.all([img('pbLogo'), img('pbMark'), fontsReady(), signImg(doc), sealImg(doc)]).then(function (r) {
      canvas.width = W * scale; canvas.height = H * scale;
      var ctx = canvas.getContext('2d');
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, W, H); ctx.textBaseline = 'top';
      doc._logo = r[0]; doc._mark = r[1]; doc._signImg = r[3]; doc._sealImg = r[4];
      ({order: drawOrder, template: drawTemplate}[doc.kind] || drawLetter)(ctx, d, doc);
      return canvas;
    });
  }

  /* ---------- PDF: страницы A4 с картинкой листа ---------- */
  function pageCanvases(doc, scale) { // все страницы документа (у документа по шаблону их может быть несколько)
    var first = document.createElement('canvas');
    return draw(first, Object.assign(doc, {page: 0}), scale).then(function () {
      var n = doc.kind === 'template' ? doc._pages || 1 : 1, chain = Promise.resolve([first]);
      for (var i = 1; i < n; i++) (function (i) {
        chain = chain.then(function (list) {
          var c = document.createElement('canvas');
          return draw(c, Object.assign({}, doc, {page: i}), scale).then(function () { list.push(c); return list; });
        });
      })(i);
      return chain;
    });
  }
  function pdfBlob(doc) {
    return pageCanvases(doc, 2).then(function (cs) {
      var enc = function (s) { var u = new Uint8Array(s.length); for (var i = 0; i < s.length; i++) u[i] = s.charCodeAt(i) & 255; return u; };
      var n = cs.length, objs = ['<< /Type /Catalog /Pages 2 0 R >>',
        '<< /Type /Pages /Kids [' + cs.map(function (c, i) { return (3 + i * 3) + ' 0 R'; }).join(' ') + '] /Count ' + n + ' >>'];
      cs.forEach(function (c, i) {
        var bin = atob(c.toDataURL('image/jpeg', 0.9).split(',')[1]), jpg = new Uint8Array(bin.length);
        for (var k = 0; k < bin.length; k++) jpg[k] = bin.charCodeAt(k);
        var o = 3 + i * 3, stream = 'q 595.28 0 0 841.89 0 0 cm /Im0 Do Q';
        objs.push('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] /Resources << /XObject << /Im0 ' + (o + 2) + ' 0 R >> >> /Contents ' + (o + 1) + ' 0 R >>');
        objs.push('<< /Length ' + stream.length + ' >>\nstream\n' + stream + '\nendstream');
        objs.push({jpg: jpg, w: c.width, h: c.height});
      });
      var parts = [enc('%PDF-1.4\n%\xe2\xe3\xcf\xd3\n')], offs = [], pos = parts[0].length;
      objs.forEach(function (o, k) {
        offs.push(pos);
        var chunk = typeof o !== 'string'
          ? [enc((k + 1) + ' 0 obj\n<< /Type /XObject /Subtype /Image /Width ' + o.w + ' /Height ' + o.h + ' /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ' + o.jpg.length + ' >>\nstream\n'), o.jpg, enc('\nendstream\nendobj\n')]
          : [enc((k + 1) + ' 0 obj\n' + o + '\nendobj\n')];
        chunk.forEach(function (p) { parts.push(p); pos += p.length; });
      });
      var size = objs.length + 1;
      var xref = 'xref\n0 ' + size + '\n0000000000 65535 f \n' + offs.map(function (o) { return ('000000000' + o).slice(-10) + ' 00000 n \n'; }).join('');
      parts.push(enc(xref + 'trailer\n<< /Size ' + size + ' /Root 1 0 R >>\nstartxref\n' + pos + '\n%%EOF\n'));
      return new Blob(parts, {type: 'application/pdf'});
    });
  }
  // Картинка JPEG: страницы одна под другой (как template_jpeg в pdf.py)
  function jpegBlob(doc) {
    return pageCanvases(doc, 1).then(function (cs) {
      var out = document.createElement('canvas'); out.width = W; out.height = H * cs.length;
      var ctx = out.getContext('2d'); ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, out.width, out.height);
      cs.forEach(function (c, i) { ctx.drawImage(c, 0, H * i, W, H); });
      return new Promise(function (ok) { out.toBlob(function (b) { ok(b); }, 'image/jpeg', 0.9); });
    });
  }

  /* ---------- DOCX: тот же бланк, тело документа заменяем (как blank_docx.py) ---------- */
  var TOKEN = /<w:p(?:\s[^>]*)?\/>|<w:p[\s>]|<\/w:p>/g;
  function xesc(s) { return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }
  function topParagraphs(b) {
    var out = [], depth = 0, start = 0, m; TOKEN.lastIndex = 0;
    while ((m = TOKEN.exec(b))) {
      var t = m[0];
      if (/\/>$/.test(t)) { if (!depth) out.push(t); }
      else if (t.indexOf('</') === 0) { depth--; if (!depth) out.push(b.slice(start, m.index + t.length)); }
      else { if (!depth) start = m.index; depth++; }
    }
    return out;
  }
  function run(t, bold, italic, size) {
    size = size || 24;
    var rpr = '<w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial"/>' + (bold ? '<w:b/><w:bCs/>' : '') + (italic ? '<w:i/><w:iCs/>' : '') + '<w:sz w:val="' + size + '"/><w:szCs w:val="' + size + '"/></w:rPr>';
    return String(t).split('\t').map(function (chunk, i) {
      return (i ? '<w:r>' + rpr + '<w:tab/></w:r>' : '') + (chunk ? '<w:r>' + rpr + '<w:t xml:space="preserve">' + xesc(chunk) + '</w:t></w:r>' : '');
    }).join('');
  }
  function p(lines, o) {
    o = o || {}; lines = lines === undefined ? [''] : (typeof lines === 'string' ? [lines] : lines);
    var ppr = '<w:pPr>' + (o.tab ? '<w:tabs><w:tab w:val="right" w:pos="9355"/></w:tabs>' : '') +
      '<w:spacing w:after="' + (o.after || 0) + '" w:line="276" w:lineRule="auto"/>' +
      '<w:ind w:left="' + (o.left === undefined ? -851 : o.left) + '"' + (o.first ? ' w:firstLine="' + o.first + '"' : '') + '/>' +
      (o.jc ? '<w:jc w:val="' + o.jc + '"/>' : '') + '</w:pPr>';
    return '<w:p>' + ppr + lines.map(function (l, i) {
      return (i ? '<w:r><w:br/></w:r>' : '') + String(l).split('**').map(function (seg, k) { return run(seg, o.bold || k % 2 === 1, o.italic, o.size); }).join('');
    }).join('') + '</w:p>';
  }
  function numberDate(doc) { return p(['№ ' + (doc.number || '___________________'), doc.date ? dateWords(doc.date) : '«___» ___________ 20__ г.']); }
  var EMU = 6096;
  function anchor(key, rid, el, n, doc) {
    var f = fit(el, key, doc), x = Math.round(f.x * EMU), y = Math.round(f.dy * EMU), w = Math.round(f.w * EMU), h = Math.round(f.h * EMU);
    return '<w:r><w:drawing><wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="' + (251700000 + n) + '" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">' +
      '<wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="page"><wp:posOffset>' + x + '</wp:posOffset></wp:positionH><wp:positionV relativeFrom="' + (f.page ? 'page' : 'paragraph') + '"><wp:posOffset>' + y + '</wp:posOffset></wp:positionV>' +
      '<wp:extent cx="' + w + '" cy="' + h + '"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/><wp:docPr id="' + (9100 + n) + '" name="pb-' + key + '"/><wp:cNvGraphicFramePr/>' +
      '<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">' +
      '<pic:nvPicPr><pic:cNvPr id="' + (9100 + n) + '" name="pb-' + key + '.png"/><pic:cNvPicPr/></pic:nvPicPr><pic:blipFill><a:blip r:embed="' + rid + '"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>' +
      '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="' + w + '" cy="' + h + '"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>';
  }
  function withMarks(par, marks) { if (!marks) return par; var i = par.indexOf('</w:pPr>') + 8; return par.slice(0, i) + marks + par.slice(i); }
  function blankNoPara(num) {
    if (!num) return '';
    return '<w:p><w:pPr><w:framePr w:w="2268" w:h="397" w:hRule="exact" w:hAnchor="page" w:vAnchor="page" w:x="' + (11906 - 850 - 2268) + '" w:y="' + (16838 - 1134 + 120) + '"/><w:jc w:val="right"/></w:pPr>' + run(num) + '</w:p>';
  }
  function executorBox(xml, ex, ph, num) {
    xml = xml.replace(/(<w:t(?:\s[^>]*)?>)([^<]*)(<\/w:t>)/g, function (all, a, t, b) {
      if (/^\s*\d{4,}\s*$/.test(t)) t = num || '';
      else if (t.indexOf('Исп:') === 0) t = ex ? 'Исп: ' + ex : 'Исп:';
      else if (t.indexOf('Тел:') === 0) t = ph ? 'Тел: ' + ph : 'Тел:';
      return a + xesc(t) + b;
    });
    return xml.indexOf('Исп:') >= 0 ? execStyle(xml) : xml;
  }
  // «Исп: … Тел: …» — 11 pt курсивом (как _exec_style в blank_docx.py)
  function execStyle(xml) {
    function sz(x, n) { return x.replace(/(<w:sz(?:Cs)? w:val=")\d+(")/g, '$1' + n + '$2'); }
    function italic(x) {
      return x.replace(/<w:rPr>(?:(?!<\/w:rPr>)[\s\S])*?<\/w:rPr>/g, function (r) {
        return /<w:i\/>/.test(r) ? r : r.replace(/^(<w:rPr>(?:<w:rStyle [^>]*\/>)?(?:<w:rFonts [^>]*\/>)?(?:<w:b\/>)?(?:<w:bCs\/>)?)/, '$1<w:i/><w:iCs/>');
      });
    }
    return sz(xml, 24).replace(/<w:txbxContent>[\s\S]*?<\/w:txbxContent>/g, function (t) { return t.indexOf('Исп:') >= 0 ? italic(sz(t, 22)) : t; });
  }
  function letterBody(paras, doc, marks) {
    var plainSheet = doc.blank === false; // без бланка: надписи бланка («Исп.», номер бланка) не берём
    var anchored = plainSheet ? [] : paras.filter(function (x) { return /<w:drawing|<w:pict|<mc:AlternateContent/.test(x); });
    var keep = anchored.map(function (x) { return executorBox(x, doc.executor, (doc.executorPhone || '').replace(/[\s-]/g, ''), doc.blankNumber); });
    var out = [numberDate(doc)].concat(keep, [p(), p(String(doc.addressee || '').split('\n'), {bold: true, left: 4600}), p(), p(doc.subject || '', {bold: true, jc: 'center', left: -851}), p()]);
    (doc.paragraphs || []).forEach(function (t) { if (t.trim()) out.push(p(t, {jc: 'both', first: 709, after: 60})); });
    if ((doc.attachments || []).length) {
      out.push(p(), p('Приложения:', {bold: true}));
      doc.attachments.forEach(function (a, i) { out.push(p((i + 1) + '. ' + a)); });
    }
    out.push(p(), p(), withMarks(p((doc.signerPos || '') + '\t' + (doc.signerName || ''), {bold: true, tab: true}), marks));
    if (!plainSheet && doc.blankNumber && !anchored.some(function (x) { return />\s*\d{4,}\s*</.test(x); })) out.push(blankNoPara(doc.blankNumber));
    if (plainSheet && (doc.executor || doc.executorPhone)) {
      out.push(p(), p([doc.executor ? 'Исп: ' + doc.executor : '', doc.executorPhone ? 'Тел: ' + doc.executorPhone.replace(/[\s-]/g, '') : ''].filter(Boolean), {italic: true, size: 22}));
    }
    return out.join('');
  }
  function orderBody(paras, doc, marks) {
    var out = [p(), p('БҰЙРЫҚ\tПРИКАЗ', {bold: true, tab: true}), numberDate(doc), p(), p(String(doc.title || '').split('\n'), {bold: true, left: -142}), p()];
    if (doc.basis) out.push(p(doc.basis, {jc: 'both', first: 709}));
    out.push(p('ПРИКАЗЫВАЮ:', {bold: true, first: 709}));
    (doc.points || []).forEach(function (t, i) { out.push(p((i + 1) + '. ' + t, {jc: 'both', first: 709})); });
    out.push(p(), p(), withMarks(p((doc.signerPos || '') + '\t' + (doc.signerName || ''), {bold: true, left: -142, tab: true}), marks));
    out.push(blankNoPara(doc.blankNumber));
    return out.join('');
  }
  var RIGHT_LEFT = 4370; // отступ шапки справа в Word, twip от поля (= RIGHT_LEFT в blank_docx.py)
  function templateBody(paras, doc, marks) { // как template_docx() в blank_docx.py
    var plainSheet = doc.blank === false, items = parseTemplate(doc.text), out = [], first = true;
    // надписи бланка письма («Исп.», номер бланка) оставляем; у бланка приказа там образец подписи — не берём
    var anchored = plainSheet || !doc.keepAnchored ? [] : paras.filter(function (x) { return /<w:drawing|<w:pict|<mc:AlternateContent/.test(x); });
    var keep = anchored.map(function (x) { return executorBox(x, doc.executor, (doc.executorPhone || '').replace(/[\s-]/g, ''), doc.blankNumber); });
    items.forEach(function (it) {
      if (it.gap) { out.push(p()); return; }
      var par = p(it.text, it.align === 'right' ? {bold: it.bold, left: RIGHT_LEFT, after: 60} :
        {bold: it.bold, jc: {center: 'center', both: 'both'}[it.align], first: it.indent ? 709 : 0, after: 60});
      if (it.sign) par = withMarks(par, marks);
      out.push(par);
      if (first) { out = out.concat(keep); first = false; }
    });
    if (!items.some(function (it) { return it.sign; }) && marks) out.push(withMarks(p(), marks));
    if (!plainSheet && doc.blankNumber && !anchored.some(function (x) { return />\s*\d{4,}\s*</.test(x); })) out.push(blankNoPara(doc.blankNumber));
    if (!anchored.length && (doc.executor || doc.executorPhone)) {
      out.push(p(), p([doc.executor ? 'Исп: ' + doc.executor : '', doc.executorPhone ? 'Тел: ' + doc.executorPhone.replace(/[\s-]/g, '') : ''].filter(Boolean), {italic: true, size: 22}));
    }
    return out.join('');
  }
  // Линия под реквизитами в шапке бланка — ровно по полям текста (как header_line() в blank_docx.py)
  function headerLine(h, sect) {
    var g = function (re, def) { var m = sect.match(re); return m ? +m[1] : def; };
    var pw = g(/<w:pgSz[^>]*w:w="(\d+)"/, 11906), left = g(/<w:pgMar[^>]*w:left="(\d+)"/, 1701), right = g(/<w:pgMar[^>]*w:right="(\d+)"/, 850);
    var x0 = -851, x1 = pw - right - left; // твипы от левого поля: тело документа начинается с отступа -851
    return h.replace(/(<wp:anchor[^>]*>(?:(?!<\/wp:anchor>)[\s\S])*?prst="line"(?:(?!<\/wp:anchor>)[\s\S])*?<\/wp:anchor>)/g, function (a) {
      return a.replace(/(<wp:positionH relativeFrom="column"><wp:posOffset>)-?\d+/, '$1' + x0 * 635)
        .replace(/(<wp:extent cx=")\d+/, '$1' + (x1 - x0) * 635).replace(/(<a:ext cx=")\d+/, '$1' + (x1 - x0) * 635);
    }).replace(/(<v:line\b[^>]*?from=")-?[\d.]+pt,([\d.]+pt" to=")-?[\d.]+pt,/g, '$1' + x0 / 20 + 'pt,$2' + x1 / 20 + 'pt,');
  }
  function docxBlob(doc, url) {
    if (!url) return Promise.reject(new Error('Нет файла бланка (DOCX)'));
    if (!window.JSZip) return Promise.reject(new Error('Не загрузилась библиотека DOCX'));
    var zip, imgs = [];
    function bytes(el) { return el ? fetch(el.src).then(function (r) { return r.ok ? r.arrayBuffer() : null; }).catch(function () { return null; }) : Promise.resolve(null); }
    return Promise.all([signImg(doc), sealImg(doc)]).then(function (els) {
      return Promise.all([bytes(els[0]), bytes(els[1])]).then(function (b) {
        if (b[0]) imgs.push(['sign', els[0], b[0]]);
        if (b[1]) imgs.push(['seal', els[1], b[1]]);
      });
    }).then(function () { return fetch(url); })
      .then(function (r) { if (!r.ok) throw new Error('Бланк не найден'); return r.arrayBuffer(); })
      .then(function (buf) { return window.JSZip.loadAsync(buf); })
      .then(function (z) {
        zip = z;
        return Promise.all(['word/document.xml', 'word/_rels/document.xml.rels', '[Content_Types].xml'].map(function (n) { return z.file(n).async('string'); }));
      })
      .then(function (t) {
        var xml = t[0], rels = t[1], types = t[2], marks = '';
        imgs.forEach(function (m, n) {
          var key = m[0], rid = 'rIdPb' + key[0].toUpperCase() + key.slice(1), target = 'media/pb-' + key + '.png';
          rels = rels.replace('</Relationships>', '<Relationship Id="' + rid + '" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="' + target + '"/></Relationships>');
          zip.file('word/' + target, m[2]);
          marks += anchor(key, rid, m[1], n, doc);
        });
        if (imgs.length && types.indexOf('Extension="png"') < 0) {
          var i = types.indexOf('>', types.indexOf('<Types')) + 1;
          types = types.slice(0, i) + '<Default Extension="png" ContentType="image/png"/>' + types.slice(i);
        }
        var b0 = xml.indexOf('<w:body>') + 8, sect = xml.lastIndexOf('<w:sectPr');
        var paras = topParagraphs(xml.slice(b0, sect));
        var tail = xml.slice(sect);
        if (doc.blank === false) tail = tail.replace(/<w:(?:header|footer)Reference\b[^>]*\/>/g, ''); // чистый лист: без шапки бланка
        xml = xml.slice(0, b0) + ({order: orderBody, template: templateBody}[doc.kind] || letterBody)(paras, doc, marks) + tail;
        zip.file('word/document.xml', xml); zip.file('word/_rels/document.xml.rels', rels); zip.file('[Content_Types].xml', types);
        var sectPr = xml.slice(xml.lastIndexOf('<w:sectPr'));
        return Promise.all(Object.keys(zip.files).filter(function (n) { return /^word\/header\d+\.xml$/.test(n); }).map(function (n) {
          return zip.file(n).async('string').then(function (h) { zip.file(n, headerLine(h, sectPr)); });
        }));
      })
      .then(function () {
        return zip.generateAsync({type: 'blob', compression: 'DEFLATE', mimeType: DOCX_MIME});
      });
  }

  /* ---------- Предпросмотр: печать и подпись можно перетащить и изменить размер ---------- */
  // paper — блок листа (.df-a4), canvas — холст в нём, getDoc() — документ из формы, input — скрытое поле marks.
  // Выбранные места уходят в doc.marks: по ним рисуются PDF и Word в браузере и на сервере.
  function editor(paper, canvas, getDoc, input, onChange) {
    var marks = {}, layer = document.createElement('div'), last = null, busy = null, again = false;
    try { marks = JSON.parse(input && input.value || '{}') || {}; } catch (e) { marks = {}; }
    layer.className = 'pb-marks'; paper.appendChild(layer); paper.classList.add('pb-editable');
    var NAMES = {seal: 'Печать', sign: 'Подпись'};
    function save() { if (input) input.value = Object.keys(marks).length ? JSON.stringify(marks) : ''; if (onChange) onChange(marks); }
    function pos(el, b) {
      el.style.left = (b.x / W * 100) + '%'; el.style.top = (b.y / H * 100) + '%';
      el.style.width = (b.w / W * 100) + '%'; el.style.height = (b.h / H * 100) + '%';
    }
    function commit(key, b) {
      marks[key] = [b.x, b.y, b.w, b.h].map(function (v) { return Math.round(v * 10) / 10; });
      if (last) last.marks = marks;
      save();
    }
    function make(key) {
      var el = document.createElement('div'), im = document.createElement('img'), h = document.createElement('span');
      el.className = 'pb-mark pb-mark-' + key; el.dataset.key = key; el.tabIndex = 0;
      el.title = NAMES[key] + ': перетащите, уголок — размер, стрелки — сдвиг';
      el.setAttribute('role', 'button'); el.setAttribute('aria-label', NAMES[key] + ' — перетащите в нужное место');
      im.alt = ''; im.draggable = false; h.className = 'pb-mark-h'; h.setAttribute('aria-hidden', 'true');
      el.appendChild(im); el.appendChild(h); layer.appendChild(el);
      el.addEventListener('pointerdown', function (e) {
        if (e.button > 0) return;
        e.preventDefault(); el.focus(); el.setPointerCapture(e.pointerId); el.classList.add('on');
        var b0 = Object.assign({}, last._boxes[key]), k = W / paper.getBoundingClientRect().width;
        var resize = e.target === h, sx = e.clientX, sy = e.clientY, b = b0;
        function move(ev) {
          var dx = (ev.clientX - sx) * k, dy = (ev.clientY - sy) * k;
          if (resize) { var w = Math.max(40, Math.min(W, b0.w + Math.max(dx, dy * b0.w / b0.h))); b = {x: b0.x, y: b0.y, w: w, h: w * b0.h / b0.w}; }
          else b = {x: Math.max(-b0.w / 2, Math.min(W - b0.w / 2, b0.x + dx)), y: Math.max(-b0.h / 2, Math.min(H - b0.h / 2, b0.y + dy)), w: b0.w, h: b0.h};
          last._boxes[key] = Object.assign(last._boxes[key], b); pos(el, b);
        }
        function up() {
          el.removeEventListener('pointermove', move); el.removeEventListener('pointerup', up); el.removeEventListener('pointercancel', up);
          el.classList.remove('on');
          if (b !== b0) commit(key, b);
        }
        el.addEventListener('pointermove', move); el.addEventListener('pointerup', up); el.addEventListener('pointercancel', up);
      });
      el.addEventListener('keydown', function (e) {
        var step = e.shiftKey ? 20 : 5, d = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step]}[e.key];
        var b = last && last._boxes[key];
        if (!b) return;
        if (e.key === '+' || e.key === '=' || e.key === '-') { var w = Math.max(40, b.w * (e.key === '-' ? .92 : 1.08)); b.h = w * b.h / b.w; b.w = w; }
        else if (d) { b.x += d[0]; b.y += d[1]; } else return;
        e.preventDefault(); pos(el, b); commit(key, b);
      });
      return el;
    }
    function place(doc) {
      ['seal', 'sign'].forEach(function (key) {
        var b = doc._boxes && doc._boxes[key], el = layer.querySelector('[data-key="' + key + '"]');
        if (!b) { if (el) el.hidden = true; return; }
        el = el || make(key); el.hidden = false;
        var im = el.firstChild; if (im.getAttribute('src') !== b.src) im.src = b.src;
        pos(el, b);
      });
    }
    function redraw() { // без гонок: пока рисуем, новые вызовы складываем в один
      if (busy) { again = true; return busy; }
      var doc = getDoc(); doc.marks = marks; doc.liveMarks = true;
      busy = draw(canvas, doc, 1).then(function () {
        last = doc; place(doc); busy = null;
        if (again) { again = false; return redraw(); }
        return doc;
      });
      return busy;
    }
    return {
      redraw: redraw,
      marks: function () { return JSON.parse(JSON.stringify(marks)); },
      reset: function () { marks = {}; save(); return redraw(); }
    };
  }

  window.PBBlank = {draw: draw, editor: editor, pdfBlob: pdfBlob, docxBlob: docxBlob, jpegBlob: jpegBlob, data: data,
                    shortName: shortName, orderText: orderText, dateWords: dateWords, parseTemplate: parseTemplate,
                    templateInfo: templateInfo};

  /* ---------- Новый приказ и универсальный документ: предпросмотр и скачивание того, что заполнено в форме ---------- */
  var form = document.querySelector('form[data-blank="order"], form[data-blank="universal"]');
  if (!form) return;
  var universal = form.getAttribute('data-blank') === 'universal';
  var box = document.getElementById('pbOrder'), canvas = document.getElementById('pbOrderCanvas');
  var urls = [];
  function field(n) {
    var el = form.elements[n]; if (!el) return '';
    if (el.length && !el.tagName) { for (var i = 0; i < el.length; i++) if (el[i].checked) return el[i].value; return ''; } // радиокнопки
    return el.value;
  }
  // Подпись и печать приказа: галочки и места из предпросмотра уходят в форму скрытыми полями
  var useSign = document.getElementById('pbUseSign'), useSeal = document.getElementById('pbUseSeal');
  function hidden(name, value) {
    var el = form.querySelector('input[type=hidden][name="' + name + '"]');
    if (!el) { el = document.createElement('input'); el.type = 'hidden'; el.name = name; form.appendChild(el); }
    if (value !== undefined) el.value = value;
    return el;
  }
  function syncStamp() {
    hidden('stamp_form', '1');
    hidden('use_sign', useSign && useSign.checked ? '1' : '');
    hidden('use_seal', useSeal && useSeal.checked ? '1' : '');
  }
  function orderDoc() {
    var d = data(), t = orderText(field('summary')), s = d.signers && d.signers[field('signer')] || d.director || ['Директор', ''];
    var iso = field('doc_date'), dt = /^\d{4}-\d{2}-\d{2}$/.test(iso) ? iso.split('-').reverse().join('.') : iso;
    return {kind: 'order', number: d.number || '', blankNumber: d.blank_number || '', date: dt, title: field('title').trim(),
            basis: t.basis, points: t.points, signerPos: s[0], signerName: s[1],
            sign: !useSign || useSign.checked, seal: !useSeal || useSeal.checked,
            signerId: field('signer') || d.director_id || ''};
  }
  // Универсальный документ: раскладка письма, бланк — по выбору, «Исп:» — выбранный исполнитель
  function universalDoc() {
    var d = data(), s = d.signers && d.signers[field('signer')] || d.director || ['Директор', ''];
    var iso = field('doc_date'), dt = /^\d{4}-\d{2}-\d{2}$/.test(iso) ? iso.split('-').reverse().join('.') : iso;
    var ex = (d.people || {})[field('author')] || ['', ''], blank = field('letterhead') !== 'plain';
    return {kind: 'universal', blank: blank, number: d.number || '', blankNumber: blank ? d.blank_number || '' : '', date: dt,
            addressee: field('counterparty').trim(), subject: field('title').trim(),
            paragraphs: field('summary').split('\n').map(function (x) { return x.trim(); }).filter(Boolean),
            signerPos: s[0], signerName: s[1], executor: ex[0], executorPhone: ex[1],
            sign: !useSign || useSign.checked, seal: !useSeal || useSeal.checked,
            signerId: field('signer') || d.director_id || ''};
  }
  function formDoc() { var doc = universal ? universalDoc() : orderDoc(); doc.title = doc.title || doc.subject; return doc; }
  function hide(id) { var a = document.getElementById(id); if (a) a.hidden = true; }
  function link(id, blob, name) {
    var a = document.getElementById(id); if (!a) return;
    var u = URL.createObjectURL(blob); urls.push(u);
    a.href = u; if (name) a.setAttribute('download', name);
  }
  var ed = editor(canvas.parentNode, canvas, formDoc, hidden('marks'), function () { files(); });
  var filesTimer = 0;
  function files() { clearTimeout(filesTimer); filesTimer = setTimeout(build, 250); }
  function build() {
    var doc = formDoc(); doc.marks = ed.marks();
    if (!doc.title) return;
    ['pbOrderPdf', 'pbOrderDocx', 'pbOrderJpg', 'pbOrderPrint'].forEach(function (id) { var a = document.getElementById(id); if (a) { a.removeAttribute('href'); a.hidden = false; } });
    urls.forEach(function (u) { URL.revokeObjectURL(u); }); urls = [];
    var name = ((universal ? '' : 'Приказ — ') + doc.title.slice(0, 60)).replace(/[\\/:*?"<>|]+/g, ' ');
    pdfBlob(doc).then(function (b) { link('pbOrderPdf', b, name + '.pdf'); link('pbOrderPrint', b); });
    jpegBlob(Object.assign({}, doc)).then(function (b) { if (b) link('pbOrderJpg', b, name + '.jpg'); else hide('pbOrderJpg'); },
      function () { hide('pbOrderJpg'); });
    docxBlob(doc, (document.getElementById('pbAssets') || {getAttribute: function () { return ''; }}).getAttribute('data-docx-src')).then(function (b) { link('pbOrderDocx', b, name + '.docx'); })
      .catch(function (e) { var a = document.getElementById('pbOrderDocx'); if (a) a.hidden = true; });
  }
  function show() {
    var doc = formDoc(), err = document.getElementById('pbOrderErr');
    if (!doc.title) { err.hidden = false; err.textContent = universal ? 'Заполните «Заголовок» — он попадёт в документ.' : 'Заполните «Название / тема» — оно попадёт в приказ.'; box.hidden = false; box.scrollIntoView({behavior: 'smooth'}); return; }
    err.hidden = true; box.hidden = false;
    ed.redraw().then(function () { box.scrollIntoView({behavior: 'smooth', block: 'start'}); });
    build();
  }
  syncStamp();
  [useSign, useSeal].forEach(function (c) { if (c) c.addEventListener('change', function () { syncStamp(); if (!box.hidden) { ed.redraw(); files(); } }); });
  var reset = document.getElementById('pbOrderReset');
  if (reset) reset.addEventListener('click', function () { ed.reset(); });
  form.addEventListener('input', function () { if (!box.hidden) { ed.redraw(); files(); } });
  var pv = document.getElementById('pbOrderPreview');
  if (pv) pv.addEventListener('click', show);
  form.addEventListener('submit', function (e) {
    if (!form.hasAttribute('data-demo')) return; // на сервере приказ сохраняется и собирается там же
    e.preventDefault(); show();
  });
})();
