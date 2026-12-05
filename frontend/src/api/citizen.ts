/** Citizen portal service, wrapping `/api/citizen/*`. */

import { apiClient } from './client'
import type {
  CitizenClarificationRequest,
  CitizenComplaintDetail,
  CitizenComplaintFilters,
  CitizenComplaintPage,
  CitizenDashboardStats,
  CitizenEvidenceInput,
  CitizenEvidenceUploadResponse,
  CitizenFeedbackOut,
  CitizenFeedbackRequest,
  ComplaintSubmissionRequest,
  ComplaintSubmissionResponse,
} from '@/types'

export const citizenApi = {
  async submit(payload: ComplaintSubmissionRequest): Promise<ComplaintSubmissionResponse> {
    const { data } = await apiClient.post<ComplaintSubmissionResponse>('/citizen/complaints', payload)
    return data
  },

  async stats(): Promise<CitizenDashboardStats> {
    const { data } = await apiClient.get<CitizenDashboardStats>('/citizen/stats')
    return data
  },

  async listMine(
    limitOrFilters: number | CitizenComplaintFilters = 20,
    offsetArg = 0,
  ): Promise<CitizenComplaintPage> {
    const filters: CitizenComplaintFilters =
      typeof limitOrFilters === 'number'
        ? { limit: limitOrFilters, offset: offsetArg }
        : limitOrFilters
    const { data } = await apiClient.get<CitizenComplaintPage>('/citizen/complaints', {
      params: {
        limit: filters.limit ?? 20,
        offset: filters.offset ?? 0,
        status: filters.status || undefined,
        search: filters.search?.trim() || undefined,
      },
    })
    return data
  },

  /** A reference belonging to another citizen answers 404, by design. */
  async getMine(referenceId: string): Promise<CitizenComplaintDetail> {
    const { data } = await apiClient.get<CitizenComplaintDetail>(
      `/citizen/complaints/${encodeURIComponent(referenceId)}`,
    )
    return data
  },

  async submitClarification(
    referenceId: string,
    payload: CitizenClarificationRequest,
  ): Promise<CitizenComplaintDetail> {
    const { data } = await apiClient.post<CitizenComplaintDetail>(
      `/citizen/complaints/${encodeURIComponent(referenceId)}/clarify`,
      payload,
    )
    return data
  },

  async uploadEvidence(
    referenceId: string,
    payload: CitizenEvidenceInput,
  ): Promise<CitizenEvidenceUploadResponse> {
    const { data } = await apiClient.post<CitizenEvidenceUploadResponse>(
      `/citizen/complaints/${encodeURIComponent(referenceId)}/evidence`,
      payload,
    )
    return data
  },

  async submitFeedback(
    referenceId: string,
    payload: CitizenFeedbackRequest,
  ): Promise<CitizenFeedbackOut> {
    const { data } = await apiClient.post<CitizenFeedbackOut>(
      `/citizen/complaints/${encodeURIComponent(referenceId)}/feedback`,
      payload,
    )
    return data
  },
}
