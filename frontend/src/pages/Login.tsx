import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError } from "../api/client";
import { inputStyle, primaryButtonStyle } from "../components/formStyles";
import { useAuth } from "../hooks/useAuth";

export function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email, password);
      navigate("/");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 24,
      }}
    >
      <div
        style={{
          width: "100%",
          maxWidth: 380,
          background: "var(--surface)",
          border: "1px solid var(--border)",
          borderRadius: 16,
          padding: 32,
          boxShadow: "var(--shadow-md)",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 24 }}>
          <span className="topnav-mark">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <circle cx="11" cy="11" r="6.5" stroke="white" strokeWidth="2.2" />
              <path d="M20 20l-4.2-4.2" stroke="white" strokeWidth="2.2" strokeLinecap="round" />
            </svg>
          </span>
          <div style={{ fontWeight: 800, fontSize: 15 }}>Opportunity Finder</div>
        </div>

        <h1 style={{ fontSize: 21, fontWeight: 800, letterSpacing: "-0.015em", margin: "0 0 4px 0" }}>Welcome back</h1>
        <div style={{ fontSize: 13, color: "var(--text-faint)", marginBottom: 20 }}>Log in to find and track local opportunities.</div>

        <form onSubmit={onSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <label htmlFor="login-email" style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" }}>Email</label>
            <input
              id="login-email"
              autoComplete="email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              style={inputStyle}
            />
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <label htmlFor="login-password" style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" }}>Password</label>
            <input
              id="login-password"
              autoComplete="current-password"
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              style={inputStyle}
            />
          </div>

          {error && <div role="alert" style={{ fontSize: 13, color: "var(--danger)" }}>{error}</div>}

          <button type="submit" disabled={submitting} className="btn-primary" style={primaryButtonStyle}>
            {submitting ? "Logging in…" : "Log in"}
          </button>
        </form>

        <div style={{ textAlign: "center", marginTop: 16, fontSize: 13, color: "var(--text-faint)" }}>
          No account? <Link to="/register">Register</Link>
        </div>
      </div>
    </div>
  );
}
