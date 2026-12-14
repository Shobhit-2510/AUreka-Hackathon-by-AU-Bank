import React, { useMemo, useState } from 'react';
import { ExternalLink, Search, ShieldCheck, X } from 'lucide-react';

/**
 * Lightweight accessible modal for Top Navbar actions (Search, Login, Open Account).
 */
export default function ActionModal({
  modalType,
  onClose,
  recentQuestions,
  suggestedQuestions,
  onSelectQuestion,
}) {
  const [query, setQuery] = useState('');

  const searchableItems = useMemo(() => {
    const combined = [...recentQuestions, ...suggestedQuestions];
    const unique = Array.from(new Set(combined));
    if (!query.trim()) return unique;
    const q = query.trim().toLowerCase();
    return unique.filter((item) => item.toLowerCase().includes(q));
  }, [recentQuestions, suggestedQuestions, query]);

  if (!modalType) return null;

  return (
    <div
      className="aura-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="aura-modal-heading"
      onClick={onClose}
    >
      <div className="aura-modal" onClick={(e) => e.stopPropagation()}>
        <div className="aura-modal__header">
          <h2 id="aura-modal-heading" className="aura-modal__title">
            {modalType === 'search' && 'Search Banking Questions'}
            {modalType === 'login' && 'AU Bank Customer Login'}
            {modalType === 'open-account' && 'Open an AU Bank Account'}
          </h2>
          <button
            type="button"
            className="aura-modal__close"
            onClick={onClose}
            aria-label="Close dialog"
          >
            <X size={16} />
          </button>
        </div>

        {modalType === 'search' && (
          <>
            <div className="aura-composer__bar" style={{ padding: '6px 12px' }}>
              <Search size={16} style={{ color: 'var(--aura-text-muted)' }} />
              <input
                type="text"
                autoFocus
                className="aura-composer__input"
                placeholder="Search recent or suggested topics..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>

            <div className="aura-suggested-list" style={{ maxHeight: 240, overflowY: 'auto' }}>
              {searchableItems.length === 0 ? (
                <p style={{ margin: '8px 0', color: 'var(--aura-text-muted)', fontSize: 13 }}>
                  No matching preset questions. Type directly in AUra Assistant to ask!
                </p>
              ) : (
                searchableItems.map((item) => (
                  <button
                    key={item}
                    type="button"
                    className="aura-suggested-item"
                    onClick={() => {
                      onSelectQuestion(item);
                      onClose();
                    }}
                  >
                    <span>{item}</span>
                  </button>
                ))
              )}
            </div>
          </>
        )}

        {modalType === 'login' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, fontSize: 13.5 }}>
            <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start', color: 'var(--aura-text-secondary)' }}>
              <ShieldCheck size={18} style={{ color: 'var(--aura-black)', flexShrink: 0, marginTop: 2 }} />
              <span>
                You are using AUra Discovery Assistant in public discovery mode. For net banking or personal account access, visit the official AU Bank portal.
              </span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
              <button type="button" className="aura-btn aura-btn--outline" onClick={onClose}>
                Close
              </button>
              <a
                href="https://www.au.bank.in/"
                target="_blank"
                rel="noopener noreferrer"
                className="aura-btn aura-btn--primary"
                style={{ textDecoration: 'none' }}
              >
                <span>Go to AU Bank</span>
                <ExternalLink size={14} />
              </a>
            </div>
          </div>
        )}

        {modalType === 'open-account' && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, fontSize: 13.5 }}>
            <p style={{ margin: 0, color: 'var(--aura-text-secondary)' }}>
              Want to explore AU Savings Accounts, required KYC documents, or eligibility before opening an account? Ask AUra directly or visit AU Bank online.
            </p>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="aura-btn aura-btn--outline"
                onClick={() => {
                  onSelectQuestion('What documents are required to open an AU savings account?');
                  onClose();
                }}
              >
                Ask AUra About Documents
              </button>
              <a
                href="https://www.au.bank.in/"
                target="_blank"
                rel="noopener noreferrer"
                className="aura-btn aura-btn--primary"
                style={{ textDecoration: 'none' }}
              >
                <span>Official Portal</span>
                <ExternalLink size={14} />
              </a>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
