import { Link } from "react-router-dom";
import { useAuth } from "../hooks/useAuth";

function initialsOf(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");
}

export function TopNav({ active }: { active: "discover" | "pipeline" }) {
  const { user, logout } = useAuth();

  const pillStyle = (isActive: boolean): React.CSSProperties => ({
    padding: "7px 14px",
    borderRadius: 7,
    fontSize: 13.5,
    fontWeight: 600,
    color: isActive ? "var(--accent)" : "var(--text-soft)",
    background: isActive ? "var(--accent-soft)" : "transparent",
    cursor: "pointer",
  });

  return (
    <div
      style={{
        height: 60,
        flexShrink: 0,
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        padding: "0 28px",
        borderBottom: "1px solid var(--border)",
        background: "var(--surface)",
      }}
    >
      <Link to="/" style={{ display: "flex", alignItems: "center", gap: 10, color: "var(--text)" }}>
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
          <circle cx="12" cy="12" r="9" stroke="var(--accent)" strokeWidth="1.8" />
          <path
            d="M12 7v5l3.5 2"
            stroke="var(--accent)"
            strokeWidth="1.8"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
        <div style={{ fontWeight: 800, fontSize: 15, letterSpacing: "-0.01em" }}>Opportunity Finder</div>
      </Link>

      <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
        <Link to="/" style={pillStyle(active === "discover")}>
          Discover
        </Link>
        <Link to="/pipeline" style={pillStyle(active === "pipeline")}>
          Pipeline
        </Link>
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
        <div
          onClick={logout}
          title={user ? `${user.display_name} (${user.email}) — click to log out` : undefined}
          style={{
            width: 30,
            height: 30,
            borderRadius: "50%",
            background: "var(--accent)",
            color: "white",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            fontSize: 12,
            fontWeight: 700,
            cursor: "pointer",
          }}
        >
          {user ? initialsOf(user.display_name) : "?"}
        </div>
      </div>
    </div>
  );
}
