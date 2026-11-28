"""S3 registry store tests with a fake boto3 client."""

from __future__ import annotations

from pathlib import Path

from app.services.registry.store import S3RegistryStore


class _FakeBody:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def head_bucket(self, Bucket: str) -> None:  # noqa: N803
        return None

    def create_bucket(self, Bucket: str) -> None:  # noqa: N803
        return None

    def put_object(self, Bucket: str, Key: str, Body: bytes) -> None:  # noqa: N803
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket: str, Key: str) -> dict:  # noqa: N803
        return {"Body": _FakeBody(self.objects[(Bucket, Key)])}


def test_s3_register_activate_download(tmp_path: Path):
    fake = FakeS3()
    store = S3RegistryStore(
        str(tmp_path),
        endpoint="http://127.0.0.1:9000",
        bucket="ai-core-registry",
        access_key="x",
        secret_key="y",
        client=fake,
    )
    entry = store.register(
        model_key="ppe",
        version="1.0.0",
        artifact=b"weights-bytes",
        activate=True,
        class_list=["helmet"],
    )
    assert entry.isCurrent is True
    assert entry.sha256
    assert fake.objects

    listed = store.list_models()
    assert listed[0].modelKey == "ppe"
    assert listed[0].currentVersion == "1.0.0"

    store.register(model_key="ppe", version="1.1.0", artifact=b"v2", activate=False)
    act = store.activate("ppe", "1.1.0")
    assert act is not None and act.isCurrent is True

    blob = store.get_artifact("ppe", "1.1.0")
    assert blob == b"v2"
