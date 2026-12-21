"use strict";
const $=id=>document.getElementById(id);
const show=(id,v)=>{$(id).textContent=v===null||v===undefined?"—":String(v)};
const fmt=(v,unit="")=>typeof v==="number"&&Number.isFinite(v)?v.toLocaleString("pl-PL",{maximumFractionDigits:3})+unit:"—";
const dur=v=>typeof v==="number"?[Math.floor(v/86400)+"d",Math.floor(v%86400/3600)+"h",Math.floor(v%3600/60)+"m"].join(" "):"—";
const when=v=>v?new Date(typeof v==="number"?v*1000:v).toLocaleString("pl-PL"):"—";
let initialized=false, ready=false, busy=false, lastJob=null, refreshing=false;
function details(id,values){const e=$(id);e.replaceChildren();for(const [k,v] of values){const dt=document.createElement("dt"),dd=document.createElement("dd");dt.textContent=k;dd.textContent=v??"—";e.append(dt,dd)}}
function rows(id,data){const e=$(id);e.replaceChildren();for(const row of data){const tr=document.createElement("tr");for(const v of row){const td=document.createElement("td");td.textContent=v??"—";tr.append(td)}e.append(tr)}}
function chart(history){
 const e=$("chart"),c=e.getContext("2d");c.clearRect(0,0,e.width,e.height);
 const samples=history.map(x=>typeof x.rssi==="number"?x.rssi:null);
 const vals=samples.filter(x=>x!==null);$("chart-empty").hidden=vals.length>0;
 if(!vals.length)return;
 const lo=Math.min(...vals)-5,hi=Math.max(...vals)+5,w=e.width-65,h=e.height-25;
 c.font="12px system-ui";c.fillStyle="#a3b2c5";c.strokeStyle="#2a3848";
 for(let i=0;i<3;i++){let y=8+h*i/2;c.beginPath();c.moveTo(48,y);c.lineTo(w+48,y);c.stroke();c.fillText(Math.round(hi-(hi-lo)*i/2),5,y+5)}
 c.strokeStyle="#78d6b7";c.lineWidth=2;c.beginPath();let active=false;
 samples.forEach((v,i)=>{if(v===null){active=false;return}const x=48+w*i/Math.max(1,samples.length-1),y=8+h*(hi-v)/(hi-lo);if(active)c.lineTo(x,y);else c.moveTo(x,y);active=true});c.stroke();
 c.fillStyle="#78d6b7";samples.forEach((v,i)=>{if(v!==null){c.beginPath();c.arc(48+w*i/Math.max(1,samples.length-1),8+h*(hi-v)/(hi-lo),3,0,Math.PI*2);c.fill()}});
}
let pathHashMode=null,pathHashDraft=false,pathHashJob=null;
function pathHashLabel(mode){return Number.isInteger(mode)&&mode>=0&&mode<=2?(mode+1)+" B ("+(mode+1)*8+" bitów)":"Niepotwierdzona"}
function controls(){
 document.querySelectorAll(".settings form button").forEach(b=>b.disabled=!ready||busy);
 const disabled=!ready||busy||pathHashMode===null;
 $("path-hash-size").disabled=disabled;
 $("path-hash-submit").disabled=disabled;
}
function renderPathHash(dev,s){
 const v=dev.path_hash_mode;
 const mode=Number.isInteger(v)&&v>=0&&v<=2?v:null;
 if(s.job?.kind==="path_hash"&&s.job.done&&pathHashJob!==s.job.id){
  pathHashJob=s.job.id;pathHashDraft=false;
 }
 if(mode===null){pathHashDraft=false;$("path-hash-size").value=""}
 else if(!pathHashDraft)$("path-hash-size").value=String(mode+1);
 pathHashMode=mode;
 const status=mode===null?"Brak potwierdzonego odczytu lub firmware bez obsługi Path Hash Size.": "Aktualnie: "+pathHashLabel(mode)+".";
 show("path-hash-state",status+(s.job?.kind==="path_hash"?" · "+(s.job.detail||s.job.state):""));
}

let sourceBusy=false,sourceRows=[];
function renderAlertSources(items){
 sourceRows=items;const list=$("sources");list.replaceChildren();
 for(const x of items){
  const tr=document.createElement("tr"),name=document.createElement("td"),strong=document.createElement("strong"),small=document.createElement("div");
  strong.textContent=x.label||x.name;small.className="small source-url";small.textContent=x.url||"Import lokalny";name.append(strong,small);tr.append(name);
  for(const value of [!x.enabled?"Wyłączone":x.failed?"Błąd źródła":x.updated?"OK":"Oczekuje na odczyt",when(x.updated),x.count??"—"]){const td=document.createElement("td");td.textContent=value;tr.append(td)}
  const actions=document.createElement("td"),toggle=document.createElement("button");toggle.type="button";toggle.className="subtle-button";toggle.textContent=x.enabled?"Wyłącz":"Włącz";toggle.disabled=sourceBusy;
  toggle.onclick=()=>sourceAction({kind:"toggle",id:x.id,enabled:!x.enabled},x.enabled?"Wyłączyć źródło i zatrzymać dalsze alerty?":"Włączyć źródło? Aktualne pasujące alerty mogą zostać nadane.");actions.append(toggle);
  if(x.custom){const del=document.createElement("button");del.type="button";del.className="subtle-button danger";del.textContent="Usuń";del.disabled=sourceBusy;del.onclick=()=>sourceAction({kind:"delete",id:x.id},"Usunąć własne źródło?");actions.append(del)}
  tr.append(actions);list.append(tr);
 }
}
async function sourceAction(data,confirmText){
 if(sourceBusy || (confirmText&&!window.confirm(confirmText)))return false;
 sourceBusy=true;renderAlertSources(sourceRows);$("source-form").querySelector("button").disabled=true;
 $("source-operation").hidden=false;$("source-progress").removeAttribute("value");show("source-result","Zapisywanie…");
 try{
  await accountRequest("/api/alert-sources",data);
  // Wait for a fresh authoritative snapshot, not an optimistic toggle.
  const r=await fetch("/api/status",{cache:"no-store",signal:AbortSignal.timeout(10000)});
  if(!r.ok)throw Error("Zapis potwierdzony, ale odczyt stanu nieudany. Odśwież panel.");
  renderAlertSources((await r.json()).sources);
  $("source-progress").value=100;show("source-result",data.kind==="add"?"Dodano wyłączone źródło. Włącz je przyciskiem w tabeli.":"Zapisano. Stan źródła odświeżony.");return true;
 }catch(err){$("source-progress").value=0;show("source-result",err.message||"Nie potwierdzono operacji. Sprawdź stan przed ponowieniem.");return false}
 finally{sourceBusy=false;renderAlertSources(sourceRows);$("source-form").querySelector("button").disabled=false}
}
$("source-form").onsubmit=async e=>{e.preventDefault();if(await sourceAction({kind:"add",name:$("source-name").value,url:$("source-url").value,format:$("source-format").value}))e.target.reset()};
function render(s){
 const i=s.info||{},stats=s.stats||{},core=stats.core||{},radio=stats.radio||{},packets=stats.packets||{},bat=stats.battery||{},dev=stats.device||{};
 if(document.getElementById("region-profile"))show("region-profile",s.region||"—");
 const state=$("state");state.className="pill "+(s.connected?"online":s.dry_run?"off":"offline");state.textContent=s.connected?((s.usb.transport||"usb").toUpperCase()+" online"):s.dry_run?"Tryb podglądu":"Radio offline";
 show("subtitle",s.port||"Oczekiwanie na radio");show("stamp","Odczyt radia: "+when(s.last_poll));
 show("uptime",dur(core.uptime_secs));show("bot-uptime","Bot: "+dur(s.uptime));show("temp",s.temperatures.length?s.temperatures.map(t=>fmt(t.celsius," °C")).join(" / "):"Brak danych");show("temp-note",s.temperature_status);
 const mv=core.battery_mv??bat.level;show("battery",typeof mv==="number"?fmt(mv/1000," V"):"—");
 show("queue",s.queue+" / "+s.limit);$("queue-bar").max=s.limit;$("queue-bar").value=s.queue;
 show("model",dev.model||"MeshCore");show("rssi",fmt(radio.last_rssi," dBm"));show("snr",fmt(radio.last_snr," dB"));show("noise",fmt(radio.noise_floor," dBm"));
 details("radio-details",[["Nazwa",i.name],["Model",dev.model],["Firmware",dev.ver],["Port",s.port],["Częstotliwość",fmt(i.radio_freq," MHz")],["Szerokość pasma",fmt(i.radio_bw," kHz")],["SF / CR",i.radio_sf!=null&&i.radio_cr!=null?i.radio_sf+" / "+i.radio_cr:"—"],["Moc TX",fmt(i.tx_power," dBm")],["Wielkość ścieżki",pathHashLabel(dev.path_hash_mode)],["Maks. moc urządzenia",fmt(i.max_tx_power," dBm")],["Reconnecty",s.reconnects],["Kolejka firmware",core.queue_len],["Błędy firmware",core.errors],["Pamięć urządzenia",bat.used_kb!=null&&bat.total_kb!=null?fmt(bat.used_kb)+" / "+fmt(bat.total_kb," kB"):"—"]]);
 details("radio-stats",[["Pakiety odebrane",packets.recv],["Pakiety wysłane",packets.sent],["Flood TX / RX",packets.flood_tx!=null?packets.flood_tx+" / "+packets.flood_rx:"—"],["Direct TX / RX",packets.direct_tx!=null?packets.direct_tx+" / "+packets.direct_rx:"—"],["Błędy odbioru",packets.recv_errors],["Czas w eterze TX",fmt(radio.tx_air_secs," s")],["Czas w eterze RX",fmt(radio.rx_air_secs," s")]]);
 rows("channels",s.channels.map(c=>[c.name,c.index,c.rx,c.tx,c.commands]));
 renderAlertSources(s.sources);
 show("intervals","Nadawanie: co najmniej "+s.tx_gap+" s · odpowiedzi: "+s.cmd_gap+" s · sprawdzanie źródeł: "+s.poll+" s");
 renderUnread(s.unread_count);renderChannels(s);renderConnection(s);renderCommands(s);renderWebPort(s);show("tls-state",location.protocol==="https:"?"HTTPS aktywny · szyfrowane połączenie z panelem.":"HTTP bez szyfrowania · konfiguracja HTTPS w instrukcji.");if(s.gateway_enabled)show("web-port-current","Port LAN "+s.web_port+" · brama internetowa aktywna");if(typeof renderRepeaters==="function")renderRepeaters(s);chart(s.history);show("job",s.job?s.job.kind+": "+s.job.state:"Brak zmian");
 busy=!!(s.job&&["oczekuje","wykonywanie"].includes(s.job.state));ready=s.connected&&!s.dry_run&&!s.usb.reconnect_requested;renderPathHash(dev,s);controls();
 if(!ready)initialized=false;
 if(s.job&&!busy&&lastJob!==s.job.time){initialized=false;lastJob=s.job.time;}
 if(!initialized&&ready){for(const [k,v] of Object.entries({name:i.name,power:i.tx_power,freq:i.radio_freq,bw:i.radio_bw,sf:i.radio_sf,cr:i.radio_cr}))if(v!=null)$(k).value=v;initialized=true}
 if(i.max_tx_power!=null)$("power").max=Math.min(22,i.max_tx_power);
}
async function refresh(){if(refreshing)return;refreshing=true;try{const r=await fetch("/api/status",{cache:"no-store",signal:AbortSignal.timeout(10000)});if(r.status===401){location.replace("/login");return;}if(!r.ok)throw Error();render(await r.json())}catch{ready=false;channelReady=false;controls();$("scan-slots").disabled=true;$("usb-scan").disabled=true;$("usb-reconnect").disabled=true;$("manual-form").querySelector("button").disabled=true;$("channel-submit").disabled=true;show("state","Brak połączenia z panelem");$("state").className="pill offline";show("stamp","Dane nieaktualne — utracono połączenie");if(channelSubmitting||channelJobId)channelProgress("Oczekiwanie na połączenie",null,"Nie udało się odczytać wyniku. Nie ponawiaj operacji w ciemno.","pending")}finally{refreshing=false}}
async function change(data,confirmation="Zastosować zmianę na fizycznym radiu?"){if(!ready||busy)return;if(!window.confirm(confirmation))return;busy=true;controls();show("result","Wysyłanie żądania…");try{const r=await fetch("/api/change",{method:"POST",headers:{"Content-Type":"application/json","X-Panel-Request":"1"},body:JSON.stringify({...data,confirm:true})});const j=await r.json();show("result",r.ok?"Przyjęto żądanie. Sprawdź potwierdzenie odczytem powyżej.":j.error);await refresh()}catch{show("result","Nie potwierdzono żądania. Sprawdź aktualne ustawienia przed ponowieniem.");await refresh()}}
$("name-form").onsubmit=e=>{e.preventDefault();change({kind:"name",name:$("name").value})};
$("power-form").onsubmit=e=>{e.preventDefault();change({kind:"power",power:$("power").valueAsNumber})};
$("radio-form").onsubmit=e=>{e.preventDefault();change({kind:"radio",freq:$("freq").valueAsNumber,bw:Number($("bw").value),sf:$("sf").valueAsNumber,cr:$("cr").valueAsNumber})};
$("path-hash-size").onchange=()=>{pathHashDraft=true};
$("path-hash-form").onsubmit=e=>{
 e.preventDefault();
 const value=Number($("path-hash-size").value);
 if(pathHashMode===null||![1,2,3].includes(value)||$("path-hash-submit").disabled)return;
 return change({kind:"path_hash",bytes:value},"Ustawić Path Hash Size na "+value+" B w lokalnym radiu? Starsze repeatery mogą nie przekazywać pakietów 2/3-bajtowych.");
};
controls();

async function accountRequest(path,data){
 const r=await fetch(path,{method:"POST",signal:AbortSignal.timeout(12000),headers:{"Content-Type":"application/json","X-Panel-Request":"1"},body:JSON.stringify(data)});
 const j=await r.json();if(!r.ok)throw Error(j.error||"Błąd żądania");return j;
}
$("logout").onclick=async()=>{try{await accountRequest("/api/logout",{});location.replace("/")}catch{show("state","Nie potwierdzono wylogowania")}};
$("account-form").onsubmit=async e=>{
 e.preventDefault();const button=e.target.querySelector("button");button.disabled=true;
 try{const result=await accountRequest("/api/password",{otp:$("account-otp")?.value||"",old:$("old-password").value,password:$("new-password").value,confirm:$("confirm-password").value});if(result.reauth){location.replace("/login");return;}e.target.reset();show("account-result","Hasło zmienione. Pozostałe sesje zostały wylogowane.")}
 catch(err){show("account-result",err.message)}finally{button.disabled=false}
};

const policyNames={all:"Alerty regionalne",local:"Wybrany obszar lokalny",test:"Bez alertów (test)",manual:"Bez alertów",emergency:"Emergency"};
let channelReady=false,channelBusy=false,manualBusy=false,channelSubmitting=false,channelJobId=null,channelReload=false,channelLocalError=false;
let editingChannel=null, editorChannels=[], editorOptions=[], pickerInitialized=false;
function selectedCommands(){
 return Array.from($("channel-command-list").querySelectorAll("input:checked"),x=>x.value);
}
function commandCount(){show("channel-command-count",selectedCommands().length+" / "+editorOptions.length+" komend")}
function setCommandSelection(keys){
 for(const el of $("channel-command-list").querySelectorAll("input"))el.checked=keys.includes(el.value);
 commandCount();
}
function renderEditorOptions(s){
 editorChannels=s.channels;
 if(!pickerInitialized){
  editorOptions=s.command_options||[];
  const list=$("channel-command-list");
  for(const item of editorOptions){
   const label=document.createElement("label"),input=document.createElement("input"),text=document.createElement("span");
   input.type="checkbox";input.value=item.key;input.onchange=commandCount;
   const name=document.createElement("strong"),desc=document.createElement("small");
   name.textContent=item.command;desc.textContent=item.description;text.append(name,desc);label.append(input,text);list.append(label);
  }
  pickerInitialized=true;commandCount();
 }
 const select=$("command-copy"),old=select.value;
 select.replaceChildren();const blank=document.createElement("option");blank.value="";blank.textContent="Wybierz kanał";select.append(blank);
 for(const r of editorChannels){if(r.policy==="emergency")continue;const op=document.createElement("option");op.value=r.index;op.textContent=r.name;select.append(op)}
 if(editorChannels.some(r=>String(r.index)===old))select.value=old;
}
function editChannel(r){
 if(channelBusy)return;
 editingChannel=r.index;
 $("channel-index").value=r.index;$("channel-index").readOnly=true;
 $("channel-name").value=r.name;$("channel-name").readOnly=true;
 $("channel-policy").value=r.policy;
 setCommandSelection(r.available_commands.map(x=>x.key));
 show("channel-form-title","Edycja: "+r.name);show("channel-submit","Zapisz zmiany");$("channel-cancel").hidden=false;
 $("channel-submit").disabled=false;
 $("add-channel").scrollIntoView?.({behavior:"smooth",block:"start"});
}
function resetEditor(){
 editingChannel=null;$("channel-index").readOnly=false;$("channel-name").readOnly=false;
 $("channel-index").value="";$("channel-name").value="";$("channel-policy").value="manual";setCommandSelection([]);
 show("channel-form-title","Nowy kanał");show("channel-submit","Dodaj kanał");$("channel-cancel").hidden=true;
 $("channel-submit").disabled=!channelReady||channelBusy;
}
$("channel-cancel").onclick=resetEditor;
$("command-all").onclick=()=>setCommandSelection(editorOptions.map(x=>x.key));
$("command-none").onclick=()=>setCommandSelection([]);
$("command-copy-apply").onclick=()=>{const r=editorChannels.find(x=>String(x.index)===$("command-copy").value);if(r)setCommandSelection(r.available_commands.map(x=>x.key))};
function renderUnread(count){const badge=$("unread-badge");badge.hidden=!count;badge.textContent=count>999?"999+":String(count||0)}
function renderChannels(s){
 channelReady=s.connected&&!s.dry_run&&!s.usb.reconnect_requested;
 channelBusy=channelSubmitting||channelReload||!!(s.job&&["oczekuje","wykonywanie"].includes(s.job.state));
 renderChannelJob(s.job);renderEditorOptions(s);
 show("public-status",s.public_rx?"Public: odbiór aktywny · nadawanie zablokowane":"Public: oczekiwanie na potwierdzenie slotu 0 · nadawanie zablokowane");
 $("scan-slots").disabled=!channelReady||channelBusy;
 $("channel-submit").disabled=channelBusy||(!channelReady&&editingChannel===null);
 $("manual-form").querySelector("button").disabled=!channelReady||manualBusy||s.manual_pending>=20;
 show("manual-count","Kolejka "+s.manual_pending+" / 20");
 const active=$("active-routes");active.replaceChildren();
 for(const r of s.channels){
  const tr=document.createElement("tr");for(const v of [r.index,r.name,r.read_only?"Tylko odbiór":policyNames[r.policy]||r.policy,r.available_commands.length+" komend"]){const td=document.createElement("td");td.textContent=v;tr.append(td);}
  const td=document.createElement("td"),button=document.createElement("button");button.type="button";button.className="subtle-button";button.textContent="Wyłącz";button.disabled=channelBusy;button.onclick=()=>channelAction({kind:"remove",index:r.index},"Wyłączyć "+r.name+" z nadawania bota?");if(!r.read_only&&r.policy!=="emergency"&&r.name.toLowerCase()!=="#emergency"){const edit=document.createElement("button");edit.type="button";edit.className="subtle-button";edit.textContent="Edytuj";edit.disabled=channelBusy;edit.onclick=()=>editChannel(r);td.append(edit)}td.append(button);tr.append(td);active.append(tr);
 }
 const slots=$("radio-slots");slots.replaceChildren();
 for(const x of s.slots){const tr=document.createElement("tr"),a=document.createElement("td"),b=document.createElement("td"),d=document.createElement("td");a.textContent=x.index;b.textContent=x.name===null?"Niedostępny":x.name||"Wolny";if(x.index!==0&&String(x.name).toLowerCase()!=="public"&&x.name!==null&&!s.channels.some(r=>r.index===x.index)){const btn=document.createElement("button");btn.type="button";btn.className="subtle-button";btn.textContent="Wybierz";btn.disabled=channelBusy||!channelReady;btn.onclick=()=>{if(editingChannel!==null)resetEditor();$("channel-index").value=x.index;$("channel-name").value=x.name;$("channel-name").focus()};d.append(btn)}tr.append(a,b,d);slots.append(tr)}
 const select=$("manual-channel"),prev=select.value;
 const options=s.channels.filter(r=>!r.read_only&&r.index!==0&&r.name.toLowerCase()!=="public"&&r.policy!=="emergency"&&r.name.toLowerCase()!=="#emergency");
 select.replaceChildren();for(const r of options){const op=document.createElement("option");op.value=r.index;op.textContent=r.name;select.append(op)}
 if(options.some(r=>String(r.index)===prev))select.value=prev;
 if(!options.length)$("manual-form").querySelector("button").disabled=true;
 rows("manual-history",s.manual_messages.slice().reverse().map(x=>[when(x.time),x.channel,x.state,x.sent]));
}
function channelProgress(title,progress,detail,state){
 const box=$("channel-operation"),bar=$("channel-progress");box.hidden=false;box.dataset.state=state;
 show("channel-stage",title);show("channel-percent",progress===null?"":progress+"%");show("channel-result",detail);
 if(progress===null)bar.removeAttribute("value");else bar.value=progress;
}
function renderChannelJob(job){
 if(channelSubmitting||channelReload||channelLocalError)return;
 if(!job||!job.kind.startsWith("channel_")){
  if(channelJobId){channelJobId=null;channelProgress("Nieznany wynik",100,"Operacja nie jest już widoczna. Sprawdź listę kanałów.","error")}
  return;
 }
 if(channelJobId&&job.id!==channelJobId){channelJobId=null;channelProgress("Nieznany wynik",100,"Inna operacja zastąpiła wynik. Sprawdź listę kanałów.","error");return}
 if(!job.done){channelProgress("Operacja w toku",job.progress??10,job.detail||job.state,"pending");return}
 const reload=job.ok&&channelJobId===job.id&&["channel_add","channel_remove","channel_edit"].includes(job.kind)&&currentPage==="/kanaly";
 channelJobId=null;
 channelProgress(job.ok?"Zakończono":"Nie udało się",100,job.state+(reload?" — przeładowanie strony…":job.ok?" — lista odświeżona.":""),job.ok?"success":"error");
 if(reload){channelReload=true;setTimeout(()=>{if(currentPage==="/kanaly")location.reload();else channelReload=false},1200)}
}
async function channelAction(data,prompt){
 if(channelBusy||channelSubmitting||channelReload)return;
 if(!["remove","edit"].includes(data.kind)&&!channelReady)return;
 if(prompt&&!window.confirm(prompt))return;
 channelSubmitting=true;channelBusy=true;channelLocalError=false;channelJobId=null;
 $("channel-submit").disabled=true;$("scan-slots").disabled=true;
 $("active-routes").querySelectorAll("button").forEach(b=>b.disabled=true);
 channelProgress("Wysyłanie żądania",5,"Przekazywanie operacji do bota…","pending");
 try{
  const result=await accountRequest("/api/channel",{...data,confirm:true});
  channelJobId=result.id;channelSubmitting=false;renderChannelJob(result);
 }catch(err){
  channelSubmitting=false;channelLocalError=true;
  channelProgress("Nie udało się",100,err.message||"Nie potwierdzono operacji. Sprawdź aktualną listę.","error");
 }finally{await refresh()}
}
$("scan-slots").onclick=()=>channelAction({kind:"scan"});
$("add-channel").onsubmit=e=>{
 e.preventDefault();const keys=selectedCommands(),policy=$("channel-policy").value;
 channelAction({kind:editingChannel===null?"add":"edit",index:$("channel-index").valueAsNumber,name:$("channel-name").value,policy,commands:keys.length>0,command_keys:keys},
 (editingChannel===null?"Aktywować kanał?":"Zapisać ustawienia kanału?")+(["all","local"].includes(policy)?" Automatyczne alerty mogą zostać nadane.":""));
};
$("manual-text").oninput=()=>show("manual-length",new TextEncoder().encode($("manual-text").value).length+" / 350 bajtów UTF-8");
$("manual-form").onsubmit=async e=>{e.preventDefault();if(manualBusy)return;if(!channelReady){show("manual-result","Radio nie jest gotowe.");return}show("manual-result","Przekazywanie wiadomości…");manualBusy=true;$("manual-form").querySelector("button").disabled=true;try{const job=await accountRequest("/api/message",{index:Number($("manual-channel").value),text:$("manual-text").value,confirm:true});$("manual-text").value="";show("manual-length","0 / 350 bajtów UTF-8");show("manual-result","Dodano do kolejki: "+job.id+". Sprawdź status nadawania.");}catch(err){show("manual-result",err.message)}finally{manualBusy=false;await refresh()}};


let commandChannels=[];
function showCommands(){
 const c=commandChannels.find(r=>String(r.index)===$("command-channel").value);
 const a=c?.available_commands||[];
 show("command-count",a.length+" komend");show("command-note",c?(a.length?"Dostępne komendy na "+c.name:"Komendy wyłączone na "+c.name):"Brak aktywnych kanałów");
 rows("command-table",a.map(x=>[x.command,x.description]));
}
function renderCommands(s){
 commandChannels=s.channels;
 const select=$("command-channel"),prev=select.value;
 select.replaceChildren();for(const r of commandChannels){const op=document.createElement("option");op.value=r.index;op.textContent=r.name+" ("+r.available_commands.length+")";select.append(op)}
 if(commandChannels.some(r=>String(r.index)===prev))select.value=prev;showCommands();
}
$("command-channel").onchange=showCommands;
function renderConnection(s){
 const u=s.usb;show("transport-type",({ble:"Bluetooth Low Energy",tcp:"TCP (LAN/VPN)",usb:"USB"})[u.transport]||"—");
 details("connection-details",[["Protokół",u.protocol],["Stan",s.dry_run?"Tryb podglądu (bez połączenia)":u.state],["Adres / port",s.port||u.selection],["Wybór",u.selection],["Prędkość USB",fmt(u.baud," baud")],["Adaptery Bluetooth",u.adapters.join(", ")||"Brak widocznych adapterów"],["PIN BLE",u.transport==="ble"?(u.pairing_pin_configured?"Ustawiony":"Nieustawiony"):"—"],["Czas połączenia",dur(u.connected_seconds)],["Ostatni błąd",u.last_error],["Odczyt portów",when(u.scan_at)]]);
 rows("usb-ports",u.ports.map(x=>[x.port,[x.manufacturer,x.description].filter(Boolean).join(" "),x.kind,x.by_id.join(", ")]));
 $("usb-scan").disabled=false;$("usb-reconnect").disabled=!s.connected||s.dry_run||u.reconnect_requested||!!(s.job&&["oczekuje","wykonywanie"].includes(s.job.state));
}
$("usb-scan").onclick=async()=>{try{const r=await accountRequest("/api/usb",{kind:"scan"});show("usb-result",r.status);await refresh()}catch(e){show("usb-result",e.message)}};
$("usb-reconnect").onclick=async()=>{if(!window.confirm("Ponownie połączyć radio? Oczekujące własne wiadomości zostaną anulowane."))return;try{const r=await accountRequest("/api/usb",{kind:"reconnect",confirm:true});show("usb-result",r.status);await refresh()}catch(e){show("usb-result",e.message)}};


let portBusy=false,portInitialized=false;
function renderWebPort(s){
 show("web-port-current",s.web_port?"Port "+s.web_port:"—");
 if(!portInitialized&&s.web_port){$("web-port").value=s.web_port;portInitialized=true}
 if(s.web_port_error&&!portBusy){$("port-operation").hidden=false;$("port-operation").dataset.state="error";show("port-result",s.web_port_error)}
}
$("web-port-form").onsubmit=async e=>{
 e.preventDefault();if(portBusy)return;
 const port=$("web-port").valueAsNumber;
 if(!window.confirm("Zmienić port panelu WWW na "+port+"?"))return;
 const box=$("port-operation"),bar=$("port-progress"),button=e.target.querySelector("button");
 portBusy=true;button.disabled=true;box.hidden=false;box.dataset.state="pending";bar.removeAttribute("value");show("port-result","Sprawdzanie i zapisywanie portu…");
 try{
  const r=await accountRequest("/api/web-port",{port,confirm:true});
  bar.value=100;box.dataset.state="success";
  if(!r.changed){show("port-result","Panel już używa tego portu.");portBusy=false;button.disabled=false;return}
  const target=new URL(location.href);target.port=String(r.port);
  show("port-result","Port zapisany. Przejście na "+target.origin+" za 2 sekundy…");
  setTimeout(()=>location.assign(target.href),2000);
 }catch(err){bar.value=100;box.dataset.state="error";show("port-result",err.message+" — jeżeli połączenie zanikło, sprawdź również nowy adres.");portBusy=false;button.disabled=false}
};

// The menu is the single client-side source of route names and titles.
const pageLinks=Array.from(document.querySelectorAll("[data-page]"));
const pageViews=Array.from(document.querySelectorAll("[data-view]"));
const viewPaths=new Set(pageViews.map(view=>view.dataset.view));
const pageTitles=new Map(pageLinks.filter(link=>viewPaths.has(link.dataset.page)).map(link=>[link.dataset.page,link.dataset.title||link.textContent.trim()]));
let currentPage="/admin",messagesBefore=0,olderBefore=0,historyRun=0,historyTimer=null,visibleUnread=[],readBusy=false;
const isChatPage=()=>["/wiadomosci","/historia"].includes(currentPage);
function setPage(path,writeHistory=false){
 if(path==="/"||!pageTitles.has(path))path="/admin";
 currentPage=path;
 if(path!=="/ustawienia"&&typeof cancelAppearancePreview==="function")cancelAppearancePreview();
 if(path!=="/telemetria"&&typeof closeTelemetryZoom==="function")closeTelemetryZoom();
 if(writeHistory && location.pathname!==path)history.pushState(null,"",path);
 for(const p of pageViews)p.hidden=p.dataset.view!==path;
 for(const a of pageLinks){if(a.dataset.page===path)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current")}
 show("page-title",pageTitles.get(path)||"Pulpit");
 document.title=(pageTitles.get(path)||"Pulpit")+" — MeshAlertHub";
 if(isChatPage()){
  $(path==="/historia"?"archive-host":"inbox-host").append($("chat-panel"));
  show("chat-heading",path==="/historia"?"Archiwum czatów":"Skrzynka wiadomości");
  $("history-unread").checked=path==="/wiadomosci";$("history-direction").value="";
  messagesBefore=0;olderBefore=0;visibleUnread=[];$("history-read-visible").disabled=true;
  $("message-list").replaceChildren();show("history-read-result","");loadMessages();
 }
 if(path==="/radio")refresh();
 if(path==="/telemetria"){if(typeof enterRptPage==="function")enterRptPage();if(typeof loadCharts==="function")loadCharts();}
 if(path==="/logi")loadJournal();
}
for(const a of pageLinks)a.addEventListener("click",e=>{if(e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.button!==0)return;e.preventDefault();setPage(a.dataset.page,true);window.scrollTo(0,0)});
window.addEventListener("popstate",()=>setPage(location.pathname));
function drawMessages(data){
 const sel=$("history-channel"),old=sel.value;
 sel.replaceChildren();const all=document.createElement("option");all.value="";all.textContent="Wszystkie kanały";sel.append(all);
 for(const channel of data.channels){const o=document.createElement("option");o.value=channel;o.textContent=channel;sel.append(o)}
 if(data.channels.includes(old))sel.value=old;
 show("history-status",data.enabled?"Historia lokalna":"Wyłączona");
 renderUnread(data.unread_count);
 visibleUnread=data.items.filter(m=>m.direction==="rx"&&m.read_at==null).map(m=>m.id);$("history-read-visible").disabled=readBusy||!visibleUnread.length;
 show("history-info",data.enabled?(data.write_error?"Błąd zapisu historii. ":"")+"Ostatnie "+data.days+" dni"+(data.limit?" · maks. "+data.limit+" wpisów":"")+" · Nieprzeczytane: "+data.unread_count+" · "+(messagesBefore?"starsza strona":"najnowsze"):"Zapisywanie historii wyłączone w konfiguracji.");
 const list=$("message-list"),fragment=document.createDocumentFragment();
 if(!data.items.length){const empty=document.createElement("p");empty.className="message-empty";empty.textContent=data.enabled?"Brak wiadomości pasujących do filtrów.":"Historia jest wyłączona.";fragment.append(empty)}
 for(const m of data.items){
  const entry=document.createElement("article");entry.className="message-entry "+(m.direction==="tx"?"tx":"rx");
  const meta=document.createElement("div");meta.className="message-meta";
  const sender=document.createElement("strong");sender.textContent=m.sender||"Nadawca nieznany";
  const ch=document.createElement("span");ch.textContent=m.channel;
  const time=document.createElement("time");time.textContent=when(m.received);
  const direction=document.createElement("span");direction.textContent=m.direction==="tx"?"Radio przyjęło":"Odebrano";
  meta.append(sender,ch,time,direction);
  if(m.direction==="rx"){const mark=document.createElement("span");mark.textContent=m.read_at==null?"Nowa":"Przeczytana";mark.className=m.read_at==null?"unread-tag":"";meta.append(mark)}
  const p=document.createElement("p");p.textContent=m.text;entry.append(meta,p);
  if(m.direction==="rx"){const sig=document.createElement("div");sig.className="message-signal";sig.textContent="RSSI "+fmt(m.rssi," dBm")+" · SNR "+fmt(m.snr," dB")+" · Hops "+(m.hops??"—");entry.append(sig);
   if(m.read_at==null){const btn=document.createElement("button");btn.type="button";btn.className="subtle-button mark-read";btn.textContent="Oznacz jako przeczytaną";btn.disabled=readBusy;btn.onclick=()=>markRead([m.id]);entry.append(btn)}
  }
  fragment.append(entry);
 }
 list.replaceChildren(fragment);
 olderBefore=data.items.length?data.items[data.items.length-1].id:0;
 $("history-older").disabled=!data.has_more||!olderBefore;$("history-newest").disabled=!messagesBefore;
}
async function loadMessages(){
 if(!isChatPage())return;
 const seq=++historyRun,query=new URLSearchParams();
 for(const [key,id] of [["channel","history-channel"],["direction","history-direction"],["search","history-search"]]){const value=$(id).value;if(value)query.set(key,value)}
 if(messagesBefore)query.set("before",String(messagesBefore));
 if($("history-unread").checked)query.set("unread","1");
 try{const r=await fetch("/api/messages?"+query.toString(),{cache:"no-store",signal:AbortSignal.timeout(10000)});if(r.status===401){location.replace("/login");return}if(!r.ok)throw Error();const data=await r.json();if(seq===historyRun&&isChatPage())drawMessages(data)}
 catch{if(seq===historyRun)show("history-info","Nie udało się odczytać historii — wyświetlone dane mogą być nieaktualne.")}
}
for(const id of ["history-channel","history-direction","history-unread"])$(id).onchange=()=>{messagesBefore=0;loadMessages()};
$("history-search").oninput=()=>{clearTimeout(historyTimer);historyTimer=setTimeout(()=>{messagesBefore=0;loadMessages()},250)};
async function markRead(ids){
 if(readBusy||!ids.length)return;readBusy=true;$("history-read-visible").disabled=true;
 try{await accountRequest("/api/messages/read",{ids});show("history-read-result","Oznaczono jako przeczytane — wiadomości pozostają w Historii czatów.");}
 catch(e){show("history-read-result",e.message)}
 finally{readBusy=false;await loadMessages();await refresh()}
}
$("history-read-visible").onclick=()=>markRead(visibleUnread.slice());
$("history-refresh").onclick=()=>loadMessages();
$("history-newest").onclick=()=>{messagesBefore=0;loadMessages()};
$("history-older").onclick=()=>{if(olderBefore){messagesBefore=olderBefore;loadMessages()}};
$("history-clear").onclick=async()=>{if(!window.confirm("Usunąć całą lokalną historię wiadomości? Nie usuwa to bazy alertów ani wiadomości z cudzych urządzeń."))return;try{await accountRequest("/api/messages/clear",{confirm:true});show("history-clear-result","Historia lokalna została usunięta.");messagesBefore=0}catch(e){show("history-clear-result",e.message)}};
let journalPaused=false,journalLoading=false,journalEntries=[];
function drawJournal(){
 const level=$("journal-level").value,search=$("journal-search").value.toLocaleLowerCase("pl-PL"),target=$("journal-output");const labels=["EMERG","ALERT","CRIT","ERROR","WARN","NOTICE","INFO","DEBUG"];
 const rows=journalEntries.filter(r=>(level==="all"||r.priority<=(level==="error"?3:4))&&String(r.message).toLocaleLowerCase("pl-PL").includes(search));
 target.textContent=rows.map(r=>when(r.timestamp)+" ["+(labels[r.priority]||"?")+"] "+r.message).join("\n")||"Brak pasujących wpisów";
 if($("journal-scroll").checked)target.scrollTop=target.scrollHeight;
}
async function loadJournal(force=false){
 if(currentPage!=="/logi"||journalLoading||(journalPaused&&!force))return;
 journalLoading=true;try{
 const r=await fetch("/api/journal",{cache:"no-store",signal:AbortSignal.timeout(8000)});
 if(r.status===401){location.replace("/login");return}
 if(!r.ok)throw Error();
 const data=await r.json();journalEntries=data.entries||[];drawJournal();
 show("journal-status",data.available?(journalPaused?"Wstrzymano":"Na żywo"):"Niedostępny");
 show("journal-note",data.available?"Ostatnie "+journalEntries.length+" wpisów · "+when(data.updated_at):"Czytnik journald niedostępny. Sprawdź usługę mesh-alert-hub-journal.");
 }catch{show("journal-status","Błąd odczytu");show("journal-note","Nie udało się pobrać logów. Wyświetlone wpisy mogą być nieaktualne.")}
 finally{journalLoading=false}
}
$("journal-level").onchange=drawJournal;$("journal-search").oninput=drawJournal;
$("journal-pause").onclick=()=>{journalPaused=!journalPaused;show("journal-pause",journalPaused?"Wznów":"Wstrzymaj");show("journal-status",journalPaused?"Wstrzymano":"Odczyt…");if(!journalPaused)loadJournal(true)};
$("journal-refresh").onclick=()=>loadJournal(true);
setInterval(()=>loadJournal(),3000);
setPage(location.pathname);
refresh();setInterval(()=>{if(!portBusy)refresh();if(!messagesBefore)loadMessages()},5000);
setInterval(()=>{if(!portBusy&&(channelSubmitting||channelJobId||channelBusy))refresh()},1000);
