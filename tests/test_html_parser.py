"""
Testing WRC HTML parser.

Uses a small inline fixture that mimics the structure we scrape:
- h1.page-title with the identifier
- div.content with some paragraphs
"""

from src.transform.html_parser import WRCHTMLParser


def test_extract_content_preserves_title_and_body():
    html = """
    <html>
      <body>
        <div class="container">
          <div class="row">
            <div class="col-sm-9">
              <a class="return-to-search" href="#">Back</a>
              <h1 class="page-title">ADJ-123456</h1>
              <div class="content">
                <p>Intro paragraph about the case.</p>
                <p>Key finding: Worker was underpaid.</p>
                <p>Key Words: should be removed</p>
                <table><tr><td></td></tr></table>
              </div>
            </div>
          </div>
        </div>
      </body>
    </html>
    """

    parser = WRCHTMLParser()
    cleaned = parser.extract_content(html)

    assert "ADJ-123456" in cleaned
    assert "Intro paragraph about the case." in cleaned
    assert "Key finding: Worker was underpaid." in cleaned
    # Key Words section should be stripped
    assert "Key Words" not in cleaned
    # Empty table should be stripped
    assert "<table" not in cleaned.lower()
