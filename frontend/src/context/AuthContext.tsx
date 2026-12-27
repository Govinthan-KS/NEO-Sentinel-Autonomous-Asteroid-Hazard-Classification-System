import React, { createContext, useContext, useEffect, useRef, useState } from 'react';
import type { User, Session } from '@supabase/supabase-js';
import { supabase } from '@/lib/supabase';
import { showSuccessToast, showErrorToast, showInfoToast } from '@/utils/toast';

const OAUTH_PENDING_KEY = 'neo_sentinel_oauth_pending';
const OAUTH_PENDING_TTL_MS = 10 * 60 * 1000;
const POST_LOGIN_REDIRECT_KEY = 'neo_sentinel_post_login_redirect';
const GREETED_SIGNIN_KEY = 'neo_sentinel_greeted_signin';

// Module-level deduplication set survives React <StrictMode> double-mount and remounts.
const greetedSignInsInMemory = new Set<string>();

/**
 * Validates that a post-login destination is strictly an internal relative app path.
 * Blocks protocol-relative (`//`), external schemes, backslashes, and `/login` loops.
 */
export function sanitizeInternalPath(rawPath: string | null | undefined, fallback = '/dashboard'): string {
  if (!rawPath || typeof rawPath !== 'string') return fallback;
  const trimmed = rawPath.trim();
  if (!trimmed.startsWith('/') || trimmed.startsWith('//') || trimmed.includes('\\')) {
    return fallback;
  }
  if (trimmed === '/login' || trimmed.startsWith('/login?') || trimmed.startsWith('/login#')) {
    return fallback;
  }
  return trimmed;
}

export function savePostLoginRedirect(path: string | null | undefined): void {
  const safe = sanitizeInternalPath(path);
  try {
    window.sessionStorage.setItem(POST_LOGIN_REDIRECT_KEY, safe);
  } catch {
    // Ignore restricted storage environments.
  }
}

export function consumePostLoginRedirect(fallback = '/dashboard'): string {
  try {
    const raw = window.sessionStorage.getItem(POST_LOGIN_REDIRECT_KEY);
    window.sessionStorage.removeItem(POST_LOGIN_REDIRECT_KEY);
    return sanitizeInternalPath(raw, fallback);
  } catch {
    return fallback;
  }
}

function clearPostLoginRedirect(): void {
  try {
    window.sessionStorage.removeItem(POST_LOGIN_REDIRECT_KEY);
  } catch {
    // Ignore restricted storage environments.
  }
}

interface PendingOAuthMarker {
  nonce: string;
  ts: number;
}

function setOAuthPendingFlag(): void {
  const nonce =
    typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  const marker: PendingOAuthMarker = { nonce, ts: Date.now() };
  try {
    window.sessionStorage.setItem(OAUTH_PENDING_KEY, JSON.stringify(marker));
  } catch {
    // Ignore restricted storage environments.
  }
}

function consumeOAuthPendingFlag(): string | null {
  try {
    const raw = window.sessionStorage.getItem(OAUTH_PENDING_KEY);
    if (!raw) return null;
    window.sessionStorage.removeItem(OAUTH_PENDING_KEY);
    const parsed = JSON.parse(raw) as Partial<PendingOAuthMarker>;
    if (
      typeof parsed?.nonce === 'string' &&
      typeof parsed?.ts === 'number' &&
      Number.isFinite(parsed.ts) &&
      Date.now() - parsed.ts <= OAUTH_PENDING_TTL_MS
    ) {
      return parsed.nonce;
    }
    return null;
  } catch {
    return null;
  }
}

function clearOAuthPendingFlag(): void {
  try {
    window.sessionStorage.removeItem(OAUTH_PENDING_KEY);
  } catch {
    // Ignore restricted storage environments.
  }
}

function clearGreetedSignInMarkers(): void {
  greetedSignInsInMemory.clear();
  try {
    window.sessionStorage.removeItem(GREETED_SIGNIN_KEY);
  } catch {
    // Ignore restricted storage environments.
  }
}

/**
 * Displays the login greeting strictly ONCE following an intentional OAuth login.
 * Never fires on tab focus/visibility transitions, silent token refresh, page reload,
 * cross-tab storage sync, or session restoration.
 */
function maybeGreetIntentionalLogin(nextUser: User | null): void {
  if (!nextUser?.id) return;
  const pendingNonce = consumeOAuthPendingFlag();
  if (!pendingNonce) return;

  const dedupeKey = `${nextUser.id}:${nextUser.last_sign_in_at || pendingNonce}`;
  if (greetedSignInsInMemory.has(dedupeKey)) return;

  try {
    if (window.sessionStorage.getItem(GREETED_SIGNIN_KEY) === dedupeKey) {
      greetedSignInsInMemory.add(dedupeKey);
      return;
    }
    window.sessionStorage.setItem(GREETED_SIGNIN_KEY, dedupeKey);
  } catch {
    // Proceed with in-memory deduplication only.
  }

  greetedSignInsInMemory.add(dedupeKey);
  showSuccessToast(
    'Welcome back!',
    `Signed in as ${nextUser.user_metadata?.full_name || nextUser.email}`
  );
}

interface AuthContextType {
  user: User | null;
  userId: string | null;
  session: Session | null;
  loading: boolean;
  signInWithGoogle: (returnTo?: string) => Promise<void>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType>({
  user: null,
  userId: null,
  session: null,
  loading: true,
  signInWithGoogle: async () => {},
  signOut: async () => {},
});

export const useAuth = () => useContext(AuthContext);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);

  const hydratedRef = useRef(false);
  const activeUserIdRef = useRef<string | null>(null);

  useEffect(() => {
    let mounted = true;

    const applySession = (nextSession: Session | null) => {
      if (!mounted) return;
      setSession(nextSession);
      setUser(nextSession?.user ?? null);
    };

    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (!mounted) return;
      const nextUser = nextSession?.user ?? null;
      const nextUserId = nextUser?.id ?? null;
      const prevUserId = activeUserIdRef.current;

      if (event === 'INITIAL_SESSION') {
        hydratedRef.current = true;
        activeUserIdRef.current = nextUserId;
        applySession(nextSession);
        setLoading(false);
        if (nextUser) {
          maybeGreetIntentionalLogin(nextUser);
        }
        return;
      }

      if (event === 'TOKEN_REFRESHED' || event === 'USER_UPDATED') {
        // Silent credential/profile refresh: never flicker loading or show sign-in toasts.
        activeUserIdRef.current = nextUserId;
        applySession(nextSession);
        if (!hydratedRef.current) {
          hydratedRef.current = true;
          setLoading(false);
        }
        return;
      }

      if (event === 'SIGNED_IN') {
        hydratedRef.current = true;
        activeUserIdRef.current = nextUserId;
        applySession(nextSession);
        setLoading(false);
        // Supabase GoTrueClient._onVisibilityChanged() re-emits SIGNED_IN via
        // _recoverAndRefresh() whenever returning to a tab. Only greet when an
        // intentional OAuth login nonce is present and unconsumed.
        if (nextUser) {
          maybeGreetIntentionalLogin(nextUser);
        }
        return;
      }

      if (event === 'SIGNED_OUT') {
        const hadSession = prevUserId !== null;
        hydratedRef.current = true;
        activeUserIdRef.current = null;
        clearOAuthPendingFlag();
        clearPostLoginRedirect();
        clearGreetedSignInMarkers();
        applySession(null);
        setLoading(false);

        if (hadSession) {
          showInfoToast('Signed Out', 'You have been successfully logged out.');
        }
        return;
      }

      activeUserIdRef.current = nextUserId;
      applySession(nextSession);
      if (!hydratedRef.current) {
        hydratedRef.current = true;
        setLoading(false);
      }
    });

    // Safe fallback hydration in case INITIAL_SESSION is delayed or omitted.
    supabase.auth
      .getSession()
      .then(({ data: { session: restoredSession } }) => {
        if (!mounted || hydratedRef.current) return;
        hydratedRef.current = true;
        activeUserIdRef.current = restoredSession?.user?.id ?? null;
        applySession(restoredSession);
        setLoading(false);
        if (restoredSession?.user) {
          maybeGreetIntentionalLogin(restoredSession.user);
        }
      })
      .catch(() => {
        if (!mounted || hydratedRef.current) return;
        hydratedRef.current = true;
        activeUserIdRef.current = null;
        applySession(null);
        setLoading(false);
      });

    // Cross-tab storage synchronization: immediately reflect logout or account switch
    // without ever emitting a duplicate welcome greeting.
    const handleStorageSync = (ev: StorageEvent) => {
      if (!mounted || !ev.key || !ev.key.endsWith('-auth-token')) return;
      if (!ev.newValue) {
        const hadSession = activeUserIdRef.current !== null;
        activeUserIdRef.current = null;
        clearOAuthPendingFlag();
        clearPostLoginRedirect();
        clearGreetedSignInMarkers();
        applySession(null);
        if (hadSession) {
          showInfoToast('Signed Out', 'Your session ended in another tab.');
        }
        return;
      }
      try {
        const parsed = JSON.parse(ev.newValue);
        const syncedSession = parsed?.access_token ? (parsed as Session) : null;
        const nextUid = syncedSession?.user?.id ?? null;
        const prevUid = activeUserIdRef.current;
        if (nextUid !== prevUid) {
          activeUserIdRef.current = nextUid;
          applySession(syncedSession);
        }
      } catch {
        // Ignore non-JSON storage payloads.
      }
    };
    window.addEventListener('storage', handleStorageSync);

    return () => {
      mounted = false;
      window.removeEventListener('storage', handleStorageSync);
      subscription.unsubscribe();
    };
  }, []);

  const signInWithGoogle = async (returnTo?: string) => {
    try {
      savePostLoginRedirect(returnTo);
      setOAuthPendingFlag();
      // Always use exact `${origin}/login` callback so one explicit allowlisted URL
      // per origin handles OAuth exchange cleanly and restores the validated return path.
      const { error } = await supabase.auth.signInWithOAuth({
        provider: 'google',
        options: {
          redirectTo: `${window.location.origin}/login`,
        },
      });
      if (error) {
        clearOAuthPendingFlag();
        throw error;
      }
    } catch (error: any) {
      clearOAuthPendingFlag();
      showErrorToast('Authentication Failed', error.message || 'Could not sign in with Google');
    }
  };

  const signOut = async () => {
    try {
      clearOAuthPendingFlag();
      clearPostLoginRedirect();
      clearGreetedSignInMarkers();
      const { error } = await supabase.auth.signOut();
      if (error) throw error;
    } catch (error: any) {
      showErrorToast('Sign Out Failed', error.message || 'An error occurred during sign out');
    }
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        userId: user?.id ?? null,
        session,
        loading,
        signInWithGoogle,
        signOut,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
};
