import React from "react";

export default function EdgeBar({ edge, size = "md" }) {
  const pct = Math.min(Math.max(edge * 100, 0), 30);
  const color = edge >= 0.15 ? "#22c55e" : edge >= 0.10 ? "#f59e0b" : "#3b82f6";
  const h = size === "sm" ? 4 : 6;

  return (
    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
      <div style={{
        flex: 1, height: h, background: "#1e293b",
        borderRadius: h, overflow: "hidden",
      }}>
        <div style={{
          width: `${(pct / 30) * 100}%`,
          height: "100%",
          background: color,
          borderRadius: h,
          transition: "width 0.4s ease",
        }} />
      </div>
      <span style={{ fontSize: size === "sm" ? 11 : 13, color, fontWeight: 700, minWidth: 38 }}>
        {(edge * 100).toFixed(1)}%
      </span>
    </div>
  );
}
