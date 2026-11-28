
import json

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from bot.models import Country, Server
from bot.server_cheatsheet import CHEATSHEET_PATH, load_server_cheatsheet


User = get_user_model()


@override_settings(
    SUPPORT_ACCOUNT="support-servers",
    SECURE_SSL_REDIRECT=False,
)
class ServerChangelistAdminTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            "admin-servers",
            password="secret123!",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username="admin-servers", password="secret123!")
        self.country = Country.objects.create(name="DE", name_for_app="Германия", is_active=True)
        self.pending = Server.objects.create(
            hosting="Zomro pending",
            ip_address="10.8.0.1",
            user="root",
            password='p<ass>"x',
            country=self.country,
            is_active=True,
            node_role=Server.NODE_ROLE_HYSTERIA2,
            is_c3celeryty_activated=False,
        )
        self.ready = Server.objects.create(
            hosting="Zomro ready",
            ip_address="10.8.0.2",
            user="root",
            password="ready-secret",
            country=self.country,
            is_active=True,
            node_role=Server.NODE_ROLE_VLESS,
            is_activated_vless=True,
        )

    def test_changelist_has_live_search_shortcuts_and_copy(self):
        response = self.client.get(reverse("admin:bot_server_changelist"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "srv-live-search")
        self.assertContains(response, "Без установки")
        self.assertContains(response, "10.8.0.1")
        self.assertContains(response, "10.8.0.2")
        self.assertContains(response, "srv-copy")
        self.assertContains(response, "карточка")
        self.assertContains(response, reverse("admin:bot_server_panel_health"))
        self.assertContains(response, "Установка")

    def test_install_filter_keeps_pending_only(self):
        response = self.client.get(reverse("admin:bot_server_changelist"), {"install": "pending"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "10.8.0.1")
        self.assertNotContains(response, "10.8.0.2")

    def test_cheatsheet_tab_renders_records(self):
        response = self.client.get(
            reverse("admin:bot_server_changelist"),
            {"view": "sheet", "sheet_server": str(self.pending.pk)},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "marzban-node.sh")
        self.assertContains(response, "key.pem")
        self.assertContains(response, "permission denied")
        self.assertContains(response, "pinSHA256")
        self.assertContains(response, "srv-sheet-servers")
        self.assertContains(response, "10.8.0.1")
        self.assertNotContains(response, 'id="srv-live-search"')

    def test_cheatsheet_file_has_two_sections(self):
        data = json.loads(CHEATSHEET_PATH.read_text(encoding="utf-8"))
        loaded = load_server_cheatsheet()
        self.assertEqual([item["id"] for item in loaded["sections"]], ["marzban-node", "celerity-key-pin"])
        self.assertEqual(data["sections"][0]["title"], loaded["sections"][0]["title"])
        self.assertIn("{ip}", loaded["sections"][0]["items"][0]["body"])
        self.assertIn("zz-root.conf", loaded["sections"][1]["items"][2]["body"])
