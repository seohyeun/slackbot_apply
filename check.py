"""매일 발송이 끝난 뒤 결과를 점검하고, 기록하고, 문제가 있으면 슬랙으로 알린다.

python3 check.py              오늘 발송 점검, 기록, 알림 예약
python3 check.py --dry-run    점검 결과를 화면에만 출력
python3 check.py --backfill   지난 날짜의 실행 기록 채우기 (알림 없음)
python3 check.py --stop-alerts  예약된 알림 모두 취소 (봇을 일부러 쉬게 할 때)

봇이 아예 실행되지 않으면 이 코드도 실행되지 않는다. 그래서 점검에 성공할 때마다
앞으로 3일치 '발송 안 됨' 알림을 슬랙에 미리 예약하고, 다음 날 성공하면 취소한다.
봇이 멈추면 취소할 사람이 없으니 예약된 알림이 그대로 온다.
"""

import argparse
import re
from datetime import date, datetime, time, timedelta

import collect
from slack_api import KST, PRIVATE, call, fetch_messages, sent_time, setting

RUN_FIELDS = ["run_date", "status", "sent_at", "expected", "cards", "high_score",
              "repeated", "issues", "checked_at"]
HEADER = re.compile(r"오늘의 채용 공고|추천공고\]")
ALERT_TIME = time(9, 30)  # 이때까지 점검이 끝나지 않으면 알림이 간다
LATE_AFTER = time(9, 10)
ALERT_DAYS = 3
ALERT_MARK = "[봇 점검]"


def inspect_day(day: date, messages: list[dict], labeled: set[str]) -> dict:
    """하루 발송을 점검해 실행 기록 한 줄을 만든다."""
    today = [m for m in messages if sent_time(m).date() == day]
    header = next((m for m in today if HEADER.search(m.get("text", ""))), None)
    row = {"run_date": day.isoformat(), "status": "fail", "sent_at": "", "expected": "",
           "cards": 0, "high_score": 0, "repeated": 0, "issues": "발송 메시지 없음"}
    if header is None:
        return row

    postings = {p["posting_id"]: p for m in today for p in collect.parse_message(m)}
    week_ago = day - timedelta(days=7)
    recent = {name(p) for m in messages if week_ago <= sent_time(m).date() < day
              for p in collect.parse_message(m)}
    count = re.search(r"(\d+)건", header["text"])
    expected = int(count[1]) if count else None
    repeated = sum(name(p) in recent for p in postings.values())
    no_score = sum(not p["fit_score"] for p in postings.values())
    no_label = sum(key not in labeled for key in postings)

    issues = []
    if expected is not None and expected != len(postings):
        issues.append(f"안내한 {expected}건 중 {len(postings)}건만 확인됨")
    if not postings:
        issues.append("보낸 공고 0건")
    if no_score and day >= date(2026, 12, 23):  # 적합도 점수는 12/23부터 매일 매긴다
        issues.append(f"적합도 점수 없는 공고 {no_score}건")
    if repeated:
        issues.append(f"최근 7일 안에 보낸 공고 {repeated}건 중복")
    if no_label:
        issues.append(f"직무·산업 분류 안 된 공고 {no_label}건")
    if day >= date(2026, 12, 20) and sent_time(header).time() > LATE_AFTER:
        issues.append(f"늦은 발송 ({sent_time(header):%H:%M})")

    row.update(
        status="warn" if issues else "ok",
        sent_at=sent_time(header).isoformat(timespec="seconds"),
        expected="" if expected is None else expected,
        cards=len(postings),
        high_score=sum(p["fit_score"] >= "4" for p in postings.values()),
        repeated=repeated,
        issues=" / ".join(issues),
    )
    return row


def name(posting: dict) -> str:
    """사이트가 달라도 회사와 직무가 같으면 같은 공고로 본다."""
    return re.sub(r"[\W_]+", "", posting["company"] + posting["title"]).lower()


def save(rows: list[dict]) -> None:
    path = PRIVATE / "runs.csv"
    runs = {row["run_date"]: row for row in collect.read_csv(path)}
    for row in rows:
        runs[row["run_date"]] = {**row, "checked_at": datetime.now(KST).isoformat(timespec="seconds")}
    collect.write_csv(path, RUN_FIELDS, [runs[day] for day in sorted(runs)])


def pending_alerts() -> list[str]:
    body = call("chat.scheduledMessages.list", {"channel": setting("SLACK_CHANNEL_ID"), "limit": 100})
    return [item["id"] for item in body["scheduled_messages"] if ALERT_MARK in item.get("text", "")]


def cancel_alerts(ids: list[str]) -> None:
    for alert_id in ids:
        call("chat.deleteScheduledMessage",
             {"channel": setting("SLACK_CHANNEL_ID"), "scheduled_message_id": alert_id})


def rearm_alerts(now: datetime) -> None:
    """남아 있는 '발송 안 됨' 알림을 취소하고 앞으로 3일치를 새로 예약한다."""
    channel = setting("SLACK_CHANNEL_ID")
    old = pending_alerts()
    # 새 예약을 먼저 만든다. 중간에 실패해도 알림이 하나도 없는 상태가 되지 않는다.
    for ahead in range(1, ALERT_DAYS + 1):
        day = now.date() + timedelta(days=ahead)
        call("chat.scheduleMessage", {
            "channel": channel,
            "post_at": int(datetime.combine(day, ALERT_TIME, KST).timestamp()),
            "text": f"⚠️ {ALERT_MARK} <@{setting('SLACK_USER_ID')}> {day.month}월 {day.day}일 공고 발송이 "
                    f"확인되지 않았어요. 운영 문서의 '알림이 왔을 때'를 확인해 주세요.",
        })
    cancel_alerts(old)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--backfill", action="store_true")
    parser.add_argument("--stop-alerts", action="store_true")
    args = parser.parse_args()
    if args.stop_alerts:
        cancel_alerts(pending_alerts())
        print("예약된 알림을 모두 취소했어요")
        return
    now = datetime.now(KST)
    messages = fetch_messages()
    labeled = {row["posting_id"] for row in collect.read_csv(PRIVATE / "labels.csv")}

    if args.backfill:
        first = min(sent_time(m).date() for m in messages if collect.parse_message(m))
        days = [first + timedelta(days=i) for i in range((now.date() - first).days + 1)]
        rows = [inspect_day(day, messages, labeled) for day in days]
        save(rows)
        for row in rows:
            print(row["run_date"], row["status"], f"{row['cards']}건", row["issues"])
        return

    row = inspect_day(now.date(), messages, labeled)
    print(f"{row['run_date']} {row['status']} {row['cards']}건 {row['issues']}")
    if args.dry_run:
        return
    before = {r["run_date"]: r for r in collect.read_csv(PRIVATE / "runs.csv")}.get(row["run_date"], {})
    save([row])
    if row["status"] == "fail":
        # 오늘 알림을 취소하지 않는다. 9시 30분까지 해결되지 않으면 예약된 알림이 간다.
        raise SystemExit(1)
    if row["status"] == "warn" and row["issues"] != before.get("issues"):
        call("chat.postMessage", {"channel": setting("SLACK_CHANNEL_ID"),
                                  "text": f"⚠️ {ALERT_MARK} {row['issues']}"})
    rearm_alerts(now)


if __name__ == "__main__":
    main()
