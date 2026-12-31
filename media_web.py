PAGE = r"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>澄映 · 影视库</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1450px;padding:4vw;background:#0d1218;color:#edf4fb;font:16px system-ui}
header,.bar{display:flex;align-items:center;gap:12px;flex-wrap:wrap}header{justify-content:space-between;border-bottom:1px solid #29333d;padding-bottom:24px}
b{color:#65dfc1;letter-spacing:3px}input,button,select{background:#1b2632;color:inherit;padding:12px 16px;border:1px solid #34424e;border-radius:10px;font:inherit;max-width:100%}
button,select{cursor:pointer}button:hover,button:focus{border-color:#65dfc1}small,p{color:#9baebb}h2{font-weight:550;overflow-wrap:anywhere}
#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(240px,100%),1fr));gap:22px}
#grid button{text-align:left;padding:0 0 15px;overflow:hidden}img{width:100%;aspect-ratio:16/9;object-fit:cover;background:#233241}
span,small{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin:10px 14px 0}
video{background:black;width:100%;max-height:62vh;border-radius:14px;margin:12px 0}#seek{width:100%;accent-color:#65dfc1}

body{background:radial-gradient(ellipse at 70% 0,#1b3039 0,transparent 46%),#0c1118;min-height:100vh;padding:24px 5vw 60px}
header{border:0}header b{font-size:20px}input,button,select{font-size:14px}
#hero{position:relative;isolation:isolate;overflow:hidden;border-radius:20px;background:#142b36;padding:clamp(24px,4vw,62px);margin:8px 0 34px}
#hero img{position:absolute;inset:0;width:100%;height:100%;z-index:-2}
#hero:before{content:'';position:absolute;inset:0;z-index:-1;background:linear-gradient(90deg,#0d1d29 0%,#10202be6 30%,#1524321a),linear-gradient(0deg,#0c131d80,transparent)}
#hero h1{max-width:70%;font-size:clamp(24px,3vw,48px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin:16px 0}
#hero p{color:#c3d4df}#hero button,#login button{background:#80e5c4;color:#09221b;border:none;font-weight:bold;padding:12px 24px}
#grid{grid-template-columns:repeat(auto-fill,minmax(min(224px,100%),1fr));gap:26px 18px}
#grid button{background:none;border:0;padding:0;position:relative;border-radius:0}
#grid img{border-radius:12px;transition:filter .2s}
#grid button:hover img{filter:brightness(.65)}
#grid button:focus-visible{outline:2px solid #80e5c4}
#grid button:hover:after{content:'▶';color:#10251c;background:#80e5c4;border-radius:50%;position:absolute;top:35%;left:50%;transform:translate(-50%,-50%);padding:13px 15px}
span,small{margin:8px 1px 0}span{font-size:16px;font-weight:600}small{font-size:13px}
#watch{background:#121c26;border-radius:18px;padding:18px}#watch h2{margin-top:0}
@media(max-width:600px){#grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:17px 12px}#search{width:100%}.bar{gap:7px}#hero h1{max-width:100%}#hero{margin-bottom:20px}header{padding-bottom:10px}#watch{padding:10px}select,button{padding:9px}#watch select{max-width:100%}span{font-size:14px}}
#grid .poster img{aspect-ratio:2/3}#grid .entry{display:flex;flex-direction:column;min-width:0}#grid .entry button{width:100%}#grid .entry .more{font-size:13px;color:#8bdec7;margin-top:8px}#grid button.more:hover:after{display:none}
dialog{max-width:min(90vw,780px);background:#15232f;color:#eef6fa;border:1px solid #354656;border-radius:20px;padding:24px}
dialog::backdrop{background:#02060ad9}dialog img{width:150px;aspect-ratio:2/3;float:left;margin:0 20px 14px 0;border-radius:10px}
dialog p{line-height:1.75;color:#c4d2df}dialog button{margin:4px}#people{clear:both}#sets,#genre{max-width:210px}
</style>
<header><b>澄映 / CINEMA</b><div class="bar"><input id="search" placeholder="片名、演员、导演、类型"><select id="type"><option>全部</option><option>电影</option><option>剧集</option><option>动漫</option><option>纪录片</option><option>综艺</option><option>课程</option><option>私人视频</option><option>待整理</option></select><button id="refresh">刷新</button></div></header>
<div class="bar"><select id="genre"><option value="">全部类型</option></select><select id="sets"><option value="">全部合集</option></select></div>
<dialog id="details"><button id="dismiss" style="float:right">关闭</button><img id="portrait" alt=""><h2 id="movie"></h2><p id="facts"></p><p id="plot"></p><div id="people"></div><p id="bio"></p><p id="credits"></p></dialog>
<p id="msg"></p><form hidden id="login"><input type="password" id="key" placeholder="主机访问密钥"><button>连接影视库</button></form>
<section id="hero" hidden><img alt="" id="art"><b>影片预览</b><h1 id="feature"></h1><p id="meta"></p><button id="begin">▶　立即播放</button></section>
<section hidden id="watch"><h2 id="title"></h2><div class="bar">
<select id="mode"><option value="auto">自动选择</option><option value="raw">本设备解码 · 原画</option><option value="stream">主机转码</option></select>
<select id="ai" hidden><option value="">关闭 AI</option></select><select id="height"><option value="1080">最高 1080p</option><option value="720">最高 720p</option></select><select id="track"></select><button id="close">结束播放</button></div>
<video controls playsinline id="v"></video><input id="seek" type="range" min="0" value="0"><p id="status"></p></section>
<div id="show" hidden><button id="back">‹ 返回列表</button> <select id="season"></select> <strong id="series"></strong></div><h2 id="count"></h2><div id="grid"></div>
<script>
const $=id=>document.getElementById(id),v=$('v'),seek=$('seek'),statusLine=$('status');
let list=[],current,base=0,stream=false;
async function load(key){
 try{
 if(key){let ok=await fetch('/login',{headers:{'X-Key':key}});if(!ok.ok){$('login').hidden=false;$('msg').textContent='访问密钥无效';return}}
 let r=await fetch('/films'); $('login').hidden=r.ok;
 if(!r.ok){$('msg').textContent='请输入主机上的访问密钥，或重新打开分享链接';list=[];render();return}
 let modes=await (await fetch('/modes')).json(),ai=$('ai');
 ai.hidden=!modes.length;
 ai.replaceChildren(new Option('关闭 AI',''));
 if(modes.includes('sr'))ai.add(new Option('AI 超分','sr'));
 if(modes.includes('motion'))ai.add(new Option('AI 补帧','motion'));
 if(modes.length===2)ai.add(new Option('超分 + 补帧','sr+motion'));
 list=await r.json();
 for(let [id,values] of [['genre',list.flatMap(f=>f.meta.genres||[])],['sets',list.map(f=>f.meta.collection).filter(Boolean)]]){
 const el=$(id),prev=el.value;
 el.replaceChildren(el.options[0],...Array.from(new Set(values)).sort().map(x=>new Option(x,x)));
 if(values.includes(prev))el.value=prev;
 el.hidden=!values.length
 }
 $('msg').textContent='';render()
 }catch{$('msg').textContent='主机连接失败，请检查局域网服务'}
}
let opened='';
function detail(f){
 let m=f.meta;
 $('portrait').src='/cover/'+f.id;
 $('movie').textContent=m.name||f.title;
 $('facts').textContent=[m.year,...(m.genres||[]),m.rating?'★ '+m.rating:'',m.collection].filter(Boolean).join(' · ');
 $('plot').textContent=m.plot||'暂无简介';
 $('credits').textContent=[m.directors?.length?'导演 '+m.directors.join('、'):'',m.source,m.source==='TMDB'?'This product uses the TMDB API but is not endorsed or certified by TMDB.':''].filter(Boolean).join(' · ');
 $('people').replaceChildren();
 $('bio').textContent='';
 for(let [index,actor] of (m.cast||[]).entries()){
 let btn=document.createElement('button');btn.textContent=actor.name+(actor.role?' · '+actor.role:'');btn.title='查看本库作品';
 btn.onclick=()=>{$('details').close();$('search').value=actor.name;for(let id of ['genre','sets','type'])$(id).selectedIndex=0;opened='';render()};
 let info=document.createElement('button');info.textContent='资料';info.title=actor.name;
 info.onclick=async()=>{try{
 let r=await fetch('/actor/'+f.id+'/'+index),d=await r.json();
 $('bio').textContent=[actor.name,d.born,d.place,d.text||'主机尚未缓存人物简介',d.source,d.url].filter(Boolean).join(' · ')
 }catch{$('bio').textContent='无法读取演员资料'}};
 $('people').append(btn,info)
 }
 $('details').showModal()
}
$('dismiss').onclick=()=>$('details').close();
$('genre').onchange=$('sets').onchange=()=>{opened='';render()};
$('back').onclick=()=>{opened='';render()};
$('season').onchange=()=>render();
function render(){
 let grid=$('grid');grid.replaceChildren();$('hero').hidden=true;
 let groups=new Map(),rows=[];
 for(let f of list){
 let m=f.meta;
 if($('genre').value&&!(m.genres||[]).includes($('genre').value))continue;
 if($('sets').value&&m.collection!==$('sets').value)continue;
 if(![f.series,f.title,f.original,m.name,m.year,...(m.directors||[]),...(m.cast||[]).map(x=>x.name),...(m.genres||[]),m.collection].join(' ').toLowerCase().includes($('search').value.trim().toLowerCase())||($('type').selectedIndex&&$('type').value!==f.kind))continue;
 if(!f.group){if(!opened)rows.push(f);continue}
 if(!groups.has(f.group))groups.set(f.group,[]);
 groups.get(f.group).push(f);
 }
 if(opened&&!groups.has(opened)){opened='';return render()}
 $('show').hidden=!opened;
 if(opened){
 let eps=groups.get(opened),sn=+$('season').value;
 rows=eps.filter(f=>f.season===sn).sort((a,b)=>a.episode-b.episode);
 $('series').textContent=eps[0].series
 }else{
 for(let eps of groups.values())rows.push({...eps[0],title:eps[0].series,episodes:eps});
 rows.sort((a,b)=>a.title.localeCompare(b.title,'zh-CN',{numeric:true}))
 }
 for(let f of rows){
 let summary=f.episodes?f.kind+' · '+new Set(f.episodes.map(x=>x.season)).size+' 季 · '+f.episodes.length+' 集':f.kind+' · '+f.height+'p · '+f.codec.toUpperCase()+' · '+Math.ceil(f.seconds/60)+' 分钟';
 if(f.meta.rating)summary+=' · ★ '+f.meta.rating;
 let card=document.createElement('button');if(f.poster)card.className='poster';card.innerHTML='<img loading="lazy" alt=""><span></span><small></small>';
 if(!grid.children.length){
 $('hero').hidden=!$('watch').hidden;
 $('art').src='/cover/'+f.id;$('feature').textContent=f.title;
 $('meta').textContent=summary;
 $('begin').textContent=f.episodes?'查看分集':'▶　立即播放';
 $('begin').onclick=()=>card.click()
 }
 card.firstChild.onerror=()=>card.firstChild.style.opacity=.2;
 card.firstChild.src='/cover/'+f.id;card.children[1].textContent=f.title;
 card.lastChild.textContent=summary;
 card.onclick=()=>{
 if(f.episodes){
 opened=f.group;
 $('season').replaceChildren(...Array.from(new Set(f.episodes.map(x=>x.season))).sort((a,b)=>a-b).map(n=>new Option(n?'第 '+n+' 季':'特别篇',n)));
 render();$('show').scrollIntoView();return
 }
 $('hero').hidden=true;current=f;$('title').textContent=f.title;$('watch').hidden=false;
 $('track').replaceChildren(...f.audio.map((a,i)=>new Option('音轨 '+(i+1)+' · '+a,i)));
 seek.max=Math.floor(f.seconds);play(0);$('watch').scrollIntoView()};
 let entry=document.createElement('div');entry.className='entry';entry.append(card);
 if(f.meta.source){let more=document.createElement('button');more.className='more';more.textContent='查看详情';more.onclick=()=>detail(f);entry.append(more)}
 grid.append(entry)
 }
 $('count').textContent=grid.children.length?'影视库 · '+grid.children.length:'暂无匹配影片'
}
function play(t,force=false){
 let m=$('mode').value;
 if(m==='raw')$('ai').value='';
 if($('ai').value)force=true;
 stream=force||m==='stream'||(m==='auto'&&(!/^(h264|vp9|av1)$/.test(current.codec)||!['aac','opus','mp3',undefined].includes(current.audio[0])));
 base=stream?Math.floor(t):0;seek.hidden=!stream||!current.seconds;
 $('height').disabled=!stream;$('track').disabled=!stream||!current.audio.length;
 statusLine.textContent=stream?'主机转码 · 下方进度条可跳转全片':'本设备解码 · 原画';
 v.onerror=null;v.src=stream?'/stream/'+current.id+'?t='+base+'&h='+$('height').value+'&ai='+encodeURIComponent($('ai').value)+'&a='+($('track').value||0):'/raw/'+current.id;
 v.onerror=()=>{if(!stream&&m==='auto')play(t,true);else statusLine.textContent='无法播放，请检查媒体源、主机负载或切换解码方式'};
 if(!stream)v.currentTime=t;
 v.play().catch(()=>{})
}
v.ontimeupdate=()=>{if(stream&&document.activeElement!==seek)seek.value=base+v.currentTime};
seek.onchange=()=>{play(+seek.value,true);seek.blur()};
for(let id of ['mode','height','track','ai'])$(id).onchange=()=>{if(id==='ai')$('mode').value='stream';play(base+v.currentTime,id!=='mode')};
$('close').onclick=()=>{v.onerror=null;v.removeAttribute('src');v.load();$('watch').hidden=true;$('hero').hidden=!$('grid').children.length;current=null};
$('login').onsubmit=e=>{e.preventDefault();load($('key').value.trim());$('key').value=''};
$('refresh').onclick=()=>load();$('search').oninput=$('type').onchange=()=>{opened='';render()};
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!document.fullscreenElement&&!$('watch').hidden)$('close').click()});
let token=location.hash.slice(1);history.replaceState(null,'','/');load(token)
</script></html>"""
