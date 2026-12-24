import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, ApiError } from "../api/client";
import type { OutreachStatus, SenderProfile, SenderProfileInput } from "../api/types";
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
          Sender details used to write outreach emails.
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
      </div>
    </div>
  );
}
