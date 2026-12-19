import type {Resource} from './api';
export const isMapped=(r:Resource)=>Boolean(r.metadata_json?.directory)||r.id.startsWith('T-');
export function resourceName(r:Resource){
 const match=/^[RAH](\d+)$/.exec(r.id);
 if(match)return (r.kind==='responder'?'First responder':r.kind==='ambulance'?'Ambulance':'Practice hospital')+' '+match[1];
 return r.name.replace(/^Training proxy:\s*/i,'').replace(/^TRAINING\s+/i,'');
}
export const statusLabel=(s:string)=>(({available:'Ready for training',busy:'Assigned to a test incident',unavailable:'Unavailable',unknown:'Status unknown',requested:'Awaiting acceptance',accepted:'Accepted',en_route:'On the way',arrived:'Arrival acknowledged',completed:'Completed',cancelled:'Cancelled',failed:'Failed',rejected:'Declined',transporting:'Transporting to hospital',at_hospital:'At receiving hospital'} as Record<string,string>)[s]??s.replace(/_/g,' '));
