"""가상 공고로 대시보드를 만들어 본다. 실제 공고와 반응은 쓰지 않는다.

python3 dashboard/preview.py    dashboard/preview.html을 만든다. 브라우저로 열면 된다(인터넷 연결 필요)

page.html은 Claude 아티팩트 안에서 돌아가는 화면이라, 아티팩트가 주는 기능(dash)을 preview.js로 흉내 낸다.
"""

import csv
import json
import random
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from build import build

HERE = Path(__file__).resolve().parent
TODAY = datetime.now(timezone(timedelta(hours=9))).date()  # 한국 날짜
JOBS = {  # 직무: (직무명, 자주 나오는 요건)
    "데이터분석": ("데이터 분석가", ["SQL로 데이터 추출", "Python 활용", "지표 설계", "Tableau 대시보드"]),
    "사업·전략기획": ("사업기획 담당자", ["사업계획 수립", "시장 조사", "보고서 작성", "엑셀 활용"]),
    "서비스기획·PM": ("서비스 기획자", ["서비스 기획", "Figma 화면 설계", "데이터 기반 의사결정", "개발팀과 협업"]),
    "그로스·마케팅": ("그로스 마케팅 담당자", ["CRM 캠페인 운영", "GA4 활용", "가설 수립", "AI 도구 활용"]),
    "운영·지원": ("서비스 운영 매니저", ["일정 관리", "엑셀 활용", "유관부서와 소통", "매출 정산"]),
    "영업·MD": ("온라인 MD", ["유통 채널 이해", "프로모션 기획", "매출 분석", "협상 능력"]),
}
COMMON = ["원활한 커뮤니케이션", "엑셀 활용", "비즈니스 영어", "PPT 보고 자료 작성", "문제 해결 능력", "데이터 분석 경험"]
INDUSTRIES = ["플랫폼·이커머스", "IT·클라우드", "금융·핀테크", "패션·뷰티", "콘텐츠·게임", "제조·유통"]


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_sample(folder, count=72):
    """실제 원본과 같은 형식의 가상 파일을 만든다. 같은 날에는 늘 같은 결과가 나온다."""
    pick = random.Random(7)
    postings, labels, reactions, details = [], [], [], []
    for i in range(count):
        job = pick.choice(list(JOBS))
        title, words = JOBS[job]
        sent = TODAY - timedelta(days=9 - i * 10 // count)
        url = f"https://example.com/jobs/{i + 1}"
        closes = "" if pick.random() < 0.25 else (sent + timedelta(days=pick.randint(9, 38))).isoformat()
        postings.append({"posting_id": url, "company": f"가상회사 {i + 1:02}", "title": title, "source": "예시",
                         "url": url, "first_sent_at": f"{sent}T08:50:00+09:00", "is_card": 1,
                         "fit_score": pick.choice([3, 3, 3, 4, 4, 5]), "fit_reason": "",
                         "deadline_text": closes or pick.choice(["상시", "채용 시 마감"])})
        labels.append({"posting_id": url, "job_category": job, "industry": pick.choice(INDUSTRIES)})
        if mark := pick.choices(["", "interest", "dislike"], [70, 12, 18])[0]:
            reactions.append({"posting_id": url, "reaction": mark, "first_seen_at": "", "removed_at": ""})
        details.append({"url": url, "need": ", ".join(pick.sample(words, 2) + pick.sample(COMMON, 2)),
                        "plus": ", ".join(pick.sample(words + COMMON, 2)),
                        "posted": (sent - timedelta(days=pick.randint(0, 6))).isoformat(), "closes": closes})
    write_csv(folder / "postings.csv", postings)
    write_csv(folder / "labels.csv", labels)
    write_csv(folder / "reactions.csv", reactions)
    (folder / "details").mkdir()
    (folder / "details/sample.json").write_text(json.dumps(details, ensure_ascii=False), encoding="utf-8")


def main():
    with tempfile.TemporaryDirectory() as folder:
        write_sample(Path(folder))
        postings, skills = build([Path(folder)])
    page, script = (HERE / "page.html").read_text(encoding="utf-8").split("<script>")
    data = json.dumps({"postings": postings, "skills": skills}, ensure_ascii=False).replace("</", "<\\/")
    shim = (HERE / "preview.js").read_text(encoding="utf-8")
    html = f"""<!DOCTYPE html>
<html lang="ko">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width">
<title>채용공고 분석 대시보드 (가상 데이터)</title>
<script src="https://cdn.jsdelivr.net/npm/d3@7.9.0/dist/d3.min.js"></script>
<div class="preview-note">가상 데이터로 만든 미리보기</div>
{page}
<script>const SAMPLE = {data};
{shim}</script>
<script>{script}
<script>dash.redraw();</script>
</html>
"""
    out = HERE / "preview.html"
    out.write_text(html, encoding="utf-8")
    print("만듦:", out)


if __name__ == "__main__":
    main()
