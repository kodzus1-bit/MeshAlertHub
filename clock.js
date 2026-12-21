"use strict";
(()=>{
 const options={theme:["dark","light","navy","forest","violet","graphite","sand","contrast"],accent:["auto","mint","blue","cyan","amber","violet","rose","red"],style:["classic","modern","compact","technical","comfortable"]};
 globalThis.applyPanelAppearance=(value,persist=true)=>{
  const appearance={};
  for(const [key,allowed] of Object.entries(options)){
   appearance[key]=allowed.includes(value?.[key])?value[key]:allowed[0];
   document.documentElement.dataset[key]=appearance[key];
  }
  if(persist)try{localStorage.setItem("alertbot-appearance",JSON.stringify(appearance))}catch{}
  return appearance;
 };
 let cached;try{cached=JSON.parse(localStorage.getItem("alertbot-appearance"))}catch{}
 globalThis.applyPanelAppearance(cached,false);
 const fmt=new Intl.DateTimeFormat("pl-PL",{timeZone:"Europe/Warsaw",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"});
 const date=new Intl.DateTimeFormat("pl-PL",{timeZone:"Europe/Warsaw",weekday:"long",day:"numeric",month:"long",year:"numeric"});
 function tick(){
  const n=new Date();
  for(const e of document.querySelectorAll("[data-clock-time]"))e.textContent=fmt.format(n);
  for(const e of document.querySelectorAll("[data-clock-date]"))e.textContent=date.format(n);
 }
 tick();setInterval(tick,1000);
})();
