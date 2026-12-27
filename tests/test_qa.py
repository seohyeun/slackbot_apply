import json
import sys
import threading
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_bot import card, header, ts  # noqa: E402

import qa_data  # noqa: E402
from slack_api import KST  # noqa: E402

try:
    import anthropic
    import qa_answer
    import qa_bot
except ImportError:  # 질의응답 패키지를 설치하지 않은 환경에서는 이 부분만 건너뛴다
    anthropic = None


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

    def test_refresh_reads_only_recent_messages_and_keeps_old_ones(self):
        data = qa_data.SlackData()
        with mock.patch.object(qa_data, "fetch_postings", side_effect=[[card(1, 1)], [card(28, 1)]]) as fetch:
            data.database()
            data.database()
            self.assertEqual(fetch.call_count, 1)
            data.loaded_at -= qa_data.REFRESH_SECONDS + 1
            db = data.database()
        self.assertEqual(fetch.call_args_list[0].kwargs, {})
        self.assertIn("oldest", fetch.call_args_list[1].kwargs)
        self.assertIn("2", qa_data.run_query(db, "SELECT COUNT(*) FROM postings"))


class FakeClaude(BaseHTTPRequestHandler):
    """정해 둔 응답을 차례로 돌려주는 가짜 Claude API."""

    def do_POST(self):
        self.server.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        content, stop_reason = self.server.replies.pop(0)
        body = json.dumps({"id": "msg_1", "type": "message", "role": "assistant", "model": "m",
                           "content": content, "stop_reason": stop_reason, "stop_sequence": None,
                           "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(anthropic, "requirements.txt를 설치해야 실행돼요")
class AnswerTest(unittest.TestCase):
    def ask(self, *replies):
        server = HTTPServer(("127.0.0.1", 0), FakeClaude)
        server.replies, server.requests = list(replies), []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        http = anthropic.DefaultHttpxClient(trust_env=False)
        client = anthropic.Anthropic(api_key="t", base_url=f"http://127.0.0.1:{server.server_port}", http_client=http)
        db = qa_data.build_database([card(28, 1, 5)])
        return qa_answer.answer(client, db, "5점 공고는?", now=datetime(2026, 12, 28, tzinfo=KST)), server.requests

    def test_query_result_goes_back_to_claude(self):
        call = {"type": "tool_use", "id": "toolu_1", "name": "query_postings",
                "input": {"sql": "SELECT company FROM postings WHERE fit_score = 5"}}
        text, requests = self.ask(([call], "tool_use"), ([{"type": "text", "text": "회사28-1이에요."}], "end_turn"))
        self.assertEqual(text, "회사28-1이에요.")
        self.assertIn("2026-12-28 월요일", json.dumps(requests[0]["messages"], ensure_ascii=False))
        self.assertIn("회사28-1", json.dumps(requests[1]["messages"], ensure_ascii=False))

    def test_refusal_and_cut_off_answer(self):
        self.assertIn("답할 수 없어요", self.ask(([], "refusal"))[0])
        self.assertIn("끝까지", self.ask(([{"type": "text", "text": "중간"}], "max_tokens"))[0])


@unittest.skipUnless(anthropic, "requirements.txt를 설치해야 실행돼요")
class MentionTest(unittest.TestCase):
    def mention(self, text, user="U", **extra):
        slack = mock.Mock()
        slack.chat_postMessage.return_value = {"ts": "9"}
        slack.conversations_replies.return_value = {"messages": [
            header(28, 1), card(28, 1), {"ts": ts(28, 55), "user": "B", "text": "이전 답"},
            {"ts": ts(28, 58), "user": "U", "text": text}]}
        event = {"user": user, "channel": "C", "ts": ts(28, 58), "text": text, **extra}
        with mock.patch.object(qa_bot, "answer", return_value="답") as answer:
            qa_bot.handle_mention(event, slack, None, mock.MagicMock(), "B")
        return slack, answer

    def test_answer_replaces_waiting_message_in_thread(self):
        slack, answer = self.mention("<@B> 마감 임박 공고?")
        self.assertEqual(answer.call_args.args[2:], ("마감 임박 공고?", ""))
        self.assertEqual(slack.chat_postMessage.call_args.kwargs["thread_ts"], ts(28, 58))
        slack.chat_update.assert_called_once_with(channel="C", ts="9", text="답")

    def test_thread_is_passed_without_the_question_itself(self):
        _, answer = self.mention("<@B> 이 공고는?", thread_ts=ts(28, 50))
        thread = answer.call_args.args[3]
        for part in ("추천공고", "[공고] 회사28-1 : 분석가", "applybot: 이전 답"):
            self.assertIn(part, thread)
        self.assertNotIn("이 공고는?", thread)

    def test_other_people_are_ignored(self):
        slack, answer = self.mention("<@B> 안녕", user="someone")
        slack.chat_postMessage.assert_not_called()
        answer.assert_not_called()

    def test_empty_question_gets_help_without_calling_claude(self):
        slack, answer = self.mention("<@B>")
        self.assertEqual(slack.chat_postMessage.call_args.kwargs["text"], qa_bot.HELP)
        answer.assert_not_called()

    def test_failure_is_reported_in_slack(self):
        slack = mock.Mock()
        slack.chat_postMessage.return_value = {"ts": "9"}
        data = mock.Mock()
        data.database.side_effect = SystemExit("슬랙 실패")
        with mock.patch("traceback.print_exc"):
            qa_bot.handle_mention({"user": "U", "channel": "C", "ts": "1", "text": "<@B> 질문"}, slack, None, data, "B")
        self.assertIn("문제가 생겨", slack.chat_update.call_args.kwargs["text"])


if __name__ == "__main__":
    unittest.main()
