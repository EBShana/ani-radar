import { useState } from 'react'
import { Activity, Compass, Library, Radar, Search, Settings, Sliders } from 'lucide-react'
import { LibraryPage } from './pages/LibraryPage'
import { DiscoverPage } from './pages/DiscoverPage'
import { SearchPage } from './pages/SearchPage'
import { ActivityPage } from './pages/ActivityPage'
import { PresetsPage } from './pages/PresetsPage'
import { SettingsPage } from './pages/SettingsPage'

type Tab = 'library' | 'discover' | 'presets' | 'search' | 'activity' | 'settings'

const NAV_ITEMS: Array<{ id: Tab; label: string; icon: typeof Library }> = [
  { id: 'library', label: '动漫库', icon: Library },
  { id: 'discover', label: 'Bangumi 目录', icon: Compass },
  { id: 'presets', label: '订阅预设', icon: Sliders },
  { id: 'search', label: '资源搜索', icon: Search },
  { id: 'activity', label: '活动队列', icon: Activity },
  { id: 'settings', label: '系统设置', icon: Settings },
]

export default function App() {
  const [tab, setTab] = useState<Tab>('library')

  return (
    <div className="flex min-h-screen bg-slate-950 text-slate-100">
      {/* Narrow, sticky full-height left sidebar */}
      <aside className="sticky top-0 hidden h-screen w-44 shrink-0 flex-col overflow-y-auto border-r border-slate-800/80 bg-slate-900/50 px-2.5 py-4 md:flex">
        <div className="mb-6 flex items-center gap-2 px-1.5">
          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-lg shadow-indigo-500/20">
            <Radar className="h-4 w-4" />
          </div>
          <div className="min-w-0">
            <div className="truncate text-sm font-bold tracking-tight text-white">Ani-Radar</div>
            <div className="truncate text-[10px] text-slate-400">BGM · 115 · BT</div>
          </div>
        </div>

        <nav className="space-y-1">
          {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => setTab(id)}
              className={`flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-xs font-medium transition ${
                tab === id
                  ? 'bg-indigo-600 text-white shadow-md shadow-indigo-600/20'
                  : 'text-slate-400 hover:bg-slate-800/70 hover:text-slate-100'
              }`}
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className="truncate">{label}</span>
            </button>
          ))}
        </nav>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center justify-between border-b border-slate-800/80 bg-slate-900/85 px-3 py-2.5 backdrop-blur md:hidden">
          <div className="flex items-center gap-2 text-sm font-bold text-white">
            <Radar className="h-4 w-4 text-indigo-400" /> Ani-Radar
          </div>
          <div className="flex gap-1">
            {NAV_ITEMS.map(({ id, icon: Icon }) => (
              <button
                key={id}
                onClick={() => setTab(id)}
                className={`rounded-lg p-1.5 ${
                  tab === id ? 'bg-indigo-600 text-white' : 'text-slate-400'
                }`}
              >
                <Icon className="h-4 w-4" />
              </button>
            ))}
          </div>
        </header>

        {/* Fluid full-width workspace to minimize wasted horizontal space */}
        <main className="w-full flex-1 px-4 py-5 lg:px-6">
          {tab === 'library' && <LibraryPage onOpenDiscover={() => setTab('discover')} />}
          {tab === 'discover' && <DiscoverPage />}
          {tab === 'presets' && <PresetsPage />}
          {tab === 'search' && <SearchPage />}
          {tab === 'activity' && <ActivityPage />}
          {tab === 'settings' && <SettingsPage onOpenPresets={() => setTab('presets')} />}
        </main>
      </div>
    </div>
  )
}
