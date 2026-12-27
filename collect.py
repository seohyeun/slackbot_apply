"""슬랙 #채용공고 기록을 분석용 표로 정리한다.

python3 collect.py              슬랙을 읽어 private/postings.csv, private/reactions.csv 갱신
python3 collect.py --backfill   첫 실행용: 이미 달린 반응의 확인 시각을 비워 둔다

- 몇 번을 다시 실행해도 같은 공고가 중복되지 않는다 (공고 링크로 구분).
- 봇이 보낸 공고 형식이 세 번 바뀌어서 형식별로 읽는다.
"""

import argparse
import csv
import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))
CHANNEL = os.environ["SLACK_CHANNEL_ID"]
USER = os.environ["SLACK_USER_ID"]  # 이 사람의 반응만 센다
TOKEN = os.environ["SLACK_BOT_TOKEN"]
DATA = Path(__file__).resolve().parent / "private"

POSTING_FIELDS = ["posting_id", "company", "title", "source", "url", "first_sent_at",
                  "is_card", "fit_score", "fit_reason", "deadline_text", "condition_text"]
REACTION_FIELDS = ["posting_id", "reaction", "first_seen_at", "removed_at"]
DAY_FIELDS = ["sent_date", "checked"]
# 2026-12-28 발송분부터는 관심 있는 공고에만 👀를 단다. 👍 👎는 그 전 기록이다.
REACTIONS = {"eyes": "interest", "star": "star", "star2": "star", "+1": "like", "-1": "dislike"}
CHECK_MARKS = {"white_check_mark", "heavy_check_mark", "ballot_box_with_check"}  # ✅ ✔️ ☑️
CHECK_START = "2026-12-28"  # 이날 발송분부터 첫 메시지의 ✅로 확인 여부를 남긴다
DAY_TITLE = re.compile(r"^\[\d+월 \d+일 추천공고\]")  # 그날 공고를 묶는 첫 메시지
SOURCES = {"saramin": "사람인", "linkareer": "링커리어", "jobkorea": "잡코리아",
           "wanted": "원티드", "catch": "캐치"}
# 묶음형과 한 건형 메시지의 제목 줄: *회사 : 직무* · 조건
TITLE_LINE = re.compile(r"^\*(?P<company>[^*\n]+?) : (?P<title>[^*\n]+)\*(?: · (?P<condition>.+))?$", re.M)


def slack(method: str, **params) -> dict:
    url = f"https://slack.com/api/{method}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {TOKEN}"})
    with urllib.request.urlopen(request, timeout=30) as response:
        body = json.load(response)
    if not body.get("ok"):
        raise SystemExit(f"슬랙 {method} 실패: {body.get('error')}")
    return body


def fetch_pages(method: str, **params) -> list[dict]:
    messages, cursor = [], ""
    while True:
        extra = {"cursor": cursor} if cursor else {}
        body = slack(method, channel=CHANNEL, limit=200, **params, **extra)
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


def parse_message(message: dict) -> list[dict]:
    """메시지 하나에서 공고 행을 뽑는다. 공고가 없는 메시지면 빈 목록."""
    sent_at = datetime.fromtimestamp(float(message["ts"]), KST).isoformat(timespec="seconds")
    card = parse_card(message.get("blocks") or [])
    rows = [card] if card else parse_text(message.get("text", ""))
    # 여러 공고를 한 메시지에 묶어 보낸 날은 반응이 어느 공고 것인지 알 수 없다.
    is_card = len(rows) == 1
    for row in rows:
        row.update(posting_id=posting_id(row["url"]), source=source(row["url"]),
                   first_sent_at=sent_at, is_card=int(is_card))
    return rows


def parse_card(blocks: list[dict]) -> dict | None:
    """12/23 이후 카드형: 첫 블록에 회사·직무와 '공고 보기' 버튼이 있다."""
    if not blocks or "url" not in blocks[0].get("accessory", {}):
        return None
    company, _, title = clean(blocks[0]["text"]["text"]).partition("\n")
    fields, reason = {}, ""
    for block in blocks[1:]:
        for field in block.get("fields", []):
            name, _, value = clean(field["text"]).partition("\n")
            fields[name.strip("*")] = value
        if block["type"] == "context" and not reason:
            reason = clean(block["elements"][0]["text"]).split("  ·  ")[0]
    industry = fields.get("출처", "").partition(" · ")[2]
    return {
        "company": company.strip("* "),
        "title": title.strip(),
        "url": html.unescape(blocks[0]["accessory"]["url"]),
        "fit_score": score(fields.get("적합도", "")),
        "fit_reason": re.sub(r"^(:bulb:|💡)\s*", "", reason),
        "deadline_text": fields.get("마감", ""),
        "condition_text": " · ".join(filter(None, [fields.get("조건", ""), industry])),
    }


def parse_text(text: str) -> list[dict]:
    """12/19~12/23 글자형: 제목 줄마다 공고 하나."""
    text = clean(text)
    titles = list(TITLE_LINE.finditer(text))
    rows = []
    for i, found in enumerate(titles):
        end = titles[i + 1].start() if i + 1 < len(titles) else len(text)
        body = text[found.end():end]
        link = re.search(r"공고 링크: <([^|>]+)", body)
        if not link:
            continue
        fit = re.search(r"^\*적합도: .*?\((\d)/5\)\* ?(.*)$", body, re.M)
        deadline = re.search(r"^마감: (.+)$", body, re.M)
        rows.append({
            "company": found["company"].strip(),
            "title": found["title"].strip(),
            "url": link[1],
            "fit_score": fit[1] if fit else "",
            "fit_reason": fit[2].strip() if fit else "",
            "deadline_text": deadline[1] if deadline else "",
            "condition_text": found["condition"] or "",
        })
    return rows


def clean(text: str) -> str:
    return html.unescape(text)


def score(text: str) -> str:
    found = re.search(r"(\d)/5", text)
    return found[1] if found else ""


def source(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc
    return next((name for key, name in SOURCES.items() if key in host), host)


def posting_id(url: str) -> str:
    """같은 공고를 다시 보내도 같은 값: 예) saramin-55891514"""
    site = next((key for key in SOURCES if key in url), "etc")
    numbers = re.findall(r"\d+", url)
    return f"{site}-{numbers[-1]}" if numbers else url


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    # utf-8-sig: 엑셀에서 열어도 한글이 깨지지 않는다.
    with temp.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(path)


def update_postings(old: list[dict], messages: list[dict]) -> list[dict]:
    postings = {row["posting_id"]: row for row in old}
    for message in messages:
        for row in parse_message(message):
            saved = postings.setdefault(row["posting_id"], row)
            if saved is row:
                continue
            # 다시 보낸 공고: 첫 발송 시각은 두고, 비어 있던 값만 채운다.
            if row["is_card"]:
                saved["is_card"] = 1
            for field in ("fit_score", "fit_reason", "deadline_text", "condition_text"):
                saved[field] = saved.get(field) or row[field]
    return sorted(postings.values(), key=lambda row: row["first_sent_at"])


def update_reactions(old: list[dict], messages: list[dict], seen_at: str) -> list[dict]:
    """슬랙은 반응을 단 시각을 알려주지 않아서, 처음 확인한 시각을 남긴다."""
    current, checked = set(), set()
    for message in messages:
        rows = parse_message(message)
        if len(rows) != 1:
            continue
        key = rows[0]["posting_id"]
        checked.add(key)
        for reaction in message.get("reactions", []):
            if reaction["name"] in REACTIONS and USER in reaction["users"]:
                current.add((key, REACTIONS[reaction["name"]]))
    rows, active = [dict(row) for row in old], set()
    for row in rows:
        key = (row["posting_id"], row["reaction"])
        if row["removed_at"]:
            continue
        # 슬랙에서 오래된 메시지가 안 보이는 것은 반응을 지운 것이 아니다.
        if key in current or key[0] not in checked:
            active.add(key)
        else:
            row["removed_at"] = datetime.now(KST).isoformat(timespec="seconds")
    for key in sorted(current - active):
        rows.append({"posting_id": key[0], "reaction": key[1],
                     "first_seen_at": seen_at, "removed_at": ""})
    return rows


def update_days(old: list[dict], messages: list[dict]) -> list[dict]:
    """그날 첫 메시지에 ✅가 있으면 공고를 모두 확인한 날(checked = 1)로 기록한다.

    확인한 날의 무반응만 '관심 없음'으로 볼 수 있다.
    """
    days = {row["sent_date"]: row["checked"] for row in old}
    for message in messages:
        sent_date = datetime.fromtimestamp(float(message["ts"]), KST).date().isoformat()
        if sent_date < CHECK_START or not DAY_TITLE.match(message.get("text", "")):
            continue
        checked = any(reaction["name"] in CHECK_MARKS and USER in reaction["users"]
                      for reaction in message.get("reactions", []))
        days[sent_date] = str(int(checked))
    return [{"sent_date": day, "checked": days[day]} for day in sorted(days)]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backfill", action="store_true")
    args = parser.parse_args()
    seen_at = "" if args.backfill else datetime.now(KST).isoformat(timespec="seconds")

    messages = fetch_messages()
    old_postings = read_csv(DATA / "postings.csv")
    postings = update_postings(old_postings, messages)
    reactions = update_reactions(read_csv(DATA / "reactions.csv"), messages, seen_at)
    write_csv(DATA / "postings.csv", POSTING_FIELDS, postings)
    write_csv(DATA / "reactions.csv", REACTION_FIELDS, reactions)
    write_csv(DATA / "days.csv", DAY_FIELDS, update_days(read_csv(DATA / "days.csv"), messages))

    print(f"공고 {len(postings)}건 (새로 {len(postings) - len(old_postings)}건), "
          f"유효한 반응 {sum(not row['removed_at'] for row in reactions)}개")
    labeled = {row["posting_id"] for row in read_csv(DATA / "labels.csv")}
    for row in postings:
        if row["posting_id"] not in labeled:
            print(f"분류 필요: {row['posting_id']} | {row['company']} : {row['title']} | {row['condition_text']}")


if __name__ == "__main__":
    main()
