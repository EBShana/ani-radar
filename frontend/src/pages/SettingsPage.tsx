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
import { api, type AppSettingsData } from '../api'
import { useFeedback } from '../components/FeedbackProvider'
import { Select } from '../components/Select'
import { TagListInput, type TagSuggestion } from '../components/TagListInput'

type SettingsTab = 'p115' | 'qb' | 'renamer' | 'bangumi' | 'indexers'

const SPECIAL_DIR_SUGGESTIONS: TagSuggestion[] = [
  'SPs',
  'Specials',
  '特典',
  '映像特典',
  'CDs',
  'Scans',
  'Bonus',
  'Extras',
  'Menu',
  'PV',
  'CM',
  'Preview',
  'Trailer',
  'EXTRA',
  'BDMV',
  'OST',
  'Soundtrack',
  'Music',
  'Drama',
  'Booklet',
  'Artbook',
  'Fonts',
  'Font',
].map((value) => ({ value }))

const IGNORE_MARKER_SUGGESTIONS: TagSuggestion[] = [
  { value: '.ignore', aliases: ['emby', 'jellyfin'] },
  { value: '.nomedia', aliases: ['android', 'kodi', 'plex'] },
  { value: '.plexignore', aliases: ['plex'] },
  { value: '.embyignore', aliases: ['emby'] },
]

function csvToTags(raw: string): string[] {
  return (raw || '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
}

function tagsToCsv(tags: string[]): string {
  return tags.map((s) => s.trim()).filter(Boolean).join(',')
}

const SOURCE_OPTIONS_4 = [
  { value: 'tmdb_first', label: 'TMDB 优先（缺时用 Bangumi 补）' },
  { value: 'bangumi_first', label: 'Bangumi 优先（缺时用 TMDB 补）' },
  { value: 'tmdb', label: '仅 TMDB' },
  { value: 'bangumi', label: '仅 Bangumi' },
] as const

const SOURCE_OPTIONS_5 = [
  { value: 'merge', label: '合并 TMDB 与 Bangumi（推荐）' },
  ...SOURCE_OPTIONS_4,
] as const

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
  const [dirs, setDirs] = useState<Array<{ cid: string; name: string }>>([])
  const [dirTrail, setDirTrail] = useState<Array<{ cid: string; name: string }>>([
    { cid: '0', name: '根目录' },
  ])

  // Built-in Renamer / TMDB test state
  const [showTmdbKey, setShowTmdbKey] = useState(false)
  const [showBgmToken, setShowBgmToken] = useState(false)
  const [tmdbStatus, setTmdbStatus] = useState('')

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

  const namingPresetsQuery = useQuery({
    queryKey: ['naming-presets'],
    queryFn: api.listNamingPresets,
  })
  const namingPresets = namingPresetsQuery.data?.presets || []

  const p115QuotaQuery = useQuery({
    queryKey: ['p115-quota'],
    queryFn: () => api.getP115Quota(false),
    refetchInterval: 30000,
  })
  const p115Quota = p115QuotaQuery.data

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
      qc.invalidateQueries({ queryKey: ['p115-quota'] })
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['app-settings'] })
      qc.invalidateQueries({ queryKey: ['p115-quota'] })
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

  async function handleBrowseDir(cid: string, name?: string) {
    try {
      const res = await api.listP115Dirs(cid)
      setDirs(res.dirs)
      if (cid === '0' || !cid) {
        setDirTrail([{ cid: '0', name: '根目录' }])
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

  async function handleTestTmdb() {
    if (!form) return
    setTmdbStatus('正在保存并检测 TMDB 连接...')
    try {
      await api.updateSettings({
        tmdb_api_key: form.tmdb_api_key,
        tmdb_lang: form.tmdb_lang,
        indexer_proxy: form.indexer_proxy,
      })
      const res = await api.testTmdb(form.tmdb_api_key)
      const modeTag = res.proxy ? '（已通过代理）' : '（直连）'
      if (res.ok) {
        setTmdbStatus(`${res.message || 'TMDB 连接正常！'}${modeTag}`)
      } else {
        setTmdbStatus(`TMDB 连接失败${modeTag}：${res.detail || res.message || '未知错误'}`)
      }
    } catch (e) {
      setTmdbStatus(`TMDB 连接失败: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  function applyNetworkDriveDefaults(enabled: boolean) {
    if (!form) return
    if (!enabled) {
      patch('renamer_network_drive_mode', false)
      return
    }
    setForm((prev) =>
      prev
        ? {
            ...prev,
            renamer_network_drive_mode: true,
            renamer_item_delay_ms: prev.renamer_item_delay_ms || 400,
            renamer_scan_dir_delay_ms: prev.renamer_scan_dir_delay_ms || 120,
            renamer_scraper_write_delay_ms: prev.renamer_scraper_write_delay_ms || 200,
            renamer_scraper_write_concurrency: 1,
          }
        : prev,
    )
  }

  if (!form) {
    return <div className="py-12 text-center text-sm text-slate-400">正在加载系统配置...</div>
  }

  const tabs: Array<{ id: SettingsTab; label: string; icon: typeof HardDrive }> = [
    { id: 'p115', label: '115 网盘', icon: HardDrive },
    { id: 'qb', label: 'BT 下载器 (qBittorrent)', icon: Download },
    { id: 'renamer', label: '内置整理与刮削', icon: ShieldCheck },
    { id: 'bangumi', label: '元数据', icon: Database },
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
              <Select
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
              </Select>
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
                onClick={() => handleBrowseDir('0')}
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
                <span className="text-xs text-slate-400">115 离线下载目录 CID（通过上方浏览选中，文件直接下载到此目录）</span>
                <input
                  type="text"
                  inputMode="numeric"
                  value={String(form.p115_staging_cid ?? '0')}
                  onChange={(e) => patch('p115_staging_cid', e.target.value.replace(/\D+/g, ''))}
                  placeholder="0（默认云下载）或 19 位目录 CID"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 font-mono text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">115 暂存目录的本地挂载路径（相对 MEDIA_ROOT，须与上方 CID 对应同一目录）</span>
                <input
                  value={form.p115_staging_relative_path}
                  onChange={(e) => patch('p115_staging_relative_path', e.target.value)}
                  placeholder="例如 115/云下载"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">115 默认目标动画库路径（相对 MEDIA_ROOT，须与暂存目录同挂载盘以云端秒移）</span>
                <input
                  value={form.p115_default_target_dir}
                  onChange={(e) => patch('p115_default_target_dir', e.target.value)}
                  placeholder="例如 115/library/anime"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">默认整理模式</span>
                <Select
                  value={form.p115_default_transfer_mode}
                  onChange={(e) =>
                    patch('p115_default_transfer_mode', e.target.value as 'move' | 'hardlink')
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                >
                  <option value="move">move（云端直接移动，推荐 115）</option>
                  <option value="hardlink">hardlink（本地同卷硬链接保种）</option>
                </Select>
              </label>
            </div>
          </div>

          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-5 lg:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-white">完成检测、日/月下载限额与防风控参数</h2>
                <p className="text-xs text-slate-400">
                  115 全流程均内置串行节流与随机抖动；超出每日/每月限额或触发 115 云端配额不足时，新任务会自动进入排队态（不标失败），跨天/跨月或调高限额后自动分批平滑续传。
                </p>
              </div>
              {p115Quota && (
                <div
                  className={`flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl border px-3.5 py-2 text-xs ${
                    p115Quota.exceeded
                      ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
                      : p115Quota.limit > 0 && p115Quota.used / p115Quota.limit >= 0.8
                        ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
                        : 'border-emerald-500/30 bg-emerald-500/10 text-emerald-200'
                  }`}
                >
                  <span>
                    今日已提交 <strong className="text-white">{p115Quota.daily_used}</strong>
                    {p115Quota.daily_limit > 0 ? (
                      <>
                        {' / '}
                        <strong className="text-white">{p115Quota.daily_limit}</strong>
                      </>
                    ) : (
                      '（不限）'
                    )}
                  </span>
                  <span className="text-slate-500">|</span>
                  <span>
                    本月（{p115Quota.month}）<strong className="text-white">{p115Quota.used}</strong>
                    {p115Quota.limit > 0 ? (
                      <>
                        {' / '}
                        <strong className="text-white">{p115Quota.limit}</strong>
                        {' · 剩 '}
                        <strong>{p115Quota.remaining}</strong>
                      </>
                    ) : (
                      '（不限）'
                    )}
                  </span>
                  {p115Quota.cloud && (
                    <>
                      <span className="text-slate-500">|</span>
                      <span>
                        115 云端剩余{' '}
                        <strong className="text-white">{p115Quota.cloud.surplus}</strong> /{' '}
                        {p115Quota.cloud.total}
                      </span>
                    </>
                  )}
                  {p115Quota.queued_count > 0 && (
                    <>
                      <span className="text-slate-500">|</span>
                      <span className="font-medium text-amber-300">
                        排队等待 {p115Quota.queued_count} 条
                      </span>
                    </>
                  )}
                  <button
                    type="button"
                    onClick={async () => {
                      const fresh = await api.getP115Quota(true)
                      qc.setQueryData(['p115-quota'], fresh)
                    }}
                    title="刷新 115 云端剩余配额"
                    className="ml-1 inline-flex items-center rounded p-0.5 text-slate-300 hover:bg-slate-800 hover:text-white"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>
            <div className="grid grid-cols-1 gap-4 text-sm sm:grid-cols-2 lg:grid-cols-3">
              <label className="block">
                <span className="text-xs text-slate-400">
                  每日离线下载限额（条/天，0 为不限制，大批量追老番建议设 50~150）
                </span>
                <input
                  type="number"
                  min={0}
                  value={form.p115_daily_quota ?? 0}
                  onChange={(e) =>
                    patch('p115_daily_quota', Math.max(0, Number(e.target.value) || 0))
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">每月离线下载限额（条/月，0 为不限制，默认 1500）</span>
                <input
                  type="number"
                  min={0}
                  value={form.p115_monthly_quota}
                  onChange={(e) =>
                    patch('p115_monthly_quota', Math.max(0, Number(e.target.value) || 0))
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">115 云端 API 最小请求间隔（ms，默认 800）</span>
                <input
                  type="number"
                  min={0}
                  max={10000}
                  value={form.p115_api_min_interval_ms}
                  onChange={(e) =>
                    patch('p115_api_min_interval_ms', Math.max(0, Number(e.target.value) || 0))
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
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
              <label className="block">
                <span className="text-xs text-slate-400">
                  失败任务自动重试次数（0 为关闭，默认 3 次，对网络抖动/超时等临时失败生效）
                </span>
                <input
                  type="number"
                  min={0}
                  max={20}
                  value={form.task_auto_retry_max_attempts ?? 3}
                  onChange={(e) =>
                    patch(
                      'task_auto_retry_max_attempts',
                      Math.min(20, Math.max(0, Number(e.target.value) || 0)),
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">
                  失败自动重试基础间隔（秒，默认 60 秒，每次重试按指数翻倍退避）
                </span>
                <input
                  type="number"
                  min={10}
                  max={3600}
                  value={form.task_auto_retry_base_delay_seconds ?? 60}
                  onChange={(e) =>
                    patch(
                      'task_auto_retry_base_delay_seconds',
                      Math.min(3600, Math.max(10, Number(e.target.value) || 60)),
                    )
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
                触发内置整理引擎前校验本地挂载盘可见与稳定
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
                推送种子至 qBittorrent 下载，完成后自动定位文件并以硬链接保种或移动方式整理入库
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
              <Select
                value={form.default_downloader_type}
                onChange={(e) =>
                  patch('default_downloader_type', e.target.value as 'p115' | 'qbittorrent')
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              >
                <option value="p115">115 网盘云端离线</option>
                <option value="qbittorrent">qBittorrent (BT 下载)</option>
              </Select>
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">qBittorrent Web UI 地址（独立部署请填宿主机局域网 IP，不要填 127.0.0.1）</span>
              <input
                value={form.qb_base_url}
                onChange={(e) => patch('qb_base_url', e.target.value)}
                placeholder="例如 http://192.168.1.2:8080 或同 compose 内 http://qbittorrent:8080"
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
              <span className="text-xs text-slate-400">qB 自身视角的下载目录（传给 qBittorrent 的绝对保存路径）</span>
              <input
                value={form.qb_save_path}
                onChange={(e) => patch('qb_save_path', e.target.value)}
                placeholder="/downloads/ani-radar"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">Ani-Radar 视角的下载目录（相对 MEDIA_ROOT，须与上方目录指向宿主机同一位置）</span>
              <input
                value={form.qb_relative_path}
                onChange={(e) => patch('qb_relative_path', e.target.value)}
                placeholder="downloads/ani-radar"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">BT 默认目标动画库目录（相对 MEDIA_ROOT，与下载目录同卷同挂载支持硬链接保种）</span>
              <input
                value={form.qb_default_target_dir}
                onChange={(e) => patch('qb_default_target_dir', e.target.value)}
                placeholder="library/anime"
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              />
            </label>
            <label className="block">
              <span className="text-xs text-slate-400">BT 默认整理模式</span>
              <Select
                value={form.qb_default_transfer_mode}
                onChange={(e) =>
                  patch('qb_default_transfer_mode', e.target.value as 'hardlink' | 'move')
                }
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
              >
                <option value="hardlink">hardlink（硬链接保种，推荐）</option>
                <option value="move">move（移动，不保种）</option>
              </Select>
            </label>
          </div>
        </div>
      )}

      {/* TAB 3: Built-in Renamer & Scraper Engine */}
      {activeTab === 'renamer' && (
        <div className="space-y-6">
          {/* Card 1: Core Paths & Rename Execution */}
          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-white">内置重命名与整理策略</h2>
                <p className="text-xs text-slate-400">
                  内置整理与刮削引擎：下载完成后自动依据 Bangumi ID / TMDB ID 重命名整理入库并可选生成 NFO/海报。命名模板请在「规则中心 → 重命名模板预设」自定义。
                </p>
              </div>
              {onOpenPresets && (
                <button
                  onClick={onOpenPresets}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-medium text-cyan-300 hover:bg-cyan-500/20"
                >
                  <Sliders className="h-3.5 w-3.5" /> 管理重命名模板预设
                </button>
              )}
            </div>

            <div className="grid grid-cols-1 gap-4 text-sm md:grid-cols-2">
              <label className="block">
                <span className="text-xs text-slate-400">媒体根目录 (`MEDIA_ROOT`)</span>
                <input
                  value={form.media_root}
                  onChange={(e) => patch('media_root', e.target.value)}
                  placeholder="/media"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">默认重命名模板预设</span>
                <Select
                  value={form.renamer_default_naming_preset_id}
                  onChange={(e) => patch('renamer_default_naming_preset_id', e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  {namingPresets.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} ({p.id}){p.is_default ? ' · 默认' : ''}
                    </option>
                  ))}
                  {namingPresets.length === 0 && (
                    <option value="preset-simple">简洁命名 (preset-simple)</option>
                  )}
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">默认目标文件冲突策略</span>
                <Select
                  value={form.renamer_default_conflict_policy}
                  onChange={(e) =>
                    patch(
                      'renamer_default_conflict_policy',
                      e.target.value as 'skip' | 'overwrite' | 'suffix',
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="skip">skip（跳过已有文件，保护现存内容）</option>
                  <option value="overwrite">overwrite（覆盖已有文件）</option>
                  <option value="suffix">suffix（追加 (1) 后缀保留两份）</option>
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">特典目录等其余素材处理</span>
                <Select
                  value={form.renamer_asset_policy}
                  onChange={(e) =>
                    patch('renamer_asset_policy', e.target.value as 'move' | 'keep')
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="move">随作品一并移动到目标作品目录</option>
                  <option value="keep">保留在原下载位置不动</option>
                </Select>
              </label>

              <div className="block md:col-span-2">
                <span className="text-xs text-slate-400">特典类目录名（不区分大小写，点击 + 点选或输入自定义目录名）</span>
                <TagListInput
                  value={csvToTags(form.renamer_special_dir_names)}
                  onChange={(tags) => patch('renamer_special_dir_names', tagsToCsv(tags))}
                  tone="amber"
                  suggestions={SPECIAL_DIR_SUGGESTIONS}
                  placeholder="点选或输入特典目录名（如 CDs / SPs / Scans）"
                  emptyText="点击 + 添加特典类目录名"
                />
              </div>

              <div className="block md:col-span-2">
                <span className="text-xs text-slate-400">
                  忽略标记文件名（勾选下方「特典目录写忽略标记」时，会把这里的每个文件名都生成为空文件，用于阻止 Emby/Jellyfin 误刮削特典目录，扫描时也会据此跳过）
                </span>
                <TagListInput
                  value={csvToTags(form.renamer_ignore_marker_files)}
                  onChange={(tags) => patch('renamer_ignore_marker_files', tagsToCsv(tags))}
                  tone="sky"
                  suggestions={IGNORE_MARKER_SUGGESTIONS}
                  placeholder="点选或输入忽略标记文件名（如 .ignore / .nomedia）"
                  emptyText="点击 + 添加忽略标记文件名"
                />
              </div>

              <div className="flex flex-wrap items-center gap-4 pt-1 text-xs text-slate-300 md:col-span-2">
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={form.renamer_scan_all_files}
                    onChange={(e) => patch('renamer_scan_all_files', e.target.checked)}
                  />
                  扫描字幕/附件等全部文件
                </label>
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={form.renamer_ignore_special_dirs}
                    onChange={(e) => patch('renamer_ignore_special_dirs', e.target.checked)}
                  />
                  识别特典目录（CDs/SPs）
                </label>
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={form.renamer_write_ignore_markers}
                    onChange={(e) => patch('renamer_write_ignore_markers', e.target.checked)}
                  />
                  特典目录写 .ignore/.nomedia
                </label>
                <label className="inline-flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={form.renamer_keep_empty_dirs}
                    onChange={(e) => patch('renamer_keep_empty_dirs', e.target.checked)}
                  />
                  移动后保留空目录
                </label>
              </div>
            </div>
          </div>

          {/* Card 2: Local NFO/Artwork Scraper */}
          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-white">入库自动本地刮削（NFO / 海报 / 剧照）</h2>
                <p className="text-xs text-slate-400">
                  入库完成后按作品已知的 Bangumi ID / TMDB ID 在目标作品目录下自动生成 Kodi/Emby/Jellyfin 兼容的 NFO 与海报剧照；TMDB API Key、语言优先级与 Bangumi Token 请在「元数据」标签页设置。
                </p>
              </div>
              <button
                type="button"
                onClick={() => setActiveTab('bangumi')}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
              >
                <Database className="h-3.5 w-3.5 text-sky-400" /> 配置 TMDB / Bangumi 元数据
              </button>
            </div>

            <div className="flex flex-wrap gap-5 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5 text-xs text-slate-200">
              <label className="inline-flex items-center gap-2 font-medium text-emerald-300">
                <input
                  type="checkbox"
                  checked={form.renamer_scraper_enabled}
                  onChange={(e) => patch('renamer_scraper_enabled', e.target.checked)}
                />
                入库后自动本地刮削（生成 NFO 与图片）
              </label>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.renamer_scraper_write_nfo}
                  onChange={(e) => patch('renamer_scraper_write_nfo', e.target.checked)}
                />
                写入 NFO（tvshow/movie/单集）
              </label>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.renamer_scraper_download_poster}
                  onChange={(e) => patch('renamer_scraper_download_poster', e.target.checked)}
                />
                主海报 (poster.jpg)
              </label>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.renamer_scraper_download_season_poster}
                  onChange={(e) =>
                    patch('renamer_scraper_download_season_poster', e.target.checked)
                  }
                />
                季海报 (seasonXX-poster.jpg)
              </label>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.renamer_scraper_download_fanart}
                  onChange={(e) => patch('renamer_scraper_download_fanart', e.target.checked)}
                />
                背景图 (fanart.jpg)
              </label>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.renamer_scraper_download_episode_thumb}
                  onChange={(e) =>
                    patch('renamer_scraper_download_episode_thumb', e.target.checked)
                  }
                />
                单集剧照 (-thumb.jpg)
              </label>
              <label className="inline-flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={form.renamer_scraper_overwrite_existing}
                  onChange={(e) => patch('renamer_scraper_overwrite_existing', e.target.checked)}
                />
                覆盖已有 NFO / 图片
              </label>
            </div>

            <div className="grid grid-cols-1 gap-3.5 text-sm sm:grid-cols-2 lg:grid-cols-4">
              <label className="block">
                <span className="text-xs text-slate-400">作品标题来源</span>
                <Select
                  value={form.renamer_scraper_source_title}
                  onChange={(e) =>
                    patch(
                      'renamer_scraper_source_title',
                      e.target.value as AppSettingsData['renamer_scraper_source_title'],
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                >
                  {SOURCE_OPTIONS_4.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">作品简介来源</span>
                <Select
                  value={form.renamer_scraper_source_overview}
                  onChange={(e) =>
                    patch(
                      'renamer_scraper_source_overview',
                      e.target.value as AppSettingsData['renamer_scraper_source_overview'],
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                >
                  {SOURCE_OPTIONS_4.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">单集标题与简介来源</span>
                <Select
                  value={form.renamer_scraper_source_episodes}
                  onChange={(e) =>
                    patch(
                      'renamer_scraper_source_episodes',
                      e.target.value as AppSettingsData['renamer_scraper_source_episodes'],
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                >
                  {SOURCE_OPTIONS_4.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">评分与投票来源</span>
                <Select
                  value={form.renamer_scraper_source_rating}
                  onChange={(e) =>
                    patch(
                      'renamer_scraper_source_rating',
                      e.target.value as AppSettingsData['renamer_scraper_source_rating'],
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                >
                  {SOURCE_OPTIONS_4.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">类型与标签来源</span>
                <Select
                  value={form.renamer_scraper_source_tags}
                  onChange={(e) =>
                    patch(
                      'renamer_scraper_source_tags',
                      e.target.value as AppSettingsData['renamer_scraper_source_tags'],
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                >
                  {SOURCE_OPTIONS_5.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">声优 / 制作人员来源</span>
                <Select
                  value={form.renamer_scraper_source_credits}
                  onChange={(e) =>
                    patch(
                      'renamer_scraper_source_credits',
                      e.target.value as AppSettingsData['renamer_scraper_source_credits'],
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                >
                  {SOURCE_OPTIONS_4.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">主海报图片来源</span>
                <Select
                  value={form.renamer_scraper_source_poster}
                  onChange={(e) =>
                    patch(
                      'renamer_scraper_source_poster',
                      e.target.value as AppSettingsData['renamer_scraper_source_poster'],
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                >
                  {SOURCE_OPTIONS_4.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">季海报图片来源</span>
                <Select
                  value={form.renamer_scraper_source_season_poster}
                  onChange={(e) =>
                    patch(
                      'renamer_scraper_source_season_poster',
                      e.target.value as AppSettingsData['renamer_scraper_source_season_poster'],
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                >
                  {SOURCE_OPTIONS_4.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </Select>
              </label>
            </div>
          </div>

          {/* Card 3: Network Drive / FUSE Throttle */}
          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-white">网盘挂载防风控限速（115 / CloudDrive2 / OpenList）</h2>
                <p className="text-xs text-slate-400">
                  对网盘挂载目录启用低 IO 目录缓存、全局串行锁与随机抖动延时，覆盖扫描、重命名、移动、写忽略标记、清理空目录、刮削写盘与洗版/删除旧文件。115 下载任务即使未开启此开关也会自动启用温和兜底限速（300/150/400ms），开启后可按下方自定义参数全局覆盖。
                </p>
              </div>
              <label className="inline-flex items-center gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-200">
                <input
                  type="checkbox"
                  checked={form.renamer_network_drive_mode}
                  onChange={(e) => applyNetworkDriveDefaults(e.target.checked)}
                />
                启用网盘模式（自动填推荐限速值）
              </label>
            </div>

            <div className="grid grid-cols-1 gap-4 text-sm sm:grid-cols-2 lg:grid-cols-4">
              <label className="block">
                <span className="text-xs text-slate-400">单文件操作间隔（ms）</span>
                <input
                  type="number"
                  min={0}
                  max={10000}
                  value={form.renamer_item_delay_ms}
                  onChange={(e) => patch('renamer_item_delay_ms', Number(e.target.value) || 0)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">扫描目录间隔（ms）</span>
                <input
                  type="number"
                  min={0}
                  max={5000}
                  value={form.renamer_scan_dir_delay_ms}
                  onChange={(e) => patch('renamer_scan_dir_delay_ms', Number(e.target.value) || 0)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">刮削写盘间隔（ms）</span>
                <input
                  type="number"
                  min={0}
                  max={10000}
                  value={form.renamer_scraper_write_delay_ms}
                  onChange={(e) =>
                    patch('renamer_scraper_write_delay_ms', Number(e.target.value) || 0)
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">刮削写盘并发上限（1~8）</span>
                <input
                  type="number"
                  min={1}
                  max={8}
                  value={form.renamer_scraper_write_concurrency}
                  onChange={(e) =>
                    patch(
                      'renamer_scraper_write_concurrency',
                      Math.max(1, Math.min(8, Number(e.target.value) || 1)),
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block sm:col-span-2 lg:col-span-4">
                <span className="text-xs text-slate-400">
                  网盘限速路径（每行一个绝对路径，如 /media/115；留空表示网盘模式开启时对全部目录生效）
                </span>
                <textarea
                  rows={2}
                  value={form.renamer_network_drive_paths}
                  onChange={(e) => patch('renamer_network_drive_paths', e.target.value)}
                  placeholder="/media/115"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white"
                />
              </label>
            </div>
          </div>
        </div>
      )}

      {/* TAB 4: Metadata (Bangumi + TMDB) */}
      {activeTab === 'bangumi' && (
        <div className="space-y-6">
          {/* Card 1: TMDB Metadata & Language */}
          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold text-white">TMDB 元数据、外网代理与作品命名语言</h2>
                <p className="text-xs text-slate-400">
                  外网全局代理同时作用于 TMDB、Bangumi API、GitHub 离线归档与资源站，不影响 115 与本地 qBittorrent。
                </p>
              </div>
              <button
                onClick={handleTestTmdb}
                className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-xs font-medium text-white hover:bg-sky-500"
              >
                <ShieldCheck className="h-4 w-4" /> 测试 TMDB 连接
              </button>
            </div>

            {tmdbStatus && (
              <div className="rounded-xl border border-sky-500/30 bg-sky-500/10 px-4 py-2 text-xs text-sky-300">
                {tmdbStatus}
              </div>
            )}

            <div className="grid grid-cols-1 gap-4 text-sm md:grid-cols-3">
              <label className="block">
                <span className="text-xs text-slate-400">TMDB API Key（可选，用于反查 TMDB 与下载剧照/背景图）</span>
                <div className="mt-1 flex gap-1.5">
                  <input
                    type={showTmdbKey ? 'text' : 'password'}
                    value={form.tmdb_api_key}
                    onChange={(e) => patch('tmdb_api_key', e.target.value)}
                    placeholder="填写 TMDB v3 API Key 或 v4 Bearer Token"
                    className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                  />
                  <button
                    type="button"
                    onClick={() => setShowTmdbKey((v) => !v)}
                    className="rounded-lg border border-slate-700 px-2.5 text-slate-400 hover:text-white"
                  >
                    {showTmdbKey ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">TMDB 语言</span>
                <input
                  value={form.tmdb_lang}
                  onChange={(e) => patch('tmdb_lang', e.target.value)}
                  placeholder="zh-CN"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">作品名语言优先级</span>
                <Select
                  value={form.name_language_order}
                  onChange={(e) =>
                    patch(
                      'name_language_order',
                      e.target.value as 'cn_tw_jp_en' | 'cn_jp_tw_en' | 'cn_tw_en_jp',
                    )
                  }
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="cn_tw_jp_en">简体 → 繁体 → 日文原名 → 英文（推荐）</option>
                  <option value="cn_jp_tw_en">简体 → 日文原名 → 繁体 → 英文</option>
                  <option value="cn_tw_en_jp">简体 → 繁体 → 英文 → 日文原名</option>
                </Select>
              </label>

              <label className="block md:col-span-3">
                <span className="text-xs text-slate-400">
                  外网全局代理（支持 http:// 与 socks5://，留空则直连并兼容容器 HTTP_PROXY；Docker 中请填宿主机/NAS 局域网 IP 而非 127.0.0.1）
                </span>
                <input
                  value={form.indexer_proxy}
                  onChange={(e) => patch('indexer_proxy', e.target.value)}
                  placeholder="例如 http://192.168.1.2:7890 或 socks5://192.168.1.2:7891"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
                />
              </label>
            </div>
          </div>

          {/* Card 2: Bangumi Archive & API */}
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
              <span className="text-xs text-slate-400">后台封面慢爬请求间隔（秒，最小 0.8s，建议 ≥ 1.0 防限流）</span>
              <input
                type="number"
                step="0.1"
                min={0.8}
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
              <span className="text-xs text-slate-400">请求 User-Agent（默认按实例随机生成，留空保存可重新生成）</span>
              <input
                value={form.bgm_user_agent}
                onChange={(e) => patch('bgm_user_agent', e.target.value)}
                placeholder="留空保存将自动生成独立的随机实例标识"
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
                  外网全局代理（与「元数据」页同步；作用于资源站 / TMDB / Bangumi / GitHub 归档，不影响 115 与本地 qB）
                </span>
                <input
                  value={form.indexer_proxy}
                  onChange={(e) => patch('indexer_proxy', e.target.value)}
                  placeholder="支持 http:// 与 socks5://，如 http://192.168.1.2:7890"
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
              <Select
                value={newIdxType}
                onChange={(e) => setNewIdxType(e.target.value as 'rss' | 'mikan' | 'dmhy' | 'nyaa')}
                className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
              >
                <option value="rss">通用 RSS / Torznab</option>
                <option value="mikan">Mikan 镜像</option>
                <option value="dmhy">DMHY 镜像</option>
                <option value="nyaa">Nyaa 镜像</option>
              </Select>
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
