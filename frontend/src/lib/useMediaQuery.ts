import { useEffect, useState } from 'react';

/**
 * Tracks whether a CSS media query currently matches and updates on viewport changes.
 */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState<boolean>(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return false;
    }
    return window.matchMedia(query).matches;
  });

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return;
    }
    const mql = window.matchMedia(query);
    const onChange = (e: MediaQueryListEvent) => setMatches(e.matches);
    // sync in the next frame so ssr/initial hydration stays consistent
    const rafId = window.requestAnimationFrame(() => setMatches(mql.matches));
    mql.addEventListener('change', onChange);
    return () => {
      window.cancelAnimationFrame(rafId);
      mql.removeEventListener('change', onChange);
    };
  }, [query]);

  return matches;
}
