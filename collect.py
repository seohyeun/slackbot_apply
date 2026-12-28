"""슬랙 #채용공고 기록을 분석용 표로 정리한다.

python3 collect.py              슬랙을 읽어 private/postings.csv, private/reactions.csv 갱신
python3 collect.py --backfill   첫 실행용: 이미 달린 반응의 확인 시각을 비워 둔다
python3 collect.py --added      사용자가 직접 추가한 공고를 JSON으로 출력 (파일은 바꾸지 않는다)

- 몇 번을 다시 실행해도 같은 공고가 중복되지 않는다 (공고 링크로 구분).
- 봇이 보낸 공고 형식이 세 번 바뀌어서 형식별로 읽는다.
- 사용자가 직접 추가한 공고는 추천 결과가 아니라서 표와 발송 점검에 넣지 않는다.
  추천한 공고를 추가했으면 ⭐를 단 것으로 본다.
"""

import argparse
import csv
import html
import json
import re
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

from slack_api import KST, PRIVATE, fetch_messages, sent_time, setting

POSTING_FIELDS = ["posting_id", "company", "title", "source", "url", "first_sent_at",
                  "is_card", "fit_score", "fit_reason", "deadline_text", "condition_text"]
REACTION_FIELDS = ["posting_id", "reaction", "first_seen_at", "removed_at"]
DAY_FIELDS = ["sent_date", "checked"]
# 2026-12-28 발송분부터는 관심 있는 공고에만 👀를 단다. 👍 👎는 그 전 기록이다.
REACTIONS = {"eyes": "interest", "star": "star", "star2": "star", "+1": "like", "-1": "dislike"}
CHECK_MARKS = {"white_check_mark", "heavy_check_mark", "ballot_box_with_check"}  # ✅ ✔️ ☑️
ADDED_BLOCK = "added-posting"  # 사용자가 직접 추가한 공고 카드의 첫 블록에 붙이는 이름
REMOVE_MARKS = {"x", "negative_squared_cross_mark"}  # ❌ ❎ 를 달면 추가를 취소한다
ADDED_DAYS = 25  # 아침 작업이 처리한 메시지를 30일 동안 기억해서, 그보다 짧게 본다
CHECK_START = "2026-12-28"  # 이날 발송분부터 첫 메시지의 ✅로 확인 여부를 남긴다
DAY_TITLE = re.compile(r"^\[\d+월 \d+일 추천공고\]")  # 그날 공고를 묶는 첫 메시지
SOURCES = {"saramin": "사람인", "linkareer": "링커리어", "jobkorea": "잡코리아",
           "wanted": "원티드", "catch": "캐치"}
# 묶음형과 한 건형 메시지의 제목 줄: *회사 : 직무* · 조건
TITLE_LINE = re.compile(r"^\*(?P<company>[^*\n]+?) : (?P<title>[^*\n]+)\*(?: · (?P<condition>.+))?$", re.M)


def parse_message(message: dict) -> list[dict]:
    """봇이 추천한 공고를 메시지 하나에서 뽑는다. 추천 공고가 없는 메시지면 빈 목록."""
    if is_added(message):
        return []
    sent_at = sent_time(message).isoformat(timespec="seconds")
    card = parse_card(message.get("blocks") or [])
    rows = [card] if card else parse_text(message.get("text", ""))
    # 여러 공고를 한 메시지에 묶어 보낸 날은 반응이 어느 공고 것인지 알 수 없다.
    is_card = len(rows) == 1
    for row in rows:
        row.update(posting_id=posting_id(row["url"]), source=source(row["url"]),
                   first_sent_at=sent_at, is_card=int(is_card))
    return rows


def is_added(message: dict) -> bool:
    return any(block.get("block_id") == ADDED_BLOCK for block in message.get("blocks") or [])


def parse_added(message: dict) -> dict | None:
    """사용자가 직접 추가한 공고 카드. removed가 True면 ❌로 취소한 것이다."""
    card = parse_card(message["blocks"]) if is_added(message) else None
    if card is None:
        return None
    key = posting_id(card["url"])
    return {**card,
            # 모르는 사이트는 주소의 숫자가 공고 번호라는 보장이 없어서 주소로 구분한다.
            "posting_id": card["url"] if key.startswith("etc-") else key,
            "source": source(card["url"]),
            "first_sent_at": sent_time(message).isoformat(timespec="seconds"),
            "msg_ts": message["ts"],
            "thread_ts": message.get("thread_ts", message["ts"]),
            "removed": any(reaction["name"] in REMOVE_MARKS and setting("SLACK_USER_ID") in reaction["users"]
                           for reaction in message.get("reactions", []))}


def recent_added(messages: list[dict], now: datetime) -> list[dict]:
    """아침 작업이 볼 공고. 취소한 공고는 언제 추가했든 넣어서 관심 목록에서 뺄 수 있게 한다."""
    first = (now - timedelta(days=ADDED_DAYS)).isoformat(timespec="seconds")
    fields = ["company", "title", "url", "deadline_text", "msg_ts", "thread_ts", "removed"]
    rows = [row for row in map(parse_added, messages) if row]
    return [{name: row[name] for name in fields} for row in rows
            if row["removed"] or row["first_sent_at"] >= first]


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
    recommended = {row["posting_id"] for message in messages for row in parse_message(message)}
    for message in messages:
        added = parse_added(message)
        if added and added["posting_id"] in recommended:
            checked.add(added["posting_id"])
            if not added["removed"]:
                current.add((added["posting_id"], "star"))
        rows = parse_message(message)
        if len(rows) != 1:
            continue
        key = rows[0]["posting_id"]
        checked.add(key)
        for reaction in message.get("reactions", []):
            if reaction["name"] in REACTIONS and setting("SLACK_USER_ID") in reaction["users"]:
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
        sent_date = sent_time(message).date().isoformat()
        if sent_date < CHECK_START or not DAY_TITLE.match(message.get("text", "")):
            continue
        checked = any(reaction["name"] in CHECK_MARKS and setting("SLACK_USER_ID") in reaction["users"]
                      for reaction in message.get("reactions", []))
        days[sent_date] = str(int(checked))
    return [{"sent_date": day, "checked": days[day]} for day in sorted(days)]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--backfill", action="store_true")
    parser.add_argument("--added", action="store_true")
    args = parser.parse_args()
    if args.added:
        print(json.dumps(recent_added(fetch_messages(), datetime.now(KST)), ensure_ascii=False, indent=1))
        return
    seen_at = "" if args.backfill else datetime.now(KST).isoformat(timespec="seconds")

    messages = fetch_messages()
    old_postings = read_csv(PRIVATE / "postings.csv")
    postings = update_postings(old_postings, messages)
    reactions = update_reactions(read_csv(PRIVATE / "reactions.csv"), messages, seen_at)
    write_csv(PRIVATE / "postings.csv", POSTING_FIELDS, postings)
    write_csv(PRIVATE / "reactions.csv", REACTION_FIELDS, reactions)
    write_csv(PRIVATE / "days.csv", DAY_FIELDS, update_days(read_csv(PRIVATE / "days.csv"), messages))

    print(f"공고 {len(postings)}건 (새로 {len(postings) - len(old_postings)}건), "
          f"유효한 반응 {sum(not row['removed_at'] for row in reactions)}개")
    labeled = {row["posting_id"] for row in read_csv(PRIVATE / "labels.csv")}
    for row in postings:
        if row["posting_id"] not in labeled:
            print(f"분류 필요: {row['posting_id']} | {row['company']} : {row['title']} | {row['condition_text']}")


if __name__ == "__main__":
    main()
