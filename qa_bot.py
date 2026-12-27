"""슬랙에서 @applybot을 언급하면 그 스레드에 답한다. 켜 둔 동안에만 답한다.

python3 qa_bot.py                      슬랙에 연결해 질문을 기다린다
python3 qa_bot.py --ask "질문"          슬랙에 올리지 않고 답만 화면에서 확인한다
"""

import argparse
import re
import traceback
from contextlib import closing

import anthropic
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

from collect import parse_message
from qa_answer import answer
from qa_data import SlackData
from slack_api import sent_time, setting

THREAD_LIMIT = 20  # 이어지는 질문을 이해하려고 읽는 이전 메시지 수
WAITING = "찾아보고 있어요…"
HELP = "무엇이 궁금하세요? 예: 이번 주에 마감되는 공고 알려줘"


def error_text(error: BaseException) -> str:
    """사용자에게 보여줄 말. 자세한 내용은 서버 기록에만 남긴다."""
    if isinstance(error, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return "Claude API 키에 문제가 있어 답하지 못했어요. 키를 확인해 주세요."
    if isinstance(error, anthropic.RateLimitError):
        return "지금 요청이 많아 답하지 못했어요. 잠시 뒤 다시 물어봐 주세요."
    if isinstance(error, anthropic.BadRequestError) and "credit" in str(error).lower():
        return "Claude API 잔액이 부족해 답하지 못했어요."
    return "문제가 생겨 답하지 못했어요. 잠시 뒤 다시 물어봐 주세요."


def thread_text(messages: list[dict], bot_id: str, question_ts: str) -> str:
    """질문보다 먼저 올라온 스레드 대화. 공고 카드는 회사와 직무만 남긴다."""
    lines = []
    for message in messages:
        if float(message["ts"]) >= float(question_ts) or message.get("text") == WAITING:
            continue
        cards = parse_message(message)
        text = " / ".join(f"[공고] {row['company']} : {row['title']}" for row in cards)
        text = text or message.get("text", "")
        if text:
            who = "applybot" if message.get("user") == bot_id else "사용자"
            lines.append(f"{sent_time(message):%m-%d %H:%M} {who}: {text}")
    # 첫 메시지에는 며칠 공고 스레드인지가 적혀 있어서 늘 남긴다.
    return "\n".join(lines[:1] + lines[1:][-THREAD_LIMIT:])


def handle_mention(event: dict, slack, claude, data: SlackData, bot_id: str) -> None:
    # 비용이 드는 기능이라 설정한 사용자에게만 답한다.
    if event.get("user") != setting("SLACK_USER_ID"):
        return
    channel, thread_ts = event["channel"], event.get("thread_ts") or event["ts"]
    question = re.sub(rf"<@{bot_id}(\|[^>]*)?>", "", event.get("text", "")).strip()
    if not question:
        slack.chat_postMessage(channel=channel, thread_ts=thread_ts, text=HELP)
        return
    waiting = slack.chat_postMessage(channel=channel, thread_ts=thread_ts, text=WAITING)
    try:
        thread = ""
        if event.get("thread_ts"):
            replies = slack.conversations_replies(channel=channel, ts=thread_ts, limit=200)
            thread = thread_text(replies["messages"], bot_id, event["ts"])
        with closing(data.database()) as db:
            text = answer(claude, db, question, thread)
    except (Exception, SystemExit) as error:  # slack_api는 실패하면 SystemExit을 낸다
        traceback.print_exc()
        text = error_text(error)
    slack.chat_update(channel=channel, ts=waiting["ts"], text=text)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ask", metavar="질문")
    args = parser.parse_args()
    claude = anthropic.Anthropic(timeout=60)
    data = SlackData()
    if args.ask:
        with closing(data.database()) as db:
            print(answer(claude, db, args.ask))
        return

    app = App(token=setting("SLACK_BOT_TOKEN"))
    bot_id = app.client.auth_test()["user_id"]

    @app.event("app_mention")
    def on_mention(event, client):
        handle_mention(event, client, claude, data, bot_id)

    data.database().close()  # 첫 질문이 느리지 않게 미리 읽어 둔다
    print("질문을 기다리고 있어요.")
    SocketModeHandler(app, setting("SLACK_APP_TOKEN")).start()


if __name__ == "__main__":
    main()
