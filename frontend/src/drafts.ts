import type {Point} from './api';
export type Draft={id:string;description:string;victims:number;location:Point;simulation:true;created_at:string};
function openDB():Promise<IDBDatabase>{return new Promise((resolve,reject)=>{const r=indexedDB.open('goldenlink-test-drafts',1);r.onupgradeneeded=()=>{r.result.createObjectStore('drafts',{keyPath:'id'})};r.onsuccess=()=>resolve(r.result);r.onerror=()=>reject(r.error)})}
async function tx<T>(mode:IDBTransactionMode,fn:(s:IDBObjectStore)=>IDBRequest<T>):Promise<T>{const db=await openDB();return new Promise((resolve,reject)=>{const t=db.transaction('drafts',mode);const r=fn(t.objectStore('drafts'));t.oncomplete=()=>{db.close();resolve(r.result)};t.onerror=()=>{db.close();reject(t.error)};t.onabort=()=>{db.close();reject(t.error||Error('Draft transaction aborted'))}})}
export const saveDraft=(d:Draft)=>tx('readwrite',s=>s.put(d));
export const deleteDraft=(id:string)=>tx('readwrite',s=>s.delete(id));
export const listDrafts=()=>tx<Draft[]>('readonly',s=>s.getAll());
