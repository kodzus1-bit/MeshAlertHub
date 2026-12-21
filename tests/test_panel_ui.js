/* Lightweight DOM mock: exercises the production JS state transitions, not a browser rendering. */
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const elements={},timers=[];
const html=fs.readFileSync(path.join(__dirname,"../panel.html"),"utf8");
const navLinks=[...html.matchAll(/<a\s+href="([^"]*)"\s+data-page="([^"]*)"(?:\s+data-title="([^"]*)")?>(.*?)<\/a>/g)].map(([,href,page,title,label])=>({
 href,dataset:{page,title},textContent:label.replace(/<[^>]*>/g,""),attrs:{},listeners:{},
 setAttribute(k,v){this.attrs[k]=v},removeAttribute(k){delete this.attrs[k]},addEventListener(k,fn){this.listeners[k]=fn}
}));
const pageViews=[...html.matchAll(/data-view="([^"]+)"/g)].map(([,view])=>({dataset:{view},hidden:true}));
assert.deepEqual(navLinks.map(n=>n.dataset.page).sort(),pageViews.map(v=>v.dataset.view).sort());
const windowListeners={};
const mockLocation={href:"http://10.0.0.17:8080/ustawienia",pathname:"/ustawienia",reload:()=>reloads++,assign:url=>{navigated=url}};
const mockHistory={pushState(state,title,target){mockLocation.pathname=target}};

function element(id){
 if(!elements[id])elements[id]={hidden:true,dataset:{},value:0,textContent:"",disabled:false,querySelector:()=>element(id+"-button"),querySelectorAll:()=>[],removeAttribute(k){delete this[k]}};
 return elements[id];
}
let reloads=0,navigated=null,response=null,posted=null;
const node=()=>({children:[],textContent:"",append(...items){this.children.push(...items)}});
let sourceStatus=null;
const ctx=vm.createContext({
 document:{getElementById:element,querySelectorAll:selector=>selector==="[data-page]"?navLinks:selector==="[data-view]"?pageViews:[],createElement:node},
 window:{confirm:()=>true,addEventListener:(type,fn)=>{windowListeners[type]=fn},scrollTo(){}},
 location:mockLocation,history:mockHistory,
 URL,AbortSignal,TextEncoder,console,
 setTimeout:fn=>{timers.push(fn);return timers.length},clearTimeout:()=>{},setInterval:()=>{},
 fetch:async(path,opts)=>{if(opts?.body)posted=JSON.parse(opts.body);if(path==="/api/status"&&sourceStatus)return sourceStatus;return response},
});
const code=fs.readFileSync(path.join(__dirname,"../panel.js"),"utf8").split("setPage(location.pathname);\nrefresh();")[0];
vm.runInContext(code,ctx);
const run=code=>vm.runInContext(code,ctx);
(async()=>{
 run('refresh=async()=>{}; currentPage="/kanaly"; channelReady=true; loadJournal=async()=>{};');
 const job={id:"a",kind:"channel_add",state:"oczekuje",progress:10,detail:"Oczekiwanie",done:false,ok:null};
 response={ok:true,json:async()=>job};
 await run('channelAction({kind:"add",name:"#nowy"},"Potwierdź")');
 assert.equal(element("channel-progress").value,10);
 assert.equal(element("channel-result").textContent,"Oczekiwanie");
 assert.equal(reloads,0);
 run('renderChannelJob({id:"a",kind:"channel_add",done:false,progress:75,detail:"Potwierdzanie"})');
 assert.equal(element("channel-progress").value,75);
 run('renderChannelJob({id:"a",kind:"channel_add",done:true,ok:true,state:"kanał aktywny"})');
 assert.match(element("channel-result").textContent,/przeładowanie/);
 assert.equal(reloads,0);timers.shift()();assert.equal(reloads,1);
 run('channelReload=false;channelBusy=false;channelJobId=null;renderChannelJob({id:"a",kind:"channel_add",done:true,ok:true,state:"kanał aktywny"})');
 assert.equal(timers.length,0); // viewing persisted terminal job never loops reload
 response={ok:false,json:async()=>({error:"Slot zajęty"})};
 await run('channelAction({kind:"add",name:"#nowy"},"Potwierdź")');
 assert.equal(element("channel-result").textContent,"Slot zajęty");assert.equal(element("channel-operation").dataset.state,"error");
 assert.equal(timers.length,0);
 response={ok:true,json:async()=>({port:8090,changed:true})};
 element("web-port").valueAsNumber=8090;
 await element("web-port-form").onsubmit({preventDefault(){},target:element("web-port-form")});
 assert.match(element("port-result").textContent,/10\.0\.0\.17:8090/);
 timers.shift()();assert.equal(navigated,"http://10.0.0.17:8090/ustawienia");
 const checks=[{value:"!test",checked:false},{value:"!pogoda",checked:false},{value:"!rcb",checked:false}];
 element("channel-command-list").querySelectorAll=(q)=>q==="input:checked"?checks.filter(c=>c.checked):checks;
 run('channelBusy=false;channelReload=false;editorOptions=[{key:"!test"},{key:"!pogoda"},{key:"!rcb"}];editorChannels=[{index:1,name:"#a",policy:"manual",available_commands:[{key:"!test"}]},{index:2,name:"#b",policy:"all",available_commands:[{key:"!pogoda"},{key:"!rcb"}]}]');
 run('editChannel(editorChannels[0])');
 assert.equal(element("channel-name").readOnly,true);
 assert.equal(checks[0].checked,true);
 element("command-copy").value="2";element("command-copy-apply").onclick();
 assert.deepEqual(checks.map(c=>c.checked),[false,true,true]);
 element("channel-index").valueAsNumber=1;
 response={ok:true,json:async()=>({id:"edit",kind:"channel_edit",done:true,ok:true,progress:100,state:"Zapisano"})};
 element("add-channel").onsubmit({preventDefault(){}});
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(posted.kind,"edit");assert.equal(posted.index,1);assert.deepEqual(posted.command_keys,["!pogoda","!rcb"]);
 assert.match(element("channel-result").textContent,/przeładowanie/);
 timers.shift()();
 run('resetEditor()');
 assert.equal(element("channel-name").readOnly,false);assert.ok(checks.every(c=>!c.checked));
 // Separate archive and inbox use same chat component, no duplicate IDs.
 element("archive-host").append=x=>{element("archive-host").child=x};element("inbox-host").append=x=>{element("inbox-host").child=x};
 element("message-list").replaceChildren=()=>{};
 run('loadMessages=async()=>{};setPage("/historia")');
 assert.equal(element("archive-host").child,element("chat-panel"));assert.equal(element("history-unread").checked,false);
 run('setPage("/wiadomosci")');
 assert.equal(element("inbox-host").child,element("chat-panel"));assert.equal(element("history-unread").checked,true);
 response={ok:true,json:async()=>({marked:1})};
 await run('markRead([21])');assert.deepEqual(posted,{ids:[21]});
 assert.match(element("history-read-result").textContent,/pozostają/);
 // Verify every real menu href, not a hard-coded list of known pages.
 let chartLoads=0;ctx.loadCharts=()=>{chartLoads++};
 for(const nav of navLinks){
  const route=nav.dataset.page;
  let prevented=false;
  nav.listeners.click({button:0,preventDefault(){prevented=true}});
  assert.equal(prevented,true);
  assert.equal(mockLocation.pathname,route);
  assert.equal(run("currentPage"),route);
  assert.deepEqual(pageViews.filter(v=>!v.hidden).map(v=>v.dataset.view),[route]);
  assert.equal(nav.attrs["aria-current"],"page");
  assert.equal(element("page-title").textContent,nav.dataset.title||nav.textContent.trim());
 }
 for(const route of ["/odtwarzacz","/mapa","/telemetria"]){
  mockLocation.pathname=route;
  windowListeners.popstate();
  assert.equal(run("currentPage"),route);
  assert.deepEqual(pageViews.filter(v=>!v.hidden).map(v=>v.dataset.view),[route]);
 }
 assert.ok(chartLoads>=2);
 assert.ok(!navLinks.some(n=>n.dataset.page==="/iptv"));assert.ok(!pageViews.some(n=>n.dataset.view==="/iptv"));
 run('setPage("/not-a-page")');assert.equal(run("currentPage"),"/admin");
 console.log("JS navigation: "+navLinks.length+" actual menu links, URL history, direct pages and active view OK");
 // Source UI sends real requests and refreshes the confirmed server state.
 const sourceTable=element("sources");sourceTable.children=[];sourceTable.replaceChildren=()=>{sourceTable.children=[]};sourceTable.append=(...items)=>sourceTable.children.push(...items);
 run('renderAlertSources([{id:"IMGW-M",name:"IMGW-M",enabled:true,custom:false}])');
 assert.equal(sourceTable.children[0].children[4].children[0].textContent,"Wyłącz");
 response={ok:true,json:async()=>({ok:true,id:"IMGW-M",enabled:false})};
 sourceStatus={ok:true,json:async()=>({sources:[{id:"IMGW-M",name:"IMGW-M",enabled:false,custom:false}]})};
 await sourceTable.children[0].children[4].children[0].onclick();
 assert.deepEqual(posted,{kind:"toggle",id:"IMGW-M",enabled:false});
 assert.equal(sourceTable.children[0].children[4].children[0].textContent,"Włącz");
 assert.equal(element("source-progress").value,100);
 response={ok:false,json:async()=>({error:"Niepoprawny URL"})};
 assert.equal(await run('sourceAction({kind:"add",name:"a",url:"http://example.org",format:"json"})'),false);
 assert.equal(element("source-result").textContent,"Niepoprawny URL");
 console.log("JS source management: toggle, authoritative readback, failure OK");
 // Verify real path mode updates and stable selection across status polling.
 run('ready=true;busy=false;renderPathHash({path_hash_mode:0},{});controls()');
 assert.equal(element("path-hash-size").value,"1");
 assert.equal(element("path-hash-submit").disabled,false);
 element("path-hash-size").value="3";element("path-hash-size").onchange();
 run('renderPathHash({path_hash_mode:0},{});controls()');
 assert.equal(element("path-hash-size").value,"3");
 response={ok:true,json:async()=>({kind:"path_hash",state:"oczekuje"})};
 await element("path-hash-form").onsubmit({preventDefault(){}});
 assert.deepEqual(posted,{kind:"path_hash",bytes:3,confirm:true});
 run('busy=false;renderPathHash({path_hash_mode:2},{job:{kind:"path_hash",id:"verified",done:true,detail:"potwierdzono"}});controls()');
 assert.match(element("path-hash-state").textContent,/3 B/);
 assert.equal(element("path-hash-size").value,"3");
 run('renderPathHash({path_hash_mode:3},{});controls()');
 assert.equal(element("path-hash-submit").disabled,true);
 assert.equal(element("path-hash-size").value,"");
 run('renderPathHash({},{});controls()');
 assert.equal(element("path-hash-submit").disabled,true);
 console.log("JS Path Hash Size: valid modes, confirmed form, preserved draft, unknown firmware disabled OK");
 console.log("JS state tests: progress, reload, port, editing, copy commands, archive and mark-read OK");
})().catch(err=>{console.error(err);process.exit(1)});
