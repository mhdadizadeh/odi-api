// Training is always synthetic. Only closed-vocabulary progress is exchanged with the authenticated app.
import './tour-bridge.css';
async function start() {
  const status=document.createElement('aside');status.className='tour-account-status';status.setAttribute('aria-label','Training status');
  const link=document.createElement('a');link.href='/workspace/';link.textContent='Return to repository workspace';
  status.append(link,' · Training uses invented data only. Notes are memory-only until you export; reloading clears them. ');
  const sync=document.createElement('span');sync.setAttribute('role','status');status.append(sync);
  document.body.prepend(status);
  try {
    const response=await fetch('/api/preferences/tour',{credentials:'same-origin',cache:'no-store'});
    if(response.status===401){location.replace('/workspace/');return;}
    if(!response.ok)throw Error('progress');
    let progress=await response.json(),queue=Promise.resolve();
    const memory={'odiapi-demo:tour-progress':progress,'odiapi-demo:tour-language':progress.language};
    const save=()=>{
      const value={version:'product-tour:v1',index:progress.index,language:progress.language,finished:progress.finished};
      sync.textContent='Saving progress…';
      queue=queue.catch(()=>{}).then(async()=>{
        const r=await fetch('/api/preferences/tour',{method:'PUT',credentials:'same-origin',cache:'no-store',keepalive:true,
          headers:{'Content-Type':'application/json'},body:JSON.stringify(value)});
        if(r.status===401){sync.textContent='Session ended. Progress is not saved; return to sign in.';return;}
        if(!r.ok)throw Error('progress');
        sync.textContent='Progress saved to your account.';
      }).catch(()=>{sync.textContent='Progress could not be saved. Stay on this page and retry the step.';});
    };
    window.odiapiTourBridge={
      read:(key,fallback)=>memory[key]??fallback,
      write:(key,value)=>{
        memory[key]=value;
        if(key==='odiapi-demo:tour-progress'){progress={...progress,...value};save();}
        if(key==='odiapi-demo:tour-language'){progress={...progress,language:value};save();}
      },
    };
    await import('../demo/app.jsx');
  } catch {
    const root=document.getElementById('root');
    root.textContent='Training could not start. Return to the workspace, check your session and retry.';
  }
}
start();
