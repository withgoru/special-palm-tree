# 운영

서비스는 Google Compute Engine `e2-micro` VM 1대에서 돈다([design.md](design.md) 2·4·8절). 설치 파일은 [deploy/](../deploy/)다.

> **확인 안 됨:** 아래 절차는 실제 VM, Google Cloud, Cloudflare 계정에서 실행해 보지 않았다. 다르면 issue #38에 적고 이 문서를 고친다.

`PROJECT_ID`, `BUCKET`, `DOMAIN`은 Owner의 값으로 바꿔 넣는다. 도메인과 비밀값은 repo에 적지 않는다.

## 첫 배포 (Owner)

1~5단계는 [Cloud Shell](https://shell.cloud.google.com/)에서 실행한다.

### 1. 프로젝트

이 서비스만 쓰는 **전용 프로젝트**를 만든다. 아래 방화벽 규칙 삭제는 같은 네트워크의 다른 VM에도 영향을 준다.

```bash
gcloud config set project PROJECT_ID
gcloud services enable compute.googleapis.com storage.googleapis.com iap.googleapis.com
gcloud iam service-accounts create spt-vm
```

서비스 계정에는 프로젝트 역할을 주지 않는다.

### 2. 백업 버킷

```bash
gcloud storage buckets create gs://BUCKET --location=us-west1 \
  --uniform-bucket-level-access --public-access-prevention --soft-delete-duration=0
echo '{"rule":[{"action":{"type":"Delete"},"condition":{"age":29}}]}' > lifecycle.json
gcloud storage buckets update gs://BUCKET --lifecycle-file=lifecycle.json
gcloud storage buckets add-iam-policy-binding gs://BUCKET \
  --member=serviceAccount:spt-vm@PROJECT_ID.iam.gserviceaccount.com \
  --role=roles/storage.objectCreator
```

VM은 객체를 만들 수만 있고 읽거나 지우지 못한다. 수명 주기 삭제는 최대 하루쯤 늦을 수 있어 29일로 둔다.

### 3. 방화벽

```bash
gcloud compute firewall-rules create allow-web --allow=tcp:80,tcp:443 --target-tags=web
gcloud compute firewall-rules create allow-iap-ssh --allow=tcp:22 \
  --source-ranges=35.235.240.0/20 --target-tags=web
gcloud compute firewall-rules delete default-allow-ssh default-allow-rdp
gcloud compute firewall-rules list
```

목록에서 `0.0.0.0/0`에 22번을 여는 규칙이 없어야 한다.

### 4. VM

```bash
gcloud compute addresses create spt-ip --region=us-west1
gcloud compute instances create spt --zone=us-west1-b --machine-type=e2-micro \
  --image-family=debian-12 --image-project=debian-cloud \
  --boot-disk-size=30GB --boot-disk-type=pd-standard \
  --address=spt-ip --tags=web \
  --service-account=spt-vm@PROJECT_ID.iam.gserviceaccount.com \
  --scopes=https://www.googleapis.com/auth/devstorage.read_write
gcloud compute addresses describe spt-ip --region=us-west1 --format='value(address)'
```

`e2-micro`, `us-west1`, 표준 디스크 30GB를 바꾸면 무료 범위를 벗어난다. 외부 IPv4는 과금되며 크레딧으로 낸다.

### 5. 예산 알림

콘솔의 결제 → 예산 및 알림에서 월 예산(예: 10달러)을 만들고 50%, 90%, 100% 알림을 켠다. 크레딧을 뺀 사용액을 보려면 예산의 "크레딧" 항목 선택을 끈다. 결제 화면에서 크레딧의 만료일과 Compute Engine 적용 여부도 확인한다. 예산 알림은 과금을 멈추지 않는다.

### 6. DNS

DNS 관리 화면에서 `DOMAIN`의 `A` 레코드를 4단계의 IP로 둔다. `AAAA` 레코드는 두지 않는다. Cloudflare DNS를 쓰면 프록시를 **끈다**("DNS only").

### 7. 설치

```bash
gcloud compute ssh spt --zone=us-west1-b --tunnel-through-iap
```

VM 안에서:

```bash
sudo apt-get update && sudo apt-get install -y git
sudo git clone https://github.com/withgoru/special-palm-tree.git /root/spt-src
sudo bash /root/spt-src/deploy/install.sh   # 설정 파일을 만들고 멈춘다
sudo nano /etc/spt/app.env                  # SERVICE_DOMAIN=DOMAIN
sudo nano /etc/spt/backup.env               # BACKUP_BUCKET=BUCKET
sudo bash /root/spt-src/deploy/install.sh   # 설치
```

설치 스크립트는 root로 돈다. 실행 전에 내용을 확인한다. 다시 실행해도 된다.

### 8. 확인

첫 배포는 5분 안에 시작하고, 작은 VM이라 오래 걸릴 수 있다.

| 확인 | 명령 (VM) | 기대 결과 |
|---|---|---|
| 배포 | `journalctl -u spt-deploy -e` | `deploy status=ok sha=…` |
| HTTPS | `curl https://DOMAIN/api/ping` | `{"status":"ok"}`. 브라우저에서 화면이 뜨고 콘솔에 CSP 오류가 없다 |
| 주기 작업 | `journalctl -u spt-job -e` | `job status=ok …` |
| 메타데이터 차단 | `sudo -u spt-app curl -m 5 http://169.254.169.254/` (`spt-build`도) | 연결 실패 |
| 백업 | `sudo systemctl start spt-backup && journalctl -u spt-backup -e` | `backup status=ok object=…` |
| 버킷 (Cloud Shell) | `gcloud storage ls gs://BUCKET` | 위 객체가 있다 |
| 타이머 | `systemctl list-timers 'spt-*'` | job, deploy, backup |
| 메모리 | `sudo journalctl -k \| grep -i 'out of memory'` | 없음 |

빌드가 메모리 부족이나 시간 초과(명령당 15분)로 실패하면 issue #38에 적는다. 배포 방식은 Owner가 다시 정한다.

### 9. Cloudflare 정리

8단계가 모두 통과한 뒤에 한다.

1. Cloudflare 대시보드 → Workers & Pages → `special-palm-tree` → Settings → Build에서 Git repository 연결을 끊는다(Disconnect). GitHub의 Cloudflare App에서도 이 repo를 뺀다.
2. 선택: Worker와 D1 데이터베이스 `special-palm-tree`를 삭제한다. 필요한 데이터가 없는지 먼저 확인한다. Turnstile은 지우지 않는다.

## 로그인 설정 (Owner)

아래 값이 없어도 API는 뜨고 `/api/ping`은 동작하지만, 코드 요청과 확인은 `503`(`unavailable`)으로 거부한다. 이 절차도 실제 계정에서 **확인 안 됨**이다.

1. **Resend:** 계정을 만들고 Domains에서 보유 도메인(또는 하위 도메인)을 추가한다. 화면에 나온 DNS 레코드를 DNS에 넣고 "Verified"가 될 때까지 기다린다. API Keys에서 "Sending access" 권한만 주고, 그 도메인으로 제한한 키를 만든다.
2. **Turnstile:** Cloudflare 대시보드 → Turnstile → 위젯 추가, 호스트 이름에 `DOMAIN`을 넣는다. Secret key는 아래 secret 파일에, Site key는 `app.env`의 `TURNSTILE_SITE_KEY`에 넣는다(아래 "Turnstile site key").
3. VM에 값을 넣고 다시 시작한다. `secrets.env`에는 `AUTH_SECRET`(`openssl rand -hex 32`의 결과, 32자 미만이면 없는 것으로 본다), `RESEND_API_KEY`, `TURNSTILE_SECRET_KEY`를, `app.env`에는 `MAIL_FROM`(인증한 도메인의 주소)과 `SIGNUP_MODE=invite`를 넣는다. 예전에 설치한 VM의 파일에는 이 줄이 없으니 직접 더한다(`install.sh`는 있는 파일을 덮어쓰지 않는다).

   ```bash
   sudo nano /etc/spt/secrets.env
   sudo nano /etc/spt/app.env
   sudo systemctl restart spt-api
   ```

   `AUTH_SECRET`을 바꾸면 보낸 코드는 못 쓰고 발송 제한 계산이 처음부터 시작한다. 로그인한 세션은 유지된다.

4. **초대:** 관리자 화면은 없다. VM에서 DB를 열어 주소를 소문자로 넣는다. 초대 메일은 가지 않으므로 서비스 주소는 직접 알려준다. Owner 자신의 주소도 넣어야 첫 로그인이 된다.

   ```bash
   sudo -u spt-app sqlite3 /var/lib/spt/app.db
   sqlite> INSERT INTO invites (email) VALUES (lower(trim('주소')));
   sqlite> .quit
   ```

5. **시험 발송:** 로그인 화면에서 초대한 주소로 코드를 받아 본다. 실패는 `journalctl -u spt-api`에 `auth mail status=failed reason=…`로 남는다(주소와 코드는 남기지 않는다).

### Turnstile site key

site key는 비밀이 아니지만(화면에 그대로 들어간다) 값을 repo에 적지 않는다. VM의 `/etc/spt/app.env`에 `TURNSTILE_SITE_KEY=값`(따옴표 없이)으로 두면, 배포가 화면을 빌드할 때 `VITE_TURNSTILE_SITE_KEY`로 넘긴다. 값이 없으면 빌드는 되지만 로그인 화면에서 코드를 요청할 수 없다. 영문, 숫자, `-`, `_` 밖의 글자가 있으면 배포가 `bad_site_key`로 실패한다.

- 값은 **빌드할 때** 들어간다. 이미 배포한 커밋은 값을 바꿔도 다시 빌드하지 않고, 다음 `main` 커밋부터 반영된다.
- 처음 설치할 때는 7단계에서 `app.env`에 함께 넣는다.
- 이미 설치한 VM은 이 기능을 머지하기 **전에** `app.env`에 값을 넣고 `sudo systemctl disable --now spt-deploy.timer`로 자동 배포를 멈춘다. 머지한 뒤 아래 "`deploy/` 변경 반영"을 실행하면 타이머가 다시 켜지고 새 `deploy.py`가 값을 넣어 빌드한다.

## Discord webhook 암호화 키 (Owner)

저장하는 webhook 주소는 `WEBHOOK_KEY`로 암호화한다(AES-256-GCM). 값이 없거나 64자리 16진수가 아니면 API는 뜨지만 webhook 저장은 `503`(`unavailable`)으로 거부한다. 이 절차는 실제 VM에서 **확인 안 됨**이다.

1. 키를 만든다.

   ```bash
   openssl rand -hex 32
   ```

2. VM의 `/etc/spt/secrets.env`에 `WEBHOOK_KEY=값`(따옴표 없이)으로 넣는다. 예전에 설치한 VM의 파일에는 이 줄이 없으니 직접 더한다. 값은 VM 밖(비밀번호 관리자 등)에도 보관하고, repo·issue·로그에는 적지 않는다.

   ```bash
   sudo nano /etc/spt/secrets.env
   sudo systemctl restart spt-api
   ```

3. 설정 화면에서 webhook을 저장해 시험 메시지가 오는지 확인한다. 실패는 `journalctl -u spt-api`에 `webhook test status=failed reason=…`로 남는다(주소는 남기지 않는다).

키를 잃거나 바꾸면 저장한 webhook을 풀 수 없다. 화면에 "읽을 수 없습니다"가 뜨고, 작업 로그에 `unreadable_webhooks=…`가 붙으며 전송 대기는 남는다. 사용자가 설정에서 다시 저장해야 한다(남은 대기는 그 채널로 간다).

전송 결과는 `journalctl -u spt-job`의 `job status=ok …` 줄에 `sent=…`(보낸 메시지 수), `delivery_error=…`(`http_429`, `http_404`, `timeout` 등)로 남는다. 주소는 남기지 않는다.

## 배포 동작

- `spt-deploy.timer`가 5분마다 `main`을 확인한다. GitHub Actions의 `backend`, `frontend` 검사가 모두 성공한 커밋만 배포한다. 다른 앱의 검사는 보지 않는다. CI의 job 이름을 바꾸면 `deploy.py`의 `REQUIRED_CHECKS`도 바꾸고 다시 설치한다.
- 빌드(`spt-build`, 메모리 상한) → DB 사본 → 마이그레이션 → 전환 → `/api/ping` 확인 순서다. 실패하면 이전 버전을 계속 돌린다.
- 같은 커밋이 3번 실패하면 `main`이 바뀔 때까지 건너뛴다. 원인을 고친 뒤 다시 시도하려면 아래 `retry`를 쓴다.
- DB 사본(`/var/lib/spt-predeploy/`)은 다음 배포 성공 때 지우고, 그렇지 않아도 30일 안에 지운다. **타이머를 끄면 30일 삭제도 멈추므로**, 오래 끌 때는 이 폴더를 직접 비운다.

```bash
sudo python3 -I /usr/local/lib/spt/deploy.py retry      # 실패하거나 되돌린 커밋을 다시 배포
sudo systemctl start spt-deploy                          # 지금 배포 확인
sudo systemctl disable --now spt-deploy.timer            # 자동 배포 중지
```

## 롤백

```bash
sudo python3 -I /usr/local/lib/spt/deploy.py rollback
```

바로 전 버전으로 한 번만 되돌린다. `main`에 새 커밋이 생길 때까지 되돌린 커밋을 다시 배포하지 않는다. DB는 되돌리지 않는다(마이그레이션 규칙상 이전 코드도 동작해야 한다). 문제가 된 변경은 `main`에서 되돌리는 PR을 올린다.

## `deploy/` 변경 반영

`deploy/`의 파일(설치 스크립트, unit, Caddyfile, 배포·백업 코드)은 **자동으로 반영되지 않는다.** `main`의 코드가 root 권한을 얻지 못하게 하기 위해서다. 바뀐 내용을 확인한 뒤 다시 설치한다.

```bash
sudo git -C /root/spt-src pull
sudo git -C /root/spt-src log -p ORIG_HEAD..HEAD -- deploy
sudo bash /root/spt-src/deploy/install.sh
```

Node와 uv의 버전·체크섬은 `install.sh`에 고정되어 있고 자동 업데이트되지 않는다. 보안 릴리스가 나오면 값을 바꾸는 PR을 올리고 위처럼 다시 설치한다. Python 패치 버전도 자동으로 오르지 않는다. Debian과 Caddy 패키지는 `unattended-upgrades`가 올리고 필요하면 04:00(KST)에 재부팅한다.

## 복구

VM은 백업을 읽을 수 없으므로 Owner가 내려받는다.

1. Cloud Shell:

   ```bash
   gcloud storage ls gs://BUCKET
   gcloud storage cp gs://BUCKET/app-시각.db.gz .
   gcloud compute scp app-시각.db.gz spt:~ --zone=us-west1-b --tunnel-through-iap
   ```

2. VM: 서비스를 멈추고, 지금 DB가 읽히면 삭제한 계정 목록을 **복구 전에** 내보낸다.

   ```bash
   sudo systemctl stop spt-deploy.timer spt-job.timer spt-backup.timer spt-deploy spt-job spt-api
   sudo -u spt-app sqlite3 /var/lib/spt/app.db "SELECT 'INSERT OR IGNORE INTO deleted_accounts VALUES(' || user_id || ',' || deleted_at || ');' FROM deleted_accounts" > deleted.sql
   ```

3. 바꿔 넣고 마이그레이션을 적용한다.

   ```bash
   gunzip app-시각.db.gz
   sudo rm -f /var/lib/spt/app.db /var/lib/spt/app.db-wal /var/lib/spt/app.db-shm
   sudo install -m 0660 -o spt-app -g spt-db app-시각.db /var/lib/spt/app.db
   sudo -u spt-app env DATABASE_PATH=/var/lib/spt/app.db /opt/spt/current/backend/.venv/bin/python -B /opt/spt/current/backend/src/migrate.py
   ```

4. 삭제했던 계정을 다시 삭제하고 서비스를 시작한다. `deleted.sql`을 만들지 못했으면(디스크 손실) 백업 뒤에 삭제한 계정을 직접 지운다.

   ```bash
   { echo 'PRAGMA foreign_keys = ON;'; cat deleted.sql
     echo 'DELETE FROM invites WHERE email IN (SELECT email FROM users WHERE id IN (SELECT user_id FROM deleted_accounts));'
     echo 'DELETE FROM users WHERE id IN (SELECT user_id FROM deleted_accounts);'
   } | sudo -u spt-app sqlite3 -bail /var/lib/spt/app.db
   rm app-시각.db deleted.sql
   sudo systemctl start spt-api spt-job.timer spt-backup.timer spt-deploy.timer
   ```

VM을 잃었으면 첫 배포 4·7단계로 새로 만든 뒤 위를 따른다. secret 파일(`/etc/spt/secrets.env`)은 VM 밖에도 따로 보관한다. `AUTH_SECRET`, `RESEND_API_KEY`, `TURNSTILE_SECRET_KEY`, `WEBHOOK_KEY`가 여기에 있다("로그인 설정", "Discord webhook 암호화 키").

## 로컬 실행

`backend/`에서 [README](../README.md)의 명령을 쓴다. 설정은 환경 변수다. VM에서는 `/etc/spt/app.env`에, 비밀값은 `/etc/spt/secrets.env`에 둔다.

| 변수 | 기본값 | 뜻 |
|---|---|---|
| `DATABASE_PATH` | `backend/data/app.db` | SQLite 파일. 작업 잠금 파일 `job.lock`도 같은 폴더에 둔다 |
| `SERVICE_DOMAIN` | 없음 | 서비스 자신의 도메인(하위 도메인 포함 요청 거부). **운영에서는 반드시 넣는다**. 상태를 바꾸는 API 요청의 `Origin`은 `https://이 값`이어야 하고, 없으면 `localhost`만 받는다 |
| `SIGNUP_MODE` | `invite` | `open`이면 누구나 가입. 그 밖의 값은 `invite` |
| `MAIL_FROM` | 없음 | 로그인 코드의 발신 주소 |
| `MAIL_CONSOLE` | 없음 | `1`이면 코드를 메일 대신 콘솔에 출력. `SERVICE_DOMAIN`이 있으면 무시한다 |
| `AUTH_SECRET` | 없음 | 코드·주소·IP의 HMAC 키(32자 이상) |
| `RESEND_API_KEY`, `TURNSTILE_SECRET_KEY` | 없음 | 외부 서비스 키 |
| `WEBHOOK_KEY` | 없음 | webhook 암호화 키(16진수 64자). 없으면 webhook을 저장할 수 없다 |

로컬에서 화면으로 로그인하려면 `frontend/.env.example`을 `.env`로 복사하고(Cloudflare 시험용 site key), API의 `AUTH_SECRET`에는 임의의 32자 이상 값, `MAIL_CONSOLE=1`, `TURNSTILE_SECRET_KEY`에 Cloudflare가 공개한 시험용 키를 넣는다(인증을 우회하지 않으며 siteverify는 실제로 호출한다).

- `python src/job.py`는 수집 시각이 된 피드를 최대 3개(처음 수집을 기다리는 피드 먼저) 가져와 `job status=ok feeds=… failed=…`처럼 개수와 상태 코드만 출력한다(새 글이 폭주해 멈춘 피드가 있으면 `stopped=…`가 붙는다). 설치 때 넣던 `FEED_URL`은 더 쓰지 않는다(남아 있어도 무시한다). 앞 실행이 끝나지 않았으면 `job status=skipped`로 끝난다.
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
