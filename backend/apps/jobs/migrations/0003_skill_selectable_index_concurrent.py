# Generated for GANTAV Phase 7.1.4.2

import django.db.models.functions.text
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models


class Migration(migrations.Migration):

    atomic = False

    dependencies = [
        ("jobs", "0002_skill_selectability_and_suggestion"),
    ]

    operations = [
        AddIndexConcurrently(
            model_name="skill",
            index=models.Index(
                django.db.models.functions.text.Lower("name"),
                condition=models.Q(("is_candidate_selectable", True)),
                name="jobs_skill_cand_sel_idx",
            ),
        ),
    ]

