import React, { useState, useEffect, useContext, createContext } from "react";
import api from "../api/client";

const AuthContext = createContext(null);
const AUTH_TIMEOUT_MS = 85_000;
const DEMO_ATTEMPT_TIMEOUT_MS = 15_000;
const DEMO_RETRY_DELAY_MS = 1_500;

function validateAuthResponse(data) {
  if (typeof data?.access_token !== "string" || !data.access_token || typeof data.user_name !== "string") {
    throw new Error("Sign-in response is not ready");
  }
  return data;
}

async function requestDemoSession() {
  const deadline = Date.now() + AUTH_TIMEOUT_MS;
  while (Date.now() < deadline) {
    try {
      const { data } = await api.post("/auth/demo-login", undefined, {
        timeout: Math.min(DEMO_ATTEMPT_TIMEOUT_MS, deadline - Date.now()),
      });
      return validateAuthResponse(data);
    } catch (error) {
      const status = error.response?.status;
      if (status && status < 500 && status !== 429) throw error;
      const delay = Math.min(DEMO_RETRY_DELAY_MS, deadline - Date.now());
      if (delay > 0) await new Promise((resolve) => setTimeout(resolve, delay));
    }
  }
  throw Object.assign(new Error("The sign-in server is still starting"), { code: "ETIMEDOUT" });
}

function authErrorMessage(error, fallback) {
  if (error.code === "ECONNABORTED" || error.code === "ETIMEDOUT") {
    return "The server is taking longer than expected. Please try again in a moment.";
  }
  if (!error.response || error.response.status >= 500) {
    return "The sign-in service is temporarily unavailable. Please try again.";
  }
  const detail = error.response.data?.detail;
  return typeof detail === "string" ? detail : fallback;
}

export function AuthProvider({ children }) {
  const [token, setToken] = useState(localStorage.getItem("driftt_token") || null);
  const [userName, setUserName] = useState(localStorage.getItem("driftt_user") || null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    const handleAuthChange = () => {
      const currentToken = localStorage.getItem("driftt_token");
      const currentUser = localStorage.getItem("driftt_user");
      setToken(currentToken);
      setUserName(currentUser);
    };

    window.addEventListener("storage", handleAuthChange);
    window.addEventListener("auth:logout", handleAuthChange);

    return () => {
      window.removeEventListener("storage", handleAuthChange);
      window.removeEventListener("auth:logout", handleAuthChange);
    };
  }, []);

  const saveAuth = (data) => {
    validateAuthResponse(data);
    localStorage.setItem("driftt_token", data.access_token);
    localStorage.setItem("driftt_user", data.user_name);
    setToken(data.access_token);
    setUserName(data.user_name);
    setError(null);
  };

  const login = async (email, password) => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.post("/auth/login", { email, password }, { timeout: AUTH_TIMEOUT_MS });
      saveAuth(res.data);
      return res.data;
    } catch (err) {
      const msg = authErrorMessage(err, "Invalid email or password");
      setError(msg);
      throw new Error(msg);
    } finally {
      setLoading(false);
    }
  };

  const register = async (email, name, password) => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.post("/auth/register", { email, name, password }, { timeout: AUTH_TIMEOUT_MS });
      saveAuth(res.data);
      return res.data;
    } catch (err) {
      const msg = authErrorMessage(err, "Registration failed");
      setError(msg);
      throw new Error(msg);
    } finally {
      setLoading(false);
    }
  };

  const demoLogin = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await requestDemoSession();
      saveAuth(data);
      return data;
    } catch (err) {
      const msg = authErrorMessage(err, "Demo login failed");
      setError(msg);
      throw new Error(msg);
    } finally {
      setLoading(false);
    }
  };

  const logout = () => {
    localStorage.removeItem("driftt_token");
    localStorage.removeItem("driftt_user");
    setToken(null);
    setUserName(null);
    window.dispatchEvent(new Event("auth:logout"));
    window.location.href = "/login";
  };

  return React.createElement(
    AuthContext.Provider,
    {
      value: {
        token,
        userName,
        isAuthenticated: !!token,
        loading,
        error,
        login,
        register,
        demoLogin,
        logout,
      },
    },
    children
  );
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    const token = localStorage.getItem("driftt_token") || null;
    const userName = localStorage.getItem("driftt_user") || null;
    return {
      token,
      userName,
      isAuthenticated: !!token,
      loading: false,
      error: null,
      login: async () => {},
      register: async () => {},
      demoLogin: async () => {},
      logout: () => {
        localStorage.removeItem("driftt_token");
        localStorage.removeItem("driftt_user");
        window.dispatchEvent(new Event("auth:logout"));
        window.location.href = "/login";
      },
    };
  }
  return context;
}
