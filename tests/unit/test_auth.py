import json
from io import StringIO
from unittest.mock import PropertyMock, patch

import pytest
from django.contrib.auth import get_user_model
from django.contrib.sessions.middleware import SessionMiddleware
from django.core.management import call_command
from django.db import IntegrityError, OperationalError, connection, transaction
from django.test import RequestFactory
from rest_framework.renderers import JSONRenderer
from rest_framework.test import APIClient

from accounts.serializers import StrictSerializer

pytestmark = pytest.mark.django_db
User = get_user_model()
PASSWORD = "ReliablePass!4826"


@pytest.fixture
def client():
    return APIClient(enforce_csrf_checks=True)


def post(client, path, body=None):
    client.get("/api/auth/csrf/")
    token = client.cookies["csrftoken"].value
    return client.post(path, json.dumps(body or {}), content_type="application/json", HTTP_X_CSRFTOKEN=token)


def registration(**changes):
    return {"username": "alice", "email": "alice@example.test", "password": PASSWORD, "role": "Candidate", **changes}


def test_fp_auth_1_registration_and_session_lifecycle(client):
    response = post(client, "/api/auth/register/", registration())
    assert response.status_code == 201
    user = response.json()["data"]
    assert user["role"] == "Candidate" and user["display_name"] == "alice"
    assert client.cookies["sessionid"]["httponly"]
    assert client.get("/api/auth/me/").json()["data"] == user
    old_session = client.cookies["sessionid"].value
    assert post(client, "/api/auth/logout/").status_code == 200
    assert client.get("/api/auth/me/").status_code == 401
    replay = APIClient()
    replay.cookies["sessionid"] = old_session
    assert replay.get("/api/auth/me/").status_code == 401
    assert post(client, "/api/auth/login/", {"username": "ALICE", "password": PASSWORD}).status_code == 200


def test_registration_and_login_share_username_normalization(client):
    username = "Ａｌｉｃｅ"
    response = post(client, "/api/auth/register/", registration(username=username))
    assert response.status_code == 201
    account = response.json()["data"]
    assert account["username"] == "Alice"
    for spelling in (username, "alice"):
        assert post(client, "/api/auth/logout/").status_code == 200
        response = post(client, "/api/auth/login/", {"username": spelling, "password": PASSWORD})
        assert response.status_code == 200
        assert response.json()["data"]["id"] == account["id"]


@pytest.mark.parametrize("line_break", ["\n", "\r", "\r\n"], ids=["lf", "cr", "crlf"])
def test_registration_rejects_passwords_with_line_breaks(client, line_break):
    response = post(client, "/api/auth/register/", registration(password=f"Reliable{line_break}Pass!4826"))

    assert response.status_code == 400
    assert response.json()["error"]["fields"]["password"] == ["Password must not contain line breaks."]
    assert not User.objects.exists()
    assert client.get("/api/auth/me/").status_code == 401


def test_login_keeps_existing_passwords_literal(client):
    password = "Reliable\nPass!4826"
    user = User.objects.create_user(username="alice", email="alice@example.test", password=password, role="Candidate")
    credentials = {"username": user.username, "password": password}
    altered = {**credentials, "password": password.replace("\n", "")}

    assert post(client, "/api/auth/login/", altered).status_code == 401
    signed_in = post(client, "/api/auth/login/", credentials)
    assert signed_in.status_code == 200
    assert signed_in.json()["data"]["id"] == user.pk


@pytest.mark.parametrize(("field", "value"), [
    ("username", 13579), ("email", 1.5), ("password", 123456789.5), ("display_name", 123),
])
def test_registration_requires_json_strings(client, field, value):
    response = post(client, "/api/auth/register/", registration(**{field: value}))

    assert response.status_code == 400
    assert field in response.json()["error"]["fields"]
    assert not User.objects.exists()


@pytest.mark.parametrize("field", ["username", "password"])
def test_login_rejects_non_string_credentials_before_authentication(client, field):
    credentials = {"username": "alice", "password": PASSWORD, field: 123456789.5}
    with patch("accounts.views.authenticate", return_value=None) as authenticate:
        response = post(client, "/api/auth/login/", credentials)

    assert response.status_code == 400
    assert field in response.json()["error"]["fields"]
    authenticate.assert_not_called()


def test_invalid_decoded_session_key_is_discarded_before_lookup(settings):
    request = RequestFactory().get("/api/auth/me/")
    request.COOKIES[settings.SESSION_COOKIE_NAME] = f"invalid{chr(0)}session"
    middleware = SessionMiddleware(lambda request: None)

    with patch("django.contrib.sessions.backends.db.SessionStore._get_session_from_db", return_value=None) as lookup:
        middleware.process_request(request)
        assert request.session.get("_auth_user_id") is None
        assert request.session.session_key is None
        lookup.assert_not_called()


@pytest.mark.parametrize("path", ["/api/health/", "/api/auth/me/"])
def test_request_media_encoding_failures_return_parse_error(client, path):
    with patch("rest_framework.negotiation.order_by_precedence", side_effect=UnicodeError):
        response = client.get(path)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "parse_error"
    assert "no-store" in response.headers["Cache-Control"]


@pytest.mark.parametrize("path", ["/api/health/", "/api/auth/me/"])
def test_query_encoding_failures_return_parse_error(client, path):
    with patch("rest_framework.request.Request.query_params", new_callable=PropertyMock, side_effect=LookupError):
        response = client.get(path)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "parse_error"


def test_account_lookup_matches_lowercase_uniqueness_expression():
    user = User.objects.create_user(
        username="CaféExample", email="alice@example.test", password=PASSWORD, role="Candidate",
    )
    statements = []

    def record_lookup(execute, sql, params, many, context):
        statements.append(sql)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(record_lookup):
        assert User.objects.get_by_natural_key("caféexample").pk == user.pk

    assert len(statements) == 1
    assert statements[0].upper().count("LOWER(") == 2


@pytest.mark.parametrize("repeat, status", [(120, 201), (121, 400)])
def test_registration_validates_email_length_after_lowercasing(client, repeat, status):
    email = "İ" * repeat + "a@example.test"
    response = post(client, "/api/auth/register/", registration(email=email))
    assert response.status_code == status
    if status == 201:
        assert len(email.lower()) == 254
        assert response.json()["data"]["email"] == User.objects.get().email == email.lower()
    else:
        assert response.json()["error"]["code"] == "validation_error"
        assert "email" in response.json()["error"]["fields"]
        assert not User.objects.exists()


def test_unknown_field_validation_message_is_utf8_encodable():
    name = "field" + chr(0xD800)
    serializer = StrictSerializer(data={name: True})
    assert not serializer.is_valid()

    errors = json.loads(JSONRenderer().render(serializer.errors))
    assert errors == {"non_field_errors": [r"Unknown fields: field\ud800"]}


@pytest.mark.parametrize("username, normalized, fields", [
    pytest.param("u" * 100, "u" * 100, {}, id="at-display-limit"),
    pytest.param("u" * 101, "u" * 101, {}, id="omitted-display-name"),
    pytest.param("u" * 150, "u" * 150, {"display_name": ""}, id="empty-display-name"),
    pytest.param("\ufb00" * 60, "f" * 120, {"display_name": "  "}, id="normalized-username-and-blank-name"),
])
def test_registration_bounds_the_default_display_name(client, username, normalized, fields):
    response = post(client, "/api/auth/register/", registration(username=username, **fields))
    assert response.status_code == 201
    account = response.json()["data"]
    user = User.objects.get(pk=account["id"])
    assert account["username"] == user.username == normalized
    assert account["display_name"] == user.display_name == normalized[:100]
    assert post(client, "/api/auth/logout/").status_code == 200
    assert post(client, "/api/auth/login/", {"username": username, "password": PASSWORD}).status_code == 200


def test_registration_preserves_an_explicit_display_name_for_a_long_username(client):
    response = post(client, "/api/auth/register/", registration(username="u" * 150, display_name="Custom name"))
    assert response.status_code == 201
    assert response.json()["data"]["display_name"] == "Custom name"


@pytest.mark.parametrize("username", ["\ufb00" * 100, "ab\u037a"])
def test_registration_validates_normalized_username_before_saving(client, username):
    response = post(client, "/api/auth/register/", registration(username=username))
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert "username" in error["fields"]
    assert not User.objects.exists()


def test_session_and_private_api_responses_are_not_stored(client):
    csrf = client.get("/api/auth/csrf/")
    anonymous = client.get("/api/candidate/resume/")
    registered = post(client, "/api/auth/register/", registration())
    private_resume = client.get("/api/candidate/resume/")
    own_applications = client.get("/api/applications/")
    assert [response.status_code for response in (csrf, anonymous, registered, private_resume, own_applications)] == [200, 401, 201, 200, 200]
    for response in (csrf, anonymous, registered, private_resume, own_applications):
        assert "no-store" in response.headers.get("Cache-Control", "")


def test_optional_startup_seed_keeps_existing_demo_account_credentials():
    existing = User.objects.create_user(
        username="Candidate1", email="candidate1@example.test", password=PASSWORD,
        role="Candidate", display_name="Existing profile",
    )
    call_command("seed_auth_demo", missing_only=True, stdout=StringIO())
    existing.refresh_from_db()
    assert existing.display_name == "Existing profile"
    assert existing.check_password(PASSWORD)
    assert User.objects.filter(username__iexact="candidate1").count() == 1
    assert User.objects.get(username="candidate2").check_password("LocalDemo!2026")


@pytest.mark.parametrize("changes", [
    {"username": "ab"}, {"email": "invalid"}, {"role": "Admin"},
    pytest.param({"display_name": "x" * 101}, id="explicit-display-name-over-limit"),
    pytest.param({"role": "\ud800"}, id="unpaired-surrogate-role"),
    {"password": "12345678"}, {"password": "short"}, {"is_staff": True},
    {"username": ""}, {"role": ""},
])
def test_fp_auth_1_invalid_registration(client, changes):
    response = post(client, "/api/auth/register/", registration(**changes))
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"
    assert "fields" in response.json()["error"]
    assert User.objects.count() == 0


@pytest.mark.parametrize("role", ["Candidate", "Employer"])
def test_only_supported_roles_can_register(client, role):
    response = post(client, "/api/auth/register/", registration(role=role))
    assert response.status_code == 201 and response.json()["data"]["role"] == role


@pytest.mark.parametrize("changes", [
    {"username": "ALICE", "email": "other@example.test"},
    {"username": "ＡＬＩＣＥ", "email": "other@example.test"},
    {"username": "other", "email": "ALICE@EXAMPLE.TEST"},
])
def test_duplicate_account_is_rejected_case_insensitively(client, changes):
    assert post(client, "/api/auth/register/", registration()).status_code == 201
    response = post(client, "/api/auth/register/", registration(**changes))
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "account_conflict"
    assert User.objects.count() == 1


def test_fp_auth_2_salted_hash_and_password_verification(client):
    first = User.objects.create_user(username="alice", email="a@example.test", password=PASSWORD, role="Candidate")
    second = User.objects.create_user(username="bob", email="b@example.test", password=PASSWORD, role="Employer")
    assert first.password != PASSWORD and first.password != second.password
    assert first.password.startswith("pbkdf2_sha256$")
    assert first.check_password(PASSWORD) and not first.check_password("wrong")
    client.force_login(first)
    data = client.get("/api/auth/me/").json()["data"]
    assert set(data) == {"id", "username", "email", "display_name", "role"}
    assert PASSWORD not in str(data) and first.password not in str(data)


def test_fp_auth_3_authorization_and_missing_object(client):
    first = User.objects.create_user(username="alice", email="a@example.test", password=PASSWORD, role="Candidate")
    second = User.objects.create_user(username="bob", email="b@example.test", password=PASSWORD, role="Employer")
    path = f"/api/auth/users/{first.pk}/"
    assert client.get(path).status_code == 401
    client.force_login(first)
    assert client.get(path).status_code == 200
    with patch("common.permissions.get_object_or_404") as lookup:
        forbidden = client.get(f"/api/auth/users/{second.pk}/")
        lookup.assert_not_called()
    assert forbidden.status_code == 403 and forbidden.json()["error"]["code"] == "permission_denied"
    client.force_login(second)
    missing = client.get("/api/employer/company/")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("role,allowed,forbidden", [
    ("Candidate", "candidate", "employer"), ("Employer", "employer", "candidate"),
])
def test_role_permissions_are_enforced_by_server(client, role, allowed, forbidden):
    assert client.get(f"/api/{allowed}/session/").status_code == 401
    user = User.objects.create_user(username="alice", email="a@example.test", password=PASSWORD, role=role)
    client.force_login(user)
    assert client.get(f"/api/{allowed}/session/").status_code == 200
    assert client.get(f"/api/{forbidden}/session/").status_code == 403


@pytest.mark.parametrize("path", ["/api/auth/login/", "/api/auth/register/"])
def test_anonymous_auth_posts_require_csrf(client, path):
    response = client.post(path, registration(), format="json")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"
    assert User.objects.count() == 0


def test_logout_requires_csrf_for_authenticated_session(client):
    post(client, "/api/auth/register/", registration())
    response = client.post("/api/auth/logout/", {}, format="json")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"
    assert client.get("/api/auth/me/").status_code == 200


def test_login_rotates_session_and_csrf_and_rejects_wrong_credentials(client):
    User.objects.create_user(username="alice", email="a@example.test", password=PASSWORD, role="Candidate")
    client.get("/api/auth/csrf/")
    old_csrf = client.cookies["csrftoken"].value
    bad = post(client, "/api/auth/login/", {"username": "alice", "password": "wrong"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "invalid_credentials"
    assert post(client, "/api/auth/login/", {"username": "alice", "password": PASSWORD}).status_code == 200
    assert client.cookies["csrftoken"].value != old_csrf


def test_database_rejects_invalid_role_and_case_duplicate():
    User.objects.create_user(username="alice", email="a@example.test", password=PASSWORD, role="Candidate")
    for values in [dict(username="ALICE", email="b@example.test", role="Candidate"), dict(username="bob", email="b@example.test", role="Admin")]:
        with pytest.raises(IntegrityError), transaction.atomic():
            User.objects.create_user(password=PASSWORD, **values)


def test_sql_metacharacters_remain_bound_values():
    payload = "' OR 1=1 --"
    observed = []

    def inspect(execute, sql, params, many, context):
        observed.append((sql, params))
        return execute(sql, params, many, context)

    with connection.execute_wrapper(inspect), pytest.raises(User.DoesNotExist):
        User.objects.get_by_natural_key(payload)
    assert observed
    assert all(payload not in sql for sql, _ in observed)
    assert any(payload in params for _, params in observed if params)


def test_invalid_json_and_unknown_api_paths_use_error_contract(client):
    client.get("/api/auth/csrf/")
    response = client.post("/api/auth/login/", '{"broken":', content_type="application/json", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)
    assert response.status_code == 400 and response.json()["error"]["code"] == "parse_error"
    for path in ["/api/missing/", "/api/auth/me"]:
        response = client.get(path)
        assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize("path", ["/api/health/", "/api/applications/"])
def test_query_field_limit_uses_client_error_contract(client, settings, path):
    assert post(client, "/api/auth/register/", registration()).status_code == 201
    settings.DATA_UPLOAD_MAX_NUMBER_FIELDS = 1

    assert client.get(path).status_code == 200
    response = client.get(path, {"first": "one", "second": "two"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize("path", ["/api/auth/register/", "/api/auth/login/"])
def test_json_decoder_recursion_error_uses_parse_error_contract(client, path):
    client.get("/api/auth/csrf/")
    token = client.cookies["csrftoken"].value
    with (
        patch("rest_framework.utils.json.load", side_effect=RecursionError),
        patch("rest_framework.utils.json.loads", side_effect=RecursionError),
    ):
        response = client.post(path, "{}", content_type="application/json", HTTP_X_CSRFTOKEN=token)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "parse_error"


def test_json_charset_accepts_text_codecs_only(client):
    client.get("/api/auth/csrf/")
    token = client.cookies["csrftoken"].value
    invalid = client.post(
        "/api/auth/register/", "e30=", content_type="application/json; charset=base64",
        HTTP_X_CSRFTOKEN=token,
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "parse_error"

    valid = client.post(
        "/api/auth/register/", json.dumps(registration()).encode("utf-16"),
        content_type="application/json; charset=utf-16", HTTP_X_CSRFTOKEN=token,
    )
    assert valid.status_code == 201


def test_health_probes_database_and_hides_connection_errors(client):
    assert client.get("/api/health/").json()["data"]["status"] == "ok"
    with patch("common.views.connection.cursor", side_effect=OperationalError("private connection details")):
        response = client.get("/api/health/")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "database_unavailable"
    assert "private" not in str(response.json())


def test_demo_seed_is_idempotent_and_has_only_demo_accounts():
    for _ in range(2):
        call_command("seed_auth_demo", stdout=StringIO())
    assert User.objects.count() == 4
    assert set(User.objects.values_list("role", flat=True)) == {"Candidate", "Employer"}
    assert all(user.check_password("LocalDemo!2026") for user in User.objects.all())
