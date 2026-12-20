# Generated for GANTAV Phase 7.1.4.2

import uuid

import django.db.models.deletion
import django.db.models.functions.text
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("jobs", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="skill",
            name="is_candidate_selectable",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AddField(
            model_name="skill",
            name="origin",
            field=models.CharField(
                choices=[
                    ("LEGACY_UNREVIEWED", "Legacy / Unreviewed"),
                    ("EMPLOYER_AUTO", "Employer Auto-Created"),
                    ("ADMIN_CURATED", "Admin Curated"),
                    ("SUGGESTION_APPROVED", "Suggestion Approved"),
                ],
                db_default="LEGACY_UNREVIEWED",
                default="LEGACY_UNREVIEWED",
                max_length=24,
            ),
        ),
        migrations.CreateModel(
            name="SkillSuggestion",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("proposed_name", models.CharField(max_length=80)),
                ("normalized_name", models.CharField(max_length=80)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("PENDING", "Pending Review"),
                            ("APPROVED", "Approved"),
                            ("REJECTED", "Rejected"),
                        ],
                        db_index=True,
                        default="PENDING",
                        max_length=20,
                    ),
                ),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("rejection_reason", models.CharField(blank=True, default="", max_length=300)),
                (
                    "approved_skill",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="origin_suggestions",
                        to="jobs.skill",
                    ),
                ),
                (
                    "reviewed_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="reviewed_skill_suggestions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "submitted_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="skill_suggestions",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "jobs_skill_suggestion",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(fields=["status", "created_at"], name="jobs_skill__status_6ff378_idx"),
                    models.Index(fields=["normalized_name", "status"], name="jobs_skill__normali_12774e_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("status", "PENDING")),
                        fields=("submitted_by", "normalized_name"),
                        name="unique_pending_skill_suggestion_per_user",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("normalized_name", django.db.models.functions.text.Lower("normalized_name"))),
                        name="skill_suggestion_normalized_lowercase",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("status", "APPROVED"), _negated=True),
                            ("approved_skill__isnull", False),
                            _connector="OR",
                        ),
                        name="skill_suggestion_approved_requires_skill",
                    ),
                ],
            },
        ),
    ]
