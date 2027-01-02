# 1차 버전 설계

기획과 결정 기록: issue #7

## 1. 범위

**1차에 포함**
- 이메일 OTP 가입·로그인, 사용자 계정, 계정 삭제
- 사용자별 피드 구독, 저장 URL, 읽음 상태, Discord webhook
- 피드 추가·삭제, 주기 수집
- 페이지 URL 저장
- 피드 글 목록(책갈피 포함)과 직접 넣은 링크 목록(issue #90), 읽음 처리
- Discord webhook 전송

**2차 이후:** `/save` 명령, Discord 버튼, 전송 규칙(채널 분기, 하루 요약), 태그. 본문 추출은 Reader(issue #61)로 만드는 중이다(4절).

**하지 않음:** 팀·공유 기능, 관리자 화면, 비밀번호·소셜 로그인, AI 요약, 모바일 앱, 전문 검색

"서비스에서 읽기"는 1차에서 제목, 요약(텍스트), 원문 링크까지다.

## 2. 구성

| 역할 | 선택 |
|---|---|
| 화면 | SvelteKit 정적 빌드(서버 렌더링 없음. 소개 페이지 `/`만 빌드 때 HTML로 만들고 나머지는 SPA), shadcn-svelte, Iconoir(`@iconify-json/iconoir`) |
| API, 수집, 전송 | FastAPI (uvicorn), Google Compute Engine `e2-micro` VM 1대 (미국 `us-west1`) |
| HTTPS, 정적 파일 | Caddy (인증서 자동 발급) |
| DB | VM 디스크의 SQLite (WAL) |
| 주기 실행 | systemd timer (1분) |
| 로그인 | 직접 구현 (이메일 OTP) |
| 인증 메일 | Resend 무료 플랜, Owner 보유 도메인으로 발신 |
| 가입 남용 방지 | Cloudflare Turnstile |

운영 주소는 Owner 도메인 하나만 연다. 방화벽은 80, 443만 열고, SSH는 Google의 IAP 대역에서만 허용한다(기본 네트워크의 `default-allow-ssh` 규칙은 지운다). uvicorn은 `127.0.0.1`에서만 듣는다.

```text
브라우저 ─ Caddy(HTTPS, 정적 화면) ─ uvicorn(FastAPI, /api) ─ SQLite
                                        └─ Resend (로그인 코드)
systemd timer(1분) ─ 작업 프로세스(링크 읽기 → 전송 → 수집) ─ RSS 사이트, Discord webhook
```

이 문서에서 "cron"은 systemd timer가 돌리는 주기 작업을 뜻한다.

비용: VM과 디스크 30GB(표준)는 Compute Engine 무료 혜택 범위로 두고, 외부 IPv4(월 약 $4로 추정)는 Owner의 Google Cloud 월 크레딧($10)으로 낸다. 크레딧이 Compute Engine에 적용되는지와 만료 조건은 Owner가 확인한다. 예산 알림을 건다.

**전환 중 상태:** VM 배포 파일은 `deploy/`에 있고 절차는 [operations.md](operations.md)다. Cloudflare에는 이전 Workers 코드가 배포되어 있다(issue #13, #14). 새 서버가 동작하는 것을 확인한 뒤 Cloudflare의 repo 연결을 끊는다.

### 코드 구조

```text
backend/
  src/
    core/     # 피드 해석, 중복 판정, 메시지 구성 (실행 환경 의존 없음)
    adapters/ # SQLite, HTTP, 설정
    api/      # FastAPI 라우터
  migrations/ # 번호순 SQL
  tests/
frontend/     # SvelteKit
deploy/       # 설치 스크립트, systemd 단위 파일, Caddyfile
docs/
```

`core/`는 그대로 두고 `adapters/`와 실행 진입점을 바꾼다.

## 3. 데이터

피드와 글은 사용자 사이에 **공유**하고(한 번만 수집), 구독·읽음·전송·저장 URL은 **사용자별**로 둔다.

| 테이블 | 주요 컬럼 |
|---|---|
| `users` | `id`, `email`(unique, 소문자 정규화), `webhook_enc`, `webhook_status`(`none`/`ok`/`invalid`), `webhook_blocked_until`, `locale`(`ko`/`en`), `time_zone`(IANA, 정하기 전에는 NULL), `remind_minute`(알림 시각, 자정부터 분, 기본 510=08:30), `created_at` |
| `invites` | `email`(unique, 소문자 정규화, `CHECK(email = lower(trim(email)))`), `created_at` |
| `rate_events` | `user_id`, `kind`(구독 추가, URL 저장, 시험 전송, Reader 가져오기), `created_at` |
| `save_keys` | `user_id`(unique, 사용자당 하나), `key_hash`(unique), `created_at`, `last_used_at`. 아이폰 단축어의 저장 전용 열쇠 |
| `app_state` | `key`, `value` (마지막 수집 cron 성공, 백업 업로드, 보관 정리 시각) |
| `deleted_accounts` | `user_id`, `deleted_at` (백업 복구 후 재삭제용, 60일이 지나면 지운다) |
| `login_codes` | `id`, `email_hash`, `challenge_hash`, `code_hash`, `expires_at`, `attempts`, `used_at`, `created_at`, `ip_hash` |
| `sessions` | `token_hash`(unique), `user_id`, `expires_at`, `created_at` |
| `feeds` | `id`, `url`(unique), `title`, `status`(`pending`/`ok`/`error`/`stopped`), `etag`, `last_modified`, `initialized_at`, `next_fetch_at`, `fail_count`, `last_error`, `last_success_at`, `resumed_at` |
| `subscriptions` | `user_id`, `feed_id`, `first_sent_at`, `created_at`. `(user_id, feed_id)` unique, `notify`(기본 1) |
| `items` | `id`, `feed_id`(저장 URL은 null), `owner_id`(저장 URL만), `dedupe_key`, `url`, `title`, `summary`, `published_at`, `created_at`, `source_item_id`, `is_link`(직접 넣은 주소), `pending_notify`(NULL이 아니면 아직 읽지 않은 링크, 값은 전송 여부), `pending_tries`, `memo`(링크의 짧은 메모, 200자) |
| `item_states` | `user_id`, `item_id`, `read_at`. `(user_id, item_id)` unique |
| `deliveries` | `user_id`, `item_id`, `status`(`pending`/`sent`/`failed`), `attempts`, `next_attempt_at`, `sent_at`. `(user_id, item_id)` unique |
| `reminders` | `item_id`(PK, 링크), `on_date`(`YYYY-MM-DD`), `status`(`waiting`/`sent`/`missed`/`read`), `attempts`, `next_attempt_at`. 저장 때의 전송(`deliveries`)과 따로라 같은 링크가 두 번 갈 수 있다. `deliveries`의 키에 종류를 넣지 않은 것은 이전 코드의 `ON CONFLICT (user_id, item_id)`가 깨지기 때문이다 |

- 시각은 모두 unix 초(UTC) 정수다. 실제 제약과 인덱스는 `backend/migrations/`가 기준이다. 계정, 피드, 글의 ID는 다시 쓰지 않는다(`AUTOINCREMENT`).
- `dedupe_key`: 피드 글은 `guid`, 없으면 `link`, 둘 다 없으면 제목+발행일을 해시한 값. `(feed_id, dedupe_key)`는 unique다.
- 블로그 주소를 옮기면 `guid`가 함께 바뀌어 지난 글이 모두 새 글이 된다(issue #86). 그래서 새 글이라도 발행일이 7일보다 오래되면 목록에만 넣고 보내지 않는다. 받은 글 중 이미 아는 것이 하나도 없으면 구독 직후처럼 최근 5개까지만 보낸다.
- 저장 URL은 `dedupe_key`에 입력해 정규화한 URL의 해시를 넣고(작업에서 `url`이 글 주소로 바뀌어도 키는 그대로다), `(owner_id, dedupe_key) WHERE feed_id IS NULL` 부분 unique 인덱스를 둔다. 저장 URL은 `utm_*`, `igsh`, `igshid`, `fbclid`, `gclid`를 빼고 저장하며 네이버 블로그 글은 `https://blog.naver.com/{id}/{logNo}`로 통일한다. 글의 '저장됨' 판정도 같은 형태로 비교한다.
- 구독을 끊으면 그 사용자의 읽음 상태와 `deliveries` 행(상태와 관계없이)을 지운다. 구독자가 없어진 피드는 글과 함께 지운다.
- 저장 URL을 삭제하면 그 읽음 상태, `deliveries` 행, `reminders` 행도 지운다(메모는 항목과 함께 지워진다).
- 계정을 삭제하면 그 사용자의 세션, 구독, 저장 URL(메모 포함), 읽음 상태, `deliveries`·`reminders` 행, webhook, 저장 전용 열쇠, `rate_events`, 그 주소의 `invites` 행을 지운다. 다시 가입하려면 새 초대가 필요하다. 해시만 담긴 로그인 코드는 발송 제한 계산을 위해 24시간 뒤 정리에 맡긴다. 삭제한 데이터는 백업 보관 기간(30일) 동안 백업에 남는다. 계정을 삭제하면 `deleted_accounts`에 `user_id`와 시각만 남긴다. 백업으로 복구할 때는 **복구 전에** 이 표와 ID 카운터(`sqlite_sequence`)를 내보내고, 복구 뒤 둘을 되돌려 넣고 해당 계정을 다시 삭제한다([operations.md](operations.md) "복구").
- 횟수 제한은 `rate_events`로 센다. 구독 해지나 URL 삭제를 해도 24시간 동안 남기고, 일일 정리와 계정 삭제 때 지운다.
- 제목, 요약, URL이 모두 빈 행은 중복 판정용이며 목록에서 제외한다.

## 4. 동작

**장애 감지와 백업:** 수집 cron이 끝까지 돌면 `app_state`에 시각을 기록한다(개별 피드의 실패는 성공으로 본다). 외부 무료 감시 서비스가 `/health`를 확인하고 이상하면 Owner에게 메일을 보낸다. 가입과 등록은 Owner가 한다. 백업은 하루 한 번 SQLite의 온라인 백업으로 사본을 만들어 비공개 Cloud Storage 버킷에 올린다. 올리는 데 성공하면 `app_state`에 시각을 기록하고, 감시는 `/api/health/backup`도 확인한다. VM의 서비스 계정에는 그 버킷에 객체를 만드는 권한만 주므로, 30일 뒤 삭제는 버킷의 수명 주기 규칙으로 한다. 버킷의 soft delete는 꺼서 30일 넘게 남지 않게 한다. 디스크를 잃으면 마지막 백업 이후 최대 하루치 변경을 잃고, 그 사이에 삭제한 계정이 복구로 되살아날 수 있어 Owner가 다시 삭제한다. webhook 암호화 키를 포함한 secret은 Owner가 VM 밖에도 따로 보관한다(키를 잃으면 저장한 webhook을 풀 수 없다). 다른 사람을 초대하기 전에 복구를 한 번 시험한다.

**언어:** 화면 언어는 ① 이 브라우저에서 고른 값(`localStorage`) ② 로그인한 계정의 `users.locale` ③ 브라우저 언어 순으로 정한다. 로그인 때 고른 값이 있으면 `users.locale`을 그 값으로 갱신한다. 코드 요청에는 `locale`을 함께 보내 인증 메일의 언어를 정한다. 코드 확인에는 고른 값(`locale`, 있을 때만)과 로그인 화면의 언어(`shown_locale`)를 보내고, 계정을 만들 때 고른 값이 없으면 화면의 언어를 `users.locale`에 저장한다. 설정에서 바꾸면 `PUT /api/me/locale`로 갱신하며, Discord 시험 메시지 등 서버가 만드는 문구에 쓴다. 허용 값은 `ko`, `en`뿐이고 그 밖에는 `en`이다. API 오류는 코드로 돌려주고 문구는 화면이 번역한다.

### 가입과 로그인
가입과 로그인은 같은 화면이다. 코드를 확인했을 때 계정이 없으면 만든다.

**가입 방식:** 설정값 `SIGNUP_MODE`가 `invite`(1차)면 `invites`에 있거나 이미 가입한 주소에만 코드를 보낸다. 초대되지 않은 주소도 응답과 안내는 같다. Owner는 설정의 초대 목록(`/api/invites`: `GET`, `POST`, `DELETE`, 주소는 본문)으로 넣고 뺀다. Owner는 설정값 `OWNER_EMAIL`과 로그인한 주소가 같은 계정이며, 값이 없으면 아무도 아니다. 다른 계정에는 404로 답한다. 초대를 지워도 이미 만든 계정은 남으며, 막으려면 계정을 삭제한다. `open`으로 바꾸면 누구나 가입한다. 값이 없거나 모르는 값이면 `invite`로 동작한다. `invite` 모드에서는 `verify`가 계정을 만들 때도 초대를 다시 확인하며(조건부 `INSERT`에 포함), 초대가 없으면 다른 실패와 같이 응답한다.

**공개 전 점검:** `open`으로 바꾸기 전에 (계정 삭제 후 재가입으로 `rate_events`가 초기화되는 문제를 포함해) 발송 한도, 가입 상한, 피드 상한, 개인정보 안내, 관리 수단(차단·삭제)을 다시 정하고 advisor 보안 리뷰를 받는다.

1. 메일 주소를 입력하고 Turnstile을 통과한다. 서버가 응답 전에 siteverify로 토큰을 검증하고, 실패하면 코드를 만들지 않는다. `request`는 난수 32바이트 `challenge_id`를 `__Host-` 접두사의 `HttpOnly`, `Secure`, `SameSite=Lax` 쿠키로 주고(유효한 것이 있으면 재사용), 6자리 코드를 만들어 보낸다. 가입 여부나 제한 초과와 관계없이 응답 코드와 안내는 같다.
   - DB 작업과 발송은 FastAPI `BackgroundTasks`로 응답 뒤에 처리한다. 발송 실패는 주소와 코드를 뺀 로그로 남긴다.
   - `verify`는 `email`, `code`, challenge 쿠키를 받는다. challenge가 일치하는 코드만 시도 횟수를 올린다. 정규화한 메일의 HMAC이 그 행의 `email_hash`와 같을 때만 그 메일로 로그인하거나 계정을 만든다. 불일치를 포함한 실패 응답은 모두 같다. "A의 코드 + B의 메일"이 거부되는 테스트를 둔다.
2. 코드는 10분 뒤 만료하고 한 번만 쓴다. 새 코드를 만들면 같은 challenge의 이전 코드만 폐기한다. 같은 challenge에서 다른 메일로 요청하면 발송하지 않아도 이전 코드를 폐기하고, 발송하지 않은 요청의 행도 시도 횟수를 올린다(남은 동작과 응답 시간으로 초대·가입 여부가 드러나지 않게). 5번 틀리면 폐기한다.
3. 성공하면 30일짜리 세션을 만든다. 로그아웃하면 세션을 지운다(저장 전용 열쇠는 남아 단축어가 계속 동작한다). "모든 기기에서 로그아웃"은 세션과 함께 열쇠도 폐기한다(빼앗긴 세션이 열쇠를 만들었을 수 있다).
4. 가입 상한은 조건부 `INSERT` 하나로 지켜 동시 가입에도 넘지 않는다. 상한(10명)에 도달하면 새 계정을 만들지 않고 가입 마감을 안내한다. 이 안내는 코드를 확인한 사람에게만 보인다.

발송 제한: 메일 주소당 60초에 1번, 24시간에 5번. IP(IPv6는 `/64`)당 1시간에 3번. 전체 24시간에 50번(메일을 보내지 않는 요청은 IP 한도에만 센다)이며, 그중 20번은 기존 사용자 몫으로 남긴다(응답은 똑같다). 제한 검사와 코드 생성은 원자적으로 한다. 전체 한도를 소진시켜 로그인을 막는 공격은 Turnstile로 줄인다. 주소를 아는 사람이 그 주소의 하루 한도를 소진해 새 로그인을 최대 24시간 막을 수 있는 것은 남는 위험이며, `open`으로 바꾸기 전에 다시 정한다.

### 복구
- 메일 계정을 잃은 사용자는 1차에서 복구 기능이 없다. Owner는 DB에 세션 해시를 직접 넣어 자기 계정에 들어갈 수 있다.
- 쿠키 유출이 의심되면 그 사용자의 `sessions`와 `save_keys` 행을 지운다. 사용자는 "모든 기기에서 로그아웃"을 쓸 수 있다.

### webhook 설정
- 사용자는 자기 Discord webhook URL을 등록한다. URL을 해석해 호스트가 `discord.com`이고 경로가 `/api/webhooks/{숫자}/{토큰}` 전체와 일치하며 쿼리가 없는 것만 받는다. 리다이렉트는 따라가지 않는다.
- 저장할 때 시험 메시지를 보내 확인한다(사용자당 시간당 5번). 성공한 경우에만 저장하고, 실패한 시도도 횟수에 센다.
- AES-GCM(매번 새 nonce, `user_id`를 AAD로)으로 암호화해 저장하고, 키는 서버의 secret 파일에 둔다(`WEBHOOK_KEY`, 없으면 저장을 거부한다). 화면에는 등록 여부와 끝 4자리만 보여준다.
- Discord가 `401`/`404`를 주면 `invalid`로 바꾸고 전송을 멈춘 뒤 화면에 알린다. 전송에 쓴 webhook이 그대로일 때만 바꾼다(그 사이에 새로 저장했으면 아무것도 바꾸지 않고 새 채널로 보낸다).
- webhook을 바꿔도 `pending` 전송은 남으며 새 채널로 간다.
- 저장한 값을 풀 수 없으면(키 없음·교체, 손상) Discord의 거부와 구분한다. DB의 상태와 대기는 그대로 두고 전송만 건너뛰며, `GET /api/me`는 `webhook_status`를 `unreadable`로 돌려주고 화면은 다시 저장하라고 알린다.
- `webhook_status`가 `ok`일 때만 전송 대기를 만든다. `invalid`가 되거나 webhook을 지우면 남은 대기를 지운다. 나중에 등록해도 지난 글은 보내지 않는다.

### 피드 구독
사용자당 구독 추가는 24시간에 30번까지다. 전체 90개가 차면 새 피드는 거부하고 그렇게 알린다. 이미 있는 피드는 구독할 수 있다.

**사이트 주소:** 이미 있는 피드 주소면 가져오지 않는다. 새 주소면 요청 안에서 한 번 가져온다. HTML이면 `<head>`의 `<link rel="alternate">` 가운데 첫 RSS/Atom(`application/rss+xml`, `application/atom+xml`) 주소를 골라 피드 주소로 삼는다. 상대 주소는 절대 주소로 바꾸고, 찾은 주소에도 입력과 같은 검사(SSRF 차단, 리다이렉트·크기 제한)를 다시 적용한다. 흔한 경로를 추측해 요청하지 않으며, 한 번만 따라간다. 이 요청은 구독 추가 한도에 센다. 없으면 `feed_not_found`를 돌려준다. 시간 초과, `4xx`/`5xx`, 크기 초과, HTML도 피드도 아닌 응답은 저장하지 않고 이유를 돌려준다. 한도는 요청 전에 기록한다. 중복 판정과 `feeds` 저장은 찾은 피드 주소로 한다. 상대 주소의 기준은 리다이렉트를 마친 페이지 주소이고(`<base>`는 보지 않는다), 저장하는 주소는 입력하거나 선언된 주소를 정규화한 것이다(호스트 소문자, 기본 포트와 `#` 제거). 스킴 없는 입력은 받지 않는다.

**인코딩:** XML 선언이 `EUC-KR`이나 `CP949` 계열이면 `cp949`로 풀어 UTF-8로 해석한다. DTD 거부는 그대로다. 메모리를 지키기 위해 네임스페이스 URI 256자, 요소 5만 개, 속성 2만 개, 깊이 100, 서로 다른 이름의 합 50만 자를 넘는 문서는 `invalid_xml`이다. 동시에 해석하는 문서는 2개까지다. 선언 없이 HTTP 헤더에만 있는 인코딩은 읽지 않는다.

새 URL이면 피드를 만들고 아래대로 수집한다. 이미 있는 피드면 구독만 추가하고, 저장돼 있는 최근 5개를 그 사용자에게 한 메시지로 보낸다.

1. `pending`으로 저장하고 화면에 "처리 중입니다. 잠시 후 확인해주세요"를 보여준다.
2. 다음 cron이 `next_fetch_at`이 지난 피드 중 `pending`을 먼저 수집한다.
3. 최근 글을 최대 50개 저장한다. 50개를 넘는 글은 내용 없이 `dedupe_key`만 저장해 다음 수집에서 새 글로 판정되지 않게 한다.
4. 구독자마다 최근 5개만 전송 대기에 넣고 한 메시지로 보낸 뒤 `first_sent_at`을 기록한다. 나머지는 Discord로 보내지 않는다.
5. 성공하면 첫 등록 글을 저장한 시각 이후로 `initialized_at`을 기록한다. `initialized_at`이 없는 피드는 상태와 관계없이 이 첫 등록 규칙을 적용한다.
6. 실패하면 `error`와 이유를 화면에 보여준다. 강제 종료돼 이유를 남기지 못한 `pending` 피드는, 다음 cron에서 `fail_count`가 3 이상이면 `error`로 바꾼다.

"최근"은 `published_at` 순이며, 없으면 피드에 나온 순서를 따른다.

### OPML 가져오기·내보내기

서버 변경 없이 구독 API를 쓰고, 파일은 브라우저에서 만들고 읽는다.

**내보내기:** 내 구독의 `xmlUrl`과 제목(없으면 주소)을 담는다. 이스케이프하고 XML 1.0에 쓸 수 없는 문자를 지운다. 알림 설정은 담지 않는다. 주소에 개인 토큰이 있을 수 있어 파일을 공유하지 말라고 알린다.

**읽기:** 1MB, `xmlUrl`이 있는 `outline` 500개까지다. 폴더는 깊이에 상관없이 읽는다. 인코딩은 BOM, XML 선언, UTF-8 순으로 정하고 깨진 바이트가 있으면 거부한다. DOCTYPE이 있으면 해석하기 전에 거부한다. `http`·`https`가 아니거나 서버가 반드시 거절하는 주소(사용자 정보, 80·443 밖의 포트, IP, 점 없는 호스트, 2000자 초과)는 제외한다. 중복과 "이미 구독"은 서버의 저장 형태에 맞춰 정규화한 주소로 비교하되 최종 판정은 서버가 한다. 파일의 글자는 텍스트로만 그린다.

**고르기:** 새 피드가 남은 자리(20 - 구독 수) 안이면 모두 선택해 둔다. 넘으면 아무것도 선택하지 않고, 기존 구독(기본 "유지")도 보여준다. 고를 수 있는 새 피드는 남은 자리 + 해지를 고른 수다. 고른 새 피드에 필요한 것보다 해지를 많이 고르면 시작할 수 없다(해지는 자리를 만들 때만 한다). 시작 전에 해지할 이름과 잃는 것을 확인받는다.

**실행:** 시작할 때 목록을 다시 읽는다. 요청은 한 번에 하나다. 빈자리가 있으면 추가하고, 없으면 고른 구독 1개를 해지한 뒤 1개를 추가한다. 추가가 실패하면 그 자리는 다음 항목이 쓴다. 해지가 실패하면 그 자리에는 추가하지 않고 다음에 고른 해지를 시도한다. `rate_limited`, `feed_limit_user`, `feed_limit_total`, 401이면 멈춘다. 응답을 받지 못하면 목록을 다시 읽어 결과를 판단하고, 목록도 못 읽으면 멈춘다. 중단 버튼과 화면 벗어나기(경고 후)는 진행 중인 "해지 + 추가" 한 쌍을 마친 뒤 멈춘다. 자동 복구는 없고, 해지한 항목에 "다시 구독"을 둔다. 고른 해지라도 자리가 필요 없으면 하지 않는다.

### 주기 수집
- 작업은 새 링크를 먼저 읽고(한 실행에 5개), 알림과 새 글을 **전송하고**, 수집한다. 수집이 중단돼도 전송은 실행된다. 앞 실행이 끝나지 않았으면 새로 시작하지 않는다.
- 가져오기 **전에** `next_fetch_at`을 미루고 `fail_count`를 올려 저장한다. 성공하면 `fail_count`를 0으로 되돌리고 `last_success_at`을 기록한다(`304`도 성공이다). 해석 중에 강제 종료되는 피드가 매분 반복되지 않고, cron이 겹칠 때의 중복 수집도 줄어든다.
- cron 한 번에 `next_fetch_at`이 지난 피드를 최대 3개 처리한다. 30분 주기에서 약 90개가 한도다.
- `ETag`/`Last-Modified`로 조건부 요청을 한다. `304`면 해석하지 않는다.
- 한 번에 앞에서부터 200개까지만 해석한다. `initialized_at`이 있는 피드에서 새 글이 한 번에 50개를 넘거나 최근 24시간에 200개를 넘으면, 저장하지 않고 피드를 `stopped`로 바꾼다. 24시간 집계에서 첫 등록 때 저장한 행은 뺀다(`created_at > initialized_at`인 행만 센다).
- `stopped` 피드는 cron에서 제외한다(`error`는 계속 재시도한다). 구독자가 다시 켜면(피드당 하루 1번) `status`를 `pending`, `next_fetch_at`을 현재, `fail_count`를 0으로 바꾸고 `etag`, `last_modified`, `initialized_at`을 비워 다시 수집한다. 이미 저장한 글은 다시 전송하지 않는다.
- 알려진 제한: 오래된 글이 먼저 나오는 200개 초과 피드는 새 글을 놓칠 수 있다.
- 제목과 URL 길이를 제한하고(URL 2,000자), `dedupe_key`는 고정 길이 해시로 저장한다.
- 새 글만 저장하고, `webhook_status`가 `ok`인 구독자의 전송 대기를 `INSERT … SELECT`로 만든다. `items`와 `deliveries`는 한 트랜잭션으로 저장한다.
- 실패하면 간격을 두 배씩 늘려 최대 24시간. 10회 연속 실패하면 `error`로 표시하고, 24시간 간격으로 계속 시도한다. 그 전까지 이미 수집한 피드는 상태를 두고 `last_error`만 남긴다.
- `429`·`503`의 `Retry-After`(초 또는 HTTP 날짜)가 위 간격보다 길면 따른다(최대 24시간). 실행 중에 기다리지 않고 `next_fetch_at`만 미룬다.
- 피드는 한 번에 하나씩 가져온다. 실행을 시작한 지 45초가 지나면 새 피드를 시작하지 않는다.
- 실행이 끝까지 돌면 `app_state`의 `collected_at`에 시각을 기록한다.

### 전송
- 대기 중인 글을 **사용자와 피드별로** 묶어 최대 5개를 한 메시지로 보낸다. 글마다 embed 하나이며 메시지 안에서는 먼저 저장한 글이 위다. 저장 URL은 따로 묶는다. cron 한 번에 최대 2개 메시지이며, 한 사용자가 독점하지 않도록 오래 기다린 사용자부터 사용자당 1개씩 보낸다.
- 새 글은 수집한 다음 cron부터 전송된다.
- 처리량은 30분에 최대 60개 메시지다. 한 사용자에게 밀린 메시지가 5개를 넘거나 전체 대기가 10개를 넘으면, 받은 지 5분이 넘어 보내는 글이 생길 수 있다(prd.md 3절). 실제 부하를 보고 늘린다.
- 제목 200자, 요약 300자로 자른 뒤 Markdown을 이스케이프한다. embed 제목은 256, footer(피드 이름)는 100(UTF-16 단위)을 넘지 않아 메시지당 6000자 안이다. 올바르지 않은 링크는 빼고 보낸다(Discord가 메시지 전체를 거부하지 않게).
- 전송 전에 짧은 트랜잭션으로 시도 횟수를 올리고 다음 시도 시각을 정한다. 전송 중에는 트랜잭션을 열지 않는다. 실행이 강제 종료돼도 곧바로 반복하지 않고 5번을 넘지 않는다.
- `429`면 `Retry-After` 헤더와 본문 `retry_after` 중 긴 시간(둘 다 없으면 60초, 최대 24시간) 동안 **그 사용자의** webhook 전송을 멈춘다(`webhook_blocked_until`). 시도 횟수에 넣지 않고, 그 글들은 대기 순서의 뒤로 보낸다. 전송은 `?wait=true`로 해 Discord가 저장한 결과를 받는다.
- 그 밖의 오류(리다이렉트 포함)는 1, 2, 4, 8분 간격으로 최대 5회 시도한 뒤 `failed`. 두 번 실패한 글은 하나씩 보낸다(Discord가 거부하는 글 하나가 다른 글까지 실패시키지 않게).
- `first_sent_at`은 그 구독의 첫 전송이 성공한 시각이다.
- 전송은 "최소 1회"라서, 드물게 중복될 수 있다(Discord가 받은 뒤 결과를 기록하기 전에 종료되거나 응답을 받지 못한 경우).

### URL 저장
- 저장할 때는 주소만 저장하고(제목은 주소) 바로 응답한다. 다음 작업 실행이 제목과 설명을 채운 뒤 Discord 전송을 대기열에 넣는다. 읽기는 한 번만 시도하고, 실패하거나 도중에 종료되면 주소로 보낸다(issue #94).
- `naver.com` 페이지는 리다이렉트 매 단계의 요청 전에 확인해 요청하지 않는다. 블로그 글은 `rss.blog.naver.com/{id}.xml`에서 `logNo`가 같은 글의 제목과 요약을 쓰고, 없거나 그 밖의 네이버 주소면 주소만 저장한다. 단축 주소가 블로그 글로 이어지면 글 주소로 저장한다(issue #92). 그 글 주소가 이미 링크로 저장돼 있으면 단축 주소를 그대로 둔다. 그 글의 책갈피만 있으면 새 링크가 책갈피를 대신한다(읽어 온 제목·설명이 없으면 책갈피의 것을 쓰고, 책갈피는 지우며, Discord로는 보내지 않는다).
- 저장한 URL도 저장한 사용자의 Discord로 보낸다. `notify: false`(Reader에서 넣은 링크)면 전송 대기를 만들지 않는다.
- 주소는 수집과 같은 검사를 거쳐 정규화한다. `#` 뒤는 남긴다(글을 가리킬 수 있다). 허용하지 않는 주소는 `blocked_url`로 거부하고 저장하지 않는다(이름 해석 결과가 2초 안에 왔고 공인 주소가 아닌 경우 포함). 리다이렉트 대상이 공인 주소가 아니면 작업에서 요청하지 않고 주소만으로 저장·전송한다.
- 제목은 `og:title`, 없으면 `<title>`이고, 설명은 `og:description`, 없으면 `description`이며 `summary`(1,000자)에 둔다. 작업에서 가져오고 `<head>` 끝이나 1MB까지만 읽는다(시간·리다이렉트 한도는 수집과 같다). 한 실행에 5개를 사용자가 번갈아 읽는다. 시간당 한도는 저장 요청 때 기록하며 거부된 시도도 센다. 저장한 주소는 로그에 남기지 않는다.
- Discord에 보내는 저장 URL의 embed footer는 `저장`/`Saved`다.

### 링크 메모와 날짜 알림 (issue #95)
- 메모는 링크마다 200자 한 줄이며 담은 뒤 편집에서 넣는다. 연속한 공백은 하나로 줄인다.
- 알림은 링크마다 날짜 하나다. 시각(`remind_minute`, 기본 08:30)과 시간대(`time_zone`)는 사용자마다 하나이며 설정에서 바꾼다. 시간대가 없는 사용자는 처음 날짜를 넣을 때 브라우저의 시간대를 저장한다. 날짜만 저장하므로 시각·시간대를 바꾸면 남은 알림이 새 값을 따른다.
- 날짜를 새로 넣거나 바꾸면 `waiting`으로 만들고 읽은 링크는 안 읽음으로 바꾼다. 날짜가 그대로면(메모만 고치면) 알림과 읽음 상태를 건드리지 않는다. 날짜를 지우면 알림 행을 지운다. 그 시간대에서 지난 날짜는 새로 넣을 수 없다(`past_date`).
- 미리 `deliveries`에 넣지 않는다. 작업이 매 실행에 `waiting` 알림을 보고 판단한다.
  - 포기하는 때는 그 시간대에서 그 날짜가 끝나고 30분 뒤(다음 날 00:30)다. 그때까지 남은 `waiting`은 `missed`("지남")이며 나중에 보내지 않는다. 30분은 늦은 시각(23:59)의 밀린 메시지, 건너뛴 실행, 재시도를 위한 것이다.
  - 알림 시각부터 포기하기 전까지의 첫 실행에서 링크가 읽혔으면 `read`: 보내지 않으며, 다시 안 읽음으로 바꿔도 보내지 않는다.
  - 그 시점에 webhook이 없거나 `invalid`면 `missed`. 다시 연결해도 보내지 않는다.
  - 그 밖에는 보낸다. 실패하면 전송과 같은 간격으로 다시 시도하고, 5번 실패하거나 포기하는 때가 되면 `missed`다. `429`는 시도에 넣지 않고 그 webhook의 전송을 함께 멈춘다. `401`·`404`는 webhook을 `invalid`로 바꾸고 `missed`다. 저장한 webhook을 풀 수 없으면 포기하는 때까지 기다린다.
- 그날 시각이 이미 지난 뒤에 오늘 날짜를 넣으면 다음 실행에 보낸다.
- 서머타임: 건너뛰는 시각은 시계로 한 시간 뒤에, 두 번 오는 시각은 첫 번째에 보낸다. 날짜 단위로 한 번만 보낸다.
- 메시지는 사용자당 링크 5개를 한 메시지로 묶고, 한 실행에 최대 2개 메시지다. 실행을 시작한 지 30초가 지나면 새로 보내지 않는다(작업의 `TimeoutStartSec` 90초 안에서 수집 시간을 남긴다). embed footer는 `알림`/`Reminder`, 설명은 메모와 요약(메모가 있으면 150자까지)이며 Markdown을 이스케이프하고 `allowed_mentions`는 비운다.
- 시간대 이름은 `zoneinfo`로 확인한다. 서버의 시스템 자료에 없는 옛 이름(`Asia/Calcutta` 등)도 받도록 `tzdata` 패키지를 함께 둔다.
- 알림 행은 링크를 지울 때까지 남는다(보관 정리는 저장 URL을 건드리지 않는다).

### 단축어 저장 열쇠 (issue #96)
아이폰 공유 메뉴의 단축어가 `POST /api/shortcut` 한 번으로 링크를 담는다.

- 열쇠는 32바이트 난수다. SHA-256 해시만 저장하고, 만들 때 한 번만 보여준다. 사용자당 하나이며 새로 만들면 이전 것은 바로 못 쓴다. 설정에서 폐기한다(`GET`/`POST`/`DELETE /api/me/save-key`, 세션 쿠키와 `Origin` 검사).
- `POST /api/shortcut`만 `Origin` 검사에서 제외한다(메서드와 경로가 정확히 일치할 때). 인증은 `Authorization: Bearer`뿐이고 쿠키는 보지 않으며, CORS 허용 헤더를 주지 않는다. 열쇠는 URL에 넣지 않고 로그에 남기지 않는다(Caddy는 기본으로 `Authorization` 값을 가린다).
- 틀린 열쇠에는 횟수 제한을 두지 않는다. 256비트 난수는 맞힐 수 없고, 기존 제한(`rate_events`)은 사용자 단위라 맞지 않는다.
- 틀린 열쇠는 DB를 읽기만 한다(쓰기 잠금을 잡지 않는다).
- 본문은 JSON `{"url": …}`이다. 공유 값이 글이면(1만 자까지) 첫 `http(s)` 주소를 뽑고, 문장 부호와 짝 없는 닫는 괄호는 뗀다. 주소만 온 값은 그대로 쓴다. 주소에 띄어쓰기 없이 붙은 한글은 떼지 않는다(한글 경로와 구분할 수 없다).
- 저장 동작과 한도는 화면의 "담기"와 같고 Discord로 보낸다. 응답에는 저장된 링크의 정보를 넣지 않는다. 이미 저장한 주소도 새 저장과 같은 응답이다. 그 차이가 한도에서 드러나지 않게, 이 경로는 주소를 찾아보기 전에 한도를 검사하고 센다. 이미 저장한 주소와 책갈피한 주소도 시간당 한도에 세며, 한도를 넘거나 500개가 차면 새 주소처럼 거부한다.
- 응답은 `{"status": "ok", "message": …}`이고, 실패는 `{"error": 코드, "message": …}`다. `message`는 계정 언어의 문구이며 단축어가 알림으로 보여준다(열쇠가 틀리면 두 언어). 본문이 JSON이 아니거나 `url`이 글자가 아니면 `invalid_request`다. API에 닿기 전의 실패(Caddy의 크기 제한, API 중지)에는 `message`가 없다.
- 설정값 `SHORTCUT_URL`(선택, `https://www.icloud.com/shortcuts/…`만)이 있으면 `GET /api/me/save-key`가 `shortcut_url`로 주고 설정 화면에 "단축어 추가" 링크를 보인다.

### 피드 글 저장
- 글의 URL, 제목, 요약을 복사해 내 저장 항목(`owner_id`)을 만들고 `source_item_id`(원본 삭제 시 `NULL`)를 둔다. 외부 요청과 Discord 전송은 없다. 500개 한도에 세고, 시간당 URL 저장 한도에는 세지 않는다. 같은 URL을 이미 저장했으면 그대로 둔다.
- 책갈피인 주소를 직접 넣으면 그 복사본이 링크가 된다. `source_item_id`를 비워 원본을 따르지 않고, 담은 시각을 지금으로 바꾸며 안 읽음으로 만든다. Discord로는 보내지 않고 시간당 한도에도 세지 않는다(단축어 경로는 예외로 센다).
- "전체", "안 읽음", "저장"에는 직접 넣은 링크가 없다. 링크는 "링크"(`/links`)에만 있다.
- "전체"와 "안 읽음"에서는 원본이 내 구독 피드에 있고 내용이 비지 않은 동안 복사본을 숨긴다. "저장"에는 복사본이 보인다. 저장할 때 읽음 상태도 복사하고, 이후 읽음 변경("모두 읽음" 포함)은 원본과 복사본에 함께 적용한다.
- 복사본은 보관 기간 정리와 구독 해지의 영향을 받지 않는다. 원본이 사라지면 "전체"에도 보인다.
- 원본 항목의 "저장됨"은 같은 URL(정규화 후 비교)의 내 저장 항목이 있는지로 판단한다. 저장 취소는 `source_item_id`가 있는 복사본만 바로 지우고, 직접 저장한 항목이면 화면에서 삭제 확인을 받는다.

### 피드별 Discord 알림
전송 대기는 `notify = 1`인 구독에만 만든다. 꺼진 구독에는 전송 대기를 만들지 않는다(첫 최근 5개 포함). 끄면 그 사용자와 피드의 남은 대기를 지운다. 다시 켜면 그 뒤에 수집한 글부터 보내고 지난 글은 보내지 않는다. 웹 목록에는 영향이 없다.

### Reader: 페이지 중계와 본문 추출
설계와 Owner 결정은 issue #61. 본문은 **브라우저에서 추출해 기기에만** 두고, 서버는 추출도 저장도 하지 않는다. 브라우저가 CORS 때문에 다른 사이트를 직접 읽을 수 없어 서버는 페이지를 중계만 한다.

**중계(`POST /api/items/{id}/page`):**
- 내 저장 항목이나 내가 구독한 피드의 글만 된다. 임의 URL은 받지 않는다. 그 밖과 URL이 비워진 글은 `404`다. 다만 자기 링크를 저장하면 웹 중계로 쓸 수 있어 아래 한도를 둔다.
- 가져오기는 수집과 같다(SSRF 차단, 리다이렉트 재검사, 1MB, 10초, 압축 거부). `Content-Type`이 `text/html`이나 `application/xhtml+xml`이 아니면 `422 not_html`이고, 헤더가 없으면 내용이 HTML로 시작하는지 본다.
- 응답은 받은 바이트 그대로이며 `text/plain`(Caddy가 압축), `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`를 붙인다. charset은 원본 값이 `[A-Za-z0-9_-]{1,40}`일 때만 옮긴다. 남의 HTML이 이 출처의 문서로 열리지 않게 하는 방어는 POST 전용, Origin 검사, 이 두 헤더다(Caddy가 CSP를 덮어써 CSP `sandbox`는 쓸 수 없다).
- 한도는 가져오기 전에 검사한다. 사용자당 동시 1건, 전체 동시 4건(`429 reader_busy`), 사용자당 시간당 60회·하루 100회, 전체 하루 300회(`429 rate_limited`, `rate_events` kind `reader_fetch`, 지난 1시간·24시간 기준). 실패한 가져오기도 센다. 무료 송신이 월 1GB이기 때문이다(6절).
- 직접 저장한 네이버 링크(리다이렉트로 닿는 경우 포함)는 `422 not_readable`이다. 피드 글과 그 복사본은 그대로다.
- 오류: `400 blocked_url`, `404 not_found`, `422`(`not_readable`, `not_html`과 가져오기 실패 코드), `429`. URL과 본문은 로그에 남기지 않는다.

**추출(`frontend/src/lib/reader/`, 쓸 때만 불러온다):**
- charset은 헤더, `<meta>`, UTF-8 순이다. `cp949`, `ms949`, `uhc`, `x-windows-949`, `euc_kr`는 `euc-kr`로 읽고, 모르는 이름은 UTF-8이다.
- 화면과 분리된 문서(`document.implementation.createHTMLDocument`)를 만든다(`DOMParser`처럼 스크립트를 실행하지 않고 이미지 등을 받지 않는다). 그 뒤 `@mozilla/readability`(Apache-2.0)를 돌리고, 결과를 다시 훑어 `{kind: p|h|li|quote|pre, text}`만 만든다(표는 `p`). 원본 노드는 화면 문서에 붙이지 않고 HTML은 저장하지 않는다. 결과는 20만 자, 2,000블록에서 자른다.
- 화면이 멈추지 않도록 큰 문서는 거절한다(`too_many_elements`). `DOMParser` 대신 같은 성질(스크립트 실행·로드 없음)의 빈 문서에 원문을 256자씩 써서 브라우저의 파서가 읽게 하고, 도중에 요소 2만 개 초과, 요소 깊이 합 50만 초과, 1.5초 초과면 멈춘다. 속성 1,000개가 넘는 요소와 글자 수×깊이 합이 3,000만을 넘는 문서도 거절하고, 긴 속성값과 제목은 1,000자로 줄인 뒤 Readability를 돌린다.

**기기 저장(`frontend/src/lib/reader/store.ts`, issue #73):**
- `GET /api/me`의 `account`는 HMAC(`AUTH_SECRET`, 용도 구분 문자열 + 사용자 id + 생성 시각)이다. 백업 복구로 id가 다시 쓰여도 값이 겹치지 않는다. `AUTH_SECRET`이 없으면 `null`이고, 바꾸면 값이 바뀌어 기기 본문이 지워진다.
- IndexedDB `spt-reader`: 글의 키는 `[account, url]`이고 내부 `id`, `{title, source, blocks, saved_at, checked_at}`을 담는다. 서버가 마지막으로 알려준 `account`도 둔다. 화면에는 그 계정의 글만 보인다.
- 삭제: 로그아웃(모든 기기 포함)과 계정 삭제는 `401`로 끝난 경우까지 전부 지운다. 못 지웠으면 다음에 열 때 다시 지운다. 다른 `account`가 확인되면 나머지 계정의 글을 지운다. 다른 곳에서 끊긴 세션(`401`)은 지우지 않고 보이지 않게만 한다. 로그인에 성공하면 서버가 누구인지 알려주기 전까지 현재 `account`를 비운다.
- 30일 확인 만료: 앱을 열거나 화면을 옮길 때마다(로그인 화면, `401` 뒤 포함) 가장 최근 `checked_at`이 30일 넘은 계정의 글을 지우고, 닫을 때까지 안내한다. 지금 확인된 계정은 지우지 않고 `checked_at`을 갱신한다(1시간에 한 번까지).
- 오프라인 진입: `/api/me`는 2.5초까지 기다린다(응답이 없어도 `/reader`가 3초 안에 열리도록). 답이 없거나 실패·`5xx`면, 로그인 표시(`signed-in`)가 있을 때 `/reader`는 열리고 다른 화면은 오류 안내와 Reader 링크를 보여준다. 표시가 없으면 `/reader`도 열지 않는다.
- `saveArticle`은 저장하는 transaction 안에서 현재 account를 확인한다(로그아웃 전에 열린 탭이 다시 저장하지 못하게). 서버가 새 account를 알려주면 IndexedDB에 쓰기 전에 `localStorage`(`reader-account`)에도 적는다. IndexedDB 쓰기가 실패해도 두 값이 다르면 아무 글도 보이지 않는다.
- 로그아웃·삭제·account 변경은 `BroadcastChannel`(`spt-reader`)로 알려, 다른 탭에 열린 `/reader`에서도 내용이 사라진다.

**담기와 읽기 화면(issue #74):**
- 글 목록의 "Reader에 담기"는 중계 → 추출 → 기기 저장 순서이며, 성공하면 저장(북마크)도 한다. 저장 500개가 차서 북마크가 실패해도 담은 글은 남고 그 사실을 알린다. 서버가 사용자당 1건만 받으므로 화면도 한 번에 하나만 담는다.
- `/reader`의 "주소" 탭(issue #75, #105)은 `GET /api/items?filter=links`로 링크 화면과 같은 목록을 보여준다. 입력은 `POST /api/items`(`notify: false`)로 저장만 하고 자동으로 받지 않는다. "Reader에 담기"(다운로드 아이콘)를 누르면 위와 같이 담는다. 원문을 열면 `/links`처럼 `PATCH`로 읽음이 된다. 삭제는 `DELETE /api/items/{id}`다. 담기가 실패해도 저장은 남는다. 서버가 페이지를 아직 읽지 않은 항목(`pending`)은 "정보 가져오는 중"으로 보이고, 주소가 글 제목이 되지 않도록 그동안 담기를 막는다.
- 보내는 중이거나 실패한 주소는 화면이 아니라 앱의 메모리에 계정별로 둔다(`frontend/src/lib/adding.svelte.ts`, `/links`와 같이 쓴다). 화면을 옮겨도 남고, 다른 `account`나 로그아웃에서 지운다(로그인·로그아웃은 앱을 새로 불러온다). 다른 탭의 로그아웃·계정 변경(`BroadcastChannel`)을 받으면 `/links`와 "주소" 탭은 목록·입력·대화상자를 비우고 늦은 응답을 버린 뒤, 누구인지 다시 묻고 읽는다. 저장 요청은 `keepalive`라 탭을 닫아도 전달된다. 실패한 줄은 "다시 시도"를 둔다(`blocked_url`, `invalid_request`, `already_saved`는 다시 보내도 같은 결과라 두지 않는다).
- account당 200개까지다. 차면 가져오기 전에 거절하고(저장 transaction에서도 확인) 자동으로 지우지 않는다. 담은 뒤 `navigator.storage.persist()`를 부른다(거절될 수 있다).
- 사이트가 `401`·`403`·`451`로 답하면 "담기를 막고 있다"고 알리고 원문 링크를 준다. 차단을 우회하지 않는다. 오류 코드는 보여주지 않는다.
- `/reader`는 "주소"와 "오프라인 읽기" 탭(`?tab=addresses|offline`)이고 `/reader?item=<기기 내부 id>`는 글 하나다. 오프라인 읽기 탭은 기기의 글만 보여주며(개수와 대략의 크기, 개별·전체 삭제) 서버 없이 열린다. 탭을 고르지 않고 서버의 답 없이 열면 이 탭이다. 주소와 문서 제목(`<title>`)에는 글의 주소나 제목을 넣지 않는다(사용 통계가 읽는다). 본문은 텍스트로만 그린다(`{@html}` 금지).
- 복사 억제: 본문 블록은 `user-select: none`이고 `copy`·`cut`·`contextmenu`·끌기를 막으며 인쇄하지 않는다. 화면 낭독기, 키보드, 원문 링크는 막지 않는다. 개발자 도구 등으로 우회할 수 있는 억제 수단일 뿐이다. 내보내기·공유 기능은 두지 않는다.

## 5. API

| 메서드와 경로 | 설명 |
|---|---|
| `POST /api/auth/request`, `POST /api/auth/verify`, `POST /api/auth/logout` | 로그인 코드 요청, 확인, 로그아웃 |
| `GET /api/me`, `DELETE /api/me`, `POST /api/me/logout-all` | 내 정보, 계정 삭제, 전체 로그아웃 |
| `PUT /api/me/webhook`, `DELETE /api/me/webhook` | webhook 등록(시험 전송), 삭제 |
| `PUT /api/me/locale` | 언어 저장 (`ko`/`en`) |
| `PUT /api/me/reminder` | 알림 시각과 시간대 저장 (`{"time": "HH:MM", "time_zone"}`) |
| `PATCH /api/items/{id}/note` | 내 링크의 메모와 알림 날짜 (4절 "링크 메모와 날짜 알림") |
| `GET /api/feeds`, `POST /api/feeds`, `DELETE /api/feeds/{id}` | 내 구독 목록, 구독, 구독 해지 |
| `PATCH /api/feeds/{id}` | 내 구독의 `notify` 바꾸기 (`{"notify": true\|false}`, 구독 객체를 돌려줌, 남의 것은 `404`) |
| `POST /api/feeds/{id}/resume` | 멈춘(`stopped`) 피드 다시 켜기 (구독자만) |
| `POST /api/items/{id}/page` | 내 저장 항목·구독 글의 페이지를 저장 없이 중계 (4절 "Reader") |
| `GET /api/items?filter=unread\|all\|saved\|links&feed_id=&cursor=` | 글 목록. `links`는 직접 넣은 주소만이고 `feed_id`를 무시한다(issue #91). 다른 `filter`에는 링크가 없다. `unread=true`는 `links`의 안 읽은 것만이다. `feed_id`는 내가 구독한 피드만(아니면 404) |
| `POST /api/items/{id}/save`, `DELETE /api/items/{id}/save` | 내가 구독한 피드의 글을 저장, 저장 취소 |
| `POST /api/items/read-all` | `filter`(`unread`/`all`/`saved`/`links`), 선택 `feed_id`(내 구독만), `before`(첫 페이지 응답의 서버 시각, 미래 값은 현재로 제한. 내용이 빈 행은 제외, `saved`·`links`에서는 `feed_id` 무시)를 받아, 내 구독·저장 글 중 `before`까지 들어온 것을 `item_states`에 읽음으로 기록. 한 문장의 `INSERT ... SELECT` upsert로 처리한다 |
| `GET /health` | 로그인 없음. 마지막 수집 cron 성공이 1시간 이내면 `200`, 아니면 `503`. 본문은 `ok`/`stale`뿐. SPA fallback이 아니라 API가 처리하며, 감시는 본문 `ok`까지 확인 |
| `GET /api/config` | 로그인 없음. `{"gtm_id"}`(설정 `GTM_ID`가 `^GTM-[A-Z0-9]+$`일 때만 그 값, 아니면 `null`). 공개 값만 돌려준다 |
| `GET /api/health/backup` | 로그인 없음. 마지막 백업 업로드 성공이 36시간 이내면 `200`, 아니면 `503`. 본문은 `ok`/`stale`뿐 |
| `PATCH /api/items/{id}` | 읽음 상태 |
| `POST /api/items`, `DELETE /api/items/{id}` | URL 저장(`{"url", "notify"}`, `notify`는 기본 `true`), 삭제(내 저장 URL과 복사본만) |

- `DELETE /api/me`(`{"confirm"}`)는 확인 문구가 `delete my account` 또는 `계정 삭제`일 때만 3절의 대상을 한 트랜잭션으로 지우고 세션 쿠키를 지운다. 앞뒤 공백, 영문 대소문자, 한글 조합 방식(NFC)은 가리지 않으며, 화면 언어가 계정의 `locale`과 다를 수 있어 두 문구를 모두 받는다. 오류: `400 invalid_request`(본문 없음), `400 confirmation_mismatch`. 삭제와 겹쳐 이미 시작한 Discord 전송 한 건은 도착할 수 있다.
- `GET /api/me`는 `account`(4절 "Reader"), `email`, `locale`, `webhook_status`, `webhook_last4`(없거나 풀 수 없으면 `null`), `remind_time`(`HH:MM`), `time_zone`(없으면 `null`)을 돌려준다.
- `PATCH /api/items/{id}/note`(`{"memo", "remind_on", "time_zone"}`)의 `remind_on`은 `YYYY-MM-DD` 또는 `null`(해제)이고 `time_zone`은 시간대가 없는 사용자에게만 쓴다. `{"memo", "remind_on", "remind_status", "read", "remind"}`를 돌려준다. 오류: `400 invalid_request`·`past_date`, `404 not_found`(내 링크가 아님). `PUT /api/me/reminder`는 `{"remind_time", "time_zone"}`를 돌려주며 잘못된 값은 `400 invalid_request`다.
- 글 객체의 `memo`, `remind_on`, `remind_status`는 링크에만 값이 있다. `filter=links` 응답에는 `remind`(`{"time", "time_zone", "connected", "waiting"}`)가 더 있다. 포기하는 때가 지난 `waiting`은 `missed`로 돌려준다.
- `PUT /api/me/webhook`(`{"url"}`)은 `{"webhook_status", "webhook_last4"}`를 돌려준다. 오류: `400 invalid_webhook_url`, `422 webhook_rejected`(Discord 거부), `429 rate_limited`, `502 discord_unavailable`(Discord `429`·`5xx`·연결 실패), `503 unavailable`(키 없음), `409 webhook_changed`(시험 전송 중에 webhook이 바뀜).
- 구독 객체는 `id`, `url`, `title`(없으면 `null`), `status`, `last_error`, `last_success_at`, `notify`다. `GET /api/feeds`는 `{"feeds": [...]}`(구독한 순), `POST /api/feeds`(`{"url"}`)는 `201`, `resume`은 `200`으로 객체를 돌려준다.
- 구독 API의 오류: `400 invalid_request`, `400 blocked_url`(형식·허용 안 되는 주소), `404 not_found`, `409 already_subscribed`·`feed_limit_user`·`feed_limit_total`·`not_stopped`, `429 rate_limited`·`resume_limited`, `422`는 가져오기·해석 실패(`feed_not_found`, `not_feed`, `invalid_xml`, `dtd_forbidden`, `blocked_url`, `too_large`, `too_many_redirects`, `unsupported_encoding`, `timeout`, `network`, `http_NNN`, `failed`). `last_error`도 같은 코드다.
- 글 목록은 내가 구독한 피드의 글과 내 책갈피, 링크 목록은 직접 넣은 주소이며, `published_at`(없으면 `created_at`) 내림차순이다.
- `GET /api/items`는 `{"items", "next_cursor", "time", "unread"}`를 돌려준다. 한 번에 30개이고, 글 객체는 `id`, `feed_id`, `source`(피드 이름, 없으면 주소), `url`, `title`, `summary`(앞 200자), `time`(`published_at`, 없으면 `created_at`), `read`, `saved_id`(같은 URL의 내 저장 항목, 없으면 `null`), `direct`(그 항목이 복사본이 아님), `link`(그 항목이 직접 넣은 링크), `pending`(링크의 페이지를 아직 읽지 않음)이다. 저장 항목은 `feed_id`가 `null`이고 `source`가 비어 있다. 모든 페이지에 `has_saved`(책갈피가 있는지)를 함께 준다. 화면은 `pending`인 링크가 보이는 동안 10초마다 `links` 첫 페이지를 다시 읽는다(최대 30번, 화면이 가려지면 멈춘다). `time`은 서버 시각이고, `unread`(고른 피드의 안 읽은 수)는 첫 페이지에만 있고 그 밖에는 `null`이다. `PATCH /api/items/{id}`의 본문은 `{"read": true|false}`다. `filter=saved`와 `filter=links`는 `feed_id`를 무시한다. `feed_id`를 고르면 그 피드의 글만 보인다.
- `POST /api/items`(`{"url", "notify"}`)는 `201`로 글 객체를, `POST /api/items/{id}/save`는 `{"saved_id", "direct"}`를 돌려준다. 저장 API의 오류: `400 blocked_url`, `404 not_found`, `409 already_saved`·`save_limit`·`saved_directly`(직접 저장한 URL은 `DELETE /api/items/{id}`로 지운다), `429 rate_limited`. `201`의 글 객체는 제목이 주소이고 요약이 비어 있으며 `pending`이다. 책갈피인 주소는 `409`가 아니라 링크가 된 글 객체를 `201`로 돌려준다. `already_saved`는 기존 저장 항목의 `id`와 저장된 `url`을 함께 준다(`{"error", "id", "url"}`).
- 모든 조회와 변경은 세션의 `user_id`로 범위를 좁힌다. 남의 것은 `404`로 답한다. 두 사용자를 만들어 확인하는 테스트를 둔다.

## 6. 제약 조건

### 플랫폼 (구현 전 공식 문서로 확인)

| 항목 | 한도 |
|---|---|
| VM | `e2-micro` 1대: 공유 vCPU, 메모리 1GB (스왑을 둔다) |
| 디스크 | 표준 영구 디스크 30GB까지 무료 |
| 전송량 | 북미에서 나가는 1GB/월까지 무료, 넘는 만큼은 과금(크레딧 사용) |
| Resend 무료 | 하루 100통, 월 3,000통. 도메인 인증이 없으면 Resend 계정 본인 주소로만 보낼 수 있다고 알려져 있어, Owner 보유 도메인을 Resend에 인증해 쓴다(DNS 레코드 추가는 Owner) |
| Discord | 메시지당 embed 10개, 총 6000자, `429`의 `retry_after` |

- 누구나 `/api` 요청을 반복해 작은 VM을 느리게 만들 수 있다. Caddy와 uvicorn의 요청 크기·시간 제한을 두고, 남는 위험은 받아들인다.
- SQLite는 외래 키 강제가 기본으로 꺼져 있다. **모든 연결에서 `PRAGMA foreign_keys = ON`을 켜고** 테스트로 확인한다. 삭제 규칙(계정 삭제 포함)이 여기에 달려 있다.
- SQLite는 쓰기를 한 번에 하나만 한다. 트랜잭션 안에서 외부 요청을 하지 않고 `busy_timeout`을 둔다.
- 서버가 1대라 VM이나 영역 장애, 재부팅 중에는 서비스가 멈춘다.

### 우리 기본값

| 항목 | 값 |
|---|---|
| 피드 수 | 서비스 전체 90개, 사용자당 20개 |
| 사용자 수 | 최대 10명 |
| 저장 URL | 사용자당 500개, 시간당 30개 |
| 수집 주기 | 30분 |
| 요청 타임아웃 | 10초 |
| 응답 크기 | 최대 1MB |
| 리다이렉트 | 최대 3회 |
| Reader 가져오기 | 사용자당 시간당 60회·하루 100회·동시 1건, 전체 하루 300회·동시 4건 |

### 보관
- 저장한 날(`created_at`)을 기준으로, 구독자가 모두 읽은 피드 글은 90일, 그렇지 않은 글은 180일 뒤 본문(제목, 요약, URL)을 비운다. `dedupe_key`는 남겨 다시 전송되지 않게 한다.
- 저장 URL은 지우기 전까지 보관한다.
- 만든 지 24시간이 지난 로그인 코드와 횟수 기록(`rate_events`, 발송·횟수 제한 계산에 24시간이 필요하다), 만료된 세션, 남긴 지 60일(백업 최대 보관 30일의 두 배)이 지난 `deleted_accounts` 행도 함께 지운다.
- 90일 조건의 "모두 읽음"은 지금의 구독자 기준이다. 구독자가 없는 피드의 글은 180일을 따른다. 비운 글의 `pending` 전송은 같은 트랜잭션에서 지운다(`sent`·`failed`는 남긴다).
- 보관 정리는 별도 cron 없이 주기 작업의 마지막 단계로 하루 한 번 한다. 한 실행에서 종류마다 500행까지만 처리하고, 종류마다 짧은 트랜잭션을 쓴다. 남은 것이 있으면 다음 실행이 이어 하고, 다 끝나면 `app_state`의 `cleaned_at`을 기록한다. (이전 Cloudflare D1 설계의 "일일 쓰기 한도"는 SQLite에는 없으므로, 한 실행의 작업량을 제한하는 것으로 대신한다.) 비울 글을 찾는 조회는 글 전체를 읽을 수 있으므로 쓰기 트랜잭션 밖에서 하고, 비울 때 조건을 다시 확인한다(issue #56).

## 7. 보안

- `/api/auth/*`를 뺀 모든 API는 세션이 없으면 거부한다. 정적 화면에는 데이터를 넣지 않는다.
- 세션 쿠키는 `__Host-` 접두사에 `HttpOnly`, `Secure`, `SameSite=Lax`다. 토큰은 32바이트 난수이고 DB에는 해시만 저장한다.
- 다른 사용자가 있으므로 메일 주소는 개인정보다. 로그에 남기지 않고(Caddy 오류 로그의 접속 IP는 예외이며, 서버 로그는 30일 안에 지운다), 로그인 화면에 수집 항목, 이용 목적, 보관 기간, 외부 처리자, 계정 삭제 방법을 적는다([user-flow.md](user-flow.md) 2절).
- **사용 통계(Google Tag Manager, GA4, issue #59):** 컨테이너 ID는 `GTM_ID` 설정으로 받아 `GET /api/config`로 알려준다. ID가 없으면 배너도 Google 요청도 없다. 동의하기 전과 거부한 뒤에는 GTM을 로드하지 않고, 그때의 이벤트는 버린다(쌓아 두지 않는다). 선택은 브라우저(`localStorage`)에만 두고 설정과 로그인 화면에서 바꾼다. 철회하면 `_ga` 계열 쿠키를 지우고 화면을 다시 불러온다. inline snippet과 noscript iframe은 쓰지 않고, CSP에는 `unsafe-inline`·`unsafe-eval`을 넣지 않는다.
  - `dataLayer`에는 동작이 **성공한 뒤** 아래만 넣는다(`frontend/src/lib/analytics.svelte.ts`). `page_view`(`page_location`은 출처+경로), `login`, `feed_subscribe`, `feed_unsubscribe`, `item_open`(`item_type`: `feed`/`saved_url`), `item_save`, `item_unsave`, `url_save`, `notify_toggle`(`state`: `on`/`off`), `webhook_save`, `webhook_remove`, `reader_save`, `reader_open`. 매번 `item_type`, `state`를 비운다(그 밖에는 GTM이 쓰는 `gtm.start`뿐). 동의한 순간의 화면은 `page_view` 하나를 보낸다. 메일 주소, 주소, 제목, 피드 이름, webhook, 쿼리는 넣지 않는다.
  - GTM·GA4가 스스로 모으는 것은 코드로 막을 수 없으므로 컨테이너와 속성 설정으로 끈다([operations.md](operations.md) "사용 통계").
- 코드는 안전한 난수로 만들고, 서버 secret을 쓴 HMAC만 저장한다. 시도 횟수는 확인 전에 DB에서 원자적으로 올리고, `used_at`은 조건부 `UPDATE`로 기록한다. IP는 Caddy가 넘긴 접속 주소를 HMAC해서 저장한다. uvicorn은 `127.0.0.1`의 프록시 헤더만 믿고, Caddy는 클라이언트가 보낸 `X-Forwarded-For`를 버린다.
- Resend API 키, HMAC secret, webhook 암호화 키, Turnstile secret은 VM의 secret 파일(root 소유, 서비스 계정만 읽기)에만 둔다.
- 상태를 바꾸는 요청은 `Origin`을 확인한다. 예외는 저장 전용 열쇠를 받는 `POST /api/shortcut` 하나다(4절).
- 로컬 개발에서 인증을 우회하지 않는다. 로그인 코드를 로컬 콘솔에 출력해 쓴다.
- 가져오는 URL은 `http`/`https`, 80/443 포트만 허용한다. 해석한 호스트를 검사해 IP 주소(`2130706433`, `0x7f.1`, `[::ffff:…]` 같은 표기 포함), `localhost`(`localhost.` 포함), 사용자 정보가 든 URL, 자기 도메인을 거부한다. 리다이렉트는 직접 따라가며 매번 다시 검사한다.
- 응답 크기 1MB는 **압축 해제 후** 크기를 스트리밍으로 세어 넘으면 중단한다. 10초 타임아웃은 본문 수신까지 포함한다. 링크 저장의 조회는 중단하지 않고 `<head>` 끝이나 1MB에서 끊어 읽는다.
- **DNS 해석 결과를 검사한다.** 해석한 모든 주소가 공인 주소일 때만, 검사한 그 IP로 접속한다(TLS 이름 검증은 원래 호스트로). 루프백, 사설, 링크 로컬(`169.254.169.254` 메타데이터 서버 포함)은 거부한다. API와 작업 프로세스 모두(둘 다 사용자가 준 URL을 가져온다) 방화벽 규칙으로도 메타데이터 서버의 HTTP(80, 443)에 닿지 못하게 한다. 같은 IP가 DNS도 맡으므로 53 포트는 막지 않는다. 버킷 토큰이 필요한 백업은 이 차단을 받지 않는 별도 계정의 작업으로 돌린다.
- 서비스는 로그인 셸이 없는 전용 계정으로 돌고 systemd의 격리 옵션을 켠다. 보안 업데이트는 `unattended-upgrades`로 자동 적용하고 필요하면 새벽에 재부팅한다.
- XML 외부 엔티티와 엔티티 확장을 끈다.
- 보안 헤더는 Caddy가 정적 응답과 API 응답에 붙인다. `Content-Security-Policy`(`script-src 'self' https://challenges.cloudflare.com https://www.googletagmanager.com`과 필요한 해시, `frame-src https://challenges.cloudflare.com`, `frame-ancestors 'none'`. Turnstile 출처는 구현 때 공식 문서로 확인), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`를 설정한다(화면 빌드가 만드는 스크립트 해시 포함). `Strict-Transport-Security`(`max-age=604800`, 하위 도메인과 preload는 넣지 않음)는 Caddyfile이 붙인다. API에는 `Cache-Control: no-store`를 더한다.
- 화면 빌드는 `index.html`(소개 페이지, 한국어로 만들고 브라우저에서 언어를 바꾼다)과 `200.html`(앱 셸)을 낸다. Caddy는 파일이 없는 경로에 `200.html`을 준다. CSP는 두 파일의 inline script 해시를 모두 담는다. 로그인한 적이 있는 브라우저는 `localStorage`의 `signed-in` 표시(계정 정보 없음)를 `app.html`의 스크립트가 읽어 `/`를 그리기 전에 `/posts`로 보낸다. 세션 확인은 그대로 API가 한다.
- **PWA 껍데기(issue #72):** `manifest.webmanifest`의 시작 경로는 `/posts`다. service worker는 `200.html`과 빌드의 JS·CSS를 버전별 캐시에 담고, 상태나 MIME이 하나라도 틀리면 설치하지 않는다. 글꼴은 쓸 때 담는다. 앱 경로의 탐색은 네트워크 먼저이고, 실패, 5xx, 3초 초과면 캐시의 `200.html`을 준다. `/reader`만은 캐시의 `200.html`을 바로 준다(느린 망에서 대기가 겹치지 않게). `/`, `/api`, `/health`, 외부 출처는 다루지 않고, 네트워크에서 받은 HTML은 저장하지 않는다. 새 버전은 앱을 모두 닫은 뒤 적용된다. 지우는 절차는 [operations.md](operations.md) "service worker 해제".
- 운영에서는 FastAPI의 `docs_url`, `redoc_url`, `openapi_url`을 끈다.
- DB에는 바인딩 변수로만 값을 넣고, `filter`와 `cursor`는 검증한다.
- Discord로 보내는 제목과 요약은 Markdown을 이스케이프해 위장 링크를 막고, `allowed_mentions`는 `{"parse": []}`로 한다.
- `last_error`와 로그에는 분류 코드만 남긴다. 예외 원문에는 토큰이 든 URL이 섞일 수 있다.
- 피드 HTML은 저장할 때 텍스트로 바꾸고, 화면은 HTML로 렌더링하지 않는다. 링크는 `http`/`https`만 연다.
- webhook URL은 암호화해 DB에만 두고, repo와 로그에 남기지 않는다.

## 8. 품질과 배포

- CI: `ruff`, Python 타입 검사(pyright), `pytest`, `svelte-check`, ESLint·Prettier, Vitest, 프런트엔드 빌드, `ko`/`en` 메시지 키 일치 검사. 첫 구현 issue에서 만들고 `main` 필수 조건으로 건다(설정은 Owner).
- 배포는 VM이 당겨 간다. systemd timer가 public repo의 `main`을 확인해, 새 커밋의 CI(`main` push에서 실행, GitHub Actions의 `backend`·`frontend` 검사)가 성공했을 때만 빌드하고 마이그레이션을 적용한 뒤 서비스를 다시 시작한다. 결과가 없거나 실패면 배포하지 않는다. 빌드(npm 스크립트 포함)는 secret을 읽을 수 없는 비root 계정으로, 메모리 상한을 두고 돌려 서비스가 같이 죽지 않게 한다. 마이그레이션 전에 DB 사본을 만들고, 이 사본은 다음 배포 성공 후 지운다. 실패하면 이전 버전을 계속 돌리므로, 마이그레이션은 이전 코드와 호환되게 만든다. **Owner의 머지가 곧 배포 결정이고, 배포 키나 운영 자격 증명은 GitHub에 두지 않는다.**
- 1GB 메모리에서 화면 빌드가 되는지는 첫 배포에서 확인하고, 안 되면 배포 방식을 Owner와 다시 정한다.
- Python 의존성은 `uv.lock`, 화면 의존성은 npm lockfile로 고정한다.
- `core/`는 실행 환경 없이 테스트한다.
- 화면은 [design-system.md](design-system.md)를 따르고, 작업에는 modern-web-guidance를 쓴다.
- Google Cloud·Cloudflare(Turnstile)·Resend 계정, VM, DNS, secret은 Owner가 만들고 넣는다.
- CI workflow는 `pull_request`와 `main`의 `push` 트리거, `contents: read` 권한만 쓴다. `pull_request_target`은 금지하고, Action은 commit SHA로 고정한다.
- lockfile을 커밋하고 CI는 잠긴 버전만 설치한다. Dependabot 보안 업데이트를 켠다(설정은 Owner).
- `.env*`는 커밋하지 않는다.

## 9. Owner 결정 기록

issue #7의 코멘트에 있다.

1. 가입하는 사용자 계정이 있는 서비스다. 로그인은 이메일 OTP로 직접 구현하고, 메일은 Resend 무료 플랜으로 보낸다.
2. 저장한 URL도 Discord로 보낸다.
3. 보관 기간은 90일/180일이다.
4. 서비스 전체 피드 상한은 90개, 수집 주기는 30분이다.
5. 피드를 삭제(구독 해지)하면 그 피드의 글도 목록에서 사라진다.
6. 1차는 초대한 주소만 가입한다. 이후 공개를 염두에 둔다.
7. 보유한 도메인을 사용한다. 도메인 이름은 설정값으로 두고 문서와 코드에 적지 않는다.
8. 사용자 최대 10명, 사용자당 피드 20개·저장 URL 500개, 하루 구독 추가 30번, 각자 Discord webhook 등록.
9. 색은 Slate Blue, 제목 글꼴은 IBM Plex Sans KR, 나머지는 SUIT. 화면과 메일은 한국어·영어를 지원한다.
10. 1차에 "모두 읽음", 사이트 주소의 피드 자동 찾기, 피드 글 저장, 피드별 Discord 끄기, 피드별 필터를 넣는다.
11. 로그인 화면에 문의처를 표시하지 않는다. 외부 무료 감시를 붙인다.
12. 첫 배포 확인 → Owner 2주 사용 → 1~2명 초대 → 나머지 초대 순으로 검증한다.
13. Cloudflare 무료 플랜은 CPU 한도(10ms)를 넘어(측정값은 issue #14) Google Compute Engine `e2-micro`(미국)로 옮긴다. 실시간성은 중요하지 않다.
