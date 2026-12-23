"""Where uploaded PDFs are kept: local disk in development, a Cloud Storage bucket in production.

The bucket also has a lifecycle delete rule, as a backstop for the purge job.
"""

import contextlib
from pathlib import Path
from typing import Protocol

from refcheck.config import Settings


class Storage(Protocol):
    def save(self, key: str, data: bytes) -> str: ...
    def load(self, uri: str) -> bytes: ...
    def delete(self, uri: str) -> None: ...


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

    def delete(self, uri: str) -> None:
        Path(uri.removeprefix("file://")).unlink(missing_ok=True)


class GcsStorage:
    def __init__(self, bucket: str) -> None:
        from google.cloud import storage

        self._name = bucket
        self._bucket = storage.Client().bucket(bucket)

    def _key(self, uri: str) -> str:
        prefix = f"gs://{self._name}/"
        if not uri.startswith(prefix):
            raise ValueError("object is not in the configured bucket")
        return uri.removeprefix(prefix)

    def save(self, key: str, data: bytes) -> str:
        self._bucket.blob(key).upload_from_string(data, content_type="application/pdf")
        return f"gs://{self._name}/{key}"

    def load(self, uri: str) -> bytes:
        content: bytes = self._bucket.blob(self._key(uri)).download_as_bytes()
        return content

    def delete(self, uri: str) -> None:
        from google.api_core.exceptions import NotFound

        with contextlib.suppress(NotFound):
            self._bucket.blob(self._key(uri)).delete()


def make_storage(settings: Settings) -> Storage:
    if settings.storage_bucket:
        return GcsStorage(settings.storage_bucket)
    return LocalStorage(settings.storage_dir)
