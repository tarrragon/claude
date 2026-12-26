// 線的結論狀態端到端：看板的線標題、待開與請關閉的列、已收線折行、頂端摘要行，以及 line_status 對同一批資料的輸出。
// fixture 仿協調票的實際結構與用語（目標行、多行現行佇列、帶鍵的用戶待辦與完成行），票號為仿真值。

import { describe, expect, test } from 'claude-code/testing'

import { sessionJson, ticketFile } from './fixtures'
import { laneGroupId } from '../hooks/layout'
import { groupFrameKey, groupTitleKey } from '../hooks/lanesView'
import { COORDINATION_TICKET_FILE, NOW_MS, PANE_TEST_TIMEOUT_MS, SESSIONS, TICKET_FOLDER, childrenOf, startBoard, textsOf, textOf } from './paneHarness'
import type { Described, Stub, Ui } from './paneHarness'

const COORDINATION = [
  '---',
  'status: in_progress',
  '---',
  '## Solution',
  '**L62 目標**：守衛補修兩張收完',
  '**L62 現行佇列**（守衛補修）：101',
  '**L62 現行佇列**（守衛補修）：（無）',
  '**L66 現行佇列**（工作樹清理）：（無）',
  '**用戶待辦**（L66-compact）：收線後的 session 請 compact',
  '**L74 目標**：結案閘門與票面欄位修正',
  '**L74 現行佇列**（結案閘門與票面欄位修正）：（無）',
  '**用戶待辦**（L74-關閉）：關閉 session「結案閘門與票面欄位修正」（已收線，沒有在途工作）',
  '**L78 現行佇列**（建票選版與欄位覆寫確認）：201 → 202 → 203 → 204 → 205 → 206',
  '**L79 現行佇列**（閘門環境錯誤與工作樹批次清理）：301',
  '**L80 現行佇列**（目錄切換放行收窄與終止守衛結案）：401',
  '**L81 現行佇列**（結案後處理對齊與提交補救說明）：501',
  '**L82 現行佇列**（看板線結論狀態與用戶動作摘要）：601',
  '**L83 現行佇列**（驗收範本修正與覆寫確認及提交補救）：701 → 702',
  '**L84 目標**：hook 驗收範本兩張收完',
  '**用戶待辦**（L84-開線）：以下列命令另開 session，開好後告訴主控',
  '**L85 現行佇列**（早已收線）：（無）',
  '**用戶待辦**（L77-關閉）：關閉 session「結案提示與批次結案對齊」',
  '**用戶待辦完成**（L77-關閉）：ListAgents 已沒有該 session。',
  '',
].join('\n')

const LIVE = [
  ['901', '結案閘門與票面欄位修正', 'busy'],
  ['902', '建票選版與欄位覆寫確認', 'busy'],
  ['903', '目錄切換放行收窄與終止守衛結案', 'busy'],
  ['904', '結案後處理對齊與提交補救說明', 'busy'],
  ['905', '看板線結論狀態與用戶動作摘要', 'idle'],
  ['906', '驗收範本修正與覆寫確認及提交補救', 'busy'],
] as const

const ticketWith = (status: string, ...lines: string[]) => `${ticketFile(status)}## Solution\n${lines.join('\n')}\n`

function scene(coordination: string = COORDINATION): Stub {
  const tickets: Record<string, string> = {
    '201': ticketFile('completed'),
    '202': ticketFile('closed'),
    '203': ticketFile('in_progress'),
    '301': ticketFile('pending'),
    '401': ticketWith('in_progress', '**等用戶**：裁定是否放寬'),
    '501': ticketWith('in_progress', '**等候**：主控｜放行送閘'),
    '601': ticketFile('in_progress'),
    '701': ticketFile('completed'),
    '702': ticketFile('closed'),
  }
  const files: Record<string, string> = { [`/repo/${COORDINATION_TICKET_FILE}`]: coordination }
  for (const [serial, text] of Object.entries(tickets)) files[`/repo/${TICKET_FOLDER}/0.5.0-W1-${serial}.md`] = text
  for (const [pid, name, status] of LIVE) {
    files[`${SESSIONS}/${pid}.json`] = sessionJson({ pid: Number(pid), name, cwd: '/repo', status, statusUpdatedAt: NOW_MS - 7_200_000, sessionId: `sid-${pid}` })
  }
  return { files, sessionEntries: LIVE.map(([pid]) => `${pid}.json`) }
}

const SUMMARY = '要你動手：開 2 個 session · 關閉 1 個 session · 等你 1 條線 · 其他待辦 1 件'

/** 一條線畫出的第一行文字：線群組為標題列 Button，待開與請關閉的列為標題 Box 的第一個 Text。 */
async function headOf(ui: Ui, lane: number): Promise<string | undefined> {
  const id = laneGroupId(lane)
  const button = await ui.find({ type: 'Button', key: `toggle:${id}` })
  if (button !== undefined) return button.text.replace(/^[▸▾] /, '')
  const title = await ui.find({ type: 'Box', key: groupTitleKey(id) })
  return title === undefined ? undefined : textsOf(childrenOf(title))[0]
}

/** 該線框內帶結論文字的內嵌 Text 的顏色與文字。 */
async function badgeOf(ui: Ui, lane: number): Promise<unknown[] | undefined> {
  const frame = await ui.find({ type: 'Box', key: groupFrameKey(laneGroupId(lane)) })
  const search = (node: unknown): unknown[] | undefined => {
    const element = node as Described
    if (typeof node !== 'object' || node === null) return undefined
    if (element.type === 'Text' && textOf(node).startsWith('［')) return [textOf(node), element.props?.color, element.props?.bold]
    for (const child of childrenOf(node)) {
      const found = search(child)
      if (found !== undefined) return found
    }
    return undefined
  }
  return frame === undefined ? undefined : search(frame)
}

/** 畫面上所有 Button 與 Text 的 key／文字依文件順序，用來斷言列的相對位置。 */
function flatten(node: unknown): string[] {
  if (typeof node !== 'object' || node === null) return []
  const element = node as Described
  if (element.type === 'Text') return [textOf(node)]
  return childrenOf(node).flatMap(child => (typeof child === 'string' ? [child] : flatten(child)))
}

describe('看板的結論狀態', () => {
  test('各狀態畫出對應的標題與顏色（已收線的折行在下一個測試）',{ timeoutMs: PANE_TEST_TIMEOUT_MS }, async ($, on) => {
    const { ui } = await startBoard($, on, scene())
    const expected: [number, string, string, string][] = [
      [74, 'L74 結案閘門與票面欄位修正［已收線・請關閉］', '［已收線・請關閉］', 'magenta'],
      [78, 'L78 建票選版與欄位覆寫確認［進行中 2／6］', '［進行中 2／6］', 'green'],
      [79, 'L79 閘門環境錯誤與工作樹批次清理［待開線・請開 session］', '［待開線・請開 session］', 'magenta'],
      [80, 'L80 目錄切換放行收窄與終止守衛結案［等你：裁定是否放寬］', '［等你：裁定是否放寬］', 'magenta'],
      [81, 'L81 結案後處理對齊與提交補救說明［等主控：放行送閘］', '［等主控：放行送閘］', 'yellow'],
      [82, 'L82 看板線結論狀態與用戶動作摘要［停擺］［閒置無進度 120 分］', '［停擺］', 'red'],
      [83, 'L83 驗收範本修正與覆寫確認及提交補救［佇列做完・待收線］', '［佇列做完・待收線］', 'yellow'],
      [84, 'L84（未開）［待開線・請開 session］', '［待開線・請開 session］', 'magenta'],
    ]
    for (const [lane, head, badge, color] of expected) {
      expect([lane, await headOf(ui, lane), await badgeOf(ui, lane)]).toEqual([lane, head, [badge, color, true]])
    }
    await ui.unmount()
  })

  test('待開線與請關閉的列依線號與線群組同排；待開線有目標行；已收線折成一行在其後', { timeoutMs: PANE_TEST_TIMEOUT_MS }, async ($, on) => {
    const { ui } = await startBoard($, on, scene())
    const drawn = flatten((await ui.find({ type: 'Box' })) as unknown).join('\n')
    const order = ['L74 結案閘門', 'L78 建票', 'L84（未開）', '目標：hook 驗收範本兩張收完', '已收線（3）：L62、L66、L85'].map(text => drawn.indexOf(text))
    expect(order.every(index => index >= 0)).toBe(true)
    expect([...order].sort((a, b) => a - b)).toEqual(order)
    expect(await ui.find({ type: 'Button', key: `toggle:${laneGroupId(84)}` })).toBeUndefined()
    expect(await ui.find({ type: 'Button', key: `toggle:${laneGroupId(74)}` })).toBeUndefined()
    await ui.unmount()
  })

  test('摘要行在用戶待辦群組之上，洋紅粗體，件數與各線狀態一致', { timeoutMs: PANE_TEST_TIMEOUT_MS }, async ($, on) => {
    const { ui } = await startBoard($, on, scene())
    const line = await ui.find({ type: 'Text', text: /^要你動手：/ })
    expect([line?.text, line?.props.color, line?.props.bold]).toEqual([SUMMARY, 'magenta', true])
    const drawn = flatten((await ui.find({ type: 'Box' })) as unknown).join('\n')
    expect(drawn.indexOf('要你動手')).toBeLessThan(drawn.indexOf('用戶待辦（'))
    await ui.unmount()
  })

  test('沒有要用戶動手的事時不畫摘要行、折行', { timeoutMs: PANE_TEST_TIMEOUT_MS }, async ($, on) => {
    const coordination = '## Solution\n**L78 現行佇列**（建票選版與欄位覆寫確認）：203\n'
    const { ui } = await startBoard($, on, scene(coordination))
    expect(await ui.find({ type: 'Text', text: /^要你動手/ })).toBeUndefined()
    expect(await ui.find({ type: 'Text', text: /^已收線（/ })).toBeUndefined()
    await ui.unmount()
  })

  test('session 狀態讀不到：不畫待開與請關閉的列，摘要行註明未判', { timeoutMs: PANE_TEST_TIMEOUT_MS }, async ($, on) => {
    const stub = scene()
    delete stub.sessionEntries
    const { ui } = await startBoard($, on, stub)
    expect(await headOf(ui, 84)).toBeUndefined()
    expect(await headOf(ui, 74)).toBeUndefined()
    expect((await ui.find({ type: 'Text', text: /^要你動手：/ }))?.text).toContain('（session 狀態讀不到，開關 session 未判）')
    expect((await ui.find({ type: 'Text', text: /^已收線（/ }))?.text).toBe('已收線（4）：L62、L66、L74、L85')
    await ui.unmount()
  })

  test('協調票讀不到時不畫摘要行與結論各列', { timeoutMs: PANE_TEST_TIMEOUT_MS }, async ($, on) => {
    const stub = scene()
    delete stub.files[`/repo/${COORDINATION_TICKET_FILE}`]
    const { ui } = await startBoard($, on, stub)
    expect(await ui.find({ type: 'Text', text: /^(要你動手|已收線（)/ })).toBeUndefined()
    await ui.unmount()
  })
})

describe('搬到協調票版本目錄的票', () => {
  const coordination = '## Solution\n**L78 現行佇列**（建票選版與欄位覆寫確認）：0.4.0-W1-900 → 0.4.0-W1-901 → 203\n'
  const movedDone = `/repo/${TICKET_FOLDER}/0.4.0-W1-900.md`
  const movedOpen = `/repo/${TICKET_FOLDER}/0.4.0-W1-901.md`

  test('看板與 line_status 讀得到 status 與 title，已結案張數計入', { timeoutMs: PANE_TEST_TIMEOUT_MS }, async ($, on) => {
    const stub = scene(coordination)
    stub.files[movedDone] = ticketFile('completed')
    stub.files[movedOpen] = ticketFile('in_progress', '搬版的票')
    const { ui } = await startBoard($, on, stub)
    expect(await headOf(ui, 78)).toBe('L78 建票選版與欄位覆寫確認［進行中 1／3］')
    await ui.press({ key: `toggle:${laneGroupId(78)}` })
    await ui.press({ key: `toggle:${laneGroupId(78)}:detail` })
    expect(await ui.find({ type: 'Text', text: /｜in_progress｜搬版的票$/ })).toBeDefined()
    const outcome = await $.tool.call({ tool: 'mcp__line-board__line_status' } as never)
    expect(String((outcome as { result?: unknown }).result)).toContain('L78（建票選版與欄位覆寫確認）：進行中 1／3')
    await ui.unmount()
  })

  test('對照：協調票版本目錄沒有該票檔時為未終態', { timeoutMs: PANE_TEST_TIMEOUT_MS }, async ($, on) => {
    const { ui } = await startBoard($, on, scene(coordination))
    expect(await headOf(ui, 78)).toBe('L78 建票選版與欄位覆寫確認［進行中 0／3］')
    await ui.unmount()
  })
})

describe('全部線都收線', () => {
  test('有現行佇列行時不印「協調票尚無現行佇列行」，畫出已收線折行', { timeoutMs: PANE_TEST_TIMEOUT_MS }, async ($, on) => {
    const { ui } = await startBoard($, on, scene('## Solution\n**L62 現行佇列**（守衛補修）：（無）\n'))
    expect((await ui.find({ type: 'Text', text: /^已收線（/ }))?.text).toBe('已收線（1）：L62')
    expect(await ui.find({ type: 'Text', text: /尚無現行佇列行/ })).toBeUndefined()
    await ui.unmount()
  })
})

describe('line_status 與看板同一份判定', () => {
  test('摘要行、各線結論、待開與請關閉各一行，已收線只列狀態 3', { timeoutMs: PANE_TEST_TIMEOUT_MS }, async ($, on) => {
    const { ui } = await startBoard($, on, scene())
    const outcome = await $.tool.call({ tool: 'mcp__line-board__line_status' } as never)
    const lines = String((outcome as { result?: unknown }).result).split('\n')
    expect(lines[1]).toBe(SUMMARY)
    const heads = lines.filter(line => /^L\d+/.test(line)).map(line => line.split('｜')[0])
    expect(heads).toEqual([
      'L78（建票選版與欄位覆寫確認）：進行中 2／6',
      'L79（閘門環境錯誤與工作樹批次清理）：待開線・請開 session',
      'L80（目錄切換放行收窄與終止守衛結案）：等你：裁定是否放寬',
      'L81（結案後處理對齊與提交補救說明）：等主控：放行送閘',
      'L82（看板線結論狀態與用戶動作摘要）：停擺',
      'L83（驗收範本修正與覆寫確認及提交補救）：佇列做完・待收線',
      'L84：待開線・請開 session',
      'L74（結案閘門與票面欄位修正）：已收線・請關閉',
    ])
    expect(lines).toContain('L84：待開線・請開 session｜目標：hook 驗收範本兩張收完')
    expect(lines).toContain('已收線：L62、L66、L85')
    await ui.unmount()
  })
})
