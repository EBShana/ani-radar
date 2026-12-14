import { useCallback, useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Activity, Compass, Library, Radar, Search, Settings, Sliders } from 'lucide-react'
import { api } from './api'
import { FeedbackProvider } from './components/FeedbackProvider'
import { LibraryPage } from './pages/LibraryPage'
import { DiscoverPage } from './pages/DiscoverPage'
import { SearchPage } from './pages/SearchPage'
import { ActivityPage } from './pages/ActivityPage'
import { RulesCenterPage, type RulesTab } from './pages/RulesCenterPage'
import { SettingsPage } from './pages/SettingsPage'

type Tab = 'library' | 'discover' | 'rules' | 'search' | 'activity' | 'settings'

interface AppRoute {
  tab: Tab
  seriesId: number | null
  rulesTab: RulesTab
}

const VALID_TABS = new Set<Tab>(['library', 'discover', 'rules', 'search', 'activity', 'settings'])
const VALID_RULES_TABS = new Set<RulesTab>(['presets', 'naming', 'bd-rules', 'auto-subscribe'])
const ACTIVE_TASK_STATUSES = new Set([
  'pending',
  'submitted',
  'downloading',
  'cloud_completed',
  'waiting_mount',
  'ingesting',
])

function parseHashRoute(hash: string): AppRoute {
  const cleaned = hash.replace(/^#\/?/, '').trim()
  if (!cleaned) {
    return { tab: 'library', seriesId: null, rulesTab: 'presets' }
  }
  const parts = cleaned.split('/').filter(Boolean)
  let rawTab = parts[0] || 'library'
  if (rawTab === 'presets') rawTab = 'rules'
  const tab: Tab = VALID_TABS.has(rawTab as Tab) ? (rawTab as Tab) : 'library'

  let seriesId: number | null = null
  let rulesTab: RulesTab = 'presets'

  if (tab === 'library' && parts[1] && /^\d+$/.test(parts[1])) {
    seriesId = Number(parts[1])
  } else if (tab === 'rules' && parts[1] && VALID_RULES_TABS.has(parts[1] as RulesTab)) {
    rulesTab = parts[1] as RulesTab
  }

  return { tab, seriesId, rulesTab }
}

function buildHash(route: AppRoute): string {
  if (route.tab === 'library' && route.seriesId !== null) {
    return `#/library/${route.seriesId}`
  }
  if (route.tab === 'rules') {
    return `#/rules/${route.rulesTab}`
  }
  return `#/${route.tab}`
}

const NAV_ITEMS: Array<{ id: Tab; label: string; icon: typeof Library }> = [
  { id: 'library', label: '动画库', icon: Library },
  { id: 'discover', label: 'Bangumi 目录', icon: Compass },
  { id: 'rules', label: '规则中心', icon: Sliders },
  { id: 'search', label: '资源搜索', icon: Search },
  { id: 'activity', label: '活动队列', icon: Activity },
  { id: 'settings', label: '系统设置', icon: Settings },
]

function AppShell() {
  const [route, setRoute] = useState<AppRoute>(() => parseHashRoute(window.location.hash))

  const navigate = useCallback((next: AppRoute) => {
    setRoute(next)
    const nextHash = buildHash(next)
    if (window.location.hash !== nextHash) {
      window.location.hash = nextHash
    }
  }, [])

  useEffect(() => {
    function onHashChange() {
      setRoute(parseHashRoute(window.location.hash))
    }
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  // Lightweight live badge for sidebar Activity Queue
  const healthQuery = useQuery({
    queryKey: ['health'],
    queryFn: api.getHealth,
    staleTime: Infinity,
  })
  const appVersion = healthQuery.data?.version || ''

  const tasksQuery = useQuery({
    queryKey: ['tasks'],
    queryFn: api.listTasks,
    refetchInterval: 10000,
  })
  const tasks = tasksQuery.data || []
  const activeTaskCount = tasks.filter((t) => ACTIVE_TASK_STATUSES.has(t.status)).length
  const failedTaskCount = tasks.filter(
    (t) => t.status === 'failed' || t.status === 'conflict' || t.status === 'partial',
  ).length

  const openSeries = useCallback(
    (seriesId: number | null) => {
      navigate({ tab: 'library', seriesId, rulesTab: route.rulesTab })
    },
    [navigate, route.rulesTab],
  )

  const openRules = useCallback(
    (rulesTab: RulesTab = 'presets') => {
      navigate({ tab: 'rules', seriesId: null, rulesTab })
    },
    [navigate],
  )

  const openDiscover = useCallback(() => {
    navigate({ tab: 'discover', seriesId: null, rulesTab: route.rulesTab })
  }, [navigate, route.rulesTab])

  return (
    <div className="flex min-h-screen bg-slate-950 text-slate-100">
      {/* Narrow, sticky full-height left sidebar */}
      <aside className="sticky top-0 hidden h-screen w-44 shrink-0 flex-col overflow-y-auto border-r border-slate-800/80 bg-slate-900/50 px-2.5 py-4 md:flex">
        <button
          type="button"
          onClick={() => openSeries(null)}
          className="mb-4 flex items-center gap-2.5 border-b border-slate-800/80 px-2 pb-4 text-left transition hover:opacity-90"
        >
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-violet-600 text-white shadow-md shadow-indigo-500/25">
            <Radar className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="truncate text-[15px] font-bold leading-tight tracking-tight text-white">
              Ani-Radar
            </div>
            {appVersion && (
              <div className="mt-0.5 font-mono text-[10px] leading-none text-slate-400">
                v{appVersion}
              </div>
            )}
          </div>
        </button>

        <nav className="space-y-1">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() =>
                navigate({
                  tab: id,
                  seriesId: null,
                  rulesTab: id === 'rules' ? route.rulesTab : 'presets',
                })
              }
              className={`flex w-full items-center justify-between gap-2 rounded-xl px-2.5 py-2 text-xs font-medium transition ${
                route.tab === id
                  ? 'bg-indigo-600 text-white shadow-md shadow-indigo-600/20'
                  : 'text-slate-400 hover:bg-slate-800/70 hover:text-slate-100'
              }`}
            >
              <span className="flex min-w-0 items-center gap-2.5">
                <Icon className="h-4 w-4 shrink-0" />
                <span className="truncate">{label}</span>
              </span>
              {id === 'activity' && (activeTaskCount > 0 || failedTaskCount > 0) && (
                <span className="flex shrink-0 items-center gap-1">
                  {activeTaskCount > 0 && (
                    <span className="rounded-full bg-sky-500 px-1.5 py-0.2 text-[10px] font-bold text-white">
                      {activeTaskCount}
                    </span>
                  )}
                  {failedTaskCount > 0 && (
                    <span className="rounded-full bg-rose-500 px-1.5 py-0.2 text-[10px] font-bold text-white">
                      {failedTaskCount}
                    </span>
                  )}
                </span>
              )}
            </button>
          ))}
        </nav>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-800/80 bg-slate-900/85 px-3 py-2.5 backdrop-blur md:hidden">
          <div className="flex items-center gap-2 text-sm font-bold text-white">
            <Radar className="h-4 w-4 text-indigo-400" />
            <span>Ani-Radar</span>
            {appVersion && (
              <span className="font-mono text-[10px] font-normal text-slate-400">
                v{appVersion}
              </span>
            )}
          </div>
          <div className="flex gap-1">
            {NAV_ITEMS.map(({ id, icon: Icon }) => (
              <button
                key={id}
                onClick={() =>
                  navigate({
                    tab: id,
                    seriesId: null,
                    rulesTab: id === 'rules' ? route.rulesTab : 'presets',
                  })
                }
                className={`relative rounded-lg p-1.5 ${
                  route.tab === id ? 'bg-indigo-600 text-white' : 'text-slate-400'
                }`}
              >
                <Icon className="h-4 w-4" />
                {id === 'activity' && failedTaskCount > 0 && (
                  <span className="absolute -right-0.5 -top-0.5 h-2 w-2 rounded-full bg-rose-500" />
                )}
              </button>
            ))}
          </div>
        </header>

        {/* Fluid full-width workspace to minimize wasted horizontal space */}
        <main className="w-full flex-1 px-4 py-5 lg:px-6">
          {route.tab === 'library' && (
            <LibraryPage
              selectedSeriesId={route.seriesId}
              onSelectSeries={openSeries}
              onOpenDiscover={openDiscover}
            />
          )}
          {route.tab === 'discover' && <DiscoverPage onOpenSeries={openSeries} />}
          {route.tab === 'rules' && (
            <RulesCenterPage
              activeTab={route.rulesTab}
              onTabChange={(next) => openRules(next)}
            />
          )}
          {route.tab === 'search' && <SearchPage />}
          {route.tab === 'activity' && <ActivityPage onOpenSeries={openSeries} />}
          {route.tab === 'settings' && <SettingsPage onOpenPresets={() => openRules('presets')} />}
        </main>
      </div>
    </div>
  )
}

export default function App() {
  return (
    <FeedbackProvider>
      <AppShell />
    </FeedbackProvider>
  )
}
