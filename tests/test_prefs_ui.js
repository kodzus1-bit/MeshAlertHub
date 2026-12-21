/* Exercise the parser, navigation-linked controls and data flow without a browser. */
const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const elements={},requests=[],fetched=[],notices={};
let played=0,paused=0,chartPixels=0;
function node(){
 const children=[],listeners={},ctx={scale(){},clearRect(){},fillText(){},beginPath(){},moveTo(){},lineTo(){},stroke(){},arc(){chartPixels++},fill(){}};
 return {value:"",checked:false,children,hidden:true,disabled:false,
  style:{},listeners,open:false,addEventListener(k,v){listeners[k]=v},showModal(){this.open=true},close(){this.open=false;listeners.close?.()},querySelector(){return this.button??={}},
  replaceChildren(...items){this.children.splice(0,this.children.length,...items);this.value=""},
  append(...items){this.children.push(...items);if(this.value===""&&items[0]?.value)this.value=String(items[0].value)},
  getContext(){return ctx},getBoundingClientRect(){return {width:380,left:0,height:220}},
  pause(){paused++},play(){played++;return Promise.resolve()},load(){},
  removeAttribute(name){delete this[name]}
 };
}
const el=id=>elements[id]??=node();
const repeaterKey="ab".repeat(32);
const ctx=vm.createContext({
 $:el,show(id,v){notices[id]=v},rows(id,v){el(id).rows=v},
 dur:v=>String(v),fmt:v=>String(v),when:v=>String(v),
 document:{addEventListener(){},documentElement:{dataset:{}},createElement:node},
 window:{addEventListener(){},confirm(){return true}},
 getComputedStyle(){return {getPropertyValue(){return "#aaa"}}},
 URL,TextDecoder,Intl,Date,console,AbortSignal,setInterval(){},setTimeout(){},clearTimeout(){},currentPage:"/",
 refresh:async()=>{},
 accountRequest:async(route,data)=>{requests.push({route,data});return route==="/api/contacts/action"?{done:false,message:"Odczyt kontaktów",progress:0}:data},
 fetch:async(route)=>{fetched.push(route);return {ok:true,json:async()=>({from:1000,to:87400,series:[{category:"temperature",name:"temperature / 1",unit:"°C",points:[[1000,20],[1200,21]]}]})}}
});
const code=fs.readFileSync(path.join(__dirname,"../prefs.js"),"utf8").replace(/\nloadPrefs\(\);\s*$/,"");
vm.runInContext(code,ctx);
const run=x=>vm.runInContext(x,ctx);
(async()=>{
 assert.equal(run('parseM3U("#EXTM3U\\n#EXTINF:-1,Radio Test\\nhttps://example.net/live.mp3")[0].name'),"Radio Test");
 assert.equal(run('parseM3U("#EXTM3U\\nstream.mp3","https://example.net/radio/list.m3u")[0].url'),"https://example.net/radio/stream.mp3");
 assert.throws(()=>run('parseM3U("file:///etc/passwd")'));
 assert.throws(()=>run('parseM3U("#EXTM3U\\n#EXT-X-VERSION:3\\nhttps://example.net/stream.ts")'));
 assert.equal(run('parseM3U("#EXTM3U\\n#EXT-X-VERSION:3","https://example.net/list.m3u8")[0].url'),"https://example.net/list.m3u8");
 assert.throws(()=>run('validStream("https://user:pw@example.net/x")'));
 console.log("M3U: nazwy, względne adresy, HLS, ograniczenie protokołów OK");

 run('panelPrefs={stations:[],station:0,volume:0.5,autoplay:false}');
 run('currentPage="/ustawienia";setAppearanceInputs(panelPrefs);applyAppearance(panelPrefs)');
 const beforePreview=requests.length;
 el("panel-theme").value="navy";el("panel-accent").value="cyan";el("panel-style").value="modern";el("panel-theme").onchange();
 assert.equal(requests.length,beforePreview);
 assert.equal(ctx.document.documentElement.dataset.theme,"navy");
 await el("appearance-form").onsubmit({preventDefault(){}});
 assert.deepEqual(JSON.parse(JSON.stringify(requests.at(-1).data)),{theme:"navy",accent:"cyan",style:"modern"});
 el("appearance-reset").onclick();
 assert.equal(ctx.document.documentElement.dataset.theme,"dark");
 run('cancelAppearancePreview()');
 assert.equal(ctx.document.documentElement.dataset.theme,"navy");
 assert.equal(el("panel-accent").value,"cyan");
 await run('addStations([{name:"Radio test",url:"https://example.net/live.mp3"}])');
 assert.equal(requests.at(-1).route,"/api/preferences");
 assert.equal(requests.at(-1).data.stations[0].url,"https://example.net/live.mp3");
 assert.equal(el("player-audio").src,"https://example.net/live.mp3");
 assert.equal(el("player-bar").hidden,false);
 assert.equal(played,1);
 el("station-autoplay").checked=true;
 await el("station-save").onclick();
 assert.equal(requests.at(-1).data.autoplay,true);
 el("analyzer-load").onclick();
 assert.equal(el("analyzer-frame").src,"https://analyzer.marwoj.net/");
 assert.equal(el("analyzer-frame").hidden,false);

 run('renderRepeaters({repeaters:[],connected:true,dry_run:false})');
 assert.equal(el("rpt-select").value,"");
 assert.equal(el("rpt-form").querySelector("button").disabled,true);
 assert.equal(el("rpt-schedule-form").querySelector("button").disabled,true);
 ctx.repeaterKey=repeaterKey;
 run('renderRepeaters({repeaters:[{key:repeaterKey,name:"RPT test",contact:true,seen_seconds:60}],connected:true,dry_run:false})');
 assert.equal(el("rpt-select").value,repeaterKey);
 assert.equal(el("rpt-form").querySelector("button").disabled,false);
 el("rpt-mode").value="both";
 await el("rpt-form").onsubmit({preventDefault(){},target:el("rpt-form")});
 assert.equal(requests.at(-1).route,"/api/telemetry");
 assert.equal(requests.at(-1).data.key,repeaterKey);
 el("rpt-auto-minutes").valueAsNumber=15;el("rpt-auto-mode").value="both";
 await el("rpt-schedule-form").onsubmit({preventDefault(){},target:el("rpt-schedule-form")});
 assert.equal(requests.at(-1).route,"/api/rpt-schedule");
 assert.equal(requests.at(-1).data.minutes,15);
 await run('currentPage="/telemetria";loadCharts()');
 assert.equal(fetched.at(-1),"/api/rpt-history?key="+repeaterKey);
 assert.equal(chartPixels,2);
 assert.match(notices["rpt-chart-note"],/24 godziny/);
 run('enterRptPage();renderRepeaters({repeaters:[{key:repeaterKey,name:"RPT test",contact:true}],connected:true,dry_run:false,rpt_contacts:{read_at:1}})');
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(requests.at(-1).route,"/api/contacts/action");
 assert.equal(requests.at(-1).data.if_stale,true);
 assert.equal(el("rpt-contact-refresh").disabled,true);
 run('renderRepeaters({repeaters:[{key:repeaterKey,name:"RPT test",contact:true},{key:"cd".repeat(32),name:"Nowy RPT",contact:true},{key:"ef".repeat(32),name:"Tylko advert",contact:false}],connected:true,dry_run:false,rpt_contacts:{read_at:2,job:{done:true,ok:true,progress:100}}})');
 assert.equal(el("rpt-select").children.length,2);
 assert.equal(el("rpt-auto-select").children.length,2);
 assert.equal(el("rpt-select").value,repeaterKey);
 assert.equal(notices["rpt-contact-count"],"2 zapisanych RPT");
 assert.equal(el("rpt-contact-refresh").disabled,false);
 await el("rpt-contact-refresh").onclick();
 assert.equal(requests.at(-1).route,"/api/contacts/action");
 assert.equal(requests.at(-1).data.kind,"refresh");
 assert.equal(requests.at(-1).data.if_stale,undefined);
 run('renderRepeaters({repeaters:[{key:"cd".repeat(32),name:"Nowy RPT",contact:true}],connected:true,dry_run:false,rpt_contacts:{read_at:3,job:{done:true,ok:true,progress:100}}})');
 assert.equal(el("rpt-select").value,"cd".repeat(32));
 assert.equal(el("rpt-auto-select").value,"cd".repeat(32));
 console.log("JS RPT: automatic and manual contact refresh, progress, saved-only selectors, retained selection and deletion OK");
 run('chartData={from:0,to:86400,series:[{category:"temperature",name:"Czujnik A",unit:"°C",points:[[600,15.123],[83000,22.375],[85500,21.5]]},{category:"temperature",name:"Czujnik B",unit:"°C",points:[[83000,23.125]]},{category:"voltage",name:"Napięcie",unit:"V",points:[[83000,3.719],[85500,3.721]]},{category:"battery",name:"Bateria",unit:"V",points:[[85500,4.123]]}]};redrawTelemetryPlots()');
 assert.equal(run('prepareTelemetryPlot("temperature",chartData,24).times.length'),3);
 assert.equal(run('prepareTelemetryPlot("temperature",chartData,1).times.length'),2);
 assert.equal(run('nearestTelemetryIndex([100,300,600],280)'),1);
 assert.equal(run('nearestTelemetryIndex([],1)'),-1);
 // Transformed hover rectangle: exact time maps to the untransformed plotting area.
 const coords=run('rptPlots.get("temperature")');
 el("rpt-chart-temperature").getBoundingClientRect=()=>({left:20,width:456,height:264});
 el("rpt-chart-temperature").listeners.pointermove({clientX:20+(coords.left+coords.w*83000/86400)*456/coords.width,pointerType:"mouse"});
 assert.match(notices["rpt-detail-temperature"],/22.375/);
 assert.match(notices["rpt-detail-temperature"],/23.125/);
 assert.equal(el("rpt-line-temperature").hidden,false);
 el("rpt-chart-temperature").listeners.pointerleave({pointerType:"mouse"});
 assert.equal(el("rpt-line-temperature").hidden,true);
 el("rpt-zoom-voltage").onclick();
 assert.equal(el("rpt-zoom-dialog").open,true);assert.match(notices["rpt-zoom-title"],/Napięcie/);
 el("rpt-zoom-range").value="1";el("rpt-zoom-range").onchange();
 assert.equal(run('rptPlots.get("zoom").from'),82800);
 el("rpt-chart-zoom").listeners.keydown({key:"ArrowRight",preventDefault(){}});
 assert.match(notices["rpt-detail-zoom"],/3.719/);
 el("rpt-chart-zoom").listeners.keydown({key:"ArrowRight",preventDefault(){}});
 assert.match(notices["rpt-detail-zoom"],/3.721/);
 el("rpt-zoom-close").onclick();assert.equal(el("rpt-zoom-dialog").open,false);
 el("rpt-zoom-battery").onclick();assert.match(notices["rpt-zoom-title"],/Bateria/);
 el("rpt-chart-zoom").listeners.pointerdown({clientX:365,pointerType:"touch"});
 assert.match(notices["rpt-detail-zoom"],/4.123/);
 run('chartData={from:0,to:86400,series:[]};redrawTelemetryPlots()');
 assert.match(notices["rpt-detail-zoom"],/Brak pomiarów/);
 assert.equal(el("rpt-line-zoom").hidden,true);
 el("rpt-zoom-close").onclick();
 console.log("JS RPT charts: real-sample hover on scaled canvas, date, multi-series, zoom dialog, 1 h filtering, keyboard and touch, no-data state OK");
 // RPT admin: no password persistence, no control without HTTPS/session.
 ctx.location={protocol:"https:"};
 run('renderAdminContacts([{key:repeaterKey,name:"RPT test",contact:true}]);rptAdminStatus={connected:true,busy:false,reserved:false,cooldown:0};rptAdminConnected=true');
 el("rpt-admin-select").value=repeaterKey;el("rpt-admin-select").onchange();
 run('renderRPTAdmin()');
 // Delayed background request must not lock or reset the editable form.
 const normalAccountRequest=ctx.accountRequest;
 let resolveStatus;
 ctx.accountRequest=(route,data)=>{
  if(data.admin_action==="status")return new Promise(resolve=>{resolveStatus=resolve});
  requests.push({route,data});
  return Promise.resolve({connected:true,busy:true,reserved:true,cooldown:30,job:{done:false,state:"logowanie"}});
 };
 el("rpt-admin-password").value="typed-during-poll";
 const delayed=run('pollRPTAdminStatus()');
 assert.equal(run("rptAdminPolling"),true);
 run("renderRPTAdmin()");
 assert.equal(el("rpt-admin-password").disabled,false);
 assert.equal(el("rpt-admin-select").disabled,false);
 assert.equal(el("rpt-admin-login-button").disabled,false);
 assert.equal(el("rpt-admin-password").value,"typed-during-poll");
 // Confirming while a poll is in flight must submit exactly once.
 await el("rpt-admin-login").onsubmit({preventDefault(){}});
 assert.equal(requests.at(-1).data.password,"typed-during-poll");
 assert.equal(el("rpt-admin-password").value,"");
 assert.equal(run("rptAdminStatus.busy"),true);
 resolveStatus({connected:true,busy:false,reserved:false,cooldown:0});
 await delayed;
 assert.equal(run("rptAdminStatus.busy"),true); // old poll cannot overwrite action
 // Typing stays possible when telemetry occupies the radio.
 run('rptAdminStatus={connected:true,busy:false,reserved:true,telemetry_busy:true,cooldown:0};renderRPTAdmin()');
 assert.equal(el("rpt-admin-password").disabled,false);
 assert.equal(el("rpt-admin-login-button").disabled,true);
 assert.match(notices["rpt-admin-state"],/Trwa odczyt telemetrii/);
 el("rpt-admin-password").value="do-not-erase";
 ctx.accountRequest=async()=>{throw Error("Chwilowy problem")};
 await run("pollRPTAdminStatus()");
 assert.equal(el("rpt-admin-password").value,"do-not-erase");
 assert.equal(el("rpt-admin-password").disabled,false);
 assert.match(notices["rpt-admin-state"],/Chwilowy problem/);
 // Changing/removing a contact cannot send a password to a new node.
 run('renderAdminContacts([{key:"ef".repeat(32),name:"Inny RPT"}]);renderRPTAdmin()');
 assert.equal(el("rpt-admin-select").value,"");
 assert.equal(el("rpt-admin-password").value,"");
 assert.equal(el("rpt-admin-login-button").disabled,true);
 run('renderAdminContacts([{key:repeaterKey,name:"RPT test",contact:true}]);rptAdminStatus={connected:true,busy:false,reserved:false,cooldown:0};rptAdminStatusError=""');
 el("rpt-admin-select").value=repeaterKey;el("rpt-admin-select").onchange();
 ctx.accountRequest=normalAccountRequest;
 // Canceling the confirmation dialog does not erase the password.
 ctx.window.confirm=()=>false;
 el("rpt-admin-password").value="keep-on-cancel";
 await el("rpt-admin-login").onsubmit({preventDefault(){}});
 assert.equal(el("rpt-admin-password").value,"keep-on-cancel");
 ctx.window.confirm=()=>true;
 run("renderRPTAdmin()");

 assert.equal(el("rpt-admin-login-button").disabled,false);
 el("rpt-admin-password").value="example-password";
 await el("rpt-admin-login").onsubmit({preventDefault(){}});
 assert.equal(requests.at(-1).data.admin_action,"login");
 assert.equal(el("rpt-admin-password").value,"");
 assert.equal(requests.at(-1).data.password,"example-password");
 run('rptAdminStatus={connected:true,busy:false,reserved:true,cooldown:0,session:{key:repeaterKey,name:"RPT test",seconds:400}};renderRPTAdmin()');
 assert.equal(el("rpt-admin-tools").hidden,false);
 el("rpt-admin-read-field").value="name";
 await el("rpt-admin-read").onsubmit({preventDefault(){}});
 assert.equal(requests.at(-1).data.admin_action,"read");
 assert.equal(requests.at(-1).data.key,repeaterKey);
 run('rptAdminStatus={connected:true,busy:false,reserved:true,cooldown:0,session:{key:repeaterKey,name:"RPT test",seconds:400}};renderRPTAdmin()');
 el("rpt-admin-write-field").value="advert";el("rpt-admin-value").value="30";
 await el("rpt-admin-write").onsubmit({preventDefault(){}});
 assert.equal(requests.at(-1).data.admin_action,"write");
 assert.equal(requests.at(-1).data.value,"30");
 ctx.location.protocol="http:";
 run('renderRPTAdmin()');
 assert.equal(el("rpt-admin-login-button").disabled,true);
 console.log("JS RPT admin: login/odczyt/zapis, wyczyszczenie hasła, HTTPS OK");
 console.log("JS player: persistence and play; map iframe; RPT empty/contact state, request, schedule and 24h chart OK");
})().catch(err=>{console.error(err);process.exit(1)});
