import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { OutreachStatus } from "../api/types";
import { useAuth } from "../hooks/useAuth";

function initialsOf(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");
}

type NavKey = "discover" | "pipeline" | "outreach" | "inbox" | "settings";

const LINKS: { key: NavKey; to: string; label: string }[] = [
  { key: "discover", to: "/", label: "Discover" },
  { key: "pipeline", to: "/pipeline", label: "Pipeline" },
  { key: "outreach", to: "/outreach", label: "Outreach" },
  { key: "inbox", to: "/inbox", label: "Inbox" },
  { key: "settings", to: "/settings", label: "Settings" },
];

export function TopNav({ active }: { active: NavKey }) {
  const { user, logout } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  // Shares its cache with the Outreach and Inbox pages.
  const { data: status } = useQuery({
    queryKey: ["outreach-status"],
    queryFn: () => api.get<OutreachStatus>("/outreach/status"),
    enabled: !!user,
    staleTime: 60_000,
  });
  const waiting = status?.replies_waiting ?? 0;

  // Close the account menu on an outside click or Escape.
  useEffect(() => {
    if (!menuOpen) return;
    const onPointer = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [menuOpen]);

  return (
    <header className="topnav">
      <Link to="/" className="topnav-brand" aria-label="Opportunity Finder home">
        <span className="topnav-mark">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <circle cx="11" cy="11" r="6.5" stroke="white" strokeWidth="2.2" />
            <path d="M20 20l-4.2-4.2" stroke="white" strokeWidth="2.2" strokeLinecap="round" />
          </svg>
        </span>
        <span className="topnav-name">Opportunity Finder</span>
      </Link>

      <nav className="topnav-links" aria-label="Main">
        {LINKS.map((link) => (
          <Link
            key={link.key}
            to={link.to}
            className={`nav-pill${active === link.key ? " active" : ""}`}
            aria-current={active === link.key ? "page" : undefined}
          >
            {link.label}
            {link.key === "inbox" && waiting > 0 && (
              <span
                className="mono"
                aria-label={`${waiting} waiting`}
                style={{
                  marginLeft: 6,
                  padding: "1px 6px",
                  borderRadius: 9,
                  background: "var(--accent)",
                  color: "white",
                  fontSize: 10.5,
                  fontWeight: 700,
                }}
              >
                {waiting}
              </span>
            )}
          </Link>
        ))}
      </nav>

      <div ref={menuRef} style={{ position: "relative", display: "flex", alignItems: "center" }}>
        <button
          type="button"
          className="avatar-button"
          onClick={() => setMenuOpen((v) => !v)}
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          aria-label="Account menu"
        >
          {user ? initialsOf(user.display_name) : "?"}
        </button>
        {menuOpen && (
          <div className="account-menu" role="menu">
            {user && (
              <div style={{ padding: "8px 10px 10px 10px", borderBottom: "1px solid var(--border)", marginBottom: 6 }}>
                <div style={{ fontSize: 13, fontWeight: 700, color: "var(--text)" }}>{user.display_name}</div>
                <div style={{ fontSize: 12, color: "var(--text-faint)", marginTop: 2, overflowWrap: "anywhere" }}>{user.email}</div>
              </div>
            )}
            <Link to="/settings" role="menuitem" className="account-menu-item" onClick={() => setMenuOpen(false)}>
              Settings
            </Link>
            <button type="button" role="menuitem" className="account-menu-item" onClick={logout}>
              Log out
            </button>
          </div>
        )}
      </div>
    </header>
  );
}
