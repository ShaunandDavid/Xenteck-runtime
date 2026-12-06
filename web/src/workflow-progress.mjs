export const reasons = Object.freeze({
  recorded_complete:'Completed',
  recorded_failed:'Failed',
  recorded_blocked:'Blocked',
  recorded_cancelled:'Cancelled',
  workflow_cancelled:'Workflow cancelled',
  waiting_approval_state:'Waiting for approval',
  waiting_for_operator_resume:'Waiting for operator resume',
  active:'Running with an active worker',
  running_state_unknown:'Running state not confirmed',
  expired_attempts_exhausted:'Worker lease expired; attempts exhausted',
  prerequisite_unsuccessful:'A prerequisite did not succeed',
  waiting_for_prerequisite:'Waiting for a prerequisite',
  not_due:'Not due yet',
  at_capacity:'All workflow slots are in use',
  eligible_on_next_valid_tick:'Eligible on the next valid tick',
});

const STATES=new Set(['PENDING','RUNNING','WAITING','COMPLETE','FAILED','BLOCKED','CANCELLED']);
const LABEL=/^[a-z][a-z0-9_-]{0,31}$/;
function label(value){return typeof value==='string'&&value===value.trim()&&LABEL.test(value)}

function instant(value){return Number.isFinite(value)&&value>=0&&value<253402300800}

export function workflowProgress(value){
  if(value?.mode!=='workflow_progress'||value.authorizes_execution!==false||
      !instant(value.observed_at)||!instant(value.due)||
      !Number.isInteger(value.max_parallel)||value.max_parallel<1||value.max_parallel>4||
      !Number.isInteger(value.active_nodes)||value.active_nodes<0||value.active_nodes>20||
      typeof value.cancelled!=='boolean'||!Array.isArray(value.nodes)||!value.nodes.length||value.nodes.length>20){
    throw Error('Unexpected workflow progress.');
  }
  const seen=new Set();
  const nodes=value.nodes.map(node=>{
    if(!label(node?.label)||seen.has(node.label)||!STATES.has(node.status)||
        !Object.hasOwn(reasons,node.reason)||!Array.isArray(node.prerequisites)||node.prerequisites.length>19){
      throw Error('Unexpected workflow progress.');
    }
    seen.add(node.label);
    const dependencies=new Set();
    const prerequisites=node.prerequisites.map(parent=>{
      if(!label(parent?.label)||!STATES.has(parent.status)||parent.label===node.label||
          dependencies.has(parent.label))throw Error('Unexpected workflow progress.');
      dependencies.add(parent.label);
      return {label:parent.label,status:parent.status};
    });
    return {label:node.label,status:node.status,reason:node.reason,prerequisites};
  });
  const statuses=new Map(nodes.map(n=>[n.label,n.status]));
  if(nodes.some(node=>node.prerequisites.some(p=>statuses.get(p.label)!==p.status))){
    throw Error('Unexpected workflow progress.');
  }
  return {observed_at:value.observed_at,due:value.due,max_parallel:value.max_parallel,
    active_nodes:value.active_nodes,cancelled:value.cancelled,nodes};
}
