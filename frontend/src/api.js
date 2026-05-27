/* Client API centralisé avec fallback offline */
const BASE = process.env.REACT_APP_API_URL || "";

async function request(path, options = {}) {
  try {
    const res = await fetch(`${BASE}${path}`, {
      headers: { "Content-Type": "application/json", ...options.headers },
      ...options,
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.json();
  } catch (err) {
    // Fallback cache service worker si offline
    const cached = await caches?.match?.(`${BASE}${path}`);
    if (cached) return cached.json();
    throw err;
  }
}

export const api = {
  getStatus: () => request("/api/status"),
  getDashboard: () => request("/api/dashboard"),
  getTodayBets: () => request("/api/bets/today"),
  getBetsHistory: (params = {}) => {
    const q = new URLSearchParams(params).toString();
    return request(`/api/bets/history${q ? "?" + q : ""}`);
  },
  getStats: () => request("/api/stats"),
  getPhase3Eligibility: () => request("/api/phase3/eligibility"),
  activatePhase3: (payload) =>
    request("/api/phase3/activate", { method: "POST", body: JSON.stringify(payload) }),
  confirmBet: (betId, oddReal) =>
    request(`/api/bets/${betId}/confirm`, {
      method: "POST",
      body: JSON.stringify({ bet_id: betId, odd_real: oddReal }),
    }),
  testNotification: () => request("/api/notifications/test"),
  runBacktest: () => request("/api/backtest/run"),
  getHealth: () => request("/api/health"),
};
