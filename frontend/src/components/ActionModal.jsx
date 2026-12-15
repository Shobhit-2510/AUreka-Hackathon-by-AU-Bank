import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Info,
  Search,
  ShieldCheck,
  UserCheck,
  X,
} from 'lucide-react';

const DISCOVERY_SEARCH_TOPICS = [
  'What savings accounts are available?',
  'What are the benefits of a fixed deposit?',
  'How can I apply for a personal loan?',
  'What documents are required to open an account?',
];

/**
 * Lightweight accessible modal for Top Navbar actions (Search, Demo Login, Open Account Info).
 * Operates strictly in-app with no external redirects or real credential collection.
 */
export default function ActionModal({
  modalType,
  onClose,
  recentQuestions,
  suggestedQuestions,
  onSelectQuestion,
  demoUser,
  onDemoLogin,
  onDemoLogout,
}) {
  const [query, setQuery] = useState('');
  const [customerName, setCustomerName] = useState('');
  const [demoIdentifier, setDemoIdentifier] = useState('');
  const [loginError, setLoginError] = useState('');

  useEffect(() => {
    if (!modalType) return;
    setLoginError('');
    if (modalType === 'search') {
      setQuery('');
    }
  }, [modalType]);

  const searchableItems = useMemo(() => {
    const combined = [
      ...recentQuestions,
      ...suggestedQuestions,
      ...DISCOVERY_SEARCH_TOPICS,
    ];
    const unique = Array.from(new Set(combined));
    if (!query.trim()) return unique;
    const q = query.trim().toLowerCase();
    return unique.filter((item) => item.toLowerCase().includes(q));
  }, [recentQuestions, suggestedQuestions, query]);

  if (!modalType) return null;

  const trimmedQuery = query.trim();

  const handleDemoLoginSubmit = (event) => {
    event.preventDefault();
    const cleanedName = customerName.trim();
    const cleanedId = demoIdentifier.trim();

    if (cleanedName.length < 2) {
      setLoginError('Please enter your display name (at least 2 characters).');
      return;
    }

    if (!cleanedId) {
      setLoginError('Please enter a demo Customer ID or email address.');
      return;
    }

    if (cleanedId.includes('@')) {
      const emailOk = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanedId);
      if (!emailOk) {
        setLoginError('Please enter a valid demo email address.');
        return;
      }
    } else if (cleanedId.length < 4) {
      setLoginError('Demo Customer ID must be at least 4 characters.');
      return;
    }

    setLoginError('');
    onDemoLogin?.({ name: cleanedName, identifier: cleanedId });
    setCustomerName('');
    setDemoIdentifier('');
  };

  const handleCancelLogin = () => {
    setCustomerName('');
    setDemoIdentifier('');
    setLoginError('');
    onClose();
  };

  return (
    <div
      className="aura-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="aura-modal-heading"
      onClick={onClose}
    >
      <div
        className="aura-modal"
        style={modalType === 'open-account' ? { maxWidth: 540 } : undefined}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="aura-modal__header">
          <h2 id="aura-modal-heading" className="aura-modal__title">
            {modalType === 'search' && 'Smart Banking Search'}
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
                aria-label="Search banking products, services, and questions"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </div>

            <div className="aura-suggested-list" style={{ maxHeight: 260, overflowY: 'auto' }}>
              {trimmedQuery && (
                <button
                  type="button"
                  className="aura-suggested-item"
                  style={{
                    background: 'var(--aura-black)',
                    color: '#ffffff',
                    borderColor: 'var(--aura-black)',
                  }}
                  onClick={() => {
                    onSelectQuestion(trimmedQuery);
                    onClose();
                  }}
                >
                  <span>Ask AUra: &ldquo;{trimmedQuery}&rdquo;</span>
                </button>
              )}

              {searchableItems.length === 0 ? (
                <p style={{ margin: '8px 0', color: 'var(--aura-text-muted)', fontSize: 13 }}>
                  No matching preset topics. Click above to ask AUra directly!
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
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14, fontSize: 13.5 }}>
            <div
              style={{
                display: 'flex',
                gap: 10,
                alignItems: 'flex-start',
                padding: '10px 12px',
                borderRadius: 10,
                background: 'var(--aura-grey-light)',
                border: '1px solid var(--aura-border-grey)',
                color: 'var(--aura-text-secondary)',
              }}
            >
              <ShieldCheck
                size={18}
                style={{ color: 'var(--aura-black)', flexShrink: 0, marginTop: 2 }}
              />
              <span>
                <strong>Demo Login Preview:</strong> For this hackathon prototype, this
                in-app flow simulates a session preview only and does not authenticate a
                real AU Bank account. Do not enter real banking passwords, PINs, or OTPs.
              </span>
            </div>

            {demoUser ? (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                <div
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    padding: '12px 14px',
                    borderRadius: 10,
                    background: 'var(--aura-grey-surface)',
                    border: '1px solid var(--aura-border-grey)',
                  }}
                >
                  <UserCheck size={18} style={{ color: 'var(--aura-black)', flexShrink: 0 }} />
                  <div>
                    <div style={{ fontWeight: 700, color: 'var(--aura-black)' }}>
                      Signed in as {demoUser.name} (Demo Mode)
                    </div>
                    <div style={{ fontSize: 12.5, color: 'var(--aura-text-muted)' }}>
                      Demo ID: {demoUser.identifier}
                    </div>
                  </div>
                </div>

                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10 }}>
                  <button
                    type="button"
                    className="aura-btn aura-btn--outline"
                    onClick={() => onDemoLogout?.()}
                  >
                    Sign Out Demo
                  </button>
                  <button
                    type="button"
                    className="aura-btn aura-btn--primary"
                    onClick={onClose}
                  >
                    Close
                  </button>
                </div>
              </div>
            ) : (
              <form
                onSubmit={handleDemoLoginSubmit}
                noValidate
                style={{ display: 'flex', flexDirection: 'column', gap: 12 }}
              >
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                  <label
                    htmlFor="aura-demo-name"
                    style={{ fontWeight: 600, fontSize: 13, color: 'var(--aura-black)' }}
                  >
                    Full Name
                  </label>
                  <input
                    id="aura-demo-name"
                    type="text"
                    autoFocus
                    placeholder="e.g., Aarav Sharma"
                    value={customerName}
                    onChange={(e) => setCustomerName(e.target.value)}
                    style={{
                      padding: '9px 12px',
                      borderRadius: 8,
                      border: '1px solid var(--aura-border-grey)',
                      fontSize: 13.5,
                      color: 'var(--aura-text)',
                      background: 'var(--aura-white)',
                    }}
                  />
                </div>

                <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                  <label
                    htmlFor="aura-demo-identifier"
                    style={{ fontWeight: 600, fontSize: 13, color: 'var(--aura-black)' }}
                  >
                    Demo Customer ID or Email
                  </label>
                  <input
                    id="aura-demo-identifier"
                    type="text"
                    placeholder="e.g., DEMO-AU-1042 or name@example.com"
                    value={demoIdentifier}
                    onChange={(e) => setDemoIdentifier(e.target.value)}
                    style={{
                      padding: '9px 12px',
                      borderRadius: 8,
                      border: '1px solid var(--aura-border-grey)',
                      fontSize: 13.5,
                      color: 'var(--aura-text)',
                      background: 'var(--aura-white)',
                    }}
                  />
                </div>

                {loginError && (
                  <div
                    role="alert"
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 8,
                      padding: '8px 10px',
                      borderRadius: 8,
                      background: 'var(--aura-danger-bg)',
                      border: '1px solid var(--aura-danger-border)',
                      color: 'var(--aura-danger)',
                      fontSize: 12.5,
                    }}
                  >
                    <AlertCircle size={15} style={{ flexShrink: 0 }} />
                    <span>{loginError}</span>
                  </div>
                )}

                <div
                  style={{
                    display: 'flex',
                    justifyContent: 'flex-end',
                    gap: 10,
                    flexWrap: 'wrap',
                    marginTop: 4,
                  }}
                >
                  <button
                    type="button"
                    className="aura-btn aura-btn--outline"
                    onClick={onClose}
                  >
                    Close
                  </button>
                  <button
                    type="button"
                    className="aura-btn aura-btn--outline"
                    onClick={handleCancelLogin}
                  >
                    Cancel
                  </button>
                  <button type="submit" className="aura-btn aura-btn--primary">
                    Continue in Demo Mode
                  </button>
                </div>
              </form>
            )}
          </div>
        )}

        {modalType === 'open-account' && (
          <div
            style={{
              display: 'flex',
              flexDirection: 'column',
              gap: 12,
              fontSize: 13.5,
              maxHeight: '72vh',
              overflowY: 'auto',
            }}
          >
            <div
              style={{
                display: 'flex',
                gap: 8,
                alignItems: 'flex-start',
                padding: '9px 12px',
                borderRadius: 10,
                background: 'var(--aura-grey-light)',
                border: '1px solid var(--aura-border-grey)',
                color: 'var(--aura-text-secondary)',
                fontSize: 12.5,
              }}
            >
              <Info size={16} style={{ color: 'var(--aura-black)', flexShrink: 0, marginTop: 2 }} />
              <span>
                <strong>Informational Demo Preview:</strong> This panel provides an in-app
                overview only. Live account submission is not enabled here, and no personal
                or identity information is collected.
              </span>
            </div>

            <p style={{ margin: 0, color: 'var(--aura-text-secondary)' }}>
              Explore verified savings account categories available in AUra&apos;s discovery
              reference and ask AUra Assistant for official eligibility criteria and KYC
              document requirements.
            </p>

            <div
              style={{
                padding: '10px 12px',
                borderRadius: 10,
                background: 'var(--aura-grey-surface)',
                border: '1px solid var(--aura-border-grey)',
              }}
            >
              <div style={{ fontWeight: 700, color: 'var(--aura-black)', marginBottom: 6 }}>
                Available Account Categories
              </div>
              <ul style={{ margin: 0, paddingLeft: 18, color: 'var(--aura-text)' }}>
                <li style={{ marginBottom: 4 }}>
                  <strong>AU Value Savings Account:</strong> ₹10,000 Average Monthly Balance
                  (Urban Branches) or ₹5,000 AMB (Core Branches)
                </li>
                <li>
                  <strong>AU BSBDA Savings Account:</strong> No minimum balance requirement
                </li>
              </ul>
            </div>

            <div
              style={{
                padding: '10px 12px',
                borderRadius: 10,
                background: 'var(--aura-grey-surface)',
                border: '1px solid var(--aura-border-grey)',
              }}
            >
              <div style={{ fontWeight: 700, color: 'var(--aura-black)', marginBottom: 4 }}>
                Eligibility &amp; Document Information
              </div>
              <p style={{ margin: 0, color: 'var(--aura-text-secondary)', fontSize: 12.8 }}>
                Exact eligibility rules and accepted KYC documents depend on the account
                variant and are fetched from official AU Bank sources via the backend RAG
                service. Ask AUra below to view verified requirements.
              </p>
            </div>

            <div
              style={{
                padding: '10px 12px',
                borderRadius: 10,
                background: 'var(--aura-grey-surface)',
                border: '1px solid var(--aura-border-grey)',
              }}
            >
              <div style={{ fontWeight: 700, color: 'var(--aura-black)', marginBottom: 6 }}>
                Step-by-Step Overview
              </div>
              <ol style={{ margin: 0, paddingLeft: 18, color: 'var(--aura-text)', fontSize: 12.8 }}>
                <li style={{ marginBottom: 3 }}>
                  Compare savings account categories and balance rules.
                </li>
                <li style={{ marginBottom: 3 }}>
                  Ask AUra Assistant for verified eligibility and required KYC documents.
                </li>
                <li>
                  Complete account verification through AU Bank&apos;s official onboarding
                  channels when ready.
                </li>
              </ol>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 10, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="aura-btn aura-btn--outline"
                onClick={() => {
                  onSelectQuestion('What documents are required to open an AU savings account?');
                  onClose();
                }}
              >
                <CheckCircle2 size={15} />
                <span>Ask AUra About Documents</span>
              </button>
              <button
                type="button"
                className="aura-btn aura-btn--primary"
                onClick={onClose}
              >
                Close
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
