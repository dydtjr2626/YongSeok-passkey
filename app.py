"""과제 8: 소개 페이지 + 패스키(WebAuthn) 비공개 영역.

직접 구현: 챌린지 발급/만료/1회 사용, 세션, 비공개 자료 접근 제한, 감사 기록.
라이브러리(py_webauthn): 등록 옵션 생성, 서명/attestation 검증.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from base64 import urlsafe_b64decode
from pathlib import Path

import segno
from flask import Flask, g, jsonify, make_response, request, send_from_directory
from webauthn import (
    base64url_to_bytes,
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorTransport,
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

import sample_data

BASE = Path(__file__).resolve().parent

# ---- 설정 (환경변수) -------------------------------------------------------
RP_ID = os.environ.get("RP_ID", "localhost")
ORIGIN = os.environ.get("ORIGIN", "http://localhost:5000").rstrip("/")
# 소유자(관리자) 계정 이름. 이 이름으로 가장 먼저 가입한 계정이 관리자가 된다.
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "김용석")
RP_NAME = os.environ.get("RP_NAME", "김용석 소개 페이지")
DB_PATH = os.environ.get("DB_PATH", str(BASE / "data" / "app.db"))
# Cloudflare Tunnel 뒤에서 실제 접속자 IP를 CF-Connecting-IP로 받으려면 1
TRUST_CF_IP = os.environ.get("TRUST_CF_IP", "0") == "1"
TRUST_XFF = os.environ.get("TRUST_XFF", "0") == "1"

CHALLENGE_TTL = 5 * 60
REAUTH_TTL = 60  # 다시 확인한 뒤, 중요한 동작을 하지 않고 이 시간(초)이 지나면 다시 확인한다. 동작할 때마다 새로 1분이 된다.
PASSKEY_FRESH = 5 * 60  # QR 확인을 승인하는 핸드폰은 최근 이 시간 안에 패스키로 확인한 상태여야 한다
SESSION_TTL = 8 * 60 * 60
COOKIE_NAME = "session"
USERNAME_RE = re.compile(r"^[A-Za-z0-9가-힣_.-]{2,20}$")

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024


# ---- DB --------------------------------------------------------------------
def db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript((BASE / "schema.sql").read_text(encoding="utf-8"))
    # 이전 버전의 DB에는 role/approved 열이 없다.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    if "role" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
    if "approved" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN approved INTEGER NOT NULL DEFAULT 0")
    if "blocked_until" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN blocked_until INTEGER")
    if "block_reason" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN block_reason TEXT")
    ccols = {r[1] for r in conn.execute("PRAGMA table_info(challenges)")}
    if "invite_id" not in ccols:
        conn.execute("ALTER TABLE challenges ADD COLUMN invite_id INTEGER")
    qcols = {r[1] for r in conn.execute("PRAGMA table_info(qr_requests)")}
    if "purpose" not in qcols:
        conn.execute("ALTER TABLE qr_requests ADD COLUMN purpose TEXT NOT NULL DEFAULT 'login'")
    if "session_hash" not in qcols:
        conn.execute("ALTER TABLE qr_requests ADD COLUMN session_hash TEXT")
    scols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
    if "passkey_at" not in scols:
        conn.execute("ALTER TABLE sessions ADD COLUMN passkey_at INTEGER NOT NULL DEFAULT 0")
    if "via_qr" not in scols:
        conn.execute("ALTER TABLE sessions ADD COLUMN via_qr INTEGER NOT NULL DEFAULT 0")
    if "reauth_until" not in scols:
        conn.execute("ALTER TABLE sessions ADD COLUMN reauth_until INTEGER NOT NULL DEFAULT 0")
    # 소유자 이름의 계정이 이미 있고 관리자가 아직 없으면 관리자로 지정한다.
    if not conn.execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone():
        conn.execute("UPDATE users SET role = 'admin', approved = 1 WHERE username = ?", (ADMIN_USERNAME,))
    conn.commit()
    conn.close()


# ---- 보조 함수 -------------------------------------------------------------
def now() -> int:
    return int(time.time())


def sha256_hex(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def client_ip() -> str:
    if TRUST_CF_IP and request.headers.get("CF-Connecting-IP"):
        return request.headers["CF-Connecting-IP"]
    # 호스팅 서비스의 프록시 하나가 X-Forwarded-For 끝에 접속자 IP를 붙인다고 가정할 때만 쓴다.
    # (왼쪽 값은 접속자가 마음대로 적을 수 있어 쓰지 않는다.) 실제 동작은 배포 후 기록으로 확인해야 한다.
    if TRUST_XFF and request.headers.get("X-Forwarded-For"):
        return request.headers["X-Forwarded-For"].split(",")[-1].strip()
    return request.remote_addr or ""


SENSITIVE = {
    "signature", "clientdatajson", "attestationobject", "authenticatordata",
    "token", "session", "cookie", "challenge", "publickey", "userhandle",
}


def redact(obj):
    """감사 기록에 남길 요청 요약에서 토큰과 서명 값을 가린다."""
    if isinstance(obj, dict):
        return {
            k: ("[가림]" if k.lower() in SENSITIVE else redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [redact(v) for v in obj]
    if isinstance(obj, str) and len(obj) > 80:
        return obj[:12] + "...[가림]"
    return obj


WEBVIEW_RE = re.compile(r"; wv\)|KAKAOTALK|NAVER\(|Instagram|FBAN|FBAV|Line/", re.I)


def is_webview(ua: str) -> bool:
    return bool(WEBVIEW_RE.search(ua or ""))


def audit(event, success, user_id=None, username=None, device_type=None,
          backed_up=None, detail=None):
    ua = (request.headers.get("User-Agent") or "")[:300]
    if not success and event in ("register_verify", "login_verify"):
        # 앱 안의 브라우저에서 실패한 것인지 나중에 구분할 수 있게 남긴다.
        detail = dict(detail or {})
        detail["webview"] = is_webview(ua)
    db().execute(
        "INSERT INTO audit_log (ts, event, success, user_id, username, ip, user_agent,"
        " device_type, backed_up, detail) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            now(), event, 1 if success else 0, user_id, username, client_ip(),
            (request.headers.get("User-Agent") or "")[:300], device_type,
            None if backed_up is None else int(backed_up),
            json.dumps(redact(detail), ensure_ascii=False) if detail is not None else None,
        ),
    )
    db().commit()


def current_user():
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    row = db().execute(
        "SELECT u.id, u.username, u.role, u.approved, u.blocked_until, u.block_reason, s.reauth_until, s.passkey_at, s.via_qr FROM sessions s JOIN users u ON u.id = s.user_id"
        " WHERE s.token_hash = ? AND s.expires_at > ?",
        (sha256_hex(token), now()),
    ).fetchone()
    return row


def issue_session(resp, user_id, reauth=False, via_qr=False):
    """reauth=True: 방금 이 기기에서 패스키로 확인했으므로 민감한 동작을 바로 할 수 있다."""
    token = secrets.token_urlsafe(32)
    db().execute(
        "INSERT INTO sessions (token_hash, user_id, expires_at, reauth_until, passkey_at, via_qr) VALUES (?,?,?,?,?,?)",
        (sha256_hex(token), user_id, now() + SESSION_TTL, now() + REAUTH_TTL if reauth else 0,
         now() if reauth else 0, 1 if via_qr else 0),
    )
    resp.set_cookie(
        COOKIE_NAME, token, max_age=SESSION_TTL, httponly=True,
        secure=ORIGIN.startswith("https://"), samesite="Lax", path="/",
    )


def new_challenge(purpose, user_id=None, pending_username=None, pending_handle=None, invite_id=None) -> bytes:
    conn = db()
    conn.execute("DELETE FROM challenges WHERE expires_at < ?", (now() - 3600,))
    raw = secrets.token_bytes(32)
    conn.execute(
        "INSERT INTO challenges (purpose, challenge, user_id, pending_username,"
        " pending_user_handle, expires_at, invite_id) VALUES (?,?,?,?,?,?,?)",
        (purpose, bytes_to_base64url(raw), user_id, pending_username,
         pending_handle, now() + CHALLENGE_TTL, invite_id),
    )
    conn.commit()
    return raw


def consume_challenge(purpose, challenge_b64):
    """한 번만 쓸 수 있다. 만료됐거나 이미 썼거나 목적이 다르면 None."""
    conn = db()
    cur = conn.execute(
        "UPDATE challenges SET used = 1 WHERE challenge = ? AND purpose = ?"
        " AND used = 0 AND expires_at > ?",
        (challenge_b64, purpose, now()),
    )
    conn.commit()
    if cur.rowcount != 1:
        return None
    return conn.execute("SELECT * FROM challenges WHERE challenge = ?", (challenge_b64,)).fetchone()


def json_body():
    if not request.is_json:
        return None
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def fail(msg, status):
    return jsonify({"ok": False, "error": msg}), status


def reauth_error(user):
    """패스키로 다시 확인한 지 얼마 안 되었는지. 아니면 다시 확인하라는 응답을 돌려준다."""
    if user["reauth_until"] and user["reauth_until"] > now():
        # 연속으로 작업하는 동안에는 다시 묻지 않는다. 마지막 중요한 동작에서 1분이 지나면 다시 확인한다.
        db().execute("UPDATE sessions SET reauth_until = ? WHERE token_hash = ?",
                     (now() + REAUTH_TTL, sha256_hex(request.cookies.get(COOKIE_NAME, ""))))
        db().commit()
        return None
    # QR로 로그인한 컴퓨터에는 패스키가 없으므로 QR로 확인한다. 패스키로 로그인한 기기는 패스키로 확인한다.
    return jsonify({"ok": False, "reauth_required": True, "via": "qr" if user["via_qr"] else "passkey",
                    "error": "중요한 동작이라 패스키로 한 번 더 확인해야 합니다."}), 403


def approver_error(user):
    """QR 확인을 승인하는 핸드폰이 최근에 패스키로 확인했는지. 아니면 핸드폰에서 지문 확인을 먼저 요구한다."""
    if user["passkey_at"] and user["passkey_at"] > now() - PASSKEY_FRESH:
        return None
    return jsonify({"ok": False, "reauth_required": True, "via": "passkey",
                    "error": "중요한 동작이라 패스키로 한 번 더 확인해야 합니다."}), 403


def block_info(user):
    if user is not None and user["blocked_until"] and user["blocked_until"] > now():
        return {"until": user["blocked_until"], "reason": user["block_reason"] or ""}
    return None


BLOCKED_ALLOWED = {"/api/me", "/api/logout", "/api/inquiries"}


@app.before_request
def deny_blocked():
    """일시 차단된 계정은 로그인은 되지만, 안내와 문의 말고는 아무것도 할 수 없다."""
    if not request.path.startswith("/api/") or request.path in BLOCKED_ALLOWED:
        return None
    user = current_user()
    info = block_info(user)
    if info is None:
        return None
    audit("blocked_request", False, user_id=user["id"], username=user["username"],
          detail={"path": request.path})
    return jsonify({"ok": False, "blocked": info, "error": "일시적으로 차단된 계정입니다."}), 403


@app.after_request
def headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    if request.path.startswith("/api/") or request.path in ("/private", "/login"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---- 공개 페이지 (public/ 의 5쪽) ------------------------------------------
PUBLIC = BASE / "public"
PAGES = {"index.html", "strengths.html", "projects.html", "ai-verification.html", "about.html"}


@app.get("/")
def home():
    return send_from_directory(PUBLIC, "index.html")


@app.get("/<name>.html")
def public_page(name):
    f = f"{name}.html"
    if f not in PAGES:
        return fail("없는 페이지입니다.", 404)
    return send_from_directory(PUBLIC, f)


@app.get("/css/<path:p>")
def pub_css(p):
    return send_from_directory(PUBLIC / "css", p)


@app.get("/js/<path:p>")
def pub_js(p):
    return send_from_directory(PUBLIC / "js", p)


@app.get("/images/<path:p>")
def pub_img(p):
    return send_from_directory(PUBLIC / "images", p)


# ---- 로그인/비공개 화면 ----------------------------------------------------
WEB = BASE / "web"


@app.get("/assets/<path:p>")
def assets(p):
    return send_from_directory(WEB / "assets", p)


@app.get("/login")
def login_page():
    return send_from_directory(WEB, "login.html")


@app.get("/approve")
def approve_page():
    return send_from_directory(WEB, "approve.html")


@app.get("/private")
def private_page():
    # 비공개 내용은 HTML에 없다. 세션이 없으면 로그인 안내만 준다.
    if current_user() is None:
        resp = make_response(send_from_directory(WEB, "private-locked.html"))
        resp.status_code = 401
        return resp
    return send_from_directory(WEB, "private.html")


@app.get("/api/me")
def me():
    user = current_user()
    if user is None:
        return fail("로그인이 필요합니다.", 401)
    return jsonify({"ok": True, "username": user["username"], "is_admin": user["role"] == "admin",
                    "approved": bool(user["approved"]), "blocked": block_info(user)})


@app.get("/api/private/items")
def private_items():
    user = current_user()
    if user is None:
        return fail("로그인이 필요합니다.", 401)
    if not user["approved"]:
        audit("private_items", False, user_id=user["id"], username=user["username"],
              detail={"reason": "not_approved"})
        return jsonify({"ok": False, "approved": False,
                        "error": "아직 승인되지 않았습니다. 소유자가 승인하면 볼 수 있습니다."}), 403
    # 요청의 id나 주소는 보지 않는다. 승인된 세션에는 소유자의 자료만 준다.
    owner = db().execute("SELECT id FROM users WHERE role = 'admin' ORDER BY id LIMIT 1").fetchone()
    rows = db().execute(
        "SELECT id, title, body FROM private_items WHERE user_id = ? ORDER BY id",
        (owner["id"] if owner else -1,),
    ).fetchall()
    return jsonify({"ok": True, "username": user["username"], "items": [dict(r) for r in rows]})


# ---- 내 메모: 계정마다 따로 갖는 개인 메모 ------------------------------------
MEMO_MAX_LEN = 500
MEMO_MAX_COUNT = 30


def memo_user():
    """승인된 계정만 쓴다. (user, None) 또는 (None, 오류 응답)."""
    user = current_user()
    if user is None:
        return None, fail("로그인이 필요합니다.", 401)
    if not user["approved"]:
        audit("memo_denied", False, user_id=user["id"], username=user["username"],
              detail={"reason": "not_approved", "path": request.path})
        return None, (jsonify({"ok": False, "approved": False,
                               "error": "아직 승인되지 않았습니다. 소유자가 승인하면 쓸 수 있습니다."}), 403)
    return user, None


@app.get("/api/memos")
def memos_list():
    user, err = memo_user()
    if err:
        return err
    # 요청의 주소나 본문에 다른 계정을 적어도 보지 않는다. 항상 세션의 계정 것만 준다.
    rows = db().execute(
        "SELECT id, body, created_at FROM memos WHERE user_id = ? ORDER BY id DESC", (user["id"],)
    ).fetchall()
    return jsonify({"ok": True, "username": user["username"], "memos": [dict(r) for r in rows]})


@app.post("/api/memos")
def memos_create():
    user, err = memo_user()
    if err:
        return err
    data = json_body()
    text = data.get("body") if data else None
    if not isinstance(text, str) or not text.strip():
        return fail("메모 내용을 적어 주세요.", 400)
    text = text.strip()
    if len(text) > MEMO_MAX_LEN:
        return fail(f"메모는 {MEMO_MAX_LEN}자까지 적을 수 있어요.", 400)
    n = db().execute("SELECT COUNT(*) FROM memos WHERE user_id = ?", (user["id"],)).fetchone()[0]
    if n >= MEMO_MAX_COUNT:
        return fail(f"메모는 {MEMO_MAX_COUNT}개까지 둘 수 있어요. 하나를 지운 뒤 적어 주세요.", 400)
    # 본문에 user_id나 username을 적어 보내도 쓰지 않는다. 저장되는 주인은 항상 세션의 계정이다.
    cur = db().execute("INSERT INTO memos (user_id, body, created_at) VALUES (?,?,?)",
                       (user["id"], text, now()))
    db().commit()
    audit("memo_create", True, user_id=user["id"], username=user["username"],
          detail={"id": cur.lastrowid, "length": len(text)})
    return jsonify({"ok": True, "id": cur.lastrowid})


@app.delete("/api/memos/<int:mid>")
def memos_delete(mid):
    user, err = memo_user()
    if err:
        return err
    # 내 것만 지운다. 남의 번호를 넣으면 없는 메모와 똑같이 404이다.
    cur = db().execute("DELETE FROM memos WHERE id = ? AND user_id = ?", (mid, user["id"]))
    db().commit()
    if cur.rowcount != 1:
        audit("memo_delete", False, user_id=user["id"], username=user["username"],
              detail={"id": mid, "reason": "not_found"})
        return fail("없는 메모입니다.", 404)
    audit("memo_delete", True, user_id=user["id"], username=user["username"], detail={"id": mid})
    return jsonify({"ok": True})


# ---- 소유자 전용: 누구를 승인할지 정한다 -------------------------------------
def require_admin():
    user = current_user()
    if user is None:
        return None, fail("로그인이 필요합니다.", 401)
    if user["role"] != "admin":
        audit("admin_denied", False, user_id=user["id"], username=user["username"],
              detail={"path": request.path})
        return None, fail("소유자만 할 수 있습니다.", 403)
    return user, None


@app.get("/api/admin/users")
def admin_users():
    _, err = require_admin()
    if err:
        return err
    rows = db().execute(
        "SELECT u.id, u.username, u.role, u.approved, u.created_at, u.blocked_until, u.block_reason,"
        " (SELECT COUNT(*) FROM credentials c WHERE c.user_id = u.id) AS passkeys"
        " FROM users u ORDER BY u.id").fetchall()
    return jsonify({"ok": True, "users": [dict(r) for r in rows]})


def set_approval(uid, value):
    admin, err = require_admin()
    if err:
        return err
    target = db().execute("SELECT id, username, role FROM users WHERE id = ?", (uid,)).fetchone()
    if target is None:
        return fail("없는 사용자입니다.", 404)
    if target["role"] == "admin":
        return fail("소유자 계정은 바꿀 수 없습니다.", 400)
    db().execute("UPDATE users SET approved = ? WHERE id = ?", (value, uid))
    db().commit()
    audit("admin_approve" if value else "admin_revoke", True, user_id=admin["id"],
          username=admin["username"], detail={"target": target["username"]})
    return jsonify({"ok": True})


def admin_target(uid):
    admin, err = require_admin()
    if err:
        return None, None, err
    target = db().execute("SELECT id, username, role FROM users WHERE id = ?", (uid,)).fetchone()
    if target is None:
        return None, None, fail("없는 사용자입니다.", 404)
    if target["role"] == "admin":
        return None, None, fail("소유자 계정에는 쓸 수 없습니다.", 400)
    return admin, target, None


@app.post("/api/admin/users/<int:uid>/block")
def admin_block(uid):
    admin, target, err = admin_target(uid)
    if err:
        return err
    body = json_body() or {}
    reason = str(body.get("reason", "")).strip()[:200]
    try:
        hours = float(body.get("hours"))
    except (TypeError, ValueError):
        hours = 0
    if not reason:
        return fail("차단 사유를 적어 주세요.", 400)
    if not (0 < hours <= 24 * 30):
        return fail("차단 시간은 0보다 크고 720시간(30일) 이하여야 합니다. 일시 차단만 지원합니다.", 400)
    until = now() + int(hours * 3600)
    db().execute("UPDATE users SET blocked_until = ?, block_reason = ? WHERE id = ?", (until, reason, uid))
    db().commit()
    audit("admin_block", True, user_id=admin["id"], username=admin["username"],
          detail={"target": target["username"], "hours": hours, "reason": reason})
    return jsonify({"ok": True})


@app.post("/api/admin/users/<int:uid>/unblock")
def admin_unblock(uid):
    admin, target, err = admin_target(uid)
    if err:
        return err
    db().execute("UPDATE users SET blocked_until = NULL, block_reason = NULL WHERE id = ?", (uid,))
    db().commit()
    audit("admin_unblock", True, user_id=admin["id"], username=admin["username"],
          detail={"target": target["username"]})
    return jsonify({"ok": True})


def delete_user_rows(conn, uid):
    # 패스키, 세션, 자료, QR 요청, 문의는 ON DELETE CASCADE로 함께 지워진다. 감사 기록은 남는다.
    conn.execute("DELETE FROM users WHERE id = ?", (uid,))


@app.delete("/api/admin/users/<int:uid>")
def admin_delete_user(uid):
    admin, target, err = admin_target(uid)
    if err:
        return err
    need = reauth_error(admin)
    if need:
        return need
    delete_user_rows(db(), uid)
    db().commit()
    audit("admin_delete_user", True, user_id=admin["id"], username=admin["username"],
          detail={"target": target["username"]})
    return jsonify({"ok": True})


@app.post("/api/admin/cleanup")
def admin_cleanup():
    """승인되지 않은 채로 오래된 계정을 한꺼번에 지운다. 소유자와 승인된 계정은 건드리지 않는다."""
    admin, err = require_admin()
    if err:
        return err
    need = reauth_error(admin)
    if need:
        return need
    body = json_body() or {}
    try:
        days = int(body.get("days", 7))
    except (TypeError, ValueError):
        days = 7
    days = max(1, min(days, 365))
    rows = db().execute(
        "SELECT id, username FROM users WHERE role != 'admin' AND approved = 0 AND created_at < ?",
        (now() - days * 86400,)).fetchall()
    for r in rows:
        delete_user_rows(db(), r["id"])
    db().commit()
    audit("admin_cleanup", True, user_id=admin["id"], username=admin["username"],
          detail={"days": days, "deleted": [r["username"] for r in rows]})
    return jsonify({"ok": True, "deleted": len(rows)})


# ---- 문의 (이메일 전송 없이 서버에 저장, 소유자 화면에서 읽는다) ----------------
@app.post("/api/inquiries")
def inquiry_create():
    user = current_user()
    if user is None:
        return fail("로그인이 필요합니다.", 401)
    body = json_body() or {}
    msg = str(body.get("message", "")).strip()
    if not (1 <= len(msg) <= 500):
        return fail("문의 내용은 1~500자로 적어 주세요.", 400)
    open_n = db().execute("SELECT COUNT(*) FROM inquiries WHERE user_id = ?", (user["id"],)).fetchone()[0]
    if open_n >= 3:
        return fail("처리되지 않은 문의가 이미 3개 있습니다. 소유자가 확인한 뒤에 다시 보낼 수 있습니다.", 429)
    db().execute("INSERT INTO inquiries (user_id, message, created_at) VALUES (?,?,?)", (user["id"], msg, now()))
    db().commit()
    audit("inquiry_create", True, user_id=user["id"], username=user["username"], detail={"length": len(msg)})
    return jsonify({"ok": True})


@app.get("/api/admin/inquiries")
def inquiry_list():
    _, err = require_admin()
    if err:
        return err
    rows = db().execute(
        "SELECT i.id, i.message, i.created_at, u.username FROM inquiries i JOIN users u ON u.id = i.user_id"
        " ORDER BY i.id DESC LIMIT 50").fetchall()
    return jsonify({"ok": True, "inquiries": [dict(r) for r in rows]})


@app.delete("/api/admin/inquiries/<int:qid>")
def inquiry_done(qid):
    admin, err = require_admin()
    if err:
        return err
    db().execute("DELETE FROM inquiries WHERE id = ?", (qid,))
    db().commit()
    audit("inquiry_done", True, user_id=admin["id"], username=admin["username"], detail={"id": qid})
    return jsonify({"ok": True})


@app.post("/api/admin/users/<int:uid>/approve")
def admin_approve(uid):
    return set_approval(uid, 1)


@app.post("/api/admin/users/<int:uid>/revoke")
def admin_revoke(uid):
    return set_approval(uid, 0)


# ---- 패스키 등록 -----------------------------------------------------------
@app.post("/api/register/options")
def register_options():
    body = json_body()
    if body is None:
        return fail("JSON 요청이 필요합니다.", 400)

    user = current_user()
    if user is not None:
        # 로그인한 상태: 같은 계정에 패스키를 하나 더 추가한다.
        creds = db().execute(
            "SELECT credential_id, transports FROM credentials WHERE user_id = ?", (user["id"],)
        ).fetchall()
        handle = db().execute("SELECT user_handle FROM users WHERE id = ?", (user["id"],)).fetchone()[0]
        username = user["username"]
        exclude = [
            PublicKeyCredentialDescriptor(
                id=base64url_to_bytes(c["credential_id"]),
                transports=to_transports(c["transports"]),
            )
            for c in creds
        ]
        raw = new_challenge("register", user_id=user["id"])
        mode = "add"
    else:
        username = str(body.get("username", "")).strip()
        if not USERNAME_RE.match(username):
            return fail("사용자 이름은 2~20자의 한글, 영문, 숫자, _ . - 만 쓸 수 있습니다.", 400)
        if db().execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
            audit("register_options", False, username=username, detail={"reason": "username_taken"})
            return fail("이미 있는 이름입니다. 이 이름의 패스키를 더 추가하려면 먼저 로그인하세요.", 409)
        invite = None
        inv_token = body.get("invite")
        if inv_token:
            invite = db().execute("SELECT id FROM invites WHERE token_hash = ? AND used = 0 AND expires_at > ?",
                                  (sha256_hex(str(inv_token)), now())).fetchone()
            if invite is None:
                audit("register_options", False, username=username, detail={"reason": "invite_invalid"})
                return fail("초대 링크가 만료되었거나 이미 사용되었습니다.", 410)
        handle = secrets.token_bytes(32)
        exclude = []
        # 사용자는 검증이 끝나기 전에는 저장하지 않는다. 이름과 핸들은 챌린지 행에만 둔다.
        raw = new_challenge("register", pending_username=username, pending_handle=handle,
                            invite_id=invite["id"] if invite else None)
        mode = "new"

    options = generate_registration_options(
        rp_id=RP_ID,
        rp_name=RP_NAME,
        user_name=username,
        user_id=handle,
        user_display_name=username,
        challenge=raw,
        exclude_credentials=exclude,
        # authenticator_attachment는 지정하지 않는다.
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.REQUIRED,
        ),
    )
    audit("register_options", True, user_id=user["id"] if user else None, username=username,
          detail={"mode": mode, "exclude_count": len(exclude)})
    return jsonify({"ok": True, "mode": mode, "publicKey": json.loads(options_to_json(options))})


def to_transports(raw):
    if not raw:
        return None
    out = []
    for t in json.loads(raw):
        try:
            out.append(AuthenticatorTransport(t))
        except ValueError:
            pass  # 모르는 값은 건너뛴다
    return out or None


def challenge_from_credential(cred):
    try:
        cdj = cred["response"]["clientDataJSON"]
        pad = "=" * (-len(cdj) % 4)
        return json.loads(urlsafe_b64decode(cdj + pad))["challenge"]
    except Exception:
        return None


@app.post("/api/register/verify")
def register_verify():
    body = json_body()
    if body is None or not isinstance(body.get("credential"), dict):
        return fail("JSON 요청이 필요합니다.", 400)
    cred = body["credential"]
    name = str(body.get("name", "")).strip()[:30]
    log_req = {"name": name, "credential": cred}

    chal_b64 = challenge_from_credential(cred)
    row = consume_challenge("register", chal_b64) if chal_b64 else None
    if row is None:
        audit("register_verify", False, detail={"reason": "challenge_invalid_or_used", "request": log_req})
        return fail("요청이 만료되었거나 이미 사용되었습니다. 처음부터 다시 시도하세요.", 400)

    username = row["pending_username"]
    user_id = row["user_id"]
    if user_id is not None:
        # 추가 모드: 챌린지를 받은 계정과 지금 세션의 계정이 같아야 한다.
        user = current_user()
        if user is None or user["id"] != user_id:
            audit("register_verify", False, user_id=user_id, detail={"reason": "session_mismatch"})
            return fail("로그인 상태가 바뀌었습니다. 다시 시도하세요.", 401)
        username = user["username"]

    try:
        verified = verify_registration_response(
            credential=cred,
            expected_challenge=base64url_to_bytes(chal_b64),
            expected_rp_id=RP_ID,
            expected_origin=ORIGIN,
            require_user_verification=True,
        )
    except Exception as e:  # py_webauthn이 던지는 검증 실패 전부
        audit("register_verify", False, user_id=user_id, username=username,
              detail={"reason": "verification_failed", "error": type(e).__name__, "message": str(e)[:200], "request": log_req})
        return fail("패스키 검증에 실패했습니다. 저장된 것은 없습니다.", 400)

    cred_id = bytes_to_base64url(verified.credential_id)
    device_type = verified.credential_device_type.value
    backed_up = bool(verified.credential_backed_up)
    transports = (cred.get("response") or {}).get("transports")
    transports = json.dumps(transports) if isinstance(transports, list) else None

    conn = db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        if user_id is None:
            # 소유자 이름으로 가장 먼저 가입한 계정이 소유자(관리자)가 된다. 나머지는 승인 대기.
            has_admin = conn.execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone()
            is_admin = (not has_admin) and username.lower() == ADMIN_USERNAME.lower()
            invite_id = row["invite_id"]
            if invite_id is not None:
                # 초대는 이 순간에 한 번만 쓸 수 있다. 등록을 취소했다면 아직 남아 있다.
                used = conn.execute("UPDATE invites SET used = 1, used_at = ? WHERE id = ? AND used = 0"
                                    " AND expires_at > ?", (now(), invite_id, now()))
                if used.rowcount != 1:
                    conn.rollback()
                    audit("register_verify", False, username=username, detail={"reason": "invite_invalid"})
                    return fail("초대 링크가 만료되었거나 이미 사용되었습니다.", 410)
            auto_ok = is_admin or invite_id is not None
            cur = conn.execute(
                "INSERT INTO users (username, user_handle, created_at, role, approved) VALUES (?,?,?,?,?)",
                (username, row["pending_user_handle"], now(), "admin" if is_admin else "user", 1 if auto_ok else 0),
            )
            user_id = cur.lastrowid
            if invite_id is not None:
                conn.execute("UPDATE invites SET used_by = ? WHERE id = ?", (user_id, invite_id))
            if is_admin:
                for title, text in sample_data.items_for(username):
                    conn.execute(
                        "INSERT INTO private_items (user_id, title, body) VALUES (?,?,?)",
                        (user_id, title, text),
                    )
        n = conn.execute("SELECT COUNT(*) FROM credentials WHERE user_id = ?", (user_id,)).fetchone()[0]
        conn.execute(
            "INSERT INTO credentials (user_id, credential_id, public_key, sign_count, transports,"
            " name, created_at, device_type, backed_up, aaguid, attestation_fmt)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (user_id, cred_id, verified.credential_public_key, verified.sign_count, transports,
             name or f"패스키 {n + 1}", now(), device_type, int(backed_up),
             str(verified.aaguid), str(getattr(verified.fmt, "value", verified.fmt))),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        audit("register_verify", False, username=username, detail={"reason": "duplicate"})
        return fail("이미 등록된 이름이거나 이미 등록된 패스키입니다.", 409)

    audit("register_verify", True, user_id=user_id, username=username, device_type=device_type,
          backed_up=backed_up, detail={"fmt": str(getattr(verified.fmt, "value", verified.fmt)), "aaguid": str(verified.aaguid),
                                        "request": log_req})
    resp = jsonify({"ok": True, "username": username, "device_type": device_type, "backed_up": backed_up})
    if current_user() is None:
        issue_session(resp, user_id, reauth=True)
        conn.commit()
    return resp


# ---- 로그인 / 로그아웃 -----------------------------------------------------
FAKE_KEY = secrets.token_bytes(32)  # 없는 이름에도 같은 모양의 응답을 주기 위한 키


@app.post("/api/login/options")
def login_options():
    body = json_body()
    if body is None:
        return fail("JSON 요청이 필요합니다.", 400)
    username = str(body.get("username", "")).strip()
    if not USERNAME_RE.match(username):
        return fail("사용자 이름을 확인하세요.", 400)
    u = db().execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if u is not None:
        creds = db().execute(
            "SELECT credential_id, transports FROM credentials WHERE user_id = ?", (u["id"],)
        ).fetchall()
        allow = [PublicKeyCredentialDescriptor(id=base64url_to_bytes(c["credential_id"]),
                                               transports=to_transports(c["transports"])) for c in creds]
        raw = new_challenge("login", user_id=u["id"])
    else:
        # 이름이 있는지 응답 모양으로 알 수 없게, 가짜 자격 증명 ID를 준다.
        fake = hmac.new(FAKE_KEY, username.lower().encode(), "sha256").digest()[:16]
        allow = [PublicKeyCredentialDescriptor(id=fake)]
        raw = new_challenge("login", user_id=None)
    audit("login_options", u is not None, user_id=u["id"] if u else None, username=username,
          detail=None if u else {"reason": "unknown_user"})
    options = generate_authentication_options(
        rp_id=RP_ID, challenge=raw, allow_credentials=allow,
        user_verification=UserVerificationRequirement.REQUIRED,
    )
    return jsonify({"ok": True, "publicKey": json.loads(options_to_json(options))})


@app.post("/api/login/verify")
def login_verify():
    body = json_body()
    if body is None or not isinstance(body.get("credential"), dict):
        return fail("JSON 요청이 필요합니다.", 400)
    cred = body["credential"]
    log_req = {"credential": cred}
    generic = "로그인에 실패했습니다. 처음부터 다시 시도하세요."

    chal_b64 = challenge_from_credential(cred)
    row = consume_challenge("login", chal_b64) if chal_b64 else None
    if row is None:
        audit("login_verify", False, detail={"reason": "challenge_invalid_or_used", "request": log_req})
        return fail(generic, 400)

    cid = cred.get("id") if isinstance(cred.get("id"), str) else ""
    rec = db().execute(
        "SELECT c.*, u.username FROM credentials c JOIN users u ON u.id = c.user_id"
        " WHERE c.credential_id = ?", (cid,)
    ).fetchone()
    # 챌린지를 받은 계정의 패스키여야 한다.
    if rec is None or row["user_id"] is None or rec["user_id"] != row["user_id"]:
        audit("login_verify", False, user_id=row["user_id"],
              detail={"reason": "credential_not_for_this_login", "request": log_req})
        return fail(generic, 400)

    try:
        v = verify_authentication_response(
            credential=cred,
            expected_challenge=base64url_to_bytes(chal_b64),
            expected_rp_id=RP_ID,
            expected_origin=ORIGIN,
            credential_public_key=rec["public_key"],
            credential_current_sign_count=rec["sign_count"],
            require_user_verification=True,
        )
    except Exception as e:
        audit("login_verify", False, user_id=rec["user_id"], username=rec["username"],
              detail={"reason": "verification_failed", "error": type(e).__name__,
                      "message": str(e)[:200], "request": log_req})
        return fail(generic, 400)

    backed_up = bool(v.credential_backed_up)
    db().execute("UPDATE credentials SET sign_count = ?, backed_up = ?, device_type = ? WHERE id = ?",
                 (v.new_sign_count, int(backed_up), v.credential_device_type.value, rec["id"]))
    db().commit()
    audit("login_verify", True, user_id=rec["user_id"], username=rec["username"],
          device_type=v.credential_device_type.value, backed_up=backed_up,
          detail={"credential": rec["name"], "new_sign_count": v.new_sign_count, "request": log_req})
    resp = jsonify({"ok": True, "username": rec["username"]})
    issue_session(resp, rec["user_id"], reauth=True)
    db().commit()
    return resp


@app.post("/api/logout")
def logout():
    user = current_user()
    token = request.cookies.get(COOKIE_NAME)
    if token:
        db().execute("DELETE FROM sessions WHERE token_hash = ?", (sha256_hex(token),))
        db().commit()
    audit("logout", user is not None, user_id=user["id"] if user else None,
          username=user["username"] if user else None)
    resp = jsonify({"ok": True})
    resp.delete_cookie(COOKIE_NAME, path="/")
    return resp


# ---- 패스키 관리 (세션 필요) ------------------------------------------------
@app.get("/api/passkeys")
def passkeys_list():
    user = current_user()
    if user is None:
        return fail("로그인이 필요합니다.", 401)
    rows = db().execute(
        "SELECT id, name, created_at, device_type, backed_up, transports FROM credentials"
        " WHERE user_id = ? ORDER BY id", (user["id"],)).fetchall()
    out = []
    for r in rows:
        if r["device_type"] == "multi_device":
            kind = "동기화되는 패스키" + (" (백업됨)" if r["backed_up"] else "")
        elif r["device_type"] == "single_device":
            kind = "이 기기에만 저장"
        else:
            kind = "알 수 없음"
        out.append({"id": r["id"], "name": r["name"], "created_at": r["created_at"], "kind": kind})
    return jsonify({"ok": True, "passkeys": out})


@app.post("/api/passkeys/add/options")
def passkeys_add_options():
    if current_user() is None:
        audit("passkey_add_options", False, detail={"reason": "not_signed_in"})
        return fail("로그인이 필요합니다.", 401)
    return register_options()  # 세션이 있으면 추가 모드(excludeCredentials 포함)로 동작한다


@app.post("/api/passkeys/add/verify")
def passkeys_add_verify():
    if current_user() is None:
        audit("passkey_add_verify", False, detail={"reason": "not_signed_in"})
        return fail("로그인이 필요합니다.", 401)
    return register_verify()


@app.delete("/api/passkeys/<int:pid>")
def passkeys_delete(pid):
    user = current_user()
    if user is None:
        return fail("로그인이 필요합니다.", 401)
    need = reauth_error(user)
    if need:
        return need
    conn = db()
    try:
        conn.execute("BEGIN IMMEDIATE")
        # 세션의 user_id로만 찾는다. 남의 패스키 번호를 넣어도 없는 것과 같다.
        row = conn.execute("SELECT id, name FROM credentials WHERE id = ? AND user_id = ?",
                           (pid, user["id"])).fetchone()
        if row is None:
            conn.rollback()
            return fail("없는 패스키입니다.", 404)
        n = conn.execute("SELECT COUNT(*) FROM credentials WHERE user_id = ?", (user["id"],)).fetchone()[0]
        if n <= 1:
            conn.rollback()
            audit("passkey_delete", False, user_id=user["id"], username=user["username"],
                  detail={"reason": "last_passkey", "name": row["name"]})
            return fail("마지막 패스키는 지울 수 없습니다. 지우면 이 계정에 다시 들어올 방법이 없어집니다. "
                        "먼저 다른 패스키를 추가하세요.", 409)
        conn.execute("DELETE FROM credentials WHERE id = ?", (pid,))
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    audit("passkey_delete", True, user_id=user["id"], username=user["username"],
          detail={"name": row["name"], "remaining": n - 1})
    return jsonify({"ok": True, "remaining": n - 1})


# ---- 패스키로 다시 확인 (민감한 동작 직전) ------------------------------------
@app.post("/api/reauth/options")
def reauth_options():
    user = current_user()
    if user is None:
        return fail("로그인이 필요합니다.", 401)
    creds = db().execute("SELECT credential_id, transports FROM credentials WHERE user_id = ?",
                         (user["id"],)).fetchall()
    allow = [PublicKeyCredentialDescriptor(id=base64url_to_bytes(c["credential_id"]),
                                           transports=to_transports(c["transports"])) for c in creds]
    raw = new_challenge("reauth", user_id=user["id"])
    options = generate_authentication_options(
        rp_id=RP_ID, challenge=raw, allow_credentials=allow,
        user_verification=UserVerificationRequirement.REQUIRED)
    return jsonify({"ok": True, "publicKey": json.loads(options_to_json(options))})


@app.post("/api/reauth/verify")
def reauth_verify():
    user = current_user()
    if user is None:
        return fail("로그인이 필요합니다.", 401)
    body = json_body()
    if body is None or not isinstance(body.get("credential"), dict):
        return fail("JSON 요청이 필요합니다.", 400)
    cred = body["credential"]
    generic = "다시 확인하지 못했습니다."
    chal_b64 = challenge_from_credential(cred)
    row = consume_challenge("reauth", chal_b64) if chal_b64 else None
    cid = cred.get("id") if isinstance(cred.get("id"), str) else ""
    rec = db().execute("SELECT * FROM credentials WHERE credential_id = ?", (cid,)).fetchone()
    if row is None or row["user_id"] != user["id"] or rec is None or rec["user_id"] != user["id"]:
        audit("reauth_verify", False, user_id=user["id"], username=user["username"],
              detail={"reason": "challenge_or_credential_invalid"})
        return fail(generic, 400)
    try:
        v = verify_authentication_response(
            credential=cred, expected_challenge=base64url_to_bytes(chal_b64), expected_rp_id=RP_ID,
            expected_origin=ORIGIN, credential_public_key=rec["public_key"],
            credential_current_sign_count=rec["sign_count"], require_user_verification=True)
    except Exception as e:
        audit("reauth_verify", False, user_id=user["id"], username=user["username"],
              detail={"reason": "verification_failed", "error": type(e).__name__, "message": str(e)[:200]})
        return fail(generic, 400)
    db().execute("UPDATE credentials SET sign_count = ? WHERE id = ?", (v.new_sign_count, rec["id"]))
    db().execute("UPDATE sessions SET reauth_until = ?, passkey_at = ? WHERE token_hash = ?",
                 (now() + REAUTH_TTL, now(), sha256_hex(request.cookies.get(COOKIE_NAME, ""))))
    db().commit()
    audit("reauth_verify", True, user_id=user["id"], username=user["username"],
          device_type=v.credential_device_type.value, backed_up=bool(v.credential_backed_up))
    return jsonify({"ok": True})


# ---- 패스키 이름 바꾸기 -------------------------------------------------------
@app.patch("/api/passkeys/<int:pid>")
def passkeys_rename(pid):
    user = current_user()
    if user is None:
        return fail("로그인이 필요합니다.", 401)
    body = json_body() or {}
    name = str(body.get("name", "")).strip()
    if not (1 <= len(name) <= 30):
        return fail("이름은 1~30자로 적어 주세요.", 400)
    cur = db().execute("UPDATE credentials SET name = ? WHERE id = ? AND user_id = ?", (name, pid, user["id"]))
    db().commit()
    if cur.rowcount != 1:
        return fail("없는 패스키입니다.", 404)
    audit("passkey_rename", True, user_id=user["id"], username=user["username"], detail={"id": pid})
    return jsonify({"ok": True})


# ---- 접속 기록: 본인 것만 보고, 소유자는 모두의 것을 본다 ---------------------------
ACTIVITY_LABELS = {
    "login_verify": "로그인", "logout": "로그아웃", "qr_login": "QR 승인으로 컴퓨터 로그인",
    "qr_approve": "다른 컴퓨터의 QR 승인", "register_verify": "패스키 등록",
    "passkey_delete": "패스키 삭제", "qr_reauth": "QR 승인으로 다시 확인", "passkey_rename": "패스키 이름 변경", "reauth_verify": "패스키로 다시 확인",
}


def activity_rows(where, args, limit):
    marks = ",".join("?" * len(ACTIVITY_LABELS))
    rows = db().execute(
        f"SELECT ts, event, success, username, ip, user_agent, device_type, backed_up FROM audit_log"
        f" WHERE event IN ({marks}) {where} ORDER BY id DESC LIMIT ?",
        (*ACTIVITY_LABELS.keys(), *args, limit)).fetchall()
    out = []
    for r in rows:
        label = ACTIVITY_LABELS[r["event"]] + ("" if r["success"] else " 실패")
        out.append({"ts": r["ts"], "label": label, "ok": bool(r["success"]), "username": r["username"],
                    "ip": r["ip"], "client": ua_summary(r["user_agent"]), "device_type": r["device_type"]})
    return out


@app.get("/api/my/activity")
def my_activity():
    user = current_user()
    if user is None:
        return fail("로그인이 필요합니다.", 401)
    return jsonify({"ok": True, "activity": activity_rows("AND user_id = ?", (user["id"],), 30)})


@app.get("/api/admin/activity")
def admin_activity():
    _, err = require_admin()
    if err:
        return err
    uid = request.args.get("user_id", type=int)
    if uid:
        return jsonify({"ok": True, "activity": activity_rows("AND user_id = ?", (uid,), 60)})
    return jsonify({"ok": True, "activity": activity_rows("", (), 60)})


# ---- 초대 링크 (소유자) ------------------------------------------------------
@app.post("/api/admin/invites")
def invite_create():
    admin, err = require_admin()
    if err:
        return err
    need = reauth_error(admin)
    if need:
        return need
    body = json_body() or {}
    try:
        hours = float(body.get("hours", 24))
    except (TypeError, ValueError):
        hours = 24
    if not (0 < hours <= 24 * 7):
        return fail("초대 링크는 0시간 초과 168시간(7일) 이하로만 만들 수 있습니다.", 400)
    token = secrets.token_urlsafe(32)
    cur = db().execute("INSERT INTO invites (token_hash, created_at, expires_at) VALUES (?,?,?)",
                       (sha256_hex(token), now(), now() + int(hours * 3600)))
    invite_id = cur.lastrowid
    db().commit()
    audit("invite_create", True, user_id=admin["id"], username=admin["username"], detail={"hours": hours, "id": invite_id})
    # 토큰은 주소의 # 뒤에 둔다. 서버 접근 기록에 남지 않고, 이 응답에서만 볼 수 있다.
    return jsonify({"ok": True, "id": invite_id, "url": f"{ORIGIN}/invite#t={token}", "expires_in": int(hours * 3600)})


@app.get("/api/admin/invites")
def invite_list():
    _, err = require_admin()
    if err:
        return err
    rows = db().execute(
        "SELECT i.id, i.created_at, i.expires_at, i.used, i.used_at, u.username AS used_by FROM invites i"
        " LEFT JOIN users u ON u.id = i.used_by WHERE i.used = 1 OR i.expires_at > ? ORDER BY i.id DESC LIMIT 20",
        (now(),)).fetchall()
    return jsonify({"ok": True, "invites": [dict(r) for r in rows]})


@app.delete("/api/admin/invites/<int:iid>")
def invite_revoke(iid):
    admin, err = require_admin()
    if err:
        return err
    db().execute("DELETE FROM invites WHERE id = ? AND used = 0", (iid,))
    db().commit()
    audit("invite_revoke", True, user_id=admin["id"], username=admin["username"], detail={"id": iid})
    return jsonify({"ok": True})


@app.post("/api/invite/info")
def invite_info():
    body = json_body() or {}
    tok = body.get("token")
    ok = isinstance(tok, str) and bool(db().execute(
        "SELECT 1 FROM invites WHERE token_hash = ? AND used = 0 AND expires_at > ?",
        (sha256_hex(tok), now())).fetchone())
    if not ok:
        return fail("초대 링크가 만료되었거나 이미 사용되었습니다.", 410)
    return jsonify({"ok": True})


@app.get("/invite")
def invite_page():
    return send_from_directory(WEB, "invite.html")


# ---- QR 로그인 (직접 구현한 흐름. 표준 WebAuthn 하이브리드가 아니다) ---------
QR_TTL = 5 * 60
QR_MAX_PENDING_PER_IP = 10


def ua_summary(ua: str) -> str:
    ua = ua or ""
    browser = next((n for k, n in (("Edg/", "Edge"), ("SamsungBrowser", "Samsung Internet"),
                                   ("Firefox/", "Firefox"), ("Chrome/", "Chrome"),
                                   ("Safari/", "Safari")) if k in ua), "알 수 없는 브라우저")
    osn = next((n for k, n in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iOS"),
                               ("Mac OS X", "macOS"), ("Linux", "Linux")) if k in ua), "알 수 없는 운영체제")
    return f"{browser} / {osn}"


def qr_row_by_token(token):
    if not isinstance(token, str) or not token:
        return None
    return db().execute(
        "SELECT * FROM qr_requests WHERE token_hash = ? AND used = 0 AND status = 'pending'"
        " AND expires_at > ?", (sha256_hex(token), now())).fetchone()


@app.post("/api/qr/start")
def qr_start():
    body = json_body() or {}
    purpose = "reauth" if body.get("purpose") == "reauth" else "login"
    requester = None
    session_hash = None
    if purpose == "reauth":
        requester = current_user()
        if requester is None:
            return fail("로그인이 필요합니다.", 401)
        session_hash = sha256_hex(request.cookies.get(COOKIE_NAME, ""))
    conn = db()
    conn.execute("DELETE FROM qr_requests WHERE expires_at < ?", (now() - 3600,))
    ip = client_ip()
    pending = conn.execute(
        "SELECT COUNT(*) FROM qr_requests WHERE created_ip = ? AND status = 'pending' AND expires_at > ?",
        (ip, now())).fetchone()[0]
    if pending >= QR_MAX_PENDING_PER_IP:
        audit("qr_start", False, detail={"reason": "too_many_pending"})
        return fail("요청이 너무 많습니다. 잠시 뒤에 다시 시도하세요.", 429)
    token = secrets.token_urlsafe(32)
    poll = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO qr_requests (token_hash, poll_hash, created_at, expires_at, created_ip, created_ua,"
        " purpose, user_id, session_hash) VALUES (?,?,?,?,?,?,?,?,?)",
        (sha256_hex(token), sha256_hex(poll), now(), now() + QR_TTL, ip,
         (request.headers.get("User-Agent") or "")[:300], purpose,
         requester["id"] if requester else None, session_hash))
    conn.commit()
    # 토큰은 주소의 # 뒤에 둔다. 서버 접근 기록에 남지 않는다.
    url = f"{ORIGIN}/approve#t={token}"
    svg = segno.make(url, error="l").svg_inline(scale=6, border=4, dark="#191f28", light="#ffffff")
    audit("qr_start", True, user_id=requester["id"] if requester else None,
          username=requester["username"] if requester else None,
          detail={"expires_in": QR_TTL, "purpose": purpose})
    return jsonify({"ok": True, "qr_svg": svg, "poll_token": poll, "expires_in": QR_TTL})


@app.post("/api/qr/info")
def qr_info():
    body = json_body() or {}
    row = qr_row_by_token(body.get("token"))
    if row is None:
        return fail("만료되었거나 이미 사용된 요청입니다.", 410)
    who = None
    if row["purpose"] == "reauth" and row["user_id"]:
        u = db().execute("SELECT username FROM users WHERE id = ?", (row["user_id"],)).fetchone()
        who = u["username"] if u else None
    return jsonify({
        "ok": True, "created_ip": row["created_ip"], "created_at": row["created_at"],
        "client": ua_summary(row["created_ua"]), "purpose": row["purpose"], "requester": who,
        "signed_in": current_user()["username"] if current_user() else None,
    })


@app.post("/api/qr/approve")
def qr_approve():
    user = current_user()
    if user is None:
        audit("qr_approve", False, detail={"reason": "not_signed_in"})
        return fail("먼저 이 기기에서 패스키로 로그인하세요.", 401)
    body = json_body() or {}
    token = body.get("token")
    if not isinstance(token, str) or not token:
        return fail("요청이 올바르지 않습니다.", 400)
    row = qr_row_by_token(token)
    if row is not None and row["purpose"] == "reauth":
        # 다시 확인 요청: 같은 계정만 승인할 수 있고, 승인하는 기기도 방금 패스키로 확인한 상태여야 한다.
        if row["user_id"] != user["id"]:
            audit("qr_approve", False, user_id=user["id"], username=user["username"],
                  detail={"reason": "wrong_account", "purpose": "reauth"})
            return fail("이 요청은 다른 계정의 확인 요청입니다.", 403)
        need = approver_error(user)
        if need:
            return need
        cur = db().execute(
            "UPDATE qr_requests SET status = 'approved' WHERE id = ? AND status = 'pending' AND used = 0"
            " AND expires_at > ?", (row["id"], now()))
    else:
        cur = db().execute(
            "UPDATE qr_requests SET status = 'approved', user_id = ? WHERE token_hash = ?"
            " AND status = 'pending' AND used = 0 AND expires_at > ?",
            (user["id"], sha256_hex(token), now()))
    db().commit()
    if cur.rowcount != 1:
        audit("qr_approve", False, user_id=user["id"], username=user["username"],
              detail={"reason": "expired_or_used"})
        return fail("만료되었거나 이미 사용된 요청입니다.", 410)
    audit("qr_approve", True, user_id=user["id"], username=user["username"])
    return jsonify({"ok": True, "username": user["username"]})


@app.get("/api/qr/status")
def qr_status():
    poll = request.headers.get("X-Poll-Token", "")
    row = db().execute("SELECT * FROM qr_requests WHERE poll_hash = ?", (sha256_hex(poll),)).fetchone() if poll else None
    if row is None:
        return fail("알 수 없는 요청입니다.", 404)
    if row["used"] or row["status"] == "used":
        return jsonify({"ok": False, "status": "used"}), 410
    if row["expires_at"] <= now():
        return jsonify({"ok": False, "status": "expired"}), 410
    if row["purpose"] == "reauth" and sha256_hex(request.cookies.get(COOKIE_NAME, "")) != row["session_hash"]:
        # 이 QR을 만든 바로 그 컴퓨터의 세션만 상태를 보고 다시 확인을 받을 수 있다.
        return fail("이 요청을 만든 컴퓨터가 아닙니다.", 403)
    if row["status"] != "approved":
        return jsonify({"ok": True, "status": "pending"})
    if row["purpose"] == "reauth":
        cur = db().execute(
            "UPDATE qr_requests SET used = 1, status = 'used' WHERE id = ? AND status = 'approved'"
            " AND used = 0 AND expires_at > ?", (row["id"], now()))
        if cur.rowcount != 1:
            db().commit()
            return jsonify({"ok": False, "status": "used"}), 410
        db().execute("UPDATE sessions SET reauth_until = ? WHERE token_hash = ?",
                     (now() + REAUTH_TTL, row["session_hash"]))
        db().commit()
        u = db().execute("SELECT id, username FROM users WHERE id = ?", (row["user_id"],)).fetchone()
        audit("qr_reauth", True, user_id=u["id"], username=u["username"],
              detail={"requested_by_ip": row["created_ip"], "requested_by": ua_summary(row["created_ua"])})
        return jsonify({"ok": True, "status": "approved", "purpose": "reauth"})
    # 승인됨: 한 번만 세션으로 바꿔 준다.
    cur = db().execute(
        "UPDATE qr_requests SET used = 1, status = 'used' WHERE id = ? AND status = 'approved'"
        " AND used = 0 AND expires_at > ?", (row["id"], now()))
    db().commit()
    if cur.rowcount != 1:
        return jsonify({"ok": False, "status": "used"}), 410
    u = db().execute("SELECT id, username FROM users WHERE id = ?", (row["user_id"],)).fetchone()
    audit("qr_login", True, user_id=u["id"], username=u["username"],
          detail={"requested_by_ip": row["created_ip"], "requested_by": ua_summary(row["created_ua"])})
    resp = jsonify({"ok": True, "status": "approved", "username": u["username"]})
    issue_session(resp, u["id"], via_qr=True)
    db().commit()
    return resp


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=False)
