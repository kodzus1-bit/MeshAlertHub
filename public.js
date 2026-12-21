"use strict";
const $=id=>document.getElementById(id);
function put(id,v){$(id).textContent=String(v??"—")}
function metric(v,unit){return typeof v==="number"&&Number.isFinite(v)?v.toLocaleString("pl-PL",{maximumFractionDigits:2})+unit:"—"}
function duration(v){return typeof v==="number"&&Number.isFinite(v)?Math.floor(v/86400)+"d "+Math.floor(v%86400/3600)+"h "+Math.floor(v%3600/60)+"m":"—"}
let running=false;
function renderPublic(s){
 if(!Number.isFinite(s.updated_at)||Math.abs(Date.now()/1000-s.updated_at)>45)throw Error("Nieaktualne dane");
 if(s.appearance&&typeof globalThis.applyPanelAppearance==="function")globalThis.applyPanelAppearance(s.appearance);
 const radio={online:"Połączone",offline:"Rozłączone",preview:"Podgląd"}[s.radio]||"—";
 put("public-radio",radio);put("public-uptime",duration(s.uptime));put("public-temperature",metric(s.temperature," °C"));put("public-battery",metric(s.battery_v," V"));
 $("public-state").className="pill "+(s.radio==="online"?"online":"off");put("public-state","Bot odpowiada");
 put("public-stamp","Odświeżono "+new Date(s.updated_at*1000).toLocaleTimeString("pl-PL"));
 const table=$("public-sources");table.replaceChildren();
 for(const x of s.sources){
  const tr=document.createElement("tr");const state={ok:"OK",off:"Wyłączone",error:"Błąd odczytu",waiting:"Oczekuje"}[x.state]||"—";
  for(const val of [x.label,state,x.count??"—"]){const td=document.createElement("td");td.textContent=String(val);tr.append(td)}table.append(tr);
 }
}
async function refreshPublic(){
 if(running)return;running=true;
 try{const r=await fetch("/api/public-status",{cache:"no-store",signal:AbortSignal.timeout(8000)});if(!r.ok)throw Error();renderPublic(await r.json())}
 catch{$("public-state").className="pill offline";put("public-state","Brak aktualnych danych");put("public-stamp","Odczyt niedostępny");for(const id of ["public-radio","public-uptime","public-temperature","public-battery"])put(id,"—");$("public-sources").replaceChildren()}
 finally{running=false}
}
put("public-transport",(location.protocol==="https:"?"HTTPS · ":"HTTP bez szyfrowania · ")+(document.body?.dataset.scope==="internet"?"Dostęp internetowy":"Dostęp lokalny")+" · widok tylko do odczytu");
// Both the Nginx public landing page and LAN can be reached with an active cookie.
 // Check only on entry to the root, never on the explicitly public /status page.
 async function resumeSession(){
  if(location.pathname!=="/")return false;
  try{
   const r=await fetch("/api/auth",{cache:"no-store",credentials:"same-origin",signal:AbortSignal.timeout(5000)});
   if(r.ok&&(await r.json()).authenticated===true){location.replace("/admin");return true}
  }catch{}
  return false;
 }
refreshPublic();setInterval(refreshPublic,10000);resumeSession();
