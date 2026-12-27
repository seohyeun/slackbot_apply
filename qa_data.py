"""슬랙에 쌓인 공고를 질문에 답할 수 있는 SQLite 표로 바꾼다."""

import re
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta

from collect import DAY_TITLE, update_days, update_postings, update_reactions
from slack_api import KST, fetch_pages

REFRESH_SECONDS = 600
# 오래된 스레드까지 매번 다시 읽으면 느려져서, 처음 한 번만 전부 읽고 그 뒤에는 최근 1주만 읽는다.
RECENT_DAYS = 7
MAX_ROWS = 50
MAX_STEPS = 5_000_000  # 너무 오래 걸리는 SQL을 멈추는 기준

SCHEMA = """
CREATE TABLE postings (
    posting_id     TEXT PRIMARY KEY,
    company        TEXT,
    title          TEXT,     -- 직무 이름
    source         TEXT,     -- 채용 사이트: 사람인, 링커리어, 잡코리아, 원티드, 캐치
    url            TEXT,
    sent_date      TEXT,     -- 처음 보낸 날 YYYY-MM-DD (한국 시간)
    fit_score      INTEGER,  -- 적합도 1~5. 12월 22일 전 공고는 대부분 NULL
    fit_reason     TEXT,     -- 적합도를 그렇게 매긴 이유
    deadline_text  TEXT,     -- 보낸 날의 마감 표시. D-숫자는 보낸 날 기준이라 지금과 다름
    deadline_date  TEXT,     -- 마감일 YYYY-MM-DD. 상시 채용이거나 날짜를 모르면 NULL
    condition_text TEXT      -- 지역, 경력, 고용 형태, 산업. 비어 있을 수 있음
);
CREATE TABLE reactions (     -- 사용자가 지금 달아 둔 반응
    posting_id TEXT,
    reaction   TEXT          -- interest 👀, star ⭐, like 👍 는 관심 있음 / dislike 👎 는 관심 없음
);
CREATE TABLE days (          -- 2026-12-28부터 기록
    sent_date TEXT,
    checked   INTEGER        -- 1이면 그날 공고를 다 봤다는 뜻. 이날의 무반응만 관심 없음으로 볼 수 있음
);
"""
POSTING_COLUMNS = re.findall(r"^    (\w+) ", SCHEMA.split(");")[0], re.M)
READ_ACTIONS = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}


def deadline_date(text: str, sent_date: str) -> str | None:
    """'1/5 (D-12)', '2027-01-03 (D-11)' 같은 표시에서 날짜를 꺼낸다."""
    sent = date.fromisoformat(sent_date)
    full = re.search(r"(\d{4})[-.](\d{1,2})[-.](\d{1,2})", text)
    short = re.search(r"(?<!\d)(\d{1,2})(?:/|월 ?)(\d{1,2})(?!\d)", text)
    try:
        if full:
            return date(*map(int, full.groups())).isoformat()
        if short:
            found = date(sent.year, *map(int, short.groups()))
            # 12월에 보낸 '1/5'는 다음 해 1월이다.
            if found < sent - timedelta(days=30):
                found = found.replace(year=sent.year + 1)
            return found.isoformat()
    except ValueError:
        pass
    return None


def fetch_postings(**params) -> list[dict]:
    """채널 메시지와 날짜별 공고 스레드를 읽는다. 질의응답 같은 다른 스레드에는 공고가 없어 건너뛴다."""
    messages = []
    for message in fetch_pages("conversations.history", **params):
        messages.append(message)
        if message.get("reply_count") and DAY_TITLE.match(message.get("text", "")):
            messages += fetch_pages("conversations.replies", ts=message["ts"])[1:]
    return messages


def build_database(messages: list[dict]) -> sqlite3.Connection:
    messages = sorted(messages, key=lambda message: float(message["ts"]))
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.executescript(SCHEMA)
    for row in update_postings([], messages):
        sent_date = row["first_sent_at"][:10]
        values = {**row, "sent_date": sent_date, "fit_score": row["fit_score"] or None,
                  "deadline_date": deadline_date(row["deadline_text"], sent_date)}
        db.execute(f"INSERT INTO postings VALUES ({','.join('?' * len(POSTING_COLUMNS))})",
                   [values[name] for name in POSTING_COLUMNS])
    db.executemany("INSERT INTO reactions VALUES (:posting_id, :reaction)",
                   update_reactions([], messages, ""))
    db.executemany("INSERT INTO days VALUES (:sent_date, :checked)", update_days([], messages))
    db.commit()
    # 이 뒤로는 조회만 된다. Claude가 쓴 SQL이 표를 바꾸거나 다른 파일을 열 수 없다.
    db.set_authorizer(lambda action, *_: sqlite3.SQLITE_OK if action in READ_ACTIONS
                      else sqlite3.SQLITE_DENY)
    return db


def run_query(db: sqlite3.Connection, sql: str) -> str:
    """조회 결과를 '열 이름 줄 + 값 줄' 글자로 돌려준다. SQL이 틀리면 이유를 돌려준다."""
    steps = 0

    def stop_if_slow():
        nonlocal steps
        steps += 10_000
        return steps > MAX_STEPS

    db.set_progress_handler(stop_if_slow, 10_000)
    try:
        cursor = db.execute(sql)
        rows = cursor.fetchmany(MAX_ROWS + 1)
    except (sqlite3.Error, sqlite3.Warning) as error:
        return f"SQL 오류: {error}"
    if not cursor.description:
        return "SQL 오류: SELECT 문만 실행할 수 있어요."
    lines = [" | ".join(column[0] for column in cursor.description)]
    lines += [" | ".join("NULL" if value is None else str(value) for value in row)
              for row in rows[:MAX_ROWS]]
    if len(rows) > MAX_ROWS:
        lines.append(f"(결과가 더 있어요. 앞의 {MAX_ROWS}줄만 보여줬어요. 개수는 COUNT로 세세요.)")
    return "\n".join(lines) if rows else lines[0] + "\n(결과 없음)"


class SlackData:
    """슬랙 메시지를 기억해 두고, 오래됐으면 최근 것만 다시 읽는다."""

    def __init__(self):
        self.messages: dict[str, dict] = {}
        self.loaded_at = 0.0
        self.lock = threading.Lock()

    def database(self) -> sqlite3.Connection:
        with self.lock:
            if not self.messages or time.monotonic() - self.loaded_at > REFRESH_SECONDS:
                self.refresh()
            return build_database(list(self.messages.values()))

    def refresh(self) -> None:
        params = {}
        if self.messages:
            params["oldest"] = (datetime.now(KST) - timedelta(days=RECENT_DAYS)).timestamp()
        self.messages.update({message["ts"]: message for message in fetch_postings(**params)})
        self.loaded_at = time.monotonic()
