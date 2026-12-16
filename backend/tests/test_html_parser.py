from bs4 import BeautifulSoup

from ingestion.crawler import html_parser

SAMPLE_HTML = """
<html lang="en">
<head>
  <title>AU Savings Account | AU Bank</title>
  <meta name="description" content="Savings tiers and AMB charges" />
  <link rel="CANONICAL" href="/savings-account/au-value" />
</head>
<body>
  <nav><table><tr><th>Nav</th></tr><tr><td>Ignore</td></tr></table></nav>
  <main>
    <h1>AU Value Savings</h1>
    <table>
      <tr><th>Branch Type</th><th>AMB / FD</th><th>Fee | Note</th></tr>
      <tr><td>Urban\nBranches</td><td>₹10,000 AMB</td><td>₹0 | Free</td></tr>
      <tr><td>Core Branches</td><td colspan="2">₹5,000 AMB or ₹50,000 FD</td></tr>
    </table>
    <table class="layout-box"><tr><td>Single box text</td></tr></table>
    <p>Minimum balance rules apply across AU Bank branches.</p>
  </main>
</body>
</html>
"""


def test_extract_clean_text_serializes_tables_and_strips_boilerplate():
    soup = BeautifulSoup(SAMPLE_HTML, "html.parser")
    text = html_parser.extract_clean_text(soup)

    assert "| Branch Type | AMB / FD | Fee / Note |" in text
    assert "| --- | --- | --- |" in text
    assert "| Urban Branches | ₹10,000 AMB | ₹0 / Free |" in text
    assert "| Core Branches | ₹5,000 AMB or ₹50,000 FD |  |" in text
    assert "Single box text" in text
    assert "| Single box text |" not in text
    assert "Ignore" not in text


def test_nested_layout_table_keeps_inner_markdown_intact():
    html = """
    <html><body>
      <table><tr><td>Intro</td><td>
        <table><tr><th>Tier</th><th>Rate</th></tr><tr><td>1L</td><td>5.0%</td></tr></table>
      </td></tr></table>
    </body></html>
    """
    text = html_parser.extract_clean_text(BeautifulSoup(html, "html.parser"))
    assert "Intro" in text
    assert "| Tier | Rate |\n| --- | --- |\n| 1L | 5.0% |" in text
