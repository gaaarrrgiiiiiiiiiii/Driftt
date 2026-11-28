import { useState, useEffect, useCallback, useMemo } from "react";
import api from "../api/client";

export function useFeed(watchlistId, sensitivity = "balanced", range = "today") {
  const scope = useMemo(
    () => ({ active: false, read: null, marking: false }),
    [watchlistId, sensitivity, range],
  );
  const [snapshot, setSnapshot] = useState(null);
  const [busyScope, setBusyScope] = useState(null);
  const [markingScope, setMarkingScope] = useState(null);
  const [failure, setFailure] = useState(null);

  const fetchFeed = useCallback(async () => {
    if (!watchlistId || !scope.active || scope.marking) return;
    scope.read?.abort();
    const request = new AbortController();
    scope.read = request;
    setBusyScope(scope);
    setFailure(null);

    try {
      const params = range ? { sensitivity, range } : { sensitivity };
      const { data } = await api.get(`/feed/${watchlistId}`, { params, signal: request.signal });
      if (!request.signal.aborted) setSnapshot({ scope, data });
    } catch {
      if (!request.signal.aborted) setFailure({ scope, message: "Could not load feed events." });
    } finally {
      if (!request.signal.aborted) setBusyScope(null);
    }
  }, [watchlistId, sensitivity, range, scope]);

  const data = snapshot?.scope === scope ? snapshot.data : null;

  const markSeen = async () => {
    if (!scope.active || scope.marking || !data?.unseen_count) return;
    if (data.seen_through_seq == null) {
      setFailure({ scope, message: "Refresh the feed before marking events as seen." });
      return;
    }
    scope.marking = true;
    scope.read?.abort();
    setBusyScope(null);
    setMarkingScope(scope);
    setFailure(null);
    let marked = false;
    try {
      await api.post(`/feed/${watchlistId}/seen`, { through_seq: data.seen_through_seq });
      marked = true;
    } catch {
      if (scope.active) setFailure({ scope, message: "Could not mark events as seen." });
    } finally {
      scope.marking = false;
      if (scope.active) setMarkingScope(null);
    }
    if (marked) await fetchFeed();
  };

  useEffect(() => {
    scope.active = true;
    fetchFeed();
    const timer = setInterval(fetchFeed, 30000);
    return () => {
      scope.active = false;
      scope.read?.abort();
      clearInterval(timer);
    };
  }, [fetchFeed, scope]);

  return {
    events: data?.events ?? [],
    unseenCount: data?.unseen_count ?? null,
    loading: Boolean(watchlistId) && (busyScope === scope || (!data && failure?.scope !== scope)),
    marking: markingScope === scope,
    error: failure?.scope === scope ? failure.message : null,
    refetch: fetchFeed,
    markSeen,
  };
}
