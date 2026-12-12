import assert from 'node:assert/strict'
import { buildReplayHistory, stripThinkingBlockSections } from '../src/utils/replayHistory.ts'

const failures = []

function check(name, fn) {
  try {
    fn()
  } catch (e) {
    failures.push(`${name}: ${e.message}`)
  }
}

check('assistant 重放只保留 THINK_END 之后的回答', () => {
  const history = buildReplayHistory([
    { id: 'u1', role: 'user', content: '第一问' },
    { id: 'a1', role: 'assistant', content: '<!--THINK_START-->内部推理\nThe user is asking...<!--THINK_END-->\n\n最终回答' },
    { id: 'u2', role: 'user', content: '第二问' },
  ], 'u2')
  assert.equal(history.length, 2)
  assert.deepEqual(history[1], { role: 'assistant', content: '最终回答' })
})

check('只有思考、没有回答的 assistant 消息必须丢弃', () => {
  const history = buildReplayHistory([
    { id: 'u1', role: 'user', content: '第一问' },
    { id: 'a1', role: 'assistant', content: '<!--THINK_START-->只有推理，没有正文<!--THINK_END-->' },
    { id: 'u2', role: 'user', content: '第二问' },
  ], 'u2')
  assert.deepEqual(history, [{ role: 'user', content: '第一问' }])
})

check('THINK_START 没有闭合（流中断）时整段丢弃', () => {
  assert.equal(
    stripThinkingBlockSections('<!--THINK_START-->思考到一半就结束'),
    '',
  )
})

check('多个思考块都剥离，只保留回答', () => {
  const text = '<!--THINK_START-->a<!--THINK_END-->回答一<!--THINK_START-->b<!--THINK_END-->回答二'
  assert.equal(stripThinkingBlockSections(text), '回答一回答二')
})

check('assistant 回答里的 UI 标记要清掉', () => {
  const history = buildReplayHistory([
    { id: 'u1', role: 'user', content: '问' },
    { id: 'a1', role: 'assistant', content: '<!--THINK_START-->想<!--THINK_END-->答<!--TOOL:0-->案<!--HTTP:0-->' },
    { id: 'u2', role: 'user', content: '再问' },
  ], 'u2')
  assert.deepEqual(history[1], { role: 'assistant', content: '答案' })
})

check('assistant 回答里残留的单个 THINK 标记也要清掉', () => {
  const history = buildReplayHistory([
    { id: 'u1', role: 'user', content: '问' },
    { id: 'a1', role: 'assistant', content: '<!--THINK_END-->回答' },
    { id: 'u2', role: 'user', content: '再问' },
  ], 'u2')
  assert.deepEqual(history[1], { role: 'assistant', content: '回答' })
})

check('user 字符串消息保持原样（含思考标记也不当回答剥离）', () => {
  const history = buildReplayHistory([
    { id: 'u1', role: 'user', content: '用户粘贴的文本' },
    { id: 'a1', role: 'assistant', content: '<!--THINK_START-->想<!--THINK_END-->答' },
    { id: 'u2', role: 'user', content: '下一条' },
  ], 'u2')
  assert.deepEqual(history[0], { role: 'user', content: '用户粘贴的文本' })
})

check('user 多模态 content 原样透传', () => {
  const blocks = [{ type: 'text', text: '看图' }, { type: 'image_url', image_url: { url: 'data:image/png;base64,x' } }]
  const history = buildReplayHistory([
    { id: 'u1', role: 'user', content: blocks },
    { id: 'u2', role: 'user', content: '下一条' },
  ], 'u2')
  assert.equal(history.length, 1)
  assert.deepEqual(history[0], { role: 'user', content: blocks })
})

check('找不到编辑点时返回空历史', () => {
  assert.deepEqual(buildReplayHistory([{ id: 'u1', role: 'user', content: '问' }], 'missing'), [])
})

if (failures.length > 0) {
  console.error('编辑重发历史回放测试失败:')
  for (const failure of failures) console.error(`- ${failure}`)
  process.exit(1)
}

console.log('编辑重发历史回放测试通过')
