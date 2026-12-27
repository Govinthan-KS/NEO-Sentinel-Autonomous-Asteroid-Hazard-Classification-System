import type { Session } from '@supabase/supabase-js';
import { supabase } from '@/lib/supabase';

const TOKEN_EXPIRY_BUFFER_MS = 30_000;

let inFlightRefresh: Promise<Session | null> | null = null;

/**
 * Single-flight Supabase session refresh so concurrent callers share one
 * refresh-token exchange rather than racing token rotation.
 */
export async function refreshSessionSingleFlight(): Promise<Session | null> {
  if (!inFlightRefresh) {
    inFlightRefresh = supabase.auth
      .refreshSession()
      .then(({ data, error }) => (error ? null : data.session ?? null))
      .catch(() => null)
      .finally(() => {
        inFlightRefresh = null;
      });
  }
  return inFlightRefresh;
}

function isTokenFreshEnough(session: Session | null): boolean {
  if (!session?.access_token) return false;
  if (typeof session.expires_at !== 'number') return true;
  return session.expires_at * 1000 > Date.now() + TOKEN_EXPIRY_BUFFER_MS;
}

/**
 * Resolves a fresh access token bound to `expectedUserId` (when provided).
 * Returns null if the user has signed out or switched accounts mid-flight.
 */
export async function getReadyAccessToken(expectedUserId?: string | null): Promise<string | null> {
  const {
    data: { session },
  } = await supabase.auth.getSession();

  if (!session?.access_token) return null;
  if (expectedUserId && session.user?.id !== expectedUserId) return null;

  if (isTokenFreshEnough(session)) {
    return session.access_token;
  }

  const refreshed = await refreshSessionSingleFlight();
  if (!refreshed?.access_token) return null;
  if (expectedUserId && refreshed.user?.id !== expectedUserId) return null;
  return refreshed.access_token;
}

export interface AuthenticatedFetchOptions extends Omit<RequestInit, 'headers'> {
  headers?: Record<string, string>;
  expectedUserId?: string | null;
  /**
   * When true, retries at most once ONLY on a confirmed HTTP 401 response
   * after obtaining a distinct refreshed access token. Never retries 4xx/5xx
   * or ambiguous network/timeout failures.
   */
  retryOn401?: boolean;
}

/**
 * Executes an authenticated fetch bound to the active account identity.
 * Prevents stale asynchronous requests from using expired tokens or restoring
 * another user's state after logout / account switching.
 */
export async function authenticatedFetch(
  url: string,
  options: AuthenticatedFetchOptions = {}
): Promise<Response> {
  const { headers = {}, expectedUserId, retryOn401 = true, signal, ...rest } = options;

  const token = await getReadyAccessToken(expectedUserId);
  if (!token) {
    return new Response(JSON.stringify({ detail: 'Authentication required.' }), {
      status: 401,
      headers: { 'Content-Type': 'application/json' },
    });
  }

  if (signal?.aborted) {
    throw new DOMException('The operation was aborted.', 'AbortError');
  }

  const response = await fetch(url, {
    ...rest,
    signal,
    headers: {
      ...headers,
      Authorization: `Bearer ${token}`,
    },
  });

  if (response.status !== 401 || !retryOn401 || signal?.aborted) {
    return response;
  }

  const refreshed = await refreshSessionSingleFlight();
  if (signal?.aborted) {
    throw new DOMException('The operation was aborted.', 'AbortError');
  }
  if (!refreshed?.access_token) {
    return response;
  }
  if (expectedUserId && refreshed.user?.id !== expectedUserId) {
    return response;
  }
  // Only retry when refresh produced a genuinely distinct token.
  if (refreshed.access_token === token) {
    return response;
  }

  return fetch(url, {
    ...rest,
    signal,
    headers: {
      ...headers,
      Authorization: `Bearer ${refreshed.access_token}`,
    },
  });
}
