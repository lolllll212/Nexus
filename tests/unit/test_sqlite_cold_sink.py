"""The ledger adapter's contract is enforced by the database, not by convention.

Three promises are worth testing directly because a regression in any of them is
silent:

* **Content addressing.**  The same payload written twice is one row with two
  provenance commits, and the same payload under a different kind or scale is a
  different row.
* **Append-only.**  ``UPDATE``/``DELETE`` on ``states`` abort at the trigger, so no
  code path can rewrite history even by accident.
* **One winner per race.**  Branch leases coordinate concurrent workers through
  ``BEGIN IMMEDIATE``; a second ``claim_winner`` for the same parent is refused,
  and a lease that nobody renewed expires instead of blocking forever.

The concurrency tests open real SQLite files in worker threads on purpose: an
in-memory database would not exercise the WAL upgrade path that used to raise
``SQLITE_BUSY_SNAPSHOT``.
"""

from __future__ import annotations

import hashlib
import sqlite3
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from nexus.domain.ports.ledger import LedgerRecord, LedgerScope
from nexus.infrastructure.adapters.persistence.sqlite_cold_sink import (
    ColdSink,
    LedgerError,
    SqliteColdSink,
)

# -- identity -------------------------------------------------------------


def test_roundtrip_and_dedupe_keep_the_first_commit():
    with SqliteColdSink() as sink:
        first = sink.put("uv_state", {"b": 1, "a": [1, 2]}, eta_cog=2.0)
        second = sink.put("uv_state", {"a": [1, 2], "b": 1}, eta_cog=9.0)
        assert first == second
        record = sink.get(first)
        assert isinstance(record, LedgerRecord)
        assert record.payload == {"a": [1, 2], "b": 1}
        # the first commit wins; a later observation never overwrites it
        assert record.eta_cog == 2.0
        assert sink.count() == 1
        assert len(sink.commits(first)) == 2


def test_scale_and_kind_are_part_of_the_content_key():
    with SqliteColdSink() as sink:
        keys = {
            sink.put("uv_state", {"x": 1}, scale=0),
            sink.put("uv_state", {"x": 1}, scale=1),
            sink.put("rule", {"x": 1}, scale=0),
        }
        assert len(keys) == 3
        assert sink.count() == 3


def test_a_tampered_payload_fails_hash_verification_on_read():
    with SqliteColdSink() as sink:
        digest = sink.put("uv_state", {"x": 1})
        # bypass the append-only trigger the way a corrupted file would: rewrite
        # the bytes in a second connection with the trigger dropped
        raw = sink._conn.execute("SELECT payload FROM states WHERE hash = ?", (digest,)).fetchone()[0]
        assert zlib.decompress(bytes(raw)) == b'{"x":1}'
        sink._conn.execute("DROP TRIGGER states_no_update")
        sink._conn.execute(
            "UPDATE states SET payload = ? WHERE hash = ?",
            (zlib.compress(b'{"x":2}'), digest),
        )
        with pytest.raises(LedgerError, match="failed hash verification"):
            sink.get(digest)
        # verification is opt-in for readers that only need the bytes
        assert sink.get(digest, verify=False) is not None


def test_append_only_is_enforced_by_the_database():
    with SqliteColdSink() as sink:
        sink.put("uv_state", {"x": 1})
        with pytest.raises(sqlite3.IntegrityError):
            sink._conn.execute("UPDATE states SET kind = 'tampered'")
        with pytest.raises(sqlite3.IntegrityError):
            sink._conn.execute("DELETE FROM states")
        assert sink.count() == 1


# -- reads ----------------------------------------------------------------


def test_recall_lineage_and_min_eta():
    with SqliteColdSink() as sink:
        root = sink.put("uv_state", {"n": 0})
        branch = sink.put("pruned_branch", {"n": 1}, parent_hash=root, eta_cog=0.5)
        leaf = sink.put("uv_state", {"n": 2}, parent_hash=branch, eta_cog=1.0)

        assert [record.payload["n"] for record in sink.lineage(leaf)] == [0, 1, 2]
        assert sink.recall("pruned_branch")[0].hash == branch
        assert sink.recall("pruned_branch", min_eta=0.6) == []
        assert sink.children(root)[0].hash == branch


def test_records_and_stats_describe_the_store():
    with SqliteColdSink() as sink:
        sink.put("uv_state", {"x": 1}, scale=0)
        sink.put("uv_state", {"x": 2}, scale=3)
        time.sleep(0.01)  # distinct created_at, so the ordering assertion is real
        sink.put("rule", {"y": 1})

        # created_at ties are broken by hash, so compare as a set rather than
        # relying on write order within the same clock tick
        assert {record.payload["x"] for record in sink.records(kinds=["uv_state"])} == {1, 2}
        assert [record.payload["x"] for record in sink.records(scale=3)] == [2]
        assert len(sink.records(limit=1)) == 1
        assert sink.records(oldest_first=False)[0].kind == "rule"

        stats = sink.stats()
        assert stats["records"] == 3
        assert stats["bytes"] > 0
        assert stats["compression"] == "zlib"
        assert stats["format_version"] == 3
        assert stats["kinds"]["uv_state"] == {"count": 2, "min_scale": 0, "max_scale": 3}


def test_numpy_payloads_are_archived_exactly():
    with SqliteColdSink() as sink:
        digest = sink.put("uv_state", {"m": np.eye(2), "d": np.float64(0.5)})
        record = sink.get(digest)
        assert record is not None
        assert record.payload["m"] == [[1.0, 0.0], [0.0, 1.0]]
        assert record.payload["d"] == 0.5


def test_bytes_round_trip_through_a_tagged_envelope():
    with SqliteColdSink() as sink:
        digest = sink.put("blob", {"raw": b"\x00\x01\x02"})
        record = sink.get(digest)
        assert record is not None and record.payload["raw"] == b"\x00\x01\x02"


def test_an_invalid_kind_or_scale_is_refused_before_anything_is_written():
    with SqliteColdSink() as sink:
        with pytest.raises(LedgerError, match="kind is required"):
            sink.put("", {"x": 1})
        with pytest.raises(LedgerError, match="scale must be a non-negative int"):
            sink.put("uv_state", {"x": 1}, scale=-1)
        assert sink.count() == 0


# -- compression is recorded, not guessed ---------------------------------


def test_reopening_with_the_wrong_compression_setting_is_refused(tmp_path):
    path = tmp_path / "sink.db"
    with SqliteColdSink(path) as sink:
        sink.put("uv_state", {"x": 1})
    with pytest.raises(LedgerError, match="uses 'zlib' payloads"):
        SqliteColdSink(path, compress=False)


def test_raw_payloads_round_trip_when_compression_is_off(tmp_path):
    path = tmp_path / "raw.db"
    with SqliteColdSink(path, compress=False) as sink:
        digest = sink.put("uv_state", {"x": 1})
        assert sink.stats()["compression"] == "raw"
    with SqliteColdSink(path, compress=False) as sink:
        record = sink.get(digest)
        assert record is not None and record.payload == {"x": 1}


# -- schema ---------------------------------------------------------------


def test_a_fresh_store_is_version_three_and_uses_wal(tmp_path):
    path = tmp_path / "sink.db"
    with SqliteColdSink(path) as sink:
        assert sink.schema_version() == 3
        assert sink._conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_a_version_two_store_migrates_in_place_and_idempotently(tmp_path):
    path = tmp_path / "v2.db"
    raw = '{"legacy":true}'
    digest = hashlib.sha256(f"0\x1flegacy\x1f{raw}".encode()).hexdigest()
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE states (hash TEXT PRIMARY KEY, parent_hash TEXT, scale INTEGER NOT NULL,
                kind TEXT NOT NULL, payload BLOB NOT NULL, eta_cog REAL, created_at REAL NOT NULL);
            CREATE TABLE state_commits (id INTEGER PRIMARY KEY AUTOINCREMENT, hash TEXT NOT NULL,
                parent_hash TEXT, eta_cog REAL, created_at REAL NOT NULL);
            CREATE TABLE sink_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO sink_meta VALUES ('format_version', '2');
            INSERT INTO sink_meta VALUES ('compression', 'zlib');
            """)
        conn.execute(
            "INSERT INTO states VALUES (?, NULL, 0, ?, ?, 2.0, 1.0)",
            (digest, "legacy", zlib.compress(raw.encode())),
        )
        conn.execute("INSERT INTO state_commits VALUES (1, ?, NULL, 2.0, 1.0)", (digest,))

    for _ in range(2):  # running the migration twice must be a no-op the second time
        with SqliteColdSink(path) as sink:
            assert sink.schema_version() == 3
            record = sink.get(digest)
            assert record is not None and record.payload == {"legacy": True}
            assert len(sink.commits(digest)) == 1

    with SqliteColdSink(path) as sink:
        # the legacy row still dedupes against an identical new write
        assert sink.put("legacy", {"legacy": True}, scope={"run_id": "new"}) == digest
        assert len(sink.commits(digest)) == 2


# -- provenance -----------------------------------------------------------


def test_scope_is_provenance_beside_the_content_not_inside_it():
    with SqliteColdSink(scope={"agent_id": "astra"}) as sink:
        digest = sink.put("uv_state", {"x": 1})
        scoped = sink.put("uv_state", {"x": 1}, scope={"run_id": "r1", "branch_id": "b1"})
        assert scoped == digest  # scope never changes identity
        assert sink.count() == 1
        assert len(sink.commits(digest)) == 2
        assert sink.commits(digest)[0]["scope"] == {"agent_id": "astra"}
        assert sink.commits(digest)[1]["scope"] == {"run_id": "r1", "branch_id": "b1"}


def test_scoped_recall_reads_the_observation_not_the_deduplicated_row():
    with SqliteColdSink() as sink:
        digest = sink.put("uv_state", {"x": 1}, scope={"run_id": "r1", "branch_id": "0"})
        for index in range(1, 4):
            sink.put("uv_state", {"x": 1}, scope={"run_id": "r1", "branch_id": str(index)})
        assert sink.recall("uv_state", scope={"branch_id": "3"})[0].hash == digest
        assert sink.recall("uv_state", scope={"branch_id": "absent"}) == []
        assert len(sink.recall("uv_state", scope={"run_id": "r1"})) == 1


def test_a_run_trace_returns_receipts_and_totals():
    with SqliteColdSink() as sink:
        sink.put(
            "attempt",
            {"directive": "fix the retry ladder", "gates": {"lint": "red"}, "tokens": 120},
            scope={"run_id": "run-1"},
        )
        sink.put(
            "attempt",
            {"directive": "second try", "cost": {"discarded_tokens": 30}, "rollback": True},
            scope={"run_id": "run-1"},
        )
        trace = sink.trace("run-1")
        assert trace["run_id"] == "run-1"
        assert [event["directive"] for event in trace["events"]] == ["fix the retry ladder", "second try"]
        assert trace["totals"] == {"tokens": 150, "rollbacks": 1}
        assert sink.trace()["run_id"] == "run-1"  # "latest" resolves to the newest run
        with pytest.raises(KeyError):
            sink.trace("missing-run")


# -- WAL contention and branch leases -------------------------------------


def test_concurrent_scoped_writes_preserve_content_hashes(tmp_path):
    path = tmp_path / "sink.db"
    with SqliteColdSink(path) as sink:
        original = sink.put("state", {"value": 1})

    def write(index: int) -> str:
        with SqliteColdSink(path) as sink:
            return sink.put("state", {"value": 1}, scope={"run_id": "race", "branch_id": str(index)})

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert set(pool.map(write, range(12))) == {original}

    with SqliteColdSink(path) as sink:
        assert sink.count() == 1
        assert len(sink.commits(original)) == 13
        assert len(sink.recall("state", scope={"branch_id": "3"})) == 1
        assert sink.recall("state", scope={"branch_id": "absent"}) == []


def test_single_winner_and_expiry_for_one_parent(tmp_path):
    path = tmp_path / "lease.db"
    with SqliteColdSink(path) as sink:
        first = sink.open_branch_lease(run_id="r", parent_hash=None, branch_id="a")
        second = sink.open_branch_lease(run_id="r", parent_hash=None, branch_id="b")
        winner = sink.put("winner", {"ok": True})

        sink.claim_winner(first, winner_hash=winner, eta_cog=1.5)
        with pytest.raises(LedgerError, match="winner"):
            sink.claim_winner(second, winner_hash=winner)

        assert sink.prune_losers("r", None, winner_lease_id=first) == 1
        assert {row["status"] for row in sink.leases(run_id="r")} == {"COMMITTED", "PRUNED"}

        # a second branch for the same parent cannot even open once a winner exists
        with pytest.raises(LedgerError, match="committed winner"):
            sink.open_branch_lease(run_id="r", parent_hash=None, branch_id="c")

        sink.open_branch_lease(run_id="other", parent_hash=None, branch_id="a")
        assert sink.expire_leases(now=10**12) == 1


def test_an_expired_lease_cannot_be_claimed_and_is_replaced(tmp_path):
    path = tmp_path / "lease.db"
    with SqliteColdSink(path) as sink:
        lease = sink.open_branch_lease(run_id="r", parent_hash="p", branch_id="a", ttl_s=0.05)
        time.sleep(0.1)  # let the lease lapse rather than faking the clock
        with pytest.raises(LedgerError, match="expired"):
            sink.claim_winner(lease, winner_hash="h", eta_cog=None)
        # the stale row no longer blocks the same branch from retrying
        replacement = sink.open_branch_lease(run_id="r", parent_hash="p", branch_id="a")
        assert replacement != lease
        assert {row["lease_id"] for row in sink.leases(run_id="r")} == {replacement}


def test_a_live_lease_blocks_a_duplicate_branch(tmp_path):
    path = tmp_path / "lease.db"
    with SqliteColdSink(path) as sink:
        sink.open_branch_lease(run_id="r", parent_hash=None, branch_id="a", ttl_s=60)
        with pytest.raises(LedgerError, match="active/committed lease"):
            sink.open_branch_lease(run_id="r", parent_hash=None, branch_id="a", ttl_s=60)
        with pytest.raises(LedgerError, match="unknown branch lease"):
            sink.claim_winner("nope", winner_hash="h")


# -- per-database secrets -------------------------------------------------


def test_a_secret_is_generated_once_and_stays_stable(tmp_path):
    path = tmp_path / "sink.db"
    with SqliteColdSink(path) as sink:
        key = sink.secret("trust_key")
        assert len(key) == 32
        assert sink.secret("trust_key") == key
        assert sink.secret("other_key") != key
    with SqliteColdSink(path) as sink:
        assert sink.secret("trust_key") == key


def test_meta_values_round_trip(tmp_path):
    path = tmp_path / "sink.db"
    with SqliteColdSink(path) as sink:
        assert sink.meta_get("missing") is None
        sink.meta_set("note", "hello")
        assert sink.meta_get("note") == "hello"
    with SqliteColdSink(path) as sink:
        assert sink.meta_get("note") == "hello"


# -- port shape -----------------------------------------------------------


def test_the_alias_and_the_scope_helper_agree():
    assert ColdSink is SqliteColdSink
    assert LedgerScope.coerce(None) == LedgerScope()
    assert LedgerScope.coerce({"agent_id": "astra", "run_id": ""}).as_dict() == {"agent_id": "astra"}
    assert LedgerScope.coerce({"run_id": "r"}).values() == (None, None, "r", None)
