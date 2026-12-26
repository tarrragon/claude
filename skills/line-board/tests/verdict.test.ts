// verdict.ts 的測試：線的結論狀態八種、判定順序、邊界、顯示文字、顏色與頂端摘要行。
// 輸入由仿協調票全文經既有解析函式組成（佇列行、目標行、待辦行），票號為仿真值。

import { describe, expect, test } from 'claude-code/testing'

import { session } from './fixtures'
import { parseLaneGoals, parseLaneLines } from '../hooks/lanes'
import { verdictColor } from '../hooks/statusColor'
import { parseUserTodos } from '../hooks/userTodos'
import { formatUserActionSummary, laneVerdicts, todoKeyKind, todoKeyLane, userActionSummary, verdictText } from '../hooks/verdict'
import type { LaneVerdict, SessionState, TicketStatus } from '../types'

const PREFIX = '0.5.0-W1-'
const NOW_MS = Date.UTC(2026, 9, 19, 8, 0, 0)
const busy = (name: string) => session({ name, status: 'busy' })
const idle = (name: string) => session({ name, status: 'idle', statusUpdatedAt: NOW_MS - 7_200_000 })
const ticket = (serial: string, status: string, marks: Partial<TicketStatus> = {}): TicketStatus => ({ id: `${PREFIX}${serial}`, status, ...marks })

type Scene = { lines: string[]; sessions?: SessionState[]; tickets?: TicketStatus[]; isSessionsReadable?: boolean }

function judge({ lines, sessions = [], tickets = [], isSessionsReadable = true }: Scene): LaneVerdict[] {
  const text = ['## Solution', ...lines, ''].join('\n')
  return laneVerdicts({
    lanes: parseLaneLines(text),
    goals: [...parseLaneGoals(text)].map(([lane, goal]) => ({ lane, goal })),
    todos: parseUserTodos(text),
    sessions,
    isSessionsReadable,
    tickets,
    prefix: PREFIX,
    nowMs: NOW_MS,
    thresholdMinutes: 30,
  })
}

const kindsOf = (verdicts: readonly LaneVerdict[]) => verdicts.map(item => [item.lane, item.kind])
const summaryOf = (scene: Scene) => {
  const text = ['## Solution', ...scene.lines, ''].join('\n')
  const readable = scene.isSessionsReadable ?? true
  return formatUserActionSummary(userActionSummary(judge(scene), parseUserTodos(text), readable))
}

describe('待辦鍵', () => {
  test('線號比對到連字號為止；開線、關閉可帶序號；其他以 L<n>- 開頭者為一般待辦', () => {
    expect(['L8-開線', 'L82-開線-2', 'L8-關閉', 'L8-關閉-3', 'L8-誤開關閉', 'L8-compact', 'L8', '560'].map(key => [todoKeyLane(key), todoKeyKind(key)])).toEqual([
      [8, 'open'],
      [82, 'open'],
      [8, 'close'],
      [8, 'close'],
      [8, 'general'],
      [8, 'general'],
      [null, null],
      [null, null],
    ])
    expect([todoKeyLane(null), todoKeyKind(null)]).toEqual([null, null])
  })
})

describe('八種結論狀態', () => {
  test('1 待開線：沒有佇列行而有目標行或開線待辦；有佇列行而名稱不存活或沒寫名稱且有未終態票', () => {
    const verdicts = judge({
      lines: [
        '**L1 目標**：甲',
        '**用戶待辦**（L2-開線）：開 session',
        '**L3 現行佇列**（gone）：100',
        '**L4 現行佇列**：100',
      ],
    })
    expect(kindsOf(verdicts)).toEqual([[1, 'to-open'], [2, 'to-open'], [3, 'to-open'], [4, 'to-open']])
    expect(verdicts.map(item => [item.hasQueueLine, item.goal, item.session])).toEqual([
      [false, '甲', null],
      [false, null, null],
      [true, null, 'gone'],
      [true, null, null],
    ])
  })

  test('2 已收線・請關閉與 3 已收線：收線且名稱存活才請關閉', () => {
    const lines = ['**L1 現行佇列**（alive）：（無）', '**L2 現行佇列**（gone）：（無）', '**L3 現行佇列**（alive2）：（無）（全數終態）']
    expect(kindsOf(judge({ lines, sessions: [busy('alive'), busy('alive2')] }))).toEqual([[1, 'ended-close'], [2, 'ended'], [3, 'ended-close']])
  })

  test('4 等你：等用戶項在前、用戶待辦在後，多項時附另 N 項', () => {
    const [verdict] = judge({
      lines: ['**用戶待辦**（L1-compact）：請 compact', '**L1 現行佇列**（s）：100（等用戶驗證）'],
      sessions: [busy('s')],
      tickets: [ticket('100', 'in_progress', { waiting: '開 --debug 重啟' })],
    })
    expect(verdict?.kind).toBe('waiting-user')
    expect(verdictText(verdict as LaneVerdict)).toBe('等你：開 --debug 重啟（另 2 項）')
  })

  test('4 等你：單一事由不附另 N 項；關閉待辦與一般待辦都算', () => {
    const verdicts = judge({
      lines: ['**L1 現行佇列**（s）：100', '**L2 現行佇列**（t）：100', '**用戶待辦**（L1-關閉）：關舊的', '**用戶待辦**（L2-誤開關閉）：關掉誤開的'],
      sessions: [busy('s'), busy('t')],
      tickets: [ticket('100', 'pending')],
    })
    expect(verdicts.map(item => verdictText(item))).toEqual(['等你：關舊的', '等你：關掉誤開的'])
  })

  test('5 等主控：附事項；只寫主控沒有事項時不附；事由超過 20 字元時截斷', () => {
    const verdicts = judge({
      lines: ['**L1 現行佇列**（s）：100', '**L2 現行佇列**（t）：101', '**L3 現行佇列**（u）：102'],
      sessions: [busy('s'), busy('t'), busy('u')],
      tickets: [
        ticket('100', 'in_progress', { holding: '主控｜整合裁定' }),
        ticket('101', 'in_progress', { holding: '主控' }),
        ticket('102', 'in_progress', { holding: '主控｜一二三四五六七八九十一二三四五六七八九十多' }),
      ],
    })
    expect(verdicts.map(item => verdictText(item))).toEqual(['等主控：整合裁定', '等主控', '等主控：一二三四五六七八九十一二三四五六七八九十多'])
    expect(verdictText(verdicts[2] as LaneVerdict, 20)).toBe('等主控：一二三四五六七八九十一二三四五六七八九十…')
  })

  test('6 停擺：idle 超過門檻、沒有標記、佇列有未終態的票', () => {
    const verdicts = judge({ lines: ['**L1 現行佇列**（s）：100'], sessions: [idle('s')], tickets: [ticket('100', 'in_progress')] })
    expect(verdicts.map(item => verdictText(item))).toEqual(['停擺'])
  })

  test('7 佇列做完・待收線：closed 與 completed 都算終態，idle 也不判停擺', () => {
    const verdicts = judge({ lines: ['**L1 現行佇列**（s）：100 → 101'], sessions: [idle('s')], tickets: [ticket('100', 'completed'), ticket('101', 'closed')] })
    expect(verdicts.map(item => verdictText(item))).toEqual(['佇列做完・待收線'])
  })

  test('8 進行中：已終態張數／票號張數，只讀最後一行、票號去重', () => {
    const verdicts = judge({
      lines: ['**L1 現行佇列**（s）：900', '**L1 現行佇列**（s）：100 → 101 → 102 ∥ 103 → 104 → 105 → 100'],
      sessions: [busy('s')],
      tickets: [ticket('100', 'completed'), ticket('101', 'closed'), ticket('102', 'pending')],
    })
    expect(verdicts.map(item => [verdictText(item), item.done, item.total])).toEqual([['進行中 2／6', 2, 6]])
  })

  test('顏色依輪到誰', () => {
    const kinds = ['to-open', 'ended-close', 'ended', 'waiting-user', 'waiting-coordinator', 'stalled', 'done-unended', 'in-progress'] as const
    expect(kinds.map(verdictColor)).toEqual(['magenta', 'magenta', 'gray', 'magenta', 'yellow', 'red', 'yellow', 'green'])
  })
})

describe('判定順序', () => {
  const waiting = ticket('100', 'in_progress', { waiting: '裁定', holding: '主控｜放行' })

  test('名稱不存活（1）先於等用戶標記（4）；存活時為 4，4 先於 5', () => {
    const lines = ['**L1 現行佇列**（s）：100']
    expect(kindsOf(judge({ lines, tickets: [waiting] }))).toEqual([[1, 'to-open']])
    expect(kindsOf(judge({ lines, sessions: [idle('s')], tickets: [waiting] }))).toEqual([[1, 'waiting-user']])
  })

  test('5 先於 6、7 不受已終態票的等候標記影響', () => {
    const lines = ['**L1 現行佇列**（s）：100']
    expect(kindsOf(judge({ lines, sessions: [idle('s')], tickets: [ticket('100', 'in_progress', { holding: '主控｜放行' })] }))).toEqual([[1, 'waiting-coordinator']])
    expect(kindsOf(judge({ lines, sessions: [idle('s')], tickets: [ticket('100', 'completed', { holding: '主控｜放行' })] }))).toEqual([[1, 'done-unended']])
  })
})

describe('邊界', () => {
  test('收線而目標行仍在：不判待開線', () => {
    expect(kindsOf(judge({ lines: ['**L1 目標**：甲', '**L1 現行佇列**（gone）：（無）'] }))).toEqual([[1, 'ended']])
  })

  test('session 狀態讀不到：不判 1、2，不列沒有佇列行的線，未收線的線照其餘條件判', () => {
    const verdicts = judge({
      lines: ['**L1 目標**：甲', '**L2 現行佇列**（s）：（無）', '**L3 現行佇列**（s2）：100'],
      sessions: [],
      tickets: [ticket('100', 'pending')],
      isSessionsReadable: false,
    })
    expect(kindsOf(verdicts)).toEqual([[2, 'ended'], [3, 'in-progress']])
  })

  test('票狀態讀不到當作未終態', () => {
    const lines = ['**L1 現行佇列**（s）：100 → 101']
    const sessions = [busy('s')]
    expect(judge({ lines, sessions, tickets: [ticket('100', 'completed'), ticket('101', 'unknown')] }).map(item => verdictText(item))).toEqual(['進行中 1／2'])
    expect(judge({ lines, sessions, tickets: [ticket('100', 'completed')] }).map(item => verdictText(item))).toEqual(['進行中 1／2'])
  })

  test('開線待辦未完成而 session 存活：不判待開線也不判等你', () => {
    const scene = { lines: ['**L1 現行佇列**（s）：100', '**用戶待辦**（L1-開線）：開 session'], sessions: [busy('s')], tickets: [ticket('100', 'pending')] }
    expect(kindsOf(judge(scene))).toEqual([[1, 'in-progress']])
  })

  test('L8- 不命中 L82-', () => {
    const scene = {
      lines: ['**L8 現行佇列**（a）：100', '**L82 現行佇列**（b）：100', '**用戶待辦**（L82-compact）：請 compact'],
      sessions: [busy('a'), busy('b')],
      tickets: [ticket('100', 'pending')],
    }
    expect(kindsOf(judge(scene))).toEqual([[8, 'in-progress'], [82, 'waiting-user']])
  })

  test('L<n>-誤開關閉不算開線：沒有佇列行也沒有目標時不列該線', () => {
    expect(judge({ lines: ['**用戶待辦**（L1-誤開關閉）：關掉'] })).toEqual([])
  })

  test('已收線的線的名稱被未收線的線使用：不請關閉', () => {
    const lines = ['**L1 現行佇列**（s）：（無）', '**L2 現行佇列**（s）：100']
    expect(kindsOf(judge({ lines, sessions: [busy('s')], tickets: [ticket('100', 'pending')] }))).toEqual([[1, 'ended'], [2, 'in-progress']])
  })

  test('佇列票全部終態而行內名稱不存活：佇列做完・待收線，不是待開線', () => {
    const scene = { lines: ['**L1 現行佇列**（gone）：100 → 101'], tickets: [ticket('100', 'completed'), ticket('101', 'closed')] }
    expect(kindsOf(judge(scene))).toEqual([[1, 'done-unended']])
  })

  test('idle 超過門檻而有屬該線的一般待辦：等你，不是停擺', () => {
    const scene = {
      lines: ['**L1 現行佇列**（s）：100', '**用戶待辦**（L1-compact）：請 compact'],
      sessions: [idle('s')],
      tickets: [ticket('100', 'in_progress')],
    }
    expect(kindsOf(judge(scene))).toEqual([[1, 'waiting-user']])
  })

  test('等候他線為進行中', () => {
    const scene = { lines: ['**L1 現行佇列**（s）：100'], sessions: [idle('s')], tickets: [ticket('100', 'in_progress', { holding: 'L2｜等它合併' })] }
    expect(kindsOf(judge(scene))).toEqual([[1, 'in-progress']])
  })
})

describe('頂端摘要行', () => {
  test('每個待辦只計一次：被開、關閉、等你涵蓋的不重複計；已收線的一般待辦、存活的開線待辦、無線待辦計入其他', () => {
    const scene = {
      lines: [
        '**L1 目標**：甲',
        '**L2 現行佇列**（old）：（無）',
        '**L3 現行佇列**（s3）：100',
        '**L4 現行佇列**（gone）：（無）',
        '**L5 現行佇列**（s5）：100',
        '**用戶待辦**（L1-開線）：開',
        '**用戶待辦**（L2-關閉）：關',
        '**用戶待辦**（L3-compact）：compact',
        '**用戶待辦**（L4-compact）：收線後的 compact',
        '**用戶待辦**（L5-開線）：已開好未寫完成行',
        '**用戶待辦**（sync-push）：授權',
        '**用戶待辦**：不帶鍵',
      ],
      sessions: [busy('old'), busy('s3'), busy('s5')],
      tickets: [ticket('100', 'pending')],
    }
    expect(summaryOf(scene)).toBe('要你動手：開 1 個 session · 關閉 1 個 session · 等你 1 條線 · 其他待辦 4 件')
  })

  test('請關閉的線的一般待辦計入其他待辦', () => {
    const scene = { lines: ['**L1 現行佇列**（s）：（無）', '**用戶待辦**（L1-compact）：請 compact'], sessions: [busy('s')] }
    expect(summaryOf(scene)).toBe('要你動手：關閉 1 個 session · 其他待辦 1 件')
  })

  test('已收線而不需關閉的線的關閉待辦計入其他待辦', () => {
    const scene = { lines: ['**L1 現行佇列**（gone）：（無）', '**用戶待辦**（L1-關閉）：關閉舊 session'] }
    expect(summaryOf(scene)).toBe('要你動手：其他待辦 1 件')
  })

  test('四項皆 0 且 session 讀得到時不顯示', () => {
    expect(summaryOf({ lines: ['**L1 現行佇列**（s）：100'], sessions: [busy('s')], tickets: [ticket('100', 'pending')] })).toBeNull()
  })

  test('session 讀不到：有項目時行尾註明，沒有項目時整行註明', () => {
    const lines = ['**L1 現行佇列**（s）：100']
    expect(summaryOf({ lines, tickets: [ticket('100', 'pending')], isSessionsReadable: false })).toBe('要你動手：session 狀態讀不到，開關 session 未判')
    expect(summaryOf({ lines: [...lines, '**用戶待辦**：授權'], tickets: [ticket('100', 'pending')], isSessionsReadable: false })).toBe(
      '要你動手：其他待辦 1 件（session 狀態讀不到，開關 session 未判）',
    )
  })
})
