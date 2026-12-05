/** Administrator escalation oversight queue (`/admin/escalations`). */

import { Check, Play, X } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { adminApi } from '@/api'
import { PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { PriorityBadge, StatusBadge } from '@/components/common/badges'
import { EmptyState, ErrorState, TableSkeleton } from '@/components/common/states'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/field'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
  TableWrapper,
} from '@/components/ui/table'
import { formatDateTime } from '@/lib/format'
import { useAsyncData, useDocumentTitle } from '@/lib/hooks'
import { humanize } from '@/lib/labels'
import { ESCALATION_STATUSES } from '@/types'
import type { EscalationStatus } from '@/types'

const LIMIT = 25

export default function AdminEscalationsPage() {
  useDocumentTitle('Escalation oversight')
  const [statusFilter, setStatusFilter] = useState<'' | EscalationStatus>('')
  const [offset, setOffset] = useState(0)
  const [reasonDrafts, setReasonDrafts] = useState<Record<string, string>>({})
  const [pendingId, setPendingId] = useState<string | null>(null)
  const [errMsg, setErrMsg] = useState<string | null>(null)

  const { data, error, isLoading, reload } = useAsyncData(
    () =>
      adminApi.listEscalations({
        status: statusFilter || undefined,
        limit: LIMIT,
        offset,
      }),
    [statusFilter, offset],
  )

  const decide = async (
    escalationId: string,
    decision: 'approve' | 'reject' | 'execute',
  ) => {
    setPendingId(escalationId)
    setErrMsg(null)
    try {
      await adminApi.decideEscalation(escalationId, {
        decision,
        reason: reasonDrafts[escalationId]?.trim() || null,
      })
      toast.success(`Escalation ${decision}d`)
      reload()
    } catch (failure) {
      setErrMsg(failure instanceof Error ? failure.message : 'Could not update escalation.')
    } finally {
      setPendingId(null)
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration"
        title="Escalation oversight"
        description="Review SLA breach alerts and officer escalation requests. Only human approval or execution advances an escalation."
      />

      {errMsg ? <Alert tone="danger">{errMsg}</Alert> : null}

      <Card>
        <CardContent className="flex flex-wrap items-end gap-4 p-4">
          <div className="w-60 space-y-1.5">
            <Label htmlFor="esc-filter">Escalation status</Label>
            <Select
              id="esc-filter"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value as '' | EscalationStatus)
                setOffset(0)
              }}
            >
              <option value="">All statuses</option>
              {ESCALATION_STATUSES.map((s) => (
                <option key={s} value={s}>
                  {humanize(s)}
                </option>
              ))}
            </Select>
          </div>
        </CardContent>
      </Card>

      {isLoading ? (
        <TableSkeleton rows={6} />
      ) : error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : !data || data.items.length === 0 ? (
        <Card>
          <EmptyState
            title="No escalations matching filter"
            description="No escalation records were found for this filter."
          />
        </Card>
      ) : (
        <TableWrapper>
          <Table>
            <TableHead>
              <TableRow>
                <TableHeaderCell>Complaint</TableHeaderCell>
                <TableHeaderCell>Level / Trigger</TableHeaderCell>
                <TableHeaderCell>Escalation status</TableHeaderCell>
                <TableHeaderCell>Reason</TableHeaderCell>
                <TableHeaderCell>Admin decision</TableHeaderCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {data.items.map((esc) => {
                const locked =
                  esc.status === 'executed' ||
                  esc.status === 'rejected' ||
                  esc.status === 'cancelled'
                return (
                  <TableRow key={esc.escalation_id}>
                    <TableCell>
                      <Link
                        to={`/officer/complaints/${esc.complaint_id}`}
                        className="font-medium text-[var(--primary)] hover:underline"
                      >
                        {esc.complaint_reference_id}
                      </Link>
                      <div className="mt-1 flex flex-wrap gap-1.5">
                        <StatusBadge status={esc.complaint_status} />
                        <PriorityBadge priority={esc.complaint_priority} />
                      </div>
                    </TableCell>
                    <TableCell>
                      <p className="font-medium">Level {esc.escalation_level}</p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        {humanize(esc.trigger)}
                      </p>
                      <p className="text-xs text-[var(--muted-foreground)]">
                        {formatDateTime(esc.created_at)}
                      </p>
                    </TableCell>
                    <TableCell>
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
                    </TableCell>
                    <TableCell className="max-w-sm text-sm">{esc.reason}</TableCell>
                    <TableCell>
                      {locked ? (
                        <span className="text-xs text-[var(--muted-foreground)]">
                          Finalized {formatDateTime(esc.executed_at ?? esc.approved_at)}
                        </span>
                      ) : (
                        <div className="space-y-2">
                          <Input
                            placeholder="Optional decision note"
                            value={reasonDrafts[esc.escalation_id] ?? ''}
                            onChange={(e) =>
                              setReasonDrafts((prev) => ({
                                ...prev,
                                [esc.escalation_id]: e.target.value,
                              }))
                            }
                          />
                          <div className="flex flex-wrap gap-1.5">
                            {esc.status !== 'approved' ? (
                              <Button
                                size="sm"
                                variant="success"
                                disabled={pendingId === esc.escalation_id}
                                onClick={() => decide(esc.escalation_id, 'approve')}
                              >
                                <Check className="size-3.5" /> Approve
                              </Button>
                            ) : null}
                            <Button
                              size="sm"
                              variant="default"
                              disabled={pendingId === esc.escalation_id}
                              onClick={() => decide(esc.escalation_id, 'execute')}
                            >
                              <Play className="size-3.5" /> Execute
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={pendingId === esc.escalation_id}
                              onClick={() => decide(esc.escalation_id, 'reject')}
                            >
                              <X className="size-3.5" /> Reject
                            </Button>
                          </div>
                        </div>
                      )}
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
          <Pagination
            total={data.total}
            limit={data.limit}
            offset={data.offset}
            onChange={setOffset}
          />
        </TableWrapper>
      )}
    </div>
  )
}
