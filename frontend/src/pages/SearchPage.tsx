import { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, CloudDownload, ExternalLink, Filter, RotateCcw, Rss, Search } from 'lucide-react'
import { api, formatBytes, type ReleaseItem } from '../api'
import { useFeedback } from '../components/FeedbackProvider'
import { SearchableSelect } from '../components/SearchableSelect'
import { Select } from '../components/Select'

type TypeTagId =
  | 'batch'
  | 'single'
  | 'special'
  | 'bd'
  | 'web'
  | '1080p'
  | '2160p'
  | 'chs'
  | 'cht'

interface TypeTagDef {
  id: TypeTagId
  label: string
  group: 'pack' | 'source' | 'res' | 'sub'
  activeCls: string
  match: (item: ReleaseItem) => boolean
}

const BD_RE = /\b(?:bdrip|bdmv|blu-?ray|bdremux|bd)\b|蓝光/i
const WEB_RE = /\b(?:web-?dl|webrip|web|baha|b-?global|crunchyroll|cr|amzn|netflix)\b/i
const CHS_RE = /简[体中日双]|双语|\b(?:chs|gb|sc|zh-hans|bilingual)\b/i
const CHT_RE = /繁[体中日双]|\b(?:cht|big5|tc|zh-hant)\b/i

const TYPE_TAGS: TypeTagDef[] = [
  {
    id: 'batch',
    label: '合集',
    group: 'pack',
    activeCls: 'bg-violet-600 text-white',
    match: (item) => Boolean(item.parsed.is_batch),
  },
  {
    id: 'single',
    label: '单集',
    group: 'pack',
    activeCls: 'bg-amber-600 text-white',
    match: (item) => !item.parsed.is_batch && item.parsed.episode !== null,
  },
  {
    id: 'special',
    label: 'SP/特别篇',
    group: 'pack',
    activeCls: 'bg-pink-600 text-white',
    match: (item) => Boolean(item.parsed.is_special),
  },
  {
    id: 'bd',
    label: 'BD',
    group: 'source',
    activeCls: 'bg-fuchsia-600 text-white',
    match: (item) =>
      /bd/i.test(item.parsed.source || '') || BD_RE.test(item.title),
  },
  {
    id: 'web',
    label: 'WEB',
    group: 'source',
    activeCls: 'bg-sky-600 text-white',
    match: (item) =>
      /web/i.test(item.parsed.source || '') ||
      (!/bd/i.test(item.parsed.source || '') && !BD_RE.test(item.title) && WEB_RE.test(item.title)),
  },
  {
    id: '1080p',
    label: '1080p',
    group: 'res',
    activeCls: 'bg-emerald-600 text-white',
    match: (item) => /1080/i.test(item.parsed.resolution || '') || /1080p/i.test(item.title),
  },
  {
    id: '2160p',
    label: '4K / 2160p',
    group: 'res',
    activeCls: 'bg-teal-600 text-white',
    match: (item) =>
      /2160|4k/i.test(item.parsed.resolution || '') || /\b(?:2160p|4k|uhd)\b/i.test(item.title),
  },
  {
    id: 'chs',
    label: '简中/双语',
    group: 'sub',
    activeCls: 'bg-indigo-600 text-white',
    match: (item) =>
      (item.parsed.languages || []).some((l) => /chs|sc|gb|bilingual|简/i.test(l)) ||
      CHS_RE.test(item.title),
  },
  {
    id: 'cht',
    label: '繁中',
    group: 'sub',
    activeCls: 'bg-cyan-600 text-white',
    match: (item) =>
      (item.parsed.languages || []).some((l) => /cht|tc|big5|繁/i.test(l)) ||
      CHT_RE.test(item.title),
  },
]

export function SearchPage() {
  const qc = useQueryClient()
  const { toast } = useFeedback()
  const [keyword, setKeyword] = useState('')
  const [selectedChannels, setSelectedChannels] = useState<string[]>(['mikan', 'dmhy', 'nyaa'])
  const [activeTypeTags, setActiveTypeTags] = useState<TypeTagId[]>([])
  const [targetSeriesId, setTargetSeriesId] = useState<string>('')
  const [mikanSubgroupId, setMikanSubgroupId] = useState<string>('')
  const [targetDownloader, setTargetDownloader] = useState<'' | 'p115' | 'qbittorrent'>('')
  const [items, setItems] = useState<ReleaseItem[]>([])
  const [loading, setLoading] = useState(false)
  const [grabbingGuid, setGrabbingGuid] = useState('')

  const seriesQuery = useQuery({ queryKey: ['series'], queryFn: api.listSeries })
  const allSeries = seriesQuery.data || []

  const seriesOptions = useMemo(
    () =>
      allSeries.map((s) => ({
        value: String(s.id),
        label: s.title,
        sublabel:
          s.original_title && s.original_title !== s.title
            ? `${s.original_title} · BGM #${s.bangumi_id}`
            : `BGM #${s.bangumi_id}`,
        badge: `S${s.season} · ${s.downloader_type === 'qbittorrent' ? 'qB' : '115'}`,
        keywords: [
          s.original_title || '',
          String(s.bangumi_id),
          ...(s.search_keywords || []),
        ].filter(Boolean),
      })),
    [allSeries],
  )

  const selectedSeries = useMemo(
    () => allSeries.find((s) => String(s.id) === targetSeriesId) || null,
    [allSeries, targetSeriesId],
  )

  // Dynamically determine which downloader will actually receive the grab
  const effectiveDownloader: 'p115' | 'qbittorrent' =
    targetDownloader === 'qbittorrent'
      ? 'qbittorrent'
      : targetDownloader === 'p115'
        ? 'p115'
        : selectedSeries?.downloader_type === 'qbittorrent'
          ? 'qbittorrent'
          : 'p115'

  const downloaderLabel = effectiveDownloader === 'qbittorrent' ? 'qBittorrent' : '115 云端'
  const grabBtnLabel = effectiveDownloader === 'qbittorrent' ? '推送 qB' : '推送 115'

  function toggleChannel(ch: string) {
    setSelectedChannels((prev) =>
      prev.includes(ch) ? prev.filter((x) => x !== ch) : [...prev, ch],
    )
  }

  function toggleTypeTag(id: TypeTagId) {
    setActiveTypeTags((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id],
    )
  }

  // Count how many items match each type tag
  const typeTagCounts = useMemo(() => {
    const counts: Record<TypeTagId, number> = {
      batch: 0,
      single: 0,
      special: 0,
      bd: 0,
      web: 0,
      '1080p': 0,
      '2160p': 0,
      chs: 0,
      cht: 0,
    }
    for (const item of items) {
      for (const def of TYPE_TAGS) {
        if (def.match(item)) counts[def.id] += 1
      }
    }
    return counts
  }, [items])

  // Same-group tags use OR, different groups use AND (e.g., [BD] + [合集] => BD AND 合集; [BD] + [WEB] => BD OR WEB)
  const filteredItems = useMemo(() => {
    if (activeTypeTags.length === 0) return items
    const byGroup = new Map<string, TypeTagDef[]>()
    for (const id of activeTypeTags) {
      const def = TYPE_TAGS.find((t) => t.id === id)
      if (!def) continue
      const list = byGroup.get(def.group) || []
      list.push(def)
      byGroup.set(def.group, list)
    }
    const groups = Array.from(byGroup.values())
    return items.filter((item) =>
      groups.every((defs) => defs.some((def) => def.match(item))),
    )
  }, [items, activeTypeTags])

  async function handleSearch(e: React.FormEvent) {
    e.preventDefault()
    const kw = keyword.trim()
    if (!kw || selectedChannels.length === 0) return
    setLoading(true)
    try {
      // Auto-suggest matching series if user hasn't picked one yet
      if (!targetSeriesId && allSeries.length > 0) {
        const low = kw.toLowerCase()
        const matched = allSeries.find(
          (s) =>
            s.title.toLowerCase().includes(low) ||
            (s.original_title || '').toLowerCase().includes(low) ||
            (s.search_keywords || []).some((k) => k.toLowerCase().includes(low)),
        )
        if (matched) {
          setTargetSeriesId(String(matched.id))
        }
      }
      const res = await api.searchIndexers(kw, selectedChannels.join(','))
      setItems(res.items)
      if (Object.keys(res.errors).length > 0) {
        toast.error(
          `部分渠道报错: ${Object.entries(res.errors)
            .map(([k, v]) => `${k}(${v})`)
            .join(', ')}`,
        )
      } else {
        toast.info(`已搜到 ${res.items.length} 条去重资源`)
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }

  async function handleMikanBangumiFeed(sgId = mikanSubgroupId) {
    if (!selectedSeries?.mikan_bangumi_id) return
    setLoading(true)
    try {
      const res = await api.searchIndexers(keyword.trim(), 'mikan', {
        mikan_bangumi_id: selectedSeries.mikan_bangumi_id,
        mikan_subgroup_id: sgId,
      })
      setItems(res.items)
      toast.info(
        `已拉取「${selectedSeries.title}」Mikan 专属 RSS（${res.items.length} 条）`,
      )
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }

  async function handleLatest(ch: string) {
    setLoading(true)
    try {
      const res = await api.latestIndexers(ch, 30)
      setItems(res.items)
      toast.info(`已拉取 ${ch.toUpperCase()} 最新 ${res.total} 条发布`)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }

  async function handleGrab(item: ReleaseItem) {
    if (!targetSeriesId) {
      toast.error('请先在上方选择要归属的已订阅动画，确保入库携带固定 Bangumi/TMDB ID')
      return
    }
    setGrabbingGuid(item.guid)
    try {
      const task = await api.grabRelease({
        series_id: Number(targetSeriesId),
        downloader_type: targetDownloader,
        title: item.title,
        guid: item.guid,
        indexer_name: item.indexer_name,
        download_url: item.download_url,
        magnet_url: item.magnet_url,
        torrent_url: item.torrent_url,
        info_hash: item.info_hash,
        size_bytes: item.size_bytes,
      })
      const actualDl = task.downloader_type === 'qbittorrent' ? 'qBittorrent' : '115 云端'
      toast.success(`已提交 ${actualDl} 下载任务: ${task.id}`)
      qc.invalidateQueries({ queryKey: ['tasks'] })
    } catch (err) {
      toast.error(`提交 ${downloaderLabel} 失败: ${err instanceof Error ? err.message : String(err)}`)
    } finally {
      setGrabbingGuid('')
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">聚合资源搜索</h1>
        <p className="text-sm text-slate-400">
          跨 Mikan RSS / DMHY / Nyaa 同步检索、去重与自动解析字幕组/分辨率/集数/BD
        </p>
      </div>

      <form
        onSubmit={handleSearch}
        className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4"
      >
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="输入动画关键词，如 芙莉莲 / Kusuriya / LoliHouse / VCB-Studio"
            className="flex-1 rounded-xl border border-slate-700 bg-slate-950 px-4 py-2.5 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            <Search className="h-4 w-4" /> {loading ? '检索中...' : '全站搜索'}
          </button>
        </div>

        {/* Row 1: Search Channels vs Quick Latest Feed + Target Series & Downloader */}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-1 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="whitespace-nowrap text-slate-400" title="勾选参与关键词全站搜索的资源站点">
              搜索渠道：
            </span>
            {['mikan', 'dmhy', 'nyaa'].map((ch) => {
              const active = selectedChannels.includes(ch)
              return (
                <button
                  type="button"
                  key={ch}
                  onClick={() => toggleChannel(ch)}
                  title={active ? `已启用 ${ch.toUpperCase()} 关键词搜索` : `点击启用 ${ch.toUpperCase()} 关键词搜索`}
                  className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 font-medium uppercase transition ${
                    active
                      ? 'bg-indigo-500/20 text-indigo-300 ring-1 ring-indigo-500/40'
                      : 'bg-slate-800 text-slate-500 hover:text-slate-300'
                  }`}
                >
                  {active && <Check className="h-3 w-3" />}
                  {ch}
                </button>
              )
            })}

            <span className="mx-0.5 text-slate-700">|</span>

            <span className="whitespace-nowrap text-slate-400" title="无需关键词，直接拉取各站点首页最新发布">
              站点最新：
            </span>
            {['mikan', 'dmhy', 'nyaa'].map((ch) => (
              <button
                type="button"
                key={`latest-${ch}`}
                onClick={() => handleLatest(ch)}
                title={`无需输入关键词，直接拉取 ${ch.toUpperCase()} 首页最新 30 条资源`}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-800/80 px-2.5 py-1 text-slate-300 hover:border-amber-500/40 hover:bg-slate-800 hover:text-white"
              >
                <Rss className="h-3 w-3 text-amber-400" /> {ch.toUpperCase()} 最新
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="whitespace-nowrap text-slate-400">归属动画：</span>
            <SearchableSelect
              value={targetSeriesId}
              onChange={(val) => {
                setTargetSeriesId(val)
                setMikanSubgroupId('')
              }}
              options={seriesOptions}
              emptyOptionLabel="-- 不指定归属动画 --"
              placeholder="点击选择或输入动画名联想..."
              emptyResultText="动画库中无匹配作品"
              className="w-64"
            />
            {selectedSeries?.mikan_bangumi_id && (
              <>
                {(selectedSeries.mikan_subgroups || []).length > 0 && (
                  <Select
                    value={mikanSubgroupId}
                    onChange={(e) => {
                      const nextSg = e.target.value
                      setMikanSubgroupId(nextSg)
                      handleMikanBangumiFeed(nextSg)
                    }}
                    className="rounded-lg border border-orange-500/40 bg-slate-950 px-2.5 py-1 text-xs text-orange-200"
                  >
                    <option value="">Mikan 全部字幕组</option>
                    {(selectedSeries.mikan_subgroups || []).map((sg) => (
                      <option key={sg.id} value={sg.id}>
                        {sg.name} (#{sg.id})
                      </option>
                    ))}
                  </Select>
                )}
                <button
                  type="button"
                  onClick={() => handleMikanBangumiFeed()}
                  disabled={loading}
                  title={`直接拉取 Mikan #${selectedSeries.mikan_bangumi_id} 专属 RSS，零错配`}
                  className="inline-flex items-center gap-1 rounded-lg border border-orange-500/50 bg-orange-500/15 px-2.5 py-1 font-medium text-orange-200 hover:bg-orange-500/25 disabled:opacity-50"
                >
                  <Rss className="h-3 w-3" /> Mikan 专属源
                </button>
              </>
            )}
            <Select
              value={targetDownloader}
              onChange={(e) => setTargetDownloader(e.target.value as '' | 'p115' | 'qbittorrent')}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-white"
            >
              <option value="">下载器: 按动画预设 ({downloaderLabel})</option>
              <option value="p115">强制推 115 云端</option>
              <option value="qbittorrent">强制推 qBittorrent</option>
            </Select>
          </div>
        </div>

        {/* Row 2: Type Tag Filters */}
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-800/80 pt-2.5 text-xs">
          <span className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap text-slate-400">
            <Filter className="h-3.5 w-3.5" /> 类型筛选：
          </span>
          <button
            type="button"
            onClick={() => setActiveTypeTags([])}
            className={`rounded-lg px-2.5 py-1 transition ${
              activeTypeTags.length === 0
                ? 'bg-indigo-600 text-white'
                : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
            }`}
          >
            全部{items.length > 0 ? ` (${items.length})` : ''}
          </button>
          {TYPE_TAGS.map((tag) => {
            const active = activeTypeTags.includes(tag.id)
            const cnt = typeTagCounts[tag.id]
            return (
              <button
                type="button"
                key={tag.id}
                onClick={() => toggleTypeTag(tag.id)}
                className={`rounded-lg px-2.5 py-1 transition ${
                  active
                    ? tag.activeCls
                    : 'bg-slate-800/80 text-slate-300 hover:bg-slate-700'
                }`}
              >
                {tag.label}
                {items.length > 0 && (
                  <span className={`ml-1 text-[10px] ${active ? 'text-white/80' : 'text-slate-500'}`}>
                    {cnt}
                  </span>
                )}
              </button>
            )
          })}
          {activeTypeTags.length > 0 && (
            <button
              type="button"
              onClick={() => setActiveTypeTags([])}
              className="ml-1 inline-flex items-center gap-1 text-slate-400 hover:text-white"
            >
              <RotateCcw className="h-3 w-3" /> 清空
            </button>
          )}
          {items.length > 0 && activeTypeTags.length > 0 && (
            <span className="ml-auto text-slate-400">
              匹配 <strong className="text-white">{filteredItems.length}</strong> / {items.length} 条
            </span>
          )}
        </div>
      </form>

      <div className="space-y-2">
        {filteredItems.map((item) => {
          const isBd = /bd/i.test(item.parsed.source || '') || BD_RE.test(item.title)
          return (
            <div
              key={item.guid}
              className="flex flex-col justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-3.5 sm:flex-row sm:items-center"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex items-center gap-2">
                  <p className="truncate text-sm font-medium text-white" title={item.title}>
                    {item.title}
                  </p>
                  {item.page_url && (
                    <a
                      href={item.page_url}
                      target="_blank"
                      rel="noreferrer"
                      className="shrink-0 text-slate-500 hover:text-indigo-400"
                      title="打开资源原帖"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-1.5 text-xs">
                  <span className="rounded bg-slate-800 px-2 py-0.5 uppercase text-slate-300">
                    {item.indexer_name}
                  </span>
                  {item.parsed.subgroup && (
                    <span className="rounded bg-indigo-500/20 px-2 py-0.5 text-indigo-300">
                      {item.parsed.subgroup}
                    </span>
                  )}
                  {isBd && (
                    <span className="rounded bg-fuchsia-500/25 px-2 py-0.5 font-semibold text-fuchsia-300">
                      BDRip
                    </span>
                  )}
                  {item.parsed.is_batch && (
                    <span className="rounded bg-violet-500/25 px-2 py-0.5 font-medium text-violet-200">
                      {item.parsed.episode_range
                        ? `合集 ${item.parsed.episode_range[0]}-${item.parsed.episode_range[1]}`
                        : '全集合集'}
                    </span>
                  )}
                  {item.parsed.resolution && (
                    <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-emerald-300">
                      {item.parsed.resolution}
                    </span>
                  )}
                  {item.parsed.source && !isBd && (
                    <span className="rounded bg-sky-500/20 px-2 py-0.5 text-sky-300">
                      {item.parsed.source}
                    </span>
                  )}
                  {item.parsed.episode !== null && (
                    <span className="rounded bg-amber-500/20 px-2 py-0.5 text-amber-300">
                      第 {item.parsed.episode} 话
                      {item.parsed.version && item.parsed.version > 1 ? ` v${item.parsed.version}` : ''}
                    </span>
                  )}
                  <span className="text-slate-400">{formatBytes(item.size_bytes)}</span>
                  {item.seeders !== null && (
                    <span className="text-emerald-400">做种 {item.seeders}</span>
                  )}
                </div>
              </div>
              <button
                onClick={() => handleGrab(item)}
                disabled={grabbingGuid === item.guid}
                className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50 ${
                  effectiveDownloader === 'qbittorrent'
                    ? 'bg-sky-600 hover:bg-sky-500'
                    : 'bg-emerald-600 hover:bg-emerald-500'
                }`}
              >
                <CloudDownload className="h-3.5 w-3.5" />
                {grabbingGuid === item.guid ? '提交中...' : grabBtnLabel}
              </button>
            </div>
          )
        })}
        {!loading && items.length === 0 && (
          <div className="rounded-2xl border border-dashed border-slate-800 py-14 text-center text-sm text-slate-500">
            输入关键词搜索，或点击上方「站点最新」快速浏览 MIKAN / DMHY / NYAA 最新发布
          </div>
        )}
        {!loading && items.length > 0 && filteredItems.length === 0 && (
          <div className="rounded-2xl border border-dashed border-slate-800 py-12 text-center text-sm text-slate-400">
            当前类型筛选条件下无匹配结果，可尝试放宽或清空类型筛选标签
          </div>
        )}
      </div>
    </div>
  )
}
