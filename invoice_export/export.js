(() => {
 const el=id=>document.getElementById(id);
 let model=null, fullDocument='', revision=0, signature='', pending=null, lastHeight=0;
 const embedded=!window.LITNUS_INVOICE;
 const send=(type,payload={})=>window.parent.postMessage({isStreamlitMessage:true,type,...payload},'*');
 function resize(){
  const width=el('previewShell').clientWidth;
  const scale=Math.min(1,width/900);
  el('previewScale').style.transform=`scale(${scale})`;
  el('previewShell').style.height=`${Math.ceil(el('paper').scrollHeight*scale)+2}px`;
  const height=document.body.scrollHeight+4;
  if(embedded&&height!==lastHeight){lastHeight=height;send('streamlit:setFrameHeight',{height});}
 }
 function message(text,error=false){el('message').textContent=text;el('message').classList.toggle('error',error);resize();}
 function render(args){
  const next=JSON.stringify(args.model);
  if(!args.model||signature===next)return;
  signature=next;revision++;pending=null;model=args.model;fullDocument=args.document||'';
  el('paper').innerHTML=model.markup;
  el('downloadName').textContent=`Nama unduhan: ${model.filename}.html / .png`;
  for(const id of ['html','png','copyImage'])el(id).disabled=false;
  message('HTML dapat dibuka tanpa internet. PNG dan gambar salinan memuat seluruh nota.');resize();
 }
 function download(blob,name){
  const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),30000);
 }
 el('html').onclick=()=>{
  const html=fullDocument||'<!doctype html>\n'+document.documentElement.outerHTML;
  download(new Blob([html],{type:'text/html;charset=utf-8'}),model.filename+'.html');message('HTML siap diunduh.');
 };
 async function capture(token){
  await document.fonts.ready;
  const holder=document.createElement('div');holder.style.cssText='position:fixed;left:-10000px;top:0;width:900px;pointer-events:none;background:white;';
  const clone=el('paper').cloneNode(true);clone.id='exportPaper';holder.append(clone);document.body.append(holder);
  try{
   const height=clone.scrollHeight;
   if(height>20000)throw new Error('Nota terlalu panjang untuk gambar. Gunakan unduhan HTML.');
   const scale=Math.min(2,Math.sqrt(16000000/(900*height)));
   const canvas=await html2canvas(clone,{backgroundColor:'#ffffff',scale,width:900,height,
    windowWidth:1000,windowHeight:height+40,scrollX:0,scrollY:0,logging:false,
    onclone:doc=>{doc.getElementById('exportPaper').parentElement.style.left='0px';}});
   if(token!==revision)throw new Error('Data nota berubah. Ulangi ekspor untuk memakai data terbaru.');
   return await new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(new Error('Gambar gagal dibuat.')),'image/png'));
  }finally{holder.remove();resize();}
 }
 function png(){
  const token=revision;
  if(!pending){pending=capture(token).catch(err=>{if(token===revision)pending=null;throw err;});}
  return pending;
 }
 el('png').onclick=async()=>{
  const token=revision,name=model.filename;message('Menyiapkan gambar seluruh nota…');
  try{const blob=await png();if(token!==revision)throw new Error('Data berubah; ulangi unduhan.');download(blob,name+'.png');message('PNG seluruh nota siap diunduh.');}
  catch(e){message(e.message||'Gambar gagal dibuat. Gunakan unduhan HTML.',true);}
 };
 el('copyImage').onclick=async()=>{
  if(!navigator.clipboard?.write||!window.ClipboardItem){message('Browser ini belum mendukung salin gambar. Gunakan Unduh PNG.',true);return;}
  const token=revision;message('Menyiapkan gambar untuk disalin…');
  try{
   // Supply a promise immediately so the browser retains the click's activation.
   const blob=png();blob.catch(()=>{});
   await navigator.clipboard.write([new ClipboardItem({'image/png':blob})]);
   if(token===revision)message('Gambar nota berhasil disalin. Tempel ke WhatsApp atau aplikasi lain.');
  }catch(e){message('Gambar belum tersalin. Izinkan akses clipboard atau gunakan Unduh PNG.',true);}
 };
 window.addEventListener('message',e=>{if(embedded&&e.source===window.parent&&e.data?.type==='streamlit:render')render(e.data.args||{});});
 new ResizeObserver(resize).observe(el('paper'));new ResizeObserver(resize).observe(document.body);
 window.addEventListener('resize',resize);
 if(window.LITNUS_INVOICE)render({model:window.LITNUS_INVOICE});
 else send('streamlit:componentReady',{apiVersion:1});
})();
