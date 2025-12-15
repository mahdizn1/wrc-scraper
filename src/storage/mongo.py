"""
MongoDB client wrapper for storing scraped metadata.
"""

import logging
from datetime import datetime, timezone
from typing import Any, Optional

from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError, PyMongoError, ServerSelectionTimeoutError, OperationFailure


logger = logging.getLogger(__name__)


class MongoDBClient:
    """
    MongoDB client wrapper for the workplace relations scraper.
    
    Handles connection management and provides methods for storing
    and retrieving document metadata.
    """
    
    def __init__(
        self,
        uri: str = "mongodb://localhost:27017",
        database: str = "workplace_relations"
    ):
        """
        Initialize MongoDB client.
        
        Args:
            uri: MongoDB connection URI
            database: Database name to use
        """
        self.uri = uri
        self.database_name = database
        self._client: Optional[MongoClient] = None
        self._db: Optional[Database] = None
    
    def connect(self) -> None:
        """Establish connection to MongoDB with error handling."""
        if self._client is not None:
            return

        try:
            logger.info(f"Connecting to MongoDB at {self.uri}")
            self._client = MongoClient(
                self.uri,
                serverSelectionTimeoutMS=5000,
                connectTimeoutMS=5000,
                socketTimeoutMS=30000
            )
            # Verify connection with ping
            self._client.admin.command('ping')
            self._db = self._client[self.database_name]
            self._ensure_indexes()
            logger.info(f"Connected to database: {self.database_name}")

        except ServerSelectionTimeoutError as e:
            logger.error(f"MongoDB connection timeout: {e}")
            raise ConnectionError(f"Failed to connect to MongoDB at {self.uri}: timeout")
        except OperationFailure as e:
            logger.error(f"MongoDB authentication failed: {e}")
            raise ConnectionError(f"MongoDB authentication failed: {e}")
        except PyMongoError as e:
            logger.error(f"MongoDB connection error: {e}")
            raise ConnectionError(f"Failed to connect to MongoDB: {e}")
        except Exception as e:
            logger.error(f"Unexpected MongoDB connection error: {e}")
            raise ConnectionError(f"Failed to connect to MongoDB: {e}")
    
    def close(self) -> None:
        """Close MongoDB connection."""
        if self._client is not None:
            self._client.close()
            self._client = None
            self._db = None
            logger.info("MongoDB connection closed")
    
    def _ensure_indexes(self) -> None:
        """Create necessary indexes for efficient querying with error handling."""
        try:
            # Landing zone collection indexes
            landing = self.landing_collection
            landing.create_index("identifier", unique=True)
            landing.create_index("partition_date")
            landing.create_index("body_id")
            landing.create_index([("partition_date", 1), ("body_id", 1)])
            landing.create_index("file_hash")

            # Processed collection indexes
            processed = self.processed_collection
            processed.create_index("identifier", unique=True)
            processed.create_index("original_file_hash")
            processed.create_index([("partition_date", 1), ("body_id", 1)])

            # Failed requests collection indexes
            failed = self.failed_requests_collection
            failed.create_index("url")
            failed.create_index("first_failed_at")

            logger.debug("MongoDB indexes ensured")

        except OperationFailure as e:
            logger.warning(f"Failed to create some indexes (may already exist): {e}")
            # Don't raise - indexes may exist, queries will still work
        except PyMongoError as e:
            logger.error(f"Index creation error: {e}")
            raise ConnectionError(f"Failed to create MongoDB indexes: {e}")
    
    @property
    def landing_collection(self) -> Collection:
        """Get the landing zone documents collection."""
        if self._db is None:
            raise RuntimeError("Not connected to MongoDB. Call connect() first.")
        return self._db["landing_documents"]
    
    @property
    def processed_collection(self) -> Collection:
        """Get the processed documents collection."""
        if self._db is None:
            raise RuntimeError("Not connected to MongoDB. Call connect() first.")
        return self._db["processed_documents"]
    
    @property
    def failed_requests_collection(self) -> Collection:
        """Get the failed requests collection."""
        if self._db is None:
            raise RuntimeError("Not connected to MongoDB. Call connect() first.")
        return self._db["failed_requests"]
    
    def upsert_document(self, document: dict[str, Any]) -> bool:
        """
        Insert or update a document in the landing zone collection.
        
        Uses identifier as the unique key for upsert.
        
        Args:
            document: Document metadata to store
            
        Returns:
            True if document was inserted/updated, False on error
        """
        try:
            document["updated_at"] = datetime.now(timezone.utc)
            
            result = self.landing_collection.update_one(
                {"identifier": document["identifier"]},
                {"$set": document},
                upsert=True
            )
            
            if result.upserted_id:
                logger.debug(f"Inserted new document: {document['identifier']}")
            else:
                logger.debug(f"Updated existing document: {document['identifier']}")
            
            return True
            
        except PyMongoError as e:
            logger.error(f"Error upserting document {document.get('identifier')}: {e}")
            return False
    
    def document_exists(self, identifier: str) -> bool:
        """Check if a document with the given identifier already exists with error handling."""
        try:
            return self.landing_collection.count_documents(
                {"identifier": identifier},
                limit=1
            ) > 0
        except PyMongoError as e:
            logger.error(f"Error checking document existence for {identifier}: {e}")
            return False  # Safe default - assume doesn't exist
    
    def get_documents_by_date_range(
        self,
        start_date: datetime,
        end_date: datetime,
        body_id: Optional[int] = None
    ) -> list[dict[str, Any]]:
        """
        Retrieve documents within a date range with error handling.

        Args:
            start_date: Start of date range (inclusive)
            end_date: End of date range (inclusive)
            body_id: Optional filter by body ID

        Returns:
            List of document metadata dictionaries
        """
        query = {
            "partition_date": {
                "$gte": start_date,
                "$lte": end_date
            }
        }

        if body_id is not None:
            query["body_id"] = body_id

        try:
            return list(self.landing_collection.find(query))
        except PyMongoError as e:
            logger.error(f"Error querying documents: {e}")
            return []  # Return empty list on error
    
    def log_failed_request(
        self,
        url: str,
        meta: dict[str, Any],
        error: str,
        retry_count: int
    ) -> None:
        """
        Log a failed request for later retry or analysis with error handling.

        Args:
            url: The URL that failed
            meta: Request metadata (partition info, etc.)
            error: Error message or description
            retry_count: Number of retries attempted
        """
        try:
            now = datetime.now(timezone.utc)

            self.failed_requests_collection.update_one(
                {"url": url},
                {
                    "$set": {
                        "meta": meta,
                        "last_error": error,
                        "retry_count": retry_count,
                        "last_failed_at": now
                    },
                    "$setOnInsert": {
                        "first_failed_at": now
                    }
                },
                upsert=True
            )

            logger.warning(f"Logged failed request: {url} - {error}")
        except PyMongoError as e:
            logger.error(f"Failed to log failed request for {url}: {e}")
            # Don't raise - this is a logging operation, shouldn't break the flow
