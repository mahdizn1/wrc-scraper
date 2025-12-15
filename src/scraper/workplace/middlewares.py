"""
Scrapy middlewares for the workplace relations scraper.

Handles:
- User-Agent rotation
- Response classification
- Soft block detection (improved)
- Retry logic enhancement
"""

import logging
import random
from typing import Optional, Dict, Tuple
from twisted.internet import reactor
from twisted.internet.task import deferLater

from scrapy import Spider, signals
from scrapy.http import Request, Response
from scrapy.selector import Selector
from scrapy.downloadermiddlewares.retry import RetryMiddleware

from src.utils.enums import ResponseClassification
from src.utils.retry import calculate_backoff_delay


logger = logging.getLogger(__name__)


# Realistic User-Agent strings for rotation
USER_AGENTS = [
    # Chrome on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    # Chrome on Mac
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    # Firefox on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:120.0) Gecko/20100101 Firefox/120.0",
    # Firefox on Mac
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:121.0) Gecko/20100101 Firefox/121.0",
    # Safari on Mac
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 Safari/605.1.15",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15",
    # Edge on Windows
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 Edg/120.0.0.0",
]

# Accept-Language variations
ACCEPT_LANGUAGES = [
    "en-US,en;q=0.9",
    "en-GB,en;q=0.9",
    "en-IE,en;q=0.9,ga;q=0.8",  # Irish locale - appropriate for WRC
    "en;q=0.9",
]


class RotateUserAgentMiddleware:
    """
    Sticky headers per session to reduce fingerprint churn.
    
    Assigns a consistent User-Agent and Accept-Language per session_key/cookiejar,
    while still varying across sessions. Falls back to per-request rotation if
    no session key is provided.
    """
    
    def __init__(self, sticky: bool = True):
        self.sticky = sticky
        self.session_headers: Dict[str, Tuple[str, str]] = {}
        self.warned_missing_session = False
    
    @classmethod
    def from_crawler(cls, crawler):
        sticky = crawler.settings.getbool("STICKY_HEADERS", True)
        return cls(sticky=sticky)
    
    def _get_session_key(self, request: Request) -> Optional[str]:
        return request.meta.get("session_key") or request.meta.get("cookiejar")
    
    def process_request(self, request: Request, spider: Spider) -> None:
        session_key = self._get_session_key(request)
        
        if self.sticky and session_key:
            if session_key not in self.session_headers:
                ua = random.choice(USER_AGENTS)
                lang = random.choice(ACCEPT_LANGUAGES)
                self.session_headers[session_key] = (ua, lang)
                logger.debug(f"Assigned headers for session {session_key}: ua={ua}, lang={lang}")
            
            ua, lang = self.session_headers[session_key]
            request.headers["User-Agent"] = ua
            request.headers.setdefault("Accept-Language", lang)
        else:
            if self.sticky and not self.warned_missing_session:
                logger.debug("Missing session_key/cookiejar; falling back to per-request UA rotation")
                self.warned_missing_session = True
            request.headers["User-Agent"] = random.choice(USER_AGENTS)
            request.headers.setdefault("Accept-Language", random.choice(ACCEPT_LANGUAGES))
        
        request.headers.setdefault(
            "Accept",
            "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
        )
        request.headers.setdefault("Accept-Encoding", "gzip, deflate, br")
        request.headers.setdefault("Connection", "keep-alive")
        request.headers.setdefault("Upgrade-Insecure-Requests", "1")
        request.headers.setdefault("Sec-Fetch-Dest", "document")
        request.headers.setdefault("Sec-Fetch-Mode", "navigate")
        request.headers.setdefault("Sec-Fetch-Site", "same-origin")
        return None


class ResponseClassifierMiddleware:
    """
    Middleware to classify responses and detect blocking.
    
    Uses robust detection logic that:
    1. Early exits for clear successes (expected selectors found)
    2. Handles binary content (PDF/DOC) - skip soft-block detection
    3. Handles empty/no-results as valid (not a block)
    4. Only flags soft-block on strong signals
    5. Doesn't block on body length alone
    """
    
    # Expected selectors for WRC search results page
    EXPECTED_SEARCH_SELECTORS = [
        "li.each-item.clearfix",      # Result items
        "div.item-list",              # Results container
        "nav.pages",                  # Pagination
        "form#form",                  # Search form
        "div.searchbanner",           # Search banner
    ]
    
    # Strong CAPTCHA challenge indicators (not just script includes)
    CAPTCHA_CHALLENGE_INDICATORS = [
        "please verify you are human",
        "complete the captcha",
        "captcha challenge",
        "prove you are not a robot",
        "verify you're not a robot",
        "human verification required",
        "cf-turnstile",               # Cloudflare Turnstile widget
        "cf-challenge",               # Cloudflare challenge page
        "hcaptcha-box",               # hCaptcha widget
    ]
    
    # Strong block indicators (must be paired with missing expected content)
    BLOCK_PAGE_INDICATORS = [
        "access denied",
        "you have been blocked",
        "your ip has been blocked",
        "your access has been restricted",
        "too many requests from your ip",
        "rate limit exceeded",
        "request blocked",
        "forbidden - you don't have permission",
    ]
    
    # Content types that should skip soft-block detection
    BINARY_CONTENT_TYPES = [
        "application/pdf",
        "application/msword",
        "application/vnd.openxmlformats",
        "application/octet-stream",
        "image/",
    ]
    
    def __init__(self):
        self.stats = {
            "success": 0,
            "rate_limited": 0,
            "blocked": 0,
            "server_error": 0,
            "soft_block": 0,
            "empty_results": 0,
        }
    
    @classmethod
    def from_crawler(cls, crawler):
        middleware = cls()
        crawler.signals.connect(middleware.spider_opened, signal=signals.spider_opened)
        crawler.signals.connect(middleware.spider_closed, signal=signals.spider_closed)
        return middleware
    
    def spider_opened(self, spider: Spider) -> None:
        logger.info(f"ResponseClassifierMiddleware enabled for: {spider.name}")
    
    def spider_closed(self, spider: Spider) -> None:
        logger.info(f"Response classification stats: {self.stats}")
    
    def process_response(
        self,
        request: Request,
        response: Response,
        spider: Spider
    ) -> Response:
        """Classify response and handle accordingly."""
        classification = self._classify_response(response)
        request.meta["response_classification"] = classification
        
        # Update stats
        if classification == ResponseClassification.SUCCESS:
            self.stats["success"] += 1
        elif classification == ResponseClassification.RATE_LIMITED:
            self.stats["rate_limited"] += 1
            logger.warning(f"Rate limited at {response.url}")
        elif classification == ResponseClassification.IP_BLOCKED:
            self.stats["blocked"] += 1
            logger.error(f"IP blocked detected at {response.url}")
        elif classification == ResponseClassification.SERVER_ERROR:
            self.stats["server_error"] += 1
        elif classification == ResponseClassification.SOFT_BLOCK:
            self.stats["soft_block"] += 1
            logger.warning(f"Soft block detected at {response.url}")
        
        return response
    
    def _classify_response(self, response: Response) -> ResponseClassification:
        """Classify an HTTP response."""
        status = response.status
        
        # Explicit HTTP status codes
        if status == 429:
            return ResponseClassification.RATE_LIMITED
        
        if status == 403:
            return ResponseClassification.IP_BLOCKED
        
        if status in [500, 502, 503, 504]:
            return ResponseClassification.SERVER_ERROR
        
        if status == 200:
            is_blocked, block_type = self._detect_soft_block(response)
            if is_blocked:
                logger.debug(f"Soft block type '{block_type}' at {response.url}")
                return ResponseClassification.SOFT_BLOCK
            return ResponseClassification.SUCCESS
        
        if status in [301, 302, 303, 307, 308]:
            return ResponseClassification.SUCCESS
        
        if status == 404:
            return ResponseClassification.INVALID_CONTENT
        
        return ResponseClassification.UNKNOWN_ERROR
    
    def _detect_soft_block(self, response: Response) -> tuple[bool, Optional[str]]:
        """
        Detect soft blocks with robust logic.
        
        Returns:
            Tuple of (is_blocked: bool, block_type: str | None)
        """
        # 1. Skip binary content (PDF, DOC, images)
        content_type = response.headers.get("Content-Type", b"").decode().lower()
        for binary_type in self.BINARY_CONTENT_TYPES:
            if binary_type in content_type:
                return False, None
        
        # 2. Try to get text content
        try:
            body_text = response.text
            body_lower = body_text.lower()
        except (AttributeError, UnicodeDecodeError):
            # Can't decode - likely binary, not a block
            return False, None
        
        # 3. Check for expected page structure (early exit for success)
        selector = Selector(response)
        has_expected_structure = self._has_expected_structure(selector)
        
        if has_expected_structure:
            # Page has expected selectors - it's valid, not blocked
            return False, None
        
        # 4. Check for empty but valid results page
        if self._is_valid_empty_results(selector, body_lower):
            self.stats["empty_results"] += 1
            logger.debug(f"Empty results (valid) at {response.url}")
            return False, None
        
        # 5. Check for strong CAPTCHA challenge signals
        for indicator in self.CAPTCHA_CHALLENGE_INDICATORS:
            if indicator in body_lower:
                # CAPTCHA indicator + missing expected structure = real block
                return True, "captcha"
        
        # 6. Check for block page indicators (only if expected structure missing)
        for indicator in self.BLOCK_PAGE_INDICATORS:
            if indicator in body_lower:
                return True, "block_page"
        
        # 7. Check for auth redirect in URL
        if "/login" in response.url.lower() or "/signin" in response.url.lower():
            return True, "auth_redirect"
        
        # 8. If we get here with no expected structure, log but don't block
        # Could be a different page type, document page, etc.
        if len(body_text) < 1000:
            logger.debug(
                f"Unexpected small response ({len(body_text)} bytes) at {response.url}, "
                "but no block indicators found"
            )
        
        return False, None
    
    def _has_expected_structure(self, selector: Selector) -> bool:
        """
        Check if response has expected page structure.
        
        Returns True if any expected selector is found.
        """
        for css_selector in self.EXPECTED_SEARCH_SELECTORS:
            if selector.css(css_selector).get():
                return True
        return False
    
    def _is_valid_empty_results(self, selector: Selector, body_lower: str) -> bool:
        """
        Check if page is a valid empty-results page (not a block).
        
        Returns True if:
        - Page has search form/container but no result items
        - Page contains "no results" or similar text
        """
        # Check for search infrastructure (form, container) without results
        has_search_form = selector.css("form#form, form[action*='search']").get()
        has_search_container = selector.css("div.item-list, div.search-list").get()
        has_results = selector.css("li.each-item, li.each-item.clearfix").get()
        
        if (has_search_form or has_search_container) and not has_results:
            return True
        
        # Check for explicit "no results" messaging
        no_results_phrases = [
            "no results",
            "no records found",
            "0 results",
            "no decisions found",
            "no documents found",
            "your search returned no results",
        ]
        
        for phrase in no_results_phrases:
            if phrase in body_lower:
                return True
        
        return False


class ExponentialBackoffRetryMiddleware(RetryMiddleware):
    """
    Enhanced retry middleware with non-blocking exponential backoff.
    """
    
    def __init__(self, settings):
        super().__init__(settings)
        self.base_delay = settings.getfloat('RETRY_BACKOFF_BASE', 2.0)
        self.max_delay = settings.getfloat('RETRY_BACKOFF_MAX', 300.0)
    
    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler.settings)
    
    def _schedule_retry(self, request: Request, reason, spider, delay: float):
        retry_req = self._retry(request, reason, spider)
        if not retry_req:
            return None
        return deferLater(reactor, delay, lambda: retry_req)
    
    def _compute_delay(self, request: Request, response: Optional[Response] = None) -> float:
        retry_count = request.meta.get('retry_times', 0)
        # Honour Retry-After if present and parsable
        if response:
            retry_after = response.headers.get("Retry-After")
            if retry_after:
                try:
                    return float(retry_after.decode())
                except Exception:
                    pass
        return calculate_backoff_delay(
            retry_count,
            base_delay=self.base_delay,
            max_delay=self.max_delay
        )
    
    def process_response(self, request, response, spider):
        if request.meta.get('dont_retry', False):
            return response
        
        if response.status in self.retry_http_codes:
            retry_count = request.meta.get('retry_times', 0)
            if retry_count < self.max_retry_times:
                delay = self._compute_delay(request, response)
                logger.info(
                    f"Retrying {request.url} (attempt {retry_count + 1}) after {delay:.1f}s backoff"
                )
                deferred = self._schedule_retry(request, response.status, spider, delay)
                if deferred:
                    return deferred
        
        return response
    
    def process_exception(self, request, exception, spider):
        if isinstance(exception, self.EXCEPTIONS_TO_RETRY) and not request.meta.get('dont_retry', False):
            retry_count = request.meta.get('retry_times', 0)
            if retry_count < self.max_retry_times:
                delay = self._compute_delay(request)
                logger.info(
                    f"Retrying {request.url} after exception: {exception} "
                    f"(attempt {retry_count + 1}) after {delay:.1f}s backoff"
                )
                return self._schedule_retry(request, exception, spider, delay)
        
        return None


class WorkplaceSpiderMiddleware:
    """
    Spider middleware for processing responses before they reach the spider.
    """
    
    @classmethod
    def from_crawler(cls, crawler):
        s = cls()
        crawler.signals.connect(s.spider_opened, signal=signals.spider_opened)
        crawler.signals.connect(s.spider_closed, signal=signals.spider_closed)
        return s
    
    def spider_opened(self, spider: Spider) -> None:
        logger.info(f"Spider opened: {spider.name}")
    
    def spider_closed(self, spider: Spider, reason: str) -> None:
        logger.info(f"Spider closed: {spider.name}, reason: {reason}")
    
    def process_spider_input(self, response: Response, spider: Spider):
        return None
    
    def process_spider_output(self, response, result, spider):
        for item_or_request in result:
            yield item_or_request
    
    def process_spider_exception(self, response, exception, spider):
        logger.error(f"Spider exception: {exception} for {response.url}")
        return None


class WorkplaceDownloaderMiddleware:
    """
    Downloader middleware for additional request/response processing.
    """
    
    @classmethod
    def from_crawler(cls, crawler):
        s = cls()
        crawler.signals.connect(s.spider_opened, signal=signals.spider_opened)
        return s
    
    def spider_opened(self, spider: Spider) -> None:
        logger.info(f"Downloader middleware enabled for: {spider.name}")
    
    def process_request(self, request: Request, spider: Spider):
        if 'Referer' not in request.headers and request.meta.get('source_url'):
            request.headers['Referer'] = request.meta['source_url']
        return None
    
    def process_response(self, request: Request, response: Response, spider: Spider):
        return response
    
    def process_exception(self, request: Request, exception, spider: Spider):
        logger.error(f"Download exception for {request.url}: {exception}")
        return None
