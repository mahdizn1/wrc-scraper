"""
Date partitioning utilities for chunking scrape jobs.
"""

from datetime import date, timedelta
import re
from typing import Generator
from dataclasses import dataclass
from calendar import monthrange


@dataclass
class DatePartition:
    """Represents a single date partition for scraping."""
    
    start_date: date
    end_date: date
    body_id: int
    body_name: str
    
    @property
    def partition_key(self) -> str:
        """Unique key for this partition."""
        return f"{self.body_id}_{self.start_date.strftime('%Y-%m')}"
    
    def format_start_date(self) -> str:
        """Format start date for URL parameter (D/M/YYYY)."""
        return f"{self.start_date.day}/{self.start_date.month}/{self.start_date.year}"
    
    def format_end_date(self) -> str:
        """Format end date for URL parameter (D/M/YYYY)."""
        return f"{self.end_date.day}/{self.end_date.month}/{self.end_date.year}"


def generate_monthly_partitions(
    start_date: date,
    end_date: date,
    body_ids: list[int],
    body_mapping: dict[int, str]
) -> Generator[DatePartition, None, None]:
    """
    Generate monthly partitions for each body within a date range.
    
    Args:
        start_date: Start of the date range (inclusive)
        end_date: End of the date range (inclusive)
        body_ids: List of body IDs to scrape
        body_mapping: Mapping of body ID to body name
        
    Yields:
        DatePartition objects for each month/body combination
        
    Example:
        For start=2024-01-01, end=2024-03-31, bodies=[1,2]:
        Yields 6 partitions (3 months × 2 bodies)
    """
    current = date(start_date.year, start_date.month, 1)
    
    while current <= end_date:
        # Calculate last day of current month
        _, last_day = monthrange(current.year, current.month)
        month_end = date(current.year, current.month, last_day)
        
        # Adjust partition boundaries to not exceed requested range
        partition_start = max(current, start_date)
        partition_end = min(month_end, end_date)
        
        # Generate partition for each body
        for body_id in body_ids:
            yield DatePartition(
                start_date=partition_start,
                end_date=partition_end,
                body_id=body_id,
                body_name=body_mapping.get(body_id, f"Unknown Body {body_id}")
            )
        
        # Move to next month
        if current.month == 12:
            current = date(current.year + 1, 1, 1)
        else:
            current = date(current.year, current.month + 1, 1)


def parse_date(date_str: str) -> date:
    """
    Parse date string in various formats.
    
    Supports:
        - YYYY-MM-DD (ISO format)
        - DD/MM/YYYY (European format)
        - D/M/YYYY (European without leading zeros)
        
    Args:
        date_str: Date string to parse
        
    Returns:
        Parsed date object
        
    Raises:
        ValueError: If date format is not recognized
    """
    # Try ISO format first (YYYY-MM-DD)
    if "-" in date_str and len(date_str) == 10:
        parts = date_str.split("-")
        if len(parts[0]) == 4:  # Year first
            return date(int(parts[0]), int(parts[1]), int(parts[2]))
    
    # Try European format (D/M/YYYY or DD/MM/YYYY)
    if "/" in date_str:
        parts = date_str.split("/")
        if len(parts) == 3:
            day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
            return date(year, month, day)
    
    raise ValueError(f"Unrecognized date format: {date_str}")


def validate_date(date_str: str) -> tuple[bool, str]:
    """
    Validate a date string for format and day bounds.
    
    Returns (is_valid, error_message).
    """
    try:
        parts = date_str.split("-")
        if len(parts) != 3:
            return False, "Invalid date format. Use YYYY-MM-DD"
        year, month, day = map(int, parts)
        try:
            date(year, month, day)
        except ValueError:
            return False, "Invalid number of days for the given month"
        return True, ""
    except Exception:
        return False, "Invalid date format. Use YYYY-MM-DD"
