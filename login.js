"use strict";
const $=id=>document.getElementById(id);
let setup=false,mfa=false,passwordSaveAllowed=false,stayAllowed=false;
async function saveBrowserPassword(password){
 if(!passwordSaveAllowed||!$("save-password").checked)return;
 // Browser credential manager only, after successful authentication (including MFA).
 if(typeof globalThis.PasswordCredential!=="function"||typeof navigator.credentials?.store!=="function")return;
 try{await navigator.credentials.store(new PasswordCredential({id:"admin",password,name:"MeshAlertHub"}))}catch{}
}
function message(t){$("auth-result").hidden=false;$("auth-result").textContent=t;}
async function init(){
 try{
  const r=await fetch("/api/auth",{cache:"no-store"});
  if(!r.ok)throw Error();
  const a=await r.json();if(a.authenticated){location.replace(["/login","/"].includes(location.pathname)?"/admin":location.pathname);return;}
  if(a.appearance&&typeof globalThis.applyPanelAppearance==="function")globalThis.applyPanelAppearance(a.appearance);
  passwordSaveAllowed=!!a.https&&globalThis.isSecureContext===true;
  $("save-password").disabled=!passwordSaveAllowed;
  stayAllowed=a.https===true;
  $("stay-signed-in").disabled=!stayAllowed;
  $("stay-signed-in-note").textContent=stayAllowed?"Domyślnie 24 godziny (1440 minut) bezczynności, maks. 24 godziny od logowania. Czas można skrócić w Ustawieniach. Tylko na własnym urządzeniu.":"Utrzymanie dłuższej sesji wymaga HTTPS.";
  $("password-save-note").textContent=passwordSaveAllowed?"Hasło zapisuje menedżer haseł przeglądarki, jeśli obsługuje tę funkcję. 2FA pozostaje aktywne.":"Zapis hasła z panelu wymaga zaufanego HTTPS.";
  setup=!a.configured;mfa=!!a.mfa;$("mfa-row").hidden=!mfa;
  $("transport-note").textContent=a.https?"Połączenie HTTPS · sprawdź zaufanie certyfikatu.":"HTTP bez szyfrowania · loguj się tylko w zaufanej sieci lub przez VPN.";
  $("auth-title").textContent=setup?"Ustaw hasło administratora":"Zaloguj się";
  $("auth-desc").textContent=setup?"Wpisz kod jednorazowy z instalatora i wybierz własne hasło (minimum 12 znaków).":"Zaloguj się, aby zarządzać radiem i monitorować bota.";
  $("code-row").hidden=!setup;$("code").required=setup;
  $("confirm-row").hidden=!setup;$("confirm").required=setup;
  $("password").autocomplete=setup?"new-password":"current-password";
  $("password").minLength=setup?12:0;
  $("submit").textContent=setup?"Ustaw hasło i zaloguj się":"Zaloguj się";
  $("auth-form").hidden=false;
 }catch{$("auth-desc").textContent="Panel niedostępny. Sprawdź dozwoloną sieć i odśwież stronę.";}
}
$("auth-form").onsubmit=async e=>{
 e.preventDefault();$("submit").disabled=true;$("auth-result").hidden=true;
 const password=$("password").value;
 try{
  const r=await fetch(setup?"/api/setup":"/api/login",{method:"POST",headers:{"Content-Type":"application/json","X-Panel-Request":"1"},body:JSON.stringify(setup?{code:$("code").value,password,confirm:$("confirm").value,stay_signed_in:stayAllowed&&$("stay-signed-in").checked}:{password,stay_signed_in:stayAllowed&&$("stay-signed-in").checked,...(mfa?{otp:$("otp").value.trim(),remember:$("remember").checked}:{})})});
  const data=await r.json();if(r.ok){await saveBrowserPassword(password);location.replace(data.certificate_offer?"/ustawienia#security":["/login","/"].includes(location.pathname)?"/admin":location.pathname);return;}message(data.error||"Nie udało się zalogować.");
 }catch{message("Brak połączenia z panelem.");}
 finally{$("submit").disabled=false;}
};
init();
