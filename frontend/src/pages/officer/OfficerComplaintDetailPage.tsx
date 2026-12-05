/**
 * Single complaint detail & review view for officers.
 *
 * Avoids running `/duplicates` eagerly on initial load (using the duplicate summary
 * already returned inside `complaintDetail`), and loads full UUID candidate matches
 * only when the officer opens the Duplicates tab.
 */

import { ArrowLeft, AlertOctagon } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { toast } from 'sonner'

import { ApiError, decisionApi, officerApi } from '@/api'
import { useAuth } from '@/auth/useAuth'
import { AuditTrailPanel } from '@/components/analysis/AuditTrailPanel'
import { ClassificationPanel } from '@/components/analysis/ClassificationPanel'
import { DuplicateReviewPanel } from '@/components/analysis/DuplicateReviewPanel'
import { EvidencePanel } from '@/components/analysis/EvidencePanel'
import { IntakePanel } from '@/components/analysis/IntakePanel'
import { ResolutionPanel } from '@/components/analysis/ResolutionPanel'
import { RoutingApprovalPanel } from '@/components/analysis/RoutingApprovalPanel'
import { AdvisoryNotice } from '@/components/common/AdvisoryNotice'
import { DescriptionItem, DescriptionList, Value } from '@/components/common/DescriptionList'
import { PageHeader } from '@/components/common/PageHeader'
import {
  CategoryBadge,
  LanguageBadge,
  PriorityBadge,
  StatusBadge,
} from '@/components/common/badges'
import { EmptyState, ErrorState, LoadingState } from '@/components/common/states'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { FieldMessage, Input, Label, Select, Textarea } from '@/components/ui/field'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { formatDateTime, formatRelative } from '@/lib/format'
import { useAsyncData, useDocumentTitle } from '@/lib/hooks'
import { humanize } from '@/lib/labels'
import { OFFICER_ROLES } from '@/lib/routes'
import type {
  DuplicateCandidate,
  OfficerEvidenceReviewRequest,
  OfficerStatusUpdateRequest,
  ReviewDecision,
  RoutingDecisionRequest,
} from '@/types'

type TabValue =
  | 'analysis'
  | 'duplicates'
  | 'evidence'
  | 'routing'
  | 'resolution'
  | 'escalations'
  | 'audit'

export default function OfficerComplaintDetailPage() {
  useDocumentTitle('Complaint review')
  const { complaintId } = useParams()
  const { user } = useAuth()
  const [tab, setTab] = useState<TabValue>('analysis')

  const [escLevel, setEscLevel] = useState('1')
  const [escTargetDept, setEscTargetDept] = useState('')
  const [escReason, setEscReason] = useState('')
  const [escAction, setEscAction] = useState('')
  const [escPending, setEscPending] = useState(false)
  const [escError, setEscError] = useState<string | null>(null)

  const detail = useAsyncData(
    () =>
      complaintId
        ? officerApi.complaintDetail(complaintId)
        : Promise.reject(new Error('No complaint id was provided.')),
    [complaintId],
  )

  const departmentsState = useAsyncData(() => officerApi.departments(), [])

  const duplicates = useAsyncData(
    () =>
      complaintId && tab === 'duplicates'
        ? officerApi.duplicateMatches(complaintId)
        : Promise.resolve(null),
    [complaintId, tab],
  )

  const escalationsState = useAsyncData(
    () =>
      complaintId && tab === 'escalations'
        ? officerApi.listEscalations(complaintId)
        : Promise.resolve(null),
    [complaintId, tab],
  )

  const refresh = () => {
    detail.reload()
    if (tab === 'duplicates') duplicates.reload()
    if (tab === 'escalations') escalationsState.reload()
  }

  const canDecide = user !== null && OFFICER_ROLES.includes(user.role)

  if (detail.isLoading) return <LoadingState label="Loading the complaint" />

  if (detail.error) {
    if (detail.error instanceof ApiError && detail.error.kind === 'not_found') {
      return (
        <div className="space-y-4">
          <ErrorState error={detail.error} title="That complaint could not be found" />
          <Button variant="outline" asChild>
            <Link to="/officer/complaints">
              <ArrowLeft className="size-4" /> Back to complaints
            </Link>
          </Button>
        </div>
      )
    }
    return <ErrorState error={detail.error} onRetry={detail.reload} />
  }

  if (!detail.data) return null

  const {
    complaint,
    citizen_account,
    original_text,
    normalized_text,
    clarification_question,
    clarification_response,
    clarification_responded_at,
    resolution_notes,
    resolved_at,
    closed_at,
    feedback,
    intake,
    classification,
    recommended_department,
    resolution,
    duplicate_matches,
    evidence,
    assignments,
    status_history,
    agent_steps,
    decision_endpoints,
    suggestion_notice,
    provenance,
  } = detail.data

  const activeAssignment =
    [...assignments]
      .reverse()
      .find(
        (item) => item.approval_status === 'approved' || item.approval_status === 'reassigned',
      ) ?? null
  const approvedDepartment = activeAssignment
    ? { code: activeAssignment.department_code, name: activeAssignment.department_name }
    : complaint.department_is_approved
      ? {
          code: complaint.recommended_department_code,
          name: complaint.recommended_department_name,
        }
      : null

  const decideDuplicate = async (
    candidate: DuplicateCandidate,
    payload: { decision: ReviewDecision; reason: string; notes: string },
  ) => {
    if (!complaintId || candidate.complaint_id === null) return
    await decisionApi.reviewDuplicate(
      complaintId,
      {
        candidate_id: candidate.complaint_id,
        decision: payload.decision,
        reason: payload.reason.trim() || null,
        notes: payload.notes.trim() || null,
      },
      decision_endpoints,
    )
    toast.success('Duplicate decision recorded')
    refresh()
  }

  const decideRouting = async (payload: RoutingDecisionRequest) => {
    if (!complaintId) return
    await decisionApi.decideRouting(complaintId, payload, decision_endpoints)
    toast.success('Routing decision recorded')
    refresh()
  }

  const updateStatus = async (payload: OfficerStatusUpdateRequest) => {
    if (!complaintId) return
    await officerApi.updateStatus(complaintId, payload)
    toast.success('Status updated')
    refresh()
  }

  const reviewEvidence = async (evidenceId: string, payload: OfficerEvidenceReviewRequest) => {
    if (!complaintId) return
    await officerApi.reviewEvidence(complaintId, evidenceId, payload)
    toast.success('Evidence review saved')
    refresh()
  }

  const handleCreateEscalation = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!complaintId || !escReason.trim()) {
      setEscError('A justification reason is required to escalate.')
      return
    }
    setEscPending(true)
    setEscError(null)
    try {
      await officerApi.createEscalation(complaintId, {
        level: Number(escLevel) || 1,
        trigger: 'manual',
        reason: escReason.trim(),
        recommended_action: escAction.trim() || null,
        escalated_to_department_code: escTargetDept || null,
      })
      setEscReason('')
      setEscAction('')
      setEscTargetDept('')
      toast.success('Escalation recorded')
      refresh()
    } catch (failure) {
      setEscError(failure instanceof Error ? failure.message : 'Could not create escalation.')
    } finally {
      setEscPending(false)
    }
  }

  const departments = departmentsState.data?.items ?? []
  const dupCount = duplicate_matches?.matches.length ?? 0

  return (
    <div className="space-y-6">
      <div>
        <Link
          to="/officer/complaints"
          className="inline-flex items-center gap-1.5 text-sm text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
        >
          <ArrowLeft className="size-4" /> Back to complaints
        </Link>
      </div>

      <PageHeader
        eyebrow="Complaint review"
        title={complaint.title ? `${complaint.reference_id} — ${complaint.title}` : complaint.reference_id}
        description={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge status={complaint.status} />
            <PriorityBadge priority={complaint.priority} />
            <CategoryBadge category={complaint.category} />
            <LanguageBadge language={complaint.language} />
            {complaint.sla_breached ? <Badge tone="danger">SLA breached</Badge> : null}
            {complaint.pending_human_review ? (
              <Badge tone="warning">Awaiting a decision</Badge>
            ) : null}
          </span>
        }
      />

      <AdvisoryNotice notice={suggestion_notice} provenance={provenance} />

      <Card>
        <CardHeader>
          <CardTitle>Recorded details</CardTitle>
          <CardDescription>
            The facts the database holds about this complaint, distinct from any agent suggestion.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <DescriptionList columns={3}>
            <DescriptionItem label="Status">
              <StatusBadge status={complaint.status} />
            </DescriptionItem>
            <DescriptionItem label="Submitting citizen">
              <Value>{citizen_account.display_name ?? citizen_account.user_id}</Value>
              {citizen_account.is_synthetic ? (
                <span className="ml-2 text-xs text-[var(--muted-foreground)]">(prototype)</span>
              ) : null}
            </DescriptionItem>
            <DescriptionItem label="Preferred language">
              <Value>
                {citizen_account.preferred_language
                  ? citizen_account.preferred_language.toUpperCase()
                  : null}
              </Value>
            </DescriptionItem>
            <DescriptionItem label="Ward / zone">
              <Value>{complaint.ward}</Value>
            </DescriptionItem>
            <DescriptionItem label="Location">
              <Value>{complaint.location_text}</Value>
            </DescriptionItem>
            <DescriptionItem label="Evidence items">
              {complaint.evidence_count}
            </DescriptionItem>
            <DescriptionItem label="Reported">
              {formatDateTime(complaint.reported_at ?? complaint.submitted_at)}
            </DescriptionItem>
            <DescriptionItem label="SLA due">
              {complaint.sla_due_at ? formatDateTime(complaint.sla_due_at) : 'Not set'}
            </DescriptionItem>
            <DescriptionItem label="Duplicate of">
              {complaint.is_duplicate ? (
                <Value>{complaint.duplicate_of_reference}</Value>
              ) : (
                'Not flagged as a duplicate'
              )}
            </DescriptionItem>
          </DescriptionList>

          {clarification_question || clarification_response ? (
            <div className="rounded-lg border border-[var(--border)] bg-[var(--secondary)]/40 p-4 text-sm">
              <p className="font-medium">Citizen clarification exchange</p>
              {clarification_question ? (
                <p className="mt-1 text-[var(--muted-foreground)]">
                  Question: {clarification_question}
                </p>
              ) : null}
              {clarification_response ? (
                <p className="mt-1">
                  Reply: {clarification_response}{' '}
                  {clarification_responded_at ? (
                    <span className="text-xs text-[var(--muted-foreground)]">
                      ({formatDateTime(clarification_responded_at)})
                    </span>
                  ) : null}
                </p>
              ) : (
                <p className="mt-1 text-xs text-[var(--warning)]">Awaiting citizen response</p>
              )}
            </div>
          ) : null}
        </CardContent>
      </Card>

      <Tabs value={tab} onValueChange={(value) => setTab(value as TabValue)} id="officer-detail">
        <TabsList>
          <TabsTrigger value="analysis">AI analysis</TabsTrigger>
          <TabsTrigger value="duplicates">Duplicates ({dupCount})</TabsTrigger>
          <TabsTrigger value="evidence">Evidence ({evidence.length})</TabsTrigger>
          <TabsTrigger value="routing">Routing</TabsTrigger>
          <TabsTrigger value="resolution">Lifecycle & Resolution</TabsTrigger>
          <TabsTrigger value="escalations">Escalations</TabsTrigger>
          <TabsTrigger value="audit">History</TabsTrigger>
        </TabsList>

        <TabsContent value="analysis" className="space-y-5">
          <IntakePanel intake={intake} originalText={original_text} />

          {normalized_text && normalized_text !== original_text ? (
            <Alert tone="info" title="Normalised text on file">
              {normalized_text}
            </Alert>
          ) : null}

          <ClassificationPanel
            classification={classification}
            approvedDepartment={approvedDepartment}
          />
        </TabsContent>

        <TabsContent value="duplicates">
          <DuplicateReviewPanel
            page={duplicates.data}
            isLoading={duplicates.isLoading}
            error={duplicates.error}
            onRetry={duplicates.reload}
            onDecide={decideDuplicate}
          />
        </TabsContent>

        <TabsContent value="evidence">
          <EvidencePanel evidence={evidence} canReview={canDecide} onReview={reviewEvidence} />
        </TabsContent>

        <TabsContent value="routing">
          <RoutingApprovalPanel
            recommendation={recommended_department}
            assignments={assignments}
            approvedDepartment={approvedDepartment}
            departments={departments}
            complaintStatus={complaint.status}
            onDecide={decideRouting}
            canDecide={canDecide}
          />
        </TabsContent>

        <TabsContent value="resolution">
          <ResolutionPanel
            resolution={resolution}
            complaintStatus={complaint.status}
            resolutionNotes={resolution_notes}
            resolvedAt={resolved_at}
            closedAt={closed_at}
            feedback={feedback}
            canDecide={canDecide}
            onUpdateStatus={updateStatus}
          />
        </TabsContent>

        <TabsContent value="escalations" className="space-y-5">
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <CardTitle>Complaint escalations</CardTitle>
                <AlertOctagon className="size-4 text-[var(--warning)]" />
              </div>
              <CardDescription>
                View existing escalation records or request a manual escalation for admin approval.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-5">
              {escalationsState.isLoading ? (
                <LoadingState label="Loading escalations" />
              ) : escalationsState.error ? (
                <ErrorState error={escalationsState.error} onRetry={escalationsState.reload} />
              ) : !escalationsState.data || escalationsState.data.items.length === 0 ? (
                <EmptyState
                  title="No escalation records"
                  description="No SLA or manual escalations have been raised for this complaint."
                />
              ) : (
                <ul className="space-y-3">
                  {escalationsState.data.items.map((esc) => (
                    <li
                      key={esc.escalation_id}
                      className="space-y-1.5 rounded-lg border border-[var(--border)] p-4 text-sm"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-medium">
                          Level {esc.level} · {humanize(esc.trigger)}
                        </span>
                        <Badge
                          tone={
                            esc.status === 'executed' || esc.status === 'approved'
                              ? 'success'
                              : esc.status === 'rejected'
                                ? 'danger'
                                : 'warning'
                          }
                        >
                          {humanize(esc.status)}
                        </Badge>
                      </div>
                      <p>{esc.reason}</p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        Created {formatDateTime(esc.escalated_at)}
                        {esc.escalated_to_department_code
                          ? ` · Target dept ${esc.escalated_to_department_code}`
                          : ''}
                      </p>
                    </li>
                  ))}
                </ul>
              )}

              {canDecide &&
              complaint.status !== 'closed' &&
              complaint.status !== 'rejected' &&
              complaint.status !== 'duplicate' ? (
                <form
                  onSubmit={handleCreateEscalation}
                  className="space-y-4 border-t border-[var(--border)] pt-4"
                >
                  <p className="text-sm font-medium">Request manual escalation</p>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <Label htmlFor="esc-level">Escalation level (1–5)</Label>
                      <Input
                        id="esc-level"
                        type="number"
                        min={1}
                        max={5}
                        value={escLevel}
                        onChange={(event) => setEscLevel(event.target.value)}
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="esc-dept">Target department (optional)</Label>
                      <Select
                        id="esc-dept"
                        value={escTargetDept}
                        onChange={(event) => setEscTargetDept(event.target.value)}
                      >
                        <option value="">Same / supervisor review</option>
                        {departments.map((d) => (
                          <option key={d.department_id} value={d.code}>
                            {d.code} — {d.name}
                          </option>
                        ))}
                      </Select>
                    </div>
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="esc-reason">Escalation reason</Label>
                    <Textarea
                      id="esc-reason"
                      rows={3}
                      value={escReason}
                      placeholder="Explain why supervisor/admin escalation is needed..."
                      onChange={(event) => setEscReason(event.target.value)}
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label htmlFor="esc-action">Recommended action (optional)</Label>
                    <Input
                      id="esc-action"
                      value={escAction}
                      onChange={(event) => setEscAction(event.target.value)}
                    />
                  </div>
                  {escError ? <FieldMessage tone="error">{escError}</FieldMessage> : null}
                  <Button type="submit" variant="outline" disabled={escPending}>
                    {escPending ? 'Submitting...' : 'Create escalation request'}
                  </Button>
                </form>
              ) : null}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="audit" className="space-y-5">
          <AuditTrailPanel
            statusHistory={status_history}
            assignments={assignments}
            agentSteps={agent_steps}
            currentStatus={complaint.status}
          />
          <p className="text-xs text-[var(--muted-foreground)]">
            Last updated {formatRelative(complaint.submitted_at ?? complaint.reported_at)}.
          </p>
        </TabsContent>
      </Tabs>
    </div>
  )
}
