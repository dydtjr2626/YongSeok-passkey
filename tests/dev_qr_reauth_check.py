"""개발 중 확인용(가상 인증기): QR로 로그인한 컴퓨터의 다시 확인(QR), 연속 작업 중에는 다시 묻지 않고 1분 쉬면 다시 묻는다.
QR에 들어가는 주소는 segno.make를 가로채서 얻는다(실제 QR을 읽는 것이 아니다)."""
import os, sys, threading, time, sqlite3, tempfile, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = 5008
t = int(time.time()) % 100000
OWNER, GUEST = f"own{t}", f"gst{t}"
tmp = tempfile.mkdtemp()
os.environ.update(RP_ID="localhost", ORIGIN=f"http://localhost:{PORT}", DB_PATH=os.path.join(tmp, "t.db"), ADMIN_USERNAME=OWNER)
import segno
captured = []
_orig = segno.make
segno.make = lambda data, **kw: (captured.append(data), _orig(data, **kw))[1]
import app as appmod
from werkzeug.serving import make_server
srv = make_server("127.0.0.1", PORT, appmod.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright
B = f"http://localhost:{PORT}"
H = {"Content-Type": "application/json"}
DB = os.path.join(tmp, "t.db")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"


def sql(q, a=()):
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    r = [dict(x) for x in c.execute(q, a).fetchall()]; c.commit(); c.close(); return r


def phone(b, name):
    ctx = b.new_context(); pg = ctx.new_page()
    cdp = ctx.new_cdp_session(pg); cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    pg.goto(B + "/login?all=1"); pg.fill("#username", name); pg.click("#register-btn"); pg.wait_for_url("**/private")
    pg.wait_for_function("document.getElementById('private-title').textContent!==''")
    return ctx, pg


def post(ctx, path, data=None, headers=None):
    return ctx.request.post(B + path, data=json.dumps(data or {}), headers={**H, **(headers or {})})


def poll(ctx, tok):
    r = ctx.request.get(B + "/api/qr/status", headers={"X-Poll-Token": tok})
    return r.status, r.json().get("status")


with sync_playwright() as p:
    b = p.chromium.launch()
    oc, op = phone(b, OWNER)                 # 핸드폰(패스키 있음)
    gc, gp = phone(b, GUEST)                 # 다른 계정의 핸드폰

    # 컴퓨터: QR로 로그인 (패스키 없는 기기)
    pc = b.new_context(user_agent=UA)
    j = post(pc, "/api/qr/start").json(); url = captured[-1]
    op.goto(url); op.wait_for_selector("#approve-panel:not([hidden])")
    print("login-QR approve screen: lead text removed:", op.locator(".hero .lead").count() == 0)
    op.click("#approve-btn"); op.wait_for_selector("#status.ok")
    print("success message:", op.inner_text("#status"))
    print("PC login poll:", poll(pc, j["poll_token"]), "| session via_qr:", sql("SELECT via_qr, reauth_until FROM sessions ORDER BY rowid DESC LIMIT 1"))
    print("PC: invite create ->", post(pc, "/api/admin/invites", {}).status, post(pc, "/api/admin/invites", {}).json().get("via"))

    # 다시 확인 QR 요청
    r1 = post(pc, "/api/qr/start", {"purpose": "reauth"}); j1 = r1.json(); url1 = captured[-1]
    print("reauth QR start:", r1.status, "| url:", url1.startswith(B + "/approve#t="))
    r2 = post(pc, "/api/qr/start", {"purpose": "reauth"})
    print("second QR right after (no cooldown now):", r2.status)
    j1 = {**j1}; url1 = captured[-2]  # 첫 번째 QR을 계속 쓴다
    print("anon/other cannot start reauth QR:", post(b.new_context(), "/api/qr/start", {"purpose": "reauth"}).status)
    print("pending:", poll(pc, j1["poll_token"]), "| other cookie polling:", b.new_context().request.get(B + "/api/qr/status", headers={"X-Poll-Token": j1["poll_token"]}).status)

    # 다른 계정이 승인하려 하면 거부
    gp.goto(url1); gp.wait_for_selector("#info-panel:not([hidden])")
    gp.wait_for_selector("#approve-panel:not([hidden])")
    gp.click("#approve-btn"); gp.wait_for_selector("#status.error")
    print("other account approves:", gp.inner_text("#status")[:50], "| still pending:", poll(pc, j1["poll_token"]))

    # 소유자 핸드폰: 로그인한 지 오래된 세션이라고 가정 -> 승인 때 패스키로 다시 확인(자동)
    sql("UPDATE sessions SET reauth_until=0, passkey_at=0")
    op.goto(url1); op.reload(); op.wait_for_selector("#info-panel:not([hidden])")
    print("reauth approve screen heading:", op.inner_text(".hero h1").replace("\n", " "), "| requester shown in info:", op.inner_text("#i-client"))
    op.wait_for_selector("#approve-panel:not([hidden])"); op.click("#approve-btn"); op.wait_for_selector("#status.ok", timeout=15000)
    print("approved on phone:", op.inner_text("#status"), "| passkey reauth logged:", [x["success"] for x in sql("SELECT success FROM audit_log WHERE event='reauth_verify'")])
    print("PC poll after approve:", poll(pc, j1["poll_token"]), "| again:", poll(pc, j1["poll_token"]))
    # 연속 작업: QR 없이 계속 된다
    seq = [post(pc, "/api/admin/invites", {}).status for _ in range(3)]
    print("PC: 3 invites in a row without another QR:", seq)
    sql("UPDATE sessions SET reauth_until=? WHERE via_qr=1", (int(time.time()) + 5,))
    post(pc, "/api/admin/invites", {})
    left = sql("SELECT reauth_until-? AS left FROM sessions WHERE via_qr=1", (int(time.time()),))[0]["left"]
    print("window restarted to ~60 s after an action:", 55 <= left <= 61, left)
    sql("UPDATE sessions SET reauth_until=? WHERE via_qr=1", (int(time.time()) - 1,))
    r = post(pc, "/api/admin/invites", {})
    print("after 1 idle minute -> asks again:", r.status, r.json().get("reauth_required"), r.json().get("via"))
    print("approve replay:", op.evaluate("""async (t)=>{const r=await fetch('/api/qr/approve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:t})});return r.status}""", url1.split('#t=')[1]))


    # 화면 전체 흐름: PC가 삭제를 누르면 QR 창이 뜨고, 핸드폰이 승인하면 이어진다
    sql("UPDATE sessions SET reauth_until=0")
    pcpg = pc.new_page(); pcpg.goto(B + "/private"); pcpg.wait_for_selector("#admin-list li")
    sql("UPDATE sessions SET reauth_until=0")
    pcpg.locator("#admin-list li", has_text=GUEST).get_by_role("button", name="계정 삭제").click()
    pcpg.wait_for_selector("#sheet[open]"); pcpg.click("#sheet-ok")
    pcpg.wait_for_selector("dialog.sheet[open] .qr-box svg", timeout=10000)
    print("PC shows QR dialog:", pcpg.locator("dialog.sheet[open] h2").last.inner_text(), "| description paragraphs:", pcpg.locator("dialog.sheet[open] .sub").count(), "| countdown:", pcpg.locator("dialog.sheet[open] .countdown").inner_text())
    url2 = captured[-1]
    op.goto(url2); op.reload(); op.wait_for_selector("#approve-panel:not([hidden])")
    sql("UPDATE sessions SET passkey_at=? WHERE via_qr=0 AND user_id=(SELECT id FROM users WHERE username=?)", (int(time.time()), OWNER))
    op.click("#approve-btn"); op.wait_for_selector("#status.ok", timeout=15000)
    pcpg.wait_for_function(f"![...document.querySelectorAll('#admin-list li')].some(l=>l.textContent.includes('{GUEST}'))", timeout=20000)
    print("PC: dialog closed and delete continued -> guest gone:", len(sql("SELECT id FROM users WHERE username=?", (GUEST,))) == 0)
    # 1분 쉰 뒤에는 다시 QR 창이 뜬다
    sql("UPDATE sessions SET reauth_until=0")
    pcpg.reload(); pcpg.wait_for_selector("#invite-make")
    pcpg.click("#invite-make"); pcpg.wait_for_selector("dialog.sheet[open] .qr-box svg", timeout=10000)
    print("PC invite after idle: QR dialog opens again:", True)
    pcpg.click("dialog.sheet[open] button"); pcpg.wait_for_timeout(300)
    print("cancel -> message:", pcpg.inner_text("#invite-result")[:40])
    # 여러 링크를 연달아 만들면 화면에 모두 쌓인다
    sql("UPDATE sessions SET reauth_until=? WHERE via_qr=1", (int(time.time()) + 50,))
    pcpg.click("#invite-make"); pcpg.wait_for_selector("#invite-box input"); pcpg.click("#invite-make"); pcpg.wait_for_function("document.querySelectorAll('#invite-box input').length>=2", timeout=8000)
    vals = pcpg.locator("#invite-box input").evaluate_all("els=>els.map(e=>e.value)"); print("labels:", pcpg.locator("#invite-box .pk-name").all_inner_texts(), "| list titles:", pcpg.locator("#invite-list .pk-name").all_inner_texts()[:4])
    print("PC shows both links, distinct:", len(vals), len(set(vals)) == len(vals))
    b.close()
for r in sql("SELECT event, success, username, substr(detail,1,90) AS d FROM audit_log WHERE event IN ('qr_reauth') OR (event='qr_start' AND detail LIKE '%reauth%') OR (event='qr_approve' AND success=0) ORDER BY id"):
    print(r)
srv.shutdown()
