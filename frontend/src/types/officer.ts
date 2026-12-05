/** Officer dashboard payloads, mirroring `app/api/officers.py`. */

import type {
  AgentExecutionStatus,
  AgentName,
  AssignmentApprovalStatus,
  ComplaintCategory,
  ComplaintLanguage,
  ComplaintPriority,
  ComplaintStatus,
  EscalationStatus,
  EscalationTrigger,
  EvidenceVerificationStatus,
  Page,
} from './common'
import type {
  ClassificationResult,
  DuplicateDetectionResult,
  EvidenceAnalysisResult,
  IntakeResult,
  ResolutionRecommendation,
  RoutingRecommendation,
} from './analysis'

export interface OfficerComplaintSummary {
  complaint_id: string
  reference_id: string
  title: string | null
  status: ComplaintStatus
  pending_human_review: boolean

  category: ComplaintCategory | null
  priority: ComplaintPriority | null
  language: ComplaintLanguage
  ward: string | null
  location_text: string | null

  recommended_department_code: string | null
  recommended_department_name: string | null
  department_is_approved: boolean

  classification_confidence: number | null
  urgency_score: number | null

  reported_at: string | null
  submitted_at: string | null
  sla_due_at: string | null
  sla_breached: boolean

  is_duplicate: boolean
  duplicate_of_reference: string | null
  duplicate_similarity: number | null
  needs_clarification: boolean
  evidence_count: number
}

export interface OfficerComplaintPage extends Page<OfficerComplaintSummary> {
  suggestion_notice: string
}

export interface OfficerCitizenAccount {
  user_id: string | null
  display_name: string | null
  preferred_language: string | null
  is_synthetic: boolean
}

export interface OfficerEvidenceItem {
  evidence_id: string
  file_name: string
  evidence_kind: string
  mime_type: string | null
  file_size_bytes: number | null
  sha256_digest: string | null
  caption: string | null

  verification_status: EvidenceVerificationStatus
  relevance_score: number | null
  requires_manual_review: boolean
  verification_notes: string | null
  agent_explanation: string | null
  analysis_model: string | null
  reviewed_by_user_id: string | null
  uploaded_at: string | null
  file_available: boolean
  download_url: string | null

  analysis: EvidenceAnalysisResult | null
}

export interface OfficerFeedbackItem {
  feedback_id: string
  rating: number
  comment: string | null
  would_reopen: boolean
  submitted_at: string
}

export interface OfficerAssignmentItem {
  assignment_id: string
  department_code: string | null
  department_name: string | null
  officer_id: string | null

  ai_recommended_department_code: string | null
  ai_confidence: number | null
  ai_explanation: string | null

  approval_status: AssignmentApprovalStatus
  assigned_by_user_id: string | null
  approved_by_user_id: string | null
  approved_at: string | null
  rejection_reason: string | null
  notes: string | null
  created_at: string | null
}

export interface OfficerAgentStep {
  agent_name: AgentName
  step_index: number | null
  status: AgentExecutionStatus
  explanation: string | null
  confidence: number | null
  model_name: string | null
  duration_ms: number | null
  workflow_run_id: string | null
  started_at: string | null
  completed_at: string | null
}

export interface OfficerStatusEvent {
  history_id: string
  from_status: ComplaintStatus | null
  to_status: ComplaintStatus
  changed_by_user_id: string | null
  changed_by_agent: string | null
  reason: string | null
  notes: string | null
  changed_at: string | null
}

/**
 * The routes an officer must call to actually approve or reject a decision.
 * Returned by the backend so the frontend never hardcodes a decision URL.
 */
export interface OfficerDecisionEndpoints {
  duplicate_review?: string
  routing_decision?: string
  routing_recommendation?: string
  duplicate_matches?: string
  [key: string]: string | undefined
}

export interface OfficerComplaintDetail {
  complaint: OfficerComplaintSummary
  citizen_account: OfficerCitizenAccount

  original_text: string
  normalized_text: string | null
  clarification_question: string | null
  clarification_response: string | null
  clarification_responded_at: string | null
  resolution_notes: string | null
  resolved_at: string | null
  closed_at: string | null
  feedback: OfficerFeedbackItem | null

  intake: IntakeResult | null
  classification: ClassificationResult | null
  recommended_department: RoutingRecommendation | null
  resolution: ResolutionRecommendation | null
  duplicate_matches: DuplicateDetectionResult | null

  evidence: OfficerEvidenceItem[]
  assignments: OfficerAssignmentItem[]
  status_history: OfficerStatusEvent[]
  agent_steps: OfficerAgentStep[]

  decision_endpoints: OfficerDecisionEndpoints

  suggestion_notice: string
  provenance: string
}

export interface OfficerAuditTrail {
  complaint_id: string
  reference_id: string
  current_status: ComplaintStatus
  status_history: OfficerStatusEvent[]
  assignments: OfficerAssignmentItem[]
  agent_steps: OfficerAgentStep[]
}

export interface OfficerDirectorySummary {
  officer_id: string
  user_id: string
  full_name: string
  employee_code: string
  designation: string | null
  is_available: boolean
  active_load: number
  max_active_cases: number
}

export interface DepartmentDirectoryItem {
  department_id: string
  code: string
  name: string
  category: ComplaintCategory
  jurisdiction: string | null
  is_active: boolean
  is_prototype_data: boolean
  officers: OfficerDirectorySummary[]
}

export interface OfficerStatusUpdateRequest {
  target_status: ComplaintStatus
  reason: string
  notes?: string | null
  clarification_question?: string | null
  resolution_notes?: string | null
  resolution_evidence?: {
    file_name: string
    content_base64: string
    content_type?: string | null
  } | null
}

export interface OfficerStatusUpdateResponse {
  complaint_id: string
  reference_id: string
  previous_status: ComplaintStatus
  status: ComplaintStatus
  resolved_at: string | null
  closed_at: string | null
  history_id: string
  resolution_evidence_id: string | null
  message: string
}

export interface OfficerEvidenceReviewRequest {
  verification_status: EvidenceVerificationStatus
  requires_manual_review?: boolean | null
  verification_notes?: string | null
}

export interface OfficerEscalationCreateRequest {
  trigger?: EscalationTrigger
  level?: number
  reason: string
  recommended_action?: string | null
  escalated_to_department_code?: string | null
}

export interface OfficerEscalationItem {
  escalation_id: string
  complaint_id: string
  level: number
  trigger: EscalationTrigger
  status: EscalationStatus
  reason: string
  recommended_action: string | null
  escalated_from_department_code: string | null
  escalated_to_department_code: string | null
  approved_by_user_id: string | null
  rejection_reason: string | null
  escalated_at: string
  approved_at: string | null
  executed_at: string | null
}

export interface OfficerEscalationPage {
  total: number
  items: OfficerEscalationItem[]
}

export interface DepartmentDirectoryPage {
  total: number
  items: DepartmentDirectoryItem[]
  provenance: string
}

export interface AnalyticsBucket {
  key: string
  label: string
  count: number
}

export interface AnalyticsTrendPoint {
  period: string
  count: number
}

export interface OfficerAnalytics {
  generated_at: string
  window_days: number
  total_complaints: number
  pending_review: number
  decided: number
  sla_breached: number
  awaiting_triage: number
  unassigned: number
  by_status: AnalyticsBucket[]
  by_category: AnalyticsBucket[]
  by_priority: AnalyticsBucket[]
  by_language: AnalyticsBucket[]
  by_department: AnalyticsBucket[]
  submitted_trend: AnalyticsTrendPoint[]
  resolved_trend: AnalyticsTrendPoint[]
  provenance: string
}

/** Query parameters accepted by `GET /api/officer/complaints`. */
export interface OfficerComplaintFilters {
  status?: ComplaintStatus[]
  priority?: ComplaintPriority
  category?: ComplaintCategory
  department_id?: string
  ward?: string
  language?: ComplaintLanguage
  pending_review_only?: boolean
  search?: string
  date_from?: string
  date_to?: string
  sort_by?: 'reported_at' | 'submitted_at' | 'priority' | 'sla_due_at' | 'status'
  sort_dir?: 'asc' | 'desc'
  limit?: number
  offset?: number
}
