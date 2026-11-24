document.addEventListener('DOMContentLoaded', () => {
    const panel = document.querySelector('[data-panel="tags"]');
    if (!panel) return;
    const form = panel.querySelector('[data-tag-form]'), list = panel.querySelector('[data-tags-list]');
    const status = panel.querySelector('[data-tags-status]');
    let rows = [], properties = [], selected = null, generation = 0;
    const node = (tag, text) => {const result=document.createElement(tag);result.textContent=text;return result;};
    function describe() {
        panel.querySelector('[data-tag-description]').textContent=properties.find(p=>p.code===form.elements.source_propriete.value)?.description || '';
        form.querySelector('[type="submit"]').disabled=!form.checkValidity();
    }
    function render() {
        const match=location.hash.match(/^#documents\/tags(?:\/(nouveau|\d+))?(?:\?(.*))?$/);
        if(!match) return;
        const editing=!!match[1];
        form.hidden=!editing;list.hidden=editing;panel.querySelector('[data-tags-toolbar]').hidden=editing;
        const query=new URLSearchParams(match[2] || '');
        selected=rows.find(row=>String(row.id)===match[1] || (match[1]==='nouveau' && row.code===query.get('code'))) || null;
        if(editing) {
            if(match[1]!=='nouveau' && !selected) {status.textContent='Tag introuvable.';form.hidden=true;return;}
            const params=new URLSearchParams(match[2] || '');
            form.elements.code.value=selected?.code || params.get('code') || '';
            form.elements.code.readOnly=!!selected;
            panel.querySelector('[data-tag-delete]').hidden=!selected;
            form.elements.libelle.value=selected?.libelle || '';
            const select=form.elements.source_propriete;select.replaceChildren();
            const empty=node('option','Choisir une information AGIDA');empty.value='';select.append(empty);
            for(const category of new Set(properties.map(p=>p.categorie))) {
                const group=document.createElement('optgroup');group.label=category;
                for(const p of properties.filter(p=>p.categorie===category)) {
                    const owner=rows.find(row=>row.source_propriete===p.code && row.id!==selected?.id);
                    const option=node('option',owner ? `${p.nom} — utilisé par ${owner.code}` : p.nom);
                    option.value=p.code;option.disabled=!!owner;
                    if(owner) option.title=`Déjà utilisée par le tag ${owner.code}`;
                    group.append(option);
                }
                select.append(group);
            }
            select.value=selected?.source_propriete || '';
            panel.querySelector('[data-tag-heading]').textContent=selected ? selected.libelle : 'Nouveau tag';
            const impact=panel.querySelector('[data-tag-impact]');impact.replaceChildren();
            impact.hidden=!selected;
            const templates=selected?.templates || [];
            impact.append(node('p',templates.length ? `Utilisé par ${templates.length} modèle(s).` : 'Aucun modèle n’utilise ce tag.'));
            for(const t of templates) {const link=node('a',t.nom);link.href=`#documents/templates/${t.id}`;impact.append(link,node('br',''));}
            describe();return;
        }
        list.replaceChildren();
        const search=panel.querySelector('[data-tags-search]').value.toLocaleLowerCase();
        for(const row of rows.filter(r=>`${r.code} ${r.libelle} ${r.source_libelle}`.toLocaleLowerCase().includes(search))) {
            const card=node('a','');card.className='bo-documents-card';card.href=`#documents/tags/${row.id}`;
            card.append(node('strong',row.libelle),node('code',row.code),node('span',row.source_libelle),node('small',`${row.templates.length} modèle(s)`));list.append(card);
        }
        if(!list.children.length) list.append(node('p','Aucun tag à afficher.'));
    }
    async function load() {
        if(!location.hash.startsWith('#documents/tags')) return;
        const version=++generation;
        status.textContent='Chargement…';
        try {
            const response=await fetch(panel.dataset.tagsUrl,{credentials:'same-origin'});
            if(!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
            const data=await response.json();if(!response.ok) throw new Error(data.erreur);
            if(version!==generation) return;
            rows=data.tags;properties=data.informations_agida;status.textContent='';render();
        } catch(error) {if(version===generation) status.textContent=error.message;}
    }
    form.addEventListener('input',describe);form.addEventListener('change',describe);
    panel.querySelector('[data-tag-new]').addEventListener('click',()=>{location.hash='documents/tags/nouveau';});
    for(const selector of ['[data-tag-back]','[data-tag-cancel]']) {
        panel.querySelector(selector).addEventListener('click',()=>{location.hash='documents/tags';});
    }
    panel.querySelector('[data-tag-delete]').addEventListener('click',async()=>{
        if(!selected) return;
        const tag=selected, count=tag.templates.length;
        const impact=count ? `Il est utilisé par ${count} modèle${count>1 ? 's' : ''}, qui ${count>1 ? 'devront être corrigés' : 'devra être corrigé'}. ` : 'Aucun modèle n’utilise ce tag. ';
        if(!window.confirm(`Supprimer le tag « ${tag.code} » ? ${impact}Les fiches déjà générées sont conservées.`)) return;
        const button=panel.querySelector('[data-tag-delete]');button.disabled=true;
        try {
            const response=await fetch(`${panel.dataset.tagsUrl}${tag.id}/supprimer/`,{
                method:'POST',credentials:'same-origin',body:new FormData(form)});
            if(!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
            const data=await response.json();if(!response.ok) throw new Error(data.erreur);
            location.hash='documents/tags';await load();
        } catch(error) {status.textContent=error.message;} finally {button.disabled=false;}
    });
    panel.querySelector('[data-tags-search]').addEventListener('input',render);
    form.addEventListener('submit',async event=>{
        event.preventDefault();const button=form.querySelector('[type="submit"]');button.disabled=true;
        try {
            const url=selected ? `${panel.dataset.tagsUrl}${selected.id}/enregistrer/` : `${panel.dataset.tagsUrl}creer/`;
            const response=await fetch(url,{method:'POST',credentials:'same-origin',body:new FormData(form)});
            if(!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
            const data=await response.json();if(!response.ok) throw new Error(data.erreur);
            location.hash=`documents/tags/${data.id}`;await load();
        } catch(error) {status.textContent=error.message;} finally {describe();}
    });
    window.addEventListener('hashchange',load);load();
});
