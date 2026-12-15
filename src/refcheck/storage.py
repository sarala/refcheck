"""Where uploaded PDFs are kept.

M0 stores files on local disk. M5 adds a Cloud Storage backend behind the same
interface, with a 7-day lifecycle delete rule on the bucket.
"""

from pathlib import Path
from typing import Protocol


class Storage(Protocol):
    def save(self, key: str, data: bytes) -> str: ...
    def load(self, uri: str) -> bytes: ...


class LocalStorage:
    def __init__(self, root: str) -> None:
        self.root = Path(root)

    def save(self, key: str, data: bytes) -> str:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return f"file://{path.resolve()}"

    def load(self, uri: str) -> bytes:
        return Path(uri.removeprefix("file://")).read_bytes()
