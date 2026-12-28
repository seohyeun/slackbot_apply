"""질의응답에 필요한 슬랙 읽기와 답하기.

python3 qa_reply.py thread <채널> <스레드 ts> <질문 ts>     질문 전에 오간 스레드 대화 보기
python3 qa_reply.py answer <채널> <메시지 ts> < 답.txt      "찾아보고 있어요" 메시지를 답으로 바꾸기
python3 qa_reply.py add <채널> <메시지 ts> <스레드 ts> < 공고.json   직접 찾은 공고를 카드로 올리기

공고.json: [{"company": "회사", "title": "직무", "url": "https://...", "deadline": "2027-01-09"}]
deadline은 YYYY-MM-DD, "상시", "확인 필요" 중 하나다.
"""

import html
import json
import re
import sys
import urllib.parse
from datetime import date, datetime

from collect import ADDED_BLOCK, parse_message
from slack_api import KST, call, sent_time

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


def clean_url(url: str) -> str:
    """같은 공고가 늘 같은 주소가 되도록 광고 추적 값과 모바일 주소를 정리한다."""
    url = html.unescape(url.strip().strip("<>").partition("|")[0])
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise SystemExit(f"공고 링크가 아니에요: {url}")
    query = urllib.parse.parse_qsl(parts.query)
    if "saramin.co.kr" in parts.netloc and dict(query).get("rec_idx"):
        return f"https://www.saramin.co.kr/zf_user/jobs/relay/view?rec_idx={dict(query)['rec_idx']}"
    if re.search(r"(linkareer\.com|jobkorea\.co\.kr|wanted\.co\.kr|catch\.co\.kr)$", parts.netloc) \
            and re.search(r"/\d+/?$", parts.path):
        query = []  # 공고 번호가 경로에 있는 사이트
    query = [(name, value) for name, value in query if not name.startswith("utm_")]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query), fragment=""))


def deadline_label(deadline: str, today: date) -> str:
    if deadline in ("상시", "확인 필요"):
        return deadline
    try:
        left = (date.fromisoformat(deadline) - today).days
    except ValueError:
        raise SystemExit(f"마감일은 YYYY-MM-DD, 상시, 확인 필요 중 하나로 적으세요: {deadline}")
    if left < 0:
        raise SystemExit(f"마감이 지난 공고예요: {deadline}")
    return f"{deadline} (D-{left or 'DAY'})"


def added_card(posting: dict, today: date) -> dict:
    """collect.py가 추천 공고와 구분할 수 있게 표시한 공고 카드."""
    company, title = (" ".join(posting[name].split()) for name in ("company", "title"))
    if not company or not title:
        raise SystemExit("회사와 직무를 모두 적으세요.")
    safe_company, safe_title = html.escape(company, quote=False), html.escape(title, quote=False)
    return {
        "text": f"{safe_company} : {safe_title} (직접 추가)",
        "blocks": [
            {"type": "section", "block_id": ADDED_BLOCK,
             "text": {"type": "mrkdwn", "text": f"*{safe_company}*\n{safe_title}"},
             "accessory": {"type": "button", "text": {"type": "plain_text", "text": "공고 보기"},
                           "url": clean_url(posting["url"]), "style": "primary"}},
            {"type": "section", "fields": [
                {"type": "mrkdwn", "text": "*구분*\n📌 직접 추가"},
                {"type": "mrkdwn", "text": f"*마감*\n{deadline_label(posting['deadline'], today)}"}]},
            {"type": "context", "elements": [{"type": "mrkdwn", "text":
                "다음 아침 발송 때 적합도를 매겨 관심 공고 캘린더에 넣어요  ·  빼려면 이 카드에 ❌"}]},
        ],
    }


def add_postings(channel: str, answer_ts: str, thread_ts: str, postings: list[dict]) -> None:
    # 카드를 모두 만들어 본 뒤에 올린다. 하나가 잘못됐을 때 일부만 올라가지 않는다.
    first, *others = [added_card(posting, datetime.now(KST).date()) for posting in postings]
    call("chat.update", {"channel": channel, "ts": answer_ts, **first})
    for card in others:
        call("chat.postMessage", {"channel": channel, "thread_ts": thread_ts, **card})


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
    elif len(args) == 4 and args[0] == "add":
        postings = json.load(sys.stdin)
        if not postings:
            raise SystemExit("추가할 공고가 없어요.")
        add_postings(*args[1:], postings)
        print(f"공고 {len(postings)}건을 추가했어요.")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
