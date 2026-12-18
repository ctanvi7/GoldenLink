export type Point={lat:number;lon:number;accuracy?:number};
export type Incident={id:string;description:string;victims:number;location:Point;status:string;simulation:boolean;created_at:string};
export type Resource={id:string;name:string;kind:'responder'|'ambulance'|'hospital';location:Point;status:string;capabilities:string[]};
export type Assignment={id:string;resource_id:string;status:string;incident_id:string};
export type Plan={id:string;incident_id:string;assignments:Assignment[];first_assistance_minutes?:number;appropriate_care_minutes?:number;explanation?:string;status:string};
export type Event={event_id:string;event_type:string;incident_id:string;timestamp:string;payload?:Record<string,unknown>};
export const base=(import.meta.env.VITE_API_URL||'').replace(/\/$/,'');
export const connected=Boolean(base);
export async function api<T>(path:string,method='GET',body?:unknown,extraHeaders:Record<string,string>={}):Promise<T>{
 if(!base)throw new Error('Backend URL not configured. No emergency request has been sent.');
 const res=await fetch(base+path,{method,headers:{'Content-Type':'application/json',...extraHeaders},credentials:'include',body:body===undefined?undefined:JSON.stringify(body)});
 if(!res.ok)throw new Error('Server rejected request ('+res.status+')');
 if(res.status===204)return undefined as T;return res.json() as Promise<T>;
}
export function subscribe(id:string,onEvent:(e:Event)=>void,onStatus:(s:string)=>void){
 if(!base)return ()=>{};
 let stop=false;let socket:WebSocket;let timer:ReturnType<typeof setTimeout>;
 const open=()=>{if(stop)return;onStatus('Connecting');socket=new WebSocket(base.replace(/^http/,'ws')+'/ws/incidents/'+encodeURIComponent(id));socket.onopen=()=>onStatus('Connected');socket.onmessage=e=>{try{onEvent(JSON.parse(e.data))}catch{onStatus('Invalid event')}};socket.onclose=()=>{onStatus('Disconnected');if(!stop)timer=setTimeout(open,2500)};socket.onerror=()=>socket.close()};
 open();return()=>{stop=true;clearTimeout(timer);socket?.close()};
}