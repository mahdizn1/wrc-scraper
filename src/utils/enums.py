"""
Enums and constants used throughout the scraper.
"""

from enum import Enum, auto


class ResponseClassification(Enum):
    """Classification of HTTP responses for retry logic."""
    
    SUCCESS = auto()
    RATE_LIMITED = auto()
    IP_BLOCKED = auto()
    SERVER_ERROR = auto()
    NETWORK_ERROR = auto()
    SOFT_BLOCK = auto()
    REDIRECT_LOOP = auto()
    INVALID_CONTENT = auto()
    UNKNOWN_ERROR = auto()


class DocumentType(Enum):
    """Types of documents that can be downloaded."""
    
    HTML = "html"
    PDF = "pdf"
    DOC = "doc"
    DOCX = "docx"
    UNKNOWN = "unknown"


# Body ID mapping based on WRC website URL parameters
# Verified from URL: ?decisions=1&from=...&body=2,1,3,15376
BODY_MAPPING = {
    1: "Employment Appeals Tribunal",
    2: "Equality Tribunal",
    3: "Labour Court",
    15376: "Workplace Relations Commission",
}
    
# Reverse mapping for lookups
BODY_NAME_TO_ID = {v: k for k, v in BODY_MAPPING.items()}

# All body IDs for scraping all bodies
ALL_BODY_IDS = list(BODY_MAPPING.keys())