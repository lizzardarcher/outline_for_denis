from datetime import datetime, time, timedelta


from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from bot.models import Logging, TelegramUser, Transaction, VpnSubscription
from bot.vpn_subscription_stats import build_daily_stats, parse_stats_period


User = get_user_model()

def _aware(day, hour=12):
    tz = timezone.get_current_timezone()
    return timezone.make_aware(datetime.combine(day, time(hour=hour)), tz)


def _user(user_id, username):
    return TelegramUser.objects.create(
        user_id=user_id,
        username=username,
        first_name=username,
        subscription_status=True,
    )


def _log(user, message, day, hour=12, category="vpn"):
    log = Logging.objects.create(
        category=category,
        log_level="INFO",
        message=message,
        user=user,
    )
    Logging.objects.filter(pk=log.pk).update(datetime=_aware(day, hour))
    log.refresh_from_db()
    return log


def _payment(user, day, *, paid=True, status="succeeded", side="Приход средств", description="Приобретение подписки"):
    tx = Transaction.objects.create(
        user=user,
        amount=200,
        currency="RUB",
        side=side,
        description=description,
        paid=paid,
        status=status,
    )
    Transaction.objects.filter(pk=tx.pk).update(timestamp=_aware(day))
    tx.refresh_from_db()
    return tx


def _subscription(user, protocol_group=VpnSubscription.PROTOCOL_SS_VLESS):
    panel = (
        VpnSubscription.PANEL_MARZBAN
        if protocol_group == VpnSubscription.PROTOCOL_SS_VLESS
        else VpnSubscription.PANEL_CELERITY
    )
    return VpnSubscription.objects.create(
        user=user,
        panel=panel,
        protocol_group=protocol_group,
        subscription_url=f"https://example.test/{user.user_id}/{protocol_group}",
    )


@override_settings(SECURE_SSL_REDIRECT=False)
class VpnSubscriptionStatsCalcTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.day1 = self.today - timedelta(days=4)
        self.day2 = self.today - timedelta(days=3)
        self.day3 = self.today - timedelta(days=2)
        self.user_a = _user(1001, "alpha")
        self.user_b = _user(1002, "beta")

    def _series_by_date(self, date_from, date_to):
        report = build_daily_stats(date_from, date_to, today=self.today)
        return {row["date"]: row for row in report["series"]}, report

    def test_new_total_and_repeat_generation(self):
        _log(self.user_a, "[BOT] [Новая VPN-подписка создана] [ss_vless]", self.day1)
        _log(self.user_a, "[WEB] [Новая VPN-подписка создана] [hysteria2]", self.day2, category="web")
        _log(self.user_b, "[BOT] [Новая VPN-подписка создана] [ss_vless]", self.day2)

        by_date, report = self._series_by_date(self.day1, self.day3)

        self.assertEqual(by_date[self.day1]["new"], 1)
        self.assertEqual(by_date[self.day1]["total"], 1)
        self.assertEqual(by_date[self.day2]["new"], 1)
        self.assertEqual(by_date[self.day2]["total"], 2)
        self.assertEqual(by_date[self.day3]["new"], 0)
        self.assertEqual(by_date[self.day3]["total"], 2)
        self.assertEqual(report["new_period"], 2)

    def test_expire_removes_user_from_total_and_later_generation_is_new(self):
        _log(self.user_a, "[BOT] [Новая VPN-подписка создана] [ss_vless]", self.day1)
        _log(self.user_a, "[BOT] [Закончилась подписка у пользователя]", self.day2, category="bot")
        _log(self.user_a, "[WEB] [Новая VPN-подписка создана] [ss_vless]", self.day3, category="web")

        by_date, _report = self._series_by_date(self.day1, self.day3)

        self.assertEqual(by_date[self.day1]["total"], 1)
        self.assertEqual(by_date[self.day2]["total"], 0)
        self.assertEqual(by_date[self.day2]["new"], 0)
        self.assertEqual(by_date[self.day3]["new"], 1)
        self.assertEqual(by_date[self.day3]["total"], 1)

    def test_unsubscribed_counts_self_cancel_logs_once_per_user_day(self):
        _log(self.user_a, "[WEB] [Отмена подписки]", self.day1, category="web")
        _log(self.user_a, "[BOT] [ДЕЙСТВИЕ: account:cancelled_sbs]", self.day1, category="other")
        _log(self.user_b, "[BOT] [ДЕЙСТВИЕ: account:cancelled_sbs]", self.day2, category="other")
        self.user_b.permission_revoked = True
        self.user_b.save(update_fields=["permission_revoked"])

        by_date, report = self._series_by_date(self.day1, self.day3)

        self.assertEqual(by_date[self.day1]["unsubscribed"], 1)
        self.assertEqual(by_date[self.day2]["unsubscribed"], 1)
        self.assertEqual(by_date[self.day3]["unsubscribed"], 0)
        self.assertEqual(report["unsubscribed_period"], 2)

    def test_payment_permission_revoked_is_not_unsubscribe(self):
        self.user_a.permission_revoked = True
        self.user_a.save(update_fields=["permission_revoked"])
        _log(
            self.user_a,
            "[UKASSA] permission_revoked",
            self.day1,
            category="payment",
        )

        by_date, _report = self._series_by_date(self.day1, self.day1)
        self.assertEqual(by_date[self.day1]["unsubscribed"], 0)

    def test_today_total_uses_live_vpn_subscriptions(self):
        _log(self.user_a, "[BOT] [Новая VPN-подписка создана] [ss_vless]", self.today)
        _subscription(self.user_a)
        _subscription(self.user_a, VpnSubscription.PROTOCOL_HYSTERIA2)
        _subscription(self.user_b)

        by_date, report = self._series_by_date(self.today, self.today)

        self.assertEqual(by_date[self.today]["new"], 1)
        self.assertEqual(by_date[self.today]["total"], 2)
        self.assertEqual(report["live_total"], 2)
        self.assertEqual(report["total_end"], 2)

    def test_first_purchase_counts_only_first_successful_payment(self):
        _payment(self.user_a, self.day1)
        _payment(self.user_a, self.day2, description="Рекуррентный платеж")
        _payment(self.user_b, self.day2)
        _payment(self.user_b, self.day3, paid=False, status="pending")
        _payment(
            self.user_a,
            self.day1,
            side="Вывод средств",
            description="Вывод",
        )

        by_date, report = self._series_by_date(self.day1, self.day3)

        self.assertEqual(by_date[self.day1]["first_paid"], 1)
        self.assertEqual(by_date[self.day2]["first_paid"], 1)
        self.assertEqual(by_date[self.day3]["first_paid"], 0)
        self.assertEqual(report["first_paid_period"], 2)

    def test_parse_stats_period_rejects_too_long_range(self):
        date_from, date_to, error = parse_stats_period(
            {"date_from": "2025-01-01", "date_to": "2026-12-30"},
            today=self.today,
        )
        self.assertIsNone(date_from)
        self.assertIsNone(date_to)
        self.assertIn("366", error)



@override_settings(SECURE_SSL_REDIRECT=False)
class VpnSubscriptionStatsAdminTests(TestCase):
    def setUp(self):
        self.admin_user = User.objects.create_user(
            "admin-stats",
            password="secret123!",
            is_staff=True,
            is_superuser=True,
        )
        self.stats_url = reverse("admin:bot_vpnsubscription_stats")
        self.list_url = reverse("admin:bot_vpnsubscription_changelist")

    def test_admin_sees_button_and_dashboard(self):
        self.client.login(username="admin-stats", password="secret123!")
        list_response = self.client.get(self.list_url)
        self.assertEqual(list_response.status_code, 200)
        self.assertContains(list_response, "Подробнее")
        self.assertContains(list_response, self.stats_url)

        stats_response = self.client.get(self.stats_url)
        self.assertEqual(stats_response.status_code, 200)
        self.assertContains(stats_response, "Статистика VPN-подписок")
        self.assertContains(stats_response, "Показать")
        self.assertContains(stats_response, 'type="date"')
        self.assertContains(stats_response, "vpn-stats-chart")
        self.assertContains(stats_response, "Впервые купили подписку")

    def test_support_account_cannot_open_dashboard(self):
        User.objects.create_user(
            "Domvpnsupport",
            password="secret123!",
            is_staff=True,
            is_superuser=True,
        )
        self.client.login(username="Domvpnsupport", password="secret123!")
        stats_response = self.client.get(self.stats_url)
        self.assertEqual(stats_response.status_code, 403)

    def test_dashboard_respects_calendar_period(self):
        self.client.login(username="admin-stats", password="secret123!")
        today = timezone.localdate()
        date_from = today - timedelta(days=2)
        response = self.client.get(
            self.stats_url,
            {"date_from": date_from.isoformat(), "date_to": today.isoformat()},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, date_from.strftime("%d.%m.%Y"))
        self.assertContains(response, today.strftime("%d.%m.%Y"))
