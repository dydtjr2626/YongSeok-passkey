/**
 * 김용석 포트폴리오 메인 자바스크립트
 */

document.addEventListener("DOMContentLoaded", () => {
  initReveal();

  // 연도 자동 갱신
  document.querySelectorAll("#current-year").forEach(span => {
    span.textContent = new Date().getFullYear();
  });
});

/**
 * 스크롤하면 요소가 아래에서 부드럽게 올라오며 나타남.
 * 방문자의 기기(OS)가 움직임 줄이기를 켜 둔 경우에만 애니메이션 없이 바로 보여 줌.
 */
function initReveal() {
  const targets = document.querySelectorAll(
    ".hero > *, .section-head, .grid > *, .notice, .cta .btn"
  );
  if (!targets.length) return;

  const osReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (osReduced || !("IntersectionObserver" in window)) return;

  document.documentElement.classList.add("js");
  targets.forEach(el => {
    el.classList.add("reveal");
    // 같은 줄의 상자는 시간차를 두고 차례로 등장
    const siblings = el.parentElement ? [...el.parentElement.children] : [];
    el.style.setProperty("--d", (siblings.indexOf(el) * 0.08) + "s");
  });

  const io = new IntersectionObserver((entries) => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        entry.target.classList.add("is-visible");
        io.unobserve(entry.target);
      }
    });
  }, { threshold: 0.12, rootMargin: "0px 0px -40px 0px" });

  targets.forEach(el => io.observe(el));
}
