import { useState } from 'react'
import {
  ArrowLeft,
  BookOpenText,
  CalendarDays,
  ChartNoAxesColumn,
  ChevronRight,
  Download,
  Eye,
  FilePlus2,
  MessageCircle,
  RefreshCcw,
  Trash2,
} from 'lucide-react'
import { api, day, download, shortDay, stamp, useData } from './api'
import type { Digest, DigestAnswer, DigestEntry, Item } from './domain'
import { Empty, Heading, kindKeys, kinds, Loading, Modal, Outside, Save, useApp } from './shared'
import { Glossary, ItemList } from './library'

const statuses = { ok: '已產出', empty: '無入選項目', partial: '部分缺漏', failed: '蒐集失敗' }
function Compare({ a, b, close }: { a: DigestEntry; b: DigestEntry; close: () => void }) {
  const first = useData<Digest>('/digests/' + a.id)
  const second = useData<Digest>('/digests/' + b.id)
  const left = first.data?.items || []
  const right = second.data?.items || []
  const topics = new Set([...left, ...right].flatMap((i) => i.topics))
  return (
    <Modal title="跨期比較" close={close}>
      {!first.data ? (
        <Loading {...first} />
      ) : !second.data ? (
        <Loading {...second} />
      ) : (
        <>
          <p>依各期快照計算，一則情報可同時命中多個主題。</p>
          <table>
            <thead>
              <tr>
                <th>截止日</th>
                {[a, b].map((d) => (
                  <th key={d.id}>
                    {shortDay(d.end)} v{d.version}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <th>入選總數</th>
                <td>{a.count}</td>
                <td>{b.count}</td>
              </tr>
              {kindKeys.map((k) => (
                <tr key={k}>
                  <th>{kinds[k][0]}</th>
                  <td>{left.filter((i) => i.kind === k).length}</td>
                  <td>{right.filter((i) => i.kind === k).length}</td>
                </tr>
              ))}
              {[...topics].map((t) => (
                <tr key={t}>
                  <th>{t}</th>
                  <td>{left.filter((i) => i.topics.includes(t)).length}</td>
                  <td>{right.filter((i) => i.topics.includes(t)).length}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Modal>
  )
}

function ReportForm({ close }: { close: () => void }) {
  const { topics, preview } = useApp()
  const [start, from] = useState('')
  const [end, to] = useState('')
  const [topic, choose] = useState('')
  return (
    <Modal title="預覽週報" close={close}>
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault()
          preview({ ...(start && { start, end }), ...(topic && { topic }) })
          close()
        }}
      >
        <p>預設使用近七天已收錄的情報。預覽不影響正式週報或排程，啟用雲端摘要時可能產生費用。</p>
        <div className="grid">
          <label>
            起始日
            <input
              type="date"
              max={end}
              value={start}
              required={!!end}
              onChange={(e) => from(e.target.value)}
            />
          </label>
          <label>
            結束日
            <input
              type="date"
              min={start}
              value={end}
              required={!!start}
              onChange={(e) => to(e.target.value)}
            />
          </label>
        </div>
        <label>
          追蹤主題
          <select value={topic} onChange={(e) => choose(e.target.value)}>
            <option value="">全部主題</option>
            {topics
              .filter((t) => t.enabled)
              .map((t) => (
                <option key={t.id}>{t.name}</option>
              ))}
          </select>
        </label>
        <Save onCancel={close} label="產生預覽" />
      </form>
    </Modal>
  )
}

const DISCOVERY = '意外發現'
function sectionOf(item: Item) {
  if (item.section !== undefined) return item.section || DISCOVERY
  return item.kind === 'discovery' || !item.topics.length ? DISCOVERY : item.topics[0]
}

function Highlights({ items }: { items: Item[] }) {
  const { inspect } = useApp()
  // Three news items and the first of every other category, like the digest's opening.
  const seen: Record<string, number> = {}
  const lead = items.filter((item) => {
    const section = sectionOf(item)
    seen[section] = (seen[section] || 0) + 1
    return seen[section] <= (section === '新聞' ? 3 : 1)
  })
  return (
    <section className="panel highlights">
      <h3>優先閱讀</h3>
      {lead.map((item, i) => (
        <button key={item.id} className="text" onClick={() => inspect(item)}>
          <b>0{i + 1}</b>
          {item.display_title || item.title}
          <ChevronRight />
        </button>
      ))}
    </section>
  )
}

function answerText(a: DigestAnswer) {
  if (a.status === 'found') return `找到 ${a.found} 筆`
  if (a.status === 'given_up')
    return `補搜 ${a.runs} 輪仍未找到，已停止。可在補搜清單重試或換個關鍵字`
  return a.runs ? `還沒找到，已補搜 ${a.runs} 次，下一輪繼續` : '還沒找到，下一輪同步時開始補搜'
}

function Answers({ answers }: { answers?: DigestAnswer[] }) {
  if (!answers?.length) return null
  return (
    <section className="panel answers">
      <h3>你搜尋過的關鍵字</h3>
      <ul>
        {answers.map((a) => (
          <li key={a.term}>
            <b>{a.term}</b>：{answerText(a)}
            {a.items.length > 0 && (
              <>
                ，例如{' '}
                {a.items.map((i, n) => (
                  <span key={i.url}>
                    {n > 0 && '、'}
                    <Outside url={i.url}>{i.title}</Outside>
                  </span>
                ))}
              </>
            )}
            {a.status === 'found' && (
              <>
                {' '}
                <a href={'#explore?q=' + encodeURIComponent(a.term)}>查看全部</a>
              </>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

function Reading({ digest }: { digest: Digest }) {
  const { run, busy } = useApp()
  function send() {
    if (confirm('將這期週報發送至已設定的 Discord 頻道？')) {
      run(
        '發送週報',
        async () =>
          (await api<{ message: string }>('/digests/' + digest.id + '/send/discord', 'POST', {}))
            .message,
      )
    }
  }
  function remove() {
    const label = day(digest.end) + ' v' + digest.version
    if (
      confirm(
        '刪除 ' +
          label +
          ' 這期週報？刪除後無法復原，其中的情報可再被收入之後產生的週報。若刪除的是最近一期的唯一版本，排程會在下次執行時重新產生。',
      )
    ) {
      run('刪除週報', async () => {
        await api('/digests/' + digest.id, 'DELETE', undefined, undefined, 204)
        location.hash = 'digests'
        return '已刪除 ' + label
      })
    }
  }
  return (
    <>
      <a href="#digests" className="more back">
        <ArrowLeft />
        所有週報
      </a>
      <Heading
        title={digest.id ? '科技週報 · v' + digest.version : '週報預覽'}
        desc={stamp(digest.start) + ' — ' + stamp(digest.end) + '（台灣時間）'}
      >
        <button
          onClick={() =>
            download('Pulsar-' + day(digest.end) + '-v' + digest.version + '.md', digest.markdown)
          }
        >
          <Download />
          Markdown
        </button>
        {!!digest.id && (
          <button disabled={!!busy} onClick={send}>
            <MessageCircle />
            Discord
          </button>
        )}
        {!!digest.id && (
          <button className="text danger" disabled={!!busy} onClick={remove}>
            <Trash2 />
            刪除
          </button>
        )}
      </Heading>
      {digest.failures.length > 0 && (
        <details className="prompt warn">
          <summary>
            {statuses[digest.status]} · {digest.failures.length} 項異常
          </summary>
          {digest.failures.map((error, i) => (
            <p key={i}>{error}</p>
          ))}
        </details>
      )}
      <Answers answers={digest.answers} />
      {digest.items.length ? (
        <>
          <Highlights items={digest.items} />
          {digest.sections?.length
            ? digest.sections.map((block) => {
                const group = digest.items.filter((i) => sectionOf(i) === block.topic)
                return (
                  (group.length > 0 || block.events.length > 0) && (
                    <section key={block.topic}>
                      <h2 className="sectionTitle">
                        {block.topic} <small>{group.length}</small>
                      </h2>
                      {block.events.length > 0 && (
                        <div className="panel weekEvents">
                          <h3>本週大事</h3>
                          <ul>
                            {block.events.map((event, i) => (
                              <li key={i}>{event}</li>
                            ))}
                          </ul>
                          <Glossary terms={block.terms} />
                          <small>{block.basis}</small>
                        </div>
                      )}
                      <ItemList items={group} rich />
                    </section>
                  )
                )
              })
            : kindKeys.map((key) => {
                const group = digest.items.filter((i) => i.kind === key)
                return (
                  group.length > 0 && (
                    <section key={key}>
                      <h2 className="sectionTitle">
                        {kinds[key][0]} <small>{group.length}</small>
                      </h2>
                      <ItemList items={group} rich />
                    </section>
                  )
                )
              })}
        </>
      ) : (
        <Empty
          icon={BookOpenText}
          title={digest.status === 'failed' ? '蒐集失敗' : '這期沒有符合條件的情報'}
          action={
            <a href="#sources" className="button">
              查看來源
            </a>
          }
        />
      )}
    </>
  )
}

export function Digests({ id, preview }: { id?: string; preview?: Digest }) {
  const { revision, busy, publish } = useApp()
  const history = useData<DigestEntry[]>('/digests', revision)
  const detail = useData<Digest>(
    id && id !== 'preview' ? '/digests/' + encodeURIComponent(id) : null,
    revision,
  )
  const [form, open] = useState(false)
  const [a, first] = useState('')
  const [b, second] = useState('')
  const [compare, show] = useState(false)
  if (id === 'preview' && preview) return <Reading digest={preview} />
  if (id && id !== 'preview')
    return detail.data ? <Reading digest={detail.data} /> : <Loading {...detail} />
  const rows = history.data
  const left = rows?.find((d) => String(d.id) === a) || rows?.[0]
  const right =
    rows?.find((d) => String(d.id) === b) || rows?.find((d) => d.end !== left?.end) || rows?.[1]
  return (
    <>
      <Heading title="每週週報" desc="每期保留當時的情報、推薦理由與原始連結。">
        <button disabled={!!busy} onClick={() => open(true)}>
          <Eye />
          預覽週報
        </button>
        <button
          className="primary"
          disabled={!!busy}
          onClick={() => {
            if (confirm('產生最近已截止的一期正式週報？已產生過的週報將直接開啟，不會發送通知。'))
              publish()
          }}
        >
          <FilePlus2 />
          產生週報
        </button>
      </Heading>
      {!!preview && (
        <a href="#digests/preview" className="prompt">
          <Eye />
          返回上次預覽
          <ChevronRight />
        </a>
      )}
      {!rows ? (
        <Loading {...history} />
      ) : !rows.length ? (
        <Empty title="還沒有正式週報" icon={BookOpenText}>
          同步情報後，先預覽最近七天的精選內容。
        </Empty>
      ) : (
        <>
          <div className="between">
            <h2>歷史版本</h2>
            <button
              className="text"
              disabled={!!busy}
              onClick={() => {
                if (confirm('為最近已截止的一期建立新版本？會保留先前的版本，不重複發送通知。'))
                  publish(true)
              }}
            >
              <RefreshCcw />
              重新產生最近一期
            </button>
          </div>
          <div className="panel digestList">
            {rows.map((d) => (
              <a key={d.id} href={'#digests/' + d.id}>
                <CalendarDays />
                <span>
                  <b>
                    {day(d.start)} — {day(d.end)}
                  </b>
                  <small>
                    {d.count} 則 · {statuses[d.status]} · v{d.version}
                  </small>
                </span>
                <ChevronRight />
              </a>
            ))}
          </div>
          {rows.length > 1 && left && right && (
            <div className="actions compare">
              {(
                [
                  ['第一期', left, first],
                  ['第二期', right, second],
                ] as const
              ).map(([label, sel, set]) => (
                <select
                  key={label}
                  aria-label={label}
                  value={sel.id}
                  onChange={(e) => set(e.target.value)}
                >
                  {rows.map((d) => (
                    <option key={d.id} value={d.id}>
                      {day(d.end)} v{d.version}
                    </option>
                  ))}
                </select>
              ))}
              <button disabled={left.id === right.id} onClick={() => show(true)}>
                <ChartNoAxesColumn />
                跨期比較
              </button>
              {compare && <Compare a={left} b={right} close={() => show(false)} />}
            </div>
          )}
        </>
      )}
      {form && <ReportForm close={() => open(false)} />}
    </>
  )
}
