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
        mock=r'''
        history.replaceState(null,'','#documents/tags/nouveau?code=dossier.numero');
        let saved=false, deleted=false;
        window.confirm=message=>{if(message.includes('devront') || !message.includes('Aucun')) throw Error('Confirmation incoherente');return true;};
        window.fetch=async(url,options={})=>{
            if(options.method==='POST') {
                if(url.includes('/2/supprimer/')) {
                    if(options.body.get('csrfmiddlewaretoken')!=='token') throw Error('CSRF absent');
                    deleted=true;return new Response(JSON.stringify({ok:true}),{headers:{'Content-Type':'application/json'}});
                }
                if(!url.includes('/1/enregistrer/') || options.body.get('source_propriete')!=='dossier.numero') throw Error('Mauvaise requete');
                saved=true;return new Response(JSON.stringify({id:1}),{headers:{'Content-Type':'application/json'}});
            }
            return new Response(JSON.stringify({tags:[{id:1,code:'dossier.numero',libelle:'Numero',source_propriete:'dossier.numero',source_libelle:'Numero du dossier',templates:[{id:15,nom:'Modele'}]},
                ...(!deleted ? [{id:2,code:'test.louis',libelle:'Test',source_propriete:'dossier.nom',source_libelle:'Nom',templates:[]}] : [])],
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
                result.textContent='TAGS_OK';
            } catch(error) {result.textContent=error.stack;}
        });
        '''
        with tempfile.TemporaryDirectory() as directory:
            page=Path(directory)/'tags.html'
            page.write_text(f'<!doctype html><meta charset="utf-8">{body}<script>{mock}</script><script>{javascript}</script><script>{scenario}</script>',encoding='utf-8')
            process=subprocess.run([str(CHROME),'--headless=new','--disable-gpu','--no-first-run',
                '--disable-background-networking',f'--user-data-dir={directory}/profile',
                '--virtual-time-budget=5000','--dump-dom',page.as_uri()],capture_output=True,
                timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
            dom=process.stdout.decode('utf-8',errors='replace')
            self.assertIn('<pre id="result">TAGS_OK</pre>',dom,dom[-2500:])
