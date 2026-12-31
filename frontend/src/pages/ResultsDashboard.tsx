import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { LeadSummary, Mission, MissionRun } from "../api/types";
import { StarRating } from "../components/StarRating";
import { TopNav } from "../components/TopNav";
import { isFindingContacts, isTerminalStatus, useMissionRun } from "../hooks/useMissionRun";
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
  const [searchQuery, setSearchQuery] = useState("");

  const queryClient = useQueryClient();
  const { data: run } = useMissionRun(missionRunId);
  const findingContacts = isFindingContacts(run);

  const { data: mission } = useQuery({
    queryKey: ["mission", run?.mission_id],
    queryFn: () => api.get<Mission>(`/missions/${run!.mission_id}`),
    enabled: !!run?.mission_id,
  });

  const { data: leads } = useQuery({
    queryKey: ["mission-run-leads", missionRunId],
    queryFn: () => api.get<LeadSummary[]>(`/mission-runs/${missionRunId}/leads`),
    enabled: isTerminalStatus(run?.status) && run?.status === "completed",
    // Addresses arrive one by one while the lookup runs.
    refetchInterval: findingContacts ? 4000 : false,
  });

  // One last load when the lookup finishes, so the final addresses show.
  useEffect(() => {
    if (!findingContacts) queryClient.invalidateQueries({ queryKey: ["mission-run-leads", missionRunId] });
  }, [findingContacts, missionRunId, queryClient]);

  const findContacts = useMutation({
    mutationFn: () => api.post<MissionRun>(`/mission-runs/${missionRunId}/find-contacts`),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["mission-run", missionRunId] }),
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
    const query = searchQuery.trim().toLowerCase();
    return leads.filter((lead) => {
      if (activeFilters.has("min65") && (lead.score ?? 0) < 65) return false;
      if (activeFilters.has("hasContact") && !lead.contact.email && !lead.contact.phone) return false;
      if (activeFilters.has("highPriority") && (lead.score ?? 0) < 90) return false;
      if (query) {
        const haystack = `${lead.org_name} ${lead.category ?? ""} ${lead.description ?? ""}`.toLowerCase();
        if (!haystack.includes(query)) return false;
      }
      return true;
    });
  }, [leads, activeFilters, searchQuery]);

  const isProcessing = run && !isTerminalStatus(run.status);
  const isFailed = run?.status === "failed";

  const realLeads = leads?.filter((l) => !l.is_mock) ?? [];
  const withEmail = realLeads.filter((l) => l.contact.email).length;
  const contactInfo = run?.stats.contact_search;
  const canFindContacts = !findingContacts && !findContacts.isPending && realLeads.length > withEmail;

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

      <div className="page pad" style={{ padding: "22px 28px 0 28px" }}>
        <div className="wrap-sm" style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 12 }}>
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
              <h1 style={{ fontSize: 21, fontWeight: 800, letterSpacing: "-0.015em", margin: 0 }}>
                {mission ? mission.name || `${mission.lead_type[0].toUpperCase()}${mission.lead_type.slice(1)}s near ${mission.location_text}` : "Loading mission…"}
              </h1>
              {run && (
                <div
                  style={{
                    padding: "3px 9px",
                    borderRadius: 20,
                    fontSize: 11,
                    fontWeight: 700,
                    letterSpacing: "0.03em",
                    background: isFailed ? "var(--danger-soft)" : isProcessing ? "var(--accent-soft)" : "var(--good-soft)",
                    color: isFailed ? "var(--danger)" : isProcessing ? "var(--accent)" : "var(--good)",
                  }}
                >
                  {isFailed ? "FAILED" : isProcessing ? "PROCESSING" : "COMPLETE"}
                </div>
              )}
            </div>
            {mission && (
              <div style={{ fontSize: 13, color: "var(--text-faint)", lineHeight: 1.5, maxWidth: 760 }}>
                {mission.radius_miles} mi radius &middot; &ldquo;{mission.objective_text}&rdquo;
                {run?.stats.sources_used ? ` · ${run.stats.sources_used.length} ${run.stats.sources_used.length === 1 ? "source" : "sources"}` : ""}
              </div>
            )}
          </div>
          <button
            onClick={() => navigate("/")}
            style={{
              flexShrink: 0,
              whiteSpace: "nowrap",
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

        <div className="stats-grid" style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 12, marginTop: 18 }}>
          <StatCard value={run?.stats.raw_results ?? "—"} label="Discovered" />
          <StatCard value={run?.stats.after_dedup ?? "—"} label="Qualified · after dedup" />
          <StatCard value={highPriorityCount} label="High priority · 90+" color="var(--good)" />
          <StatCard value={savedCount} label="Saved to pipeline" />
        </div>
      </div>

      {isFailed && (
        <div className="page pad" style={{ padding: "24px 28px 0 28px" }}>
        <div role="alert" style={{ padding: 16, background: "var(--danger-soft)", border: "1px solid var(--danger-border)", borderRadius: 10, fontSize: 13.5, color: "var(--text)" }}>
          This mission failed to complete{run.error_message ? `: ${run.error_message}` : "."} Try starting a new mission.
        </div>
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
          <div style={{ fontSize: 14, fontWeight: 600 }}>{STAGE_LABELS[run.status] ?? "Working…"}</div>
        </div>
      )}

      {!isProcessing && !isFailed && run && (
        <>
          <div className="page pad" style={{ padding: "18px 28px 0 28px" }}>
            <div style={{ position: "relative", maxWidth: 420 }}>
              <svg
                style={{ position: "absolute", left: 12, top: "50%", transform: "translateY(-50%)" }}
                width="15"
                height="15"
                viewBox="0 0 24 24"
                fill="none"
              >
                <circle cx="11" cy="11" r="7" stroke="var(--text-faint)" strokeWidth="1.8" />
                <path d="M21 21l-4.3-4.3" stroke="var(--text-faint)" strokeWidth="1.8" strokeLinecap="round" />
              </svg>
              <input
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search by name, category, or description…"
                style={{
                  width: "100%",
                  padding: "9px 12px 9px 36px",
                  border: "1px solid var(--border-strong)",
                  borderRadius: 8,
                  fontSize: 13,
                  fontFamily: "inherit",
                  color: "var(--text)",
                  background: "var(--surface)",
                }}
              />
              {searchQuery && (
                <div
                  onClick={() => setSearchQuery("")}
                  style={{
                    position: "absolute",
                    right: 10,
                    top: "50%",
                    transform: "translateY(-50%)",
                    cursor: "pointer",
                    display: "flex",
                    padding: 4,
                  }}
                >
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none">
                    <path d="M6 6l12 12M18 6L6 18" stroke="var(--text-faint)" strokeWidth="2" strokeLinecap="round" />
                  </svg>
                </div>
              )}
            </div>
          </div>

          <div className="page pad wrap-sm" style={{ padding: "12px 28px 0 28px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              {filterChips.map((f) => {
                const active = activeFilters.has(f.key);
                return (
                  <button
                    type="button"
                    key={f.key}
                    aria-pressed={active}
                    className={active ? undefined : "chip"}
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
                  </button>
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

          {realLeads.length > 0 && (
            <div
              className="page pad"
              role="status"
              style={{ padding: "12px 28px 0 28px", display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontSize: 12.5, color: "var(--text-soft)" }}
            >
              {findingContacts && (
                <div
                  aria-hidden
                  style={{ width: 12, height: 12, border: "2px solid var(--border)", borderTopColor: "var(--accent)", borderRadius: "50%", animation: "spin 0.8s linear infinite" }}
                />
              )}
              <span>
                {findingContacts
                  ? `Looking up contact emails… ${contactInfo?.found ?? 0} found so far`
                  : `Contact email found for ${withEmail} of ${realLeads.length} organizations`}
              </span>
              {canFindContacts && (
                <button
                  type="button"
                  onClick={() => findContacts.mutate()}
                  style={{ padding: "4px 10px", border: "1px solid var(--border-strong)", borderRadius: 6, background: "var(--surface)", fontSize: 12, fontWeight: 700, color: "var(--text-soft)", cursor: "pointer" }}
                >
                  {contactInfo ? "Look again" : "Find emails"}
                </button>
              )}
              {findContacts.isError && <span style={{ color: "var(--danger)" }}>The lookup could not be started. Try again.</span>}
            </div>
          )}

          <div className="page pad" style={{ padding: "14px 28px 40px 28px" }}>
            <div className="table-scroll" style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 12, boxShadow: "var(--shadow-sm)" }}>
            <div className="table-inner">
              <div style={headerRowStyle}>
                <div style={headerCellStyle}>Organization</div>
                <div style={headerCellStyle}>Category</div>
                <div style={headerCellStyle}>Contact</div>
                <div style={headerCellStyle}>Distance</div>
                <div style={headerCellStyle}>Score</div>
                <div style={headerCellStyle}>Action</div>
              </div>

              {filteredLeads.length === 0 ? (
                <div style={{ padding: 32, textAlign: "center", fontSize: 13.5, color: "var(--text-faint)" }}>
                  {searchQuery
                    ? `No leads match "${searchQuery}".`
                    : "No leads match the current filters."}
                </div>
              ) : (
                filteredLeads.map((lead) => (
                  <div
                    key={lead.id}
                    onClick={() => navigate(`/leads/${lead.id}`)}
                    className="row-link clickable"
                    style={rowStyle}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <div style={{ fontSize: 14, fontWeight: 700, color: "var(--text)" }}>{lead.org_name}</div>
                        <StarRating rating={lead.rating} count={lead.rating_count} />
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-faint)", marginTop: 2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                        {lead.description}
                      </div>
                    </div>
                    <div style={{ fontSize: 13, color: "var(--text-soft)" }}>{lead.category}</div>
                    <div
                      style={{
                        fontSize: 12.5,
                        fontWeight: 600,
                        color: lead.contact.email || lead.contact.website ? "var(--accent)" : "var(--text-faint)",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                        whiteSpace: "nowrap",
                      }}
                      title={
                        lead.contact.email
                          ? lead.contact.email
                          : lead.contact.website
                          ? `${lead.contact.website} (no email on file — website shown instead)`
                          : undefined
                      }
                    >
                      {lead.contact.email ??
                        (lead.contact.email_search === "searching" && findingContacts ? (
                          <span style={{ color: "var(--text-faint)", fontWeight: 500 }}>Looking for email…</span>
                        ) : lead.contact.website ? (
                          prettyUrl(lead.contact.website)
                        ) : (
                          "—"
                        ))}
                    </div>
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
                          whiteSpace: "nowrap",
                          background: lead.crm_status ? "var(--good-soft)" : "var(--surface-sunken)",
                          color: lead.crm_status ? "var(--good)" : "var(--text-soft)",
                          border: lead.crm_status ? "1px solid transparent" : "1px solid var(--border)",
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
          </div>
        </>
      )}
    </div>
  );
}

/** A web address without its scheme, "www." or trailing slash. */
function prettyUrl(url: string): string {
  return url.replace(/^https?:\/\//i, "").replace(/^www\./i, "").replace(/\/$/, "");
}

function StatCard({ value, label, color }: { value: number | string; label: string; color?: string }) {
  return (
    <div style={{ padding: "14px 16px", background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 12, boxShadow: "var(--shadow-sm)" }}>
      <div className="mono" style={{ fontSize: 24, fontWeight: 600, color: color ?? "var(--text)", lineHeight: 1.1 }}>
        {value}
      </div>
      <div style={{ fontSize: 12, color: "var(--text-faint)", marginTop: 4 }}>{label}</div>
    </div>
  );
}

const headerRowStyle: React.CSSProperties = {
  display: "grid",
  gridTemplateColumns: "1.9fr 0.9fr 1.5fr 0.8fr 0.8fr 1.2fr",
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
  gridTemplateColumns: "1.9fr 0.9fr 1.5fr 0.8fr 0.8fr 1.2fr",
  gap: 12,
  padding: "14px 20px",
  borderBottom: "1px solid var(--border)",
  alignItems: "center",
  cursor: "pointer",
};
