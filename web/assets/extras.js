// 비공개 화면의 추가 기능: 패스키로 다시 확인, 초대 링크, 가입 한도, 접속 기록.
(() => {
  // ---- 화면 ----
  const $ = (id) => document.getElementById(id);
  const when = (ts) => new Date(ts * 1000).toLocaleString("ko-KR");
  const json = (method, body) => ({ method, credentials: "same-origin",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  const li = (title, meta, extra) => {
    const x = document.createElement("li");
    const box = document.createElement("div");
    const n = document.createElement("div"); n.className = "pk-name"; n.textContent = title;
    const m = document.createElement("div"); m.className = "pk-meta"; m.textContent = meta;
    box.append(n, m); x.append(box);
    if (extra) x.append(extra);
    return x;
  };
  const note = (el, text, bad) => { el.textContent = text; el.className = "message" + (bad ? " error" : ""); };

  function drawActivity(list, rows, withName) {
    list.textContent = "";
    if (!rows.length) { list.append(li("기록이 없어요.", "")); return; }
    rows.forEach((a) => {
      const meta = [when(a.ts), a.client, a.ip || ""].filter(Boolean).join(" · ");
      list.append(li((withName && a.username ? a.username + " · " : "") + a.label, meta));
    });
  }

  async function myActivity() {
    const r = await fetch("/api/my/activity", { credentials: "same-origin" });
    if (!r.ok) return;
    drawActivity($("my-act-list"), (await r.json()).activity, false);
    $("activity-panel").hidden = false;
  }

  async function loadInvites() {
    const r = await fetch("/api/admin/invites", { credentials: "same-origin" });
    if (!r.ok) return;
    const list = $("invite-list");
    list.textContent = "";
    (await r.json()).invites.forEach((i) => {
      const state = i.used ? "사용됨" + (i.used_by ? " · " + i.used_by : "") : "기다리는 중 · " + when(i.expires_at) + "까지";
      let btn = null;
      if (!i.used) {
        btn = document.createElement("button");
        btn.type = "button"; btn.className = "pk-del"; btn.textContent = "취소";
        btn.addEventListener("click", async () => {
          await fetch("/api/admin/invites/" + i.id, json("DELETE"));
          loadInvites();
        });
      }
      list.append(li("초대 링크 " + i.id, "만든 시각 " + when(i.created_at) + " · " + state, btn));
    });
  }

  async function adminActivity() {
    const id = $("act-user").value;
    const r = await fetch("/api/admin/activity" + (id ? "?user_id=" + id : ""), { credentials: "same-origin" });
    if (!r.ok) return;
    drawActivity($("act-list"), (await r.json()).activity, true);
  }

  async function adminExtras() {
    const users = await fetch("/api/admin/users", { credentials: "same-origin" });
    if (!users.ok) return;
    const sel = $("act-user");
    sel.textContent = "";
    const all = document.createElement("option"); all.value = ""; all.textContent = "모든 사람"; sel.append(all);
    (await users.json()).users.forEach((u) => {
      const o = document.createElement("option"); o.value = u.id; o.textContent = u.username; sel.append(o);
    });
    sel.addEventListener("change", adminActivity);

    $("invite-make").addEventListener("click", async () => {
      const out = $("invite-result");
      const r = await fetch("/api/admin/invites", json("POST", { hours: 24 }));
      const j = await r.json().catch(() => ({}));
      if (!r.ok) { note(out, window.friendly ? friendly(j.error) : j.error || "만들지 못했어요.", true); return; }
      // 여러 명에게 보낼 수 있도록, 이번에 만든 링크를 위에서부터 쌓아 둔다.
      const box = $("invite-box");
      const row = document.createElement("div");
      const label = document.createElement("div");
      label.className = "pk-name"; label.textContent = "초대 링크 " + j.id;  // 아래 목록의 번호와 같다
      const input = document.createElement("input");
      input.type = "text"; input.readOnly = true; input.value = j.url; input.setAttribute("aria-label", "초대 링크");
      const copy = document.createElement("button");
      copy.type = "button"; copy.className = "btn btn-ghost"; copy.textContent = "링크 복사하기";
      copy.addEventListener("click", async () => {
        try { await navigator.clipboard.writeText(j.url); } catch (_) { input.select(); document.execCommand("copy"); }
        note(out, "초대 링크 " + j.id + "번을 복사했어요.");
      });
      row.append(label, input, copy);
      box.prepend(row);
      box.hidden = false;
      note(out, "초대 링크 " + j.id + "번을 만들었어요. 24시간 안에 한 번만 쓸 수 있고, 이 화면을 벗어나면 다시 볼 수 없어요.");
      loadInvites();
    });
    loadInvites(); adminActivity();
  }

  (async () => {
    const r = await fetch("/api/me", { credentials: "same-origin" });
    if (!r.ok) return;
    const me = await r.json();
    if (me.blocked || !me.approved) return;
    myActivity();
    if (me.is_admin) adminExtras();
  })();
})();
