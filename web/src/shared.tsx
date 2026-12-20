import { createContext, useContext, useEffect, useRef, useId, type ReactNode } from 'react'
import {
  AlertCircle,
  Bookmark,
  Bot,
  Boxes,
  CodeXml,
  Eye,
  FileText,
  FlaskConical,
  LoaderCircle,
  Newspaper,
  Sparkles,
  X,
  type LucideIcon,
} from 'lucide-react'
import type { Feedback, Item, Kind, Status, Topic } from './domain'

export interface Runtime {
  revision: number
  status?: Status
  topics: Topic[]
  busy: string
  error?: string
  notice: (message: string, error?: boolean) => void
  run: (label: string, action: () => Promise<string | void>) => Promise<boolean>
  inspect: (item: Item) => void
  mark: (item: Item, value: Partial<Feedback>) => Promise<boolean>
  sync: (id?: number) => void
  preview: (filters?: Record<string, string>) => void
  publish: (regenerate?: boolean) => void
  shutdown: () => void
}
export const Context = createContext<Runtime | null>(null)
export function useApp() {
  const state = useContext(Context)
  if (!state) throw new Error('缺少應用狀態')
  return state
}
export const kinds: Record<Kind, [string, LucideIcon]> = {
  news: ['AI 技術', Newspaper],
  paper: ['研究論文', FileText],
  repo: ['開源專案', CodeXml],
  discovery: ['意外發現', Sparkles],
}
export const kindKeys = Object.keys(kinds) as Kind[]
export function TopicIcon({ name }: { name: string }) {
  const [Icon, color] = /Agent/i.test(name)
    ? ([Bot, 'purple'] as const)
    : /視覺|vision/i.test(name)
      ? ([Eye, 'blue'] as const)
      : /Physical/i.test(name)
        ? ([Boxes, 'orange'] as const)
        : /開源|工具/.test(name)
          ? ([CodeXml, 'green'] as const)
          : ([FlaskConical, 'blue'] as const)
  return (
    <span className={'topicIcon ' + color}>
      <Icon size={18} />
    </span>
  )
}
export function Heading({
  title,
  desc,
  children,
}: {
  title: string
  desc?: ReactNode
  children?: ReactNode
}) {
  return (
    <div className="pageHead">
      <div>
        <h1>{title}</h1>
        {desc && <p>{desc}</p>}
      </div>
      {children && <div className="actions">{children}</div>}
    </div>
  )
}
export function Empty({
  icon: Icon = Bookmark,
  title,
  children,
  action,
}: {
  icon?: LucideIcon
  title: string
  children?: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="empty">
      <span className="emptyIcon">
        <Icon size={26} />
      </span>
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {action}
    </div>
  )
}
export function Loading({ error, retry }: { error?: string; retry?: () => void }) {
  return error ? (
    <div role="alert" className="prompt warn">
      <AlertCircle />
      {error}
      {retry && <button onClick={retry}>重試</button>}
    </div>
  ) : (
    <div role="status" className="loader">
      <LoaderCircle className="spin" />
      讀取中
    </div>
  )
}
export function Modal({
  title,
  close,
  children,
  wide = false,
}: {
  title: string
  close: () => void
  children: ReactNode
  wide?: boolean
}) {
  const { error } = useApp()
  const ref = useRef<HTMLDialogElement>(null)
  const name = useId()
  useEffect(() => {
    const d = ref.current!
    d.showModal()
    return () => d.close()
  }, [])
  return (
    <dialog
      ref={ref}
      aria-labelledby={name}
      className={wide ? 'wide' : ''}
      onCancel={(event) => {
        event.preventDefault()
        close()
      }}
      onClick={(event) => {
        if (event.target === ref.current) close()
      }}
    >
      <div className="dialogBody">
        <header>
          <h2 id={name}>{title}</h2>
          <button className="icon" onClick={close} aria-label="關閉">
            <X />
          </button>
        </header>
        {error && (
          <div role="alert" className="prompt warn">
            {error}
          </div>
        )}
        {children}
      </div>
    </dialog>
  )
}

export function TextField({
  label,
  hint,
  value,
  set,
  multiline = false,
  type = 'text',
  placeholder,
  required = false,
  list,
  min,
  max,
  step,
  disabled = false,
}: {
  label: string
  hint?: string
  value: string
  set: (s: string) => void
  multiline?: boolean
  type?: string
  placeholder?: string
  required?: boolean
  list?: string
  min?: number
  max?: number
  step?: number
  disabled?: boolean
}) {
  const attrs = {
    value,
    required,
    placeholder,
    disabled,
    onChange: (e: { target: { value: string } }) => set(e.target.value),
  }
  return (
    <label className="field">
      {label}
      {multiline ? (
        <textarea rows={4} {...attrs} />
      ) : (
        <input type={type} min={min} max={max} step={step} list={list} {...attrs} />
      )}
      {hint && <small>{hint}</small>}
    </label>
  )
}
export function Switch({
  label,
  checked,
  onChange,
  disabled,
  compact,
}: {
  label: string
  checked: boolean
  onChange: (b: boolean) => void
  disabled?: boolean
  compact?: boolean
}) {
  return (
    <label className="switch">
      <input
        aria-label={label}
        type="checkbox"
        role="switch"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        disabled={disabled}
      />
      {!compact && <span>{label}</span>}
    </label>
  )
}
export function Save({
  onCancel,
  disabled,
  label = '儲存',
}: {
  onCancel?: () => void
  disabled?: boolean
  label?: string
}) {
  const { busy } = useApp()
  return (
    <div className="actions right">
      {onCancel && (
        <button type="button" onClick={onCancel}>
          取消
        </button>
      )}
      <button className="primary" type="submit" disabled={!!busy || disabled}>
        {label}
      </button>
    </div>
  )
}
export function Outside({ url, children }: { url: string; children?: ReactNode }) {
  return /^https?:\/\//i.test(url) ? (
    <a className="out" href={url} target="_blank" rel="noopener noreferrer">
      {children || url}
    </a>
  ) : null
}
