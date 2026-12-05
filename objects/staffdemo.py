"""Демо-данные «Сотрудники объекта»: у двух объектов свои сотрудники с комплектом документов —
сканы (картинки), зарегистрированные заявления, приказы о приёме и трудовые договоры на бланке."""
import io
from datetime import date, timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import RequestFactory
from PIL import Image, ImageDraw

from core.demo_pdf import font

from . import staffdocs
from .models import ConstructionObject, EmployeeDocument, ObjectSafetyDoc, SiteEmployee

SCAN_TITLES = {
    "application": ("ЗАЯВЛЕНИЕ", "Прошу принять меня на работу"),
    "med075": ("МЕДИЦИНСКАЯ СПРАВКА", "форма № 075/у · годен к работе"),
    "id_card": ("УДОСТОВЕРЕНИЕ ЛИЧНОСТИ", "Республика Казахстан"),
    "diploma": ("УДОСТОВЕРЕНИЕ", "о присвоении квалификации"),
    "safety": ("ЖУРНАЛ ИНСТРУКТАЖА", "вводный инструктаж по охране труда"),
    "prom_safety": ("УДОСТОВЕРЕНИЕ", "по промышленной безопасности"),
    "fire_min": ("УДОСТОВЕРЕНИЕ", "по пожарно-техническому минимуму"),
    "electro": ("УДОСТОВЕРЕНИЕ", "по электробезопасности до 1000 В"),
    "j_intro": ("ЖУРНАЛ", "регистрации вводного инструктажа"),
    "j_work": ("ЖУРНАЛ", "инструктажа на рабочем месте"),
    "insurance": ("ДОГОВОР СТРАХОВАНИЯ", "работника от несчастных случаев"),
    "o_chief": ("ПРИКАЗ", "о назначении ответственного по ТБ"),
}


def scan_png(kind, name, when):
    """Похожая на фото документа картинка (в демо вместо настоящего скана)."""
    title, sub = SCAN_TITLES.get(kind, ("ДОКУМЕНТ", ""))
    img = Image.new("RGB", (620, 860), (236, 232, 222))
    d = ImageDraw.Draw(img)
    d.rectangle([30, 30, 590, 830], fill=(252, 251, 247), outline=(200, 196, 186), width=2)
    d.text((310, 110), title, font=font(30, True), fill=(30, 40, 70), anchor="mm")
    d.text((310, 155), sub, font=font(20), fill=(90, 96, 110), anchor="mm")
    d.text((70, 240), name, font=font(24, True), fill=(30, 40, 70))
    d.text((70, 280), f"Дата: {when:%d.%m.%Y}", font=font(20), fill=(90, 96, 110))
    for i in range(10):
        y = 350 + i * 40
        d.line([70, y, 550 - (i % 3) * 60, y], fill=(170, 175, 185), width=3)
    d.ellipse([400, 650, 540, 790], outline=(60, 90, 170), width=4)
    d.text((470, 720), "М.П.", font=font(20, True), fill=(60, 90, 170), anchor="mm")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _request():
    user, _ = get_user_model().objects.get_or_create(username="n.baltaev")
    user.is_superuser = True
    user.save()
    req = RequestFactory().post("/")
    req.user = user
    return req, user


def _generate(req, user, emp, what):
    """Приказ о приёме / трудовой договор — теми же функциями, что форма в карточке сотрудника."""
    from company.models import Company
    from docflow import services
    from docflow.models import CaseFile, Document, Journal
    from docflow.views import build_order_files, build_universal, order_blank
    company = Company.get()
    if what == "order":
        ini = staffdocs.order_initial(emp, company.director)
        doc = Document.objects.create(kind="order", subtype=ini["subtype"], title=ini["title"],
                                      doc_date=emp.hired_at, construction_object=emp.construction_object,
                                      summary=ini["summary"], case=CaseFile.by_index("02-02"),
                                      signer=company.director, author=services.employee_of(user))
        services.register(doc, user)
        blank = order_blank()
        if blank:
            build_order_files(doc, blank, services.employee_of(user), user)
        title = "Приказ о приёме"
    else:
        ini = staffdocs.contract_initial(emp, company, company.director)
        doc = Document.objects.create(kind="universal", subtype="Трудовой договор", title=ini["title"],
                                      doc_date=emp.hired_at, construction_object=emp.construction_object,
                                      summary=ini["summary"], case=CaseFile.by_index("02-01"), confidential=True,
                                      journal=Journal.objects.filter(kind="contract").first(),
                                      signer=company.director, author=services.employee_of(user),
                                      stamp={"blank": True})
        build_universal(doc, req)
        title = "Трудовой договор"
    Document.objects.filter(pk=doc.pk).update(reg_date=emp.hired_at)
    EmployeeDocument.objects.create(employee=emp, kind=what, document=doc, doc_date=emp.hired_at, title=title)


# Заявления по шаблону с полным циклом: кто на каком шаге (остальные заявления — просто сканы)
APPLICATION_FLOW = {"Жумабаев Ерлан Серикович": "registered", "Касымов Нурлан Маратович": "signed",
                    "Ахметова Айгерим Бакытовна": "awaiting", "Ибраев Руслан Ержанович": "created"}


def _application(user, emp, step):
    """Заявление о приёме — по шаблону, как кнопкой «Создать заявление», и дальше по шагам: печать,
    загрузка подписанного скана, регистрация."""
    from django.core.files.uploadedfile import SimpleUploadedFile

    from company.models import Company
    from docflow.forms import staff_qs

    from . import staffflow
    from . import stafftemplates as st
    from .models import StaffTemplate
    tpl = StaffTemplate.objects.filter(kind="application", is_active=True).first()
    if not tpl:
        return False
    company = Company.get()
    objects = {str(o.pk): o.name for o in ConstructionObject.objects.all()}
    people = {str(e.pk): e.full_name for e in staff_qs()}
    text = st.fill(tpl.body, st.text_values(st.form_fields(tpl, emp, company), objects, people))
    req = RequestFactory().post("/", {"stamp_form": "1"})
    req.user = user
    edoc = staffflow.create(template=tpl, worker=emp, text=text, user=user, request=req,
                            doc_date=emp.hired_at - timedelta(days=3))
    if step != "created":
        staffflow.track(edoc, "print", user)
    if step in ("signed", "registered"):
        scan = SimpleUploadedFile("scan.png", scan_png("application", emp.full_name, emp.hired_at - timedelta(days=3)))
        staffflow.upload_signed(edoc, scan, user)
    if step == "registered":
        staffflow.set_status(edoc, "registered", user)
    return True


def seed():
    today = date.today()
    ob = {o.code: o for o in ConstructionObject.objects.all()}
    req, user = _request()
    people = {
        "ATL-01": [
            ("Жумабаев Ерлан Серикович", "880412300517", "Каменщик", "+7 701 455 12 30", -58, 380000,
             ["application", "order", "contract", "med075", "id_card", "diploma", "prom_safety", "fire_min"]),
            ("Касымов Нурлан Маратович", "910923301288", "Электромонтажник", "+7 705 118 44 02", -40, 420000,
             ["application", "order", "med075", "id_card", "electro", "fire_min"]),
            ("Ахметова Айгерим Бакытовна", "950215400631", "Мастер участка", "+7 777 302 19 55", -21, 520000,
             ["application", "id_card"]),
        ],
        "DAR-01": [
            ("Садыков Бауыржан Кайратович", "870630300944", "Сварщик", "+7 702 640 77 18", -85, 450000,
             ["application", "order", "contract", "med075", "id_card", "diploma"]),
            ("Ибраев Руслан Ержанович", "930101302215", "Разнорабочий", "", -12, 280000, ["application"]),
        ],
    }
    for code, rows in people.items():
        obj = ob.get(code)
        if not obj:
            continue
        for name, iin, pos, phone, days, salary, kinds in rows:
            hired = today + timedelta(days=days)
            emp = SiteEmployee.objects.create(construction_object=obj, full_name=name, iin=iin, position=pos,
                                              phone=phone, hired_at=hired, salary=D(salary),
                                              address=f"г. {obj.city or 'Астана'}, ул. Абая, д. {10 + len(name) % 40}, кв. {len(iin) * 3 % 90 + 5}")
            for k in kinds:
                if k == "application" and name in APPLICATION_FLOW and _application(user, emp, APPLICATION_FLOW[name]):
                    continue
                if k in EmployeeDocument.GENERATED:
                    _generate(req, user, emp, k)
                    continue
                when = hired - timedelta(days=2)
                edoc = EmployeeDocument(employee=emp, kind=k, doc_date=when,
                                        valid_until=when + timedelta(days=365 if k == "med075" else 3 * 365)
                                        if k in EmployeeDocument.WITH_TERM else None)
                edoc.file.save(f"{k}-{emp.pk}.png", ContentFile(scan_png(k, name, when)), save=False)
                edoc.save()
                if k in staffdocs.REGISTER_BY_DEFAULT:
                    staffdocs.register(edoc, user)
                    edoc.document.__class__.objects.filter(pk=edoc.document_id).update(reg_date=when)

    # документы ОТ и ТБ объекта Atlant: журналы, договор страхования, приказ на начальника участка
    obj = ob.get("ATL-01")
    if obj:
        for k, days in (("j_intro", -60), ("j_work", -60), ("insurance", -55), ("o_chief", -58)):
            when = today + timedelta(days=days)
            d = ObjectSafetyDoc(construction_object=obj, kind=k, doc_date=when,
                                valid_until=when + timedelta(days=365) if k == "insurance" else None)
            d.file.save(f"{k}-{obj.pk}.png", ContentFile(scan_png(k, obj.name, when)), save=False)
            d.save()
            if k in staffdocs.SAFETY_REGISTER_BY_DEFAULT:
                staffdocs.register(d, user)
