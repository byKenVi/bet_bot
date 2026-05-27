import React, { useEffect, useState } from "react";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  ScatterChart, Scatter, LineChart, Line, ReferenceLine,
} from "recharts";
import { api } from "../api";

function SectionTitle({ children }) {
  return (
    <h2 style={{ fontSize: 14, fontWeight: 700, color: "var(--text-muted)", marginBottom: 12, marginTop: 20, textTransform: "uppercase", letterSpacing: 0.5 }}>
      {children}
    </h2>
  );
}

function RoiBar({ label, data }) {
  const entries = Object.entries(data || {}).map(([k, v]) => ({
    name: k.length > 14 ? k.slice(0, 12) + "…" : k,
    roi: parseFloat((v.roi * 100).toFixed(1)),
    bets: v.bets,
  }));

  if (!entries.length) return <p style={{ color: "var(--text-muted)", fontSize: 13 }}>Pas encore de données.</p>;

  return (
    <ResponsiveContainer width="100%" height={Math.max(entries.length * 40, 120)}>
      <BarChart data={entries} layout="vertical" margin={{ left: 4, right: 20, top: 0, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" horizontal={false} />
        <XAxis type="number" tickFormatter={(v) => `${v}%`} tick={{ fill: "#64748b", fontSize: 10 }} axisLine={false} tickLine={false} />
        <YAxis type="category" dataKey="name" tick={{ fill: "#94a3b8", fontSize: 11 }} axisLine={false} tickLine={false} width={80} />
        <Tooltip formatter={(v) => [`${v}%`, "ROI"]} contentStyle={{ background: "#1e293b", border: "1px solid #334155", borderRadius: 8 }} />
        <ReferenceLine x={0} stroke="#334155" />
        <Bar dataKey="roi" fill="#3b82f6" radius={[0, 4, 4, 0]}
          label={{ position: "right", fontSize: 10, fill: "#94a3b8", formatter: (v) => `${v}%` }} />
      </BarChart>
    </ResponsiveContainer>
  );
}

function CalibrationChart({ data = [] }) {
  if (!data.length) return <p style={{ color: "var(--text-muted)", fontSize: 13 }}>Pas encore de données.</p>;
  return (
    <ResponsiveContainer width="100%" height={200}>
      <ScatterChart margin={{ top: 5, right: 20, bottom: 10, left: -10 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
        <XAxis dataKey="predicted" name="Prob. estimée" tickFormatter={(v) => `${(v * 100).toFixed(0)}%`} tick={{ fill: "#64748b", fontSize: 10 }} axisLine={false} domain={[0, 1]} />
        <YAxis dataKey="actual" name="Win rate réel" tickFormatter={(v) => `${(v * 100).toFixed(0)}%`} tick={{ fill: "#64748b", fontSize: 10 }} axisLine={false} domain={[0, 1]} />
        <Tooltip
          cursor={{ strokeDasharray: "3 3" }}
          content={({ payload }) => {
            if (!payload?.length) return null;
            const d = payload[0].payload;
            return (
              <div style={{ background: "#1e293b", border: "1px solid #334155", borderRadius: 8, padding: "8px 12px", fontSize: 12 }}>
                <p>Estimé : {(d.predicted * 100).toFixed(0)}%</p>
                <p>Réel : {(d.actual * 100).toFixed(0)}%</p>
                <p style={{ color: "#64748b" }}>n={d.n}</p>
              </div>
            );
          }}
        />
        <Scatter data={data} fill="#3b82f6" opacity={0.8} />
        {/* Ligne de calibration parfaite */}
        <Line data={[{ predicted: 0, actual: 0 }, { predicted: 1, actual: 1 }]} type="linear" dataKey="actual" stroke="#334155" dot={false} strokeDasharray="4 4" />
      </ScatterChart>
    </ResponsiveContainer>
  );
}

function EdgeDistribution({ edges = [] }) {
  if (!edges.length) return <p style={{ color: "var(--text-muted)", fontSize: 13 }}>Pas encore de données.</p>;
  const buckets = Array.from({ length: 10 }, (_, i) => {
    const min = i * 3;
    const max = (i + 1) * 3;
    return {
      name: `${min}-${max}%`,
      count: edges.filter((e) => e * 100 >= min && e * 100 < max).length,
    };
  });
  return (
    <ResponsiveContainer width="100%" height={160}>
      <BarChart data={buckets} margin={{ top: 0, right: 5, bottom: 0, left: -20 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
        <XAxis dataKey="name" tick={{ fill: "#64748b", fontSize: 9 }} axisLine={false} tickLine={false} />
        <YAxis tick={{ fill: "#64748b", fontSize: 10 }} axisLine={false} tickLine={false} />
        <Tooltip contentStyle={{ background: "#1e293b", border: "1px solid #334155", borderRadius: 8 }} />
        <Bar dataKey="count" fill="#a855f7" radius={[4, 4, 0, 0]} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export default function Stats() {
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(true);
  const [runningBacktest, setRunningBacktest] = useState(false);

  useEffect(() => {
    api.getStats()
      .then(setStats)
      .catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  async function handleRunBacktest() {
    setRunningBacktest(true);
    try {
      const result = await api.runBacktest();
      alert(`Backtest terminé ! ${result.leagues} ligues analysées.`);
      const s = await api.getStats();
      setStats(s);
    } catch (e) {
      alert("Erreur lors du backtest.");
    } finally {
      setRunningBacktest(false);
    }
  }

  if (loading) return <div className="loading">Chargement des stats...</div>;

  return (
    <div>
      <h1 className="page-title">Statistiques</h1>
      <p className="page-subtitle">Performances du modèle IA</p>

      <SectionTitle>ROI par ligue</SectionTitle>
      <div className="card" style={{ padding: "16px 8px" }}>
        <RoiBar data={stats?.roi_by_league} />
      </div>

      <SectionTitle>ROI par marché</SectionTitle>
      <div className="card" style={{ padding: "16px 8px" }}>
        <RoiBar data={stats?.roi_by_market} />
      </div>

      <SectionTitle>Distribution des edges</SectionTitle>
      <div className="card" style={{ padding: "16px 8px" }}>
        <EdgeDistribution edges={stats?.edge_distribution || []} />
        <p style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 6 }}>
          Répartition des edges détectés (en %)
        </p>
      </div>

      <SectionTitle>Calibration du modèle</SectionTitle>
      <div className="card">
        <p style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 12 }}>
          La diagonale = calibration parfaite. Points au-dessus = modèle sous-estime.
        </p>
        <CalibrationChart data={stats?.calibration || []} />
      </div>

      <SectionTitle>Résultats Backtesting 2024/2025</SectionTitle>
      {stats?.backtest_results?.length > 0 ? (
        stats.backtest_results.map((r) => (
          <div key={r.league} className="card">
            <p style={{ fontWeight: 700, marginBottom: 10 }}>{r.league}</p>
            <div className="stat-row">
              <span style={{ color: "var(--text-muted)", fontSize: 13 }}>ROI</span>
              <span style={{ fontWeight: 700, color: r.roi >= 0 ? "var(--green)" : "var(--red)" }}>
                {r.roi >= 0 ? "+" : ""}{(r.roi * 100).toFixed(1)}%
              </span>
            </div>
            <div className="stat-row">
              <span style={{ color: "var(--text-muted)", fontSize: 13 }}>Win rate</span>
              <span style={{ fontWeight: 700 }}>{(r.win_rate * 100).toFixed(1)}%</span>
            </div>
            <div className="stat-row">
              <span style={{ color: "var(--text-muted)", fontSize: 13 }}>Max drawdown</span>
              <span style={{ fontWeight: 700, color: r.max_drawdown > 0.15 ? "var(--red)" : "var(--text)" }}>
                {(r.max_drawdown * 100).toFixed(1)}%
              </span>
            </div>
            <div className="stat-row">
              <span style={{ color: "var(--text-muted)", fontSize: 13 }}>Paris analysés</span>
              <span>{r.total_bets}</span>
            </div>
          </div>
        ))
      ) : (
        <div className="card">
          <p style={{ fontSize: 13, color: "var(--text-muted)", marginBottom: 14 }}>
            Le backtest n'a pas encore été lancé.
          </p>
          <button
            className="btn btn-primary btn-full"
            onClick={handleRunBacktest}
            disabled={runningBacktest}
          >
            {runningBacktest ? "Backtest en cours..." : "Lancer le backtest 2024/2025"}
          </button>
        </div>
      )}
    </div>
  );
}
