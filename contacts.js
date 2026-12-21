"use strict";
(()=>{
const e=id=>document.getElementById(id);
let state={contacts:[],job:null,read_at:null},selected=new Set(),busy=false,polling=false;
const onPage=()=>location.pathname==="/kontakty";
async function request(path,data){
 const r=await fetch(path,{cache:"no-store",...(data?{method:"POST",headers:{"X-Panel-Request":"1","Content-Type":"application/json"},body:JSON.stringify(data)}:{}),signal:AbortSignal.timeout(10000)});
 if(r.status===401){location.replace("/login");throw Error("Zaloguj się ponownie")}
 const j=await r.json();if(!r.ok)throw Error(j.error||"Błąd");return j;
}
function matches(){const q=e("contacts-search").value.toLowerCase(),sort=e("contacts-sort").value;return state.contacts.filter(c=>(String(c.adv_name)+" "+c.public_key).toLowerCase().includes(q)).sort((a,b)=>sort==="old"?(a.last_advert||0)-(b.last_advert||0):sort==="hops"?(b.out_path_len??-1)-(a.out_path_len??-1):String(a.adv_name).localeCompare(String(b.adv_name),"pl"))}
function render(){
 const list=e("contacts-list");list.replaceChildren();
 const locked=busy||!state.read_at||!!(state.job&&!state.job.done);
 for(const c of matches()){
  const tr=document.createElement("tr"),cb=document.createElement("input"),cell=document.createElement("td");
  cb.type="checkbox";cb.checked=selected.has(c.public_key);cb.disabled=locked;cb.setAttribute("aria-label","Zaznacz "+c.adv_name);
  cb.onchange=()=>{if(cb.checked){if(selected.size>=20){cb.checked=false;return}selected.add(c.public_key)}else selected.delete(c.public_key);e("contacts-delete").disabled=locked||!selected.size};
  cell.append(cb);tr.append(cell);
  const title=document.createElement("td"),name=document.createElement("strong"),small=document.createElement("small");
  name.textContent=c.adv_name||"Bez nazwy";small.className="contact-key";small.textContent=c.public_key;title.append(name,small);tr.append(title);
  for(const value of [{1:"Companion",2:"RPT",3:"Room",4:"Sensor"}[c.type]||String(c.type),c.last_advert?new Date(c.last_advert*1000).toLocaleString("pl-PL"):"—",c.out_path_len>=0?String(c.out_path_len)+" hop":"Flood / brak trasy"]){const td=document.createElement("td");td.textContent=value;tr.append(td)}
  list.append(tr);
 }
 e("contacts-count").textContent=state.contacts.length+(state.capacity?" / "+state.capacity:"")+" kontaktów";
 e("contacts-fresh").textContent=state.read_at?"Odczyt: "+new Date(state.read_at*1000).toLocaleString("pl-PL"):"Lista niepotwierdzona. Odczytaj z radia.";
 e("contacts-all").disabled=locked;e("contacts-delete").disabled=locked||!selected.size;e("contacts-refresh").disabled=busy||!!(state.job&&!state.job.done);
 e("contacts-add").querySelector("button").disabled=e("contacts-refresh").disabled;
 e("contacts-hops").hidden=state.max_hops==null;
 e("contacts-limit-note").textContent=state.max_hops==null?"Brak potwierdzonej obsługi limitu — odczytaj listę; starszy firmware może go nie obsługiwać.":"Aktualny limit: "+(state.max_hops===0?"bez limitu":(state.max_hops-1)+" hop");
 e("contacts-hops").querySelector("button").disabled=e("contacts-refresh").disabled;
 if(state.job){e("contacts-job").textContent=state.job.message;e("contacts-progress").hidden=state.job.done;e("contacts-progress").value=state.job.progress}
}
async function refresh(){
 if(polling)return;polling=true;
 try{const before=state.job;state=await request("/api/contacts");if(state.max_hops!=null&&e("contacts-limit").value==="")e("contacts-limit").value=state.max_hops-1;if(state.job?.done&&!before?.done){selected.clear();if(state.max_hops!=null)e("contacts-limit").value=state.max_hops-1}render()}catch(x){e("contacts-job").textContent=x.message}finally{polling=false}
}
async function action(data){
 if(busy||state.job&&!state.job.done)return;busy=true;e("contacts-job").textContent="Wysyłanie polecenia…";render();
 try{state.job=await request("/api/contacts/action",data);selected.clear();render()}catch(x){state.job={done:true,ok:false,message:x.message};e("contacts-job").textContent=x.message}finally{busy=false;render()}
}
e("contacts-refresh").onclick=()=>action({kind:"refresh"});
e("contacts-search").oninput=render;e("contacts-sort").onchange=render;
e("contacts-all").onclick=()=>{selected=new Set(matches().slice(0,20).map(c=>c.public_key));render()};
e("contacts-delete").onclick=()=>{if(selected.size&&confirm("Usunąć "+selected.size+" kontaktów z pamięci Companion?"))action({kind:"remove",keys:[...selected],confirm:true})};
e("contacts-add").onsubmit=ev=>{ev.preventDefault();action({kind:"add",name:e("contacts-name").value.trim(),key:e("contacts-key").value.trim(),type:Number(e("contacts-type").value)})};
e("contacts-hops").onsubmit=ev=>{ev.preventDefault();action({kind:"hops",limit:Number(e("contacts-limit").value)+1})};
for(const a of document.querySelectorAll("a[data-page]"))a.addEventListener("click",()=>setTimeout(()=>{if(onPage())refresh()},0));
window.addEventListener("popstate",()=>{if(onPage())refresh()});
if(onPage())refresh();setInterval(()=>{if(onPage()&&(state.job&&!state.job.done||!state.read_at))refresh()},2000);
})();
