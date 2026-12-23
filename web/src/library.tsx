import { useEffect, useState } from 'react'
import {
  ArrowUpRight,
  Bookmark,
  Check,
  ChevronLeft,
  ChevronRight,
  Clock3,
  FileSearch2,
  Inbox,
  Link2,
  ListFilter,
  Plus,
  Search,
  SearchCheck,
  Send,
  ThumbsDown,
} from 'lucide-react'
import { api, errorMessage, shortDay, stamp, useData } from './api'
import type { Feedback, Item, Kind, Miss, Results, Term, Watch } from './domain'

const MAX_RUNS = 3
import {
  Heading,
  Empty,
  kindKeys,
  kinds,
  Loading,
  Modal,
  Outside,
  Save,
  TextField,
  useApp,
} from './shared'

type Selection = '' | Kind
export function KindPicker({ value, set }: { value: Selection; set: (v: Selection) => void }) {
  return (
    <div className="tabs">
      {(['', ...kindKeys] as Selection[]).map((key) => (
        <button key={key} aria-pressed={key === value} onClick={() => set(key)}>
          {key ? kinds[key][0] : '全部'}
        </button>
      ))}
    </div>
  )
}

export function ItemActions({ item, full = false }: { item: Item; full?: boolean }) {
  const { mark, busy } = useApp()
  return (
    <div className="actions rowActions">
      {(
        [
          ['saved', Bookmark, '收藏'],
          ['later', Clock3, '待讀'],
          ['read', Check, '已讀'],
        ] as const
      ).map(([key, Icon, label]) => {
        const selected = item.feedback[key]
        const title =
          key === 'later'
            ? selected
              ? '移出待讀清單'
              : '加入待讀清單'
            : selected
              ? '取消' + label
              : '標記為' + label
        return (
          <button
            key={key}
            aria-pressed={selected}
            aria-label={title}
            title={title}
            disabled={!!busy && busy === '更新回饋'}
            className={full ? '' : 'icon'}
            onClick={() => mark(item, { [key]: !selected })}
          >
            <Icon fill={key === 'saved' && selected ? 'currentColor' : 'none'} />
            {full && label}
          </button>
        )
      })}
    </div>
  )
}

const eventNames: Record<string, string> = {
  created: '專案建立',
  release: '新版發布',
  revision: '論文修訂',
  published: '發布',
  shared: '社群分享',
}

function Label({ item }: { item: Item }) {
  const [label, Icon] = kinds[item.kind] || kinds.news
  return (
    <div className="meta">
      <span className={'pill ' + item.kind}>
        <Icon size={13} />
        {label}
      </span>
      <span>{item.source}</span>
      {item.meta.network === 'x' && <span className="pill">X · 社群線索</span>}
      {item.published && (
        <time title={stamp(item.published)} dateTime={item.published}>
          {shortDay(item.published)}
        </time>
      )}
      {(item.version || item.event_type !== 'published') && (
        <span>
          {eventNames[item.event_type]} {item.version}
        </span>
      )}
    </div>
  )
}
const detailNames: Record<string, string> = {
  problem: '解決的問題',
  method: '方法',
  evidence: '證據',
  result: '成果',
  breakthrough: '成果與突破',
  limitations: '限制',
  limitation: '限制',
  application: '可能應用',
  capability: '實際能力',
  reason: '推薦理由',
  summary: '概要',
  claim: '作者主張',
  use: '可能用途',
  action: '建議行動',
  relevance: '與你的關聯',
  impact: '影響',
}
const ratings: Record<Feedback['rating'], string> = {
  '': '尚未評價',
  useful: '值得讀',
  irrelevant: '不感興趣',
  duplicate: '重複',
  missed: '漏報',
}

/** Only a fixed sentence built from source fields, which says nothing about the content. */
const untold = (item: Item) =>
  item.basis.startsWith('依來源欄位整理') && item.meta.network !== 'x' && !!item.excerpt

/** Translated excerpts for the listed items, fetched one at a time so the first appear early. */
function useExcerpts(items: Item[]) {
  const [found, set] = useState<Record<number, Item>>({})
  const wanted = items
    .filter(untold)
    .map((item) => item.id)
    .join()
  useEffect(() => {
    const controller = new AbortController()
    const load = async () => {
      for (const id of wanted.split(',').filter(Boolean)) {
        const item = await api<Item>('/items/' + id, 'GET', undefined, controller.signal)
        if (controller.signal.aborted) return
        set((all) => ({ ...all, [item.id]: item }))
      }
    }
    // The original excerpt stays on screen when a translation is unavailable.
    load().catch(() => {})
    return () => controller.abort()
  }, [wanted])
  return (item: Item) => {
    const update = found[item.id]
    return untold(item) && update?.event_id === item.event_id ? update : item
  }
}

/** What a list says about an item: what a paper does, a translated excerpt, or the original. */
function blurb(item: Item) {
  if (untold(item)) return item.excerpt
  const method = [item.details['做了什麼'] ?? []].flat()[0]
  return method || narrative(item) || item.reason || '開啟詳情查看原始資料。'
}

/** Extra paragraphs of a brief. Items without one keep their bullet points. */
function Story({ item }: { item: Item }) {
  return Object.entries(item.details).map(
    ([key, v]) =>
      v &&
      v !== item.summary &&
      (!Array.isArray(v) || v.length > 0) && (
        <div key={key}>
          <h3>{detailNames[key] || key}</h3>
          {Array.isArray(v) ? (
            <ul>
              {v.map((point, i) => (
                <li key={i}>{point}</li>
              ))}
            </ul>
          ) : (
            <p>{v}</p>
          )}
        </div>
      ),
  )
}

function narrative(item: Item) {
  if (!item.summary || !/\p{Script=Han}/u.test(item.summary) || item.summary.startsWith('【模擬】'))
    return ''
  return item.summary
}

export function Glossary({ terms }: { terms?: Term[] }) {
  if (!terms?.length) return null
  return (
    <details className="glossary">
      <summary>名詞解釋（{terms.length}）</summary>
      <dl>
        {terms.map(({ term, meaning }) => (
          <div key={term}>
            <dt>{term}</dt>
            <dd>{meaning}</dd>
          </div>
        ))}
      </dl>
    </details>
  )
}

export function ItemList({ items, rich = false }: { items: Item[]; rich?: boolean }) {
  const { inspect } = useApp()
  const latest = useExcerpts(rich ? [] : items)
  return (
    <div className="itemList">
      {items.map((item) => (
        <article key={item.id} className={'item ' + (item.feedback.read ? 'seen' : '')}>
          <div className="between">
            <Label item={item} />
            <ItemActions item={item} />
          </div>
          <button className="itemTitle" onClick={() => inspect(item)}>
            {item.display_title || item.title}
          </button>
          {!rich && <p className="clamp">{blurb(latest(item))}</p>}
          {rich && (
            <>
              {narrative(item) && <p>{narrative(item)}</p>}
              <div className="story">
                <Story item={item} />
              </div>
              <Glossary terms={item.terms} />
              {item.basis && <small>{item.basis}</small>}
              {item.reason && (
                <p className="reason">
                  <b>為什麼推薦　</b>
                  {item.reason}
                </p>
              )}
            </>
          )}
          <div className="tags">
            {item.topics.map((topic) => (
              <a key={topic} href={'#explore?topic=' + encodeURIComponent(topic)}>
                {topic}
              </a>
            ))}
            {item.feedback.rating && <span>{ratings[item.feedback.rating]}</span>}
            <Outside url={item.url}>
              原始來源
              <ArrowUpRight size={14} />
            </Outside>
          </div>
        </article>
      ))}
    </div>
  )
}

type EventRecord = {
  id: number
  event_type: string
  version: string
  published: string | null
  source: string
}
function Events({ events }: { events?: EventRecord[] }) {
  if (!events || events.length < 2) return null
  return (
    <details>
      <summary>已收錄的發布紀錄（{events.length}）</summary>
      {events.map((e) => (
        <p key={e.id}>
          {stamp(e.published)}　{e.source} · {eventNames[e.event_type] || e.event_type} {e.version}
        </p>
      ))}
    </details>
  )
}

export function Detail({
  item: original,
  close,
  snapshot = false,
}: {
  item: Item
  close: () => void
  snapshot?: boolean
}) {
  const { mark } = useApp()
  // A search result can represent an older release than the latest detail endpoint.
  const detail = useData<Item & { events: EventRecord[] }>(
    snapshot ? null : '/items/' + original.id,
  )
  const translated = detail.data
  const [brief, setBrief] = useState<Partial<Item>>()
  const writing = !!translated?.writable && !brief
  useEffect(() => {
    if (!translated?.writable) return
    const controller = new AbortController()
    api<Item>(`/items/${original.id}/brief`, 'POST', undefined, controller.signal)
      .then(setBrief)
      .catch((e) => !controller.signal.aborted && setBrief({ error: errorMessage(e) }))
    return () => controller.abort()
  }, [original.id, translated?.writable])
  const item =
    translated && original.event_id != null && translated.event_id === original.event_id
      ? { ...translated, ...brief, feedback: original.feedback }
      : original
  const [note, set] = useState(item.feedback.note)
  const [saving, save] = useState(false)
  const labels: Record<string, string> = {
    authors: '作者',
    categories: '領域',
    language: '語言',
    license: '授權',
    stars: 'Stars',
    hardware: '硬體',
    installation: '安裝',
  }
  const meta =
    item.kind === 'repo'
      ? {
          ...item.meta,
          license: item.meta.license || '尚未確認',
          hardware: item.meta.hardware || '尚未確認',
          installation: item.meta.installation || '尚未確認',
        }
      : item.meta
  const fields = Object.entries(meta).filter(
    ([key, v]) =>
      labels[key] && v != null && String(v) && (typeof v !== 'object' || Array.isArray(v)),
  )
  return (
    <Modal
      title="情報詳情"
      wide
      close={() => {
        if (note === item.feedback.note || confirm('筆記尚未儲存，確定捨棄嗎？')) close()
      }}
    >
      <div className="detail stack">
        <Label item={item} />
        <h2>{item.display_title || item.title}</h2>
        {item.meta.network === 'x' && (
          <div className="prompt">
            公開貼文僅供追蹤線索。發布內容與技術成效請回到原始公告或論文查證。
          </div>
        )}
        <div className="muted">
          {item.published
            ? stamp(item.published) + (item.event_type === 'shared' ? ' 分享' : ' 發布')
            : '日期未知'}
          　{item.tags.join(' · ')}
        </div>
        <ItemActions item={item} full />
        <div>
          <p>
            {narrative(item) ||
              (!snapshot && !translated && !detail.error
                ? '正在讀取情報詳情…'
                : '尚未取得繁體中文摘要，可展開原文或查看原始來源。')}
          </p>
          <small>{item.basis}</small>
        </div>
        {writing && (
          <div className="prompt" role="status">
            AI 正在讀原文並寫完整解讀，通常要十幾秒。下面先列出原文摘錄。
          </div>
        )}
        {detail.error && <Loading {...detail} />}
        {item.error && <div className="prompt warn">{item.error}</div>}
        <Story item={item} />
        <Glossary terms={item.terms} />
        {fields.length > 0 && (
          <dl>
            {fields.map(([key, v]) => (
              <div key={key}>
                <dt>{labels[key]}</dt>
                <dd>{Array.isArray(v) ? v.join('、') : String(v)}</dd>
              </div>
            ))}
          </dl>
        )}
        {item.reason && (
          <div className="reason">
            <b>{item.why === undefined ? '和你追蹤主題的關係' : '為什麼推薦'}</b>
            <p>{item.reason}</p>
          </div>
        )}
        {item.meta.network !== 'x' && (item.excerpt || item.display_title) && (
          <details>
            <summary>查看原文標題與摘錄</summary>
            <p>
              <strong>{item.title}</strong>
            </p>
            {item.excerpt && <p>{item.excerpt}</p>}
          </details>
        )}
        <Events events={translated?.events} />
        <div className="links">
          <h3>原始來源</h3>
          {[...new Set([item.url, ...item.links])].map((url) => (
            <Outside key={url} url={url}>
              <Link2 />
              {url}
            </Outside>
          ))}
        </div>
        <div className="cards">
          <button
            aria-pressed={item.feedback.rating === 'irrelevant'}
            onClick={() =>
              mark(item, { rating: item.feedback.rating === 'irrelevant' ? '' : 'irrelevant' })
            }
          >
            <ThumbsDown />
            不感興趣
          </button>
          <small>收藏代表感興趣，會多推薦類似內容。按「不感興趣」則會減少，也不再放進週報。</small>
        </div>
        <TextField
          label="私人筆記"
          value={note}
          set={set}
          multiline
          placeholder="記錄實驗想法或閱讀重點…"
        />
        <button
          className="primary push"
          disabled={saving || note === item.feedback.note}
          onClick={async () => {
            save(true)
            if (await mark(item, { note: note.trim() })) set(note.trim())
            save(false)
          }}
        >
          儲存筆記
        </button>
      </div>
    </Modal>
  )
}

function MissLog({ close }: { close: () => void }) {
  const { run, revision } = useApp()
  const log = useData<Miss[]>('/misses', revision)
  const [url, setUrl] = useState('')
  const [note, setNote] = useState('')
  return (
    <Modal title="漏報紀錄" close={close}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault()
          run('記錄漏報', async () => {
            await api('/misses', 'POST', { url, note })
            setUrl('')
            setNote('')
            return '已記錄漏報'
          })
        }}
      >
        <TextField
          label="原始網址"
          type="url"
          value={url}
          set={setUrl}
          required
          placeholder="https://…"
        />
        <TextField label="希望收錄的原因" value={note} set={setNote} multiline />
        <Save label="加入紀錄" />
      </form>
      {log.data ? (
        log.data.map((m) => (
          <div key={m.id} className="simple">
            <small>{stamp(m.created)}</small>
            <br />
            <Outside url={m.url} />
            <p>{m.note}</p>
          </div>
        ))
      ) : (
        <Loading {...log} />
      )}
    </Modal>
  )
}

const watchStatus = { pending: '等待補搜', found: '已找到', given_up: '未找到，已停止' }

function watchNote(w: Watch) {
  if (w.status === 'found') return `找到 ${w.found} 筆`
  const tried = w.runs ? `已補搜 ${w.runs} 次` : '將在下一輪同步時搜尋'
  return w.error ? `${tried}，${w.error}` : tried
}

function exploreLink(term: string) {
  return '#explore?q=' + encodeURIComponent(term)
}

function WatchLog({ close }: { close: () => void }) {
  const { run, revision } = useApp()
  const log = useData<Watch[]>('/watches', revision)
  return (
    <Modal title="補搜清單" close={close}>
      <p className="muted">
        查無結果時按「列入下一輪補搜」，同步時會用關鍵字搜尋 GitHub、arXiv 與 Hacker News，最多{' '}
        {MAX_RUNS} 輪。找到的關鍵字會移出清單，在下一期週報回報結果。RSS、官方新聞頁與 X
        無法用關鍵字搜尋。
      </p>
      {log.data ? (
        log.data.some((w) => w.status !== 'found') ? (
          log.data
            .filter((w) => w.status !== 'found')
            .map((w) => (
              <div key={w.id} className="simple between">
                <div>
                  <b>{w.term}</b> <small>{watchStatus[w.status]}</small>
                  <br />
                  <small className="muted">{watchNote(w)}</small>
                </div>
                <div className="actions">
                  {w.status === 'found' && (
                    <a className="button" href={exploreLink(w.term)} onClick={close}>
                      查看
                    </a>
                  )}
                  {w.status === 'given_up' && (
                    <button
                      onClick={() =>
                        run('重新補搜', async () => {
                          await api('/watches/' + w.id + '/retry', 'POST')
                          return '已重新列入補搜'
                        })
                      }
                    >
                      重試
                    </button>
                  )}
                  <button
                    className="text"
                    onClick={() =>
                      run('移除補搜', async () => {
                        await api('/watches/' + w.id, 'DELETE')
                        return '已移除'
                      })
                    }
                  >
                    移除
                  </button>
                </div>
              </div>
            ))
        ) : (
          <p className="muted">目前沒有補搜項目。</p>
        )
      ) : (
        <Loading {...log} />
      )}
    </Modal>
  )
}

function WatchAction({ term }: { term: string }) {
  const { run, revision, busy } = useApp()
  const log = useData<Watch[]>('/watches', revision)
  if (!log.data) return null
  const queued = log.data.find((w) => w.term.toLowerCase() === term.toLowerCase())
  if (queued && queued.status !== 'given_up')
    return (
      <p className="muted">
        「{queued.term}」{watchStatus[queued.status]}，{watchNote(queued)}。
        <button
          className="text"
          onClick={() =>
            run('取消補搜', async () => {
              await api('/watches/' + queued.id, 'DELETE')
              return '已取消補搜'
            })
          }
        >
          取消
        </button>
      </p>
    )
  return (
    <button
      disabled={!!busy}
      onClick={() =>
        run('列入補搜', async () => {
          await api('/watches', 'POST', { term })
          return '已列入下一輪補搜'
        })
      }
    >
      <SearchCheck />
      列入下一輪補搜
    </button>
  )
}

export function FoundWatches() {
  const { run, revision } = useApp()
  const log = useData<Watch[]>('/watches', revision)
  const found = log.data?.filter((w) => w.status === 'found' && !w.dismissed) || []
  if (!found.length) return null
  return (
    <section className="panel">
      <h3>補搜找到了</h3>
      {found.map((w) => (
        <div key={w.id} className="between">
          <a href={exploreLink(w.term)}>
            「{w.term}」{w.found} 筆
          </a>
          <button
            className="text"
            onClick={() =>
              run('隱藏提示', async () => {
                await api('/watches/' + w.id + '/dismiss', 'POST')
              })
            }
          >
            知道了
          </button>
        </div>
      ))}
    </section>
  )
}

export function Library({ library = false, query }: { library?: boolean; query: string }) {
  const { revision, topics, sync, busy } = useApp()
  const params = new URLSearchParams(query)
  const mode = library ? (params.has('later') ? 'later' : 'saved') : ''
  const value = (field: string) => params.get(field) || ''
  const [q, set] = useState(value('q'))
  const [miss, log] = useState(false)
  const [watching, showWatches] = useState(false)
  const [show, toggle] = useState(['start', 'end', 'topic', 'read'].some((k) => params.has(k)))
  const base = library ? 'library' : 'explore'
  function update(changes: Record<string, string>) {
    const next = new URLSearchParams(params)
    if (!changes.page) next.delete('page')
    for (const [k, v] of Object.entries(changes)) {
      if (v) next.set(k, v)
      else next.delete(k)
    }
    location.hash = base + (next.size ? '?' + next : '')
  }
  useEffect(() => set(new URLSearchParams(query).get('q') || ''), [query])
  const page = Math.max(1, Number(value('page')) || 1)
  const size = 15
  const filters = new URLSearchParams()
  for (const key of ['q', 'kind', 'topic', 'start', 'end', 'read'])
    if (value(key)) filters.set(key, value(key))
  if (mode) filters.set(mode, 'true')
  const results = useData<Results>(
    '/items?' + filters + '&page=' + page + '&size=' + size,
    revision,
  )
  const total = results.data?.total || 0
  const hasFilter = filters.size > (library ? 1 : 0)
  const active = kindKeys.find((k) => k === value('kind')) || ''
  return (
    <>
      <Heading
        title={library ? '收藏與待讀' : '情報探索'}
        desc={
          library
            ? '收藏是你感興趣、想留下來的內容。待讀清單是還沒看、之後要看的內容。兩者互不影響。'
            : '搜尋所有已蒐集的資料，包含未入選週報的內容。舊情報會定期清理，收藏與待讀的一定保留。'
        }
      >
        {!library && (
          <>
            <button onClick={() => showWatches(true)}>
              <SearchCheck />
              補搜清單
            </button>
            <button onClick={() => log(true)}>
              <Plus />
              記錄漏報
            </button>
          </>
        )}
      </Heading>
      {library && (
        <div className="tabs spaced">
          <button aria-pressed={mode === 'saved'} onClick={() => update({ later: '' })}>
            <Bookmark />
            我的收藏
          </button>
          <button aria-pressed={mode === 'later'} onClick={() => update({ later: 'true' })}>
            <Clock3 />
            待讀清單
          </button>
        </div>
      )}
      <form
        className="searchBar"
        onSubmit={(e) => {
          e.preventDefault()
          update({ q: q.trim() })
        }}
      >
        <label>
          <Search />
          <input
            placeholder="輸入關鍵詞搜尋情報"
            aria-label="搜尋情報"
            type="search"
            value={q}
            onChange={(e) => set(e.target.value)}
          />
        </label>
        <button className="primary">搜尋</button>
        <button type="button" aria-pressed={show} onClick={() => toggle(!show)}>
          <ListFilter />
          篩選
        </button>
      </form>
      {show && (
        <div className="filters">
          <label>
            主題
            <select value={value('topic')} onChange={(e) => update({ topic: e.target.value })}>
              <option value="">全部主題</option>
              {topics.map((t) => (
                <option key={t.id}>{t.name}</option>
              ))}
            </select>
          </label>
          <label>
            閱讀狀態
            <select value={value('read')} onChange={(e) => update({ read: e.target.value })}>
              <option value="">全部</option>
              <option value="false">未讀</option>
              <option value="true">已讀</option>
            </select>
          </label>
          <label>
            起始日
            <input
              type="date"
              value={value('start')}
              max={value('end')}
              onChange={(e) => update({ start: e.target.value })}
            />
          </label>
          <label>
            結束日
            <input
              type="date"
              value={value('end')}
              min={value('start')}
              onChange={(e) => update({ end: e.target.value })}
            />
          </label>
        </div>
      )}
      <div className="between">
        <KindPicker value={active} set={(v) => update({ kind: v })} />
        <div className="actions muted">
          {total.toLocaleString()} 則
          {hasFilter && (
            <button
              className="text"
              onClick={() => (location.hash = base + (mode === 'later' ? '?later=true' : ''))}
            >
              清除
            </button>
          )}
        </div>
      </div>
      {!results.data ? (
        <Loading {...results} />
      ) : results.data.items.length ? (
        <ItemList items={results.data.items} />
      ) : (
        <Empty
          icon={hasFilter ? FileSearch2 : library ? Bookmark : Inbox}
          title={
            hasFilter
              ? '查無符合的情報'
              : library
                ? mode === 'saved'
                  ? '還沒有收藏'
                  : '待讀清單是空的'
                : '還沒有情報'
          }
          action={
            library ? (
              <a className="button" href="#explore">
                前往情報探索
              </a>
            ) : !hasFilter ? (
              <button disabled={!!busy} onClick={() => sync()}>
                <Send />
                同步來源
              </button>
            ) : value('q') ? (
              <WatchAction term={value('q')} />
            ) : null
          }
        >
          {hasFilter
            ? '試試其他關鍵詞或放寬篩選條件。'
            : library
              ? '在情報旁點選書籤或時鐘，隨時回來查看。'
              : '從已啟用的來源同步後，就能在這裡搜尋。'}
        </Empty>
      )}
      {(total > size || page > 1) && (
        <div className="pager">
          <button
            aria-label="上一頁"
            disabled={page <= 1}
            onClick={() => update({ page: String(page - 1) })}
          >
            <ChevronLeft />
          </button>
          第 {page} 頁，共 {Math.max(1, Math.ceil(total / size))} 頁
          <button
            aria-label="下一頁"
            disabled={page * size >= total}
            onClick={() => update({ page: String(page + 1) })}
          >
            <ChevronRight />
          </button>
        </div>
      )}
      {miss && <MissLog close={() => log(false)} />}
      {watching && <WatchLog close={() => showWatches(false)} />}
    </>
  )
}
