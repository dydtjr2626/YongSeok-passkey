"""개발 중 확인용(가상 인증기): 계정이 없는 사람이 컴퓨터의 QR을 찍고, 핸드폰에서 패스키를 만든 뒤 바로 승인한다."""
import os, sys, threading, time, sqlite3, tempfile, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = 5009
t = int(time.time()) % 100000
OWNER, NEW = f"own{t}", f"new{t}"
tmp = tempfile.mkdtemp()
os.environ.update(RP_ID="localhost", ORIGIN=f"http://localhost:{PORT}", DB_PATH=os.path.join(tmp, "t.db"), ADMIN_USERNAME=OWNER)
import segno
cap = []
_o = segno.make
segno.make = lambda d, **k: (cap.append(d), _o(d, **k))[1]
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


def with_auth(b):
    ctx = b.new_context(); pg = ctx.new_page()
    cdp = ctx.new_cdp_session(pg); cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    return ctx, pg


with sync_playwright() as p:
    b = p.chromium.launch()
    oc, op = with_auth(b)
    op.goto(B + "/login?all=1"); op.fill("#username", OWNER); op.click("#register-btn"); op.wait_for_url("**/private")
    pc = b.new_context()
    j = pc.request.post(B + "/api/qr/start", data="{}", headers=H).json(); url = cap[-1]
    nc, np_ = with_auth(b)        # 계정도 패스키도 없는 새 핸드폰
    np_.goto(url); np_.wait_for_selector("#login-panel:not([hidden])")
    print("new phone sees login + 'first time' button:", np_.locator("#reg-toggle").is_visible(), "| register panel hidden:", not np_.locator("#register-panel").is_visible())
    np_.click("#reg-toggle"); np_.wait_for_selector("#register-panel:not([hidden])")
    np_.fill("#username", NEW); np_.fill("#pk-name", "새 핸드폰"); np_.click("#register-btn")
    np_.wait_for_selector("#approve-panel:not([hidden])", timeout=15000)
    print("after creating: stays on approve page, who =", np_.inner_text("#who"), "| url:", np_.url.split('#')[0].replace(B, ""))
    np_.click("#approve-btn"); np_.wait_for_selector("#status.ok"); print("approve message:", np_.inner_text("#status"))
    r = pc.request.get(B + "/api/qr/status", headers={"X-Poll-Token": j["poll_token"]})
    me = pc.request.get(B + "/api/me").json()
    print("PC poll:", r.status, r.json().get("status"), "| PC is:", me.get("username"), "| approved:", me.get("approved"), "| items:", pc.request.get(B + "/api/private/items").status)
    print("account row:", sql("SELECT username, role, approved FROM users WHERE username=?", (NEW,)), "| passkeys:", sql("SELECT COUNT(*) AS n FROM credentials c JOIN users u ON u.id=c.user_id WHERE u.username=?", (NEW,))[0]["n"])
    b.close()
srv.shutdown()
