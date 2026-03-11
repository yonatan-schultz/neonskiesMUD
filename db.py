"""Async SQLite persistence layer."""

from __future__ import annotations
import aiosqlite
import json
import config

_db: aiosqlite.Connection | None = None


async def connect() -> None:
    global _db
    _db = await aiosqlite.connect(config.DB_PATH)
    _db.row_factory = aiosqlite.Row
    await _create_schema()


async def close() -> None:
    if _db:
        await _db.close()


def conn() -> aiosqlite.Connection:
    assert _db is not None, "DB not connected"
    return _db


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

async def _create_schema() -> None:
    db = conn()
    await db.executescript("""
    CREATE TABLE IF NOT EXISTS characters (
        engram      TEXT PRIMARY KEY,
        password    TEXT NOT NULL,
        data        TEXT NOT NULL,
        created_at  TEXT DEFAULT (datetime('now')),
        last_login  TEXT
    );

    CREATE TABLE IF NOT EXISTS quests (
        id          TEXT PRIMARY KEY,
        data        TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS char_quests (
        engram      TEXT NOT NULL,
        quest_id    TEXT NOT NULL,
        stage       INTEGER DEFAULT 0,
        PRIMARY KEY (engram, quest_id)
    );

    CREATE TABLE IF NOT EXISTS npc_memory (
        npc_id      TEXT NOT NULL,
        engram      TEXT NOT NULL,
        messages    TEXT NOT NULL DEFAULT '[]',
        reputation  INTEGER DEFAULT 0,
        PRIMARY KEY (npc_id, engram)
    );

    CREATE TABLE IF NOT EXISTS bulletin_board (
        id          TEXT PRIMARY KEY,
        level       INTEGER NOT NULL,
        data        TEXT NOT NULL,
        posted_at   TEXT DEFAULT (datetime('now')),
        taken_by    TEXT
    );
    """)
    await db.commit()


# ---------------------------------------------------------------------------
# Character helpers
# ---------------------------------------------------------------------------

async def save_character(engram: str, password: str, data: dict) -> None:
    db = conn()
    await db.execute(
        """INSERT INTO characters (engram, password, data, last_login)
           VALUES (?, ?, ?, datetime('now'))
           ON CONFLICT(engram) DO UPDATE SET
               data = excluded.data,
               last_login = excluded.last_login""",
        (engram, password, json.dumps(data)),
    )
    await db.commit()


async def load_character(engram: str) -> dict | None:
    db = conn()
    async with db.execute(
        "SELECT data FROM characters WHERE engram = ?", (engram,)
    ) as cur:
        row = await cur.fetchone()
    return json.loads(row["data"]) if row else None


async def check_password(engram: str, password: str) -> bool:
    db = conn()
    async with db.execute(
        "SELECT password FROM characters WHERE engram = ?", (engram,)
    ) as cur:
        row = await cur.fetchone()
    return row is not None and row["password"] == password


async def character_exists(engram: str) -> bool:
    db = conn()
    async with db.execute(
        "SELECT 1 FROM characters WHERE engram = ?", (engram,)
    ) as cur:
        return await cur.fetchone() is not None


async def list_characters() -> list[str]:
    db = conn()
    async with db.execute("SELECT engram FROM characters ORDER BY last_login DESC") as cur:
        rows = await cur.fetchall()
    return [r["engram"] for r in rows]


# ---------------------------------------------------------------------------
# NPC memory / reputation
# ---------------------------------------------------------------------------

async def get_npc_memory(npc_id: str, engram: str) -> tuple[list[dict], int]:
    """Returns (messages_list, reputation_score)."""
    db = conn()
    async with db.execute(
        "SELECT messages, reputation FROM npc_memory WHERE npc_id = ? AND engram = ?",
        (npc_id, engram),
    ) as cur:
        row = await cur.fetchone()
    if row is None:
        return [], 0
    return json.loads(row["messages"]), row["reputation"]


async def save_npc_memory(
    npc_id: str, engram: str, messages: list[dict], reputation: int
) -> None:
    db = conn()
    await db.execute(
        """INSERT INTO npc_memory (npc_id, engram, messages, reputation)
           VALUES (?, ?, ?, ?)
           ON CONFLICT(npc_id, engram) DO UPDATE SET
               messages   = excluded.messages,
               reputation = excluded.reputation""",
        (npc_id, engram, json.dumps(messages[-40:]), reputation),  # keep last 40
    )
    await db.commit()


async def adjust_reputation(npc_id: str, engram: str, delta: int) -> int:
    messages, rep = await get_npc_memory(npc_id, engram)
    rep = max(-10, min(10, rep + delta))
    await save_npc_memory(npc_id, engram, messages, rep)
    return rep


# ---------------------------------------------------------------------------
# Quest tracking
# ---------------------------------------------------------------------------

async def start_quest(engram: str, quest_id: str) -> None:
    db = conn()
    await db.execute(
        "INSERT OR IGNORE INTO char_quests (engram, quest_id, stage) VALUES (?, ?, 0)",
        (engram, quest_id),
    )
    await db.commit()


async def get_quest_stage(engram: str, quest_id: str) -> int | None:
    db = conn()
    async with db.execute(
        "SELECT stage FROM char_quests WHERE engram = ? AND quest_id = ?",
        (engram, quest_id),
    ) as cur:
        row = await cur.fetchone()
    return row["stage"] if row else None


async def advance_quest(engram: str, quest_id: str, stage: int) -> None:
    db = conn()
    await db.execute(
        "UPDATE char_quests SET stage = ? WHERE engram = ? AND quest_id = ?",
        (stage, engram, quest_id),
    )
    await db.commit()


async def list_active_quests(engram: str) -> list[dict]:
    db = conn()
    async with db.execute(
        "SELECT quest_id, stage FROM char_quests WHERE engram = ?", (engram,)
    ) as cur:
        rows = await cur.fetchall()
    return [{"quest_id": r["quest_id"], "stage": r["stage"]} for r in rows]


# ---------------------------------------------------------------------------
# Bulletin board
# ---------------------------------------------------------------------------

async def post_job(job_id: str, level: int, data: dict) -> None:
    db = conn()
    await db.execute(
        "INSERT OR REPLACE INTO bulletin_board (id, level, data) VALUES (?, ?, ?)",
        (job_id, level, json.dumps(data)),
    )
    await db.commit()


async def list_jobs(level: int, taken: bool = False) -> list[dict]:
    db = conn()
    if taken:
        q = "SELECT * FROM bulletin_board WHERE level = ?"
    else:
        q = "SELECT * FROM bulletin_board WHERE level = ? AND taken_by IS NULL"
    async with db.execute(q, (level,)) as cur:
        rows = await cur.fetchall()
    result = []
    for r in rows:
        d = json.loads(r["data"])
        d["id"] = r["id"]
        d["taken_by"] = r["taken_by"]
        result.append(d)
    return result


async def take_job(job_id: str, engram: str) -> bool:
    db = conn()
    async with db.execute(
        "SELECT taken_by FROM bulletin_board WHERE id = ?", (job_id,)
    ) as cur:
        row = await cur.fetchone()
    if row is None or row["taken_by"] is not None:
        return False
    await db.execute(
        "UPDATE bulletin_board SET taken_by = ? WHERE id = ?", (engram, job_id)
    )
    await db.commit()
    return True
