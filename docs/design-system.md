# 디자인 시스템 (1차)

[user flow](user-flow.md)의 4개 화면에 필요한 만큼만 정한다. 색(Slate Blue)과 글꼴, 언어는 Owner가 정했고, 나머지 모양은 제안이다.

## 0. 컨셉: 미니멀한 촘촘한 받은함

새 글 알림은 Discord로 받으므로, 웹은 **밀린 글을 빠르게 훑고 고르는 곳**이다. 글자와 여백만으로 구조를 만들고 나머지는 덜어낸다.

- 한 화면에 많이: 휴대폰(높이 720px)에서 글 6개 안팎(제목이 한 줄일 때).
- 구분선, 회색 띠, 카드, 그림자를 쓰지 않는다. 여백과 작은 날짜 글자(오늘 / 어제 / 이전)로 나눈다. 그림자는 대화상자에만 쓴다.
- 강조색은 누를 수 있는 주요 동작에만 쓴다. 줄 안의 아이콘은 보조 글자색이다.
- 입력창은 필요할 때만 연다(`+`).

## 1. 원칙

- **읽기 우선:** 장식보다 제목과 글 목록이 잘 보여야 한다.
- **기본 컴포넌트 우선:** shadcn-svelte를 그대로 쓰고, 색과 간격 값만 바꾼다. 네이티브 HTML로 되는 것은 새로 만들지 않는다. (테마와 아이콘에 필요한 수정은 예외)
- **외부 요청 없음:** 외부 아이콘과 CDN을 쓰지 않는다. 글꼴은 직접 제공한다. (Turnstile은 예외)
- 참고: modern-web-guidance의 `dark-mode`, `color`, `forms`, `accessibility`, `navbar`, `responsive-design`, `form-factor-adaptation`, `respect-os-text-scale`. 구현할 때 다시 읽는다.

## 2. 색

밝은 화면과 어두운 화면은 OS 설정을 따른다(전환 버튼 없음). shadcn-svelte는 `.dark` 클래스를 기준으로 하므로, Tailwind의 `dark` variant를 OS 설정 기준으로 다시 정의하고 어두운 값도 `@media (prefers-color-scheme: dark)`에 둔다.

```css
@custom-variant dark (@media (prefers-color-scheme: dark));
```

위험 버튼의 고정 `text-white`는 `text-destructive-foreground`로 바꾸고, `dark:bg-destructive/*`(반투명 배경)는 제거한다. `<meta name="color-scheme" content="light dark">`와 `:root { color-scheme: light dark; }`를 둔다. shadcn-svelte의 CSS 변수에 아래 값을 넣는다.

| 용도 (shadcn 변수) | 밝음 | 어두움 | 배경 대비 |
|---|---|---|---|
| 배경 `--background` | `#f8f9fb` | `#14181f` | — |
| 글자 `--foreground` | `#1c2330` | `#e5e9f0` | 15.0 / 14.6 |
| 보조 글자 `--muted-foreground` | `#505a6b` | `#a2abba` | 6.6 / 7.7 |
| 강조 `--primary` | `#3d5a80` | `#98b4d4` | 6.7 / 8.3 |
| 강조 위 글자 `--primary-foreground` | `#ffffff` | `#12233a` | 강조색 대비 7.1 / 7.4 |
| 위험 `--destructive` | `#b91c1c` | `#f87171` | 6.1 / 6.4 |
| 위험 위 글자 `--destructive-foreground` | `#ffffff` | `#450a0a` | 위험색 대비 6.5 / 5.8 |
| 경고 | `#8a4b08` | `#fbbf24` | 6.5 / 10.7 |
| 입력 테두리 `--input` | `#737c8c` | `#6b7587` | 4.0 / 3.8 |
| 초점 `--ring` | `#3d5a80` | `#98b4d4` | 6.7 / 8.3 |
| 옅은 면 `--muted`, `--accent`, `--secondary` | `#ebeef3` | `#202733` | — |
| 카드·팝업 `--card`, `--popover` | `#ffffff` | `#1a1f28` | — |
| 구분선 `--border` | `#dce1e8` | `#303847` | 장식용 |

`--card-foreground`, `--popover-foreground`, `--accent-foreground`, `--secondary-foreground`는 `--foreground`와 같고, `--muted-foreground`는 위 보조 글자 값이다. 보조 글자는 옅은 면 위에서도 6.0 / 6.5이다. 표에 없는 shadcn 기본 색 변수는 남기지 않는다.

- 본문 글자는 4.5:1, 입력 테두리와 아이콘은 3:1 이상을 지킨다.
- 색만으로 상태를 구분하지 않는다. 아이콘이나 글자를 함께 쓴다.

## 3. 글자와 간격

- 글꼴
  - 제목(화면 제목, 글 항목 제목, 대화상자 제목): **IBM Plex Sans KR** 400·600·700 (`@fontsource/ibm-plex-sans-kr`)
  - 그 밖의 모든 텍스트: **SUIT** 가변 글꼴 (`@sun-typeface/suit`)
  - 둘 다 SIL OFL 1.1이다. CDN 없이 빌드에 포함해 같은 출처에서 내려주고, 라이선스 파일을 함께 둔다. `@font-face`를 직접 쓰고(SUIT 패키지 CSS에는 `font-display`가 없다) `font-display: swap`, 대체 글꼴은 `system-ui, sans-serif`.
  - SUIT 가변 woff2는 약 600KB다. 첫 화면이 느리면 이미 나뉘어 있는 `@fontsource/suit`를 검토한다(SUIT는 예약 글꼴 이름이라 직접 서브셋하지 않는다).
- 크기(rem): 본문 1, 보조 0.875, 항목 제목 0.9375(안 읽음 600, 읽음 400), 날짜 묶음 0.8125, 화면 제목 1.25(700). 줄 높이 1.6. 한글은 `word-break: keep-all`.
- 간격: 4px의 배수(4, 8, 12, 16, 24, 32).
- 입력 글자는 1rem 이상(iOS 확대 방지).
- 모서리: `--radius: 0.5rem`. 그림자는 대화상자에만 쓴다.

## 4. 배치

- 한 단, 최대 폭 45rem. 안쪽 여백 20px(오른쪽 아이콘 쪽은 8px).
- 이동 메뉴 `글 · 피드 · Reader · 설정`: **글자만** 쓴다. 좁은 화면은 아래 고정, 넓은 화면(40em 이상)은 위쪽. 현재 화면은 `aria-current="page"`, 굵기와 글자색으로 표시한다.
- 아래 메뉴는 `env(safe-area-inset-bottom)`과 좌우 safe-area만큼 여백을 두고(`viewport-fit=cover`), 가려지지 않게 `scroll-padding-bottom`을 준다. 배경은 화면 배경색으로 채운다. toast는 메뉴 높이만큼 위에 띄운다.
- 동의 배너는 고정하지 않고 화면 흐름 맨 위에 둔다(배경 `--muted`). 두 버튼은 같은 outline 모양이며, 나타날 때 초점을 옮기지 않고 답하면 본문으로 옮긴다.
- 누르는 영역은 터치 기기(`pointer: coarse`) 44×44px 이상, 그 밖에도 24×24px 이상. 글 줄 최소 높이 3.5rem.
- OS 글자 크기를 따른다: `<meta name="text-scale" content="scale">`, `:root`의 `font-size`를 지정하지 않고 `rem`을 쓴다. 높이를 고정하지 않는다. 200% 확대와 320px 폭에서 가로 스크롤이 없어야 한다.
- 컴포넌트의 폭 대응은 container query를 쓴다.

### 화면별 구성

| 화면 | 위에서 아래로 |
|---|---|
| 소개 | 서비스 이름, 한 줄 소개, "로그인" 버튼, 초대 안내, 기능 4개(좁은 화면 한 단, 넓은 화면 두 단 카드), 개인정보 안내, 언어 선택. 이동 메뉴 없음 |
| 로그인 | 제목, 한 줄 소개, 메일 입력, Turnstile, "코드 받기", 초대 안내, 소개 페이지 링크, 개인정보 안내, 언어 선택 |
| 글 목록 | 제목("안 읽음 N" / "전체" / "저장") + `+`(URL 저장)·모두 읽음 아이콘, 필터 + 피드 선택, 날짜별 목록 |
| 피드 | "피드 N / 20" + `+`(피드 추가), "스위치는 Discord 알림입니다", 구독 목록(이름, 상태, Discord 스위치, 해지 아이콘. 멈춘 피드에는 "다시 켜기") |
| Reader 목록 | 제목 + "모두 삭제", 링크 입력(라벨, 입력, "저장")과 넣은 링크 항목(제목, "저장" · "Reader에 담기"), 개수와 크기, 글 목록(제목, 출처·담은 시각, 삭제) |
| Reader 글 | "Reader 목록" 링크, 제목, 출처·"원문 보기"·삭제, 본문 |
| 설정 | Discord 연결, 언어, 사용 통계(켠 서비스만), 계정(로그아웃, 모든 기기에서 로그아웃, 계정 삭제) |

- `+`를 누르면 제목 아래에 입력창과 확인 버튼이 열리고 초점이 입력창으로 간다. `Esc`나 `+`를 다시 누르면 닫고 초점을 `+`로 돌린다. 버튼에 `aria-expanded`를 둔다. 구독과 저장이 모두 없을 때는 열어 두되 자동으로 초점을 주지 않는다. 저장에 성공하면 입력창을 닫고 초점을 `+`로 돌린다. 아이콘 버튼 이름은 "URL 저장" / "피드 추가" / "모두 읽음"이며 같은 문구의 tooltip을 둔다. 시각은 "3시간 전", 어제 이전 글은 "어제" / 날짜로 쓴다. 줄 안 아이콘(해지 포함)은 보조 글자색이다.
- 입력 오류가 있으면 입력창을 닫지 않고 아래에 이유를 보여준다.

## 5. 컴포넌트

| 용도 | shadcn-svelte | 비고 |
|---|---|---|
| 버튼 | Button | 기본(강조), 보조(outline), 위험(destructive) |
| 입력 | Input, Label | 항상 보이는 라벨. placeholder로 대신하지 않는다 |
| 로그인 코드 | Input 하나 | `inputmode="numeric"`, `autocomplete="one-time-code"`. 칸을 6개로 나누지 않는다 |
| 필터 | Tabs | 안 읽음 / 전체 / 저장. 밑줄과 배경 없이 굵기와 글자색 |
| 피드 선택 | 네이티브 `<select>` + Label | 좁은 화면에서는 Tabs 아래 줄 |
| 글 항목 | 날짜별 `<h2>` + 목록(`<ul>`) | 구분선과 카드를 쓰지 않는다 |
| 피드별 알림 | Switch | 보이는 설명은 목록 위 한 줄. 스위치마다 `aria-label`은 "Discord 알림: 피드 이름" |
| 상태 | 글자 | 처리 중, 마지막 확인 시각, 가져오지 못함, 멈춤. 오류는 위험색과 글자를 함께 |
| 확인 | Alert Dialog | 구독 해지, 삭제, 계정 삭제, 모두 읽음 |
| 상단 띠 | Alert | Discord 연결 끊김 |
| 짧은 알림 | Sonner(toast) | 저장 완료 등. 입력 오류는 toast가 아니라 입력창 아래에 쓴다. `mode-watcher` 의존을 빼고 `theme="system"` |
| 불러오는 중 | Skeleton | |

### 글 항목

```text
제목 (링크, 새 탭)                        [○]  [🔖]
출처 · 3시간 전
```

- 안 읽은 글은 600 제목, 읽은 글은 400과 보조 글자색. 점은 두지 않는다.
- 읽음 버튼(`○`)은 읽음 상태 전환이다. 안 읽음은 빈 원(`circle`), 읽음은 `check-circle`로 모양이 다르다(색만으로 구분하지 않는다). `aria-label`은 "읽음으로 표시: 제목" / "안 읽음으로 표시: 제목".
- 읽음 상태는 버튼 이름 외에 화면에 보이지 않는 "안 읽음" 텍스트로도 전달한다.
- 제목은 40em 미만에서 최대 두 줄, 이상에서 한 줄로 줄인다. 200% 확대에서는 자르지 않는다. URL이 제목이면 `overflow-wrap: anywhere`.
- 요약은 최대 세 줄이며 넘치면 말줄임한다. 40em 이상에서는 늘 펼쳐 보이고 펼침 버튼이 없다. 40em 미만에서는 접혀 있고, 출처·시각 줄의 "요약" 버튼(`nav-arrow-down` / `nav-arrow-up`)으로 글마다 펼치고 접는다. 버튼 이름은 "요약: 제목"으로 고정하고 `aria-expanded`만 바꾼다. 누르는 영역은 44px이되 줄 높이는 늘리지 않는다. 버튼은 읽음 상태를 바꾸지 않는다. 요약이 없는 글에는 버튼이 없다.
- 오른쪽 끝 버튼: 피드 글과 피드에서 저장한 글은 어느 필터에서든 저장(`bookmark` / `bookmark-solid`)이며 다시 누르면 바로 풀린다(같은 URL을 직접 저장한 항목이면 확인을 받는다). 직접 저장한 URL만 삭제(`trash`)이며 확인을 받는다.
- 버튼 이름에는 글 제목을 넣는다. 피드의 해지와 Discord 스위치에는 피드 이름을 넣는다. 저장 버튼은 이름을 고정하고 `aria-pressed`만 바꾼다.
- "안 읽음"에서 읽음이 된 글은 필터를 바꾸거나 새로 고칠 때까지 자리에 남고 숫자만 줄어든다.

- "Reader에 담기"는 출처·시각 줄의 글자 버튼(강조색)이다. 상태가 "담는 중", "담김"으로 바뀌어도 같은 버튼이라 초점이 남는다. 담는 중에는 `aria-disabled`, 이름은 "Reader에 담기: 제목"처럼 상태와 제목을 함께 말한다. 실패 이유와 "원문 보기"는 줄 아래 `aria-live` 영역에 쓴다.

### Reader 글

본문은 텍스트만 그린다: 문단, 소제목(`<h2>`), 목록, 인용, 고정폭 글(줄 바꿈). 선택·복사·인쇄를 막고 그 밖의 읽기 방법(화면 낭독기, 키보드)은 그대로 둔다.

## 6. 아이콘

Iconoir를 `@iconify-json/iconoir`로 가져와 빌드에 포함한다(`unplugin-icons`). shadcn-svelte 컴포넌트의 기본 Lucide 아이콘은 Iconoir로 바꾼다.

| 용도 | 이름 |
|---|---|
| 저장 | `bookmark` |
| 추가 / 삭제 / 닫기 | `plus` / `trash` / `xmark` |
| 새 탭 | `open-new-window` |
| 읽음 전환 | `circle` / `check-circle` |
| 요약 펼치기 / 접기 | `nav-arrow-down` / `nav-arrow-up` |
| 모두 읽음 | `double-check` |
| 다시 시도·다시 켜기 | `refresh` |
| 경고 / 안내 | `warning-triangle` / `info-circle` |
| 로그아웃 | `log-out` |

아이콘만 있는 버튼에는 `aria-label`을 붙인다. 장식 아이콘은 `aria-hidden="true"`.

앱 아이콘은 직접 그린 것이다(강조색 바탕에 야자수와 목록 줄). 원본은 `frontend/pwa/icon.svg`, PNG는 `frontend/static/icons/`.

## 7. 상태와 문구

| 상태 | 표시 |
|---|---|
| 불러오는 중 | 목록 모양의 Skeleton, `aria-busy` |
| 처리 중(피드) | "처리 중입니다. 잠시 후 확인해주세요" |
| 비어 있음 | 한 문장 + 다음 행동 버튼 |
| 오류 | 무엇이 안 됐는지 + 할 수 있는 것. 내부 오류 코드는 보여주지 않는다 |

- 한국어 문체는 "~합니다/해주세요"로 통일한다. 영어는 짧은 평서문과 sentence case를 쓴다.
- 결과 알림은 `aria-live="polite"`, 폼 오류는 입력과 `aria-describedby`로 연결한다.

## 8. 다국어 (한국어·영어)

- 화면 문구는 코드에 직접 쓰지 않고 메시지 파일(`ko`, `en`)에 둔다. Paraglide JS를 제안한다. CI에서 두 파일의 키가 같은지 확인한다.
- 처음에는 브라우저 언어를 따른다. 한국어면 `ko`, 그 밖에는 `en`.
- 로그인 화면과 설정에서 `한국어 / English`를 고를 수 있다.
- 날짜와 "3시간 전"은 `Intl`로 표시한다.
- 영어는 문구가 길어진다. 버튼과 메뉴가 360px에서 깨지지 않아야 한다.
- 피드의 제목과 요약은 번역하지 않는다.

## 9. 접근성

- 키보드만으로 모든 기능을 쓸 수 있어야 한다. 초점 표시는 항상 보이고 3:1 이상이어야 한다(컴포넌트의 ring 사용, 색은 `--ring`. `ring-ring/50` 같은 투명도 없이 `ring-ring`).
- `lang`은 현재 언어(`ko`/`en`)로 바꾼다, 화면마다 `<h1>` 하나, 본문 바로가기 링크.
- `prefers-reduced-motion`이면 애니메이션을 끈다.

## 10. 구현 때 확인

- 테마를 적용하려고 인라인 스크립트를 쓰면 CSP 해시가 필요하다. 가능하면 CSS `prefers-color-scheme`만으로 처리한다.
- Turnstile 위젯은 밝기 설정을 `auto`로 둔다.
