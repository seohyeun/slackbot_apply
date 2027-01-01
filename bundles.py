"""여러 직무를 한 공고로 묶은 공채를 사람인에서 찾는다.

python3 bundles.py            아직 보지 않은 공채를 출력한다
python3 bundles.py --done ID [ID ...]   읽고 판단한 공고를 기록해서 다음부터 빼낸다

직무 검색어로는 이런 공고를 못 찾는다. 제목이 "2027년 상반기 채용"처럼 직무 이름이 없고,
모집 직무는 이미지 안에만 있을 때가 많다. 등록일로 거르지 않고 접수 중인 공고를 모두 본다.
본문을 확인한 결과는 private/bundles-seen.json에 남겨서 다시 조회하지 않고, 출력하지 못한 공고는 다음 날로 넘긴다.

희망 직무와 검색 조건은 개인 구직 정보라 코드에 두지 않고 private/search.json에서 읽는다.
"""
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PRIVATE = Path(__file__).resolve().parent / "private"
SEEN = PRIVATE / "bundles-seen.json"
SITE = "https://www.saramin.co.kr/zf_user/"
AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36"
ROLE_LIMIT, IMAGE_LIMIT = 15, 5  # 하루에 출력할 공고 수. 마감이 빠른 것부터
# 제목 괄호 안이 직무가 아니라 회사 소개, 마감, 여러 직무 목록이면 지우고 판단한다.
ASIDE = re.compile("상장|그룹|계열|자회사|마감|~|증원|확장|신입|경력|[,/·]")
# 제목에서 회사 이름과 아래 낱말을 뺐을 때 남는 말이 없으면 직무를 묶은 공고로 본다.
COMMON = re.compile(
    r"\d+\s*(?:년도?|월|분기|차|Q|개월|명)?|[상하]반기|분기|신입|경력|사원|직원|인재|정규직|계약직|인턴십?|채용?(?:연계|전환|전제)형|전환형|연계형"
    r"|공개|공채|수시|정기|상시|대규모|대졸|채용|모집|공고|각|부문|분야|직무|전|별|및|관계사|계열사|그룹|주식회사|안내|[상하]반|년|월|1Q", re.I)


def settings():
    """{"searches": [공채 검색어], "roles": [희망 직무], "params": {사람인 검색 조건}}"""
    path = PRIVATE / "search.json"
    if not path.exists():
        raise SystemExit("설정이 없어요: private/search.json. docs/operations.md의 '설정'을 확인하세요.")
    return json.loads(path.read_text(encoding="utf-8"))


def role_pattern(words):
    """띄어쓰기와 대소문자가 달라도 같은 직무로 본다. 영문 약어가 다른 낱말의 일부면 세지 않는다."""
    spaced = (r"\s?".join(re.escape(part) for part in word.split()) for word in words)
    return re.compile(r"(?<![A-Za-z])(?:" + "|".join(spaced) + r")(?![A-Za-z])", re.I)


def fetch(path):
    request = urllib.request.Request(SITE + path, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=30) as file:
        return file.read().decode("utf-8", "replace")


def clean(text):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def is_bundle(title, company):
    text = re.sub(r"[(\[]([^)\]]*)[)\]]", lambda m: " " if ASIDE.search(m[1]) else f" {m[1]} ", title).replace("㈜", " ")
    for word in re.findall(r"[가-힣A-Za-z]{2,}", re.sub(r"\(.*?\)|㈜", " ", company)):
        text = re.sub(re.escape(word), " ", text, flags=re.I)
    if not re.search("채용|모집|공채", title):
        return False
    left = re.sub(r"[^가-힣A-Za-z]", "", COMMON.sub(" ", text))
    return len(left) <= 3


def parse(page):
    for item in page.split('class="item_recruit"')[1:]:
        number = re.search(r"rec_idx=(\d+)", item)
        title = re.search(r'job_tit">.*?title="([^"]*)"', item, re.S)
        company = re.search(r'corp_name.*?<a[^>]*>(.*?)</a>', item, re.S)
        if number and title and company:
            closes = re.search(r'class="date">([^<]*)', item)
            yield {"id": number[1], "company": clean(company[1]), "title": html.unescape(title[1]),
                   "closes": closes[1].strip() if closes else ""}


def search(word, params):
    time.sleep(1)
    query = urllib.parse.urlencode({"searchType": "search", "searchword": word, "recruitSort": "reg_dt",
                                    "recruitPageCount": 100, **params})
    try:
        return list(parse(fetch("search/recruit?" + query)))
    except OSError as error:
        print(f"검색 실패: {word} ({error})")
        return []


def roles(row, pattern):
    """본문 글에서 희망 직무 낱말을 찾는다. 글이 거의 없으면 이미지 공고다."""
    time.sleep(1)
    try:
        page = fetch("jobs/relay/view-detail?rec_idx=" + row["id"])
    except OSError as error:
        return {**row, "state": f"본문 읽기 실패 ({error})"}
    text = clean(re.sub(r"<(script|style).*?</\1>", " ", page, flags=re.S))
    found = sorted({" ".join(word.split()) for word in pattern.findall(text)})
    if found:
        state = "직무 후보: " + ", ".join(found)
    else:
        state = "이미지 공고, 직무 확인 필요" if len(text) < 600 and "<img" in page else ""
    return {**row, "state": state}


def save(seen):
    SEEN.write_text(json.dumps(seen, ensure_ascii=False, indent=0), encoding="utf-8")


def closing(row):
    found = re.search(r"(\d+)/(\d+)", row["closes"])
    if not found:
        return 999
    month, day = int(found[1]), int(found[2])
    return ((month - time.localtime().tm_mon) % 12) * 31 + day


def main():
    # 공고 번호 → 본문 확인 결과. 빈 문자열은 희망 직무가 없거나 이미 판단한 공고다.
    seen = json.loads(SEEN.read_text(encoding="utf-8")) if SEEN.exists() else {}
    if sys.argv[1:2] == ["--done"]:
        save({**seen, **dict.fromkeys(sys.argv[2:], "")})
        print(f"기록 {len(sys.argv) - 2}건")
        return
    config = settings()
    pattern = role_pattern(config["roles"])
    with ThreadPoolExecutor(3) as pool:
        rows = {row["id"]: row for found in pool.map(lambda word: search(word, config["params"]), config["searches"]) for row in found}
        bundles = [row for row in rows.values() if is_bundle(row["title"], row["company"])]
        read = list(pool.map(lambda row: roles(row, pattern), [row for row in bundles if row["id"] not in seen]))
    seen.update({row["id"]: row["state"] for row in read if "실패" not in row["state"]})
    save(seen)
    left = sorted(({**row, "state": seen[row["id"]]} for row in bundles if seen.get(row["id"])), key=closing)
    image = [row for row in left if row["state"].startswith("이미지")]
    role = [row for row in left if row not in image]
    for row in role[:ROLE_LIMIT] + image[:IMAGE_LIMIT]:
        print(f"{row['id']} | {row['company']} | {row['title']} | {row['closes']} | {row['state']}")
    failed = sum("실패" in row["state"] for row in read)
    print(f"검색 {len(rows)}건, 공채 {len(bundles)}건, 새로 확인 {len(read)}건(실패 {failed}건), "
          f"다음으로 넘김 {max(len(role) - ROLE_LIMIT, 0) + max(len(image) - IMAGE_LIMIT, 0)}건")


if __name__ == "__main__":
    main()
