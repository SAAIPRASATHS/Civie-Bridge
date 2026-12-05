/** Administrator platform overview powered by `/api/admin/overview`. */

import {
  AlertTriangle,
  BookOpen,
  Building2,
  Layers,
  ShieldAlert,
  Star,
  Users,
} from 'lucide-react'
import { Link } from 'react-router-dom'

import { adminApi } from '@/api'
import { PageHeader } from '@/components/common/PageHeader'
import { StatCard } from '@/components/common/StatCard'
import { ErrorState, LoadingState } from '@/components/common/states'
import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { useAsyncData, useDocumentTitle } from '@/lib/hooks'
import { humanize } from '@/lib/labels'

export default function AdminOverviewPage() {
  useDocumentTitle('Admin overview')
  const { data, error, isLoading, reload } = useAsyncData(() => adminApi.overview(), [])

  if (isLoading) return <LoadingState label="Loading system overview" />
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (!data) return null

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration"
        title="Platform overview"
        description="System-wide database totals across accounts, departments, complaints, escalations, and feedback."
        actions={
          <Button asChild variant="outline">
            <Link to="/admin/monitoring">System health & logs</Link>
          </Button>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          label="Users on record"
          value={data.total_users}
          hint={`${data.total_citizens} citizens · ${data.total_officers} officers · ${data.total_admins} admins`}
          icon={<Users className="size-4" />}
        />
        <StatCard
          label="Open complaints"
          value={data.open_complaints}
          hint={`${data.total_complaints} total complaints`}
          tone={data.open_complaints > 0 ? 'warning' : 'success'}
          icon={<Layers className="size-4" />}
        />
        <StatCard
          label="Pending escalations"
          value={data.pending_escalations}
          hint={`${data.sla_breached_complaints} SLA breached`}
          tone={data.pending_escalations > 0 ? 'danger' : 'success'}
          icon={<ShieldAlert className="size-4" />}
        />
        <StatCard
          label="Citizen satisfaction"
          value={data.average_feedback_rating !== null ? `${data.average_feedback_rating} / 5` : '—'}
          hint={`${data.total_feedback} rating(s) submitted`}
          tone="info"
          icon={<Star className="size-4" />}
        />
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard
          label="Active departments"
          value={`${data.active_departments} / ${data.total_departments}`}
          hint="Prototype routing directory"
          icon={<Building2 className="size-4" />}
        />
        <StatCard
          label="Active SLA guidelines"
          value={data.active_guidelines}
          hint="Prototype playbooks"
          icon={<BookOpen className="size-4" />}
        />
        <StatCard
          label="Active accounts"
          value={data.active_users}
          hint="Enabled for sign-in"
          icon={<AlertTriangle className="size-4" />}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Complaints by status</CardTitle>
            <CardDescription>Live counts grouped in PostgreSQL.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            {Object.entries(data.complaints_by_status).map(([key, count]) => (
              <div
                key={key}
                className="flex items-center justify-between border-b border-[var(--border)] pb-1.5 last:border-0"
              >
                <span>{humanize(key)}</span>
                <span className="font-semibold tabular-nums">{count}</span>
              </div>
            ))}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Complaints by category</CardTitle>
            <CardDescription>Distribution across civic domains.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2 text-sm">
            {Object.entries(data.complaints_by_category).map(([key, count]) => (
              <div
                key={key}
                className="flex items-center justify-between border-b border-[var(--border)] pb-1.5 last:border-0"
              >
                <span>{humanize(key)}</span>
                <span className="font-semibold tabular-nums">{count}</span>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>

      <Alert tone="info" title="Prototype governance disclaimer">
        {data.provenance}
      </Alert>
    </div>
  )
}
