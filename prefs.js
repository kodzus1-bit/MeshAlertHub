"use strict";
let panelPrefs=null,prefsBusy=false,lastActivity=0,volumeTimer=null,playerUpdating=false;
const audioEl=$("player-audio");
let appearanceBusy=false,appearanceDirty=false;
function applyAppearance(values,persist=true){
 const a={theme:values?.theme||"dark",accent:values?.accent||"auto",style:values?.style||"classic"};
 if(typeof globalThis.applyPanelAppearance==="function")globalThis.applyPanelAppearance(a,persist);
 else Object.assign(document.documentElement.dataset,a);
 if(currentPage==="/telemetria"&&typeof redrawTelemetryPlots==="function"&&chartData)redrawTelemetryPlots();
}
function setAppearanceInputs(v){$("panel-theme").value=v.theme||"dark";$("panel-accent").value=v.accent||"auto";$("panel-style").value=v.style||"classic"}
function gatherAppearance(){return {theme:$("panel-theme").value,accent:$("panel-accent").value,style:$("panel-style").value}}
function previewAppearance(){
 if(!panelPrefs||appearanceBusy)return;
 appearanceDirty=true;applyAppearance(gatherAppearance(),false);
 show("appearance-result","Podgląd niezapisany — kliknij Zapisz wygląd.");
}
for(const id of ["panel-theme","panel-accent","panel-style"])$(id).onchange=previewAppearance;
$("appearance-form").onsubmit=async e=>{
 e.preventDefault();if(!panelPrefs||appearanceBusy)return;
 appearanceBusy=true;const ids=["appearance-save","appearance-reset","panel-theme","panel-accent","panel-style"];
 for(const id of ids)$(id).disabled=true;
 try{
  await patchPrefs(gatherAppearance());appearanceDirty=false;setAppearanceInputs(panelPrefs);applyAppearance(panelPrefs);
  show("appearance-result","Zapisano wygląd panelu, również dla logowania i widoku publicznego.");
 }catch(e){show("appearance-result",e.message)}
 finally{appearanceBusy=false;for(const id of ids)$(id).disabled=false;if(currentPage!=="/ustawienia")cancelAppearancePreview()}
};
$("appearance-reset").onclick=()=>{setAppearanceInputs({theme:"dark",accent:"auto",style:"classic"});previewAppearance()};
function cancelAppearancePreview(){
 if(appearanceDirty&&!appearanceBusy&&panelPrefs){
  appearanceDirty=false;setAppearanceInputs(panelPrefs);applyAppearance(panelPrefs);show("appearance-result","Niezapisany podgląd anulowano.");
 }
}
function prefsNotice(id,msg){show(id,msg)}
async function patchPrefs(patch){
 const result=await accountRequest("/api/preferences",patch);
 panelPrefs={...panelPrefs,...result};return result;
}
async function loadPrefs(){
 try{
  const r=await fetch("/api/preferences",{cache:"no-store",signal:AbortSignal.timeout(10000)});
  if(r.status===401){location.replace("/login");return}if(!r.ok)throw Error("Brak ustawień");
  panelPrefs=await r.json();setAppearanceInputs(panelPrefs);applyAppearance(panelPrefs);
  $("allow-private").checked=panelPrefs.allow_private;$("vpn-cidr").value=panelPrefs.vpn_networks.join(", ");
  $("idle-minutes").value=panelPrefs.idle_minutes;$("remember-idle-minutes").value=panelPrefs.remember_idle_minutes;
  show("network-current","Twój adres: "+panelPrefs.client_ip+" · Stałe sieci: "+panelPrefs.base_networks.join(", "));
  $("station-autoplay").checked=panelPrefs.autoplay;audioEl.volume=panelPrefs.volume;
  renderStations(true);prefsNotice("station-result",panelPrefs.stations.length?"Wczytano zapisane stacje.":"Brak zapisanych stacji — dodaj link lub plik M3U.");if(panelPrefs.autoplay&&panelPrefs.stations.length)playOnline();
 }catch(e){prefsNotice("prefs-result",e.message);prefsNotice("station-result",e.message)}
}
$("prefs-form").onsubmit=async e=>{
 e.preventDefault();if(!panelPrefs||prefsBusy)return;
 prefsBusy=true;const b=e.target.querySelector("button");b.disabled=true;
 try{
  const patch={allow_private:$("allow-private").checked,vpn_networks:$("vpn-cidr").value.split(/[ ,;]+/).filter(Boolean),idle_minutes:$("idle-minutes").valueAsNumber,remember_idle_minutes:$("remember-idle-minutes").valueAsNumber};
  const r=await patchPrefs(patch);$("vpn-cidr").value=r.vpn_networks.join(", ");prefsNotice("prefs-result","Zapisano ustawienia. Zmiany działają od razu; przy zmianie sieci może być konieczny powrót przez LAN.");
 }catch(e){prefsNotice("prefs-result",e.message)}finally{prefsBusy=false;b.disabled=false}
};
function activity(){
 const now=Date.now();if(now-lastActivity<20000)return;lastActivity=now;
 fetch("/api/activity",{method:"POST",headers:{"Content-Type":"application/json","X-Panel-Request":"1"},body:"{}",signal:AbortSignal.timeout(5000)}).then(r=>{if(r.status===401)location.replace("/login")}).catch(()=>{});
}
for(const type of ["pointerdown","keydown","touchstart"])document.addEventListener(type,activity,{capture:true,passive:true});
function validStream(raw,base){
 const u=base?new URL(raw,base):new URL(raw);
 if(!["http:","https:"].includes(u.protocol)||u.username||u.password||u.href.length>1000)throw Error("Link musi być HTTP/HTTPS, bez hasła");
 return u.href
}
function parseM3U(text,base){
 if(text.length>65536)throw Error("Plik/lista za duża");
 if(/#EXT-X-/i.test(text)){
  if(!base)throw Error("HLS: podaj pełny URL playlisty .m3u8 zamiast pliku lokalnego");
  return [{name:"Strumień HLS",url:validStream(base)}]
 }
 let stations=[],name="";
 for(const raw of text.replace(/^\uFEFF/,"").split(/\r?\n/)){
  const line=raw.trim();if(!line)continue;
  if(line.startsWith("#EXTINF:")){name=line.slice(line.indexOf(",")+1).trim().slice(0,100);continue}
  if(line.startsWith("#"))continue;
  try{const url=validStream(line,base);stations.push({name:(name||new URL(url).hostname).slice(0,100),url});}catch{}name="";
  if(stations.length>=20)break;
 }
 if(!stations.length)throw Error("Brak prawidłowych adresów HTTP/HTTPS w M3U");
 return stations
}
async function readRemoteList(url){
 const r=await fetch(url,{credentials:"omit",referrerPolicy:"no-referrer",signal:AbortSignal.timeout(10000)});
 if(!r.ok||!r.body)throw Error("Nie udało się pobrać playlisty");
 const reader=r.body.getReader(),decoder=new TextDecoder();let total=0,out="";
 try{while(true){const {done,value}=await reader.read();if(done)break;total+=value.length;if(total>65536)throw Error("Lista za duża");out+=decoder.decode(value,{stream:true})}out+=decoder.decode()}finally{await reader.cancel().catch(()=>{})}
 return parseM3U(out,url)
}
function renderStations(loadSource=false){
 if(!panelPrefs)return;
 const list=$("station-list"),sel=$("player-station");list.replaceChildren();sel.replaceChildren();
 $("player-bar").hidden=!panelPrefs.stations.length;
 for(const [i,s] of panelPrefs.stations.entries()){
  const opt=document.createElement("option");opt.value=i;opt.textContent=s.name;sel.append(opt);
  const row=document.createElement("div");row.className="station-row";
  const name=document.createElement("strong"),url=document.createElement("small"),txt=document.createElement("div"),button=document.createElement("button"),remove=document.createElement("button");
  name.textContent=s.name;url.textContent=s.url;txt.append(name,url);button.textContent="Odtwórz";button.type="button";button.onclick=()=>chooseStation(i,true);
  remove.textContent="Usuń";remove.className="subtle-button";remove.type="button";remove.onclick=()=>removeStation(i);
  row.append(txt,button,remove);list.append(row);
 }
 sel.value=String(panelPrefs.station);
 if(loadSource){audioEl.pause();const s=panelPrefs.stations[panelPrefs.station];if(s){audioEl.src=s.url;prefsNotice("player-state",s.name)}else{audioEl.removeAttribute("src");audioEl.load()}}
}
function playOnline(){
 if(!panelPrefs?.stations.length)return;
 if(!audioEl.src)audioEl.src=panelPrefs.stations[panelPrefs.station].url;
 audioEl.play().catch(()=>prefsNotice("player-state","Kliknij Odtwórz — autoplay lub format zablokowany."));
}
async function chooseStation(i,play){
 if(!panelPrefs||!panelPrefs.stations[i])return;
 // Start within the gesture for mobile autoplay policies; persist in parallel.
 panelPrefs.station=i;renderStations(true);if(play)playOnline();
 try{await patchPrefs({station:i})}catch(e){prefsNotice("station-result","Nie zapisano wyboru: "+e.message)}
}
async function removeStation(i){
 if(!panelPrefs||!window.confirm("Usunąć stację z listy?"))return;
 const old=panelPrefs.station,stations=panelPrefs.stations.filter((_,k)=>k!==i);
 const index=stations.length?Math.max(0,Math.min(old-(i<old?1:0),stations.length-1)):0;
 try{await patchPrefs({stations,station:index});renderStations(true);prefsNotice("station-result","Usunięto stację.")}catch(e){prefsNotice("station-result",e.message)}
}
async function addStations(stations){
 if(!panelPrefs)throw Error("Panel nie odczytał ustawień");
 const combined=[...panelPrefs.stations];
 for(const s of stations)if(!combined.some(x=>x.url===s.url)&&combined.length<20)combined.push(s);
 const index=combined.length>panelPrefs.stations.length?panelPrefs.stations.length:panelPrefs.station;
 await patchPrefs({stations:combined,station:index});renderStations(true);prefsNotice("station-result","Zapisano listę stacji.");playOnline()
}
$("station-form").onsubmit=async e=>{
 e.preventDefault();const button=e.target.querySelector("button");button.disabled=true;
 try{const url=validStream($("station-link").value.trim()),name=$("station-name").value.trim()||new URL(url).hostname;let items;
  if(new URL(url).pathname.toLowerCase().endsWith(".m3u")){try{items=await readRemoteList(url)}catch{throw Error("Brak dostępu CORS lub błędna lista. Pobierz i zaimportuj plik M3U albo wklej bezpośredni adres strumienia.")}}
  else items=[{name,url}];
  await addStations(items);e.target.reset();
 }catch(e){prefsNotice("station-result",e.message)}finally{button.disabled=false}
};
$("station-import").onclick=async()=>{
 const file=$("station-file").files[0];if(!file){prefsNotice("station-result","Wybierz plik M3U");return}
 if(file.size>65536){prefsNotice("station-result","Plik za duży");return}
 const b=$("station-import");b.disabled=true;
 try{await addStations(parseM3U(await file.text()));$("station-file").value=""}catch(e){prefsNotice("station-result",e.message)}finally{b.disabled=false}
};
$("station-save").onclick=async()=>{try{await patchPrefs({autoplay:$("station-autoplay").checked});prefsNotice("station-result","Zapisano ustawienia odtwarzania.")}catch(e){prefsNotice("station-result",e.message)}};
$("player-station").onchange=()=>chooseStation(Number($("player-station").value),true);
$("player-start").onclick=playOnline;
audioEl.onplaying=()=>prefsNotice("player-state","Odtwarzanie");
audioEl.onwaiting=()=>prefsNotice("player-state","Buforowanie…");
audioEl.onpause=()=>prefsNotice("player-state","Wstrzymano");
audioEl.onerror=()=>prefsNotice("player-state","Nie udało się odtworzyć — sprawdź adres, format i dostęp do Internetu.");
audioEl.onvolumechange=()=>{if(!panelPrefs||Math.abs(panelPrefs.volume-audioEl.volume)<.001)return;clearTimeout(volumeTimer);volumeTimer=setTimeout(()=>{if(panelPrefs)patchPrefs({volume:audioEl.volume}).catch(()=>{})},700)};
$("analyzer-load").onclick=()=>{const f=$("analyzer-frame");f.hidden=false;f.src="https://analyzer.marwoj.net/";$("analyzer-load").disabled=true};
let rptContactBusy=false,rptContactPending=false,rptContactEntry=false,rptContactConnected=false;
function enterRptPage(){
 rptContactEntry=true;
 refresh();
 if(rptAdminSecure())pollRPTAdminStatus();
}
async function refreshRptContacts(automatic=false){
 if(rptContactBusy||rptContactPending||!rptContactConnected)return;
 rptContactBusy=true;$("rpt-contact-refresh").disabled=true;
 show("rpt-contact-state","Odczyt kontaktów z pamięci Companion…");
 try{
  const result=await accountRequest("/api/contacts/action",{kind:"refresh",...(automatic?{if_stale:true}:{})});
  rptContactPending=!result.done;
  show("rpt-contact-state",result.message||"Odczyt kontaktów…");
 }catch(e){show("rpt-contact-state",e.message)}
 finally{rptContactBusy=false;$("rpt-contact-refresh").disabled=rptContactPending||!rptContactConnected;await refresh()}
}
$("rpt-contact-refresh").onclick=()=>refreshRptContacts();
function renderRptContactState(s,count){
 const info=s.rpt_contacts||{},job=info.job;
 rptContactConnected=!!s.connected&&!s.dry_run;
 rptContactPending=!!(job&&!job.done);
 show("rpt-contact-count",count+" zapisanych RPT");
 const stamp=info.read_at?" · Ostatni pełny odczyt: "+when(info.read_at):"";
 const active=rptContactBusy||rptContactPending;
 $("rpt-contact-refresh").disabled=!rptContactConnected||active;
 $("rpt-contact-progress").hidden=!active;
 $("rpt-contact-progress").value=job?.progress||0;
 if(!rptContactConnected)show("rpt-contact-state","Radio niepołączone. Kontakty wczytają się po połączeniu.");
 else if(rptContactPending)show("rpt-contact-state",(job.message||"Odczyt kontaktów…")+stamp);
 else if(rptContactBusy)show("rpt-contact-state","Odczyt kontaktów z pamięci Companion…");
 else if(job?.done&&!job.ok)show("rpt-contact-state","Nie udało się potwierdzić listy: "+job.message+stamp);
 else show("rpt-contact-state",(count?"Lista zapisanych repeaterów":"Brak zapisanych repeaterów")+stamp);
 // Only a page entry can trigger the auto action; the server coalesces recent reads.
 if(currentPage==="/telemetria"&&rptContactEntry&&rptContactConnected){
  rptContactEntry=false;
  if(!active)refreshRptContacts(true);
 }
}
setInterval(()=>{if(currentPage==="/telemetria"&&(rptContactBusy||rptContactPending))refresh()},1500);
function renderRepeaters(s){
 const rpt=s.repeaters||[];
 renderRptContactState(s,rpt.filter(r=>r.contact).length);
 rptAdminConnected=!!s.connected&&!s.dry_run;
 renderAdminContacts(rpt.filter(r=>r.contact));
 renderRPTAdmin();
 rows("rpt-list",rpt.length?rpt.map(r=>[r.name,r.key.slice(0,12),r.seen_seconds==null?"Nieznany":dur(r.seen_seconds)+" temu",r.contact?"Tak":"Nie"]):[["Brak znanych repeaterów","—","—","—"]]);
 const sel=$("rpt-select");selectRepeaters("rpt-select",rpt.filter(r=>r.contact),"Brak zapisanych repeaterów");
 const j=s.telemetry_job,button=$("rpt-form").querySelector("button");
 button.disabled=!s.connected||s.dry_run||!sel.value||!!(j&&!j.done);
 show("rpt-job",j?j.name+" · "+j.state+" · "+when(j.time):"Brak odczytów");
 const units={bat:" mV",uptime:" s",last_rssi:" dBm",last_snr:" dB",noise_floor:" dBm",airtime:" s",rx_airtime:" s"};
 rows("rpt-data",(j?.data||[]).map(r=>[r.name,fmt(r.value,units[r.name]||"")]));
 renderSchedule(s);
}
$("rpt-form").onsubmit=async e=>{
 e.preventDefault();const b=e.target.querySelector("button");b.disabled=true;show("rpt-result","Przekazywanie zapytania…");
 const password=$("rpt-password").value;$("rpt-password").value="";
 try{await accountRequest("/api/telemetry",{key:$("rpt-select").value,mode:$("rpt-mode").value,password,confirm:true});show("rpt-result","Przyjęto zapytanie. Wynik poniżej po odpowiedzi radia.")}
 catch(e){show("rpt-result",e.message)}finally{await refresh()}
};
let scheduleState={},chartData=null,chartRun=0,chartKey=null,chartPending=false;
const repeaterOptions=new Map();
function selectRepeaters(id,values,emptyLabel="Brak repeaterów"){
 const sel=$(id),old=sel.value;const keys=values.map(r=>r.key.toLowerCase());
 const signature=JSON.stringify([emptyLabel,...values.map(r=>[r.key.toLowerCase(),r.name])]);
 if(repeaterOptions.get(id)===signature)return;
 repeaterOptions.set(id,signature);
 sel.replaceChildren();if(!values.length){const op=document.createElement("option");op.value="";op.textContent=emptyLabel;sel.append(op)}for(const r of values){const op=document.createElement("option");op.value=r.key.toLowerCase();op.textContent=r.name+" ("+r.key.slice(0,12)+")";sel.append(op)}
 if(keys.includes(String(old).toLowerCase()))sel.value=old.toLowerCase();
}
function renderSchedule(s){
 const rpt=s.repeaters||[],contacts=rpt.filter(r=>r.contact),history=s.rpt_nodes||[];
 scheduleState=s.rpt_schedule||{};
 selectRepeaters("rpt-auto-select",contacts,"Brak zapisanych repeaterów");
 $("rpt-schedule-form").querySelector("button").disabled=!contacts.length;
 const map=new Map([...history,...rpt].map(r=>[r.key.toLowerCase(),r]));
 selectRepeaters("rpt-chart-select",[...map.values()]);
 const list=$("rpt-auto-list");list.replaceChildren();
 for(const [key,entry] of Object.entries(scheduleState)){
  const r=map.get(key),row=document.createElement("div"),title=document.createElement("div"),strong=document.createElement("strong"),small=document.createElement("small"),edit=document.createElement("button"),remove=document.createElement("button");
  row.className="station-row";strong.textContent=r?.name||key.slice(0,12);small.textContent="Co "+entry.minutes+" min · "+({both:"oba odczyty",status:"status",telemetry:"telemetria"}[entry.mode]);title.append(strong,small);
  edit.type="button";edit.className="subtle-button";edit.textContent="Edytuj";edit.onclick=()=>{$("rpt-auto-select").value=key;$("rpt-auto-minutes").value=entry.minutes;$("rpt-auto-mode").value=entry.mode};
  remove.type="button";remove.className="subtle-button";remove.textContent="Wyłącz";remove.onclick=async()=>{try{await accountRequest("/api/rpt-schedule",{key,enabled:false});show("rpt-auto-result","Wyłączono harmonogram.");await refresh()}catch(e){show("rpt-auto-result",e.message)}};
  row.append(title,edit,remove);list.append(row);
 }
 const key=$("rpt-chart-select").value;if(currentPage==="/telemetria"&&key!==chartKey)loadCharts()
}
$("rpt-schedule-form").onsubmit=async e=>{
 e.preventDefault();const button=e.target.querySelector("button");button.disabled=true;
 try{await accountRequest("/api/rpt-schedule",{key:$("rpt-auto-select").value,enabled:true,minutes:$("rpt-auto-minutes").valueAsNumber,mode:$("rpt-auto-mode").value});show("rpt-auto-result","Zapisano harmonogram.");await refresh()}
 catch(e){show("rpt-auto-result",e.message)}finally{button.disabled=!$("rpt-auto-select").value}
};
const RPT_TITLES={temperature:"Temperatura (°C)",voltage:"Napięcie czujników (V)",battery:"Bateria repeatera (V)"};
const RPT_COLORS=["#19a785","#e6a544","#6e9df4","#c180e7","#f1796d"];
const rptPlots=new Map();
let zoomCategory=null;
const rptTime=new Intl.DateTimeFormat("pl-PL",{timeZone:"Europe/Warsaw",year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"});
const rptHour=new Intl.DateTimeFormat("pl-PL",{timeZone:"Europe/Warsaw",hour:"2-digit",minute:"2-digit",hourCycle:"h23"});
function prepareTelemetryPlot(category,data,hours=24){
 const to=Number(data?.to),fullFrom=Number(data?.from);
 if(!Number.isFinite(to)||!Number.isFinite(fullFrom)||to<=fullFrom)return null;
 const from=Math.max(fullFrom,to-hours*3600);
 const sets=(Array.isArray(data.series)?data.series:[]).filter(s=>s.category===category&&Array.isArray(s.points)).map(s=>({
  name:String(s.name||"Czujnik"),unit:String(s.unit||""),points:s.points.filter(p=>Array.isArray(p)&&Number.isFinite(p[0])&&Number.isFinite(p[1])&&p[0]>=from&&p[0]<=to).sort((a,b)=>a[0]-b[0])
 }));
 let min=Infinity,max=-Infinity;
 const readings=new Map();
 sets.forEach((s,i)=>{
  s.color=RPT_COLORS[i%RPT_COLORS.length];
  for(const [stamp,value] of s.points){
   min=Math.min(min,value);max=Math.max(max,value);
   if(!readings.has(stamp))readings.set(stamp,[]);
   readings.get(stamp).push({name:s.name,unit:s.unit,value});
  }
 });
 const times=[...readings.keys()].sort((a,b)=>a-b);
 return {from,to,sets,min,max,times,readings};
}
function nearestTelemetryIndex(times,target){
 if(!times.length||!Number.isFinite(target))return -1;
 let lo=0,hi=times.length;
 while(lo<hi){const mid=(lo+hi)>>1;if(times[mid]<target)lo=mid+1;else hi=mid}
 if(lo===0)return 0;
 if(lo===times.length)return lo-1;
 return target-times[lo-1]<=times[lo]-target?lo-1:lo;
}
function clearTelemetryPoint(id){
 const model=rptPlots.get(id);
 if(model)model.selected=null;
 $("rpt-line-"+id).hidden=true;
 show("rpt-detail-"+id,model?.times.length?"Najedź lub dotknij wykresu, aby zobaczyć pomiar.":"Brak pomiarów w tym zakresie.");
}
function selectTelemetryPoint(id,index){
 const model=rptPlots.get(id);
 if(!model||index<0||index>=model.times.length){clearTelemetryPoint(id);return}
 const stamp=model.times[index];
 if(model.selected===stamp)return;
 model.selected=stamp;
 const x=model.left+model.w*(stamp-model.from)/(model.to-model.from);
 const line=$("rpt-line-"+id);line.style.left=(100*x/model.width)+"%";line.hidden=false;
 const details=model.readings.get(stamp).map(r=>r.name+": "+fmt(r.value," "+r.unit));
 show("rpt-detail-"+id,rptTime.format(new Date(stamp*1000))+" · najbliższy zapis\n"+details.join(" · "));
}
function pointAtCursor(id,event){
 const model=rptPlots.get(id);if(!model?.times.length)return;
 const rect=$("rpt-chart-"+id).getBoundingClientRect();
 if(!rect.width)return;
 // clientX is in transformed screen coordinates; map back to the unscaled canvas.
 const pixel=(event.clientX-rect.left)*model.width/rect.width;
 const part=Math.max(0,Math.min(1,(pixel-model.left)/model.w));
 selectTelemetryPoint(id,nearestTelemetryIndex(model.times,model.from+part*(model.to-model.from)));
}
function drawTelemetryPlot(id,category,data,hours=24){
 const el=$("rpt-chart-"+id),ctx=el.getContext("2d"),rect=el.getBoundingClientRect();
 const width=Math.max(220,Math.round(el.clientWidth||rect.width||270)),height=el.clientHeight||((id==="zoom")?360:220);
 const ratio=Math.min(3,Math.max(1,window.devicePixelRatio||1)*(id==="zoom"?1:1.2));
 el.width=Math.round(width*ratio);el.height=Math.round(height*ratio);ctx.scale(ratio,ratio);ctx.clearRect(0,0,width,height);
 const old=rptPlots.get(id)?.selected,model=prepareTelemetryPlot(category,data,hours),legend=$("rpt-legend-"+id);
 const root=getComputedStyle(document.documentElement),muted=root.getPropertyValue("--muted").trim(),border=root.getPropertyValue("--border").trim();
 ctx.font="11px system-ui";ctx.fillStyle=muted;ctx.strokeStyle=border;legend.replaceChildren();
 if(!model?.times.length){
  ctx.fillText("Brak pomiarów w tym zakresie",12,height/2);legend.textContent="—";rptPlots.delete(id);clearTelemetryPoint(id);return;
 }
 const min=model.min,max=model.max;
 // Use actual series extent with a small unit-aware margin; voltage is not rounded to tenths.
 const pad=Math.max(category==="temperature"?.1:.005,(max-min)*.08);
 const lo=min-pad,hi=max+pad,precision=category==="temperature"?2:3;
 const left=64,top=12,w=width-left-13,h=height-top-30;
 Object.assign(model,{width,height,left,top,w,h,selected:null});
 rptPlots.set(id,model);
 for(let i=0;i<5;i++){
  const y=top+h*i/4;ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(width-13,y);ctx.stroke();ctx.fillText((hi-(hi-lo)*i/4).toFixed(precision),2,y+4);
 }
 const tickCount=width>=650?9:5;
 for(let i=0;i<tickCount;i++){
  const fraction=i/(tickCount-1),x=left+w*fraction;
  ctx.fillText(rptHour.format(new Date((model.from+(model.to-model.from)*fraction)*1000)),Math.min(x-15,width-34),height-6);
 }
 model.sets.forEach(s=>{
  if(!s.points.length)return;
  ctx.strokeStyle=s.color;ctx.fillStyle=s.color;ctx.lineWidth=1.6;
  let prev=null,low=Infinity,high=-Infinity;
  for(const p of s.points){
   const x=left+w*(p[0]-model.from)/(model.to-model.from),y=top+h*(hi-p[1])/(hi-lo);
   if(prev&&p[0]-prev[2]<=7200){ctx.beginPath();ctx.moveTo(prev[0],prev[1]);ctx.lineTo(x,y);ctx.stroke()}
   ctx.beginPath();ctx.arc(x,y,id==="zoom"?2.9:2.4,0,Math.PI*2);ctx.fill();prev=[x,y,p[0]];
   low=Math.min(low,p[1]);high=Math.max(high,p[1]);
  }
  const last=s.points.at(-1),line=document.createElement("div");
  line.textContent=s.name+" · ostatni "+fmt(last[1]," "+s.unit)+" · min "+fmt(low," "+s.unit)+" · maks "+fmt(high," "+s.unit)+" · "+s.points.length+" pom.";
  legend.append(line);
 });
 if(old!==null&&old!==undefined&&model.readings.has(old))selectTelemetryPoint(id,nearestTelemetryIndex(model.times,old));
 else clearTelemetryPoint(id);
}
function drawTelemetryChart(category,data){drawTelemetryPlot(category,category,data,24)}
function drawZoomChart(){
 if(zoomCategory&&$("rpt-zoom-dialog").open){
  show("rpt-zoom-repeater",$("rpt-chart-select").selectedOptions?.[0]?.textContent||"");
  drawTelemetryPlot("zoom",zoomCategory,chartData,Number($("rpt-zoom-range").value)||24);
 }
}
function openTelemetryZoom(category){
 if(!Object.hasOwn(RPT_TITLES,category))return;
 zoomCategory=category;
 const dialog=$("rpt-zoom-dialog"),sel=$("rpt-chart-select");
 show("rpt-zoom-title",RPT_TITLES[category]+" — szczegółowy wykres");
 show("rpt-zoom-repeater",sel.selectedOptions?.[0]?.textContent||"");
 $("rpt-zoom-range").value="24";
 rptPlots.delete("zoom");
 if(!dialog.open)dialog.showModal();
 drawZoomChart();
}
function closeTelemetryZoom(){
 const dialog=$("rpt-zoom-dialog");if(dialog.open)dialog.close();
 zoomCategory=null;rptPlots.delete("zoom");clearTelemetryPoint("zoom");
}
for(const category of Object.keys(RPT_TITLES)){
 const el=$("rpt-chart-"+category);
 el.addEventListener("pointermove",e=>pointAtCursor(category,e));
 el.addEventListener("pointerleave",e=>{if(e.pointerType!=="touch")clearTelemetryPoint(category)});
 el.addEventListener("click",()=>openTelemetryZoom(category));
 $("rpt-zoom-"+category).onclick=()=>openTelemetryZoom(category);
}
const zoomCanvas=$("rpt-chart-zoom");
zoomCanvas.addEventListener("pointermove",e=>pointAtCursor("zoom",e));
zoomCanvas.addEventListener("pointerdown",e=>pointAtCursor("zoom",e));
zoomCanvas.addEventListener("keydown",e=>{
 if(!["ArrowLeft","ArrowRight"].includes(e.key))return;
 const model=rptPlots.get("zoom");if(!model?.times.length)return;
 e.preventDefault();
 const index=model.selected===null?-1:nearestTelemetryIndex(model.times,model.selected);
 selectTelemetryPoint("zoom",index<0?(e.key==="ArrowLeft"?model.times.length-1:0):Math.max(0,Math.min(model.times.length-1,index+(e.key==="ArrowLeft"?-1:1))));
});
$("rpt-zoom-range").onchange=()=>{rptPlots.delete("zoom");drawZoomChart()};
$("rpt-zoom-close").onclick=closeTelemetryZoom;
$("rpt-zoom-dialog").addEventListener("close",()=>{zoomCategory=null;rptPlots.delete("zoom");clearTelemetryPoint("zoom")});
function redrawTelemetryPlots(){
 for(const c of Object.keys(RPT_TITLES))drawTelemetryChart(c,chartData);
 drawZoomChart();
}
async function loadCharts(){
 if(currentPage!=="/telemetria")return;
 const key=$("rpt-chart-select").value,seq=++chartRun,changed=chartKey!==key;chartKey=key;
 if(changed){chartData=null;redrawTelemetryPlots();show("rpt-chart-note","Wczytywanie danych wybranego repeatera…")}
 if(!key){chartData=null;redrawTelemetryPlots();show("rpt-chart-note","Wybierz repeater.");return}
 try{
  const r=await fetch("/api/rpt-history?key="+encodeURIComponent(key),{cache:"no-store",signal:AbortSignal.timeout(10000)});
  if(r.status===401){location.replace("/login");return}if(!r.ok)throw Error();
  const data=await r.json();if(seq!==chartRun||currentPage!=="/telemetria")return;chartData=data;
  redrawTelemetryPlots();
  show("rpt-chart-note","Ostatnie 24 godziny · odświeżono "+when(Date.now()/1000));
 }catch{if(seq===chartRun)show("rpt-chart-note","Nie udało się odczytać historii pomiarów.")}
}
$("rpt-chart-select").onchange=loadCharts;$("rpt-chart-refresh").onclick=loadCharts;
window.addEventListener("resize",()=>{if(currentPage==="/telemetria"&&chartData)redrawTelemetryPlots()});
setInterval(()=>{if(currentPage==="/telemetria")loadCharts()},30000);

if(currentPage==="/telemetria")loadCharts();

// Remote repeater administration: private per-browser session, no saved password.
let rptAdminStatus=null,rptAdminPending=false,rptAdminPolling=false;
let rptAdminEpoch=0,rptAdminStatusError="",rptAdminConnected=null,rptAdminContactSignature=null;
function rptAdminSecure(){
 return typeof location!=="undefined"&&location.protocol==="https:";
}
// A contact refresh must not select a different node for a password already
// typed. Sorted options also prevent rebuilding the dropdown on RSSI changes.
function renderAdminContacts(contacts){
 const values=contacts.slice().sort((a,b)=>a.key.localeCompare(b.key));
 const signature=JSON.stringify(values.map(r=>[r.key.toLowerCase(),r.name]));
 if(signature===rptAdminContactSignature)return;
 const sel=$("rpt-admin-select"),old=sel.value;
 // Preserve an open dropdown; the next ordinary refresh will apply the list.
 // The server always revalidates the full key before accepting an operation.
 if(document.activeElement===sel&&values.some(r=>r.key.toLowerCase()===old))return;
 rptAdminContactSignature=signature;
 sel.replaceChildren();
 const empty=document.createElement("option");empty.value="";empty.textContent=values.length?"Wybierz repeater":"Brak zapisanych repeaterów";sel.append(empty);
 for(const r of values){const op=document.createElement("option");op.value=r.key.toLowerCase();op.textContent=r.name+" ("+r.key.slice(0,12)+")";sel.append(op)}
 sel.value=values.some(r=>r.key.toLowerCase()===old)?old:"";
 if(old&&!sel.value){$("rpt-admin-password").value="";show("rpt-admin-notice","Wybrany kontakt zniknął. Wybierz RPT ponownie.")}
}
function rptAdminSetDisabled(id,value){
 const el=$(id);if(el.disabled!==value)el.disabled=value;
}
function renderRPTAdmin(){
 const s=rptAdminStatus||{},session=s.session,job=s.job;
 const secure=rptAdminSecure(),busy=rptAdminPending||!!s.busy||!!s.cooldown;
 const selected=$("rpt-admin-select").value;
 const connected=rptAdminConnected!==false&&(s.connected??rptAdminConnected??false);
 // Polling is read-only and NEVER disables a form or removes input focus.
 // Keep the password editable during another user's job/telemetry/cooldown.
 const formLocked=!!session||rptAdminPending;
 rptAdminSetDisabled("rpt-admin-select",formLocked);
 rptAdminSetDisabled("rpt-admin-password",formLocked);
 $("rpt-admin-tools").hidden=!session;
 rptAdminSetDisabled("rpt-admin-login-button",!secure||!connected||busy||!!s.reserved||!!session||!selected);
 rptAdminSetDisabled("rpt-admin-read-button",!secure||!connected||busy||!session);
 rptAdminSetDisabled("rpt-admin-write-button",!secure||!connected||busy||!session);
 rptAdminSetDisabled("rpt-admin-logout",!session||rptAdminPending||!!s.busy);
 rptAdminSetDisabled("rpt-admin-refresh",!secure||rptAdminPending||rptAdminPolling);
 show("rpt-admin-tag",session?"Administrator":"Niezalogowany");
 let state=!secure?"Wymagane zalogowane HTTPS.":rptAdminPending?"Przekazywanie żądania…":
   session?session.name+" · Sesja: "+session.seconds+" s":
   !connected?(rptAdminStatus||rptAdminConnected!==null?"Radio offline lub tryb podglądu.":"Oczekiwanie na stan radia…"):
   s.telemetry_busy?"Trwa odczyt telemetrii. Możesz wpisać hasło; zaloguj się po zakończeniu odczytu.":
   s.busy?"Trwa zdalna operacja. Możesz wpisać hasło.":
   s.reserved?"Inna sesja RPT jest aktywna. Możesz przygotować hasło, ale zaczekaj na jej zakończenie.":
   "Wybierz repeater i zaloguj się.";
 if(job)state+=" · "+job.state;
 if(s.cooldown)state+=" · Następna operacja za "+s.cooldown+" s";
 if(rptAdminStatusError)state+=" · "+rptAdminStatusError;
 show("rpt-admin-state",state);
 if(session&&[...$("rpt-admin-select").children].some(o=>o.value===session.key)&&$("rpt-admin-select").value!==session.key)$("rpt-admin-select").value=session.key;
 show("rpt-admin-response",job?.result||"");
}
async function pollRPTAdminStatus(){
 if(!rptAdminSecure()||rptAdminPolling||rptAdminPending)return;
 const epoch=rptAdminEpoch;
 rptAdminPolling=true;
 // Do not touch the login fields or buttons when simply fetching status.
 try{
  const result=await accountRequest("/api/telemetry",{admin_action:"status"});
  if(epoch===rptAdminEpoch&&!rptAdminPending){rptAdminStatus=result;rptAdminStatusError=""}
 }catch(e){
  if(epoch===rptAdminEpoch&&!rptAdminPending)
   rptAdminStatusError="Nie odświeżono stanu: "+e.message;
 }finally{rptAdminPolling=false;if(!rptAdminPending)renderRPTAdmin()}
}
async function rptAdminRequest(data){
 if(data.admin_action==="status")return pollRPTAdminStatus();
 if(rptAdminPending)return;
 ++rptAdminEpoch; // An older poll must never overwrite a submitted action.
 rptAdminPending=true;show("rpt-admin-notice","");renderRPTAdmin();
 try{
  rptAdminStatus=await accountRequest("/api/telemetry",data);
  rptAdminStatusError="";
 }catch(e){show("rpt-admin-notice",e.message)}
 finally{rptAdminPending=false;renderRPTAdmin()}
}
$("rpt-admin-refresh").onclick=pollRPTAdminStatus;
$("rpt-admin-select").onchange=()=>{
 $("rpt-admin-password").value=""; // Never reuse a password for a different RPT.
 show("rpt-admin-notice","");
 renderRPTAdmin();
};
$("rpt-admin-login").onsubmit=async e=>{
 e.preventDefault();
 if(rptAdminPending||!rptAdminSecure()||$("rpt-admin-login-button").disabled)return;
 const key=$("rpt-admin-select").value,password=$("rpt-admin-password").value;
 if(!password){show("rpt-admin-notice","Wpisz hasło administratora repeatera.");return}
 if(!window.confirm("Zalogować się do wybranego własnego RPT jako administrator?"))return;
 $("rpt-admin-password").value="";
 await rptAdminRequest({admin_action:"login",key,password,confirm:true});
};
$("rpt-admin-read").onsubmit=async e=>{
 e.preventDefault();const session=rptAdminStatus?.session;
 if(!session||$("rpt-admin-read-button").disabled)return;
 await rptAdminRequest({admin_action:"read",key:session.key,field:$("rpt-admin-read-field").value,confirm:true});
};
$("rpt-admin-write").onsubmit=async e=>{
 e.preventDefault();const session=rptAdminStatus?.session;
 if(!session||$("rpt-admin-write-button").disabled)return;
 const field=$("rpt-admin-write-field").value,value=$("rpt-admin-value").value;
 const label={name:"nazwa",advert:"lokalny ADVERT (min)",flood:"flood ADVERT (h)"}[field];
 if(!window.confirm("Zmienić ustawienie na "+session.name+" ("+session.key.slice(0,12)+")? "+label+" = "+value))return;
 await rptAdminRequest({admin_action:"write",key:session.key,field,value,confirm:true});
};
$("rpt-admin-logout").onclick=async()=>{if(!$("rpt-admin-logout").disabled)await rptAdminRequest({admin_action:"logout"})};
setInterval(()=>{
 if(currentPage==="/telemetria"&&rptAdminSecure()&&!document.hidden&&!rptAdminPending)
  pollRPTAdminStatus();
},3000);

if(currentPage==="/telemetria")enterRptPage();
loadPrefs();
