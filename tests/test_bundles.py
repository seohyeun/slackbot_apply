import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import bundles  # noqa: E402

ITEM = """<div class="item_recruit" value="{0}"><h2 class="job_tit"><a href="/view?rec_idx={0}" title="{1}"></a></h2>
<span class="date">~ 01/{2}(금)</span><strong class="corp_name"><a href="#">(주)가나다</a></strong></div>"""


class Title(unittest.TestCase):
    def test_title_without_a_role_is_a_bundle(self):
        for title in ("2027년 상반기 채용전제형 인턴 및 1Q 경력직 채용(~1/3)", "각 부문별 신입/경력 채용",
                      "[코스닥 상장사] 가나다 2027년 신입사원 공개채용", "㈜가나다 수시채용 (생산/영업/지원)"):
            self.assertTrue(bundles.is_bundle(title, "(주)가나다"), title)

    def test_title_with_one_role_is_not_a_bundle(self):
        for title in ("물류 담당 직원 채용", "가나다 콘텐츠 마케터 채용연계형 인턴", "2027 상반기 정규직 채용 (연구개발)"):
            self.assertFalse(bundles.is_bundle(title, "(주)가나다"), title)


class Roles(unittest.TestCase):
    def state(self, page):
        with mock.patch.object(bundles, "fetch", return_value=page), mock.patch.object(bundles.time, "sleep"):
            return bundles.roles({"id": "1"}, bundles.role_pattern(["재고 관리", "QA"]))["state"]

    def test_finds_roles_regardless_of_spacing(self):
        self.assertEqual(self.state("<p>모집 부문: 재고관리, 생산</p>"), "직무 후보: 재고관리")

    def test_abbreviation_inside_a_word_is_ignored(self):
        self.assertEqual(self.state("<p>AQAB</p>"), "")

    def test_image_only_posting_is_kept_for_checking(self):
        self.assertIn("이미지 공고", self.state('<img src="a.png">'))


class Run(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.pages = []
        titles = [(n, "각 부문 채용", n + 10) for n in range(1, 4)]
        listing = "".join(ITEM.format(*row) for row in titles)

        def fetch(path):
            self.pages.append(path)
            return listing if path.startswith("search") else "<p>재고관리</p>"

        config = {"searches": ["각 부문 채용"], "roles": ["재고 관리"], "params": {}}
        for patch in (mock.patch.object(bundles, "SEEN", Path(folder.name) / "seen.json"),
                      mock.patch.object(bundles, "settings", return_value=config),
                      mock.patch.object(bundles, "fetch", fetch), mock.patch.object(bundles.time, "sleep"),
                      mock.patch.object(bundles, "ROLE_LIMIT", 2)):
            patch.start()
            self.addCleanup(patch.stop)

    def run_main(self, *args):
        with mock.patch.object(sys, "argv", ["bundles.py", *args]), mock.patch("builtins.print") as printed:
            bundles.main()
        return [call.args[0] for call in printed.call_args_list]

    def test_overflow_and_done_postings(self):
        first = self.run_main()
        self.assertEqual([line.split(" | ")[0] for line in first[:-1]], ["1", "2"])
        self.assertIn("다음으로 넘김 1건", first[-1])
        self.run_main("--done", "1", "2")
        self.pages.clear()
        second = self.run_main()
        self.assertEqual([line.split(" | ")[0] for line in second[:-1]], ["3"])
        self.assertEqual(len(self.pages), 1)  # 본문은 다시 조회하지 않는다


if __name__ == "__main__":
    unittest.main()
