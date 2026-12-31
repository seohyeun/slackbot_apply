"""⭐ 관심 공고 캘린더 캔버스를 starred.json으로 다시 그린다. 맨 아래에는 📮 지원현황 표가 있다.

python3 canvas.py --status-file now.md                  캘린더를 다시 그리고 지원현황은 그대로 둔다
python3 canvas.py --status-file now.md --submitted URL [URL ...]
                                                        제출한 공고를 위에서 빼고 지원현황 표에 넣는다
python3 canvas.py --status-file now.md --restore URL    잘못 옮긴 공고를 위로 되돌린다
--dry-run                                               파일과 슬랙을 바꾸지 않고 결과만 출력

now.md는 지금 캔버스의 "## 📮 지원현황" 제목부터 끝까지의 글이다. 캔버스 전체를 다시 쓰기 때문에
사용자가 고친 진행 상태와 메모를 지키려면 꼭 필요하다. 캔버스에 이 제목이 없을 때만 생략한다.
"""
import argparse
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from slack_api import KST, PRIVATE, call, setting

TITLE = "## 📮 지원현황"
LIST = PRIVATE / "starred.json"  # 관심 공고 목록. 제출한 공고에는 "제출일"이 붙는다
KEEP_DAYS = 14
HEAD = "| 옮긴 날 | 회사 : 직무 | 마감일 | 진행 상태 | 메모 | 공고 |"
LINE = "| --- | --- | --- | --- | --- | --- |"
NOTE = "위에서 체크한 공고가 매일 아침 여기로 옮겨져요. 진행 상태와 메모는 직접 고쳐도 그대로 남아요."


def due(row):
    found = re.search(r"\d{4}-\d\d-\d\d", str(row["마감일"]))
    return date.fromisoformat(found[0]) if found else None


def day(d):
    return f"{d} ({'월화수목금토일'[d.weekday()]})"


def name(row):
    return f"{'📌 ' if row.get('추가방식') == '직접' else ''}{row['회사']} : {row['직무']}"


def stars(row):
    return "★" * row["적합도"] if isinstance(row["적합도"], int) else str(row["적합도"])


def box(row, prefix=""):
    fit = f" ★{row['적합도']}" if isinstance(row["적합도"], int) else ""
    return f"- [ ] {prefix}[{name(row)}]({row['링크']}){fit}"


def calendar(rows, today):
    rows = [r for r in rows if not r.get("제출일")]
    dated = sorted((r for r in rows if due(r)), key=due)
    soon = [r for r in dated if today <= due(r) <= today + timedelta(days=7)]
    later = [r for r in dated if due(r) > today + timedelta(days=7)]
    past = [r for r in dated if today - timedelta(days=KEEP_DAYS) <= due(r) < today]
    unknown = [r for r in rows if not due(r)]
    out = [f"제출한 공고는 네모 칸에 체크하세요. 다음 날 아침 맨 아래 📮 지원현황으로 옮겨져요.", "",
           f"_마지막 업데이트: {today}_", "", "## 📅 이번 주 마감", ""]
    if not soon:
        out += [f"이번 주(~{today + timedelta(days=7):%m/%d}) 마감인 관심 공고는 없어요.", ""]
    for d in sorted({due(r) for r in soon}):
        out += [f"### {d.month}/{d.day} ({'월화수목금토일'[d.weekday()]})", "", *[box(r) for r in soon if due(r) == d], ""]
    if later or unknown:
        out += ["## ⏳ 그 뒤 마감", "", *[box(r, f"{due(r).month}/{due(r).day} ") for r in later],
                *[box(r, "마감일 확인 필요 ") for r in unknown], ""]
    out += ["## 🗓️ 전체 관심 공고", ""]
    active = soon + later + unknown
    if active:
        out += ["| 마감일 | D-day | 회사 : 직무 | 적합도 | 자소서 | 공고 링크 |", LINE]
        for r in active:
            left = (due(r) - today).days if due(r) else None
            dday = "-" if left is None else "D-day" if left == 0 else f"D-{left}"
            out.append(f"| {day(due(r)) if due(r) else r['마감일']} | {dday} | {name(r)} | {stars(r)} "
                       f"| {r.get('자소서_상태', '정리 전')} | [공고]({r['링크']}) |")
    else:
        out.append("지금 진행 중인 관심 공고가 없어요." if rows else "아직 ⭐ 단 공고가 없어요")
    if past:
        out += ["", "## ✅ 마감 지난 공고", "", *[box(r, f"{due(r).month}/{due(r).day} ") for r in past]]
    return "\n".join(out) + "\n"


def status_problem(now, done):
    """캔버스를 덮어써도 되는지 본다. 문제가 있으면 이유를 돌려준다."""
    if now and not now.lstrip().startswith(TITLE):
        return f"--status-file은 '{TITLE}' 제목부터 시작해야 해요."
    # 옮긴 공고가 있는데 글이 없거나 하나도 안 보이면 잘못 읽은 것이다. 덮어쓰면 메모가 지워진다.
    if done and not any(u in now for u in done):
        return "지금 지원현황 글(--status-file)이 없거나 기존 공고가 안 보여요. 캔버스를 다시 읽어 주세요."
    return ""


def status_text(now, new, gone, today):
    """지금 지원현황 글에 새 줄을 더하고 되돌린 공고의 줄만 뺀다. 표가 없으면 새로 만든다."""
    lines = now.strip().splitlines()
    if lines and "지원현황" in lines[0] and lines[0].startswith("#"):
        lines.pop(0)
    lines = [l for l in lines if not any(f"({u})" in l for u in gone)]
    rows = [f"| {day(today)} | {name(r)} | {day(due(r)) if due(r) else r['마감일']} | 제출 완료 |  | [공고]({r['링크']}) |" for r in new]
    at = next((i for i, l in enumerate(lines) if re.fullmatch(r"\|(\s*:?-+:?\s*\|)+\s*", l.strip())), None)
    if at is not None:
        lines[at + 1:at + 1] = rows
    elif rows:
        lines = (lines or [NOTE]) + ["", HEAD, LINE] + rows
    return TITLE + "\n\n" + ("\n".join(lines).strip() or NOTE) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--submitted", nargs="+", default=[])
    parser.add_argument("--status-file")
    parser.add_argument("--restore", nargs="+", default=[])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    today = datetime.now(KST).date()
    rows = json.loads(LIST.read_text(encoding="utf-8"))
    links = {r["링크"]: r for r in rows}
    if wrong := [u for u in args.submitted + args.restore if u not in links]:
        raise SystemExit(f"starred.json에 없는 링크: {wrong}")

    done = {r["링크"] for r in rows if r.get("제출일")}
    now = Path(args.status_file).read_text(encoding="utf-8") if args.status_file else ""
    if problem := status_problem(now, done):
        raise SystemExit(problem)
    new = [links[u] for u in dict.fromkeys(args.submitted) if u not in done]
    for r in new:
        r["제출일"] = today.isoformat()
    for u in args.restore:
        links[u].pop("제출일", None)
    # 제출한 공고는 마감이 지나도 지우지 않는다.
    rows = [r for r in rows if r.get("제출일") or not due(r) or due(r) >= today - timedelta(days=KEEP_DAYS)]
    text = calendar(rows, today) + "\n" + status_text(now, [r for r in new if r["링크"] not in now], args.restore, today)

    if args.dry_run:
        print(text)
        return
    if now:
        (PRIVATE / "status-backup.md").write_text(now, encoding="utf-8")
    call("canvases.edit", {"canvas_id": setting("SLACK_CANVAS_ID"), "changes": [
        {"operation": "replace", "document_content": {"type": "markdown", "markdown": text}}]})
    LIST.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"캘린더 갱신, 지원현황으로 옮긴 공고 {len(new)}건")


if __name__ == "__main__":
    main()
