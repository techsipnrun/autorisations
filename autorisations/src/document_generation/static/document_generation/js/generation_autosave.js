(() => {
    const form=document.querySelector('#generation-form');
    if(!form?.dataset.draftKey) return;
    const key='agida:generation-draft:'+form.dataset.draftKey;
    const fields=()=>[...form.querySelectorAll('[name=edit_known],[name=known_values_version],[name^=known_origin_],.known-information input,.known-information select,.known-information textarea,.manual-fields input,.manual-fields select,.manual-fields textarea')]
        .filter(input=>input.name.startsWith('balise_') || input.name.startsWith('known-balise_') || input.name.startsWith('edit_known') || input.name.startsWith('known_origin_') || input.name==='known_values_version');
    let timer;
    function save() {
        clearTimeout(timer);
        const values={};
        fields().forEach(input=>{
            (values[input.name]??=[]).push({value:input.value,checked:input.checked,
                selected:input.multiple ? [...input.selectedOptions].map(option=>option.value) : null});
        });
        try {localStorage.setItem(key,JSON.stringify(values));return true;}
        catch {return false;}
    }
    let draft;
    try {draft=JSON.parse(localStorage.getItem(key));} catch {draft=null;}
    if(draft && typeof draft==='object') {
        const modern=draft.known_values_version?.[0]?.value==='2';
        for(const group of form.querySelectorAll('[data-repeated-text]')) {
            const input=group.querySelector('input');
            const count=Math.min(100,draft[input?.name]?.length || 1);
            while(group.querySelectorAll('[data-repeated-rows] input').length<count) group.querySelector('[data-add-row]').click();
            while(group.querySelectorAll('[data-repeated-rows] input').length>count) group.querySelector('[data-repeated-rows]').lastElementChild.querySelector('[data-remove-row]').click();
        }
        const indexes={};
        fields().forEach(input=>{
            if(['checkbox','radio'].includes(input.type)) {
                // Les valeurs des choix appartiennent au catalogue, jamais au brouillon.
                const item=draft[input.name]?.find(item=>item.value===input.value && typeof item.checked==='boolean');
                if(item) input.checked=item.checked;
                return;
            }
            const item=draft[input.name]?.[indexes[input.name] || 0];
            indexes[input.name]=(indexes[input.name] || 0)+1;
            if(!item || typeof item.value!=='string') return;
            input.value=item.value;
            if(input.multiple && Array.isArray(item.selected)) [...input.options].forEach(option=>{option.selected=item.selected.includes(option.value);});
        });
        for(const input of form.querySelectorAll('[data-known-id]')) {
            const id=input.dataset.knownId;
            const item=(draft[input.name] || draft[`known-balise_${id}`] || draft[`balise_${id}`])?.[0];
            if(!item) continue;
            const block=input.closest('.known-information');
            const edited=(draft[`edit_known_${block?.dataset.informationBlock}`] || draft.edit_known)?.[0]?.value==='1';
            const manual=(modern ? draft[`known_origin_${id}`]?.[0]?.value==='manual' : edited) && Boolean(item.value?.trim());
            input.value=manual ? item.value : input.dataset.defaultValue;
            if(input.originControl) input.originControl.value=manual ? 'manual' : 'auto';
        }
        const knownBlocks=[...form.querySelectorAll('.known-information:has([name^=edit_known_])')];
        if(knownBlocks.length) {
            for(const block of knownBlocks) {
                const manual=[...block.querySelectorAll('[data-known-id]')].some(input=>input.originControl?.value==='manual');
                block.querySelector('[name^=edit_known_]').value=manual ? '1' : '0';
                block.querySelector('[data-known-editor]').hidden=true;
                block.querySelector('[data-known-editor] fieldset').disabled=!manual;
                block.querySelector('[data-known-display]').hidden=false;
                block.querySelector('.edit-known')?.setAttribute('aria-expanded','false');
            }
            form.querySelector('[name=edit_known]').value=knownBlocks.some(block=>block.querySelector('[name^=edit_known_]').value==='1') ? '1' : '0';
        }
        if(form.querySelector('[name=edit_known]')?.value==='1') {
            if(form.querySelector('[name^=edit_known_]')) {
                form.querySelectorAll('.known-information').forEach(block=>{
                    const editing=block.querySelector('[name^=edit_known_]')?.value==='1';
                    block.querySelector('[data-known-editor]').hidden=true;
                    block.querySelector('[data-known-editor] fieldset').disabled=!editing;
                    block.querySelector('[data-known-display]').hidden=false;
                    block.querySelector('.edit-known')?.setAttribute('aria-expanded','false');
                });
            } else {
            form.querySelectorAll('[data-known-editor],#known-editor').forEach(editor=>{editor.hidden=true;editor.querySelector('fieldset').disabled=false;});
            form.querySelectorAll('[data-known-display],#known-display').forEach(display=>{display.hidden=false;});
            form.querySelectorAll('.edit-known').forEach(button=>button.setAttribute('aria-expanded','false'));
            }
        }
        form.dispatchEvent(new Event('generation-draft-restored'));
        form.dispatchEvent(new Event('change',{bubbles:true}));
    }
    const schedule=()=>{clearTimeout(timer);timer=setTimeout(save,250);};
    form.addEventListener('input',schedule);
    form.addEventListener('change',schedule);
    form.addEventListener('click',schedule);
    window.addEventListener('pagehide',save);
    document.addEventListener('visibilitychange',()=>{if(document.hidden) save();});
    // A successfully saved draft makes navigation safe; retain the existing
    // warning if storage is unavailable rather than silently losing changes.
    window.saveDocumentGenerationDraft=save;
})();
