
import base64
import os

from datetime import datetime
from functools import update_wrapper

from django.conf import settings

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.views.main import ChangeList
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.contrib.auth.models import Group
from django.contrib.admin.sites import NotRegistered

from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q, Sum

from django.http import HttpResponse

from django.shortcuts import get_object_or_404, redirect, render

from django.urls import path, reverse
from django.utils import timezone

from django.utils.html import format_html, format_html_join
from django_celery_beat.models import *
from django_admin_inline_paginator.admin import TabularInlinePaginated

from apps.admindashboardx.models import ManualTaskRun

from apps.admindashboardx.panel_health import (
    STATUS_DOWN,
    STATUS_OK,
    attach_duration_labels,
    collect_and_store,
    format_streak,
    get_cached_snapshot,

    overlay_chebur_states,
)
from bot.models import *
from bot.server_cheatsheet import load_server_cheatsheet, sheet_server_rows
from bot.referral_analytics import build_report, excel_response, parse_period, search_referrers

from openpyxl import Workbook

User = get_user_model()
DEBUG = settings.DEBUG
SUPPORT_ACCOUNT = settings.SUPPORT_ACCOUNT
DEV_ACCOUNT = settings.DEV_ACCOUNT


def _is_support_user(request):
    return request.user.username == SUPPORT_ACCOUNT

admin.site.site_header = "Админ Панель"
admin.site.site_title = "DomVPN"
admin.site.index_title = "Админ Панель"
admin.site.unregister(Group)
try:
    admin.site.unregister(User)
except NotRegistered:
    pass
admin.site.unregister(CrontabSchedule)
admin.site.unregister(SolarSchedule)
admin.site.unregister(ClockedSchedule)
admin.site.unregister(IntervalSchedule)
admin.site.unregister(PeriodicTask)

class BaseAdmin(admin.ModelAdmin):

    def has_permission(self, request, obj=None, permissions_to_check=None):
        """
        Проверяет права доступа пользователя, учитывая SUPPORT_ACCOUNT и DEBUG.
        permissions_to_check: список кортежей, где каждый кортеж - (поле_модели, действие_admin)
        Например: [('add', self.has_add_permission), ('change', self.has_change_permission)]
        """
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        return True

    def has_add_permission(self, request, obj=None):
        return self.has_permission(request)

    def has_delete_permission(self, request, obj=None):
        return self.has_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_permission(request)


    def has_view_permission(self, request, obj=None):
        return self.has_permission(request)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.username == SUPPORT_ACCOUNT:
            return qs.none()
        return qs

    def get_actions(self, request):
        actions = super().get_actions(request)
        if 'delete_selected' in actions:
            del actions['delete_selected']
        return actions

class PredefinedLogKeywordFilter(admin.SimpleListFilter):
    title = "Ключевые слова"
    parameter_name = "keyword"

    KEYWORDS = (
        ("[CELERY]", "[CELERY]"),
        ("[CELERY] [SITE]", "[CELERY] [SITE]"),
        ("[CELERY] [BOT]", "[CELERY] [BOT]"),
        ("[BOT]", "[BOT]"),
        ("[RoboKassa рекуррент]", "[RoboKassa рекуррент]"),
        ("[RoboKassa]", "[RoboKassa]"),
        ("[WEB]", "[WEB]"),
        ("Новый ключ создан", "Новый ключ создан"),
        ("ДЕЙСТВИЕ", "[ДЕЙСТВИЕ]"),
        ("[Закончилась подписка у пользователя]", "[Закончилась подписка у пользователя]"),
        ("Initializing", "Initializing"),
        ("Юкасса Сайт", "Юкасса Сайт"),
        ("Робокасса Бот", "Робокасса Бот"),
        ("Робокасса Сайт", "Робокасса Сайт"),
        ("Юкасса Бот", "Юкасса Бот"),
    )

    def lookups(self, request, model_admin):
        return self.KEYWORDS

    def queryset(self, request, queryset):
        value = self.value()
        if not value:
            return queryset

        return queryset.filter(
            Q(message__icontains=value)
        )

class PredefinedTransactionKeywordFilter(admin.SimpleListFilter):
    title = "Ключевые слова"
    parameter_name = "keyword"

    KEYWORDS = (
        ("YooKassaSite", "Юкасса Сайт"),
        ("RoboKassaBot", "Робокасса Бот"),
        ("RoboKassaSite", "Робокасса Сайт"),
        ("YooKassaBot", "Юкасса Бот"),
    )



    def lookups(self, request, model_admin):
        return self.KEYWORDS

    def queryset(self, request, queryset):
        value = self.value()
        if not value:
            return queryset

        return queryset.filter(
            Q(payment_system__icontains=value)
        )

class WithdrawalRequestInline(admin.TabularInline):
    model = WithdrawalRequest
    show_change_link = True

    def has_add_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True

    def has_delete_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True

    def has_change_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True


class TransactionInline(TabularInlinePaginated, admin.TabularInline):
    model = Transaction
    fields = ('timestamp', 'amount','status', 'description', 'user', 'payment_id', 'payment_system')
    readonly_fields = ('timestamp', 'amount', 'description', 'user', 'payment_id',)
    ordering = ['-timestamp']
    per_page = 50

    def has_add_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True

    def has_delete_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True

    def has_change_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True


class VpnKeyInline(admin.TabularInline):
    model = VpnKey
    list_display_links = ('key_id', 'access_url')
    show_change_link = True
    fields = ('created_at', 'server', 'method', 'access_url', )
    readonly_fields = ('created_at', 'server', 'method', 'access_url',)

    def has_add_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True

    def has_delete_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True

    def has_change_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True


class ServerInline(admin.TabularInline):
    model = Server
    extra = 1
    fields = (

        'hosting', 'ip_address', 'user', 'password',
        'is_active',
        # 'panels_active',
    )
    # readonly_fields = ('panels_active',)

    @admin.display(description='Активна в панелях', boolean=True)
    def panels_active(self, obj):
        if not obj or not obj.pk:
            return False
        return bool(obj.is_activated_vless and obj.is_c3celeryty_activated)

    def has_add_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True

    def has_delete_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True

    def has_change_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True


class LogInline(admin.TabularInline):
    model = Logging
    fields = ('datetime','log_level', 'message')
    readonly_fields = ('datetime','log_level', 'message')
    ordering = ['-datetime']

    # def has_add_permission(self, request, obj=None):
    #     return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class ReferralTransactionInline(admin.TabularInline):
    model = ReferralTransaction
    fields = ('timestamp','referral', 'amount')
    readonly_fields = ('timestamp','referral', 'amount')
    ordering = ['-timestamp']

    def has_add_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ReferralTransaction)
class ReferralTransactionAdmin(BaseAdmin):
    list_display = ('referral', 'amount', 'timestamp')
    list_display_links = ('referral', 'amount')

    def has_change_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TelegramUser)
class TelegramUserAdmin(admin.ModelAdmin):
    list_display = (
        'join_date', 'first_name', 'last_name', 'username', 'subscription_status',
        'subscription_expiration', 'balance', 'referral_link', 'get_payment_method_id', 'permission_revoked', 'income')
    list_display_links = ('first_name', 'last_name', 'username')
    list_filter = ['join_date', 'subscription_status', 'permission_revoked', 'subscription_expiration']
    search_fields = ('first_name', 'last_name', 'username', 'user_id')
    fieldsets = ([
        ('Основная информация', {'fields': ['join_date','first_name','last_name','username','user_id','photo_url', ],}),
        ('Подписка', {'fields': ['is_banned','subscription_expiration','subscription_status','payment_method_id','robokassa_recurring_parent_inv_id','cloudpayments_token','cloudpayments_account_id','cloudpayments_channel',
                                 'last_special_month_offer_at',
                                 'permission_revoked',],}),
        ('Реферальная программа', {'fields':['income', 'special_offer']})
    ])
    readonly_fields = ('join_date', 'first_name', 'last_name', 'username', 'user_id')
    exclude = ('data_limit', 'top_up_balance_listener', 'withdrawal_listener')
    ordering = ('-subscription_status', '-join_date',)
    empty_value_display = '---'
    inlines = [
        TransactionInline,
        VpnKeyInline,
        # WithdrawalRequestInline,
        LogInline
    ]


    def referral_link(self, obj):
        referral_url = f"https://t.me/xDomvpn_Bot?start={obj.user_id}"
        return format_html('{}', referral_url, referral_url)

    def get_payment_method_id(self, obj):
        payment_method_id = obj.payment_method_id
        if payment_method_id:
            return '✅'
        else:
            return '---'

    referral_link.short_description = 'Referral Link'
    get_payment_method_id.short_description = 'Payment Method ID'

    def has_add_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True

    def has_delete_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return True
        else:
            return True

    def get_actions(self, request):
        actions = super().get_actions(request)
        if 'delete_selected' in actions:
            del actions['delete_selected']
        return actions

    actions = [
        # 'export_to_excel',
        'export_usernames_with_at'
    ]

    def export_to_excel(self, request, queryset):
        """Экспортирует все поля выбранных пользователей в Excel"""
        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = 'attachment; filename=telegram_users.xlsx'

        wb = Workbook()
        ws = wb.active
        ws.title = "Telegram Users"

        # Заголовки столбцов
        headers = [
            'ID', 'user_id', 'username', 'first_name', 'last_name',
            'photo_url', 'is_banned', 'balance', 'income',
            'subscription_status', 'subscription_expiration', 'data_limit',
            'top_up_balance_listener', 'withdrawal_listener', 'payment_method_id',
            'robokassa_recurring_parent_inv_id', 'permission_revoked',
            'next_payment_date', 'special_offer', 'join_date'
        ]
        ws.append(headers)

        # Данные
        for user in queryset:
            row = [
                user.id,
                user.user_id,
                user.username or '',
                user.first_name or '',
                user.last_name or '',
                user.photo_url or '',
                user.is_banned,
                str(user.balance),
                str(user.income),
                user.subscription_status,
                user.subscription_expiration,
                user.data_limit,
                user.top_up_balance_listener,
                user.withdrawal_listener,
                user.payment_method_id or '',
                user.robokassa_recurring_parent_inv_id or '',
                user.permission_revoked,
                user.next_payment_date,
                str(user.special_offer) if user.special_offer else '',
                user.join_date
            ]
            ws.append(row)

        wb.save(response)
        return response

    export_to_excel.short_description = "📥 Выгрузить выбранных пользователей в Excel"

    def export_usernames_with_at(self, request, queryset):
        """Экспортирует только username, содержащие символ @"""
        # Фильтруем queryset - оставляем только username с "@"
        filtered_queryset = TelegramUser.objects.filter(username__contains='@')

        if not filtered_queryset.exists():
            self.message_user(request, "Пользователи с email не найдены", level='warning')
            return None

        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = 'attachment; filename=usernames_with_at.xlsx'

        wb = Workbook()
        ws = wb.active
        ws.title = "Usernames with @"

        # Заголовок
        ws.append(['username'])

        # Данные
        for user in filtered_queryset:
            ws.append([user.username])

        wb.save(response)
        return response

    export_usernames_with_at.short_description = "📥 Выгрузить email в Excel"

@admin.register(ReferralSpecialOffer)
class ReferralSpecialOfferAdmin(BaseAdmin):
    list_display = ('level_1_percentage','level_2_percentage','level_3_percentage','level_4_percentage','level_5_percentage',)


@admin.register(TelegramBot)
class TelegramBotAdmin(admin.ModelAdmin):
    list_display = ('title', 'token', 'username', 'created_at')

    def has_view_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        else:
            return True

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.username == SUPPORT_ACCOUNT:
            return qs.none()  # Возвращаем пустой QuerySet
        return qs

    def has_add_permission(self, request):
        if TelegramBot.objects.all():
            return False
        else:
            return True

    def has_delete_permission(self, request, obj=None):
        if request.user.username == SUPPORT_ACCOUNT:
            return False
        if not DEBUG:
            return False
        else:
            return True

    def get_actions(self, request):
        actions = super().get_actions(request)
        if 'delete_selected' in actions:
            del actions['delete_selected']
        return actions

    def save_model(self, request, obj, form, change):
        """
        Given a model instance save it to the database.
        """
        obj.save()
        os.system('systemctl restart telegram_bot.service')


@admin.register(TelegramReferral)
class TelegramReferralAdmin(BaseAdmin):
    list_display = ('referrer', 'referred', 'level')
    search_fields = ('referrer__username', 'referred__username', 'referrer__first_name', 'referred__first_name',
                     'referrer__last_name', 'referred__last_name', 'referrer__user_id', 'referred__user_id')
    list_select_related = ('referrer', 'referred')
    change_list_template = 'admin/bot/telegramreferral/change_list.html'

    raw_id_fields = ('referrer', 'referred')
    inlines = [ReferralTransactionInline]
    list_filter = ['level']

    def get_urls(self):
        urls = super().get_urls()
        info = self.opts.app_label, self.opts.model_name

        def wrap(view):
            def wrapper(*args, **kwargs):
                return self.admin_site.admin_view(view)(*args, **kwargs)

            wrapper.model_admin = self
            return update_wrapper(wrapper, view)

        extra = [
            path(
                'analytics/',
                wrap(self.referral_analytics_view),
                name='%s_%s_analytics' % info,
            ),
            path(
                'analytics/export/',
                wrap(self.referral_analytics_export_view),
                name='%s_%s_analytics_export' % info,
            ),
        ]
        return extra + urls

    def _deny_support(self, request):
        if _is_support_user(request):
            raise PermissionDenied

    def referral_analytics_view(self, request):
        self._deny_support(request)
        query = (request.GET.get('q') or '').strip()
        referrer = None
        referrer_id = (request.GET.get('referrer') or '').strip()
        if referrer_id.isdigit():
            referrer = TelegramUser.objects.filter(pk=int(referrer_id)).first()

        date_from, date_to, period_error = parse_period(request.GET)
        report = None
        if referrer and not period_error:
            report = build_report(referrer, date_from, date_to)

        context = {
            **self.admin_site.each_context(request),
            'title': 'Расширенный анализ реферала',
            'opts': self.model._meta,
            'query': query,
            'matches': search_referrers(query) if query else [],
            'referrer': referrer,
            'date_from': date_from,
            'date_to': date_to,
            'period_error': period_error,
            'report': report,
        }
        return render(request, 'admin/bot/telegramreferral/analytics.html', context)

    def referral_analytics_export_view(self, request):
        self._deny_support(request)
        referrer_id = (request.GET.get('referrer') or '').strip()
        referrer = None
        if referrer_id.isdigit():
            referrer = TelegramUser.objects.filter(pk=int(referrer_id)).first()
        date_from, date_to, period_error = parse_period(request.GET)
        if not referrer or period_error:
            self.message_user(
                request,
                period_error or 'Сначала выберите реферера и период.',
                level=messages.ERROR,
            )
            return redirect('admin:bot_telegramreferral_analytics')
        return excel_response(build_report(referrer, date_from, date_to))

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if request.user.username == SUPPORT_ACCOUNT:
            return qs.none()  # Возвращаем пустой QuerySet
        return qs.select_related('referrer', 'referred')

    def has_change_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False

    # def has_delete_permission(self, request, obj=None):
    #     return True


@admin.register(Transaction)
class TransactionAdmin(BaseAdmin):
    list_display = (
        'timestamp', 'amount', 'currency', 'status', 'description', 'paid', 'payment_id',
        'robokassa_invoice_id', 'robokassa_is_recurring_parent', 'user', 'side', 'payment_system',
    )
    readonly_fields = (
        'income_info', 'timestamp', 'amount', 'currency', 'status', 'description', 'paid', 'payment_id',
        'robokassa_invoice_id', 'robokassa_recurring_previous_inv_id', 'robokassa_is_recurring_parent',
        'user', 'side', 'payment_system',
    )
    list_display_links = ('user', 'payment_id',)
    ordering = ['-timestamp']
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'user__user_id', 'description', 'payment_id', 'payment_system')
    list_filter = [PredefinedTransactionKeywordFilter, 'timestamp', 'description', 'paid', 'status']

    def has_change_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(WithdrawalRequest)
class WithdrawalRequestAdmin(BaseAdmin):
    list_display = ('user', 'amount', 'status', 'currency', 'timestamp', 'display_referral_income_total')
    list_filter = ('status', 'currency', 'timestamp')
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'user__user_id')

    readonly_fields = ('user', 'display_referral_transactions', 'display_referral_income_total')

    fieldsets = (
        (None, {
            'fields': ('user', 'amount', 'status', 'currency', 'timestamp')
        }),
        ('Реферальные начисления пользователя', {
            'fields': ('display_referral_income_total', 'display_referral_transactions',)
        }),
    )

    def display_referral_transactions(self, obj):
        if not obj.user:
            return "Пользователь не найден."

        referral_transactions = ReferralTransaction.objects.filter(
            Q(referral__referrer=obj.user)
        ).order_by('-timestamp')

        if not referral_transactions.exists():
            return format_html(
                "<p>У этого пользователя нет зарегистрированных реферальных начислений. Начисления регистрируются с 27.11.25</p>")

        html = "<ul style='padding-left: 20px;'>"

        for rt in referral_transactions:
            html += format_html(
                f'<li>{rt.timestamp.strftime("%d-%m-%y")} [ {str(rt.amount)}₽ ] от {rt.referral.referred.get_full_name()} </li>',
            )
        html += "</ul>"
        html += "<p>Начисления регистрируются с 27.11.25</p>"
        return format_html(html)

    def display_referral_income_total(self, obj):
        if not obj.user:
            return "Пользователь не найден."

        total_refs = ReferralTransaction.objects.filter(
            Q(referral__referred=obj.user)
        ).aggregate(total=Sum('amount'))['total']

        if total_refs:
            total_income = total_refs or 0.00
        else:
            total_income = obj.user.income
        currency_symbol = "₽"

        return format_html(
            "<strong>Общий реферальный доход: {} {}</strong>",
            total_income,
            currency_symbol
        )

    display_referral_income_total.short_description = 'Общий реферальный доход'
    display_referral_transactions.short_description = 'Список начислений'

    def has_change_permission(self, request, obj=None):
        return True

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return True


@admin.register(ReferralSettings)
class ReferralSettingAdmin(BaseAdmin):

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(IncomeInfo)
class IncomeInfoAdmin(BaseAdmin):
    exclude = ('user_balance_total',)
    inlines = [TransactionInline]

    def has_add_permission(self, request):
        return False


@admin.register(VpnKey)
class VpnKey(BaseAdmin):
    list_display = ('user', 'server', 'access_url', 'created_at')
    list_display_links = ('user', 'server', 'access_url', 'created_at')
    fields = ('user', 'server', 'access_url', 'created_at')
    readonly_fields = ('user', 'server', 'access_url', 'created_at')
    search_fields = ('access_url',)
    list_filter = ('server',)
    ordering = ['server']

    def has_add_permission(self, request):
        return False

    # def has_delete_permission(self, request, obj=None):
    #     return False


@admin.action(description='is_activated_vless = True')
def set_is_activated_vless_true(modeladmin, request, queryset):
    updated = queryset.update(is_activated_vless=True)
    modeladmin.message_user(request, f'is_activated_vless включён у {updated} сервер(ов).')


@admin.action(description='is_activated_vless = False')
def set_is_activated_vless_false(modeladmin, request, queryset):
    updated = queryset.update(is_activated_vless=False)
    modeladmin.message_user(request, f'is_activated_vless снят у {updated} сервер(ов).')



def _server_install_done(server) -> bool:
    role = (server.node_role or "").strip()
    if role == Server.NODE_ROLE_HYSTERIA2:
        return bool(server.is_c3celeryty_activated)
    if role in (Server.NODE_ROLE_OUTLINE, Server.NODE_ROLE_VLESS):
        return bool(server.is_activated_vless)
    return bool(server.is_activated_vless and server.is_c3celeryty_activated)


def _server_install_done_q():
    return (
        Q(node_role=Server.NODE_ROLE_HYSTERIA2, is_c3celeryty_activated=True)
        | Q(
            node_role__in=(Server.NODE_ROLE_OUTLINE, Server.NODE_ROLE_VLESS),
            is_activated_vless=True,
        )
        | Q(node_role="", is_activated_vless=True, is_c3celeryty_activated=True)
    )


def _server_install_pending_q():
    return (
        Q(node_role=Server.NODE_ROLE_HYSTERIA2, is_c3celeryty_activated=False)
        | Q(
            node_role__in=(Server.NODE_ROLE_OUTLINE, Server.NODE_ROLE_VLESS),
            is_activated_vless=False,
        )
        | (
            Q(node_role="")
            & (Q(is_activated_vless=False) | Q(is_c3celeryty_activated=False))
        )
    )


class ServerInstallFilter(admin.SimpleListFilter):
    title = "Установка"
    parameter_name = "install"

    def lookups(self, request, model_admin):
        return (
            ("pending", "Не установлена"),
            ("done", "Установлена"),
        )

    def queryset(self, request, queryset):
        if self.value() == "pending":
            return queryset.filter(_server_install_pending_q())
        if self.value() == "done":
            return queryset.filter(_server_install_done_q())
        return queryset


class ServerChangeList(ChangeList):
    """Все отфильтрованные строки на одной странице: поиск идёт по ним в браузере."""

    def get_results(self, request):
        self.list_per_page = max(self.queryset.count(), 1)
        super().get_results(request)


def _copy_button(label, value):
    if not value:
        return format_html("")
    payload = base64.b64encode(str(value).encode("utf-8")).decode("ascii")
    return format_html(
        '<button type="button" class="srv-copy" data-copy-b64="{}">{}</button>',
        payload,
        label,
    )


@admin.action(description="Инициализировать выбранные серверы")
def initialize_selected_servers(modeladmin, request, queryset):
    from apps.admindashboardx.tasks import initialize_server_task

    queued = []
    skipped = []
    failed = []
    for server in queryset:
        label = server.ip_address or server.hosting or f"pk={server.pk}"
        if _server_install_done(server):
            skipped.append(label)
            continue
        try:
            initialize_server_task.delay(server.pk)
        except Exception as exc:
            failed.append(f"{label}: {exc}")
            continue
        queued.append(label)


    if queued:
        modeladmin.message_user(
            request,
            "Установка запущена для "
            + ", ".join(queued)
            + ". Ход работы пишется в логи VPN по шагам. В конце будет строка «Готово». "
            + "Если шаг не прошёл, в той же записи сказано, что случилось и что сделать.",
            level=messages.SUCCESS,
        )
    if skipped:
        modeladmin.message_user(
            request,
            "Уже установлены, повторно не запускались: " + ", ".join(skipped) + ". "
            + "Если Hysteria встал без обфускации, снимите галку Celerity у этого сервера и запустите действие снова.",
            level=messages.WARNING,
        )
    if failed:
        modeladmin.message_user(
            request,
            "Не удалось поставить в очередь: " + "; ".join(failed) + ".",
            level=messages.ERROR,
        )
    if not queued and not skipped and not failed:
        modeladmin.message_user(request, "Серверы не выбраны.", level=messages.WARNING)


class ServerAdminForm(forms.ModelForm):
    _ASSIGNABLE_ROLES = (
        (Server.NODE_ROLE_OUTLINE, "SS"),
        (Server.NODE_ROLE_VLESS, "VLESS"),
        (Server.NODE_ROLE_HYSTERIA2, "Hysteria2"),
    )

    class Meta:
        model = Server
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        vless_flag = self.fields.get("is_activated_vless")
        if vless_flag is not None:
            vless_flag.help_text = (
                "Снимите, если SS или VLESS встали криво: после сохранения "
                "инициализацию можно запустить снова. Включите, если нода уже работает, "
                "а галка не проставилась."
            )
        hysteria_flag = self.fields.get("is_c3celeryty_activated")
        if hysteria_flag is not None:
            hysteria_flag.help_text = (
                "Снимите, если Hysteria2 встала криво: после сохранения "
                "инициализацию можно запустить снова. Включите, если нода уже работает, "
                "а галка не проставилась."
            )
        role = self.fields.get("node_role")
        if role is None:
            return
        installed = bool(
            self.instance.pk
            and (self.instance.is_activated_vless or self.instance.is_c3celeryty_activated)
        )
        if not self.instance.pk:
            role.choices = [("", "Выберите протокол")] + list(self._ASSIGNABLE_ROLES)
            role.required = True
            role.help_text = (
                "На этот сервер ставится только выбранный протокол. "
                "Уже работающие серверы без выбора остаются со всеми протоколами."
            )
        elif installed:
            role.required = False
            role.help_text = "После установки протокол не меняется."
        elif self.instance.node_role:
            role.choices = list(self._ASSIGNABLE_ROLES)
            role.required = True
            role.help_text = "Можно сменить, пока установка не прошла."
        else:
            role.required = False
            role.help_text = (
                "Пустое значение — сервер со всеми протоколами, как раньше. "
                "Протокол можно задать, пока установка не прошла."
            )


@admin.register(Server)
class ServerAdmin(BaseAdmin):
    form = ServerAdminForm
    change_list_template = "admin/bot/server/change_list.html"

    actions = [
        initialize_selected_servers,
        set_is_activated_vless_true,
        set_is_activated_vless_false,
    ]


    def get_key_generated(self, obj):
        if 0 < obj.keys_generated <= 100:
            return format_html('<b style="color:green;">%s</b>' % obj.keys_generated)
        elif 100 < obj.keys_generated <= 150:
            return format_html('<b style="color:yellow;">%s</b>' % obj.keys_generated)
        elif obj.keys_generated > 150:
            return format_html('<b style="color:red;">%s</b>' % obj.keys_generated)

    get_key_generated.allow_tags = True
    get_key_generated.short_description = 'Всего ключей'

    @admin.display(description='Активна в панелях', boolean=True)
    def panels_active(self, obj):
        return bool(obj.is_activated_vless and obj.is_c3celeryty_activated)

    @admin.display(description='Доступность', boolean=True)
    def panel_available(self, obj):
        states = obj.health_states.all()
        state = next((item for item in states if item.channel == "panel"), None)
        if state is None:
            return None
        if state.status == STATUS_OK:
            return True
        if state.status == STATUS_DOWN:
            return False
        return None

    _PROTOCOL_LINKS = (
        (Server.NODE_ROLE_OUTLINE, "SS", "https://mvless.ru/dashboard/#/", "#3d8bfd"),
        (Server.NODE_ROLE_VLESS, "VLESS", "https://mvless.ru/dashboard/#/", "#2ecc71"),
        (Server.NODE_ROLE_HYSTERIA2, "Hysteria", "https://dom-tunnel.ru/panel", "#f0a202"),
    )

    @admin.display(description="Протоколы")
    def node_role_label(self, obj):
        role = (obj.node_role or "").strip()
        chosen = [item for item in self._PROTOCOL_LINKS if item[0] == role]
        links = chosen or self._PROTOCOL_LINKS
        return format_html_join(
            " ",
            '<a href="{}" target="_blank" rel="noopener" '
            'style="color:{};font-size:1.15rem;font-weight:700;text-decoration:none;">{}</a>',
            ((url, color, label) for _role, label, url, color in links),
        )

    @admin.display(description="IP Address", ordering="ip_address")
    def ip_cell(self, obj):
        ip = obj.ip_address or ""
        if not ip:
            return "—"
        return format_html("<code>{}</code> ", ip) + _copy_button("копировать", ip)

    @admin.display(description="Доступ")
    def access_cell(self, obj):
        user = obj.user or ""
        password = obj.password or ""
        ip = obj.ip_address or ""
        country = ""
        if obj.country_id:
            country = str(obj.country)
        card = "\n".join(
            (
                f"IP: {ip}",
                f"Логин: {user}",
                f"Пароль: {password}",
                f"Хостинг: {obj.hosting or ''}",
                f"Страна: {country}",
                f"Протокол: {obj.get_node_role_display()}",
            )
        )
        ssh = f"ssh {user}@{ip}" if user and ip else ""
        sheet_url = "{}?view=sheet&sheet_server={}".format(
            reverse("admin:bot_server_changelist"),
            obj.pk,
        )
        html = format_html('<div class="srv-access">')
        html += format_html("<div><code>{}</code> ", user or "—")
        html += _copy_button("логин", user)
        html += format_html("</div><div><code>{}</code> ", password or "—")
        html += _copy_button("пароль", password)
        html += format_html("</div><div>")
        html += _copy_button("SSH", ssh)
        html += _copy_button("карточка", card)
        html += format_html(
            ' <a class="srv-skip-search" href="{}">шпаргалка</a></div></div>',
            sheet_url,
        )
        return html

    list_display = (
        "hosting",
        "country",
        "ip_cell",
        "access_cell",
        "is_active",
        "panel_available",
        "node_role_label",
        "get_key_generated",
        "created_at",
    )
    list_display_links = ("hosting",)
    list_filter = (
        ServerInstallFilter,
        ("country", admin.RelatedOnlyFieldListFilter),
        "node_role",
        "is_active",
        "is_activated_vless",
        "is_c3celeryty_activated",
    )
    list_select_related = ("country",)
    fields = (
        'hosting', 'ip_address', 'user', 'password', 'max_keys', 'is_active', 'country',
        'node_role',
        'hysteria_tls_sni', 'hysteria_pin_sha256',
    )
    readonly_fields = (
        'max_keys',
    )

    def get_fields(self, request, obj=None):
        fields = list(super().get_fields(request, obj))
        if obj is None:
            return fields
        for name in ("is_activated_vless", "is_c3celeryty_activated"):
            if name not in fields:
                fields.append(name)
        return fields

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .select_related("country")
            .prefetch_related("health_states")
        )

    def get_changelist(self, request, **kwargs):
        return ServerChangeList

    def _server_shortcuts(self, request, sheet):
        base = reverse("admin:bot_server_changelist")
        items = (
            ("Все", ""),
            ("Активные", "is_active__exact=1"),
            ("Без установки", "install=pending"),
            ("SS", "node_role__exact=outline"),
            ("VLESS", "node_role__exact=vless"),
            ("Hysteria", "node_role__exact=hysteria2"),
        )
        current = request.GET.urlencode()
        shortcuts = []
        for label, query in items:
            shortcuts.append(
                {
                    "label": label,
                    "url": base if not query else f"{base}?{query}",
                    "active": (not sheet) and current == query,
                }
            )
        return shortcuts

    def changelist_view(self, request, extra_context=None):
        params = request.GET.copy()
        sheet = params.get("view") == "sheet"
        sheet_server = params.get("sheet_server") or ""
        if "view" in params or "sheet_server" in params:
            params.pop("view", None)
            params.pop("sheet_server", None)
            request.GET = params
        extra = dict(extra_context or {})
        extra["cheatsheet_active"] = sheet
        extra["server_list_url"] = reverse("admin:bot_server_changelist")
        extra["server_sheet_url"] = reverse("admin:bot_server_changelist") + "?view=sheet"
        extra["server_shortcuts"] = self._server_shortcuts(request, sheet)
        if sheet:
            extra["server_cheatsheet"] = load_server_cheatsheet()
            extra["sheet_server_id"] = sheet_server if str(sheet_server).isdigit() else ""
            extra["sheet_servers"] = sheet_server_rows()
        return super().changelist_view(request, extra_context=extra)

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj and (obj.is_activated_vless or obj.is_c3celeryty_activated):
            readonly.append("node_role")
        return readonly
    ordering = ('country', 'ip_address')

    def get_urls(self):
        urls = super().get_urls()
        info = self.opts.app_label, self.opts.model_name

        def wrap(view):
            def wrapper(*args, **kwargs):
                return self.admin_site.admin_view(view)(*args, **kwargs)

            wrapper.model_admin = self
            return update_wrapper(wrapper, view)

        extra = [
            path(
                "panel-health/",
                wrap(self.panel_health_view),
                name="%s_%s_panel_health" % info,
            ),
            path(
                "panel-health/<int:server_id>/log/",
                wrap(self.panel_health_log_view),
                name="%s_%s_panel_health_log" % info,
            ),
        ]
        return extra + urls

    def panel_health_view(self, request):
        if request.method == "POST":
            try:
                collect_and_store()
                self.message_user(request, "Проверка панелей завершена.", level=messages.SUCCESS)
            except Exception:
                self.message_user(request, "Не удалось выполнить проверку.", level=messages.ERROR)
            return redirect("admin:bot_server_panel_health")


        snapshot = get_cached_snapshot()
        checked_at = None
        raw_checked_at = (snapshot or {}).get("checked_at") or ""
        if raw_checked_at:
            try:
                checked_at = datetime.fromisoformat(raw_checked_at)
            except ValueError:
                checked_at = None

        rows = list((snapshot or {}).get("rows") or [])
        if snapshot is not None:
            snapshot["chebur_ok"] = not overlay_chebur_states(rows)
        attach_duration_labels(rows)
        paginator = Paginator(rows, 50)
        rows_page = paginator.get_page(request.GET.get("page", 1))

        context = {
            **self.admin_site.each_context(request),
            "title": "Доступность серверов",
            "opts": self.model._meta,
            "snapshot": snapshot,
            "checked_at": checked_at,
            "summary": (snapshot or {}).get("summary") or {},
            "rows_page": rows_page,
        }
        return render(request, "admin/bot/server/panel_health.html", context)

    def panel_health_log_view(self, request, server_id):
        server = get_object_or_404(Server, pk=server_id)
        samples = server.health_samples.all()
        paginator = Paginator(samples, 50)
        samples_page = paginator.get_page(request.GET.get("page", 1))
        now = timezone.now()
        states = {item.channel: item for item in server.health_states.all()}
        for item in states.values():
            item.duration_label = format_streak(item.streak_started_at, now)
        context = {
            **self.admin_site.each_context(request),
            "title": f"Лог доступности · {server.hosting or server.ip_address or server.pk}",
            "opts": self.model._meta,
            "server": server,
            "panel_state": states.get("panel"),
            "ping_state": states.get("ping"),


            "chebur_state": states.get("chebur"),
            "samples_page": samples_page,
        }
        return render(request, "admin/bot/server/panel_health_log.html", context)


@admin.register(ServerRemoved)
class ServerRemovedAdmin(BaseAdmin):
    list_display = (
        "original_id", "hosting", "ip_address", "country_name", "node_role",
        "is_active", "removed_at",
    )
    list_display_links = ("original_id", "hosting")
    fields = (
        "original_id", "removed_at", "hosting", "ip_address", "user", "password",
        "max_keys", "keys_generated", "is_active", "created_at",
        "country_name", "country_name_for_app", "node_role",
        "is_activated_vless", "is_pasarguard_activated", "is_c3celeryty_activated",
        "hysteria_tls_sni", "hysteria_pin_sha256", "hysteria_cert_synced_at",
    )
    readonly_fields = fields
    ordering = ("-removed_at", "-id")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Country)
class CountryAdmin(BaseAdmin):
    list_display = ('name_for_app', 'is_active', 'name')
    list_display_links = ('name_for_app', 'name')
    inlines = [ServerInline]


@admin.action(description="Пометить как TRACE")
def make_trace(modeladmin, request, queryset):
    queryset.update(log_level="TRACE")


@admin.action(description="Пометить как DEBUG")
def make_debug(modeladmin, request, queryset):
    queryset.update(log_level="DEBUG")


@admin.action(description="Пометить как INFO")
def make_info(modeladmin, request, queryset):
    queryset.update(log_level="INFO")


@admin.action(description="Пометить как FATAL")
def make_fatal(modeladmin, request, queryset):
    queryset.update(log_level="FATAL")


@admin.action(description="Пометить как WARNING")
def make_warning(modeladmin, request, queryset):
    queryset.update(log_level="WARNING")


@admin.action(description="Пометить как SUCCESS")
def make_success(modeladmin, request, queryset):
    queryset.update(log_level="SUCCESS")





@admin.register(Logging)
class LoggingAdmin(BaseAdmin):

    def delete_3_day_logs(self, request, obj=None):
        """Удалить все логи старше 3 дней"""
        Logging.objects.filter(datetime__lt=datetime.now() - timedelta(days=3)).delete()
        self.message_user(request, "Все логи старше 3 дней были удалены")

    delete_3_day_logs.short_description = "Удалить все логи старше 3 дней"

    def delete_all_logs(self, request, obj=None):
        """Удалить все логи"""
        Logging.objects.all().delete()
        self.message_user(request, "Все логи были удалены")

    delete_all_logs.short_description = "Удалить все логи"

    def get_log_level(self, obj):
        if obj.log_level == 'INFO':
            return format_html('<div style="color:aqua;">%s</div>' % obj.log_level)
        elif obj.log_level == 'FATAL':
            return format_html('<div style="color:red;">%s</div>' % obj.log_level)
        elif obj.log_level == 'WARNING':
            return format_html('<div style="color:orange;">%s</div>' % obj.log_level)
        elif obj.log_level == 'TRACE':
            return format_html('<div style="color:white;">%s</div>' % obj.log_level)
        elif obj.log_level == 'DEBUG':
            return format_html('<div style="color:white;">%s</div>' % obj.log_level)
        elif obj.log_level == 'SUCCESS':
            return format_html('<div style="color:green; font-weight: bold;">%s</div>' % obj.log_level)
        return obj.log_level

    get_log_level.allow_tags = True
    get_log_level.short_description = 'log_level'

    list_display = ('datetime', 'category', 'user', 'message', 'get_log_level',)
    list_display_links = ('user', 'message',)
    search_fields = ('message', 'user__username',)
    ordering = ['-datetime']
    actions = [make_warning, make_debug, make_fatal, make_trace, make_success, make_info, delete_3_day_logs,
               delete_all_logs]
    list_filter = [PredefinedLogKeywordFilter, 'category', 'log_level', 'datetime']

    def has_change_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return True


@admin.register(User)
class UserAdmin(DjangoUserAdmin, BaseAdmin):
    search_fields = ('username', 'first_name', 'last_name', 'id')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        if _is_support_user(request):
            return request.user.is_active and request.user.is_staff
        return super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        if _is_support_user(request):
            return request.user.is_active and request.user.is_staff
        return super().has_change_permission(request, obj)

    def get_queryset(self, request):
        if _is_support_user(request):
            return super(BaseAdmin, self).get_queryset(request)
        return super().get_queryset(request)


@admin.register(Prices)
class PricesAdmin(admin.ModelAdmin):

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(UserProfile)
class UserProfileAdmin(BaseAdmin):
    list_display = ('user', 'telegram_user', 'referral_link')
    readonly_fields = ('referral_link',)
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'telegram_user__user_id',
                     'telegram_user__username')  # Search on related fields
    list_filter = ('telegram_user__is_banned', 'telegram_user__subscription_status')  # Filter by telegram user status.

    def referral_link(self, obj):
        """
        Generates the referral link for the associated TelegramUser.
        Returns an empty string if there's no associated TelegramUser.
        """
        if obj.telegram_user:
            referral_url = f"https://t.me/xDomvpn_Bot?start={obj.telegram_user.user_id}"
            return format_html('{}', referral_url, referral_url)
        else:
            return "No Telegram User"  # Or any appropriate message

    referral_link.short_description = 'Referral Link'

    def has_change_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(TelegramMessage)
class TelegramMessageAdmin(BaseAdmin):
    readonly_fields = ('status', 'counter')

    def has_change_permission(self, request, obj=None):
        return True

    def has_add_permission(self, request):
        return True

    def has_delete_permission(self, request, obj=None):
        return True


@admin.register(SiteNotification)
class SiteNotificationAdmin(BaseAdmin):
    list_display = ('id', 'title', 'is_active', 'created_at', 'starts_at', 'expires_at', 'unread_count', 'read_count')
    list_display_links = ('id', 'title')
    list_filter = ('is_active', 'created_at', 'starts_at', 'expires_at')
    search_fields = ('title', 'message')
    readonly_fields = ('created_at', 'read_users_preview', 'unread_users_preview')
    fields = ('title', 'message', 'is_active', 'starts_at', 'expires_at', 'created_at', 'read_users_preview', 'unread_users_preview')

    @admin.display(description='Не прочитали')
    def unread_count(self, obj):
        return TelegramUser.objects.filter(
            Q(site_notification_state__last_seen_notification_id__lt=obj.id) |
            Q(site_notification_state__isnull=True)
        ).count()

    @admin.display(description='Прочитали')
    def read_count(self, obj):
        return TelegramUser.objects.filter(site_notification_state__last_seen_notification_id__gte=obj.id).count()

    @admin.display(description='Пользователи, прочитавшие (первые 100)')
    def read_users_preview(self, obj):
        users = TelegramUser.objects.filter(
            site_notification_state__last_seen_notification_id__gte=obj.id
        ).order_by('-site_notification_state__updated_at')[:100]
        if not users:
            return 'Нет данных'
        items = ''.join(
            f'<li>{u.user_id} @{u.username or ""} {u.first_name or ""} {u.last_name or ""}</li>'
            for u in users
        )
        return format_html(f'<ul>{items}</ul>')

    @admin.display(description='Пользователи, не прочитавшие (первые 100)')
    def unread_users_preview(self, obj):
        users = TelegramUser.objects.filter(
            Q(site_notification_state__last_seen_notification_id__lt=obj.id) |
            Q(site_notification_state__isnull=True)
        ).order_by('-join_date')[:100]
        if not users:
            return 'Нет данных'
        items = ''.join(
            f'<li>{u.user_id} @{u.username or ""} {u.first_name or ""} {u.last_name or ""}</li>'
            for u in users
        )
        return format_html(f'<ul>{items}</ul>')


@admin.register(SiteNotificationState)
class SiteNotificationStateAdmin(BaseAdmin):
    list_display = ('user', 'last_seen_notification_id', 'updated_at', 'current_unread_count')
    list_display_links = ('user',)
    search_fields = ('user__user_id', 'user__username', 'user__first_name', 'user__last_name')
    readonly_fields = ('updated_at',)
    list_select_related = ('user',)

    @admin.display(description='Текущих непрочитанных')
    def current_unread_count(self, obj):
        now = timezone.now()
        return SiteNotification.objects.filter(
            is_active=True
        ).filter(
            Q(starts_at__isnull=True) | Q(starts_at__lte=now)
        ).filter(
            Q(expires_at__isnull=True) | Q(expires_at__gte=now)
        ).filter(
            id__gt=obj.last_seen_notification_id
        ).count()


@admin.register(PeriodicTask)
class PeriodicTaskAdmin(BaseAdmin):
    list_display = ('name', 'task', 'interval', 'start_time', 'total_run_count', 'last_run_at', 'enabled')

    def has_add_permission(self, request):
        return True

    def has_change_permission(self, request, obj=None):
        return True

    def has_delete_permission(self, request, obj=None):
        return True


@admin.register(IntervalSchedule)
class IntervalScheduleAdmin(BaseAdmin):
    def has_add_permission(self, request):
        return True

    def has_change_permission(self, request, obj=None):
        return True

    def has_delete_permission(self, request, obj=None):
        return True



@admin.register(ManualTaskRun)
class ManualTaskRunAdmin(BaseAdmin):
    list_display = ('task_key', 'status', 'celery_task_id', 'started_at', 'finished_at', 'summary', 'error_message', 'is_dry_run')
