
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.template.loader import render_to_string
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from apps.dashboard.views import ProfileView
from bot.models import Prices, ReferralSettings, TelegramUser, UserProfile, VpnKey, VpnSubscription


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "dashboard-subscription-tests",
        }
    }
)
class DashboardSubscriptionTests(TestCase):
    def setUp(self):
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
        VpnKey.objects.create(
            user=self.telegram_user,
            key_id="202",
            access_url="ss://legacy-dash",
            protocol="outline",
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
        self.assertIn("Обновить подписку", html)
        self.assertNotIn("ss://legacy-dash", html)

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
