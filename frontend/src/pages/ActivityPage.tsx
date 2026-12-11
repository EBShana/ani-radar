import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Play, RefreshCw, RotateCcw } from 'lucide-react'
import { api } from '../api'

const STATUS_BADGE: Record<string, string> = {
  pending: 'bg-slate-800 text-slate-300',
  submitted: 'bg-sky-500/20 text-sky-300',
  downloading: 'bg-indigo-500/20 text-indigo-300',
  cloud_completed: 'bg-cyan-500/20 text-cyan-300',
  waiting_mount: 'bg-amber-500/20 text-amber-300',
  ingesting: 'bg-purple-500/20 text-purple-300',
  done: 'bg-emerald-500/20 text-emerald-300',
  conflict: 'bg-orange-500/20 text-orange-300',
  partial: 'bg-amber-500/20 text-amber-300',
  failed: 'bg-rose-500/20 text-rose-300',
  undone: 'bg-slate-700 text-slate-400',
}

export function ActivityPage() {
  const qc = useQueryClient()
  const [notice, setNotice] = useState('')

  const tasksQuery = useQuery({
    queryKey: ['tasks'],
    queryFn: api.listTasks,
    refetchInterval: 5000,
  })

  const pollMut = useMutation({
    mutationFn: api.pollTask,
    onSuccess: (t) => {
      setNotice(`已刷新任务 ${t.id} → ${t.status}`)
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
  })

  const undoMut = useMutation({
    mutationFn: api.undoTask,
    onSuccess: () => {
      setNotice('已通过 Anime Renamer 撤销入库并回退分集状态')
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => setNotice(`撤销失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const autoPollMut = useMutation({
    mutationFn: () => api.triggerAutoPoll(false),
    onSuccess: (res) => {
      setNotice(
        `自动追番扫描完成：监控 ${res.monitored_series} 部，检查 ${res.checked_releases} 条候选，新推送 ${res.grabbed.length} 个任务`,
      )
      qc.invalidateQueries({ queryKey: ['tasks'] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => setNotice(`扫描失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const tasks = tasksQuery.data || []

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">活动队列 · 全链路追踪</h1>
          <p className="text-sm text-slate-400">
            115 离线进度 → 本地挂载探活 → Anime Renamer 重命名刮削（每 5 秒自动刷新）
          </p>
        </div>
        <button
          onClick={() => autoPollMut.mutate()}
          disabled={autoPollMut.isPending}
          className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
        >
          <Play className="h-4 w-4" />
          {autoPollMut.isPending ? '扫描中...' : '立即执行自动追番扫描'}
        </button>
      </div>

      {notice && (
        <div className="rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-4 py-2.5 text-sm text-indigo-200">
          {notice}
        </div>
      )}

      <div className="space-y-3">
        {tasks.map((task) => (
          <div
            key={task.id}
            className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 space-y-2.5"
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs text-slate-400">{task.id}</span>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      STATUS_BADGE[task.status] || 'bg-slate-800 text-slate-300'
                    }`}
                  >
                    {task.status}
                  </span>
                  {task.bangumi_id && (
                    <span className="text-xs text-indigo-400">BGM #{task.bangumi_id}</span>
                  )}
                  {task.season !== null && (
                    <span className="text-xs text-slate-400">S{String(task.season).padStart(2, '0')}</span>
                  )}
                </div>
                <p className="mt-1 truncate text-sm font-medium text-white">
                  {task.source_title || task.source_url}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => pollMut.mutate(task.id)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-800"
                >
                  <RefreshCw className="h-3.5 w-3.5" /> 检测状态
                </button>
                {task.renamer_operation_id && task.status !== 'undone' && (
                  <button
                    onClick={() => {
                      if (confirm(`确认调用 Anime Renamer 撤销任务 ${task.id} 的入库操作吗？`)) {
                        undoMut.mutate(task.id)
                      }
                    }}
                    className="inline-flex items-center gap-1 rounded-lg bg-rose-500/15 px-2.5 py-1 text-xs text-rose-300 hover:bg-rose-500/25"
                  >
                    <RotateCcw className="h-3.5 w-3.5" /> 撤销入库
                  </button>
                )}
              </div>
            </div>

            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-400">
              <span>进度: {task.download_progress.toFixed(1)}%</span>
              <span>隔离目录: {task.ingest_relative_path || '-'}</span>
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
        ))}
        {tasks.length === 0 && (
          <div className="rounded-2xl border border-dashed border-slate-800 py-16 text-center text-sm text-slate-500">
            暂无下载或入库任务
          </div>
        )}
      </div>
    </div>
  )
}
