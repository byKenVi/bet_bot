import React, { useEffect, useState } from "react";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import Home from "./pages/Home";
import Today from "./pages/Today";
import History from "./pages/History";
import Stats from "./pages/Stats";
import Settings from "./pages/Settings";
import "./App.css";

export default function App() {
  const [wsConnected, setWsConnected] = useState(false);
  const [liveUpdate, setLiveUpdate] = useState(null);

  useEffect(() => {
    const wsUrl = (window.location.protocol === "https:" ? "wss:" : "ws:") +
      "//" + window.location.host + "/ws";
    let ws;
    function connect() {
      ws = new WebSocket(wsUrl);
      ws.onopen = () => setWsConnected(true);
      ws.onclose = () => {
        setWsConnected(false);
        setTimeout(connect, 5000);
      };
      ws.onmessage = (e) => {
        try { setLiveUpdate(JSON.parse(e.data)); } catch {}
      };
    }
    connect();
    return () => ws?.close();
  }, []);

  return (
    <BrowserRouter>
      <div className="app">
        <main className="main-content">
          <Routes>
            <Route path="/" element={<Home liveUpdate={liveUpdate} />} />
            <Route path="/today" element={<Today liveUpdate={liveUpdate} />} />
            <Route path="/history" element={<History />} />
            <Route path="/stats" element={<Stats />} />
            <Route path="/settings" element={<Settings />} />
          </Routes>
        </main>
        <nav className="bottom-nav">
          <NavLink to="/" end className={({ isActive }) => isActive ? "nav-item active" : "nav-item"}>
            <span className="nav-icon">📊</span>
            <span className="nav-label">Accueil</span>
          </NavLink>
          <NavLink to="/today" className={({ isActive }) => isActive ? "nav-item active" : "nav-item"}>
            <span className="nav-icon">🎯</span>
            <span className="nav-label">Aujourd'hui</span>
          </NavLink>
          <NavLink to="/history" className={({ isActive }) => isActive ? "nav-item active" : "nav-item"}>
            <span className="nav-icon">📋</span>
            <span className="nav-label">Historique</span>
          </NavLink>
          <NavLink to="/stats" className={({ isActive }) => isActive ? "nav-item active" : "nav-item"}>
            <span className="nav-icon">📈</span>
            <span className="nav-label">Stats</span>
          </NavLink>
          <NavLink to="/settings" className={({ isActive }) => isActive ? "nav-item active" : "nav-item"}>
            <span className="nav-icon">⚙️</span>
            <span className="nav-label">Réglages</span>
          </NavLink>
        </nav>
        {wsConnected && <div className="ws-dot" title="Temps réel connecté" />}
      </div>
    </BrowserRouter>
  );
}
