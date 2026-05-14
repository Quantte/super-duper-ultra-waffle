from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.security import hash_token, verify_password
from app.db.session import get_db
from app.models.auth import AccessToken, PasswordResetToken
from app.models.user import User


def _register_and_login(client: TestClient, email: str, password: str = "password123") -> str:
    response = client.post("/auth/register", json={"email": email, "password": password})
    assert response.status_code == 201
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_secret_lifecycle_history_and_commits(client: TestClient) -> None:
    token = _register_and_login(client, "admin@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    response = client.post(
        "/projects",
        json={"name": "My App", "slug": "my-app", "description": None},
        headers=headers,
    )
    assert response.status_code == 201
    assert response.json()["role"] == "owner"

    response = client.post(
        "/projects/my-app/environments",
        json={"name": "Production", "slug": "prod"},
        headers=headers,
    )
    assert response.status_code == 201

    response = client.put(
        "/projects/my-app/environments/prod/secrets",
        json={"key": "DATABASE_URL", "value": "postgres://one", "message": "initial db"},
        headers=headers,
    )
    assert response.status_code == 201
    assert response.json()["version"] == 1

    response = client.put(
        "/projects/my-app/environments/prod/secrets",
        json={"key": "DATABASE_URL", "value": "postgres://two", "message": "rotate db"},
        headers=headers,
    )
    assert response.status_code == 201
    assert response.json()["version"] == 2

    response = client.get("/projects/my-app/environments/prod/secrets", headers=headers)
    assert response.status_code == 200
    assert response.json()[0]["value"] == "postgres://two"

    response = client.get(
        "/projects/my-app/environments/prod/secrets/DATABASE_URL/history", headers=headers
    )
    assert response.status_code == 200
    history = response.json()
    assert [row["version"] for row in history] == [2, 1]
    assert history[0]["value"] == "postgres://two"
    assert history[1]["value"] == "postgres://one"

    response = client.get("/projects/my-app/commits?env=prod", headers=headers)
    assert response.status_code == 200
    commits = response.json()
    assert [commit["message"] for commit in commits] == ["rotate db", "initial db"]
    assert commits[0]["changed_keys"] == ["DATABASE_URL"]
    assert len(commits[0]["short_id"]) == 8

    response = client.get(f"/projects/my-app/commits/{commits[0]['id']}", headers=headers)
    assert response.status_code == 200
    detail = response.json()
    assert detail["short_id"] == commits[0]["short_id"]
    assert detail["changes"][0]["key"] == "DATABASE_URL"
    assert detail["changes"][0]["before_value"] == "postgres://one"
    assert detail["changes"][0]["after_value"] == "postgres://two"

    response = client.post(f"/projects/my-app/commits/{commits[0]['id']}/revert", headers=headers)
    assert response.status_code == 200
    assert response.json()["message"].startswith(f"revert {commits[0]['short_id']}")

    response = client.get("/projects/my-app/environments/prod/secrets", headers=headers)
    assert response.status_code == 200
    assert response.json()[0]["value"] == "postgres://one"


def test_project_and_environment_accept_single_character_slugs(client: TestClient) -> None:
    token = _register_and_login(client, "short-slug@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    response = client.post(
        "/projects",
        json={"name": "X", "slug": "x", "description": None},
        headers=headers,
    )
    assert response.status_code == 201

    response = client.post(
        "/projects/x/environments",
        json={"name": "Q", "slug": "q"},
        headers=headers,
    )
    assert response.status_code == 201


def test_project_repos_scope_environments_and_secrets(client: TestClient) -> None:
    token = _register_and_login(client, "repos@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    response = client.post(
        "/projects",
        json={"name": "Repo App", "slug": "repo-app", "description": None},
        headers=headers,
    )
    assert response.status_code == 201

    response = client.get("/projects/repo-app/repos", headers=headers)
    assert response.status_code == 200
    assert response.json()[0]["slug"] == "default"

    for name, slug in (("Backend", "backend"), ("Frontend", "frontend")):
        response = client.post(
            "/projects/repo-app/repos",
            json={"name": name, "slug": slug},
            headers=headers,
        )
        assert response.status_code == 201

        response = client.post(
            f"/projects/repo-app/repos/{slug}/environments",
            json={"name": "Production", "slug": "prod"},
            headers=headers,
        )
        assert response.status_code == 201
        assert response.json()["repo_slug"] == slug

    response = client.put(
        "/projects/repo-app/repos/backend/environments/prod/secrets",
        json={"key": "API_URL", "value": "https://api.example.com"},
        headers=headers,
    )
    assert response.status_code == 201

    response = client.put(
        "/projects/repo-app/repos/frontend/environments/prod/secrets",
        json={"key": "API_URL", "value": "https://web.example.com"},
        headers=headers,
    )
    assert response.status_code == 201

    response = client.get(
        "/projects/repo-app/repos/backend/environments/prod/secrets",
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()[0]["value"] == "https://api.example.com"

    response = client.get(
        "/projects/repo-app/repos/frontend/environments/prod/secrets",
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()[0]["value"] == "https://web.example.com"


def test_owner_can_delete_project(client: TestClient) -> None:
    token = _register_and_login(client, "delete-project@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    client.post(
        "/projects",
        json={"name": "Delete Me", "slug": "delete-me", "description": None},
        headers=headers,
    )
    response = client.request("DELETE", "/projects/delete-me", headers=headers)
    assert response.status_code == 204

    response = client.get("/projects", headers=headers)
    assert response.status_code == 200
    assert all(project["slug"] != "delete-me" for project in response.json())


def test_admin_cannot_delete_project(client: TestClient) -> None:
    owner_token = _register_and_login(client, "delete-owner@example.com")
    admin_token = _register_and_login(client, "delete-admin@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    client.post(
        "/projects",
        json={"name": "Protected Project", "slug": "protected-project", "description": None},
        headers=owner_headers,
    )
    client.put(
        "/projects/protected-project/members",
        json={"email": "delete-admin@example.com", "role": "admin"},
        headers=owner_headers,
    )

    response = client.request("DELETE", "/projects/protected-project", headers=admin_headers)
    assert response.status_code == 403


def test_admin_can_delete_environment(client: TestClient) -> None:
    owner_token = _register_and_login(client, "env-owner@example.com")
    admin_token = _register_and_login(client, "env-admin@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    client.post(
        "/projects",
        json={"name": "Env Delete", "slug": "env-delete", "description": None},
        headers=owner_headers,
    )
    client.post(
        "/projects/env-delete/environments",
        json={"name": "Dev", "slug": "dev"},
        headers=owner_headers,
    )
    client.put(
        "/projects/env-delete/members",
        json={"email": "env-admin@example.com", "role": "admin"},
        headers=owner_headers,
    )

    response = client.request(
        "DELETE", "/projects/env-delete/environments/dev", headers=admin_headers
    )
    assert response.status_code == 204

    response = client.get("/projects/env-delete/environments", headers=owner_headers)
    assert response.status_code == 200
    assert response.json() == []


def test_account_email_and_password_updates(client: TestClient) -> None:
    token = _register_and_login(client, "settings@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    response = client.patch(
        "/auth/me/profile",
        json={"username": "Fadey", "first_name": "Fadey", "last_name": "Dev"},
        headers=headers,
    )
    assert response.status_code == 200
    profile = response.json()
    assert profile["username"] == "fadey"
    assert profile["first_name"] == "Fadey"
    assert profile["last_name"] == "Dev"

    response = client.patch(
        "/auth/me/email",
        json={"email": "settings-new@example.com", "password": "password123"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["email"] == "settings-new@example.com"

    response = client.patch(
        "/auth/me/password",
        json={"current_password": "password123", "new_password": "newpassword123"},
        headers=headers,
    )
    assert response.status_code == 204

    response = client.post(
        "/auth/login",
        json={"email": "settings-new@example.com", "password": "newpassword123"},
    )
    assert response.status_code == 200


def test_username_must_be_unique(client: TestClient) -> None:
    first_token = _register_and_login(client, "username-one@example.com")
    second_token = _register_and_login(client, "username-two@example.com")

    response = client.patch(
        "/auth/me/profile",
        json={"username": "shared", "first_name": None, "last_name": None},
        headers={"Authorization": f"Bearer {first_token}"},
    )
    assert response.status_code == 200

    response = client.patch(
        "/auth/me/profile",
        json={"username": "shared", "first_name": None, "last_name": None},
        headers={"Authorization": f"Bearer {second_token}"},
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Username already taken"


def test_account_settings_require_current_password(client: TestClient) -> None:
    token = _register_and_login(client, "settings-guard@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    response = client.patch(
        "/auth/me/email",
        json={"email": "settings-guard-new@example.com", "password": "wrong-password"},
        headers=headers,
    )
    assert response.status_code == 401

    response = client.patch(
        "/auth/me/password",
        json={"current_password": "wrong-password", "new_password": "newpassword123"},
        headers=headers,
    )
    assert response.status_code == 401


def test_password_reset_email_flow_changes_password_and_revokes_sessions(
    client: TestClient,
) -> None:
    token = _register_and_login(client, "reset@example.com")

    response = client.post("/auth/password-reset", json={"email": "reset@example.com"})
    assert response.status_code == 204

    db = next(client.app.dependency_overrides[get_db]())
    try:
        user = db.scalar(select(User).where(User.email == "reset@example.com"))
        assert user is not None
        reset_token = db.scalar(
            select(PasswordResetToken).where(PasswordResetToken.user_id == user.id)
        )
        assert reset_token is not None
        plain_token = "not-the-real-token"
        reset_token.token_hash = hash_token(plain_token)
        db.commit()
    finally:
        db.close()

    response = client.post(
        "/auth/password-reset/confirm",
        json={"token": plain_token, "new_password": "newpassword123"},
    )
    assert response.status_code == 204

    db = next(client.app.dependency_overrides[get_db]())
    try:
        user = db.scalar(select(User).where(User.email == "reset@example.com"))
        assert user is not None
        assert verify_password("newpassword123", user.password_hash)
        old_session = db.scalar(select(AccessToken).where(AccessToken.token_hash.is_not(None)))
        assert old_session is not None
        assert old_session.revoked_at is not None
    finally:
        db.close()

    response = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 401

    response = client.post(
        "/auth/login",
        json={"email": "reset@example.com", "password": "newpassword123"},
    )
    assert response.status_code == 200

    response = client.post(
        "/auth/password-reset/confirm",
        json={"token": plain_token, "new_password": "anotherpassword123"},
    )
    assert response.status_code == 400


def test_personal_tokens_can_be_created_listed_and_revoked(client: TestClient) -> None:
    token = _register_and_login(client, "tokens@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    response = client.post(
        "/auth/tokens",
        json={"name": "Laptop CLI", "expires_in_days": 30},
        headers=headers,
    )
    assert response.status_code == 201
    created = response.json()
    assert created["name"] == "Laptop CLI"
    assert created["token"]

    response = client.get("/auth/tokens", headers=headers)
    assert response.status_code == 200
    rows = response.json()
    assert rows[0]["id"] == created["id"]
    assert rows[0]["revoked_at"] is None

    response = client.get("/auth/me", headers={"Authorization": f"Bearer {created['token']}"})
    assert response.status_code == 200
    assert response.json()["email"] == "tokens@example.com"

    response = client.request("DELETE", f"/auth/tokens/{created['id']}", headers=headers)
    assert response.status_code == 204

    response = client.get("/auth/me", headers={"Authorization": f"Bearer {created['token']}"})
    assert response.status_code == 401


def test_bulk_secret_import_creates_one_commit_with_multiple_keys(client: TestClient) -> None:
    token = _register_and_login(client, "bulk@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    client.post(
        "/projects",
        json={"name": "Bulk", "slug": "bulk", "description": None},
        headers=headers,
    )
    client.post(
        "/projects/bulk/environments",
        json={"name": "Dev", "slug": "dev"},
        headers=headers,
    )

    response = client.put(
        "/projects/bulk/environments/dev/secrets/bulk",
        json={
            "message": "import dotenv",
            "secrets": [
                {"key": "API_KEY", "value": "one"},
                {"key": "DATABASE_URL", "value": "postgres://db"},
            ],
        },
        headers=headers,
    )
    assert response.status_code == 201
    assert {row["key"] for row in response.json()} == {"API_KEY", "DATABASE_URL"}

    response = client.get("/projects/bulk/commits?env=dev", headers=headers)
    assert response.status_code == 200
    commits = response.json()
    assert commits[0]["message"] == "import dotenv"
    assert commits[0]["changed_keys"] == ["API_KEY", "DATABASE_URL"]


def test_import_preview_required_keys_compare_and_audit(client: TestClient) -> None:
    token = _register_and_login(client, "ops@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    client.post(
        "/projects",
        json={"name": "Ops", "slug": "ops", "description": None},
        headers=headers,
    )
    client.post(
        "/projects/ops/environments",
        json={"name": "Dev", "slug": "dev"},
        headers=headers,
    )
    client.post(
        "/projects/ops/environments",
        json={"name": "Prod", "slug": "prod"},
        headers=headers,
    )
    client.put(
        "/projects/ops/environments/dev/secrets",
        json={"key": "DATABASE_URL", "value": "postgres://dev"},
        headers=headers,
    )
    client.put(
        "/projects/ops/environments/prod/secrets",
        json={"key": "DATABASE_URL", "value": "postgres://prod"},
        headers=headers,
    )

    response = client.put(
        "/projects/ops/required-secrets",
        json={"key": "DATABASE_URL", "description": "database connection"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["key"] == "DATABASE_URL"

    response = client.post(
        "/projects/ops/environments/dev/secrets/import-preview",
        json={
            "secrets": [
                {"key": "DATABASE_URL", "value": "postgres://dev"},
                {"key": "API_KEY", "value": "x"},
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200
    preview = response.json()
    assert preview["new_count"] == 1
    assert preview["unchanged_count"] == 1

    response = client.get("/projects/ops/environments/dev/compare/prod", headers=headers)
    assert response.status_code == 200
    compare = response.json()
    database_row = next(row for row in compare["rows"] if row["key"] == "DATABASE_URL")
    assert database_row["status"] == "different"
    assert database_row["required"] is True

    response = client.get("/projects/ops/audit", headers=headers)
    assert response.status_code == 200
    actions = {event["action"] for event in response.json()}
    assert {
        "project.create",
        "environment.create",
        "secret.upsert",
        "required_secret.create",
    } <= actions


def test_environment_sync_promotes_changed_secrets_to_target(client: TestClient) -> None:
    token = _register_and_login(client, "sync@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    client.post(
        "/projects",
        json={"name": "Sync", "slug": "sync", "description": None},
        headers=headers,
    )
    client.post(
        "/projects/sync/environments",
        json={"name": "Dev", "slug": "dev"},
        headers=headers,
    )
    client.post(
        "/projects/sync/environments",
        json={"name": "Prod", "slug": "prod"},
        headers=headers,
    )
    client.put(
        "/projects/sync/environments/dev/secrets/bulk",
        json={
            "message": "seed dev",
            "secrets": [
                {"key": "API_KEY", "value": "dev-key"},
                {"key": "DATABASE_URL", "value": "postgres://dev"},
            ],
        },
        headers=headers,
    )
    client.put(
        "/projects/sync/environments/prod/secrets",
        json={"key": "DATABASE_URL", "value": "postgres://old-prod"},
        headers=headers,
    )

    response = client.post(
        "/projects/sync/environments/dev/sync/prod",
        json={"mode": "changed", "message": "promote dev"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["environment"] == "prod"
    assert response.json()["message"] == "promote dev"
    assert set(response.json()["changed_keys"]) == {"API_KEY", "DATABASE_URL"}

    response = client.get("/projects/sync/environments/prod/secrets", headers=headers)
    assert response.status_code == 200
    values = {row["key"]: row["value"] for row in response.json()}
    assert values == {"API_KEY": "dev-key", "DATABASE_URL": "postgres://dev"}

    response = client.get("/projects/sync/environments/dev/compare/prod", headers=headers)
    assert response.status_code == 200
    assert {row["status"] for row in response.json()["rows"]} == {"same"}

    response = client.post(
        "/projects/sync/environments/dev/sync/prod",
        json={"mode": "changed"},
        headers=headers,
    )
    assert response.status_code == 409
    assert response.json()["detail"] == "Nothing to sync"


def test_admin_can_remove_project_member(client: TestClient) -> None:
    owner_token = _register_and_login(client, "member-owner@example.com")
    member_token = _register_and_login(client, "member-remove@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    client.post(
        "/projects",
        json={"name": "Members", "slug": "members", "description": None},
        headers=owner_headers,
    )
    response = client.get("/auth/me", headers={"Authorization": f"Bearer {member_token}"})
    member = response.json()
    response = client.put(
        "/projects/members/members",
        json={"email": "member-remove@example.com", "role": "viewer"},
        headers=owner_headers,
    )
    assert response.status_code == 200

    response = client.request(
        "DELETE",
        "/projects/members/members",
        json={"user_id": member["id"], "email": member["email"]},
        headers=owner_headers,
    )
    assert response.status_code == 200

    response = client.get("/projects/members/members", headers=owner_headers)
    assert response.status_code == 200
    assert all(row["user_id"] != member["id"] for row in response.json())


def test_project_invitation_can_be_created_accepted_and_revoked(client: TestClient) -> None:
    owner_token = _register_and_login(client, "invite-owner@example.com")
    teammate_token = _register_and_login(client, "invite-teammate@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    teammate_headers = {"Authorization": f"Bearer {teammate_token}"}

    client.post(
        "/projects",
        json={"name": "Invites", "slug": "invites", "description": None},
        headers=owner_headers,
    )

    response = client.post(
        "/projects/invites/invitations",
        json={"email": "invite-teammate@example.com", "role": "developer"},
        headers=owner_headers,
    )
    assert response.status_code == 201
    invite = response.json()
    assert invite["token"]

    response = client.get("/projects/invites/invitations", headers=owner_headers)
    assert response.status_code == 200
    assert response.json()[0]["email"] == "invite-teammate@example.com"

    response = client.post(
        f"/projects/invitations/{invite['token']}/accept",
        headers=teammate_headers,
    )
    assert response.status_code == 200
    assert response.json()["slug"] == "invites"
    assert response.json()["role"] == "developer"

    response = client.get("/projects", headers=teammate_headers)
    assert response.status_code == 200
    assert any(project["slug"] == "invites" for project in response.json())

    response = client.post(
        "/projects/invites/invitations",
        json={"email": "external@example.com", "role": "viewer"},
        headers=owner_headers,
    )
    assert response.status_code == 201
    external_invite = response.json()

    response = client.request(
        "DELETE",
        f"/projects/invites/invitations/{external_invite['id']}",
        headers=owner_headers,
    )
    assert response.status_code == 204

    response = client.post(
        f"/projects/invitations/{external_invite['token']}/accept",
        headers=teammate_headers,
    )
    assert response.status_code == 404


def test_admin_cannot_remove_or_change_owner(client: TestClient) -> None:
    owner_token = _register_and_login(client, "protected-owner@example.com")
    admin_token = _register_and_login(client, "project-admin@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}

    client.post(
        "/projects",
        json={"name": "Protected", "slug": "protected", "description": None},
        headers=owner_headers,
    )
    owner = client.get("/auth/me", headers=owner_headers).json()
    response = client.put(
        "/projects/protected/members",
        json={"email": "project-admin@example.com", "role": "admin"},
        headers=owner_headers,
    )
    assert response.status_code == 200

    response = client.request(
        "DELETE",
        "/projects/protected/members",
        json={"user_id": owner["id"], "email": owner["email"]},
        headers=admin_headers,
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "Admins cannot remove owners"

    response = client.put(
        "/projects/protected/members",
        json={"email": "protected-owner@example.com", "role": "viewer"},
        headers=admin_headers,
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "Admins cannot change owners"


def test_guest_cannot_read_secret_values(client: TestClient) -> None:
    owner_token = _register_and_login(client, "owner@example.com")
    guest_token = _register_and_login(client, "guest@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    guest_headers = {"Authorization": f"Bearer {guest_token}"}

    client.post(
        "/projects", json={"name": "API", "slug": "api", "description": None}, headers=owner_headers
    )
    client.post(
        "/projects/api/environments",
        json={"name": "Development", "slug": "dev"},
        headers=owner_headers,
    )
    client.put(
        "/projects/api/environments/dev/secrets",
        json={"key": "API_KEY", "value": "secret"},
        headers=owner_headers,
    )
    response = client.put(
        "/projects/api/members",
        json={"email": "guest@example.com", "role": "guest"},
        headers=owner_headers,
    )
    assert response.status_code == 200

    response = client.get("/projects/api/environments", headers=guest_headers)
    assert response.status_code == 200

    response = client.get("/projects/api/environments/dev/secrets", headers=guest_headers)
    assert response.status_code == 403
