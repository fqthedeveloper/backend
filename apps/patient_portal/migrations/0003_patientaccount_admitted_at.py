from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("patient_portal", "0002_patientdischargerecord"),
    ]

    operations = [
        migrations.AddField(
            model_name="patientaccount",
            name="admitted_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
