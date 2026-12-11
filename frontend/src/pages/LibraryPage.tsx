import { useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowLeft,
  Building2,
  Calendar,
  Check,
  CheckCircle2,
  CheckSquare,
  Clock,
  CloudDownload,
  Film,
  Filter,
  Globe,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Sparkles,
  Square,
  Star,
  Tag,
  Trash2,
  Tv,
  X,
} from 'lucide-react'
import { api, formatBytes, type ReleaseItem, type SeriesItem } from '../api'
import { AutoSubscribePanel } from '../components/AutoSubscribePanel'

const SEASONS = [
  { id: '', label: '全部季度' },
  { id: 'winter', label: '1月冬' },
  { id: 'spring', label: '4月春' },
  { id: 'summer', label: '7月夏' },
  { id: 'fall', label: '10月秋' },
]

const SEASON_MONTHS: Record<string, string[]> = {
  winter: ['01', '02', '03'],
  spring: ['04', '05', '06'],
  summer: ['07', '08', '09'],
  fall: ['10', '11', '12'],
}

const WEEKDAYS = [
  { id: 0, label: '全部星期' },
  { id: 1, label: '周一' },
  { id: 2, label: '周二' },
  { id: 3, label: '周三' },
  { id: 4, label: '周四' },
  { id: 5, label: '周五' },
  { id: 6, label: '周六' },
  { id: 7, label: '周日' },
]

const REGIONS = ['', '日本', '中国', '欧美', '韩国', '其他']
const PLATFORMS = ['', 'TV', '剧场版', 'OVA', 'WEB']

function matchesYearFilter(airDate: string, yearFilter: string): boolean {
  if (!yearFilter) return true
  const y = (airDate || '').slice(0, 4)
  if (!/^\d{4}$/.test(y)) return false
  const yn = Number(y)
  if (/^\d{4}$/.test(yearFilter)) return y === yearFilter
  if (yearFilter === '2020s') return yn >= 2020 && yn < 2030
  if (yearFilter === '2010s') return yn >= 2010 && yn < 2020
  if (yearFilter === '2000s') return yn >= 2000 && yn < 2010
  if (yearFilter === 'classic') return yn < 2000
  return true
}

function getCompletionRatio(item: SeriesItem): number {
  const stats = item.episode_stats
  if (!stats || !stats.total) return 0
  return stats.available / stats.total
}

export function LibraryPage({ onOpenDiscover }: { onOpenDiscover: () => void }) {
  const qc = useQueryClient()
  const [libTab, setLibTab] = useState<'series' | 'auto'>('series')
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [searchKeyword, setSearchKeyword] = useState('')
  const [releases, setReleases] = useState<ReleaseItem[] | null>(null)
  const [searchError, setSearchError] = useState('')
  const [searching, setSearching] = useState(false)
  const [grabMsg, setGrabMsg] = useState('')
  const [editingSeries, setEditingSeries] = useState(false)
  const [editDownloader, setEditDownloader] = useState<'p115' | 'qbittorrent'>('p115')
  const [editTmdb, setEditTmdb] = useState('')
  const [editSeason, setEditSeason] = useState('1')
  const [editTargetDir, setEditTargetDir] = useState('')
  const [editMikanId, setEditMikanId] = useState('')
  const [editKeywords, setEditKeywords] = useState('')
  const [editSubgroups, setEditSubgroups] = useState('')
  const [editExclude, setEditExclude] = useState('')

  // Library filter & sort state (mirrors DiscoverPage)
  const [libQ, setLibQ] = useState('')
  const [libSort, setLibSort] = useState('updated_desc')
  const [showFilters, setShowFilters] = useState(true)
  const [filterMonitored, setFilterMonitored] = useState<'all' | 'monitored' | 'paused'>('all')
  const [filterProgress, setFilterProgress] = useState<'all' | 'incomplete' | 'complete' | 'none'>('all')
  const [filterDownloader, setFilterDownloader] = useState<'' | 'p115' | 'qbittorrent'>('')
  const [filterPresetId, setFilterPresetId] = useState<string>('')
  const [filterYear, setFilterYear] = useState('')
  const [filterSeason, setFilterSeason] = useState('')
  const [filterWeekday, setFilterWeekday] = useState<number>(0)
  const [filterRegion, setFilterRegion] = useState('')
  const [filterPlatform, setFilterPlatform] = useState('')
  const [filterMinScore, setFilterMinScore] = useState<number>(0)
  const [filterStudio, setFilterStudio] = useState('')
  const [filterTag, setFilterTag] = useState('')

  // Batch delete state
  const [batchDeleteMode, setBatchDeleteMode] = useState(false)
  const [selectedSeriesIds, setSelectedSeriesIds] = useState<Set<number>>(() => new Set())
  const [deleteModalOpen, setDeleteModalOpen] = useState(false)
  const [deleteFilesChoice, setDeleteFilesChoice] = useState(false)
  const [deleteErr, setDeleteErr] = useState('')
  const [libNotice, setLibNotice] = useState('')

  const seriesQuery = useQuery({
    queryKey: ['series'],
    queryFn: api.listSeries,
  })

  const presetsQuery = useQuery({
    queryKey: ['presets'],
    queryFn: api.listPresets,
  })

  const detailQuery = useQuery({
    queryKey: ['series-detail', selectedId],
    queryFn: () => api.getSeriesDetail(selectedId!),
    enabled: selectedId !== null,
  })

  const deleteMut = useMutation({
    mutationFn: api.deleteSeries,
    onSuccess: () => {
      setSelectedId(null)
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['catalog-browse'] })
    },
  })

  const batchDeleteMut = useMutation({
    mutationFn: api.batchDeleteSeries,
    onSuccess: (res) => {
      setDeleteModalOpen(false)
      setBatchDeleteMode(false)
      setSelectedSeriesIds(new Set())
      setDeleteErr('')
      const parts = [`已删除 ${res.deleted_count} 部动漫库条目`]
      if (res.delete_files) {
        parts.push(`同时删除 ${res.deleted_files_count} 个文件`)
        if (res.deleted_dirs_count > 0) parts.push(`清理 ${res.deleted_dirs_count} 个空目录`)
        if (res.file_errors.length > 0) parts.push(`${res.file_errors.length} 个文件删除失败`)
      }
      setLibNotice(parts.join('，'))
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['catalog-browse'] })
    },
    onError: (e) => {
      setDeleteErr(`删除失败: ${e instanceof Error ? e.message : String(e)}`)
    },
  })

  const toggleMonitorMut = useMutation({
    mutationFn: ({ id, monitored }: { id: number; monitored: boolean }) =>
      api.updateSeries(id, { monitored }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
    },
  })

  const updateSeriesMut = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Record<string, unknown> }) =>
      api.updateSeries(id, body),
    onSuccess: () => {
      setEditingSeries(false)
      setGrabMsg('番剧单独配置已保存')
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
    },
  })

  function openSeriesEditor(s: SeriesItem) {
    setEditDownloader(s.downloader_type === 'qbittorrent' ? 'qbittorrent' : 'p115')
    setEditTmdb(s.tmdb_id ? String(s.tmdb_id) : '')
    setEditSeason(String(s.season))
    setEditTargetDir(s.target_dir || '')
    setEditMikanId(s.mikan_bangumi_id || '')
    setEditKeywords((s.search_keywords || []).join(', '))
    const rules = (s.filter_rules || {}) as Record<string, string[]>
    setEditSubgroups((rules.preferred_subgroups || []).join(', '))
    setEditExclude((rules.exclude_keywords || []).join(', '))
    setEditingSeries(true)
  }

  async function handleSearchReleases(seriesId: number) {
    setSearching(true)
    setSearchError('')
    setGrabMsg('')
    try {
      const res = await api.searchSeriesReleases(seriesId, 'mikan,dmhy,nyaa', searchKeyword)
      setReleases(res.items)
      if (Object.keys(res.errors).length > 0) {
        setSearchError(`部分渠道异常: ${Object.entries(res.errors).map(([k, v]) => `${k}(${v})`).join(', ')}`)
      }
    } catch (e) {
      setSearchError(e instanceof Error ? e.message : String(e))
    } finally {
      setSearching(false)
    }
  }

  async function handleGrab(series: SeriesItem, item: ReleaseItem) {
    const dlLabel = series.downloader_type === 'qbittorrent' ? 'qBittorrent' : '115 离线'
    setGrabMsg(`正在提交到 ${dlLabel} 下载...`)
    try {
      const task = await api.grabRelease({
        series_id: series.id,
        title: item.title,
        guid: item.guid,
        indexer_name: item.indexer_name,
        download_url: item.download_url,
        magnet_url: item.magnet_url,
        torrent_url: item.torrent_url,
        info_hash: item.info_hash,
        size_bytes: item.size_bytes,
      })
      setGrabMsg(`已推送 ${dlLabel} 任务: ${task.id} (${task.status})`)
      qc.invalidateQueries({ queryKey: ['tasks'] })
    } catch (e) {
      setGrabMsg(`推送失败: ${e instanceof Error ? e.message : String(e)}`)
    }
  }

  const list = seriesQuery.data || []

  // Dynamic library facets built from subscribed series
  const libraryFacets = useMemo(() => {
    const yearMap = new Map<string, number>()
    const studioMap = new Map<string, number>()
    const tagMap = new Map<string, number>()

    for (const s of list) {
      const y = (s.air_date || '').slice(0, 4)
      if (/^\d{4}$/.test(y)) {
        yearMap.set(y, (yearMap.get(y) || 0) + 1)
      }
      if (s.studio) {
        studioMap.set(s.studio, (studioMap.get(s.studio) || 0) + 1)
      }
      for (const t of s.tags || []) {
        if (t) tagMap.set(t, (tagMap.get(t) || 0) + 1)
      }
    }

    const years = Array.from(yearMap.entries())
      .sort((a, b) => b[0].localeCompare(a[0]))
      .map(([name, count]) => ({ name, count }))
    const studios = Array.from(studioMap.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([name, count]) => ({ name, count }))
    const tags = Array.from(tagMap.entries())
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, 24)
      .map(([name, count]) => ({ name, count }))

    return { years, studios, tags }
  }, [list])

  const filteredList = useMemo(() => {
    const qLower = libQ.trim().toLowerCase()
    const studioLower = filterStudio.trim().toLowerCase()
    const tagTrim = filterTag.trim()

    const matched = list.filter((item) => {
      if (qLower) {
        const hay = [
          item.title,
          item.original_title,
          item.studio || '',
          String(item.bangumi_id),
          ...(item.search_keywords || []),
        ]
          .join(' ')
          .toLowerCase()
        if (!hay.includes(qLower)) return false
      }
      if (filterMonitored === 'monitored' && !item.monitored) return false
      if (filterMonitored === 'paused' && item.monitored) return false

      if (filterProgress !== 'all') {
        const stats = item.episode_stats || { total: 0, available: 0, grabbed: 0, missing: 0 }
        if (filterProgress === 'complete' && !(stats.total > 0 && stats.available >= stats.total)) {
          return false
        }
        if (filterProgress === 'incomplete' && stats.total > 0 && stats.available >= stats.total) {
          return false
        }
        if (filterProgress === 'none' && stats.available > 0) {
          return false
        }
      }

      if (filterDownloader && (item.downloader_type || 'p115') !== filterDownloader) return false
      if (filterPresetId && String(item.preset_id ?? '') !== filterPresetId) return false
      if (!matchesYearFilter(item.air_date || '', filterYear)) return false

      if (filterSeason) {
        const mm = (item.air_date || '').slice(5, 7)
        const allowed = SEASON_MONTHS[filterSeason] || []
        if (!allowed.includes(mm)) return false
      }

      if (filterWeekday && item.air_weekday !== filterWeekday) return false

      if (filterRegion) {
        if (filterRegion === '其他') {
          if (item.region && item.region !== '其他') return false
        } else if (item.region !== filterRegion) {
          return false
        }
      }

      if (filterPlatform && item.platform !== filterPlatform) return false
      if (filterMinScore > 0 && (item.score || 0) < filterMinScore) return false
      if (studioLower && !(item.studio || '').toLowerCase().includes(studioLower)) return false
      if (tagTrim && !(item.tags || []).some((t) => t === tagTrim || t.includes(tagTrim))) {
        return false
      }
      return true
    })

    const sorted = [...matched]
    if (libSort === 'air_date_desc') {
      sorted.sort(
        (a, b) => (b.air_date || '').localeCompare(a.air_date || '') || (b.score || 0) - (a.score || 0),
      )
    } else if (libSort === 'score_desc') {
      sorted.sort((a, b) => (b.score || 0) - (a.score || 0) || b.id - a.id)
    } else if (libSort === 'progress_desc') {
      sorted.sort((a, b) => getCompletionRatio(b) - getCompletionRatio(a) || b.id - a.id)
    } else if (libSort === 'title_asc') {
      sorted.sort((a, b) => a.title.localeCompare(b.title, 'zh-Hans-CN'))
    } else {
      // updated_desc (API default order)
      sorted.sort((a, b) => (b.updated_at || '').localeCompare(a.updated_at || '') || b.id - a.id)
    }
    return sorted
  }, [
    list,
    libQ,
    libSort,
    filterMonitored,
    filterProgress,
    filterDownloader,
    filterPresetId,
    filterYear,
    filterSeason,
    filterWeekday,
    filterRegion,
    filterPlatform,
    filterMinScore,
    filterStudio,
    filterTag,
  ])

  function resetLibraryFilters() {
    setLibQ('')
    setFilterMonitored('all')
    setFilterProgress('all')
    setFilterDownloader('')
    setFilterPresetId('')
    setFilterYear('')
    setFilterSeason('')
    setFilterWeekday(0)
    setFilterRegion('')
    setFilterPlatform('')
    setFilterMinScore(0)
    setFilterStudio('')
    setFilterTag('')
    setLibSort('updated_desc')
  }

  function enterBatchDeleteMode() {
    setBatchDeleteMode(true)
    setSelectedSeriesIds(new Set())
    setDeleteErr('')
  }

  function exitBatchDeleteMode() {
    setBatchDeleteMode(false)
    setSelectedSeriesIds(new Set())
    setDeleteModalOpen(false)
    setDeleteErr('')
  }

  function toggleSelectSeries(seriesId: number) {
    setSelectedSeriesIds((prev) => {
      const next = new Set(prev)
      if (next.has(seriesId)) next.delete(seriesId)
      else next.add(seriesId)
      return next
    })
  }

  function handleSelectAllFilteredSeries() {
    const ids = filteredList.map((s) => s.id)
    if (ids.length === 0) return
    const allSelected = ids.every((id) => selectedSeriesIds.has(id))
    setSelectedSeriesIds((prev) => {
      const next = new Set(prev)
      if (allSelected) {
        ids.forEach((id) => next.delete(id))
      } else {
        ids.forEach((id) => next.add(id))
      }
      return next
    })
  }

  function openBatchDeleteModal() {
    if (selectedSeriesIds.size === 0) return
    setDeleteFilesChoice(false)
    setDeleteErr('')
    setDeleteModalOpen(true)
  }

  const selectedSeriesItems = useMemo(
    () => list.filter((s) => selectedSeriesIds.has(s.id)),
    [list, selectedSeriesIds],
  )
  const selectedIngestedCount = useMemo(
    () => selectedSeriesItems.reduce((acc, s) => acc + (s.episode_stats?.available || 0), 0),
    [selectedSeriesItems],
  )

  const presetNameMap = new Map((presetsQuery.data || []).map((p) => [String(p.id), p.name]))
  const activeFilterChips: Array<{ label: string; clear: () => void }> = []
  if (libQ.trim()) activeFilterChips.push({ label: `关键词: ${libQ.trim()}`, clear: () => setLibQ('') })
  if (filterMonitored !== 'all') {
    activeFilterChips.push({
      label: `状态: ${filterMonitored === 'monitored' ? '追更中' : '已暂停'}`,
      clear: () => setFilterMonitored('all'),
    })
  }
  if (filterProgress !== 'all') {
    const pLabels = { incomplete: '未完成', complete: '已完结入库', none: '尚未入库' }
    activeFilterChips.push({
      label: `进度: ${pLabels[filterProgress]}`,
      clear: () => setFilterProgress('all'),
    })
  }
  if (filterDownloader) {
    activeFilterChips.push({
      label: `下载器: ${filterDownloader === 'qbittorrent' ? 'qBittorrent' : '115 云端'}`,
      clear: () => setFilterDownloader(''),
    })
  }
  if (filterPresetId) {
    activeFilterChips.push({
      label: `预设: ${presetNameMap.get(filterPresetId) || `#${filterPresetId}`}`,
      clear: () => setFilterPresetId(''),
    })
  }
  if (filterYear) activeFilterChips.push({ label: `年份: ${filterYear}`, clear: () => setFilterYear('') })
  if (filterSeason) {
    activeFilterChips.push({
      label: `季度: ${SEASONS.find((s) => s.id === filterSeason)?.label}`,
      clear: () => setFilterSeason(''),
    })
  }
  if (filterWeekday) {
    activeFilterChips.push({
      label: `星期: ${WEEKDAYS.find((w) => w.id === filterWeekday)?.label}`,
      clear: () => setFilterWeekday(0),
    })
  }
  if (filterRegion) activeFilterChips.push({ label: `地区: ${filterRegion}`, clear: () => setFilterRegion('') })
  if (filterPlatform) activeFilterChips.push({ label: `形式: ${filterPlatform}`, clear: () => setFilterPlatform('') })
  if (filterMinScore > 0) {
    activeFilterChips.push({ label: `评分 ≥ ${filterMinScore}`, clear: () => setFilterMinScore(0) })
  }
  if (filterStudio.trim()) {
    activeFilterChips.push({ label: `制作公司: ${filterStudio.trim()}`, clear: () => setFilterStudio('') })
  }
  if (filterTag.trim()) {
    activeFilterChips.push({ label: `标签: ${filterTag.trim()}`, clear: () => setFilterTag('') })
  }

  if (selectedId !== null && detailQuery.data) {
    const { series, episodes } = detailQuery.data
    const stats = series.episode_stats || { total: 0, available: 0, grabbed: 0, missing: 0 }
    return (
      <div className="space-y-6">
        <button
          onClick={() => {
            setSelectedId(null)
            setReleases(null)
            setGrabMsg('')
          }}
          className="inline-flex items-center gap-2 text-sm text-slate-400 hover:text-white"
        >
          <ArrowLeft className="h-4 w-4" /> 返回番剧库
        </button>

        <div className="flex flex-col gap-6 rounded-2xl border border-slate-800 bg-slate-900/60 p-6 md:flex-row">
          <div className="h-56 w-40 shrink-0 overflow-hidden rounded-xl bg-slate-800">
            {series.cover_url ? (
              <img src={series.cover_url} alt={series.title} className="h-full w-full object-cover" />
            ) : (
              <div className="flex h-full items-center justify-center text-slate-600">
                <Tv className="h-10 w-10" />
              </div>
            )}
          </div>
          <div className="flex-1 space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="text-2xl font-bold text-white">{series.title}</h2>
                {series.original_title && series.original_title !== series.title && (
                  <p className="text-sm text-slate-400">{series.original_title}</p>
                )}
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => openSeriesEditor(series)}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-800"
                >
                  <SlidersHorizontal className="h-3.5 w-3.5" /> 番剧设置
                </button>
                <button
                  onClick={() =>
                    toggleMonitorMut.mutate({ id: series.id, monitored: !series.monitored })
                  }
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                    series.monitored
                      ? 'bg-emerald-500/20 text-emerald-300 ring-1 ring-emerald-500/40'
                      : 'bg-slate-800 text-slate-400'
                  }`}
                >
                  {series.monitored ? '追更中 (Monitored)' : '已暂停追更'}
                </button>
                <button
                  onClick={() => {
                    if (confirm(`确定取消订阅「${series.title}」吗？`)) deleteMut.mutate(series.id)
                  }}
                  className="rounded-lg bg-rose-500/15 p-2 text-rose-400 hover:bg-rose-500/25"
                  title="取消订阅"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            </div>

            <div className="flex flex-wrap gap-2 text-xs">
              <span className="rounded-md bg-indigo-500/15 px-2.5 py-1 text-indigo-300">
                BGM #{series.bangumi_id}
              </span>
              {series.tmdb_id && (
                <span className="rounded-md bg-sky-500/15 px-2.5 py-1 text-sky-300">
                  TMDB #{series.tmdb_id}
                </span>
              )}
              <span className="rounded-md bg-slate-800 px-2.5 py-1 text-slate-300">
                Season {series.season}
              </span>
              <span
                className={`rounded-md px-2.5 py-1 font-medium ${
                  series.downloader_type === 'qbittorrent'
                    ? 'bg-sky-500/20 text-sky-300'
                    : 'bg-emerald-500/20 text-emerald-300'
                }`}
              >
                {series.downloader_type === 'qbittorrent' ? 'qBittorrent (BT)' : '115 云端'}
              </span>
              <span className="rounded-md bg-slate-800 px-2.5 py-1 text-slate-300">
                已入库 {stats.available} / {stats.total} 集
              </span>
              <span className="rounded-md bg-slate-800 px-2.5 py-1 text-slate-400">
                目标库: {series.target_dir || '默认'}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-2">
              <input
                value={searchKeyword}
                onChange={(e) => setSearchKeyword(e.target.value)}
                placeholder={`搜索关键词（留空默认：${series.search_keywords[0] || series.title}）`}
                className="w-72 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
              />
              <button
                onClick={() => handleSearchReleases(series.id)}
                disabled={searching}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                <Search className="h-4 w-4" />
                {searching ? '三站检索中...' : '全站搜资源 (Mikan/DMHY/Nyaa)'}
              </button>
            </div>

            {searchError && <p className="text-xs text-amber-400">{searchError}</p>}
            {grabMsg && <p className="text-xs text-emerald-400">{grabMsg}</p>}
          </div>
        </div>

        {editingSeries && (
          <div className="space-y-4 rounded-2xl border border-indigo-500/40 bg-slate-900/80 p-5">
            <h3 className="text-sm font-semibold text-white">编辑番剧独立配置</h3>
            <div className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-2 lg:grid-cols-3">
              <label className="block">
                <span className="text-xs text-slate-400">下载途径</span>
                <select
                  value={editDownloader}
                  onChange={(e) => setEditDownloader(e.target.value as 'p115' | 'qbittorrent')}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                >
                  <option value="p115">115 网盘云端离线</option>
                  <option value="qbittorrent">qBittorrent (BT)</option>
                </select>
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">TMDB ID</span>
                <input
                  value={editTmdb}
                  onChange={(e) => setEditTmdb(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">季号 (Season)</span>
                <input
                  type="number"
                  min={0}
                  value={editSeason}
                  onChange={(e) => setEditSeason(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">目标媒体库目录</span>
                <input
                  value={editTargetDir}
                  onChange={(e) => setEditTargetDir(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">Mikan 专属 Bangumi ID（可选）</span>
                <input
                  value={editMikanId}
                  onChange={(e) => setEditMikanId(e.target.value)}
                  placeholder="例如 3228"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">搜索关键词（逗号分隔）</span>
                <input
                  value={editKeywords}
                  onChange={(e) => setEditKeywords(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block">
                <span className="text-xs text-slate-400">偏好字幕组（逗号分隔）</span>
                <input
                  value={editSubgroups}
                  onChange={(e) => setEditSubgroups(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <label className="block sm:col-span-2 lg:col-span-3">
                <span className="text-xs text-slate-400">排除关键词（逗号分隔）</span>
                <input
                  value={editExclude}
                  onChange={(e) => setEditExclude(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setEditingSeries(false)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300"
              >
                取消
              </button>
              <button
                onClick={() =>
                  updateSeriesMut.mutate({
                    id: series.id,
                    body: {
                      downloader_type: editDownloader,
                      transfer_mode: editDownloader === 'qbittorrent' ? 'hardlink' : 'move',
                      tmdb_id: editTmdb.trim() ? Number(editTmdb.trim()) : null,
                      season: Number(editSeason) || 1,
                      target_dir: editTargetDir.trim(),
                      mikan_bangumi_id: editMikanId.trim(),
                      search_keywords: editKeywords
                        .split(',')
                        .map((s) => s.trim())
                        .filter(Boolean),
                      filter_rules: {
                        ...(series.filter_rules || {}),
                        preferred_subgroups: editSubgroups
                          .split(',')
                          .map((s) => s.trim())
                          .filter(Boolean),
                        exclude_keywords: editExclude
                          .split(',')
                          .map((s) => s.trim())
                          .filter(Boolean),
                      },
                    },
                  })
                }
                className="rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-500"
              >
                保存番剧配置
              </button>
            </div>
          </div>
        )}

        {releases !== null && (
          <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
            <h3 className="mb-3 text-sm font-semibold text-slate-200">
              候选资源（共 {releases.length} 条，按规则评分排序）
            </h3>
            <div className="space-y-2">
              {releases.map((item) => (
                <div
                  key={item.guid}
                  className="flex flex-col justify-between gap-3 rounded-xl border border-slate-800 bg-slate-950/70 p-3 sm:flex-row sm:items-center"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <p className="truncate text-sm font-medium text-slate-100">{item.title}</p>
                    <div className="flex flex-wrap items-center gap-1.5 text-xs">
                      <span className="rounded bg-slate-800 px-2 py-0.5 uppercase text-slate-300">
                        {item.indexer_name}
                      </span>
                      {item.parsed.subgroup && (
                        <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-indigo-300">
                          {item.parsed.subgroup}
                        </span>
                      )}
                      {item.parsed.resolution && (
                        <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-emerald-300">
                          {item.parsed.resolution}
                        </span>
                      )}
                      {item.parsed.episode !== null && (
                        <span className="rounded bg-amber-500/20 px-2 py-0.5 text-amber-300">
                          EP {item.parsed.episode}
                        </span>
                      )}
                      {item.parsed.is_batch && (
                        <span className="rounded bg-fuchsia-500/20 px-2 py-0.5 text-fuchsia-300">
                          合集
                        </span>
                      )}
                      <span className="text-slate-400">{formatBytes(item.size_bytes)}</span>
                      <span className="text-slate-500">评分 {item.score}</span>
                    </div>
                  </div>
                  <button
                    onClick={() => handleGrab(series, item)}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
                  >
                    <CloudDownload className="h-3.5 w-3.5" />
                    {series.downloader_type === 'qbittorrent' ? '推送 qB' : '推送 115'}
                  </button>
                </div>
              ))}
              {releases.length === 0 && (
                <p className="py-4 text-center text-sm text-slate-500">未搜到匹配资源</p>
              )}
            </div>
          </div>
        )}

        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-5">
          <h3 className="mb-3 text-sm font-semibold text-slate-200">
            分集入库状态（仅以 Anime Renamer 最终重命名落盘结果为准）
          </h3>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {episodes.map((ep) => (
              <div
                key={ep.id}
                className="flex items-center justify-between rounded-xl border border-slate-800/80 bg-slate-950/60 px-3.5 py-2.5 text-sm"
              >
                <div className="min-w-0 pr-3">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xs text-indigo-400">
                      S{String(ep.season).padStart(2, '0')}E{String(ep.ep_number).padStart(2, '0')}
                    </span>
                    <span className="truncate text-slate-200">{ep.title || `第 ${ep.ep_number} 话`}</span>
                  </div>
                  {ep.file_path && (
                    <p className="mt-0.5 truncate text-xs text-slate-500">{ep.file_path}</p>
                  )}
                </div>
                {ep.status === 'available' ? (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs text-emerald-300">
                    <CheckCircle2 className="h-3.5 w-3.5" /> 已入库
                  </span>
                ) : ep.status === 'grabbed' ? (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs text-amber-300">
                    <Clock className="h-3.5 w-3.5" /> 已推送
                  </span>
                ) : (
                  <span className="shrink-0 rounded-full bg-slate-800 px-2.5 py-0.5 text-xs text-slate-400">
                    缺失
                  </span>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-4">
          <div>
            <h1 className="text-2xl font-bold text-white">我的动漫库</h1>
            <p className="text-sm text-slate-400">
              共订阅 {list.length} 部作品
              {libTab === 'series' && activeFilterChips.length > 0
                ? ` · 当前筛选命中 ${filteredList.length} 部`
                : ''}
            </p>
          </div>
          <div className="flex rounded-xl border border-slate-800 bg-slate-900/80 p-1 text-xs font-medium">
            <button
              onClick={() => setLibTab('series')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 transition ${
                libTab === 'series'
                  ? 'bg-indigo-600 text-white'
                  : 'text-slate-400 hover:text-slate-100'
              }`}
            >
              <Film className="h-3.5 w-3.5" /> 已订阅番剧 ({list.length})
            </button>
            <button
              onClick={() => setLibTab('auto')}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 transition ${
                libTab === 'auto'
                  ? 'bg-indigo-600 text-white'
                  : 'text-slate-400 hover:text-slate-100'
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" /> 自动订阅规则
            </button>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {libTab === 'series' && list.length > 0 && (
            !batchDeleteMode ? (
              <button
                onClick={enterBatchDeleteMode}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3.5 py-2 text-xs font-medium text-rose-300 hover:bg-rose-500/20"
              >
                <Trash2 className="h-3.5 w-3.5" /> 批量删除
              </button>
            ) : (
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  onClick={handleSelectAllFilteredSeries}
                  className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/50 bg-indigo-500/15 px-3 py-2 text-xs font-medium text-indigo-200 hover:bg-indigo-500/25"
                >
                  <CheckSquare className="h-3.5 w-3.5" /> 全选
                </button>
                <button
                  onClick={openBatchDeleteModal}
                  disabled={selectedSeriesIds.size === 0 || batchDeleteMut.isPending}
                  className="inline-flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-2 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-40"
                >
                  <Trash2 className="h-3.5 w-3.5" /> 删除
                  {selectedSeriesIds.size > 0 ? ` (${selectedSeriesIds.size})` : ''}
                </button>
                <button
                  onClick={exitBatchDeleteMode}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800 hover:text-white"
                >
                  取消
                </button>
              </div>
            )
          )}
          <button
            onClick={onOpenDiscover}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
          >
            + 添加番剧
          </button>
        </div>
      </div>

      {libNotice && (
        <div className="flex items-center justify-between rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-4 py-2 text-sm text-indigo-200">
          <span>{libNotice}</span>
          <button onClick={() => setLibNotice('')} className="text-indigo-300 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {libTab === 'auto' ? (
        <AutoSubscribePanel />
      ) : list.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 py-20 text-center">
          <Film className="mb-3 h-10 w-10 text-slate-600" />
          <p className="text-slate-300">动漫库还是空的</p>
          <p className="mt-1 text-sm text-slate-500">去「发现 / Bangumi 搜索」添加你要追的番剧</p>
          <button
            onClick={onOpenDiscover}
            className="mt-4 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
          >
            浏览 Bangumi 目录
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          {/* Library Search + Sort + Multi-Dimensional Filters */}
          <div className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
            <div className="flex flex-col gap-2 sm:flex-row">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
                <input
                  value={libQ}
                  onChange={(e) => setLibQ(e.target.value)}
                  placeholder="搜索库内中文名、原名、制作公司、关键词或 Bangumi ID..."
                  className="w-full rounded-xl border border-slate-700 bg-slate-950 py-2 pl-9 pr-3 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
                />
              </div>

              <div className="flex items-center gap-2">
                <select
                  value={libSort}
                  onChange={(e) => setLibSort(e.target.value)}
                  className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200"
                >
                  <option value="updated_desc">排序：最近更新</option>
                  <option value="air_date_desc">排序：最新放送</option>
                  <option value="score_desc">排序：评分最高</option>
                  <option value="progress_desc">排序：入库进度</option>
                  <option value="title_asc">排序：标题 A-Z</option>
                </select>

                <button
                  onClick={() => setShowFilters((v) => !v)}
                  className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-medium ${
                    showFilters
                      ? 'border-indigo-500/50 bg-indigo-500/15 text-indigo-300'
                      : 'border-slate-700 bg-slate-950 text-slate-300'
                  }`}
                >
                  <Filter className="h-3.5 w-3.5" /> 筛选
                  {activeFilterChips.length > 0 && (
                    <span className="rounded-full bg-indigo-600 px-1.5 py-0.2 text-[10px] text-white">
                      {activeFilterChips.length}
                    </span>
                  )}
                </button>
              </div>
            </div>

            {showFilters && (
              <div className="space-y-3 border-t border-slate-800/80 pt-3 text-xs">
                {/* Row 1: Library Status & Downloader & Preset */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex w-16 shrink-0 items-center gap-1 text-slate-400">
                    <SlidersHorizontal className="h-3.5 w-3.5" /> 追更状态
                  </span>
                  <div className="flex flex-wrap gap-1">
                    {(
                      [
                        { id: 'all', label: '全部状态' },
                        { id: 'monitored', label: '追更中' },
                        { id: 'paused', label: '已暂停' },
                      ] as const
                    ).map((st) => (
                      <button
                        key={st.id}
                        onClick={() => setFilterMonitored(st.id)}
                        className={`rounded-lg px-2.5 py-1 ${
                          filterMonitored === st.id
                            ? 'bg-emerald-600 text-white'
                            : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                        }`}
                      >
                        {st.label}
                      </button>
                    ))}
                  </div>

                  <span className="text-slate-700">|</span>

                  <div className="flex flex-wrap gap-1">
                    {(
                      [
                        { id: 'all', label: '全部进度' },
                        { id: 'incomplete', label: '未完成' },
                        { id: 'complete', label: '已完结入库' },
                        { id: 'none', label: '尚未入库' },
                      ] as const
                    ).map((pg) => (
                      <button
                        key={pg.id}
                        onClick={() => setFilterProgress(pg.id)}
                        className={`rounded-lg px-2.5 py-1 ${
                          filterProgress === pg.id
                            ? 'bg-indigo-600 text-white'
                            : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                        }`}
                      >
                        {pg.label}
                      </button>
                    ))}
                  </div>

                  <span className="text-slate-700">|</span>

                  <div className="flex flex-wrap gap-1">
                    {(
                      [
                        { id: '', label: '全部下载器' },
                        { id: 'p115', label: '115 云端' },
                        { id: 'qbittorrent', label: 'qBittorrent' },
                      ] as const
                    ).map((dl) => (
                      <button
                        key={dl.id || 'all-dl'}
                        onClick={() => setFilterDownloader(dl.id)}
                        className={`rounded-lg px-2.5 py-1 ${
                          filterDownloader === dl.id
                            ? 'bg-sky-600 text-white'
                            : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                        }`}
                      >
                        {dl.label}
                      </button>
                    ))}
                  </div>

                  {(presetsQuery.data || []).length > 0 && (
                    <select
                      value={filterPresetId}
                      onChange={(e) => setFilterPresetId(e.target.value)}
                      className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
                    >
                      <option value="">全部预设</option>
                      {(presetsQuery.data || []).map((p) => (
                        <option key={p.id} value={String(p.id)}>
                          {p.name}
                        </option>
                      ))}
                    </select>
                  )}
                </div>

                {/* Row 2: Broadcast Time */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex w-16 shrink-0 items-center gap-1 text-slate-400">
                    <Calendar className="h-3.5 w-3.5" /> 放送时间
                  </span>
                  <select
                    value={filterYear}
                    onChange={(e) => setFilterYear(e.target.value)}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
                  >
                    <option value="">全部年份</option>
                    <option value="2020s">2020 年代</option>
                    <option value="2010s">2010 年代</option>
                    <option value="2000s">2000 年代</option>
                    <option value="classic">2000 年以前</option>
                    {libraryFacets.years.map((y) => (
                      <option key={y.name} value={y.name}>
                        {y.name} 年 ({y.count})
                      </option>
                    ))}
                  </select>

                  <div className="flex flex-wrap gap-1">
                    {SEASONS.map((s) => (
                      <button
                        key={s.id || 'all-s'}
                        onClick={() => setFilterSeason(s.id)}
                        className={`rounded-lg px-2.5 py-1 ${
                          filterSeason === s.id
                            ? 'bg-indigo-600 text-white'
                            : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                        }`}
                      >
                        {s.label}
                      </button>
                    ))}
                  </div>

                  <select
                    value={filterWeekday}
                    onChange={(e) => setFilterWeekday(Number(e.target.value))}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
                  >
                    {WEEKDAYS.map((w) => (
                      <option key={w.id} value={w.id}>
                        {w.label}
                      </option>
                    ))}
                  </select>
                </div>

                {/* Row 3: Region, Platform & Score */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex w-16 shrink-0 items-center gap-1 text-slate-400">
                    <Globe className="h-3.5 w-3.5" /> 地区类型
                  </span>
                  <div className="flex flex-wrap gap-1">
                    {REGIONS.map((r) => (
                      <button
                        key={r || 'all-r'}
                        onClick={() => setFilterRegion(r)}
                        className={`rounded-lg px-2.5 py-1 ${
                          filterRegion === r
                            ? 'bg-emerald-600 text-white'
                            : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                        }`}
                      >
                        {r || '全部地区'}
                      </button>
                    ))}
                  </div>

                  <span className="text-slate-700">|</span>

                  <div className="flex flex-wrap gap-1">
                    {PLATFORMS.map((p) => (
                      <button
                        key={p || 'all-p'}
                        onClick={() => setFilterPlatform(p)}
                        className={`rounded-lg px-2.5 py-1 ${
                          filterPlatform === p
                            ? 'bg-sky-600 text-white'
                            : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                        }`}
                      >
                        {p || '全部形式'}
                      </button>
                    ))}
                  </div>

                  <span className="text-slate-700">|</span>

                  <select
                    value={filterMinScore}
                    onChange={(e) => setFilterMinScore(Number(e.target.value))}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
                  >
                    <option value={0}>全部评分</option>
                    <option value={7.0}>评分 ≥ 7.0</option>
                    <option value={7.5}>评分 ≥ 7.5</option>
                    <option value={8.0}>评分 ≥ 8.0</option>
                    <option value={8.5}>评分 ≥ 8.5</option>
                  </select>
                </div>

                {/* Row 4: Studio */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex w-16 shrink-0 items-center gap-1 text-slate-400">
                    <Building2 className="h-3.5 w-3.5" /> 制作公司
                  </span>
                  <select
                    value={
                      libraryFacets.studios.some((st) => st.name === filterStudio)
                        ? filterStudio
                        : ''
                    }
                    onChange={(e) => setFilterStudio(e.target.value)}
                    className="max-w-xs rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
                  >
                    <option value="">全部制作公司 ({libraryFacets.studios.length})</option>
                    {libraryFacets.studios.map((st) => (
                      <option key={st.name} value={st.name}>
                        {st.name} ({st.count})
                      </option>
                    ))}
                  </select>
                  <input
                    value={filterStudio}
                    onChange={(e) => setFilterStudio(e.target.value)}
                    placeholder="或输入制作公司筛选..."
                    className="w-52 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-white placeholder-slate-500"
                  />
                </div>

                {/* Row 5: Tags */}
                {libraryFacets.tags.length > 0 && (
                  <div className="flex flex-wrap items-start gap-2">
                    <span className="mt-1 inline-flex w-16 shrink-0 items-center gap-1 text-slate-400">
                      <Tag className="h-3.5 w-3.5" /> 库内标签
                    </span>
                    <div className="flex flex-1 flex-wrap items-center gap-1.5">
                      <button
                        onClick={() => setFilterTag('')}
                        className={`rounded-lg px-2.5 py-1 ${
                          !filterTag
                            ? 'bg-indigo-600 text-white'
                            : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                        }`}
                      >
                        全部
                      </button>
                      {libraryFacets.tags.map((t) => (
                        <button
                          key={t.name}
                          onClick={() => setFilterTag(filterTag === t.name ? '' : t.name)}
                          className={`rounded-lg px-2.5 py-1 ${
                            filterTag === t.name
                              ? 'bg-indigo-600 text-white'
                              : 'bg-slate-800/70 text-slate-300 hover:bg-slate-700'
                          }`}
                        >
                          {t.name} ({t.count})
                        </button>
                      ))}
                      <input
                        value={filterTag}
                        onChange={(e) => setFilterTag(e.target.value)}
                        placeholder="自定义标签..."
                        className="w-28 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-white placeholder-slate-500"
                      />
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Active Filter Chips */}
            {activeFilterChips.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 border-t border-slate-800/80 pt-2.5 text-xs">
                <span className="text-slate-500">当前筛选：</span>
                {activeFilterChips.map((chip) => (
                  <span
                    key={chip.label}
                    className="inline-flex items-center gap-1 rounded-full bg-indigo-500/20 px-2.5 py-0.5 text-indigo-200"
                  >
                    {chip.label}
                    <button onClick={chip.clear} className="hover:text-white">
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))}
                <button
                  onClick={resetLibraryFilters}
                  className="ml-1 inline-flex items-center gap-1 text-slate-400 hover:text-white"
                >
                  <RotateCcw className="h-3 w-3" /> 重置全部
                </button>
              </div>
            )}
          </div>

          {filteredList.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-slate-800 py-16 text-center text-sm text-slate-400">
              当前筛选条件下没有匹配的已订阅番剧，试试放宽条件或点击「重置全部」
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 md:grid-cols-4 lg:grid-cols-6 xl:grid-cols-8">
              {filteredList.map((item) => {
                const stats = item.episode_stats || { total: 0, available: 0, grabbed: 0, missing: 0 }
                const pct = stats.total > 0 ? Math.round((stats.available / stats.total) * 100) : 0
                const isSelected = selectedSeriesIds.has(item.id)
                return (
                  <button
                    key={item.id}
                    onClick={() =>
                      batchDeleteMode ? toggleSelectSeries(item.id) : setSelectedId(item.id)
                    }
                    className={`group flex flex-col overflow-hidden rounded-2xl border bg-slate-900/60 text-left transition ${
                      batchDeleteMode && isSelected
                        ? 'border-rose-500 ring-2 ring-rose-500/50 bg-rose-950/25'
                        : 'border-slate-800 hover:border-indigo-500/60 hover:bg-slate-900'
                    }`}
                  >
                    <div className="relative aspect-[3/4] w-full overflow-hidden bg-slate-800">
                      {item.cover_url ? (
                        <img
                          src={item.cover_url}
                          alt={item.title}
                          loading="lazy"
                          className="h-full w-full object-cover transition duration-300 group-hover:scale-105"
                        />
                      ) : (
                        <div className="flex h-full items-center justify-center text-slate-600">
                          <Tv className="h-10 w-10" />
                        </div>
                      )}
                      {batchDeleteMode ? (
                        <span
                          className={`absolute left-2 top-2 inline-flex h-6 w-6 items-center justify-center rounded-md border shadow backdrop-blur ${
                            isSelected
                              ? 'border-rose-400 bg-rose-600 text-white'
                              : 'border-white/50 bg-black/60 text-slate-200'
                          }`}
                        >
                          {isSelected ? (
                            <Check className="h-4 w-4" />
                          ) : (
                            <Square className="h-3.5 w-3.5 opacity-70" />
                          )}
                        </span>
                      ) : (
                        (item.score || 0) > 0 && (
                          <span className="absolute left-2 top-2 inline-flex items-center gap-0.5 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] font-semibold text-amber-400 backdrop-blur">
                            <Star className="h-3 w-3 fill-amber-400" /> {(item.score || 0).toFixed(1)}
                          </span>
                        )
                      )}
                      <div className="absolute right-2 top-2 flex flex-col items-end gap-1">
                        <span
                          className={`rounded-md px-1.5 py-0.5 text-[10px] font-medium backdrop-blur ${
                            item.monitored
                              ? 'bg-emerald-500/85 text-white'
                              : 'bg-slate-900/85 text-slate-300'
                          }`}
                        >
                          S{String(item.season).padStart(2, '0')}
                        </span>
                        {item.platform && (
                          <span className="rounded-md bg-slate-950/75 px-1.5 py-0.5 text-[10px] text-slate-200 backdrop-blur">
                            {item.platform}
                          </span>
                        )}
                      </div>
                      {item.air_date && (
                        <span className="absolute bottom-2 left-2 rounded bg-black/65 px-1.5 py-0.5 text-[10px] text-slate-200 backdrop-blur">
                          {item.air_date.slice(0, 7)}
                        </span>
                      )}
                      <span
                        className={`absolute bottom-2 right-2 rounded px-1.5 py-0.5 text-[10px] font-medium backdrop-blur ${
                          item.downloader_type === 'qbittorrent'
                            ? 'bg-sky-600/85 text-white'
                            : 'bg-indigo-600/85 text-white'
                        }`}
                      >
                        {item.downloader_type === 'qbittorrent' ? 'qB' : '115'}
                      </span>
                    </div>
                    <div className="flex flex-1 flex-col justify-between p-2.5">
                      <div>
                        <p className="line-clamp-2 text-xs font-semibold text-slate-100 group-hover:text-indigo-300">
                          {item.title}
                        </p>
                        {(item.region || item.studio) && (
                          <p className="mt-1 truncate text-[11px] text-slate-400">
                            {[item.region, item.studio].filter(Boolean).join(' · ')}
                          </p>
                        )}
                      </div>
                      <div className="mt-2.5 space-y-1">
                        <div className="flex justify-between text-[11px] text-slate-400">
                          <span>
                            {stats.available} / {stats.total} 集
                          </span>
                          <span>{pct}%</span>
                        </div>
                        <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                          <div
                            className="h-full rounded-full bg-indigo-500 transition-all"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </div>
                    </div>
                  </button>
                )
              })}
            </div>
          )}
        </div>
      )}

      {/* Batch Delete Confirmation Modal (does NOT close on outside backdrop click) */}
      {deleteModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md space-y-4 rounded-2xl border border-slate-700 bg-slate-900 p-6">
            <div className="flex items-start gap-3">
              <div className="rounded-xl bg-rose-500/15 p-2.5 text-rose-400">
                <AlertTriangle className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-lg font-bold text-white">
                  确认删除已选的 {selectedSeriesIds.size} 部作品？
                </h3>
                <p className="mt-0.5 text-xs text-slate-400">
                  其中共包含 {selectedIngestedCount} 个已入库剧集文件记录
                </p>
              </div>
            </div>

            {selectedSeriesItems.length > 0 && (
              <div className="max-h-28 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs text-slate-300 space-y-1">
                {selectedSeriesItems.slice(0, 12).map((s) => (
                  <div key={s.id} className="flex items-center justify-between gap-2">
                    <span className="truncate">{s.title}</span>
                    <span className="shrink-0 text-slate-500">
                      已入库 {s.episode_stats?.available || 0} 集
                    </span>
                  </div>
                ))}
                {selectedSeriesItems.length > 12 && (
                  <p className="text-slate-500">… 另有 {selectedSeriesItems.length - 12} 部</p>
                )}
              </div>
            )}

            {deleteErr && (
              <div className="rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-300">
                {deleteErr}
              </div>
            )}

            <div className="space-y-2.5 text-sm">
              <label
                className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 transition ${
                  !deleteFilesChoice
                    ? 'border-indigo-500 bg-indigo-500/10'
                    : 'border-slate-800 bg-slate-950/60 hover:border-slate-700'
                }`}
              >
                <input
                  type="radio"
                  name="delete_mode"
                  checked={!deleteFilesChoice}
                  onChange={() => setDeleteFilesChoice(false)}
                  className="mt-0.5 accent-indigo-500"
                />
                <div>
                  <p className="font-medium text-white">仅删除条目（保留媒体文件）</p>
                  <p className="mt-0.5 text-xs text-slate-400">
                    仅从动漫库移除订阅与剧集记录，硬盘或网盘上的已入库文件完好保留
                  </p>
                </div>
              </label>

              <label
                className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 transition ${
                  deleteFilesChoice
                    ? 'border-rose-500 bg-rose-500/10'
                    : 'border-slate-800 bg-slate-950/60 hover:border-slate-700'
                }`}
              >
                <input
                  type="radio"
                  name="delete_mode"
                  checked={deleteFilesChoice}
                  onChange={() => setDeleteFilesChoice(true)}
                  className="mt-0.5 accent-rose-500"
                />
                <div>
                  <p className="font-medium text-rose-300">同时删除文件（不可恢复）</p>
                  <p className="mt-0.5 text-xs text-slate-400">
                    删除订阅条目，并删除已入库记录对应的视频、同名 NFO/缩略图/字幕及清空后的番剧目录（不影响 qB 保种源目录）
                  </p>
                </div>
              </label>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setDeleteModalOpen(false)}
                disabled={batchDeleteMut.isPending}
                className="rounded-lg border border-slate-700 px-4 py-1.5 text-sm text-slate-300 hover:bg-slate-800"
              >
                取消
              </button>
              <button
                onClick={() =>
                  batchDeleteMut.mutate({
                    series_ids: Array.from(selectedSeriesIds),
                    delete_files: deleteFilesChoice,
                  })
                }
                disabled={batchDeleteMut.isPending}
                className={`rounded-lg px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50 ${
                  deleteFilesChoice
                    ? 'bg-rose-600 hover:bg-rose-500'
                    : 'bg-indigo-600 hover:bg-indigo-500'
                }`}
              >
                {batchDeleteMut.isPending
                  ? '删除中...'
                  : deleteFilesChoice
                    ? `确认删除条目和文件 (${selectedSeriesIds.size})`
                    : `确认仅删除条目 (${selectedSeriesIds.size})`}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
