import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { LeadSummary, Mission } from "../api/types";
import { StarRating } from "../components/StarRating";
import { TopNav } from "../components/TopNav";
import { isTerminalStatus, useMissionRun } from "../hooks/useMissionRun";
import { downloadCsv, toCsv } from "../lib/csv";
import { actionFor, scoreColor } from "../lib/scoring";

function exportLeadsCsv(leads: LeadSummary[], missionLabel: string) {
  const headers = [
    "Organization",
    "Type",
    "Category",
    "Description",
    "Distance (mi)",
    "Score",
    "Recommended Action",
    "Website",
    "Email",
    "Phone",
    "Rating",
    "Rating Count",
    "Sources",
  ];
  const rows = leads.map((lead) => [
    lead.org_name,
    lead.org_type,
    lead.category,
    lead.description,
    lead.distance_miles,
    lead.score,
    lead.recommended_action,
    lead.contact.website,
    lead.contact.email,
    lead.contact.phone,
    lead.rating,
    lead.rating_count,
    lead.sources.join("; "),
  ]);
  const safeName = missionLabel.replace(/[^a-z0-9]+/gi, "-").replace(/^-+|-+$/g, "").toLowerCase() || "leads";
  downloadCsv(`${safeName}-leads.csv`, toCsv(headers, rows));
}

const STAGE_LABELS: Record<string, string> = {
  pending: "Queued",
  planning: "Planning search strategy",
  discovering: "Discovering organizations",
  extracting: "Extracting lead records",
  deduplicating: "Removing duplicates",
  qualifying: "Qualifying leads",
  scoring: "Scoring opportunities",
};

type FilterKey = "all" | "min65" | "hasContact" | "highPriority";

export function ResultsDashboard() {
  const { missionRunId } = useParams<{ missionRunId: string }>();
  const navigate = useNavigate();
  const [activeFilters, setActiveFilters] = useState<Set<FilterKey>>(new Set(["min65"]));

  const { data: run } = useMissionRun(missionRunId);

  const { data: mission } = useQuery({
    queryKey: ["mission", run?.mission_id],
    queryFn: () => api.get<Mission>(`/missions/${run!.mission_id}`),
    enabled: !!run?.mission_id,
  });

  const { data: leads } = useQuery({
    queryKey: ["mission-run-leads", missionRunId],
    queryFn: () => api.get<LeadSummary[]>(`/mission-runs/${missionRunId}/leads`),
    enabled: isTerminalStatus(run?.status) && run?.status === "completed",
  });

  const toggleFilter = (key: FilterKey) => {
    setActiveFilters((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const filteredLeads = useMemo(() => {
    if (!leads) return [];
    return leads.filter((lead) => {
      if (activeFilters.has("min65") && (lead.score ?? 0) < 65) return false;
      if (activeFilters.has("hasContact") && !lead.contact.email && !lead.contact.phone) return false;
      if (activeFilters.has("highPriority") && (lead.score ?? 0) < 90) return false;
      return true;
    });
  }, [leads, activeFilters]);

  const isProcessing = run && !isTerminalStatus(run.status);
  const isFailed = run?.status === "failed";

  const savedCount = leads?.filter((l) => l.crm_status).length ?? 0;
  const highPriorityCount = leads?.filter((l) => (l.score ?? 0) >= 90).length ?? 0;

  const filterChips: { key: FilterKey; label: string }[] = [
    { key: "all", label: "All types" },
    { key: "min65", label: "Min score 65+" },
    { key: "hasContact", label: "Has contact info" },
    { key: "highPriority", label: "High priority only" },
  ];

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <TopNav active="discover" />

      <div style={{ padding: "22px 28px 0 28px" }}>
        <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between" }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
              <h1 style={{ fontSize: 21, fontWeight: 800, letterSpacing: "-0.015em", margin: 0 }}>
                {mission ? mission.name || `${mission.lead_type}s near ${mission.location_text}` : "Loading mission…"}
              </h1>
              {run && (
                <div
                  style={{
                    padding: "3px 9px",
                    borderRadius: 20,
                    fontSize: 11,
                    fontWeight: 700,
                    background: isFailed ? "var(--warn-soft)" : isProcessing ? "var(--accent-soft)" : "var(--good-soft)",
                    color: isFailed ? "var(--warn)" : isProcessing ? "var(--accent)" : "var(--good)",
                  }}
                >
                  {isFailed ? "FAILED" : isProcessing ? "PROCESSING" : "COMPLETE"}
                </div>
              )}
            </div>
            {mission && (
              <div style={{ fontSize: 13, color: "var(--text-faint)" }}>
                {mission.radius_miles} mi radius &middot; &ldquo;{mission.objective_text}&rdquo;
                {run?.stats.sources_used ? ` · ${run.stats.sources_used.length} sources` : ""}
              </div>
            )}
          </div>
          <button
            onClick={() => navigate("/")}
            style={{
              padding: "9px 16px",
              border: "1px solid var(--border-strong)",
              borderRadius: 8,
              background: "var(--surface)",
              fontSize: 13,
              fontWeight: 700,
              color: "var(--text-soft)",
              cursor: "pointer",
            }}
          >
            New Mission
          </button>
        </div>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 12, marginTop: 18 }}>
          <StatCard value={run?.stats.raw_results ?? "—"} label="Discovered" />
          <StatCard value={run?.stats.after_dedup ?? "—"} label="Qualified · after dedup" />
          <StatCard value={highPriorityCount} label="High priority · 90+" color="var(--good)" />
          <StatCard value={savedCount} label="Saved to pipeline" />
        </div>
      </div>

      {isFailed && (
        <div style={{ margin: "24px 28px 0 28px", padding: 16, background: "var(--warn-soft)", borderRadius: 10, fontSize: 13.5, color: "var(--text)" }}>
          This mission failed to complete{run.error_message ? `: ${run.error_message}` : "."} Try starting a new mission.
        </div>
      )}

      {isProcessing && !isFailed && (
        <div
          style={{
            margin: "40px 28px",
            padding: 40,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 12,
            color: "var(--text-soft)",
          }}
        >
          <div
            style={{
              width: 28,
              height: 28,
              border: "3px solid var(--border)",
              borderTopColor: "var(--accent)",
              borderRadius: "50%",
              animation: "spin 0.8s linear infinite",
            }}
          />
          <style>{"@keyframes spin { to { transform: rotate(360deg); } }"}</style>
          <div style={{ fontSize: 14, fontWeight: 600 }}>{STAGE_LABELS[run.status] ?? "Working…"}</div>
        </div>
      )}

      {!isProcessing && !isFailed && run && (
        <>
          <div style={{ padding: "18px 28px 0 28px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              {filterChips.map((f) => {
                const active = activeFilters.has(f.key);
                return (
                  <div
                    key={f.key}
                    onClick={() => toggleFilter(f.key)}
                    style={{
                      padding: "7px 13px",
                      borderRadius: 20,
                      fontSize: 12.5,
                      fontWeight: 600,
                      cursor: "pointer",
                      background: active ? "var(--accent-soft)" : "var(--surface)",
                      color: active ? "var(--accent-strong)" : "var(--text-soft)",
                      border: active ? "1px solid transparent" : "1px solid var(--border-strong)",
                    }}
                  >
                    {f.label}
                  </div>
                );
              })}
            </div>
            <button
              onClick={() =>
                exportLeadsCsv(
                  filteredLeads,
                  mission?.name || `${mission?.lead_type ?? "leads"}-${mission?.location_text ?? ""}`
                )
              }
              disabled={filteredLeads.length === 0}
              style={{
                padding: "8px 14px",
                border: "1px solid var(--border-strong)",
                borderRadius: 8,
                background: "var(--surface)",
                fontSize: 12.5,
                fontWeight: 700,
                color: filteredLeads.length === 0 ? "var(--text-faint)" : "var(--text-soft)",
                cursor: filteredLeads.length === 0 ? "not-allowed" : "pointer",
                display: "flex",
                alignItems: "center",
                gap: 6,
                whiteSpace: "nowrap",
              }}
            >
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none">
                <path d="M12 3v13m0 0l-4-4m4 4l4-4M4 20h16" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              Export CSV
            </button>
          </div>

          <div style={{ padding: "14px 28px 28px 28px" }}>
            <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 12, overflow: "hidden", boxShadow: "var(--shadow-sm)" }}>
              <div style={headerRowStyle}>
                <div style={headerCellStyle}>Organization</div>
                <div style={headerCellStyle}>Category</div>
                <div style={headerCellStyle}>Distance</div>
                <div style={headerCellStyle}>Score</div>
                <div style={headerCellStyle}>Action</div>
              </div>

              {filteredLeads.length === 0 ? (
                <div style={{ padding: 32, textAlign: "center", fontSize: 13.5, color: "var(--text-faint)" }}>
                  No leads match the current filters.
                </div>
              ) : (
                filteredLeads.map((lead) => (
                  <div
                    key={lead.id}
                    onClick={() => navigate(`/leads/${lead.id}`)}
                    style={rowStyle}
                  >
                    <div>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <div style={{ fontSize: 14, fontWeight: 700, color: "var(--text)" }}>{lead.org_name}</div>
                        <StarRating rating={lead.rating} count={lead.rating_count} />
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-faint)", marginTop: 2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {lead.description}
                      </div>
                    </div>
                    <div style={{ fontSize: 13, color: "var(--text-soft)" }}>{lead.category}</div>
                    <div className="mono" style={{ fontSize: 13, color: "var(--text-soft)" }}>
                      {lead.distance_miles != null ? `${lead.distance_miles} mi` : "—"}
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <div style={{ width: 5, height: 5, borderRadius: "50%", background: scoreColor(lead.score) }} />
                      <div className="mono" style={{ fontSize: 14, fontWeight: 600, color: scoreColor(lead.score) }}>
                        {lead.score ?? "—"}
                      </div>
                    </div>
                    <div>
                      <div
                        style={{
                          display: "inline-block",
                          padding: "5px 12px",
                          borderRadius: 6,
                          fontSize: 12,
                          fontWeight: 700,
                          background: "var(--surface-sunken)",
                          color: "var(--text-soft)",
                          border: "1px solid var(--border)",
                        }}
                      >
                        {lead.crm_status ? "In pipeline" : actionFor(lead.score)}
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function StatCard({ value, label, color }: { value: number | string; label: string; color?: string }) {
  return (
    <div style={{ padding: "14px 16px", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 10 }}>
      <div className="mono" style={{ fontSize: 22, fontWeight: 600, color: color ?? "var(--text)" }}>
        {value}
      </div>
      <div style={{ fontSize: 12, color: "var(--text-faint)", marginTop: 2 }}>{label}</div>
    </div>
  );
}

const headerRowStyle: React.CSSProperties = {
  display: "grid",
  gridTemplateColumns: "2.2fr 1fr 0.9fr 0.9fr 1.4fr",
  gap: 12,
  padding: "12px 20px",
  background: "var(--surface-sunken)",
  borderBottom: "1px solid var(--border)",
};

const headerCellStyle: React.CSSProperties = {
  fontSize: 11.5,
  fontWeight: 700,
  color: "var(--text-faint)",
  textTransform: "uppercase",
  letterSpacing: "0.03em",
};

const rowStyle: React.CSSProperties = {
  display: "grid",
  gridTemplateColumns: "2.2fr 1fr 0.9fr 0.9fr 1.4fr",
  gap: 12,
  padding: "14px 20px",
  borderBottom: "1px solid var(--border)",
  alignItems: "center",
  cursor: "pointer",
};
