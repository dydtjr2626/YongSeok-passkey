"""개발 중 확인용(가상 인증기): 소유자 승인 구조.
소유자만 자료를 가지고, 승인된 계정만 그 자료를 보며, 승인 취소 즉시 막히는지 본다."""
import os, sys, threading, time, sqlite3, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = 5004
t = int(time.time()) % 100000
OWNER, V1, V2 = f"owner{t}", f"guest{t}", f"other{t}"
tmp = tempfile.mkdtemp()
os.environ.update(RP_ID="localhost", ORIGIN=f"http://localhost:{PORT}", DB_PATH=os.path.join(tmp, "t.db"),
                  ADMIN_USERNAME=OWNER)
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
    r = [dict(x) for x in c.execute(q, a).fetchall()]; c.close(); return r


def person(b, name):
    ctx = b.new_context(); pg = ctx.new_page()
    cdp = ctx.new_cdp_session(pg); cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    pg.goto(B + "/login?all=1"); pg.fill("#username", name); pg.click("#register-btn"); pg.wait_for_url("**/private")
    pg.wait_for_function("document.getElementById('private-title').textContent!=='불러오는 중'")
    return ctx, pg


with sync_playwright() as p:
    b = p.chromium.launch()
    # 소유자가 아닌 사람이 먼저 가입해도 소유자 이름을 가질 수 없다는 건 이름이 달라서 해당 없음. 소유자 가입:
    oc, op = person(b, OWNER)
    print("owner is_admin / approved:", oc.request.get(B + "/api/me").json())
    print("owner items:", len(oc.request.get(B + "/api/private/items").json()["items"]))
    op.wait_for_selector("#admin-panel:not([hidden])")

    gc, gp = person(b, V1)
    oc2, op2 = person(b, V2)
    print("guest /api/me:", gc.request.get(B + "/api/me").json())
    r = gc.request.get(B + "/api/private/items")
    print("unapproved guest items:", r.status, "| pending panel shown:", gp.locator("#pending-panel").is_visible(),
          "| items on screen:", gp.locator(".item").count(), "| admin panel hidden:", not gp.locator("#admin-panel").is_visible(), "| passkey panel hidden:", not gp.locator("#pk-panel").is_visible())
    print("guest calls admin list:", gc.request.get(B + "/api/admin/users").status)
    gid = sql("SELECT id FROM users WHERE username=?", (V1,))[0]["id"]
    print("guest self-approve:", gc.request.post(B + f"/api/admin/users/{gid}/approve", data="{}", headers=H).status)
    print("anon admin list:", b.new_context().request.get(B + "/api/admin/users").status)

    # 소유자가 화면에서 승인
    op.reload(); op.wait_for_selector("#admin-list li")
    print("admin list:", op.locator("#admin-list li .pk-name").all_inner_texts())
    op.locator("#admin-list li", has_text=V1).get_by_role("button", name="승인", exact=True).click()
    op.wait_for_function(f"[...document.querySelectorAll('#admin-list li')].find(l=>l.textContent.includes('{V1}')).textContent.includes('승인됨')", timeout=8000)

    r = gc.request.get(B + "/api/private/items"); j = r.json()
    print("approved guest items:", r.status, len(j["items"]), "| owner's data (title has owner name):",
          all(OWNER in i["title"] for i in j["items"]))
    gp.reload(); gp.wait_for_selector(".item")
    print("approved guest sees on screen:", gp.locator(".item").count(), "items | other guest still:", oc2.request.get(B + "/api/private/items").status)

    # 승인 취소 -> 같은 세션으로도 즉시 막힘
    op.locator("#admin-list li", has_text=V1).get_by_role("button", name="승인 취소").click()
    op.wait_for_function(f"[...document.querySelectorAll('#admin-list li')].find(l=>l.textContent.includes('{V1}')).textContent.includes('승인 대기')", timeout=8000)
    print("after revoke, same session:", gc.request.get(B + "/api/private/items").status)
    print("owner cannot be revoked:", oc.request.post(B + f"/api/admin/users/{sql('SELECT id FROM users WHERE username=?',(OWNER,))[0]['id']}/revoke", data="{}", headers=H).status)
    b.close()
print("roles:", sql("SELECT username, role, approved FROM users ORDER BY id"))
print("items owners:", sql("SELECT u.username, COUNT(*) AS n FROM private_items i JOIN users u ON u.id=i.user_id GROUP BY u.username"))
for r in sql("SELECT event, success, username, substr(detail,1,70) AS d FROM audit_log WHERE event LIKE 'admin_%' OR event='private_items' ORDER BY id"):
    print(r)
srv.shutdown()
