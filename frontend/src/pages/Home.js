import React, { useEffect, useState } from "react";
import BankrollChart from "../components/BankrollChart";
import BacktestWidget from "../components/BacktestWidget";
import PhaseIndicator from "../components/PhaseIndicator";
import { api } from "../api";

function StatCard({ label, value, sub, color }) {
  return (
    <div style={{
      background: "var(--surface)",
      border: "1px solid var(--border)",
      borderRadius: 10,
      padding: "12px 14px",
    }}>
      <p style={{ fontSize: 11, color: "var(--text-muted)", marginBottom: 4 }}>{label}</p>
      <p style={{ fontSize: 20, fontWeight: 800, color: color || "var(--text)" }}>{value}</p>
      {sub && <p style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 2 }}>{sub}</p>}
    </div>
  );
}

export default function Home({ liveUpdate }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  async function load() {
    try {
      const d = await api.getDashboard();
      setData(d);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(); }, []);

  // Actualiser sur update temps réel
  useEffect(() => {
    if (liveUpdate?.type === "bet_settled" || liveUpdate?.type === "bankroll_update") {
      load();
    }
  }, [liveUpdate]);

  if (loading) return <div className="loading">Chargement...</div>;

  const bankroll = data?.bankroll || 10000;
  const initial = data?.bankroll_initial || 10000;
  const pnl = bankroll - initial;
  const pnlPct = (pnl / initial * 100).toFixed(1);
  const dailyPnl = data?.daily_pnl || 0;
  const roi = ((data?.roi || 0) * 100).toFixed(1);
  const winRate = ((data?.win_rate || 0) * 100).toFixed(1);
  const maxDD = ((data?.max_drawdown || 0) * 100).toFixed(1);

  return (
    <div>
      <div style={{ marginBottom: 20 }}>
        <h1 className="page-title">BetBot IA</h1>
        <p className="page-subtitle">Système de paris sportifs intelligent</p>
        <PhaseIndicator phase={data?.phase || "phase_1"} showDesc />
      </div>

      {/* Bankroll principale */}
      <div className="card" style={{ marginBottom: 16 }}>
        <p className="card-title">Bankroll fictive</p>
        <p style={{ fontSize: 32, fontWeight: 900, letterSpacing: "-1px" }}>
          {bankroll.toLocaleString("fr-FR")}{" "}
          <span style={{ fontSize: 16, color: "var(--text-muted)", fontWeight: 500 }}>CFA</span>
        </p>
        <div style={{ display: "flex", gap: 12, marginTop: 8 }}>
          <span style={{
            fontSize: 13, fontWeight: 700,
            color: pnl >= 0 ? "var(--green)" : "var(--red)",
          }}>
            {pnl >= 0 ? "▲" : "▼"} {Math.abs(pnl).toLocaleString("fr-FR")} CFA
            ({pnl >= 0 ? "+" : ""}{pnlPct}%)
          </span>
          <span style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Aujourd'hui : {dailyPnl >= 0 ? "+" : ""}{dailyPnl.toLocaleString("fr-FR")} CFA
          </span>
        </div>
      </div>

      {/* Courbe */}
      <div className="card">
        <p className="card-title">Évolution bankroll</p>
        <BankrollChart data={data?.bankroll_curve || []} height={150} />
      </div>

      {/* Stats grid */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 10, marginBottom: 16 }}>
        <StatCard
          label="ROI cumulé"
          value={`${roi >= 0 ? "+" : ""}${roi}%`}
          color={roi >= 0 ? "var(--green)" : "var(--red)"}
        />
        <StatCard
          label="Win rate"
          value={`${winRate}%`}
          sub={`${data?.total_bets || 0} paris`}
        />
        <StatCard
          label="Max drawdown"
          value={`${maxDD}%`}
          color={maxDD > 15 ? "var(--red)" : "var(--text)"}
        />
      </div>

      {/* Backtest widget */}
      <BacktestWidget backtest={data?.backtest} />
    </div>
  );
}
