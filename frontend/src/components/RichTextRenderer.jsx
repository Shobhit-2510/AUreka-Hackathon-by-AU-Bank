import React from 'react';

/**
 * Renders inline bold segments (**text**) safely using React nodes without dangerouslySetInnerHTML.
 */
function renderInline(text) {
  if (!text) return null;
  const parts = String(text).split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

function parseTableBlock(lines, startIndex) {
  const rows = [];
  let i = startIndex;
  while (i < lines.length && lines[i].trim().startsWith('|')) {
    const raw = lines[i].trim();
    const cells = raw
      .replace(/^\|/, '')
      .replace(/\|$/, '')
      .split('|')
      .map((c) => c.trim());
    rows.push(cells);
    i += 1;
  }

  // Require at least header + separator row
  if (rows.length < 2 || !rows[1].every((c) => /^:?-{2,}:?$/.test(c))) {
    return null;
  }

  return {
    headers: rows[0],
    body: rows.slice(2),
    nextIndex: i,
  };
}

/**
 * Safe structured text renderer supporting paragraphs, nested bullets, bold text, and tables.
 */
export default function RichTextRenderer({ content }) {
  if (!content) return null;

  const lines = String(content).replace(/\r\n/g, '\n').split('\n');
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Markdown table
    if (trimmed.startsWith('|')) {
      const table = parseTableBlock(lines, i);
      if (table) {
        blocks.push({ type: 'table', ...table });
        i = table.nextIndex;
        continue;
      }
    }

    // Bullet list (top-level • / - / * and indented sub-bullets)
    if (/^([•*-]|\d+\.)\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length) {
        const current = lines[i];
        const currentTrimmed = current.trim();
        if (!currentTrimmed) break;

        const indentMatch = current.match(/^(\s*)/);
        const indent = indentMatch ? indentMatch[1].length : 0;
        const bulletMatch = currentTrimmed.match(/^(?:[•*\-–]|\d+\.)\s+(.*)$/);

        if (!bulletMatch) break;

        if (indent >= 2 && items.length > 0) {
          items[items.length - 1].subItems.push(bulletMatch[1]);
        } else {
          items.push({ text: bulletMatch[1], subItems: [] });
        }
        i += 1;
      }
      blocks.push({ type: 'list', items });
      continue;
    }

    // Paragraph (combine consecutive plain lines)
    const paraLines = [];
    while (i < lines.length) {
      const pLine = lines[i];
      const pTrimmed = pLine.trim();
      if (!pTrimmed || pTrimmed.startsWith('|') || /^([•*-]|\d+\.)\s+/.test(pTrimmed)) {
        break;
      }
      paraLines.push(pTrimmed);
      i += 1;
    }
    blocks.push({ type: 'paragraph', text: paraLines.join(' ') });
  }

  return (
    <div className="aura-rich-text">
      {blocks.map((block, idx) => {
        if (block.type === 'paragraph') {
          return <p key={idx}>{renderInline(block.text)}</p>;
        }

        if (block.type === 'list') {
          return (
            <ul key={idx}>
              {block.items.map((item, itemIdx) => (
                <li key={itemIdx}>
                  {renderInline(item.text)}
                  {item.subItems.length > 0 && (
                    <ul>
                      {item.subItems.map((sub, subIdx) => (
                        <li key={subIdx}>{renderInline(sub)}</li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          );
        }

        if (block.type === 'table') {
          return (
            <div className="aura-table-wrap" key={idx}>
              <table className="aura-table">
                <thead>
                  <tr>
                    {block.headers.map((header, hIdx) => (
                      <th key={hIdx}>{renderInline(header)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {block.body.map((row, rIdx) => (
                    <tr key={rIdx}>
                      {row.map((cell, cIdx) => (
                        <td key={cIdx}>{renderInline(cell)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        }

        return null;
      })}
    </div>
  );
}
