"""Шаблоны кадровых документов: текст с полями {{так}} -> готовый документ сотрудника.

Шаблон хранится в базе (StaffTemplate) и правится администратором. В карточке сотрудника человек заполняет
только поля: всё, что уже известно (ФИО, должность, дата приёма, объект, город, руководитель), подставлено
из карточки сотрудника, объекта и настроек компании. Текст собирается сам, перед сохранением его можно поправить.

Разметка текста одна для предпросмотра (static/blank.js), PDF (docflow/pdf.py) и Word (docflow/blank_docx.py):
см. parse().
"""
import re
from datetime import date

PLACEHOLDER = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
BLANK = "________"

# Группы полей формы — как блоки в ТЗ «Автоматическое формирование кадровых приказов»
GROUPS = [
    ("order", "Информация о приказе", "Номер присваивается автоматически по журналу регистрации."),
    ("employee", "Информация о сотруднике", "Взято из карточки сотрудника. ФИО собирается из трёх полей."),
    ("place", "Место работы", "Объект и ответственный — из справочников системы."),
    ("basis", "Основание", ""),
    ("sign", "Подписание", "Руководитель — из настроек компании."),
    ("other", "Другие поля шаблона", ""),
]


def norm(name):
    return str(name).strip().lower().replace("ё", "е").replace(" ", "_")


# имя поля (без регистра, ё = е) -> (группа, подпись, тип)
SPECS = {
    "номер_приказа": ("order", "Номер приказа", "number"),
    "номер_документа": ("order", "Номер документа", "number"),
    "номер": ("order", "Номер", "number"),
    "рег_номер": ("order", "Регистрационный номер", "number"),
    "дата_приказа": ("order", "Дата приказа", "date"),
    "дата_документа": ("order", "Дата документа", "date"),
    "фио_сотрудника": ("employee", "ФИО сотрудника", "fio"),
    "фио_работника": ("employee", "ФИО работника", "fio"),
    "фио": ("employee", "ФИО", "fio"),
    "фамилия": ("employee", "Фамилия", "text"),
    "имя": ("employee", "Имя", "text"),
    "отчество": ("employee", "Отчество", "text"),
    "должность": ("employee", "Должность", "text"),
    "дата_приема": ("employee", "Дата приёма на работу", "date"),
    "иин": ("employee", "ИИН", "text"),
    "телефон": ("employee", "Телефон", "text"),
    "название_объекта": ("place", "Объект строительства", "object"),
    "объект": ("place", "Объект строительства", "object"),
    "город": ("place", "Город", "city"),
    "адрес_объекта": ("place", "Адрес объекта", "text"),
    "ответственный": ("place", "Ответственный за исполнение приказа", "person"),
    "дата_заявления": ("basis", "Дата заявления", "date"),
    "основание": ("basis", "Документ-основание", "text"),
    "должность_руководителя": ("sign", "Должность руководителя", "text"),
    "фио_директора": ("sign", "ФИО руководителя", "text"),
    "фио_руководителя": ("sign", "ФИО руководителя", "text"),
    "дата_ознакомления": ("sign", "Дата ознакомления сотрудника", "date"),
    "название_компании": ("sign", "Компания (из настроек организации)", "company"),
    "компания": ("sign", "Компания (из настроек организации)", "company"),
    "оклад": ("employee", "Оклад", "salary"),
    "иин_сотрудника": ("employee", "ИИН сотрудника", "text"),
    "адрес_сотрудника": ("employee", "Адрес проживания", "text"),
    "адрес": ("employee", "Адрес проживания", "text"),
    "телефон_сотрудника": ("employee", "Телефон сотрудника", "text"),
    "должность_сотрудника": ("employee", "Должность сотрудника", "text"),
    "дата_начала_работы": ("employee", "Дата начала работы", "date"),
    "название_организации": ("sign", "Организация (из настроек компании)", "company"),
    "организация": ("sign", "Организация (из настроек компании)", "company"),
    "фио_кратко": ("employee", "ФИО кратко (у подписи)", "text"),
    "от_кого": ("employee", "От кого (ФИО в родительном падеже)", "text"),
    "кому_должность": ("sign", "Кому: должность руководителя и компания", "text"),
    "кому_фио": ("sign", "Кому: ФИО руководителя (кому?)", "text"),
    "кому_фио_кратко": ("sign", "Кому: руководитель кратко (Балтаеву Н. Ш.)", "text"),
}
SALARY_TEXT = "согласно штатному расписанию"


def placeholders(body):
    """Имена полей шаблона по порядку, без повторов."""
    seen, out = set(), []
    for m in PLACEHOLDER.finditer(body or ""):
        name = m.group(1).strip()
        if norm(name) not in seen:
            seen.add(norm(name))
            out.append(name)
    return out


def spec(name):
    n = norm(name)
    if n in SPECS:
        return SPECS[n]
    label = name.replace("_", " ").strip()
    label = label[:1].upper() + label[1:]
    return ("other", label, "date" if n.startswith("дата") else "text")


def split_fio(full_name):
    p = str(full_name or "").split()
    return (p[0] if p else ""), (p[1] if len(p) > 1 else ""), " ".join(p[2:])


def short_name(full_name):
    """Балтаев Нурбек Шарипжанулы -> Балтаев Н. Ш."""
    p = str(full_name or "").split()
    return p[0] + (" " + " ".join(x[0] + "." for x in p[1:3]) if len(p) > 1 else "") if p else ""


FEMALE_TAILS = ("вна", "кызы", "қызы", "гызы")


def _is_female(parts):
    mid = parts[2].lower() if len(parts) > 2 else ""
    last = parts[0].lower() if parts else ""
    return mid.endswith(FEMALE_TAILS) or (not mid and last.endswith(("ова", "ева", "ина", "ына", "ская")))


def _surname(word, female, case):
    """Фамилия в родительном (gen) или дательном (dat) падеже: Балтаев -> Балтаева / Балтаеву,
    Ахметова -> Ахметовой. Непонятные окончания не склоняем — поле всегда можно поправить."""
    w = word.lower()
    if female:
        if w.endswith(("ова", "ева", "ина", "ына")):
            return word[:-1] + "ой"
        if w.endswith("ская"):
            return word[:-2] + ("ой" if case == "gen" else "ой")
        return word
    if w.endswith(("ов", "ев", "ёв", "ин", "ын")):
        return word + ("а" if case == "gen" else "у")
    if w.endswith("ский"):
        return word[:-2] + ("ого" if case == "gen" else "ому")
    return word


def _first(word, female, case):
    w = word.lower()
    if female:
        if w.endswith("ия"):
            return word[:-1] + "и"
        if w.endswith("я"):
            return word[:-1] + ("и" if case == "gen" else "е")
        if w.endswith("а"):
            return word[:-1] + (("и" if w[-2:-1] in "гкхжчшщ" else "ы") if case == "gen" else "е")
        return word
    if w.endswith("й"):
        return word[:-1] + ("я" if case == "gen" else "ю")
    if w.endswith("ь"):
        return word[:-1] + ("я" if case == "gen" else "ю")
    if w.endswith(("а", "я")):
        return word[:-1] + (("и" if w[-2:-1] in "гкхжчшщя" else "ы") if case == "gen" else "е")
    if w[-1:] in "бвгджзклмнпрстфхцчшщ":
        return word + ("а" if case == "gen" else "у")
    return word


def _middle(word, female, case):
    w = word.lower()
    if w.endswith(("улы", "ұлы", "кызы", "қызы", "оглы", "гызы")):
        return word
    if female and w.endswith("вна"):
        return word[:-1] + ("ы" if case == "gen" else "е")
    if not female and w.endswith("ич"):
        return word + ("а" if case == "gen" else "у")
    return word


def decline(full_name, case="gen"):
    """ФИО в родительном (от кого?) или дательном (кому?) падеже — для шапки заявления."""
    p = str(full_name or "").split()
    if not p:
        return ""
    female = _is_female(p)
    out = [_surname(p[0], female, case)]
    if len(p) > 1:
        out.append(_first(p[1], female, case))
    if len(p) > 2:
        out.append(_middle(p[2], female, case))
    return " ".join(out + p[3:])


def decline_short(full_name, case="dat"):
    """Балтаев Нурбек Шарипжанулы -> Балтаеву Н. Ш."""
    p = str(full_name or "").split()
    if not p:
        return ""
    return _surname(p[0], _is_female(p), case) + (" " + " ".join(x[0] + "." for x in p[1:3]) if len(p) > 1 else "")


def position_dative(position):
    """Директор -> Директору, Генеральный директор -> Генеральному директору."""
    out = []
    for word in str(position or "").split():
        w = word.lower()
        if w.endswith(("ый", "ой")):
            out.append(word[:-2] + "ому")
        elif w.endswith("ий"):
            out.append(word[:-2] + ("ому" if w[-3:-2] in "гкх" else "ему"))
        elif w[-1:] in "бвгджзклмнпрстфхцчшщ":
            out.append(word + "у")
        else:
            out.append(word)
    return " ".join(out)


def fmt_date(value):
    """2026-12-05 / date -> 05.12.2026."""
    if isinstance(value, date):
        return f"{value:%d.%m.%Y}"
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", str(value or ""))
    return f"{m.group(3)}.{m.group(2)}.{m.group(1)}" if m else str(value or "")


def defaults(employee, company, number=""):
    """Начальные значения полей: по типу поля (number, fio, object…) или по имени (должность, иин…)."""
    obj = employee.construction_object
    director = company.director if company else None
    hired = employee.hired_at.isoformat() if employee.hired_at else ""
    today = date.today().isoformat()
    last, first, middle = split_fio(employee.full_name)
    person = obj.foreman or obj.manager or obj.responsible
    return {
        "number": number, "fio": employee.full_name, "фамилия": last, "имя": first, "отчество": middle,
        "должность": employee.position, "дата_приема": hired, "иин": employee.iin, "телефон": employee.phone,
        "object": str(obj.pk), "city": obj.city or "", "адрес_объекта": getattr(obj, "address", "") or "",
        "person": str(person.pk) if person else "", "дата_заявления": hired or today,
        "дата_ознакомления": hired or today, "основание": "заявление о приёме на работу",
        "должность_руководителя": (director.position.name if director and director.position else "Директор"),
        "фио_директора": short_name(director.full_name) if director else "",
        "фио_руководителя": short_name(director.full_name) if director else "",
        "company": company.name if company else "", "salary": SALARY_TEXT, "date": today,
        "иин_сотрудника": employee.iin, "телефон_сотрудника": employee.phone,
        "адрес_сотрудника": getattr(employee, "address", ""), "адрес": getattr(employee, "address", ""),
        "должность_сотрудника": employee.position, "дата_начала_работы": hired,
        "фио_кратко": short_name(employee.full_name), "от_кого": decline(employee.full_name, "gen"),
        "кому_должность": " ".join(x for x in (to_position(company), company.name if company else "") if x),
        "кому_фио": to_name(company),
        "кому_фио_кратко": decline_short(director.full_name, "dat") if director else "",
    }


def to_position(company):
    """Должность руководителя в дательном падеже: из настроек компании или склонением («Директору»)."""
    if company and (company.director_position_dat or "").strip():
        return company.director_position_dat.strip()
    director = company.director if company else None
    return position_dative(director.position.name if director and director.position else "Директор")


def to_name(company):
    """Полное ФИО руководителя в дательном падеже: из настроек компании или склонением (Балтаеву Нурбеку …)."""
    if company and (company.director_name_dat or "").strip():
        return company.director_name_dat.strip()
    director = company.director if company else None
    return decline(director.full_name, "dat") if director else ""


def form_fields(template, employee, company, number=""):
    """Поля формы для шаблона с начальными значениями из карточки сотрудника, объекта и компании.
    [{name, key, group, label, type, value, fio}] — key: norm(name); fio — фамилия, имя, отчество."""
    defaults_ = defaults(employee, company, number)
    last, first, middle = split_fio(employee.full_name)
    out = []
    for name in placeholders(template.body):
        group, label, kind = spec(name)
        key = norm(name)
        value = defaults_.get(key) if key in defaults_ and kind in ("text", "date") else defaults_.get(kind, "")
        if kind == "date" and not value:
            value = defaults_["date"]
        out.append({"name": name, "key": key, "group": group, "label": label, "type": kind, "value": value or "",
                    "fio": [last, first, middle] if kind == "fio" else None})
    return out


def grouped(fields):
    return [(key, title, hint, [f for f in fields if f["group"] == key]) for key, title, hint in GROUPS
            if any(f["group"] == key for f in fields)]


def fill(body, values):
    """Подставить значения в шаблон. values: {имя поля (любой регистр): текст}. Пустое поле — «________»."""
    vals = {norm(k): v for k, v in values.items()}

    def sub(m):
        v = str(vals.get(norm(m.group(1)), "") or "").strip()
        return v or BLANK
    return PLACEHOLDER.sub(sub, body or "")


def text_values(fields, objects=None, people=None):
    """Значения полей формы -> текст для подстановки: даты ДД.ММ.ГГГГ, объект и ответственный — названиями."""
    objects, people = objects or {}, people or {}
    out = {}
    for f in fields:
        v = f["value"]
        if f["type"] == "date":
            v = fmt_date(v)
        elif f["type"] == "object":
            v = objects.get(str(v), "")
        elif f["type"] == "person":
            v = people.get(str(v), "")
        out[f["name"]] = v
    return out


# ---------- Разметка текста документа (одна и та же в blank.js, pdf.py и blank_docx.py) ----------

LETTER = re.compile(r"[A-Za-zА-Яа-яЁёӘәҒғҚқҢңӨөҰұҮүҺһІі]")
DIV_OPEN = re.compile(r"^<div\s+align\s*=\s*[\"']?(center|right|left)[\"']?\s*>", re.I)
DIV_CLOSE = re.compile(r"</div>\s*$", re.I)
TAG = re.compile(r"</?(?:div|p|b|strong|center|br)\b[^>]*>", re.I)
SIGN_LINE = re.compile(r"_{10,}")  # строка подписи: ______________ (пустое поле «________» — короче)
RIGHT_BLOCK = 520  # ширина блока шапки справа, px при 150 dpi (как в static/blank.js и docflow/pdf.py)
LONG = 70  # строка длиннее — абзац по ширине с красной строкой


def parse(text):
    """Строки документа: [{"text", "align": left|center|right|both, "bold", "indent", "sign"}] или {"gap": True}.
    - текст между <div align="center"> и </div> — по центру, жирным;
    - текст между <div align="right"> и </div> — жирным блоком в правой части листа (шапка заявления «кому / от кого»):
      строки выровнены по левому краю блока шириной RIGHT_BLOCK, начинающегося у правого поля;
    - строка из заглавных букв (без цифр: не номер, не дата, не «ИИН: 123…») — жирным; по центру, если не кончается двоеточием;
    - «1. …» и длинные строки — по ширине с красной строкой; остальные — по левому краю;
    - пустая строка — отступ; **так** — жирным; первая строка с __________ (10 и больше) — место подписи и печати."""
    out, align, signed = [], None, False
    for raw in str(text or "").replace("\r", "").split("\n"):
        line = raw.strip()
        m = DIV_OPEN.match(line)
        if m:
            align = m.group(1).lower()
            line = line[m.end():].strip()
        close = bool(DIV_CLOSE.search(line))
        line = TAG.sub("", DIV_CLOSE.sub("", line)).strip()
        if not line:
            if not m and not close:
                out.append({"gap": True})
            if close:
                align = None
            continue
        bare = line.replace("**", "")
        upper = bool(LETTER.search(bare)) and bare == bare.upper() and not re.match(r"^[№\d«\"]", bare) \
            and not re.search(r"\d", bare)
        item = {"text": line, "align": "left", "bold": False, "indent": False, "sign": False}
        if align:
            item.update(align=align, bold=align in ("center", "right"))
        elif upper:
            item.update(bold=True, align="left" if bare.endswith(":") else "center")
        elif re.match(r"^\d+[.)]\s", bare) or len(bare) > LONG:
            item.update(align="both", indent=True)
        if not signed and SIGN_LINE.search(bare):
            item["sign"] = signed = True
        out.append(item)
        if close:
            align = None
    return out
