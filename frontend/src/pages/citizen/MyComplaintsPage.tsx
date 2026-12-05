/**
 * The citizen's complaint list with server-side status and keyword filters.
 */

import { ClipboardList, Search, Send, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import { citizenApi } from '@/api'
import {
  CategoryBadge,
  LanguageBadge,
  PriorityBadge,
  StatusBadge,
} from '@/components/common/badges'
import { Value } from '@/components/common/DescriptionList'
import { PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { EmptyState, ErrorState, TableSkeleton } from '@/components/common/states'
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
import { formatDateTime, formatRelative } from '@/lib/format'
import { useAsyncData, useDocumentTitle } from '@/lib/hooks'
import { statusLabel } from '@/lib/labels'
import { COMPLAINT_STATUSES } from '@/types'
import type { ComplaintStatus } from '@/types'

const LIMIT = 20

export default function MyComplaintsPage() {
  useDocumentTitle('My complaints')
  const navigate = useNavigate()
  const [offset, setOffset] = useState(0)
  const [search, setSearch] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState<'' | ComplaintStatus>('')

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(search), 300)
    return () => clearTimeout(timer)
  }, [search])

  const { data, error, isLoading, reload } = useAsyncData(
    () =>
      citizenApi.listMine({
        limit: LIMIT,
        offset,
        status: statusFilter || undefined,
        search: debouncedSearch.trim() || undefined,
      }),
    [offset, statusFilter, debouncedSearch],
  )

  const items = data?.items ?? []
  const hasFilters = Boolean(statusFilter || search.trim())

  const clearFilters = () => {
    setSearch('')
    setDebouncedSearch('')
    setStatusFilter('')
    setOffset(0)
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="My complaints"
        description="Every complaint you have submitted, newest first. Filter by status or keyword, and open a record to respond or attach photos."
        actions={
          <Button asChild>
            <Link to="/app/submit">
              <Send className="size-4" /> Submit a complaint
            </Link>
          </Button>
        }
      />

      <Card>
        <CardContent className="grid gap-4 p-4 sm:grid-cols-[1fr_14rem_auto] sm:items-end">
          <div className="space-y-1.5">
            <Label htmlFor="citizen-search">Search</Label>
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[var(--muted-foreground)]"
                aria-hidden
              />
              <Input
                id="citizen-search"
                value={search}
                className="pl-9"
                placeholder="Reference, title, description, or ward"
                onChange={(event) => {
                  setSearch(event.target.value)
                  setOffset(0)
                }}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="citizen-status">Status</Label>
            <Select
              id="citizen-status"
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value as '' | ComplaintStatus)
                setOffset(0)
              }}
            >
              <option value="">All statuses</option>
              {COMPLAINT_STATUSES.map((value) => (
                <option key={value} value={value}>
                  {statusLabel(value)}
                </option>
              ))}
            </Select>
          </div>

          {hasFilters ? (
            <Button variant="ghost" size="sm" onClick={clearFilters}>
              <X className="size-4" /> Clear
            </Button>
          ) : null}
        </CardContent>
      </Card>

      {isLoading ? (
        <TableWrapper>
          <TableSkeleton rows={8} />
        </TableWrapper>
      ) : error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : items.length === 0 ? (
        <Card>
          <EmptyState
            title={hasFilters ? 'No complaints match your filters' : 'You have not submitted any complaints'}
            description={
              hasFilters
                ? 'Try clearing the search or choosing a different status filter.'
                : 'When you submit a complaint it will appear here with its reference number and current status.'
            }
            icon={<ClipboardList className="size-5" />}
            action={
              hasFilters ? (
                <Button variant="outline" onClick={clearFilters}>
                  Clear filters
                </Button>
              ) : (
                <Button asChild>
                  <Link to="/app/submit">
                    <Send className="size-4" /> Submit a complaint
                  </Link>
                </Button>
              )
            }
          />
        </Card>
      ) : (
        <TableWrapper>
          <Table>
            <TableHead>
              <TableRow>
                <TableHeaderCell>Reference</TableHeaderCell>
                <TableHeaderCell>Status</TableHeaderCell>
                <TableHeaderCell>Category</TableHeaderCell>
                <TableHeaderCell>Department</TableHeaderCell>
                <TableHeaderCell>Priority</TableHeaderCell>
                <TableHeaderCell>Language</TableHeaderCell>
                <TableHeaderCell>Ward</TableHeaderCell>
                <TableHeaderCell>Submitted</TableHeaderCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {items.map((item) => (
                <TableRow
                  key={item.complaint_id}
                  interactive
                  onClick={() => navigate(`/app/complaints/${item.reference_id}`)}
                >
                  <TableCell>
                    <Link
                      to={`/app/complaints/${item.reference_id}`}
                      className="font-medium text-[var(--primary)] underline-offset-4 hover:underline"
                      onClick={(event) => event.stopPropagation()}
                    >
                      {item.reference_id}
                    </Link>
                    {item.title ? (
                      <span className="mt-0.5 block max-w-xs truncate text-xs text-[var(--muted-foreground)]">
                        {item.title}
                      </span>
                    ) : null}
                  </TableCell>
                  <TableCell>
                    <StatusBadge status={item.status} />
                  </TableCell>
                  <TableCell>
                    <CategoryBadge category={item.category} />
                  </TableCell>
                  <TableCell>
                    <Value>{item.department_name ?? item.department_code}</Value>
                  </TableCell>
                  <TableCell>
                    <PriorityBadge priority={item.priority} />
                  </TableCell>
                  <TableCell>
                    <LanguageBadge language={item.language} />
                  </TableCell>
                  <TableCell>
                    <Value>{item.ward}</Value>
                  </TableCell>
                  <TableCell className="whitespace-nowrap">
                    <span className="text-[var(--foreground)]">{formatRelative(item.submitted_at)}</span>
                    <span className="block text-xs text-[var(--muted-foreground)]">
                      {formatDateTime(item.submitted_at)}
                    </span>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {data ? (
            <Pagination
              total={data.total}
              limit={data.limit}
              offset={data.offset}
              onChange={setOffset}
            />
          ) : null}
        </TableWrapper>
      )}
    </div>
  )
}
