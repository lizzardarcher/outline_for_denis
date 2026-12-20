
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("bot", "0038_alter_server_hysteria_cert_synced_at_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="VpnSubscription",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "panel",
                    models.CharField(
                        choices=[("marzban", "Marzban"), ("celerity", "Celerity")],
                        max_length=16,
                        verbose_name="Панель",
                    ),
                ),
                (
                    "protocol_group",
                    models.CharField(
                        choices=[("ss_vless", "SS / VLESS"), ("hysteria2", "Hysteria2")],
                        max_length=16,
                        verbose_name="Тип подписки",
                    ),
                ),
                ("subscription_url", models.CharField(max_length=2000, verbose_name="Ссылка подписки")),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Создано")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Обновлено")),
                (
                    "user",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="vpn_subscription",
                        to="bot.telegramuser",
                        verbose_name="Пользователь",
                    ),
                ),
            ],
            options={
                "verbose_name": "VPN подписка",
                "verbose_name_plural": "VPN подписки",
            },
        ),
    ]
