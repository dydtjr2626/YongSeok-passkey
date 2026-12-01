// 비공개 내용은 HTML에 없고, API 응답으로만 받는다. 승인된 계정에게만 응답이 온다.
const $ = (id) => document.getElementById(id);
const fr = (m) => (window.friendly ? window.friendly(m) : m);

// 브라우저 기본 창(prompt, confirm) 대신 쓰는 안내 창. 취소하면 null, 확인하면 입력값 배열을 돌려준다.
function ask({ title, text, fields = [], ok = "확인", danger = false }) {
  return new Promise((resolve) => {
    const dlg = $("sheet"), form = $("sheet-form"), box = $("sheet-fields");
    $("sheet-title").textContent = title;
    $("sheet-text").textContent = text || "";
    box.textContent = "";
    const inputs = fields.map((x) => {
      const l = document.createElement("label"); l.textContent = x.label;
      const i = document.createElement("input");
      i.type = "text"; i.value = x.value || ""; i.maxLength = 200;
      if (x.inputMode) i.inputMode = x.inputMode;
      l.append(i); box.append(l); return i;
    });
    const okb = $("sheet-ok");
    okb.textContent = ok; okb.className = "btn" + (danger ? " btn-danger" : "");
    let done = false;
    const finish = (v) => { if (done) return; done = true; dlg.close(); resolve(v); };
    form.onsubmit = (e) => { e.preventDefault(); finish(inputs.map((i) => i.value.trim())); };
    $("sheet-cancel").onclick = () => finish(null);
    dlg.oncancel = (e) => { e.preventDefault(); finish(null); };
    dlg.showModal();
    if (inputs[0]) inputs[0].focus();
  });
}

(async () => {
  const title = $("private-title");
  const box = $("items");
  const meR = await fetch("/api/me", { credentials: "same-origin" });
  if (meR.status === 401) { location.href = "/login"; return; }
  const me = await meR.json();
  $("private-eyebrow").textContent = "비공개 영역 · " + me.username;
  title.textContent = "";

  if (me.blocked) {
    title.textContent = "잠시 쉬어 가요";
    $("pk-panel").hidden = true;
    $("private-lead").textContent = "";
    $("blocked-reason").textContent = "이유: " + me.blocked.reason;
    $("blocked-until").textContent =
      "풀리는 시각: " + new Date(me.blocked.until * 1000).toLocaleString("ko-KR");
    $("blocked-panel").hidden = false;
    return;
  }

  if (me.is_admin) { loadAdmin(); loadInquiries(); }

  const r = await fetch("/api/private/items", { credentials: "same-origin" });
  if (r.status === 401) { location.href = "/login"; return; }
  if (r.status === 403) {
    title.textContent = "승인을 기다려요";
    $("pending-panel").hidden = false;
    $("pk-panel").hidden = true;  // 승인 전에는 승인 대기 안내만 보여 준다
    $("private-lead").textContent = "승인되면 여기에 자료가 나타나요.";
    watchApproval();
    return;
  }
  const j = await r.json();
  title.textContent = "비공개 자료";
  box.textContent = "";
  j.items.forEach((it) => {
    const d = document.createElement("article");
    d.className = "item";
    const h = document.createElement("h3"); h.textContent = it.title;
    const p = document.createElement("p"); p.textContent = it.body;
    d.append(h, p); box.append(d);
  });
  initMemos();

  if (me.is_admin) {
    // 소유자: 계정 관리를 위에 두고, 자료는 접어 둔다
    const fold = document.createElement("details");
    fold.className = "fold";
    const sum = document.createElement("summary");
    sum.textContent = "비공개 자료 " + j.items.length + "개 보기";
    box.before(fold);
    fold.append(sum, box);
    fold.parentNode.insertBefore($("admin-panel"), fold);
  }
})();

// ---- 내 메모: 내 계정의 메모만 불러오고, 적고, 지운다 ----
function initMemos() {
  const panel = $("memo-panel");
  const list = $("memo-list");
  const note = $("memo-message");
  const text = $("memo-text");
  panel.hidden = false;
  const say3 = (m, bad) => { note.textContent = m; note.className = "message" + (bad ? " error" : " ok"); };

  async function load() {
    const r = await fetch("/api/memos", { credentials: "same-origin" });
    if (r.status === 401) { location.href = "/login"; return; }
    if (!r.ok) { list.textContent = ""; return; }
    const j = await r.json();
    list.textContent = "";
    if (!j.memos.length) {
      const li = document.createElement("li"); li.textContent = "아직 적은 메모가 없어요."; list.append(li); return;
    }
    j.memos.forEach((m) => {
      const li = document.createElement("li");
      const box = document.createElement("div");
      const when = document.createElement("div"); when.className = "pk-meta";
      when.textContent = new Date(m.created_at * 1000).toLocaleString("ko-KR");
      const body = document.createElement("div"); body.className = "memo-text"; body.textContent = m.body;
      box.append(when, body);
      const del = document.createElement("button");
      del.type = "button"; del.className = "pk-del"; del.textContent = "삭제";
      del.addEventListener("click", async () => {
        const d = await fetch("/api/memos/" + m.id, { method: "DELETE", credentials: "same-origin" });
        const b = await d.json().catch(() => ({}));
        say3(d.ok ? "메모를 지웠어요." : fr(b.error || "지우지 못했어요."), !d.ok);
        load();
      });
      li.append(box, del); list.append(li);
    });
  }

  $("memo-add").addEventListener("click", async () => {
    const value = text.value.trim();
    if (!value) { say3("메모 내용을 적어 주세요.", true); return; }
    const res = await fetch("/api/memos", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ body: value }) });
    const j = await res.json().catch(() => ({}));
    say3(res.ok ? "메모를 저장했어요." : fr(j.error || "저장하지 못했어요."), !res.ok);
    if (res.ok) { text.value = ""; load(); }
  });

  load();
}

// 승인 대기: 10초마다 확인하고, 승인되면 화면을 다시 불러온다
function watchApproval() {
  const note = $("pending-message");
  const check = async () => {
    note.textContent = "확인하고 있어요.";
    note.className = "message";
    try {
      const r = await fetch("/api/private/items", { credentials: "same-origin" });
      if (r.ok) { location.reload(); return; }
      if (r.status === 401) { location.href = "/login"; return; }
      note.textContent = r.status === 403 ? "아직 승인 전이에요. 10초마다 다시 확인해요." : "지금은 확인하지 못했어요.";
    } catch (_) { note.textContent = "연결하지 못했어요. 잠시 뒤에 다시 확인해요."; }
  };
  $("pending-refresh").addEventListener("click", check);
  setInterval(check, 10000);
}

async function loadAdmin() {
  const panel = $("admin-panel");
  const list = $("admin-list");
  const note = $("admin-message");
  const r = await fetch("/api/admin/users", { credentials: "same-origin" });
  if (!r.ok) return;
  const j = await r.json();
  panel.hidden = false;
  list.textContent = "";
  const say2 = (text, bad) => { note.textContent = text; note.className = "message" + (bad ? " error" : ""); };
  j.users.forEach((u) => {
    const li = document.createElement("li");
    const box = document.createElement("div");
    const n = document.createElement("div"); n.className = "pk-name"; n.textContent = u.username;
    const m = document.createElement("div"); m.className = "pk-meta";
    m.textContent = (u.role === "admin" ? "소유자" : (u.blocked_until && u.blocked_until * 1000 > Date.now() ? "차단 중 (" + new Date(u.blocked_until * 1000).toLocaleString("ko-KR") + "까지)" : (u.approved ? "승인됨" : "승인 대기"))) + " · 패스키 " + u.passkeys + "개";
    box.append(n, m);
    li.append(box);
    if (u.role !== "admin") {
      const call = async (path, method, body) => {
        const res = await fetch("/api/admin/users/" + u.id + path, { method, credentials: "same-origin",
          headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
        const j = await res.json().catch(() => ({}));
        say2(res.ok ? "바꿨어요." : fr(j.error || "바꾸지 못했어요."), !res.ok);
        loadAdmin();
      };
      const btn = (label, cls, fn) => {
        const x = document.createElement("button");
        x.type = "button"; x.className = cls; x.textContent = label; x.addEventListener("click", fn); return x;
      };
      const row = document.createElement("div"); row.className = "pk-actions";
      row.append(btn(u.approved ? "승인 취소" : "승인", u.approved ? "pk-del" : "pk-ok",
        () => call(u.approved ? "/revoke" : "/approve", "POST")));
      if (u.blocked_until && u.blocked_until * 1000 > Date.now()) {
        row.append(btn("차단 해제", "pk-ok", () => call("/unblock", "POST")));
      } else {
        row.append(btn("차단", "pk-del", async () => {
          const v = await ask({ title: "차단할까요?", text: u.username + " 계정이 정한 시간 동안 자료를 볼 수 없어요. 시간이 지나면 저절로 풀려요.",
            fields: [{ label: "몇 시간 동안", value: "24", inputMode: "numeric" }, { label: "이유 (상대에게 그대로 보여요)" }],
            ok: "차단하기", danger: true });
          if (!v) return;
          const hours = Number(v[0]);
          if (!(hours > 0) || !v[1]) { say2("시간과 이유를 적어 주세요.", true); return; }
          call("/block", "POST", { hours, reason: v[1] });
        }));
      }
      row.append(btn("계정 삭제", "pk-del", async () => {
        const v = await ask({ title: "계정을 삭제할까요?", text: u.username + " 계정의 패스키와 기록이 함께 지워지고 되돌릴 수 없어요.", ok: "삭제하기", danger: true });
        if (v) call("", "DELETE");
      }));
      li.append(row);
    }
    list.append(li);
  });
}

$("logout-btn").addEventListener("click", async () => {
  await fetch("/api/logout", { method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json" }, body: "{}" });
  location.href = "/login";
});

// ---- 패스키 관리 ----
const pkList = $("pk-list");

async function loadPasskeys() {
  const r = await fetch("/api/passkeys", { credentials: "same-origin" });
  if (r.status === 401) { location.href = "/login"; return; }
  const j = await r.json();
  pkList.textContent = "";
  j.passkeys.forEach((k) => {
    const li = document.createElement("li");
    const box = document.createElement("div");
    const n = document.createElement("div"); n.className = "pk-name"; n.textContent = k.name;
    const m = document.createElement("div"); m.className = "pk-meta";
    m.textContent = new Date(k.created_at * 1000).toLocaleDateString("ko-KR") + " 등록 · " + k.kind;
    box.append(n, m);
    const del = document.createElement("button");
    del.type = "button"; del.className = "pk-del"; del.textContent = "삭제";
    del.addEventListener("click", async () => {
      const v = await ask({ title: "패스키를 지울까요?", text: "'" + k.name + "' 패스키로는 더 이상 들어올 수 없어요.", ok: "지우기", danger: true });
      if (!v) return;
      const d = await fetch("/api/passkeys/" + k.id, { method: "DELETE", credentials: "same-origin" });
      const body = await d.json().catch(() => ({}));
      say(d.ok ? "패스키를 지웠어요." : fr(body.error || "지우지 못했어요."), d.ok ? "ok" : "error");
      loadPasskeys();
    });
    const ren = document.createElement("button");
    ren.type = "button"; ren.className = "pk-ok"; ren.textContent = "이름 바꾸기";
    ren.addEventListener("click", async () => {
      const v = await ask({ title: "이름을 바꿀까요?", text: "이 기기를 알아보기 쉬운 이름으로 바꿔요.",
        fields: [{ label: "새 이름", value: k.name }], ok: "바꾸기" });
      if (!v || !v[0]) return;
      const d = await fetch("/api/passkeys/" + k.id, { method: "PATCH", credentials: "same-origin",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: v[0] }) });
      const body = await d.json().catch(() => ({}));
      say(d.ok ? "이름을 바꿨어요." : fr(body.error || "바꾸지 못했어요."), d.ok ? "ok" : "error");
      loadPasskeys();
    });
    const acts = document.createElement("div"); acts.className = "pk-actions"; acts.append(ren, del);
    li.append(box, acts);
    pkList.append(li);
  });
}

$("pk-add").addEventListener("click", async () => {
  const btn = $("pk-add");
  btn.disabled = true;
  try {
    const ok = await register("", $("pk-name").value.trim(), "add");
    if (ok) { $("pk-name").value = ""; loadPasskeys(); }
  } finally { btn.disabled = false; }
});

loadPasskeys();

$("cleanup-btn")?.addEventListener("click", async () => {
  const v = await ask({ title: "오래된 승인 대기 계정을 정리할까요?", text: "승인 없이 7일이 지난 계정이 모두 삭제되고 되돌릴 수 없어요.", ok: "정리하기", danger: true });
  if (!v) return;
  const res = await fetch("/api/admin/cleanup", { method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ days: 7 }) });
  const j = await res.json().catch(() => ({}));
  $("admin-message").textContent = res.ok ? j.deleted + "개 계정을 정리했어요." : fr(j.error || "정리하지 못했어요.");
  loadAdmin();
});

async function loadInquiries() {
  const list = $("inq-list");
  const r = await fetch("/api/admin/inquiries", { credentials: "same-origin" });
  if (!r.ok) return;
  const j = await r.json();
  list.textContent = "";
  if (!j.inquiries.length) { const li = document.createElement("li"); li.textContent = "받은 문의가 없어요."; list.append(li); return; }
  j.inquiries.forEach((i) => {
    const li = document.createElement("li");
    const box = document.createElement("div");
    const n = document.createElement("div"); n.className = "pk-name"; n.textContent = i.username;
    const m = document.createElement("div"); m.className = "pk-meta"; m.textContent = new Date(i.created_at * 1000).toLocaleString("ko-KR");
    const t = document.createElement("div"); t.textContent = i.message;
    box.append(n, m, t);
    const done = document.createElement("button");
    done.type = "button"; done.className = "pk-ok"; done.textContent = "처리됨";
    done.addEventListener("click", async () => {
      await fetch("/api/admin/inquiries/" + i.id, { method: "DELETE", credentials: "same-origin" });
      loadInquiries();
    });
    li.append(box, done); list.append(li);
  });
}

$("inq-send")?.addEventListener("click", async () => {
  const out = $("inq-message");
  const text = $("inq-text").value.trim();
  const res = await fetch("/api/inquiries", { method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message: text }) });
  const j = await res.json().catch(() => ({}));
  out.textContent = res.ok ? "문의를 남겼습니다. 소유자가 확인해요." : fr(j.error || "보내지 못했어요.");
  out.className = "message " + (res.ok ? "ok" : "error");
  if (res.ok) $("inq-text").value = "";
});
