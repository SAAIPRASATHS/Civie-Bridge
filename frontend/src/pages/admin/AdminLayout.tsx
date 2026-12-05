/**
 * The administrator control-plane shell using the shared AppShell.
 */

import {
  Activity,
  AlertOctagon,
  BookOpen,
  Building2,
  ClipboardList,
  LayoutDashboard,
  Shield,
  Users,
} from 'lucide-react'
import { Outlet } from 'react-router-dom'

import { AccountPanel } from '@/components/layout/AccountPanel'
import { AppShell } from '@/components/layout/AppShell'
import type { NavItem } from '@/components/layout/AppShell'

const NAV: NavItem[] = [
  { to: '/admin', label: 'Overview', icon: <LayoutDashboard className="size-4" />, end: true },
  { to: '/admin/users', label: 'Users', icon: <Users className="size-4" /> },
  { to: '/admin/departments', label: 'Departments', icon: <Building2 className="size-4" /> },
  { to: '/admin/officers', label: 'Officers', icon: <Shield className="size-4" /> },
  { to: '/admin/guidelines', label: 'Guidelines & SLA', icon: <BookOpen className="size-4" /> },
  { to: '/admin/escalations', label: 'Escalations', icon: <AlertOctagon className="size-4" /> },
  { to: '/admin/monitoring', label: 'AI & System Health', icon: <Activity className="size-4" /> },
  { to: '/officer', label: 'Officer queue view', icon: <ClipboardList className="size-4" /> },
]

export default function AdminLayout() {
  return (
    <AppShell nav={NAV} surfaceLabel="Admin control plane" account={<AccountPanel />}>
      <Outlet />
    </AppShell>
  )
}
