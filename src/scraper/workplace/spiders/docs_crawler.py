"""
Spider for scraping decisions and determinations from the WRC website.

This spider:
1. Accepts start_date and end_date as arguments
2. Generates monthly partitions for each body type
3. Scrapes search results pages with pagination
4. Extracts metadata for each decision
5. Follows links to document pages for content download

Usage:
    scrapy crawl decisions -a start_date=2024-01-01 -a end_date=2024-03-31
    scrapy crawl decisions -a start_date=2024-01-01 -a end_date=2024-03-31 -a body_ids=1,2
"""

import logging
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Generator, Optional
from urllib.parse import urljoin, urlencode

import scrapy
from scrapy.http import Request, Response

from src.scraper.workplace.items import DecisionItem
from src.utils.enums import BODY_MAPPING, ALL_BODY_IDS, DocumentType
from src.utils.partitioning import (
    DatePartition,
    generate_monthly_partitions,
    parse_date,
)


logger = logging.getLogger(__name__)


class DecisionsSpider(scrapy.Spider):
    """
    Spider for scraping WRC Decisions and Determinations.
    
    Implements date-based partitioning to divide the scraping workload
    into manageable chunks and enable resumability.
    """
    
    name = "decisions"
    allowed_domains = ["workplacerelations.ie"]
    
    # Base URLs
    BASE_URL = "https://www.workplacerelations.ie"
    SEARCH_URL = "https://www.workplacerelations.ie/en/search/"
    
    # Custom settings for this spider (override global settings if needed)
    custom_settings = {
        "DOWNLOAD_DELAY": 1.5,
        "CONCURRENT_REQUESTS_PER_DOMAIN": 4,
    }
    
    @classmethod
    def from_crawler(cls, crawler, *args, **kwargs):
        spider = super().from_crawler(crawler, *args, **kwargs)
        settings = crawler.settings
        spider.crawler = crawler
        spider.session_scope = settings.get("SESSION_SCOPE", "body")
        spider.warmup_enabled = settings.getbool("WARMUP_ENABLED", True)
        spider.warmup_mode = settings.get("WARMUP_MODE", "homepage_then_search")
        return spider
    
    def __init__(
        self,
        start_date: str = None,
        end_date: str = None,
        body_ids: str = None,
        max_pages: int = None,
        max_items: int = None,
        *args,
        **kwargs
    ):
        """
        Initialize the spider with date range and body filters.
        
        Args:
            start_date: Start date (YYYY-MM-DD format)
            end_date: End date (YYYY-MM-DD format)
            body_ids: Comma-separated body IDs (e.g., "1,2,3,4")
            max_pages: Maximum pages to scrape per partition (for testing)
            max_items: Maximum total items to scrape (for testing)
        """
        super().__init__(*args, **kwargs)
        
        # Parse date arguments
        if start_date is None:
            raise ValueError("start_date argument is required")
        if end_date is None:
            raise ValueError("end_date argument is required")
        
        self.start_date = parse_date(start_date)
        self.end_date = parse_date(end_date)
        
        if self.start_date > self.end_date:
            raise ValueError(f"start_date {self.start_date} cannot be after end_date {self.end_date}")
        
        # Parse body IDs
        if body_ids:
            self.body_ids = [int(x.strip()) for x in body_ids.split(",")]
        else:
            self.body_ids = ALL_BODY_IDS
        
        # Max pages per partition (None = unlimited)
        self.max_pages = int(max_pages) if max_pages else None
        
        # Max total items (None = unlimited)
        self.max_items = int(max_items) if max_items else None
        
        # Statistics
        self.stats = {
            "partitions_total": 0,
            "partitions_completed": 0,
            "pages_scraped": 0,
            "items_scraped": 0,
            "items_failed": 0,
            "documents_downloaded": 0,
        }
        self.partition_groups = defaultdict(list)
        self.session_scope = getattr(self, "session_scope", "body")
        self.warmup_enabled = getattr(self, "warmup_enabled", True)
        self.warmup_mode = getattr(self, "warmup_mode", "homepage_then_search")
        
        logger.info(
            f"Spider initialized: {self.start_date} to {self.end_date}, "
            f"bodies: {self.body_ids}, max_pages: {self.max_pages}, max_items: {self.max_items}"
        )
    
    def _get_session_key(self, partition: DatePartition) -> str:
        """Resolve session scope for a partition."""
        if self.session_scope == "partition":
            return partition.partition_key
        if self.session_scope == "body":
            return f"body:{partition.body_id}"
        return "global"
    
    def start_requests(self) -> Generator[Request, None, None]:
        """
        Generate initial requests for all partitions.
        
        Warm-up is scoped by SESSION_SCOPE setting to avoid priming every
        partition separately.
        """
        partitions = list(generate_monthly_partitions(
            start_date=self.start_date,
            end_date=self.end_date,
            body_ids=self.body_ids,
            body_mapping=BODY_MAPPING
        ))
        
        self.stats["partitions_total"] = len(partitions)
        logger.info(f"Generated {len(partitions)} partitions to scrape")
        
        # Group partitions by session key
        self.partition_groups.clear()
        for partition in partitions:
            session_key = self._get_session_key(partition)
            self.partition_groups[session_key].append(partition)
        
        # Warm-up per session or emit search requests directly
        if self.warmup_enabled:
            for session_key in self.partition_groups:
                if self.crawler and self.crawler.stats:
                    self.crawler.stats.inc_value("warmup_sessions_total", 1)
                if self.warmup_mode == "homepage_then_search":
                    warmup_url = self.BASE_URL
                    if self.crawler and self.crawler.stats:
                        self.crawler.stats.inc_value("warmup_requests_total", 1)
                    yield Request(
                        url=warmup_url,
                        callback=self._after_homepage_warmup,
                        meta={
                            "session_key": session_key,
                            "cookiejar": session_key,
                            "warmup_url": warmup_url,
                        },
                        dont_filter=True,
                    )
                else:
                    warmup_url = f"{self.SEARCH_URL}?advance=true"
                    if self.crawler and self.crawler.stats:
                        self.crawler.stats.inc_value("warmup_requests_total", 1)
                    yield Request(
                        url=warmup_url,
                        callback=self._after_warmup,
                        meta={
                            "session_key": session_key,
                            "cookiejar": session_key,
                            "warmup_url": warmup_url,
                        },
                        dont_filter=True,
                    )
        else:
            for session_key, grouped_partitions in self.partition_groups.items():
                for partition in grouped_partitions:
                    yield self._create_search_request(
                        partition,
                        page=1,
                        referer=None,
                        session_key=session_key
                    )
    
    def _after_homepage_warmup(self, response: Response) -> Generator[Request, None, None]:
        """After homepage warmup, hit the search page before issuing real searches."""
        session_key = response.meta.get("session_key")
        warmup_url = f"{self.SEARCH_URL}?advance=true"
        if self.crawler and self.crawler.stats:
            self.crawler.stats.inc_value("warmup_requests_total", 1)
        yield Request(
            url=warmup_url,
            callback=self._after_warmup,
            meta={
                "session_key": session_key,
                "cookiejar": session_key,
                "warmup_url": warmup_url,
            },
            headers={"Referer": response.url},
            dont_filter=True,
        )
    
    def _after_warmup(self, response: Response) -> Generator[Request, None, None]:
        """Issue first search requests for all partitions sharing this session."""
        session_key = response.meta.get("session_key")
        referer = response.meta.get("warmup_url", response.url)
        for partition in self.partition_groups.get(session_key, []):
            yield self._create_search_request(
                partition,
                page=1,
                referer=referer,
                session_key=session_key
            )
    
    def _create_search_request(
        self,
        partition: DatePartition,
        page: int = 1,
        referer: Optional[str] = None,
        session_key: Optional[str] = None
    ) -> Request:
        """
        Create a search request for a specific partition and page.
        
        Args:
            partition: The date partition to search
            page: Page number (1-indexed)
            session_key: session identifier for cookiejar/sticky headers
            
        Returns:
            Scrapy Request object
        """
        if session_key is None:
            session_key = self._get_session_key(partition)
        # Build URL with query parameters
        # Note: WRC uses 'pageNumber' not 'page' for pagination
        params = {
            "decisions": 1,
            "from": partition.format_start_date(),
            "to": partition.format_end_date(),
            "body": partition.body_id,
        }
        
        # Only add pageNumber if not first page
        if page > 1:
            params["pageNumber"] = page
        
        url = f"{self.SEARCH_URL}?{urlencode(params)}"
        
        headers = {}
        if referer:
            headers["Referer"] = referer
        
        return Request(
            url=url,
            callback=self.parse_search_results,
            meta={
                "partition": partition,
                "page": page,
                "cookiejar": session_key,
                "session_key": session_key,
            },
            headers=headers if headers else None,
            dont_filter=False,
        )
    
    def parse_search_results(
        self,
        response: Response
    ) -> Generator[Any, None, None]:
        """
        Parse search results page and extract decision metadata.
        
        Args:
            response: Response from search page
            
        Yields:
            DecisionItem for each result
            Request for next page if exists
            Request for document pages
        """
        partition: DatePartition = response.meta["partition"]
        current_page: int = response.meta["page"]
        
        self.stats["pages_scraped"] += 1
        if self.crawler and self.crawler.stats:
            self.crawler.stats.inc_value("search_pages_total", 1)
        
        logger.info(
            f"Parsing {partition.body_name} partition {partition.partition_key} "
            f"page {current_page}: {response.url}"
        )
        
        # Check for error pages
        if self._is_error_page(response):
            logger.warning(f"Error page detected: {response.url}")
            return
        
        # Check max items limit
        if self.max_items and self.stats["items_scraped"] >= self.max_items:
            logger.info(f"Reached max_items limit ({self.max_items})")
            return
        
        # Extract result items using correct selectors
        # Structure: div.item-list.search-list > ul > li.each-item.clearfix
        results = response.css("li.each-item.clearfix")
        
        if not results:
            # Check if this is an empty results page
            results_text = response.css("div.item-list.search-list::text").get()
            no_results = response.xpath(
                "//*[contains(text(), 'no results') or contains(text(), 'No results')]"
            ).get()
            
            if no_results or not response.css("div.item-list.search-list").get():
                logger.info(f"No results for partition {partition.partition_key}")
            else:
                logger.warning(f"No results found on page but search-list exists. URL: {response.url}")
            return
        
        logger.info(f"Found {len(results)} results on page {current_page}")
        
        # Process each result
        for result in results:
            # Check max items limit
            if self.max_items and self.stats["items_scraped"] >= self.max_items:
                logger.info(f"Reached max_items limit ({self.max_items})")
                return
            
            item = self._extract_item_from_result(result, response, partition)
            if item:
                self.stats["items_scraped"] += 1
                if self.crawler and self.crawler.stats:
                    self.crawler.stats.inc_value("decision_items_emitted_total", 1)
                
                # Follow document link to get content
                if item.get("document_url"):
                    session_key = response.meta.get("session_key") or partition.partition_key
                    yield Request(
                        url=item["document_url"],
                        callback=self.parse_document_page,
                        meta={
                            "item": item,
                            "partition": partition,
                            "cookiejar": session_key,
                            "session_key": session_key,
                        },
                        headers={"Referer": response.url},
                        dont_filter=True,
                    )
                else:
                    # No document URL, yield item as-is
                    yield item
        
        # Check for next page
        if self._should_continue_pagination(response, current_page):
            yield self._create_search_request(
                partition,
                page=current_page + 1,
                referer=response.url,
                session_key=response.meta.get("session_key")
            )
        else:
            self.stats["partitions_completed"] += 1
            logger.info(
                f"Completed partition {partition.partition_key} "
                f"({self.stats['partitions_completed']}/{self.stats['partitions_total']})"
            )
    
    def _extract_item_from_result(
        self,
        result: scrapy.Selector,
        response: Response,
        partition: DatePartition
    ) -> Optional[DecisionItem]:
        """
        Extract metadata from a single search result.
        
        HTML Structure:
        li.each-item.clearfix
        ├── div.row
        │   ├── div.col-sm-9
        │   │   └── h2.title[@title="IR - SC - 00001595"]
        │   └── div.col-sm-3
        │       └── span.date → "27/11/2025"
        ├── p.fullpath[@title="/en/cases/2025/november/adj-00054735.html"]
        ├── p.description[@title="Case description"]
        └── div.row.bottom-ref
        """
        try:
            # Extract identifier from h2.title's title attribute
            identifier = result.css("h2.title::attr(title)").get()
            if not identifier:
                # Fallback: try text content
                identifier = result.css("h2.title::text").get()
            
            if not identifier:
                logger.warning("Could not extract identifier from result")
                return None
            
            identifier = identifier.strip()
            
            # Extract published date from span.date
            date_text = result.css("span.date::text").get()
            published_date = None
            if date_text:
                date_text = date_text.strip()
                try:
                    published_date = self._parse_display_date(date_text)
                except ValueError as e:
                    logger.debug(f"Could not parse date '{date_text}': {e}")
            
            # Extract document path from p.fullpath's title attribute
            doc_path = result.css("p.fullpath::attr(title)").get()
            document_url = None
            if doc_path:
                document_url = urljoin(self.BASE_URL, doc_path.strip())
            
            # Extract description from p.description's title attribute
            description = result.css("p.description::attr(title)").get()
            if description:
                description = description.strip()
            
            # Determine document type from URL
            doc_type = self._detect_document_type(document_url or "")
            
            # Create item
            item = DecisionItem(
                identifier=identifier,
                title=identifier,  # Use identifier as title, description has case name
                description=description,
                reference_number=identifier,
                published_date=published_date,
                body=partition.body_name,
                body_id=partition.body_id,
                partition_date=datetime.combine(partition.start_date, datetime.min.time()),
                source_url=response.url,
                document_url=document_url,
                document_type=doc_type,
                scraped_at=datetime.now(timezone.utc),
            )
            
            logger.debug(f"Extracted item: {identifier}")
            return item
            
        except Exception as e:
            logger.error(f"Error extracting item: {e}", exc_info=True)
            self.stats["items_failed"] += 1
            return None
    
    def parse_document_page(self, response: Response) -> Generator[Any, None, None]:
        """
        Parse individual document page and download content.
        
        Document Page Structure:
        div.container
        └── div.row
            └── div.col-sm-9
                ├── h1.page-title
                └── div.content  ← Main content to store
        
        Args:
            response: Response from document page
            
        Yields:
            DecisionItem with raw_content populated
        """
        item = response.meta["item"]
        
        # Check content type for PDF/DOC downloads
        content_type = response.headers.get("Content-Type", b"").decode().lower()
        
        if "application/pdf" in content_type:
            # PDF file - store binary content
            item["document_type"] = DocumentType.PDF.value
            item["raw_content"] = response.body
            self.stats["documents_downloaded"] += 1
            if self.crawler and self.crawler.stats:
                self.crawler.stats.inc_value("decision_docs_downloaded_total", 1)
            logger.info(f"Downloaded PDF: {item['identifier']}")
            yield item
            return
        
        if "application/msword" in content_type or "officedocument" in content_type:
            # Word document - store binary content
            item["document_type"] = DocumentType.DOC.value if "msword" in content_type else DocumentType.DOCX.value
            item["raw_content"] = response.body
            self.stats["documents_downloaded"] += 1
            if self.crawler and self.crawler.stats:
                self.crawler.stats.inc_value("decision_docs_downloaded_total", 1)
            logger.info(f"Downloaded DOC: {item['identifier']}")
            yield item
            return
        
        # HTML page - store full HTML
        # We store the entire response body; transformation script will extract content
        item["document_type"] = DocumentType.HTML.value
        item["raw_content"] = response.text
        
        # Optionally extract additional metadata from the document page
        page_title = response.css("h1.page-title::text").get()
        if page_title:
            item["title"] = page_title.strip()
        
        self.stats["documents_downloaded"] += 1
        if self.crawler and self.crawler.stats:
            self.crawler.stats.inc_value("decision_docs_downloaded_total", 1)
        logger.info(f"Downloaded HTML: {item['identifier']}")
        
        yield item
    
    def _detect_document_type(self, url: str) -> str:
        """Detect document type from URL."""
        url_lower = url.lower()
        
        if url_lower.endswith(".pdf"):
            return DocumentType.PDF.value
        elif url_lower.endswith(".doc"):
            return DocumentType.DOC.value
        elif url_lower.endswith(".docx"):
            return DocumentType.DOCX.value
        else:
            # Assume HTML for non-file URLs
            return DocumentType.HTML.value
        #to fix, else shouldnt be html
        
    def _parse_display_date(self, date_text: str) -> datetime:
        """
        Parse date from display format (DD/MM/YYYY).
        
        Args:
            date_text: Date string like "27/11/2025"
            
        Returns:
            datetime object
        """
        # Try DD/MM/YYYY format (what WRC uses)
        match = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", date_text)
        if match:
            day, month, year = map(int, match.groups())
            return datetime(year, month, day)
        
        # Try other common formats
        formats = [
            "%d/%m/%Y",
            "%d-%m-%Y",
            "%Y-%m-%d",
            "%d %b %Y",
            "%d %B %Y",
        ]
        
        for fmt in formats:
            try:
                return datetime.strptime(date_text, fmt)
            except ValueError:
                continue
        
        raise ValueError(f"Cannot parse date: {date_text}")
    
    def _is_error_page(self, response: Response) -> bool:
        """
        Check if response is an error page with a conservative heuristic.
        
        Returns True only when status is non-200 or when error markers are
        present and the expected search structure is missing.
        """
        if response.status != 200:
            return True
        
        try:
            body_lower = response.text.lower()
        except (AttributeError, UnicodeDecodeError):
            return True
        
        # Positive signals: expected search elements present
        has_results = bool(response.css("li.each-item.clearfix"))
        has_pagination = bool(response.css("nav.pages"))
        has_search_form = bool(response.css("form#searchForm, form[action*='search']"))
        
        if has_results or has_pagination or has_search_form:
            return False
        
        # Known error indicators
        error_indicators = [
            "page not found",
            "error occurred",
            "access denied",
            "404 not found",
        ]
        
        if any(indicator in body_lower for indicator in error_indicators):
            return True
        
        return False
    
    def _should_continue_pagination(
        self,
        response: Response,
        current_page: int
    ) -> bool:
        """
        Determine if there are more pages to scrape.
        
        Pagination structure:
        nav.pages.clearfix > div > ul.pager > li > a[@href="?...&pageNumber=N"]
        - Current page: li.current
        - Next pages: li > a with page numbers or "»"
        """
        # Check max_pages limit
        if self.max_pages and current_page >= self.max_pages:
            logger.info(f"Reached max_pages limit ({self.max_pages})")
            return False
        
        # Check max_items limit
        if self.max_items and self.stats["items_scraped"] >= self.max_items:
            logger.info(f"Reached max_items limit ({self.max_items})")
            return False
        
        # Look for next page link (» symbol)
        # The » link appears at the end of pagination
        next_page_link = response.css("nav.pages ul.pager li a::text").getall()
        
        if "»" in next_page_link:
            return True
        
        # Alternative: Check if there's a link with pageNumber greater than current
        page_links = response.css("nav.pages ul.pager li a::attr(href)").getall()
        for link in page_links:
            match = re.search(r"pageNumber=(\d+)", link)
            if match:
                page_num = int(match.group(1))
                if page_num > current_page:
                    return True
        
        return False
    
    def closed(self, reason: str) -> None:
        """Called when spider closes. Log final statistics."""
        logger.info(f"Spider closed: {reason}")
        logger.info(f"Final statistics:")
        logger.info(f"  Partitions: {self.stats['partitions_completed']}/{self.stats['partitions_total']}")
        logger.info(f"  Pages scraped: {self.stats['pages_scraped']}")
        logger.info(f"  Items scraped: {self.stats['items_scraped']}")
        logger.info(f"  Documents downloaded: {self.stats['documents_downloaded']}")
        logger.info(f"  Items failed: {self.stats['items_failed']}")
        if self.crawler and self.crawler.stats:
            cs = self.crawler.stats.get_stats()
            logger.info(
                "  Warmup sessions/requests: %s / %s",
                cs.get("warmup_sessions_total", 0),
                cs.get("warmup_requests_total", 0),
            )
            logger.info(
                "  Search pages: %s | Docs downloaded: %s",
                cs.get("search_pages_total", 0),
                cs.get("decision_docs_downloaded_total", 0),
            )
