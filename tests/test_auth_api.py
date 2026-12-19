# -*- coding: utf-8 -*-
"""iter-v4 T2：认证与账号管理接口契约测试（TDD 锁定后端既有实现）。

覆盖：
- 登录成功 / 密码错误 / 停用账号 / 登出后 token 失效；
- /api/auth/me 有效与无效；
- 修改自己密码：原密码错误、过短、与原密码相同、成功后旧会话与旧密码失效；
- /api/users：列表、创建（201 + 待改密）、重名/非法/过短、改角色、停用/启用、重置密码；
- 权限：非 admin 与无 token 调 /api/users 均返回 ok:false FORBIDDEN；
- 种子里 admin/admin 可用（首次登录需改密）。
"""
import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import create_app

ADMIN = ("admin", "admin")


@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / "auth.db"
    conn = db.init_db(db_path)
    conn.close()
    return TestClient(create_app(db_path=db_path))


def _login(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password})


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _admin_token(client):
    r = _login(client, *ADMIN)
    body = r.json()
    assert body.get("token"), body
    return body["token"]


def _create_user(client, token, username="engineer01", password="engineer123", role="engineer"):
    return client.post("/api/users", headers=_bearer(token), json={
        "username": username, "password": password, "role": role,
    })


# ---------------- 登录 / 登出 / me ----------------

def test_login_success_contract(client):
    r = _login(client, *ADMIN)
    assert r.status_code == 200
    body = r.json()
    assert body.get("ok") is not False
    assert isinstance(body["token"], str) and len(body["token"]) >= 32
    assert body["expires_at"]
    assert set(body["user"]) >= {"id", "username", "role"}
    assert body["user"]["username"] == "admin"
    assert body["user"]["role"] == "admin"


def test_login_wrong_password_returns_ok_false(client):
    r = _login(client, "admin", "wrong-password")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "INVALID_CREDENTIALS"
    assert "token" not in body


def test_login_unknown_user_returns_invalid_credentials(client):
    body = _login(client, "nobody", "whatever123").json()
    assert body["ok"] is False
    assert body["error"]["code"] == "INVALID_CREDENTIALS"


def test_login_disabled_user(client):
    token = _admin_token(client)
    created = _create_user(client, token).json()["user"]
    client.post(f"/api/users/{created['id']}/disable", headers=_bearer(token))
    body = _login(client, "engineer01", "engineer123").json()
    assert body["ok"] is False
    assert body["error"]["code"] == "USER_DISABLED"
    assert "token" not in body


def test_me_valid_and_invalid(client):
    token = _admin_token(client)
    ok = client.get("/api/auth/me", headers=_bearer(token)).json()
    assert ok["ok"] is True
    assert ok["user"]["username"] == "admin"
    assert ok["user"]["role"] == "admin"

    bad = client.get("/api/auth/me", headers=_bearer("not-a-real-token")).json()
    assert bad["ok"] is False
    assert bad["error"]["code"] == "NOT_AUTHORIZED"

    none = client.get("/api/auth/me").json()
    assert none["ok"] is False
    assert none["error"]["code"] == "NOT_AUTHORIZED"


def test_logout_revokes_token(client):
    token = _admin_token(client)
    assert client.post("/api/auth/logout", headers=_bearer(token)).json()["ok"] is True
    after = client.get("/api/auth/me", headers=_bearer(token)).json()
    assert after["ok"] is False
    assert after["error"]["code"] == "NOT_AUTHORIZED"


# ---------------- 修改自己的密码 ----------------

def test_change_password_validations(client):
    token = _admin_token(client)
    short = client.post("/api/auth/change-password", headers=_bearer(token), json={
        "old_password": "admin", "new_password": "short",
    }).json()
    assert short["ok"] is False and short["error"]["code"] == "PASSWORD_TOO_SHORT"

    none = client.post("/api/auth/change-password", json={
        "old_password": "admin", "new_password": "newpass1234",
    }).json()
    assert none["ok"] is False and none["error"]["code"] == "NOT_AUTHORIZED"


def test_change_password_wrong_old_and_same_and_success(client):
    admin_token = _admin_token(client)
    _create_user(client, admin_token, username="alice", password="alice1234", role="engineer")
    token = _login(client, "alice", "alice1234").json()["token"]

    wrong = client.post("/api/auth/change-password", headers=_bearer(token), json={
        "old_password": "bad-old-123", "new_password": "newpass1234",
    }).json()
    assert wrong["ok"] is False and wrong["error"]["code"] == "OLD_PASSWORD_WRONG"

    same = client.post("/api/auth/change-password", headers=_bearer(token), json={
        "old_password": "alice1234", "new_password": "alice1234",
    }).json()
    assert same["ok"] is False and same["error"]["code"] == "SAME_PASSWORD"

    ok = client.post("/api/auth/change-password", headers=_bearer(token), json={
        "old_password": "alice1234", "new_password": "newpass1234",
    }).json()
    assert ok["ok"] is True

    # 旧会话立即失效
    assert client.get("/api/auth/me", headers=_bearer(token)).json()["ok"] is False
    # 旧密码失效、新密码可登录
    assert _login(client, "alice", "alice1234").json()["ok"] is False
    new_login = _login(client, "alice", "newpass1234").json()
    assert new_login.get("token")
    # 改密后 must_change_password 清零
    users = client.get("/api/users", headers=_bearer(admin_token)).json()["users"]
    alice = next(u for u in users if u["username"] == "alice")
    assert alice["must_change_password"] is False


# ---------------- /api/users 管理员 CRUD ----------------

def test_list_users_contains_seed_admin(client):
    token = _admin_token(client)
    body = client.get("/api/users", headers=_bearer(token)).json()
    assert body["ok"] is True
    admin = next(u for u in body["users"] if u["username"] == "admin")
    assert admin["role"] == "admin"
    assert admin["status"] == "active"
    assert admin["must_change_password"] is True


def test_create_user_success_and_validation(client):
    token = _admin_token(client)
    r = _create_user(client, token)
    assert r.status_code == 201
    body = r.json()
    assert body["ok"] is True
    user = body["user"]
    assert user["username"] == "engineer01"
    assert user["role"] == "engineer"
    assert user["status"] == "active"
    assert user["must_change_password"] is True

    dup = _create_user(client, token).json()
    assert dup["ok"] is False and dup["error"]["code"] == "USERNAME_TAKEN"

    short = _create_user(client, token, username="ab", password="engineer123").json()
    assert short["ok"] is False and short["error"]["code"] == "USERNAME_TOO_SHORT"

    invalid = _create_user(client, token, username="bad name!", password="engineer123").json()
    assert invalid["ok"] is False and invalid["error"]["code"] == "USERNAME_INVALID"

    weak = _create_user(client, token, username="weakpwd", password="1234567").json()
    assert weak["ok"] is False and weak["error"]["code"] == "PASSWORD_TOO_SHORT"

    bad_role = _create_user(client, token, username="badrole", password="engineer123", role="root").json()
    assert bad_role["ok"] is False and bad_role["error"]["code"] == "ROLE_INVALID"


def test_update_role_and_invalid(client):
    token = _admin_token(client)
    user = _create_user(client, token).json()["user"]
    ok = client.patch(f"/api/users/{user['id']}", headers=_bearer(token), json={"role": "viewer"}).json()
    assert ok["ok"] is True and ok["user"]["role"] == "viewer"

    bad = client.patch(f"/api/users/{user['id']}", headers=_bearer(token), json={"role": "boss"}).json()
    assert bad["ok"] is False and bad["error"]["code"] == "ROLE_INVALID"

    missing = client.patch("/api/users/no-such-id", headers=_bearer(token), json={"role": "viewer"}).json()
    assert missing["ok"] is False and missing["error"]["code"] == "USER_NOT_FOUND"


def test_disable_enable_user(client):
    token = _admin_token(client)
    user = _create_user(client, token).json()["user"]
    user_token = _login(client, "engineer01", "engineer123").json()["token"]

    disabled = client.post(f"/api/users/{user['id']}/disable", headers=_bearer(token)).json()
    assert disabled["ok"] is True and disabled["user"]["status"] == "disabled"
    # 停用即吊销现有会话
    assert client.get("/api/auth/me", headers=_bearer(user_token)).json()["ok"] is False

    enabled = client.post(f"/api/users/{user['id']}/enable", headers=_bearer(token)).json()
    assert enabled["ok"] is True and enabled["user"]["status"] == "active"
    assert _login(client, "engineer01", "engineer123").json().get("token")


def test_reset_password(client):
    token = _admin_token(client)
    user = _create_user(client, token).json()["user"]
    user_token = _login(client, "engineer01", "engineer123").json()["token"]

    short = client.post(f"/api/users/{user['id']}/reset-password", headers=_bearer(token),
                        json={"new_password": "123"}).json()
    assert short["ok"] is False and short["error"]["code"] == "PASSWORD_TOO_SHORT"

    ok = client.post(f"/api/users/{user['id']}/reset-password", headers=_bearer(token),
                     json={"new_password": "resetpass123"}).json()
    assert ok["ok"] is True
    assert ok["user"]["must_change_password"] is True
    # 旧会话失效、旧密码不可登录、新密码可登录
    assert client.get("/api/auth/me", headers=_bearer(user_token)).json()["ok"] is False
    assert _login(client, "engineer01", "engineer123").json()["ok"] is False
    assert _login(client, "engineer01", "resetpass123").json().get("token")

    missing = client.post("/api/users/no-such-id/reset-password", headers=_bearer(token),
                          json={"new_password": "resetpass123"}).json()
    assert missing["ok"] is False and missing["error"]["code"] == "USER_NOT_FOUND"


# ---------------- 权限边界 ----------------

def test_non_admin_forbidden_on_all_user_endpoints(client):
    admin_token = _admin_token(client)
    user = _create_user(client, admin_token).json()["user"]
    user_token = _login(client, "engineer01", "engineer123").json()["token"]
    headers = _bearer(user_token)

    calls = [
        ("get", "/api/users", {}),
        ("post", "/api/users", {"json": {"username": "xuser", "password": "xuser1234", "role": "viewer"}}),
        ("patch", f"/api/users/{user['id']}", {"json": {"role": "admin"}}),
        ("post", f"/api/users/{user['id']}/disable", {}),
        ("post", f"/api/users/{user['id']}/enable", {}),
        ("post", f"/api/users/{user['id']}/reset-password", {"json": {"new_password": "abcdefgh"}}),
    ]
    for method, url, kw in calls:
        r = getattr(client, method)(url, headers=headers, **kw)
        body = r.json()
        assert body["ok"] is False, (method, url, body)
        assert body["error"]["code"] == "FORBIDDEN", (method, url, body)


def test_no_token_forbidden_on_users(client):
    body = client.get("/api/users").json()
    assert body["ok"] is False
    assert body["error"]["code"] == "FORBIDDEN"
    # 无 token 也不能创建账号
    r = client.post("/api/users", json={"username": "xuser", "password": "xuser1234", "role": "viewer"})
    assert r.json()["ok"] is False and r.json()["error"]["code"] == "FORBIDDEN"
