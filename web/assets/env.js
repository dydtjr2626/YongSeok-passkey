// 패스키를 쓸 수 없는 환경(앱 안의 브라우저 등)이면 안내를 보여 준다.
// 웹뷰 표시가 있어도 PublicKeyCredential이 있으면 안내만 하고 버튼은 막지 않는다.
(() => {
  const box = document.getElementById("env-notice");
  if (!box) return;
  const ua = navigator.userAgent || "";
  const webview = /; wv\)|KAKAOTALK|NAVER\(|Instagram|FBAN|FBAV|Line\//i.test(ua);
  const noApi = !window.PublicKeyCredential;
  if (!webview && !noApi) return;

  box.hidden = false;
  if (noApi) {
    ["register-btn", "login-btn"].forEach((id) => {
      const b = document.getElementById(id);
      if (b) b.disabled = true;
    });
  }

  // 카카오톡 안이면 기본 브라우저로 넘긴다. 카카오톡이 정한 주소 형식이며, 한 번만 자동으로 시도한다(되돌아와도 반복하지 않음).
  const kakao = /KAKAOTALK/i.test(ua);
  const openExternal = () => { location.href = "kakaotalk://web/openExternal?url=" + encodeURIComponent(location.href); };
  const openBtn = document.getElementById("env-open");
  if (openBtn) {
    if (kakao) openBtn.addEventListener("click", openExternal); else openBtn.hidden = true;
  }
  if (kakao) {
    let tried = false;
    try { tried = sessionStorage.getItem("kakao-open") === "1"; sessionStorage.setItem("kakao-open", "1"); } catch (_) {}
    if (!tried && !/[?&]noredirect=1/.test(location.search)) openExternal();  // noredirect=1은 개발용
  }

  const copy = document.getElementById("env-copy");
  const done = document.getElementById("env-copied");
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(location.href);
    } catch (_) {
      const t = document.createElement("textarea");
      t.value = location.href; document.body.appendChild(t); t.select();
      try { document.execCommand("copy"); } catch (__) {}
      t.remove();
    }
    done.textContent = "주소를 복사했어요. 브라우저에 붙여 넣어 열어 주세요.";
  });
})();
