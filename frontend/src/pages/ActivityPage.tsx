import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Disc3, ExternalLink, RefreshCw, RotateCcw, RotateCw, Search, Trash2 } from 'lucide-react'
import { api } from '../api'
import { useFeedback } from '../components/FeedbackProvider'

const ACTIVE_STATUSES = new Set([
  'pending',
  'submitted',
  'downloading',
  'cloud_completed',
  'waiting_mount',
  'ingesting',
])
const FAILED_STATUSES = new Set(['failed', 'conflict', 'partial'])
const DONE_STATUSES = new Set(['done', 'undone'])
const RETRYABLE_STATUSES = new Set(['failed', 'conflict', 'partial', 'undone'])

const STATUS_META: Record<string, { label: string; cls: string }> = {
  pending: { label: '等待提交', cls: 'bg-slate-800 text-slate-300' },
  submitted: { label: '已提交下载', cls: 'bg-sky-500/20 text-sky-300' },
  downloading: { label: '下载中', cls: 'bg-indigo-500/20 text-indigo-300' },
  cloud_completed: { label: '云端完成', cls: 'bg-cyan-500/20 text-cyan-300' },
  waiting_mount: { label: '等待挂载同步', cls: 'bg-amber-500/20 text-amber-300' },
  ingesting: { label: '整理刮削中', cls: 'bg-purple-500/20 text-purple-300' },
  done: { label: '已完成', cls: 'bg-emerald-500/20 text-emerald-300' },
  conflict: { label: '目标冲突', cls: 'bg-orange-500/20 text-orange-300' },
  partial: { label: '部分失败', cls: 'bg-amber-500/20 text-amber-300' },
  failed: { label: '失败', cls: 'bg-rose-500/20 text-rose-300' },
  undone: { label: '已撤销', cls: 'bg-slate-700 text-slate-400' },
}

type FilterTab = 'all' | 'active' | 'failed' | 'done'

export function ActivityPage({
  onOpenSeries,
}: {
  onOpenSeries?: (seriesId: number) => void
}) {
  const qc = useQueryClient()
  const { toast, confirmDialog } = useFeedback()
  const [filterTab, setFilterTab] = useState<FilterTab>('all')
  const [q, setQ] = useState('')

  const tasksQuery = useQuery({
    queryKey: ['tasks'],
    queryFn: api.listTasks,
    refetchInterval: 5000,
  })

  const pollMut = useMutation({
    mutationFn: api.pollTask,
    onSuccess: (t) => {
      const stLabel = STATUS_META[t.status]?.label || t.status
      toast.info(`已刷新任务 ${t.id} → ${stLabel}`)
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => toast.error(`检测失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const retryMut = useMutation({
    mutationFn: api.retryTask,
    onSuccess: (t) => {
      if (t.status === 'failed') {
        toast.error(`重试任务 ${t.id} 仍失败：${t.error_message}`)
      } else {
        toast.success(`已重新提交任务 ${t.id} → ${STATUS_META[t.status]?.label || t.status}`)
      }
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => toast.error(`重试失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const retryAllMut = useMutation({
    mutationFn: api.retryAllFailedTasks,
    onSuccess: (res) => {
      const msg =
        `批量重试完成：共重试 ${res.total_retried} 条，成功重新流转 ${res.succeeded_count} 条` +
        (res.still_failed_count > 0 ? `，仍有 ${res.still_failed_count} 条失败` : '')
      if (res.still_failed_count > 0) toast.error(msg)
      else toast.success(msg)
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => toast.error(`批量重试失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const undoMut = useMutation({
    mutationFn: api.undoTask,
    onSuccess: () => {
      toast.success('已通过 Anime Renamer 撤销入库并回退分集状态')
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => toast.error(`撤销失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const cleanupMut = useMutation({
    mutationFn: api.cleanupTasks,
    onSuccess: (res) => {
      toast.success(`已清理 ${res.deleted_count} 条历史任务记录`)
      qc.invalidateQueries({ queryKey: ['tasks'] })
    },
    onError: (e) => toast.error(`清理失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const tasks = tasksQuery.data || []
  const activeCount = tasks.filter((t) => ACTIVE_STATUSES.has(t.status)).length
  const failedCount = tasks.filter((t) => FAILED_STATUSES.has(t.status)).length
  const doneCount = tasks.filter((t) => DONE_STATUSES.has(t.status)).length
  const strictFailedCount = tasks.filter((t) => t.status === 'failed').length

  const filteredTasks = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return tasks.filter((t) => {
      if (filterTab === 'active' && !ACTIVE_STATUSES.has(t.status)) return false
      if (filterTab === 'failed' && !FAILED_STATUSES.has(t.status)) return false
      if (filterTab === 'done' && !DONE_STATUSES.has(t.status)) return false
      if (kw) {
        const hay = `${t.id} ${t.source_title} ${t.subgroup || ''} ${t.bangumi_id || ''} ${t.error_message || ''}`.toLowerCase()
        if (!hay.includes(kw)) return false
      }
      return true
    })
  }, [tasks, filterTab, q])

  async function handleCleanup(scope: 'done' | 'failed') {
    const label = scope === 'done' ? '已完成/已撤销' : '失败/异常'
    const ok = await confirmDialog({
      title: `清理所有「${label}」的历史记录？`,
      description: '仅清理活动队列中的历史任务日志，不会删除媒体库视频或下载器里的文件。',
      confirmText: '确认清理',
      danger: scope === 'failed',
    })
    if (ok) cleanupMut.mutate(scope)
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">活动队列 · 全链路追踪</h1>
          <p className="text-sm text-slate-400">
            115 / qBittorrent 进度 → 挂载探活 → Anime Renamer 重命名刮削（每 5 秒自动刷新）
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {strictFailedCount > 0 && (
            <button
              onClick={() => retryAllMut.mutate()}
              disabled={retryAllMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-xl border border-amber-500/40 bg-amber-500/15 px-3.5 py-2 text-xs font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
            >
              <RotateCw className={`h-3.5 w-3.5 ${retryAllMut.isPending ? 'animate-spin' : ''}`} />
              {retryAllMut.isPending ? '批量重试中...' : `重试全部失败 (${strictFailedCount})`}
            </button>
          )}
          {doneCount > 0 && (
            <button
              onClick={() => handleCleanup('done')}
              disabled={cleanupMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-300 hover:bg-slate-800 hover:text-white disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" /> 清理已完成 ({doneCount})
            </button>
          )}
          {failedCount > 0 && (
            <button
              onClick={() => handleCleanup('failed')}
              disabled={cleanupMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" /> 清理失败记录 ({failedCount})
            </button>
          )}
        </div>
      </div>

      {/* Filter Tabs + Quick Search */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-3">
        <div className="flex flex-wrap gap-1.5 text-xs">
          {(
            [
              { id: 'all', label: `全部 (${tasks.length})` },
              { id: 'active', label: `进行中 (${activeCount})` },
              { id: 'failed', label: `失败/异常 (${failedCount})` },
              { id: 'done', label: `已完成 (${doneCount})` },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              onClick={() => setFilterTab(t.id)}
              className={`rounded-lg px-3 py-1.5 font-medium transition ${
                filterTab === t.id
                  ? t.id === 'failed'
                    ? 'bg-rose-600 text-white'
                    : t.id === 'done'
                      ? 'bg-emerald-600 text-white'
                      : 'bg-indigo-600 text-white'
                  : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="过滤标题 / 字幕组 / 任务 ID..."
            className="w-full rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>
      </div>

      <div className="space-y-3">
        {filteredTasks.map((task) => {
          const st = STATUS_META[task.status] || {
            label: task.status,
            cls: 'bg-slate-800 text-slate-300',
          }
          const isActive = ACTIVE_STATUSES.has(task.status)
          const isBdUpgrade = task.upgrade_kind === 'bd'
          return (
            <div
              key={task.id}
              className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2.5"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="font-mono text-xs text-slate-400">{task.id}</span>
                    <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${st.cls}`}>
                      {st.label}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        task.downloader_type === 'qbittorrent'
                          ? 'bg-sky-500/20 text-sky-300'
                          : 'bg-emerald-500/15 text-emerald-300'
                      }`}
                    >
                      {task.downloader_type === 'qbittorrent' ? 'qBittorrent' : '115 云端'}
                    </span>
                    {task.series_id && onOpenSeries ? (
                      <button
                        onClick={() => onOpenSeries(task.series_id!)}
                        className="inline-flex items-center gap-0.5 rounded-full bg-indigo-500/15 px-2 py-0.5 text-[11px] text-indigo-300 hover:bg-indigo-500/30"
                        title="跳转到动画库该番剧详情"
                      >
                        BGM #{task.bangumi_id || task.series_id}
                        <ExternalLink className="h-2.5 w-2.5" />
                      </button>
                    ) : (
                      task.bangumi_id && (
                        <span className="text-xs text-indigo-400">BGM #{task.bangumi_id}</span>
                      )
                    )}
                    {task.season !== null && (
                      <span className="text-xs text-slate-400">
                        S{String(task.season).padStart(2, '0')}
                      </span>
                    )}
                    {task.is_upgrade && (
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          isBdUpgrade
                            ? 'bg-fuchsia-500/25 text-fuchsia-200'
                            : 'bg-violet-500/20 text-violet-300'
                        }`}
                      >
                        {isBdUpgrade && <Disc3 className="h-3 w-3" />}
                        {isBdUpgrade ? 'BD 全集洗版' : '字幕组洗版'}
                      </span>
                    )}
                    {task.subgroup && (
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          task.subgroup_tier === 'preferred'
                            ? 'bg-emerald-500/20 text-emerald-300'
                            : 'bg-amber-500/20 text-amber-300'
                        }`}
                      >
                        {isBdUpgrade ? 'BD' : task.subgroup_tier === 'preferred' ? '首选' : '备选'} ·{' '}
                        {task.subgroup}
                      </span>
                    )}
                  </div>
                  <p className="mt-1 truncate text-sm font-medium text-white" title={task.source_title}>
                    {task.source_title || task.source_url}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {RETRYABLE_STATUSES.has(task.status) && (
                    <button
                      onClick={() => retryMut.mutate(task.id)}
                      disabled={retryMut.isPending}
                      className="inline-flex items-center gap-1 rounded-lg bg-amber-600/90 px-2.5 py-1 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
                    >
                      <RotateCw className="h-3.5 w-3.5" /> 重试
                    </button>
                  )}
                  <button
                    onClick={() => pollMut.mutate(task.id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-800"
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> 检测状态
                  </button>
                  {task.renamer_operation_id && task.status !== 'undone' && (
                    <button
                      onClick={async () => {
                        const ok = await confirmDialog({
                          title: `撤销任务 ${task.id} 的入库操作？`,
                          description:
                            '将调用 Anime Renamer 回滚重命名与刮削结果，并把对应分集状态回退为缺失。',
                          confirmText: '确认撤销',
                          danger: true,
                        })
                        if (ok) undoMut.mutate(task.id)
                      }}
                      className="inline-flex items-center gap-1 rounded-lg bg-rose-500/15 px-2.5 py-1 text-xs text-rose-300 hover:bg-rose-500/25"
                    >
                      <RotateCcw className="h-3.5 w-3.5" /> 撤销入库
                    </button>
                  )}
                </div>
              </div>

              {isActive && (
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className="h-full rounded-full bg-indigo-500 transition-all duration-500"
                    style={{ width: `${Math.max(4, Math.min(100, task.download_progress))}%` }}
                  />
                </div>
              )}

              <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-400">
                <span>进度: {task.download_progress.toFixed(1)}%</span>
                <span>隔离目录: {task.ingest_relative_path || '-'}</span>
                {task.workflow_preset_id && <span>工作流: {task.workflow_preset_id}</span>}
                {task.renamer_operation_id && <span>op_id: {task.renamer_operation_id}</span>}
                {task.ingested_episodes && task.ingested_episodes.length > 0 && (
                  <span className="text-emerald-400">
                    已入库集数: {task.ingested_episodes.join(', ')}
                  </span>
                )}
              </div>

              {task.error_message && (
                <p className="rounded-lg bg-rose-500/10 px-3 py-1.5 text-xs text-rose-300">
                  {task.error_message}
                </p>
              )}
            </div>
          )
        })}
        {filteredTasks.length === 0 && (
          <div className="rounded-2xl border border-dashed border-slate-800 py-16 text-center text-sm text-slate-500">
            {tasks.length === 0 ? '暂无下载或入库任务' : '当前筛选条件下没有匹配的任务'}
          </div>
        )}
      </div>
    </div>
  )
}
