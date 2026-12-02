import { useEffect, useRef, useState } from '../vendor/preact-htm.js';
import { cached, forget } from './api.js';
import { go, setSession, forgetProfile } from './store.js';

/**
 * Load data for a screen. Shows the last copy straight away (so Back is
 * instant), then refreshes it from the server.
 *   const { data, error, reload, setData } = useLoad('/home', api.home)
 */
export function useLoad(cacheKey, fetcher, deps = [cacheKey]) {
  const [data, setData] = useState(() => cached(cacheKey) || null);
  const [error, setError] = useState(null);
  const [tick, setTick] = useState(0);
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);
  useEffect(() => {
    let current = true;
    setError(null);
    const c = cached(cacheKey);
    setData(c || null);
    fetcher().then(
      (d) => { if (current && alive.current) setData(d); },
      (err) => {
        if (!current || !alive.current) return;
        if (err.status === 401) { signedOut(); return; }
        setError(err);
      },
    );
    return () => { current = false; };
  }, [...deps, tick]);
  return { data, error, setData, reload: () => setTick((t) => t + 1) };
}

/** The session ended (expired or logged out elsewhere): back to the picker. */
export function signedOut() {
  forget();
  forgetProfile();
  setSession(null);
  go('/who', { replace: true });
}

/** Put the scroll position back where it was when returning to a screen. */
const scrollMemory = new Map();
export function useScrollMemory(key, ready) {
  useEffect(() => {
    if (!ready) return;
    const y = scrollMemory.get(key);
    window.scrollTo(0, y || 0);
    return () => { scrollMemory.set(key, window.scrollY); };
  }, [key, ready]);
}
