import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { OutreachReply, OutreachStatus, ReplyCategory, ReplyCheck } from "../api/types";
import { inputStyle } from "../components/formStyles";
import { TopNav } from "../components/TopNav";

type FilterKey = "needs" | "all";
type Tone = "accent" | "good" | "warn" | "danger" | "neutral";

const TONE_COLORS: Record<Tone, { color: string; background: string }> = {
  accent: { color: "var(--accent-strong)", background: "var(--accent-soft)" },
  good: { color: "var(--good)", background: "var(--good-soft)" },
  warn: { color: "var(--warn-text)", background: "var(--warn-soft)" },
  danger: { color: "var(--danger)", background: "var(--danger-soft)" },
  neutral: { color: "var(--text-soft)", background: "var(--surface-sunken)" },
};

const CATEGORIES: Record<ReplyCategory, { label: string; tone: Tone }> = {
  interested: { label: "Interested", tone: "good" },
  question: { label: "Question", tone: "accent" },
  not_now: { label: "Not now", tone: "neutral" },
  wrong_person: { label: "Wrong person", tone: "neutral" },
  not_interested: { label: "Not interested", tone: "neutral" },
  unsubscribe: { label: "Unsubscribe", tone: "warn" },
};

// Mirrors AnswerEditIn on the server.
const ANSWER_MAX = 6000;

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

const errorStyle: React.CSSProperties = { fontSize: 12.5, color: "var(--danger)", lineHeight: 1.5, overflowWrap: "anywhere" };
const hintStyle: React.CSSProperties = { fontSize: 12, color: "var(--text-faint)", lineHeight: 1.5 };
const noteStyle: React.CSSProperties = { fontSize: 13, color: "var(--text-soft)", lineHeight: 1.5 };
const quoteStyle: React.CSSProperties = {
  padding: "12px 14px",
  background: "var(--surface-sunken)",
  border: "1px solid var(--border)",
  borderRadius: 10,
  fontSize: 13.5,
  lineHeight: 1.65,
  color: "var(--text)",
  whiteSpace: "pre-wrap",
  overflowWrap: "anywhere",
};

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

function needsYou(reply: OutreachReply): boolean {
  return reply.kind !== "auto_reply" && !reply.handled;
}

function replyChip(reply: OutreachReply): { label: string; tone: Tone } | null {
  if (reply.kind === "bounce") return { label: "Bounced", tone: "danger" };
  if (reply.kind === "auto_reply") return { label: "Automatic reply", tone: "neutral" };
  if (reply.opted_out) return { label: "Opted out", tone: "warn" };
  return reply.category ? CATEGORIES[reply.category] : null;
}

function Chip({ label, tone }: { label: string; tone: Tone }) {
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

export function Inbox() {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<FilterKey>("needs");

  const { data: status } = useQuery({
    queryKey: ["outreach-status"],
    queryFn: () => api.get<OutreachStatus>("/outreach/status"),
  });

  const {
    data: replies,
    isLoading,
    error: listError,
  } = useQuery<OutreachReply[], ApiError>({
    queryKey: ["outreach-replies"],
    queryFn: () => api.get<OutreachReply[]>("/outreach/replies"),
  });

  const checkMutation = useMutation<ReplyCheck, ApiError>({
    mutationFn: () => api.post<ReplyCheck>("/outreach/check-replies"),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["outreach-replies"] });
      queryClient.invalidateQueries({ queryKey: ["outreach-status"] });
      queryClient.invalidateQueries({ queryKey: ["outreach-sequences"] });
      queryClient.invalidateQueries({ queryKey: ["pipeline"] });
    },
  });

  const check = checkMutation.data;
  const canCheck = !!status?.mailbox_connected && !!status?.reply_checking;
  const counts: Record<FilterKey, number> = { needs: replies?.filter(needsYou).length ?? 0, all: replies?.length ?? 0 };
  const visible = replies?.filter((reply) => filter === "all" || needsYou(reply));

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <TopNav active="inbox" />

      <div className="page-narrow pad wrap-sm" style={{ padding: "28px 28px 18px 28px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 16 }}>
        <div>
          <h1 style={{ fontSize: 23, fontWeight: 800, letterSpacing: "-0.02em", margin: "0 0 4px 0" }}>Inbox</h1>
          <div style={{ fontSize: 13, color: "var(--text-faint)" }}>
            Replies to your outreach. A reply stops the follow-ups; answers are only sent when you send them.
          </div>
        </div>
        <button
          type="button"
          onClick={() => checkMutation.mutate()}
          disabled={!canCheck || checkMutation.isPending}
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
          {checkMutation.isPending ? "Checking…" : "Check for replies"}
        </button>
      </div>

      <div className="page-narrow pad" style={{ padding: "0 28px 48px 28px", display: "flex", flexDirection: "column", gap: 12 }}>
        {status && !status.mailbox_connected && (
          <Notice tone="warn">
            No mailbox is connected, so replies can't be read. <Link to="/settings">Connect one in Settings</Link>.
          </Notice>
        )}
        {status && status.mailbox_connected && !status.reply_checking && (
          <Notice tone="warn">
            Your mailbox needs its inbox details before replies can be read. <Link to="/settings">Add them in Settings</Link>.
          </Notice>
        )}

        {checkMutation.isError && (
          <Notice tone="danger">
            <span role="alert">Couldn't check for replies: {checkMutation.error.message}</span>
          </Notice>
        )}
        {check && !check.ok && (
          <Notice tone="danger">
            <span role="alert">Couldn't check for replies: {check.error}</span>
          </Notice>
        )}
        {check && check.ok && (
          <Notice tone="info">
            <span role="status">{check.new === 0 ? "No new replies." : `${check.new} new.`}</span>
          </Notice>
        )}
        {!check && status?.reply_checking && status.reply_check_error && (
          <Notice tone="warn">The last check for replies failed, so follow-ups are on hold: {status.reply_check_error}</Notice>
        )}

        {status?.reply_checking && (
          <div style={{ fontSize: 12.5, color: "var(--text-faint)" }}>
            {status.replies_checked_at ? `Last checked ${when(status.replies_checked_at)}` : "Replies have not been checked yet."}
          </div>
        )}

        {listError && (
          <Notice tone="danger">
            <span role="alert">Couldn't load replies: {listError.message}</span>
          </Notice>
        )}

        {isLoading && <div style={{ fontSize: 13, color: "var(--text-faint)" }}>Loading…</div>}

        {replies && replies.length === 0 && (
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
            <div style={{ fontSize: 14, fontWeight: 700, color: "var(--text)", marginBottom: 6 }}>No replies yet</div>
            <div style={{ fontSize: 13, color: "var(--text-faint)", lineHeight: 1.5 }}>
              When someone answers one of your outreach emails, it shows up here and their follow-ups stop.
            </div>
          </div>
        )}

        {replies && replies.length > 0 && (
          <div role="group" aria-label="Filter replies" style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {(
              [
                { key: "needs", label: "Needs you" },
                { key: "all", label: "All" },
              ] as { key: FilterKey; label: string }[]
            ).map((f) => {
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

        {replies && replies.length > 0 && visible?.length === 0 && (
          <div style={{ fontSize: 13, color: "var(--text-faint)", padding: "8px 2px" }}>Nothing is waiting for you.</div>
        )}

        {visible?.map((reply) => <ReplyCard key={reply.id} reply={reply} aiEnabled={!!status?.reply_ai_enabled} />)}
      </div>
    </div>
  );
}

function ReplyCard({ reply, aiEnabled }: { reply: OutreachReply; aiEnabled: boolean }) {
  const queryClient = useQueryClient();
  const chip = replyChip(reply);
  const base = `/outreach/replies/${reply.id}`;

  const store = (updated: OutreachReply) => {
    queryClient.setQueryData<OutreachReply[]>(["outreach-replies"], (old) => old?.map((r) => (r.id === updated.id ? updated : r)));
    queryClient.invalidateQueries({ queryKey: ["outreach-status"] });
  };

  const handledMutation = useMutation<OutreachReply, ApiError, boolean>({
    mutationFn: (handled) => api.post<OutreachReply>(`${base}/handled`, { handled }),
    onSuccess: store,
  });

  const doneButton = (
    <button type="button" disabled={handledMutation.isPending} onClick={() => handledMutation.mutate(!reply.handled)} style={secondaryButtonStyle}>
      {reply.handled ? "Mark as not done" : "Mark as done"}
    </button>
  );

  return (
    <div
      style={{
        background: "var(--surface)",
        border: "1px solid var(--border)",
        borderRadius: 14,
        boxShadow: "var(--shadow-sm)",
        padding: "16px 20px 18px 20px",
        display: "flex",
        flexDirection: "column",
        gap: 12,
      }}
    >
      <div>
        <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <Link to={`/leads/${reply.lead_id}`} style={{ fontSize: 14.5, fontWeight: 700, color: "var(--text)" }}>
            {reply.org_name}
          </Link>
          {chip && <Chip {...chip} />}
          {reply.handled && reply.kind !== "auto_reply" && <Chip label="Done" tone="neutral" />}
        </div>
        <div style={{ fontSize: 12.5, color: "var(--text-soft)", marginTop: 6, overflowWrap: "anywhere" }}>
          {reply.from_name ? `${reply.from_name} · ` : ""}
          {reply.from_email}
          <span style={{ color: "var(--text-faint)" }}> · {when(reply.received_at)}</span>
        </div>
      </div>

      {reply.summary && <div style={{ ...noteStyle, color: "var(--text)", fontWeight: 600 }}>{reply.summary}</div>}

      {reply.subject && <div style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)", overflowWrap: "anywhere" }}>{reply.subject}</div>}
      <div style={quoteStyle}>{reply.body || "(no text)"}</div>

      {reply.kind === "bounce" && (
        <>
          <div style={noteStyle}>
            This email could not be delivered. The address was added to your do-not-contact list and the outreach was stopped.
          </div>
          <div>{doneButton}</div>
        </>
      )}

      {reply.kind === "auto_reply" && (
        <div style={noteStyle}>An automatic reply, such as an out-of-office message. The next follow-up was pushed back a few days.</div>
      )}

      {reply.kind === "human" && reply.opted_out && reply.answer_status !== "sent" && (
        <>
          <div style={noteStyle}>They asked not to be emailed again, so they were added to your do-not-contact list. Nothing more will be sent.</div>
          <div>{doneButton}</div>
        </>
      )}

      {reply.kind === "human" && (!reply.opted_out || reply.answer_status === "sent") && (
        <Answer reply={reply} aiEnabled={aiEnabled} store={store} doneButton={doneButton} />
      )}

      {handledMutation.isError && (
        <div role="alert" style={errorStyle}>
          {handledMutation.error.message}
        </div>
      )}
    </div>
  );
}

function Answer({
  reply,
  aiEnabled,
  store,
  doneButton,
}: {
  reply: OutreachReply;
  aiEnabled: boolean;
  store: (updated: OutreachReply) => void;
  doneButton: React.ReactNode;
}) {
  const fieldId = useId();
  const base = `/outreach/replies/${reply.id}`;
  const [body, setBody] = useState(reply.answer_body);
  const [saved, setSaved] = useState(false);

  // Take the server's text when it changes underneath (a suggestion arrived).
  useEffect(() => {
    setBody(reply.answer_body);
  }, [reply.answer_body]);

  const changed = body.trim() !== reply.answer_body.trim();

  const saveMutation = useMutation<OutreachReply, ApiError>({
    mutationFn: () => api.patch<OutreachReply>(base, { body }),
    onSuccess: (updated) => {
      store(updated);
      setSaved(true);
    },
  });

  const sendMutation = useMutation<OutreachReply, ApiError>({
    mutationFn: async () => {
      if (changed || reply.answer_status === "failed") await api.patch<OutreachReply>(base, { body });
      return api.post<OutreachReply>(`${base}/send`);
    },
    onSuccess: store,
    // A refused send still changed the answer's status on the server.
    onError: () => api.get<OutreachReply[]>("/outreach/replies").then((all) => all.forEach((r) => r.id === reply.id && store(r)), () => undefined),
  });

  const suggestMutation = useMutation<OutreachReply, ApiError>({
    mutationFn: () => api.post<OutreachReply>(`${base}/suggest`),
    onSuccess: store,
  });

  const resolveMutation = useMutation<OutreachReply, ApiError, "sent" | "not_sent">({
    mutationFn: (outcome) => api.post<OutreachReply>(`${base}/resolve`, { outcome }),
    onSuccess: store,
  });

  const busy = saveMutation.isPending || sendMutation.isPending || suggestMutation.isPending;
  const error = sendMutation.error ?? saveMutation.error ?? suggestMutation.error ?? resolveMutation.error;

  const onSend = () => {
    if (!window.confirm(`Send this answer to ${reply.from_email}?`)) return;
    setSaved(false);
    saveMutation.reset();
    sendMutation.mutate();
  };

  const onSuggest = () => {
    if (body.trim() && !window.confirm("Replace what you have written with a suggested answer?")) return;
    setSaved(false);
    suggestMutation.mutate();
  };

  if (reply.answer_status === "sent") {
    return (
      <div>
        <div style={{ fontSize: 12.5, fontWeight: 700, color: "var(--good)", marginBottom: 6 }}>
          You answered{reply.answer_sent_at ? ` · ${when(reply.answer_sent_at)}` : ""}
        </div>
        <div style={{ ...quoteStyle, background: "var(--surface)", color: "var(--text-soft)" }}>{reply.answer_body}</div>
      </div>
    );
  }

  if (reply.answer_status === "unclear" || reply.answer_status === "sending") {
    return (
      <div style={{ background: "var(--warn-bg)", border: "1px solid var(--warn-border)", borderRadius: 10, padding: "12px 14px" }}>
        <div style={{ fontSize: 13, color: "var(--text)", lineHeight: 1.5 }}>
          {reply.answer_status === "sending"
            ? "Your answer is being sent."
            : "We couldn't confirm whether your answer went out. Check your mailbox's Sent folder."}
        </div>
        {reply.answer_error && <div style={{ ...hintStyle, color: "var(--text-soft)", marginTop: 4, overflowWrap: "anywhere" }}>{reply.answer_error}</div>}
        <div style={{ ...quoteStyle, background: "var(--surface)", color: "var(--text-soft)", marginTop: 10 }}>{reply.answer_body}</div>
        {reply.answer_status === "unclear" && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
            <button type="button" disabled={resolveMutation.isPending} onClick={() => resolveMutation.mutate("sent")} style={secondaryButtonStyle}>
              It was sent
            </button>
            <button type="button" disabled={resolveMutation.isPending} onClick={() => resolveMutation.mutate("not_sent")} style={secondaryButtonStyle}>
              It was not sent
            </button>
          </div>
        )}
        {resolveMutation.isError && (
          <div role="alert" style={{ ...errorStyle, marginTop: 8 }}>
            {resolveMutation.error.message}
          </div>
        )}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      {reply.answer_status === "failed" && reply.answer_error && !sendMutation.isError && (
        <div
          role="alert"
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
          Your answer was not sent: {reply.answer_error}
        </div>
      )}
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <label htmlFor={`${fieldId}-answer`} style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" }}>
          Your answer
        </label>
        <textarea
          id={`${fieldId}-answer`}
          rows={6}
          maxLength={ANSWER_MAX}
          disabled={busy}
          value={body}
          onChange={(e) => {
            setBody(e.target.value);
            setSaved(false);
          }}
          aria-describedby={`${fieldId}-help`}
          style={{ ...inputStyle, resize: "vertical", lineHeight: 1.6 }}
        />
        <div id={`${fieldId}-help`} style={hintStyle}>
          {reply.answer_suggested && !changed
            ? "Suggested by the AI model. Check it before sending."
            : `Sent from your mailbox to ${reply.from_email}, in the same conversation, exactly as written here.`}
        </div>
      </div>
      {reply.answer_blocked && (
        <div role="note" style={{ ...noteStyle, color: "var(--warn-text)", fontWeight: 600 }}>
          Can't be sent right now: {reply.answer_blocked}
        </div>
      )}
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8 }}>
        <button type="button" className="btn-primary" disabled={busy || !body.trim() || !!reply.answer_blocked} onClick={onSend} style={primaryButtonStyle}>
          {sendMutation.isPending ? "Sending…" : "Send answer"}
        </button>
        <button type="button" disabled={busy || !changed} onClick={() => saveMutation.mutate()} style={secondaryButtonStyle}>
          {saveMutation.isPending ? "Saving…" : "Save draft"}
        </button>
        {aiEnabled && (
          <button type="button" disabled={busy} onClick={onSuggest} style={secondaryButtonStyle}>
            {suggestMutation.isPending ? "Writing…" : "Suggest an answer"}
          </button>
        )}
        {doneButton}
        {saved && !changed && (
          <span role="status" style={{ fontSize: 12.5, fontWeight: 700, color: "var(--good)" }}>
            Draft saved
          </span>
        )}
      </div>
      {error && (
        <div role="alert" style={errorStyle}>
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
        overflowWrap: "anywhere",
      }}
    >
      {children}
    </div>
  );
}
