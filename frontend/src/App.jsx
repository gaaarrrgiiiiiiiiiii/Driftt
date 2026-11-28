import { useState, useEffect, lazy, Suspense } from "react";
import { BrowserRouter as Router, Routes, Route, Navigate } from "react-router-dom";
import { useAuth, AuthProvider } from "./hooks/useAuth";
import { useWatchlist } from "./hooks/useWatchlist";
import Navbar from "./components/Navbar";
import Login from "./pages/Login";
import api from "./api/client";

const Feed = lazy(() => import("./pages/Feed"));
const Watchlist = lazy(() => import("./pages/Watchlist"));
const Replay = lazy(() => import("./pages/Replay"));

function ProtectedApp() {
  const [market, setMarket] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    async function refresh() {
      try {
        const { data } = await api.get("/health/", { signal: controller.signal });
        if (!controller.signal.aborted) setMarket(data);
      } catch {
        if (!controller.signal.aborted) setMarket(null);
      }
    }
    refresh();
    const interval = setInterval(refresh, 60000);
    return () => { controller.abort(); clearInterval(interval); };
  }, []);
  const {
    watchlists,
    activeWatchlist,
    setActiveWatchlist,
    items,
    addItem,
    removeItem,
    createWatchlist,
  } = useWatchlist();

  return (
    <div className="min-h-screen bg-[#050505] text-[#f5f5f5] flex flex-col">
      <Navbar
        watchlists={watchlists}
        activeWatchlist={activeWatchlist}
        onSelectWatchlist={setActiveWatchlist}
        market={market}
      />
      <main className="flex-1">
        <Suspense fallback={<p role="status" className="p-6 text-sm text-[#aaa]">Loading page…</p>}>
        <Routes>
          <Route
            path="/"
            element={
              <Feed
                key={activeWatchlist?.id}
                market={market}
                activeWatchlist={
                  activeWatchlist
                    ? { ...activeWatchlist, items, itemCount: items.length }
                    : null
                }
              />
            }
          />
          <Route
            path="/watchlist"
            element={
              <Watchlist
                watchlists={watchlists}
                activeWatchlist={activeWatchlist}
                items={items}
                addItem={addItem}
                removeItem={removeItem}
                createWatchlist={createWatchlist}
              />
            }
          />
          <Route
            path="/replay"
            element={<Replay activeWatchlist={activeWatchlist} />}
          />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        </Suspense>
      </main>
      <footer className="border-t border-[#181818] py-6 text-center text-xs font-mono text-[#555555]">
        Driftt · Groww Code 2026 Build Challenge · Append-only, Materiality-Ranked Market Watchlist
      </footer>
    </div>
  );
}

function AppRoutes() {
  const { isAuthenticated } = useAuth();

  return (
    <Router>
      <Routes>
        <Route
          path="/login"
          element={isAuthenticated ? <Navigate to="/" replace /> : <Login />}
        />
        <Route
          path="/*"
          element={isAuthenticated ? <ProtectedApp /> : <Navigate to="/login" replace />}
        />
      </Routes>
    </Router>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  );
}
