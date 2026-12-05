/** Administrator AI execution monitoring and sanitized system health (`/admin/monitoring`). */

import { RefreshCw } from 'lucide-react'
import { useState } from 'react'

import { adminApi } from '@/api'
import { DescriptionItem, DescriptionList } from '@/components/common/DescriptionList'
import { PageHeader } from '@/components/common/PageHeader'
import { Pagination } from '@/components/common/Pagination'
import { ErrorState, LoadingState, TableSkeleton } from '@/components/common/states'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Label, Select } from '@/components/ui/field'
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
import { AGENT_EXECUTION_STATUSES, AGENT_NAMES } from '@/types'
import type { AgentExecutionStatus, AgentName } from '@/types'

const LIMIT = 25

export default function AdminMonitoringPage() {
  useDocumentTitle('AI & system health')
  const [agentFilter, setAgentFilter] = useState<'' | AgentName>('')
  const [statusFilter, setStatusFilter] = useState<'' | AgentExecutionStatus>('')
  const [offset, setOffset] = useState(0)

  const healthState = useAsyncData(() => adminApi.systemHealth(), [])
  const logsState = useAsyncData(
    () =>
      adminApi.listAgentLogs({
        agent_name: agentFilter || undefined,
        status: statusFilter || undefined,
        limit: LIMIT,
        offset,
      }),
    [agentFilter, statusFilter, offset],
  )

  const refreshAll = () => {
    healthState.reload()
    logsState.reload()
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration"
        title="AI observability & system health"
        description="Live PostgreSQL & Ollama runtime status alongside recorded multi-agent execution telemetry."
        actions={
          <Button variant="outline" onClick={refreshAll}>
            <RefreshCw className="size-4" /> Refresh status
          </Button>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle>Infrastructure health</CardTitle>
          <CardDescription>Sanitized probe results with credentials masked.</CardDescription>
        </CardHeader>
        <CardContent>
          {healthState.isLoading ? (
            <LoadingState label="Probing backend dependencies" />
          ) : healthState.error ? (
            <ErrorState error={healthState.error} onRetry={healthState.reload} />
          ) : healthState.data ? (
            <DescriptionList columns={3}>
              <DescriptionItem label="PostgreSQL">
                <Badge tone={healthState.data.database_connected ? 'success' : 'danger'}>
                  {healthState.data.database_connected ? 'Connected' : 'Unavailable'}
                </Badge>
                <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                  {healthState.data.database_name} · {healthState.data.database_version ?? 'unknown'}
                </p>
                <p className="font-mono text-[11px] text-[var(--muted-foreground)]">
                  {healthState.data.database_url_masked}
                </p>
              </DescriptionItem>

              <DescriptionItem label="Ollama runtime">
                <Badge tone={healthState.data.ollama_reachable ? 'success' : 'warning'}>
                  {healthState.data.ollama_reachable ? 'Reachable' : 'Unavailable'}
                </Badge>
                <p className="mt-1 text-xs text-[var(--muted-foreground)]">
                  Version: {healthState.data.ollama_version ?? 'unknown'}
                </p>
                <p className="text-xs text-[var(--muted-foreground)]">
                  Model {healthState.data.ollama_model_configured}:{' '}
                  {healthState.data.ollama_model_present ? 'present' : 'not found'}
                </p>
              </DescriptionItem>

              <DescriptionItem label="Runtime configuration">
                <p className="text-xs">
                  Environment: <strong>{healthState.data.environment}</strong>
                </p>
                <p className="text-xs">
                  LLM inference: <strong>{healthState.data.agent_use_llm ? 'Enabled' : 'Disabled'}</strong>
                </p>
                <p className="text-xs">
                  Orchestration:{' '}
                  <strong>{healthState.data.orchestration_enabled ? 'Enabled' : 'Disabled'}</strong>
                </p>
              </DescriptionItem>
            </DescriptionList>
          ) : null}
        </CardContent>
      </Card>

      {logsState.data && logsState.data.summary.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle>Agent execution summary</CardTitle>
            <CardDescription>Aggregated counts and latency across stored runs.</CardDescription>
          </CardHeader>
          <CardContent className="px-0 pb-0">
            <TableWrapper className="rounded-none border-0">
              <Table>
                <TableHead>
                  <TableRow>
                    <TableHeaderCell>Agent</TableHeaderCell>
                    <TableHeaderCell>Total runs</TableHeaderCell>
                    <TableHeaderCell>Succeeded</TableHeaderCell>
                    <TableHeaderCell>Failed</TableHeaderCell>
                    <TableHeaderCell>Avg duration</TableHeaderCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {logsState.data.summary.map((s) => (
                    <TableRow key={s.agent_name}>
                      <TableCell className="font-medium">{humanize(s.agent_name)}</TableCell>
                      <TableCell className="tabular-nums">{s.total_runs}</TableCell>
                      <TableCell className="tabular-nums">{s.succeeded}</TableCell>
                      <TableCell className="tabular-nums">{s.failed}</TableCell>
                      <TableCell className="tabular-nums">
                        {s.avg_duration_ms !== null ? `${s.avg_duration_ms} ms` : '—'}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableWrapper>
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardContent className="grid gap-4 p-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="log-agent">Agent</Label>
            <Select
              id="log-agent"
              value={agentFilter}
              onChange={(e) => {
                setAgentFilter(e.target.value as '' | AgentName)
                setOffset(0)
              }}
            >
              <option value="">All agents</option>
              {AGENT_NAMES.map((name) => (
                <option key={name} value={name}>
                  {humanize(name)}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="log-status">Execution status</Label>
            <Select
              id="log-status"
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value as '' | AgentExecutionStatus)
                setOffset(0)
              }}
            >
              <option value="">Any status</option>
              {AGENT_EXECUTION_STATUSES.map((st) => (
                <option key={st} value={st}>
                  {humanize(st)}
                </option>
              ))}
            </Select>
          </div>
        </CardContent>
      </Card>

      {logsState.isLoading ? (
        <TableSkeleton rows={6} />
      ) : logsState.error ? (
        <ErrorState error={logsState.error} onRetry={logsState.reload} />
      ) : logsState.data ? (
        <TableWrapper>
          <Table>
            <TableHead>
              <TableRow>
                <TableHeaderCell>Agent / Step</TableHeaderCell>
                <TableHeaderCell>Status</TableHeaderCell>
                <TableHeaderCell>Model / Latency</TableHeaderCell>
                <TableHeaderCell>Explanation / Error</TableHeaderCell>
                <TableHeaderCell>Timestamp</TableHeaderCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {logsState.data.items.map((log) => (
                <TableRow key={log.log_id}>
                  <TableCell>
                    <p className="font-medium">{humanize(log.agent_name)}</p>
                    <p className="font-mono text-[11px] text-[var(--muted-foreground)]">
                      {log.workflow_run_id ?? '—'}
                    </p>
                  </TableCell>
                  <TableCell>
                    <Badge
                      tone={
                        log.status === 'succeeded'
                          ? 'success'
                          : log.status === 'failed'
                            ? 'danger'
                            : 'warning'
                      }
                    >
                      {humanize(log.status)}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-xs">
                    <p>{log.model_name ?? 'rule / deterministic'}</p>
                    <p className="text-[var(--muted-foreground)]">
                      {log.duration_ms !== null ? `${log.duration_ms} ms` : '—'}
                    </p>
                  </TableCell>
                  <TableCell className="max-w-md text-xs">
                    {log.error_message ? (
                      <span className="text-[var(--destructive)]">{log.error_message}</span>
                    ) : (
                      log.explanation ?? '—'
                    )}
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-xs">
                    {formatDateTime(log.completed_at ?? log.started_at)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Pagination
            total={logsState.data.total}
            limit={logsState.data.limit}
            offset={logsState.data.offset}
            onChange={setOffset}
          />
        </TableWrapper>
      ) : null}
    </div>
  )
}
