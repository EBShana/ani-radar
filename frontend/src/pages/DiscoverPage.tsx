import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Building2,
  Calendar,
  Check,
  CheckCircle2,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  Database,
  ExternalLink,
  Filter,
  Globe,
  Image as ImageIcon,
  Pause,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Square,
  Star,
  Tag,
  Tv,
  X,
} from 'lucide-react'
import { api, type BgmSubject, type SubscribeMode } from '../api'
import { useFeedback } from '../components/FeedbackProvider'
import { SearchableSelect } from '../components/SearchableSelect'
import { Select } from '../components/Select'
import { TagListInput } from '../components/TagListInput'
import {
  COMMON_EXCLUDE_SUGGESTIONS,
  useSubgroupSuggestions,
} from '../hooks/useSubgroupSuggestions'

const SEASONS = [
  { id: '', label: '全部季度' },
  { id: 'winter', label: '1月冬' },
  { id: 'spring', label: '4月春' },
  { id: 'summer', label: '7月夏' },
  { id: 'fall', label: '10月秋' },
]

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
const PAGE_SIZE_STORAGE_KEY = 'ani_radar_discover_page_size'
const DISCOVER_FILTERS_STORAGE_KEY = 'ani_radar_discover_filters_v1'
const ALLOWED_PAGE_SIZES = [64, 128, 200] as const

interface SavedDiscoverFilters {
  q: string
  year: string
  season: string
  weekday: number
  platform: string
  region: string
  studio: string
  tag: string
  minScore: number
  hideNsfw: boolean
  hideSubscribed: boolean
  sort: string
  showFilters: boolean
}

const DEFAULT_DISCOVER_FILTERS: SavedDiscoverFilters = {
  q: '',
  year: '',
  season: '',
  weekday: 0,
  platform: '',
  region: '',
  studio: '',
  tag: '',
  minScore: 0,
  hideNsfw: true,
  hideSubscribed: false,
  sort: 'air_date_desc',
  showFilters: true,
}

function loadSavedDiscoverFilters(): SavedDiscoverFilters {
  try {
    const raw = localStorage.getItem(DISCOVER_FILTERS_STORAGE_KEY)
    if (!raw) return DEFAULT_DISCOVER_FILTERS
    const parsed = JSON.parse(raw) as Partial<SavedDiscoverFilters>
    return {
      q: typeof parsed.q === 'string' ? parsed.q : '',
      year: typeof parsed.year === 'string' ? parsed.year : '',
      season: typeof parsed.season === 'string' ? parsed.season : '',
      weekday: typeof parsed.weekday === 'number' ? parsed.weekday : 0,
      platform: typeof parsed.platform === 'string' ? parsed.platform : '',
      region: typeof parsed.region === 'string' ? parsed.region : '',
      studio: typeof parsed.studio === 'string' ? parsed.studio : '',
      tag: typeof parsed.tag === 'string' ? parsed.tag : '',
      minScore: typeof parsed.minScore === 'number' ? parsed.minScore : 0,
      hideNsfw: typeof parsed.hideNsfw === 'boolean' ? parsed.hideNsfw : true,
      hideSubscribed: typeof parsed.hideSubscribed === 'boolean' ? parsed.hideSubscribed : false,
      sort: typeof parsed.sort === 'string' ? parsed.sort : 'air_date_desc',
      showFilters: typeof parsed.showFilters === 'boolean' ? parsed.showFilters : true,
    }
  } catch {
    return DEFAULT_DISCOVER_FILTERS
  }
}

function loadSavedPageSize(): number {
  try {
    const raw = Number(localStorage.getItem(PAGE_SIZE_STORAGE_KEY))
    if (ALLOWED_PAGE_SIZES.includes(raw as (typeof ALLOWED_PAGE_SIZES)[number])) {
      return raw
    }
  } catch {
    // ignore storage errors
  }
  return 64
}

function buildPageNumbers(current: number, total: number): Array<number | 'ellipsis'> {
  if (total <= 7) {
    return Array.from({ length: total }, (_, i) => i + 1)
  }
  const pages: Array<number | 'ellipsis'> = [1]
  if (current > 3) pages.push('ellipsis')
  const start = Math.max(2, current - 1)
  const end = Math.min(total - 1, current + 1)
  for (let p = start; p <= end; p++) pages.push(p)
  if (current < total - 2) pages.push('ellipsis')
  pages.push(total)
  return pages
}

export function DiscoverPage({
  onOpenSeries,
}: {
  onOpenSeries?: (seriesId: number) => void
} = {}) {
  const qc = useQueryClient()
  const { toast } = useFeedback()

  // Filter & Pagination state (restored from localStorage)
  const [initialFilters] = useState<SavedDiscoverFilters>(loadSavedDiscoverFilters)
  const [searchInput, setSearchInput] = useState(initialFilters.q)
  const [q, setQ] = useState(initialFilters.q)
  const [year, setYear] = useState(initialFilters.year)
  const [season, setSeason] = useState(initialFilters.season)
  const [weekday, setWeekday] = useState<number>(initialFilters.weekday)
  const [platform, setPlatform] = useState(initialFilters.platform)
  const [region, setRegion] = useState(initialFilters.region)
  const [studio, setStudio] = useState(initialFilters.studio)
  const [tag, setTag] = useState(initialFilters.tag)
  const [tagInput, setTagInput] = useState(initialFilters.tag)
  const [minScore, setMinScore] = useState<number>(initialFilters.minScore)
  const [hideNsfw, setHideNsfw] = useState(initialFilters.hideNsfw)
  const [hideSubscribed, setHideSubscribed] = useState(initialFilters.hideSubscribed)
  const [sort, setSort] = useState(initialFilters.sort)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState<number>(loadSavedPageSize)
  const [jumpInput, setJumpInput] = useState('')
  const [showFilters, setShowFilters] = useState(initialFilters.showFilters)

  useEffect(() => {
    try {
      const payload: SavedDiscoverFilters = {
        q,
        year,
        season,
        weekday,
        platform,
        region,
        studio,
        tag,
        minScore,
        hideNsfw,
        hideSubscribed,
        sort,
        showFilters,
      }
      localStorage.setItem(DISCOVER_FILTERS_STORAGE_KEY, JSON.stringify(payload))
    } catch {
      // ignore storage errors
    }
  }, [q, year, season, weekday, platform, region, studio, tag, minScore, hideNsfw, hideSubscribed, sort, showFilters])

  // Batch subscribe selection mode
  const [batchMode, setBatchMode] = useState(false)
  const [selectedIds, setSelectedIds] = useState<Set<number>>(() => new Set())
  const [selectingAllPages, setSelectingAllPages] = useState(false)
  const [batchModalOpen, setBatchModalOpen] = useState(false)
  const [batchPresetId, setBatchPresetId] = useState<string>('')
  const [batchSubscribeMode, setBatchSubscribeMode] = useState<SubscribeMode>('web_only')
  const [batchBdRuleId, setBatchBdRuleId] = useState<string>('')
  const [batchSubgroups, setBatchSubgroups] = useState<string[]>([])
  const [batchFallbackSubgroups, setBatchFallbackSubgroups] = useState<string[]>([])
  const [batchAllowAnyFallback, setBatchAllowAnyFallback] = useState(false)
  const [batchPreferBatch, setBatchPreferBatch] = useState(false)
  const [batchExcludeKws, setBatchExcludeKws] = useState<string[]>([])
  const [batchErr, setBatchErr] = useState('')

  // Modals & notifications
  const [detailId, setDetailId] = useState<number | null>(null)
  const [modalSubject, setModalSubject] = useState<BgmSubject | null>(null)
  const [selectedPresetId, setSelectedPresetId] = useState<string>('')
  const [subscribeMode, setSubscribeMode] = useState<SubscribeMode>('web_only')
  const [bdRuleId, setBdRuleId] = useState<string>('')
  const [tmdbId, setTmdbId] = useState('')
  const [subSeason, setSubSeason] = useState('1')
  const [subgroups, setSubgroups] = useState<string[]>([])
  const [fallbackSubgroups, setFallbackSubgroups] = useState<string[]>([])
  const [allowAnyFallback, setAllowAnyFallback] = useState(false)
  const [preferBatch, setPreferBatch] = useState(false)
  const [excludeKws, setExcludeKws] = useState<string[]>([])
  const [subErr, setSubErr] = useState('')
  const [notice, setNotice] = useState('')

  const presetsQuery = useQuery({
    queryKey: ['presets'],
    queryFn: api.listPresets,
  })

  const bdRulesQuery = useQuery({
    queryKey: ['bd-rules'],
    queryFn: api.listBdRules,
  })

  const webSubgroupSuggestions = useSubgroupSuggestions('web')

  const facetsQuery = useQuery({
    queryKey: ['catalog-facets'],
    queryFn: api.getCatalogFacets,
    staleTime: 60_000,
  })

  const crawlerQuery = useQuery({
    queryKey: ['cover-crawler-status'],
    queryFn: api.getCoverCrawlerStatus,
    refetchInterval: 4000,
  })

  const browseParams = useMemo(
    () => ({
      q,
      year,
      season,
      weekday: weekday || null,
      platform,
      studio,
      region,
      tag,
      min_score: minScore || null,
      hide_nsfw: hideNsfw,
      hide_subscribed: hideSubscribed,
      sort,
      page,
      page_size: pageSize,
    }),
    [q, year, season, weekday, platform, studio, region, tag, minScore, hideNsfw, hideSubscribed, sort, page, pageSize],
  )

  const browseQuery = useQuery({
    queryKey: ['catalog-browse', browseParams],
    queryFn: () => api.browseCatalog(browseParams),
    placeholderData: (prev) => prev,
    // Gently refresh visible page every 4s while any card on this page lacks a cover and crawler is active
    refetchInterval: (query) => {
      const items = query.state.data?.items || []
      const hasMissing = items.some((it) => !it.cover_url)
      return hasMissing && crawlerQuery.data?.running ? 4000 : false
    },
  })

  const detailQuery = useQuery({
    queryKey: ['subject-detail', detailId],
    queryFn: () => api.getSubjectDetail(detailId!),
    enabled: detailId !== null,
  })

  const syncCalMut = useMutation({
    mutationFn: api.syncCalendar,
    onSuccess: (res) => {
      setNotice(`已同步 Bangumi ${res.days} 天当季放送表`)
      qc.invalidateQueries({ queryKey: ['catalog-browse'] })
      qc.invalidateQueries({ queryKey: ['catalog-facets'] })
      qc.invalidateQueries({ queryKey: ['cover-crawler-status'] })
    },
    onError: (e) => setNotice(`同步失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const syncArchiveMut = useMutation({
    mutationFn: () => api.syncArchive(false),
    onSuccess: (res) => {
      setNotice(res.message || 'Archive 后台同步已启动')
    },
    onError: (e) => setNotice(`启动失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const reindexMut = useMutation({
    mutationFn: api.reindexLocalArchive,
    onSuccess: (res) => {
      setNotice(res.message)
      setTimeout(() => {
        qc.invalidateQueries({ queryKey: ['catalog-facets'] })
        qc.invalidateQueries({ queryKey: ['catalog-browse'] })
      }, 5000)
    },
    onError: (e) => setNotice(`重索引失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const toggleCrawlerMut = useMutation({
    mutationFn: (running: boolean) => (running ? api.stopCoverCrawler() : api.startCoverCrawler()),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['cover-crawler-status'] }),
  })

  const resetNoneCrawlerMut = useMutation({
    mutationFn: (onlyNsfw: boolean) => api.resetNoCoverCrawler(onlyNsfw),
    onSuccess: (res) => {
      setNotice(`已重置 ${res.reset_count} 部无图条目，后台封面爬虫已继续补图`)
      qc.invalidateQueries({ queryKey: ['cover-crawler-status'] })
    },
    onError: (e) => setNotice(`重置失败: ${e instanceof Error ? e.message : String(e)}`),
  })

  const subscribeMut = useMutation({
    mutationFn: api.subscribeSeries,
    onSuccess: (s) => {
      setModalSubject(null)
      setDetailId(null)
      setTmdbId('')
      setSubSeason('1')
      setSubErr('')
      const msg = `已订阅「${s.title}」(BGM #${s.bangumi_id})`
      setNotice(msg)
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['catalog-browse'] })
    },
    onError: (e) => {
      const msg = `订阅失败: ${e instanceof Error ? e.message : String(e)}`
      setSubErr(msg)
      toast.error(msg)
    },
  })

  const batchSubscribeMut = useMutation({
    mutationFn: api.batchSubscribeSeries,
    onSuccess: (res) => {
      setBatchModalOpen(false)
      setBatchMode(false)
      setSelectedIds(new Set())
      setBatchErr('')
      const parts = [`批量订阅完成：新增 ${res.subscribed_count} 部`]
      if (res.skipped_count > 0) parts.push(`跳过已订阅 ${res.skipped_count} 部`)
      if (res.failed_count > 0) parts.push(`失败 ${res.failed_count} 部`)
      const msg = parts.join('，')
      setNotice(msg)
      toast.success(msg)
      qc.invalidateQueries({ queryKey: ['series'] })
      qc.invalidateQueries({ queryKey: ['catalog-browse'] })
    },
    onError: (e) => {
      const msg = `批量订阅失败: ${e instanceof Error ? e.message : String(e)}`
      setBatchErr(msg)
      toast.error(msg)
    },
  })

  function handleChangePageSize(nextSize: number) {
    setPageSize(nextSize)
    setPage(1)
    try {
      localStorage.setItem(PAGE_SIZE_STORAGE_KEY, String(nextSize))
    } catch {
      // ignore storage errors
    }
  }

  function changeFilter<T>(setter: (v: T) => void, val: T) {
    setter(val)
    setPage(1)
  }

  function resetAllFilters() {
    setSearchInput('')
    setQ('')
    setYear('')
    setSeason('')
    setWeekday(0)
    setPlatform('')
    setRegion('')
    setStudio('')
    setTag('')
    setTagInput('')
    setMinScore(0)
    setHideNsfw(true)
    setHideSubscribed(false)
    setSort('air_date_desc')
    setPage(1)
  }

  function goToPage(nextPage: number) {
    const totalPages = browseQuery.data?.total_pages || 1
    const clamped = Math.max(1, Math.min(totalPages, nextPage))
    setPage(clamped)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  function applyPresetToModal(presetIdStr: string) {
    setSelectedPresetId(presetIdStr)
    const preset = (presetsQuery.data || []).find((p) => String(p.id) === presetIdStr)
    if (preset) {
      setSubgroups([...(preset.preferred_subgroups || [])])
      setFallbackSubgroups([...(preset.fallback_subgroups || [])])
      setAllowAnyFallback(Boolean(preset.allow_any_fallback))
      setPreferBatch(Boolean(preset.prefer_batch))
      setExcludeKws([...(preset.exclude_keywords || [])])
      setSubscribeMode(preset.subscribe_mode || 'web_only')
      setBdRuleId(preset.bd_upgrade_rule_id ? String(preset.bd_upgrade_rule_id) : '')
    } else {
      setSubgroups([])
      setFallbackSubgroups([])
      setAllowAnyFallback(false)
      setPreferBatch(false)
      setExcludeKws([])
      setSubscribeMode('web_only')
      setBdRuleId('')
    }
  }

  function applyPresetToBatchModal(presetIdStr: string) {
    setBatchPresetId(presetIdStr)
    const preset = (presetsQuery.data || []).find((p) => String(p.id) === presetIdStr)
    if (preset) {
      setBatchSubgroups([...(preset.preferred_subgroups || [])])
      setBatchFallbackSubgroups([...(preset.fallback_subgroups || [])])
      setBatchAllowAnyFallback(Boolean(preset.allow_any_fallback))
      setBatchPreferBatch(Boolean(preset.prefer_batch))
      setBatchExcludeKws([...(preset.exclude_keywords || [])])
      setBatchSubscribeMode(preset.subscribe_mode || 'web_only')
      setBatchBdRuleId(preset.bd_upgrade_rule_id ? String(preset.bd_upgrade_rule_id) : '')
    } else {
      setBatchSubgroups([])
      setBatchFallbackSubgroups([])
      setBatchAllowAnyFallback(false)
      setBatchPreferBatch(false)
      setBatchExcludeKws([])
      setBatchSubscribeMode('web_only')
      setBatchBdRuleId('')
    }
  }

  function openSubscribeModal(sub: BgmSubject) {
    setSubErr('')
    const presets = presetsQuery.data || []
    const def = presets.find((p) => p.is_default) || presets[0]
    if (def) {
      applyPresetToModal(String(def.id))
    } else {
      applyPresetToModal('')
    }
    setModalSubject(sub)
  }

  function enterBatchMode() {
    setBatchMode(true)
    setSelectedIds(new Set())
  }

  function exitBatchMode() {
    setBatchMode(false)
    setSelectedIds(new Set())
    setBatchModalOpen(false)
    setBatchErr('')
  }

  function toggleSelectSubject(sub: BgmSubject) {
    if (sub.subscribed) return
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (next.has(sub.id)) {
        next.delete(sub.id)
      } else {
        next.add(sub.id)
      }
      return next
    })
  }

  function handleSelectAllCurrentPage() {
    const selectableIds = subjects.filter((s) => !s.subscribed).map((s) => s.id)
    if (selectableIds.length === 0) return
    const allSelected = selectableIds.every((id) => selectedIds.has(id))
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (allSelected) {
        selectableIds.forEach((id) => next.delete(id))
      } else {
        selectableIds.forEach((id) => next.add(id))
      }
      return next
    })
  }

  async function handleSelectAllMatching() {
    setSelectingAllPages(true)
    try {
      const res = await api.browseCatalogIds(browseParams, 1000)
      if (res.ids.length === 0) {
        setNotice('当前筛选条件下没有未订阅的作品')
        return
      }
      const alreadyAll = res.ids.every((id) => selectedIds.has(id))
      if (alreadyAll) {
        setSelectedIds(new Set())
        setNotice('已取消全选')
      } else {
        setSelectedIds(new Set(res.ids))
        if (res.truncated) {
          setNotice(
            `当前筛选共有 ${res.total_unsubscribed.toLocaleString()} 部未订阅作品，已全选前 ${res.ids.length} 部（单次上限 ${res.max_ids} 部）`,
          )
        } else {
          setNotice(`已全选当前筛选的全部 ${res.ids.length} 部未订阅作品`)
        }
      }
    } catch (e) {
      setNotice(`全选全部失败: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setSelectingAllPages(false)
    }
  }

  function openBatchSubscribeModal() {
    if (selectedIds.size === 0) return
    setBatchErr('')
    const presets = presetsQuery.data || []
    const def = presets.find((p) => p.is_default) || presets[0]
    applyPresetToBatchModal(def ? String(def.id) : '')
    setBatchModalOpen(true)
  }

  function handleConfirmBatchSubscribe() {
    if (selectedIds.size === 0) return
    batchSubscribeMut.mutate({
      bangumi_ids: Array.from(selectedIds),
      preset_id: batchPresetId ? Number(batchPresetId) : null,
      season: 1,
      subscribe_mode: batchSubscribeMode,
      bd_upgrade_rule_id: batchSubscribeMode === 'web_only' ? null : batchBdRuleId ? Number(batchBdRuleId) : null,
      filter_rules: {
        preferred_subgroups: batchSubgroups,
        fallback_subgroups: batchFallbackSubgroups,
        allow_any_fallback: batchAllowAnyFallback,
        prefer_batch: batchPreferBatch,
        exclude_keywords: batchExcludeKws,
      },
    })
  }

  function handleConfirmSubscribe() {
    if (!modalSubject) return
    subscribeMut.mutate({
      bangumi_id: modalSubject.id,
      preset_id: selectedPresetId ? Number(selectedPresetId) : null,
      tmdb_id: tmdbId.trim() ? Number(tmdbId.trim()) : null,
      season: Number(subSeason) || 1,
      subscribe_mode: subscribeMode,
      bd_upgrade_rule_id: subscribeMode === 'web_only' ? null : bdRuleId ? Number(bdRuleId) : null,
      filter_rules: {
        preferred_subgroups: subgroups,
        fallback_subgroups: fallbackSubgroups,
        allow_any_fallback: allowAnyFallback,
        prefer_batch: preferBatch,
        exclude_keywords: excludeKws,
      },
    })
  }

  const crawler = crawlerQuery.data
  const processedSubjects =
    crawler?.processed_subjects ??
    (crawler ? crawler.total_subjects - crawler.missing_subjects : 0)
  const noCoverSubjects =
    crawler?.no_cover_subjects ??
    Math.max(0, processedSubjects - (crawler?.covered_subjects ?? 0))
  const scanPct =
    crawler && crawler.total_subjects > 0
      ? Math.round((processedSubjects / crawler.total_subjects) * 1000) / 10
      : 0

  const browseData = browseQuery.data
  const subjects = browseData?.items || []
  const total = browseData?.total ?? 0
  const totalPages = browseData?.total_pages ?? 1
  const facets = facetsQuery.data

  const studioOptions = useMemo(
    () =>
      (facets?.studios || []).map((st) => ({
        value: st.name,
        label: st.name,
        badge: `${st.count}`,
      })),
    [facets?.studios],
  )

  const activeFilterChips: Array<{ label: string; clear: () => void }> = []
  if (q) activeFilterChips.push({ label: `关键词: ${q}`, clear: () => { setQ(''); setSearchInput(''); setPage(1) } })
  if (year) activeFilterChips.push({ label: `年份: ${year}`, clear: () => changeFilter(setYear, '') })
  if (season) activeFilterChips.push({ label: `季度: ${SEASONS.find((s) => s.id === season)?.label}`, clear: () => changeFilter(setSeason, '') })
  if (weekday) activeFilterChips.push({ label: `星期: ${WEEKDAYS.find((w) => w.id === weekday)?.label}`, clear: () => changeFilter(setWeekday, 0) })
  if (region) activeFilterChips.push({ label: `地区: ${region}`, clear: () => changeFilter(setRegion, '') })
  if (platform) activeFilterChips.push({ label: `类型: ${platform}`, clear: () => changeFilter(setPlatform, '') })
  if (studio) activeFilterChips.push({ label: `制作公司: ${studio}`, clear: () => changeFilter(setStudio, '') })
  if (tag) activeFilterChips.push({ label: `标签: ${tag}`, clear: () => { setTag(''); setTagInput(''); setPage(1) } })
  if (minScore) activeFilterChips.push({ label: `评分 ≥ ${minScore}`, clear: () => changeFilter(setMinScore, 0) })
  if (hideSubscribed) activeFilterChips.push({ label: '隐藏已订阅', clear: () => changeFilter(setHideSubscribed, false) })

  const PaginationBar = ({ showBatchActions = false }: { showBatchActions?: boolean }) => (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/60 px-4 py-2.5 text-xs">
      <div className="flex flex-wrap items-center gap-3 text-slate-400">
        <span>
          共 <strong className="text-white">{total.toLocaleString()}</strong> 部作品 · 第{' '}
          <strong className="text-white">{page}</strong> / {totalPages} 页
        </span>
        <Select
          value={pageSize}
          onChange={(e) => handleChangePageSize(Number(e.target.value))}
          className="rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
        >
          <option value={64}>64 / 页 (8行)</option>
          <option value={128}>128 / 页 (16行)</option>
          <option value={200}>200 / 页 (25行)</option>
        </Select>

        {showBatchActions && (
          <div className="flex items-center gap-1.5 border-l border-slate-800 pl-3">
            {!batchMode ? (
              <button
                onClick={enterBatchMode}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600/90 px-3 py-1.5 font-medium text-white hover:bg-indigo-500"
              >
                <CheckSquare className="h-3.5 w-3.5" /> 批量订阅
              </button>
            ) : (
              <>
                <button
                  onClick={handleSelectAllCurrentPage}
                  className="inline-flex items-center gap-1 rounded-lg border border-indigo-500/50 bg-indigo-500/15 px-3 py-1.5 font-medium text-indigo-200 hover:bg-indigo-500/25"
                >
                  <CheckSquare className="h-3.5 w-3.5" /> 全选本页
                </button>
                <button
                  onClick={handleSelectAllMatching}
                  disabled={selectingAllPages}
                  className="inline-flex items-center gap-1 rounded-lg border border-sky-500/50 bg-sky-500/15 px-3 py-1.5 font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
                >
                  <CheckSquare className="h-3.5 w-3.5" />
                  {selectingAllPages ? '加载中...' : '全选全部'}
                </button>
                <button
                  onClick={openBatchSubscribeModal}
                  disabled={selectedIds.size === 0 || batchSubscribeMut.isPending}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
                >
                  <Plus className="h-3.5 w-3.5" /> 订阅
                  {selectedIds.size > 0 ? ` (${selectedIds.size})` : ''}
                </button>
                <button
                  onClick={exitBatchMode}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-300 hover:bg-slate-800 hover:text-white"
                >
                  取消
                </button>
              </>
            )}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1">
        <button
          disabled={page <= 1}
          onClick={() => goToPage(page - 1)}
          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800 disabled:opacity-40"
        >
          <ChevronLeft className="h-3.5 w-3.5" /> 上一页
        </button>

        {buildPageNumbers(page, totalPages).map((p, idx) =>
          p === 'ellipsis' ? (
            <span key={`e-${idx}`} className="px-1.5 text-slate-500">
              …
            </span>
          ) : (
            <button
              key={p}
              onClick={() => goToPage(p)}
              className={`min-w-8 rounded-lg px-2.5 py-1.5 font-medium ${
                p === page
                  ? 'bg-indigo-600 text-white'
                  : 'border border-slate-800 text-slate-300 hover:bg-slate-800'
              }`}
            >
              {p}
            </button>
          ),
        )}

        <button
          disabled={page >= totalPages}
          onClick={() => goToPage(page + 1)}
          className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1.5 text-slate-200 hover:bg-slate-800 disabled:opacity-40"
        >
          下一页 <ChevronRight className="h-3.5 w-3.5" />
        </button>

        <form
          onSubmit={(e) => {
            e.preventDefault()
            const target = Number(jumpInput)
            if (target >= 1 && target <= totalPages) {
              goToPage(target)
              setJumpInput('')
            }
          }}
          className="ml-2 inline-flex items-center"
        >
          <input
            value={jumpInput}
            onChange={(e) => setJumpInput(e.target.value.replace(/[^\d]/g, ''))}
            onBlur={() => {
              const target = Number(jumpInput)
              if (jumpInput && target >= 1 && target <= totalPages) {
                goToPage(target)
                setJumpInput('')
              }
            }}
            placeholder="跳页"
            title="输入页码后按回车跳转"
            className="w-16 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-center text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </form>
      </div>
    </div>
  )

  return (
    <div className="space-y-5">
      {/* Header + Quick Actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Bangumi 动画目录</h1>
          <p className="text-sm text-slate-400">
            离线归档底座 + API 实时补充 · 支持按时间、地区、制作公司、标签多维筛选与翻页浏览
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => syncCalMut.mutate()}
            disabled={syncCalMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <Calendar className="h-3.5 w-3.5 text-indigo-400" />
            {syncCalMut.isPending ? '同步中...' : '同步放送表'}
          </button>
          <button
            onClick={() => reindexMut.mutate()}
            disabled={reindexMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
            title="从本地已下载的 archive zip 补全制作公司、地区和官方标签"
          >
            <RefreshCw className="h-3.5 w-3.5 text-amber-400" />
            补全制作公司/地区
          </button>
          <button
            onClick={() => syncArchiveMut.mutate()}
            disabled={syncArchiveMut.isPending}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            <Database className="h-3.5 w-3.5 text-emerald-400" />
            更新 Archive
          </button>
        </div>
      </div>

      {/* Gentle Background Cover Crawler Banner (compact when completed) */}
      {crawler && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 px-4 py-2.5 text-xs">
          <div className="flex min-w-0 flex-1 flex-col gap-1">
            <div className="flex flex-wrap items-center gap-2">
              <ImageIcon className="h-4 w-4 text-indigo-400" />
              {crawler.missing_subjects === 0 ? (
                <span className="font-medium text-slate-200">
                  封面扫描已完成 · 有图{' '}
                  <strong className="text-emerald-300">
                    {crawler.covered_subjects.toLocaleString()}
                  </strong>{' '}
                  / {crawler.total_subjects.toLocaleString()}
                  {noCoverSubjects > 0 && (
                    <span className="ml-1 text-slate-400">
                      （无图/跳过 {noCoverSubjects.toLocaleString()}）
                    </span>
                  )}
                </span>
              ) : (
                <>
                  <span className="font-medium text-slate-200">
                    后台封面补图：已扫描{' '}
                    <strong className="text-white">{processedSubjects.toLocaleString()}</strong> /{' '}
                    {crawler.total_subjects.toLocaleString()} ({scanPct}%) · 剩余{' '}
                    <strong className="text-indigo-300">
                      {crawler.missing_subjects.toLocaleString()}
                    </strong>
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] ${
                      crawler.running
                        ? 'bg-emerald-500/20 text-emerald-300'
                        : 'bg-slate-800 text-slate-400'
                    }`}
                  >
                    {crawler.running ? `运行中 · ${crawler.interval_seconds}s` : '已暂停'}
                  </span>
                </>
              )}
              {crawler.priority_queue_size > 0 && (
                <span className="text-indigo-300">优先队列: {crawler.priority_queue_size}</span>
              )}
              {crawler.missing_subjects > 0 && crawler.last_subject_name && (
                <span className="truncate text-slate-400">
                  最近: {crawler.last_subject_name}
                </span>
              )}
            </div>
            {crawler.last_error && <p className="text-amber-400">{crawler.last_error}</p>}
          </div>

          <div className="flex items-center gap-2">
            {noCoverSubjects > 0 && (
              <button
                onClick={() => resetNoneCrawlerMut.mutate(false)}
                disabled={resetNoneCrawlerMut.isPending}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-800 hover:text-white disabled:opacity-50"
                title="重置无图/跳过的条目，重新尝试向 Bangumi 拉取封面"
              >
                <RotateCcw className="h-3 w-3" /> 重爬无图
              </button>
            )}
            {crawler.missing_subjects > 0 && (
              <button
                onClick={() => toggleCrawlerMut.mutate(crawler.running)}
                disabled={toggleCrawlerMut.isPending}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
                  crawler.running
                    ? 'border border-amber-500/40 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20'
                    : 'bg-indigo-600 text-white hover:bg-indigo-500'
                }`}
              >
                {crawler.running ? (
                  <>
                    <Pause className="h-3.5 w-3.5" /> 暂停补图
                  </>
                ) : (
                  <>
                    <Play className="h-3.5 w-3.5" /> 继续补图
                  </>
                )}
              </button>
            )}
          </div>
        </div>
      )}

      {notice && (
        <div className="flex items-center justify-between rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-4 py-2 text-sm text-indigo-200">
          <span>{notice}</span>
          <button onClick={() => setNotice('')} className="text-indigo-300 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* Search + Sort + Filter Toggle */}
      <div className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
        <div className="flex flex-col gap-2 sm:flex-row">
          <form
            onSubmit={(e) => {
              e.preventDefault()
              changeFilter(setQ, searchInput.trim())
            }}
            className="flex flex-1 gap-2"
          >
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-500" />
              <input
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                placeholder="搜索中文名、日文原名、别名、制作公司或 Bangumi ID..."
                className="w-full rounded-xl border border-slate-700 bg-slate-950 py-2 pl-9 pr-3 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <button
              type="submit"
              className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
            >
              搜索
            </button>
          </form>

          <div className="flex items-center gap-2">
            <Select
              value={sort}
              onChange={(e) => changeFilter(setSort, e.target.value)}
              className="rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200"
            >
              <option value="air_date_desc">排序：最新放送</option>
              <option value="score_desc">排序：评分最高</option>
              <option value="rank_asc">排序：Bangumi 排名</option>
              <option value="id_desc">排序：最新收录</option>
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
            </button>
          </div>
        </div>

        {/* Multi-Dimensional Filters */}
        {showFilters && (
          <div className="space-y-3 border-t border-slate-800/80 pt-3 text-xs">
            {/* Row 1: Broadcast Time (Year / Season / Weekday) */}
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex w-[5.25rem] shrink-0 items-center gap-1.5 whitespace-nowrap text-slate-400">
                <Calendar className="h-3.5 w-3.5 shrink-0" /> 放送时间
              </span>
              <Select
                value={year}
                onChange={(e) => changeFilter(setYear, e.target.value)}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
              >
                <option value="">全部年份</option>
                <option value="2020s">2020 年代</option>
                <option value="2010s">2010 年代</option>
                <option value="2000s">2000 年代</option>
                <option value="classic">2000 年以前</option>
                {(facets?.years || []).map((y) => (
                  <option key={y.name} value={y.name}>
                    {y.name} 年 ({y.count})
                  </option>
                ))}
              </Select>

              <div className="flex flex-wrap gap-1">
                {SEASONS.map((s) => (
                  <button
                    key={s.id || 'all'}
                    onClick={() => changeFilter(setSeason, s.id)}
                    className={`rounded-lg px-2.5 py-1 ${
                      season === s.id
                        ? 'bg-indigo-600 text-white'
                        : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                    }`}
                  >
                    {s.label}
                  </button>
                ))}
              </div>

              <Select
                value={weekday}
                onChange={(e) => changeFilter(setWeekday, Number(e.target.value))}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
              >
                {WEEKDAYS.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.label}
                  </option>
                ))}
              </Select>
            </div>

            {/* Row 2: Region & Platform & Score */}
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex w-[5.25rem] shrink-0 items-center gap-1.5 whitespace-nowrap text-slate-400">
                <Globe className="h-3.5 w-3.5 shrink-0" /> 地区类型
              </span>
              <div className="flex flex-wrap gap-1">
                {REGIONS.map((r) => (
                  <button
                    key={r || 'all-r'}
                    onClick={() => changeFilter(setRegion, r)}
                    className={`rounded-lg px-2.5 py-1 ${
                      region === r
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
                    onClick={() => changeFilter(setPlatform, p)}
                    className={`rounded-lg px-2.5 py-1 ${
                      platform === p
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
                value={minScore}
                onChange={(e) => changeFilter(setMinScore, Number(e.target.value))}
                className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-slate-200"
              >
                <option value={0}>全部评分</option>
                <option value={7.0}>评分 ≥ 7.0</option>
                <option value={7.5}>评分 ≥ 7.5</option>
                <option value={8.0}>评分 ≥ 8.0</option>
                <option value={8.5}>评分 ≥ 8.5</option>
              </Select>

              <label className="ml-1 inline-flex items-center gap-1.5 text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={hideNsfw}
                  onChange={(e) => changeFilter(setHideNsfw, e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-slate-600 bg-slate-950"
                />
                隐藏 NSFW
              </label>

              <label className="ml-1 inline-flex items-center gap-1.5 text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={hideSubscribed}
                  onChange={(e) => changeFilter(setHideSubscribed, e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-slate-600 bg-slate-950 accent-emerald-500"
                />
                隐藏已订阅
              </label>
            </div>

            {/* Row 3: Studio */}
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex w-[5.25rem] shrink-0 items-center gap-1.5 whitespace-nowrap text-slate-400">
                <Building2 className="h-3.5 w-3.5 shrink-0" /> 制作公司
              </span>
              <SearchableSelect
                value={studio}
                onChange={(val) => changeFilter(setStudio, val)}
                options={studioOptions}
                allowCustom
                emptyOptionLabel="全部制作公司"
                placeholder="选择或输入制作公司（如 MAPPA / 京都动画）"
                customActionPrefix="按制作公司筛选"
                emptyResultText="无匹配制作公司，回车直接按输入筛选"
                className="w-80 max-w-full"
              />
            </div>

            {/* Row 4: Tags */}
            <div className="flex flex-wrap items-start gap-2">
              <span className="mt-1 inline-flex w-[5.25rem] shrink-0 items-center gap-1.5 whitespace-nowrap text-slate-400">
                <Tag className="h-3.5 w-3.5 shrink-0" /> 热门标签
              </span>
              <div className="flex flex-1 flex-wrap items-center gap-1.5">
                <button
                  onClick={() => {
                    setTagInput('')
                    changeFilter(setTag, '')
                  }}
                  className={`rounded-lg px-2.5 py-1 ${
                    !tag ? 'bg-indigo-600 text-white' : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                  }`}
                >
                  全部
                </button>
                {(facets?.tags || []).slice(0, 24).map((t) => (
                  <button
                    key={t.name}
                    onClick={() => {
                      setTagInput(t.name)
                      changeFilter(setTag, t.name)
                    }}
                    className={`rounded-lg px-2.5 py-1 ${
                      tag === t.name
                        ? 'bg-indigo-600 text-white'
                        : 'bg-slate-800/70 text-slate-300 hover:bg-slate-700'
                    }`}
                  >
                    {t.name}
                  </button>
                ))}
                <form
                  onSubmit={(e) => {
                    e.preventDefault()
                    changeFilter(setTag, tagInput.trim())
                  }}
                  className="inline-flex gap-1"
                >
                  <input
                    value={tagInput}
                    onChange={(e) => setTagInput(e.target.value)}
                    placeholder="自定义标签..."
                    className="w-28 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-white placeholder-slate-500"
                  />
                </form>
              </div>
            </div>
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
              onClick={resetAllFilters}
              className="ml-1 inline-flex items-center gap-1 text-slate-400 hover:text-white"
            >
              <RotateCcw className="h-3 w-3" /> 重置全部
            </button>
          </div>
        )}
      </div>

      {/* Top Pagination + Batch Subscribe Actions */}
      <PaginationBar showBatchActions />

      {/* Poster Grid */}
      {browseQuery.isLoading ? (
        <div className="py-20 text-center text-sm text-slate-400">正在加载 Bangumi 目录...</div>
      ) : subjects.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 py-20 text-center text-sm text-slate-400">
          没有符合当前筛选条件的番剧，试试放宽条件或点击「重置全部」
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 md:grid-cols-4 lg:grid-cols-6 xl:grid-cols-8">
          {subjects.map((sub) => {
            const isSelected = selectedIds.has(sub.id)
            return (
              <div
                key={sub.id}
                className={`group flex flex-col overflow-hidden rounded-2xl border bg-slate-900/60 transition ${
                  batchMode && isSelected
                    ? 'border-indigo-500 ring-2 ring-indigo-500/50 bg-indigo-950/30'
                    : batchMode && sub.subscribed
                      ? 'border-slate-800/70 opacity-65'
                      : 'border-slate-800 hover:border-indigo-500/60 hover:bg-slate-900'
                }`}
              >
                <button
                  onClick={() => (batchMode ? toggleSelectSubject(sub) : setDetailId(sub.id))}
                  className="relative aspect-[3/4] w-full overflow-hidden bg-slate-800 text-left"
                >
                  {sub.cover_url ? (
                    <img
                      src={sub.cover_url}
                      alt={sub.name_cn || sub.name}
                      loading="lazy"
                      className="h-full w-full object-cover transition duration-300 group-hover:scale-105"
                    />
                  ) : (
                    <div className="flex h-full flex-col items-center justify-center gap-1.5 bg-gradient-to-br from-slate-800 to-slate-900 p-3 text-center">
                      <Tv className="h-7 w-7 text-slate-600" />
                      <span className="line-clamp-3 text-[11px] text-slate-500">
                        {sub.name_cn || sub.name}
                      </span>
                    </div>
                  )}

                  {batchMode && !sub.subscribed ? (
                    <span
                      className={`absolute left-2 top-2 inline-flex h-6 w-6 items-center justify-center rounded-md border shadow backdrop-blur ${
                        isSelected
                          ? 'border-indigo-400 bg-indigo-600 text-white'
                          : 'border-white/50 bg-black/60 text-slate-200'
                      }`}
                    >
                      {isSelected ? <Check className="h-4 w-4" /> : <Square className="h-3.5 w-3.5 opacity-70" />}
                    </span>
                  ) : (
                    sub.score > 0 && (
                      <span className="absolute left-2 top-2 inline-flex items-center gap-0.5 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] font-semibold text-amber-400 backdrop-blur">
                        <Star className="h-3 w-3 fill-amber-400" /> {sub.score.toFixed(1)}
                      </span>
                    )
                  )}

                  <div className="absolute right-2 top-2 flex flex-col items-end gap-1">
                    {sub.platform && (
                      <span className="rounded-md bg-slate-950/75 px-1.5 py-0.5 text-[10px] font-medium text-slate-200 backdrop-blur">
                        {sub.platform}
                      </span>
                    )}
                    {sub.subscribed && (
                      <span className="inline-flex items-center gap-0.5 rounded-md bg-emerald-600/90 px-1.5 py-0.5 text-[10px] font-medium text-white">
                        <CheckCircle2 className="h-2.5 w-2.5" /> 已订阅
                      </span>
                    )}
                  </div>

                  {sub.air_date && (
                    <span className="absolute bottom-2 left-2 rounded bg-black/65 px-1.5 py-0.5 text-[10px] text-slate-200 backdrop-blur">
                      {sub.air_date.slice(0, 7)}
                    </span>
                  )}
                </button>

                <div className="flex flex-1 flex-col justify-between p-2.5">
                  <button
                    onClick={() => (batchMode ? toggleSelectSubject(sub) : setDetailId(sub.id))}
                    className="text-left"
                  >
                    <h3 className="line-clamp-2 text-xs font-semibold text-slate-100 group-hover:text-indigo-300">
                      {sub.name_cn || sub.name}
                    </h3>
                    {(sub.studio || sub.region) && (
                      <p className="mt-1 truncate text-[11px] text-slate-400">
                        {[sub.region, sub.studio].filter(Boolean).join(' · ')}
                      </p>
                    )}
                  </button>

                  <div className="mt-2 flex items-center justify-between gap-1 pt-1">
                    <span className="font-mono text-[10px] text-slate-500">#{sub.id}</span>
                    {sub.subscribed ? (
                      sub.series_id && onOpenSeries ? (
                        <button
                          onClick={() => onOpenSeries(sub.series_id!)}
                          className="rounded-md bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300 hover:bg-emerald-500/30"
                          title="点击跳转到动画库查看入库进度"
                        >
                          已在库 →
                        </button>
                      ) : (
                        <span className="text-[11px] text-emerald-400">已在库</span>
                      )
                    ) : batchMode ? (
                      <button
                        onClick={() => toggleSelectSubject(sub)}
                        className={`inline-flex items-center gap-0.5 rounded-md px-2 py-1 text-[11px] font-medium ${
                          isSelected
                            ? 'bg-indigo-600 text-white'
                            : 'border border-slate-700 bg-slate-950 text-slate-300 hover:border-indigo-500'
                        }`}
                      >
                        {isSelected ? '已选' : '选择'}
                      </button>
                    ) : (
                      <button
                        onClick={() => openSubscribeModal(sub)}
                        className="inline-flex items-center gap-0.5 rounded-md bg-indigo-600/90 px-2 py-1 text-[11px] font-medium text-white hover:bg-indigo-500"
                      >
                        <Plus className="h-3 w-3" /> 订阅
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      )}

      {/* Bottom Pagination */}
      <PaginationBar showBatchActions />

      {/* Subject Detail Drawer / Modal */}
      {detailId !== null && (
        <div
          className="fixed inset-0 z-40 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm"
          onClick={() => setDetailId(null)}
        >
          <div
            className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900 p-6"
            onClick={(e) => e.stopPropagation()}
          >
            {detailQuery.isLoading || !detailQuery.data ? (
              <div className="py-12 text-center text-sm text-slate-400">正在加载条目详情与封面...</div>
            ) : (
              <div className="space-y-4">
                <div className="flex flex-col gap-5 sm:flex-row">
                  <div className="h-52 w-36 shrink-0 overflow-hidden rounded-xl bg-slate-800">
                    {detailQuery.data.subject.cover_url ? (
                      <img
                        src={detailQuery.data.subject.cover_url}
                        alt={detailQuery.data.subject.name_cn || detailQuery.data.subject.name}
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <div className="flex h-full items-center justify-center text-slate-600">
                        <Tv className="h-10 w-10" />
                      </div>
                    )}
                  </div>
                  <div className="flex-1 space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <h3 className="text-xl font-bold text-white">
                          <a
                            href={`https://bgm.tv/subject/${detailQuery.data.subject.id}`}
                            target="_blank"
                            rel="noreferrer"
                            title="前往 Bangumi 查看条目"
                            className="inline-flex items-center gap-1.5 transition hover:text-indigo-300"
                          >
                            <span>
                              {detailQuery.data.subject.name_cn || detailQuery.data.subject.name}
                            </span>
                            <ExternalLink className="h-4 w-4 shrink-0 text-slate-400" />
                          </a>
                        </h3>
                        {detailQuery.data.subject.name !== detailQuery.data.subject.name_cn && (
                          <p className="text-xs text-slate-400">{detailQuery.data.subject.name}</p>
                        )}
                      </div>
                      <button
                        onClick={() => setDetailId(null)}
                        className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
                      >
                        <X className="h-5 w-5" />
                      </button>
                    </div>

                    <div className="flex flex-wrap gap-1.5 text-xs">
                      <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-indigo-300">
                        BGM #{detailQuery.data.subject.id}
                      </span>
                      {detailQuery.data.subject.platform && (
                        <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-200">
                          {detailQuery.data.subject.platform}
                        </span>
                      )}
                      {detailQuery.data.subject.region && (
                        <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">
                          {detailQuery.data.subject.region}
                        </span>
                      )}
                      {detailQuery.data.subject.studio && (
                        <span className="rounded bg-sky-500/15 px-2 py-0.5 text-sky-300">
                          {detailQuery.data.subject.studio}
                        </span>
                      )}
                      {detailQuery.data.subject.air_date && (
                        <span className="rounded bg-slate-800 px-2 py-0.5 text-slate-300">
                          放送: {detailQuery.data.subject.air_date}
                        </span>
                      )}
                      {detailQuery.data.subject.score > 0 && (
                        <span className="rounded bg-amber-500/15 px-2 py-0.5 text-amber-300">
                          ★ {detailQuery.data.subject.score.toFixed(1)}
                          {detailQuery.data.subject.rank > 0 ? ` (#${detailQuery.data.subject.rank})` : ''}
                        </span>
                      )}
                    </div>

                    {detailQuery.data.subject.tags.length > 0 && (
                      <div className="flex flex-wrap gap-1 pt-1">
                        {detailQuery.data.subject.tags.slice(0, 12).map((t) => (
                          <button
                            key={t}
                            onClick={() => {
                              setDetailId(null)
                              setTagInput(t)
                              changeFilter(setTag, t)
                            }}
                            className="rounded bg-slate-800/90 px-2 py-0.5 text-[11px] text-slate-300 hover:bg-indigo-600 hover:text-white"
                          >
                            {t}
                          </button>
                        ))}
                      </div>
                    )}

                    <div className="pt-2">
                      <button
                        onClick={() => openSubscribeModal(detailQuery.data.subject)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-500"
                      >
                        <Plus className="h-4 w-4" /> 订阅追番
                      </button>
                    </div>
                  </div>
                </div>

                {detailQuery.data.subject.summary && (
                  <p className="whitespace-pre-line rounded-xl bg-slate-950/70 p-3 text-xs leading-relaxed text-slate-300">
                    {detailQuery.data.subject.summary}
                  </p>
                )}

                {detailQuery.data.relations.length > 0 && (
                  <div>
                    <h4 className="mb-2 text-xs font-semibold text-slate-400">关联动画（前传/续集/剧场版）</h4>
                    <div className="flex flex-wrap gap-1.5">
                      {detailQuery.data.relations.map((r) => (
                        <button
                          key={`${r.related_subject_id}-${r.relation_type}`}
                          onClick={() => setDetailId(r.related_subject_id)}
                          className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200 hover:border-indigo-500 hover:text-indigo-300"
                        >
                          {r.name_cn || r.name || `#${r.related_subject_id}`}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {detailQuery.data.episodes.length > 0 && (
                  <div>
                    <h4 className="mb-2 text-xs font-semibold text-slate-400">
                      章节列表（共 {detailQuery.data.episodes.length} 集）
                    </h4>
                    <div className="grid max-h-44 grid-cols-1 gap-1.5 overflow-y-auto sm:grid-cols-2">
                      {detailQuery.data.episodes.slice(0, 50).map((ep) => (
                        <div
                          key={ep.id}
                          className="flex items-center justify-between rounded-lg bg-slate-950/60 px-2.5 py-1.5 text-xs"
                        >
                          <span className="truncate text-slate-200">
                            <span className="mr-1.5 font-mono text-indigo-400">
                              {ep.ep_type === 1 ? 'SP' : 'EP'}
                              {ep.sort}
                            </span>
                            {ep.name_cn || ep.name}
                          </span>
                          <span className="ml-2 shrink-0 text-[10px] text-slate-500">
                            {ep.air_date}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Subscribe Modal */}
      {modalSubject && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md space-y-4 rounded-2xl border border-slate-700 bg-slate-900 p-6">
            <div>
              <h3 className="text-lg font-bold text-white">
                订阅：{modalSubject.name_cn || modalSubject.name}
              </h3>
              <p className="text-xs text-slate-400">Bangumi ID #{modalSubject.id}</p>
            </div>
            {subErr && (
              <div className="rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-300">
                {subErr}
              </div>
            )}
            <div className="space-y-3 text-sm">
              <label className="block">
                <span className="text-xs text-slate-400">订阅规则预设（自动带入下载器 / 整理模式 / 过滤规则）</span>
                <Select
                  value={selectedPresetId}
                  onChange={(e) => applyPresetToModal(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-indigo-500/50 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">（不使用预设，仅用全局默认）</option>
                  {(presetsQuery.data || []).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} [{p.downloader_type === 'qbittorrent' ? 'qBittorrent' : '115'} / {p.transfer_mode}]
                      {p.is_default ? ' ★' : ''}
                    </option>
                  ))}
                </Select>
              </label>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className="text-xs text-slate-400">追更与 BD 洗版模式</span>
                  <Select
                    value={subscribeMode}
                    onChange={(e) => {
                      const m = e.target.value as SubscribeMode
                      setSubscribeMode(m)
                      if (m !== 'web_only' && !bdRuleId && (bdRulesQuery.data || [])[0]) {
                        setBdRuleId(String((bdRulesQuery.data || [])[0].id))
                      } else if (m === 'web_only') {
                        setBdRuleId('')
                      }
                    }}
                    className="mt-1 w-full rounded-lg border border-fuchsia-500/40 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                  >
                    <option value="web_only">仅追更 WEB</option>
                    <option value="web_and_bd">追更 WEB + 完结洗 BD</option>
                    <option value="bd_prefer">老番优先 BD（无 BD 回退 WEB）</option>
                    <option value="bd_only">老番仅等 BD 全集</option>
                  </Select>
                </label>
                <label className="block">
                  <span className="text-xs text-slate-400">绑定 BD 洗版规则</span>
                  <Select
                    value={bdRuleId}
                    disabled={subscribeMode === 'web_only'}
                    onChange={(e) => setBdRuleId(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-fuchsia-500/40 bg-slate-950 px-2.5 py-1.5 text-xs text-white disabled:opacity-40"
                  >
                    <option value="">（不绑定）</option>
                    {(bdRulesQuery.data || []).map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name}
                      </option>
                    ))}
                  </Select>
                </label>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <label className="block">
                  <span className="text-xs text-slate-400">TMDB ID（可选）</span>
                  <input
                    value={tmdbId}
                    onChange={(e) => setTmdbId(e.target.value)}
                    placeholder="例如 209867"
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                  />
                </label>
                <label className="block">
                  <span className="text-xs text-slate-400">季号 (Season)</span>
                  <input
                    type="number"
                    min={0}
                    value={subSeason}
                    onChange={(e) => setSubSeason(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-white"
                  />
                </label>
              </div>
              {subscribeMode === 'bd_only' ? (
                <div className="rounded-lg border border-fuchsia-500/30 bg-fuchsia-500/10 px-3 py-2 text-xs text-fuchsia-200">
                  已启用「老番仅等 BD 全集」模式：订阅后将跳过 WEB 单集追更，直接按所选 BD 洗版规则检索全集 BD。
                </div>
              ) : (
                <>
                  <div className="block">
                    <span className="text-xs text-slate-400">首选字幕组（可拖动调顺位，首次命中即锁源）</span>
                    <TagListInput
                      value={subgroups}
                      onChange={setSubgroups}
                      tone="emerald"
                      showRank
                      suggestions={webSubgroupSuggestions}
                      excludeValues={fallbackSubgroups}
                      placeholder="点选或输入名称/拼音筛选"
                      emptyText="选择预设自动填入，或点击 + 添加"
                    />
                  </div>
                  <div className="block">
                    <span className="text-xs text-slate-400">备选字幕组（可拖动排序，首选更新后自动替换）</span>
                    <TagListInput
                      value={fallbackSubgroups}
                      onChange={setFallbackSubgroups}
                      tone="amber"
                      showRank
                      suggestions={webSubgroupSuggestions}
                      excludeValues={subgroups}
                      placeholder="点选或输入名称/拼音筛选"
                      emptyText="点击 + 添加备选字幕组"
                    />
                  </div>
                  <label className="flex items-start gap-2 rounded-lg border border-amber-500/25 bg-amber-500/5 px-2.5 py-2 text-xs text-slate-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={allowAnyFallback}
                      onChange={(e) => setAllowAnyFallback(e.target.checked)}
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 rounded accent-amber-500"
                    />
                    <span>搜索不到设置的备选字幕组时，允许任意其他通过过滤的字幕组作为备选</span>
                  </label>
                  <label className="flex items-start gap-2 rounded-lg border border-cyan-500/25 bg-cyan-500/5 px-2.5 py-2 text-xs text-slate-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={preferBatch}
                      onChange={(e) => setPreferBatch(e.target.checked)}
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 rounded accent-cyan-500"
                    />
                    <span>合集优先：缺失 ≥ 2 集且有同等顺位合集包时，优先打包下载（无合集自动回退单集）</span>
                  </label>
                  <div className="block">
                    <span className="text-xs text-slate-400">排除关键词</span>
                    <TagListInput
                      value={excludeKws}
                      onChange={setExcludeKws}
                      tone="rose"
                      suggestions={COMMON_EXCLUDE_SUGGESTIONS}
                      placeholder="点选或输入排除词"
                      emptyText="点击 + 添加排除关键词"
                    />
                  </div>
                </>
              )}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setModalSubject(null)}
                className="rounded-lg border border-slate-700 px-4 py-1.5 text-sm text-slate-300 hover:bg-slate-800"
              >
                取消
              </button>
              <button
                onClick={handleConfirmSubscribe}
                disabled={subscribeMut.isPending}
                className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-indigo-500"
              >
                {subscribeMut.isPending ? '添加中...' : '确认订阅'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Batch Subscribe Modal (does NOT close on outside backdrop click) */}
      {batchModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
          <div className="w-full max-w-md space-y-4 rounded-2xl border border-slate-700 bg-slate-900 p-6">
            <div>
              <h3 className="text-lg font-bold text-white">
                批量订阅（已选 {selectedIds.size} 部作品）
              </h3>
              <p className="text-xs text-slate-400">
                统一套用下方订阅预设与过滤规则，已在库作品将自动跳过
              </p>
            </div>
            {batchErr && (
              <div className="rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-2 text-xs text-rose-300">
                {batchErr}
              </div>
            )}
            <div className="space-y-3 text-sm">
              <label className="block">
                <span className="text-xs text-slate-400">订阅规则预设</span>
                <Select
                  value={batchPresetId}
                  onChange={(e) => applyPresetToBatchModal(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-indigo-500/50 bg-slate-950 px-3 py-2 text-white"
                >
                  <option value="">（不使用预设，仅用全局默认）</option>
                  {(presetsQuery.data || []).map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} [{p.downloader_type === 'qbittorrent' ? 'qBittorrent' : '115'} / {p.transfer_mode || '跟随预设'}]
                      {p.is_default ? ' ★' : ''}
                    </option>
                  ))}
                </Select>
              </label>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="block">
                  <span className="text-xs text-slate-400">追更与 BD 洗版模式</span>
                  <Select
                    value={batchSubscribeMode}
                    onChange={(e) => {
                      const m = e.target.value as SubscribeMode
                      setBatchSubscribeMode(m)
                      if (m !== 'web_only' && !batchBdRuleId && (bdRulesQuery.data || [])[0]) {
                        setBatchBdRuleId(String((bdRulesQuery.data || [])[0].id))
                      } else if (m === 'web_only') {
                        setBatchBdRuleId('')
                      }
                    }}
                    className="mt-1 w-full rounded-lg border border-fuchsia-500/40 bg-slate-950 px-2.5 py-1.5 text-xs text-white"
                  >
                    <option value="web_only">仅追更 WEB</option>
                    <option value="web_and_bd">追更 WEB + 完结洗 BD</option>
                    <option value="bd_prefer">老番优先 BD（无 BD 回退 WEB）</option>
                    <option value="bd_only">老番仅等 BD 全集</option>
                  </Select>
                </label>
                <label className="block">
                  <span className="text-xs text-slate-400">绑定 BD 洗版规则</span>
                  <Select
                    value={batchBdRuleId}
                    disabled={batchSubscribeMode === 'web_only'}
                    onChange={(e) => setBatchBdRuleId(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-fuchsia-500/40 bg-slate-950 px-2.5 py-1.5 text-xs text-white disabled:opacity-40"
                  >
                    <option value="">（不绑定）</option>
                    {(bdRulesQuery.data || []).map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.name}
                      </option>
                    ))}
                  </Select>
                </label>
              </div>
              {batchSubscribeMode === 'bd_only' ? (
                <div className="rounded-lg border border-fuchsia-500/30 bg-fuchsia-500/10 px-3 py-2 text-xs text-fuchsia-200">
                  已启用「老番仅等 BD 全集」模式：批量订阅后将跳过 WEB 单集追更，直接按所选 BD 洗版规则检索全集 BD。
                </div>
              ) : (
                <>
                  <div className="block">
                    <span className="text-xs text-slate-400">首选字幕组（可拖动调顺位，首次命中即锁源）</span>
                    <TagListInput
                      value={batchSubgroups}
                      onChange={setBatchSubgroups}
                      tone="emerald"
                      showRank
                      suggestions={webSubgroupSuggestions}
                      excludeValues={batchFallbackSubgroups}
                      placeholder="点选或输入名称/拼音筛选"
                      emptyText="选择预设自动填入，或点击 + 添加"
                    />
                  </div>
                  <div className="block">
                    <span className="text-xs text-slate-400">备选字幕组（可拖动排序，首选更新后自动替换）</span>
                    <TagListInput
                      value={batchFallbackSubgroups}
                      onChange={setBatchFallbackSubgroups}
                      tone="amber"
                      showRank
                      suggestions={webSubgroupSuggestions}
                      excludeValues={batchSubgroups}
                      placeholder="点选或输入名称/拼音筛选"
                      emptyText="点击 + 添加备选字幕组"
                    />
                  </div>
                  <label className="flex items-start gap-2 rounded-lg border border-amber-500/25 bg-amber-500/5 px-2.5 py-2 text-xs text-slate-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={batchAllowAnyFallback}
                      onChange={(e) => setBatchAllowAnyFallback(e.target.checked)}
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 rounded accent-amber-500"
                    />
                    <span>搜索不到设置的备选字幕组时，允许任意其他通过过滤的字幕组作为备选</span>
                  </label>
                  <label className="flex items-start gap-2 rounded-lg border border-cyan-500/25 bg-cyan-500/5 px-2.5 py-2 text-xs text-slate-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={batchPreferBatch}
                      onChange={(e) => setBatchPreferBatch(e.target.checked)}
                      className="mt-0.5 h-3.5 w-3.5 shrink-0 rounded accent-cyan-500"
                    />
                    <span>合集优先：缺失 ≥ 2 集且有同等顺位合集包时，优先打包下载（无合集自动回退单集）</span>
                  </label>
                  <div className="block">
                    <span className="text-xs text-slate-400">排除关键词</span>
                    <TagListInput
                      value={batchExcludeKws}
                      onChange={setBatchExcludeKws}
                      tone="rose"
                      suggestions={COMMON_EXCLUDE_SUGGESTIONS}
                      placeholder="点选或输入排除词"
                      emptyText="点击 + 添加排除关键词"
                    />
                  </div>
                </>
              )}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setBatchModalOpen(false)}
                disabled={batchSubscribeMut.isPending}
                className="rounded-lg border border-slate-700 px-4 py-1.5 text-sm text-slate-300 hover:bg-slate-800"
              >
                取消
              </button>
              <button
                onClick={handleConfirmBatchSubscribe}
                disabled={batchSubscribeMut.isPending || selectedIds.size === 0}
                className="rounded-lg bg-emerald-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                {batchSubscribeMut.isPending
                  ? `正在订阅 (${selectedIds.size})...`
                  : `确认批量订阅 (${selectedIds.size})`}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
