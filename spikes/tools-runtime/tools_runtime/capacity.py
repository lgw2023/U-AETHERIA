"""Shared SQLite disk-capacity validation and accounting helpers.

The configured ``max_bytes`` limit is a primary-database hard page budget
plus an estimated journal reserve (``(journal_reserve_pages + 1) * page_size``).
Observed ``journal_bytes``/``wal_bytes``/``shm_bytes`` are telemetry only and
are not hard-limited; SQLite owns those sidecar files.  VACUUM temporary
space (or on-disk SQLite temporaries) is checked as a preflight estimate
before VACUUM and is not part of the ``max_bytes`` hard limit.
"""

from __future__ import annotations

import math
import os
import sqlite3
from typing import Any

DEFAULT_PAGE_SIZE = 4096
DEFAULT_JOURNAL_RESERVE_PAGES = 8
DEFAULT_INSERT_HEADROOM_PAGES = 2
# Kept for callers that report admission headroom; actual near-limit
# admission is verified with a rollback-only INSERT probe by stores that
# expose a preflight API so no fixed global reserve reduces usable capacity.
SQLITE_INSERT_SPLIT_RESERVE_PAGES = 0
SQLITE_PREFLIGHT_PROBE_SLACK_PAGES = 4
MAX_BYTES_SCOPE = "primary_db_pages_plus_journal_reserve_estimate"
SIDECAR_BYTES_SCOPE = "observed_only_not_a_hard_limit"
_VALID_PAGE_SIZES = frozenset({512, 1024, 2048, 4096, 8192, 16384, 32768, 65536})


def validate_page_size(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("page_size must be one of the supported SQLite page sizes")
    if value not in _VALID_PAGE_SIZES:
        raise ValueError("page_size must be one of the supported SQLite page sizes")
    return value


def validate_resource_limit(value: Any, name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer or None")
    return value


def validate_reserve_pages(value: Any, name: str = "journal_reserve_pages") -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def compute_capacity(
    page_size: int,
    *,
    max_bytes: int | None,
    max_pages: int | None,
    journal_reserve_pages: int,
) -> dict[str, Any]:
    """Derive hard SQLite page and byte budgets including journal headroom.

    The steady-state byte budget covers the main database file plus one
    SQLite rollback journal for a single-row write transaction.  Temp objects
    are forced to memory by the stores; VACUUM maintenance may temporarily
    require extra free disk space and performs its own availability check.
    """
    if page_size not in _VALID_PAGE_SIZES:
        raise ValueError("invalid SQLite page size")
    reserve_bytes = (journal_reserve_pages + 1) * page_size
    page_limits: list[int] = []
    if max_pages is not None:
        page_limits.append(max_pages)
    if max_bytes is not None:
        if max_bytes <= reserve_bytes + page_size:
            raise ValueError(
                "max_bytes must exceed journal reserve plus at least one page"
            )
        page_limits.append((max_bytes - reserve_bytes) // page_size)
    effective_page_limit = min(page_limits) if page_limits else None
    if effective_page_limit is not None and effective_page_limit < 2:
        raise ValueError("configured disk quota is too small for SQLite schema")
    return {
        "page_size": page_size,
        "max_bytes": max_bytes,
        "max_pages": max_pages,
        "journal_reserve_pages": journal_reserve_pages,
        "journal_reserve_bytes": reserve_bytes,
        "effective_page_limit": effective_page_limit,
    }


def admission_available(
    *,
    page_count: int,
    freelist_count: int,
    db_file_bytes: int,
    capacity: dict[str, Any],
    headroom_pages: int,
) -> bool:
    page_size = int(capacity["page_size"])
    max_bytes = capacity["max_bytes"]
    max_pages = capacity["max_pages"]
    effective = capacity["effective_page_limit"]
    effective_headroom = headroom_pages
    if max_pages is not None and page_count + effective_headroom > max_pages:
        available_slots = (max_pages - page_count) + max(0, freelist_count)
        if available_slots < effective_headroom:
            return False
    if effective is not None and page_count + effective_headroom > effective:
        available_slots = (effective - page_count) + max(0, freelist_count)
        if available_slots < effective_headroom:
            return False
    if max_bytes is not None:
        projected = (
            max(db_file_bytes, page_count * page_size)
            + effective_headroom * page_size
            + int(capacity["journal_reserve_bytes"])
        )
        if projected > max_bytes:
            return False
    return True


def sidecar_paths(path: str) -> dict[str, str]:
    return {
        "journal": path + "-journal",
        "wal": path + "-wal",
        "shm": path + "-shm",
    }


def sidecar_sizes(path: str) -> dict[str, int]:
    result: dict[str, int] = {}
    for name, sidecar in sidecar_paths(path).items():
        try:
            st = os.lstat(sidecar)
        except OSError:
            result[name] = 0
        else:
            result[name] = int(st.st_size) if os.path.isfile(sidecar) and not os.path.islink(sidecar) else 0
    return result


def file_size(path: str) -> int:
    try:
        return max(0, int(os.path.getsize(path)))
    except OSError:
        return 0


def free_disk_bytes(path: str) -> int:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    try:
        usage = os.statvfs(directory)
    except (OSError, AttributeError):
        return 0
    return int(usage.f_bavail) * int(usage.f_frsize)


def finite_positive(value: Any) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def is_busy_error(exc: BaseException) -> bool:
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    text = str(exc).lower()
    return "locked" in text or "busy" in text
