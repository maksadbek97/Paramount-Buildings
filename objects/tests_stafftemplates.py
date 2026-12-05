"""Кадровые документы по шаблону: поля из карточки сотрудника, сборка текста, правка текста перед сохранением,
регистрация, PDF / Word / JPEG в карточке сотрудника, правка шаблона администратором."""
import io
import tempfile
import zipfile
from datetime import date
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from company.models import Company
from docflow import blank_docx, pdf
from docflow.models import Journal
from staff.models import Employee

from . import stafftemplates as st
from .models import ConstructionObject, EmployeeDocument, SiteEmployee, StaffTemplate

MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=MEDIA)
class StaffTemplateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.boss = get_user_model().objects.create_superuser("boss", password="x")
        cls.director = Employee.objects.create(full_name="Балтаев Нурбек Шарипжанулы")
        cls.foreman = Employee.objects.create(full_name="Равшанов Огабек Атабекович")
        company = Company.get()
        company.director = cls.director
        company.save()
        for kind, name, prefix, suffix in [("order", "Приказы", "", "ОД"), ("internal", "Внутренние", "ВН", "")]:
            Journal.objects.create(name=name, kind=kind, prefix=prefix, suffix=suffix, digits=3)
        cls.obj = ConstructionObject.objects.create(code="AST-01", name="ЖК Атлант", status="in_progress",
                                                    city="Астана", foreman=cls.foreman)
        cls.w = SiteEmployee.objects.create(construction_object=cls.obj, full_name="Жумабаев Ерлан Серикович",
                                            position="Каменщик", hired_at=date(2026, 12, 1), salary=380000)
        cls.tpl = StaffTemplate.objects.get(kind="order")  # приказ о приёме — создан миграцией

    def setUp(self):
        self.client.force_login(self.boss)

    def url(self, kind="order"):
        return reverse("object_staff_template", args=[self.obj.pk, self.w.pk, kind])

    def test_hiring_order_template_is_seeded(self):
        names = [st.norm(n) for n in self.tpl.fields]
        for n in ("номер_приказа", "дата_приказа", "фио_сотрудника", "должность", "дата_приема", "название_объекта",
                  "город", "ответственный", "дата_заявления", "должность_руководителя", "фио_директора",
                  "дата_ознакомления"):
            self.assertIn(n, names)
        self.assertIn("согласно штатному расписанию", self.tpl.body)

    def test_fields_prefilled_from_employee_object_and_company(self):
        fields = {f["key"]: f for f in st.form_fields(self.tpl, self.w, Company.get(), "02-02/001-ОД")}
        self.assertEqual(fields["фио_сотрудника"]["fio"], ["Жумабаев", "Ерлан", "Серикович"])
        self.assertEqual(fields["должность"]["value"], "Каменщик")
        self.assertEqual(fields["дата_приема"]["value"], "2026-12-01")
        self.assertEqual(fields["название_объекта"]["value"], str(self.obj.pk))
        self.assertEqual(fields["город"]["value"], "Астана")
        self.assertEqual(fields["ответственный"]["value"], str(self.foreman.pk))
        self.assertEqual(fields["фио_директора"]["value"], "Балтаев Н. Ш.")
        self.assertEqual(fields["номер_приказа"]["value"], "02-02/001-ОД")

    def test_fill_and_parse(self):
        text = st.fill("Принять {{ФИО_сотрудника}} с {{дата_приёма}} в {{город}}",
                       {"фио_сотрудника": "Жумабаев Е. С.", "Дата_приема": "01.12.2026"})
        self.assertEqual(text, "Принять Жумабаев Е. С. с 01.12.2026 в ________")
        items = st.parse('ПРИКАЗ\n<div align="center">\nО ПРИЁМЕ\n</div>\nПРИКАЗЫВАЮ:\n1. Принять.\n\n'
                         'в городе ________\nДиректор ______________ /Б./')
        self.assertEqual((items[0]["align"], items[0]["bold"]), ("center", True))
        self.assertEqual((items[1]["text"], items[1]["align"]), ("О ПРИЁМЕ", "center"))
        self.assertEqual((items[2]["align"], items[2]["bold"]), ("left", True))
        self.assertTrue(items[3]["indent"])
        self.assertTrue(items[4].get("gap"))
        self.assertFalse(items[5]["sign"])  # пустое поле — не строка подписи
        self.assertTrue(items[6]["sign"])

    def test_docx_on_order_blank(self):
        blank = Path(__file__).resolve().parent.parent / "docflow" / "blanks" / "paramount-blank-prikaz.docx"
        docx = blank_docx.template_docx(blank.read_bytes(), text="ПРИКАЗ\nДиректор ______________ /Б./",
                                        keep_anchored=False, executor="Балтаев Н. Ш.", blank_number="000007")
        xml = zipfile.ZipFile(io.BytesIO(docx)).read("word/document.xml").decode()
        self.assertIn("Директор ______________ /Б./", xml)
        self.assertIn("Исп: Балтаев Н. Ш.", xml)
        self.assertIn("000007", xml)

    def test_card_offers_upload_or_template(self):
        r = self.client.get(reverse("object_staff_card", args=[self.obj.pk, self.w.pk]))
        self.assertContains(r, "Сформировать приказ")
        self.assertContains(r, "Сформировать по шаблону")
        self.assertNotContains(r, "Создать по шаблону")
        self.assertContains(r, self.url("order"))
        self.assertContains(r, reverse("object_staff_upload", args=[self.obj.pk, self.w.pk, "order"]))

    def test_form_shows_full_text(self):
        r = self.client.get(self.url())
        self.assertContains(r, "Принять Жумабаев Ерлан Серикович на работу на должность Каменщик с 01.12.2026.")
        self.assertContains(r, "строительный объект ЖК Атлант, расположенный в городе Астана.")
        self.assertContains(r, "Равшанов Огабек Атабекович")
        self.assertContains(r, "Директор ______________ /Балтаев Н. Ш./")
        # одна кнопка «Скачать», формат — в меню по нажатию
        self.assertContains(r, "data-dlm-btn")
        self.assertContains(r, "В каком формате скачать?")
        self.assertContains(r, 'id="pbOrderJpg"')
        self.assertNotContains(r, "Скачать JPEG")
        self.assertNotContains(r, "Скачать PDF")
        self.assertContains(r, 'name="f_дата_приема"')

    def test_no_template_for_kind(self):
        r = self.client.get(self.url("med075"))
        self.assertContains(r, "шаблона пока нет")

    def test_save_puts_blank_files_into_card_without_registration(self):
        r = self.client.get(self.url())
        number = r.context["number"]
        text = r.context["text"].replace("Каменщик", "Мастер участка")  # правка текста перед сохранением
        r = self.client.post(self.url(), {"text": text, "doc_date": "2026-12-05",
                                          "author": self.director.pk, "stamp_form": "1", "use_sign": "1",
                                          "use_seal": "1"})
        edoc = EmployeeDocument.objects.get(employee=self.w, kind="order")
        self.assertRedirects(r, reverse("object_staff_doc", args=[self.obj.pk, self.w.pk, edoc.pk]),
                             fetch_redirect_response=False)
        doc = edoc.document
        self.assertEqual((number, doc.number), ("", ""))  # бланк не регистрируется
        self.assertIn("Мастер участка", doc.summary)
        self.assertEqual(doc.kind, "order")
        self.assertTrue(doc.file.name.endswith(".pdf"))
        names = sorted(f.name.rsplit(".", 1)[-1] for f in doc.files.all())
        self.assertIn("jpg", names)
        self.assertIn("pdf", names)
        self.assertEqual([x["label"] for x in edoc.extra_files][-1], "JPEG")
        r = self.client.get(reverse("object_staff_card", args=[self.obj.pk, self.w.pk]))
        self.assertContains(r, "Загрузить подписанный файл")
        self.assertContains(r, "JPEG")

    def test_blank_has_no_number_until_signed_file(self):
        r = self.client.get(self.url())
        self.assertEqual(r.context["number"], "")
        self.assertIn("№ " + st.BLANK, r.context["text"])  # номер в бланке пустой
        self.client.post(self.url(), {"text": r.context["text"]})
        doc = EmployeeDocument.objects.get(employee=self.w, kind="order").document
        self.assertEqual(doc.number, "")

    def test_admin_edits_template_text(self):
        body = self.tpl.body.replace("ПРИКАЗЫВАЮ:", "ПРИКАЗЫВАЮ:\nПримечание: {{примечание}}")
        r = self.client.post(reverse("docflow_staff_template_edit", args=[self.tpl.pk]), {
            "name": self.tpl.name, "kind": "order", "blank": "order", "is_active": "on", "body": body})
        self.assertEqual(r.status_code, 302)
        self.tpl.refresh_from_db()
        self.assertIn("{{примечание}}", self.tpl.body)
        r = self.client.get(self.url())
        self.assertContains(r, 'name="f_примечание"')
        r = self.client.get(reverse("docflow_templates"))
        self.assertContains(r, "Шаблоны кадровых документов")
        self.assertContains(r, "примечание")

    def test_only_admin_edits_templates(self):
        user = get_user_model().objects.create_user("clerk", password="x")
        self.client.force_login(user)
        r = self.client.post(reverse("docflow_staff_template_edit", args=[self.tpl.pk]), {"body": "x"})
        self.assertEqual(r.status_code, 302)
        self.tpl.refresh_from_db()
        self.assertNotEqual(self.tpl.body, "x")

    def test_generators_long_text_pages(self):
        text = self.tpl.body + "\n" + "\n".join(f"{i}. Длинный пункт приказа для проверки переноса на вторую "
                                                 f"страницу документа." for i in range(7, 40))
        pages = pdf.template_pages(Company.get(), text, letterhead=True, sign=True, seal=True)
        self.assertGreater(len(pages), 1)
        self.assertTrue(pdf.template_pdf(Company.get(), text).startswith(b"%PDF"))
        img = Image.open(io.BytesIO(pdf.template_jpeg(Company.get(), text)))
        self.assertEqual(img.size, (1240, 1754 * len(pages)))
