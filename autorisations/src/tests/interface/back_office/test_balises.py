from pathlib import Path
import subprocess
import tempfile
import re
from unittest import skipUnless
from django.template.loader import render_to_string
from django.test import SimpleTestCase

CHROME = Path('C:/Program Files/Google/Chrome/Application/chrome.exe')


@skipUnless(CHROME.exists(), 'Chrome absent')
class BalisesInterfaceTests(SimpleTestCase):
    def test_creer_une_balise_formulaire_depuis_un_code_inconnu(self):
        src=Path(__file__).resolve().parents[3]
        body=render_to_string('backoffice/back_office_balises.html',{'csrf_token':'test-token'})
        css=(src/'backoffice/static/backoffice/css/back_office_documents.css').read_text(encoding='utf-8')
        js=(src/'backoffice/static/backoffice/js/back_office_balises.js').read_text(encoding='utf-8')
        mock="""
        history.replaceState(null,'','#documents/balises/nouvelle?code=projet.commune&template=1');
        let saved=null, reads=0;
        const payload={balises:[{id:43,code:'projet.inactive',libelle:'Balise inactive',actif:false,erreurs:[],mode:'A_RENSEIGNER'}],proprietes:[{categorie:'Dossier',code:'dossier.numero',nom:'Numéro du dossier'},{categorie:'Avis',code:'avis.cs',nom:'Avis du CS'},{categorie:'Avis',code:'avis.reponse_cs',nom:'Reponse du CS'}],
            types:[{code:'BOOLEAN',nom:'Oui/Non'},{code:'TEXT',nom:'Texte'},{code:'INTEGER',nom:'Entier'},{code:'LIST',nom:'Liste répétable (texte)'},{code:'MULTISELECT',nom:'Choix multiples'}],demarches:[{id:14,nom:'Test'},{id:99,nom:'Autre'}],
            templates:[{id:1,nom:'Template Test',demarche_ids:[14],balise_codes:['projet.commune']},
                {id:2,nom:'Template global',demarche_ids:[],balise_codes:['projet.inactive']},
                {id:3,nom:'Template autre',demarche_ids:[99],balise_codes:['projet.commune']}]};
        const response=data=>new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
        window.fetch=async(url,options={})=>{
            if(url.includes('/champs/14/')) return response({champs:[{id:9,nom:'Debut',type:'datetime'},{id:10,nom:'Fin',type:'datetime'},{id:7,nom:'Commune',type:'Texte',erreurs_types:{INTEGER:'Champ incompatible avec Entier.'}},{id:8,nom:'Libelle de champ tres long '.repeat(30),type:'Texte'}]});
            if(options.method==='POST') {
                if(options.body.get('csrfmiddlewaretoken')!=='test-token') throw new Error('CSRF absent');
                const sources=JSON.parse(options.body.get('sources'));
                if(sources.length!==1 || sources[0].id_demarche!=='14' || sources[0].id_champ!=='7') throw new Error('Source perdue');
                if(options.body.get('id_template')!=='1') throw new Error('Template de rattachement perdu');
                saved={id:42,id_template:1,template_nom:'Template Test',code:options.body.get('code'),libelle:options.body.get('libelle'),source:options.body.get('source'),
                    source_propriete:'',mode:'CONNUE',type:options.body.get('type'),required:true,allow_blank:false,help_text:'',actif:true,
                    sources:[{id_demarche:14,id_champ:7,demarche:'Test',champ:'Commune'}],erreurs:[]};
                payload.balises=[saved];return response({balise:saved,warnings:[]});
            }
            reads++;return response(payload);
        };
        """
        scenario="""
        document.addEventListener('DOMContentLoaded',async()=>{
            const result=document.createElement('pre');result.id='result';document.body.append(result);
            const wait=async predicate=>{for(let i=0;i<70;i++){if(predicate())return;await new Promise(r=>setTimeout(r,20));}throw new Error('Attente expirée');};
            try {
                const panel=document.querySelector('[data-panel="balises"]');panel.hidden=false;
                await wait(()=>reads===1 && !document.querySelector('[data-balise-detail]').hidden);
                const form=document.querySelector('[data-balise-form]');
                if(!form.elements.source_propriete.querySelector('optgroup[label="Dossier"] option[value="dossier.numero"]')) throw new Error('Categorie AGIDA absente');
                if(form.elements.source_propriete.querySelectorAll('optgroup[label="Avis"] option').length!==2) throw new Error('Categorie Avis absente ou incomplete');
                const initialFilter=document.querySelector('[data-balises-source]');
                if(initialFilter.value!=='AGIDA') throw new Error('Filtre AGIDA absent par defaut');
                initialFilter.value='';initialFilter.dispatchEvent(new Event('change'));
                if(form.elements.type.value!=='' || !form.querySelector('[type="submit"]').disabled) throw new Error('Formulaire incomplet enregistrable');
                if(form.elements.libelle.placeholder) throw new Error('Ancien exemple de libelle encore present');
                form.elements.type.value='TEXT';form.elements.type.dispatchEvent(new Event('change'));
                if(form.elements.code.value!=='projet.commune') throw new Error('Code inconnu non prérempli');
                form.elements.libelle.value='Commune du projet';
                form.elements.source.value='FORMULAIRE';form.elements.source.dispatchEvent(new Event('change'));
                if(document.querySelector('[data-balise-mappings]').hidden) throw new Error('Sources masquées');
                if(!document.querySelector('[data-balise-add-source]').hidden) throw new Error('Ajout inutile pour une seule demarche');
                const demarche=document.querySelector('[data-source-demarche]');
                if(demarche.value!=='14' || !demarche.disabled || demarche.querySelector('option[value="99"]')) throw new Error('Demarche du template non imposee');
                await wait(()=>document.querySelector('[data-source-champ] option[value="7"]'));
                const trigger=document.querySelector('.bo-balise-field-trigger');
                if(trigger.hidden || !trigger.getClientRects().length || trigger.getBoundingClientRect().height<20) throw new Error('Selecteur de champ masque');
                if(!document.querySelector('[data-source-remove]').hidden) throw new Error('Retrait de la demarche unique encore visible');
                trigger.click();
                const popup=document.querySelector('.bo-balise-field-options'),bounds=popup.getBoundingClientRect();
                if(popup.hidden || bounds.left<0 || bounds.right>innerWidth || bounds.bottom>innerHeight || popup.scrollWidth>popup.clientWidth+1) throw new Error('Menu de champs hors ecran '+JSON.stringify({left:bounds.left,right:bounds.right,bottom:bounds.bottom,height:innerHeight,scroll:popup.scrollWidth,width:popup.clientWidth}));
                const search=popup.querySelector('input[type="search"]');
                search.value='Commune';
                search.dispatchEvent(new Event('input',{bubbles:true}));
                await new Promise(resolve=>setTimeout(resolve,0));
                const option=popup.querySelector('button:not([hidden])');
                option.dispatchEvent(new MouseEvent('mousedown',{bubbles:true}));
                option.focus();search.dispatchEvent(new Event('change',{bubbles:true}));
                await new Promise(resolve=>setTimeout(resolve,0));
                if(!option.isConnected)throw new Error('Resultat reconstruit avant le clic');
                option.click();
                if(!popup.hidden || document.querySelector('[data-source-champ]').value!=='7') throw new Error('Selection du champ incorrecte');
                document.querySelector('[data-source-champ]').value='7';
                if(form.elements.required) throw new Error('Obligation globale encore configurable');
                document.querySelector('[data-source-champ]').dispatchEvent(new Event('change',{bubbles:true}));
                if(form.querySelector('[type="submit"]').disabled) throw new Error('Formulaire valide non enregistrable');
                form.elements.type.value='INTEGER';form.elements.type.dispatchEvent(new Event('change'));
                if(!form.querySelector('[type="submit"]').disabled || document.querySelector('[data-source-feedback]').hidden) throw new Error('Incompatibilite non signalee');
                form.elements.type.value='TEXT';form.elements.type.dispatchEvent(new Event('change'));
                if(form.querySelector('[type="submit"]').disabled || !document.querySelector('[data-source-feedback]').hidden) throw new Error('Correction de type non prise en compte');
                if(form.elements.allow_blank) throw new Error('Ancien réglage vide encore présent');
                form.querySelector('[type="submit"]').click();
                await wait(()=>document.querySelector('[data-balise-save-status]').textContent.includes('Balise enregistrée'));
                if(!saved || saved.source!=='FORMULAIRE' || !form.elements.code.disabled) throw new Error('Enregistrement incorrect');
                if(!location.hash.startsWith('#documents/balises/42')) throw new Error('URL non mémorisée');
                if(document.querySelector('[data-balise-back]').textContent!=='← Revenir au template') throw new Error('Retour template perdu');
                await wait(()=>document.querySelector('[data-source-champ]')?.value==='7');
                const impact=document.querySelector('[data-balise-impact]');
                if(impact.hidden || !impact.textContent.includes('1 template.') || !impact.textContent.includes('Voir le template concerné')) throw new Error('Utilisation unique non affichee');
                if(form.elements.id_template.value!=='1') throw new Error('Template local non prérempli');
                form.elements.type.value='LIST';form.elements.type.dispatchEvent(new Event('change'));
                if(form.elements.source.value!=='MANUELLE' || document.querySelector('[data-balise-item-label]').hidden) throw new Error('Configuration de liste indisponible');
                form.elements.libelle_element.value='Nom';
                if(!form.elements.libelle_element.required) throw new Error('Libellé de ligne non obligatoire');
                document.querySelector('[data-balise-back]').click();
                if(location.hash!=='#documents/templates/1') throw new Error('Retour vers le mauvais écran');
                location.hash='documents/balises';
                await wait(()=>!document.querySelector('[data-balises-list]').hidden);
                if(!document.querySelector('[data-balises-list]').textContent.includes('Commune du projet')) throw new Error('Catalogue non actualisé');
                const filter=document.querySelector('[data-balises-state]');
                filter.value='inactif';filter.dispatchEvent(new Event('change'));
                if(document.querySelectorAll('[data-balises-list] button').length!==1 || !document.querySelector('[data-balises-list]').textContent.includes('Balise inactive')) throw new Error('Filtre inactif incorrect');
                filter.value='actif';filter.dispatchEvent(new Event('change'));
                if(document.querySelectorAll('[data-balises-list] button').length!==1 || !document.querySelector('[data-balises-list]').textContent.includes('Commune du projet')) throw new Error('Filtre actif incorrect');
                const sourceFilter=document.querySelector('[data-balises-source]');
                const demarcheFilter=document.querySelector('[data-balises-demarche]');
                sourceFilter.value='FORMULAIRE';sourceFilter.dispatchEvent(new Event('change'));
                if(document.querySelector('[data-balises-demarche-label]').hidden) throw new Error('Filtre démarche masqué');
                demarcheFilter.value='14';demarcheFilter.dispatchEvent(new Event('change'));
                if(document.querySelectorAll('[data-balises-list] button').length!==1) throw new Error('Source formulaire perdue');
                const templateFilter=document.querySelector('[data-balises-template]');
                if(document.querySelector('[data-balises-template-label]').hidden || templateFilter.options.length!==3) throw new Error('Choix templates incorrects');
                if([...templateFilter.options].some(option=>option.value==='3')) throw new Error('Template autre démarche proposé');
                templateFilter.value='2';templateFilter.dispatchEvent(new Event('change'));
                if(document.querySelectorAll('[data-balises-list] button').length!==0) throw new Error('Filtre template global incorrect');
                templateFilter.value='1';templateFilter.dispatchEvent(new Event('change'));
                if(document.querySelectorAll('[data-balises-list] button').length!==1) throw new Error('Filtre template associé incorrect');
                demarcheFilter.value='99';demarcheFilter.dispatchEvent(new Event('change'));
                if(document.querySelectorAll('[data-balises-list] button').length!==0) throw new Error('Balise locale proposée pour un autre template');
                sourceFilter.value='AGIDA';sourceFilter.dispatchEvent(new Event('change'));
                if(document.querySelector('[data-balises-demarche-label]').hidden || demarcheFilter.value!=='99') throw new Error('Filtre démarche indépendant perdu');
                if(document.querySelectorAll('[data-balises-list] button').length!==0) throw new Error('Filtre AGIDA incorrect');
                filter.value='';filter.dispatchEvent(new Event('change'));
                sourceFilter.value='MANUELLE';sourceFilter.dispatchEvent(new Event('change'));
                if(document.querySelectorAll('[data-balises-list] button').length!==1 || !document.querySelector('[data-balises-list]').textContent.includes('Balise inactive')) throw new Error('Filtre manuel incorrect');
                demarcheFilter.value='';demarcheFilter.dispatchEvent(new Event('change'));
                if(!document.querySelector('[data-balises-template-label]').hidden || templateFilter.value) throw new Error('Filtre template non réinitialisé');
                if(document.documentElement.scrollWidth>innerWidth+1) throw new Error('Débordement horizontal');
                location.hash='documents/balises/nouvelle';
                await wait(()=>!document.querySelector('[data-balise-detail]').hidden && !form.elements.code.disabled);
                form.elements.type.value='MULTISELECT';form.elements.type.dispatchEvent(new Event('change'));
                if(document.querySelector('[data-balise-choices]').hidden || !form.elements.choix.required) throw Error('Configuration choix multiples absente');
                form.elements.choix.value='Drone\\nULM';form.elements.choix.dispatchEvent(new Event('input'));
                form.elements.type.value='TEXT';form.elements.type.dispatchEvent(new Event('change'));
                if(!document.querySelector('[data-balise-choices]').hidden || form.elements.choix.required) throw Error('Choix restes obligatoires');
                form.elements.source.value='FORMULAIRE';form.elements.source.dispatchEvent(new Event('change'));
                form.elements.id_template.value='1';form.elements.id_template.dispatchEvent(new Event('change'));
                await wait(()=>document.querySelector('[data-second-field] option[value="9"]'));
                const treatment=document.querySelector('[data-source-treatment]');treatment.value='compare';treatment.dispatchEvent(new Event('change'));
                if(form.elements.type.value!=='BOOLEAN')throw Error('Calculated value is not boolean');
                if(document.querySelector('[data-balise-mappings]').hidden)throw Error('Calculation configuration hidden');
                const secondField=document.querySelector('[data-second-field]');
                if(secondField.closest('label').hidden || !secondField.required || secondField.disabled)throw Error('Second date not editable');
                if(!document.querySelector('[data-boolean-conversion]').hidden)throw Error('Text conversion shown for dates');
                const firstField=document.querySelector('[data-source-champ]');firstField.value='9';firstField.dispatchEvent(new Event('change',{bubbles:true}));
                if(!secondField.querySelector('option[value="9"]').disabled)throw Error('First field available as second');
                secondField.value='10';secondField.dispatchEvent(new Event('change',{bubbles:true}));
                const operation=document.querySelector('[data-comparison-operation]');operation.value='eq_instant';operation.dispatchEvent(new Event('change',{bubbles:true}));
                if(document.querySelector('[data-comparison-precision]').value!=='instant' || !document.querySelector('[data-comparison-precision]').closest('label').hidden)throw Error('Date precision not integrated into condition');
                firstField.value='10';firstField.dispatchEvent(new Event('change',{bubbles:true}));
                if(secondField.value)throw Error('Second field equals changed first field');
                result.textContent='BALISES_OK';
            }catch(error){result.textContent=error.stack;}
        });
        """
        with tempfile.TemporaryDirectory() as temporary:
            page=Path(temporary)/'balises.html'
            page.write_text(f'<!doctype html><meta charset="utf-8"><style>body{{margin:24px;font-family:Arial}}*{{box-sizing:border-box}}{css}</style><body>{body}<script>{mock}</script><script>{js}</script><script>{scenario}</script></body>',encoding='utf-8')
            for width in (540,1600,1920):
                with self.subTest(width=width):
                    result=subprocess.run([str(CHROME),'--headless=new','--disable-gpu','--no-first-run','--disable-background-networking',
                        f'--user-data-dir={temporary}/profile-{width}',f'--window-size={width},1000','--virtual-time-budget=5000','--dump-dom',page.as_uri()],
                        capture_output=True,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
                    dom=result.stdout.decode('utf-8',errors='replace')
                    self.assertTrue('<pre id="result">BALISES_OK</pre>' in dom,re.findall(r'<pre id="result">(.*?)</pre>',dom,re.S) or dom[-1000:])
