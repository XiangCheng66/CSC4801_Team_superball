"""Employer job postings and their required skills (FP-EMP-2)."""
from django.conf import settings
from django.db import models

from common.constraints import not_blank
from matching.services import normalize_skill


class JobQuerySet(models.QuerySet):
    def with_skill_names(self):
        return self.annotate(snapshot_skill_names=required_skill_names_for("pk"))


class Job(models.Model):
    """A job posting owned by exactly one Employer account.

    ``employer`` points at the owning user rather than at ``CompanyProfile`` so
    that ownership checks always compare a user ID (see
    ``common.permissions.get_owned_object``) and a posting can exist even before
    a company profile is edited. The company name shown to candidates is read
    through ``employer.company_profile``.

    Deleting a posting with dependent rows must fail with ``409`` instead of
    cascading; ``applications.Application`` therefore references ``Job`` with
    ``on_delete=PROTECT``. Interview slots are expected to do the same.
    """

    employer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="jobs",
    )
    title = models.CharField(max_length=200)
    description = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = JobQuerySet.as_manager()

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(
                condition=not_blank("title"),
                name="jobs_job_title_not_blank",
            ),
            models.CheckConstraint(
                condition=not_blank("description"),
                name="jobs_job_description_not_blank",
            ),
        ]
        indexes = [
            models.Index(fields=["employer", "created_at"], name="jobs_job_employer_created_idx"),
        ]

    def __str__(self) -> str:
        return self.title

    @property
    def required_skill_names(self) -> list[str]:
        """Read the annotated names when the caller needs one SQL snapshot."""
        if hasattr(self, "snapshot_skill_names"):
            return self.snapshot_skill_names
        return [skill.name for skill in self.required_skills.all()]


class RequiredSkillQuerySet(models.QuerySet):
    def bulk_create(self, objs, *args, **kwargs):
        objs = list(objs)
        for skill in objs:
            skill._prepare_name()
        return super().bulk_create(objs, *args, **kwargs)


class RequiredSkill(models.Model):
    """One required skill on a posting. An empty set is a valid posting.

    ``name`` keeps the trimmed spelling for display. Uniqueness uses the
    shared matching key, stored as UTF-8 bytes for collation-independent equality.
    """

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="required_skills")
    name = models.CharField(max_length=100)
    normalized_name = models.BinaryField(editable=False)

    objects = RequiredSkillQuerySet.as_manager()

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(
                fields=["job", "normalized_name"],
                name="jobs_required_skill_unique_per_job",
            ),
            models.CheckConstraint(
                condition=not_blank("name"),
                name="jobs_required_skill_name_not_blank",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def _prepare_name(self):
        self.name = self.name.strip()
        self.normalized_name = normalize_skill(self.name).encode("utf-8")

    def save(self, force_insert=False, force_update=False, using=None, update_fields=None):
        self._prepare_name()
        if update_fields is not None and "name" in update_fields:
            update_fields = {*update_fields, "normalized_name"}
        super().save(force_insert=force_insert, force_update=force_update, using=using, update_fields=update_fields)


class SkillNamesSubquery(models.Subquery):
    """Collect ordered skill names in the statement that reads their parent."""

    output_field = models.JSONField()

    def as_postgresql(self, compiler, connection):
        return self.as_sql(compiler, connection, template="TO_JSONB(ARRAY(%(subquery)s))")

    def as_sqlite(self, compiler, connection):
        return self.as_sql(compiler, connection, template="(SELECT JSON_GROUP_ARRAY(name) FROM (%(subquery)s))")


def required_skill_names_for(job_id_field):
    names = RequiredSkill.objects.filter(job_id=models.OuterRef(job_id_field)).order_by("id").values("name")
    return SkillNamesSubquery(names)
