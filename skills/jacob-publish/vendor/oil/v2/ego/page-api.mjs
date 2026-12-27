// Included in the Ego Node script after the task header. Scope every action to p1.
// A missing/foreign space must never turn a recheck into a new upload.
let jacobTask, jacobPage, newSpace;
const cliLog = line => console.log(line);
const wait = seconds => new Promise(resolve => setTimeout(resolve, seconds * 1000));
// Every mutating primitive goes through the same ownership check. When a user
// takes over in a long upload, do not let the next async continuation type/click.
let protectionRequired = false;
let controlLost = false;
const assertControl = async (point = null) => {
  if (controlLost) throw new Error('User has taken control of this task space');
  if (!protectionRequired) return;
  const status = await jacobPage.evaluate(({key, coords}) => {
    const state = window[key];
    if (state?.takenOver || state?.armed === false) return 'manual';
    if (!state || state.version !== 2 || !state.armed) return 'unprotected';
    const button = document.getElementById('jacob-manual-handoff');
    if (!button || !button.isConnected || button !== state.button) return 'unprotected';
    if (coords && button.contains(document.elementFromPoint(...coords))) return 'manualTarget';
    return 'agent';
  }, {key: FINAL_GUARD_KEY, coords:point});
  if (status === 'manual') {
    controlLost = true;
    throw new Error('User has taken control of this task space');
  }
  if (status !== 'agent') throw new Error('Draft input suspended: ' + status);
};
const js = async expression => {
  await assertControl();
  return jacobPage.evaluate(expression);
};
const cdp = async (method, params) => {
  await assertControl();
  if (method === 'DOM.setFileInputFiles' && typeof jacobResume !== 'undefined' &&
      jacobResume && params.files?.includes(videoPath)) throw new Error('Resume will not upload another video');
  return jacobPage.cdp(method, params);
};
const pressKey = async key => {
  await assertControl();
  return jacobPage.keyboard.press(key);
};
const pasteText = async text => {
  await assertControl();
  return jacobPage.keyboard.paste(text);
};
// A prior paste may already have committed a chip. Read back both the value and
// focus before Enter, so focus drift cannot send a submit key to another control.
async function enterTag(selector, value, hasChip) {
  const observe = async () => js(String.raw`((selector)=>{
    const input=document.querySelector(selector);
    return input ? {focused:input===document.activeElement, value:input.value} : null;
  })(${JSON.stringify(selector)})`);
  const before=await observe();
  if (!before?.focused || (before.value && before.value !== value))
    return {ok:false,reason:'标签焦点或内容与预期不同，停止输入'};
  let timeout=false;
  if (!before.value) {
    try { await pasteText(value); }
    catch(error) {
      if (!/timed out|timeout/i.test(String(error))) throw error;
      timeout=true;
    }
  }
  for (let attempt=0;attempt<8;attempt++) {
    await wait(.2);
    if (await hasChip()) return {ok:true,committed:true};
    const after=await observe();
    if (!after?.focused) break;
    if (after.value === value) {
      await pressKey('Enter');
      return {ok:true,committed:false};
    }
    if (after.value) break;
  }
  if (timeout) throw new Error('Input timeout: unknown chip status, stopped without retyping');
  return {ok:false,reason:'没有确认标签已写入，停止输入'};
}

const hover = async (selector, opts) => {
  await assertControl();
  return jacobPage.hover(selector, opts);
};
const click = async (target, opts) => {
  await assertControl(Array.isArray(target) ? target : null);
  if (Array.isArray(target)) return jacobPage.mouse.click(target[0], target[1], opts);
  if (/jacob-manual-handoff|我来接管|点此接管/.test(target)) throw new Error('Human-only control');
  return jacobPage.click(target.replace(/^loc=/, ''), opts);
};
const uploadFile = async (selector, file) => {
  await assertControl();
  if (typeof jacobResume !== 'undefined' && jacobResume && file === videoPath) {
    throw new Error('Resume will not upload another video');
  }
  return jacobPage.setInputFiles(selector, [file]);
};

async function gotoAndWait(url, { settle = 0 } = {}) {
  if (url !== PLATFORM_URLS[platform]) throw new Error('Unexpected destination');
  await jacobPage.goto(url);
  if (settle) await wait(settle);
}

async function selectTaskSpace() {
  const spaces = await listTaskSpaces();
  const entries = spaces.filter(s => s.name === taskName);
  if (entries.length > 1) throw new Error('Ambiguous task space');
  const entry = entries[0];
  if (entry && ['user', 'agentDelegatedToUser'].includes(entry.ownership)) {
    throw new Error('User has taken control of this task space');
  }
  if (taskSpaceRef && (!entry || String(entry.id) !== String(taskSpaceRef))) {
    throw new Error('Task space changed. Check the original editor manually.');
  }
  if (profileId) throw new Error('Jacob uses the active Ego profile only');
  newSpace = !entry;
  jacobTask = entry ? await useTaskSpace(taskName) : await createTaskSpace(taskName);
  if (!jacobTask.spaceId || jacobTask.name !== taskName ||
      (taskSpaceRef && String(jacobTask.spaceId) !== String(taskSpaceRef))) {
    throw new Error('Wrong Ego task space');
  }
  activeTaskSpace = { id: jacobTask.spaceId, name: jacobTask.name };
  return activeTaskSpace;
}

async function selectPlatformTab() {
  jacobPage = jacobTask.page('p1');
  let url = newSpace ? '' : await jacobPage.url();
  if (!url || /^(about:blank|chrome:\/\/newtab\/?|chrome:\/\/new-tab-page\/?)$/.test(url)) {
    if (taskSpaceRef) throw new Error('Original page is missing');
    await gotoAndWait(PLATFORM_URLS[platform], {settle: 1.5});
    url = await jacobPage.url();
  }
  if (new URL(url).origin !== new URL(PLATFORM_URLS[platform]).origin) {
    return { ok: false, blocker: typedBlocker('AUTH_REQUIRED', '请检查登录或页面重定向', { requiresUser: true }) };
  }
  const info = await js('({w:innerWidth,h:innerHeight})');
  if (!info || info.w < 300 || info.h < 300) {
    return {ok:false, blocker:typedBlocker('INPUT_CHANNEL_BROKEN', 'Ego Lite 页面视口不可用')};
  }
  return {ok:true, info};
}
