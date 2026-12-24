import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { SignupInfo } from "../api/types";
import { inputStyle, primaryButtonStyle } from "../components/formStyles";
import { useAuth } from "../hooks/useAuth";

export function Register() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [inviteCode, setInviteCode] = useState("");

  const signupInfo = useQuery({
    queryKey: ["signup-info"],
    queryFn: () => api.get<SignupInfo>("/auth/signup-info"),
  });
  const inviteRequired = signupInfo.data?.invite_required ?? false;
  // If the check itself failed we can't tell, so offer the field without requiring it.
  const showInviteCode = inviteRequired || signupInfo.isError;
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await register(email, password, displayName, showInviteCode ? inviteCode.trim() : undefined);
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

        <h1 style={{ fontSize: 21, fontWeight: 800, letterSpacing: "-0.015em", margin: "0 0 20px 0" }}>
          Create your account
        </h1>

        <form onSubmit={onSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <label htmlFor="register-name" style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" }}>Name</label>
            <input id="register-name" required value={displayName} onChange={(e) => setDisplayName(e.target.value)} style={inputStyle} />
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <label htmlFor="register-email" style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" }}>Email</label>
            <input id="register-email" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} style={inputStyle} />
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <label htmlFor="register-password" style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" }}>Password</label>
            <input
              id="register-password"
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              style={inputStyle}
            />
          </div>
          {showInviteCode && (
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <label htmlFor="register-invite-code" style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" }}>
                Invite code
              </label>
              <input
                id="register-invite-code"
                required={inviteRequired}
                autoComplete="off"
                value={inviteCode}
                onChange={(e) => setInviteCode(e.target.value)}
                style={inputStyle}
              />
            </div>
          )}

          {error && <div role="alert" style={{ fontSize: 13, color: "var(--danger)" }}>{error}</div>}

          <button type="submit" disabled={submitting} className="btn-primary" style={primaryButtonStyle}>
            {submitting ? "Creating account…" : "Create account"}
          </button>
        </form>

        <div style={{ textAlign: "center", marginTop: 16, fontSize: 13, color: "var(--text-faint)" }}>
          Already have an account? <Link to="/login">Log in</Link>
        </div>
      </div>
    </div>
  );
}
