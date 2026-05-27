import React, { useEffect, useState } from "react";
import BetCard from "../components/BetCard";
import PhaseIndicator from "../components/PhaseIndicator";
import { api } from "../api";

export default function Today({ liveUpdate }) {
  const [bets, setBets] = useState([]);
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(true);

  async function load() {
    try {
      const [b, s] = await Promise.all([api.getTodayBets(), api.getStatus()]);
      setBets(b);
      setStatus(s);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(); }, []);

  useEffect(() => {
    if (liveUpdate?.type === "new_bet" || liveUpdate?.type === "bet_settled") {
      load();
    }
  }, [liveUpdate]);

  const phase = status?.phase || "phase_1";
  const isPhase3 = phase === "phase_3";

  const pending = bets.filter((b) => b.status === "pending");
  const settled = bets.filter((b) => b.status !== "pending");

  if (loading) return <div className="loading">Chargement des paris...</div>;

  return (
    <div>
      <h1 className="page-title">Aujourd'hui</h1>
      <p className="page-subtitle">
        {new Date().toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" })}
      </p>

      <PhaseIndicator phase={phase} />
      <div style={{ height: 16 }} />

      {isPhase3 && (
        <div style={{
          background: "rgba(239,68,68,0.1)",
          border: "1px solid rgba(239,68,68,0.3)",
          borderRadius: 10,
          padding: "10px 14px",
          marginBottom: 16,
          fontSize: 13,
          color: "#fca5a5",
        }}>
          Mode argent réel actif. Place les paris sur ton bookmaker et confirme ci-dessous.
        </div>
      )}

      {/* Paris en attente */}
      {pending.length > 0 && (
        <div>
          <h2 style={{ fontSize: 14, color: "var(--text-muted)", marginBottom: 10, fontWeight: 600 }}>
            Paris recommandés ({pending.length})
          </h2>
          {pending.map((bet) => (
            <BetCard
              key={bet.bet_id}
              bet={bet}
              showConfirm={isPhase3}
              onConfirmed={load}
            />
          ))}
        </div>
      )}

      {/* Paris réglés */}
      {settled.length > 0 && (
        <div style={{ marginTop: 8 }}>
          <h2 style={{ fontSize: 14, color: "var(--text-muted)", marginBottom: 10, fontWeight: 600 }}>
            Résultats du jour ({settled.length})
          </h2>
          {settled.map((bet) => (
            <BetCard key={bet.bet_id} bet={bet} />
          ))}
        </div>
      )}

      {bets.length === 0 && (
        <div className="empty">
          <p style={{ fontSize: 32, marginBottom: 12 }}>🎯</p>
          <p style={{ fontWeight: 600, marginBottom: 6 }}>Pas de paris aujourd'hui</p>
          <p>Le modèle n'a trouvé aucun edge suffisant ({">"}7%) pour recommander un pari.</p>
        </div>
      )}
    </div>
  );
}
