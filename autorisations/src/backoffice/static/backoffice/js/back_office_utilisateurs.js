document.addEventListener('DOMContentLoaded',()=>{
    const panel=document.querySelector('[data-panel="utilisateurs"]');if(!panel)return;
    const q=s=>panel.querySelector(s),list=q('[data-users-list]'),form=q('[data-user-form]');
    const file=form.elements.signature,image=q('[data-user-image]'),status=q('[data-users-status]');
    let rows=[],selected=null,loaded=false,busy=false,localUrl=null;
    const message=(text,error=false)=>{status.textContent=text;status.classList.toggle('is-error',error);};
    const node=(tag,text)=>{const el=document.createElement(tag);el.textContent=text;return el;};
    async function json(url,options={}){
        const response=await fetch(url,{credentials:'same-origin',cache:'no-store',...options,signal:AbortSignal.timeout(30000)});
        if(!response.headers.get('content-type')?.includes('application/json'))throw Error('Session expirée ou accès indisponible. Rechargez la page.');
        const data=await response.json();if(!response.ok)throw Error(data.erreur || 'Opération impossible.');return data;
    }
    function renderList(){
        const search=q('#bo-users-search').value.toLocaleLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'');
        const filter=q('#bo-users-filter').value;
        const visible=rows.filter(row=>`${row.nom} ${row.email}`.toLocaleLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').includes(search)
            && (!filter || row.signature===(filter==='oui')));
        q('[data-users-count]').textContent=`${visible.length} utilisateur${visible.length>1?'s':''}`;list.replaceChildren();
        for(const row of visible){
            const button=node('button','');button.type='button';button.className='bo-users-person';
            button.classList.toggle('is-selected',row.id===selected?.id);button.setAttribute('aria-pressed',String(row.id===selected?.id));
            const text=node('span','');text.append(node('strong',row.nom),node('small',row.email));
            const dot=node('span','');dot.className='bo-users-dot'+(row.signature?' has-signature':'');dot.title=row.signature?'Signature enregistrée':'Sans signature';
            button.append(text,dot);button.disabled=busy;button.addEventListener('click',()=>{
                if(busy)return;
                if(file.files.length && !confirm('Abandonner la signature sélectionnée non enregistrée ?'))return;
                selected=row;message('');renderDetail();renderList();
            });list.append(button);
        }
        if(!visible.length)list.append(node('p','Aucun utilisateur ne correspond à la recherche.'));
    }
    function renderDetail(){
        if(localUrl){URL.revokeObjectURL(localUrl);localUrl=null;}
        form.reset();q('[data-user-actions]').hidden=true;q('[data-user-filename]').hidden=true;
        q('[data-users-empty]').hidden=Boolean(selected);q('[data-users-editor]').hidden=!selected;if(!selected)return;
        q('[data-user-name]').textContent=selected.nom;q('[data-user-email]').textContent=selected.email;
        q('[data-user-badge]').textContent=selected.signature?'Signature enregistrée':'Sans signature';
        image.hidden=!selected.signature;q('[data-user-no-image]').hidden=selected.signature;
        q('[data-user-no-image]').textContent='Aucune signature enregistrée';
        if(selected.signature)image.src=selected.image_url;else image.removeAttribute('src');
        q('[data-user-choose]').textContent=selected.signature?'Choisir une autre image':'Ajouter une signature';
        q('[data-user-delete]').hidden=!selected.signature;
        q('[data-user-date]').textContent=selected.date?`Mise à jour le ${new Date(selected.date).toLocaleString('fr-FR')}`:'';
    }
    async function load(){
        if(!['#utilisateurs','#utilisateurs/signatures'].includes(location.hash) || loaded || busy)return;
        busy=true;message('Chargement des utilisateurs…');
        try{rows=(await json(panel.dataset.url)).utilisateurs;loaded=true;message('');}
        catch(error){message(error.message,true);}
        finally{busy=false;renderList();}
    }
    async function save(action){
        if(busy || !selected)return;
        busy=true;const id=selected.id;
        panel.querySelectorAll('button,input,select').forEach(el=>el.disabled=true);
        message(action==='supprimer'?'Suppression…':'Enregistrement…');
        try{
            const data=new FormData();data.set('action',action);data.set('csrfmiddlewaretoken',form.elements.csrfmiddlewaretoken.value);
            if(action==='enregistrer')data.set('signature',file.files[0]);
            await json(selected.edition_url,{method:'POST',body:data});
            rows=(await json(panel.dataset.url)).utilisateurs;selected=rows.find(row=>row.id===id)||null;renderDetail();
            message(action==='supprimer'?'Signature supprimée.':'Signature enregistrée.');
        }catch(error){message(error.message,true);}
        finally{busy=false;panel.querySelectorAll('button,input,select').forEach(el=>el.disabled=false);renderList();}
    }
    q('#bo-users-search').addEventListener('input',renderList);q('#bo-users-filter').addEventListener('change',renderList);
    q('[data-user-choose]').addEventListener('click',()=>file.click());
    file.addEventListener('change',()=>{
        if(!file.files.length){renderDetail();return;}
        if(localUrl)URL.revokeObjectURL(localUrl);localUrl=URL.createObjectURL(file.files[0]);image.src=localUrl;image.hidden=false;
        q('[data-user-no-image]').hidden=true;q('[data-user-badge]').textContent='Nouvelle signature · non enregistrée';
        const name=q('[data-user-filename]');name.textContent=file.files[0].name;name.hidden=false;q('[data-user-actions]').hidden=false;
    });
    image.addEventListener('error',()=>{image.hidden=true;q('[data-user-no-image]').hidden=false;q('[data-user-no-image]').textContent='Aperçu indisponible';});
    q('[data-user-cancel]').addEventListener('click',renderDetail);
    form.addEventListener('submit',event=>{event.preventDefault();if(file.files.length)save('enregistrer');});
    q('[data-user-delete]').addEventListener('click',()=>{
        if(selected && confirm(`Supprimer la signature de ${selected.nom} ? Les documents déjà signés seront conservés.`))save('supprimer');
    });
    window.addEventListener('beforeunload',event=>{if(file.files.length || busy){event.preventDefault();event.returnValue='';}});
    window.addEventListener('hashchange',load);load();
});
