"""질의응답에 필요한 슬랙 읽기와 답하기.

python3 qa_reply.py thread <채널> <스레드 ts> <질문 ts>     질문 전에 오간 스레드 대화 보기
python3 qa_reply.py answer <채널> <메시지 ts> < 답.txt      "찾아보고 있어요" 메시지를 답으로 바꾸기
"""

import re
import sys

from collect import parse_message
from slack_api import call, sent_time

THREAD_LIMIT = 20  # 이어지는 질문을 이해하려고 읽는 이전 메시지 수


# 링크와 코드는 건드리지 않고, 굵은 글씨와 거기에 바로 붙은 글자를 찾는다.
BOLD = re.compile(r"<[^>\n]*>|`[^`\n]*`|(?P<before>\w*)\*(?P<bold>(?! )(?:<[^>\n]*>|[^*<\n])+(?<! ))\*(?P<after>\w*)")


def fix_bold(text: str) -> str:
    """'*오늘 마감*이에요'를 '*오늘 마감이에요*'로 바꾼다.

    슬랙은 별표 바로 옆에 글자가 붙으면 굵게 바꾸지 않고 별표를 그대로 보여준다.
    한국어는 조사가 붙는 일이 많아서, 붙은 글자까지 굵게 만든다.
    """
    return BOLD.sub(lambda m: m[0] if m["bold"] is None
                    else f"*{m['before']}{m['bold']}{m['after']}*", text)


def thread_text(messages: list[dict], question_ts: str) -> str:
    """질문보다 먼저 올라온 스레드 대화. 공고 카드는 회사와 직무만 남긴다."""
    lines = []
    for message in messages:
        if float(message["ts"]) >= float(question_ts):
            continue
        text = " / ".join(f"[공고] {row['company']} : {row['title']}" for row in parse_message(message))
        text = text or message.get("text", "")
        if text:
            who = "apply-bot" if message.get("bot_id") else "사용자"
            lines.append(f"{sent_time(message):%m-%d %H:%M} {who}: {text}")
    # 첫 메시지에는 며칠 공고 스레드인지가 적혀 있어서 늘 남긴다.
    return "\n".join(lines[:1] + lines[1:][-THREAD_LIMIT:])


def main(args: list[str]) -> None:
    if len(args) == 4 and args[0] == "thread":
        _, channel, thread_ts, question_ts = args
        print(thread_text(call("conversations.replies", channel=channel, ts=thread_ts, limit=200)["messages"],
                          question_ts))
    elif len(args) == 3 and args[0] == "answer":
        text = fix_bold(sys.stdin.read().strip())
        if not text:
            raise SystemExit("답이 비어 있어요.")
        call("chat.update", {"channel": args[1], "ts": args[2], "text": text})
        print("답을 올렸어요.")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
