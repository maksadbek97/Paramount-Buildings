"""PDF документов: фирменный бланк Paramount Buildings, приказ, договор, письмо контрагента.

Страница рисуется через Pillow и сохраняется в PDF (как примерные документы «Моей компании»).
Подпись и печать — визуальные изображения, не ЭЦП (ТЗ п. 35.3).
"""
import io
import math
from pathlib import Path

from django.conf import settings
from PIL import Image, ImageDraw

from core.demo_pdf import font

W, H, M = 1240, 1754, 88
PT = 25  # 12 pt при 150 dpi: весь текст документа — Arial 12 pt
EXEC_PT = 23  # строка исполнителя «Исп: … Тел: …» — Arial 11 pt курсивом
HEAD = 16  # реквизиты в шапке — как на утверждённом бланке
NAVY, GRAY, INK, ACCENT, SEAL = (11, 31, 77), (110, 120, 140), (40, 48, 66), (0, 160, 230), (36, 74, 170)


def wrap(text, fnt, width):
    rows = []
    for para in str(text).split("\n"):
        line = ""
        for word in para.split():
            test = f"{line} {word}".strip()
            if fnt.getlength(test) <= width:
                line = test
            else:
                if line:
                    rows.append(line)
                line = word
        rows.append(line)
    return rows


def plain(text):
    """Текст без разметки **жирного** — для строк, которые и так целиком жирные (тема, адресат)."""
    return str(text or "").replace("**", "")


def bold_words(text):
    """Слова абзаца с признаком «жирный»: **так** в тексте — жирным шрифтом, сами звёздочки не печатаются."""
    words = []
    for k, seg in enumerate(str(text).split("**")):
        words += [(w, k % 2 == 1) for w in seg.split()]
    return words


def layout(words, measure, space, width, first_indent=0):
    """Строки абзаца: [(отступ, [(слово, жирный, ширина)], растянуть)] — по ширине, последняя строка по левому краю."""
    lines, cur, cur_w = [], [], 0
    for word, bold in words:
        w = measure(word, bold)
        avail = width - (first_indent if not lines else 0)
        if cur and cur_w + space + w > avail:
            lines.append(((first_indent if not lines else 0), cur, True))
            cur, cur_w = [], 0
        cur.append((word, bold, w))
        cur_w += (space if len(cur) > 1 else 0) + w
    if cur:
        lines.append(((first_indent if not lines else 0), cur, False))
    return lines


def _static_img(name):
    for d in settings.STATICFILES_DIRS:
        p = Path(d) / "img" / name
        if p.exists():
            return Image.open(p).convert("RGBA")
    return None


# Казахская колонка шапки — как на утверждённом бланке (docflow/blanks/*.docx)
KZ_ADDRESS = ["010000, ҚР, Астана қаласы,", "Сарыарқа ауданы, Қосшығұлұлы к-і, 19-үй"]
LINE = (47, 74, 110)


def _bin(value):
    v = (value or "").replace(" ", "")
    return " ".join(v[i:i + 3] for i in range(0, len(v), 3)) if len(v) == 12 else v


def _phone(value):
    return (value or "").replace(" ", "").replace("-", "")


def _by_commas(text, fnt, width):
    """Перенос адреса по запятым, как на бланке: «010000, РК, г. Астана, р-н Сарыарка,» / «ул. …, дом 19»."""
    rows, line = [], ""
    for part in [p.strip() for p in text.split(",") if p.strip()]:
        test = f"{line}, {part}" if line else part
        if line and fnt.getlength(test + ",") > width:
            rows.append(line + ",")
            line = part
        else:
            line = test
    if line:
        rows.append(line)
    return [r for row in rows for r in (wrap(row, fnt, width) if fnt.getlength(row) > width else [row])]


RIGHT_COL = 876  # правая колонка шапки кончается ровно у правого поля текста (W - M)


def letterhead_columns(company):
    """Три колонки шапки бланка: [(x, [строки])]. Те же строки рисует предпросмотр в браузере (blank.js)."""
    short = company.short_name or company.name.replace("ТОО", "").strip(" «»") or "Paramount Buildings"
    bin_ = _bin(company.bin)
    address = company.actual_address or company.legal_address or ""
    cols = [
        (M, [f"«{short}» ЖШС", *KZ_ADDRESS, f"БСН {bin_}" if bin_ else ""]),
        (552, [f"Тел: {_phone(company.phone)}" if company.phone else "",
               f"e-mail: {company.email}" if company.email else "",
               f"www. {company.website}" if company.website else ""]),
        (RIGHT_COL, [company.name, *_by_commas(address, font(HEAD), W - M - RIGHT_COL),
                     f"БИН {bin_}" if bin_ else ""]),
    ]
    return [(x, [r for r in rows if r]) for x, rows in cols]


def _letterhead(img, d, company):
    """Шапка фирменного бланка Paramount: логотип, три колонки (ҚАЗ · контакты · РУС), линия, водяной знак."""
    mark = _static_img("blank/watermark.png")
    if mark:
        w = 1750
        mark = mark.resize((w, int(w * mark.height / mark.width)))
        img.paste(mark, (-128, 475), mark)
    logo = _static_img("blank/header-logo.png")
    if logo:
        logo = logo.resize((590, int(590 * logo.height / logo.width)))
        img.paste(logo, (M - 8, 70), logo)
    for x, rows in letterhead_columns(company):
        y = 240
        for i, t in enumerate(rows):
            bold = i == 0 and x != 552
            d.text((x, y), t, font=font(HEAD, bold), fill=(20, 24, 36))
            y += 25
    d.line([M, 366, W - M, 366], fill=LINE, width=2)  # линия ровно по полям текста: слева и справа по M
    return 410


def _executor(d, executor, phone=""):
    if executor:
        d.text((M, H - 150), f"Исп: {executor}", font=font(EXEC_PT, italic=True), fill=INK)
    if phone:
        d.text((M, H - 112), f"Тел: {_phone(phone)}", font=font(EXEC_PT, italic=True), fill=INK)


def _signature(d, x, y):
    """Росчерк подписи (визуальный образ)."""
    pts = []
    for i in range(60):
        t = i / 59
        pts.append((x + t * 210, y + 22 * math.sin(t * 9) * (1 - t * .6) - t * 18))
    d.line(pts, fill=SEAL, width=4, joint="curve")
    d.line([(x + 40, y + 26), (x + 230, y - 8)], fill=SEAL, width=3)


def _open_png(src):
    """Образец подписи или печати (PNG с прозрачным фоном): путь, файл или байты -> RGBA."""
    if src is None:
        return None
    if isinstance(src, Image.Image):
        return src.convert("RGBA")
    try:
        if hasattr(src, "open"):  # FieldFile
            with src.open("rb") as f:
                return Image.open(io.BytesIO(f.read())).convert("RGBA")
        if isinstance(src, (bytes, bytearray)):
            return Image.open(io.BytesIO(src)).convert("RGBA")
        return Image.open(src).convert("RGBA")
    except (OSError, ValueError):
        return None


# Где на листе стоят образцы (центр и наибольший размер, точки при 150 dpi) — так же в blank.js и blank_docx.py
SEAL_BOX = (330, 10, 250, 250)      # от левого поля и строки подписи
SIGN_BOX = (-445, -10, 300, 200)    # от правого края текста и строки подписи


def mark_box(boxes, key):
    """Место образца, выбранное в предпросмотре: [x, y, ширина, высота] в точках листа или None."""
    b = (boxes or {}).get(key) if isinstance(boxes, dict) else None
    try:
        x, y, w, h = (float(v) for v in b)
    except (TypeError, ValueError):
        return None
    if not (10 <= w <= W and 10 <= h <= H):
        return None
    return max(-w / 2, min(W - w / 2, x)), max(-h / 2, min(H - h / 2, y)), w, h


def _paste_fit(img, mark, cx, cy, max_w, max_h):
    k = min(max_w / mark.width, max_h / mark.height)
    mark = mark.resize((max(1, int(mark.width * k)), max(1, int(mark.height * k))), Image.LANCZOS)
    img.paste(mark, (int(cx - mark.width / 2), int(cy - mark.height / 2)), mark)


def _sign_and_seal(img, d, x_seal, y, company, sign, seal, sign_img=None, seal_img=None, boxes=None):
    """Подпись и печать: там, куда их поставили в предпросмотре, иначе в своих местах у строки подписи.
    Загруженный образец (PNG) или, если его нет, условный рисунок."""
    if seal:
        mark, b = _open_png(seal_img), mark_box(boxes, "seal")
        cx, cy = (b[0] + b[2] / 2, b[1] + b[3] / 2) if b else (x_seal + SEAL_BOX[0], y + SEAL_BOX[1])
        if mark:
            _paste_fit(img, mark, cx, cy, *(b[2:] if b else SEAL_BOX[2:]))
        else:
            _seal(img, cx, cy, company)
    if sign:
        mark, b = _open_png(sign_img), mark_box(boxes, "sign")
        cx, cy = (b[0] + b[2] / 2, b[1] + b[3] / 2) if b else (W - M + SIGN_BOX[0], y + SIGN_BOX[1])
        if mark:
            _paste_fit(img, mark, cx, cy, *(b[2:] if b else SIGN_BOX[2:]))
        else:
            _signature(d, cx - 115, cy + 6)


def sample_seal_png(company):
    """Примерный образец печати (PNG с прозрачным фоном) — для демо, пока компания не загрузила свой."""
    img = Image.new("RGBA", (260, 260), (0, 0, 0, 0))
    _seal(img, 130, 130, company)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def sample_signature_png(seed=0):
    """Примерный образец подписи (PNG с прозрачным фоном) — для демо."""
    img = Image.new("RGBA", (300, 120), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pts = [(25 + t / 59 * 230, 64 + (24 + seed * 4) * math.sin(t / 59 * (9 + seed)) * (1 - t / 59 * .6) - t / 59 * 22)
           for t in range(60)]
    d.line(pts, fill=SEAL + (255,), width=5, joint="curve")
    d.line([(70, 92), (270, 52)], fill=SEAL + (255,), width=4)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _blank_number(d, number):
    """Регистрационный номер бланка — внизу справа, как 000001 на утверждённом бланке."""
    if number:
        d.text((W - M, H - 112), number, font=font(PT), fill=INK, anchor="ra")


def _seal(img, cx, cy, company):
    r = 118
    layer = Image.new("RGBA", (r * 2 + 10, r * 2 + 10), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    c = r + 5
    col = SEAL + (205,)
    ld.ellipse([c - r, c - r, c + r, c + r], outline=col, width=6)
    ld.ellipse([c - r + 16, c - r + 16, c + r - 16, c + r - 16], outline=col, width=2)
    ld.ellipse([c - 52, c - 52, c + 52, c + 52], outline=col, width=2)
    text = f"{company.name.upper()} · БИН {company.bin} · АСТАНА · "
    f = font(17, True)
    n = len(text)
    for i, ch in enumerate(text):
        a = 2 * math.pi * i / n - math.pi / 2
        rr = r - 32
        ch_img = Image.new("RGBA", (30, 30), (0, 0, 0, 0))
        ImageDraw.Draw(ch_img).text((15, 15), ch, font=f, fill=col, anchor="mm")
        ch_img = ch_img.rotate(-math.degrees(a) - 90, resample=Image.BICUBIC)
        layer.alpha_composite(ch_img, (int(c + rr * math.cos(a) - 15), int(c + rr * math.sin(a) - 15)))
    ld.text((c, c - 12), "PARAMOUNT", font=font(18, True), fill=col, anchor="mm")
    ld.text((c, c + 12), "BUILDINGS", font=font(18, True), fill=col, anchor="mm")
    layer = layer.rotate(-12, resample=Image.BICUBIC)
    img.paste(layer, (cx - c, cy - c), layer)


def _footer(d, note="Образец документа · демо-версия Smart Building"):
    d.line([M, H - 150, W - M, H - 150], fill=(230, 236, 245), width=2)
    d.text((W // 2, H - 118), note, font=font(PT), fill=GRAY, anchor="mm")


def _body(d, y, paragraphs, size=PT, gap=16, indent=True, max_y=H - 470):
    """Абзацы по ширине между полями M и W - M, красная строка; **текст** — жирным, без звёздочек."""
    regular, bold_f = font(size), font(size, True)
    space = regular.getlength(" ")
    for para in paragraphs:
        if not para or not str(para).strip():
            continue
        words = bold_words(para)
        whole_bold = str(para).lstrip().startswith("**") and all(b for _, b in words)
        lines = layout(words, lambda w, b: (bold_f if b else regular).getlength(w), space, W - 2 * M,
                       40 if indent and not whole_bold else 0)
        for x0, row, justify in lines:
            if y > max_y:
                d.text((M, y), "…", font=regular, fill=INK)
                return y + 36
            gaps = len(row) - 1
            extra = (W - 2 * M - x0 - sum(w for _, _, w in row) - space * gaps) / gaps if justify and gaps else 0
            x = M + x0
            for word, b, w in row:
                d.text((x, y), word, font=bold_f if b else regular, fill=INK)
                x += w + space + extra
            y += int(size * 1.5)
        y += gap
    return y


RU_MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
             "ноября", "декабря"]


def date_words(date_text):
    """«22» ноября 2026 г. — как в строке даты на бланке. Принимает ДД.ММ.ГГГГ."""
    try:
        dd, mm, yy = date_text.split(".")
        return f"«{dd}» {RU_MONTHS[int(mm) - 1]} {yy} г."
    except (ValueError, IndexError):
        return date_text


def _number_line(d, x, y, number, date_text):
    d.text((x, y), f"№ {number or '___________________'}", font=font(PT), fill=INK)
    d.text((x, y + 38), date_words(date_text) if date_text else "«___» ___________ 20__ г.", font=font(PT),
           fill=INK)


SUBJECT_TOP = 150  # от строки номера до темы письма (номер, дата, пустая строка)
PLAIN_TOP = 150  # документ без бланка: первая строка — от верхнего поля листа


def letter_pdf(company, number, date_text, addressee, subject, paragraphs, signer_pos="", signer_name="",
               sign=False, seal=False, attachments=(), executor="", executor_phone="", sign_img=None, seal_img=None,
               blank_number="", boxes=None, letterhead=True):
    """Исходящее письмо на фирменном бланке Paramount (как «бланк для ПИСЬМА»).
    letterhead=False — тот же документ на чистом листе, без шапки и номера бланка (универсальный документ)."""
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    y = _letterhead(img, d, company) if letterhead else PLAIN_TOP
    _number_line(d, M, y, number, date_text)
    ay = y
    for row in wrap(plain(addressee), font(PT, True), 470):
        d.text((W - M - 470, ay), row, font=font(PT, True), fill=INK)
        ay += 38
    y = max(y + SUBJECT_TOP, ay + 50)  # тема — с отступом от номера, даты и адресата
    for row in wrap(plain(subject), font(PT, True), W - 2 * M):
        d.text((W // 2, y), row, font=font(PT, True), fill=INK, anchor="ma")  # тема по центру, каждая строка
        y += 38
    y += 38  # пустая строка между темой и текстом
    y = _body(d, y, paragraphs)
    if attachments:
        y += 6
        d.text((M, y), "Приложения:", font=font(PT, True), fill=INK)
        y += 38
        for i, a in enumerate(attachments, 1):
            for j, row in enumerate(wrap(f"{i}. {a}", font(PT), W - 2 * M - 20)):
                d.text((M + 20, y), row, font=font(PT), fill=INK)
                y += 38
    y = max(y + 50, H - 450)
    d.text((M, y), signer_pos, font=font(PT, True), fill=INK)
    d.text((W - M, y), signer_name, font=font(PT, True), fill=INK, anchor="ra")
    _sign_and_seal(img, d, M, y, company, sign, seal, sign_img, seal_img, boxes)
    _executor(d, executor, executor_phone)
    _blank_number(d, blank_number if letterhead else "")
    return _save(img)


def order_pdf(company, number, date_text, title, basis, points, signer_pos, signer_name, sign=True, seal=False,
              sign_img=None, seal_img=None, blank_number="", boxes=None):
    """Приказ на фирменном бланке Paramount (как «бланк для ПРИКАЗА»): БҰЙРЫҚ — ПРИКАЗ."""
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    y = _letterhead(img, d, company) + 30
    d.text((M, y), "БҰЙРЫҚ", font=font(PT, True), fill=INK)
    d.text((W - M, y), "ПРИКАЗ", font=font(PT, True), fill=INK, anchor="ra")
    _number_line(d, M, y + 58, number, date_text)
    y += 190  # заголовок приказа — с отступом от номера и даты
    for row in wrap(plain(title), font(PT, True), 760):
        d.text((M + 60, y), row, font=font(PT, True), fill=INK)
        y += 38
    y += 38  # пустая строка перед текстом
    y = _body(d, y, ([basis] if basis else []) + ["**ПРИКАЗЫВАЮ:"] + [f"{i}. {p}" for i, p in enumerate(points, 1)])
    y = max(y + 60, H - 430)
    d.text((M + 60, y), signer_pos, font=font(PT, True), fill=INK)
    d.text((W - M, y), signer_name, font=font(PT, True), fill=INK, anchor="ra")
    _sign_and_seal(img, d, M, y, company, sign, seal, sign_img, seal_img, boxes)
    _blank_number(d, blank_number)
    return _save(img)


def contract_pdf(company, number, date_text, title, counterparty, subject, amount_text, terms, signer_name):
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    y = _letterhead(img, d, company)
    d.text((W // 2, y + 20), f"ДОГОВОР № {number or '—'}", font=font(PT, True), fill=NAVY, anchor="mm")
    d.text((W // 2, y + 60), title[:80], font=font(PT), fill=GRAY, anchor="mm")
    d.text((M, y + 104), "г. Астана", font=font(PT), fill=INK)
    d.text((W - M, y + 104), date_text, font=font(PT), fill=INK, anchor="ra")
    y += 160
    paras = [f"{company.name}, в лице директора {signer_name}, действующего на основании Устава, и {counterparty}, "
             f"далее совместно «Стороны», заключили настоящий договор о нижеследующем.",
             "**1. Предмет договора", subject,
             "**2. Цена и порядок оплаты", amount_text,
             "**3. Сроки и обязательства", *terms]
    y = _body(d, y, paras, gap=10, max_y=H - 520)
    y = max(y + 30, H - 470)
    d.text((M, y), "Исполнитель / Сторона 1", font=font(PT, True), fill=NAVY)
    d.text((W // 2 + 20, y), "Сторона 2", font=font(PT, True), fill=NAVY)
    for i, row in enumerate(wrap(company.name, font(PT), 470)):
        d.text((M, y + 34 + i * 34), row, font=font(PT), fill=INK)
    for i, row in enumerate(wrap(counterparty, font(PT), 470)):
        d.text((W // 2 + 20, y + 34 + i * 34), row, font=font(PT), fill=INK)
    d.line([M, y + 160, M + 380, y + 160], fill=GRAY, width=2)
    d.line([W // 2 + 20, y + 160, W // 2 + 400, y + 160], fill=GRAY, width=2)
    d.text((M, y + 168), signer_name, font=font(PT), fill=GRAY)
    _footer(d)
    return _save(img)


def external_pdf(org, org_sub, number, date_text, addressee, subject, paragraphs, signer):
    """Письмо от контрагента (входящее) — на условном бланке отправителя."""
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 10], fill=(90, 100, 120))
    d.text((M, 60), org, font=font(PT, True), fill=(50, 58, 80))
    d.text((M, 104), org_sub, font=font(PT), fill=GRAY)
    d.line([M, 150, W - M, 150], fill=(200, 206, 216), width=2)
    y = 190
    d.text((M, y), f"Исх. № {number}", font=font(PT), fill=INK)
    d.text((M, y + 32), f"от {date_text}", font=font(PT), fill=INK)
    ay = y
    for row in wrap(addressee, font(PT, True), 470):
        d.text((W - M - 470, ay), row, font=font(PT, True), fill=INK)
        ay += 38
    y = max(y + 110, ay + 30)
    for row in wrap(subject, font(PT, True), W - 2 * M):
        d.text((M, y), row, font=font(PT, True), fill=INK)
        y += 38
    y += 18
    y = _body(d, y, paragraphs)
    y = max(y + 60, H - 420)
    d.text((M, y), signer, font=font(PT), fill=INK)
    d.line([W - M - 320, y + 28, W - M, y + 28], fill=GRAY, width=2)
    # штамп входящей регистрации
    _footer(d, "Скан входящего письма · образец, демо-версия")
    return _save(img)


# ---------- Документ по шаблону (кадровые документы сотрудника): строки как в шаблоне ----------
# Место подписи и печати у строки с ____: центр по горизонтали от края листа, по вертикали от строки
TPL_PLACES = {"sign": (M + 215, 2, 260, 160), "seal": (M + 560, 8, 240, 240)}
TPL_TOP, TPL_NEXT_TOP, TPL_BOTTOM = 440, 130, H - 200


def template_layout(items, first_top, measure, space):
    """Раскладка строк шаблона по страницам: [[(y, x0, row, justify, align, bold, sign)]] и (стр., y) подписи.
    measure(word, bold) — ширина слова. Так же раскладывает static/blank.js (layoutTemplate)."""
    from objects.stafftemplates import RIGHT_BLOCK
    pages, cur, y, sign_at = [], [], first_top, None
    lh = int(PT * 1.5)
    for it in items:
        if it.get("gap"):
            y += lh // 2 + 8
            continue
        words = bold_words(it["text"])
        if it["bold"]:
            words = [(w, True) for w, _ in words]
        # <div align="right"> — блок шапки справа: строки по левому краю блока у правого поля
        block = it["align"] == "right"
        width, shift = (RIGHT_BLOCK, W - 2 * M - RIGHT_BLOCK) if block else (W - 2 * M, 0)
        align = "left" if block else it["align"]
        lines = layout(words, measure, space, width, 40 if it["indent"] else 0)
        for i, (x0, row, justify) in enumerate(lines):
            x0 += shift
            if y + lh > TPL_BOTTOM and cur:
                pages.append(cur)
                cur, y = [], TPL_NEXT_TOP
            if it["sign"] and i == 0 and sign_at is None:
                sign_at = (len(pages), y)
            cur.append((y, x0, row, justify and align == "both", align, it["sign"]))
            y += lh
        y += 8
    pages.append(cur)
    return pages, sign_at


def template_pages(company, text, *, letterhead=True, sign=False, seal=False, sign_img=None, seal_img=None,
                   boxes=None, blank_number="", executor="", executor_phone=""):
    """Кадровый документ по шаблону: страницы (картинки Pillow). Первая — на фирменном бланке (или чистый лист),
    следующие — без шапки. Подпись и печать — у строки с ____ (или там, куда их перетащили в предпросмотре)."""
    from objects.stafftemplates import parse
    regular, bold_f = font(PT), font(PT, True)
    space = regular.getlength(" ")
    pages, sign_at = template_layout(parse(text), TPL_TOP if letterhead else PLAIN_TOP,
                                     lambda w, b: (bold_f if b else regular).getlength(w), space)
    images = []
    for n, rows in enumerate(pages):
        img = Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(img)
        if n == 0 and letterhead:
            _letterhead(img, d, company)
        for y, x0, row, justify, align, _sign in rows:
            gaps = len(row) - 1
            total = sum(w for _, _, w in row) + space * gaps
            extra = (W - 2 * M - x0 - total) / gaps if justify and gaps else 0
            x = {"center": (W - total) / 2, "right": W - M - total}.get(align, M + x0)
            for word, b, w in row:
                d.text((x, y), word, font=bold_f if b else regular, fill=INK)
                x += w + space + extra
        images.append(img)
    if sign_at and (sign or seal):
        img = images[sign_at[0]]
        d = ImageDraw.Draw(img)
        y = sign_at[1]
        for key, on, src in (("seal", seal, seal_img), ("sign", sign, sign_img)):
            if not on:
                continue
            mark, b = _open_png(src), mark_box(boxes, key)
            place = TPL_PLACES[key]
            cx, cy = (b[0] + b[2] / 2, b[1] + b[3] / 2) if b else (place[0], y + place[1])
            if mark:
                _paste_fit(img, mark, cx, cy, *(b[2:] if b else place[2:]))
            elif key == "seal":
                _seal(img, cx, cy, company)
            else:
                _signature(d, cx - 115, cy + 6)
    last = ImageDraw.Draw(images[-1])
    _executor(last, executor, executor_phone)
    if letterhead:
        _blank_number(ImageDraw.Draw(images[0]), blank_number)
    return images


def template_pdf(company, text, **kw):
    pages = template_pages(company, text, **kw)
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", resolution=150.0, quality=70, save_all=True, append_images=pages[1:])
    return buf.getvalue()


def template_jpeg(company, text, **kw):
    """Тот же документ картинкой JPEG: страницы одна под другой."""
    pages = template_pages(company, text, **kw)
    img = Image.new("RGB", (W, H * len(pages)), "white")
    for i, p in enumerate(pages):
        img.paste(p, (0, H * i))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return buf.getvalue()


def _save(img):
    buf = io.BytesIO()
    img.save(buf, "PDF", resolution=150.0, quality=70)
    return buf.getvalue()
