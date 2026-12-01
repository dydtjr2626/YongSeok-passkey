// PC 쪽 QR 로그인: QR을 보여 주고, 핸드폰의 승인을 기다린다.
(() => {
  const btn = document.getElementById("qr-btn");
  const box = document.getElementById("qr-box");
  const out = document.getElementById("qr-message");
  const overlay = document.getElementById("qr-overlay");
  const slot = document.getElementById("qr-slot");
  let tick = null;
  // QR은 화면 가운데에 크게 띄운다. 끝나면 상자와 안내를 원래 자리로 돌려놓는다.
  const showQr = () => { slot.append(box, out); box.hidden = false; overlay.hidden = false; document.getElementById("qr-close").focus(); };
  const hideQr = () => { box.hidden = true; overlay.hidden = true; btn.after(box, out); };
  // 다른 안내를 보여 줄 때는 남은 시간 표시를 멈춘다
  const say = (t, k) => { clearInterval(tick); out.textContent = t; out.className = "message" + (k ? " " + k : ""); };
  let timer = null;

  // 승인을 기다리는 동안 남은 시간을 1초마다 보여 준다
  function countdown(endsAt) {
    clearInterval(tick);
    const draw = () => {
      const left = Math.max(0, Math.ceil((endsAt - Date.now()) / 1000));
      const m = Math.floor(left / 60), sec = String(left % 60).padStart(2, "0");
      out.className = "message";
      const t = document.createElement("span");
      t.className = "countdown"; t.textContent = m + ":" + sec;
      out.textContent = "승인을 기다리는 중이에요. 핸드폰으로 QR을 찍고 지문으로 승인하세요. 남은 시간 ";
      out.append(t);
      if (left === 0) {
        clearTimeout(timer);
        hideQr(); btn.disabled = false; btn.textContent = "QR 다시 만들기";
        say("시간이 지났어요. QR을 다시 만들어 주세요.", "error");
      }
    };
    draw();
    tick = setInterval(draw, 1000);
  }

  async function poll(token, deadline) {
    if (Date.now() > deadline) {
      hideQr(); btn.disabled = false; btn.textContent = "QR 다시 만들기";
      say("시간이 지났어요. QR을 다시 만들어 주세요.", "error");
      return;
    }
    let r, j = {};
    try {
      r = await fetch("/api/qr/status", { headers: { "X-Poll-Token": token }, credentials: "same-origin" });
      j = await r.json();
    } catch (_) { timer = setTimeout(() => poll(token, deadline), 2000); return; }
    if (r.ok && j.status === "approved") { say("승인되었어요. 곧 이동해요.", "ok"); location.href = "/private"; return; }
    if (r.ok) { timer = setTimeout(() => poll(token, deadline), 2000); return; }
    hideQr(); btn.disabled = false; btn.textContent = "QR 다시 만들기";
    say(j.status === "expired" ? "시간이 지났어요. QR을 다시 만들어 주세요."
                               : "이 QR은 더 쓸 수 없어요. 다시 만들어 주세요.", "error");
  }

  btn.addEventListener("click", async () => {
    clearTimeout(timer);
    btn.disabled = true;
    say("QR을 만들고 있어요.");
    let r, j;
    try {
      r = await fetch("/api/qr/start", { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" }, body: "{}" });
      j = await r.json();
    } catch (_) { say("연결하지 못했어요. 잠시 뒤에 다시 해 주세요.", "error"); btn.disabled = false; return; }
    if (!j.ok) { say((window.friendly ? friendly(j.error) : j.error) || "QR을 만들지 못했어요. 다시 해 주세요.", "error"); btn.disabled = false; return; }
    box.innerHTML = j.qr_svg;
    showQr();
    countdown(Date.now() + j.expires_in * 1000);
    poll(j.poll_token, Date.now() + j.expires_in * 1000 + 5000);
  });

  // 닫기, 바깥 누르기, Esc: 기다리기를 멈추고 처음 상태로 돌아간다
  const close = () => {
    clearTimeout(timer);
    hideQr(); btn.disabled = false; btn.textContent = "QR 만들기";
    say("QR을 닫았어요. 필요하면 다시 만들어 주세요.");
  };
  document.getElementById("qr-close").addEventListener("click", close);
  overlay.addEventListener("click", (e) => { if (e.target === overlay) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !overlay.hidden) close(); });
})();
