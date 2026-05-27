import React from "react";

export default function BacktestWidget({ backtest }) {
  if (!backtest || !backtest.roi) {
    return (
      <div className="card">
        <p className="card-title">Backtesting 2024/2025</p>
        <p style={{ fontSize: 13, color: "var(--text-muted)" }}>
          Données en cours de chargement...
        </p>
      </div>
    );
  }

  const roi = (backtest.roi * 100).toFixed(1);
  const wr = (backtest.win_rate * 100).toFixed(1);
  const roiColor = backtest.roi >= 0 ? "var(--green)" : "var(--red)";

  return (
    <div className="card">
      <p className="card-title">Backtesting 2024/2025</p>
      <p style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 12, lineHeight: 1.5 }}>
        Simulation de ce que le modèle aurait fait sur la saison passée.
      </p>
      <div style={{ display: "flex", gap: 12 }}>
        <div style={{
          flex: 1, background: "var(--surface2)",
          borderRadius: 8, padding: "10px 12px", textAlign: "center",
        }}>
          <p style={{ fontSize: 11, color: "var(--text-muted)" }}>ROI simulé</p>
          <p style={{ fontSize: 22, fontWeight: 800, color: roiColor, marginTop: 2 }}>
            {roi >= 0 ? "+" : ""}{roi}%
          </p>
        </div>
        <div style={{
          flex: 1, background: "var(--surface2)",
          borderRadius: 8, padding: "10px 12px", textAlign: "center",
        }}>
          <p style={{ fontSize: 11, color: "var(--text-muted)" }}>Win rate</p>
          <p style={{ fontSize: 22, fontWeight: 800, color: "var(--text)", marginTop: 2 }}>
            {wr}%
          </p>
        </div>
        <div style={{
          flex: 1, background: "var(--surface2)",
          borderRadius: 8, padding: "10px 12px", textAlign: "center",
        }}>
          <p style={{ fontSize: 11, color: "var(--text-muted)" }}>Paris</p>
          <p style={{ fontSize: 22, fontWeight: 800, color: "var(--text)", marginTop: 2 }}>
            {backtest.total_bets}
          </p>
        </div>
      </div>
      {backtest.league && (
        <p style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 8 }}>
          Données : {backtest.league}
        </p>
      )}
    </div>
  );
}
