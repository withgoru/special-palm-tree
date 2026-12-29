# 디자인 시스템 (1차)

[user flow](user-flow.md)의 4개 화면에 필요한 만큼만 정한다. 색(Slate Blue)과 글꼴, 언어는 Owner가 정했고, 나머지 모양은 제안이다.

## 1. 원칙

- **읽기 우선:** 장식보다 제목과 글 목록이 잘 보여야 한다.
- **기본 컴포넌트 우선:** shadcn-svelte를 그대로 쓰고, 색과 간격 값만 바꾼다. 네이티브 HTML로 되는 것은 새로 만들지 않는다. (테마와 아이콘에 필요한 수정은 예외)
- **외부 요청 없음:** 외부 아이콘과 CDN을 쓰지 않는다. 글꼴은 직접 제공한다. (Turnstile은 예외)
- 참고: modern-web-guidance의 `dark-mode`, `color`, `forms`, `accessibility`, `navbar`.

## 2. 색

밝은 화면과 어두운 화면은 OS 설정을 따른다(전환 버튼 없음). shadcn-svelte는 `.dark` 클래스를 기준으로 하므로, Tailwind의 `dark` variant를 OS 설정 기준으로 다시 정의하고 어두운 값도 `@media (prefers-color-scheme: dark)`에 둔다.

```css
@custom-variant dark (@media (prefers-color-scheme: dark));
```

위험 버튼과 Badge의 고정 `text-white`는 `text-destructive-foreground`로 바꾸고, `dark:bg-destructive/*`(반투명 배경)는 제거한다. `<meta name="color-scheme" content="light dark">`와 `:root { color-scheme: light dark; }`를 둔다. shadcn-svelte의 CSS 변수에 아래 값을 넣는다.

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
- 크기(rem): 본문 1, 보조 0.875, 항목 제목 1.0625(안 읽음 600, 읽음 400), 화면 제목 1.25(700). 줄 높이 1.6. 한글은 `word-break: keep-all`.
- 간격: 4px의 배수(4, 8, 12, 16, 24, 32).
- 모서리: `--radius: 0.5rem`. 그림자는 대화상자에만 쓴다.

## 4. 배치

- 한 단, 최대 폭 45rem, 좌우 여백 16px.
- 위쪽 이동 메뉴 `글 · 피드 · 설정`. 현재 화면은 `aria-current="page"`와 굵은 밑줄로 표시한다. 항목이 3개라 모바일에서도 접지 않는다.
- 360px 폭에서 가로 스크롤이 없어야 한다. 긴 제목과 URL은 줄바꿈한다.
- 누르는 영역은 최소 44×44px(주요 버튼), 작은 아이콘 버튼도 24×24px 이상.

## 5. 컴포넌트

| 용도 | shadcn-svelte | 비고 |
|---|---|---|
| 버튼 | Button | 기본(강조), 보조(outline), 위험(destructive) |
| 입력 | Input, Label | 항상 보이는 라벨. placeholder로 대신하지 않는다 |
| 로그인 코드 | Input 하나 | `inputmode="numeric"`, `autocomplete="one-time-code"`. 칸을 6개로 나누지 않는다 |
| 필터 | Tabs | 안 읽음 / 전체 / 저장 |
| 피드 선택 | 네이티브 `<select>` + Label | 좁은 화면에서는 Tabs 아래 줄 |
| 글 항목 | 목록(`<ul>`) + 구분선 | 카드를 쓰지 않는다 |
| 피드별 알림 | Switch | 항상 보이는 라벨 "Discord 알림" |
| 상태 | Badge | 처리 중, 정상, 가져오지 못함, 멈춤 |
| 확인 | Alert Dialog | 구독 해지, 삭제, 계정 삭제, 모두 읽음 |
| 상단 띠 | Alert | Discord 연결 끊김 |
| 짧은 알림 | Sonner(toast) | 저장 완료 등. 입력 오류는 toast가 아니라 입력창 아래에 쓴다. `mode-watcher` 의존을 빼고 `theme="system"` |
| 불러오는 중 | Skeleton | |

### 글 항목

```text
● 제목 (링크, 새 탭)                  [읽음] [저장|삭제]
  출처 · 3시간 전
  요약 최대 2줄
```

안 읽은 글은 점(●)과 600 제목으로, 읽은 글은 400과 보조 글자색으로 표시한다. 점에는 "안 읽음" 대체 텍스트를 둔다. 피드 글에는 저장 버튼(`bookmark`, 저장됨이면 `bookmark-solid`, `aria-pressed`), 직접 저장한 항목과 "저장" 목록의 항목에는 삭제 버튼이 있다. 좁은 화면에서는 `aria-label`이 있는 아이콘만 보인다.

## 6. 아이콘

Iconoir를 `@iconify-json/iconoir`로 가져와 빌드에 포함한다(`unplugin-icons`). shadcn-svelte 컴포넌트의 기본 Lucide 아이콘은 Iconoir로 바꾼다.

| 용도 | 이름 |
|---|---|
| 글 목록 / 피드 / 설정 | `list` / `multiple-pages` / `settings` |
| 저장 | `bookmark` |
| 추가 / 삭제 / 닫기 | `plus` / `trash` / `xmark` |
| 새 탭 | `open-new-window` |
| 읽음 / 안 읽음 | `check` / `mail` |
| 다시 시도·다시 켜기 | `refresh` |
| 경고 / 안내 | `warning-triangle` / `info-circle` |
| 로그아웃 | `log-out` |

아이콘만 있는 버튼에는 `aria-label`을 붙인다. 장식 아이콘은 `aria-hidden="true"`.

## 7. 상태와 문구

| 상태 | 표시 |
|---|---|
| 불러오는 중 | 목록 모양의 Skeleton, `aria-busy` |
| 처리 중(피드) | Badge "처리 중" + "처리 중입니다. 잠시 후 확인해주세요" |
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
