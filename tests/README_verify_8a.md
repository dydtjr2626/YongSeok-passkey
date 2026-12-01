# verify_8a.py 사용법

PLAN 8번 (a)의 여덟 항목을 Playwright 가상 인증기로 한 번에 돌려 `tests/results/`에 읽기 쉬운 기록을 남긴다. 실제 갤럭시 지문과 PC QR 승인은 포함하지 않는다.

## 로컬 (임시 DB)

서버를 임시 DB로 따로 띄운다. 기존 `data/`의 DB는 쓰지 않는다.

```powershell
$tmp = Join-Path $env:TEMP "v8a"; New-Item -ItemType Directory -Force $tmp | Out-Null
$env:DB_PATH = "$tmp\v8a.db"; $env:RP_ID = "localhost"; $env:ORIGIN = "http://localhost:5100"
$env:ADMIN_USERNAME = "v8aowner"; $env:PORT = "5100"
.\.venv\Scripts\python.exe app.py
```

다른 창에서:

```powershell
.\.venv\Scripts\python.exe tests\verify_8a.py --base http://localhost:5100 --db "$env:TEMP\v8a\v8a.db" --owner v8aowner
```

- `--owner`: 서버를 띄울 때 정한 `ADMIN_USERNAME`. 새 DB에서 이 이름으로 가장 먼저 가입해 소유자 역할을 맡는다(항목 2와 항목 8의 일부).
- `--db`: 서버가 쓰는 임시 DB. 챌린지와 QR 만료를 DB의 만료 시각을 과거로 바꿔서 보고, 저장된 열을 읽는 데 쓴다. `data/` 아래 DB는 거부한다.
- 서버를 다시 돌릴 때는 DB 파일을 지우고 새로 띄운다(소유자 이름이 이미 쓰였으면 소유자 확인이 못 돌림이 된다).

## 배포 뒤 고정 주소

```powershell
.\.venv\Scripts\python.exe tests\verify_8a.py --base https://배포주소
```

- 소유자 이름으로 가입하지 않는다. 소유자 승인이 필요한 확인과 DB를 바꿔야 하는 확인(만료)은 "못 돌림"으로 기록된다.
- 확인용 계정(이름이 `v8a`로 시작)이 서버에 남는다. 소유자 화면에서 지울 수 있다.
- 환경변수로도 줄 수 있다: `VERIFY_BASE`, `VERIFY_DB`, `VERIFY_OWNER`, `VERIFY_OUT`.

## 파일

- `verify_8a.py`: 본체. 결과 파일은 `results/verify_8a_<날짜>-<시각>_<local|remote>.md`.
- `qr_decode.py`: 서버가 돌려주는 QR 이미지(SVG)에서 주소를 읽는 보조 코드. QR 요청 항목에서 토큰을 얻는 데만 쓴다.
- `dev_*_check.py`: 개발 중 확인용. 그대로 둔다.

실패가 하나라도 있거나 중간에 멈추면 종료 코드가 1이다.
