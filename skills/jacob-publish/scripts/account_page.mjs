// Runs inside Ego Lite. Only inspect the visible dashboard, never credentials or storage.
function observeAccount(input) {
  const {platform, waiting} = input;
  const roots = [document];
  for (const root of roots) {
    for (const node of root.querySelectorAll('*')) {
      if (node.shadowRoot) roots.push(node.shadowRoot);
    }
  }
  function visible(node) {
    const box = node.getBoundingClientRect();
    const style = getComputedStyle(node);
    return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && style.display !== 'none';
  }
  function first(selector) {
    for (const root of roots) {
      const node = [...root.querySelectorAll(selector)].find(visible);
      if (node) return node;
    }
  }
  const text = roots.map(r => (r.body || r.host)?.innerText || '').join('\n');
  const labels = text.split(/\n+/).map(s => s.trim()).filter(Boolean);
  const challenge = /请完成安全验证|请进行安全验证|请完成下列验证|操作过于频繁|请拖动滑块|人机验证|异常登录|verify you are human|verify it.s you|confirm your identity/i.test(text)
    || !!first('iframe[src*="captcha"], [id*="captcha"] canvas, #captcha_container');
  const login = (platform === 'wechat_channels' && (labels.includes('登录视频号助手') ||
    !!first('iframe[src^="https://open.weixin.qq.com/connect/qrconnect"]')))
    || !!first('input[type=password],input[autocomplete=one-time-code],input[autocomplete=username]')
    || labels.some(t => /^(登录|立即登录|扫码登录|登录账号|请登录|请先登录|Log in|Sign in|登录或注册|验证码登录|手机号登录|请使用微信扫码登录|微信扫码登录|使用抖音扫码登录)$/i.test(t))
    || /扫码(登录|登陆)|扫码后在手机上确认|登录后方可|Sign in to X|使用您的 Google 账号/.test(text);
  let identity = '';
  let dashboard = false;
  const clean = value => String(value || '').trim().replace(/\s+/g, ' ');
  const nickname = selector => {
    const node = first(selector);
    const name = clean(node?.innerText || node?.getAttribute('title'));
    return name && name.length <= 50 && !/^(首页|创作者中心|登录|退出登录|个人中心|创作中心|创作服务平台|账号管理)$/.test(name)
      && !/https?:|@.*\.|\d{11}/.test(name) ? 'name:' + name : '';
  };
  switch (platform) {
    case 'douyin': {
      dashboard = /作品管理|内容管理/.test(text) && /发布视频|发布作品|数据中心|粉丝管理|粉丝总数/.test(text);
      const id = text.match(/抖音号\s*[:：]\s*([a-zA-Z0-9._-]{2,48})/);
      identity = id ? 'id:' + id[1] : nickname('[class*="user-name"], [class*="userName"], [class*="nickname"], [class*="account-name"]');
      break;
    }
    case 'wechat_channels': {
      // The logged-in home uses “视频号 · 助手” and a dedicated account card.
      // Prefer its stable ID over nicknames, activity text or help links.
      const card = first('.finder-info-container');
      const ownId = first('.finder-info-container .finder-uniq-id');
      const ownName = first('.finder-info-container .finder-nickname');
      const id = (card?.innerText || text).match(/视频号\s*ID\s*[:：]\s*([A-Za-z0-9_@.-]{3,64})/i);
      const field = clean(ownId?.innerText).replace(/^视频号\s*ID\s*[:：]\s*/i, '');
      const stable = /^[A-Za-z0-9_@.-]{3,64}$/.test(field) ? field : id?.[1];
      dashboard = !!(card && ownName && stable) ||
        (/内容管理|视频管理|作品管理|视频号\s*·?\s*助手/.test(text) && /发表视频|发表动态|数据中心|关注者|粉丝管理|视频数据/.test(text));
      identity = stable ? 'id:' + stable : nickname('.finder-nickname, .account-name, .user-name, .nickname, [class*="finder-name"], [class*="accountName"], [class*="userName"], [class*="nick-name"]');
      break;
    }
    case 'bilibili': {
      // The redesigned creator homepage hides the UID. Use the account center's own space link.
      dashboard = (!!first('.home-top-msg-name') && /个人空间|修改资料/.test(text)) ||
        (/稿件管理|内容管理/.test(text) && /投稿|创作首页/.test(text) && /数据中心|粉丝管理|创作中心/.test(text));
      const profile = first('.home-top-level a[href*="space.bilibili.com/"], a.header-entry-mini[href*="space.bilibili.com/"]') || first('header a[href*="space.bilibili.com/"], [class*="user"] a[href*="space.bilibili.com/"], a[class*="avatar"][href*="space.bilibili.com/"]');
      const uid = profile?.href?.match(/^https:\/\/space\.bilibili\.com\/(\d+)(?:[/?#]|$)/);
      identity = uid ? 'uid:' + uid[1] : nickname('.home-top-msg-name, .user-name, .user-info .name, [class*="nickname"], [class*="userName"]');
      break;
    }
    case 'youtube': {
      const id = location.pathname.match(/^\/channel\/(UC[\w-]{20,30})(?:\/|$)/);
      dashboard = !!id && (!!first('ytcp-navigation-drawer, ytcp-dashboard, ytcp-entity-page, ytcp-app-header') ||
        /频道信息中心|频道内容|频道数据分析|Channel dashboard|Channel content|Channel analytics/i.test(text));
      identity = id ? 'channel:' + id[1] : '';
      break;
    }
    case 'x': {
      const profile = first('a[data-testid="AppTabBar_Profile_Link"], nav a[aria-label="Profile"], nav a[aria-label="个人资料"]');
      const handle = profile?.getAttribute('href')?.match(/^\/([\w]{1,15})\/?$/);
      const menu = first('[data-testid="SideNav_AccountSwitcher_Button"], button[aria-label="Account menu"], button[aria-label="账号菜单"]');
      const menuHandle = menu?.innerText?.match(/@([a-zA-Z0-9_]{1,15})\b/);
      dashboard = !!menu && !!profile && (!menuHandle || menuHandle[1].toLowerCase() === handle?.[1]?.toLowerCase());
      identity = handle ? '@' + handle[1].toLowerCase() : '';
      break;
    }
  }
  if (waiting) return challenge || login || (dashboard && !!identity);
  return {challenge, login, dashboard, identity: dashboard ? identity : ''};
}

function classifyAccount(platform, url, evidence, home) {
  const current = new URL(url);
  if (evidence.challenge || /\/challenge(?:\/|$)|\/account\/access|\/captcha/.test(current.pathname))
    return {status:'VERIFY_REQUIRED'};
  if (['accounts.google.com','passport.bilibili.com','open.weixin.qq.com'].includes(current.hostname) ||
      /\/(?:i\/flow\/login|login|signin)(?:\/|$)/i.test(current.pathname)) return {status:'LOGIN_REQUIRED'};
  if (current.origin !== new URL(home).origin) return {status:'UNKNOWN_ORIGIN'};
  if (evidence.login) return {status:'LOGIN_REQUIRED'};
  if (!evidence.dashboard) return {status:'UNKNOWN'};
  if (!evidence.identity) return {status:'IDENTITY_UNKNOWN'};
  return {status:'SIGNED_IN', identity:evidence.identity};
}
