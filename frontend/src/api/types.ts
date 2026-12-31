export type LeadType = "vendor" | "organization" | "event";

export type RunStatus =
  | "pending"
  | "planning"
  | "discovering"
  | "extracting"
  | "deduplicating"
  | "qualifying"
  | "scoring"
  | "completed"
  | "failed";

export interface User {
  id: string;
  email: string;
  display_name: string;
}

export interface AuthResponse {
  user: User;
  token: string;
}

export interface Mission {
  id: string;
  name: string | null;
  location_text: string;
  radius_miles: number;
  lead_type: LeadType;
  objective_text: string;
  filters: Record<string, unknown>;
  created_at: string;
}

export interface MissionCreateResponse {
  mission: Mission;
  mission_run_id: string;
}

export interface MissionListItem {
  id: string;
  name: string | null;
  location_text: string;
  radius_miles: number;
  lead_type: LeadType;
  created_at: string;
  latest_run_id: string | null;
  latest_run_status: RunStatus | null;
  lead_count: number;
}

export interface MissionRun {
  id: string;
  mission_id: string;
  status: RunStatus;
  search_strategies: { source: string; query: string; category: string }[] | null;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
  stats: {
    raw_results?: number;
    after_dedup?: number;
    qualified?: number;
    sources_used?: string[];
    /** The background lookup of contact emails that follows a search. */
    contact_search?: { state: "running" | "done"; started_at: string; total: number; found: number };
  };
}

export interface LeadContact {
  website: string | null;
  email: string | null;
  phone: string | null;
  email_search?: "searching" | "found" | "none" | null;
}

export interface LeadSummary {
  id: string;
  org_name: string;
  org_type: string | null;
  distance_miles: number | null;
  category: string | null;
  description: string | null;
  score: number | null;
  score_reasons: string[];
  contact: LeadContact;
  sources: string[];
  recommended_action: string | null;
  crm_status: string | null;
  rating: number | null;
  rating_count: number | null;
  is_mock: boolean;
}

export interface ScoreFactor {
  weight: number;
  raw: number;
  points: number;
  reason: string;
}

export interface LeadScore {
  total_score: number;
  factor_breakdown: Record<string, ScoreFactor>;
  ai_reasoning: string;
  scoring_model: string;
  created_at: string;
}

export interface ResearchEvidenceItem {
  claim: string;
  source_url: string | null;
  confidence: string;
  quote?: string | null;
}

export interface ResearchNote {
  overview: string | null;
  business_model: string | null;
  geographic_coverage: string | null;
  potential_relationship: string | null;
  evidence: ResearchEvidenceItem[] | null;
  suggested_pitch: string | null;
  created_at: string;
}

export interface LeadDetail {
  id: string;
  mission_run_id: string;
  org_name: string;
  org_type: string | null;
  description: string | null;
  industry_category: string | null;
  products_services: string[] | null;
  address: string | null;
  distance_miles: number | null;
  website: string | null;
  business_email: string | null;
  business_phone: string | null;
  relationship_type: string | null;
  recommended_action: string | null;
  qualification_status: string;
  discovered_at: string;
  score: LeadScore | null;
  research: ResearchNote | null;
  crm_status: string | null;
  rating: number | null;
  rating_count: number | null;
  is_mock: boolean;
}

export interface SignupInfo {
  invite_required: boolean;
}

export interface SenderProfileInput {
  sender_name: string;
  company: string;
  offer: string;
  call_to_action: string;
  postal_address: string;
  signature: string;
}

export interface SenderProfile extends SenderProfileInput {
  complete: boolean;
}

export interface OutreachStatus {
  llm_configured: boolean;
  llm_provider: string;
  llm_model: string;
  sender_profile_complete: boolean;
  // Sending
  sending_enabled: boolean;
  mailbox_connected: boolean;
  mailbox_paused: boolean;
  daily_limit: number;
  sent_today: number;
  in_send_window: boolean;
  unsubscribe_links: boolean;
  // Replies
  reply_checking: boolean;
  replies_checked_at: string | null;
  reply_check_error: string | null;
  reply_ai_enabled: boolean;
  // Replies from people that are still waiting for the user.
  replies_waiting: number;
}

export type SequenceStatus =
  | "preparing"
  | "ready"
  | "approved"
  | "replied"
  | "finished"
  | "rejected"
  | "stopped"
  | "no_contact"
  | "needs_info"
  | "duplicate"
  | "failed";

export type MessageStatus = "draft" | "approved" | "sending" | "sent" | "unclear" | "failed" | "cancelled";

export type OutreachStep = 1 | 2 | 3;

export interface OutreachContact {
  email: string;
  kind: "shared" | "personal";
  source_url: string;
  is_primary: boolean;
}

export interface OutreachMessage {
  step: OutreachStep;
  subject: string;
  body: string;
  // body plus the sign-off, postal address and opt-out line, as it would be
  // sent; for a sent email, exactly what went out.
  full_text: string;
  status: MessageStatus;
  sent_at: string | null;
  to_email: string | null;
  send_error: string | null;
  // For an approved follow-up that hasn't gone out: the earliest it will.
  due_at: string | null;
}

export interface OutreachProblem {
  step: OutreachStep;
  problem: string;
}

export interface OutreachSequence {
  id: string;
  lead_id: string;
  org_name: string;
  website: string | null;
  status: SequenceStatus;
  reason: string | null;
  contacts: OutreachContact[];
  pages_read: string[];
  messages: OutreachMessage[];
  problems: OutreachProblem[];
  llm_model: string | null;
  llm_calls: number;
  approved_at: string | null;
  // For an approved sequence: why its next email is waiting, and which one that is.
  hold_reason: string | null;
  next_step: number | null;
  // Set by an out-of-office reply: follow-ups wait until then.
  hold_until: string | null;
  reply_count: number;
  created_at: string;
  updated_at: string;
}

export interface MessageEditInput {
  // Only the first email's subject can be changed; follow-ups reply to it.
  subject?: string;
  body: string;
}

export interface MailboxInput {
  email: string;
  smtp_host: string;
  smtp_port: number;
  // Empty means "same as the email address".
  smtp_username: string;
  // Empty when updating keeps the stored password.
  password: string;
  daily_limit: number;
  timezone: string;
  paused: boolean;
  // Where replies are read (IMAP). Empty lets the server work it out.
  imap_host: string;
}

export interface Mailbox {
  connected: boolean;
  email: string;
  smtp_host: string;
  smtp_port: number;
  smtp_username: string;
  daily_limit: number;
  timezone: string;
  paused: boolean;
  last_error: string | null;
  verified_at: string | null;
  imap_host: string;
  replies_checked_at: string | null;
  reply_check_error: string | null;
  // smtp = app password; microsoft = signed in with Microsoft.
  provider: "smtp" | "microsoft";
  // Whether the server is set up for "Connect with Microsoft".
  microsoft_available: boolean;
}

export type ReplyKind = "human" | "auto_reply" | "bounce";
export type ReplyCategory = "interested" | "question" | "not_now" | "wrong_person" | "not_interested" | "unsubscribe";
export type AnswerStatus = "draft" | "sending" | "sent" | "unclear" | "failed";

export interface OutreachReply {
  id: string;
  sequence_id: string;
  lead_id: string;
  org_name: string;
  kind: ReplyKind;
  from_email: string;
  from_name: string;
  subject: string;
  body: string;
  received_at: string;
  opted_out: boolean;
  category: ReplyCategory | null;
  summary: string | null;
  handled: boolean;
  answer_body: string;
  // True while the answer text is the model's suggestion, unedited.
  answer_suggested: boolean;
  answer_status: AnswerStatus;
  answer_sent_at: string | null;
  answer_error: string | null;
  // Why an answer can't be sent to this person right now, if it can't.
  answer_blocked: string | null;
}

export interface ReplyCheck {
  ok: boolean;
  new: number;
  error: string | null;
  checked_at: string | null;
}

export interface Suppression {
  id: string;
  kind: "email" | "domain";
  value: string;
  reason: "manual" | "unsubscribe" | "bounce";
  note: string | null;
  created_at: string;
}

export interface SendHeld {
  lead_id: string;
  org_name: string;
  reason: string;
}

export interface SendPlan {
  // First emails a send run would send right now, and the ones it holds back.
  will_send: number;
  held: SendHeld[];
}

export interface PrepareSkipped {
  lead_id: string;
  org_name: string;
  reason: string;
}

export interface PrepareSavedResult {
  queued: number;
  skipped: PrepareSkipped[];
}

export type CrmStatus =
  | "discovered"
  | "qualified"
  | "saved"
  | "contacted"
  | "responded"
  | "interested"
  | "negotiating"
  | "onboarded"
  | "dead";

export interface CrmState {
  lead_id: string;
  owner_id: string | null;
  status: CrmStatus;
  next_action: string | null;
  follow_up_at: string | null;
  last_contact_at: string | null;
  updated_at: string;
}

export interface PipelineCard {
  lead_id: string;
  org_name: string;
  category: string | null;
  score: number | null;
  owner_initials: string | null;
  last_activity: string;
  website: string | null;
  email: string | null;
  phone: string | null;
  distance_miles: number | null;
}

export interface PipelineColumn {
  status: CrmStatus;
  label: string;
  cards: PipelineCard[];
}

export interface PipelineBoard {
  columns: PipelineColumn[];
}
