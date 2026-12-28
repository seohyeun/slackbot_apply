import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dashboard"))

import build  # noqa: E402
import preview  # noqa: E402


def posting(key="saramin-1", job="데이터분석"):
    return {"id": key, "job": job, "industry": "IT", "reaction": "반응 없음"}


def skills(need, plus="", **options):
    rows = build.skill_rows([posting()], {"saramin-1": (need, plus)}, **options)
    return {row["skill"]: row for row in rows}


class Deadline(unittest.TestCase):
    def test_reads_both_formats(self):
        self.assertEqual(build.deadline("2026-12-31 (D-8)", "2026-12-23"), "2026-12-31")
        self.assertEqual(build.deadline("12/30 (D-2)", "2026-12-28"), "2026-12-30")

    def test_month_before_sent_month_is_next_year(self):
        self.assertEqual(build.deadline("1/3 (D-10)", "2026-12-24"), "2027-01-03")

    def test_no_date(self):
        self.assertEqual(build.deadline("채용 시 마감", "2026-12-24"), "")


class Skills(unittest.TestCase):
    def test_word_beside_korean(self):
        self.assertIn("SQL", skills("SQL로 데이터 추출"))

    def test_operating_profit_is_not_sales(self):
        self.assertNotIn("영업·유통·MD", skills("영업이익 분석"))
        self.assertIn("영업·유통·MD", skills("영업 지원"))

    def test_counts_once_and_prefers_requirement(self):
        rows = build.skill_rows([posting()], {"saramin-1": ("SQL, SQL", "SQL")})
        self.assertEqual([(row["skill"], row["kind"]) for row in rows], [("SQL", "요건·업무")])
        self.assertEqual(skills("엑셀", "SQL")["SQL"]["kind"], "우대만")

    def test_weak_mark_only_from_private_list(self):
        self.assertEqual(skills("SQL")["SQL"]["weak"], 0)
        self.assertEqual(skills("SQL", weak=["SQL"])["SQL"]["weak"], 1)


class Reaction(unittest.TestCase):
    row = {"first_sent_at": "2026-12-28T08:50:00+09:00", "is_card": "1"}

    def test_no_reaction_counts_only_on_checked_day(self):
        self.assertEqual(build.reaction_of(self.row, set(), {}, {"2026-12-28"}), "관심 없음")
        self.assertEqual(build.reaction_of(self.row, set(), {}, set()), "반응 없음")

    def test_interest(self):
        self.assertEqual(build.reaction_of(self.row, {"interest"}, {}, {"2026-12-28"}), "관심")


class Preview(unittest.TestCase):
    def test_sample_builds_without_private_files(self):
        with tempfile.TemporaryDirectory() as folder:
            preview.write_sample(Path(folder), count=20)
            postings, rows = build.build([Path(folder)])
        self.assertEqual(len(postings), 20)
        self.assertTrue(all(p["posted"] and p["has_text"] for p in postings))
        self.assertTrue(rows)


if __name__ == "__main__":
    unittest.main()
