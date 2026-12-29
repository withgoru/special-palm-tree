# 운영

> 배포 절차는 아직 옛 Cloudflare 것이다. `e2-micro` 배포 절차([design.md](design.md) 2·8절)는 issue #38에서 쓴다.

## 로컬 실행

`backend/`에서 [README](../README.md)의 명령을 쓴다. 설정은 환경 변수다(비밀값 없음).

| 변수 | 기본값 | 뜻 |
|---|---|---|
| `DATABASE_PATH` | `backend/data/app.db` | SQLite 파일. 작업 잠금 파일 `job.lock`도 같은 폴더에 둔다 |
| `FEED_URL` | `https://github.blog/feed/` | 주기 작업이 가져오는 공개 피드 |
| `SERVICE_DOMAIN` | 없음 | 서비스 자신의 도메인(하위 도메인 포함 요청 거부). **운영에서는 반드시 넣는다** |

- `python src/job.py`는 피드를 한 번 가져와 `feed status=ok bytes=… items=…`처럼 개수와 상태 코드만 출력한다. 앞 실행이 끝나지 않았으면 `job status=skipped`로 끝난다.
- 외부 요청은 환경의 HTTP 프록시를 쓰지 않는다. 프록시로만 밖에 나갈 수 있는 곳에서는 작업이 실패한다.
- 압축 응답(`Content-Encoding`)은 `unsupported_encoding`으로 거부한다.

## 마이그레이션 규칙

`python src/migrate.py`가 `backend/migrations/`를 번호순으로, 파일마다 한 트랜잭션으로 한 번씩 적용한다(적용 기록은 `schema_migrations` 표).

- 파일은 `backend/migrations/`에 `NNNN_이름.sql`로 두고, 번호는 4자리로 하나씩 올린다. 두 PR이 같은 번호를 쓰면 나중에 머지하는 쪽이 번호를 바꾼다.
- `main`에 머지한 파일은 **수정, 이름 변경, 삭제를 하지 않는다.** 고칠 것은 새 번호의 파일로 더한다.
- 파일 안에 `BEGIN`, `COMMIT`, `ROLLBACK`, `SAVEPOINT`를 쓰지 않는다(실행기가 거부한다).
- 마이그레이션은 새 코드 배포보다 먼저 적용되고, 배포가 실패하면 옛 코드가 새 스키마에서 계속 돈다. 옛 코드와 호환되게 만들고, 컬럼·표 삭제나 이름 변경은 코드에서 쓰지 않게 한 뒤 다음 PR에서 한다.
- 외래 키를 켠 채 적용한다. 부모 표(`users`, `feeds`, `items`)를 새로 만들어 바꾸는 방식은 `DROP TABLE`이 `ON DELETE CASCADE`를 실행해 자식 행이 지워질 수 있다(`PRAGMA defer_foreign_keys`로도 막지 못한다). 이런 변경은 Owner에게 먼저 묻는다.
- PR 전에 `uv run pytest`(빈 DB에 전부 적용, 제약 확인)와 `uv run python src/migrate.py`를 통과시킨다. 둘 다 빈 DB 기준이므로, 기존 행을 바꾸는 마이그레이션은 데이터를 넣고 확인하는 테스트를 더한다.

## 옛 Cloudflare 배포 (폐기 예정)

> **옛 절차다.** `main`에는 Workers 코드와 `wrangler.jsonc`가 없어 아래 명령은 동작하지 않는다. Cloudflare의 repo 연결을 끊을 때까지 참고로만 남긴다(issue #38). 연결이 남아 있으면 `main`에 머지할 때 Cloudflare 빌드가 실패하고, 이미 배포된 Worker가 그대로 돈다.

### 첫 배포 (Owner)

> **확인 안 됨:** 아래 Cloudflare 화면 이름, 빌드 이미지의 도구, 명령은 실제 계정에서 실행해 보지 않았다. 다르면 issue #13에 적고 이 문서를 고친다.

#### 1. D1 생성

```bash
cd backend && npm ci
npx wrangler login
npx wrangler d1 create special-palm-tree --location apac
```

(대시보드의 D1 화면에서 같은 이름으로 만들어도 된다.) 위치는 Asia-Pacific(`apac`)이며 만든 뒤에는 바꿀 수 없다. `database_id`는 `backend/wrangler.jsonc`에 반영되어 있다. 비밀값이 아니다. DB를 새로 만들면 이 값을 바꾸는 PR을 올린다.

#### 2. Workers Builds 연결

Workers & Pages에서 Worker를 만들며 GitHub repo를 가져온다(Cloudflare GitHub App은 이 repo에만 허용).

| 항목 | 값 |
|---|---|
| Worker 이름 | `special-palm-tree` (`wrangler.jsonc`의 `name`과 같아야 한다) |
| Production branch | `main` |
| Root directory | `backend` |
| Build command | `(cd ../frontend && npm ci && npm run build) && npm ci` |
| Deploy command | `npx wrangler d1 migrations apply DB --remote && uv run pywrangler deploy` |
| 빌드 변수 | `NODE_VERSION` = `22` |
| Non-production branch builds | **끈다** (Settings → Build → Branch control) |

- 빌드 API 토큰은 Cloudflare 안에만 둔다. GitHub에는 어떤 키도 넣지 않는다. 토큰에 D1 편집 권한이 없어 마이그레이션이 실패하면 권한을 더한다.
- 빌드 환경에 `uv`가 없으면 Build command 끝에 `&& pip install uv`를 더한다.
- Python 3.14를 쓰지 못하거나 `pywrangler` 또는 마이그레이션이 실패하면 결과를 issue #13에 적는다. 다른 배포 방식은 Owner가 결정한다.

#### 3. 확인

- `main` 머지 뒤 빌드가 자동으로 돈다.
- 운영 주소의 `/`는 화면, `/api/ping`은 `{"status":"ok"}`다.
- 30분 안에 Workers Logs에 `feed status=ok bytes=… items=…`와 `site status=ok bytes=… feeds=…`가 남는다. 수집할 피드와 페이지는 `wrangler.jsonc`의 `FEED_URL`, `SITE_URL`이다(대시보드에서 바꾼 값은 다음 배포가 덮어쓴다).
- `main`이 아닌 브랜치를 push해도 빌드가 생기지 않는다.
- 결과(Python 빌드, D1 마이그레이션 성공 여부)를 issue #13에 기록한다.

### CPU 시간 확인 (issue #14, Owner)

> **확인 안 됨:** 아래 Cloudflare 대시보드의 화면·항목 이름은 실제 계정에서 확인하지 않았다. 다르면 issue #14에 적고 이 문서를 고친다.

작업 셋은 호출이 나뉘어 있어 호출별 CPU 시간이 곧 작업별 값이다. 무료 플랜 한도는 호출당 10ms다.

| 작업 | 호출 | 성공 로그 |
|---|---|---|
| API 요청 | 운영 주소의 `/api/ping`을 여러 번 연다 | 요청 `GET /api/ping` |
| 피드 수집·해석 | cron `*/30 * * * *` (매시 0, 30분) | `feed status=ok bytes=… items=…` |
| 사이트 HTML 해석 | cron `15,45 * * * *` (매시 15, 45분) | `site status=ok bytes=… feeds=…` |

1. Cloudflare 대시보드 → Workers & Pages → `special-palm-tree` → Observability(Logs).
2. 호출 로그 하나를 펼쳐 CPU 시간(`CPU Time` 또는 `$workers.cpuTimeMs`)을 읽는다. cron은 이벤트의 cron 표현식이나 로그 문구로 구분한다.
3. 요약값은 같은 Worker의 Metrics 탭 CPU Time(백분위수)에서 본다. 여기는 세 작업이 섞인다.

issue #14에 작업마다 다음을 적는다.

- 측정한 날짜, 배포된 커밋 SHA, 호출 수(cron은 여러 시간 치)
- CPU 시간의 일반적인 값과 최댓값. 배포 직후 첫 호출(cold start)은 따로 적는다.
- 로그 문구(`bytes`, `items`/`feeds`)
- 결과(outcome)와 오류. 특히 CPU 한도 초과(`exceededCpu`, 오류 1102)

`status=ok`가 아니거나 `items=0`, `feeds=0`이면 그 작업은 측정된 것이 아니다. 10ms를 넘으면 `status:needs-decision`을 달고 대안과 비용을 적는다.
