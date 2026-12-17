import re

_TABLE_SEPARATOR_RE = re.compile(r"^\|(?:\s*:?-{2,}:?\s*\|)+$")


def split_oversized_table(table_lines: list[str], max_chars: int) -> list[str]:
    """Split a large Markdown table along row boundaries while repeating header + separator."""
    header_len = len(table_lines[0]) + 1 + len(table_lines[1])
    chunks: list[str] = []
    current = list(table_lines[:2])
    current_len = header_len

    for row in table_lines[2:]:
        if len(current) > 2 and current_len + 1 + len(row) > max_chars:
            chunks.append("\n".join(current))
            current = [table_lines[0], table_lines[1], row]
            current_len = header_len + 1 + len(row)
        else:
            current.append(row)
            current_len += 1 + len(row)

    if len(current) > 2 or not chunks:
        chunks.append("\n".join(current))
    return chunks


def extract_prose_and_table_blocks(text: str) -> list[tuple[str, list[str]]]:
    """Partition text into prose and Markdown table blocks."""
    lines = text.splitlines()
    blocks: list[tuple[str, list[str]]] = []
    prose_buf: list[str] = []
    i = 0

    while i < len(lines):
        is_table = (
            lines[i].strip().startswith("|")
            and i + 1 < len(lines)
            and bool(_TABLE_SEPARATOR_RE.match(lines[i + 1].strip()))
        )
        if not is_table:
            prose_buf.append(lines[i])
            i += 1
            continue

        if any(line.strip() for line in prose_buf):
            blocks.append(("prose", prose_buf))
        prose_buf = []
        table_lines = [lines[i].strip(), lines[i + 1].strip()]
        i += 2
        while i < len(lines) and lines[i].strip().startswith("|"):
            table_lines.append(lines[i].strip())
            i += 1
        blocks.append(("table", table_lines))

    if any(line.strip() for line in prose_buf):
        blocks.append(("prose", prose_buf))
    return blocks
