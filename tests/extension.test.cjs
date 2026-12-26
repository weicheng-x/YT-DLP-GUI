"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = readFileSync(path.join(__dirname,"../extension/background.js"),"utf8");
const setup = "file:///C:/Temp/yt-dlp-gui-pair-ab4_13/connect-firefox.html#v2.45100."+"a".repeat(43);
const page = "https://player.example.org/show";
const media = "https://media.example.org/master.m3u8?token=private";
const settle = () => new Promise(resolve => setImmediate(resolve));

function event() {
  const listeners = new Map();
  return {
    listeners,
    addListener(fn, filter) { listeners.set(fn, filter); },
    removeListener(fn) { listeners.delete(fn); },
    async fire(...args) {
      for (const fn of [...listeners.keys()]) await fn(...args);
      await settle();
    },
  };
}

function fixture() {
  const tab = { id: 4, incognito: true, url: setup, title: "Sample" };
  let allowed = true;
  const sent = [];
  const closed = [];
  const timers = new Map();
  let next = 0, reply = { action: "listen" };
  const tabs = {
    onUpdated: event(), onRemoved: event(),
    async get(id) { assert.equal(id,tab.id); return {...tab}; },
    async update(id, options) {
      assert.equal(id,tab.id);
      tab.url=options.url;
      await tabs.onUpdated.fire(tab.id, { url:tab.url }, {...tab});
    },
    async remove(id) { closed.push(id); },
  };
  const headers=event();
  const browser={
    tabs, webRequest: {onHeadersReceived:headers},
    extension:{ isAllowedIncognitoAccess:async()=>allowed },
    runtime:{id:"test",onMessage:event()},
  };
  const fetch = async (url, init) => {
    const body=JSON.parse(init.body);
    sent.push({ url, init, body });
    return { ok: true, json:async()=> body.action==="connect"
      ? { key:"b".repeat(43), page, protocol:2 } : reply };
  };
  const context=vm.createContext({
    browser, URL, AbortController, fetch,
    setTimeout(fn,ms) { timers.set(++next,{fn,ms}); return next; },
    clearTimeout(id) { timers.delete(id); },
  });
  vm.runInContext(source,context);
  return {
    tab, tabs, headers, sent, closed, timers,
    deny:()=>{allowed=false;},
    async start(){ await tabs.onUpdated.fire(tab.id,{url:tab.url},{...tab}); },
    async submit(fields={}) {
      await headers.fire({url:media,statusCode:200,method:"GET",tabId:tab.id,incognito:true,
        responseHeaders:[{name:"Content-Type",value:"application/vnd.apple.mpegurl"},{name:"Set-Cookie",value:"unwanted"}],...fields});
    },
    async poll(action,number=0) {
      reply={action,number};
      const [id,timer]=[...timers.entries()].find(([,t])=>t.ms===500);
      timers.delete(id);
      await timer.fn();
      await settle();
    },
  };
}

test("idle extension has no request listener, traffic or close behavior",async()=>{
  const f=fixture();
  assert.equal(f.headers.listeners.size,0);
  f.tab.url="https://player.example.org/";
  await f.start();
  f.tab.url="http://127.0.0.1:45100/#v2.45100."+"a".repeat(43);
  await f.start();
  await f.submit();
  assert.equal(f.sent.length,0);
  assert.deepEqual(f.closed,[]);
});

test("permission denial does not arm a tab",async()=>{
  const f=fixture();
  f.deny();
  await f.start();
  assert.equal(f.sent[0].body.private,false);
  assert.equal(f.headers.listeners.size,0);
  assert.equal(f.tab.url,setup);
});

test("only successful responses in the paired tab produce sanitized previews",async()=>{
  const f=fixture();
  await f.start();
  assert.equal(f.tab.url,page);
  assert.equal(f.headers.listeners.size,1);
  const [filter]=f.headers.listeners.values();
  assert.equal(filter.tabId,4);
  assert.equal(filter.incognito,true);
  await f.submit({tabId:9});
  await f.submit({incognito:false});
  await f.submit({statusCode:403});
  await f.submit({method:"HEAD"});
  await f.submit({url:"https://cdn.example.org/chunk.ts"});
  await f.submit({responseHeaders:[{name:"content-type",value:"text/html"}]});
  assert.equal(f.sent.length,2);
  await f.submit();
  await f.submit();
  const previews=f.sent.filter(s=>s.body.action==="offer");
  assert.equal(previews.length,1);
  assert.equal(previews[0].body.host,"media.example.org");
  assert.equal(previews[0].body.hint,"master");
  assert.ok(!JSON.stringify(previews).includes("token="));
  assert.equal(f.closed.length,0);
  await f.poll("choose");
  const delivery=f.sent.find(s=>s.body.action==="deliver");
  assert.equal(delivery.body.url,media);
  assert.equal(f.headers.listeners.size,0);
  assert.equal(f.closed.length,0);
  await f.poll("wait");
  assert.equal(f.closed.length,0);
  await f.poll("close");
  assert.deepEqual(f.closed,[4]);
  assert.ok(!JSON.stringify(f.sent).includes("unwanted"));
  for(const [n,s] of f.sent.entries()) {
    assert.equal(s.url,"http://127.0.0.1:45100/v2");
    assert.equal(s.init.headers["X-YTDLP-Session"],(n?"b":"a").repeat(43));
    assert.equal(s.init.credentials,"omit");
    assert.equal(s.init.redirect,"error");
  }
  assert.equal(f.timers.size,0);
});

test("MP4 ranges use the full size and a tiny preview is ignored",async()=>{
  const f=fixture();
  await f.start();
  const headers=[{name:"content-type",value:"video/mp4"},{name:"content-length",value:"500"}];
  const url="https://media.example.org/movie.mp4";
  await f.submit({url,responseHeaders:headers});
  await f.submit({url,statusCode:206,responseHeaders:headers.concat({name:"content-range",value:"bytes 0-499/5000000"})});
  await f.submit();
  const offers=f.sent.filter(s=>s.body.action==="offer");
  assert.equal(offers.length,2);
  assert.equal(offers[0].body.size,5000000);
  await f.poll("choose",1);
  assert.equal(f.sent.at(-1).body.url,media);
  await f.poll("stop");
  assert.deepEqual(f.closed,[]);
});

test("navigation or tab closure disarms and never closes another page",async()=>{
  for(const kind of ["navigate","close","race"]) {
    const f=fixture();
    await f.start();
    await f.submit();
    await f.poll("choose");
    f.tab.url="https://another.example.org/";
    if(kind==="race") await f.poll("close");
    if(kind==="navigate") await f.tabs.onUpdated.fire(4,{url:f.tab.url},{...f.tab});
    if(kind==="close") await f.tabs.onRemoved.fire(4);
    assert.equal(f.headers.listeners.size,0);
    assert.deepEqual(f.closed,[]);
    assert.equal(f.timers.size,0);
  }
});
