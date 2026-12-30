from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    dependencies = [
        ("patient_portal", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PatientDischargeRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("hims_uhid", models.CharField(db_index=True, max_length=64)),
                ("discharge_date", models.DateField()),
                ("discharge_type", models.CharField(blank=True, default="", max_length=80)),
                ("summary", models.TextField(blank=True, default="")),
                ("status", models.CharField(choices=[("DRAFT", "Draft"), ("FINAL", "Final")], default="DRAFT", max_length=10)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="created_patient_discharges",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "patient_account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="discharge_records",
                        to="patient_portal.patientaccount",
                    ),
                ),
            ],
            options={
                "db_table": "patient_portal_discharge_record",
                "ordering": ["-discharge_date", "-created_at"],
            },
        ),
    ]
