import { useCallback, useEffect, useState } from "react";
import { api, setToken } from "../api/client";
import type { AuthResponse, User } from "../api/types";
import { AuthContext } from "./useAuth";

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const token = localStorage.getItem("token");
    if (!token) {
      setLoading(false);
      return;
    }
    api
      .get<User>("/auth/me")
      .then(setUser)
      .catch(() => setToken(null))
      .finally(() => setLoading(false));
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const { token } = await api.post<{ token: string }>("/auth/login", { email, password });
    setToken(token);
    const me = await api.get<User>("/auth/me");
    setUser(me);
  }, []);

  const register = useCallback(async (email: string, password: string, displayName: string, inviteCode?: string) => {
    const res = await api.post<AuthResponse>("/auth/register", {
      email,
      password,
      display_name: displayName,
      ...(inviteCode ? { invite_code: inviteCode } : {}),
    });
    setToken(res.token);
    setUser(res.user);
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
  }, []);

  return (
    <AuthContext.Provider value={{ user, loading, login, register, logout }}>
      {children}
    </AuthContext.Provider>
  );
}
