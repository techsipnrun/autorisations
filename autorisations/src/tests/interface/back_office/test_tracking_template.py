from pathlib import Path
import subprocess
import tempfile
from unittest import skipUnless

from django.template.loader import render_to_string
from django.test import SimpleTestCase

CHROME = Path('C:/Program Files/Google/Chrome/Application/chrome.exe')


@skipUnless(CHROME.exists(), 'Chrome absent')
class TrackingTemplateInterfaceTests(SimpleTestCase):
    def test_edit_sdt_sources_and_preserve_usage(self):
        src = Path(__file__).resolve().parents[3]
        body = render_to_string('backoffice/back_office_documents.html', {'csrf_token': 'token'})
        javascript = (src / 'backoffice/static/backoffice/js/back_office_documents.js').read_text(encoding='utf-8')
        css = (src / 'backoffice/static/backoffice/css/back_office_documents.css').read_text(encoding='utf-8')
        mock = r'''
        history.replaceState(null,'','#documents/templates/13');
        let saved=null;
        const template={id:13,nom:'Fiche de suivi',usage:'fiche_suivi',actif:false,
            nature:'Fiche de suivi',id_nature:1,chemin_relatif:'fiche_de_suivi_controles.docx',
            destination_relative:'{dossier.emplacement}/Work/',nom_fichier:'Fiche_{dossier.numero}.docx',
            sources_suivi:{'dossier.date_reponse_avis_cs':'date.reponse_cs'},demarches:[],demarche_ids:[],
            configuration_complete:true,configuration_errors:{},edition_url:'/save/',
            rapport:{moteur:'sdt',valide:true,syntaxe_valide:true,analyse_complete:true,total:1,
                compteurs:{CONNUE:1,A_RENSEIGNER:0,INCONNUE:0},erreurs:[],controles:[],
                balises:[{code:'dossier.date_reponse_avis_cs',statut:'CONNUE',source_propriete:'date.reponse_cs',
                    source_libelle:'Date de la réponse du CS',erreurs:[],occurrences:[{id:'1'},{id:'2'}]}]}};
        const response=data=>new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
        window.fetch=async(url,options={})=>{
            if(url.includes('/options/')) return response({natures:[{id:1,nom:'Fiche de suivi'}],demarches:[],balises_catalogue:{},
                informations_agida:[{code:'date.reponse_cs',nom:'Date de la réponse du CS',categorie:'Date'},
                    {code:'date.dernier_passage_instruction',nom:'Dernier passage en instruction',categorie:'Date'}]});
            if(url==='/save/') {
                saved={usage:options.body.get('usage'),sources:JSON.parse(options.body.get('sources_suivi'))};
                template.sources_suivi=saved.sources;return response({template});
            }
            return response({templates:[template]});
        };
        '''
        scenario = r'''
        document.addEventListener('DOMContentLoaded',async()=>{
            const result=document.createElement('pre');result.id='result';document.body.append(result);
            const wait=async fn=>{for(let i=0;i<80;i++){if(fn())return;await new Promise(r=>setTimeout(r,20));}throw Error('Attente expirée');};
            try {
                document.querySelector('[data-panel]').hidden=false;
                await wait(()=>document.querySelector('[data-document-nom]').textContent==='Fiche de suivi');
                const report=document.querySelector('[data-document-rapport]');
                if(!report.textContent.includes('contrôles Word') || report.textContent.includes('docxtpl')) throw Error('Analyse classique affichée pour SDT');
                if(!document.querySelector('[data-document-balises-table]').textContent.includes('2 occurrence(s)')) throw Error('Occurrences absentes');
                if(document.querySelector('[data-document-balise-add]').getAttribute('href')!=='#documents/tags/nouveau') throw Error('Ajout de tag absenté pour SDT');
                document.querySelector('[data-document-edit]').click();
                const form=document.querySelector('[data-document-edition]');
                await wait(()=>!form.hidden);
                if(form.elements.usage.value!=='fiche_suivi') throw Error('Mode perdu');
                if(form.querySelector('[data-document-sdt-sources]')) throw Error('Associations encore dans les informations');
                const section=document.querySelector('[data-document-balises]');
                if(section.querySelector('h3').textContent!=='Tags du mod\u00e8le') throw Error('Titre tags absent');
                if(!section.querySelector('a[href*="documents/tags/nouveau?code="]')) throw Error('Configuration tag absente');
                form.querySelector('[type=submit]').click();
                await wait(()=>saved && form.hidden);
                if(saved.usage!=='fiche_suivi' || saved.sources['dossier.date_reponse_avis_cs']!=='date.reponse_cs') throw Error('Association modifiee par les informations generales');
                if(document.documentElement.scrollWidth>innerWidth+1) throw Error('Débordement horizontal');
                result.textContent='TRACKING_TEMPLATE_OK';
            } catch(error) {result.textContent=error.stack;}
        });
        '''
        with tempfile.TemporaryDirectory() as temporary:
            page = Path(temporary) / 'tracking.html'
            page.write_text(f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>*{{box-sizing:border-box}}body{{margin:20px}}{css}</style>{body}<script>{mock}</script><script>{javascript}</script><script>{scenario}</script>', encoding='utf-8')
            for width in (540, 1600):
                with self.subTest(width=width):
                    process = subprocess.run([str(CHROME), '--headless=new', '--disable-gpu', '--no-first-run',
                        '--disable-background-networking', f'--user-data-dir={temporary}/profile-{width}',
                        f'--window-size={width},1200', '--virtual-time-budget=5000', '--dump-dom', page.as_uri()],
                        capture_output=True, timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
                    dom = process.stdout.decode('utf-8', errors='replace')
                    self.assertIn('<pre id="result">TRACKING_TEMPLATE_OK</pre>', dom, dom[-2500:])
