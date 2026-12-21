const assert=require("node:assert/strict"),fs=require("fs"),vm=require("vm");
const nodes={},requests=[],events={},mem={};
function el(tag="div"){return {tag,value:"",textContent:"",hidden:false,disabled:false,children:[],files:[],attrs:{},selectedIndex:0,
 append(...x){this.children.push(...x)},replaceChildren(){this.children=[]},setAttribute(k,v){this.attrs[k]=v},addEventListener(k,v){this[k]=v},removeAttribute(k){delete this[k]},pause(){},load(){},play(){return Promise.resolve()},canPlayType(){return ""}}}
const e=id=>nodes[id]??=el();
let destroyed=0,source="";
class Hls{static isSupported(){return true} static Events={MANIFEST_PARSED:"parsed",ERROR:"error"};on(k,cb){this[k]=cb}loadSource(s){source=s}attachMedia(){this.parsed()}destroy(){destroyed++}}
const mpegts={getFeatureList:()=>({mseLivePlayback:true}),Events:{ERROR:"error"},createPlayer(opts){source=opts.url;return {on(){},attachMediaElement(){},load(){},play(){return Promise.resolve()},destroy(){destroyed++}}}};
const rows=[{id:"1",name:"Pole testowe",group:"PL",url:"https://example.org/hls.m3u8",kind:"hls"},{id:"2",name:"Drugi",group:"Inne",url:"https://example.org/tv.ts",kind:"ts"},{id:"3",name:"HTTP",group:"Inne",url:"http://example.org/tv.ts",kind:"ts"}];
rows.push({id:"4",name:"TVH",group:"PL",url:"http://192.168.88.39:9981/stream/channelid/1?profile=pass",kind:"tvh"});
let data={name:"Moja",channels:rows,can_refresh:true};
const ctx={document:{getElementById:e,createElement:el,head:el(),querySelectorAll:()=>[]},window:{Hls,mpegts,addEventListener(k,f){events[k]=f}},location:{pathname:"/iptv",protocol:"https:",replace(){}},localStorage:{getItem:k=>mem[k],setItem:(k,v)=>mem[k]=v},confirm:()=>true,AbortSignal,URL,setTimeout,fetch:async(url,opts)=>{
 requests.push([url,opts]);
 if(url.includes("/tvh/start"))return{ok:true,json:async()=>({token:"abcd",ready:false})};
 if(url.includes("/tvh/state"))return{ok:true,json:async()=>({ready:true,done:false})};
 if(url.includes("/tvh/stop"))return{ok:true,json:async()=>({ok:true})};
 if(url.endsWith("/clear"))data={name:"",channels:[],can_refresh:false};return{ok:true,json:async()=>data};
}};
e("iptv-format").value="auto";e("iptv-source").value="file";
(async()=>{
 vm.runInNewContext(fs.readFileSync("iptv.js","utf8"),ctx);
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(e("iptv-list").children.length,4);
 e("iptv-search").value="pole";e("iptv-search").oninput();assert.equal(e("iptv-list").children.length,1);
 e("iptv-list").children[0].onclick();await new Promise(resolve=>setImmediate(resolve));assert.equal(source,rows[0].url);assert.equal(e("iptv-current").textContent,rows[0].name);
 assert.equal(mem["alertbot-iptv-channel"],"1");
 e("iptv-search").value="Drugi";e("iptv-search").oninput();e("iptv-list").children[0].onclick();await new Promise(resolve=>setImmediate(resolve));assert.equal(source,rows[1].url);assert.ok(destroyed>0);
 e("iptv-search").value="HTTP";e("iptv-search").oninput();e("iptv-list").children[0].onclick();await new Promise(resolve=>setImmediate(resolve));assert.match(e("iptv-player-result").textContent,/HTTP/);
 e("iptv-tvh").onclick();assert.equal(e("iptv-url").value,"http://192.168.88.39:9981/playlist/channels");
 e("iptv-search").value="TVH";e("iptv-search").oninput();e("iptv-list").children[0].onclick();await new Promise(resolve=>setImmediate(resolve));
 assert.equal(source,"/api/iptv/tvh/manifest?token=abcd");
 e("iptv-format").value="tvh-h264";await e("iptv-play").onclick();
 assert.ok(requests.some(([url,o])=>url.endsWith("/tvh/start")&&JSON.parse(o.body).mode==="h264"));
 e("iptv-stop").onclick();assert.ok(requests.some(([url])=>url.endsWith("/tvh/stop")));
 e("iptv-source").value="file";e("iptv-source").onchange();
 // File import persists on server.
 e("iptv-file").files=[{size:40,text:async()=>"#EXTM3U\nhttps://example.org/test.ts"}];e("iptv-name").value="TV";
 await e("iptv-import-form").onsubmit({preventDefault(){}});
 const imported=JSON.parse(requests.find(([url])=>url.endsWith("/import"))[1].body);assert.equal(imported.source,"file");assert.match(imported.text,/#EXTM3U/);
 await e("iptv-refresh").onclick();assert.ok(requests.some(([url,o])=>url.endsWith("/import")&&JSON.parse(o.body).source==="refresh"));
 ctx.location.pathname="/admin";events.popstate();assert.equal(e("iptv-stop").disabled,true);
 await e("iptv-clear").onclick();assert.match(e("iptv-status").textContent,/Brak playlisty/);
 console.log("JS IPTV: file import, HLS and TS adapters, search, last channel, HTTPS block, refresh, navigation, deletion OK");
})().catch(err=>{console.error(err);process.exit(1)});
