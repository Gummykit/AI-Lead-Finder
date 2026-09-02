import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../api/client";
import type { BulkOutreachPreview, BulkOutreachSendResult } from "../api/types";

export function BulkSendModal({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();

  const {
    data: preview,
    isLoading,
    isError: previewIsError,
  } = useQuery<BulkOutreachPreview, ApiError>({
    queryKey: ["bulk-outreach-preview"],
    queryFn: () => api.post<BulkOutreachPreview>("/crm/pipeline/outreach/preview"),
  });

  const sendMutation = useMutation<BulkOutreachSendResult, ApiError, string[]>({
    mutationFn: (draftIds) =>
      api.post<BulkOutreachSendResult>("/crm/pipeline/outreach/send", { draft_ids: draftIds }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["pipeline"] });
    },
  });

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        background: "oklch(0 0 0 / 0.4)",
        zIndex: 50,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 24,
      }}
    >
      <div
        style={{
          background: "var(--surface)",
          borderRadius: 14,
          maxWidth: 640,
          width: "90%",
          maxHeight: "85vh",
          display: "flex",
          flexDirection: "column",
          boxShadow: "var(--shadow-md)",
          overflow: "hidden",
        }}
      >
        {isLoading && (
          <div style={{ padding: 48, textAlign: "center", color: "var(--text-soft)", fontSize: 14 }}>
            Preparing recipient list…
          </div>
        )}

        {previewIsError && (
          <ErrorState message="Couldn't load the recipient list. Please try again." onClose={onClose} />
        )}

        {preview && !sendMutation.isSuccess && !sendMutation.isError && (
          <ReviewScreen preview={preview} sendMutation={sendMutation} onClose={onClose} />
        )}

        {sendMutation.isSuccess && <ResultScreen result={sendMutation.data} onClose={onClose} />}

        {sendMutation.isError && (
          <ErrorState message={sendMutation.error.message || "Sending failed. Please try again."} onClose={onClose} />
        )}
      </div>
    </div>
  );
}

function ErrorState({ message, onClose }: { message: string; onClose: () => void }) {
  return (
    <div style={{ padding: 32, textAlign: "center" }}>
      <div style={{ fontSize: 14, color: "var(--warn)", marginBottom: 20 }}>{message}</div>
      <button onClick={onClose} style={closeButtonStyle}>
        Close
      </button>
    </div>
  );
}

function ReviewScreen({
  preview,
  sendMutation,
  onClose,
}: {
  preview: BulkOutreachPreview;
  sendMutation: ReturnType<typeof useMutation<BulkOutreachSendResult, ApiError, string[]>>;
  onClose: () => void;
}) {
  const count = preview.recipients.length;

  return (
    <>
      <div
        style={{
          padding: "20px 24px",
          borderBottom: "1px solid var(--border)",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
        }}
      >
        <div>
          <div style={{ fontSize: 17, fontWeight: 800, letterSpacing: "-0.01em" }}>Send Bulk Emails</div>
          <div style={{ fontSize: 12.5, color: "var(--text-faint)", marginTop: 2 }}>
            {count} recipient{count === 1 ? "" : "s"}
          </div>
        </div>
        <div onClick={onClose} style={{ fontSize: 13, color: "var(--text-faint)", cursor: "pointer", fontWeight: 600 }}>
          Cancel
        </div>
      </div>

      <div style={{ overflowY: "auto", flex: 1, padding: "16px 24px" }}>
        <div
          style={{
            background: "var(--warn-soft)",
            border: "1px solid var(--accent-border)",
            borderRadius: 10,
            padding: "12px 14px",
            fontSize: 12.5,
            lineHeight: 1.55,
            color: "var(--text)",
            marginBottom: 16,
          }}
        >
          Sending from <span className="mono">{preview.from_address}</span> (Resend's shared test address). Resend
          will only actually deliver to your own Resend account's email address — every other recipient below will
          receive a 200 OK from the API but will <strong>not</strong> get a real email yet. This is expected while
          verifying the flow; switch to a verified sending domain before contacting real businesses.
        </div>

        {preview.skipped.length > 0 && (
          <div
            style={{
              background: "var(--surface-sunken)",
              borderRadius: 10,
              padding: "12px 14px",
              marginBottom: 16,
            }}
          >
            <div style={{ fontSize: 12.5, fontWeight: 700, color: "var(--text-soft)", marginBottom: 6 }}>
              {preview.skipped.length} lead{preview.skipped.length === 1 ? "" : "s"} skipped — no email on file
            </div>
            <div style={{ fontSize: 12, color: "var(--text-faint)", lineHeight: 1.6 }}>
              {preview.skipped.map((s) => s.org_name).join(", ")}
            </div>
          </div>
        )}

        {count === 0 ? (
          <div style={{ fontSize: 13.5, color: "var(--text-faint)", textAlign: "center", padding: "24px 0" }}>
            No leads with an email on file to send to.
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            {preview.recipients.map((r) => (
              <div
                key={r.draft_id}
                style={{ border: "1px solid var(--border)", borderRadius: 10, padding: "12px 14px" }}
              >
                <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginBottom: 6 }}>
                  <div style={{ fontSize: 13.5, fontWeight: 700, color: "var(--text)" }}>{r.org_name}</div>
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--text-faint)" }}>
                    {r.business_email}
                  </div>
                </div>
                <div
                  style={{
                    fontSize: 12.5,
                    lineHeight: 1.6,
                    color: "var(--text-soft)",
                    whiteSpace: "pre-wrap",
                    background: "var(--surface-sunken)",
                    borderRadius: 8,
                    padding: "10px 12px",
                  }}
                >
                  {r.draft_text}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div
        style={{
          padding: "16px 24px",
          borderTop: "1px solid var(--border)",
          display: "flex",
          alignItems: "center",
          justifyContent: "flex-end",
          gap: 12,
        }}
      >
        <button
          onClick={() => sendMutation.mutate(preview.recipients.map((r) => r.draft_id))}
          disabled={sendMutation.isPending || count === 0}
          style={{
            padding: "13px 22px",
            border: "none",
            borderRadius: 9,
            background: "var(--warn)",
            color: "white",
            fontSize: 14.5,
            fontWeight: 800,
            cursor: sendMutation.isPending || count === 0 ? "not-allowed" : "pointer",
            opacity: sendMutation.isPending || count === 0 ? 0.6 : 1,
            boxShadow: "var(--shadow-md)",
          }}
        >
          {sendMutation.isPending ? "Sending…" : `Send ${count} email${count === 1 ? "" : "s"}`}
        </button>
      </div>
    </>
  );
}

function ResultScreen({ result, onClose }: { result: BulkOutreachSendResult; onClose: () => void }) {
  return (
    <>
      <div style={{ padding: "20px 24px", borderBottom: "1px solid var(--border)" }}>
        <div style={{ fontSize: 17, fontWeight: 800, letterSpacing: "-0.01em" }}>Send Bulk Emails</div>
        <div style={{ fontSize: 13, marginTop: 6 }}>
          <span style={{ color: "var(--good)", fontWeight: 700 }}>{result.sent_count} submitted to Resend</span>
          {result.failed_count > 0 && (
            <span style={{ color: "var(--warn)", fontWeight: 700 }}> · {result.failed_count} failed</span>
          )}
        </div>
      </div>

      <div style={{ overflowY: "auto", flex: 1, padding: "16px 24px" }}>
        <div
          style={{
            background: "var(--warn-soft)",
            borderRadius: 10,
            padding: "12px 14px",
            fontSize: 12.5,
            lineHeight: 1.55,
            color: "var(--text)",
            marginBottom: 16,
          }}
        >
          Submitted successfully means Resend accepted the request — with the test address, delivery only actually
          reaches your own Resend account email; other recipients will not receive anything yet.
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {result.results.map((r, i) => (
            <div
              key={r.draft_id + i}
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                border: "1px solid var(--border)",
                borderRadius: 10,
                padding: "10px 14px",
              }}
            >
              <div>
                <div style={{ fontSize: 13, fontWeight: 700, color: "var(--text)" }}>{r.org_name}</div>
                {r.outcome === "sent" && r.resend_message_id && (
                  <div className="mono" style={{ fontSize: 10.5, color: "var(--text-faint)", marginTop: 2 }}>
                    {r.resend_message_id}
                  </div>
                )}
                {r.outcome === "failed" && r.error && (
                  <div style={{ fontSize: 11.5, color: "var(--warn)", marginTop: 2 }}>{r.error}</div>
                )}
              </div>
              <div
                style={{
                  padding: "4px 10px",
                  borderRadius: 6,
                  fontSize: 11.5,
                  fontWeight: 700,
                  background: r.outcome === "sent" ? "var(--good-soft)" : "var(--warn-soft)",
                  color: r.outcome === "sent" ? "var(--good)" : "var(--warn)",
                  flexShrink: 0,
                }}
              >
                {r.outcome === "sent" ? "Submitted" : "Failed"}
              </div>
            </div>
          ))}
        </div>
      </div>

      <div style={{ padding: "16px 24px", borderTop: "1px solid var(--border)", display: "flex", justifyContent: "flex-end" }}>
        <button onClick={onClose} style={closeButtonStyle}>
          Close
        </button>
      </div>
    </>
  );
}

const closeButtonStyle: React.CSSProperties = {
  padding: "10px 20px",
  border: "none",
  borderRadius: 9,
  background: "var(--accent)",
  color: "white",
  fontSize: 13.5,
  fontWeight: 700,
  cursor: "pointer",
};
