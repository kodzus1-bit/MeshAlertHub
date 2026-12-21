const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm");
const dateNode={},timeNode={},saved={};let writeCount=0;
const ctx=vm.createContext({document:{documentElement:{dataset:{}},querySelectorAll:s=>s==="[data-clock-date]"?[dateNode]:[timeNode]},Intl,Date,setInterval(){},localStorage:{getItem:k=>JSON.stringify({theme:"sand",accent:"blue",style:"modern",password:"secret"}),setItem:(k,v)=>{saved[k]=v;writeCount++}}});
vm.runInContext(fs.readFileSync("clock.js","utf8"),ctx);
assert.equal(ctx.document.documentElement.dataset.theme,"sand");
assert.equal(ctx.document.documentElement.dataset.accent,"blue");
assert.equal(ctx.document.documentElement.dataset.style,"modern");
assert.ok(dateNode.textContent);assert.match(timeNode.textContent,/\d\d:\d\d:\d\d/);
assert.equal(writeCount,0);
ctx.applyPanelAppearance({theme:"forest",style:"technical",accent:"red",password:"secret"});
assert.deepEqual(JSON.parse(saved["alertbot-appearance"]),{theme:"forest",style:"technical",accent:"red"});
ctx.applyPanelAppearance({theme:"bad",style:null,accent:[]},false);
assert.deepEqual(ctx.document.documentElement.dataset,{theme:"dark",accent:"auto",style:"classic"});
assert.equal(writeCount,1);
for(const file of ["panel.html","public.html","internet.html","login.html"]){
 const html=fs.readFileSync(file,"utf8");
 assert.equal((html.match(/<footer class="panel-footer">/g)||[]).length,1);
 assert.match(html,/<footer class="panel-footer">.*?<strong>MeshAlertHub<\/strong>.*?data-clock-date/s);
}
const login=fs.readFileSync("login.html","utf8");
assert.match(login,/name="username" autocomplete="username"/);
assert.match(login,/name="password" type="password" autocomplete="current-password"/);
assert.match(login,/id="save-password"/);
console.log("JS appearance: validated cache, preview, date and footers; login autofill markup OK");
