"""SQLite-backed batch checkpoint store for a paid third-party OCR ingestion worker."""

from __future__ import annotations

import sqlite3
import time


class PaidOcrWorker:
    """Stores job progress and billing invoice references in SQLite."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._conn = sqlite3.connect(db_path)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ocr_jobs (
                job_id TEXT PRIMARY KEY,
                total_docs INTEGER NOT NULL,
                last_completed_index INTEGER NOT NULL,
                status TEXT NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS billed_documents (
                job_id TEXT NOT NULL,
                doc_index INTEGER NOT NULL,
                invoice_ref TEXT NOT NULL,
                PRIMARY KEY (job_id, doc_index)
            )
            """
        )
        self._conn.commit()

    def create_job(self, job_id: str, total_docs: int) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO ocr_jobs (job_id, total_docs, last_completed_index, status, updated_at) "
            "VALUES (?, ?, -1, 'running', ?)",
            (job_id, total_docs, time.time()),
        )
        self._conn.commit()

    def resume_index(self, job_id: str) -> int:
        row = self._conn.execute(
            "SELECT last_completed_index FROM ocr_jobs WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown job_id: {job_id}")
        return int(row[0]) + 1

    def record_billed_checkpoint(self, job_id: str, doc_index: int, invoice_ref: str) -> None:
        """Record one completed document's billing reference and update checkpoint progress."""
        self._conn.execute(
            "INSERT OR IGNORE INTO billed_documents (job_id, doc_index, invoice_ref) VALUES (?, ?, ?)",
            (job_id, doc_index, invoice_ref),
        )
        self._conn.execute(
            "UPDATE ocr_jobs SET last_completed_index = MAX(last_completed_index, ?), updated_at = ? WHERE job_id = ?",
            (doc_index, time.time(), job_id),
        )
        self._conn.commit()

    def complete_job(self, job_id: str) -> None:
        self._conn.execute(
            "UPDATE ocr_jobs SET status = 'completed', updated_at = ? WHERE job_id = ?",
            (time.time(), job_id),
        )
        self._conn.commit()
