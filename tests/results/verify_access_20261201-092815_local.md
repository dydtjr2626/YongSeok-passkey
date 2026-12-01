Playwright 가상 인증기로 확인한 것이며 실제 갤럭시 지문과 PC QR 승인은 포함하지 않는다.

# 배포 전 접근 권한 점검 기록

- 실행 시각: 2026-12-01 09:28:15
- 서버: http://localhost:5100 (로컬 임시 서버)
- 쿠키, 세션 값, 토큰, 서명 값은 이 파일에 적지 않았다.

## 요약

| 번호 | 점검 | 성공 확인 | 거절 확인 | 실패 |
|---|---|---|---|---|
| 1 | 비로그인 접근 | 2 | 31 | 0 |
| 2 | 다른 사용자의 데이터 | 4 | 16 | 0 |
| 3 | 관리자가 아닌 사람의 관리자 기능 | 2 | 37 | 0 |

## 1. 비로그인 접근

| 구분 | 확인한 내용 | 요청 | 응답 | 결과 | 비고 |
|---|---|---|---|---|---|
| 거절 확인 | 로그인 없이 보호된 주소 | GET /api/me | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | GET /api/private/items | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | GET /api/memos | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | GET /api/passkeys | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | GET /api/my/activity | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | GET /api/admin/users | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | GET /api/admin/inquiries | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | GET /api/admin/activity | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | GET /api/admin/invites | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/memos | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/inquiries | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/passkeys/add/options | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/passkeys/add/verify | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/reauth/options | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/reauth/verify | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/admin/users/2/approve | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/admin/users/2/revoke | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/admin/users/2/block | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/admin/users/2/unblock | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/admin/cleanup | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/admin/invites | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/qr/approve | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | POST /api/qr/start | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | DELETE /api/memos/1 | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | DELETE /api/passkeys/1 | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | DELETE /api/admin/users/2 | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | DELETE /api/admin/inquiries/1 | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | DELETE /api/admin/invites/1 | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | PATCH /api/passkeys/1 | 401 | 통과 |  |
| 거절 확인 | 로그인 없이 보호된 주소 | GET /private | 401 | 통과 |  |
| 거절 확인 | 그 요청들 뒤에도 계정 목록(승인, 차단, 삭제 상태)이 그대로 | GET /api/admin/users (소유자) | 같음 | 통과 |  |
| 성공 확인 | 공개 소개 페이지와 로그인 화면은 로그인 없이 열린다 | GET / | 200 | 통과 |  |
| 성공 확인 | 로그인 화면 | GET /login | 200 | 통과 |  |

## 2. 다른 사용자의 데이터

| 구분 | 확인한 내용 | 요청 | 응답 | 결과 | 비고 |
|---|---|---|---|---|---|
| 성공 확인 | A가 자기 메모를 쓴다 | POST /api/memos (A) | 200 | 통과 |  |
| 성공 확인 | A는 자기 메모를 본다 | GET /api/memos (A) | 200, 1건 | 통과 |  |
| 거절 확인 | B는 A의 메모를 받지 못한다 | GET /api/memos (B) | 200, 0건 | 통과 |  |
| 거절 확인 | 요청에 A를 적어도 B는 A의 메모를 받지 못한다 | GET /api/memos?user_id=<A>&username=<A> (B) | 200, 0건 | 통과 |  |
| 거절 확인 | B가 A의 메모 번호로 삭제 | DELETE /api/memos/<A의 메모> (B) | 404 | 통과 |  |
| 거절 확인 | 그 뒤에도 A의 메모는 그대로 | GET /api/memos (A) | 200, 1건 | 통과 |  |
| 거절 확인 | 본문에 A를 적어 써도 A의 메모에는 들어가지 않고 B의 메모로 저장된다 | POST /api/memos (B, 본문에 user_id=A) | 200, A 1건, B 1건 | 통과 |  |
| 거절 확인 | 승인 대기 계정은 메모를 못 읽는다 | GET /api/memos (승인 대기) | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정은 메모를 못 쓴다 | POST /api/memos (승인 대기) | 403 | 통과 |  |
| 성공 확인 | 각자 자기 패스키 목록만 받는다(각 1개) | GET /api/passkeys (A, B, 소유자) | A 1, B 1, 소유자 1 | 통과 |  |
| 거절 확인 | A가 B의 패스키 번호로 삭제 | DELETE /api/passkeys/<B의 것> (A) | 404 없는 패스키입니다. | 통과 |  |
| 거절 확인 | A가 B의 패스키 이름 바꾸기 | PATCH /api/passkeys/<B의 것> (A) | 404 | 통과 |  |
| 거절 확인 | A가 소유자의 패스키 번호로 삭제 | DELETE /api/passkeys/<소유자의 것> (A) | 404 없는 패스키입니다. | 통과 |  |
| 거절 확인 | A가 소유자의 패스키 이름 바꾸기 | PATCH /api/passkeys/<소유자의 것> (A) | 404 | 통과 |  |
| 거절 확인 | 그 뒤에도 B와 소유자의 패스키 개수와 이름이 그대로 | GET /api/passkeys (B, 소유자) | B 1, 소유자 1 | 통과 |  |
| 거절 확인 | A에게 발급된 챌린지로 만든 패스키를 B의 세션으로 추가 | POST /api/passkeys/add/verify (B 세션, A의 챌린지) | 401, B의 패스키 1개 | 통과 |  |
| 거절 확인 | A의 접속 기록에는 A의 기록만 들어 있다 | GET /api/my/activity (A) | 200, 계정 ['v8aa3ae311'] | 통과 |  |
| 거절 확인 | 요청에 B를 적어도 B의 접속 기록은 오지 않는다 | GET /api/my/activity?user_id=<B> (A) | 200, 계정 ['v8aa3ae311'] | 통과 |  |
| 성공 확인 | 승인된 계정은 소유자 자료만 받는다(계정별 자료가 아니라 소유자 한 명의 자료) | GET /api/private/items (A, B) | A 200, B 200 | 통과 |  |
| 거절 확인 | 승인 대기 계정은 소유자 자료가 403 | GET /api/private/items (승인 대기) | 403 | 통과 |  |

## 3. 관리자가 아닌 사람의 관리자 기능

| 구분 | 확인한 내용 | 요청 | 응답 | 결과 | 비고 |
|---|---|---|---|---|---|
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | GET /api/admin/users | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | GET /api/admin/inquiries | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | GET /api/admin/activity | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | GET /api/admin/activity?user_id=1 | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | GET /api/admin/invites | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | POST /api/admin/users/4/approve | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | POST /api/admin/users/2/revoke | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | POST /api/admin/users/1/revoke | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | POST /api/admin/users/3/block | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | POST /api/admin/users/1/block | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | POST /api/admin/users/3/unblock | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | POST /api/admin/cleanup | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | POST /api/admin/invites | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | DELETE /api/admin/users/3 | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | DELETE /api/admin/users/1 | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | DELETE /api/admin/inquiries/1 | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)이 관리자 기능 호출 | DELETE /api/admin/invites/1 | 403 | 통과 |  |
| 거절 확인 | 승인된 일반 계정(A)의 호출들 뒤에도 계정, 문의, 초대 상태가 그대로 | GET /api/admin/* (소유자) | 같음 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | GET /api/admin/users | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | GET /api/admin/inquiries | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | GET /api/admin/activity | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | GET /api/admin/activity?user_id=1 | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | GET /api/admin/invites | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | POST /api/admin/users/4/approve | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | POST /api/admin/users/2/revoke | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | POST /api/admin/users/1/revoke | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | POST /api/admin/users/3/block | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | POST /api/admin/users/1/block | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | POST /api/admin/users/3/unblock | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | POST /api/admin/cleanup | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | POST /api/admin/invites | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | DELETE /api/admin/users/3 | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | DELETE /api/admin/users/1 | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | DELETE /api/admin/inquiries/1 | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)이 관리자 기능 호출 | DELETE /api/admin/invites/1 | 403 | 통과 |  |
| 거절 확인 | 승인 대기 계정(C)의 호출들 뒤에도 계정, 문의, 초대 상태가 그대로 | GET /api/admin/* (소유자) | 같음 | 통과 |  |
| 거절 확인 | /api/me가 일반 계정에는 관리자로 알리지 않는다 | GET /api/me (A) | is_admin=False | 통과 |  |
| 참고 | 관리 화면은 /private 안에 숨겨진 영역이고, 그 안의 데이터는 위의 관리자 API로만 오며 모두 403이다 | GET /private (A) | 200 | 통과 |  |
| 성공 확인 | 소유자는 관리자 기능을 쓸 수 있다 | GET /api/admin/users (소유자) | 200, 4명 | 통과 |  |
| 성공 확인 | 소유자는 문의를 읽을 수 있다 | GET /api/admin/inquiries (소유자) | 200 | 통과 |  |

## 실패한 확인

없음

## 확인하지 못한 것

- 실제 기기와 실제 사용자 계정은 쓰지 않았다. 모든 계정은 이 실행에서 만든 확인용 계정이다.
- 같은 시간에 여러 요청을 보내는 경쟁 상황, IP당 요청 제한, 계정 수 상한은 확인하지 않았다(서버에 없다).
- 정확한 응답 문구가 아니라 상태 코드와 상태 변화(목록, 개수, 이름)로 판단했다.
