const assert=require('assert');const A=require('../../web/align.js');
// 컷 3개: 0~3, 3~5, 5~9초
const clips=[{id:'a',start:0,end:3},{id:'b',start:5,end:7},{id:'c',start:10,end:14}];
const L=(id,at,len,x={})=>({id,at,start:1,end:1+len,label:id,...x});
const near=(a,b,m)=>assert(Math.abs(a-b)<1e-6,`${m||''} ${a} != ${b}`);

// 붙을 자리: 가까운 쪽, 같은 거리면 컷이 먼저, 자석 거리 밖이면 없음
const P=A.points(clips,[L('s1',3.02,1),L('s2',6,1)],{skip:['s2'],head:4.5});
assert.equal(A.nearest(2.99,P,.1,'l').label,'컷 2 시작');
assert.equal(A.nearest(2.99,P,.1,'r').label,'컷 1 끝');
assert.equal(A.nearest(4.47,P,.1).label,'재생선');
assert.equal(A.nearest(4.05,P,.1).label,"'s1' 끝");
assert.equal(A.nearest(6,P,.1),null,'자기 자신에는 붙지 않는다');
assert.equal(A.nearest(8.95,P,.1,'r').label,'컷 3 끝');

// 딱 붙었는지 표시
assert.deepEqual(A.touching(clips,L('x',3,2)),{l:true,r:true});
assert.deepEqual(A.touching(clips,L('x',3.004,1.5)),{l:true,r:false});
assert.deepEqual(A.touching(clips,L('x',3.02,1.98)),{l:false,r:true});

// 앞 맞추기: 가장 가까운 컷 시작으로, 여러 개는 간격 그대로
let r=A.toStart(clips,[L('x',3.3,1),L('y',4.5,.5)]);
assert.equal(r.clip,1);near(r.moves[0].at,3);near(r.moves[1].at,4.2);
r=A.toStart(clips,[L('x',3.3,1)],2);near(r.moves[0].at,5,'고른 컷이 먼저');
near(A.toStart(clips,[L('x',.4,1)]).moves[0].at,0);

// 소리를 컷 끝에: 넘친 뒤만 자른다(배속 소리도), 짧으면 그대로 두고 알려 준다
r=A.soundToClip(clips,[L('x',3.2,2.1)]);assert.equal(r.clip,1);near(r.end,2.8);near(r.by,-.3);
r=A.soundToClip(clips,[L('x',3.2,4.2,{speed:2})]);near(r.end,1+1.8*2);
r=A.soundToClip(clips,[L('x',3.2,1.5)]);assert.equal(r.end,undefined);near(r.short,.3);
assert.equal(A.soundToClip(clips,[L('x',3,2)]).by,0);

// 컷을 소리 끝에: 줄이기·늘리기, 원본이 모자라면 남은 만큼만
r=A.clipToSound(clips,[L('x',3,1.6)]);assert.equal(r.clip,1);near(r.end,6.6);near(r.by,-.4);
r=A.clipToSound(clips,[L('x',0,3.25)]);assert.equal(r.clip,0,'살짝 넘친 소리는 앞 컷을 늘린다');near(r.end,3.25);near(r.by,.25);
r=A.clipToSound(clips,[L('x',0,3.25)],null,()=>3.1);near(r.end,3.1);near(r.short,.15);
r=A.clipToSound([{start:0,end:4,speed:2}],[L('x',0,1.5)]);near(r.end,3);near(r.by,-.5);
assert.equal(A.clipToSound(clips,[L('x',3,2)]).by,0);
r=A.clipToSound(clips,[L('x',1,1),L('y',4,.7)]);assert.equal(r.id,'y','여러 개면 가장 늦게 끝나는 소리');

// 컷만 골랐을 때 함께 맞출 소리
assert.equal(A.soundFor(clips,[L('x',2,1.5),L('y',3.1,1.7)],1,'r').id,'y');
assert.equal(A.soundFor(clips,[L('x',0,1)],1,'l'),null);

// 잘라내기·복사: 고른 컷 위의 소리만 그 컷에서의 자리 그대로 담는다
r=A.carry(clips,[L('x',3,2,{from_clip:'b'}),L('y',0,3),L('z',4.5,2)],[1]);assert.deepEqual(r.map(l=>l.id),['x','z']);
near(r[0].at,0);near(r[0].end,3);assert.equal(r[0].from_clip,'b');near(r[1].at,1.5);near(r[1].end-r[1].start,.5,'옆 컷에 걸친 부분은 빼고');
r=A.carry(clips,[L('z',2,4)],[0,1,2]);assert.equal(r.length,1,'이어진 컷에 걸친 소리는 하나로');near(r[0].at,2);near(r[0].end,5);
r=A.carry(clips,[L('z',2,4)],[0,2]);assert.equal(r.length,2);near(r[1].at,3);near(r[1].start,4);near(r[1].end,5);
r=A.carry(clips,[L('v',3.5,1,{speed:2,start:4,end:6})],[1]);near(r[0].at,.5);near(r[0].start,4);near(r[0].end,6);
assert.equal(A.carry(clips,[L('z',2,1.01)],[1]).length,0,'한 프레임도 안 되는 조각은 버린다');

// 오디오 되돌리기: 편집 목록으로 넣은 소리(from_clip 없음)도 그 컷과 같은 말이면 뺀다
const M=[{id:'a',asset_id:'v',start:0,end:3,mute:true},{id:'b',asset_id:'v',start:3,end:5,mute:true},{id:'c',asset_id:'w',start:10,end:14,mute:true}];
const V=(id,at,start,end,x={})=>({id,asset_id:'v',audio_only:true,at,start,end,...x});let nid=0;const nu=()=>'n'+(++nid);
r=A.dropDetached(M,[V('x',0,0,3),V('y',3,3,5)],[0],nu);assert.equal(r.removed,1);assert.deepEqual(r.layers.map(l=>l.id),['y']);
r=A.dropDetached(M,[V('x',0,0,5)],[0],nu);assert.equal(r.layers.length,1,'옆 컷까지 이어진 소리는 옆 컷 부분을 남긴다');near(r.layers[0].at,3);near(r.layers[0].start,3);near(r.layers[0].end,5);
r=A.dropDetached(M,[V('x',.3,.1,2.8)],[0],nu);assert.equal(r.layers.length,0,'살짝 어긋나 있어도 같은 말이면 뺀다');
r=A.dropDetached(M,[V('x',5,20,24),V('y',3,4.5,6.5)],[1,2],nu);assert.equal(r.removed,0,'다른 말이면 그대로 둔다');assert.equal(r.layers.length,2);
r=A.dropDetached(M,[V('x',0,0,3,{audio_only:undefined})],[0],nu);assert.equal(r.removed,0,'화면이 있는 레이어는 건드리지 않는다');
// 앱에서 떼어 낸 소리: 옮겨 놓았어도 지운다. 떼어 낸 뒤 컷을 둘로 잘랐으면 고르지 않은 쪽 소리는 남긴다
r=A.dropDetached(M,[V('x',7,0,3,{from_clip:'a'})],[0],nu);assert.equal(r.layers.length,0);assert.equal(r.removed,1);
r=A.dropDetached(M,[V('x',0,0,5,{from_clip:'a'})],[0],nu);assert.equal(r.layers.length,1);near(r.layers[0].at,3);assert.equal(r.layers[0].from_clip,undefined);
r=A.dropDetached(M,[V('x',0,0,5,{from_clip:'a'})],[1],nu);assert.equal(r.layers.length,1);near(r.layers[0].at,0);near(r.layers[0].end,3);

// 간격 채우기: 바로 뒤 조각 하나만 옮기고, 함께 당기기를 고르면 그 줄의 뒤 조각을 모두 옮긴다
const G=[L('p',0,1,{track:1}),L('q',2.5,1,{track:1}),L('r',3.5,1,{track:1}),L('s',6,1,{track:1}),L('t',2.5,1,{track:2})];
assert.deepEqual(A.closeGap(G,1,{from:2.5,size:1.5}),[{id:'q',at:1}]);
assert.deepEqual(A.closeGap(G,1,{from:2.5,size:1.5},true),[{id:'q',at:1},{id:'r',at:2},{id:'s',at:4.5}]);
console.log('ok');
