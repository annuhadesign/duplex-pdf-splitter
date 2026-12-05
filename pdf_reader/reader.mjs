import * as pdfjs from './vendor/build/pdf.mjs';
import { EventBus, PDFLinkService, PDFFindController, PDFViewer } from './vendor/web/pdf_viewer.mjs';

pdfjs.GlobalWorkerOptions.workerSrc = new URL('./vendor/build/pdf.worker.mjs', import.meta.url).href;
const el = id => document.getElementById(id);
const send = (type, payload = {}) => window.parent.postMessage({isStreamlitMessage:true, type, ...payload}, '*');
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
    if(['page-width','page-fit'].includes(viewer.currentScaleValue)) {viewer.currentScaleValue=viewer.currentScaleValue;viewer.scrollPageIntoView({pageNumber:number});}
    viewer.update();
  }
}
function navigation(){
  if(!documentPDF)return;
  el('pageNumber').value=viewer.currentPageNumber;
  el('prev').disabled=viewer.currentPageNumber<=1;
  const n=viewer.currentPageNumber;const start=n===1?1:n-n%2;
  el('next').disabled=viewer.spreadMode===2?(n===1?documentPDF.numPages===1:start+1>=documentPDF.numPages):n>=documentPDF.numPages;
}
function go(n){
  if(!initialized)return;
  const page=Math.max(1,Math.min(documentPDF.numPages,Math.trunc(Number(n))||1));
  viewer.scrollPageIntoView({pageNumber:page});navigation();
}
function step(direction){
 const n=viewer.currentPageNumber;
 if(viewer.spreadMode!==2){go(n+direction);return;}
 const start=n===1?1:n-n%2;
 go(direction>0?(start===1?2:start+2):(start<=2?1:start-2));
}
el('prev').onclick=()=>step(-1);
el('next').onclick=()=>step(1);
function bookSlots(){
 if(viewer.spreadMode!==2)return;
 document.querySelectorAll('#viewer .spread').forEach(spread=>{
  const page=spread.querySelector('.page');if(page)spread.style.setProperty('--page-slot',`${page.getBoundingClientRect().width}px`);
 });
}
let bookFrame=0;
function scheduleBookSlots(){cancelAnimationFrame(bookFrame);bookFrame=requestAnimationFrame(bookSlots);}
new MutationObserver(scheduleBookSlots).observe(el('viewer'),{childList:true,subtree:true});
el('spreadMode').onchange=()=>{
 const n=viewer.currentPageNumber;
 viewer.spreadMode=Number(el('spreadMode').value);
 el('viewer').classList.toggle('book-spreads',viewer.spreadMode===2);
 viewer.currentScaleValue='page-fit';scheduleBookSlots();go(n);navigation();
};
el('pageNumber').onchange=()=>go(el('pageNumber').value);
el('pageNumber').onkeydown=e=>{if(e.key==='Enter'){go(el('pageNumber').value);e.preventDefault();}};
el('zoom').onchange=()=>{if(el('zoom').value!=='custom'){const n=viewer.currentPageNumber;viewer.currentScaleValue=el('zoom').value;if(['page-fit','page-width'].includes(el('zoom').value))go(n);}};
function zoomBy(multiplier){viewer.currentScale=Math.max(.25,Math.min(4,viewer.currentScale*multiplier));}
el('zoomOut').onclick=()=>zoomBy(1/1.2);el('zoomIn').onclick=()=>zoomBy(1.2);
el('rotate').onclick=()=>{viewer.pagesRotation=(viewer.pagesRotation+90)%360;};
el('scrollMode').onchange=()=>{viewer.scrollMode=Number(el('scrollMode').value);scheduleBookSlots();};
el('expand').onclick=()=>{
 const expanded=el('reader').classList.toggle('expanded');
 el('expand').textContent=expanded?'Ringkas panel':'Perbesar panel';resize();
};
el('download').onclick=()=>{if(downloadURL){const a=document.createElement('a');a.href=downloadURL;a.download=filename;a.click();}};
function search(type='',previous=false){
 if(!initialized)return;
 bus.dispatch('find',{source:window,type,query:el('searchInput').value,phraseSearch:true,
  caseSensitive:false,entireWord:false,highlightAll:true,findPrevious:previous,matchDiacritics:false});
 if(!el('searchInput').value)el('findStatus').textContent='Teks dapat diseleksi.';
}
el('searchInput').oninput=()=>search();
el('searchInput').onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();search('again',e.shiftKey);}};
el('findPrev').onclick=()=>search('again',true);el('findNext').onclick=()=>search('again');
container.addEventListener('keydown',e=>{
 if(['INPUT','TEXTAREA','SELECT'].includes(e.target.tagName))return;
 if(e.key==='ArrowRight'){e.preventDefault();step(1);}
 if(e.key==='ArrowLeft'){e.preventDefault();step(-1);}
 if(e.key==='Home'&&e.ctrlKey){e.preventDefault();go(1);}
 if(e.key==='End'&&e.ctrlKey){e.preventDefault();go(documentPDF.numPages);}
});
bus.on('pagesinit',()=>{
 initialized=true; viewer.currentScaleValue='page-fit';
 controls.forEach(id=>el(id).disabled=false);navigation();resize();
 status(`${documentPDF.numPages} halaman · PDF asli · Putar dan zoom hanya mengubah tampilan.`);
});
bus.on('pagechanging',()=>{navigation();scheduleBookSlots();});
bus.on('scalechanging',({scale,presetValue})=>{
 scheduleBookSlots();
 const value=presetValue||String(scale);
 if([...el('zoom').options].some(o=>o.value===value))el('zoom').value=value;
 else{const option=el('zoom').querySelector('[value="custom"]');option.textContent=`${Math.round(scale*100)}%`;el('zoom').value='custom';}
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
 if(!args.pdf_base64 || args.document_id===currentId)return;
 currentId=args.document_id;const token=++revision;initialized=false;
 controls.forEach(id=>el(id).disabled=true);el('prev').disabled=el('next').disabled=true;
 el('pageNumber').value=1;el('pageCount').textContent='/ —';el('searchInput').value='';el('findStatus').textContent='Teks dapat diseleksi.';
 el('scrollMode').value='0';viewer.scrollMode=0;el('spreadMode').value='0';viewer.spreadMode=0;el('viewer').classList.remove('book-spreads');el('zoom').value='page-fit';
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
