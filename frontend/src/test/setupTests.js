import '@testing-library/jest-dom/vitest';
import { vi } from 'vitest';

// Provide safe default stubs in jsdom for browser APIs not implemented natively
if (typeof window !== 'undefined' && !window.HTMLElement.prototype.scrollIntoView) {
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
}
