'use strict';
const $ = id => document.getElementById(id);
const el = (tag,text,cls) => {
  const node=document.createElement(tag);
  if(text!==undefined)node.textContent=text;
  if(cls)node.className=cls;
  return node;
};
const names=['出题与 QA 校准','代码底座与 Coding 校准','团队沟通与人工锁定','Memory 评测'];
const anchorNames={B0:'无记忆',B1:'部分记忆',B2:'完整记忆'};
const verdict={pass:'正确',model_wrong:'答案不符',parse_error:'格式错误',env_error:'环境错误',budget_stop:'预算停止'};
const fmt=v=>typeof v==='string'?v:JSON.stringify(v,null,2);
const url=new URL(location.href);
let revision='', runRevision='', sequence=0;
function param(k){return url.searchParams.get(k)||''}
function change(state){
  for(const [k,v] of Object.entries(state)){
    if(v==null||v==='')url.searchParams.delete(k);else url.searchParams.set(k,v);
  }
  history.replaceState(null,'',url);
}
function go(state){
  if('group' in state && !('topic' in state))state.topic=null;
  change(state);revision='';
  $('activity').replaceChildren();$('evidence').replaceChildren();
  refresh();
}
async function get(path){
  const res=await fetch(path,{cache:'no-store'});
  if(!res.ok)throw Error(res.status+' · 记录暂不可读');return res.json();
}
function picker(parent,label,items,value,select){
  const wrap=el('label',label), input=el('select');
  input.setAttribute('aria-label',label);
  for(const [id,text] of items)input.add(new Option(text,id));
  input.value=value;input.onchange=()=>select(input.value);wrap.append(input);parent.append(wrap);return input;
}
function item(text,active,fn,cls='item'){
  const b=el('button',text,cls);b.type='button';b.setAttribute('aria-current',String(active));b.onclick=fn;return b;
}
function block(parent,title,value){
  if(value===undefined)return;
  const d=el('div');d.append(el('h3',title),el('pre',fmt(value)));parent.append(d);
}
function fold(parent,title,value){
  const d=el('details');d.append(el('summary',title),el('pre',fmt(value)));parent.append(d);
}
function textPages(parent,title,value){
  const bytes=new TextEncoder().encode(value);
  if(bytes.length<=4096){block(parent,title,value);return;}
  const pages=[];let start=0;
  while(start<bytes.length){
    let end=Math.min(start+4096,bytes.length);
    while(end<bytes.length && (bytes[end]&192)===128)end--;
    pages.push(new TextDecoder().decode(bytes.slice(start,end)));start=end;
  }
  const pre=el('pre');pre.textContent=pages[0];
  picker(parent,title,pages.map((_,i)=>[String(i),'第 '+(i+1)+' / '+pages.length+' 页']),'0',v=>pre.textContent=pages[Number(v)]);
  parent.append(pre);
}
function filesFromPatch(raw,name){
  const files=[];let group=null,old=0,next=0,inHunk=false;
  const lines=raw.split('\n');
  for(let i=0;i<lines.length;i++){
    const text=lines[i];
    if(text.startsWith('diff --git ')){inHunk=false;group=null;continue;}
    if(text.startsWith('--- ') && lines[i+1]?.startsWith('+++ ') && !inHunk){
      const from=text.slice(4),to=lines[++i].slice(4);
      group={name:(to==='/dev/null'?from:to).replace(/^[ab]\//,''),rows:[],adds:0,dels:0};files.push(group);continue;
    }
    const h=text.match(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@/);
    if(h){
      if(!group){group={name:name||'原始补丁',rows:[],adds:0,dels:0};files.push(group);}
      old=Number(h[1]);next=Number(h[3]);group.oldLeft=Number(h[2]??1);group.newLeft=Number(h[4]??1);
      group.rows.push({type:'hunk',text});inHunk=true;continue;
    }
    if(!group||!inHunk||![' ','-','+'].includes(text[0]))continue;
    const type=text[0],row={type,text};
    if(type!=='+'){row.old=old++;group.oldLeft--;}
    if(type!=='-'){row.next=next++;group.newLeft--;}
    if(type==='+')group.adds++;if(type==='-')group.dels++;
    group.rows.push(row);inHunk=group.oldLeft>0||group.newLeft>0;
  }
  return files;
}
function diffView(parent,d){
  parent.append(el('p',d.label,'tag'));
  if(d.status)block(parent,'写入与同步',d.status);
  if(typeof d.patch!=='string')return;
  if(!d.patch){parent.append(el('p','未产生文本差异','note'));return;}
  const files=filesFromPatch(d.patch,d.name);
  if(!files.length){block(parent,'原始补丁',d.patch);return;}
  let file=files.find(f=>f.name===param('file'))||files[0];
  change({file:file.name});
  const table=el('table'),container=el('div',undefined,'diff');container.append(table);
  function cell(tr,text,cls){tr.append(el('td',text??'',cls));}
  function draw(){
    table.replaceChildren();
    const side=param('layout')==='split';
    for(let i=0;i<file.rows.length;i++){
      const r=file.rows[i],tr=el('tr');table.append(tr);
      if(r.type==='hunk'){const c=el('td',r.text,'hunk');c.colSpan=side?4:3;tr.append(c);continue;}
      if(!side){tr.className=r.type==='+'?'add':r.type==='-'?'del':'';cell(tr,r.old,'ln');cell(tr,r.next,'ln');cell(tr,r.text);continue;}
      if(r.type===' '){cell(tr,r.old,'ln');cell(tr,r.text);cell(tr,r.next,'ln');cell(tr,r.text);continue;}
      const minus=[],plus=[];
      while(i<file.rows.length&&file.rows[i].type==='-')minus.push(file.rows[i++]);
      while(i<file.rows.length&&file.rows[i].type==='+')plus.push(file.rows[i++]);
      i--;
      for(let j=0;j<Math.max(minus.length,plus.length);j++){
        const line=j?el('tr'):tr;if(j)table.append(line);
        cell(line,minus[j]?.old,'ln');cell(line,minus[j]?.text,'del');
        cell(line,plus[j]?.next,'ln');cell(line,plus[j]?.text,'add');
      }
    }
  }
  picker(parent,'修改文件',files.map(f=>[f.name,f.name+'  +'+f.adds+'  −'+f.dels]),file.name,v=>{
    file=files.find(f=>f.name===v);change({file:v});draw();
  });
  picker(parent,'差异视图',[['unified','统一差异'],['split','左右对照']],param('layout')||'unified',v=>{change({layout:v});draw();});
  draw();parent.append(container);
  if(d.before!==undefined)fold(parent,'修改前完整文件',d.before);
  if(d.after!==undefined)fold(parent,'修改后完整文件',d.after);
  fold(parent,'原始补丁文本',d.patch);
}
function renderDetail(d,api){
  const a=$('activity'),e=$('evidence'),f=d.fields||{};
  a.replaceChildren();e.replaceChildren();
  a.append(el('strong',d.title||d.label));
  if(d.outcome||f.outcome){const o=f.outcome||d.outcome;a.append(el('p',verdict[o]||o,o==='pass'?'tag':'tag bad'));}
  if(d.history?.length){
    const h=el('details');h.append(el('summary','此前的 '+d.history.length+' 条发言'));
    for(const msg of d.history)h.append(el('p',msg.role+' · '+msg.text,'history'));a.append(h);
  }
  if(f.kind==='dialogue'){a.append(el('h3',f.role),el('p',f.text));}
  else if(f.kind==='tool_log')textPages(a,'工具日志',f.text);
  if(d.tool)a.append(el('p','工具 · '+d.tool,'tag'));
  if(f.test_command)block(a,'实际测试命令',f.test_command.join(' '));
  if(f.tool_result){
    if(f.tool_result.content!==undefined)textPages(a,'工具回显',String(f.tool_result.content));
    if(f.tool_result.returncode!=null)a.append(el('p','退出码 '+f.tool_result.returncode,'note'));
  }
  if(f.judge){block(a,'实际判卷',f.judge);}
  for(const k of ['stop_reason','reason','error'])if(f[k])block(a,'记录原因',f[k]);
  const source=el('a','查看本条来源 ↗','source');source.href=api+'?source=1';source.target='_blank';source.rel='noopener';
  a.append(source,el('p',d.source+(d.position!=null?' · 记录 '+(Number(d.position)+1):''),'note'));
  if(d.prompt_source)a.append(el('p','Prompt 来源 · '+d.prompt_source,'note'));
  if(d.turns?.length)picker(a,'Coding 轮次',[['','选择工具轮次'],...d.turns.map(t=>[t.id,t.title])],param('turn'),v=>go({turn:v,file:null}));
  if(d.diff)diffView(e,d.diff);
  if(f.prompt!==undefined){
    if(d.diff)fold(e,'本轮原始 Prompt',f.prompt);else block(d.kind==='qa'?a:e,'原始 Prompt',f.prompt);
    const pair=el('div',undefined,'pair');block(pair,'模型原始回答',f.raw_answer??f.text??'未记录');
    if('expected' in f)block(pair,'标准答案 · 评分侧',f.expected);e.append(pair);
  }else if(!d.diff && f.kind==='dialogue')e.append(el('p','这一轮没有可唯一核对的 Prompt。','note'));
  const rest={...f};for(const k of ['prompt','raw_answer','expected','tool_result','judge'])delete rest[k];
  if(f.prompt!==undefined)delete rest.text;
  if(Object.keys(rest).length){if(d.diff||f.prompt!==undefined||f.kind==='dialogue')fold(e,'其余原始字段',rest);else block(e,'保存的记录',rest);}
}
async function refresh(){
  const ticket=++sequence;
  try{
    const runs=await get('/api/review');if(ticket!==sequence)return;
    if(JSON.stringify(runs)!==runRevision){
      runRevision=JSON.stringify(runs);$('runs').replaceChildren(...runs.map(r=>new Option(r.dataset+' / '+r.batch+qaResultLabel(r),r.id)));
    }
    const selected=param('run')||runs[0]?.id;
    const run=runs.find(r=>r.id===selected);
    if(!run)throw Error(runs.length?'所选运行已不可用':'尚无构造记录');
    showQaResult(runs,run.dataset);
    $('runs').value=selected;const base='/api/review/'+selected,view=await get(base);
    if(ticket!==sequence)return;
    const signature=JSON.stringify([selected,view]);
    if(signature!==revision){
      const saved=revision ? {
        y:window.scrollY, entries:$('entries').scrollTop,
        open:[...document.querySelectorAll('.workspace details[open] summary')].map(s=>s.textContent),
        pres:[...document.querySelectorAll('.workspace pre')].map(n=>n.scrollTop)
      } : null;
      const stages=[...new Set(view.groups.map(g=>g.stage))];
      const stage=Number(param('stage'))||stages[0]||1;
      const all=view.groups.filter(g=>g.stage===stage);
      let group=all.find(g=>g.id===param('group'));
      const caseMatch=param('case') && all.find(g=>g.case===param('case'));
      const preferred=caseMatch||all.find(g=>g.status==='已人工锁定')||all.find(g=>g.title.includes('QA 校准'))||all.find(g=>g.title.includes('沟通记录'))||all[0];
      if(!group && param('group'))throw Error('所选记录已不可用');
      group=group||preferred;
      change({run:selected,stage,group:group?.id});
      $('summary').textContent=view.summary;
      $('metadata').textContent=(run.kind==='legacy'?'单题产物归档':'项目批次产物')+' · '+run.dataset+' · '+(run.version?'版本 '+run.version.slice(0,12)+' · ':'')+run.batch;
      $('stop').hidden=!view.reasons?.length;
      $('stop').textContent=view.reasons?.length?'记录的停止原因 · '+view.reasons.join(' / '):'';
      const counts=Object.values(view.counts||{});
      if(counts.length && counts.every(Boolean)){
        const total=counts.reduce((n,c)=>n+c.total,0),scored=counts.reduce((n,c)=>n+c.scored,0);
        $('metadata').textContent+=' · QA 已判分 '+scored+' / 已保存 '+total+' 次';
      }
      $('stages').replaceChildren(...names.map((n,i)=>{
        const b=item((i+1)+'  '+n,i+1===stage,()=>go({stage:i+1,group:null,round:null,turn:null,file:null,case:null,anchor:null,context:null,topic:null}),'stage');
        b.append(el('small',stages.includes(i+1)?'查看已有记录':'本次尚未产生'));return b;
      }));
      for(const id of ['cases','groups','filters','entries','activity','evidence'])$(id).replaceChildren();
      if(all.length){
        const caseBox=$('cases'),caseIds=[...new Set(all.map(g=>g.case).filter(Boolean))];
        if(caseIds.length){
          picker(caseBox,'题目',[['','全部题目'],...caseIds.map(c=>[c,c])],param('case'),c=>go({case:c,group:(all.find(g=>g.case===c)||preferred).id,round:null,turn:null,file:null}));
          const verdicts=new Map(all.filter(g=>stage===1&&g.case&&g.status).map(g=>[g.case,g.status]));
          if(verdicts.size)caseBox.append(el('p',[...verdicts].map(([c,s])=>c+' '+s).join(' · '),'note'));
        }
        const visible=all.filter(g=>!param('case')||g.case===param('case')||!g.case);
        picker($('groups'),'尝试 / 记录',visible.map(g=>[g.id,g.title+(g.status?' · '+g.status:'')]),group.id,id=>go({group:id,round:null,turn:null,file:null,anchor:null,context:null}));
        const api=base+'/'+group.id,rows=await get(api);if(ticket!==sequence)return;
        let filtered=rows;
        if(rows.some(r=>r.anchor)){
          for(const [key,label] of [['anchor','记忆条件'],['context','环境']]){
            const vals=[...new Set(rows.map(r=>r[key]).filter(Boolean))];
            picker($('filters'),label,[['','全部'],...vals.map(v=>[v,anchorNames[v]||v])],param(key),v=>go({[key]:v,round:null,turn:null,file:null}));
            if(param(key))filtered=filtered.filter(r=>r[key]===param(key));
          }
          $('filters').append(el('p','当前 '+filtered.length+' / 已保存 '+rows.length+' 条','note'));
        }
        if(!group.case && rows.some(r=>r.case)){
          const cases=[...new Set(rows.map(r=>r.case).filter(Boolean))];
          picker($('filters'),'沟通所属题目',[['','整段沟通'],...cases.map(c=>[c,c])],param('topic'),c=>go({topic:c,round:null,file:null}));
          if(param('topic'))filtered=filtered.filter(r=>r.case===param('topic'));
        }
        const key=param('round')||filtered[0]?.id;
        const chosen=filtered.find(r=>r.id===key);
        $('entries').replaceChildren(...filtered.map(r=>item(r.title,r.id===key,()=>go({round:r.id,turn:null,file:null}))));
        if(chosen && !saved){
          const node=$('entries').querySelector('[aria-current=true]');
          if(node)$('entries').scrollTop+=node.getBoundingClientRect().top-$('entries').getBoundingClientRect().top;
        }
        if(chosen){
          change({round:key});let endpoint=api+'/'+key;
          if(param('turn'))endpoint+='/'+param('turn');
          const d=await get(endpoint);if(ticket!==sequence)return;
          renderDetail(d,endpoint);
          if(param('turn')){
            const parent=await get(api+'/'+key);if(ticket!==sequence)return;
            if(parent.turns)picker($('activity'),'Coding 轮次',parent.turns.map(t=>[t.id,t.title]),param('turn'),v=>go({turn:v,file:null}));
          }
        }else $('activity').append(el('p',key?'所选轮次不可用':'尚无已保存的轮次','empty'));
      }else $('activity').append(el('p','本次尚未产生','empty'));
      if(saved){
        $('entries').scrollTop=saved.entries;
        document.querySelectorAll('.workspace details').forEach(d=>{if(saved.open.includes(d.querySelector('summary').textContent))d.open=true;});
        document.querySelectorAll('.workspace pre').forEach((n,i)=>{n.scrollTop=saved.pres[i]||0;});
        window.scrollTo(0,saved.y);
      }
      revision=signature;
    }
    $('network').textContent='● 已连接 · 只读';
  }catch(err){
    if(ticket!==sequence)return;
    window.dispatchEvent(new Event('ctm-index-read-failed'));
    $('network').textContent='读取中断 · 正在重连';
    if(!revision){$('activity').textContent=err.message;$('evidence').replaceChildren();}
  }
}
$('runs').onchange=()=>{url.search='';go({run:$('runs').value});};
window.addEventListener('ctm-index',({detail:s})=>{
  if(s.reset || s.changed.includes('runs') || s.changed.includes(param('run')))refresh();
});
