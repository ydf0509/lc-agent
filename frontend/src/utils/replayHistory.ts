/**
 * 编辑重发时重建给模型看的历史。
 *
 * 注意：对话气泡里 assistant 的内容是“思考正文 + 最终回答”混合的展示文本，
 * 用 <!--THINK_START--> / <!--THINK_END--> 标记分隔。重放给模型时必须整段
 * 丢掉思考正文，只保留 THINK_END 之后的回答；否则模型会看到几十轮“只思考
 * 不回答”的 assistant 历史，并照着这个模式继续只输出思考。
 */

import type { ContentBlock } from './fileUpload'
import type { ReplayMessage } from '../stores/chat'

export interface ReplaySourceMessage {
  id: string
  role: string
  content: string | ContentBlock[]
}

export type ReplayMessageLike = ReplayMessage

// 完整思考块，以及流式中断导致 THINK_START 没有闭合的情况（吃到字符串末尾）。
const THINK_BLOCK_RE = /<!--THINK_START-->[\s\S]*?(?:<!--THINK_END-->|$)/g
const THINK_MARKER_RE = /<!--(?:THINK_START|THINK_END)-->/g
const UI_MARKER_RE = /<!--(?:TOOL:\d+|HTTP:\d+|SUMMARIZE:\d+:\d+|SUMMARIZE_FAIL:[^>]*)-->/g

/** 剥离完整/未闭合的思考块，只留下回答正文。 */
export function stripThinkingBlockSections(content: string): string {
  return content.replace(THINK_BLOCK_RE, '').trim()
}

/** assistant 展示文本 → 可重放给模型的回答正文。 */
export function stripAssistantDisplayContent(content: string): string {
  return content
    .replace(THINK_BLOCK_RE, '')
    .replace(THINK_MARKER_RE, '')
    .replace(UI_MARKER_RE, '')
    .trim()
}

/** user 字符串只清 UI 标记，不剥离正文（用户粘贴的内容原样保留）。 */
function stripUserDisplayMarkers(content: string): string {
  return content
    .replace(THINK_MARKER_RE, '')
    .replace(UI_MARKER_RE, '')
    .trim()
}

/**
 * 取编辑点之前的历史消息。
 *
 * - user 多模态 content 原样透传
 * - assistant 只保留最终回答；只剩思考、没有回答的消息直接丢弃
 * - user 字符串保留正文，仅清掉 UI 标记
 */
export function buildReplayHistory(
  messages: ReplaySourceMessage[],
  beforeMessageId: string,
): ReplayMessageLike[] {
  const idx = messages.findIndex(msg => msg.id === beforeMessageId)
  if (idx < 0) return []

  const out: ReplayMessageLike[] = []
  for (const msg of messages.slice(0, idx)) {
    if (msg.role !== 'user' && msg.role !== 'assistant') continue

    if (Array.isArray(msg.content)) {
      if (msg.content.length > 0) {
        out.push({ role: msg.role, content: msg.content })
      }
      continue
    }

    const text = typeof msg.content === 'string' ? msg.content : ''
    const cleaned = msg.role === 'assistant'
      ? stripAssistantDisplayContent(text)
      : stripUserDisplayMarkers(text)
    if (cleaned.length > 0) {
      out.push({ role: msg.role, content: cleaned })
    }
  }
  return out
}
