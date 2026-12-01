"""개발 중 확인용(가상 인증기): 패스키 두 개 등록, 하나 삭제, 남은 것으로 로그인, 마지막 삭제 거부."""
import os, sys, threading, time, sqlite3, tempfile, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = 5003
tmp = tempfile.mkdtemp()
u = f"pk{int(time.time()) % 100000}"
os.environ["ADMIN_USERNAME"] = u  # 첫 계정이 소유자여야 패스키 화면이 보인다
os.environ.update(RP_ID="localhost", ORIGIN=f"http://localhost:{PORT}", DB_PATH=os.path.join(tmp, "t.db"))
import app as appmod
from werkzeug.serving import make_server
srv = make_server("127.0.0.1", PORT, appmod.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright
B = f"http://localhost:{PORT}"
DB = os.path.join(tmp, "t.db")


def sql(q, a=()):
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    r = [dict(x) for x in c.execute(q, a).fetchall()]; c.close(); return r


def ctx_with_auth(b):
    ctx = b.new_context(); pg = ctx.new_page()
    cdp = ctx.new_cdp_session(pg); cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    return ctx, pg


def logs_in(pg, name):
    pg.goto(B + "/login?all=1"); pg.fill("#login-username", name); pg.click("#login-btn")
    try:
        pg.wait_for_url("**/private", timeout=8000); return True
    except Exception:
        return False


with sync_playwright() as p:
    b = p.chromium.launch()
    c1, p1 = ctx_with_auth(b)
    p1.goto(B + "/login?all=1"); p1.fill("#username", u); p1.fill("#pk-name", "첫째"); p1.click("#register-btn")
    p1.wait_for_url("**/private"); p1.wait_for_selector("#pk-list li")
    print("list after 1st:", p1.locator("#pk-list .pk-name").all_inner_texts(), "|", p1.locator("#pk-list .pk-meta").all_inner_texts())

    # 같은 인증기에 또 추가 -> excludeCredentials 때문에 거부(중복 등록 방지)
    p1.fill("#pk-name", "중복"); p1.click("#pk-add")
    p1.wait_for_function("document.getElementById('message').textContent.includes('이미')", timeout=8000)
    print("same authenticator add:", p1.inner_text("#message"), "| count:", p1.locator("#pk-list li").count())

    # 다른 인증기(c2)에서 같은 계정의 세션으로 두 번째 추가
    c2, p2 = ctx_with_auth(b)
    c2.add_cookies([x for x in c1.cookies() if x["name"] == "session"])
    p2.goto(B + "/private"); p2.wait_for_selector("#pk-list li")
    p2.fill("#pk-name", "둘째"); p2.click("#pk-add")
    p2.wait_for_function("document.querySelectorAll('#pk-list li').length === 2", timeout=10000)
    print("after add:", p2.locator("#pk-list .pk-name").all_inner_texts())
    print("DB creds:", [(r["name"], r["device_type"]) for r in sql("SELECT name, device_type FROM credentials")])

    # 첫째 삭제 (화면)
    p1.on("dialog", lambda d: d.accept()); p2.on("dialog", lambda d: d.accept())
    p1.reload(); p1.wait_for_selector("#pk-list li")
    p1.locator("#pk-list li", has_text="첫째").locator(".pk-del").click(); p1.wait_for_selector("#sheet[open]"); p1.click("#sheet-ok")
    p1.wait_for_function("document.querySelectorAll('#pk-list li').length === 1", timeout=8000)
    print("after delete:", p1.locator("#pk-list .pk-name").all_inner_texts(), "|", p1.inner_text("#message"))

    # 로그아웃 후: 지운 패스키(c1 인증기)로는 실패, 남은 패스키(c2 인증기)로는 성공
    p1.click("#logout-btn"); p1.wait_for_url("**/login")
    print("login with deleted passkey:", "success" if logs_in(p1, u) else "fail")
    print("  message:", p1.inner_text("#login-message"))
    # 서버 쪽 확인: 허용 목록을 비워 인증기가 지운 패스키로 서명하게 하고 서버에 보낸다
    p1.goto(B + "/login?all=1")
    res = p1.evaluate("""async (name) => {
      const post = (u,d)=>fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)}).then(r=>r.json().then(j=>[r.status,j]));
      const b64=s=>{s=s.replace(/-/g,'+').replace(/_/g,'/');s+='='.repeat((4-s.length%4)%4);return Uint8Array.from(atob(s),c=>c.charCodeAt(0)).buffer};
      const u=s=>btoa(String.fromCharCode(...new Uint8Array(s))).replace(/[+]/g,'-').replace(/[/]/g,'_').replace(/=+$/,'');
      const [,o]=await post('/api/login/options',{username:name});
      const pk=o.publicKey; pk.challenge=b64(pk.challenge); pk.allowCredentials=[];
      const c=await navigator.credentials.get({publicKey:pk}); const r=c.response;
      return (await post('/api/login/verify',{credential:{id:c.id,rawId:u(c.rawId),type:c.type,clientExtensionResults:{},response:{clientDataJSON:u(r.clientDataJSON),authenticatorData:u(r.authenticatorData),signature:u(r.signature)}}}))[0];
    }""", u)
    print("  server rejects signature from deleted passkey:", res)
    p2.click("#logout-btn"); p2.wait_for_url("**/login")
    print("login with remaining passkey:", "success" if logs_in(p2, u) else "fail")

    # 마지막 하나 삭제 시도
    p2.wait_for_selector("#pk-list li")
    p2.locator("#pk-list li").first.locator(".pk-del").click(); p2.wait_for_selector("#sheet[open]"); p2.click("#sheet-ok")
    p2.wait_for_function("document.getElementById('message').textContent.includes('마지막')", timeout=8000)
    print("delete last:", p2.inner_text("#message"), "| remaining:", p2.locator("#pk-list li").count())

    # 남의 패스키 번호로 삭제 시도 / 로그인 없이
    other = f"{u}x"
    c3, p3 = ctx_with_auth(b)
    p3.goto(B + "/login?all=1"); p3.fill("#username", other); p3.click("#register-btn"); p3.wait_for_url("**/private")
    mine = sql("SELECT c.id AS id FROM credentials c JOIN users u ON u.id=c.user_id WHERE u.username=?", (u,))[0]["id"]
    r = c3.request.delete(B + f"/api/passkeys/{mine}")
    print("delete other's passkey:", r.status, "| still exists:", len(sql("SELECT id FROM credentials WHERE id=?", (mine,))) == 1)
    print("delete without login:", b.new_context().request.delete(B + f"/api/passkeys/{mine}").status)
    print("list without login:", b.new_context().request.get(B + "/api/passkeys").status)
    b.close()
print("--- audit ---")
for r in sql("SELECT event, success, username, substr(detail,1,80) AS d FROM audit_log WHERE event LIKE 'passkey_%' OR event='register_verify' ORDER BY id"):
    print(r)
srv.shutdown()
