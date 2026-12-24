import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { LeadType, MissionCreateResponse, MissionListItem } from "../api/types";
import { TopNav } from "../components/TopNav";

interface FormValues {
  location_text: string;
  radius_miles: number;
  lead_type: LeadType;
  objective_text: string;
  industry: string;
  min_score: number | "";
}

const RADIUS_OPTIONS = [10, 25, 50, 75, 100];
const RECENT_LIMIT = 5;
const LEAD_TYPES: { value: LeadType; label: string }[] = [
  { value: "vendor", label: "Vendors" },
  { value: "organization", label: "Organizations" },
  { value: "event", label: "Events" },
];

export function MissionForm() {
  const navigate = useNavigate();
  const [showFilters, setShowFilters] = useState(false);
  const [showAllMissions, setShowAllMissions] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  const { register, handleSubmit, watch, setValue, formState } = useForm<FormValues>({
    defaultValues: {
      location_text: "",
      radius_miles: 50,
      lead_type: "vendor",
      objective_text: "",
      industry: "",
      min_score: "",
    },
  });

  const leadType = watch("lead_type");

  const { data: missions } = useQuery({
    queryKey: ["missions"],
    queryFn: () => api.get<MissionListItem[]>("/missions"),
  });

  const onSubmit = async (values: FormValues) => {
    setSubmitError(null);
    try {
      const filters: Record<string, unknown> = {};
      if (values.industry) filters.industry = values.industry;
      if (values.min_score !== "") filters.min_score = values.min_score;

      const res = await api.post<MissionCreateResponse>("/missions", {
        location_text: values.location_text,
        radius_miles: values.radius_miles,
        lead_type: values.lead_type,
        objective_text: values.objective_text,
        filters,
      });
      navigate(`/results/${res.mission_run_id}`);
    } catch {
      setSubmitError("Couldn't start that mission. Please try again.");
    }
  };

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <TopNav active="discover" />

      <div className="pad" style={{ flex: 1, display: "flex", justifyContent: "center", padding: "48px 32px 56px 32px" }}>
        <div style={{ width: "100%", maxWidth: 640 }}>
          <div style={{ marginBottom: 36 }}>
            <div
              style={{
                fontSize: 12.5,
                fontWeight: 700,
                color: "var(--accent)",
                letterSpacing: "0.04em",
                textTransform: "uppercase",
                marginBottom: 10,
              }}
            >
              New Mission
            </div>
            <h1 style={{ fontSize: 28, fontWeight: 800, letterSpacing: "-0.02em", margin: "0 0 8px 0" }}>
              What are you looking for?
            </h1>
            <p style={{ fontSize: 14.5, color: "var(--text-soft)", margin: 0, lineHeight: 1.5 }}>
              Describe your objective in plain language. AI will discover, research, and score
              matching organizations near your target location.
            </p>
          </div>

          <form
            onSubmit={handleSubmit(onSubmit)}
            className="card-pad"
            style={{
              background: "var(--surface)",
              border: "1px solid var(--border)",
              borderRadius: 16,
              padding: 28,
              boxShadow: "var(--shadow-md)",
              display: "flex",
              flexDirection: "column",
              gap: 20,
            }}
          >
            <div className="stack-sm" style={{ display: "grid", gridTemplateColumns: "2fr 1fr", gap: 14 }}>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <label style={labelStyle}>Location</label>
                <div style={{ position: "relative" }}>
                  <svg
                    style={{ position: "absolute", left: 12, top: "50%", transform: "translateY(-50%)" }}
                    width="16"
                    height="16"
                    viewBox="0 0 24 24"
                    fill="none"
                  >
                    <path
                      d="M12 21s7-6.5 7-12a7 7 0 10-14 0c0 5.5 7 12 7 12z"
                      stroke="var(--text-faint)"
                      strokeWidth="1.7"
                    />
                    <circle cx="12" cy="9" r="2.4" stroke="var(--text-faint)" strokeWidth="1.7" />
                  </svg>
                  <input
                    {...register("location_text", { required: true })}
                    placeholder="Charlotte, NC"
                    style={{ ...inputStyle, paddingLeft: 36 }}
                  />
                </div>
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <label style={labelStyle}>Radius</label>
                <select {...register("radius_miles", { valueAsNumber: true })} style={inputStyle}>
                  {RADIUS_OPTIONS.map((r) => (
                    <option key={r} value={r}>
                      {r} miles
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <label style={labelStyle}>Looking for</label>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {LEAD_TYPES.map((t) => {
                  const active = leadType === t.value;
                  return (
                    <button
                      type="button"
                      key={t.value}
                      aria-pressed={active}
                      className={active ? undefined : "chip"}
                      onClick={() => setValue("lead_type", t.value)}
                      style={{
                        padding: "9px 16px",
                        borderRadius: 8,
                        background: active ? "var(--accent)" : "var(--surface-sunken)",
                        border: active ? "1px solid transparent" : "1px solid var(--border)",
                        color: active ? "white" : "var(--text-soft)",
                        fontSize: 13.5,
                        fontWeight: active ? 700 : 600,
                        cursor: "pointer",
                      }}
                    >
                      {t.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <label style={labelStyle}>Objective</label>
              <textarea
                {...register("objective_text", { required: true })}
                rows={3}
                placeholder="Find local food vendors within 50 miles of Charlotte that could sell products through Ssaye's online marketplace."
                style={{ ...inputStyle, resize: "none", lineHeight: 1.5 }}
              />
            </div>

            <button
              type="button"
              aria-expanded={showFilters}
              onClick={() => setShowFilters((v) => !v)}
              style={{ display: "flex", alignItems: "center", gap: 6, padding: "4px 0 0 0", cursor: "pointer", border: "none", background: "transparent", alignSelf: "flex-start" }}
            >
              <svg
                width="14"
                height="14"
                viewBox="0 0 24 24"
                fill="none"
                style={{ transform: showFilters ? "rotate(180deg)" : undefined }}
              >
                <path d="M6 9l6 6 6-6" stroke="var(--text-soft)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
              <span style={{ fontSize: 13, fontWeight: 700, color: "var(--text-soft)" }}>Optional filters</span>
            </button>

            {showFilters && (
              <div className="stack-sm" style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <label style={labelStyle}>Industry</label>
                  <input {...register("industry")} placeholder="e.g. specialty foods" style={inputStyle} />
                </div>
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <label style={labelStyle}>Minimum score</label>
                  <input
                    type="number"
                    min={0}
                    max={100}
                    {...register("min_score", { valueAsNumber: true })}
                    placeholder="65"
                    style={inputStyle}
                  />
                </div>
              </div>
            )}

            {submitError && <div role="alert" style={{ fontSize: 13, color: "var(--danger)" }}>{submitError}</div>}

            <button
              type="submit"
              disabled={formState.isSubmitting}
              className="btn-primary"
              style={{
                marginTop: 4,
                width: "100%",
                padding: 13,
                border: "none",
                borderRadius: 9,
                background: "var(--accent)",
                color: "white",
                fontSize: 14.5,
                fontWeight: 700,
                cursor: "pointer",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: 8,
                boxShadow: "var(--shadow-sm)",
              }}
            >
              {formState.isSubmitting ? "Starting…" : "Find Opportunities"}
            </button>
          </form>

          <div style={{ marginTop: 32 }}>
            <div
              style={{
                fontSize: 12.5,
                fontWeight: 700,
                color: "var(--text-faint)",
                letterSpacing: "0.04em",
                textTransform: "uppercase",
                marginBottom: 12,
              }}
            >
              Recent Missions
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {!missions || missions.length === 0 ? (
                <div style={{ fontSize: 13, color: "var(--text-faint)" }}>No missions yet — start one above.</div>
              ) : (
                (showAllMissions ? missions : missions.slice(0, RECENT_LIMIT)).map((m) => (
                  <div
                    key={m.id}
                    onClick={() => m.latest_run_id && navigate(`/results/${m.latest_run_id}`)}
                    className={m.latest_run_id ? "card-link clickable" : undefined}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 12,
                      padding: "14px 16px",
                      background: "var(--surface)",
                      border: "1px solid var(--border)",
                      borderRadius: 10,
                      cursor: m.latest_run_id ? "pointer" : "default",
                    }}
                  >
                    <div>
                      <div style={{ fontSize: 13.5, fontWeight: 700, color: "var(--text)" }}>
                        {m.name || `${m.lead_type[0].toUpperCase()}${m.lead_type.slice(1)}s near ${m.location_text}`}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-faint)", marginTop: 2 }}>
                        {m.radius_miles} mi radius · {new Date(m.created_at).toLocaleDateString()} ·{" "}
                        {m.lead_count} {m.lead_count === 1 ? "lead" : "leads"}
                      </div>
                    </div>
                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none">
                      <path d="M9 6l6 6-6 6" stroke="var(--text-faint)" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  </div>
                ))
              )}
              {missions && missions.length > RECENT_LIMIT && (
                <button
                  type="button"
                  onClick={() => setShowAllMissions((v) => !v)}
                  style={{
                    alignSelf: "center",
                    marginTop: 4,
                    padding: "8px 14px",
                    border: "1px solid var(--border-strong)",
                    borderRadius: 8,
                    background: "var(--surface)",
                    color: "var(--text-soft)",
                    fontSize: 12.5,
                    fontWeight: 700,
                    cursor: "pointer",
                  }}
                >
                  {showAllMissions ? "Show fewer" : `Show all ${missions.length} missions`}
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

const labelStyle: React.CSSProperties = { fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" };

const inputStyle: React.CSSProperties = {
  width: "100%",
  padding: "10px 12px",
  border: "1px solid var(--border-strong)",
  borderRadius: 8,
  fontSize: 14,
  color: "var(--text)",
  background: "var(--surface-sunken)",
};
