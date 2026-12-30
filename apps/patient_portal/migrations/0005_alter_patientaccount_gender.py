from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("patient_portal", "0004_patientdischargerecord_discharge_time"),
    ]

    operations = [
        migrations.AlterField(
            model_name="patientaccount",
            name="gender",
            field=models.CharField(
                blank=True,
                choices=[
                    ("MALE", "Male"),
                    ("FEMALE", "Female"),
                    ("TRANSGENDER", "Transgender"),
                    ("OTHER", "Other"),
                    ("NOT_DISCLOSED", "Prefer not to say"),
                ],
                default="",
                max_length=20,
            ),
        ),
    ]
