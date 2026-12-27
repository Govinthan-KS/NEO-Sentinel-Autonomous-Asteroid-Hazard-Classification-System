import { useEffect, useState, useMemo, useCallback, useRef } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import { Navbar } from '@/components/layout/Navbar';
import { Footer } from '@/components/layout/Footer';
import { AnimatedBackground } from '@/components/layout/AnimatedBackground';
import { GlassCard } from '@/components/ui/GlassCard';
import { PaginationControls } from '@/components/ui/PaginationControls';
import { ExportMenu } from '@/components/ui/ExportMenu';
import { Select } from '@/components/ui/Select';
import { Switch } from '@/components/ui/Switch';
import { NumberInput } from '@/components/ui/NumberInput';
import {
  ActivityChart,
  type ActivityTrendPoint,
  type DayWindow,
} from '@/components/dashboard/ActivityChart';
import { showSuccessToast, showWarningToast, showInfoToast } from '@/utils/toast';
import { RefreshCw, Copy, AlertTriangle, Lock, Globe, ShieldCheck, Clock } from 'lucide-react';
import { useAuth } from '@/context/AuthContext';
import { authenticatedFetch } from '@/lib/authFetch';

type FreshnessState = 'idle' | 'loading' | 'fresh' | 'stale' | 'unavailable';

interface SectionMeta {
  state: FreshnessState;
  updatedAt: string | null;
  errorMessage?: string | null;
}

interface FetchResult<T> {
  status: number;
  data: T | null;
  stale: boolean;
  updatedAt: string | null;
  errorCode?: string | null;
}

const FOCUS_STALE_MS = 60_000;
const REQUEST_TIMEOUT_MS = 25_000;

function formatUpdatedTimestamp(iso: string | null): string {
  if (!iso) return '';
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '';
  return parsed.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function FreshnessBadge({
  meta,
  testId,
}: {
  meta: SectionMeta;
  testId?: string;
}) {
  if (meta.state === 'loading' || meta.state === 'idle') {
    return (
      <span
        data-testid={testId}
        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[rgba(90,200,250,0.08)] border border-[rgba(90,200,250,0.22)] text-[11px] font-mono text-primary-bright"
      >
        <span className="w-1.5 h-1.5 rounded-full bg-primary-bright animate-pulse" />
        Syncing...
      </span>
    );
  }
  if (meta.state === 'fresh') {
    const timeStr = formatUpdatedTimestamp(meta.updatedAt);
    return (
      <span
        data-testid={testId}
        data-freshness="fresh"
        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[rgba(90,200,250,0.1)] border border-[rgba(90,200,250,0.28)] text-[11px] font-mono text-primary-bright"
      >
        <span className="w-1.5 h-1.5 rounded-full bg-primary-bright" />
        Fresh{timeStr ? ` · Updated ${timeStr}` : ''}
      </span>
    );
  }
  if (meta.state === 'stale') {
    const timeStr = formatUpdatedTimestamp(meta.updatedAt);
    return (
      <span
        data-testid={testId}
        data-freshness="stale"
        className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[rgba(255,180,84,0.14)] border border-[rgba(255,180,84,0.45)] text-[11px] font-mono text-anomaly-amber font-semibold"
      >
        <Clock size={11} />
        Stale Cache{timeStr ? ` · Last updated ${timeStr}` : ''}
      </span>
    );
  }
  return (
    <span
      data-testid={testId}
      data-freshness="unavailable"
      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-[rgba(255,84,112,0.12)] border border-[rgba(255,84,112,0.38)] text-[11px] font-mono text-hazard-red font-semibold"
    >
      <AlertTriangle size={11} />
      Unavailable
    </span>
  );
}

async function fetchDashboardEndpoint<T>(
  path: string,
  expectArray: boolean,
  signal: AbortSignal,
  expectedUserId: string
): Promise<FetchResult<T>> {
  const baseUrl = import.meta.env.VITE_API_BASE_URL || 'http://localhost:7860';
  const combinedSignal = AbortSignal.any([signal, AbortSignal.timeout(REQUEST_TIMEOUT_MS)]);
  const response = await authenticatedFetch(`${baseUrl}/dashboard/${path}`, {
    signal: combinedSignal,
    cache: 'no-store',
    expectedUserId,
    retryOn401: true,
  });

  const stale = response.headers.get('X-Telemetry-Stale') === 'true';
  const updatedAt = response.headers.get('X-Telemetry-Updated-At') || new Date().toISOString();

  if (!response.ok) {
    const errBody = await response.json().catch(() => null);
    return {
      status: response.status,
      data: null,
      stale,
      updatedAt: null,
      errorCode: errBody?.error || null,
    };
  }

  let data: unknown;
  try {
    data = await response.json();
  } catch {
    return { status: 502, data: null, stale: false, updatedAt: null, errorCode: 'invalid_json' };
  }

  const shapeValid = expectArray
    ? Array.isArray(data)
    : data !== null && typeof data === 'object' && !Array.isArray(data);
  if (!shapeValid) {
    return { status: 502, data: null, stale: false, updatedAt: null, errorCode: 'invalid_shape' };
  }

  return { status: response.status, data: data as T, stale, updatedAt };
}

export function Dashboard() {
  const { userId, loading: authLoading } = useAuth();
  const activeUserIdRef = useRef<string | null>(userId);

  // Keep ref updated silently without triggering unnecessary full reloads on token refresh.
  activeUserIdRef.current = userId;

  // --- Public Platform Analytics state ---
  const [publicLoading, setPublicLoading] = useState(true);
  const [publicRefreshing, setPublicRefreshing] = useState(false);
  const [publicError, setPublicError] = useState<string | null>(null);
  const [publicDays, setPublicDays] = useState<DayWindow>(30);
  const [publicTrendsLoading, setPublicTrendsLoading] = useState(true);

  const [summary, setSummary] = useState<any>(null);
  const [summaryMeta, setSummaryMeta] = useState<SectionMeta>({ state: 'loading', updatedAt: null });

  const [publicTrends, setPublicTrends] = useState<ActivityTrendPoint[]>([]);
  const [publicTrendsMeta, setPublicTrendsMeta] = useState<SectionMeta>({ state: 'loading', updatedAt: null });

  const [champion, setChampion] = useState<any>(null);
  const [championMeta, setChampionMeta] = useState<SectionMeta>({ state: 'loading', updatedAt: null });

  const [leaderboard, setLeaderboard] = useState<any[]>([]);
  const [leaderboardMeta, setLeaderboardMeta] = useState<SectionMeta>({ state: 'loading', updatedAt: null });

  // --- Private Prediction Activity state ---
  const [privateLoading, setPrivateLoading] = useState(false);
  const [privateRefreshing, setPrivateRefreshing] = useState(false);
  const [privateDays, setPrivateDays] = useState<DayWindow>(30);
  const [privateTrendsLoading, setPrivateTrendsLoading] = useState(false);

  const [personalSummary, setPersonalSummary] = useState<any>(null);
  const [personalSummaryMeta, setPersonalSummaryMeta] = useState<SectionMeta>({ state: 'idle', updatedAt: null });

  const [personalTrends, setPersonalTrends] = useState<ActivityTrendPoint[]>([]);
  const [personalTrendsMeta, setPersonalTrendsMeta] = useState<SectionMeta>({ state: 'idle', updatedAt: null });

  const [recent, setRecent] = useState<any[]>([]);
  const [recentMeta, setRecentMeta] = useState<SectionMeta>({ state: 'idle', updatedAt: null });
  const [recentAuthExpired, setRecentAuthExpired] = useState(false);

  // --- Request sequencing & cancellation refs ---
  const publicSeqRef = useRef(0);
  const publicAbortRef = useRef<AbortController | null>(null);
  const publicTrendsSeqRef = useRef(0);
  const publicTrendsAbortRef = useRef<AbortController | null>(null);
  const championSeqRef = useRef(0);
  const championAbortRef = useRef<AbortController | null>(null);
  const leaderboardSeqRef = useRef(0);
  const leaderboardAbortRef = useRef<AbortController | null>(null);
  const lastPublicSyncRef = useRef<number>(0);

  const privateSeqRef = useRef(0);
  const privateAbortRef = useRef<AbortController | null>(null);
  const privateTrendsSeqRef = useRef(0);
  const privateTrendsAbortRef = useRef<AbortController | null>(null);
  const lastPrivateSyncRef = useRef<number>(0);

  // --- Leaderboard Filters & Pagination ---
  const [lbSearch, setLbSearch] = useState('');
  const [lbMinRoc, setLbMinRoc] = useState<number | ''>('');
  const [lbPromotedOnly, setLbPromotedOnly] = useState(false);
  const [lbPage, setLbPage] = useState(1);
  const [lbRows, setLbRows] = useState(10);

  // --- Private Prediction History Filters & Pagination ---
  const [recVerdict, setRecVerdict] = useState('ALL');
  const [recAnomaly, setRecAnomaly] = useState('ALL');
  const [recMinConf, setRecMinConf] = useState<number | ''>('');
  const [recPage, setRecPage] = useState(1);
  const [recRows, setRecRows] = useState(10);

  const copyToClipboard = (text: string, type: string) => {
    navigator.clipboard.writeText(text);
    showInfoToast('Copied to Clipboard', `${type} copied successfully.`);
  };

  // --- Platform section individual loaders (authenticated) ---
  const fetchChampionOnly = useCallback(async (forceRefresh = false) => {
    const reqUserId = activeUserIdRef.current;
    if (!reqUserId) return;
    championAbortRef.current?.abort();
    const controller = new AbortController();
    championAbortRef.current = controller;
    const seq = ++championSeqRef.current;

    setChampionMeta((prev) => ({
      ...prev,
      state: prev.state === 'fresh' || prev.state === 'stale' ? prev.state : 'loading',
    }));

    try {
      const res = await fetchDashboardEndpoint<any>(
        forceRefresh ? 'champion?refresh=true' : 'champion',
        false,
        controller.signal,
        reqUserId
      );
      if (controller.signal.aborted || seq !== championSeqRef.current || activeUserIdRef.current !== reqUserId) return;
      if (res.data) {
        setChampion(res.data);
        setChampionMeta({
          state: res.stale ? 'stale' : 'fresh',
          updatedAt: res.updatedAt,
          errorMessage: null,
        });
      } else {
        setChampion(null);
        setChampionMeta({
          state: 'unavailable',
          updatedAt: null,
          errorMessage: 'MLflow champion registry metrics are temporarily unavailable.',
        });
      }
    } catch {
      if (controller.signal.aborted || seq !== championSeqRef.current || activeUserIdRef.current !== reqUserId) return;
      setChampion(null);
      setChampionMeta({
        state: 'unavailable',
        updatedAt: null,
        errorMessage: 'MLflow champion registry metrics are temporarily unavailable.',
      });
    }
  }, []);

  const fetchLeaderboardOnly = useCallback(async (forceRefresh = false) => {
    const reqUserId = activeUserIdRef.current;
    if (!reqUserId) return;
    leaderboardAbortRef.current?.abort();
    const controller = new AbortController();
    leaderboardAbortRef.current = controller;
    const seq = ++leaderboardSeqRef.current;

    setLeaderboardMeta((prev) => ({
      ...prev,
      state: prev.state === 'fresh' || prev.state === 'stale' ? prev.state : 'loading',
    }));

    try {
      const res = await fetchDashboardEndpoint<any[]>(
        forceRefresh ? 'leaderboard?refresh=true' : 'leaderboard',
        true,
        controller.signal,
        reqUserId
      );
      if (controller.signal.aborted || seq !== leaderboardSeqRef.current || activeUserIdRef.current !== reqUserId) return;
      if (res.data) {
        setLeaderboard(res.data);
        setLeaderboardMeta({
          state: res.stale ? 'stale' : 'fresh',
          updatedAt: res.updatedAt,
          errorMessage: null,
        });
      } else {
        setLeaderboard([]);
        setLeaderboardMeta({
          state: 'unavailable',
          updatedAt: null,
          errorMessage: 'Model Leaderboard Unavailable',
        });
      }
    } catch {
      if (controller.signal.aborted || seq !== leaderboardSeqRef.current || activeUserIdRef.current !== reqUserId) return;
      setLeaderboard([]);
      setLeaderboardMeta({
        state: 'unavailable',
        updatedAt: null,
        errorMessage: 'Model Leaderboard Unavailable',
      });
    }
  }, []);

  const fetchPublicTrends = useCallback(async (daysWindow: DayWindow) => {
    const reqUserId = activeUserIdRef.current;
    if (!reqUserId) return;
    publicTrendsAbortRef.current?.abort();
    const controller = new AbortController();
    publicTrendsAbortRef.current = controller;
    const seq = ++publicTrendsSeqRef.current;
    setPublicTrendsLoading(true);

    try {
      const res = await fetchDashboardEndpoint<ActivityTrendPoint[]>(
        `trends?days=${daysWindow}`,
        true,
        controller.signal,
        reqUserId
      );
      if (controller.signal.aborted || seq !== publicTrendsSeqRef.current || activeUserIdRef.current !== reqUserId) return;
      if (res.data) {
        setPublicTrends(res.data);
        setPublicTrendsMeta({ state: 'fresh', updatedAt: res.updatedAt });
      } else {
        setPublicTrends([]);
        setPublicTrendsMeta({
          state: 'unavailable',
          updatedAt: null,
          errorMessage: 'Platform activity trend telemetry is temporarily unavailable.',
        });
      }
    } catch {
      if (controller.signal.aborted || seq !== publicTrendsSeqRef.current || activeUserIdRef.current !== reqUserId) return;
      setPublicTrends([]);
      setPublicTrendsMeta({
        state: 'unavailable',
        updatedAt: null,
        errorMessage: 'Platform activity trend telemetry is temporarily unavailable.',
      });
    } finally {
      if (seq === publicTrendsSeqRef.current && activeUserIdRef.current === reqUserId) {
        setPublicTrendsLoading(false);
      }
    }
  }, []);

  const fetchPublicAnalytics = useCallback(
    async (reqUserId: string, options: { isManualRefresh?: boolean; daysWindow?: DayWindow } = {}) => {
      if (!reqUserId) return;
      const { isManualRefresh = false, daysWindow = publicDays } = options;
      publicAbortRef.current?.abort();
      const controller = new AbortController();
      publicAbortRef.current = controller;
      const seq = ++publicSeqRef.current;

      if (isManualRefresh) {
        setPublicRefreshing(true);
      }
      setPublicError(null);
      setPublicTrendsLoading(true);

      const suffix = isManualRefresh ? '?refresh=true' : '';
      const [sumRes, trendsRes, champRes, lbRes] = await Promise.allSettled([
        fetchDashboardEndpoint<any>('summary', false, controller.signal, reqUserId),
        fetchDashboardEndpoint<ActivityTrendPoint[]>(`trends?days=${daysWindow}`, true, controller.signal, reqUserId),
        fetchDashboardEndpoint<any>(`champion${suffix}`, false, controller.signal, reqUserId),
        fetchDashboardEndpoint<any[]>(`leaderboard${suffix}`, true, controller.signal, reqUserId),
      ]);

      if (controller.signal.aborted || seq !== publicSeqRef.current || activeUserIdRef.current !== reqUserId) return;

      const unwrap = <T,>(r: PromiseSettledResult<FetchResult<T>>) =>
        r.status === 'fulfilled' ? r.value : null;

      const s = unwrap(sumRes);
      const t = unwrap(trendsRes);
      const c = unwrap(champRes);
      const l = unwrap(lbRes);

      if (s?.data) {
        setSummary(s.data);
        setSummaryMeta({ state: 'fresh', updatedAt: s.updatedAt });
      } else {
        setSummary(null);
        setSummaryMeta({ state: 'unavailable', updatedAt: null });
      }

      if (t?.data) {
        setPublicTrends(t.data);
        setPublicTrendsMeta({ state: 'fresh', updatedAt: t.updatedAt });
      } else {
        setPublicTrends([]);
        setPublicTrendsMeta({
          state: 'unavailable',
          updatedAt: null,
          errorMessage: 'Platform activity trend telemetry is temporarily unavailable.',
        });
      }

      if (c?.data) {
        setChampion(c.data);
        setChampionMeta({ state: c.stale ? 'stale' : 'fresh', updatedAt: c.updatedAt });
      } else {
        setChampion(null);
        setChampionMeta({
          state: 'unavailable',
          updatedAt: null,
          errorMessage: 'MLflow champion registry metrics are temporarily unavailable.',
        });
      }

      if (l?.data) {
        setLeaderboard(l.data);
        setLeaderboardMeta({ state: l.stale ? 'stale' : 'fresh', updatedAt: l.updatedAt });
      } else {
        setLeaderboard([]);
        setLeaderboardMeta({
          state: 'unavailable',
          updatedAt: null,
          errorMessage: 'Model Leaderboard Unavailable',
        });
      }

      const allRejected = [sumRes, trendsRes, champRes, lbRes].every((r) => r.status === 'rejected');
      if (allRejected) {
        setPublicError('Unable to reach backend telemetry endpoints. Retry once the service is awake.');
      }

      lastPublicSyncRef.current = Date.now();
      setPublicLoading(false);
      setPublicTrendsLoading(false);
      setPublicRefreshing(false);

      if (isManualRefresh) {
        const degraded = [
          !s?.data && 'Summary',
          !t?.data && 'Activity Chart',
          (!c?.data || c.stale) && 'Champion',
          (!l?.data || l.stale) && 'Leaderboard',
        ].filter(Boolean) as string[];

        if (degraded.length === 0) {
          showSuccessToast('Platform Analytics Synced', 'Platform telemetry and model metrics updated.');
        } else {
          showWarningToast('Partial Platform Sync', `Unavailable or stale: ${degraded.join(', ')}`);
        }
      }
    },
    [publicDays]
  );

  // --- Private section loaders with strict identity & sequence isolation ---
  const clearPrivateState = useCallback(() => {
    privateAbortRef.current?.abort();
    privateTrendsAbortRef.current?.abort();
    privateSeqRef.current += 1;
    privateTrendsSeqRef.current += 1;
    setPersonalSummary(null);
    setPersonalSummaryMeta({ state: 'idle', updatedAt: null });
    setPersonalTrends([]);
    setPersonalTrendsMeta({ state: 'idle', updatedAt: null });
    setRecent([]);
    setRecentMeta({ state: 'idle', updatedAt: null });
    setRecentAuthExpired(false);
    setPrivateLoading(false);
    setPrivateTrendsLoading(false);
    setPrivateRefreshing(false);
  }, []);

  const fetchPrivateTrends = useCallback(
    async (reqUserId: string, daysWindow: DayWindow) => {
      if (!reqUserId) return;

      privateTrendsAbortRef.current?.abort();
      const controller = new AbortController();
      privateTrendsAbortRef.current = controller;
      const seq = ++privateTrendsSeqRef.current;
      setPrivateTrendsLoading(true);

      try {
        const res = await fetchDashboardEndpoint<ActivityTrendPoint[]>(
          `my/trends?days=${daysWindow}`,
          true,
          controller.signal,
          reqUserId
        );
        if (
          controller.signal.aborted ||
          seq !== privateTrendsSeqRef.current ||
          activeUserIdRef.current !== reqUserId
        ) {
          return;
        }
        if (res.data) {
          setPersonalTrends(res.data);
          setPersonalTrendsMeta({ state: 'fresh', updatedAt: res.updatedAt });
        } else if (res.status === 401 || res.status === 403) {
          setPersonalTrends([]);
          setRecentAuthExpired(true);
          setPersonalTrendsMeta({ state: 'unavailable', updatedAt: null, errorMessage: 'Session expired. Please sign in again.' });
        } else if (res.status === 404) {
          setPersonalTrends([]);
          setPersonalTrendsMeta({
            state: 'unavailable',
            updatedAt: null,
            errorMessage: 'Personal activity trend endpoint awaits the authorized backend release.',
          });
        } else {
          setPersonalTrends([]);
          setPersonalTrendsMeta({
            state: 'unavailable',
            updatedAt: null,
            errorMessage: 'Personal activity trend telemetry is temporarily unavailable.',
          });
        }
      } catch {
        if (
          controller.signal.aborted ||
          seq !== privateTrendsSeqRef.current ||
          activeUserIdRef.current !== reqUserId
        ) {
          return;
        }
        setPersonalTrends([]);
        setPersonalTrendsMeta({
          state: 'unavailable',
          updatedAt: null,
          errorMessage: 'Personal activity trend telemetry is temporarily unavailable.',
        });
      } finally {
        if (seq === privateTrendsSeqRef.current && activeUserIdRef.current === reqUserId) {
          setPrivateTrendsLoading(false);
        }
      }
    },
    []
  );

  const fetchPrivateAnalytics = useCallback(
    async (reqUserId: string, options: { isManualRefresh?: boolean; daysWindow?: DayWindow } = {}) => {
      if (!reqUserId) return;

      const { isManualRefresh = false, daysWindow = privateDays } = options;
      privateAbortRef.current?.abort();
      const controller = new AbortController();
      privateAbortRef.current = controller;
      const seq = ++privateSeqRef.current;

      if (isManualRefresh) {
        setPrivateRefreshing(true);
      } else {
        setPrivateLoading(true);
      }
      setPrivateTrendsLoading(true);
      setRecentAuthExpired(false);

      const [mySumRes, myTrendsRes, recentRes] = await Promise.allSettled([
        fetchDashboardEndpoint<any>('my/summary', false, controller.signal, reqUserId),
        fetchDashboardEndpoint<ActivityTrendPoint[]>(`my/trends?days=${daysWindow}`, true, controller.signal, reqUserId),
        fetchDashboardEndpoint<any[]>('recent?limit=50', true, controller.signal, reqUserId),
      ]);

      // Hard late-response isolation guard: discard immediately if aborted, superseded, or account changed.
      if (
        controller.signal.aborted ||
        seq !== privateSeqRef.current ||
        activeUserIdRef.current !== reqUserId
      ) {
        return;
      }

      const unwrap = <T,>(r: PromiseSettledResult<FetchResult<T>>) =>
        r.status === 'fulfilled' ? r.value : null;

      const ms = unwrap(mySumRes);
      const mt = unwrap(myTrendsRes);
      const rec = unwrap(recentRes);

      const authFailed =
        rec?.status === 401 ||
        rec?.status === 403 ||
        ms?.status === 401 ||
        ms?.status === 403 ||
        mt?.status === 401 ||
        mt?.status === 403;

      if (authFailed) {
        setRecentAuthExpired(true);
        setPersonalSummary(null);
        setPersonalSummaryMeta({ state: 'unavailable', updatedAt: null, errorMessage: 'Authentication required.' });
        setPersonalTrends([]);
        setPersonalTrendsMeta({ state: 'unavailable', updatedAt: null, errorMessage: 'Authentication required.' });
        setRecent([]);
        setRecentMeta({ state: 'unavailable', updatedAt: null, errorMessage: 'Authentication required.' });
        setPrivateLoading(false);
        setPrivateTrendsLoading(false);
        setPrivateRefreshing(false);
        return;
      }

      if (ms?.data) {
        setPersonalSummary(ms.data);
        setPersonalSummaryMeta({ state: 'fresh', updatedAt: ms.updatedAt });
      } else {
        setPersonalSummary(null);
        setPersonalSummaryMeta({
          state: 'unavailable',
          updatedAt: null,
          errorMessage:
            ms?.status === 404
              ? 'Personal summary aggregation awaits the authorized backend release.'
              : 'Personal summary metrics are temporarily unavailable.',
        });
      }

      if (mt?.data) {
        setPersonalTrends(mt.data);
        setPersonalTrendsMeta({ state: 'fresh', updatedAt: mt.updatedAt });
      } else {
        setPersonalTrends([]);
        setPersonalTrendsMeta({
          state: 'unavailable',
          updatedAt: null,
          errorMessage:
            mt?.status === 404
              ? 'Personal activity trend endpoint awaits the authorized backend release.'
              : 'Personal activity trend telemetry is temporarily unavailable.',
        });
      }

      if (rec?.data) {
        setRecent(rec.data);
        setRecentMeta({ state: 'fresh', updatedAt: rec.updatedAt });
      } else {
        setRecent([]);
        setRecentMeta({
          state: 'unavailable',
          updatedAt: null,
          errorMessage: 'Private prediction history is temporarily unavailable.',
        });
      }

      lastPrivateSyncRef.current = Date.now();
      setPrivateLoading(false);
      setPrivateTrendsLoading(false);
      setPrivateRefreshing(false);

      if (isManualRefresh) {
        if (rec?.data && ms?.data && mt?.data) {
          showSuccessToast('Private Activity Synced', 'Your personal prediction metrics and history updated.');
        } else if (rec?.data) {
          showWarningToast('Partial Private Sync', 'Prediction history updated; some personal summary endpoints are unavailable.');
        } else {
          showWarningToast('Private Sync Failed', 'Unable to refresh your private prediction history.');
        }
      }
    },
    [privateDays]
  );

  // Authenticated lifecycle effect: keyed strictly on userId + authLoading (NOT token refresh churn!).
  useEffect(() => {
    if (authLoading) return;
    // Always purge prior account's private client state immediately on logout or account switch.
    clearPrivateState();
    publicAbortRef.current?.abort();
    publicTrendsAbortRef.current?.abort();
    championAbortRef.current?.abort();
    leaderboardAbortRef.current?.abort();

    if (userId) {
      void fetchPublicAnalytics(userId, { daysWindow: publicDays });
      void fetchPrivateAnalytics(userId, { daysWindow: privateDays });
    } else {
      setSummary(null);
      setPublicTrends([]);
      setChampion(null);
      setLeaderboard([]);
      setPublicLoading(false);
    }
    return () => {
      publicAbortRef.current?.abort();
      publicTrendsAbortRef.current?.abort();
      championAbortRef.current?.abort();
      leaderboardAbortRef.current?.abort();
      privateAbortRef.current?.abort();
      privateTrendsAbortRef.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId, authLoading]);

  // Tab visibility freshness: non-overlapping authenticated refresh only when returning after >60s.
  useEffect(() => {
    const handleVisibilityChange = () => {
      if (document.visibilityState !== 'visible') return;
      const currentUid = activeUserIdRef.current;
      if (!currentUid) return;
      const now = Date.now();
      if (!publicRefreshing && now - lastPublicSyncRef.current >= FOCUS_STALE_MS) {
        void fetchPublicAnalytics(currentUid, { isManualRefresh: false, daysWindow: publicDays });
      }
      if (!privateRefreshing && now - lastPrivateSyncRef.current >= FOCUS_STALE_MS) {
        void fetchPrivateAnalytics(currentUid, { isManualRefresh: false, daysWindow: privateDays });
      }
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => document.removeEventListener('visibilitychange', handleVisibilityChange);
  }, [fetchPublicAnalytics, fetchPrivateAnalytics, publicDays, privateDays, publicRefreshing, privateRefreshing]);

  const handlePublicDaysChange = (daysWindow: DayWindow) => {
    setPublicDays(daysWindow);
    void fetchPublicTrends(daysWindow);
  };

  const handlePrivateDaysChange = (daysWindow: DayWindow) => {
    setPrivateDays(daysWindow);
    if (userId) {
      void fetchPrivateTrends(userId, daysWindow);
    }
  };

  // --- Leaderboard filtering & pagination ---
  const filteredLeaderboard = useMemo(() => {
    const q = lbSearch.toLowerCase();
    const fullList = [...leaderboard];
    if (champion && !fullList.find((r) => r.run_id === champion.run_id)) {
      fullList.push({
        ...champion,
        display_name: champion.model_name || champion.run_name || 'Champion',
        run_date: champion.trained_date || new Date().toISOString(),
        is_champion: true,
      });
    }

    const lbWithChamp = fullList.map((item) => ({
      ...item,
      is_champion: item.is_champion || (champion && item.run_id === champion.run_id),
    }));

    const filtered = lbWithChamp.filter((item) => {
      const matchText =
        item.display_name?.toLowerCase().includes(q) || item.run_id?.toLowerCase().includes(q);
      const matchRoc = lbMinRoc === '' || (item.roc_auc != null && item.roc_auc >= Number(lbMinRoc));
      const matchPromoted = !lbPromotedOnly || item.is_champion;
      return matchText && matchRoc && matchPromoted;
    });
    return filtered.sort((a, b) => (b.is_champion ? 1 : 0) - (a.is_champion ? 1 : 0));
  }, [leaderboard, champion, lbSearch, lbMinRoc, lbPromotedOnly]);

  const paginatedLeaderboard = useMemo(() => {
    const start = (lbPage - 1) * lbRows;
    return filteredLeaderboard.slice(start, start + lbRows);
  }, [filteredLeaderboard, lbPage, lbRows]);

  const lbColumns = [
    { header: 'Model Name', key: 'display_name' },
    { header: 'Run ID', key: 'run_id' },
    { header: 'Run Date', key: 'run_date' },
    { header: 'Recall', key: 'recall' },
    { header: 'Precision', key: 'precision' },
    { header: 'F1', key: 'f1' },
    { header: 'ROC-AUC', key: 'roc_auc' },
    { header: 'Champion', key: 'is_champion' },
  ];

  // --- Private history filtering, pagination & clean scientific export rows ---
  const filteredRecent = useMemo(() => {
    return recent.filter((item) => {
      let matchVerdict = true;
      if (recVerdict === 'PHA') matchVerdict = item.is_hazardous === true;
      if (recVerdict === 'NON_PHA') matchVerdict = item.is_hazardous === false;

      let matchAnomaly = true;
      if (recAnomaly === 'YES') matchAnomaly = item.is_anomaly === true;
      if (recAnomaly === 'NO') matchAnomaly = item.is_anomaly === false;

      const matchConf =
        recMinConf === '' || (item.confidence != null && item.confidence * 100 >= Number(recMinConf));

      return matchVerdict && matchAnomaly && matchConf;
    });
  }, [recent, recVerdict, recAnomaly, recMinConf]);

  const paginatedRecent = useMemo(() => {
    const start = (recPage - 1) * recRows;
    return filteredRecent.slice(start, start + recRows);
  }, [filteredRecent, recPage, recRows]);

  const exportRecentRows = useMemo(
    () =>
      filteredRecent.map((item) => ({
        timestamp: item.timestamp,
        outcome: item.is_hazardous ? 'Predicted PHA' : 'Predicted non-PHA',
        confidence: item.confidence != null ? Number(item.confidence.toFixed(4)) : '',
        outlier_signal:
          item.is_anomaly == null ? 'Unavailable' : item.is_anomaly ? 'Anomaly' : 'Nominal',
        absolute_magnitude_h: item.absolute_magnitude_h,
        relative_velocity_kmph: item.relative_velocity_kmph,
        miss_distance_km: item.miss_distance_km,
        model_run_id: item.model_run_id ?? '',
      })),
    [filteredRecent]
  );

  const recColumns = [
    { header: 'Timestamp', key: 'timestamp' },
    { header: 'PHA Classification Outcome', key: 'outcome' },
    { header: 'Classification Confidence', key: 'confidence' },
    { header: 'Outlier Signal', key: 'outlier_signal' },
    { header: 'Absolute Magnitude (H)', key: 'absolute_magnitude_h' },
    { header: 'Velocity (km/h)', key: 'relative_velocity_kmph' },
    { header: 'Miss Distance (km)', key: 'miss_distance_km' },
    { header: 'Model Run ID', key: 'model_run_id' },
  ];

  useEffect(() => setLbPage(1), [lbSearch, lbMinRoc, lbPromotedOnly]);
  useEffect(() => setRecPage(1), [recVerdict, recAnomaly, recMinConf]);

  const degradedPublicSections = useMemo(() => {
    return [
      summaryMeta.state === 'unavailable' && 'Global Summary',
      publicTrendsMeta.state === 'unavailable' && 'Global Activity',
      (championMeta.state === 'unavailable' || championMeta.state === 'stale') &&
        `Champion (${championMeta.state})`,
      (leaderboardMeta.state === 'unavailable' || leaderboardMeta.state === 'stale') &&
        `Leaderboard (${leaderboardMeta.state})`,
    ].filter(Boolean) as string[];
  }, [summaryMeta.state, publicTrendsMeta.state, championMeta.state, leaderboardMeta.state]);

  return (
    <div className="relative min-h-screen flex flex-col">
      <AnimatedBackground />
      <Navbar />

      <main className="flex-grow relative z-10 max-w-[1320px] mx-auto w-full px-6 md:px-10 py-11 pb-[100px] flex flex-col gap-10">
        {/* Page Header */}
        <div className="flex items-center justify-between flex-wrap gap-4">
          <div>
            <div className="font-mono text-[11px] tracking-[0.14em] text-[#c7d3ee] uppercase mb-1.5">
              Operations &amp; Telemetry
            </div>
            <h1 className="text-[28px] font-bold m-0 text-[#eef3ff]">Live Dashboard</h1>
          </div>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => {
                if (userId) {
                  void fetchPublicAnalytics(userId, { isManualRefresh: true });
                  void fetchPrivateAnalytics(userId, { isManualRefresh: true });
                }
              }}
              className={`inline-flex items-center gap-2 px-3.5 py-2 rounded-xl bg-gradient-to-br from-[rgba(90,200,250,0.12)] to-[rgba(163,230,53,0.06)] border border-[rgba(150,190,255,0.22)] text-xs font-mono text-[#c7d3ee] hover:text-white hover:border-[rgba(150,190,255,0.45)] transition-all ${
                publicRefreshing || privateRefreshing ? 'opacity-60 cursor-wait' : ''
              }`}
              title="Refresh All Telemetry"
            >
              <RefreshCw
                size={15}
                className={publicRefreshing || privateRefreshing ? 'animate-spin text-primary-bright' : ''}
              />
              Refresh All
            </button>
          </div>
        </div>

        {/* ===================================================================
            SECTION 1: PLATFORM ANALYTICS (AUTHENTICATED SHARED AGGREGATES)
            =================================================================== */}
        <section
          aria-labelledby="platform-analytics-heading"
          data-testid="platform-analytics-section"
          className="flex flex-col gap-6"
        >
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[rgba(150,190,255,0.14)] pb-4">
            <div>
              <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-[rgba(90,200,250,0.1)] border border-[rgba(90,200,250,0.28)] font-mono text-[10px] tracking-[0.12em] uppercase text-primary-bright mb-2">
                <Globe size={12} /> Platform Scope
              </div>
              <h2 id="platform-analytics-heading" className="text-[22px] font-bold m-0 text-[#eef3ff]">
                Platform Analytics
              </h2>
              <p className="text-xs text-[#8fa3c8] mt-1 mb-0">
                Privacy-safe aggregate prediction counts, platform activity trends, and MLflow experiment leaderboard — no individual user records.
              </p>
            </div>
            <button
              type="button"
              onClick={() => userId && void fetchPublicAnalytics(userId, { isManualRefresh: true })}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[rgba(150,190,255,0.06)] border border-[rgba(150,190,255,0.2)] text-xs font-mono text-[#c7d3ee] hover:text-white hover:border-primary transition-colors"
            >
              <RefreshCw size={13} className={publicRefreshing ? 'animate-spin text-primary-bright' : ''} />
              Refresh Platform
            </button>
          </div>

          {publicError && (
            <GlassCard className="p-6 border-hazard-red/50 bg-hazard-red/10 text-hazard-red flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div>
                <h3 className="font-bold mb-1">Platform Telemetry Unreachable</h3>
                <p className="text-sm opacity-90 m-0">{publicError}</p>
              </div>
              <button
                type="button"
                onClick={() => userId && void fetchPublicAnalytics(userId, { isManualRefresh: true })}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-hazard-red/20 border border-hazard-red/50 text-xs font-mono text-[#eef3ff] hover:bg-hazard-red/30 transition-colors shrink-0"
              >
                <RefreshCw size={13} /> Retry
              </button>
            </GlassCard>
          )}

          {!publicLoading && !publicError && degradedPublicSections.length > 0 && (
            <GlassCard
              data-testid="public-degraded-banner"
              className="p-4 sm:p-5 border-[rgba(255,180,84,0.4)] bg-[rgba(255,180,84,0.08)] flex flex-col sm:flex-row sm:items-center justify-between gap-3"
            >
              <div className="flex items-start gap-3">
                <AlertTriangle size={18} className="text-anomaly-amber shrink-0 mt-0.5" />
                <div>
                  <h3 className="font-bold text-anomaly-amber text-sm m-0 mb-0.5">
                    Partial Platform Telemetry Degradation
                  </h3>
                  <p className="text-xs text-[#eef3ff]/90 m-0">
                    Affected sections: {degradedPublicSections.join(', ')}. Other dashboard sections remain operational.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => userId && void fetchPublicAnalytics(userId, { isManualRefresh: true })}
                className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg bg-[rgba(255,180,84,0.16)] border border-[rgba(255,180,84,0.4)] text-xs font-mono font-semibold text-anomaly-amber hover:bg-[rgba(255,180,84,0.26)] transition-colors shrink-0"
              >
                <RefreshCw size={13} /> Retry Platform Sync
              </button>
            </GlassCard>
          )}

          {publicLoading && !publicError ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 animate-pulse">
              {[0, 1, 2, 3].map((k) => (
                <div
                  key={k}
                  className="h-[112px] rounded-2xl bg-[rgba(120,170,255,0.06)] border border-[rgba(150,190,255,0.14)]"
                />
              ))}
            </div>
          ) : (
            !publicError && (
              <>
                {/* Public Aggregate Stat Cards */}
                <motion.div
                  className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4"
                  initial={{ opacity: 0, y: 12 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.3 }}
                >
                  <GlassCard className="px-6 py-5 border-[rgba(150,190,255,0.16)]">
                    <div className="text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase mb-2">
                      Global Predictions Served
                    </div>
                    <div
                      className="font-mono text-[26px] font-semibold text-text-primary"
                      data-testid="public-total-predictions"
                    >
                      {summaryMeta.state !== 'unavailable' && summary?.total_predictions != null
                        ? summary.total_predictions.toLocaleString()
                        : '—'}
                    </div>
                    <div className="text-[12px] text-[#8fa3c8] mt-1.5">Aggregate platform total</div>
                  </GlassCard>

                  <GlassCard className="px-6 py-5 border-[rgba(150,190,255,0.16)]">
                    <div className="text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase mb-2">
                      Global Predicted PHA Rate
                    </div>
                    <div className="font-mono text-[26px] font-semibold text-hazard-red">
                      {summaryMeta.state !== 'unavailable' && summary?.hazard_rate != null
                        ? `${(summary.hazard_rate * 100).toFixed(1)}%`
                        : '—'}
                    </div>
                    <div className="text-[12px] text-[#8fa3c8] mt-1.5">Share of Predicted PHA outcomes</div>
                  </GlassCard>

                  <GlassCard className="px-6 py-5 border-[rgba(150,190,255,0.16)]">
                    <div className="text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase mb-2">
                      Global Anomaly Rate
                    </div>
                    <div className="font-mono text-[26px] font-semibold text-anomaly-amber">
                      {summaryMeta.state !== 'unavailable' && summary?.anomaly_rate != null
                        ? `${(summary.anomaly_rate * 100).toFixed(1)}%`
                        : '—'}
                    </div>
                    <div className="text-[12px] text-[#8fa3c8] mt-1.5">Isolation Forest outlier flags</div>
                  </GlassCard>

                  <GlassCard className="px-6 py-5 border-[rgba(150,190,255,0.16)]">
                    <div className="text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase mb-2">
                      Active Serving Run
                    </div>
                    <div className="font-mono text-[14px] font-semibold text-primary-bright truncate mt-1">
                      {summaryMeta.state !== 'unavailable' && summary?.current_model_run_id
                        ? summary.current_model_run_id.substring(0, 8)
                        : '—'}
                    </div>
                    <div className="text-[12px] text-[#8fa3c8] mt-1.5">Loaded champion run ID</div>
                  </GlassCard>
                </motion.div>

                {/* Global Prediction Activity Chart */}
                <ActivityChart
                  testId="public-activity-chart"
                  title="Global Prediction Activity"
                  subtitle={`Daily UTC aggregate predictions across all platform traffic (last ${publicDays} days)`}
                  data={publicTrends}
                  days={publicDays}
                  onDaysChange={handlePublicDaysChange}
                  loading={publicTrendsLoading}
                  unavailable={publicTrendsMeta.state === 'unavailable'}
                  unavailableMessage={publicTrendsMeta.errorMessage || undefined}
                  emptyMessage={`No global prediction activity recorded in the last ${publicDays} days.`}
                  onRetry={() => void fetchPublicTrends(publicDays)}
                />

                {/* Champion Model Card (Always visible with explicit Fresh / Stale / Unavailable state) */}
                <div
                  data-testid="champion-card"
                  className="p-6 sm:p-7 rounded-[20px] bg-gradient-to-br from-[rgba(90,200,250,0.1)] to-[rgba(163,230,53,0.05)] border border-[rgba(150,190,255,0.2)] shadow-[0_0_40px_rgba(90,200,250,0.06)]"
                >
                  <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
                    <div className="text-[11px] font-mono tracking-[0.1em] text-accent-lime uppercase">
                      Champion Model · MLflow Registry
                    </div>
                    <div className="flex items-center gap-2">
                      <FreshnessBadge meta={championMeta} testId="champion-freshness" />
                      <button
                        type="button"
                        onClick={() => void fetchChampionOnly(true)}
                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-[rgba(150,190,255,0.08)] border border-[rgba(150,190,255,0.2)] text-[11px] font-mono text-[#c7d3ee] hover:text-white hover:border-primary transition-colors"
                      >
                        <RefreshCw size={11} /> Retry
                      </button>
                    </div>
                  </div>

                  {championMeta.state === 'unavailable' || !champion ? (
                    <div className="p-5 rounded-xl border border-dashed border-[rgba(255,180,84,0.35)] bg-[rgba(255,180,84,0.06)] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                      <span className="text-xs font-mono text-anomaly-amber">
                        {championMeta.errorMessage || 'MLflow champion metrics are currently unavailable.'}
                      </span>
                      <button
                        type="button"
                        onClick={() => void fetchChampionOnly(true)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[rgba(255,180,84,0.16)] border border-[rgba(255,180,84,0.4)] text-xs font-mono text-anomaly-amber hover:bg-[rgba(255,180,84,0.25)] transition-colors shrink-0"
                      >
                        <RefreshCw size={12} /> Retry Champion
                      </button>
                    </div>
                  ) : (
                    <>
                      <div className="flex items-center justify-between flex-wrap gap-5">
                        <div className="flex items-center gap-4">
                          <div className="w-[46px] h-[46px] rounded-xl bg-[rgba(163,230,53,0.14)] border border-[rgba(163,230,53,0.4)] flex items-center justify-center shrink-0">
                            <svg width="22" height="22" viewBox="0 0 22 22">
                              <path
                                d="M11 1l3 6 6.5 1-4.7 4.6 1.1 6.5L11 16l-5.9 3.1 1.1-6.5L1.5 8l6.5-1z"
                                fill="var(--accent-bright)"
                              />
                            </svg>
                          </div>
                          <div>
                            <div className="font-mono text-lg font-semibold text-text-primary flex items-center gap-2">
                              {champion.run_name || champion.model_name || 'Unknown'}
                              {champion.version && (
                                <span className="text-xs px-2 py-0.5 rounded-full bg-[rgba(90,200,250,0.12)] border border-[rgba(90,200,250,0.3)] text-primary-bright">
                                  v{champion.version}
                                </span>
                              )}
                              {champion.run_id && (
                                <button
                                  type="button"
                                  onClick={() => copyToClipboard(champion.run_id, 'Champion Run ID')}
                                  className="p-1 rounded bg-[rgba(150,190,255,0.08)] hover:bg-[rgba(150,190,255,0.2)] border border-transparent hover:border-[rgba(150,190,255,0.3)] text-[#5c6f94] hover:text-[#eef3ff] transition-all"
                                  title="Copy Run ID"
                                >
                                  <Copy size={14} />
                                </button>
                              )}
                            </div>
                            {championMeta.state === 'stale' && (
                              <div className="text-[11px] font-mono text-anomaly-amber mt-1">
                                Serving last cached MLflow snapshot while upstream registry recovers.
                              </div>
                            )}
                          </div>
                        </div>

                        <div className="flex gap-7 flex-wrap">
                          <div>
                            <div className="text-[11px] text-[#c7d3ee] mb-1">Recall</div>
                            <div className="font-mono text-[17px] font-semibold text-primary-bright">
                              {champion.recall != null ? champion.recall.toFixed(4) : '—'}
                            </div>
                          </div>
                          <div>
                            <div className="text-[11px] text-[#c7d3ee] mb-1">F1</div>
                            <div className="font-mono text-[17px] font-semibold text-primary-bright">
                              {champion.f1 != null ? champion.f1.toFixed(4) : '—'}
                            </div>
                          </div>
                          <div>
                            <div className="text-[11px] text-[#c7d3ee] mb-1">ROC-AUC</div>
                            <div className="font-mono text-[17px] font-semibold text-primary-bright">
                              {champion.roc_auc != null ? champion.roc_auc.toFixed(4) : '—'}
                            </div>
                          </div>
                        </div>
                      </div>

                      <div className="flex gap-3.5 mt-5 flex-wrap">
                        <div className="flex items-center gap-2 px-3.5 py-2 rounded-full bg-[rgba(150,190,255,0.08)] border border-[rgba(150,190,255,0.18)] text-xs text-[#c7d3ee]">
                          Trained <span className="font-mono text-[#eef3ff]">{champion.days_since_trained ?? 0}d ago</span>
                          {champion.trained_date ? ` · ${new Date(champion.trained_date).toLocaleDateString()}` : ''}
                        </div>
                        <div className="flex items-center gap-2 px-3.5 py-2 rounded-full bg-[rgba(255,180,84,0.08)] border border-[rgba(255,180,84,0.3)] text-xs text-[#eef3ff]">
                          <span className="w-1.5 h-1.5 rounded-full bg-anomaly-amber" />
                          Last benchmark run <span className="font-mono">{champion.days_since_last_challenge ?? 0}d ago</span>
                        </div>
                      </div>
                    </>
                  )}
                </div>

                {/* Model Leaderboard Table */}
                <GlassCard className="p-6 sm:p-7 overflow-hidden flex flex-col" data-testid="leaderboard-card">
                  <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
                    <div className="flex flex-wrap items-center gap-3">
                      <h3 className="text-base font-bold m-0 text-[#eef3ff]">Model Leaderboard</h3>
                      <FreshnessBadge meta={leaderboardMeta} testId="leaderboard-freshness" />
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void fetchLeaderboardOnly(true)}
                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[rgba(150,190,255,0.06)] border border-[rgba(150,190,255,0.2)] text-xs font-mono text-[#c7d3ee] hover:text-white hover:border-primary transition-colors"
                      >
                        <RefreshCw size={12} /> Retry
                      </button>
                      <ExportMenu
                        data={filteredLeaderboard}
                        columns={lbColumns}
                        filename="leaderboard_export"
                        title="Model Leaderboard Export"
                      />
                    </div>
                  </div>

                  {/* Leaderboard Filters */}
                  <div className="flex flex-wrap gap-4 mb-5 p-4 rounded-xl bg-[rgba(150,190,255,0.03)] border border-[rgba(150,190,255,0.1)] items-end">
                    <div className="flex flex-col gap-1.5">
                      <span className="text-[10px] uppercase tracking-wider text-[#5c6f94] font-semibold">Search Name</span>
                      <input
                        type="text"
                        placeholder="e.g. RandomForest"
                        value={lbSearch}
                        onChange={(e) => setLbSearch(e.target.value)}
                        className="bg-[rgba(12,16,28,0.6)] backdrop-blur-md border border-[rgba(150,190,255,0.2)] rounded-lg px-3.5 py-2 text-[13px] text-[#eef3ff] font-mono focus:border-primary-bright outline-none w-56 shadow-inner transition-colors hover:border-[rgba(90,200,250,0.5)] placeholder:text-[#5c6f94]"
                      />
                    </div>
                    <div className="flex flex-col gap-1.5">
                      <span className="text-[10px] uppercase tracking-wider text-[#5c6f94] font-semibold">Min ROC-AUC</span>
                      <NumberInput
                        step={0.01}
                        placeholder="0.00"
                        value={lbMinRoc}
                        onChange={setLbMinRoc}
                        className="w-36"
                      />
                    </div>
                    <div className="flex items-center h-[36px] px-2 gap-2 cursor-pointer mb-0.5">
                      <Switch checked={lbPromotedOnly} onChange={setLbPromotedOnly} label="Champion Only" />
                    </div>
                  </div>

                  {leaderboardMeta.state === 'unavailable' ? (
                    <div className="p-6 text-center text-anomaly-amber font-mono text-sm border border-dashed border-[rgba(255,180,84,0.3)] rounded-xl flex flex-col items-center gap-3">
                      <span>Model Leaderboard Unavailable</span>
                      <button
                        type="button"
                        onClick={() => void fetchLeaderboardOnly(true)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[rgba(255,180,84,0.14)] border border-[rgba(255,180,84,0.35)] text-xs font-mono text-anomaly-amber hover:bg-[rgba(255,180,84,0.25)] transition-colors"
                      >
                        <RefreshCw size={12} /> Retry Leaderboard
                      </button>
                    </div>
                  ) : filteredLeaderboard.length === 0 ? (
                    <div className="p-6 text-center text-[#c7d3ee] font-mono text-sm border border-dashed border-[rgba(150,190,255,0.2)] rounded-xl">
                      No models found matching criteria.
                    </div>
                  ) : (
                    <div className="overflow-x-auto w-full">
                      <table className="w-full text-left border-collapse">
                        <thead>
                          <tr className="border-b border-[rgba(150,190,255,0.15)]">
                            <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase">Model</th>
                            <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase">Run Date</th>
                            <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase text-right">Recall</th>
                            <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase text-right">Precision</th>
                            <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase text-right">F1</th>
                            <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase text-right">ROC-AUC</th>
                            <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase text-center">Promoted</th>
                          </tr>
                        </thead>
                        <tbody>
                          {paginatedLeaderboard.map((row) => (
                            <tr
                              key={row.run_id}
                              className="border-b border-[rgba(150,190,255,0.06)] hover:bg-[rgba(150,190,255,0.03)] transition-colors"
                            >
                              <td className="p-2.5 text-[13px] font-semibold text-[#eef3ff]">
                                {row.display_name}
                                <div className="font-mono text-[11px] text-[#c7d3ee] font-normal mt-0.5">
                                  {row.run_id?.substring(0, 8)}
                                </div>
                              </td>
                              <td className="p-2.5 font-mono text-xs text-[#c7d3ee]">
                                {new Date(row.run_date).toLocaleDateString()}
                              </td>
                              <td className="p-2.5 font-mono text-[13px] text-right text-[#eef3ff]">
                                {row.recall?.toFixed(4) ?? '—'}
                              </td>
                              <td className="p-2.5 font-mono text-[13px] text-right text-[#eef3ff]">
                                {row.precision?.toFixed(4) ?? '—'}
                              </td>
                              <td className="p-2.5 font-mono text-[13px] text-right text-[#eef3ff]">
                                {row.f1?.toFixed(4) ?? '—'}
                              </td>
                              <td className="p-2.5 font-mono text-[13px] text-right text-[#eef3ff]">
                                {row.roc_auc?.toFixed(4) ?? '—'}
                              </td>
                              <td className="p-2.5 text-center">
                                {row.is_champion ? (
                                  <span className="inline-block px-2.5 py-[3px] rounded-full bg-[rgba(163,230,53,0.14)] border border-[rgba(163,230,53,0.4)] text-accent-bright text-[11px] font-mono">
                                    CHAMPION
                                  </span>
                                ) : (
                                  <span className="text-[11px] text-[#5c6f94]">—</span>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {leaderboardMeta.state !== 'unavailable' && filteredLeaderboard.length > 0 && (
                    <PaginationControls
                      totalRows={filteredLeaderboard.length}
                      rowsPerPage={lbRows}
                      currentPage={lbPage}
                      onPageChange={setLbPage}
                      onRowsPerPageChange={(v) => {
                        setLbRows(v);
                        setLbPage(1);
                      }}
                    />
                  )}
                </GlassCard>
              </>
            )
          )}
        </section>

        {/* ===================================================================
            SECTION 2: PRIVATE PREDICTION ACTIVITY (STRICTLY OWNERSHIP-SCOPED)
            =================================================================== */}
        <section
          aria-labelledby="private-analytics-heading"
          data-testid="private-analytics-section"
          className="flex flex-col gap-6 pt-2"
        >
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-[rgba(150,190,255,0.14)] pb-4">
            <div>
              <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-[rgba(163,230,53,0.1)] border border-[rgba(163,230,53,0.3)] font-mono text-[10px] tracking-[0.12em] uppercase text-accent-bright mb-2">
                <ShieldCheck size={12} /> Private Account Scope
              </div>
              <h2 id="private-analytics-heading" className="text-[22px] font-bold m-0 text-[#eef3ff]">
                Private Prediction Activity
              </h2>
              <p className="text-xs text-[#8fa3c8] mt-1 mb-0">
                Ownership-scoped summary metrics, personal activity chart, prediction history, and private exports for your signed-in account only.
              </p>
            </div>
            {userId && (
              <button
                type="button"
                onClick={() => void fetchPrivateAnalytics(userId, { isManualRefresh: true })}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[rgba(150,190,255,0.06)] border border-[rgba(150,190,255,0.2)] text-xs font-mono text-[#c7d3ee] hover:text-white hover:border-primary transition-colors"
              >
                <RefreshCw size={13} className={privateRefreshing ? 'animate-spin text-primary-bright' : ''} />
                Refresh Private
              </button>
            )}
          </div>

          {authLoading ? (
            <GlassCard className="p-8 text-center font-mono text-xs text-[#8fa3c8] animate-pulse">
              Restoring account session...
            </GlassCard>
          ) : !userId || recentAuthExpired ? (
            <GlassCard className="p-8 text-center border border-dashed border-[rgba(150,190,255,0.25)] flex flex-col items-center gap-3">
              <Lock size={22} className="text-primary-bright" />
              <p className="text-sm text-[#c7d3ee] font-mono m-0">
                {recentAuthExpired
                  ? 'Your session expired. Sign in again to view your private prediction analytics and history.'
                  : 'Sign in to view your private prediction history.'}
              </p>
              <Link
                to="/login"
                className="inline-flex items-center px-5 py-2 rounded-full bg-[rgba(90,200,250,0.16)] border border-[rgba(90,200,250,0.4)] text-xs font-mono font-semibold text-[#eef3ff] hover:bg-[rgba(90,200,250,0.25)] transition-colors"
              >
                Sign In
              </Link>
            </GlassCard>
          ) : (
            <>
              {/* Personal Summary Cards (strictly from /dashboard/my/summary) */}
              {privateLoading ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 animate-pulse">
                  {[0, 1, 2, 3].map((k) => (
                    <div
                      key={k}
                      className="h-[112px] rounded-2xl bg-[rgba(120,170,255,0.06)] border border-[rgba(150,190,255,0.14)]"
                    />
                  ))}
                </div>
              ) : personalSummaryMeta.state === 'unavailable' ? (
                <GlassCard
                  data-testid="private-summary-unavailable"
                  className="p-5 border-[rgba(255,180,84,0.35)] bg-[rgba(255,180,84,0.06)] flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                >
                  <div className="text-xs font-mono text-anomaly-amber">
                    {personalSummaryMeta.errorMessage || 'Personal summary metrics are temporarily unavailable.'}
                  </div>
                  <button
                    type="button"
                    onClick={() => void fetchPrivateAnalytics(userId, { isManualRefresh: true })}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[rgba(255,180,84,0.16)] border border-[rgba(255,180,84,0.4)] text-xs font-mono text-anomaly-amber hover:bg-[rgba(255,180,84,0.25)] transition-colors shrink-0"
                  >
                    <RefreshCw size={12} /> Retry
                  </button>
                </GlassCard>
              ) : (
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4" data-testid="private-summary-cards">
                  <GlassCard className="px-6 py-5 border-[rgba(163,230,53,0.2)]">
                    <div className="text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase mb-2">
                      My Predictions
                    </div>
                    <div
                      className="font-mono text-[26px] font-semibold text-text-primary"
                      data-testid="private-total-predictions"
                    >
                      {personalSummary?.total_predictions != null
                        ? personalSummary.total_predictions.toLocaleString()
                        : '0'}
                    </div>
                    <div className="text-[12px] text-[#8fa3c8] mt-1.5">Ownership-scoped total</div>
                  </GlassCard>

                  <GlassCard className="px-6 py-5 border-[rgba(163,230,53,0.2)]">
                    <div className="text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase mb-2">
                      My Predicted PHA
                    </div>
                    <div className="font-mono text-[26px] font-semibold text-hazard-red">
                      {personalSummary?.predicted_pha_count != null
                        ? personalSummary.predicted_pha_count.toLocaleString()
                        : '0'}
                    </div>
                    <div className="text-[12px] text-[#8fa3c8] mt-1.5">
                      {personalSummary?.total_predictions > 0
                        ? `${(personalSummary.hazard_rate * 100).toFixed(1)}% of your runs`
                        : 'No runs recorded yet'}
                    </div>
                  </GlassCard>

                  <GlassCard className="px-6 py-5 border-[rgba(163,230,53,0.2)]">
                    <div className="text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase mb-2">
                      My Anomaly Flags
                    </div>
                    <div className="font-mono text-[26px] font-semibold text-anomaly-amber">
                      {personalSummary?.anomaly_count != null
                        ? personalSummary.anomaly_count.toLocaleString()
                        : '0'}
                    </div>
                    <div className="text-[12px] text-[#8fa3c8] mt-1.5">
                      {personalSummary?.total_predictions > 0
                        ? `${(personalSummary.anomaly_rate * 100).toFixed(1)}% Isolation Forest flags`
                        : 'Separate outlier signal'}
                    </div>
                  </GlassCard>

                  <GlassCard className="px-6 py-5 border-[rgba(163,230,53,0.2)]">
                    <div className="text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase mb-2">
                      Last Prediction
                    </div>
                    <div className="font-mono text-[13px] font-semibold text-primary-bright mt-1">
                      {personalSummary?.last_prediction_at
                        ? new Date(personalSummary.last_prediction_at).toLocaleString()
                        : 'No runs yet'}
                    </div>
                    <div className="text-[12px] text-[#8fa3c8] mt-1.5">Most recent personal run</div>
                  </GlassCard>
                </div>
              )}

              {/* Personal Prediction Activity Chart (strictly from /dashboard/my/trends) */}
              <ActivityChart
                testId="private-activity-chart"
                title="Personal Prediction Activity"
                subtitle={`Daily UTC predictions logged under your account (last ${privateDays} days)`}
                data={personalTrends}
                days={privateDays}
                onDaysChange={handlePrivateDaysChange}
                loading={privateTrendsLoading}
                unavailable={personalTrendsMeta.state === 'unavailable'}
                unavailableMessage={personalTrendsMeta.errorMessage || undefined}
                emptyMessage={`No personal predictions recorded in the last ${privateDays} days.`}
                onRetry={() => void fetchPrivateTrends(userId, privateDays)}
              />

              {/* Your Private Prediction History Table */}
              <GlassCard className="p-6 sm:p-7 overflow-hidden flex flex-col" data-testid="private-history-card">
                <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
                  <div>
                    <h3 className="text-base font-bold m-0 text-[#eef3ff]">Your Private Prediction History</h3>
                    <p className="text-xs text-[#8fa3c8] mt-1 mb-0">
                      Showing up to 50 most recent predictions owned by your account.
                    </p>
                  </div>
                  <ExportMenu
                    data={exportRecentRows}
                    columns={recColumns}
                    filename="predictions_export"
                    title="Private Prediction History Export"
                  />
                </div>

                {/* Filters */}
                <div className="flex flex-wrap gap-4 mb-5 p-4 rounded-xl bg-[rgba(150,190,255,0.03)] border border-[rgba(150,190,255,0.1)] items-end">
                  <div className="flex flex-col gap-1.5 z-20">
                    <span className="text-[10px] uppercase tracking-wider text-[#5c6f94] font-semibold">
                      PHA Outcome
                    </span>
                    <Select
                      value={recVerdict}
                      onChange={setRecVerdict}
                      options={[
                        { label: 'All', value: 'ALL' },
                        { label: 'Predicted PHA', value: 'PHA' },
                        { label: 'Predicted non-PHA', value: 'NON_PHA' },
                      ]}
                      className="w-44"
                    />
                  </div>
                  <div className="flex flex-col gap-1.5 z-10">
                    <span className="text-[10px] uppercase tracking-wider text-[#5c6f94] font-semibold">
                      Outlier Signal
                    </span>
                    <Select
                      value={recAnomaly}
                      onChange={setRecAnomaly}
                      options={[
                        { label: 'All', value: 'ALL' },
                        { label: 'Anomaly', value: 'YES' },
                        { label: 'Nominal', value: 'NO' },
                      ]}
                      className="w-36"
                    />
                  </div>
                  <div className="flex flex-col gap-1.5">
                    <span className="text-[10px] uppercase tracking-wider text-[#5c6f94] font-semibold">
                      Min Confidence (%)
                    </span>
                    <NumberInput
                      step={1}
                      placeholder="0"
                      value={recMinConf}
                      onChange={setRecMinConf}
                      className="w-44"
                    />
                  </div>
                </div>

                {privateLoading ? (
                  <div className="p-8 text-center text-[#8fa3c8] font-mono text-xs animate-pulse">
                    Loading your private prediction history...
                  </div>
                ) : recentMeta.state === 'unavailable' ? (
                  <div className="p-6 text-center text-anomaly-amber font-mono text-sm border border-dashed border-[rgba(255,180,84,0.3)] rounded-xl flex flex-col items-center gap-3">
                    <span>{recentMeta.errorMessage || 'Telemetry Degraded / Unavailable'}</span>
                    <button
                      type="button"
                      onClick={() => void fetchPrivateAnalytics(userId, { isManualRefresh: true })}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[rgba(255,180,84,0.14)] border border-[rgba(255,180,84,0.35)] text-xs font-mono text-anomaly-amber hover:bg-[rgba(255,180,84,0.25)] transition-colors"
                    >
                      <RefreshCw size={12} /> Retry History
                    </button>
                  </div>
                ) : filteredRecent.length === 0 ? (
                  <div className="p-6 text-center text-[#c7d3ee] font-mono text-sm border border-dashed border-[rgba(150,190,255,0.2)] rounded-xl">
                    {recent.length === 0
                      ? 'No personal predictions recorded yet. Run a prediction to populate your private history.'
                      : 'No predictions found matching the active filters.'}
                  </div>
                ) : (
                  <div className="overflow-x-auto w-full">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="border-b border-[rgba(150,190,255,0.15)]">
                          <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase">Timestamp</th>
                          <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase">Diameter Avg (km)</th>
                          <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase text-right">Velocity (km/h)</th>
                          <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase text-right">Miss Distance (km)</th>
                          <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase text-center">Outcome</th>
                          <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase text-right">Confidence</th>
                          <th className="p-2.5 text-[11px] text-[#c7d3ee] tracking-[0.06em] uppercase text-center">Outlier Signal</th>
                        </tr>
                      </thead>
                      <tbody>
                        {paginatedRecent.map((row, idx) => (
                          <tr
                            key={`${row.timestamp}-${idx}`}
                            className="border-b border-[rgba(150,190,255,0.06)] hover:bg-[rgba(150,190,255,0.03)] transition-colors"
                          >
                            <td className="p-2.5 font-mono text-[11px] text-[#c7d3ee] whitespace-nowrap">
                              {new Date(row.timestamp).toLocaleString()}
                            </td>
                            <td className="p-2.5 font-mono text-[12px] text-[#eef3ff]">
                              {row.estimated_diameter_min_km != null && row.estimated_diameter_max_km != null
                                ? ((row.estimated_diameter_min_km + row.estimated_diameter_max_km) / 2).toFixed(3)
                                : '—'}
                            </td>
                            <td className="p-2.5 font-mono text-[12px] text-right text-[#eef3ff]">
                              {row.relative_velocity_kmph?.toLocaleString(undefined, { maximumFractionDigits: 0 }) ?? '—'}
                            </td>
                            <td className="p-2.5 font-mono text-[12px] text-right text-[#eef3ff]">
                              {row.miss_distance_km?.toLocaleString(undefined, { maximumFractionDigits: 0 }) ?? '—'}
                            </td>
                            <td className="p-2.5 text-center whitespace-nowrap">
                              {row.is_hazardous ? (
                                <span className="text-hazard-red text-[12px] font-bold">Predicted PHA</span>
                              ) : (
                                <span className="text-primary-bright text-[12px] font-bold">Predicted non-PHA</span>
                              )}
                            </td>
                            <td className="p-2.5 font-mono text-[12px] text-right text-[#eef3ff]">
                              {row.confidence != null ? (row.confidence * 100).toFixed(1) + '%' : '—'}
                            </td>
                            <td className="p-2.5 text-center whitespace-nowrap">
                              {row.is_anomaly ? (
                                <span className="text-anomaly-amber text-[12px] font-bold">Anomaly</span>
                              ) : (
                                <span className="text-[#8fa3c8] text-[12px]">Nominal</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}

                {recentMeta.state !== 'unavailable' && filteredRecent.length > 0 && (
                  <PaginationControls
                    totalRows={filteredRecent.length}
                    rowsPerPage={recRows}
                    currentPage={recPage}
                    onPageChange={setRecPage}
                    onRowsPerPageChange={(v) => {
                      setRecRows(v);
                      setRecPage(1);
                    }}
                  />
                )}
              </GlassCard>
            </>
          )}
        </section>
      </main>

      <Footer />
    </div>
  );
}
