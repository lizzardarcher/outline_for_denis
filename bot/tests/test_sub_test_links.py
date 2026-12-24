
from unittest.mock import patch

from django.test import TestCase, override_settings

from bot.main.sub_test_links import resolve_subscription_link
from bot.models import TelegramUser, VpnKey, VpnSubscription


@override_settings(
    VPN_MARZBAN_ENABLED=True,
    MARZBAN_SUBSCRIPTION_HOST="2010cloud.com",
    CELERITY_SUBSCRIPTION_HOST="0810cloud.com",
    CELERITY_SUBSCRIPTION_PATH_PREFIX="/api/files",
    SUB_TEST_BOT_SOURCE_USERNAME="megafoll",
)
class SubTestLinksTests(TestCase):
    def setUp(self):
        self.user = TelegramUser.objects.create(
            user_id=777,
            username="megafoll",
            first_name="Mega",
            subscription_status=True,
        )
        VpnKey.objects.create(
            user=self.user,
            key_id="777",
            access_url="vless://keep-key",
            protocol="vless",
        )

    def test_missing_source_user(self):
        self.user.username = "other"
        self.user.save(update_fields=["username"])
        ok, message, url = resolve_subscription_link("ss_vless")
        self.assertFalse(ok)
        self.assertIsNone(url)
        self.assertIn("megafoll", message)

    @patch("bot.main.sub_test_links.MarzbanAPI")
    def test_ss_vless_rewrites_existing_marzban_url(self, marzban_cls):
        api = marzban_cls.return_value
        api.get_user.return_value = (
            True,
            {"subscription_url": "https://mvless.ru/sub/mega-token"},
        )

        ok, label, url = resolve_subscription_link("ss_vless")

        self.assertTrue(ok)
        self.assertEqual(label, "SS / VLESS")
        self.assertEqual(url, "https://2010cloud.com/sub/mega-token")
        api.create_user.assert_not_called()
        self.assertTrue(VpnKey.objects.filter(user=self.user).exists())
        self.assertFalse(VpnSubscription.objects.filter(user=self.user).exists())

    @patch("bot.main.sub_test_links._celerity_group_id", return_value="group-1")
    @patch("bot.main.sub_test_links.CelerityAPI")
    def test_hysteria_creates_panel_user_when_missing(self, celerity_cls, _gid):
        api = celerity_cls.return_value
        api.get_user.side_effect = [
            (False, "not found"),
            (True, {"subscriptionToken": "hy-token"}),
        ]
        api.create_user.return_value = (True, {"userId": "777"})

        ok, label, url = resolve_subscription_link("hysteria2")

        self.assertTrue(ok)
        self.assertEqual(label, "Hysteria2")
        self.assertEqual(url, "https://0810cloud.com/api/files/hy-token")
        api.create_user.assert_called_once()
        self.assertTrue(VpnKey.objects.filter(user=self.user).exists())
        self.assertFalse(VpnSubscription.objects.filter(user=self.user).exists())
