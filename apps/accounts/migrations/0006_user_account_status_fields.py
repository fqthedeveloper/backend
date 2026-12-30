from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0005_alter_otpchallenge_purpose"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="account_status_reason",
            field=models.CharField(blank=True, default="", max_length=500),
        ),
        migrations.AddField(
            model_name="user",
            name="account_status_changed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
