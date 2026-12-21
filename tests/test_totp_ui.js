const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const nodes={};let requests=[],added=false;let deleted=false;
function node(tag="div"){return {tag,value:"",textContent:"",hidden:false,disabled:false,children:[],
 append(x){this.children.push(x)},replaceChildren(){this.children=[]},removeAttribute(x){delete this[x]},focus(){},
 querySelector(){return node("button")},querySelectorAll(){return [node("button")]}}}
const el=id=>nodes[id]??=node();
const authData=()=>({enabled:true,can_enroll:true,can_issue:true,fresh:true,remaining:9,devices:[],history:[],
 authenticators:[{id:"primary",name:"Główny",primary:true},...(added&&!deleted?[{id:"new-id",name:"Telefon",last_used:100}]:[])]});
const sandbox={document:{getElementById:el,createElement:node,querySelectorAll:()=>[]},
 location:{pathname:"/ustawienia"},window:{addEventListener(){}},confirm:()=>true,setInterval:()=>1,clearInterval(){},
 AbortSignal:{timeout(){return {}}},fetch:async(url,opts)=>{
 requests.push([url,opts]);let response=authData();
 if(url.endsWith("/start"))response={ok:true,secret:"TEST-SECRET-DO-NOT-USE",expires_in:300};
 if(url.endsWith("/confirm")){added=true;response={ok:true}}
 if(url.endsWith("/revoke")){deleted=true;response={ok:true}}
 if(url.endsWith("/cancel"))response={ok:true};
 return {ok:true,json:async()=>response};
 }};
const submit=id=>el(id).onsubmit({preventDefault(){},target:el(id)});
(async()=>{
 vm.runInNewContext(fs.readFileSync("security.js","utf8"),sandbox);
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(el("totp-controls").hidden,false);
 el("totp-name").value="Telefon";el("totp-password").value="test-password";el("totp-current").value="123456";
 await submit("totp-start-form");
 assert.equal(el("totp-qr-box").hidden,false);
 assert.equal(el("totp-manual").textContent,"TEST-SECRET-DO-NOT-USE");
 assert.match(el("totp-qr").src,/^\/api\/security\/totp\/qr\?v=\d+$/);
 assert.equal(el("totp-password").value,"");
 assert.equal(el("totp-current").value,"");
 el("totp-new-code").value="654321";await submit("totp-confirm-form");
 assert.equal(el("totp-qr-box").hidden,true);
 assert.equal(el("totp-manual").textContent,"");
 assert.equal(el("totp-qr").src,undefined);
 assert.equal(el("totp-list").children.length,2);
 el("totp-list").children[1].children[2].children[0].onclick();
 assert.equal(el("totp-revoke-form").hidden,false);
 el("totp-revoke-password").value="test-password";el("totp-revoke-code").value="234567";
 await submit("totp-revoke-form");
 assert.equal(el("totp-list").children.length,1);
 assert.equal(el("totp-revoke-password").value,"");
 assert.equal(JSON.parse(requests.find(([url])=>url.endsWith("/revoke"))[1].body).id,"new-id");
 console.log("JS TOTP: QR, confirm, clear secrets, list, revoke OK");
})().catch(err=>{console.error(err);process.exit(1)});
