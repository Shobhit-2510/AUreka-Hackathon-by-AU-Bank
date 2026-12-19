import React, { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, Globe } from 'lucide-react';
import { SUPPORTED_LANGUAGES } from '../utils/i18n.js';

/**
 * Language selection dropdown supporting English, Hindi, and Hinglish.
 */
export default function LanguageSelector({
  language,
  onChange,
  openSignal = 0,
  highlighted = false,
}) {
  const [isOpen, setIsOpen] = useState(false);
  const containerRef = useRef(null);

  useEffect(() => {
    if (openSignal > 0) {
      setIsOpen(true);
    }
  }, [openSignal]);

  useEffect(() => {
    const getEventRoot = () => containerRef.current?.getRootNode?.() || document;

    const handleOutsideClick = (event) => {
      const container = containerRef.current;
      if (!container) return;
      const path = typeof event.composedPath === 'function' ? event.composedPath() : [];
      if (path.includes(container) || container.contains(event.target)) {
        return;
      }
      setIsOpen(false);
    };

    const handleEscape = (event) => {
      if (event.key === 'Escape' && isOpen) {
        event.stopPropagation();
        setIsOpen(false);
      }
    };

    const rootNode = getEventRoot();
    rootNode.addEventListener('mousedown', handleOutsideClick);
    if (rootNode !== document) {
      document.addEventListener('mousedown', handleOutsideClick);
    }
    rootNode.addEventListener('keydown', handleEscape);
    return () => {
      rootNode.removeEventListener('mousedown', handleOutsideClick);
      if (rootNode !== document) {
        document.removeEventListener('mousedown', handleOutsideClick);
      }
      rootNode.removeEventListener('keydown', handleEscape);
    };
  }, [isOpen]);

  const current =
    SUPPORTED_LANGUAGES.find((item) => item.code === language) || SUPPORTED_LANGUAGES[0];

  const handleSelect = (code) => {
    onChange(code);
    setIsOpen(false);
  };

  return (
    <div className="aura-lang-selector" ref={containerRef}>
      <button
        type="button"
        className="aura-lang-trigger"
        style={
          highlighted
            ? {
                boxShadow: '0 0 0 3px rgba(255, 255, 255, 0.55)',
              }
            : undefined
        }
        onClick={() => setIsOpen((prev) => !prev)}
        aria-haspopup="listbox"
        aria-expanded={isOpen}
        aria-label="Select conversation language"
      >
        <Globe size={16} strokeWidth={2} />
        <span>{current.label}</span>
        <ChevronDown size={15} strokeWidth={2.2} />
      </button>

      {isOpen && (
        <div
          className="aura-lang-menu"
          role="listbox"
          aria-label="Supported languages"
        >
          {SUPPORTED_LANGUAGES.map((item) => {
            const selected = item.code === language;
            return (
              <button
                key={item.code}
                type="button"
                role="option"
                aria-selected={selected}
                className={`aura-lang-option ${
                  selected ? 'aura-lang-option--selected' : ''
                }`}
                onClick={() => handleSelect(item.code)}
              >
                <div>
                  <div>{item.label}</div>
                  {item.nativeHint !== item.label && (
                    <div className="aura-lang-option__sub">{item.nativeHint}</div>
                  )}
                </div>
                {selected && <Check size={15} />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
