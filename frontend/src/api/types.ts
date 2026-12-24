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
  };
}

export interface LeadContact {
  website: string | null;
  email: string | null;
  phone: string | null;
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
}

export type SequenceStatus = "preparing" | "ready" | "no_contact" | "needs_info" | "duplicate" | "failed";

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
  // body plus the sign-off, postal address and opt-out line, as it would be sent.
  full_text: string;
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
  created_at: string;
  updated_at: string;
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
