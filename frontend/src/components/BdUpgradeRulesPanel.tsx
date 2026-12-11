import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, Disc3, Edit3, Play, Plus, Trash2, X } from 'lucide-react'
import { api, type BdUpgradeRule, type BdUpgradeRulePayload } from '../api'
import { useFeedback } from './FeedbackProvider'
import { TagListInput } from './TagListInput'
import {
  COMMON_BD_INCLUDE_SUGGESTIONS,
  COMMON_EXCLUDE_SUGGESTIONS,
  COMMON_RESOLUTION_SUGGESTIONS,
  useSubgroupSuggestions,
} from '../hooks/useSubgroupSuggestions'

const EMPTY_BD_RULE: BdUpgradeRulePayload = {
  name: '',
  description: '',
  preferred_subgroups: ['VCB-Studio', 'Snow-Raws', 'LoliHouse', 'SweetSub', 'ReinForce'],
  allow_any_fallback: false,
  include_keywords: ['简|繁|CHS|CHT|内封|外挂|字幕'],
  exclude_keywords: ['生肉', '720p', 'RAW'],
  preferred_resolutions: ['1080p', '2160p'],
  channels: ['mikan', 'dmhy', 'nyaa'],
  downloader_type: '',
  transfer_mode: '',
  target_dir: '',
  workflow_preset_id: '',
  delete_old_qb_torrents: true,
  max_backoff_days: 90,
  dormant_after_empty_checks: 0,
}

export function BdUpgradeRulesPanel() {
  const qc = useQueryClient()
  const { toast, confirmDialog } = useFeedback()
  const [editingId, setEditingId] = useState<number | 'new' | null>(null)
  const [form, setForm] = useState<BdUpgradeRulePayload>(EMPTY_BD_RULE)
  const [notice, setNotice] = useState('')
  const [err, setErr] = useState('')

  const rulesQuery = useQuery({
    queryKey: ['bd-rules'],
    queryFn: api.listBdRules,
  })

  const renamerConfigQuery = useQuery({
    queryKey: ['renamer-integration-config'],
    queryFn: api.getRenamerIntegrationConfig,
    retry: false,
  })

  const bdSubgroupSuggestions = useSubgroupSuggestions('bd')

  const saveMut = useMutation({
    mutationFn: () =>
      editingId === 'new'
        ? api.createBdRule(form)
        : api.updateBdRule(editingId as number, form),
    onSuccess: (r) => {
      setEditingId(null)
      setErr('')
      const msg = `已保存 BD 洗版规则「${r.name}」`
      setNotice(msg)
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['bd-rules'] })
    },
    onError: (e) => setErr(e instanceof Error ? e.message : String(e)),
  })

  const deleteMut = useMutation({
    mutationFn: api.deleteBdRule,
    onSuccess: () => {
      const msg = '已删除 BD 洗版规则（已自动解除关联番剧和预设的绑定）'
      setNotice(msg)
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['bd-rules'] })
      qc.invalidateQueries({ queryKey: ['presets'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
  })

  const scanDueMut = useMutation({
    mutationFn: () => api.scanDueBdUpgrades(10, false),
    onSuccess: (res) => {
      const msg = `BD 巡检完成：晋级已完结 ${res.promoted_from_waiting} 部，本次检查到期 ${res.due_checked} 部，成功抓取 BD 全集 ${res.grabbed_count} 部`
      setNotice(msg)
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['tasks'] })
    },
    onError: (e) => {
      const msg = `BD 巡检失败: ${e instanceof Error ? e.message : String(e)}`
      setNotice(msg)
      toast.error(msg)
    },
  })

  function openNew() {
    setForm({ ...EMPTY_BD_RULE })
    setErr('')
    setEditingId('new')
  }

  function openEdit(r: BdUpgradeRule) {
    const next: BdUpgradeRulePayload = {
      name: r.name,
      description: r.description,
      preferred_subgroups: [...(r.preferred_subgroups || [])],
      allow_any_fallback: Boolean(r.allow_any_fallback),
      include_keywords: [...(r.include_keywords || [])],
      exclude_keywords: [...(r.exclude_keywords || [])],
      preferred_resolutions: [...(r.preferred_resolutions || [])],
      channels: [...(r.channels || ['mikan', 'dmhy', 'nyaa'])],
      downloader_type: r.downloader_type || '',
      transfer_mode: r.transfer_mode || '',
      target_dir: r.target_dir || '',
      workflow_preset_id: r.workflow_preset_id || '',
      delete_old_qb_torrents: Boolean(r.delete_old_qb_torrents),
      max_backoff_days: r.max_backoff_days || 90,
      dormant_after_empty_checks: r.dormant_after_empty_checks || 0,
    }
    setForm(next)
    setErr('')
    setEditingId(r.id)
  }

  function openDuplicate(r: BdUpgradeRule) {
    openEdit({ ...r, name: `${r.name} (副本)` })
    setEditingId('new')
  }

  function patch<K extends keyof BdUpgradeRulePayload>(key: K, value: BdUpgradeRulePayload[K]) {
    setForm((prev) => ({ ...prev, [key]: value }))
  }

  function toggleChannel(ch: string) {
    const cur = form.channels || []
    patch('channels', cur.includes(ch) ? cur.filter((x) => x !== ch) : [...cur, ch])
  }

  const rules = rulesQuery.data || []
  const wfPresets = renamerConfigQuery.data?.workflow_presets || []

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-white flex items-center gap-2">
            <Disc3 className="h-4 w-4 text-fuchsia-400" /> BD 全集洗版规则模板
          </h2>
          <p className="text-xs text-slate-400">
            只抓取全季 BD 合集；支持高顺位压制组多次洗版覆盖低顺位、独立下载器/工作流预设、洗版成功后自动清理旧外挂字幕与 qB 旧种及文件，并按作品年限阶梯退避轮询
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => scanDueMut.mutate()}
            disabled={scanDueMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-xl border border-fuchsia-500/40 bg-fuchsia-500/15 px-3.5 py-2 text-xs font-medium text-fuchsia-200 hover:bg-fuchsia-500/25 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            {scanDueMut.isPending ? '巡检中...' : '立即巡检到期 BD'}
          </button>
          <button
            onClick={openNew}
            className="inline-flex items-center gap-1.5 rounded-xl bg-fuchsia-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-fuchsia-500"
          >
            <Plus className="h-3.5 w-3.5" /> 新建 BD 洗版规则
          </button>
        </div>
      </div>

      {notice && (
        <div className="flex items-center justify-between rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-xs text-emerald-300">
          <span>{notice}</span>
          <button onClick={() => setNotice('')}>
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {rules.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 p-10 text-center text-sm text-slate-500">
          暂无 BD 洗版规则，点击右上角新建一套后即可在「订阅预设」或番剧详情中绑定
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3">
          {rules.map((r) => (
            <div
              key={r.id}
              className="flex flex-col justify-between rounded-2xl border border-fuchsia-500/25 bg-slate-900/60 p-5"
            >
              <div className="space-y-3">
                <div>
                  <h3 className="text-base font-bold text-white">{r.name}</h3>
                  {r.description && <p className="mt-1 text-xs text-slate-400">{r.description}</p>}
                </div>

                <div className="flex flex-wrap gap-1.5 text-xs">
                  <span className="rounded-md bg-fuchsia-500/20 px-2 py-0.5 font-medium text-fuchsia-300">
                    仅全集 Batch · 支持多次升阶
                  </span>
                  <span className="rounded-md bg-slate-800 px-2 py-0.5 text-slate-300">
                    下载器:{' '}
                    {r.downloader_type === 'qbittorrent'
                      ? 'qBittorrent'
                      : r.downloader_type === 'p115'
                        ? '115 云端'
                        : '继承番剧'}
                  </span>
                  {r.workflow_preset_id && (
                    <span className="rounded-md bg-indigo-500/20 px-2 py-0.5 text-indigo-300">
                      工作流: {wfPresets.find((w) => w.id === r.workflow_preset_id)?.name || r.workflow_preset_id}
                    </span>
                  )}
                  <span
                    className={`rounded-md px-2 py-0.5 ${
                      r.delete_old_qb_torrents
                        ? 'bg-rose-500/15 text-rose-300'
                        : 'bg-slate-800 text-slate-400'
                    }`}
                  >
                    {r.delete_old_qb_torrents ? '洗后删 qB 旧种+文件' : '保留 qB 旧种'}
                  </span>
                </div>

                <div className="space-y-1.5 rounded-xl bg-slate-950/60 p-3 text-xs text-slate-300">
                  <div>
                    <span className="text-slate-500">BD 发布组顺位：</span>
                    <span className="text-fuchsia-300">
                      {(r.preferred_subgroups || []).length > 0
                        ? r.preferred_subgroups.join(' > ')
                        : '不限（任意过审 BD 全集）'}
                    </span>
                    {r.allow_any_fallback && (r.preferred_subgroups || []).length > 0 && (
                      <span className="ml-1 text-amber-300">（未命中允许任意 BD 兜底）</span>
                    )}
                  </div>
                  {(r.include_keywords || []).length > 0 && (
                    <div>
                      <span className="text-slate-500">必须包含：</span>
                      {r.include_keywords.join(', ')}
                    </div>
                  )}
                  {(r.exclude_keywords || []).length > 0 && (
                    <div>
                      <span className="text-slate-500">排除关键词：</span>
                      {r.exclude_keywords.join(', ')}
                    </div>
                  )}
                  {r.target_dir && (
                    <div className="truncate">
                      <span className="text-slate-500">独立目标目录：</span>
                      {r.target_dir}
                    </div>
                  )}
                  <div className="flex flex-wrap gap-x-3 text-slate-400">
                    <span>最大退避: {r.max_backoff_days} 天</span>
                    <span>
                      休眠阈值:{' '}
                      {r.dormant_after_empty_checks > 0
                        ? `${r.dormant_after_empty_checks} 次未命中`
                        : '永不休眠'}
                    </span>
                  </div>
                </div>
              </div>

              <div className="mt-4 flex items-center justify-between border-t border-slate-800/80 pt-3 text-xs">
                <div className="flex gap-1.5">
                  <button
                    onClick={() => openEdit(r)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800"
                  >
                    <Edit3 className="h-3.5 w-3.5" /> 编辑
                  </button>
                  <button
                    onClick={() => openDuplicate(r)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-300 hover:bg-slate-800"
                  >
                    <Copy className="h-3.5 w-3.5" /> 复制
                  </button>
                </div>
                <button
                  onClick={async () => {
                    const ok = await confirmDialog({
                      title: `确定删除 BD 洗版规则「${r.name}」吗？`,
                      description: '删除后，所有绑定该规则的订阅预设和番剧将自动解除绑定并停止 BD 轮询。',
                      confirmText: '确认删除',
                      danger: true,
                    })
                    if (ok) deleteMut.mutate(r.id)
                  }}
                  className="rounded-lg bg-rose-500/15 p-1.5 text-rose-400 hover:bg-rose-500/25"
                  title="删除规则"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Create / Edit Modal (do NOT close on outside backdrop click) */}
      {editingId !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-bold text-white">
                {editingId === 'new' ? '新建 BD 全集洗版规则' : '编辑 BD 全集洗版规则'}
              </h2>
              <button onClick={() => setEditingId(null)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>

            {err && (
              <div className="rounded-lg bg-rose-500/15 px-3 py-2 text-xs text-rose-300">{err}</div>
            )}

            <div className="grid grid-cols-1 gap-3.5 text-sm sm:grid-cols-2">
              <label className="block">
                <span className="text-xs text-slate-400">规则名称 *</span>
                <input
                  value={form.name}
                  onChange={(e) => patch('name', e.target.value)}
                  placeholder="例如：终极 BD 收藏 · VCB 优先"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">说明备注</span>
                <input
                  value={form.description}
                  onChange={(e) => patch('description', e.target.value)}
                  placeholder="简短描述用途"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <div className="block sm:col-span-2">
                <span className="text-xs text-slate-400">
                  BD 发布/压制组顺位（可拖动调整顺序，靠前优先级更高；高顺位更新时自动覆盖低顺位 BD）
                </span>
                <TagListInput
                  value={form.preferred_subgroups}
                  onChange={(next) => patch('preferred_subgroups', next)}
                  tone="fuchsia"
                  showRank
                  suggestions={bdSubgroupSuggestions}
                  placeholder="点选或输入名称/拼音筛选（如 vcb / snow / loli）"
                  emptyText="点击 + 从常见 BD 发布组选择"
                />
              </div>

              <label className="flex items-start gap-2 rounded-lg border border-amber-500/25 bg-amber-500/5 px-3 py-2 text-xs text-slate-200 sm:col-span-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={Boolean(form.allow_any_fallback)}
                  onChange={(e) => patch('allow_any_fallback', e.target.checked)}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded accent-amber-500"
                />
                <span>
                  <strong className="text-amber-300">未命中上述发布组时允许任意过审 BD 全集兜底</strong>
                  <span className="block text-[11px] text-slate-400">
                    兜底 BD 顺位最低，后续只要列表中的高顺位发布组更新了 BD 全集，仍会自动再次洗版替换
                  </span>
                </span>
              </label>

              <div className="block sm:col-span-2">
                <span className="text-xs text-slate-400">
                  必须包含关键词（单个标签内支持 | 表示“或”，留空不限制）
                </span>
                <TagListInput
                  value={form.include_keywords}
                  onChange={(next) => patch('include_keywords', next)}
                  tone="sky"
                  suggestions={COMMON_BD_INCLUDE_SUGGESTIONS}
                  placeholder="点选或输入，如：简|繁|CHS|CHT|字幕"
                  emptyText="留空不限，点击 + 添加"
                />
              </div>

              <div className="block sm:col-span-2">
                <span className="text-xs text-slate-400">排除关键词（硬过滤）</span>
                <TagListInput
                  value={form.exclude_keywords}
                  onChange={(next) => patch('exclude_keywords', next)}
                  tone="rose"
                  suggestions={COMMON_EXCLUDE_SUGGESTIONS}
                  placeholder="点选或输入排除词后回车（如 生肉、720p、RAW）"
                  emptyText="点击 + 添加排除关键词"
                />
              </div>

              <div className="block sm:col-span-2">
                <span className="text-xs text-slate-400">分辨率优先级（可拖动排序）</span>
                <TagListInput
                  value={form.preferred_resolutions}
                  onChange={(next) => patch('preferred_resolutions', next)}
                  tone="indigo"
                  showRank
                  suggestions={COMMON_RESOLUTION_SUGGESTIONS}
                  placeholder="点选或输入分辨率后回车"
                  emptyText="点击 + 添加分辨率"
                />
              </div>

              <label className="block">
                <span className="text-xs text-slate-400">BD 洗版独立下载器（留空继承番剧设置）</span>
                <select
                  value={form.downloader_type}
                  onChange={(e) => {
                    const dl = e.target.value as '' | 'p115' | 'qbittorrent'
                    patch('downloader_type', dl)
                    if (dl === 'qbittorrent') patch('transfer_mode', 'hardlink')
                    else if (dl === 'p115') patch('transfer_mode', 'move')
                    else patch('transfer_mode', '')
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">继承番剧默认下载器</option>
                  <option value="p115">115 网盘云端离线</option>
                  <option value="qbittorrent">qBittorrent (本地 BT)</option>
                </select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">整理模式（留空跟随下载器/工作流）</span>
                <select
                  value={form.transfer_mode}
                  onChange={(e) => patch('transfer_mode', e.target.value as '' | 'move' | 'hardlink')}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">自动（qB 用 hardlink / 115 用 move）</option>
                  <option value="move">move（直接移动）</option>
                  <option value="hardlink">hardlink（硬链接保种）</option>
                </select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">BD 独立目标目录（留空沿用番剧目录）</span>
                <input
                  value={form.target_dir}
                  onChange={(e) => patch('target_dir', e.target.value)}
                  placeholder="例如 library/anime-bd（留空沿用番剧目录）"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">
                  Anime Renamer 工作流预设（可指定含 SP/特典处理的工作流）
                </span>
                {wfPresets.length > 0 ? (
                  <select
                    value={form.workflow_preset_id}
                    onChange={(e) => patch('workflow_preset_id', e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                  >
                    <option value="">跟随下载器/全局默认工作流</option>
                    {wfPresets.map((w) => (
                      <option key={w.id} value={w.id}>
                        {w.name} ({w.id})
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    value={form.workflow_preset_id}
                    onChange={(e) => patch('workflow_preset_id', e.target.value)}
                    placeholder="留空跟随全局默认，或手填 workflow_preset_id"
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                  />
                )}
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">
                  阶梯退避最大轮询间隔（天，老番无 BD 时逐步拉长至该上限）
                </span>
                <input
                  type="number"
                  min={1}
                  max={365}
                  value={form.max_backoff_days}
                  onChange={(e) => patch('max_backoff_days', Math.max(1, Number(e.target.value) || 90))}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">
                  连续未命中休眠阈值（次，0 表示永不自动休眠）
                </span>
                <input
                  type="number"
                  min={0}
                  max={500}
                  value={form.dormant_after_empty_checks}
                  onChange={(e) =>
                    patch('dormant_after_empty_checks', Math.max(0, Number(e.target.value) || 0))
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <div className="sm:col-span-2">
                <span className="text-xs text-slate-400">搜索资源站渠道</span>
                <div className="mt-1.5 flex flex-wrap gap-2">
                  {['mikan', 'dmhy', 'nyaa'].map((ch) => (
                    <button
                      key={ch}
                      type="button"
                      onClick={() => toggleChannel(ch)}
                      className={`rounded-lg px-3 py-1 text-xs font-medium uppercase transition ${
                        (form.channels || []).includes(ch)
                          ? 'bg-fuchsia-600 text-white'
                          : 'border border-slate-700 bg-slate-950 text-slate-400'
                      }`}
                    >
                      {ch}
                    </button>
                  ))}
                </div>
              </div>

              <label className="flex items-start gap-2 rounded-lg border border-rose-500/25 bg-rose-500/5 px-3 py-2 text-xs text-slate-200 sm:col-span-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={Boolean(form.delete_old_qb_torrents)}
                  onChange={(e) => patch('delete_old_qb_torrents', e.target.checked)}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded accent-rose-500"
                />
                <span>
                  <strong className="text-rose-300">洗版成功后自动删除 qBittorrent 旧种子及对应下载源文件</strong>
                  <span className="block text-[11px] text-slate-400">
                    仅在 Anime Renamer 回调确认新 BD 全集已安全入库后才执行删除，避免双倍占满磁盘空间
                  </span>
                </span>
              </label>
            </div>

            <div className="flex justify-end gap-2 border-t border-slate-800 pt-4">
              <button
                onClick={() => setEditingId(null)}
                className="rounded-lg border border-slate-700 px-4 py-2 text-xs text-slate-300 hover:bg-slate-800"
              >
                取消
              </button>
              <button
                onClick={() => saveMut.mutate()}
                disabled={saveMut.isPending || !form.name.trim()}
                className="rounded-lg bg-fuchsia-600 px-5 py-2 text-xs font-medium text-white hover:bg-fuchsia-500 disabled:opacity-50"
              >
                {saveMut.isPending ? '保存中...' : '保存 BD 洗版规则'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
