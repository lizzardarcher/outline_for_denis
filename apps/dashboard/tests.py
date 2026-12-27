from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.dashboard.views import ProfileView
from bot.main.vpn_access_mode import subscription_link_enabled
from bot.models import (
    Country,
    Prices,
    ReferralSettings,
    Server,
    TelegramUser,
    UserProfile,
    VpnKey,
    VpnSubscription,
)


LOCMEM_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "dashboard-subscription-tests",
    }
}


class DashboardCabinetMixin:
    def _create_dashboard_user(self):
        User = get_user_model()
        self.django_user = User.objects.create_user(username="dash-user", password="secret")
        self.telegram_user = TelegramUser.objects.create(
            user_id=202,
            username="dash-user",
            first_name="Dash",
            subscription_status=True,
        )
        UserProfile.objects.create(user=self.django_user, telegram_user=self.telegram_user)
        Prices.objects.create(
            id=1,
            price_1=250,
            price_2=720,
            price_3=1350,
            price_4=2500,
            price_5=25,
        )
        ReferralSettings.objects.create(
            pk=1,
            level_1_percentage=10,
            level_2_percentage=5,
            level_3_percentage=3,
            level_4_percentage=2,
            level_5_percentage=1,
        )
        self.client.login(username="dash-user", password="secret")
        self.factory = RequestFactory()

    def _cabinet_html(self):
        request = self.factory.get("/dashboard/profile/")
        request.user = self.django_user
        view = ProfileView()
        view.request = request
        view.kwargs = {}
        context = view.get_context_data()
        return render_to_string("dashboard/includes/main-info.html", context, request=request)


@override_settings(CACHES=LOCMEM_CACHE, SUBSCRIPTION_LINK=True)
class DashboardSubscriptionTests(DashboardCabinetMixin, TestCase):
    def setUp(self):
        self._create_dashboard_user()
        VpnKey.objects.create(
            user=self.telegram_user,
            key_id="202",
            access_url="ss://legacy-dash",
            protocol="outline",
        )

    def test_legacy_key_shown_until_subscription_issued(self):
        html = self._cabinet_html()
        self.assertIn("ss://legacy-dash", html)
        self.assertIn("Получить подписку", html)
        self.assertNotIn("2010cloud.com/sub/", html)

    def test_subscription_replaces_legacy_key_in_cabinet(self):
        VpnSubscription.objects.create(
            user=self.telegram_user,
            panel=VpnSubscription.PANEL_MARZBAN,
            protocol_group=VpnSubscription.PROTOCOL_SS_VLESS,
            subscription_url="https://2010cloud.com/sub/dash-token",
        )
        html = self._cabinet_html()
        self.assertIn("https://2010cloud.com/sub/dash-token", html)
        self.assertIn("Получить подписку", html)
        self.assertNotIn("ss://legacy-dash", html)

    def test_both_subscriptions_shown_in_cabinet(self):
        VpnSubscription.objects.create(
            user=self.telegram_user,
            panel=VpnSubscription.PANEL_MARZBAN,
            protocol_group=VpnSubscription.PROTOCOL_SS_VLESS,
            subscription_url="https://2010cloud.com/sub/dash-token",
        )
        VpnSubscription.objects.create(
            user=self.telegram_user,
            panel=VpnSubscription.PANEL_CELERITY,
            protocol_group=VpnSubscription.PROTOCOL_HYSTERIA2,
            subscription_url="https://0810cloud.com/api/files/hy-token",
        )
        html = self._cabinet_html()
        self.assertIn("https://2010cloud.com/sub/dash-token", html)
        self.assertIn("https://0810cloud.com/api/files/hy-token", html)
        self.assertIn("Получить подписку", html)

    def test_unpaid_user_cannot_issue_subscription(self):
        self.telegram_user.subscription_status = False
        self.telegram_user.save(update_fields=["subscription_status"])
        response = self.client.post(
            reverse("get_new_key"),
            {"protocol_group": "ss_vless"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            secure=True,
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.json()["ok"])
        self.assertIn("оплаты", response.json()["message"].lower())
        self.assertFalse(VpnSubscription.objects.filter(user=self.telegram_user).exists())
        self.assertTrue(VpnKey.objects.filter(user=self.telegram_user).exists())

    @patch("apps.dashboard.views.issue_vpn_subscription_for_user")
    def test_paid_issue_calls_subscription_flow(self, issue_mock):
        issue_mock.return_value = (True, "Подписка SS / VLESS создана.", "https://2010cloud.com/sub/new")
        response = self.client.post(
            reverse("get_new_key"),
            {"protocol_group": "ss_vless"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            secure=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(response.json()["access_url"], "https://2010cloud.com/sub/new")
        issue_mock.assert_called_once()
        self.assertEqual(issue_mock.call_args.args[1], "ss_vless")


@override_settings(CACHES=LOCMEM_CACHE, SUBSCRIPTION_LINK=False)
class DashboardKeyModeTests(DashboardCabinetMixin, TestCase):
    def setUp(self):
        self._create_dashboard_user()
        self.country = Country.objects.create(name="DE", name_for_app="Германия")
        Server.objects.create(
            hosting="mb",
            ip_address="10.0.0.1",
            country=self.country,
            is_active=True,
            is_activated_vless=True,
        )
        VpnKey.objects.create(
            user=self.telegram_user,
            key_id="202",
            access_url="ss://legacy-dash",
            protocol="outline",
        )

    def test_cabinet_shows_key_and_create_form(self):
        html = self._cabinet_html()
        self.assertIn("ss://legacy-dash", html)
        self.assertIn("Сменить ключ", html)
        self.assertIn('name="country"', html)
        self.assertIn('name="protocol"', html)
        self.assertNotIn("Получить подписку", html)
        self.assertNotIn('name="protocol_group"', html)

    def test_existing_subscription_shown_until_key_issued(self):
        VpnKey.objects.filter(user=self.telegram_user).delete()
        VpnSubscription.objects.create(
            user=self.telegram_user,
            panel=VpnSubscription.PANEL_MARZBAN,
            protocol_group=VpnSubscription.PROTOCOL_SS_VLESS,
            subscription_url="https://2010cloud.com/sub/dash-token",
        )
        html = self._cabinet_html()
        self.assertIn("https://2010cloud.com/sub/dash-token", html)
        self.assertIn("пока вы не создадите новый ключ", html)
        self.assertIn("Создать ключ", html)

    def test_unpaid_user_cannot_issue_key(self):
        self.telegram_user.subscription_status = False
        self.telegram_user.save(update_fields=["subscription_status"])
        response = self.client.post(
            reverse("get_new_key"),
            {"country": "DE", "protocol": "vless"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            secure=True,
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.json()["ok"])
        self.assertIn("оплаты", response.json()["message"].lower())
        self.assertTrue(VpnKey.objects.filter(user=self.telegram_user).exists())

    @patch("apps.dashboard.views.issue_vpn_key_for_user")
    def test_paid_issue_calls_key_flow(self, issue_mock):
        issue_mock.return_value = (True, "Новый ключ создан!", "vless://new-key")
        response = self.client.post(
            reverse("get_new_key"),
            {"country": "DE", "protocol": "vless"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            secure=True,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ok"])
        self.assertEqual(response.json()["access_url"], "vless://new-key")
        issue_mock.assert_called_once()
        self.assertEqual(issue_mock.call_args.args[1], self.country)
        self.assertEqual(issue_mock.call_args.args[2], "vless")


class PublicCopyMixin:
    def _render_public(self, template, extra=None):
        request = RequestFactory().get("/")
        request.user = AnonymousUser()
        context = {"subscription_link_enabled": subscription_link_enabled()}
        if extra:
            context.update(extra)
        return render_to_string(template, context, request=request)


@override_settings(SUBSCRIPTION_LINK=False)
class PublicKeyCopyTests(PublicCopyMixin, TestCase):
    def setUp(self):
        self.prices = Prices.objects.create(
            id=1,
            price_1=250,
            price_2=720,
            price_3=1350,
            price_4=2500,
            price_5=25,
        )

    def test_public_pages_talk_about_keys(self):

        faq = self._render_public("home/sections/faq.html")
        prices = self._render_public("home/sections/price_detail.html", {"prices": self.prices})
        servers = self._render_public("dashboard/includes/servers.html", {"servers": []})
        oferta = self._render_public("home/sections/oferta_body.html")
        policy = self._render_public("home/sections/policy_body.html")
        self.assertIn("неограниченное количество устройств", faq)
        self.assertIn("Ключ на 1 месяц", prices)
        self.assertIn("Бесплатная замена ключа", prices)
        self.assertIn("можно создать ключ", servers)
        self.assertIn("генерации ключей", oferta)
        self.assertIn("генерации ключей", policy)


@override_settings(SUBSCRIPTION_LINK=True)
class PublicSubscriptionCopyTests(PublicCopyMixin, TestCase):
    def setUp(self):
        self.prices = Prices.objects.create(
            id=1,
            price_1=250,
            price_2=720,
            price_3=1350,
            price_4=2500,
            price_5=25,
        )

    def test_public_pages_talk_about_subscription(self):
        faq = self._render_public("home/sections/faq.html")
        prices = self._render_public("home/sections/price_detail.html", {"prices": self.prices})
        servers = self._render_public("dashboard/includes/servers.html", {"servers": []})
        oferta = self._render_public("home/sections/oferta_body.html")
        policy = self._render_public("home/sections/policy_body.html")
        self.assertIn("одну ссылку подписки", faq)
        self.assertIn("Подписка на 1 месяц", prices)
        self.assertIn("Бесплатное обновление подписки", prices)
        self.assertIn("страну выбирать не нужно", servers)
        self.assertIn("ссылки VPN-подписки", oferta)
        self.assertIn("VPN-подписке", policy)
