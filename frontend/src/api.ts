export type Point={lat:number;lon:number;accuracy?:number};
export type Incident={id:string;description:string;victims:number;location:Point;status:string;simulation:boolean;created_at:string};
export type Resource={id:string;name:string;kind:'responder'|'ambulance'|'hospital';location:Point;status:string;capabilities:string[];metadata_json?:{directory?:unknown};};
export type Assignment={id:string;resource_id:string;status:string;incident_id:string};
export type Plan={recommendation?:Record<string,any>;id:string;incident_id:string;assignments:Assignment[];first_assistance_minutes?:number;appropriate_care_minutes?:number;explanation?:string;status:string};
export type Event={event_id:string;event_type:string;incident_id:string;timestamp:string;payload?:Record<string,unknown>};
export const base=import.meta.env.VITE_API_URL==='same-origin'?window.location.origin:(import.meta.env.VITE_API_URL||'').replace(/\/$/,'');
export const demoToken=()=>sessionStorage.getItem('goldenlink-demo-token')||'';
export const connected=Boolean(base);
export async function api<T>(path:string,method='GET',body?:unknown,extraHeaders:Record<string,string>={}):Promise<T>{
 if(!base)throw new Error('Backend URL not configured. No emergency request has been sent.');
 const role=path==='/api/incidents'&&method==='POST'?'witness':'dispatcher';
 let target=path;let payload:any=body;
 if(path==='/api/incidents'&&method==='POST'&&payload?.location){payload={latitude:payload.location.lat,longitude:payload.location.lon,location_accuracy_m:payload.location.accuracy,description:payload.description,reported_victims:payload.victims,simulation:true}}
 if(path==='/api/resources/location'){target='/api/resources/'+payload.resource_id+'/location';payload={latitude:payload.lat,longitude:payload.lon,accuracy_m:payload.accuracy}}
 if(path.endsWith('/reject'))payload={reason:'Declined in training exercise'};
 if(path.startsWith('/api/hospitals/')&&path.endsWith('/confirm')){target=path.replace('/confirm','/readiness');payload={ready:payload.status==='confirmed',confirmed_capabilities:['emergency'],note:'Training readiness update'}}
 if(path.endsWith('/handover'))payload={receiving_hospital_id:payload.hospital_id,confirmed_by:'Training hospital operator'};
 if(path==='/api/simulation/events')payload={incident_id:payload.incident_id,event:payload.event_type.toLowerCase().replace('responder_declined','responder_unavailable'),resource_id:payload.resource_id||null};
 if(path.startsWith('/api/plans/'))target=path.replace('/api/plans/','/api/incidents/plans/');
 const res=await fetch(base+target,{method,headers:{'Content-Type':'application/json','X-User-Role':role,'X-Demo-Token':demoToken(),...extraHeaders},credentials:'include',body:payload===undefined?undefined:JSON.stringify(payload)});
 if(!res.ok){let detail='';try{const error=await res.json();detail=typeof error.detail==='string'?error.detail:JSON.stringify(error.detail??'')}catch{}throw new Error(detail||('Server rejected request ('+res.status+')'));}
 if(res.status===204)return undefined as T;const data=await res.json();
 const location=(x:any)=>({lat:x.latitude,lon:x.longitude,accuracy:x.location_accuracy_m});
 const incident=(x:any)=>({...x,location:location(x),victims:x.reported_victims});
 const plan=(x:any)=>({...x,id:x.id??x.plan_id,assignments:(x.assignments??[]).map((a:any)=>({...a,id:a.id??a.assignment_id,status:a.state??a.status,incident_id:a.incident_id??x.incident_id})),first_assistance_minutes:x.recommendation?.first_assistance_minutes,appropriate_care_minutes:x.recommendation?.appropriate_care_minutes});
 if(path==='/api/incidents')return (method==='POST'?incident(data.incident):data.map(incident)) as T;
 if(path==='/api/resources'&&method==='GET')return data.map((x:any)=>({...x,location:location(x)})) as T;
 if(path.endsWith('/optimise'))return plan(data) as T;
 if(path.endsWith('/plans'))return data.map(plan) as T;
 if(path.endsWith('/timeline'))return data.map((e:any)=>({...e,event_id:String(e.id??e.event_id),timestamp:e.created_at??e.timestamp})) as T;
 return data as T;
}
export function subscribe(id:string,onEvent:(e:Event)=>void,onStatus:(s:string)=>void){
 if(!base)return ()=>{};
 let stop=false;let socket:WebSocket;let timer:ReturnType<typeof setTimeout>;
 const open=()=>{if(stop)return;onStatus('Connecting');const url=base.replace(/^http/,'ws')+'/ws/incidents/'+encodeURIComponent(id);socket=demoToken()?new WebSocket(url,['goldenlink',demoToken()]):new WebSocket(url);socket.onopen=()=>onStatus('Connected');socket.onmessage=e=>{try{const x=JSON.parse(e.data);if(x.event_type)onEvent({...x,event_id:String(x.event_id??x.id),timestamp:x.created_at??x.timestamp})}catch{onStatus('Invalid event')}};socket.onclose=()=>{onStatus('Disconnected');if(!stop)timer=setTimeout(open,2500)};socket.onerror=()=>socket.close()};
 open();return()=>{stop=true;clearTimeout(timer);socket?.close()};
}