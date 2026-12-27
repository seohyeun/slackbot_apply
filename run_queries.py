"""data/의 CSV를 메모리 SQLite에 올리고 queries.sql을 차례로 실행한다."""

import csv
import sqlite3
from pathlib import Path

HERE = Path(__file__).resolve().parent
db = sqlite3.connect(":memory:")
for name in ("postings", "reactions", "labels", "days", "runs"):
    with (HERE / "data" / f"{name}.csv").open(encoding="utf-8-sig", newline="") as file:
        header, *rows = csv.reader(file)
    db.execute(f"CREATE TABLE {name} ({', '.join(f'{column} TEXT' for column in header)})")
    db.executemany(f"INSERT INTO {name} VALUES ({', '.join('?' * len(header))})", rows)

for statement in (HERE / "queries.sql").read_text(encoding="utf-8").split(";"):
    title = next((line for line in statement.splitlines() if line.startswith("-- [")), None)
    if title:
        cursor = db.execute(statement)
        print(f"\n{title[3:]}")
        print(" | ".join(column[0] for column in cursor.description))
        for row in cursor:
            print(" | ".join("-" if value is None else str(value) for value in row))
