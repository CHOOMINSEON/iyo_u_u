/* 단축키: E 자르기, Q 왼쪽(앞) 삭제, W 오른쪽(뒤) 삭제, Del 삭제, Ctrl+C/X/V 복사·잘라내기·붙여넣기, 입력은 자동 저장.
   타임라인 편집: 드래그 순서 변경, 양끝 끌어서 길이 조절, 재생 위치에서 자르기, 단축키. app.js의 전역(project, mutate, selected…)을 사용한다. */
const editMulti=new Set();
(function(){
const FPS=()=>project?.state.fps||30,frame=()=>1/FPS(),snap=t=>Math.round(t*100)/100;   // 컷은 0.01초 단위(싱크 맞추기용)
const track=()=>$('timeline-track');
let dragFrom=null,trimming=null;

// 재생 위치가 가리키는 (구간 번호, 원본 시간). 최종 영상을 재생 중이면 편집본 시간에서 역산한다.
function playhead(){
  if(!project?.state.clips.length)return null;
  const t=(rendered?$('player').currentTime:playerTime())||0;
  if(rendered){let off=0;for(let i=0;i<project.state.clips.length;i++){const c=project.state.clips[i],len=clipLen(c);if(t<off+len||i===project.state.clips.length-1)return{index:i,time:c.start+Math.min(len,Math.max(0,t-off))*clipSpeed(c)};off+=len;}}
  if(mode==='edited'&&clip())return{index:selected,time:t};
  return null;
}
function needHead(){const h=playhead();if(!h)throw Error('먼저 구간을 선택하고 자를 위치에서 영상을 멈춰 주세요.');const c=project.state.clips[h.index];
  if(!(h.time>c.start+frame()/2&&h.time<c.end-frame()/2))throw Error('재생 위치가 선택한 구간 안에 있어야 해요. 구간을 누르거나 영상을 움직여 주세요.');return {...h,time:snap(h.time)};}

function splitHere(){const h=needHead();return mutate(s=>{const old=s.clips[h.index];s.clips.splice(h.index,1,{...old,end:h.time},{...clone(old),id:uuid(),start:h.time});});}
function trimHead(){const h=needHead();return mutate(s=>{s.clips[h.index].start=h.time;});}
function trimTail(){const h=needHead();return mutate(s=>{s.clips[h.index].end=h.time;});}
function removeSelected(){
  const set=editMulti.size?[...editMulti]:[selected];
  if(!project?.state.clips[set[0]])throw Error('삭제할 구간을 선택해 주세요.');
  const first=Math.min(...set);editMulti.clear();
  return mutate(s=>{s.clips=s.clips.filter((_,i)=>!set.includes(i));selected=Math.max(0,Math.min(first,s.clips.length-1));}).then(()=>{if(project.state.clips.length)selectClip(Math.min(first,project.state.clips.length-1),false);});
}
function duplicate(){const i=selected;if(!project?.state.clips[i])throw Error('복제할 구간을 선택해 주세요.');return mutate(s=>s.clips.splice(i+1,0,{...clone(s.clips[i]),id:uuid()}));}
// 복사·잘라내기·붙여넣기: 선택한 구간(Shift+클릭으로 여러 개)을 복사해 선택한 구간 뒤에 붙인다.
// 연결이 켜져 있으면 그 컷 위의 소리·레이어 조각도 같이 담아 둔다(잘라내면 원래 자리의 소리가 지워져 나중에 가져올 곳이 없다)
let clipBuffer=[],clipSounds=null;
function chosen(){const set=editMulti.size?[...editMulti].sort((a,b)=>a-b):[selected];const clips=set.map(i=>project?.state.clips[i]).filter(Boolean);if(!clips.length)throw Error('복사할 구간을 선택해 주세요.');return {set,clips};}
window.clearClipBuffer=()=>{clipBuffer=[];clipSounds=null;};
function copyClips(){const {set,clips}=chosen();clipBuffer=clips.map(c=>clone(c));clipSounds=window.linkOn()?alignKit.carry(project.state.clips,project.state.layers||[],set.filter(i=>project.state.clips[i]),frame()).map(l=>clone(l)):null;window.layerOps?.forgetBuffer();toast(`구간 ${clipBuffer.length}개를 복사했어요. Ctrl+V로 붙여넣어요.`);}
function cutClips(){copyClips();return removeSelected();}
function pasteClips(){
  if(!clipBuffer.length)throw Error('복사한 구간이 없어요. 구간을 선택하고 Ctrl+C를 눌러 주세요.');
  const missing=clipBuffer.find(c=>!project.assets.some(a=>a.id===c.asset_id||false));
  if(missing)throw Error('복사한 구간의 원본이 이 프로젝트에 없어요.');
  const at=project.state.clips.length?selected+1:0,n=clipBuffer.length;
  const sounds=window.linkOn()?clipSounds:null,has=new Set(project.assets.map(a=>a.id));
  return mutate(s=>{const ids=new Map(),add=clipBuffer.map(c=>{const id=uuid();ids.set(c.id,id);return {...clone(c),id};}),from=s.clips.slice(0,at).reduce((t,c)=>t+clipLen(c),0);
    s.clips.splice(at,0,...add);if(!sounds)return;
    s._fresh=add.map(c=>c.id);   // 담아 둔 소리를 그대로 깔므로 옆 컷의 소리를 또 복사해 오지 않는다
    s.layers=[...(s.layers||[]),...sounds.filter(l=>has.has(l.asset_id)).map(l=>({...clone(l),id:uuid(),at:Math.round((from+l.at)*1e5)/1e5,...(ids.has(l.from_clip)?{from_clip:ids.get(l.from_clip)}:{})}))];
  }).then(()=>{editMulti.clear();selectClip(Math.min(at+n-1,project.state.clips.length-1),false);toast(`구간 ${n}개를 붙여넣었어요.`);});
}
window.editorOps={splitHere,trimHead,trimTail};   // 편집 채팅에서 사용
// 도구 버튼도 단축키와 똑같이: 소리 조각을 골랐으면 그 조각에, 아니면 영상 구간에
bind('ed-copy','click',()=>window.layerOps.copy()||copyClips());bind('ed-paste','click',()=>window.layerOps.paste()??pasteClips());
bind('ed-split','click',()=>window.layerCut('e')??splitHere());bind('ed-trim-head','click',()=>window.layerCut('q')??trimHead());bind('ed-trim-tail','click',()=>window.layerCut('w')??trimTail());
bind('ed-delete','click',()=>window.deleteChosen());bind('ed-dup','click',()=>window.layerOps.dup()??duplicate());

// 클릭: 선택 + 클릭한 위치로 이동(Shift·Ctrl: 여러 개 선택)
track().addEventListener('click',e=>{
  if(e.target.closest('.trim'))return;
  if(justDragged){justDragged=false;e.stopImmediatePropagation();e.preventDefault();return;}
  const b=e.target.closest('[data-clip]');if(!b)return;e.stopImmediatePropagation();const i=+b.dataset.clip;
  if(e.shiftKey||e.ctrlKey||e.metaKey){if(selectedLayer){layerSel.add(selectedLayer);selectedLayer=null;}if(!editMulti.size&&!layerSel.size&&selected!==null&&selected!==i)editMulti.add(selected);if(editMulti.has(i))editMulti.delete(i);else editMulti.add(i);focusLayer=false;draw();return;}   // Shift·Ctrl+클릭: 여러 개 고르기
  editMulti.clear();layerSel.clear();focusLayer=false;selectedLayer=null;window.__clipPicked=true;
  const c=project.state.clips[i],r=b.getBoundingClientRect(),f=Math.min(1,Math.max(0,(e.clientX-r.left)/r.width)),spot=tool==='blade'?bladeSpot(e):null,at=snap(spot?.hit?c.start+(spot.t-alignKit.spans(project.state.clips)[i].from)*clipSpeed(c):c.start+(c.end-c.start)*f);
  if(tool==='blade'&&!e.shiftKey&&!e.ctrlKey&&!e.metaKey&&at>c.start+frame()/2&&at<c.end-frame()/2){hideCut();
    mutate(s=>{const old=s.clips[i];s.clips.splice(i,1,{...old,end:at},{...clone(old),id:uuid(),start:at});})
      .then(()=>{selectClip(i+1,false);}).catch(error=>toast(error.message));return;}
  $('player').pause();selectClip(i,false);setSource('/api/assets/'+c.asset_id+'/video',at,false);
},true);

// 구간 끌어서 순서 변경
track().addEventListener('dragstart',e=>{const b=e.target.closest?.('[data-clip]');if(!b||trimming){e.preventDefault();return;}dragFrom=+b.dataset.clip;b.classList.add('dragging');e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',String(dragFrom));});
track().addEventListener('dragover',e=>{if(dragFrom===null)return;const b=e.target.closest('[data-clip]');if(!b)return;e.preventDefault();const r=b.getBoundingClientRect(),after=e.clientX>r.left+r.width/2;track().querySelectorAll('.drop-before,.drop-after').forEach(x=>x.classList.remove('drop-before','drop-after'));b.classList.add(after?'drop-after':'drop-before');});
track().addEventListener('dragend',()=>{dragFrom=null;track().querySelectorAll('.dragging,.drop-before,.drop-after').forEach(x=>x.classList.remove('dragging','drop-before','drop-after'));});
track().addEventListener('drop',e=>{
  if(dragFrom===null)return;const b=e.target.closest('[data-clip]');if(!b)return;e.preventDefault();
  const r=b.getBoundingClientRect(),after=e.clientX>r.left+r.width/2;let to=+b.dataset.clip+(after?1:0),from=dragFrom;dragFrom=null;
  if(from<to)to-=1;if(from===to){draw();return;}
  selected=to;mutate(s=>{const [m]=s.clips.splice(from,1);s.clips.splice(to,0,m);}).catch(error=>toast(error.message));
});

// 마우스 왼쪽을 누른 채 끌면 구간을 자유롭게 옮긴다(자르기·선택 도구 모두). 6px 안쪽으로 움직이면 클릭으로 본다.
let press=null,justDragged=false;
function dropSpot(x,moving){const skip=moving instanceof Set?moving:new Set([moving]);const items=[...track().querySelectorAll('[data-clip]')].filter(el=>!skip.has(el));
  for(const el of items){const r=el.getBoundingClientRect();if(x<r.left+r.width/2)return {el,after:false};}
  const last=items[items.length-1];return last?{el:last,after:true}:null;}
function clearDrop(){track().querySelectorAll('.drop-before,.drop-after').forEach(x=>x.classList.remove('drop-before','drop-after'));}
track().addEventListener('pointerdown',e=>{
  if(e.button!==0||e.shiftKey||e.target.closest('.trim'))return;const b=e.target.closest('[data-clip]');if(!b)return;
  const gi=editMulti.size>1&&editMulti.has(+b.dataset.clip)?[...editMulti].sort((a,b)=>a-b):null;   // 여러 개 골랐으면 고른 것을 한꺼번에 옮긴다
  press={i:+b.dataset.clip,x:e.clientX,el:b,moved:false,y0:e.clientY,group:gi,els:gi?new Set(gi.map(i=>track().querySelector(`[data-clip="${i}"]`)).filter(Boolean)):new Set([b]),grab:(e.clientX-b.getBoundingClientRect().left)/Math.max(1e-6,b.getBoundingClientRect().width)*(project.state.clips[+b.dataset.clip].end-project.state.clips[+b.dataset.clip].start)};
});
window.addEventListener('pointermove',e=>{
  if(!press||trimming)return;const dx=e.clientX-press.x;
  if(!press.moved){if(Math.abs(dx)<6&&Math.abs(e.clientY-press.y0)<6)return;press.moved=true;hideCut();press.els.forEach(el=>el.classList.add('dragging','moving'));document.body.classList.add('clip-moving');}
  press.els.forEach(el=>{el.style.transform=`translateX(${dx}px)`;el.dataset.dx=dx;});clearDrop();document.querySelectorAll('.drop-row').forEach(r=>r.classList.remove('drop-row'));
  const row=window.timelineHooks?.rowAt(e.clientY);if(!press.group&&row&&row!==window.timelineHooks.mainRow){if(row!=='below')row.classList.add('drop-row');press.el.style.transform=`translate(${dx}px,${e.clientY-press.y0}px)`;}
  else{const spot=dropSpot(e.clientX,press.els);if(spot)spot.el.classList.add(spot.after?'drop-after':'drop-before');}requestAnimationFrame(()=>window.paintTracks?.());
});
window.addEventListener('pointerup',e=>{
  if(!press)return;const p=press;press=null;if(!p.moved)return;
  justDragged=true;setTimeout(()=>{justDragged=false;},0);
  const spot=dropSpot(e.clientX,p.els);p.els.forEach(el=>{el.style.transform='';delete el.dataset.dx;el.classList.remove('dragging','moving');});document.body.classList.remove('clip-moving');clearDrop();document.querySelectorAll('.drop-row').forEach(r=>r.classList.remove('drop-row'));
  if(p.group){if(!spot)return;const T=+spot.el.dataset.clip+(spot.after?1:0),g=p.group,pos=T-g.filter(i=>i<T).length;
    if(g.every((i,k)=>i===pos+k)){draw();return;}
    return mutate(s=>{const moved=g.map(i=>s.clips[i]),rest=s.clips.filter((_,i)=>!g.includes(i));rest.splice(pos,0,...moved);s.clips=rest;})
      .then(()=>{editMulti.clear();g.forEach((_,k)=>editMulti.add(pos+k));selectClip(pos,false);draw();toast(`구간 ${g.length}개를 옮겼어요.`);}).catch(error=>toast(error.message));}
  if(window.timelineHooks?.mainDropToLayer(p,e))return;
  if(!spot)return;let to=+spot.el.dataset.clip+(spot.after?1:0);const from=p.i;if(from<to)to-=1;if(from===to)return;
  selected=to;mutate(s=>{const [m]=s.clips.splice(from,1);s.clips.splice(to,0,m);}).then(()=>selectClip(to,false)).catch(error=>toast(error.message));
});
window.addEventListener('pointercancel',()=>{if(!press)return;press.els.forEach(el=>{el.style.transform='';el.classList.remove('dragging','moving');});document.body.classList.remove('clip-moving');clearDrop();press=null;});

// 양끝 끌어서 길이 조절(원본 시간 기준, 프레임 단위로 맞춤)
track().addEventListener('pointerdown',e=>{
  if(e.button!==0)return;const h=e.target.closest('.trim');if(!h)return;const b=h.closest('[data-clip]'),i=+b.dataset.clip,c=project.state.clips[i];
  e.preventDefault();e.stopPropagation();b.draggable=false;h.setPointerCapture?.(e.pointerId);
  trimming={i,side:h.dataset.trim,x:e.clientX,width:b.getBoundingClientRect().width,left:b.offsetLeft,len:c.end-c.start,start:c.start,end:c.end,el:b,dt:0};b.classList.add('trimming');h.classList.add('on');hideCut();
});
window.addEventListener('pointermove',e=>{
  if(!trimming)return;const t=trimming,dt=(e.clientX-t.x)/Math.max(20,t.width)*t.len;t.dt=dt;
  const a=project.assets.find(x=>x.id===project.state.clips[t.i].asset_id),max=a?.metadata.duration??Infinity;
  const v=t.side==='l'?Math.min(Math.max(0,t.start+dt),t.end-frame()):Math.max(Math.min(max,t.end+dt),t.start+frame());
  // 소리 조각의 앞뒤·재생선에 붙인다(다른 컷 경계는 같이 밀리므로 빼고). 앞을 줄일 때는 소리가 화면을 따라와야 맞으므로 연결이 켜져 있을 때만
  const cl=project.state.clips[t.i],from=alignKit.spans(project.state.clips)[t.i].from,sp=clipSpeed(cl),orig=t.side==='l'?t.start:t.end;
  const hit=nearPoint(e,from+(v-t.start)/sp,t.side,{main:false,not:from+(orig-t.start)/sp}),hv=hit?snap(t.start+(hit.t-from)*sp):null,ok=hv!==null&&(t.side==='l'?window.linkOn()&&hit.t>from&&hv<=t.end-frame():hv<=max&&hv>=t.start+frame());
  t.value=ok?hv:snap(v);t.pin=ok&&t.side==='r'?hit.id:null;showGuide(ok?[hit.t]:null);const k=t.width/Math.max(1e-6,t.len),ns=t.side==='l'?t.value:t.start,ne=t.side==='l'?t.end:t.value;
  // 끄는 동안 클립 모양·썸네일·시간 말풍선을 바로 바꿔 보여준다
  t.el.style.left=(t.left+(ns-t.start)*k)+'px';t.el.style.width=Math.max(3,(ne-ns)*k-2)+'px';t.el.dataset.ts=ns;t.el.dataset.te=ne;
  window.trimTip?.(t.el.offsetLeft+(t.side==='l'?0:t.el.offsetWidth),`${t.side==='l'?'시작':'끝'} ${clock(t.value,true)} · 길이 ${(ne-ns).toFixed(2)}초${ok?` · ${hit.label}에 딱 맞음`:''}`);
  requestAnimationFrame(()=>window.paintTracks?.());
});
window.addEventListener('pointerup',()=>{
  if(!trimming)return;const t=trimming;trimming=null;t.el.draggable=false;t.el.classList.remove('trimming');t.el.querySelectorAll('.trim.on').forEach(x=>x.classList.remove('on'));delete t.el.dataset.ts;delete t.el.dataset.te;window.trimTip?.(null);showGuide(null);
  if(t.value===undefined||Math.abs(t.dt)<1e-6){window.layoutTimeline?.();return;}
  if(t.value===undefined||Math.abs(t.dt)<1e-6)return;
  const key=t.side==='l'?'start':'end';
  // 끝을 소리에 맞춰 붙였으면 그 소리는 제자리에 둔다(컷이 늘어난 만큼 밀려 어긋나지 않게)
  mutate(s=>{s.clips[t.i][key]=t.value;if(t.pin)s._pin=[t.pin];}).then(()=>selectClip(t.i,false)).catch(error=>toast(error.message));
});

// 도구: 자르기(B, 마우스를 올리면 자를 위치 선이 보이고 클릭하면 그 자리에서 잘림) / 선택(A, 클릭하면 선택·이동)
let tool='blade';try{if(localStorage.getItem('studio-tool')==='select')tool='select';}catch{}
const toolBox=document.createElement('span');toolBox.className='tool-toggle';
toolBox.innerHTML='<button type="button" data-tool="select" title="선택 도구 (A)">↖ 선택 <kbd>A</kbd></button><button type="button" data-tool="blade" title="자르기 도구 (B): 클릭한 자리에서 잘라요">✂ 자르기 <kbd>B</kbd></button>';
$('ed-split')?.parentElement?.prepend(toolBox);
function setTool(t){tool=t;toolBox.querySelectorAll('[data-tool]').forEach(b=>b.classList.toggle('active',b.dataset.tool===t));track().classList.toggle('blade',t==='blade');if(t!=='blade')hideCut();try{localStorage.setItem('studio-tool',t);}catch{}}
toolBox.addEventListener('click',e=>{const b=e.target.closest('[data-tool]');if(b)setTool(b.dataset.tool);});
const cut=document.createElement('div');cut.className='cutline hidden';cut.innerHTML='<span></span>';track().parentElement.appendChild(cut);
setTool(tool);   // cut을 만든 뒤에 불러야 한다(마지막 도구가 '선택'이면 hideCut이 cut을 쓴다)
function hideCut(){cut.classList.add('hidden');}
function showCut(e){
  if(tool!=='blade'||trimming||ltrim||dragFrom!==null||press?.moved||lpress?.moved||e.target.closest('.trim')){hideCut();return;}
  if(!e.target.closest('[data-clip],[data-layer]')){hideCut();return;}
  const spot=bladeSpot(e);cut.style.left=spot.t*pps()+'px';cut.firstChild.textContent=clock(spot.t,true)+(spot.hit?` · ${spot.hit.label}`:'');cut.classList.toggle('snapped',!!spot.hit);cut.classList.remove('hidden');
}
track().addEventListener('mousemove',showCut);
track().addEventListener('mouseleave',hideCut);
track().addEventListener('dragstart',hideCut);

// ───── 캡컷식 다중 트랙 타임라인: 확대·축소, 가로·세로 스크롤, 레이어 5줄(기본 줄 포함 6줄) ─────
const MAX_LAYERS=5;
const wrap=track().parentElement;            // .track-wrap = 스크롤 영역
const content=document.createElement('div');content.className='tl-content';
const ruler=document.createElement('div');ruler.className='tl-ruler';
const mainRow=document.createElement('div');mainRow.className='tl-row main-row';mainRow.dataset.track='0';
const mainCanvas=document.createElement('canvas');mainCanvas.className='row-canvas';
const layerBox=document.createElement('div');layerBox.className='tl-layers';
wrap.prepend(content);mainRow.append(mainCanvas,track());content.append(ruler,mainRow,layerBox);
const lineHead=wrap.querySelector('.playhead');content.appendChild(lineHead);content.appendChild(cut);
const tip=document.createElement('div');tip.className='trim-tip hidden';content.appendChild(tip);
window.trimTip=(x,text)=>{if(x===null){tip.classList.add('hidden');return;}tip.style.left=x+'px';tip.style.top=(wrap.scrollTop+26)+'px';tip.textContent=text;tip.classList.remove('hidden');};
let zoom=1;try{zoom=Math.max(1,+localStorage.getItem('studio-zoom')||1);}catch{}
const layers=()=>project?.state.layers||[];
const layerSpeed=l=>l.speed||1;
const layerLen=l=>(l.end-l.start)/layerSpeed(l);
// 같은 줄에서 다른 레이어와 겹치는지, 겹치면 비어 있는 가까운 줄 찾기
const EPS=1e-4;
function clashes(k,at,len,ignore,list=layers()){return list.some(x=>x.id!==ignore&&x.track===k&&x.at<at+len-EPS&&x.at+layerLen(x)>at+EPS);}
function freeTrack(prefer,at,len,ignore,list=layers()){const order=[prefer];for(let d=1;d<MAX_LAYERS;d++)order.push(prefer+d,prefer-d);
  for(const k of order)if(k>=1&&k<=MAX_LAYERS&&!clashes(k,at,len,ignore,list))return k;return null;}
// 자석: 끌거나 끝을 당기거나 자를 때 컷 경계·재생선·다른 소리의 앞뒤에 딱 붙고, 붙은 자리에 세로 맞춤선이 뜬다. Alt를 누르고 있으면 잠깐 꺼진다.
let magnet=true;try{magnet=localStorage.getItem('studio-magnet')!=='0';}catch{}
const guides=[0,1].map(()=>{const d=document.createElement('div');d.className='snapline hidden';content.appendChild(d);return d;});let guideTimer=0;
function showGuide(ts,ms=0){clearTimeout(guideTimer);guides.forEach((d,i)=>{const t=ts?.[i];d.classList.toggle('hidden',t===undefined);if(t!==undefined)d.style.left=t*pps()+'px';});
  if(ts&&ms)guideTimer=setTimeout(()=>showGuide(null),ms);}
function snapPoints({skip=[],main=true}={}){let head=null;try{head=editedPosition();}catch{}
  const list=alignKit.points(project.state.clips,layers(),{skip,head});return main?list:list.filter(p=>p.rank>0);}
// not: 끝을 당기기 시작한 원래 자리(조금만 고칠 때 제자리로 다시 끌려가지 않게)
function nearPoint(e,t,side,{skip,main,not=null,px=8}={}){if(!magnet||e.altKey)return null;
  return alignKit.nearest(t,snapPoints({skip,main}).filter(p=>not===null||Math.abs(p.t-not)>1e-3),px/pps(),side);}
// 소리 조각 옮기기: 앞이나 뒤 끝이 붙을 자리. 그 줄에서 겹치지 않는 자리를 먼저 고른다(겹치면 다른 줄로 밀려나므로)
function snapMove(e,at,len,k,ignore){
  if(!magnet||e.altKey)return {at:Math.max(0,snap(at))};
  const tol=8/pps(),cand=[];
  for(const p of snapPoints({skip:[ignore]})){if(Math.abs(p.t-at)<tol)cand.push({at:p.t,d:Math.abs(p.t-at),rank:p.rank,t:p.t,label:p.l});
    if(p.t-len>=0&&Math.abs(p.t-at-len)<tol)cand.push({at:p.t-len,d:Math.abs(p.t-at-len),rank:p.rank,t:p.t,label:p.r});}
  cand.sort((u,v)=>u.d-v.d||u.rank-v.rank);
  // 붙일 때는 반올림하지 않는다(배속 조각 끝이 0.01초 사이에 있어도 빈틈 없이 딱 붙게)
  const at5=v=>Math.round(v*1e5)/1e5,free=cand.find(c=>!clashes(k,at5(c.at),len,ignore)),raw=Math.max(0,snap(at));
  const best=free||(cand.length&&clashes(k,raw,len,ignore)?cand[0]:null);return best?{at:at5(best.at),hit:best}:{at:raw};}
// 자르기 도구: 다른 줄의 소리·컷 끝 가까이에서는 그 자리에 맞춰 자른다
function bladeSpot(e){const t=timeAt(e.clientX),id=e.target.closest?.('[data-layer]')?.dataset.layer;
  const hit=nearPoint(e,t,'l',{skip:id?[id]:[],main:!!id,px:7});return hit?{t:hit.t,hit}:{t};}
function total(){let t=editedLength();for(const l of layers())t=Math.max(t,l.at+layerLen(l));return Math.max(t,1);}
function pps(){return Math.max(.0001,(wrap.clientWidth-30)/total())*zoom;}
const timeAt=clientX=>Math.max(0,(clientX-content.getBoundingClientRect().left)/pps());
let selectedLayer=null,focusLayer=false;const layerSel=new Set();window.layerSelSet=layerSel;
// 확대·축소 막대(타임라인 제목 줄 오른쪽)
const zoomBox=document.createElement('span');zoomBox.className='zoom-box';
zoomBox.innerHTML='<button type="button" data-zoom="out" title="축소 (Ctrl+휠)">－</button><input type="range" id="tl-zoom" min="0" max="100" step="1" aria-label="타임라인 확대"><button type="button" data-zoom="in" title="확대 (Ctrl+휠)">＋</button><button type="button" data-zoom="fit" title="전체 보기">맞춤</button>';
document.querySelector('.timeline-heading')?.appendChild(zoomBox);
const zMax=400,toSlider=z=>Math.round(Math.log(z)/Math.log(zMax)*100),fromSlider=v=>Math.pow(zMax,v/100);
function setZoom(z,anchorClient){
  const old=pps(),r=wrap.getBoundingClientRect(),ax=anchorClient??(r.left+wrap.clientWidth/2),t=(ax-r.left+wrap.scrollLeft)/old;
  zoom=Math.min(zMax,Math.max(1,z));try{localStorage.setItem('studio-zoom',zoom);}catch{}
  layout();wrap.scrollLeft=Math.max(0,t*pps()-(ax-r.left));$('tl-zoom').value=toSlider(zoom);
}
zoomBox.addEventListener('click',e=>{const b=e.target.closest('[data-zoom]');if(!b)return;const k=b.dataset.zoom;
  setZoom(k==='fit'?1:zoom*(k==='in'?1.6:1/1.6),k==='fit'?undefined:(wrap.getBoundingClientRect().left+((playheadX()??wrap.scrollLeft+wrap.clientWidth/2)-wrap.scrollLeft)));});
$('tl-zoom').addEventListener('input',e=>setZoom(fromSlider(+e.target.value)));
// 휠: Ctrl=확대·축소, 그냥 굴리거나 Shift+휠은 가로로 이동(캡컷처럼), Alt+휠=위아래 줄 이동, 옆으로 기울이는 휠·터치패드 옆 밀기는 그대로 가로 이동
wrap.addEventListener('wheel',e=>{
  if(e.ctrlKey||e.metaKey){e.preventDefault();setZoom(zoom*Math.pow(1.0015,-e.deltaY),e.clientX);return;}
  const unit=e.deltaMode===1?32:e.deltaMode===2?wrap.clientWidth:1;
  if(e.altKey){e.preventDefault();wrap.scrollTop+=(e.deltaY||e.deltaX)*unit;return;}
  if(Math.abs(e.deltaX)>Math.abs(e.deltaY))return;
  e.preventDefault();wrap.scrollLeft+=e.deltaY*unit;},{passive:false});
window.timelineScroll=dir=>{wrap.scrollLeft+=dir*wrap.clientWidth*.12;};
// 재생헤드가 화면 밖이면 보이게 넘겨 준다
function keepVisible(){const x=playheadX();if(x===null)return;if(x<wrap.scrollLeft+20||x>wrap.scrollLeft+wrap.clientWidth-40)wrap.scrollLeft=Math.max(0,x-wrap.clientWidth/2);}
window.timelineKeepVisible=keepVisible;
// 키를 꾹 눌러 연달아 옮길 때 영상이 아직 바뀌는 중이면(다음 구간 불러오는 중) 방금 보낸 위치를 기준으로 삼는다(0초로 튀지 않게)
let pendT=null;window.headTime=()=>{if(pendT&&Date.now()<pendT.until&&$('player').paused)return pendT.t;const x=playheadX();return x===null?0:x/pps();};
window.timelineNudge=(dt)=>{const t=window.headTime();seekTo(Math.max(0,t+dt));requestAnimationFrame(keepVisible);setTimeout(keepVisible,120);};
window.timelineJump=(dir)=>{const t=window.headTime(),edges=[0];let off=0;for(const c of project.state.clips){off+=clipLen(c);edges.push(off);}
  const e=dir<0?[...edges].reverse().find(v=>v<t-1e-3):edges.find(v=>v>t+1e-3);if(e===undefined)return;seekTo(Math.min(e,off-frame()/2));requestAnimationFrame(keepVisible);setTimeout(keepVisible,120);};
wrap.addEventListener('scroll',()=>requestAnimationFrame(()=>{drawRuler();paint();drawPlayhead();}));

// 레이어 줄 그리기
function renderLayers(){
  const used=layers().reduce((m,l)=>Math.max(m,l.track),0),rows=Math.min(MAX_LAYERS,used+1);
  let html='';
  for(let k=1;k<=rows;k++){
    html+=`<div class="tl-row layer-row" data-track="${k}"><canvas class="row-canvas"></canvas><span class="row-no">${k+1}</span>`;
    for(const l of layers().filter(x=>x.track===k)){
      const a=project.assets.find(x=>x.id===l.asset_id),audio=a?.metadata?.has_video===false||l.audio_only;
      html+=`<div class="layer-clip ${audio?'audio':''} ${l.id===selectedLayer?'active':''} ${layerSel.has(l.id)?'multi':''}" data-layer="${l.id}" title="${esc(l.label||a?.name||'')}"><i class="trim trim-l" data-ltrim="l"></i><span class="clip-head">${audio?'♪ ':''}${esc(l.label||a?.name||'레이어')}${(l.speed||1)!==1?`<span class="speed-tag">${l.speed}×</span>`:''}</span><i class="trim trim-r" data-ltrim="r"></i></div>`;
    }
    html+='</div>';
  }
  layerBox.innerHTML=html;
}
function layout(){
  if(!project)return;const p=pps(),far=Math.max(total(),...layers().map(l=>l.at+layerLen(l)));content.style.width=Math.floor(far*p+30)+'px';   // 기본 줄 끝 뒤로 밀린 소리도 보이게
  let off=0;track().querySelectorAll('[data-clip]').forEach(el=>{const c=project.state.clips[+el.dataset.clip];if(!c)return;const len=clipLen(c);
    const w=Math.max(3,len*p-2);el.style.left=(off*p)+'px';el.style.width=w+'px';off+=len;
    el.classList.toggle('narrow',w<40);el.classList.toggle('tiny',w<20);});   // 얇은 컷은 양끝 손잡이가 컷과 옆 컷까지 덮어 엉뚱한 컷이 눌리므로 줄이거나 없앤다
  renderLayers();
  layerBox.querySelectorAll('[data-layer]').forEach(el=>{const l=layers().find(x=>x.id===el.dataset.layer);if(!l)return;
    const w=Math.max(3,layerLen(l)*p-2);el.style.left=(l.at*p)+'px';el.style.width=w+'px';
    // 짧은 조각은 양끝 길이 손잡이가 조각을 다 덮어 끌어 옮길 수 없으므로 손잡이를 줄이거나(좁음) 없앤다(아주 좁음: 확대해서 길이 조절)
    el.classList.toggle('narrow',w<40);el.classList.toggle('tiny',w<20);
    const on=alignKit.touching(project.state.clips,l);el.classList.toggle('fit-l',on.l);el.classList.toggle('fit-r',on.r);});   // 컷 경계에 딱 붙은 끝은 색으로 표시
  drawRuler();drawPlayhead();requestAnimationFrame(paint);
  for(const f of window.layoutHooks||[])try{f();}catch{}   // 툴바(속도·소리·오디오 추출·노이즈 제거)가 타임라인을 다시 그릴 때마다 상태를 맞춘다
}
window.layoutTimeline=layout;window.timelineKit={snap:v=>snap(v),layers:()=>layers(),total:()=>total(),addPending:p=>pending.push(p)};   // 블록 밖(녹음 등)에서 쓰는 도구
window.selectedLayerId=()=>selectedLayer;
// 눈금자(보이는 범위만)
function drawRuler(){
  if(!project)return;const p=pps(),steps=[.1,.2,.5,1,2,5,10,15,30,60,120,300,600,1200];const step=steps.find(s=>s*p>=80)||1800;
  const sub=[10,5,2].find(n=>step*p/n>=7)||1,minor=step/sub;
  const a=Math.floor((wrap.scrollLeft/p)/step)*step,b=(wrap.scrollLeft+wrap.clientWidth)/p;let html='';
  for(let t=a;t<=b+step;t+=step){const x=t*p;html+=`<span class="mj" style="left:${x}px">${step<1?clock(t,true).slice(0,-2):clock(t)}</span>`;
    for(let k=1;k<sub;k++)html+=`<i class="${sub===10&&k===5?'md':''}" style="left:${x+k*minor*p}px"></i>`;}
  ruler.innerHTML=html;
}
// 재생헤드: 눈금자·빈 곳을 누르면 그 화면에서 멈추고, 누른 채 끌면 따라가며 보여준다(스페이스바로 재생).
function seekTo(t){
  const p=$('player');p.pause();pendT={t,until:Date.now()+700};
  if(rendered){p.currentTime=Math.min(t,(p.duration||t+1)-.01);drawPlayhead();return;}
  let off=0;const clips=project?.state.clips||[];
  for(let i=0;i<clips.length;i++){const c=clips[i],len=clipLen(c);if(t<off+len||i===clips.length-1){
    const at=snap(c.start+Math.min(len-frame()/2,Math.max(0,t-off))*clipSpeed(c));
    if(i!==selected||mode!=='edited')selectClip(i,false);
    setSource('/api/assets/'+c.asset_id+'/video',at,false);drawPlayhead();return;}off+=len;}
}
let scrub=null;
function startScrub(e){if(e.button!==0||!project?.state.clips.length)return;e.preventDefault();e.stopPropagation();hideCut();scrub=true;document.body.classList.add('scrubbing');seekTo(timeAt(e.clientX));}
const handle=document.createElement('b');handle.className='ph-handle';lineHead.appendChild(handle);
handle.addEventListener('pointerdown',startScrub);ruler.addEventListener('pointerdown',startScrub);
// 클립이 아닌 빈 곳(기본 줄·레이어 줄 바탕)
// 빈 곳: 그냥 클릭=그 위치로 이동·멈춤, 누른 채 끌기=사각형으로 여러 클립 선택(캡컷처럼)
const mbox=document.createElement('div');mbox.className='marquee hidden';content.appendChild(mbox);
let mq=null;
content.addEventListener('pointerdown',e=>{if(e.button!==0||scrub||e.target.closest('[data-clip],.layer-clip,.trim,.tl-ruler,.ph-handle'))return;
  if(!e.target.closest('.tl-row,.tl-layers,#timeline-track')&&e.target!==content)return;
  e.preventDefault();hideCut();const r=content.getBoundingClientRect();mq={x:e.clientX-r.left,y:e.clientY-r.top,cx:e.clientX,moved:false,add:e.shiftKey||e.ctrlKey||e.metaKey};});
function marqueeHits(){
  const b=mbox.getBoundingClientRect(),hit=el=>{const r=el.getBoundingClientRect();return r.right>b.left&&r.left<b.right&&r.bottom>b.top&&r.top<b.bottom;};
  const clips=new Set(),lays=new Set();
  track().querySelectorAll('[data-clip]').forEach(el=>{const on=hit(el);el.classList.toggle('multi',on);if(on)clips.add(+el.dataset.clip);});
  layerBox.querySelectorAll('[data-layer]').forEach(el=>{const on=hit(el);el.classList.toggle('multi',on);if(on)lays.add(el.dataset.layer);});
  return {clips,lays};
}
window.addEventListener('pointermove',e=>{if(!mq)return;const r=content.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;
  if(!mq.moved){if(Math.abs(e.clientX-mq.cx)<6)if(Math.abs(y-mq.y)<6)return;mq.moved=true;document.body.classList.add('marqueeing');mbox.classList.remove('hidden');}
  const w=wrap.getBoundingClientRect();if(e.clientX>w.right-20)wrap.scrollLeft+=14;else if(e.clientX<w.left+20)wrap.scrollLeft-=14;
  mbox.style.left=Math.min(x,mq.x)+'px';mbox.style.top=Math.min(y,mq.y)+'px';mbox.style.width=Math.abs(x-mq.x)+'px';mbox.style.height=Math.abs(y-mq.y)+'px';marqueeHits();});
window.addEventListener('pointerup',e=>{if(!mq)return;const m=mq;mq=null;document.body.classList.remove('marqueeing');
  if(!m.moved){mbox.classList.add('hidden');if(project?.state.clips.length){editMulti.clear();layerSel.clear();seekTo(timeAt(e.clientX));draw();}return;}
  const {clips,lays}=marqueeHits();mbox.classList.add('hidden');
  if(!m.add){editMulti.clear();layerSel.clear();}clips.forEach(i=>editMulti.add(i));lays.forEach(id=>layerSel.add(id));
  selectedLayer=null;focusLayer=layerSel.size>0&&!editMulti.size;
  if(editMulti.size){const first=Math.min(...editMulti);if(first!==selected)selectClip(first,false);}
  draw();toast(`${editMulti.size+layerSel.size}개 선택했어요. Del로 삭제해요.`);});
function selectAll(){editMulti.clear();layerSel.clear();(project?.state.clips||[]).forEach((_,i)=>editMulti.add(i));layers().forEach(l=>layerSel.add(l.id));draw();toast(`전체 ${editMulti.size+layerSel.size}개 선택했어요.`);}
// 여러 개 삭제(기본 줄 클립 + 레이어 함께)
function removeMany(){
  const clips=[...editMulti],lays=[...layerSel];if(!clips.length&&!lays.length)return false;
  editMulti.clear();layerSel.clear();selectedLayer=null;focusLayer=false;const first=clips.length?Math.min(...clips):selected;
  return mutate(s=>{s.clips=s.clips.filter((_,i)=>!clips.includes(i));s.layers=(s.layers||[]).filter(l=>!lays.includes(l.id));selected=Math.max(0,Math.min(first,s.clips.length-1));})
    .then(()=>{if(project.state.clips.length)selectClip(Math.min(first,project.state.clips.length-1),false);toast(`${clips.length+lays.length}개를 삭제했어요.`);});
}
window.addEventListener('pointermove',e=>{if(!scrub)return;const r=wrap.getBoundingClientRect();
  if(e.clientX>r.right-20)wrap.scrollLeft+=12;else if(e.clientX<r.left+20)wrap.scrollLeft-=12;
  seekTo(timeAt(e.clientX));});
window.addEventListener('pointerup',()=>{if(!scrub)return;scrub=null;document.body.classList.remove('scrubbing');});

// 썸네일 띠·파형: 화면에 보이는 부분만 줄마다 캔버스 하나에 그린다(크게 확대해도 가볍게)
const strips={},peaks={};
function strip(id){const a=project?.assets.find(x=>x.id===id);if(!a||a.status!=='ready'||a.metadata?.has_video===false)return null;
  if(!strips[id]){const img=new Image();img.onload=()=>{img.ready=true;paint();};img.onerror=()=>{img.failed=true;};img.src='/api/assets/'+id+'/filmstrip.jpg';strips[id]=img;}return strips[id];}
function wave(id){const a=project?.assets.find(x=>x.id===id);if(!a||a.status!=='ready')return null;
  if(!peaks[id]){peaks[id]={loading:true};fetch('/api/assets/'+id+'/peaks',{credentials:'same-origin'}).then(r=>r.ok?r.json():null).then(d=>{peaks[id]=d&&d.peaks?d:{peaks:[],rate:10};paint();}).catch(()=>{peaks[id]={peaks:[],rate:10};});}
  return peaks[id].peaks?peaks[id]:null;}
function rowCanvas(cv,row){const d=devicePixelRatio||1,w=wrap.clientWidth,h=row.clientHeight;cv.style.left=wrap.scrollLeft+'px';cv.style.width=w+'px';cv.style.height=h+'px';
  const W=Math.max(1,Math.round(w*d)),H=Math.max(1,Math.round(h*d));if(cv.width!==W||cv.height!==H){cv.width=W;cv.height=H;}const ctx=cv.getContext('2d');ctx.setTransform(d,0,0,d,0,0);ctx.clearRect(0,0,w,h);return [ctx,w,h];}
function drawItem(ctx,vw,x0,w,y,h,assetId,start,len,filmFrac){
  if(x0>vw||x0+w<0)return;const a=project.assets.find(x=>x.id===assetId),dur=a?.metadata?.duration||start+len;
  const video=a?.metadata?.has_video!==false,fh=video?Math.round(h*filmFrac):0,wy=y+fh+(video?3:0),wh=h-fh-(video?3:0);
  ctx.save();ctx.beginPath();ctx.rect(Math.max(0,x0),y,Math.min(vw,x0+w)-Math.max(0,x0),h);ctx.clip();
  if(video){ctx.fillStyle='#0e5d63';ctx.fillRect(x0,y,w,fh);const img=strip(assetId);
    if(img?.ready){const n=Math.max(1,Math.round(img.naturalWidth/54)),tw=Math.max(8,fh*54/96);
      for(let j=Math.max(0,Math.floor(-x0/tw));j*tw<Math.min(w,vw-x0);j++){const t=start+(j+.5)*tw/w*len,k=Math.min(n-1,Math.max(0,Math.floor(t/dur*n)));ctx.drawImage(img,k*54,0,54,96,x0+j*tw,y,tw,fh);}}}
  ctx.fillStyle=video?'#0b4a4f':'#1f4d3a';ctx.fillRect(x0,wy,w,wh);const p=wave(assetId);
  if(p&&p.peaks.length){const rate=p.rate||10;ctx.fillStyle=video?'#4fd8de':'#7fe3a6';
    for(let x=Math.max(0,Math.floor(-x0));x<Math.min(w,vw-x0);x+=3){const t0=start+x/w*len,t1=start+(x+3)/w*len;let m=0;
      for(let q=Math.floor(t0*rate);q<=Math.min(p.peaks.length-1,Math.floor(t1*rate));q++)m=Math.max(m,p.peaks[q]||0);
      const bh=Math.max(1,Math.min(1,Math.sqrt(m))*(wh-3));ctx.fillRect(x0+x,wy+wh-bh-1,2,bh);}}
  ctx.restore();
}
function paint(){
  if(!project)return;const sx=wrap.scrollLeft;
  {const [ctx,vw,h]=rowCanvas(mainCanvas,mainRow);
    track().querySelectorAll('[data-clip]').forEach(el=>{const c=project.state.clips[+el.dataset.clip];if(!c)return;
      const cs=el.dataset.ts?+el.dataset.ts:c.start,ce=el.dataset.te?+el.dataset.te:c.end;drawItem(ctx,vw,el.offsetLeft+(+el.dataset.dx||0)-sx,el.offsetWidth,0,h,c.asset_id,cs,ce-cs,.64);});}
  layerBox.querySelectorAll('.layer-row').forEach(row=>{const [ctx,vw,h]=rowCanvas(row.querySelector('canvas'),row);
    row.querySelectorAll('[data-layer]').forEach(el=>{const l=layers().find(x=>x.id===el.dataset.layer);if(!l)return;
      drawItem(ctx,vw,el.offsetLeft-sx,el.offsetWidth,0,h,l.asset_id,l.start,layerLen(l),.6);});});
}
window.paintTracks=paint;
layerBox.addEventListener('mousemove',showCut);layerBox.addEventListener('mouseleave',hideCut);
new MutationObserver(()=>{layout();resolvePending();}).observe(track(),{childList:true});
if(window.ResizeObserver)new ResizeObserver(()=>requestAnimationFrame(layout)).observe(wrap);
$('tl-zoom').value=toSlider(zoom);

// 레이어 구간: 끌어서 옮기기(가로=시간, 세로=줄), 양끝 길이 조절, 클릭(자르기 도구=자르기, 선택 도구=선택), 기본 줄로 끌어 올리기
let lpress=null,ltrim=null;
function rowAt(y){for(const row of [mainRow,...layerBox.querySelectorAll('.layer-row')]){const r=row.getBoundingClientRect();if(y>=r.top&&y<r.bottom)return row;}
  const rows=layerBox.querySelectorAll('.layer-row'),last=rows[rows.length-1];return last&&y>=last.getBoundingClientRect().bottom?'below':null;}
layerBox.addEventListener('pointerdown',e=>{
  if(e.button!==0)return;const el=e.target.closest('[data-layer]');if(!el)return;const l=layers().find(x=>x.id===el.dataset.layer);if(!l)return;
  e.preventDefault();const h=e.target.closest('[data-ltrim]');
  if(h){h.classList.add('on');ltrim={id:l.id,side:h.dataset.ltrim,x:e.clientX,el,l:{...l}};return;}
  const grp=layerSel.size>1&&layerSel.has(l.id)?layers().filter(x=>layerSel.has(x.id)).map(x=>({...x})):null;   // 여러 개 골랐으면 같이 옮긴다
  lpress={id:l.id,x:e.clientX,y:e.clientY,el,l:{...l},moved:false,group:grp};
});
window.addEventListener('pointermove',e=>{
  if(ltrim){const t=ltrim,p=pps(),dt=(e.clientX-t.x)/p,a=project.assets.find(x=>x.id===t.l.asset_id),max=a?.metadata.duration??Infinity;
    const sp=layerSpeed(t.l),ds=dt*sp;
    // 같은 줄 이웃 구간까지만 늘어난다(겹치지 않게)
    const len0=layerLen(t.l),others=layers().filter(x=>x.id!==t.id&&x.track===t.l.track);
    const prevEnd=Math.max(0,...others.filter(x=>x.at+layerLen(x)<=t.l.at+EPS).map(x=>x.at+layerLen(x)));
    const nextAt=Math.min(Infinity,...others.filter(x=>x.at>=t.l.at+len0-EPS).map(x=>x.at));
    if(t.side==='l'){const s=snap(Math.min(Math.max(0,t.l.start+ds,t.l.start-(t.l.at-prevEnd)*sp),t.l.end-frame()));t.v={start:s,at:snap(t.l.at+(s-t.l.start)/sp)};}
    else t.v={end:snap(Math.max(Math.min(max,t.l.end+ds,t.l.end+(nextAt-t.l.at-len0)*sp),t.l.start+frame()))};
    const raw=t.side==='l'?t.v.at:t.l.at+layerLen({...t.l,...t.v}),hit=nearPoint(e,raw,t.side,{skip:[t.id],not:t.side==='l'?t.l.at:t.l.at+len0}),hs=hit?snap(t.l.start+(hit.t-t.l.at)*sp):null;
    const ok=hit&&(t.side==='l'?hs>=0&&hs<=t.l.end-frame()&&hit.t>=prevEnd-EPS:hs<=max&&hs>=t.l.start+frame()&&hit.t<=nextAt+EPS);
    if(ok)t.v=t.side==='l'?{start:hs,at:R5(hit.t)}:{end:hs};showGuide(ok?[hit.t]:null);
    const n={...t.l,...t.v};t.el.style.left=n.at*p+'px';t.el.style.width=Math.max(3,layerLen(n)*p-2)+'px';t.el.classList.add('trimming');
    window.trimTip((t.side==='l'?n.at:n.at+layerLen(n))*p,`${t.side==='l'?'시작':'끝'} ${clock(t.side==='l'?n.start:n.end,true)} · 길이 ${layerLen(n).toFixed(2)}초${sp!==1?' ('+sp+'배속)':''}${ok?` · ${hit.label}에 딱 맞음`:''}`);requestAnimationFrame(paint);return;}
  if(!lpress)return;const dx=e.clientX-lpress.x,dy=e.clientY-lpress.y;
  if(lpress.moved){const wr=wrap.getBoundingClientRect();if(e.clientY>wr.bottom-24)wrap.scrollTop+=12;else if(e.clientY<wr.top+24)wrap.scrollTop-=12;}
  if(!lpress.moved){if(Math.abs(dx)<6&&Math.abs(dy)<6)return;lpress.moved=true;hideCut();lpress.el.classList.add('moving');document.body.classList.add('clip-moving');}
  if(lpress.group){const g=lpress.group,minAt=Math.min(...g.map(x=>x.at)),len0=layerLen(lpress.l),at0=lpress.l.at+dx/pps(),skip=g.map(x=>x.id);
    const near=[nearPoint(e,at0,'l',{skip}),nearPoint(e,at0+len0,'r',{skip})].map((h,i)=>h&&{...h,dt:h.t-lpress.l.at-(i?len0:0)}).filter(h=>h&&h.dt>=-minAt-EPS).sort((a,b)=>a.d-b.d)[0];   // 잡은 조각의 앞이나 뒤 끝을 맞춘다
    const dt=near?R5(near.dt):Math.max(-minAt,snap(dx/pps())),row=rowAt(e.clientY),
      tr=row&&row!==mainRow&&row!=='below'?+row.dataset.track:row==='below'?MAX_LAYERS:lpress.l.track,minT=Math.min(...g.map(x=>x.track)),maxT=Math.max(...g.map(x=>x.track)),
      dk=Math.max(1-minT,Math.min(MAX_LAYERS-maxT,tr-lpress.l.track));lpress.dt=dt;lpress.dk=dk;showGuide(near?[near.t]:null);
    for(const x of g){const el2=layerBox.querySelector(`[data-layer="${x.id}"]`);if(!el2)continue;el2.classList.add('moving');el2.style.left=(x.at+dt)*pps()+'px';
      const r2=layerBox.querySelector(`.layer-row[data-track="${x.track+dk}"]`);if(r2&&el2.parentElement!==r2)r2.appendChild(el2);}
    window.trimTip((lpress.l.at+dt)*pps(),`${g.length}개 옮기는 중 · ${dt>=0?'+':''}${dt.toFixed(2)}초${dk?` · ${dk>0?'아래':'위'}로 ${Math.abs(dk)}줄`:''}${near?` · ${near.label}에 딱 맞음`:''}`);requestAnimationFrame(paint);return;}
  const row=rowAt(e.clientY);content.querySelectorAll('.drop-row').forEach(r=>r.classList.remove('drop-row'));clearDrop();
  const len=layerLen(lpress.l),rk=row&&row!==mainRow&&row!=='below'?+row.dataset.track:lpress.l.track;
  const {at,hit}=snapMove(e,Math.max(0,lpress.l.at+dx/pps()),len,rk,lpress.id);lpress.at=at;
  if(row===mainRow||!hit)showGuide(null);else{const other=nearPoint(e,Math.abs(hit.t-at)<EPS?at+len:at,'l',{skip:[lpress.id],px:alignKit.TOUCH*pps()});showGuide(other?[hit.t,other.t]:[hit.t]);}lpress.el.style.left=at*pps()+'px';
  if(row!==mainRow){const k=row==='below'?null:rk,free=k===null?0:clashes(k,at,len,lpress.id)?freeTrack(k,at,len,lpress.id):k;
    lpress.el.classList.toggle('clash',free===null);
    window.trimTip(at*pps(),free===null?'여기는 빈 줄이 없어 놓을 수 없어요':free&&free!==k?`겹쳐서 ${free+1}번 줄에 놓여요`:clock(at,true)+(hit?` · ${hit.label}에 딱 맞음`:''));}
  if(row===mainRow){lpress.target='main';mainRow.classList.add('drop-row');const spot=dropSpot(e.clientX,null);if(spot)spot.el.classList.add(spot.after?'drop-after':'drop-before');lpress.spot=spot;}
  else if(row==='below'){lpress.target=Math.min(MAX_LAYERS,layerBox.children.length+1);}
  else if(row){lpress.target=+row.dataset.track;row.classList.add('drop-row');if(row!==lpress.el.parentElement)row.appendChild(lpress.el);}
  requestAnimationFrame(paint);
});
window.addEventListener('pointerup',e=>{
  if(ltrim||lpress)showGuide(null);
  if(ltrim){const t=ltrim;ltrim=null;window.trimTip(null);t.el.classList.remove('trimming');t.el.querySelectorAll('.trim.on').forEach(x=>x.classList.remove('on'));if(!t.v)return;mutate(s=>{const l=s.layers.find(x=>x.id===t.id);if(l)Object.assign(l,t.v);}).catch(error=>toast(error.message));return;}
  if(!lpress)return;const p=lpress;lpress=null;document.body.classList.remove('clip-moving');window.trimTip(null);p.el.classList.remove('clash');content.querySelectorAll('.drop-row').forEach(r=>r.classList.remove('drop-row'));clearDrop();
  if(!p.moved){layerClick(p.l,e);return;}
  if(p.group){layerBox.querySelectorAll('.moving').forEach(x=>x.classList.remove('moving'));const dt=p.dt||0,dk=p.dk||0;if(Math.abs(dt)<1e-6&&!dk){layout();return;}
    let bumped=0;
    return mutate(s=>{const ids=new Set(p.group.map(x=>x.id)),fixed=s.layers.filter(x=>!ids.has(x.id)),placed=[];
      for(const x of p.group.slice().sort((a,b)=>a.at-b.at)){const l=s.layers.find(y=>y.id===x.id);if(!l)continue;const at=Math.max(0,R5(x.at+dt)),want=x.track+dk,len=layerLen(l);
        const k=freeTrack(want,at,len,l.id,[...fixed,...placed]);if(k===null)throw Error('겹치지 않게 놓을 빈 줄이 없어요. 다른 곳으로 옮겨 주세요.');if(k!==want)bumped++;
        l.at=at;l.track=k;placed.push(l);}})
      .then(()=>toast(`${p.group.length}개를 함께 옮겼어요.`+(bumped?` (${bumped}개는 겹쳐서 다른 줄에)`:''))).catch(error=>{toast(error.message);layout();});}
  if(p.target==='main'){
    const a=project.assets.find(x=>x.id===p.l.asset_id);if(a?.metadata?.has_video===false||p.l.audio_only){toast('소리만 있는 파일은 기본 줄에 놓을 수 없어요.');layout();return;}
    let to=p.spot?+p.spot.el.dataset.clip+(p.spot.after?1:0):project.state.clips.length;
    const nid=uuid();mutate(s=>{s._fresh=[nid];s.layers=s.layers.filter(x=>x.id!==p.id);s.clips.splice(to,0,{id:nid,asset_id:p.l.asset_id,start:p.l.start,end:p.l.end,label:p.l.label||'',frame:p.l.frame||{mode:'fit',x:.5,y:.5,zoom:1},
      ...((p.l.speed||1)!==1?{speed:p.l.speed}:{}),...(p.l.volume===0?{mute:true}:p.l.volume!=null&&p.l.volume!==1?{volume:p.l.volume}:{}),...(p.l.denoise?{denoise:true}:{})});}).catch(error=>toast(error.message));return;}
  const want=typeof p.target==='number'?p.target:p.l.track,at=p.at??p.l.at,track=freeTrack(want,at,layerLen(p.l),p.id);
  if(track===null){toast('그 자리는 다섯 줄 모두 소리·화면이 있어 놓을 수 없어요. 빈 곳으로 옮겨 주세요.');layout();return;}
  if(track!==want)toast(`다른 구간과 겹쳐서 ${track+1}번 줄에 놓았어요.`);
  selectedLayer=p.id;
  mutate(s=>{const l=s.layers.find(x=>x.id===p.id);if(l){l.at=at;l.track=track;}}).then(()=>showLayer(p.id)).catch(error=>{toast(error.message);layout();});
});
// 옮긴 레이어가 타임라인 칸 밖(아래 줄)에 있으면 보이게 스크롤
function showLayer(id){requestAnimationFrame(()=>{const el=layerBox.querySelector(`[data-layer="${id}"]`);if(!el)return;const r=el.getBoundingClientRect(),w=wrap.getBoundingClientRect();
  if(r.bottom>w.bottom)wrap.scrollTop+=r.bottom-w.bottom+8;else if(r.top<w.top)wrap.scrollTop-=w.top-r.top+8;});}
function layerClick(l,e){
  if(e.shiftKey||e.ctrlKey||e.metaKey){if(window.__clipPicked&&!focusLayer&&!selectedLayer&&!editMulti.size&&!layerSel.size&&clip())editMulti.add(selected);   // 구간을 누른 뒤 Ctrl+클릭한 소리 조각은 그 구간과 함께 고른다
    if(selectedLayer&&selectedLayer!==l.id)layerSel.add(selectedLayer);selectedLayer=null;layerSel.has(l.id)?layerSel.delete(l.id):layerSel.add(l.id);focusLayer=!editMulti.size;layout();draw();return;}   // Shift·Ctrl+클릭: 여러 개 고르기(구간과 섞어도 됨)
  const t=tool==='blade'?bladeSpot(e).t:timeAt(e.clientX),src=snap(l.start+(t-l.at)*layerSpeed(l));
  if(tool==='blade'&&src>l.start+frame()/2&&src<l.end-frame()/2){hideCut();
    return mutate(s=>{const i=s.layers.findIndex(x=>x.id===l.id);if(i<0)return;const old=s.layers[i];const right={...clone(old),id:uuid(),start:src,at:R5(old.at+(src-old.start)/layerSpeed(old))};old.end=src;s.layers.splice(i+1,0,right);selectedLayer=right.id;}).catch(error=>toast(error.message));}
  editMulti.clear();layerSel.clear();selectedLayer=l.id;focusLayer=true;window.__clipPicked=false;layout();seekTo(t);draw();
}
// Q·W·E를 소리 줄(레이어)에도: 선택한 레이어(여러 개면 재생선이 걸친 것 모두)를 재생선 자리에서 자르기·앞 삭제·뒤 삭제
function layerTargets(){const ids=selectedLayer&&focusLayer?[selectedLayer]:[...layerSel];if(!ids.length)return null;
  const t=window.headTime(),hit=layers().filter(l=>ids.includes(l.id)&&t>l.at+frame()/2&&t<l.at+layerLen(l)-frame()/2);
  if(!hit.length)throw Error('재생선이 선택한 소리 조각 위에 있어야 해요. 조각 안으로 재생선을 옮겨 주세요.');return {t,ids:hit.map(l=>l.id)};}
function layerCut(kind){const g=layerTargets();if(!g)return null;let last=null;
  return mutate(s=>{for(const id of g.ids){const i=s.layers.findIndex(x=>x.id===id);if(i<0)continue;const l=s.layers[i],sp=layerSpeed(l),src=snap(l.start+(g.t-l.at)*sp),at=R5(l.at+(src-l.start)/sp);   // 원본 자리는 프레임에(서버와 같게), 놓인 자리는 거기서 계산해 앞뒤 조각이 딱 붙게
    if(src<=l.start||src>=l.end)continue;
    if(kind==='e'){const right={...clone(l),id:uuid(),start:src,at};l.end=src;s.layers.splice(i+1,0,right);last=right.id;}
    else if(kind==='q'){l.start=src;l.at=at;last=l.id;}else{l.end=src;last=l.id;}}
    if(g.ids.length===1&&last){selectedLayer=last;focusLayer=true;}}).then(()=>{seekTo(g.t);layout();draw();});}   // 재생선은 그 자리에 그대로
window.layerCut=layerCut;
// 소리 조각(레이어) 복사·잘라내기·붙여넣기·복제: 소리 조각을 골랐으면 영상 구간 대신 그 조각을 다룬다
let layerBuffer=null;
function chosenLayers(){if(editMulti.size)return null;const ids=selectedLayer&&focusLayer?[selectedLayer]:[...layerSel];const L=layers().filter(l=>ids.includes(l.id));return L.length?L:null;}
function copyLayers(){const L=chosenLayers();if(!L)return false;const t0=Math.min(...L.map(l=>l.at));layerBuffer=L.map(l=>({...clone(l),at:R5(l.at-t0)}));window.clearClipBuffer?.();
  toast(`소리 조각 ${L.length}개를 복사했어요. 재생선 자리에 Ctrl+V로 붙여넣어요.`);return true;}
function dropLayers(ids){selectedLayer=null;focusLayer=false;layerSel.clear();return mutate(s=>{s.layers=(s.layers||[]).filter(l=>!ids.includes(l.id));});}
function placeLayers(items,msg){const ids=[];
  return mutate(s=>{s.layers=s.layers||[];for(const b of items){const k=freeTrack(b.track,b.at,layerLen(b),null,s.layers);if(k===null)throw Error('붙일 빈 줄이 없어요. 줄을 비우고 다시 해 주세요.');const n={...clone(b),id:uuid(),track:k};s.layers.push(n);ids.push(n.id);}
    layerSel.clear();editMulti.clear();if(ids.length===1){selectedLayer=ids[0];focusLayer=true;}else{selectedLayer=null;ids.forEach(i=>layerSel.add(i));focusLayer=true;}}).then(()=>{layout();draw();toast(msg(ids.length));});}
window.layerOps={
  copy:copyLayers,
  cut(){const L=chosenLayers();if(!L)return null;copyLayers();return dropLayers(L.map(l=>l.id)).then(()=>toast(`소리 조각 ${L.length}개를 잘라냈어요. Ctrl+V로 붙여넣어요.`));},
  paste(){if(!layerBuffer)return null;const t=window.headTime();return placeLayers(layerBuffer.map(b=>({...b,at:R5(t+b.at)})),n=>`소리 조각 ${n}개를 붙여넣었어요.`);},
  dup(){const L=chosenLayers();if(!L)return null;const t1=Math.max(...L.map(l=>l.at+layerLen(l))),t0=Math.min(...L.map(l=>l.at));return placeLayers(L.map(l=>({...l,at:R5(l.at+(t1-t0))})),n=>`소리 조각 ${n}개를 복제했어요.`);},
  forgetBuffer(){layerBuffer=null;}};
window.deleteChosen=()=>(editMulti.size>1||layerSel.size)?removeMany():focusLayer&&selectedLayer?removeLayer():removeSelected();
function removeLayer(){if(!selectedLayer)throw Error('삭제할 레이어를 선택해 주세요.');const id=selectedLayer;selectedLayer=null;focusLayer=false;return mutate(s=>{s.layers=(s.layers||[]).filter(x=>x.id!==id);});}

// 맞추기: 고른 소리(또는 고른 컷 위의 소리)와 컷의 앞뒤를 한 번에 딱 맞춘다. 소리와 컷을 Ctrl+클릭으로 함께 고르면 그 컷에, 소리만 고르면 가장 가까운 컷에 맞춘다.
const signed=v=>`${v>0?'+':'−'}${Math.abs(v).toFixed(2)}초`;
function alignTarget(side,only){if(!project?.state.clips.length)throw Error('먼저 편집할 영상을 올려 주세요.');
  const ids=only?[only]:selectedLayer?[selectedLayer]:[...layerSel],cs=only?[]:[...editMulti].sort((a,b)=>a-b),index=cs.length?(side==='l'?cs[0]:cs[cs.length-1]):null;
  let L=layers().filter(l=>ids.includes(l.id));if(L.length)return {L,index};
  const sound=l=>l.audio_only||project.assets.find(a=>a.id===l.asset_id)?.metadata?.has_video===false,i=index??selected,s=alignKit.soundFor(project.state.clips,layers().filter(sound),i,side);
  if(!s)throw Error('맞출 소리를 먼저 골라 주세요. 소리 조각을 누르거나, 소리가 깔린 컷을 누르면 돼요.');return {L:[s],index:i};}
function flash(i,side){const s=alignKit.spans(project.state.clips)[i];if(s)showGuide([side==='l'?s.from:s.to],1200);}
function alignStart(only){const {L,index}=alignTarget('l',only),r=alignKit.toStart(project.state.clips,L,index);
  if(Math.abs(r.by)<1e-4){flash(r.clip,'l');toast(`이미 컷 ${r.clip+1} 시작에 딱 맞아 있어요.`);return;}
  let bumped=0;
  return mutate(s=>{const to=new Map(r.moves.map(m=>[m.id,m.at])),placed=s.layers.filter(x=>!to.has(x.id));
    for(const l of s.layers.filter(x=>to.has(x.id)).sort((a,b)=>a.at-b.at)){const k=freeTrack(l.track,to.get(l.id),layerLen(l),l.id,placed);if(k===null)throw Error('그 자리는 다섯 줄 모두 소리·화면이 있어 옮길 수 없어요.');
      if(k!==l.track)bumped++;l.at=to.get(l.id);l.track=k;placed.push(l);}})
    .then(()=>{flash(r.clip,'l');showLayer(r.moves[0].id);toast(`소리 시작을 컷 ${r.clip+1} 시작에 맞췄어요. (${signed(r.by)})`+(bumped?` ${bumped}개는 겹쳐서 다른 줄에 놓았어요.`:''));});}
function alignSoundEnd(only){const {L,index}=alignTarget('r',only),r=alignKit.soundToClip(project.state.clips,L,index);
  if(!r)throw Error('이 소리와 겹치는 컷 끝이 없어요. 소리를 컷 위로 옮긴 뒤 눌러 주세요.');
  if(r.short){flash(r.clip,'r');toast(`소리가 컷 ${r.clip+1}보다 ${r.short.toFixed(2)}초 먼저 끝나요. '컷을 소리 끝에'(F)를 누르면 컷을 줄여 맞춰요.`);return;}
  if(!r.by){flash(r.clip,'r');toast(`이미 컷 ${r.clip+1} 끝에 딱 맞아 있어요.`);return;}
  return mutate(s=>{const l=s.layers.find(x=>x.id===r.id);if(l)l.end=r.end;}).then(()=>{flash(r.clip,'r');toast(`소리 끝을 컷 ${r.clip+1} 끝에 맞춰 잘랐어요. (${signed(r.by)})`);});}
function alignClipEnd(only){const {L,index}=alignTarget('r',only),r=alignKit.clipToSound(project.state.clips,L,index,c=>project.assets.find(a=>a.id===c.asset_id)?.metadata?.duration??Infinity);
  if(!r)throw Error('이 소리와 겹치는 컷 끝이 없어요. 소리를 컷 위로 옮긴 뒤 눌러 주세요.');
  if(!r.by){flash(r.clip,'r');toast(r.short?`컷 ${r.clip+1}은 원본이 끝나서 더 늘릴 수 없어요. (${r.short.toFixed(2)}초 모자라요)`:`이미 소리 끝에 딱 맞아 있어요.`);return;}
  return mutate(s=>{s._pin=[...new Set([r.id,...L.map(l=>l.id)])];s.clips[r.clip].end=r.end;})   // 기준이 된 소리는 컷이 바뀌어도 그대로 둔다
    .then(()=>{flash(r.clip,'r');toast(`컷 ${r.clip+1} 끝을 소리 끝에 맞췄어요. (${signed(r.by)})`+(r.short?` 원본이 ${r.short.toFixed(2)}초 모자라 남은 만큼만 늘렸어요.`:'')+(window.linkOn()?'':' 연결이 꺼져 있어 뒤 소리는 제자리에 있어요.'));});}
function setMagnet(on){magnet=on;try{localStorage.setItem('studio-magnet',on?'1':'0');}catch{}const b=$('ed-magnet');b.classList.toggle('on',on);b.setAttribute('aria-pressed',String(on));b.firstChild.textContent=on?'🧲 자석 켜짐 ':'🧲 자석 꺼짐 ';}
const alignBox=document.createElement('span');alignBox.className='align-box';
alignBox.innerHTML='<button type="button" id="ed-magnet" class="ghost link-toggle" title="끌거나 자를 때 컷·소리의 앞뒤와 재생선에 딱 붙어요 (N). Alt를 누른 채 끌면 잠깐 꺼져요.">🧲 자석 <kbd>N</kbd></button>'
  +'<button type="button" id="ed-align-start" class="ghost" title="고른 소리의 시작을 컷 시작에 맞춰요 (S). 소리와 컷을 Ctrl+클릭으로 함께 고르면 그 컷에, 소리만 고르면 가장 가까운 컷에 맞춰요.">⇤ 앞 맞추기 <kbd>S</kbd></button>'
  +'<button type="button" id="ed-align-sound" class="ghost" title="컷보다 길게 남은 소리를 컷 끝에 맞춰 잘라요 (D)">소리를 컷 끝에 <kbd>D</kbd></button>'
  +'<button type="button" id="ed-align-clip" class="ghost" title="컷의 끝을 줄이거나 늘려 소리 끝에 맞춰요 (F). 녹음 길이에 화면을 맞출 때 써요.">컷을 소리 끝에 <kbd>F</kbd></button>';
document.querySelector('.timeline-heading')?.insertBefore(alignBox,zoomBox);
bind('ed-magnet','click',()=>{setMagnet(!magnet);toast(magnet?'자석을 켰어요. 컷·소리의 앞뒤에 딱 붙어요.':'자석을 껐어요. 0.01초 단위로 자유롭게 움직여요.');});
bind('ed-align-start','click',()=>alignStart());bind('ed-align-sound','click',()=>alignSoundEnd());bind('ed-align-clip','click',()=>alignClipEnd());setMagnet(magnet);

// 오른쪽 클릭 메뉴(캡컷처럼): 레이어 줄의 간격 채우기·모든 간격 채우기
const ctx=document.createElement('div');ctx.className='tl-menu hidden';document.body.appendChild(ctx);
function hideMenu(){ctx.classList.add('hidden');}
const rowItems=k=>layers().filter(x=>x.track===k).sort((a,b)=>a.at-b.at);
const R5=v=>Math.round(v*1e5)/1e5;
// t 위치의 빈 간격(또는 t에서 시작하는 조각 바로 앞 간격)
function gapAt(k,t){const items=rowItems(k);let prevEnd=0;
  for(const x of items){if(x.at>=t-EPS||(t>=prevEnd&&t<x.at)){const g=x.at-prevEnd;return g>1e-4?{from:x.at,size:g}:null;}prevEnd=Math.max(prevEnd,x.at+layerLen(x));}
  return null;}
function fillGap(k,t,all=false){const g=gapAt(k,t);if(!g){toast('채울 간격이 없어요.');return;}let n=0;
  return mutate(s=>{const m=new Map(alignKit.closeGap(s.layers||[],k,g,all).map(x=>[x.id,x.at]));n=m.size;for(const l of s.layers||[])if(m.has(l.id))l.at=m.get(l.id);})
    .then(()=>toast(all?`간격 ${g.size.toFixed(2)}초를 채우고 뒤 조각까지 ${n}개를 함께 당겼어요.`:`이 조각만 ${g.size.toFixed(2)}초 앞으로 붙였어요. 뒤 조각은 그대로예요.`)).catch(error=>toast(error.message));}
function fillAll(k){const items=rowItems(k);if(items.length<2&&!(items[0]?.at>1e-4)){toast('채울 간격이 없어요.');return;}
  let cur=items[0].at,n=0;const plan=items.map(x=>{const at=R5(cur);if(Math.abs(at-x.at)>1e-4)n++;cur=at+layerLen(x);return [x.id,at];});
  if(!n){toast('채울 간격이 없어요.');return;}
  return mutate(s=>{const m=new Map(plan);for(const l of s.layers||[])if(m.has(l.id))l.at=m.get(l.id);})
    .then(()=>toast(`${k+1}번 줄의 간격 ${n}곳을 모두 채웠어요.`)).catch(error=>toast(error.message));}
content.addEventListener('contextmenu',e=>{
  const el=e.target.closest('[data-layer]'),row=e.target.closest('.layer-row');if(!row){hideMenu();return;}
  e.preventDefault();const k=+row.dataset.track,l=el?layers().find(x=>x.id===el.dataset.layer):null,t=l?l.at:timeAt(e.clientX);
  let g=gapAt(k,t);if(!g&&l){const next=rowItems(k).find(x=>x.at>l.at+EPS);if(next)g=gapAt(k,next.at);}
  const gt=g?g.from:t,any=rowItems(k).some((x,i,a)=>i?x.at-(a[i-1].at+layerLen(a[i-1]))>1e-4:x.at>1e-4);
  ctx.innerHTML=`<button data-m="gap" ${g?'':'disabled'}>간격 채우기${g?` <small>${g.size.toFixed(2)}초</small>`:''}</button><button data-m="gap-all" ${g?'':'disabled'}>간격 채우고 뒤 조각도 함께 당기기</button><button data-m="all" ${any?'':'disabled'}>모든 간격 채우기</button>`+
    (l?`<hr><button data-m="a-start">앞을 컷 시작에 맞추기</button><button data-m="a-sound">소리를 컷 끝에 맞춰 자르기</button><button data-m="a-clip">컷을 소리 끝에 맞추기</button><hr><button data-m="sel">선택</button><button data-m="del">삭제</button>`:'');
  ctx.onclick=ev=>{const b=ev.target.closest('button');if(!b||b.disabled)return;hideMenu();const m=b.dataset.m;
    if(m==='gap'||m==='gap-all')fillGap(k,gt,m==='gap-all');else if(m==='all')fillAll(k);
    else if(m.startsWith('a-'))Promise.resolve().then(()=>({'a-start':alignStart,'a-sound':alignSoundEnd,'a-clip':alignClipEnd})[m](l.id)).catch(error=>toast(error.message));
    else if(m==='sel'){editMulti.clear();layerSel.clear();selectedLayer=l.id;focusLayer=true;layout();draw();}
    else if(m==='del'){const id=l.id;if(selectedLayer===id)selectedLayer=null;layerSel.delete(id);mutate(s=>{s.layers=(s.layers||[]).filter(x=>x.id!==id);}).catch(error=>toast(error.message));}};
  ctx.classList.remove('hidden');const w=ctx.offsetWidth,h=ctx.offsetHeight;
  ctx.style.left=Math.min(e.clientX,innerWidth-w-6)+'px';ctx.style.top=Math.min(e.clientY,innerHeight-h-6)+'px';});
window.addEventListener('pointerdown',e=>{if(!ctx.contains(e.target))hideMenu();},true);
window.addEventListener('keydown',e=>{if(e.key==='Escape')hideMenu();});
window.addEventListener('blur',hideMenu);wrap.addEventListener('scroll',hideMenu);

// 기본 줄 구간을 아래 레이어 줄로 끌어내리기(편집 중 위치 그대로)
function mainDropToLayer(p,e){
  const row=rowAt(e.clientY);if(!row||row===mainRow)return false;
  const k=row==='below'?Math.min(MAX_LAYERS,layerBox.children.length+1):+row.dataset.track;const c=project.state.clips[p.i];if(!c)return false;
  const at=snap(Math.max(0,timeAt(e.clientX)-p.grab)),free=freeTrack(k,at,clipLen(c),null);
  if(free===null){toast('그 자리는 다섯 줄 모두 차 있어 내려놓을 수 없어요.');return true;}
  // 연결이 켜져 있으면 그 화면 위에 있던 소리 조각도 같이 내려간 자리로 옮긴다(안 그러면 화면이 빠지면서 지워진다)
  let a0=0;for(let j=0;j<p.i;j++)a0+=clipLen(project.state.clips[j]);const a1=a0+clipLen(c);
  const carry=window.linkOn?.()?layers().map(l=>{const ls=layerSpeed(l),x0=Math.max(l.at,a0),x1=Math.min(l.at+layerLen(l),a1);if(x1-x0<frame()/2)return null;
    return {...clone(l),id:uuid(),at:snap(at+(x0-a0)),start:snap(l.start+(x0-l.at)*ls),end:snap(l.start+(x1-l.at)*ls)};}).filter(Boolean):[];
  mutate(s=>{s.clips.splice(p.i,1);s.layers=s.layers||[];const vid={id:uuid(),track:free,asset_id:c.asset_id,start:c.start,end:c.end,at,label:c.label||'',frame:c.frame||{mode:'fit',x:.5,y:.5,zoom:1},
    ...(clipSpeed(c)!==1?{speed:clipSpeed(c)}:{}),...(c.mute?{volume:0}:c.volume!=null&&c.volume!==1?{volume:c.volume}:{}),...(c.denoise?{denoise:true}:{})};s.layers.push(vid);
    for(const q of carry){if(q.track===free)q.track=freeTrack(free,q.at,layerLen(q),q.id,[vid])??q.track;s.layers.push(q);}}).catch(error=>toast(error.message));
  return true;
}
window.timelineHooks={mainDropToLayer,rowAt:y=>rowAt(y),mainRow,timeAt};

// PC에서 영상·오디오를 레이어 줄(또는 그 아래 빈 곳)에 끌어다 놓으면 그 줄·그 시간에 깔린다
const pending=[];
layerBox.addEventListener('dragover',e=>{if(![...(e.dataTransfer?.types||[])].includes('Files'))return;e.preventDefault();e.stopPropagation();e.dataTransfer.dropEffect='copy';
  content.querySelectorAll('.drop-row').forEach(r=>r.classList.remove('drop-row'));e.target.closest('.layer-row')?.classList.add('drop-row');});
layerBox.addEventListener('dragleave',e=>{if(!layerBox.contains(e.relatedTarget))content.querySelectorAll('.drop-row').forEach(r=>r.classList.remove('drop-row'));});
layerBox.addEventListener('drop',async e=>{if(![...(e.dataTransfer?.types||[])].includes('Files'))return;e.preventDefault();e.stopPropagation();
  content.querySelectorAll('.drop-row').forEach(r=>r.classList.remove('drop-row'));
  const row=e.target.closest('.layer-row'),k=row?+row.dataset.track:Math.min(MAX_LAYERS,layerBox.children.length+1),at=snap(timeAt(e.clientX));
  try{const files=(await droppedFiles(e.dataTransfer)).filter(isMedia).sort(byName);if(!files.length)throw Error('영상·오디오 파일만 놓을 수 있어요.');
    const known=new Set((project?.assets||[]).map(a=>a.id));
    files.forEach(f=>pending.push({name:f.name,track:k,at,known}));await uploadMedia(files,false);}catch(error){toast(error.message);}
});
let resolving=false;
function resolvePending(){
  if(resolving||!pending.length||!project)return;
  const ready=pending.map(p=>({p,a:project.assets.find(a=>a.name===p.name&&a.status==='ready'&&!p.known.has(a.id)&&!layers().some(l=>l.asset_id===a.id))})).filter(x=>x.a);
  if(!ready.length)return;resolving=true;
  ready.forEach(x=>pending.splice(pending.indexOf(x.p),1));
  mutate(s=>{s.layers=s.layers||[];const cursor={};
    for(const {p,a} of ready){const dur=Math.floor(a.metadata.duration*(s.fps||30))/(s.fps||30);
      s.clips=s.clips.filter(c=>!(c.asset_id===a.id&&c.start===0));        // 올리면서 기본 줄 끝에 자동으로 붙은 것은 치운다
      const key=p.track+':'+p.at,at=cursor[key]??p.at;cursor[key]=at+dur;
      const k=freeTrack(p.track,at,dur,null,s.layers)??Math.min(MAX_LAYERS,p.track);
      const lead=Math.min(p.lead||0,Math.max(0,dur-1/(s.fps||30)));   // 녹음: 재생이 시작되기 전 앞부분은 잘라 낸다
      s.layers.push({id:uuid(),track:k,asset_id:a.id,start:snap(lead),end:dur,at,label:p.label||a.name.replace(/\.[^.]+$/,''),frame:{mode:'fit',x:.5,y:.5,zoom:1}});}
  }).catch(error=>toast(error.message)).finally(()=>{resolving=false;});
}

// 재생 위치 표시선(모든 줄을 가로지름)
function playheadX(){const h=playhead();if(!h)return null;let off=0;for(let i=0;i<h.index;i++){const c=project.state.clips[i];off+=clipLen(c);}
  const c=project.state.clips[h.index];return (off+(h.time-c.start)/clipSpeed(c))*pps();}
function drawPlayhead(){const el=lineHead,x=window.__holdT!=null?window.__holdT*pps():playheadX();   // 옆 버튼을 꾹 누르는 중엔 그 위치
if(x===null){el.classList.add('hidden');return;}el.style.left=x+'px';el.style.top=wrap.scrollTop+'px';el.style.height=wrap.clientHeight+'px';el.classList.remove('hidden');}
$('player').addEventListener('timeupdate',drawPlayhead);$('player').addEventListener('seeked',drawPlayhead);
// 재생 중에는 매 프레임 선을 옮기고, 화면 밖으로 나가면 따라 스크롤한다.
let phLoop=0;function phTick(){const p=$('player');clipBoundary();drawPlayhead();
  const x=playheadX();if(x!==null&&!scrub&&(x>wrap.scrollLeft+wrap.clientWidth-30||x<wrap.scrollLeft))wrap.scrollLeft=Math.max(0,x-40);
  phLoop=transportPlaying()?requestAnimationFrame(phTick):0;}
$('player').addEventListener('play',()=>{if(!phLoop)phLoop=requestAnimationFrame(phTick);});

// 마우스 옆 버튼(G4=뒤로, G5=앞으로): 브라우저 뒤로·앞으로 가기 대신 재생선을 옮긴다.
// 짧게 누르면 이전·다음 컷으로 한 칸(↑·↓와 같음), 꾹 누르고 있으면 그 방향으로 계속 미끄러지듯 이동(길게 누를수록 빨라짐)
const sideBtn=e=>e.button===3||e.button===4;let hold=null;
function holdStop(){window.__holdT=null;if(!hold)return;clearTimeout(hold.timer);clearTimeout(hold.raf);hold=null;}
function holdStep(now){const h=hold;if(!h)return;const dt=Math.min(.25,(now-h.last)/1000);h.last=now;
  const held=(now-h.start)/1000,px=Math.min(2500,500+held*1000);   // 화면 기준 초당 500px → 최대 2500px
  h.t=Math.max(0,Math.min(editedLength(),h.t+h.dir*px/pps()*dt));
  // 재생선은 매 화면 바로 옮기고, 미리보기 화면은 0.2초마다만 바꾼다(너무 자주 바꾸면 영상이 따라오지 못해 멈춘 것처럼 보임)
  if(now-h.seek>200){h.seek=now;seekTo(h.t);}
  window.__holdT=h.t;const x=h.t*pps();drawPlayhead();if(x>wrap.scrollLeft+wrap.clientWidth-60)wrap.scrollLeft=x-wrap.clientWidth+60;else if(x<wrap.scrollLeft+30)wrap.scrollLeft=Math.max(0,x-30);
  if((h.dir>0&&h.t>=editedLength())||(h.dir<0&&h.t<=0)){const t=h.t;holdStop();seekTo(t);return;}
  h.raf=setTimeout(()=>holdStep(performance.now()),16);}
document.addEventListener('mousedown',e=>{if(!sideBtn(e))return;e.preventDefault();holdStop();
  if(!project?.state.clips.length)return;const dir=e.button===3?-1:1;
  hold={dir,timer:setTimeout(()=>{if(!hold)return;let t=0;try{t=editedPosition();}catch{}const now=performance.now();Object.assign(hold,{t,start:now,last:now,seek:0});hold.raf=setTimeout(()=>holdStep(performance.now()),16);},350)};
  try{window.timelineJump(dir);}catch(error){toast(error.message);}},true);
document.addEventListener('mouseup',e=>{if(!sideBtn(e))return;e.preventDefault();const t=hold?.t;holdStop();if(t!==undefined)seekTo(t);},true);
document.addEventListener('auxclick',e=>{if(sideBtn(e))e.preventDefault();},true);
window.addEventListener('blur',holdStop);
window.addEventListener('popstate',()=>{if(project)window.history.pushState(null,'',location.href);});   // 혹시 넘어가도 편집 화면을 떠나지 않게
window.history.pushState(null,'',location.href);

// 단축키 글자는 키보드 자리(e.code)로 읽는다. 한/영이 한글이어도(ㅠ·Process) B·A·E·Q·W·Ctrl+C 등이 그대로 먹는다.
window.shortcutKey=function(e){const c=e.code||'';
  if(/^Key[A-Z]$/.test(c))return c.slice(3).toLowerCase();
  const map={BracketLeft:'[',BracketRight:']',Comma:',',Period:'.',Space:' ',Delete:'Delete',Backspace:'Backspace',ArrowLeft:'ArrowLeft',ArrowRight:'ArrowRight',ArrowUp:'ArrowUp',ArrowDown:'ArrowDown',Escape:'Escape'};
  if(map[c])return map[c];const k=e.key||'';return k.length===1?k.toLowerCase():(k==='Process'?'':k);};
function typing(t){const tag=(t?.tagName||'').toLowerCase();if(t?.isContentEditable||tag==='textarea')return true;
  return tag==='input'&&!['checkbox','radio','range','button','submit','color','file'].includes((t.type||'text').toLowerCase());}
// 단축키(입력창에 글자를 쓰는 중에는 동작하지 않음)
document.addEventListener('keydown',e=>{
  if(!project||e.isComposing&&!e.code)return;
  // 글을 쓰는 칸에서만 막는다. 속도·소리 선택, 확대 슬라이더, 체크박스를 누른 뒤에도 단축키가 바로 먹게 그 칸에서 커서를 뺀다.
  if(typing(e.target))return;
  const t=e.target,tag=(t.tagName||'').toLowerCase();
  if(['select','input','button'].includes(tag)&&window.shortcutKey(e)){t.blur();}
  const key=window.shortcutKey(e)||e.key,ctrl=e.ctrlKey||e.metaKey,run=fn=>{e.preventDefault();try{Promise.resolve(fn()).catch(x=>toast(x.message));}catch(x){toast(x.message);}};
  const p=$('player');
  if(ctrl&&key.toLowerCase()==='z')return run(()=>$(e.shiftKey?'redo':'undo').click());
  if(ctrl&&key.toLowerCase()==='y')return run(()=>$('redo').click());
  if(ctrl&&key.toLowerCase()==='a')return run(selectAll);
  if(ctrl&&key.toLowerCase()==='d')return run(()=>window.layerOps.dup()??duplicate());
  if(ctrl&&key.toLowerCase()==='c')return run(()=>window.layerOps.copy()||copyClips());
  if(ctrl&&key.toLowerCase()==='x')return run(()=>window.layerOps.cut()??cutClips());
  if(ctrl&&key.toLowerCase()==='v')return run(()=>window.layerOps.paste()??pasteClips());
  if(ctrl||e.altKey)return;
  if(key==='b')return run(()=>setTool('blade'));
  if(key==='a')return run(()=>setTool('select'));
  if(key==='e'||key==='q'||key==='w')return run(()=>window.layerCut(key)??(key==='e'?splitHere():key==='q'?trimHead():trimTail()));   // 소리 조각을 골랐으면 그 조각, 아니면 영상 구간
  if(key==='s')return run(()=>alignStart());
  if(key==='d')return run(()=>alignSoundEnd());
  if(key==='f')return run(()=>alignClipEnd());
  if(key==='n')return run(()=>$('ed-magnet').click());
  if(key==='Escape'&&(editMulti.size||layerSel.size||selectedLayer))return run(()=>{editMulti.clear();layerSel.clear();selectedLayer=null;focusLayer=false;draw();});   // Esc: 선택 풀기
  if(key==='Delete'||key==='Backspace')return run(()=>window.deleteChosen());
  if(key===' ')return run(()=>{if(pendingSeek?.play){pendingSeek.play=false;return;}if(!p.paused)return p.pause();if(!p.src&&project.state.clips.length)seekTo(0);return p.play();});
  if(key==='ArrowLeft'||key==='ArrowRight')return run(()=>window.timelineNudge((key==='ArrowLeft'?-1:1)*(e.shiftKey?1:frame())));
  if(key===','||key==='.'||key==='<'||key==='>')return run(()=>window.timelineNudge((key===','||key==='<'?-1:1)*(e.shiftKey?1:frame())));
  if(key==='ArrowUp'||key==='ArrowDown')return run(()=>window.timelineJump(key==='ArrowUp'?-1:1));
  if(key==='['||key===']')return run(()=>{const n=selected+(key==='['?-1:1);if(project.state.clips[n])selectClip(n,false);});
});
})();

/* 자동 저장: 입력을 멈추고 1초 뒤 저장한다(구간 경계·이름·화면 설정·표기 사전·분석용 메모). 저장 버튼을 눌러도 같은 결과. */
(function(){
const groups={
  clip:{ids:['clip-label','clip-start','clip-end'],save(){const i=selected,c=project.state.clips[i];if(!c)return;const label=$('clip-label').value,start=+$('clip-start').value,end=+$('clip-end').value,max=project.assets.find(a=>a.id===c.asset_id)?.metadata.duration??Infinity;
    if(!(Number.isFinite(start)&&Number.isFinite(end)&&start>=0&&end>start&&end<=max+.001))throw Error('구간 시작·종료 시간을 확인해 주세요(자동 저장 보류).');
    if(label===(c.label||'')&&start===c.start&&end===c.end)return;return mutate(s=>Object.assign(s.clips[i],{label,start,end}));}},
  frame:{ids:['frame-mode','frame-x','frame-y','frame-zoom'],save(){const i=selected;if(!project.state.clips[i])return;const f=frameValues();if(JSON.stringify(f)===JSON.stringify(project.state.clips[i].frame))return;return mutate(s=>{s.clips[i].frame=f;});}},
  name:{ids:['project-name'],save(){const name=$('project-name').value.trim();if(!name||name===project.name)return;return mutate(()=>{});}},
  corrections:{ids:['corrections'],save(){const v=$('corrections').value;if(v===(project.state.corrections||''))return;return mutate(s=>{s.corrections=v;captionFindings.clear();});}},
  notes:{ids:['vocabulary','reference-script'],save(){const vocabulary=$('vocabulary').value,reference=$('reference-script').value;if(vocabulary===(project.state.vocabulary||'')&&reference===(project.state.reference_script||''))return;return mutate(s=>{s.vocabulary=vocabulary;s.reference_script=reference;},false);}}
};
const timers={};
function flag(text){const el=$('save-status');if(el)el.textContent=text;}
for(const [name,g] of Object.entries(groups)){
  for(const id of g.ids){
    const el=$(id);if(!el)continue;
    el.addEventListener('input',()=>{if(!project)return;flag('입력 중… 곧 자동 저장돼요');clearTimeout(timers[name]);
      timers[name]=setTimeout(()=>{try{Promise.resolve(g.save()).catch(e=>toast(e.message));}catch(e){toast(e.message);}},1000);});
  }
}
// 대본·연출 지침·유형 입력은 이 브라우저에 임시 저장해 두었다가 다시 열면 복원(편집에 적용된 지침과 구분하려고 서버 상태는 건드리지 않음)
const drafts=['edit-script','edit-directions','guided-text'];
const key=id=>`studio-draft:${project?.id}:${id}`;
for(const id of drafts){const el=$(id);if(!el)continue;
  el.addEventListener('input',()=>{if(!project)return;try{localStorage.setItem(key(id),el.value);}catch{}});}
let restored=null;
setInterval(()=>{if(!project||restored===project.id)return;restored=project.id;
  for(const id of drafts){const el=$(id);if(!el)continue;try{const v=localStorage.getItem(key(id));if(v!==null&&v!==el.value&&!el.matches(':focus'))el.value=v;}catch{}}},700);
})();

// 재생 속도(슬로우·빠르게): 레이어를 선택했으면 그 레이어, 아니면 선택한 기본 줄 구간에 적용.
(function(){
  const row=document.querySelector('.edit-tools');if(!row)return;const layerSel=window.layerSelSet||new Set();
  // 0.1배 단위 막대: 끌면 숫자가 바로 바뀌고 손을 떼면 적용. −·+ 버튼은 0.1배씩, 숫자를 두 번 누르면 1배로.
  const box=document.createElement('div');box.className='layer-speed speed-bar';box.title='선택한 구간·레이어 재생 속도 (1 미만 = 슬로우). 막대를 끌거나 −·+로 0.1배씩. 숫자를 두 번 누르면 1배';
  box.innerHTML='<span id="speed-target">속도</span><button type="button" class="sp-step" data-d="-1" aria-label="0.1배 느리게">−</button><input id="layer-speed" type="range" min="0.3" max="3" step="0.1" value="1" disabled aria-label="재생 속도"><button type="button" class="sp-step" data-d="1" aria-label="0.1배 빠르게">+</button><b id="speed-val">1.0×</b>';
  (row.querySelector('.bars-stack')||row.appendChild(Object.assign(document.createElement('div'),{className:'bars-stack'}))).appendChild(box);const sel=box.querySelector('input'),lab=box.querySelector('#speed-target'),val=box.querySelector('#speed-val');
  const R1=v=>Math.round(v*10)/10,fmt=v=>(Math.abs(v-R1(v))<1e-9?R1(v).toFixed(1):String(+v.toFixed(2)))+'×';
  let cur=1;const show=v=>{val.textContent=fmt(v);val.classList.toggle('changed',Math.abs(v-1)>1e-9);};
  // 표시할 값: 여러 개를 골랐으면 고른 것 중 맨 앞(구간 우선), 아니면 고른 레이어·구간
  function target(){if(editMulti.size){const c=project?.state.clips?.[Math.min(...editMulti)];if(c)return {kind:'clip',item:c};}
    const id=window.selectedLayerId?.()||(layerSel.size?[...layerSel][0]:null),l=id&&(project?.state.layers||[]).find(x=>x.id===id);
    if(l)return {kind:'layer',item:l};const c=project?.state.clips?.[selected];return c?{kind:'clip',item:c}:null;}
  function refresh(){if(document.activeElement===sel&&sel.dataset.drag)return;const t=target();sel.disabled=!t;box.querySelectorAll('.sp-step').forEach(b=>b.disabled=!t);
    const n=editMulti.size+layerSel.size;lab.textContent=n>1?`속도 (${n}개)`:t?.kind==='layer'?'레이어 속도':'구간 속도';
    cur=t?+(t.item.speed||1):1;sel.value=String(cur);show(cur);}
  // 끌어서 여러 개를 골랐으면(기본 줄 구간·레이어) 고른 것 모두에 적용한다.
  function apply(v){const t=target();if(!t)return;v=Math.min(4,Math.max(.25,v));
    const cids=editMulti.size?[...editMulti].map(i=>project.state.clips[i]?.id).filter(Boolean):(t.kind==='clip'&&!layerSel.size?[t.item.id]:[]);
    const lids=layerSel.size?[...layerSel]:(t.kind==='layer'&&!editMulti.size?[t.item.id]:[]);
    let skipped=0;cur=v;sel.value=String(v);show(v);
    mutate(s=>{for(const x of [...s.clips.filter(c=>cids.includes(c.id)),...(s.layers||[]).filter(l=>lids.includes(l.id))]){
        if(x.visual_asset_id&&v!==1){skipped++;continue;}
        if(v===1)delete x.speed;else x.speed=v;}}).then(()=>{const n=cids.length+lids.length-skipped;toast(`${n}개에 ${fmt(v)} 적용했어요.`+(skipped?` (화면을 바꿔 얹은 ${skipped}개는 빼고)`:''));}).catch(error=>{toast(error.message);refresh();});}
  sel.addEventListener('pointerdown',()=>{sel.dataset.drag='1';});sel.addEventListener('pointerup',()=>setTimeout(()=>delete sel.dataset.drag,60));
  sel.addEventListener('input',()=>show(+sel.value));
  sel.addEventListener('change',()=>{delete sel.dataset.drag;const v=R1(+sel.value);if(Math.abs(v-cur)>1e-9)apply(v);});
  box.querySelectorAll('.sp-step').forEach(b=>b.addEventListener('click',()=>{const v=R1((Math.abs(cur-R1(cur))<1e-9?cur:(+b.dataset.d>0?Math.floor(cur*10)/10:Math.ceil(cur*10)/10))+ +b.dataset.d*.1);if(v<.3||v>4)return;apply(v);}));
  val.addEventListener('dblclick',()=>{if(target()&&cur!==1)apply(1);});
  sel.addEventListener('keydown',e=>{if(!e.ctrlKey&&!e.metaKey&&!e.altKey&&/^(Arrow|Home$|End$|Page)/.test(e.key))e.stopPropagation();});   // 막대에서 ←→는 속도 조절(타임라인 이동 아님). Ctrl+Z 같은 단축키는 그대로 통과
  box.addEventListener('pointerup',()=>setTimeout(()=>{if(box.contains(document.activeElement)&&document.activeElement!==sel)document.activeElement.blur();},0));   // −·+ 버튼에 포커스가 남아 스페이스가 버튼을 다시 누르지 않게
  (window.layoutHooks=window.layoutHooks||[]).push(refresh);
  document.addEventListener('pointerup',()=>setTimeout(refresh,0));
  document.addEventListener('keyup',()=>setTimeout(refresh,0));   // Ctrl+A 전체 선택 뒤에도 칸 이름을 바로 바꾼다
})();
// 소리 크기: 선택한 기본 줄 구간·레이어(여러 개 골랐으면 모두)의 소리를 0~200%로.
(function(){
  const row=document.querySelector('.edit-tools');if(!row)return;const layerSel=window.layerSelSet||new Set();
  // 속도 막대와 같은 모양: 10% 단위 막대, −·+는 10%씩, 숫자를 두 번 누르면 100%로.
  const box=document.createElement('div');box.className='layer-speed speed-bar vol-bar';box.title='선택한 구간·오디오 소리 크기 (100% = 원래 크기, 최대 200%). 막대를 끌거나 −·+로 10%씩. 숫자를 두 번 누르면 100%';
  box.innerHTML='<span id="vol-target">소리</span><button type="button" class="sp-step" data-d="-1" aria-label="10% 작게">−</button><input id="layer-volume" type="range" min="0" max="2" step="0.1" value="1" disabled aria-label="소리 크기"><button type="button" class="sp-step" data-d="1" aria-label="10% 크게">+</button><b id="vol-val">100%</b><button type="button" id="vol-auto" class="sp-auto" title="고른 구간·소리 조각마다 원본 소리 크기를 재서, 작게 녹음된 소리를 잘 들리게 자동으로 키워요(최대 4000%)">자동</button>';
  (row.querySelector('.bars-stack')||row.appendChild(Object.assign(document.createElement('div'),{className:'bars-stack'}))).appendChild(box);const sel=box.querySelector('input'),lab=box.querySelector('#vol-target'),val=box.querySelector('#vol-val');
  const R1=v=>Math.round(v*10)/10;let cur=1;
  const show=v=>{val.textContent=Math.round(v*100)+'%';val.classList.toggle('changed',Math.abs(v-1)>1e-9);};
  function target(){if(editMulti.size){const c=project?.state.clips?.[Math.min(...editMulti)];if(c)return {kind:'clip',item:c};}
    const id=window.selectedLayerId?.()||(layerSel.size?[...layerSel][0]:null),l=id&&(project?.state.layers||[]).find(x=>x.id===id);
    if(l)return {kind:'layer',item:l};const c=project?.state.clips?.[selected];return c?{kind:'clip',item:c}:null;}
  function refresh(){if(sel.dataset.drag)return;const t=target();sel.disabled=!t;box.querySelectorAll('.sp-step').forEach(b=>b.disabled=!t);
    const n=editMulti.size+layerSel.size;lab.textContent=n>1?`소리 (${n}개)`:'소리';
    cur=t?+(t.item.volume??1):1;sel.value=String(cur);show(cur);}
  function picked(){const t=target();if(!t)return null;
    const cids=editMulti.size?[...editMulti].map(i=>project.state.clips[i]?.id).filter(Boolean):(t.kind==='clip'&&!layerSel.size?[t.item.id]:[]);
    const lids=layerSel.size?[...layerSel]:(t.kind==='layer'&&!editMulti.size?[t.item.id]:[]);return {cids,lids};}
  function apply(v){const t=target();if(!t)return;v=Math.min(40,Math.max(0,R1(v)));
    const cids=editMulti.size?[...editMulti].map(i=>project.state.clips[i]?.id).filter(Boolean):(t.kind==='clip'&&!layerSel.size?[t.item.id]:[]);
    const lids=layerSel.size?[...layerSel]:(t.kind==='layer'&&!editMulti.size?[t.item.id]:[]);
    cur=v;sel.value=String(v);show(v);
    mutate(s=>{for(const x of [...s.clips.filter(c=>cids.includes(c.id)),...(s.layers||[]).filter(l=>lids.includes(l.id))]){if(v===1)delete x.volume;else x.volume=v;}})
      .then(()=>{toast(`${cids.length+lids.length}개 소리를 ${Math.round(v*100)}%로 맞췄어요.`);window.syncLayerPreview?.();}).catch(error=>{toast(error.message);refresh();});}
  sel.addEventListener('pointerdown',()=>{sel.dataset.drag='1';});sel.addEventListener('pointerup',()=>setTimeout(()=>delete sel.dataset.drag,60));
  sel.addEventListener('input',()=>show(+sel.value));
  sel.addEventListener('change',()=>{delete sel.dataset.drag;const v=R1(+sel.value);if(Math.abs(v-cur)>1e-9)apply(v);});
  box.querySelectorAll('.sp-step').forEach(b=>b.addEventListener('click',()=>{const base=Math.abs(cur-R1(cur))<1e-9?cur:(+b.dataset.d>0?Math.floor(cur*10)/10:Math.ceil(cur*10)/10);const step=base>=2&&+b.dataset.d>0||base>2?.5:.1;const v=R1(base+ +b.dataset.d*step);if(v<0||v>40)return;apply(v);}));   // 200% 위는 50%씩(최대 4000%)
  // 자동: 고른 것마다 그 구간 원본 파형(초당 10개 최고값)을 보고, 대부분이 잘 들리게(상위 5% 값 → 50%) 키우되 가장 큰 소리가 넘치지 않게(최고값 → 85%) 맞춘다.
  const peaksCache=new Map();
  async function peaksOf(id){if(!peaksCache.has(id))peaksCache.set(id,fetch('/api/assets/'+id+'/peaks',{credentials:'same-origin'}).then(r=>{if(!r.ok)throw Error('파형을 못 읽었어요.');return r.json();}).catch(e=>{peaksCache.delete(id);throw e;}));return peaksCache.get(id);}
  function autoGain(pk,start,end){const rate=pk.rate||10,a=Math.max(0,Math.floor(start*rate)),b=Math.min(pk.peaks.length,Math.ceil(end*rate));const v=pk.peaks.slice(a,b).filter(x=>x>0).sort((x,y)=>x-y);if(!v.length)return null;
    const p95=v[Math.min(v.length-1,Math.floor(v.length*.95))],max=v[v.length-1];return Math.min(40,Math.max(1,Math.min(.5/p95,.85/max)));}
  box.querySelector('#vol-auto').addEventListener('click',async()=>{const g=picked();if(!g)return;const items=[...project.state.clips.filter(c=>g.cids.includes(c.id)),...(project.state.layers||[]).filter(l=>g.lids.includes(l.id))];if(!items.length)return;
    try{const want=new Map();for(const x of items){const v=autoGain(await peaksOf(x.asset_id),x.start,x.end);if(v)want.set(x.id,Math.round(v*10)/10);}
      if(!want.size)return toast('고른 곳에 소리가 없어요.');
      await mutate(s=>{for(const x of [...s.clips,...(s.layers||[])])if(want.has(x.id)){const v=want.get(x.id);if(v===1)delete x.volume;else x.volume=v;}});
      const vs=[...want.values()];toast(`${want.size}개 소리를 자동으로 맞췄어요 (${Math.round(Math.min(...vs)*100)}%~${Math.round(Math.max(...vs)*100)}%).`);refresh();window.syncLayerPreview?.();}catch(e){toast(e.message);}});
  val.addEventListener('dblclick',()=>{if(target()&&cur!==1)apply(1);});
  sel.addEventListener('keydown',e=>{if(!e.ctrlKey&&!e.metaKey&&!e.altKey&&/^(Arrow|Home$|End$|Page)/.test(e.key))e.stopPropagation();});
  box.addEventListener('pointerup',()=>setTimeout(()=>{if(box.contains(document.activeElement)&&document.activeElement!==sel)document.activeElement.blur();},0));
  (window.layoutHooks=window.layoutHooks||[]).push(refresh);
  document.addEventListener('pointerup',()=>setTimeout(refresh,0));
  document.addEventListener('keyup',()=>setTimeout(refresh,0));   // Ctrl+A 전체 선택 뒤에도 칸 이름을 바로 바꾼다
})();

// 오디오 추출: 선택한 기본 줄 구간의 소리를 위 레이어 줄(소리 전용)로 떼어 내고, 구간 자체는 소리를 끈다.
// 떼어 낸 소리는 화면과 따로 옮기고·자르고·지울 수 있다. 다시 누르면(소리 끈 구간 선택 시) 원래대로 합친다.
(function(){
  const row=document.querySelector('.edit-tools');if(!row)return;
  const btn=document.createElement('button');btn.type='button';btn.id='ed-extract-audio';btn.className='ghost';btn.title='선택한 구간의 소리를 위 레이어 줄로 떼어 내요 (R)';
  btn.innerHTML='♪ 오디오 추출 <kbd>R</kbd>';btn.dataset.mode='extract';row.appendChild(btn);   // 프로젝트를 열기 전에도 버튼 이름이 보이게
  const targets=()=>{const cs=project?.state.clips||[];const idx=(typeof editMulti!=='undefined'&&editMulti.size)?[...editMulti]:[selected];return idx.filter(i=>cs[i]).sort((a,b)=>a-b);};
  function refresh(){if(!project){btn.disabled=true;return;}const t=targets();btn.disabled=!t.length;
    const allMuted=t.length&&t.every(i=>project.state.clips[i].mute);btn.innerHTML=allMuted?'♪ 오디오 되돌리기':'♪ 오디오 추출 <kbd>R</kbd>';btn.dataset.mode=allMuted?'restore':'extract';}
  function extract(){const idx=targets();if(!idx.length)throw Error('소리를 떼어 낼 구간을 선택해 주세요.');
    return mutate(s=>{s.layers=s.layers||[];const offs=[];let off=0;for(const c of s.clips){offs.push(off);off+=clipLen(c);}
      const len=l=>(l.end-l.start)/(l.speed||1);let made=0;
      for(const i of idx){const c=s.clips[i];if(c.mute)continue;const a=offs[i],b=a+clipLen(c);
        let k=1;for(;k<=5;k++){if(!s.layers.some(l=>l.track===k&&l.at<b-1e-3&&l.at+len(l)>a+1e-3))break;}
        if(k>5)throw Error('소리를 놓을 빈 레이어 줄이 없어요. 겹치는 레이어를 정리해 주세요.');
        s.layers.push({id:uuid(),track:k,asset_id:c.asset_id,start:c.start,end:c.end,at:a,label:'♪ '+(c.label||'오디오'),audio_only:true,from_clip:c.id,frame:{mode:'fit',x:.5,y:.5,zoom:1},
          ...(clipSpeed(c)!==1?{speed:clipSpeed(c)}:{}),...(c.volume!=null&&c.volume!==1?{volume:c.volume}:{}),...(c.denoise?{denoise:true}:{})});   // 배속·소리 크기·노이즈 제거도 그대로 옮긴다
        c.mute=true;made++;}
      if(!made)throw Error('이미 소리를 떼어 낸 구간이에요.');}).then(()=>toast('소리를 레이어 줄로 떼어 냈어요. 화면과 따로 편집할 수 있어요.'));}
  function restore(){const idx=targets();let removed=0;return mutate(s=>{const r=alignKit.dropDetached(s.clips,s.layers||[],idx,uuid,1/(s.fps||30));removed=r.removed;s.layers=r.layers;
      for(const i of idx)delete s.clips[i].mute;}).then(()=>toast(removed?'떼어 낸 소리를 지우고 구간 소리를 다시 켰어요.':'구간 소리를 다시 켰어요. 이 구간에서 떼어 낸 소리는 없어서 위에 깔린 소리는 그대로 뒀어요.'));}
  btn.addEventListener('click',()=>{(btn.dataset.mode==='restore'?restore():extract()).catch(e=>toast(e.message));});
  document.addEventListener('keydown',e=>{if(window.shortcutKey(e)!=='r')return;if(e.ctrlKey||e.metaKey||e.altKey)return;const t=e.target;if(t&&(t.tagName==='TEXTAREA'||t.isContentEditable||t.tagName==='INPUT'&&!['checkbox','radio','range','button'].includes(t.type)))return;e.preventDefault();btn.click();});
  (window.layoutHooks=window.layoutHooks||[]).push(refresh);
  document.addEventListener('pointerup',()=>setTimeout(refresh,0));
  document.addEventListener('keyup',()=>setTimeout(refresh,0));   // Ctrl+A 전체 선택 뒤에도 칸 이름을 바로 바꾼다
 
  refresh();
})();

// 연결 켜기/끄기(캡컷 '연결'처럼): 켜면 레이어·떼어 낸 소리가 밑의 기본 줄 화면에 붙어 같이 잘리고·지워지고·당겨진다.
(function(){
  const row=document.querySelector('.edit-tools');if(!row)return;
  const btn=document.createElement('button');btn.type='button';btn.id='ed-link';btn.className='ghost link-toggle';
  row.appendChild(btn);
  function refresh(){const on=window.linkOn();btn.classList.toggle('on',on);btn.setAttribute('aria-pressed',String(on));
    btn.textContent=on?'🔗 연결 켜짐':'🔗 연결 꺼짐';
    btn.title=on?'켜짐: 기본 줄을 자르거나 지우면 그 위 소리·레이어도 같이 잘리고 당겨져요. 누르면 꺼요.':'꺼짐: 기본 줄을 고쳐도 소리·레이어는 지금 시간에 그대로 있어요. 누르면 켜요.';}
  btn.addEventListener('click',()=>{localStorage.setItem('studio-link',window.linkOn()?'0':'1');refresh();
    toast(window.linkOn()?'연결을 켰어요. 기본 줄을 자르면 그 위 소리도 같이 잘려요.':'연결을 껐어요. 소리·레이어는 시간 위치 그대로 있어요.');});
  refresh();
})();

// 녹음(캡컷 녹음처럼): 🎙 누르면 3·2·1 뒤 재생 위치부터 편집본을 재생하면서 마이크를 녹음한다.
// 다시 누르거나(■) Space·Esc를 누르거나 편집본 끝에 닿으면 멈추고, 녹음한 소리를 시작한 자리의 빈 소리 줄에 깐다.
(function(){
  const row=document.querySelector('.edit-tools');if(!row)return;
  const btn=document.createElement('button');btn.type='button';btn.id='ed-record';btn.className='ghost rec-btn';btn.innerHTML='🎙 녹음';
  btn.title='재생 위치부터 편집본을 틀면서 내 목소리를 녹음해요. 다시 누르거나 Space·Esc로 멈춰요.';
  const opt=document.createElement('label');opt.className='rec-opt';opt.title='녹음하는 동안 편집본 소리를 꺼서 마이크에 다시 들어가지 않게 해요';
  opt.innerHTML='<input type="checkbox" id="rec-mute" checked> 녹음 중 원래 소리 끄기';
  row.append(btn,opt);
  let st=null;   // {phase:'count'|'rec', stream, rec, chunks, at, recMs, playMs, timer}
  const overlay=document.createElement('div');overlay.className='rec-count hidden';
  const host=$('player')?.parentElement;if(host){if(getComputedStyle(host).position==='static')host.style.position='relative';host.appendChild(overlay);}
  function stamp(){const d=new Date(),z=n=>String(n).padStart(2,'0');return `${z(d.getMonth()+1)}${z(d.getDate())}-${z(d.getHours())}${z(d.getMinutes())}${z(d.getSeconds())}`;}
  async function toWav(blob){const ctx=new (window.AudioContext||window.webkitAudioContext)();
    try{const buf=await ctx.decodeAudioData(await blob.arrayBuffer()),n=buf.length,rate=buf.sampleRate,ch=buf.numberOfChannels,out=new DataView(new ArrayBuffer(44+n*2));
      const w=(o,t)=>{for(let i=0;i<t.length;i++)out.setUint8(o+i,t.charCodeAt(i));};
      w(0,'RIFF');out.setUint32(4,36+n*2,true);w(8,'WAVE');w(12,'fmt ');out.setUint32(16,16,true);out.setUint16(20,1,true);out.setUint16(22,1,true);
      out.setUint32(24,rate,true);out.setUint32(28,rate*2,true);out.setUint16(32,2,true);out.setUint16(34,16,true);w(36,'data');out.setUint32(40,n*2,true);
      const data=[...Array(ch).keys()].map(c=>buf.getChannelData(c));
      for(let i=0;i<n;i++){let v=0;for(const d of data)v+=d[i];v=Math.max(-1,Math.min(1,v/ch));out.setInt16(44+i*2,v<0?v*0x8000:v*0x7fff,true);}
      return new Blob([out],{type:'audio/wav'});}finally{ctx.close();}}
  function idle(){btn.classList.remove('on');btn.innerHTML='🎙 녹음';overlay.classList.add('hidden');window.recMute=false;}
  async function start(){
    if(!project?.state.clips.length)throw Error('먼저 편집할 영상을 올려 주세요.');
    if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw Error('이 브라우저는 녹음을 지원하지 않아요. Chrome이나 Edge에서 열어 주세요.');
    let stream;try{stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:!$('rec-mute')?.checked,noiseSuppression:false,autoGainControl:false,channelCount:1,sampleRate:48000}});}
    catch(e){throw Error('마이크를 쓸 수 없어요. 브라우저 주소창의 마이크 권한을 허용하고 마이크가 연결됐는지 확인해 주세요.');}
    $('player').pause();const K=window.timelineKit,at=K.snap(editedPosition());
    st={phase:'count',stream,chunks:[],at};btn.classList.add('on');btn.innerHTML='■ 취소';
    for(const n of [3,2,1]){if(!st||st.phase!=='count')return;overlay.textContent=n;overlay.classList.remove('hidden');await new Promise(r=>setTimeout(r,800));}
    if(!st||st.phase!=='count')return;overlay.classList.add('hidden');
    const type=['audio/webm;codecs=opus','audio/webm','audio/ogg;codecs=opus'].find(t=>MediaRecorder.isTypeSupported(t))||'';
    const rec=new MediaRecorder(stream,type?{mimeType:type,audioBitsPerSecond:192000}:{});st.rec=rec;st.phase='rec';
    rec.ondataavailable=e=>{if(e.data.size)st?.chunks.push(e.data);};
    rec.onstart=()=>{st.recMs=performance.now();window.recMute=$('rec-mute').checked;
      const p=$('player');p.addEventListener('playing',()=>{if(st&&!st.playMs)st.playMs=performance.now();},{once:true});seekEdited(st.at,true);};
    rec.start(250);
    const t0=performance.now();st.timer=setInterval(()=>{const sec=(performance.now()-t0)/1000;btn.innerHTML=`■ 정지 ${Math.floor(sec/60)}:${String(Math.floor(sec%60)).padStart(2,'0')}`;
      const end=window.timelineKit.total();if(st?.playMs&&editedPosition()>=end-0.05)stop();},200);
    btn.innerHTML='■ 정지 0:00';
  }
  function cancel(){if(!st)return;st.stream.getTracks().forEach(t=>t.stop());st=null;idle();toast('녹음을 취소했어요.');}
  function stop(){if(!st)return;if(st.phase==='count')return cancel();const s=st;st=null;clearInterval(s.timer);$('player').pause();
    s.rec.onstop=async()=>{s.stream.getTracks().forEach(t=>t.stop());idle();
      const blob=new Blob(s.chunks,{type:s.rec.mimeType||'audio/webm'});if(blob.size<2000){toast('녹음된 소리가 없어요. 마이크를 확인해 주세요.');return;}
      const lead=s.playMs&&s.recMs?Math.max(0,(s.playMs-s.recMs)/1000):0;
      // 브라우저 녹음(webm)에는 길이 정보가 없어 원본 검사를 못 통과하므로 WAV로 바꿔 올린다
      let wav;try{wav=await toWav(blob);}catch(e){toast('녹음을 변환하지 못했어요: '+e.message);return;}
      const name=`녹음 ${stamp()}.wav`,file=new File([wav],name,{type:'audio/wav'});
      const known=new Set((project?.assets||[]).map(a=>a.id));const n=window.timelineKit.layers().filter(l=>/^🎙 녹음/.test(l.label||'')).length+1;
      window.timelineKit.addPending({name,track:1,at:s.at,known,lead,label:`🎙 녹음 ${n}`});
      toast('녹음을 올리고 있어요. 다 올라가면 시작한 자리 소리 줄에 깔려요.');
      try{await uploadMedia([file],false);}catch(error){toast(error.message);}};
    s.rec.stop();}
  btn.addEventListener('click',()=>{if(st)return st.phase==='count'?cancel():stop();start().catch(error=>{if(st){st.stream?.getTracks().forEach(t=>t.stop());st=null;}idle();toast(error.message);});});
  document.addEventListener('keydown',e=>{if(!st)return;if(e.key==='Escape'||e.code==='Space'){e.preventDefault();e.stopImmediatePropagation();st.phase==='count'?cancel():stop();}},true);
})();

// 좌우반전: 셀카로 찍어 포장지 글씨가 거꾸로 보일 때. 고른 구간이 여러 개면 그 구간만, 아니면 전체에 켜고 끈다.
(function(){
  const row=document.querySelector('.edit-tools');if(!row)return;
  const btn=document.createElement('button');btn.type='button';btn.id='ed-flip';btn.className='ghost link-toggle';
  btn.title='포장지 글씨가 거꾸로 보일 때 화면을 좌우로 뒤집어요. 여러 구간을 골랐으면 그 구간만, 아니면 전체에 적용해요.';row.appendChild(btn);
  const ids=()=>{const cs=project?.state.clips||[];return editMulti.size>1?[...editMulti].map(i=>cs[i]?.id).filter(Boolean):cs.map(c=>c.id);};
  const items=()=>{const want=new Set(ids());return (project?.state.clips||[]).filter(c=>want.has(c.id));};
  function refresh(){const it=items();btn.disabled=!it.length;const on=it.length>0&&it.every(c=>c.frame?.flip);btn.classList.toggle('on',on);btn.textContent=on?'⇋ 좌우반전 켜짐':'⇋ 좌우반전';}
  btn.addEventListener('click',()=>{const it=items();if(!it.length)return;const want=new Set(it.map(c=>c.id)),on=!it.every(c=>c.frame?.flip);
    mutate(s=>{for(const c of s.clips)if(want.has(c.id)){c.frame={...(c.frame||{mode:'fit',x:.5,y:.5,zoom:1})};if(on)c.frame.flip=true;else delete c.frame.flip;}})
      .then(()=>{refresh();toast(on?`${it.length}개 구간을 좌우로 뒤집었어요.`:`${it.length}개 구간의 좌우반전을 껐어요.`);}).catch(error=>toast(error.message));});
  (window.layoutHooks=window.layoutHooks||[]).push(refresh);
  document.addEventListener('pointerup',()=>setTimeout(refresh,0));document.addEventListener('keyup',()=>setTimeout(refresh,0));
  refresh();
})();

// 노이즈 제거: 선택한 기본 줄 구간·소리 레이어(여러 개면 모두)에 켜고 끈다. 렌더(미리보기 영상·최종 편집본)에 반영된다.
(function(){
  const row=document.querySelector('.edit-tools');if(!row)return;const layerSel=window.layerSelSet||new Set();
  const btn=document.createElement('button');btn.type='button';btn.id='ed-denoise';btn.className='ghost link-toggle';
  btn.title='선택한 구간·소리의 웅웅거림·바닥 잡음을 줄여요. 렌더 미리보기·최종 편집본에 들어가요.';row.appendChild(btn);
  function targets(){const id=window.selectedLayerId?.();
    const cids=editMulti.size?[...editMulti].map(i=>project?.state.clips[i]?.id).filter(Boolean):(!id&&project?.state.clips[selected]?[project.state.clips[selected].id]:[]);
    const lids=layerSel.size?[...layerSel]:(id&&!editMulti.size?[id]:[]);return {cids,lids};}
  function items(){const {cids,lids}=targets();return [...(project?.state.clips||[]).filter(c=>cids.includes(c.id)),...(project?.state.layers||[]).filter(l=>lids.includes(l.id))];}
  function refresh(){const it=items();btn.disabled=!it.length;const on=it.length&&it.every(x=>x.denoise);btn.classList.toggle('on',!!on);
    btn.textContent=on?'🎧 노이즈 제거 켜짐':'🎧 노이즈 제거';}
  btn.addEventListener('click',()=>{const {cids,lids}=targets(),it=items();if(!it.length)return;const on=!it.every(x=>x.denoise);
    mutate(s=>{for(const x of [...s.clips.filter(c=>cids.includes(c.id)),...(s.layers||[]).filter(l=>lids.includes(l.id))]){if(on)x.denoise=true;else delete x.denoise;}})
      .then(()=>{refresh();toast(on?`${it.length}개에 노이즈 제거를 켰어요. '렌더 미리보기'나 최종 편집본에서 들려요.`:`${it.length}개의 노이즈 제거를 껐어요.`);}).catch(error=>toast(error.message));});
  (window.layoutHooks=window.layoutHooks||[]).push(refresh);
  document.addEventListener('pointerup',()=>setTimeout(refresh,0));
  document.addEventListener('keyup',()=>setTimeout(refresh,0));   // Ctrl+A 전체 선택 뒤에도 칸 이름을 바로 바꾼다
 refresh();
})();
