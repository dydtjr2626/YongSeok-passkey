# PythonAnywhere의 Web 탭에 있는 WSGI 설정 파일 내용으로 붙여 넣는 예시입니다.
# <사용자이름>과 폴더 이름을 자기 것으로 바꿉니다.
import os
import sys

PROJECT = "/home/<사용자이름>/passkey-site"
if PROJECT not in sys.path:
    sys.path.insert(0, PROJECT)

# 주소가 정해지면 아래 두 값을 그 주소로 맞춥니다. (스킴 https, 포트와 끝의 / 없음)
os.environ["RP_ID"] = "<사용자이름>.pythonanywhere.com"
os.environ["ORIGIN"] = "https://<사용자이름>.pythonanywhere.com"
os.environ["ADMIN_USERNAME"] = "김용석"
os.environ["DB_PATH"] = PROJECT + "/data/app.db"
# 접속자 IP 기록용. 배포 뒤 audit_log의 ip가 실제 접속자 값인지 확인한 다음에만 켭니다.
# os.environ["TRUST_XFF"] = "1"

from app import app as application  # noqa: E402
