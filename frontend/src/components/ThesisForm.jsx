import { useState } from "react";
import AddIcon from "@mui/icons-material/Add";
import CloseIcon from "@mui/icons-material/Close";

export default function ThesisForm({ onAdd, onCancel, canTrackInvestment }) {
  const [symbol, setSymbol] = useState("");
  const [thesisType, setThesisType] = useState("monitoring");
  const [thesisValue, setThesisValue] = useState("");
  const [thesisEntry, setThesisEntry] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [amount, setAmount] = useState("");
  const [basis, setBasis] = useState("average_price");
  const [basisValue, setBasisValue] = useState("");
  const [error, setError] = useState("");

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!symbol.trim()) return;
    setSubmitting(true);
    setError("");
    try {
      await onAdd(
        symbol.trim().toUpperCase(),
        thesisType,
        thesisType !== "monitoring" && thesisValue ? Number(thesisValue) : null,
        thesisType === "pct_move" && thesisEntry ? Number(thesisEntry) : null,
        canTrackInvestment && amount ? { amount, [basis]: basisValue } : null,
      );
      setSymbol("");
      setThesisValue("");
      setThesisEntry("");
      if (onCancel) onCancel();
    } catch (err) {
      const detail = err.response?.data?.detail;
      setError(typeof detail === "string" ? detail : detail?.[0]?.msg || "Could not add the ticker. Try again.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form
      onSubmit={handleSubmit}
      className="bg-[#0d0d0d] border border-[#1f1f1f] rounded-2xl p-6 mb-8 space-y-4 shadow-xl"
    >
      <div className="flex items-center justify-between border-b border-[#1c1c1c] pb-3">
        <div className="flex items-center gap-2">
          <AddIcon sx={{ fontSize: 16, color: "#32d583" }} />
          <h3 className="text-sm font-mono font-bold text-white uppercase tracking-wider">
            Add Stock & Watch Hypothesis
          </h3>
        </div>
        {onCancel && (
          <button
            type="button"
            onClick={onCancel}
            className="p-1 text-[#8a8a8a] hover:text-white rounded-lg hover:bg-[#1a1a1a] transition"
          >
            <CloseIcon sx={{ fontSize: 16 }} />
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <div>
          <label htmlFor="watch-ticker" className="text-[11px] font-mono text-[#8a8a8a] uppercase block mb-1.5 font-semibold">
            Ticker Symbol (NSE / Yahoo)
          </label>
          <input
            type="text"
            id="watch-ticker"
            required
            placeholder="e.g. RELIANCE.NS, TCS.NS"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            className="w-full bg-[#121212] border border-[#222222] rounded-xl px-3.5 py-2.5 text-xs font-mono text-white focus:outline-none focus:border-[#32d583]"
          />
        </div>

        <div>
          <label className="text-[11px] font-mono text-[#8a8a8a] uppercase block mb-1.5 font-semibold">
            Hypothesis Trigger Type
          </label>
          <select
            value={thesisType}
            onChange={(e) => setThesisType(e.target.value)}
            className="w-full bg-[#121212] border border-[#222222] rounded-xl px-3.5 py-2.5 text-xs text-white focus:outline-none focus:border-[#32d583]"
          >
            <option value="price_level">Specific Price Level Breach (Score ≥90)</option>
            <option value="pct_move">Percentage Move from Entry</option>
            <option value="monitoring">Passive Statistical Monitoring</option>
          </select>
        </div>
      </div>

      {thesisType === "price_level" && (
        <div>
          <label className="text-[11px] font-mono text-[#8a8a8a] uppercase block mb-1.5 font-semibold">
            Target Price Level (₹)
          </label>
          <input
            type="number"
            step="any"
            required
            placeholder="e.g. 1400.00"
            value={thesisValue}
            onChange={(e) => setThesisValue(e.target.value)}
            className="w-full bg-[#121212] border border-[#222222] rounded-xl px-3.5 py-2.5 text-xs font-mono text-white focus:outline-none focus:border-[#32d583]"
          />
          <span className="text-[11px] text-[#666666] mt-1.5 block">
            Breaching this level floors materiality at ≥90 for immediate notification.
          </span>
        </div>
      )}

      {thesisType === "pct_move" && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="text-[11px] font-mono text-[#8a8a8a] uppercase block mb-1.5 font-semibold">
              Entry Price (₹)
            </label>
            <input
              type="number"
              step="any"
              required
              placeholder="e.g. 920.00"
              value={thesisEntry}
              onChange={(e) => setThesisEntry(e.target.value)}
              className="w-full bg-[#121212] border border-[#222222] rounded-xl px-3.5 py-2.5 text-xs font-mono text-white focus:outline-none focus:border-[#32d583]"
            />
          </div>
          <div>
            <label className="text-[11px] font-mono text-[#8a8a8a] uppercase block mb-1.5 font-semibold">
              Target Delta (+/- %)
            </label>
            <input
              type="number"
              step="any"
              required
              placeholder="e.g. 5.0 or -3.0"
              value={thesisValue}
              onChange={(e) => setThesisValue(e.target.value)}
              className="w-full bg-[#121212] border border-[#222222] rounded-xl px-3.5 py-2.5 text-xs font-mono text-white focus:outline-none focus:border-[#32d583]"
            />
          </div>
        </div>
      )}

      {canTrackInvestment && (
        <fieldset className="space-y-3 border-t border-[#222222] pt-4">
          <legend className="text-sm font-semibold text-white">Track an investment (optional)</legend>
          <label className="block text-xs text-[#aaa]">
            Approximate amount invested (₹)
            <input type="number" min="0.01" step="0.01" value={amount}
              onChange={(e) => setAmount(e.target.value)}
              className="mt-1 block w-full rounded-lg border border-[#333] bg-[#121212] p-2.5 text-white" />
          </label>
          {amount && (
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="text-xs text-[#aaa]">
                Calculate from
                <select value={basis} onChange={(e) => { setBasis(e.target.value); setBasisValue(""); }}
                  className="mt-1 block w-full rounded-lg border border-[#333] bg-[#121212] p-2.5 text-white">
                  <option value="average_price">Average purchase price</option>
                  <option value="shares">Shares held</option>
                </select>
              </label>
              <label className="text-xs text-[#aaa]">
                {basis === "shares" ? "Shares held" : "Average purchase price per share (₹)"}
                <input type="number" required min={basis === "shares" ? "0.000001" : "0.0001"}
                  step={basis === "shares" ? "0.000001" : "0.0001"} value={basisValue}
                  onChange={(e) => setBasisValue(e.target.value)}
                  className="mt-1 block w-full rounded-lg border border-[#333] bg-[#121212] p-2.5 text-white" />
              </label>
            </div>
          )}
        </fieldset>
      )}

      {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
      <button
        type="submit"
        disabled={submitting}
        className="w-full bg-[#32d583] hover:bg-[#28b86e] text-black font-bold py-2.5 rounded-xl text-xs transition shadow disabled:opacity-50"
      >
        {submitting ? "Saving…" : "Add to Watchlist"}
      </button>
    </form>
  );
}
