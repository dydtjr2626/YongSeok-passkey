"""PLAN 8번 (a): Playwright 가상 인증기로 8개 항목을 한 번에 돌려 읽기 쉬운 결과 파일을 만든다.

Playwright 가상 인증기로 확인하는 것이며 실제 갤럭시 지문과 PC QR 승인은 포함하지 않는다.

사용법 (저장소 폴더에서, 가상환경의 파이썬으로)
------------------------------------------------
1) 로컬: 서버를 임시 DB로 따로 띄운다. 기존 data/ 의 DB는 쓰지 않는다.

    $tmp = Join-Path $env:TEMP "v8a"; New-Item -ItemType Directory -Force $tmp | Out-Null
    $env:DB_PATH = "$tmp\v8a.db"; $env:RP_ID = "localhost"; $env:ORIGIN = "http://localhost:5100"
    $env:ADMIN_USERNAME = "v8aowner"; $env:PORT = "5100"
    .\\.venv\\Scripts\\python.exe app.py        # 이 창은 그대로 두고 다른 창에서 아래를 실행

    .\\.venv\\Scripts\\python.exe tests\\verify_8a.py --base http://localhost:5100 `
        --db "$tmp\v8a.db" --owner v8aowner

   - --owner: 서버를 띄울 때 정한 ADMIN_USERNAME. 새 DB에서 이 이름으로 가장 먼저 가입해
     소유자 역할을 맡는다. 항목 2(승인 구조)와 항목 8의 일부가 이것에 달려 있다.
   - --db: 서버가 쓰는 임시 DB 파일. 챌린지/QR 만료를 DB의 만료 시각을 과거로 바꿔서 보고,
     저장된 열(공개키 등)을 읽는 데 쓴다. 기존 data/ 폴더의 DB는 거부한다.

2) 배포 뒤 고정 주소 (같은 스크립트):

    .\\.venv\\Scripts\\python.exe tests\\verify_8a.py --base https://배포주소

   - 소유자 이름으로 가입하지 않는다(실제 소유자 자리를 건드리지 않기 위해). 그래서 소유자
     승인이 필요한 확인과 DB를 바꿔야 하는 확인(만료)은 "못 돌림"으로 기록된다.
   - 확인용 계정(이름이 v8a로 시작)이 서버에 남는다. 소유자 화면에서 지울 수 있다.
   - 환경변수로도 줄 수 있다: VERIFY_BASE, VERIFY_DB, VERIFY_OWNER, VERIFY_OUT.

결과는 tests/results/verify_8a_<날짜>-<시각>_<local|remote>.md 로 저장된다.
쿠키, 세션 값, 토큰, 서명 값, 챌린지, 자격 증명 ID는 파일에 쓰지 않고, 쓰였더라도 가린다.
"""
import argparse
import base64
import datetime as dt
import json
import os
import secrets
import sqlite3
import sys
import time
from hashlib import sha256
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.append(str(ROOT))  # sample_data.py를 읽기 위해(읽기만 한다)

from playwright.sync_api import sync_playwright  # noqa: E402

import qr_decode  # noqa: E402

NOTICE = "Playwright 가상 인증기로 확인한 것이며 실제 갤럭시 지문과 PC QR 승인은 포함하지 않는다."

ap = argparse.ArgumentParser(description="PLAN 8번 (a) 가상 인증기 검증")
ap.add_argument("--base", default=os.environ.get("VERIFY_BASE", "http://localhost:5000"))
ap.add_argument("--db", default=os.environ.get("VERIFY_DB"))
ap.add_argument("--owner", default=os.environ.get("VERIFY_OWNER"))
ap.add_argument("--out", default=os.environ.get("VERIFY_OUT", str(HERE / "results")))
args = ap.parse_args()
BASE = args.base.rstrip("/")
DBPATH = args.db
OWNER_NAME = args.owner
LOCAL = BASE.startswith("http://localhost") or BASE.startswith("http://127.0.0.1")

if DBPATH:
    dbp = Path(DBPATH).resolve()
    if (ROOT / "data") in dbp.parents or not dbp.exists():
        sys.exit("--db 는 서버가 쓰는 임시 DB여야 하고(기존 data/ 의 DB는 쓰지 않는다), 파일이 있어야 한다.")

# ---- 기록 -------------------------------------------------------------------
SECRETS = set()  # 파일에 쓰면 안 되는 값. 마지막에 한 번 더 가린다.
ITEM_TITLES = {
    1: "로그인 없이 비공개 API와 /private",
    2: "승인 구조: 승인 안 된 계정은 403, 승인된 계정만 소유자 자료",
    3: "사용한 챌린지 재사용과 챌린지 만료",
    4: "패스키 두 개 등록, 하나 삭제, 남은 하나로 로그인, 마지막 삭제 거부",
    5: "로그아웃 뒤 같은 세션 값",
    6: "등록 요청에 개인키가 없고 저장된 것은 공개키",
    7: "두 번째 패스키 추가의 excludeCredentials",
    8: "QR 요청",
}
CHECKS = {n: [] for n in ITEM_TITLES}
FOUND = []  # 서버에서 발견한 문제나 계획과 다른 동작
ACCOUNTS = []


def rec(no, kind, text, req, resp, passed, note=""):
    """kind: 성공 확인 | 거절 확인 | 참고. passed: True/False/None(참고)"""
    CHECKS[no].append(dict(kind=kind, text=text, req=req, resp=resp, passed=passed, note=note))
    mark = {True: "통과", False: "실패", None: "참고"}[passed]
    print(f"[{no}] {kind} | {mark} | {text} | {req} -> {resp}")
    return passed


def skip(no, kind, text, why):
    CHECKS[no].append(dict(kind=kind, text=text, req="-", resp="-", passed="skip", note=why))
    print(f"[{no}] {kind} | 못 돌림 | {text} | {why}")


def expect(no, kind, text, req, got, want, note=""):
    return rec(no, kind, text, req, str(got), got == want, note)


# ---- 서버 호출 --------------------------------------------------------------
def call(ctx, method, path, body=None, headers=None):
    h = dict(headers or {})
    kw = {"method": method, "headers": h}
    if body is not None:
        kw["data"] = json.dumps(body)
        h["Content-Type"] = "application/json"
    r = ctx.request.fetch(BASE + path, **kw)
    text = r.text()
    try:
        j = json.loads(text)
    except Exception:
        j = None
    return r.status, j, text


def session_cookie(ctx):
    for c in ctx.cookies():
        if c["name"] == "session":
            SECRETS.add(c["value"])
            return c["value"]
    return None


# ---- DB (로컬 임시 DB에서만) ------------------------------------------------
def sql(q, a=()):
    c = sqlite3.connect(f"file:{Path(DBPATH).as_posix()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    try:
        return [dict(x) for x in c.execute(q, a).fetchall()]
    finally:
        c.close()


def sql_write(q, a=()):
    c = sqlite3.connect(DBPATH, timeout=10)
    try:
        c.execute(q, a)
        c.commit()
    finally:
        c.close()


# ---- 가상 인증기와 페이지 안의 도우미 ----------------------------------------
JS = r"""
(() => {
  const dec = s => { s = s.replace(/-/g,'+').replace(/_/g,'/'); s += '='.repeat((4 - s.length % 4) % 4);
                     return Uint8Array.from(atob(s), c => c.charCodeAt(0)); };
  const enc = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
  window.H = {
    async post(url, body, method) {
      const r = await fetch(url, {method: method || 'POST', credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'}, body: body === null ? undefined : JSON.stringify(body)});
      const t = await r.text(); let j = null; try { j = JSON.parse(t); } catch (e) {}
      return {status: r.status, json: j};
    },
    async create(pk) {
      const o = JSON.parse(JSON.stringify(pk));
      o.challenge = dec(o.challenge); o.user.id = dec(o.user.id);
      (o.excludeCredentials || []).forEach(c => c.id = dec(c.id));
      o.timeout = 8000;
      try {
        const c = await navigator.credentials.create({publicKey: o});
        return {ok: true, cred: {id: c.id, rawId: enc(c.rawId), type: c.type,
          response: {clientDataJSON: enc(c.response.clientDataJSON), attestationObject: enc(c.response.attestationObject),
                     transports: c.response.getTransports ? c.response.getTransports() : []},
          clientExtensionResults: c.getClientExtensionResults()}};
      } catch (e) { return {ok: false, error: e.name}; }
    },
    async get(pk, emptyAllow) {
      const o = JSON.parse(JSON.stringify(pk));
      o.challenge = dec(o.challenge);
      if (emptyAllow) o.allowCredentials = []; else (o.allowCredentials || []).forEach(c => c.id = dec(c.id));
      o.timeout = 8000;
      try {
        const c = await navigator.credentials.get({publicKey: o});
        return {ok: true, cred: {id: c.id, rawId: enc(c.rawId), type: c.type,
          response: {clientDataJSON: enc(c.response.clientDataJSON), authenticatorData: enc(c.response.authenticatorData),
                     signature: enc(c.response.signature),
                     userHandle: c.response.userHandle ? enc(c.response.userHandle) : null},
          clientExtensionResults: c.getClientExtensionResults()}};
      } catch (e) { return {ok: false, error: e.name}; }
    }
  };
})()
"""

AUTH_OPTS = {"protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
             "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True}


class Person:
    def __init__(self, browser, name):
        self.name = name
        self.ctx = browser.new_context()
        self.pg = self.ctx.new_page()
        self.pg.goto(BASE + "/")
        self.pg.evaluate(JS)
        self.cdp = self.ctx.new_cdp_session(self.pg)
        self.cdp.send("WebAuthn.enable")
        self.auth = None
        self.add_auth()

    def add_auth(self):
        self.auth = self.cdp.send("WebAuthn.addVirtualAuthenticator", {"options": AUTH_OPTS})["authenticatorId"]

    def remove_auth(self):
        self.cdp.send("WebAuthn.removeVirtualAuthenticator", {"authenticatorId": self.auth})
        self.auth = None

    def creds(self):
        out = self.cdp.send("WebAuthn.getCredentials", {"authenticatorId": self.auth})["credentials"]
        for c in out:
            SECRETS.add(c["credentialId"]); SECRETS.add(c.get("privateKey", ""))
        return out

    def restore(self, cred):
        self.cdp.send("WebAuthn.addCredential", {"authenticatorId": self.auth, "credential": cred})

    def post(self, path, body, method="POST"):
        return self.pg.evaluate("([u,b,m])=>H.post(u,b,m)", [path, body, method])

    def register(self, add=False, passkey_name="가상 패스키"):
        o = self.post("/api/passkeys/add/options" if add else "/api/register/options",
                      {} if add else {"username": self.name})
        out = {"opt": o}
        if o["status"] != 200:
            return out
        pk = o["json"]["publicKey"]
        SECRETS.add(pk["challenge"])
        c = self.pg.evaluate("pk=>H.create(pk)", pk)
        out["create"] = c
        if not c["ok"]:
            return out
        body = {"credential": c["cred"], "name": passkey_name}
        SECRETS.add(c["cred"]["id"])
        out["sent_body"] = json.dumps(body)
        out["body"] = body
        out["verify"] = self.post("/api/passkeys/add/verify" if add else "/api/register/verify", body)
        return out

    def login_options(self):
        o = self.post("/api/login/options", {"username": self.name})
        if o["json"] and o["json"].get("publicKey"):
            SECRETS.add(o["json"]["publicKey"]["challenge"])
        return o

    def login(self, empty=False, verify=True):
        o = self.login_options()
        out = {"opt": o}
        if o["status"] != 200:
            return out
        g = self.pg.evaluate("([pk,e])=>H.get(pk,e)", [o["json"]["publicKey"], empty])
        out["get"] = g
        if g["ok"] and verify:
            SECRETS.add(g["cred"]["id"])
            out["verify"] = self.post("/api/login/verify", {"credential": g["cred"]})
            out["cred"] = g["cred"]
        return out

    def logout(self):
        return self.post("/api/logout", {})["status"]

    def me(self):
        return call(self.ctx, "GET", "/api/me")


def new_name(tag):
    n = f"v8a{tag}{secrets.token_hex(3)}"
    ACCOUNTS.append(n)
    return n


def register_person(browser, tag):
    p = Person(browser, new_name(tag))
    r = p.register()
    ok = r.get("verify", {}).get("status") == 200
    if not ok:
        raise RuntimeError(f"확인용 계정 등록 실패({tag}): {r}")
    session_cookie(p.ctx)
    return p, r


def new_pk_id_list(p):
    st, j, _ = call(p.ctx, "GET", "/api/passkeys")
    return st, (j or {}).get("passkeys", [])


# ---- 본체 --------------------------------------------------------------------
def run(browser):
    anon = browser.new_context()

    # 준비: 소유자(있을 때), 승인 대기 계정 둘
    owner = None
    owner_items = []
    if OWNER_NAME:
        ACCOUNTS.append(OWNER_NAME)
        po = Person(browser, OWNER_NAME)
        r = po.register()
        if r.get("verify", {}).get("status") == 200:
            st, j, _ = po.me()
            if j and j.get("is_admin"):
                owner = po
                session_cookie(po.ctx)
                _, ij, _ = call(po.ctx, "GET", "/api/private/items")
                owner_items = (ij or {}).get("items", [])
            else:
                print("소유자 이름으로 가입했지만 소유자가 아니다(이미 소유자가 있는 서버).")
        else:
            print("소유자 이름으로 가입하지 못했다(이미 있는 이름일 수 있다):", r.get("verify", r.get("opt", {})).get("status"))
    G, _ = register_person(browser, "g")     # 승인 대기 계정 1
    G2, _ = register_person(browser, "h")    # 승인 대기 계정 2

    # 비공개 내용으로 볼 문장들 (소스에 없어야 하는 것)
    secret_texts = set()
    for it in owner_items:
        secret_texts.add(it["title"]); secret_texts.add(it["body"])
    try:
        import sample_data
        for t, b in sample_data.items_for(OWNER_NAME or "x"):
            secret_texts.add(t)
            for line in b.splitlines():
                if len(line) >= 8:
                    secret_texts.add(line)
    except Exception as e:
        print("sample_data를 읽지 못함:", e)
    secret_texts = {s for s in secret_texts if s and len(s) >= 8}

    # ===== 1. 로그인 없이 =====
    for path in ("/api/private/items", "/api/passkeys", "/api/me", "/api/admin/users"):
        st, _, _ = call(anon, "GET", path)
        expect(1, "거절 확인", "로그인 없이 비공개 API", f"GET {path}", st, 401)
    st, _, text = call(anon, "GET", "/private")
    expect(1, "거절 확인", "로그인 없이 /private 페이지", "GET /private", st, 401)
    if secret_texts:
        hit = [s for s in secret_texts if s in text]
        rec(1, "거절 확인", f"/private 응답 소스에 비공개 내용이 없다 (대조한 문장 {len(secret_texts)}개)",
            "GET /private (로그인 없음)", f"본문 {len(text)}자, 일치 {len(hit)}개", not hit)
    else:
        skip(1, "거절 확인", "/private 응답 소스에 비공개 내용이 없다", "대조할 비공개 문장을 구하지 못함(sample_data와 소유자 자료 모두 없음)")
    st, _, home = call(anon, "GET", "/")
    expect(1, "성공 확인", "공개 소개 페이지는 로그인 없이 열린다", "GET /", st, 200)
    st, _, text = call(G.ctx, "GET", "/private")
    if secret_texts:
        hit = [s for s in secret_texts if s in text]
        rec(1, "성공 확인", "로그인한 계정의 /private 화면 틀에도 비공개 내용이 들어 있지 않다(내용은 API로만 받는다)",
            "GET /private (승인 대기 계정 세션)", f"{st}, 일치 {len(hit)}개", st == 200 and not hit)
    else:
        expect(1, "성공 확인", "로그인한 계정의 /private 화면 틀", "GET /private (세션)", st, 200)

    # ===== 2. 승인 구조 =====
    if owner is None:
        for k, t in (("거절 확인", "승인 안 된 계정이 소유자 자료를 요청하면 403"),
                     ("성공 확인", "승인된 계정만 소유자 자료를 받는다"),
                     ("거절 확인", "승인 취소 뒤 같은 세션도 바로 거절된다"),
                     ("거절 확인", "요청에 다른 계정을 적어도 응답이 바뀌지 않는다")):
            skip(2, k, t, "소유자 계정을 쓸 수 없음(--owner 를 주지 않았거나 이미 소유자가 있는 서버). 승인을 직접 바꿀 수 없다.")
        # 소유자 없이도 되는 것: 승인 대기 계정의 거절
        st, j, _ = call(G.ctx, "GET", "/api/private/items")
        rec(2, "거절 확인", "승인 안 된 계정이 소유자 자료를 요청하면 403 (소유자 없이 확인한 부분)",
            "GET /api/private/items (승인 대기 계정)", f"{st}", st == 403 and bool(j) and j.get("approved") is False)
        st, _, _ = call(G.ctx, "GET", "/api/private/items?user_id=1&username=admin", headers={"X-User": "admin"})
        expect(2, "거절 확인", "요청에 다른 계정(소유자)을 적어도 승인 대기 계정은 403",
               "GET /api/private/items?user_id=1&username=admin", st, 403)
    else:
        gid = g2id = oid = None
        _, aj, _ = call(owner.ctx, "GET", "/api/admin/users")
        for u in (aj or {}).get("users", []):
            if u["username"] == G.name: gid = u["id"]
            if u["username"] == G2.name: g2id = u["id"]
            if u["username"] == owner.name: oid = u["id"]
        st, j, _ = call(G.ctx, "GET", "/api/private/items")
        rec(2, "거절 확인", "승인 안 된 계정이 소유자 자료를 요청하면 403", "GET /api/private/items (승인 대기 계정)",
            f"{st}", st == 403 and j and j.get("approved") is False and "items" not in j)
        st, _, _ = call(G.ctx, "GET", "/api/admin/users")
        expect(2, "거절 확인", "승인 대기 계정이 소유자 목록을 요청", "GET /api/admin/users", st, 403)
        st, _, _ = call(G.ctx, "POST", f"/api/admin/users/{gid}/approve", {})
        expect(2, "거절 확인", "승인 대기 계정이 스스로 승인", f"POST /api/admin/users/<본인>/approve", st, 403)
        st, _, _ = call(G2.ctx, "GET", f"/api/private/items?user_id={oid}&username={owner.name}", headers={"X-User": owner.name})
        expect(2, "거절 확인", "요청에 소유자 계정을 적어도 승인 대기 계정은 403",
               "GET /api/private/items?user_id=<소유자>&username=<소유자> + 헤더 X-User", st, 403)
        st, j0, _ = call(owner.ctx, "POST", f"/api/admin/users/{gid}/approve", {})
        expect(2, "성공 확인", "소유자가 계정을 승인", "POST /api/admin/users/<계정>/approve (소유자 세션)", st, 200)
        st, j1, _ = call(G.ctx, "GET", "/api/private/items")
        same_as_owner = bool(j1) and j1.get("items") == owner_items
        rec(2, "성공 확인", "승인된 계정은 소유자 자료를 받는다 (소유자가 본 자료와 같은 목록)",
            "GET /api/private/items (승인된 계정)", f"{st}, 자료 {len((j1 or {}).get('items', []))}건", st == 200 and same_as_owner)
        st2, j2, _ = call(G.ctx, "GET", f"/api/private/items?user_id={g2id}&username={G2.name}",
                          headers={"X-User": G2.name})
        rec(2, "성공 확인", "요청에 다른 계정을 적어도 승인된 계정의 응답은 그대로(상태와 자료가 같다)",
            f"GET /api/private/items?user_id=<다른 계정>&username=<다른 계정> + 헤더 X-User",
            f"{st2}", st2 == st and j2 == j1)
        st, _, _ = call(G2.ctx, "GET", "/api/private/items")
        expect(2, "거절 확인", "승인되지 않은 다른 계정은 같은 시점에도 403", "GET /api/private/items (다른 승인 대기 계정)", st, 403)
        st, _, _ = call(owner.ctx, "POST", f"/api/admin/users/{gid}/revoke", {})
        expect(2, "성공 확인", "소유자가 승인을 취소", "POST /api/admin/users/<계정>/revoke (소유자 세션)", st, 200)
        st, j, _ = call(G.ctx, "GET", "/api/private/items")
        rec(2, "거절 확인", "승인 취소 뒤 같은 세션도 바로 거절된다 (다시 로그인하지 않음)",
            "GET /api/private/items (같은 세션)", f"{st}", st == 403 and bool(j) and "items" not in j)
        st, _, _ = call(owner.ctx, "POST", f"/api/admin/users/{oid}/revoke", {})
        expect(2, "거절 확인", "소유자 계정의 승인은 취소할 수 없다", "POST /api/admin/users/<소유자>/revoke", st, 400)

    # ===== 3. 챌린지 재사용과 만료 =====
    U, _ = register_person(browser, "u")
    U.logout()
    r = U.login()
    ok1 = r.get("verify", {}).get("status")
    expect(3, "성공 확인", "새 챌린지로 로그인", "POST /api/login/options -> 서명 -> POST /api/login/verify", ok1, 200)
    st2 = U.post("/api/login/verify", {"credential": r["cred"]})["status"]
    rec(3, "거절 확인", "이미 쓴 로그인 챌린지를 같은 서명으로 다시 보내면 거부", "POST /api/login/verify (같은 서명 재전송)",
        f"{st2}", st2 == 400)
    # 등록 챌린지 재사용
    W = Person(browser, new_name("w"))
    r = W.register()
    st2 = W.post("/api/register/verify", r["body"])["status"]
    rec(3, "성공 확인", "새 챌린지로 등록", "POST /api/register/options -> POST /api/register/verify",
        f"{r['verify']['status']}", r["verify"]["status"] == 200)
    rec(3, "거절 확인", "이미 쓴 등록 챌린지를 같은 응답으로 다시 보내면 거부", "POST /api/register/verify (같은 본문 재전송)",
        f"{st2}", st2 == 400)
    # 다른 목적(로그인용 챌린지를 등록에 쓰기)
    U.logout()
    lo = U.login_options()
    g = U.pg.evaluate("([pk,e])=>H.get(pk,e)", [lo["json"]["publicKey"], False])
    st2 = U.post("/api/register/verify", {"credential": g["cred"], "name": "x"})["status"] if g.get("ok") else "인증기 응답 없음"
    rec(3, "거절 확인", "로그인용 챌린지를 등록 요청에 쓰면 거부(챌린지의 목적 구분)", "POST /api/register/verify (로그인 서명)",
        f"{st2}", st2 == 400)
    # 만료
    if DBPATH:
        o = U.login_options()
        ch = o["json"]["publicKey"]["challenge"]
        left = sql("SELECT expires_at - CAST(strftime('%s','now') AS INTEGER) AS left FROM challenges WHERE challenge = ?", (ch,))
        left_s = left[0]["left"] if left else None
        rec(3, "참고", "챌린지를 발급한 직후 DB의 만료까지 남은 시간(초). 서버 설정은 5분(300초)",
            "DB challenges.expires_at 읽기", f"{left_s}초", None,
            "이 값은 DB를 읽은 것이다. 실제 5분을 기다려 본 것이 아니다.")
        g = U.pg.evaluate("([pk,e])=>H.get(pk,e)", [o["json"]["publicKey"], False])
        sql_write("UPDATE challenges SET expires_at = ? WHERE challenge = ?", (int(time.time()) - 1, ch))
        if g.get("ok"):
            st2 = U.post("/api/login/verify", {"credential": g["cred"]})["status"]
            rec(3, "거절 확인", "챌린지 만료: DB의 만료 시각을 과거로 바꾼 뒤 정상 서명을 보내면 거부",
                "POST /api/login/verify (만료 시각을 과거로 바꾼 챌린지)", f"{st2}", st2 == 400,
                "임시 DB의 만료 시각을 바꿔서 본 것이다. 실제로 5분이 지나게 해서 본 것이 아니다.")
        else:
            rec(3, "거절 확인", "챌린지 만료", "인증기 서명", g.get("error"), False)
    else:
        skip(3, "거절 확인", "챌린지 만료(만료 시각을 과거로 바꿔서 확인)", "--db 없음. 배포 서버의 DB는 바꾸지 않고, 실제 5분을 기다리지도 않았다.")

    # ===== 4, 7. 패스키 두 개, 삭제, 로그인 =====
    P = Person(browser, new_name("p"))
    r1 = P.register(passkey_name="패스키 하나")
    expect(4, "성공 확인", "첫 패스키 등록(계정 생성)", "POST /api/register/options -> /api/register/verify",
           r1.get("verify", {}).get("status"), 200)
    opt0 = r1["opt"]["json"]["publicKey"]
    rec(7, "참고", "새 계정의 첫 등록 옵션에는 excludeCredentials가 비어 있다", "POST /api/register/options",
        f"excludeCredentials {len(opt0.get('excludeCredentials') or [])}개", None)
    pk1 = P.creds()[0]
    ro = P.register(add=True, passkey_name="패스키 둘")  # 같은 인증기로 추가 시도
    ex = (ro.get("opt", {}).get("json") or {}).get("publicKey", {}).get("excludeCredentials") or []
    ex_ids = [e["id"] for e in ex]
    for e in ex_ids:
        SECRETS.add(e)
    rec(7, "성공 확인", "두 번째 패스키 추가 옵션에 excludeCredentials가 들어가고 첫 패스키를 가리킨다",
        "POST /api/passkeys/add/options (로그인 세션)",
        f"{ro.get('opt', {}).get('status')}, excludeCredentials {len(ex)}개",
        len(ex) == 1 and ex_ids[0] == P.creds()[0]["credentialId"].replace("+", "-").replace("/", "_").rstrip("="))
    rec(7, "거절 확인", "같은 인증기(이미 첫 패스키가 있는)로는 두 번째 패스키가 만들어지지 않는다",
        "navigator.credentials.create (excludeCredentials 적용)", f"브라우저 오류 {ro.get('create', {}).get('error')}",
        ro.get("create", {}).get("ok") is False and ro.get("create", {}).get("error") == "InvalidStateError")
    n_after, lst = new_pk_id_list(P)
    expect(7, "거절 확인", "추가 시도가 거부된 뒤 저장된 패스키는 그대로 1개", "GET /api/passkeys", len(lst), 1)

    # 다른 인증기(다른 기기에 해당)로 두 번째 추가
    P.remove_auth(); P.add_auth()
    r2 = P.register(add=True, passkey_name="패스키 둘")
    expect(4, "성공 확인", "다른 인증기로 두 번째 패스키 추가", "POST /api/passkeys/add/options -> /api/passkeys/add/verify",
           r2.get("verify", {}).get("status"), 200)
    ex2 = r2["opt"]["json"]["publicKey"].get("excludeCredentials") or []
    rec(7, "성공 확인", "다른 인증기로 추가하는 요청도 excludeCredentials를 보낸다(첫 패스키 1개)", "POST /api/passkeys/add/options",
        f"{len(ex2)}개", len(ex2) == 1)
    st, lst = new_pk_id_list(P)
    rec(4, "성공 확인", "패스키 목록에 2개", "GET /api/passkeys", f"{st}, {len(lst)}개", st == 200 and len(lst) == 2)
    first_id, second_id = lst[0]["id"], lst[1]["id"]
    d = P.post(f"/api/passkeys/{first_id}", None, "DELETE")
    rec(4, "성공 확인", "첫 패스키 삭제", "DELETE /api/passkeys/<첫 번째>", f"{d['status']}", d["status"] == 200 and d["json"].get("remaining") == 1)
    d = P.post(f"/api/passkeys/{first_id}", None, "DELETE")
    expect(4, "거절 확인", "이미 지운 패스키를 다시 지우기", "DELETE /api/passkeys/<지운 것>", d["status"], 404)
    P.logout()
    st, _, _ = P.me()
    expect(4, "거절 확인", "로그아웃 직후 세션 없음", "GET /api/me", st, 401)
    r = P.login()
    exp_allow = len((r["opt"]["json"]["publicKey"].get("allowCredentials") or []))
    rec(4, "성공 확인", "남은 하나(두 번째 인증기의 패스키)로 로그인", "POST /api/login/options -> 서명 -> /api/login/verify",
        f"{r.get('verify', {}).get('status')}, 서버가 허용한 패스키 {exp_allow}개", r.get("verify", {}).get("status") == 200 and exp_allow == 1)
    st, j, _ = P.me()
    rec(4, "성공 확인", "로그인 뒤 같은 계정으로 인식", "GET /api/me", f"{st}", st == 200 and j.get("username") == P.name)
    d = P.post(f"/api/passkeys/{second_id}", None, "DELETE")
    rec(4, "거절 확인", "마지막 하나 삭제는 거부(이유를 안내)", "DELETE /api/passkeys/<마지막>",
        f"{d['status']}", d["status"] == 409 and "마지막" in (d["json"] or {}).get("error", ""),
        "안내 문구: " + ((d["json"] or {}).get("error", "")[:40]))
    n, lst = new_pk_id_list(P)
    expect(4, "거절 확인", "거부된 뒤에도 패스키는 1개 남아 있다", "GET /api/passkeys", len(lst), 1)
    P.logout()
    # 지운 패스키로 로그인 시도
    P.remove_auth(); P.add_auth(); P.restore(pk1)
    r = P.login()
    rec(4, "거절 확인", "지운 패스키로는 브라우저가 서명하지 못한다(서버가 허용 목록에 넣지 않음)",
        "POST /api/login/options -> navigator.credentials.get", f"브라우저 오류 {r.get('get', {}).get('error')}",
        r.get("get", {}).get("ok") is False)
    r = P.login(empty=True)
    rec(4, "거절 확인", "지운 패스키로 만든 서명을 직접 서버에 보내도 거부(서버 쪽 확인)",
        "POST /api/login/verify (지운 패스키의 서명)", f"{r.get('verify', {}).get('status')}",
        r.get("get", {}).get("ok") is True and r.get("verify", {}).get("status") == 400)
    st, _, _ = P.me()
    expect(4, "거절 확인", "그 시도 뒤에도 세션이 생기지 않았다", "GET /api/me", st, 401)

    # ===== 5. 로그아웃 뒤 같은 세션 값 =====
    S, _ = register_person(browser, "s")
    cookie = session_cookie(S.ctx)
    rep = browser.new_context()
    st, _, _ = call(rep, "GET", "/api/me", headers={"Cookie": f"session={cookie}"})
    expect(5, "성공 확인", "로그아웃 전에는 그 세션 값이 통한다", "GET /api/me (세션 쿠키)", st, 200)
    st, _, _ = call(rep, "GET", "/private", headers={"Cookie": f"session={cookie}"})
    expect(5, "성공 확인", "로그아웃 전 /private 페이지", "GET /private (세션 쿠키)", st, 200)
    st = S.logout()
    expect(5, "성공 확인", "로그아웃", "POST /api/logout", st, 200)
    for path in ("/api/me", "/api/private/items", "/api/passkeys"):
        st, _, _ = call(rep, "GET", path, headers={"Cookie": f"session={cookie}"})
        expect(5, "거절 확인", "로그아웃 뒤 같은 세션 값으로 요청(다른 클라이언트에서 재사용)", f"GET {path}", st, 401)
    st, _, _ = call(rep, "GET", "/private", headers={"Cookie": f"session={cookie}"})
    expect(5, "거절 확인", "로그아웃 뒤 같은 세션 값으로 /private", "GET /private", st, 401)
    if DBPATH:
        h = sha256(cookie.encode()).hexdigest()
        n = sql("SELECT COUNT(*) AS n FROM sessions WHERE token_hash = ?", (h,))[0]["n"]
        rec(5, "참고", "서버 DB에서 그 세션이 폐기됐다(해시로 조회)", "DB sessions", f"{n}건", n == 0)

    # ===== 6. 개인키가 없고 공개키만 =====
    R = Person(browser, new_name("r"))
    rr = R.register(passkey_name="저장 확인")
    expect(6, "성공 확인", "패스키 등록", "POST /api/register/verify", rr.get("verify", {}).get("status"), 200)
    sent = rr["sent_body"]
    cred = R.creds()[0]
    priv_b64 = cred["privateKey"]
    priv_der = base64.b64decode(priv_b64)
    forms = {priv_b64, priv_b64.replace("+", "-").replace("/", "_").rstrip("=")}
    scalar = None
    try:
        from cryptography.hazmat.primitives import serialization as _ser
        key = _ser.load_der_private_key(priv_der, None)
        try:
            scalar = key.private_numbers().private_value.to_bytes(32, "big")  # 타원곡선 키
        except AttributeError:
            scalar = key.private_bytes(_ser.Encoding.Raw, _ser.PrivateFormat.Raw, _ser.NoEncryption())  # Ed25519 등
        forms |= {base64.b64encode(scalar).decode(), base64.urlsafe_b64encode(scalar).decode().rstrip("="), scalar.hex()}
    except Exception as e:
        print("개인키 숫자를 풀지 못함(통째 값만 대조):", type(e).__name__)
    hit = [f for f in forms if f and f in sent]
    keys_top = sorted(rr["body"].keys())
    keys_resp = sorted(rr["body"]["credential"]["response"].keys())
    rec(6, "성공 확인", "등록 요청 본문이 보낸 항목", "POST /api/register/verify (본문)",
        f"최상위 {keys_top}, response {keys_resp}", set(keys_resp) <= {"clientDataJSON", "attestationObject", "transports"})
    rec(6, "거절 확인", f"등록 요청 본문에 개인키가 없다 (인증기의 개인키 {len(forms)}가지 표기로 본문을 대조)",
        "POST /api/register/verify (본문 전체)", f"본문 {len(sent)}자, 일치 {len(hit)}개", not hit)
    names = [k.lower() for k in list(rr["body"].keys()) + list(rr["body"]["credential"].keys()) + keys_resp]
    rec(6, "거절 확인", "요청 본문의 항목 이름에 private, secret이 없다", "POST /api/register/verify (본문)",
        "없음" if not any(("private" in k or "secret" in k) for k in names) else "있음",
        not any(("private" in k or "secret" in k) for k in names))
    cose_req = None
    try:
        import cbor2, io
        att = cbor2.loads(base64.urlsafe_b64decode(rr["body"]["credential"]["response"]["attestationObject"] + "=="))
        ad = att["authData"]
        n_id = int.from_bytes(ad[53:55], "big")
        cose_bytes = ad[55 + n_id:]
        dec = cbor2.CBORDecoder(io.BytesIO(cose_bytes))
        cose = dec.decode()
        cose_req = cose_bytes[:dec.fp.tell()]
        rec(6, "성공 확인", "요청에 실려 가는 것은 공개키(COSE 형식)이고 개인키 항목(-4)이 없다",
            "attestationObject 해석", f"kty={cose.get(1)}, alg={cose.get(3)}, 항목 번호 {sorted(cose.keys())}",
            cose.get(1) in (1, 2, 3) and -4 not in cose,
            "kty 1은 OKP, 2는 EC2. 가상 인증기가 고른 알고리즘 값이다. 비공개 값(-4)이 없는 것이 확인 대상이다.")
    except Exception as e:
        rec(6, "성공 확인", "attestationObject 해석", "cbor2", f"실패 {type(e).__name__}", False)
    if DBPATH:
        cols = [c["name"] for c in sql("PRAGMA table_info(credentials)")]
        bad = [c for c in cols if any(w in c.lower() for w in ("private", "secret"))]
        rec(6, "성공 확인", "credentials 테이블의 열", "DB PRAGMA table_info(credentials)", ", ".join(cols), "public_key" in cols and not bad)
        row = sql("SELECT public_key, device_type, backed_up, attestation_fmt, aaguid, sign_count, transports FROM credentials "
                  "WHERE user_id = (SELECT id FROM users WHERE username = ?)", (R.name,))[0]
        blob = row["public_key"]
        rec(6, "성공 확인", "DB에 저장된 값이 요청에 실린 공개키와 같다", "DB credentials.public_key", f"{len(blob)}바이트",
            cose_req is not None and blob == cose_req)
        leak = priv_der in blob or (scalar is not None and scalar in blob)
        rec(6, "거절 확인", "DB 저장 값 안에 개인키가 들어 있지 않다", "DB credentials.public_key 대조", "없음" if not leak else "있음", not leak)
        rec(6, "참고", "패스키 저장 위치 값(DB, 가상 인증기)", "DB credentials",
            f"device_type={row['device_type']}, backed_up={row['backed_up']}, attestation_fmt={row['attestation_fmt']}", None,
            "가상 인증기가 보고한 값이다. 실제 갤럭시의 값(multi_device, backed_up 1)과 다를 수 있다.")
    else:
        skip(6, "성공 확인", "DB 열과 저장된 공개키 대조", "--db 없음(배포 서버의 DB는 읽지 못한다)")
    vj = rr["verify"]["json"]
    rec(6, "참고", "서버 응답의 저장 위치 값", "POST /api/register/verify (응답)",
        f"device_type={vj.get('device_type')}, backed_up={vj.get('backed_up')}", None, "가상 인증기가 보고한 값이다.")
    st, j, _ = call(R.ctx, "GET", "/api/passkeys")
    rec(6, "참고", "화면에 보이는 저장 위치 표기", "GET /api/passkeys",
        f"{(j or {}).get('passkeys', [{}])[0].get('kind')}", None, "가상 인증기 기준의 표기다.")

    # ===== 8. QR 요청 =====
    X, _ = register_person(browser, "x")
    pc = browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")

    def qr_new(ctx):
        st, j, _ = call(ctx, "POST", "/api/qr/start", {})
        if st != 200:
            return st, None, None
        poll = j["poll_token"]
        url = qr_decode.decode_svg(j["qr_svg"])
        token = url.split("#t=", 1)[1]
        SECRETS.add(poll); SECRETS.add(token)
        return st, token, poll

    def poll_status(ctx, poll):
        r = ctx.request.get(BASE + "/api/qr/status", headers={"X-Poll-Token": poll})
        try:
            return r.status, r.json().get("status")
        except Exception:
            return r.status, None

    st, token, poll = qr_new(pc)
    rec(8, "성공 확인", "PC가 QR 요청을 만든다(응답의 QR 이미지에서 주소를 읽어 토큰을 얻음)", "POST /api/qr/start",
        f"{st}, 주소 형식 {'맞음' if token else '읽지 못함'}", st == 200 and bool(token))
    if not token:
        return
    ps = poll_status(pc, poll)
    rec(8, "성공 확인", "승인 전에는 대기 상태", "GET /api/qr/status (PC)", f"{ps[0]} {ps[1]}", ps == (200, "pending"))
    st, _, _ = call(pc, "GET", "/api/private/items")
    expect(8, "거절 확인", "승인 전에는 PC에 세션이 생기지 않아 자료 요청이 401", "GET /api/private/items (PC)", st, 401)
    st, _, _ = call(pc, "GET", "/api/me")
    expect(8, "거절 확인", "승인 전 PC의 /api/me", "GET /api/me (PC)", st, 401)
    ps_tok = poll_status(pc, token)
    expect(8, "거절 확인", "QR의 토큰은 PC가 기다릴 때 쓰는 비밀값으로 통하지 않는다", "GET /api/qr/status (X-Poll-Token에 QR 토큰)", ps_tok[0], 404)
    st, j, _ = call(anon, "POST", "/api/qr/info", {"token": token})
    rec(8, "성공 확인", "핸드폰이 QR 토큰으로 요청한 PC 정보를 본다", "POST /api/qr/info", f"{st}, 클라이언트 {(j or {}).get('client')}",
        st == 200 and bool(j) and "Windows" in (j.get("client") or ""))
    st, _, _ = call(anon, "POST", "/api/qr/approve", {"token": token})
    expect(8, "거절 확인", "로그인하지 않은 기기가 승인을 시도", "POST /api/qr/approve (세션 없음)", st, 401)
    ps = poll_status(pc, poll)
    rec(8, "거절 확인", "그 시도 뒤에도 PC는 대기 상태이고 세션이 없다", "GET /api/qr/status (PC)", f"{ps[0]} {ps[1]}", ps == (200, "pending"))
    st, j, _ = call(X.ctx, "POST", "/api/qr/approve", {"token": token})
    rec(8, "성공 확인", "다른 계정(X)이 로그인한 기기에서 승인", "POST /api/qr/approve (X 세션)", f"{st}", st == 200)
    ps = poll_status(pc, poll)
    rec(8, "성공 확인", "승인 뒤 PC가 상태를 확인하면 세션이 생긴다", "GET /api/qr/status (PC)", f"{ps[0]} {ps[1]}", ps == (200, "approved"))
    session_cookie(pc)
    st, j, _ = call(pc, "GET", "/api/me")
    rec(8, "성공 확인", "PC는 요청한 쪽이 아니라 승인한 계정(X)으로 들어간다", "GET /api/me (PC)",
        f"{st}, 계정 일치 {bool(j) and j.get('username') == X.name}", st == 200 and j.get("username") == X.name)
    st_pc, _, _ = call(pc, "GET", "/api/private/items")
    st_x, _, _ = call(X.ctx, "GET", "/api/private/items")
    rec(8, "성공 확인", "PC의 권한은 승인한 계정의 권한과 같다(자료 요청 상태가 같다)", "GET /api/private/items (PC와 X 세션)",
        f"PC {st_pc}, X {st_x}", st_pc == st_x)
    if owner is not None:
        xid = next(u["id"] for u in call(owner.ctx, "GET", "/api/admin/users")[1]["users"] if u["username"] == X.name)
        call(owner.ctx, "POST", f"/api/admin/users/{xid}/approve", {})
        st_pc, jp, _ = call(pc, "GET", "/api/private/items")
        st_x, jx, _ = call(X.ctx, "GET", "/api/private/items")
        rec(8, "성공 확인", "소유자가 X를 승인하면 같은 PC 세션이 소유자 자료를 받는다(승인한 계정의 권한)",
            "GET /api/private/items (PC)", f"PC {st_pc}, X {st_x}", st_pc == 200 and st_x == 200 and jp == jx)
        call(owner.ctx, "POST", f"/api/admin/users/{xid}/revoke", {})
        st_pc, _, _ = call(pc, "GET", "/api/private/items")
        expect(8, "거절 확인", "승인을 취소하면 PC 세션도 바로 거절", "GET /api/private/items (PC)", st_pc, 403)
    else:
        skip(8, "성공 확인", "소유자 승인 뒤 PC 세션이 자료를 받는다", "소유자 계정을 쓸 수 없음")
    ps = poll_status(pc, poll)
    rec(8, "거절 확인", "이미 쓴 요청을 PC가 다시 확인", "GET /api/qr/status (같은 요청)", f"{ps[0]} {ps[1]}", ps == (410, "used"))
    st, _, _ = call(X.ctx, "POST", "/api/qr/approve", {"token": token})
    expect(8, "거절 확인", "이미 쓴 요청을 다시 승인", "POST /api/qr/approve (같은 토큰)", st, 410)
    st, _, _ = call(anon, "POST", "/api/qr/info", {"token": token})
    expect(8, "거절 확인", "이미 쓴 요청의 정보 조회", "POST /api/qr/info (같은 토큰)", st, 410)
    st, _, _ = call(X.ctx, "POST", "/api/qr/approve", {"token": "x" * 43})
    expect(8, "거절 확인", "없는 토큰으로 승인", "POST /api/qr/approve (임의 토큰)", st, 410)

    # 만료
    if DBPATH:
        pc3 = browser.new_context()
        _, tok3, poll3 = qr_new(pc3)
        th = sha256(tok3.encode()).hexdigest()
        sql_write("UPDATE qr_requests SET expires_at = ? WHERE token_hash = ?", (int(time.time()) - 1, th))
        ps = poll_status(pc3, poll3)
        rec(8, "거절 확인", "만료된 요청: PC가 상태를 확인", "GET /api/qr/status (DB 만료 시각을 과거로 바꿈)", f"{ps[0]} {ps[1]}",
            ps == (410, "expired"), "임시 DB의 만료 시각을 바꿔서 본 것이다. 실제로 5분이 지나게 해서 본 것이 아니다.")
        st, _, _ = call(X.ctx, "POST", "/api/qr/approve", {"token": tok3})
        rec(8, "거절 확인", "만료된 요청을 승인", "POST /api/qr/approve (만료된 토큰)", f"{st}", st == 410, "DB 만료 시각 변경으로 확인")
        st, _, _ = call(anon, "POST", "/api/qr/info", {"token": tok3})
        rec(8, "거절 확인", "만료된 요청의 정보 조회", "POST /api/qr/info", f"{st}", st == 410, "DB 만료 시각 변경으로 확인")
        pc4 = browser.new_context()
        _, tok4, poll4 = qr_new(pc4)
        st, _, _ = call(X.ctx, "POST", "/api/qr/approve", {"token": tok4})
        sql_write("UPDATE qr_requests SET expires_at = ? WHERE token_hash = ?", (int(time.time()) - 1, sha256(tok4.encode()).hexdigest()))
        ps = poll_status(pc4, poll4)
        st_me, _, _ = call(pc4, "GET", "/api/me")
        rec(8, "거절 확인", "승인했지만 PC가 확인하기 전에 만료되면 세션을 주지 않는다", "GET /api/qr/status 뒤 GET /api/me (PC)",
            f"{ps[0]} {ps[1]}, /api/me {st_me}", ps == (410, "expired") and st_me == 401, "DB 만료 시각 변경으로 확인")
    else:
        skip(8, "거절 확인", "만료된 요청 거부(만료 시각을 과거로 바꿔서 확인)", "--db 없음. 배포 서버의 DB는 바꾸지 않았고 5분을 기다리지도 않았다.")


# ---- 결과 파일 --------------------------------------------------------------
def scrub(text):
    for s in sorted((x for x in SECRETS if x and len(x) >= 8), key=len, reverse=True):
        text = text.replace(s, "[가림]")
    return text


def cell(s):
    return str(s).replace("|", "/").replace("\n", " ")


def build(meta):
    lines = [NOTICE, "", "# 과제 8 (a) 가상 인증기 확인 기록", ""]
    lines += [f"- 실행 시각: {meta['start']}",
              f"- 서버: {BASE} ({'로컬 임시 서버' if LOCAL else '고정 주소'})",
              f"- 브라우저: Chromium {meta['chromium']} (Playwright {meta['pw']}), 가상 인증기(ctap2, internal, 지문 확인 통과)",
              f"- 소유자 계정 사용: {'예' if meta['owner'] else '아니오'}, DB 직접 확인: {'예(임시 DB)' if DBPATH else '아니오'}",
              "- 쿠키, 세션 값, 토큰, 서명 값, 챌린지, 자격 증명 ID는 이 파일에 적지 않았다.",
              "- 챌린지와 QR 요청의 5분 만료: 아래에 \"DB 만료 시각을 과거로 바꿔서\"라고 적은 것은 임시 DB의 값을 바꿔서 본 것이며, 실제로 5분이 지나게 해서 본 것이 아니다."
              if DBPATH else
              "- 챌린지와 QR 요청의 만료: DB를 바꿀 수 없어 확인하지 못했다(\"못 돌림\"). 실제로 5분을 기다리지도 않았다.", ""]
    lines += ["## 요약", "", "| 번호 | 항목 | 성공 확인 | 거절 확인 | 못 돌림 | 실패 |", "|---|---|---|---|---|---|"]
    fails = []
    for n, title in ITEM_TITLES.items():
        cs = CHECKS[n]
        ok_s = sum(1 for c in cs if c["kind"] == "성공 확인" and c["passed"] is True)
        ok_r = sum(1 for c in cs if c["kind"] == "거절 확인" and c["passed"] is True)
        sk = sum(1 for c in cs if c["passed"] == "skip")
        fl = [c for c in cs if c["passed"] is False]
        fails += [(n, c) for c in fl]
        lines.append(f"| {n} | {cell(title)} | {ok_s} | {ok_r} | {sk} | {len(fl)} |")
    lines.append("")
    for n, title in ITEM_TITLES.items():
        lines += [f"## {n}. {title}", ""]
        cs = CHECKS[n]
        if not cs:
            lines += ["돌리지 못했다.", ""]
            continue
        lines += ["| 구분 | 확인한 내용 | 요청 | 응답 | 결과 | 비고 |", "|---|---|---|---|---|---|"]
        for c in cs:
            res = {True: "통과", False: "실패", None: "참고", "skip": "못 돌림"}[c["passed"]]
            lines.append(f"| {c['kind']} | {cell(c['text'])} | {cell(c['req'])} | {cell(c['resp'])} | {res} | {cell(c['note'])} |")
        lines.append("")
    lines += ["## 실패한 확인", ""]
    lines += [f"- 항목 {n}: {c['text']} ({c['req']} -> {c['resp']})" for n, c in fails] or ["없음"]
    lines += ["", "## 확인하지 못한 것", "",
              "- 실제 갤럭시 지문, 실제 PC에서 QR을 띄워 핸드폰으로 찍는 승인은 이 기록에 없다. 실제 기기 확인(PLAN 8번 (b))에서 따로 한다.",
              "- 가상 인증기가 보고한 device_type, backed_up, attestation 형식은 가상 값이며 실제 기기의 값이 아니다.",
              "- QR은 카메라로 찍은 것이 아니라 서버가 돌려준 QR 이미지(SVG)의 칸을 `tests/qr_decode.py`로 읽어 토큰을 얻은 것이다.",
              "- 승인 구조 항목(2)과 소유자 승인이 필요한 부분은 소유자 계정을 쓰지 못하면 돌지 않는다." if not meta["owner"] else
              "- 소유자 계정은 이 실행에서 새로 만든 것이며, 배포 서버의 실제 소유자 설정은 확인하지 않았다."]
    if not DBPATH:
        lines.append("- DB를 읽거나 바꾸는 확인(만료, 저장된 열)은 돌리지 않았다.")
    lines += ["", "## 서버에서 발견한 문제", ""]
    lines += [f"- {f}" for f in FOUND] or ["이 실행에서는 계획과 다른 서버 동작을 발견하지 못했다. (위 표의 실패 항목이 있으면 그것이 대상이다.)"]
    lines += ["", "## 이 실행이 서버에 남긴 계정", "", ", ".join(ACCOUNTS) or "없음"]
    if not LOCAL:
        lines.append("")
        lines.append("고정 주소 서버에 남은 위 계정은 소유자 화면에서 지울 수 있다.")
    return scrub("\n".join(lines) + "\n"), len(fails)


def main():
    start = dt.datetime.now()
    meta = {"start": start.strftime("%Y-%m-%d %H:%M:%S"), "owner": bool(OWNER_NAME)}
    with sync_playwright() as p:
        b = p.chromium.launch()
        meta["chromium"] = b.version
        from importlib.metadata import version as _v
        meta["pw"] = _v("playwright")
        crashed = None
        try:
            run(b)
        except Exception as e:
            import traceback
            traceback.print_exc()
            crashed = f"{type(e).__name__}: {e}"
        b.close()
    out, nfail = build(meta)
    if crashed:
        out = out.replace("## 실패한 확인", f"## 중간에 멈춤\n\n스크립트가 끝까지 돌지 못했다: {scrub(crashed)}\n\n## 실패한 확인", 1)
    d = Path(args.out)
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"verify_8a_{start.strftime('%Y%m%d-%H%M%S')}_{'local' if LOCAL else 'remote'}.md"
    f.write_text(out, encoding="utf-8")
    print("결과 파일:", f)
    sys.exit(1 if (nfail or crashed) else 0)


if __name__ == "__main__":
    main()
