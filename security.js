"use strict";
(()=>{
 const e=id=>document.getElementById(id);
 const date=x=>new Date(x*1000).toLocaleString("pl-PL",{timeZone:"Europe/Warsaw"});
 const td=(tr,value)=>{const t=document.createElement("td");t.textContent=String(value??"—");tr.append(t);return t};
 let busy=false,totpBusy=false,timer=null,deadline=0,revokeId=null;
 const totpMessage=x=>{e("totp-result").textContent=x};
 function hideQR(){
  if(timer!==null)clearInterval(timer);timer=null;deadline=0;
  e("totp-qr").removeAttribute("src");e("totp-manual").textContent="";
  e("totp-new-code").value="";e("totp-qr-box").hidden=true;e("totp-start-form").hidden=false;
 }
 function tick(){
  const n=Math.max(0,Math.ceil((deadline-Date.now())/1000));
  e("totp-countdown").textContent=Math.floor(n/60)+":"+String(n%60).padStart(2,"0");
  if(!n){hideQR();totpMessage("Kod QR wygasł. Wygeneruj nowy.")}
 }
 function hideRevoke(){
  revokeId=null;e("totp-revoke-form").hidden=true;e("totp-revoke-password").value="";e("totp-revoke-code").value="";
 }
 function renderAuthenticators(s){
  e("totp-controls").hidden=!s.can_enroll;
  e("totp-note").textContent=s.can_enroll?"Każdy telefon ma własny klucz. Do dodania lub odwołania potrzebujesz hasła i świeżego kodu z aktywnego Authenticatora.":"Dodawanie telefonów wymaga zalogowania przez HTTPS.";
  if(!s.can_enroll){hideQR();hideRevoke()}
  const list=e("totp-list");list.replaceChildren();
  for(const item of s.authenticators||[]){
   const tr=document.createElement("tr");td(tr,item.name);td(tr,item.last_used?date(item.last_used):"—");
   const cell=td(tr,"");
   if(item.primary)cell.textContent="Główny · zmiana w konsoli";
   else if(s.can_enroll){
    const b=document.createElement("button");b.type="button";b.className="subtle-button danger";b.textContent="Odwołaj";
    b.onclick=()=>{hideRevoke();revokeId=item.id;e("totp-revoke-name").textContent=item.name;e("totp-revoke-form").hidden=false;e("totp-revoke-password").focus()};cell.append(b);
   }
   list.append(tr);
  }
 }
 async function totpAction(form,run){
  if(totpBusy)return;totpBusy=true;
  const buttons=Array.from(form.querySelectorAll("button"));buttons.forEach(b=>b.disabled=true);
  try{await run()}catch(err){totpMessage(err.message)}finally{totpBusy=false;buttons.forEach(b=>b.disabled=false)}
 }
 function message(x){e("security-result").textContent=x}
 async function request(url,body){
   const r=await fetch(url,{method:"POST",headers:{"X-Panel-Request":"1","Content-Type":"application/json"},body:JSON.stringify(body),cache:"no-store",signal:AbortSignal.timeout(35000)});
   const j=await r.json();if(!r.ok)throw Error(j.error||"Nie udało się.");return j;
 }
 async function refresh(){
  try{
   const r=await fetch("/api/security",{cache:"no-store"});if(!r.ok)throw Error("Brak dostępu");
   const s=await r.json();e("security-content").hidden=!s.enabled;
   e("security-state").textContent=s.enabled?"2FA aktywne dla dostępu z Internetu.":"Aktywuj 2FA z konsoli Debiana — patrz instrukcja.";
   if(!s.enabled){hideQR();hideRevoke();return;}
   renderAuthenticators(s);
   e("security-recovery").textContent="Pozostałe kody awaryjne: "+s.remaining;
   e("account-otp-row").hidden=!s.can_issue;
   e("security-issue").hidden=!s.can_issue;
   e("security-otp").required=!s.fresh;
   e("security-issue").querySelector("p").textContent=s.fresh?"Możesz teraz wygenerować certyfikat bez dodatkowego kodu przez 5 minut od potwierdzenia 2FA.":"Wygeneruj certyfikat, potwierdzając świeży kod z aplikacji 2FA.";
   const list=e("security-devices");list.replaceChildren();
   for(const item of s.devices){
    const tr=document.createElement("tr");td(tr,item.label+(item.current?" (to urządzenie)":""));td(tr,item.ip);td(tr,date(item.seen));
    td(tr,item.revoked?"Odwołane":[item.active?"Aktywna sesja":null,item.trusted?"Zaufane":null,item.certificate?"Certyfikat":null].filter(Boolean).join(" · ")||"Nieaktywne");
    const a=td(tr,""),b=document.createElement("button");b.type="button";b.className="subtle-button danger";b.textContent="Wyloguj i odwołaj";b.disabled=!!item.revoked;
    b.onclick=async()=>{if(!confirm("Odebrać dostęp temu urządzeniu?"))return;try{await request("/api/security/revoke",{id:item.id});if(item.current)location.replace("/login");else await refresh()}catch(x){message(x.message)}};a.append(b);list.append(tr)
   }
   const hist=e("security-history");hist.replaceChildren();
   for(const item of s.history){const tr=document.createElement("tr");td(tr,date(item.ts));td(tr,item.ip);td(tr,item.label);td(tr,{success:"Logowanie OK",failure:"Nieudana próba",issued:"Wydano certyfikat",totp_start:"Rozpoczęto dodawanie 2FA",totp_added:"Dodano Authenticator",totp_revoked:"Odwołano Authenticator"}[item.result]||item.result);hist.append(tr)}
  }catch{hideQR();hideRevoke();e("totp-controls").hidden=true;e("security-state").textContent="Brak dostępu do stanu 2FA. Przed aktywacją odświeżanie może być niedostępne."}
 }
 e("totp-start-form").onsubmit=async ev=>{
  ev.preventDefault();await totpAction(ev.target,async()=>{
   try{
    totpMessage("Generowanie kodu QR…");
    const j=await request("/api/security/totp/start",{name:e("totp-name").value,password:e("totp-password").value,otp:e("totp-current").value.trim()});
    hideQR();hideRevoke();e("totp-manual").textContent=j.secret;e("totp-qr").src="/api/security/totp/qr?v="+Date.now();
    e("totp-qr-box").hidden=false;e("totp-start-form").hidden=true;deadline=Date.now()+j.expires_in*1000;tick();timer=setInterval(tick,1000);
    totpMessage("Zeskanuj QR nowym telefonem i wpisz wygenerowany kod.");
   }finally{e("totp-password").value="";e("totp-current").value=""}
  });
 };
 e("totp-qr").onerror=()=>{if(deadline)totpMessage("Nie udało się wyświetlić QR. Użyj klucza ręcznego lub anuluj i spróbuj ponownie.")};
 e("totp-confirm-form").onsubmit=async ev=>{
  ev.preventDefault();await totpAction(ev.target,async()=>{
   try{await request("/api/security/totp/confirm",{code:e("totp-new-code").value.trim()});hideQR();e("totp-name").value="";totpMessage("Telefon dodany. Możesz używać jego kodów podczas logowania.");await refresh()}
   finally{e("totp-new-code").value=""}
  });
 };
 e("totp-cancel").onclick=async()=>{
  if(totpBusy)return;totpBusy=true;hideQR();
  try{await request("/api/security/totp/cancel",{});totpMessage("Dodawanie telefonu anulowane.")}
  catch(err){totpMessage(err.message)}finally{totpBusy=false}
 };
 e("totp-revoke-cancel").onclick=hideRevoke;
 e("totp-revoke-form").onsubmit=async ev=>{
  ev.preventDefault();if(!revokeId||!confirm("Odwołać klucz 2FA tego telefonu i powiązane urządzenia?"))return;
  await totpAction(ev.target,async()=>{
   try{await request("/api/security/totp/revoke",{id:revokeId,password:e("totp-revoke-password").value,otp:e("totp-revoke-code").value.trim()});hideRevoke();hideQR();totpMessage("Telefon odwołany. Jeśli utraciłeś sesję, zaloguj się ponownie pozostałym Authenticator-em.");await refresh()}
   finally{e("totp-revoke-password").value="";e("totp-revoke-code").value=""}
  });
 };
 window.addEventListener("pagehide",()=>{hideQR();hideRevoke()});
 e("security-refresh").onclick=refresh;
 e("security-cert-form").onsubmit=async ev=>{
  ev.preventDefault();if(busy)return;busy=true;const button=ev.target.querySelector("button");button.disabled=true;message("Wydawanie certyfikatu…");
  try{
   const j=await request("/api/security/certificate",{p12_password:e("security-p12").value,otp:e("security-otp").value.trim(),format:e("security-format").value});
   const bytes=Uint8Array.from(atob(j.data),v=>v.charCodeAt(0));
   const url=URL.createObjectURL(new Blob([bytes],{type:j.filename.endsWith(".mobileconfig")?"application/x-apple-aspen-config":"application/x-pkcs12"}));
   const a=document.createElement("a");a.href=url;a.download=j.filename;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);
   message("Wydano certyfikat. Potwierdź pobranie i zainstaluj go na urządzeniu używając wybranego hasła. Poprzedni automatyczny certyfikat tego urządzenia został zastąpiony.");
  }catch(err){message(err.message)}finally{e("security-p12").value="";e("security-otp").value="";busy=false;button.disabled=false;refresh()}
 };
 document.querySelectorAll('a[data-page="/ustawienia"]').forEach(a=>a.addEventListener("click",refresh));
 if(location.pathname==="/ustawienia")refresh();else fetch("/api/auth",{cache:"no-store"}).then(r=>r.json()).then(s=>{e("account-otp-row").hidden=!s.mfa}).catch(()=>{});
})();
