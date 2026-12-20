# Generated for GANTAV Phase 7.2.2 — Strict multi-target ApplicationOutboxEvent extension.
import django.db.models.deletion
from django.db import migrations, models
from django.db.models import Q


class Migration(migrations.Migration):

    dependencies = [
        ("applications", "0003_applicationoutboxevent_lease_expires_at_and_more"),
        ("employers", "0002_org_verification_lifecycle_and_audit"),
        ("jobs", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="applicationoutboxevent",
            name="application",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="outbox_events",
                to="applications.jobapplication",
            ),
        ),
        migrations.AddField(
            model_name="applicationoutboxevent",
            name="job",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="outbox_events",
                to="jobs.jobposting",
            ),
        ),
        migrations.AddField(
            model_name="applicationoutboxevent",
            name="organization",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="outbox_events",
                to="employers.employerorganization",
            ),
        ),
        migrations.AlterField(
            model_name="applicationoutboxevent",
            name="event_type",
            field=models.CharField(
                choices=[
                    ("APPLICATION_SUBMITTED", "Application Submitted"),
                    ("APPLICATION_STATUS_CHANGED", "Application Status Changed"),
                    ("APPLICATION_WITHDRAWN", "Application Withdrawn"),
                    ("CV_CONSENT_GRANTED", "CV Consent Granted"),
                    ("CV_CONSENT_REVOKED", "CV Consent Revoked"),
                    ("INTERVIEW_SCHEDULED", "Interview Scheduled"),
                    ("INTERVIEW_UPDATED", "Interview Updated"),
                    ("OFFER_ISSUED", "Offer Issued"),
                    ("OFFER_ACCEPTED", "Offer Accepted"),
                    ("OFFER_DECLINED", "Offer Declined"),
                    ("OFFER_WITHDRAWN", "Offer Withdrawn"),
                    ("ORGANIZATION_APPROVED", "Organization Approved"),
                    ("ORGANIZATION_REJECTED", "Organization Rejected"),
                    ("ORGANIZATION_SUSPENDED", "Organization Suspended"),
                    ("ORGANIZATION_REINSTATED", "Organization Reinstated"),
                    ("JOB_MODERATION_APPROVED", "Job Moderation Approved"),
                    ("JOB_MODERATION_REJECTED", "Job Moderation Rejected"),
                ],
                db_index=True,
                max_length=48,
            ),
        ),
        migrations.AddConstraint(
            model_name="applicationoutboxevent",
            constraint=models.CheckConstraint(
                condition=(
                    Q(
                        application__isnull=False,
                        event_type__in=(
                            "APPLICATION_SUBMITTED",
                            "APPLICATION_STATUS_CHANGED",
                            "APPLICATION_WITHDRAWN",
                            "CV_CONSENT_GRANTED",
                            "CV_CONSENT_REVOKED",
                            "INTERVIEW_SCHEDULED",
                            "INTERVIEW_UPDATED",
                            "OFFER_ISSUED",
                            "OFFER_ACCEPTED",
                            "OFFER_DECLINED",
                            "OFFER_WITHDRAWN",
                        ),
                        job__isnull=True,
                        organization__isnull=True,
                    )
                    | Q(
                        application__isnull=True,
                        event_type__in=(
                            "ORGANIZATION_APPROVED",
                            "ORGANIZATION_REJECTED",
                            "ORGANIZATION_SUSPENDED",
                            "ORGANIZATION_REINSTATED",
                        ),
                        job__isnull=True,
                        organization__isnull=False,
                    )
                    | Q(
                        application__isnull=True,
                        event_type__in=(
                            "JOB_MODERATION_APPROVED",
                            "JOB_MODERATION_REJECTED",
                        ),
                        job__isnull=False,
                        organization__isnull=True,
                    )
                ),
                name="outbox_event_exact_target_by_type",
            ),
        ),
    ]

