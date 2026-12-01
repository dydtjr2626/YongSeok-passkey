// 초대 링크로 들어온 사람의 화면. 토큰은 주소의 # 뒤에 있어 서버 접근 기록에 남지 않는다.
(() => {
  const token = new URLSearchParams(location.hash.slice(1)).get("t") || "";
  window.INVITE_TOKEN = token;
  const state = document.getElementById("invite-state");
  const bad = (t) => { state.textContent = t; state.className = "message error"; };
  (async () => {
    if (!token) { bad("초대 링크로 열어야 하는 화면이에요."); return; }
    let r;
    try {
      r = await fetch("/api/invite/info", { method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({ token }) });
    } catch (_) { bad("연결하지 못했어요. 잠시 뒤에 다시 열어 주세요."); return; }
    if (!r.ok) { bad("링크 시간이 지났거나 이미 쓴 링크예요. 보내 준 사람에게 새 링크를 부탁해 주세요."); return; }
    state.textContent = "";
    document.getElementById("invite-panel").hidden = false;
  })();
})();
