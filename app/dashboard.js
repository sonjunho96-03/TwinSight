const $=id=>document.getElementById(id),head=$('head'),app=$('app'),modal=$('modal')
const paths={scan:'M3 8V4h5m8 0h5v4m0 8v4h-5m-8 0H3v-4M3 12h18',box:'M12 2 2 7v10l10 5 10-5V7L12 2ZM2 7l10 5 10-5M12 12v10M7 4.5l10 5',clock:'M12 7v5l3 2M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0',rent:'M4 13v7h16v-7M12 15V3m-5 5 5-5 5 5',back:'M4 13v7h16v-7M12 3v12m-5-5 5 5 5-5',x:'M6 6l12 12M18 6 6 18',plus:'M5 12h14M12 5v14',check:'M4 12l5 5L20 6',arrow:'M4 12h16m-6-6 6 6-6 6',bag:'M4 7h16l1 14H3L4 7Zm4 2V6a4 4 0 0 1 8 0v3',user:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21a8 8 0 0 1 16 0',info:'M12 11v5m0-9v.1M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0'}
function icon(k,s=19){return '<svg aria-hidden="true" width="'+s+'" height="'+s+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"><path d="'+paths[k]+'"/></svg>'}
const brand='<div class="brand"><img src="/team.png" width="178" height="60" alt="TwinSight"></div>'
const escapeText=s=>s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
let timer
function toast(s){clearTimeout(timer);$('toast').textContent=s;$('toast').hidden=false;timer=setTimeout(()=>$('toast').hidden=true,3000)}
function btn(label,fn,cls='',disabled=false){return '<button type="button" class="'+cls+'" onclick="'+fn+'" '+(disabled?'disabled':'')+'>'+label+'</button>'}
function popup(s){modal.innerHTML=s;if(!modal.open)modal.showModal()}
function day(n=0){
 const d=new Date(Date.now()+9*3600000+n*86400000)
 return d.toISOString().slice(0,10)
}
function left(d){return Math.round((Date.parse(d)-Date.parse(day()))/86400000)}
function stamp(d){return d.replaceAll('-','.')+' ('+'일월화수목금토'[new Date(d).getUTCDay()]+')'}
function tag(d){
 let n=left(d)
 return '<span class="badge '+(n<0?'late':n<=1?'warn':'')+'">'+(n<0?-n+'일 연체':n===0?'오늘까지':n===1?'내일까지':n+'일 남음')+'</span>'
}
function showDue(){
 let d=$('dueDate').value
 let valid=d&&d>=day()&&d.length===10
 $('dueInfo').textContent=valid?stamp(d)+'까지 · '+(left(d)===0?'당일 반납':left(d)+'일 남음'):'오늘 이후의 유효한 날짜를 선택해 주세요.'
 $('finalRent').disabled=!valid
}
function setDue(n){$('dueDate').value=day(n);showDue()}
function dates(){
 return '<div class="dates"><div class="row"><small>대여 시작일</small>'+stamp(day())+'</div><label>반납 예정일<input type="date" id="dueDate" required min="'+day()+'" value="'+day(3)+'" oninput="showDue()"></label><div class="quick">'+[0,1,3,7].map((n,i)=>btn(['오늘','내일','3일 후','7일 후'][i],'setDue('+n+')')).join('')+'</div><p id="dueInfo" class="sub" role="status"></p></div>'
}
let data,page=0,mode=0,cart=[],last=null,busy=false
const esc=escapeText, action=()=>mode?'반납':'대여', op=()=>mode?'return':'rent'
const deviceNames = {
  '5V4A':'5V 4A 어댑터', 'hdmi':'HDMI 케이블', 'jetson':'젯슨 보드',
  'microphone':'마이크', 'pi':'라즈베리 파이', 'screw_driver':'드라이버',
  'sd-reader':'SD 카드 리더기', 'speaker':'스피커', 'usb-serial':'USB 시리얼 모듈',
  'web_camera':'웹캠'
}
const equipment = id => data.equipment.find(e=>e.id==id)
const deviceName = e => esc(Object.hasOwn(deviceNames,e.label)?deviceNames[e.label]:e.name)
const item = id => deviceName(equipment(id))
function product(id,quantity,compact=false) {
 const e=equipment(id)
 const thumb='<span class="thumb">'+equipmentArt(e.label)+'</span>'
 return `<div class="product${compact?' compact':''}">
  ${e.label==='pi'?'<a href="https://www.raspberrypi.com/" aria-label="Raspberry Pi 공식 홈페이지 (새 창)" target="_blank" rel="noopener noreferrer">'+thumb+'</a>':thumb}
  <strong>${deviceName(e)}</strong>
  ${quantity?'<span class="qty">'+quantity+'개</span>':''}
 </div>`
}
function batchItems(items){
 return Object.entries(items).map(([id,n])=>product(id,n,true)).join('')
}
function loanCard(r) {
 return `<article class="loan">
  ${product(r.equipment_id,r.quantity)}
  <div class="row loan-date"><span>대여일</span><time>${esc(r.stamp.slice(0,10).replaceAll('-','.'))}</time></div>
  <div class="row loan-date"><span>반납 예정일</span><b>${r.due?stamp(r.due):'미지정'}</b></div>
  ${r.due?tag(r.due):''}
 </article>`
}
const sum=o=>Object.values(o).reduce((a,b)=>a+b,0)
const total=()=>cart.reduce((a,c)=>{for(let k in c.items)a[k]=(a[k]||0)+c.items[k];return a},{})
const mine=id=>data.loans.filter(l=>l.equipment_id===id).reduce((a,r)=>a+r.quantity,0)
async function api(path,body){
 const r=await fetch('/api/'+path,body?{method:'POST',headers:{'X-Twin':'1','Content-Type':'application/json'},body:JSON.stringify({...body,uid:data?.uid})}:{})
 const j=await r.json()
 if(r.status===401){reset();auth(false);throw Error(j.error)}
 if(!r.ok)throw Error(j.error)
 return j
}
function reset(){adminFilter='all';searchText='';data=null;page=mode=0;last=null;cart=[];head.innerHTML=app.innerHTML=''}
modal.oncancel=e=>{if(!data||busy)e.preventDefault()}
function auth(join) {
 const affiliation = `<label>소속
  <select name="affiliation" required>
   <option value="" disabled selected hidden>찾기</option>
   <option>온디바이스 AI SW개발1기</option>
   <option>온디바이스 AI SW개발2기</option>
  </select>
 </label>`
 popup(`<div class="entry">
  <div class="lab" aria-hidden="true"></div>
  <form id="auth">
   ${brand}
   <h2>${join?'회원가입':'실습 장비 대여실'}</h2>
   <label>이름<input name="name" autocomplete="username" placeholder="이름 입력" required maxlength="16"></label>
   ${join?affiliation:''}
   <label>비밀번호<input type="password" name="password" autocomplete="${join?'new':'current'}-password" placeholder="${join?'4자 이상':'비밀번호 입력'}" minlength="4" required></label>
   <div class="error" id="error" role="alert"></div>
   <button class="primary">${join?'가입하고 시작하기':'로그인'}</button>
   <div class="switch">${join?'이미 가입하셨나요?':'처음 이용하시나요?'}${btn(join?'로그인':'회원가입','auth('+!join+')','quiet')}</div>
  </form>
 </div>`)
 $('auth').onsubmit=async e=>{
  e.preventDefault()
  const f=e.target
  $('error').textContent=''
  for(const el of f.querySelectorAll('button'))el.disabled=true
  try{await api(join?'join':'login',Object.fromEntries(new FormData(f)));await go(-1)}
  catch(err){if($('error'))$('error').textContent=err.message}
  finally{for(const el of f.querySelectorAll('button'))el.disabled=false}
 }
}
async function go(p){
 if(busy)return
 try{
  let next=await api('state')
  if(data&&data.uid!==next.uid)reset()
  data=next;page=data.admin?(p===1?1:0):p<0?(data.loans.length?2:0):p
  modal.close();modal.innerHTML='';render()
 }catch(e){if(e.message==='로그인이 필요합니다.')return;if($('auth'))$('error').textContent=e.message;else toast(e.message)}
}
async function logout(){
 if(busy||cart.length&&!confirm('검수 목록을 비우고 로그아웃할까요?'))return
 try{await api('logout',{});reset();auth(false)}catch(e){toast(e.message)}
}
function change(m){
 if(busy||m!==mode&&cart.length&&!confirm('작업을 바꾸면 검수 목록이 비워집니다. 계속할까요?'))return
 if(m!==mode){cart=[];last=null}
 mode=m;page=0;render()
}
function table(cols,rows){
 return '<div class="scroll"><table><thead><tr>'+cols.map(c=>'<th>'+c+'</th>').join('')+'</tr></thead><tbody>'+
 (rows.map(row=>'<tr>'+row.map((x,i)=>'<td data-field="'+cols[i]+'"><div class="cell">'+x+'</div></td>').join('')+'</tr>').join('')||'<tr><td colspan="5">아직 이용 내역이 없습니다.</td></tr>')+'</tbody></table></div>'
}
// The admin response is a read-only snapshot. Refresh via the same authenticated endpoint.
let adminFilter='all', searchText=''
function adminPage() {
 const history=page===1
 head.innerHTML=brand+'<nav>'+['대여 현황','전체 이력'].map((label,i)=>
  btn(icon(i?'clock':'bag')+label,'adminGo('+i+')',page===i?'on':'')).join('')+
  '</nav><div class="id"><span class="badge">관리자</span>'+btn('로그아웃','logout()','quiet')+'</div>'
 const counts=rows=>rows.reduce((a,r)=>a+r.quantity,0)
 const metrics=[
  ['대여 인원',new Set(data.loans.map(r=>r.user_id)).size,'명',''],
  ['미반납 장비',counts(data.loans),'개',''],
  ['오늘 반납 예정',counts(data.loans.filter(r=>r.due===day())),'개','warn'],
  ['연체 장비',counts(data.loans.filter(r=>r.overdue)),'개','late']
 ]
 const filters=history?[['all','전체'],['rent','대여'],['return','반납'],['lateBack','연체 후 반납']]:
  [['all','미반납 전체'],['late','연체'],['today','오늘까지'],['before','기한 여유']]
 app.innerHTML=`<div class="admin-top">
  <div><h1>장비 대여 관리</h1><p class="sub">${stamp(day())} 기준 · 미반납 수량에 연체 장비가 포함됩니다.</p></div>
  ${btn('새로고침','go(page)')}
 </div>
 <div class="metrics">${metrics.map(([title,n,unit,style])=>'<div class="metric '+style+'"><span>'+title+'</span><b>'+n+unit+'</b></div>').join('')}</div>
 <section class="card inside">
  <div class="admin-top">
   <h2>${icon(history?'clock':'bag')}${history?'전체 대여·반납 이력':'반납할 장비'}<span class="badge" id="rowCount"></span></h2>
   <div class="filters">
    <input id="query" aria-label="이름, 소속, 장비 검색" type="search" placeholder="이름, 소속, 장비 검색">
    <select id="filter" aria-label="조회 구분">${filters.map(([k,v])=>'<option value="'+k+'">'+v+'</option>').join('')}</select>
   </div>
  </div>
  <div id="adminRows" class="admin-table"></div>
 </section>
 <div class="foot">TwinSight · ${data.preview?'PC 모의 검수':'D3-G 테스트 DB'} · 한국 시간 기준</div>`
 $('query').value=searchText
 $('filter').value=adminFilter
 $('query').oninput=e=>{searchText=e.target.value;adminRows()}
 $('filter').onchange=e=>{adminFilter=e.target.value;adminRows()}
 adminRows()
}
function adminGo(i){
 adminFilter='all';searchText='';go(i)
}
function adminRows(){
 const history=page===1
 const word=searchText.trim().toLowerCase()
 const match=r=>{
  const e=equipment(r.equipment_id)
  if(![r.name,r.affiliation||'',e.label,deviceName(e)].some(x=>x.toLowerCase().includes(word)))return false
  switch(adminFilter){
   case 'all':return true
   case 'late':return r.overdue
   case 'today':return r.due===day()
   case 'before':return r.due&&r.due>day()
   case 'lateBack':return r.late_returned>0
   default:return r.action===adminFilter
  }
 }
 const list=(history?data.history:data.loans).filter(match)
 $('rowCount').textContent=list.length+'건'
 const cols=history?['처리 일시','사용자 / 소속','구분','장비','수량','반납 예정일','대여 건별 상태']:
  ['사용자 / 소속','장비','미반납','대여 일시','반납 예정일','상태']
 const rows=list.map(r=>{
  const who='<strong>'+esc(r.name)+'</strong><small>'+esc(r.affiliation||'소속 미지정')+'</small>'
  const equip=product(r.equipment_id,0,true)
  const due=r.due?esc(r.due):'—'
  if(!history)return [who,equip,r.quantity+'개',esc(r.stamp),due,r.due?tag(r.due):'미지정']
  const rent=r.action==='rent'
  const actionTag=rent?'<span class="badge">대여</span>':'<span class="badge good">반납</span>'
  let status='—'
  if(rent){
   status=r.outstanding?(r.outstanding+'개 미반납 '+(r.due?tag(r.due):'')):'반납 완료'
   if(r.returned_at)status+='<small>최근 반납 '+esc(r.returned_at)+'</small>'
   if(r.late_returned)status+='<span class="badge late">연체 후 반납 '+r.late_returned+'개</span>'
  }
  return [esc(r.stamp),who,actionTag,equip,r.quantity+'개',due,status]
 })
 $('adminRows').innerHTML=rows.length?table(cols,rows):
  '<p class="no-results">'+(word||adminFilter!=='all'?'조건에 맞는 기록이 없습니다.':history?'대여·반납 이력이 없습니다.':'미반납 장비가 없습니다.')+'</p>'
}
function render(){
 if(data.admin){adminPage();return}
 head.innerHTML=brand+'<nav>'+['장비 검수','재고 현황','내 장비'].map((n,i)=>btn(icon(['scan','box','clock'][i])+n,'go('+i+')',page===i?'on':'')).join('')+'</nav><div class="id"><span class="avatar">'+icon("user",20)+'</span><span class="identity">'+esc(data.name)+' 님'+(data.affiliation?'<small>'+esc(data.affiliation)+'</small>':'')+'</span>'+btn('로그아웃','logout()','quiet')+'</div>'
 let title=['장비 '+action(),'재고 현황','내 장비'][page]
 let html='<div class="row intro"><div><h1>'+title+'</h1><p class="sub">'+['한 분이 두 카메라를 함께 사용합니다. 카메라마다 장비를 한 개씩 올려 주세요.','장비별 대여 가능 수량과 내가 빌린 수량입니다.','반납 기한이 가까운 장비부터 표시합니다.'][page]+'</p></div>'+(page?btn('검수대로 돌아가기','go(0)'):'<div class="tabs">'+btn(icon('rent')+'대여','change(0)',!mode?'on':'')+btn(icon('back')+'반납','change(1)',mode?'on':'')+'</div>')+'</div>'
 if(page===1)html+='<section class="card inside"><h2>'+icon('box')+'장비 '+data.equipment.length+'종</h2>'+table(['품목','전체','대여 가능','내 미반납'],data.equipment.map(e=>[product(e.id,0,true),e.total,e.available,mine(e.id)]))+'</section>'
 if(page===2)html+='<section class="card inside"><div class="row"><h2>'+icon('bag')+'반납할 장비</h2>'+btn('반납하러 가기','change(1)','primary',!data.loans.length)+'</div><div class="loans">'+(data.loans.map(loanCard).join('')||'미반납 장비가 없습니다.')+'</div></section><section class="card inside"><h2>'+icon('clock')+'이용 내역</h2>'+table(['일시','구분','품목','수량','반납 예정일'],data.history.map(r=>[esc(r.stamp),r.action==='rent'?'대여':'반납',item(r.equipment_id),r.quantity,esc(r.due||'—')]))+'</section>'
 if(!page){
  const cams=[1,2].map(n=>'<div class="cam"><div class="row">카메라 '+n+'<small id="status'+n+'">'+(data.preview?'모의 검수':'연결 대기')+'</small></div>'+(data.preview?'<select aria-label="카메라 '+n+'" id="sample'+n+'"><option value="">비어 있음</option>'+data.equipment.map((e,i)=>'<option value="'+e.label+'" '+(i===n-1?'selected':'')+'>'+deviceName(e)+'</option>').join('')+'</select>':'<div class="feed"><span>영상 대기 중</span><img hidden id="img'+n+'" alt="카메라 '+n+' 영상"></div>')+'</div>').join('')
  html+='<div class="work"><section class="card"><div class="row"><h2><span class="num">01</span>장비 인식</h2><span class="badge">'+(data.preview?'PC 예시':'실시간 카메라')+'</span></div><div class="pair">'+cams+'</div><div class="tools">'+btn(icon('scan')+'체크하고 목록에 추가','scanBatch()','primary',busy||cart.length>=50)+'</div><div id="result" role="status"></div><p class="note">다음 체크 전에는 확인한 장비를 모두 치우고 새 장비만 올려 주세요.</p></section><section class="card basket" id="basket"></section></div>'
  if(data.loans.length)html+='<div class="hint row">'+icon('bag')+'미반납 '+data.loans.reduce((a,r)=>a+r.quantity,0)+'개 '+(data.loans[0].due?tag(data.loans[0].due):'')+btn('내 장비 보기','go(2)','quiet')+'</div>'
 }
 app.innerHTML=html+'<div class="foot">TwinSight · '+(data.preview?'PC 모의 검수':'D3-G 테스트 DB · 운영 재고와 별도')+btn('새로고침','go(page)','quiet')+'</div>'
 if(!page){basket();if(!data.preview)for(let n of [1,2])live(n,$('img'+n))}
}
async function live(n,img){
 while(img.isConnected){
  try{
   let r=await fetch('/camera/cam'+n)
   if(!img.isConnected)return
   if(r.status===401){reset();auth(false);return}
   if(!r.ok)throw Error()
   let url=URL.createObjectURL(await r.blob())
   try{img.src=url;await img.decode()}finally{URL.revokeObjectURL(url)}
   if(!img.isConnected)return
   img.hidden=false;$('status'+n).textContent='● 연결됨'
  }catch{if(!img.isConnected)return;img.hidden=true;$('status'+n).textContent='연결 대기'}
  await new Promise(resolve=>setTimeout(resolve,img.hidden?1500:260))
 }
}
function inferRows(results,second) {
 if(!results?.length)return '<span class="waiting">'+(last?'결과 없음':'체크 대기 중')+'</span>'
 return results.map(r=>{
  const [camera,raw]=r.name.split(' · ')
  const eq=data.equipment.find(e=>e.name===raw||e.label===raw)
  const name=second?'':(eq?deviceName(eq):esc(raw||r.name))+' · '
  return '<div class="reading"><small>'+esc(camera)+'</small><b>'+name+r.quantity+'개</b></div>'
 }).join('')
}
function basket(){
 const q=total()
 const groups=cart.map((r,i)=>`<div class="batch">
  <div class="row">
   <small>${i+1}차 체크 · ${new Date(r.expires*1000).toLocaleTimeString('ko-KR',{timeZone:'Asia/Seoul'})}까지 확정</small>
   ${btn('삭제','removeBatch('+i+')','quiet',busy)}
  </div>
  ${batchItems(r.items)}
 </div>`).join('')
 $('basket').innerHTML=`
  <div class="row"><h2><span class="num">02</span>${action()} 목록</h2><span class="badge">${esc(data.name)} 님</span></div>
  ${groups?'<div class="list">'+groups+'</div><p class="sub">체크를 반복해 더 담을 수 있습니다.</p>':'<div class="empty">'+icon('bag',32)+'<b>목록이 비어 있습니다</b>체크를 마친 장비가 여기에 표시됩니다.</div>'}
  <div class="summary">전체 수량<strong>${sum(q)}개</strong></div>
  ${btn(action()+' 내역 확인','review()','primary',busy||!cart.length)}`
 $('result').innerHTML=`<div class="verify">
  <section><small>Raspberry Pi 5 · YOLOv8n</small><h3>장비 10종 객체 탐지 및 품목 분류</h3>${inferRows(last?.first,false)}</section>
  <section><small>TOPST AI-G · YOLOv8s</small><h3>NPU 기반 객체 재검출 및 수량 검증</h3>${inferRows(last?.second,true)}</section>
 </div>`+(last?'<p class="note '+(last.token&&!last.single?'good':'warn')+'">'+esc(last.message)+'</p>':'')
}
function removeBatch(i){if(!busy){cart.splice(i,1);last=null;basket()}}
async function scanBatch(){
 if(busy)return
 busy=true
 let button=document.querySelector('.tools button')
 button.disabled=true;button.textContent='촬영 및 검증 중…'
 try{
  last=await api('check',{action:op(),samples:data.preview?[$('sample1').value,$('sample2').value]:undefined})
  if(last.token){
   let q=total()
   let excess=data.equipment.find(e=>(q[e.id]||0)+(last.items[e.id]||0)>(mode?mine(e.id):e.available))
   if(excess){last.token=null;last.message=(deviceNames[excess.label]||excess.name)+' 수량 초과로 이번 묶음은 추가하지 않았습니다.'}
   else{
    last.single=sum(last.items)===1
    last.message=last.message.replace('품목과 수량을 확인한 뒤 확정하세요.',last.single?
     '1개를 담았습니다. 두 개를 올렸다면 이번 묶음을 삭제하고 다시 체크하세요.':'목록에 추가했습니다.')
    cart.push(last)
   }
  }
 }catch(e){last={message:e.message}}
 finally{busy=false;if(button.isConnected){button.disabled=cart.length>=50;button.innerHTML=icon('scan')+'체크하고 목록에 추가';basket()}}
}
function review(){
 popup('<div class="stack"><h2>'+action()+' 내역 확인</h2><p>'+esc(data.name)+' 님 · 총 '+sum(total())+'개</p><div class="mine">'+batchItems(total())+'</div>'+(mode?'<p>같은 품목은 먼저 빌린 장비부터 반납합니다.</p>':dates())+'<p id="error" class="error" role="alert"></p><button class="primary" id="finalRent" onclick="commit()">'+action()+' 확정</button>'+btn('목록으로','modal.close()','quiet')+'</div>')
 if(!mode)showDue()
}
async function commit(){
 if(busy)return
 busy=true;modal.querySelectorAll('button').forEach(b=>b.disabled=true)
 try{
  await api('commit',{tokens:cart.map(r=>r.token),action:op(),due:$('dueDate')?.value})
  let msg=action()+' 완료 · '+sum(total())+'개'
  cart=[];last=null;busy=false;modal.close();render();await go(2);toast(msg)
 }catch(e){if($('error'))$('error').textContent=e.message}
 finally{busy=false;modal.querySelectorAll('button').forEach(b=>b.disabled=false)}
}
go(-1)
