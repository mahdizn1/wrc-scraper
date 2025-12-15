# Workplace Relations Scraper

A Scrapy-based pipeline for scraping legal documents from the Irish Workplace Relations Commission (WRC) website.

## Features

- **Date-partitioned scraping**: Divides work into monthly partitions for manageability and resumability
- **Multi-body support**: Scrapes from all WRC bodies (Employment Appeals Tribunal, Equality Tribunal, Labour Court)
- **Document download**: Handles both HTML pages and PDF/DOC files
- **Deduplication**: Uses file hashing to avoid storing duplicate content
- **Blocking mitigation**: Implements rate limiting, User-Agent rotation, and request delays
- **Robust error handling**: Classifies responses and implements retry strategies

## Tech Stack

- **Python**: 3.12
- **Package Manager**: uv
- **Scraping**: Scrapy
- **Database**: MongoDB 7 (metadata storage)
- **Object Storage**: MinIO (document storage)
- **Containerization**: Docker Compose

## Prerequisites

- Python 3.12+
- Docker and Docker Compose
- uv package manager

## Quick Start

### 1. Clone and Setup

```bash
# Clone the repository
git clone https://github.com/mahdizn1/wrc-scraper.git
cd workplace-relations-scraper

# Install uv if not already installed
curl -LsSf https://astral.sh/uv/install.sh | sh

# Create virtual environment and install dependencies
uv venv
source .venv/bin/activate  # Linux/Mac
# or: .venv\Scripts\activate  # Windows

uv sync
```

### 2. Start Infrastructure

```bash
# Start MongoDB and MinIO
docker-compose up -d

# Verify services are running
docker-compose ps

# Access MinIO console at http://localhost:9001

```

### 3. Configure Environment

```bash
# Copy example environment file
cp .env.example .env

# Edit .env if needed (defaults work for local development)
```

### 4. Run the Scraper

```bash
# Scrape a specific date range
uv run python scripts/run_scraper.py \
    --start-date 2024-01-01 \
    --end-date 2024-03-31

# Scrape specific bodies only
uv run python scripts/run_scraper.py \
    --start-date 2024-01-01 \
    --end-date 2024-03-31 \
    --bodies 1,2

# Test with limited pages
uv run python scripts/run_scraper.py \
    --start-date 2024-01-01 \
    --end-date 2024-01-31 \
    --max-pages 2

```

## Project Structure

```
workplace-relations-scraper/
├── docker-compose.yml          # MongoDB + MinIO setup
├── pyproject.toml              # Python dependencies
├── scrapy.cfg                  # Scrapy configuration
├── README.md
│
├── src/
│   ├── scraper/workplace/      # Scrapy project
│   │   ├── settings.py         # Scrapy settings
│   │   ├── items.py            # Data structures
│   │   ├── middlewares.py      # Request/response processing
│   │   ├── pipelines.py        # Data storage pipelines
│   │   └── spiders/
│   │       └── docs_crawler.py    # Main spider
│   │
│   ├── transform/              # Transformation scripts
│   │   ├──transform.py         # Main script   
|       ├──html_parser.py
│   ├── storage/                # Storage clients
│   │   ├── mongo.py            # MongoDB wrapper
│   │   └── minio_client.py     # MinIO/S3 wrapper
│   │
│   └── utils/                  # Utilities
│       ├── enums.py            # Constants and enums
│       ├── hashing.py          # File hashing
│       ├── partitioning.py     # Date partitioning
│       └── retry.py            # Retry strategies
│       └── shutdown.py         # Graceful shutdown
│
├── scripts/
│   └── run_scraper.py          # CLI entry point
│
└── tests/                      # Test files
```

## Body ID Mapping

| ID | Body Name |
|----|-----------|
| 1  | Employment Appeals Tribunal |
| 2  | Equality Tribunal |
| 3  | Labour Court |
| 15376  | Workplace Relations Commission |

## Configuration

### Environment Variables

refer to .env.example

### Scrapy Settings

Key settings in `src/scraper/workplace/settings.py`:

- `DOWNLOAD_DELAY`: Base delay between requests
- `RANDOMIZE_DOWNLOAD_DELAY`: Adds variance to avoid pattern detection
- `AUTOTHROTTLE_ENABLED`: Adaptive rate limiting
- `RETRY_TIMES`: Number of retry attempts for failed requests

## Data Storage

### MongoDB Collections

- `landing_documents`: Raw scraped metadata
- `processed_documents`: Transformed metadata
- `failed_requests`: Failed requests for retry/analysis

### MinIO Buckets

- `landing-zone`: Raw downloaded files
- `transformed-zone`: Transformed files


uv venv
source .venv/bin/activate  # or equivalent on Windows
uv run pytest -q
```

## Bucket naming compatibility

- Default landing bucket: `landing-zone`
- Default transformed bucket: `transformed-zone`
- Env var: `MINIO_BUCKET_TRANSFORMED` (canonical)
- Compatibility: if `MINIO_BUCKET_TRANSFORMED` is unset and `MINIO_BUCKET_PROCESSED` is set, the legacy value is used with a warning.
