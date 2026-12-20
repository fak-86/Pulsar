import { useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  CalendarDays,
  ChevronRight,
  CircleAlert,
  History,
  Inbox,
  Radio,
  RefreshCw,
  Rss,
} from 'lucide-react'
import type { Digest, Kind, Results, Source } from './domain'
import { clock, day, shortDay, stamp, useData } from './api'
import { Empty, Heading, Loading, TopicIcon, useApp } from './shared'
import { Landscape } from './landscape'
import { FoundWatches, ItemList, KindPicker } from './library'

function Cover({ digest }: { digest: Digest | null }) {
  const { busy, preview, status, sync } = useApp()
  const ready = !!status?.items
  const next = status?.next_digest
  const issue =
    digest || (next && { start: new Date(+new Date(next) - 604800000).toISOString(), end: next })
  return (
    <section className="cover">
      <Landscape />
      <div className="coverBody">
        <div className="edition">
          <span /> PULSAR WEEKLY {digest && <>/　VOL. {String(digest.id).padStart(2, '0')}</>}
        </div>
        <h2>{digest ? '本週情報精選' : ready ? '本週情報預覽' : '你的第一份週報'}</h2>
        <p>
          {digest ? (
            digest.status === 'failed' ? (
              '來源同步失敗，請查看週報中的缺漏清單。'
            ) : (
              <>
                {shortDay(digest.start)} – {shortDay(digest.end)}　·　{digest.count} 則入選
                {digest.failures.length ? '　·　部分來源缺漏' : ''}
              </>
            )
          ) : ready ? (
            '從近七天的情報中挑出與追蹤主題最相關的進展。'
          ) : (
            '同步公開來源，開始追蹤 AI 技術、論文與開源專案。'
          )}
        </p>
        <div className="actions">
          {digest ? (
            <a className="button primary" href={'#digests/' + digest.id}>
              閱讀週報
              <ArrowRight />
            </a>
          ) : ready ? (
            <button className="primary" disabled={!!busy} onClick={() => preview()}>
              預覽週報
              <ArrowRight />
            </button>
          ) : (
            <button className="primary" disabled={!!busy} onClick={() => sync()}>
              <RefreshCw className={busy ? 'spin' : ''} />
              開始同步
            </button>
          )}
          {issue && !digest && (
            <small>
              下期 {shortDay(issue.end)} {clock(issue.end)}
            </small>
          )}
        </div>
      </div>
    </section>
  )
}

export function Dashboard() {
  const { revision, sync, topics, busy, status } = useApp()
  const [kind, set] = useState<Kind | ''>('')
  const feed = useData<Results>('/items?size=8' + (kind ? '&kind=' + kind : ''), revision)
  const latest = useData<Digest | null>('/digests/latest', revision)
  const sources = useData<Source[]>('/sources', revision)
  const enabled = sources.data?.filter((s) => s.enabled) || []
  const active = topics.filter((t) => t.enabled)
  const errors = enabled.filter((s) => s.error)
  const today = new Date().toISOString()
  return (
    <>
      <Heading
        title="情報總覽"
        desc={
          <>
            <CalendarDays size={15} />
            {day(today).replace(/-/, ' 年 ').replace(/-/, ' 月 ')} 日　
            {new Intl.DateTimeFormat('zh-TW', { weekday: 'long', timeZone: 'Asia/Taipei' }).format(
              new Date(),
            )}
          </>
        }
      >
        {status?.items || latest.data ? (
          <button onClick={() => sync()} disabled={!!busy}>
            <RefreshCw className={busy ? 'spin' : ''} />
            立即同步
          </button>
        ) : (
          <a className="button" href="#sources">
            <Rss />
            管理來源
          </a>
        )}
      </Heading>
      <div className="columns">
        <div className="primaryColumn">
          {latest.data === undefined ? <Loading {...latest} /> : <Cover digest={latest.data} />}
          <div className="between sectionTitle">
            <h2>最新情報</h2>
            <a className="more" href="#explore">
              查看全部
              <ArrowRight />
            </a>
          </div>
          <KindPicker value={kind} set={set} />
          {!feed.data ? (
            <Loading {...feed} />
          ) : feed.data.items.length ? (
            <ItemList items={feed.data.items} />
          ) : (
            <Empty
              icon={Inbox}
              title={busy ? '正在準備情報' : kind ? '此類別尚無情報' : '尚未收錄情報'}
            >
              {busy
                ? '完成後會自動更新，期間可繼續瀏覽。'
                : kind
                  ? '可切換其他類別查看。'
                  : '同步後，最新的文章、論文與專案會出現在這裡。'}
            </Empty>
          )}
        </div>
        <aside className="insights">
          <FoundWatches />
          <section className="panel">
            <div className="between">
              <h3>
                追蹤主題 <small>{active.length}</small>
              </h3>
              <a className="more" href="#topics">
                管理
                <ChevronRight />
              </a>
            </div>
            <div className="topicLinks">
              {active.slice(0, 6).map((t) => (
                <a key={t.id} href={'#explore?topic=' + encodeURIComponent(t.name)}>
                  <TopicIcon name={t.name} />
                  <b>{t.name}</b>
                  <span
                    title={'優先度 ' + t.priority}
                    aria-label={'優先度 ' + t.priority}
                    className="priority"
                  >
                    {Array.from({ length: 5 }, (_, i) => (
                      <i key={i} className={i < t.priority ? 'fill' : ''} />
                    ))}
                  </span>
                </a>
              ))}
            </div>
            {!active.length && (
              <a href="#topics" className="more">
                啟用追蹤主題
                <ArrowUpRight />
              </a>
            )}
            {active.length > 6 && (
              <a href="#topics" className="more">
                查看全部主題
                <ArrowUpRight />
              </a>
            )}
          </section>
          <section className="panel">
            <div className="between">
              <h3>同步狀態</h3>
              <a className="more" href="#sources">
                詳情
                <ChevronRight />
              </a>
            </div>
            {sources.data ? (
              <div className="statList">
                <div>
                  <span>
                    <Radio />
                    啟用來源
                  </span>
                  <b>
                    {enabled.length} / {sources.data.length}
                  </b>
                </div>
                <div>
                  <span>
                    <Inbox />
                    已收錄
                  </span>
                  <b>{status?.items?.toLocaleString() || 0} 則</b>
                </div>
                <div>
                  <span>
                    <History />
                    上次同步
                  </span>
                  <b>{status?.last_sync ? stamp(status.last_sync).slice(5) : '尚未同步'}</b>
                </div>
                {status?.next_digest && (
                  <div>
                    <span>
                      <CalendarDays />
                      下期週報
                    </span>
                    <b>{stamp(status.next_digest).slice(5)}</b>
                  </div>
                )}
              </div>
            ) : (
              <Loading {...sources} />
            )}
            {errors.length > 0 && (
              <a className="prompt warn" href="#sources">
                <CircleAlert />
                {errors.length} 個來源同步失敗
                <ChevronRight />
              </a>
            )}
          </section>
        </aside>
      </div>
    </>
  )
}
