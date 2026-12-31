import { useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { invoke } from '@tauri-apps/api/core';
import { ArrowDownToLine, CalendarDays, CheckCircle2, ClipboardList, FileText, FolderOpen, FolderSync, LayoutDashboard, Plus, RefreshCw, Search, Settings2, ShieldAlert, Wrench, X } from 'lucide-react';
import './style.css';
import './settings.css';

type Row = {id:string;title:string;activity_type:string;status:string;sap_order:string;summary:string;created_at:string};
type SourceMode = 'local' | 'shared';
type Settings = {mode:SourceMode;folder:string;writable:boolean};
type ActiveSettings = Settings & {path:string;local_folder:string;warning:string|null};
type Check = Settings & {path:string;exists:boolean;revision:number|null;readable:boolean;write_available:boolean;issue:string|null};
type Snapshot = {revision:number;writable:boolean;activities:Row[];source:string;source_path:string;mode:SourceMode};
type Draft = {id:string;title:string;kind:string;sap:string;summary:string};
const empty = (): Draft => ({id:crypto.randomUUID(),title:'',kind:'PREVENTIVE',sap:'-',summary:''});
const typeName = (kind:string) => kind === 'PREVENTIVE' ? 'Preventivo' : 'Correctivo';
const errorText = (e:unknown) => e instanceof Error ? e.message : String(e);
const native = '__TAURI_INTERNALS__' in window;
const sourceName = (mode:SourceMode) => mode==='shared'?'Carpeta sincronizada':'Excel local';

async function request(path:string, options:RequestInit={}){
  let res:Response;
  if(native){
    const reply=await invoke<{status:number;content_type:string;body:number[]}>('local_request',{path,method:options.method??'GET',body:options.body??null});
    res=new Response(new Uint8Array(reply.body),{status:reply.status,headers:{'Content-Type':reply.content_type}});
  } else {
    res=await fetch('http://127.0.0.1:8765'+path,{...options,headers:{Authorization:'Bearer desktop-poc-local-preview','Content-Type':'application/json',...options.headers}});
  }
  if(!res.ok){
    const body=await res.json().catch(()=>({detail:'No se pudo consultar el servicio.'}));
    throw Object.assign(Error(typeof body.detail==='string'?body.detail:'Verifica los campos.'),{status:res.status});
  }
  return res;
}

function DataConfiguration({active,onApplied,onBack}:{active?:ActiveSettings;onApplied:(value:ActiveSettings)=>Promise<void>;onBack:()=>void}){
  const [form,setForm]=useState<Settings>(active?{mode:active.mode,folder:active.folder,writable:active.writable}:{mode:'local',folder:'',writable:true});
  const [check,setCheck]=useState<Check>();
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  const update=(patch:Partial<Settings>)=>{setForm(old=>({...old,...patch}));setCheck(undefined);setError('');};
  const changeMode=(mode:SourceMode)=>update(mode==='local'?{mode,folder:active?.local_folder??'',writable:true}:{mode,folder:active?.mode==='shared'?active.folder:'',writable:false});
  async function choose(){
    try {const path=await invoke<string|null>('pick_data_folder',{current:form.folder||null});if(path)update({folder:path});}
    catch(e){setError(errorText(e));}
  }
  async function openFolder(){try{await invoke('open_data_folder',{path:form.folder});}catch(e){setError(errorText(e));}}
  async function verify(){
    setBusy(true);setError('');setCheck(undefined);
    try{setCheck(await (await request('/api/config/check',{method:'POST',body:JSON.stringify(form)})).json());}
    catch(e){setError(errorText(e));}
    finally{setBusy(false);}
  }
  async function save(){
    if(!check||check.issue)return;
    setBusy(true);setError('');
    try{const result=await (await request('/api/config',{method:'POST',body:JSON.stringify({...form,initialize:!check.exists})})).json();await onApplied(result);}
    catch(e){setError(errorText(e));}
    finally{setBusy(false);}
  }
  const canSave=!!check&&!check.issue&&(check.readable||(!check.exists&&form.writable&&check.write_available))&&(!form.writable||check.write_available);
  return <main className="settings-main">
    <header><div><p className="eyebrow">ADMINISTRACIÓN LOCAL</p><h1>Configuración de datos</h1></div><button className="outline" onClick={onBack}>Volver a actividades</button></header>
    <section className="settings-section">
      <h2>Fuente activa</h2>
      <div className="active-source"><FolderSync size={24}/><div><b>{active?sourceName(active.mode):'No disponible'}</b><div className="path-text">{active?.path??'—'}</div><small>{active?.writable?'Estación escritora':'Solo consulta'}</small></div></div>
      {active?.warning&&<div className="error settings-alert">{active.warning}</div>}
    </section>
    <section className="settings-section">
      <h2>Origen de los datos</h2>
      <div className="source-options">
        <label className={'source-option '+(form.mode==='local'?'chosen':'')}><input type="radio" name="source-mode" checked={form.mode==='local'} onChange={()=>changeMode('local')} disabled={busy}/><div><b>Local</b><small>Libro de prueba privado de este equipo</small></div></label>
        <label className={'source-option '+(form.mode==='shared'?'chosen':'')}><input type="radio" name="source-mode" checked={form.mode==='shared'} onChange={()=>changeMode('shared')} disabled={busy}/><div><b>SharePoint / OneDrive</b><small>Carpeta ya sincronizada en el Explorador</small></div></label>
      </div>
      <label className="setting-label" htmlFor="data-folder">Carpeta de datos</label>
      <div className="path-row"><input id="data-folder" value={form.folder} placeholder="Selecciona o pega la ruta de la carpeta" readOnly={form.mode==='local'} disabled={busy} onChange={e=>update({folder:e.target.value})} title={form.folder}/>{native&&form.mode==='shared'&&<button className="outline" onClick={choose} disabled={busy}><FolderOpen size={17}/> Seleccionar</button>}{native&&<button className="icon" onClick={openFolder} disabled={!form.folder||busy} title="Abrir carpeta en el Explorador"><FolderOpen size={20}/></button>}</div>
      <label className="setting-label" htmlFor="access-mode">Modo de acceso</label>
      <select id="access-mode" value={form.writable?'writer':'reader'} onChange={e=>update({writable:e.target.value==='writer'})} disabled={busy}><option value="reader">Solo consulta</option><option value="writer">Estación escritora</option></select>
      {form.mode==='shared'&&<div className="status settings-status"><ShieldAlert size={19}/><span>Utiliza una sola estación escritora. La comprobación es local; OneDrive determina la sincronización con SharePoint.</span></div>}
      {check&&<div className="check-result" role="status"><div><b>Archivo</b><span className="path-text">{check.path}</span></div><div><b>Revisión</b><span>{check.revision??'Aún no existe'}</span></div><div><b>Lectura</b><span>{check.readable?'Disponible':check.exists?'No disponible':'Libro nuevo'}</span></div><div><b>Escritura local</b><span>{form.writable?(check.write_available?'Disponible':'No disponible'):'No solicitada'}</span></div>
        {check.issue?<div className="error settings-alert">{check.issue}</div>:<div className="success settings-alert"><CheckCircle2 size={18}/>{check.exists?'Libro de prueba compatible.':'Carpeta disponible. Se puede crear un libro de prueba vacío.'}</div>}
      </div>}
      {error&&<div className="error settings-alert" role="alert">{error}</div>}
      <div className="settings-actions"><button className="outline" onClick={verify} disabled={busy||(form.mode==='shared'&&!form.folder)}><RefreshCw size={17}/> Verificar conexión</button><button className="primary" onClick={save} disabled={busy||!canSave}>{check&&!check.exists?'Crear libro y guardar':'Guardar configuración'}</button></div>
    </section>
  </main>
}

function App(){
  const [state,setState]=useState<Snapshot>();const [config,setConfig]=useState<ActiveSettings>();
  const [view,setView]=useState<'activities'|'settings'>('activities');
  const [draft,setDraft]=useState<Draft>(empty);const [base,setBase]=useState(0);const [basePath,setBasePath]=useState('');
  const [search,setSearch]=useState('');const [filter,setFilter]=useState('ALL');
  const [editing,setEditing]=useState(false);const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');const [message,setMessage]=useState('');const [pdf,setPdf]=useState<string>();const [conflict,setConflict]=useState(false);
  async function refresh(){
    setError('');
    try {const value=await (await request('/api/config')).json() as ActiveSettings;setConfig(value);const snapshot=await (await request('/api/status')).json() as Snapshot;setState(snapshot);return snapshot;}
    catch(e){setError(errorText(e));setState(undefined);}
  }
  useEffect(()=>{let cancelled=false;(async()=>{let failure:unknown;for(let i=0;i<90;i++){
    try {const value=await (await request('/api/config')).json() as ActiveSettings;if(cancelled)return;setConfig(value);await refresh();return;}
    catch(e){failure=e;await new Promise(r=>setTimeout(r,450));}
  }if(!cancelled)setError(`No se pudo conectar al servicio local: ${errorText(failure)}`);})();return()=>{cancelled=true};},[]);
  useEffect(()=>()=>{if(pdf) URL.revokeObjectURL(pdf)},[pdf]);
  const rows=useMemo(()=>(state?.activities??[]).filter(r=>(filter==='ALL'||r.activity_type===filter)&&`${r.title} ${r.sap_order}`.toLowerCase().includes(search.toLowerCase())).reverse(),[state,search,filter]);
  function open(){setDraft({...empty(),kind:filter==='CORRECTIVE'?'CORRECTIVE':'PREVENTIVE'});setBase(state?.revision??0);setBasePath(state?.source_path??'');setEditing(true);setError('');setMessage('');setConflict(false);}
  async function save(){setBusy(true);setError('');try{await request('/api/drafts',{method:'POST',body:JSON.stringify({...draft,revision:base,source_path:basePath})});await refresh();setEditing(false);setMessage('Borrador guardado en el libro de prueba.');}catch(e){setError(errorText(e));setConflict((e as {status?:number}).status===409);}finally{setBusy(false);}}
  async function preview(id:string){setError('');try{setPdf(URL.createObjectURL(await (await request(`/api/drafts/${id}/pdf`)).blob()));}catch(e){setError(errorText(e));}}
  function navigate(kind:string){if(editing||busy)return;setView('activities');setFilter(kind);}
  async function applied(value:ActiveSettings){setConfig(value);setState(undefined);setSearch('');setFilter('ALL');setMessage('Configuración guardada.');setView('activities');await refresh();}
  const navClass=(kind:string)=>'nav '+(view==='activities'&&filter===kind?'active':'');
  return <div className="app">
    <aside className="sidebar"><div className="brand"><span className="brand-icon"><Wrench size={21}/></span><div><b>MaintenanceApp</b><small>DESKTOP / PILOTO</small></div></div><div className="nav-label">PRUEBA DE CONCEPTO</div>
      <button className={navClass('ALL')} onClick={()=>navigate('ALL')}><LayoutDashboard size={19}/> Actividades</button>
      <button className={navClass('PREVENTIVE')} onClick={()=>navigate('PREVENTIVE')}><ClipboardList size={19}/> Preventivos</button>
      <button className={navClass('CORRECTIVE')} onClick={()=>navigate('CORRECTIVE')}><Wrench size={19}/> Correctivos</button>
      <button className={'nav '+(view==='settings'?'active':'')} onClick={()=>{if(!editing&&!busy)setView('settings')}}><Settings2 size={19}/> Configuración de datos</button>
      <div className="side-bottom"><FolderSync size={18}/><span>{config?sourceName(config.mode):'Excel'}<small>Entorno sintético</small></span></div>
    </aside>
    {view==='settings'?<DataConfiguration key={config?.path??'unavailable'} active={config} onApplied={applied} onBack={()=>setView('activities')}/>:<main>
      <header><div><p className="eyebrow">GESTIÓN DE MANTENIMIENTO</p><h1>Actividades</h1></div><button className="outline" onClick={refresh} title="Actualizar libro"><RefreshCw size={17}/> Actualizar</button><button className="primary" disabled={!state?.writable} onClick={open}><Plus size={19}/> Nuevo borrador</button></header>
      <div className="status"><ShieldAlert size={18}/><span>Prueba de concepto · sin datos operativos ni autorización de trabajos.</span><span className="status-right">{state?`${state.writable?'Estación escritora':'Solo consulta'} · Rev. ${state.revision}`:error?'Sin conexión':'Conectando…'}</span></div>
      <section className="metrics"><div><CalendarDays size={22}/><span>Total de actividades<strong>{state?.activities.length??'—'}</strong></span></div><div><ClipboardList size={22}/><span>Preventivos<strong>{state?.activities.filter(r=>r.activity_type==='PREVENTIVE').length??'—'}</strong></span></div><div><Wrench size={22}/><span>Correctivos<strong>{state?.activities.filter(r=>r.activity_type==='CORRECTIVE').length??'—'}</strong></span></div></section>
      <section className="table-section"><div className="table-toolbar"><h2>Borradores</h2><div className="search"><Search size={17}/><input placeholder="Actividad o SAP" value={search} onChange={e=>setSearch(e.target.value)}/></div><select value={filter} onChange={e=>setFilter(e.target.value)}><option value="ALL">Todos los tipos</option><option value="PREVENTIVE">Preventivos</option><option value="CORRECTIVE">Correctivos</option></select></div>
      {message&&<div className="success"><CheckCircle2 size={17}/>{message}</div>}{error&&!editing&&<div className="error" role="alert">{error}</div>}
      <table><thead><tr><th>Actividad</th><th>Tipo</th><th>SAP</th><th>Estado</th><th>Fecha de registro</th><th>PDF</th></tr></thead><tbody>{rows.map(r=><tr key={r.id}><td><div className="row-name"><FileText size={19}/>{r.title}</div></td><td>{typeName(r.activity_type)}</td><td>{r.sap_order}</td><td><span className="badge">Borrador</span></td><td>{new Date(r.created_at).toLocaleDateString('es-PE')}</td><td><button className="icon" title="Ver PDF de prueba" onClick={()=>preview(r.id)}><FileText size={19}/></button></td></tr>)}</tbody></table>
      {!rows.length&&<div className="empty"><ClipboardList size={38}/><h3>{state?'No hay borradores':error?'Libro no disponible':'Cargando libro'}</h3><p>{state?.writable?'Crea un borrador para probar el flujo.':error?'Revisa la configuración de datos.':'Los borradores aparecerán aquí.'}</p></div>}
      <footer>{rows.length} registros <span title={state?.source_path}>Fuente: {state?.source??'—'}</span></footer></section></main>}
    {editing&&<div className="overlay"><form className="dialog" onSubmit={e=>{e.preventDefault();save()}}><div className="dialog-title"><h2>Nuevo borrador</h2><button type="button" className="icon" title="Cerrar" onClick={()=>setEditing(false)}><X/></button></div><label>Tipo de actividad<select value={draft.kind} onChange={e=>setDraft({...draft,kind:e.target.value})}><option value="PREVENTIVE">Preventivo</option><option value="CORRECTIVE">Correctivo</option></select></label><label>Título<input required maxLength={280} value={draft.title} onChange={e=>setDraft({...draft,title:e.target.value})}/></label><label>Código SAP<input maxLength={120} value={draft.sap} onChange={e=>setDraft({...draft,sap:e.target.value})}/></label><label>Observaciones<textarea required maxLength={2000} value={draft.summary} onChange={e=>setDraft({...draft,summary:e.target.value})}/></label>{error&&<div className="error" role="alert">{error}{conflict&&<button type="button" className="outline" onClick={async()=>{const s=await refresh();if(s&&s.source_path===basePath){setBase(s.revision);setConflict(false);setMessage('Libro actualizado; revisa el borrador antes de guardar.')}else if(s)setError('La fuente cambió; cancela este borrador antes de usar la nueva.')}}>Actualizar revisión</button>}</div>}<div className="dialog-actions"><button type="button" className="outline" onClick={()=>setEditing(false)}>Cancelar</button><button className="primary" disabled={busy||conflict||!draft.title.trim()||!draft.summary.trim()}>{busy?'Guardando…':'Guardar borrador'}</button></div></form></div>}
    {pdf&&<div className="overlay"><div className="pdf-dialog"><div className="dialog-title"><h2>PDF de prueba</h2><a className="outline" href={pdf} download="MaintenanceApp-POC.pdf"><ArrowDownToLine size={17}/> Descargar</a><button className="icon" title="Cerrar PDF" onClick={()=>setPdf(undefined)}><X/></button></div><iframe title="Vista previa PDF" src={pdf}/></div></div>}
  </div>
}

createRoot(document.getElementById('root')!).render(<App/>);
