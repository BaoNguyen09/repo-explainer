import { useEffect, useState } from 'react';
import { config } from '../../config/api';
import { getDistinctId } from '../../config/analytics';
import './UsageNotice.css';

interface Usage {
  level: 'ok' | 'low' | 'busy' | 'reached' | 'paused';
  remaining: number;
  /** Ready to show. Null when the visitor has plenty left. */
  message: string | null;
}

interface UsageNoticeProps {
  /** The notice reads the visitor's share again each time this value changes. */
  refreshKey?: unknown;
  /** Also show a quiet count while the visitor has plenty left. */
  showRemaining?: boolean;
}

/** Tells visitors how much of today's free share is left, before they run out. */
export function UsageNotice({ refreshKey, showRemaining = false }: UsageNoticeProps) {
  const [usage, setUsage] = useState<Usage | null>(null);

  useEffect(() => {
    let cancelled = false;
    const distinctId = getDistinctId();
    const query = distinctId ? `?distinct_id=${encodeURIComponent(distinctId)}` : '';
    fetch(`${config.apiUrl}/usage${query}`)
      .then((res) => (res.ok ? (res.json() as Promise<Usage>) : null))
      .then((next) => {
        if (!cancelled && next) setUsage(next);
      })
      .catch(() => {
        // The notice is optional. The server still enforces the limit.
      });
    return () => {
      cancelled = true;
    };
  }, [refreshKey]);

  if (!usage) return null;
  if (usage.message) {
    return (
      <p className={`usage-notice usage-notice-${usage.level}`} role="status">
        {usage.message}
      </p>
    );
  }
  if (!showRemaining) return null;
  return <p className="usage-count">{usage.remaining} messages left today</p>;
}
