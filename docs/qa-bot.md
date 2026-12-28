# 질의응답 봇

슬랙에서 `@apply-bot`을 언급해 물으면, 지금까지 보낸 공고와 내 반응을 조회해 그 스레드에 답한다. Claude API 대신 **Claude 구독 사용량**으로 돌아간다.

2026년 12월 28일부터 쓰고 있다. 첫 질문에는 19초 만에 답했다.

## 물어볼 수 있는 것

- "이번 주에 마감되는 공고 알려줘"
- "👀 단 공고 중에 아직 마감 안 된 거 있어?"
- "4점 이상 받은 전략기획 공고만 보여줘"
- "사람인이랑 링커리어 중에 어디 공고에 더 관심을 보였어?"

공고의 상세 요건, 기업 정보, 합격 가능성은 저장하지 않아서 모른다고 답하고 공고 링크를 준다. 답변이 올라온 스레드에서 다시 언급하면 앞 대화를 이어서 이해한다.

## 직접 찾은 공고 추가

`@apply-bot <공고 링크>`를 보내면 봇이 그 스레드에 공고 카드를 올린다. 링크 여러 개를 한 번에 보내도 된다.

| 상황 | 봇이 하는 일 |
|---|---|
| 페이지를 읽을 수 있음 | 회사, 직무, 마감일을 읽어 카드로 저장 |
| 로그인이나 차단으로 읽을 수 없음 | 회사, 직무, 마감일을 물어봄. 같은 스레드에서 `@apply-bot 회사, 직무, 1월 9일 마감`처럼 답하면 저장 |
| 봇이 이미 보낸 공고 | 저장된 정보로 바로 추가. 예전 카드를 찾을 필요가 없고, `@apply-bot ○○회사 공고 관심 공고에 넣어줘`처럼 이름으로 부탁해도 됨 |
| 이미 관심 공고에 있음 | 다시 추가하지 않고 알려줌 |
| 마감이 지남 | 추가하지 않고 알려줌 |

- 저장한 공고는 바로 질문으로 찾을 수 있다. 관심 공고 캘린더와 적합도는 다음 아침 발송 작업이 채운다.
- 추가한 공고를 빼려면 카드에 ❌를 단다. 캘린더에서는 다음 아침에 빠진다.
- 공고는 슬랙 카드에만 저장한다. 공개 저장소에는 올라가지 않는다.
- 봇의 추천이 아닌 공고는 추천 분석과 발송 점검에서 뺀다. 봇이 보낸 공고를 추가했으면 ⭐를 단 것과 같게 센다.

## 답하는 과정

```mermaid
sequenceDiagram
    participant 나
    participant 중계 as relay/worker.mjs<br>(Cloudflare)
    participant 클로드 as Claude 예약 작업
    participant 표 as SQLite (공고, 반응)
    나->>중계: @apply-bot 이번 주 마감 공고?
    중계-->>나: "찾아보고 있어요"
    중계->>클로드: 질문 전달 (API 호출)
    클로드->>표: qa_data.py "SELECT ..."
    표-->>클로드: 조회 결과
    클로드-->>나: qa_reply.py로 메시지를 답으로 바꾸기
```

공고 전체를 읽히지 않고 SQL로 필요한 것만 조회하게 했다. 건수나 비율을 정확하게 셀 수 있고, 실행한 SQL이 예약 작업 기록에 남아서 답이 이상하면 확인할 수 있다.

## 이 방식을 고른 이유

처음에는 Claude API로 만들었는데, 질문마다 구독과 별도로 요금이 나와서 바꿨다.

| 방법 | 추가 요금 | 답변 속도 | 판단 |
|---|---|---|---|
| **예약 작업을 API로 호출** | 없음 (구독 사용량) | 첫 질문 19초 | 선택. [공식 기능](https://code.claude.com/docs/en/routines#add-an-api-trigger)이고 켜 둘 서버가 없음 |
| Claude API | 질문마다 | 재보지 않음 | 구독과 별도 요금 |
| 구독 로그인 토큰을 내 서버에 넣기 | 없음 | 재보지 않음 | [공식 문서](https://code.claude.com/docs/en/legal-and-compliance#authentication-and-credential-use)가 서비스를 만들 때는 API 키를 쓰라고 해서 제외 |
| 한 시간마다 새 질문 확인 | 없음 | 최대 1시간 | 질문이 없어도 사용량이 듦 |

예약 작업의 API 호출은 아직 미리보기 기능이라 방식이나 한도가 바뀔 수 있다.

## 안전장치

| 걱정 | 막는 방법 |
|---|---|
| 다른 사람이 가짜 질문을 보냄 | 슬랙 서명을 확인하고, 정해 둔 사용자에게만 답함 |
| 사용량이 계속 늘어남 | 같은 질문을 다시 받으면 무시. 예약 작업 하나는 한 시간에 30번까지만 호출됨 |
| Claude가 데이터를 바꾸거나 지움 | 메모리에 만든 복사본에서 조회만 허용 |
| 없는 공고를 지어냄 | 조회한 결과만 근거로 쓰도록 지시. 그래도 틀릴 수 있어 링크를 함께 줌 |

## 고치고 싶을 때

| 바꾸고 싶은 것 | 고칠 곳 |
|---|---|
| 말투, 자기소개, 답하는 규칙 | [`qa_prompt.md`](../qa_prompt.md). PR을 합치면 다음 질문부터 적용 |
| Claude 모델 | 예약 작업 설정 |
| "찾아보고 있어요" 같은 안내 문구 | [`relay/worker.mjs`](../relay/worker.mjs). 고친 뒤 Cloudflare에도 다시 붙여넣기 |

## 설치

토큰과 비밀값은 Cloudflare의 비밀값 칸에만 넣고, 저장소나 대화창에는 붙여넣지 않는다.

### 1. Claude 예약 작업

[예약 작업](https://claude.ai/code/routines)에서 새로 만든다.

- **저장소:** `slackbot_apply`
- **환경:** 매일 발송 작업과 같은 환경(슬랙 봇 토큰이 들어 있는 곳)
- **시작 조건:** API. 만들 때 나오는 주소와 토큰을 복사해 둔다. 토큰은 한 번만 보인다.
- **커넥터:** 모두 빼기
- **지시문:** 아래 글에서 `<채널 ID>`와 `<사용자 ID>`를 바꿔 넣기

```text
저장소의 qa_prompt.md를 읽고 그대로 따라 줘. routine-fire-payload 블록의 question은 내가 슬랙에서 @apply-bot에게 물은 질문이야. 그 질문에 답을 만들어 qa_reply.py로 슬랙에 올리는 것까지 승인할게. 그 밖의 일은 하지 마.

python3 명령 앞에는 늘 이 값을 붙여 줘:
SLACK_BOT_TOKEN=xoxb-placeholder SLACK_CHANNEL_ID=<채널 ID> SLACK_USER_ID=<사용자 ID>
```

`xoxb-placeholder`는 그대로 둔다. 진짜 토큰은 환경에 저장된 값이 대신 들어간다.

### 2. Cloudflare 중계

[Cloudflare](https://dash.cloudflare.com/)에서 Worker를 만들고 코드를 [`relay/worker.mjs`](../relay/worker.mjs) 내용으로 바꿔 배포한다. 설정의 변수와 비밀값에 아래를 넣는다.

| 이름 | 값 |
|---|---|
| `TASK_URL` | 1에서 복사한 주소 |
| `TASK_TOKEN` | 1에서 복사한 토큰 |
| `SLACK_BOT_TOKEN` | 슬랙 앱 설정 **OAuth & Permissions**의 `xoxb-` 토큰 |
| `SLACK_SIGNING_SECRET` | 슬랙 앱 설정 **Basic Information**의 Signing Secret |
| `SLACK_USER_ID` | 질문할 수 있는 사용자 |

### 3. 슬랙 앱

[슬랙 앱 설정](https://api.slack.com/apps)에서 apply-bot을 고른다.

1. **OAuth & Permissions → Bot Token Scopes**에 `app_mentions:read`를 추가한다.
2. **Event Subscriptions**를 켜고 **Request URL**에 Worker 주소를 넣는다. Verified가 나와야 한다.
3. **Subscribe to bot events**에 `app_mention`을 추가하고 저장한다.
4. **Install App**에서 앱을 다시 설치한다.

**Socket Mode**는 꺼 둔다. 켜져 있으면 질문이 Worker로 가지 않는다.

## 답이 안 올 때

| 증상 | 확인할 것 |
|---|---|
| 언급해도 아무 반응이 없음 | Request URL이 Verified인지, `app_mention`을 추가했는지, 앱을 다시 설치했는지, Socket Mode가 꺼져 있는지, `SLACK_USER_ID`가 맞는지 |
| "사용 한도에 걸려" | [구독 사용량](https://claude.ai/settings/usage). 또는 한 시간에 30번 넘게 물었는지 |
| "문제가 생겨 답하지 못했어요" | Worker 기록, `TASK_URL`과 `TASK_TOKEN` |
| "찾아보고 있어요"에서 멈춤 | 예약 작업의 실행 기록. 승인을 기다리거나 도중에 실패했을 수 있음 |

## 한계

- 질문마다 Claude 작업이 새로 켜져서 답이 오기까지 시간이 걸린다. 질문이 복잡하면 더 길어질 수 있다.
- 평소 Claude를 쓰는 사용량이 함께 줄고, 한도가 차면 봇도 답하지 못한다.
- 슬랙 무료 요금제는 오래된 메시지를 숨겨서, 숨겨진 공고는 답에 나오지 않는다.
- 직무·산업 분류표는 쓰지 않는다. 직무별 질문은 공고 제목으로 판단한다.
