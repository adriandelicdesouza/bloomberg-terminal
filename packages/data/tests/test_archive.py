"""Raw archive codecs: zstd default (D43), gzip still readable, integrity checks."""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest
from platform_data.archive import (
    ArchiveIntegrityError,
    GzipCodec,
    RawArchive,
    ZstdCodec,
    codec_for_bytes,
)

PAYLOAD = b"Date,10 Yr\n2026-12-01,4.12\n" * 50


def test_default_codec_is_zstd(tmp_path: Path) -> None:
    arch = RawArchive(tmp_path)
    assert isinstance(arch.codec, ZstdCodec)
    stored = arch.store("us_treasury", PAYLOAD)
    assert stored.relative_path.endswith(".zst")
    assert (tmp_path / stored.relative_path).read_bytes()[:4] == b"\x28\xb5\x2f\xfd"


@pytest.mark.parametrize("codec", [ZstdCodec(), GzipCodec()], ids=["zstd", "gzip"])
def test_round_trip_each_codec(tmp_path: Path, codec) -> None:
    arch = RawArchive(tmp_path, codec=codec)
    stored = arch.store("bank_of_canada", PAYLOAD)
    assert stored.size == len(PAYLOAD)
    assert stored.stored_size < len(PAYLOAD)
    assert arch.load(stored.relative_path, stored.sha256) == PAYLOAD


def test_store_is_idempotent(tmp_path: Path) -> None:
    arch = RawArchive(tmp_path)
    first = arch.store("bank_of_canada", PAYLOAD)
    second = arch.store("bank_of_canada", PAYLOAD)
    assert first.already_present is False
    assert second.already_present is True
    assert second.relative_path == first.relative_path


def test_old_gzip_payload_readable_after_default_switch(tmp_path: Path) -> None:
    # Written the way the pre-D43 default archived it: gzip, .gz suffix.
    sha = __import__("hashlib").sha256(PAYLOAD).hexdigest()
    rel = f"us_treasury/{sha[:2]}/{sha}.gz"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_bytes(gzip.compress(PAYLOAD, mtime=0))

    arch = RawArchive(tmp_path)  # default is now zstd
    assert arch.load(rel, sha) == PAYLOAD


def test_store_reuses_existing_gzip_copy(tmp_path: Path) -> None:
    sha = __import__("hashlib").sha256(PAYLOAD).hexdigest()
    rel = f"us_treasury/{sha[:2]}/{sha}.gz"
    (tmp_path / rel).parent.mkdir(parents=True)
    (tmp_path / rel).write_bytes(gzip.compress(PAYLOAD, mtime=0))

    stored = RawArchive(tmp_path).store("us_treasury", PAYLOAD)
    assert stored.already_present is True
    assert stored.relative_path == rel
    assert not list(tmp_path.rglob("*.zst"))


def test_codec_detection_by_magic_bytes() -> None:
    assert isinstance(codec_for_bytes(GzipCodec().compress(PAYLOAD)), GzipCodec)
    assert isinstance(codec_for_bytes(ZstdCodec().compress(PAYLOAD)), ZstdCodec)
    with pytest.raises(ValueError):
        codec_for_bytes(b"plain text, not compressed")


def test_corrupted_payload_fails_hash_check(tmp_path: Path) -> None:
    arch = RawArchive(tmp_path)
    stored = arch.store("bank_of_canada", PAYLOAD)
    other = arch.store("bank_of_canada", b"something else entirely")
    target = tmp_path / stored.relative_path
    target.chmod(0o644)  # archive files are stored read-only
    target.write_bytes((tmp_path / other.relative_path).read_bytes())
    with pytest.raises(ArchiveIntegrityError):
        arch.load(stored.relative_path, stored.sha256)
