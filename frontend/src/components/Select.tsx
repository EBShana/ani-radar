import React, {
  Children,
  isValidElement,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown } from 'lucide-react'

interface ParsedOption {
  value: string
  label: string
  disabled?: boolean
  group?: string
}

function extractText(node: React.ReactNode): string {
  if (node == null || typeof node === 'boolean') return ''
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(extractText).join('')
  if (isValidElement<{ children?: React.ReactNode }>(node)) {
    return extractText(node.props.children)
  }
  return ''
}

function parseOptions(children: React.ReactNode, group?: string): ParsedOption[] {
  const result: ParsedOption[] = []
  Children.forEach(children, (child) => {
    if (!isValidElement(child)) return
    if (child.type === React.Fragment) {
      const props = child.props as { children?: React.ReactNode }
      result.push(...parseOptions(props.children, group))
      return
    }
    if (child.type === 'optgroup') {
      const props = child.props as { label?: string; children?: React.ReactNode }
      result.push(...parseOptions(props.children, props.label || ''))
      return
    }
    if (child.type === 'option') {
      const props = child.props as {
        value?: string | number
        disabled?: boolean
        children?: React.ReactNode
      }
      const label = extractText(props.children)
      const val = props.value !== undefined ? String(props.value) : label
      result.push({
        value: val,
        label,
        disabled: Boolean(props.disabled),
        group,
      })
    }
  })
  return result
}

export interface SelectChangeEvent {
  target: { value: string }
}

export interface SelectProps {
  value?: string | number
  onChange?: (e: SelectChangeEvent) => void
  children?: React.ReactNode
  className?: string
  disabled?: boolean
  title?: string
  placeholder?: string
  id?: string
  name?: string
}

interface MenuCoords {
  top?: number
  bottom?: number
  left: number
  minWidth: number
  maxHeight: number
}

export function Select({
  value,
  onChange,
  children,
  className = '',
  disabled = false,
  title,
  placeholder,
  id,
}: SelectProps) {
  const options = useMemo(() => parseOptions(children), [children])
  const currentValue = value !== undefined && value !== null ? String(value) : ''
  const selectedOpt = useMemo(
    () => options.find((o) => o.value === currentValue) || options[0],
    [options, currentValue],
  )

  const [open, setOpen] = useState(false)
  const [highlightIdx, setHighlightIdx] = useState(0)
  const [coords, setCoords] = useState<MenuCoords | null>(null)

  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)

  function updateCoords() {
    const el = triggerRef.current
    if (!el) return
    const rect = el.getBoundingClientRect()
    const pad = 10
    const spaceBelow = window.innerHeight - rect.bottom - pad
    const spaceAbove = rect.top - pad
    const openUp = spaceBelow < 180 && spaceAbove > spaceBelow
    const maxHeight = Math.max(120, Math.min(280, openUp ? spaceAbove : spaceBelow))
    const minWidth = Math.max(rect.width, 132)
    const maxLeft = Math.max(pad, window.innerWidth - minWidth - pad)
    const left = Math.min(Math.max(pad, rect.left), maxLeft)
    setCoords(
      openUp
        ? { bottom: window.innerHeight - rect.top + 6, left, minWidth, maxHeight }
        : { top: rect.bottom + 6, left, minWidth, maxHeight },
    )
  }

  useLayoutEffect(() => {
    if (!open) return
    updateCoords()
    const idx = options.findIndex((o) => o.value === currentValue && !o.disabled)
    setHighlightIdx(idx >= 0 ? idx : 0)
  }, [open, currentValue, options])

  useEffect(() => {
    if (!open) return
    function onDocMouseDown(e: MouseEvent) {
      const target = e.target as Node
      if (triggerRef.current?.contains(target)) return
      if (menuRef.current?.contains(target)) return
      setOpen(false)
    }
    function onScroll(e: Event) {
      if (menuRef.current && e.target instanceof Node && menuRef.current.contains(e.target)) {
        return
      }
      updateCoords()
    }
    function onResize() {
      updateCoords()
    }
    document.addEventListener('mousedown', onDocMouseDown)
    window.addEventListener('scroll', onScroll, true)
    window.addEventListener('resize', onResize)
    return () => {
      document.removeEventListener('mousedown', onDocMouseDown)
      window.removeEventListener('scroll', onScroll, true)
      window.removeEventListener('resize', onResize)
    }
  }, [open])

  function selectOption(opt: ParsedOption) {
    if (opt.disabled) return
    setOpen(false)
    if (opt.value !== currentValue) {
      onChange?.({ target: { value: opt.value } })
    }
    triggerRef.current?.focus()
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLButtonElement>) {
    if (disabled) return
    if (!open) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault()
        setOpen(true)
      }
      return
    }
    if (e.key === 'Escape') {
      e.preventDefault()
      setOpen(false)
      return
    }
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      setHighlightIdx((prev) => {
        for (let step = 1; step <= options.length; step++) {
          const next = (prev + step) % options.length
          if (!options[next]?.disabled) return next
        }
        return prev
      })
      return
    }
    if (e.key === 'ArrowUp') {
      e.preventDefault()
      setHighlightIdx((prev) => {
        for (let step = 1; step <= options.length; step++) {
          const next = (prev - step + options.length) % options.length
          if (!options[next]?.disabled) return next
        }
        return prev
      })
      return
    }
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      const opt = options[highlightIdx]
      if (opt && !opt.disabled) selectOption(opt)
    }
  }

  return (
    <>
      <button
        ref={triggerRef}
        id={id}
        type="button"
        disabled={disabled}
        title={title}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={(e) => {
          e.preventDefault()
          if (!disabled) setOpen((v) => !v)
        }}
        onKeyDown={handleKeyDown}
        className={`inline-flex items-center justify-between gap-2 text-left transition cursor-pointer disabled:cursor-not-allowed hover:border-indigo-500/60 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 ${
          open ? 'border-indigo-500 ring-2 ring-indigo-500/20' : ''
        } ${className}`}
      >
        <span className="min-w-0 flex-1 truncate">
          {selectedOpt ? selectedOpt.label : placeholder || ''}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-slate-400 transition-transform duration-150 ${
            open ? 'rotate-180 text-indigo-400' : ''
          }`}
        />
      </button>

      {open &&
        coords &&
        createPortal(
          <div
            ref={menuRef}
            role="listbox"
            onClick={(e) => e.stopPropagation()}
            onMouseDown={(e) => e.stopPropagation()}
            style={{
              position: 'fixed',
              top: coords.top,
              bottom: coords.bottom,
              left: coords.left,
              minWidth: coords.minWidth,
              maxWidth: Math.min(420, window.innerWidth - 20),
              maxHeight: coords.maxHeight,
              zIndex: 90,
            }}
            className="overflow-y-auto rounded-xl border border-slate-700/90 bg-slate-900/95 p-1 shadow-2xl shadow-black/60 backdrop-blur-md"
          >
            {options.map((opt, idx) => {
              const isSelected = opt.value === currentValue
              const isHighlighted = idx === highlightIdx
              const prevGroup = idx > 0 ? options[idx - 1].group : undefined
              const showGroupHeader = opt.group && opt.group !== prevGroup
              return (
                <React.Fragment key={`${opt.value}-${idx}`}>
                  {showGroupHeader && (
                    <div className="px-2.5 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                      {opt.group}
                    </div>
                  )}
                  <button
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    disabled={opt.disabled}
                    onMouseEnter={() => setHighlightIdx(idx)}
                    onClick={(e) => {
                      e.preventDefault()
                      e.stopPropagation()
                      selectOption(opt)
                    }}
                    className={`flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-xs transition ${
                      opt.disabled
                        ? 'cursor-not-allowed text-slate-600'
                        : isSelected
                          ? 'bg-indigo-600/25 font-medium text-indigo-200'
                          : isHighlighted
                            ? 'bg-slate-800/90 text-white'
                            : 'text-slate-200 hover:bg-slate-800/80'
                    }`}
                  >
                    <span className="min-w-0 flex-1 truncate">{opt.label}</span>
                    {isSelected && <Check className="h-3.5 w-3.5 shrink-0 text-indigo-400" />}
                  </button>
                </React.Fragment>
              )
            })}
          </div>,
          document.body,
        )}
    </>
  )
}
