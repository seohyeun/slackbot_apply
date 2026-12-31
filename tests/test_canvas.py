import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import canvas  # noqa: E402

TODAY = date(2026, 12, 31)
LINK = "https://example.com/{}"


def posting(number, due, **extra):
    return {"회사": f"회사{number}", "직무": "분석", "링크": LINK.format(number), "마감일": due, "적합도": 4, **extra}


NOW = f"""## 📮 지원현황

내가 쓴 글

|옮긴 날|회사 : 직무|마감일|진행 상태|메모|공고|
|  ---  |  ---  |  ---  |  ---  |  ---  |  ---  |
|2026-12-30 (수)|회사1 : 분석|2026-12-30 (수)|서류 합격|면접 1/5|[공고]({LINK.format(1)})|
"""


class Calendar(unittest.TestCase):
    def test_submitted_posting_is_not_listed(self):
        text = canvas.calendar([posting(1, "2027-01-02", 제출일="2026-12-31"), posting(2, "2027-01-02")], TODAY)
        self.assertNotIn("회사1", text)
        self.assertIn(f"- [ ] [회사2 : 분석]({LINK.format(2)}) ★4", text)

    def test_every_open_posting_has_one_checkbox(self):
        rows = [posting(1, "2026-12-31"), posting(2, "2027-02-01"), posting(3, "상시"), posting(4, "2026-12-20")]
        text = canvas.calendar(rows, TODAY)
        for number in range(1, 5):
            self.assertEqual(sum(l.startswith("- [ ]") and f"회사{number} " in l for l in text.splitlines()), 1)


class Status(unittest.TestCase):
    def test_keeps_what_user_wrote(self):
        text = canvas.status_text(NOW, [posting(2, "2027-01-02")], [], TODAY)
        for line in NOW.strip().splitlines():
            self.assertIn(line, text)
        self.assertLess(text.index("회사2"), text.index("회사1"))

    def test_no_change_without_new_posting(self):
        self.assertEqual(canvas.status_text(NOW, [], [], TODAY), NOW)

    def test_first_posting_makes_table(self):
        text = canvas.status_text("", [posting(1, "상시")], [], TODAY)
        self.assertIn(canvas.HEAD, text)
        self.assertIn("| 상시 | 제출 완료 |", text)

    def test_restore_removes_only_that_line(self):
        text = canvas.status_text(NOW, [], [LINK.format(1)], TODAY)
        self.assertNotIn("회사1", text)
        self.assertIn("내가 쓴 글", text)

    def test_refuses_to_overwrite_misread_status(self):
        done = {LINK.format(1)}
        self.assertEqual(canvas.status_problem(NOW, done), "")
        self.assertTrue(canvas.status_problem("", done))
        self.assertTrue(canvas.status_problem("## 📮 지원현황", done))
        self.assertTrue(canvas.status_problem("다른 글", set()))


if __name__ == "__main__":
    unittest.main()
