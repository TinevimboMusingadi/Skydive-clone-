import React from 'react';
import {createRoot} from 'react-dom/client';
import {Excalidraw,convertToExcalidrawElements as convert,serializeAsJSON,CaptureUpdateAction} from '@excalidraw/excalidraw';
import '@excalidraw/excalidraw/index.css';

const token=location.hash.slice(1);
const post=async (name,data={})=>{
  const r=await fetch('/'+name,{method:'POST',headers:{'X-Relay':token},body:JSON.stringify(data)});
  if(!r.ok) throw Error('Relay disconnected');
  return r.json();
};
const fills={green:'#96f2d7',blue:'#a5d8ff',purple:'#d0bfff',orange:'#ffd8a8',pink:'#fcc2d7'};
const ink='#172b46';
const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const live=api=>api.getSceneElements().filter(e=>!e.isDeleted);
function evidence(api){
  return live(api).slice(0,100).map(({type,text,x,y,width,height,backgroundColor})=>({
    type,text:text?.slice(0,150),x:Math.round(x),y:Math.round(y),width:Math.round(width),height:Math.round(height),backgroundColor
  }));
}
function node(label,x,y,color){
  return {type:'rectangle',x,y,width:248,height:100,strokeColor:ink,strokeWidth:2,
    roundness:{type:3},backgroundColor:fills[color]||fills.blue,fillStyle:'solid',
    label:{text:label.slice(0,44),strokeColor:ink,fontSize:23,textAlign:'center',verticalAlign:'middle'}};
}
const arrow=(x,y,dx,dy)=>({type:'arrow',x,y,points:[[0,0],[dx,dy]],strokeColor:ink,strokeWidth:3});
const text=(s,x,y,size,color)=>({type:'text',text:s.slice(0,64),x,y,fontSize:size,strokeColor:color});
async function perform(api,p){
  const add=async e=>{
    api.updateScene({elements:[...live(api),...convert([e])],captureUpdate:CaptureUpdateAction.IMMEDIATELY});
    await wait(290);
  };
  const boxes=()=>live(api).filter(e=>e.type==='rectangle').sort((a,b)=>Math.abs(a.y-b.y)>60?a.y-b.y:a.x-b.x);
  const {action,labels=[],title='',index=1,color='green'}=p;
  const list=boxes();
  if(action==='flow'){
    if(live(api).length)throw Error('Use an empty board to start a new diagram.');
    if(labels.length!==3)throw Error('Give me three steps for the flow.');
    const x=Math.round((api.getAppState().width-956)/2);
    await document.fonts.load('45px Excalifont').catch(()=>{});
    await add(text(title||'Workflow',x,108,45,ink));
    await add({type:'line',x,y:173,points:[[0,0],[230,0]],strokeWidth:4,strokeColor:'#7455d9'});
    for(let j=0;j<3;j++)await add(node(labels[j],x+j*354,231,['blue','purple','orange'][j]));
  }else if(action==='connect'){
    if(list.length<3)throw Error('I need three boxes first.');
    for(let j=0;j<2;j++){
      const b=list[j],end=list[j+1];
      await add(arrow(b.x+b.width+10,b.y+b.height/2,end.x-b.x-b.width-20,end.y-b.y));
    }
  }else if(action==='branch'){
    const b=list[index-1];if(!b)throw Error('Which box should I branch from?');
    await add(arrow(b.x+124,b.y+109,0,77));
    await add(node(labels[0]||'Ask',b.x,b.y+196,'pink'));
    if(title)await add(text(title,b.x+150,b.y+133,20,'#a61e4d'));
  }else if(action==='edit'){
    const b=list[index-1];if(!b)throw Error('I could not find that box.');
    const t=live(api).find(e=>e.containerId===b.id&&e.type==='text');
    const replaced=convert([node(labels[0]||t?.text||'Step',b.x,b.y,color)]);
    api.updateScene({elements:[...live(api).filter(e=>e!==b&&e!==t),...replaced],captureUpdate:CaptureUpdateAction.IMMEDIATELY});
  }else if(action==='note'){
    const msg=labels[0]||title;
    await add(text(msg,Math.max(25,api.getAppState().width/2-msg.length*6.2),558,24,'#6741d9'));
  }else if(action==='save'){
    await post('export',{scene:serializeAsJSON(live(api),api.getAppState(),api.getFiles(),'local')});
  }
}
let active=false;
async function attach(api){
  if(active)return;active=true;
  let previous='';
  for(;;){
    try{
      const summary=evidence(api), key=JSON.stringify(summary);
      const p=await post('tick',key===previous?{}:{summary});previous=key;
      if(p.action){
        try{
          await perform(api,p);
          await post('ack',{id:p.id,summary:evidence(api)});
        }catch(e){await post('ack',{id:p.id,error:e.message});}
      }
    }catch{await wait(700)}
    await wait(140);
  }
}
createRoot(document.getElementById('root')).render(<Excalidraw excalidrawAPI={attach}
  initialData={{appState:{viewBackgroundColor:'#faf9f6',gridSize:20,gridModeEnabled:true}}}
  UIOptions={{canvasActions:{loadScene:true,saveToActiveFile:true}}}/>);
