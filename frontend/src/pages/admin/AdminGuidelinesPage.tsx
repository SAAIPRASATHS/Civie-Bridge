/** Administrator service guideline & SLA target configuration (`/admin/guidelines`). */

import { Plus } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { toast } from 'sonner'

import { adminApi } from '@/api'
import { CategoryBadge } from '@/components/common/badges'
import { PageHeader } from '@/components/common/PageHeader'
import { ErrorState, TableSkeleton } from '@/components/common/states'
import { Alert } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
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
import { useAsyncData, useDocumentTitle } from '@/lib/hooks'
import { categoryLabel } from '@/lib/labels'
import { COMPLAINT_CATEGORIES } from '@/types'
import type { ComplaintCategory } from '@/types'

export default function AdminGuidelinesPage() {
  useDocumentTitle('Service guidelines')
  const { data, error, isLoading, reload } = useAsyncData(() => adminApi.listGuidelines(), [])
  const deptsState = useAsyncData(() => adminApi.listDepartments(), [])

  const [deptId, setDeptId] = useState('')
  const [category, setCategory] = useState<ComplaintCategory>('waste_management')
  const [code, setCode] = useState('')
  const [title, setTitle] = useState('')
  const [slaHours, setSlaHours] = useState('48')
  const [creating, setCreating] = useState(false)
  const [errMsg, setErrMsg] = useState<string | null>(null)
  const [slaDrafts, setSlaDrafts] = useState<Record<string, string>>({})

  const departments = deptsState.data?.items ?? []

  const handleCreate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    if (!deptId) {
      setErrMsg('Select a department first.')
      return
    }
    setCreating(true)
    setErrMsg(null)
    try {
      await adminApi.createGuideline({
        department_id: deptId,
        category,
        code: code.trim().toUpperCase(),
        title: title.trim(),
        sla_hours: Number(slaHours) || 48,
        is_verified: false,
      })
      setCode('')
      setTitle('')
      toast.success('Service guideline created')
      reload()
    } catch (failure) {
      setErrMsg(failure instanceof Error ? failure.message : 'Could not create guideline.')
    } finally {
      setCreating(false)
    }
  }

  const updateSla = async (guidelineId: string, fallback: number) => {
    const hours = Number(slaDrafts[guidelineId] ?? fallback)
    if (!Number.isFinite(hours) || hours < 1) {
      setErrMsg('SLA hours must be a positive integer.')
      return
    }
    setErrMsg(null)
    try {
      await adminApi.updateGuideline(guidelineId, { sla_hours: Math.floor(hours) })
      toast.success('SLA target updated')
      reload()
    } catch (failure) {
      setErrMsg(failure instanceof Error ? failure.message : 'Could not update guideline.')
    }
  }

  const toggleActive = async (guidelineId: string, isActive: boolean) => {
    setErrMsg(null)
    try {
      await adminApi.updateGuideline(guidelineId, { is_active: !isActive })
      toast.success(isActive ? 'Guideline disabled' : 'Guideline enabled')
      reload()
    } catch (failure) {
      setErrMsg(failure instanceof Error ? failure.message : 'Could not toggle guideline.')
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Administration"
        title="Service guidelines & SLA targets"
        description="Configure response target hours and resolution playbooks used by the advisory resolution agent."
      />

      {data ? (
        <Alert tone="warning" title="Unverified prototype SLA configuration">
          {data.provenance}
        </Alert>
      ) : null}

      {errMsg ? <Alert tone="danger">{errMsg}</Alert> : null}

      <Card>
        <CardHeader>
          <CardTitle>Create prototype guideline</CardTitle>
          <CardDescription>New rules default to unverified prototype assumptions.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={handleCreate} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <div className="space-y-1.5">
              <Label htmlFor="guide-dept">Department</Label>
              <Select id="guide-dept" value={deptId} onChange={(e) => setDeptId(e.target.value)} required>
                <option value="">Choose department...</option>
                {departments.map((d) => (
                  <option key={d.department_id} value={d.department_id}>
                    {d.code} — {d.name}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="guide-cat">Category</Label>
              <Select
                id="guide-cat"
                value={category}
                onChange={(e) => setCategory(e.target.value as ComplaintCategory)}
              >
                {COMPLAINT_CATEGORIES.map((c) => (
                  <option key={c} value={c}>
                    {categoryLabel(c)}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="guide-code">Code</Label>
              <Input
                id="guide-code"
                value={code}
                placeholder="e.g. SWM-URGENT"
                onChange={(e) => setCode(e.target.value)}
                required
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="guide-title">Title</Label>
              <Input
                id="guide-title"
                value={title}
                placeholder="Playbook headline"
                onChange={(e) => setTitle(e.target.value)}
                required
              />
            </div>
            <div className="grid grid-cols-[5rem_1fr] items-end gap-2">
              <div className="space-y-1.5">
                <Label htmlFor="guide-sla">SLA (h)</Label>
                <Input
                  id="guide-sla"
                  type="number"
                  min={1}
                  value={slaHours}
                  onChange={(e) => setSlaHours(e.target.value)}
                />
              </div>
              <Button type="submit" disabled={creating}>
                <Plus className="size-4" /> Add
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      {isLoading ? (
        <TableSkeleton rows={5} />
      ) : error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : data ? (
        <TableWrapper>
          <Table>
            <TableHead>
              <TableRow>
                <TableHeaderCell>Guideline</TableHeaderCell>
                <TableHeaderCell>Category / Dept</TableHeaderCell>
                <TableHeaderCell>SLA hours</TableHeaderCell>
                <TableHeaderCell>Verification</TableHeaderCell>
                <TableHeaderCell>Status</TableHeaderCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {data.items.map((g) => (
                <TableRow key={g.guideline_id}>
                  <TableCell>
                    <p className="font-medium">
                      {g.code} — {g.title}
                    </p>
                    {g.verification_source ? (
                      <p className="text-xs text-[var(--muted-foreground)]">{g.verification_source}</p>
                    ) : null}
                  </TableCell>
                  <TableCell>
                    <CategoryBadge category={g.category} />
                    <span className="mt-1 block text-xs text-[var(--muted-foreground)]">
                      {g.department_code}
                    </span>
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      <Input
                        type="number"
                        min={1}
                        className="w-20"
                        value={slaDrafts[g.guideline_id] ?? String(g.sla_hours)}
                        onChange={(e) =>
                          setSlaDrafts((prev) => ({ ...prev, [g.guideline_id]: e.target.value }))
                        }
                      />
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => updateSla(g.guideline_id, g.sla_hours)}
                      >
                        Save
                      </Button>
                    </div>
                  </TableCell>
                  <TableCell>
                    <Badge tone={g.is_verified ? 'success' : 'warning'}>
                      {g.is_verified ? 'Verified' : 'Unverified prototype'}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    <Button
                      size="sm"
                      variant={g.is_active ? 'outline' : 'default'}
                      onClick={() => toggleActive(g.guideline_id, g.is_active)}
                    >
                      {g.is_active ? 'Active' : 'Disabled'}
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableWrapper>
      ) : null}
    </div>
  )
}
