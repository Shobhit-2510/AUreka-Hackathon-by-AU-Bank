from bs4 import BeautifulSoup, NavigableString, Tag
from ingestion.config import BOILERPLATE_TAGS, TABLE_MAX_COLSPAN


def _table_to_markdown(table_tag: Tag) -> str:
    """Serialize an HTML <table> into a Markdown table compatible with RichTextRenderer."""
    has_nested = table_tag.find("table") is not None
    rows: list[list[str]] = []
    for tr in table_tag.find_all("tr"):
        if has_nested and tr.find_parent("table") is not table_tag:
            continue
        row_cells: list[str] = []
        for cell in tr.find_all(["th", "td"], recursive=False):
            cell_text = " ".join(cell.get_text(" ", strip=True).split()).replace("|", "/")
            raw_span = str(cell.get("colspan", "") or "").strip()
            colspan = max(1, min(int(raw_span), TABLE_MAX_COLSPAN)) if raw_span.isdigit() else 1
            row_cells.extend([cell_text, *([""] * (colspan - 1))])
        if any(row_cells):
            rows.append(row_cells)

    if not rows:
        return ""
    col_count = max(len(row) for row in rows)
    if len(rows) == 1 and col_count == 1:
        return rows[0][0]

    def _format_row(cells: list[str]) -> str:
        return f"| {' | '.join([*cells, *([''] * (col_count - len(cells)))])} |"

    return "\n".join(
        [_format_row(rows[0]), _format_row(["---"] * col_count), *(_format_row(r) for r in rows[1:])]
    )


def extract_clean_text(soup: BeautifulSoup) -> str:
    """Strip boilerplate tags, serialize leaf tables to Markdown, and return clean text."""
    for tag in soup(BOILERPLATE_TAGS):
        tag.decompose()

    # Collect leaf tables before mutating the DOM so nested layout tables don't flatten inner Markdown.
    for table in [t for t in soup.find_all("table") if t.find("table") is None]:
        if markdown_table := _table_to_markdown(table):
            table.replace_with(NavigableString(f"\n{markdown_table}\n"))
        else:
            table.decompose()

    return soup.get_text(separator="\n", strip=True)
