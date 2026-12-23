"""Store fetched files untouched, with a fingerprint for each, and read them back checked.

Every source (EIA, NOAA) lands its data through this module, so the same guarantees hold
for all of them: a fetch appears completely or not at all, and a file that changed after it
was fetched is refused.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError
from urllib.request import Request, urlopen

Get = Callable[[str], bytes]


class IngestError(Exception):
    """The fetch or the stored copy can't be trusted. Messages never contain a URL or key."""


class NotFound(IngestError):
    """The source has no such file."""


def http_get(url: str) -> bytes:
    # No custom User-Agent: EIA's edge refuses client names it doesn't know (403),
    # but accepts the standard library's own.
    try:
        with urlopen(Request(url), timeout=120) as r:
            return r.read()
    except HTTPError as e:  # re-raised without the URL, which may hold a key
        if e.code == 404:
            raise NotFound("not found") from None
        # The server writes the reason text and could repeat the URL in it, so only the code is kept.
        raise IngestError(f"request failed: HTTP {e.code}") from None
    except Exception as e:
        raise IngestError(f"request failed: {type(e).__name__}") from None


class RawWriter:
    """Collects files in a hidden temporary folder; commit() renames it into place.

    Used as a context manager: leaving the block without commit() removes everything.
    """

    def __init__(self, raw_root: Path, entries_key: str = "files"):
        self.raw_root = Path(raw_root)
        self.raw_root.mkdir(parents=True, exist_ok=True)
        self.entries_key = entries_key
        self.entries: list[dict] = []
        self._tmp: Path | None = Path(tempfile.mkdtemp(dir=self.raw_root, prefix=".partial-"))

    def add(self, name: str, body: bytes, **info) -> None:
        (self._tmp / name).write_bytes(body)
        self.entries.append(
            {"file": name, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body), **info}
        )

    def commit(self, folder_name: str, manifest: dict) -> Path:
        manifest = {**manifest, self.entries_key: self.entries}
        (self._tmp / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        final = self.raw_root / folder_name
        os.rename(self._tmp, final)
        self._tmp = None
        return final

    def __enter__(self) -> "RawWriter":
        return self

    def __exit__(self, *exc) -> None:
        if self._tmp is not None:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None


def read_verified(run_dir: Path, entries_key: str = "files") -> tuple[dict, list[tuple[dict, bytes]]]:
    """Return the manifest and each stored file's bytes, after checking every fingerprint."""
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    out = []
    for entry in manifest[entries_key]:
        body = (run_dir / entry["file"]).read_bytes()
        if hashlib.sha256(body).hexdigest() != entry["sha256"]:
            raise IngestError(f"{entry['file']} has changed since it was fetched")
        out.append((entry, body))
    return manifest, out
