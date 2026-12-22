from unittest.mock import patch

from django.test import TestCase, override_settings

from bot.main.vpn_subscription_issue import (
    build_celerity_subscription_url,
    build_marzban_subscription_url,
    issue_vpn_subscription_for_user,
    rewrite_subscription_host,
)
from bot.models import Country, Server, TelegramUser, VpnKey, VpnSubscription


@override_settings(
    VPN_MARZBAN_ENABLED=True,
    MARZBAN_SUBSCRIPTION_HOST="2010cloud.com",
    CELERITY_SUBSCRIPTION_HOST="0810cloud.com",
    CELERITY_SUBSCRIPTION_PATH_PREFIX="/api/files",
)
class VpnSubscriptionIssueTests(TestCase):
    def setUp(self):
        self.country = Country.objects.create(name="DE", name_for_app="Германия")
        Server.objects.create(
            hosting="mb",
            ip_address="10.0.0.1",
            country=self.country,
            is_active=True,
            is_activated_vless=True,
        )
        Server.objects.create(
            hosting="hy",
            ip_address="10.0.0.2",
            country=self.country,
            is_active=True,
            is_c3celeryty_activated=True,
        )
        self.user = TelegramUser.objects.create(
            user_id=101,
            username="subuser",
            first_name="Sub",
            subscription_status=True,
        )
        VpnKey.objects.create(
            user=self.user,
            key_id="101",
            access_url="ss://legacy",
            protocol="outline",
        )

    def test_rewrite_marzban_host(self):
        self.assertEqual(
            rewrite_subscription_host("https://mvless.ru/sub/abc", "2010cloud.com"),
            "https://2010cloud.com/sub/abc",
        )
        self.assertEqual(
            build_marzban_subscription_url({"subscription_url": "https://mvless.ru/sub/abc"}),
            "https://2010cloud.com/sub/abc",
        )
        self.assertEqual(
            build_marzban_subscription_url({"subscription_url": "/sub/abc"}),
            "https://2010cloud.com/sub/abc",
        )

    def test_celerity_url_uses_stub_domain(self):
        self.assertEqual(
            build_celerity_subscription_url("tok123"),
            "https://0810cloud.com/api/files/tok123",
        )

    def test_legacy_key_kept_until_reissue(self):
        self.assertTrue(VpnKey.objects.filter(user=self.user, access_url="ss://legacy").exists())
        self.assertFalse(VpnSubscription.objects.filter(user=self.user).exists())

    def test_unpaid_user_cannot_issue(self):
        self.user.subscription_status = False
        self.user.save(update_fields=["subscription_status"])
        ok, message, url = issue_vpn_subscription_for_user(self.user, "ss_vless")
        self.assertFalse(ok)
        self.assertIsNone(url)
        self.assertIn("оплаты", message.lower())

    @patch("bot.main.vpn_subscription_issue.try_delete_pasarguard_user")
    @patch("bot.main.vpn_subscription_issue.try_delete_celerity_user")
    @patch("bot.main.vpn_subscription_issue.MarzbanAPI")
    def test_marzban_issue_rewrites_url_and_clears_legacy_key(self, marzban_cls, delete_celerity, _pg):
        api = marzban_cls.return_value
        api.create_user.return_value = (True, {"username": "101"})
        api.get_user.return_value = (
            True,
            {"subscription_url": "https://mvless.ru/sub/marz-token"},
        )

        ok, _message, url = issue_vpn_subscription_for_user(self.user, "ss_vless")

        self.assertTrue(ok)
        self.assertEqual(url, "https://2010cloud.com/sub/marz-token")
        api.create_user.assert_called_once()
        self.assertIsNone(api.create_user.call_args.kwargs.get("protocol"))
        delete_celerity.assert_called_once_with(self.user.user_id)
        sub = VpnSubscription.objects.get(user=self.user)
        self.assertEqual(sub.panel, VpnSubscription.PANEL_MARZBAN)
        self.assertEqual(sub.protocol_group, VpnSubscription.PROTOCOL_SS_VLESS)
        self.assertEqual(sub.subscription_url, url)
        self.assertFalse(VpnKey.objects.filter(user=self.user).exists())

    @patch("bot.main.vpn_subscription_issue.try_delete_pasarguard_user")
    @patch("bot.main.vpn_subscription_issue._celerity_group_id", return_value="group-1")
    @patch("bot.main.vpn_subscription_issue.CelerityAPI")
    @patch("bot.main.vpn_subscription_issue.MarzbanAPI")
    def test_celerity_issue_uses_stub_and_deletes_marzban(self, marzban_cls, celerity_cls, _gid, _pg):
        marzban = marzban_cls.return_value
        celerity = celerity_cls.return_value
        celerity.create_user.return_value = (True, {"userId": "101"})
        celerity.get_user.return_value = (True, {"subscriptionToken": "cel-token"})

        ok, _message, url = issue_vpn_subscription_for_user(self.user, "hysteria2")

        self.assertTrue(ok)
        self.assertEqual(url, "https://0810cloud.com/api/files/cel-token")
        marzban.delete_user.assert_called()
        sub = VpnSubscription.objects.get(user=self.user)
        self.assertEqual(sub.panel, VpnSubscription.PANEL_CELERITY)
        self.assertEqual(sub.protocol_group, VpnSubscription.PROTOCOL_HYSTERIA2)
        self.assertEqual(VpnSubscription.objects.filter(user=self.user).count(), 1)

    @patch("bot.main.vpn_subscription_issue.try_delete_pasarguard_user")
    @patch("bot.main.vpn_subscription_issue._celerity_group_id", return_value="group-1")
    @patch("bot.main.vpn_subscription_issue.CelerityAPI")
    @patch("bot.main.vpn_subscription_issue.MarzbanAPI")
    @patch("bot.main.vpn_subscription_issue.try_delete_celerity_user")
    def test_switch_keeps_single_subscription(
        self, _del_cel, marzban_cls, celerity_cls, _gid, _pg
    ):
        marzban = marzban_cls.return_value
        marzban.create_user.return_value = (True, {})
        marzban.get_user.return_value = (
            True,
            {"subscription_url": "https://mvless.ru/sub/one"},
        )
        issue_vpn_subscription_for_user(self.user, "ss_vless")

        celerity = celerity_cls.return_value
        celerity.create_user.return_value = (True, {})
        celerity.get_user.return_value = (True, {"subscriptionToken": "two"})
        ok, _message, url = issue_vpn_subscription_for_user(self.user, "hysteria2")

        self.assertTrue(ok)
        self.assertEqual(VpnSubscription.objects.filter(user=self.user).count(), 1)
        sub = VpnSubscription.objects.get(user=self.user)
        self.assertEqual(sub.protocol_group, VpnSubscription.PROTOCOL_HYSTERIA2)
        self.assertEqual(sub.subscription_url, url)


class VpnKeyIssueDeletesSubscriptionTests(TestCase):
    def setUp(self):
        self.country = Country.objects.create(name="DE", name_for_app="Германия")
        Server.objects.create(
            hosting="mb",
            ip_address="10.0.0.1",
            country=self.country,
            is_active=True,
            is_activated_vless=True,
        )
        self.user = TelegramUser.objects.create(
            user_id=303,
            username="keyuser",
            first_name="Key",
            subscription_status=True,
        )
        VpnSubscription.objects.create(
            user=self.user,
            panel=VpnSubscription.PANEL_MARZBAN,
            protocol_group=VpnSubscription.PROTOCOL_SS_VLESS,
            subscription_url="https://2010cloud.com/sub/keep-until-key",
        )

    @patch("bot.main.vpn_key_issue.try_delete_celerity_user")
    @patch("bot.main.vpn_key_issue._create_vless_outline_users")
    def test_successful_key_issue_deletes_subscription(self, create_users, _del_cel):
        from bot.main.vpn_key_issue import issue_vpn_key_for_user

        create_users.return_value = {"links": ["vless://10.0.0.1:443"]}
        ok, _message, url = issue_vpn_key_for_user(self.user, self.country, "vless")
        self.assertTrue(ok)
        self.assertEqual(url, "vless://10.0.0.1:443")
        self.assertTrue(VpnKey.objects.filter(user=self.user, access_url=url).exists())
        self.assertFalse(VpnSubscription.objects.filter(user=self.user).exists())

    @patch("bot.main.vpn_key_issue.try_delete_celerity_user")
    @patch("bot.main.vpn_key_issue._create_vless_outline_users", side_effect=ValueError("panel down"))
    def test_failed_key_issue_keeps_subscription(self, _create_users, _del_cel):
        from bot.main.vpn_key_issue import issue_vpn_key_for_user

        ok, _message, url = issue_vpn_key_for_user(self.user, self.country, "vless")
        self.assertFalse(ok)
        self.assertIsNone(url)
        self.assertTrue(VpnSubscription.objects.filter(user=self.user).exists())
