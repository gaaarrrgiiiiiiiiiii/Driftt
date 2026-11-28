import { useEffect, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import api from "../api/client";

const currency = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const money = (value) => value == null ? "—" : currency.format(value);
const marketTime = new Intl.DateTimeFormat("en-IN", {
  dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata",
});
const sample = {
  symbol: "Example holding",
  invested: 10000,
  market_value: 10380,
  profit_loss: 380,
  return_pct: 3.8,
  history: [
    { date: "Day 1", profit_loss: 0 },
    { date: "Day 2", profit_loss: -120 },
    { date: "Day 3", profit_loss: 185 },
    { date: "Day 4", profit_loss: 380 },
  ],
};

export default function Portfolio({ data, error, onRetry }) {
  const [selected, setSelected] = useState("");
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState("");
  const [confirmRemoval, setConfirmRemoval] = useState(false);
  useEffect(() => {
    setConfirmRemoval(false);
    setRemoveError("");
  }, [selected]);
  const demo = data?.demo;
  const positions = demo ? [sample] : data?.positions || [];
  const position = positions.find((item) => item.symbol === selected) || positions[0];
  const totals = demo ? sample : data;
  const covered = demo ? 1 : data?.priced_count ?? 0;

  async function remove() {
    setRemoving(true);
    setRemoveError("");
    try {
      await api.delete(`/portfolio/${encodeURIComponent(position.symbol)}`);
      setSelected("");
      setConfirmRemoval(false);
      onRetry();
    } catch {
      setRemoveError("Could not remove the holding. Try again.");
    } finally {
      setRemoving(false);
    }
  }

  return (
    <section aria-labelledby="portfolio-heading" className="mb-6 space-y-4 rounded-2xl border border-[#222] bg-[#0d0d0d] p-5">
      <h2 id="portfolio-heading" className="text-lg font-bold text-white">Portfolio performance</h2>
      {error ? (
        <p role="alert" className="text-sm text-rose-300">
          Could not refresh holdings. <button type="button" onClick={onRetry} className="underline">Retry</button>
        </p>
      ) : !data && <p role="status" className="text-sm text-[#aaa]">Loading holdings…</p>}
      {data && positions.length === 0 && (
        <p className="text-sm text-[#aaa]">Enter an investment when adding a ticker to start tracking it.</p>
      )}
      {position && (
        <>
          {demo && <p className="text-sm text-[#aaa]">Illustrative demo with sample prices. Sign in to a personal account to track your holdings.</p>}
          {!demo && (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <Metric label="Total invested" value={totals.total_invested} />
              <Metric label="Market value of priced holdings" value={totals.market_value} />
              <Metric label="Unrealized P&L on priced holdings" value={totals.profit_loss} signed />
            </div>
          )}
          {!demo && covered < positions.length && (
            <p className="text-sm text-amber-300">Prices available for {covered} of {positions.length} holdings.</p>
          )}
          <label className="block text-xs text-[#aaa]">
            Holding
            <select value={position.symbol} onChange={(event) => setSelected(event.target.value)}
              disabled={removing}
              className="ml-3 rounded-lg border border-[#333] bg-[#121212] p-2 text-white">
              {positions.map((item) => <option key={item.symbol} value={item.symbol}>{item.symbol.replace(/\.NS$/, "")}</option>)}
            </select>
          </label>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Metric label="Invested" value={position.invested} />
            <Metric label="Market value" value={position.market_value} />
            <Metric label={position.return_pct == null ? "Unrealized P&L" : `Unrealized P&L (${position.return_pct}%)`}
              value={position.profit_loss} signed />
          </div>
          {!demo && (
            <p className="text-xs text-[#aaa]">
              {position.quote_at ? `Quote from ${marketTime.format(new Date(position.quote_at))} IST.` : "Waiting for a price with a confirmed timestamp."}
              {position.quote_conflict && " Quote sources disagree."}
            </p>
          )}
          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-white">Daily unrealized profit and loss</h3>
            {position.history.length ? (
              <>
                <div role="img" aria-label="Daily unrealized profit and loss chart" className="h-52 min-w-0">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={position.history} margin={{ left: 15, right: 15, top: 10 }}>
                      <CartesianGrid vertical={false} stroke="#252525" />
                      <XAxis dataKey="date" tick={{ fontSize: 11, fill: "#aaa" }} minTickGap={24} />
                      <YAxis tick={{ fontSize: 11, fill: "#aaa" }} tickFormatter={money} width={92} />
                      <Tooltip formatter={(value) => [money(value), "Unrealized P&L"]}
                        contentStyle={{ background: "#161616", borderColor: "#444", color: "white" }} />
                      <ReferenceLine y={0} stroke="#666" />
                      <Line type="linear" dataKey="profit_loss" stroke="#32d583" strokeWidth={2} dot={position.history.length < 8} />
                    </LineChart>
                  </ResponsiveContainer>
                </div>
                <details className="text-xs text-[#aaa]">
                  <summary className="cursor-pointer">Daily values</summary>
                  <ul className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {position.history.map((point) => <li key={point.date}>{point.date} · {money(point.profit_loss)}</li>)}
                  </ul>
                </details>
              </>
            ) : <p className="text-sm text-[#aaa]">Daily history starts once a quote is recorded for this holding.</p>}
          </div>
          {!demo && (
            <>
              <p className="text-xs text-[#aaa]">Estimates use the last recorded quote on each available trading day, up to 90 calendar days. Fees, dividends and sales are excluded.</p>
              {confirmRemoval ? (
                <div className="flex flex-wrap items-center gap-3 text-xs text-[#aaa]">
                  <span>Remove this holding and its portfolio history?</span>
                  <button type="button" disabled={removing} onClick={remove} className="text-rose-300 underline">Remove holding</button>
                  <button type="button" disabled={removing} onClick={() => setConfirmRemoval(false)} className="underline">Cancel</button>
                </div>
              ) : <button type="button" onClick={() => setConfirmRemoval(true)} className="text-xs text-[#aaa] underline">Remove holding</button>}
              {removeError && <p role="alert" className="text-xs text-rose-300">{removeError}</p>}
            </>
          )}
        </>
      )}
    </section>
  );
}

function Metric({ label, value, signed }) {
  const color = signed && Number(value) !== 0 ? Number(value) > 0 ? "text-[#32d583]" : "text-rose-300" : "text-white";
  return <div><p className="text-xs text-[#aaa]">{label}</p><p className={`font-mono font-semibold ${color}`}>{value > 0 && signed ? "+" : ""}{money(value)}</p></div>;
}
