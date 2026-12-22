import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowLeft,
  ArrowLeftRight,
  Building2,
  Calendar,
  Check,
  CheckCircle2,
  CheckSquare,
  Clock,
  CloudDownload,
  Disc3,
  Edit3,
  ExternalLink,
  FileCheck2,
  Film,
  Filter,
  Globe,
  Link2,
  RotateCcw,
  Rss,
  Search,
  SlidersHorizontal,
  Square,
  Star,
  Tag,
  Trash2,
  Tv,
  X,
} from 'lucide-react'
import { api, formatBytes, type ReleaseItem, type SeriesItem, type SubscribeMode } from '../api'
import { useFeedback } from '../components/FeedbackProvider'
import { SearchableSelect } from '../components/SearchableSelect'
import { Select } from '../components/Select'
import { TagListInput } from '../components/TagListInput'
import {
  COMMON_EXCLUDE_SUGGESTIONS,
  useSubgroupSuggestions,
} from '../hooks/useSubgroupSuggestions'

function getBdBadge(item: SeriesItem): { label: string; cls: string } | null {
  if (item.bd_status === 'completed') {
    return { label: 'BD 终版', cls: 'bg-fuchsia-600/90 text-white' }
  }
  if (item.bd_status === 'upgradable') {
    return { label: 'BD 可升阶', cls: 'bg-violet-600/90 text-white' }
  }
  if (item.subscribe_mode === 'bd_only') {
    return { label: '仅等 BD', cls: 'bg-fuchsia-500/80 text-white' }
  }
  if (item.subscribe_mode === 'bd_prefer' && item.bd_status === 'searching') {
    return { label: '优先 BD', cls: 'bg-purple-500/85 text-white' }
  }
  if (item.bd_status === 'searching') {
    return { label: '待洗 BD', cls: 'bg-amber-500/85 text-slate-950' }
  }
  if (item.bd_status === 'waiting_air') {
    return { label: '完结洗 BD', cls: 'bg-indigo-500/80 text-white' }
  }
  if (item.bd_status === 'dormant') {
    return { label: 'BD 休眠', cls: 'bg-slate-700/90 text-slate-300' }
  }
  return null
}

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
const LIBRARY_FILTERS_STORAGE_KEY = 'ani_radar_library_filters_v1'

type LibraryBdFilter =
  | ''
  | 'bd_completed'
  | 'bd_upgradable'
  | 'bd_searching'
  | 'bd_prefer'
  | 'bd_only'
  | 'web_only'

interface SavedLibraryFilters {
  libQ: string
  libSort: string
  showFilters: boolean
  filterMonitored: 'all' | 'monitored' | 'paused'
  filterProgress: 'all' | 'incomplete' | 'complete' | 'none'
  filterBdStatus: LibraryBdFilter
  filterDownloader: '' | 'p115' | 'qbittorrent'
  filterPresetId: string
  filterYear: string
  filterSeason: string
  filterWeekday: number
  filterRegion: string
  filterPlatform: string
  filterMinScore: number
  filterStudio: string
  filterTag: string
}

const DEFAULT_LIBRARY_FILTERS: SavedLibraryFilters = {
  libQ: '',
  libSort: 'updated_desc',
  showFilters: true,
  filterMonitored: 'all',
  filterProgress: 'all',
  filterBdStatus: '',
  filterDownloader: '',
  filterPresetId: '',
  filterYear: '',
  filterSeason: '',
  filterWeekday: 0,
  filterRegion: '',
  filterPlatform: '',
  filterMinScore: 0,
  filterStudio: '',
  filterTag: '',
}

function loadSavedLibraryFilters(): SavedLibraryFilters {
  try {
    const raw = localStorage.getItem(LIBRARY_FILTERS_STORAGE_KEY)
    if (!raw) return DEFAULT_LIBRARY_FILTERS
    const p = JSON.parse(raw) as Partial<SavedLibraryFilters>
    return {
      libQ: typeof p.libQ === 'string' ? p.libQ : '',
      libSort: typeof p.libSort === 'string' ? p.libSort : 'updated_desc',
      showFilters: typeof p.showFilters === 'boolean' ? p.showFilters : true,
      filterMonitored:
        p.filterMonitored === 'monitored' || p.filterMonitored === 'paused' ? p.filterMonitored : 'all',
      filterProgress:
        p.filterProgress === 'incomplete' || p.filterProgress === 'complete' || p.filterProgress === 'none'
          ? p.filterProgress
          : 'all',
      filterBdStatus:
        p.filterBdStatus &&
        ['bd_completed', 'bd_upgradable', 'bd_searching', 'bd_prefer', 'bd_only', 'web_only'].includes(
          p.filterBdStatus,
        )
          ? p.filterBdStatus
          : '',
      filterDownloader:
        p.filterDownloader === 'p115' || p.filterDownloader === 'qbittorrent' ? p.filterDownloader : '',
      filterPresetId: typeof p.filterPresetId === 'string' ? p.filterPresetId : '',
      filterYear: typeof p.filterYear === 'string' ? p.filterYear : '',
      filterSeason: typeof p.filterSeason === 'string' ? p.filterSeason : '',
      filterWeekday: typeof p.filterWeekday === 'number' ? p.filterWeekday : 0,
      filterRegion: typeof p.filterRegion === 'string' ? p.filterRegion : '',
      filterPlatform: typeof p.filterPlatform === 'string' ? p.filterPlatform : '',
      filterMinScore: typeof p.filterMinScore === 'number' ? p.filterMinScore : 0,
      filterStudio: typeof p.filterStudio === 'string' ? p.filterStudio : '',
      filterTag: typeof p.filterTag === 'string' ? p.filterTag : '',
    }
  } catch {
    return DEFAULT_LIBRARY_FILTERS
  }
}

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

export function LibraryPage({
  selectedSeriesId,
  onSelectSeries,
  onOpenDiscover,
}: {
  selectedSeriesId?: number | null
  onSelectSeries?: (id: number | null) => void
  onOpenDiscover: () => void
}) {
  const qc = useQueryClient()
  const { toast, confirmDialog } = useFeedback()
  const [localSelectedId, setLocalSelectedId] = useState<number | null>(selectedSeriesId ?? null)
  const selectedId = selectedSeriesId !== undefined ? selectedSeriesId : localSelectedId
  const setSelectedId = (id: number | null) => {
    setLocalSelectedId(id)
    onSelectSeries?.(id)
  }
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
  const [editKeywords, setEditKeywords] = useState<string[]>([])
  const [editSubgroups, setEditSubgroups] = useState<string[]>([])
  const [editFallbacks, setEditFallbacks] = useState<string[]>([])
  const [editAllowAnyFallback, setEditAllowAnyFallback] = useState(false)
  const [editPreferBatch, setEditPreferBatch] = useState(false)
  const [editLockedSubgroup, setEditLockedSubgroup] = useState('')
  const [editExclude, setEditExclude] = useState<string[]>([])
  const [editSubscribeMode, setEditSubscribeMode] = useState<SubscribeMode>('web_only')
  const [editBdRuleId, setEditBdRuleId] = useState<string>('')
  const [editResetBd, setEditResetBd] = useState(false)

  // Library filter & sort state (restored from localStorage)
  const [initialLibFilters] = useState<SavedLibraryFilters>(loadSavedLibraryFilters)
  const [libQ, setLibQ] = useState(initialLibFilters.libQ)
  const [libSort, setLibSort] = useState(initialLibFilters.libSort)
  const [showFilters, setShowFilters] = useState(initialLibFilters.showFilters)
  const [filterMonitored, setFilterMonitored] = useState<'all' | 'monitored' | 'paused'>(
    initialLibFilters.filterMonitored,
  )
  const [filterProgress, setFilterProgress] = useState<'all' | 'incomplete' | 'complete' | 'none'>(
    initialLibFilters.filterProgress,
  )
  const [filterBdStatus, setFilterBdStatus] = useState<LibraryBdFilter>(
    initialLibFilters.filterBdStatus,
  )
  const [filterDownloader, setFilterDownloader] = useState<'' | 'p115' | 'qbittorrent'>(
    initialLibFilters.filterDownloader,
  )
  const [filterPresetId, setFilterPresetId] = useState<string>(initialLibFilters.filterPresetId)
  const [filterYear, setFilterYear] = useState(initialLibFilters.filterYear)
  const [filterSeason, setFilterSeason] = useState(initialLibFilters.filterSeason)
  const [filterWeekday, setFilterWeekday] = useState<number>(initialLibFilters.filterWeekday)
  const [filterRegion, setFilterRegion] = useState(initialLibFilters.filterRegion)
  const [filterPlatform, setFilterPlatform] = useState(initialLibFilters.filterPlatform)
  const [filterMinScore, setFilterMinScore] = useState<number>(initialLibFilters.filterMinScore)
  const [filterStudio, setFilterStudio] = useState(initialLibFilters.filterStudio)
  const [filterTag, setFilterTag] = useState(initialLibFilters.filterTag)

  useEffect(() => {
    try {
      const payload: SavedLibraryFilters = {
        libQ,
        libSort,
        showFilters,
        filterMonitored,
        filterProgress,
        filterBdStatus,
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
      }
      localStorage.setItem(LIBRARY_FILTERS_STORAGE_KEY, JSON.stringify(payload))
    } catch {
      // ignore storage errors
    }
  }, [
    libQ,
    libSort,
    showFilters,
    filterMonitored,
    filterProgress,
    filterBdStatus,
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

  // Batch management & unified delete modal state
  const [batchDeleteMode, setBatchDeleteMode] = useState(false)
  const [selectedSeriesIds, setSelectedSeriesIds] = useState<Set<number>>(() => new Set())
  const [deleteTargetIds, setDeleteTargetIds] = useState<number[]>([])
  const [deleteModalOpen, setDeleteModalOpen] = useState(false)
  const [deleteFilesChoice, setDeleteFilesChoice] = useState(false)
  const [deleteErr, setDeleteErr] = useState('')

  // Batch edit modal state
  const [batchEditModalOpen, setBatchEditModalOpen] = useState(false)
  const [batchEditPresetId, setBatchEditPresetId] = useState<string>('')
  const [batchEditMonitored, setBatchEditMonitored] = useState<'' | 'true' | 'false'>('')
  const [batchEditDownloader, setBatchEditDownloader] = useState<'' | 'p115' | 'qbittorrent'>('')
  const [batchEditMode, setBatchEditMode] = useState<'' | SubscribeMode>('')
  const [batchEditBdRuleId, setBatchEditBdRuleId] = useState<string>('')
  const [batchEditErr, setBatchEditErr] = useState('')

  // Batch backfill / verify scope selector modal state
  type LibraryActionScope = 'selected' | 'filtered' | 'incomplete' | 'monitored' | 'all'
  const [scopeModalAction, setScopeModalAction] = useState<'backfill' | 'verify' | 'mikan' | null>(null)
  const [actionScope, setActionScope] = useState<LibraryActionScope>('selected')

  // Single-series manual source switch modal state
  const [switchModalOpen, setSwitchModalOpen] = useState(false)
  const [switchTargetSubgroup, setSwitchTargetSubgroup] = useState('')
  const [switchMikanSubgroupId, setSwitchMikanSubgroupId] = useState('')
  const [switchSourceType, setSwitchSourceType] = useState<'web' | 'bd'>('web')
  const [switchSearchNow, setSwitchSearchNow] = useState(true)
  const [switchErr, setSwitchErr] = useState('')

  const [libNotice, setLibNotice] = useState('')
  const [missingGrabbedList, setMissingGrabbedList] = useState<
    Array<{ series_title: string; episode_key: number | string; title: string; indexer: string }>
  >([])

  const seriesQuery = useQuery({
    queryKey: ['series'],
    queryFn: api.listSeries,
  })

  const presetsQuery = useQuery({
    queryKey: ['presets'],
    queryFn: api.listPresets,
  })

  const bdRulesQuery = useQuery({
    queryKey: ['bd-rules'],
    queryFn: api.listBdRules,
  })

  const webSubgroupSuggestions = useSubgroupSuggestions('web')
  const allSubgroupSuggestions = useSubgroupSuggestions('all')

  const switchSubgroupMatches = useMemo(() => {
    const kw = switchTargetSubgroup.trim().toLowerCase()
    const pool = allSubgroupSuggestions.filter((item) => {
      if (switchSourceType === 'bd' && item.badge === '追更') return false
      return true
    })
    if (!kw) return pool.slice(0, 18)
    return pool
      .filter((item) => {
        const hay = [
          item.value,
          ...(item.aliases || []),
          item.pinyin || '',
          item.initials || '',
        ]
          .join(' ')
          .toLowerCase()
        return hay.includes(kw)
      })
      .slice(0, 18)
  }, [allSubgroupSuggestions, switchTargetSubgroup, switchSourceType])

  const switchSourceMut = useMutation({
    mutationFn: ({
      seriesId,
      target_subgroup,
      source_type,
      mikan_subgroup_id,
      search_now,
    }: {
      seriesId: number
      target_subgroup: string
      source_type: 'web' | 'bd'
      mikan_subgroup_id?: string
      search_now: boolean
    }) =>
      api.switchSeriesSource(seriesId, {
        target_subgroup,
        source_type,
        mikan_subgroup_id: mikan_subgroup_id || '',
        search_now,
      }),
    onSuccess: (res) => {
      setSwitchModalOpen(false)
      setSwitchErr('')
      setGrabMsg(res.message)
      toast.success(res.message)
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
      qc.invalidateQueries({ queryKey: ['tasks'] })
    },
    onError: (e) => {
      const msg = `换源失败: ${e instanceof Error ? e.message : String(e)}`
      setSwitchErr(msg)
      toast.error(msg)
    },
  })

  const searchBdOneMut = useMutation({
    mutationFn: (seriesId: number) => api.searchSeriesBd(seriesId, false),
    onSuccess: (res) => {
      const msg = res.reason || `BD 搜索完成（检查 ${res.candidates_checked} 条）`
      setGrabMsg(msg)
      if (res.grabbed) toast.success(msg)
      else toast.info(msg)
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
      qc.invalidateQueries({ queryKey: ['tasks'] })
    },
    onError: (e) => {
      const msg = `BD 搜索失败: ${e instanceof Error ? e.message : String(e)}`
      setGrabMsg(msg)
      toast.error(msg)
    },
  })

  const detailQuery = useQuery({
    queryKey: ['series-detail', selectedId],
    queryFn: () => api.getSeriesDetail(selectedId!),
    enabled: selectedId !== null,
  })

  // ESC shortcut to exit detail view when no modal is open
  useEffect(() => {
    if (
      selectedId === null ||
      deleteModalOpen ||
      batchEditModalOpen ||
      scopeModalAction ||
      switchModalOpen ||
      editingSeries
    )
      return
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setSelectedId(null)
        setReleases(null)
        setGrabMsg('')
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [selectedId, deleteModalOpen, batchEditModalOpen, scopeModalAction, switchModalOpen, editingSeries])

  const batchDeleteMut = useMutation({
    mutationFn: api.batchDeleteSeries,
    onSuccess: (res) => {
      const deletedSet = new Set(res.deleted_series_ids || [])
      if (selectedId !== null && deletedSet.has(selectedId)) {
        setSelectedId(null)
      }
      setDeleteModalOpen(false)
      setDeleteTargetIds([])
      setBatchDeleteMode(false)
      setSelectedSeriesIds(new Set())
      setDeleteErr('')
      const parts = [`已删除 ${res.deleted_count} 部动画库条目`]
      if (res.delete_files) {
        parts.push(`同时删除 ${res.deleted_files_count} 个文件`)
        if (res.deleted_dirs_count > 0) parts.push(`清理 ${res.deleted_dirs_count} 个空目录`)
        if (res.file_errors.length > 0) parts.push(`${res.file_errors.length} 个文件删除失败`)
      }
      const msg = parts.join('，')
      setLibNotice(msg)
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['catalog-browse'] })
    },
    onError: (e) => {
      const msg = `删除失败: ${e instanceof Error ? e.message : String(e)}`
      setDeleteErr(msg)
      toast.error(msg)
    },
  })

  const batchUpdateMut = useMutation({
    mutationFn: api.batchUpdateSeries,
    onSuccess: (res) => {
      setBatchEditModalOpen(false)
      setBatchDeleteMode(false)
      setSelectedSeriesIds(new Set())
      setBatchEditErr('')
      const msg = `已批量更新 ${res.updated_count} 部番剧配置`
      setLibNotice(msg)
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['series'] })
      if (selectedId !== null) qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
    },
    onError: (e) => {
      const msg = `批量更新失败: ${e instanceof Error ? e.message : String(e)}`
      setBatchEditErr(msg)
      toast.error(msg)
    },
  })

  const batchResolveMikanMut = useMutation({
    mutationFn: (seriesIds?: number[]) => api.batchResolveMikan(seriesIds, false),
    onSuccess: (res) => {
      const msg = `批量绑定 Mikan 完成：共检查 ${res.total} 部，新绑定 ${res.bound} 部，已绑定 ${res.already_bound} 部，未收录 ${res.not_found} 部${res.failed > 0 ? `，失败 ${res.failed} 部` : ''}`
      setLibNotice(msg)
      setScopeModalAction(null)
      if (res.failed > 0) toast.info(msg)
      else toast.success(msg)
      qc.invalidateQueries({ queryKey: ['series'] })
      if (selectedId) qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
    },
    onError: (e) => {
      const msg = `批量绑定 Mikan 失败: ${e instanceof Error ? e.message : String(e)}`
      setLibNotice(msg)
      toast.error(msg)
    },
  })

  const resolveOneMikanMut = useMutation({
    mutationFn: ({ seriesId, force }: { seriesId: number; force?: boolean }) =>
      api.resolveSeriesMikan(seriesId, Boolean(force)),
    onSuccess: (res) => {
      if (res.status === 'not_found') {
        toast.info('Mikan 暂未收录该动画（将继续使用关键词搜索）')
      } else {
        toast.success(
          `已绑定 Mikan #${res.mikan_bangumi_id}（发现 ${res.subgroups.length} 个可用字幕组）`,
        )
      }
      qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => toast.error(`绑定 Mikan 失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const searchMissingAllMut = useMutation({
    mutationFn: (seriesIds?: number[]) => api.searchMissingAllSeries(seriesIds, false),
    onSuccess: (res) => {
      const errCount = Object.keys(res.errors || {}).length
      setMissingGrabbedList(res.grabbed || [])
      const msg =
        `缺失剧集补全完成：检查 ${res.total_series_checked} 部（实际联网检索 ${res.searched_series_count} 部），新推送 ${res.total_grabbed} 个下载任务` +
        (errCount > 0 ? `，${errCount} 项渠道异常` : '')
      setLibNotice(msg)
      setScopeModalAction(null)
      if (errCount > 0) toast.info(msg)
      else toast.success(msg)
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['tasks'] })
    },
    onError: (e) => {
      const msg = `搜索补全失败: ${e instanceof Error ? e.message : String(e)}`
      setLibNotice(msg)
      toast.error(msg)
    },
  })

  const searchMissingOneMut = useMutation({
    mutationFn: (seriesId: number) => api.searchMissingForSeries(seriesId, false),
    onSuccess: (res) => {
      if (res.skipped_reason) {
        setGrabMsg(`无需补全：${res.skipped_reason}`)
      } else if (res.bd_preferred_hit) {
        setGrabMsg(
          `BD 优先命中！已跳过 WEB 并推送全集 BD 任务（检查 ${res.checked_releases} 条候选）：${res.grabbed[0]?.title || ''}`,
        )
      } else {
        const errCount = Object.keys(res.errors || {}).length
        const fbPrefix = res.bd_fallback_reason ? `${res.bd_fallback_reason}；` : ''
        setGrabMsg(
          `${fbPrefix}缺失集检索完成（已播缺失 ${res.aired_missing_count} 集，检查 ${res.checked_releases} 条候选）：新推送 ${res.grabbed.length} 个下载任务` +
            (errCount > 0 ? `（${errCount} 项异常）` : ''),
        )
      }
      qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['tasks'] })
    },
    onError: (e) => setGrabMsg(`补全失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const verifyAllFilesMut = useMutation({
    mutationFn: (seriesIds?: number[]) => api.verifyAllSeriesFiles(seriesIds),
    onSuccess: (res) => {
      const skippedCount = Object.keys(res.skipped_roots || {}).length
      setLibNotice(res.message)
      setScopeModalAction(null)
      if (skippedCount > 0) {
        toast.info(res.message)
      } else {
        toast.success(res.message)
      }
      qc.invalidateQueries({ queryKey: ['series'] })
      if (selectedId !== null) qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
    },
    onError: (e) => {
      const msg = `校验库内文件失败: ${e instanceof Error ? e.message : String(e)}`
      setLibNotice(msg)
      toast.error(msg)
    },
  })

  const verifyOneFilesMut = useMutation({
    mutationFn: (seriesId: number) => api.verifySeriesFiles(seriesId),
    onSuccess: (res) => {
      setGrabMsg(res.message)
      const skippedCount = Object.keys(res.skipped_roots || {}).length
      if (skippedCount > 0) toast.info(res.message)
      else toast.success(res.message)
      qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => {
      const msg = `校验本地文件失败: ${e instanceof Error ? e.message : String(e)}`
      setGrabMsg(msg)
      toast.error(msg)
    },
  })

  const resetEpisodeMut = useMutation({
    mutationFn: ({
      seriesId,
      episodeId,
      deleteFile,
    }: {
      seriesId: number
      episodeId: number
      deleteFile?: boolean
    }) => api.resetSeriesEpisode(seriesId, episodeId, Boolean(deleteFile)),
    onSuccess: (res) => {
      setGrabMsg(res.message)
      toast.success(res.message)
      qc.invalidateQueries({ queryKey: ['series-detail', selectedId] })
      qc.invalidateQueries({ queryKey: ['series'] })
    },
    onError: (e) => {
      const msg = `重置剧集失败: ${e instanceof Error ? e.message : String(e)}`
      setGrabMsg(msg)
      toast.error(msg)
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
    setEditKeywords([...(s.search_keywords || [])])
    const rules = (s.filter_rules || {}) as Record<string, unknown>
    setEditSubgroups([...((rules.preferred_subgroups as string[] | undefined) || [])])
    setEditFallbacks([...((rules.fallback_subgroups as string[] | undefined) || [])])
    setEditAllowAnyFallback(Boolean(rules.allow_any_fallback))
    setEditPreferBatch(Boolean(rules.prefer_batch))
    setEditLockedSubgroup(s.locked_subgroup || '')
    setEditExclude([...((rules.exclude_keywords as string[] | undefined) || [])])
    setEditSubscribeMode(s.subscribe_mode || 'web_only')
    setEditBdRuleId(s.bd_upgrade_rule_id ? String(s.bd_upgrade_rule_id) : '')
    setEditResetBd(false)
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
      if (filterBdStatus) {
        if (filterBdStatus === 'bd_completed' && item.bd_status !== 'completed') return false
        if (filterBdStatus === 'bd_upgradable' && item.bd_status !== 'upgradable') return false
        if (
          filterBdStatus === 'bd_searching' &&
          !['searching', 'waiting_air', 'dormant'].includes(item.bd_status || '')
        ) {
          return false
        }
        if (filterBdStatus === 'bd_prefer' && item.subscribe_mode !== 'bd_prefer') return false
        if (filterBdStatus === 'bd_only' && item.subscribe_mode !== 'bd_only') return false
        if (filterBdStatus === 'web_only' && (item.subscribe_mode || 'web_only') !== 'web_only') {
          return false
        }
      }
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
    filterBdStatus,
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
    setFilterBdStatus('')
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

  function openDeleteModalForIds(ids: number[]) {
    if (ids.length === 0) return
    setDeleteTargetIds(ids)
    setDeleteFilesChoice(false)
    setDeleteErr('')
    setDeleteModalOpen(true)
  }

  function openBatchDeleteModal() {
    openDeleteModalForIds(Array.from(selectedSeriesIds))
  }

  function openBatchEditModal() {
    if (selectedSeriesIds.size === 0) return
    setBatchEditPresetId('')
    setBatchEditMonitored('')
    setBatchEditDownloader('')
    setBatchEditMode('')
    setBatchEditBdRuleId('')
    setBatchEditErr('')
    setBatchEditModalOpen(true)
  }

  function handleConfirmBatchEdit() {
    if (selectedSeriesIds.size === 0) return
    const payload: Parameters<typeof api.batchUpdateSeries>[0] = {
      series_ids: Array.from(selectedSeriesIds),
    }
    if (batchEditPresetId) payload.apply_preset_id = Number(batchEditPresetId)
    if (batchEditMonitored === 'true') payload.monitored = true
    else if (batchEditMonitored === 'false') payload.monitored = false
    if (batchEditDownloader) payload.downloader_type = batchEditDownloader
    if (batchEditMode) payload.subscribe_mode = batchEditMode
    if (batchEditBdRuleId === '__clear__') {
      payload.clear_bd_upgrade_rule = true
    } else if (batchEditBdRuleId) {
      payload.bd_upgrade_rule_id = Number(batchEditBdRuleId)
    }
    batchUpdateMut.mutate(payload)
  }

  const monitoredSeriesList = useMemo(() => list.filter((s) => s.monitored), [list])
  const incompleteSeriesList = useMemo(
    () =>
      list.filter((s) => {
        const st = s.episode_stats
        return !st || st.total === 0 || st.available < st.total
      }),
    [list],
  )
  const selectedSeriesList = useMemo(
    () => list.filter((s) => selectedSeriesIds.has(s.id)),
    [list, selectedSeriesIds],
  )

  const scopeTargetSeries = useMemo(() => {
    if (actionScope === 'selected') return selectedSeriesList
    if (actionScope === 'filtered') return filteredList
    if (actionScope === 'incomplete') return incompleteSeriesList
    if (actionScope === 'monitored') return monitoredSeriesList
    return list
  }, [actionScope, selectedSeriesList, filteredList, incompleteSeriesList, monitoredSeriesList, list])

  function openScopeModal(action: 'backfill' | 'verify' | 'mikan') {
    if (batchDeleteMode && selectedSeriesIds.size > 0) {
      setActionScope('selected')
    } else if (activeFilterChips.length > 0) {
      setActionScope('filtered')
    } else if (action === 'backfill') {
      setActionScope(incompleteSeriesList.length > 0 ? 'incomplete' : 'monitored')
    } else {
      setActionScope('all')
    }
    setScopeModalAction(action)
  }

  function handleConfirmScopeAction() {
    if (!scopeModalAction || scopeTargetSeries.length === 0) return
    const ids = scopeTargetSeries.map((s) => s.id)
    if (scopeModalAction === 'backfill') {
      searchMissingAllMut.mutate(ids)
    } else if (scopeModalAction === 'mikan') {
      batchResolveMikanMut.mutate(ids)
    } else {
      verifyAllFilesMut.mutate(ids)
    }
  }

  const deleteTargetItems = useMemo(() => {
    const idSet = new Set(deleteTargetIds)
    return list.filter((s) => idSet.has(s.id))
  }, [list, deleteTargetIds])
  const deleteTargetIngestedCount = useMemo(
    () => deleteTargetItems.reduce((acc, s) => acc + (s.episode_stats?.available || 0), 0),
    [deleteTargetItems],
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
  if (filterBdStatus) {
    const bdLabels: Record<string, string> = {
      bd_completed: 'BD 终版',
      bd_upgradable: 'BD 可升阶',
      bd_searching: '待洗 BD',
      bd_prefer: '优先 BD',
      bd_only: '老番仅等 BD',
      web_only: '仅 WEB',
    }
    activeFilterChips.push({
      label: `画质/BD: ${bdLabels[filterBdStatus] || filterBdStatus}`,
      clear: () => setFilterBdStatus(''),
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

  const deleteConfirmModal = deleteModalOpen ? (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="w-full max-w-md space-y-4 rounded-2xl border border-slate-700 bg-slate-900 p-6">
        <div className="flex items-start gap-3">
          <div className="rounded-xl bg-rose-500/15 p-2.5 text-rose-400">
            <AlertTriangle className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-lg font-bold text-white">
              {deleteTargetIds.length === 1 && deleteTargetItems[0]
                ? `确认删除「${deleteTargetItems[0].title}」？`
                : `确认删除已选的 ${deleteTargetIds.length} 部作品？`}
            </h3>
            <p className="mt-0.5 text-xs text-slate-400">
              其中共包含 {deleteTargetIngestedCount} 个已入库剧集文件记录
            </p>
          </div>
        </div>

        {deleteTargetItems.length > 1 && (
          <div className="max-h-28 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs text-slate-300 space-y-1">
            {deleteTargetItems.slice(0, 12).map((s) => (
              <div key={s.id} className="flex items-center justify-between gap-2">
                <span className="truncate">{s.title}</span>
                <span className="shrink-0 text-slate-500">
                  已入库 {s.episode_stats?.available || 0} 集
                </span>
              </div>
            ))}
            {deleteTargetItems.length > 12 && (
              <p className="text-slate-500">… 另有 {deleteTargetItems.length - 12} 部</p>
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
                仅从动画库移除订阅与剧集记录，硬盘或网盘上的已入库文件完好保留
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
                series_ids: deleteTargetIds,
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
                ? `确认删除条目和文件 (${deleteTargetIds.length})`
                : `确认仅删除条目 (${deleteTargetIds.length})`}
          </button>
        </div>
      </div>
    </div>
  ) : null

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
                <h2 className="text-2xl font-bold text-white">
                  {series.bangumi_id ? (
                    <a
                      href={`https://bgm.tv/subject/${series.bangumi_id}`}
                      target="_blank"
                      rel="noreferrer"
                      title="前往 Bangumi 查看条目"
                      className="inline-flex items-center gap-2 transition hover:text-indigo-300"
                    >
                      <span>{series.title}</span>
                      <ExternalLink className="h-4 w-4 shrink-0 text-slate-400" />
                    </a>
                  ) : (
                    series.title
                  )}
                </h2>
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
                  onClick={() => openDeleteModalForIds([series.id])}
                  className="rounded-lg bg-rose-500/15 p-2 text-rose-400 hover:bg-rose-500/25"
                  title="删除番剧（可选是否同时删除本地文件）"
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
              {Boolean((series.filter_rules as Record<string, unknown> | undefined)?.prefer_batch) && (
                <span className="rounded-md bg-cyan-500/20 px-2.5 py-1 font-medium text-cyan-300">
                  合集优先
                </span>
              )}
              {series.mikan_bangumi_id ? (
                <button
                  type="button"
                  onClick={() => resolveOneMikanMut.mutate({ seriesId: series.id, force: false })}
                  disabled={resolveOneMikanMut.isPending}
                  title="已绑定 Mikan 专属 RSS（新番追更/补全仅拉取此精准源，点击刷新字幕组列表）"
                  className="inline-flex items-center gap-1 rounded-md bg-orange-500/20 px-2.5 py-1 font-medium text-orange-300 hover:bg-orange-500/30 disabled:opacity-50"
                >
                  <Rss className="h-3 w-3" />
                  Mikan #{series.mikan_bangumi_id}
                  {series.mikan_subgroup_id ? ` · 组#${series.mikan_subgroup_id}` : ''}
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => resolveOneMikanMut.mutate({ seriesId: series.id, force: true })}
                  disabled={resolveOneMikanMut.isPending}
                  title="自动通过 Bangumi ID 精确核验并绑定 Mikan 专属 RSS"
                  className="inline-flex items-center gap-1 rounded-md border border-orange-500/40 bg-orange-500/10 px-2.5 py-1 font-medium text-orange-300 hover:bg-orange-500/20 disabled:opacity-50"
                >
                  <Link2 className="h-3 w-3" />
                  {resolveOneMikanMut.isPending ? '正在匹配 Mikan...' : '自动绑定 Mikan'}
                </button>
              )}
              {series.locked_subgroup && (
                <span className="rounded-md bg-emerald-500/20 px-2.5 py-1 font-medium text-emerald-300">
                  已锁定首选源: {series.locked_subgroup}
                </span>
              )}
              {Boolean((series.filter_rules as Record<string, unknown> | undefined)?.bd_target_subgroup) && (
                <span className="rounded-md bg-fuchsia-500/20 px-2.5 py-1 font-medium text-fuchsia-200">
                  指定 BD 组:{' '}
                  {String((series.filter_rules as Record<string, unknown>).bd_target_subgroup)}
                </span>
              )}
              {(() => {
                const badge = getBdBadge(series)
                if (!badge) return null
                const ruleName = (bdRulesQuery.data || []).find(
                  (r) => r.id === series.bd_upgrade_rule_id,
                )?.name
                return (
                  <span className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium ${badge.cls}`}>
                    <Disc3 className="h-3.5 w-3.5" />
                    {badge.label}
                    {series.bd_subgroup ? ` · ${series.bd_subgroup}` : ''}
                    {series.bd_subgroup_rank !== null && series.bd_subgroup_rank !== undefined && series.bd_subgroup_rank < 999
                      ? ` (#${series.bd_subgroup_rank + 1})`
                      : ''}
                    {ruleName ? ` [${ruleName}]` : ''}
                  </span>
                )
              })()}
            </div>

            {series.summary && (
              <p className="whitespace-pre-line rounded-xl bg-slate-950/70 p-3 text-xs leading-relaxed text-slate-300">
                {series.summary}
              </p>
            )}

            {series.bd_upgrade_rule_id && (
              <div className="flex flex-wrap items-center gap-3 rounded-xl border border-fuchsia-500/20 bg-fuchsia-950/15 px-3 py-2 text-xs text-slate-300">
                <span>
                  BD 巡检状态：
                  <strong className="text-fuchsia-300">
                    {series.bd_status === 'completed'
                      ? '已达最高顺位 BD，停止轮询'
                      : series.bd_status === 'upgradable'
                        ? `已洗入 ${series.bd_subgroup || 'BD'}，继续等待更高顺位`
                        : series.bd_status === 'searching'
                          ? '正在按阶梯退避巡检全集 BD'
                          : series.bd_status === 'waiting_air'
                            ? '等待正片完结后进入 BD 巡检'
                            : series.bd_status === 'dormant'
                              ? '长期无 BD 已自动休眠（可手动触发）'
                              : '未启用'}
                  </strong>
                </span>
                {series.bd_next_check_at && (
                  <span className="text-slate-400">
                    下次巡检: {new Date(series.bd_next_check_at).toLocaleDateString()}
                  </span>
                )}
                {(series.bd_empty_checks || 0) > 0 && (
                  <span className="text-slate-500">已空查 {series.bd_empty_checks} 次</span>
                )}
              </div>
            )}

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
              {series.subscribe_mode !== 'bd_only' && (
                <button
                  onClick={() => searchMissingOneMut.mutate(series.id)}
                  disabled={searchMissingOneMut.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                >
                  <CloudDownload className="h-4 w-4" />
                  {searchMissingOneMut.isPending ? '正在补全缺失集...' : '搜索补全缺失剧集'}
                </button>
              )}
              <button
                onClick={() => verifyOneFilesMut.mutate(series.id)}
                disabled={verifyOneFilesMut.isPending}
                className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3.5 py-1.5 text-sm font-medium text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50"
                title="按目录低 IO 校验已入库文件是否仍存在且非空，并清理孤立已推送状态与去重记录"
              >
                <FileCheck2 className="h-4 w-4" />
                {verifyOneFilesMut.isPending ? '校验中...' : '校验本地文件'}
              </button>
              <button
                onClick={() => {
                  const hasBd =
                    series.subscribe_mode === 'bd_only' ||
                    series.bd_status === 'completed' ||
                    series.bd_status === 'upgradable' ||
                    episodes.some((e) => e.source_tier === 'bd')
                  setSwitchSourceType(hasBd ? 'bd' : 'web')
                  setSwitchTargetSubgroup('')
                  setSwitchSearchNow(true)
                  setSwitchErr('')
                  setSwitchModalOpen(true)
                }}
                disabled={switchSourceMut.isPending}
                className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3.5 py-1.5 text-sm font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
                title="指定目标发布组进行全季换源（自动更新锁定字幕组，支持新番、老番与 BD 无缝替换）"
              >
                <ArrowLeftRight className="h-4 w-4" />
                换源
              </button>
              {series.bd_upgrade_rule_id && (
                <button
                  onClick={() => searchBdOneMut.mutate(series.id)}
                  disabled={searchBdOneMut.isPending}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-fuchsia-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-fuchsia-500 disabled:opacity-50"
                >
                  <Disc3 className="h-4 w-4" />
                  {searchBdOneMut.isPending ? '正在搜索 BD 全集...' : '立即搜索 BD 全集'}
                </button>
              )}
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
                <Select
                  value={editDownloader}
                  onChange={(e) => setEditDownloader(e.target.value as 'p115' | 'qbittorrent')}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                >
                  <option value="p115">115 网盘云端离线</option>
                  <option value="qbittorrent">qBittorrent (BT)</option>
                </Select>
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
                <span className="text-xs text-slate-400">已锁定首选字幕组（留空可解除锁定）</span>
                <input
                  value={editLockedSubgroup}
                  onChange={(e) => setEditLockedSubgroup(e.target.value)}
                  placeholder="首次搜出首选后自动锁定"
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                />
              </label>
              <div className="block sm:col-span-2 lg:col-span-3">
                <span className="text-xs text-slate-400">搜索关键词（可拖动调整主搜索词顺位）</span>
                <TagListInput
                  value={editKeywords}
                  onChange={setEditKeywords}
                  tone="sky"
                  showRank
                  placeholder="输入搜索关键词后回车"
                  emptyText="点击 + 添加搜索关键词"
                />
              </div>
              <div className="block sm:col-span-2 lg:col-span-3">
                <span className="text-xs text-slate-400">首选字幕组（可拖动调顺位）</span>
                <TagListInput
                  value={editSubgroups}
                  onChange={setEditSubgroups}
                  tone="emerald"
                  showRank
                  suggestions={webSubgroupSuggestions}
                  excludeValues={editFallbacks}
                  placeholder="点选或输入名称/拼音筛选"
                  emptyText="点击 + 添加首选字幕组"
                />
              </div>
              <div className="block sm:col-span-2 lg:col-span-3">
                <span className="text-xs text-slate-400">备选字幕组（可拖动排序，可多源）</span>
                <TagListInput
                  value={editFallbacks}
                  onChange={setEditFallbacks}
                  tone="amber"
                  showRank
                  suggestions={webSubgroupSuggestions}
                  excludeValues={editSubgroups}
                  placeholder="点选或输入名称/拼音筛选"
                  emptyText="点击 + 添加备选字幕组"
                />
              </div>
              <label className="flex items-center gap-2 rounded-lg border border-amber-500/25 bg-amber-500/5 px-3 py-2 text-xs text-slate-200 sm:col-span-2 lg:col-span-3 cursor-pointer">
                <input
                  type="checkbox"
                  checked={editAllowAnyFallback}
                  onChange={(e) => setEditAllowAnyFallback(e.target.checked)}
                  className="h-4 w-4 shrink-0 rounded accent-amber-500"
                />
                <span>
                  <strong className="text-amber-300">未命中备选字幕组时允许任意其他组兜底</strong>
                  <span className="ml-1.5 text-slate-400">
                    （搜索不到首选和上方设置的备选字幕组时，允许任意其他通过过滤的字幕组作为备选）
                  </span>
                </span>
              </label>
              <label className="flex items-center gap-2 rounded-lg border border-cyan-500/25 bg-cyan-500/5 px-3 py-2 text-xs text-slate-200 sm:col-span-2 lg:col-span-3 cursor-pointer">
                <input
                  type="checkbox"
                  checked={editPreferBatch}
                  onChange={(e) => setEditPreferBatch(e.target.checked)}
                  className="h-4 w-4 shrink-0 rounded accent-cyan-500"
                />
                <span>
                  <strong className="text-cyan-300">老番合集优先</strong>
                  <span className="ml-1.5 text-slate-400">
                    （缺失 ≥ 2 集且有同等顺位合集包时，优先打包下载，无合集自动回退单集）
                  </span>
                </span>
              </label>
              <div className="block sm:col-span-2 lg:col-span-3">
                <span className="text-xs text-slate-400">排除关键词</span>
                <TagListInput
                  value={editExclude}
                  onChange={setEditExclude}
                  tone="rose"
                  suggestions={COMMON_EXCLUDE_SUGGESTIONS}
                  placeholder="点选或输入排除词"
                  emptyText="点击 + 添加排除关键词"
                />
              </div>

              <label className="block">
                <span className="text-xs text-slate-400">追更与 BD 洗版模式</span>
                <Select
                  value={editSubscribeMode}
                  onChange={(e) => {
                    const m = e.target.value as SubscribeMode
                    setEditSubscribeMode(m)
                    if (m !== 'web_only' && !editBdRuleId && (bdRulesQuery.data || [])[0]) {
                      setEditBdRuleId(String((bdRulesQuery.data || [])[0].id))
                    } else if (m === 'web_only') {
                      setEditBdRuleId('')
                    }
                  }}
                  className="mt-1 w-full rounded-lg border border-fuchsia-500/40 bg-slate-950 px-3 py-1.5 text-white"
                >
                  <option value="web_only">仅追更 WEB（不洗 BD）</option>
                  <option value="web_and_bd">追更 WEB + 完结后自动洗 BD 全集</option>
                  <option value="bd_prefer">老番优选：优先 BD 全集，无 BD 时回退 WEB</option>
                  <option value="bd_only">老番收藏：跳过 WEB，仅等 BD 全集</option>
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">绑定 BD 洗版规则</span>
                <Select
                  value={editBdRuleId}
                  disabled={editSubscribeMode === 'web_only'}
                  onChange={(e) => setEditBdRuleId(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-fuchsia-500/40 bg-slate-950 px-3 py-1.5 text-white disabled:opacity-40"
                >
                  <option value="">（不绑定 BD 洗版规则）</option>
                  {(bdRulesQuery.data || []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </Select>
              </label>

              <label className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2 text-xs text-slate-300 cursor-pointer self-end">
                <input
                  type="checkbox"
                  checked={editResetBd}
                  onChange={(e) => setEditResetBd(e.target.checked)}
                  className="h-4 w-4 rounded accent-fuchsia-500"
                />
                <span>重置 BD 洗版记录（重新进入搜索队列）</span>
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
                      search_keywords: editKeywords,
                      locked_subgroup: editLockedSubgroup.trim(),
                      subscribe_mode: editSubscribeMode,
                      bd_upgrade_rule_id: editBdRuleId ? Number(editBdRuleId) : null,
                      clear_bd_upgrade_rule: !editBdRuleId,
                      reset_bd_state: editResetBd,
                      filter_rules: {
                        ...(series.filter_rules || {}),
                        preferred_subgroups: editSubgroups,
                        fallback_subgroups: editFallbacks,
                        allow_any_fallback: editAllowAnyFallback,
                        prefer_batch: editPreferBatch,
                        exclude_keywords: editExclude,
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
                          {item.parsed.version && item.parsed.version > 1 ? ` v${item.parsed.version}` : ''}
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
            分集入库状态（以内置整理引擎实际重命名落盘结果为准）
          </h3>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            {episodes.map((ep) => (
              <div
                key={ep.id}
                className="flex items-center justify-between rounded-xl border border-slate-800/80 bg-slate-950/60 px-3.5 py-2.5 text-sm"
              >
                <div className="min-w-0 pr-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-xs text-indigo-400">
                      S{String(ep.season).padStart(2, '0')}E{String(ep.ep_number).padStart(2, '0')}
                    </span>
                    <span className="truncate text-slate-200">{ep.title || `第 ${ep.ep_number} 话`}</span>
                    {ep.source_tier && (
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                          ep.source_tier === 'bd'
                            ? 'bg-fuchsia-500/25 text-fuchsia-300'
                            : 'bg-sky-500/20 text-sky-300'
                        }`}
                      >
                        {ep.source_tier}
                      </span>
                    )}
                    {ep.subgroup && (
                      <span
                        className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                          ep.subgroup_tier === 'preferred'
                            ? 'bg-emerald-500/20 text-emerald-300'
                            : 'bg-amber-500/20 text-amber-300'
                        }`}
                      >
                        {ep.subgroup_tier === 'preferred' ? '首选' : '备选'} · {ep.subgroup}
                      </span>
                    )}
                    {ep.release_version && ep.release_version > 1 && (
                      <span className="rounded bg-cyan-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-cyan-300">
                        v{ep.release_version}
                      </span>
                    )}
                  </div>
                  {ep.file_path && (
                    <p className="mt-0.5 truncate text-xs text-slate-500">{ep.file_path}</p>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-1.5">
                  {ep.status === 'available' ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-xs text-emerald-300">
                      <CheckCircle2 className="h-3.5 w-3.5" /> 已入库
                    </span>
                  ) : ep.status === 'grabbed' ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/15 px-2.5 py-0.5 text-xs text-amber-300">
                      <Clock className="h-3.5 w-3.5" /> 已推送
                    </span>
                  ) : (
                    <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs text-slate-400">
                      缺失
                    </span>
                  )}
                  {(ep.status === 'available' || ep.status === 'grabbed') && (
                    <button
                      onClick={async () => {
                        const code = `S${String(ep.season).padStart(2, '0')}E${String(ep.ep_number).padStart(2, '0')}`
                        const ok = await confirmDialog({
                          title: `重置 ${code} 为缺失状态？`,
                          description:
                            '将把该集恢复为缺失并清理对应的去重记录（不删除磁盘文件），以便重新搜索补全或换源。',
                          confirmText: '确认重置',
                        })
                        if (ok) {
                          resetEpisodeMut.mutate({
                            seriesId: series.id,
                            episodeId: ep.id,
                            deleteFile: false,
                          })
                        }
                      }}
                      disabled={resetEpisodeMut.isPending}
                      title="重置为缺失并清理去重记录，以便重新搜索补全"
                      className="rounded-lg p-1 text-slate-500 transition hover:bg-slate-800 hover:text-amber-300 disabled:opacity-40"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
        {deleteConfirmModal}
        {switchModalOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
            <div className="w-full max-w-lg space-y-4 rounded-2xl border border-slate-700 bg-slate-900 p-6">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <div className="rounded-xl bg-amber-500/15 p-2.5 text-amber-300">
                    <ArrowLeftRight className="h-5 w-5" />
                  </div>
                  <div>
                    <h3 className="text-lg font-bold text-white">指定发布组换源</h3>
                    <p className="mt-0.5 text-xs text-slate-400">
                      {series.title}
                      {series.locked_subgroup ? ` · 当前锁定：${series.locked_subgroup}` : ''}
                      {series.bd_subgroup ? ` · 当前 BD：${series.bd_subgroup}` : ''}
                    </p>
                  </div>
                </div>
                <button
                  onClick={() => setSwitchModalOpen(false)}
                  disabled={switchSourceMut.isPending}
                  className="text-slate-400 hover:text-white disabled:opacity-40"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>

              {switchErr && (
                <div className="rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-300">
                  {switchErr}
                </div>
              )}

              <div className="space-y-3 text-sm">
                <div>
                  <span className="text-xs text-slate-400">换源类型</span>
                  <div className="mt-1.5 grid grid-cols-2 gap-2">
                    <button
                      type="button"
                      onClick={() => setSwitchSourceType('web')}
                      className={`rounded-xl border px-3 py-2 text-left text-xs transition ${
                        switchSourceType === 'web'
                          ? 'border-emerald-500 bg-emerald-500/15 text-white'
                          : 'border-slate-800 bg-slate-950/60 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                      }`}
                    >
                      <p className="font-semibold">新番 / 老番常规换源</p>
                      <p className="mt-0.5 text-[11px] opacity-80">
                        切换锁定字幕组并替换全季旧源（支持单集与合集）
                      </p>
                    </button>
                    <button
                      type="button"
                      onClick={() => setSwitchSourceType('bd')}
                      className={`rounded-xl border px-3 py-2 text-left text-xs transition ${
                        switchSourceType === 'bd'
                          ? 'border-fuchsia-500 bg-fuchsia-500/15 text-white'
                          : 'border-slate-800 bg-slate-950/60 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                      }`}
                    >
                      <p className="font-semibold">BD 全集换源</p>
                      <p className="mt-0.5 text-[11px] opacity-80">
                        指定目标 BD 压制组，直接替换现有 WEB 或旧 BD
                      </p>
                    </button>
                  </div>
                </div>

                <div>
                  <label className="block">
                    <span className="text-xs text-slate-400">
                      目标发布组 / 字幕组（支持直接输入或点选下方联想候选）
                    </span>
                    <input
                      value={switchTargetSubgroup}
                      onChange={(e) => {
                        setSwitchTargetSubgroup(e.target.value)
                        setSwitchMikanSubgroupId('')
                      }}
                      placeholder={
                        switchSourceType === 'bd'
                          ? '例如 VCB-Studio / Moozzi2 / Snow-Raws（支持拼音筛选）'
                          : '例如 LoliHouse / 桜都字幕组 / 喵萌奶茶屋（支持拼音筛选）'
                      }
                      autoFocus
                      className="mt-1.5 w-full rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-amber-500 focus:outline-none"
                    />
                  </label>
                  {(series.mikan_subgroups || []).length > 0 && (
                    <div className="mt-2 rounded-xl border border-orange-500/30 bg-orange-950/20 p-2">
                      <p className="mb-1.5 flex items-center gap-1 text-[11px] font-medium text-orange-300">
                        <Rss className="h-3 w-3" /> 该番在 Mikan 上实际有发布的字幕组（点击自动锁定专属 RSS）：
                      </p>
                      <div className="flex max-h-28 flex-wrap gap-1.5 overflow-y-auto">
                        {(series.mikan_subgroups || []).map((sg) => {
                          const active =
                            switchMikanSubgroupId === sg.id ||
                            switchTargetSubgroup.trim().toLowerCase() === sg.name.toLowerCase()
                          return (
                            <button
                              key={sg.id}
                              type="button"
                              onClick={() => {
                                setSwitchTargetSubgroup(sg.name)
                                setSwitchMikanSubgroupId(sg.id)
                              }}
                              className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs transition ${
                                active
                                  ? 'bg-orange-500 font-semibold text-slate-950'
                                  : 'bg-slate-800/90 text-orange-100 hover:bg-slate-700'
                              }`}
                            >
                              <span>{sg.name}</span>
                              <span
                                className={`text-[10px] ${
                                  active ? 'text-slate-900/80' : 'text-orange-300/70'
                                }`}
                              >
                                #{sg.id}
                              </span>
                            </button>
                          )
                        })}
                      </div>
                    </div>
                  )}
                  {switchSubgroupMatches.length > 0 && (
                    <div className="mt-2 flex max-h-32 flex-wrap gap-1.5 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/60 p-2">
                      {switchSubgroupMatches.map((item) => {
                        const active =
                          switchTargetSubgroup.trim().toLowerCase() === item.value.toLowerCase()
                        return (
                          <button
                            key={item.value}
                            type="button"
                            onClick={() => setSwitchTargetSubgroup(item.value)}
                            className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs transition ${
                              active
                                ? 'bg-amber-500 text-slate-950 font-semibold'
                                : 'bg-slate-800/90 text-slate-200 hover:bg-slate-700'
                            }`}
                          >
                            <span>{item.value}</span>
                            {item.badge && (
                              <span
                                className={`text-[10px] ${
                                  active ? 'text-slate-900/80' : 'text-slate-400'
                                }`}
                              >
                                {item.badge}
                              </span>
                            )}
                          </button>
                        )
                      })}
                    </div>
                  )}
                </div>

                <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs text-slate-200">
                  <input
                    type="checkbox"
                    checked={switchSearchNow}
                    onChange={(e) => setSwitchSearchNow(e.target.checked)}
                    className="h-4 w-4 rounded accent-amber-500"
                  />
                  <span>保存锁定规则后立即搜索并推送换源下载</span>
                </label>

                <p className="text-[11px] leading-relaxed text-slate-400">
                  换源会自动更改该番剧的锁定字幕组，并采用无损洗版机制：新源下载并入库成功后自动覆盖旧视频、清理旧同名外挂字幕（及旧 qB 种子）；目标组暂未更新的集数会保留原文件不受影响。
                </p>
              </div>

              <div className="flex justify-end gap-2 pt-1">
                <button
                  onClick={() => setSwitchModalOpen(false)}
                  disabled={switchSourceMut.isPending}
                  className="rounded-lg border border-slate-700 px-4 py-1.5 text-sm text-slate-300 hover:bg-slate-800 disabled:opacity-50"
                >
                  取消
                </button>
                <button
                  onClick={() => {
                    const grp = switchTargetSubgroup.trim()
                    if (!grp) {
                      setSwitchErr('请先输入或选择一个目标发布组')
                      return
                    }
                    setSwitchErr('')
                    switchSourceMut.mutate({
                      seriesId: series.id,
                      target_subgroup: grp,
                      source_type: switchSourceType,
                      mikan_subgroup_id: switchMikanSubgroupId,
                      search_now: switchSearchNow,
                    })
                  }}
                  disabled={!switchTargetSubgroup.trim() || switchSourceMut.isPending}
                  className="rounded-lg bg-amber-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-amber-500 disabled:opacity-50"
                >
                  {switchSourceMut.isPending
                    ? '正在切换并搜索...'
                    : switchSearchNow
                      ? '确认换源并立即搜索'
                      : '仅更新锁定发布组'}
                </button>
              </div>
            </div>
          </div>
        )}
      </div>
    )
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">我的动画库</h1>
          <p className="text-sm text-slate-400">
            共订阅 {list.length} 部作品
            {activeFilterChips.length > 0 ? ` · 当前筛选命中 ${filteredList.length} 部` : ''}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {list.length > 0 && !batchDeleteMode && (
            <button
              onClick={() => openScopeModal('verify')}
              disabled={verifyAllFilesMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3.5 py-2 text-xs font-medium text-cyan-200 hover:bg-cyan-500/20 disabled:opacity-50"
              title="按指定范围低 IO 校验库内已入库文件是否完好（带 115 掉挂载保护），丢失则自动重置为缺失并清理去重记录"
            >
              <FileCheck2 className="h-3.5 w-3.5" />
              {verifyAllFilesMut.isPending ? '正在校验文件...' : '校验库内文件'}
            </button>
          )}
          {list.length > 0 && !batchDeleteMode && (
            <button
              onClick={() => openScopeModal('backfill')}
              disabled={searchMissingAllMut.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              title="按指定范围主动搜索 Mikan / DMHY / Nyaa，自动下载已播出但尚未入库的缺失剧集"
            >
              <CloudDownload className="h-3.5 w-3.5" />
              {searchMissingAllMut.isPending ? '正在搜索补全...' : '搜索补全缺失剧集'}
            </button>
          )}
          {list.length > 0 && (
            !batchDeleteMode ? (
              <button
                onClick={enterBatchDeleteMode}
                className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-500/40 bg-indigo-500/10 px-3.5 py-2 text-xs font-medium text-indigo-200 hover:bg-indigo-500/20"
              >
                <CheckSquare className="h-3.5 w-3.5" /> 批量管理
              </button>
            ) : (
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  onClick={handleSelectAllFilteredSeries}
                  className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/50 bg-indigo-500/15 px-3 py-2 text-xs font-medium text-indigo-200 hover:bg-indigo-500/25"
                >
                  <CheckSquare className="h-3.5 w-3.5" />
                  {filteredList.length > 0 && filteredList.every((s) => selectedSeriesIds.has(s.id))
                    ? '取消全选'
                    : `全选 (${filteredList.length})`}
                </button>
                <button
                  onClick={() => openScopeModal('backfill')}
                  disabled={searchMissingAllMut.isPending}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
                >
                  <CloudDownload className="h-3.5 w-3.5" />
                  {searchMissingAllMut.isPending
                    ? '补全中...'
                    : `搜索补全${selectedSeriesIds.size > 0 ? ` (${selectedSeriesIds.size})` : ''}`}
                </button>
                <button
                  onClick={() => openScopeModal('verify')}
                  disabled={verifyAllFilesMut.isPending}
                  className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/50 bg-cyan-500/15 px-3 py-2 text-xs font-medium text-cyan-200 hover:bg-cyan-500/25 disabled:opacity-40"
                >
                  <FileCheck2 className="h-3.5 w-3.5" />
                  {verifyAllFilesMut.isPending
                    ? '校验中...'
                    : `校验文件${selectedSeriesIds.size > 0 ? ` (${selectedSeriesIds.size})` : ''}`}
                </button>
                <button
                  onClick={() => openScopeModal('mikan')}
                  disabled={batchResolveMikanMut.isPending}
                  className="inline-flex items-center gap-1 rounded-lg border border-orange-500/50 bg-orange-500/15 px-3 py-2 text-xs font-medium text-orange-200 hover:bg-orange-500/25 disabled:opacity-40"
                  title="通过 Bangumi ID 双向核验，批量自动绑定 Mikan 专属 RSS 与字幕组列表"
                >
                  <Rss className="h-3.5 w-3.5" />
                  {batchResolveMikanMut.isPending
                    ? '绑定中...'
                    : `绑定 Mikan${selectedSeriesIds.size > 0 ? ` (${selectedSeriesIds.size})` : ''}`}
                </button>
                <button
                  onClick={openBatchEditModal}
                  disabled={selectedSeriesIds.size === 0 || batchUpdateMut.isPending}
                  className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-medium text-white hover:bg-indigo-500 disabled:opacity-40"
                >
                  <Edit3 className="h-3.5 w-3.5" /> 修改配置
                  {selectedSeriesIds.size > 0 ? ` (${selectedSeriesIds.size})` : ''}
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
        </div>
      </div>

      {libNotice && (
        <div className="rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-4 py-2.5 text-sm text-indigo-200 space-y-2">
          <div className="flex items-center justify-between gap-2">
            <span>{libNotice}</span>
            <button
              onClick={() => {
                setLibNotice('')
                setMissingGrabbedList([])
              }}
              className="text-indigo-300 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          {missingGrabbedList.length > 0 && (
            <div className="max-h-36 space-y-1 overflow-y-auto border-t border-indigo-500/20 pt-2 text-xs text-slate-200">
              {missingGrabbedList.map((g, idx) => (
                <div key={`${g.series_title}-${g.episode_key}-${idx}`} className="flex items-center justify-between gap-2">
                  <span className="truncate">
                    <strong className="text-emerald-300">[{g.series_title}]</strong>{' '}
                    <span className="font-mono text-indigo-300">
                      {typeof g.episode_key === 'number' ? `EP${g.episode_key}` : g.episode_key}
                    </span>{' '}
                    {g.title}
                  </span>
                  <span className="shrink-0 uppercase text-slate-400">{g.indexer}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {list.length === 0 ? (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-800 bg-slate-900/30 py-20 text-center">
          <Film className="mb-3 h-10 w-10 text-slate-600" />
          <p className="text-slate-300">动画库还是空的</p>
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
                <Select
                  value={libSort}
                  onChange={(e) => setLibSort(e.target.value)}
                  className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200"
                >
                  <option value="updated_desc">排序：最近更新</option>
                  <option value="air_date_desc">排序：最新放送</option>
                  <option value="score_desc">排序：评分最高</option>
                  <option value="progress_desc">排序：入库进度</option>
                  <option value="title_asc">排序：标题 A-Z</option>
                </Select>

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
                  <span className="inline-flex w-[5.25rem] shrink-0 items-center gap-1.5 whitespace-nowrap text-slate-400">
                    <SlidersHorizontal className="h-3.5 w-3.5 shrink-0" /> 追更状态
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
                    <Select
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
                    </Select>
                  )}
                </div>

                {/* BD / Quality Filter Row */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex w-[5.25rem] shrink-0 items-center gap-1.5 whitespace-nowrap text-slate-400">
                    <Disc3 className="h-3.5 w-3.5 shrink-0" /> 画质/BD
                  </span>
                  <div className="flex flex-wrap gap-1">
                    {(
                      [
                        { id: '', label: '全部画质' },
                        { id: 'bd_completed', label: 'BD 终版' },
                        { id: 'bd_upgradable', label: 'BD 可升阶' },
                        { id: 'bd_searching', label: '待洗 BD' },
                        { id: 'bd_prefer', label: '优先 BD' },
                        { id: 'bd_only', label: '老番仅等 BD' },
                        { id: 'web_only', label: '仅 WEB' },
                      ] as const
                    ).map((st) => (
                      <button
                        key={st.id || 'all-bd'}
                        onClick={() => setFilterBdStatus(st.id)}
                        className={`rounded-lg px-2.5 py-1 ${
                          filterBdStatus === st.id
                            ? 'bg-fuchsia-600 text-white'
                            : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                        }`}
                      >
                        {st.label}
                      </button>
                    ))}
                  </div>
                </div>

                {/* Row 2: Broadcast Time */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex w-[5.25rem] shrink-0 items-center gap-1.5 whitespace-nowrap text-slate-400">
                    <Calendar className="h-3.5 w-3.5 shrink-0" /> 放送时间
                  </span>
                  <Select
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
                  </Select>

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

                  <Select
                    value={filterWeekday}
                    onChange={(e) => setFilterWeekday(Number(e.target.value))}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
                  >
                    {WEEKDAYS.map((w) => (
                      <option key={w.id} value={w.id}>
                        {w.label}
                      </option>
                    ))}
                  </Select>
                </div>

                {/* Row 3: Region, Platform & Score */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex w-[5.25rem] shrink-0 items-center gap-1.5 whitespace-nowrap text-slate-400">
                    <Globe className="h-3.5 w-3.5 shrink-0" /> 地区类型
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

                  <Select
                    value={filterMinScore}
                    onChange={(e) => setFilterMinScore(Number(e.target.value))}
                    className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
                  >
                    <option value={0}>全部评分</option>
                    <option value={7.0}>评分 ≥ 7.0</option>
                    <option value={7.5}>评分 ≥ 7.5</option>
                    <option value={8.0}>评分 ≥ 8.0</option>
                    <option value={8.5}>评分 ≥ 8.5</option>
                  </Select>
                </div>

                {/* Row 4: Studio */}
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex w-[5.25rem] shrink-0 items-center gap-1.5 whitespace-nowrap text-slate-400">
                    <Building2 className="h-3.5 w-3.5 shrink-0" /> 制作公司
                  </span>
                  <SearchableSelect
                    value={filterStudio}
                    onChange={setFilterStudio}
                    options={libraryFacets.studios.map((st) => ({
                      value: st.name,
                      label: st.name,
                      badge: `${st.count}`,
                    }))}
                    allowCustom
                    emptyOptionLabel={`全部制作公司 (${libraryFacets.studios.length})`}
                    placeholder="选择或输入制作公司筛选..."
                    customActionPrefix="按制作公司筛选"
                    emptyResultText="无匹配制作公司，回车直接按输入筛选"
                    className="w-72 max-w-full"
                  />
                </div>

                {/* Row 5: Tags */}
                {libraryFacets.tags.length > 0 && (
                  <div className="flex flex-wrap items-start gap-2">
                    <span className="mt-1 inline-flex w-[5.25rem] shrink-0 items-center gap-1.5 whitespace-nowrap text-slate-400">
                      <Tag className="h-3.5 w-3.5 shrink-0" /> 库内标签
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
                        {(() => {
                          const bdBadge = getBdBadge(item)
                          if (!bdBadge) return null
                          return (
                            <span
                              className={`rounded-md px-1.5 py-0.5 text-[10px] font-semibold backdrop-blur ${bdBadge.cls}`}
                            >
                              {bdBadge.label}
                            </span>
                          )
                        })()}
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

      {deleteConfirmModal}

      {/* Batch Edit Configuration Modal (does NOT close on outside backdrop click) */}
      {batchEditModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md space-y-4 rounded-2xl border border-slate-700 bg-slate-900 p-6">
            <div>
              <h3 className="text-lg font-bold text-white">
                批量修改配置（已选 {selectedSeriesIds.size} 部作品）
              </h3>
              <p className="mt-0.5 text-xs text-slate-400">
                仅修改下方你主动选择的项，留空项将保持各番剧原有设置不变
              </p>
            </div>

            {batchEditErr && (
              <div className="rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-300">
                {batchEditErr}
              </div>
            )}

            <div className="space-y-3 text-sm">
              <label className="block">
                <span className="text-xs text-slate-400">一键套用订阅预设（覆盖下载器 / 字幕组 / BD 设置）</span>
                <Select
                  value={batchEditPresetId}
                  onChange={(e) => setBatchEditPresetId(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-indigo-500/40 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">（不套用预设）</option>
                  {(presetsQuery.data || []).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </Select>
              </label>

              <div className="grid grid-cols-2 gap-3">
                <label className="block">
                  <span className="text-xs text-slate-400">追更开关</span>
                  <Select
                    value={batchEditMonitored}
                    onChange={(e) => setBatchEditMonitored(e.target.value as '' | 'true' | 'false')}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-white"
                  >
                    <option value="">保持不变</option>
                    <option value="true">开启追更</option>
                    <option value="false">暂停追更</option>
                  </Select>
                </label>

                <label className="block">
                  <span className="text-xs text-slate-400">下载途径</span>
                  <Select
                    value={batchEditDownloader}
                    onChange={(e) => setBatchEditDownloader(e.target.value as '' | 'p115' | 'qbittorrent')}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-white"
                  >
                    <option value="">保持不变</option>
                    <option value="p115">115 云端离线</option>
                    <option value="qbittorrent">qBittorrent (BT)</option>
                  </Select>
                </label>
              </div>

              <label className="block">
                <span className="text-xs text-slate-400">追更与 BD 洗版模式</span>
                <Select
                  value={batchEditMode}
                  onChange={(e) => {
                    const m = e.target.value as '' | SubscribeMode
                    setBatchEditMode(m)
                    if (
                      (m === 'web_and_bd' || m === 'bd_prefer' || m === 'bd_only') &&
                      !batchEditBdRuleId &&
                      (bdRulesQuery.data || [])[0]
                    ) {
                      setBatchEditBdRuleId(String((bdRulesQuery.data || [])[0].id))
                    } else if (m === 'web_only') {
                      setBatchEditBdRuleId('__clear__')
                    }
                  }}
                  className="mt-1 w-full rounded-lg border border-fuchsia-500/40 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">保持不变</option>
                  <option value="web_only">仅追更 WEB（关闭 BD 洗版）</option>
                  <option value="web_and_bd">追更 WEB + 完结后自动洗 BD 全集</option>
                  <option value="bd_prefer">老番优选：优先 BD 全集，无 BD 时回退 WEB</option>
                  <option value="bd_only">老番收藏：跳过 WEB，仅等 BD 全集</option>
                </Select>
              </label>

              <label className="block">
                <span className="text-xs text-slate-400">绑定 BD 洗版规则</span>
                <Select
                  value={batchEditBdRuleId}
                  onChange={(e) => setBatchEditBdRuleId(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-fuchsia-500/40 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">保持不变</option>
                  <option value="__clear__">解除 BD 洗版规则绑定</option>
                  {(bdRulesQuery.data || []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </Select>
              </label>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setBatchEditModalOpen(false)}
                disabled={batchUpdateMut.isPending}
                className="rounded-lg border border-slate-700 px-4 py-1.5 text-sm text-slate-300 hover:bg-slate-800"
              >
                取消
              </button>
              <button
                onClick={handleConfirmBatchEdit}
                disabled={batchUpdateMut.isPending}
                className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
              >
                {batchUpdateMut.isPending
                  ? '应用中...'
                  : `应用到已选 (${selectedSeriesIds.size})`}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Batch Backfill / Verify Scope Selection Modal */}
      {scopeModalAction && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="w-full max-w-lg space-y-4 rounded-2xl border border-slate-700 bg-slate-900 p-6">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-start gap-3">
                <div
                  className={`rounded-xl p-2.5 ${
                    scopeModalAction === 'backfill'
                      ? 'bg-emerald-500/15 text-emerald-400'
                      : scopeModalAction === 'mikan'
                        ? 'bg-orange-500/15 text-orange-400'
                        : 'bg-cyan-500/15 text-cyan-400'
                  }`}
                >
                  {scopeModalAction === 'backfill' ? (
                    <CloudDownload className="h-5 w-5" />
                  ) : scopeModalAction === 'mikan' ? (
                    <Rss className="h-5 w-5" />
                  ) : (
                    <FileCheck2 className="h-5 w-5" />
                  )}
                </div>
                <div>
                  <h3 className="text-lg font-bold text-white">
                    {scopeModalAction === 'backfill'
                      ? '批量搜索补全缺失剧集'
                      : scopeModalAction === 'mikan'
                        ? '批量自动绑定 Mikan ID'
                        : '批量校验库内文件'}
                  </h3>
                  <p className="mt-0.5 text-xs text-slate-400">
                    {scopeModalAction === 'backfill'
                      ? '选择需要联网检索资源站并自动推送缺失剧集的动画范围'
                      : scopeModalAction === 'mikan'
                        ? '通过 Mikan 页面内嵌的 Bangumi ID 双向核验并绑定专属 RSS 与可用字幕组列表（已绑定自动跳过）'
                        : '按目录聚合低 IO 校验本地/挂载盘已入库文件是否完好（带掉挂载保护）'}
                  </p>
                </div>
              </div>
              <button
                onClick={() => setScopeModalAction(null)}
                disabled={
                  searchMissingAllMut.isPending ||
                  verifyAllFilesMut.isPending ||
                  batchResolveMikanMut.isPending
                }
                className="text-slate-400 hover:text-white disabled:opacity-40"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="space-y-2 text-sm">
              {(
                [
                  ...(batchDeleteMode || selectedSeriesIds.size > 0
                    ? [
                        {
                          id: 'selected' as const,
                          label: `已勾选的动画 (${selectedSeriesList.length} 部)`,
                          desc: '仅处理你在批量管理中手动勾选的条目',
                          count: selectedSeriesList.length,
                        },
                      ]
                    : []),
                  {
                    id: 'filtered' as const,
                    label: `当前筛选结果 (${filteredList.length} 部)`,
                    desc:
                      activeFilterChips.length > 0
                        ? `命中当前筛选：${activeFilterChips.map((c) => c.label).slice(0, 3).join(' · ')}`
                        : '当前未设置额外筛选，等同于全部列表',
                    count: filteredList.length,
                  },
                  {
                    id: 'incomplete' as const,
                    label: `尚未入库完的动画 (${incompleteSeriesList.length} 部)`,
                    desc: '仅包含存在缺失剧集或尚未入库的作品',
                    count: incompleteSeriesList.length,
                  },
                  {
                    id: 'monitored' as const,
                    label: `全部追更中的动画 (${monitoredSeriesList.length} 部)`,
                    desc: '包含所有开启了自动追更监控的作品（跳过已暂停）',
                    count: monitoredSeriesList.length,
                  },
                  {
                    id: 'all' as const,
                    label: `全库所有动画 (${list.length} 部)`,
                    desc: '对动画库内全部订阅条目执行操作（含已暂停追更）',
                    count: list.length,
                  },
                ] as const
              ).map((opt) => {
                const disabledOpt = opt.count === 0
                return (
                  <label
                    key={opt.id}
                    className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 transition ${
                      disabledOpt
                        ? 'cursor-not-allowed border-slate-800/60 bg-slate-950/30 opacity-50'
                        : actionScope === opt.id
                          ? scopeModalAction === 'backfill'
                            ? 'border-emerald-500 bg-emerald-500/10'
                            : scopeModalAction === 'mikan'
                              ? 'border-orange-500 bg-orange-500/10'
                              : 'border-cyan-500 bg-cyan-500/10'
                          : 'border-slate-800 bg-slate-950/60 hover:border-slate-700'
                    }`}
                  >
                    <input
                      type="radio"
                      name="library_action_scope"
                      checked={actionScope === opt.id}
                      disabled={disabledOpt}
                      onChange={() => setActionScope(opt.id)}
                      className="mt-0.5 accent-indigo-500"
                    />
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-white">{opt.label}</p>
                      <p className="mt-0.5 text-xs text-slate-400">{opt.desc}</p>
                    </div>
                  </label>
                )
              })}
            </div>

            {scopeTargetSeries.length > 0 && (
              <div className="max-h-24 overflow-y-auto rounded-xl border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs text-slate-300">
                <span className="text-slate-500">将处理：</span>
                {scopeTargetSeries
                  .slice(0, 10)
                  .map((s) => s.title)
                  .join('、')}
                {scopeTargetSeries.length > 10 && ` … 等共 ${scopeTargetSeries.length} 部`}
              </div>
            )}

            <div className="flex justify-end gap-2 pt-1">
              <button
                onClick={() => setScopeModalAction(null)}
                disabled={
                  searchMissingAllMut.isPending ||
                  verifyAllFilesMut.isPending ||
                  batchResolveMikanMut.isPending
                }
                className="rounded-lg border border-slate-700 px-4 py-1.5 text-sm text-slate-300 hover:bg-slate-800 disabled:opacity-50"
              >
                取消
              </button>
              <button
                onClick={handleConfirmScopeAction}
                disabled={
                  scopeTargetSeries.length === 0 ||
                  searchMissingAllMut.isPending ||
                  verifyAllFilesMut.isPending ||
                  batchResolveMikanMut.isPending
                }
                className={`rounded-lg px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50 ${
                  scopeModalAction === 'backfill'
                    ? 'bg-emerald-600 hover:bg-emerald-500'
                    : scopeModalAction === 'mikan'
                      ? 'bg-orange-600 hover:bg-orange-500'
                      : 'bg-cyan-600 hover:bg-cyan-500'
                }`}
              >
                {scopeModalAction === 'backfill'
                  ? searchMissingAllMut.isPending
                    ? '正在搜索补全...'
                    : `开始搜索补全 (${scopeTargetSeries.length} 部)`
                  : scopeModalAction === 'mikan'
                    ? batchResolveMikanMut.isPending
                      ? '正在批量绑定 Mikan...'
                      : `开始绑定 Mikan (${scopeTargetSeries.length} 部)`
                    : verifyAllFilesMut.isPending
                      ? '正在校验文件...'
                      : `开始校验文件 (${scopeTargetSeries.length} 部)`}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
