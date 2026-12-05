/**
 * The complaint queue with full server-side filters, date range, and sorting.
 */

import { Search, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { officerApi } from '@/api'
import { PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { CategoryBadge, PriorityBadge, StatusBadge } from '@/components/common/badges'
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
import { formatDate, formatRelative } from '@/lib/format'
import { useAsyncData, useDocumentTitle } from '@/lib/hooks'
import { categoryLabel, languageLabel, priorityLabel, statusLabel } from '@/lib/labels'
import {
  COMPLAINT_CATEGORIES,
  COMPLAINT_LANGUAGES,
  COMPLAINT_PRIORITIES,
  COMPLAINT_STATUSES,
} from '@/types'
import type {
  ComplaintCategory,
  ComplaintLanguage,
  ComplaintPriority,
  ComplaintStatus,
  OfficerComplaintFilters,
} from '@/types'

const PAGE_SIZE = 20

function useDebounced<T>(value: T, delay = 350): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return debounced
}

export default function OfficerQueuePage({ pendingOnly = false }: { pendingOnly?: boolean }) {
  useDocumentTitle(pendingOnly ? 'Review queue' : 'Complaints')

  const navigate = useNavigate()
  const [offset, setOffset] = useState(0)
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState<'' | ComplaintStatus>('')
  const [priority, setPriority] = useState<'' | ComplaintPriority>('')
  const [category, setCategory] = useState<'' | ComplaintCategory>('')
  const [departmentId, setDepartmentId] = useState('')
  const [ward, setWard] = useState('')
  const [language, setLanguage] = useState<'' | ComplaintLanguage>('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [sortBy, setSortBy] = useState<NonNullable<OfficerComplaintFilters['sort_by']>>('reported_at')
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc')
  const [reviewOnly, setReviewOnly] = useState(pendingOnly)

  const debouncedSearch = useDebounced(search)
  const debouncedWard = useDebounced(ward)

  const departmentsState = useAsyncData(() => officerApi.departments(), [])
  const departments = departmentsState.data?.items ?? []

  const changeFilter = (apply: () => void) => {
    apply()
    setOffset(0)
  }

  const filters: OfficerComplaintFilters = {
    status: status ? [status] : undefined,
    priority: priority || undefined,
    category: category || undefined,
    department_id: departmentId || undefined,
    ward: debouncedWard.trim() || undefined,
    language: language || undefined,
    pending_review_only: reviewOnly || undefined,
    search: debouncedSearch.trim() || undefined,
    date_from: dateFrom ? `${dateFrom}T00:00:00Z` : undefined,
    date_to: dateTo ? `${dateTo}T23:59:59Z` : undefined,
    sort_by: sortBy,
    sort_dir: sortDir,
    limit: PAGE_SIZE,
    offset,
  }

  const { data, error, isLoading, reload } = useAsyncData(
    () => officerApi.listComplaints(filters),
    [
      status,
      priority,
      category,
      departmentId,
      debouncedWard,
      language,
      dateFrom,
      dateTo,
      sortBy,
      sortDir,
      reviewOnly,
      debouncedSearch,
      offset,
    ],
  )

  const activeFilters = Boolean(
    status ||
      priority ||
      category ||
      departmentId ||
      ward.trim() ||
      language ||
      dateFrom ||
      dateTo ||
      reviewOnly !== pendingOnly ||
      search.trim(),
  )

  const clearFilters = () => {
    setSearch('')
    setStatus('')
    setPriority('')
    setCategory('')
    setDepartmentId('')
    setWard('')
    setLanguage('')
    setDateFrom('')
    setDateTo('')
    setSortBy('reported_at')
    setSortDir('desc')
    setReviewOnly(pendingOnly)
    setOffset(0)
  }

  return (
    <>
      <PageHeader
        eyebrow="Officer dashboard"
        title={pendingOnly ? 'Review queue' : 'Complaints'}
        description={
          pendingOnly
            ? 'Every complaint that does not yet carry an officer decision.'
            : 'All stored complaints. Filter by status, department, ward, language, date or keyword.'
        }
      />

      <Card>
        <CardContent className="grid gap-4 p-5 sm:grid-cols-2 lg:grid-cols-4">
          <div className="space-y-1.5">
            <Label htmlFor="queue-search">Search</Label>
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[var(--muted-foreground)]"
                aria-hidden
              />
              <Input
                id="queue-search"
                value={search}
                className="pl-9"
                placeholder="Ref, title, description, location"
                onChange={(event) => changeFilter(() => setSearch(event.target.value))}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="queue-status">Status</Label>
            <Select
              id="queue-status"
              value={status}
              onChange={(event) =>
                changeFilter(() => setStatus(event.target.value as '' | ComplaintStatus))
              }
            >
              <option value="">Any status</option>
              {COMPLAINT_STATUSES.map((value) => (
                <option key={value} value={value}>
                  {statusLabel(value)}
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="queue-priority">Priority</Label>
            <Select
              id="queue-priority"
              value={priority}
              onChange={(event) =>
                changeFilter(() => setPriority(event.target.value as '' | ComplaintPriority))
              }
            >
              <option value="">Any priority</option>
              {COMPLAINT_PRIORITIES.map((value) => (
                <option key={value} value={value}>
                  {priorityLabel(value)}
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="queue-category">Category</Label>
            <Select
              id="queue-category"
              value={category}
              onChange={(event) =>
                changeFilter(() => setCategory(event.target.value as '' | ComplaintCategory))
              }
            >
              <option value="">Any category</option>
              {COMPLAINT_CATEGORIES.map((value) => (
                <option key={value} value={value}>
                  {categoryLabel(value)}
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="queue-department">Assigned department</Label>
            <Select
              id="queue-department"
              value={departmentId}
              onChange={(event) => changeFilter(() => setDepartmentId(event.target.value))}
            >
              <option value="">Any department</option>
              {departments.map((dept) => (
                <option key={dept.department_id} value={dept.department_id}>
                  {dept.code} — {dept.name}
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="queue-ward">Ward</Label>
            <Input
              id="queue-ward"
              value={ward}
              placeholder="e.g. Ward 10"
              onChange={(event) => changeFilter(() => setWard(event.target.value))}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="queue-language">Language</Label>
            <Select
              id="queue-language"
              value={language}
              onChange={(event) =>
                changeFilter(() => setLanguage(event.target.value as '' | ComplaintLanguage))
              }
            >
              <option value="">Any language</option>
              {COMPLAINT_LANGUAGES.map((code) => (
                <option key={code} value={code}>
                  {languageLabel(code)}
                </option>
              ))}
            </Select>
          </div>

          <div className="grid grid-cols-2 gap-2">
            <div className="space-y-1.5">
              <Label htmlFor="queue-sort">Sort by</Label>
              <Select
                id="queue-sort"
                value={sortBy}
                onChange={(event) =>
                  changeFilter(() =>
                    setSortBy(event.target.value as NonNullable<OfficerComplaintFilters['sort_by']>),
                  )
                }
              >
                <option value="reported_at">Reported date</option>
                <option value="submitted_at">Submitted date</option>
                <option value="priority">Priority</option>
                <option value="sla_due_at">SLA deadline</option>
                <option value="status">Status</option>
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="queue-dir">Order</Label>
              <Select
                id="queue-dir"
                value={sortDir}
                onChange={(event) =>
                  changeFilter(() => setSortDir(event.target.value as 'asc' | 'desc'))
                }
              >
                <option value="desc">Descending</option>
                <option value="asc">Ascending</option>
              </Select>
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="queue-from">From date</Label>
            <Input
              id="queue-from"
              type="date"
              value={dateFrom}
              onChange={(event) => changeFilter(() => setDateFrom(event.target.value))}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="queue-to">To date</Label>
            <Input
              id="queue-to"
              type="date"
              value={dateTo}
              onChange={(event) => changeFilter(() => setDateTo(event.target.value))}
            />
          </div>

          <div className="flex flex-wrap items-center gap-3 sm:col-span-2 lg:col-span-2 lg:self-end">
            {pendingOnly ? null : (
              <label className="flex cursor-pointer items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  className="size-4 rounded border-[var(--input)]"
                  checked={reviewOnly}
                  onChange={(event) => changeFilter(() => setReviewOnly(event.target.checked))}
                />
                Awaiting a decision only
              </label>
            )}
            {activeFilters ? (
              <Button variant="ghost" size="sm" onClick={clearFilters}>
                <X className="size-3.5" /> Clear filters
              </Button>
            ) : null}
          </div>
        </CardContent>
      </Card>

      {data ? (
        <Alert tone="info" title="Advisory content">
          {data.suggestion_notice}
        </Alert>
      ) : null}

      {isLoading ? (
        <TableSkeleton rows={8} />
      ) : error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : data && data.items.length === 0 ? (
        <EmptyState
          title="No complaints match these filters"
          description={
            activeFilters
              ? 'Try widening the filters, or clear them to see the whole queue.'
              : 'No complaints have been recorded yet.'
          }
          action={
            activeFilters ? (
              <Button variant="outline" size="sm" onClick={clearFilters}>
                Clear filters
              </Button>
            ) : undefined
          }
        />
      ) : data ? (
        <>
          <TableWrapper>
            <Table>
              <TableHead>
                <TableRow>
                  <TableHeaderCell>Reference</TableHeaderCell>
                  <TableHeaderCell>Status</TableHeaderCell>
                  <TableHeaderCell>Priority</TableHeaderCell>
                  <TableHeaderCell>Category</TableHeaderCell>
                  <TableHeaderCell>Department</TableHeaderCell>
                  <TableHeaderCell>Evidence</TableHeaderCell>
                  <TableHeaderCell>Reported</TableHeaderCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {data.items.map((item) => (
                  <TableRow
                    key={item.complaint_id}
                    interactive
                    onClick={() => navigate(`/officer/complaints/${item.complaint_id}`)}
                  >
                    <TableCell>
                      <Link
                        to={`/officer/complaints/${item.complaint_id}`}
                        className="font-medium text-[var(--primary)] hover:underline"
                        onClick={(event) => event.stopPropagation()}
                      >
                        {item.reference_id}
                      </Link>
                      {item.title ? (
                        <span className="mt-0.5 block max-w-xs truncate text-xs text-[var(--muted-foreground)]">
                          {item.title}
                        </span>
                      ) : null}
                      {item.needs_clarification ? (
                        <span className="mt-1 block text-xs text-[var(--warning)]">
                          Clarification requested
                        </span>
                      ) : null}
                    </TableCell>
                    <TableCell>
                      <StatusBadge status={item.status} />
                    </TableCell>
                    <TableCell>
                      <PriorityBadge priority={item.priority} />
                    </TableCell>
                    <TableCell>
                      <CategoryBadge category={item.category} />
                    </TableCell>
                    <TableCell>
                      {item.recommended_department_name ? (
                        <span className="flex flex-col gap-1">
                          <span className="text-sm">{item.recommended_department_name}</span>
                          {item.department_is_approved ? (
                            <Badge tone="success" title="Confirmed by an officer">
                              Officer-approved
                            </Badge>
                          ) : (
                            <Badge tone="warning" title="Advisory agent output">
                              AI suggestion
                            </Badge>
                          )}
                        </span>
                      ) : (
                        <span className="text-[var(--muted-foreground)]">Not routed</span>
                      )}
                    </TableCell>
                    <TableCell className="tabular-nums">{item.evidence_count}</TableCell>
                    <TableCell>
                      <span className="flex flex-col">
                        <span>{formatDate(item.reported_at ?? item.submitted_at)}</span>
                        <span className="text-xs text-[var(--muted-foreground)]">
                          {formatRelative(item.reported_at ?? item.submitted_at)}
                        </span>
                      </span>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableWrapper>

          <Pagination
            total={data.total}
            limit={data.limit}
            offset={data.offset}
            onChange={setOffset}
          />
        </>
      ) : null}
    </>
  )
}
