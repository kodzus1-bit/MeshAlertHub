// ARCHIWALNY test v2.22–2.24. W v2.25 IPTV jest wyłączone; uruchom go tylko na starszej wersji.
const {chromium}=require("playwright"),assert=require("node:assert/strict"),fs=require("fs"),path=require("path"),os=require("os"),http=require("http"),cp=require("child_process");
const root=path.resolve(__dirname,"../..");
const temp=fs.mkdtempSync(path.join(root,".iptv-browser-"));
const python=process.env.IPTV_TEST_PYTHON||"python3";
const app=cp.spawn(python,["-u",path.join(__dirname,"iptv_browser.py")],{cwd:root,env:{...process.env,PYTHONPATH:root}});
let browser,media;
const portPromise=new Promise((res,rej)=>{app.stdout.once("data",x=>res(Number(String(x).trim())));app.stderr.on("data",x=>process.stderr.write(x));app.on("exit",()=>rej(Error("App exited")));setTimeout(()=>rej(Error("App startup timeout")),10000).unref()});
(async()=>{
 const dev=await portPromise;
 const ff=cp.spawnSync("ffmpeg",["-hide_banner","-loglevel","error","-f","lavfi","-i","testsrc2=size=320x180:rate=25","-t","5","-c:v","libx264","-pix_fmt","yuv420p","-g","25","-f","hls","-hls_time","1","-hls_list_size","0",path.join(temp,"test.m3u8")],{encoding:"utf8"});
 assert.equal(ff.status,0,ff.stderr);
 media=http.createServer((req,res)=>{
  const basename=path.basename(new URL(req.url,"http://127.0.0.1").pathname);
  if(!/^test(?:\d+\.ts|\.m3u8)$/.test(basename)){res.writeHead(404).end();return}
  res.setHeader("Access-Control-Allow-Origin","*");res.setHeader("Content-Type",basename.endsWith(".m3u8")?"application/vnd.apple.mpegurl":"video/mp2t");fs.createReadStream(path.join(temp,basename)).on("error",()=>res.end()).pipe(res);
 });
 await new Promise(resolve=>media.listen(0,"127.0.0.1",resolve));
 const url="http://127.0.0.1:"+dev, stream="http://127.0.0.1:"+media.address().port+"/test.m3u8";
 browser=await chromium.launch({executablePath:process.env.CHROMIUM||"/usr/bin/chromium",headless:true,args:["--no-sandbox"]});
 const ctx=await browser.newContext({viewport:{width:1280,height:850}});
 const page=await ctx.newPage();const errors=[];page.on("pageerror",err=>errors.push(err.message));
 await page.goto(url+"/iptv");assert.equal(await page.locator("#iptv-video").count(),0);
 const login=await ctx.request.post(url+"/api/setup",{headers:{"X-Panel-Request":"1"},data:{code:"b".repeat(32),password:"integration-test-password",confirm:"integration-test-password"}});assert.equal(login.status(),200);
 await page.goto(url+"/iptv");await page.locator("#iptv-open-import").click();
 await page.locator("#iptv-source").selectOption("file");
 await page.locator("#iptv-file").setInputFiles({name:"sample.m3u",mimeType:"audio/x-mpegurl",buffer:Buffer.from("#EXTM3U\n#EXTINF:-1 group-title=\"Test\",Synthetic HLS\n"+stream+"\n#EXTINF:-1 group-title=\"Other\",Another\nhttps://example.org/a.mp4")});
 await page.locator("#iptv-name").fill("Test list");await page.locator("#iptv-submit").click();
 await page.locator("#iptv-import-result").getByText("Zapisano 2 kanałów.").waitFor();
 await page.locator("#iptv-search").fill("Synthetic");
 assert.equal(await page.locator(".iptv-channel").count(),1);
 await page.locator(".iptv-channel").click();
 await page.waitForFunction(()=>document.querySelector("#iptv-video").currentTime>0.1,{},{timeout:20000});
 console.log("Chromium: actual local HLS playback OK");
 await page.locator("#iptv-stop").click();
 await page.reload();await page.locator("#iptv-current").getByText("Synthetic HLS").waitFor();
 await page.setViewportSize({width:390,height:844});await page.waitForTimeout(300);
 assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth+2),"mobile layout overflow");
 if(process.env.IPTV_TEST_SCREENSHOT)await page.screenshot({path:process.env.IPTV_TEST_SCREENSHOT,fullPage:true});
 assert.deepEqual(errors,[]);
 console.log("Chromium: authentication, import, search, persistence, mobile viewport, no JS exceptions OK");
})().catch(err=>{console.error(err);process.exitCode=1}).finally(async()=>{if(browser)await browser.close();if(media)media.close();app.kill();fs.rmSync(temp,{recursive:true,force:true})});
