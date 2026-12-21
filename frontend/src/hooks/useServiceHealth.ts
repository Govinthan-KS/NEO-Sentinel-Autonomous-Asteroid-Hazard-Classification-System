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
      if (!isMountedRef.current) return;

      const modelVersion =
        data?.loaded_model_version ??
        data?.model_version ??
        (typeof data?.loaded_model === 'string'
          ? data.loaded_model
          : data?.loaded_model?.model_version ?? data?.loaded_model?.version ?? null);
      const runId =
        data?.loaded_run_id ??
        data?.run_id ??
        data?.current_model_run_id ??
        (typeof data?.loaded_model === 'object' && data?.loaded_model !== null
          ? data.loaded_model.run_id ?? null
          : null);
      const nextDbHealthy: boolean | null =
        typeof data?.dependencies?.database?.healthy === 'boolean'
          ? data.dependencies.database.healthy
          : typeof data?.db_healthy === 'boolean'
            ? data.db_healthy
            : typeof data?.dbHealthy === 'boolean'
              ? data.dbHealthy
              : typeof data?.database === 'boolean'
                ? data.database
                : null;

      setLoadedModelVersion(modelVersion ? String(modelVersion) : null);
      setLoadedRunId(runId ? String(runId) : null);
      setDbHealthy(nextDbHealthy);

      if (res.status === 200) {
        if (data?.status === 'degraded' || nextDbHealthy === false) {
          setStatus('degraded');
        } else {
          setStatus('operational');
        }
      } else if (res.status === 503) {
        const hasLoadedModel = Boolean(data?.loaded_model?.loaded || modelVersion || runId);
        if (hasLoadedModel || data?.status === 'unavailable' || nextDbHealthy === false) {
          setStatus('degraded');
        } else {
          setStatus('waking');
        }
      } else if (res.status === 502 || res.status === 504) {
        setStatus('waking');
      } else {
        setStatus('degraded');
      }
    } catch (err: unknown) {
      if (!isMountedRef.current) return;
      if (err instanceof Error && err.name === 'AbortError') {
        setStatus('waking');
      } else {
        setStatus('offline');
      }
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
      void checkHealth();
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
