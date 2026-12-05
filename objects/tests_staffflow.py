"""Заявление сотрудника и другие кадровые документы по шаблону: бланк не регистрируется, регистрируется только
загруженный подписанный файл (одна запись в Едином журнале); одна кнопка «Скачать» с выбором формата."""
import tempfile
from datetime import date

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from company.models import Company
from docflow.models import Document, Journal
from staff.models import Employee

from . import stafftemplates as st
from .models import ConstructionObject, EmployeeDocument, SiteEmployee, StaffTemplate

MEDIA = tempfile.mkdtemp()
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa7\x9a\xa0\xa0\x00\x00\x00\x00IEND\xaeB`\x82")


@override_settings(MEDIA_ROOT=MEDIA)
class StaffFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.boss = get_user_model().objects.create_superuser("boss", password="x", first_name="Нурбек",
                                                             last_name="Балтаев")
        cls.director = Employee.objects.create(full_name="Балтаев Нурбек Шарипжанулы", user=cls.boss)
        company = Company.get()
        company.director, company.name = cls.director, "ТОО «Paramount Buildings»"
        company.save()
        for kind, name, prefix, suffix in [("order", "Приказы", "", "ОД"), ("internal", "Внутренние", "ВН", "")]:
            Journal.objects.create(name=name, kind=kind, prefix=prefix, suffix=suffix, digits=3)
        cls.obj = ConstructionObject.objects.create(code="AST-01", name="ЖК Атлант", status="in_progress",
                                                    city="Астана")
        cls.w = SiteEmployee.objects.create(construction_object=cls.obj, full_name="Жумабаев Ерлан Серикович",
                                            iin="880412300517", position="Каменщик", phone="+7 701 455 12 30",
                                            address="г. Астана, ул. Абая, 10", hired_at=date(2026, 12, 1))
        cls.tpl = StaffTemplate.objects.get(kind="application")  # заявление — создано миграцией

    def setUp(self):
        self.client.force_login(self.boss)

    def tpl_url(self, kind="application"):
        return reverse("object_staff_template", args=[self.obj.pk, self.w.pk, kind])

    def create(self, kind="application"):
        r = self.client.get(self.tpl_url(kind))
        r = self.client.post(self.tpl_url(kind), {"text": r.context["text"], "doc_date": "2026-11-28",
                                                  "stamp_form": "1"})
        edoc = EmployeeDocument.objects.filter(employee=self.w, kind=kind).latest("pk")
        self.assertRedirects(r, reverse("object_staff_doc", args=[self.obj.pk, self.w.pk, edoc.pk]),
                             fetch_redirect_response=False)
        return edoc

    def doc_url(self, edoc, name="object_staff_doc", *extra):
        return reverse(name, args=[self.obj.pk, self.w.pk, edoc.pk, *extra])

    def test_application_template_is_users_text(self):
        names = [st.norm(n) for n in self.tpl.fields]
        for n in ("кому_должность", "кому_фио", "от_кого", "фио_сотрудника", "иин_сотрудника",
                  "адрес_сотрудника", "телефон_сотрудника", "название_организации", "должность_сотрудника",
                  "дата_начала_работы", "название_объекта", "город", "дата_заявления"):
            self.assertIn(n, names)
        self.assertEqual(self.tpl.blank, "plain")

    def test_application_header_right_bold_and_date_below_text(self):
        from docflow.pdf import M, W, template_layout
        from docflow.pdf import font, PT
        text = self.client.get(self.tpl_url()).context["text"]
        items = st.parse(text)
        head = [it for it in items if not it.get("gap")][:6]
        self.assertEqual(head[0]["text"], "Директору ТОО «Paramount Buildings»")
        self.assertTrue(all(it["align"] == "right" and it["bold"] for it in head))
        self.assertEqual(head[5]["text"], "Телефон: +7 701 455 12 30")
        # дата — ниже текста: перед ней три пустые строки, после неё — строка подписи
        i = next(k for k, it in enumerate(items) if it.get("text", "").startswith("«"))
        self.assertTrue(all(it.get("gap") for it in items[i - 3:i]))
        self.assertIn("Подпись", items[i + 2]["text"])
        # в PDF шапка — блоком у правого поля: строки начинаются в правой половине листа, не выходят за поле
        regular, bold = font(PT), font(PT, True)
        pages, _ = template_layout(items, 150, lambda w, b: (bold if b else regular).getlength(w),
                                   regular.getlength(" "))
        rows = pages[0][:6]
        for y, x0, row, _j, align, _s in rows:
            self.assertEqual(align, "left")
            self.assertEqual(x0, W - 2 * M - st.RIGHT_BLOCK)
            self.assertTrue(all(b for _, b, _ in row))
            self.assertLessEqual(M + x0 + sum(w for _, _, w in row), W - M + 1)

    def test_director_dative_from_company_settings(self):
        company = Company.get()
        company.director_position_dat, company.director_name_dat = "Генеральному директору", "Иванову Ивану Ивановичу"
        company.save()
        text = self.client.get(self.tpl_url()).context["text"]
        self.assertIn("Генеральному директору ТОО «Paramount Buildings»\nИванову Ивану Ивановичу\n", text)

    def test_migration_updates_untouched_application_template(self):
        import importlib
        from objects.models import HIRING_APPLICATION_TEMPLATE
        mig = importlib.import_module("objects.migrations.0010_application_header")
        from django.apps import apps
        self.tpl.body = mig.OLD_APPLICATION
        self.tpl.save()
        custom = StaffTemplate.objects.create(name="Своё", kind="application", body="Директору\nмой текст")
        mig.update_application(apps, None)
        self.tpl.refresh_from_db()
        custom.refresh_from_db()
        self.assertEqual(self.tpl.body, HIRING_APPLICATION_TEMPLATE)
        self.assertEqual(custom.body, "Директору\nмой текст")

    def test_card_has_create_application_button(self):
        r = self.client.get(reverse("object_staff_card", args=[self.obj.pk, self.w.pk]))
        self.assertContains(r, "Сформировать заявление")
        self.assertNotContains(r, "Создать заявление")
        self.assertContains(r, "г. Астана, ул. Абая, 10")

    def test_form_autofills_employee_data_without_stamp(self):
        r = self.client.get(self.tpl_url())
        text = r.context["text"]
        for part in ('<div align="right">\nДиректору ТОО «Paramount Buildings»\nБалтаеву Нурбеку Шарипжанулы\n'
                     "от Жумабаева Ерлана Сериковича\nИИН: 880412300517", "Адрес проживания: г. Астана, ул. Абая, 10",
                     "Телефон: +7 701 455 12 30", "в ТОО «Paramount Buildings» на должность Каменщик с 01.12.2026",
                     "на строительном объекте ЖК Атлант, расположенном в городе Астана"):
            self.assertIn(part, text)
        self.assertContains(r, "Сформировать заявление")
        self.assertNotContains(r, 'id="pbUseSign" checked')
        self.assertNotContains(r, "Ожидает подписи")

    def upload(self, edoc, name="скан.png", data=PNG):
        return self.client.post(self.doc_url(edoc, "object_staff_doc_signed"),
                                {"signed": SimpleUploadedFile(name, data, content_type="image/png")})

    def test_generate_does_not_register(self):
        records = Document.objects.exclude(number="").count()
        edoc = self.create()
        doc = edoc.document
        self.assertEqual(edoc.status, "created")
        self.assertEqual(edoc.created_by, self.boss)
        self.assertEqual(doc.number, "")  # бланк — без номера
        self.assertIsNone(doc.reg_date)
        self.assertEqual(doc.status, "draft")
        self.assertFalse(doc.events.filter(kind="register").exists())
        self.assertEqual(Document.objects.exclude(number="").count(), records)  # в журнале ничего нового
        self.assertEqual(doc.stamp.get("sign"), False)  # заявление сотрудник подписывает сам
        labels = [x["label"] for x in edoc.template_files]
        self.assertEqual((labels[0], labels[-1]), ("PDF", "JPEG"))  # Word — если загружен бланк .docx
        self.assertTrue(edoc.original_file.name.endswith(".pdf"))
        r = self.client.get(reverse("docflow_register"))
        self.assertNotContains(r, "Жумабаев Ерлан Серикович")
        r = self.client.get(self.doc_url(edoc))
        self.assertContains(r, "Не зарегистрирован")
        self.assertContains(r, "Загрузить и зарегистрировать")
        self.assertContains(r, "data-dlm-btn")  # одна кнопка «Скачать», формат — в меню по нажатию
        self.assertContains(r, "В каком формате скачать?")
        for gone in ("Ожидает подписи", "Изменить статус", "История операций", "Скачать PDF"):
            self.assertNotContains(r, gone)
        r = self.client.get(reverse("object_staff_card", args=[self.obj.pk, self.w.pk]))
        self.assertContains(r, "Загрузить подписанный файл")
        self.assertContains(r, "data-dlm-btn")

    def test_uploaded_file_is_registered_once(self):
        edoc = self.create()
        doc = edoc.document
        original = edoc.original_file.read()
        records = Document.objects.exclude(number="").count()
        r = self.upload(edoc)
        self.assertEqual(r.status_code, 302)
        edoc.refresh_from_db()
        doc.refresh_from_db()
        self.assertEqual(edoc.status, "registered")
        self.assertTrue(doc.number)
        self.assertEqual(doc.reg_date, date.today())
        self.assertEqual(doc.status, "registered")
        self.assertEqual(doc.file.name, edoc.signed_file.name)  # основной файл записи — загруженный документ
        self.assertEqual(edoc.signed_by, self.boss)
        self.assertIsNotNone(edoc.signed_at)
        self.assertEqual(Document.objects.exclude(number="").count(), records + 1)
        with edoc.original_file.open("rb") as f:
            self.assertEqual(f.read(), original)  # бланк не изменён
        number = doc.number
        r = self.client.get(reverse("docflow_register"))
        self.assertContains(r, number)
        self.assertContains(r, "Жумабаев Ерлан Серикович")
        self.assertContains(r, edoc.signed_file.url)
        self.assertContains(r, "Зарегистрирован")
        r = self.client.get(self.doc_url(edoc))
        self.assertContains(r, number)
        self.assertContains(r, "Загрузил")
        # замена файла — та же запись, тот же номер
        self.upload(edoc, "scan2.pdf", b"%PDF-1.4 test")
        doc.refresh_from_db()
        edoc.refresh_from_db()
        self.assertEqual(doc.number, number)
        self.assertTrue(edoc.signed_file.name.endswith(".pdf"))
        self.assertEqual(Document.objects.exclude(number="").count(), records + 1)
        r = self.client.get(reverse("docflow_register"))
        self.assertEqual(r.content.decode().count(number + "</a>"), 1)

    def test_upload_rejects_other_formats(self):
        edoc = self.create()
        self.upload(edoc, "scan.docx", b"x")
        edoc.refresh_from_db()
        self.assertFalse(edoc.signed_file)
        self.assertEqual(edoc.status, "created")
        self.assertEqual(edoc.document.number, "")
        for ext in ("pdf", "jpg", "jpeg"):
            self.upload(edoc, f"scan.{ext}")
            edoc.refresh_from_db()
            self.assertTrue(edoc.signed_file.name.endswith("." + ext))

    def test_old_status_routes_removed(self):
        edoc = self.create()
        base = self.doc_url(edoc)
        self.assertEqual(self.client.post(base + "status/", {"status": "registered"}).status_code, 404)
        self.assertEqual(self.client.get(base + "open/pdf/").status_code, 404)

    def test_same_for_order(self):
        edoc = self.create("order")
        self.assertEqual((edoc.status, edoc.document.number), ("created", ""))
        self.assertIn("№ " + st.BLANK, edoc.document.summary)  # номера в бланке нет
        self.upload(edoc, "prikaz.pdf", b"%PDF-1.4 test")
        edoc.refresh_from_db()
        self.assertEqual(edoc.status, "registered")
        self.assertEqual(edoc.document.kind, "order")
        self.assertTrue(edoc.document.number.endswith("ОД"))

    def test_migration_keeps_old_records(self):
        import importlib

        from django.apps import apps
        mig = importlib.import_module("objects.migrations.0011_template_draft_not_registered")
        a, b = self.create(), self.create()
        doc = a.document
        doc.number, doc.reg_date = "02-03/ВН-001", None
        doc.save()
        EmployeeDocument.objects.filter(pk=a.pk).update(status="awaiting")
        a.refresh_from_db()
        a.signed_file.save("x.png", ContentFile(PNG))
        EmployeeDocument.objects.filter(pk=a.pk).update(status="signed")
        EmployeeDocument.objects.filter(pk=b.pk).update(status="awaiting")
        mig.forwards(apps, None)
        a.refresh_from_db()
        b.refresh_from_db()
        doc.refresh_from_db()
        self.assertEqual((a.status, b.status), ("registered", "created"))
        self.assertEqual(doc.number, "02-03/ВН-001")  # запись в журнале осталась
        self.assertIsNotNone(doc.reg_date)

    def test_decline_names(self):
        self.assertEqual(st.decline("Жумабаев Ерлан Серикович"), "Жумабаева Ерлана Сериковича")
        self.assertEqual(st.decline("Ахметова Айгерим Бакытовна"), "Ахметовой Айгерим Бакытовны")
        self.assertEqual(st.decline_short("Балтаев Нурбек Шарипжанулы"), "Балтаеву Н. Ш.")
        self.assertEqual(st.position_dative("Генеральный директор"), "Генеральному директору")
