"""
Scrapy pipelines for processing scraped items.

Pipeline order (configured in settings.py):
1. ValidationPipeline (100) - Validate required fields
2. FileDownloadPipeline (200) - Download and store document files
3. MongoDBPipeline (300) - Store metadata in MongoDB
"""

import logging
from datetime import datetime, timezone
from typing import Any

from scrapy import Spider
from scrapy.exceptions import DropItem

from src.storage.mongo import MongoDBClient
from src.storage.minio_client import MinIOClient
from src.utils.hashing import compute_file_hash


logger = logging.getLogger(__name__)


class ValidationPipeline:
    """
    Validate items have all required fields before processing.
    
    Drops items that are missing critical fields.
    """
    
    REQUIRED_FIELDS = [
        "identifier",
        "document_url",
        "body_id",
        "partition_date",
    ]
    
    def process_item(self, item: dict[str, Any], spider: Spider) -> dict[str, Any]:
        """
        Validate item has required fields.
        
        Args:
            item: Scraped item dictionary
            spider: Spider that scraped the item
            
        Returns:
            The item if valid
            
        Raises:
            DropItem: If required fields are missing
        """
        missing_fields = [
            field for field in self.REQUIRED_FIELDS
            if not item.get(field)
        ]
        
        if missing_fields:
            raise DropItem(
                f"Missing required fields {missing_fields} in item: {item.get('identifier', 'UNKNOWN')}"
            )
        
        # Add timestamp if not present
        if "scraped_at" not in item:
            item["scraped_at"] = datetime.now(timezone.utc)
        
        return item


class FileDownloadPipeline:
    """
    Download document files and store them in MinIO.
    
    Handles both HTML pages and binary files (PDF, DOC).
    Computes file hash for integrity verification.
    """
    
    def __init__(
        self,
        minio_endpoint: str,
        minio_access_key: str,
        minio_secret_key: str,
        minio_secure: bool,
        minio_bucket: str
    ):
        self.minio_client = MinIOClient(
            endpoint=minio_endpoint,
            access_key=minio_access_key,
            secret_key=minio_secret_key,
            secure=minio_secure,
            landing_bucket=minio_bucket
        )
        # Error metrics
        self.upload_success = 0
        self.upload_failed = 0
        self.duplicate_files = 0
    
    @classmethod
    def from_crawler(cls, crawler):
        """Create pipeline instance from crawler settings."""
        return cls(
            minio_endpoint=crawler.settings.get("MINIO_ENDPOINT"),
            minio_access_key=crawler.settings.get("MINIO_ACCESS_KEY"),
            minio_secret_key=crawler.settings.get("MINIO_SECRET_KEY"),
            minio_secure=crawler.settings.get("MINIO_SECURE"),
            minio_bucket=crawler.settings.get("MINIO_BUCKET_LANDING")
        )
    
    def open_spider(self, spider: Spider) -> None:
        """Connect to MinIO when spider opens with error handling."""
        logger.info("FileDownloadPipeline: Connecting to MinIO")
        try:
            self.minio_client.connect()
        except ConnectionError as e:
            logger.critical(f"Failed to connect to MinIO: {e}")
            logger.critical("Spider cannot continue without MinIO - shutting down")
            raise
        except Exception as e:
            logger.critical(f"Unexpected error connecting to MinIO: {e}", exc_info=True)
            raise
    
    def close_spider(self, spider: Spider) -> None:
        """Cleanup when spider closes and log metrics."""
        logger.info("FileDownloadPipeline: Spider closed")
        logger.info(f"FileDownloadPipeline stats - Success: {self.upload_success}, Failed: {self.upload_failed}, Duplicates: {self.duplicate_files}")
    
    def process_item(self, item: dict[str, Any], spider: Spider) -> dict[str, Any]:
        """
        Store document file in MinIO.
        
        Args:
            item: Scraped item with raw_content field
            spider: Spider that scraped the item
            
        Returns:
            Item with file_path and file_hash populated
        """
        # Skip if no content to store
        raw_content = item.get("raw_content")
        if raw_content is None:
            logger.debug(f"No content to store for {item['identifier']}")
            return item
        
        # Determine content type and file extension
        doc_type = item.get("document_type", "html")
        content_type = self.minio_client.get_content_type(doc_type)
        
        # Compute file hash
        file_hash = compute_file_hash(raw_content)
        
        # Generate object key: partition_date/hash.ext
        # Using full hash as filename for deduplication
        partition_str = item["partition_date"].strftime("%Y-%m")
        hash_value = file_hash.split(":")[1]
        object_key = f"{partition_str}/{hash_value}.{doc_type}"
        
        # Check if file already exists (deduplication)
        if self.minio_client.file_exists(object_key):
            logger.debug(f"File already exists: {object_key}")
            item["file_path"] = f"{self.minio_client.landing_bucket}/{object_key}"
            item["file_hash"] = file_hash
            item["file_size"] = len(raw_content) if isinstance(raw_content, bytes) else len(raw_content.encode())
            # Remove raw content to save memory
            del item["raw_content"]
            self.duplicate_files += 1
            return item

        # Upload to MinIO
        try:
            file_path = self.minio_client.upload_file(
                content=raw_content,
                object_key=object_key,
                content_type=content_type
            )

            item["file_path"] = file_path
            item["file_hash"] = file_hash
            item["file_size"] = len(raw_content) if isinstance(raw_content, bytes) else len(raw_content.encode())

            logger.info(f"Stored file: {file_path} ({item['file_size']} bytes)")
            self.upload_success += 1

        except Exception as e:
            logger.error(f"Failed to store file for {item['identifier']}: {e}")
            # Don't drop item - metadata is still valuable
            item["file_path"] = None
            item["file_hash"] = None
            self.upload_failed += 1
        
        # Remove raw content to save memory
        if "raw_content" in item:
            del item["raw_content"]
        
        return item


class MongoDBPipeline:
    """
    Store item metadata in MongoDB.
    
    Uses upsert to handle duplicates gracefully.
    """
    
    def __init__(self, mongo_uri: str, mongo_db: str):
        self.mongo_client = MongoDBClient(uri=mongo_uri, database=mongo_db)
        # Error metrics
        self.upsert_success = 0
        self.upsert_failed = 0
    
    @classmethod
    def from_crawler(cls, crawler):
        """Create pipeline instance from crawler settings."""
        return cls(
            mongo_uri=crawler.settings.get("MONGO_URI"),
            mongo_db=crawler.settings.get("MONGO_DB")
        )
    
    def open_spider(self, spider: Spider) -> None:
        """Connect to MongoDB when spider opens with error handling."""
        logger.info("MongoDBPipeline: Connecting to MongoDB")
        try:
            self.mongo_client.connect()
        except ConnectionError as e:
            logger.critical(f"Failed to connect to MongoDB: {e}")
            logger.critical("Spider cannot continue without MongoDB - shutting down")
            raise
        except Exception as e:
            logger.critical(f"Unexpected error connecting to MongoDB: {e}", exc_info=True)
            raise
    
    def close_spider(self, spider: Spider) -> None:
        """Close MongoDB connection when spider closes and log metrics."""
        logger.info("MongoDBPipeline: Closing MongoDB connection")
        logger.info(f"MongoDBPipeline stats - Success: {self.upsert_success}, Failed: {self.upsert_failed}")
        self.mongo_client.close()
    
    def process_item(self, item: dict[str, Any], spider: Spider) -> dict[str, Any]:
        """
        Store item metadata in MongoDB.
        
        Args:
            item: Scraped item (file already stored)
            spider: Spider that scraped the item
            
        Returns:
            The item unchanged
        """
        # Convert Item to dict if necessary
        item_dict = dict(item)
        
        # Ensure dates are datetime objects for MongoDB
        if isinstance(item_dict.get("partition_date"), str):
            from src.utils.partitioning import parse_date
            item_dict["partition_date"] = datetime.combine(
                parse_date(item_dict["partition_date"]),
                datetime.min.time()
            )
        
        if isinstance(item_dict.get("published_date"), str):
            from src.utils.partitioning import parse_date
            try:
                item_dict["published_date"] = datetime.combine(
                    parse_date(item_dict["published_date"]),
                    datetime.min.time()
                )
            except ValueError:
                # Keep as string if parsing fails
                pass
        
        # Store in MongoDB
        success = self.mongo_client.upsert_document(item_dict)

        if success:
            logger.debug(f"Stored metadata for {item_dict['identifier']}")
            self.upsert_success += 1
        else:
            logger.error(f"Failed to store metadata for {item_dict['identifier']}")
            self.upsert_failed += 1

        return item
