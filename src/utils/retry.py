"""
Retry strategies and backoff logic for handling failed requests.
"""

import random
from dataclasses import dataclass, field
from typing import Optional

from src.utils.enums import ResponseClassification


@dataclass
class RetryStrategy:
    """Configuration for retry behavior based on response classification."""
    
    should_retry: bool = False
    max_retries: int = 0
    base_delay: float = 0.0
    use_backoff: bool = False
    respect_retry_after: bool = False
    escalate: bool = False
    pause_spider: bool = False
    alert: bool = False


# Predefined strategies for each response classification
RETRY_STRATEGIES: dict[ResponseClassification, RetryStrategy] = {
    ResponseClassification.SUCCESS: RetryStrategy(
        should_retry=False
    ),
    ResponseClassification.NETWORK_ERROR: RetryStrategy(
        should_retry=True,
        max_retries=3,
        base_delay=2.0,
        use_backoff=True
    ),
    ResponseClassification.SERVER_ERROR: RetryStrategy(
        should_retry=True,
        max_retries=3,
        base_delay=5.0,
        use_backoff=True
    ),
    ResponseClassification.RATE_LIMITED: RetryStrategy(
        should_retry=True,
        max_retries=5,
        base_delay=30.0,
        use_backoff=True,
        respect_retry_after=True
    ),
    ResponseClassification.IP_BLOCKED: RetryStrategy(
        should_retry=False,
        escalate=True,
        pause_spider=True
    ),
    ResponseClassification.SOFT_BLOCK: RetryStrategy(
        should_retry=False,
        escalate=True,
        pause_spider=True,
        alert=True
    ),
    ResponseClassification.REDIRECT_LOOP: RetryStrategy(
        should_retry=False,
        escalate=True
    ),
    ResponseClassification.INVALID_CONTENT: RetryStrategy(
        should_retry=True,
        max_retries=2,
        base_delay=5.0,
        use_backoff=False
    ),
    ResponseClassification.UNKNOWN_ERROR: RetryStrategy(
        should_retry=True,
        max_retries=2,
        base_delay=5.0,
        use_backoff=True
    ),
}


def get_retry_strategy(classification: ResponseClassification) -> RetryStrategy:
    """Get the retry strategy for a given response classification."""
    return RETRY_STRATEGIES.get(classification, RetryStrategy(should_retry=False))


def calculate_backoff_delay(
    retry_count: int,
    base_delay: float = 2.0,
    max_delay: float = 300.0,
    jitter: bool = True
) -> float:
    """
    Calculate exponential backoff delay with optional jitter.
    
    Args:
        retry_count: Number of retries so far (0-indexed)
        base_delay: Initial delay in seconds
        max_delay: Maximum delay cap in seconds
        jitter: Whether to add random jitter
        
    Returns:
        Delay in seconds
        
    Example delays (with base_delay=2.0):
        retry 0: 2s  (+ jitter)
        retry 1: 4s  (+ jitter)
        retry 2: 8s  (+ jitter)
        retry 3: 16s (+ jitter)
    """
    delay = min(base_delay * (2 ** retry_count), max_delay)
    
    if jitter:
        # Add up to 50% random jitter
        jitter_amount = random.uniform(0, delay * 0.5)
        delay += jitter_amount
    
    return delay