"""개발 중 확인용(가상 인증기): 소유자 자료 + 내 메모.
- 소유자 자료: 승인된 계정이면 누구나 같은 소유자 자료를 본다.
- 내 메모: 계정마다 따로 갖고, 다른 계정은 읽지도 지우지도 못한다(양방향).
제출 증거가 아니라 개발 중 확인용이다."""
import os, sys, threading, time, sqlite3, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = 5011
t = int(time.time()) % 100000
OWNER, A, B, C = f"owner{t}", f"alpha{t}", f"beta{t}", f"gamma{t}"
tmp = tempfile.mkdtemp()
DB = os.path.join(tmp, "t.db")
os.environ.update(RP_ID="localhost", ORIGIN=f"http://localhost:{PORT}", DB_PATH=DB, ADMIN_USERNAME=OWNER)
import app as appmod
from werkzeug.serving import make_server
srv = make_server("127.0.0.1", PORT, appmod.app, threaded=True)
threading.Thread(target=srv.serve_forever, daemon=True).start()
from playwright.sync_api import sync_playwright

BASE = f"http://localhost:{PORT}"
H = {"Content-Type": "application/json"}
fails = []


def check(name, cond, extra=""):
    print(("PASS" if cond else "FAIL"), "-", name, extra)
    if not cond:
        fails.append(name)


def sql(q, a=()):
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    r = [dict(x) for x in c.execute(q, a).fetchall()]; c.close(); return r


def person(b, name):
    ctx = b.new_context(); pg = ctx.new_page()
    cdp = ctx.new_cdp_session(pg); cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}})
    pg.goto(BASE + "/login?all=1"); pg.fill("#username", name); pg.click("#register-btn"); pg.wait_for_url("**/private")
    pg.wait_for_function("document.getElementById('private-title').textContent!=='불러오는 중'")
    return ctx, pg


def uid(name):
    return sql("SELECT id FROM users WHERE username=?", (name,))[0]["id"]


def memos(ctx):
    r = ctx.request.get(BASE + "/api/memos")
    return r.status, (r.json().get("memos", []) if r.ok else [])


def add(ctx, text, extra=None):
    body = {"body": text}
    if extra:
        body.update(extra)
    import json as _j
    return ctx.request.post(BASE + "/api/memos", data=_j.dumps(body), headers=H)


with sync_playwright() as p:
    b = p.chromium.launch()
    oc, op = person(b, OWNER)
    ac, ap = person(b, A)
    bc, bp = person(b, B)
    cc, cp = person(b, C)   # 끝까지 승인하지 않는 계정

    # ---- 승인 전 ----
    check("로그인 없이 메모 목록은 401", b.new_context().request.get(BASE + "/api/memos").status == 401)
    check("로그인 없이 메모 쓰기는 401", add(b.new_context(), "x").status == 401)
    check("승인 전 계정(A)의 메모 목록은 403", ac.request.get(BASE + "/api/memos").status == 403)
    check("승인 전 계정(A)의 메모 쓰기는 403", add(ac, "x").status == 403)

    # ---- 소유자가 A, B만 승인 ----
    for n in (A, B):
        r = oc.request.post(BASE + f"/api/admin/users/{uid(n)}/approve", data="{}", headers=H)
        check(f"소유자가 {n[:5]} 승인", r.status == 200)

    # ---- 소유자 자료: 둘 다 같은 소유자 자료를 본다 ----
    ia = ac.request.get(BASE + "/api/private/items").json()["items"]
    ib = bc.request.get(BASE + "/api/private/items").json()["items"]
    check("승인된 A와 B는 같은 소유자 자료를 본다", len(ia) > 0 and [i["id"] for i in ia] == [i["id"] for i in ib],
          f"(각 {len(ia)}건)")
    check("미승인 계정(C)은 소유자 자료가 403", cc.request.get(BASE + "/api/private/items").status == 403)

    # ---- 내 메모: 각자 적기 ----
    for tx in ("A의 메모 하나", "A의 메모 둘"):
        check("A 메모 쓰기 200", add(ac, tx).status == 200)
    check("B 메모 쓰기 200", add(bc, "B의 메모 하나").status == 200)
    check("소유자 메모 쓰기 200", add(oc, "소유자의 메모").status == 200)

    sa, ma = memos(ac); sb, mb = memos(bc); so, mo = memos(oc)
    check("A는 자기 메모 2개만 본다", sa == 200 and [m["body"] for m in ma] == ["A의 메모 둘", "A의 메모 하나"], f"{[m['body'] for m in ma]}")
    check("B는 자기 메모 1개만 본다", sb == 200 and [m["body"] for m in mb] == ["B의 메모 하나"])
    check("소유자도 자기 메모만 본다(다른 계정 메모가 안 보임)", [m["body"] for m in mo] == ["소유자의 메모"])
    check("C(미승인)는 여전히 403", cc.request.get(BASE + "/api/memos").status == 403)

    # ---- 계정 간 접근: 양방향 거절, 거절 앞뒤 건수 같음 ----
    a_ids = [m["id"] for m in ma]; b_ids = [m["id"] for m in mb]
    before_a, before_b = len(memos(ac)[1]), len(memos(bc)[1])
    r1 = ac.request.delete(BASE + f"/api/memos/{b_ids[0]}")
    r2 = bc.request.delete(BASE + f"/api/memos/{a_ids[0]}")
    check("A가 B의 메모를 지우려 하면 404", r1.status == 404, f"({r1.status})")
    check("B가 A의 메모를 지우려 하면 404", r2.status == 404, f"({r2.status})")
    check("거절 앞뒤로 A의 메모 수가 같다", len(memos(ac)[1]) == before_a, f"({before_a} -> {len(memos(ac)[1])})")
    check("거절 앞뒤로 B의 메모 수가 같다", len(memos(bc)[1]) == before_b, f"({before_b} -> {len(memos(bc)[1])})")
    check("없는 번호를 지워도 같은 404", ac.request.delete(BASE + "/api/memos/999999").status == 404)

    # ---- 요청에 다른 계정을 적어도 내 것만 ----
    r = ac.request.get(BASE + f"/api/memos?user_id={uid(B)}&username={B}")
    check("주소에 B를 적어도 A의 메모만 온다", [m["body"] for m in r.json()["memos"]] == ["A의 메모 둘", "A의 메모 하나"])
    r = add(ac, "A가 B 이름으로 보낸 메모", {"user_id": uid(B), "username": B})
    new_id = r.json().get("id")
    owner_row = sql("SELECT user_id FROM memos WHERE id=?", (new_id,))[0]["user_id"]
    check("본문에 B를 적어도 메모의 주인은 A", r.status == 200 and owner_row == uid(A), f"(주인 id {owner_row}, A={uid(A)})")
    check("B의 메모 목록에는 그 메모가 없다", "A가 B 이름으로 보낸 메모" not in [m["body"] for m in memos(bc)[1]])

    # ---- 입력 검사 ----
    check("빈 메모는 400", add(ac, "   ").status == 400)
    check("501자 메모는 400", add(ac, "가" * 501).status == 400)
    check("500자 메모는 200", add(ac, "나" * 500).status == 200)
    for i in range(30):
        r = add(bc, f"b{i}")
        if r.status != 200:
            break
    check("메모 30개를 넘기면 400", add(bc, "넘침").status == 400, f"(B 메모 수 {len(memos(bc)[1])})")

    # ---- 내 것은 지워진다 ----
    check("A가 자기 메모를 지우면 200", ac.request.delete(BASE + f"/api/memos/{new_id}").status == 200)
    check("지운 메모를 다시 지우면 404", ac.request.delete(BASE + f"/api/memos/{new_id}").status == 404)

    # ---- 화면 ----
    ap.reload(); ap.wait_for_selector("#memo-panel:not([hidden])")
    ap.wait_for_selector("#memo-list li")
    texts = ap.locator("#memo-list .memo-text").all_inner_texts()
    check("A 화면에 A의 메모가 보인다", any("A의 메모 둘" in x for x in texts))
    check("A 화면에 B의 메모는 없다", not any("B의 메모" in x for x in texts))
    ap.fill("#memo-text", "화면에서 적은 메모"); ap.click("#memo-add")
    ap.wait_for_function("[...document.querySelectorAll('#memo-list .memo-text')].some(e=>e.textContent==='화면에서 적은 메모')", timeout=8000)
    check("화면에서 메모를 적으면 목록에 나타난다", True)
    cp.reload(); cp.wait_for_function("document.getElementById('private-title').textContent!=='불러오는 중'")
    check("미승인 계정(C) 화면에는 메모 영역이 없다", cp.locator("#memo-panel").is_hidden())

    # ---- 승인 취소하면 같은 세션도 메모를 못 쓴다 ----
    oc.request.post(BASE + f"/api/admin/users/{uid(B)}/revoke", data="{}", headers=H)
    check("승인 취소된 B는 메모 목록이 403", bc.request.get(BASE + "/api/memos").status == 403)

    # ---- 로그아웃 뒤 ----
    ac.request.post(BASE + "/api/logout", data="{}", headers=H)
    check("로그아웃 뒤 같은 쿠키로 메모는 401", ac.request.get(BASE + "/api/memos").status == 401)
    b.close()

print()
print("memo owners:", sql("SELECT u.username, COUNT(*) AS n FROM memos m JOIN users u ON u.id=m.user_id GROUP BY u.username"))
for r in sql("SELECT event, success, username, substr(detail,1,60) AS d FROM audit_log WHERE event LIKE 'memo_%' ORDER BY id"):
    print(r)
srv.shutdown()
print("\n실패:", fails if fails else "없음")
sys.exit(1 if fails else 0)
