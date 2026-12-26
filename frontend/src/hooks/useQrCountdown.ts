import { useEffect, useRef, useState } from 'react';

interface UseQrCountdownOptions {
  active: boolean;
  expiresAt?: number | null;
  expiresIn?: number | null;
  onExpire?: () => void;
}

/**
 * Tracks live second-by-second countdown for a Telegram QR login session using
 * server `expires_at` timestamps or initial `expires_in` seconds without resetting
 * total progress on subsequent poll updates.
 */
export function useQrCountdown({ active, expiresAt, expiresIn, onExpire }: UseQrCountdownOptions) {
  const [tickNow, setTickNow] = useState<number>(() => Date.now());
  const [anchor, setAnchor] = useState<{ deadlineMs: number; totalSecs: number; sessionId: number }>({
    deadlineMs: 0,
    totalSecs: 30,
    sessionId: 0,
  });
  const expiredNotifiedRef = useRef<boolean>(false);
  const onExpireRef = useRef(onExpire);
  const sessionCounterRef = useRef<number>(0);
  const lastExpiresAtRef = useRef<number | null>(null);

  useEffect(() => {
    onExpireRef.current = onExpire;
  }, [onExpire]);

  useEffect(() => {
    if (!active) {
      expiredNotifiedRef.current = false;
      lastExpiresAtRef.current = null;
      return;
    }

    const now = Date.now();
    // only re-anchor when the server sends a meaningfully different deadline
    const expAtMs = typeof expiresAt === 'number' && expiresAt > 0 ? expiresAt * 1000 : null;
    const isNewAbs =
      expAtMs !== null &&
      (lastExpiresAtRef.current === null || Math.abs(expAtMs - lastExpiresAtRef.current) > 2000);

    if (lastExpiresAtRef.current === null || isNewAbs) {
      sessionCounterRef.current += 1;
      const targetDeadline =
        expAtMs ?? now + ((typeof expiresIn === 'number' && expiresIn > 0 ? expiresIn : 30) * 1000);
      lastExpiresAtRef.current = targetDeadline;
      expiredNotifiedRef.current = false;
      const ttl = Math.max(1, Math.ceil((targetDeadline - now) / 1000));
      setAnchor({ deadlineMs: targetDeadline, totalSecs: ttl, sessionId: sessionCounterRef.current });
      setTickNow(now);
    }

    const timer = setInterval(() => {
      const currentNow = Date.now();
      setTickNow(currentNow);
      const deadline = lastExpiresAtRef.current || 0;
      // small grace buffer so we don't refresh a split second before the server expires it
      if (deadline > 0 && currentNow >= deadline + 1500 && !expiredNotifiedRef.current) {
        expiredNotifiedRef.current = true;
        onExpireRef.current?.();
      }
    }, 500);

    return () => clearInterval(timer);
  }, [active, expiresAt, expiresIn]);

  const remainingSecs =
    active && anchor.deadlineMs > 0 ? Math.max(0, Math.ceil((anchor.deadlineMs - tickNow) / 1000)) : 0;
  const totalSecs = Math.max(remainingSecs, anchor.totalSecs || 30);
  const progressPct = totalSecs > 0 ? Math.min(100, Math.max(0, (remainingSecs / totalSecs) * 100)) : 0;

  return { remainingSecs, totalSecs, progressPct };
}
