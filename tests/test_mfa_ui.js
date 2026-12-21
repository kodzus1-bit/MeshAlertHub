const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
for(const file of ["internet.html","public.html"]){
 const html=fs.readFileSync(file,"utf8");
 assert.equal((html.match(/href="\/login"/g)||[]).length,1);
 assert.doesNotMatch(html.split("</header>")[0],/href="\/login"/);
}
const nodes={};let requests=[],locationChange="",stored=[],fail=false,https=true;
function el(id){return nodes[id]??={hidden:false,value:"",checked:false,textContent:"",disabled:false,required:false};}
const sandbox={isSecureContext:true,PasswordCredential:class {constructor(v){Object.assign(this,v)}},navigator:{credentials:{store:async c=>stored.push(c)}},document:{getElementById:el},location:{pathname:"/login",replace:x=>locationChange=x},fetch:async(url,opts)=>{
 requests.push([url,opts]);
 return {ok:!fail,json:async()=>url==="/api/auth"?{configured:true,authenticated:false,https,mfa:true}:{ok:true,certificate_offer:true}}
}};
(async()=>{
 vm.runInNewContext(fs.readFileSync("login.js","utf8"),sandbox);
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(el("mfa-row").hidden,false);
 assert.equal(el("save-password").disabled,false);
 el("password").value="secret";el("otp").value="123456";el("remember").checked=true;el("stay-signed-in").checked=true;
 await el("auth-form").onsubmit({preventDefault(){}});
 const body=JSON.parse(requests[1][1].body);
 assert.deepEqual(body,{password:"secret",stay_signed_in:true,otp:"123456",remember:true});
 assert.equal(locationChange,"/ustawienia#security");
 assert.equal(stored.length,0);
 el("save-password").checked=true;
 fail=true;await el("auth-form").onsubmit({preventDefault(){}});
 assert.equal(stored.length,0);
 fail=false;await el("auth-form").onsubmit({preventDefault(){}});
 assert.equal(stored.length,1);assert.equal(stored[0].password,"secret");assert.equal(stored[0].id,"admin");assert.equal(stored[0].otp,undefined);
 assert.deepEqual(JSON.parse(requests.at(-1)[1].body),body);
 sandbox.isSecureContext=false;await vm.runInContext("init()",sandbox);
 assert.equal(el("save-password").disabled,true);
 await el("auth-form").onsubmit({preventDefault(){}});
 assert.equal(stored.length,1);
 https=false;await vm.runInContext("init()",sandbox);
 assert.equal(el("stay-signed-in").disabled,true);
 await el("auth-form").onsubmit({preventDefault(){}});
 assert.equal(JSON.parse(requests.at(-1)[1].body).stay_signed_in,false);
 const panel=fs.readFileSync("panel.html","utf8");
 assert.match(panel,/id="security-devices"/);
 assert.match(panel,/id="security-history"/);
 assert.match(panel,/id="security-cert-form"/);
 console.log("JS MFA: login with second factor + trust flag; first-device settings; only lower login link on both public pages OK");
})().catch(err=>{console.error(err);process.exit(1)});
