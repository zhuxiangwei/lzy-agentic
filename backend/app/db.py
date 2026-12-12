"""SQLite 索引层。只做索引、状态与查询；事实来源是产物 MD + git。"""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterator

from .config import settings

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS task (
    id           TEXT PRIMARY KEY,
    title        TEXT NOT NULL,
    type         TEXT NOT NULL,
    module       TEXT,
    cwd          TEXT NOT NULL,
    ref_dirs     TEXT NOT NULL DEFAULT '',
    worktree_path TEXT,
    branch       TEXT,
    base_branch  TEXT,
    storage_dir  TEXT,
    model_config TEXT,
    status       TEXT NOT NULL DEFAULT 'draft',
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS step (
    id         TEXT PRIMARY KEY,
    task_id    TEXT NOT NULL,
    name       TEXT NOT NULL,
    model      TEXT,
    status     TEXT NOT NULL DEFAULT 'pending',
    input_paths TEXT,
    output_path TEXT,
    verdict    TEXT,
    commit_sha TEXT,
    session_id TEXT,
    started_at TEXT,
    ended_at   TEXT
);
CREATE TABLE IF NOT EXISTS artifact (
    id      TEXT PRIMARY KEY,
    task_id TEXT NOT NULL,
    step_id TEXT,
    path    TEXT NOT NULL,
    kind    TEXT,
    sha256  TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS event (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT,
    step    TEXT,
    model   TEXT,
    level   TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    artifact TEXT,
    verdict  TEXT,
    ts      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS infra_tool (
    id            TEXT PRIMARY KEY,
    category      TEXT NOT NULL,
    name          TEXT NOT NULL,
    path_kind     TEXT NOT NULL DEFAULT 'file',
    path          TEXT NOT NULL,
    args          TEXT,
    env           TEXT,
    version_cmd   TEXT,
    check_cmd     TEXT,
    upgrade_cmd   TEXT,
    cleanup_rules TEXT,
    blacklisted   INTEGER NOT NULL DEFAULT 0,
    enabled       INTEGER NOT NULL DEFAULT 1,
    notes         TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS infra_blacklist (
    id         TEXT PRIMARY KEY,
    name       TEXT,
    path       TEXT,
    reason     TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS infra_action (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    tool_id TEXT,
    action  TEXT NOT NULL,
    status  TEXT NOT NULL DEFAULT 'ok',
    message TEXT,
    detail  TEXT,
    ts      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS archive_source (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    path           TEXT NOT NULL,
    is_git         INTEGER NOT NULL DEFAULT 0,
    remote_url     TEXT,
    file_count     INTEGER NOT NULL DEFAULT 0,
    dir_count      INTEGER NOT NULL DEFAULT 0,
    last_commit_at TEXT,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS module_artifact (
    id           TEXT PRIMARY KEY,
    module       TEXT NOT NULL,
    version      INTEGER NOT NULL,
    status       TEXT NOT NULL DEFAULT 'draft',
    html         TEXT,
    data         TEXT,
    prompt       TEXT,
    generated_by TEXT,
    created_at   TEXT NOT NULL,
    published_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_module_artifact ON module_artifact(module, version);
CREATE INDEX IF NOT EXISTS idx_infra_action_tool ON infra_action(tool_id);
CREATE INDEX IF NOT EXISTS idx_step_task ON step(task_id);
CREATE INDEX IF NOT EXISTS idx_artifact_task ON artifact(task_id);
CREATE INDEX IF NOT EXISTS idx_event_task ON event(task_id);
"""


def _connect() -> sqlite3.Connection:
    settings.ensure_dirs()
    conn = sqlite3.connect(str(settings.db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = _connect()
        _local.conn = conn
    return conn


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_db() -> None:
    conn = get_conn()
    conn.executescript(SCHEMA)
    # 老库迁移：event 补流水线字段（新库 SCHEMA 已含，这里只补缺列）
    existing = {row[1] for row in conn.execute("PRAGMA table_info(event)")}
    for col in ("step", "model", "artifact", "verdict"):
        if col not in existing:
            conn.execute(f"ALTER TABLE event ADD COLUMN {col} TEXT")
    # step 补 session_id（opencode 会话 id，仅备查、不作恢复依据）
    step_cols = {row[1] for row in conn.execute("PRAGMA table_info(step)")}
    if "session_id" not in step_cols:
        conn.execute("ALTER TABLE step ADD COLUMN session_id TEXT")
    # task 补 module（evolve 任务的模块归属）
    task_cols = {row[1] for row in conn.execute("PRAGMA table_info(task)")}
    if "module" not in task_cols:
        conn.execute("ALTER TABLE task ADD COLUMN module TEXT")
    # infra_tool 补 blacklisted（人工拉黑只禁用执行）
    infra_cols = {row[1] for row in conn.execute("PRAGMA table_info(infra_tool)")}
    if "blacklisted" not in infra_cols:
        conn.execute("ALTER TABLE infra_tool ADD COLUMN blacklisted INTEGER NOT NULL DEFAULT 0")
    conn.commit()


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None
