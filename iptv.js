"use strict";
(()=>{
 const e=id=>document.getElementById(id);
 const video=e("iptv-video");
 const status=x=>{e("iptv-player-state").textContent=x};
 const notice=x=>{e("iptv-player-result").textContent=x};
 const imp=x=>{e("iptv-import-result").textContent=x};
 let tvhToken=null;
 const tvhPlaylist="http://192.168.88.39:9981/playlist/channels";
 let data={name:"",channels:[]},selected=null,engine=null,serial=0,page=0,loaded=false,busy=false;
 const pageSize=60, scripts=new Map();
 const onPage=()=>location.pathname==="/iptv";
 function savedId(){try{return localStorage.getItem("alertbot-iptv-channel")||""}catch{return ""}}
 function remember(id){try{localStorage.setItem("alertbot-iptv-channel",id||"")}catch{}}
 async function request(url,body){
  const res=await fetch(url,{cache:"no-store",...(body===undefined?{}:{method:"POST",headers:{"X-Panel-Request":"1","Content-Type":"application/json"},body:JSON.stringify(body)}),signal:AbortSignal.timeout(25000)});
  if(res.status===401){location.replace("/login");throw Error("Zaloguj się ponownie.")}
  const j=await res.json();if(!res.ok)throw Error(j.error||"Nie udało się wykonać operacji.");return j;
 }
 function loadScript(path,global){
  if(window[global])return Promise.resolve(window[global]);
  if(!scripts.has(path))scripts.set(path,new Promise((resolve,reject)=>{
    const script=document.createElement("script");script.src=path;script.onload=()=>window[global]?resolve(window[global]):reject(Error("Brak biblioteki odtwarzacza."));
    script.onerror=()=>reject(Error("Nie udało się wczytać biblioteki odtwarzacza."));document.head.append(script);
  }).catch(err=>{scripts.delete(path);throw err}));
  return scripts.get(path);
 }
 function stopRemote(t){
  if(t)fetch("/api/iptv/tvh/stop",{method:"POST",headers:{"X-Panel-Request":"1","Content-Type":"application/json"},body:JSON.stringify({token:t}),cache:"no-store",keepalive:true}).catch(()=>{});
 }
 function stopPlayer(){
  serial++;const t=tvhToken;tvhToken=null;stopRemote(t);
  if(engine){try{engine.destroy()}catch{}engine=null}
  video.pause();video.removeAttribute("src");video.load();
  e("iptv-idle").hidden=false;e("iptv-stop").disabled=true;
  status("Gotowy");
 }
 function showSelection(item,rememberSelection=true){
  selected=item||null;
  if(item&&item.kind!=="tvh"&&e("iptv-format").value==="tvh-h264")e("iptv-format").value="auto";
  if(rememberSelection)remember(item?.id);
  e("iptv-current").textContent=item?.name||"Wybierz kanał";
  e("iptv-current-group").textContent=item?.group||"—";
  e("iptv-play").disabled=!item;
  renderList();
 }
 function failed(token,message){
  if(token!==serial)return;
  stopPlayer();status("Błąd odtwarzania");notice(message);
 }
 function playVideo(token,play=()=>video.play()){
  if(token!==serial)return;
  Promise.resolve().then(play).catch(()=>{
   if(token===serial){status("Naciśnij Play");notice("Jeśli przeglądarka zablokowała automatyczne odtwarzanie, naciśnij Play na ekranie wideo.")}
  });
 }
 function formatOf(item,choice){return choice!=="auto"&&choice!=="tvh-h264"?choice:item.kind==="auto"?"ts":item.kind}
 async function loadHls(url,token,tvh=false){
  if(token!==serial)return;
  if(video.canPlayType("application/vnd.apple.mpegurl")){video.src=url;playVideo(token);return}
  const Hls=await loadScript("/assets/hls.min.js?v=1.7.5","Hls");
  if(token!==serial)return;
  if(!Hls.isSupported())throw Error("Ta przeglądarka nie obsługuje HLS/MSE.");
  const hls=new Hls({enableWorker:false,debug:false,backBufferLength:20,maxBufferLength:15});engine=hls;
  hls.on(Hls.Events.MANIFEST_PARSED,()=>playVideo(token));
  hls.on(Hls.Events.ERROR,(_,error)=>{if(error.fatal)failed(token,tvh?"Błąd HLS z Tvheadend. Spróbuj trybu H.264 / AAC lub sprawdź połączenie WireGuard.":"Nie udało się odtworzyć HLS. Możliwe: CORS, wygasły adres, brak dostępu lub nieobsługiwany kodek.")});
  hls.loadSource(url);hls.attachMedia(video);
 }
 async function playTvh(item,token){
  if(location.protocol!=="https:")throw Error("Odtwarzanie Tvheadend wymaga zalogowania przez HTTPS.");
  const r=await request("/api/iptv/tvh/start",{id:item.id,mode:e("iptv-format").value==="tvh-h264"?"h264":"copy"});
  if(token!==serial){stopRemote(r.token);return}
  tvhToken=r.token;
  status("Tvheadend · przygotowanie HLS…");
  const query="?token="+encodeURIComponent(r.token);
  for(let i=0;i<45;i++){
   if(token!==serial)return;
   const j=await request("/api/iptv/tvh/state"+query);
   if(token!==serial)return;
   if(j.error||j.done)throw Error(j.error||"Transmisja zakończona.");
   if(j.ready){await loadHls("/api/iptv/tvh/manifest"+query,token,true);return}
   await new Promise(resolve=>setTimeout(resolve,1000));
  }
  throw Error("Brak segmentów HLS. Sprawdź sygnał TV, tunel WireGuard lub tryb H.264.");
 }
 async function play(){
  if(!selected)return;
  stopPlayer();const token=serial,item=selected;
  if(item.kind!=="tvh"&&location.protocol==="https:"&&new URL(item.url).protocol!=="https:"){
    status("HTTP niedozwolone");notice("Dostawca używa HTTP. Strona HTTPS nie może bezpiecznie odtworzyć tego strumienia. Użyj adresu HTTPS od dostawcy lub zewnętrznego odtwarzacza.");return;
  }
  e("player-audio")?.pause();e("iptv-idle").hidden=true;e("iptv-stop").disabled=false;
  status("Łączenie…");notice("");
  const format=formatOf(item,e("iptv-format").value);
  try{
   if(item.kind==="tvh"){await playTvh(item,token);return}
   if(format==="hls"){
    await loadHls(item.url,token);
   }else if(format==="ts"){
    const m=await loadScript("/assets/mpegts.js?v=1.8.2","mpegts");
    if(token!==serial)return;
    if(!m.getFeatureList().mseLivePlayback)throw Error("Ta przeglądarka nie obsługuje MPEG-TS przez MSE. Wybierz HLS, jeśli dostawca je udostępnia.");
    const player=m.createPlayer({type:"mse",isLive:true,url:item.url,cors:true,withCredentials:false},{enableWorker:false,enableStashBuffer:true,autoCleanupSourceBuffer:true,autoCleanupMaxBackwardDuration:45,autoCleanupMinBackwardDuration:15});
    engine=player;player.on(m.Events.ERROR,()=>failed(token,"Nie udało się odtworzyć MPEG-TS. Sprawdź HTTPS, CORS i kodek; możesz zmienić format na HLS."));
    player.attachMediaElement(video);player.load();playVideo(token,()=>player.play());
   }else{video.src=item.url;playVideo(token)}
  }catch(err){failed(token,err.message||"Nie udało się uruchomić odtwarzacza.")}
 }
 function filter(){
  const q=e("iptv-search").value.trim().toLocaleLowerCase("pl"),g=e("iptv-group").value;
  return data.channels.filter(c=>(!g||c.group===g)&&(!q||(c.name+" "+c.group).toLocaleLowerCase("pl").includes(q)));
 }
 function renderList(){
  const matches=filter(),last=Math.max(0,Math.ceil(matches.length/pageSize)-1);page=Math.min(page,last);
  const el=e("iptv-list");el.replaceChildren();e("iptv-count").textContent=matches.length+" / "+data.channels.length;
  e("iptv-page").textContent=matches.length?(page+1)+" / "+(last+1):"—";
  e("iptv-prev").disabled=page===0;e("iptv-next").disabled=page>=last;
  for(const item of matches.slice(page*pageSize,(page+1)*pageSize)){
   const b=document.createElement("button"),title=document.createElement("strong"),small=document.createElement("small");
   b.className="iptv-channel";b.type="button";b.setAttribute("aria-current",String(selected?.id===item.id));
   title.textContent=item.name;small.textContent=item.group+" · "+({hls:"HLS",ts:"TS",native:"Wideo",auto:"Auto",tvh:"TVH · HLS"}[item.kind]||"Auto");
   b.append(title,small);b.onclick=()=>{showSelection(item);play()};el.append(b);
  }
  if(!matches.length){const p=document.createElement("p");p.className="iptv-empty";p.textContent=data.channels.length?"Brak pasujących kanałów.":"Dodaj playlistę M3U, aby wyświetlić kanały.";el.append(p)}
 }
 function setData(value){
  data=value;data.channels=Array.isArray(value.channels)?value.channels:[];page=0;
  e("iptv-status").textContent=data.channels.length?(data.name||"Playlista")+" · "+data.channels.length+" kanałów":"Brak playlisty. Dodaj plik lub link.";
  e("iptv-clear").disabled=!data.channels.length;e("iptv-refresh").disabled=!data.can_refresh;
  const sel=e("iptv-group");sel.replaceChildren();
  const all=document.createElement("option");all.value="";all.textContent="Wszystkie grupy";sel.append(all);
  const groups=[...new Set(data.channels.map(x=>x.group))].sort((a,b)=>a.localeCompare(b,"pl"));
  for(const group of groups){const opt=document.createElement("option");opt.value=group;opt.textContent=group;sel.append(opt)}
  sel.value="";e("iptv-search").value="";
  const previous=data.channels.find(c=>c.id===savedId());
  showSelection(previous||null,false);
 }
 async function refresh(){
  try{setData(await request("/api/iptv"));loaded=true}
  catch(err){e("iptv-status").textContent=err.message}
 }
 function toggleImport(open){
  e("iptv-import-box").hidden=!open;e("iptv-open-import").setAttribute("aria-expanded",String(open));
 }
 function sourceChanged(){
  const file=e("iptv-source").value==="file";
  e("iptv-file-row").hidden=!file;e("iptv-url-row").hidden=file;
  e("iptv-url").required=!file;e("iptv-file").required=file;
 }
 e("iptv-open-import").onclick=()=>toggleImport(e("iptv-import-box").hidden);
 e("iptv-source").onchange=sourceChanged;sourceChanged();
 e("iptv-tvh").onclick=()=>{
  toggleImport(true);e("iptv-source").value="url";sourceChanged();
  e("iptv-url").value=tvhPlaylist;e("iptv-name").value="Tvheadend (WireGuard)";
  imp("Pobranie listy wykona serwer Debian przez tunel WireGuard.");
 };
 e("iptv-import-form").onsubmit=async ev=>{
  ev.preventDefault();if(busy)return;
  const source=e("iptv-source").value,payload={source,name:e("iptv-name").value.trim()};
  const button=e("iptv-submit");busy=true;button.disabled=true;imp("Importowanie…");
  try{
   if(source==="file"){
    const f=e("iptv-file").files[0];if(!f)throw Error("Wybierz plik M3U.");if(f.size>2*1024*1024)throw Error("Maksymalny rozmiar playlisty: 2 MB.");
    payload.text=await f.text();
   }else{
    payload.url=e("iptv-url").value.trim();
    const u=new URL(payload.url);
    if(!["https:","http:"].includes(u.protocol))throw Error("Użyj adresu HTTP lub HTTPS.");
    if(source==="url"&&u.protocol==="http:"&&![tvhPlaylist,tvhPlaylist+"?profile=pass"].includes(payload.url)&&!confirm("HTTP może ujawnić dane dostępowe dostawcy. Czy mimo to pobrać tę playlistę?")){imp("Anulowano.");return;}
   }
   const result=await request("/api/iptv/import",payload);stopPlayer();remember("");setData(result);
   e("iptv-url").value="";e("iptv-file").value="";e("iptv-name").value="";
   imp("Zapisano "+data.channels.length+" kanałów."+(result.skipped?" Pominięto "+result.skipped+" nieobsługiwanych lub nadmiarowych pozycji.":""));
  }catch(err){imp(err.message||"Import nie powiódł się. Poprzednia lista pozostała bez zmian.")}
  finally{busy=false;button.disabled=false}
 };
 e("iptv-refresh").onclick=async()=>{
  if(busy||!data.can_refresh)return;busy=true;e("iptv-refresh").disabled=true;
  const previous=selected?.id;
  toggleImport(true);imp("Pobieranie aktualnej playlisty…");
  try{const result=await request("/api/iptv/import",{source:"refresh"});stopPlayer();remember(previous);setData(result);imp("Odświeżono "+data.channels.length+" kanałów.")}
  catch(err){imp(err.message)}finally{busy=false;e("iptv-refresh").disabled=!data.can_refresh}
 };
 e("iptv-clear").onclick=async()=>{
  if(busy||!confirm("Usunąć zapisaną playlistę ze wszystkich urządzeń?"))return;
  busy=true;
  try{const empty=await request("/api/iptv/clear",{});stopPlayer();remember("");setData(empty);imp("Playlista usunięta.")}
  catch(err){imp(err.message)}finally{busy=false}
 };
 e("iptv-search").oninput=e("iptv-group").onchange=()=>{page=0;renderList()};
 e("iptv-prev").onclick=()=>{page=Math.max(0,page-1);renderList();e("iptv-list").scrollTop=0};
 e("iptv-next").onclick=()=>{page++;renderList();e("iptv-list").scrollTop=0};
 e("iptv-play").onclick=play;e("iptv-stop").onclick=()=>{stopPlayer();notice("")};
 e("iptv-format").onchange=()=>{stopPlayer();notice("Kliknij Odtwórz, aby użyć nowego formatu.")};
 video.addEventListener("playing",()=>{status("Odtwarzanie");notice("")});
 video.addEventListener("waiting",()=>{if(!e("iptv-stop").disabled)status("Buforowanie…")});
 video.addEventListener("error",()=>{if(!e("iptv-stop").disabled)failed(serial,"Nie udało się odtworzyć wideo. Sprawdź format, kodeki, dostęp i adres HTTPS.")});
 function navigation(){if(onPage()){if(!loaded)refresh()}else stopPlayer()}
 for(const link of document.querySelectorAll("a[data-page]"))link.addEventListener("click",()=>setTimeout(navigation,0));
 window.addEventListener("popstate",navigation);window.addEventListener("pagehide",stopPlayer);
 e("logout").addEventListener("click",stopPlayer);
 if(onPage())refresh();
})();
