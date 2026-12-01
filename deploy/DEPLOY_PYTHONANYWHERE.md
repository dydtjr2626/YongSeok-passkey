# PythonAnywhere 배포 순서

이 문서는 직접 계정에 올리는 사람이 따라 하는 순서입니다. 계정 만들기와 로그인은 본인이 합니다.

## 확인된 것과 확인하지 못한 것

- 무료 계정은 `사용자이름.pythonanywhere.com` 주소를 받고 HTTPS가 됩니다. (PythonAnywhere 도움말과 요금 페이지 검색 결과)
- 무료 계정은 서버에서 바깥으로 나가는 연결이 허용 목록에 있는 사이트의 HTTP(S)로 제한됩니다. 그래서 서버가 직접 이메일(SMTP)을 보내는 기능은 무료 계정에서 쓸 수 없는 것으로 보입니다. 이 앱은 이메일을 보내지 않고 문의를 DB에 저장합니다.
- 사용자 지정 도메인은 유료 기능입니다. 이 앱은 기본 주소만 씁니다.
- 확인하지 못한 것: 현재 PythonAnywhere가 제공하는 Python 버전 목록(이 앱은 `webauthn`이 요구하는 3.10 이상이 필요), 무료 웹앱의 만료와 연장 규칙, 무료 계정의 디스크 용량과 SQLite 파일 보존, `X-Forwarded-For`가 접속자 IP를 어떻게 담아 주는지. 배포하면서 직접 확인해야 합니다.

## 올릴 파일

올릴 것: `app.py`, `schema.sql`, `sample_data.py`, `requirements.txt`, `public/`, `web/`, `deploy/` 는 올리지 않아도 됩니다.
올리지 않을 것: `.venv/`, `data/`, `tests/`, `__pycache__/`.

주의: `public/images/wodia.png`에는 실제 일정과 메모가 보이는 캡처가 들어 있습니다(PLAN 10번). 제출용 주소에 올리기 전에 샘플 데이터로 다시 찍은 이미지로 바꾸거나 빼야 합니다.

## 순서

1. PythonAnywhere에 가입하고 로그인합니다.
2. Files 탭에서 `/home/<사용자이름>/passkey-site/` 폴더를 만들고 위 파일들을 올립니다. (zip을 올려 Bash 콘솔에서 `unzip`해도 됩니다.)
3. Bash 콘솔에서 가상환경을 만듭니다. Python은 3.10 이상인 버전을 고릅니다.
   ```
   mkvirtualenv passkey --python=python3.10
   pip install -r /home/<사용자이름>/passkey-site/requirements.txt
   ```
   (`python3.10` 이름은 계정에서 제공하는 3.10 이상 버전으로 바꿉니다.)
4. Web 탭에서 "Add a new web app" - Manual configuration - 위와 같은 Python 버전을 고릅니다.
5. Virtualenv 칸에 `/home/<사용자이름>/.virtualenvs/passkey`를 적습니다.
6. WSGI 설정 파일을 열어 `deploy/wsgi_pythonanywhere.py` 내용으로 바꾸고 `<사용자이름>`을 채웁니다. `RP_ID`는 호스트 이름만, `ORIGIN`은 `https://`를 붙인 전체 주소여야 합니다.
7. Web 탭에서 Reload를 누릅니다.
8. 비공개 영역의 소유자 자리를 선점당하지 않도록, 배포하자마자 본인이 `ADMIN_USERNAME`으로 정한 이름(기본값 `김용석`)으로 가장 먼저 가입합니다. 갤럭시에서 지문으로 패스키를 새로 만듭니다. (주소가 바뀌었으므로 터널에서 만든 패스키는 쓸 수 없습니다.)
9. 로그인 없이 `/api/private/items`가 401인지, 시크릿 창에서 공개 5쪽이 열리는지 확인합니다.
10. 갤럭시 지문 로그인, PC에서 QR 승인 로그인을 한 번씩 해 보고, 소유자 화면의 서버 기록(`audit_log`)에서 `device_type`, `backed_up`, IP, User-Agent가 남았는지 봅니다. 이 기록은 `data/app.db`에서 Bash 콘솔의 `sqlite3`로 읽을 수 있습니다.
11. IP가 PythonAnywhere 내부 주소로만 찍히면 WSGI 파일의 `TRUST_XFF` 줄 주석을 풀어 다시 확인합니다. 실제 접속자 IP가 찍히는지 확인하기 전에는 켜지 않습니다.

## 기억할 것

- `RP_ID`가 바뀌면 이전에 만든 패스키는 쓸 수 없습니다. 주소를 확정한 뒤 패스키를 만드세요.
- 환경변수는 WSGI 파일 안에 들어 있으므로 이 파일을 공개 저장소에 올리지 마세요. 지금 들어 있는 값에는 비밀값이 없지만, 습관으로 둡니다.
