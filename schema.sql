PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  user_handle BLOB NOT NULL UNIQUE,
  created_at INTEGER NOT NULL,
  role TEXT NOT NULL DEFAULT 'user',      -- 'admin'(소유자) 또는 'user'
  approved INTEGER NOT NULL DEFAULT 0,    -- 1이면 소유자의 비공개 자료를 볼 수 있다
  blocked_until INTEGER,                  -- 이 시각까지 일시 차단 (지나면 자동 해제)
  block_reason TEXT
);

-- 공개키와 자격 증명 ID만 저장한다. 개인키는 서버로 오지 않는다.
CREATE TABLE IF NOT EXISTS credentials (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  credential_id TEXT NOT NULL UNIQUE,
  public_key BLOB NOT NULL,
  sign_count INTEGER NOT NULL DEFAULT 0,
  transports TEXT,
  name TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  device_type TEXT,
  backed_up INTEGER,
  aaguid TEXT,
  attestation_fmt TEXT
);

-- 챌린지: 32바이트 무작위, 서버 저장, 5분 유효, 1회용.
-- 등록은 검증이 끝나기 전까지 users에 아무것도 만들지 않으므로,
-- 새 계정의 이름과 user_handle은 여기에 임시로 둔다.
CREATE TABLE IF NOT EXISTS challenges (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  purpose TEXT NOT NULL,
  challenge TEXT NOT NULL UNIQUE,
  user_id INTEGER,
  pending_username TEXT,
  pending_user_handle BLOB,
  expires_at INTEGER NOT NULL,
  used INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS private_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  title TEXT NOT NULL,
  body TEXT NOT NULL
);

-- 내 메모: 승인된 계정이 이 포트폴리오를 보며 적는 개인 메모. 적은 계정만 읽고 지울 수 있다.
CREATE TABLE IF NOT EXISTS memos (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  body TEXT NOT NULL,
  created_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  event TEXT NOT NULL,
  success INTEGER NOT NULL,
  user_id INTEGER,
  username TEXT,
  ip TEXT,
  user_agent TEXT,
  device_type TEXT,
  backed_up INTEGER,
  detail TEXT
);

-- QR 로그인 요청: 5분 유효, 1회용. QR에 들어가는 토큰과 PC가 기다릴 때 쓰는 비밀값은 서로 다르고,
-- 둘 다 해시만 저장한다. (QR을 본 사람이 PC 대신 세션을 받아 가지 못하게 하려는 분리)
CREATE TABLE IF NOT EXISTS qr_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  token_hash TEXT NOT NULL UNIQUE,
  poll_hash TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'pending',
  user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  used INTEGER NOT NULL DEFAULT 0,
  created_ip TEXT,
  created_ua TEXT,
  purpose TEXT NOT NULL DEFAULT 'login',  -- 'login'(컴퓨터 로그인) 또는 'reauth'(로그인한 컴퓨터의 다시 확인)
  session_hash TEXT                       -- reauth일 때 요청한 컴퓨터의 세션
);

-- 차단된 사람이 소유자에게 남기는 문의 (이메일을 보내지 않고 서버에만 저장한다)
CREATE TABLE IF NOT EXISTS inquiries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  message TEXT NOT NULL,
  created_at INTEGER NOT NULL
);

-- 소유자가 만드는 일회용 초대 링크. 링크로 패스키를 만들면 자동 승인된다. 토큰은 해시만 저장한다.
CREATE TABLE IF NOT EXISTS invites (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  token_hash TEXT NOT NULL UNIQUE,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  used INTEGER NOT NULL DEFAULT 0,
  used_at INTEGER,
  used_by INTEGER
);
