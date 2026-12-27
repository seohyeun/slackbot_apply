"""슬랙 호출과 설정. 채널과 사용자 값은 공개하지 않는 private/settings.json에서 읽는다."""

import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
PRIVATE = Path(__file__).resolve().parent / "private"


def setting(name: str) -> str:
    """환경변수를 먼저 보고, 없으면 private/settings.json에서 찾는다."""
    if os.environ.get(name):
        return os.environ[name]
    path = PRIVATE / "settings.json"
    values = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if not values.get(name):
        raise SystemExit(f"설정이 없어요: {name}. docs/operations.md의 '설정'을 확인하세요.")
    return values[name]


def call(method: str, body: dict | None = None, **params) -> dict:
    """슬랙 API를 부른다. body가 있으면 쓰기(POST), 없으면 읽기(GET)."""
    url = f"https://slack.com/api/{method}"
    headers = {"Authorization": f"Bearer {setting('SLACK_BOT_TOKEN')}"}
    data = None
    if body is None:
        url += "?" + urllib.parse.urlencode(params)
    else:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json; charset=utf-8"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.load(response)
    # 슬랙은 실패해도 HTTP 200을 주므로 ok 값을 꼭 확인해야 한다.
    if not result.get("ok"):
        raise SystemExit(f"슬랙 {method} 실패: {result.get('error')}")
    return result


def fetch_pages(method: str, **params) -> list[dict]:
    messages, cursor = [], ""
    while True:
        extra = {"cursor": cursor} if cursor else {}
        body = call(method, channel=setting("SLACK_CHANNEL_ID"), limit=200, **params, **extra)
        messages += body["messages"]
        cursor = body.get("response_metadata", {}).get("next_cursor", "")
        if not cursor:
            return messages


def fetch_messages() -> list[dict]:
    """채널 메시지와 스레드 답글을 보낸 순서대로 모두 가져온다."""
    messages = []
    for message in fetch_pages("conversations.history"):
        messages.append(message)
        if message.get("reply_count"):
            messages += fetch_pages("conversations.replies", ts=message["ts"])[1:]
            time.sleep(0.5)
    return sorted(messages, key=lambda m: float(m["ts"]))


def sent_time(message: dict) -> datetime:
    return datetime.fromtimestamp(float(message["ts"]), KST)
