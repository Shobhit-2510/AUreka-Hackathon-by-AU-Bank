import React from 'react';
import { Menu, Search } from 'lucide-react';

/**
 * Top AU Bank Navigation Bar.
 * Intentionally omits Personal, Business, SME, or NRI navigation links per specification.
 */
export default function Navbar({
  copy,
  onToggleSidebar,
  onOpenSearch,
  onOpenPortalModal,
  onBrandClick,
}) {
  return (
    <header className="aura-navbar" role="banner">
      <div className="aura-navbar__left">
        <button
          type="button"
          className="aura-navbar__menu-btn"
          onClick={onToggleSidebar}
          aria-label="Toggle navigation sidebar"
        >
          <Menu size={18} />
        </button>

        <button
          type="button"
          className="aura-navbar__brand"
          onClick={onBrandClick}
          aria-label="AU Bank AUra Assistant Home"
        >
          <span className="aura-au-badge aura-au-badge--md" aria-hidden="true">
            AU
          </span>
          <span className="aura-navbar__brand-text">{copy.brandName}</span>
        </button>
      </div>

      <nav className="aura-navbar__actions" aria-label="Primary actions">
        <button
          type="button"
          className="aura-navbar__icon-btn"
          onClick={onOpenSearch}
          aria-label={copy.searchAria}
          title={copy.searchAria}
        >
          <Search size={19} strokeWidth={2} />
        </button>

        <button
          type="button"
          className="aura-btn aura-btn--outline"
          onClick={() => onOpenPortalModal('login')}
        >
          {copy.login}
        </button>

        <button
          type="button"
          className="aura-btn aura-btn--primary"
          onClick={() => onOpenPortalModal('open-account')}
        >
          {copy.openAccount}
        </button>
      </nav>
    </header>
  );
}
