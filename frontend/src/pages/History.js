import React, { useEffect, useState } from "react";
import BetCard from "../components/BetCard";
import { api } from "../api";

const MARKETS = ["Tous", "1x2", "over_under_2_5", "btts"];
const STATUSES = ["Tous", "pending", "won", "lost"];

export default function History() {
  const [bets, setBets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [market, setMarket] = useState("Tous");
  const [status, setStatus] = useState("Tous");
  const [offset, setOffset] = useState(0);
  const [hasMore, setHasMore] = useState(true);

  async function load(reset = false) {
    setLoading(true);
    const newOffset = reset ? 0 : offset;
    try {
      const params = { limit: 20, offset: newOffset };
      if (market !== "Tous") params.market = market;
      if (status !== "Tous") params.status = status;
      const data = await api.getBetsHistory(params);
      if (reset) {
        setBets(data);
      } else {
        setBets((prev) => [...prev, ...data]);
      }
      setHasMore(data.length === 20);
      if (reset) setOffset(20); else setOffset((o) => o + 20);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { load(true); }, [market, status]);

  const FilterPill = ({ label, value, active, onClick }) => (
    <button
      onClick={onClick}
      style={{
        padding: "6px 12px",
        borderRadius: 20,
        border: `1px solid ${active ? "var(--accent)" : "var(--border)"}`,
        background: active ? "rgba(59,130,246,0.15)" : "transparent",
        color: active ? "var(--accent)" : "var(--text-muted)",
        fontSize: 12,
        fontWeight: active ? 600 : 400,
        cursor: "pointer",
      }}
    >
      {label}
    </button>
  );

  return (
    <div>
      <h1 className="page-title">Historique</h1>
      <p className="page-subtitle">Tous les paris — filtrés par marché et statut</p>

      {/* Filtres Marché */}
      <div style={{ display: "flex", gap: 8, overflowX: "auto", paddingBottom: 4, marginBottom: 8 }}>
        {MARKETS.map((m) => (
          <FilterPill
            key={m}
            label={m === "over_under_2_5" ? "O/U 2.5" : m === "btts" ? "BTTS" : m === "1x2" ? "1X2" : m}
            active={market === m}
            onClick={() => setMarket(m)}
          />
        ))}
      </div>

      {/* Filtres Statut */}
      <div style={{ display: "flex", gap: 8, overflowX: "auto", paddingBottom: 4, marginBottom: 16 }}>
        {STATUSES.map((s) => (
          <FilterPill
            key={s}
            label={s === "won" ? "Gagnés" : s === "lost" ? "Perdus" : s === "pending" ? "En attente" : s}
            active={status === s}
            onClick={() => setStatus(s)}
          />
        ))}
      </div>

      {/* Liste */}
      {bets.map((bet) => <BetCard key={bet.bet_id} bet={bet} />)}

      {loading && <div className="loading">Chargement...</div>}

      {!loading && bets.length === 0 && (
        <div className="empty">
          <p>Aucun pari ne correspond à ces filtres.</p>
        </div>
      )}

      {hasMore && !loading && (
        <button
          className="btn btn-outline btn-full"
          onClick={() => load(false)}
          style={{ marginTop: 8 }}
        >
          Charger plus
        </button>
      )}
    </div>
  );
}
