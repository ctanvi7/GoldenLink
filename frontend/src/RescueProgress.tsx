import type {Incident,Plan} from './api';
export default function RescueProgress({incident,plan}:{incident:Incident;plan:Plan|null}){
 const r=plan?.recommendation??{};const a=plan?.assignments.find(x=>x.resource_id===r.ambulance_id);
 const steps=[['Report received',true],['Rescue plan proposed',Boolean(plan&&['proposed','approved'].includes(plan.status))],['Dispatcher approved',plan?.status==='approved'],['Crew acknowledged',Boolean(a&&['accepted','en_route','arrived','transporting','at_hospital','completed'].includes(a.status))],['Hospital test readiness confirmed',Boolean(r.hospital_readiness_confirmed)],['Ambulance at incident',Boolean(a&&['arrived','transporting','at_hospital','completed'].includes(a.status))],['Arrived at receiving hospital',Boolean(a&&['at_hospital','completed'].includes(a.status))],['Test handover completed',incident.status==='closed']] as const;
 return <div className="progress-strip" aria-label="Rescue progress">{steps.map(([name,done],i)=><div className={done?'step done':'step'} key={name}><span>{done?'✓':i+1}</span><small>{name}</small></div>)}</div>
}
