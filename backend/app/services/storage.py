import os
import re
import uuid
import logging
from typing import Optional, Tuple
from fastapi import HTTPException, status

from app.core.config import Settings, get_settings

logger = logging.getLogger("app.storage")


def sanitize_filename(filename: str) -> str:
    """Sanitize original filename to strip directory paths and hazardous characters."""
    clean_name = os.path.basename(filename)
    clean_name = re.sub(r"[^a-zA-Z0-9._-]", "_", clean_name)
    return clean_name or "document.pdf"


def validate_pdf_file(filename: str, content_type: Optional[str], file_bytes: bytes, max_size_bytes: int) -> None:
    """Strictly validate uploaded document for valid PDF format, MIME type, and size limits."""
    # 1. Validate file extension
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format: Only PDF documents are allowed (.pdf extension required)",
        )

    # 2. Validate MIME type
    if content_type and content_type.lower() not in ("application/pdf", "application/x-pdf", "binary/octet-stream"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid MIME type '{content_type}': Expected 'application/pdf'",
        )

    # 3. Validate file size
    if len(file_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty (0 bytes)",
        )

    if len(file_bytes) > max_size_bytes:
        max_mb = max_size_bytes / (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File exceeds maximum allowed size limit of {max_mb:.1f} MB",
        )

    # 4. Validate PDF magic byte header (%PDF-)
    if not file_bytes.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Corrupted or invalid PDF content: Missing '%PDF-' header signature",
        )


def validate_academic_file(
    filename: str,
    content_type: Optional[str],
    file_bytes: bytes,
    max_size_bytes: int,
) -> str:
    """Strictly validate uploaded document for valid PDF or PPTX format, MIME type, and size limits.

    Returns:
        canonical MIME type (str): 'application/pdf' or 'application/vnd.openxmlformats-officedocument.presentationml.presentation'
    """
    clean_name = (filename or "").lower().strip()
    is_pdf = clean_name.endswith(".pdf")
    is_pptx = clean_name.endswith(".pptx")

    # 1. Validate file extension
    if not (is_pdf or is_pptx):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file format: Only PDF documents are allowed (.pdf or .pptx extension required)",
        )

    # 2. Validate file size
    if len(file_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty (0 bytes)",
        )

    if len(file_bytes) > max_size_bytes:
        max_mb = max_size_bytes / (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File exceeds maximum allowed size limit of {max_mb:.1f} MB",
        )

    # 3. Validate PDF format
    if is_pdf:
        if content_type and content_type.lower() not in (
            "application/pdf",
            "application/x-pdf",
            "binary/octet-stream",
            "application/octet-stream",
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid MIME type '{content_type}': Expected 'application/pdf'",
            )

        if not file_bytes.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Corrupted or invalid PDF content: Missing '%PDF-' header signature",
            )
        return "application/pdf"

    # 4. Validate PPTX format
    allowed_pptx_mimes = (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/x-zip-compressed",
        "application/zip",
        "binary/octet-stream",
        "application/octet-stream",
    )
    if content_type and content_type.lower() not in allowed_pptx_mimes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Invalid MIME type '{content_type}': Expected "
                "'application/vnd.openxmlformats-officedocument.presentationml.presentation'"
            ),
        )

    # Validate ZIP magic byte signature (PK\x03\x04)
    if not file_bytes.startswith(b"PK\x03\x04"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Corrupted or invalid PPTX content: Missing 'PK' zip header signature",
        )

    # Validate zip integrity
    import io
    import zipfile
    if not zipfile.is_zipfile(io.BytesIO(file_bytes)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Corrupted or invalid PPTX content: File is not a valid presentation zip archive",
        )

    return "application/vnd.openxmlformats-officedocument.presentationml.presentation"


class StorageService:
    """StorageService abstraction providing upload, delete, and URL resolution

    Supports standard S3-compatible cloud storage (AWS S3, MinIO, Cloudflare R2)
    as well as Supabase Cloud Storage REST endpoints and test-suite in-memory mocks.
    """

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self.bucket = self.settings.SUPABASE_BUCKET or self.settings.STORAGE_BUCKET or "ktu-documents"
        self._s3_client = None

        # Check provider configuration
        self.has_s3_creds = bool(self.settings.STORAGE_ACCESS_KEY and self.settings.STORAGE_SECRET_KEY)
        self.has_supabase_creds = bool(self.settings.SUPABASE_URL and self.settings.SUPABASE_SERVICE_KEY)
        self.is_test_env = self.settings.APP_ENV == "test"
        self._mock_storage: dict[str, bytes] = {}

        if self.has_s3_creds and not self.is_test_env:
            self._init_s3()

    def _init_s3(self):
        try:
            import boto3
            from botocore.config import Config

            client_kwargs = {
                "service_name": "s3",
                "aws_access_key_id": self.settings.STORAGE_ACCESS_KEY,
                "aws_secret_access_key": self.settings.STORAGE_SECRET_KEY,
                "region_name": self.settings.STORAGE_REGION,
                "config": Config(signature_version="s3v4"),
            }
            if self.settings.STORAGE_ENDPOINT:
                client_kwargs["endpoint_url"] = self.settings.STORAGE_ENDPOINT

            self._s3_client = boto3.client(**client_kwargs)
            logger.info(f"Initialized S3 storage client for bucket: {self.bucket}")
        except Exception as exc:
            logger.error(f"Failed to initialize S3 storage client: {exc}")
            self._s3_client = None

    async def upload_file(
        self,
        file_bytes: bytes,
        file_name: str,
        content_type: str = "application/pdf",
        folder: str = "academic",
    ) -> Tuple[str, str]:
        """Upload a file to cloud object storage.

        Returns:
            Tuple[str, str]: (storage_path, file_url)
        """
        clean_name = sanitize_filename(file_name)
        unique_id = uuid.uuid4().hex[:12]
        storage_path = f"{folder}/{unique_id}_{clean_name}"

        # 1. Test environment mock
        if self.is_test_env:
            self._mock_storage[storage_path] = file_bytes
            mock_url = f"https://mock-storage.ktu.edu/{self.bucket}/{storage_path}"
            logger.info(f"[TestMode] Stored mock file at {storage_path}")
            return storage_path, mock_url

        # 2. S3-compatible cloud storage
        if self._s3_client:
            try:
                self._s3_client.put_object(
                    Bucket=self.bucket,
                    Key=storage_path,
                    Body=file_bytes,
                    ContentType=content_type,
                )
                file_url = self.get_file_url(storage_path)
                logger.info(f"Uploaded {storage_path} to S3 bucket {self.bucket}")
                return storage_path, file_url
            except Exception as exc:
                logger.error(f"S3 upload failed for {storage_path}: {exc}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Cloud storage upload error: {exc}",
                )

        # 3. Supabase Storage REST API
        if self.has_supabase_creds:
            try:
                import httpx

                url = f"{self.settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/{self.bucket}/{storage_path}"
                headers = {
                    "Authorization": f"Bearer {self.settings.SUPABASE_SERVICE_KEY}",
                    "apikey": self.settings.SUPABASE_SERVICE_KEY,
                    "Content-Type": content_type,
                }
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.post(url, headers=headers, content=file_bytes)
                    if resp.status_code not in (200, 201):
                        logger.error(f"Supabase storage upload failed ({resp.status_code}): {resp.text}")
                        raise HTTPException(
                            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail=f"Cloud storage upload failed: {resp.text}",
                        )

                file_url = self.get_file_url(storage_path)
                logger.info(f"Uploaded {storage_path} to Supabase bucket {self.bucket}")
                return storage_path, file_url
            except HTTPException:
                raise
            except Exception as exc:
                logger.error(f"Supabase storage upload exception: {exc}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Cloud storage upload error: {exc}",
                )

        # Fallback if no cloud provider configured
        logger.warning(f"No cloud storage credentials configured! Generating path {storage_path}")
        return storage_path, f"https://storage.placeholder/{self.bucket}/{storage_path}"

    async def delete_file(self, storage_path: str) -> bool:
        """Safely remove a file object from cloud storage."""
        if not storage_path:
            return True

        if self.is_test_env:
            logger.info(f"[TestMode] Deleted mock file at {storage_path}")
            return True

        # S3 delete
        if self._s3_client:
            try:
                self._s3_client.delete_object(Bucket=self.bucket, Key=storage_path)
                logger.info(f"Deleted S3 object: {storage_path}")
                return True
            except Exception as exc:
                logger.warning(f"Failed to delete S3 object {storage_path}: {exc}")
                return False

        # Supabase delete
        if self.has_supabase_creds:
            try:
                import httpx

                url = f"{self.settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/{self.bucket}/{storage_path}"
                headers = {
                    "Authorization": f"Bearer {self.settings.SUPABASE_SERVICE_KEY}",
                    "apikey": self.settings.SUPABASE_SERVICE_KEY,
                }
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.delete(url, headers=headers)
                    if resp.status_code in (200, 204, 404):
                        logger.info(f"Deleted Supabase object: {storage_path}")
                        return True
                    logger.warning(f"Supabase delete failed ({resp.status_code}): {resp.text}")
                    return False
            except Exception as exc:
                logger.warning(f"Failed to delete Supabase object {storage_path}: {exc}")
                return False

        return True

    async def download_file(self, storage_path: str) -> bytes:
        """Download a file's raw bytes from cloud object storage.

        Args:
            storage_path: Relative storage path of the file (e.g. 'academic/abc.pdf')

        Returns:
            bytes: Content bytes of the file.
        """
        if not storage_path:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Storage path is required to download file",
            )

        # 1. Test environment mock
        if self.is_test_env:
            if hasattr(self, "_mock_storage") and storage_path in self._mock_storage:
                return self._mock_storage[storage_path]
            # Return minimal valid PDF bytes as fallback in test mode
            return (
                b"%PDF-1.4\n1 0 obj\n<<\n/Type /Catalog\n/Pages 2 0 R\n>>\nendobj\n"
                b"2 0 obj\n<<\n/Type /Pages\n/Kids [3 0 R]\n/Count 1\n>>\nendobj\n"
                b"3 0 obj\n<<\n/Type /Page\n/Parent 2 0 R\n/MediaBox [0 0 612 792]\n>>\nendobj\n"
                b"xref\n0 4\n0000000000 65535 f \n0000000010 00000 n \n0000000060 00000 n \n0000000117 00000 n \n"
                b"trailer\n<<\n/Size 4\n/Root 1 0 R\n>>\nstartxref\n214\n%%EOF"
            )

        # 2. S3-compatible cloud storage
        if self._s3_client:
            try:
                resp = self._s3_client.get_object(Bucket=self.bucket, Key=storage_path)
                return resp["Body"].read()
            except Exception as exc:
                logger.error(f"S3 download failed for {storage_path}: {exc}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Cloud storage download error: {exc}",
                )

        # 3. Supabase Storage REST API
        if self.has_supabase_creds:
            try:
                import httpx

                url = f"{self.settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/authenticated/{self.bucket}/{storage_path}"
                headers = {
                    "Authorization": f"Bearer {self.settings.SUPABASE_SERVICE_KEY}",
                    "apikey": self.settings.SUPABASE_SERVICE_KEY,
                }
                async with httpx.AsyncClient(timeout=60.0) as client:
                    resp = await client.get(url, headers=headers)
                    if resp.status_code == 200:
                        return resp.content
                    # Fallback to standard object endpoint
                    alt_url = f"{self.settings.SUPABASE_URL.rstrip('/')}/storage/v1/object/{self.bucket}/{storage_path}"
                    alt_resp = await client.get(alt_url, headers=headers)
                    if alt_resp.status_code == 200:
                        return alt_resp.content

                    logger.error(f"Supabase storage download failed ({resp.status_code}): {resp.text}")
                    raise HTTPException(
                        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        detail=f"Cloud storage download failed: HTTP {resp.status_code}",
                    )
            except HTTPException:
                raise
            except Exception as exc:
                logger.error(f"Supabase storage download exception: {exc}")
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Cloud storage download error: {exc}",
                )

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No cloud storage provider configured to download file",
        )

    def get_file_url(self, storage_path: str) -> str:
        """Generate public or accessible URL for stored file."""
        if not storage_path:
            return ""

        if self.is_test_env:
            return f"https://mock-storage.ktu.edu/{self.bucket}/{storage_path}"

        if self._s3_client and self.settings.STORAGE_ENDPOINT:
            endpoint = self.settings.STORAGE_ENDPOINT.rstrip("/")
            return f"{endpoint}/{self.bucket}/{storage_path}"

        if self.has_supabase_creds:
            base_url = self.settings.SUPABASE_URL.rstrip("/")
            # Supabase public or authenticated object URL
            return f"{base_url}/storage/v1/object/public/{self.bucket}/{storage_path}"

        return f"https://storage.placeholder/{self.bucket}/{storage_path}"


_storage_service: Optional[StorageService] = None


def get_storage_service() -> StorageService:
    """Retrieve global singleton StorageService instance."""
    global _storage_service
    if _storage_service is None:
        _storage_service = StorageService()
    return _storage_service
