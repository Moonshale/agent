"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  use,
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { api, clearToken, getToken, setToken, type User } from "@/lib/api";

interface AuthContextValue {
  user: User | null;
  /** 首次校验本地令牌是否完成，未完成前不渲染受保护页面。 */
  ready: boolean;
  login: (username: string, password: string) => Promise<void>;
  register: (username: string, password: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  // 页面刷新后用本地令牌换回用户信息，令牌失效则清掉
  useEffect(() => {
    if (!getToken()) {
      setReady(true);
      return;
    }
    let cancelled = false;
    api
      .me()
      .then((current) => {
        if (!cancelled) setUser(current);
      })
      .catch(() => {
        clearToken();
        if (!cancelled) setUser(null);
      })
      .finally(() => {
        if (!cancelled) setReady(true);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const apply = useCallback(
    (token: string, nextUser: User) => {
      setToken(token);
      // 切换账号时丢弃上个账号的会话/设置/记忆缓存
      queryClient.clear();
      setUser(nextUser);
    },
    [queryClient],
  );

  const login = useCallback(
    async (username: string, password: string) => {
      const result = await api.login(username, password);
      apply(result.access_token, result.user);
    },
    [apply],
  );

  const register = useCallback(
    async (username: string, password: string) => {
      const result = await api.register(username, password);
      apply(result.access_token, result.user);
    },
    [apply],
  );

  const logout = useCallback(() => {
    clearToken();
    queryClient.clear();
    setUser(null);
  }, [queryClient]);

  const value = useMemo(
    () => ({ user, ready, login, register, logout }),
    [user, ready, login, register, logout],
  );

  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): AuthContextValue {
  const context = use(AuthContext);
  if (!context) throw new Error("useAuth 必须在 AuthProvider 内使用");
  return context;
}
