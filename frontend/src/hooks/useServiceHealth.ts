import { useCallback, useEffect, useRef, useState } from 'react';

export type ServiceHealthStatus =
  | 'checking'
  | 'operational'
  | 'degraded'
  | 'waking'
  | 'offline';

export interface ServiceHealthState {
  status: ServiceHealthStatus;
  loadedModelVersion: string | null;
  loadedRunId: string | null;
  dbHealthy: boolean | null;
  refresh: () => Promise<void>;
}

const HEALTH_TIMEOUT_MS = 8000;
const POLL_INTERVAL_MS = 30000;
const WAKING_POLL_INTERVAL_MS = 15000;

/**
 * Polls the backend `/ready` endpoint with an 8s timeout to track live
 * readiness, cold-start wakeups, database degradation, and loaded model info.
 */
export function useServiceHealth(): ServiceHealthState {
  const [status, setStatus] = useState<ServiceHealthStatus>('checking');
  const [loadedModelVersion, setLoadedModelVersion] = useState<string | null>(null);
  const [loadedRunId, setLoadedRunId] = useState<string | null>(null);
  const [dbHealthy, setDbHealthy] = useState<boolean | null>(null);

  const isMountedRef = useRef(true);
  const activeControllerRef = useRef<AbortController | null>(null);

  const checkHealth = useCallback(async () => {
    activeControllerRef.current?.abort();
    const controller = new AbortController();
    activeControllerRef.current = controller;
    const timeoutId = setTimeout(() => controller.abort(), HEALTH_TIMEOUT_MS);

    try {
      const baseUrl = import.meta.env.VITE_API_BASE_URL || 'http://localhost:7860';
      const res = await fetch(`${baseUrl}/ready`, {
        method: 'GET',
        signal: controller.signal,
      });

      const data = await res.json().catch(() => null);
      if (!isMountedRef.current || activeControllerRef.current !== controller) return;

      const model = data?.loaded_model;
      const database = data?.dependencies?.database;
      setLoadedModelVersion(model?.model_version ?? null);
      setLoadedRunId(model?.run_id ?? null);
      setDbHealthy(typeof database?.healthy === 'boolean' ? database.healthy : null);

      if (res.ok && data?.status === 'ready' && model?.loaded === true
          && database?.healthy === true && database?.user_id_column_present === true) {
        setStatus('operational');
      } else if ((res.status === 502 || res.status === 503 || res.status === 504) && !data?.service) {
        setStatus('waking');
      } else {
        setStatus('degraded');
      }
    } catch {
      if (!isMountedRef.current || activeControllerRef.current !== controller) return;
      setLoadedModelVersion(null);
      setLoadedRunId(null);
      setDbHealthy(null);
      setStatus(controller.signal.aborted ? 'waking' : 'offline');
    } finally {
      clearTimeout(timeoutId);
      if (activeControllerRef.current === controller) {
        activeControllerRef.current = null;
      }
    }
  }, []);

  useEffect(() => {
    isMountedRef.current = true;
    void checkHealth();

    return () => {
      isMountedRef.current = false;
      activeControllerRef.current?.abort();
    };
  }, [checkHealth]);

  useEffect(() => {
    const intervalMs = status === 'waking' ? WAKING_POLL_INTERVAL_MS : POLL_INTERVAL_MS;
    const timerId = setInterval(() => {
      if (document.visibilityState === "visible") void checkHealth();
    }, intervalMs);

    return () => clearInterval(timerId);
  }, [status, checkHealth]);

  return {
    status,
    loadedModelVersion,
    loadedRunId,
    dbHealthy,
    refresh: checkHealth,
  };
}
