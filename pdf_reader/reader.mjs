import * as pdfjs from './vendor/build/pdf.mjs';
import { EventBus, PDFLinkService, PDFFindController, PDFViewer } from './vendor/web/pdf_viewer.mjs';

pdfjs.GlobalWorkerOptions.workerSrc = new URL('./vendor/build/pdf.worker.mjs', import.meta.url).href;
const el = id => document.getElementById(id);
const send = (type, payload = {}) => window.parent.postMessage({isStreamlitMessage:true, type, ...payload}, '*');
// Keep native values as the PDF.js source of truth; render a themed, keyboard-accessible menu.
const dropdowns = [];
function makeDropdown(select) {
 const wrapper=document.createElement('span');wrapper.className='pdf-select';select.before(wrapper);wrapper.append(select);select.hidden=true;
 const trigger=document.createElement('button');trigger.type='button';trigger.id=`${select.id}-trigger`;trigger.className='pdf-select-trigger';
 trigger.setAttribute('role','combobox');trigger.setAttribute('aria-haspopup','listbox');trigger.setAttribute('aria-expanded','false');
 trigger.setAttribute('aria-label',select.getAttribute('aria-label'));
 const label=document.createElement('span');label.className='pdf-select-label';trigger.append(label);
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
 const path=document.createElementNS(svg.namespaceURI,'path');path.setAttribute('d','m6 9 6 6 6-6');svg.append(path);trigger.append(svg);wrapper.append(trigger);
 const menu=document.createElement('div');menu.id=`${select.id}-listbox`;menu.className='pdf-select-menu';menu.setAttribute('role','listbox');menu.setAttribute('aria-label',select.getAttribute('aria-label'));menu.hidden=true;document.body.append(menu);
 trigger.setAttribute('aria-controls',menu.id);
 let options=[],active=0,typed='',typeTimer=0;
 function position(){
  if(menu.hidden)return;
  const r=trigger.getBoundingClientRect(),margin=8,gap=6;
  const below=window.innerHeight-r.bottom-gap-margin,above=r.top-gap-margin;
  const desired=Math.min(340,options.length*42+12),up=below<Math.min(desired,170)&&above>below;
  menu.style.width=`${Math.min(Math.max(r.width,220),window.innerWidth-margin*2)}px`;
  menu.style.maxHeight=`${Math.max(42,Math.min(desired,up?above:below))}px`;
  menu.style.left=`${Math.max(margin,Math.min(r.left,window.innerWidth-menu.offsetWidth-margin))}px`;
  menu.style.top=`${up?Math.max(margin,r.top-gap-menu.offsetHeight):r.bottom+gap}px`;
 }
 function highlight(index){
  active=Math.max(0,Math.min(options.length-1,index));
  [...menu.children].forEach((node,i)=>node.classList.toggle('active',i===active));
  const node=menu.children[active];if(node){trigger.setAttribute('aria-activedescendant',node.id);node.scrollIntoView({block:'nearest'});}
 }
 function sync(){
  label.textContent=select.selectedOptions[0]?.textContent||'';trigger.disabled=select.disabled;
  trigger.title=label.textContent;
  if(select.disabled)close();
 }
 function close(){menu.hidden=true;trigger.setAttribute('aria-expanded','false');trigger.removeAttribute('aria-activedescendant');typed='';clearTimeout(typeTimer);}
 function choose(index){
  const option=options[index];if(!option)return;
  select.value=option.value;close();select.dispatchEvent(new Event('change',{bubbles:true}));sync();trigger.focus({preventScroll:true});
 }
 function open(){
  if(select.disabled)return;dropdowns.forEach(d=>d.close());
  options=[...select.options].filter(o=>(!o.hidden||o.value===select.value)&&!o.disabled);menu.replaceChildren();
  options.forEach((option,index)=>{
   const item=document.createElement('div');item.className='pdf-select-option';item.id=`${select.id}-option-${index}`;
   item.setAttribute('role','option');item.setAttribute('aria-selected',String(option.value===select.value));item.textContent=option.textContent;
   item.addEventListener('pointermove',()=>highlight(index));item.addEventListener('pointerdown',e=>e.preventDefault());item.addEventListener('click',()=>choose(index));menu.append(item);
  });
  menu.hidden=false;trigger.setAttribute('aria-expanded','true');position();highlight(Math.max(0,options.findIndex(o=>o.value===select.value)));
 }
 trigger.addEventListener('click',()=>menu.hidden?open():close());
 trigger.addEventListener('keydown',event=>{
  const key=event.key;
  if(key==='Escape'){if(!menu.hidden){event.preventDefault();event.stopPropagation();close();}return;}
  if(key==='Tab'){if(!menu.hidden)choose(active);return;}
  if(['ArrowDown','ArrowUp','Home','End','Enter',' '].includes(key)){
   event.preventDefault();
   if(menu.hidden){open();if(key==='Home')highlight(0);else if(key==='End')highlight(options.length-1);return;}
   if(key==='Enter'||key===' ')choose(active);
   else highlight(key==='Home'?0:key==='End'?options.length-1:active+(key==='ArrowDown'?1:-1));
   return;
  }
  if(key.length===1&&!event.ctrlKey&&!event.metaKey&&!event.altKey){
   event.preventDefault();if(menu.hidden)open();clearTimeout(typeTimer);typed+=key.toLocaleLowerCase();
   const match=options.findIndex(o=>o.textContent.toLocaleLowerCase().startsWith(typed));if(match>=0)highlight(match);
   typeTimer=setTimeout(()=>{typed='';},600);
  }
 });
 document.addEventListener('pointerdown',event=>{if(!wrapper.contains(event.target)&&!menu.contains(event.target))close();});
 trigger.addEventListener('blur',()=>close());window.addEventListener('blur',close);window.addEventListener('resize',position);
 document.addEventListener('scroll',event=>{if(!menu.contains(event.target))position();},true);
 select.addEventListener('change',sync);
 new MutationObserver(sync).observe(select,{attributes:true,childList:true,subtree:true,characterData:true});
 const api={sync,close};dropdowns.push(api);sync();return api;
}
['zoom','scrollMode','spreadMode'].forEach(id=>makeDropdown(el(id)));
function syncDropdowns(){dropdowns.forEach(d=>d.sync());}

const bus = new EventBus();
const links = new PDFLinkService({eventBus:bus, externalLinkTarget:2, externalLinkRel:'noopener noreferrer nofollow'});
const find = new PDFFindController({eventBus:bus, linkService:links});
const container = el('viewerContainer');
const viewer = new PDFViewer({container, viewer:el('viewer'), eventBus:bus, linkService:links,
  findController:find, annotationMode:pdfjs.AnnotationMode.ENABLE,
  maxCanvasPixels:8*1024*1024, enableAutoLinking:false});
links.setViewer(viewer);
let currentId = '', loading = null, documentPDF = null, downloadURL = '', filename = 'Naskah.pdf';
let revision = 0, initialized = false, lastHeight = 0, previousWidth = 0, previousHeight = 0;
const controls = ['pageNumber','zoom','zoomOut','zoomIn','rotate','scrollMode','spreadMode','searchInput','findPrev','findNext'];
function status(text, error=false){ el('status').textContent=text; el('status').classList.toggle('error',error); }
function resize(){
  let viewportHeight = 900;
  try { viewportHeight = window.parent.innerHeight; } catch (_) { /* Isolated iframe fallback. */ }
  const chrome = [...document.querySelectorAll('.toolbar')].reduce((sum,node)=>sum+node.offsetHeight,0)+el('status').offsetHeight+2;
  const stageHeight = el('reader').classList.contains('expanded') ? 820 : Math.round(Math.max(280,Math.min(530,viewportHeight*.92-80-chrome)));
  el('stage').style.height = `${stageHeight}px`;
  const h = document.body.scrollHeight + 2;
  if(h !== lastHeight){ lastHeight=h; send('streamlit:setFrameHeight',{height:h}); }
  const w = container.clientWidth;
  if(w>0 && (w!==previousWidth || stageHeight!==previousHeight) && initialized){
    previousWidth=w;previousHeight=stageHeight;
    const number=viewer.currentPageNumber;
    if(zoomMode==='page-fit')fitScreen();
    else if(zoomMode==='page-width'){viewer.currentScaleValue='page-width';viewer.scrollPageIntoView({pageNumber:number});}
    viewer.update();
  }
}
let filterMode='all', filterArgs={}, filteredPages=[], selectionSignature='';
let zoomMode='page-fit', fitRevision=0, settingFit=false, wheelTime=0;
function allowedPages(){return filterMode==='all'?null:filteredPages;}
function groupStart(n){
 if(viewer.spreadMode===2)return n===1?1:n-n%2;
 return n;
}
function groupPages(n){
 const start=groupStart(n);
 if(viewer.spreadMode===0||(viewer.spreadMode===2&&start===1))return [start];
 return [start,start+1].filter(p=>p<=documentPDF.numPages);
}
function starts(){
 const pages=allowedPages()||Array.from({length:documentPDF.numPages},(_,i)=>i+1);
 return [...new Set(pages.map(groupStart))];
}
function previewStatus(){
 if(!documentPDF)return;
 const detail=filterMode==='all'?'PDF lengkap':`${filterMode==='color'?'Halaman warna':'Halaman hitam putih'} · ${filteredPages.length} halaman pratinjau · posisi mengikuti buku asli`;
 status(`${documentPDF.numPages} halaman PDF asli · ${detail} · Tampilan tidak mengubah file atau harga.`);
}
function navigation(){
 if(!documentPDF)return;
 const allowed=allowedPages(), current=viewer.currentPageNumber;
 el('pageNumber').value=allowed&&!allowed.includes(current)
   ? (groupPages(current).find(n=>allowed.includes(n))||current) : current;
 const list=starts(), index=list.indexOf(groupStart(viewer.currentPageNumber));
 el('prev').disabled=index<=0;el('next').disabled=index<0||index>=list.length-1;
}
function lockFit(){container.classList.toggle('fit-locked',viewer.scrollMode===3&&zoomMode==='page-fit');}
async function fitScreen(){
 if(!initialized||zoomMode!=='page-fit')return;
 const token=++fitRevision,n=viewer.currentPageNumber,doc=documentPDF;
 try{
  const pages=await Promise.all(groupPages(n).map(p=>doc.getPage(p)));
  if(token!==fitRevision||doc!==documentPDF||zoomMode!=='page-fit')return;
  const sizes=pages.map(p=>p.getViewport({scale:96/72,rotation:(p.rotate+viewer.pagesRotation)%360}));
  let width=sizes.reduce((sum,v)=>sum+v.width,0),height=Math.max(...sizes.map(v=>v.height));
  if(viewer.spreadMode===2&&sizes.length===1)width*=2;
  const scale=Math.min((container.clientWidth-32-(sizes.length>1?8:0))/width,(container.clientHeight-28)/height);
  if(scale<=0)return;
  settingFit=true;viewer.currentScale=scale;settingFit=false;
  el('zoom').value='page-fit';syncDropdowns();lockFit();scheduleBookSlots();
  viewer.scrollPageIntoView({pageNumber:n});
  if(viewer.scrollMode===3){container.scrollTop=0;container.scrollLeft=0;}viewer.update();
 }catch(error){settingFit=false;if(doc===documentPDF)status('Pratinjau belum dapat disesuaikan ke layar. Coba halaman lain.',true);}
}
function go(n){
 if(!initialized)return;
 let page=Math.max(1,Math.min(documentPDF.numPages,Math.trunc(Number(n))||1));
 const allowed=allowedPages();
 if(allowed&&!allowed.includes(page))page=allowed.find(p=>p>=page)||allowed.at(-1);
 if(!page)return;
 viewer.scrollPageIntoView({pageNumber:page});navigation();fitScreen();
}
function step(direction){
 if(!initialized)return;
 const list=starts(),i=list.indexOf(groupStart(viewer.currentPageNumber));
 go(list[Math.max(0,Math.min(list.length-1,i+direction))]);
}
el('prev').onclick=()=>step(-1);el('next').onclick=()=>step(1);
function maskPages(){
 const allowed=allowedPages();
 document.querySelectorAll('#viewer .page').forEach(page=>{
  const excluded=!!allowed&&!allowed.includes(Number(page.dataset.pageNumber));
  page.classList.toggle('preview-excluded',excluded);
  page.inert=excluded;
  if(excluded)page.setAttribute('aria-hidden','true');else page.removeAttribute('aria-hidden');
 });
}
function bookSlots(){
 maskPages();
 if(viewer.spreadMode!==2)return;
 document.querySelectorAll('#viewer .spread').forEach(spread=>{
  const page=spread.querySelector('.page');if(page)spread.style.setProperty('--page-slot',`${page.getBoundingClientRect().width}px`);
 });
}
let bookFrame=0;
function scheduleBookSlots(){maskPages();cancelAnimationFrame(bookFrame);bookFrame=requestAnimationFrame(bookSlots);}
new MutationObserver(scheduleBookSlots).observe(el('viewer'),{childList:true,subtree:true});
function spreadStyle(){
 el('viewer').classList.toggle('book-spreads',viewer.spreadMode===2);
}
function updateFilterArgs(args){
 filterArgs=args;
 const available=Array.isArray(args.color_pages)&&Array.isArray(args.bw_pages);
 el('previewFilters').hidden=!available;
 el('filterColor').disabled=!available||!args.color_pages.length;
 el('filterBW').disabled=!available||!args.bw_pages.length;
 el('filterNote').textContent=args.duplex?'Ganjil kanan · genap kiri · termasuk sisi sebaliknya':'Ganjil kanan · genap kiri · cetak satu sisi';
 const signature=JSON.stringify([args.color_pages,args.bw_pages,args.duplex]);
 if(signature!==selectionSignature){selectionSignature=signature;if(initialized)applyFilter(filterMode);}
}
function applyFilter(mode){
 if(!initialized)return;
 const source=mode==='color'?filterArgs.color_pages:filterArgs.bw_pages;
 if(mode!=='all'&&(!Array.isArray(source)||!source.length))mode='all';
 filterMode=mode;
 const selected=mode==='all'?[]:source.filter(n=>Number.isInteger(n)&&n>=1&&n<=documentPDF.numPages);
 const pages=new Set(selected);
 if(filterArgs.duplex)for(const n of selected){const pair=n%2?n+1:n-1;if(pair>=1&&pair<=documentPDF.numPages)pages.add(pair);}
 filteredPages=[...pages].sort((a,b)=>a-b);
 if(mode!=='all'&&!filteredPages.length){filterMode='all';mode='all';}
 el('filterAll').setAttribute('aria-pressed',String(mode==='all'));
 el('filterColor').setAttribute('aria-pressed',String(mode==='color'));
 el('filterBW').setAttribute('aria-pressed',String(mode==='bw'));
 viewer.scrollMode=3;el('scrollMode').value='3';
 viewer.spreadMode=2;el('spreadMode').value=String(viewer.spreadMode);
 el('scrollMode').disabled=mode!=='all';el('spreadMode').disabled=mode!=='all';
 spreadStyle();zoomMode='page-fit';syncDropdowns();lockFit();
 go(mode==='all'?viewer.currentPageNumber:filteredPages[0]);maskPages();previewStatus();resize();
}
el('filterAll').onclick=()=>applyFilter('all');el('filterColor').onclick=()=>applyFilter('color');el('filterBW').onclick=()=>applyFilter('bw');
el('spreadMode').onchange=()=>{
 const n=viewer.currentPageNumber;viewer.spreadMode=Number(el('spreadMode').value);
 spreadStyle();zoomMode='page-fit';go(n);navigation();
};
el('pageNumber').onchange=()=>go(el('pageNumber').value);
el('pageNumber').onkeydown=e=>{if(e.key==='Enter'){go(el('pageNumber').value);e.preventDefault();}};
el('zoom').onchange=()=>{
 if(el('zoom').value==='custom')return;
 zoomMode=el('zoom').value;lockFit();
 if(zoomMode==='page-fit')fitScreen();else viewer.currentScaleValue=zoomMode;
};
function zoomBy(multiplier){zoomMode='custom';lockFit();viewer.currentScale=Math.max(.1,Math.min(4,viewer.currentScale*multiplier));}
el('zoomOut').onclick=()=>zoomBy(1/1.2);el('zoomIn').onclick=()=>zoomBy(1.2);
el('rotate').onclick=()=>{viewer.pagesRotation=(viewer.pagesRotation+90)%360;fitScreen();};
el('scrollMode').onchange=()=>{
 const n=viewer.currentPageNumber;viewer.scrollMode=Number(el('scrollMode').value);
 if(viewer.scrollMode===3)zoomMode='page-fit';lockFit();scheduleBookSlots();go(n);
};
container.addEventListener('wheel',e=>{
 if(viewer.scrollMode!==3||zoomMode!=='page-fit'||e.ctrlKey||e.metaKey)return;
 e.preventDefault();if(!e.deltaY)return;
 const now=performance.now();if(now-wheelTime<350)return;wheelTime=now;step(e.deltaY>0?1:-1);
},{passive:false});
el('expand').onclick=()=>{
 const expanded=el('reader').classList.toggle('expanded');
 el('expand').textContent=expanded?'Ringkas panel':'Perbesar panel';resize();
};
el('download').onclick=()=>{if(downloadURL){const a=document.createElement('a');a.href=downloadURL;a.download=filename;a.click();}};
function search(type='',previous=false){
 if(!initialized)return;
 if(filterMode!=='all'){applyFilter('all');el('findStatus').textContent='Pencarian pada PDF lengkap.';}
 bus.dispatch('find',{source:window,type,query:el('searchInput').value,phraseSearch:true,
  caseSensitive:false,entireWord:false,highlightAll:true,findPrevious:previous,matchDiacritics:false});
 if(!el('searchInput').value)el('findStatus').textContent='Teks dapat diseleksi.';
}
el('searchInput').oninput=()=>search();
el('searchInput').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();search('again',e.shiftKey);}};
el('findPrev').onclick=()=>search('again',true);el('findNext').onclick=()=>search('again');
container.addEventListener('keydown',e=>{
 if(['INPUT','TEXTAREA','SELECT'].includes(e.target.tagName))return;
 if(e.key==='PageDown'){e.preventDefault();step(1);}
 if(e.key==='PageUp'){e.preventDefault();step(-1);}
 if(e.key==='ArrowRight'){e.preventDefault();step(1);}
 if(e.key==='ArrowLeft'){e.preventDefault();step(-1);}
 if(e.key==='Home'&&e.ctrlKey){e.preventDefault();go(1);}
 if(e.key==='End'&&e.ctrlKey){e.preventDefault();go(documentPDF.numPages);}
});
bus.on('pagesinit',()=>{
 initialized=true;viewer.scrollMode=3;viewer.spreadMode=2;spreadStyle();zoomMode='page-fit';
 controls.forEach(id=>el(id).disabled=false);syncDropdowns();navigation();resize();
 applyFilter('all');fitScreen();previewStatus();
});
bus.on('pagechanging',()=>{
 const allowed=allowedPages();
 if(allowed&&!groupPages(viewer.currentPageNumber).some(n=>allowed.includes(n))){go(viewer.currentPageNumber);return;}
 maskPages();
 navigation();scheduleBookSlots();if(viewer.scrollMode===3)fitScreen();
});
bus.on('scalechanging',({scale,presetValue})=>{
 scheduleBookSlots();
 if(settingFit||zoomMode==='page-fit'){el('zoom').value='page-fit';syncDropdowns();return;}
 const value=presetValue||String(scale);
 if([...el('zoom').options].some(o=>o.value===value))el('zoom').value=value;
 else{const option=el('zoom').querySelector('[value="custom"]');option.textContent=`${Math.round(scale*100)}%`;el('zoom').value='custom';}
 syncDropdowns();
});
bus.on('updatefindmatchescount',({matchesCount})=>{
 el('findStatus').textContent=matchesCount.total?`${matchesCount.current} / ${matchesCount.total} hasil`:'Belum ada hasil';
});
bus.on('updatefindcontrolstate',({state})=>{
 if(state===1)el('findStatus').textContent='Tidak ditemukan';
 if(state===3)el('findStatus').textContent='Mencari…';
});
bus.on('pagerendered',({error})=>{if(error)status('Sebagian halaman gagal dirender. Unduh PDF asli untuk diperiksa.',true);});

async function open(args){
 if(!args.pdf_base64)return;
 if(args.document_id===currentId){updateFilterArgs(args);return;}
 currentId=args.document_id;const token=++revision;initialized=false;filterMode='all';filteredPages=[];zoomMode='page-fit';
 updateFilterArgs(args);
 controls.forEach(id=>el(id).disabled=true);el('prev').disabled=el('next').disabled=true;
 el('pageNumber').value=1;el('pageCount').textContent='/ —';el('searchInput').value='';el('findStatus').textContent='Teks dapat diseleksi.';
 el('scrollMode').value='3';viewer.scrollMode=3;el('spreadMode').value='2';viewer.spreadMode=2;spreadStyle();el('zoom').value='page-fit';syncDropdowns();
 filename=args.filename||'Naskah.pdf';el('filename').textContent=filename;el('filename').title=filename;
 status('Memuat seluruh dokumen…');
 try{
  const old=loading;loading=null;documentPDF=null;
  viewer.setDocument(null);links.setDocument(null);
  if(old)await old.destroy();if(token!==revision)return;
  if(downloadURL)URL.revokeObjectURL(downloadURL);
  const binary=atob(args.pdf_base64);const bytes=Uint8Array.from(binary,c=>c.charCodeAt(0));
  downloadURL=URL.createObjectURL(new Blob([bytes],{type:'application/pdf'}));el('download').disabled=false;
  const base=new URL('./vendor/',import.meta.url).href;
  const task=loading=pdfjs.getDocument({data:bytes,cMapUrl:base+'cmaps/',cMapPacked:true,
    standardFontDataUrl:base+'standard_fonts/',wasmUrl:base+'wasm/',iccUrl:base+'iccs/',
    isEvalSupported:false,enableXfa:false});
  task.onPassword=()=>{status('PDF terkunci. Buka proteksi pada salinan PDF sebelum diunggah.',true);task.destroy();};
  const pdf=await task.promise;
  if(token!==revision){await task.destroy();return;}
  documentPDF=pdf;el('pageCount').textContent=`/ ${pdf.numPages}`;el('pageNumber').max=pdf.numPages;
  links.setDocument(pdf);viewer.setDocument(pdf);
 }catch(error){if(token===revision)status(`PDF belum dapat ditampilkan: ${error.message||error}. Unduh PDF asli untuk diperiksa.`,true);}
}
window.addEventListener('message',e=>{if(e.source===window.parent&&e.data?.type==='streamlit:render')open(e.data.args||{});});
new ResizeObserver(resize).observe(document.body);
new ResizeObserver(resize).observe(container);
window.addEventListener('pagehide',()=>{if(downloadURL)URL.revokeObjectURL(downloadURL);});
try {window.parent.addEventListener('resize',resize);} catch (_) {window.addEventListener('resize',resize);}
send('streamlit:componentReady',{apiVersion:1});resize();
