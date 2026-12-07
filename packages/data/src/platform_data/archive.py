"""Content-addressed raw payload archive (spec 05 ``raw_ref``; ERP archive.py).

Payloads are stored once per SHA-256 as
``<root>/<provider>/<aa>/<sha256>.<codec.suffix>``, written atomically (temp file,
fsync, rename) and never modified. :meth:`RawArchive.load` re-checks the hash, so a
corrupted archive cannot be parsed silently.

The codec is pluggable (:class:`Codec`). The default is zstd (D43, #174). Payloads
archived with gzip stay readable: :meth:`RawArchive.load` picks the decoder from the
file's magic bytes, not from the configured codec, so the default can change without
touching old data.
"""

from __future__ import annotations

import gzip
import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import zstandard


class ArchiveIntegrityError(Exception):
    """A stored payload does not match its hash."""


class Codec(Protocol):
    """Compression codec. ``suffix`` becomes part of the file name, without the dot."""

    suffix: str

    def compress(self, data: bytes) -> bytes: ...

    def decompress(self, data: bytes) -> bytes: ...


class GzipCodec:
    """Stdlib gzip. ``mtime=0`` keeps output byte-identical for identical input."""

    suffix = "gz"

    def __init__(self, level: int = 9) -> None:
        self.level = level

    def compress(self, data: bytes) -> bytes:
        return gzip.compress(data, compresslevel=self.level, mtime=0)

    def decompress(self, data: bytes) -> bytes:
        return gzip.decompress(data)


class ZstdCodec:
    """zstd via the ``zstandard`` package (D43). The default codec for new payloads."""

    suffix = "zst"

    def __init__(self, level: int = 10) -> None:
        self.level = level

    def compress(self, data: bytes) -> bytes:
        # Frame carries the content size, so output is deterministic for a given input.
        return zstandard.ZstdCompressor(level=self.level).compress(data)

    def decompress(self, data: bytes) -> bytes:
        return zstandard.ZstdDecompressor().decompress(data)


_CODECS: dict[str, Codec] = {"gz": GzipCodec(), "zst": ZstdCodec()}
_MAGIC: tuple[tuple[bytes, str], ...] = (
    (b"\x1f\x8b", "gz"),
    (b"\x28\xb5\x2f\xfd", "zst"),
)


def codec_for_bytes(data: bytes) -> Codec:
    """Return the codec whose magic bytes start ``data``. Raises if none match."""
    for magic, suffix in _MAGIC:
        if data.startswith(magic):
            return _CODECS[suffix]
    raise ValueError("unrecognised archive payload: no gzip or zstd magic bytes")


@dataclass(frozen=True, slots=True)
class StoredPayload:
    sha256: str
    relative_path: str  # the value to store as Payload.raw_ref
    size: int  # uncompressed bytes
    stored_size: int  # bytes on disk
    already_present: bool


_PROVIDER = re.compile(r"^[a-z][a-z0-9_]{1,31}$")


class RawArchive:
    def __init__(self, root: Path, codec: Codec | None = None) -> None:
        self.root = root
        self.codec: Codec = codec or ZstdCodec()

    def _relative(self, provider: str, sha: str) -> str:
        if not _PROVIDER.fullmatch(provider):
            raise ValueError(f"invalid provider code {provider!r}")
        return f"{provider}/{sha[:2]}/{sha}.{self.codec.suffix}"

    def store(self, provider: str, payload: bytes) -> StoredPayload:
        sha = hashlib.sha256(payload).hexdigest()
        rel = self._relative(provider, sha)
        target = self.root / rel
        # A copy archived earlier under another codec (e.g. gzip) counts as present.
        for suffix in _CODECS:
            existing = self.root / f"{provider}/{sha[:2]}/{sha}.{suffix}"
            if existing.exists():
                return StoredPayload(
                    sha,
                    existing.relative_to(self.root).as_posix(),
                    len(payload),
                    existing.stat().st_size,
                    True,
                )
        target.parent.mkdir(parents=True, exist_ok=True)
        compressed = self.codec.compress(payload)
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(compressed)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, 0o444)
            os.replace(tmp, target)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return StoredPayload(sha, rel, len(payload), len(compressed), False)

    def _decoder(self, relative_path: str, raw: bytes) -> Codec:
        # Configured codec's own suffix -> use it. Otherwise sniff gzip/zstd magic
        # bytes, so old gzip payloads read back under the zstd default. Unknown
        # bytes fall back to the configured codec (custom codecs have no magic).
        if relative_path.endswith(f".{self.codec.suffix}"):
            return self.codec
        try:
            return codec_for_bytes(raw)
        except ValueError:
            return self.codec

    def load(self, relative_path: str, expected_sha256: str) -> bytes:
        raw = (self.root / relative_path).read_bytes()
        data = self._decoder(relative_path, raw).decompress(raw)
        if hashlib.sha256(data).hexdigest() != expected_sha256:
            raise ArchiveIntegrityError(f"hash mismatch for {relative_path}")
        return data
