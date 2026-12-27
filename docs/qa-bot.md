# 질의응답 봇

슬랙에서 `@applybot`을 언급해 물으면, 지금까지 보낸 공고와 내 반응을 조회해 그 스레드에 답해요.

## 물어볼 수 있는 것

- "이번 주에 마감되는 공고 알려줘"
- "👀 단 공고 중에 아직 마감 안 된 거 있어?"
- "4점 이상 받은 전략기획 공고만 보여줘"
- "사람인이랑 링커리어 중에 어디 공고에 더 관심을 보였어?"

공고의 상세 요건, 기업 정보, 합격 가능성은 저장하지 않아서 모른다고 답하고 공고 링크를 줘요. 답변이 올라온 스레드에서 다시 언급하면 앞 대화를 이어서 이해해요.

## 답하는 과정

```mermaid
sequenceDiagram
    participant 나
    participant 봇 as qa_bot.py
    participant 클로드 as Claude API
    participant 표 as SQLite (공고, 반응)
    나->>봇: @applybot 이번 주 마감 공고?
    봇->>표: 슬랙 기록을 읽어 표로 만들기
    봇->>클로드: 질문, 오늘 날짜, 표 구조
    클로드->>표: SELECT ... (필요하면 여러 번)
    표-->>클로드: 조회 결과
    클로드-->>나: 스레드에 답변
```

공고 전체를 매번 Claude에게 읽히지 않고 SQL로 필요한 것만 조회하게 했어요. 건수나 비율을 정확하게 셀 수 있고, 공고가 늘어도 비용이 거의 늘지 않아요. 실행한 SQL은 서버 기록에 남아서 답이 이상하면 확인할 수 있어요.

## 안전장치

| 걱정 | 막는 방법 |
|---|---|
| Claude가 데이터를 바꾸거나 지움 | 메모리에 만든 복사본에서 조회만 허용 |
| 비용이 계속 늘어남 | 설정한 사용자에게만 답하고, 질문 하나에 Claude 호출은 최대 6번 |
| 없는 공고를 지어냄 | 조회한 결과만 근거로 쓰도록 지시. 그래도 틀릴 수 있어 링크를 함께 줌 |
| 비밀값 노출 | 토큰과 키는 환경변수로만 읽음 |

## 고치고 싶을 때

| 바꾸고 싶은 것 | 고칠 곳 |
|---|---|
| 말투, 자기소개 | [`persona.md`](../persona.md) |
| 답하는 규칙, 한 번에 보여줄 공고 수 | `qa_answer.py`의 `RULES` |
| Claude 모델 | 환경변수 `CLAUDE_MODEL` |

서버를 이 저장소에 연결해 두면, PR을 합칠 때 자동으로 다시 배포돼요.

## 설치

### 1. 슬랙 앱 설정

[슬랙 앱 설정](https://api.slack.com/apps)에서 applybot을 골라요.

1. **Socket Mode**에서 **Enable Socket Mode**를 켜고, `connections:write` 권한으로 앱 토큰(`xapp-`로 시작)을 만들어요. 나중에는 **Basic Information → App-Level Tokens**에서 볼 수 있어요.
2. **OAuth & Permissions → Bot Token Scopes**에 `app_mentions:read`를 추가해요.
3. **Event Subscriptions**를 켜고 **Subscribe to bot events**에 `app_mention`을 추가한 뒤 저장해요.
4. **Install App**에서 앱을 다시 설치해요.

### 2. Claude API 키

[Claude Console](https://platform.claude.com/)에서 키를 만들고 크레딧을 충전해요. claude.ai 구독과는 별도 요금이에요. 월 지출 한도도 낮게 걸어 두는 것을 권해요.

### 3. 서버

`Dockerfile`이 있어서 컨테이너를 돌리는 곳이면 어디서든 켤 수 있어요. [Railway](https://railway.com/)라면 GitHub 저장소를 연결하고 아래 환경변수만 넣으면 돼요. 외부에서 들어오는 주소(도메인)는 필요 없어요.

| 이름 | 값 |
|---|---|
| `SLACK_BOT_TOKEN` | `xoxb-`로 시작하는 봇 토큰 |
| `SLACK_APP_TOKEN` | `xapp-`로 시작하는 앱 토큰 |
| `SLACK_CHANNEL_ID` | 공고를 보내는 채널 |
| `SLACK_USER_ID` | 질문할 수 있는 사용자 |
| `ANTHROPIC_API_KEY` | Claude API 키 |
| `CLAUDE_MODEL` | (선택) 비우면 `claude-opus-5-6` |

서버 기록에 "질문을 기다리고 있어요."가 나오면 준비가 끝난 거예요. 한 번에 한 곳에서만 켜 두세요.

### 내 컴퓨터에서 확인하기

```bash
pip install -r requirements.txt
python3 qa_bot.py --ask "이번 주에 마감되는 공고 알려줘"   # 슬랙에 올리지 않고 답만 확인
python3 qa_bot.py                                        # 켜 둔 동안 슬랙 질문에 답함
```

## 답이 안 올 때

| 증상 | 확인할 것 |
|---|---|
| 언급해도 아무 반응이 없음 | 서버가 켜져 있는지, 앱을 다시 설치했는지, `app_mention`을 추가했는지, `SLACK_USER_ID`가 맞는지 |
| "Claude API 키에 문제가 있어" | `ANTHROPIC_API_KEY` |
| "잔액이 부족해" | Claude Console의 크레딧 |
| "문제가 생겨 답하지 못했어요" | 서버 기록의 오류 |

## 한계

- 새 공고와 반응은 최대 10분 늦게 반영돼요.
- 슬랙 무료 요금제는 오래된 메시지를 숨겨서, 서버를 다시 켜면 숨겨진 공고는 답에 나오지 않아요.
- 직무·산업 분류표는 쓰지 않아요. 직무별 질문은 공고 제목으로 판단해요.
