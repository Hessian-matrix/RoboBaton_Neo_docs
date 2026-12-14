// Capture only a reviewed public UI snapshot, selected with NEO_APP_ROOT.
// Network requests are intercepted by the tutorial fixture; no device is contacted.
const fs=require('fs'),path=require('path'),assert=require('assert');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright-core');
const {server,mock}=require('./record_web_tutorials.cjs');
const root=path.resolve(__dirname,'..');
const out=path.join(root,'locales/en-media/source/_static/manual');fs.mkdirSync(out,{recursive:true});
(async()=>{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 const base='http://127.0.0.1:'+server.address().port;
 const b=await chromium.launch({headless:true,executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',args:['--enable-unsafe-swiftshader']});
 try{
 const page=await b.newPage({viewport:{width:1280,height:900},deviceScaleFactor:1,locale:'en-US'});
 await mock(page,base);await page.goto(base+'/?lang=en');await page.waitForTimeout(1800);
 await page.evaluate(()=>{document.querySelector('#tutorial-disclosure').textContent='UI demonstration - Simulated data - No device connected'});
 await page.addStyleTag({content:'#tutorial-caption,#tutorial-pointer{display:none!important}#tutorial-disclosure{top:auto!important;bottom:8px!important;left:auto!important;right:8px!important;transform:none!important}'});
 for(const name of ['vioTab','imaging','flightTab','buttonTab','mountTab','recordTab','calibrationTab','updateTab']){
 await page.locator('#'+(name==='imaging'?'vioTab':name)).click();
 if(name==='imaging')await page.locator('#railMonitorTab').click();
 await page.waitForTimeout(800);
 const chinese=await page.evaluate(()=>{const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT);let n;const a=[];while(n=w.nextNode())if(Array.from(n.textContent).some(c=>c.codePointAt(0)>=0x3400&&c.codePointAt(0)<=0x9fff)&&n.parentElement.checkVisibility())a.push(n.textContent.trim());return a});
 assert.deepEqual(chinese,[],name);
 await page.screenshot({path:path.join(out,'page-'+name+'.png')});console.log('PASS',name);
 }
 }finally{await b.close();server.close()}
})().catch(e=>{console.error(e);process.exitCode=1;server.close()});
