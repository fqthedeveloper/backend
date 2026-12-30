from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("patient_portal", "0003_patientaccount_admitted_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="patientdischargerecord",
            name="discharge_time",
            field=models.TimeField(blank=True, null=True),
        ),
    ]
