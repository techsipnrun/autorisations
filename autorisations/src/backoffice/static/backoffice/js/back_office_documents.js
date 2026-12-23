document.addEventListener('DOMContentLoaded', () => {
    const panel = document.querySelector('[data-documents-catalogue]');
    if (!panel) return;
    const liste = panel.querySelector('[data-documents-liste]');
    const fiche = panel.querySelector('[data-document-fiche]');
    const statut = panel.querySelector('[data-documents-status]');
    const rapport = panel.querySelector('[data-document-rapport]');
    const toolbar = panel.querySelector('[data-documents-toolbar]');
    const recherche = panel.querySelector('[data-documents-recherche]');
    const filtre = panel.querySelector('[data-documents-filtre]');
    const filtreDemarche = panel.querySelector('[data-documents-demarche]');
    const filtreType = panel.querySelector('[data-documents-type]');
    const filtreStatut = panel.querySelector('[data-documents-statut]');
    const edition = panel.querySelector('[data-document-edition]');
    const editButton = panel.querySelector('[data-document-edit]');
    const refreshButton = panel.querySelector('[data-document-refresh]');
    refreshButton.addEventListener('click', async () => {
        if(!selection?.verification_url || refreshButton.disabled) return;
        const id=selection.id;
        const requestedRoute=location.hash;
        refreshButton.disabled=true;refreshButton.setAttribute('aria-busy','true');
        signaler('Relecture du Word et synchronisation des balises…');
        try {
            const response=await fetch(selection.verification_url,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'X-CSRFToken':edition.querySelector('[name=csrfmiddlewaretoken]').value}});
            if(!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
            const result=await response.json();
            if(!response.ok) throw new Error(result.erreur || 'Impossible d’actualiser le modèle.');
            const updated=result.template;
            templates=templates.map(item=>item.id===id ? updated : item);
            const choices=await fetch(panel.dataset.documentsOptions,{credentials:'same-origin',cache:'no-store'});
            if(choices.ok && choices.headers.get('content-type')?.includes('application/json')) optionsEdition=await choices.json();
            if(selection?.id===id && !fiche.hidden && !panel.hidden && location.hash===requestedRoute) {
                selection=updated;
                if(edition.hidden) ouvrir(updated,false,false);else afficherRapport(updated.rapport);
                signaler('');
            }
        } catch(error) {if(selection?.id===id) signaler(error.message,true);}
        finally {refreshButton.disabled=false;refreshButton.removeAttribute('aria-busy');}
    });
    let optionsEdition = null;
    let creating = false;
    let chargement = false, selection = null, templates = [];
    function element(tag, text) {
        const node = document.createElement(tag);
        node.textContent = text;
        return node;
    }
    const variables = {'dossier.emplacement':'Emplacement du dossier', 'dossier.numero':'Numéro du dossier',
        'date.annee':'Année en cours', 'beneficiaire.identite':'NOM-Prénom ou Raison sociale bénéficiaire', 'date.jour':'JJ-MM-AA', 'document.numero':'Numéro du document'};
    const variableTitle = code => code==='date.annee' ? optionsEdition?.filename_date?.year || ''
        : code==='date.jour' ? optionsEdition?.filename_date?.day || ''
        : code==='beneficiaire.identite' ? 'La raison sociale est utilisée en priorité ; si elle est vide, le NOM-Prénom est utilisé. Les espaces sont remplacés par des tirets.' : '';
    function afficherPatron(cible, patron) {
        const value=patron.replaceAll('{num_doss}', '{dossier.numero}');
        cible.replaceChildren();
        let start=0;
        for(const match of value.matchAll(/\{([^{}]+)\}/g)) {
            const code=match[1];
            if(!Object.hasOwn(variables,code)) continue;
            cible.append(document.createTextNode(value.slice(start,match.index)));
            const token=element('span',variables[code]+(code==='dossier.emplacement' ? ' /' : ''));
            token.className='bo-document-token';token.dataset.variable=code;token.title=variableTitle(code);
            cible.append(token);
            start=match.index+match[0].length;
            // Le séparateur final est déjà visible dans la chip d'emplacement.
            if(code==='dossier.emplacement' && value[start]==='/') start++;
        }
        cible.append(document.createTextNode(value.slice(start)));
    }
    const tokenFields = [...edition.querySelectorAll('[data-token-field]')].map(container => {
        const name=container.dataset.tokenField, input=edition.elements[name];
        const editor=container.querySelector('[data-token-editor]'), choices=container.querySelector('[data-token-choices]');
        const allowed=name==='nom_fichier' ? ['dossier.numero', 'date.annee', 'beneficiaire.identite', 'date.jour', 'document.numero'] : ['dossier.emplacement','dossier.numero'];
        const canonical=value => value.replaceAll('{num_doss}', '{dossier.numero}');
        function raw() {
            return [...editor.childNodes].map(node => node.nodeType===Node.ELEMENT_NODE && node.dataset.variable
                ? `{${node.dataset.variable}}` : node.textContent).join('').replaceAll('\u200b','');
        }
        function sync() {
            const value=canonical(raw());
            input.value=name==='nom_fichier' ? value.replace(/\.docx$/i,'')+'.docx' : value;
            choices.querySelectorAll('button').forEach(button => {
                button.disabled=value.includes(`{${button.dataset.variable}}`);
            });
        }
        function chip(code) {
            const token=element('span','');token.className='bo-document-token';token.contentEditable='false';token.dataset.variable=code;
            token.title=variableTitle(code);
            const label=element('span',variables[code]);
            if(code==='dossier.emplacement') label.append(element('span',' /'));
            const remove=element('button','×');remove.type='button';remove.className='bo-document-token-remove';
            remove.setAttribute('aria-label',`Retirer ${variables[code]}`);
            remove.addEventListener('click',()=>{token.remove();sync();editor.focus();});
            token.append(label,remove);return token;
        }
        function load(value) {
            value=canonical(value || '');
            if(name==='nom_fichier') value=value.replace(/\.docx$/i,'');
            editor.replaceChildren();
            const pattern=/\{(dossier\.emplacement|dossier\.numero|date\.annee|date\.jour|beneficiaire\.identite|document\.numero)\}/g;
            let start=0;
            for(const match of value.matchAll(pattern)) {
                editor.append(document.createTextNode(value.slice(start,match.index)));
                editor.append(chip(match[1]));start=match.index+match[0].length;
            }
            editor.append(document.createTextNode(value.slice(start)));sync();
        }
        allowed.forEach(code => {
            const button=element('button',variables[code]);button.type='button';button.dataset.variable=code;
            button.className='bo-document-variable-choice';
            button.addEventListener('mousedown',event=>event.preventDefault());
            button.addEventListener('click',()=>{
                if(raw().includes(`{${code}}`)) return;
                const selection=window.getSelection();
                let range=selection.rangeCount ? selection.getRangeAt(0) : null;
                if(!range || !editor.contains(range.commonAncestorContainer)) {
                    range=document.createRange();range.selectNodeContents(editor);range.collapse(false);
                }
                const token=chip(code);range.deleteContents();range.insertNode(token);
                const space=document.createTextNode('');token.after(space);
                range.setStartAfter(token);range.collapse(true);selection.removeAllRanges();selection.addRange(range);
                sync();editor.focus();
            });
            choices.append(button);
        });
        editor.addEventListener('input',sync);
        editor.addEventListener('blur',event=>{if(!container.contains(event.relatedTarget)) load(input.value);});
        editor.addEventListener('keydown',event=>{if(event.key==='Enter') event.preventDefault();});
        editor.addEventListener('paste',event=>{
            event.preventDefault();
            const text=event.clipboardData.getData('text/plain').replace(/[\r\n]/g,'');
            const selection=window.getSelection();
            if(!selection.rangeCount) return;
            const range=selection.getRangeAt(0);range.deleteContents();
            const node=document.createTextNode(text);range.insertNode(node);range.setStartAfter(node);range.collapse(true);
            sync();
        });
        input.addEventListener('change',()=>load(input.value));
        function refreshTitles() {
            choices.querySelectorAll('button').forEach(button=>{button.title=variableTitle(button.dataset.variable);});
            editor.querySelectorAll('[data-variable]').forEach(token=>{token.title=variableTitle(token.dataset.variable);});
        }
        return {name,input,editor,load,sync,refreshTitles};
    });
    function configurationBadge(template) {
        return badge(template.configuration_complete ? 'Configuration complète' : 'Configuration incomplète',
            template.configuration_complete ? 'is-success' : 'is-warning');
    }
    function signaler(texte, erreur = false) {
        statut.textContent = texte;
        statut.classList.toggle('is-error', erreur);
    }
    function messageLocal(cible, texte, erreur = false) {
        cible.textContent = texte;
        cible.classList.toggle('is-error', erreur);
    }
    function effacerErreursChamps() {
        edition.querySelectorAll('[data-document-field-error]').forEach(node=>node.remove());
        edition.querySelectorAll('[aria-invalid]').forEach(node=>node.removeAttribute('aria-invalid'));
        edition.querySelectorAll('[aria-errormessage]').forEach(node=>node.removeAttribute('aria-errormessage'));
    }
    function erreurChamp(nom, texte) {
        const token=tokenFields.find(field=>field.name===nom);
        const target=token?.editor || (nom==='demarches' ? panel.querySelector('[data-document-demarches]').closest('fieldset') : edition.elements.namedItem(nom));
        if(!target || !target.setAttribute) return null;
        const error=element('small',texte);error.id=`document-field-error-${nom}`;error.dataset.documentFieldError='';error.className='bo-document-field-error';error.setAttribute('role','alert');
        target.setAttribute('aria-invalid','true');target.setAttribute('aria-errormessage',error.id);
        (target.closest('[data-token-field]') || target.closest('label') || target).append(error);
        return target;
    }
    function fermerEdition() {
        edition.hidden = true;
        panel.querySelector('[data-document-informations]').hidden = false;
        panel.querySelector('[data-document-configuration]').hidden = false;
        editButton.setAttribute('aria-expanded', 'false');
        panel.querySelector('[data-document-retour]').disabled = false;
    }
    function badge(texte, classe = '') {
        const node = element('span', texte);
        node.className = `bo-documents-badge ${classe}`;
        return node;
    }
    function dessinerListe() {
        liste.replaceChildren();
        const terme = recherche.value.trim().toLocaleLowerCase('fr');
        const visibles = templates.filter(t => (!filtreType.value || (t.usage || 'classique')===filtreType.value) && (!filtre.value || t.actif === (filtre.value === 'actif'))
            && (!filtreDemarche.value || !t.demarche_ids.length || t.demarche_ids.some(id => String(id) === filtreDemarche.value))
            && (!filtreStatut.value || (filtreStatut.value==='valide' ? t.rapport?.valide===true : t.rapport?.valide===false))
            && `${t.nom} ${t.nature}`.toLocaleLowerCase('fr').includes(terme));
        panel.querySelector('[data-documents-compte]').textContent = `${visibles.length} / ${templates.length} templates`;
        for (const template of visibles) {
            const bouton = element('button', '');
            bouton.type = 'button';
            bouton.className = 'bo-documents-card';
            const infos = element('div', '');
            infos.append(element('strong', template.nom), element('small', [template.nature].filter(Boolean).join(' · ')));
            const etat = element('div', '');
            etat.className = 'bo-documents-card-status';
            etat.append(badge(template.actif ? 'Actif' : 'Inactif', template.actif ? 'is-success' : ''));
            etat.append(configurationBadge(template));
            etat.append(badge(template.rapport ? (template.rapport.valide ? 'Vérifié · valide' : 'À corriger') : 'Non vérifié', template.rapport ? (template.rapport.valide ? 'is-success' : 'is-error') : 'is-warning'));
            etat.append(element('span', '→'));
            bouton.append(infos, etat);
            bouton.addEventListener('click', () => ouvrir(template));
            liste.append(bouton);
        }
        if (!visibles.length) {
            const vide = element('p', templates.length ? 'Aucun template ne correspond à ces filtres.' : 'Aucun template. Ajoutez votre premier modèle dans Django Admin.');
            vide.className = 'bo-documents-empty';
            liste.append(vide);
        }
    }
    function afficherRapport(data) {
        panel.querySelector('[data-document-suivi-disabled]').hidden = selection.usage !== 'fiche_suivi' || selection.fiche_suivi_enabled === true;
        rapport.replaceChildren();
        const balisesSection=panel.querySelector('[data-document-balises]');
        const sdt=selection.usage==='fiche_suivi';
        const add=panel.querySelector('[data-document-balise-add]');
        add.href=sdt ? '#documents/tags/nouveau' : `#documents/balises/nouvelle?template=${selection.id}`;
        add.hidden=false;
        add.title=add.ariaLabel=sdt ? 'Ajouter un tag' : 'Ajouter une balise à ce template';
        balisesSection.querySelector('h3').textContent=sdt ? 'Tags du modèle' : 'Balises du modèle';
        balisesSection.setAttribute('aria-label',sdt ? 'Tags du modèle' : 'Balises du modèle');
        const balisesTable=panel.querySelector('[data-document-balises-table]');
        balisesTable.replaceChildren();balisesSection.hidden=creating;
        if (!data) {
            const vide = element('p', 'Le rapport de ce modèle est indisponible.');
            vide.className = 'bo-documents-empty';
            rapport.append(vide);
            return;
        }
        const resultat = element('div', '');
        resultat.className = `bo-documents-result ${data.valide ? '' : 'is-error'}`;
        resultat.append(element('h3', data.valide ? '✓ Modèle valide' : '✗ Template invalide'));
        resultat.append(element('p', data.moteur==='sdt'
            ? (data.syntaxe_valide ? '✓ Structure des contrôles Word lisible' : '✗ Structure des contrôles Word non validée')
            : (data.syntaxe_valide ? '✓ Syntaxe docxtpl valide' : '✗ Syntaxe docxtpl non validée')));
        rapport.append(resultat);
        const compteurs = data.compteurs || {};
        const compte = element('ul', '');
        compte.className = 'bo-documents-metrics';
        for (const [texte, classe] of [[`${data.total || 0} Balises détectées`, ''], [`${compteurs.CONNUE || 0} CONNUES`, 'is-success'], [`${compteurs.A_RENSEIGNER || 0} A RENSEIGNER`, 'is-warning'], [`${compteurs.INCONNUE || 0} INCONNUE`, 'is-error']]) {
            const metric=element('li', texte); metric.className=classe; compte.append(metric);
        }
        rapport.append(compte);
        if (!data.analyse_complete) rapport.append(element('p', 'Analyse incomplète : la dernière liste synchronisée en base n’a pas été actualisée.'));
        for(const warning of data.avertissements || []) rapport.append(element('p', warning));
        if (data.erreurs.length) {
            const erreurs = element('ul', '');
            erreurs.className = 'bo-documents-errors';
            const globalErrors=data.moteur==='sdt'
                ? data.erreurs.filter(error=>!data.balises.some(tag=>error.startsWith(`${tag.code} :`)))
                : data.erreurs;
            for (const erreur of globalErrors) erreurs.append(element('li', erreur));
            if(globalErrors.length)rapport.append(erreurs);
            if(data.moteur==='sdt'){
                const count=data.balises.filter(tag=>tag.erreurs?.length).length;
                if(count)rapport.append(element('p',`${count} tag${count>1?'s':''} à corriger. Détails dans le tableau ci-dessous.`));
            }
        }
        const table = element('table', '');
        table.className = 'bo-documents-table';
        const head = element('thead', '');
        const entete = element('tr', '');
        entete.append(element('th', sdt ? 'Tag' : 'Balise'), element('th', 'Classement'));
        head.append(entete);
        table.append(head);
        const body = element('tbody', '');
        for (const balise of data.balises) {
            const ligne = element('tr', '');
            const classement = element('td', '');
            if(data.moteur==='sdt') {
                const errors=balise.erreurs || [];
                classement.append(badge(balise.origine==='MANUELLE' ? 'SAISIE MANUELLE' : balise.source_propriete ? (balise.origine==='FORMULAIRE' ? 'CONNUE FORMULAIRE' : 'CONNUE AGIDA') : 'À configurer', errors.length ? 'is-error' : 'is-success'));
                classement.append(element('small',balise.source_libelle || 'Information AGIDA non sélectionnée'));
                classement.append(element('small',`${balise.occurrences?.length || 0} occurrence(s)`));
                const configure=element('a','→ Configurer ce tag');
                configure.href=`#documents/tags/nouveau?code=${encodeURIComponent(balise.code)}`;
                configure.className='bo-balise-configurer';classement.append(configure);
                for(const error of errors) classement.append(element('small',error));
                ligne.classList.toggle('is-unconfigured',errors.length>0);
                ligne.append(element('td',balise.code),classement);body.append(ligne);continue;
            }
            const definition=optionsEdition?.balises_catalogue?.[`${selection.id}:${balise.code}`] || optionsEdition?.balises_catalogue?.[`*:${balise.code}`];
            const source=definition?.source || (definition?.mode==='A_RENSEIGNER' ? 'MANUELLE' : 'AGIDA');
            const errors=balise.erreurs || (data.erreurs || []).filter(error=>error.startsWith(`${balise.code} :`) || error===`Balise inactive : ${balise.code}.` || error===`Balise connue sans provider : ${balise.code}.`);
            const invalid=balise.statut==='INCONNUE' || errors.length>0;
            ligne.classList.toggle('is-unconfigured',invalid);
            const label=balise.statut==='CONNUE' && definition ? (source==='FORMULAIRE' ? 'CONNUE FORMULAIRE' : 'CONNUE - AGIDA') : balise.statut.replaceAll('_', ' ');
            classement.append(badge(label, balise.statut === 'CONNUE' ? 'is-success' : balise.statut === 'INCONNUE' ? 'is-error' : 'is-warning'));
            if(invalid) {
                classement.append(badge('À configurer','is-error'));
                for(const error of errors) {const explanation=element('small',error);explanation.className='bo-balise-error';classement.append(explanation);}
            }
            if(definition) {
                if(!definition.id_template_id)classement.append(badge('Globale','is-success'));
                const type={TEXT:'Texte',TEXTAREA:'Texte multiligne',INTEGER:'Entier',DECIMAL:'Décimal',DATE:'Date',BOOLEAN:'Oui / Non',LIST:'Liste répétable',SELECT:'Liste simple',MULTISELECT:'Choix multiples'}[definition.type] || definition.type;
                classement.append(element('small',`${type}${definition.actif ? '' : ' · Inactive'}`));
                const configure=element('a','→ Configurer cette balise');configure.href=`#documents/balises/${definition.id}?template=${selection.id}`;configure.className='bo-balise-configurer';classement.append(configure);
            }
            ligne.append(element('td', balise.code), classement);
            const obligation=element('label','');obligation.className='bo-document-required';
            const required=document.createElement('input');required.type='checkbox';
            required.checked=balise.code==='document.numero' || !!selection.balise_required?.[balise.code];
            required.disabled=balise.code==='document.numero';
            required.setAttribute('aria-label',`Obligatoire dans ce template : ${balise.code}`);
            obligation.append(required,document.createTextNode('Obligatoire'));
            classement.append(obligation);
            required.addEventListener('change',async()=>{
                const template=selection, previous=!required.checked;
                required.disabled=true;
                const payload=new FormData();payload.set('code',balise.code);payload.set('required',String(required.checked));
                try {
                    const response=await fetch(`/back-office/documents/templates/${template.id}/obligation/`,{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':edition.querySelector('[name=csrfmiddlewaretoken]').value},body:payload});
                    if(!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
                    const result=await response.json();
                    if(!response.ok) throw new Error(result.erreur || 'Impossible d’enregistrer cette règle.');
                    template.balise_required={...template.balise_required,[balise.code]:result.required};
                    signaler('Règle enregistrée pour ce template.');
                } catch(error) {required.checked=previous;signaler(error.message,true);}
                finally {required.disabled=false;}
            });
            if(balise.statut==='INCONNUE' && !definition) {
                const configure=element('a','→ Configurer cette balise');
                configure.href=`#documents/balises/nouvelle?code=${encodeURIComponent(balise.code)}&template=${selection.id}`;
                configure.className='bo-balise-configurer';classement.append(configure);
            }
            body.append(ligne);
        }
        if(!sdt && data.analyse_complete) {
            const detected=new Set(data.balises.map(item=>item.code));
            const absent=Object.values(optionsEdition?.balises_catalogue || {}).filter(item=>String(item.id_template_id)===String(selection.id) && !detected.has(item.code));
            for(const definition of absent) {
                const row=element('tr','');row.className='bo-balise-absente';
                const details=element('td','');details.append(badge('Absente du Word','is-warning'),element('small',definition.libelle));
                const configure=element('a','→ Configurer cette balise');configure.href=`#documents/balises/${definition.id}?template=${selection.id}`;configure.className='bo-balise-configurer';details.append(configure);
                const remove=element('button','Supprimer la balise');remove.type='button';remove.className='bo-balise-delete';
                remove.addEventListener('click',async()=>{
                    if(!confirm(`Supprimer la définition de « ${definition.code} », absente du Word lors de la dernière analyse ?`))return;
                    const template=selection;remove.disabled=true;
                    const payload=new FormData();payload.set('template_absent',template.id);
                    try {
                        const response=await fetch(`/back-office/documents/balises/${definition.id}/supprimer/`,{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':edition.querySelector('[name=csrfmiddlewaretoken]').value},body:payload});
                        const result=await response.json();if(!response.ok)throw Error(result.erreur || 'Suppression impossible.');
                        for(const [key,item] of Object.entries(optionsEdition.balises_catalogue))if(item.id===definition.id)delete optionsEdition.balises_catalogue[key];
                        if(selection?.id===template.id)afficherRapport(selection.rapport);
                        signaler('Définition supprimée.');
                    }catch(error){signaler(error.message,true);remove.disabled=false;}
                });
                details.append(remove);row.append(element('td',definition.code),details);body.append(row);
            }
        }
        for(const row of body.children) {
            const details=row.lastElementChild;
            const badges=element('div',''),information=element('div',''),actions=element('div','');
            badges.className='bo-balise-card-badges';information.className='bo-balise-card-information';actions.className='bo-balise-card-actions';
            for(const item of [...details.children]) {
                if(item.classList.contains('bo-documents-badge'))badges.append(item);
                else if(item.matches('a,button,.bo-document-required'))actions.append(item);
                else information.append(item);
            }
            details.replaceChildren(badges,information,actions);
        }
        table.append(body);
        balisesTable.append(table);
    }
    function ouvrir(template, creation = false, updateUrl = true) {
        fermerEdition();
        creating = creation;
        editButton.hidden=creation;
        panel.querySelector('.bo-documents-controle').hidden=creation;
        selection = template;
        if(updateUrl) history.replaceState(null, '', `#documents/templates/${creation ? 'nouveau' : template.id}`);
        const download=panel.querySelector('[data-document-download]');
        download.hidden=!template.telechargement_url;
        if(template.telechargement_url) download.href=template.telechargement_url;
        else download.removeAttribute('href');
        toolbar.hidden = true;
        liste.hidden = true;
        fiche.hidden = false;
        panel.querySelector('[data-document-nom]').textContent = creation ? 'Nouveau template' : template.nom;
        panel.querySelector('[data-document-etat]').replaceChildren(badge(template.actif ? 'ACTIF' : 'INACTIF', template.actif ? 'is-success' : 'is-error'));
        panel.querySelector('[data-document-etat]').append(configurationBadge(template));
        const configuration=panel.querySelector('[data-document-configuration]');
        messageLocal(configuration, template.configuration_complete ? '' : 'Configuration du template incomplète.');
        panel.querySelector('.bo-documents-identite').classList.toggle('is-incomplete', !template.configuration_complete);
        const infos = panel.querySelector('[data-document-informations]');
        infos.replaceChildren();
        infos.append(element('dt','Nom'),element('dd',template.nom));
        infos.append(element('dt','Type de modèle'),element('dd',template.usage==='fiche_suivi' ? 'Contrôles de contenu Word' : 'Balises {{ }} — docxtpl'));
        for (const [label, valeur] of Object.entries({Nature: template.nature, 'Chemin sous Templates/': template.chemin_relatif, État: template.actif ? 'Actif' : 'Inactif', Démarches: template.demarches.join(', ') || 'Global — toutes les démarches', 'Destination du fichier généré': template.destination_relative || 'Non définie', 'Nom du fichier': template.nom_fichier || 'Non défini'})) {
            const key={Nature:'id_nature','Chemin sous Templates/':'chemin_relatif','Destination du fichier généré':'destination_relative','Nom du fichier':'nom_fichier'}[label];
            const invalid=key && (template.configuration_errors?.[key] || (key!=='id_nature' && (!valeur || valeur==='Non définie' || valeur==='Non défini')));
            const title=element('dt', label), value=element('dd', label==='Nature' && !valeur ? 'Non renseignée' : valeur);
            if((key==='destination_relative' || key==='nom_fichier') && template[key]) afficherPatron(value,template[key]);
            if(invalid) {title.classList.add('is-invalid');value.classList.add('is-invalid');}
            infos.append(title, value);
        }
        if(template.configuration_errors?.nom || !template.nom) panel.querySelector('[data-document-nom]').classList.add('is-invalid');
        else panel.querySelector('[data-document-nom]').classList.remove('is-invalid');
        afficherRapport(template.rapport);
        panel.querySelector('[data-document-nom]').focus({preventScroll:true});
    }
    function afficherListe() {
        fermerEdition();
        creating=false;
        selection=null;
        liste.hidden=false;fiche.hidden=true;toolbar.hidden=false;
        dessinerListe();
    }
    function restaurerDepuisUrl() {
        const route=window.location.hash.match(/^#documents\/templates(?:\/(nouveau|\d+))?$/);
        if(!route || panel.hidden) return;
        if(route[1]==='nouveau') {
            if(creating && !fiche.hidden && !edition.hidden) return;
            ouvrir({nom:'',code:'',chemin_relatif:'',destination_relative:'{dossier.emplacement}/Work',nom_fichier:'',nature:'',id_nature:null,
                actif:true,demarches:[],demarche_ids:[],configuration_complete:false,configuration_errors:{},rapport:null},true);
            ouvrirEdition();return;
        }
        if(route[1] && String(selection?.id)===route[1] && !fiche.hidden) return;
        const template=route[1] && templates.find(item=>String(item.id)===route[1]);
        if(template) {
            if(selection?.id===template.id && !fiche.hidden) return;
            ouvrir(template,false,false);
        }
        else {
            afficherListe();
            if(route[1]) {
                signaler('Ce template n’est plus disponible.',true);
            }
        }
    }
    async function charger() {
        if (panel.hidden || chargement) return;
        chargement = true;
        signaler('Analyse automatique de tous les templates…');
        editButton.disabled = true;
        panel.setAttribute('aria-busy', 'true');
        liste.replaceChildren();
        try {
            const response = await fetch(panel.dataset.documentsCatalogue, {credentials:'same-origin'});
            if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
            const data = await response.json();
            if (!response.ok) throw new Error(data.erreur || 'Chargement impossible.');
            templates = data.templates;
            const optionsResponse = await fetch(panel.dataset.documentsOptions, {credentials:'same-origin'});
            if (!optionsResponse.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
            const choices = await optionsResponse.json();
            if (!optionsResponse.ok) throw new Error(choices.erreur || 'Impossible de charger les démarches.');
            optionsEdition = choices;
            const selectedDemarche = filtreDemarche.value;
            const all = element('option', '---');all.value='';
            filtreDemarche.replaceChildren(all, ...choices.demarches.map(d => {
                const option = element('option', d.nom);option.value=d.id;return option;
            }));
            filtreDemarche.value = selectedDemarche;
            dessinerListe();
            signaler('');
            restaurerDepuisUrl();
        } catch (error) { signaler(error.message, true); }
        finally { chargement = false; editButton.disabled=false; panel.removeAttribute('aria-busy'); }
        actualiserEnArrierePlan();
    }
    let analyseEnCours=false;
    async function actualiserEnArrierePlan() {
        if(analyseEnCours) return;
        analyseEnCours=true;
        const previous=new Map(templates.map(template=>[template.id,template]));
        try {
            const response=await fetch(panel.dataset.documentsVerification, {method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':edition.querySelector('[name=csrfmiddlewaretoken]').value}});
            if(!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expir?e. Rechargez la page.');
            const data=await response.json();
            if(!response.ok) throw new Error(data.erreur || 'Analyse impossible.');
            // Preserve templates saved or deleted while the background request was running.
            templates=templates.map(template=>template===previous.get(template.id)
                ? data.templates.find(item=>item.id===template.id) || template : template);
            templates.push(...data.templates.filter(template=>!previous.has(template.id) && !templates.some(item=>item.id===template.id)));
            dessinerListe();
            if(!panel.hidden && selection && edition.hidden) {
                const updated=templates.find(template=>template.id===selection.id);
                if(updated) {selection=updated;afficherRapport(updated.rapport);}
            }
        } catch(error) { if(!panel.hidden) signaler(error.message,true); }
        finally { analyseEnCours=false; }
    }
    panel.querySelector('[data-document-retour]').addEventListener('click', () => {
        if(creating && !edition.hidden && !window.confirm('Voulez-vous abandonner la création de ce template ?')) return;
        history.replaceState(null,'','#documents/templates');
        afficherListe();
        signaler('');
        recherche.focus({preventScroll:true});
    });
    window.addEventListener('hashchange',()=>{if(!chargement || templates.length) restaurerDepuisUrl();});
    recherche.addEventListener('input', dessinerListe);
    filtre.addEventListener('change', dessinerListe);
    filtreDemarche.addEventListener('change', dessinerListe);
    filtreStatut.addEventListener('change', dessinerListe);
    filtreType.addEventListener('change', dessinerListe);
    panel.querySelector('[data-document-new]').addEventListener('click',()=>{location.hash='documents/templates/nouveau';});
    async function ouvrirEdition() {
        if (!edition.hidden) { fermerEdition(); return; }
        editButton.disabled = true;
        try {
            effacerErreursChamps();
            if (!optionsEdition) {
                const response = await fetch(panel.dataset.documentsOptions, {credentials:'same-origin'});
                if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
                const data = await response.json();
                if (!response.ok) throw new Error(data.erreur || 'Impossible de charger les choix.');
                optionsEdition = data;
            }
            const nasInfo=panel.querySelector('[data-document-nas-info]');
            const nasHint=`Depuis la racine NAS (${optionsEdition.nas_root || 'non configurée'})`;
            nasInfo.dataset.tooltip=nasHint;nasInfo.setAttribute('aria-label',nasHint);
            for (const nom of ['nom', 'chemin_relatif', 'destination_relative', 'nom_fichier']) edition.elements[nom].value = selection[nom] || '';
            tokenFields.forEach(field=>field.load(selection[field.name]));
            tokenFields.forEach(field=>field.refreshTitles());
            edition.elements.actif.checked = selection.actif;
            edition.elements.usage.value=selection.usage || 'classique';
            edition.elements.sources_suivi.value=JSON.stringify(selection.sources_suivi || {});
            const emptyNature=element('option', '---');emptyNature.value='';
            edition.elements.id_nature.replaceChildren(emptyNature,...optionsEdition.natures.map(n => {
                const option = element('option', n.nom);option.value = n.id;return option;
            }));
            edition.elements.id_nature.value = selection.id_nature ?? '';
            const demarches = panel.querySelector('[data-document-demarches]');
            demarches.replaceChildren(...optionsEdition.demarches.map(d => {
                const label = element('label', '');label.className='bo-documents-checkbox';
                const input=document.createElement('input');input.type='checkbox';input.name='demarches';input.value=d.id;
                input.checked=(selection.demarche_ids || []).includes(d.id);
                label.append(input, element('span',d.nom));return label;
            }));
            messageLocal(panel.querySelector('[data-document-edition-status]'), '');
            edition.hidden = false;
            panel.querySelector('[data-document-delete]').hidden=creating;
            panel.querySelector('[data-document-informations]').hidden = true;
            panel.querySelector('[data-document-configuration]').hidden = true;
            editButton.setAttribute('aria-expanded','true');
            panel.querySelector('[data-document-retour]').disabled = !creating;
            edition.elements.nom.focus();
        } catch(error) { signaler(error.message, true); }
        finally { editButton.disabled = false; }
    }
    editButton.addEventListener('click',ouvrirEdition);
    const deleteButton=panel.querySelector('[data-document-delete]');
    deleteButton.addEventListener('click',async()=>{
        if(creating || !selection?.id || deleteButton.disabled) return;
        const id=selection.id,route=location.hash,url=`/back-office/documents/templates/${id}/supprimer/`;
        const status=panel.querySelector('[data-document-edition-status]');
        const buttons=[...edition.querySelectorAll('button')];buttons.forEach(button=>{button.disabled=true;});
        try {
            const read=await fetch(url,{credentials:'same-origin',cache:'no-store'});
            if(!read.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée. Rechargez la page.');
            const impact=await read.json();if(!read.ok) throw new Error(impact.erreur || 'Impossible de préparer la suppression.');
            if(location.hash!==route || selection?.id!==id) return;
            const lines=impact.balises.map(b=>`• ${b.code}${b.libelle && b.libelle!==b.code ? ` — ${b.libelle}` : ''} (${b.type})`);
            const text=`Supprimer le template « ${impact.nom} » ?\n\n`+
                (lines.length ? `Les balises propres à ce template seront également supprimées :\n${lines.join('\n')}` : 'Aucune balise propre à ce template ne sera supprimée.')+
                '\n\nLes balises AGIDA partagées et les fichiers Word sont conservés.';
            if(!window.confirm(text)) return;
            const body=new FormData();body.set('confirmation',impact.confirmation);
            body.set('csrfmiddlewaretoken',edition.querySelector('[name=csrfmiddlewaretoken]').value);
            const response=await fetch(url,{method:'POST',credentials:'same-origin',body});
            const result=await response.json();
            if(!response.ok && result.references?.length) {
                messageLocal(status,result.erreur,true);
                const list=document.createElement('ul');
                list.className='bo-template-blockers';
                for(const item of result.references) {
                    const row=document.createElement('li');
                    const heading=document.createElement('strong');heading.textContent=item.numero || item.type;
                    const meta=document.createElement('span');meta.className='bo-template-blocker-meta';
                    meta.textContent=`${item.type}${item.date ? ` · ${item.date}` : ''}`;
                    const identifier=document.createElement('code');identifier.textContent=`ID : ${item.id}`;
                    row.append(heading,meta,identifier);
                    if(item.url) {
                        const link=document.createElement('a');link.href=item.url;link.textContent=`Dossier ${item.dossier}`;
                        row.append(link);
                    }
                    if(item.suppression_url) {
                        const remove=document.createElement('button');remove.type='button';remove.textContent='Supprimer cette réservation';
                        const feedback=document.createElement('span');feedback.setAttribute('role','status');
                        remove.addEventListener('click',async()=>{
                            if(!window.confirm(`Supprimer la réservation ${item.numero} du dossier ${item.dossier} ?\n\nAucun fichier du NAS ne sera supprimé. Le compteur de numérotation ne sera pas remis en arrière.`))return;
                            remove.disabled=true;feedback.textContent='Suppression en cours…';
                            try {
                                const data=new FormData();data.set('confirmation',item.confirmation);
                                data.set('csrfmiddlewaretoken',edition.querySelector('[name=csrfmiddlewaretoken]').value);
                                const response=await fetch(item.suppression_url,{method:'POST',credentials:'same-origin',body:data});
                                const result=await response.json();
                                if(!response.ok)throw Error(result.erreur || 'Suppression impossible.');
                                row.remove();
                                if(!list.children.length)messageLocal(status,'Les réservations affichées ont été supprimées. Relancez la suppression du template pour vérifier les éventuels liens restants.');
                            } catch(error) {feedback.textContent=error.message;remove.disabled=false;}
                        });
                        row.append(remove,feedback);
                    } else if(item.utilisee) {
                        const notice=document.createElement('span');notice.textContent='Encore liée à une génération : supprimez d’abord cette entrée de l’historique.';row.append(notice);
                    }
                    list.append(row);
                }
                status.append(list);
                if(result.total_references>result.references.length)status.append(document.createTextNode(`${result.references.length} éléments affichés sur ${result.total_references}.`));
                return;
            }
            if(!response.ok) throw new Error(result.erreur || 'Suppression impossible.');
            templates=templates.filter(template=>template.id!==id);
            optionsEdition=null;
            if(location.hash===route && selection?.id===id) {
                history.replaceState(null,'','#documents/templates');afficherListe();signaler('Template supprimé.');
            }
        } catch(error) {messageLocal(status,error.message,true);}
        finally {buttons.forEach(button=>{button.disabled=false;});}
    });
    panel.querySelector('[data-document-annuler]').addEventListener('click',()=>{
        if(creating) {history.replaceState(null,'','#documents/templates');afficherListe();}
        else fermerEdition();
    });
    edition.addEventListener('submit', async event => {
        event.preventDefault();
        const statutEdition=panel.querySelector('[data-document-edition-status]');
        effacerErreursChamps();
        messageLocal(statutEdition,'');
        tokenFields.forEach(field=>field.sync());
        for(const field of tokenFields) {
            const value=field.input.value;
            const tokens=[...value.matchAll(/\{([^{}]+)\}/g)].map(match=>match[1]);
            const literal=value.replace(/\{([^{}]+)\}/g,(token,code)=>Object.hasOwn(variables,code) ? 'value' : token);
            const invalid = !value.trim() || value.toLowerCase()==='.docx' || new Set(tokens).size!==tokens.length
                || /[{}<>:"\\|?*\x00-\x1f]/.test(literal)
                || (field.name==='destination_relative' && (value.startsWith('/') || value.replace(/\/$/,'').split('/').some(part=>!part || part==='.' || part==='..')))
                || (field.name==='nom_fichier' && (literal.includes('/') || tokens.includes('dossier.emplacement')));
            if(invalid) {
                erreurChamp(field.name,field.name==='destination_relative' ? 'Renseignez une destination relative valide, sans / initial ni remontée de dossier.' : 'Renseignez un nom de fichier valide, sans séparateur de dossier ni variable répétée.');
                field.editor.focus();return;
            }
        }
        const boutons=edition.querySelectorAll('button');
        const requestedRoute=location.hash;
        boutons.forEach(b => { b.disabled=true; });editButton.disabled=true;
        messageLocal(statutEdition, 'Enregistrement…');
        try {
            const response=await fetch(creating ? panel.dataset.documentsCreate : selection.edition_url, {method:'POST', credentials:'same-origin', body:new FormData(edition)});
            if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('Session expirée ou requête refusée. Rechargez la page.');
            const data=await response.json();
            if (!response.ok) {
                let first=null;const globalErrors=[];
                for(const [nom,erreurs] of Object.entries(data.fields || {})) {
                    const texte=erreurs.map(e=>e.message).join(' '),target=erreurChamp(nom,texte);
                    if(target) first ||= target;else globalErrors.push(texte);
                }
                if(first) {messageLocal(statutEdition,globalErrors.join(' '),!!globalErrors.length);first.focus();return;}
                throw new Error(globalErrors.join(' ') || data.erreur || 'Enregistrement impossible.');
            }
            if(creating) templates.push(data.template);
            else templates=templates.map(t=>t.id===data.template.id ? data.template : t);
            if(!panel.hidden && location.hash===requestedRoute) {
                ouvrir(data.template);
                signaler('Informations enregistrées et modèle analysé.');
            }
        } catch(error) { messageLocal(statutEdition,error.message,true); }
        finally { boutons.forEach(b=>{b.disabled=false;});tokenFields.forEach(field=>field.sync());editButton.disabled=false; }
    });
    let visible = !panel.hidden;
    new MutationObserver(() => {
        const maintenantVisible = !panel.hidden;
        if (maintenantVisible && !visible) charger();
        visible = maintenantVisible;
    }).observe(panel, {attributes: true, attributeFilter: ['hidden']});
    charger();
});
