"""개발 중 확인용: 웹뷰 안내가 뜨는 조건과, 실패 기록의 webview 값. 실제 카카오톡에서 확인한 것이 아니다."""
import os, sys, threading, tempfile, sqlite3, json
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = 5006
tmp = tempfile.mkdtemp()
os.environ.update(RP_ID="localhost", ORIGIN=f"http://localhost:{PORT}", DB_PATH=os.path.join(tmp, "t.db"))
import app as appmod
from werkzeug.serving import make_server
srv = make_server("127.0.0.1", PORT, appmod.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright
B = f"http://localhost:{PORT}"
KAKAO = ("Mozilla/5.0 (Linux; Android 14; SM-S918N Build/UP1A.231005.007; wv) AppleWebKit/537.36 (KHTML, like Gecko) "
         "Version/4.0 Chrome/120.0.0.0 Mobile Safari/537.36 KAKAOTALK/10.4.0")
CHROME = ("Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Mobile Safari/537.36")
URLS = {"/login": ["#register-btn", "#login-btn"], "/approve#t=x": ["#login-btn"]}

with sync_playwright() as p:
    b = p.chromium.launch()
    for label, ua, strip in [("일반 Chrome UA", CHROME, False), ("카카오톡 웹뷰 UA(API 있음)", KAKAO, False),
                             ("일반 UA + PublicKeyCredential 없음", CHROME, True)]:
        ctx = b.new_context(user_agent=ua)
        if strip: ctx.add_init_script("delete window.PublicKeyCredential;")
        ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=B)
        for path, btns in URLS.items():
            pg = ctx.new_page(); pg.goto(B + path)
            vis = pg.locator("#env-notice").is_visible()
            dis = []
            for sel in btns:
                if pg.locator(sel).count():
                    dis.append(pg.locator(sel).first.is_disabled())
            print(f"{label:34s} {path:14s} 안내 표시={vis}  버튼 비활성={dis}")
            if vis and path == "/login" and not strip:
                pg.click("#env-copy"); pg.wait_for_function("document.getElementById('env-copied').textContent.length>0")
                print("   복사 안내:", pg.inner_text("#env-copied"), "| 클립보드:", pg.evaluate("navigator.clipboard.readText()"))
                print("   문구:", pg.inner_text("#env-notice p").strip())
            pg.close()
    b.close()

# 서버 기록: 검증 실패 시 webview 값
c = appmod.app.test_client()
for label, ua in [("웹뷰", KAKAO), ("일반", CHROME)]:
    c.post("/api/register/verify", json={"credential": {"id": "x", "response": {"clientDataJSON": "e30"}}}, headers={"User-Agent": ua})
    c.post("/api/login/verify", json={"credential": {"id": "x", "response": {"clientDataJSON": "e30"}}}, headers={"User-Agent": ua})
db = sqlite3.connect(os.path.join(tmp, "t.db"))
for r in db.execute("select event, success, substr(user_agent,1,40), detail from audit_log where event like '%verify' order by id"):
    d = json.loads(r[3]); print(r[0], r[1], r[2], "-> webview:", d.get("webview"), "| reason:", d.get("reason"))
srv.shutdown()
