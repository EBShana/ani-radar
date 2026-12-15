import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  CheckSquare,
  Copy,
  Disc3,
  ExternalLink,
  Eye,
  History,
  RefreshCw,
  RotateCcw,
  RotateCw,
  ScrollText,
  Search,
  Sparkles,
  Square,
  Trash2,
  X,
} from 'lucide-react'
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
  ingesting: { label: '内置整理刮削中', cls: 'bg-purple-500/20 text-purple-300' },
  done: { label: '已完成', cls: 'bg-emerald-500/20 text-emerald-300' },
  conflict: { label: '目标冲突', cls: 'bg-orange-500/20 text-orange-300' },
  partial: { label: '部分失败', cls: 'bg-amber-500/20 text-amber-300' },
  failed: { label: '失败', cls: 'bg-rose-500/20 text-rose-300' },
  undone: { label: '已撤销', cls: 'bg-slate-700 text-slate-400' },
}

type ViewTab = 'tasks' | 'operations' | 'logs'
type FilterTab = 'all' | 'active' | 'queued' | 'failed' | 'done'
type OpFilterTab = 'all' | 'done' | 'failed' | 'undone'
type LogLevelFilter = 'ALL' | 'INFO' | 'WARNING' | 'ERROR'

export function ActivityPage({
  onOpenSeries,
}: {
  onOpenSeries?: (seriesId: number) => void
}) {
  const qc = useQueryClient()
  const { toast, confirmDialog } = useFeedback()
  const [viewTab, setViewTab] = useState<ViewTab>('tasks')
  const [filterTab, setFilterTab] = useState<FilterTab>('all')
  const [q, setQ] = useState('')
  const [taskSelectMode, setTaskSelectMode] = useState(false)
  const [selectedTaskIds, setSelectedTaskIds] = useState<Set<string>>(() => new Set())

  const [opFilterTab, setOpFilterTab] = useState<OpFilterTab>('all')
  const [opQ, setOpQ] = useState('')
  const [opSelectMode, setOpSelectMode] = useState(false)
  const [selectedOpIds, setSelectedOpIds] = useState<Set<string>>(() => new Set())

  const [detailOpId, setDetailOpId] = useState<string | null>(null)
  const [logLevel, setLogLevel] = useState<LogLevelFilter>('ALL')
  const [logQ, setLogQ] = useState('')
  const [logAutoRefresh, setLogAutoRefresh] = useState(true)

  const tasksQuery = useQuery({
    queryKey: ['tasks'],
    queryFn: api.listTasks,
    refetchInterval: 5000,
  })

  const p115QuotaQuery = useQuery({
    queryKey: ['p115-quota'],
    queryFn: () => api.getP115Quota(false),
    enabled: viewTab === 'tasks',
    refetchInterval: viewTab === 'tasks' ? 15000 : false,
  })
  const p115Quota = p115QuotaQuery.data

  const opsQuery = useQuery({
    queryKey: ['renamer-operations'],
    queryFn: () => api.listOperations(),
    refetchInterval: viewTab === 'operations' ? 8000 : false,
  })

  const logsQuery = useQuery({
    queryKey: ['app-logs', logLevel, logQ],
    queryFn: () => api.getLogs({ level: logLevel === 'ALL' ? '' : logLevel, q: logQ, limit: 400 }),
    enabled: viewTab === 'logs',
    refetchInterval: viewTab === 'logs' && logAutoRefresh ? 4000 : false,
  })

  const clearLogsMut = useMutation({
    mutationFn: api.clearLogs,
    onSuccess: () => {
      toast.info('已清空内存日志缓冲（磁盘日志文件不受影响）')
      qc.invalidateQueries({ queryKey: ['app-logs'] })
    },
  })

  const opDetailQuery = useQuery({
    queryKey: ['renamer-operation-detail', detailOpId],
    queryFn: () => api.getOperation(detailOpId!),
    enabled: detailOpId !== null,
  })

  const pollMut = useMutation({
    mutationFn: api.pollTask,
    onSuccess: (t) => {
      const stLabel = STATUS_META[t.status]?.label || t.status
      toast.info(`已刷新任务 ${t.id} → ${stLabel}`)
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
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
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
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
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
    },
    onError: (e) => toast.error(`批量重试失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const undoTaskMut = useMutation({
    mutationFn: api.undoTask,
    onSuccess: () => {
      toast.success('已撤销整理入库并回退分集状态')
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
    },
    onError: (e) => toast.error(`撤销失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const undoOpMut = useMutation({
    mutationFn: api.undoOperation,
    onSuccess: (res) => {
      toast.success(res.message || '已撤销整理记录')
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
      qc.invalidateQueries({ queryKey: ['renamer-operation-detail', detailOpId] })
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => toast.error(`撤销失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const rescrapeOpMut = useMutation({
    mutationFn: (id: string) => api.rescrapeOperation(id, true),
    onSuccess: (res) => {
      toast.success(res.message || '重新刮削完成')
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
      qc.invalidateQueries({ queryKey: ['renamer-operation-detail', detailOpId] })
    },
    onError: (e) => toast.error(`重新刮削失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const deleteOpMut = useMutation({
    mutationFn: api.deleteOperation,
    onSuccess: () => {
      toast.success('已删除整理历史记录')
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
      if (detailOpId) setDetailOpId(null)
    },
    onError: (e) => toast.error(`删除失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const cleanupMut = useMutation({
    mutationFn: api.cleanupTasks,
    onSuccess: (res) => {
      const extras: string[] = []
      if (res.reverted_episodes_count) extras.push(`回退 ${res.reverted_episodes_count} 集孤立已推送为缺失`)
      if (res.cleared_seen_count) extras.push(`清理 ${res.cleared_seen_count} 条去重记录`)
      toast.success(
        `已清理 ${res.deleted_count} 条历史任务记录` +
          (extras.length > 0 ? `（${extras.join('，')}）` : ''),
      )
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => toast.error(`清理失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const deleteTaskMut = useMutation({
    mutationFn: api.deleteTask,
    onSuccess: (res) => {
      const extras: string[] = []
      if (res.reverted_episodes_count) extras.push(`回退 ${res.reverted_episodes_count} 集为缺失`)
      if (res.cleared_seen_count) extras.push(`清理 ${res.cleared_seen_count} 条去重记录`)
      toast.success(
        `已删除任务 ${res.task_id}` + (extras.length > 0 ? `（${extras.join('，')}）` : ''),
      )
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => toast.error(`删除任务失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const batchRetryTasksMut = useMutation({
    mutationFn: (ids: string[]) => api.batchRetryTasks(ids),
    onSuccess: (res) => {
      const parts: string[] = []
      if (res.succeeded_count > 0) parts.push(`重新提交 ${res.succeeded_count} 条`)
      if (res.queued_count > 0) parts.push(`进入配额排队 ${res.queued_count} 条`)
      if (res.skipped_count > 0) parts.push(`跳过 ${res.skipped_count} 条`)
      if (res.failed_count > 0) parts.push(`失败 ${res.failed_count} 条`)
      const msg = `批量重试完成：${parts.join('，') || '无可执行任务'}`
      if (res.failed_count > 0) toast.error(msg)
      else toast.success(msg)
      setSelectedTaskIds(new Set())
      setTaskSelectMode(false)
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['p115-quota'] })
    },
    onError: (e) => toast.error(`批量重试失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const batchRescrapeTasksMut = useMutation({
    mutationFn: (ids: string[]) => api.batchRescrapeTasks(ids, true),
    onSuccess: (res) => {
      const msg =
        `批量刮削完成：成功 ${res.rescraped_count} 项（写入 NFO ${res.nfo_written} 个 · 图片 ${res.images_downloaded} 张）` +
        (res.skipped_count > 0 ? `，跳过 ${res.skipped_count} 条` : '') +
        (res.failed_count > 0 ? `，失败 ${res.failed_count} 条` : '')
      if (res.failed_count > 0) toast.info(msg)
      else toast.success(msg)
      setSelectedTaskIds(new Set())
      setTaskSelectMode(false)
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
    },
    onError: (e) => toast.error(`批量刮削失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const batchUndoTasksMut = useMutation({
    mutationFn: (ids: string[]) => api.batchUndoTasks(ids),
    onSuccess: (res) => {
      const msg =
        `批量撤销完成：已撤销 ${res.undone_count} 条` +
        (res.skipped_count > 0 ? `，跳过 ${res.skipped_count} 条` : '') +
        (res.failed_count > 0 ? `，失败 ${res.failed_count} 条` : '')
      if (res.failed_count > 0) toast.error(msg)
      else toast.success(msg)
      setSelectedTaskIds(new Set())
      setTaskSelectMode(false)
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
    },
    onError: (e) => toast.error(`批量撤销失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const batchDeleteTasksMut = useMutation({
    mutationFn: (ids: string[]) => api.batchDeleteTasks(ids),
    onSuccess: (res) => {
      const extras: string[] = []
      if (res.reverted_episodes_count) extras.push(`回退 ${res.reverted_episodes_count} 集为缺失`)
      if (res.cleared_seen_count) extras.push(`清理 ${res.cleared_seen_count} 条去重记录`)
      toast.success(
        `已批量删除 ${res.deleted_count} 条任务` +
          (extras.length > 0 ? `（${extras.join('，')}）` : ''),
      )
      setSelectedTaskIds(new Set())
      setTaskSelectMode(false)
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['p115-quota'] })
    },
    onError: (e) => toast.error(`批量删除任务失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const batchRescrapeOpsMut = useMutation({
    mutationFn: (ids: string[]) => api.batchRescrapeOperations(ids, true),
    onSuccess: (res) => {
      const msg =
        `批量重新刮削完成：成功 ${res.rescraped_count} 项（写入 NFO ${res.nfo_written} 个 · 图片 ${res.images_downloaded} 张）` +
        (res.skipped_count > 0 ? `，跳过 ${res.skipped_count} 条` : '') +
        (res.failed_count > 0 ? `，失败 ${res.failed_count} 条` : '')
      if (res.failed_count > 0) toast.info(msg)
      else toast.success(msg)
      setSelectedOpIds(new Set())
      setOpSelectMode(false)
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
    },
    onError: (e) => toast.error(`批量刮削失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const batchUndoOpsMut = useMutation({
    mutationFn: (ids: string[]) => api.batchUndoOperations(ids),
    onSuccess: (res) => {
      const msg =
        `批量撤销完成：已撤销 ${res.undone_count} 条整理记录` +
        (res.skipped_count > 0 ? `，跳过 ${res.skipped_count} 条` : '') +
        (res.failed_count > 0 ? `，失败 ${res.failed_count} 条` : '')
      if (res.failed_count > 0) toast.error(msg)
      else toast.success(msg)
      setSelectedOpIds(new Set())
      setOpSelectMode(false)
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => toast.error(`批量撤销失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const batchDeleteOpsMut = useMutation({
    mutationFn: (ids: string[]) => api.batchDeleteOperations(ids),
    onSuccess: (res) => {
      toast.success(`已批量删除 ${res.deleted_count} 条整理历史记录`)
      setSelectedOpIds(new Set())
      setOpSelectMode(false)
      qc.invalidateQueries({ queryKey: ['renamer-operations'] })
    },
    onError: (e) => toast.error(`批量删除失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const tasks = tasksQuery.data || []
  const operations = opsQuery.data?.operations || []
  const activeCount = tasks.filter((t) => ACTIVE_STATUSES.has(t.status)).length
  const queuedCount = tasks.filter((t) => t.status === 'pending').length
  const failedCount = tasks.filter((t) => FAILED_STATUSES.has(t.status)).length
  const doneCount = tasks.filter((t) => DONE_STATUSES.has(t.status)).length
  const strictFailedCount = tasks.filter((t) => t.status === 'failed').length

  const filteredTasks = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return tasks.filter((t) => {
      if (filterTab === 'active' && !ACTIVE_STATUSES.has(t.status)) return false
      if (filterTab === 'queued' && t.status !== 'pending') return false
      if (filterTab === 'failed' && !FAILED_STATUSES.has(t.status)) return false
      if (filterTab === 'done' && !DONE_STATUSES.has(t.status)) return false
      if (kw) {
        const hay = `${t.id} ${t.source_title} ${t.subgroup || ''} ${t.bangumi_id || ''} ${t.error_message || ''} ${t.renamer_message || ''}`.toLowerCase()
        if (!hay.includes(kw)) return false
      }
      return true
    })
  }, [tasks, filterTab, q])

  const selectedTasksList = useMemo(
    () => tasks.filter((t) => selectedTaskIds.has(t.id)),
    [tasks, selectedTaskIds],
  )
  const selectedRetryableTaskIds = useMemo(
    () => selectedTasksList.filter((t) => RETRYABLE_STATUSES.has(t.status)).map((t) => t.id),
    [selectedTasksList],
  )
  const selectedWithOpTaskIds = useMemo(
    () =>
      selectedTasksList
        .filter((t) => Boolean(t.renamer_operation_id) && t.status !== 'undone')
        .map((t) => t.id),
    [selectedTasksList],
  )

  const opDoneCount = operations.filter((op) => op.status === 'done').length
  const opFailedCount = operations.filter((op) => FAILED_STATUSES.has(op.status)).length
  const opUndoneCount = operations.filter((op) => op.status === 'undone').length

  const filteredOperations = useMemo(() => {
    const kw = opQ.trim().toLowerCase()
    return operations.filter((op) => {
      if (opFilterTab === 'done' && op.status !== 'done') return false
      if (opFilterTab === 'failed' && !FAILED_STATUSES.has(op.status)) return false
      if (opFilterTab === 'undone' && op.status !== 'undone') return false
      if (kw) {
        const hay = `${op.id} ${op.task_id || ''} ${op.work_title || ''} ${op.source_path || ''} ${op.target_dir || ''} ${op.preset_name || ''} ${op.bangumi_id || ''} ${op.tmdb_id || ''} ${op.message || ''}`.toLowerCase()
        if (!hay.includes(kw)) return false
      }
      return true
    })
  }, [operations, opFilterTab, opQ])

  const selectedOpsList = useMemo(
    () => operations.filter((op) => selectedOpIds.has(op.id)),
    [operations, selectedOpIds],
  )
  const selectedActiveOpIds = useMemo(
    () => selectedOpsList.filter((op) => op.status !== 'undone').map((op) => op.id),
    [selectedOpsList],
  )

  function toggleTaskSelected(id: string) {
    setSelectedTaskIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function toggleSelectAllFilteredTasks() {
    const ids = filteredTasks.map((t) => t.id)
    if (ids.length === 0) return
    const allSel = ids.every((id) => selectedTaskIds.has(id))
    setSelectedTaskIds((prev) => {
      const next = new Set(prev)
      if (allSel) ids.forEach((id) => next.delete(id))
      else ids.forEach((id) => next.add(id))
      return next
    })
  }

  function toggleOpSelected(id: string) {
    setSelectedOpIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  function toggleSelectAllFilteredOps() {
    const ids = filteredOperations.map((op) => op.id)
    if (ids.length === 0) return
    const allSel = ids.every((id) => selectedOpIds.has(id))
    setSelectedOpIds((prev) => {
      const next = new Set(prev)
      if (allSel) ids.forEach((id) => next.delete(id))
      else ids.forEach((id) => next.add(id))
      return next
    })
  }

  const taskBatchBusy =
    batchRetryTasksMut.isPending ||
    batchRescrapeTasksMut.isPending ||
    batchUndoTasksMut.isPending ||
    batchDeleteTasksMut.isPending

  const opBatchBusy =
    batchRescrapeOpsMut.isPending || batchUndoOpsMut.isPending || batchDeleteOpsMut.isPending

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
            115 / qBittorrent 进度 → 挂载探活 → 内置引擎重命名与 NFO/图片刮削（每 5 秒自动刷新）
          </p>
        </div>

        <div className="inline-flex rounded-xl border border-slate-800 bg-slate-900/80 p-1 text-xs">
          <button
            onClick={() => setViewTab('tasks')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 font-medium transition ${
              viewTab === 'tasks'
                ? 'bg-indigo-600 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <Activity className="h-3.5 w-3.5" /> 下载与入库任务 ({tasks.length})
          </button>
          <button
            onClick={() => setViewTab('operations')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 font-medium transition ${
              viewTab === 'operations'
                ? 'bg-cyan-600 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <History className="h-3.5 w-3.5" /> 整理历史与撤销 ({operations.length})
          </button>
          <button
            onClick={() => setViewTab('logs')}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 font-medium transition ${
              viewTab === 'logs'
                ? 'bg-emerald-600 text-white shadow'
                : 'text-slate-400 hover:text-slate-200'
            }`}
          >
            <ScrollText className="h-3.5 w-3.5" /> 运行日志
          </button>
        </div>
      </div>

      {viewTab === 'tasks' && (
        <>
          {p115Quota && (p115Quota.queued_count > 0 || p115Quota.exceeded) && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-amber-500/35 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-100">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <span className="font-semibold text-amber-300">
                  {p115Quota.exceeded ? '115 配额已达上限 · 自动排队中' : '115 配额队列自动续传中'}
                </span>
                <span>
                  排队等待 <strong className="text-white">{p115Quota.queued_count}</strong> 条
                </span>
                {p115Quota.daily_limit > 0 && (
                  <span>
                    今日 {p115Quota.daily_used} / {p115Quota.daily_limit}
                  </span>
                )}
                {p115Quota.limit > 0 && (
                  <span>
                    本月（{p115Quota.month}）{p115Quota.used} / {p115Quota.limit}
                  </span>
                )}
                {p115Quota.cloud && (
                  <span>
                    115 云端剩余 {p115Quota.cloud.surplus} / {p115Quota.cloud.total}
                  </span>
                )}
              </div>
              <span className="text-[11px] text-amber-200/80">
                跨天/跨月重置或调高限额后将按队列顺序自动平滑续传（每轮最多 5 条）
              </span>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-3">
            <div className="flex flex-wrap gap-1.5 text-xs">
              {(
                [
                  { id: 'all', label: `全部 (${tasks.length})` },
                  { id: 'active', label: `进行中 (${activeCount})` },
                  ...(queuedCount > 0 ? [{ id: 'queued' as const, label: `排队等待 (${queuedCount})` }] : []),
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
                          : t.id === 'queued'
                            ? 'bg-amber-600 text-white'
                            : 'bg-indigo-600 text-white'
                      : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {!taskSelectMode && tasks.length > 0 && (
                <button
                  onClick={() => {
                    setTaskSelectMode(true)
                    setSelectedTaskIds(new Set())
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-3 py-1.5 text-xs font-medium text-indigo-200 hover:bg-indigo-500/20"
                >
                  <CheckSquare className="h-3.5 w-3.5" /> 批量选取
                </button>
              )}
              {!taskSelectMode && strictFailedCount > 0 && (
                <button
                  onClick={() => retryAllMut.mutate()}
                  disabled={retryAllMut.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
                >
                  <RotateCw className={`h-3.5 w-3.5 ${retryAllMut.isPending ? 'animate-spin' : ''}`} />
                  {retryAllMut.isPending ? '批量重试中...' : `重试全部失败 (${strictFailedCount})`}
                </button>
              )}
              {!taskSelectMode && doneCount > 0 && (
                <button
                  onClick={() => handleCleanup('done')}
                  disabled={cleanupMut.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800 hover:text-white disabled:opacity-50"
                >
                  <Trash2 className="h-3.5 w-3.5" /> 清理已完成 ({doneCount})
                </button>
              )}
              {!taskSelectMode && failedCount > 0 && (
                <button
                  onClick={() => handleCleanup('failed')}
                  disabled={cleanupMut.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs text-rose-300 hover:bg-rose-500/20 disabled:opacity-50"
                >
                  <Trash2 className="h-3.5 w-3.5" /> 清理失败 ({failedCount})
                </button>
              )}
              <div className="relative w-full sm:w-56">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
                <input
                  value={q}
                  onChange={(e) => setQ(e.target.value)}
                  placeholder="过滤标题 / 字幕组 / 任务 ID..."
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>
          </div>

          {taskSelectMode && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-indigo-500/40 bg-indigo-500/10 px-3.5 py-2.5 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  onClick={toggleSelectAllFilteredTasks}
                  className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/50 bg-indigo-500/15 px-2.5 py-1.5 font-medium text-indigo-200 hover:bg-indigo-500/25"
                >
                  <CheckSquare className="h-3.5 w-3.5" />
                  {filteredTasks.length > 0 &&
                  filteredTasks.every((t) => selectedTaskIds.has(t.id))
                    ? '取消全选'
                    : `全选当前 (${filteredTasks.length})`}
                </button>
                <span className="text-slate-300">
                  已选 <strong className="text-white">{selectedTaskIds.size}</strong> 条任务
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  onClick={() => batchRetryTasksMut.mutate(selectedRetryableTaskIds)}
                  disabled={selectedRetryableTaskIds.length === 0 || taskBatchBusy}
                  className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-3 py-1.5 font-medium text-white hover:bg-amber-500 disabled:opacity-40"
                >
                  <RotateCw className={`h-3.5 w-3.5 ${batchRetryTasksMut.isPending ? 'animate-spin' : ''}`} />
                  批量重试 ({selectedRetryableTaskIds.length})
                </button>
                <button
                  onClick={async () => {
                    const ok = await confirmDialog({
                      title: `批量重新刮削 ${selectedWithOpTaskIds.length} 条任务对应的入库文件？`,
                      description: '将按当前元数据与刮削设置重新生成 NFO 与海报/剧照。',
                      confirmText: '确认批量刮削',
                    })
                    if (ok) batchRescrapeTasksMut.mutate(selectedWithOpTaskIds)
                  }}
                  disabled={selectedWithOpTaskIds.length === 0 || taskBatchBusy}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  批量刮削 ({selectedWithOpTaskIds.length})
                </button>
                <button
                  onClick={async () => {
                    const ok = await confirmDialog({
                      title: `批量撤销 ${selectedWithOpTaskIds.length} 条任务的入库操作？`,
                      description:
                        '将回滚重命名/硬链接及刮削文件，并把对应分集状态回退为缺失。',
                      confirmText: '确认批量撤销',
                      danger: true,
                    })
                    if (ok) batchUndoTasksMut.mutate(selectedWithOpTaskIds)
                  }}
                  disabled={selectedWithOpTaskIds.length === 0 || taskBatchBusy}
                  className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 font-medium text-rose-200 hover:bg-rose-500/25 disabled:opacity-40"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  批量撤销 ({selectedWithOpTaskIds.length})
                </button>
                <button
                  onClick={async () => {
                    const ok = await confirmDialog({
                      title: `批量删除已选的 ${selectedTaskIds.size} 条任务记录？`,
                      description:
                        '将删除所选任务记录（不删除已入库的媒体文件），并自动清理未完成任务的去重记录与孤立「已推送」状态。',
                      confirmText: '确认批量删除',
                      danger: true,
                    })
                    if (ok) batchDeleteTasksMut.mutate(Array.from(selectedTaskIds))
                  }}
                  disabled={selectedTaskIds.size === 0 || taskBatchBusy}
                  className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1.5 font-medium text-white hover:bg-rose-500 disabled:opacity-40"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  批量删除 ({selectedTaskIds.size})
                </button>
                <button
                  onClick={() => {
                    setTaskSelectMode(false)
                    setSelectedTaskIds(new Set())
                  }}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-300 hover:bg-slate-800 hover:text-white"
                >
                  取消
                </button>
              </div>
            </div>
          )}

          <div className="space-y-3">
            {filteredTasks.map((task) => {
              const isQuotaQueued = task.status === 'pending' && Boolean(task.renamer_message)
              const isWaitingAutoRetry =
                (task.status === 'failed' || task.status === 'partial') &&
                Boolean(task.next_retry_at)
              const st = isQuotaQueued
                ? { label: '排队等待配额', cls: 'bg-amber-500/20 text-amber-300' }
                : isWaitingAutoRetry
                  ? { label: '等待自动重试', cls: 'bg-amber-500/20 text-amber-300' }
                  : STATUS_META[task.status] || {
                      label: task.status,
                      cls: 'bg-slate-800 text-slate-300',
                    }
              const isActive = ACTIVE_STATUSES.has(task.status)
              const isBdUpgrade = task.upgrade_kind === 'bd'
              const isSelected = selectedTaskIds.has(task.id)
              return (
                <div
                  key={task.id}
                  onClick={taskSelectMode ? () => toggleTaskSelected(task.id) : undefined}
                  className={`rounded-2xl border p-4 space-y-2.5 transition ${
                    taskSelectMode ? 'cursor-pointer' : ''
                  } ${
                    isSelected
                      ? 'border-indigo-500 bg-indigo-500/10'
                      : 'border-slate-800 bg-slate-900/60'
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex min-w-0 flex-1 items-start gap-2.5">
                      {taskSelectMode && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            toggleTaskSelected(task.id)
                          }}
                          className={`mt-0.5 shrink-0 ${
                            isSelected ? 'text-indigo-400' : 'text-slate-500 hover:text-slate-300'
                          }`}
                        >
                          {isSelected ? (
                            <CheckSquare className="h-4 w-4" />
                          ) : (
                            <Square className="h-4 w-4" />
                          )}
                        </button>
                      )}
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
                            title="跳转到动画库该动画详情"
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
                            {isBdUpgrade
                              ? 'BD 全集洗版'
                              : task.upgrade_kind === 'version'
                                ? 'v2 修正版洗版'
                                : '字幕组洗版'}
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
                    </div>
                    <div
                      className="flex items-center gap-2"
                      onClick={(e) => {
                        if (taskSelectMode) e.stopPropagation()
                      }}
                    >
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
                                '内置整理引擎将回滚重命名/硬链接及刮削文件，并把对应分集状态回退为缺失。',
                              confirmText: '确认撤销',
                              danger: true,
                            })
                            if (ok) undoTaskMut.mutate(task.id)
                          }}
                          className="inline-flex items-center gap-1 rounded-lg bg-rose-500/15 px-2.5 py-1 text-xs text-rose-300 hover:bg-rose-500/25"
                        >
                          <RotateCcw className="h-3.5 w-3.5" /> 撤销入库
                        </button>
                      )}
                      <button
                        onClick={async () => {
                          const ok = await confirmDialog({
                            title: `删除任务记录 ${task.id}？`,
                            description:
                              task.status === 'done'
                                ? '仅删除该条历史记录，不影响已入库文件与动画库状态。'
                                : '将删除任务记录，并自动清理其去重记录与未入库的孤立「已推送」状态，方便重新补全。',
                            confirmText: '确认删除',
                            danger: true,
                          })
                          if (ok) deleteTaskMut.mutate(task.id)
                        }}
                        disabled={deleteTaskMut.isPending}
                        title="删除任务记录"
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 px-2 py-1 text-xs text-slate-400 hover:border-rose-500/40 hover:bg-rose-500/10 hover:text-rose-300 disabled:opacity-50"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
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
                    <span>路径: {task.ingest_relative_path || '-'}</span>
                    {task.naming_preset_id && <span>重命名预设: {task.naming_preset_id}</span>}
                    {task.renamer_operation_id && (
                      <button
                        onClick={() => setDetailOpId(task.renamer_operation_id)}
                        className="text-cyan-400 hover:underline"
                      >
                        整理记录: {task.renamer_operation_id}
                      </button>
                    )}
                    {task.ingested_episodes && task.ingested_episodes.length > 0 && (
                      <span className="text-emerald-400">
                        已入库集数: {task.ingested_episodes.join(', ')}
                      </span>
                    )}
                    {(task.retry_count ?? 0) > 0 && (
                      <span className="text-amber-300">已自动重试 {task.retry_count} 次</span>
                    )}
                  </div>

                  {(task.status === 'pending' ||
                    task.status === 'waiting_mount' ||
                    task.status === 'failed' ||
                    task.status === 'partial') &&
                    task.renamer_message && (
                      <p className="rounded-lg bg-amber-500/10 px-3 py-1.5 text-xs text-amber-200">
                        {task.renamer_message}
                      </p>
                    )}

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
        </>
      )}

      {viewTab === 'operations' && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-3">
            <div className="flex flex-wrap gap-1.5 text-xs">
              {(
                [
                  { id: 'all', label: `全部 (${operations.length})` },
                  { id: 'done', label: `已完成 (${opDoneCount})` },
                  { id: 'failed', label: `异常/冲突 (${opFailedCount})` },
                  { id: 'undone', label: `已撤销 (${opUndoneCount})` },
                ] as const
              ).map((t) => (
                <button
                  key={t.id}
                  onClick={() => setOpFilterTab(t.id)}
                  className={`rounded-lg px-3 py-1.5 font-medium transition ${
                    opFilterTab === t.id
                      ? t.id === 'failed'
                        ? 'bg-rose-600 text-white'
                        : t.id === 'done'
                          ? 'bg-emerald-600 text-white'
                          : t.id === 'undone'
                            ? 'bg-slate-600 text-white'
                            : 'bg-cyan-600 text-white'
                      : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                  }`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {!opSelectMode && operations.length > 0 && (
                <button
                  onClick={() => {
                    setOpSelectMode(true)
                    setSelectedOpIds(new Set())
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-medium text-cyan-200 hover:bg-cyan-500/20"
                >
                  <CheckSquare className="h-3.5 w-3.5" /> 批量选取
                </button>
              )}
              <div className="relative w-full sm:w-60">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
                <input
                  value={opQ}
                  onChange={(e) => setOpQ(e.target.value)}
                  placeholder="过滤作品名 / 路径 / 预设 / 记录 ID..."
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder-slate-500 focus:border-cyan-500 focus:outline-none"
                />
              </div>
            </div>
          </div>

          {opSelectMode && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-cyan-500/40 bg-cyan-500/10 px-3.5 py-2.5 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  onClick={toggleSelectAllFilteredOps}
                  className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/50 bg-cyan-500/15 px-2.5 py-1.5 font-medium text-cyan-200 hover:bg-cyan-500/25"
                >
                  <CheckSquare className="h-3.5 w-3.5" />
                  {filteredOperations.length > 0 &&
                  filteredOperations.every((op) => selectedOpIds.has(op.id))
                    ? '取消全选'
                    : `全选当前 (${filteredOperations.length})`}
                </button>
                <span className="text-slate-300">
                  已选 <strong className="text-white">{selectedOpIds.size}</strong> 条整理记录
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  onClick={async () => {
                    const ok = await confirmDialog({
                      title: `批量重新刮削 ${selectedActiveOpIds.length} 条整理记录？`,
                      description: '将按当前元数据与刮削设置重新写入 NFO 及海报/剧照。',
                      confirmText: '确认批量刮削',
                    })
                    if (ok) batchRescrapeOpsMut.mutate(selectedActiveOpIds)
                  }}
                  disabled={selectedActiveOpIds.length === 0 || opBatchBusy}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  批量刮削 ({selectedActiveOpIds.length})
                </button>
                <button
                  onClick={async () => {
                    const ok = await confirmDialog({
                      title: `批量撤销 ${selectedActiveOpIds.length} 条整理记录？`,
                      description:
                        '硬链接记录将删除目标硬链接并保留源文件；移动记录将把文件还原回原路径，同时清理本次写入的 NFO/图片并回退分集状态。',
                      confirmText: '确认批量撤销',
                      danger: true,
                    })
                    if (ok) batchUndoOpsMut.mutate(selectedActiveOpIds)
                  }}
                  disabled={selectedActiveOpIds.length === 0 || opBatchBusy}
                  className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 font-medium text-rose-200 hover:bg-rose-500/25 disabled:opacity-40"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  批量撤销 ({selectedActiveOpIds.length})
                </button>
                <button
                  onClick={async () => {
                    const ok = await confirmDialog({
                      title: `批量删除 ${selectedOpIds.size} 条整理历史日志？`,
                      description: '仅删除历史日志记录，不会改动磁盘文件。',
                      confirmText: '确认批量删除',
                      danger: true,
                    })
                    if (ok) batchDeleteOpsMut.mutate(Array.from(selectedOpIds))
                  }}
                  disabled={selectedOpIds.size === 0 || opBatchBusy}
                  className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1.5 font-medium text-white hover:bg-rose-500 disabled:opacity-40"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  批量删除 ({selectedOpIds.size})
                </button>
                <button
                  onClick={() => {
                    setOpSelectMode(false)
                    setSelectedOpIds(new Set())
                  }}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-300 hover:bg-slate-800 hover:text-white"
                >
                  取消
                </button>
              </div>
            </div>
          )}

          {filteredOperations.map((op) => {
            const st = STATUS_META[op.status] || {
              label: op.status,
              cls: 'bg-slate-800 text-slate-300',
            }
            const isOpSelected = selectedOpIds.has(op.id)
            return (
              <div
                key={op.id}
                onClick={opSelectMode ? () => toggleOpSelected(op.id) : undefined}
                className={`rounded-2xl border p-4 space-y-2 transition ${
                  opSelectMode ? 'cursor-pointer' : ''
                } ${
                  isOpSelected
                    ? 'border-cyan-500 bg-cyan-500/10'
                    : 'border-slate-800 bg-slate-900/60'
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex min-w-0 flex-1 items-start gap-2.5">
                    {opSelectMode && (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          toggleOpSelected(op.id)
                        }}
                        className={`mt-0.5 shrink-0 ${
                          isOpSelected ? 'text-cyan-400' : 'text-slate-500 hover:text-slate-300'
                        }`}
                      >
                        {isOpSelected ? (
                          <CheckSquare className="h-4 w-4" />
                        ) : (
                          <Square className="h-4 w-4" />
                        )}
                      </button>
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-mono text-xs text-slate-400">{op.id}</span>
                        <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${st.cls}`}>
                          {st.label}
                        </span>
                        <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">
                          {op.transfer_mode === 'hardlink' ? '硬链接' : '移动'}
                        </span>
                        {op.preset_name && (
                          <span className="rounded-full bg-cyan-500/15 px-2 py-0.5 text-[11px] text-cyan-300">
                            {op.preset_name}
                          </span>
                        )}
                        {op.bangumi_id && (
                          <span className="text-xs text-indigo-400">BGM #{op.bangumi_id}</span>
                        )}
                        {op.tmdb_id && (
                          <span className="text-xs text-sky-400">TMDB #{op.tmdb_id}</span>
                        )}
                      </div>
                      <p className="mt-1 text-sm font-semibold text-white">
                        {op.work_title || op.source_path}
                      </p>
                    </div>
                  </div>

                  <div
                    className="flex flex-wrap items-center gap-1.5"
                    onClick={(e) => {
                      if (opSelectMode) e.stopPropagation()
                    }}
                  >
                    <button
                      onClick={() => setDetailOpId(op.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-800"
                    >
                      <Eye className="h-3.5 w-3.5" /> 明细
                    </button>
                    {op.status !== 'undone' && (
                      <>
                        <button
                          onClick={() => rescrapeOpMut.mutate(op.id)}
                          disabled={rescrapeOpMut.isPending}
                          className="inline-flex items-center gap-1 rounded-lg bg-emerald-600/80 px-2.5 py-1 text-xs text-white hover:bg-emerald-500 disabled:opacity-50"
                        >
                          <Sparkles className="h-3.5 w-3.5" /> 重新刮削
                        </button>
                        <button
                          onClick={async () => {
                            const ok = await confirmDialog({
                              title: `撤销整理记录「${op.work_title || op.id}」？`,
                              description:
                                op.transfer_mode === 'hardlink'
                                  ? '将安全删除目标硬链接与本次写入的 NFO/图片（保留原做种文件）。'
                                  : '将把已移动的文件还原回原路径，并清理本次写入的 NFO/图片。',
                              confirmText: '确认撤销',
                              danger: true,
                            })
                            if (ok) undoOpMut.mutate(op.id)
                          }}
                          disabled={undoOpMut.isPending}
                          className="inline-flex items-center gap-1 rounded-lg bg-rose-500/15 px-2.5 py-1 text-xs text-rose-300 hover:bg-rose-500/25"
                        >
                          <RotateCcw className="h-3.5 w-3.5" /> 撤销
                        </button>
                      </>
                    )}
                    <button
                      onClick={async () => {
                        const ok = await confirmDialog({
                          title: `删除整理历史记录 ${op.id}？`,
                          description: '仅删除历史日志记录，不会改动磁盘文件。',
                          confirmText: '删除日志',
                          danger: true,
                        })
                        if (ok) deleteOpMut.mutate(op.id)
                      }}
                      className="rounded-lg bg-slate-800 p-1.5 text-slate-400 hover:text-rose-300"
                      title="删除日志"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-400">
                  <span>
                    成功 {op.counts?.done ?? 0} / 跳过 {op.counts?.skipped ?? 0} / 冲突{' '}
                    {op.counts?.conflict ?? 0} / 失败 {op.counts?.failed ?? 0}
                  </span>
                  {op.scrape_summary && (
                    <span className="text-emerald-400">
                      刮削：NFO {op.scrape_summary.nfo_written ?? 0} 个 · 图片{' '}
                      {op.scrape_summary.images_downloaded ?? 0} 张
                    </span>
                  )}
                  {op.message && <span className="text-slate-300">{op.message}</span>}
                </div>
              </div>
            )
          })}
          {filteredOperations.length === 0 && (
            <div className="rounded-2xl border border-dashed border-slate-800 py-16 text-center text-sm text-slate-500">
              {operations.length === 0 ? '暂无内置整理历史记录' : '当前筛选条件下没有匹配的整理记录'}
            </div>
          )}
        </div>
      )}

      {viewTab === 'logs' && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-3">
            <div className="flex flex-wrap gap-1.5 text-xs">
              {(
                [
                  { id: 'ALL', label: '全部级别' },
                  { id: 'INFO', label: 'INFO' },
                  { id: 'WARNING', label: 'WARNING+' },
                  { id: 'ERROR', label: 'ERROR' },
                ] as const
              ).map((lv) => (
                <button
                  key={lv.id}
                  onClick={() => setLogLevel(lv.id)}
                  className={`rounded-lg px-3 py-1.5 font-medium transition ${
                    logLevel === lv.id
                      ? lv.id === 'ERROR'
                        ? 'bg-rose-600 text-white'
                        : lv.id === 'WARNING'
                          ? 'bg-amber-600 text-white'
                          : 'bg-emerald-600 text-white'
                      : 'bg-slate-800 text-slate-300 hover:bg-slate-700'
                  }`}
                >
                  {lv.label}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
                <input
                  value={logQ}
                  onChange={(e) => setLogQ(e.target.value)}
                  placeholder="筛选任务 ID / 番名 / 关键词..."
                  className="w-56 rounded-lg border border-slate-700 bg-slate-950 py-1.5 pl-8 pr-3 text-xs text-white placeholder:text-slate-500"
                />
              </div>
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={logAutoRefresh}
                  onChange={(e) => setLogAutoRefresh(e.target.checked)}
                  className="h-3.5 w-3.5 rounded accent-emerald-500"
                />
                自动刷新
              </label>
              <button
                onClick={() => logsQuery.refetch()}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${logsQuery.isFetching ? 'animate-spin' : ''}`} /> 刷新
              </button>
              <button
                onClick={async () => {
                  const lines = (logsQuery.data?.items || [])
                    .map((it) => `${it.ts} [${it.level}] [${it.logger}] ${it.message}`)
                    .join('\n')
                  if (!lines) {
                    toast.info('当前没有可复制的日志')
                    return
                  }
                  try {
                    await navigator.clipboard.writeText(lines)
                    toast.success(`已复制 ${logsQuery.data?.items.length || 0} 条日志`)
                  } catch {
                    toast.error('剪贴板复制失败，请手动选中复制')
                  }
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
              >
                <Copy className="h-3.5 w-3.5" /> 复制
              </button>
              <button
                onClick={() => clearLogsMut.mutate()}
                disabled={clearLogsMut.isPending}
                className="inline-flex items-center gap-1 rounded-lg border border-rose-500/30 bg-rose-500/10 px-2.5 py-1.5 text-xs text-rose-300 hover:bg-rose-500/20"
              >
                <Trash2 className="h-3.5 w-3.5" /> 清空
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-slate-500">
            <span>
              最新日志置顶展示 · 共命中 {logsQuery.data?.total ?? 0} 条（最多显示最近 400 条，同时实时输出到 docker logs）
            </span>
            {logsQuery.data?.log_file && (
              <span className="font-mono text-slate-500">落盘文件: {logsQuery.data.log_file}</span>
            )}
          </div>

          <div className="max-h-[65vh] overflow-y-auto rounded-2xl border border-slate-800 bg-slate-950 p-3 font-mono text-xs leading-relaxed">
            {(logsQuery.data?.items || []).length === 0 ? (
              <div className="py-12 text-center font-sans text-sm text-slate-500">
                暂无匹配的运行日志
              </div>
            ) : (
              <div className="space-y-1">
                {(logsQuery.data?.items || []).map((entry) => {
                  const lvlCls =
                    entry.level === 'ERROR' || entry.level === 'CRITICAL'
                      ? 'bg-rose-500/20 text-rose-300'
                      : entry.level === 'WARNING'
                        ? 'bg-amber-500/20 text-amber-300'
                        : 'bg-sky-500/15 text-sky-300'
                  const shortMod = entry.logger.replace(/^app\./, '')
                  return (
                    <div
                      key={entry.id}
                      className="flex items-start gap-2 rounded-md px-2 py-1 hover:bg-slate-900/80"
                    >
                      <span className="shrink-0 text-slate-500">{entry.ts}</span>
                      <span className={`shrink-0 rounded px-1.5 py-0.2 text-[10px] font-semibold ${lvlCls}`}>
                        {entry.level}
                      </span>
                      <span className="shrink-0 text-slate-500">[{shortMod}]</span>
                      <span className="min-w-0 flex-1 whitespace-pre-wrap break-all text-slate-200">
                        {entry.message}
                      </span>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Operation Detail Modal */}
      {detailOpId !== null && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="max-h-[88vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-6 space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-lg font-bold text-white">
                  整理明细 · {opDetailQuery.data?.operation.work_title || detailOpId}
                </h2>
                <p className="font-mono text-xs text-slate-400">{detailOpId}</p>
              </div>
              <button
                onClick={() => setDetailOpId(null)}
                className="text-slate-400 hover:text-white"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {opDetailQuery.isLoading && (
              <div className="py-10 text-center text-xs text-slate-400">正在加载明细...</div>
            )}

            {opDetailQuery.data?.operation && (
              <div className="space-y-3">
                <div className="flex flex-wrap gap-3 rounded-xl bg-slate-950/70 p-3 text-xs text-slate-300">
                  <span>模式：{opDetailQuery.data.operation.transfer_mode}</span>
                  <span>预设：{opDetailQuery.data.operation.preset_name}</span>
                  <span>目标库：{opDetailQuery.data.operation.target_dir}</span>
                  {opDetailQuery.data.operation.show_root && (
                    <span>作品目录：{opDetailQuery.data.operation.show_root}</span>
                  )}
                </div>

                <div className="space-y-2">
                  {(opDetailQuery.data.operation.items || []).map((item) => (
                    <div
                      key={item.id}
                      className="rounded-xl border border-slate-800 bg-slate-950/60 p-3 text-xs space-y-1"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-1.5">
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                            {item.category}
                          </span>
                          {item.season !== null && item.episode !== null && (
                            <span className="rounded bg-indigo-500/20 px-1.5 py-0.5 font-mono text-[10px] text-indigo-300">
                              S{String(item.season).padStart(2, '0')}E
                              {String(item.episode).padStart(2, '0')}
                            </span>
                          )}
                          <span className="text-slate-400">{item.ep_title}</span>
                        </div>
                        <span
                          className={`rounded px-2 py-0.5 text-[10px] font-medium ${
                            STATUS_META[item.status]?.cls || 'bg-slate-800 text-slate-300'
                          }`}
                        >
                          {STATUS_META[item.status]?.label || item.status}
                        </span>
                      </div>
                      <div className="break-all font-mono text-[11px] text-slate-400">
                        源：{item.original_path}
                      </div>
                      <div className="break-all font-mono text-[11px] text-emerald-300">
                        终：{item.target_path}
                      </div>
                      {item.message && <div className="text-amber-300">{item.message}</div>}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
