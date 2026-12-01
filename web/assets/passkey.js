// 패스키 등록 (브라우저 쪽). 개인키는 기기 안에만 있고 서버로 보내지 않는다.
const b64uToBuf = (s) => {
  s = s.replace(/-/g, "+").replace(/_/g, "/");
  s += "=".repeat((4 - (s.length % 4)) % 4);
  const bin = atob(s);
  return Uint8Array.from(bin, (c) => c.charCodeAt(0)).buffer;
};
const bufToB64u = (buf) => {
  let s = "";
  new Uint8Array(buf).forEach((b) => (s += String.fromCharCode(b)));
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
};

// 서버가 주는 문장을 쉬운 말로 바꿔 보여 준다. 모르는 문장은 그대로 둔다.
const FRIENDLY = [
  ["사용자 이름은 2~20자", "이름은 2~20자로, 한글, 영문, 숫자로 적어 주세요."],
  ["이미 있는 이름입니다", "이미 있는 이름이에요. 이 이름으로 만든 적이 있다면 위에서 로그인해 주세요."],
  ["요청이 만료되었거나 이미 사용되었습니다", "시간이 지났어요. 처음부터 다시 해 주세요."],
  ["로그인 상태가 바뀌었습니다", "로그인 상태가 바뀌었어요. 다시 해 주세요."],
  ["패스키 검증에 실패했습니다", "패스키를 확인하지 못했어요. 아무것도 저장되지 않았어요."],
  ["이미 등록된 이름이거나", "이미 있는 이름이거나 이미 등록된 패스키예요."],
  ["사용자 이름을 확인하세요", "이름을 다시 확인해 주세요."],
  ["마지막 패스키는 지울 수 없습니다", "마지막 패스키는 지울 수 없어요. 지우면 이 계정에 다시 들어올 방법이 없어요. 먼저 다른 패스키를 추가해 주세요."],
  ["먼저 이 기기에서 패스키로 로그인하세요", "먼저 이 핸드폰에서 지문으로 로그인해 주세요."],
  ["만료되었거나 이미 사용된 요청입니다", "시간이 지났거나 이미 쓴 QR이에요."],
  ["요청이 너무 많습니다", "요청이 너무 많아요. 잠시 뒤에 다시 해 주세요."],
  ["차단 사유를 적어 주세요", "이유를 적어 주세요."],
  ["차단 시간은", "차단 시간은 1~720시간 사이로 정해 주세요."],
  ["문의 내용은 1~500자", "문의는 1~500자로 적어 주세요."],
  ["처리되지 않은 문의가 이미 3개", "확인되지 않은 문의가 3개 있어요. 소유자가 확인한 뒤에 다시 보낼 수 있어요."],
  ["로그인이 필요합니다", "로그인이 필요해요."],
  ["소유자만 할 수 있습니다", "소유자만 할 수 있어요."],
  ["초대 링크가 만료", "링크 시간이 지났거나 이미 쓴 링크예요. 새 링크를 부탁해 주세요."],
  ["중요한 동작이라", "중요한 동작이라 지문을 한 번 더 확인해야 해요."],
];
window.friendly = (m) => { const f = FRIENDLY.find((x) => (m || "").startsWith(x[0])); return f ? f[1] : m; };
const IN_APP = /; wv\)|KAKAOTALK|NAVER\(|Instagram|FBAN|FBAV|Line\//i.test(navigator.userAgent || "");
const APP_HINT = IN_APP ? " 카카오톡 같은 앱 안에서는 안 될 수 있어요. Chrome 앱에서 열어 주세요." : "";
const NAME_OK = /^[A-Za-z0-9가-힣_.-]{2,20}$/;

const msg = document.getElementById("message") || document.createElement("p");
const say = (text, kind) => { msg.textContent = text; msg.className = "message" + (kind ? " " + kind : ""); };

async function post(url, data) {
  const r = await fetch(url, {
    method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  });
  let j = {};
  try { j = await r.json(); } catch (_) {}
  return { status: r.status, body: j };
}

async function register(username, name, mode) {
  const add = mode === "add";
  if (!add && !NAME_OK.test(username)) { say("이름은 2~20자로, 한글, 영문, 숫자로 적어 주세요.", "error"); return; }
  if (!window.PublicKeyCredential) {
    say("이 브라우저에서는 지문 로그인을 쓸 수 없어요. Chrome 앱에서 열어 주세요.", "error");
    return;
  }
  say("잠시만요, 준비하고 있어요.");
  const o = await post(add ? "/api/passkeys/add/options" : "/api/register/options", add ? {} : { username, ...(window.INVITE_TOKEN ? { invite: window.INVITE_TOKEN } : {}) });
  if (!o.body.ok) { say(friendly(o.body.error) || "지금은 만들 수 없어요. 잠시 뒤에 다시 해 주세요.", "error"); return; }

  const pk = o.body.publicKey;
  pk.challenge = b64uToBuf(pk.challenge);
  pk.user.id = b64uToBuf(pk.user.id);
  (pk.excludeCredentials || []).forEach((c) => (c.id = b64uToBuf(c.id)));

  let cred;
  say("지문을 확인하세요. 기다리는 중이에요.");
  try {
    cred = await navigator.credentials.create({ publicKey: pk });
  } catch (e) {
    // 취소하거나 시간이 지난 경우: 서버에는 아무것도 저장되지 않았다.
    if (e && e.name === "NotAllowedError") {
      say("지문 확인이 취소되었어요. 아무것도 저장되지 않았어요. 다시 해 볼 수 있어요.");
    } else if (e && e.name === "InvalidStateError") {
      say("이 기기에는 이미 패스키가 있어요.", "error");
    } else {
      say("패스키를 만들지 못했어요. 아무것도 저장되지 않았어요." + APP_HINT, "error");
    }
    return;
  }

  const r = cred.response;
  const payload = {
    id: cred.id,
    rawId: bufToB64u(cred.rawId),
    type: cred.type,
    authenticatorAttachment: cred.authenticatorAttachment || undefined,
    clientExtensionResults: cred.getClientExtensionResults(),
    response: {
      clientDataJSON: bufToB64u(r.clientDataJSON),
      attestationObject: bufToB64u(r.attestationObject),
      transports: r.getTransports ? r.getTransports() : [],
    },
  };
  const v = await post(add ? "/api/passkeys/add/verify" : "/api/register/verify", { credential: payload, name });
  if (!v.body.ok) { say(friendly(v.body.error) || "확인하지 못했어요. 다시 해 주세요.", "error"); return; }
  if (add) { say("패스키를 추가했어요.", "ok"); return true; }
  // QR 승인 화면에서 처음 만든 경우: 이동하지 않고 이어서 승인하게 한다.
  if (window.AFTER_LOGIN) { say("패스키를 만들었어요.", "ok"); window.AFTER_LOGIN(v.body.username); return; }
  say("패스키를 만들었어요. 곧 이동해요.", "ok");
  location.href = "/private";
}

document.getElementById("register-form")?.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const btn = document.getElementById("register-btn");
  btn.disabled = true;
  try {
    await register(document.getElementById("username").value.trim(),
                   document.getElementById("pk-name").value.trim());
  } finally { btn.disabled = false; }
});

// ---- 로그인 ----
const lmsg = document.getElementById("login-message") || document.createElement("p");
const lsay = (t, k) => { lmsg.textContent = t; lmsg.className = "message" + (k ? " " + k : ""); };

async function login(username) {
  if (!NAME_OK.test(username)) { lsay("이름을 정확히 적어 주세요.", "error"); return; }
  if (!window.PublicKeyCredential) { lsay("이 브라우저에서는 지문 로그인을 쓸 수 없어요. Chrome 앱에서 열어 주세요.", "error"); return; }
  lsay("잠시만요, 준비하고 있어요.");
  const o = await post("/api/login/options", { username });
  if (!o.body.ok) { lsay(friendly(o.body.error) || "로그인하지 못했어요. 다시 해 주세요.", "error"); return; }
  const pk = o.body.publicKey;
  pk.challenge = b64uToBuf(pk.challenge);
  (pk.allowCredentials || []).forEach((c) => (c.id = b64uToBuf(c.id)));
  let cred;
  lsay("지문을 확인하세요. 기다리는 중이에요.");
  try {
    cred = await navigator.credentials.get({ publicKey: pk });
  } catch (e) {
    lsay(e && e.name === "NotAllowedError"
      ? "지문 확인이 취소되었어요. 이 기기에 이 이름의 패스키가 없을 수도 있어요." + APP_HINT
      : "로그인하지 못했어요." + APP_HINT, "error");
    return;
  }
  const r = cred.response;
  const v = await post("/api/login/verify", { credential: {
    id: cred.id, rawId: bufToB64u(cred.rawId), type: cred.type,
    authenticatorAttachment: cred.authenticatorAttachment || undefined,
    clientExtensionResults: cred.getClientExtensionResults(),
    response: {
      clientDataJSON: bufToB64u(r.clientDataJSON),
      authenticatorData: bufToB64u(r.authenticatorData),
      signature: bufToB64u(r.signature),
      userHandle: r.userHandle ? bufToB64u(r.userHandle) : undefined,
    },
  } });
  if (!v.body.ok) { lsay(friendly(v.body.error) || "로그인하지 못했어요. 다시 해 주세요.", "error"); return; }
  lsay("로그인했어요.", "ok");
  if (window.AFTER_LOGIN) { window.AFTER_LOGIN(v.body.username); return; }
  location.href = "/private";
}

document.getElementById("login-form")?.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const btn = document.getElementById("login-btn");
  btn.disabled = true;
  try { await login(document.getElementById("login-username").value.trim()); }
  finally { btn.disabled = false; }
});
