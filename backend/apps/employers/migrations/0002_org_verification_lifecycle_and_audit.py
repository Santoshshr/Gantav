# Generated for GANTAV Phase 7.2.2 — Employer verification lifecycle and append-only audit log.
import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ("employers", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="employerorganization",
            name="registration_number",
            field=models.CharField(blank=True, default="", max_length=80),
        ),
        migrations.AddField(
            model_name="employerorganization",
            name="rejection_reason",
            field=models.TextField(blank=True, default="", max_length=1000),
        ),
        migrations.AddField(
            model_name="employerorganization",
            name="suspended_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="employerorganization",
            name="suspended_from_status",
            field=models.CharField(
                blank=True,
                choices=[
                    ("PENDING", "Pending Verification"),
                    ("VERIFIED", "Verified"),
                    ("REJECTED", "Rejected"),
                ],
                default="",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="employerorganization",
            name="suspension_reason",
            field=models.TextField(blank=True, default="", max_length=1000),
        ),
        migrations.AddField(
            model_name="employerorganization",
            name="verified_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="employerorganization",
            name="verified_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="verified_organizations",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AlterField(
            model_name="employerorganization",
            name="verification_status",
            field=models.CharField(
                choices=[
                    ("PENDING", "Pending Verification"),
                    ("VERIFIED", "Verified"),
                    ("REJECTED", "Rejected"),
                    ("SUSPENDED", "Suspended"),
                ],
                db_index=True,
                default="PENDING",
                max_length=20,
            ),
        ),
        migrations.AddConstraint(
            model_name="employerorganization",
            constraint=models.CheckConstraint(
                condition=~Q(verification_status="SUSPENDED")
                | (
                    Q(suspended_at__isnull=False)
                    & ~Q(suspension_reason="")
                    & Q(suspended_from_status__in=("PENDING", "VERIFIED", "REJECTED"))
                ),
                name="org_suspended_requires_metadata",
            ),
        ),
        migrations.AddConstraint(
            model_name="employerorganization",
            constraint=models.CheckConstraint(
                condition=Q(verification_status="SUSPENDED")
                | (
                    Q(suspended_at__isnull=True)
                    & Q(suspension_reason="")
                    & Q(suspended_from_status="")
                ),
                name="org_active_clears_suspension",
            ),
        ),
        migrations.CreateModel(
            name="EmployerOrganizationAuditLog",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "action",
                    models.CharField(
                        choices=[
                            ("APPROVE", "Approve"),
                            ("REJECT", "Reject"),
                            ("SUSPEND", "Suspend"),
                            ("REINSTATE", "Reinstate"),
                            ("RESUBMIT", "Resubmit"),
                        ],
                        db_index=True,
                        max_length=24,
                    ),
                ),
                (
                    "from_status",
                    models.CharField(
                        choices=[
                            ("PENDING", "Pending Verification"),
                            ("VERIFIED", "Verified"),
                            ("REJECTED", "Rejected"),
                            ("SUSPENDED", "Suspended"),
                        ],
                        max_length=20,
                    ),
                ),
                (
                    "to_status",
                    models.CharField(
                        choices=[
                            ("PENDING", "Pending Verification"),
                            ("VERIFIED", "Verified"),
                            ("REJECTED", "Rejected"),
                            ("SUSPENDED", "Suspended"),
                        ],
                        max_length=20,
                    ),
                ),
                ("reason", models.TextField(blank=True, default="", max_length=1000)),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="organization_audit_actions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="audit_logs",
                        to="employers.employerorganization",
                    ),
                ),
            ],
            options={
                "db_table": "employers_organization_audit_log",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(
                        fields=["organization", "-created_at"],
                        name="emp_org_audit_org_created_idx",
                    ),
                ],
            },
        ),
    ]

