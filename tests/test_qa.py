import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_bot import card, header, ts  # noqa: E402

import qa_data  # noqa: E402
import qa_reply  # noqa: E402


class DataTest(unittest.TestCase):
    def setUp(self):
        self.db = qa_data.build_database([header(28, 2, "white_check_mark"), card(28, 1, 5, "eyes"),
                                          card(28, 2, 3)])
        self.addCleanup(self.db.close)

    def test_deadline_date(self):
        for text, expected in {"1/5 (D-8)": "2027-01-05", "12/31 (D-3)": "2026-12-31",
                               "2027-01-03 (D-6)": "2027-01-03", "12/27": "2026-12-27", "1월 9일": "2027-01-09",
                               "상시": None, "채용 시 마감": None, "2/30": None}.items():
            self.assertEqual(qa_data.deadline_date(text, "2026-12-28"), expected, text)

    def test_postings_reactions_and_days(self):
        result = qa_data.run_query(self.db, "SELECT company, fit_score, sent_date, checked FROM postings "
                                            "JOIN reactions USING (posting_id) JOIN days USING (sent_date)")
        self.assertEqual(result, "company | fit_score | sent_date | checked\n회사28-1 | 5 | 2026-12-28 | 1")

    def test_only_reading_is_allowed(self):
        for sql in ("DELETE FROM postings", "DROP TABLE postings", "ATTACH 'x.db' AS x", "PRAGMA user_version",
                    "SELECT 1; SELECT 2", "SELEC 1", ""):
            self.assertIn("SQL 오류", qa_data.run_query(self.db, sql), sql)
        self.assertIn("2", qa_data.run_query(self.db, "SELECT COUNT(*) FROM postings"))

    def test_slow_query_is_stopped(self):
        with mock.patch.object(qa_data, "MAX_STEPS", 0):
            slow = "SELECT COUNT(*) FROM " + ", ".join(f"postings p{i}" for i in range(18))
            self.assertIn("SQL 오류", qa_data.run_query(self.db, slow))

    def test_long_result_says_there_is_more(self):
        with mock.patch.object(qa_data, "MAX_ROWS", 1):
            self.assertIn("더 있어요", qa_data.run_query(self.db, "SELECT * FROM postings"))

    def test_only_daily_threads_are_read(self):
        day, other = {**header(28, 1), "reply_count": 1}, {"ts": ts(28, 59), "text": "질문", "reply_count": 3}
        with mock.patch.object(qa_data, "fetch_pages", side_effect=[[other, day], [day, card(28, 1)]]) as fetch:
            self.assertEqual(qa_data.fetch_postings(), [other, day, card(28, 1)])
        self.assertEqual(fetch.call_args.kwargs, {"ts": day["ts"]})


class ReplyTest(unittest.TestCase):
    def test_thread_has_only_what_came_before_the_question(self):
        messages = [header(28, 1), card(28, 1), {"ts": ts(28, 55), "bot_id": "B", "text": "이전 답"},
                    {"ts": ts(28, 58), "user": "U", "text": "이 공고는?"}]
        text = qa_reply.thread_text(messages, ts(28, 58))
        for part in ("추천공고", "[공고] 회사28-1 : 분석가", "apply-bot: 이전 답"):
            self.assertIn(part, text)
        self.assertNotIn("이 공고는?", text)

    def test_answer_replaces_waiting_message(self):
        with mock.patch.object(qa_reply, "call") as call, mock.patch("sys.stdin", io.StringIO("답\n")):
            with mock.patch("builtins.print"):
                qa_reply.main(["answer", "C", "9"])
        call.assert_called_once_with("chat.update", {"channel": "C", "ts": "9", "text": "답"})

    def test_bold_next_to_letters(self):
        for text, expected in {
            "그중 *3건이 오늘 마감*이에요. 끝": "그중 *3건이 오늘 마감이에요*. 끝",
            "*카카오*와 *네이버*는": "*카카오와* *네이버는*",
            "총*3건*": "*총3건*",
            "*<https://a.kr/x|회사 : 직무>*예요": "*<https://a.kr/x|회사 : 직무>예요*",
            "*오늘(12/28) 마감*\n• 공고": "*오늘(12/28) 마감*\n• 공고",
            "<https://a.kr/*b*c|공고> `*a*b` 3 * 4 * 5": "<https://a.kr/*b*c|공고> `*a*b` 3 * 4 * 5",
        }.items():
            self.assertEqual(qa_reply.fix_bold(text), expected)

    def test_empty_answer_is_not_sent(self):
        with mock.patch.object(qa_reply, "call") as call, mock.patch("sys.stdin", io.StringIO(" ")):
            self.assertRaises(SystemExit, qa_reply.main, ["answer", "C", "9"])
        call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
