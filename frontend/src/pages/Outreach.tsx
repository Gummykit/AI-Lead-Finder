import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { OutreachSequence, OutreachStatus, PrepareSavedResult } from "../api/types";
import {
  contactKindLabel,
  isSequenceRunning,
  primaryContact,
  SequenceDetail,
  SequenceStatusBadge,
} from "../components/SequenceDetail";
import { TopNav } from "../components/TopNav";

export function Outreach() {
  const queryClient = useQueryClient();
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  const { data: status } = useQuery({
    queryKey: ["outreach-status"],
    queryFn: () => api.get<OutreachStatus>("/outreach/status"),
  });

  const {
    data: sequences,
    isLoading,
    error: listError,
  } = useQuery<OutreachSequence[], ApiError>({
    queryKey: ["outreach-sequences"],
    queryFn: () => api.get<OutreachSequence[]>("/outreach/sequences"),
    // Poll only while the server is still working on something.
    refetchInterval: (query) => (query.state.data?.some(isSequenceRunning) ? 3000 : false),
  });

  const prepareMutation = useMutation<PrepareSavedResult, ApiError>({
    mutationFn: () => api.post<PrepareSavedResult>("/outreach/prepare-saved"),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["outreach-sequences"] }),
  });

  const profileMissing = status ? !status.sender_profile_complete : false;
  const modelMissing = status ? !status.llm_configured : false;
  const canPrepare = !!status && !profileMissing && !modelMissing && !prepareMutation.isPending;
  const result = prepareMutation.data;

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <TopNav active="outreach" />

      <div className="page-narrow pad wrap-sm" style={{ padding: "28px 28px 18px 28px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16 }}>
        <div>
          <h1 style={{ fontSize: 23, fontWeight: 800, letterSpacing: "-0.02em", margin: "0 0 4px 0" }}>Outreach</h1>
          <div style={{ fontSize: 13, color: "var(--text-faint)" }}>
            Draft emails for your saved leads, for you to review. Nothing is sent yet.
          </div>
        </div>
        <button
          type="button"
          onClick={() => prepareMutation.mutate()}
          disabled={!canPrepare}
          className="btn-primary"
          style={{
            flexShrink: 0,
            padding: "10px 18px",
            border: "none",
            borderRadius: 9,
            background: "var(--accent)",
            color: "white",
            fontSize: 13.5,
            fontWeight: 700,
            cursor: "pointer",
            boxShadow: "var(--shadow-sm)",
          }}
        >
          {prepareMutation.isPending ? "Starting…" : "Prepare saved leads"}
        </button>
      </div>

      <div className="page-narrow pad" style={{ padding: "0 28px 48px 28px", display: "flex", flexDirection: "column", gap: 12 }}>
        {(profileMissing || modelMissing) && (
          <Notice tone="warn">
            <div style={{ fontWeight: 700, marginBottom: 4 }}>Outreach can't be prepared yet</div>
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {profileMissing && (
                <li>
                  Your sender details are incomplete. <Link to="/settings">Fill them in under Settings</Link>.
                </li>
              )}
              {modelMissing && <li>No AI model key is configured on the server.</li>}
            </ul>
          </Notice>
        )}

        {prepareMutation.isError && (
          <Notice tone="danger">
            <span role="alert">{prepareMutation.error.message}</span>
          </Notice>
        )}

        {result && (
          <Notice tone="info">
            <div role="status">
              {result.queued === 0
                ? "No leads were queued."
                : `${result.queued} ${result.queued === 1 ? "lead" : "leads"} queued. Drafts will appear below as they finish.`}
              {result.queued === 0 && result.skipped.length === 0 && " Every saved lead already has outreach prepared."}
            </div>
            {result.skipped.length > 0 && (
              <div style={{ marginTop: 8 }}>
                <div style={{ fontWeight: 700, marginBottom: 4 }}>Skipped</div>
                <ul style={{ margin: 0, paddingLeft: 18 }}>
                  {result.skipped.map((s) => (
                    <li key={s.lead_id}>
                      <Link to={`/leads/${s.lead_id}`}>{s.org_name}</Link>: {s.reason}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </Notice>
        )}

        {listError && (
          <Notice tone="danger">
            <span role="alert">Couldn't load outreach: {listError.message}</span>
          </Notice>
        )}

        {isLoading && <div style={{ fontSize: 13, color: "var(--text-faint)" }}>Loading…</div>}

        {sequences && sequences.length === 0 && (
          <div
            style={{
              background: "var(--surface)",
              border: "1px solid var(--border)",
              borderRadius: 14,
              padding: "48px 24px",
              textAlign: "center",
              boxShadow: "var(--shadow-sm)",
            }}
          >
            <div style={{ fontSize: 14, fontWeight: 700, color: "var(--text)", marginBottom: 6 }}>No outreach prepared yet</div>
            <div style={{ fontSize: 13, color: "var(--text-faint)", lineHeight: 1.5 }}>
              Save leads to the pipeline, then prepare them here or from a lead's page.
            </div>
          </div>
        )}

        {sequences?.map((sequence) => (
          <SequenceRow
            key={sequence.id}
            sequence={sequence}
            open={!!expanded[sequence.id]}
            onToggle={() => setExpanded((e) => ({ ...e, [sequence.id]: !e[sequence.id] }))}
          />
        ))}
      </div>
    </div>
  );
}

function SequenceRow({ sequence, open, onToggle }: { sequence: OutreachSequence; open: boolean; onToggle: () => void }) {
  const primary = primaryContact(sequence);
  const panelId = `sequence-${sequence.id}`;

  return (
    <div style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 14, boxShadow: "var(--shadow-sm)" }}>
      <div className="wrap-sm" style={{ display: "flex", alignItems: "center", gap: 14, padding: "16px 20px" }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <Link to={`/leads/${sequence.lead_id}`} style={{ fontSize: 14.5, fontWeight: 700, color: "var(--text)" }}>
              {sequence.org_name}
            </Link>
            <SequenceStatusBadge status={sequence.status} />
          </div>
          {primary && (
            <div style={{ fontSize: 12.5, color: "var(--text-soft)", marginTop: 6, overflowWrap: "anywhere" }}>
              {primary.email}
              <span style={{ color: "var(--text-faint)" }}> · {contactKindLabel(primary.kind)}</span>
            </div>
          )}
          {sequence.reason && (
            <div style={{ fontSize: 12.5, color: "var(--text-faint)", marginTop: 6, lineHeight: 1.5 }}>{sequence.reason}</div>
          )}
        </div>
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          aria-controls={panelId}
          style={{
            flexShrink: 0,
            padding: "7px 12px",
            border: "1px solid var(--border-strong)",
            borderRadius: 8,
            background: "var(--surface)",
            color: "var(--text-soft)",
            fontSize: 12.5,
            fontWeight: 700,
            cursor: "pointer",
            display: "flex",
            alignItems: "center",
            gap: 6,
          }}
        >
          {open ? "Hide" : "Show"} details
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" aria-hidden="true" style={{ transform: open ? "rotate(180deg)" : undefined }}>
            <path d="M6 9l6 6 6-6" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
        </button>
      </div>
      {open && (
        <div id={panelId} style={{ padding: "18px 20px 20px 20px", borderTop: "1px solid var(--border)" }}>
          <SequenceDetail sequence={sequence} />
        </div>
      )}
    </div>
  );
}

const NOTICE_TONES = {
  warn: { background: "var(--warn-bg)", border: "var(--warn-border)" },
  danger: { background: "var(--danger-soft)", border: "var(--danger-border)" },
  info: { background: "var(--accent-soft)", border: "var(--accent-border)" },
};

function Notice({ tone, children }: { tone: keyof typeof NOTICE_TONES; children: React.ReactNode }) {
  return (
    <div
      style={{
        background: NOTICE_TONES[tone].background,
        border: `1px solid ${NOTICE_TONES[tone].border}`,
        borderRadius: 10,
        padding: "12px 16px",
        fontSize: 13,
        lineHeight: 1.5,
        color: "var(--text)",
      }}
    >
      {children}
    </div>
  );
}
