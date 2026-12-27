"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, ApiClientError } from "@/lib/api-client";
import type { Diet, UserOut, UserProfileOut } from "@/lib/types";

interface AuthContextValue {
  user: UserOut | null;
  loading: boolean;
  sessionExpired: boolean;
  refreshUser: () => Promise<UserOut | null>;
  login: (email: string, password: string) => Promise<UserOut>;
  signup: (payload: {
    email: string;
    password: string;
    display_name: string;
    diet: Diet;
    allergens: string[];
    city: string;
    budget?: number | null;
  }) => Promise<UserOut>;
  logout: () => Promise<void>;
  updateLocalProfile: (profile: UserProfileOut) => void;
  markSessionExpired: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<UserOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [sessionExpired, setSessionExpired] = useState(false);
  const queryClient = useQueryClient();
  const router = useRouter();

  const refreshUser = useCallback(async (): Promise<UserOut | null> => {
    try {
      const me = await api.auth.me();
      setUser(me);
      setSessionExpired(false);
      return me;
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        setUser(null);
        return null;
      }
      setUser(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    api.auth
      .me()
      .then((me) => {
        if (!active) return;
        setUser(me);
        setSessionExpired(false);
      })
      .catch(() => {
        if (!active) return;
        setUser(null);
      })
      .finally(() => {
        if (!active) return;
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const login = useCallback(
    async (email: string, password: string): Promise<UserOut> => {
      const res = await api.auth.login({ email, password });
      queryClient.clear();
      setUser(res.user);
      setSessionExpired(false);
      return res.user;
    },
    [queryClient],
  );

  const signup = useCallback(
    async (payload: {
      email: string;
      password: string;
      display_name: string;
      diet: Diet;
      allergens: string[];
      city: string;
      budget?: number | null;
    }): Promise<UserOut> => {
      const res = await api.auth.signup(payload);
      queryClient.clear();
      setUser(res.user);
      setSessionExpired(false);
      return res.user;
    },
    [queryClient],
  );

  const logout = useCallback(async () => {
    try {
      await api.auth.logout();
    } catch {
      // Clear client state even if backend token was already expired.
    }
    queryClient.clear();
    setUser(null);
    setSessionExpired(false);
    router.push("/login");
  }, [queryClient, router]);

  const updateLocalProfile = useCallback((profile: UserProfileOut) => {
    setUser((prev) => (prev ? { ...prev, profile } : prev));
  }, []);

  const markSessionExpired = useCallback(() => {
    setUser(null);
    setSessionExpired(true);
    queryClient.clear();
    router.push("/login?expired=1");
  }, [queryClient, router]);

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        sessionExpired,
        refreshUser,
        login,
        signup,
        logout,
        updateLocalProfile,
        markSessionExpired,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside <AuthProvider>.");
  }
  return ctx;
}
