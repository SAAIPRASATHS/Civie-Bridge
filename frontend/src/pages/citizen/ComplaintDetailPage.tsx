/**
 * A single complaint, as the citizen sees it.
 *
 * Supports clarification replies, post-submit evidence attachment, authenticated
 * evidence previews, resolution details, and post-resolution satisfaction feedback.
 */

import { ArrowLeft, Star, Upload } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { toast } from 'sonner'

import { ApiError, citizenApi } from '@/api'
import { ComplaintTimeline } from '@/components/citizen/ComplaintTimeline'
import { EvidenceUploader } from '@/components/citizen/EvidenceUploader'
import { AdvisoryNotice } from '@/components/common/AdvisoryNotice'
import { DescriptionItem, DescriptionList, Value } from '@/components/common/DescriptionList'
import { PageHeader } from '@/components/common/PageHeader'
import { CategoryBadge, LanguageBadge, PriorityBadge, StatusBadge } from '@/components/common/badges'
import { EmptyState, ErrorState, LoadingState } from '@/components/common/states'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card'
import { FieldMessage, Label, Textarea } from '@/components/ui/field'
import { toEvidencePayload } from '@/lib/evidence'
import type { SelectedPhoto } from '@/lib/evidence'
import { formatDateTime } from '@/lib/format'
import { useAsyncData, useDocumentTitle } from '@/lib/hooks'
import { humanize } from '@/lib/labels'

export default function ComplaintDetailPage() {
  useDocumentTitle('Complaint detail')
  const { referenceId } = useParams()

  const { data, error, isLoading, reload } = useAsyncData(
    () =>
      referenceId
        ? citizenApi.getMine(referenceId)
        : Promise.reject(new Error('No complaint reference was provided.')),
    [referenceId],
  )

  const [clarifyText, setClarifyText] = useState('')
  const [clarifyPending, setClarifyPending] = useState(false)
  const [clarifyError, setClarifyError] = useState<string | null>(null)

  const [newPhotos, setNewPhotos] = useState<SelectedPhoto[]>([])
  const [uploadPending, setUploadPending] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)

  const [rating, setRating] = useState<number>(5)
  const [feedbackComment, setFeedbackComment] = useState('')
  const [wouldReopen, setWouldReopen] = useState(false)
  const [feedbackPending, setFeedbackPending] = useState(false)
  const [feedbackError, setFeedbackError] = useState<string | null>(null)

  if (isLoading) return <LoadingState label="Loading your complaint" />

  if (error) {
    if (error instanceof ApiError && error.kind === 'not_found') {
      return (
        <div className="space-y-4">
          <ErrorState error={error} title="That complaint could not be found" />
          <p className="text-sm text-[var(--muted-foreground)]">
            Citizens can only view complaints submitted from their own account. Check the reference
            number, or return to your complaint list.
          </p>
          <Button variant="outline" asChild>
            <Link to="/app/complaints">
              <ArrowLeft className="size-4" /> Back to my complaints
            </Link>
          </Button>
        </div>
      )
    }
    return <ErrorState error={error} onRetry={reload} />
  }

  if (!data) return null

  const {
    complaint,
    original_text,
    clarification_response,
    clarification_responded_at,
    resolution_notes,
    resolved_at,
    closed_at,
    feedback,
    status_history,
    evidence,
    suggestion_notice,
  } = data

  const isTerminal =
    complaint.status === 'closed' ||
    complaint.status === 'rejected' ||
    complaint.status === 'duplicate'

  const canReplyClarification =
    !isTerminal &&
    complaint.status !== 'resolved' &&
    (complaint.needs_clarification || complaint.status === 'awaiting_clarification')

  const canGiveFeedback =
    (complaint.status === 'resolved' || complaint.status === 'closed') && feedback === null

  const handleClarifySubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!referenceId || !clarifyText.trim()) {
      setClarifyError('Please write your response before submitting.')
      return
    }
    setClarifyPending(true)
    setClarifyError(null)
    try {
      await citizenApi.submitClarification(referenceId, { response_text: clarifyText.trim() })
      setClarifyText('')
      toast.success('Clarification response sent')
      reload()
    } catch (failure) {
      setClarifyError(failure instanceof Error ? failure.message : 'Could not send clarification.')
    } finally {
      setClarifyPending(false)
    }
  }

  const handleEvidenceUpload = async () => {
    if (!referenceId || newPhotos.length === 0) return
    setUploadPending(true)
    setUploadError(null)
    try {
      const payloads = await toEvidencePayload(newPhotos)
      for (const payload of payloads) {
        await citizenApi.uploadEvidence(referenceId, payload)
      }
      newPhotos.forEach((p) => URL.revokeObjectURL(p.previewUrl))
      setNewPhotos([])
      toast.success('Evidence uploaded')
      reload()
    } catch (failure) {
      setUploadError(failure instanceof Error ? failure.message : 'Could not upload evidence.')
    } finally {
      setUploadPending(false)
    }
  }

  const handleFeedbackSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!referenceId) return
    setFeedbackPending(true)
    setFeedbackError(null)
    try {
      await citizenApi.submitFeedback(referenceId, {
        rating,
        comment: feedbackComment.trim() || null,
        would_reopen: wouldReopen,
      })
      toast.success('Thank you for your feedback')
      reload()
    } catch (failure) {
      setFeedbackError(failure instanceof Error ? failure.message : 'Could not record feedback.')
    } finally {
      setFeedbackPending(false)
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <Link
          to="/app/complaints"
          className="inline-flex items-center gap-1.5 text-sm text-[var(--muted-foreground)] transition-colors hover:text-[var(--foreground)]"
        >
          <ArrowLeft className="size-4" /> Back to my complaints
        </Link>
      </div>

      <PageHeader
        eyebrow="Complaint"
        title={complaint.title ? `${complaint.reference_id} — ${complaint.title}` : complaint.reference_id}
        description="The official record of this complaint, including your original words and every recorded status change."
        actions={<StatusBadge status={complaint.status} />}
      />

      {canReplyClarification ? (
        <Card className="border-[var(--warning)]">
          <CardHeader>
            <CardTitle>Clarification requested</CardTitle>
            <CardDescription>
              {complaint.clarification_question ??
                'The reviewing officer has asked for more information before proceeding.'}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleClarifySubmit} className="space-y-4">
              <div className="space-y-1.5">
                <Label htmlFor="clarification-reply">Your reply</Label>
                <Textarea
                  id="clarification-reply"
                  rows={4}
                  value={clarifyText}
                  onChange={(event) => setClarifyText(event.target.value)}
                  placeholder="Provide the requested detail here..."
                />
                {clarifyError ? <FieldMessage tone="error">{clarifyError}</FieldMessage> : null}
              </div>
              <Button type="submit" disabled={clarifyPending}>
                {clarifyPending ? 'Sending...' : 'Send clarification'}
              </Button>
            </form>
          </CardContent>
        </Card>
      ) : clarification_response ? (
        <Alert tone="info" title="Your clarification reply on file">
          <p>{clarification_response}</p>
          {clarification_responded_at ? (
            <p className="mt-1 text-xs">Sent {formatDateTime(clarification_responded_at)}</p>
          ) : null}
        </Alert>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Recorded details</CardTitle>
          <CardDescription>The facts stored against this complaint.</CardDescription>
        </CardHeader>
        <CardContent>
          <DescriptionList columns={2}>
            <DescriptionItem label="Status">
              <StatusBadge status={complaint.status} />
            </DescriptionItem>
            <DescriptionItem label="Category">
              <CategoryBadge category={complaint.category} />
            </DescriptionItem>
            <DescriptionItem label="Priority">
              <PriorityBadge priority={complaint.priority} />
            </DescriptionItem>
            <DescriptionItem label="Assigned department">
              <Value>{complaint.department_name ?? complaint.department_code}</Value>
            </DescriptionItem>
            <DescriptionItem label="Language">
              <LanguageBadge language={complaint.language} />
            </DescriptionItem>
            <DescriptionItem label="Ward">
              <Value>{complaint.ward}</Value>
            </DescriptionItem>
            <DescriptionItem label="Location">
              <Value>{complaint.location_text}</Value>
            </DescriptionItem>
            <DescriptionItem label="Submitted">
              {formatDateTime(complaint.submitted_at)}
            </DescriptionItem>
            {resolved_at ? (
              <DescriptionItem label="Resolved at">{formatDateTime(resolved_at)}</DescriptionItem>
            ) : null}
            {closed_at ? (
              <DescriptionItem label="Closed at">{formatDateTime(closed_at)}</DescriptionItem>
            ) : null}
            {complaint.is_duplicate ? (
              <DescriptionItem label="Duplicate of">
                <Value>{complaint.duplicate_of_reference}</Value>
              </DescriptionItem>
            ) : null}
          </DescriptionList>
        </CardContent>
      </Card>

      {resolution_notes ? (
        <Card>
          <CardHeader>
            <CardTitle>Officer resolution summary</CardTitle>
            <CardDescription>Recorded when the officer resolved this complaint.</CardDescription>
          </CardHeader>
          <CardContent>
            <p className="whitespace-pre-wrap text-sm leading-relaxed">{resolution_notes}</p>
          </CardContent>
        </Card>
      ) : null}

      {feedback ? (
        <Card>
          <CardHeader>
            <CardTitle>Your satisfaction feedback</CardTitle>
            <CardDescription>Submitted {formatDateTime(feedback.submitted_at)}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            <p className="font-medium">
              Rating: {feedback.rating} / 5 {feedback.would_reopen ? '· Requested reopen follow-up' : ''}
            </p>
            {feedback.comment ? <p className="text-[var(--muted-foreground)]">{feedback.comment}</p> : null}
          </CardContent>
        </Card>
      ) : canGiveFeedback ? (
        <Card>
          <CardHeader>
            <CardTitle>Rate the resolution</CardTitle>
            <CardDescription>
              Let the municipal team know how satisfied you are with how this complaint was resolved.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleFeedbackSubmit} className="space-y-4">
              <div className="space-y-2">
                <Label>Satisfaction rating (1 to 5)</Label>
                <div className="flex flex-wrap gap-2">
                  {[1, 2, 3, 4, 5].map((value) => (
                    <Button
                      key={value}
                      type="button"
                      size="sm"
                      variant={rating === value ? 'default' : 'outline'}
                      onClick={() => setRating(value)}
                    >
                      <Star className="size-3.5" /> {value}
                    </Button>
                  ))}
                </div>
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="feedback-comment">Comments (optional)</Label>
                <Textarea
                  id="feedback-comment"
                  rows={3}
                  value={feedbackComment}
                  onChange={(event) => setFeedbackComment(event.target.value)}
                  placeholder="Share any comments about the resolution quality or timeliness."
                />
              </div>

              <label className="flex cursor-pointer items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={wouldReopen}
                  onChange={(event) => setWouldReopen(event.target.checked)}
                />
                The issue is not completely fixed and needs follow-up
              </label>

              {feedbackError ? <Alert tone="danger">{feedbackError}</Alert> : null}

              <Button type="submit" disabled={feedbackPending}>
                {feedbackPending ? 'Saving...' : 'Submit feedback'}
              </Button>
            </form>
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Your words (verbatim)</CardTitle>
          <CardDescription>The text exactly as you submitted it.</CardDescription>
        </CardHeader>
        <CardContent>
          <blockquote className="whitespace-pre-wrap rounded-md border-l-4 border-[var(--primary)] bg-[var(--primary-subtle)] px-4 py-3 text-sm leading-relaxed">
            {original_text}
          </blockquote>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Status timeline</CardTitle>
          <CardDescription>Every recorded change to this complaint&apos;s status.</CardDescription>
        </CardHeader>
        <CardContent>
          <ComplaintTimeline events={status_history} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Evidence attachments</CardTitle>
          <CardDescription>Images attached to this complaint or uploaded during resolution.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-5">
          {evidence.length === 0 ? (
            <EmptyState
              title="No photos attached"
              description="This complaint currently has no uploaded images."
            />
          ) : (
            <ul className="space-y-4">
              {evidence.map((item) => (
                <li
                  key={item.evidence_id}
                  className="space-y-3 rounded-lg border border-[var(--border)] p-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium" title={item.file_name}>
                        {item.file_name}
                      </p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        {item.evidence_kind === 'resolution' ? 'Resolution proof · ' : ''}
                        Uploaded {formatDateTime(item.uploaded_at)}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="neutral">{humanize(item.verification_status)}</Badge>
                      {item.requires_manual_review ? (
                        <Badge tone="warning">Needs manual review</Badge>
                      ) : (
                        <Badge tone="success">Reviewed</Badge>
                      )}
                    </div>
                  </div>
                  {item.file_available && item.download_url ? (
                    <img
                      src={item.download_url}
                      alt={item.file_name}
                      className="max-h-56 rounded-md border border-[var(--border)] object-contain"
                    />
                  ) : null}
                  {item.verification_notes ? (
                    <p className="text-xs text-[var(--muted-foreground)]">{item.verification_notes}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          )}

          {!isTerminal ? (
            <div className="space-y-3 border-t border-[var(--border)] pt-4">
              <p className="text-sm font-medium">Attach additional photo evidence</p>
              <EvidenceUploader photos={newPhotos} onChange={setNewPhotos} disabled={uploadPending} />
              {uploadError ? <Alert tone="danger">{uploadError}</Alert> : null}
              {newPhotos.length > 0 ? (
                <Button type="button" onClick={handleEvidenceUpload} disabled={uploadPending}>
                  <Upload className="size-4" />{' '}
                  {uploadPending ? 'Uploading...' : `Upload ${newPhotos.length} photo(s)`}
                </Button>
              ) : null}
            </div>
          ) : null}
        </CardContent>
      </Card>

      <AdvisoryNotice
        notice={suggestion_notice}
        title="About the automated analysis"
      />
    </div>
  )
}
