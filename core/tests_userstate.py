"""Все правки сохраняются в базе: настройки интерфейса, черновики форм, и всё это (вместе с остальными
разделами и загруженными файлами) переезжает на другой сервер через резервную копию."""
import io
import json
import tempfile

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import FormDraft, UserSetting

MEDIA = tempfile.mkdtemp()


def page_state(response):
    html = response.content.decode()
    start = html.index('<script id="pbState" type="application/json">') + len('<script id="pbState" type="application/json">')
    return json.loads(html[start:html.index("</script>", start)])


@override_settings(MEDIA_ROOT=MEDIA)
class UserSettingsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.boss = get_user_model().objects.create_superuser("boss", password="x")
        cls.other = get_user_model().objects.create_user("other", password="x")

    def setUp(self):
        self.client.force_login(self.boss)

    def api(self, name, payload):
        return self.client.post(reverse(name), json.dumps(payload), content_type="application/json")

    def test_setting_saved_updated_and_deleted(self):
        self.assertTrue(self.api("settings_api", {"key": "pb:obj", "value": "5"}).json()["ok"])
        self.api("settings_api", {"key": "df:cols:all", "value": ["date", "author"]})
        self.api("settings_api", {"key": "pb:obj", "value": "7"})
        self.assertEqual(UserSetting.objects.get(user=self.boss, key="pb:obj").value, "7")
        self.assertEqual(UserSetting.objects.get(key="df:cols:all").value, ["date", "author"])
        self.api("settings_api", {"key": "pb:obj", "value": None})
        self.assertFalse(UserSetting.objects.filter(key="pb:obj").exists())

    def test_settings_come_back_with_every_page_and_are_per_user(self):
        self.api("settings_api", {"key": "pb:obj", "value": "3"})
        state = page_state(self.client.get(reverse("dashboard")))
        self.assertEqual(state["settings"], {"pb:obj": "3"})
        self.client.force_login(self.other)
        self.assertEqual(page_state(self.client.get(reverse("dashboard")))["settings"], {})

    def test_api_needs_login_and_post(self):
        self.client.logout()
        self.assertEqual(self.api("settings_api", {"key": "a", "value": 1}).status_code, 302)
        self.client.force_login(self.boss)
        self.assertEqual(self.client.get(reverse("settings_api")).status_code, 405)
        self.assertEqual(self.api("settings_api", {"value": 1}).status_code, 400)

    def test_page_has_api_and_script(self):
        html = self.client.get(reverse("dashboard")).content.decode()
        self.assertIn('name="pb-api"', html)
        self.assertIn("userstate.js", html)


@override_settings(MEDIA_ROOT=MEDIA)
class FormDraftTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.boss = get_user_model().objects.create_superuser("boss", password="x")

    def setUp(self):
        self.client.force_login(self.boss)

    def save_draft(self, path, data, form="f0"):
        return self.client.post(reverse("drafts_api"), json.dumps({"path": path, "form": form, "data": data}),
                                content_type="application/json")

    def test_draft_saved_and_shown_on_reload(self):
        path = reverse("object_create")
        self.assertTrue(self.save_draft(path, {"name": ["ЖК Новый"], "code": ["AST-09"]}).json()["ok"])
        state = page_state(self.client.get(path))
        self.assertEqual(state["drafts"]["f0"]["data"]["name"], ["ЖК Новый"])
        # на других страницах черновик этой формы не нужен
        self.assertEqual(page_state(self.client.get(reverse("dashboard")))["drafts"], {})

    def test_draft_removed_after_form_is_saved(self):
        path = reverse("company_department_new")
        self.save_draft(path, {"name": ["Снабжение"]})
        r = self.client.post(path, {"name": "Снабжение", "order": "1", "_draft_page": path, "_draft_form": "f0"})
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context.get("form").errors)
        self.assertFalse(FormDraft.objects.exists())

    def test_failed_submit_keeps_draft(self):
        path = reverse("object_create")
        self.save_draft(path, {"name": ["ЖК Новый"]})
        r = self.client.post(path, {"name": "", "_draft_page": path, "_draft_form": "f0"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(FormDraft.objects.filter(path=path).exists())

    def test_form_posting_elsewhere_clears_its_page_draft(self):
        from staff.models import Task
        task = Task.objects.create(title="Проверить опалубку")
        page = reverse("dashboard")
        self.save_draft(page, {"note": ["x"]}, form="f1")
        self.save_draft(page, {"note": ["y"]}, form="f2")
        self.client.post(reverse("task_done", args=[task.pk]), {"_draft_page": page, "_draft_form": "f1"})
        self.assertEqual(list(FormDraft.objects.values_list("form", flat=True)), ["f2"])

    def test_empty_draft_deletes(self):
        path = reverse("object_create")
        self.save_draft(path, {"name": ["a"]})
        self.save_draft(path, None)
        self.assertFalse(FormDraft.objects.exists())

    def test_bad_path_rejected(self):
        self.assertEqual(self.save_draft("objects/new/", {"a": ["b"]}).status_code, 400)


@override_settings(MEDIA_ROOT=MEDIA)
class BackupCoversEverythingTests(TestCase):
    """Резервная копия переносит каждую таблицу каждого раздела и все загруженные файлы."""

    def test_full_roundtrip(self):
        from core.backup import export_zip, import_zip
        call_command("seed_demo", verbosity=0)
        boss = get_user_model().objects.filter(is_superuser=True).first() or \
            get_user_model().objects.create_superuser("boss", password="x")
        UserSetting.objects.create(user=boss, key="pb:obj", value="1")
        FormDraft.objects.create(user=boss, path="/objects/new/", data={"name": ["Черновик"]})
        skip = {"contenttypes", "sessions", "admin"}
        models = [m for m in apps.get_models() if m._meta.app_label not in skip and m._meta.label != "auth.Permission"]
        before = {m._meta.label: m.objects.count() for m in models}
        buf = io.BytesIO()
        manifest = export_zip(buf)
        for label in ("core.UserSetting", "core.FormDraft"):
            self.assertIn(label.lower(), manifest["models"])
        buf.seek(0)
        import_zip(buf, replace=True)
        after = {m._meta.label: m.objects.count() for m in models}
        self.assertEqual(before, after)
        self.assertEqual(FormDraft.objects.get().data, {"name": ["Черновик"]})
        self.assertEqual(UserSetting.objects.get(key="pb:obj").user.username, boss.username)
