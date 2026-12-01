// 스크롤하면 상자가 아래에서 올라오며 나타난다. OS의 움직임 줄이기 설정이면 아무것도 하지 않는다.
(() => {
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches || !("IntersectionObserver" in window)) return;
  const io = new IntersectionObserver((entries) => {
    entries.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("is-visible"); io.unobserve(e.target); } });
  }, { threshold: 0.05 });
  const watch = (el) => { if (el.classList.contains("reveal")) return; el.classList.add("reveal"); io.observe(el); };
  document.documentElement.classList.add("js");
  const sel = ".hero > *, .panel, .env-notice, .about-note, .stack .item, #logout-btn";
  const scan = () => document.querySelectorAll(sel).forEach(watch);
  scan();
  // 비공개 자료처럼 나중에 만들어지는 상자도 같은 효과를 받는다
  new MutationObserver(scan).observe(document.body, { childList: true, subtree: true });
})();
