/* 소리·컷 맞추기 계산. 화면을 건드리지 않아 따로 시험할 수 있다(tests/js/align.test.js). 화면 쪽은 editor.js.
   시간은 모두 초. 기본 줄 컷은 앞에서부터 이어 붙고, 소리 조각(레이어)은 at에서 시작한다. */
(function(root){
const R5=v=>Math.round(v*1e5)/1e5,R2=v=>Math.round(v*100)/100;
const TOUCH=.006;   // 컷은 0.01초 단위라 이보다 가까우면 딱 붙은 것으로 본다
const span=x=>(x.end-x.start)/(x.speed||1);
// 컷마다 편집본에서의 시작·끝
function spans(clips){let o=0;return clips.map(c=>{const from=o;o+=span(c);return {from,to:o};});}
// 끌 때 붙을 자리들: 재생선, 컷 경계, 다른 소리 조각의 앞뒤. label은 side(l=앞 끝, r=뒤 끝)에 맞춰 만든다
function points(clips,layers,{skip=[],head=null}={}){
  const out=[],S=spans(clips);
  S.forEach((s,i)=>out.push({t:s.from,rank:0,l:`컷 ${i+1} 시작`,r:i?`컷 ${i} 끝`:'맨 앞'}));
  if(S.length)out.push({t:S[S.length-1].to,rank:0,l:`컷 ${S.length} 끝`,r:`컷 ${S.length} 끝`});
  if(head!==null)out.push({t:head,rank:1,l:'재생선',r:'재생선'});
  for(const x of layers)if(!skip.includes(x.id)){const n=x.label?`'${x.label}'`:'소리';
    out.push({t:x.at,rank:2,id:x.id,l:`${n} 시작`,r:`${n} 시작`},{t:x.at+span(x),rank:2,id:x.id,l:`${n} 끝`,r:`${n} 끝`});}
  return out;}
// 가장 가까운 자리. 거의 같은 거리면 컷 → 재생선 → 소리 순서로 고른다
function nearest(t,list,tol,side='l'){let best=null;
  for(const p of list){const d=Math.abs(p.t-t);if(d>tol)continue;
    if(!best||d<best.d-1e-4||Math.abs(d-best.d)<=1e-4&&p.rank<best.rank)best={t:p.t,d,rank:p.rank,id:p.id,label:p[side]};}
  return best;}
// 소리 조각의 앞·뒤 끝이 컷 경계에 딱 붙어 있는지(타임라인에 표시)
function touching(clips,l){const E=[0,...spans(clips).map(s=>s.to)],on=t=>E.some(e=>Math.abs(e-t)<TOUCH);return {l:on(l.at),r:on(l.at+span(l))};}
const firstOf=L=>L.reduce((a,b)=>b.at<a.at-1e-6?b:a),lastOf=L=>L.reduce((a,b)=>b.at+span(b)>a.at+span(a)+1e-6?b:a);
function closest(S,value,ok){let k=-1;S.forEach((s,i)=>{if(ok(s,i)&&(k<0||Math.abs(value(s))<Math.abs(value(S[k]))-1e-6))k=i;});return k;}
// 컷만 골랐을 때 함께 맞출 소리: 그 컷과 겹치는 소리 중 앞(뒤) 끝이 컷의 앞(뒤) 끝과 가장 가까운 것
function soundFor(clips,layers,i,side){const s=spans(clips)[i];if(!s)return null;
  const hit=layers.filter(l=>l.at<s.to-TOUCH&&l.at+span(l)>s.from+TOUCH);if(!hit.length)return null;
  const gap=l=>side==='l'?Math.abs(l.at-s.from):Math.abs(l.at+span(l)-s.to);return hit.reduce((a,b)=>gap(b)<gap(a)-1e-6?b:a);}
// 앞 맞추기: 고른 소리(여러 개면 간격 그대로 한 덩어리)를 옮겨 첫 소리의 시작을 컷 시작에 맞춘다. index가 없으면 가장 가까운 컷
function toStart(clips,picked,index=null){const S=spans(clips),a=firstOf(picked),i=index??closest(S,s=>s.from-a.at,()=>true);
  const by=R5(S[i].from-a.at);return {clip:i,by,moves:picked.map(l=>({id:l.id,at:R5(Math.max(0,l.at+by))}))};}
const endClip=(S,l,index)=>index??closest(S,s=>s.to-(l.at+span(l)),s=>s.to>l.at+.05&&s.from<l.at+span(l)-TOUCH);
// 소리를 컷 끝에: 소리가 컷보다 길면 넘친 뒤를 잘라 끝을 맞춘다. 짧으면 자르지 않고 모자란 길이(short)를 알려 준다
function soundToClip(clips,picked,index=null){const S=spans(clips),l=lastOf(picked),i=endClip(S,l,index);if(i<0)return null;
  const diff=S[i].to-(l.at+span(l));if(S[i].to<=l.at+.05)return null;
  if(Math.abs(diff)<TOUCH)return {clip:i,id:l.id,by:0};if(diff>0)return {clip:i,id:l.id,by:0,short:R2(diff)};
  return {clip:i,id:l.id,by:R2(diff),end:R2(l.start+(S[i].to-l.at)*(l.speed||1))};}
// 컷을 소리 끝에: 컷의 뒤를 줄이거나 원본이 남은 만큼 늘려 소리 끝에 맞춘다. 원본이 모자라면 short
function clipToSound(clips,picked,index=null,sourceEnd=()=>Infinity){const S=spans(clips),l=lastOf(picked),i=endClip(S,l,index);if(i<0)return null;
  const c=clips[i],e=l.at+span(l),want=c.start+(e-S[i].from)*(c.speed||1),max=sourceEnd(c);if(want<c.start+.1)return null;
  const end=R2(Math.min(want,max)),short=want>max+TOUCH?R2((want-max)/(c.speed||1)):0,by=R2((end-c.end)/(c.speed||1));
  return {clip:i,id:l.id,by:Math.abs(e-S[i].to)<TOUCH?0:by,end,short};}
// 고른 컷 위에 깔린 소리·레이어 조각(잘라내기·복사용). at은 고른 컷만 이어 붙였을 때의 시간이고, 이어진 컷에 걸친 조각은 하나로 둔다
function carry(clips,layers,idx,min=1/30){const S=spans(clips),out=[];let o=0;
  for(const i of idx){const s=S[i];for(const l of layers){const k=l.speed||1,x0=Math.max(l.at,s.from),x1=Math.min(l.at+span(l),s.to);if(x1-x0<1e-6)continue;
      const at=o+x0-s.from,start=l.start+(x0-l.at)*k,end=l.start+(x1-l.at)*k,m=out.find(p=>p.src===l.id&&Math.abs(p.at+(p.end-p.start)/k-at)<2e-3&&Math.abs(p.end-start)<2e-3);
      if(m)m.end=end;else out.push({src:l.id,at,start,end});}
    o+=s.to-s.from;}
  return out.filter(p=>(p.end-p.start)/(layers.find(l=>l.id===p.src).speed||1)>=min-1e-6).map(({src,at,start,end})=>({...layers.find(l=>l.id===src),at:R5(at),start:R5(start),end:R5(end)}));}
// 오디오 되돌리기: 소리를 다시 켤 컷(idx)에서 떼어 낸 소리를 뺀다. 앱에서 떼어 낸 것(from_clip)뿐 아니라 편집 목록으로 넣은 것도
// 그 컷 위에서 같은 말(원본 구간이 절반 넘게 같음)이면 뺀다. 옆 컷까지 이어진 소리는 고른 컷 위 부분만 빼고 나머지는 남긴다
function dropDetached(clips,layers,idx,newId,min=1/30){const S=spans(clips),pick=new Set(idx),ids=new Set(idx.map(i=>clips[i].id));let removed=0;
  const over=(l,i)=>{const c=clips[i],k=l.speed||1,x0=Math.max(l.at,S[i].from),x1=Math.min(l.at+span(l),S[i].to);if(x1-x0<1e-6||l.asset_id!==c.asset_id)return null;
    const u0=l.start+(x0-l.at)*k,u1=l.start+(x1-l.at)*k;return Math.min(u1,c.end)-Math.max(u0,c.start)>(u1-u0)/2?[x0,x1]:null;};
  const out=[];for(const l of layers){if(!l.audio_only){out.push(l);continue;}
    const a=l.at,b=l.at+span(l),k=l.speed||1,mine=ids.has(l.from_clip),hit=[],others=[];
    clips.forEach((c,i)=>{if(!pick.has(i)&&!(mine&&c.mute))return;const r=over(l,i);if(r)(pick.has(i)?hit:others).push(r);});
    if(!mine&&!hit.length){out.push(l);continue;}
    let keep=mine?others:[[a,b]];if(!mine)for(const [x0,x1] of hit)keep=keep.flatMap(([p,q])=>x1<=p||x0>=q?[[p,q]]:[[p,x0],[x1,q]]);
    const joined=[];for(const [p,q] of keep){const m=joined[joined.length-1];if(m&&p-m[1]<2e-3)m[1]=q;else joined.push([p,q]);}
    removed++;const {from_clip,...rest}=l;
    joined.filter(([p,q])=>q-p>=min-1e-6).forEach(([p,q],n)=>out.push({...rest,id:n?newId():l.id,at:R5(p),start:R5(l.start+(p-a)*k),end:R5(l.start+(q-a)*k)}));}
  return {layers:out,removed};}
// 간격 채우기: 간격 바로 뒤 조각 하나만 앞 조각 끝에 붙인다(그 뒤 조각은 제자리). all이면 그 줄의 뒤 조각을 모두 같은 만큼 당긴다
function closeGap(layers,track,gap,all=false){return layers.filter(l=>l.track===track&&l.at>=gap.from-1e-4&&(all||l.at<=gap.from+1e-4)).map(l=>({id:l.id,at:R5(Math.max(0,l.at-gap.size))}));}
const api={spans,points,nearest,touching,soundFor,toStart,soundToClip,clipToSound,carry,dropDetached,closeGap,TOUCH};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.alignKit=api;
})(typeof window!=='undefined'?window:globalThis);
