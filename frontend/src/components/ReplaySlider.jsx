import { useState, useEffect } from "react";
import { Link } from "react-router-dom";
import api from "../api/client";
import { formatIST } from "../utils/time";
import HistoryToggleOffIcon from "@mui/icons-material/HistoryToggleOff";
import FiberManualRecordIcon from "@mui/icons-material/FiberManualRecord";

const historyDate = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  day: "numeric",
  month: "short",
  year: "numeric",
});

export default function ReplaySlider({ watchlistId, showHistory = false }) {
  const [allReplayEvents, setAllReplayEvents] = useState([]);
  const [sliderIndex, setSliderIndex] = useState(0);

  const [hasOlder, setHasOlder] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!watchlistId) return;
    const controller = new AbortController();
    setAllReplayEvents([]);
    setError(false);
    const loadReplay = async () => {
      try {
        const res = await api.get(`/replay/${watchlistId}`, {
          params: { latest: true }, signal: controller.signal,
        });
        if (controller.signal.aborted) return;
        setHasOlder(res.data.next_to_seq != null);
        const evs = res.data.events || [];
        setAllReplayEvents(evs);
        setSliderIndex(evs.length > 0 ? evs.length - 1 : 0);
      } catch {
        if (!controller.signal.aborted) setError(true);
      }
    };
    loadReplay();
    return () => controller.abort();
  }, [watchlistId]);

  if (error) return <p className="text-xs text-[#f87171]" role="status">Could not load recent replay events.</p>;
  if (allReplayEvents.length === 0) return null;

  const currentEvent = allReplayEvents[sliderIndex] || allReplayEvents[0];

  return (
    <div className="bg-[#0d0d0d] border border-[#1f1f1f] rounded-2xl p-6">
      <div className="flex items-center justify-between mb-4">
        <div>
          <div className="flex items-center gap-2">
            <HistoryToggleOffIcon sx={{ fontSize: 18, color: "#32d583" }} />
            <h2 className="text-sm font-mono font-bold uppercase tracking-wider text-white">
              Timeline Replay Scrubber
            </h2>
          </div>
          <p className="text-xs text-[#8a8a8a] mt-0.5">
            Browse the most recent recorded events.
            {hasOlder && <Link className="ml-1 text-[#32d583] underline" to="/replay">Open older history</Link>}
          </p>
        </div>
        <span className="text-xs font-mono px-2.5 py-1 rounded-full bg-[#171717] text-white border border-[#262626]">
          Step {sliderIndex + 1} of {allReplayEvents.length}
        </span>
      </div>

      {showHistory && (
        <section className="mb-6 border-b border-[#262626] pb-4">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-white">Recorded history</h3>
            <Link className="text-xs text-[#32d583] underline" to="/replay">View full replay</Link>
          </div>
          <p className="mb-3 text-xs text-[#8a8a8a]">
            The selected feed is empty. These examples keep their original recording dates.
          </p>
          <ul className="divide-y divide-[#262626]">
            {allReplayEvents.slice(-4).reverse().map((event) => (
              <li key={event.seq} className="flex flex-wrap items-center justify-between gap-2 py-2 text-xs">
                <span className="font-semibold text-white">{event.symbol.replace(".NS", "")}</span>
                <span className="capitalize text-[#b0b0b0]">{event.event_type.replaceAll("_", " ")}</span>
                <time className="text-[#8a8a8a]" dateTime={event.occurred_at}>
                  {historyDate.format(new Date(event.occurred_at))}
                </time>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* Slider input */}
      <div className="my-6">
        <input
          type="range"
          aria-label="Recent replay event"
          min="0"
          max={allReplayEvents.length - 1}
          value={sliderIndex}
          onChange={(e) => setSliderIndex(Number(e.target.value))}
          className="w-full h-1.5 bg-[#1f1f1f] rounded-lg appearance-none cursor-pointer accent-[#32d583]"
        />
        <div className="flex justify-between text-[11px] text-[#666666] mt-2 font-mono">
          <span>First loaded (Seq #{allReplayEvents[0]?.seq})</span>
          <span>Latest (Seq #{allReplayEvents[allReplayEvents.length - 1]?.seq})</span>
        </div>
      </div>

      {/* Active step preview */}
      <div className="bg-[#121212] border border-[#1f1f1f] rounded-xl p-4 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <span className="text-white font-bold text-base font-mono">
              {currentEvent.symbol.replace(".NS", "")}
            </span>
            <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-[#1a1a1a] text-[#8a8a8a] border border-[#2a2a2a] uppercase">
              {currentEvent.event_type.replace("_", " ")}
            </span>
          </div>
          <span className="text-[11px] text-[#8a8a8a] block mt-1 font-mono">
            {formatIST(currentEvent.occurred_at)}
          </span>
        </div>

        <div className="text-right flex items-center gap-6">
          <div>
            <span className="text-[10px] uppercase font-mono text-[#8a8a8a] block">Price</span>
            <span className="text-sm font-mono font-bold text-white">
              ₹{Number(currentEvent.price_at_event).toFixed(2)}
            </span>
          </div>
          <div>
            <span className="text-[10px] uppercase font-mono text-[#8a8a8a] block">Materiality</span>
            <span className="text-sm font-mono font-bold text-[#32d583]">
              {Math.round(currentEvent.materiality_score)} / 100
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
