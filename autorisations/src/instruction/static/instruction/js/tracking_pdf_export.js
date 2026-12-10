/* Export asynchrone : aucune modale ni surcouche pendant la conversion. */
(()=>{
    const initialized=new WeakSet();
    const observedJobs=new Map();
    window.addEventListener('pagehide',()=>{
        observedJobs.clear();
        document.querySelectorAll('[data-tracking-export-status]').forEach(message=>{message.textContent='';message.className='tracking-export-status';});
    });
    function initialize(block){
        if(initialized.has(block))return;
        const endpoint=block.querySelector('[data-tracking-export-url]')?.dataset.trackingExportUrl;
        const wrapper=block.querySelector('[data-tracking-export-action]'),button=wrapper?.querySelector('button');
        const message=block.querySelector('[data-tracking-export-status]');
        if(!endpoint || !button || !message)return;
        initialized.add(block);
        if(block.dataset.trackingCanEdit!=='true'){wrapper.hidden=true;return;}
        wrapper.removeAttribute('title');button.removeAttribute('title');
        const help=document.createElement('div');help.className='tracking-export-help';help.id='export-help-'+crypto.randomUUID();help.setAttribute('role','tooltip');help.hidden=true;document.body.append(help);
        wrapper.setAttribute('aria-describedby',help.id);button.setAttribute('aria-describedby',help.id);
        let helpTimer;
        function positionHelp(){
            if(help.hidden)return;
            if(!block.isConnected){help.hidden=true;return;}
            const viewport=window.visualViewport;
            const left=viewport?.offsetLeft || 0,top=viewport?.offsetTop || 0;
            const width=Math.min(document.documentElement.clientWidth,viewport?.width || innerWidth);
            const height=viewport?.height || document.documentElement.clientHeight;
            const margin=20;
            help.style.maxWidth=Math.max(0,width-2*margin)+'px';
            help.style.maxHeight=Math.max(0,Math.min(320,height-2*margin))+'px';
            help.style.left=left+margin+'px';help.style.top=top+margin+'px';
            const rect=wrapper.getBoundingClientRect();
            help.style.left=Math.max(left+margin,Math.min(rect.left,left+width-help.getBoundingClientRect().width-margin))+'px';
            const below=rect.bottom+8;
            help.style.top=Math.max(top+margin,Math.min(below+help.offsetHeight<=top+height-margin?below:rect.top-help.offsetHeight-8,top+height-help.offsetHeight-margin))+'px';
        }
        const openHelp=()=>{clearTimeout(helpTimer);if(wrapper.dataset.exportReady==='true')return;if(!help.isConnected)document.body.append(help);help.hidden=false;positionHelp();};
        const closeHelp=()=>{help.hidden=true;clearTimeout(helpTimer);};
        const deferClose=()=>{helpTimer=setTimeout(closeHelp,150);};
        wrapper.addEventListener('pointerenter',openHelp);wrapper.addEventListener('pointerleave',deferClose);
        wrapper.addEventListener('focusin',openHelp);wrapper.addEventListener('focusout',deferClose);
        help.addEventListener('pointerenter',()=>clearTimeout(helpTimer));help.addEventListener('pointerleave',deferClose);
        window.addEventListener('resize',positionHelp);
        window.addEventListener('scroll',positionHelp,true);
        window.visualViewport?.addEventListener('resize',positionHelp);
        window.visualViewport?.addEventListener('scroll',positionHelp);
        window.addEventListener('pagehide',()=>{closeHelp();help.remove();});
        document.addEventListener('keydown',event=>{if(event.key==='Escape')closeHelp();});
        message.textContent='';message.className='tracking-export-status';
        if(!observedJobs.has(endpoint))observedJobs.set(endpoint,new Set());
        let state=null,loading=false,submitting=false,timer=null,lastFetch=0;
        const editing=()=>block.querySelector('.document-avec-apercu')?.trackingEditor?.editing;
        function show(text,kind){message.textContent=text;message.className='tracking-export-status '+(kind?'is-'+kind:'');}
        function paint(){
            button.disabled=submitting || loading || !state?.can_export || Boolean(editing());
            wrapper.classList.toggle('is-blocked',!state?.can_export || Boolean(editing()));
            const ready=Boolean(state?.can_export && !editing() && !submitting);
            wrapper.dataset.exportReady=String(ready);
            if(ready){wrapper.title='Convertir en PDF';button.title='Convertir en PDF';closeHelp();}
            else{wrapper.removeAttribute('title');button.removeAttribute('title');}
            const description=editing()?'Enregistrez ou annulez les modifications avant d’exporter.':
                state?.missing?.length?'À compléter avant l’export PDF':
                state?.job && ['en_attente','en_cours'].includes(state.job.statut)?'Export PDF en cours…':
                state?.can_export?'Convertir en PDF':'Vérification des champs obligatoires…';
            help.replaceChildren();const heading=document.createElement('strong');heading.textContent=description;help.append(heading);
            if(state?.missing?.length && !editing()){
                const list=document.createElement('ul');for(const label of state.missing){const item=document.createElement('li');item.textContent=label;list.append(item);}help.append(list);
            }
            button.setAttribute('aria-label','Convertir en PDF');positionHelp();
        }
        function displayJob(){
            const job=state?.job;if(!job)return;
            if(['en_attente','en_cours'].includes(job.statut)){
                if(!observedJobs.has(endpoint))observedJobs.set(endpoint,new Set());
                observedJobs.get(endpoint).add(job.id);show('Export PDF en cours…','pending');
            }
            else if(observedJobs.get(endpoint)?.has(job.id)){
                if(job.statut==='succes')show(job.fichier+' a bien été exporté dans le dossier Work.','success');
                else if(job.statut==='erreur')show(job.erreur || 'L’export PDF a échoué.','error');
            }
        }
        async function fetchState(force=false){
            if(loading || !block.isConnected)return;
            if(!force && Date.now()-lastFetch<3000){paint();return;}
            loading=true;paint();clearTimeout(timer);
            try{
                const response=await fetch(endpoint,{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)});
                const result=await response.json();
                if(!response.ok)throw Error(result.error || 'Export PDF momentanément indisponible.');
                state=result;lastFetch=Date.now();displayJob();
            }catch(error){
                if(state?.job && ['en_attente','en_cours'].includes(state.job.statut))show('Export PDF en cours… Le suivi est momentanément indisponible.','pending');
                else {state=null;show(error.message,'error');}
            }
            finally{
                loading=false;paint();
                if(block.isConnected && state?.job && ['en_attente','en_cours'].includes(state.job.statut))timer=setTimeout(()=>fetchState(true),2000);
            }
        }
        wrapper.addEventListener('pointerenter',()=>fetchState());wrapper.addEventListener('focus',()=>fetchState());
        block.addEventListener('pointerenter',()=>fetchState());
        block.addEventListener('tracking-document-updated',()=>setTimeout(()=>fetchState(true),200));
        block.addEventListener('tracking-edits-saved',()=>fetchState(true));
        button.addEventListener('click',async()=>{
            if(submitting)return;
            if(editing()){paint();show('Enregistrez ou annulez les modifications avant d’exporter.','error');return;}
            await fetchState(true);
            if(!state?.can_export)return;
            const count=state.count || 0;
            closeHelp();
            const previous=count?count+' PDF déjà exporté'+(count>1?'s':'')+' pour cette fiche '+(count>1?'sont présents':'est présent')+' dans Work.\n':'';
            if(!window.confirm('Exporter cette fiche de suivi en PDF ?\n\nLe PDF sera enregistré dans le dossier Work.\nLa conversion prend généralement un peu moins d’une minute.\n\n'+previous+'Un nouveau fichier sera créé sans écraser les précédents.'))return;
            submitting=true;paint();
            try{
                const response=await fetch(endpoint,{method:'POST',credentials:'same-origin',cache:'no-store',
                    headers:{'Content-Type':'application/json','X-CSRFToken':block.querySelector('[name=csrfmiddlewaretoken]')?.value || ''},
                    body:JSON.stringify({confirmed:true,generation:state.generation,version:state.version,count:state.count}),signal:AbortSignal.timeout(20000)});
                const result=await response.json();
                if(!response.ok)throw Error(result.error || 'L’export n’a pas pu être lancé.');
                state={...state,can_export:false,job:result.job};displayJob();
                timer=setTimeout(()=>fetchState(true),1000);
            }catch(error){show(error.message,'error');}
            finally{submitting=false;paint();}
        });
        fetchState(true);
    }
    const scan=node=>{if(node.nodeType!==1)return;if(node.matches('.fiche-suivi-info'))initialize(node);node.querySelectorAll('.fiche-suivi-info').forEach(initialize);};
    const start=()=>{scan(document.body);new MutationObserver(records=>records.forEach(record=>record.addedNodes.forEach(scan))).observe(document.body,{childList:true,subtree:true});};
    if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start);else start();
})();
