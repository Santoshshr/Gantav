# Generated for GANTAV Phase 7.1.4.2

from django.contrib.postgres.operations import ValidateConstraint
from django.db import migrations


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ("candidates", "0002_structured_profile_and_private_fields"),
    ]

    operations = [
        ValidateConstraint(
            model_name="jobseekerprofile",
            name="candidate_phone_unverified_only",
        ),
        ValidateConstraint(
            model_name="jobseekerprofile",
            name="candidate_expected_salary_amount_period_paired",
        ),
        ValidateConstraint(
            model_name="jobseekerprofile",
            name="candidate_expected_salary_currency_npr",
        ),
    ]

