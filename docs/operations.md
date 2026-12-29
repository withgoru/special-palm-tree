# 운영

## 첫 배포 (Owner)

> **확인 안 됨:** 아래 Cloudflare 화면 이름, 빌드 이미지의 도구, 명령은 실제 계정에서 실행해 보지 않았다. 다르면 issue #13에 적고 이 문서를 고친다.

### 1. D1 생성

```bash
cd backend && npm ci
npx wrangler login
npx wrangler d1 create special-palm-tree --location apac
```

(대시보드의 D1 화면에서 같은 이름으로 만들어도 된다.) 위치는 Asia-Pacific(`apac`)이며 만든 뒤에는 바꿀 수 없다. `database_id`는 `backend/wrangler.jsonc`에 반영되어 있다. 비밀값이 아니다. DB를 새로 만들면 이 값을 바꾸는 PR을 올린다.

### 2. Workers Builds 연결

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

### 3. 확인

- `main` 머지 뒤 빌드가 자동으로 돈다.
- 운영 주소의 `/`는 화면, `/api/ping`은 `{"status":"ok"}`다.
- 30분 안에 Workers Logs에 `feed status=ok bytes=… items=…`가 남는다. 수집할 피드는 `wrangler.jsonc`의 `FEED_URL`이다(대시보드에서 바꾼 값은 다음 배포가 덮어쓴다).
- `main`이 아닌 브랜치를 push해도 빌드가 생기지 않는다.
- 결과(Python 빌드, D1 마이그레이션 성공 여부)를 issue #13에 기록한다.

## `pylock.toml`

`pywrangler`가 Worker 의존성을 고정하는 파일이다. `backend/pylock.toml`은 커밋해 둔다. Worker 의존성을 바꾸면 `index.pyodide.org`에 접속할 수 있는 곳에서 다시 만들어 커밋한다.

```bash
cd backend && uv run pywrangler sync
```

## 로컬에서 cron 실행

`pywrangler dev`를 켠 상태에서:

```bash
curl http://127.0.0.1:8787/cdn-cgi/handler/scheduled
```

로컬 D1 마이그레이션은 `npx wrangler d1 migrations apply DB --local`이다.

## D1 마이그레이션 규칙

`main`에 머지하면 배포 명령이 운영 D1에 마이그레이션을 **자동으로 적용한다.**

- 파일은 `backend/migrations/`에 `NNNN_이름.sql`로 두고, 번호는 4자리로 하나씩 올린다. 두 PR이 같은 번호를 쓰면 나중에 머지하는 쪽이 번호를 바꾼다.
- `main`에 머지한 파일은 **수정, 이름 변경, 삭제를 하지 않는다.** 고칠 것은 새 번호의 파일로 더한다.
- 마이그레이션은 새 코드 배포보다 먼저 적용되고, 배포가 실패하면 옛 코드가 새 스키마에서 계속 돈다. 옛 코드와 호환되게 만들고, 컬럼·표 삭제나 이름 변경은 코드에서 쓰지 않게 한 뒤 다음 PR에서 한다.
- D1은 외래 키를 항상 강제한다. 부모 표(`users`, `feeds`, `items`)를 새로 만들어 바꾸는 방식은 `DROP TABLE`이 `ON DELETE CASCADE`를 실행해 자식 행이 지워질 수 있다(`PRAGMA defer_foreign_keys`로도 막지 못한다). 이런 변경은 Owner에게 먼저 묻는다.
- PR 전에 `uv run pytest`(빈 DB에 전부 적용, 제약 확인)와 `npx wrangler d1 migrations apply DB --local`을 통과시킨다. 둘 다 빈 DB 기준이므로, 기존 행을 바꾸는 마이그레이션은 데이터를 넣고 확인하는 테스트를 더한다.
