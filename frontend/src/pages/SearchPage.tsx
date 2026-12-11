import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CloudDownload, Rss, Search } from 'lucide-react'
import { api, formatBytes, type ReleaseItem } from '../api'

export function SearchPage() {
  const qc = useQueryClient()
  const [keyword, setKeyword] = useState('')
  const [selectedChannels, setSelectedChannels] = useState<string[]>(['mikan', 'dmhy', 'nyaa'])
  const [targetSeriesId, setTargetSeriesId] = useState<string>('')
  const [targetDownloader, setTargetDownloader] = useState<'' | 'p115' | 'qbittorrent'>('')
  const [items, setItems] = useState<ReleaseItem[]>([])
  const [loading, setLoading] = useState(false)
  const [statusMsg, setStatusMsg] = useState('')

  const seriesQuery = useQuery({ queryKey: ['series'], queryFn: api.listSeries })

  function toggleChannel(ch: string) {
    setSelectedChannels((prev) =>
      prev.includes(ch) ? prev.filter((x) => x !== ch) : [...prev, ch],
    )
  }

  async function handleSearch(e: React.FormEvent) {
    e.preventDefault()
    if (!keyword.trim() || selectedChannels.length === 0) return
    setLoading(true)
    setStatusMsg('')
    try {
      const res = await api.searchIndexers(keyword.trim(), selectedChannels.join(','))
      setItems(res.items)
      if (Object.keys(res.errors).length > 0) {
        setStatusMsg(`部分渠道报错: ${JSON.stringify(res.errors)}`)
      }
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }

  async function handleLatest(ch: string) {
    setLoading(true)
    setStatusMsg('')
    try {
      const res = await api.latestIndexers(ch, 30)
      setItems(res.items)
      setStatusMsg(`已拉取 ${ch.toUpperCase()} 最新 ${res.total} 条发布`)
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : String(err))
    } finally {
      setLoading(false)
    }
  }

  async function handleGrab(item: ReleaseItem) {
    if (!targetSeriesId) {
      setStatusMsg('请先在上方选择要归属的已订阅番剧，确保入库携带固定 Bangumi/TMDB ID')
      return
    }
    setStatusMsg('正在提交 115 离线下载...')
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
      setStatusMsg(`已提交 115 离线任务: ${task.id} (${task.status})`)
      qc.invalidateQueries({ queryKey: ['tasks'] })
    } catch (err) {
      setStatusMsg(`提交失败: ${err instanceof Error ? err.message : String(err)}`)
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">聚合资源搜索</h1>
        <p className="text-sm text-slate-400">
          跨 Mikan RSS / DMHY / Nyaa 同步检索、去重与自动解析字幕组/分辨率/集数
        </p>
      </div>

      <form onSubmit={handleSearch} className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="输入动漫关键词，如 芙莉莲 / Kusuriya / LoliHouse"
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

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-slate-400">渠道：</span>
            {['mikan', 'dmhy', 'nyaa'].map((ch) => (
              <button
                type="button"
                key={ch}
                onClick={() => toggleChannel(ch)}
                className={`rounded-lg px-2.5 py-1 font-medium uppercase ${
                  selectedChannels.includes(ch)
                    ? 'bg-indigo-500/20 text-indigo-300 ring-1 ring-indigo-500/40'
                    : 'bg-slate-800 text-slate-500'
                }`}
              >
                {ch}
              </button>
            ))}
            <span className="ml-2 text-slate-500">|</span>
            {['mikan', 'dmhy', 'nyaa'].map((ch) => (
              <button
                type="button"
                key={`latest-${ch}`}
                onClick={() => handleLatest(ch)}
                className="inline-flex items-center gap-1 rounded-lg bg-slate-800 px-2.5 py-1 text-slate-300 hover:bg-slate-700"
              >
                <Rss className="h-3 w-3 text-amber-400" /> {ch.toUpperCase()} 最新
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="text-slate-400">归属番剧：</span>
            <select
              value={targetSeriesId}
              onChange={(e) => setTargetSeriesId(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-white"
            >
              <option value="">-- 选择已订阅番剧 --</option>
              {(seriesQuery.data || []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.title} (S{s.season})
                </option>
              ))}
            </select>
            <select
              value={targetDownloader}
              onChange={(e) => setTargetDownloader(e.target.value as '' | 'p115' | 'qbittorrent')}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-white"
            >
              <option value="">下载器: 按番剧预设</option>
              <option value="p115">强制推 115 云端</option>
              <option value="qbittorrent">强制推 qBittorrent</option>
            </select>
          </div>
        </div>
      </form>

      {statusMsg && (
        <div className="rounded-xl border border-slate-700 bg-slate-900 px-4 py-2.5 text-sm text-indigo-300">
          {statusMsg}
        </div>
      )}

      <div className="space-y-2">
        {items.map((item) => (
          <div
            key={item.guid}
            className="flex flex-col justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-3.5 sm:flex-row sm:items-center"
          >
            <div className="min-w-0 flex-1 space-y-1">
              <p className="truncate text-sm font-medium text-white">{item.title}</p>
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
                {item.parsed.source && (
                  <span className="rounded bg-sky-500/20 px-2 py-0.5 text-sky-300">
                    {item.parsed.source}
                  </span>
                )}
                {item.parsed.episode !== null && (
                  <span className="rounded bg-amber-500/20 px-2 py-0.5 text-amber-300">
                    第 {item.parsed.episode} 话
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
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500"
            >
              <CloudDownload className="h-3.5 w-3.5" /> 推送 115
            </button>
          </div>
        ))}
      </div>
    </div>
  )
}
