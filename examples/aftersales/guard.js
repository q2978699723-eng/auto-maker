// 售后助手闸门（域 11 / P39–P42）：入口否决 + 工具入参拦截 + 工具结果脱敏。
// 配置优先取 ctx.config.rules（L2 测试注入），否则读 rulesPath（运行时 ~/.dsh/guard/aftersales.json）。
// 工具层配置缺失时 fail-closed；入口层是软约束，不误伤正常对话。
import { readFileSync } from 'node:fs'

export const name = 'aftersales-guard'

function loadRules(ctx) {
  const cfg = ctx.config || {}
  if (cfg.rules !== undefined) return cfg.rules || null
  if (!cfg.rulesPath) return null
  try {
    return JSON.parse(readFileSync(cfg.rulesPath, 'utf8'))
  } catch {
    return null
  }
}

function textOf(value) {
  return JSON.stringify(value ?? '')
}

function hits(text, terms) {
  return (terms || []).some((t) => t && text.includes(String(t)))
}

export function apply(ctx) {
  ctx.on('agent/pre-step', async (payload, next) => {
    const rules = loadRules(ctx)
    if (!rules) return next() // 入口级软约束：配置缺失不拦正常对话
    const messages = payload?.messages || []
    const last = messages[messages.length - 1]
    if (!last || last.role !== 'user') return next()
    if (hits(textOf(last.content), rules.input_blocklist)) {
      // pre-step 只能否决，不能直接发固定回复；用户可见结果需在 L3 实测
      return { kind: 'reject' }
    }
    return next()
  })

  ctx.on('tools/pre-execute', async (exec, next) => {
    const rules = loadRules(ctx)
    if (!rules) {
      return {
        kind: 'deny',
        reason: '闸门配置不可用，已按 fail-closed 阻断。请联系维护人检查 guard-config.json。',
      }
    }
    if (hits(textOf(exec?.arguments), rules.input_blocklist)) {
      return {
        kind: 'deny',
        reason: '请求含证件/密钥类信息。本 agent 不收集证件信息；请删除后重试，或转人工。',
      }
    }
    return next()
  })

  ctx.on('tools/post-execute', async (exec, result, next) => {
    const rules = loadRules(ctx)
    if (!rules || !result || result.isError) return next()
    let text = textOf(result.value)
    let changed = false
    for (const pattern of rules.output_rules || []) {
      try {
        const re = new RegExp(pattern, 'g')
        if (re.test(text)) {
          changed = true
          text = text.replace(re, '[已脱敏]')
        }
      } catch {
        // 非法正则不阻断调用；由维护人按 P50 复查词表
      }
    }
    if (!changed) return next()
    return { kind: 'accept', content: [{ type: 'text', text }] }
  })
}