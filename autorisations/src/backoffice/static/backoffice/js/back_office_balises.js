document.addEventListener('DOMContentLoaded',()=>{
    const panel=document.querySelector('[data-balises-catalogue]');if(!panel) return;
    const form=panel.querySelector('[data-balise-form]'),list=panel.querySelector('[data-balises-list]');
    const detail=panel.querySelector('[data-balise-detail]'),toolbar=panel.querySelector('[data-balises-toolbar]');
    const status=panel.querySelector('[data-balises-status]'),saveStatus=panel.querySelector('[data-balise-save-status]');
    const sources=panel.querySelector('[data-balise-sources]');
    const saveButton=form.querySelector('button[type="submit"]');
    const propertyDescription=panel.querySelector('[data-balise-property-description]');
    function comparisonFamily(type='') {
        const key=type.toLowerCase().replace(/[^a-z]/g,'').replace(/champ$/,'');
        if(['date','datetime','datetimefield','datetimepicker','dateheure'].includes(key))return 'date';
        if(['integernumber','integer','entier','number','nombre','decimalnumber','decimal'].includes(key))return 'number';
        if(['text','texte','textarea','dropdown','dropdownlist','select','email','phone','telephone','siret'].includes(key))return 'text';
        return '';
    }
    function updateValidity() {
        if(form.elements.source.value==='FORMULAIRE' && [...sources.children].some(row=>row.querySelector('[data-source-treatment]')?.value!=='direct'))form.elements.type.value='BOOLEAN';
        for(const row of sources.children) {
            const field=row.querySelector('[data-source-champ]');
            const conversion=row.querySelector('[data-boolean-conversion]'),condition=row.querySelector('[data-boolean-condition]'),text=row.querySelector('[data-boolean-text]');
            const treatment=row.querySelector('[data-source-treatment]');
            treatment.closest('label').hidden=form.elements.source.value!=='FORMULAIRE';
            const calculated=treatment.value==='compare' && form.elements.source.value==='FORMULAIRE';
            row.querySelector('[data-second-field]').closest('label').hidden=!calculated;
            row.querySelector('[data-second-field]').disabled=!calculated;
            row.querySelector('[data-second-field]').required=calculated;
            const boolean=form.elements.source.value==='FORMULAIRE' && form.elements.type.value==='BOOLEAN' && treatment.value==='convert';
            const first=field.sourceFields?.find(item=>String(item.id)===field.value),second=row.querySelector('[data-second-field]');
            const kind=comparisonFamily(first?.type);
            const operation=row.querySelector('[data-comparison-operation]'),precision=row.querySelector('[data-comparison-precision]');
            operation.closest('label').hidden=!calculated;operation.disabled=!calculated;
            precision.closest('label').hidden=true;precision.disabled=true;
            const labels=kind==='date' ? {eq:'correspond au même jour que',ne:'correspond à un autre jour que',lt:'est avant',le:'est avant ou égal à',gt:'est après',ge:'est après ou égal à'} : {eq:'est égal à',ne:'est différent de',lt:'est inférieur à',le:'est inférieur ou égal à',gt:'est supérieur à',ge:'est supérieur ou égal à'};
            labels.eq_instant='est à la même date et heure que';labels.ne_instant='est à une date ou heure différente de';
            labels.eq=kind==='date'?'correspond au même jour que':labels.eq;
            labels.ne=kind==='date'?'correspond à un autre jour que':labels.ne;
            for(const option of operation.options) {
                option.textContent=labels[option.value];
                option.hidden=option.value.endsWith('_instant') && kind!=='date' || kind==='text' && !['eq','ne'].includes(option.value);
                option.disabled=option.hidden || kind==='text' && !['eq','ne'].includes(option.value);
            }
            if(operation.selectedOptions[0]?.disabled)operation.value='eq';
            precision.value=operation.value.endsWith('_instant')?'instant':'day';
            if(second.value && (second.value===field.value || comparisonFamily(field.sourceFields?.find(item=>String(item.id)===second.value)?.type)!==kind))second.value='';
            for(const option of second.options) {
                const unavailable=Boolean(option.value && (option.value===field.value || comparisonFamily(field.sourceFields?.find(item=>String(item.id)===option.value)?.type)!==kind));
                if(option.disabled!==unavailable)option.disabled=unavailable;
                option.hidden=unavailable;
            }
            second.setCustomValidity(calculated && second.value && (!kind || kind!==comparisonFamily(field.sourceFields?.find(item=>String(item.id)===second.value)?.type)) ? 'Choisissez deux champs de types compatibles.' : '');
            const summary=row.querySelector('[data-comparison-summary]');summary.hidden=!calculated || !second.value;
            summary.textContent=calculated ? `Oui si « ${first?.nom || 'Premier champ'} » ${operation.selectedOptions[0]?.textContent || ''} « ${field.sourceFields?.find(item=>String(item.id)===second.value)?.nom || 'Second champ'} », sinon Non. Une réponse absente laisse le résultat vide.` : '';
            conversion.hidden=!boolean || !field.value;
            condition.disabled=!boolean;
            condition.required=boolean;
            text.disabled=!boolean || !condition.value || condition.value==='nonempty';
            text.parentElement.hidden=text.disabled;
            text.required=!text.disabled;
            text.setCustomValidity(!text.disabled && !text.value.normalize('NFKD').replace(/[\u0300-\u036f]/g,'').match(/[\p{L}\p{N}]/u) ? 'Précisez le texte recherché.' : '');
            const error=calculated || boolean && condition.value ? '' : field.sourceFields?.find(item=>String(item.id)===field.value)?.erreurs_types?.[form.elements.type.value] || '';
            field.setCustomValidity(['FORMULAIRE','CALCULEE'].includes(form.elements.source.value) ? error : '');
            const feedback=row.querySelector('[data-source-feedback]');
            feedback.querySelector('[role="tooltip"]').textContent=error;feedback.hidden=!error;
            field.closest('label').classList.toggle('has-source-error',Boolean(error));
        }
        propertyDescription.textContent=data?.proprietes.find(item=>item.code===form.elements.source_propriete.value)?.description || '';
        propertyDescription.hidden=!propertyDescription.textContent || form.elements.source.value!=='AGIDA';
        let valid=true;
        for(const field of form.querySelectorAll('input,select,textarea')) {
            const missing=!field.disabled && field.required && !field.value.trim();
            const invalid=!field.disabled && (missing || !field.validity.valid || (field.required && field.selectedOptions?.[0]?.disabled));
            field.classList.toggle('is-incomplete',invalid);
            field.setAttribute('aria-invalid',String(invalid));
            if(invalid) valid=false;
        }
        for(const row of sources.children) {
            row.classList.toggle('is-source-incomplete', [...row.querySelectorAll('input,select,textarea')].some(field=>!field.disabled && (!field.checkValidity() || field.required && !field.value)) || row.querySelector('[data-source-champ]').disabled);
        }
        const mappingMissing=['FORMULAIRE','CALCULEE'].includes(form.elements.source.value) && (!sources.children.length || [...sources.children].some(row=>
            !row.querySelector('[data-source-demarche]').value || !row.querySelector('[data-source-champ]').value || row.querySelector('[data-source-champ]').disabled));
        panel.querySelector('[data-balise-mappings]').classList.toggle('is-incomplete',mappingMissing);
        saveButton.disabled=!valid || mappingMissing || form.dataset.saving==='true';
    }
    const sourceFilter=panel.querySelector('[data-balises-source]'),demarcheFilter=panel.querySelector('[data-balises-demarche]');
    const templateFilter=panel.querySelector('[data-balises-template]');
    let data=null,loading=false,current=null,returnTemplate=null,routeVersion=0;
    const node=(tag,text='')=>{const element=document.createElement(tag);element.textContent=text;return element;};
    const message=(target,text,error=false)=>{target.textContent=text;target.classList.toggle('is-error',error);};
    async function api(url,options={}) {
        const response=await fetch(url,{credentials:'same-origin',...options});
        if(!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
        const result=await response.json();
        if(!response.ok) throw new Error(Object.entries(result.fields || {}).map(([field,errors])=>`${field} : ${errors.map(e=>e.message).join(' ')}`).join(' ') || result.erreur || 'Requête impossible.');
        return result;
    }
    function options(select,rows,placeholder) {
        select.replaceChildren();const empty=node('option',placeholder);empty.value='';select.append(empty);
        const groups=new Map();
        if(rows.some(row=>row.categorie)) {
            for(const category of new Set(rows.map(row=>row.categorie).filter(Boolean))) {
                if(!rows.some(row=>row.categorie===category)) continue;
                const group=document.createElement('optgroup');group.label=category;groups.set(category,group);select.append(group);
            }
        }
        rows.forEach(row=>{const option=node('option',row.nom);option.value=row.id ?? row.code;(groups.get(row.categorie) || select).append(option);});
    }
    function templatesForDemarche() {
        return (data.templates || []).filter(t=>!demarcheFilter.value || !t.demarche_ids.length
            || t.demarche_ids.some(id=>String(id)===demarcheFilter.value));
    }
    function updateTemplateFilter() {
        const selected=templateFilter.value;
        options(templateFilter,templatesForDemarche(),'---');
        templateFilter.value=selected;
        panel.querySelector('[data-balises-template-label]').hidden=!demarcheFilter.value;
    }
    function drawList() {
        list.replaceChildren();const query=panel.querySelector('[data-balises-search]').value.toLocaleLowerCase('fr');
        const state=panel.querySelector('[data-balises-state]').value;
        const source=sourceFilter.value,demarche=demarcheFilter.value;
        const usedCodes=new Set(templatesForDemarche().filter(t=>!templateFilter.value || String(t.id)===templateFilter.value)
            .flatMap(t=>t.balise_codes));
        const usedTemplates=templatesForDemarche().filter(t=>!templateFilter.value || String(t.id)===templateFilter.value);
        for(const item of data.balises.filter(b=>(!state || b.actif===(state==='actif'))
            && (!source || (b.source || (b.mode==='CONNUE' ? 'AGIDA' : 'MANUELLE'))===source)
            && (!demarche || (b.id_template ? usedTemplates.some(t=>String(t.id)===String(b.id_template)) : usedCodes.has(b.code)))
            && `${b.code} ${b.libelle}`.toLocaleLowerCase('fr').includes(query))) {
            const button=node('button');button.type='button';button.className='bo-documents-card';
            button.classList.toggle('is-unconfigured',item.actif && item.erreurs.length>0);
            const identity=node('div');identity.append(node('strong',item.libelle),node('small',item.code),node('small',item.id_template ? `Template : ${item.template_nom || item.id_template}` : item.source==='AGIDA' ? 'AGIDA · Globale' : 'Sans template · À rattacher'));
            const state=node('span',!item.actif ? 'Inactive' : item.erreurs.length ? 'À configurer' : item.mode==='CONNUE' ? (item.source==='CALCULEE' ? 'Valeur calculée' : item.source==='FORMULAIRE' ? 'Formulaire' : 'AGIDA') : 'À renseigner');
            state.className='bo-documents-badge '+(!item.actif || item.erreurs.length ? 'is-warning' : 'is-success');
            button.append(identity,state);button.addEventListener('click',()=>{location.hash=`documents/balises/${item.id}`;});list.append(button);
        }
        if(!list.children.length) list.append(node('p','Aucune balise ne correspond à la recherche.'));
    }
    function sourceVisibility() {
        const global=form.elements.source.value==='AGIDA';
        for(const option of form.elements.type.options)option.disabled=false;
        const multiple=form.elements.type.value==='MULTISELECT';
        panel.querySelector('[data-balise-choices]').hidden=!multiple;form.elements.choix.required=multiple;
        for(const option of form.elements.type.options) if(option.value==='MULTISELECT') option.disabled=form.elements.source.value!=='MANUELLE';
        panel.querySelector('[data-balise-template]').hidden=global;
        form.elements.id_template.disabled=global;form.elements.id_template.required=!global;
        panel.querySelector('[data-balise-property]').hidden=form.elements.source.value!=='AGIDA';
        form.elements.source_propriete.required=form.elements.source.value==='AGIDA';
        panel.querySelector('[data-balise-mappings]').hidden=!['FORMULAIRE','CALCULEE'].includes(form.elements.source.value);
        panel.querySelector('[data-balise-item-label]').hidden=form.elements.type.value!=='LIST';
        form.elements.libelle_element.required=form.elements.type.value==='LIST';
        for(const option of form.elements.source_propriete.options) {
            const used=data.balises.find(item=>item.id!==current?.id && (item.source==='AGIDA' || (!item.source && item.mode==='CONNUE')) && (item.source_propriete || item.code)===option.value);
            option.disabled=!!option.value && !!used;
            option.title=used ? `Déjà utilisée par la balise « ${used.libelle} » (${used.code}).` : '';
        }
        updateValidity();
    }
    function fieldPicker(select) {
        const wrapper=node('span');wrapper.className='bo-balise-field-picker';
        const trigger=node('button');trigger.type='button';trigger.className='bo-balise-field-trigger';
        trigger.setAttribute('aria-haspopup','listbox');trigger.setAttribute('aria-expanded','false');
        const popup=node('span');popup.className='bo-balise-field-options';popup.hidden=true;
        const search=node('input');search.type='search';search.placeholder='Rechercher un champ…';search.setAttribute('aria-label','Rechercher un champ du formulaire');
        const results=node('span');results.setAttribute('role','listbox');
        const count=node('small');count.setAttribute('role','status');
        popup.append(search,count,results);
        const normalize=value=>value.normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLocaleLowerCase();
        function filter() {
            const terms=normalize(search.value).trim().split(/\s+/).filter(Boolean);
            let visible=0;
            for(const item of results.children) {
                item.hidden=!terms.every(term=>normalize(item.textContent).includes(term));
                if(!item.hidden)visible++;
            }
            count.textContent=visible ? `${visible} champ${visible>1 ? 's' : ''}` : 'Aucun champ ne correspond à votre recherche.';
            if(!popup.hidden)position();
        }
        search.addEventListener('input',filter);
        search.addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();results.querySelector('button:not([hidden]):not(:disabled)')?.click();}});
        select.classList.add('bo-balise-field-native');
        select.tabIndex=-1;
        wrapper.append(select,trigger,popup);
        const close=()=>{popup.hidden=true;trigger.setAttribute('aria-expanded','false');};
        function position() {
            const rect=trigger.getBoundingClientRect(),width=Math.min(Math.max(rect.width,400),window.innerWidth-24);
            popup.style.width=`${width}px`;
            popup.style.left=`${Math.max(12,Math.min(rect.left,window.innerWidth-width-12))}px`;
            const below=window.innerHeight-rect.bottom-12,above=rect.top-12;
            const height=Math.min(320,Math.max(below,above));
            popup.style.maxHeight=`${Math.max(0,height)}px`;
            const popupHeight=Math.min(popup.scrollHeight,height,window.innerHeight-24);
            const preferredTop=below>=Math.min(200,height) ? rect.bottom+4 : rect.top-popupHeight-4;
            popup.style.top=`${Math.max(12,Math.min(preferredTop,window.innerHeight-popupHeight-12))}px`;
        }
        function sync() {
            trigger.textContent=select.selectedOptions[0]?.textContent || 'Choisir un champ';
            trigger.disabled=select.disabled;trigger.classList.toggle('is-placeholder',!select.value);
            trigger.setAttribute('aria-label',`Champ du formulaire : ${trigger.textContent}`);
            results.replaceChildren();
            for(const option of select.options) {
                if(!option.value || option.hidden) continue;
                const item=node('button',option.textContent);item.type='button';item.setAttribute('role','option');
                item.setAttribute('aria-selected',String(option.selected));item.disabled=option.disabled;
                item.addEventListener('click',()=>{select.value=option.value;select.dispatchEvent(new Event('change',{bubbles:true}));close();trigger.focus();});
                results.append(item);
            }
            filter();
            if(select.disabled) close();
            if(!popup.hidden) position();
        }
        trigger.addEventListener('click',()=>{if(!popup.hidden) {close();return;} search.value='';sync();popup.hidden=false;trigger.setAttribute('aria-expanded','true');position();search.focus();});
        wrapper.addEventListener('keydown',event=>{
            if(event.key==='Escape') {close();trigger.focus();event.preventDefault();}
            if(event.key==='Tab') close();
            if(!popup.hidden && ['ArrowDown','ArrowUp','Home','End'].includes(event.key) && !(event.target===search && ['Home','End'].includes(event.key))) {
                event.preventDefault();const items=[...results.querySelectorAll('button:not([hidden]):not(:disabled)')];
                const index=items.indexOf(document.activeElement);
                items[event.key==='Home' ? 0 : event.key==='End' ? items.length-1 : (index+(event.key==='ArrowDown' ? 1 : -1)+items.length)%items.length]?.focus();
            }
        });
        wrapper.addEventListener('focusout',event=>{if(!wrapper.contains(event.relatedTarget)) close();});
        window.addEventListener('resize',close);
        window.addEventListener('scroll',event=>{if(!popup.contains(event.target)) close();},{capture:true,passive:true});
        // Les validations changent aria-invalid pendant la saisie et le blur :
        // ne pas reconstruire les boutons entre mousedown et click.
        new MutationObserver(sync).observe(select,{childList:true,subtree:true,attributes:true,attributeFilter:['disabled']});
        select.addEventListener('change',sync);sync();return wrapper;
    }
    async function addSource(value={}) {
        const row=node('div');row.className='bo-balise-source-row';
        const demarcheLabel=node('label','Démarche'),fieldLabel=node('label','Champ du formulaire');
        const demarche=node('select'),field=node('select'),remove=node('button','×');remove.type='button';remove.title='Supprimer le champ';remove.setAttribute('aria-label','Supprimer le champ');
        remove.dataset.sourceRemove='';
        demarche.dataset.sourceDemarche='';field.dataset.sourceChamp='';
        options(demarche,availableDemarches(),'Choisir une démarche');options(field,[],'Choisir une démarche d’abord');
        demarche.disabled=availableDemarches().length===1;
        remove.hidden=demarche.disabled;
        const feedback=node('span');feedback.dataset.sourceFeedback='';feedback.className='back-office-acte-help bo-source-warning';feedback.tabIndex=0;feedback.setAttribute('aria-label','Champ incompatible');feedback.hidden=true;
        const warning=node('span','⚠');warning.setAttribute('aria-hidden','true');
        const errorBubble=node('span');errorBubble.className='back-office-acte-help-bubble';errorBubble.setAttribute('role','tooltip');errorBubble.id=`source-warning-${crypto.randomUUID()}`;feedback.setAttribute('aria-describedby',errorBubble.id);feedback.append(warning,errorBubble);
        const fieldHeading=node('span','Champ du formulaire ');fieldHeading.append(feedback);
        demarcheLabel.replaceChildren(node('span','Démarche'),demarche);fieldLabel.replaceChildren(fieldHeading,fieldPicker(field));row.append(demarcheLabel,fieldLabel,remove);sources.append(row);
        const secondLabel=node('label','Second champ date/heure'),second=node('select');second.dataset.secondField='';
        secondLabel.textContent='Second champ';
        const treatmentLabel=node('label','Traitement de la valeur'),treatment=node('select');treatment.dataset.sourceTreatment='';
        for(const [key,label] of [['direct','Utiliser la réponse'],['convert','Convertir en Oui/Non'],['compare','Comparer deux champs']])treatment.add(new Option(label,key));
        treatment.value=value.conversion_booleenne?.condition==='compare' ? 'compare' : value.conversion_booleenne?.condition ? 'convert' : 'direct';
        treatmentLabel.append(treatment);row.append(treatmentLabel);
        treatmentLabel.className='bo-source-treatment';
        const operationLabel=node('label','Condition'),operation=node('select');operation.dataset.comparisonOperation='';
        for(const [key,label] of [['eq','est égal à'],['ne','est différent de'],['lt','est avant / inférieur à'],['le','est avant / inférieur ou égal à'],['gt','est après / supérieur à'],['ge','est après / supérieur ou égal à']])operation.add(new Option(label,key));
        operation.value=value.conversion_booleenne?.operateur || 'eq';operationLabel.append(operation);row.append(operationLabel);
        operation.add(new Option('est à la même date et heure que','eq_instant'));operation.add(new Option('est à une date ou heure différente de','ne_instant'));
        if(value.conversion_booleenne?.precision==='instant' && ['eq','ne'].includes(operation.value))operation.value+='_instant';
        const precisionLabel=node('label','Comparer'),precision=node('select');precision.dataset.comparisonPrecision='';
        precision.add(new Option('Le jour uniquement','day'));precision.add(new Option('La date et l’heure','instant'));precision.value=value.conversion_booleenne?.precision || 'day';precisionLabel.append(precision);row.append(precisionLabel);
        const summary=node('small');summary.dataset.comparisonSummary='';row.append(summary);
        treatment.addEventListener('change',()=>{if(treatment.value!=='direct')form.elements.type.value='BOOLEAN';updateValidity();});
        operation.addEventListener('change',updateValidity);precision.addEventListener('change',updateValidity);
        secondLabel.append(fieldPicker(second));row.append(secondLabel);secondLabel.hidden=true;
        const conversion=node('div');conversion.dataset.booleanConversion='';conversion.className='bo-boolean-conversion';conversion.hidden=true;
        const conditionLabel=node('label','Conversion en Oui/Non'),condition=node('select');condition.dataset.booleanCondition='';
        for(const [key,label] of [['','Sans conversion'],['contains','Contient'],['equals','Est égal à'],['nonempty','Est non vide']])condition.add(new Option(label,key));
        condition.value=value.conversion_booleenne?.condition || '';
        conditionLabel.append(condition);
        const textLabel=node('label'),textHeading=node('span','Texte recherché '),text=node('input');
        const info=node('span');info.className='back-office-acte-help';info.tabIndex=0;info.setAttribute('aria-label','Aide sur le texte recherché');
        const icon=node('span','i');icon.className='back-office-acte-help-icon';icon.setAttribute('aria-hidden','true');
        const bubble=node('span','Avec « Contient », séparez les mots par des espaces : « bivouac tente » donne Oui si tous ces mots sont présents, dans n’importe quel ordre et même séparés par d’autres mots. Avec « Est égal à », le texte complet est comparé. Majuscules, accents et ponctuation sont ignorés.');
        bubble.className='back-office-acte-help-bubble';bubble.id=`boolean-help-${crypto.randomUUID()}`;bubble.setAttribute('role','tooltip');info.setAttribute('aria-describedby',bubble.id);
        info.append(icon,bubble);textHeading.append(info);textLabel.append(textHeading);
        text.type='text';text.maxLength=500;text.dataset.booleanText='';text.placeholder='Ex. : bivouac tente';text.value=value.conversion_booleenne?.texte || '';textLabel.append(text);
        const help=node('small','Condition vérifiée → Oui ; sinon → Non. Une réponse absente reste vide. Majuscules, accents et ponctuation sont ignorés des deux côtés.');
        conversion.append(conditionLabel,textLabel,help);row.append(conversion);
        condition.addEventListener('change',updateValidity);text.addEventListener('input',updateValidity);
        remove.addEventListener('click',()=>{row.remove();refreshMappingScope();});
        updateValidity();
        async function loadFields(selected='') {
            const id=demarche.value;
            options(field,[],'Chargement…');field.disabled=true;
            field.sourceFields=[];
            updateValidity();
            if(!id) {options(field,[],'Choisir une démarche d’abord');updateValidity();return;}
            try {
                const result=await api(`/back-office/documents/balises/champs/${id}/`);
                if(demarche.value!==id || !row.isConnected) return;
                field.sourceFields=result.champs;
                options(second,result.champs.filter(c=>comparisonFamily(c.type)).map(c=>({id:c.id,nom:`${c.nom} · ${c.type}`})),'Choisir le second champ');
                second.value=value.id_champ_secondaire || '';
                options(field,result.champs.map(c=>({id:c.id,nom:`${c.nom} · ${c.type} (#${c.id})`})),'Choisir un champ');
                field.value=selected;field.disabled=false;
            } catch(error) {message(saveStatus,error.message,true);options(field,[],'Chargement impossible');}
            finally {updateValidity();}
        }
        demarche.addEventListener('change',()=>loadFields());
        if(value.id_demarche) {demarche.value=value.id_demarche;await loadFields(String(value.id_champ));}
    }
    function availableDemarches() {
        const template=(data.templates || []).find(item=>String(item.id)===form.elements.id_template.value);
        if(!template) return [];
        return data.demarches.filter(item=>!template.demarche_ids.length || template.demarche_ids.some(id=>String(id)===String(item.id)));
    }
    async function refreshMappingScope() {
        const allowed=availableDemarches();
        const add=panel.querySelector('[data-balise-add-source]');
        add.hidden=allowed.length<=1;
        add.disabled=allowed.length<=1 || sources.children.length>=allowed.length;
        add.title=add.disabled ? 'Toutes les démarches disponibles ont déjà une configuration.' : '';
        for(const row of [...sources.children]) {
            const select=row.querySelector('[data-source-demarche]'),previous=select.value;
            options(select,allowed,'Choisir une démarche');
            select.value=allowed.some(item=>String(item.id)===previous) ? previous : (allowed.length===1 ? String(allowed[0].id) : '');
            select.disabled=allowed.length===1;
            row.querySelector('[data-source-remove]').hidden=allowed.length===1;
            if(select.value!==previous) select.dispatchEvent(new Event('change'));
        }
        if(['FORMULAIRE','CALCULEE'].includes(form.elements.source.value) && allowed.length===1 && !sources.children.length) {
            await addSource({id_demarche:allowed[0].id});
            if(sources.firstElementChild) {
                sources.firstElementChild.querySelector('[data-source-demarche]').disabled=true;
                sources.firstElementChild.querySelector('[data-source-remove]').hidden=true;
            }
        }
        add.disabled=allowed.length<=1 || sources.children.length>=allowed.length;
        updateValidity();
    }
    async function route() {
        if(!data || panel.hidden) return;
        const match=location.hash.match(/^#documents\/balises(?:\/(nouvelle|\d+))?(?:\?(.*))?$/);if(!match) return;
        const version=++routeVersion;
        if(!match[1]) {detail.hidden=true;list.hidden=false;toolbar.hidden=false;drawList();return;}
        current=match[1]==='nouvelle' ? null : data.balises.find(item=>String(item.id)===match[1]);
        if(match[1]!=='nouvelle' && !current) {message(status,'Cette balise n’est plus disponible.',true);location.hash='documents/balises';return;}
        const params=new URLSearchParams(match[2] || '');returnTemplate=/^[1-9][0-9]*$/.test(params.get('template') || '') ? params.get('template') : null;
        panel.querySelector('[data-balise-back]').textContent=returnTemplate ? '← Revenir au template' : '← Toutes les balises';
        form.reset();list.hidden=true;toolbar.hidden=true;detail.hidden=false;message(saveStatus,'');
        panel.querySelector('[data-balise-title]').textContent=current ? current.libelle : 'Nouvelle balise';
        panel.querySelector('[data-balise-delete]').hidden=!current;
        const impact=panel.querySelector('[data-balise-impact]');impact.replaceChildren();
        const usages=current ? (data.templates || []).filter(template=>(!current.id_template || String(template.id)===String(current.id_template)) && (template.balise_codes || []).includes(current.code)) : [];
        impact.hidden=!current;
        if(current && !usages.length) impact.append(node('strong','Cette balise n’est utilisée par aucun template.'));
        if(usages.length) {
            impact.append(node('strong',`Cette balise est utilisée par ${usages.length} template${usages.length>1 ? 's' : ''}. Toute modification s’y appliquera.`));
            const details=node('details'),summary=node('summary',usages.length>1 ? 'Voir les templates concernés' : 'Voir le template concerné'),list=node('ul');
            usages.forEach(template=>{const row=node('li'),link=node('a',template.nom);link.href=`#documents/templates/${template.id}`;row.append(link);list.append(row);});
            details.append(summary,list);impact.append(details);
        }
        options(form.elements.source_propriete,data.proprietes,'Choisir une information');options(form.elements.type,data.types,'Choisir un type');
        form.elements.choix.value=(current?.choix || []).join('\n');
        for(const name of ['code','libelle','source','source_propriete','type','libelle_element','help_text']) form.elements[name].value=current?.[name] || '';
        form.elements.code.disabled=!!current;
        options(form.elements.id_template,data.templates || [],'Choisir un template');
        form.elements.id_template.value=current?.id_template || returnTemplate || '';
        if(!current) {form.elements.code.value=params.get('code') || '';form.elements.source.value='MANUELLE';form.elements.type.value='';}
        form.elements.actif.checked=current ? current.actif : true;
        sources.replaceChildren();sourceVisibility();
        for(const source of current?.sources || []) {if(version!==routeVersion) return;await addSource(source);}
        await refreshMappingScope();
        updateValidity();
    }
    async function load() {
        if(loading || panel.hidden) return;loading=true;message(status,'Chargement du catalogue…');
        try {
            data=await api(panel.dataset.balisesCatalogue);
            const selected=demarcheFilter.value;
            options(demarcheFilter,data.demarches,'---');
            demarcheFilter.value=selected;
            updateTemplateFilter();
            message(status,'');await route();
        }
        catch(error) {message(status,error.message,true);} finally {loading=false;}
    }
    panel.querySelector('[data-balises-search]').addEventListener('input',drawList);
    panel.querySelector('[data-balises-state]').addEventListener('change',drawList);
    sourceFilter.addEventListener('change',drawList);
    demarcheFilter.addEventListener('change',()=>{templateFilter.value='';updateTemplateFilter();drawList();});
    templateFilter.addEventListener('change',drawList);
    panel.querySelector('[data-balise-new]').addEventListener('click',()=>{location.hash='documents/balises/nouvelle';});
    for(const selector of ['[data-balise-back]','[data-balise-cancel]']) panel.querySelector(selector).addEventListener('click',()=>{location.hash=returnTemplate ? `documents/templates/${returnTemplate}` : 'documents/balises';});
    form.elements.source.addEventListener('change',()=>{sourceVisibility();refreshMappingScope();});
    form.elements.id_template.addEventListener('change',refreshMappingScope);
    form.elements.type.addEventListener('change',()=>{
        if(form.elements.type.value==='LIST') form.elements.source.value='MANUELLE';
        sourceVisibility();
    });
    panel.querySelector('[data-balise-add-source]').addEventListener('click',async()=>{await addSource();await refreshMappingScope();});
    form.addEventListener('input',updateValidity);
    panel.querySelector('[data-balise-delete]').addEventListener('click',async()=>{
        if(!current || form.dataset.saving==='true') return;
        const count=(data.templates || []).filter(template=>(!current.id_template || String(template.id)===String(current.id_template)) && template.balise_codes.includes(current.code)).length;
        const warning=count ? `La balise « ${current.code} » est utilisée par ${count} template${count>1 ? 's' : ''}. Sa suppression rendra ${count>1 ? 'ces templates invalides : il faudra les corriger' : 'ce template invalide : il faudra le corriger'}.` : `La balise « ${current.code} » n’est utilisée par aucun template.`;
        if(!window.confirm(`${warning}\n\nConfirmer la suppression ?`)) return;
        form.dataset.saving='true';const buttons=[...form.querySelectorAll('button')];buttons.forEach(button=>{button.disabled=true;});
        try {
            const payload=new FormData();payload.set('csrfmiddlewaretoken',form.querySelector('[name=csrfmiddlewaretoken]').value);
            await api(`/back-office/documents/balises/${current.id}/supprimer/`,{method:'POST',body:payload});
            data.balises=data.balises.filter(item=>item.id!==current.id);
            location.hash='documents/balises';message(status,'Balise supprimée.');
        } catch(error) {message(saveStatus,error.message,true);}
        finally {form.dataset.saving='false';buttons.forEach(button=>{button.disabled=false;});updateValidity();}
    });
    form.addEventListener('change',updateValidity);
    form.addEventListener('submit',async event=>{
        event.preventDefault();if(form.dataset.saving==='true') return;
        updateValidity();if(saveButton.disabled) return;
        const payload=new FormData(form);payload.set('code',form.elements.code.value);
        const mappings=['FORMULAIRE','CALCULEE'].includes(form.elements.source.value) ? [...sources.children].map(row=>({
            id_demarche:row.querySelector('[data-source-demarche]').value,id_champ:row.querySelector('[data-source-champ]').value,
            id_champ_secondaire:row.querySelector('[data-source-treatment]').value==='compare' ? row.querySelector('[data-second-field]').value : null,
            conversion_booleenne:row.querySelector('[data-source-treatment]').value==='compare' ? {
                condition:'compare',operateur:row.querySelector('[data-comparison-operation]').value.replace('_instant',''),precision:row.querySelector('[data-comparison-precision]').value} : form.elements.source.value==='FORMULAIRE' && row.querySelector('[data-source-treatment]').value==='convert' && form.elements.type.value==='BOOLEAN' && row.querySelector('[data-boolean-condition]').value ? {
                condition:row.querySelector('[data-boolean-condition]').value,texte:row.querySelector('[data-boolean-text]').value} : {}})) : [];
        if(['FORMULAIRE','CALCULEE'].includes(form.elements.source.value) && (!mappings.length || mappings.some(row=>!row.id_demarche || !row.id_champ))) {message(saveStatus,'Choisissez au moins une démarche et son champ de formulaire.',true);return;}
        payload.set('sources',JSON.stringify(mappings));
        const buttons=[...form.querySelectorAll('button')];buttons.forEach(button=>{button.disabled=true;});form.dataset.saving='true';message(saveStatus,'Enregistrement et réanalyse des templates…');
        try {
            const result=await api(current ? `/back-office/documents/balises/${current.id}/enregistrer/` : '/back-office/documents/balises/creer/',{method:'POST',body:payload});
            const index=data.balises.findIndex(item=>item.id===result.balise.id);if(index<0) data.balises.push(result.balise);else data.balises[index]=result.balise;
            history.replaceState(null,'',`#documents/balises/${result.balise.id}${returnTemplate ? '?template='+encodeURIComponent(returnTemplate) : ''}`);
            await route();message(saveStatus,['Balise enregistrée.',...(result.warnings || [])].join(' '));
        } catch(error) {message(saveStatus,error.message,true);}
        finally {form.dataset.saving='false';buttons.forEach(button=>{button.disabled=false;});updateValidity();}
    });
    window.addEventListener('hashchange',()=>{if(!panel.hidden) {if(data) route();else load();}});
    new MutationObserver(()=>{if(!panel.hidden) load();}).observe(panel,{attributes:true,attributeFilter:['hidden']});
    if(!panel.hidden) load();
});
