import React, { useEffect, useState } from "react";
import PhaseIndicator from "../components/PhaseIndicator";
import { api } from "../api";

function Toggle({ checked, onChange, label, desc }) {
  return (
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 0", borderBottom: "1px solid var(--border)" }}>
      <div style={{ flex: 1, paddingRight: 16 }}>
        <p style={{ fontSize: 14, fontWeight: 600 }}>{label}</p>
        {desc && <p style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>{desc}</p>}
      </div>
      <div
        onClick={onChange}
        style={{
          width: 44, height: 26, borderRadius: 13, cursor: "pointer",
          background: checked ? "var(--accent)" : "var(--surface2)",
          border: "1px solid var(--border)",
          position: "relative", transition: "background 0.2s", flexShrink: 0,
        }}
      >
        <div style={{
          position: "absolute",
          top: 3, left: checked ? 21 : 3,
          width: 18, height: 18,
          borderRadius: "50%", background: "white",
          transition: "left 0.2s",
          boxShadow: "0 1px 3px rgba(0,0,0,0.4)",
        }} />
      </div>
    </div>
  );
}

function CriterionRow({ label, value, ok, threshold, format = "pct" }) {
  const formatted = format === "pct" ? `${(value * 100).toFixed(1)}%` : value?.toFixed(2);
  const thresholdFmt = format === "pct" ? `${(threshold * 100).toFixed(0)}%` : threshold;
  return (
    <div className="stat-row">
      <span style={{ fontSize: 13, color: "var(--text-muted)" }}>{label}</span>
      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <span style={{ fontWeight: 700, color: ok ? "var(--green)" : "var(--red)" }}>
          {formatted}
        </span>
        <span style={{ fontSize: 11, color: "var(--text-muted)" }}>seuil: {thresholdFmt}</span>
        <span>{ok ? "✓" : "✗"}</span>
      </div>
    </div>
  );
}

export default function Settings() {
  const [status, setStatus] = useState(null);
  const [eligibility, setEligibility] = useState(null);
  const [notifEnabled, setNotifEnabled] = useState(true);
  const [phase3Bankroll, setPhase3Bankroll] = useState("");
  const [confirmPhase3, setConfirmPhase3] = useState(false);
  const [activating, setActivating] = useState(false);
  const [testingNotif, setTestingNotif] = useState(false);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([api.getStatus(), api.getPhase3Eligibility()])
      .then(([s, e]) => { setStatus(s); setEligibility(e); })
      .catch(console.error)
      .finally(() => setLoading(false));
  }, []);

  async function handleActivatePhase3() {
    if (!confirmPhase3) {
      setConfirmPhase3(true);
      return;
    }
    if (!phase3Bankroll || isNaN(parseFloat(phase3Bankroll))) {
      alert("Entre un montant de bankroll valide");
      return;
    }
    setActivating(true);
    try {
      await api.activatePhase3({
        initial_bankroll_reel: parseFloat(phase3Bankroll),
        confirmed: true,
      });
      alert("Phase 3 activée ! Le système envoie maintenant des alertes pour argent réel.");
      const s = await api.getStatus();
      setStatus(s);
      setConfirmPhase3(false);
    } catch (e) {
      alert("Impossible d'activer Phase 3 : " + (e.message || "Erreur"));
    } finally {
      setActivating(false);
    }
  }

  async function handleTestNotif() {
    setTestingNotif(true);
    try {
      const r = await api.testNotification();
      alert(r.sent ? "Notification envoyée !" : "Échec de l'envoi (vérifier les clés Pushover)");
    } catch {
      alert("Erreur lors du test de notification");
    } finally {
      setTestingNotif(false);
    }
  }

  if (loading) return <div className="loading">Chargement...</div>;

  const phase = status?.phase || "phase_1";
  const isPhase3 = phase === "phase_3";

  return (
    <div>
      <h1 className="page-title">Réglages</h1>
      <p className="page-subtitle">Configuration du système</p>

      {/* Phase actuelle */}
      <div className="card">
        <p className="card-title">Phase active</p>
        <PhaseIndicator phase={phase} showDesc />
        {status?.phase_2_end && phase === "phase_2" && (
          <p style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 10 }}>
            Fin Phase 2 prévue : {new Date(status.phase_2_end).toLocaleDateString("fr-FR")}
          </p>
        )}
      </div>

      {/* Notifications */}
      <div className="card">
        <p className="card-title">Notifications Pushover</p>
        <Toggle
          checked={notifEnabled}
          onChange={() => setNotifEnabled((v) => !v)}
          label="Activer les notifications"
          desc="Push iPhone pour chaque pari recommandé et résultat"
        />
        <div style={{ marginTop: 12 }}>
          <button
            className="btn btn-outline btn-full"
            onClick={handleTestNotif}
            disabled={testingNotif}
          >
            {testingNotif ? "Envoi..." : "Envoyer une notification test"}
          </button>
        </div>
      </div>

      {/* Bankroll info */}
      <div className="card">
        <p className="card-title">Bankroll</p>
        <div className="stat-row">
          <span style={{ color: "var(--text-muted)", fontSize: 13 }}>Fictive actuelle</span>
          <span style={{ fontWeight: 700 }}>{status?.bankroll_fictif?.toLocaleString("fr-FR")} CFA</span>
        </div>
        {isPhase3 && (
          <div className="stat-row">
            <span style={{ color: "var(--text-muted)", fontSize: 13 }}>Réelle actuelle</span>
            <span style={{ fontWeight: 700, color: "var(--green)" }}>
              {status?.bankroll_reel?.toLocaleString("fr-FR")} CFA
            </span>
          </div>
        )}
      </div>

      {/* Phase 3 — critères + activation */}
      {!isPhase3 && phase === "phase_2" && eligibility && (
        <div className="card">
          <p className="card-title">Critères Phase 3</p>
          <CriterionRow
            label="ROI Phase 2"
            value={eligibility.roi || 0}
            ok={eligibility.roi_ok}
            threshold={eligibility.roi_threshold}
          />
          <CriterionRow
            label="Win rate"
            value={eligibility.win_rate || 0}
            ok={eligibility.win_ok}
            threshold={eligibility.win_threshold}
          />
          <CriterionRow
            label="Max drawdown"
            value={eligibility.max_drawdown || 0}
            ok={eligibility.dd_ok}
            threshold={eligibility.dd_threshold}
          />

          {eligibility.eligible ? (
            <div style={{ marginTop: 16 }}>
              <div style={{
                background: "rgba(34,197,94,0.1)",
                border: "1px solid rgba(34,197,94,0.3)",
                borderRadius: 8, padding: "10px 12px", marginBottom: 14,
              }}>
                <p style={{ fontSize: 13, color: "var(--green)", fontWeight: 600 }}>
                  ✓ Tous les critères sont atteints !
                </p>
                <p style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
                  Tu peux passer en argent réel.
                </p>
              </div>

              <div style={{ marginBottom: 12 }}>
                <label style={{ fontSize: 13, color: "var(--text-muted)", display: "block", marginBottom: 6 }}>
                  Bankroll réelle de départ (CFA)
                </label>
                <input
                  type="number"
                  placeholder="Ex: 50000"
                  value={phase3Bankroll}
                  onChange={(e) => setPhase3Bankroll(e.target.value)}
                />
              </div>

              {confirmPhase3 && (
                <div style={{
                  background: "rgba(239,68,68,0.1)",
                  border: "1px solid rgba(239,68,68,0.3)",
                  borderRadius: 8, padding: "10px 12px", marginBottom: 12,
                  fontSize: 13, color: "#fca5a5",
                }}>
                  Confirmation requise : tu vas basculer en argent réel. Cette action engage de vraies mises.
                  Clique à nouveau pour confirmer.
                </div>
              )}

              <button
                className={`btn ${confirmPhase3 ? "btn-danger" : "btn-primary"} btn-full`}
                onClick={handleActivatePhase3}
                disabled={activating || !phase3Bankroll}
              >
                {activating ? "Activation..." : confirmPhase3 ? "Confirmer — Passer en argent réel" : "Activer Phase 3"}
              </button>
            </div>
          ) : (
            <p style={{ marginTop: 12, fontSize: 13, color: "var(--text-muted)" }}>
              En attente que tous les critères soient atteints.
            </p>
          )}
        </div>
      )}

      {isPhase3 && (
        <div className="card">
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
            <div style={{ width: 8, height: 8, borderRadius: "50%", background: "var(--green)", boxShadow: "0 0 6px var(--green)" }} />
            <p style={{ fontWeight: 700, color: "var(--green)" }}>Phase 3 active — Argent réel</p>
          </div>
          <p style={{ fontSize: 13, color: "var(--text-muted)" }}>
            Activée le {status?.phase_3_activation_date ?
              new Date(status.phase_3_activation_date).toLocaleDateString("fr-FR") : "—"}
          </p>
        </div>
      )}

      {/* Infos système */}
      <div className="card">
        <p className="card-title">Système</p>
        <div className="stat-row">
          <span style={{ color: "var(--text-muted)", fontSize: 13 }}>Version</span>
          <span>BetBot IA v1.0</span>
        </div>
        <div className="stat-row">
          <span style={{ color: "var(--text-muted)", fontSize: 13 }}>Stack</span>
          <span style={{ fontSize: 12 }}>FastAPI + XGBoost + Poisson</span>
        </div>
      </div>
    </div>
  );
}
