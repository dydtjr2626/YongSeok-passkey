# 자기소개 페이지의 패스키(WebAuthn) 로그인

김용석 자기소개 페이지에 비공개 영역을 붙이고, 비밀번호 없이 패스키(WebAuthn)로만 로그인하게 만든 서버와 화면입니다.

- 공개 소개 5쪽(`public/`)은 로그인 없이 누구나 봅니다. 인증은 비공개 영역에만 적용합니다.
- 서버에는 공개키와 자격 증명 ID 같은 공개 정보만 저장하고, 개인키는 서버로 오지 않습니다.
- 비공개 영역에 들어 있는 자료는 모두 직접 만든 가상 내용입니다(`sample_data.py`).

## 무엇을 직접 만들었고 무엇을 라이브러리에 맡겼나

| 구분 | 내용 |
|---|---|
| 직접 구현 | 챌린지 발급, 5분 만료, 1회 사용 / 세션과 로그아웃 / 비공개 자료 접근 제한(소유자 승인) / QR 로그인 / 감사 기록 |
| 라이브러리 | `py_webauthn`(`webauthn` 패키지): 등록 옵션 만들기, 서명과 attestation 검증. `segno`: QR 이미지 만들기. 웹 서버는 Flask |
| 저장소 | SQLite (`schema.sql`) |

QR 로그인은 표준 WebAuthn 하이브리드가 아니라 직접 만든 방식입니다. PC가 일회용 요청을 만들어 QR로 보여 주면, 핸드폰이 패스키로 로그인한 상태에서 그 요청을 승인하고, 승인되면 PC에 세션이 생깁니다.

## 네 흐름이 지나는 곳

서버는 모두 `app.py`에 있고, 브라우저 쪽 코드는 `web/` 아래에 있습니다.

| 흐름 | 서버 (`app.py`) | 화면과 브라우저 코드 |
|---|---|---|
| 등록 | `POST /api/register/options`, `POST /api/register/verify` | `web/login.html`, `web/assets/passkey.js`의 `register` |
| 로그인 | `POST /api/login/options`, `POST /api/login/verify` | `web/login.html`, `web/assets/passkey.js`의 `login` |
| 로그아웃 | `POST /api/logout` | `web/assets/private.js` |
| 비공개 자료 조회 | `GET /private`(세션이 없으면 로그인 안내만), `GET /api/private/items`(세션과 승인 필요, 없으면 401, 승인 전은 403) | `web/private.html`, `web/assets/private.js` |
| QR 로그인 | `POST /api/qr/start`, `GET /api/qr/status`, `POST /api/qr/approve` | PC: `web/assets/qr.js`, 핸드폰 승인 화면: `web/approve.html`, `web/assets/approve.js` |

함께 볼 만한 함수: `new_challenge`와 `consume_challenge`(챌린지 발급과 1회 사용), `issue_session`과 `current_user`(세션), `audit`(감사 기록).

비공개 내용은 HTML 소스에 들어 있지 않고 `GET /api/private/items` 응답으로만 받습니다.

## 접근 구조

- 소유자 이름(`ADMIN_USERNAME`, 기본값 `김용석`)으로 가장 먼저 가입한 계정이 소유자가 됩니다.
- 나머지 계정은 승인 대기이고, 소유자가 승인한 계정만 소유자 자료를 봅니다. 승인 전, 승인 취소, 차단된 계정은 403입니다.
- 승인된 계정은 자기만 보는 "내 메모"도 씁니다. 다른 계정의 메모는 읽지도 지우지도 못합니다(남의 번호로 지우면 404).
- 패스키 삭제, 계정 삭제, 초대 링크 만들기 같은 중요한 동작은 최근 1분 안에 패스키로 다시 확인했을 때만 됩니다.
- 내 메모는 암호화하지 않습니다. 서버를 운영하는 사람이 DB 파일을 열면 읽을 수 있습니다.

## 로컬에서 실행

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:RP_ID = "localhost"; $env:ORIGIN = "http://localhost:5000"
.\.venv\Scripts\python.exe app.py
```

- `RP_ID`는 호스트 이름만, `ORIGIN`은 `https://`(로컬은 `http://`)를 붙인 전체 주소입니다. 주소가 바뀌면 이전에 만든 패스키는 쓸 수 없습니다.
- DB 위치는 `DB_PATH`(기본값 `data/app.db`)입니다. `data/`와 `*.db`는 저장소에 올리지 않습니다.
- PythonAnywhere에 올리는 순서는 `deploy/DEPLOY_PYTHONANYWHERE.md`에 있습니다.

## 확인 기록

- `tests/verify_8a.py`: Playwright 가상 인증기로 확인하는 항목(로그인 없이 접근, 승인 구조, 챌린지 재사용과 만료, 패스키 삭제 후 로그인, 로그아웃 뒤 세션, 개인키가 요청에 없다는 것, `excludeCredentials`, QR 요청)을 한 번에 돌립니다. 사용법은 `tests/README_verify_8a.md`, 결과는 `tests/results/`에 있습니다. 이것은 가상 인증기로 확인한 것이며 실제 지문과 QR 승인은 포함하지 않습니다.
- `tests/dev_*_check.py`: 개발 중에 쓴 확인 스크립트입니다.
- 실제 기기 확인: 임시 개발 주소에서 갤럭시 지문 등록과 로그인, PC에서 QR을 띄워 갤럭시로 승인하는 로그인을 확인했습니다. 아이폰 Safari의 Face ID 등록은 서버 기록상 성공했습니다. 표준 WebAuthn 하이브리드는 PC에 블루투스가 없어 확인하지 않았습니다. 자세한 것은 `PROGRESS.md`에 있습니다.

## 아직 못 막은 것

- 동기화되는 패스키는 `sign_count`가 0 그대로라 복제 탐지가 작동하지 않습니다.
- attestation 신뢰 체인을 검증하지 않습니다.
- 패스키가 모두 사라지면 복구 수단이 없습니다.
- 공격자가 자기 PC의 QR을 피해자에게 찍게 하는 경우를 완전히 막지 못합니다. 승인 화면에 요청한 PC의 브라우저와 IP를 보여 줘서 줄일 뿐입니다.
- 승인 대기 계정도 서버의 패스키 API는 쓸 수 있습니다(화면에서만 숨김).
- 가입 수 상한과 IP당 요청 제한이 없습니다(QR 요청 대기 수 제한만 있음).
- 초대 링크가 새어 나가면 다른 사람이 먼저 패스키를 만들 수 있습니다.
