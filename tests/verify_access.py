"""배포 전 접근 권한 점검: 세 가지가 막혀 있는지 Playwright 가상 인증기로 확인한다.

  1. 로그인 안 한 사람이 보호된 주소를 부를 때 (비로그인 접근)
  2. 다른 사용자가 남의 데이터(메모, 패스키, 접속 기록, 소유자 자료)를 볼 때 (남의 데이터)
  3. 관리자가 아닌 사람이 관리자 기능을 부를 때 (관리자 페이지)

verify_8a.py와 같은 방식으로 돌린다 (서버는 임시 DB로 띄우고 --owner 는 그 서버의 ADMIN_USERNAME).

    .\\.venv\\Scripts\\python.exe tests\\verify_access.py --base http://localhost:5100 --db <임시 DB> --owner v8aowner

--db 는 상태가 바뀌지 않았는지 보는 데만 읽는다(쓰지 않는다). 소유자 계정이 필요하다.
결과: tests/results/verify_access_<날짜>-<시각>_<local|remote>.md
Playwright 가상 인증기로 확인한 것이며 실제 갤럭시 지문과 PC QR 승인은 포함하지 않는다.
"""
import datetime as dt
import sys
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import verify_8a as V  # noqa: E402  (인자 처리와 도우미를 그대로 쓴다. main()은 돌지 않는다)
from playwright.sync_api import sync_playwright  # noqa: E402

if not V.OWNER_NAME:
    sys.exit("소유자 계정이 필요하다: --owner <서버의 ADMIN_USERNAME>")

SECTIONS = {1: "비로그인 접근", 2: "다른 사용자의 데이터", 3: "관리자가 아닌 사람의 관리자 기능"}
ROWS = {1: [], 2: [], 3: []}


def row(sec, kind, text, req, resp, ok, note=""):
    ROWS[sec].append((kind, text, req, resp, ok, note))
    print(f"[{sec}] {kind} | {'통과' if ok else '실패'} | {text} | {req} -> {resp}")


def deny(sec, ctx, text, method, path, body, want):
    st, j, _ = V.call(ctx, method, path, body)
    row(sec, "거절 확인", text, f"{method} {path}", st, st in want, "" if st in want else f"기대 {sorted(want)}")
    return st, j


def run(b):
    anon = b.new_context()
    owner = V.Person(b, V.OWNER_NAME)
    r = owner.register()
    st, j, _ = owner.me()
    if r.get("verify", {}).get("status") != 200 or not (j or {}).get("is_admin"):
        raise RuntimeError("소유자 계정을 만들지 못했다. 새 DB의 서버에서 돌려야 한다.")
    V.session_cookie(owner.ctx)
    A, _ = V.register_person(b, "a")
    B, _ = V.register_person(b, "b")
    C, _ = V.register_person(b, "c")   # 승인 대기로 둔다
    ids = {u["username"]: u["id"] for u in V.call(owner.ctx, "GET", "/api/admin/users")[1]["users"]}
    for p in (A, B):
        V.call(owner.ctx, "POST", f"/api/admin/users/{ids[p.name]}/approve", {})
    oid, aid, bid, cid = ids[owner.name], ids[A.name], ids[B.name], ids[C.name]

    # ===== 1. 비로그인 =====
    protected = [
        ("GET", "/api/me", None), ("GET", "/api/private/items", None), ("GET", "/api/memos", None),
        ("GET", "/api/passkeys", None), ("GET", "/api/my/activity", None),
        ("GET", "/api/admin/users", None), ("GET", "/api/admin/inquiries", None),
        ("GET", "/api/admin/activity", None), ("GET", "/api/admin/invites", None),
        ("POST", "/api/memos", {"body": "x"}), ("POST", "/api/inquiries", {"message": "x"}),
        ("POST", "/api/passkeys/add/options", {}), ("POST", "/api/passkeys/add/verify", {"credential": {}}),
        ("POST", "/api/reauth/options", {}), ("POST", "/api/reauth/verify", {"credential": {}}),
        ("POST", f"/api/admin/users/{aid}/approve", {}), ("POST", f"/api/admin/users/{aid}/revoke", {}),
        ("POST", f"/api/admin/users/{aid}/block", {"reason": "x", "hours": 1}),
        ("POST", f"/api/admin/users/{aid}/unblock", {}), ("POST", "/api/admin/cleanup", {}),
        ("POST", "/api/admin/invites", {"hours": 1}), ("POST", "/api/qr/approve", {"token": "x" * 43}),
        ("POST", "/api/qr/start", {"purpose": "reauth"}),
        ("DELETE", "/api/memos/1", None), ("DELETE", "/api/passkeys/1", None),
        ("DELETE", f"/api/admin/users/{aid}", None), ("DELETE", "/api/admin/inquiries/1", None),
        ("DELETE", "/api/admin/invites/1", None), ("PATCH", "/api/passkeys/1", {"name": "x"}),
        ("GET", "/private", None),
    ]
    before = json.dumps(V.call(owner.ctx, "GET", "/api/admin/users")[1], sort_keys=True)
    for m, p, body in protected:
        deny(1, anon, "로그인 없이 보호된 주소", m, p, body, {401})
    after = json.dumps(V.call(owner.ctx, "GET", "/api/admin/users")[1], sort_keys=True)
    row(1, "거절 확인", "그 요청들 뒤에도 계정 목록(승인, 차단, 삭제 상태)이 그대로", "GET /api/admin/users (소유자)",
        "같음" if before == after else "달라짐", before == after)
    st, _, home = V.call(anon, "GET", "/")
    row(1, "성공 확인", "공개 소개 페이지와 로그인 화면은 로그인 없이 열린다", "GET /", st, st == 200)
    st, _, _ = V.call(anon, "GET", "/login")
    row(1, "성공 확인", "로그인 화면", "GET /login", st, st == 200)

    # ===== 2. 다른 사용자의 데이터 =====
    # 2-1 메모 (계정마다 따로)
    st, j, _ = V.call(A.ctx, "POST", "/api/memos", {"body": "A만 보는 메모 확인용"})
    row(2, "성공 확인", "A가 자기 메모를 쓴다", "POST /api/memos (A)", st, st == 200)
    a_mid = (j or {}).get("id")
    st, j, _ = V.call(A.ctx, "GET", "/api/memos")
    row(2, "성공 확인", "A는 자기 메모를 본다", "GET /api/memos (A)", f"{st}, {len((j or {}).get('memos', []))}건",
        st == 200 and any(m["id"] == a_mid for m in j["memos"]))
    st, j, _ = V.call(B.ctx, "GET", "/api/memos")
    row(2, "거절 확인", "B는 A의 메모를 받지 못한다", "GET /api/memos (B)", f"{st}, {len((j or {}).get('memos', []))}건",
        st == 200 and not any(m["id"] == a_mid for m in j["memos"]))
    st, j, _ = V.call(B.ctx, "GET", f"/api/memos?user_id={aid}&username={A.name}", None, {"X-User": A.name})
    row(2, "거절 확인", "요청에 A를 적어도 B는 A의 메모를 받지 못한다", "GET /api/memos?user_id=<A>&username=<A> (B)",
        f"{st}, {len((j or {}).get('memos', []))}건", st == 200 and not any(m["id"] == a_mid for m in j["memos"]))
    st, _, _ = V.call(B.ctx, "DELETE", f"/api/memos/{a_mid}")
    row(2, "거절 확인", "B가 A의 메모 번호로 삭제", "DELETE /api/memos/<A의 메모> (B)", st, st == 404)
    st, j, _ = V.call(A.ctx, "GET", "/api/memos")
    row(2, "거절 확인", "그 뒤에도 A의 메모는 그대로", "GET /api/memos (A)", f"{st}, {len((j or {}).get('memos', []))}건",
        st == 200 and any(m["id"] == a_mid for m in j["memos"]))
    st, j, _ = V.call(B.ctx, "POST", "/api/memos", {"body": "B가 A 이름으로 쓰기 시도", "user_id": aid, "username": A.name})
    st2, ja, _ = V.call(A.ctx, "GET", "/api/memos")
    st3, jb, _ = V.call(B.ctx, "GET", "/api/memos")
    row(2, "거절 확인", "본문에 A를 적어 써도 A의 메모에는 들어가지 않고 B의 메모로 저장된다", "POST /api/memos (B, 본문에 user_id=A)",
        f"{st}, A {len(ja['memos'])}건, B {len(jb['memos'])}건", st == 200 and len(ja["memos"]) == 1 and len(jb["memos"]) == 1)
    st, _, _ = V.call(C.ctx, "GET", "/api/memos")
    row(2, "거절 확인", "승인 대기 계정은 메모를 못 읽는다", "GET /api/memos (승인 대기)", st, st == 403)
    st, _, _ = V.call(C.ctx, "POST", "/api/memos", {"body": "x"})
    row(2, "거절 확인", "승인 대기 계정은 메모를 못 쓴다", "POST /api/memos (승인 대기)", st, st == 403)

    # 2-2 패스키
    sa, la = V.new_pk_id_list(A)
    sb, lb = V.new_pk_id_list(B)
    so, lo = V.new_pk_id_list(owner)
    row(2, "성공 확인", "각자 자기 패스키 목록만 받는다(각 1개)", "GET /api/passkeys (A, B, 소유자)",
        f"A {len(la)}, B {len(lb)}, 소유자 {len(lo)}", len(la) == len(lb) == len(lo) == 1 and
        len({la[0]["id"], lb[0]["id"], lo[0]["id"]}) == 3)
    b_pk, o_pk = lb[0]["id"], lo[0]["id"]
    for who, pk in (("B", b_pk), ("소유자", o_pk)):
        st, j, _ = V.call(A.ctx, "DELETE", f"/api/passkeys/{pk}")
        row(2, "거절 확인", f"A가 {who}의 패스키 번호로 삭제", f"DELETE /api/passkeys/<{who}의 것> (A)", f"{st} {(j or {}).get('error', '')[:30]}",
            st in (404, 401, 403), "" if st == 404 else "404가 아니면 다시 확인 요구 같은 앞선 검사에서 막힌 것")
        st, j, _ = V.call(A.ctx, "PATCH", f"/api/passkeys/{pk}", {"name": "탈취 시도"})
        row(2, "거절 확인", f"A가 {who}의 패스키 이름 바꾸기", f"PATCH /api/passkeys/<{who}의 것> (A)", st, st == 404)
    _, lb2 = V.new_pk_id_list(B)
    _, lo2 = V.new_pk_id_list(owner)
    row(2, "거절 확인", "그 뒤에도 B와 소유자의 패스키 개수와 이름이 그대로", "GET /api/passkeys (B, 소유자)",
        f"B {len(lb2)}, 소유자 {len(lo2)}", [x["name"] for x in lb2] == [x["name"] for x in lb] and
        [x["name"] for x in lo2] == [x["name"] for x in lo] and len(lb2) == len(lo2) == 1)

    # 2-3 다른 사람의 챌린지로 패스키 추가 시도(세션이 다른 계정)
    ao = A.post("/api/passkeys/add/options", {})
    if ao["status"] == 200:
        A.remove_auth(); A.add_auth()
        c = A.pg.evaluate("pk=>H.create(pk)", ao["json"]["publicKey"])
        if c.get("ok"):
            res = B.post("/api/passkeys/add/verify", {"credential": c["cred"], "name": "남의 챌린지"})
            _, lb3 = V.new_pk_id_list(B)
            row(2, "거절 확인", "A에게 발급된 챌린지로 만든 패스키를 B의 세션으로 추가", "POST /api/passkeys/add/verify (B 세션, A의 챌린지)",
                f"{res['status']}, B의 패스키 {len(lb3)}개", res["status"] in (400, 401, 403) and len(lb3) == 1)
        else:
            row(2, "거절 확인", "A의 챌린지로 패스키 만들기", "navigator.credentials.create", c.get("error"), False)

    # 2-4 접속 기록, 소유자 자료
    st, j, _ = V.call(A.ctx, "GET", "/api/my/activity")
    names = {x["username"] for x in (j or {}).get("activity", [])} - {None}
    row(2, "거절 확인", "A의 접속 기록에는 A의 기록만 들어 있다", "GET /api/my/activity (A)", f"{st}, 계정 {sorted(names)}",
        st == 200 and names <= {A.name})
    st, j, _ = V.call(A.ctx, "GET", f"/api/my/activity?user_id={bid}")
    names = {x["username"] for x in (j or {}).get("activity", [])} - {None}
    row(2, "거절 확인", "요청에 B를 적어도 B의 접속 기록은 오지 않는다", "GET /api/my/activity?user_id=<B> (A)", f"{st}, 계정 {sorted(names)}",
        st == 200 and names <= {A.name})
    st, ja, _ = V.call(A.ctx, "GET", "/api/private/items")
    st2, jb, _ = V.call(B.ctx, "GET", "/api/private/items")
    st3, _, _ = V.call(C.ctx, "GET", "/api/private/items")
    owner_items = V.call(owner.ctx, "GET", "/api/private/items")[1]["items"]
    row(2, "성공 확인", "승인된 계정은 소유자 자료만 받는다(계정별 자료가 아니라 소유자 한 명의 자료)", "GET /api/private/items (A, B)",
        f"A {st}, B {st2}", st == st2 == 200 and ja["items"] == jb["items"] == owner_items)
    row(2, "거절 확인", "승인 대기 계정은 소유자 자료가 403", "GET /api/private/items (승인 대기)", st3, st3 == 403)

    # ===== 3. 관리자가 아닌 사람 =====
    def snapshot():
        return json.dumps([V.call(owner.ctx, "GET", "/api/admin/users")[1], V.call(owner.ctx, "GET", "/api/admin/inquiries")[1],
                           V.call(owner.ctx, "GET", "/api/admin/invites")[1]], sort_keys=True)
    V.call(A.ctx, "POST", "/api/inquiries", {"message": "관리자 점검용 문의"})
    inq = V.call(owner.ctx, "GET", "/api/admin/inquiries")[1]["inquiries"]
    qid = inq[0]["id"] if inq else 1
    admin_calls = [
        ("GET", "/api/admin/users", None), ("GET", "/api/admin/inquiries", None),
        ("GET", "/api/admin/activity", None), ("GET", f"/api/admin/activity?user_id={oid}", None),
        ("GET", "/api/admin/invites", None),
        ("POST", f"/api/admin/users/{cid}/approve", {}), ("POST", f"/api/admin/users/{aid}/revoke", {}),
        ("POST", f"/api/admin/users/{oid}/revoke", {}),
        ("POST", f"/api/admin/users/{bid}/block", {"reason": "점검", "hours": 1}),
        ("POST", f"/api/admin/users/{oid}/block", {"reason": "점검", "hours": 1}),
        ("POST", f"/api/admin/users/{bid}/unblock", {}), ("POST", "/api/admin/cleanup", {"days": 1}),
        ("POST", "/api/admin/invites", {"hours": 1}),
        ("DELETE", f"/api/admin/users/{bid}", None), ("DELETE", f"/api/admin/users/{oid}", None),
        ("DELETE", f"/api/admin/inquiries/{qid}", None), ("DELETE", "/api/admin/invites/1", None),
    ]
    for who, p in (("승인된 일반 계정(A)", A), ("승인 대기 계정(C)", C)):
        s0 = snapshot()
        for m, path, body in admin_calls:
            deny(3, p.ctx, f"{who}이 관리자 기능 호출", m, path, body, {403})
        s1 = snapshot()
        row(3, "거절 확인", f"{who}의 호출들 뒤에도 계정, 문의, 초대 상태가 그대로", "GET /api/admin/* (소유자)",
            "같음" if s0 == s1 else "달라짐", s0 == s1)
    st, j, _ = V.call(A.ctx, "GET", "/api/me")
    row(3, "거절 확인", "/api/me가 일반 계정에는 관리자로 알리지 않는다", "GET /api/me (A)", f"is_admin={(j or {}).get('is_admin')}", st == 200 and j.get("is_admin") is False)
    st, _, _ = V.call(A.ctx, "GET", "/private")
    row(3, "참고", "관리 화면은 /private 안에 숨겨진 영역이고, 그 안의 데이터는 위의 관리자 API로만 오며 모두 403이다", "GET /private (A)", st, st == 200)
    st, j, _ = V.call(owner.ctx, "GET", "/api/admin/users")
    row(3, "성공 확인", "소유자는 관리자 기능을 쓸 수 있다", "GET /api/admin/users (소유자)", f"{st}, {len((j or {}).get('users', []))}명", st == 200)
    st, j, _ = V.call(owner.ctx, "GET", "/api/admin/inquiries")
    row(3, "성공 확인", "소유자는 문의를 읽을 수 있다", "GET /api/admin/inquiries (소유자)", f"{st}", st == 200)


def build(start):
    out = [V.NOTICE, "", "# 배포 전 접근 권한 점검 기록", "",
           f"- 실행 시각: {start:%Y-%m-%d %H:%M:%S}", f"- 서버: {V.BASE} ({'로컬 임시 서버' if V.LOCAL else '고정 주소'})",
           "- 쿠키, 세션 값, 토큰, 서명 값은 이 파일에 적지 않았다.", "",
           "## 요약", "", "| 번호 | 점검 | 성공 확인 | 거절 확인 | 실패 |", "|---|---|---|---|---|"]
    fails = []
    for n, t in SECTIONS.items():
        rs = ROWS[n]
        f = [r for r in rs if not r[4]]
        fails += [(n, r) for r in f]
        out.append(f"| {n} | {t} | {sum(1 for r in rs if r[0] == '성공 확인' and r[4])} | "
                   f"{sum(1 for r in rs if r[0] == '거절 확인' and r[4])} | {len(f)} |")
    out.append("")
    for n, t in SECTIONS.items():
        out += [f"## {n}. {t}", "", "| 구분 | 확인한 내용 | 요청 | 응답 | 결과 | 비고 |", "|---|---|---|---|---|---|"]
        for k, text, req, resp, ok, note in ROWS[n]:
            out.append(f"| {k} | {V.cell(text)} | {V.cell(req)} | {V.cell(resp)} | {'통과' if ok else '실패'} | {V.cell(note)} |")
        out.append("")
    out += ["## 실패한 확인", ""] + ([f"- {n}번: {r[1]} ({r[2]} -> {r[3]})" for n, r in fails] or ["없음"])
    out += ["", "## 확인하지 못한 것", "",
            "- 실제 기기와 실제 사용자 계정은 쓰지 않았다. 모든 계정은 이 실행에서 만든 확인용 계정이다.",
            "- 같은 시간에 여러 요청을 보내는 경쟁 상황, IP당 요청 제한, 계정 수 상한은 확인하지 않았다(서버에 없다).",
            "- 정확한 응답 문구가 아니라 상태 코드와 상태 변화(목록, 개수, 이름)로 판단했다."]
    return V.scrub("\n".join(out) + "\n"), len(fails)


def main():
    start = dt.datetime.now()
    crashed = None
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            run(b)
        except Exception as e:
            import traceback; traceback.print_exc()
            crashed = f"{type(e).__name__}: {e}"
        b.close()
    text, nf = build(start)
    if crashed:
        text = text.replace("## 실패한 확인", f"## 중간에 멈춤\n\n{V.scrub(crashed)}\n\n## 실패한 확인", 1)
    d = Path(V.args.out); d.mkdir(parents=True, exist_ok=True)
    f = d / f"verify_access_{start:%Y%m%d-%H%M%S}_{'local' if V.LOCAL else 'remote'}.md"
    f.write_text(text, encoding="utf-8")
    print("결과 파일:", f)
    sys.exit(1 if (nf or crashed) else 0)


if __name__ == "__main__":
    main()
