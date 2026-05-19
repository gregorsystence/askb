import { useMemo, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { useAuth } from '../app/AuthProvider'
import { NAV_ITEMS } from '../app/navigation'
import { HexagonBackground } from '../components/ui/HexagonBackground'
import { Logo } from '../components/ui/Logo'
import { NavIcon } from '../components/ui/NavIcon'
import { BatchStatusProvider } from '../app/BatchStatusContext'
import { emailStageApi } from '../lib/api'

// Local-storage keys to clear on logout (no shared registry yet; kept here
// to make the hard-reset explicit and reviewable).
const STAGE_LOCALSTORAGE_KEYS = [
  'mailstage.lastRunId',
  'mailstage.batchStatusOpen',
  'mailstage.viewMode',
]

function initials(name) {
  if (!name) return '?'
  const parts = name.trim().split(/\s+/)
  const first = parts[0]?.[0] ?? ''
  const last = parts.length > 1 ? parts[parts.length - 1][0] : ''
  return (first + last).toUpperCase() || name.slice(0, 2).toUpperCase()
}

export function AppShell() {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()
  const [menuOpen, setMenuOpen] = useState(false)
  const [batchStatusOpen, setBatchStatusOpen] = useState(false)
  const [batchStatusSummary, setBatchStatusSummary] = useState(null)
  const batchCtx = useMemo(
    () => ({
      open: batchStatusOpen,
      setOpen: setBatchStatusOpen,
      summary: batchStatusSummary,
      setSummary: setBatchStatusSummary,
    }),
    [batchStatusOpen, batchStatusSummary],
  )

  // Hard logout reset:
  //  1) best-effort backend cancel-running for active stage runs
  //  2) wipe react-query cache so no stale data survives the next login
  //  3) clear stage-related localStorage keys
  //  4) revoke tokens via authProvider.logout()
  //  5) hard redirect to /login
  const onLogout = async () => {
    setMenuOpen(false)
    try {
      await emailStageApi.cancelRunningRuns({ reason: 'logout' })
    } catch {
      // ignore; logout must proceed even if cleanup endpoint fails
    }
    try {
      queryClient.cancelQueries()
      queryClient.clear()
    } catch {
      // ignore
    }
    try {
      for (const key of STAGE_LOCALSTORAGE_KEYS) {
        window.localStorage.removeItem(key)
      }
    } catch {
      // ignore
    }
    try {
      await logout()
    } catch {
      // ignore - we still navigate to /login below
    }
    navigate('/login', { replace: true })
  }

  return (
    <BatchStatusProvider value={batchCtx}>
    <div className="relative flex min-h-screen w-full">
      <HexagonBackground />

      <aside className="relative z-10 hidden w-64 shrink-0 flex-col border-r border-border-glow bg-bg-base/70 backdrop-blur-md md:flex">
        <div className="px-6 py-6">
          <Logo size={36} />
        </div>
        <nav className="flex-1 px-3 pb-6">
          <ul className="flex flex-col gap-1">
            {NAV_ITEMS.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  className={() => {
                    const isActive = location.pathname === item.to || location.pathname.startsWith(`${item.to}/`)
                    return [
                      'flex items-center gap-3 rounded px-3 py-2 text-sm transition',
                      'border border-transparent',
                      isActive
                        ? 'border-border-strong bg-accent-soft text-text-primary'
                        : 'text-text-muted hover:bg-bg-elev hover:text-text-primary',
                    ].join(' ')
                  }}
                >
                  <NavIcon name={item.icon} className="opacity-80" />
                  <span className="font-display uppercase tracking-[0.16em] text-xs">
                    {item.label}
                  </span>
                </NavLink>
                {Array.isArray(item.children) && item.children.length > 0 && (
                  <ul className="mt-1 ml-8 space-y-1 border-l border-border-glow/40 pl-2">
                    {item.children.map((child) => (
                      <li key={child.to}>
                        <NavLink
                          to={child.to}
                          end={child.to === item.to}
                          className={({ isActive }) =>
                            [
                              'block rounded px-2 py-1 text-[10px] uppercase tracking-[0.14em] border-b border-border-glow/20 last:border-b-0',
                              isActive
                                ? 'bg-accent-soft/20 text-text-primary'
                                : 'text-text-muted hover:bg-bg-elev/60 hover:text-text-primary',
                            ].join(' ')
                          }
                        >
                          {child.label}
                        </NavLink>
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            ))}
          </ul>
        </nav>
        <div className="border-t border-border-glow px-6 py-4 text-[10px] uppercase tracking-[0.3em] text-text-faint">
          Phase 1 &middot; Fundament
        </div>
      </aside>

      <div className="relative z-10 flex min-h-screen w-full flex-col">
        <header className="flex h-16 shrink-0 items-center justify-between border-b border-border-glow bg-bg-base/70 px-4 backdrop-blur-md md:px-8">
          <div className="md:hidden">
            <Logo size={28} />
          </div>
          <div className="hidden md:block" />
          <div className="relative flex items-center gap-2">
            <button
              type="button"
              onClick={() => setBatchStatusOpen((prev) => !prev)}
              className="inline-flex h-9 w-9 items-center justify-center rounded border border-border-glow bg-bg-elev/60 text-text-primary hover:border-border-strong"
              title={batchStatusOpen ? 'Batch-Status schließen' : 'Batch-Status öffnen'}
              aria-label={batchStatusOpen ? 'Batch-Status schließen' : 'Batch-Status öffnen'}
            >
              ⚙
            </button>
            <button
              type="button"
              onClick={() => setMenuOpen((v) => !v)}
              className="flex items-center gap-3 rounded border border-border-glow bg-bg-elev/60 px-3 py-1.5 text-sm hover:border-border-strong"
            >
              <span className="grid h-8 w-8 place-items-center rounded-full bg-gradient-to-br from-accent-2 to-accent text-xs font-semibold text-bg-base">
                {initials(user?.full_name || user?.email)}
              </span>
              <span className="hidden text-left sm:block">
                <span className="block text-text-primary">{user?.full_name || '—'}</span>
                <span className="block text-[10px] uppercase tracking-[0.24em] text-text-muted">
                  {user?.role || ''}
                </span>
              </span>
              <svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true">
                <path d="M7 10l5 5 5-5z" fill="currentColor" />
              </svg>
            </button>
            {menuOpen && (
              <div
                className="absolute right-0 mt-2 w-56 askb-card p-2 text-sm"
                onMouseLeave={() => setMenuOpen(false)}
              >
                <div className="px-3 py-2 text-xs text-text-muted">
                  {user?.email}
                </div>
                <div className="my-1 border-t border-border-glow" />
                <button
                  type="button"
                  onClick={onLogout}
                  className="block w-full rounded px-3 py-2 text-left hover:bg-bg-elev"
                >
                  Abmelden
                </button>
              </div>
            )}
          </div>
        </header>

        <nav className="border-b border-border-glow bg-bg-base/40 px-2 py-2 md:hidden">
          <ul className="flex gap-1 overflow-x-auto">
            {NAV_ITEMS.map((item) => (
              <li key={item.to} className="flex flex-col gap-1">
                <NavLink
                  to={item.to}
                  className={() => {
                    const isActive = location.pathname === item.to || location.pathname.startsWith(`${item.to}/`)
                    return [
                      'flex items-center gap-2 whitespace-nowrap rounded px-3 py-1.5 text-xs',
                      isActive
                        ? 'bg-accent-soft text-text-primary'
                        : 'text-text-muted',
                    ].join(' ')
                  }}
                >
                  <NavIcon name={item.icon} className="opacity-80" />
                  <span className="font-display uppercase tracking-[0.16em]">
                    {item.label}
                  </span>
                </NavLink>
                {Array.isArray(item.children) && item.children.length > 0 && (
                  <div className="ml-2 flex gap-1 border-l border-border-glow/40 pl-2">
                    {item.children.map((child) => (
                      <NavLink
                        key={child.to}
                        to={child.to}
                        end={child.to === item.to}
                        className={({ isActive }) =>
                          [
                            'whitespace-nowrap rounded px-2 py-1 text-[9px] uppercase tracking-[0.14em] border-b border-border-glow/20 last:border-b-0',
                            isActive
                              ? 'bg-accent-soft/20 text-text-primary'
                              : 'text-text-muted',
                          ].join(' ')
                        }
                      >
                        {child.label}
                      </NavLink>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        </nav>

        <main className="flex-1 px-4 py-6 md:px-8 md:py-8">
          <Outlet />
        </main>
      </div>
    </div>
    </BatchStatusProvider>
  )
}
