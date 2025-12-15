#!/usr/bin/env python3
"""
Transformation script for WRC Landing Zone data.

This script:
1. Fetches metadata from MongoDB for documents in a given date range
2. Retrieves files from MinIO landing-zone bucket
3. For HTML files: extracts relevant legal content using BeautifulSoup
4. For PDF/DOC files: copies without transformation
5. Renames files to identifier.ext format
6. Calculates new file hash
7. Stores transformed files in transformed-zone bucket
8. Stores updated metadata in processed_documents collection

Usage:
    python scripts/transform.py --start-date 2024-01-01 --end-date 2024-03-31
    python scripts/transform.py --start-date 2024-01-01 --end-date 2024-01-31 --dry-run
"""

import argparse
import logging
import os
import re
import sys
from datetime import datetime, date
from pathlib import Path
from typing import Optional, List

from dotenv import load_dotenv

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from storage.mongo import MongoDBClient
from storage.minio_client import MinIOClient
from utils.hashing import compute_file_hash
from transform.html_parser import WRCHTMLParser
from utils.partitioning import validate_date, parse_date as parse_date_util


# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


class Transformer:
    """
    Main transformation class.
    
    Handles the complete transformation workflow:
    1. Connect to MongoDB and MinIO
    2. Iterate through month folders in date range
    3. For each file, get metadata from MongoDB
    4. Transform HTML files, copy binary files
    5. Store results in transformed-zone and processed collection
    """
    
    def __init__(
        self,
        mongo_client: MongoDBClient,
        minio_client: MinIOClient,
        landing_bucket: str = "landing-zone",
        transformed_bucket: str = "transformed-zone",
        dry_run: bool = False,
    ):
        """
        Initialize transformer.
        
        Args:
            mongo_client: Connected MongoDB client
            minio_client: Connected MinIO client
            landing_bucket: Source bucket name
            transformed_bucket: Destination bucket name
            dry_run: If True, don't actually store anything
        """
        self.mongo = mongo_client
        self.minio = minio_client
        self.landing_bucket = landing_bucket
        self.transformed_bucket = transformed_bucket
        self.dry_run = dry_run
        self.html_parser = WRCHTMLParser()
        
        # Statistics
        self.stats = {
            "total_processed": 0,
            "html_transformed": 0,
            "binary_copied": 0,
            "errors": 0,
            "skipped": 0,
        }
    
    @staticmethod
    def _clean_metadata_text(text: Optional[str]) -> str:
        """
        Clean metadata text by removing anonymization patterns and extra whitespace.
        
        Removes patterns like:
        - "/n/"
        - "/n v n/"
        - "n v n"
        - Leading/trailing "v" separators
        - Collapses repeated whitespace
        """
        if not text:
            return ""
        
        patterns: List[str] = [
            r"\s*/n\s*v\s*n/\s*",   # /n v n/
            r"\s*/n/\s*",           # /n/
            r"\s*\bn\s*v\s*n\b\s*", # n v n (standalone)
            r"^\s*v\s+",            # Leading "v "
            r"\s+v\s*$",            # Trailing " v"
            r"\s+v\s+",             # " v " in middle -> single space
        ]
        
        cleaned = text
        for pattern in patterns:
            cleaned = re.sub(pattern, " ", cleaned, flags=re.IGNORECASE)
        
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned
    
    def get_months_in_range(self, start_date: date, end_date: date) -> list[str]:
        """
        Get list of month folder names (YYYY-MM) between two dates.
        
        Args:
            start_date: Start date
            end_date: End date
            
        Returns:
            List of month strings like ["2024-01", "2024-02", "2024-03"]
        """
        months = []
        current = date(start_date.year, start_date.month, 1)
        end_month = date(end_date.year, end_date.month, 1)
        
        while current <= end_month:
            months.append(current.strftime("%Y-%m"))
            # Move to next month
            if current.month == 12:
                current = date(current.year + 1, 1, 1)
            else:
                current = date(current.year, current.month + 1, 1)
        
        return months
    
    def transform(self, start_date: date, end_date: date) -> dict:
        """
        Run transformation for documents in the given date range.
        
        Args:
            start_date: Start date (inclusive)
            end_date: End date (inclusive)
            
        Returns:
            Statistics dictionary
        """
        logger.info(f"Starting transformation: {start_date} to {end_date}")
        
        if self.dry_run:
            logger.info("DRY RUN MODE - no changes will be made")
        
        # Get months to process
        months = self.get_months_in_range(start_date, end_date)
        logger.info(f"Processing {len(months)} month(s): {months}")
        
        # Process each month folder
        for month in months:
            self._process_month_folder(month, start_date, end_date)
        
        # Log final statistics
        logger.info("=" * 50)
        logger.info("Transformation complete!")
        logger.info(f"  Total processed: {self.stats['total_processed']}")
        logger.info(f"  HTML transformed: {self.stats['html_transformed']}")
        logger.info(f"  Binary copied: {self.stats['binary_copied']}")
        logger.info(f"  Skipped: {self.stats['skipped']}")
        logger.info(f"  Errors: {self.stats['errors']}")
        logger.info("=" * 50)
        
        return self.stats
    
    def _process_month_folder(
        self,
        month: str,
        start_date: date,
        end_date: date
    ) -> None:
        """
        Process all files in a month folder.
        
        Args:
            month: Month folder name (YYYY-MM)
            start_date: Start date for filtering
            end_date: End date for filtering
        """
        logger.info(f"Processing month folder: {month}")
        
        # List all files in the month folder
        prefix = f"{month}/"
        files = self.minio.list_files(prefix=prefix, bucket=self.landing_bucket)
        
        if not files:
            logger.info(f"No files found in {month}/")
            return
        
        logger.info(f"Found {len(files)} files in {month}/")
        
        for file_key in files:
            try:
                self._process_file(file_key, start_date, end_date)
            except Exception as e:
                logger.error(f"Error processing {file_key}: {e}", exc_info=True)
                self.stats["errors"] += 1
    
    def _process_file(
        self,
        file_key: str,
        start_date: date,
        end_date: date
    ) -> None:
        """
        Process a single file.
        
        Args:
            file_key: Object key in MinIO (e.g., "2024-01/abc123.html")
            start_date: Start date for filtering
            end_date: End date for filtering
        """
        # Extract filename from key
        filename = file_key.split("/")[-1]
        file_hash = filename.rsplit(".", 1)[0] if "." in filename else filename
        
        # Look up metadata in MongoDB by file_hash or by searching for matching file_path
        doc = self._find_document_by_file(file_key, file_hash)
        
        if not doc:
            logger.debug(f"No metadata found for {file_key}, skipping")
            self.stats["skipped"] += 1
            return
        
        # Check if document date is within range
        doc_date = self._get_document_date(doc)
        if doc_date:
            if doc_date < start_date or doc_date > end_date:
                logger.debug(f"Document {doc.get('identifier')} date {doc_date} outside range, skipping")
                self.stats["skipped"] += 1
                return
        
        identifier = doc.get("identifier", "UNKNOWN")
        doc_type = doc.get("document_type", "html")
        original_hash = doc.get("file_hash", "")
        
        if not self._should_process(identifier, original_hash):
            logger.info(f"Skipping {identifier}: original hash already processed")
            self.stats["skipped"] += 1
            return
        
        logger.debug(f"Processing: {identifier} (type: {doc_type})")
        
        # Download file from landing zone
        try:
            content = self.minio.download_file(
                object_key=file_key,
                bucket=self.landing_bucket,
            )
        except Exception as e:
            logger.error(f"Failed to download {file_key}: {e}")
            self.stats["errors"] += 1
            return
        
        # Get file extension
        ext = self._get_extension(doc_type, file_key)
        
        # Transform based on document type
        if doc_type == "html" or file_key.endswith(".html"):
            transformed_content = self._transform_html(content, identifier)
            self.stats["html_transformed"] += 1
        else:
            # PDF, DOC, DOCX - no transformation, just copy
            transformed_content = content
            self.stats["binary_copied"] += 1
        
        # Calculate new hash
        new_hash = compute_file_hash(transformed_content)
        
        # Build new filename: identifier.ext
        # Sanitize identifier for use as filename
        safe_identifier = re.sub(r'[^\w\-]', '_', identifier)
        new_filename = f"{safe_identifier}.{ext}"
        
        # Get partition from original path
        partition = file_key.split("/")[0] if "/" in file_key else "unknown"
        new_object_key = f"{partition}/{new_filename}"
        
        # Store transformed file and metadata
        if not self.dry_run:
            # Upload to transformed bucket with error handling
            content_type = self.minio.get_content_type(doc_type)

            try:
                self.minio.upload_file(
                    content=transformed_content,
                    object_key=new_object_key,
                    bucket=self.transformed_bucket,
                    content_type=content_type,
                )
                logger.debug(f"Uploaded transformed file: {new_object_key}")

            except Exception as e:
                logger.error(f"Failed to upload transformed file {identifier}: {e}")
                self.stats["errors"] += 1
                return  # Skip MongoDB update if upload failed

            # Prepare new metadata for processed collection
            clean_title = self._clean_metadata_text(doc.get("title", ""))
            clean_description = self._clean_metadata_text(doc.get("description", ""))
            processed_doc = {
                "identifier": identifier,
                "title": clean_title,
                "description": clean_description,
                "body_id": doc.get("body_id"),
                "document_type": doc_type,
                "published_date": doc.get("published_date"),
                "partition_date": doc.get("partition_date"),
                "document_url": doc.get("document_url", ""),
                "file_path": f"{self.transformed_bucket}/{new_object_key}",
                "file_hash": new_hash,
                "original_file_path": f"{self.landing_bucket}/{file_key}",
                "original_file_hash": doc.get("file_hash", ""),
                "transformed_at": datetime.utcnow(),
            }

            # Store in processed collection (upsert) with error handling
            try:
                self.mongo.processed_collection.update_one(
                    {"identifier": identifier},
                    {"$set": processed_doc},
                    upsert=True,
                )
                logger.debug(f"Stored processed metadata for {identifier}")

            except Exception as e:
                logger.error(f"Failed to store processed metadata for {identifier}: {e}")
                self.stats["errors"] += 1
                # File is uploaded but metadata missing - log for manual recovery
                logger.warning(f"File {new_object_key} uploaded but metadata not saved - may need manual recovery")
                return

            logger.info(f"Processed: {identifier} -> {new_object_key}")
        else:
            logger.info(f"[DRY RUN] Would process: {identifier} -> {new_object_key}")
        
        self.stats["total_processed"] += 1
    
    def _find_document_by_file(self, file_key: str, file_hash: str) -> Optional[dict]:
        """
        Find document metadata by file path or hash.
        
        Args:
            file_key: Full file key in MinIO
            file_hash: Hash portion of filename
            
        Returns:
            Document dict or None
        """
        # Try finding by file_path first
        full_path = f"{self.landing_bucket}/{file_key}"
        doc = self.mongo.landing_collection.find_one({"file_path": full_path})
        
        if doc:
            return doc
        
        # Try finding by partial file_path match
        doc = self.mongo.landing_collection.find_one({
            "file_path": {"$regex": f".*{file_hash}.*"}
        })
        
        if doc:
            return doc
        
        # Try finding by file_hash containing the hash value
        doc = self.mongo.landing_collection.find_one({
            "file_hash": {"$regex": f".*{file_hash}.*"}
        })
        
        return doc
    
    def _get_document_date(self, doc: dict) -> Optional[date]:
        """
        Extract the document date for filtering.
        
        Args:
            doc: Document metadata
            
        Returns:
            date object or None
        """
        # Try published_date first, then partition_date
        for field in ["published_date", "partition_date"]:
            date_val = doc.get(field)
            if date_val:
                if isinstance(date_val, datetime):
                    return date_val.date()
                elif isinstance(date_val, date):
                    return date_val
                elif isinstance(date_val, str):
                    try:
                        return datetime.strptime(date_val, "%Y-%m-%d").date()
                    except ValueError:
                        try:
                            return datetime.strptime(date_val, "%d/%m/%Y").date()
                        except ValueError:
                            pass
        return None
    
    def _should_process(self, identifier: str, original_hash: str) -> bool:
        """
        Idempotency guard: skip if the same original file hash was already processed.
        """
        existing = self.mongo.processed_collection.find_one(
            {"identifier": identifier},
            {"original_file_hash": 1}
        )
        if not existing:
            return True
        if original_hash and existing.get("original_file_hash") != original_hash:
            return True
        return False
    
    def _transform_html(self, content: bytes, identifier: str) -> bytes:
        """
        Transform HTML content by extracting relevant legal text.
        
        Args:
            content: Raw HTML bytes
            identifier: Document identifier for logging
            
        Returns:
            Transformed HTML bytes
        """
        try:
            html_str = content.decode("utf-8")
        except UnicodeDecodeError:
            html_str = content.decode("latin-1")
        
        # Extract relevant content
        transformed_html = self.html_parser.extract_content(html_str)
        
        return transformed_html.encode("utf-8")
    
    def _get_extension(self, doc_type: str, file_key: str) -> str:
        """Get file extension based on document type or filename."""
        type_to_ext = {
            "html": "html",
            "pdf": "pdf",
            "doc": "doc",
            "docx": "docx",
        }
        
        if doc_type in type_to_ext:
            return type_to_ext[doc_type]
        
        # Try to extract from filename
        if "." in file_key:
            return file_key.rsplit(".", 1)[-1]
        
        return "html"  # Default


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Transform WRC Landing Zone documents",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
    python transform/transform.py --start-date 2024-01-01 --end-date 2024-03-31
    python transform/transform.py --start-date 2024-01-01 --end-date 2024-01-31 --dry-run
    python transform/transform.py --start-date 2024-01-01 --end-date 2024-01-31 --log-level DEBUG
        """,
    )
    
    parser.add_argument(
        "--start-date",
        required=True,
        help="Start date (YYYY-MM-DD format)",
    )
    parser.add_argument(
        "--end-date",
        required=True,
        help="End date (YYYY-MM-DD format)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Dry run - don't actually store anything",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: INFO)",
    )
    
    args = parser.parse_args()
    
    # Set logging level
    logging.getLogger().setLevel(getattr(logging, args.log_level))
    
    # Parse dates with validation
    is_valid, error_msg = validate_date(args.start_date)
    if not is_valid:
        logger.error(f"Invalid start date: {args.start_date}. {error_msg}")
        sys.exit(1)
    is_valid, error_msg = validate_date(args.end_date)
    if not is_valid:
        logger.error(f"Invalid end date: {args.end_date}. {error_msg}")
        sys.exit(1)
    try:
        start_date = parse_date_util(args.start_date)
        end_date = parse_date_util(args.end_date)
    except ValueError as e:
        logger.error(str(e))
        sys.exit(1)
    
    if start_date > end_date:
        logger.error("start_date must be before or equal to end_date")
        sys.exit(1)
    
    # Load environment variables
    load_dotenv()
    
    # Get configuration from environment
    mongo_uri = os.getenv("MONGO_URI")
    if not mongo_uri:
        mongo_user = os.getenv("MONGO_USER", "admin")
        mongo_pass = os.getenv("MONGO_PASSWORD", "1234")
        mongo_host = os.getenv("MONGO_HOST", "localhost")
        mongo_port = os.getenv("MONGO_PORT", "27017")
        mongo_uri = f"mongodb://{mongo_user}:{mongo_pass}@{mongo_host}:{mongo_port}"
    
    mongo_db = os.getenv("MONGO_DB", "workplace_relations")
    
    minio_endpoint = os.getenv("MINIO_ENDPOINT", "localhost:9000").strip()
    minio_access_key = os.getenv("MINIO_ROOT_USER", os.getenv("MINIO_ACCESS_KEY", "minioadmin"))
    minio_secret_key = os.getenv("MINIO_ROOT_PASSWORD", os.getenv("MINIO_SECRET_KEY", "minioadmin"))
    minio_secure = os.getenv("MINIO_SECURE", "false").lower() == "true"
    landing_bucket = os.getenv("MINIO_BUCKET_LANDING", "landing-zone")
    transformed_bucket = os.getenv("MINIO_BUCKET_TRANSFORMED", "transformed-zone")
    
    logger.info("=" * 60)
    logger.info("WRC Document Transformer")
    logger.info("=" * 60)
    logger.info(f"Date range: {start_date} to {end_date}")
    logger.info(f"Landing bucket: {landing_bucket}")
    logger.info(f"Transformed bucket: {transformed_bucket}")
    logger.info(f"Dry run: {args.dry_run}")
    
    # Create clients
    mongo_client = MongoDBClient(uri=mongo_uri, database=mongo_db)
    minio_client = MinIOClient(
        endpoint=minio_endpoint,
        access_key=minio_access_key,
        secret_key=minio_secret_key,
        secure=minio_secure,
        landing_bucket=landing_bucket,
        processed_bucket=transformed_bucket,
    )
    
    try:
        # Connect
        logger.info("Connecting to MongoDB...")
        mongo_client.connect()
        
        logger.info("Connecting to MinIO...")
        minio_client.connect()
        
        # Create transformer
        transformer = Transformer(
            mongo_client=mongo_client,
            minio_client=minio_client,
            landing_bucket=landing_bucket,
            transformed_bucket=transformed_bucket,
            dry_run=args.dry_run,
        )
        
        # Run transformation
        stats = transformer.transform(start_date, end_date)
        
        # Exit with error if there were failures
        if stats["errors"] > 0:
            logger.warning(f"Completed with {stats['errors']} error(s)")
            sys.exit(1)
        
    except KeyboardInterrupt:
        logger.info("Transformation interrupted by user")
        sys.exit(130)
    except Exception as e:
        logger.error(f"Transformation failed: {e}", exc_info=True)
        sys.exit(1)
    finally:
        mongo_client.close()
    
    logger.info("Transformation completed successfully")
    sys.exit(0)


if __name__ == "__main__":
    main()
