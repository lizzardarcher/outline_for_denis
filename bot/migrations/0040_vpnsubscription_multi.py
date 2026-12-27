from django.db import migrations, models
import django.db.models.deletion



class Migration(migrations.Migration):

    dependencies = [
        ("bot", "0039_vpnsubscription"),
    ]

    operations = [
        migrations.AlterField(
            model_name="vpnsubscription",
            name="user",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="vpn_subscriptions",
                to="bot.telegramuser",
                verbose_name="Пользователь",
            ),
        ),
        migrations.AddConstraint(
            model_name="vpnsubscription",
            constraint=models.UniqueConstraint(
                fields=("user", "protocol_group"),
                name="uniq_vpnsubscription_user_protocol",
            ),
        ),
    ]
