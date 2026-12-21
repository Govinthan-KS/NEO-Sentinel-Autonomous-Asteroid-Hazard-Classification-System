import React, { createContext, useContext, useEffect, useRef, useState } from 'react';
import type { User, Session } from '@supabase/supabase-js';
import { supabase } from '@/lib/supabase';
import { showSuccessToast, showErrorToast, showInfoToast } from '@/utils/toast';

const OAUTH_PENDING_KEY = 'neo_sentinel_oauth_pending_at';
const OAUTH_PENDING_TTL_MS = 10 * 60 * 1000;

interface AuthContextType {
  user: User | null;
  userId: string | null;
  session: Session | null;
  loading: boolean;
  signInWithGoogle: () => Promise<void>;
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

function consumeOAuthPendingFlag(): boolean {
  try {
    const raw = window.sessionStorage.getItem(OAUTH_PENDING_KEY);
    if (!raw) return false;
    window.sessionStorage.removeItem(OAUTH_PENDING_KEY);
    const ts = Number(raw);
    return Number.isFinite(ts) && Date.now() - ts <= OAUTH_PENDING_TTL_MS;
  } catch {
    return false;
  }
}

function setOAuthPendingFlag(): void {
  try {
    window.sessionStorage.setItem(OAUTH_PENDING_KEY, String(Date.now()));
  } catch {
    // Ignore restricted storage environments.
  }
}

function clearOAuthPendingFlag(): void {
  try {
    window.sessionStorage.removeItem(OAUTH_PENDING_KEY);
  } catch {
    // Ignore restricted storage environments.
  }
}

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<User | null>(null);
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);

  // Authoritative lifecycle refs: prevent duplicate toasts across tab focus,
  // token refreshes, and repeated Supabase SIGNED_IN events for the same session.
  const hydratedRef = useRef(false);
  const activeUserIdRef = useRef<string | null>(null);

  useEffect(() => {
    let mounted = true;

    const applySession = (nextSession: Session | null) => {
      if (!mounted) return;
      setSession(nextSession);
      setUser(nextSession?.user ?? null);
    };

    const { data: { subscription } } = supabase.auth.onAuthStateChange((event, nextSession) => {
      if (!mounted) return;
      const nextUser = nextSession?.user ?? null;
      const nextUserId = nextUser?.id ?? null;
      const prevUserId = activeUserIdRef.current;

      if (event === 'INITIAL_SESSION') {
        hydratedRef.current = true;
        activeUserIdRef.current = nextUserId;
        applySession(nextSession);
        setLoading(false);

        if (nextUser && consumeOAuthPendingFlag()) {
          showSuccessToast(
            'Welcome back!',
            `Signed in as ${nextUser.user_metadata?.full_name || nextUser.email}`
          );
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
        const wasHydrated = hydratedRef.current;
        const fromPendingOAuth = consumeOAuthPendingFlag();
        hydratedRef.current = true;
        activeUserIdRef.current = nextUserId;
        applySession(nextSession);
        setLoading(false);

        // Supabase v2 can re-emit SIGNED_IN on tab visibility/focus or session hydration.
        // Only greet on a genuine transition into a new authenticated identity.
        const isNewIdentityTransition = nextUserId !== null && nextUserId !== prevUserId;
        if (nextUser && isNewIdentityTransition && (wasHydrated || fromPendingOAuth)) {
          showSuccessToast(
            'Welcome back!',
            `Signed in as ${nextUser.user_metadata?.full_name || nextUser.email}`
          );
        }
        return;
      }

      if (event === 'SIGNED_OUT') {
        const hadSession = prevUserId !== null;
        hydratedRef.current = true;
        activeUserIdRef.current = null;
        clearOAuthPendingFlag();
        applySession(null);
        setLoading(false);

        if (hadSession) {
          showInfoToast('Signed Out', 'You have been successfully logged out.');
        }
        return;
      }

      // Any other auth event keeps state synchronized without spurious toasts.
      activeUserIdRef.current = nextUserId;
      applySession(nextSession);
      if (!hydratedRef.current) {
        hydratedRef.current = true;
        setLoading(false);
      }
    });

    // Safe fallback hydration in case INITIAL_SESSION is delayed or omitted by a custom client.
    supabase.auth.getSession()
      .then(({ data: { session: restoredSession } }) => {
        if (!mounted || hydratedRef.current) return;
        hydratedRef.current = true;
        activeUserIdRef.current = restoredSession?.user?.id ?? null;
        applySession(restoredSession);
        setLoading(false);
        if (restoredSession?.user && consumeOAuthPendingFlag()) {
          showSuccessToast(
            'Welcome back!',
            `Signed in as ${restoredSession.user.user_metadata?.full_name || restoredSession.user.email}`
          );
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
    // occurring in another tab without waiting for page reload or polling.
    const handleStorageSync = (ev: StorageEvent) => {
      if (!mounted || !ev.key || !ev.key.endsWith('-auth-token')) return;
      if (!ev.newValue) {
        const hadSession = activeUserIdRef.current !== null;
        activeUserIdRef.current = null;
        clearOAuthPendingFlag();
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

  const signInWithGoogle = async () => {
    try {
      setOAuthPendingFlag();
      const { error } = await supabase.auth.signInWithOAuth({
        provider: 'google',
        options: {
          redirectTo: `${window.location.origin}/dashboard`,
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
