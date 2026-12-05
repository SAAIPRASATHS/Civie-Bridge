/** Administrator API service, wrapping `/api/admin/*`. */

import { apiClient } from './client'
import type {
  AdminAgentLogPage,
  AdminDepartmentCreateRequest,
  AdminDepartmentItem,
  AdminDepartmentPage,
  AdminDepartmentUpdateRequest,
  AdminEscalationDecisionRequest,
  AdminEscalationItem,
  AdminEscalationPage,
  AdminGuidelineCreateRequest,
  AdminGuidelineItem,
  AdminGuidelinePage,
  AdminGuidelineUpdateRequest,
  AdminOfficerCreateRequest,
  AdminOfficerItem,
  AdminOfficerPage,
  AdminOfficerUpdateRequest,
  AdminOverviewResponse,
  AdminSystemHealthResponse,
  AdminUserCreateRequest,
  AdminUserItem,
  AdminUserPage,
  AdminUserUpdateRequest,
  AgentExecutionStatus,
  AgentName,
  EscalationStatus,
  UserRole,
} from '@/types'

export const adminApi = {
  async overview(): Promise<AdminOverviewResponse> {
    const { data } = await apiClient.get<AdminOverviewResponse>('/admin/overview')
    return data
  },

  async listUsers(params: {
    role?: UserRole
    is_active?: boolean
    search?: string
    limit?: number
    offset?: number
  } = {}): Promise<AdminUserPage> {
    const { data } = await apiClient.get<AdminUserPage>('/admin/users', { params })
    return data
  },

  async createUser(payload: AdminUserCreateRequest): Promise<AdminUserItem> {
    const { data } = await apiClient.post<AdminUserItem>('/admin/users', payload)
    return data
  },

  async updateUser(userId: string, payload: AdminUserUpdateRequest): Promise<AdminUserItem> {
    const { data } = await apiClient.patch<AdminUserItem>(`/admin/users/${userId}`, payload)
    return data
  },

  async listDepartments(): Promise<AdminDepartmentPage> {
    const { data } = await apiClient.get<AdminDepartmentPage>('/admin/departments')
    return data
  },

  async createDepartment(payload: AdminDepartmentCreateRequest): Promise<AdminDepartmentItem> {
    const { data } = await apiClient.post<AdminDepartmentItem>('/admin/departments', payload)
    return data
  },

  async updateDepartment(
    departmentId: string,
    payload: AdminDepartmentUpdateRequest,
  ): Promise<AdminDepartmentItem> {
    const { data } = await apiClient.patch<AdminDepartmentItem>(
      `/admin/departments/${departmentId}`,
      payload,
    )
    return data
  },

  async listOfficers(params: {
    department_id?: string
    is_available?: boolean
    search?: string
  } = {}): Promise<AdminOfficerPage> {
    const { data } = await apiClient.get<AdminOfficerPage>('/admin/officers', { params })
    return data
  },

  async createOfficer(payload: AdminOfficerCreateRequest): Promise<AdminOfficerItem> {
    const { data } = await apiClient.post<AdminOfficerItem>('/admin/officers', payload)
    return data
  },

  async updateOfficer(
    officerId: string,
    payload: AdminOfficerUpdateRequest,
  ): Promise<AdminOfficerItem> {
    const { data } = await apiClient.patch<AdminOfficerItem>(`/admin/officers/${officerId}`, payload)
    return data
  },

  async listGuidelines(): Promise<AdminGuidelinePage> {
    const { data } = await apiClient.get<AdminGuidelinePage>('/admin/guidelines')
    return data
  },

  async createGuideline(payload: AdminGuidelineCreateRequest): Promise<AdminGuidelineItem> {
    const { data } = await apiClient.post<AdminGuidelineItem>('/admin/guidelines', payload)
    return data
  },

  async updateGuideline(
    guidelineId: string,
    payload: AdminGuidelineUpdateRequest,
  ): Promise<AdminGuidelineItem> {
    const { data } = await apiClient.patch<AdminGuidelineItem>(
      `/admin/guidelines/${guidelineId}`,
      payload,
    )
    return data
  },

  async listEscalations(params: {
    status?: EscalationStatus
    limit?: number
    offset?: number
  } = {}): Promise<AdminEscalationPage> {
    const { data } = await apiClient.get<AdminEscalationPage>('/admin/escalations', { params })
    return data
  },

  async decideEscalation(
    escalationId: string,
    payload: AdminEscalationDecisionRequest,
  ): Promise<AdminEscalationItem> {
    const { data } = await apiClient.post<AdminEscalationItem>(
      `/admin/escalations/${escalationId}/decision`,
      payload,
    )
    return data
  },

  async listAgentLogs(params: {
    agent_name?: AgentName
    status?: AgentExecutionStatus
    limit?: number
    offset?: number
  } = {}): Promise<AdminAgentLogPage> {
    const { data } = await apiClient.get<AdminAgentLogPage>('/admin/agent-logs', { params })
    return data
  },

  async systemHealth(): Promise<AdminSystemHealthResponse> {
    const { data } = await apiClient.get<AdminSystemHealthResponse>('/admin/system-health')
    return data
  },
}
