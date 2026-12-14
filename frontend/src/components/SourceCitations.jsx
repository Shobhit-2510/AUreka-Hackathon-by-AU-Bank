import React from 'react';
import { ExternalLink, Link2 } from 'lucide-react';

/**
 * Validates that a citation URL uses a safe http/https scheme.
 */
function getSafeUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== 'string') return '#';
  try {
    const parsed = new URL(rawUrl, 'https://www.au.bank.in');
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.href;
    }
  } catch {
    return '#';
  }
  return '#';
}

/**
 * SourceCitations component rendering clickable official references returned by backend.
 */
export default function SourceCitations({ sources, label = 'Sources:' }) {
  if (!Array.isArray(sources) || sources.length === 0) {
    return null;
  }

  return (
    <div className="aura-citations" aria-label="Official source citations">
      <div className="aura-citations__label">{label}</div>
      <div className="aura-citations__list">
        {sources.map((source, index) => {
          const title = source?.title || source?.name || `Source ${index + 1}`;
          const href = getSafeUrl(source?.url || source?.link);
          const isExternal = href !== '#';

          return (
            <a
              key={`${title}-${index}`}
              href={href}
              target={isExternal ? '_blank' : undefined}
              rel={isExternal ? 'noopener noreferrer' : undefined}
              className="aura-citation-pill"
              onClick={(e) => {
                if (!isExternal) e.preventDefault();
              }}
            >
              <Link2 size={14} className="aura-citation-pill__link-icon" aria-hidden="true" />
              <span className="aura-citation-pill__title">{title}</span>
              <ExternalLink
                size={13}
                className="aura-citation-pill__ext-icon"
                aria-hidden="true"
              />
            </a>
          );
        })}
      </div>
    </div>
  );
}
