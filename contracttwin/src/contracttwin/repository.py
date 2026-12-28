"""Save readings so they are still there after a restart.

The service talks to this interface, not to SQLite directly. A different
store can implement the same three operations later.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from contracttwin.models import AgreementAnalysis, AuditEvent, ReadingVersion


class ReadingRepository(Protocol):
    def save(self, analysis: AgreementAnalysis, agreement_key: str) -> AgreementAnalysis:
        """Store a reading. The same agreement and the same text return the earlier version."""

    def save_with_status(
        self, analysis: AgreementAnalysis, agreement_key: str
    ) -> tuple[AgreementAnalysis, bool]:
        """Store a reading and report whether this call inserted it (`True`) or reused it."""

    def get(self, analysis_id: str) -> AgreementAnalysis | None:
        """Return one stored reading, or nothing if that id is unknown."""

    def versions(self, agreement_key: str) -> list[ReadingVersion]:
        """List readings for one agreement, oldest first."""

    def append_audit(
        self,
        actor: str,
        action: str,
        agreement_key: str | None,
        analysis_id: str | None,
        detail: str,
    ) -> AuditEvent:
        """Add one audit row. The log has no update or delete operation."""

    def list_audit(self) -> list[AuditEvent]:
        """Return the audit log, oldest first."""


class SqliteReadingRepository:
    def __init__(self, path: str) -> None:
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS readings (
                    analysis_id TEXT PRIMARY KEY,
                    agreement_key TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    content_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    engine_version TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    UNIQUE (agreement_key, version)
                )
                """
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS readings_by_agreement ON readings (agreement_key, version)"
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    at TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    agreement_key TEXT,
                    analysis_id TEXT,
                    detail TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TRIGGER IF NOT EXISTS audit_log_no_update
                BEFORE UPDATE ON audit_log
                BEGIN
                    SELECT RAISE(ABORT, 'audit log is append-only');
                END
                """
            )
            connection.execute(
                """
                CREATE TRIGGER IF NOT EXISTS audit_log_no_delete
                BEFORE DELETE ON audit_log
                BEGIN
                    SELECT RAISE(ABORT, 'audit log is append-only');
                END
                """
            )

    def save(self, analysis: AgreementAnalysis, agreement_key: str) -> AgreementAnalysis:
        stored, _created = self.save_with_status(analysis, agreement_key)
        return stored

    def save_with_status(
        self, analysis: AgreementAnalysis, agreement_key: str
    ) -> tuple[AgreementAnalysis, bool]:
        content_id = analysis.analysis_id
        analysis_id = _stored_id(agreement_key, content_id)
        last_error: sqlite3.IntegrityError | None = None
        for _ in range(3):
            with self._connect() as connection:
                existing = connection.execute(
                    "SELECT payload_json FROM readings WHERE analysis_id = ?",
                    (analysis_id,),
                ).fetchone()
                if existing is not None:
                    return AgreementAnalysis.model_validate_json(existing["payload_json"]), False
                row = connection.execute(
                    "SELECT COALESCE(MAX(version), 0) AS version FROM readings WHERE agreement_key = ?",
                    (agreement_key,),
                ).fetchone()
                version = int(row["version"]) + 1
                created_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                stored = analysis.model_copy(
                    update={
                        "analysis_id": analysis_id,
                        "agreement_key": agreement_key,
                        "version": version,
                    }
                )
                try:
                    connection.execute(
                        """
                        INSERT INTO readings (
                            analysis_id, agreement_key, version, content_id, created_at, engine_version, payload_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            analysis_id,
                            agreement_key,
                            version,
                            content_id,
                            created_at,
                            stored.engine_version,
                            stored.model_dump_json(),
                        ),
                    )
                except sqlite3.IntegrityError as exc:
                    last_error = exc
                    raced = connection.execute(
                        "SELECT payload_json FROM readings WHERE analysis_id = ?",
                        (analysis_id,),
                    ).fetchone()
                    if raced is not None:
                        return AgreementAnalysis.model_validate_json(raced["payload_json"]), False
                    continue
            return stored, True
        assert last_error is not None
        raise last_error

    def get(self, analysis_id: str) -> AgreementAnalysis | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT payload_json FROM readings WHERE analysis_id = ?",
                (analysis_id,),
            ).fetchone()
        if row is None:
            return None
        return AgreementAnalysis.model_validate_json(row["payload_json"])

    def versions(self, agreement_key: str) -> list[ReadingVersion]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT analysis_id, agreement_key, version, created_at, engine_version
                FROM readings
                WHERE agreement_key = ?
                ORDER BY version
                """,
                (agreement_key,),
            ).fetchall()
        return [ReadingVersion.model_validate(dict(row)) for row in rows]

    def append_audit(
        self,
        actor: str,
        action: str,
        agreement_key: str | None,
        analysis_id: str | None,
        detail: str,
    ) -> AuditEvent:
        at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO audit_log (at, actor, action, agreement_key, analysis_id, detail)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (at, actor, action, agreement_key, analysis_id, detail),
            )
            event_id = int(cursor.lastrowid or 0)
        return AuditEvent(
            id=event_id,
            at=at,
            actor=actor,
            action=action,
            agreement_key=agreement_key,
            analysis_id=analysis_id,
            detail=detail,
        )

    def list_audit(self) -> list[AuditEvent]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, at, actor, action, agreement_key, analysis_id, detail
                FROM audit_log
                ORDER BY id
                """
            ).fetchall()
        return [AuditEvent.model_validate(dict(row)) for row in rows]

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection


def _stored_id(agreement_key: str, content_id: str) -> str:
    digest = hashlib.sha256(f"{agreement_key}\n{content_id}".encode("utf-8")).hexdigest()
    return digest[:16]
