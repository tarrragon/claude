// 等用戶偵測：票面標記（S1）、session 等待中（S2）、佇列行註記（S3）與佇列票狀態的組成；等候標記與「閒置無進度」判定。
// 看板「用戶待辦」群組（userTodosView.tsx）與 line_status（continuity.ts 的 lineStatusReport）共用同一份等用戶判定；
// 看板線標題（lanesView.tsx）與 line_status 過期項共用同一份閒置無進度判定（laneIdleNoProgress）。
// 訊號定義的權威是 multi-session-orchestration 的 references/line-continuity.md §2〈等用戶〉〈等候〉。
// 不碰 $（無檔案、無行程），讓 *.test.ts 能直接驗證；讀票檔與門檻設定檔由 readers.ts 負責。

import type { LaneLine, QueueToken, SessionState, TicketStatus, WaitingItem } from '../types'
import { endedForm, parseQueue, unfencedSolutionLines } from './lanes'
import { findSessionByName } from './sessions'
import { COMPLETED_STATUS, UNKNOWN_STATUS, parseFrontmatterStatus, parseFrontmatterTitle } from './shared'

/** S1 等用戶標記行與解除行的開頭（票的 Solution 段，行首；格式權威見 line-continuity.md §2〈等用戶〉）。 */
const WAITING_MARK = '**等用戶**：'
const WAITING_RELEASE = '**等用戶解除**：'

/** S3：現行佇列行的票註記或文字含此字面即判為等用戶。 */
const WAITING_KEYWORD = '等用戶'

/** S2：session 檔的 status 為此值表示停下來等用戶（AskUserQuestion、權限詢問）。 */
const WAITING_STATUS = 'waiting'

/** S2 的 session 檔沒有 waitingFor 時的事項文字。 */
const WAITING_FOR_MISSING = 'session 等待中，未附原因'

/** S1 標記冒號後沒寫事項時的事項文字：照樣列出，只有解除行能清除標記。 */
const WAITING_MARK_EMPTY = '標記未附事項'

/** 等候標記行與解除行的開頭（票的 Solution 段，行首；格式權威見 line-continuity.md §2〈等候〉）。 */
const HOLD_MARK = '**等候**：'
const HOLD_RELEASE = '**等候解除**：'

/**
 * 票 Solution 段一類標記的最後一行：標記行取冒號後的事項（空白時為 WAITING_MARK_EMPTY），解除行或沒有任何標記行時為 null。
 * 只認嚴格行首（不容前導空白）且不在 fenced code block 內的固定格式，
 * 所以縮排行、格式示例、其他段落的引用與自由文字都不算。各類標記只看本類的標記行與解除行，互不解除。
 */
function lastMarkOf(text: string, mark: string, release: string): string | null {
  let item: string | null = null
  for (const line of unfencedSolutionLines(text)) {
    if (line.startsWith(mark)) item = line.slice(mark.length).trim() || WAITING_MARK_EMPTY
    else if (line.startsWith(release)) item = null
  }
  return item
}

/** 票 Solution 段最後一行等用戶標記（S1）的事項；自由文字（「待用戶」）不算。判讀規則見 lastMarkOf。 */
export function parseWaitingMark(text: string): string | null {
  return lastMarkOf(text, WAITING_MARK, WAITING_RELEASE)
}

/** 票 Solution 段最後一行等候標記的事項（`<對象>｜<事項>` 原文）；與等用戶標記各自判定。判讀規則見 lastMarkOf。 */
export function parseHoldMark(text: string): string | null {
  return lastMarkOf(text, HOLD_MARK, HOLD_RELEASE)
}

/**
 * 票檔原文解析為佇列票的狀態：status（缺欄為 unknown）、title、S1 等用戶標記、等候標記。readers.ts 讀到票檔後一律經此函式，
 * 所以看板與 line_status 取得的欄位只在這裡組成一次。
 */
export function ticketStatusOf(id: string, text: string): TicketStatus {
  return {
    id,
    status: parseFrontmatterStatus(text) ?? UNKNOWN_STATUS,
    title: parseFrontmatterTitle(text),
    waiting: parseWaitingMark(text),
    holding: parseHoldMark(text),
  }
}

/** 佇列票註記去掉外層全形括號（`（等用戶開 --debug）` → `等用戶開 --debug`）；不是整段括號時原樣回傳。 */
function unwrapNote(note: string): string {
  return note.startsWith('（') && note.endsWith('）') ? note.slice(1, -1).trim() : note
}

/**
 * 一條未收線的線的等用戶項，依 S1（票面標記）、S3（佇列行註記）、S2（session 等待中）的順序。
 * S1 與 S3 只看現行佇列行裡未 completed 的票；S3 的純文字片段沒有票號，照列。
 * base 為線號與佇列行的 session 名稱，tokens 為現行佇列行拆好的票序（line_status 與看板的拆法不同，由呼叫端拆）。
 */
function liveLaneWaiting(
  base: { lane: number; session: string | null },
  tokens: readonly QueueToken[],
  sessions: readonly SessionState[],
  tickets: ReadonlyMap<string, TicketStatus>,
): WaitingItem[] {
  const marks: WaitingItem[] = []
  const notes: WaitingItem[] = []
  for (const token of tokens) {
    if (token.kind === 'text' && token.text.includes(WAITING_KEYWORD)) {
      notes.push({ ...base, ticketId: null, item: token.text, source: 'S3' })
    }
    if (token.kind !== 'ticket') continue
    const ticket = tickets.get(token.id)
    if (ticket?.status === COMPLETED_STATUS) continue
    if (ticket?.waiting != null) marks.push({ ...base, ticketId: token.id, item: ticket.waiting, source: 'S1' })
    if (token.note.includes(WAITING_KEYWORD)) notes.push({ ...base, ticketId: token.id, item: unwrapNote(token.note), source: 'S3' })
  }
  const session = base.session === null ? undefined : findSessionByName(sessions, base.session)
  const sessionWaiting =
    session?.status === WAITING_STATUS ? [{ ...base, ticketId: null, item: session.waitingFor ?? WAITING_FOR_MISSING, source: 'S2' as const }] : []
  return [...marks, ...notes, ...sessionWaiting]
}

/**
 * 各條未收線的線的等用戶項（依線號，各線內 S1、S3、S2）：看板「用戶待辦」群組的 U2。
 * 與 lineStatusReport 的等用戶段同一份判定；收線（含附說明的收線寫法）的線不判。
 */
export function lanesWaiting(input: {
  lanes: readonly LaneLine[]
  sessions: readonly SessionState[]
  tickets: readonly TicketStatus[]
  prefix: string
}): WaitingItem[] {
  const tickets = new Map(input.tickets.map(ticket => [ticket.id, ticket]))
  return input.lanes
    .filter(lane => endedForm(lane.queue) === null)
    .flatMap(lane => liveLaneWaiting({ lane: lane.lane, session: lane.session }, parseQueue(lane.queue, input.prefix), input.sessions, tickets))
}

/** 閒置無進度門檻的設定檔（相對主 checkout，選用）與鍵；設定檔其他鍵（coordinationTicket）由協調票解析 CLI 讀取。 */
export const IDLE_CONFIG_PATH = '.claude/project-integration/multi-session.json'
export const IDLE_CONFIG_KEY = 'idleNoProgressMinutes'

/** 閒置無進度的預設門檻（分鐘）。 */
export const IDLE_NO_PROGRESS_DEFAULT_MINUTES = 30

const MINUTE_MS = 60_000

/** 閒置無進度判定的 session 狀態：只有 idle 才判（busy 為線在做事，waiting 已歸等用戶 S2）。 */
const IDLE_STATUS = 'idle'

/**
 * 設定檔原文解析為閒置無進度門檻：沒有設定檔（null）或沒有該鍵時取預設值；JSON 無效或值不是正數時取預設值並附警告，
 * 讓呼叫端寫進 log，不與「沒有設定」同形。
 */
export function parseIdleThresholdMinutes(text: string | null): { minutes: number; warning: string | null } {
  const fallback = (warning: string | null) => ({ minutes: IDLE_NO_PROGRESS_DEFAULT_MINUTES, warning })
  if (text === null) return fallback(null)
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    // 原因由回傳的 warning 交給呼叫端記 log
    return fallback(`${IDLE_CONFIG_PATH} 不是有效 JSON，${IDLE_CONFIG_KEY} 取預設值`)
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    return fallback(`${IDLE_CONFIG_PATH} 不是 JSON 物件，${IDLE_CONFIG_KEY} 取預設值`)
  }
  const value = (parsed as Record<string, unknown>)[IDLE_CONFIG_KEY]
  if (value === undefined) return fallback(null)
  if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) {
    return fallback(`${IDLE_CONFIG_PATH} 的 ${IDLE_CONFIG_KEY} 不是正數（${JSON.stringify(value)}），取預設值`)
  }
  return { minutes: value, warning: null }
}

/** 一條線閒置無進度的判定結果：閒置分鐘數（無條件捨去）、採用的門檻、佇列內未完成的票數。 */
export type IdleNoProgress = { idleMinutes: number; thresholdMinutes: number; openCount: number }

/**
 * 一條線是否閒置無進度（line-continuity.md §2〈等候〉：idle、佇列有未完成票、又沒有任一種標記即停擺）。
 * 看板線標題（lanesView.tsx）與 line_status 過期項（continuity.ts）都呼叫本函式，判定只有這一份。成立條件全部滿足才回傳結果：
 * 不是附說明的收線寫法、佇列行有 session 名稱且該 session 存活、status 為 idle 且有 statusUpdatedAt、
 * 閒置時長超過門檻、佇列有未 completed 的票、沒有任何等用戶項（S1／S2／S3，與 lanesWaiting 同一個函式）、
 * 佇列內未 completed 的票都沒有等候標記。
 */
export function laneIdleNoProgress(
  lane: { session: string | null; tokens: readonly QueueToken[]; ended?: 'with-note' | null },
  context: { tickets: readonly TicketStatus[]; sessions: readonly SessionState[]; nowMs: number; thresholdMinutes: number },
): IdleNoProgress | null {
  if (lane.ended === 'with-note' || lane.session === null) return null
  const session = findSessionByName(context.sessions, lane.session)
  if (session?.status !== IDLE_STATUS || session.statusUpdatedAt === null) return null
  const idleMs = context.nowMs - session.statusUpdatedAt
  if (idleMs <= context.thresholdMinutes * MINUTE_MS) return null
  const tickets = new Map(context.tickets.map(ticket => [ticket.id, ticket]))
  const open = lane.tokens.flatMap(token => (token.kind === 'ticket' && tickets.get(token.id)?.status !== COMPLETED_STATUS ? [token.id] : []))
  if (open.length === 0) return null
  // 只看有無等用戶項，線號不出現在結果中
  if (liveLaneWaiting({ lane: 0, session: lane.session }, lane.tokens, context.sessions, tickets).length > 0) return null
  if (open.some(id => tickets.get(id)?.holding != null)) return null
  return { idleMinutes: Math.floor(idleMs / MINUTE_MS), thresholdMinutes: context.thresholdMinutes, openCount: open.length }
}
