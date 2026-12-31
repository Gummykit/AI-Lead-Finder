import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { Mailbox, OutreachSequence, OutreachStatus, PrepareSavedResult, SendPlan } from "../api/types";
import {
  contactKindLabel,
  isFirstEmailSent,
  isSequenceInFlux,
  primaryContact,
  SequenceDetail,
  SequenceStatusBadge,
} from "../components/SequenceDetail";
import { TopNav } from "../components/TopNav";

type FilterKey = "all" | "ready" | "approved" | "sent" | "replied" | "other";

const FILTERS: { key: FilterKey; label: string }[] = [
  { key: "all", label: "All" },
  { key: "ready", label: "To review" },
  { key: "approved", label: "Approved" },
  { key: "sent", label: "Sent" },
  { key: "replied", label: "Replied" },
  { key: "other", label: "Other" },
];

/** Which filter a sequence falls under (besides "All"). */
function filterGroup(sequence: OutreachSequence): Exclude<FilterKey, "all"> {
  if (sequence.status === "ready") return "ready";
  if (sequence.status === "approved") return isFirstEmailSent(sequence) ? "sent" : "approved";
  if (sequence.status === "replied") return "replied";
  if (sequence.status === "finished") return "sent";
  return "other";
}

export function Outreach() {
  const queryClient = useQueryClient();
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [filter, setFilter] = useState<FilterKey>("all");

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
    // Poll only while the server is still working on something: preparing
    // drafts, sending an email, or about to send one.
    refetchInterval: (query) => (query.state.data?.some(isSequenceInFlux) ? 3000 : false),
  });

  // The "sent today" count in the strip moves when an email goes out.
  const sentCount = sequences?.reduce((n, s) => n + s.messages.filter((m) => m.status === "sent").length, 0);
  useEffect(() => {
    if (sentCount !== undefined) queryClient.invalidateQueries({ queryKey: ["outreach-status"] });
  }, [sentCount, queryClient]);

  const prepareMutation = useMutation<PrepareSavedResult, ApiError>({
    mutationFn: () => api.post<PrepareSavedResult>("/outreach/prepare-saved"),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["outreach-sequences"] }),
  });

  const profileMissing = status ? !status.sender_profile_complete : false;
  const modelMissing = status ? !status.llm_configured : false;
  const canPrepare = !!status && !profileMissing && !modelMissing && !prepareMutation.isPending;
  const result = prepareMutation.data;

  const counts: Record<FilterKey, number> = { all: sequences?.length ?? 0, ready: 0, approved: 0, sent: 0, replied: 0, other: 0 };
  for (const sequence of sequences ?? []) counts[filterGroup(sequence)] += 1;
  const visible = sequences?.filter((sequence) => filter === "all" || filterGroup(sequence) === filter);

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <TopNav active="outreach" />

      <div className="page-narrow pad wrap-sm" style={{ padding: "28px 28px 18px 28px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16 }}>
        <div>
          <h1 style={{ fontSize: 23, fontWeight: 800, letterSpacing: "-0.02em", margin: "0 0 4px 0" }}>Outreach</h1>
          <div style={{ fontSize: 13, color: "var(--text-faint)" }}>
            Draft emails for your saved leads, for you to review. Nothing is sent until you approve it.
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
        {status && <SendingStrip status={status} />}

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

        {sequences && sequences.length > 0 && (
          <div role="group" aria-label="Filter outreach" style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {FILTERS.map((f) => {
              const active = filter === f.key;
              return (
                <button
                  type="button"
                  key={f.key}
                  aria-pressed={active}
                  className={active ? undefined : "chip"}
                  onClick={() => setFilter(f.key)}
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
                  {f.label} <span className="mono" style={{ fontSize: 11.5 }}>{counts[f.key]}</span>
                </button>
              );
            })}
          </div>
        )}

        {sequences && sequences.length > 0 && visible?.length === 0 && (
          <div style={{ fontSize: 13, color: "var(--text-faint)", padding: "8px 2px" }}>Nothing under this filter.</div>
        )}

        {visible?.map((sequence) => (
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
            <SequenceStatusBadge sequence={sequence} />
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

const stripButtonStyle: React.CSSProperties = {
  flexShrink: 0,
  padding: "7px 12px",
  border: "1px solid var(--border-strong)",
  borderRadius: 8,
  background: "var(--surface)",
  color: "var(--text)",
  fontSize: 12.5,
  fontWeight: 700,
  cursor: "pointer",
};

/** One line on whether emails can go out right now, with the controls that
 * apply: pause or resume, and start a send run. */
function SendingStrip({ status }: { status: OutreachStatus }) {
  const queryClient = useQueryClient();

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["outreach-status"] });
    queryClient.invalidateQueries({ queryKey: ["outreach-sequences"] });
    queryClient.invalidateQueries({ queryKey: ["mailbox"] });
  };

  const pauseMutation = useMutation<Mailbox, ApiError, boolean>({
    mutationFn: (paused) => api.post<Mailbox>("/settings/mailbox/pause", { paused }),
    onSuccess: refresh,
  });

  const sendMutation = useMutation<SendPlan, ApiError>({
    mutationFn: () => api.post<SendPlan>("/outreach/send-due"),
    onSuccess: refresh,
  });

  const setPaused = (paused: boolean) => {
    sendMutation.reset();
    pauseMutation.mutate(paused);
  };

  const sendPlan = sendMutation.data;
  const error = pauseMutation.error ?? sendMutation.error;

  let dot = "var(--good)";
  let message: React.ReactNode;
  let actions: React.ReactNode = null;

  if (!status.mailbox_connected) {
    dot = "var(--warn)";
    message = (
      <>
        No mailbox connected. <Link to="/settings">Connect one in Settings</Link> to send.
      </>
    );
  } else if (!status.sending_enabled) {
    dot = "var(--warn)";
    message = "Sending is switched off on the server. Approved emails wait until it is turned on.";
  } else if (status.mailbox_paused) {
    dot = "var(--warn)";
    message = "Sending is paused.";
    actions = (
      <button type="button" disabled={pauseMutation.isPending} onClick={() => setPaused(false)} style={stripButtonStyle}>
        {pauseMutation.isPending ? "Resuming…" : "Resume"}
      </button>
    );
  } else {
    if (!status.in_send_window) dot = "var(--text-faint)";
    message = (
      <>
        <span className="mono" style={{ fontWeight: 600 }}>
          {status.sent_today}
        </span>{" "}
        of{" "}
        <span className="mono" style={{ fontWeight: 600 }}>
          {status.daily_limit}
        </span>{" "}
        sent today{!status.in_send_window && " · outside sending hours"}
      </>
    );
    actions = (
      <>
        <button type="button" disabled={pauseMutation.isPending} onClick={() => setPaused(true)} style={stripButtonStyle}>
          {pauseMutation.isPending ? "Pausing…" : "Pause sending"}
        </button>
        <button type="button" disabled={sendMutation.isPending} onClick={() => sendMutation.mutate()} style={stripButtonStyle}>
          {sendMutation.isPending ? "Checking…" : "Send due emails now"}
        </button>
      </>
    );
  }

  return (
    <div
      style={{
        background: "var(--surface)",
        border: "1px solid var(--border)",
        borderRadius: 14,
        padding: "12px 16px",
        boxShadow: "var(--shadow-sm)",
        fontSize: 13,
        lineHeight: 1.5,
        color: "var(--text-soft)",
      }}
    >
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "10px 14px" }}>
        <div style={{ flex: "1 1 220px", minWidth: 0, display: "flex", alignItems: "flex-start", gap: 9 }}>
          <div aria-hidden="true" style={{ width: 7, height: 7, borderRadius: "50%", flexShrink: 0, marginTop: 7, background: dot }} />
          <div style={{ minWidth: 0 }}>{message}</div>
        </div>
        {actions && <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>{actions}</div>}
      </div>

      {status.mailbox_connected && (
        <div style={{ marginTop: 6, paddingLeft: 16, fontSize: 12.5, color: "var(--text-faint)", overflowWrap: "anywhere" }}>
          {!status.reply_checking ? (
            <>
              Reply checking is not set up, so follow-ups won't be sent. <Link to="/settings">Add the inbox details in Settings</Link>.
            </>
          ) : status.reply_check_error ? (
            <span role="alert" style={{ color: "var(--warn-text)", fontWeight: 600 }}>
              Replies couldn't be checked, so follow-ups are on hold: {status.reply_check_error}
            </span>
          ) : status.replies_checked_at ? (
            <>
              Replies last checked {new Date(status.replies_checked_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}
              {status.replies_waiting > 0 && (
                <>
                  {" · "}
                  <Link to="/inbox" style={{ fontWeight: 700 }}>
                    {status.replies_waiting} waiting in Inbox
                  </Link>
                </>
              )}
            </>
          ) : (
            "Replies have not been checked yet."
          )}
        </div>
      )}

      {sendPlan && (
        <div role="status" style={{ marginTop: 10, paddingTop: 10, borderTop: "1px solid var(--border)" }}>
          {sendPlan.will_send > 0 ? `${sendPlan.will_send} being sent.` : "Nothing is due to send right now."}
          {sendPlan.held.length > 0 && (
            <div style={{ marginTop: 6 }}>
              <div style={{ fontWeight: 700, color: "var(--text)" }}>Held back</div>
              <ul style={{ margin: "4px 0 0 0", paddingLeft: 18 }}>
                {sendPlan.held.map((h) => (
                  <li key={`${h.lead_id}-${h.reason}`} style={{ overflowWrap: "anywhere" }}>
                    <Link to={`/leads/${h.lead_id}`}>{h.org_name}</Link>: {h.reason}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {error && (
        <div role="alert" style={{ marginTop: 8, color: "var(--danger)" }}>
          {error.message}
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
