"""
Scrapy settings for workplace scraper project.

For simplicity, this file contains only settings considered important or
having non-default values. See documentation for all available settings:
https://docs.scrapy.org/en/latest/topics/settings.html
"""

import os
from typing import Optional
import logging

from dotenv import load_dotenv

load_dotenv()


def _get_env(key: str, default: Optional[str] = None) -> Optional[str]:
    """Return the environment variable stripped of whitespace."""
    value = os.getenv(key)
    if value is None:
        return default
    value = value.strip()
    return value or default


def _build_mongo_uri() -> str:
    """Construct a MongoDB URI from individual parts if not provided."""
    existing = _get_env("MONGO_URI")
    if existing:
        return existing
    
    user = _get_env("MONGO_USER")
    password = _get_env("MONGO_PASSWORD")
    host = _get_env("MONGO_HOST", "localhost")
    port = _get_env("MONGO_PORT", "27017")
    auth_source = _get_env("MONGO_AUTH_SOURCE", "admin")
    
    credentials = f"{user}:{password}@" if user and password else ""
    auth_query = f"/?authSource={auth_source}" if auth_source else ""
    
    return f"mongodb://{credentials}{host}:{port}{auth_query}"


def _resolve_minio_endpoint() -> str:
    """Normalise the MinIO endpoint, falling back to defaults."""
    endpoint = _get_env("MINIO_ENDPOINT")
    if endpoint:
        return endpoint
    
    # Support alternative variable names (e.g., MINIO_URL)
    return _get_env("MINIO_URL", "localhost:9000")

# Project identification
BOT_NAME = "workplace"
SPIDER_MODULES = ["src.scraper.workplace.spiders"]
NEWSPIDER_MODULE = "src.scraper.workplace.spiders"

# Crawl responsibly by identifying yourself
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

# Obey robots.txt rules
ROBOTSTXT_OBEY = True  

# Configure maximum concurrent requests
CONCURRENT_REQUESTS = int(os.getenv("CONCURRENT_REQUESTS", 8))
CONCURRENT_REQUESTS_PER_DOMAIN = 4

# Configure a delay for requests to same website
DOWNLOAD_DELAY = float(os.getenv("DOWNLOAD_DELAY", 1.5))
RANDOMIZE_DOWNLOAD_DELAY = True  # 0.5x to 1.5x of DOWNLOAD_DELAY

# enable cookies 
COOKIES_ENABLED = True

# Disable Telnet Console (not needed)
TELNETCONSOLE_ENABLED = False

# Override default request headers
DEFAULT_REQUEST_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-IE,en;q=0.9,ga;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}

# Enable or disable spider middlewares
SPIDER_MIDDLEWARES = {
    "src.scraper.workplace.middlewares.WorkplaceSpiderMiddleware": 543,
}

# Enable or disable downloader middlewares
DOWNLOADER_MIDDLEWARES = {
    "src.scraper.workplace.middlewares.RotateUserAgentMiddleware": 400,
    "src.scraper.workplace.middlewares.ResponseClassifierMiddleware": 500,
    "src.scraper.workplace.middlewares.WorkplaceDownloaderMiddleware": 543,
}

# Enable or disable extensions
EXTENSIONS = {
    "scrapy.extensions.throttle.AutoThrottle": 0,
}

# Configure item pipelines
ITEM_PIPELINES = {
    "src.scraper.workplace.pipelines.ValidationPipeline": 100,
    "src.scraper.workplace.pipelines.FileDownloadPipeline": 200,
    "src.scraper.workplace.pipelines.MongoDBPipeline": 300,
}

# Enable and configure the AutoThrottle extension
AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 2.0
AUTOTHROTTLE_MAX_DELAY = 30.0
AUTOTHROTTLE_TARGET_CONCURRENCY = 1.0  #reduced from 2.0 to 1.0
AUTOTHROTTLE_DEBUG = True

# Enable and configure HTTP caching (disabled during development)
HTTPCACHE_ENABLED = False

# Retry configuration
RETRY_ENABLED = True
RETRY_TIMES = 3
RETRY_HTTP_CODES = [500, 502, 503, 504, 408, 429]

# Timeout settings
DOWNLOAD_TIMEOUT = 30

# Logging
LOG_LEVEL = _get_env("LOG_LEVEL", "INFO")
LOG_FORMAT = "%(asctime)s [%(name)s] %(levelname)s: %(message)s"
LOG_FILE = "logs/scraper.log"

# MongoDB settings
MONGO_URI = _build_mongo_uri()
MONGO_DB = _get_env("MONGO_DB", "workplace_relations")

# MinIO settings
MINIO_ENDPOINT = _resolve_minio_endpoint()
MINIO_ACCESS_KEY = _get_env("MINIO_ACCESS_KEY") or _get_env("MINIO_ROOT_USER", "minioadmin")
MINIO_SECRET_KEY = _get_env("MINIO_SECRET_KEY") or _get_env("MINIO_ROOT_PASSWORD", "minioadmin")
MINIO_SECURE = (_get_env("MINIO_SECURE", "false") or "false").lower() == "true"

# Bucket naming with backward-compatible fallback
MINIO_BUCKET_LANDING = _get_env("MINIO_BUCKET_LANDING", "landing-zone")
_deprecated_processed = _get_env("MINIO_BUCKET_PROCESSED")
_transformed = _get_env("MINIO_BUCKET_TRANSFORMED")
if not _transformed and _deprecated_processed:
    logging.warning(
        "MINIO_BUCKET_PROCESSED is deprecated; please use MINIO_BUCKET_TRANSFORMED. "
        "Using the legacy value for compatibility."
    )
    MINIO_BUCKET_TRANSFORMED = _deprecated_processed
else:
    MINIO_BUCKET_TRANSFORMED = _transformed or "transformed"

# Set settings whose default value is deprecated to a future-proof value
REQUEST_FINGERPRINTER_IMPLEMENTATION = "2.7"
TWISTED_REACTOR = "twisted.internet.asyncioreactor.AsyncioSelectorReactor"
FEED_EXPORT_ENCODING = "utf-8"

# Session/warmup configuration
SESSION_SCOPE = _get_env("SESSION_SCOPE", "body")  # partition|body|global
WARMUP_ENABLED = (_get_env("WARMUP_ENABLED", "true") or "true").lower() == "true"
WARMUP_MODE = _get_env("WARMUP_MODE", "homepage_then_search")  # homepage_then_search|search_advance
STICKY_HEADERS = (_get_env("STICKY_HEADERS", "true") or "true").lower() == "true"

# Retry/backoff configuration
RETRY_BACKOFF_BASE = float(_get_env("RETRY_BACKOFF_BASE", "2.0"))
RETRY_BACKOFF_MAX = float(_get_env("RETRY_BACKOFF_MAX", "300.0"))

# Enable custom retry and sticky header middlewares
DOWNLOADER_MIDDLEWARES.update({
    "scrapy.downloadermiddlewares.retry.RetryMiddleware": None,
    "src.scraper.workplace.middlewares.ExponentialBackoffRetryMiddleware": 550,
    "src.scraper.workplace.middlewares.RotateUserAgentMiddleware": 400,  # sticky UA per session
})
