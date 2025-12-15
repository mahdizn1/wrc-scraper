"""
Item definitions for the workplace scraper.

Items are containers that will be loaded with the scraped data.
See documentation: https://docs.scrapy.org/en/latest/topics/items.html
"""

import scrapy


class DecisionItem(scrapy.Item):
    """
    Represents a single decision/determination document from WRC.
    
    This item captures all metadata from the search results and document pages.
    """
    
    # Unique identifier (e.g., "ADJ-00054658", "DWT2545", "IR - SC - 00001595")
    identifier = scrapy.Field()
    
    # Document title/case name
    title = scrapy.Field()
    
    # Case description (parties involved)
    description = scrapy.Field()
    
    # Reference number (may differ from identifier)
    reference_number = scrapy.Field()
    
    # Publication date on the website
    published_date = scrapy.Field()
    
    # Body that issued the decision
    # Values: "Employment Appeals Tribunal", "Equality Tribunal", 
    #         "Labour Court", "Workplace Relations Commission"
    body = scrapy.Field()
    
    # Body ID used in URL parameters (1, 2, 3, 15376)
    body_id = scrapy.Field()
    
    # Partition date (start of the month for this scrape partition)
    partition_date = scrapy.Field()
    
    # Original URL where this record was found in search results
    source_url = scrapy.Field()
    
    # URL to the document detail page
    document_url = scrapy.Field()
    
    # Type of document: "html", "pdf", "doc", "docx"
    document_type = scrapy.Field()
    
    # Path to stored file in object storage
    file_path = scrapy.Field()
    
    # SHA-256 hash of the file content
    file_hash = scrapy.Field()
    
    # Size of the file in bytes
    file_size = scrapy.Field()
    
    # Timestamp when this record was scraped
    scraped_at = scrapy.Field()
    
    # Raw HTML/binary content (temporary, removed after storage)
    raw_content = scrapy.Field()