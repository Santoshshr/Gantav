# Generated for GANTAV Phase 7.1.4.2

import uuid

import django.db.models.deletion
from django.contrib.postgres.operations import AddConstraintNotValid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("candidates", "0001_initial"),
        ("jobs", "0002_skill_selectability_and_suggestion"),
    ]

    operations = [
        migrations.AddField(
            model_name="jobseekerprofile",
            name="expected_salary_amount",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="jobseekerprofile",
            name="expected_salary_currency",
            field=models.CharField(db_default="NPR", default="NPR", max_length=3),
        ),
        migrations.AddField(
            model_name="jobseekerprofile",
            name="expected_salary_period",
            field=models.CharField(
                blank=True,
                choices=[
                    ("MONTHLY", "Monthly"),
                    ("YEARLY", "Yearly"),
                    ("HOURLY", "Hourly"),
                    ("PROJECT", "Per Project"),
                ],
                db_default="",
                default="",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="jobseekerprofile",
            name="is_phone_verified",
            field=models.BooleanField(db_default=False, default=False),
        ),
        migrations.AddField(
            model_name="jobseekerprofile",
            name="phone_number",
            field=models.CharField(blank=True, db_default="", default="", max_length=20),
        ),
        AddConstraintNotValid(
            model_name="jobseekerprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(("is_phone_verified", False)),
                name="candidate_phone_unverified_only",
            ),
        ),
        AddConstraintNotValid(
            model_name="jobseekerprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("expected_salary_amount__isnull", True), ("expected_salary_period", "")),
                    models.Q(
                        ("expected_salary_amount__isnull", False),
                        ("expected_salary_amount__gt", 0),
                        models.Q(("expected_salary_period", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="candidate_expected_salary_amount_period_paired",
            ),
        ),
        AddConstraintNotValid(
            model_name="jobseekerprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(("expected_salary_currency", "NPR")),
                name="candidate_expected_salary_currency_npr",
            ),
        ),
        migrations.CreateModel(
            name="CandidateEducation",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("institution", models.CharField(max_length=180)),
                (
                    "education_level",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("NONE", "No Formal Requirement"),
                            ("SEE", "SEE / SLC"),
                            ("PLUS_TWO", "+2 / Intermediate"),
                            ("BACHELORS", "Bachelor's Degree"),
                            ("MASTERS", "Master's Degree"),
                            ("PHD", "PhD / Doctorate"),
                        ],
                        default="",
                        max_length=20,
                    ),
                ),
                ("degree_title", models.CharField(max_length=160)),
                ("field_of_study", models.CharField(blank=True, default="", max_length=160)),
                ("start_date", models.DateField()),
                ("end_date", models.DateField(blank=True, null=True)),
                ("is_current", models.BooleanField(default=False)),
                ("grade_or_score", models.CharField(blank=True, default="", max_length=40)),
                ("description", models.TextField(blank=True, default="", max_length=1000)),
                (
                    "profile",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="educations",
                        to="candidates.jobseekerprofile",
                    ),
                ),
            ],
            options={
                "db_table": "candidates_education",
                "ordering": ["-is_current", "-end_date", "-start_date", "-created_at"],
                "indexes": [models.Index(fields=["profile", "start_date"], name="candidates__profile_2f0055_idx")],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("end_date__isnull", True), ("is_current", True)),
                            models.Q(
                                ("end_date__gte", models.F("start_date")),
                                ("end_date__isnull", False),
                                ("is_current", False),
                            ),
                            _connector="OR",
                        ),
                        name="candidate_education_dates_consistent",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="CandidateExperience",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("company_name", models.CharField(max_length=180)),
                ("job_title", models.CharField(max_length=160)),
                (
                    "employment_type",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("FULL_TIME", "Full-time"),
                            ("PART_TIME", "Part-time"),
                            ("CONTRACT", "Contract"),
                            ("INTERNSHIP", "Internship"),
                            ("FREELANCE", "Freelance"),
                        ],
                        default="",
                        max_length=20,
                    ),
                ),
                ("location", models.CharField(blank=True, default="", max_length=120)),
                ("start_date", models.DateField()),
                ("end_date", models.DateField(blank=True, null=True)),
                ("is_current", models.BooleanField(default=False)),
                ("description", models.TextField(blank=True, default="", max_length=2000)),
                (
                    "profile",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="experiences",
                        to="candidates.jobseekerprofile",
                    ),
                ),
            ],
            options={
                "db_table": "candidates_experience",
                "ordering": ["-is_current", "-end_date", "-start_date", "-created_at"],
                "indexes": [models.Index(fields=["profile", "start_date"], name="candidates__profile_fe14e6_idx")],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("end_date__isnull", True), ("is_current", True)),
                            models.Q(
                                ("end_date__gte", models.F("start_date")),
                                ("end_date__isnull", False),
                                ("is_current", False),
                            ),
                            _connector="OR",
                        ),
                        name="candidate_experience_dates_consistent",
                    )
                ],
            },
        ),
        migrations.CreateModel(
            name="CandidateSkill",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "proficiency",
                    models.CharField(
                        blank=True,
                        choices=[
                            ("BEGINNER", "Beginner"),
                            ("INTERMEDIATE", "Intermediate"),
                            ("ADVANCED", "Advanced"),
                            ("EXPERT", "Expert"),
                        ],
                        default="",
                        max_length=20,
                    ),
                ),
                ("years_experience", models.PositiveSmallIntegerField(blank=True, null=True)),
                (
                    "profile",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="candidate_skills",
                        to="candidates.jobseekerprofile",
                    ),
                ),
                (
                    "skill",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="candidate_skills",
                        to="jobs.skill",
                    ),
                ),
            ],
            options={
                "db_table": "candidates_skill",
                "ordering": ["created_at"],
                "indexes": [models.Index(fields=["profile", "created_at"], name="candidates__profile_b63c50_idx")],
                "constraints": [
                    models.UniqueConstraint(fields=("profile", "skill"), name="unique_candidate_profile_skill"),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("years_experience__isnull", True),
                            ("years_experience__lte", 50),
                            _connector="OR",
                        ),
                        name="candidate_skill_years_cap",
                    ),
                ],
            },
        ),
    ]
