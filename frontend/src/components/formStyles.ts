import type { CSSProperties } from "react";

export const inputStyle: CSSProperties = {
  width: "100%",
  padding: "10px 12px",
  border: "1px solid var(--border-strong)",
  borderRadius: 8,
  fontSize: 14,
  color: "var(--text)",
  background: "var(--surface-sunken)",
};

export const primaryButtonStyle: CSSProperties = {
  marginTop: 4,
  width: "100%",
  padding: 12,
  border: "none",
  borderRadius: 9,
  background: "var(--accent)",
  color: "white",
  fontSize: 14.5,
  fontWeight: 700,
  cursor: "pointer",
  boxShadow: "var(--shadow-sm)",
};
