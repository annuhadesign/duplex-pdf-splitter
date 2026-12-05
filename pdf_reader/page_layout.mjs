// Compact selected pages in reading order, preserving original left/right parity.
export function previewSpreads(pages) {
 const sorted=[...new Set(pages)].filter(n=>Number.isInteger(n)&&n>0).sort((a,b)=>a-b);
 const spreads=[];
 for(const n of sorted){
  if(n%2){
   const last=spreads.at(-1);
   if(last&&last[0]!==null&&last[1]===null)last[1]=n;
   else spreads.push([null,n]);
  }else spreads.push([n,null]);
 }
 return spreads;
}
