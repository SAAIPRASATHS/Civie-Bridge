/**
 * Department routing review: the AI suggestion alongside officer approval,
 * rejection, and manual department/officer assignment override controls.
 */

import { ArrowRightLeft, Check, X } from 'lucide-react'
import { useState } from 'react'

import { AdvisoryNotice } from '@/components/common/AdvisoryNotice'
import { ConfirmDialog } from '@/components/common/ConfirmDialog'
import { DescriptionItem, DescriptionList, Value } from '@/components/common/DescriptionList'
import {
  AiSuggestionBadge,
  ApprovedBadge,
  AssignmentStatusBadge,
} from '@/components/common/badges'
import { EmptyState } from '@/components/common/states'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { FieldMessage, Label, Select, Textarea } from '@/components/ui/field'
import { formatDateTime, formatPercent } from '@/lib/format'
import { humanize } from '@/lib/labels'
import type {
  ComplaintStatus,
  DepartmentDirectoryItem,
  OfficerAssignmentItem,
  RoutingDecision,
  RoutingDecisionRequest,
  RoutingRecommendation,
} from '@/types'

const TERMINAL_NO_ROUTING: ComplaintStatus[] = ['resolved', 'closed', 'rejected', 'duplicate']

export function RoutingApprovalPanel({
  recommendation,
  assignments,
  approvedDepartment,
  departments = [],
  complaintStatus,
  onDecide,
  canDecide,
}: {
  recommendation: RoutingRecommendation | null
  assignments: OfficerAssignmentItem[]
  approvedDepartment: { code: string | null; name: string | null } | null
  departments?: DepartmentDirectoryItem[]
  complaintStatus: ComplaintStatus
  onDecide: (payload: RoutingDecisionRequest) => Promise<void>
  canDecide: boolean
}) {
  const [target, setTarget] = useState<RoutingDecision | null>(null)
  const [selectedDeptCode, setSelectedDeptCode] = useState<string>('')
  const [selectedOfficerId, setSelectedOfficerId] = useState<string>('')
  const [reason, setReason] = useState('')
  const [notes, setNotes] = useState('')
  const [pending, setPending] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)

  const isTerminal = TERMINAL_NO_ROUTING.includes(complaintStatus)
  const hasAiSuggestion = recommendation?.recommended_department_code != null
  const activeDepartments = departments.filter((d) => d.is_active)

  const openDialog = (decision: RoutingDecision) => {
    setTarget(decision)
    const defaultDept =
      decision === 'approve'
        ? (recommendation?.recommended_department_code ?? activeDepartments[0]?.code ?? '')
        : (approvedDepartment?.code ??
          recommendation?.recommended_department_code ??
          activeDepartments[0]?.code ??
          '')
    setSelectedDeptCode(defaultDept)
    setSelectedOfficerId('')
    setReason('')
    setNotes('')
    setFailure(null)
  }

  const chosenDepartment = activeDepartments.find((d) => d.code === selectedDeptCode)
  const availableOfficers = chosenDepartment?.officers ?? []
  const isOverride =
    target === 'reassign' ||
    (target === 'approve' &&
      Boolean(selectedDeptCode) &&
      Boolean(recommendation?.recommended_department_code) &&
      selectedDeptCode !== recommendation?.recommended_department_code)

  const confirm = async () => {
    if (!target) return
    if (target !== 'reject' && !selectedDeptCode) {
      setFailure('Select a department before confirming.')
      return
    }
    if ((target === 'reassign' || isOverride) && !reason.trim()) {
      setFailure('A written reason is required when manually overriding or reassigning.')
      return
    }
    setPending(true)
    setFailure(null)
    try {
      await onDecide({
        decision: target,
        department_code: target === 'reject' ? null : selectedDeptCode || null,
        officer_id: target === 'reject' ? null : selectedOfficerId || null,
        reason: reason.trim() || null,
        notes: notes.trim() || null,
      })
      setTarget(null)
    } catch (problem) {
      setFailure(
        problem instanceof Error ? problem.message : 'The routing decision could not be recorded.',
      )
    } finally {
      setPending(false)
    }
  }

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>Department routing & officer assignment</CardTitle>
          {recommendation ? <AiSuggestionBadge /> : null}
        </div>
        <CardDescription>
          Review the AI recommendation, approve routing with an optional officer, or manually
          override/reassign the department with a recorded justification.
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-5">
        {approvedDepartment ? (
          <Alert tone="success" title="Officer decision recorded">
            <p className="flex flex-wrap items-center gap-2">
              <ApprovedBadge />
              <span>
                Currently routed to{' '}
                <span className="font-medium">
                  {approvedDepartment.name ?? approvedDepartment.code ?? 'a department'}
                </span>
                {approvedDepartment.name && approvedDepartment.code ? (
                  <span className="text-[var(--muted-foreground)]"> ({approvedDepartment.code})</span>
                ) : null}
                .
              </span>
            </p>
          </Alert>
        ) : null}

        {recommendation ? (
          <div className="space-y-4 rounded-lg border border-[var(--border)] p-4">
            <div className="space-y-1">
              <p className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
                AI-recommended department
              </p>
              <p className="text-sm">
                <span className="font-medium">
                  <Value>{recommendation.recommended_department_name}</Value>
                </span>
                {recommendation.recommended_department_code ? (
                  <span className="text-[var(--muted-foreground)]">
                    {' '}
                    ({recommendation.recommended_department_code})
                  </span>
                ) : null}
              </p>
              <p className="text-xs text-[var(--muted-foreground)]">
                Confidence {formatPercent(recommendation.confidence)} · Routing source{' '}
                {humanize(recommendation.routing_source)}
              </p>
            </div>

            {recommendation.matched_rules.length > 0 ? (
              <div className="space-y-2">
                <p className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
                  Matched routing rules
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {recommendation.matched_rules.map((rule) => (
                    <Badge key={rule} tone="info">
                      {humanize(rule)}
                    </Badge>
                  ))}
                </div>
              </div>
            ) : null}

            {recommendation.is_prototype_data ? (
              <Alert tone="info" title="Prototype department directory">
                The directory this routing was drawn from is prototype data, so the suggested
                department is illustrative rather than a confirmed official destination.
              </Alert>
            ) : null}

            <DescriptionList columns={3}>
              <DescriptionItem label="Ward">
                <Value>{recommendation.ward}</Value>
              </DescriptionItem>
              <DescriptionItem label="Location">
                <Value>{recommendation.location_text}</Value>
              </DescriptionItem>
              <DescriptionItem label="Coordinates">
                {recommendation.has_coordinates ? 'On file' : 'Not provided'}
              </DescriptionItem>
            </DescriptionList>

            {recommendation.missing_information.length > 0 ? (
              <div className="space-y-2">
                <p className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
                  Missing information
                </p>
                <ul className="list-disc space-y-1 pl-4 text-sm">
                  {recommendation.missing_information.map((item) => (
                    <li key={item}>{humanize(item)}</li>
                  ))}
                </ul>
              </div>
            ) : null}

            {recommendation.rationale ? (
              <div className="space-y-1.5">
                <p className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
                  Rationale
                </p>
                <p className="text-sm leading-relaxed">{recommendation.rationale}</p>
              </div>
            ) : null}

            {recommendation.requires_human_review ? (
              <Alert tone="warning" title="Flagged for human review">
                <Value>{recommendation.review_reason}</Value>
              </Alert>
            ) : null}

            <AdvisoryNotice
              notice="This department is an advisory recommendation only. Nothing has been approved until an officer records a routing decision."
              provenance={recommendation.provenance}
            />
          </div>
        ) : (
          <Alert tone="info" title="No routing recommendation has been recorded">
            The routing agent produced no department suggestion for this complaint, so use manual
            department assignment below.
          </Alert>
        )}

        <div className="space-y-2">
          <div className="flex flex-wrap gap-2">
            {hasAiSuggestion &&
            complaintStatus !== 'assigned' &&
            complaintStatus !== 'in_progress' ? (
              <Button
                variant="success"
                disabled={!canDecide || isTerminal}
                onClick={() => openDialog('approve')}
              >
                <Check className="size-4" /> Approve routing
              </Button>
            ) : null}
            <Button
              variant={hasAiSuggestion ? 'outline' : 'default'}
              disabled={!canDecide || isTerminal || activeDepartments.length === 0}
              onClick={() => openDialog('reassign')}
            >
              <ArrowRightLeft className="size-4" /> Manual assign / override
            </Button>
            {hasAiSuggestion &&
            complaintStatus !== 'assigned' &&
            complaintStatus !== 'in_progress' ? (
              <Button
                variant="outline"
                disabled={!canDecide || isTerminal}
                onClick={() => openDialog('reject')}
              >
                <X className="size-4" /> Reject
              </Button>
            ) : null}
          </div>
          {!canDecide ? (
            <p className="text-xs text-[var(--muted-foreground)]">
              Only an officer can record a routing decision.
            </p>
          ) : null}
        </div>

        <div className="space-y-3">
          <p className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
            Routing decisions on file
          </p>
          {assignments.length === 0 ? (
            <EmptyState
              title="No routing decision has been recorded"
              description="No officer has approved, reassigned, or rejected a department for this complaint yet."
            />
          ) : (
            <ul className="space-y-3">
              {assignments.map((assignment) => (
                <li
                  key={assignment.assignment_id}
                  className="space-y-2 rounded-lg border border-[var(--border)] p-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-sm font-medium">
                      <Value>
                        {assignment.department_name ?? assignment.department_code ?? undefined}
                      </Value>
                      {assignment.department_name && assignment.department_code ? (
                        <span className="text-[var(--muted-foreground)]">
                          {' '}
                          ({assignment.department_code})
                        </span>
                      ) : null}
                    </span>
                    <AssignmentStatusBadge status={assignment.approval_status} />
                  </div>
                  {assignment.ai_recommended_department_code ? (
                    <p className="text-xs text-[var(--muted-foreground)]">
                      AI suggestion:{' '}
                      <span className="font-medium">
                        {assignment.ai_recommended_department_code}
                      </span>{' '}
                      ({formatPercent(assignment.ai_confidence)})
                    </p>
                  ) : null}
                  {assignment.approved_at ? (
                    <p className="text-xs text-[var(--muted-foreground)]">
                      Recorded {formatDateTime(assignment.approved_at)}
                    </p>
                  ) : null}
                  {assignment.rejection_reason ? (
                    <p className="text-sm">
                      <span className="text-[var(--muted-foreground)]">Reason: </span>
                      {assignment.rejection_reason}
                    </p>
                  ) : null}
                  {assignment.notes ? (
                    <p className="text-xs text-[var(--muted-foreground)]">
                      Notes: {assignment.notes}
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </div>
      </CardContent>

      <ConfirmDialog
        open={target !== null}
        onOpenChange={(open) => {
          if (!open) setTarget(null)
        }}
        title={
          target === 'approve'
            ? 'Approve routing decision?'
            : target === 'reassign'
              ? 'Assign or override department?'
              : 'Reject this routing?'
        }
        description={
          target === 'reject'
            ? 'Rejecting leaves the complaint unrouted. The rejection and its reason are written to the audit trail.'
            : 'Assigning records the chosen department and optional officer in complaint_assignments and updates status history.'
        }
        confirmLabel={
          target === 'approve'
            ? 'Confirm assignment'
            : target === 'reassign'
              ? 'Assign / override'
              : 'Reject routing'
        }
        tone={target === 'reject' ? 'destructive' : 'default'}
        onConfirm={confirm}
        pending={pending}
      >
        {target !== 'reject' ? (
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="routing-dept">Department</Label>
              <Select
                id="routing-dept"
                value={selectedDeptCode}
                onChange={(event) => {
                  setSelectedDeptCode(event.target.value)
                  setSelectedOfficerId('')
                }}
              >
                <option value="">Choose a department</option>
                {activeDepartments.map((dept) => (
                  <option key={dept.department_id} value={dept.code}>
                    {dept.code} — {dept.name}
                  </option>
                ))}
              </Select>
            </div>

            {availableOfficers.length > 0 ? (
              <div className="space-y-1.5">
                <Label htmlFor="routing-officer">Assign specific officer (optional)</Label>
                <Select
                  id="routing-officer"
                  value={selectedOfficerId}
                  onChange={(event) => setSelectedOfficerId(event.target.value)}
                >
                  <option value="">Department queue (no individual officer)</option>
                  {availableOfficers.map((off) => (
                    <option key={off.officer_id} value={off.officer_id}>
                      {off.full_name} ({off.employee_code} · load {off.active_load}/
                      {off.max_active_cases})
                    </option>
                  ))}
                </Select>
              </div>
            ) : null}
          </div>
        ) : null}

        <div className="space-y-1.5">
          <Label htmlFor="routing-reason">
            Reason {isOverride ? '(required for manual override)' : '(recorded)'}
          </Label>
          <Textarea
            id="routing-reason"
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="e.g. Verified jurisdiction with ward supervisor"
            className="min-h-20"
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="routing-notes">Notes (optional)</Label>
          <Textarea
            id="routing-notes"
            value={notes}
            onChange={(event) => setNotes(event.target.value)}
            className="min-h-16"
          />
        </div>
        {failure ? <FieldMessage tone="error">{failure}</FieldMessage> : null}
      </ConfirmDialog>
    </Card>
  )
}
