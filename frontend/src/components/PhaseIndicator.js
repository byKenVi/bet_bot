import React from "react";

const PHASE_CONFIG = {
  phase_1: {
    label: "Phase 1",
    sublabel: "Compétitions de transition",
    color: "#3b82f6",
    bg: "rgba(59,130,246,0.15)",
    desc: "Entraînement du modèle sur MLS, Brasileirão, Nations League. Simulation fictive.",
  },
  phase_2: {
    label: "Phase 2",
    sublabel: "Championnats majeurs — Simulation",
    color: "#f59e0b",
    bg: "rgba(245,158,11,0.15)",
    desc: "PL, L1, Serie A, Bundesliga, La Liga. Simulation 14 jours avec rapport final.",
  },
  phase_3: {
    label: "Phase 3",
    sublabel: "Argent réel",
    color: "#22c55e",
    bg: "rgba(34,197,94,0.15)",
    desc: "Paris confirmés manuellement. Le modèle envoie les recommandations par push.",
  },
};

export default function PhaseIndicator({ phase, showDesc = false }) {
  const config = PHASE_CONFIG[phase] || PHASE_CONFIG.phase_1;

  return (
    <div
      style={{
        background: config.bg,
        border: `1px solid ${config.color}40`,
        borderRadius: 10,
        padding: "10px 14px",
        display: "flex",
        flexDirection: "column",
        gap: 2,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <div
          style={{
            width: 8, height: 8, borderRadius: "50%",
            background: config.color,
            boxShadow: `0 0 6px ${config.color}`,
          }}
        />
        <span style={{ fontWeight: 700, fontSize: 13, color: config.color }}>
          {config.label}
        </span>
        <span style={{ fontSize: 12, color: "#94a3b8" }}>{config.sublabel}</span>
      </div>
      {showDesc && (
        <p style={{ fontSize: 12, color: "#94a3b8", marginTop: 4, lineHeight: 1.5 }}>
          {config.desc}
        </p>
      )}
    </div>
  );
}
