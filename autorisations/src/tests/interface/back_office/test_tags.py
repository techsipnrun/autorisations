from pathlib import Path
import subprocess
import tempfile
from unittest import skipUnless

from django.template.loader import render_to_string
from django.test import SimpleTestCase

CHROME = Path('C:/Program Files/Google/Chrome/Application/chrome.exe')


@skipUnless(CHROME.exists(), 'Chrome absent')
class TagsInterfaceTests(SimpleTestCase):
    def test_catalogue_creation_and_shared_tag_edit(self):
        src=Path(__file__).resolve().parents[3]
        body=render_to_string('backoffice/back_office_tags.html', {'csrf_token':'token'})
        javascript=(src/'backoffice/static/backoffice/js/back_office_tags.js').read_text(encoding='utf-8')
        css=(src/'backoffice/static/backoffice/css/back_office_documents.css').read_text(encoding='utf-8')
        mock=r'''
        history.replaceState(null,'','#documents/tags/nouveau?code=dossier.numero');
        let saved=false, deleted=false, createdTag=null;
        window.confirm=message=>{if(message.includes('devront') || !message.includes('Aucun')) throw Error('Confirmation incoherente');return true;};
        window.fetch=async(url,options={})=>{
            if(url.includes('traitement=secteurs_intersectes')) return new Response(JSON.stringify({champs:[{id:40,nom:'Carte projet',type:'carte'},{id:41,nom:'Autre carte',type:'carte'}]}),{headers:{'Content-Type':'application/json'}});
            if(url.includes('traitement=localisation')) return new Response(JSON.stringify({champs:[{id:30,nom:'Adresse projet',type:'address'},{id:31,nom:'Commune projet',type:'communes'}]}),{headers:{'Content-Type':'application/json'}});
            if(url.includes('/champs/14/')) return new Response(JSON.stringify({champs:[{id:20,nom:'Date manifestation',type:'date'}]}),{headers:{'Content-Type':'application/json'}});
            if(url.includes('/champs/9/')) return new Response(JSON.stringify({champs:[
                {id:10,nom:'Debut du projet',type:'datetime'},{id:11,nom:'Fin du projet',type:'date'}]}),{headers:{'Content-Type':'application/json'}});
            if(options.method==='POST') {
                if(url.includes('/creer/')) {
                    const mappings=JSON.parse(options.body.get('correspondances'));
                    if(mappings.length!==2 || !mappings.some(m=>m.demarche_id===14 && JSON.stringify(m.debut_id)==="[20]" && m.fin_id.length===0)) throw Error('Seconde demarche absente');
                    if(options.body.get('source')!=='FORMULAIRE' || mappings[0].demarche_id!==9 || JSON.stringify(mappings[0].debut_id)!=="[10,11]" || JSON.stringify(mappings[0].fin_id)!=="[11]") throw Error('Correspondances incorrectes');
                    createdTag={id:3,code:options.body.get('code'),libelle:options.body.get('libelle'),source:'FORMULAIRE',traitement:'date_periode',correspondances:mappings,source_propriete:null,source_libelle:'Date ou periode',templates:[]};
                    return new Response(JSON.stringify({id:3}),{headers:{'Content-Type':'application/json'}});
                }
                if(url.includes('/2/supprimer/')) {
                    if(options.body.get('csrfmiddlewaretoken')!=='token') throw Error('CSRF absent');
                    deleted=true;return new Response(JSON.stringify({ok:true}),{headers:{'Content-Type':'application/json'}});
                }
                if(!url.includes('/1/enregistrer/') || options.body.get('source_propriete')!=='dossier.numero') throw Error('Mauvaise requete');
                saved=true;return new Response(JSON.stringify({id:1}),{headers:{'Content-Type':'application/json'}});
            }
            return new Response(JSON.stringify({tags:[{id:1,code:'dossier.numero',libelle:'Numero',source_propriete:'dossier.numero',source_libelle:'Numero du dossier',templates:[{id:15,nom:'Modele'}]},
                ...(!deleted ? [{id:2,code:'test.louis',libelle:'Test',source_propriete:'dossier.nom',source_libelle:'Nom',templates:[]}] : []),...(createdTag ? [createdTag] : [])],
                demarches:[{id:9,nom:'Travaux'},{id:14,nom:'Manifestations'}],description_dates:'Date ou periode : JJ/MM/AAAA',description_localisation:'Localisation sans transformation',description_secteurs:'Intersection de la carte',
                informations_agida:[{code:'dossier.numero',nom:'Numero du dossier',categorie:'Dossier',description:'Source test'}]}),{headers:{'Content-Type':'application/json'}});
        };
        '''
        scenario=r'''
        document.addEventListener('DOMContentLoaded',async()=>{
            const result=document.createElement('pre');result.id='result';document.body.append(result);
            const wait=async f=>{for(let i=0;i<80;i++){if(f())return;await new Promise(r=>setTimeout(r,20));}throw Error('Attente expiree');};
            try {
                const panel=document.querySelector('[data-panel]');panel.hidden=false;
                const form=document.querySelector('[data-tag-form]');
                await wait(()=>!form.hidden && form.elements.code.readOnly);
                if(document.querySelector('[data-tag-back]').getBoundingClientRect().width>=form.getBoundingClientRect().width) throw Error('Retour trop large');
                if(form.elements.source_propriete.value!=='dossier.numero') throw Error('Source absente');
                if(!form.elements.source_propriete.querySelector('optgroup[label="Dossier"]')) throw Error('Categorie absente');
                if(document.querySelector('[data-tag-description]').textContent!=='Source test') throw Error('Description absente');
                if(!document.querySelector('[data-tag-impact] a[href="#documents/templates/15"]')) throw Error('Impact absent');
                form.querySelector('[type=submit]').click();await wait(()=>saved && location.hash==='#documents/tags/1');
                location.hash='documents/tags/nouveau';await wait(()=>!form.elements.code.readOnly);
                if(!form.querySelector('[type=submit]').disabled) throw Error('Champs obligatoires ignores');
                if(!form.elements.source_propriete.querySelector('option[value="dossier.numero"]').disabled) throw Error('Source utilisee selectable');
                location.hash='documents/tags/2';await wait(()=>form.elements.code.value==='test.louis');
                document.querySelector('[data-tag-delete]').click();await wait(()=>deleted && location.hash==='#documents/tags');
                location.hash='documents/tags/nouveau';await wait(()=>!form.hidden && !form.elements.code.readOnly);
                form.elements.code.value='form.dates_du_projet';form.elements.libelle.value='Dates du projet';
                form.elements.source.value='FORMULAIRE';form.elements.source.dispatchEvent(new Event('change',{bubbles:true}));
                const mapping=document.querySelector('[data-tag-date-mappings]');
                if(!document.querySelector('[data-tag-description]').hidden) throw Error('Description visible avant selection');
                if(form.elements.traitement.disabled || !document.querySelector('[data-tag-form-dates]').hidden) throw Error('Choix information absent');
                form.elements.traitement.value='date_periode';form.elements.traitement.dispatchEvent(new Event('change',{bubbles:true}));
                if(mapping.querySelector('select').value!=='all') throw Error('Toutes les demarches non selectionnees');
                const start=mapping.querySelector('[aria-label="Date de début ou date unique"]'),end=mapping.querySelector('[aria-label="Date de fin facultative"]');
                await wait(()=>start.querySelector('option[value="10"]'));
                if(document.querySelector('[data-tag-description]').hidden) throw Error('Description selectionnee absente');
                if(document.querySelector('input[placeholder="Rechercher un champ de date"]')) throw Error('Recherche restante');
                if(!end.querySelector('option[value="11"]').disabled || !end.querySelector('option[value="11"]').title) throw Error('Fin sans debut selectable');
                if(mapping.querySelectorAll('.bo-tag-multiselect').length!==3) throw Error('Menus compacts absents');
                if(!start.multiple || !end.multiple) throw Error('Choix multiples absents');
                if(!start.querySelector('optgroup[label="Travaux"]')) throw Error('Regroupement demarche absent');
                const startMenu=start.previousElementSibling.querySelector('.bo-tag-multiselect');
                startMenu.querySelector('button').click();
                startMenu.querySelector('input[data-value="10"]').click();
                if(startMenu.querySelector('.bo-balise-field-options').hidden) throw Error('Menu ferme apres selection');
                startMenu.querySelector('input[data-value="20"]').click();
                if(startMenu.querySelector('.bo-balise-field-options').hidden || start.selectedOptions.length!==2) throw Error('Selections successives impossibles');
                startMenu.querySelector('input[data-value="20"]').click();

                if(end.querySelector('option[value="11"]').disabled || !end.querySelector('option[value="20"]').disabled) throw Error('Activation des dates de fin incorrecte');
                end.value='11';end.dispatchEvent(new Event('change',{bubbles:true}));
                if(form.querySelector('[type=submit]').disabled) throw Error('Formulaire dates non valide');
                start.querySelector('option[value="11"]').selected=true;start.dispatchEvent(new Event('change',{bubbles:true}));
                if(form.querySelector('[type=submit]').disabled) throw Error('Plusieurs debuts pour la meme demarche refuses');
                start.querySelector('option[value="20"]').selected=true;start.dispatchEvent(new Event('change',{bubbles:true}));
                end.value='11';end.dispatchEvent(new Event('change',{bubbles:true}));
                if(form.querySelector('[type=submit]').disabled) throw Error('Selection multi demarches refusee');
                form.querySelector('[type=submit]').click();await wait(()=>createdTag && location.hash==='#documents/tags/3');
                await wait(()=>form.elements.traitement.value==='date_periode');
                form.elements.traitement.value='localisation';form.elements.traitement.dispatchEvent(new Event('change',{bubbles:true}));
                await wait(()=>mapping.querySelector('[aria-label="Champ de localisation"] option[value="30"]'));
                const locationSelect=mapping.querySelector('[aria-label="Champ de localisation"]');
                const locationMenu=locationSelect.previousElementSibling.querySelector('.bo-tag-multiselect');
                locationMenu.querySelector('button').click();locationMenu.querySelector('input[data-value="30"]').click();
                locationMenu.querySelector('input[data-value="31"]').click();
                if(locationSelect.selectedOptions.length!==1 || locationSelect.value!=='31') throw Error('Plusieurs localisations pour une demarche');
                if(!mapping.querySelector('[aria-label="Date de fin facultative"]').disabled) throw Error('Date de fin active pour localisation');
                if(document.querySelector('[data-tag-description]').textContent!=='Localisation sans transformation') throw Error('Aide localisation absente');
                form.elements.traitement.value='secteurs_intersectes';form.elements.traitement.dispatchEvent(new Event('change',{bubbles:true}));
                await wait(()=>mapping.querySelector('[aria-label="Champ Carte"] option[value="40"]'));
                if(mapping.querySelector('[aria-label="Champ Carte"]').options.length!==4) throw Error('Champs Carte absents');
                const maps=mapping.querySelector('[aria-label="Champ Carte"]');
                const mapsMenu=maps.previousElementSibling.querySelector('.bo-tag-multiselect');
                mapsMenu.querySelector('button').click();mapsMenu.querySelector('input[data-value="40"]').click();
                mapsMenu.querySelector('input[data-value="41"]').click();
                if(maps.selectedOptions.length!==2) throw Error('Plusieurs cartes meme demarche impossibles');
                if(document.querySelector('[data-tag-description]').textContent!=='Intersection de la carte') throw Error('Aide secteurs absente');
                result.textContent='TAGS_OK';
            } catch(error) {result.textContent=error.stack;}
        });
        '''
        with tempfile.TemporaryDirectory() as directory:
            page=Path(directory)/'tags.html'
            page.write_text(f'<!doctype html><meta charset="utf-8"><style>{css}</style>{body}<script>{mock}</script><script>{javascript}</script><script>{scenario}</script>',encoding='utf-8')
            process=subprocess.run([str(CHROME),'--headless=new','--disable-gpu','--no-first-run',
                '--disable-background-networking',f'--user-data-dir={directory}/profile',
                '--virtual-time-budget=5000','--dump-dom',page.as_uri()],capture_output=True,
                timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
            dom=process.stdout.decode('utf-8',errors='replace')
            self.assertIn('<pre id="result">TAGS_OK</pre>',dom,dom[-2500:])
