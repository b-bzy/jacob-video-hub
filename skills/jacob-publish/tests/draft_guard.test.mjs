import assert from "node:assert/strict";
import test from "node:test";
import vm from "node:vm";
import fs from "node:fs";
import { PLATFORMS, requiredGates, evaluateObservation, classifyVerdict } from "../vendor/oil/v2/lib/model.mjs";

const api = fs.readFileSync(new URL("../vendor/oil/v2/ego/page-api.mjs", import.meta.url), "utf8");
const core = fs.readFileSync(new URL("../vendor/oil/v2/ego/core.mjs", import.meta.url), "utf8");
const dispatch = fs.readFileSync(new URL("../vendor/oil/v2/platforms/dispatch.mjs", import.meta.url), "utf8");
test("no RedNote route, foreign Bilibili draft stays untouched", () => {
  assert.deepEqual(PLATFORMS, ["douyin","bilibili","wechat_channels","youtube"]);
  assert.doesNotMatch(core, /xiaohongshu|releaseForConfirmedPublish/);
  assert.equal(classifyVerdict({platform:"bilibili", blocker:{code:"FOREIGN_DRAFT"}}), "blocked_foreign_draft");
});

for (const platform of PLATFORMS) {
  test(platform + " checks, guard and handoff", async () => {
    const adapter = fs.readFileSync(new URL("../vendor/oil/v2/platforms/" + platform.replace("_","-") + ".mjs", import.meta.url), "utf8");
    // Same fragments as the Ego runner, compiled without using a real account.
    new Function("return (async () => {" + api + core + adapter + dispatch + "})()");
    const listeners = {};
    let handoff;
    class Element {
      style = {};
      matches() { return true; }
      addEventListener(_, cb) { this.onClick = cb; }
      getAttribute() { return null; }
      remove() { handoff = null; }
    }
    const document = {
      addEventListener: (key, cb) => listeners[key] = cb,
      createElement: () => new Element(),
      getElementById: () => handoff,
      documentElement: {appendChild: b => { b.isConnected = true; handoff = b; }},
    };
    const context = vm.createContext({document, Element, platform, phase:"verify",
      jacobTask:{handOff:async()=>{}}, requiredGateNames:requiredGates(platform), window:{confirm:()=>true}, taskName:"test",
      cliLog:()=>{}, js: code => vm.runInContext(code,context)});
    vm.runInContext(core,context);
    await context.armFinalPublishGuard();
    const gates = Object.fromEntries(requiredGates(platform).map(k => [k, {ok:true}]));
    await context.emitObservation({gates:{...gates, video:{ok:false}}});
    assert.ok(handoff, "manual takeover available before validation");
    const result = await context.emitObservation({gates});
    assert.equal(evaluateObservation(result).ready,true);
    const event = {preventDefault(){this.prevented=true}, stopImmediatePropagation(){}};
    handoff.onClick({...event, isTrusted:false});
    assert.ok((await context.inspectFinalPublishGuard()).armed);
    const target = new Element();
    target.innerText = {youtube:"Save", douyin:"发布", wechat_channels:"发表", bilibili:"立即投稿"}[platform];
    for (const trusted of [false,true]) {
      const click = {...event, target, type:"click", isTrusted:trusted};
      listeners.click(click);
      assert.ok(click.prevented);
    }
    const submit = {...event, type:"submit", submitter:target};
    listeners.submit(submit);
    assert.ok(submit.prevented);
    assert.equal(evaluateObservation(await context.emitObservation({gates})).ready,false);
    assert.ok(handoff, "prior attempts cannot trap a human");
    const old = handoff;
    await context.armFinalPublishGuard();
    assert.equal(handoff,old);
    context.window.confirm=()=>false;
    handoff.onClick({...event,isTrusted:true});
    assert.ok((await context.inspectFinalPublishGuard()).armed);
    context.window.confirm=()=>true;
    handoff.onClick({...event,isTrusted:true});
    assert.equal((await context.inspectFinalPublishGuard()).armed,false);
    assert.ok(!handoff);
    assert.equal((await context.armFinalPublishGuard()).manual,true);
    const manualClick = {...event, target, type:"click", isTrusted:true};
    listeners.click(manualClick);
    assert.equal(manualClick.prevented,undefined);
    assert.equal((await context.emitObservation({gates})).blocker.code,"USER_CONTROL");
  });
}

test("Ego Page bridge pins p1, checks the site and respects control", async () => {
  const actions = [];
  const page = {
    url: async () => "https://creator.douyin.com/creator-micro/content/upload",
    goto: async url => actions.push(url), evaluate: async () => ({w:1280,h:800}),
    setInputFiles: async (selector, files) => actions.push([selector, files]),
    click: async target => actions.push(target),
  };
  const task = {name:"jacob", spaceId:11, page:label=>{assert.equal(label,"p1");return page}};
  const context = vm.createContext({
    platform:"douyin", taskName:"jacob", taskSpaceRef:"", profileId:"",
    listTaskSpaces:async()=>[], createTaskSpace:async()=>task, useTaskSpace:async()=>task,
    setTimeout: cb=>cb(), URL, console,
  });
  vm.runInContext(api + core, context);
  await context.selectTaskSpace();
  assert.equal((await context.selectPlatformTab()).ok, true);
  await vm.runInContext('uploadFile("input", "/tmp/test.mp4")',context);
  await vm.runInContext('click("loc=role:button")',context);
  assert.deepEqual(JSON.parse(JSON.stringify(actions)),[await page.url(),["input",["/tmp/test.mp4"]],"role:button"]);
  context.taskSpaceRef="11";
  await assert.rejects(context.selectTaskSpace(), /changed/);
  context.listTaskSpaces=async()=>[{name:"jacob",id:11,ownership:"agentDelegatedToUser"}];
  await assert.rejects(context.selectTaskSpace(), /User has taken control/);
  context.listTaskSpaces=async()=>[{name:"jacob",id:11,ownership:"agent"}];
  await context.selectTaskSpace();
  page.url = async () => "https://other.invalid";
  assert.equal((await context.selectPlatformTab()).blocker.code, "AUTH_REQUIRED");
});

test('old blocked attempts stay auditable but an explicitly resumed page can be verified', async () => {
  let handoff;
  class Element {
    style = {};
    addEventListener(_, cb) { this.onClick = cb; }
    remove() { handoff = null; }
  }
  const old = {version:1, armed:true, blockedAttempts:[{type:'click',label:'发布'}]};
  const document = {createElement:()=>new Element(),getElementById:()=>handoff,
    documentElement:{appendChild:el=>{el.isConnected=true;handoff=el}}};
  const ctx = vm.createContext({window:{__VIDEO_PUBLISHER_FINAL_GUARD__:old,confirm:()=>true},document,
    platform:'douyin',phase:'inspect',jacobResume:true,jacobInspectOnly:false,taskSpaceRef:'12',
    requiredGateNames:requiredGates('douyin'),taskName:'test',cliLog:()=>{},js:src=>vm.runInContext(src,ctx)});
  vm.runInContext(core,ctx);
  await ctx.armFinalPublishGuard();
  const gates=Object.fromEntries(requiredGates('douyin').map(k=>[k,{ok:true}]));
  const result=await ctx.emitObservation({gates});
  assert.equal(result.gates.safety.evidence.previousAttempts,1);
  assert.equal(evaluateObservation(result).ready,true);
  assert.equal(old.blockedAttempts.length,1);
  ctx.phase='mutate';
  old.blockedAttempts.push({type:'click',label:'发布'});
  await ctx.armFinalPublishGuard();
  assert.equal(evaluateObservation(await ctx.emitObservation({gates})).ready,false);
  handoff.onClick({isTrusted:true,preventDefault(){},stopImmediatePropagation(){}});
  assert.equal(old.armed,false);
  assert.equal(old.takenOver,true);
});

test('manual takeover stops subsequent text, file, mouse and CDP requests', async () => {
  let writes = 0;
  const write = async () => writes++;
  const ctx=vm.createContext({console,page:{evaluate:async()=> 'manual',click:write,keyboard:{press:write,paste:write},
    setInputFiles:write,cdp:write,mouse:{click:write}}});
  vm.runInContext(api+core+'\njacobPage=page;protectionRequired=true;',ctx);
  for(const action of ['pressKey("Enter")','pasteText("sample")','uploadFile("input","file")','click([1,2])','cdp("Test",{})','js("document.body.click()")']) {
    await assert.rejects(vm.runInContext(action,ctx),/taken control/);
  }
  assert.equal(writes,0);
});

test('topic timeouts reconcile exact visible input without blindly duplicating', async () => {
  const d=fs.readFileSync(new URL('../vendor/oil/v2/platforms/douyin.mjs',import.meta.url),'utf8');
  for(const [initial,after,count,success] of [['#','#Test',1,true],['','#Test',1,true],['#Test','#Test',0,true],['#','#',1,false],['#different','#different',0,false]]) {
    let pasted=[], reads=0;
    const ctx=vm.createContext({pkg:{platformTitle:{douyin:'test'}},js:async()=>true,wait:async()=>{},
      pasteText:async text=>{pasted.push(text);throw new Error('Input timed out')}});
    vm.runInContext(d,ctx);
    ctx.inspectDouyinTrailingPlainText=async()=>({ok:true,trimmed:reads++===0?initial:after,entities:[]});
    const result=await ctx.typeDouyinTopic('Test').catch(e=>({ok:false,error:e.message}));
    assert.equal(result.ok,success);
    assert.equal(pasted.length,count);
    if(count)assert.deepEqual(pasted,[initial?'Test':'#Test']);
    if(initial==='#' && after==='#')assert.match(result.error,/timeout/);
  }
});

test('cover completion uses the correct visible dialog, never the first or the publish button', () => {
  const src=fs.readFileSync(new URL('../vendor/oil/v2/platforms/douyin.mjs',import.meta.url),'utf8');
  const node=(innerText,children=[])=>({innerText,disabled:false,getAttribute:()=>null,
    querySelectorAll:s=>s.includes('step-active')?[]:children,getBoundingClientRect:()=>({width:96,height:35})});
  const final=node('发布'),done=node('完成'), editor=node('设置横封面\n上传封面',[final,done]);
  let items=[node('其他窗口',[node('完成')]),editor];
  const ctx=vm.createContext({document:{querySelectorAll:()=>items},getComputedStyle:()=>({}),
    pkg:{platformTitle:{douyin:'example'}}});
  vm.runInContext(src,ctx);
  assert.equal(ctx.douyinCoverControl('portrait'),null);
  assert.equal(ctx.douyinCoverControl('landscape',true).label,'完成');
  assert.equal(final.id,undefined);
  assert.equal(done.id,'vp2-douyin-cover-complete-landscape');
  done.disabled=true;
  assert.equal(ctx.douyinCoverControl('landscape'),null);
  done.disabled=false;items.push(editor);
  assert.equal(ctx.douyinCoverControl('landscape'),null);
});

test('a pending topic timeout is reconciled once and Enter requires the same field', async () => {
  for(const value of ['Target', 'Changed', 'Blur', 'Committed', 'Timeout']) {
    const typed=[], keys=[];
    const ctx=vm.createContext({console,setTimeout:fn=>fn(),page:{
      evaluate:async()=>({focused:!typed.length || value!=='Blur',value:!typed.length?'':(value==='Timeout'?'':value)}),
      keyboard:{paste:async v=>{typed.push(v);if(['Target','Timeout'].includes(value))throw Error('CDP request timed out')},
        press:async k=>keys.push(k)}
    }});
    vm.runInContext(api+'\njacobPage=page;',ctx);
    const result=await ctx.enterTag('input','Target',async()=>value==='Committed'&&!!typed.length)
      .catch(err=>({ok:false,error:err.message}));
    assert.equal(result.ok,['Committed','Target'].includes(value));
    assert.deepEqual(typed,['Target']);
    assert.deepEqual(keys,value==='Target'?['Enter']:[]);
    if(value==='Timeout')assert.match(result.error,/timeout/);
  }
});

test('interrupted job refuses video injection by either upload primitive', async () => {
  const ctx=vm.createContext({console,jacobResume:true,videoPath:'approved.mp4',page:{
    setInputFiles:async()=>assert.fail('duplicate upload'),cdp:async()=>assert.fail('duplicate upload')
  }});
  vm.runInContext(api+'\njacobPage=page;',ctx);
  await assert.rejects(vm.runInContext('uploadFile("input",videoPath)',ctx),/another video/);
  await assert.rejects(vm.runInContext('cdp("DOM.setFileInputFiles",{files:[videoPath]})',ctx),/another video/);
});

test('YouTube dashboard detects existing cover titles, and transitional titles stay read-only', async () => {
  const code=fs.readFileSync(new URL('../vendor/oil/v2/platforms/youtube.mjs',import.meta.url),'utf8');
  const ctx=vm.createContext({pkg:{platformTitle:{youtube:'演示软件的设置教程'}}, videoPath:'本期教程_横屏B站版.mp4'});
  vm.runInContext(code,ctx);
  assert.equal(ctx.youtubeDuplicate(['本期 教程'],'其他平台标题','本期教程_横屏B站版'),true);
  assert.equal(ctx.youtubeDuplicate(['演示软件的设置教程'],'演示软件的设置教程','本期教程_横屏B站版'),true);
  assert.equal(ctx.youtubeDuplicate(['其他教程'],'演示软件的设置教程','本期教程_横屏B站版'),false);
  const probe={gates:{draftIdentity:{evidence:{title:'上传视频'}},video:{evidence:{uploading:true}}}};
  assert.equal(ctx.youtubeIdentityPending(probe,'injected',1),true);
  assert.equal(ctx.youtubeIdentityPending(probe,'injected',16),false);
  assert.equal(ctx.youtubeIdentityPending(probe,'resume_existing',1),false);
  probe.gates.draftIdentity.evidence.selectedVideoName='another.mp4';
  assert.equal(ctx.youtubeIdentityPending(probe,'injected',1),false);
  ctx.inspectYoutube=async()=>({blocker:{code:'POSSIBLE_DUPLICATE'}});
  ctx.openYoutubeUploadDialog=async()=>assert.fail('must not open uploader');
  const result=await ctx.startYoutubeUpload();
  assert.equal(result.blocker.code,'POSSIBLE_DUPLICATE');
});
