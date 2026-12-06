// Render only closed tool notices from the already loaded task audit window.
const label=/^[a-z][a-z0-9_-]{0,31}$/;
const toolName=/^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$/;
const MAX_ROWS=200;

export function toolActivity(events){
  const markers=[];
  let invalid=0;
  for(const event of events.slice(-MAX_ROWS)){
    if(event?.kind!=='tool_hook_notice')continue;
    const data=event.payload;
    if(!Number.isSafeInteger(event.seq)||event.seq<1||!data||typeof data!=='object'||Array.isArray(data)
        ||typeof data.name!=='string'||!label.test(data.name)
        ||typeof data.tool!=='string'||data.tool.length>64||!toolName.test(data.tool)){
      invalid++;
      continue;
    }
    // Do not display extension names, raw fields, result bodies, or authority.
    // Only the two exact schemas and closed outcomes are accepted.
    const size=Object.keys(data).length;
    if(data.phase==='before_tool'&&size===3&&Object.hasOwn(data,'phase')&&Object.hasOwn(data,'name')
        &&Object.hasOwn(data,'tool')){
      markers.push({seq:event.seq,tool:data.tool,state:'Dispatch recorded'});
    }else if(data.phase==='after_tool'&&size===4&&Object.hasOwn(data,'phase')&&Object.hasOwn(data,'name')
        &&Object.hasOwn(data,'tool')&&Object.hasOwn(data,'status')&&(data.status==='ok'||data.status==='error')){
      markers.push({seq:event.seq,tool:data.tool,state:data.status==='ok'?'Result recorded: OK':'Result recorded: error'});
    }else{
      invalid++;
    }
  }
  return {markers,invalid};
}
