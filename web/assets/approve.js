// 핸드폰 쪽 승인 화면. 토큰은 주소의 # 뒤에 있어 서버 접근 기록에 남지 않는다.
(() => {
  const token = new URLSearchParams(location.hash.slice(1)).get("t") || "";
  const $ = (id) => document.getElementById(id);
  const status = $("status");
  const say = (t, k) => { status.textContent = t; status.className = "message" + (k ? " " + k : ""); };
  const postJson = (url, data) => fetch(url, { method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) })
    .then(async (r) => ({ status: r.status, body: await r.json().catch(() => ({})) }));

  function showApprove(username) {
    $("login-panel").hidden = true;
    $("register-panel").hidden = true;
    $("who").textContent = username;
    $("approve-panel").hidden = false;
  }

  window.AFTER_LOGIN = showApprove;

  // 계정이 없는 사람: 로그인 대신 패스키를 만들 수 있게 한다.
  $("reg-toggle").addEventListener("click", () => {
    $("register-panel").hidden = false; $("reg-toggle").hidden = true;
    $("reg-toggle").setAttribute("aria-expanded", "true");
    $("username").focus({ preventScroll: false });
  });

  (async () => {
    if (!token) { say("컴퓨터에 뜬 QR을 찍어서 열어야 해요.", "error"); return; }
    const r = await postJson("/api/qr/info", { token });
    if (!r.body.ok) { say("시간이 지났거나 이미 쓴 QR이에요. 컴퓨터에서 QR을 다시 만들어 주세요.", "error"); return; }
    $("i-client").textContent = r.body.client;
    $("i-ip").textContent = r.body.created_ip;
    $("i-time").textContent = new Date(r.body.created_at * 1000).toLocaleTimeString("ko-KR");
    $("info-panel").hidden = false;
    if (r.body.purpose === "reauth") {
      // 로그인이 아니라, 이미 로그인한 컴퓨터가 중요한 동작을 하려는 확인이다.
      document.querySelector(".hero h1").innerHTML = "컴퓨터의 중요한 동작을<br><em>확인</em>할까요?";
      $("approve-panel").querySelector(".sub").textContent = "확인하면 위 컴퓨터가 5분 동안 삭제나 초대 링크 만들기 같은 동작을 할 수 있어요.";
      window.IS_REAUTH_REQUEST = true;
    }
    if (r.body.signed_in) showApprove(r.body.signed_in); else $("login-panel").hidden = false;
  })();

  $("approve-btn").addEventListener("click", async () => {
    $("approve-btn").disabled = true;
    const r = await postJson("/api/qr/approve", { token });
    if (r.body.ok) {
      $("approve-panel").hidden = true;
      say("승인 완료", "ok");
    } else {
      say(friendly(r.body.error) || "승인하지 못했어요. 다시 해 주세요.", "error");
      $("approve-btn").disabled = false;
    }
  });
})();
