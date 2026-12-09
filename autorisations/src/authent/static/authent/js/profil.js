document.addEventListener('DOMContentLoaded',()=>{
    const file=document.getElementById('signature-file'), preview=document.getElementById('signature-preview');
    let localUrl;
    const originalSrc=preview?.getAttribute('src'),originalHidden=preview?.hidden;
    const filename=document.getElementById('signature-filename'),actions=document.getElementById('signature-actions');
    document.getElementById('signature-choose')?.addEventListener('click',()=>file.click());
    function cancelSelection(){
        if(localUrl){URL.revokeObjectURL(localUrl);localUrl=null;}
        file.value='';
        if(originalSrc)preview.src=originalSrc;else preview.removeAttribute('src');
        preview.hidden=originalHidden;
        document.getElementById('signature-empty').hidden=!originalHidden;
        document.getElementById('signature-draft').hidden=true;
        filename.hidden=true;actions.hidden=true;
        document.getElementById('signature-save').disabled=true;
    }
    document.getElementById('signature-cancel')?.addEventListener('click',cancelSelection);
    file?.addEventListener('change',()=>{
        const selected=file.files[0];
        const save=document.getElementById('signature-save');
        save.disabled=!selected;
        if(!selected){cancelSelection();return;}
        filename.textContent=selected.name;filename.title=selected.name;filename.hidden=false;
        actions.hidden=false;
        if(localUrl)URL.revokeObjectURL(localUrl);
        localUrl=URL.createObjectURL(selected);
        preview.src=localUrl;preview.hidden=false;
        document.getElementById('signature-empty').hidden=true;
        document.getElementById('signature-draft').hidden=false;
    });
    document.getElementById('signature-form')?.addEventListener('submit',()=>{
        const save=document.getElementById('signature-save');save.disabled=true;save.textContent='Enregistrement…';
    });
    document.getElementById('signature-delete')?.addEventListener('submit',event=>{
        if(!window.confirm('Supprimer votre signature personnelle ? Les documents déjà signés seront conservés.'))event.preventDefault();
    });
    window.addEventListener('pagehide',()=>{if(localUrl)URL.revokeObjectURL(localUrl);});
});
