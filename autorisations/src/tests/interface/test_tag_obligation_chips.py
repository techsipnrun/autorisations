from pathlib import Path
import re
import subprocess
import tempfile
from unittest import skipUnless

from django.template.loader import render_to_string
from django.test import SimpleTestCase

CHROME=Path('C:/Program Files/Google/Chrome/Application/chrome.exe')


@skipUnless(CHROME.exists(),'Chrome absent')
class TagObligationChipsTests(SimpleTestCase):
    def test_toggle_on_card_does_not_navigate_and_restores_null(self):
        root=Path(__file__).resolve().parents[2]
        panel=render_to_string('backoffice/back_office_tags.html',{'csrf_token':'test'})
        script=(root/'backoffice/static/backoffice/js/back_office_tags.js').read_text(encoding='utf-8')
        css=(root/'backoffice/static/backoffice/css/back_office_documents.css').read_text(encoding='utf-8')
        html='<!doctype html><meta charset="utf-8"><style>'+css+'</style>'+panel+'''<pre id="result"></pre><script>
        location.hash='documents/tags';document.querySelector('[data-panel="tags"]').hidden=false;
        let obligatory=null,updates=[];
        window.fetch=async(url,options)=>{
            if(url.endsWith('/obligation/')){
                updates.push(options.body.get('obligatoire'));obligatory=updates.at(-1)==='on'?true:null;
                return Response.json({obligatoire:obligatory});
            }
            return Response.json({tags:[{id:8,code:'dossier.date_reception',libelle:'Date de réception',source:'AGIDA',source_propriete:'date.reception_dossier',source_libelle:'Réception',templates:[{id:16,nom:'Fiche'}],obligatoire:obligatory}],informations_agida:[],demarches:[]});
        };</script><script>'''+script+'''</script><script>
        document.addEventListener('DOMContentLoaded',async()=>{
            const wait=async predicate=>{for(let i=0;i<200;i++){if(predicate())return;await new Promise(r=>setTimeout(r,20));}throw Error('Timeout');};
            try{
                await wait(()=>document.querySelector('.bo-tag-required-chip'));
                const chip=document.querySelector('.bo-tag-required-chip'),card=chip.closest('.bo-documents-card');
                if(chip.textContent!=='Facultatif' || chip.getAttribute('aria-pressed')!=='false')throw Error('Missing optional chip');
                if(!chip.previousElementSibling.querySelector('code') || chip.nextElementSibling.textContent!=='Connu AGIDA' || !chip.nextElementSibling.nextElementSibling.textContent.includes('1 modèle'))throw Error('Missing source or chip order');
                chip.click();await wait(()=>chip.textContent==='Obligatoire' && !chip.disabled);
                if(location.hash!=='#documents/tags' || !chip.classList.contains('is-required'))throw Error('Toggle navigates or lacks state');
                chip.click();await wait(()=>chip.textContent==='Facultatif' && !chip.disabled);
                if(obligatory!==null || updates.join(',')!=='on,')throw Error('Unchecking does not restore null');
                if(!card.querySelector('a').href.endsWith('#documents/tags/8'))throw Error('Edit link lost');
                document.querySelector('#result').textContent='CHIPS_OK';
            }catch(error){document.querySelector('#result').textContent=error.stack;}
        });</script>'''
        with tempfile.TemporaryDirectory() as temporary:
            page=Path(temporary)/'chips.html';page.write_text(html,encoding='utf-8')
            response=subprocess.run([str(CHROME),'--headless=new','--disable-gpu','--no-first-run',
                '--disable-background-networking',f'--user-data-dir={temporary}/profile','--window-size=1366,1000',
                '--virtual-time-budget=10000','--dump-dom',page.as_uri()],capture_output=True,timeout=45,
                creationflags=subprocess.CREATE_NO_WINDOW)
            dom=response.stdout.decode('utf-8',errors='replace')
            self.assertEqual(re.findall(r'<pre id="result">(.*?)</pre>',dom,re.S),['CHIPS_OK'],dom[-1500:])
