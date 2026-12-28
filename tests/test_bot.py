import os
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.update(SLACK_CHANNEL_ID="C", SLACK_USER_ID="U", SLACK_BOT_TOKEN="t")

import check  # noqa: E402
import collect  # noqa: E402
from slack_api import KST  # noqa: E402

DAY = date(2026, 12, 28)


def ts(day, minute):
    return str(datetime(2026, 12, day, 8, minute, tzinfo=KST).timestamp())


def reactions(*names, user="U"):
    return [{"name": name, "users": [user]} for name in names]


def header(day, count, *names, minute=50):
    return {"ts": ts(day, minute), "text": f"[12월 {day}일 추천공고] {count}건",
            "blocks": [], "reactions": reactions(*names)}


def card(day, number, score=4, *names, company=None):
    company = company or f"회사{day}-{number}"
    return {"ts": ts(day, 51), "text": "", "reactions": reactions(*names), "blocks": [
        {"type": "section", "text": {"text": f"*{company}*\n분석가"},
         "accessory": {"url": f"https://www.saramin.co.kr/view?rec_idx={day}{number:03}"}},
        {"type": "section", "fields": [{"text": f"*적합도*\n★ {score}/5" if score else "*마감*\n상시"}]},
    ]}


def labeled(*messages):
    return {row["posting_id"] for message in messages for row in collect.parse_message(message)}


class InspectTest(unittest.TestCase):
    def inspect(self, *messages, labels=None):
        return check.inspect_day(DAY, list(messages), labeled(*messages) if labels is None else labels)

    def test_normal_day(self):
        row = self.inspect(header(28, 2), card(28, 1, 5), card(28, 2, 3))
        self.assertEqual((row["status"], row["cards"], row["high_score"]), ("ok", 2, 1))

    def test_nothing_sent(self):
        self.assertEqual(self.inspect(header(27, 1), card(27, 1))["status"], "fail")

    def test_missing_card_score_and_label(self):
        row = self.inspect(header(28, 3), card(28, 1), card(28, 2, None), labels=set())
        self.assertEqual(row["status"], "warn")
        for text in ("3건 중 2건만", "점수 없는 공고 1건", "분류 안 된 공고 2건"):
            self.assertIn(text, row["issues"])

    def test_repeat_is_found_across_sites_within_a_week(self):
        old = card(27, 1, company="같은 회사")
        self.assertEqual(self.inspect(old, header(28, 1), card(28, 1, company="같은회사"))["repeated"], 1)

    def test_late(self):
        late = header(28, 1)
        late["ts"] = str(datetime(2026, 12, 28, 9, 40, tzinfo=KST).timestamp())
        self.assertIn("늦은 발송 (09:40)", self.inspect(late, card(28, 1))["issues"])


class AddedTest(unittest.TestCase):
    def added(self, day, *names):
        message = card(day, 9, None, *names)
        message["blocks"][0]["block_id"] = collect.ADDED_BLOCK
        return message

    def test_added_posting_is_not_a_recommendation(self):
        messages = [header(28, 1), card(28, 1), self.added(28, "star")]
        row = check.inspect_day(DAY, messages, labeled(*messages))
        self.assertEqual((row["status"], row["cards"]), ("ok", 1))
        self.assertEqual(len(collect.update_postings([], messages)), 1)
        self.assertEqual(collect.update_reactions([], messages, ""), [])

    def test_adding_recommended_posting_counts_as_star(self):
        sent, added = card(28, 9), self.added(28)
        first = collect.update_reactions([], [sent, added], "t")
        self.assertEqual([row["reaction"] for row in first], ["star"])
        # 추가를 ❌로 취소하면 관심도 거둔다.
        cancelled = collect.update_reactions(first, [sent, self.added(28, "x")], "t")
        self.assertTrue(cancelled[0]["removed_at"])

    def test_recent_added(self):
        now = datetime(2027, 1, 20, tzinfo=KST)
        old, cancelled, new = self.added(20), self.added(21, "x"), self.added(28)
        rows = collect.recent_added([header(28, 1), card(28, 1), old, cancelled, new], now)
        self.assertEqual([(row["msg_ts"], row["removed"]) for row in rows],
                         [(cancelled["ts"], True), (new["ts"], False)])


class AlertTest(unittest.TestCase):
    def test_rearm_schedules_before_deleting_and_keeps_other_messages(self):
        calls = []

        def fake(method, body):
            calls.append((method, body))
            return {"ok": True, "scheduled_messages": [
                {"id": "old", "text": "⚠️ [봇 점검] 지난 알림"}, {"id": "other", "text": "개인 예약"}]}

        with mock.patch.object(check, "call", fake):
            check.rearm_alerts(datetime(2026, 12, 28, 8, 55, tzinfo=KST))
        self.assertEqual([m for m, _ in calls], ["chat.scheduledMessages.list"]
                         + ["chat.scheduleMessage"] * 3 + ["chat.deleteScheduledMessage"])
        first = datetime.fromtimestamp(calls[1][1]["post_at"], KST)
        self.assertEqual(first, datetime(2026, 12, 29, 9, 30, tzinfo=KST))
        self.assertEqual(calls[-1][1]["scheduled_message_id"], "old")


class CollectTest(unittest.TestCase):
    def test_day_is_checked_only_by_check_mark(self):
        days = collect.update_days([], [header(28, 1, "white_check_mark"), header(29, 1, "eyes"),
                                        card(29, 1, 4, "eyes")])
        self.assertEqual([d["checked"] for d in days], ["1", "0"])

    def test_reactions(self):
        first = collect.update_reactions([], [card(28, 1, 4, "eyes"), card(28, 2, 4, "star")], "t")
        self.assertEqual([r["reaction"] for r in first], ["interest", "star"])
        # 반응을 지우면 지운 시각을 남기고, 메시지가 안 보이면 그대로 둔다.
        later = collect.update_reactions(first, [card(28, 1)], "t")
        self.assertTrue(later[0]["removed_at"])
        self.assertFalse(later[1]["removed_at"])

    def test_other_people_are_ignored(self):
        message = card(28, 1)
        message["reactions"] = reactions("eyes", user="someone")
        self.assertEqual(collect.update_reactions([], [message], "t"), [])


if __name__ == "__main__":
    unittest.main()
