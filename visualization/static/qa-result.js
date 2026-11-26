'use strict';
function qaResultLabel(run) {
  if (run.preflight) return ' · Docker 准入自检';
  if (!run.stage2) return '';
  const rows=Object.values(run.stage2);
  return ' · Stage 2 QA 准入 '+rows.filter(s=>s==='ok').length+'/'+rows.length+' 题通过';
}
function showQaResult(runs,dataset) {
  const panel=document.getElementById('qa-result');
  const latest=runs.find(r=>r.stage2 && (!dataset || r.dataset===dataset));
  if (!latest) { panel.hidden=true; delete panel.dataset.key; return; }
  const key=JSON.stringify([latest.id,latest.stage2]);
  if (panel.dataset.key===key) return;
  const link=document.createElement('a');
  link.href='/review?'+new URLSearchParams({run:latest.id,stage:'2'});
  link.textContent='查看本批次与 Prompt →';
  const title=document.createElement('strong');
  title.textContent='最近一期 · '+latest.dataset+qaResultLabel(latest);
  const items=document.createElement('div');
  items.className='qa-case-links';
  for (const [name,status] of Object.entries(latest.stage2)) {
    const caseLink=document.createElement('a');
    caseLink.textContent=name+' '+({ok:'通过',failed:'未通过'}[status]||status);
    caseLink.href=link.href+'&'+new URLSearchParams({case:name});
    items.append(caseLink);
  }
  const batch=document.createElement('small');batch.textContent='批次 '+latest.batch;
  panel.replaceChildren(title,link,items,batch);panel.dataset.key=key;panel.hidden=false;
}
// One lightweight index poll per visible page. All tabs share the server's scanner.
let retryAfterScan=false, lastScanTime=null;
window.addEventListener('ctm-index-read-failed',()=>{retryAfterScan=true;});
let scanCursor=0, scanInstance='', scanTimer, scanBusy=false, scanOnline=false;
async function pollIndex(){
  clearTimeout(scanTimer);
  if(document.hidden || scanBusy)return;
  scanBusy=true;
  const status=document.getElementById('scan-status');
  try{
    const response=await fetch('/api/scan?after='+scanCursor,{cache:'no-store'});
    if(!response.ok)throw Error('index unavailable');
    const state=await response.json();
    const reset=!scanOnline || state.instance!==scanInstance || state.cursor<scanCursor ||
      (retryAfterScan && lastScanTime!==state.last_success);
    const date=state.last_success ? new Date(state.last_success*1000).toLocaleString() : '尚无';
    const note=state.error?' · 扫描失败，将重试':state.pending?' · '+state.pending+' 项等待读取':'';
    status.textContent='索引已连接 · 扫描周期 '+state.interval+' 秒 · 上次成功扫描 '+date+note;
    if(reset || state.changed.length){
      if(location.pathname!=='/review' && (reset || state.changed.includes('runs'))){
        const listing=await fetch('/api/review',{cache:'no-store'});
        if(!listing.ok)throw Error('index unavailable');
        showQaResult(await listing.json());
      }
      retryAfterScan=false;
      window.dispatchEvent(new CustomEvent('ctm-index',{detail:{...state,reset}}));
    }
    lastScanTime=state.last_success;scanInstance=state.instance;scanCursor=state.cursor;scanOnline=true;
  }catch{
    status.textContent='索引连接中断 · 正在重连';scanOnline=false;
  }finally{
    scanBusy=false;
    if(!document.hidden)scanTimer=setTimeout(pollIndex,500);
  }
}
document.addEventListener('visibilitychange',()=>{if(document.hidden)clearTimeout(scanTimer);else pollIndex();});
window.addEventListener('DOMContentLoaded',pollIndex);
