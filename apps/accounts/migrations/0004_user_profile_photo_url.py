from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_remove_user_otp_channel"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="profile_photo_url",
            field=models.CharField(blank=True, default="", max_length=500),
        ),
    ]
