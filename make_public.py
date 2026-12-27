"""private/의 원본에서 회사와 공고를 알아볼 수 있는 값을 빼고 data/에 저장한다."""

import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent


def read(name):
    with (HERE / "private" / name).open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def write(name, fields, rows):
    with (HERE / "data" / name).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


postings = read("postings.csv")
# 원래 공고 번호로는 채용 사이트에서 회사를 찾을 수 있어서, 보낸 순서대로 새 번호를 붙인다.
new_id = {row["posting_id"]: f"p{i:04}" for i, row in enumerate(postings, 1)}


def renumber(rows):
    return [{**row, "posting_id": new_id[row["posting_id"]]} for row in rows]


write("postings.csv", ["posting_id", "source", "first_sent_at", "is_card", "fit_score"],
      renumber(postings))
write("reactions.csv", ["posting_id", "reaction", "first_seen_at", "removed_at"],
      sorted(renumber(read("reactions.csv")), key=lambda row: row["posting_id"]))
write("labels.csv", ["posting_id", "job_category", "industry"], renumber(read("labels.csv")))
write("days.csv", ["sent_date", "checked"], read("days.csv"))
write("runs.csv", ["run_date", "status", "sent_at", "expected", "cards", "high_score", "repeated", "issues"],
      read("runs.csv"))
