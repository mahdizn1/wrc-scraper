#!/usr/bin/env python3
"""
CLI script to run the WRC decisions scraper.

Usage:
    python scripts/run_scraper.py --start-date 2024-01-01 --end-date 2024-03-31
    python scripts/run_scraper.py --start-date 2024-01-01 --end-date 2024-03-31 --bodies 1,2
    python scripts/run_scraper.py --start-date 2024-01-01 --end-date 2024-03-31 --max-pages 5
"""

import argparse
import logging
import os
import sys
from datetime import date

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
from src.utils.partitioning import validate_date
from scrapy.crawler import CrawlerProcess
from scrapy.utils.project import get_project_settings


def setup_logging(log_level: str = "INFO") -> None:
    """Configure logging for the script."""
    logging.basicConfig(
        level=getattr(logging, log_level.upper()),
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler("logs/scraper.log", mode="a"),
        ]
    )


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Scrape decisions from the Workplace Relations Commission website",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    
    parser.add_argument(
        "--start-date",
        type=str,
        required=True,
        help="Start date for scraping (YYYY-MM-DD format)"
    )
    
    parser.add_argument(
        "--end-date",
        type=str,
        required=True,
        help="End date for scraping (YYYY-MM-DD format)"
    )
    
    parser.add_argument(
        "--bodies",
        type=str,
        default=None,
        help="Comma-separated body IDs to scrape (default: all bodies 1,2,3,15376)"
    )
    
    parser.add_argument(
        "--max-pages",
        type=int,
        default=None,
        help="Maximum pages per partition (for testing)"
    )
    
    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level"
    )
    
    return parser.parse_args()


def main() -> int:
    """Main entry point."""
    # Load environment variables
    load_dotenv()
    
    # Parse arguments
    args = parse_args()
    
    # Setup logging
    setup_logging(args.log_level)
    logger = logging.getLogger(__name__)
    
    # Validate dates
    is_valid, error_msg = validate_date(args.start_date)
    if not is_valid:
        logger.error(f"Invalid start date: {args.start_date}. {error_msg}")
        return 1
    
    is_valid, error_msg = validate_date(args.end_date)
    if not is_valid:
        logger.error(f"Invalid end date: {args.end_date}. {error_msg}")
        return 1
    
    # Ensure logs directory exists
    os.makedirs("logs", exist_ok=True)
    
    logger.info("=" * 60)
    logger.info("WRC Decisions Scraper Starting")
    logger.info("=" * 60)
    logger.info(f"Date range: {args.start_date} to {args.end_date}")
    logger.info(f"Bodies: {args.bodies or 'all'}")
    logger.info(f"Max pages per partition: {args.max_pages or 'unlimited'}")
    
    # Get Scrapy settings
    settings = get_project_settings()
    
    # Override log level if specified
    settings.set("LOG_LEVEL", args.log_level)
    
    # Create crawler process
    process = CrawlerProcess(settings)
    
    # Add spider with arguments
    spider_kwargs = {
        "start_date": args.start_date,
        "end_date": args.end_date,
    }
    
    if args.bodies:
        spider_kwargs["body_ids"] = args.bodies
    
    if args.max_pages:
        spider_kwargs["max_pages"] = args.max_pages
    
    process.crawl("decisions", **spider_kwargs)
    
    # Start the crawler
    logger.info("Starting crawler...")
    process.start()
    
    logger.info("=" * 60)
    logger.info("Scraping completed")
    logger.info("=" * 60)
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
