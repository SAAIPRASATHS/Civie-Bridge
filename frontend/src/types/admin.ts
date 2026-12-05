/** Admin portal payloads, mirroring `app/api/admin.py`. */

import type {
  AgentExecutionStatus,
  AgentName,
  ComplaintCategory,
  ComplaintLanguage,
  ComplaintPriority,
  ComplaintStatus,
  EscalationStatus,
  EscalationTrigger,
  Page,
  UserRole,
} from './common'

export interface AdminOverviewResponse {
  generated_at: string
  total_users: number
  active_users: number
  total_citizens: number
  total_officers: number
  total_admins: number
  total_departments: number
  active_departments: number
  total_complaints: number
  open_complaints: number
  sla_breached_complaints: number
  pending_escalations: number
  active_guidelines: number
  total_feedback: number
  average_feedback_rating: number | null
  complaints_by_status: Record<string, number>
  complaints_by_category: Record<string, number>
  provenance: string
}

export interface AdminUserItem {
  user_id: string
  email: string
  full_name: string
  phone: string | null
  role: UserRole
  preferred_language: ComplaintLanguage
  is_active: boolean
  officer_id: string | null
  officer_department_code: string | null
  employee_code: string | null
  created_at: string
}

export type AdminUserPage = Page<AdminUserItem>

export interface AdminUserCreateRequest {
  email: string
  full_name: string
  password: string
  phone?: string | null
  role: UserRole
  preferred_language?: ComplaintLanguage
  is_active?: boolean
  department_id?: string | null
  employee_code?: string | null
  designation?: string | null
  max_active_cases?: number
}

export interface AdminUserUpdateRequest {
  full_name?: string | null
  phone?: string | null
  role?: UserRole | null
  preferred_language?: ComplaintLanguage | null
  is_active?: boolean | null
  password?: string | null
}

export interface AdminDepartmentItem {
  department_id: string
  code: string
  name: string
  description: string | null
  category: ComplaintCategory
  contact_email: string | null
  contact_phone: string | null
  office_address: string | null
  jurisdiction: string | null
  is_active: boolean
  is_prototype_data: boolean
  officer_count: number
  open_complaint_count: number
}

export interface AdminDepartmentPage {
  total: number
  items: AdminDepartmentItem[]
  provenance: string
}

export interface AdminDepartmentCreateRequest {
  code: string
  name: string
  description?: string | null
  category: ComplaintCategory
  contact_email?: string | null
  contact_phone?: string | null
  office_address?: string | null
  jurisdiction?: string | null
  is_active?: boolean
}

export interface AdminDepartmentUpdateRequest {
  name?: string | null
  description?: string | null
  category?: ComplaintCategory | null
  contact_email?: string | null
  contact_phone?: string | null
  office_address?: string | null
  jurisdiction?: string | null
  is_active?: boolean | null
}

export interface AdminOfficerItem {
  officer_id: string
  user_id: string
  email: string
  full_name: string
  department_id: string
  department_code: string
  department_name: string
  employee_code: string
  designation: string | null
  jurisdiction: string | null
  max_active_cases: number
  active_load: number
  is_available: boolean
  user_is_active: boolean
}

export interface AdminOfficerPage {
  total: number
  items: AdminOfficerItem[]
}

export interface AdminOfficerCreateRequest {
  user_id?: string | null
  email?: string | null
  full_name?: string | null
  password?: string | null
  department_id: string
  employee_code: string
  designation?: string | null
  jurisdiction?: string | null
  max_active_cases?: number
  is_available?: boolean
}

export interface AdminOfficerUpdateRequest {
  department_id?: string | null
  designation?: string | null
  jurisdiction?: string | null
  max_active_cases?: number | null
  is_available?: boolean | null
}

export interface AdminGuidelineItem {
  guideline_id: string
  department_id: string
  department_code: string
  department_name: string
  category: ComplaintCategory
  code: string
  title: string
  description: string | null
  sla_hours: number
  resolution_steps: string[] | null
  escalation_matrix: Record<string, unknown> | null
  required_evidence: string[] | null
  applicable_priority: string | null
  citizen_response_template: string | null
  is_verified: boolean
  verification_source: string | null
  verification_notes: string | null
  is_active: boolean
}

export interface AdminGuidelinePage {
  total: number
  items: AdminGuidelineItem[]
  provenance: string
}

export interface AdminGuidelineCreateRequest {
  department_id: string
  category: ComplaintCategory
  code: string
  title: string
  description?: string | null
  sla_hours: number
  applicable_priority?: string | null
  is_verified?: boolean
  verification_source?: string | null
  verification_notes?: string | null
  is_active?: boolean
}

export interface AdminGuidelineUpdateRequest {
  title?: string | null
  description?: string | null
  sla_hours?: number | null
  applicable_priority?: string | null
  verification_notes?: string | null
  is_verified?: boolean | null
  is_active?: boolean | null
}

export interface AdminEscalationItem {
  escalation_id: string
  complaint_id: string
  complaint_reference_id: string
  complaint_title: string | null
  complaint_status: ComplaintStatus
  complaint_priority: ComplaintPriority | null
  escalation_level: number
  trigger: EscalationTrigger
  status: EscalationStatus
  reason: string
  recommended_action: string | null
  escalated_from_department_code: string | null
  escalated_to_department_code: string | null
  approved_by_user_id: string | null
  rejection_reason: string | null
  created_at: string
  approved_at: string | null
  executed_at: string | null
}

export type AdminEscalationPage = Page<AdminEscalationItem>

export interface AdminEscalationDecisionRequest {
  decision: 'approve' | 'reject' | 'execute'
  reason?: string | null
  target_department_code?: string | null
}

export interface AdminAgentLogItem {
  log_id: string
  complaint_id: string | null
  workflow_run_id: string | null
  agent_name: AgentName
  step_index: number | null
  status: AgentExecutionStatus
  explanation: string | null
  confidence: number | null
  model_name: string | null
  duration_ms: number | null
  error_message: string | null
  started_at: string | null
  completed_at: string | null
}

export interface AdminAgentSummaryItem {
  agent_name: AgentName
  total_runs: number
  succeeded: number
  failed: number
  awaiting_human: number
  avg_duration_ms: number | null
}

export interface AdminAgentLogPage extends Page<AdminAgentLogItem> {
  summary: AdminAgentSummaryItem[]
}

export interface AdminSystemHealthResponse {
  checked_at: string
  environment: string
  database_connected: boolean
  database_name: string
  database_version: string | null
  database_url_masked: string
  database_detail: string
  ollama_reachable: boolean
  ollama_version: string | null
  ollama_model_configured: string
  ollama_model_present: boolean
  ollama_detail: string
  agent_use_llm: boolean
  orchestration_enabled: boolean
  evidence_storage_dir_exists: boolean
}
