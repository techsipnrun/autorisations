document.addEventListener('DOMContentLoaded', () => {
    const panel = document.querySelector('[data-panel="tags"]');
    if (!panel) return;
    const form = panel.querySelector('[data-tag-form]'), list = panel.querySelector('[data-tags-list]');
    const status = panel.querySelector('[data-tags-status]');
    let rows = [], properties = [], demarches = [], dateMappings = [], selected = null, generation = 0;
    let dateDescription='', locationDescription='', sectorsDescription='';
    const locationTypes={address:'Adresse',communes:'Commune',departements:'Département',regions:'Région',pays:'Pays'};
    const fieldCache=new Map();
    let scopes=['all'], mappingError='', mappingVersion=0;
    const ids=value=>Array.isArray(value) ? value : value ? [value] : [];
    const node = (tag, text) => {const result=document.createElement(tag);result.textContent=text;return result;};
    function describe() {
        const dates=form.elements.source.value==='FORMULAIRE';
        const agida=form.elements.source.value==='AGIDA';
        panel.querySelector('[data-tag-agida]').hidden=!agida;
        form.elements.source_propriete.disabled=!agida;
        panel.querySelector('[data-tag-manual]').hidden=form.elements.source.value!=='MANUELLE';
        panel.querySelector('[data-tag-form-information]').hidden=!dates;
        form.elements.traitement.disabled=!dates;
        const active=dates && ['date_periode','localisation','secteurs_intersectes'].includes(form.elements.traitement.value);
        const fieldset=panel.querySelector('[data-tag-form-dates]');fieldset.hidden=!active;fieldset.disabled=!active;
        const description=panel.querySelector('[data-tag-description]');
        description.textContent=dates ? (active ? (form.elements.traitement.value==='secteurs_intersectes' ? sectorsDescription : form.elements.traitement.value==='localisation' ? locationDescription : dateDescription) : '') : agida ? properties.find(p=>p.code===form.elements.source_propriete.value)?.description || '' : '';
        description.hidden=!description.textContent;
        const help=panel.querySelector('[data-tag-help]');help.hidden=description.hidden;
        const information=panel.querySelector(dates ? '[data-tag-form-information]' : '[data-tag-agida]');
        let propertyRow=information.querySelector('.bo-balise-property-row');
        if(!propertyRow) {propertyRow=document.createElement('span');propertyRow.className='bo-balise-property-row';propertyRow.append(information.querySelector('select'));information.append(propertyRow);}
        propertyRow.append(help);
        const validMappings=!dates || (!mappingError && ['date_periode','localisation','secteurs_intersectes'].includes(form.elements.traitement.value) && dateMappings.length>0 && dateMappings.every(m=>m.demarche_id && ids(m.debut_id).length)
            && new Set(dateMappings.map(m=>m.demarche_id)).size===dateMappings.length);
        form.querySelector('[type="submit"]').disabled=!form.checkValidity() || !validMappings;
    }
    async function fieldsFor(id) {
        const traitement=form.elements.traitement.value,key=`${traitement}:${id}`;
        if(!fieldCache.has(key)) {
            const response=await fetch(`${panel.dataset.tagsUrl}champs/${id}/?traitement=${encodeURIComponent(traitement)}`,{credentials:'same-origin'});
            if(!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
            const data=await response.json();if(!response.ok) throw new Error(data.erreur || 'Champs indisponibles.');
            fieldCache.set(key,data.champs);
        }
        return fieldCache.get(key);
    }
    // Keep native selects as the source of truth; checkboxes avoid Ctrl/Cmd selection.
    function multiMenu(select,placeholder) {
        select.hidden=true;
        const details=document.createElement('span');details.className='bo-tag-multiselect bo-balise-field-picker';
        const summary=node('button',placeholder);summary.type='button';summary.className='bo-balise-field-trigger';
        summary.setAttribute('aria-expanded','false');
        const options=node('div','');options.className='bo-balise-field-options';options.hidden=true;
        details.append(summary,options);
        function close() {options.hidden=true;summary.setAttribute('aria-expanded','false');}
        function position() {
            const rect=summary.getBoundingClientRect(),width=Math.min(Math.max(rect.width,400),window.innerWidth-24);
            options.style.width=`${width}px`;
            options.style.left=`${Math.max(12,Math.min(rect.left,window.innerWidth-width-12))}px`;
            const below=window.innerHeight-rect.bottom-12,above=rect.top-12;
            const height=Math.min(320,Math.max(below,above));
            options.style.maxHeight=`${Math.max(0,height)}px`;
            options.style.top=`${below>=Math.min(200,height) ? rect.bottom+4 : Math.max(12,rect.top-Math.min(options.scrollHeight,height)-4)}px`;
        }
        summary.addEventListener('click',()=>{
            if(!options.hidden) {close();return;}
            for(const other of panel.querySelectorAll('.bo-tag-multiselect')) if(other!==details) other.closeMenu?.();
            options.hidden=false;summary.setAttribute('aria-expanded','true');position();
        });
        let refreshing=false;
        details.closeMenu=close;
        details.addEventListener('keydown',event=>{if(event.key==='Escape') {close();summary.focus();} if(event.key==='Tab') close();});
        details.addEventListener('focusout',event=>{if(!refreshing && event.relatedTarget && !details.contains(event.relatedTarget)) close();});
        function refresh() {
            const focused=options.contains(document.activeElement) ? document.activeElement.dataset.value : null;
            const scrollTop=options.scrollTop;refreshing=true;
            options.replaceChildren();summary.disabled=select.disabled;
            const chosen=[...select.selectedOptions];
            summary.textContent=chosen.length===1 ? chosen[0].textContent : chosen.length ? `${chosen.length} sélections` : placeholder;
            summary.classList.toggle('is-placeholder',!chosen.length);
            summary.title=chosen.map(o=>o.textContent).join(', ');
            summary.setAttribute('aria-label',`${select.getAttribute('aria-label')} : ${summary.textContent}`);
            for(const child of select.children) {
                const group=child.tagName==='OPTGROUP' ? child : null;
                if(group) {const heading=node('strong',group.label);heading.className='bo-tag-option-group';options.append(heading);}
                for(const option of group ? group.children : [child]) {
                    const label=node('label','');label.className='bo-tag-option';label.title=option.title;
                    const check=document.createElement('input');check.type='checkbox';check.dataset.value=option.value;check.checked=option.selected;check.disabled=select.disabled || option.disabled;
                    label.classList.toggle('is-disabled',check.disabled);
                    check.addEventListener('change',()=>{
                        if(check.checked && select.dataset.singlePerDemarche) for(const other of select.options) if(other!==option && other.dataset.demarche===option.dataset.demarche) other.selected=false;
                        option.selected=check.checked;select.dispatchEvent(new Event('change',{bubbles:true}));refresh();
                    });
                    label.append(check,node('span',option.textContent));options.append(label);
                }
            }
            if(!select.options.length) options.append(node('small',select.disabled ? 'Chargement…' : 'Aucun champ disponible.'));
            if(!options.hidden) {
                position();
                if(focused) [...options.querySelectorAll('input')].find(input=>input.dataset.value===focused)?.focus({preventScroll:true});
                options.scrollTop=scrollTop;
            }
            refreshing=false;
        }
        select.addEventListener('change',refresh);refresh();
        return {element:details,refresh};
    }
    const closeMenus=()=>{for(const menu of panel.querySelectorAll('.bo-tag-multiselect')) menu.closeMenu?.();};
    document.addEventListener('click',event=>{for(const menu of panel.querySelectorAll('.bo-tag-multiselect')) if(!event.composedPath().includes(menu)) menu.closeMenu?.();});
    window.addEventListener('resize',closeMenus);
    window.addEventListener('scroll',event=>{if(!event.target.closest?.('.bo-balise-field-options')) closeMenus();},{capture:true,passive:true});
    async function renderMappings() {
        const version=++mappingVersion;
        const sectors=form.elements.traitement.value==='secteurs_intersectes';
        const localisation=sectors || form.elements.traitement.value==='localisation';
        const textualTypes=sectors ? {carte:'Carte'} : locationTypes;
        const holder=panel.querySelector('[data-tag-date-mappings]');holder.replaceChildren();
        mappingError='';
        if(form.elements.source.value!=='FORMULAIRE' || !form.elements.traitement.value) {describe();return;}
        const label=(text,control)=>{const l=node('div','');l.className='bo-tag-mapping-field';l.append(node('span',text),control);return l;};
        const row=node('div','');row.className='bo-tag-date-row';holder.append(row);
        const scope=document.createElement('select');scope.multiple=true;scope.size=5;scope.setAttribute('aria-label','Démarches concernées');
        for(const d of [{id:'all',nom:'Toutes les démarches'},...demarches]) {
            const option=node('option',d.nom);option.value=d.id;option.selected=scopes.includes(String(d.id));scope.append(option);
        }
        
        const type=document.createElement('select');type.setAttribute('aria-label','Types de champs acceptés');
        for(const [value,text] of localisation ? [['',sectors ? 'Carte' : 'Tous les types de localisation'],...(!sectors ? Object.entries(textualTypes) : [])] : [['','Date et Date et heure'],['date','Date uniquement'],['datetime','Date et heure uniquement']]) {const o=node('option',text);o.value=value;type.append(o);}
        const start=document.createElement('select'),end=document.createElement('select');
        for(const select of [start,end]) {select.multiple=true;select.size=8;select.disabled=true;}
        if(localisation && !sectors) start.dataset.singlePerDemarche='true';
        start.setAttribute('aria-label','Date de début ou date unique');end.setAttribute('aria-label','Date de fin facultative');
        const hint=node('small','Plusieurs champs possibles par démarche : date la plus ancienne pour le début, la plus récente pour la fin.');
        if(localisation) {start.setAttribute('aria-label',sectors ? 'Champ Carte' : 'Champ de localisation');hint.textContent=sectors ? 'Plusieurs champs Carte possibles par démarche. Les secteurs intersectés sont réunis sans doublons.' : 'Un seul champ par démarche. La réponse est reprise telle quelle.';}
        const error=node('p','');error.setAttribute('role','alert');error.style.color='#b42318';
        const scopeMenu=multiMenu(scope,'Toutes les démarches'),startMenu=multiMenu(start,localisation ? (sectors ? 'Choisir les champs Carte' : 'Choisir les champs de localisation') : 'Choisir les dates de début'),endMenu=multiMenu(end,'Aucune date de fin');
        row.append(label('Démarches concernées *',scopeMenu.element),scope,label('Types de champs acceptés',type),hint,label(localisation ? (sectors ? 'Champ Carte *' : 'Champ de localisation *') : 'Date de début ou date unique *',startMenu.element),start,label('Date de fin (facultative)',endMenu.element),end,error);
        if(localisation) {endMenu.element.parentElement.hidden=true;end.disabled=true;}
        const available=demarches.filter(d=>scopes.includes('all') || scopes.includes(String(d.id)));
        let groups=[];
        try {
            groups=await Promise.all(available.map(async d=>({demarche:d,fields:await fieldsFor(d.id)})));
            if(version!==mappingVersion || !row.isConnected) return;
        } catch(e) {if(version===mappingVersion) {mappingError=e.message;error.textContent=e.message;describe();}return;}
        function refreshOptions() {
            for(const [select,key] of [[start,'debut_id'],[end,'fin_id']]) {
                select.replaceChildren();
                for(const {demarche,fields} of groups) {
                    const group=document.createElement('optgroup');group.label=demarche.nom;
                    for(const f of fields) {
                        const selected=dateMappings.some(m=>m.demarche_id===demarche.id && ids(m[key]).includes(f.id));
                        if(!selected && type.value && f.type!==type.value) continue;
                        const option=node('option',`${f.nom} (${localisation ? textualTypes[f.type] || f.type : f.type==='datetime' ? 'Date et heure' : 'Date'})`);
                        option.value=f.id;option.dataset.demarche=demarche.id;option.selected=selected;
                        const beginning=ids(dateMappings.find(m=>m.demarche_id===demarche.id)?.debut_id);
                        if(key==='fin_id' && !beginning.length) {
                            option.disabled=true;option.title='Une date de fin doit avoir une date de début dans la même démarche.';
                        }
                        group.append(option);
                    }
                    if(group.children.length) select.append(group);
                }
                select.disabled=localisation && select===end;
            }
            startMenu.refresh();endMenu.refresh();describe();
        }
        function updateMappings() {
            const beginnings=new Set([...start.selectedOptions].map(o=>o.dataset.demarche));
            for(const o of end.selectedOptions) if(!beginnings.has(o.dataset.demarche)) o.selected=false;
            const mappings=new Map();mappingError='';
            for(const [select,key] of [[start,'debut_id'],[end,'fin_id']]) {
                for(const option of select.selectedOptions) {
                    const id=Number(option.dataset.demarche);
                    if(!mappings.has(id)) mappings.set(id,{demarche_id:id,debut_id:[],fin_id:[]});
                    const mapping=mappings.get(id);
                    mapping[key].push(Number(option.value));
                }
            }
            dateMappings=[...mappings.values()];
            if(dateMappings.some(m=>!ids(m.debut_id).length)) mappingError='Une date de fin doit avoir une date de début dans la même démarche.';
            if(localisation && !sectors && dateMappings.some(m=>ids(m.debut_id).length!==1 || ids(m.fin_id).length)) mappingError='Choisissez un seul champ par démarche.';
            error.textContent=mappingError;describe();
        }
        scope.addEventListener('change',()=>{
            const values=[...scope.selectedOptions].map(o=>o.value);
            scopes=values.includes('all') && !scopes.includes('all') ? ['all'] : values.filter(v=>v!=='all');
            if(!scopes.length) scopes=['all'];
            // Preserve mappings outside the filter: changing the scope is only a display filter.
            renderMappings();
        });
        type.addEventListener('change',refreshOptions);
        for(const select of [start,end]) select.addEventListener('change',()=>{
            const outside=dateMappings.filter(m=>!available.some(d=>d.id===m.demarche_id));
            updateMappings();dateMappings.push(...outside);
            if(select===start && !mappingError) {
                refreshOptions();
            }
            describe();
        });
        refreshOptions();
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
            form.elements.obligatoire.checked=selected?.obligatoire===true;
            form.elements.source.value=selected?.source || 'AGIDA';
            dateMappings=(selected?.correspondances || []).map(m=>({...m}));
            scopes=['all'];mappingError='';form.elements.traitement.value=selected?.traitement || '';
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
            renderMappings();describe();return;
        }
        list.replaceChildren();
        const search=panel.querySelector('[data-tags-search]').value.toLocaleLowerCase();
        const type=panel.querySelector('[data-tags-type]').value;
        for(const row of rows.filter(r=>(!type || (r.source || 'AGIDA')===type) && `${r.code} ${r.libelle} ${r.source_libelle}`.toLocaleLowerCase().includes(search))) {
            const card=node('article','');card.className='bo-documents-card';
            const link=node('a','');link.className='bo-tag-card-link';link.href=`#documents/tags/${row.id}`;
            link.append(node('strong',row.libelle),node('code',row.code));card.append(link);
            const chip=node('button','');chip.type='button';chip.className='bo-tag-required-chip';
            const paintChip=()=>{chip.textContent=row.obligatoire?'Obligatoire':'Facultatif';chip.classList.toggle('is-required',row.obligatoire===true);chip.setAttribute('aria-pressed',String(row.obligatoire===true));chip.setAttribute('aria-label',`Obligatoire pour l’export PDF : ${row.libelle}`);chip.title=row.obligatoire?'Rendre facultatif pour l’export PDF':'Rendre obligatoire pour l’export PDF';};
            paintChip();chip.addEventListener('click',async()=>{
                chip.disabled=true;
                try{
                    const payload=new FormData();payload.set('csrfmiddlewaretoken',form.querySelector('[name=csrfmiddlewaretoken]')?.value || '');payload.set('obligatoire',row.obligatoire?'':'on');
                    const response=await fetch(`${panel.dataset.tagsUrl}${row.id}/obligation/`,{method:'POST',credentials:'same-origin',body:payload});
                    if(!response.headers.get('content-type')?.includes('application/json'))throw Error('Session expirée. Rechargez la page.');
                    const data=await response.json();if(!response.ok)throw Error(data.erreur || 'Modification impossible.');
                    row.obligatoire=data.obligatoire;paintChip();status.textContent='';
                }catch(error){status.textContent=error.message;}finally{chip.disabled=false;}
            });card.append(chip);
            card.append(node('span',(row.source || 'AGIDA')==='AGIDA'?'Connu AGIDA':row.source_libelle));
            card.append(node('small',`${row.templates.length} modèle(s)`));list.append(card);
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
            rows=data.tags;properties=data.informations_agida;demarches=data.demarches || [];
            sectorsDescription=data.description_secteurs || '';
            locationDescription=data.description_localisation || '';
            dateDescription=data.description_dates || 'Une date ou une période au format JJ/MM/AAAA.';
            status.textContent='';render();
        } catch(error) {if(version===generation) status.textContent=error.message;}
    }
    form.addEventListener('input',describe);form.addEventListener('change',describe);
    form.elements.source.addEventListener('change',renderMappings);
    form.elements.traitement.addEventListener('change',()=>{dateMappings=[];renderMappings();});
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
            if(response.status===404) throw new Error('La suppression est indisponible. Redémarrez Django puis rechargez la page.');
            if(response.status===403) throw new Error('Suppression refusée. Rechargez la page pour renouveler votre session et réessayez.');
            if(!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
            const data=await response.json();if(!response.ok) throw new Error(data.erreur);
            location.hash='documents/tags';await load();
        } catch(error) {status.textContent=error.message;} finally {button.disabled=false;}
    });
    panel.querySelector('[data-tags-search]').addEventListener('input',render);
    panel.querySelector('[data-tags-type]').addEventListener('change',render);
    form.addEventListener('submit',async event=>{
        event.preventDefault();const button=form.querySelector('[type="submit"]');button.disabled=true;
        try {
            const url=selected ? `${panel.dataset.tagsUrl}${selected.id}/enregistrer/` : `${panel.dataset.tagsUrl}creer/`;
            const payload=new FormData(form);payload.set('correspondances',JSON.stringify(dateMappings));
            const response=await fetch(url,{method:'POST',credentials:'same-origin',body:payload});
            if(!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
            const data=await response.json();if(!response.ok) throw new Error(data.erreur);
            location.hash=`documents/tags/${data.id}`;await load();
        } catch(error) {status.textContent=error.message;} finally {describe();}
    });
    window.addEventListener('hashchange',load);load();
});
