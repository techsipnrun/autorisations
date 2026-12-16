/* Édition des seuls contrôles SDT de la fiche de suivi active. */
window.createTrackingDocxEditor = ({container,popover,frame,render,close,initialSnapshot=null,initialError=''}) => {
    let editing=false,busy=false,snapshot=null,popup=null,zoom=Number(frame.dataset.previewZoom) || ((window.innerWidth<=1536 || window.innerHeight<=850) ? 1 : 1.1);
    const changes={};
    let destroyed=false;
    const endpoint=container.closest('.fiche-suivi-info').dataset.trackingEditUrl;
    const canEdit=container.closest('.fiche-suivi-info').dataset.trackingCanEdit==='true';
    const toolbar=document.createElement('div'),status=document.createElement('p');
    toolbar.className='tracking-editor-toolbar';status.className='tracking-editor-status';status.setAttribute('role','status');
    if(!document.getElementById('tracking-editor-style')) {
        const style=document.createElement('style');style.id='tracking-editor-style';style.textContent=`
        .tracking-editor-toolbar{display:flex;align-items:center;gap:.35rem;min-height:26px;flex-wrap:wrap;padding-bottom:4px}
        .tracking-editor-toolbar button,.tracking-editor-popup button{border:1px solid #becabd;border-radius:5px;background:white;color:#263d2a;padding:.3rem .55rem;cursor:pointer;font:inherit;font-size:.85rem;transform:none!important}
        .tracking-editor-toolbar button:hover,.tracking-editor-popup button:hover{background:#eef3ed}
        .tracking-editor-toolbar button{min-height:26px;line-height:1.2;padding:.2rem .5rem;font-size:.8rem;margin:0;box-shadow:none}
        .tracking-editor-toolbar button.tracking-editor-icon{display:inline-flex;align-items:center;justify-content:center;width:26px;height:26px;min-width:26px;padding:3px;background:transparent;border-color:transparent}
        .tracking-editor-toolbar button.tracking-editor-icon:hover{background:#eef3ed;border-color:#becabd}
        .tracking-editor-zoom button.tracking-editor-icon{font-size:1.25rem;line-height:1;padding:0}
        .tracking-editor-zoom button.tracking-editor-icon span{display:block;line-height:1;transform:translateY(-1px)}
        .tracking-editor-toolbar button[hidden]{display:none}
        .tracking-editor-toolbar button:disabled{opacity:.5;cursor:default}
        .tracking-editor-zoom{display:flex;align-items:center;gap:2px;margin-left:auto;margin-right:.6rem}
        .tracking-editor-status{margin:0 0 4px;font-size:.8rem;color:#984400;max-width:100%;overflow-wrap:anywhere}
        .tracking-editor-popup{position:fixed;z-index:2147483640;box-sizing:border-box;width:360px;max-width:calc(100vw - 24px);padding:.75rem;background:white;border:1px solid #8aab92;border-radius:7px;box-shadow:0 4px 20px #0003;color:#243b2b;font:14px Arial,sans-serif}
        .tracking-editor-popup label{display:block;font-weight:bold;margin-bottom:.5rem}.tracking-editor-popup input,.tracking-editor-popup textarea,.tracking-editor-popup select{box-sizing:border-box;width:100%;font:inherit;margin:0 0 .5rem;padding:.4rem;border:1px solid #aaa;border-radius:4px}.tracking-editor-popup textarea{min-height:70px}.tracking-editor-popup button{margin-right:.4rem}`;
        document.head.append(style);
        style.textContent+=`
        .tracking-editor-popup textarea{resize:vertical;max-width:100%;min-width:100%}
        .tracking-editor-toolbar button.tracking-editor-confirm,.tracking-editor-popup button.tracking-editor-confirm{background:#e8f3e5;border-color:#94b68e;color:#285d32}
        .tracking-editor-toolbar button.tracking-editor-confirm:hover,.tracking-editor-popup button.tracking-editor-confirm:hover{background:#d9ebd4}
        .tracking-editor-toolbar button.tracking-editor-cancel,.tracking-editor-popup button.tracking-editor-cancel{background:#fff0ed;border-color:#e3b4ad;color:#9b4138}
        .tracking-editor-toolbar button.tracking-editor-cancel:hover,.tracking-editor-popup button.tracking-editor-cancel:hover{background:#fbe2dc}`;
    }
    const button=(label,fn)=>{const b=document.createElement('button');b.type='button';b.textContent=label;if(['Appliquer','Enregistrer'].includes(label))b.className='tracking-editor-confirm';if(label==='Annuler')b.className='tracking-editor-cancel';b.addEventListener('click',fn);return b;};
    const save=button('Enregistrer',saveEdits),cancel=button('Annuler',cancelEdit),cross=button('×',close);
    cross.className='tracking-editor-close tracking-editor-icon';cross.title='Fermer l’aperçu';cross.setAttribute('aria-label',cross.title);
    cross.innerHTML='<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>';
    const zoomGroup=document.createElement('div');zoomGroup.className='tracking-editor-zoom';
    const minus=button('−',()=>changeZoom(-.1)),plus=button('+',()=>changeZoom(.1));
    for(const [b,title] of [[minus,'Dézoomer'],[plus,'Zoomer']]) {b.title=title;b.setAttribute('aria-label',title);b.className='tracking-editor-icon';const symbol=document.createElement('span');symbol.textContent=b.textContent;symbol.setAttribute('aria-hidden','true');b.replaceChildren(symbol);}
    zoomGroup.append(minus,plus);
    toolbar.append(save,cancel,zoomGroup,cross);
    const loading=document.createElement('div'),loadingText=document.createElement('span'),gif=document.createElement('img');
    loading.style.cssText='position:fixed;z-index:2147483645;background:#ffffffe6;display:none;align-items:center;justify-content:center;flex-direction:column;gap:12px;border-radius:8px';
    loading.setAttribute('role','status');gif.src=container.closest('.fiche-suivi-info').dataset.trackingLoadingUrl;gif.width=48;gif.height=48;
    gif.alt='';loading.append(gif,loadingText);
    function positionLoading(){const rect=popover.getBoundingClientRect();Object.assign(loading.style,{left:rect.left+'px',top:rect.top+'px',width:rect.width+'px',height:rect.height+'px'});}
    function showLoading(text){loadingText.textContent=text;loading.style.display='flex';positionLoading();document.body.append(loading);}
    window.addEventListener('resize',positionLoading);
    async function redraw(value){
        const scroll=frame.contentDocument?.scrollingElement,top=scroll?.scrollTop || 0,left=scroll?.scrollLeft || 0;
        frame=await render(value);paint();
        frame.contentDocument.scrollingElement.scrollTop=top;frame.contentDocument.scrollingElement.scrollLeft=left;
        return frame;
    }
    function changeZoom(delta) {
        if(popup) {popup.apply();if(popup) return;}
        zoom=Math.max(.5,Math.min(2,Math.round((zoom+delta)*10)/10));paint();
    }
    const dirty=()=>Object.keys(changes).length>0 || Boolean(popup?.dirty());
    const removePopup=()=>{popup?.element.remove();popup=null;};
    function paint() {
        if(destroyed)return;
        save.hidden=cancel.hidden=!dirty();
        [save,cancel,cross].forEach(b=>b.disabled=busy);
        frame.contentDocument?.querySelectorAll('[data-signature-action]').forEach(action=>action.hidden=dirty() || busy);
        popover.prepend(toolbar,status);
        status.hidden=!status.textContent;
        frame.style.height=`calc(100% - ${toolbar.offsetHeight+(status.hidden ? 0 : status.offsetHeight+4)}px)`;
        minus.disabled=busy || zoom<=.5;plus.disabled=busy || zoom>=2;
        frame.dataset.previewZoom=String(zoom);
        frame.dispatchEvent(new Event('tracking-preview-zoom'));
    }
    async function request(payload) {
        const csrf=document.querySelector('[name=csrfmiddlewaretoken]')?.value;
        const response=await fetch(endpoint,{method:'POST',credentials:'same-origin',cache:'no-store',
            headers:{'Content-Type':'application/json','X-CSRFToken':csrf || ''},body:JSON.stringify(payload),signal:AbortSignal.timeout(60000)});
        const result=await response.json().catch(()=>({error:'Réponse du serveur indisponible.'}));
        if(!response.ok) {const error=Error(result.error || 'Enregistrement impossible.');error.code=result.code;throw error;}
        return result;
    }
    function bindFields() {
        frame.contentDocument.addEventListener('click',event=>{
            const control=event.target.closest('[data-tracking-control]');if(control) showInput(control);
        });
        frame.contentDocument.addEventListener('keydown',event=>{
            if(event.key==='Escape') {event.preventDefault();if(popup) removePopup();else close();}
            if(['Enter',' '].includes(event.key) && event.target.matches('[data-tracking-control]')) {event.preventDefault();showInput(event.target);}
        });
    }
    function showUnavailable(control,message){
        removePopup();
        const panel=document.createElement('div');panel.className='tracking-editor-popup';panel.setAttribute('role','alert');
        const title=document.createElement('strong');title.textContent='Modification indisponible';
        const detail=document.createElement('p');detail.textContent=message;detail.style.marginBottom='.5rem';
        panel.append(title,detail,button('Fermer',()=>{removePopup();control.blur();paint();}));document.body.append(panel);
        const rect=control.getBoundingClientRect(),outer=frame.getBoundingClientRect();
        panel.style.left=Math.max(12,Math.min(outer.left+rect.left,innerWidth-panel.offsetWidth-12))+'px';
        panel.style.top=Math.max(12,Math.min(outer.top+rect.bottom+5,innerHeight-panel.offsetHeight-12))+'px';
        popup={element:panel,dirty:()=>false,apply:()=>removePopup()};
        panel.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();removePopup();control.blur();paint();}});
        panel.querySelector('button').focus();
    }
    async function showInput(control) {
        if(busy) return;
        if(popup?.dirty() && !window.confirm('Abandonner la saisie de ce champ ?')) return;
        removePopup();
        busy=true;paint();control.setAttribute('aria-busy','true');
        try{await request({action:'check'});}
        catch(error){if(!destroyed)showUnavailable(control,error.message);return;}
        finally{control.removeAttribute('aria-busy');busy=false;paint();}
        if(destroyed)return;
        const item=snapshot.controls.find(item=>item.key===control.dataset.trackingControl);if(!item) return;
        const panel=document.createElement('div');panel.className='tracking-editor-popup';panel.setAttribute('role','dialog');panel.setAttribute('aria-label',item.label);
        const label=document.createElement('label');label.textContent=item.label;label.htmlFor='tracking-control-input';
        const input=document.createElement(item.type==='choice' ? 'select' : item.type==='date' ? 'input' : 'textarea');
        input.id='tracking-control-input';if(item.type==='date') input.type='date';
        if(item.type==='choice') for(const value of ['',...item.choices]) input.add(new Option(value || 'À renseigner',value));
        const original=Object.hasOwn(changes,item.key) ? changes[item.key] : item.value;
        input.value=original;input.maxLength=10000;
        const apply=()=>{
            if(!input.reportValidity()) return;
            if(input.value===item.value) delete changes[item.key];else changes[item.key]=input.value;
            let displayed=input.value;
            if(input.type==='date' && input.value){
                const [year,month,day]=input.value.split('-');
                displayed=[day,month,item.date_format==='dd/MM/yy' ? year.slice(-2) : year].join('/');
            }
            control.textContent=displayed;
            if(!input.value.trim()) control.textContent=(item.placeholder || '').replace(/\s+/g,' ').trim();
            control.classList.toggle('is-changed',Object.hasOwn(changes,item.key));removePopup();control.focus();
            control.classList.toggle('is-empty',!input.value.trim());paint();
            if(input.value.trim() && control.dataset.expandedEmpty){
                for(const property of ['width','minWidth','minHeight','height','whiteSpace','lineHeight'])control.style[property]='';
                delete control.dataset.expandedEmpty;
            }
        };
        panel.append(label,input,button('Appliquer',apply),button('Annuler',()=>{removePopup();control.focus();paint();}));
        document.body.append(panel);
        const r=control.getBoundingClientRect(),f=frame.getBoundingClientRect();
        panel.style.left=Math.max(12,Math.min(f.left+r.left,innerWidth-panel.offsetWidth-12))+'px';
        panel.style.top=Math.max(12,Math.min(f.top+r.bottom+5,innerHeight-panel.offsetHeight-12))+'px';
        popup={element:panel,dirty:()=>input.value!==original,apply};
        input.addEventListener('input',paint);input.addEventListener('change',paint);
        panel.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();removePopup();control.focus();paint();}});
        input.focus();
    }
    async function cancelEdit() {
        if(dirty() && !window.confirm('Abandonner les modifications non enregistrées ?')) return;
        removePopup();busy=true;paint();
        try {for(const key of Object.keys(changes)) delete changes[key];status.textContent='';snapshot=await request({action:'open'});frame=await redraw(snapshot);editing=true;bindFields();}
        catch(error){status.textContent=error.message;}
        finally{busy=false;paint();}
    }
    async function saveEdits() {
        popup?.apply();
        if(!Object.keys(changes).length) {removePopup();return true;}
        busy=true;status.textContent='';paint();showLoading('Enregistrement en cours…');let saved=false;
        try {
            const deadline=Date.now()+60000;
            while(true){
                try {await request({action:'save',version:snapshot.version,generation:snapshot.generation,changes,
                    original_values:Object.fromEntries(snapshot.controls.filter(item=>Object.hasOwn(changes,item.key)).map(item=>[item.key,item.value]))});break;}
                catch(error){if(error.code!=='tracking_busy' || Date.now()>=deadline)throw error;
                    showLoading('Actualisation de la fiche de suivi en cours…');await new Promise(resolve=>setTimeout(resolve,1000));}
            }
            saved=true;
            container.closest('.fiche-suivi-info').dispatchEvent(new CustomEvent('tracking-edits-saved',{bubbles:true}));
            for(const key of Object.keys(changes)) delete changes[key];editing=false;snapshot=null;
            status.textContent='';
            snapshot=await request({action:'open'});frame=await redraw(snapshot);editing=true;bindFields();
        }catch(error){status.textContent=saved ? 'Modifications enregistrées. Rouvrez l’aperçu pour afficher la nouvelle version.' : error.message+' Vos saisies sont conservées.';}
        finally{loading.remove();busy=false;paint();}
        return saved;
    }
    let closing=false;
    function canClose() {
        if(busy || closing)return false;
        if(!dirty())return true;
        return confirmClose();
    }
    async function confirmClose(signing=false) {
        closing=true;
        try {
            const answer=await new Promise(resolve=>{
                const dialog=document.createElement('dialog');
                dialog.className='tracking-save-dialog';
                dialog.setAttribute('aria-modal','true');
                dialog.setAttribute('aria-label','Enregistrer les modifications');
                dialog.style.cssText='position:fixed;inset:0;margin:auto!important;width:420px;max-width:calc(100vw - 32px);box-sizing:border-box;padding:1.5rem;border:1px solid #cad7ce;border-radius:12px;background:white;color:#263d2a;box-shadow:0 12px 48px #0003;font:15px/1.5 Arial,sans-serif';
                const style=document.createElement('style');
                style.textContent='.tracking-save-dialog::backdrop{background:rgb(20 35 26 / 45%)}.tracking-save-dialog p{margin:0 0 1.25rem;font-weight:600}.tracking-save-dialog button{font:inherit;padding:.5rem 1.15rem;border:1px solid #94b68e;border-radius:6px;background:#e8f3e5;color:#285d32;cursor:pointer}.tracking-save-dialog button:last-child{border-color:#e3b4ad;background:#fff0ed;color:#9b4138}.tracking-save-dialog button:focus-visible{outline:2px solid #356247;outline-offset:3px}';
                const question=document.createElement('p');question.textContent=signing ? 'Enregistrer les modifications et signer la fiche ?' : 'Souhaitez-vous enregistrer les modifications apportées ?';
                const finish=value=>{dialog.close();dialog.remove();resolve(value);};
                const actions=document.createElement('div');actions.style.cssText='display:flex;justify-content:flex-end;gap:.75rem';
                actions.append(button(signing ? 'Enregistrer et signer' : 'OUI',()=>finish(true)),button(signing ? 'Annuler' : 'NON',()=>finish(false)));
                dialog.append(style,question,actions);
                dialog.addEventListener('cancel',event=>{event.preventDefault();finish(null);});
                document.body.append(dialog);dialog.showModal();
            });
            if(answer===null)return false;
            if(!answer)return !signing;
            return await saveEdits()===true;
        } finally {closing=false;}
    }
    const beforeUnload=event=>{if(dirty() || busy){event.preventDefault();event.returnValue='';}};
    window.addEventListener('beforeunload',beforeUnload);
    paint();
    snapshot=initialSnapshot;status.textContent=initialError;
    if(canEdit && snapshot){editing=true;bindFields();}
    paint();
    const ready=Promise.resolve();
    return {ready,get editing(){return dirty() || busy || Boolean(popup);},canClose,
        prepareSigning:()=>{
            if(busy || closing)return false;
            if(!dirty()){removePopup();return true;}
            return confirmClose(true);
        },
        setSigningState:(value,message)=>{busy=value;status.textContent=message;paint();},
        clearMessage:message=>{if(!destroyed && status.textContent===message){status.textContent='';paint();}},
        destroy:()=>{destroyed=true;loading.remove();removePopup();window.removeEventListener('resize',positionLoading);window.removeEventListener('beforeunload',beforeUnload);}};
};
