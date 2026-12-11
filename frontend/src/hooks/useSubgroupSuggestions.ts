import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { TagSuggestion } from '../components/TagListInput'

const CATEGORY_BADGE: Record<string, string> = {
  both: '追更/BD',
  bd: 'BD',
  web: '追更',
}

export function useSubgroupSuggestions(scope: 'all' | 'web' | 'bd' = 'web'): TagSuggestion[] {
  const query = useQuery({
    queryKey: ['known-subgroups', scope],
    queryFn: () => api.listKnownSubgroups(scope),
    staleTime: 60_000,
  })

  return useMemo(() => {
    const items = query.data?.items || []
    return items.map((it) => ({
      value: it.name,
      aliases: it.aliases || [],
      badge: it.source === 'discovered' ? '发现' : CATEGORY_BADGE[it.category] || '',
      pinyin: it.pinyin || '',
      initials: it.initials || '',
    }))
  }, [query.data])
}

export const COMMON_RESOLUTION_SUGGESTIONS: TagSuggestion[] = [
  { value: '1080p', aliases: ['1080P', 'FHD'], badge: '推荐' },
  { value: '2160p', aliases: ['4K', 'UHD'], badge: '高画质' },
  { value: '720p', aliases: ['720P', 'HD'] },
  { value: '480p', aliases: ['SD'] },
]

export const COMMON_EXCLUDE_SUGGESTIONS: TagSuggestion[] = [
  { value: '生肉', pinyin: 'shengrou', initials: 'sr', badge: '常用' },
  { value: '720p', aliases: ['720P'], badge: '常用' },
  { value: 'RAW', aliases: ['raw'], badge: '常用' },
  { value: '繁体', pinyin: 'fanti', initials: 'ft' },
  { value: 'CHT', aliases: ['BIG5'] },
  { value: '合集', pinyin: 'heji', initials: 'hj' },
  { value: '总集篇', pinyin: 'zongjipian', initials: 'zjp' },
  { value: '特别篇', pinyin: 'tebiepian', initials: 'tbp' },
  { value: '内嵌', pinyin: 'neiqian', initials: 'nq' },
  { value: 'MP4', aliases: ['mp4'] },
]

export const COMMON_INCLUDE_SUGGESTIONS: TagSuggestion[] = [
  { value: '简日', pinyin: 'jianri', initials: 'jr', badge: '常用' },
  { value: '简繁', pinyin: 'jianfan', initials: 'jf', badge: '常用' },
  { value: 'CHS', aliases: ['SC', '简体'], pinyin: 'jianti', initials: 'jt' },
  { value: '内封', pinyin: 'neifeng', initials: 'nf' },
  { value: '双语', pinyin: 'shuangyu', initials: 'sy' },
  { value: 'HEVC', aliases: ['x265', 'H265'] },
  { value: '10bit', aliases: ['Ma10p'] },
]

export const COMMON_BD_INCLUDE_SUGGESTIONS: TagSuggestion[] = [
  { value: '简|繁|CHS|CHT|内封|外挂|字幕', pinyin: 'jianfanzimu', initials: 'jfzm', badge: '推荐中字' },
  { value: '简|CHS|SC|简日|简繁', pinyin: 'jianti', initials: 'jt', badge: '仅简体' },
  { value: '双语|简日|繁日', pinyin: 'shuangyu', initials: 'sy' },
  { value: 'HEVC|x265|H265', aliases: ['HEVC'] },
  { value: '10bit|Ma10p|Hi10p', aliases: ['10bit'] },
]
