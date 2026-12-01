"""개발 중 확인용(가상 인증기): 일시 차단, 문의, 계정 삭제, 정리."""
import os, sys, threading, time, sqlite3, tempfile, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = 5005
t = int(time.time()) % 100000
OWNER, G1, G2, G3 = f"own{t}", f"gst{t}", f"old{t}", f"del{t}"
tmp = tempfile.mkdtemp()
os.environ.update(RP_ID="localhost", ORIGIN=f"http://localhost:{PORT}", DB_PATH=os.path.join(tmp, "t.db"), ADMIN_USERNAME=OWNER)
import app as appmod
from werkzeug.serving import make_server
srv = make_server("127.0.0.1", PORT, appmod.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright
B = f"http://localhost:{PORT}"
H = {"Content-Type": "application/json"}
DB = os.path.join(tmp, "t.db")


def sql(q, a=()):
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    r = [dict(x) for x in c.execute(q, a).fetchall()]; c.commit(); c.close(); return r


def person(b, name):
    ctx = b.new_context(); pg = ctx.new_page()
    cdp = ctx.new_cdp_session(pg); cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    pg.goto(B + "/login?all=1"); pg.fill("#username", name); pg.click("#register-btn"); pg.wait_for_url("**/private")
    pg.wait_for_function("document.getElementById('private-title').textContent!=='불러오는 중'")
    return ctx, pg


def uid(n): return sql("SELECT id FROM users WHERE username=?", (n,))[0]["id"]


def post(ctx, path, data=None): return ctx.request.post(B + path, data=json.dumps(data or {}), headers=H)


with sync_playwright() as p:
    b = p.chromium.launch()
    oc, op = person(b, OWNER)
    gc, gp = person(b, G1)
    # 승인 -> 자료 보임
    print("approve:", post(oc, f"/api/admin/users/{uid(G1)}/approve").status, "items:", gc.request.get(B + "/api/private/items").status)

    # 차단: 사유/시간 검증
    print("block without reason:", post(oc, f"/api/admin/users/{uid(G1)}/block", {"hours": 1}).status)
    print("block with 0 / 9999 hours:", post(oc, f"/api/admin/users/{uid(G1)}/block", {"hours": 0, "reason": "x"}).status,
          post(oc, f"/api/admin/users/{uid(G1)}/block", {"hours": 9999, "reason": "x"}).status)
    print("guest tries to block owner/self:", post(gc, f"/api/admin/users/{uid(OWNER)}/block", {"hours": 1, "reason": "x"}).status)
    print("block ok:", post(oc, f"/api/admin/users/{uid(G1)}/block", {"hours": 2, "reason": "테스트 사유: 부적절한 요청"}).status)
    print("blocked items:", gc.request.get(B + "/api/private/items").status, gc.request.get(B + "/api/private/items").json().get("blocked", {}).get("reason"))
    print("blocked passkeys list / add:", gc.request.get(B + "/api/passkeys").status, post(gc, "/api/passkeys/add/options").status)
    print("blocked /api/me:", gc.request.get(B + "/api/me").json().get("blocked"))
    gp.reload(); gp.wait_for_selector("#blocked-panel:not([hidden])")
    print("blocked screen:", gp.inner_text("#blocked-reason"), "|", gp.inner_text("#blocked-until"),
          "| passkey panel hidden:", not gp.locator("#pk-panel").is_visible(), "| items on screen:", gp.locator(".item").count())

    # 문의
    gp.fill("#inq-text", "오해입니다. 확인 부탁드립니다."); gp.click("#inq-send")
    gp.wait_for_function("document.getElementById('inq-message').textContent.includes('남겼습니다')")
    print("inquiry sent:", gp.inner_text("#inq-message"))
    print("inquiry empty:", post(gc, "/api/inquiries", {"message": ""}).status)
    op.reload(); op.wait_for_selector("#inq-list li")
    print("owner sees inquiry:", op.locator("#inq-list li").first.inner_text().replace("\n", " | "))
    print("owner list shows status:", [x for x in op.locator("#admin-list .pk-meta").all_inner_texts() if "차단" in x])
    print("guest reads inquiries:", gc.request.get(B + "/api/admin/inquiries").status)

    # 차단 해제와 자동 만료
    print("unblock:", post(oc, f"/api/admin/users/{uid(G1)}/unblock").status, "items:", gc.request.get(B + "/api/private/items").status)
    post(oc, f"/api/admin/users/{uid(G1)}/block", {"hours": 1, "reason": "만료 테스트"})
    sql("UPDATE users SET blocked_until=? WHERE username=?", (int(time.time()) - 1, G1))
    print("after expiry items:", gc.request.get(B + "/api/private/items").status, "| me.blocked:", gc.request.get(B + "/api/me").json().get("blocked"))

    # 계정 삭제 (화면: confirm 자동 수락)
    dc, dp = person(b, G3)
    did = uid(G3)
    op.on("dialog", lambda d: d.accept()); op.reload(); op.wait_for_selector("#admin-list li")
    op.locator("#admin-list li", has_text=G3).get_by_role("button", name="계정 삭제").click(); op.wait_for_selector("#sheet[open]"); op.click("#sheet-ok")
    op.wait_for_function(f"![...document.querySelectorAll('#admin-list li')].some(l=>l.textContent.includes('{G3}'))", timeout=8000)
    print("deleted user rows left:", sql("SELECT COUNT(*) AS n FROM users WHERE id=?", (did,))[0]["n"],
          "| creds:", sql("SELECT COUNT(*) AS n FROM credentials WHERE user_id=?", (did,))[0]["n"],
          "| sessions:", sql("SELECT COUNT(*) AS n FROM sessions WHERE user_id=?", (did,))[0]["n"])
    print("deleted user's old session:", dc.request.get(B + "/api/me").status)
    print("delete owner:", oc.request.delete(B + f"/api/admin/users/{uid(OWNER)}").status, "| guest deletes:", gc.request.delete(B + f"/api/admin/users/{uid(G1)}").status)

    # 정리: 오래된 승인 대기만 삭제
    pc, pp = person(b, G2)
    sql("UPDATE users SET created_at=? WHERE username=?", (int(time.time()) - 8 * 86400, G2))
    r = post(oc, "/api/admin/cleanup", {"days": 7}).json()
    print("cleanup deleted:", r, "| remaining users:", [x["username"] for x in sql("SELECT username FROM users ORDER BY id")])
    b.close()
for r in sql("SELECT event, success, username, substr(detail,1,80) AS d FROM audit_log WHERE event LIKE 'admin_%' OR event LIKE 'inquiry%' OR event='blocked_request' ORDER BY id DESC LIMIT 12"):
    print(r)
srv.shutdown()
