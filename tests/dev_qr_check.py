"""개발 중 확인용(가상 인증기): QR 로그인 흐름.
서버를 이 프로세스 안에서 띄워, QR에 들어가는 주소를 가로챈다(실제 QR을 읽는 대신).
실제 핸드폰으로 QR을 찍는 확인과는 별개다."""
import os, sys, threading, time, sqlite3, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = 5002
tmp = tempfile.mkdtemp()
_t = int(time.time()) % 100000
os.environ["ADMIN_USERNAME"] = f"qra{_t}"
os.environ.update(RP_ID="localhost", ORIGIN=f"http://localhost:{PORT}", DB_PATH=os.path.join(tmp, "t.db"))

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


def sql(q, a=()):
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    r = [dict(x) for x in c.execute(q, a).fetchall()]; c.commit(); c.close(); return r


def phone(browser, name):
    ctx = browser.new_context()
    pg = ctx.new_page()
    cdp = ctx.new_cdp_session(pg)
    cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    pg.goto(B + "/login?all=1"); pg.fill("#username", name); pg.click("#register-btn")
    pg.wait_for_url("**/private"); pg.wait_for_function("document.getElementById('private-title').textContent!=='불러오는 중'")
    pg.click("#logout-btn"); pg.wait_for_url("**/login")
    return ctx, pg


def new_qr(pc):
    n = len(captured)
    j = pc.request.post(B + "/api/qr/start", data="{}", headers=H).json()
    return captured[n].split("#t=")[1], j["poll_token"]


def st(ctx, poll):
    r = ctx.request.get(B + "/api/qr/status", headers={"X-Poll-Token": poll})
    return r.status, r.json().get("status")


t = _t
A, C = f"qra{t}", f"qrb{t}"
with sync_playwright() as p:
    b = p.chromium.launch()
    phA_ctx, phA = phone(b, A)
    phB_ctx, phB = phone(b, C)
    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36"

    # 1) 화면 전체 흐름: PC가 QR 표시 -> 핸드폰이 열어 로그인 후 승인 -> PC가 자동 이동
    pc = b.new_context(user_agent=ua); pcpg = pc.new_page()
    pcpg.goto(B + "/login?all=1"); pcpg.click("#qr-btn"); pcpg.wait_for_selector("#qr-box svg")
    url = captured[-1]
    print("QR url uses ORIGIN and fragment token:", url.startswith(B + "/approve#t="))
    print("PC before approval -> items:", pc.request.get(B + "/api/private/items").status)
    phA.goto(url)
    phA.wait_for_selector("#info-panel:not([hidden])")
    print("approve screen shows:", phA.inner_text("#i-client"), "|", phA.inner_text("#i-ip"))
    print("login panel visible before login:", phA.locator("#login-panel").is_visible(),
          "| approve panel visible:", phA.locator("#approve-panel").is_visible())
    phA.fill("#login-username", A); phA.click("#login-btn")
    phA.wait_for_selector("#approve-panel:not([hidden])")
    phA.click("#approve-btn")
    phA.wait_for_selector("#status.ok")
    pcpg.wait_for_url("**/private", timeout=15000)
    pcpg.wait_for_function("document.getElementById('private-title').textContent!=='불러오는 중'")
    print("PC logged in as:", pcpg.inner_text("#private-title"))

    # 2) 승인 전에는 세션이 없다 / 승인 없이 토큰만으로 PC 세션을 받을 수 없다
    pc2 = b.new_context(user_agent=ua)
    tok, poll = new_qr(pc2)
    print("pending:", st(pc2, poll), "| items:", pc2.request.get(B + "/api/private/items").status)
    print("token used as poll secret:", st(pc2, tok))
    # 로그인 없이 승인 시도
    anon = b.new_context()
    print("approve without login:", anon.request.post(B + "/api/qr/approve", data=f'{{"token":"{tok}"}}', headers=H).status)
    print("still pending / no session:", st(pc2, poll), pc2.request.get(B + "/api/private/items").status)

    # 3) 다른 계정(B)이 승인하면 B의 자료만 보인다
    phB.goto(url.replace(url.split("#t=")[1], tok))
    phB.fill("#login-username", C); phB.click("#login-btn")
    phB.wait_for_selector("#approve-panel:not([hidden])"); phB.click("#approve-btn"); phB.wait_for_selector("#status.ok")
    s = st(pc2, poll)
    j = pc2.request.get(B + "/api/me").json()
    print("after B approves:", s, "| user:", j.get("username"), "| approved(owner data):", j.get("approved"),
          "| items status:", pc2.request.get(B + "/api/private/items").status)
    # 4) 이미 쓴 요청
    print("poll again (used):", st(pc2, poll))
    print("approve again (used):", phB.evaluate("""async (t)=>{const r=await fetch('/api/qr/approve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:t})});return r.status}""", tok))
    print("info on used:", pc2.request.post(B + "/api/qr/info", data=f'{{"token":"{tok}"}}', headers=H).status)

    # 5) 만료
    pc3 = b.new_context(user_agent=ua)
    tok3, poll3 = new_qr(pc3)
    sql("UPDATE qr_requests SET expires_at = ? WHERE poll_hash IS NOT NULL AND status='pending'", (int(time.time()) - 1,))
    print("expired poll:", st(pc3, poll3))
    print("approve expired:", phA.evaluate("""async (t)=>{const r=await fetch('/api/qr/approve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:t})});return r.status}""", tok3))
    # 승인 뒤 만료되면 세션을 주지 않는다
    pc4 = b.new_context(user_agent=ua); tok4, poll4 = new_qr(pc4)
    print("approve ok:", phA.evaluate("""async (t)=>{const r=await fetch('/api/qr/approve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:t})});return r.status}""", tok4))
    sql("UPDATE qr_requests SET expires_at = ? WHERE status='approved'", (int(time.time()) - 1,))
    print("approved-but-expired poll:", st(pc4, poll4), "| items:", pc4.request.get(B + "/api/private/items").status)
    b.close()

print("--- DB: 저장된 토큰은 해시뿐 ---")
for r in sql("SELECT length(token_hash) AS th, length(poll_hash) AS ph, status, used, created_ip, substr(created_ua,1,30) AS ua FROM qr_requests ORDER BY id"):
    print(r)
print("--- audit (qr) ---")
for r in sql("SELECT event, success, username, substr(detail,1,90) AS d FROM audit_log WHERE event LIKE 'qr_%' ORDER BY id"):
    print(r)
srv.shutdown()
