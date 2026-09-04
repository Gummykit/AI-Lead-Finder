import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { PipelineBoard } from "../api/types";
import { BulkSendModal } from "../components/BulkSendModal";
import { TopNav } from "../components/TopNav";
import { downloadCsv, toCsv } from "../lib/csv";
import { scoreColor, scoreSoftColor } from "../lib/scoring";

function exportPipelineCsv(board: PipelineBoard) {
  const headers = ["Organization", "Stage", "Category", "Distance (mi)", "Score", "Website", "Email", "Phone", "Last Activity"];
  const rows: (string | number | null)[][] = [];
  for (const col of board.columns) {
    for (const card of col.cards) {
      rows.push([
        card.org_name,
        col.label,
        card.category,
        card.distance_miles,
        card.score,
        card.website,
        card.email,
        card.phone,
        card.last_activity,
      ]);
    }
  }
  downloadCsv("pipeline-leads.csv", toCsv(headers, rows));
}

// Disabled for now: Resend is still pinned to the shared test address
// (onboarding@resend.dev), which only delivers to the account owner's own
// inbox -- bulk-send would silently fail to reach real recipients for
// anyone else using a shared deployment. Flip back to true once a verified
// sending domain is configured. Backend routes are left intact.
const BULK_SEND_ENABLED = false;

const COLUMN_DOT_COLOR: Record<string, string> = {
  saved: "var(--text-faint)",
  contacted: "var(--accent)",
  responded: "var(--accent-strong)",
  negotiating: "var(--warn)",
  onboarded: "var(--good)",
};

function relativeTime(iso: string): string {
  const diffMs = Date.now() - new Date(iso).getTime();
  const mins = Math.round(diffMs / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  return `${days}d ago`;
}

export function CrmPipeline() {
  const navigate = useNavigate();
  const [bulkSendOpen, setBulkSendOpen] = useState(false);

  const { data: board, isLoading } = useQuery({
    queryKey: ["pipeline"],
    queryFn: () => api.get<PipelineBoard>("/crm/pipeline"),
  });

  const totalCards = board?.columns.reduce((sum, c) => sum + c.cards.length, 0) ?? 0;

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <TopNav active="pipeline" />

      <div style={{ padding: "22px 28px 16px 28px", display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <div>
          <h1 style={{ fontSize: 21, fontWeight: 800, letterSpacing: "-0.015em", margin: "0 0 4px 0" }}>
            Vendor Pipeline
          </h1>
          <div style={{ fontSize: 13, color: "var(--text-faint)" }}>
            {isLoading ? "Loading…" : `${totalCards} leads across the acquisition funnel`}
          </div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <button
            onClick={() => board && exportPipelineCsv(board)}
            disabled={totalCards === 0}
            style={{
              padding: "10px 16px",
              border: "1px solid var(--border-strong)",
              borderRadius: 9,
              background: "var(--surface)",
              fontSize: 13,
              fontWeight: 700,
              color: totalCards === 0 ? "var(--text-faint)" : "var(--text-soft)",
              cursor: totalCards === 0 ? "not-allowed" : "pointer",
              display: "flex",
              alignItems: "center",
              gap: 6,
            }}
          >
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none">
              <path d="M12 3v13m0 0l-4-4m4 4l4-4M4 20h16" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            Export CSV
          </button>
          {BULK_SEND_ENABLED && (
            <button
              onClick={() => setBulkSendOpen(true)}
              disabled={totalCards === 0}
              style={{
                padding: "10px 18px",
                border: "none",
                borderRadius: 9,
                background: "var(--accent)",
                color: "white",
                fontSize: 13.5,
                fontWeight: 700,
                cursor: totalCards === 0 ? "not-allowed" : "pointer",
                opacity: totalCards === 0 ? 0.5 : 1,
                boxShadow: "var(--shadow-sm)",
              }}
            >
              Send Bulk Emails
            </button>
          )}
        </div>
      </div>

      <div style={{ flex: 1, display: "flex", gap: 14, padding: "0 28px 28px 28px", overflowX: "auto" }}>
        {board?.columns.map((col) => (
          <div key={col.status} style={{ width: 260, flexShrink: 0, display: "flex", flexDirection: "column" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "4px 6px 12px 6px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 7 }}>
                <div style={{ width: 7, height: 7, borderRadius: "50%", background: COLUMN_DOT_COLOR[col.status] }} />
                <span style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text)" }}>{col.label}</span>
              </div>
              <span
                className="mono"
                style={{ fontSize: 11.5, color: "var(--text-faint)", background: "var(--surface-sunken)", padding: "1px 7px", borderRadius: 10 }}
              >
                {col.cards.length}
              </span>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 60 }}>
              {col.cards.map((card) => (
                <div
                  key={card.lead_id}
                  onClick={() => navigate(`/leads/${card.lead_id}`)}
                  style={{
                    background: "var(--surface)",
                    border: "1px solid var(--border)",
                    borderRadius: 10,
                    padding: 13,
                    cursor: "pointer",
                    boxShadow: "var(--shadow-sm)",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", marginBottom: 6, gap: 8 }}>
                    <div style={{ fontSize: 13, fontWeight: 700, color: "var(--text)", lineHeight: 1.3 }}>{card.org_name}</div>
                    {card.score != null && (
                      <div
                        className="mono"
                        style={{
                          flexShrink: 0,
                          fontSize: 11,
                          fontWeight: 600,
                          color: scoreColor(card.score),
                          background: scoreSoftColor(card.score),
                          padding: "2px 6px",
                          borderRadius: 5,
                        }}
                      >
                        {card.score}
                      </div>
                    )}
                  </div>
                  <div style={{ fontSize: 11.5, color: "var(--text-faint)", marginBottom: 10 }}>{card.category}</div>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                    <div style={{ display: "flex", alignItems: "center", gap: 5 }}>
                      {card.owner_initials && (
                        <div
                          style={{
                            width: 18,
                            height: 18,
                            borderRadius: "50%",
                            background: "var(--accent-soft)",
                            color: "var(--accent-strong)",
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "center",
                            fontSize: 9,
                            fontWeight: 700,
                          }}
                        >
                          {card.owner_initials}
                        </div>
                      )}
                      <span style={{ fontSize: 11, color: "var(--text-faint)" }}>{relativeTime(card.last_activity)}</span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>

      {BULK_SEND_ENABLED && bulkSendOpen && <BulkSendModal onClose={() => setBulkSendOpen(false)} />}
    </div>
  );
}
