import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Edit3, Eye, Play, Plus, Sparkles, Star, Trash2, X } from 'lucide-react'
import { api, type AutoSubscribeRule, type AutoSubscribeRulePayload } from '../api'
import { useFeedback } from './FeedbackProvider'
import { Select } from './Select'
import { TagListInput } from './TagListInput'
import { useSubgroupSuggestions } from '../hooks/useSubgroupSuggestions'

const EMPTY_RULE: AutoSubscribeRulePayload = {
  name: '',
  description: '',
  enabled: true,
  year: 'current_year',
  season: '',
  air_date_from: '',
  regions: ['日本'],
  platforms: ['TV'],
  studios: [],
  include_tags: [],
  tag_match_mode: 'any',
  exclude_tags: [],
  include_keywords: [],
  exclude_keywords: [],
  min_score: 7.5,
  max_rank: null,
  hide_nsfw: true,
  preset_id: null,
  preferred_subgroups: [],
  fallback_subgroups: [],
  allow_any_fallback: false,
  prefer_batch: false,
  max_per_run: 15,
}

const REGION_OPTIONS = ['日本', '中国', '欧美', '韩国', '其他']
const PLATFORM_OPTIONS = ['TV', '剧场版', 'OVA', 'WEB']
const SEASON_LABELS: Record<string, string> = {
  winter: '1月冬',
  spring: '4月春',
  summer: '7月夏',
  fall: '10月秋',
}

export function AutoSubscribePanel() {
  const qc = useQueryClient()
  const { toast, confirmDialog } = useFeedback()
  const [editingId, setEditingId] = useState<number | 'new' | null>(null)
  const [form, setForm] = useState<AutoSubscribeRulePayload>(EMPTY_RULE)
  const [notice, setNotice] = useState('')
  const [err, setErr] = useState('')
  const [previewData, setPreviewData] = useState<{
    ruleName: string
    items: Array<Record<string, unknown>>
  } | null>(null)

  const rulesQuery = useQuery({
    queryKey: ['auto-subscribe-rules'],
    queryFn: api.listAutoSubscribeRules,
  })

  const presetsQuery = useQuery({
    queryKey: ['presets'],
    queryFn: api.listPresets,
  })

  const webSubgroupSuggestions = useSubgroupSuggestions('web')

  const saveMut = useMutation({
    mutationFn: () =>
      editingId === 'new'
        ? api.createAutoSubscribeRule(form)
        : api.updateAutoSubscribeRule(editingId as number, form),
    onSuccess: (r) => {
      setEditingId(null)
      setErr('')
      const msg = `已保存自动订阅规则「${r.name}」`
      setNotice(msg)
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['auto-subscribe-rules'] })
    },
    onError: (e) => setErr(e instanceof Error ? e.message : String(e)),
  })

  const toggleMut = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) =>
      api.toggleAutoSubscribeRule(id, enabled),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['auto-subscribe-rules'] }),
  })

  const deleteMut = useMutation({
    mutationFn: api.deleteAutoSubscribeRule,
    onSuccess: () => {
      setNotice('已删除自动订阅规则')
      toast.success('已删除自动订阅规则')
      qc.invalidateQueries({ queryKey: ['auto-subscribe-rules'] })
    },
  })

  const runAllMut = useMutation({
    mutationFn: () => api.runAllAutoSubscribeRules(false),
    onSuccess: (res) => {
      const msg = `已执行 ${res.rules_evaluated} 条启用规则，新自动订阅 ${res.total_subscribed} 部作品`
      setNotice(msg)
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['auto-subscribe-rules'] })
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['catalog-browse'] })
    },
    onError: (e) => {
      const msg = `执行失败: ${e instanceof Error ? e.message : String(e)}`
      setNotice(msg)
      toast.error(msg)
    },
  })

  async function handleRunRule(rule: AutoSubscribeRule, dryRun: boolean) {
    setNotice('')
    try {
      const res = await api.runAutoSubscribeRule(rule.id, dryRun)
      if (dryRun) {
        setPreviewData({ ruleName: rule.name, items: res.items })
      } else {
        setNotice(
          `规则「${rule.name}」命中 ${res.matched_count} 部，成功自动订阅 ${res.subscribed_count ?? 0} 部`,
        )
        qc.invalidateQueries({ queryKey: ['auto-subscribe-rules'] })
        qc.invalidateQueries({ queryKey: ['series'] })
        qc.invalidateQueries({ queryKey: ['catalog-browse'] })
      }
    } catch (e) {
      setNotice(`执行失败: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  function openNew() {
    const defPreset = (presetsQuery.data || []).find((p) => p.is_default) || presetsQuery.data?.[0]
    const presetSubs = [...(defPreset?.preferred_subgroups || [])]
    const presetFallbacks = [...(defPreset?.fallback_subgroups || [])]
    setForm({
      ...EMPTY_RULE,
      preset_id: defPreset?.id ?? null,
      preferred_subgroups: presetSubs,
      fallback_subgroups: presetFallbacks,
      allow_any_fallback: Boolean(defPreset?.allow_any_fallback),
      prefer_batch: Boolean(defPreset?.prefer_batch),
    })
    setErr('')
    setEditingId('new')
  }

  function handleSelectPreset(nextPresetId: number | null) {
    const preset = nextPresetId
      ? (presetsQuery.data || []).find((p) => p.id === nextPresetId)
      : null
    const presetSubs = [...(preset?.preferred_subgroups || [])]
    const presetFallbacks = [...(preset?.fallback_subgroups || [])]
    setForm((prev) => ({
      ...prev,
      preset_id: nextPresetId,
      preferred_subgroups: presetSubs,
      fallback_subgroups: presetFallbacks,
      allow_any_fallback: Boolean(preset?.allow_any_fallback),
      prefer_batch: Boolean(preset?.prefer_batch),
    }))
  }

  function openEdit(r: AutoSubscribeRule) {
    const subs = [...(r.preferred_subgroups || [])]
    const fbs = [...(r.fallback_subgroups || [])]
    setForm({
      name: r.name,
      description: r.description,
      enabled: r.enabled,
      year: r.year,
      season: r.season,
      air_date_from: r.air_date_from,
      regions: [...(r.regions || [])],
      platforms: [...(r.platforms || [])],
      studios: [...(r.studios || [])],
      include_tags: [...(r.include_tags || [])],
      tag_match_mode: r.tag_match_mode,
      exclude_tags: [...(r.exclude_tags || [])],
      include_keywords: [...(r.include_keywords || [])],
      exclude_keywords: [...(r.exclude_keywords || [])],
      min_score: r.min_score,
      max_rank: r.max_rank,
      hide_nsfw: r.hide_nsfw,
      preset_id: r.preset_id,
      preferred_subgroups: subs,
      fallback_subgroups: fbs,
      allow_any_fallback: Boolean(r.allow_any_fallback),
      prefer_batch: Boolean(r.prefer_batch),
      max_per_run: r.max_per_run,
    })
    setErr('')
    setEditingId(r.id)
  }

  function patch<K extends keyof AutoSubscribeRulePayload>(
    key: K,
    value: AutoSubscribeRulePayload[K],
  ) {
    setForm((prev) => ({ ...prev, [key]: value }))
  }

  function toggleListVal(key: 'regions' | 'platforms', val: string) {
    const cur = form[key]
    patch(key, cur.includes(val) ? cur.filter((x) => x !== val) : [...cur, val])
  }

  const presetMap = new Map((presetsQuery.data || []).map((p) => [p.id, p]))
  const rules = rulesQuery.data || []

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/50 p-4">
        <div>
          <h2 className="flex items-center gap-2 text-base font-bold text-white">
            <Sparkles className="h-4 w-4 text-emerald-400" /> Bangumi 自动订阅规则
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            每次同步 Bangumi 每日放送 / Archive 归档后自动检测命中条目，按所选「订阅预设」自动加入动画库追更
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => runAllMut.mutate()}
            disabled={runAllMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <Play className="h-3.5 w-3.5 text-emerald-400" />
            {runAllMut.isPending ? '执行中...' : '立即执行全部启用规则'}
          </button>
          <button
            onClick={openNew}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-500"
          >
            <Plus className="h-3.5 w-3.5" /> 新建自动订阅规则
          </button>
        </div>
      </div>

      {notice && (
        <div className="flex items-center justify-between rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-4 py-2 text-sm text-indigo-200">
          <span>{notice}</span>
          <button onClick={() => setNotice('')}>
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {rules.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-800 py-16 text-center">
          <Sparkles className="mb-3 h-9 w-9 text-slate-600" />
          <p className="text-sm text-slate-300">还没有设置自动订阅规则</p>
          <p className="mt-1 text-xs text-slate-500">
            例如：自动订阅「今年开播 + 日本 TV + MADHOUSE / 京阿尼 + 评分 ≥ 7.5」并套用 115 或 qBittorrent 预设
          </p>
          <button
            onClick={openNew}
            className="mt-4 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500"
          >
            + 创建第一条自动订阅规则
          </button>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {rules.map((r) => {
            const preset = r.preset_id ? presetMap.get(r.preset_id) : null
            return (
              <div
                key={r.id}
                className="flex h-full min-h-[250px] flex-col justify-between rounded-2xl border border-slate-800 bg-slate-900/60 p-5"
              >
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h3 className="text-base font-bold text-white">{r.name}</h3>
                      {r.description && <p className="mt-0.5 text-xs text-slate-400">{r.description}</p>}
                    </div>
                    <button
                      onClick={() => toggleMut.mutate({ id: r.id, enabled: !r.enabled })}
                      className={`shrink-0 rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                        r.enabled
                          ? 'bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40'
                          : 'bg-slate-800 text-slate-400'
                      }`}
                    >
                      {r.enabled ? '已启用' : '已暂停'}
                    </button>
                  </div>

                  <div className="flex flex-wrap gap-1.5 text-xs">
                    {r.year && (
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-200">
                        年份: {r.year === 'current_year' ? '当年' : r.year}
                      </span>
                    )}
                    {r.season && (
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-200">
                        {SEASON_LABELS[r.season] || r.season}
                      </span>
                    )}
                    {r.air_date_from && (
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-300">
                        放送 ≥ {r.air_date_from}
                      </span>
                    )}
                    {r.regions.length > 0 && (
                      <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">
                        地区: {r.regions.join('/')}
                      </span>
                    )}
                    {r.platforms.length > 0 && (
                      <span className="rounded bg-sky-500/15 px-2 py-0.5 text-sky-300">
                        {r.platforms.join('/')}
                      </span>
                    )}
                    {r.studios.length > 0 && (
                      <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-indigo-300">
                        制作: {r.studios.join(', ')}
                      </span>
                    )}
                    {r.include_tags.length > 0 && (
                      <span className="rounded bg-fuchsia-500/15 px-2 py-0.5 text-fuchsia-300">
                        标签({r.tag_match_mode === 'all' ? '全部' : '任一'}): {r.include_tags.join(', ')}
                      </span>
                    )}
                    {r.min_score && (
                      <span className="rounded bg-amber-500/15 px-2 py-0.5 text-amber-300">
                        评分 ≥ {r.min_score}
                      </span>
                    )}
                    {r.max_rank && (
                      <span className="rounded bg-amber-500/15 px-2 py-0.5 text-amber-300">
                        排名 ≤ {r.max_rank}
                      </span>
                    )}
                  </div>

                  <div className="rounded-xl bg-slate-950/60 px-3 py-2 text-xs text-slate-400 space-y-1">
                    <div>
                      套用预设：
                      <span className="text-indigo-300">
                        {preset
                          ? `${preset.name} (${preset.downloader_type === 'qbittorrent' ? 'qB' : '115'})`
                          : '全局默认'}
                      </span>
                    </div>
                    {(r.preferred_subgroups || []).length > 0 && (
                      <div className="truncate">
                        首选字幕组：
                        <span className="text-emerald-300">{r.preferred_subgroups.join(' > ')}</span>
                      </div>
                    )}
                    {((r.fallback_subgroups || []).length > 0 || r.allow_any_fallback) && (
                      <div className="truncate">
                        备选字幕组：
                        <span className="text-amber-300">
                          {(r.fallback_subgroups || []).length > 0
                            ? `${r.fallback_subgroups.join(', ')}${r.allow_any_fallback ? '（未命中允许任意组兜底）' : ''}`
                            : '允许任意通过过滤的字幕组兜底'}
                        </span>
                      </div>
                    )}
                    <div className="flex justify-between">
                      <span>累计自动订阅: {r.total_subscribed_count} 部</span>
                      <span>单次上限: {r.max_per_run} 部</span>
                    </div>
                  </div>
                </div>

                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-3 text-xs">
                  <div className="flex gap-1.5">
                    <button
                      onClick={() => handleRunRule(r, true)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1 text-slate-200 hover:bg-slate-800"
                    >
                      <Eye className="h-3.5 w-3.5" /> 预览命中
                    </button>
                    <button
                      onClick={() => handleRunRule(r, false)}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-600/90 px-2.5 py-1 text-white hover:bg-emerald-500"
                    >
                      <Play className="h-3.5 w-3.5" /> 立即执行
                    </button>
                  </div>
                  <div className="flex gap-1.5">
                    <button
                      onClick={() => openEdit(r)}
                      className="rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800"
                      title="编辑"
                    >
                      <Edit3 className="h-3.5 w-3.5" />
                    </button>
                    <button
                      onClick={async () => {
                        const ok = await confirmDialog({
                          title: `确定删除自动订阅规则「${r.name}」吗？`,
                          description: '删除后仅停止后续自动匹配，不影响已订阅的番剧。',
                          confirmText: '确认删除',
                          danger: true,
                        })
                        if (ok) deleteMut.mutate(r.id)
                      }}
                      className="rounded-lg bg-rose-500/15 p-1.5 text-rose-400 hover:bg-rose-500/25"
                      title="删除"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* Preview Matches Modal */}
      {previewData && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-5 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-base font-bold text-white">
                  命中预览：{previewData.ruleName}（共 {previewData.items.length} 部未订阅作品）
                </h3>
                <p className="text-xs text-slate-400">已自动排除你动画库里已经订阅的作品</p>
              </div>
              <button onClick={() => setPreviewData(null)} className="text-slate-400 hover:text-white">
                <X className="h-5 w-5" />
              </button>
            </div>
            {previewData.items.length === 0 ? (
              <p className="py-10 text-center text-sm text-slate-500">当前没有符合该规则的新条目</p>
            ) : (
              <div className="space-y-2">
                {previewData.items.map((it) => (
                  <div
                    key={String(it.bangumi_id)}
                    className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/70 px-3.5 py-2.5 text-xs"
                  >
                    <div className="min-w-0 pr-3">
                      <p className="truncate font-semibold text-white">{String(it.title)}</p>
                      <p className="mt-0.5 text-slate-400">
                        {[
                          `BGM #${it.bangumi_id}`,
                          it.air_date,
                          it.region,
                          it.platform,
                          it.studio,
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </p>
                    </div>
                    {Number(it.score) > 0 && (
                      <span className="inline-flex shrink-0 items-center gap-0.5 text-amber-400">
                        <Star className="h-3 w-3 fill-amber-400" /> {Number(it.score).toFixed(1)}
                      </span>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Create / Edit Rule Modal (does NOT close on outside backdrop click) */}
      {editingId !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-bold text-white">
                {editingId === 'new' ? '新建自动订阅规则' : '编辑自动订阅规则'}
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
                  placeholder="例如：2026 高分日漫新番"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">备注说明</span>
                <input
                  value={form.description}
                  onChange={(e) => patch('description', e.target.value)}
                  placeholder="可选说明"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">命中后套用的「订阅预设」</span>
                <Select
                  value={form.preset_id ?? ''}
                  onChange={(e) =>
                    handleSelectPreset(e.target.value ? Number(e.target.value) : null)
                  }
                  className="mt-1 w-full rounded-lg border border-indigo-500/50 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">（不使用预设）</option>
                  {(presetsQuery.data || []).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} [{p.downloader_type === 'qbittorrent' ? 'qB' : '115'} / {p.transfer_mode || '跟随工作流'}]
                    </option>
                  ))}
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">单次最多自动订阅数量（安全阀）</span>
                <input
                  type="number"
                  min={1}
                  max={200}
                  value={form.max_per_run}
                  onChange={(e) => patch('max_per_run', Number(e.target.value) || 20)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <div className="block sm:col-span-2">
                <span className="text-xs text-slate-400">
                  首选字幕组（选预设自动填入，可拖动调整顺位）
                </span>
                <TagListInput
                  value={form.preferred_subgroups}
                  onChange={(next) => patch('preferred_subgroups', next)}
                  tone="emerald"
                  showRank
                  suggestions={webSubgroupSuggestions}
                  excludeValues={form.fallback_subgroups}
                  placeholder="点选或输入名称/拼音筛选"
                  emptyText="点击 + 添加首选字幕组"
                />
              </div>

              <div className="block sm:col-span-2">
                <span className="text-xs text-slate-400">
                  备选字幕组（可拖动排序，可多源，首选更新后自动洗版替换）
                </span>
                <TagListInput
                  value={form.fallback_subgroups}
                  onChange={(next) => patch('fallback_subgroups', next)}
                  tone="amber"
                  showRank
                  suggestions={webSubgroupSuggestions}
                  excludeValues={form.preferred_subgroups}
                  placeholder="点选或输入名称/拼音筛选"
                  emptyText="点击 + 添加备选字幕组"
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
                  <strong className="text-amber-300">未命中备选字幕组时允许任意其他组兜底</strong>
                  <span className="block text-[11px] text-slate-400">
                    搜索不到首选和上方设置的备选字幕组时，允许任意其他通过过滤的字幕组作为备选
                  </span>
                </span>
              </label>

              <label className="flex items-start gap-2 rounded-lg border border-cyan-500/25 bg-cyan-500/5 px-3 py-2 text-xs text-slate-200 sm:col-span-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={Boolean(form.prefer_batch)}
                  onChange={(e) => patch('prefer_batch', e.target.checked)}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded accent-cyan-500"
                />
                <span>
                  <strong className="text-cyan-300">合集优先（老番优先打包下载全季）</strong>
                  <span className="block text-[11px] text-slate-400">
                    缺失 ≥ 2 集且存在同等顺位合集包时，优先打包下载，无合集则自动回退单集
                  </span>
                </span>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">放送年份</span>
                <Select
                  value={form.year}
                  onChange={(e) => patch('year', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">不限年份</option>
                  <option value="current_year">当年（动态）</option>
                  <option value="2026">2026 年</option>
                  <option value="2025">2025 年</option>
                  <option value="2024">2024 年</option>
                  <option value="2020s">2020 年代</option>
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">放送季度</span>
                <Select
                  value={form.season}
                  onChange={(e) =>
                    patch('season', e.target.value as '' | 'winter' | 'spring' | 'summer' | 'fall')
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">不限季度</option>
                  <option value="winter">1月冬</option>
                  <option value="spring">4月春</option>
                  <option value="summer">7月夏</option>
                  <option value="fall">10月秋</option>
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">最早放送日期（可选，如 2026-01-01）</span>
                <input
                  value={form.air_date_from}
                  onChange={(e) => patch('air_date_from', e.target.value)}
                  placeholder="YYYY-MM-DD"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <div className="grid grid-cols-2 gap-2">
                <label className="block">
                  <span className="text-xs text-slate-400">最低评分</span>
                  <input
                    type="number"
                    step="0.1"
                    min={0}
                    max={10}
                    value={form.min_score ?? ''}
                    onChange={(e) =>
                      patch('min_score', e.target.value === '' ? null : Number(e.target.value))
                    }
                    placeholder="如 7.5"
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-400">最高排名 ≤</span>
                  <input
                    type="number"
                    min={1}
                    value={form.max_rank ?? ''}
                    onChange={(e) =>
                      patch('max_rank', e.target.value === '' ? null : Number(e.target.value))
                    }
                    placeholder="如 500"
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                  />
                </label>
              </div>

              <div className="sm:col-span-2 flex flex-wrap items-center gap-4 text-xs">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-slate-400">地区（不选即全部）：</span>
                  {REGION_OPTIONS.map((r) => (
                    <button
                      type="button"
                      key={r}
                      onClick={() => toggleListVal('regions', r)}
                      className={`rounded-md px-2.5 py-1 ${
                        form.regions.includes(r)
                          ? 'bg-emerald-600 text-white'
                          : 'bg-slate-800 text-slate-400'
                      }`}
                    >
                      {r}
                    </button>
                  ))}
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-slate-400">形式：</span>
                  {PLATFORM_OPTIONS.map((p) => (
                    <button
                      type="button"
                      key={p}
                      onClick={() => toggleListVal('platforms', p)}
                      className={`rounded-md px-2.5 py-1 ${
                        form.platforms.includes(p)
                          ? 'bg-sky-600 text-white'
                          : 'bg-slate-800 text-slate-400'
                      }`}
                    >
                      {p}
                    </button>
                  ))}
                </div>
              </div>

              <div className="block sm:col-span-2">
                <span className="text-xs text-slate-400">制作公司（命中任一即符合）</span>
                <TagListInput
                  value={form.studios}
                  onChange={(next) => patch('studios', next)}
                  tone="sky"
                  placeholder="如 MADHOUSE、CloverWorks、MAPPA"
                  emptyText="留空不限，点击 + 添加制作公司"
                />
              </div>

              <div className="block sm:col-span-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs text-slate-400">包含标签</span>
                  <Select
                    value={form.tag_match_mode}
                    onChange={(e) => patch('tag_match_mode', e.target.value as 'any' | 'all')}
                    className="rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 text-[11px] text-slate-200"
                  >
                    <option value="any">命中任一标签即可</option>
                    <option value="all">需同时命中全部标签</option>
                  </Select>
                </div>
                <TagListInput
                  value={form.include_tags}
                  onChange={(next) => patch('include_tags', next)}
                  tone="indigo"
                  placeholder="如 奇幻、治愈、原创"
                  emptyText="留空不限，点击 + 添加包含标签"
                />
              </div>

              <div className="block sm:col-span-2">
                <span className="text-xs text-slate-400">排除标签</span>
                <TagListInput
                  value={form.exclude_tags}
                  onChange={(next) => patch('exclude_tags', next)}
                  tone="rose"
                  placeholder="如 泡面番、少儿"
                  emptyText="点击 + 添加排除标签"
                />
              </div>

              <div className="block sm:col-span-2">
                <span className="text-xs text-slate-400">标题必须包含关键词</span>
                <TagListInput
                  value={form.include_keywords}
                  onChange={(next) => patch('include_keywords', next)}
                  tone="sky"
                  placeholder="输入关键词后回车"
                  emptyText="留空不限，点击 + 添加"
                />
              </div>

              <div className="block sm:col-span-2">
                <span className="text-xs text-slate-400">标题排除关键词</span>
                <TagListInput
                  value={form.exclude_keywords}
                  onChange={(next) => patch('exclude_keywords', next)}
                  tone="rose"
                  placeholder="如 总集篇、剧场版"
                  emptyText="点击 + 添加排除关键词"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-6 text-xs text-slate-200">
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.hide_nsfw}
                  onChange={(e) => patch('hide_nsfw', e.target.checked)}
                />
                排除 NSFW 条目
              </label>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.enabled}
                  onChange={(e) => patch('enabled', e.target.checked)}
                />
                启用该规则（随每日放送/归档同步自动执行）
              </label>
            </div>

            <div className="flex justify-end gap-2 border-t border-slate-800 pt-3">
              <button
                onClick={() => setEditingId(null)}
                className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 hover:bg-slate-800"
              >
                取消
              </button>
              <button
                onClick={() => saveMut.mutate()}
                disabled={saveMut.isPending || !form.name.trim()}
                className="rounded-lg bg-indigo-600 px-5 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {saveMut.isPending ? '保存中...' : '保存规则'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
