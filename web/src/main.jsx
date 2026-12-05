import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';

const STARTER=JSON.stringify([
  {label:'part-a',prompt:'Write the first child artifact.',profile:'worker',scopes:['files:read','files:write'],output:'output.txt'},
  {label:'part-b',prompt:'Write the second child artifact.',profile:'worker',scopes:['files:read','files:write'],output:'output.txt'},
  {label:'summary',prompt:'Read both child artifacts.',profile:'summarizer',depends_on:['part-a','part-b']},
],null,2);
const FINAL=new Set(['COMPLETE','FAILED','CANCELLED','BLOCKED']);
const HISTORY_STATES=['NEW','PLANNING','RUNNING','WAITING_APPROVAL','WAITING_CHILD','RETRY_WAIT','VERIFYING','COMPLETE','FAILED','CANCELLED'];
const emptyFilters={task_prefix:'',profile:'',state:''};
const short=id=>id?.slice(0,8);
const url=(category,id)=>'/' + category + '/' + encodeURIComponent(id);
const taskName=state=>state?.toLowerCase().replaceAll('_',' ')||'unknown';
function Badge({state}) {
  const tone=state==='COMPLETE'?'green':state==='WAITING_APPROVAL'||state==='WAITING'?'amber':state==='FAILED'||state==='BLOCKED'?'red':'quiet';
  return <span className={'badge '+tone}><i aria-hidden="true" />{taskName(state)}</span>;
}

function ConsoleJump({taskMode,prompt,plan,historyInput,historyHeading,inspector}){
  const disclosure=useRef(null), summary=useRef(null);
  function close(){
    disclosure.current.open=false;
    summary.current.focus();
  }
  function jump(target){
    if(!target.current)return;
    disclosure.current.open=false;
    target.current.focus();
  }
  return <details className="console-jump" ref={disclosure} onKeyDown={event=>{
    if(event.key==='Escape'&&disclosure.current.open){
      event.preventDefault();
      event.stopPropagation();
      close();
    }
  }}>
    <summary ref={summary}>Jump to section</summary>
    <div className="actions">
      {taskMode
        ? <button type="button" onClick={()=>jump(prompt)}>Task instructions</button>
        : plan&&<button type="button" onClick={()=>jump(plan)}>Workflow plan</button>}
      <button type="button" onClick={()=>jump(taskMode?historyInput:historyHeading)}>
        {taskMode?'Task history search':'Workflow history'}
      </button>
      <button type="button" onClick={()=>jump(inspector)}>Workspace inspector</button>
    </div>
  </details>;
}

function App(){
  const [secret,setSecret]=useState('');
  const [token,setToken]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const [tab,setTab]=useState('tasks');
  const [items,setItems]=useState([]);
  const [filters,setFilters]=useState(emptyFilters);
  const [history,setHistory]=useState(null);
  const [workflows,setWorkflows]=useState({available:false,items:[]});
  const [selection,setSelection]=useState(null);
  const [view,setView]=useState(null);
  const [prompt,setPrompt]=useState('');
  const [write,setWrite]=useState(false);
  const [plan,setPlan]=useState('');
  const [audit,setAudit]=useState([]);
  const [auditTitle,setAuditTitle]=useState('');
  const [confirm,setConfirm]=useState('');
  const promptField=useRef(null), planField=useRef(null), historyInput=useRef(null);
  const historyHeading=useRef(null), inspectorHeading=useRef(null);

  async function ask(path,{method='GET',body,auth=token,signal}={}){
    const headers={'Authorization':'Bearer '+auth};
    if(body!==undefined)headers['Content-Type']='application/json';
    const response=await fetch(path,{method,headers,body:body===undefined?undefined:JSON.stringify(body),
                                    cache:'no-store',credentials:'omit',signal});
    if(!response.ok){
      const problem=await response.json().catch(()=>({}));
      throw Error(typeof problem.detail==='string'?problem.detail:`Request failed (${response.status})`);
    }
    return response;
  }
  async function json(path,opts){return (await ask(path,opts)).json()}
  async function execute(action){
    if(busy)return;
    setBusy(true);setError('');
    try{await action()}catch(e){setError(e.message||'Request failed.')}finally{setBusy(false)}
  }
  async function refresh(auth=token){
    const [tasks,graphs]=await Promise.all([json('/tasks',{auth}),json('/workflows',{auth})]);
    setItems(tasks);setWorkflows(graphs);
  }
  function switchTab(next){
    setTab(next);setSelection(null);setView(null);setAudit([]);setAuditTitle('');setConfirm('');
  }
  function historyPage(selected,cursor=''){
    void execute(async()=>{
      const query=new URLSearchParams({limit:'12'});
      for(const [name,value] of Object.entries(selected))if(value.trim())query.set(name,value.trim());
      if(cursor)query.set('cursor',cursor);
      const result=await json('/task-history?'+query.toString());
      setHistory({...result,filters:selected,older:Boolean(cursor)});
      setSelection(null);setView(null);setAudit([]);setAuditTitle('');setConfirm('');
    });
  }
  function logout(){
    setSecret('');setToken('');setItems([]);setWorkflows({available:false,items:[]});setError('');
    setPrompt('');setPlan('');setWrite(false);setFilters(emptyFilters);setHistory(null);switchTab('tasks');
  }
  function enter(e){
    e.preventDefault();
    const key=secret.trim();
    void execute(async()=>{
      await json('/health',{auth:key});
      await refresh(key);
      setToken(key);setSecret('');
    });
  }
  async function show(category,key,reset=true){
    const value=await json(url(category,key));
    setSelection({category,key});setView(value);setConfirm('');
    if(reset){setAuditTitle('');setAudit([])}
  }
  async function updateCurrent(){
    if(selection)await show(selection.category,selection.key,false);
    await refresh();
  }
  function createTask(e){
    e.preventDefault();
    void execute(async()=>{
      const task=await json('/tasks',{method:'POST',body:{prompt,allow_file_write:write}});
      setPrompt('');setWrite(false);
      await show('tasks',task.id);await refresh();
    });
  }
  function createWorkflow(e){
    e.preventDefault();
    void execute(async()=>{
      let nodes;
      try{nodes=JSON.parse(plan)}catch{throw Error('The plan must be valid JSON.')}
      const graph=await json('/workflows',{method:'POST',body:{nodes,parallel:2}});
      setPlan('');await show('workflows',graph.id);await refresh();
    });
  }
  function act(endpoint,body){
    void execute(async()=>{await json(endpoint,{method:'POST',body});await updateCurrent()});
  }
  function readAudit(path,title,stream){
    setAudit([]);setAuditTitle(title);
    if(!stream){
      void execute(async()=>setAudit(await json(path)));
      return;
    }
    void execute(async()=>{
      const response=await ask(path);
      const reader=response.body.getReader();
      const decode=new TextDecoder();
      let partial='';
      try{
        for(;;){
          const result=await reader.read();
          if(result.done)break;
          partial+=decode.decode(result.value,{stream:true});
          const frames=partial.split('\n\n');
          partial=frames.pop();
          if(partial.length>65536)throw Error('Audit frame too large.');
          for(const frame of frames){
            const row=frame.split('\n').find(line=>line.startsWith('data: '));
            if(row){const item=JSON.parse(row.slice(6));setAudit(value=>[...value,item].slice(-200))}
          }
        }
      }finally{reader.releaseLock()}
    });
  }
  useEffect(()=>{document.title='XenTeck · Operator Console'},[]);
  function approval(card,endpoint,heading){
    if(!card)return null;
    const allowed=confirm===card.operation;
    return <div className="approval">
      <p className="eyebrow">{heading}</p>
      <strong>{card.name}</strong>
      <pre>{JSON.stringify(card.arguments,null,2)}</pre>
      <details><summary>Operation fingerprint</summary><code className="wrap">{card.operation}</code></details>
      <label className="check"><input type="checkbox" checked={allowed}
         onChange={e=>setConfirm(e.target.checked?card.operation:'')} /> I reviewed this exact operation.</label>
      <div className="actions">
        <button className="primary" disabled={busy||!allowed}
          onClick={()=>act(endpoint,{operation:card.operation,decision:'allow'})}>Approve operation</button>
        <button disabled={busy} onClick={()=>act(endpoint,{operation:card.operation,decision:'deny'})}>Deny</button>
      </div>
    </div>;
  }

  return <main className={token?'shell':'shell login-shell'}>
    <header className="mast">
      <div className="brand"><div className="mark" aria-hidden="true">X</div>
        <div><span className="eyebrow">XENTECK RUNTIME</span><h1>Operator Console</h1></div></div>
      <div className="actions"><span className="local"><i /> Loopback only</span>
      {token&&<button disabled={busy} onClick={logout}>Lock console</button>}</div>
    </header>
    {!token?<section className="panel unlock">
      <p className="eyebrow">OPERATOR ACCESS</p><h2>Unlock the console</h2>
      <p className="muted">Use the token from this runtime's launch environment. It stays in this tab's memory until you lock or reload the console.</p>
      <form onSubmit={enter}><label htmlFor="token">Operator token</label>
      <input id="token" type="password" value={secret} onChange={e=>setSecret(e.target.value)} autoComplete="off" required />
      <button type="submit" className="primary" disabled={busy}>Unlock console</button></form>
      {error&&<p className="error" role="alert">{error}</p>}
    </section>:<>
      <nav aria-label="Console sections">
        <button className={tab==='tasks'?'selected':''} aria-pressed={tab==='tasks'} onClick={()=>switchTab('tasks')} disabled={busy}>Tasks <span>{items.length}</span></button>
        <button className={tab==='workflows'?'selected':''} aria-pressed={tab==='workflows'} onClick={()=>switchTab('workflows')} disabled={busy}>Workflows <span>{workflows.items.length}</span></button>
        <button className="refresh" onClick={()=>execute(updateCurrent)} disabled={busy}>Refresh</button>
      </nav>
      <ConsoleJump key={tab} taskMode={tab==='tasks'} prompt={promptField}
        plan={workflows.available?planField:null} historyInput={historyInput}
        historyHeading={historyHeading} inspector={inspectorHeading} />
      {error&&<p className="error" role="alert">{error}</p>}
      {busy&&<span className="workstatus" role="status">Working on your request…</span>}
      <div className="grid">
        <aside>
          {tab==='tasks'?<section className="panel create">
            <p className="eyebrow">NEW TASK</p><h2>What needs doing?</h2>
            <form onSubmit={createTask}>
              <label htmlFor="prompt">Task instructions</label>
              <textarea ref={promptField} id="prompt" value={prompt} onChange={e=>setPrompt(e.target.value)} placeholder="Describe the task…" required maxLength={4096} />
              <label className="check"><input type="checkbox" checked={write} onChange={e=>setWrite(e.target.checked)} /> Request workspace writes</label>
              <button className="primary" disabled={busy}>Create task</button>
            </form>
          </section>:<section className="panel create">
            <p className="eyebrow">NEW WORKFLOW</p><h2>Plan dependent work</h2>
            {!workflows.available?<p className="muted">Workflow profiles and workspaces are not configured on this server.</p>:<form onSubmit={createWorkflow}>
              <label htmlFor="plan">Workflow plan (JSON)</label>
              <textarea ref={planField} id="plan" value={plan} onChange={e=>setPlan(e.target.value)} required rows={6} />
              <div className="actions"><button className="primary" disabled={busy}>Create workflow</button>
              <button type="button" onClick={()=>setPlan(STARTER)} disabled={busy}>Load fixture plan</button></div>
            </form>}
          </section>}
          <section className="panel queue">
            <h2 className="eyebrow" tabIndex={-1} ref={historyHeading}>{tab==='tasks'?'Task history':'Workflow history'}</h2>
            {tab==='tasks'&&<form aria-label="Search task history" onSubmit={e=>{e.preventDefault();historyPage(filters)}}>
              <label htmlFor="history-id">Task ID prefix</label>
              <input ref={historyInput} id="history-id" value={filters.task_prefix} maxLength={32} autoComplete="off"
                onChange={e=>setFilters({...filters,task_prefix:e.target.value.toLowerCase()})} placeholder="At least 4 hexadecimal characters" />
              <label htmlFor="history-profile">Profile</label>
              <input id="history-profile" value={filters.profile} maxLength={64} autoComplete="off"
                onChange={e=>setFilters({...filters,profile:e.target.value})} placeholder="Any profile" />
              <label htmlFor="history-state">Task state</label>
              <select id="history-state" value={filters.state} onChange={e=>setFilters({...filters,state:e.target.value})}>
                <option value="">Any state</option>
                {HISTORY_STATES.map(state=><option value={state} key={state}>{taskName(state)}</option>)}
              </select>
              <div className="actions">
                <button disabled={busy}>Search history</button>
                {history&&<button type="button" disabled={busy} onClick={()=>{setHistory(null);setFilters(emptyFilters)}}>Clear search</button>}
              </div>
            </form>}
            {(tab==='tasks'?(history?.items??items):workflows.items).map(item=><button key={item.id}
              className={'row '+(selection?.key===item.id?'current':'')} disabled={busy}
              aria-label={tab==='tasks'?'Open task '+item.id:undefined}
              onClick={()=>execute(()=>show(tab,item.id))}>
              <span className="history-label"><code>{short(item.id)}</code>
                {tab==='tasks'&&history&&<>
                  <small>{item.profile} · {item.turns} turns
                    {item.queue_state&&' · queue '+taskName(item.queue_state)+' ('+item.queue_attempts+' attempts)'}</small>
                  <small>{new Date(item.created*1000).toLocaleString()}</small>
                </>}
              </span>
              {tab==='tasks'?<Badge state={item.state}/>:<span>{item.nodes} nodes{item.cancelled?' · cancelled':''}</span>}
            </button>)}
            {!(tab==='tasks'?(history?.items??items):workflows.items).length&&
              <p className="muted">{tab==='tasks'&&history?'No matching tasks in this workspace.':'Nothing in this workspace yet.'}</p>}
            {tab==='tasks'&&history&&<div className="actions">
              {history.older&&<button disabled={busy} onClick={()=>historyPage(history.filters)}>Newest results</button>}
              {history.next&&<button disabled={busy} onClick={()=>historyPage(history.filters,history.next)}>Older results</button>}
            </div>}
          </section>
        </aside>
        <div>
          <section className="panel detail">
            <p className="eyebrow">WORKSPACE INSPECTOR</p>
            {!view?<><h2 tabIndex={-1} ref={inspectorHeading}>Choose a {tab==='tasks'?'task':'workflow'}</h2><p className="muted">Review its state and exact operations before letting work proceed.</p></>:<>
              <div className="headline"><h2 tabIndex={-1} ref={inspectorHeading}>{tab==='tasks'?'Task':'Workflow'} <code>{short(view.id)}</code></h2>
                {tab==='tasks'?<Badge state={view.state}/>:<span>{view.nodes.length} nodes</span>}</div>
              {tab==='tasks'?<>
                <p className="muted">Profile <code>{view.profile}</code> · {view.turns} turns</p>
                <div className="actions">
                  {!FINAL.has(view.state)&&<><button className="primary" disabled={busy||!!view.approval} onClick={()=>act(url('tasks',view.id)+'/resume')}>Run / resume</button>
                  <button onClick={()=>act(url('tasks',view.id)+'/cancel')} disabled={busy}>Cancel task</button></>}
                  <button disabled={busy} onClick={()=>readAudit(url('tasks',view.id)+'/events','Task audit',true)}>View task audit</button>
                </div>
                {approval(view.approval,url('tasks',view.id)+'/approval','APPROVAL REQUIRED')}
                {view.approval_state&&<p className="muted">Approval {view.approval_state}. Run or resume to continue.</p>}
                {(view.answer||view.failure)&&<section className="answer"><p className="eyebrow">RESULT</p><p>{view.answer||view.failure}</p></section>}
              </>:<>
                <div className="actions">
                  <button className="primary" disabled={busy||view.cancelled||view.nodes.every(n=>FINAL.has(n.status))}
                    onClick={()=>act(url('workflows',view.id)+'/run')}>Run next node</button>
                  <button disabled={busy||view.cancelled||view.nodes.every(n=>FINAL.has(n.status))}
                    onClick={()=>act(url('workflows',view.id)+'/cancel')}>Cancel workflow</button>
                </div>
                <div className="nodes">{view.nodes.map(n=>{
                  const base=url('workflows',view.id)+'/nodes/'+encodeURIComponent(n.label);
                  return <section className="node" key={n.label}><div className="headline">
                    <h3>{n.label}</h3><Badge state={n.status}/></div>
                    {n.artifact_digest&&<p className="muted">Artifact <code>{n.artifact_digest.slice(0,12)}</code></p>}
                    {(n.task?.answer||n.failure||n.task?.failure)&&<p className="wrap">{n.task?.answer||n.failure||n.task?.failure}</p>}
                    {approval(n.task?.approval,base+'/approval','NODE APPROVAL REQUIRED')}
                    <button disabled={busy} onClick={()=>readAudit(base+'/events',n.label+' audit',false)}>View node audit</button>
                  </section>
                })}</div>
              </>}
            </>}
          </section>
          {auditTitle&&<section className="panel audit" aria-label={auditTitle}><p className="eyebrow">EVENT LEDGER</p><h2>{auditTitle}</h2>
            {!audit.length&&<p className="muted">No audit events returned.</p>}
            {audit.map(event=><details key={event.seq}><summary><span>#{event.seq}</span> {event.kind}</summary>
              <pre>{JSON.stringify(event.payload,null,2)}</pre></details>)}</section>}
        </div>
      </div>
      <footer>Local operator interface · No remote services enabled by the console.</footer>
    </>}
  </main>
}
createRoot(document.getElementById('root')).render(<App/>);
