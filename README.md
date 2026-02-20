# 모집인원 변화 모니터

유웨이/진학사 경쟁률·모집 테이블을 주기적으로 수집해, `의예과/의학과` 키워드 대상 모집인원 변화를 텔레그램으로 알리는 모니터입니다.
기본 설정은 `수의예과`, `한의예과`를 제외해 의대/치대 중심으로 추적합니다.
목록 페이지에서 각 대학의 `경쟁률 보기` 상세 페이지까지 추적해 실제 모집단위 테이블을 수집합니다.

## 알림 규칙

- 최초 실행은 **베이스라인 저장만** 하고 알림을 보내지 않습니다.
- 이후 아래 변화만 알림 전송:
  - `미표시(None) -> n(>0)`
  - `기존 n -> 더 큰 m`
- 감소/삭제(`n -> 0`, `n -> None`)는 알림하지 않습니다.
- 이벤트는 건별 즉시 1건 전송합니다.
- 대학별 마감 1시간 이내 구간에 들어오면, 의예/치의예(치의학과 포함) 모집이 있는 대학에 대해 마감 임박 알림 1회 전송합니다.
- 마감 1시간 미만에서 의예/치의예 모집인원 변화 이벤트가 발생하면 동일 메시지를 연속 5회 전송합니다.

## 요구사항

- Python 3.10+
- 텔레그램 Bot Token / Chat ID
- Chromium (Playwright 설치 스크립트에서 자동 설치)

## 빠른 시작

```bash
cp .env.example .env
# .env 값 수정

bash deploy/install.sh
.venv/bin/python run.py
```

## 환경 변수

필수:

- `SOURCE_URL` 또는 `SOURCE_URLS` (콤마 구분 다중 URL)
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`

선택:

- `SOURCE_URLS` (예: `https://apply.jinhakapply.com/SmartRatio,https://info.uway.com/power/?isApply=1`)
- `POLL_INTERVAL_SECONDS` (기본 120)
- `PAGE_TIMEOUT_SECONDS` (기본 45)
- `HEADLESS` (기본 true)
- `UNIVERSITY_ALLOW_KEYWORDS` (기본: 내장 의대/치대 개설 대학 목록, `ALL`이면 대학 제한 해제)
- `DEPARTMENT_INCLUDE_KEYWORDS` (기본 `의예과,의학과`)
- `DEPARTMENT_EXCLUDE_KEYWORDS` (기본 `수의예과,한의예과`)
- `FAILURE_ALERT_THRESHOLD_SECONDS` (기본 600)
- `FORCE_DEADLINE_MINUTES` (테스트용. `now + N분`으로 마감시각 강제)
- `DEADLINES_CSV_PATH` (수동 마감시각 CSV, 기본 `data/deadlines.csv`)
- `QUOTA_OVERRIDES_CSV_PATH` (수동 모집인원 보정 CSV, 기본 `data/quota_overrides.csv`)
- `DB_PATH` (기본 `data/monitor.db`)
- `LOG_LEVEL` (기본 `INFO`)

## Ubuntu VPS + systemd

1. 코드 배치(예: `/opt/rader`)
2. 가상환경/의존성 설치:

```bash
cd /opt/rader
bash deploy/install.sh
cp .env.example .env
# .env 수정
```

3. 서비스 등록:

```bash
sudo cp deploy/uway-monitor.service /etc/systemd/system/uway-monitor.service
sudo systemctl daemon-reload
sudo systemctl enable --now uway-monitor
sudo systemctl status uway-monitor
```

## 운영 포인트

- 알림은 DB outbox 큐를 통해 전송되어, 텔레그램 일시 오류 시 재시도됩니다.
- 연속 수집 실패가 `FAILURE_ALERT_THRESHOLD_SECONDS`를 넘으면 장애 알림 1회 전송, 복구 시 복구 알림 1회 전송합니다.
- 소스 추가/전환은 `SOURCE_URL` 또는 `SOURCE_URLS`만 교체하면 됩니다.
- 마감시각은 목록 접수기간 자동 파싱 + `DEADLINES_CSV_PATH` 수동 파일이 있으면 수동값 우선 적용됩니다.
- 소스에 미노출되는 대학/라운드는 `QUOTA_OVERRIDES_CSV_PATH`로 수동 보정할 수 있습니다.

## 마감 데이터 제공 형식

요청하신 운영 기준:
- 캠퍼스 분리 운영 (`연세대학교(서울)` / `연세대학교(미래)` 같이 별도 행)
- 같은 대학 다중 일정이면 가장 이른 시각 사용
- 의예/치의예 추적 대상 대학만 작성
- 시간 없는 날짜는 수동으로 시간 포함해 제공

필수 컬럼:
- `university` (대학명, 캠퍼스 포함 가능)
- `close_at_kst` (`YYYY-MM-DD HH:MM`, 한국시간)

선택 컬럼:
- `enabled` (`true/false`, 기본 true)
- `round`
- `source_note`
- `updated_at`

예시 파일: `deadlines.example.csv`

운영 파일 생성:

```bash
mkdir -p data
cp deadlines.example.csv data/deadlines.csv
# data/deadlines.csv를 실제 값으로 수정
```

## 모집인원 수동 보정 CSV (선택)

필수 컬럼:
- `university`
- `department`
- `quota`

선택 컬럼:
- `enabled` (`true/false`, 기본 true)
- `source_note`

예시:

```csv
university,department,quota,enabled,source_note
경북대학교,의예과,2,true,입학처 공지 기준
```

## 테스트

```bash
.venv/bin/pytest -q
```

## 대시보드

모니터 DB를 읽어 대학별/학과별 현황을 한눈에 확인할 수 있습니다.

```bash
.venv/bin/python dashboard.py --host 0.0.0.0 --port 8787
```

브라우저에서 `http://localhost:8787` 접속:
- 대학별 요약(학과 수, 모집중 건수, 총 모집인원, 마감시각, 남은시간)
- 접수 마감 현황(마감시각, 남은시간, 상태 배지)
- 학과별 상세(전형, 소스, 모집인원, 최초/최근 수집시각)
- 최근 알림 로그(outbox)

참고:
- 마감시각은 수집 주기마다 자동 계산되어 DB `deadlines` 테이블에 저장됩니다.
- 대시보드는 기본 20초마다 자동 새로고침합니다.

## 강제 이벤트 테스트

실제 사이트에서 변화가 없어도, 저장된 state를 인위적으로 조정해 이벤트를 재현할 수 있습니다.

1. 베이스라인 1회 수집:

```bash
.venv/bin/python run_once.py
```

2. 현재 저장된 프로그램 키 확인:

```bash
.venv/bin/python scripts/list_programs.py | rg '의예과|치의예과|의학과|치의학과'
```

3. 이벤트 강제 생성:

```bash
# 증가 이벤트 유도: 이전 quota를 낮춰둠
.venv/bin/python scripts/force_event.py --program-key '경북대학교::의예과' --mode increased --delta 2

# 생성 이벤트 유도: 이전 quota를 NULL로 변경
.venv/bin/python scripts/force_event.py --program-key '경북대학교::치의예과' --mode created
```

4. 1회 실행으로 감지/알림 확인:

```bash
.venv/bin/python run_once.py
```

5. outbox 확인(선택):

```bash
sqlite3 data/monitor.db \"SELECT kind, message, sent_at FROM outbox ORDER BY created_at DESC LIMIT 20;\"
```

참고:
- 텔레그램 전송까지 검증하려면 정상 토큰/채팅ID를 사용하세요.
- 감지 로직만 확인하려면 임시로 잘못된 토큰을 넣고 `outbox`에 메시지가 쌓이는지 확인하면 됩니다.

### 마감 임박/5회 긴급 알림 테스트

실제 마감 시각을 기다리지 않고 테스트하려면:

1. `.env`에 아래를 추가:

```bash
FORCE_DEADLINE_MINUTES=30
```

2. 증가 이벤트를 강제로 만든 뒤:

```bash
.venv/bin/python scripts/force_event.py --program-key '경북대학교::의예과' --mode increased --delta 2
```

3. 1회 실행:

```bash
.venv/bin/python run_once.py
```

확인 포인트:
- `deadline_1h` 종류 메시지 1건(대학별 1회)
- `quota_event` 메시지 중 해당 이벤트가 `긴급 반복 알림 1/5 ... 5/5`로 5건

테스트가 끝나면 `FORCE_DEADLINE_MINUTES`는 비워서 운영 모드로 복귀하세요.

## 디버깅 팁

- 사이트 구조 변경 의심 시:
  - `HEADLESS=false`로 실행해서 실제 렌더링 확인
  - 로그(`logs/monitor.log`)에서 `tables/rows/targets` 카운트 확인
  - 필요 시 `uway_monitor/parser.py`의 헤더 키워드 후보를 조정
