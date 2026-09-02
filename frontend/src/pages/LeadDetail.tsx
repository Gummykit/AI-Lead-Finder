import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { LeadDetail as LeadDetailType, OutreachDraft } from "../api/types";
import { StarRating } from "../components/StarRating";
import { TopNav } from "../components/TopNav";
import { priorityLabel, scoreColor, scoreSoftColor } from "../lib/scoring";

const FACTOR_LABELS: Record<string, string> = {
  product_category_fit: "Product / category fit",
  geographic_proximity: "Geographic proximity",
  business_size_relevance: "Business size / relevance",
  online_business_presence: "Online / business presence",
  wholesale_commercial_capability: "Wholesale capability",
  marketplace_partnership_fit: "Marketplace / partnership fit",
  contactability: "Contactability",
};

export function LeadDetail() {
  const { leadId } = useParams<{ leadId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const { data: lead, isLoading } = useQuery({
    queryKey: ["lead", leadId],
    queryFn: () => api.get<LeadDetailType>(`/leads/${leadId}`),
    enabled: !!leadId,
  });

  const researchMutation = useMutation({
    mutationFn: () => api.post(`/leads/${leadId}/research`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["lead", leadId] }),
  });

  // Research is populated lazily server-side; trigger it once on first
  // load so the page is never shown empty (design always shows it populated).
  useEffect(() => {
    if (lead && !lead.research && !researchMutation.isPending) {
      researchMutation.mutate();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lead?.id, lead?.research]);

  const saveMutation = useMutation({
    mutationFn: () => api.post(`/leads/${leadId}/crm/save`),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["lead", leadId] }),
  });

  const outreachMutation = useMutation<OutreachDraft, ApiError>({
    mutationFn: () => api.post(`/leads/${leadId}/outreach`),
  });

  if (isLoading || !lead) {
    return (
      <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
        <TopNav active="discover" />
      </div>
    );
  }

  const score = lead.score?.total_score ?? null;

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <TopNav active="discover" />

      <div style={{ padding: "18px 28px 0 28px", display: "flex", alignItems: "center", gap: 6, fontSize: 12.5, color: "var(--text-faint)" }}>
        <span onClick={() => navigate(-1)} style={{ cursor: "pointer" }}>
          Back to results
        </span>
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none">
          <path d="M9 6l6 6-6 6" stroke="var(--text-faint)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        <span style={{ color: "var(--text-soft)", fontWeight: 600 }}>{lead.org_name}</span>
      </div>

      <div style={{ padding: "16px 28px 40px 28px", display: "grid", gridTemplateColumns: "1fr 340px", gap: 24, alignItems: "flex-start" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: 20 }}>
          <Card>
            <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between" }}>
              <div>
                <h1 style={{ fontSize: 23, fontWeight: 800, letterSpacing: "-0.015em", margin: "0 0 6px 0" }}>
                  {lead.org_name}
                </h1>
                <div style={{ fontSize: 13.5, color: "var(--text-faint)" }}>
                  {lead.industry_category} {lead.distance_miles != null ? `· ${lead.distance_miles} mi away` : ""}
                </div>
                {lead.rating != null && (
                  <div style={{ marginTop: 8 }}>
                    <StarRating rating={lead.rating} count={lead.rating_count} size="md" />
                  </div>
                )}
              </div>
              <div style={{ textAlign: "center", padding: "10px 18px", background: scoreSoftColor(score), borderRadius: 10 }}>
                <div className="mono" style={{ fontSize: 26, fontWeight: 600, color: scoreColor(score), lineHeight: 1 }}>
                  {score ?? "—"}
                </div>
                <div style={{ fontSize: 10.5, fontWeight: 700, color: scoreColor(score), textTransform: "uppercase", letterSpacing: "0.03em", marginTop: 2 }}>
                  {priorityLabel(score)}
                </div>
              </div>
            </div>
          </Card>

          <Card>
            <SectionTitle>Overview</SectionTitle>
            <p style={{ fontSize: 14, lineHeight: 1.65, color: "var(--text-soft)", margin: 0 }}>
              {lead.research?.overview || lead.description}
            </p>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16, marginTop: 20, paddingTop: 20, borderTop: "1px solid var(--border)" }}>
              <Field label="Products / Services" value={lead.products_services?.join(", ") || lead.industry_category} />
              <Field label="Business Model" value={lead.research?.business_model} />
              <Field label="Geographic Coverage" value={lead.research?.geographic_coverage} />
              <Field label="Potential Relationship" value={lead.research?.potential_relationship || lead.relationship_type} />
            </div>
          </Card>

          {lead.research?.evidence && lead.research.evidence.length > 0 && (
            <Card>
              <SectionTitle>Evidence</SectionTitle>
              <div style={{ fontSize: 12.5, color: "var(--text-faint)", marginBottom: 16 }}>
                Claims supporting this profile, with source attribution
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                {lead.research.evidence.map((e, i) => (
                  <div key={i} style={{ display: "flex", gap: 12, padding: "12px 14px", background: "var(--surface-sunken)", borderRadius: 9 }}>
                    <div
                      style={{
                        width: 6,
                        height: 6,
                        borderRadius: "50%",
                        marginTop: 5,
                        flexShrink: 0,
                        background: e.confidence === "high" ? "var(--good)" : "var(--warn)",
                      }}
                    />
                    <div style={{ flex: 1 }}>
                      <div style={{ fontSize: 13, color: "var(--text)", lineHeight: 1.5 }}>{e.claim}</div>
                      <div style={{ display: "flex", alignItems: "center", gap: 6, marginTop: 6 }}>
                        {e.source_url && (
                          <span style={{ fontSize: 11.5, color: "var(--accent)", fontWeight: 600 }}>{e.source_url}</span>
                        )}
                        <span style={{ fontSize: 11, color: "var(--text-faint)" }}>· {e.confidence} confidence</span>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {lead.research?.suggested_pitch && (
            <div style={{ background: "var(--accent-soft)", border: "1px solid var(--accent-border)", borderRadius: 14, padding: 24 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 10 }}>
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
                  <path d="M12 2l2.4 7.2H22l-6 4.6 2.3 7.2-6.3-4.6-6.3 4.6 2.3-7.2-6-4.6h7.6z" stroke="var(--accent-strong)" strokeWidth="1.6" strokeLinejoin="round" />
                </svg>
                <div style={{ fontSize: 13, fontWeight: 700, color: "var(--accent-strong)" }}>Suggested Pitch</div>
              </div>
              <p style={{ fontSize: 13.5, lineHeight: 1.6, color: "var(--text)", margin: 0 }}>{lead.research.suggested_pitch}</p>
            </div>
          )}

          {outreachMutation.data && (
            <Card>
              <SectionTitle>Outreach Draft</SectionTitle>
              <p style={{ fontSize: 13.5, lineHeight: 1.6, color: "var(--text-soft)", whiteSpace: "pre-wrap", margin: 0 }}>
                {outreachMutation.data.draft_text}
              </p>
            </Card>
          )}
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16, position: "sticky", top: 20 }}>
          {lead.score && (
            <Card>
              <SectionTitle>Score Breakdown</SectionTitle>
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                {Object.entries(lead.score.factor_breakdown).map(([key, factor]) => (
                  <div key={key}>
                    <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 5 }}>
                      <span style={{ fontSize: 12.5, color: "var(--text-soft)" }}>{FACTOR_LABELS[key] ?? key}</span>
                      <span className="mono" style={{ fontSize: 12, fontWeight: 600, color: "var(--text)" }}>
                        {Math.round(factor.raw * 100)}%
                      </span>
                    </div>
                    <div style={{ height: 5, background: "var(--surface-sunken)", borderRadius: 3, overflow: "hidden" }}>
                      <div style={{ height: "100%", width: `${Math.round(factor.raw * 100)}%`, background: "var(--accent)", borderRadius: 3 }} />
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          <Card>
            <SectionTitle>Contact</SectionTitle>
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {lead.business_email && <ContactRow icon="mail" text={lead.business_email} />}
              {lead.business_phone && <ContactRow icon="phone" text={lead.business_phone} />}
              {lead.website && <ContactRow icon="globe" text={lead.website} accent />}
            </div>
          </Card>

          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <button
              onClick={() => saveMutation.mutate()}
              disabled={saveMutation.isPending || !!lead.crm_status}
              style={primaryButtonStyle}
            >
              {lead.crm_status ? "Saved to Pipeline" : saveMutation.isPending ? "Saving…" : "Save to Pipeline"}
            </button>
            <button
              onClick={() => outreachMutation.mutate()}
              disabled={outreachMutation.isPending}
              style={secondaryButtonStyle}
            >
              {outreachMutation.isPending ? "Generating…" : "Generate Outreach"}
            </button>
            <button disabled style={{ ...secondaryButtonStyle, color: "var(--text-faint)", cursor: "not-allowed" }} title="Not available in this build">
              Find Similar
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function Card({ children }: { children: React.ReactNode }) {
  return (
    <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 14, padding: 24, boxShadow: "var(--shadow-sm)" }}>
      {children}
    </div>
  );
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return <div style={{ fontSize: 13, fontWeight: 700, color: "var(--text)", marginBottom: 10 }}>{children}</div>;
}

function Field({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <div>
      <div style={{ fontSize: 11.5, fontWeight: 700, color: "var(--text-faint)", textTransform: "uppercase", letterSpacing: "0.03em", marginBottom: 6 }}>
        {label}
      </div>
      <div style={{ fontSize: 13.5, color: "var(--text-soft)", lineHeight: 1.6 }}>{value || "—"}</div>
    </div>
  );
}

function ContactRow({ icon, text, accent }: { icon: "mail" | "phone" | "globe"; text: string; accent?: boolean }) {
  const paths: Record<string, JSX.Element> = {
    mail: (
      <>
        <path d="M4 5h16a1 1 0 011 1v12a1 1 0 01-1 1H4a1 1 0 01-1-1V6a1 1 0 011-1z" stroke="var(--text-faint)" strokeWidth="1.6" />
        <path d="M3.5 6.5l8.5 6 8.5-6" stroke="var(--text-faint)" strokeWidth="1.6" />
      </>
    ),
    phone: (
      <path
        d="M6.5 3.5c.5 0 1 .3 1.2.8l1.3 2.8c.2.4.1.9-.2 1.2l-1.3 1.3a12 12 0 006 6l1.3-1.3c.3-.3.8-.4 1.2-.2l2.8 1.3c.5.2.8.7.8 1.2v2.4c0 .8-.7 1.5-1.5 1.4C10.8 20 4 13.2 3.6 4.9 3.5 4.1 4.2 3.5 5 3.5h1.5z"
        stroke="var(--text-faint)"
        strokeWidth="1.6"
      />
    ),
    globe: (
      <>
        <circle cx="12" cy="12" r="9" stroke="var(--text-faint)" strokeWidth="1.6" />
        <path d="M3 12h18M12 3c2.5 2.5 3.8 6 3.8 9s-1.3 6.5-3.8 9c-2.5-2.5-3.8-6-3.8-9s1.3-6.5 3.8-9z" stroke="var(--text-faint)" strokeWidth="1.6" />
      </>
    ),
  };
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 9 }}>
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none">
        {paths[icon]}
      </svg>
      <span style={{ fontSize: 12.5, color: accent ? "var(--accent)" : "var(--text-soft)" }}>{text}</span>
    </div>
  );
}

const primaryButtonStyle: React.CSSProperties = {
  padding: 12,
  border: "none",
  borderRadius: 9,
  background: "var(--accent)",
  color: "white",
  fontSize: 13.5,
  fontWeight: 700,
  cursor: "pointer",
  boxShadow: "var(--shadow-sm)",
};

const secondaryButtonStyle: React.CSSProperties = {
  padding: 12,
  border: "1px solid var(--border-strong)",
  borderRadius: 9,
  background: "var(--surface)",
  color: "var(--text)",
  fontSize: 13.5,
  fontWeight: 700,
  cursor: "pointer",
};
