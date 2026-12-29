# 1차 버전 설계

기획과 결정 기록: issue #7

## 1. 범위

**1차에 포함**
- 로그인 (Owner 한 명)
- 피드 추가·삭제, 주기 수집
- 페이지 URL 저장
- 피드 글과 저장 URL의 통합 목록, 읽음 처리
- Discord webhook 전송

**2차 이후:** `/save` 명령, Discord 버튼, 전송 규칙(채널 분기, 하루 요약), 본문 추출, 태그

**하지 않음:** 다중 사용자, AI 요약, 모바일 앱, 전문 검색

"서비스에서 읽기"는 1차에서 제목, 요약(텍스트), 원문 링크까지다.

## 2. 구성

| 역할 | 선택 |
|---|---|
| 화면 | SvelteKit 정적 빌드(SSR 없음), shadcn-svelte, Iconoir(`@iconify-json/iconoir`) |
| API, 수집, 전송 | FastAPI, Cloudflare Python Workers |
| DB | Cloudflare D1 |
| 주기 실행 | Cron Triggers (1분) |
| 로그인 | Cloudflare Access |

Worker 하나가 정적 파일, `/api/*`, cron을 모두 담당하는 것을 목표로 한다. Python Worker에서 이 조합이 되는지는 첫 구현에서 확인하고, 안 되면 이 문서를 고친다.

```text
브라우저 ─ Access ─ Worker(정적 화면, /api) ─ D1
Cron(1분) ─ Worker(수집 → 저장 → 전송) ─ RSS 사이트, Discord webhook
```

### 코드 구조

```text
backend/
  core/       # 피드 해석, 중복 판정, 메시지 구성 (Cloudflare 의존 없음)
  adapters/   # D1, HTTP, 설정 (Cloudflare 의존)
  api/        # FastAPI 라우터
frontend/     # SvelteKit
docs/
```

VM으로 옮길 때는 `adapters/`와 실행 진입점만 바꾸는 것을 목표로 한다.

## 3. 데이터

| 테이블 | 주요 컬럼 |
|---|---|
| `feeds` | `id`, `url`(unique), `title`, `status`(`pending`/`ok`/`error`), `etag`, `last_modified`, `next_fetch_at`, `fail_count`, `last_error` |
| `items` | `id`, `feed_id`(저장 URL은 null), `dedupe_key`, `url`, `title`, `summary`, `published_at`, `created_at`, `read_at` |
| `deliveries` | `item_id`(unique), `status`(`pending`/`sent`/`failed`), `attempts`, `next_attempt_at`, `sent_at` |

- `dedupe_key`: 피드 글은 `guid`, 없으면 `link`, 둘 다 없으면 제목+발행일의 해시. `(feed_id, dedupe_key)`는 unique다.
- 저장 URL은 정규화한 URL이 unique다.
- 피드를 삭제하면 그 피드의 글과 전송 대기도 삭제한다.

## 4. 동작

### 피드 등록
1. `pending`으로 저장하고 화면에 "처리 중입니다. 잠시 후 확인해주세요"를 보여준다.
2. 다음 cron이 `pending` 피드를 먼저 수집한다.
3. 최근 글을 최대 50개 저장한다.
4. 최근 5개만 전송 대기에 넣는다. 나머지는 Discord로 보내지 않는다.
5. 실패하면 `error`와 이유를 화면에 보여준다.

### 주기 수집
- cron 한 번에 `next_fetch_at`이 지난 피드를 최대 3개 처리한다. 30분 주기에서 약 90개가 한도다.
- `ETag`/`Last-Modified`로 조건부 요청을 한다. `304`면 해석하지 않는다.
- 새 글만 저장하고 전송 대기에 넣는다.
- 실패하면 간격을 두 배씩 늘려 최대 24시간. 10회 연속 실패하면 `error`로 표시한다.

### 전송
- cron 끝에서 대기 중인 글을 5개씩 한 메시지(embed)로 보낸다. 한 번에 최대 2개 메시지.
- 제목 200자, 요약 300자로 자른다. `allowed_mentions`는 비운다.
- `429`면 `retry_after` 뒤로 `next_attempt_at`을 미룬다. 최대 5회 시도 후 `failed`.
- 전송은 "최소 1회"라서, 드물게 중복될 수 있다.

### URL 저장
- 저장할 때 페이지 제목을 가져온다. 실패하면 URL을 제목으로 쓴다.
- 저장한 URL도 Discord로 보낸다.

## 5. API

| 메서드와 경로 | 설명 |
|---|---|
| `GET /api/feeds`, `POST /api/feeds`, `DELETE /api/feeds/{id}` | 피드 관리 |
| `GET /api/items?filter=unread\|all\|saved&cursor=` | 통합 목록 |
| `PATCH /api/items/{id}` | 읽음 상태 |
| `POST /api/items`, `DELETE /api/items/{id}` | URL 저장, 삭제(저장 URL만) |

## 6. 제약 조건

### 플랫폼 (무료 플랜, 구현 전 공식 문서로 확인)

| 항목 | 한도 |
|---|---|
| CPU | 호출당 10ms |
| 외부 요청 | 호출당 50개 |
| D1 쿼리 | 호출당 50개 |
| D1 하루 | 읽기 500만 행, 쓰기 10만 행 |
| Discord | 메시지당 embed 10개, 총 6000자, `429`의 `retry_after` |

- CPU 10ms가 가장 큰 위험이다. 첫 배포에서 측정하고, 넘으면 cron당 피드 수를 줄인다. 그래도 넘으면 유료 전환을 Owner가 결정한다.
- 쿼리 수를 줄이도록 쓰기는 묶어서 한다.

### 우리 기본값

| 항목 | 값 |
|---|---|
| 피드 수 | 최대 90개 |
| 수집 주기 | 30분 |
| 요청 타임아웃 | 10초 |
| 응답 크기 | 최대 1MB (첫 배포 측정 후 조정) |
| 리다이렉트 | 최대 3회 |

### 보관
- 읽은 피드 글은 90일, 안 읽은 피드 글은 180일 뒤 본문(제목, 요약, URL)을 비운다. `dedupe_key`는 남겨 다시 전송되지 않게 한다.
- 저장 URL은 지우기 전까지 보관한다.

## 7. 보안

- Access를 `workers.dev` 주소와 preview 주소 모두에 적용한다. API는 Access JWT를 검증하고, 없으면 거부한다.
- 상태를 바꾸는 요청은 `Origin`을 확인한다.
- 가져오는 URL은 `http`/`https`, 80/443 포트만 허용하고, IP 주소 직접 입력과 `localhost`는 거부한다. 리다이렉트마다 다시 검사한다.
- Workers의 `fetch`로는 접속 IP를 고정할 수 없다. VM으로 옮기면 DNS 해석 결과의 사설 IP 차단을 추가해야 한다.
- XML 외부 엔티티와 엔티티 확장을 끈다.
- 피드 HTML은 저장할 때 텍스트로 바꾸고, 화면은 HTML로 렌더링하지 않는다. 링크는 `http`/`https`만 연다.
- webhook URL은 Worker secret에만 둔다. repo, 로그, 화면에 남기지 않는다.

## 8. 품질과 배포

- CI: `ruff`, `pytest`, `svelte-check`, 프런트엔드 빌드. 첫 구현 issue에서 만들고 `main` 필수 조건으로 건다(설정은 Owner).
- `core/`는 Cloudflare 없이 테스트한다.
- 화면 작업에는 modern-web-guidance 스킬을 쓴다.
- Cloudflare 계정, secret, Access 설정, 운영 배포는 Owner가 결정하고 실행한다.

## 9. Owner 확인 필요

아래는 제안이며, Owner가 작업 세션 대화에서 답하기 전까지 확정이 아니다.

1. 로그인은 Cloudflare Access를 쓴다.
2. 저장한 URL도 Discord로 보낸다.
3. 보관 기간은 90일/180일이다.
4. 피드 수 상한은 90개, 수집 주기는 30분이다.
