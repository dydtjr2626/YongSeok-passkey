"""개발 중 확인용: Playwright 가상 인증기로 등록 흐름을 한 번 돌린다.
(제출용 증거가 아니다. 실제 기기 확인과는 별개다.)
서버가 http://localhost:5000 (RP_ID=localhost)에 떠 있어야 한다.
"""
import json
import sqlite3
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://localhost:5000"
DB = Path(__file__).resolve().parent.parent / "data" / "app.db"
user = f"tester{int(time.time()) % 100000}"


def db_rows(sql, args=()):
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    r = [dict(x) for x in c.execute(sql, args).fetchall()]
    c.close()
    return r


with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context()
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("WebAuthn.enable")
    auth = cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    aid = auth["authenticatorId"]

    # 1) 로그인 없이 비공개 API
    r = ctx.request.get(BASE + "/api/private/items")
    print("no-login items:", r.status)
    r = ctx.request.get(BASE + "/private")
    print("no-login /private:", r.status)

    # 2) 등록 흐름 (화면 조작)
    page.goto(BASE + "/login?all=1")
    page.fill("#username", user)
    page.fill("#pk-name", "가상 인증기")
    page.click("#register-btn")
    page.wait_for_url("**/private", timeout=15000)
    page.wait_for_function("document.getElementById('private-title').textContent!=='불러오는 중'")
    print("private title:", page.inner_text("#private-title"))
    print("items shown (non-owner, pending):", page.locator(".item").count())
    

    creds = ctx.request  # noqa
    print("virtual authenticator credentials:", len(cdp.send("WebAuthn.getCredentials", {"authenticatorId": aid})["credentials"]))

    # 3) 같은 이름으로 다시 등록 시도 -> 거부
    ctx2 = b.new_context()
    r = ctx2.request.post(BASE + "/api/register/options", data=json.dumps({"username": user}),
                          headers={"Content-Type": "application/json"})
    print("duplicate username options:", r.status)

    # 4) 로그인 상태에서 두 번째 패스키 추가 옵션: excludeCredentials 확인
    r = ctx.request.post(BASE + "/api/register/options", data=json.dumps({}),
                         headers={"Content-Type": "application/json"})
    j = r.json()
    print("add mode:", j.get("mode"), "excludeCredentials:", len(j["publicKey"]["excludeCredentials"]))

    # 5) 취소 시나리오: 가상 인증기를 검증 실패 상태로 만들어 취소를 흉내
    ctx3 = b.new_context()
    page3 = ctx3.new_page()
    cdp3 = ctx3.new_cdp_session(page3)
    cdp3.send("WebAuthn.enable")
    cdp3.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": False, "automaticPresenceSimulation": True}})
    cancel_user = user + "c"
    page3.goto(BASE + "/login?all=1")
    page3.fill("#username", cancel_user)
    page3.click("#register-btn")
    page3.wait_for_function("document.getElementById('message').textContent.length > 20 "
                            "&& !document.getElementById('message').textContent.includes('확인하세요')",
                            timeout=20000)
    print("cancel message:", page3.inner_text("#message"))
    print("users with cancel name:", len(db_rows("SELECT id FROM users WHERE username=?", (cancel_user,))))
    b.close()

print("--- DB ---")
print("users:", db_rows("SELECT id, username, length(user_handle) AS handle_len FROM users WHERE username=?", (user,)))
cr = db_rows("SELECT id, user_id, substr(credential_id,1,12) AS cid, length(public_key) AS pk_len, sign_count, transports,"
             " name, device_type, backed_up, aaguid, attestation_fmt FROM credentials WHERE user_id IN"
             " (SELECT id FROM users WHERE username=?)", (user,))
print("credentials:", cr)
print("credential columns:", [r["name"] for r in db_rows("PRAGMA table_info(credentials)")])
print("items for user:", len(db_rows("SELECT 1 FROM private_items WHERE user_id IN (SELECT id FROM users WHERE username=?)", (user,))))
print("--- audit_log ---")
for a in db_rows("SELECT event, success, username, ip, substr(user_agent,1,40) AS ua, device_type, backed_up,"
                 " substr(detail,1,200) AS detail FROM audit_log ORDER BY id DESC LIMIT 6"):
    print(a)
sys.exit(0)
