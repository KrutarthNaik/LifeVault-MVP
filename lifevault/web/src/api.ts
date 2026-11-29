const API_BASE = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000/api/v1';

export type Backup = {
  id: number; device_id: number | null; original_filename: string; category: string;
  content_type: string; size_bytes: number; sha256: string; encrypted_at_rest: boolean; client_encrypted:boolean; created_at: string;
};
export type Device = { id: number; name: string; platform: string; device_identifier?: string | null; created_at: string; last_seen_at: string };
export type Summary = { total_items: number; total_bytes: number; quota_bytes: number; remaining_bytes: number; by_category: Record<string, {count:number;size_bytes:number}>; latest_backup_at: string | null };
export type SnapshotSummary = {id:number;label:string;status:string;item_count:number;created_at:string;completed_at:string|null};
export type SnapshotItem = {id:number;logical_path:string;original_filename:string;action:string;status:string;version_id:number|null;sha256:string;size_bytes:number;source_modified_at:string|null;failure_reason:string|null};
export type FileVersion = {id:number;logical_path:string;original_filename:string;version_number:number;backup_id:number|null;content_type:string;client_encrypted:boolean;sha256:string;size_bytes:number;source_modified_at:string|null;is_deleted:boolean;expired:boolean;created_at:string};
export type RetentionPolicy = {max_versions_per_file:number;max_snapshots:number;unlimited_when_zero:boolean};
export type RecoveryReadiness = { status:string; total_items:number; verified_items:number; failed_items:number; latest_backup_at:string|null; items:Array<{backup_id:number;filename:string;verified:boolean;reason:string|null}> };
export type MigrationPlan = { account_setup:string; device_registration:string; backup_inventory:string; platforms:Array<{platform:string;supported:boolean;capabilities:string[]}>; recommendation:string };
export type LaunchStatus = {
  score:number; status:string;
  locations:Array<{name:string;present:boolean;verified:boolean;detail:string}>;
  components:Array<{name:string;score:number;maximum:number}>;
  failed_items:Array<{backup_id:number;filename:string;reason:string|null}>;
  reasons:string[];
  calculated_at:string;
};
export type RecoveryDrill = { id:number; status:string; current_step:number; steps:Array<{step:number;title:string;instruction:string}> };
export type DesktopAgent = {id:number;name:string;platform:string;enabled:boolean;online:boolean;last_seen_at:string|null};
export type DesktopSchedule = {id:number;session_id:number;agent_id:number|null;agent_name:string|null;agent_online:boolean;platform:string;folder_path:string;interval_hours:number;exclusions:string[];enabled:boolean;run_status:string;last_error:string|null;last_files_scanned:number;last_files_uploaded:number;last_files_unchanged:number;next_run_at:string;last_run_at:string|null};
export type MigrationItem = {id:number;backup_id:number|null;category:string;original_name:string;sha256:string|null;result_sha256:string|null;status:string;operation:string|null;destination_path:string|null;reason:string|null;created_at?:string};
export type MigrationSession = {id:number;source_platform:string;destination_platform:string;status:string;current_step:number;started_at?:string;completed_at:string|null;items:MigrationItem[]};

async function request<T>(path: string, token: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set('Authorization', `Bearer ${token}`);
  if (!(init.body instanceof FormData) && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json');
  const response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try { const body = await response.json(); const detail=body.detail; message=typeof detail==='string'?detail:(detail?.message||message); } catch { /* response may not be JSON */ }
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const api = {
  base: API_BASE,
  async register(email: string, password: string) {
    const r = await fetch(`${API_BASE}/auth/register`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({email,password}) });
    const body = await r.json(); if (!r.ok) throw new Error(body.detail || 'Registration failed');     return body as {access_token:string;user:{email:string};recovery_code?:string};
  },
  async login(email: string, password: string) {
    const r = await fetch(`${API_BASE}/auth/login`, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({email,password}) });
    const body = await r.json();
    if (r.status === 403 && body.detail?.code === 'mfa_required') return body.detail as {mfa_required:true;pending_token:string};
    if (!r.ok) throw new Error(typeof body.detail === 'string'?body.detail:'Login failed');
    return body as {access_token:string;user:{email:string}};
  },
  me: (token:string) => request<{id:number;email:string}>('/auth/me', token),
  recover: (email:string,recoveryCode:string,newPassword:string) => fetch(`${API_BASE}/auth/recover`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,recovery_code:recoveryCode,new_password:newPassword})}).then(async r=>{const body=await r.json();if(!r.ok)throw new Error(body.detail||'Recovery failed');return body as {access_token:string;user:{email:string}};}),
  summary: (token:string) => request<Summary>('/backups/summary', token),
  readiness: (token:string) => request<RecoveryReadiness>('/backups/readiness', token, {method:'POST'}),
  migrationPlan: (token:string) => request<MigrationPlan>('/backups/migration-plan', token),
  exportLocal: (token:string) => fetch(`${API_BASE}/backups/export`, {headers:{Authorization:`Bearer ${token}`}}).then(async r=>{if(!r.ok){const body=await r.json().catch(()=>({detail:'Export failed'}));throw new Error(body.detail||'Export failed');}const blob=await r.blob();const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='lifevault-local-backup.zip';document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);}),
  exportEncryptedLocal: (token:string) => fetch(`${API_BASE}/backups/encrypted-local-export`, {headers:{Authorization:`Bearer ${token}`}}).then(async r=>{if(!r.ok){const body=await r.json().catch(()=>({detail:'Encrypted export failed'}));throw new Error(body.detail||'Encrypted export failed');}const blob=await r.blob();const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download='lifevault-encrypted-local-backup.zip';document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);}),
  startMigration: (token:string,sourcePlatform:string,destinationPlatform:string,backupIds:number[],categories:string[]) => request<MigrationSession>('/backups/migration-sessions',token,{method:'POST',body:JSON.stringify({source_platform:sourcePlatform,destination_platform:destinationPlatform,backup_ids:backupIds,categories})}),
  migrationSession: (token:string,sessionId:number) => request<MigrationSession>(`/backups/migration-sessions/${sessionId}`,token),
  migrationResult: (token:string,sessionId:number,itemId:number,result:{status:string;operation?:string;sha256?:string;reason?:string;destination_path?:string}) => request<{item:MigrationItem;session_status:string}>(`/backups/migration-sessions/${sessionId}/items/${itemId}/result`,token,{method:'POST',body:JSON.stringify(result)}),
  completeMigration: (token:string,sessionId:number) => request<{id:number;status:string;completed_at:string}>(`/backups/migration-sessions/${sessionId}/complete`,token,{method:'POST'}),
  migrationSessions: (token:string) => request<Array<{id:number;source_platform:string;destination_platform:string;status:string;current_step:number;started_at:string;completed_at:string|null}>>('/backups/migration-sessions',token),
  desktopAgents: (token:string) => request<DesktopAgent[]>('/launch/desktop-agents',token),
  enrollDesktopAgent: (token:string,name:string,platform:string) => request<{id:number;name:string;platform:string;agent_token:string;install_command:string}>('/launch/desktop-agents/enroll',token,{method:'POST',body:JSON.stringify({name,platform})}),
  revokeDesktopAgent: (token:string,id:number) => request<{id:number;enabled:boolean}>(`/launch/desktop-agents/${id}`,token,{method:'DELETE'}),
  desktopMigrationSchedules: (token:string) => request<DesktopSchedule[]>('/launch/desktop-migration/schedules',token),
  createDesktopMigrationSchedule: (token:string,agentId:number,platform:string,folderPath:string,intervalHours:number,exclusions:string[]) => request<DesktopSchedule>('/launch/desktop-migration/schedules',token,{method:'POST',body:JSON.stringify({agent_id:agentId,platform,folder_path:folderPath,interval_hours:intervalHours,exclusions})}),
  pauseDesktopMigrationSchedule: (token:string,id:number) => request<DesktopSchedule>(`/launch/desktop-migration/schedules/${id}/pause`,token,{method:'POST'}),
  disableDesktopMigrationSchedule: (token:string,id:number) => request<DesktopSchedule>(`/launch/desktop-migration/schedules/${id}/pause`,token,{method:'POST'}),
  resumeDesktopMigrationSchedule: (token:string,id:number) => request<DesktopSchedule>(`/launch/desktop-migration/schedules/${id}/resume`,token,{method:'POST'}),
  deleteDesktopMigrationSchedule: (token:string,id:number) => request<{id:number;deleted:boolean}>(`/launch/desktop-migration/schedules/${id}`,token,{method:'DELETE'}),
  launchStatus: (token:string) => request<LaunchStatus>('/launch/status',token),
  confirmLocalExport: (token:string) => request<{location:string;status:string;detail:string}>('/launch/local-export-confirm',token,{method:'POST'}),
  confirmRecoveryKit: (token:string) => request<{location:string;status:string;detail:string}>('/launch/recovery-kit-confirm',token,{method:'POST'}),
  startDrill: (token:string) => request<RecoveryDrill>('/launch/drills/start',token,{method:'POST'}),
  completeDrill: (token:string,id:number,backupIds:number[]) => request<{drill_id:number;status:string;certificate:any}>(`/launch/drills/${id}/complete`,token,{method:'POST',body:JSON.stringify({backup_ids:backupIds})}),
  migrationReport: async (token:string,sessionId:number) => {
    const r=await fetch(`${API_BASE}/launch/migration-report/${sessionId}`,{headers:{Authorization:`Bearer ${token}`}});
    if(!r.ok)throw new Error('Migration report could not be downloaded');
    const blob=await r.blob();const url=URL.createObjectURL(blob);const a=document.createElement('a');
    a.href=url;a.download=`lifevault-migration-report-${sessionId}.json`;document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);
  },
  totpSetup: (token:string) => request<{secret:string;otpauth_uri:string;enabled:boolean}>('/security/mfa/totp/setup',token,{method:'POST'}),
  totpEnable: (token:string,code:string) => request<{enabled:boolean}>('/security/mfa/totp/enable',token,{method:'POST',body:JSON.stringify({code})}),
  totpLogin: (pendingToken:string,code:string) => fetch(`${API_BASE}/security/mfa/totp/login`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pending_token:pendingToken,code})}).then(async r=>{const body=await r.json();if(!r.ok)throw new Error(body.detail||'MFA verification failed');return body as {access_token:string;user:{email:string}}}),
  emailLoginChallenge: (email:string,password:string) => fetch(`${API_BASE}/security/mfa/email/login-challenge`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email,password})}).then(async r=>{const body=await r.json();if(!r.ok)throw new Error(body.detail||'Email verification failed');return body as {challenge_id:string;expires_in_seconds:number}}),
  emailLoginVerify: (challengeId:string,code:string) => fetch(`${API_BASE}/security/mfa/email/login`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({challenge_id:challengeId,code})}).then(async r=>{const body=await r.json();if(!r.ok)throw new Error(body.detail||'Email verification failed');return body as {access_token:string;user:{email:string}}}),
  totpDisable: (token:string,code:string) => request<{enabled:boolean}>('/security/mfa/totp/disable',token,{method:'POST',body:JSON.stringify({code})}),
  emailMfaChallenge: (token:string) => request<{challenge_id:string;expires_in_seconds:number}>('/security/mfa/email/challenge',token,{method:'POST'}),
  emailMfaVerify: (token:string,challengeId:string,code:string) => request<{verified:boolean}>('/security/mfa/email/verify',token,{method:'POST',body:JSON.stringify({challenge_id:challengeId,code})}),
  async createVaultEnvelope(passphrase:string,deviceId?:string) {
    const salt=crypto.getRandomValues(new Uint8Array(16));
    const vaultKey=crypto.getRandomValues(new Uint8Array(32));
    const passKey=await crypto.subtle.importKey('raw',new TextEncoder().encode(passphrase),'PBKDF2',false,['deriveBits','deriveKey']);
    const wrappingKey=await crypto.subtle.deriveKey({name:'PBKDF2',salt,iterations:600000,hash:'SHA-256'},passKey,{name:'AES-GCM',length:256},false,['encrypt']);
    const iv=crypto.getRandomValues(new Uint8Array(12));
    const ciphertext=new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv},wrappingKey,vaultKey));
    const encode=(bytes:Uint8Array)=>btoa(String.fromCharCode(...bytes));
    return {vaultKey:Array.from(vaultKey),envelope:btoa(String.fromCharCode(...iv))+'.'+encode(ciphertext),salt:encode(salt),algorithm:'AES-256-GCM+PBKDF2',version:1,device_id:deviceId};
  },
  listVaultEnvelopes: (token:string) => request<Array<{envelope:string;salt:string;algorithm:string;version:number;key_fingerprint:string|null}>>('/vault/key-envelope',token),
  saveVaultEnvelope: (token:string,envelope:{envelope:string;salt:string;algorithm:string;version:number;key_fingerprint?:string}) => request<any>('/vault/key-envelope',token,{method:'POST',body:JSON.stringify(envelope)}),
  async unlockVaultEnvelope(passphrase:string,envelope:{envelope:string;salt:string;key_fingerprint:string|null}):Promise<number[]> {
    const decode=(value:string)=>{const normalized=value.replace(/-/g,'+').replace(/_/g,'/');return Uint8Array.from(atob(normalized+'='.repeat((4-normalized.length%4)%4)),c=>c.charCodeAt(0));};
    const parts=envelope.envelope.split('.');if(parts.length!==2)throw new Error('Stored vault key envelope is invalid');
    const passKey=await crypto.subtle.importKey('raw',new TextEncoder().encode(passphrase),'PBKDF2',false,['deriveKey']);
    const wrappingKey=await crypto.subtle.deriveKey({name:'PBKDF2',salt:decode(envelope.salt),iterations:600000,hash:'SHA-256'},passKey,{name:'AES-GCM',length:256},false,['decrypt']);
    const rawKey=new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv:decode(parts[0])},wrappingKey,decode(parts[1])));
    if(rawKey.length!==32)throw new Error('Recovered vault key has an invalid length');
    const fingerprint=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',rawKey)),b=>b.toString(16).padStart(2,'0')).join('');
    if(envelope.key_fingerprint&&fingerprint!==envelope.key_fingerprint)throw new Error('Vault key fingerprint does not match');
    return Array.from(rawKey);
  },
  async encryptFile(file:File,vaultKey:number[]):Promise<{bytes:Uint8Array;sha256:string}> {
    const plaintext=new Uint8Array(await file.arrayBuffer());
    const digest=await crypto.subtle.digest('SHA-256',plaintext);
    const sha256=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('');
    const key=await crypto.subtle.importKey('raw',new Uint8Array(vaultKey),'AES-GCM',false,['encrypt']);
    const iv=crypto.getRandomValues(new Uint8Array(12));
    const ciphertext=new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv},key,plaintext));
    const framed=new Uint8Array(iv.length+ciphertext.length);
    framed.set(iv);framed.set(ciphertext,iv.length);
    return {bytes:framed,sha256};
  },
  verifySignedReport: (token:string,report:{signature:string;public_key:string;payload:unknown}) => request<{verified:boolean}>('/launch/migration-report/verify',token,{method:'POST',body:JSON.stringify(report)}),
  backups: (token:string) => request<Backup[]>('/backups', token),
  devices: (token:string) => request<Device[]>('/devices', token),
  addDevice: (token:string, name:string, platform:string, deviceIdentifier?:string) => request<Device>('/devices', token, {method:'POST',body:JSON.stringify({name,platform,device_identifier:deviceIdentifier})}),
  removeDevice: (token:string, id:number) => request<void>(`/devices/${id}`,token,{method:'DELETE'}),
  upload: async (token:string, file:File, category:string, deviceId?:number) => {
    const form = new FormData(); form.append('file',file); form.append('category',category); if (deviceId) form.append('device_id',String(deviceId));
    return request<Backup>('/backups', token, {method:'POST',body:form});
  },
  uploadEncrypted: async (token:string,file:File,category:string,vaultKey:number[],deviceId?:number,snapshot?:{snapshotItemId:number;sourceSizeBytes:number}) => {
    const encrypted=await api.encryptFile(file,vaultKey);
    const encryptedBytes=encrypted.bytes.slice();
    const encryptedFile=new File([encryptedBytes.buffer as ArrayBuffer],file.name,{type:'application/octet-stream'});
    const form=new FormData();form.append('file',encryptedFile);form.append('category',category);form.append('plaintext_sha256',encrypted.sha256);form.append('client_encrypted','true');if(deviceId)form.append('device_id',String(deviceId));if(snapshot){form.append('snapshot_item_id',String(snapshot.snapshotItemId));form.append('source_size_bytes',String(snapshot.sourceSizeBytes));}
    return request<Backup>('/backups',token,{method:'POST',body:form});
  },
  createSnapshot: (token:string,payload:{label?:string;files:Array<{logical_path:string;sha256:string;size_bytes:number;mtime_ms:number}>}) => request<{snapshot_id:number;status:string;items:SnapshotItem[]}>('/backups/snapshots',token,{method:'POST',body:JSON.stringify(payload)}),
  completeSnapshot: (token:string,id:number) => request<{snapshot_id:number;status:string;item_count:number;completed_at:string}>(`/backups/snapshots/${id}/complete`,token,{method:'POST'}),
  failSnapshotItem: (token:string,snapshotId:number,itemId:number,reason:string) => request<any>(`/backups/snapshots/${snapshotId}/items/${itemId}/failed`,token,{method:'POST',body:JSON.stringify({reason})}),
  snapshots: (token:string) => request<SnapshotSummary[]>('/backups/snapshots',token),
  snapshot: (token:string,id:number) => request<SnapshotSummary&{items:SnapshotItem[]}>(`/backups/snapshots/${id}`,token),
  currentFiles: (token:string) => request<FileVersion[]>('/backups/files/current',token),
  fileHistory: (token:string,path:string) => request<FileVersion[]>(`/backups/files/history?logical_path=${encodeURIComponent(path)}`,token),
  tombstoneFile: (token:string,path:string) => request<any>('/backups/files/delete',token,{method:'POST',body:JSON.stringify({logical_path:path})}),
  retention: (token:string) => request<RetentionPolicy>('/backups/retention',token),
  setRetention: (token:string,policy:{max_versions_per_file:number;max_snapshots:number}) => request<RetentionPolicy>('/backups/retention',token,{method:'PUT',body:JSON.stringify(policy)}),
  async sha256(file: File): Promise<string> {
    const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
    return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
  },
  verify: (token:string,id:number) => request<{verified:boolean;reason?:string}>(`/backups/${id}/verify`,token,{method:'POST'}),
  remove: (token:string,id:number) => request<void>(`/backups/${id}`,token,{method:'DELETE'}),
  async restoreBytes(token:string,item:Backup,vaultKey?:number[]) {
    const r = await fetch(`${API_BASE}/backups/${item.id}/download`, {headers:{Authorization:`Bearer ${token}`}});
    if (!r.ok) { let msg='Download failed'; try {msg=(await r.json()).detail || msg;} catch {} throw new Error(msg); }
    let bytes=new Uint8Array(await r.arrayBuffer());
    if(item.client_encrypted){if(bytes.byteLength!==item.size_bytes)throw new Error('Downloaded encrypted backup size does not match the saved backup');if(!vaultKey)throw new Error('Unlock the vault before restoring this file');if(bytes.length<28)throw new Error('Encrypted backup is invalid');const key=await crypto.subtle.importKey('raw',new Uint8Array(vaultKey),'AES-GCM',false,['decrypt']);bytes=new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes.slice(0,12)},key,bytes.slice(12)));}
    else if(bytes.byteLength!==item.size_bytes)throw new Error('Restored file size does not match the saved backup');
    const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes.slice().buffer)),b=>b.toString(16).padStart(2,'0')).join('');
    if(digest!==item.sha256)throw new Error('Restored file checksum does not match the saved backup');
    return {bytes,sha256:digest,blob:new Blob([bytes],{type:item.content_type})};
  },
  async download(token:string, item:Backup, vaultKey?:number[]) {
    const {blob}=await api.restoreBytes(token,item,vaultKey);
    const url = URL.createObjectURL(blob); const a = document.createElement('a');
    a.href = url; a.download = item.original_filename; document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
  },
  async downloadVersion(token:string,version:FileVersion,vaultKey?:number[]) {
    if(version.is_deleted||version.expired||!version.backup_id)throw new Error('This version is deleted or expired');
    const r=await fetch(`${API_BASE}/backups/versions/${version.id}/download`,{headers:{Authorization:`Bearer ${token}`}});
    if(!r.ok){let message='Version restore failed';try{message=(await r.json()).detail||message;}catch{}throw new Error(message);}
    let blob=await r.blob();
    if(version.client_encrypted){if(!vaultKey)throw new Error('Unlock the vault before restoring this version');const bytes=new Uint8Array(await blob.arrayBuffer());if(bytes.length<28)throw new Error('Encrypted version is invalid');const key=await crypto.subtle.importKey('raw',new Uint8Array(vaultKey),'AES-GCM',false,['decrypt']);const plain=await crypto.subtle.decrypt({name:'AES-GCM',iv:bytes.slice(0,12)},key,bytes.slice(12));const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',plain)),b=>b.toString(16).padStart(2,'0')).join('');if(digest!==version.sha256)throw new Error('Restored version checksum does not match');blob=new Blob([plain],{type:version.content_type});}
    const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=version.original_filename;document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);
  },
  restoreVersion: (token:string,versionId:number) => request<{snapshot_id:number;version:FileVersion}>(`/backups/versions/${versionId}/restore`,token,{method:'POST'}),
};
