// 線的結論狀態：佇列做完沒、現在等誰、收線了沒；以及看板頂端的「要用戶動手」摘要行。
// 看板（lanesView.tsx、userTodosView.tsx）與 line_status（continuity.ts）都只呼叫本檔，判定與顯示文字只有這一份。
// 八種狀態的定義見 references/board-screens.md〈線的結論狀態〉。不碰 $（無檔案、無行程），讓 *.test.ts 能直接驗證。

import type {
  LaneLine,
  LaneVerdict,
  LaneVerdictKind,
  QueueToken,
  SessionState,
  TicketStatus,
  UserActionSummary,
  UserTodo,
  WaitingItem,
} from '../types'
import { endedForm, parseQueue } from './lanes'
import { findSessionByName } from './sessions'
import { COMPLETED_STATUS } from './shared'
import { IDLE_NO_PROGRESS_DEFAULT_MINUTES, laneIdleNoProgress, lanesWaiting } from './waiting'

/** 終態：completed 或 closed；讀不到的票（unknown 或查無）不在其中，當作未終態。 */
const TERMINAL_STATUSES: readonly string[] = [COMPLETED_STATUS, 'closed']

/** 待辦鍵屬某線的開頭 `L<n>-`；比對到連字號為止，`L8-` 不命中 `L82-`。 */
const TODO_KEY_LANE = /^L(\d+)-(.*)$/
const OPEN_TODO_REST = /^開線(-\d+)?$/
const CLOSE_TODO_REST = /^關閉(-\d+)?$/

/** 等候標記 `<對象>｜<事項>` 的分隔符與主控對象。 */
const HOLD_SEPARATOR = '｜'
const COORDINATOR = '主控'

/** 待辦鍵的線號；不以 `L<n>-` 開頭的鍵與不帶鍵的待辦回傳 null。 */
export function todoKeyLane(key: string | null): number | null {
  const match = key === null ? null : TODO_KEY_LANE.exec(key)
  return match === null ? null : Number(match[1])
}

/** 待辦鍵的種類：開線、關閉、其他以 `L<n>-` 開頭的一般待辦；不屬任何線時為 null。 */
export function todoKeyKind(key: string | null): 'open' | 'close' | 'general' | null {
  const match = key === null ? null : TODO_KEY_LANE.exec(key)
  if (match === null) return null
  const rest = match[2] ?? ''
  if (OPEN_TODO_REST.test(rest)) return 'open'
  return CLOSE_TODO_REST.test(rest) ? 'close' : 'general'
}

export type LaneVerdictInput = {
  /** 各線最後一行現行佇列行的原文（parseLaneLines，含收線的線）。 */
  lanes: readonly LaneLine[]
  /** 全部未清除的目標行，含沒有佇列行的線。 */
  goals: readonly { lane: number; goal: string }[]
  todos: readonly UserTodo[]
  sessions: readonly SessionState[]
  isSessionsReadable: boolean
  tickets: readonly TicketStatus[]
  prefix: string
  /** 判定時間（毫秒）；null 時不判停擺。 */
  nowMs: number | null
  thresholdMinutes?: number
}

/** 一條有佇列行的線的判定依據。 */
type LaneFacts = {
  line: LaneLine
  tokens: QueueToken[]
  /** 佇列行的票號（去重）。 */
  ids: string[]
  done: number
  isAlive: boolean
}

type Judgement = Pick<LaneVerdict, 'kind' | 'reason' | 'extraReasons'>

const judged = (kind: LaneVerdictKind, reason: string | null = null, extraReasons = 0): Judgement => ({ kind, reason, extraReasons })

/** 每條線的結論狀態，依線號排序。 */
export function laneVerdicts(input: LaneVerdictInput): LaneVerdict[] {
  const tickets = new Map(input.tickets.map(ticket => [ticket.id, ticket]))
  const waiting = lanesWaiting(input)
  const goals = new Map(input.goals.map(item => [item.lane, item.goal]))
  const activeNames = new Set(input.lanes.filter(line => endedForm(line.queue) === null).map(line => line.session))
  const verdicts = input.lanes.map(line => {
    const facts = laneFacts(line, input, tickets)
    return {
      lane: line.lane,
      session: line.session,
      goal: goals.get(line.lane) ?? null,
      ...judgeQueueLane(facts, input, tickets, waiting, activeNames),
      done: facts.done,
      total: facts.ids.length,
      hasQueueLine: true,
    }
  })
  return [...verdicts, ...unopenedLanes(input, goals)].sort((a, b) => a.lane - b.lane)
}

/** 沒有現行佇列行、但有目標行或未配對開線待辦的線；session 狀態讀不到時不列。 */
function unopenedLanes(input: LaneVerdictInput, goals: ReadonlyMap<number, string>): LaneVerdict[] {
  if (!input.isSessionsReadable) return []
  const queued = new Set(input.lanes.map(line => line.lane))
  const openTodoLanes = input.todos.flatMap(todo => (todoKeyKind(todo.key) === 'open' ? [todoKeyLane(todo.key) as number] : []))
  const lanes = new Set([...goals.keys(), ...openTodoLanes].filter(lane => !queued.has(lane)))
  return [...lanes].map(lane => ({
    lane,
    session: null,
    goal: goals.get(lane) ?? null,
    ...judged('to-open'),
    done: 0,
    total: 0,
    hasQueueLine: false,
  }))
}

function laneFacts(line: LaneLine, input: LaneVerdictInput, tickets: ReadonlyMap<string, TicketStatus>): LaneFacts {
  const tokens = parseQueue(line.queue, input.prefix)
  const ids = [...new Set(tokens.flatMap(token => (token.kind === 'ticket' ? [token.id] : [])))]
  const done = ids.filter(id => TERMINAL_STATUSES.includes(tickets.get(id)?.status ?? '')).length
  const isAlive = line.session !== null && findSessionByName(input.sessions, line.session) !== undefined
  return { line, tokens, ids, done, isAlive }
}

/** 八種狀態依序判定，先命中者為準。 */
function judgeQueueLane(
  facts: LaneFacts,
  input: LaneVerdictInput,
  tickets: ReadonlyMap<string, TicketStatus>,
  waiting: readonly WaitingItem[],
  activeNames: ReadonlySet<string | null>,
): Judgement {
  const { line, ids, done, isAlive } = facts
  if (endedForm(line.queue) !== null) {
    const shouldClose = input.isSessionsReadable && isAlive && !activeNames.has(line.session)
    return judged(shouldClose ? 'ended-close' : 'ended')
  }
  const hasOpen = done < ids.length
  if (input.isSessionsReadable && hasOpen && !isAlive) return judged('to-open')
  const reasons = userReasons(line.lane, waiting, input.todos)
  if (reasons.length > 0) return judged('waiting-user', reasons[0], reasons.length - 1)
  const hold = coordinatorHold(ids, tickets)
  if (hold !== null) return judged('waiting-coordinator', hold.item)
  if (hasOpen && isStalled(facts, input)) return judged('stalled')
  return judged(ids.length > 0 && !hasOpen ? 'done-unended' : 'in-progress')
}

/** 等你的事由：該線的等用戶項在前，屬該線且不是開線的用戶待辦在後。 */
function userReasons(lane: number, waiting: readonly WaitingItem[], todos: readonly UserTodo[]): string[] {
  const marks = waiting.filter(item => item.lane === lane).map(item => item.item)
  const own = todos.filter(todo => todoKeyLane(todo.key) === lane && todoKeyKind(todo.key) !== 'open').map(todo => todo.item)
  return [...marks, ...own]
}

/** 佇列中未終態的票第一個對象為主控的等候標記；item 為事項，沒寫事項時為 null。 */
function coordinatorHold(ids: readonly string[], tickets: ReadonlyMap<string, TicketStatus>): { item: string | null } | null {
  for (const id of ids) {
    const ticket = tickets.get(id)
    if (ticket?.holding == null || TERMINAL_STATUSES.includes(ticket.status)) continue
    const [target, ...rest] = ticket.holding.split(HOLD_SEPARATOR)
    if (target?.trim() !== COORDINATOR) continue
    return { item: rest.join(HOLD_SEPARATOR).trim() || null }
  }
  return null
}

function isStalled(facts: LaneFacts, input: LaneVerdictInput): boolean {
  if (input.nowMs === null) return false
  const idle = laneIdleNoProgress(
    { session: facts.line.session, tokens: facts.tokens },
    {
      tickets: input.tickets,
      sessions: input.sessions,
      nowMs: input.nowMs,
      thresholdMinutes: input.thresholdMinutes ?? IDLE_NO_PROGRESS_DEFAULT_MINUTES,
    },
  )
  return idle !== null
}

/** 事由超過 maxLength 個字元時取前段加 `…`；未給 maxLength 時原樣。 */
function clip(text: string, maxLength: number | undefined): string {
  const chars = [...text]
  return maxLength === undefined || chars.length <= maxLength ? text : `${chars.slice(0, maxLength).join('')}…`
}

/** 結論文字（不含方括號）。 */
export function verdictText(verdict: LaneVerdict, maxReasonLength?: number): string {
  const reason = verdict.reason === null ? null : clip(verdict.reason, maxReasonLength)
  switch (verdict.kind) {
    case 'to-open':
      return '待開線・請開 session'
    case 'ended-close':
      return '已收線・請關閉'
    case 'ended':
      return '已收線'
    case 'waiting-user': {
      const extra = verdict.extraReasons > 0 ? `（另 ${verdict.extraReasons} 項）` : ''
      return `等你：${reason ?? ''}${extra}`
    }
    case 'waiting-coordinator':
      return reason === null ? '等主控' : `等主控：${reason}`
    case 'stalled':
      return '停擺'
    case 'done-unended':
      return '佇列做完・待收線'
    case 'in-progress':
      return `進行中 ${verdict.done}／${verdict.total}`
  }
}

/** 摘要件數：每個未配對待辦只計一次，已被開、關閉、等你涵蓋者不計入其他待辦。 */
export function userActionSummary(verdicts: readonly LaneVerdict[], todos: readonly UserTodo[], isSessionsReadable: boolean): UserActionSummary {
  const kindOfLane = new Map(verdicts.map(verdict => [verdict.lane, verdict.kind]))
  const isCovered = (todo: UserTodo): boolean => {
    const lane = todoKeyLane(todo.key)
    if (lane === null) return false
    const kind = kindOfLane.get(lane)
    const todoKind = todoKeyKind(todo.key)
    if (todoKind === 'open') return kind === 'to-open'
    return (todoKind === 'close' && kind === 'ended-close') || kind === 'waiting-user'
  }
  const count = (kind: LaneVerdictKind) => verdicts.filter(verdict => verdict.kind === kind).length
  return {
    open: count('to-open'),
    close: count('ended-close'),
    waiting: count('waiting-user'),
    other: todos.filter(todo => !isCovered(todo)).length,
    isSessionsReadable,
  }
}

/** 摘要行的開頭。 */
const SUMMARY_HEAD = '要你動手：'
const SESSIONS_UNREADABLE_NOTE = 'session 狀態讀不到，開關 session 未判'

/** 頂端摘要行；沒有要列的項目且 session 狀態讀得到時回傳 null（不顯示）。 */
export function formatUserActionSummary(summary: UserActionSummary): string | null {
  const parts = [
    summary.open > 0 ? `開 ${summary.open} 個 session` : '',
    summary.close > 0 ? `關閉 ${summary.close} 個 session` : '',
    summary.waiting > 0 ? `等你 ${summary.waiting} 條線` : '',
    summary.other > 0 ? `其他待辦 ${summary.other} 件` : '',
  ].filter(part => part !== '')
  const items = parts.join(' · ')
  if (summary.isSessionsReadable) return parts.length === 0 ? null : `${SUMMARY_HEAD}${items}`
  return parts.length === 0 ? `${SUMMARY_HEAD}${SESSIONS_UNREADABLE_NOTE}` : `${SUMMARY_HEAD}${items}（${SESSIONS_UNREADABLE_NOTE}）`
}
