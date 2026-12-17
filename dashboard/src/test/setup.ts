import { afterEach } from 'vitest';
import { cleanup } from '@testing-library/react';

if (typeof Element !== 'undefined' && !Element.prototype.scrollIntoView) {
  // jsdom does not lay out pages; scrolling is a browser-only no-op here.
  Element.prototype.scrollIntoView = function scrollIntoView() {};
}

afterEach(() => {
  cleanup();
  // Dashboard selections live in the URL; start every test unlinked.
  if (typeof window !== 'undefined') window.history.replaceState(null, '', '/');
});
