/** Citizen-facing complaint payloads, mirroring `app/api/citizens.py`. */

import type {
  ComplaintCategory,
  ComplaintLanguage,
  ComplaintPriority,
  ComplaintStatus,
  Page,
  WorkflowOutcome,
} from './common'
import type { WorkflowRunResult } from './analysis'

export interface CitizenComplaintSummary {
  complaint_id: string
  reference_id: string
  title: string | null
  status: ComplaintStatus
  category: ComplaintCategory | null
  priority: ComplaintPriority | null
  language: ComplaintLanguage
  location_text: string | null
  ward: string | null
  department_code: string | null
  department_name: string | null
  submitted_at: string | null
  is_duplicate: boolean
  duplicate_of_reference: string | null
  needs_clarification: boolean
  clarification_question: string | null
}

export interface CitizenDashboardStats {
  total: number
  open_count: number
  awaiting_clarification: number
  resolved_count: number
  closed_count: number
  rejected_or_duplicate: number
  status_breakdown: Record<string, number>
}

export interface CitizenEvidenceInput {
  file_name: string
  content_base64: string
  content_type?: string | null
}

export interface ComplaintSubmissionRequest {
  title?: string | null
  text: string
  language?: ComplaintLanguage | null
  category?: ComplaintCategory | null
  location_text?: string | null
  ward?: string | null
  latitude?: number | null
  longitude?: number | null
  evidence?: CitizenEvidenceInput[]
  request_id?: string | null
}

export interface ComplaintSubmissionResponse {
  complaint: CitizenComplaintSummary
  original_text: string
  analysis: WorkflowRunResult | null
  analysis_outcome: WorkflowOutcome | string
  replayed: boolean
  suggestion_notice: string
  provenance: string
  message: string
}

export type CitizenComplaintPage = Page<CitizenComplaintSummary>

export interface CitizenStatusEvent {
  from_status: ComplaintStatus | null
  to_status: ComplaintStatus
  changed_at: string | null
  reason: string | null
  notes?: string | null
  by_agent: string | null
}

export interface CitizenEvidenceItem {
  evidence_id: string
  file_name: string
  evidence_kind?: string
  mime_type?: string | null
  file_size_bytes?: number | null
  sha256_digest?: string | null
  verification_status: string
  verification_notes?: string | null
  requires_manual_review: boolean
  uploaded_at: string | null
  file_available?: boolean
  download_url?: string | null
}

export interface CitizenFeedbackOut {
  feedback_id: string
  rating: number
  comment: string | null
  would_reopen: boolean
  submitted_at: string
}

export interface CitizenFeedbackRequest {
  rating: number
  comment?: string | null
  would_reopen?: boolean
}

export interface CitizenClarificationRequest {
  response_text: string
}

export interface CitizenEvidenceUploadResponse {
  evidence: CitizenEvidenceItem
  message: string
}

export interface CitizenComplaintDetail {
  complaint: CitizenComplaintSummary
  original_text: string
  clarification_response: string | null
  clarification_responded_at: string | null
  resolution_notes: string | null
  resolved_at: string | null
  closed_at: string | null
  feedback: CitizenFeedbackOut | null
  status_history: CitizenStatusEvent[]
  evidence: CitizenEvidenceItem[]
  suggestion_notice: string
}

export interface CitizenComplaintFilters {
  limit?: number
  offset?: number
  status?: ComplaintStatus
  search?: string
}
