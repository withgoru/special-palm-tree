# 운영

서비스는 Google Compute Engine `e2-micro` VM 1대에서 돈다([design.md](design.md) 2·4·8절). 설치 파일은 [deploy/](../deploy/)다.

> **확인 안 됨:** 따로 적은 것을 빼고, 아래 절차는 실제 VM, Google Cloud, Cloudflare 계정에서 실행해 보지 않았다. 다르면 issue에 적고 이 문서를 고친다.

`PROJECT_ID`, `BILLING_ACCOUNT_ID`, `BUCKET`, `DOMAIN`은 Owner의 값으로 바꿔 넣는다. 도메인과 비밀값은 repo에 적지 않는다.

## 첫 배포 (Owner)

1~5단계는 [Cloud Shell](https://shell.cloud.google.com/)에서 실행한다.

### 1. 프로젝트

이 서비스만 쓰는 **전용 프로젝트**를 만든다. 아래 방화벽 규칙 삭제는 같은 네트워크의 다른 VM에도 영향을 준다.

```bash
gcloud projects create PROJECT_ID
gcloud billing accounts list   # 결제 계정 ID 확인
gcloud billing projects link PROJECT_ID --billing-account=BILLING_ACCOUNT_ID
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

설치 스크립트는 root로 돈다. 실행 전에 내용을 확인한다. 다시 실행해도 된다. 설치한 뒤 아래 "로그 보관 기간"을 설정한다.

### 8. 확인

첫 배포는 5분 안에 시작하고, 작은 VM이라 오래 걸릴 수 있다.

| 확인 | 명령 (VM) | 기대 결과 |
|---|---|---|
| 배포 | `journalctl -u spt-deploy -e` | `deploy status=ok sha=…` |
| HTTPS | `curl https://DOMAIN/api/ping` | `{"status":"ok"}`. 브라우저에서 화면이 뜨고 콘솔에 CSP 오류가 없다 |
| 화면 경로 | `curl https://DOMAIN/`, 브라우저로 `/posts` `/feeds` `/settings` `/login` 직접 열기 | `/` 원본 HTML에 소개 본문이 있고, 나머지는 앱이 뜨며 CSP 오류가 없다 |
| 주기 작업 | `journalctl -u spt-job -e` | `job status=ok …` |
| 상태 확인 | `curl -i https://DOMAIN/health` | `200`, 본문 `ok` |
| 메타데이터 차단 | `sudo -u spt-app curl -m 5 http://169.254.169.254/` (`spt-build`도) | 연결 실패 |
| 백업 | `sudo systemctl start spt-backup && journalctl -u spt-backup -e` | `backup status=ok object=…` |
| 버킷 (Cloud Shell) | `gcloud storage ls gs://BUCKET` | 위 객체가 있다 |
| 백업 확인 | `curl -i https://DOMAIN/api/health/backup` (위 백업 뒤) | `200`, 본문 `ok` |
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

   `AUTH_SECRET`을 바꾸면 보낸 코드는 못 쓰고 발송 제한 계산이 처음부터 시작한다. 로그인한 세션은 유지된다. 기기에 저장한 Reader 글은 다음 접속 때 지워진다(계정을 구분하는 값이 바뀐다).

4. **초대:** 처음 한 번은 VM에서 DB를 열어 Owner 자신의 주소를 소문자로 넣는다(그래야 첫 로그인이 된다). 그다음부터는 설정 화면의 "초대"를 쓴다. 이 목록을 보려면 `app.env`에 `OWNER_EMAIL=내 로그인 주소`를 넣고 `sudo systemctl restart spt-api`를 실행한다(예전에 설치한 VM의 파일에는 이 줄이 없으니 직접 더한다). 초대 메일은 가지 않으므로 서비스 주소는 직접 알려준다. 주소는 repo·issue에 적지 않는다.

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

## 사용 통계: Google Tag Manager (Owner)

`app.env`에 `GTM_ID=GTM-…`(따옴표 없이)가 있으면 화면이 동의 배너를 띄우고, 동의한 사람에게만 GTM을 로드한다. 값이 없거나 형식이 다르면 아무것도 하지 않는다. 값은 repo·issue에 적지 않는다. 아래 GTM·GA4 화면 절차는 **확인 안 됨**이다.

1. 컨테이너 권한은 Owner만 두고 2단계 인증을 켠다. 컨테이너를 고칠 수 있으면 로그인한 화면에서 스크립트를 실행할 수 있다.
2. GA4 속성 → 데이터 스트림: **향상된 측정을 전부 끈다.** 켜 두면 이탈 클릭(글 주소와 제목), 양식 입력, 화면 이동이 자동으로 수집된다.
3. GA4 관리: Google 신호 데이터와 사용자 제공 데이터 수집을 끄고, 데이터 보관 기간을 정한다(개인정보 안내는 "최대 14개월").
4. GTM 변수: 데이터 영역 변수 `page_location`, `item_type`, `state`.
5. GTM의 Google 태그(트리거: Initialization - All Pages): 구성 매개변수 `send_page_view` = `false`, `page_location` = `{{page_location 변수}}`, `page_referrer` = 빈 값. 이벤트 설정에도 같은 `page_location`을 넣어 모든 이벤트가 쿼리 없는 주소를 보내게 한다.
6. GTM의 GA4 이벤트 태그: 맞춤 이벤트 트리거(정규식 `^(page_view|login|feed_subscribe|feed_unsubscribe|item_open|item_save|item_unsave|url_save|notify_toggle|webhook_save|webhook_remove|reader_save|reader_open)$`), 이벤트 이름 `{{Event}}`, 매개변수 `page_location`, `item_type`, `state`. 클릭·양식 트리거, Custom HTML, Custom JavaScript 변수는 쓰지 않는다(뒤의 둘은 CSP에 막힌다). 게시한다.
7. VM에 ID를 넣고 API만 다시 시작한다. 화면을 다시 빌드할 필요가 없다.

   ```bash
   sudo nano /etc/spt/app.env          # GTM_ID=GTM-…
   sudo systemctl restart spt-api
   curl https://DOMAIN/api/config      # {"gtm_id":"GTM-…"}
   ```

8. 주소 뒤에 `/posts?test=1`을 붙여 열고, 동의 전에는 `googletagmanager.com` 요청이 없고, 동의 뒤에는 보내는 주소에 쿼리, 글 주소, 제목이 없는지 개발자 도구로 확인한다. GTM 미리보기 모드는 CSP에 일부가 막힐 수 있다.

끄려면 `GTM_ID=`로 비우고 다시 시작한다(이미 열려 있는 화면은 새로 열 때까지 유지된다).

## 아이폰 단축어 공유 링크 (Owner, 선택)

설정 화면에 "단축어 추가" 링크를 보이려면 Owner가 아이폰에서 단축어를 한 번 만들어 공유하고, 그 링크를 VM에 넣는다. 없으면 화면은 직접 만드는 안내만 보인다. 링크, 도메인, 열쇠는 repo·issue에 적지 않는다.

아래는 2027-01-02에 Owner의 아이폰(영어)에서 만들어 다른 사람처럼 설치해 담기까지 확인한 절차다. 다른 iOS 버전의 메뉴 이름은 확인하지 않았다.

1. 설정 화면에서 열쇠를 만들어 복사하고, "직접 만들기 안내"(링크가 없을 때는 "단축어 설치 안내")의 "주소 복사"로 주소를 복사한다.
2. Shortcuts에서 새 단축어를 만들고 ⓘ(Details) → **Show in Share Sheet**를 켠다. 받는 종류는 URLs, Safari web pages, Text.
3. 동작을 차례로 넣는다.

   | 동작 | 설정 |
   |---|---|
   | Text | **비워 둔다** (열쇠 자리) |
   | Get URLs from Input | Shortcut Input |
   | Get Contents of URL | URL 칸에 **주소를 붙여 넣는다**(변수가 아니다). (›)를 눌러 Method `POST`, Header `Authorization` = `Bearer`, 빈칸 하나, 변수 Text. Request Body `JSON`, Text 필드 `url` = 변수 URLs |
   | Get Dictionary Value | `message`를 직접 입력, 대상은 Contents of URL |
   | Show Notification | Dictionary Value |

4. **시험한다.** Text 칸에 열쇠를 붙여 넣고 Safari에서 공유해 본다. 알림이 뜨고 "링크" 화면에 보여야 한다.
5. **Text 칸의 열쇠를 지운다.**
6. ⓘ → **Import Questions** → Add Question에서 **Text 동작**의 항목을 고른다(URL 항목이 아니다). 질문은 열쇠를 붙여 넣으라는 말, Default Answer는 비운다.
7. Text 칸과 Default Answer가 빈 것을 다시 확인하고 공유 → **Copy iCloud Link**. 남아 있으면 링크를 받은 사람이 내 열쇠를 갖게 된다. 링크는 `https://www.icloud.com/shortcuts/…` 모양이고, 받은 사람은 서비스 주소를 알 수 있다.
8. VM에 넣고 API만 다시 시작한다. 화면을 다시 빌드하거나 배포할 필요가 없다(API가 시작할 때 읽는다).

   ```bash
   sudo nano /etc/spt/app.env          # SHORTCUT_URL=https://www.icloud.com/shortcuts/…  (따옴표 없이)
   sudo systemctl restart spt-api
   ```

9. 원본 단축어는 이름을 바꾸고 Show in Share Sheet를 끈다(고칠 때 쓴다).
10. 설정 화면에서 **새 열쇠**를 만들어 복사하고(4의 열쇠는 폐기된다) "단축어 추가"를 눌러 설치한다. 같은 이름이 있다고 하면 **Keep Both**. 질문에 열쇠를 붙여 넣고 공유 메뉴에서 담기는지 확인한다.

자주 막히는 곳:

| 증상 | 원인과 조치 |
|---|---|
| "couldn't convert from Rich Text to Dictionary" | URL 칸에 주소가 아니라 변수 URLs가 있어 공유한 웹페이지를 받아 온 것이다. 주소를 붙여 넣는다 |
| 설치할 때 열쇠를 묻지 않는다 | 링크는 만든 때의 상태만 담는다. Import Questions를 넣고 링크를 새로 만든다 |
| 설치했더니 URL 칸에 열쇠가 들어 있다 | 질문이 URL 항목에 걸렸다. Text 동작으로 바꾸고 링크를 새로 만든다. 그 열쇠가 남에게 보였으면 폐기한다 |
| "Can't Be Opened … failed to verify" | 원인은 확인 안 됨. 몇 분 뒤 다시 누르니 설치됐다 |
| "단축어 추가"가 안 보인다 | `SHORTCUT_URL`의 모양이 다르면 API가 무시한다. 값과 재시작을 확인한다 |

단축어를 고치면 다시 공유해 새 링크를 넣는다. 끄려면 `SHORTCUT_URL=`로 비우고 다시 시작한다.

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

전송 결과는 `journalctl -u spt-job`의 `job status=ok …` 줄에 `sent=…`(보낸 메시지 수), `delivery_error=…`(`http_429`, `http_404`, `timeout` 등)로 남는다. 새 링크를 읽었으면 `links=…`(개수), 결과를 저장하지 못했으면 `link_error=failed`가 붙는다. 날짜 알림은 `reminders=…`(보낸 메시지 수), `reminder_error=…`로 남는다. 주소는 남기지 않는다.

보관 정리는 같은 작업이 하루 한 번 한다([design.md](design.md) 6절). 지우거나 비운 것이 있으면 같은 줄에 `blanked=…`(비운 글 수), `purged=…`(지운 행 수)가, 실패하면 `cleanup_error=failed`가 붙는다. **되돌릴 수 없다.** 필요하면 백업(최대 30일)에서만 꺼낼 수 있다.

## 초대 전 점검 (Owner)

Owner 2주 사용 뒤, 다른 사람을 초대하기 전에 한 번 확인한다(issue #29, prd.md 3절).

**전송 지연:** VM에서 실행한다. 최근 14일에 보낸 피드 글 중 서버가 받은 뒤 5분 안에 보낸 비율(목표 90% 이상)과 90번째 백분위수(분), 전송 실패 건수(전체 기간, 링크 포함)가 나온다. 비율에서는 첫 수집분, 구독 직후의 최근 글, 링크를 뺀다. 다시 켠 피드는 켠 뒤의 글만 센다. 해지한 구독의 글은 빠진다. 피드를 30분마다 확인하는지는 이 SQL로 알 수 없다(수집이 멈추면 외부 감시가 알린다).

```bash
sudo -u spt-app sqlite3 -readonly /var/lib/spt/app.db <<'SQL'
WITH d AS (
  SELECT (dv.sent_at - i.created_at) / 60.0 AS minutes
  FROM deliveries dv
  JOIN items i ON i.id = dv.item_id
  JOIN feeds f ON f.id = i.feed_id
  JOIN subscriptions s ON s.user_id = dv.user_id AND s.feed_id = i.feed_id
  WHERE dv.status = 'sent'
    AND i.created_at > f.initialized_at + 60
    AND i.created_at > s.created_at + 60
    AND dv.sent_at >= unixepoch() - 14 * 86400
)
SELECT count(*) AS sent,
  round(100.0 * sum(minutes <= 5) / count(*), 1) AS within_5_percent,
  round((SELECT minutes FROM d ORDER BY minutes
         LIMIT 1 OFFSET (SELECT (count(*) * 9 + 9) / 10 - 1 FROM d)), 1) AS p90_minutes
FROM d;
SELECT count(*) AS failed FROM deliveries WHERE status = 'failed';
SQL
```

## 로그 보관 기간 (Owner)

서버 로그는 systemd journal에 쌓인다. 앱 로그에는 주소를 남기지 않고 접근 로그도 끄지만, Caddy의 오류 로그에는 접속 IP가 들어갈 수 있다(`Authorization`·`Cookie` 값은 Caddy가 기본으로 가린다. `log_credentials`를 켜지 않는다). journal의 기본 설정은 용량만 제한하므로, 화면 안내("최대 30일")에 맞게 VM에서 한 번 설정한다. `install.sh`는 이 설정을 하지 않으며, VM을 새로 만들면 다시 한다. 이 절차는 실제 VM에서 **확인 안 됨**이다.

```bash
sudo mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nMaxRetentionSec=29day\nMaxFileSec=1day\nForwardToSyslog=no\n' |
  sudo tee /etc/systemd/journald.conf.d/spt.conf
sudo systemctl restart systemd-journald
sudo journalctl --rotate --vacuum-time=29d
ls /var/log/syslog /var/log/auth.log 2>/dev/null
```

마지막 명령에 파일이 나오면 rsyslog가 따로 로그를 쌓는 것이다. `sudo apt-get purge -y rsyslog` 뒤에 그 파일들(`/var/log/syslog*`, `/var/log/auth.log*`)을 지운다.

## 외부 감시 (Owner)

`GET /health`는 로그인 없이, 마지막 수집 작업이 끝까지 돈 지 1시간 이내면 `200`과 본문 `ok`, 아니면 `503`과 `stale`을 돌려준다(DB를 읽지 못해도 `503`). 첫 배포 직후 작업이 한 번 돌기 전에도 `503`이다. 개별 피드 수집 실패, Discord 전송 실패, 백업 실패는 여기에 드러나지 않는다.

`GET /api/health/backup`은 마지막 백업 업로드 성공이 36시간 이내면 `200`과 `ok`, 아니면 `503`과 `stale`을 돌려준다(DB를 읽지 못해도 `503`). 백업은 하루 한 번이므로 한 번 거르면 알림이 온다. 시각은 `deploy/`의 백업 코드가 기록하므로, **"`deploy/` 변경 반영"을 하고 백업이 한 번 성공하기 전까지는 `503`이다.** 앱은 머지하면 자동 배포되지만 백업 코드는 그렇지 않다.

예: [UptimeRobot](https://uptimerobot.com/) 무료 플랜(2026-12 검색 기준: monitor 50개, 5분 간격, 메일 알림. 가입할 때 [약관](https://uptimerobot.com/terms/)과 요금표를 다시 확인한다).

1. 가입하고 메일 주소를 인증한다. 알림 받을 주소가 alert contact에 있는지 확인한다.
2. monitor 추가 → 종류 **Keyword**, URL `https://DOMAIN/health`, 키워드 `ok`, "키워드가 **없으면** 알림", 간격 5분, 알림 연락처 선택. 무료 플랜에서 Keyword를 고를 수 없으면 HTTP(s) 종류로 만든다(`503`이면 알림).
3. 백업 감시: 먼저 `deploy status=ok`를 확인하고(앱 배포 전이면 `404`다) VM에서 `curl -i https://DOMAIN/api/health/backup`이 `200`인지 확인하고, URL만 바꿔 같은 설정의 monitor를 하나 더 만든다. 이름으로 수집 알림과 구분한다. 무료 플랜의 uptime monitor가 1개뿐인 서비스(예: Sentry)에서는 둘 다 감시할 수 없다.
4. 알림 시험: VM에서 `sudo systemctl stop spt-api`를 실행하고 알림 메일을 확인한 뒤 `sudo systemctl start spt-api`를 실행한다.

`stale` 알림까지 시험하려면 `sudo systemctl stop spt-job.timer`를 1시간 넘게 둔 뒤 다시 `start`한다. 백업 `stale` 알림은 기록한 시각을 지워 시험하고, 바로 백업을 다시 돌려 되살린다.

```bash
sudo -u spt-app sqlite3 /var/lib/spt/app.db "DELETE FROM app_state WHERE key = 'last_backup_at';"
# 알림 메일을 확인한 뒤
sudo systemctl start spt-backup
```

## 장애 대응

| 증상 | 확인 (VM) | 조치 |
|---|---|---|
| 접속 자체가 안 됨 | 콘솔의 VM 상태, `systemctl status caddy`, DNS `A` 레코드 | VM을 시작하거나 `sudo systemctl restart caddy` |
| `502` | `journalctl -u spt-api -e` | `sudo systemctl restart spt-api`. 직전 배포 뒤라면 "롤백" |
| `/health`가 `stale` | `systemctl list-timers 'spt-*'`, `journalctl -u spt-job -e`, `df -h /` | 타이머가 없으면 `sudo systemctl start spt-job.timer`. 직전 배포 뒤라면 "롤백" |
| 배포가 안 됨 | `journalctl -u spt-deploy -e` | "배포 동작" |
| 백업 실패, `/api/health/backup`이 `stale` | `systemctl list-timers 'spt-*'`, `journalctl -u spt-backup -e` | 버킷 이름과 권한을 확인하고 `sudo systemctl start spt-backup`. 로그가 `ok`인데 `stale`이면 "`deploy/` 변경 반영". `reason=OperationalError`면 업로드 뒤 시각 기록이 DB 잠금에 걸렸을 수 있으니 버킷에 객체가 있는지 보고 다시 실행 |
| DB 손상 | `sudo -u spt-app sqlite3 /var/lib/spt/app.db 'PRAGMA integrity_check'` | "복구" |

`/api/health/backup`은 VM이 업로드에 성공했다는 것만 알려 준다. 가끔 `gcloud storage ls gs://BUCKET`으로 최근 객체가 있는지 본다.

## secret 목록과 교체

모두 VM의 `/etc/spt/secrets.env`에 있고 VM 밖에도 보관한다. 고친 뒤 `sudo systemctl restart spt-api`를 실행한다(작업은 실행할 때마다 새로 읽는다). GitHub에는 secret을 두지 않고, 백업 업로드는 VM 서비스 계정을 써서 키 파일이 없다.

| 이름 | 교체 방법 | 영향 |
|---|---|---|
| `AUTH_SECRET` | `openssl rand -hex 32` | 보낸 코드 무효, 발송 제한 계산 초기화. 세션 유지. 기기의 Reader 글은 다음 접속 때 삭제 |
| `RESEND_API_KEY` | Resend에서 새 키 → 교체 → 이전 키 삭제 | 교체 전에 지우면 메일 발송 실패 |
| `TURNSTILE_SECRET_KEY` | Cloudflare Turnstile 위젯에서 교체(rotate) | 반영 전까지 코드 요청이 실패할 수 있다 |
| `WEBHOOK_KEY` | `openssl rand -hex 32` (유출됐을 때만) | 저장한 webhook을 모두 다시 저장해야 한다 |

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

## service worker 해제

앱의 service worker(`frontend/src/service-worker/`)는 브라우저에 남는다. **service worker가 없는 릴리스로 되돌리면 옛 SW가 계속 동작한다.** 이때 `/service-worker.js`는 파일이 없어 앱 화면(HTML)이 나가므로 브라우저는 갱신에 실패하고 옛 것을 지키며, 오프라인이거나 3초 안에 응답이 없으면 옛 화면을 보여준다. SW 자체에 문제가 있을 때도 아래로 지운다.

`main`에 PR로 반영한다(머지하면 자동 배포된다. "롤백" 명령만으로는 해제되지 않는다).

1. 앱의 SW를 빌드에서 뺀다. 이미 없으면 건너뛴다. 남기면 2의 파일과 같은 이름이 된다.

   ```bash
   git rm -r frontend/src/service-worker frontend/src/lib/offline.ts frontend/src/lib/offline.test.ts
   ```

   `frontend/package.json`의 `check`에서 `&& tsc -p src/service-worker`를 지운다.

2. 해제용 SW를 같은 주소에 둔다. `frontend/pwa/kill-switch-sw.js`가 없는 커밋이면 `git log --all -- frontend/pwa/kill-switch-sw.js`에서 꺼낸다.

   ```bash
   cp frontend/pwa/kill-switch-sw.js frontend/static/service-worker.js
   ```

배포 뒤 사용자가 앱을 열면 브라우저가 새 파일을 받아 바로 적용하고, 캐시를 모두 지운 뒤 등록을 없앤다. 열려 있던 화면은 다시 불러올 때부터 SW 없이 동작한다. 한동안 열지 않은 기기를 위해 **이 파일은 SW를 다시 넣을 때까지 지우지 않는다.** SW를 다시 넣을 때는 `static/service-worker.js`를 지우고 1의 변경을 되돌린다.

## `deploy/` 변경 반영

`deploy/`의 파일(설치 스크립트, unit, Caddyfile, 배포·백업 코드)은 **자동으로 반영되지 않는다.** `main`의 코드가 root 권한을 얻지 못하게 하기 위해서다. 바뀐 내용을 확인한 뒤 다시 설치한다.

```bash
sudo git -C /root/spt-src pull
sudo git -C /root/spt-src log -p ORIG_HEAD..HEAD -- deploy
sudo bash /root/spt-src/deploy/install.sh
```

응답 헤더 `X-Robots-Tag: noindex`(검색에 노출하지 않음, 공개 때 소개 페이지만 푼다)는 `curl -sI https://DOMAIN/`로 확인한다.

`Strict-Transport-Security: max-age=604800`(브라우저가 일주일 동안 이 주소에 HTTPS로만 접속)도 같은 명령으로 확인한다. 이 헤더가 있는 동안 브라우저는 인증서 오류를 건너뛸 수 없으므로, 문제가 없으면 나중에 `max-age`를 늘린다(예: 1년 `31536000`). 되돌릴 때는 줄을 지우지 말고 `max-age=0`으로 바꿔 반영한다. 이미 받은 브라우저는 다시 접속해 0을 받아야 풀리고, 그 전에는 남은 기간 동안 유지된다.

백업 코드(`backup.py`)가 바뀌었으면 다음 예약 시각을 기다리지 말고 `sudo systemctl start spt-backup`을 실행하고 `journalctl -u spt-backup -e`에서 `backup status=ok`를 확인한다.

Node와 uv의 버전·체크섬은 `install.sh`에 고정되어 있고 자동 업데이트되지 않는다. 보안 릴리스가 나오면 값을 바꾸는 PR을 올리고 위처럼 다시 설치한다. Python 패치 버전도 자동으로 오르지 않는다. Debian과 Caddy 패키지는 `unattended-upgrades`가 올리고 필요하면 04:00(KST)에 재부팅한다.

## 복구

VM은 백업을 읽을 수 없으므로 Owner가 내려받는다. 2026-12-30에 Owner가 실제 VM과 백업으로 1~4단계를 한 번 시험했다(시험 계정을 만들고 백업한 뒤 삭제하고 복구: 삭제한 계정은 되살아나지 않았고, `/health`, 새 백업, 로그인, 데이터가 정상이었다). 새 VM, 손상된 DB, 삭제 목록을 잃은 경우는 **확인 안 됨**이다.

복구하면 백업 뒤의 변경이 사라진다(최대 하루치). 그대로 두면 생기는 문제와 아래 절차가 하는 일:

- 백업 뒤에 삭제한 계정이 되살아난다 → 다시 삭제한다.
- ID 카운터(`sqlite_sequence`)도 되돌아가 계정·피드·글 ID가 다시 쓰일 수 있다. 다시 쓰인 계정 ID가 `deleted_accounts`에 있으면 다음 복구 때 새 계정이 지워진다 → 카운터를 복구 전 값으로 올린다.
- 로그아웃한 세션이 되살아난다 → 세션을 모두 지운다(모두 다시 로그인).
- 폐기한 단축어 열쇠가 되살아난다 → 열쇠를 모두 지운다(설정에서 다시 만들어 단축어에 넣는다).
- 백업 뒤에 보낸 글(그날 보낸 날짜 알림 포함. 지난 날짜의 알림은 "지남"이 되고 보내지 않는다)이 Discord로 한 번 더 갈 수 있다. 백업 뒤에 고친 메모와 알림 날짜는 사라지거나 되돌아온다. 백업 뒤에 뺀 초대는 다시 생겨 그 주소가 가입할 수 있다. 복구 뒤 설정의 "초대" 목록을 보고 다시 뺀다(그사이 가입했으면 빼기로 막을 수 없다).

1. Cloud Shell(VM 안에서 실행하면 VM 서비스 계정이라 `403`이 난다. `exit`로 나온다):

   ```bash
   gcloud storage ls gs://BUCKET
   gcloud storage cp gs://BUCKET/app-시각.db.gz .
   gcloud compute scp app-시각.db.gz spt:~ --zone=us-west1-b --tunnel-through-iap
   rm app-시각.db.gz   # Cloud Shell에 사본을 남기지 않는다
   ```

2. VM: 서비스를 멈추고, 지금 DB가 읽히면 삭제한 계정 목록과 ID 카운터를 **복구 전에** 내보낸다.

   ```bash
   sudo systemctl stop spt-deploy.timer spt-job.timer spt-backup.timer spt-deploy spt-job spt-api
   sudo -u spt-app sqlite3 -bail /var/lib/spt/app.db "
     SELECT printf('INSERT OR IGNORE INTO deleted_accounts VALUES (%d, %d);', user_id, deleted_at) FROM deleted_accounts;
     SELECT printf('INSERT INTO sqlite_sequence (name, seq) SELECT %Q, 0 WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = %Q);', name, name) FROM sqlite_sequence;
     SELECT printf('UPDATE sqlite_sequence SET seq = max(seq, %d) WHERE name = %Q;', seq, name) FROM sqlite_sequence;
   " > deleted.sql
   ```

   **새 VM이면**(빈 DB라 위 명령이 성공해도 쓸모가 없다) 또는 명령이 실패하면(DB 손상) `deleted.sql`을 아래로 만든다. 카운터를 넉넉히 건너뛰어 ID 재사용을 막는다. 새 VM은 `deploy status=ok`가 나온 뒤(마이그레이션에 필요하다) 위의 `systemctl stop`부터 한다.

   ```bash
   cat > deleted.sql <<'SQL'
   INSERT INTO sqlite_sequence (name, seq) SELECT 'users', 0 WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'users');
   INSERT INTO sqlite_sequence (name, seq) SELECT 'feeds', 0 WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'feeds');
   INSERT INTO sqlite_sequence (name, seq) SELECT 'items', 0 WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'items');
   UPDATE sqlite_sequence SET seq = seq + 1000000 WHERE name IN ('users', 'feeds', 'items');
   SQL
   ```

3. 백업을 확인한 뒤 바꿔 넣고 마이그레이션을 적용한다. 지금 DB는 지우지 않고 옮겨 둔다. 괄호 전체를 붙여 넣는다. 중간에 실패하면 거기서 멈추고 마지막 `3단계 ok`가 나오지 않는다. 그러면 4단계로 가지 않는다.

   ```bash
   (
     set -eo pipefail
     gunzip -kf app-시각.db.gz
     [ "$(sqlite3 app-시각.db 'PRAGMA integrity_check;')" = ok ]
     echo "백업의 계정 수: $(sqlite3 app-시각.db 'SELECT count(*) FROM users;')"
     old=/var/lib/spt-restore-old/$(date +%Y%m%dT%H%M%S)
     sudo install -d -m 0700 "$old"
     sudo find /var/lib/spt -maxdepth 1 -name 'app.db*' -exec mv -t "$old" {} +
     sudo install -m 0660 -o spt-app -g spt-db app-시각.db /var/lib/spt/app.db
     sudo -u spt-app env DATABASE_PATH=/var/lib/spt/app.db /opt/spt/current/backend/.venv/bin/python -B /opt/spt/current/backend/src/migrate.py
     echo '3단계 ok'
   )
   ```

4. 삭제했던 계정을 다시 삭제하고 서비스를 시작한다. 여기서도 SQL이 실패하면 서비스는 시작되지 않고 `deleted.sql`이 남는다.

   ```bash
   (
     set -eo pipefail
     test -f deleted.sql
     { echo 'PRAGMA foreign_keys = ON;'; echo 'PRAGMA secure_delete = ON;'; echo 'BEGIN;'; cat deleted.sql
       echo 'DELETE FROM invites WHERE email IN (SELECT email FROM users WHERE id IN (SELECT user_id FROM deleted_accounts));'
       echo 'DELETE FROM users WHERE id IN (SELECT user_id FROM deleted_accounts);'
       echo 'DELETE FROM feeds WHERE NOT EXISTS (SELECT 1 FROM subscriptions WHERE feed_id = feeds.id);'
       echo 'DELETE FROM sessions;'
       echo 'DELETE FROM save_keys;'
       echo 'COMMIT;'
     } | sudo -u spt-app sqlite3 -bail /var/lib/spt/app.db
     sudo systemctl start spt-api spt-job.timer spt-backup.timer spt-deploy.timer
     rm app-시각.db app-시각.db.gz deleted.sql
     echo '4단계 ok'
   )
   ```

   작업이 한 번 돈 뒤 `curl https://DOMAIN/health`가 `ok`인지 확인한다. 복구한 DB의 백업 시각은 예전 값이므로 `sudo systemctl start spt-backup`을 실행하고 `curl https://DOMAIN/api/health/backup`도 확인한다. 로그인과 데이터까지 확인했으면 옮겨 둔 이전 DB를 지운다(`sudo rm -rf /var/lib/spt-restore-old`). 개인정보 안내에 맞게 30일 안에 지운다.

**삭제 목록을 잃은 경우:** 백업 뒤에 삭제한 계정은 알 수 있는 주소를 직접 지운다(`sudo -u spt-app sqlite3 /var/lib/spt/app.db`).

```sql
PRAGMA foreign_keys = ON;
DELETE FROM invites WHERE email = lower(trim('주소'));
DELETE FROM users WHERE email = lower(trim('주소'));
DELETE FROM feeds WHERE NOT EXISTS (SELECT 1 FROM subscriptions WHERE feed_id = feeds.id);
```

계정 삭제(`DELETE /api/me`)는 삭제와 같은 트랜잭션에서 `deleted_accounts`에 `user_id`와 시각을 남긴다. "백업 → 계정 삭제 → 목록 내보내기 → 복구 → 재삭제"는 두 사용자를 둔 임시 DB에서 2단계의 내보내기 SQL과 4단계의 SQL을 로컬로 실행해 확인했다(세션을 빼고 모든 표가 삭제 직후와 같았다). 실제 VM과 백업의 2026-12-30 시험에서는 삭제한 계정이 되살아나지 않는 것을 확인했다(표 전체는 비교하지 않았다).

VM을 잃었으면 첫 배포 4·7단계와 "로그 보관 기간"으로 새로 만든 뒤 위를 따른다. secret 파일(`/etc/spt/secrets.env`)은 VM 밖에도 따로 보관한다("secret 목록과 교체").

## 보관 기간

| 대상 | 기간 | 근거 |
|---|---|---|
| 피드 글의 제목·요약·URL | 저장 90일 뒤(구독자가 모두 읽음), 그 밖에는 180일 뒤 비움 | 주기 작업의 보관 정리([design.md](design.md) 6절) |
| 로그인 코드, 횟수 기록 / 만료 세션 / `deleted_accounts` | 24시간 / 만료 / 60일 뒤 하루 한 번 삭제 | 위와 같음 |
| 백업(버킷) | 29일 뒤 삭제(처리 지연 포함 최대 30일) | "백업 버킷"의 수명 주기 규칙, soft delete 끔 |
| 배포 전 DB 사본 | 최대 29일 | `deploy/lib/deploy.py`의 `DB_COPY_MAX_AGE` (배포 타이머가 켜져 있을 때) |
| 복구 때 옮겨 둔 DB(`/var/lib/spt-restore-old`) | 복구를 확인한 뒤 직접 삭제(최대 30일) | "복구" 4단계 |
| 서버 로그 | 최대 30일 | "로그 보관 기간"의 VM 설정 (설정하지 않으면 기간 제한 없음) |

버킷 설정은 `gcloud storage buckets describe gs://BUCKET`으로 확인한다. Resend, Cloudflare 등 외부 서비스가 남기는 로그는 각 서비스의 정책을 따른다.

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
| `OWNER_EMAIL` | 없음 | 이 주소로 로그인한 계정에만 초대 목록이 보인다. 없으면 아무에게도 안 보인다 |
| `SHORTCUT_URL` | 없음 | 만들어 둔 아이폰 단축어의 iCloud 공유 링크(`https://www.icloud.com/shortcuts/…`만). 없거나 모양이 다르면 화면에 링크가 없다 |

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
