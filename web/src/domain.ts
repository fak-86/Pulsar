export type Kind = 'news' | 'paper' | 'repo' | 'discovery'
export interface Feedback {
  saved: boolean
  later: boolean
  read: boolean
  rating: '' | 'useful' | 'irrelevant' | 'duplicate' | 'missed'
  note: string
}
export interface Item {
  id: number
  kind: Kind
  source: string
  title: string
  display_title?: string
  event_id?: number
  url: string
  published: string | null
  excerpt: string
  version: string
  event_type: string
  links: string[]
  tags: string[]
  meta: Record<string, unknown>
  topics: string[]
  reason: string
  score: number
  summary: string
  basis: string
  details: Record<string, string>
  error?: string
  feedback: Feedback
}
export interface Results {
  items: Item[]
  total: number
}
export interface DigestEntry {
  id: number
  start: string
  end: string
  created: string
  version: number
  count: number
  failures: string[]
  status: 'ok' | 'partial' | 'failed' | 'empty'
}
export interface Digest extends DigestEntry {
  items: Item[]
  markdown: string
}
export interface Status {
  x_accounts?: number
  items: number
  saved: number
  later: number
  unread: number
  sources: number
  last_sync: string | null
  next_digest: string
  busy: boolean
}
export interface Topic {
  id: number
  name: string
  description: string
  keywords: string[]
  related: string[]
  preferences: string[]
  exclude: string[]
  required: string[]
  enabled: boolean
  priority: number
}
export interface Project {
  id: number
  name: string
  description: string
  share_cloud: boolean
}
export interface Source {
  id: number
  name: string
  kind: 'rss' | 'news' | 'arxiv' | 'github' | 'releases' | 'hn' | 'x'
  url: string
  query: string
  enabled: boolean
  interval_hours: number
  last_success: string | null
  last_attempt: string | null
  error: string
  count: number
}
export interface Watch {
  id: number
  term: string
  created: string
  status: 'pending' | 'found' | 'given_up'
  runs: number
  last_run: string | null
  found: number
  error: string
}
export interface Miss {
  id: number
  url: string
  note: string
  created: string
}
export interface Startup {
  can_shutdown: boolean
  resident: boolean
  supported: boolean
  installed: boolean
  enabled: boolean
  detail: string
}
export interface AISource {
  id: string
  kind: 'ollama' | 'openai' | 'anthropic' | 'gemini' | 'nvidia' | 'custom'
  name: string
  base_url: string
  model: string
  input_usd_per_million: number
  output_usd_per_million: number
}
export interface Settings {
  daily_time: string
  weekly_time: string
  weekday: number
  min_score: number
  topic_limit: number
  weight_relevance: number
  weight_priority: number
  weight_code: number
  weight_evidence: number
  learn: boolean
  ai_mode: 'disabled' | 'mock' | 'enabled'
  ai_sources: AISource[]
  ai_order: string[]
  monthly_budget_usd: number
  fulltext: boolean
  discord_channel: string
  discord_enabled: boolean
  notify_errors: boolean
}
export interface Usage {
  month: string
  input_tokens: number
  output_tokens: number
  cost_usd: number
  calls: number
  estimated_calls: number
}
