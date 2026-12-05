/**
 * Resolution guidance and officer lifecycle controls.
 *
 * Keeps the AI resolution draft strictly separated as advisory guidance, while
 * giving the officer an explicit audited status transition and resolution form.
 */

import { useState } from 'react'
import type { FormEvent } from 'react'

import { EvidenceUploader } from '@/components/citizen/EvidenceUploader'
import { AdvisoryNotice } from '@/components/common/AdvisoryNotice'
import { DescriptionItem, DescriptionList, Value } from '@/components/common/DescriptionList'
import { AiSuggestionBadge, StatusBadge } from '@/components/common/badges'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { FieldMessage, Input, Label, Select, Textarea } from '@/components/ui/field'
import { readFileAsBase64 } from '@/lib/evidence'
import type { SelectedPhoto } from '@/lib/evidence'
import { formatDateTime, formatPercent } from '@/lib/format'
import { humanize, statusLabel } from '@/lib/labels'
import type {
  ComplaintStatus,
  OfficerFeedbackItem,
  OfficerStatusUpdateRequest,
  ResolutionRecommendation,
} from '@/types'

const ALLOWED_NEXT_STATUSES: Record<ComplaintStatus, ComplaintStatus[]> = {
  submitted: [
    'under_review',
    'awaiting_clarification',
    'awaiting_approval',
    'in_progress',
    'escalated',
    'rejected',
  ],
  awaiting_clarification: ['under_review', 'awaiting_approval', 'in_progress', 'escalated', 'rejected'],
  under_review: [
    'awaiting_clarification',
    'awaiting_approval',
    'in_progress',
    'resolved',
    'escalated',
    'rejected',
  ],
  awaiting_approval: [
    'under_review',
    'awaiting_clarification',
    'in_progress',
    'escalated',
    'rejected',
  ],
  assigned: ['in_progress', 'awaiting_clarification', 'under_review', 'resolved', 'escalated', 'rejected'],
  in_progress: ['awaiting_clarification', 'resolved', 'escalated', 'rejected'],
  escalated: ['under_review', 'in_progress', 'resolved', 'rejected'],
  resolved: ['closed', 'in_progress'],
  closed: [],
  rejected: [],
  duplicate: [],
}

export function ResolutionPanel({
  resolution,
  complaintStatus,
  resolutionNotes,
  resolvedAt,
  closedAt,
  feedback,
  canDecide,
  onUpdateStatus,
}: {
  resolution: ResolutionRecommendation | null
  complaintStatus: ComplaintStatus
  resolutionNotes: string | null
  resolvedAt: string | null
  closedAt: string | null
  feedback: OfficerFeedbackItem | null
  canDecide: boolean
  onUpdateStatus: (payload: OfficerStatusUpdateRequest) => Promise<void>
}) {
  const nextOptions = ALLOWED_NEXT_STATUSES[complaintStatus] ?? []
  const [targetStatus, setTargetStatus] = useState<ComplaintStatus | ''>(nextOptions[0] ?? '')
  const [reason, setReason] = useState('')
  const [notes, setNotes] = useState('')
  const [clarificationQuestion, setClarificationQuestion] = useState('')
  const [newResolutionNotes, setNewResolutionNotes] = useState('')
  const [proofPhotos, setProofPhotos] = useState<SelectedPhoto[]>([])
  const [pending, setPending] = useState(false)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!targetStatus) return
    if (!reason.trim()) {
      setErrorMsg('Please enter an audit reason for the status transition.')
      return
    }
    if (targetStatus === 'awaiting_clarification' && !clarificationQuestion.trim()) {
      setErrorMsg('Please enter the clarifying question for the citizen.')
      return
    }
    if (targetStatus === 'resolved' && !newResolutionNotes.trim()) {
      setErrorMsg('Please enter the resolution summary notes.')
      return
    }

    setPending(true)
    setErrorMsg(null)
    try {
      let resolutionEvidence: OfficerStatusUpdateRequest['resolution_evidence'] = null
      if (targetStatus === 'resolved' && proofPhotos.length > 0) {
        const photo = proofPhotos[0]
        resolutionEvidence = {
          file_name: photo.file.name,
          content_base64: await readFileAsBase64(photo.file),
          content_type: photo.file.type || null,
        }
      }
      await onUpdateStatus({
        target_status: targetStatus,
        reason: reason.trim(),
        notes: notes.trim() || null,
        clarification_question:
          targetStatus === 'awaiting_clarification' ? clarificationQuestion.trim() : null,
        resolution_notes: targetStatus === 'resolved' ? newResolutionNotes.trim() : null,
        resolution_evidence: resolutionEvidence,
      })
      proofPhotos.forEach((p) => URL.revokeObjectURL(p.previewUrl))
      setProofPhotos([])
      setReason('')
      setNotes('')
      setClarificationQuestion('')
      setNewResolutionNotes('')
      setTargetStatus('')
    } catch (failure) {
      setErrorMsg(failure instanceof Error ? failure.message : 'Status update failed.')
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Officer lifecycle & resolution</CardTitle>
            <StatusBadge status={complaintStatus} />
          </div>
          <CardDescription>
            Record official status transitions, request citizen clarification, or resolve and close
            this complaint with a permanent audit entry.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          {resolutionNotes ? (
            <Alert tone="success" title="Recorded resolution summary">
              <p className="whitespace-pre-wrap">{resolutionNotes}</p>
              {resolvedAt ? (
                <p className="mt-1 text-xs">Resolved {formatDateTime(resolvedAt)}</p>
              ) : null}
              {closedAt ? <p className="text-xs">Closed {formatDateTime(closedAt)}</p> : null}
            </Alert>
          ) : null}

          {feedback ? (
            <Alert tone="info" title={`Citizen feedback: ${feedback.rating} / 5`}>
              <p>{feedback.comment ?? 'No written comment provided.'}</p>
              <p className="mt-1 text-xs">
                Submitted {formatDateTime(feedback.submitted_at)}
                {feedback.would_reopen ? ' · Citizen requested follow-up' : ''}
              </p>
            </Alert>
          ) : null}

          {!canDecide ? (
            <p className="text-sm text-[var(--muted-foreground)]">
              Read-only view: officer role required to change complaint status.
            </p>
          ) : nextOptions.length === 0 ? (
            <Alert tone="info" title="Terminal status">
              Complaints in {statusLabel(complaintStatus).toLowerCase()} status cannot transition
              further.
            </Alert>
          ) : (
            <form onSubmit={handleSubmit} className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="officer-next-status">Next status</Label>
                  <Select
                    id="officer-next-status"
                    value={targetStatus}
                    onChange={(event) =>
                      setTargetStatus(event.target.value as '' | ComplaintStatus)
                    }
                  >
                    <option value="">Select next status...</option>
                    {nextOptions.map((st) => (
                      <option key={st} value={st}>
                        {statusLabel(st)}
                      </option>
                    ))}
                  </Select>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="officer-status-reason">Audit reason</Label>
                  <Input
                    id="officer-status-reason"
                    value={reason}
                    placeholder="Why is this status changing?"
                    onChange={(event) => setReason(event.target.value)}
                  />
                </div>
              </div>

              {targetStatus === 'awaiting_clarification' ? (
                <div className="space-y-1.5">
                  <Label htmlFor="officer-clarification-q">Question for citizen</Label>
                  <Textarea
                    id="officer-clarification-q"
                    rows={3}
                    value={clarificationQuestion}
                    placeholder="Ask the citizen for exact location, landmark, or photo details..."
                    onChange={(event) => setClarificationQuestion(event.target.value)}
                  />
                </div>
              ) : null}

              {targetStatus === 'resolved' ? (
                <div className="space-y-4 rounded-lg border border-[var(--border)] p-4">
                  <div className="space-y-1.5">
                    <Label htmlFor="officer-resolution-notes">Resolution summary notes</Label>
                    <Textarea
                      id="officer-resolution-notes"
                      rows={4}
                      value={newResolutionNotes}
                      placeholder="Describe the field work completed and verification outcome..."
                      onChange={(event) => setNewResolutionNotes(event.target.value)}
                    />
                  </div>
                  <div className="space-y-2">
                    <Label>Optional resolution proof image</Label>
                    <EvidenceUploader
                      photos={proofPhotos}
                      onChange={(items) => setProofPhotos(items.slice(0, 1))}
                      disabled={pending}
                    />
                  </div>
                </div>
              ) : null}

              <div className="space-y-1.5">
                <Label htmlFor="officer-status-notes">Internal work notes (optional)</Label>
                <Textarea
                  id="officer-status-notes"
                  rows={2}
                  value={notes}
                  placeholder="Optional internal field notes..."
                  onChange={(event) => setNotes(event.target.value)}
                />
              </div>

              {errorMsg ? <FieldMessage tone="error">{errorMsg}</FieldMessage> : null}

              <Button type="submit" disabled={pending || !targetStatus}>
                {pending ? 'Recording transition...' : 'Update status'}
              </Button>
            </form>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>AI resolution guidance</CardTitle>
            <AiSuggestionBadge />
          </div>
          <CardDescription>
            Advisory steps for resolving this complaint. Nothing here has been applied.
          </CardDescription>
        </CardHeader>

        <CardContent className="space-y-5">
          {!resolution ? (
            <Alert tone="info" title="No resolution guidance has been recorded">
              The resolution agent produced no guidance for this complaint, so it must be handled
              without one.
            </Alert>
          ) : (
            <>
              <Alert tone="warning" title="Guidance only - an officer must act">
                <p>{resolution.sla_disclaimer}</p>
                <p className="mt-1 text-xs">
                  No official status has been changed. This is a recommendation an officer must
                  review and action.
                </p>
              </Alert>

              <DescriptionList columns={2}>
                <DescriptionItem label="Guideline">
                  <Value>{resolution.guideline_title ?? resolution.guideline_code}</Value>
                  {resolution.guideline_title && resolution.guideline_code ? (
                    <span className="text-[var(--muted-foreground)]">
                      {' '}
                      ({resolution.guideline_code})
                    </span>
                  ) : null}
                </DescriptionItem>
                <DescriptionItem label="Department">
                  <Value>{resolution.department_code}</Value>
                </DescriptionItem>
                <DescriptionItem label="Service target">
                  {resolution.sla_hours === null ? (
                    <span className="text-[var(--muted-foreground)]">No SLA recorded</span>
                  ) : (
                    <>
                      <span className="font-medium">Prototype SLA {resolution.sla_hours}h</span>{' '}
                      <Badge tone={resolution.sla_is_verified ? 'success' : 'warning'}>
                        {resolution.sla_is_verified ? 'Verified' : 'Unverified'}
                      </Badge>
                    </>
                  )}
                </DescriptionItem>
                <DescriptionItem label="Confidence">
                  {formatPercent(resolution.confidence)}
                </DescriptionItem>
              </DescriptionList>

              {resolution.sla_note ? (
                <p className="text-xs text-[var(--muted-foreground)]">
                  SLA note: {resolution.sla_note}
                </p>
              ) : null}

              <div className="grid gap-4 sm:grid-cols-2">
                <LabelledList label="Resolution steps" items={resolution.resolution_steps} />
                <LabelledList label="Suggested next steps" items={resolution.suggested_next_steps} />
                <LabelledList label="Completed actions" items={resolution.completed_actions} />
                <LabelledList label="Required evidence" items={resolution.required_evidence} />
                <LabelledList label="Missing evidence" items={resolution.missing_evidence} />
              </div>

              {resolution.requires_human_review ? (
                <Alert tone="warning" title="Flagged for human review">
                  <Value>{resolution.review_reason}</Value>
                </Alert>
              ) : null}

              {resolution.rationale ? (
                <div className="space-y-1.5">
                  <p className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
                    Rationale
                  </p>
                  <p className="text-sm leading-relaxed">{resolution.rationale}</p>
                </div>
              ) : null}

              {resolution.citizen_response_template ? (
                <details className="rounded-lg border border-[var(--border)] p-3 text-sm">
                  <summary className="cursor-pointer text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
                    Suggested citizen reply (draft)
                  </summary>
                  <p className="mt-2 whitespace-pre-wrap leading-relaxed">
                    {resolution.citizen_response_template}
                  </p>
                  <p className="mt-2 text-xs text-[var(--muted-foreground)]">
                    Draft only - nothing has been sent to the citizen.
                  </p>
                </details>
              ) : null}

              {Object.keys(resolution.escalation_matrix).length > 0 ? (
                <details className="rounded-lg border border-[var(--border)] p-3 text-sm">
                  <summary className="cursor-pointer text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
                    Escalation matrix
                  </summary>
                  <dl className="mt-2 space-y-1">
                    {Object.entries(resolution.escalation_matrix).map(([key, value]) => (
                      <div key={key} className="flex justify-between gap-4">
                        <dt className="text-[var(--muted-foreground)]">{humanize(key)}</dt>
                        <dd className="text-right font-medium">{String(value)}</dd>
                      </div>
                    ))}
                  </dl>
                </details>
              ) : null}

              <AdvisoryNotice
                notice="This guidance is advisory and has not been applied. An officer must decide what, if anything, to action."
                provenance={resolution.provenance}
              />
            </>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

function LabelledList({ label, items }: { label: string; items: string[] }) {
  return (
    <div className="space-y-2">
      <p className="text-xs font-medium uppercase tracking-wide text-[var(--muted-foreground)]">
        {label}
      </p>
      {items.length === 0 ? (
        <p className="text-sm text-[var(--muted-foreground)]">None recorded.</p>
      ) : (
        <ul className="list-disc space-y-1 pl-4 text-sm">
          {items.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      )}
    </div>
  )
}
