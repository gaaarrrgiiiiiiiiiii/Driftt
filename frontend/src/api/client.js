import axios from "axios";

// Dynamic API URL resolution:
// 1. Explicit VITE_API_URL environment variable if set
// 2. Hosted frontends use the canonical API to preserve its route paths.
// 3. Local Vite dev mode connects to localhost:8000.
// 4. Docker Compose uses its same-origin reverse proxy.
const getApiBase = () => {
  const envUrl = import.meta.env.VITE_API_URL;
  if (envUrl && (envUrl.startsWith("http://") || envUrl.startsWith("https://"))) {
    return envUrl.replace(/\/+$/, "");
  }
  if (typeof window !== "undefined") {
    const host = window.location.hostname;
    if (host === "driftt-frontend.onrender.com" || host.endsWith(".vercel.app")) {
      return "https://driftt-backend.onrender.com";
    }
    if (window.location.port === "5173") {
      return "http://localhost:8000";
    }
  }
  return "/api";
};

const API_BASE = getApiBase();

const api = axios.create({
  baseURL: API_BASE,
  timeout: 15_000,
  headers: {
    "Content-Type": "application/json",
  },
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem("driftt_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401) {
      localStorage.removeItem("driftt_token");
      localStorage.removeItem("driftt_user");
      window.dispatchEvent(new Event("auth:logout"));
      if (window.location.pathname !== "/login") {
        window.location.href = "/login";
      }
    }
    return Promise.reject(err);
  }
);

export default api;
