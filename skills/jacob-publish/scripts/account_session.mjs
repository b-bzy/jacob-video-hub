// Injected constants: mode, targets, spaceName, expectedSpace, pageLabels.
async function accountSession() {
  const entries = (await listTaskSpaces()).filter(t => t.name === spaceName);
  const entry = entries[0];
  const report = data => console.log("JACOB_ACCOUNTS:" + JSON.stringify(data));
  if (entries.length > 1 || (expectedSpace && (!entry || String(entry.id) !== String(expectedSpace)))) {
    return report({error:"SPACE_CHANGED"});
  }
  if (mode === 'finish') {
    if (!entry || !expectedSpace || ['user','agentDelegatedToUser'].includes(entry.ownership)) {
      return report({error:'USER_CONTROL'});
    }
    const task = await useTaskSpace(spaceName);
    const keep = typeof keepLabels === 'undefined' ? [] : keepLabels.filter(label => typeof label === 'string');
    await task.finish({keep});
    return report({finished:true});
  }
  if (entry && mode !== 'resume') return report({error:'USER_CONTROL'});
  if (mode === 'resume' && (!entry || !expectedSpace)) return report({error:'SPACE_CHANGED'});
  if (entry?.ownership === 'user') return report({error:'USER_CONTROL'});
  const task = !entry ? await createTaskSpace(spaceName)
    : entry.ownership === 'agentDelegatedToUser' ? await takeOverTaskSpace(spaceName)
    : await useTaskSpace(spaceName);
  if (expectedSpace && String(task.spaceId) !== String(expectedSpace)) return report({error:'SPACE_CHANGED'});
  const results = {};
  const pages = {};
  const tabs = entry ? await task.tabs() : [];
  for (const [platform, home] of Object.entries(targets)) {
    const label = pageLabels[platform];
    if (entry && !tabs.some(t => t.label === label)) {
      results[platform] = {status:'PAGE_MISSING'};
      continue;
    }
    const page = entry ? task.page(label) : Object.keys(pages).length ? await task.newPage() : task.page('p1');
    pages[platform] = page.label;
    try {
      if (!entry) {
        try {
          await page.goto(home, {timeout:30000});
        } catch (error) {
          // A slow secondary resource can time out after the dashboard has rendered.
          // Accept only actual evidence on the expected origin, never a timeout alone.
          if (!/timeout|timed out/i.test(String(error)) ||
              new URL(await page.url()).origin !== new URL(home).origin) throw error;
        }
      }
      const url = await page.url();
      let evidence = {};
      if (new URL(url).origin === new URL(home).origin) {
        // Login/OTP inputs are never read. Wait only for dashboard or login evidence.
        await page.waitForFunction(observeAccount, {platform, waiting:true}, {timeout:6000}).catch(()=>{});
        evidence = await page.evaluate(observeAccount, {platform});
      }
      results[platform] = classifyAccount(platform, await page.url(), evidence, home);
    } catch (error) {
      if (/user.control|taken control|EGO_USER_CONTROL|delegated/i.test(String(error))) {
        return report({error:'USER_CONTROL'});
      }
      results[platform] = {status:'PAGE_UNAVAILABLE'};
    }
  }
  // After manual review, keep unfinished tabs for the user without blocking
  // a successful platform's local binding on another site's verification.
  const handoff = mode === 'login' && Object.values(results).some(item => item.status !== 'SIGNED_IN');
  if (handoff) await task.handOff();
  report({space:task.spaceId, pages, results, handoff});
}
await accountSession();
