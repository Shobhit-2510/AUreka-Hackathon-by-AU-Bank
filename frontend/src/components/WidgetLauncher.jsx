import React, { forwardRef } from 'react';
import { X } from 'lucide-react';

/**
 * Circular floating chatbot launcher button with white three-dot message icon.
 */
const WidgetLauncher = forwardRef(function WidgetLauncher(
  {
    isOpen,
    onToggle,
    launcherLabel = 'Chat with AUra',
    position = 'bottom-right',
    primaryColor = '#713B8E',
  },
  ref
) {
  return (
    <div
      className={`aura-launcher-wrap aura-launcher-wrap--${
        position === 'bottom-left' ? 'bottom-left' : 'bottom-right'
      }`}
    >
      {!isOpen && (
        <span className="aura-launcher-tooltip" aria-hidden="true">
          {launcherLabel}
        </span>
      )}

      <button
        ref={ref}
        type="button"
        className={`aura-launcher-btn ${isOpen ? 'aura-launcher-btn--open' : ''}`}
        style={{ backgroundColor: primaryColor }}
        onClick={onToggle}
        aria-label={launcherLabel}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        title={launcherLabel}
      >
        {isOpen ? (
          <X size={24} strokeWidth={2.2} aria-hidden="true" />
        ) : (
          <svg
            width="28"
            height="28"
            viewBox="0 0 28 28"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            aria-hidden="true"
          >
            <path
              d="M5 7.5C5 5.84315 6.34315 4.5 8 4.5H20C21.6569 4.5 23 5.84315 23 7.5V16.5C23 18.1569 21.6569 19.5 20 19.5H12.2L7.4 23.2C6.75 23.7 5.8 23.24 5.8 22.42V19.4C5.3 18.85 5 17.75 5 16.5V7.5Z"
              fill="#FFFFFF"
            />
            <circle cx="10" cy="12" r="1.45" fill={primaryColor} />
            <circle cx="14" cy="12" r="1.45" fill={primaryColor} />
            <circle cx="18" cy="12" r="1.45" fill={primaryColor} />
          </svg>
        )}
      </button>
    </div>
  );
});

export default WidgetLauncher;
