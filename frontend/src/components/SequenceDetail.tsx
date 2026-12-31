import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type {
  MessageEditInput,
  MessageStatus,
  OutreachContact,
  OutreachMessage,
  OutreachSequence,
  OutreachStep,
  SequenceStatus,
} from "../api/types";
import { inputStyle } from "./formStyles";

export const SEQUENCE_STATUS_LABELS: Record<SequenceStatus, string> = {
  preparing: "Preparing…",
  ready: "Ready to review",
  approved: "Approved",
  replied: "Replied",
  finished: "All sent, no reply",
  rejected: "Rejected",
  stopped: "Stopped",
  no_contact: "No email found",
  needs_info: "Not enough information",
  duplicate: "Duplicate",
  failed: "Failed",
};

const STEP_LABELS: Record<OutreachStep, string> = {
  1: "First email",
  2: "Follow-up 1",
  3: "Follow-up 2",
};

const STEPS: OutreachStep[] = [1, 2, 3];

// The server treats a "preparing" sequence that hasn't been touched for this
// long as interrupted and lets it be started again (STALE_AFTER in the router).
const STALE_AFTER_MS = 10 * 60 * 1000;

/** True while the server is still preparing this sequence. */
export function isSequenceRunning(sequence: OutreachSequence): boolean {
  return sequence.status === "preparing" && Date.now() - new Date(sequence.updated_at).getTime() < STALE_AFTER_MS;
}

/** The first email of the sequence. */
export function firstMessage(sequence: OutreachSequence): OutreachMessage | undefined {
  return sequence.messages.find((m) => m.step === 1);
}

/** True when the first email has gone out. */
export function isFirstEmailSent(sequence: OutreachSequence): boolean {
  return firstMessage(sequence)?.status === "sent";
}

/** The email that goes out next in an approved sequence, if any. */
export function nextMessage(sequence: OutreachSequence): OutreachMessage | undefined {
  if (sequence.status !== "approved" || sequence.next_step == null) return undefined;
  return sequence.messages.find((m) => m.step === sequence.next_step);
}

/** True while something is about to change on the server (preparing, an
 * email mid-send, or an approved email with nothing holding it back),
 * so the page should keep checking. */
export function isSequenceInFlux(sequence: OutreachSequence): boolean {
  if (isSequenceRunning(sequence)) return true;
  if (sequence.messages.some((m) => m.status === "sending")) return true;
  return !sequence.hold_reason && nextMessage(sequence)?.status === "approved";
}

export function primaryContact(sequence: OutreachSequence): OutreachContact | undefined {
  return sequence.contacts.find((c) => c.is_primary);
}

export function contactKindLabel(kind: OutreachContact["kind"]): string {
  return kind === "personal" ? "Personal address" : "Shared inbox";
}

type Tone = "accent" | "good" | "warn" | "danger" | "neutral";

const TONE_COLORS: Record<Tone, { color: string; background: string }> = {
  accent: { color: "var(--accent-strong)", background: "var(--accent-soft)" },
  good: { color: "var(--good)", background: "var(--good-soft)" },
  warn: { color: "var(--warn-text)", background: "var(--warn-soft)" },
  danger: { color: "var(--danger)", background: "var(--danger-soft)" },
  neutral: { color: "var(--text-soft)", background: "var(--surface-sunken)" },
};

const STATUS_TONES: Record<SequenceStatus, Tone> = {
  preparing: "accent",
  ready: "good",
  approved: "accent",
  replied: "good",
  finished: "neutral",
  rejected: "neutral",
  stopped: "neutral",
  no_contact: "neutral",
  needs_info: "warn",
  duplicate: "neutral",
  failed: "danger",
};

/** The label and colour for a sequence. An approved sequence is described by
 * how far its emails have got. */
function sequenceBadge(sequence: OutreachSequence): { label: string; tone: Tone } {
  if (sequence.status === "approved") {
    if (sequence.messages.some((m) => m.status === "sending")) return { label: "Sending…", tone: "accent" };
    if (sequence.messages.some((m) => m.status === "unclear")) return { label: "Needs your check", tone: "warn" };
    switch (firstMessage(sequence)?.status) {
      case "sent": {
        const sent = sequence.messages.filter((m) => m.status === "sent").length;
        return { label: sent > 1 ? `${sent} emails sent` : "First email sent", tone: "good" };
      }
      case "sending":
        return { label: "Sending…", tone: "accent" };
      case "unclear":
        return { label: "Needs your check", tone: "warn" };
      case "failed":
        return { label: "Send failed", tone: "danger" };
      default:
        return { label: "Approved · waiting to send", tone: "accent" };
    }
  }
  return { label: SEQUENCE_STATUS_LABELS[sequence.status] ?? sequence.status, tone: STATUS_TONES[sequence.status] ?? "neutral" };
}

export function SequenceStatusBadge({ sequence }: { sequence: OutreachSequence }) {
  const { label, tone } = sequenceBadge(sequence);
  return (
    <span
      style={{
        ...TONE_COLORS[tone],
        flexShrink: 0,
        fontSize: 11.5,
        fontWeight: 700,
        padding: "3px 9px",
        borderRadius: 10,
        whiteSpace: "nowrap",
      }}
    >
      {label}
    </span>
  );
}

/** Opens in a new tab. Addresses come from scraped pages, so anything that
 * isn't plain http(s) is shown as text rather than made clickable. */
export function ExternalLink({ href: rawHref, children }: { href: string; children?: React.ReactNode }) {
  // Some older saved records carry a doubled scheme ("https://http://…").
  const href = rawHref.replace(/^https?:\/\/(?=https?:\/\/)/i, "");
  const style: React.CSSProperties = { fontSize: 12.5, fontWeight: 600, overflowWrap: "anywhere" };
  if (!/^https?:\/\//i.test(href)) {
    return <span style={{ ...style, color: "var(--text-soft)" }}>{children ?? href}</span>;
  }
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" style={style}>
      {children ?? href}
    </a>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return (
    <div style={{ fontSize: 11.5, fontWeight: 700, color: "var(--text-faint)", textTransform: "uppercase", letterSpacing: "0.03em", marginBottom: 6 }}>
      {children}
    </div>
  );
}

const listStyle: React.CSSProperties = { listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 5 };

const secondaryButtonStyle: React.CSSProperties = {
  padding: "8px 14px",
  border: "1px solid var(--border-strong)",
  borderRadius: 8,
  background: "var(--surface)",
  color: "var(--text)",
  fontSize: 13,
  fontWeight: 700,
  cursor: "pointer",
};

const primaryButtonStyle: React.CSSProperties = {
  ...secondaryButtonStyle,
  border: "1px solid transparent",
  background: "var(--accent)",
  color: "white",
  boxShadow: "var(--shadow-sm)",
};

const dangerButtonStyle: React.CSSProperties = { ...secondaryButtonStyle, color: "var(--danger)" };

const errorStyle: React.CSSProperties = { fontSize: 12.5, color: "var(--danger)", lineHeight: 1.5 };
const hintStyle: React.CSSProperties = { fontSize: 12, color: "var(--text-faint)", lineHeight: 1.5 };

/** Reloads everything a change to a sequence can affect. Resolves once the
 * visible lists have been fetched again. */
function useRefreshOutreach(leadId: string) {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: ["outreach-sequences"] }),
      queryClient.invalidateQueries({ queryKey: ["lead-outreach", leadId] }),
      queryClient.invalidateQueries({ queryKey: ["outreach-status"] }),
      queryClient.invalidateQueries({ queryKey: ["pipeline"] }),
      queryClient.invalidateQueries({ queryKey: ["lead", leadId] }),
    ]);
}

const UNSENT: MessageStatus[] = ["draft", "approved"];

function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function messageChip(message: OutreachMessage): { label: string; tone: Tone } {
  switch (message.status) {
    case "approved":
      return { label: message.due_at ? `Approved · due about ${shortDate(message.due_at)}` : "Approved", tone: "accent" };
    case "sending":
      return { label: "Sending…", tone: "accent" };
    case "sent": {
      const when = message.sent_at ? ` ${shortDate(message.sent_at)}` : "";
      const to = message.to_email ? ` to ${message.to_email}` : "";
      return { label: `Sent${when}${to}`, tone: "good" };
    }
    case "unclear":
      return { label: "Not confirmed", tone: "warn" };
    case "failed":
      return { label: "Failed", tone: "danger" };
    case "cancelled":
      return { label: "Cancelled", tone: "neutral" };
    default:
      return { label: "Draft", tone: "neutral" };
  }
}

/** The sign-off, postal address and opt-out line the server appends: the
 * full text with the editable body taken off the front. */
function footerOf(message: OutreachMessage): string {
  if (!message.full_text.startsWith(message.body)) return "";
  return message.full_text.slice(message.body.length).replace(/^\s+/, "");
}

// Mirrors MessageEditIn on the server.
const SUBJECT_MAX = 200;
const BODY_MAX = 6000;

function MessageDraft({ sequence, message }: { sequence: OutreachSequence; message: OutreachMessage }) {
  const refresh = useRefreshOutreach(sequence.lead_id);
  const fieldId = useId();
  const [editing, setEditing] = useState(false);
  const [subject, setSubject] = useState(message.subject);
  const [body, setBody] = useState(message.body);

  const base = `/outreach/sequences/${sequence.id}/messages/${message.step}`;

  const saveMutation = useMutation<void, ApiError, MessageEditInput>({
    mutationFn: (payload) => api.patch<void>(base, payload),
    onSuccess: async () => {
      await refresh();
      setEditing(false);
    },
  });

  const resolveMutation = useMutation<void, ApiError, "sent" | "not_sent">({
    mutationFn: (outcome) => api.post<void>(`${base}/resolve`, { outcome }),
    onSuccess: refresh,
  });

  const canEdit = (sequence.status === "ready" || sequence.status === "approved") && UNSENT.includes(message.status);
  const firstStillUnsent = UNSENT.includes(firstMessage(sequence)?.status ?? "draft");
  const chip = messageChip(message);
  const footer = footerOf(message);
  // The first email's wait is explained beside the Approve and Withdraw buttons.
  const waiting =
    message.step > 1 && sequence.status === "approved" && sequence.next_step === message.step && message.status === "approved"
      ? sequence.hold_reason
      : null;

  const startEditing = () => {
    setSubject(message.subject);
    setBody(message.body);
    saveMutation.reset();
    setEditing(true);
  };

  const onSave = (e: React.FormEvent) => {
    e.preventDefault();
    saveMutation.mutate(message.step === 1 ? { subject, body } : { body });
  };

  return (
    // The first email is open; follow-ups stay folded until asked for.
    <details className="draft" open={message.step === 1}>
      <summary>
        <span
          style={{
            ...TONE_COLORS.accent,
            flexShrink: 0,
            fontSize: 11,
            fontWeight: 700,
            padding: "3px 8px",
            borderRadius: 10,
            whiteSpace: "nowrap",
          }}
        >
          {STEP_LABELS[message.step] ?? `Email ${message.step}`}
        </span>
        <span
          style={{
            ...TONE_COLORS[chip.tone],
            border: chip.tone === "neutral" ? "1px solid var(--border)" : "1px solid transparent",
            minWidth: 0,
            fontSize: 11,
            fontWeight: 700,
            padding: "2px 8px",
            borderRadius: 10,
            overflowWrap: "anywhere",
          }}
        >
          {chip.label}
        </span>
        <span style={{ flex: "1 1 140px", minWidth: 0, fontSize: 13.5, fontWeight: 700, color: "var(--text)", overflowWrap: "anywhere" }}>
          {message.subject}
        </span>
        <svg className="chevron" width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M6 9l6 6 6-6" stroke="var(--text-faint)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </summary>

      <div style={{ padding: "14px 16px", background: "var(--surface)", borderRadius: "0 0 10px 10px", display: "flex", flexDirection: "column", gap: 12 }}>
        {message.status === "unclear" && (
          <div style={{ background: "var(--warn-bg)", border: "1px solid var(--warn-border)", borderRadius: 10, padding: "12px 14px" }}>
            <div style={{ fontSize: 13, color: "var(--text)", lineHeight: 1.5 }}>
              We couldn't confirm whether this email went out. Check your mailbox's Sent folder.
            </div>
            {message.send_error && <div style={{ ...hintStyle, color: "var(--text-soft)", marginTop: 4 }}>{message.send_error}</div>}
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
              <button type="button" disabled={resolveMutation.isPending} onClick={() => resolveMutation.mutate("sent")} style={secondaryButtonStyle}>
                It was sent
              </button>
              <button type="button" disabled={resolveMutation.isPending} onClick={() => resolveMutation.mutate("not_sent")} style={secondaryButtonStyle}>
                It wasn't sent
              </button>
            </div>
            {resolveMutation.isError && (
              <div role="alert" style={{ ...errorStyle, marginTop: 8 }}>
                {resolveMutation.error.message}
              </div>
            )}
          </div>
        )}

        {waiting && (
          <div role="status" style={{ fontSize: 12.5, color: "var(--text-soft)", lineHeight: 1.5 }}>
            Waiting: {waiting}
            {message.due_at && ` Due about ${shortDate(message.due_at)}.`}
          </div>
        )}

        {message.status !== "unclear" && message.send_error && (
          <div
            style={{
              background: "var(--danger-soft)",
              border: "1px solid var(--danger-border)",
              borderRadius: 10,
              padding: "10px 14px",
              fontSize: 12.5,
              lineHeight: 1.5,
              color: "var(--text)",
              overflowWrap: "anywhere",
            }}
          >
            {message.send_error}
          </div>
        )}

        {editing ? (
          <form onSubmit={onSave} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {message.step === 1 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                <label htmlFor={`${fieldId}-subject`} style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" }}>
                  Subject
                </label>
                <input
                  id={`${fieldId}-subject`}
                  required
                  maxLength={SUBJECT_MAX}
                  value={subject}
                  onChange={(e) => setSubject(e.target.value)}
                  style={inputStyle}
                />
              </div>
            )}
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <label htmlFor={`${fieldId}-body`} style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" }}>
                Email text
              </label>
              <textarea
                id={`${fieldId}-body`}
                required
                rows={10}
                maxLength={BODY_MAX}
                value={body}
                onChange={(e) => setBody(e.target.value)}
                aria-describedby={`${fieldId}-help`}
                style={{ ...inputStyle, resize: "vertical", lineHeight: 1.6 }}
              />
            </div>
            {footer && (
              <div>
                <div style={{ ...hintStyle, marginBottom: 4 }}>Added to the end automatically:</div>
                <div
                  style={{
                    padding: "10px 12px",
                    background: "var(--surface-sunken)",
                    border: "1px dashed var(--border-strong)",
                    borderRadius: 8,
                    fontSize: 13,
                    lineHeight: 1.6,
                    color: "var(--text-faint)",
                    whiteSpace: "pre-wrap",
                    overflowWrap: "anywhere",
                  }}
                >
                  {footer}
                </div>
              </div>
            )}
            <div id={`${fieldId}-help`} style={hintStyle}>
              {sequence.status === "approved"
                ? firstStillUnsent
                  ? "Saving sends these drafts back for approval."
                  : "After saving, this follow-up needs approving again."
                : message.step === 1
                  ? "Follow-ups reply in the same thread, so they keep this subject."
                  : "Follow-ups reply to the first email, so they keep its subject."}
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
              <button type="submit" className="btn-primary" disabled={saveMutation.isPending || !body.trim()} style={primaryButtonStyle}>
                {saveMutation.isPending ? "Saving…" : "Save"}
              </button>
              <button type="button" disabled={saveMutation.isPending} onClick={() => setEditing(false)} style={secondaryButtonStyle}>
                Cancel
              </button>
            </div>
            {saveMutation.isError && (
              <div role="alert" style={errorStyle}>
                Couldn't save: {saveMutation.error.message}
              </div>
            )}
          </form>
        ) : (
          <>
            <div style={{ fontSize: 13.5, lineHeight: 1.65, color: "var(--text-soft)", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
              {message.full_text}
            </div>
            {canEdit && (
              <div>
                <button type="button" onClick={startEditing} style={secondaryButtonStyle}>
                  Edit
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </details>
  );
}

type SequenceAction = "approve" | "reject" | "withdraw";

/** Approve, reject, withdraw, stop and test, depending on where the sequence is. */
function SequenceActions({ sequence }: { sequence: OutreachSequence }) {
  const refresh = useRefreshOutreach(sequence.lead_id);
  const base = `/outreach/sequences/${sequence.id}`;

  const actionMutation = useMutation<void, ApiError, SequenceAction>({
    mutationFn: (action) => api.post<void>(`${base}/${action}`),
    onSuccess: refresh,
  });

  const testMutation = useMutation<void, ApiError>({
    mutationFn: () => api.post<void>(`${base}/send-test`),
  });

  const run = (action: SequenceAction, confirmText?: string) => {
    if (confirmText && !window.confirm(confirmText)) return;
    testMutation.reset();
    actionMutation.mutate(action);
  };

  const sendTest = () => {
    actionMutation.reset();
    testMutation.mutate();
  };

  const first = firstMessage(sequence);
  const busy = actionMutation.isPending;
  const pendingAction = busy ? actionMutation.variables : undefined;
  const REJECT_CONFIRM = "Reject these drafts? Nothing will be sent to this organization.";

  const testButton = (
    <button type="button" disabled={busy || testMutation.isPending} onClick={sendTest} style={secondaryButtonStyle}>
      {testMutation.isPending ? "Sending test…" : "Send a test to myself"}
    </button>
  );

  let content: React.ReactNode = null;

  if (sequence.status === "ready") {
    content = (
      <>
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
          <button type="button" className="btn-primary" disabled={busy} onClick={() => run("approve")} style={primaryButtonStyle}>
            {pendingAction === "approve" ? "Approving…" : "Approve"}
          </button>
          <button type="button" disabled={busy} onClick={() => run("reject", REJECT_CONFIRM)} style={dangerButtonStyle}>
            {pendingAction === "reject" ? "Rejecting…" : "Reject"}
          </button>
          {testButton}
        </div>
        <div style={hintStyle}>
          Approving covers the first email and both follow-ups. The follow-ups go out about 3 and 8 days later, and stop as soon as someone
          replies.
        </div>
      </>
    );
  } else if (sequence.status === "approved" && first?.status === "sent") {
    const needsApproval = sequence.messages.some((m) => m.status === "draft");
    content = (
      <>
        {needsApproval && <div style={{ fontSize: 13, color: "var(--text-soft)", lineHeight: 1.5 }}>An edited follow-up needs approving again.</div>}
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
          {needsApproval && (
            <button type="button" className="btn-primary" disabled={busy} onClick={() => run("approve")} style={primaryButtonStyle}>
              {pendingAction === "approve" ? "Approving…" : "Approve changes"}
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => run("reject", "Stop this outreach? No further emails will be sent.")}
            style={dangerButtonStyle}
          >
            {pendingAction === "reject" ? "Stopping…" : "Stop"}
          </button>
        </div>
      </>
    );
  } else if (sequence.status === "approved" && first?.status === "failed") {
    content = (
      <>
        <div style={{ fontSize: 13, color: "var(--text-soft)", lineHeight: 1.5 }}>
          The first email couldn't be sent. Withdraw the approval to prepare this outreach again, or reject it.
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
          <button type="button" disabled={busy} onClick={() => run("withdraw")} style={secondaryButtonStyle}>
            {pendingAction === "withdraw" ? "Withdrawing…" : "Withdraw approval"}
          </button>
          <button type="button" disabled={busy} onClick={() => run("reject", REJECT_CONFIRM)} style={dangerButtonStyle}>
            {pendingAction === "reject" ? "Rejecting…" : "Reject"}
          </button>
        </div>
      </>
    );
  } else if (sequence.status === "approved" && first?.status === "approved") {
    content = (
      <>
        <div role="status" style={{ fontSize: 13, color: "var(--text-soft)", lineHeight: 1.5 }}>
          {sequence.hold_reason ? `Waiting: ${sequence.hold_reason}` : "Queued to send."}
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
          <button type="button" disabled={busy} onClick={() => run("withdraw")} style={secondaryButtonStyle}>
            {pendingAction === "withdraw" ? "Withdrawing…" : "Withdraw approval"}
          </button>
          {testButton}
        </div>
      </>
    );
  }

  if (!content) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10, paddingTop: 16, borderTop: "1px solid var(--border)" }}>
      {content}
      {testMutation.isSuccess && (
        <div role="status" style={{ fontSize: 12.5, fontWeight: 700, color: "var(--good)" }}>
          Test sent to your mailbox
        </div>
      )}
      {actionMutation.isError && (
        <div role="alert" style={errorStyle}>
          {actionMutation.error.message}
        </div>
      )}
      {testMutation.isError && (
        <div role="alert" style={errorStyle}>
          Couldn't send the test: {testMutation.error.message}
        </div>
      )}
    </div>
  );
}

/** Everything found and written for one lead: the contact and where it was
 * published, the pages read, problems with the drafts, the three emails, and
 * the actions to approve, edit and stop them. */
export function SequenceDetail({ sequence }: { sequence: OutreachSequence }) {
  const primary = primaryContact(sequence);
  const others = sequence.contacts.filter((c) => c !== primary);
  const running = isSequenceRunning(sequence);
  const firstSent = firstMessage(sequence)?.status === "sent";
  const heldUntil =
    sequence.status === "approved" && sequence.hold_until && new Date(sequence.hold_until).getTime() > Date.now() ? sequence.hold_until : null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {sequence.status === "preparing" && (
        <div style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 13, color: "var(--text-soft)", lineHeight: 1.5 }}>
          {running && (
            <div
              aria-hidden="true"
              style={{
                width: 14,
                height: 14,
                flexShrink: 0,
                border: "2px solid var(--border)",
                borderTopColor: "var(--accent)",
                borderRadius: "50%",
                animation: "spin 0.8s linear infinite",
              }}
            />
          )}
          {running
            ? "Looking for a contact email, reading the website and writing drafts. This can take a few minutes."
            : "Preparation was interrupted. Use Prepare again on the lead's page."}
        </div>
      )}

      {sequence.reply_count > 0 && (
        <div style={{ fontSize: 13, color: "var(--text-soft)", lineHeight: 1.5 }}>
          {sequence.reply_count === 1 ? "They replied." : `They replied ${sequence.reply_count} times.`}{" "}
          <Link to="/inbox" style={{ fontWeight: 700 }}>
            View reply in Inbox
          </Link>
        </div>
      )}

      {heldUntil && (
        <div
          role="note"
          style={{
            background: "var(--accent-soft)",
            border: "1px solid var(--accent-border)",
            borderRadius: 10,
            padding: "10px 14px",
            fontSize: 13,
            lineHeight: 1.5,
            color: "var(--text)",
          }}
        >
          Out-of-office reply received: follow-ups wait until {shortDate(heldUntil)}.
        </div>
      )}

      {primary && (
        <div>
          <Label>Contact</Label>
          <div style={{ fontSize: 13.5, color: "var(--text)", overflowWrap: "anywhere" }}>
            {primary.email}
            <span style={{ fontSize: 12, color: "var(--text-faint)" }}> · {contactKindLabel(primary.kind)}</span>
          </div>
          <div style={{ fontSize: 12.5, color: "var(--text-faint)", marginTop: 4 }}>
            Found on <ExternalLink href={primary.source_url} />
          </div>
        </div>
      )}

      {others.length > 0 && (
        <div>
          <Label>Other addresses found</Label>
          <ul style={listStyle}>
            {others.map((c) => (
              <li key={c.email} style={{ fontSize: 12.5, color: "var(--text-soft)", overflowWrap: "anywhere" }}>
                {c.email}
                <span style={{ color: "var(--text-faint)" }}> · {contactKindLabel(c.kind)} · </span>
                <ExternalLink href={c.source_url}>source</ExternalLink>
              </li>
            ))}
          </ul>
        </div>
      )}

      {sequence.pages_read.length > 0 && (
        <div>
          <Label>Pages read</Label>
          <ul style={listStyle}>
            {sequence.pages_read.map((url) => (
              <li key={url}>
                <ExternalLink href={url} />
              </li>
            ))}
          </ul>
        </div>
      )}

      {sequence.problems.length > 0 && (
        <div
          role="note"
          style={{ background: "var(--warn-bg)", border: "1px solid var(--warn-border)", borderRadius: 10, padding: "12px 14px" }}
        >
          <div style={{ fontSize: 13, fontWeight: 700, color: "var(--text)", marginBottom: 8 }}>Problems with these drafts</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {STEPS.map((step) => {
              const problems = sequence.problems.filter((p) => p.step === step);
              if (problems.length === 0) return null;
              return (
                <div key={step}>
                  <div style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text)" }}>{STEP_LABELS[step]}</div>
                  <ul style={{ margin: "4px 0 0 0", paddingLeft: 18, fontSize: 12.5, color: "var(--text)", lineHeight: 1.5 }}>
                    {problems.map((p, i) => (
                      <li key={i}>{p.problem}</li>
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {sequence.messages.length > 0 && (
        <div>
          <Label>{firstSent ? "Emails" : "Email drafts"}</Label>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {sequence.messages.map((message) => (
              <MessageDraft key={message.step} sequence={sequence} message={message} />
            ))}
          </div>
          {sequence.messages.some((m) => m.step > 1) && (
            <div style={{ ...hintStyle, marginTop: 8 }}>
              Follow-ups go out about 3 and 8 days after the first email, in the same thread, and stop as soon as someone replies.
            </div>
          )}
        </div>
      )}

      <SequenceActions sequence={sequence} />
    </div>
  );
}
