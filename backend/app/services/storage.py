import uuid
from pathlib import Path

from app.core.config import get_settings

BUCKETS = ("avatars", "licenses", "clinical-documents", "imaging", "exercise-media", "reports")


class StorageService:
    # يجهّز مخزن الملفات المحلي أو مخزن مينيو.
    def __init__(self) -> None:
        self.settings = get_settings()
        self.root = Path(self.settings.storage_root)

    # ينشئ مجلدات التخزين عند الإقلاع.
    def ensure_layout(self) -> None:
        for bucket in BUCKETS:
            (self.root / bucket).mkdir(parents=True, exist_ok=True)
        if self.settings.storage_backend == "minio":
            self._ensure_minio_buckets()

    # يفتح عميل مينيو عند اختيار هذا المخزن.
    def _client(self):
        from minio import Minio

        return Minio(
            self.settings.minio_endpoint,
            access_key=self.settings.minio_access_key,
            secret_key=self.settings.minio_secret_key,
            secure=self.settings.minio_secure,
        )

    # ينشئ الحاويات الناقصة في مينيو.
    def _ensure_minio_buckets(self) -> None:
        client = self._client()
        for bucket in BUCKETS:
            if not client.bucket_exists(bucket):
                client.make_bucket(bucket)

    # يحفظ الملف ويُرجع مفتاح الوصول إليه.
    def save_bytes(self, bucket: str, filename: str, data: bytes, content_type: str) -> str:
        if bucket not in BUCKETS:
            raise ValueError("unknown_bucket")
        key = f"{uuid.uuid4().hex}-{Path(filename).name}"
        if self.settings.storage_backend == "minio":
            from io import BytesIO

            self._client().put_object(bucket, key, BytesIO(data), length=len(data), content_type=content_type)
            return f"s3://{bucket}/{key}"

        destination = self.root / bucket / key
        destination.write_bytes(data)
        return f"local://{bucket}/{key}"

    # يقرأ ملفاً خاصاً من المسار المحلي أو من مينيو.
    def read_bytes(self, uri: str) -> bytes:
        if uri.startswith("local://"):
            bucket, key = uri.removeprefix("local://").split("/", 1)
            path = (self.root / bucket / key).resolve()
            if self.root.resolve() not in path.parents or not path.is_file():
                raise FileNotFoundError(uri)
            return path.read_bytes()
        if uri.startswith("/media/avatars/"):
            path = (self.root / "avatars" / Path(uri).name).resolve()
            if not path.is_file():
                raise FileNotFoundError(uri)
            return path.read_bytes()
        if uri.startswith("s3://") and self.settings.storage_backend == "minio":
            _, rest = uri.split("://", 1)
            bucket, key = rest.split("/", 1)
            response = self._client().get_object(bucket, key)
            try:
                return response.read()
            finally:
                response.close()
                response.release_conn()
        raise FileNotFoundError(uri)


storage = StorageService()
