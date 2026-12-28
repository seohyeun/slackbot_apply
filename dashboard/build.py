"""대시보드에 넣을 표 두 개(postings.json, skills.json)를 만든다.

python3 dashboard/build.py                      private/를 읽어 private/dashboard/에 저장
python3 dashboard/build.py --source 폴더 [폴더]   다른 폴더에서 읽기. 같은 파일이 여러 곳에 있으면 앞 폴더를 쓴다

- postings.json: 공고에 직무·산업 분류, 등록일, 마감일, 내 반응을 붙인 표
- skills.json: 공고가 언급한 역량 표. 낱말 규칙(SKILLS)으로 찾고, 한 공고에서 같은 역량은 한 번만 센다
"""

import argparse
import csv
import json
import re
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITES = ("saramin", "linkareer", "jobkorea", "wanted", "catch")

# 이름, 묶음, 찾는 낱말
SKILLS = [
    ("엑셀·스프레드시트", "도구", r"엑셀|excel|스프레드시트|google sheet|ms office|피벗"),
    ("PPT·워드·한글", "도구", r"ppt|파워포인트|powerpoint|\bword\b|hwp|한글·|·한글|ms office"),
    ("SQL", "도구", r"\bsql\b"),
    ("Python·통계 도구", "도구", r"python|spss|통계 분석 도구"),
    ("BI·웹 분석 도구", "도구", r"power bi|bi 툴|\bga4?\b|snowflake|tableau|데이터 툴"),
    ("생성형 AI 활용", "도구", r"\bai\b(?! 캐릭터)|chatgpt|바이브코딩"),
    ("데이터 분석·지표", "분석", r"데이터[^,;()]{0,14}(분석|근거|기반|추출|정제|가공|처리|검증|수집)|지표|kpi|데이터로|성과 분석|판매 분석|수치 분석|수치를|숫자|통계 분석"),
    ("매출·손익·정산", "분석", r"매출|손익|원가|정산|결산|실적|재무|회계"),
    ("시장·경쟁사 조사", "분석", r"시장 ?(조사|분석|리서치|이해)|시장·|·시장|경쟁사|리서치|트렌드|자료 (조사|검색|탐색)"),
    ("문제 해결·논리", "분석", r"논리|문제[^,;()]{0,12}(해결|정의|분석|파악|구조화|정리)|가설|구조화|해결책"),
    ("사업·전략 기획", "기획", r"사업계획|사업 ?기획|전략|신사업|사업개발|사업 개발"),
    ("서비스·상품 기획", "기획", r"서비스 기획|상품 ?기획|화면 설계|백로그|figma|템플릿 기획|상세페이지 기획|기획 산출물"),
    ("마케팅·광고·CRM", "실무", r"마케팅|crm|광고|sns|퍼포먼스|캠페인|프로모션|그로스"),
    ("영업·유통·MD", "실무", r"영업(?!이익)|\bmd\b|amd|유통|바잉|세일즈|sales"),
    ("문서·보고서 작성", "협업", r"문서|보고서|제안서|기획서|장표|글쓰기|글로 설명|보고자료"),
    ("소통·협업", "협업", r"소통|커뮤니케이션|협업|협의|조율|협상"),
    ("일정·프로젝트 관리", "협업", r"일정|우선순위|기한|프로젝트 (관리|리딩|운영|코디네이션|트래킹)"),
    ("외국어", "협업", r"영어|중국어|일본어|한/영"),
]
UNREADABLE = re.compile(r"링크에서 확인|읽지 못해")
EMPTY = re.compile(r"^(특별한 요건 없음|별도 기재 없음)?$")


def find(sources, name):
    return next((path for folder in sources if (path := folder / name).exists()), None)


def read(sources, name):
    path = find(sources, name)
    if path is None:
        return []
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def read_json(sources, name):
    path = find(sources, name)
    return json.loads(path.read_text(encoding="utf-8")) if path else []


def posting_id(url):
    site = next((s for s in SITES if s in url), None)
    numbers = re.findall(r"\d+", url)
    return f"{site}-{numbers[-1]}" if site and numbers else url


def details(sources):
    """아침 작업이 남긴 details/날짜.json: [{url, need, plus, posted, closes}]. 깨진 파일은 건너뛴다."""
    found = {}
    folder = find(sources, "details")
    for path in sorted(folder.glob("*.json")) if folder else []:
        try:
            for row in json.loads(path.read_text(encoding="utf-8")):
                found.setdefault(posting_id(row["url"]), row)
        except (ValueError, KeyError, TypeError) as error:
            print("건너뜀:", path.name, error)
    return found


def requirements(detail):
    """요건을 읽을 수 있었던 공고만 {공고 번호: (필요 요건, 우대사항)}으로 돌려준다."""
    texts = {}
    for key, row in detail.items():
        need, plus = row.get("need") or "", row.get("plus") or ""
        if need and not UNREADABLE.search(need) and not (EMPTY.match(need) and EMPTY.match(plus)):
            texts[key] = (need, plus)
    return texts


def deadline(text, sent):
    """'2026-12-31 (D-8)', '1/3 (D-10)' → ISO 날짜. 날짜가 없으면 빈 값."""
    if found := re.search(r"(\d{4})-(\d\d)-(\d\d)", text):
        return found[0]
    if found := re.search(r"(\d{1,2})/(\d{1,2})", text):
        month, day = int(found[1]), int(found[2])
        year = int(sent[:4]) + (month < int(sent[5:7]))
        return date(year, month, day).isoformat()
    return ""


def reaction_of(posting, marks, starred, checked):
    if marks & {"interest", "star", "like"} or starred:
        return "관심"
    # ✅로 다 봤다고 표시한 날의 무반응만 관심 없음으로 본다.
    if "dislike" in marks or (posting["first_sent_at"][:10] in checked and posting["is_card"] == "1"):
        return "관심 없음"
    return "반응 없음"


def posting_rows(sources, detail, has_text):
    labels = {row["posting_id"]: row for row in read(sources, "labels.csv")}
    checked = {row["sent_date"] for row in read(sources, "days.csv") if row["checked"] == "1"}
    starred = {posting_id(row["링크"]): row for row in read_json(sources, "starred.json")}
    marks = {}
    for row in read(sources, "reactions.csv"):
        if not row["removed_at"]:
            marks.setdefault(row["posting_id"], set()).add(row["reaction"])
    posted = {row["posting_id"]: row for row in read(sources, "posted.csv")}
    for key, row in detail.items():
        if re.fullmatch(r"\d{4}-\d\d-\d\d", row.get("posted") or ""):
            posted.setdefault(key, {"posted": row["posted"], "closes": deadline(row.get("closes") or "", row["posted"])})

    rows = []
    for p in read(sources, "postings.csv"):
        key, sent = p["posting_id"], p["first_sent_at"][:10]
        star, mark, label = starred.pop(key, {}), marks.get(key, set()), labels.get(key, {})
        original = posted.get(key, {"posted": "", "closes": ""})
        day = deadline(star.get("마감일") or "", sent) or deadline(p["deadline_text"], sent) or original["closes"]
        note = p["deadline_text"].split(" (D-")[0]
        if day:
            note = ""
        elif not note or "확인" in note:
            note = "채용 시 마감 또는 상시" if key in posted else "마감일 모름"
        rows.append({
            "id": key, "company": p["company"], "title": p["title"], "url": p["url"], "source": p["source"],
            "sent": sent, "posted": original["posted"], "deadline": day, "deadline_note": note,
            "job": label.get("job_category", "미분류"), "industry": label.get("industry", "미분류"),
            "fit": int(p["fit_score"]) if p["fit_score"] else None, "reason": p["fit_reason"],
            "reaction": reaction_of(p, mark, star, checked), "star": int(bool(star) or "star" in mark),
            "has_text": int(key in has_text)})
    for key, star in starred.items():  # 봇이 추천하지 않아 직접 추가한 공고
        fit = star.get("적합도")
        rows.append({
            "id": key, "company": star["회사"], "title": star["직무"], "url": star["링크"], "source": "직접 추가",
            "sent": star["추가일"], "posted": posted.get(key, {}).get("posted", ""),
            "deadline": deadline(star["마감일"], star["추가일"]), "deadline_note": star["마감일"],
            "job": "미분류", "industry": "미분류", "fit": fit if isinstance(fit, int) else None, "reason": "",
            "reaction": "관심", "star": 1, "has_text": int(key in has_text)})
    return rows


def skill_rows(postings, texts, weak=()):
    rows = []
    for p in postings:
        if p["id"] not in texts:
            continue
        need, plus = texts[p["id"]]
        for name, group, words in SKILLS:
            in_need, in_plus = (re.search(words, text, re.I | re.A) for text in (need, plus))
            if in_need or in_plus:
                rows.append({"id": p["id"], "skill": name, "group": group, "weak": int(name in weak),
                             "kind": "요건·업무" if in_need else "우대만",
                             "job": p["job"], "industry": p["industry"], "reaction": p["reaction"]})
    return rows


def build(sources):
    detail = details(sources)
    texts = requirements(detail)
    postings = posting_rows(sources, detail, texts)
    # weak_skills.json: 내 경험에 근거가 약한 역량 이름 목록. 개인 정보라 private/에만 둔다. 없어도 된다.
    return postings, skill_rows(postings, texts, read_json(sources, "weak_skills.json"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", nargs="+", type=Path, default=[ROOT / "private"])
    parser.add_argument("--out", type=Path, default=ROOT / "private/dashboard")
    args = parser.parse_args()
    postings, skills = build(args.source)
    args.out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("postings", postings), ("skills", skills)):
        (args.out / f"{name}.json").write_text(json.dumps({"rows": rows}, ensure_ascii=False), encoding="utf-8")
    print(f"공고 {len(postings)}건 (요건을 읽은 공고 {sum(p['has_text'] for p in postings)}건), 언급된 역량 {len(skills)}개")


if __name__ == "__main__":
    main()
