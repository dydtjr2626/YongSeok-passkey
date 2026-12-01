"""개발 중 확인용: 가상 인증기로 로그인, 로그아웃, 세션 폐기, 챌린지 재사용, 다른 계정 분리를 본다.
서버가 http://localhost:5001 (RP_ID=localhost)에 떠 있어야 한다."""
import json, time
from playwright.sync_api import sync_playwright

B = "http://localhost:5001"
H = {"Content-Type": "application/json"}
t = int(time.time()) % 100000
A, C = f"alice{t}", f"bob{t}"


def new_user(browser, name):
    ctx = browser.new_context()
    pg = ctx.new_page()
    cdp = ctx.new_cdp_session(pg)
    cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    pg.goto(B + "/login?all=1")
    pg.fill("#username", name)
    pg.click("#register-btn")
    pg.wait_for_url("**/private")
    pg.wait_for_function("document.getElementById('private-title').textContent!=='불러오는 중'")
    return ctx, pg


with sync_playwright() as p:
    b = p.chromium.launch()
    ctxA, pgA = new_user(b, A)
    ctxB, pgB = new_user(b, C)

    # 로그아웃 -> 같은 쿠키로 요청
    cookie = [c for c in ctxA.cookies() if c["name"] == "session"][0]["value"]
    pgA.click("#logout-btn")
    pgA.wait_for_url("**/login")
    r = b.new_context().request.get(B + "/api/private/items", headers={"Cookie": f"session={cookie}"})
    print("old session after logout:", r.status)
    print("items after logout (A ctx):", ctxA.request.get(B + "/api/private/items").status)

    # 로그인 (화면)
    pgA.fill("#login-username", A)
    pgA.click("#login-btn")
    pgA.wait_for_url("**/private")
    pgA.wait_for_function("document.getElementById('private-title').textContent!=='불러오는 중'")
    print("login ok:", pgA.inner_text("#private-title"))

    # 다른 계정 이름으로 A의 인증기 사용 시도: B 이름으로 options 받고 A 인증기로 서명 -> 거부
    pgA.goto(B + "/login?all=1")
    res = pgA.evaluate("""async (name) => {
      const post = (u,d)=>fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(d)}).then(r=>r.json().then(j=>[r.status,j]));
      const b64=s=>{s=s.replace(/-/g,'+').replace(/_/g,'/');s+='='.repeat((4-s.length%4)%4);return Uint8Array.from(atob(s),c=>c.charCodeAt(0)).buffer};
      const u=s=>btoa(String.fromCharCode(...new Uint8Array(s))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
      const [,o]=await post('/api/login/options',{username:name});
      const pk=o.publicKey; pk.challenge=b64(pk.challenge); pk.allowCredentials=[]; // 허용 목록을 비워 A의 패스키를 고르게 함
      const c=await navigator.credentials.get({publicKey:pk}); const r=c.response;
      const body={credential:{id:c.id,rawId:u(c.rawId),type:c.type,clientExtensionResults:{},response:{clientDataJSON:u(r.clientDataJSON),authenticatorData:u(r.authenticatorData),signature:u(r.signature)}}};
      const first=await post('/api/login/verify',body);
      const second=await post('/api/login/verify',body);
      return [first[0], second[0]];
    }""", C)
    print("A's passkey used on B's login (status), then replay:", res)

    # 챌린지 재사용: 정상 로그인 요청을 가로채 다시 보냄
    cap = {}
    pgA.on("request", lambda r: cap.update(b=r.post_data) if r.url.endswith("/api/login/verify") else None)
    pgA.goto(B + "/login?all=1")
    pgA.fill("#login-username", A); pgA.click("#login-btn"); pgA.wait_for_url("**/private")
    r = b.new_context().request.post(B + "/api/login/verify", data=cap["b"], headers=H)
    print("login replay:", r.status)

    # 없는 이름
    r = b.new_context().request.post(B + "/api/login/options", data=json.dumps({"username": "nobody" + str(t)}), headers=H)
    print("unknown user options status/allow count:", r.status, len(r.json()["publicKey"]["allowCredentials"]))
    b.close()
