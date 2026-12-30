from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="otp_channel",
            field=models.CharField(
                choices=[("EMAIL", "Email OTP"), ("SMS", "SMS OTP")],
                default="EMAIL",
                max_length=5,
            ),
        ),
    ]
