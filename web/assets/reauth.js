// 중요한 동작(삭제, 정리, 초대 링크 만들기)은 한 번 더 확인한다.
// 서버가 reauth_required로 거절하면 확인을 거친 뒤 같은 요청을 한 번 더 보낸다.
//  - 패스키로 로그인한 기기: 그 기기의 지문으로 확인한다.
//  - QR로 로그인한 컴퓨터(패스키가 없음): 핸드폰으로 QR을 찍어 승인받는다.
// 확인한 뒤 중요한 동작을 계속하는 동안에는 다시 묻지 않고, 마지막 동작에서 1분이 지나면 다시 확인한다.
(() => {
  const realFetch = window.fetch.bind(window);
  let pending = null;

  async function reauthPasskey() {
    if (!window.PublicKeyCredential) return { ok: false, reason: "이 브라우저에서는 지문 확인을 할 수 없어요." };
    const o = await post("/api/reauth/options", {});
    if (!o.body.ok) return { ok: false };
    const pk = o.body.publicKey;
    pk.challenge = b64uToBuf(pk.challenge);
    (pk.allowCredentials || []).forEach((c) => (c.id = b64uToBuf(c.id)));
    say("중요한 동작이라 지문을 한 번 더 확인해요.");
    let cred;
    try { cred = await navigator.credentials.get({ publicKey: pk }); } catch (_) { return { ok: false }; }
    const r = cred.response;
    const v = await post("/api/reauth/verify", { credential: {
      id: cred.id, rawId: bufToB64u(cred.rawId), type: cred.type,
      clientExtensionResults: cred.getClientExtensionResults(),
      response: {
        clientDataJSON: bufToB64u(r.clientDataJSON),
        authenticatorData: bufToB64u(r.authenticatorData),
        signature: bufToB64u(r.signature),
        userHandle: r.userHandle ? bufToB64u(r.userHandle) : undefined,
      },
    } });
    return { ok: !!v.body.ok };
  }

  // 컴퓨터 화면에 QR을 띄우고, 핸드폰이 승인할 때까지 기다린다.
  async function reauthQr() {
    const r = await realFetch("/api/qr/start", { method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ purpose: "reauth" }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) return { ok: false, reason: j.error || "QR을 만들지 못했어요." };
    const dlg = document.createElement("dialog");
    dlg.className = "sheet";
    dlg.innerHTML = '<h2>핸드폰에서 확인해 주세요</h2>' +
      '<div class="qr-box"></div><p class="message" role="status"><span class="countdown"></span></p>' +
      '<div class="sheet-actions"><button type="button" class="btn btn-ghost">취소</button></div>';
    dlg.querySelector(".qr-box").innerHTML = j.qr_svg;
    document.body.appendChild(dlg);
    dlg.showModal();
    return new Promise((resolve) => {
      let done = false, timer = null, tick = null;
      const finish = (res) => { if (done) return; done = true; clearTimeout(timer); clearInterval(tick); dlg.close(); dlg.remove(); resolve(res); };
      // 남은 시간만 보여 준다(5분)
      const endsAt = Date.now() + j.expires_in * 1000;
      const count = dlg.querySelector(".countdown");
      const draw = () => {
        const left = Math.max(0, Math.ceil((endsAt - Date.now()) / 1000));
        count.textContent = Math.floor(left / 60) + ":" + String(left % 60).padStart(2, "0");
        if (left === 0) finish({ ok: false, reason: "시간이 지났어요. 다시 해 주세요." });
      };
      draw();
      tick = setInterval(draw, 1000);
      dlg.querySelector("button").addEventListener("click", () => finish({ ok: false, reason: "확인을 취소했어요." }));
      dlg.addEventListener("cancel", (e) => { e.preventDefault(); finish({ ok: false, reason: "확인을 취소했어요." }); });
      const deadline = Date.now() + j.expires_in * 1000 + 5000;
      const poll = async () => {
        if (done) return;
        if (Date.now() > deadline) { finish({ ok: false, reason: "시간이 지났어요. 다시 해 주세요." }); return; }
        try {
          const s = await realFetch("/api/qr/status", { headers: { "X-Poll-Token": j.poll_token }, credentials: "same-origin" });
          const sj = await s.json().catch(() => ({}));
          if (s.ok && sj.status === "approved") { finish({ ok: true }); return; }
          if (!s.ok) { finish({ ok: false, reason: "이 QR은 더 쓸 수 없어요. 다시 해 주세요." }); return; }
        } catch (_) { /* 잠시 뒤 다시 확인 */ }
        timer = setTimeout(poll, 2000);
      };
      poll();
    });
  }

  window.fetch = async (url, opts) => {
    const res = await realFetch(url, opts);
    if (res.status !== 403 || String(url).startsWith("/api/reauth")) return res;
    const j = await res.clone().json().catch(() => null);
    if (!j || !j.reauth_required) return res;
    pending = pending || (j.via === "qr" ? reauthQr() : reauthPasskey()).finally(() => { pending = null; });
    const out = await pending;
    if (out.ok) return realFetch(url, opts);
    // 확인하지 못했다면 이유를 담아 돌려준다. 화면은 이 문장을 그대로 보여 준다.
    return out.reason ? new Response(JSON.stringify({ ok: false, error: out.reason }),
      { status: 403, headers: { "Content-Type": "application/json" } }) : res;
  };
})();
