"""개발 중 확인용(가상 인증기): 초대 링크, 가입 한도, 다시 확인, 패스키 이름 바꾸기, 접속 기록."""
import os, sys, threading, time, sqlite3, tempfile, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = 5007
t = int(time.time()) % 100000
OWNER, G1, G2, INV1, INV2, G3 = f"own{t}", f"gst{t}", f"gtw{t}", f"inv{t}", f"ivb{t}", f"cap{t}"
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


def auth(ctx, pg, verified=True):
    cdp = ctx.new_cdp_session(pg); cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": verified, "automaticPresenceSimulation": True}})


def person(b, name):
    ctx = b.new_context(); pg = ctx.new_page(); auth(ctx, pg)
    pg.goto(B + "/login?all=1"); pg.fill("#username", name); pg.click("#register-btn"); pg.wait_for_url("**/private")
    pg.wait_for_function("document.getElementById('private-title').textContent!==''")
    return ctx, pg


def req(ctx, method, path, data=None):
    if method == "get":
        return ctx.request.get(B + path)
    f = getattr(ctx.request, method)
    return f(B + path, data=json.dumps(data if data is not None else {}), headers=H)


def uid(n):
    return sql("SELECT id FROM users WHERE username=?", (n,))[0]["id"]


with sync_playwright() as p:
    b = p.chromium.launch()
    oc, op = person(b, OWNER)
    print("== 1. invite link")
    r = req(oc, "post", "/api/admin/invites", {"hours": 24}); j = r.json()
    print("create:", r.status, "| url form ok:", j["url"].startswith(B + "/invite#t="))
    print("hours 0 / 1000:", req(oc, "post", "/api/admin/invites", {"hours": 0}).status, req(oc, "post", "/api/admin/invites", {"hours": 1000}).status)
    url = j["url"]; tok = url.split("#t=")[1]
    print("DB stores hash only:", len(sql("SELECT token_hash FROM invites ORDER BY id")[0]["token_hash"]) == 64, "| token text in DB:", tok in json.dumps(sql("SELECT * FROM invites")))
    anon = b.new_context()
    print("anon cannot create invite:", req(anon, "post", "/api/admin/invites", {}).status)
    cc = b.new_context(); cp = cc.new_page(); auth(cc, cp, verified=False)
    cp.goto(url); cp.wait_for_selector("#invite-panel:not([hidden])")
    cp.fill("#username", INV1); cp.click("#register-btn")
    cp.wait_for_function("document.getElementById('message').textContent.includes('취소')", timeout=20000)
    print("cancelled registration:", cp.inner_text("#message")[:30], "| users named:", len(sql("SELECT id FROM users WHERE username=?", (INV1,))),
          "| invite still valid:", req(anon, "post", "/api/invite/info", {"token": tok}).status)
    ic = b.new_context(); ip = ic.new_page(); auth(ic, ip)
    ip.goto(url); ip.wait_for_selector("#invite-panel:not([hidden])")
    ip.fill("#username", INV1); ip.click("#register-btn"); ip.wait_for_url("**/private")
    ip.wait_for_selector(".item")
    print("invited user approved, sees items:", ip.locator(".item").count(), "| row:", sql("SELECT approved, role FROM users WHERE username=?", (INV1,)))
    print("invite reuse: info", req(anon, "post", "/api/invite/info", {"token": tok}).status, "| options", req(anon, "post", "/api/register/options", {"username": INV2, "invite": tok}).status)
    r2 = req(oc, "post", "/api/admin/invites", {"hours": 1}).json(); t2 = r2["url"].split("#t=")[1]
    sql("UPDATE invites SET expires_at=? WHERE used=0", (int(time.time()) - 1,))
    print("expired invite:", req(anon, "post", "/api/invite/info", {"token": t2}).status)
    r3 = req(oc, "post", "/api/admin/invites", {"hours": 1}).json(); t3 = r3["url"].split("#t=")[1]
    iid = sql("SELECT id FROM invites WHERE used=0 AND expires_at>?", (int(time.time()),))[0]["id"]
    print("revoke:", oc.request.delete(B + f"/api/admin/invites/{iid}").status, "| info after:", req(anon, "post", "/api/invite/info", {"token": t3}).status)
    print("bad token info:", req(anon, "post", "/api/invite/info", {"token": "nope"}).status)

    print("== 2. no signup limit: two ordinary signups both work, pending")
    g1, g1p = person(b, G1)
    g2, g2p = person(b, G2)
    print("signups:", sql("SELECT username, approved FROM users WHERE username IN (?,?) ORDER BY id", (G1, G2)), "| settings API gone:", oc.request.get(B + "/api/admin/settings").status)

    print("== 3. passkey re-confirmation")
    gid = uid(G1)
    sql("UPDATE sessions SET reauth_until=0")
    for label, r in [("delete user", oc.request.delete(B + f"/api/admin/users/{gid}")),
                     ("cleanup", req(oc, "post", "/api/admin/cleanup", {"days": 7})),
                     ("create invite", req(oc, "post", "/api/admin/invites", {"hours": 1}))]:
        print(f"  {label} without recent passkey:", r.status, r.json().get("reauth_required"))
    print("  delete own non-last passkey path (invited user has 1 passkey) -> reauth first:", ic.request.delete(B + "/api/passkeys/999").status)
    print("  non-sensitive (approve) still works:", req(oc, "post", f"/api/admin/users/{gid}/approve").status)
    op.reload(); op.wait_for_selector("#admin-list li")
    op.locator("#admin-list li", has_text=G1).get_by_role("button", name="계정 삭제").click()
    op.wait_for_selector("#sheet[open]"); op.click("#sheet-ok")
    op.wait_for_function(f"![...document.querySelectorAll('#admin-list li')].some(l=>l.textContent.includes('{G1}'))", timeout=15000)
    print("  UI delete after auto re-confirm -> user gone:", len(sql("SELECT id FROM users WHERE username=?", (G1,))) == 0,
          "| reauth_verify logged:", [r["success"] for r in sql("SELECT success FROM audit_log WHERE event='reauth_verify'")])
    print("  session fresh after:", sql("SELECT reauth_until>? AS fresh FROM sessions WHERE user_id=?", (int(time.time()), uid(OWNER))))
    ctx_other, _ = person(b, G3 + "x")
    req(ctx_other, "post", "/api/reauth/options")
    print("  reauth verify with fake assertion:", req(ctx_other, "post", "/api/reauth/verify", {"credential": {"id": "x", "response": {"clientDataJSON": "e30"}}}).status)
    print("  reauth anon:", req(anon, "post", "/api/reauth/options").status)

    print("== 4. rename passkey")
    cid = sql("SELECT c.id AS id FROM credentials c JOIN users u ON u.id=c.user_id WHERE u.username=?", (INV1,))[0]["id"]
    print("  other's passkey:", req(oc, "patch", f"/api/passkeys/{cid}", {"name": "x"}).status, "| too long:", req(ic, "patch", f"/api/passkeys/{cid}", {"name": "a" * 31}).status,
          "| empty:", req(ic, "patch", f"/api/passkeys/{cid}", {"name": " "}).status)
    ip.reload(); ip.wait_for_selector("#pk-list li")
    ip.locator("#pk-list li").first.get_by_role("button", name="이름 바꾸기").click()
    ip.wait_for_selector("#sheet[open]"); ip.fill("#sheet-fields input", "내 아이폰"); ip.click("#sheet-ok")
    ip.wait_for_function("document.querySelector('#pk-list .pk-name').textContent==='내 아이폰'", timeout=8000)
    print("  UI rename ->", ip.locator("#pk-list .pk-name").all_inner_texts(), "| DB:", sql("SELECT name FROM credentials WHERE id=?", (cid,))[0]["name"])

    print("== 5. activity log")
    ip.reload(); ip.wait_for_selector("#my-act-list li")
    mine = ip.locator("#my-act-list li").all_inner_texts()
    print("  invited user's own log:", [x.split("\n")[0] for x in mine][:5], "| mentions other users:", any(OWNER in x or G1 in x for x in mine))
    a = oc.request.get(B + "/api/admin/activity").json()["activity"]
    print("  owner sees all:", sorted({x["username"] for x in a if x["username"]}), "| fields:", sorted(a[0].keys()))
    f = oc.request.get(B + f"/api/admin/activity?user_id={uid(INV1)}").json()["activity"]
    print("  owner filter by user:", {x["username"] for x in f})
    print("  invited user calls admin activity:", ic.request.get(B + "/api/admin/activity").status, "| anon my activity:", anon.request.get(B + "/api/my/activity").status)
    print("  no token/signature text in log output:", all("signature" not in json.dumps(x).lower() and "token" not in json.dumps(x).lower() for x in a))
    req(oc, "post", f"/api/admin/users/{uid(INV1)}/block", {"hours": 1, "reason": "test"})
    print("  blocked user my activity:", ic.request.get(B + "/api/my/activity").status)
    b.close()
print("--- audit (new events) ---")
for r in sql("SELECT event, success, username, substr(detail,1,70) AS d FROM audit_log WHERE event IN ('invite_create','invite_revoke','reauth_verify','passkey_rename') OR (event='register_verify' AND success=0) ORDER BY id"):
    print(r)
srv.shutdown()
