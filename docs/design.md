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
| 로그인 | 직접 구현 (이메일 OTP) |
| 인증 메일 | Resend 무료 플랜 |

운영 주소는 하나만 연다. `preview_urls = false`를 명시해, 옛 버전이 운영 DB에 연결된 채 열려 있지 않게 한다.

Worker 하나가 정적 파일, `/api/*`, cron을 모두 담당하는 것을 목표로 한다. Python Worker에서 이 조합이 되는지는 첫 구현에서 확인하고, 안 되면 이 문서를 고친다.

```text
브라우저 ─ Worker(정적 화면, /api) ─ D1
                 └─ Resend (로그인 코드)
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
| `feeds` | `id`, `url`(unique), `title`, `status`(`pending`/`ok`/`error`/`stopped`), `etag`, `last_modified`, `initialized_at`, `next_fetch_at`, `fail_count`, `last_error` |
| `items` | `id`, `feed_id`(저장 URL은 null), `dedupe_key`, `url`, `title`, `summary`, `published_at`, `created_at`, `read_at` |
| `deliveries` | `item_id`(unique), `status`(`pending`/`sent`/`failed`), `attempts`, `next_attempt_at`, `sent_at` |
| `settings` | `key`, `value` (webhook 전송 중지 시각 등) |
| `login_codes` | `id`, `challenge_hash`, `code_hash`, `expires_at`, `attempts`, `used_at`, `created_at`, `ip_hash` |
| `sessions` | `token_hash`(unique), `expires_at`, `created_at` |

- `dedupe_key`: 피드 글은 `guid`, 없으면 `link`, 둘 다 없으면 제목+발행일을 해시한 값. `(feed_id, dedupe_key)`는 unique다.
- 저장 URL은 `dedupe_key`에 정규화한 URL의 해시를 넣고, `feed_id IS NULL`인 행에 대한 부분 unique 인덱스를 둔다. (SQLite unique는 NULL을 서로 다른 값으로 본다)
- 피드를 삭제하면 그 피드의 글과 전송 대기도 삭제한다.
- 저장 URL을 삭제하면 그 전송 대기도 삭제한다.
- 제목, 요약, URL이 모두 빈 행은 중복 판정용이며 목록에서 제외한다.

## 4. 동작

### 로그인
1. 메일 주소를 입력한다. `request`는 허용 여부와 관계없이 난수 `challenge_id`를 `__Host-` 접두사의 `HttpOnly`, `Secure`, `SameSite=Lax` 쿠키로 준다. 허용된 주소일 때만 6자리 코드를 만들어 Resend로 보낸다. 어떤 주소든, 제한을 넘겨도 응답 코드와 안내는 같다.
   - 주소에 따라 달라지는 DB 작업과 발송은 진입점에서 전달받은 `ctx.waitUntil()`로 응답 뒤에 처리한다. FastAPI `BackgroundTasks`는 응답을 늦출 수 있어 쓰지 않는다.
   - `verify`는 코드와 challenge 쿠키를 받는다. challenge가 일치하는 코드만 시도 횟수를 올리고, 실패 응답은 모두 같다.
2. 코드는 10분 뒤 만료하고 한 번만 쓸 수 있다. 새 코드를 만들면 이전 코드는 폐기한다. 5번 틀리면 폐기한다.
3. 성공하면 30일짜리 세션을 만든다. 로그아웃하면 세션을 지운다.

발송 제한: 60초에 1번, 최근 24시간에 10번, IP당(IPv6는 `/64`) 1시간에 3번. 제한 검사와 코드 생성은 원자적으로 한다. 누군가 메일 주소를 알면 하루 한도를 소진시켜 로그인을 막을 수 있다. 문제가 되면 CAPTCHA(Turnstile)를 추가한다.

### 복구
- 로그인이 막히거나 메일 계정을 잃으면, Owner가 D1에 세션 토큰의 해시를 직접 넣어 들어간다.
- 쿠키 유출이 의심되면 `sessions`를 모두 지워 전체 로그아웃한다.
- 허용 메일 주소를 바꾸면 `sessions`와 `login_codes`를 모두 지운다.

### 피드 등록
1. `pending`으로 저장하고 화면에 "처리 중입니다. 잠시 후 확인해주세요"를 보여준다.
2. 다음 cron이 `next_fetch_at`이 지난 피드 중 `pending`을 먼저 수집한다.
3. 최근 글을 최대 50개 저장한다. 50개를 넘는 글은 내용 없이 `dedupe_key`만 저장해 다음 수집에서 새 글로 판정되지 않게 한다.
4. 최근 5개만 전송 대기에 넣고 한 메시지로 보낸다. 나머지는 Discord로 보내지 않는다.
5. 성공하면 첫 등록 글을 저장한 시각 이후로 `initialized_at`을 기록한다. `initialized_at`이 없는 피드는 상태와 관계없이 이 첫 등록 규칙을 적용한다.
6. 실패하면 `error`와 이유를 화면에 보여준다. 강제 종료돼 이유를 남기지 못한 `pending` 피드는, 다음 cron에서 `fail_count`가 3 이상이면 `error`로 바꾼다.

"최근"은 `published_at` 순이며, 없으면 피드에 나온 순서를 따른다.

### 주기 수집
- cron은 **전송을 먼저** 하고 수집한다. 수집이 CPU 한도로 중단돼도 전송은 실행된다.
- 가져오기 **전에** `next_fetch_at`을 미루고 `fail_count`를 올려 저장한다. 성공하면 `fail_count`를 0으로 되돌린다. 해석 중에 강제 종료되는 피드가 매분 반복되지 않고, cron이 겹칠 때의 중복 수집도 줄어든다.
- cron 한 번에 `next_fetch_at`이 지난 피드를 최대 3개 처리한다. 30분 주기에서 약 90개가 한도다.
- `ETag`/`Last-Modified`로 조건부 요청을 한다. `304`면 해석하지 않는다.
- 한 번에 앞에서부터 200개까지만 해석한다. `initialized_at`이 있는 피드에서 새 글이 한 번에 50개를 넘거나 최근 24시간에 200개를 넘으면, 저장하지 않고 피드를 `stopped`로 바꾼다. 24시간 집계에서 첫 등록 때 저장한 행은 뺀다(`created_at`이 `initialized_at` 이후인 행만 센다).
- `stopped` 피드는 cron에서 제외한다(`error`는 계속 재시도한다). 사용자가 다시 켜면 `initialized_at`을 비워 첫 등록 규칙으로 수집한다.
- 알려진 제한: 오래된 글이 먼저 나오는 200개 초과 피드는 새 글을 놓칠 수 있다.
- 제목과 URL 길이를 제한하고(URL 2,000자), `dedupe_key`는 고정 길이 해시로 저장한다.
- 새 글만 저장하고 전송 대기에 넣는다. `items`와 `deliveries`는 한 `batch()`로 저장한다.
- 실패하면 간격을 두 배씩 늘려 최대 24시간. 10회 연속 실패하면 `error`로 표시하고, 24시간 간격으로 계속 시도한다.

### 전송
- 대기 중인 글을 **피드별로** 묶어 최대 5개를 한 메시지(embed)로 보낸다. 저장 URL은 따로 묶는다. cron 한 번에 최대 2개 메시지.
- 새 글은 수집한 다음 cron(약 1분 뒤)에 전송된다.
- 제목 200자, 요약 300자로 자른다.
- `429`면 `retry_after` 동안 webhook 전체의 전송을 멈춘다. 시도 횟수에 넣지 않는다.
- 그 밖의 오류는 1, 2, 4, 8분 간격으로 최대 5회 시도한 뒤 `failed`.
- 전송은 "최소 1회"라서, 드물게 중복될 수 있다.

### URL 저장
- 저장할 때 페이지 제목을 가져온다. 실패하면 URL을 제목으로 쓴다.
- 저장한 URL도 Discord로 보낸다.

## 5. API

| 메서드와 경로 | 설명 |
|---|---|
| `POST /api/auth/request`, `POST /api/auth/verify`, `POST /api/auth/logout` | 로그인 코드 요청, 확인, 로그아웃 |
| `GET /api/feeds`, `POST /api/feeds`, `DELETE /api/feeds/{id}` | 피드 관리 |
| `POST /api/feeds/{id}/resume` | 멈춘(`stopped`) 피드 다시 켜기 |
| `GET /api/items?filter=unread\|all\|saved&cursor=` | 통합 목록 |
| `PATCH /api/items/{id}` | 읽음 상태 |
| `POST /api/items`, `DELETE /api/items/{id}` | URL 저장, 삭제(저장 URL만) |

목록은 `published_at`(없으면 `created_at`) 내림차순이다.

## 6. 제약 조건

### 플랫폼 (무료 플랜, 구현 전 공식 문서로 확인)

| 항목 | 한도 |
|---|---|
| CPU | 호출당 10ms |
| 외부 요청 | 호출당 50개 |
| D1 쿼리 | 호출당 50개로 가정 (자료에 따라 1,000개라고 해서 첫 구현에서 확인) |
| D1 하루 | 읽기 500만 행, 쓰기 10만 행 |
| Resend 무료 | 하루 100통, 월 3,000통. 도메인 인증이 없으면 Resend 계정 본인 주소로만 보낼 수 있다고 알려져 있다(시험 발송으로 확인) |
| Discord | 메시지당 embed 10개, 총 6000자, `429`의 `retry_after` |

- 누구나 `/api` 요청을 반복해 무료 요청 한도(하루 10만 번)를 소진시킬 수 있다. 받아들인 위험이다. 정적 파일은 Worker를 거치지 않게 한다.
- CPU 10ms가 가장 큰 위험이다. 첫 배포에서 측정하고, 넘으면 cron당 피드 수를 줄인다. 그래도 넘으면 유료 전환을 Owner가 결정한다.
- 쓰기는 `batch()`로 묶는다. D1은 쿼리당 바인딩 변수가 100개라 큰 다중 행 `INSERT`를 쓰지 않는다.
- cron당 피드 수를 줄이면 피드 상한도 함께 줄어든다. (2개면 60개)

### 우리 기본값

| 항목 | 값 |
|---|---|
| 피드 수 | 최대 90개 |
| 수집 주기 | 30분 |
| 요청 타임아웃 | 10초 |
| 응답 크기 | 최대 1MB (첫 배포 측정 후 조정) |
| 리다이렉트 | 최대 3회 |

### 보관
- 저장한 날(`created_at`)을 기준으로 읽은 피드 글은 90일, 안 읽은 피드 글은 180일 뒤 본문(제목, 요약, URL)을 비운다. `dedupe_key`는 남겨 다시 전송되지 않게 한다.
- 저장 URL은 지우기 전까지 보관한다.
- 만든 지 24시간이 지난 로그인 코드(발송 제한 계산에 필요)와 만료된 세션도 함께 지운다.
- 보관 정리는 하루 한 번 별도 cron으로 나눠서 실행한다.

## 7. 보안

- `/api/auth/*`를 뺀 모든 API는 세션이 없으면 거부한다. 정적 화면에는 데이터를 넣지 않는다.
- 세션 쿠키는 `__Host-` 접두사에 `HttpOnly`, `Secure`, `SameSite=Lax`다. 토큰은 32바이트 난수이고 DB에는 해시만 저장한다.
- 코드는 안전한 난수로 만들고, 서버 secret을 쓴 HMAC만 저장한다. 시도 횟수는 확인 전에 DB에서 원자적으로 올리고, `used_at`은 조건부 `UPDATE`로 기록한다. IP는 `CF-Connecting-IP`를 HMAC해서 저장한다.
- 허용 메일 주소, Resend API 키, HMAC secret은 Worker secret에만 둔다.
- 상태를 바꾸는 요청은 `Origin`을 확인한다.
- 로컬 개발에서 인증을 우회하지 않는다. 로그인 코드를 로컬 콘솔에 출력해 쓴다.
- 가져오는 URL은 `http`/`https`, 80/443 포트만 허용한다. `fetch`와 같은 WHATWG URL 해석기로 정규화한 호스트를 검사해 IP 주소(`2130706433`, `0x7f.1`, `[::ffff:…]` 같은 표기 포함), `localhost`(`localhost.` 포함), 사용자 정보가 든 URL, 자기 도메인을 거부한다. `redirect: "manual"`로 직접 따라가며 매번 다시 검사한다.
- 응답 크기 1MB는 **압축 해제 후** 크기를 스트리밍으로 세어 넘으면 중단한다. 10초 타임아웃은 본문 수신까지 포함한다. 페이지 제목 조회에도 적용한다.
- Workers의 `fetch`로는 접속 IP를 고정할 수 없다. VM으로 옮기면 DNS 해석 결과의 사설 IP 차단을 추가해야 한다.
- XML 외부 엔티티와 엔티티 확장을 끈다.
- 보안 헤더를 붙인다. 정적 응답은 `_headers` 파일, API 응답은 코드에서 `Content-Security-Policy`(`script-src 'self'`와 필요한 해시, `frame-ancestors 'none'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`를 설정한다. API에는 `Cache-Control: no-store`를 더한다.
- 운영에서는 FastAPI의 `docs_url`, `redoc_url`, `openapi_url`을 끈다.
- DB에는 바인딩 변수로만 값을 넣고, `filter`와 `cursor`는 검증한다.
- Discord로 보내는 제목과 요약은 Markdown을 이스케이프해 위장 링크를 막고, `allowed_mentions`는 `{"parse": []}`로 한다.
- `last_error`와 로그에는 분류 코드만 남긴다. 예외 원문에는 토큰이 든 URL이 섞일 수 있다.
- 피드 HTML은 저장할 때 텍스트로 바꾸고, 화면은 HTML로 렌더링하지 않는다. 링크는 `http`/`https`만 연다.
- webhook URL은 Worker secret에만 둔다. repo, 로그, 화면에 남기지 않는다.

## 8. 품질과 배포

- CI: `ruff`, `pytest`, `svelte-check`, 프런트엔드 빌드. 첫 구현 issue에서 만들고 `main` 필수 조건으로 건다(설정은 Owner).
- 첫 구현은 `/api` 하나, 정적 화면, 실제 피드 1개를 수집하는 cron만 배포해 구성 가능 여부와 CPU를 확인한다.
- 첫 로그인 구현에서 `ctx.waitUntil()` 전달과 Resend 시험 발송을 확인한다.
- `core/`는 Cloudflare 없이 테스트한다.
- 화면 작업에는 modern-web-guidance 스킬을 쓴다.
- Cloudflare·Resend 계정, secret, 운영 배포는 Owner가 결정하고 실행한다. **운영 자격 증명은 GitHub에 두지 않는다.**
- CI workflow는 `pull_request` 트리거와 `contents: read` 권한만 쓴다. `pull_request_target`은 금지하고, Action은 commit SHA로 고정한다.
- `uv.lock`과 npm lockfile을 커밋하고 CI는 잠긴 버전만 설치한다. Dependabot 보안 업데이트를 켠다(설정은 Owner).
- 첫 구현에서 `.gitignore`에 `.dev.vars*`, `.env*`, `.wrangler/`를 넣는다.

## 9. Owner 결정 기록

issue #7의 코멘트에 있다.

1. 로그인은 이메일 OTP로 직접 구현하고, 메일은 Resend 무료 플랜으로 보낸다.
2. 저장한 URL도 Discord로 보낸다.
3. 보관 기간은 90일/180일이다.
4. 피드 수 상한은 90개, 수집 주기는 30분이다.
5. 피드를 삭제하면 그 피드의 글도 삭제한다.
