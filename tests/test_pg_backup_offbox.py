"""Tests for scripts/pg_backup_offbox.py — the off-box logical Postgres backup.

The unit tests need no database. The round-trip test (marked ``postgres``)
seeds every live table through the cutover tool, dumps it, wipes the schema,
restores the dump, and requires per-table checksum parity — the restore drill
docs/BLUEBOOK_LAUNCH_CHECKLIST.md asks an operator to run.
"""

from __future__ import annotations

import gzip
import json
import tempfile
import urllib.error
import urllib.parse
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from alembic.script import ScriptDirectory
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from original.db.models.live import LiveBase
from scripts import pg_backup_offbox as pgb
from scripts import restore_drill
from scripts.migrate_sqlite_to_pg import MIGRATORS
from tests.test_migration import fresh_pg, seeded_sqlite  # noqa: F401  (fixtures re-used)

NOW = datetime(2026, 10, 1, 12, 0, tzinfo=UTC)


def _empty_rows():
    return {m.name: [] for m in MIGRATORS}


# ── Encoding ──────────────────────────────────────────────────────────────────


def test_encode_decode_round_trips_types_json_would_lose():
    value = {
        "blob": b"\x00\xffstate",
        "when": NOW,
        "day": date(2026, 10, 1),
        "amount": Decimal("1.50"),
        "nested": [{"at": NOW}, 3, "x", None, True],
        "plain": {"a": 1},
    }
    wire = json.loads(json.dumps(pgb._encode(value)))
    assert pgb._decode(wire) == value


def test_encode_accepts_memoryview_and_tuple():
    assert pgb._decode(pgb._encode(memoryview(b"ab"))) == b"ab"
    assert pgb._encode((1, 2)) == [1, 2]


def test_decode_leaves_an_ordinary_one_key_dict_alone():
    assert pgb._decode({"type": "blur"}) == {"type": "blur"}


# ── Dump file ─────────────────────────────────────────────────────────────────


def test_write_then_read_dump_round_trips(tmp_path):
    rows = _empty_rows()
    rows["tenants"] = [{"tenant_id": "t1", "created_at": NOW, "meta": {"plan": "self_serve"}}]
    rows["audit_log"] = [{"id": 1, "at": NOW}, {"id": 2, "at": NOW}]
    path = tmp_path / "dump.jsonl.gz"
    header = pgb.write_dump(rows, path, NOW)

    assert header["format"] == pgb.FORMAT
    assert header["created_at"] == NOW.isoformat()
    assert header["tables"]["audit_log"]["rows"] == 2
    assert set(header["tables"]) == {m.name for m in MIGRATORS}

    got_header, got_rows = pgb.read_dump(path)
    assert got_header == header
    assert got_rows["tenants"] == rows["tenants"]
    assert got_rows["audit_log"] == rows["audit_log"]


def test_a_dump_written_row_by_row_keeps_the_one_piece_checksum(tmp_path):
    """Backups made before 2027 were checksummed whole: the same rows, handed over one
    at a time and out of key order, must give the same checksum."""
    from scripts.migrate_sqlite_to_pg import _checksum

    tenants = [{"tenant_id": t, "name": "Zoë", "at": NOW} for t in ("b", "a", "ç", "B")]
    rows = {**_empty_rows(), "tenants": iter(tenants)}
    header = pgb.write_dump(rows, tmp_path / "d.jsonl.gz", NOW)
    assert header["tables"]["tenants"] == {"rows": 4, "checksum": _checksum(tenants, "tenant_id")}
    assert header["tables"]["users"] == {"rows": 0, "checksum": _checksum([], "user_id")}
    got_header, got = pgb.read_dump(tmp_path / "d.jsonl.gz")
    assert got_header == header and got["tenants"] == tenants


def test_a_long_backup_is_encrypted_in_pieces_and_old_ones_still_open(tmp_path, monkeypatch):
    key = Fernet.generate_key().decode()
    plain = tmp_path / "x.jsonl.gz"
    plain.write_bytes(bytes(range(256)) * 10)
    old = tmp_path / "old.fernet"
    old.write_bytes(Fernet(key.encode()).encrypt(plain.read_bytes()))
    monkeypatch.setattr(pgb, "ENC_CHUNK", 1000)
    enc = pgb.encrypt_file(plain, key)
    assert len(enc.read_bytes().split(b"\n")) == 3
    for made in (enc, old):
        assert pgb.decrypt_file(made, key, tmp_path / "back").read_bytes() == plain.read_bytes()
    enc.write_bytes(b"")
    with pytest.raises(ValueError, match="could not be decrypted"):
        pgb.decrypt_file(enc, key, tmp_path / "back")


def test_read_dump_rejects_a_file_that_is_not_a_backup(tmp_path):
    path = tmp_path / "junk.gz"
    with gzip.open(path, "wt") as fh:
        fh.write("not json\n")
    with pytest.raises(ValueError, match="unreadable header"):
        pgb.read_dump(path)

    with gzip.open(path, "wt") as fh:
        fh.write(json.dumps({"format": "something-else", "version": 1}) + "\n")
    with pytest.raises(ValueError, match="is not a"):
        pgb.read_dump(path)


def test_read_dump_rejects_an_unknown_table(tmp_path):
    path = tmp_path / "dump.jsonl.gz"
    pgb.write_dump(_empty_rows(), path, NOW)
    with gzip.open(path, "at") as fh:
        fh.write(json.dumps({"table": "not_a_table", "row": {}}) + "\n")
    with pytest.raises(ValueError, match="unknown table"):
        pgb.read_dump(path)


def test_dump_filename_is_timestamped():
    assert pgb.dump_filename(NOW) == "original-pg-20261001T120000Z.jsonl.gz"


# ── Restore guards (no database) ──────────────────────────────────────────────


class _FakeSession:
    pass


def _fake_scope():
    @contextmanager
    def scope():
        yield _FakeSession()

    return scope


def test_restore_refuses_a_non_empty_target(tmp_path, monkeypatch):
    path = tmp_path / "dump.jsonl.gz"
    pgb.write_dump(_empty_rows(), path, NOW)
    occupied = _empty_rows()
    occupied["tenants"] = [{"tenant_id": "already-here"}]
    monkeypatch.setattr(pgb, "read_all", lambda session: occupied)
    with pytest.raises(RuntimeError, match="not empty"):
        pgb.restore(_fake_scope(), path)


# ── CLI ───────────────────────────────────────────────────────────────────────

_OFFBOX = {
    "BACKUP_OFFBOX_ENABLED": "1",
    "BACKUP_OFFBOX_BUCKET": "bucket",
    "BACKUP_OFFBOX_ENDPOINT": "https://s3.example.test",
    "BACKUP_OFFBOX_ACCESS_KEY_ID": "AKIDEXAMPLE",
    "BACKUP_OFFBOX_SECRET_ACCESS_KEY": "test-secret",
    "BACKUP_ENCRYPTION_KEY": Fernet.generate_key().decode(),
}


@pytest.fixture
def cli_env(monkeypatch):
    for key in list(_OFFBOX) + ["DATABASE_URL"]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://unused/unused")
    import original.db.postgres_session as ps

    monkeypatch.setattr(ps, "session_scope", _fake_scope())
    rows = _empty_rows()
    rows["tenants"] = [{"tenant_id": "t1"}]
    monkeypatch.setattr(pgb, "stream_all", lambda session: rows)
    return monkeypatch


def test_main_fails_without_database_url(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert pgb.main([]) == 1


def test_main_is_a_no_op_when_upload_is_not_configured(cli_env, tmp_path):
    uploads = []
    cli_env.setattr(pgb, "upload", lambda cfg, path: uploads.append(path))
    assert pgb.main([]) == 0
    assert uploads == []


def test_main_reports_missing_upload_settings_as_a_no_op(cli_env):
    cli_env.setenv("BACKUP_OFFBOX_ENABLED", "1")
    assert pgb.main([]) == 0


def test_main_require_upload_fails_when_not_configured(cli_env):
    assert pgb.main(["--require-upload"]) == 1
    cli_env.setenv("BACKUP_OFFBOX_ENABLED", "1")
    assert pgb.main(["--require-upload"]) == 1


def test_main_keeps_a_local_dump_with_out_and_no_upload(cli_env, tmp_path):
    out = tmp_path / "kept.jsonl.gz"
    assert pgb.main(["--out", str(out)]) == 0
    _, rows = pgb.read_dump(out)
    assert rows["tenants"] == [{"tenant_id": "t1"}]


def test_main_uploads_then_removes_the_temp_dump(cli_env):
    for k, v in _OFFBOX.items():
        cli_env.setenv(k, v)
    uploaded = []

    def fake_upload(cfg, path):
        assert path.exists()
        assert path.name.startswith(pgb.FILE_PREFIX)
        uploaded.append(path)

    cli_env.setattr(pgb, "upload", fake_upload)
    assert pgb.main(["--require-upload"]) == 0
    assert len(uploaded) == 1
    assert not uploaded[0].exists()


def test_main_returns_1_when_the_upload_fails(cli_env):
    for k, v in _OFFBOX.items():
        cli_env.setenv(k, v)

    attempted = []

    def boom(cfg, path):
        attempted.append(path)
        raise RuntimeError("off-box upload failed: HTTP 403")

    cli_env.setattr(pgb, "upload", boom)
    assert pgb.main([]) == 1
    assert len(attempted) == 1
    enc = attempted[0]
    assert enc.name.endswith(pgb.ENC_SUFFIX)
    assert not enc.exists()  # the encrypted copy is cleaned up after a failed upload
    assert not enc.with_name(enc.name[: -len(pgb.ENC_SUFFIX)]).exists()  # and so is the plaintext


def test_main_restore_reports_parity(cli_env, tmp_path):
    path = tmp_path / "dump.jsonl.gz"
    pgb.write_dump(_empty_rows(), path, NOW)
    cli_env.setattr(
        pgb,
        "restore",
        lambda scope, p: {
            "parity": True,
            "tables": [{"table": "tenants", "expected": 0, "restored": 0, "ok": True}],
        },
    )
    assert pgb.main(["--restore", str(path)]) == 0
    cli_env.setattr(
        pgb,
        "restore",
        lambda scope, p: {
            "parity": False,
            "tables": [{"table": "tenants", "expected": 1, "restored": 0, "ok": False}],
        },
    )
    assert pgb.main(["--restore", str(path)]) == 1


def test_main_restore_fails_cleanly_on_a_bad_file(cli_env, tmp_path):
    assert pgb.main(["--restore", str(tmp_path / "missing.jsonl.gz")]) == 1


def test_main_restore_with_an_empty_path_fails_instead_of_backing_up(cli_env, caplog):
    """`--restore "$FILE"` after a failed download passes an empty string. It
    must fail, never fall through to dumping (and uploading) the database."""
    for k, v in _OFFBOX.items():
        cli_env.setenv(k, v)
    cli_env.setattr(pgb, "stream_all", lambda session: pytest.fail("must not read the database"))
    cli_env.setattr(pgb, "upload", lambda cfg, path: pytest.fail("must not upload"))
    assert pgb.main(["--restore", ""]) == 1
    assert "empty --restore argument" in caplog.text


def test_encrypt_then_decrypt_round_trips(tmp_path):
    key = Fernet.generate_key().decode()
    plain = tmp_path / "dump.jsonl.gz"
    pgb.write_dump(_empty_rows(), plain, NOW)
    enc = pgb.encrypt_file(plain, key)
    assert enc.name == "dump.jsonl.gz.fernet"
    assert enc.read_bytes()[:2] != plain.read_bytes()[:2]
    out = pgb.decrypt_file(enc, key, tmp_path / "back.jsonl.gz")
    assert out.read_bytes() == plain.read_bytes()


def test_decrypt_with_the_wrong_key_raises_a_clear_error(tmp_path):
    plain = tmp_path / "dump.jsonl.gz"
    pgb.write_dump(_empty_rows(), plain, NOW)
    enc = pgb.encrypt_file(plain, Fernet.generate_key().decode())
    with pytest.raises(ValueError, match="could not be decrypted"):
        pgb.decrypt_file(enc, Fernet.generate_key().decode(), tmp_path / "back.jsonl.gz")
    assert not (tmp_path / "back.jsonl.gz").exists()


def test_require_upload_fails_without_an_encryption_key(cli_env):
    for k, v in _OFFBOX.items():
        cli_env.setenv(k, v)
    cli_env.delenv("BACKUP_ENCRYPTION_KEY")
    cli_env.setattr(pgb, "upload", lambda cfg, path: None)
    assert pgb.main(["--require-upload"]) == 1


def test_upload_is_refused_without_a_key_even_when_not_required(cli_env):
    for k, v in _OFFBOX.items():
        cli_env.setenv(k, v)
    cli_env.delenv("BACKUP_ENCRYPTION_KEY")
    reads = []
    cli_env.setattr(pgb, "stream_all", lambda session: reads.append(session) or _empty_rows())
    cli_env.setattr(pgb, "upload", lambda cfg, path: pytest.fail("must not upload plaintext"))
    assert pgb.main([]) == 1
    assert pgb.main(["--out", "unused.jsonl.gz"]) == 1
    assert reads == []  # refused before the database was read


def test_main_uploads_only_the_encrypted_file(cli_env):
    for k, v in _OFFBOX.items():
        cli_env.setenv(k, v)
    uploaded = []

    def fake_upload(cfg, path):
        assert path.name.endswith(".jsonl.gz.fernet")
        uploaded.append((path, path.read_bytes()))

    cli_env.setattr(pgb, "upload", fake_upload)
    assert pgb.main(["--require-upload"]) == 0
    assert len(uploaded) == 1
    path, data = uploaded[0]
    assert not path.exists()
    assert not path.with_name(path.name[: -len(".fernet")]).exists()
    assert Fernet(_OFFBOX["BACKUP_ENCRYPTION_KEY"].encode()).decrypt(data)[:2] == b"\x1f\x8b"


def test_a_malformed_encryption_key_fails_fast_before_any_dump(cli_env, tmp_path):
    for k, v in _OFFBOX.items():
        cli_env.setenv(k, v)
    cli_env.setenv("BACKUP_ENCRYPTION_KEY", "not-a-fernet-key")
    cli_env.setattr(tempfile, "tempdir", str(tmp_path))
    cli_env.setattr(
        pgb, "stream_all", lambda session: pytest.fail("must not read the database first")
    )
    cli_env.setattr(pgb, "upload", lambda cfg, path: pytest.fail("must not upload"))
    assert pgb.main(["--require-upload"]) == 1
    assert list(tmp_path.iterdir()) == []  # no dump of any kind left behind


def test_restore_decrypts_a_fernet_file(cli_env, tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    cli_env.setattr(tempfile, "tempdir", str(scratch))
    cli_env.setenv("BACKUP_ENCRYPTION_KEY", _OFFBOX["BACKUP_ENCRYPTION_KEY"])
    plain = tmp_path / "dump.jsonl.gz"
    pgb.write_dump(_empty_rows(), plain, NOW)
    enc = pgb.encrypt_file(plain, _OFFBOX["BACKUP_ENCRYPTION_KEY"])
    seen = []

    def fake_restore(scope, p):
        seen.append((pgb.read_dump(p)[0]["format"], p.parent, p.stat().st_mode & 0o777))
        return {"parity": True, "tables": []}

    cli_env.setattr(pgb, "restore", fake_restore)
    assert pgb.main(["--restore", str(enc)]) == 0
    assert seen == [(pgb.FORMAT, scratch, 0o600)]  # a private temp file, not a guessable name
    assert list(scratch.iterdir()) == []  # plaintext not left behind


def test_restore_removes_the_temp_file_when_decryption_fails(cli_env, tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    cli_env.setattr(tempfile, "tempdir", str(scratch))
    plain = tmp_path / "dump.jsonl.gz"
    pgb.write_dump(_empty_rows(), plain, NOW)
    enc = pgb.encrypt_file(plain, Fernet.generate_key().decode())
    cli_env.setenv("BACKUP_ENCRYPTION_KEY", Fernet.generate_key().decode())  # the wrong key
    cli_env.setattr(pgb, "restore", lambda scope, p: pytest.fail("must not restore"))
    assert pgb.main(["--restore", str(enc)]) == 1
    assert list(scratch.iterdir()) == []


def test_restore_of_a_fernet_file_without_the_key_fails_cleanly(cli_env, tmp_path):
    plain = tmp_path / "dump.jsonl.gz"
    pgb.write_dump(_empty_rows(), plain, NOW)
    enc = pgb.encrypt_file(plain, Fernet.generate_key().decode())
    cli_env.delenv("BACKUP_ENCRYPTION_KEY", raising=False)
    assert pgb.main(["--restore", str(enc)]) == 1


# ── Download for the restore drill ────────────────────────────────────────────
# The bucket is faked at urllib's level, so list_keys() and download_latest()
# from scripts/backup_offbox.py run for real against it.

_PFX = "original-pg-backups/"


def _dump_key(stamp: str) -> str:
    return f"{_PFX}original-pg-{stamp}.jsonl.gz.fernet"


def test_upload_collapses_a_repeated_bucket_prefix_for_s3(monkeypatch, tmp_path):
    """S3's bucket is separate from the object key; its name must not be
    repeated inside the configured key prefix."""
    import urllib.parse

    import scripts.backup_offbox as offbox

    bucket_name = "original-pg-backups"
    env = {
        **_OFFBOX,
        "BACKUP_OFFBOX_BUCKET": bucket_name,
        "BACKUP_OFFBOX_PREFIX": f"{bucket_name}/{bucket_name}/",
    }
    cfg = pgb.offbox_config(env)
    source = tmp_path / "original-pg-20261013T000000Z.jsonl.gz.fernet"
    source.write_bytes(b"dummy encrypted bytes")
    captured = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(request, timeout):
        parsed = urllib.parse.urlsplit(request.full_url)
        bucket_path, key = parsed.path.lstrip("/").split("/", 1)
        captured.append((bucket_path, key, request.data.read(), timeout))
        return Response()

    monkeypatch.setattr(offbox.urllib.request, "urlopen", fake_urlopen)

    offbox.upload(cfg, source)

    assert cfg.prefix == f"{bucket_name}/"
    assert captured == [
        (
            bucket_name,
            f"{bucket_name}/{source.name}",
            b"dummy encrypted bytes",
            60,
        )
    ]


def test_restore_drill_restores_encrypted_dump_into_sqlite_url(monkeypatch, tmp_path, caplog):
    key = Fernet.generate_key().decode()
    plain = tmp_path / "backup.jsonl.gz"
    rows = _empty_rows()
    pgb.write_dump(rows, plain, NOW)
    encrypted = pgb.encrypt_file(plain, key)
    target = tmp_path / "restore.sqlite"
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", key)

    result = restore_drill.main(["--database-url", f"sqlite:///{target}", str(encrypted)])

    assert result == 0
    assert "restore parity: OK" in caplog.text
    assert "audit_log" in caplog.text
    assert plain.exists()  # only the drill's private decrypted copy is removed


def test_restore_drill_refuses_configured_database_url(monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", "postgresql://example.invalid/live")
    monkeypatch.setenv("BACKUP_ENCRYPTION_KEY", Fernet.generate_key().decode())
    backup = tmp_path / "does-not-need-to-exist.fernet"

    result = restore_drill.main(
        ["--database-url", "postgres://different-user@example.invalid/live", str(backup)]
    )

    assert result == 1


class _FakeResponse:
    def __init__(self, body: bytes, status: int = 200):
        self.status, self._body = status, body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def bucket(monkeypatch):
    """An in-memory bucket behind urllib.request.urlopen: ListObjectsV2 (with
    its prefix filter) and GetObject. Returns the {key: bytes} store."""
    import scripts.backup_offbox as offbox

    for k in list(_OFFBOX) + ["DATABASE_URL", "BACKUP_OFFBOX_PREFIX"]:
        monkeypatch.delenv(k, raising=False)
    for k, v in _OFFBOX.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("BACKUP_OFFBOX_ENABLED")  # a download needs neither this
    monkeypatch.delenv("BACKUP_ENCRYPTION_KEY")  # nor the key, nor DATABASE_URL
    monkeypatch.setenv("BACKUP_OFFBOX_PREFIX", _PFX)
    objects: dict[str, bytes] = {}

    def fake_urlopen(req, timeout=60):
        assert req.get_method() == "GET"
        url = urllib.parse.urlsplit(req.full_url)
        query = urllib.parse.parse_qs(url.query)
        if query.get("list-type") == ["2"]:
            listed = [k for k in objects if k.startswith(query["prefix"][0])]
            body = "".join(f"<Contents><Key>{k}</Key></Contents>" for k in listed)
            return _FakeResponse(f"<ListBucketResult>{body}</ListBucketResult>".encode())
        key = urllib.parse.unquote(url.path).split("/bucket/", 1)[1]
        return _FakeResponse(objects[key])

    monkeypatch.setattr(offbox.urllib.request, "urlopen", fake_urlopen)
    return objects


def test_newest_backup_key_goes_by_the_name_timestamp_not_listing_order():
    keys = [_dump_key("20261003T083000Z"), _dump_key("20261010T083000Z")]
    keys.append(_dump_key("20261007T083000Z"))
    assert pgb.newest_backup_key(keys, _PFX) == _dump_key("20261010T083000Z")


def test_newest_backup_key_skips_everything_that_is_not_an_encrypted_dump():
    oldest = _dump_key("20261001T083000Z")
    keys = [
        "elsewhere/original-pg-20261011T083000Z.jsonl.gz.fernet",  # another prefix
        f"{_PFX}original-pg-20261011T083000Z.jsonl.gz",  # a plaintext dump
        f"{_PFX}old/original-pg-20261011T083000Z.jsonl.gz.fernet",  # nested deeper
        _dump_key("20261311T083000Z"),  # month 13: shaped like a time, is not one
        f"{_PFX}profiles-20261011-083000.db",  # the SQLite-era backup name
        oldest,
    ]
    assert pgb.newest_backup_key(keys, _PFX) == oldest
    assert pgb.newest_backup_key(keys[:-1], _PFX) is None


def test_download_latest_saves_the_newest_dump_and_prints_its_path(bucket, tmp_path, capsys):
    bucket[_dump_key("20261009T083000Z")] = b"older"
    bucket[_dump_key("20261010T083000Z")] = b"newest"
    bucket[f"{_PFX}notes.txt"] = b"not a backup"
    bucket[_dump_key("20261011T083000Z").replace(_PFX, "original-backups/")] = b"wrong prefix"
    dest = tmp_path / "drill"  # created on demand

    assert pgb.main(["--download-latest", str(dest)]) == 0

    got = dest / "original-pg-20261010T083000Z.jsonl.gz.fernet"
    assert capsys.readouterr().out == f"{got}\n"  # only the path, for a shell to capture
    assert got.read_bytes() == b"newest"
    assert [p.name for p in dest.iterdir()] == [got.name]


def test_download_latest_fails_clearly_when_nothing_matches(bucket, tmp_path, caplog):
    bucket[f"{_PFX}original-pg-20261010T083000Z.jsonl.gz"] = b"plaintext, never uploaded"
    bucket["original-backups/profiles-20261010-083000.db"] = b"sqlite era"
    dest = tmp_path / "drill"

    assert pgb.main(["--download-latest", str(dest)]) == 1

    message = "no original-pg-*.jsonl.gz.fernet object under bucket/original-pg-backups/"
    assert message in caplog.text
    assert not dest.exists()


def test_download_latest_fails_clearly_without_bucket_settings(monkeypatch, tmp_path, caplog):
    for k in _OFFBOX:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("BACKUP_OFFBOX_BUCKET", "bucket")
    monkeypatch.setattr(pgb, "list_keys", lambda cfg: pytest.fail("must not call the bucket"))

    assert pgb.main(["--download-latest", str(tmp_path)]) == 1

    assert (
        "bucket not configured (missing BACKUP_OFFBOX_ENDPOINT, BACKUP_OFFBOX_ACCESS_KEY_ID, "
        "BACKUP_OFFBOX_SECRET_ACCESS_KEY)" in caplog.text
    )


def test_download_latest_reports_a_bucket_error(bucket, monkeypatch, tmp_path, caplog):
    import scripts.backup_offbox as offbox

    def denied(req, timeout=60):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)

    monkeypatch.setattr(offbox.urllib.request, "urlopen", denied)
    assert pgb.main(["--download-latest", str(tmp_path)]) == 1
    assert "403" in caplog.text


def test_download_warns_when_the_listing_may_be_truncated(monkeypatch, tmp_path, caplog):
    keys = [f"{_PFX}junk-{i:04d}" for i in range(pgb.LIST_PAGE_LIMIT - 1)]
    keys.append(_dump_key("20261010T083000Z"))
    monkeypatch.setattr(pgb, "list_keys", lambda cfg: keys)
    monkeypatch.setattr(pgb, "download_latest", lambda cfg, dest, key: dest.write_bytes(b"x"))
    cfg = pgb.OffboxConfig({**_OFFBOX, "BACKUP_OFFBOX_PREFIX": _PFX})

    path = pgb.download_newest(cfg, tmp_path)

    assert path == tmp_path / "original-pg-20261010T083000Z.jsonl.gz.fernet"
    assert "newer backups may be missing" in caplog.text


def test_download_latest_and_restore_are_exclusive(tmp_path):
    with pytest.raises(SystemExit):
        pgb.main(["--download-latest", str(tmp_path), "--restore", "x.jsonl.gz.fernet"])


# ── Round trip through a real Postgres ────────────────────────────────────────


@pytest.mark.postgres
def test_dump_wipe_restore_round_trip_has_parity(seeded_sqlite, fresh_pg, tmp_path):  # noqa: F811
    from original.db import postgres_session
    from original.db.models.live import LiveBase
    from original.db.postgres_session import session_scope
    from scripts.migrate_sqlite_to_pg import migrate

    assert migrate(seeded_sqlite)["parity"] is True
    with session_scope() as session:
        before = pgb.read_all(session)
    assert sum(len(r) for r in before.values()) > 0

    path = tmp_path / "dump.jsonl.gz"
    pgb.write_dump(before, path)

    engine = postgres_session.get_engine()
    LiveBase.metadata.drop_all(bind=engine)
    LiveBase.metadata.create_all(bind=engine)

    report = pgb.restore(session_scope, path)
    assert report["parity"] is True, report
    assert {t["table"] for t in report["tables"]} == {m.name for m in MIGRATORS}

    with pytest.raises(RuntimeError, match="not empty"):
        pgb.restore(session_scope, path)


def test_the_pilot_declares_the_backup_crypto_dependency_directly():
    """The backup job imports Fernet. cryptography must be a direct pilot
    requirement, not a passenger of python-jose (kept only for deferred LTI),
    and pinned at the lock's version so the lock stays consistent."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    direct = (root / "requirements-pilot.txt").read_text()
    lock = (root / "requirements-pilot.lock.txt").read_text()
    pinned = re.search(r"^cryptography==(\S+)$", lock, flags=re.MULTILINE)
    assert pinned, "requirements-pilot.lock.txt does not pin cryptography"
    assert re.search(rf"^cryptography=={re.escape(pinned.group(1))}\s*$", direct, re.MULTILINE)
    entry = lock.split(f"cryptography=={pinned.group(1)}\n", 1)[1].split("\n", 3)
    assert any("-r requirements-pilot.txt" in line for line in entry[:3]), entry[:3]


# ── A database behind the code ────────────────────────────────────────────────
# The cron job builds from every merge to main; the web service, whose deploy
# runs the migrations, is deployed by hand.

_BEFORE_COURSE_JOINS = "c3e7a9d1f5b8"
_COURSE_JOIN_TABLES = ("bluebook_course_joins", "bluebook_join_requests")


@pytest.fixture
def schema_without_course_joins(tmp_path):
    """A live schema (on SQLite) lacking the course-join tables. Yields a
    function that stamps alembic_version and returns a session."""
    engine = create_engine(f"sqlite:///{tmp_path / 'behind.db'}")
    LiveBase.metadata.create_all(engine)
    with engine.begin() as conn:
        for name in _COURSE_JOIN_TABLES:
            conn.execute(text(f"DROP TABLE {name}"))
    sessions = []

    def stamped(revision):
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
            conn.execute(text("INSERT INTO alembic_version VALUES (:r)"), {"r": revision})
        sessions.append(Session(engine))
        return sessions[-1]

    yield stamped
    for session in sessions:
        session.close()
    engine.dispose()


def test_read_all_skips_tables_a_pending_migration_will_create(schema_without_course_joins, caplog):
    rows = pgb.read_all(schema_without_course_joins(_BEFORE_COURSE_JOINS))
    assert set(rows) == {m.name for m in MIGRATORS}
    for name in _COURSE_JOIN_TABLES:
        assert rows[name] == []
        assert name in caplog.text


def test_read_all_fails_on_a_missing_table_when_the_schema_is_current(
    schema_without_course_joins,
):
    head = ScriptDirectory(str(pgb.MIGRATIONS_DIR)).get_current_head()
    with pytest.raises(OperationalError, match="bluebook_course_joins"):
        pgb.read_all(schema_without_course_joins(head))


def test_read_all_fails_on_a_missing_table_at_a_revision_this_code_lacks(
    schema_without_course_joins,
):
    with pytest.raises(OperationalError, match="bluebook_course_joins"):
        pgb.read_all(schema_without_course_joins("ffffffffffff"))
