"""B day 2: employer company profile and job management HTTP contracts.

Covers FP-EMP-1 and FP-EMP-2 end to end through the real URL configuration:
role checks, ownership checks, validation, whitespace handling, skill
normalisation and the 409 conflict when a posting still has dependents.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest
from django.contrib.auth import get_user_model
from django.db import connection, connections, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from applications.models import Application
from candidates.models import CandidateProfile
from employers.models import CompanyProfile
from jobs.models import Job, RequiredSkill
from scheduling.models import InterviewSlot

pytestmark = pytest.mark.django_db
User = get_user_model()
PASSWORD = "ReliablePass!4826"

COMPANY = "/api/employer/company/"
JOBS = "/api/employer/jobs/"


def make_user(username, role):
    return User.objects.create_user(
        username=username,
        email=f"{username}@example.test",
        password=PASSWORD,
        role=role,
    )


@pytest.fixture
def employer():
    return make_user("employer_main", "Employer")


@pytest.fixture
def other_employer():
    return make_user("employer_other", "Employer")


@pytest.fixture
def candidate():
    return make_user("candidate_main", "Candidate")


@pytest.fixture
def client():
    return APIClient()


def signed_in(client, user):
    client.force_login(user)
    return client


def create_job(employer, title="Backend Engineer", description="Build services.", skills=("Python",)):
    job = Job.objects.create(employer=employer, title=title, description=description)
    for skill in skills:
        RequiredSkill.objects.create(job=job, name=skill)
    return job


def error_code(response):
    return response.json()["error"]["code"]


def test_employer_workspace_routes_bind_reads_and_writes_to_the_owner(client, employer, other_employer):
    company = f"/api/employer/company/{employer.pk}/"
    jobs = f"/api/employer/jobs/owner/{employer.pk}/"
    profile_body = {"company_name": "Original Company", "description": "Original description"}
    job_body = {"title": "Original Job", "description": "Original description"}

    signed_in(client, employer)
    assert client.put(company, profile_body, format="json").status_code == 201
    assert client.post(jobs, job_body, format="json").status_code == 201

    signed_in(client, other_employer)
    for response in (
        client.get(company), client.get(jobs),
        client.put(company, {**profile_body, "company_name": "Changed"}, format="json"),
        client.post(jobs, {**job_body, "title": "Changed"}, format="json"),
    ):
        assert response.status_code == 403
        assert error_code(response) == "workspace_account_changed"

    assert list(CompanyProfile.objects.values_list("user_id", "company_name")) == [(employer.pk, "Original Company")]
    assert list(Job.objects.values_list("employer_id", "title")) == [(employer.pk, "Original Job")]

    signed_in(client, employer)
    assert client.get(company).json()["data"]["company_name"] == "Original Company"
    assert [job["title"] for job in client.get(jobs).json()["data"]] == ["Original Job"]


# --- FP-EMP-1: company profile ------------------------------------------------


def test_fp_emp_1_profile_is_missing_until_created(client, employer):
    response = signed_in(client, employer).get(COMPANY)

    assert response.status_code == 404
    assert error_code(response) == "not_found"


def test_fp_emp_1_employer_creates_and_reads_own_profile(client, employer):
    client = signed_in(client, employer)
    response = client.put(
        COMPANY,
        {"company_name": "Superball Labs", "description": "We build matching tools."},
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["data"]["company_name"] == "Superball Labs"
    assert "user" not in response.json()["data"]

    read_back = client.get(COMPANY)
    assert read_back.status_code == 200
    assert read_back.json()["data"]["description"] == "We build matching tools."


def test_fp_emp_1_profile_update_replaces_values(client, employer):
    client = signed_in(client, employer)
    client.put(COMPANY, {"company_name": "First", "description": "One."}, format="json")

    response = client.put(
        COMPANY, {"company_name": "Second", "description": "Two."}, format="json"
    )

    assert response.status_code == 200
    assert CompanyProfile.objects.get(user=employer).company_name == "Second"
    assert CompanyProfile.objects.count() == 1


@pytest.mark.parametrize(
    "body",
    [
        {"company_name": "", "description": "Valid"},
        {"company_name": "   ", "description": "Valid"},
        {"company_name": "Valid", "description": ""},
        {"company_name": "Valid", "description": " \t "},
        {"description": "Missing name"},
        {"company_name": "Missing description"},
        {"company_name": "Valid", "description": "Valid", "user": 1},
        {"company_name": "Valid", "description": "Valid", "is_staff": True},
    ],
)
def test_fp_emp_1_invalid_profile_is_rejected(client, employer, body):
    response = signed_in(client, employer).put(COMPANY, body, format="json")

    assert response.status_code == 400
    assert error_code(response) == "validation_error"
    assert CompanyProfile.objects.count() == 0


def test_fp_emp_1_surrounding_whitespace_is_trimmed(client, employer):
    response = signed_in(client, employer).put(
        COMPANY, {"company_name": "  Superball  ", "description": "  Labs.  "}, format="json"
    )

    assert response.status_code == 201
    assert response.json()["data"]["company_name"] == "Superball"
    assert response.json()["data"]["description"] == "Labs."


def test_fp_emp_1_candidate_and_anonymous_cannot_touch_a_company_profile(client, candidate):
    assert client.get(COMPANY).status_code == 401
    assert signed_in(client, candidate).get(COMPANY).status_code == 403
    assert signed_in(client, candidate).put(
        COMPANY, {"company_name": "X", "description": "Y"}, format="json"
    ).status_code == 403


# --- FP-EMP-2: job postings ---------------------------------------------------


def test_fp_emp_2_employer_creates_a_posting_with_skills(client, employer):
    response = signed_in(client, employer).post(
        JOBS,
        {
            "title": "Backend Engineer",
            "description": "Build services.",
            "required_skills": ["Python", "SQL"],
        },
        format="json",
    )

    assert response.status_code == 201
    data = response.json()["data"]
    assert data["title"] == "Backend Engineer"
    assert data["required_skills"] == ["Python", "SQL"]
    assert Job.objects.get(pk=data["id"]).employer_id == employer.pk


def test_fp_emp_2_posting_may_have_no_skills(client, employer):
    response = signed_in(client, employer).post(
        JOBS,
        {"title": "Generalist", "description": "Anything.", "required_skills": []},
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["data"]["required_skills"] == []


def test_fp_emp_2_posting_without_skills_field_defaults_to_empty(client, employer):
    response = signed_in(client, employer).post(
        JOBS, {"title": "Generalist", "description": "Anything."}, format="json"
    )

    assert response.status_code == 201
    assert response.json()["data"]["required_skills"] == []


def test_fp_emp_2_skills_are_trimmed_and_deduplicated_case_insensitively(client, employer):
    response = signed_in(client, employer).post(
        JOBS,
        {
            "title": "Backend Engineer",
            "description": "Build services.",
            "required_skills": ["Python", " python ", "PYTHON", "", "  ", "SQL"],
        },
        format="json",
    )

    assert response.status_code == 201
    assert response.json()["data"]["required_skills"] == ["Python", "SQL"]
    assert RequiredSkill.objects.count() == 2


def test_required_skills_follow_matching_lowercase_rules(client, employer, candidate_client, candidate_put):
    response = signed_in(client, employer).post(JOBS, {
        "title": "Unicode skills",
        "description": "Match distinct skills.",
        "required_skills": ["ß", "ss"],
    }, format="json")
    assert response.status_code == 201
    posting = response.json()["data"]

    profile = candidate_put(candidate_client, "/api/candidate/profile/", {"display_name": "Alice", "skills": ["ss"]})
    assert profile.status_code == 200
    recommendations = candidate_client.get("/api/candidate/recommendations/")
    assert recommendations.status_code == 200
    match = next(row for row in recommendations.json()["data"] if row["id"] == posting["id"])
    assert (posting["required_skills"], match["match_score"]) == (["ß", "ss"], 50)


@pytest.mark.parametrize("method,expected_status", [("post", 201), ("patch", 200)])
def test_distinct_unicode_skill_names_survive_database_uniqueness(client, employer, method, expected_status):
    client = signed_in(client, employer)
    skills = ["İOS", "iOS"]
    if method == "post":
        response = client.post(JOBS, {
            "title": "Mobile Engineer", "description": "Build mobile apps.", "required_skills": skills,
        }, format="json")
    else:
        job = create_job(employer)
        response = client.patch(f"{JOBS}{job.pk}/", {"required_skills": skills}, format="json")

    assert response.status_code == expected_status
    assert response.json()["data"]["required_skills"] == skills


@pytest.mark.parametrize(
    "body",
    [
        {"title": "", "description": "Valid"},
        {"title": "   ", "description": "Valid"},
        {"title": "Valid", "description": ""},
        {"title": "Valid", "description": "\n\t"},
        {"description": "Missing title"},
        {"title": "Missing description"},
        {"title": "Valid", "description": "Valid", "required_skills": "Python"},
        {"title": "Valid", "description": "Valid", "required_skills": None},
        {"title": "Valid", "description": "Valid", "employer": 2},
        {"title": "Valid", "description": "Valid", "id": 99},
    ],
)
def test_fp_emp_2_invalid_posting_is_rejected(client, employer, body):
    response = signed_in(client, employer).post(JOBS, body, format="json")

    assert response.status_code == 400
    assert error_code(response) == "validation_error"
    assert Job.objects.count() == 0


def test_fp_emp_2_list_returns_only_own_postings(client, employer, other_employer):
    mine = create_job(employer, title="Mine")
    create_job(other_employer, title="Theirs")

    response = signed_in(client, employer).get(JOBS)

    assert response.status_code == 200
    assert [row["id"] for row in response.json()["data"]] == [mine.pk]


def test_fp_emp_2_detail_distinguishes_404_and_403(client, employer, other_employer, candidate):
    job = create_job(employer)

    assert signed_in(client, employer).get(f"{JOBS}{job.pk}/").status_code == 200
    assert signed_in(client, other_employer).get(f"{JOBS}{job.pk}/").status_code == 403
    assert signed_in(client, employer).get(f"{JOBS}999999/").status_code == 404
    assert signed_in(client, candidate).get(f"{JOBS}{job.pk}/").status_code == 403


def test_fp_emp_2_other_employer_cannot_edit_or_delete(client, employer, other_employer):
    job = create_job(employer)
    client = signed_in(client, other_employer)

    assert client.patch(f"{JOBS}{job.pk}/", {"title": "Hijacked"}, format="json").status_code == 403
    assert client.delete(f"{JOBS}{job.pk}/").status_code == 403
    job.refresh_from_db()
    assert job.title == "Backend Engineer"


def test_fp_emp_2_partial_update_changes_only_supplied_fields(client, employer):
    job = create_job(employer, title="Original", description="Keep me.", skills=("Python",))
    client = signed_in(client, employer)

    response = client.patch(f"{JOBS}{job.pk}/", {"title": "Renamed"}, format="json")

    assert response.status_code == 200
    assert response.json()["data"]["title"] == "Renamed"
    assert response.json()["data"]["description"] == "Keep me."
    assert response.json()["data"]["required_skills"] == ["Python"]


def test_fp_emp_2_partial_update_replaces_skills_when_supplied(client, employer):
    job = create_job(employer, skills=("Python", "SQL"))

    response = signed_in(client, employer).patch(
        f"{JOBS}{job.pk}/", {"required_skills": ["Go"]}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["data"]["required_skills"] == ["Go"]
    assert RequiredSkill.objects.filter(job=job).count() == 1


def test_fp_emp_2_partial_update_accepts_empty_skill_list(client, employer):
    job = create_job(employer, skills=("Python",))

    response = signed_in(client, employer).patch(
        f"{JOBS}{job.pk}/", {"required_skills": []}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["data"]["required_skills"] == []
    assert RequiredSkill.objects.filter(job=job).count() == 0


@pytest.mark.parametrize("body", [{"title": ""}, {"title": "  "}, {"description": ""}, {"title": None}])
def test_fp_emp_2_partial_update_rejects_blank_values(client, employer, body):
    job = create_job(employer)
    response = signed_in(client, employer).patch(f"{JOBS}{job.pk}/", body, format="json")

    assert response.status_code == 400
    assert error_code(response) == "validation_error"


@pytest.mark.parametrize(("path", "method", "field", "value"), [
    (COMPANY, "put", "company_name", 123),
    (COMPANY, "put", "description", 4.5),
    (JOBS, "post", "title", 123),
    (JOBS, "post", "description", 4.5),
    (JOBS, "post", "required_skills", ["SQL", 4.5]),
    (JOBS, "patch", "title", 123),
    (JOBS, "patch", "description", 4.5),
    (JOBS, "patch", "required_skills", ["SQL", 4.5]),
])
def test_employer_writes_reject_numbers_in_text_fields(client, employer, path, method, field, value):
    signed_in(client, employer)
    if path == COMPANY:
        body = {"company_name": "Valid name", "description": "Valid description"}
    elif method == "post":
        body = {"title": "Valid title", "description": "Valid description"}
    else:
        existing = create_job(employer)
        path = f"{path}{existing.pk}/"
        body = {}

    response = getattr(client, method)(path, {**body, field: value}, format="json")

    assert response.status_code == 400
    assert error_code(response) == "validation_error"
    assert field in response.json()["error"]["fields"]
    assert not CompanyProfile.objects.exists()
    if method == "patch":
        existing.refresh_from_db()
        assert (existing.title, existing.description, existing.required_skill_names) == (
            "Backend Engineer", "Build services.", ["Python"],
        )
    else:
        assert not Job.objects.exists()


def test_fp_emp_2_delete_posting_without_dependents_removes_it(client, employer):
    job = create_job(employer, skills=("Python", "SQL"))

    response = signed_in(client, employer).delete(f"{JOBS}{job.pk}/")

    assert response.status_code == 200
    assert response.json()["data"]["deleted"] is True
    assert not Job.objects.filter(pk=job.pk).exists()
    assert RequiredSkill.objects.count() == 0


def test_fp_emp_2_delete_posting_with_applications_returns_409(client, employer, candidate):
    job = create_job(employer)
    application = Application.objects.create(job=job, candidate=candidate)

    response = signed_in(client, employer).delete(f"{JOBS}{job.pk}/")

    assert response.status_code == 409
    assert error_code(response) == "job_has_dependents"
    assert Job.objects.filter(pk=job.pk).exists()
    assert Application.objects.filter(pk=application.pk).exists()


def run_overlapping_job_requests(first, second):
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL row locks and independent connections")

    job_table = connection.ops.quote_name(Job._meta.db_table)
    first_finished = Event()
    second_lock_requested = Event()

    def observe_job_lock(execute, sql, params, many, context):
        if job_table in sql and "FOR UPDATE" in sql:
            second_lock_requested.set()
        return execute(sql, params, many, context)

    def run_first(request):
        try:
            with transaction.atomic():
                response = request()
                first_finished.set()
                assert second_lock_requested.wait(timeout=10), "Second request never reached the job row lock"
            return response
        finally:
            connections.close_all()

    def run_second(request):
        try:
            assert first_finished.wait(timeout=10), "First request never reached its commit boundary"
            with connection.execute_wrapper(observe_job_lock):
                return request()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_future = pool.submit(run_first, first)
        second_future = pool.submit(run_second, second)
        return first_future.result(timeout=20), second_future.result(timeout=20)


def write_job_as(employer, job, method, **kwargs):
    api = APIClient()
    api.force_authenticate(employer)
    return getattr(api, method)(f"{JOBS}{job.pk}/", format="json", **kwargs)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("dependent", ["application", "slot"])
@pytest.mark.parametrize("first", ["create", "delete"])
def test_postgres_job_deletion_serializes_dependent_creation(employer, candidate, dependent, first):
    job = create_job(employer)

    def delete_job():
        return write_job_as(employer, job, "delete")

    def create_dependent():
        api = APIClient()
        if dependent == "application":
            api.force_authenticate(candidate)
            return api.post("/api/applications/", {"job_id": job.pk}, format="json")
        api.force_authenticate(employer)
        start = timezone.now() + timedelta(days=1)
        return api.post("/api/slots/", {
            "job_id": job.pk,
            "start_at": start.isoformat(),
            "end_at": (start + timedelta(minutes=30)).isoformat(),
        }, format="json")

    if first == "create":
        created, deleted = run_overlapping_job_requests(create_dependent, delete_job)
    else:
        deleted, created = run_overlapping_job_requests(delete_job, create_dependent)
    model = Application if dependent == "application" else InterviewSlot
    dependents = model.objects.filter(job_id=job.pk)
    if first == "create":
        assert created.status_code == 201
        assert deleted.status_code == 409 and error_code(deleted) == "job_has_dependents"
        assert list(dependents.values_list("pk", flat=True)) == [created.json()["data"]["id"]]
        assert Job.objects.get(pk=job.pk).required_skill_names == ["Python"]
    else:
        assert deleted.status_code == 200
        assert created.status_code == 404 and error_code(created) == "not_found"
        assert not Job.objects.filter(pk=job.pk).exists()
        assert not dependents.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("first", ["delete", "patch"])
def test_postgres_job_patch_and_delete_are_serialized(employer, first):
    job = create_job(employer)

    def delete_job():
        return write_job_as(employer, job, "delete")

    def patch_job():
        return write_job_as(employer, job, "patch", data={"title": "Edited title", "required_skills": ["SQL"]})

    if first == "delete":
        deleted, patched = run_overlapping_job_requests(delete_job, patch_job)
        assert patched.status_code == 404 and error_code(patched) == "not_found"
    else:
        patched, deleted = run_overlapping_job_requests(patch_job, delete_job)
        assert patched.status_code == 200
        assert patched.json()["data"]["title"] == "Edited title"
        assert patched.json()["data"]["required_skills"] == ["SQL"]
    assert deleted.status_code == 200 and deleted.json()["data"]["deleted"] is True
    assert not Job.objects.filter(pk=job.pk).exists()
    assert not RequiredSkill.objects.filter(job_id=job.pk).exists()


@pytest.mark.django_db(transaction=True)
def test_postgres_disjoint_job_patches_keep_both_edits(employer):
    job = create_job(employer)

    title, description = run_overlapping_job_requests(
        lambda: write_job_as(employer, job, "patch", data={"title": "Edited title"}),
        lambda: write_job_as(employer, job, "patch", data={"description": "Edited description."}),
    )
    assert title.status_code == description.status_code == 200
    job.refresh_from_db()
    assert job.title == "Edited title"
    assert job.description == "Edited description."


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("endpoint", ["recommendations", "jobs", "applicants"])
def test_postgres_job_and_ranking_reads_use_one_snapshot(employer, candidate, endpoint):
    if connection.vendor != "postgresql":
        pytest.skip("Requires PostgreSQL statement snapshots and independent connections")

    job = create_job(employer, title="Old title", skills=("old skill",))
    CandidateProfile.objects.create(user=candidate, skills=["old skill"])
    Application.objects.create(job=job, candidate=candidate)
    paths = {
        "recommendations": (candidate, "/api/candidate/recommendations/", CandidateProfile._meta.db_table),
        "jobs": (employer, JOBS, Job._meta.db_table),
        "applicants": (employer, f"{JOBS}{job.pk}/applicants/", RequiredSkill._meta.db_table),
    }
    reader, path, watched_table = paths[endpoint]
    table_clause = f"FROM {connection.ops.quote_name(watched_table)}"
    read_started = Event()
    write_finished = Event()

    def commit_edit():
        try:
            assert read_started.wait(timeout=10), "Read never reached the watched statement"
            with transaction.atomic():
                response = write_job_as(employer, job, "patch", data={
                    "title": "New title", "required_skills": ["new skill"],
                })
                assert response.status_code == 200
                api = APIClient()
                api.force_authenticate(candidate)
                response = api.put("/api/candidate/profile/", {
                    "display_name": "Snapshot Candidate", "skills": ["new skill"],
                }, format="json")
                assert response.status_code == 200
        finally:
            write_finished.set()
            connections.close_all()

    def after_first_statement(execute, sql, params, many, context):
        result = execute(sql, params, many, context)
        if sql.startswith("SELECT") and table_clause in sql and not read_started.is_set():
            read_started.set()
            assert write_finished.wait(timeout=10), "Concurrent edit did not finish"
        return result

    api = APIClient()
    api.force_authenticate(reader)
    with ThreadPoolExecutor(max_workers=1) as pool:
        writer = pool.submit(commit_edit)
        with connection.execute_wrapper(after_first_statement):
            in_flight = api.get(path)
        writer.result(timeout=20)
    fresh = api.get(path)
    assert in_flight.status_code == fresh.status_code == 200
    before, after = (response.json()["data"][0] for response in (in_flight, fresh))
    if endpoint == "applicants":
        assert before["skills"] == ["old skill"]
        assert after["skills"] == ["new skill"]
    else:
        assert (before["title"], before["required_skills"]) == ("Old title", ["old skill"])
        assert (after["title"], after["required_skills"]) == ("New title", ["new skill"])
    if endpoint != "jobs":
        assert before["match_score"] == after["match_score"] == 100


def test_fp_emp_2_delete_missing_posting_returns_404(client, employer):
    assert signed_in(client, employer).delete(f"{JOBS}999999/").status_code == 404


# --- cross-cutting ------------------------------------------------------------


def test_employer_endpoints_require_login(client, employer):
    job = create_job(employer)

    assert client.get(JOBS).status_code == 401
    assert client.post(JOBS, {}, format="json").status_code == 401
    assert client.delete(f"{JOBS}{job.pk}/").status_code == 401


def test_candidate_cannot_use_employer_job_endpoints(client, candidate, employer):
    job = create_job(employer)
    client = signed_in(client, candidate)

    assert client.get(JOBS).status_code == 403
    assert client.post(JOBS, {"title": "X", "description": "Y"}, format="json").status_code == 403
    assert client.patch(f"{JOBS}{job.pk}/", {"title": "X"}, format="json").status_code == 403


def test_employer_writes_require_csrf(employer):
    client = APIClient(enforce_csrf_checks=True)
    client.force_login(employer)

    response = client.post(JOBS, {"title": "X", "description": "Y"}, format="json")

    assert response.status_code == 403
    assert error_code(response) == "csrf_failed"
    assert Job.objects.count() == 0


def test_skill_names_are_stored_as_bound_values(client, employer):
    """FP-SEC-2: SQL metacharacters stay data, not executable SQL."""
    payload = "'); DROP TABLE jobs_job; --"
    response = signed_in(client, employer).post(
        JOBS,
        {"title": "Injection", "description": "Check.", "required_skills": [payload]},
        format="json",
    )

    assert response.status_code == 201
    assert RequiredSkill.objects.get(job_id=response.json()["data"]["id"]).name == payload
    assert Job.objects.count() == 1
