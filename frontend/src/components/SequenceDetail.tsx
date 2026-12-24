import type { OutreachContact, OutreachSequence, OutreachStep, SequenceStatus } from "../api/types";

export const SEQUENCE_STATUS_LABELS: Record<SequenceStatus, string> = {
  preparing: "Preparing…",
  ready: "Ready to review",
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

/** True while the server is still working on this sequence. */
export function isSequenceRunning(sequence: OutreachSequence): boolean {
  return sequence.status === "preparing" && Date.now() - new Date(sequence.updated_at).getTime() < STALE_AFTER_MS;
}

export function primaryContact(sequence: OutreachSequence): OutreachContact | undefined {
  return sequence.contacts.find((c) => c.is_primary);
}

export function contactKindLabel(kind: OutreachContact["kind"]): string {
  return kind === "personal" ? "Personal address" : "Shared inbox";
}

const BADGE_COLORS: Record<SequenceStatus, { color: string; background: string }> = {
  preparing: { color: "var(--accent-strong)", background: "var(--accent-soft)" },
  ready: { color: "var(--good)", background: "var(--good-soft)" },
  no_contact: { color: "var(--text-soft)", background: "var(--surface-sunken)" },
  needs_info: { color: "var(--warn-text)", background: "var(--warn-soft)" },
  duplicate: { color: "var(--text-soft)", background: "var(--surface-sunken)" },
  failed: { color: "var(--danger)", background: "var(--danger-soft)" },
};

export function SequenceStatusBadge({ status }: { status: SequenceStatus }) {
  return (
    <span
      style={{
        ...BADGE_COLORS[status],
        flexShrink: 0,
        fontSize: 11.5,
        fontWeight: 700,
        padding: "3px 9px",
        borderRadius: 10,
        whiteSpace: "nowrap",
      }}
    >
      {SEQUENCE_STATUS_LABELS[status]}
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

/** Everything found and written for one lead: the contact and where it was
 * published, the pages read, problems with the drafts, and the three emails. */
export function SequenceDetail({ sequence }: { sequence: OutreachSequence }) {
  const primary = primaryContact(sequence);
  const others = sequence.contacts.filter((c) => c !== primary);
  const running = isSequenceRunning(sequence);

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
          <Label>Email drafts</Label>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {sequence.messages.map((message) => (
              // The first email is open; follow-ups stay folded until asked for.
              <details key={message.step} className="draft" open={message.step === 1}>
                <summary>
                  <span
                    style={{
                      flexShrink: 0,
                      fontSize: 11,
                      fontWeight: 700,
                      color: "var(--accent-strong)",
                      background: "var(--accent-soft)",
                      padding: "3px 8px",
                      borderRadius: 10,
                      whiteSpace: "nowrap",
                    }}
                  >
                    {STEP_LABELS[message.step] ?? `Email ${message.step}`}
                  </span>
                  <span style={{ flex: 1, minWidth: 0, fontSize: 13.5, fontWeight: 700, color: "var(--text)", overflowWrap: "anywhere" }}>
                    {message.subject}
                  </span>
                  <svg className="chevron" width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                    <path d="M6 9l6 6 6-6" stroke="var(--text-faint)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </summary>
                <div
                  style={{
                    padding: "14px 16px",
                    background: "var(--surface)",
                    borderRadius: "0 0 10px 10px",
                    fontSize: 13.5,
                    lineHeight: 1.65,
                    color: "var(--text-soft)",
                    whiteSpace: "pre-wrap",
                    overflowWrap: "anywhere",
                  }}
                >
                  {message.full_text}
                </div>
              </details>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
