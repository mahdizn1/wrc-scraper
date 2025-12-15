"""
MinIO/S3 client wrapper for storing scraped documents.
"""

import logging
from io import BytesIO
from typing import Optional, Union
from urllib.parse import urlparse

import boto3
from botocore.exceptions import ClientError, EndpointConnectionError


logger = logging.getLogger(__name__)


class MinIOClient:
    """
    MinIO client wrapper using boto3 S3-compatible API.
    
    This allows the same code to work with MinIO locally
    and AWS S3 in production by changing the endpoint URL.
    """
    
    def __init__(
        self,
        endpoint: str = "localhost:9000",
        access_key: str = "minioadmin",
        secret_key: str = "minioadmin",
        secure: bool = False,
        landing_bucket: str = "landing-zone",
        processed_bucket: str = "transformed-zone"
    ):
        """
        Initialize MinIO client.
        
        Args:
            endpoint: MinIO server endpoint (host:port or URL)
            access_key: Access key / username
            secret_key: Secret key / password
            secure: Whether to use HTTPS
            landing_bucket: Bucket name for raw scraped data
            processed_bucket: Bucket name for transformed data
        """
        self.endpoint = endpoint
        self.access_key = access_key
        self.secret_key = secret_key
        self.secure = secure
        self.landing_bucket = landing_bucket
        self.processed_bucket = processed_bucket
        
        self._client = None
    
    def _build_endpoint_url(self) -> str:
        """
        Normalise endpoint input to a full URL understood by boto3.
        
        Accepts values such as:
            - localhost:9000
            - http://localhost:9000
            - https://play.min.io
        """
        endpoint = (self.endpoint or "").strip()
        if not endpoint:
            endpoint = "localhost:9000"
        
        if "://" in endpoint:
            parsed = urlparse(endpoint)
            scheme = parsed.scheme or ("https" if self.secure else "http")
            host = parsed.netloc or parsed.path
        else:
            scheme = "https" if self.secure else "http"
            host = endpoint
        
        self.secure = scheme == "https"
        return f"{scheme}://{host}"
    
    def connect(self) -> None:
        """Establish connection to MinIO with error handling."""
        try:
            endpoint_url = self._build_endpoint_url()

            logger.info(f"Connecting to MinIO at {endpoint_url}")

            self._client = boto3.client(
                "s3",
                endpoint_url=endpoint_url,
                aws_access_key_id=self.access_key,
                aws_secret_access_key=self.secret_key,
                use_ssl=self.secure,
                config=boto3.session.Config(
                    connect_timeout=5,
                    read_timeout=30,
                    retries={'max_attempts': 3}
                )
            )

            # Verify connection by listing buckets
            self._ensure_buckets()
            logger.info("Connected to MinIO successfully")

        except EndpointConnectionError as e:
            logger.error(f"MinIO connection failed - cannot reach endpoint: {e}")
            raise ConnectionError(f"Cannot connect to MinIO at {endpoint_url}: {e}")
        except ClientError as e:
            error_code = e.response.get('Error', {}).get('Code', 'Unknown')
            if error_code in ['InvalidAccessKeyId', 'SignatureDoesNotMatch']:
                logger.error(f"MinIO authentication failed: {error_code}")
                raise ConnectionError(f"MinIO authentication failed: invalid credentials")
            else:
                logger.error(f"MinIO client error: {e}")
                raise ConnectionError(f"MinIO connection failed: {e}")
        except Exception as e:
            logger.error(f"Unexpected MinIO connection error: {e}")
            raise ConnectionError(f"Failed to connect to MinIO: {e}")
    
    def _ensure_buckets(self) -> None:
        """Ensure required buckets exist with error handling."""
        try:
            response = self._client.list_buckets()
            existing_buckets = {b["Name"] for b in response.get("Buckets", [])}

            for bucket in [self.landing_bucket, self.processed_bucket]:
                if bucket not in existing_buckets:
                    logger.info(f"Creating bucket: {bucket}")
                    try:
                        self._client.create_bucket(Bucket=bucket)
                    except ClientError as e:
                        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
                        if error_code == 'BucketAlreadyOwnedByYou':
                            logger.debug(f"Bucket {bucket} already exists")
                        else:
                            raise
                else:
                    logger.debug(f"Bucket exists: {bucket}")

        except ClientError as e:
            error_code = e.response.get('Error', {}).get('Code', 'Unknown')
            if error_code == 'AccessDenied':
                logger.error(f"Permission denied - cannot list/create buckets")
                raise ConnectionError("Insufficient MinIO permissions to manage buckets")
            else:
                logger.error(f"Failed to ensure buckets: {e}")
                raise ConnectionError(f"Bucket management failed: {e}")
    
    def upload_file(
        self,
        content: Union[bytes, str],
        object_key: str,
        bucket: Optional[str] = None,
        content_type: Optional[str] = None
    ) -> str:
        """
        Upload file content to MinIO.
        
        Args:
            content: File content as bytes or string
            object_key: Object key (path) in the bucket
            bucket: Bucket name (defaults to landing bucket)
            content_type: MIME type of the content
            
        Returns:
            Full path to the stored object (bucket/key)
            
        Raises:
            RuntimeError: If not connected or upload fails
        """
        if self._client is None:
            raise RuntimeError("Not connected to MinIO. Call connect() first.")
        
        bucket = bucket or self.landing_bucket
        
        # Convert string to bytes if necessary
        if isinstance(content, str):
            content = content.encode("utf-8")
        
        # Prepare upload
        file_obj = BytesIO(content)
        extra_args = {}
        
        if content_type:
            extra_args["ContentType"] = content_type
        
        try:
            self._client.upload_fileobj(
                file_obj,
                bucket,
                object_key,
                ExtraArgs=extra_args if extra_args else None
            )
            
            full_path = f"{bucket}/{object_key}"
            logger.debug(f"Uploaded file to {full_path}")
            return full_path
            
        except ClientError as e:
            logger.error(f"Failed to upload {object_key}: {e}")
            raise
    
    def download_file(
        self,
        object_key: str,
        bucket: Optional[str] = None
    ) -> bytes:
        """
        Download file content from MinIO.
        
        Args:
            object_key: Object key (path) in the bucket
            bucket: Bucket name (defaults to landing bucket)
            
        Returns:
            File content as bytes
            
        Raises:
            RuntimeError: If not connected
            ClientError: If download fails
        """
        if self._client is None:
            raise RuntimeError("Not connected to MinIO. Call connect() first.")
        
        bucket = bucket or self.landing_bucket
        
        try:
            response = self._client.get_object(Bucket=bucket, Key=object_key)
            content = response["Body"].read()
            logger.debug(f"Downloaded {bucket}/{object_key} ({len(content)} bytes)")
            return content
            
        except ClientError as e:
            logger.error(f"Failed to download {bucket}/{object_key}: {e}")
            raise
    
    def file_exists(
        self,
        object_key: str,
        bucket: Optional[str] = None
    ) -> bool:
        """
        Check if a file exists in MinIO.
        
        Args:
            object_key: Object key (path) in the bucket
            bucket: Bucket name (defaults to landing bucket)
            
        Returns:
            True if file exists, False otherwise
        """
        if self._client is None:
            raise RuntimeError("Not connected to MinIO. Call connect() first.")
        
        bucket = bucket or self.landing_bucket
        
        try:
            self._client.head_object(Bucket=bucket, Key=object_key)
            return True
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code") if hasattr(e, "response") else None
            if code in ("404", "NoSuchKey", "NotFound"):
                return False
            logger.error(f"Error checking existence of {bucket}/{object_key}: {e}")
            raise
    
    def list_files(
        self,
        prefix: str = "",
        bucket: Optional[str] = None
    ) -> list[str]:
        """
        List files in a bucket with optional prefix filter.
        
        Args:
            prefix: Key prefix to filter by
            bucket: Bucket name (defaults to landing bucket)
            
        Returns:
            List of object keys
        """
        if self._client is None:
            raise RuntimeError("Not connected to MinIO. Call connect() first.")
        
        bucket = bucket or self.landing_bucket
        
        try:
            response = self._client.list_objects_v2(
                Bucket=bucket,
                Prefix=prefix
            )
            
            return [obj["Key"] for obj in response.get("Contents", [])]
            
        except ClientError as e:
            logger.error(f"Failed to list files in {bucket}/{prefix}: {e}")
            return []
    
    def get_content_type(self, document_type: str) -> str:
        """
        Get MIME type for a document type.
        
        Args:
            document_type: Document type (html, pdf, doc, docx)
            
        Returns:
            MIME type string
        """
        content_types = {
            "html": "text/html",
            "pdf": "application/pdf",
            "doc": "application/msword",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }
        return content_types.get(document_type, "application/octet-stream")
