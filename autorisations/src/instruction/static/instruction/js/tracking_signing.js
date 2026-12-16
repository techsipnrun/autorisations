document.addEventListener('tracking-sign-request',async event=>{
    const block=event.target.closest?.('.fiche-suivi-info');if(!block)return;
    const role=event.detail?.role;if(!['instructeur','valideur'].includes(role))return;
    const status=block.querySelector('[data-tracking-sign-status]');
    const editor=block.querySelector('.document-avec-apercu')?.trackingEditor;
    const message=text=>{if(status)status.textContent=text;};
    if(block.dataset.signing)return;
    block.dataset.signing='1';
    try {
        if(editor && !await editor.prepareSigning()) {delete block.dataset.signing;return;}
    } catch(error) {delete block.dataset.signing;message(error.message);return;}
    message('');editor?.setSigningState(true,'');
    const popover=block.querySelector('.document-apercu-popover');
    const loading=document.createElement('div'),gif=document.createElement('img');
    loading.className='tracking-sign-loading';loading.setAttribute('role','status');loading.setAttribute('aria-label','Signature en cours');
    loading.style.cssText='position:fixed;z-index:2147483645;background:#ffffffe6;display:flex;align-items:center;justify-content:center;border-radius:8px';
    gif.src=block.dataset.trackingLoadingUrl;gif.width=48;gif.height=48;gif.alt='Signature en cours';loading.append(gif);
    const position=()=>{if(!popover)return;const rect=popover.getBoundingClientRect();Object.assign(loading.style,{left:rect.left+'px',top:rect.top+'px',width:rect.width+'px',height:rect.height+'px'});};
    position();document.body.append(loading);window.addEventListener('resize',position);
    try{
        const data=new FormData();data.set('role',role);
        data.set('csrfmiddlewaretoken',block.querySelector('[name=csrfmiddlewaretoken]')?.value || '');
        const response=await fetch(block.dataset.trackingSignUrl,{method:'POST',credentials:'same-origin',body:data,signal:AbortSignal.timeout(60000)});
        const result=await response.json().catch(()=>({error:response.status===403?'Vous n’êtes pas affecté à ce rôle sur le dossier.':'Réponse indisponible. Rechargez la page pour vérifier la signature.'}));
        if(!response.ok)throw Error(result.error||'Signature impossible.');
        const refresh=new URL(block.dataset.trackingRefreshUrl,location.origin);refresh.searchParams.set('block','1');
        const fresh=await fetch(refresh,{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(20000)});
        if(!fresh.ok)throw Error('Signature enregistrée. Rechargez la page pour actualiser l’affichage.');
        const payload=await fresh.json();
        if(payload.html){
            const host=document.createElement('div');host.innerHTML=payload.html;
            const next=host.querySelector('.fiche-suivi-info');
            if(next)block.dataset.trackingSignatureRoles=next.dataset.trackingSignatureRoles || '';
            const signatures=host.querySelector('.fiche-suivi-signatures');
            if(signatures)block.querySelector('.fiche-suivi-signatures')?.replaceWith(signatures);
        }
        editor?.setSigningState(false,'');
        const detail={};
        block.dispatchEvent(new CustomEvent('tracking-document-updated',{bubbles:true,detail}));
        await detail.ready;
    }catch(error){
        message(error.message);editor?.setSigningState(false,error.message);
        setTimeout(()=>{if(status?.textContent===error.message)status.textContent='';editor?.clearMessage(error.message);},10000);
    }
    finally{delete block.dataset.signing;loading.remove();window.removeEventListener('resize',position);}
});
