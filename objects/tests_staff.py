"""Сотрудники объекта: карточка с комплектом документов, загрузка сканов, приказ и договор на бланке,
регистрация в Едином журнале."""
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from company.models import Company
from docflow.models import Document, Journal
from staff.models import Employee

from .models import ConstructionObject, EmployeeDocument, SiteEmployee

MEDIA = tempfile.mkdtemp()
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xff\xff?\x00\x05\xfe\x02\xfe\xa75\x81\x84\x00\x00\x00\x00IEND\xaeB`\x82")


@override_settings(MEDIA_ROOT=MEDIA)
class SiteStaffTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.boss = get_user_model().objects.create_superuser("boss", password="x")
        director = Employee.objects.create(full_name="Балтаев Нурбек Шарипжанулы")
        company = Company.get()
        company.director = director
        company.save()
        for kind, name, prefix, suffix in [("order", "Приказы", "", "ОД"), ("contract", "Договоры", "Д", ""),
                                           ("internal", "Внутренние", "ВН", "")]:
            Journal.objects.create(name=name, kind=kind, prefix=prefix, suffix=suffix, digits=3,
                                   case_index=kind != "contract")
        cls.obj = ConstructionObject.objects.create(code="AST-01", name="ЖК Атлант", status="in_progress")
        cls.other = ConstructionObject.objects.create(code="AST-02", name="Школа", status="in_progress")
        cls.w = SiteEmployee.objects.create(construction_object=cls.obj, full_name="Жумабаев Ерлан Серикович",
                                            iin="880412300517", position="Каменщик", salary=380000)

    def setUp(self):
        self.client.force_login(self.boss)

    def test_add_employee_inside_object_opens_card(self):
        r = self.client.post(reverse("object_new", args=[self.obj.pk, "employee"]), {
            "construction_object": self.obj.pk, "full_name": "Касымов Нурлан", "position": "Электрик",
            "hired_at": "2026-12-01", "salary": "420 000", "status": "active"})
        w = SiteEmployee.objects.get(full_name="Касымов Нурлан")
        self.assertRedirects(r, reverse("object_staff_card", args=[self.obj.pk, w.pk]))
        self.assertEqual(w.construction_object, self.obj)

    def test_staff_tab_and_card_show_missing_documents(self):
        r = self.client.get(reverse("object_tab", args=[self.obj.pk, "staff"]))
        self.assertContains(r, "Жумабаев Ерлан Серикович")
        self.assertContains(r, "0 из 5")
        r = self.client.get(reverse("object_staff_card", args=[self.obj.pk, self.w.pk]))
        self.assertContains(r, "Медицинская справка 075")
        self.assertContains(r, "Не хватает")
        self.assertContains(r, reverse("object_staff_generate", args=[self.obj.pk, self.w.pk, "order"]))

    def test_each_object_has_its_own_staff(self):
        r = self.client.get(reverse("object_staff_card", args=[self.other.pk, self.w.pk]))
        self.assertEqual(r.status_code, 404)
        r = self.client.get(reverse("object_tab", args=[self.other.pk, "staff"]))
        self.assertNotContains(r, "Жумабаев")

    def test_upload_scan_without_registration(self):
        url = reverse("object_staff_upload", args=[self.obj.pk, self.w.pk, "med075"])
        self.assertContains(self.client.get(url), "Медицинская справка 075")
        r = self.client.post(url, {"kind": "med075", "doc_date": "2026-12-01", "valid_until": "2027-12-01",
                                   "file": SimpleUploadedFile("spravka.png", PNG, "image/png")})
        self.assertRedirects(r, reverse("object_staff_card", args=[self.obj.pk, self.w.pk]))
        d = self.w.docs.get()
        self.assertEqual(d.kind, "med075")
        self.assertTrue(d.is_image)
        self.assertIsNone(d.document)
        self.assertNotIn("Медицинская справка 075", self.w.missing)
        # загруженный скан виден во вкладке «Документы» объекта
        self.assertContains(self.client.get(reverse("object_tab", args=[self.obj.pk, "docs"])), "Сотрудники")

    def test_upload_with_registration_gets_number_and_appears_in_unified_journal(self):
        url = reverse("object_staff_upload", args=[self.obj.pk, self.w.pk, "application"])
        self.client.post(url, {"kind": "application", "doc_date": "2026-12-01", "register": "on",
                               "file": SimpleUploadedFile("zayavlenie.pdf", b"%PDF-1.4 test", "application/pdf")})
        d = self.w.docs.get()
        self.assertTrue(d.reg_number.startswith("02-03/ВН-"))
        self.assertEqual(d.document.construction_object, self.obj)
        self.assertEqual(d.document.file.name, d.file.name)  # файл один — журнал ссылается на него
        r = self.client.get(reverse("docflow_register"))
        self.assertContains(r, d.reg_number)
        self.assertContains(r, "Жумабаев Ерлан Серикович")
        self.assertContains(r, d.file.url)

    def test_generate_order_prefilled_registered_and_linked(self):
        url = reverse("object_staff_generate", args=[self.obj.pk, self.w.pk, "order"])
        r = self.client.get(url)
        self.assertContains(r, "О приёме на работу Жумабаев Ерлан Серикович")
        self.assertContains(r, "Каменщик")
        form = r.context["form"]
        data = {k: v for k, v in form.initial.items() if v is not None}
        data.update({"title": "О приёме на работу Жумабаев Ерлан Серикович", "doc_date": "2026-12-01",
                     "priority": "normal"})
        r = self.client.post(url, data)
        self.assertRedirects(r, reverse("object_staff_card", args=[self.obj.pk, self.w.pk]))
        e = self.w.docs.get(kind="order")
        self.assertEqual(e.document.kind, "order")
        self.assertTrue(e.document.number.startswith("02-02/"))
        self.assertEqual(e.document.construction_object, self.obj)
        self.assertIn(e.document.number, self.client.get(reverse("docflow_register")).content.decode())

    def test_generate_contract_numbered_by_contract_journal(self):
        url = reverse("object_staff_generate", args=[self.obj.pk, self.w.pk, "contract"])
        r = self.client.get(url)
        self.assertContains(r, "380 000 тенге")
        data = {k: v for k, v in r.context["form"].initial.items() if v is not None}
        data.update({"doc_date": "2026-12-01"})
        r = self.client.post(url, data)
        self.assertRedirects(r, reverse("object_staff_card", args=[self.obj.pk, self.w.pk]))
        doc = EmployeeDocument.objects.get(employee=self.w, kind="contract").document
        self.assertEqual(doc.journal.kind, "contract")
        self.assertTrue(doc.number.startswith("Д-"))
        self.assertTrue(doc.file.name.endswith(".pdf"))
        self.assertEqual(doc.subtype, "Трудовой договор")

    def test_unified_journal_lists_all_registered_documents(self):
        j = Journal.objects.get(kind="order")
        Document.objects.create(kind="order", title="О режиме работы", number="01-03/1-ОД", journal=j)
        Document.objects.create(kind="order", title="Черновик без номера")
        r = self.client.get(reverse("docflow_register"))
        self.assertContains(r, "01-03/1-ОД")
        self.assertNotContains(r, "Черновик без номера")
