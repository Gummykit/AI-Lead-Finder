import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import type { Mailbox, MailboxInput, OutreachStatus, SenderProfile, SenderProfileInput, Suppression } from "../api/types";
import { inputStyle, primaryButtonStyle } from "../components/formStyles";
import { TopNav } from "../components/TopNav";

const EMPTY_PROFILE: SenderProfileInput = {
  sender_name: "",
  company: "",
  offer: "",
  call_to_action: "",
  postal_address: "",
  signature: "",
};

interface FieldSpec {
  name: keyof SenderProfileInput;
  label: string;
  helper: string;
  multiline: boolean;
  required: boolean;
  // Mirrors the limits in the server's SenderProfileIn schema.
  maxLength: number;
}

const FIELDS: FieldSpec[] = [
  { name: "sender_name", label: "Your name", helper: "The person the emails are from.", multiline: false, required: true, maxLength: 120 },
  { name: "company", label: "Company", helper: "The business you're writing on behalf of.", multiline: false, required: true, maxLength: 160 },
  {
    name: "offer",
    label: "What you offer",
    helper: "What you're offering these organizations, in a sentence or two. The emails are built from this.",
    multiline: true,
    required: true,
    maxLength: 1500,
  },
  {
    name: "call_to_action",
    label: "What you want them to do next",
    helper: "For example: book a 15-minute call, or reply with their wholesale list.",
    multiline: false,
    required: true,
    maxLength: 400,
  },
  {
    name: "postal_address",
    label: "Postal address",
    helper: "Required by US law on commercial email. A PO box is fine.",
    multiline: false,
    required: true,
    maxLength: 400,
  },
  {
    name: "signature",
    label: "Sign-off (optional)",
    helper: 'Leave empty to use "Best," followed by your name and company.',
    multiline: true,
    required: false,
    maxLength: 600,
  },
];

export function Settings() {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<SenderProfileInput>(EMPTY_PROFILE);
  const [dirty, setDirty] = useState(false);

  const { data: status } = useQuery({
    queryKey: ["outreach-status"],
    queryFn: () => api.get<OutreachStatus>("/outreach/status"),
  });

  const {
    data: profile,
    isLoading,
    error: loadError,
  } = useQuery<SenderProfile, ApiError>({
    queryKey: ["sender-profile"],
    queryFn: () => api.get<SenderProfile>("/settings/sender-profile"),
  });

  // Fill the form from the server once, and never over the top of edits.
  useEffect(() => {
    if (profile && !dirty) {
      setForm({
        sender_name: profile.sender_name,
        company: profile.company,
        offer: profile.offer,
        call_to_action: profile.call_to_action,
        postal_address: profile.postal_address,
        signature: profile.signature,
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profile]);

  const saveMutation = useMutation<SenderProfile, ApiError, SenderProfileInput>({
    mutationFn: (payload) => api.put<SenderProfile>("/settings/sender-profile", payload),
    onSuccess: (saved) => {
      setDirty(false);
      queryClient.setQueryData(["sender-profile"], saved);
      queryClient.invalidateQueries({ queryKey: ["outreach-status"] });
    },
  });

  const onChange = (name: keyof SenderProfileInput, value: string) => {
    setForm((f) => ({ ...f, [name]: value }));
    setDirty(true);
    if (saveMutation.isSuccess || saveMutation.isError) saveMutation.reset();
  };

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    saveMutation.mutate(form);
  };

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      <TopNav active="settings" />

      <div className="page-form pad" style={{ padding: "28px 28px 48px 28px" }}>
        <h1 style={{ fontSize: 23, fontWeight: 800, letterSpacing: "-0.02em", margin: "0 0 4px 0" }}>Settings</h1>
        <div style={{ fontSize: 13, color: "var(--text-faint)", marginBottom: 16 }}>
          Your sender details, the mailbox outreach is sent from, and your do-not-contact list.
        </div>

        {status && (
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 8,
              fontSize: 12.5,
              color: "var(--text-soft)",
              marginBottom: 16,
              padding: "6px 12px",
              background: "var(--surface)",
              border: "1px solid var(--border)",
              borderRadius: 20,
            }}
          >
            <div
              style={{
                width: 7,
                height: 7,
                borderRadius: "50%",
                flexShrink: 0,
                background: status.llm_configured ? "var(--good)" : "var(--warn)",
              }}
            />
            {status.llm_configured ? (
              <span>
                AI model: {status.llm_provider} <span className="mono">{status.llm_model}</span>
              </span>
            ) : (
              <span>No AI model key is configured on the server. Drafts can't be written until one is added.</span>
            )}
          </div>
        )}

        <div className="card-pad" style={{ background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 16, padding: 28, boxShadow: "var(--shadow-sm)" }}>
          <div style={{ fontSize: 15, fontWeight: 800, letterSpacing: "-0.01em", color: "var(--text)", marginBottom: 4 }}>Sender details</div>
          <div style={{ fontSize: 12.5, color: "var(--text-faint)", marginBottom: 20, lineHeight: 1.5 }}>
            Every draft is written from these. Fill in all the required fields before preparing outreach.
          </div>

          {loadError ? (
            <div role="alert" style={{ fontSize: 13, color: "var(--danger)" }}>
              Couldn't load your sender details: {loadError.message}
            </div>
          ) : (
            <form onSubmit={onSubmit} style={{ display: "flex", flexDirection: "column", gap: 18 }}>
              {FIELDS.map((field) => {
                const id = `sender-${field.name}`;
                const shared = {
                  id,
                  required: field.required,
                  maxLength: field.maxLength,
                  disabled: isLoading,
                  value: form[field.name],
                  "aria-describedby": `${id}-help`,
                };
                return (
                  <div key={field.name} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    <label htmlFor={id} style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" }}>
                      {field.label}
                    </label>
                    {field.multiline ? (
                      <textarea
                        {...shared}
                        rows={3}
                        onChange={(e) => onChange(field.name, e.target.value)}
                        style={{ ...inputStyle, resize: "vertical", lineHeight: 1.5 }}
                      />
                    ) : (
                      <input {...shared} onChange={(e) => onChange(field.name, e.target.value)} style={inputStyle} />
                    )}
                    <div id={`${id}-help`} style={{ fontSize: 12, color: "var(--text-faint)", lineHeight: 1.45 }}>
                      {field.helper}
                    </div>
                  </div>
                );
              })}

              <div style={{ display: "flex", alignItems: "center", gap: 14, paddingTop: 18, borderTop: "1px solid var(--border)" }}>
                <button
                  type="submit"
                  disabled={isLoading || saveMutation.isPending}
                  className="btn-primary"
                  style={{
                    ...primaryButtonStyle,
                    marginTop: 0,
                    width: "auto",
                    padding: "11px 26px",
                  }}
                >
                  {saveMutation.isPending ? "Saving…" : "Save"}
                </button>
                <div role="status" aria-live="polite" style={{ fontSize: 13 }}>
                  {saveMutation.isSuccess && <span style={{ color: "var(--good)", fontWeight: 700 }}>✓ Saved</span>}
                  {saveMutation.isError && (
                    <span style={{ color: "var(--danger)" }}>Couldn't save: {saveMutation.error.message}</span>
                  )}
                </div>
              </div>
            </form>
          )}
        </div>

        <MailboxCard />
        <SuppressionsCard />
      </div>
    </div>
  );
}

const cardStyle: React.CSSProperties = {
  background: "var(--surface)",
  border: "1px solid var(--border)",
  borderRadius: 16,
  padding: 28,
  boxShadow: "var(--shadow-sm)",
  marginTop: 20,
  minWidth: 0,
};
const cardTitleStyle: React.CSSProperties = { fontSize: 15, fontWeight: 800, letterSpacing: "-0.01em", color: "var(--text)" };
const cardIntroStyle: React.CSSProperties = { fontSize: 12.5, color: "var(--text-faint)", margin: "4px 0 20px 0", lineHeight: 1.5 };
const labelStyle: React.CSSProperties = { fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)" };
const helperStyle: React.CSSProperties = { fontSize: 12, color: "var(--text-faint)", lineHeight: 1.45 };
const fieldStyle: React.CSSProperties = { display: "flex", flexDirection: "column", gap: 6, minWidth: 0 };
const secondaryButtonStyle: React.CSSProperties = {
  padding: "10px 16px",
  border: "1px solid var(--border-strong)",
  borderRadius: 9,
  background: "var(--surface)",
  color: "var(--text)",
  fontSize: 13.5,
  fontWeight: 700,
  cursor: "pointer",
};

type Provider = "gmail" | "outlook" | "other";

// Outlook is not here: Microsoft no longer accepts app passwords, so an
// Outlook mailbox is connected by signing in with Microsoft instead.
const PROVIDERS: Record<"gmail", { host: string; port: number; imap: string }> = {
  gmail: { host: "smtp.gmail.com", port: 465, imap: "imap.gmail.com" },
};

const TIME_ZONES = [
  "America/New_York",
  "America/Chicago",
  "America/Denver",
  "America/Los_Angeles",
  "America/Anchorage",
  "Pacific/Honolulu",
  "Europe/London",
  "Europe/Berlin",
  "Asia/Dubai",
  "Asia/Kolkata",
  "Asia/Singapore",
  "Australia/Sydney",
];

interface MailboxForm {
  provider: Provider;
  email: string;
  host: string;
  port: number;
  username: string;
  password: string;
  dailyLimit: string;
  timezone: string;
  imapHost: string;
}

const EMPTY_MAILBOX: MailboxForm = {
  provider: "gmail",
  email: "",
  host: "",
  imapHost: "",
  port: 465,
  username: "",
  password: "",
  dailyLimit: "10",
  timezone: "America/New_York",
};

function providerOf(mailbox: Mailbox): Provider {
  if (mailbox.provider === "microsoft") return "outlook";
  if (!mailbox.smtp_host) return "gmail";
  if (mailbox.smtp_host === PROVIDERS.gmail.host) return "gmail";
  return "other";
}

function formFromMailbox(mailbox: Mailbox): MailboxForm {
  const provider = providerOf(mailbox);
  return {
    provider,
    email: mailbox.email,
    host: provider === "other" ? mailbox.smtp_host : "",
    imapHost: provider === "other" ? mailbox.imap_host : "",
    port: provider === "other" && mailbox.smtp_port === 587 ? 587 : 465,
    // The server fills in the email address when no username was given.
    username: provider === "other" && mailbox.smtp_username !== mailbox.email ? mailbox.smtp_username : "",
    password: "",
    dailyLimit: String(mailbox.daily_limit),
    timezone: mailbox.timezone,
  };
}

/** The mailbox outreach is sent from. Saving signs in to it once on the
 * server, so a wrong password shows up here rather than at send time. */
function MailboxCard() {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<MailboxForm>(EMPTY_MAILBOX);
  const [dirty, setDirty] = useState(false);
  // Set when the browser comes back from signing in with Microsoft.
  const [signIn, setSignIn] = useState<{ ok: boolean; message: string } | null>(null);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const failed = params.get("mailbox_error");
    if (params.get("mailbox") === "connected") setSignIn({ ok: true, message: "Mailbox connected with Microsoft." });
    else if (failed) setSignIn({ ok: false, message: failed });
    else return;
    // Drop the result from the address so a reload doesn't show it again.
    window.history.replaceState(null, "", window.location.pathname);
  }, []);

  const {
    data: mailbox,
    isLoading,
    error: loadError,
  } = useQuery<Mailbox, ApiError>({
    queryKey: ["mailbox"],
    queryFn: () => api.get<Mailbox>("/settings/mailbox"),
  });

  // Fill the form from the server, but never over the top of edits.
  useEffect(() => {
    if (mailbox && !dirty) setForm(formFromMailbox(mailbox));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mailbox]);

  const refreshOutreach = () => {
    queryClient.invalidateQueries({ queryKey: ["outreach-status"] });
    queryClient.invalidateQueries({ queryKey: ["outreach-sequences"] });
  };

  const saveMutation = useMutation<Mailbox, ApiError, MailboxInput>({
    mutationFn: (payload) => api.put<Mailbox>("/settings/mailbox", payload),
    onSuccess: (saved) => {
      setDirty(false);
      setForm(formFromMailbox(saved));
      queryClient.setQueryData(["mailbox"], saved);
      refreshOutreach();
    },
  });

  const testMutation = useMutation<void, ApiError>({
    mutationFn: () => api.post<void>("/settings/mailbox/test"),
  });

  const disconnectMutation = useMutation<void, ApiError>({
    mutationFn: () => api.delete("/settings/mailbox"),
    onSuccess: () => {
      setDirty(false);
      setForm(EMPTY_MAILBOX);
      saveMutation.reset();
      testMutation.reset();
      refreshOutreach();
      return queryClient.invalidateQueries({ queryKey: ["mailbox"] });
    },
  });

  const microsoftMutation = useMutation<{ url: string }, ApiError>({
    mutationFn: () => api.post<{ url: string }>("/settings/mailbox/microsoft/start", { return_to: window.location.origin }),
    // Off to Microsoft; it sends the browser back here when done.
    onSuccess: ({ url }) => window.location.assign(url),
  });

  const connected = !!mailbox?.connected;
  const busy = isLoading || saveMutation.isPending || disconnectMutation.isPending || microsoftMutation.isPending || microsoftMutation.isSuccess;
  const isOutlook = form.provider === "outlook";
  const viaMicrosoft = connected && mailbox?.provider === "microsoft";

  const change = (patch: Partial<MailboxForm>) => {
    setForm((f) => ({ ...f, ...patch }));
    setDirty(true);
    if (saveMutation.isSuccess || saveMutation.isError) saveMutation.reset();
    if (testMutation.isSuccess || testMutation.isError) testMutation.reset();
  };

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    testMutation.reset();
    if (isOutlook) {
      // Signed in with Microsoft: only the limit and time zone can change here.
      if (!viaMicrosoft || !mailbox) return;
      saveMutation.mutate({
        email: mailbox.email,
        smtp_host: mailbox.smtp_host,
        smtp_port: mailbox.smtp_port,
        smtp_username: "",
        password: "",
        daily_limit: Number(form.dailyLimit),
        timezone: form.timezone,
        imap_host: mailbox.imap_host,
        paused: mailbox.paused,
      });
      return;
    }
    const preset = form.provider === "gmail" ? PROVIDERS.gmail : null;
    saveMutation.mutate({
      email: form.email.trim(),
      smtp_host: preset ? preset.host : form.host.trim(),
      smtp_port: preset ? preset.port : form.port,
      smtp_username: preset ? "" : form.username.trim(),
      password: form.password,
      daily_limit: Number(form.dailyLimit),
      timezone: form.timezone,
      imap_host: preset ? preset.imap : form.imapHost.trim(),
      // Saving the form must not switch a pause on or off.
      paused: mailbox?.paused ?? false,
    });
  };

  const onDisconnect = () => {
    if (!window.confirm("Disconnect this mailbox? Approved emails will wait until a mailbox is connected again.")) return;
    disconnectMutation.mutate();
  };

  const zones = TIME_ZONES.includes(form.timezone) ? TIME_ZONES : [form.timezone, ...TIME_ZONES];

  return (
    <div className="card-pad" style={cardStyle}>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
        <div style={cardTitleStyle}>Mailbox</div>
        {mailbox && (
          <div style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 12.5, fontWeight: 700, color: connected ? "var(--good)" : "var(--warn-text)" }}>
            <div aria-hidden="true" style={{ width: 7, height: 7, borderRadius: "50%", flexShrink: 0, background: connected ? "var(--good)" : "var(--warn)" }} />
            {connected ? "Connected" : "Not connected"}
          </div>
        )}
      </div>
      <div style={cardIntroStyle}>
        Outreach is sent from your own mailbox. Gmail and most others use an app password, not your normal password; Outlook signs in with
        Microsoft.
      </div>

      {loadError ? (
        <div role="alert" style={{ fontSize: 13, color: "var(--danger)" }}>
          Couldn't load your mailbox: {loadError.message}
        </div>
      ) : (
        <form onSubmit={onSubmit} style={{ display: "flex", flexDirection: "column", gap: 18 }}>
          {signIn && (
            <div
              role={signIn.ok ? "status" : "alert"}
              style={{
                background: signIn.ok ? "var(--good-soft, var(--surface-2))" : "var(--danger-soft)",
                border: `1px solid ${signIn.ok ? "var(--border)" : "var(--danger-border)"}`,
                borderRadius: 10,
                padding: "10px 14px",
                fontSize: 13,
                lineHeight: 1.5,
                color: "var(--text)",
                overflowWrap: "anywhere",
              }}
            >
              {signIn.ok ? `✓ ${signIn.message}` : `Microsoft sign-in didn't finish: ${signIn.message}`}
            </div>
          )}

          {mailbox?.last_error && (
            <div
              role="alert"
              style={{
                background: "var(--danger-soft)",
                border: "1px solid var(--danger-border)",
                borderRadius: 10,
                padding: "10px 14px",
                fontSize: 13,
                lineHeight: 1.5,
                color: "var(--text)",
                overflowWrap: "anywhere",
              }}
            >
              The last attempt to use this mailbox failed: {mailbox.last_error}
            </div>
          )}

          {mailbox?.reply_check_error && (
            <div
              role="alert"
              style={{
                background: "var(--warn-bg)",
                border: "1px solid var(--warn-border)",
                borderRadius: 10,
                padding: "10px 14px",
                fontSize: 13,
                lineHeight: 1.5,
                color: "var(--text)",
                overflowWrap: "anywhere",
              }}
            >
              Replies couldn't be checked, so follow-ups are on hold: {mailbox.reply_check_error}
            </div>
          )}

          <div style={fieldStyle}>
            <label htmlFor="mailbox-provider" style={labelStyle}>
              Email provider
            </label>
            <select
              id="mailbox-provider"
              disabled={busy}
              value={form.provider}
              onChange={(e) => change({ provider: e.target.value as Provider })}
              aria-describedby={form.provider === "gmail" ? "mailbox-provider-help" : undefined}
              style={inputStyle}
            >
              <option value="gmail">Gmail</option>
              <option value="outlook">Outlook / Hotmail (Microsoft sign-in)</option>
              <option value="other">Other</option>
            </select>
            {form.provider === "gmail" && (
              <div id="mailbox-provider-help" style={helperStyle}>
                In your Google account, turn on 2-Step Verification, then create an app password under Security → App passwords.
              </div>
            )}
          </div>

          {form.provider === "other" && (
            <>
              <div className="stack-sm" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) 140px", gap: 16 }}>
                <div style={fieldStyle}>
                  <label htmlFor="mailbox-host" style={labelStyle}>
                    Outgoing mail server
                  </label>
                  <input
                    id="mailbox-host"
                    required
                    maxLength={253}
                    disabled={busy}
                    placeholder="smtp.example.com"
                    autoCapitalize="none"
                    spellCheck={false}
                    value={form.host}
                    onChange={(e) => change({ host: e.target.value })}
                    style={inputStyle}
                  />
                </div>
                <div style={fieldStyle}>
                  <label htmlFor="mailbox-port" style={labelStyle}>
                    Port
                  </label>
                  <select
                    id="mailbox-port"
                    disabled={busy}
                    value={form.port}
                    onChange={(e) => change({ port: Number(e.target.value) })}
                    style={inputStyle}
                  >
                    <option value={465}>465</option>
                    <option value={587}>587</option>
                  </select>
                </div>
              </div>
              <div style={fieldStyle}>
                <label htmlFor="mailbox-username" style={labelStyle}>
                  Username (optional)
                </label>
                <input
                  id="mailbox-username"
                  maxLength={254}
                  disabled={busy}
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={form.username}
                  onChange={(e) => change({ username: e.target.value })}
                  aria-describedby="mailbox-username-help"
                  style={inputStyle}
                />
                <div id="mailbox-username-help" style={helperStyle}>
                  Leave empty if you sign in with your email address.
                </div>
              </div>
            </>
          )}

          {isOutlook && (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <div style={{ fontSize: 13.5, lineHeight: 1.55, color: "var(--text)" }}>
                {viaMicrosoft && mailbox ? (
                  <>
                    Signed in with Microsoft as <strong style={{ overflowWrap: "anywhere" }}>{mailbox.email}</strong>.
                  </>
                ) : (
                  "Microsoft no longer accepts app passwords. Sign in with Microsoft and allow this app to send email and read replies for you."
                )}
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10 }}>
                <button
                  type="button"
                  disabled={busy || !mailbox?.microsoft_available}
                  onClick={() => {
                    setSignIn(null);
                    microsoftMutation.mutate();
                  }}
                  className={viaMicrosoft ? undefined : "btn-primary"}
                  style={viaMicrosoft ? secondaryButtonStyle : { ...primaryButtonStyle, marginTop: 0, width: "auto", padding: "11px 26px" }}
                >
                  {microsoftMutation.isPending || microsoftMutation.isSuccess
                    ? "Opening Microsoft…"
                    : viaMicrosoft
                      ? "Sign in again"
                      : "Connect with Microsoft"}
                </button>
              </div>
              {mailbox && !mailbox.microsoft_available && (
                <div style={helperStyle}>Microsoft sign-in isn't set up on the server yet. The person who runs it has to add the Microsoft app details first.</div>
              )}
              <div style={helperStyle}>
                The app can send email and read your inbox to spot replies. It never changes, moves or deletes anything in your inbox.
              </div>
              {microsoftMutation.isError && (
                <div role="alert" style={{ fontSize: 13, color: "var(--danger)", lineHeight: 1.5, overflowWrap: "anywhere" }}>
                  {microsoftMutation.error.message}
                </div>
              )}
            </div>
          )}

          {!isOutlook && (
          <>
          <div style={fieldStyle}>
            <label htmlFor="mailbox-imap" style={labelStyle}>
              Inbox server (IMAP)
            </label>
            <input
              id="mailbox-imap"
              maxLength={253}
              disabled={busy}
              readOnly={form.provider !== "other"}
              placeholder="imap.example.com"
              autoCapitalize="none"
              spellCheck={false}
              value={form.provider === "other" ? form.imapHost : PROVIDERS.gmail.imap}
              onChange={(e) => change({ imapHost: e.target.value })}
              aria-describedby="mailbox-imap-help"
              style={form.provider === "other" ? inputStyle : { ...inputStyle, color: "var(--text-soft)" }}
            />
            <div id="mailbox-imap-help" style={helperStyle}>
              Used to see replies, so follow-ups stop when someone answers. Read-only: nothing in your inbox is changed.
            </div>
          </div>

          <div style={fieldStyle}>
            <label htmlFor="mailbox-email" style={labelStyle}>
              Email address
            </label>
            <input
              id="mailbox-email"
              type="email"
              required
              maxLength={254}
              disabled={busy}
              autoComplete="email"
              value={form.email}
              onChange={(e) => change({ email: e.target.value })}
              style={inputStyle}
            />
          </div>

          <div style={fieldStyle}>
            <label htmlFor="mailbox-password" style={labelStyle}>
              App password
            </label>
            <input
              id="mailbox-password"
              type="password"
              required={!connected}
              maxLength={400}
              disabled={busy}
              autoComplete="new-password"
              placeholder={connected ? "Leave empty to keep the current password" : undefined}
              value={form.password}
              onChange={(e) => change({ password: e.target.value })}
              style={inputStyle}
            />
          </div>
          </>
          )}

          {(!isOutlook || viaMicrosoft) && (
          <div className="stack-sm" style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
            <div style={fieldStyle}>
              <label htmlFor="mailbox-limit" style={labelStyle}>
                Daily limit
              </label>
              <input
                id="mailbox-limit"
                type="number"
                required
                min={1}
                max={50}
                step={1}
                disabled={busy}
                value={form.dailyLimit}
                onChange={(e) => change({ dailyLimit: e.target.value })}
                aria-describedby="mailbox-limit-help"
                style={inputStyle}
              />
              <div id="mailbox-limit-help" style={helperStyle}>
                Start low. 10 a day is a sensible first limit.
              </div>
            </div>
            <div style={fieldStyle}>
              <label htmlFor="mailbox-timezone" style={labelStyle}>
                Time zone
              </label>
              <select
                id="mailbox-timezone"
                disabled={busy}
                value={form.timezone}
                onChange={(e) => change({ timezone: e.target.value })}
                aria-describedby="mailbox-timezone-help"
                style={inputStyle}
              >
                {zones.map((zone) => (
                  <option key={zone} value={zone}>
                    {zone.replace(/_/g, " ")}
                  </option>
                ))}
              </select>
              <div id="mailbox-timezone-help" style={helperStyle}>
                Emails go out on weekdays between 9am and 5pm in this time zone.
              </div>
            </div>
          </div>
          )}

          {(!isOutlook || viaMicrosoft || mailbox?.email) && (
          <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 10, paddingTop: 18, borderTop: "1px solid var(--border)" }}>
            {(!isOutlook || viaMicrosoft) && (
              <button
                type="submit"
                disabled={busy}
                className="btn-primary"
                style={{ ...primaryButtonStyle, marginTop: 0, width: "auto", padding: "11px 26px" }}
              >
                {saveMutation.isPending ? "Checking…" : connected ? "Save" : "Connect mailbox"}
              </button>
            )}
            {connected && (
              <button type="button" disabled={busy || testMutation.isPending} onClick={() => testMutation.mutate()} style={secondaryButtonStyle}>
                {testMutation.isPending ? "Sending…" : "Send test email"}
              </button>
            )}
            {mailbox?.email && (
              <button type="button" disabled={busy} onClick={onDisconnect} style={{ ...secondaryButtonStyle, color: "var(--danger)" }}>
                {disconnectMutation.isPending ? "Disconnecting…" : "Disconnect"}
              </button>
            )}
          </div>
          )}

          <div role="status" aria-live="polite" style={{ fontSize: 13, lineHeight: 1.5, overflowWrap: "anywhere" }}>
            {saveMutation.isSuccess && (
              <span style={{ color: "var(--good)", fontWeight: 700 }}>{viaMicrosoft ? "✓ Saved" : "✓ Mailbox connected"}</span>
            )}
            {testMutation.isSuccess && mailbox && (
              <span style={{ color: "var(--good)", fontWeight: 700 }}>Test email sent to {mailbox.email}</span>
            )}
          </div>
          {saveMutation.isError && (
            <div role="alert" style={{ fontSize: 13, color: "var(--danger)", lineHeight: 1.5, overflowWrap: "anywhere" }}>
              {saveMutation.error.message}
            </div>
          )}
          {testMutation.isError && (
            <div role="alert" style={{ fontSize: 13, color: "var(--danger)", lineHeight: 1.5, overflowWrap: "anywhere" }}>
              Couldn't send the test email: {testMutation.error.message}
            </div>
          )}
          {disconnectMutation.isError && (
            <div role="alert" style={{ fontSize: 13, color: "var(--danger)", lineHeight: 1.5 }}>
              Couldn't disconnect: {disconnectMutation.error.message}
            </div>
          )}
        </form>
      )}
    </div>
  );
}

const SUPPRESSION_REASONS: Record<Suppression["reason"], string> = {
  manual: "Added by you",
  unsubscribe: "Unsubscribed",
  bounce: "Bounced",
};

/** Addresses and domains that are never emailed. */
function SuppressionsCard() {
  const queryClient = useQueryClient();
  const [value, setValue] = useState("");

  const {
    data: entries,
    isLoading,
    error: loadError,
  } = useQuery<Suppression[], ApiError>({
    queryKey: ["suppressions"],
    queryFn: () => api.get<Suppression[]>("/outreach/suppressions"),
  });

  const refresh = () => {
    // Blocking or unblocking an address changes what is waiting to send.
    queryClient.invalidateQueries({ queryKey: ["outreach-sequences"] });
    return queryClient.invalidateQueries({ queryKey: ["suppressions"] });
  };

  const addMutation = useMutation<Suppression, ApiError, string>({
    mutationFn: (entry) => api.post<Suppression>("/outreach/suppressions", { value: entry }),
    onSuccess: () => {
      setValue("");
      return refresh();
    },
  });

  const removeMutation = useMutation<void, ApiError, string>({
    mutationFn: (id) => api.delete(`/outreach/suppressions/${id}`),
    onSuccess: refresh,
  });

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    removeMutation.reset();
    addMutation.mutate(value.trim());
  };

  return (
    <div className="card-pad" style={cardStyle}>
      <div style={cardTitleStyle}>Do-not-contact list</div>
      <div style={cardIntroStyle}>Addresses and domains here are never emailed. People who unsubscribe are added automatically.</div>

      <form onSubmit={onSubmit} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <label htmlFor="suppression-value" style={labelStyle}>
          Email address or domain
        </label>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
          <input
            id="suppression-value"
            required
            minLength={3}
            maxLength={254}
            placeholder="name@example.com or example.com"
            autoCapitalize="none"
            spellCheck={false}
            value={value}
            onChange={(e) => {
              setValue(e.target.value);
              if (addMutation.isError) addMutation.reset();
            }}
            style={{ ...inputStyle, flex: "1 1 200px", width: "auto", minWidth: 0 }}
          />
          <button
            type="submit"
            disabled={addMutation.isPending || !value.trim()}
            className="btn-primary"
            style={{ ...primaryButtonStyle, marginTop: 0, width: "auto", padding: "10px 22px", fontSize: 13.5 }}
          >
            {addMutation.isPending ? "Adding…" : "Add"}
          </button>
        </div>
        {addMutation.isError && (
          <div role="alert" style={{ fontSize: 13, color: "var(--danger)", lineHeight: 1.5 }}>
            {addMutation.error.message}
          </div>
        )}
      </form>

      <div style={{ marginTop: 18, paddingTop: 18, borderTop: "1px solid var(--border)" }}>
        {loadError && (
          <div role="alert" style={{ fontSize: 13, color: "var(--danger)" }}>
            Couldn't load the list: {loadError.message}
          </div>
        )}
        {isLoading && <div style={{ fontSize: 13, color: "var(--text-faint)" }}>Loading…</div>}
        {entries && entries.length === 0 && <div style={{ fontSize: 13, color: "var(--text-faint)" }}>Nobody is on the list yet.</div>}
        {removeMutation.isError && (
          <div role="alert" style={{ fontSize: 13, color: "var(--danger)", lineHeight: 1.5, marginBottom: 10 }}>
            Couldn't remove: {removeMutation.error.message}
          </div>
        )}
        {entries && entries.length > 0 && (
          <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column" }}>
            {entries.map((entry, i) => (
              <li
                key={entry.id}
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  gap: "6px 12px",
                  padding: "10px 0",
                  borderTop: i === 0 ? "none" : "1px solid var(--border)",
                }}
              >
                <div style={{ flex: "1 1 180px", minWidth: 0 }}>
                  <div style={{ fontSize: 13.5, fontWeight: 600, color: "var(--text)", overflowWrap: "anywhere" }}>{entry.value}</div>
                  <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 8, marginTop: 4 }}>
                    <span
                      style={{
                        fontSize: 11,
                        fontWeight: 700,
                        padding: "2px 8px",
                        borderRadius: 10,
                        whiteSpace: "nowrap",
                        color: entry.reason === "manual" ? "var(--text-soft)" : "var(--warn-text)",
                        background: entry.reason === "manual" ? "var(--surface-sunken)" : "var(--warn-soft)",
                      }}
                    >
                      {SUPPRESSION_REASONS[entry.reason] ?? entry.reason}
                    </span>
                    <span style={{ fontSize: 12, color: "var(--text-faint)" }}>{new Date(entry.created_at).toLocaleDateString()}</span>
                  </div>
                </div>
                {entry.reason === "manual" && (
                  <button
                    type="button"
                    disabled={removeMutation.isPending}
                    onClick={() => removeMutation.mutate(entry.id)}
                    aria-label={`Remove ${entry.value}`}
                    style={{ ...secondaryButtonStyle, padding: "6px 12px", fontSize: 12.5 }}
                  >
                    Remove
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
