'use strict';
const $ = id => document.getElementById(id);
const esc = text => String(text ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const clone = x => structuredClone(x);
const uuid = () => crypto.randomUUID();
const seconds = n => Number(n).toFixed(2);
const clock = (value, millis=false) => {value=Math.max(0,Number(value)||0);const h=Math.floor(value/3600),m=Math.floor(value/60)%60,s=Math.floor(value)%60;return `${h ? String(h).padStart(2,'0')+':' : ''}${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}${millis?'.'+String(Math.floor(value*1000)%1000).padStart(3,'0'):''}`;};
const bytes = n => n >= 1e9 ? `${(n/1e9).toFixed(2)} GB` : `${(n/1e6).toFixed(1)} MB`;
let project=null, config=null, selected=0, activeAsset=null, history=[], future=[], saveQueue=Promise.resolve(), saving=0;
let mode='edited', rendered=null, currentJobIds=new Map(), pollTimer=null, uploadAbort=null, uploadPaused=false;
let contextEnd=null, currentSource=null, pendingSeek=null;
let desktopTimer=null, latestAuto=null, latestExport=null, quickStarting=false, latestScript=null, latestGuided=null, guidedStarting=false, scriptStarting=false, scriptFormProject=null;
const captionFindings=new Map();
function toast(message){$('toast').textContent=message;$('toast').style.display='block';clearTimeout(toast.timer);toast.timer=setTimeout(()=>$('toast').style.display='none',6000);}
async function api(path, options={}){
  const response=await fetch('/api'+path,{...options,headers:{...(options.body && typeof options.body==='string'?{'Content-Type':'application/json'}:{}),...options.headers}});
  if(response.status===401 && path!='/login'){if(!options.retried){const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:'{"password":""}'}).catch(()=>null);if(r?.ok)return api(path,{...options,retried:true});}$('login-dialog').showModal();throw Error('소유자 로그인이 필요합니다.');}
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:(data.detail?.[0]?.msg||'요청을 처리하지 못했습니다. 입력과 연결 상태를 확인해 주세요.'));
  return data;
}
function bind(id, event, action){$(id).addEventListener(event,e=>{try{Promise.resolve(action(e)).catch(error=>toast(error.message));}catch(error){toast(error.message);}});}
function action(id, fn){bind(id,'click',fn);}
function requireProject(){if(!project)throw Error('먼저 프로젝트를 만들거나 선택해 주세요.');return project;}
function clip(){return project?.state.clips[selected];}
function asset(){return project?.assets.find(a=>a.id===activeAsset);}
// 기본 줄 구간의 편집본 위 길이(원본 구간 ÷ 구간 속도). 슬로우 구간은 길어진다.
function clipSpeed(c){return c?.speed||1;}
function clipLen(c){return (c.end-c.start)/clipSpeed(c);}
function editedLength(state=project?.state){return (state?.clips||[]).reduce((n,c)=>n+clipLen(c),0);}
function captionSynced(){return project?.state.captions?.signature===project?.signature;}
function selectedOffset(){return (project?.state.clips||[]).slice(0,selected).reduce((n,c)=>n+clipLen(c),0);}
// 컷이 바뀌며 새 영상을 불러오는 동안 player.currentTime은 0 같은 엉뚱한 값이라, 그 사이엔 가려는 시각을 쓴다(재생선이 뒤로 튀고 대사가 다시 들리던 원인).
function playerTime(){const p=$('player');if(rendered||mode!=='edited')return p.currentTime;const c=clip();let t=pendingSeek?pendingSeek.time:p.currentTime;if(c)t=Math.min(c.end,Math.max(c.start,t));return t;}
function transportPlaying(){const p=$('player');return !p.paused||!!pendingSeek?.play;}
function editedPosition(){if(rendered)return $('player').currentTime;return mode==='source'?$('player').currentTime:Math.max(0,selectedOffset()+(playerTime()-(clip()?.start||0))/clipSpeed(clip()));}

async function loadProjects(preferred){const list=await api('/projects');$('projects').innerHTML='<option value="">프로젝트 선택</option>'+list.map(p=>`<option value="${p.id}">${esc(p.name)}</option>`).join('');const id=preferred||list[0]?.id;if(id){$('projects').value=id;await loadProject(id);}}
async function loadProject(id){planFormProject=null;captionFindings.clear();$('player').pause();rendered=null;currentSource=null;project=await api('/projects/'+id);selected=0;activeAsset=project.assets.find(a=>a.status==='ready')?.id||project.assets[0]?.id;history=[];future=[];currentJobIds=new Map();latestAuto=null;latestExport=null;latestScript=null;scriptFormProject=null;draw();await poll();}
function remember(state){history.push(clone(state));if(history.length>40)history.shift();future=[];}
// 기본 줄 구간 길이·순서가 바뀌면 소리 전용 레이어(대사)가 붙어 있던 화면 순간을 따라 옮겨진다.
// 레이어가 시작하는 지점의 기본 줄 구간(원본 시각)을 기억했다가 바뀐 타임라인에서 같은 원본 시각 위치로 옮긴다.
// 연결(캡컷 '연결'처럼): 켜 두면 레이어(소리 전용 포함)가 밑에 깔린 기본 줄 화면에 붙어 있다.
// 기본 줄 구간을 자르거나 지우거나 앞뒤를 잘라 내면, 그 화면 위의 레이어 부분도 같이 잘리고·지워지고·당겨진다.
// 이번 편집에서 사용자가 직접 옮기거나 길이를 바꾼 레이어는 건드리지 않는다. 끄면 레이어는 시간 위치 그대로.
window.linkOn=()=>localStorage.getItem('studio-link')!=='0';
function followClips(old,next){
  const fresh=new Set(next._fresh||[]);delete next._fresh;   // 레이어에서 올린 구간처럼 '새 화면'인 구간: 다른 구간의 소리를 복사해 오지 않는다
  if(!window.linkOn())return 0;
  const f=next.fps||30,F=v=>Math.round(v*1e5)/1e5,EP=1e-6;   // 위치는 프레임으로 반올림하지 않는다(배속 조각 끝이 프레임 사이에 있어도 붙은 채로, 안 바뀐 레이어가 0.007초씩 밀리지 않게)
  const list=st=>{const out=[];let o=0;for(const c of st.clips||[]){const len=clipLen(c);out.push({c,o,len});o+=len;}return {out,total:o};};
  const A=list(old),B=list(next),oldIds=new Set((old.clips||[]).map(c=>c.id));
  const same=(a,b)=>a&&b&&a.at===b.at&&a.track===b.track&&a.start===b.start&&a.end===b.end&&(a.speed||1)===(b.speed||1);
  // 새로 생긴 구간(자르기·복제·붙여넣기)은 예전 구간 하나에서 나온 것으로 본다. 같은 원본을 여러 번 쓴 편집에서
  // 다른 구간의 소리까지 끌려와 겹치지 않게, 새 줄에서 가장 가까이 있는 같은 원본의 예전 구간을 출처로 정한다.
  const origin=new Map();
  B.out.forEach((n,j)=>{if(oldIds.has(n.c.id)||fresh.has(n.c.id))return;let best=null,bd=Infinity;
    B.out.forEach((m,i)=>{if(!oldIds.has(m.c.id)||m.c.asset_id!==n.c.asset_id)return;const k=A.out.find(v=>v.c.id===m.c.id);if(!k)return;
      if(Math.min(k.c.end,n.c.end)-Math.max(k.c.start,n.c.start)<=-EP)return;const d=Math.abs(i-j)+(i<j?0:.5);if(d<bd){bd=d;best=m.c.id;}});
    if(best)origin.set(n.c.id,best);});
  // 예전 구간 k의 원본 [s0,s1) → 새 기본 줄에서 그 원본이 놓인 편집 시간 조각들
  function place(k,s0,s1){const res=[];
    for(const n of B.out){if(n.c.asset_id!==k.c.asset_id)continue;if(n.c.id!==k.c.id&&(oldIds.has(n.c.id)||origin.get(n.c.id)!==k.c.id))continue;
      const a=Math.max(s0,n.c.start),b=Math.min(s1,n.c.end);if(b-a<EP)continue;
      res.push({src0:a,src1:b,x:n.o+(a-n.c.start)/clipSpeed(n.c)});}
    return res;}
  let changed=0;const out=[];
  for(const l of next.layers||[]){const p=(old.layers||[]).find(x=>x.id===l.id);
    if(!p||!same(p,l)){out.push(l);continue;}
    const ls=l.speed||1,len=(l.end-l.start)/ls,pieces=[];
    let x=l.at;const end=l.at+len;
    // 밑의 화면 속도만 바뀐 경우: 대사를 자르지 않고 시작 지점만 따라 통째로 옮긴다
    const under=A.out.filter(v=>v.o<end-EP&&v.o+v.len>l.at+EP),sped=under.some(v=>{const n=B.out.find(w=>w.c.id===v.c.id);return n&&clipSpeed(n.c)!==clipSpeed(v.c);});
    if(sped){const k=under[0];if(!k){out.push(l);continue;}const q=place(k,k.c.start+(Math.max(l.at,k.o)-k.o)*clipSpeed(k.c),k.c.end)[0];
      if(!q){out.push(l);continue;}const v=F(Math.max(0,q.x-Math.max(0,k.o-l.at)));if(Math.abs(v-l.at)>EP){l.at=v;changed++;}out.push(l);continue;}
    while(x<end-EP){
      const k=A.out.find(v=>x>=v.o-EP&&x<v.o+v.len-EP);
      if(!k){pieces.push({x:x+(B.total-A.total),u0:l.start+(x-l.at)*ls,u1:l.end});break;}   // 기본 줄 끝 뒤: 길이 변화만큼 이동
      const segEnd=Math.min(end,k.o+k.len),cs=clipSpeed(k.c);
      const s0=k.c.start+(x-k.o)*cs,s1=k.c.start+(segEnd-k.o)*cs;
      for(const q of place(k,s0,s1)){const dx=(q.src0-s0)/cs;            // 이 화면 조각 안에서 레이어가 시작하는 지점
        const segLen=(q.src1-q.src0)/cs;
        if(segLen<EP)continue;const u0=l.start+(x+dx-l.at)*ls;pieces.push({x:q.x,u0,u1:u0+segLen*ls});}
      x=segEnd;}
    // 편집 시간·원본 시간이 이어지는 조각은 하나로
    pieces.sort((a,b)=>a.x-b.x);const merged=[];
    for(const q of pieces){const m=merged[merged.length-1];if(m&&Math.abs(m.x+(m.u1-m.u0)/ls-q.x)<2e-3&&Math.abs(m.u1-q.u0)<2e-3)m.u1=q.u1;else merged.push({...q});}
    const keep=merged.map(q=>({x:F(Math.max(0,q.x)),u0:F(q.u0),u1:F(q.u1)})).filter(q=>q.u1-q.u0>=1/f-EP);
    const unchanged=keep.length===1&&Math.abs(keep[0].x-l.at)<1e-4&&Math.abs(keep[0].u0-l.start)<1e-4&&Math.abs(keep[0].u1-l.end)<1e-4;
    if(unchanged){out.push(l);continue;}
    changed++;keep.forEach((q,i)=>out.push({...clone(l),id:i?uuid():l.id,at:q.x,start:q.u0,end:q.u1}));}
  // 원래 바로 이어 붙어 있던 같은 줄 조각(한 문장)이 서로 겹치게 되면 뒤 조각을 앞 조각 끝으로 민다
  const ol=(old.layers||[]),lenOf=l=>(l.end-l.start)/(l.speed||1);
  for(const a of ol)for(const b of ol){if(a===b||a.track!==b.track||Math.abs(a.at+lenOf(a)-b.at)>1.5/f)continue;
    const na=out.find(x=>x.id===a.id),nb=out.find(x=>x.id===b.id);if(!na||!nb||na.track!==nb.track)continue;
    const e=F(na.at+lenOf(na));if(nb.at<e-1e-4&&nb.at>=na.at){nb.at=e;changed++;}}
  // 마지막 안전장치: 이번에 따라 움직인 레이어가 같은 줄의 다른 레이어와 겹치면 빈 줄로 옮긴다(캡컷처럼 겹친 소리는 다른 줄로)
  const keptIds=new Set((next.layers||[]).filter(l=>{const p=(old.layers||[]).find(x=>x.id===l.id);return !p||!same(p,l);}).map(l=>l.id));
  const LEN=l=>(l.end-l.start)/(l.speed||1),hit=(a,b)=>a!==b&&a.track===b.track&&a.at<b.at+LEN(b)-0.6/f&&b.at<a.at+LEN(a)-0.6/f;   // 한 프레임보다 작은 맞닿음은 겹침으로 보지 않는다(이어진 소리가 다른 줄로 튀지 않게)
  let stuck=0;const order=out.slice().sort((a,b)=>(keptIds.has(b.id)?1:0)-(keptIds.has(a.id)?1:0)||a.at-b.at),placed=[];
  for(const l of order){if(placed.some(x=>hit(x,l))){const MAXT=5;let k0=null;for(let d=1;d<=MAXT*2&&k0===null;d++){const k=l.track+(d%2?Math.ceil(d/2):-Math.ceil(d/2));if(k<1||k>MAXT)continue;if(!placed.some(x=>hit(x,{...l,track:k})))k0=k;}
      if(k0!==null){l.track=k0;changed++;}else stuck++;}placed.push(l);}
  const OL=old.layers||[];let before=0;for(const a of OL)for(const b of OL)if(a.id<b.id&&hit(a,b))before++;   // 원래부터 겹쳐 있던 것은 알리지 않는다
  if(stuck>before)setTimeout(()=>toast(`다섯 줄이 모두 차서 소리 ${stuck-before}개가 겹쳐 있어요. 겹친 곳을 정리해 주세요.`),300);
  next.layers=out;return changed;}
function mutate(fn, track=true, follow=true){
  saving++;
  const task=saveQueue.catch(()=>{}).then(async()=>{
    requireProject();const old=clone(project.state), next=clone(project.state);fn(next);if(follow)followClips(old,next);
    $('save-status').textContent='저장 중…';
    try{const result=await api('/projects/'+project.id,{method:'PUT',body:JSON.stringify({revision:project.revision,state:next,name:$('project-name').value.trim()||project.name})});if(track)remember(old);project=result;rendered=null;draw();}
    catch(error){localStorage.setItem('studio-recovery-'+project.id,JSON.stringify(next));if(error.message.includes('변경되었')){project=await api('/projects/'+project.id);draw();}throw error;}
  });
  saveQueue=task.finally(()=>{saving--;});return saveQueue;
}
function draw(){
  if(!project)return;
  {const st=$('import-status'),pend=project.state.pending_import,err=project.state.import_error;
   if(st){st.classList.toggle('hidden',!pend&&!err);st.textContent=pend?'편집 목록 적용 대기 중 · 원본 검사가 끝나면 컷·레이어가 채워져요.':err?'편집 목록 적용 실패: '+err:'';}}
  selected=Math.max(0,Math.min(selected,project.state.clips.length-1));
  if(!project.assets.some(a=>a.id===activeAsset))activeAsset=project.assets[0]?.id;
  $('project-name').value=project.name;$('workspace-name').textContent=project.name;
  $('save-status').textContent=`✓ 저장됨 · 편집 버전 ${project.revision}`;$('asset-count').textContent=project.assets.length+'개';if($('media-count'))$('media-count').textContent=project.assets.length+'개';$('loaded-count').textContent=project.assets.length?`불러온 원본 ${project.assets.length}개 · 더 놓으면 추가돼요`:'파일당 10GB · 최대 2시간';
  $('assets').innerHTML=project.assets.map(a=>`<div class="asset ${a.id===activeAsset?'active':''}" data-asset="${a.id}">${a.status==='ready'?`<img src="/api/assets/${a.id}/thumbnail" alt="">`:'<span>◷</span>'}<div><b title="${esc(a.name)}">${esc(a.name)}</b><small>${bytes(a.size)} · ${a.status==='ready'?clock(a.metadata.duration):({'uploading':'업로드 대기','checking':'영상 검사 중','invalid':'파일 검사 실패'}[a.status]||a.status)}</small></div>${['uploading','invalid'].includes(a.status)?`<button data-discard="${a.id}" class="danger">정리</button>`:`<span class="asset-actions"><button data-rename-asset="${a.id}" class="ghost" title="이름 수정" aria-label="이름 수정">✎</button><button data-delete-asset="${a.id}" class="danger" title="이 영상 삭제" aria-label="이 영상 삭제">✕</button></span>`}</div>`).join('')||'<div class="empty-small">＋ 영상 추가를 누르거나 영상·폴더를 여기로 끌어다 놓으세요.</div>';
  $('analysis-asset').innerHTML=project.assets.filter(a=>a.status==='ready').map(a=>`<option value="${a.id}">${esc(a.name)}</option>`).join('');$('analysis-asset').value=activeAsset||'';
  $('vocabulary').value=project.state.vocabulary||'';$('reference-script').value=project.state.reference_script||'';$('fps').value=project.state.fps||30;$('quality').value=project.state.quality||'standard';
  const length=editedLength();$('total-time').textContent=clock(length);const osp=outSpeed();$('export-duration').textContent=clock(length/osp)+(osp!==1?` (${osp}배속)`:'');if($('out-speed')){const v=String(osp);if(![...$('out-speed').options].some(o=>o.value===v))$('out-speed').add(new Option(v+'배',v));$('out-speed').value=v;}$('timeline-end').textContent=clock(length);$('timeline-mid').textContent=clock(length/2);$('clip-count').textContent=`${project.state.clips.length}개 구간`;
  $('timeline-track').innerHTML=project.state.clips.map((c,i)=>`<button class="timeline-clip ${i===selected&&!(typeof focusLayer!=='undefined'&&focusLayer&&selectedLayer)?'active':''} ${typeof editMulti!=='undefined'&&editMulti.has(i)?'multi':''}" draggable="false" data-clip="${i}"  title="${esc(c.label)} · ${clock(c.start)}–${clock(c.end)}"><i class="trim trim-l" data-trim="l"></i><span class="clip-head"><b class="clip-no">${i+1}</b><span class="clip-name">${c.mute?'🔇 ':''}${esc(c.label||'유지 구간')}</span> <small>${clipLen(c).toFixed(1)}초${clipSpeed(c)!==1?' · '+(+clipSpeed(c).toFixed(2))+'×':''}</small></span><i class="trim trim-r" data-trim="r"></i></button>`).join('')||'<span class="muted">유지 구간을 추가하면 편집 타임라인이 생겨요.</span>';
  $('undo').disabled=!history.length;$('redo').disabled=!future.length;drawClip();drawAnalysis();drawCaptions();drawPlanning();waveform();
  drawQuick();drawScript();if(typeof drawGuided==='function')drawGuided();if(typeof drawStoryboard==='function')drawStoryboard();
  if(!currentSource && clip())selectClip(selected,false);
}
function drawClip(){const c=clip();$('clip-editor').classList.toggle('hidden',!c);if(!c)return;$('clip-label').value=c.label||'';$('clip-start').value=seconds(c.start);$('clip-end').value=seconds(c.end);$('protect-start').value=seconds(c.start);$('protect-end').value=seconds(c.end);const frame=c.frame||{};$('frame-mode').value=frame.mode||'fit';$('frame-x').value=frame.x??.5;$('frame-y').value=frame.y??.5;$('frame-zoom').value=frame.zoom??1;$('zoom-value').textContent=(frame.zoom||1)+'×';applyFrame();}
function candidates(){const a=asset();if(a?.analysis.silence){return a.analysis.silence.gaps.map(([a,b])=>({start:a+(a>.001?+$('post-roll').value:0),end:b-(b<asset().metadata.duration-.001?+$('pre-roll').value:0),length:b-a})).filter(g=>g.length>=+$('min-gap').value&&g.end>g.start);}if(!a?.analysis.speech)return[];const minimum=+$('min-gap').value,before=+$('pre-roll').value,after=+$('post-roll').value;let cursor=0;const result=[];for(const [start,end]of [...a.analysis.speech,[a.metadata.duration,a.metadata.duration]]){if(start-cursor>=minimum){const x=Math.max(0,cursor+(cursor?after:0)),y=Math.max(0,start-(start<a.metadata.duration?before:0));if(y>x)result.push({start:x,end:y});}cursor=Math.max(cursor,end);}return result;}
function drawAnalysis(){const a=asset();const gaps=candidates();$('candidate-count').textContent=gaps.length;$('candidates').innerHTML=gaps.map((g,i)=>`<div class="candidate"><input type="checkbox" data-gap="${i}" aria-label="공백 후보 ${i+1} 선택" checked><span>${clock(g.start)} → ${clock(g.end)}<small>${seconds(g.end-g.start)}초 · ${cutState(g,a?.id)}</small></span><button data-context="${i}">앞뒤 재생</button><button data-restore-gap="${i}">복원</button></div>`).join('')||'<p class="muted">분석 전이거나 현재 설정에 맞는 공백 후보가 없어요.</p>';
  $('protections').innerHTML=(project.state.protections||[]).map((p,i)=>`<div class="protection">🛡 ${esc(project.assets.find(a=>a.id===p.asset_id)?.name||'원본')} ${clock(p.start)}–${clock(p.end)}<button class="ghost" data-unprotect="${i}">해제</button></div>`).join('');
  $('products').innerHTML=(a?.analysis.products||[]).map((p,i)=>`<div class="product"><b>${esc(p.name)}</b> <small>확인 필요</small><p>${esc(p.text)}</p><small>${clock(p.start)}–${clock(p.end)}</small><div class="button-row"><button data-product="${i}" class="ghost">재생</button><button data-product-add="${i}" class="secondary">유지 구간으로 추가</button></div></div>`).join('')||'<p class="muted">음성 인식 후 제품 전환 후보가 표시돼요.</p>';
  $('transcript').innerHTML=(a?.analysis.words||[]).map(w=>`<button class="transcript-word ${w.review?'review':''}" data-word="${w.start}" title="${clock(w.start)}${w.review?' · 확인 필요':''}">${esc(w.text)}</button>`).join('')||'<p class="muted">음성 인식 결과가 아직 없어요.</p>';
  if(a?.metadata){const m=a.metadata;$('media-info').innerHTML=`원본 ${m.width||'—'} × ${m.height||'—'}<br>회전 ${m.rotation||0}° · ${esc(m.fps||'—')} fps<br>영상 ${esc(m.codec||'—')} · 오디오 ${esc(m.sample_rate||'없음')} Hz<br>${esc(m.transfer||'—')} / ${esc(m.primaries||'—')}<br>${esc(m.hdr_warning||'')}`;}
}
function cutState(g,assetId){const preserved=project.state.protections.some(p=>p.asset_id===assetId&&p.start<g.end&&p.end>g.start);const remains=project.state.clips.some(c=>c.asset_id===assetId&&c.start<g.end&&c.end>g.start);return preserved?'보존 구간 포함':remains?'검토 대기':'컷 적용됨';}
function suggestionButtons(result, attribute){return (result?.suggestions||[]).map((x,i)=>`<button ${attribute}="${i}" class="secondary" title="${esc(x.reason)}">${esc(x.before)} → ${esc(x.after)}</button>`).join('');}
function applySuggestion(text,suggestion){const letters=Array.from(text);if(letters.slice(suggestion.start,suggestion.end).join('')!==suggestion.before)throw Error('문구가 바뀌었어요. 다시 검토해 주세요.');return letters.slice(0,suggestion.start).join('')+suggestion.after+letters.slice(suggestion.end).join('');}
async function downloadSavedFile(url,filename){
  const response=await fetch(url);if(!response.ok){const result=await response.json().catch(()=>({}));throw Error(result.detail||'다운로드를 준비하지 못했어요.');}
  const objectURL=URL.createObjectURL(await response.blob()),anchor=document.createElement('a');anchor.href=objectURL;anchor.download=filename;anchor.click();setTimeout(()=>URL.revokeObjectURL(objectURL),1000);
}
function drawCaptions(){
  const caption=project.state.captions||{},items=caption.items||[],pending=items.filter(c=>c.text.trim()&&!c.reviewed).length;
  $('corrections').value=project.state.corrections||'';
  $('caption-status').textContent=captionSynced()?`✓ 타임라인 동기화 · ${items.length}개 자막 · 미검수 ${pending}개`:(items.length?'컷이 바뀌었어요. 자막을 다시 생성하고 문구와 시간을 확인해 주세요.':'음성 인식 후 생성하거나 직접 자막을 추가할 수 있어요.');
  $('caption-list').innerHTML=items.map((c,i)=>{const finding=captionFindings.get(c.id);return `<div class="caption-card ${c.reviewed?'approved':''}"><small>${c.reviewed?'✓ 검수 완료':'검수 대기'} · 자막 ${i+1}</small>${c.source_text?`<details><summary>인식 원문 · 참고 신뢰값 ${Number(c.confidence||0).toFixed(2)}</summary><p>${esc(c.source_text)}</p></details>`:'<p class="muted">직접 입력한 자막 · 실제 음성과 대조해 주세요.</p>'}<textarea data-caption-text="${i}" aria-label="자막 ${i+1} 문구">${esc(c.text)}</textarea>${(c.review_reasons||[]).map(x=>`<p class="review-note">${esc(x)}</p>`).join('')}<div class="fields"><label>편집본 시작(초)<input type="number" step="0.001" min="0" data-caption-start="${i}" value="${c.start}"></label><label>편집본 종료(초)<input type="number" step="0.001" min="0" data-caption-end="${i}" value="${c.end}"></label></div><div class="button-row"><button data-caption-play="${i}" class="ghost">앞뒤 재생</button>${c.source_asset_id?`<button data-caption-source="${i}" class="ghost">원음 대조</button>`:''}<button data-caption-inspect="${i}" class="secondary">문구 검토</button><button data-caption-approve="${i}" class="small-primary">검수 완료</button></div>${finding?`<div class="review-findings">${finding.reasons.map(x=>`<p>${esc(x)}</p>`).join('')}<div class="button-row">${suggestionButtons(finding,'data-caption-suggestion')}</div><p class="muted">${finding.suggestions.length?'제안을 선택하면 해당 표기만 바꾸고 재검수 상태로 전환해요.':'등록 사전·맞춤법 규칙에서 수정 제안을 찾지 못했어요. 원음과 사실은 직접 확인해 주세요.'}</p></div>`:''}<div class="button-row"><button data-caption-split="${i}" class="ghost">나누기</button><button data-caption-merge="${i}" class="ghost">다음과 합치기</button><button data-caption-delete="${i}" class="danger">자막만 삭제</button></div></div>`;}).join('');
  $('caption-archive').innerHTML=(caption.archived_edits||[]).map(c=>`<div class="caption-card"><small>${esc(c.archive_reason)}</small><textarea readonly aria-label="이전 수정 문구">${esc(c.text)}</textarea><p class="muted">편집본 ${clock(c.start)}–${clock(c.end)} · 자동 대응하지 못해 보관했어요. 필요한 문구를 새 자막에 복사해 주세요.</p></div>`).join('')||'<p class="muted">보관된 이전 수정 자막이 없어요.</p>';
}

function applyFrame(){const frame=clip()?.frame||{};const player=$('player');player.style.transform='none';$('background-video').style.display='none';if(rendered){player.style.objectFit='contain';return;}player.style.objectFit=frame.mode==='fill'?'cover':'contain';player.style.objectPosition=`${(frame.x??.5)*100}% ${(frame.y??.5)*100}%`;const turn=frame.flip?' scaleX(-1)':'';if(frame.mode==='fill')player.style.transform=`scale(${frame.zoom||1})${turn}`;else if(turn)player.style.transform=turn.trim();const bg=$('background-video');bg.style.transform=turn?'scale(-1.15,1.15)':'';if(frame.mode==='blur'){bg.style.display='block';if(currentSource&&bg.dataset.src!==currentSource){bg.dataset.src=currentSource;bg.src=currentSource;}if(!player.paused){bg.currentTime=player.currentTime;bg.play().catch(()=>{});}}else bg.pause();}
function waveform(){const canvas=$('waveform'),ctx=canvas.getContext('2d');canvas.width=canvas.clientWidth*devicePixelRatio;canvas.height=44*devicePixelRatio;ctx.clearRect(0,0,canvas.width,canvas.height);const peaks=asset()?.analysis.peaks||[];ctx.fillStyle='#a3a3a3';const count=Math.floor(canvas.width/4);for(let i=0;i<count;i++){let peak=0;const a=Math.floor(i/count*peaks.length),b=Math.max(a+1,Math.floor((i+1)/count*peaks.length));for(let j=a;j<b;j++)peak=Math.max(peak,peaks[j]||0);const h=peak*canvas.height*.9;ctx.fillRect(i*4,(canvas.height-h)/2,2,Math.max(1,h));}}

// 재생용 가벼운 사본(540p, 촘촘한 키프레임)이 준비되면 편집 화면 재생은 사본으로 한다. 원본 4K는 컷마다 탐색이 느려 멈춘다.
const previewReady=new Set(),previewFailed=new Set();let previewChecking=false;
function playUrl(url){const m=/^\/api\/assets\/([^/?]+)\/video$/.exec(url);return m&&previewReady.has(m[1])?'/api/assets/'+m[1]+'/preview.mp4':url;}
async function checkPreviews(){if(previewChecking||!project)return;previewChecking=true;try{for(const a of project.assets||[]){if(a.status!=='ready'||a.metadata?.has_video===false||previewReady.has(a.id)||previewFailed.has(a.id))continue;const r=await api('/assets/'+a.id+'/preview-status').catch(()=>null);if(!r)continue;if(r.ready){previewReady.add(a.id);const p=$('player'),orig='/api/assets/'+a.id+'/video';if(currentSource===orig&&p.paused){const seek=pendingSeek,t=seek?seek.time:p.currentTime;currentSource=null;setSource(orig,t,!!seek?.play);}}else if(!r.available)previewFailed.add(a.id);}}finally{previewChecking=false;}}
setInterval(checkPreviews,3000);
// 사본이 깨져 풀리지 않으면 이번에는 원본으로 이어서 재생하고, 서버에는 사본을 다시 만들게 한다(새로 고치면 새 사본을 쓴다).
function dropPreview(url){const m=/\/api\/assets\/([^/?]+)\/preview\.mp4$/.exec(url||'');if(!m)return null;if(!previewFailed.has(m[1])){previewReady.delete(m[1]);previewFailed.add(m[1]);api('/assets/'+m[1]+'/preview-rebuild',{method:'POST'}).catch(()=>{});}return '/api/assets/'+m[1]+'/video';}
function setSource(url,time=0,play=false){url=playUrl(url);const player=$('player');contextEnd=null;$('video-empty').classList.add('hidden');$('video-warning').classList.add('hidden');pendingSeek={time,play};if(currentSource!==url){player.pause();currentSource=url;player.src=url;}else if(player.readyState>=1){if(!(play&&!player.paused&&Math.abs(player.currentTime-time)<.06))player.currentTime=time;pendingSeek=null;if(play)player.play().catch(()=>{});}applyFrame();}
bind('player','loadedmetadata',()=>{if(pendingSeek){const{time,play}=pendingSeek;pendingSeek=null;$('player').currentTime=time;if(play)$('player').play().catch(()=>{});}});
function selectClip(index,play=false){if(!project.state.clips[index])return;const prevAsset=activeAsset;selected=index;activeAsset=clip().asset_id;scenePreviewEnd=null;rendered=null;mode='edited';$('edited-view').classList.add('active');$('source-view').classList.remove('active');$('preview-label').textContent='원본 기반 구간 미리보기 · HDR 색은 렌더로 확인';setSource('/api/assets/'+activeAsset+'/video',clip().start,play);drawClip();if(!play||prevAsset!==activeAsset){drawAnalysis();waveform();}document.querySelectorAll('[data-clip]').forEach(b=>b.classList.toggle('active',+b.dataset.clip===index));}
function seekEdited(time,play=false){if(rendered){$('player').currentTime=time;if(play)$('player').play();return;}let offset=0;for(let i=0;i<project.state.clips.length;i++){const c=project.state.clips[i],length=clipLen(c);if(time<offset+length||i===project.state.clips.length-1){selectClip(i,false);setSource('/api/assets/'+c.asset_id+'/video',c.start+Math.min(length,Math.max(0,time-offset))*clipSpeed(c),play);break;}offset+=length;}}
function seekSource(time,end=null){if(!asset()||asset().status!=='ready')return;rendered=null;mode='source';$('source-view').classList.add('active');$('edited-view').classList.remove('active');setSource('/api/assets/'+activeAsset+'/video',time,true);contextEnd=end;$('preview-label').textContent='원본 시간 기준 미리보기';}
function clipBoundary(ended=false){const player=$('player');if(rendered||mode!=='edited'||!clip()||player.seeking||pendingSeek)return;if(ended||player.currentTime>=clip().end-.02){if((ended||!player.paused)&&selected<project.state.clips.length-1)selectClip(selected+1,true);else player.pause();}}
bind('player','ended',()=>clipBoundary(true));
bind('player','timeupdate',()=>{const player=$('player');if(contextEnd!==null&&player.currentTime>=contextEnd){player.pause();contextEnd=null;}clipBoundary();const t=editedPosition();$('playhead').textContent=clock(t,true);$('scrub').max=rendered?player.duration||1:(mode==='source'?asset()?.metadata.duration||1:editedLength()||1);$('scrub').value=t;const cap=captionSynced()?project.state.captions.items.find(c=>c.start<=t&&c.end>t):null;$('caption-overlay').textContent=$('show-captions').checked&&mode==='edited'?cap?.text||'':'';if(!$('background-video').paused&&Math.abs($('background-video').currentTime-player.currentTime)>.25)$('background-video').currentTime=player.currentTime;});
bind('player','play',()=>{$('play').textContent='Ⅱ';const bg=$('background-video');if(bg.style.display!=='block')return;bg.currentTime=$('player').currentTime;bg.play().catch(()=>{});});bind('player','pause',()=>{if(pendingSeek?.play)return;$('play').textContent='▶';$('background-video').pause();});bind('player','error',()=>{const p=$('player'),code=p.error?.code,seek=pendingSeek,t=seek?seek.time:p.currentTime,play=seek?!!seek.play:!p.paused;
 const orig=code===3||code===4?dropPreview(currentSource):null;if(orig){currentSource=null;setSource(orig,t,play);return;}
 $('video-warning').classList.remove('hidden');$('video-warning').textContent=code===2?'영상을 불러오다 끊겼어요. 프로그램이 켜져 있는지 확인하고 새로 고쳐 주세요.':'이 브라우저에서 원본을 재생하지 못했어요. 원본 파일이 제자리에 있는지 확인해 주세요. 렌더 미리보기를 만들면 H.264로 확인할 수 있어요.';});
action('play',()=>{if(!$('player').src)throw Error('원본을 먼저 올려주세요.');if(pendingSeek?.play){pendingSeek.play=false;return;}$('player').paused?$('player').play():$('player').pause();});bind('scrub','input',()=>mode==='source'?$('player').currentTime=+$('scrub').value:seekEdited(+$('scrub').value));action('edited-view',()=>selectClip(selected));action('source-view',()=>seekSource(clip()?.start||0));
document.querySelectorAll('[data-tab]').forEach(button=>button.addEventListener('click',()=>{document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b===button));document.querySelectorAll('.tab-content').forEach(p=>p.classList.toggle('hidden',p.id!=='tab-'+button.dataset.tab));}));
action('import-timeline',()=>$('import-file').click());
bind('import-file','change',async()=>{const f=$('import-file').files[0];$('import-file').value='';if(!f)return;
  try{let body;try{body=JSON.parse(await f.text());}catch{throw Error('JSON 파일을 읽지 못했어요.');}
    const p=await api('/projects/import-timeline',{method:'POST',body:JSON.stringify(body)});await loadProjects(p.id);
    toast('편집 목록을 불러왔어요. 원본 검사가 끝나면 타임라인이 채워져요.');}catch(error){toast(error.message);}});
action('new-project',async()=>{const name=prompt('프로젝트 이름','오늘의 신상 리뷰');if(!name?.trim())return;const p=await api('/projects',{method:'POST',body:JSON.stringify({name:name.trim()})});await loadProjects(p.id);});bind('projects','change',()=>loadProject($('projects').value));action('rename',()=>{requireProject();return mutate(s=>{}).then(()=>toast('프로젝트 이름을 저장했어요.'));});
action('delete-project',async()=>{requireProject();if(!confirm(`'${project.name}' 프로젝트를 삭제할까요?\n올린 영상 ${project.assets.length}개와 편집 내용, 만든 출력 파일이 모두 지워지고 되돌릴 수 없어요.`))return;
 await api('/projects/'+project.id,{method:'DELETE'});project=null;activeAsset=null;await loadProjects();if(!$('projects').value){location.reload();}toast('프로젝트를 삭제했어요.');});
bind('assets','click',async e=>{
 const rename=e.target.closest('[data-rename-asset]');
 if(rename){const a=project.assets.find(x=>x.id===rename.dataset.renameAsset);const name=prompt('영상 이름',a?.name||'');if(!name?.trim()||name.trim()===a.name)return;project=await api(`/projects/${project.id}/assets/${a.id}`,{method:'PATCH',body:JSON.stringify({name:name.trim()})});draw();return;}
 const del=e.target.closest('[data-delete-asset]');
 if(del){const a=project.assets.find(x=>x.id===del.dataset.deleteAsset);const used=project.state.clips.filter(c=>[c.asset_id,c.visual_asset_id].includes(a.id)).length;
  if(!confirm(`'${a.name}' 영상을 삭제할까요?${used?`\n이 영상을 쓰는 편집 구간 ${used}개와 자막도 함께 지워지고, 되돌릴 수 없어요.`:'\n되돌릴 수 없어요.'}`))return;
  await api(`/projects/${project.id}/assets/${a.id}`,{method:'DELETE'});project=await api('/projects/'+project.id);draw();toast('영상을 삭제했어요.');return;}
 const discard=e.target.closest('[data-discard]');if(discard){await api('/uploads/'+discard.dataset.discard,{method:'DELETE'});project=await api('/projects/'+project.id);draw();return;}const node=e.target.closest('[data-asset]');if(node){activeAsset=node.dataset.asset;const i=project.state.clips.findIndex(c=>c.asset_id===activeAsset);if(i>=0)selectClip(i);drawAnalysis();waveform();}});
bind('analysis-asset','change',()=>{activeAsset=$('analysis-asset').value;drawAnalysis();waveform();});
async function analyze(transcribe){requireProject();if(!activeAsset)throw Error('분석할 원본을 선택해 주세요.');const vocabulary=$('vocabulary').value,reference=$('reference-script').value;await mutate(s=>{s.vocabulary=vocabulary;s.reference_script=reference;});const result=await api('/projects/'+project.id+'/analyze',{method:'POST',body:JSON.stringify({asset_id:activeAsset,transcribe,vocabulary,names:vocabulary.split(/[,，\n]/).map(x=>x.trim()).filter(Boolean)})});toast('분석 작업을 시작했어요. 컷 설정에서 결과를 확인해 주세요.');await poll();}
action('analyze',()=>analyze(true));action('vad',()=>analyze(false));
bind('preset','change',()=>{const p={default:[.6,.12,.2],conservative:[.9,.18,.3],fast:[.4,.1,.15]}[$('preset').value];[$('min-gap').value,$('pre-roll').value,$('post-roll').value]=p;drawAnalysis();});['min-gap','pre-roll','post-roll'].forEach(id=>bind(id,'change',drawAnalysis));
bind('candidates','click',async e=>{const b=e.target.closest('[data-context]');if(b){const c=candidates()[+b.dataset.context];seekSource(Math.max(0,c.start-1),Math.min(asset().metadata.duration,c.end+1));}const restore=e.target.closest('[data-restore-gap]');if(restore){const candidate=candidates()[+restore.dataset.restoreGap];await saveQueue;const old=clone(project.state);project=await api('/projects/'+project.id+'/cuts',{method:'POST',body:JSON.stringify({revision:project.revision,asset_id:activeAsset,candidates:[candidate],restore:true})});remember(old);currentSource=null;draw();toast('해당 공백 구간을 복원했어요. 타임라인 순서를 확인해 주세요.');}});
action('apply-candidates',async()=>{const chosen=[...document.querySelectorAll('[data-gap]:checked')].map(e=>candidates()[+e.dataset.gap]);if(!chosen.length)throw Error('적용할 공백 후보를 선택해 주세요.');await saveQueue;const old=clone(project.state);project=await api('/projects/'+project.id+'/cuts',{method:'POST',body:JSON.stringify({revision:project.revision,asset_id:activeAsset,candidates:chosen})});remember(old);rendered=null;currentSource=null;draw();toast('선택한 공백을 제외했어요. 보존 구간은 그대로예요.');});
action('protect',()=>{const p={id:uuid(),asset_id:activeAsset,start:+$('protect-start').value,end:+$('protect-end').value};return mutate(s=>s.protections.push(p));});bind('protections','click',e=>{const b=e.target.closest('[data-unprotect]');if(b)return mutate(s=>s.protections.splice(+b.dataset.unprotect,1));});
bind('transcript','click',e=>{const b=e.target.closest('[data-word]');if(b)seekSource(+b.dataset.word);});action('product-refresh',()=>drawAnalysis());
bind('products','click',e=>{let b=e.target.closest('[data-product]');if(b){const p=asset().analysis.products[+b.dataset.product];seekSource(p.start,p.end);return;}b=e.target.closest('[data-product-add]');if(b){const p=asset().analysis.products[+b.dataset.productAdd],name=prompt('제품명을 확인해 주세요',p.name);if(name!==null)return mutate(s=>s.clips.push({id:uuid(),asset_id:activeAsset,start:p.start,end:p.end,label:name,frame:{mode:'fit',x:.5,y:.5,zoom:1}}));}});
bind('timeline-track','click',e=>{const b=e.target.closest('[data-clip]');if(b)selectClip(+b.dataset.clip);});
action('add-clip',()=>{const a=asset();if(!a||a.status!=='ready')throw Error('검사 완료 원본을 선택해 주세요.');return mutate(s=>s.clips.push({id:uuid(),asset_id:a.id,start:0,end:a.metadata.duration,label:a.name.replace(/\.[^.]+$/,''),frame:{mode:'fit',x:.5,y:.5,zoom:1}}));});
action('clip-save',()=>{const i=selected,label=$('clip-label').value,start=+$('clip-start').value,end=+$('clip-end').value;return mutate(s=>Object.assign(s.clips[i],{label,start,end}));});action('clip-delete',()=>{const i=selected;return mutate(s=>s.clips.splice(i,1));});
action('clip-duplicate',()=>{const i=selected;return mutate(s=>s.clips.splice(i+1,0,{...clone(s.clips[i]),id:uuid()}));});
action('clip-split',()=>{const c=clip();if(!c)throw Error('유지 구간을 선택해 주세요.');const value=prompt('원본 기준 분리할 시간(초)',seconds(mode==='edited'&&$('player').currentTime>c.start&&$('player').currentTime<c.end?$('player').currentTime:(c.start+c.end)/2));if(value===null)return;const time=+value;if(!(time>c.start&&time<c.end))throw Error('구간 안의 시간을 입력해 주세요.');const i=selected;return mutate(s=>{const old=s.clips[i];s.clips.splice(i,1,{...old,end:time},{...clone(old),id:uuid(),start:time});});});
action('clip-merge',()=>{const i=selected;return mutate(s=>{const a=s.clips[i],b=s.clips[i+1];if(!b||a.asset_id!==b.asset_id||Math.abs(a.end-b.start)>.001||clipSpeed(a)!==clipSpeed(b)||!!a.mute!==!!b.mute)throw Error('같은 원본의 연속된 구간(속도·소리 설정이 같은 것)만 합칠 수 있어요.');a.end=b.end;s.clips.splice(i+1,1);});});
for(const [id,delta]of [['clip-left',-1],['clip-right',1]])action(id,()=>{const i=selected,n=i+delta;if(n<0||n>=project.state.clips.length)return;selected=n;return mutate(s=>[s.clips[i],s.clips[n]]=[s.clips[n],s.clips[i]]);});
// 되돌리기·다시는 저장해 둔 상태를 그대로 돌려놓는다('연결' 계산을 다시 하지 않는다).
const restoreState=state=>s=>{for(const k of Object.keys(s))if(!(k in state))delete s[k];Object.assign(s,clone(state));};
action('undo',async()=>{if(!history.length)return;const state=history.pop();future.push(clone(project.state));await mutate(restoreState(state),false,false);});action('redo',async()=>{if(!future.length)return;const state=future.pop();history.push(clone(project.state));await mutate(restoreState(state),false,false);});
function frameValues(){return{mode:$('frame-mode').value,x:+$('frame-x').value,y:+$('frame-y').value,zoom:+$('frame-zoom').value,...(clip()?.frame?.flip?{flip:true}:{})};}
action('frame-save',()=>{const i=selected,frame=frameValues();return mutate(s=>{if(!s.clips[i])throw Error('유지 구간을 선택해 주세요.');s.clips[i].frame=frame;});});action('frame-all',()=>{const frame=frameValues();return mutate(s=>s.clips.forEach(c=>c.frame=clone(frame)));});bind('frame-zoom','input',()=>$('zoom-value').textContent=$('frame-zoom').value+'×');bind('show-guides','change',()=>$('guides').classList.toggle('hidden',!$('show-guides').checked));
action('generate-captions',async()=>{requireProject();await saveQueue;if(!project.state.clips.length)throw Error('먼저 유지 구간을 추가해 주세요.');
  // 편집본에서 실제로 들리는 소리(소리 조각·음소거·속도·소리 크기 반영)를 인식해 자막을 만든다.
  const r=await api('/projects/'+project.id+'/captions/recognize',{method:'POST',body:JSON.stringify({revision:project.revision,target:+$('caption-target').value||8})});
  window.__speechJob=r.job_id;$('caption-status').textContent='편집본 소리로 자막 만드는 중… (1~3분)';toast('편집본에서 들리는 말로 자막을 만들고 있어요. 1~3분 걸려요.');await poll();});
action('add-caption',()=>{if(!editedLength())throw Error('먼저 유지 구간을 추가해 주세요.');return mutate(s=>{if(s.captions.items.length&&!captionSynced())throw Error('기존 자막을 먼저 동기화해 주세요.');const last=s.captions.items.at(-1),start=last?.end||0,end=Math.min(editedLength(s),start+2);if(end<=start)throw Error('추가할 자막 시간 여유가 없어요.');s.captions.signature=project.signature;s.captions.items.push({id:uuid(),start,end,text:'자막을 입력해 주세요',edited:true,review:true});});});
bind('caption-list','change',e=>{const node=e.target;const key=node.dataset.captionText!==undefined?'text':node.dataset.captionStart!==undefined?'start':node.dataset.captionEnd!==undefined?'end':null;if(!key)return;const i=+(node.dataset.captionText??node.dataset.captionStart??node.dataset.captionEnd),value=key==='text'?node.value:+node.value;return mutate(s=>{captionFindings.delete(s.captions.items[i].id);Object.assign(s.captions.items[i],{[key]:value,edited:true,review:true,review_token:''});});});
action('save-corrections',()=>{const value=$('corrections').value;return mutate(s=>{s.corrections=value;captionFindings.clear();});});
bind('caption-list','click',async e=>{const b=e.target.closest('button');if(!b)return;let index;
if(b.dataset.captionSource!==undefined){const c=project.state.captions.items[+b.dataset.captionSource];activeAsset=c.source_asset_id;seekSource(Math.max(0,c.source_start-.6),Math.min(asset().metadata.duration,c.source_end+.6));return;}
if(b.dataset.captionInspect!==undefined){await saveQueue;const c=project.state.captions.items[+b.dataset.captionInspect];captionFindings.set(c.id,await api('/proofread',{method:'POST',body:JSON.stringify({text:c.text,corrections:project.state.corrections||''})}));drawCaptions();return;}
if(b.dataset.captionSuggestion!==undefined){index=+b.closest('.caption-card').querySelector('[data-caption-text]').dataset.captionText;const c=project.state.captions.items[index],suggestion=captionFindings.get(c.id).suggestions[+b.dataset.captionSuggestion];return mutate(s=>{const value=s.captions.items[index];value.text=applySuggestion(value.text,suggestion);value.edited=true;value.review_token='';captionFindings.delete(value.id);});}
if(b.dataset.captionApprove!==undefined){await saveQueue;const old=clone(project.state),c=project.state.captions.items[+b.dataset.captionApprove];project=await api('/projects/'+project.id+'/captions/review',{method:'POST',body:JSON.stringify({revision:project.revision,caption_ids:[c.id]})});remember(old);draw();return;}
if(b.dataset.captionPlay!==undefined){seekEdited(Math.max(0,project.state.captions.items[+b.dataset.captionPlay].start-.6),true);return;}if(b.dataset.captionDelete!==undefined)return mutate(s=>s.captions.items.splice(+b.dataset.captionDelete,1));if(b.dataset.captionSplit!==undefined){index=+b.dataset.captionSplit;const text=project.state.captions.items[index].text;const value=prompt('두 자막 사이에 | 를 넣어 나눠 주세요',text);if(value===null)return;const parts=value.split('|');if(parts.length!==2||parts.some(p=>!p.trim()))throw Error('나눌 두 문구 사이에 | 하나를 넣어주세요.');return mutate(s=>{const c=s.captions.items[index],middle=(c.start+c.end)/2;s.captions.items.splice(index,1,{...c,end:middle,text:parts[0].trim(),edited:true,review:true},{...c,id:uuid(),start:middle,text:parts[1].trim(),edited:true,review:true});});}if(b.dataset.captionMerge!==undefined){index=+b.dataset.captionMerge;return mutate(s=>{const a=s.captions.items[index],next=s.captions.items[index+1];if(!next)throw Error('다음 자막이 없어요.');a.end=next.end;a.text+=' '+next.text;a.edited=true;a.review=true;s.captions.items.splice(index+1,1);});}});
// 최종 출력 속도(서버 timeline.output_speed와 같은 규칙). 0이 아닌 값이 숨어 있으면 최종 영상만 빨라지므로 항상 보이게 한다.
function outSpeed(){const v=+(project?.state.speed||1);return v>1&&v<=2?v:1;}
window.outSpeedNote=()=>{const v=outSpeed();return v!==1?` · ${v}배속`:'';};
bind('out-speed','change',async e=>{requireProject();const v=+e.target.value;await mutate(s=>{if(v===1)delete s.speed;else s.speed=v;});draw();toast(v===1?'최종 영상을 원래 속도로 만들어요.':`최종 영상을 ${v}배속으로 만들어요.`);});
async function startRender(preview,forceFull=false){requireProject();if(!project.state.clips.length)throw Error('내보낼 유지 구간이 없어요.');if(!preview)await window.prepareCaptionsForExport?.();const fps=+$('fps').value,quality=$('quality').value;if(project.state.fps!==fps||project.state.quality!==quality)await mutate(s=>{s.fps=fps;s.quality=quality;});await api('/projects/'+project.id+'/render',{method:'POST',body:JSON.stringify({revision:project.revision,mode:preview||forceFull?'full':$('export-mode').value,preview,filename:$('filename').value})});toast(preview?'렌더 미리보기를 만들고 있어요.':'원본으로 출력 작업을 시작했어요.');await poll();}
action('render-preview',()=>startRender(true));action('export',()=>startRender(false));
function drawQuick(){
  const ready=asset()?.status==='ready', busy=quickStarting||latestAuto&&['queued','running'].includes(latestAuto.status);
  $('auto-cut').disabled=!ready||Boolean(busy);$('auto-cut').textContent=busy?'무음 자동 편집 중…':'무음 자동 편집 시작';
  document.querySelector('.quick-edit').classList.toggle('busy',Boolean(busy));
  $('quick-progress').classList.toggle('hidden',!busy);$('quick-progress').firstElementChild.style.width=Math.round((latestAuto?.progress||0)*100)+'%';
  const applied=latestAuto?.result.applied, current=applied&&latestAuto.result.render_signature===project?.render_signature;
  $('quick-play').classList.toggle('hidden',!current);$('quick-export').classList.toggle('hidden',!current);$('auto-undo').classList.toggle('hidden',!applied||project?.revision!==latestAuto.result.revision);
  if(busy)$('quick-status').textContent=latestAuto?.message||'자동 편집을 시작하고 있어요. 창을 열어두고 기다려 주세요.';
  else if(latestAuto&&['failed','cancelled'].includes(latestAuto.status))$('quick-status').textContent=(applied?'컷은 적용된 상태입니다. ':'')+latestAuto.message;
  else if(current){const r=latestAuto.result;$('quick-status').textContent=`자동 편집 완료 · ${clock(r.before_seconds)} → ${clock(r.after_seconds)} · ${seconds(r.removed_seconds)}초 삭제`+(r.removed_seconds<1/project.state.fps?' · 삭제할 무음이 없거나 보존 구간으로 지정되어 원본 길이를 유지했어요.':'')+(r.notice?'\n'+r.notice:'');}
  else $('quick-status').textContent=ready?(applied?'편집 내용이 변경됐어요. 현재 편집본을 재생하거나 자동 편집을 다시 실행할 수 있어요.':'준비됐어요. 선택한 원본에서 무음을 찾아 바로 컷편집해요.'):'먼저 왼쪽에서 촬영 원본을 올려주세요. 프로젝트는 자동으로 만들어져요.';
  const downloadable=latestExport?.status==='completed'&&latestExport.result.render_signature===project?.render_signature;
  $('quick-downloads').innerHTML=downloadable?(latestExport.result.files||[]).filter(f=>['video','archive'].includes(f.type)).map(f=>`<a class="button primary" href="/api/exports/${latestExport.id}/${encodeURIComponent(f.name)}">${f.type==='video'?'편집본 MP4 다운로드':'편집본 ZIP 다운로드'} · ${bytes(f.size)}</a>`).join(''):'';
}
async function startAutoCut(){
  requireProject();await saveQueue;if(!asset()||asset().status!=='ready')throw Error('검사가 완료된 원본을 선택해 주세요.');
  quickStarting=true;drawQuick();
  try{await api('/projects/'+project.id+'/auto-cut',{method:'POST',body:JSON.stringify({revision:project.revision,asset_id:activeAsset,threshold_db:+$('silence-level').value,minimum:+$('min-gap').value,before:+$('pre-roll').value,after:+$('post-roll').value})});await poll();}
  finally{quickStarting=false;drawQuick();}
}
action('auto-cut',startAutoCut);
action('quick-play',()=>{const r=latestAuto?.result,video=r?.files?.find(f=>f.type==='video');if(video&&r.render_signature===project.render_signature){rendered=latestAuto.id;mode='edited';$('edited-view').classList.add('active');$('source-view').classList.remove('active');setSource('/api/exports/'+rendered+'/'+encodeURIComponent(video.name)+'?inline=true',0,true);$('preview-label').textContent='무음 자동 편집본 · 미리보기 화질';}else seekEdited(0,true);});
action('quick-export',()=>startRender(false,true));
action('auto-undo',async()=>{await saveQueue;const old=clone(project.state);project=await api('/projects/'+project.id+'/auto-cut/'+latestAuto.id+'/undo',{method:'POST',body:JSON.stringify({revision:project.revision})});remember(old);rendered=null;currentSource=null;draw();toast('자동 편집 전 타임라인으로 되돌렸어요.');});
async function poll(){if(!project||$('login-dialog').open)return;const id=project.id,jobs=await api('/jobs?project_id='+id);if(project.id!==id)return;const status={'queued':'대기 중','running':'처리 중','completed':'완료','failed':'실패','cancelled':'취소됨'};let refresh=false, completedAuto=null;
  latestGuided=jobs.find(j=>j.kind==='guided_edit')||null;latestScript=jobs.find(j=>j.kind==='script_edit')||null;latestAuto=jobs.find(j=>j.kind==='auto_cut')||null;latestExport=jobs.find(j=>j.kind==='render'&&!j.result.preview)||null;
  if(requestedScriptPreview){const j=jobs.find(j=>j.id===requestedScriptPreview);if(j&&['completed','failed','cancelled'].includes(j.status)){requestedScriptPreview=null;const f=j.result.files?.find(f=>f.type==='video');if(j.status==='completed'&&f&&j.result.render_signature===project.render_signature){rendered=j.id;mode='edited';setSource(`/api/exports/${j.id}/${encodeURIComponent(f.name)}?inline=true`,0,true);$('preview-label').textContent='선택한 실제 영상·원음 연결 · 미리보기';}else toast(j.message||'미리보기 생성에 실패했습니다.');}}
  if(finalDownloading){const j=jobs.find(j=>j.id===finalDownloading);if(j&&['completed','failed','cancelled'].includes(j.status)){finalDownloading=null;if(j.status==='completed'&&j.result.render_signature===project.render_signature)await saveFinalVideo(j);else toast(j.status==='completed'?'편집이 변경되어 이전 출력은 자동 다운로드하지 않습니다.':'최종 편집본 생성 실패: '+j.message,true);}}
  for(const j of jobs){if(currentJobIds.get(j.id)!==j.status&&['completed','failed','cancelled'].includes(j.status)&&['analyze','ingest','auto_cut','script_edit','guided_edit','speech_captions'].includes(j.kind)){refresh=true;if(j.kind==='speech_captions'&&j.id===window.__speechJob){window.__speechJob=null;if(j.status==='completed')completedAuto=completedAuto||{speech:true,result:j.result};toast(j.status==='completed'?(j.result.notice||'자막을 만들었어요.'):'자막 만들기 실패: '+j.message,j.status!=='completed');}if(['auto_cut','script_edit','guided_edit'].includes(j.kind)&&j.result.applied&&currentJobIds.has(j.id))completedAuto=j;}if(!saving||!['completed','failed','cancelled'].includes(j.status))currentJobIds.set(j.id,j.status);}
  $('jobs').innerHTML=jobs.map(j=>`<div class="job"><b>${{ingest:'원본 검사',analyze:'대사·음성 분석',auto_cut:'무음 자동 편집',script_edit:'대본 자동 편집',guided_edit:'지침 자동 편집',speech_captions:'자막 만들기(음성 인식)',render:j.result.preview?'렌더 미리보기':'영상 내보내기'}[j.kind]} · ${status[j.status]}</b>${j.result.revision?`<small>편집 버전 ${j.result.revision} ${j.result.revision!==project.revision?'· 현재 편집과 버전이 다릅니다':''}</small>`:''}<div class="progress"><i style="width:${Math.round(j.progress*100)}%"></i></div><small>${esc(j.result.notice||j.message)}</small><div class="button-row">${['queued','running'].includes(j.status)?`<button class="danger" data-cancel-job="${j.id}">취소</button>`:''}${['failed','cancelled'].includes(j.status)?`<button class="secondary" data-retry-job="${j.id}">다시 실행</button>`:''}${(j.result.files||[]).map(f=>f.type==='video'&&j.result.preview?`<button class="secondary" data-preview-job="${j.id}" data-file="${esc(f.name)}" data-signature="${esc(j.result.render_signature)}">편집본 재생</button>`:`<a class="button secondary" href="/api/exports/${j.id}/${encodeURIComponent(f.name)}">${esc(f.name)} · ${bytes(f.size)}</a>`).join('')}${['completed','failed','cancelled'].includes(j.status)&&j.kind==='render'?`<button class="ghost" data-clean-job="${j.id}">출력 정리</button>`:''}</div></div>`).join('')||'<p class="muted">자동 편집 진행과 다운로드가 여기에 표시돼요.</p>';
  if(refresh&&!saving){const current=await api('/projects/'+id);if(project.id!==id)return;if(completedAuto&&current.revision===completedAuto.result.revision)remember(project.state);project=current;if(completedAuto&&!completedAuto.speech){selected=0;rendered=null;currentSource=null;}draw();if(completedAuto?.status==='completed'&&completedAuto.result.render_signature===project.render_signature){$(completedAuto.kind==='guided_edit'?'guided-play':completedAuto.kind==='script_edit'?'script-play':'quick-play').click();toast(completedAuto.kind==='guided_edit'?'지침에 따라 추천 편집본을 만들었어요. 삭제한 구간과 확인 필요 항목을 확인해 주세요.':completedAuto.kind==='script_edit'?'대본 순서로 구간을 연결했어요. 찾지 못한 대사와 실제 장면을 확인해 주세요.':'무음 컷을 적용했어요. 편집본을 확인하고 고화질 MP4를 저장해 주세요.');}}
  drawQuick();drawScript();if(typeof drawGuided==='function')drawGuided();
}
async function linkLocal(paths){paths=paths.map(p=>p.trim().replace(/^"|"$/g,'')).filter(Boolean);if(!paths.length)return;if(!project){const name=(paths[0].split(/[\\/]/).pop()||'새 프로젝트').replace(/\.[^.]+$/,'').slice(0,60);const p=await api('/projects',{method:'POST',body:JSON.stringify({name})});await loadProjects(p.id);}await api('/projects/'+project.id+'/local-files',{method:'POST',body:JSON.stringify({paths})});toast(paths.length+'개 파일을 연결했어요. 영상 정보를 확인하고 있어요.');project=await api('/projects/'+project.id);draw();await poll();}
let lbPath='',lbPicked=new Set(),lbFiles=[];
const lbEsc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function lbOpen(path){const r=await api('/local-browse?path='+encodeURIComponent(path||''));lbPath=r.path;lbPicked=new Set();$('lb-path').textContent=r.path||'내 PC';$('lb-up').disabled=!r.path;$('lb-up').dataset.to=r.parent||'';
 const row=(d,icon)=>`<button class="lb-item" data-dir="${lbEsc(d.path)}">${icon}<span>${lbEsc(d.name)}</span></button>`;
 let h='';if(r.places.length)h+='<div class="lb-head">바로가기</div>'+r.places.map(d=>row(d,'⭐')).join('')+'<div class="lb-head">드라이브</div>';
 h+=r.dirs.map(d=>row(d,'📁')).join('');
 h+=r.files.map(f=>`<label class="lb-item"><input type="checkbox" data-file="${lbEsc(f.path)}"><span>🎬 ${lbEsc(f.name)}</span><small>${(f.size/1048576).toFixed(0)}MB</small></label>`).join('');
 if(r.path&&!r.dirs.length&&!r.files.length)h='<p class="muted">이 폴더에는 영상·오디오 파일이 없어요.</p>';
 if(r.files.length)h=`<button class="primary full" data-link-all="1">📁 이 폴더 영상 ${r.files.length}개 모두 연결</button>`+h;lbFiles=r.files.map(f=>f.path);
 $('lb-list').innerHTML=h;$('lb-link').disabled=true;$('lb-link').textContent='선택한 영상 연결';}
bind('local-pick','click',async()=>{$('local-browser').classList.remove('hidden');await lbOpen('');});
bind('lb-close','click',()=>$('local-browser').classList.add('hidden'));
bind('lb-up','click',()=>lbOpen($('lb-up').dataset.to));
bind('lb-list','click',async e=>{if(e.target.closest('[data-link-all]')){await linkLocal(lbFiles);$('local-browser').classList.add('hidden');return;}const d=e.target.closest('[data-dir]');if(d){await lbOpen(d.dataset.dir);}});
bind('lb-list','change',e=>{const f=e.target.dataset.file;if(!f)return;e.target.checked?lbPicked.add(f):lbPicked.delete(f);$('lb-link').disabled=!lbPicked.size;$('lb-link').textContent=lbPicked.size?`선택한 영상 ${lbPicked.size}개 연결`:'선택한 영상 연결';});
bind('lb-link','click',async()=>{await linkLocal([...lbPicked]);$('local-browser').classList.add('hidden');});
bind('local-add','click',async()=>{await linkLocal($('local-paths').value.split('\n'));$('local-paths').value='';});
bind('jobs-cleanup','click',async()=>{const r=await api('/jobs/cleanup',{method:'POST'});toast(`작업을 모두 멈추고 지난 기록 ${r.cleared}개를 정리했어요.`);await poll();});
bind('jobs','click',async e=>{const b=e.target.closest('button');if(!b)return;if(b.dataset.cancelJob)await api('/jobs/'+b.dataset.cancelJob+'/cancel',{method:'POST'});if(b.dataset.retryJob)await api('/jobs/'+b.dataset.retryJob+'/retry',{method:'POST'});if(b.dataset.cleanJob)await api('/exports/'+b.dataset.cleanJob,{method:'DELETE'});if(b.dataset.previewJob){if(b.dataset.signature!==project.render_signature)throw Error('이 미리보기는 이전 컷 버전이에요. 최신 렌더 미리보기를 만들어 주세요.');rendered=b.dataset.previewJob;mode='edited';setSource('/api/exports/'+rendered+'/'+encodeURIComponent(b.dataset.file)+'?inline=true',0,true);$('preview-label').textContent='렌더 미리보기 · 최종 출력과 같은 컷·화면·색 변환';applyFrame();}await poll();});

async function uploadFiles(files){
  if(!globalThis.crypto?.subtle)throw Error('안전한 HTTPS 연결이 필요합니다. 지원되는 최신 브라우저로 접속해 주세요.');
  if(uploadAbort)throw Error('현재 업로드가 끝난 뒤 추가해 주세요.');
  if(!project){const draft={script:$('edit-script').value,directions:$('edit-directions').value};const p=await api('/projects',{method:'POST',body:JSON.stringify({name:'오늘의 신상 리뷰'})});await loadProjects(p.id);$('edit-script').value=draft.script;$('edit-directions').value=draft.directions;}
  uploadPaused=false;uploadAbort=new AbortController();drawScript();$('upload-progress').classList.remove('hidden');
  try{for(const file of files){
    if(file.size>config.max_file_bytes)throw Error(`${file.name}: 파일당 최대 10GB(10,000,000,000바이트)입니다. 원본을 나눠 주세요.`);
    if(!file.size)throw Error('빈 파일은 올릴 수 없어요.');
    const key=`studio-upload-${project.id}-${file.name}-${file.size}-${file.lastModified}`;let saved=localStorage.getItem(key),session;
    if(saved){try{session=await api('/uploads/'+saved);}catch{localStorage.removeItem(key);}}
    if(session&&session.status!=='uploading'){toast(file.name+'은 이미 업로드됐어요.');continue;}
    if(!session){session=await api('/projects/'+project.id+'/uploads',{method:'POST',body:JSON.stringify({name:file.name,size:file.size})});localStorage.setItem(key,session.id);}
    const known=new Map((Array.isArray(session.chunks)?session.chunks:[]).map(c=>[c.idx,c.digest]));const size=config.chunk_bytes,total=Math.ceil(file.size/size);
    for(let index=0;index<total;index++){
      if(uploadPaused)throw Error('업로드를 중단했어요. 같은 파일을 다시 선택하면 검증 후 이어올릴 수 있어요.');
      const chunk=file.slice(index*size,Math.min(file.size,(index+1)*size));
      $('upload-progress').innerHTML=`<small>${esc(file.name)} · ${Math.floor(index/total*100)}% ${known.has(index)?'기존 청크 확인':'업로드 중'}</small><div class="progress"><i style="width:${index/total*100}%"></i></div><button id="pause-upload" class="ghost">중단 · 나중에 이어올리기</button>`;
      $('pause-upload').onclick=()=>{uploadPaused=true;uploadAbort?.abort();};
      // Hash only one 8MiB chunk, including previously uploaded chunks. Never read the whole file.
      const chunkBuffer=await chunk.arrayBuffer();const hash=[...new Uint8Array(await crypto.subtle.digest('SHA-256',chunkBuffer))].map(n=>n.toString(16).padStart(2,'0')).join('');
      if(known.has(index)){if(known.get(index)!==hash)throw Error('같은 이름의 다른 원본입니다. 기존 업로드를 정리한 뒤 새로 시작해 주세요.');continue;}
      let done=false;
      for(let attempt=0;attempt<4&&!done;attempt++){
        try{const response=await fetch(`/api/uploads/${session.id}/chunks/${index}`,{method:'PUT',body:chunk,signal:uploadAbort.signal,headers:{'Content-Type':'application/octet-stream'}});const result=await response.json();if(!response.ok){const failure=Error(result.detail||'청크 전송 실패');failure.permanent=response.status<500||response.status===507;throw failure;}if(result.digest!==hash)throw Error('청크 검증에 실패했어요.');done=true;}
        catch(error){if(error.name==='AbortError'||uploadPaused)throw Error('업로드를 중단했어요. 같은 파일을 다시 선택하면 이어올릴 수 있어요.');if(error.permanent||attempt===3)throw error;await new Promise(resolve=>setTimeout(resolve,500*2**attempt));}
      }
    }
    await api('/uploads/'+session.id+'/complete',{method:'POST'});localStorage.removeItem(key);toast(file.name+' 업로드 완료 · 영상 정보를 검사하고 있어요.');
  }}finally{uploadAbort=null;project=await api('/projects/'+project.id);draw();$('upload-progress').classList.add('hidden');await poll();}
}
bind('dubbing-upload','change',async e=>{const files=[...e.target.files];e.target.value='';await uploadFiles(files);});
bind('upload','change',async e=>{const files=[...e.target.files];e.target.value='';await uploadFiles(files);});
// 폴더를 통째로 끌어다 놓거나 고르면 안에 든 영상·오디오만(하위 폴더 포함) 이름순으로 불러온다.
const MEDIA_EXT=/\.(mp4|mov|mkv|m4v|webm|avi|mts|mp3|m4a|wav|aac|flac)$/i;
const isMedia=f=>MEDIA_EXT.test(f.name)||/^(video|audio)\//.test(f.type||'');
const byName=(a,b)=>(a.webkitRelativePath||a.name).localeCompare(b.webkitRelativePath||b.name,'ko',{numeric:true});
async function readEntry(entry,out){
  if(entry.isFile){out.push(await new Promise((ok,no)=>entry.file(ok,no)));return;}
  if(!entry.isDirectory||entry.name.startsWith('.'))return;
  const reader=entry.createReader();
  for(;;){const batch=await new Promise((ok,no)=>reader.readEntries(ok,no));if(!batch.length)break;for(const e of batch)await readEntry(e,out);}
}
async function droppedFiles(dt){
  const entries=[...(dt.items||[])].map(i=>i.kind==='file'&&i.webkitGetAsEntry?.()).filter(Boolean);
  if(!entries.length)return [...dt.files];
  const out=[];for(const e of entries)await readEntry(e,out);return out;
}
async function uploadMedia(files,fromFolder){
  const media=files.filter(isMedia).sort(byName);
  if(!media.length)throw Error(fromFolder?'이 폴더에는 영상·오디오 파일이 없어요.':'영상·오디오 파일만 불러올 수 있어요.');
  if(media.length>1)toast(`영상 ${media.length}개를 불러올게요.`);
  await uploadFiles(media);
}
bind('upload-folder','change',async e=>{const files=[...e.target.files];e.target.value='';await uploadMedia(files,true);});
bind('timeline-upload','change',async e=>{const files=[...e.target.files];e.target.value='';await uploadMedia(files,false);});
bind('timeline-upload-folder','change',async e=>{const files=[...e.target.files];e.target.value='';await uploadMedia(files,true);});
dropTarget($('assets'));
function dropTarget(el){if(!el)return;
  const has=e=>[...(e.dataTransfer?.types||[])].includes('Files');
  // dragover는 끄는 동안 계속 들어오므로, 잠깐 끊기면(놓기·취소·다른 칸이 가로챔) 안내를 바로 지운다
  el.addEventListener('dragover',e=>{if(!has(e))return;e.preventDefault();e.dataTransfer.dropEffect='copy';el.classList.add('drag');clearTimeout(el._dragOff);el._dragOff=setTimeout(()=>el.classList.remove('drag'),300);});
  el.addEventListener('dragleave',e=>{if(!el.contains(e.relatedTarget))el.classList.remove('drag');});
  el.addEventListener('drop',async e=>{if(!has(e))return;e.preventDefault();el.classList.remove('drag');
    try{const folder=[...(e.dataTransfer.items||[])].some(i=>i.webkitGetAsEntry?.()?.isDirectory);await uploadMedia(await droppedFiles(e.dataTransfer),folder);}catch(error){toast(error.message);}});
}
dropTarget($('dropzone'));dropTarget(document.querySelector('section.viewer'));dropTarget(document.querySelector('section.timeline'));
// 다른 곳에 잘못 놓아도 브라우저가 영상 파일을 열어 버리지 않게 막는다.
for(const ev of ['dragover','drop'])window.addEventListener(ev,e=>{if([...(e.dataTransfer?.types||[])].includes('Files'))e.preventDefault();});
// 파일을 놓거나 취소했거나 클릭하면 '여기에 놓으면…' 안내가 남아 있지 않게 모두 지운다
const clearDrag=()=>document.querySelectorAll('.drag').forEach(x=>x.classList.remove('drag'));
for(const ev of ['drop','dragend','pointerdown','keydown','blur'])window.addEventListener(ev,clearDrag,true);
document.addEventListener('dragleave',e=>{if(!e.relatedTarget)clearDrag();});
bind('login-form','submit',async e=>{e.preventDefault();try{await api('/login',{method:'POST',body:JSON.stringify({password:$('password').value})});$('password').value='';$('login-dialog').close();await init();}catch(error){$('login-error').textContent=error.message;}});$('login-dialog').addEventListener('cancel',e=>e.preventDefault());action('logout',async()=>{await api('/logout',{method:'POST'});$('player').pause();location.reload();});
function modelInfo(){
  $('model-status').textContent=config.model_ready?`한국어 Whisper ${config.model_name} 준비됨 · 제품명은 등록하고 원음을 검수해 주세요.`:(config.desktop?'자막 모델을 준비하고 있어요. 상단에서 진행 상황을 확인해 주세요.':'자막 모델 설치 전이에요. 위의 무음 자동 편집은 바로 사용할 수 있어요.');
  $('analyze').disabled=!config.model_ready;drawScript();
}
async function refreshDesktop(){
  if(!config?.desktop || $('login-dialog').open)return;
  const status=await api('/desktop/status');
  $('desktop-setup').classList.toggle('hidden',status.status==='ready');
  $('desktop-setup').dataset.status=status.status;
  $('desktop-setup-message').textContent=status.message;
  $('desktop-setup-detail').textContent=status.status==='preparing'&&status.downloaded_bytes?`받은 파일 ${bytes(status.downloaded_bytes)} · 처음 한 번 준비하면 다음부터 재사용해요.`:'';
  $('desktop-setup-retry').classList.toggle('hidden',!status.can_retry);
  config.model_ready=status.status==='ready';modelInfo();
}
action('desktop-setup-retry',async()=>{await api('/desktop/retry',{method:'POST'});await refreshDesktop();});
async function init(){try{config=await api('/config');if($('app-version'))$('app-version').textContent='버전 '+(config.version||'');$('storage').textContent=bytes(config.free_bytes);modelInfo();$('local-link').classList.toggle('hidden',!config.desktop);$('logout').hidden=Boolean(config.desktop);clearInterval(desktopTimer);if(config.desktop){await refreshDesktop();desktopTimer=setInterval(()=>refreshDesktop().catch(()=>{}),2000);}await loadProjects();clearInterval(pollTimer);pollTimer=setInterval(()=>poll().catch(e=>console.warn(e.message)),2000);}catch(error){if(!$('login-dialog').open)toast(error.message);}}
window.addEventListener('resize',waveform);window.addEventListener('DOMContentLoaded',init);

const exampleScript=`아니 제가 CU 다섯 곳이나 돌아서 겨우 3개 구했거든요?
과연 찾아다닐 만큼 맛있을까?
빠르게 먹어볼게요!
[첫 번째 제품명·실제 맛 평가]이고,
[두 번째 제품명·실제 맛 평가]인데,
[세 번째 제품명·실제 맛 평가].
[찾아다닐 만큼 맛있는지 실제 결론과 이유].
나머지는 매일 재고 검색하고 발품까지 팔았는데 아직 못 찾았어요.
여러분은 다른 빵 먹어보셨어요?`;
function drawScript(){
 if(!config)return;
 if(scriptFormProject!==project?.id){$('edit-script').value=project?.state.script_brief?.script||exampleScript;$('edit-directions').value=project?.state.script_brief?.directions||'9:16, 빠른 템포, 첫 문장 클로즈업, 나머지는 전체 화면. 원음 유지.';scriptFormProject=project?.id;}
 const assets=project?.assets||[],ready=assets.some(a=>a.status==='ready'&&a.metadata.has_video!==false),pending=Boolean(uploadAbort)||assets.some(a=>['uploading','checking'].includes(a.status));
 const busy=scriptStarting||[latestScript,latestAuto].some(j=>j&&['running','queued'].includes(j.status));
 const speech=assets.filter(a=>a.status==='ready'&&a.metadata.has_audio),canRecognize=config.model_ready||speech.length>0&&speech.every(a=>a.analysis.transcribed);
 $('script-start').disabled=!ready||pending||Boolean(busy);$('script-start').textContent=busy?'장면 검색·자동 편집 중…':'대본대로 자동 편집 시작';
 const r=latestScript?.result,current=r?.applied&&r.render_signature===project?.render_signature;
 $('script-play').classList.toggle('hidden',!current);$('script-export').classList.toggle('hidden',!current);$('script-export').disabled=!r?.complete;$('script-undo').classList.toggle('hidden',!r?.applied||project?.revision!==r.revision);
 $('script-progress').classList.toggle('hidden',!busy);$('script-progress').firstElementChild.style.width=Math.round((latestScript?.progress||0)*100)+'%';
 if(busy)$('script-status').textContent=latestScript?.message||'대본 자동 편집을 시작합니다.';
 else if(latestScript&&['failed','cancelled'].includes(latestScript.status))$('script-status').textContent=latestScript.message;
 else if(r?.lines)$('script-status').textContent=`${r.complete?'대본 편집 완료':'부분 미리보기 · 확인 필요'} · ${r.matched}/${r.total}줄 연결`+(r.after_seconds?` · ${clock(r.after_seconds,true)}`:'')+(r.notice?'\n'+r.notice:'')+(!r.complete?'\n장면 후보를 재생하고 선택하세요. 실제 영상에 없는 장면은 정확한 일치 없음으로 표시합니다.':'');
 else $('script-status').textContent=ready?(config.model_ready?'대본과 연출을 입력하고 시작하세요. 더빙 대사를 우선 연결하고, 나머지는 촬영 원음에서 찾습니다.':'장면·OCR 검색은 실행할 수 있어요. 음성 모델 준비 중에는 아직 인식하지 않은 대사 검색을 생략합니다.'):'왼쪽에서 촬영 원본을 올려주세요. 프로젝트는 자동으로 만들어져요.';
 const sceneCard=(c,line,aux)=>`<article class="scene-candidate"><img loading="lazy" src="${esc(c.thumbnail)}" alt="${esc(c.description)}"><div><b>${esc(c.match_type)} · ${esc(c.filename)}</b><p>${clock(c.start)}–${clock(c.end)}</p><p>${esc(c.selection_reason.join(' · '))}</p>${c.ocr.length?`<small>관측 OCR: ${esc(c.ocr.map(o=>o.text).join(' / '))}</small>`:''}<p class="review-note">${esc(c.uncertainties.join(' · '))}</p><div class="button-row"><button class="secondary" data-scene-preview="${c.asset_id}" data-scene-start="${c.start}" data-scene-end="${c.end}">원본 구간 재생</button><button class="secondary" data-scene-select="${esc(c.id)}" data-scene-line="${line}" data-scene-aux="${aux}">${aux?'확인 후 보조 장면으로 사용':'원본 확인 후 이 장면 선택'}</button></div></div></article>`;
 const reportKey=[latestScript?.id,latestScript?.updated,project?.revision].join(':');
 if($('script-report').dataset.renderKey!==reportKey){$('script-report').dataset.renderKey=reportKey;
 $('script-report').innerHTML=r?.lines?`<details ${r.complete?'':'open'}><summary>대본·실제 영상 연결 결과</summary>${r.lines.map(line=>`<div class="script-row ${line.status}"><b>${line.lines?line.lines[0]+'–'+line.lines[line.lines.length-1]:line.line}. ${esc({matched:'대사 일치',selected:'사용자 선택',needs_scene:'더빙 화면 선택 필요',missing:line.exact?.length?'대사 없음 · 장면 후보 있음':'정확한 일치 없음',placeholder:'내용 미정'}[line.status])}</b><p>${esc(line.script)}</p>${line.source_text?`<p>실제 대사: ${esc(line.source_text)}</p><small>${esc(line.filename||'')} · ${clock(line.start)}–${clock(line.end)} · 대사 유사도 ${Math.round(line.score*100)}%${line.visual_name?' · 더빙 화면: '+esc(line.visual_name):' · 촬영 원음'}</small>`:''}<p>${esc(line.reason||line.visual_reason||'')}</p>${line.intent?`<details><summary>검색 의도·실제 검색 문구</summary><p>대상: ${esc(line.intent.products.map(p=>p.name).join(', ')||'종류·행동 검색')} · 행동: ${esc(line.intent.actions.join(', '))} · 시각 특징: ${esc(line.intent.visual_features.join(', '))} · 의미: ${esc(line.intent.abstract_meaning.join(', '))} · 역할: ${esc(line.intent.roles.join(', '))}</p><p>${esc(line.intent.visual_queries.join(' / '))}</p></details>`:''}${line.status==='placeholder'?'':`<p>${esc(line.scene_status||'')}</p>${(line.exact||[]).map(c=>sceneCard(c,line.line,false)).join('')}${line.supporting?.length?`<details><summary>보조 후보 · 의미·제품을 확정할 근거 부족</summary>${line.supporting.map(c=>sceneCard(c,line.line,true)).join('')}</details>`:''}`}</div>`).join('')}</details><p class="muted">${r.speech_skipped?'음성 모델 준비 전이라 일부 원음 대사 검색은 생략했습니다. ':''}적용한 연출: ${esc(r.directing.supported.join(' · '))}</p>${r.directing.unapplied.map(t=>`<p class="review-note">${esc(t)}</p>`).join('')}`:'';
 }
 $('scene-product-list').innerHTML=(project?.state.scene_products||[]).map((p,i)=>`<p>${esc(p.name)}${p.variant?' · '+esc(p.variant):''} · 참고 ${p.reference_ids.length}개 <button class="ghost" data-scene-product-delete="${i}">삭제</button></p>`).join('');
 const downloadable=latestExport?.status==='completed'&&latestExport.result.render_signature===project?.render_signature;
 $('final-download').disabled=!project?.state.clips.length||Boolean(busy)||Boolean(finalDownloading)||Boolean(project?.state.script_edit&&!project.state.script_edit.complete)||Boolean(r?.lines&&!r.complete);$('final-download').textContent=finalDownloading?'최종 편집본 생성 중…':'최종 편집본 다운로드';
 $('script-downloads').innerHTML=downloadable?(latestExport.result.files||[]).filter(f=>['video','archive'].includes(f.type)).map(f=>`<a class="button primary" href="/api/exports/${latestExport.id}/${encodeURIComponent(f.name)}">${f.type==='video'?'편집본 MP4 다운로드':'편집본 ZIP 다운로드'} · ${bytes(f.size)}</a>`).join(''):'';
}
action('script-start',async()=>{requireProject();await saveQueue;const brief={script:$('edit-script').value,directions:$('edit-directions').value};scriptStarting=true;drawScript();try{await mutate(s=>s.script_brief=brief);await api('/projects/'+project.id+'/script-edit',{method:'POST',body:JSON.stringify({revision:project.revision,brief,voice_mode:'auto'})});await poll();}finally{scriptStarting=false;drawScript();}});
action('script-play',async()=>{const r=latestScript?.result,video=r?.files?.find(f=>f.type==='video');if(video&&r.render_signature===project.render_signature){rendered=latestScript.id;mode='edited';setSource('/api/exports/'+rendered+'/'+encodeURIComponent(video.name)+'?inline=true',0,true);$('preview-label').textContent='대본 순서 자동 편집본 · 미리보기 화질';}else if(project.state.clips.some(c=>c.visual_asset_id)){await saveQueue;const response=await api('/projects/'+project.id+'/render',{method:'POST',body:JSON.stringify({revision:project.revision,mode:'full',preview:true,filename:'선택_장면_미리보기'})});requestedScriptPreview=response.job_id;toast('선택한 영상과 원음을 합쳐 미리보기를 만들고 있습니다.');await poll();}else seekEdited(0,true);});
action('script-export',()=>startRender(false,true));
action('script-undo',async()=>{await saveQueue;const old=clone(project.state);project=await api('/projects/'+project.id+'/auto-cut/'+latestScript.id+'/undo',{method:'POST',body:JSON.stringify({revision:project.revision})});remember(old);rendered=null;currentSource=null;draw();toast('대본 자동 편집 전 타임라인으로 되돌렸어요.');});

let finalDownloading=null,scenePreviewEnd=null,requestedScriptPreview=null;
async function saveFinalVideo(job){
 const f=job.result.files.find(f=>f.type==='video');if(!f)throw Error('완료된 MP4가 없습니다.');
 const save=x=>{const a=document.createElement('a');a.href=`/api/exports/${job.id}/${encodeURIComponent(x.name)}`;a.download=x.name;document.body.append(a);a.click();a.remove();};
 save(f);
 // 자막(SRT)도 같이 받는다. 자막이 없으면(빈 파일) 영상만 받는다.
 const srt=job.result.files.find(x=>x.type==='subtitle'&&!x.name.includes('표기')&&!x.name.includes('전체연결용'));
 if(srt&&srt.size>10)setTimeout(()=>save(srt),900);else toast('자막이 아직 없어서 MP4만 받았어요.');
}
action('final-download',async()=>{requireProject();await window.prepareCaptionsForExport?.();await saveQueue;if(latestExport?.status==='completed'&&latestExport.result.render_signature===project.render_signature){await saveFinalVideo(latestExport);return;}
 const response=await api('/projects/'+project.id+'/render',{method:'POST',body:JSON.stringify({revision:project.revision,mode:'full',preview:false,filename:'최종_편집본'})});finalDownloading=response.job_id;drawScript();await poll();toast('최종 MP4를 만들고 있습니다. 완료되면 다운로드를 시작합니다.');});
bind('script-report','click',async e=>{const b=e.target.closest('button');if(!b)return;
 if(b.dataset.scenePreview){scenePreviewEnd=+b.dataset.sceneEnd;mode='source';setSource('/api/assets/'+b.dataset.scenePreview+'/video',+b.dataset.sceneStart,true);$('preview-label').textContent='검색 후보 원본 · '+clock(+b.dataset.sceneStart)+'–'+clock(scenePreviewEnd);}
 if(b.dataset.sceneSelect){await saveQueue;const previous=clone(project.state);project=await api(`/projects/${project.id}/script-edit/${latestScript.id}/scene`,{method:'POST',body:JSON.stringify({revision:project.revision,line:+b.dataset.sceneLine,candidate_id:b.dataset.sceneSelect,illustration:b.dataset.sceneAux==='true'})});remember(previous);rendered=null;currentSource=null;scenePreviewEnd=null;selected=0;draw();await poll();toast('확인한 실제 장면을 대본 순서에 연결했습니다.');}
});
bind('player','timeupdate',()=>{if(scenePreviewEnd!==null&&$('player').currentTime>=scenePreviewEnd){$('player').pause();scenePreviewEnd=null;}});
action('scene-product-add',async()=>{requireProject();const name=$('scene-product-name').value.trim();if(!name)throw Error('제품명을 입력하세요.');const refs=[];const file=$('scene-product-image').files[0];if(file){const ref=await api('/projects/'+project.id+'/product-references',{method:'POST',body:file,headers:{'Content-Type':file.type}});refs.push(ref.id);}
 const product={name,brand:$('scene-product-brand').value.trim(),kind:$('scene-product-kind').value.trim(),variant:$('scene-product-variant').value.trim(),aliases:$('scene-product-aliases').value.split(',').map(s=>s.trim()).filter(Boolean),features:$('scene-product-features').value.trim(),reference_ids:refs};await mutate(s=>{s.scene_products=s.scene_products||[];s.scene_products.push(product);});for(const id of ['name','brand','kind','variant','aliases','features','image'])$('scene-product-'+id).value='';toast('제품 정보를 저장했습니다. 다시 검색하면 OCR·참고 이미지와 함께 대조합니다.');});
bind('scene-product-list','click',async e=>{const b=e.target.closest('[data-scene-product-delete]');if(b)await mutate(s=>s.scene_products.splice(+b.dataset.sceneProductDelete,1));});

action('approve-all-captions',async()=>{requireProject();await saveQueue;const items=(project.state.captions?.items||[]).filter(c=>c.text.trim()&&!c.reviewed);if(!items.length)return toast('검수할 자막이 없어요.');
 if(!confirm(`자막 ${items.length}개를 모두 검수 완료로 표시할까요?\n원음과 대조해 문구·시간을 확인한 뒤에만 눌러 주세요.`))return;
 const old=clone(project.state);project=await api('/projects/'+project.id+'/captions/review',{method:'POST',body:JSON.stringify({revision:project.revision,caption_ids:items.map(c=>c.id)})});remember(old);draw();toast('자막을 모두 검수 완료로 표시했어요.');});

// 소리 크기 100% 초과: <video>/<audio>의 volume은 1이 최대라 그 위는 Web Audio 증폭(GainNode)으로 키운다.
// 한 번 증폭 경로에 연결한 요소는 계속 그 경로로 나가므로, 100% 이하일 땐 증폭을 1로 둔다.
const mediaGain=(()=>{let ctx=null;const nodes=new WeakMap();
  function wake(){if(ctx&&ctx.state==='suspended')ctx.resume().catch(()=>{});}
  for(const ev of ['pointerdown','keydown'])document.addEventListener(ev,wake,true);
  return {set(el,v){v=Math.max(0,v);const vol=Math.min(1,v);if(Math.abs(el.volume-vol)>1e-6)el.volume=vol;let g=nodes.get(el);
    if(!g&&v>1){try{ctx=ctx||new (window.AudioContext||window.webkitAudioContext)();const src=ctx.createMediaElementSource(el);g=ctx.createGain();src.connect(g).connect(ctx.destination);nodes.set(el,g);}catch(e){g=null;}}
    if(g){const want=v>1?v:1;if(Math.abs(g.gain.value-want)>1e-6)g.gain.value=want;wake();}},
    gain(el){return nodes.get(el)?.gain.value??1;},node(el){return nodes.get(el)||null;},get ctx(){return ctx;}};})();
window.mediaGain=mediaGain;
// 레이어 미리보기: 편집본 재생 중 그 시간에 걸린 맨 위 영상 레이어를 화면 위에 겹쳐 보여준다(소리는 기본 줄 그대로).
(function(){
  const lv=$('layer-video');if(!lv)return;let raf=null;
  lv.addEventListener('error',()=>{if(lv.error?.code>=3)dropPreview(lv.dataset.src);});
  const pool=[0,1,2].map(()=>{const a=new Audio();a.preload='auto';a.addEventListener('error',()=>{if(a.error?.code>=3)dropPreview(a.dataset.src);});return a;});   // 겹친 소리 레이어도 함께 들리게(최대 3개)
  const at=(l,t)=>{const len=(l.end-l.start)/(l.speed||1);return l.at<=t&&t<l.at+len;};
  function currentAudio(t){return (project?.state.layers||[]).filter(l=>{const a=project.assets.find(x=>x.id===l.asset_id);return a&&a.metadata?.has_audio!==false&&!l.mute&&at(l,t);}).sort((a,b)=>a.track-b.track).slice(0,pool.length);}
  function syncAudio(t,player){const ls=(project&&!rendered&&mode==='edited')?currentAudio(t):[];
    const ed=!!(project&&!rendered&&mode==='edited');player.muted=(ed&&!!clip()?.mute)||!!window.recMute;mediaGain.set(player,ed?(clip()?.volume??1):1);const pr=ed?clipSpeed(clip()):1;if(player.playbackRate!==pr)player.playbackRate=pr;
    // 이미 그 레이어를 틀고 있는 소리는 그대로 두고, 새 레이어만 빈 소리에 맡긴다(끊김 방지)
    const ids=new Set(ls.map(l=>l.id));pool.forEach(la=>{if(!ids.has(la.dataset.lid))la.dataset.lid='';});
    for(const l of ls)if(!pool.some(la=>la.dataset.lid===l.id)){const free=pool.find(la=>!la.dataset.lid);if(free)free.dataset.lid=l.id;}
    pool.forEach(la=>{const l=ls.find(x=>x.id===la.dataset.lid);if(!l){if(!la.paused)la.pause();return;}
      const sp=l.speed||1,url=playUrl('/api/assets/'+l.asset_id+'/video'),want=l.start+(t-l.at)*sp;
      if(la.dataset.src!==url){la.dataset.src=url;la.src=url;}la.playbackRate=sp;mediaGain.set(la,window.recMute?0:(l.volume??1));
      const on=transportPlaying(),moving=on&&(pendingSeek||player.seeking);
      if(!moving&&la.readyState>=1&&Math.abs(la.currentTime-want)>(on?.25:.04))la.currentTime=want;
      if(!on){if(!la.paused)la.pause();}else if(la.paused)la.play().catch(()=>{});});}
  function current(t){const ls=(project?.state.layers||[]).filter(l=>{const a=project.assets.find(x=>x.id===l.asset_id);if(!a||a.metadata?.has_video===false||l.audio_only)return false;const len=(l.end-l.start)/(l.speed||1);return l.at<=t&&t<l.at+len;});
    return ls.sort((a,b)=>b.track-a.track)[0]||null;}
  function sync(){const player=$('player');syncAudio(project?editedPosition():0,player);if(!project||rendered||mode!=='edited'){lv.style.display='none';lv.pause();return;}
    const t=editedPosition(),l=current(t);if(!l){lv.style.display='none';if(!lv.paused)lv.pause();return;}
    const sp=l.speed||1,url=playUrl('/api/assets/'+l.asset_id+'/video'),want=l.start+(t-l.at)*sp;
    if(lv.dataset.src!==url){lv.dataset.src=url;lv.src=url;}
    const fr=l.frame||{};lv.style.objectFit=fr.mode==='fit'||fr.mode==='blur'?'contain':'cover';
    lv.style.display='block';lv.playbackRate=sp;
    const on=transportPlaying(),moving=on&&(pendingSeek||player.seeking);
    if(!moving&&lv.readyState>=1&&Math.abs(lv.currentTime-want)>(on?.25:.04))lv.currentTime=want;
    if(!on){if(!lv.paused)lv.pause();}else if(lv.paused)lv.play().catch(()=>{});}
  function loop(){sync();raf=transportPlaying()?requestAnimationFrame(loop):null;}
  for(const ev of ['play','seeked','timeupdate','pause'])$('player').addEventListener(ev,()=>{if(!raf){raf=requestAnimationFrame(loop);}});
  window.syncLayerPreview=sync;
})();
