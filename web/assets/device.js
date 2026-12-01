// 핸드폰이 아니면(컴퓨터) 로그인 화면에 QR 로그인만 보여 준다. 패스키는 핸드폰에서 만들기 때문이다.
// 주소 뒤에 ?all=1을 붙이면 컴퓨터에서도 모든 상자를 본다(개발용).
(() => {
  const phone = /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent || "");
  const all = new URLSearchParams(location.search).get("all") === "1";
  document.documentElement.classList.add(phone || all ? "phone" : "pc");
  // 패스키 등록 칸은 평소에는 접어 두고, "패스키 등록"을 누르면 연다. ?all=1이면 처음부터 펼친다.
  const panel = document.getElementById("register-panel"), tog = document.getElementById("reg-toggle");
  if (panel && tog) {
    const open = () => {
      panel.hidden = false; tog.hidden = true; tog.setAttribute("aria-expanded", "true");
      panel.scrollIntoView({ behavior: "smooth", block: "start" });
      const u = document.getElementById("username"); if (u) u.focus({ preventScroll: true });
    };
    tog.addEventListener("click", open);
    if (all) { panel.hidden = false; tog.hidden = true; }
  }
  if (phone || all) return;
  const h = document.getElementById("hero-title"), l = document.getElementById("hero-lead");
  if (h) h.innerHTML = "핸드폰으로 찍어서<br><em>로그인</em>해요";
  if (l) l.textContent = "QR을 만들고, 패스키가 있는 핸드폰으로 찍어 승인하세요.";
})();
