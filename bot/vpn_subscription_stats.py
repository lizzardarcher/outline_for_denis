"""Дневная статистика VPN-подписок для админ-дашборда."""
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.db.models import Min, Q
from django.utils import timezone


from bot.models import Logging, Transaction, VpnSubscription
from bot.referral_analytics import parse_period


SUCCESS_Q = Q(paid=True) | Q(status="succeeded")
WITHDRAWAL_SIDE = "Вывод средств"

GEN_MARKERS = (
    "[BOT] [Новая VPN-подписка создана]",
    "[WEB] [Новая VPN-подписка создана]",
)
CANCEL_WEB_MARKER = "[WEB] [Отмена подписки]"
CANCEL_BOT_MARKER = "account:cancelled_sbs"
EXPIRE_MARKER = "[BOT] [Закончилась подписка у пользователя]"
MAX_PERIOD_DAYS = 366



def _as_local(ts):
    if ts is None:
        return None
    if timezone.is_aware(ts):
        return timezone.localtime(ts)
    return timezone.make_aware(ts, timezone.get_current_timezone())


def _period_datetimes(date_from, date_to):
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(date_from, time.min), tz)
    end = timezone.make_aware(datetime.combine(date_to + timedelta(days=1), time.min), tz)
    return start, end


def _daterange(date_from, date_to):
    day = date_from
    while day <= date_to:
        yield day
        day += timedelta(days=1)


def _event_kind(message):
    text = message or ""
    if any(marker in text for marker in GEN_MARKERS):
        return "gen"
    if EXPIRE_MARKER in text:
        return "exp"
    if CANCEL_WEB_MARKER in text or CANCEL_BOT_MARKER in text:
        return "cancel"
    return None


def _kind_order(kind):
    if kind == "exp":
        return 0
    if kind == "gen":
        return 1
    return 2


def _log_filter():
    query = Q()
    for marker in GEN_MARKERS:
        query |= Q(message__contains=marker)
    query |= Q(message__contains=EXPIRE_MARKER)
    query |= Q(message__contains=CANCEL_WEB_MARKER)
    query |= Q(message__contains=CANCEL_BOT_MARKER)
    return query


def _live_generated_users():
    return VpnSubscription.objects.values("user_id").distinct().count()


def _first_purchase_users_by_day(date_from, date_to):
    """Пользователи, у которых первая успешная оплата подписки пришлась на день периода."""
    first_purchases = (
        Transaction.objects.filter(SUCCESS_Q, user_id__isnull=False)
        .exclude(side=WITHDRAWAL_SIDE)
        .values("user_id")
        .annotate(first_paid=Min("timestamp"))
    )
    by_day = defaultdict(set)
    for row in first_purchases.iterator():
        local_dt = _as_local(row["first_paid"])
        if local_dt is None:
            continue
        day = local_dt.date()
        if date_from <= day <= date_to:
            by_day[day].add(row["user_id"])
    return by_day


def _earliest_dates():
    gen_q = Q()
    for marker in GEN_MARKERS:
        gen_q |= Q(message__contains=marker)
    cancel_q = Q(message__contains=CANCEL_WEB_MARKER) | Q(message__contains=CANCEL_BOT_MARKER)
    gen_min = Logging.objects.filter(gen_q, user_id__isnull=False).aggregate(v=Min("datetime"))["v"]
    exp_min = Logging.objects.filter(
        message__contains=EXPIRE_MARKER,
        user_id__isnull=False,
    ).aggregate(v=Min("datetime"))["v"]
    cancel_min = Logging.objects.filter(cancel_q, user_id__isnull=False).aggregate(v=Min("datetime"))["v"]
    return {
        "gen": _as_local(gen_min).date() if gen_min else None,
        "exp": _as_local(exp_min).date() if exp_min else None,
        "cancel": _as_local(cancel_min).date() if cancel_min else None,
    }


def _history_warnings(date_from, earliest):
    warnings = []
    if earliest["gen"] is None:
        warnings.append(
            "Логов генерации VPN-подписки пока нет: история общего числа и новых пользователей может быть пустой."
        )

    if earliest["cancel"] is None:
        warnings.append(
            "Логов самостоятельной отмены автоплатежа пока нет: ряд отписавшихся может быть пустым."
        )
    elif date_from < earliest["cancel"]:
        warnings.append(
            "Выбранный период начинается раньше первых логов самостоятельной отмены автоплатежа "
            f"({earliest['cancel'].strftime('%d.%m.%Y')}). История отписок за ранние дни может быть неполной."
        )
    return warnings


def build_daily_stats(date_from, date_to, today=None):
    today = today or timezone.localdate()
    _, end = _period_datetimes(date_from, date_to)
    rows = (
        Logging.objects.filter(_log_filter(), user_id__isnull=False, datetime__lt=end)
        .values_list("user_id", "datetime", "message")
        .iterator()
    )

    events_by_user = defaultdict(list)
    cancel_users_by_day = defaultdict(set)
    for user_id, ts, message in rows:
        kind = _event_kind(message)
        if kind is None:
            continue
        local_dt = _as_local(ts)
        if local_dt is None:
            continue
        day = local_dt.date()
        if kind == "cancel":
            if date_from <= day <= date_to:
                cancel_users_by_day[day].add(user_id)
            continue
        events_by_user[user_id].append((local_dt, kind))

    state = {}
    events_by_day = defaultdict(list)
    for user_id, events in events_by_user.items():
        events.sort(key=lambda item: (item[0], _kind_order(item[1])))
        generated = False
        for local_dt, kind in events:
            day = local_dt.date()
            if day < date_from:
                generated = kind == "gen"
                continue
            if day > date_to:
                break
            events_by_day[day].append((local_dt, user_id, kind))
        state[user_id] = generated

    live_total = _live_generated_users()
    first_purchase_by_day = _first_purchase_users_by_day(date_from, date_to)
    series = []
    for day in _daterange(date_from, date_to):
        new_users = set()
        day_events = events_by_day.get(day, [])
        day_events.sort(key=lambda item: (item[0], _kind_order(item[2]), item[1]))
        for _local_dt, user_id, kind in day_events:
            if kind == "gen":
                if not state.get(user_id):
                    new_users.add(user_id)
                state[user_id] = True
            elif kind == "exp":
                state[user_id] = False
        total = sum(1 for generated in state.values() if generated)
        if day == today:
            total = live_total
        series.append(
            {
                "date": day,
                "date_short": day.strftime("%d.%m"),
                "date_label": day.strftime("%d.%m.%Y"),
                "total": total,
                "first_paid": len(first_purchase_by_day.get(day, ())),
                "new": len(new_users),
                "unsubscribed": len(cancel_users_by_day.get(day, ())),
            }
        )

    last = series[-1] if series else {"total": live_total, "new": 0, "unsubscribed": 0}
    earliest = _earliest_dates()
    return {
        "series": series,
        "chart_labels": [row["date_short"] for row in series],
        "chart_total": [row["total"] for row in series],
        "chart_first_paid": [row["first_paid"] for row in series],
        "chart_new": [row["new"] for row in series],
        "chart_unsubscribed": [row["unsubscribed"] for row in series],
        "total_end": last["total"],
        "first_paid_period": sum(row["first_paid"] for row in series),
        "new_period": sum(row["new"] for row in series),
        "unsubscribed_period": sum(row["unsubscribed"] for row in series),
        "live_total": live_total,
        "warnings": _history_warnings(date_from, earliest),
        "today": today,
    }


def parse_stats_period(params, today=None):
    today = today or timezone.localdate()
    date_from, date_to, error = parse_period(params, today=today)
    if error:
        return None, None, error
    if (date_to - date_from).days + 1 > MAX_PERIOD_DAYS:
        return None, None, f"Период не длиннее {MAX_PERIOD_DAYS} дней."
    return date_from, date_to, None
