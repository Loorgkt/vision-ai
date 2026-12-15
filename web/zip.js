'use strict';
// Minimal uncompressed ZIP writer: UTF-8 names, CRC-32, no code execution.
window.VisionZip = (() => {
 const table=Array.from({length:256},(_,i)=>{let c=i;for(let n=0;n<8;n++)c=(c&1)?(0xedb88320^(c>>>1)):(c>>>1);return c>>>0;});
 function crc32(bytes){let crc=0xffffffff;for(const byte of bytes)crc=table[(crc^byte)&255]^(crc>>>8);return (crc^0xffffffff)>>>0;}
 function header(size){return new DataView(new ArrayBuffer(size));}
 function u16(view,offset,value){view.setUint16(offset,value,true);}
 function u32(view,offset,value){view.setUint32(offset,value,true);}
 function valid(path){return typeof path==='string' && path.length>0 && path.length<=160 && !path.startsWith('/') && !path.endsWith('/') && !/[\\\x00-\x1f\x7f:]/.test(path) && path.split('/').every(x=>x && x!=='.' && x!=='..' && !x.startsWith('.git'));}
 function create(files){
  if(!Array.isArray(files)||files.length>40)throw new Error('Недопустимое количество файлов.');
  const encoder=new TextEncoder(),parts=[],directory=[],names=new Set();let offset=0,total=0;
  for(const file of files){
   if(!file||!valid(file.path)||typeof file.content!=='string'||names.has(file.path))throw new Error('Недопустимый или повторяющийся путь файла.');
   names.add(file.path);const name=encoder.encode(file.path),data=encoder.encode(file.content),crc=crc32(data);total+=data.length;
   if(total>1200000)throw new Error('Файлы слишком велики для ZIP в браузере.');
   const local=header(30);u32(local,0,0x04034b50);u16(local,4,20);u16(local,6,0x800);u16(local,8,0);u16(local,10,0);u16(local,12,33);u32(local,14,crc);u32(local,18,data.length);u32(local,22,data.length);u16(local,26,name.length);u16(local,28,0);
   const central=header(46);u32(central,0,0x02014b50);u16(central,4,20);u16(central,6,20);u16(central,8,0x800);u16(central,10,0);u16(central,12,0);u16(central,14,33);u32(central,16,crc);u32(central,20,data.length);u32(central,24,data.length);u16(central,28,name.length);u16(central,30,0);u16(central,32,0);u16(central,34,0);u16(central,36,0);u32(central,38,0);u32(central,42,offset);
   parts.push(local.buffer,name,data);directory.push(central.buffer,name);offset+=30+name.length+data.length;
  }
  const directorySize=directory.reduce((sum,part)=>sum+part.byteLength,0),end=header(22);u32(end,0,0x06054b50);u16(end,4,0);u16(end,6,0);u16(end,8,files.length);u16(end,10,files.length);u32(end,12,directorySize);u32(end,16,offset);u16(end,20,0);
  return new Blob([...parts,...directory,end.buffer],{type:'application/zip'});
 }
 return Object.freeze({create});
})();
