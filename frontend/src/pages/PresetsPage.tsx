import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Copy, Edit3, Plus, Star, Trash2, X } from 'lucide-react'
import { api, type SubscriptionPreset, type SubscriptionPresetPayload } from '../api'

const EMPTY_FORM: SubscriptionPresetPayload = {
  name: '',
  description: '',
  is_default: false,
  downloader_type: 'p115',
  transfer_mode: 'move',
  target_dir: '',
  group_id: '',
  naming_preset_id: '',
  scrape: true,
  conflict_policy: '',
  channels: ['mikan', 'dmhy', 'nyaa'],
  preferred_subgroups: ['LoliHouse', 'VCB-Studio', 'ANi'],
  include_keywords: [],
  exclude_keywords: ['生肉', '720p'],
  preferred_resolutions: ['1080p', '2160p', '720p'],
  preferred_languages: ['CHS', 'Bilingual'],
  min_size_mb: null,
  max_size_mb: null,
}

function toCsv(arr: string[]): string {
  return (arr || []).join(', ')
}

function fromCsv(str: string): string[] {
  return str
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
}

export function PresetsPage() {
  const qc = useQueryClient()
  const [editingId, setEditingId] = useState<number | 'new' | null>(null)
  const [form, setForm] = useState<SubscriptionPresetPayload>(EMPTY_FORM)
  const [notice, setNotice] = useState('')
  const [err, setErr] = useState('')

  const presetsQuery = useQuery({
    queryKey: ['presets'],
    queryFn: api.listPresets,
  })

  const saveMut = useMutation({
    mutationFn: () =>
      editingId === 'new'
        ? api.createPreset(form)
        : api.updatePreset(editingId as number, form),
    onSuccess: (p) => {
      setEditingId(null)
      setErr('')
      setNotice(`已保存订阅预设「${p.name}」`)
      qc.invalidateQueries({ queryKey: ['presets'] })
    },
    onError: (e) => setErr(e instanceof Error ? e.message : String(e)),
  })

  const defaultMut = useMutation({
    mutationFn: api.setDefaultPreset,
    onSuccess: (p) => {
      setNotice(`已将「${p.name}」设为默认订阅预设`)
      qc.invalidateQueries({ queryKey: ['presets'] })
    },
  })

  const deleteMut = useMutation({
    mutationFn: api.deletePreset,
    onSuccess: () => {
      setNotice('已删除订阅预设')
      qc.invalidateQueries({ queryKey: ['presets'] })
    },
  })

  function openNew() {
    setForm({ ...EMPTY_FORM })
    setErr('')
    setEditingId('new')
  }

  function openEdit(p: SubscriptionPreset) {
    setForm({
      name: p.name,
      description: p.description,
      is_default: p.is_default,
      downloader_type: p.downloader_type,
      transfer_mode: p.transfer_mode,
      target_dir: p.target_dir,
      group_id: p.group_id,
      naming_preset_id: p.naming_preset_id,
      scrape: p.scrape,
      conflict_policy: p.conflict_policy,
      channels: [...(p.channels || [])],
      preferred_subgroups: [...(p.preferred_subgroups || [])],
      include_keywords: [...(p.include_keywords || [])],
      exclude_keywords: [...(p.exclude_keywords || [])],
      preferred_resolutions: [...(p.preferred_resolutions || [])],
      preferred_languages: [...(p.preferred_languages || [])],
      min_size_mb: p.min_size_mb,
      max_size_mb: p.max_size_mb,
    })
    setErr('')
    setEditingId(p.id)
  }

  function openDuplicate(p: SubscriptionPreset) {
    openEdit({ ...p, name: `${p.name} (副本)`, is_default: false })
    setEditingId('new')
  }

  function patch<K extends keyof SubscriptionPresetPayload>(
    key: K,
    value: SubscriptionPresetPayload[K],
  ) {
    setForm((prev) => ({ ...prev, [key]: value }))
  }

  const presets = presetsQuery.data || []

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">订阅规则预设中心</h1>
          <p className="text-sm text-slate-400">
            集中管理下载渠道（115 / qBittorrent）、整理模式、目录与过滤评分规则；订阅新番时一键选用
          </p>
        </div>
        <button
          onClick={openNew}
          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
        >
          <Plus className="h-4 w-4" /> 新建规则预设
        </button>
      </div>

      {notice && (
        <div className="flex items-center justify-between rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2 text-sm text-emerald-300">
          <span>{notice}</span>
          <button onClick={() => setNotice('')}>
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Preset Cards Grid */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 xl:grid-cols-3">
        {presets.map((p) => (
          <div
            key={p.id}
            className={`flex flex-col justify-between rounded-2xl border p-5 transition ${
              p.is_default
                ? 'border-indigo-500/60 bg-indigo-950/20'
                : 'border-slate-800 bg-slate-900/60'
            }`}
          >
            <div className="space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-bold text-white">{p.name}</h3>
                    {p.is_default && (
                      <span className="inline-flex items-center gap-1 rounded-full bg-indigo-500/20 px-2 py-0.5 text-[11px] font-medium text-indigo-300">
                        <Star className="h-3 w-3 fill-indigo-400" /> 默认
                      </span>
                    )}
                  </div>
                  {p.description && <p className="mt-1 text-xs text-slate-400">{p.description}</p>}
                </div>
              </div>

              <div className="flex flex-wrap gap-1.5 text-xs">
                <span
                  className={`rounded-md px-2 py-0.5 font-medium ${
                    p.downloader_type === 'qbittorrent'
                      ? 'bg-sky-500/20 text-sky-300'
                      : 'bg-emerald-500/20 text-emerald-300'
                  }`}
                >
                  {p.downloader_type === 'qbittorrent' ? 'qBittorrent (BT)' : '115 云端离线'}
                </span>
                <span className="rounded-md bg-slate-800 px-2 py-0.5 text-slate-300">
                  {p.transfer_mode === 'hardlink' ? '硬链接保种' : '云端移动'}
                </span>
                <span className="rounded-md bg-slate-800 px-2 py-0.5 text-slate-300">
                  {p.scrape ? '自动刮削' : '不刮削'}
                </span>
                {p.target_dir && (
                  <span className="truncate rounded-md bg-slate-800 px-2 py-0.5 text-slate-400">
                    目标: {p.target_dir}
                  </span>
                )}
              </div>

              <div className="space-y-1.5 rounded-xl bg-slate-950/60 p-3 text-xs text-slate-300">
                <div>
                  <span className="text-slate-500">字幕组偏好：</span>
                  {p.preferred_subgroups.length > 0 ? p.preferred_subgroups.join(' > ') : '不限'}
                </div>
                <div>
                  <span className="text-slate-500">排除关键词：</span>
                  {p.exclude_keywords.length > 0 ? p.exclude_keywords.join(', ') : '无'}
                </div>
                {p.include_keywords.length > 0 && (
                  <div>
                    <span className="text-slate-500">必须包含：</span>
                    {p.include_keywords.join(', ')}
                  </div>
                )}
                <div className="flex flex-wrap gap-x-3">
                  <span>
                    <span className="text-slate-500">分辨率：</span>
                    {p.preferred_resolutions.join(' > ') || '默认'}
                  </span>
                  <span>
                    <span className="text-slate-500">渠道：</span>
                    {p.channels.map((c) => c.toUpperCase()).join(' / ')}
                  </span>
                </div>
              </div>
            </div>

            <div className="mt-4 flex items-center justify-between border-t border-slate-800/80 pt-3 text-xs">
              <div className="flex gap-1.5">
                <button
                  onClick={() => openEdit(p)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800"
                >
                  <Edit3 className="h-3.5 w-3.5" /> 编辑
                </button>
                <button
                  onClick={() => openDuplicate(p)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-300 hover:bg-slate-800"
                >
                  <Copy className="h-3.5 w-3.5" /> 复制
                </button>
              </div>
              <div className="flex items-center gap-1.5">
                {!p.is_default && (
                  <button
                    onClick={() => defaultMut.mutate(p.id)}
                    className="inline-flex items-center gap-1 rounded-lg bg-indigo-500/15 px-2.5 py-1.5 text-indigo-300 hover:bg-indigo-500/25"
                  >
                    <Check className="h-3.5 w-3.5" /> 设为默认
                  </button>
                )}
                <button
                  onClick={() => {
                    if (confirm(`确定删除预设「${p.name}」吗？`)) deleteMut.mutate(p.id)
                  }}
                  className="rounded-lg bg-rose-500/15 p-1.5 text-rose-400 hover:bg-rose-500/25"
                  title="删除预设"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>

      {/* Create / Edit Modal (do NOT close on outside backdrop click to protect unsaved edits) */}
      {editingId !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-bold text-white">
                {editingId === 'new' ? '新建订阅规则预设' : '编辑订阅规则预设'}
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
                <span className="text-xs text-slate-400">预设名称 *</span>
                <input
                  value={form.name}
                  onChange={(e) => patch('name', e.target.value)}
                  placeholder="例如：BD收藏 · qBittorrent"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">说明</span>
                <input
                  value={form.description}
                  onChange={(e) => patch('description', e.target.value)}
                  placeholder="简短备注用途"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">下载途径</span>
                <select
                  value={form.downloader_type}
                  onChange={(e) => {
                    const dl = e.target.value as 'p115' | 'qbittorrent'
                    patch('downloader_type', dl)
                    patch('transfer_mode', dl === 'qbittorrent' ? 'hardlink' : 'move')
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="p115">115 网盘云端离线</option>
                  <option value="qbittorrent">qBittorrent (本地 BT 下载)</option>
                </select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">Anime Renamer 整理模式</span>
                <select
                  value={form.transfer_mode}
                  onChange={(e) => patch('transfer_mode', e.target.value as 'move' | 'hardlink')}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="move">move（云端直接移动，推荐 115）</option>
                  <option value="hardlink">hardlink（硬链接保种，推荐 qBittorrent）</option>
                </select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">目标媒体库目录（留空用全局默认）</span>
                <input
                  value={form.target_dir}
                  onChange={(e) => patch('target_dir', e.target.value)}
                  placeholder="例如 115/library/anime 或 library/anime"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">冲突策略</span>
                <select
                  value={form.conflict_policy}
                  onChange={(e) =>
                    patch('conflict_policy', e.target.value as '' | 'skip' | 'overwrite' | 'suffix')
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">沿用全局 / Renamer 设置</option>
                  <option value="skip">skip（跳过冲突）</option>
                  <option value="overwrite">overwrite（覆盖）</option>
                  <option value="suffix">suffix（追加后缀）</option>
                </select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">偏好字幕组（按优先级逗号分隔）</span>
                <input
                  value={toCsv(form.preferred_subgroups)}
                  onChange={(e) => patch('preferred_subgroups', fromCsv(e.target.value))}
                  placeholder="LoliHouse, VCB-Studio, ANi"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">排除关键词（硬过滤，逗号分隔）</span>
                <input
                  value={toCsv(form.exclude_keywords)}
                  onChange={(e) => patch('exclude_keywords', fromCsv(e.target.value))}
                  placeholder="生肉, 720p"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">必须包含关键词（留空不限）</span>
                <input
                  value={toCsv(form.include_keywords)}
                  onChange={(e) => patch('include_keywords', fromCsv(e.target.value))}
                  placeholder="例如 简日, CHS"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">分辨率优先级（逗号分隔）</span>
                <input
                  value={toCsv(form.preferred_resolutions)}
                  onChange={(e) => patch('preferred_resolutions', fromCsv(e.target.value))}
                  placeholder="1080p, 2160p, 720p"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">最小体积（MB，留空不限）</span>
                <input
                  type="number"
                  value={form.min_size_mb ?? ''}
                  onChange={(e) =>
                    patch('min_size_mb', e.target.value === '' ? null : Number(e.target.value))
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">最大体积（MB，留空不限）</span>
                <input
                  type="number"
                  value={form.max_size_mb ?? ''}
                  onChange={(e) =>
                    patch('max_size_mb', e.target.value === '' ? null : Number(e.target.value))
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-5 pt-1 text-xs text-slate-200">
              <div className="flex items-center gap-1.5">
                <span className="text-slate-400">启用的搜索渠道：</span>
                {['mikan', 'dmhy', 'nyaa'].map((ch) => {
                  const active = form.channels.includes(ch)
                  return (
                    <button
                      type="button"
                      key={ch}
                      onClick={() =>
                        patch(
                          'channels',
                          active ? form.channels.filter((x) => x !== ch) : [...form.channels, ch],
                        )
                      }
                      className={`rounded-md px-2 py-1 font-medium uppercase ${
                        active ? 'bg-indigo-600 text-white' : 'bg-slate-800 text-slate-400'
                      }`}
                    >
                      {ch}
                    </button>
                  )
                })}
              </div>
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={form.scrape}
                  onChange={(e) => patch('scrape', e.target.checked)}
                />
                自动本地刮削
              </label>
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={form.is_default}
                  onChange={(e) => patch('is_default', e.target.checked)}
                />
                设为默认预设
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
                {saveMut.isPending ? '保存中...' : '保存预设'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
