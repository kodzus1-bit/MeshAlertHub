const assert=require("node:assert/strict"),fs=require("node:fs"),vm=require("node:vm"),path=require("node:path");
const elements={},calls=[];
function el(id){return elements[id]??={value:"",checked:true,textContent:"",scrollTop:0,scrollHeight:10}}
el("journal-level").value="all";
const code=fs.readFileSync(path.join(__dirname,"../panel.js"),"utf8").split("let journalPaused=")[1].split("setPage(location.pathname);\nrefresh();")[0];
const context=vm.createContext({$:el,show:(id,v)=>{el(id).textContent=v},when:String,currentPage:"/logi",AbortSignal,setInterval(){},fetch:async url=>{calls.push(url);return {ok:true,json:async()=>({available:true,updated_at:3,entries:[{timestamp:1,priority:6,message:"IMGW OK"},{timestamp:2,priority:3,message:"<img src=x onerror=alert(1)>"}]})}}});
vm.runInContext("let journalPaused="+code,context);
(async()=>{
 await vm.runInContext("loadJournal()",context);
 assert.equal(calls[0],"/api/journal");assert.match(el("journal-output").textContent,/IMGW OK/);
 assert.match(el("journal-output").textContent,/<img src=x onerror=alert\(1\)>/);
 el("journal-level").value="error";el("journal-level").onchange();assert.doesNotMatch(el("journal-output").textContent,/IMGW OK/);
 el("journal-pause").onclick();await vm.runInContext("loadJournal()",context);assert.equal(calls.length,1);
 await vm.runInContext("loadJournal(true)",context);assert.equal(calls.length,2);
 console.log("JS journal: filtered live read, text-only output, pause, manual refresh OK");
})().catch(err=>{console.error(err);process.exit(1)});
