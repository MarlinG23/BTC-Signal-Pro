/**
 * Who is logged in. The app below only mounts once a session is confirmed, so
 * no data request or WebSocket starts before login.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { ApiError, apiRequest, setSessionLostHandler } from "../utils/api";

export interface AuthUser {
  username: string;
  role: "owner" | "member";
}

type AuthState =
  | { status: "loading" }
  | { status: "unreachable" }
  | { status: "anonymous" }
  | { status: "authenticated"; user: AuthUser };

interface AuthValue {
  state: AuthState;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  retry: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function useAuth(): AuthValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}

export function useCurrentUser(): AuthUser {
  const { state } = useAuth();
  if (state.status !== "authenticated") {
    throw new Error("useCurrentUser must be used after login");
  }
  return state.user;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading" });

  const loadSession = useCallback(async () => {
    setState({ status: "loading" });
    try {
      const user = await apiRequest<AuthUser>("/api/auth/me");
      setState({ status: "authenticated", user });
    } catch (err) {
      const loggedOut = err instanceof ApiError && err.status === 401;
      setState({ status: loggedOut ? "anonymous" : "unreachable" });
    }
  }, []);

  useEffect(() => {
    setSessionLostHandler(() => setState({ status: "anonymous" }));
    void loadSession();
  }, [loadSession]);

  const login = useCallback(async (username: string, password: string) => {
    const user = await apiRequest<AuthUser>("/api/auth/login", {
      method: "POST",
      body: { username, password },
    });
    setState({ status: "authenticated", user });
  }, []);

  const logout = useCallback(async () => {
    await apiRequest("/api/auth/logout", { method: "POST" });
    setState({ status: "anonymous" });
  }, []);

  const value = useMemo(
    () => ({ state, login, logout, retry: () => void loadSession() }),
    [state, login, logout, loadSession]
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
