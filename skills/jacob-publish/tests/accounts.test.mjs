import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
const load = file => fs.readFileSync(new URL('../scripts/'+file+'.mjs', import.meta.url),'utf8');
const src = load('account_page');
const session = load('account_session');
const home = 'https://studio.youtube.com/';
const context = vm.createContext({URL});
vm.runInContext(src, context);
test('no domain, login or verification shortcut to a match', () => {
  const classify = (url, data) => context.classifyAccount('youtube', url, data, home).status;
  const evidence = {identity:'channel:example',dashboard:true};
  assert.equal(classify('https://studio.youtube.com.other.invalid/', evidence),'UNKNOWN_ORIGIN');
  assert.equal(classify('https://accounts.google.com/signin',evidence),'LOGIN_REQUIRED');
  assert.equal(classify(home,{...evidence,challenge:true}),'VERIFY_REQUIRED');
  assert.equal(classify(home,{...evidence,login:true}),'LOGIN_REQUIRED');
  assert.equal(classify(home,{}),'UNKNOWN');
  assert.equal(classify(home,{dashboard:true}),'IDENTITY_UNKNOWN');
  assert.equal(classify(home,evidence),'SIGNED_IN');
});
test('five visible dashboard fixtures and no credential reads', () => {
  for (const [platform,text,expected] of [
    ['douyin','作品管理 数据中心 抖音号：jacob123','id:jacob123'],
    ['wechat_channels','视频号助手 发表视频 视频号ID: abc123','id:abc123'],
    ['bilibili','稿件管理 投稿 数据中心','uid:7890'],
    ['youtube','频道信息中心','channel:UC'+'b'.repeat(22)],
    ['x','Home','@tester'],
  ]) {
    const link = {getBoundingClientRect:()=>({width:12,height:10}),
      href:'https://space.bilibili.com/7890', getAttribute:()=>'/tester'};
    const document = {body:{innerText:text},querySelectorAll:sel=>
      (sel.includes('space.bilibili') || sel.includes('data-testid'))?[link]:[]};
    const c=vm.createContext({URL,document,getComputedStyle:()=>({}), location:{pathname:'/channel/UC'+'b'.repeat(22)}});
    vm.runInContext(src,c);
    assert.equal(c.observeAccount({platform}).identity,expected);
  }
});
test('login handoff navigates only to provided dashboard URLs', async () => {
  const visited=[], reports=[];
  const page = label=>({label, goto:async url=>visited.push(url),url:async()=>home,
    evaluate:async()=>({login:true}),waitForFunction:async()=>true});
  const ctx=vm.createContext({URL,console:{log:x=>reports.push(JSON.parse(x.slice('JACOB_ACCOUNTS:'.length)))},
    mode:'login', targets:{youtube:home},spaceName:'test',expectedSpace:null,pageLabels:{},
    listTaskSpaces:async()=>[], createTaskSpace:async()=>({spaceId:1,page, handOff:async()=>visited.push('handoff')})});
  await vm.runInContext(src+'\n(async()=>{'+session+'})()',ctx);
  assert.deepEqual(visited,[home,'handoff']);
  assert.equal(reports[0].results.youtube.status,'LOGIN_REQUIRED');
});

test('finishing an already opened login session accepts both handoff formats', async () => {
  for (const options of [{}, {keepLabels:['p2']}]) {
    let kept;
    const ctx = vm.createContext({console:{log:()=>{}}, mode:'finish', spaceName:'test', expectedSpace:3,
      listTaskSpaces:async()=>[{name:'test',id:3,ownership:'agent'}],
      useTaskSpace:async()=>({finish:async ({keep})=>{kept=Array.from(keep);}}), ...options});
    await vm.runInContext('(async()=>{'+session+'})()',ctx);
    assert.deepEqual(kept,options.keepLabels || []);
  }
});

test('public WeChat login page with marketing copy is never a dashboard', () => {
  const document={body:{innerText:'视频号助手\n登录视频号助手\n内容管理\n发表视频\n粉丝管理'},querySelectorAll:()=>[]};
  const ctx=vm.createContext({URL,document});
  vm.runInContext(src,ctx);
  const url='https://channels.weixin.qq.com/platform';
  const evidence=ctx.observeAccount({platform:'wechat_channels'});
  assert.equal(ctx.classifyAccount('wechat_channels',url,evidence,url).status,'LOGIN_REQUIRED');
});

test('modern Bilibili account and X menu, including account switching', () => {
  const node = {getBoundingClientRect:()=>({width:20,height:20}),getAttribute:()=>'/demouser',
    href:'https://space.bilibili.com/4321/',innerText:'Demo\n@demouser'};
  const document={body:{innerText:'个人空间 修改资料'},querySelectorAll:selector=>
    /home-top-msg-name|home-top-level|nav a\[aria-label="Profile"|Account menu/.test(selector)?[node]:[]};
  const ctx=vm.createContext({URL,document,getComputedStyle:()=>({})});
  vm.runInContext(src,ctx);
  assert.equal(ctx.observeAccount({platform:'bilibili'}).identity,'uid:4321');
  assert.equal(ctx.observeAccount({platform:'x'}).identity,'@demouser');
  node.innerText='Other\n@other';
  assert.equal(ctx.observeAccount({platform:'x'}).identity,'');
});

test('WeChat account card takes priority over unrelated IDs and handles a split label', () => {
  const data = {
    '.finder-info-container': '测试账号\n申请认证\n视频号ID:\nsphExample001\n关注者1',
    '.finder-info-container .finder-nickname': '测试账号',
    '.finder-info-container .finder-uniq-id': 'sphExample001',
  };
  const document = {body:{innerText:'视频号 · 助手\n视频号ID: sphOther123\n关注者1'},
    querySelectorAll:selector=>data[selector] ? [{innerText:data[selector],
      getBoundingClientRect:()=>({width:100,height:30})}] : []};
  const ctx=vm.createContext({URL,document,getComputedStyle:()=>({})});
  vm.runInContext(src,ctx);
  const result = ctx.observeAccount({platform:'wechat_channels'});
  assert.equal(result.identity,'id:sphExample001');
  assert.equal(result.dashboard,true);
  delete data['.finder-info-container .finder-uniq-id'];
  assert.equal(ctx.observeAccount({platform:'wechat_channels'}).identity,'id:sphExample001');
});

test('slow YouTube navigation needs both channel evidence and expected origin', async () => {
  for (const [url,evidence,status] of [
    [home+'channel/UC'+'a'.repeat(22), {dashboard:true,identity:'channel:fixture'},'SIGNED_IN'],
    [home, {},'UNKNOWN'], ['https://other.invalid', {dashboard:true,identity:'other'},'PAGE_UNAVAILABLE'],
  ]) {
    const reports=[];
    const page={label:'p1',goto:async()=>{throw new Error('navigation timed out')},
      url:async()=>url, waitForFunction:async()=>true,evaluate:async()=>evidence};
    const ctx=vm.createContext({URL, console:{log:s=>reports.push(JSON.parse(s.slice('JACOB_ACCOUNTS:'.length)))},
      mode:'check',targets:{youtube:home},spaceName:'test',expectedSpace:null,pageLabels:{},
      listTaskSpaces:async()=>[],createTaskSpace:async()=>({spaceId:1,page:()=>page})});
    await vm.runInContext(src+'\n(async()=>{'+session+'})()',ctx);
    assert.equal(reports[0].results.youtube.status,status);
  }
});
