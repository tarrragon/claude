// line-board 的讀取：以 $ 讀檔與執行命令，取得一輪 snapshot 所需的各項資料，解析經 parse.ts 匯出。
// 每個讀取函式自行吸收失敗（回傳 error 結果、null 或 unknown，並記 debug log），只影響該項的顯示。
// register.tsx 的 refresh 先讀專案設定（協調票），成立時才依序呼叫本檔其餘函式並組成 snapshot。
// context 用量檔的讀取與清理在 usageReaders.ts。

import type { EngineInterface } from 'claude-code'

import type {
  DispatchesResult,
  LanesResult,
  MergeLogResult,
  ProjectConfigResult,
  SessionState,
  SessionsResult,
  SourceLogEntry,
  TicketStatus,
} from '../types'
import {
  DISPATCH_ACTIVE_PATH,
  IDLE_CONFIG_PATH,
  MERGE_LOG_PATH,
  SESSIONS_DIR,
  SOURCE_LOG_PATH,
  UNKNOWN_STATUS,
  isInRepo,
  isSessionProcessAlive,
  mergeGateEntries,
  mergeGateHolders,
  messageOf,
  parseDispatchFile,
  parseIdleThresholdMinutes,
  parseLaneGoals,
  parseLaneLines,
  parseLanes,
  parseProjectConfig,
  parseSessionFile,
  parseSourceLog,
  parseUserTodos,
  parseWorktreePaths,
  ticketStatusOf,
  sessionStatusFileNames,
  sortSessions,
  ticketFileCandidates,
  ticketPrefixOf,
} from './parse'

/** 協調票解析 CLI，相對主 checkout；與 statusline、主控接續提示共用同一支（multi-session-orchestration）。 */
export const COORDINATION_CLI_PATH = '.claude/skills/multi-session-orchestration/scripts/coordination_ticket.py'

/**
 * 呼叫協調票解析 CLI 取得協調票。CLI 無法執行（python3 不可用等）、輸出不可解析或回報 error 時回傳 error 並帶原因，不靜默。
 * 看板只在 ok 時自動開 Pane 與讀其他各項，沒有協調票的專案因此不受影響。
 */
export async function readProjectConfig($: EngineInterface, mainPath: string): Promise<ProjectConfigResult> {
  const argv = ['python3', COORDINATION_CLI_PATH, '--json', '--project-dir', mainPath]
  let config: ProjectConfigResult
  try {
    const result = await $.process.run(argv, { cwd: mainPath })
    config = parseCliResult(result.exitCode, result.stdout, result.stderr)
  } catch (error) {
    config = { kind: 'error', message: `python3 無法執行（${messageOf(error)}）` }
  }
  if (config.kind !== 'ok') $.ui.log(`line-board: 協調票解析結果為 ${config.kind}，不讀協調票`, { to: 'debug' })
  return config
}

/** CLI 在回報 error 時結束碼為 1 但仍輸出 JSON，故有 stdout 就以其為準；結束碼非 0 且 stdout 為空時，原因附結束碼與 stderr。 */
function parseCliResult(exitCode: number, stdout: string, stderr: string): ProjectConfigResult {
  if (exitCode === 0 || stdout.trim() !== '') return parseProjectConfig(stdout)
  const detail = stderr.trim() === '' ? '無輸出' : stderr.trim()
  return { kind: 'error', message: `解析 CLI 失敗（exit ${exitCode}）：${detail}` }
}

/** 一張票的票檔讀取結果：ok 為內容；error 為讀不到時的票檔路徑（相對 repo root，不是票號時為票號本身）與原因。 */
type TicketFileRead = { kind: 'ok'; text: string } | { kind: 'error'; path: string; message: string }

/**
 * 依 ticketFileCandidates 的優先序讀主 checkout 的票檔，取第一個讀得到的（與 resolveTicketFile 同序：先 hierarchical、再 flat）；
 * 都讀不到時回傳第一個候選的路徑與錯誤（ticket 系統新建票檔的位置）。
 */
async function readTicketFile($: EngineInterface, mainPath: string, id: string, homeTicketId?: string): Promise<TicketFileRead> {
  const candidates = ticketFileCandidates(id, homeTicketId)
  const first = candidates[0]
  if (first === undefined) return { kind: 'error', path: id, message: '不是票號' }
  let firstError: unknown = null
  for (const path of candidates) {
    try {
      return { kind: 'ok', text: await $.fs.read(`${mainPath}/${path}`) }
    } catch (error) {
      // 候選路徑不存在是正常情形（先試 hierarchical 再試 flat）；都讀不到時由呼叫端記 debug log
      firstError ??= error
    }
  }
  return { kind: 'error', path: first, message: messageOf(firstError) }
}

/** 合併閘門紀錄顯示的行數（只計開始與結束行）。 */
const MERGE_LOG_LINES = 8

/**
 * 以 `git worktree list --porcelain` 取本 repo 的所有 checkout：第一筆為主 checkout（看板 session 在 worktree 內啟動也指向它），
 * 全部用來判定哪些 session 屬於本 repo。失敗時只有 session root 一筆，並帶原因顯示。
 */
export async function findCheckouts(
  $: EngineInterface,
  root: string,
): Promise<{ checkoutPaths: string[]; checkoutNote: string | null }> {
  try {
    const result = await $.process.run(['git', 'worktree', 'list', '--porcelain'], { cwd: root })
    if (result.exitCode !== 0) {
      const note = `git worktree list 失敗（exit ${result.exitCode}），改讀 session root`
      $.ui.log(`line-board: ${note}: ${result.stderr.trim()}`, { to: 'debug' })
      return { checkoutPaths: [root], checkoutNote: note }
    }
    const paths = parseWorktreePaths(result.stdout)
    if (paths.length === 0) return { checkoutPaths: [root], checkoutNote: 'git worktree list 無輸出，改讀 session root' }
    return { checkoutPaths: paths, checkoutNote: null }
  } catch (error) {
    const note = `git worktree list 無法執行（${messageOf(error)}），改讀 session root`
    $.ui.log(`line-board: ${note}`, { to: 'debug' })
    return { checkoutPaths: [root], checkoutNote: note }
  }
}

/**
 * 讀 `~/.claude/sessions/` 的狀態檔：只讀副檔名 `.json` 的檔案（`.key` 是金鑰，從不讀取），
 * 留下 cwd 屬於本 repo 的 session，再以 `ps -p <pid> -o lstart=` 對 procStart 確認存活；已結束者只計數不列出。
 */
export async function readSessions($: EngineInterface, checkoutPaths: readonly string[]): Promise<SessionsResult> {
  const home = await $.env.get('HOME')
  if (home === undefined || home === '') return { kind: 'error', message: 'HOME 未設定' }
  const dir = `${home}/${SESSIONS_DIR}`
  let names: string[]
  try {
    names = sessionStatusFileNames(await $.fs.list(dir))
  } catch (error) {
    $.ui.log(`line-board: 列出 ${dir} 失敗：${messageOf(error)}`, { to: 'debug' })
    return { kind: 'error', message: messageOf(error) }
  }
  const parsed = await Promise.all(names.map(name => readSessionFile($, `${dir}/${name}`)))
  const inRepo = parsed.filter((session): session is SessionState => session !== null && isInRepo(session.cwd, checkoutPaths))
  const isAlive = await Promise.all(inRepo.map(session => isSessionAlive($, session)))
  const alive = inRepo.filter((_, index) => isAlive[index])
  return { kind: 'ok', sessions: sortSessions(alive), endedCount: inRepo.length - alive.length }
}

/** 讀一個狀態檔；讀不到或格式無效（例如 CC 寫到一半）時回傳 null，下一輪再讀。 */
async function readSessionFile($: EngineInterface, path: string): Promise<SessionState | null> {
  try {
    const session = parseSessionFile(await $.fs.read(path))
    if (session === null) $.ui.log(`line-board: ${path} 格式無法辨識，略過`, { to: 'debug' })
    return session
  } catch (error) {
    $.ui.log(`line-board: 讀取 ${path} 失敗：${messageOf(error)}`, { to: 'debug' })
    return null
  }
}

/**
 * `ps -o lstart` 的執行環境：procStart 是 UTC，ps 須以 UTC 輸出才能逐字比對；
 * LC_ALL=C 固定星期與月份為英文縮寫，不隨使用者 locale 改變。
 */
const PS_ENV: Readonly<Record<string, string>> = { TZ: 'UTC', LC_ALL: 'C' }

/**
 * `ps -p <pid> -o lstart=` exit 0 且啟動時間與 procStart 相同為存活；時間不同表示 pid 已被其他行程重複使用。
 * 無從比對（procStart 缺少、輸出格式不符）時退回只看 exit code；ps 本身無法執行時視為存活，以免整個區塊被清空。
 */
async function isSessionAlive($: EngineInterface, session: SessionState): Promise<boolean> {
  const pid = String(session.pid)
  try {
    const result = await $.process.run(['ps', '-p', pid, '-o', 'lstart='], { env: { ...PS_ENV } })
    const isAlive = isSessionProcessAlive(result.exitCode, result.stdout, session.procStart)
    if (result.exitCode === 0 && !isAlive) {
      $.ui.log(`line-board: pid ${pid} 的啟動時間與 ${session.name} 的 procStart 不符，視為已結束（pid 重複使用）`, {
        to: 'debug',
      })
    }
    return isAlive
  } catch (error) {
    $.ui.log(`line-board: ps -p ${pid} 無法執行（${messageOf(error)}），視為存活`, { to: 'debug' })
    return true
  }
}

/** 讀協調票（專案設定的 coordinationTicket）的現行佇列行（濾掉收線的、原文兩份）與用戶待辦行；票檔路徑由票號推導，讀不到時的訊息含票檔路徑。 */
export async function readLanes($: EngineInterface, mainPath: string, coordinationTicket: string): Promise<LanesResult> {
  const prefix = ticketPrefixOf(coordinationTicket)
  if (prefix === null) {
    // readProjectConfig 已以 ticketPrefixOf 驗過協調票，此分支只在呼叫端繞過設定判定時發生
    $.ui.log(`line-board: 協調票 ${coordinationTicket} 不是完整票號，推不出短票號前綴`, { to: 'debug' })
    return { kind: 'error', message: `${coordinationTicket}：不是完整票號` }
  }
  const file = await readTicketFile($, mainPath, coordinationTicket)
  if (file.kind === 'ok') {
    return {
      kind: 'ok',
      lanes: parseLanes(file.text, prefix),
      lines: parseLaneLines(file.text),
      todos: parseUserTodos(file.text),
      goals: [...parseLaneGoals(file.text)].map(([lane, goal]) => ({ lane, goal })),
      idleThresholdMinutes: await readIdleThresholdMinutes($, mainPath),
    }
  }
  $.ui.log(`line-board: 讀取協調票 ${file.path} 失敗：${file.message}`, { to: 'debug' })
  return { kind: 'error', message: `${file.path}：${file.message}` }
}

/**
 * 讀主 checkout 設定檔的閒置無進度門檻（分鐘）：設定檔不存在是常態（選用），取預設值只記 debug log；
 * 設定值無效時取預設值並記 debug log 寫明原因。與協調票同一輪讀取，看板與 line_status 因此取同一個值。
 */
async function readIdleThresholdMinutes($: EngineInterface, mainPath: string): Promise<number> {
  let text: string | null
  try {
    text = await $.fs.read(`${mainPath}/${IDLE_CONFIG_PATH}`)
  } catch (error) {
    $.ui.log(`line-board: 讀取 ${IDLE_CONFIG_PATH} 失敗（${messageOf(error)}），閒置無進度門檻取預設值`, { to: 'debug' })
    text = null
  }
  const { minutes, warning } = parseIdleThresholdMinutes(text)
  if (warning !== null) $.ui.log(`line-board: ${warning}`, { to: 'debug' })
  return minutes
}

/**
 * 讀各 checkout 的 SessionStart 來源紀錄並合併（worktree 內啟動的 session 寫入該 worktree 的檔）。
 * 某個 checkout 沒有紀錄檔是正常情形（尚未有 session 在其中啟動），只記 debug log；readCount 為讀到的檔數，供輸出註明。
 */
export async function readSourceLog(
  $: EngineInterface,
  checkoutPaths: readonly string[],
): Promise<{ entries: SourceLogEntry[]; readCount: number }> {
  const texts = await Promise.all(
    checkoutPaths.map(async path => {
      try {
        return await $.fs.read(`${path}/${SOURCE_LOG_PATH}`)
      } catch (error) {
        $.ui.log(`line-board: 讀取 ${path}/${SOURCE_LOG_PATH} 失敗：${messageOf(error)}`, { to: 'debug' })
        return null
      }
    }),
  )
  const found = texts.filter((text): text is string => text !== null)
  return { entries: found.flatMap(parseSourceLog), readCount: found.length }
}

/**
 * 讀主 checkout 內票檔的 status 與 title（一次讀檔，路徑由票號推導）；讀不到或無 status 欄時 status 為 unknown，
 * 讀不到或無 title 欄時 title 為 null。homeTicketId 為協調票票號：票號不變而搬到它的版本目錄的票，由此找到。
 */
export async function readTicketStatus($: EngineInterface, mainPath: string, id: string, homeTicketId?: string): Promise<TicketStatus> {
  const file = await readTicketFile($, mainPath, id, homeTicketId)
  if (file.kind === 'ok') return ticketStatusOf(id, file.text)
  $.ui.log(`line-board: 讀取 ${file.path} 失敗：${file.message}`, { to: 'debug' })
  return { id, status: UNKNOWN_STATUS, title: null, waiting: null, holding: null }
}

/**
 * 讀主 checkout 的派發紀錄：讀不到或格式錯誤（JSON 無效、dispatches 不是陣列）都回傳 error，只影響派發區塊。
 * 不讀各 worktree 的副本：派發紀錄由主 checkout 的 hook 維護，worktree 內的檔案是分支開出當下的舊副本。
 */
export async function readDispatches($: EngineInterface, mainPath: string): Promise<DispatchesResult> {
  try {
    const records = parseDispatchFile(await $.fs.read(`${mainPath}/${DISPATCH_ACTIVE_PATH}`))
    if (records === null) {
      $.ui.log(`line-board: ${DISPATCH_ACTIVE_PATH} 格式無法辨識`, { to: 'debug' })
      return { kind: 'error', message: '格式無法辨識' }
    }
    return { kind: 'ok', records }
  } catch (error) {
    $.ui.log(`line-board: 讀取 ${DISPATCH_ACTIVE_PATH} 失敗：${messageOf(error)}`, { to: 'debug' })
    return { kind: 'error', message: messageOf(error) }
  }
}

export async function readMergeLog($: EngineInterface, mainPath: string): Promise<MergeLogResult> {
  try {
    const entries = mergeGateEntries(await $.fs.read(`${mainPath}/${MERGE_LOG_PATH}`))
    return { kind: 'ok', entries: entries.slice(-MERGE_LOG_LINES), holders: mergeGateHolders(entries) }
  } catch (error) {
    $.ui.log(`line-board: 讀取 ${MERGE_LOG_PATH} 失敗：${messageOf(error)}`, { to: 'debug' })
    return { kind: 'error', message: messageOf(error) }
  }
}
