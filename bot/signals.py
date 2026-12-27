from django.db.models.signals import post_save, pre_delete, pre_save
from django.dispatch import receiver

from bot.models import Server, ServerRemoved, TelegramUser


def archive_removed_server(server: Server) -> ServerRemoved:
    country = getattr(server, "country", None)
    return ServerRemoved.objects.create(
        original_id=server.pk,
        hosting=server.hosting,
        ip_address=server.ip_address,
        user=server.user,
        password=server.password,
        max_keys=server.max_keys,
        keys_generated=server.keys_generated,
        is_active=bool(server.is_active),
        created_at=server.created_at,
        country_name=(getattr(country, "name", None) or "") if country is not None else "",
        country_name_for_app=(getattr(country, "name_for_app", None) or "") if country is not None else "",
        node_role=server.node_role or "",
        is_activated_vless=bool(server.is_activated_vless),
        is_pasarguard_activated=bool(server.is_pasarguard_activated),
        is_c3celeryty_activated=bool(server.is_c3celeryty_activated),
        hysteria_tls_sni=server.hysteria_tls_sni or "",
        hysteria_pin_sha256=server.hysteria_pin_sha256 or "",
        hysteria_cert_synced_at=server.hysteria_cert_synced_at,
    )


@receiver(pre_delete, sender=Server)
def cleanup_server_panels_on_delete(sender, instance, **kwargs):
    from bot.main.server_panel_cleanup import delete_server_from_panels

    archive_removed_server(instance)
    delete_server_from_panels(instance)


@receiver(pre_save, sender=TelegramUser)
def remember_subscription_fields(sender, instance, **kwargs):
    if not instance.pk:
        instance._prev_subscription_expiration = None
        instance._prev_subscription_status = None
        return
    previous = (
        TelegramUser.objects.filter(pk=instance.pk)
        .values("subscription_expiration", "subscription_status")
        .first()
    )
    if not previous:
        instance._prev_subscription_expiration = None
        instance._prev_subscription_status = None
        return
    instance._prev_subscription_expiration = previous["subscription_expiration"]
    instance._prev_subscription_status = previous["subscription_status"]


@receiver(post_save, sender=TelegramUser)
def sync_panel_expire_on_subscription_change(sender, instance, created, **kwargs):
    if created:
        return
    update_fields = kwargs.get("update_fields")
    if update_fields is not None:
        watched = {"subscription_expiration", "subscription_status"}
        if watched.isdisjoint(set(update_fields)):
            return
    prev_exp = getattr(instance, "_prev_subscription_expiration", None)
    prev_status = getattr(instance, "_prev_subscription_status", None)
    if (
        prev_exp == instance.subscription_expiration
        and prev_status == instance.subscription_status
    ):
        return
    from bot.main.vpn_subscription_issue import sync_vpn_subscription_expire

    sync_vpn_subscription_expire(instance)
