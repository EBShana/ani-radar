import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  CheckCircle2,
  Database,
  Download,
  Eye,
  EyeOff,
  FolderOpen,
  HardDrive,
  Plus,
  QrCode,
  RefreshCw,
  Rss,
  Save,
  ShieldCheck,
  Sliders,
  Trash2,
} from 'lucide-react'
import { api, type AppSettingsData, type RenamerWorkflowPreset } from '../api'
import { useFeedback } from '../components/FeedbackProvider'

type SettingsTab = 'p115' | 'qb' | 'renamer' | 'bangumi' | 'indexers'

function normalizeOptions(raw: unknown): Array<{ id: string; name: string }> {
  const arr = Array.isArray(raw)
    ? raw
    : raw && typeof raw === 'object'
      ? ((raw as Record<string, unknown>).items ||
          (raw as Record<string, unknown>).groups ||
          (raw as Record<string, unknown>).presets ||
          [])
      : []
  if (!Array.isArray(arr)) return []
  return arr
    .map((x) => {
      if (!x || typeof x !== 'object') return null
      const obj = x as Record<string, unknown>
      const id = String(obj.id || obj.group_id || obj.preset_id || '')
      const name = String(obj.name || obj.title || id)
      return id ? { id, name } : null
    })
    .filter((x): x is { id: string; name: string } => x !== null)
}

function formatWorkflowPresetLabel(p: RenamerWorkflowPreset): string {
  const meta: string[] = [p.id]
  if (p.transfer_mode) meta.push(p.transfer_mode)
  if (typeof p.scraper_enabled === 'boolean') {
    meta.push(p.scraper_enabled ? '刮削' : '不刮削')
  }
  if (p.is_default) meta.push('Renamer默认')
  return `${p.name} (${meta.join(' · ')})`
}

export function SettingsPage({ onOpenPresets }: { onOpenPresets?: () => void }) {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [activeTab, setActiveTab] = useState<SettingsTab>('p115')
  const [form, setForm] = useState<AppSettingsData | null>(null)
  const [savedSnapshot, setSavedSnapshot] = useState('')
  const [saveMsg, setSaveMsg] = useState('')
  const [saveErr, setSaveErr] = useState('')
  const [showQbPwd, setShowQbPwd] = useState(false)
  const [qbStatus, setQbStatus] = useState('')

  // 115 QR & Cookie state
  const [appType, setAppType] = useState('alipaymini')
  const [qrImg, setQrImg] = useState('')
  const [qrStatus, setQrStatus] = useState('')
  const [manualCookie, setManualCookie] = useState('')
  const [p115Status, setP115Status] = useState('')
  const [dirs, setDirs] = useState<Array<{ cid: number; name: string }>>([])
  const [dirTrail, setDirTrail] = useState<Array<{ cid: number; name: string }>>([
    { cid: 0, name: '根目录' },
  ])

  // Anime Renamer test & synced dropdown options
  const [showApiKey, setShowApiKey] = useState(false)
  const [showBgmToken, setShowBgmToken] = useState(false)
  const [renamerStatus, setRenamerStatus] = useState('')
  const [renamerGroups, setRenamerGroups] = useState<Array<{ id: string; name: string }>>([])
  const [renamerPresets, setRenamerPresets] = useState<Array<{ id: string; name: string }>>([])
  const [workflowPresets, setWorkflowPresets] = useState<RenamerWorkflowPreset[]>([])
  const [renamerDefaultWfLabel, setRenamerDefaultWfLabel] = useState('')

  // Custom indexer form
  const [newIdxName, setNewIdxName] = useState('')
  const [newIdxType, setNewIdxType] = useState<'rss' | 'mikan' | 'dmhy' | 'nyaa'>('rss')
  const [newIdxUrl, setNewIdxUrl] = useState('')
  const [bgmActionMsg, setBgmActionMsg] = useState('')

  const settingsQuery = useQuery({
    queryKey: ['app-settings'],
    queryFn: api.getSettings,
  })

  const syncStatusQuery = useQuery({
    queryKey: ['catalog-sync-status'],
    queryFn: api.getSyncStatus,
  })

  const indexerConfigsQuery = useQuery({
    queryKey: ['indexer-configs'],
    queryFn: api.listIndexerConfigs,
  })

  // Auto-load Anime Renamer workflow presets when Renamer is already configured
  const renamerIntegrationQuery = useQuery({
    queryKey: ['renamer-integration-config'],
    queryFn: api.getRenamerIntegrationConfig,
    retry: false,
    staleTime: 60_000,
  })

  useEffect(() => {
    const cfg = renamerIntegrationQuery.data
    if (cfg?.workflow_presets && cfg.workflow_presets.length > 0 && workflowPresets.length === 0) {
      setWorkflowPresets(cfg.workflow_presets)
    }
    if (cfg && (cfg.default_workflow_preset_name || cfg.default_workflow_preset_id)) {
      setRenamerDefaultWfLabel(
        cfg.default_workflow_preset_name
          ? `${cfg.default_workflow_preset_name} (${cfg.default_workflow_preset_id})`
          : String(cfg.default_workflow_preset_id || ''),
      )
    }
  }, [renamerIntegrationQuery.data, workflowPresets.length])

  useEffect(() => {
    if (settingsQuery.data?.settings && !form) {
      setForm(settingsQuery.data.settings)
      setSavedSnapshot(JSON.stringify(settingsQuery.data.settings))
    }
  }, [settingsQuery.data, form])

  const isDirty = Boolean(form && savedSnapshot && JSON.stringify(form) !== savedSnapshot)

  const saveMut = useMutation({
    mutationFn: (payload: Partial<AppSettingsData>) => api.updateSettings(payload),
    onSuccess: (res) => {
      setForm(res.settings)
      setSavedSnapshot(JSON.stringify(res.settings))
      setSaveErr('')
      const msg = '设置已持久化保存到数据库并立即热生效'
      setSaveMsg(msg)
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['app-settings'] })
    },
    onError: (e) => {
      setSaveMsg('')
      const msg = `保存失败: ${e instanceof Error ? e.message : String(e)}`
      setSaveErr(msg)
      toast.error(msg)
    },
  })

  const createIdxMut = useMutation({
    mutationFn: api.createIndexerConfig,
    onSuccess: () => {
      setNewIdxName('')
      setNewIdxUrl('')
      qc.invalidateQueries({ queryKey: ['indexer-configs'] })
    },
  })

  const toggleIdxMut = useMutation({
    mutationFn: ({ id, enabled }: { id: number; enabled: boolean }) =>
      api.updateIndexerConfig(id, { enabled }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['indexer-configs'] }),
  })

  const deleteIdxMut = useMutation({
    mutationFn: api.deleteIndexerConfig,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['indexer-configs'] }),
  })

  function patch<K extends keyof AppSettingsData>(key: K, value: AppSettingsData[K]) {
    setForm((prev) => (prev ? { ...prev, [key]: value } : prev))
  }

  async function handleStartQr() {
    setQrStatus('正在向 115 申请二维码...')
    setQrImg('')
    try {
      const data = await api.createP115Qr(appType)
      setQrImg(`data:image/png;base64,${data.qrcode_image_base64}`)
      setQrStatus(`请用手机 115 App 扫码确认（绑定端: ${data.app}）`)
      let active = true
      while (active) {
        const st = await api.checkP115Qr(data.uid)
        setQrStatus(st.message)
        if (st.status === 'confirmed' || st.status === 'expired') {
          active = false
          if (st.status === 'confirmed') await handleTest115()
        }
      }
    } catch (e) {
      setQrStatus(`扫码失败: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  async function handleSaveManualCookie() {
    if (!manualCookie.trim()) return
    try {
      await api.updateP115Config({ cookies: manualCookie.trim() })
      setManualCookie('')
      setQrStatus('Cookie 已保存，正在检测连接...')
      await handleTest115()
    } catch (e) {
      setQrStatus(`保存 Cookie 失败: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  async function handleTest115() {
    setP115Status('检测中...')
    try {
      const res = await api.testP115()
      const userName = String(res.user?.user_name || res.user?.user_id || '已登录')
      setP115Status(`连接正常 · 账号: ${userName} · 当前暂存 CID: ${res.staging_cid}`)
    } catch (e) {
      setP115Status(`未连接: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  async function handleBrowseDir(cid: number, name?: string) {
    try {
      const res = await api.listP115Dirs(cid)
      setDirs(res.dirs)
      if (cid === 0) {
        setDirTrail([{ cid: 0, name: '根目录' }])
      } else if (name) {
        setDirTrail((prev) => {
          const idx = prev.findIndex((x) => x.cid === cid)
          return idx >= 0 ? prev.slice(0, idx + 1) : [...prev, { cid, name }]
        })
      }
    } catch (e) {
      setSaveErr(`读取 115 目录失败: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  async function handleTestQb() {
    if (!form) return
    setQbStatus('保存并连接 qBittorrent 中...')
    try {
      await api.updateSettings({
        qb_base_url: form.qb_base_url,
        qb_username: form.qb_username,
        qb_password: form.qb_password,
        qb_category: form.qb_category,
        qb_save_path: form.qb_save_path,
        qb_relative_path: form.qb_relative_path,
      })
      const res = await api.testQb()
      setQbStatus(`连接正常！qBittorrent ${res.version} (WebAPI ${res.webapi_version})`)
    } catch (e) {
      setQbStatus(`连接失败: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  async function handleTestRenamer() {
    if (!form) return
    setRenamerStatus('保存并检测 Anime Renamer 连接中...')
    try {
      await api.updateSettings({
        anime_renamer_base_url: form.anime_renamer_base_url,
        anime_renamer_api_key: form.anime_renamer_api_key,
      })
      const res = await api.testRenamer()
      const groups = normalizeOptions(res.groups)
      const presets = normalizeOptions(res.naming_presets)
      const wfPresets = Array.isArray(res.workflow_presets)
        ? res.workflow_presets
        : Array.isArray(res.integration_config?.workflow_presets)
          ? res.integration_config.workflow_presets
          : []
      setRenamerGroups(groups)
      setRenamerPresets(presets)
      setWorkflowPresets(wfPresets)
      const extDefId = res.integration_config?.default_workflow_preset_id || ''
      const extDefName = res.integration_config?.default_workflow_preset_name || ''
      setRenamerDefaultWfLabel(
        extDefName ? `${extDefName} (${extDefId})` : extDefId,
      )
      setRenamerStatus(
        `连通正常！已同步 ${groups.length} 个目录组、${wfPresets.length} 个工作流预设、${presets.length} 个命名预设`,
      )
    } catch (e) {
      setRenamerStatus(`连接失败: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  if (!form) {
    return <div className="py-12 text-center text-sm text-slate-400">正在加载系统配置...</div>
  }

  const tabs: Array<{ id: SettingsTab; label: string; icon: typeof HardDrive }> = [
    { id: 'p115', label: '115 网盘', icon: HardDrive },
    { id: 'qb', label: 'BT 下载器 (qBittorrent)', icon: Download },
    { id: 'renamer', label: 'Anime Renamer 联动', icon: ShieldCheck },
    { id: 'bangumi', label: 'Bangumi 元数据', icon: Database },
    { id: 'indexers', label: '资源渠道与自动追番', icon: Rss },
  ]

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">系统设置中心</h1>
          <p className="text-sm text-slate-400">
            所有模块参数均持久化保存在 SQLite 中，修改后立即热生效，无需改 .env 或重启容器
          </p>
        </div>
        <div className="flex items-center gap-3">
          {isDirty && (
            <span className="rounded-full border border-amber-500/40 bg-amber-500/15 px-3 py-1 text-xs font-medium text-amber-300">
              有未保存修改
            </span>
          )}
          <button
            onClick={() => saveMut.mutate(form)}
            disabled={saveMut.isPending}
            className={`inline-flex items-center gap-2 rounded-xl px-5 py-2.5 text-sm font-medium text-white shadow-lg disabled:opacity-50 ${
              isDirty
                ? 'bg-amber-600 shadow-amber-600/25 hover:bg-amber-500'
                : 'bg-indigo-600 shadow-indigo-600/20 hover:bg-indigo-500'
            }`}
          >
            <Save className="h-4 w-4" />
            {saveMut.isPending ? '保存中...' : isDirty ? '保存未提交的修改' : '保存全部设置'}
          </button>
        </div>
      </div>

      {saveMsg && (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-300">
          <CheckCircle2 className="h-4 w-4 shrink-0" /> {saveMsg}
        </div>
      )}
      {saveErr && (
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-300">
          {saveErr}
        </div>
      )}

      {/* Horizontal Module Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-3">
        <div className="flex flex-wrap gap-1.5">
          {tabs.map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              onClick={() => setActiveTab(id)}
              className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-medium transition ${
                activeTab === id
                  ? 'bg-indigo-600 text-white'
                  : 'bg-slate-900/60 text-slate-400 hover:bg-slate-800 hover:text-slate-100'
              }`}
            >
              <Icon className="h-4 w-4" /> {label}
            </button>
          ))}
        </div>
        {onOpenPresets && (
          <button
            onClick={onOpenPresets}
            className="inline-flex items-center gap-1.5 rounded-xl border border-indigo-500/40 bg-indigo-500/10 px-3 py-1.5 text-xs font-medium text-indigo-300 hover:bg-indigo-500/20"
          >
            <Sliders className="h-3.5 w-3.5" /> 前往规则中心
          </button>
        )}
      </div>

      {/* TAB 1: 115 Cloud Drive */}
      {activeTab === 'p115' && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
            <div className="flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                <QrCode className="h-5 w-5 text-indigo-400" /> 115 登录凭证（防互踢独占槽位）
              </h2>
              <button
                onClick={handleTest115}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-3 py-1 text-xs text-slate-200 hover:bg-slate-800"
              >
                <RefreshCw className="h-3.5 w-3.5" /> 检测连接
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                value={appType}
                onChange={(e) => setAppType(e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                <option value="alipaymini">alipaymini (支付宝小程序 · 推荐)</option>
                <option value="wechatmini">wechatmini (微信小程序)</option>
                <option value="apple_tv">apple_tv (Apple TV)</option>
                <option value="tv">tv (安卓 TV)</option>
                <option value="os_linux">os_linux (Linux 端)</option>
                <option value="qandroid">qandroid (115管理安卓)</option>
              </select>
              <button
                onClick={handleStartQr}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
              >
                生成扫码二维码
              </button>
            </div>

            {qrImg && (
              <div className="flex flex-col items-center rounded-xl bg-white p-4">
                <img
                  src={qrImg}
                  alt="115 登录二维码"
                  className="h-44 w-44"
                  style={{ imageRendering: 'pixelated' }}
                />
              </div>
            )}

            {qrStatus && <p className="text-xs text-indigo-300">{qrStatus}</p>}
            {p115Status && <p className="text-xs text-emerald-300">{p115Status}</p>}

            <div className="border-t border-slate-800 pt-3">
              <p className="mb-1.5 text-xs text-slate-400">或手动填入 Cookie（UID=...; CID=...; SEID=...）</p>
              <div className="flex gap-2">
                <input
                  type="password"
                  value={manualCookie}
                  onChange={(e) => setManualCookie(e.target.value)}
                  placeholder="粘贴 Cookie 字符串"
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white"
                />
                <button
                  onClick={handleSaveManualCookie}
                  className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
                >
                  更新 Cookie
                </button>
              </div>
            </div>
          </div>

          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
            <div className="flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-base font-semibold text-white">
                <FolderOpen className="h-5 w-5 text-emerald-400" /> 云端暂存目录与落盘策略
              </h2>
              <button
                onClick={() => handleBrowseDir(0)}
                className="rounded-lg border border-slate-700 px-3 py-1 text-xs text-slate-200 hover:bg-slate-800"
              >
                浏览 115 目录
              </button>
            </div>

            {dirs.length > 0 && (
              <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950 p-3">
                <div className="flex flex-wrap items-center gap-1 text-xs text-slate-400">
                  {dirTrail.map((crumb, idx) => (
                    <span key={crumb.cid} className="inline-flex items-center gap-1">
                      {idx > 0 && <span>/</span>}
                      <button
                        onClick={() => handleBrowseDir(crumb.cid, crumb.name)}
                        className="text-indigo-400 hover:underline"
                      >
                        {crumb.name}
                      </button>
                    </span>
                  ))}
                </div>
                <div className="flex max-h-36 flex-wrap gap-1.5 overflow-y-auto">
                  {dirs.map((d) => (
                    <div key={d.cid} className="inline-flex items-center rounded-md bg-slate-800 text-xs">
                      <button
                        onClick={() => {
                          patch('p115_staging_cid', d.cid)
                          const fullPath = [...dirTrail.slice(1).map((t) => t.name), d.name].join('/')
                          patch('p115_staging_relative_path', `115/${fullPath}`)
                        }}
                        className="px-2.5 py-1 text-slate-200 hover:text-emerald-300"
                        title="设为暂存目录"
                      >
                        选用: {d.name}
                      </button>
                      <button
                        onClick={() => handleBrowseDir(d.cid, d.name)}
                        className="border-l border-slate-700 px-2 py-1 text-slate-400 hover:text-white"
                        title="进入子目录"
                      >
                        →
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2">
              <label className="block">
                <span className="text-xs text-slate-400">115 暂存父目录 CID</span>
                <input
                  type="number"
                  value={form.p115_staging_cid}
                  onChange={(e) => patch('p115_staging_cid', Number(e.target.value) || 0)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">对应挂载相对路径（相对 MEDIA_ROOT）</span>
                <input
                  value={form.p115_staging_relative_path}
                  onChange={(e) => patch('p115_staging_relative_path', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">默认入库目标媒体库目录</span>
                <input
                  value={form.p115_default_target_dir}
                  onChange={(e) => patch('p115_default_target_dir', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">默认整理模式</span>
                <select
                  value={form.p115_default_transfer_mode}
                  onChange={(e) =>
                    patch('p115_default_transfer_mode', e.target.value as '' | 'move' | 'hardlink')
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                >
                  <option value="">（留空，跟随工作流预设）</option>
                  <option value="move">move（云端直接移动，推荐 115）</option>
                  <option value="hardlink">hardlink（本地同卷硬链接保种）</option>
                </select>
              </label>
              <label className="block sm:col-span-2">
                <span className="text-xs text-slate-400">
                  115 专用工作流预设（可选，留空沿用 Anime Renamer 全局默认）
                </span>
                {workflowPresets.length > 0 ? (
                  <select
                    value={form.p115_workflow_preset_id}
                    onChange={(e) => patch('p115_workflow_preset_id', e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                  >
                    <option value="">（留空，沿用全局默认工作流预设）</option>
                    {form.p115_workflow_preset_id &&
                      !workflowPresets.some((p) => p.id === form.p115_workflow_preset_id) && (
                        <option value={form.p115_workflow_preset_id}>
                          {form.p115_workflow_preset_id}（当前值）
                        </option>
                      )}
                    {workflowPresets.map((p) => (
                      <option key={p.id} value={p.id}>
                        {formatWorkflowPresetLabel(p)}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    value={form.p115_workflow_preset_id}
                    onChange={(e) => patch('p115_workflow_preset_id', e.target.value)}
                    placeholder="留空沿用全局设置，或填工作流预设 ID（如 wf-115-move）"
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                  />
                )}
              </label>
            </div>
          </div>

          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 lg:col-span-2">
            <h2 className="text-base font-semibold text-white">完成检测、挂载探活与清理参数</h2>
            <div className="grid grid-cols-1 gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
              <label className="block">
                <span className="text-xs text-slate-400">115 轮询间隔（秒，≥5）</span>
                <input
                  type="number"
                  min={5}
                  value={form.p115_poll_interval_seconds}
                  onChange={(e) => patch('p115_poll_interval_seconds', Number(e.target.value) || 20)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">挂载连续稳定次数</span>
                <input
                  type="number"
                  min={1}
                  value={form.p115_mount_stable_checks}
                  onChange={(e) => patch('p115_mount_stable_checks', Number(e.target.value) || 2)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">等待挂载刷新超时（秒）</span>
                <input
                  type="number"
                  min={30}
                  value={form.p115_mount_wait_timeout_seconds}
                  onChange={(e) =>
                    patch('p115_mount_wait_timeout_seconds', Number(e.target.value) || 600)
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">离线下载超时（秒）</span>
                <input
                  type="number"
                  min={60}
                  value={form.p115_download_timeout_seconds}
                  onChange={(e) =>
                    patch('p115_download_timeout_seconds', Number(e.target.value) || 86400)
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
            </div>
            <div className="flex flex-wrap gap-6 pt-1 text-sm text-slate-200">
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.p115_check_mount_readiness}
                  onChange={(e) => patch('p115_check_mount_readiness', e.target.checked)}
                  className="h-4 w-4 rounded border-slate-600 bg-slate-950 text-indigo-600"
                />
                触发 Anime Renamer 前校验本地挂载盘可见与稳定
              </label>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.p115_cleanup_staging_dir_on_done}
                  onChange={(e) => patch('p115_cleanup_staging_dir_on_done', e.target.checked)}
                  className="h-4 w-4 rounded border-slate-600 bg-slate-950 text-indigo-600"
                />
                入库成功后自动清理已移空的 115 暂存子目录
              </label>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.p115_cleanup_offline_record_on_done}
                  onChange={(e) => patch('p115_cleanup_offline_record_on_done', e.target.checked)}
                  className="h-4 w-4 rounded border-slate-600 bg-slate-950 text-indigo-600"
                />
                入库成功后清理 115 离线任务列表记录（不删文件）
              </label>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: qBittorrent BT Downloader */}
      {activeTab === 'qb' && (
        <div className="space-y-5 rounded-2xl border border-slate-800 bg-slate-900/60 p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-white">qBittorrent Web API (BT 下载通道)</h2>
              <p className="text-xs text-slate-400">
                每个任务通过独立子目录 + Tag 隔离推送到 qBittorrent，下载完成后以硬链接保种模式触发 Anime Renamer 入库
              </p>
            </div>
            <button
              onClick={handleTestQb}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500"
            >
              <Download className="h-4 w-4" /> 测试 qBittorrent 连接
            </button>
          </div>

          {qbStatus && (
            <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 px-4 py-2 text-xs text-sky-300">
              {qbStatus}
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 text-sm md:grid-cols-2">
            <label className="block">
              <span className="text-xs text-slate-400">全局默认下载器（未选预设时使用）</span>
              <select
                value={form.default_downloader_type}
                onChange={(e) =>
                  patch('default_downloader_type', e.target.value as 'p115' | 'qbittorrent')
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              >
                <option value="p115">115 网盘云端离线</option>
                <option value="qbittorrent">qBittorrent (BT 下载)</option>
              </select>
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">qBittorrent Web UI 地址</span>
              <input
                value={form.qb_base_url}
                onChange={(e) => patch('qb_base_url', e.target.value)}
                placeholder="http://qbittorrent:8080 或 http://127.0.0.1:8080"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">用户名</span>
              <input
                value={form.qb_username}
                onChange={(e) => patch('qb_username', e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">密码</span>
              <div className="mt-1 flex gap-1.5">
                <input
                  type={showQbPwd ? 'text' : 'password'}
                  value={form.qb_password}
                  onChange={(e) => patch('qb_password', e.target.value)}
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
                <button
                  type="button"
                  onClick={() => setShowQbPwd((v) => !v)}
                  className="rounded-lg border border-slate-700 px-2.5 text-slate-400 hover:text-white"
                >
                  {showQbPwd ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">qBittorrent 分类名 (Category)</span>
              <input
                value={form.qb_category}
                onChange={(e) => patch('qb_category', e.target.value)}
                placeholder="ani-radar"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">qB 内部下载根目录（每个任务会自动追加 /task-xxx）</span>
              <input
                value={form.qb_save_path}
                onChange={(e) => patch('qb_save_path', e.target.value)}
                placeholder="/downloads/ani-radar"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">对应相对 MEDIA_ROOT 的路径（传给 Anime Renamer）</span>
              <input
                value={form.qb_relative_path}
                onChange={(e) => patch('qb_relative_path', e.target.value)}
                placeholder="downloads/ani-radar"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">BT 默认目标媒体库目录（同卷支持硬链接）</span>
              <input
                value={form.qb_default_target_dir}
                onChange={(e) => patch('qb_default_target_dir', e.target.value)}
                placeholder="library/anime"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">BT 默认整理模式</span>
              <select
                value={form.qb_default_transfer_mode}
                onChange={(e) =>
                  patch('qb_default_transfer_mode', e.target.value as '' | 'hardlink' | 'move')
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              >
                <option value="">（留空，跟随工作流预设）</option>
                <option value="hardlink">hardlink（硬链接保种，推荐）</option>
                <option value="move">move（移动，不保种）</option>
              </select>
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">
                qBittorrent 专用工作流预设（可选，留空沿用全局默认）
              </span>
              {workflowPresets.length > 0 ? (
                <select
                  value={form.qb_workflow_preset_id}
                  onChange={(e) => patch('qb_workflow_preset_id', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">（留空，沿用全局默认工作流预设）</option>
                  {form.qb_workflow_preset_id &&
                    !workflowPresets.some((p) => p.id === form.qb_workflow_preset_id) && (
                      <option value={form.qb_workflow_preset_id}>
                        {form.qb_workflow_preset_id}（当前值）
                      </option>
                    )}
                  {workflowPresets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {formatWorkflowPresetLabel(p)}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  value={form.qb_workflow_preset_id}
                  onChange={(e) => patch('qb_workflow_preset_id', e.target.value)}
                  placeholder="留空沿用全局设置，或填工作流预设 ID"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              )}
            </label>
          </div>
        </div>
      )}

      {/* TAB 3: Anime Renamer Integration */}
      {activeTab === 'renamer' && (
        <div className="space-y-5 rounded-2xl border border-slate-800 bg-slate-900/60 p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-white">Anime Renamer 外部联动配置</h2>
              <p className="text-xs text-slate-400">
                对接 EBShana/ani-renamer 的 `/api/integration/ingest` + Webhook 完整 `targets` 回调
              </p>
            </div>
            <button
              onClick={handleTestRenamer}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500"
            >
              <ShieldCheck className="h-4 w-4" /> 测试连接并同步目录组 / 工作流预设
            </button>
          </div>

          {renamerStatus && (
            <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 px-4 py-2 text-xs text-sky-300">
              {renamerStatus}
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 text-sm md:grid-cols-2">
            <label className="block">
              <span className="text-xs text-slate-400">Anime Renamer API 地址</span>
              <input
                value={form.anime_renamer_base_url}
                onChange={(e) => patch('anime_renamer_base_url', e.target.value)}
                placeholder="http://anime-renamer:8080/api"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">Anime Renamer API Key (`X-API-Key`)</span>
              <div className="mt-1 flex gap-1.5">
                <input
                  type={showApiKey ? 'text' : 'password'}
                  value={form.anime_renamer_api_key}
                  onChange={(e) => patch('anime_renamer_api_key', e.target.value)}
                  placeholder="在 Anime Renamer 设置页生成"
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
                <button
                  type="button"
                  onClick={() => setShowApiKey((v) => !v)}
                  className="rounded-lg border border-slate-700 px-2.5 text-slate-400 hover:text-white"
                >
                  {showApiKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">Ani-Radar Webhook 回调基地址（供 Renamer 访问）</span>
              <input
                value={form.webhook_base_url}
                onChange={(e) => patch('webhook_base_url', e.target.value)}
                placeholder="http://ani-radar:8000"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">共享媒体根目录 (`MEDIA_ROOT`)</span>
              <input
                value={form.media_root}
                onChange={(e) => patch('media_root', e.target.value)}
                placeholder="/media"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>

            <label className="block">
              <span className="text-xs text-slate-400">默认目录组 ID（可选，优先于自动匹配）</span>
              {renamerGroups.length > 0 ? (
                <select
                  value={form.anime_renamer_default_group_id}
                  onChange={(e) => patch('anime_renamer_default_group_id', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">（留空，按 target_dir 自动匹配）</option>
                  {renamerGroups.map((g) => (
                    <option key={g.id} value={g.id}>
                      {g.name} ({g.id})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  value={form.anime_renamer_default_group_id}
                  onChange={(e) => patch('anime_renamer_default_group_id', e.target.value)}
                  placeholder="留空或点击上方测试连接自动拉取"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              )}
            </label>

            <label className="block md:col-span-2">
              <span className="text-xs text-slate-400">
                默认工作流预设 (`workflow_preset_id`)
                {renamerDefaultWfLabel
                  ? ` · Renamer 外部默认: ${renamerDefaultWfLabel}`
                  : ' · 留空跟随 Anime Renamer 外部任务默认工作流预设'}
              </span>
              {workflowPresets.length > 0 ? (
                <select
                  value={form.anime_renamer_default_workflow_preset_id}
                  onChange={(e) =>
                    patch('anime_renamer_default_workflow_preset_id', e.target.value)
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">
                    （留空，跟随 Anime Renamer「设置 → 外部联动 → 外部任务默认工作流预设」）
                  </option>
                  {form.anime_renamer_default_workflow_preset_id &&
                    !workflowPresets.some(
                      (p) => p.id === form.anime_renamer_default_workflow_preset_id,
                    ) && (
                      <option value={form.anime_renamer_default_workflow_preset_id}>
                        {form.anime_renamer_default_workflow_preset_id}（当前值）
                      </option>
                    )}
                  {workflowPresets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {formatWorkflowPresetLabel(p)}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  value={form.anime_renamer_default_workflow_preset_id}
                  onChange={(e) =>
                    patch('anime_renamer_default_workflow_preset_id', e.target.value)
                  }
                  placeholder="留空跟随 Renamer 外部默认，或点击上方按钮拉取工作流预设"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              )}
            </label>

            <label className="block">
              <span className="text-xs text-slate-400">115 云盘专用工作流预设（可选覆盖）</span>
              {workflowPresets.length > 0 ? (
                <select
                  value={form.p115_workflow_preset_id}
                  onChange={(e) => patch('p115_workflow_preset_id', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">（留空，沿用上方默认工作流预设）</option>
                  {form.p115_workflow_preset_id &&
                    !workflowPresets.some((p) => p.id === form.p115_workflow_preset_id) && (
                      <option value={form.p115_workflow_preset_id}>
                        {form.p115_workflow_preset_id}（当前值）
                      </option>
                    )}
                  {workflowPresets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {formatWorkflowPresetLabel(p)}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  value={form.p115_workflow_preset_id}
                  onChange={(e) => patch('p115_workflow_preset_id', e.target.value)}
                  placeholder="留空沿用默认工作流预设"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              )}
            </label>

            <label className="block">
              <span className="text-xs text-slate-400">qBittorrent 专用工作流预设（可选覆盖）</span>
              {workflowPresets.length > 0 ? (
                <select
                  value={form.qb_workflow_preset_id}
                  onChange={(e) => patch('qb_workflow_preset_id', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">（留空，沿用上方默认工作流预设）</option>
                  {form.qb_workflow_preset_id &&
                    !workflowPresets.some((p) => p.id === form.qb_workflow_preset_id) && (
                      <option value={form.qb_workflow_preset_id}>
                        {form.qb_workflow_preset_id}（当前值）
                      </option>
                    )}
                  {workflowPresets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {formatWorkflowPresetLabel(p)}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  value={form.qb_workflow_preset_id}
                  onChange={(e) => patch('qb_workflow_preset_id', e.target.value)}
                  placeholder="留空沿用默认工作流预设"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              )}
            </label>

            <label className="block">
              <span className="text-xs text-slate-400">默认命名预设 ID（留空跟随工作流预设）</span>
              {renamerPresets.length > 0 ? (
                <select
                  value={form.anime_renamer_default_naming_preset_id}
                  onChange={(e) => patch('anime_renamer_default_naming_preset_id', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">（沿用 Anime Renamer 默认命名预设）</option>
                  {renamerPresets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.id})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  value={form.anime_renamer_default_naming_preset_id}
                  onChange={(e) => patch('anime_renamer_default_naming_preset_id', e.target.value)}
                  placeholder="留空或点击上方测试连接自动拉取"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              )}
            </label>

            <label className="block">
              <span className="text-xs text-slate-400">目标文件冲突策略</span>
              <select
                value={form.anime_renamer_default_conflict_policy}
                onChange={(e) =>
                  patch(
                    'anime_renamer_default_conflict_policy',
                    e.target.value as '' | 'skip' | 'overwrite' | 'suffix',
                  )
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              >
                <option value="">沿用 Anime Renamer 设置</option>
                <option value="skip">skip（跳过冲突，人工处理）</option>
                <option value="overwrite">overwrite（覆盖旧文件）</option>
                <option value="suffix">suffix（追加后缀保留两份）</option>
              </select>
            </label>

            <label className="block">
              <span className="text-xs text-slate-400">漏回调兜底对账间隔（秒）</span>
              <input
                type="number"
                min={10}
                value={form.anime_renamer_reconcile_interval_seconds}
                onChange={(e) =>
                  patch('anime_renamer_reconcile_interval_seconds', Number(e.target.value) || 30)
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">本地刮削覆盖（NFO + 海报/剧照）</span>
              <select
                value={
                  form.anime_renamer_default_scrape === null ||
                  form.anime_renamer_default_scrape === undefined
                    ? ''
                    : form.anime_renamer_default_scrape
                      ? 'true'
                      : 'false'
                }
                onChange={(e) =>
                  patch(
                    'anime_renamer_default_scrape',
                    e.target.value === '' ? null : e.target.value === 'true',
                  )
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              >
                <option value="">跟随工作流预设 / Anime Renamer 设置（推荐）</option>
                <option value="true">强制开启刮削（覆盖工作流预设）</option>
                <option value="false">强制关闭刮削（覆盖工作流预设）</option>
              </select>
            </label>
          </div>

          <p className="rounded-xl border border-slate-800 bg-slate-950/60 px-3.5 py-2.5 text-xs text-slate-400">
            参数生效优先级：单任务显式覆盖（整理模式 / 刮削 / 冲突策略 / 命名预设） &gt;{' '}
            <code className="text-indigo-300">workflow_preset_id</code>（下载器专用 &gt; 全局默认） &gt; Anime
            Renamer 外部任务默认工作流预设 &gt; 全局设置。留空 / 选「跟随工作流预设」时，Ani-Radar
            不会在请求体中强行传死对应字段。
          </p>
        </div>
      )}

      {/* TAB 3: Bangumi Archive & API */}
      {activeTab === 'bangumi' && (
        <div className="space-y-5 rounded-2xl border border-slate-800 bg-slate-900/60 p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-white">Bangumi 归档底座与 API 补充</h2>
              <p className="text-xs text-slate-400">
                本地已缓存 {syncStatusQuery.data?.local_subjects ?? 0} 部动画 /{' '}
                {syncStatusQuery.data?.local_episodes ?? 0} 条分集
                {syncStatusQuery.data?.sync_state?.archive_name
                  ? ` · 上次归档: ${syncStatusQuery.data.sync_state.archive_name} (${syncStatusQuery.data.sync_state.status})`
                  : ''}
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                onClick={async () => {
                  setBgmActionMsg('正在同步每日放送...')
                  try {
                    const r = await api.syncCalendar()
                    setBgmActionMsg(`每日放送同步完成（${r.days} 天）`)
                    qc.invalidateQueries({ queryKey: ['catalog-sync-status'] })
                  } catch (e) {
                    setBgmActionMsg(`同步失败: ${e instanceof Error ? e.message : String(e)}`)
                  }
                }}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
              >
                立即同步每日放送
              </button>
              <button
                onClick={async () => {
                  setBgmActionMsg('正在提交后台全量 Archive 同步...')
                  try {
                    const r = await api.syncArchive(false)
                    setBgmActionMsg(r.message || '已提交后台同步')
                    qc.invalidateQueries({ queryKey: ['catalog-sync-status'] })
                  } catch (e) {
                    setBgmActionMsg(`触发失败: ${e instanceof Error ? e.message : String(e)}`)
                  }
                }}
                className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
              >
                同步最新 bangumi/Archive
              </button>
              <button
                onClick={async () => {
                  setBgmActionMsg('正在提交强制重导...')
                  try {
                    const r = await api.syncArchive(true)
                    setBgmActionMsg(r.message || '已提交强制重导')
                  } catch (e) {
                    setBgmActionMsg(`触发失败: ${e instanceof Error ? e.message : String(e)}`)
                  }
                }}
                className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-300 hover:bg-amber-500/20"
              >
                强制重新导入
              </button>
            </div>
          </div>

          {bgmActionMsg && (
            <div className="rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-4 py-2 text-xs text-indigo-200">
              {bgmActionMsg}
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 text-sm md:grid-cols-2">
            <label className="block md:col-span-2">
              <span className="text-xs text-slate-400">bangumi/Archive 索引 URL（可替换为 GitHub 加速镜像）</span>
              <input
                value={form.bgm_archive_latest_url}
                onChange={(e) => patch('bgm_archive_latest_url', e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">Bangumi API 基地址</span>
              <input
                value={form.bgm_api_base_url}
                onChange={(e) => patch('bgm_api_base_url', e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">每日放送自动同步间隔（小时）</span>
              <input
                type="number"
                min={1}
                value={form.bgm_calendar_sync_hours}
                onChange={(e) => patch('bgm_calendar_sync_hours', Number(e.target.value) || 12)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">后台封面慢爬请求间隔（秒，建议 ≥ 1.0 防限流）</span>
              <input
                type="number"
                step="0.1"
                min={0.3}
                value={form.bgm_cover_crawl_interval_seconds}
                onChange={(e) =>
                  patch('bgm_cover_crawl_interval_seconds', Number(e.target.value) || 1.2)
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="flex items-center gap-2 self-end pb-2 text-sm text-slate-200">
              <input
                type="checkbox"
                checked={form.bgm_cover_crawl_enabled}
                onChange={(e) => patch('bgm_cover_crawl_enabled', e.target.checked)}
                className="h-4 w-4 rounded border-slate-600 bg-slate-950 text-indigo-600"
              />
              启用后台自动缓慢爬取 Archive 条目封面（优先补当前浏览页与高分新番）
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">请求 User-Agent（Bangumi API 规范要求）</span>
              <input
                value={form.bgm_user_agent}
                onChange={(e) => patch('bgm_user_agent', e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">Bangumi Access Token（可选，用于 NSFW 条目与更高配额）</span>
              <div className="mt-1 flex gap-1.5">
                <input
                  type={showBgmToken ? 'text' : 'password'}
                  value={form.bgm_access_token}
                  onChange={(e) => patch('bgm_access_token', e.target.value)}
                  placeholder="可选，在 next.bgm.tv/demo/access-token 生成"
                  className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
                <button
                  type="button"
                  onClick={() => setShowBgmToken((v) => !v)}
                  className="rounded-lg border border-slate-700 px-2.5 text-slate-400 hover:text-white"
                >
                  {showBgmToken ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </label>
          </div>
        </div>
      )}

      {/* TAB 4: Indexers & Auto-RSS */}
      {activeTab === 'indexers' && (
        <div className="space-y-6">
          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-6">
            <h2 className="text-base font-semibold text-white">内置资源站地址、代理与自动追番调度</h2>
            <div className="grid grid-cols-1 gap-4 text-sm md:grid-cols-2">
              <label className="block">
                <span className="text-xs text-slate-400">Mikan 蜜柑计划地址（可改镜像如 https://mikanime.tv）</span>
                <input
                  value={form.mikan_base_url}
                  onChange={(e) => patch('mikan_base_url', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">DMHY 动漫花园地址</span>
                <input
                  value={form.dmhy_base_url}
                  onChange={(e) => patch('dmhy_base_url', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">Nyaa 地址</span>
                <input
                  value={form.nyaa_base_url}
                  onChange={(e) => patch('nyaa_base_url', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">
                  资源站专用代理（仅用于抓取 RSS/种子，绝不影响 115 直连 IP）
                </span>
                <input
                  value={form.indexer_proxy}
                  onChange={(e) => patch('indexer_proxy', e.target.value)}
                  placeholder="留空直连，如 http://127.0.0.1:7890"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">抓取请求超时（秒）</span>
                <input
                  type="number"
                  min={3}
                  value={form.indexer_timeout_seconds}
                  onChange={(e) => patch('indexer_timeout_seconds', Number(e.target.value) || 20)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">自动追番 RSS 轮询间隔（分钟）</span>
                <input
                  type="number"
                  min={1}
                  value={form.rss_auto_poll_interval_minutes}
                  onChange={(e) =>
                    patch('rss_auto_poll_interval_minutes', Number(e.target.value) || 15)
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
            </div>

            <div className="flex flex-wrap items-center gap-6 pt-1 text-sm">
              <label className="inline-flex items-center gap-2 text-slate-200">
                <input
                  type="checkbox"
                  checked={form.rss_auto_poll_enabled}
                  onChange={(e) => patch('rss_auto_poll_enabled', e.target.checked)}
                  className="h-4 w-4 rounded border-slate-600 bg-slate-950 text-indigo-600"
                />
                启用定时自动追番轮询
              </label>

              <div className="flex items-center gap-2 text-xs">
                <span className="text-slate-400">默认轮询渠道：</span>
                {['mikan', 'dmhy', 'nyaa'].map((ch) => {
                  const active = form.rss_default_channels.includes(ch)
                  return (
                    <button
                      type="button"
                      key={ch}
                      onClick={() =>
                        patch(
                          'rss_default_channels',
                          active
                            ? form.rss_default_channels.filter((x) => x !== ch)
                            : [...form.rss_default_channels, ch],
                        )
                      }
                      className={`rounded-lg px-2.5 py-1 font-medium uppercase ${
                        active
                          ? 'bg-indigo-500/20 text-indigo-300 ring-1 ring-indigo-500/40'
                          : 'bg-slate-800 text-slate-500'
                      }`}
                    >
                      {ch}
                    </button>
                  )
                })}
              </div>
            </div>
          </div>

          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-6">
            <h2 className="text-base font-semibold text-white">自定义 RSS / Torznab (Prowlarr / Jackett) 渠道</h2>
            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                value={newIdxName}
                onChange={(e) => setNewIdxName(e.target.value)}
                placeholder="渠道名称（如 Prowlarr-U2）"
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white sm:w-48"
              />
              <select
                value={newIdxType}
                onChange={(e) => setNewIdxType(e.target.value as 'rss' | 'mikan' | 'dmhy' | 'nyaa')}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                <option value="rss">通用 RSS / Torznab</option>
                <option value="mikan">Mikan 镜像</option>
                <option value="dmhy">DMHY 镜像</option>
                <option value="nyaa">Nyaa 镜像</option>
              </select>
              <input
                value={newIdxUrl}
                onChange={(e) => setNewIdxUrl(e.target.value)}
                placeholder="RSS / Feed URL"
                className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              />
              <button
                onClick={() => {
                  if (!newIdxName.trim() || !newIdxUrl.trim()) return
                  createIdxMut.mutate({
                    name: newIdxName.trim(),
                    indexer_type: newIdxType,
                    base_url: newIdxUrl.trim(),
                  })
                }}
                className="inline-flex items-center justify-center gap-1 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
              >
                <Plus className="h-4 w-4" /> 添加
              </button>
            </div>

            <div className="space-y-2">
              {(indexerConfigsQuery.data || []).map((cfg) => (
                <div
                  key={cfg.id}
                  className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-950/70 px-3.5 py-2.5 text-sm"
                >
                  <div className="min-w-0 pr-3">
                    <div className="flex items-center gap-2">
                      <span className="font-medium text-white">{cfg.name}</span>
                      <span className="rounded bg-slate-800 px-2 py-0.5 text-xs uppercase text-slate-300">
                        {cfg.indexer_type}
                      </span>
                    </div>
                    <p className="truncate text-xs text-slate-500">{cfg.base_url}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => toggleIdxMut.mutate({ id: cfg.id, enabled: !cfg.enabled })}
                      className={`rounded-lg px-2.5 py-1 text-xs ${
                        cfg.enabled
                          ? 'bg-emerald-500/20 text-emerald-300'
                          : 'bg-slate-800 text-slate-500'
                      }`}
                    >
                      {cfg.enabled ? '已启用' : '已禁用'}
                    </button>
                    <button
                      onClick={() => deleteIdxMut.mutate(cfg.id)}
                      className="rounded-lg bg-rose-500/15 p-1.5 text-rose-400 hover:bg-rose-500/25"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              ))}
              {(indexerConfigsQuery.data || []).length === 0 && (
                <p className="text-xs text-slate-500">尚未添加额外自定义 RSS 渠道（内置 Mikan / DMHY / Nyaa 已默认可用）</p>
              )}
            </div>
          </div>
        </div>
      )}

    </div>
  )
}
