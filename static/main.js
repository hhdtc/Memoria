const $=s=>document.querySelector(s), dialog=$('dialog'), menu=$('#menu')
const paths={
 moon:'M20 14A9 9 0 0 1 10 4a9 9 0 1 0 10 10M17 3v6m-3-3h6',
 panel:'M4 4h16q2 0 2 2v12q0 2-2 2H4q-2 0-2-2V6q0-2 2-2M9 4v16',
 right:'M9 6l6 6-6 6',down:'M6 9l6 6 6-6',arrow:'M6 18L18 6M7 6h11v11',
 plus:'M12 5v14M5 12h14',x:'M6 6l12 12M18 6L6 18',
 search:'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
 grid:'M4 3h5q1 0 1 1v5q0 1-1 1H4q-1 0-1-1V4q0-1 1-1M15 3h5q1 0 1 1v5q0 1-1 1h-5q-1 0-1-1V4q0-1 1-1M4 14h5q1 0 1 1v5q0 1-1 1H4q-1 0-1-1v-5q0-1 1-1M15 14h5q1 0 1 1v5q0 1-1 1h-5q-1 0-1-1v-5q0-1 1-1',
 list:'M4 6h.5m4 0H21M4 12h.5m4 0H21M4 18h.5m4 0H21',
 filter:'M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M18 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
 sort:'M7 20V4l-4 4m8-4h10M11 10h7m-7 6h4',
 pin:'M8 3h8l-1 8 4 3v2H5v-2l4-3zM12 16v6',
 trash:'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7',
 layers:'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
 book:'M6 3h13v18H6a2 2 0 0 1 0-4h13M4 19V5q0-2 2-2M9 3v14',
 plug:'M14 7l4-4m0 8 4-4M12 5l8 8M13 6l-4 4q-3 3 0 6t6 0l4-4M9 16l-6 6',
 database:'M21 6a9 3.5 0 1 1-18 0 9 3.5 0 1 1 18 0M3 6v12a9 3.5 0 0 0 18 0V6M3 12a9 3.5 0 0 0 18 0',
 user:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M5 21v-2q0-5 7-5t7 5v2',
 dots:'M5 12h.2M12 12h.2M19 12h.2',
 edit:'M15 5l4 4M3 21l5-1L21 7q1-1 0-2l-2-2q-1-1-2 0L4 16z',
 history:'M3 12a9 9 0 1 1 2 6M3 5v7h6m3-5v6l4 2',
}
const icon=(name,color='currentColor')=>`<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="${color}" stroke-linecap="round" stroke-linejoin="round" stroke-width="${name==='dots'?3:1.75}"><path d="${paths[name]}"/></svg>`
document.querySelectorAll('i[data-icon]').forEach(i=>i.outerHTML=icon(i.dataset.icon))
const esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;')
const labels={all:'全部记忆',pin:'已置顶',trash:'回收站'}
let data={items:[],books:{},tags:[]},tab='all',book='',tag='',view=localStorage.view==='list'?'list':'grid',limit=24,order='最近更新',tick=0,timer,toastTimer,current
const q=$('#query')
const btn=(op,text,cls='',val='')=>`<button type="button" class="${cls}" data-do="${op}" data-val="${esc(val)}">${text}</button>`
function toast(t){
 clearTimeout(toastTimer);$('#toast').textContent=t;$('#toast').hidden=false
 toastTimer=setTimeout(()=>$('#toast').hidden=true,3500)
}
async function api(op,args={}){
 const res=await fetch('/api',{method:'POST',headers:{'Content-Type':'application/json','X-Memoria':'1'},body:JSON.stringify({op,...args})})
 if(!res.headers.get('content-type')?.includes('json'))throw Error('服务暂不可用，请稍后重试')
 const d=await res.json()
 if(!res.ok)throw Error(d.error)
 return d
}
function nav(){
 let colors=['#d47750','#668f83','#738ab6','#b78aca','#b69b4c']
 let row=(op,name,pic,count,active,value)=>btn(op,pic+'<span>'+esc(name)+'</span><small>'+count+'</small>',active?'active':'',value)
 $('#nav').innerHTML='<h4>记忆库</h4>'+Object.keys(labels).map((k,i)=>row('tab',labels[k],icon(['layers','pin','trash'][i]),[data.count,data.pins,data.trash][i],tab===k&&!book&&!tag,k)).join('')+
 btn('dreams',icon('moon')+'梦境整理')+
 '<h4>笔记本<button title="在新笔记本中写入记忆" data-do="newbook">'+icon('plus')+'</button></h4>'+
 Object.entries(data.books).map(([k,c],i)=>row('book',k,icon('book',colors[i%5]),c,book===k,k)).join('')+
 '<h4>常用标签'+(data.tags.length?btn('tags','全部 '+icon('right')):'')+'</h4><div class="tags">'+
 data.tags.slice(0,8).map(([k])=>btn('tag','<b>#</b><span>'+esc(k)+'</span>',tag===k?'active':'',k)).join('')+'</div>'
}
function when(t){
 let mins=Math.floor((Date.now()-Date.parse(t))/60000)
 return mins<1?'刚刚':mins<60?mins+' 分钟前':mins<1440?Math.floor(mins/60)+' 小时前':mins<10080?Math.floor(mins/1440)+' 天前':new Date(t).toLocaleDateString()
}
function card(n){
 const pic=n.author==='我'?'<span class="avatar">'+icon('user')+'</span>':`<img src="${n.author==='Claude'?'claude':'openai'}.svg" alt="">`
 return `<article data-id="${n.id}" tabindex="0" aria-label="${esc(n.title)}"><div class="meta">${pic}${esc(n.author)}<time title="${new Date(n.updated).toLocaleString()}"> · ${when(n.updated)}</time><div class="grow"></div>
 ${n.pinned&&!n.deleted?'<button title="取消置顶" class="pin" data-do="pin">'+icon('pin')+'</button>':''}
 <button title="更多操作" data-do="menu">${icon('dots')}</button></div>
 <h3>${esc(n.title)}</h3><p>${esc(n.excerpt||n.content)}</p>
 <footer>${n.tags.map(t=>btn('tag',esc(t),'chip',t)).join('')}</footer></article>`
}
function draw(){
 nav()
 const title=book||(tag?'# '+tag:labels[tab])
 $('#heading').textContent=$('#page').textContent=title
 $('#desc').textContent=tab==='trash'?'已移除的记忆可在这里恢复':book?'此笔记本中的共享记忆':tag?'带有此标签的共享记忆':tab==='pin'?'需要随时查看的重要记忆':'集中管理你与 Codex、Claude 的共享记忆'
 $('#online').textContent=data.demo?'示例库在线':'本地库在线'
 $('#count').textContent=q.value?'找到 '+data.total+' 条相关记忆':'共 '+data.total+' 条记忆'
 $('#sort span').textContent=order
 $('#filter').classList.toggle('active',!!(!$('#river').checked||$('#source').value||$('#since').value||$('#until').value))
 $('#cards').className=view
 for(let k of ['grid','list']) $('[data-do="'+k+'"]').classList.toggle('active',view===k)
 $('#cards').innerHTML=data.items.map(card).join('')||'<div class="empty"><h3>暂无记忆</h3><p>试试其他关键词，或调整筛选条件</p>'+btn('all','查看全部','control')+'</div>'
 $('#more').hidden=data.total<=limit
}
async function load(){
 const id=++tick
 try{
  const d=await api('list',{book,tag,pinned:tab==='pin',deleted:tab==='trash',q:q.value,use_river:$('#river').checked,author:$('#source').value,since:$('#since').value,until:$('#until').value,limit,order})
  if(id!==tick)return
  data=d;draw()
 }catch(e){toast(e.message);$('#online').textContent='连接异常'}
}
function modal(title,html){
 dialog.innerHTML='<div class="row"><h2>'+esc(title)+'</h2><button title="关闭" data-do="close">'+icon('x')+'</button></div>'+html+'<div class="error"></div>'
 if(!dialog.open)dialog.showModal()
}
let dreamPage=0
async function dreamPanel(message=''){
 const d=await api('dreams',{offset:dreamPage})
 const rows=d.items.map(item=>{
  const state=item.status==='dismissed'?'已忽略':item.status==='accepted'?(item.kind==='待核对'?'已阅':'已采纳'):item.kind==='待核对'?'待核对':item.confidence>=.72?'自动关联':'待审核'
  const action=(status,label,cls='')=>btn('review',label,cls,item.key+'|'+status)
  return `<section class="pair">
   <div class="row"><b>${esc(item.kind)}</b><small>${esc(item.book)}</small><div class="grow"></div><small>${state}</small></div>
   <p>${esc(item.why)}${item.group.length?'　·　同组记忆 '+item.group.map(i=>'#'+i).join('、'):''}</p>
   <div class="quote">${esc(item.summary)}</div>
   ${item.insight?'<p class="insight">模型联想 · 仅供参考<br>'+esc(item.insight)+'</p>':''}
   <div class="row">
    ${[item.a,item.b].map((id,i)=>btn('inspect','#'+id+' v'+(i?item.bv:item.av),'chipLink',id+'|'+(i?item.bv:item.av))).join('')}
    <div class="grow"></div>
    ${item.status==='pending'?action('dismissed','忽略')+action('accepted',item.kind==='待核对'?'标记已阅':'采纳关联','adopt'):action('pending','撤销')}
   </div>
  </section>`
 }).join('')
 const scroll=$('.pairs')?.scrollTop||0
 modal('梦境整理',`<div class="dreamBody">
  <p>按笔记本回看旧记忆，提取原文并连接相关条目。采纳会加强检索关联，忽略会移除关联，原文始终保留。</p>
  <div class="dreamControls"><label><input type="checkbox" data-do="auto" ${d.enabled?'checked':''}> 停止写入 10 分钟后自动整理</label>
   ${btn('dreamRun',icon('moon')+'立即整理','primary')}</div>
  <p class="last">${d.last_run?'上次整理 · '+new Date(d.last_run).toLocaleString():'尚未整理'} · ${d.total} 条建议 · ${d.clusters} 个关联组${d.dirty?' · 有新变化':''}<br>${d.model?'本地模型 · '+esc(d.model):'本地摘录模式'}${message?'　'+esc(message):''}</p>
  <div class="pairs">${rows||'<p class="empty">暂无关联。添加同一主题的两条记忆后再试。</p>'}</div>
  ${d.total>100?'<div class="row">'+(dreamPage?btn('dreamPrev','上一页'):'')+(dreamPage+100<d.total?btn('dreamNext','下一页'):'')+'</div>':''}
 </div>`)
 $('.pairs').scrollTop=scroll
}

function detail(n){
 current=n
 modal(n.title,`<p>${esc(n.book)}　·　${esc(n.author)} 创建　·　v${n.version}</p>
 <p>${esc(n.editor)} 于 ${new Date(n.updated).toLocaleString()} 更新</p>
 ${n.reasons?'<p>召回依据　'+esc(n.reasons.join(' / '))+'</p>':''}
 <div class="prose">${esc(n.content)}</div>
 ${n.tags.map(t=>btn('tag',esc(t),'chip',t)).join(' ')}
 <div class="row">${btn('history',icon('history')+'版本记录')}<div class="grow"></div>${n.deleted?btn('restore','恢复','primary'):btn('trash','移至回收站','danger')+btn('edit','编辑','primary')}</div>`)
}
function edit(n={},newbook=false){
 current=n
 modal(n.id?'编辑记忆':newbook?'新建笔记本与首条记忆':'新建记忆',`<form>
 <label>标题<input name="title" required maxlength="120" value="${esc(n.title||'')}" placeholder="一句话概括这条记忆"></label>
 <label>内容<textarea name="content" required maxlength="20000" placeholder="记录偏好、决定或值得保留的经验…">${esc(n.content||'')}</textarea></label>
 <label>笔记本<input required list="books" name="book" maxlength="40" placeholder="输入新笔记本名称，或选择已有笔记本" value="${esc(newbook?'':n.book||book||'默认笔记本')}"></label>
 <datalist id="books">${Object.keys(data.books).map(b=>'<option value="'+esc(b)+'">').join('')}</datalist>
 <label>标签<input name="tags" value="${esc(n.tags?.join(', ')||tag)}" placeholder="用逗号分隔，最多 16 个"></label>
 <label><input type="checkbox" name="pinned" ${n.pinned||tab==='pin'?'checked':''}> 置顶记忆</label>
 <div class="row"><div class="grow"></div>${btn('close','取消')}<button class="primary">保存记忆</button></div></form>`)
 const form=$('form')
 form.elements[newbook?'book':'title'].focus()
 form.onsubmit=async e=>{
  e.preventDefault()
  let note=Object.fromEntries(new FormData(form))
  note.tags=note.tags.split(/[,，]/).map(t=>t.trim()).filter(Boolean)
  note.pinned=!!note.pinned
  const save=form.querySelector('.primary')
  save.disabled=true
  try{
   await api('save',{note,id:n.id,version:n.version})
   dialog.close();toast('记忆已保存')
   if(!n.id)select('book',note.book.trim());else if(book&&book!==note.book.trim())select('book',note.book.trim());else load()
  }catch(err){$('.error').textContent=err.message}finally{save.disabled=false}
 }
}
function clearQuery(){
 q.value='';$('#clear').hidden=true;$('kbd').hidden=false;order='最近更新'
}
function reset(){
 $('#river').checked=true
 for(let el of ['source','since','until'])$('#'+el).value=''
}
function select(op,val){
 dialog.close()
 if(innerWidth<=850)document.body.classList.remove('collapsed')
 book=op==='book'?val:'';tag=op==='tag'?val:'';tab=op==='tab'?val:'all'
 clearQuery();reset();limit=24;load();window.scrollTo(0,0)
}
function popup(el,html){
 menu.innerHTML=html;menu.hidden=false
 let r=el.getBoundingClientRect()
 menu.style.top=(r.bottom+menu.offsetHeight+8>innerHeight?r.top-menu.offsetHeight:r.bottom+4)+'px'
 menu.style.left=Math.max(5,r.right-menu.offsetWidth)+'px'
}
document.addEventListener('click',async e=>{
 const el=e.target.closest('[data-do]'),a=e.target.closest('article')
 menu.hidden=true
 if(a)current=data.items.find(n=>n.id===+a.dataset.id)
 if(!el){if(a)detail(current);return}
 const {do:op,val}=el.dataset,n=current
 try{
 switch(op){
 case 'dreams':dreamPage=0;await dreamPanel();break
 case 'dreamNext':dreamPage+=100;await dreamPanel();break
 case 'dreamPrev':dreamPage=Math.max(0,dreamPage-100);await dreamPanel();break
 case 'dreamBack':await dreamPanel();break
 case 'dreamRun':{
  el.disabled=true;el.textContent='正在整理…'
  try{
   const result=await api('consolidate')
   if(dialog.open&&$('.dreamBody')){
    dreamPage=0
    await dreamPanel(result.busy?'已有任务运行中':result.stale?'来源有变，请重试':'新增 '+result.new+' 组')
   }
   load()
  }finally{el.disabled=false;el.textContent='立即整理'}
  break}
 case 'review':{
  const [key,status]=val.split('|')
  await api('review',{key,status});await dreamPanel();load();break}
 case 'inspect':{
  const [id,version]=val.split('|').map(Number)
  const src=await api('source',{id,version})
  modal(src.title,'<p>'+esc(src.book)+' · '+esc(src.author)+' · v'+version+'</p><div class="prose">'+esc(src.content)+'</div>'+btn('dreamBack','返回梦境整理','control'))
  break}
 case 'auto':await api('auto',{enabled:el.checked});await dreamPanel();break
 case 'close':dialog.close();break
 case 'sidebar':document.body.classList.toggle('collapsed');break
 case 'all':case 'tab':case 'book':case 'tag':select(op,val);break
 case 'tags':modal('全部标签','<div class="tags">'+data.tags.map(([t,c])=>btn('tag',esc(t)+' · '+c,'',t)).join('')+'</div>');break
 case 'list':case 'grid':view=localStorage.view=op;draw();break
 case 'filter':$('#filters').hidden=!$('#filters').hidden;break
 case 'reset':reset();load();break
 case 'clear':clearQuery();load();q.focus();break
 case 'more':limit+=24;load();break
 case 'sort':popup(el, [...(q.value?['相关程度']:[]),'最近更新','最早创建','最新创建'].map(t=>btn('order',t,'',t)).join(''));break
 case 'order':order=val;load();break
 case 'new':case 'newbook':edit({},op==='newbook');break
 case 'edit':edit(n);break
 case 'menu':popup(el,(n.deleted?btn('restore','恢复'):btn('edit',icon('edit')+'编辑')+btn('pin',icon('pin')+(n.pinned?'取消置顶':'置顶')))+btn('history',icon('history')+'版本记录')+(n.deleted?'':btn('trash',icon('trash')+'移至回收站','danger')));break
 case 'pin':case 'trash':case 'restore':
  await api(op,{id:n.id,version:n.version});dialog.close();load();toast(op==='trash'?'已移至回收站':op==='restore'?'已恢复':'置顶状态已更新');break
 case 'history':{
  const snapshots=await api(op,{id:n.id})
  modal('版本记录',snapshots.map((v,i)=>`<details ${i?'':'open'}><summary>v${v.version} · ${esc(v.editor)} · ${new Date(v.updated).toLocaleString()} ${v.deleted?'已移除':''}</summary><b>${esc(v.title)}</b><p>${esc(v.book)} · ${esc(v.tags.join(' / '))}</p><div class="prose">${esc(v.content)}</div></details>`).join(''));break}
 case 'status':modal('存储与索引',`<p>${data.demo?'当前为独立示例库，请勿写入敏感资料。':'当前为共享记忆库。'}共 ${data.count} 条记忆，回收站 ${data.trash} 条。</p><div class="prose">SQLite · WAL\n${data.semantic?'多语言 MiniLM · 384 维本地向量':'向量模型未安装 · 运行 python download.py 后重启并执行 python app.py reindex'}\nBM25 关键词检索 · 双曲距离 · 两跳标签传播 · 时间衰减</div><p>来源标识代表创建者。回收站和历史版本保留原文。日期筛选按 UTC 创建日期计算。</p>`);break
 case 'guide':{
  const cmd=data.compose?'docker compose -f "/path/to/Memoria/compose.yaml" exec -T memoria python app.py':'/path/python /path/app.py'
  const tip=data.compose?'在宿主机上执行以下命令，将 compose.yaml 路径换为实际绝对路径。使用时请保持容器运行。':'在项目目录安装依赖后，使用同一个 Python 环境注册 MCP 服务。将下方路径换为本机实际绝对路径。'
  modal('接入共享记忆',`<p>${tip}</p>
  <h3>Codex</h3><pre>codex mcp add memoria -- ${cmd} mcp --agent Codex</pre>
  <h3>Claude Code</h3><pre>claude mcp add --scope user memoria -- ${cmd} mcp --agent Claude</pre>
  <p>重启客户端后，尝试让 Codex 保存一条记忆，再让 Claude 用 memory_search 搜索。自动召回配置见 README。${data.demo?'此预览使用示例库，命令默认连接正式库。':''}</p>`);break
 }
 }
 }catch(err){if(dialog.open)$('.error').textContent=err.message;else toast(err.message)}
})
q.oninput=()=>{
 $('#clear').hidden=!q.value;$('kbd').hidden=!!q.value;order=q.value?'相关程度':'最近更新';limit=24
 clearTimeout(timer);timer=setTimeout(load,240)
}
$('#filters').onchange=()=>load()
document.onkeydown=e=>{
 if(e.key==='Escape')menu.hidden=true
 if(dialog.open)return
 if(e.key==='/'&&e.target!==q){e.preventDefault();q.focus()}
 if(e.key==='Enter'&&e.target.matches('article'))e.target.click()
}
window.addEventListener('focus',()=>{if(!dialog.open)load()})
window.addEventListener('scroll',()=>menu.hidden=true)
load()
setInterval(async()=>{
 if(document.hidden||dialog.open||!menu.hidden)return
 try{
  const revision=await api('revision')
  if((revision!==data.revision||$('#online').textContent==='连接异常')&&!dialog.open&&menu.hidden)load()
 }catch{ $('#online').textContent='连接异常' }
},5000)
