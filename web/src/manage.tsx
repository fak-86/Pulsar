import { useState, type ReactNode } from 'react'
import { ArrowUpRight, FlaskConical, Folder, Pencil, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { api, stamp, useData } from './api'
import {
  Empty,
  Heading,
  Loading,
  Modal,
  Save,
  Switch,
  TextField,
  TopicIcon,
  useApp,
} from './shared'
import type { Project, Source, Topic } from './domain'

type RecordType = Topic | Project | Source
function Editor({
  title,
  path,
  item,
  close,
  body,
  children,
}: {
  title: string
  path: string
  item: RecordType
  close: () => void
  body: object
  children: ReactNode
}) {
  const { run, busy } = useApp()
  function send(remove = false) {
    if (remove && !confirm('確定刪除「' + item.name + '」？已歸檔的週報會保留。')) return
    const label = (remove ? '刪除' : '儲存') + title
    run(label, async () => {
      const url = path + (item.id ? '/' + item.id : '')
      if (remove) await api(url, 'DELETE')
      else await api(url, item.id ? 'PUT' : 'POST', body)
      close()
      return label + '完成'
    })
  }
  return (
    <Modal title={(item.id ? '編輯' : '新增') + title} close={close}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault()
          send()
        }}
      >
        {children}
        <div className="between">
          {item.id > 0 ? (
            <button
              type="button"
              disabled={!!busy}
              className="text danger"
              onClick={() => send(true)}
            >
              <Trash2 />
              刪除
            </button>
          ) : (
            <span />
          )}
          <Save onCancel={close} />
        </div>
      </form>
    </Modal>
  )
}
const words = {
  keywords: '直接搜尋詞',
  related: '延伸搜尋詞 · 低權重',
  preferences: '偏好詞 · 提高相關性',
  required: '必要詞 · 全部須符合',
  exclude: '排除詞 · 任一命中即排除',
}
const fields = Object.keys(words) as (keyof typeof words)[]
const emptyTopic: Topic = {
  id: 0,
  name: '',
  description: '',
  priority: 3,
  enabled: true,
  keywords: [],
  related: [],
  preferences: [],
  exclude: [],
  required: [],
}
const emptyProject: Project = { id: 0, name: '', description: '', share_cloud: false }
export function terms(text: string) {
  return [
    ...new Set(
      text
        .split(/[,，、\n]+/)
        .map((v) => v.trim())
        .filter(Boolean),
    ),
  ]
}
function TopicForm({ topic, close }: { topic: Topic; close: () => void }) {
  const [value, set] = useState(topic)
  const [draft, input] = useState<Record<string, string>>(() =>
    Object.fromEntries(fields.map((k) => [k, topic[k].join(', ')])),
  )
  const body = { ...value, ...Object.fromEntries(fields.map((k) => [k, terms(draft[k])])) }
  return (
    <Editor path="/topics" item={topic} title="追蹤主題" close={close} body={body}>
      <div className="grid">
        <TextField
          label="主題名稱"
          value={value.name}
          set={(name) => set({ ...value, name })}
          required
        />
        <label>
          優先度
          <select
            value={value.priority}
            onChange={(e) => set({ ...value, priority: Number(e.target.value) })}
          >
            {[5, 4, 3, 2, 1].map((n) => (
              <option key={n} value={n}>
                {n}
                {n === 5 ? ' · 最高' : ''}
              </option>
            ))}
          </select>
        </label>
      </div>
      <TextField
        label="想知道什麼？"
        value={value.description}
        set={(description) => set({ ...value, description })}
        multiline
      />
      <small>用逗號、頓號或換行分隔多個搜尋詞。主題至少需要直接或延伸搜尋詞才能命中。</small>
      {fields.map((key) => (
        <TextField
          key={key}
          label={words[key]}
          value={draft[key]}
          set={(v) => input({ ...draft, [key]: v })}
          multiline={key === 'keywords'}
          required={key === 'keywords' && !terms(draft.related).length}
        />
      ))}
      <Switch
        label="啟用追蹤"
        checked={value.enabled}
        onChange={(enabled) => set({ ...value, enabled })}
      />
    </Editor>
  )
}
function ProjectForm({ project, close }: { project: Project; close: () => void }) {
  const [value, set] = useState(project)
  return (
    <Editor path="/projects" title="個人專案" item={project} close={close} body={value}>
      <TextField
        label="專案名稱"
        value={value.name}
        required
        set={(name) => set({ ...value, name })}
      />
      <TextField
        label="專案背景"
        hint="寫下目標、目前遇到的問題和限制，讓模型判斷哪些方法能實際應用。"
        value={value.description}
        set={(description) => set({ ...value, description })}
        multiline
      />
      <Switch
        label="允許傳送此專案背景給雲端摘要模型"
        checked={value.share_cloud}
        onChange={(share_cloud) => set({ ...value, share_cloud })}
      />
    </Editor>
  )
}
function Edit({ name, action }: { name: string; action: () => void }) {
  return (
    <button className="icon" title={'編輯 ' + name} aria-label={'編輯 ' + name} onClick={action}>
      <Pencil />
    </button>
  )
}
function approveX(action: string) {
  return confirm(
    '即將' +
      action +
      '。X 官方 API 需要 Bearer Token，測試與同步都可能產生費用，且不計入模型預算。確定繼續嗎？',
  )
}
function Toggle({ item, path }: { item: Source | Topic; path: string }) {
  const { run, busy } = useApp()
  return (
    <Switch
      label={'啟用 ' + item.name}
      checked={item.enabled}
      disabled={!!busy}
      compact
      onChange={(enabled) => {
        if ('kind' in item && item.kind === 'x' && enabled && !approveX('啟用此 X 帳號的定期同步'))
          return
        run('更新設定', async () => {
          await api(path + '/' + item.id, 'PUT', { enabled })
          return (enabled ? '已啟用 ' : '已暫停 ') + item.name
        })
      }}
    />
  )
}
export function Topics() {
  const { topics, revision } = useApp()
  const [topic, edit] = useState<Topic>()
  const [project, update] = useState<Project>()
  const projects = useData<Project[]>('/projects', revision)
  return (
    <>
      <Heading title="追蹤主題" desc="設定關心的問題、搜尋詞與偏好。暫停追蹤會保留歷史週報。">
        <button className="primary" onClick={() => edit(emptyTopic)}>
          <Plus />
          新增主題
        </button>
      </Heading>
      <div className="topicGrid">
        {topics.map((t) => (
          <section key={t.id} className="panel stack">
            <div className="between">
              <h3>
                <TopicIcon name={t.name} />
                {t.name}
              </h3>
              <div className="actions">
                <Toggle path="/topics" item={t} />
                <Edit name={t.name} action={() => edit(t)} />
              </div>
            </div>
            <p>{t.description || '尚未填寫問題'}</p>
            <div className="tags">
              {t.keywords.slice(0, 5).map((w) => (
                <span key={w}>{w}</span>
              ))}
              {t.keywords.length > 5 && <span>+{t.keywords.length - 5}</span>}
            </div>
            <div className="between">
              <small>
                優先度 {t.priority} / 5{!t.enabled && ' · 暫停追蹤'}
              </small>
              {t.enabled && (
                <a className="more" href={'#explore?topic=' + encodeURIComponent(t.name)}>
                  查看情報
                  <ArrowUpRight />
                </a>
              )}
            </div>
          </section>
        ))}
      </div>
      <div className="between sectionTitle">
        <h2>個人專案</h2>
        <button onClick={() => update(emptyProject)}>
          <Plus />
          新增專案
        </button>
      </div>
      {!projects.data ? (
        <Loading {...projects} />
      ) : !projects.data.length ? (
        <Empty title="尚未建立專案" icon={Folder}>
          加入應用背景，讓摘要更貼近你的研究需求。預設僅供本地模型使用。
        </Empty>
      ) : (
        projects.data.map((p) => (
          <div className="panel simple" key={p.id}>
            <div className="between">
              <h3>{p.name}</h3>
              <Edit name={p.name} action={() => update(p)} />
            </div>
            <p>{p.description}</p>
            <small>{p.share_cloud ? '允許雲端分析' : '僅供本地模型使用'}</small>
          </div>
        ))
      )}
      {topic && <TopicForm topic={topic} close={() => edit(undefined)} />}
      {project && <ProjectForm project={project} close={() => update(undefined)} />}
    </>
  )
}

const labels = {
  x: 'X 公開帳號',
  rss: 'RSS / Atom',
  news: '官方網站',
  github: 'GitHub Search',
  releases: 'GitHub Releases',
  arxiv: 'arXiv',
  hn: 'Hacker News',
}
const emptySource: Source = {
  id: 0,
  name: '',
  url: '',
  kind: 'rss',
  query: '',
  interval_hours: 24,
  enabled: true,
  error: '',
  count: 0,
  last_attempt: null,
  last_success: null,
}
function SourceForm({ source, close }: { source: Source; close: () => void }) {
  const [value, set] = useState(source)
  const { id, name, kind, url, query, interval_hours, enabled } = value
  return (
    <Editor
      path="/sources"
      item={source}
      title="情報來源"
      close={close}
      body={{ name, kind, url, query, interval_hours, enabled }}
    >
      <TextField label="名稱" value={name} set={(name) => set({ ...value, name })} required />
      <label>
        類型
        <select
          value={kind}
          disabled={!!id}
          onChange={(e) => {
            const kind = e.target.value as Source['kind']
            set({
              ...value,
              kind,
              enabled: kind !== 'x',
              url: kind === 'github' ? 'https://api.github.com/search/repositories' : '',
              query: '',
            })
          }}
        >
          {(id ? [kind] : (['rss', 'releases', 'github', 'x'] as const)).map((k) => (
            <option key={k} value={k}>
              {labels[k]}
            </option>
          ))}
        </select>
      </label>
      <TextField
        label="網址"
        type="url"
        required
        value={url}
        set={(url) => set({ ...value, url })}
        disabled={!['rss', 'releases', 'x'].includes(kind)}
        hint={
          kind === 'rss'
            ? '可以填 RSS 或 Atom，也可以填一般網站或部落格首頁，系統會自動找它的訂閱網址。'
            : undefined
        }
        placeholder={
          kind === 'x'
            ? 'https://x.com/username'
            : kind === 'releases'
              ? 'https://github.com/owner/repo'
              : 'https://…'
        }
      />
      {kind === 'x' && (
        <div className="prompt warn">
          每個來源只追蹤一個公開帳號。請先在「系統設定 → 連線與金鑰」設定 X Bearer
          Token，再手動啟用。使用 X 官方 API 測試與同步都可能產生費用，不計入模型預算。
        </div>
      )}
      {['arxiv', 'github', 'hn'].includes(kind) && (
        <TextField
          label={kind === 'arxiv' ? '領域代碼' : '搜尋條件'}
          value={query}
          set={(query) => set({ ...value, query })}
          hint={
            kind === 'github'
              ? '留空時將最高優先的六個主題各前四個搜尋詞傳送至 GitHub。輸入 active 則探索近期熱門專案。'
              : kind === 'arxiv'
                ? '以逗號分隔領域代碼。留空使用預設六類，包含機器人學（cs.RO），用來找 Physical AI 論文。'
                : '僅搜尋 Show HN。'
          }
        />
      )}
      <TextField
        label="同步間隔（小時）"
        type="number"
        hint="排程執行時會檢查是否已達間隔。"
        required
        min={1}
        max={8760}
        value={String(interval_hours || '')}
        set={(v) => set({ ...value, interval_hours: Number(v) })}
      />
      <Switch
        label="啟用來源"
        checked={enabled}
        onChange={(enabled) => {
          if (kind === 'x' && enabled && !approveX('啟用此 X 帳號的定期同步')) return
          set({ ...value, enabled })
        }}
      />
    </Editor>
  )
}
export function Sources() {
  const { revision, busy, run, sync } = useApp()
  const result = useData<Source[]>('/sources', revision)
  const [source, edit] = useState<Source>()
  const [filter, choose] = useState('')
  const rows = result.data?.filter(
    (s) => !filter || (filter === 'errors' ? !!s.error : filter === 'off' ? !s.enabled : s.enabled),
  )
  return (
    <>
      <Heading title="來源管理" desc="個別測試來源或同步全部已啟用的來源。">
        <button disabled={!!busy} onClick={() => sync()}>
          <RefreshCw />
          全部同步
        </button>
        <button className="primary" onClick={() => edit(emptySource)}>
          <Plus />
          新增來源
        </button>
      </Heading>
      <details className="spaced sourceHelp">
        <summary>如何判讀來源狀態？</summary>
        <p>
          「測試」會連線檢查資料，不寫入情報。「同步」會更新本機資料及最後成功時間。筆數為最近一次成功取回的資料量，包含可能重複的內容。成功但零筆代表查詢期間沒有符合的更新。
        </p>
        <p>
          「有異常」表示最近一次同步失敗。請依錯誤檢查網址、連線或額度，再單獨同步。已停用的來源不參與全部同步和排程。X
          帳號須先啟用才能測試。
        </p>
        <p>
          X 公開帳號需要 X Bearer Token，手動啟用後會納入排程。測試和同步皆可能產生 API
          費用。公開討論僅供追蹤線索，技術主張請回到原始資料確認。
        </p>
      </details>
      <div className="between">
        <div className="tabs">
          {Object.entries({ '': '全部', on: '啟用中', errors: '有異常', off: '已停用' }).map(
            ([k, v]) => (
              <button key={k} aria-pressed={filter === k} onClick={() => choose(k)}>
                {v}
              </button>
            ),
          )}
        </div>
        <small>{rows?.length || 0} 個來源</small>
      </div>
      {!rows ? (
        <Loading {...result} />
      ) : !rows.length ? (
        <Empty title="此分類沒有來源" />
      ) : (
        rows.map((s) => (
          <div className="sourceRow" key={s.id}>
            <div>
              <h3>
                {s.name}
                <span className="pill">{labels[s.kind]}</span>
              </h3>
              {s.kind === 'x' && <p>{s.url} · X API 可能計費</p>}
              <p>
                {!s.enabled
                  ? '已停用'
                  : s.last_success
                    ? '上次成功 ' + stamp(s.last_success)
                    : '尚未同步成功'}
                　·　每 {s.interval_hours} 小時　·　{s.count} 筆
              </p>
              {s.error && (
                <div className="error">
                  {s.last_attempt && stamp(s.last_attempt) + ' '}
                  {s.error}
                </div>
              )}
            </div>
            <div className="actions">
              <button
                disabled={!!busy || (s.kind === 'x' && !s.enabled)}
                title={s.kind === 'x' && !s.enabled ? '請先啟用 X 帳號' : '測試'}
                onClick={() => {
                  if (s.kind === 'x' && !approveX('測試此 X 帳號')) return
                  run('測試來源', async () => {
                    const { count } = await api<{ count: number }>(
                      '/sources/' + s.id + '/test',
                      'POST',
                      {},
                    )
                    return s.name + ' 測試成功，取得 ' + count + ' 筆資料'
                  })
                }}
              >
                <FlaskConical />
                測試
              </button>
              <button
                disabled={!!busy || !s.enabled}
                onClick={() => {
                  if (s.kind !== 'x' || approveX('同步此 X 帳號')) sync(s.id)
                }}
              >
                <RefreshCw />
                同步
              </button>
              <Edit name={s.name} action={() => edit(s)} />
              <Toggle path="/sources" item={s} />
            </div>
          </div>
        ))
      )}
      {source && <SourceForm source={source} close={() => edit(undefined)} />}
    </>
  )
}
