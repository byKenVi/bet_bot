import React, { useState } from "react";
import EdgeBar from "./EdgeBar";
import { api } from "../api";

const MARKET_LABELS = {
  "1x2": "1X2",
  "over_under_2_5": "O/U 2.5",
  "btts": "BTTS",
};
const OUTCOME_LABELS = {
  home: (h) => `Victoire ${h}`,
  draw: () => "Match nul",
  away: (_, a) => `Victoire ${a}`,
  over: () => "Over 2.5",
  under: () => "Under 2.5",
  yes: () => "BTTS Oui",
  no: () => "BTTS Non",
};

function StatusBadge({ status }) {
  const cfg = {
    pending: { label: "En attente", cls: "badge-blue" },
    won: { label: "Gagné ✓", cls: "badge-green" },
    lost: { label: "Perdu ✗", cls: "badge-red" },
    void: { label: "Annulé", cls: "badge-yellow" },
  };
  const { label, cls } = cfg[status] || cfg.pending;
  return <span className={`badge ${cls}`}>{label}</span>;
}

export default function BetCard({ bet, showConfirm = false, onConfirmed }) {
  const [oddReal, setOddReal] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [confirmed, setConfirmed] = useState(bet.confirmed);

  const outcomeLabel =
    OUTCOME_LABELS[bet.outcome]?.(bet.home_team, bet.away_team) || bet.outcome;

  async function handleConfirm() {
    if (!oddReal || isNaN(parseFloat(oddReal))) return;
    setConfirming(true);
    try {
      await api.confirmBet(bet.bet_id, parseFloat(oddReal));
      setConfirmed(true);
      onConfirmed?.();
    } catch (e) {
      alert("Erreur lors de la confirmation");
    } finally {
      setConfirming(false);
    }
  }

  const pnlColor = bet.profit_loss > 0 ? "var(--green)" : bet.profit_loss < 0 ? "var(--red)" : "var(--text-muted)";

  return (
    <div className="card" style={{ position: "relative" }}>
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", marginBottom: 10 }}>
        <div>
          <p style={{ fontSize: 15, fontWeight: 700, lineHeight: 1.3 }}>
            {bet.home_team} <span style={{ color: "var(--text-muted)" }}>vs</span> {bet.away_team}
          </p>
          <p style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 2 }}>{bet.league}</p>
        </div>
        <StatusBadge status={bet.status} />
      </div>

      {/* Marché */}
      <div style={{
        background: "var(--surface2)",
        borderRadius: 8,
        padding: "8px 12px",
        marginBottom: 10,
        display: "flex",
        justifyContent: "space-between",
        alignItems: "center",
      }}>
        <div>
          <span style={{ fontSize: 11, color: "var(--text-muted)" }}>
            {MARKET_LABELS[bet.market] || bet.market}
          </span>
          <p style={{ fontSize: 14, fontWeight: 600, marginTop: 1 }}>{outcomeLabel}</p>
        </div>
        <div style={{ textAlign: "right" }}>
          <span style={{ fontSize: 11, color: "var(--text-muted)" }}>Cote</span>
          <p style={{ fontSize: 18, fontWeight: 800, color: "var(--accent)" }}>{bet.odd?.toFixed(2)}</p>
        </div>
      </div>

      {/* Edge */}
      <div style={{ marginBottom: 10 }}>
        <p style={{ fontSize: 11, color: "var(--text-muted)", marginBottom: 4 }}>Edge modèle</p>
        <EdgeBar edge={bet.edge} />
      </div>

      {/* Mise + résultat */}
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13 }}>
        <span style={{ color: "var(--text-muted)" }}>
          Mise : <strong style={{ color: "var(--text)" }}>{bet.stake?.toLocaleString("fr-FR")} CFA</strong>
        </span>
        {bet.profit_loss != null && (
          <span style={{ fontWeight: 700, color: pnlColor }}>
            {bet.profit_loss >= 0 ? "+" : ""}{bet.profit_loss?.toLocaleString("fr-FR")} CFA
          </span>
        )}
      </div>

      {/* Confirmation Phase 3 */}
      {showConfirm && bet.status === "pending" && !confirmed && (
        <div style={{ marginTop: 14, borderTop: "1px solid var(--border)", paddingTop: 12 }}>
          <p style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 8 }}>
            Pari placé ? Entre la cote obtenue réelle :
          </p>
          <div style={{ display: "flex", gap: 8 }}>
            <input
              type="number"
              step="0.01"
              min="1"
              placeholder="Ex: 1.85"
              value={oddReal}
              onChange={(e) => setOddReal(e.target.value)}
              style={{ flex: 1 }}
            />
            <button
              className="btn btn-primary"
              onClick={handleConfirm}
              disabled={confirming || !oddReal}
              style={{ padding: "10px 16px", fontSize: 13 }}
            >
              {confirming ? "..." : "Confirmer"}
            </button>
          </div>
        </div>
      )}
      {confirmed && bet.status === "pending" && (
        <p style={{ marginTop: 10, fontSize: 12, color: "var(--green)" }}>
          ✓ Pari confirmé — en attente du résultat
        </p>
      )}
    </div>
  );
}
