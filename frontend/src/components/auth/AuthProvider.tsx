"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  ApiError,
  type AuthUser,
  clearCachedCsrfToken,
  fetchCurrentUser,
  logoutSession,
} from "@/lib/api";

interface AuthContextValue {
  user: AuthUser | null;
  loading: boolean;
  refreshUser: () => Promise<AuthUser | null>;
  setUser: (user: AuthUser | null) => void;
  signOut: () => Promise<void>;
  /**
   * Authoritatively verifies whether a 401/403 API error reflects an expired
   * Django session by checking `/api/v1/auth/me/`. Returns `true` ONLY when
   * the session is confirmed unauthenticated (and clears client auth state so
   * `RequireAuth` redirects to `/login`). Returns `false` for legitimate
   * permission-denied or CSRF 403 errors when the session is still valid.
   */
  verifySessionOnAuthError: (err: unknown) => Promise<boolean>;
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);
  const verifyingSessionRef = useRef<Promise<boolean> | null>(null);

  const refreshUser = useCallback(async (): Promise<AuthUser | null> => {
    try {
      const current = await fetchCurrentUser();
      setUser(current);
      return current;
    } catch {
      setUser(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshUser();
  }, [refreshUser]);

  const signOut = useCallback(async () => {
    try {
      await logoutSession();
    } finally {
      clearCachedCsrfToken();
      setUser(null);
    }
  }, []);

  const verifySessionOnAuthError = useCallback(async (err: unknown): Promise<boolean> => {
    if (!(err instanceof ApiError) || (err.status !== 401 && err.status !== 403)) {
      return false;
    }
    if (verifyingSessionRef.current) {
      return verifyingSessionRef.current;
    }

    const checkPromise = (async (): Promise<boolean> => {
      try {
        const current = await fetchCurrentUser();
        setUser(current);
        return false;
      } catch (meErr) {
        if (meErr instanceof ApiError && (meErr.status === 401 || meErr.status === 403)) {
          clearCachedCsrfToken();
          setUser(null);
          return true;
        }
        // Transient network / 5xx error on `/me/`: do not falsely log the user out.
        return false;
      } finally {
        verifyingSessionRef.current = null;
      }
    })();

    verifyingSessionRef.current = checkPromise;
    return checkPromise;
  }, []);

  return (
    <AuthContext.Provider
      value={{ user, loading, refreshUser, setUser, signOut, verifySessionOnAuthError }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider.");
  }
  return ctx;
}
