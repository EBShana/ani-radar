import { Disc3, FileCode2, Sliders, Sparkles } from 'lucide-react'
import { PresetsPage } from './PresetsPage'
import { NamingPresetsPanel } from '../components/NamingPresetsPanel'
import { BdUpgradeRulesPanel } from '../components/BdUpgradeRulesPanel'
import { AutoSubscribePanel } from '../components/AutoSubscribePanel'

export type RulesTab = 'presets' | 'naming' | 'bd-rules' | 'auto-subscribe'

export function RulesCenterPage({
  activeTab = 'presets',
  onTabChange,
}: {
  activeTab?: RulesTab
  onTabChange?: (next: RulesTab) => void
}) {
  function selectTab(next: RulesTab) {
    onTabChange?.(next)
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">规则中心</h1>
          <p className="text-sm text-slate-400">
            统一管理订阅预设、重命名模板预设、BD 全集洗版规则与 Bangumi 自动订阅规则
          </p>
        </div>

        <div className="inline-flex flex-wrap rounded-xl border border-slate-800 bg-slate-900/80 p-1 text-xs">
          <button
            onClick={() => selectTab('presets')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 font-medium transition ${
              activeTab === 'presets'
                ? 'bg-indigo-600 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Sliders className="h-3.5 w-3.5" /> 订阅预设
          </button>
          <button
            onClick={() => selectTab('naming')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 font-medium transition ${
              activeTab === 'naming'
                ? 'bg-cyan-600 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <FileCode2 className="h-3.5 w-3.5" /> 重命名模板预设
          </button>
          <button
            onClick={() => selectTab('bd-rules')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 font-medium transition ${
              activeTab === 'bd-rules'
                ? 'bg-fuchsia-600 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Disc3 className="h-3.5 w-3.5" /> BD 洗版规则
          </button>
          <button
            onClick={() => selectTab('auto-subscribe')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 font-medium transition ${
              activeTab === 'auto-subscribe'
                ? 'bg-emerald-600 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" /> 自动订阅规则
          </button>
        </div>
      </div>

      {activeTab === 'presets' && <PresetsPage embedded />}
      {activeTab === 'naming' && <NamingPresetsPanel />}
      {activeTab === 'bd-rules' && <BdUpgradeRulesPanel />}
      {activeTab === 'auto-subscribe' && <AutoSubscribePanel />}
    </div>
  )
}
