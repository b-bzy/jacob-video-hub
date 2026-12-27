const V2_RESULT_PREFIX = 'VIDEO_PUBLISHER_V2_RESULT:';
const PLATFORM_URLS = {
  douyin: 'https://creator.douyin.com/creator-micro/content/upload',
  bilibili: 'https://member.bilibili.com/platform/upload/video/frame?spm_id_from=333.1007.top_bar.upload',
  wechat_channels: 'https://channels.weixin.qq.com/platform/post/create',
  youtube: 'https://studio.youtube.com/',
};
const FINAL_TEXT = /^(发布|立即发布|定时发布|发表|投稿|立即投稿|确认发布|确认投稿)$/;
const YOUTUBE_FINAL_TEXT = /^(保存|发布|安排时间|Save|Publish|Schedule)$/i;
const FINAL_GUARD_KEY = '__VIDEO_PUBLISHER_FINAL_GUARD__';
let activeTaskSpace = null;
let taskSpaceRecovery = null;

const compactText = value => String(value || '').replace(/\s+/g, ' ').trim();
const unique = values => [...new Set((values || []).filter(Boolean))];

function typedBlocker(code, message, options = {}) {
  return {
    code,
    message,
    retryable: options.retryable === true,
    requiresUser: options.requiresUser === true,
    evidence: options.evidence || null,
  };
}

function okGate(evidence = {}, extra = {}) {
  return { ok: true, evidence, ...extra };
}

function failedGate(evidence = {}, extra = {}) {
  return { ok: false, evidence, ...extra };
}

// Verification is a verdict about the draft. Control of the page always belongs to the creator.
async function armFinalPublishGuard() {
  const labels = platform === 'youtube' ? YOUTUBE_FINAL_TEXT : FINAL_TEXT;
  return await js(String.raw`((key, source, flags, resume) => {
    const previous = window[key]
    if (previous?.takenOver || previous?.armed === false) return {ok:false, manual:true}
    // Reuse the actual object captured by the old v1 listener. Never drop its click history.
    const installed = previous?.armed === true && [1, 2].includes(previous.version)
    if (previous && !installed) return {ok:false, reason:'unsupported guard'}
    const state = installed ? previous : {
      armed: true, armedAt: new Date().toISOString(), blockedAttempts: []
    }
    const label = new RegExp(source, flags)
    const compact = value => String(value || '').replace(/\s+/g, ' ').trim()
    const isFinal = el => {
      if (!(el instanceof Element) || !el.matches('button,input[type="submit"],[role="button"],.d-button,.bcc-button,ytcp-button,yt-button-shape,div,span')) return ''
      return [el.value, el.getAttribute('aria-label'), el.innerText, el.textContent]
        .map(compact).find(text => label.test(text)) || ''
    }
    if (!installed) {
      const intercept = event => {
        if (!state.armed) return
        const path = [event.submitter, ...(event.composedPath?.() || []), event.target]
        // Implicit Enter-based submissions may have no submitter.
        const text = path.map(isFinal).find(Boolean) || (event.type === 'submit' ? 'form' : '')
        if (!text) return
        event.preventDefault()
        event.stopImmediatePropagation()
        state.blockedAttempts.push({type:event.type,label:text,at:new Date().toISOString()})
        const button = document.getElementById('jacob-manual-handoff')
        if (button) button.textContent = '发布已拦截 · 点此接管'
      }
      document.addEventListener('click', intercept, true)
      document.addEventListener('submit', intercept, true)
    }
    // A new, explicitly authorized recovery starts a fresh observation window.
    // Never grant control or wipe the audit trail on a retry.
    if (resume) state.priorAttempts = state.blockedAttempts.length
    window[key] = state
    const oldButton = document.getElementById('jacob-manual-handoff')
    if (state.version !== 2 || oldButton !== state.button || !state.button?.isConnected) {
      oldButton?.remove()
      const button = document.createElement('button')
      button.id = 'jacob-manual-handoff'
      button.type = 'button'
      button.textContent = 'Jacob · 我来接管'
      button.title = '随时暂停自动填写并转为本人操作。接管不会发布。'
      button.style.cssText = 'position:fixed;left:14px;bottom:18px;z-index:2147483647;padding:10px 16px;border:0;border-radius:8px;background:#184b42;color:white;font:15px sans-serif;cursor:pointer'
      button.addEventListener('click', event => {
        event.preventDefault()
        event.stopImmediatePropagation()
        if (event.isTrusted !== true || !state.armed || state.button !== button) return
        const caution = state.verified ? '草稿已核验。' : '草稿尚未核验完整，请检查视频、话题和封面。'
        if (!window.confirm(caution + '确认接管本页？自动填写会停止，接管不会发布。请亲自核对账号、声明和可见范围后再提交。')) return
        state.takenOver = true
        state.armed = false
        button.remove()
      })
      state.button = button
      document.documentElement.appendChild(button)
    }
    state.version = 2
    state.verified = false
    return {ok: !!state.button.isConnected, armed:state.armed, version:state.version,
      armedAt:state.armedAt, blockedAttempts:state.blockedAttempts.length}
  })(${JSON.stringify(FINAL_GUARD_KEY)}, ${JSON.stringify(labels.source)}, ${JSON.stringify(labels.flags)}, ${typeof jacobResume !== "undefined" && jacobResume && phase === "inspect" && !!taskSpaceRef})`);
}

async function inspectFinalPublishGuard() {
  return await js(String.raw`((key) => {
    const state = window[key]
    return {armed:state?.armed === true && state?.version === 2,
      manual:state?.takenOver === true || state?.armed === false,
      handoff:!!state?.button?.isConnected, version:state?.version || null,
      armedAt:state?.armedAt, blockedAttempts:(state?.blockedAttempts?.length || 0) - (state?.priorAttempts || 0), previousAttempts:state?.priorAttempts || 0,
      attempts:state?.blockedAttempts?.slice?.(-5) || []}
  })(${JSON.stringify(FINAL_GUARD_KEY)})`);
}

function checkpointReceipts(receipts) {
  if (!receiptCheckpointPath || !jobFingerprint || !receipts || !Object.keys(receipts).length) {
    return { ok: false, skipped: true };
  }
  const payload = {
    schemaVersion: 2,
    platform,
    fingerprint: jobFingerprint,
    taskSpaceId: activeTaskSpace?.id ?? null,
    writtenAt: new Date().toISOString(),
    receipts,
  };
  fs.mkdirSync(path.dirname(receiptCheckpointPath), { recursive: true, mode: 0o700 });
  fs.chmodSync(path.dirname(receiptCheckpointPath), 0o700);
  const temp = `${receiptCheckpointPath}.${process.pid}.tmp`;
  fs.writeFileSync(temp, JSON.stringify(payload, null, 2) + '\n', { mode: 0o600 });
  fs.renameSync(temp, receiptCheckpointPath);
  fs.chmodSync(receiptCheckpointPath, 0o600);
  return { ok: true, path: receiptCheckpointPath, writtenAt: payload.writtenAt };
}

async function preparePlatform() {
  const task = await selectTaskSpace();
  const selected = await selectPlatformTab();
  if (!selected.ok) return { task, selected };
  const guard = await armFinalPublishGuard();
  if (guard.manual) {
    return { task, selected: {ok:false, blocker:typedBlocker('USER_CONTROL','用户已接管当前页面',{requiresUser:true})} };
  }
  if (!guard.ok || !guard.armed) {
    return {
      task,
      selected: {
        ok: false,
        blocker: typedBlocker('INPUT_CHANNEL_BROKEN', '最终发布按钮硬保护无法挂载', { retryable: true, evidence: guard }),
      },
    };
  }
  protectionRequired = true;
  return { task, selected, guard };
}

async function pageRootsState() {
  return await js(String.raw`(() => {
    const compact = value => String(value || '').replace(/\s+/g, ' ').trim()
    const roots = [document, ...[...document.querySelectorAll('*')].map(el => el.shadowRoot).filter(Boolean)]
    const text = roots.map(root => root.body?.innerText || root.host?.innerText || '').join('\n')
    return { url: location.href, title: document.title, text: compact(text), rootCount: roots.length }
  })()`);
}

async function inspectFinalButtons(labels = FINAL_TEXT) {
  return await js(String.raw`((source, flags) => {
    const re = new RegExp(source, flags)
    const compact = value => String(value || '').replace(/\s+/g, ' ').trim()
    const roots = [document, ...[...document.querySelectorAll('*')].map(el => el.shadowRoot).filter(Boolean)]
    return roots.flatMap(root => [...root.querySelectorAll('button, [role="button"], .d-button, .bcc-button, div, span')])
      .map(el => {
        const rect = el.getBoundingClientRect(); const style = getComputedStyle(el)
        const text = compact(el.innerText || el.textContent || '')
        const buttonish = el.tagName === 'BUTTON' || el.getAttribute('role') === 'button' || /button|btn|submit/i.test(String(el.className || ''))
        return { text, disabled: Boolean(el.disabled) || el.getAttribute('aria-disabled') === 'true' || /disabled|loading/.test(String(el.className || '')), buttonish, width: Math.round(rect.width), height: Math.round(rect.height), display: style.display, visibility: style.visibility }
      })
      .filter(item => re.test(item.text) && item.width > 12 && item.height > 12 && item.display !== 'none' && item.visibility !== 'hidden')
      .sort((a, b) => Number(b.buttonish) - Number(a.buttonish) || (a.width * a.height) - (b.width * b.height))
  })(${JSON.stringify(labels.source)}, ${JSON.stringify(labels.flags)})`);
}

async function inspectBlockingDialogs(allowPatterns = []) {
  return await js(String.raw`((allowSources) => {
    const compact = value => String(value || '').replace(/\s+/g, ' ').trim()
    const allowed = allowSources.map(source => new RegExp(source))
    const roots = [document, ...[...document.querySelectorAll('*')].map(el => el.shadowRoot).filter(Boolean)]
    const selectors = '.d-modal-mask, .semi-modal-mask, .bcc-dialog, .bcc-modal, [role="dialog"], [class*="modal-mask"], [class*="dialog-mask"]'
    return roots.flatMap(root => [...root.querySelectorAll(selectors)])
      .map(el => {
        const rect = el.getBoundingClientRect(); const style = getComputedStyle(el)
        const text = compact(el.innerText || el.textContent || '')
        const staleLeaving = /leave-active/.test(String(el.className || '')) && Number(style.opacity) === 0
        return { text: text.slice(0, 600), className: String(el.className || ''), width: rect.width, height: rect.height, opacity: style.opacity, pointerEvents: style.pointerEvents, display: style.display, visibility: style.visibility, staleLeaving }
      })
      .filter(item => item.width > 20 && item.height > 20 && item.display !== 'none' && item.visibility !== 'hidden' && !item.staleLeaving)
      .filter(item => !allowed.some(re => re.test(item.text)))
  })(${JSON.stringify(allowPatterns.map(pattern => pattern.source))})`);
}

async function setNativeInputValue(selector, value) {
  return await js(String.raw`((selector, value) => {
    const el = document.querySelector(selector)
    if (!el) return { ok: false, reason: 'input missing', selector }
    const proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set
    if (!setter) return { ok: false, reason: 'native value setter missing' }
    el.focus(); setter.call(el, value)
    el.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true, inputType: 'insertText', data: value }))
    el.dispatchEvent(new Event('change', { bubbles: true, composed: true }))
    el.blur()
    return { ok: el.value === value, value: el.value }
  })(${JSON.stringify(selector)}, ${JSON.stringify(value)})`);
}

async function removeExactStaleMask(textPattern) {
  return await js(String.raw`((source, flags) => {
    const re = new RegExp(source, flags)
    const masks = [...document.querySelectorAll('.d-modal-mask, [class*="modal-mask"]')]
      .filter(el => re.test(el.innerText || el.textContent || ''))
      .filter(el => /leave-active/.test(String(el.className || '')) && Number(getComputedStyle(el).opacity) === 0)
    masks.forEach(el => el.remove())
    return { removed: masks.length }
  })(${JSON.stringify(textPattern.source)}, ${JSON.stringify(textPattern.flags)})`);
}

async function emitObservation(observation) {
  const guard = await inspectFinalPublishGuard().catch(error => ({
    manual: /user has taken control/i.test(String(error)),
    armed: false,
    blockedAttempts: 0,
    error: String(error?.message || error),
  }));
  const payload = {
    schemaVersion: 1,
    platform,
    phase,
    taskSpaceId: activeTaskSpace?.id ?? null,
    taskSpace: activeTaskSpace?.name || taskName,
    profileId: activeTaskSpace?.profileId ?? null,
    profileName: activeTaskSpace?.profileName ?? null,
    taskSpaceRecovery,
    observedAt: new Date().toISOString(),
    finalPublishClicked: false,
    ...observation,
  };
  // Safety is injected centrally and backed by a page-level capture guard.
  // A blocked attempt keeps the draft unpublished, but intentionally fails READY
  // so accidental final-button interaction cannot pass unnoticed.
  payload.gates ||= {};
  const safetyEvidence = { finalPublishClicked: false, guardArmed: guard.armed === true, blockedAttempts: guard.blockedAttempts || 0, attempts: guard.attempts || [], guardVersion: guard.version || null, previousAttempts: guard.previousAttempts || 0 };
  payload.gates.safety = guard.armed === true && guard.blockedAttempts === 0
    ? okGate(safetyEvidence)
    : failedGate(safetyEvidence);
  if (guard.manual) {
    payload.blocker = typedBlocker('USER_CONTROL', '用户已接管，已停止自动填写', {requiresUser:true})
  } else if (!payload.blocker && (!guard.armed || !guard.handoff)) {
    payload.gates.safety = failedGate({...safetyEvidence, handoff:false})
    payload.blocker = typedBlocker('INPUT_CHANNEL_BROKEN', '接管入口丢失，停止自动填写')
  }
  if (['inspect', 'verify'].includes(phase) && !payload.blocker &&
      requiredGateNames.every(name => payload.gates[name]?.ok === true)) {
    const offered = await js(String.raw`((key) => {
      const state=window[key]
      if (!state?.armed || state.takenOver || !state.button?.isConnected || state.blockedAttempts.length !== (state.priorAttempts || 0)) return false
      state.verified = true
      state.button.textContent = 'Jacob · 我来接管'
      return true
    })(${JSON.stringify(FINAL_GUARD_KEY)})`)
    if (offered && (phase === 'verify' || jacobInspectOnly)) await jacobTask.handOff()
    if (!offered) payload.gates.safety = failedGate({ ...safetyEvidence, handoff: false })
  }
  delete payload.ready;
  cliLog(V2_RESULT_PREFIX + JSON.stringify(payload));
  return payload;
}
