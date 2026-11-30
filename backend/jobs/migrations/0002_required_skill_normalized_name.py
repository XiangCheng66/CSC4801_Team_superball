from django.db import migrations, models


def backfill_normalized_names(apps, schema_editor):
    required_skill = apps.get_model("jobs", "RequiredSkill")
    skills = required_skill.objects.using(schema_editor.connection.alias)
    updates = []
    duplicates = []
    job_id = None
    seen = set()
    for skill in skills.order_by("job_id", "id").iterator(chunk_size=1000):
        if skill.job_id != job_id:
            job_id = skill.job_id
            seen.clear()
        key = skill.name.strip().lower().encode("utf-8")
        if key in seen:
            # Keep the first spelling for historical rows equivalent in matching.
            duplicates.append(skill.pk)
        else:
            seen.add(key)
            skill.normalized_name = key
            updates.append(skill)

    skills.bulk_update(updates, ["normalized_name"], batch_size=1000)
    skills.filter(pk__in=duplicates).delete()


class Migration(migrations.Migration):
    dependencies = [("jobs", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="requiredskill",
            name="normalized_name",
            field=models.BinaryField(editable=False, null=True),
        ),
        migrations.RunPython(backfill_normalized_names),
        migrations.AlterField(
            model_name="requiredskill",
            name="normalized_name",
            field=models.BinaryField(editable=False),
        ),
        migrations.RemoveConstraint(
            model_name="requiredskill",
            name="jobs_required_skill_unique_per_job",
        ),
        migrations.AddConstraint(
            model_name="requiredskill",
            constraint=models.UniqueConstraint(
                fields=["job", "normalized_name"],
                name="jobs_required_skill_unique_per_job",
            ),
        ),
    ]
