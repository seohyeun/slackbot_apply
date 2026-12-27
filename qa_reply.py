"""질의응답에 필요한 슬랙 읽기와 답하기.

python3 qa_reply.py thread <채널> <스레드 ts> <질문 ts>     질문 전에 오간 스레드 대화 보기
python3 qa_reply.py answer <채널> <메시지 ts> < 답.txt      "찾아보고 있어요" 메시지를 답으로 바꾸기
"""

import sys

from collect import parse_message
from slack_api import call, sent_time

THREAD_LIMIT = 20  # 이어지는 질문을 이해하려고 읽는 이전 메시지 수


def thread_text(messages: list[dict], question_ts: str) -> str:
    """질문보다 먼저 올라온 스레드 대화. 공고 카드는 회사와 직무만 남긴다."""
    lines = []
    for message in messages:
        if float(message["ts"]) >= float(question_ts):
            continue
        text = " / ".join(f"[공고] {row['company']} : {row['title']}" for row in parse_message(message))
        text = text or message.get("text", "")
        if text:
            who = "applybot" if message.get("bot_id") else "사용자"
            lines.append(f"{sent_time(message):%m-%d %H:%M} {who}: {text}")
    # 첫 메시지에는 며칠 공고 스레드인지가 적혀 있어서 늘 남긴다.
    return "\n".join(lines[:1] + lines[1:][-THREAD_LIMIT:])


def main(args: list[str]) -> None:
    if len(args) == 4 and args[0] == "thread":
        _, channel, thread_ts, question_ts = args
        print(thread_text(call("conversations.replies", channel=channel, ts=thread_ts, limit=200)["messages"],
                          question_ts))
    elif len(args) == 3 and args[0] == "answer":
        text = sys.stdin.read().strip()
        if not text:
            raise SystemExit("답이 비어 있어요.")
        call("chat.update", {"channel": args[1], "ts": args[2], "text": text})
        print("답을 올렸어요.")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
