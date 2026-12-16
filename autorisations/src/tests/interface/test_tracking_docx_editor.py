import base64
from io import BytesIO
from pathlib import Path
import re
import subprocess
import tempfile
from unittest import skipUnless

from django.test import SimpleTestCase
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from PIL import Image

CHROME = Path('C:/Program Files/Google/Chrome/Application/chrome.exe')


@skipUnless(CHROME.exists(), 'Chrome absent')
class TrackingDocxEditorTests(SimpleTestCase):
    def test_persistent_real_word_control_and_locked_save(self):
        root=Path(__file__).resolve().parents[2]
        vendor=root/'document_generation/static/document_generation/vendor'
        js=root/'instruction/static/instruction/js'
        doc=Document()
        cell=doc.add_table(rows=1,cols=2).cell(0,0)
        label=cell.paragraphs[0]
        label.add_run('Description des mesures prises pour réduire l’impac')
        label.add_run('t')
        label.add_run(' :')
        cell.add_paragraph('VALIDEUR')
        edit_cell=doc.add_table(rows=1,cols=1).cell(0,0)
        p=edit_cell.paragraphs[0];p.add_run('Observation : ')
        control=OxmlElement('w:sdt');props=OxmlElement('w:sdtPr')
        for name,value in [('id','123'),('tag','dossier.observation')]:
            node=OxmlElement('w:'+name);node.set(qn('w:val'),value);props.append(node)
        props.append(OxmlElement('w:showingPlcHdr'));control.append(props)
        content=OxmlElement('w:sdtContent');run=OxmlElement('w:r');text=OxmlElement('w:t')
        text.text='Cliquez ici';run.append(text);content.append(run);control.append(content);p._p.append(control)
        image=BytesIO();Image.new('RGBA',(100,40),(0,0,0,0)).save(image,format='PNG')
        for i,role in enumerate(('instructeur','valideur')):
            paragraph=doc.add_paragraph();run=paragraph.add_run();run.add_picture(BytesIO(image.getvalue()))
            control=OxmlElement('w:sdt');props=OxmlElement('w:sdtPr')
            for name,value in [('id',str(500+i)),('tag','signature.'+role)]:
                node=OxmlElement('w:'+name);node.set(qn('w:val'),value);props.append(node)
            props.append(OxmlElement('w:picture'))
            if role=='instructeur':props.append(OxmlElement('w:showingPlcHdr'))
            content=OxmlElement('w:sdtContent');content.append(run._r);control.extend([props,content]);paragraph._p.append(control)
        stream=BytesIO();doc.save(stream);encoded=base64.b64encode(stream.getvalue()).decode()
        html='''<!doctype html><meta charset="utf-8"><style>.document-apercu-popover{display:none;position:fixed}.is-preview-open .document-apercu-popover{display:block}.document-apercu-contenu{width:100%;height:100%;border:0}</style>
        <div class="navigation_header" style="position:fixed;top:0;height:100px"></div>
        <div class="fiche-suivi-info" data-tracking-can-edit="true" data-tracking-signature-roles="instructeur valideur" data-tracking-edit-url="/edit"><span class="document-avec-apercu">
        <button id="preview" class="document-apercu-trigger" data-preview-type="docx" data-preview-url="/docx">Voir</button>
        <span class="document-apercu-popover"></span><span class="document-apercu-pont"></span></span><script id="tracking-preview-labels" type="application/json">[{"key":"word/document.xml#123","label":"Commentaire du projet"}]</script></div><pre id="result"></pre>'''
        html+=f'''<script>
        const encoded='{encoded}';let locked=false, saves=0, syncWaits=0;
        window.confirm=()=>true;
        window.fetch=async(url,options)=>{{
            if(url==='/docx')return new Response(Uint8Array.from(atob(encoded),c=>c.charCodeAt(0)));
            const body=JSON.parse(options.body);
            if(locked && body.action!=='open')return Response.json({{error:'Word ouvert'}},{{status:423}});
            if(body.action==='save'){{if(syncWaits++<2)return Response.json({{error:'Synchronization',code:'tracking_busy'}},{{status:409}});saves++;if(body.changes['word/document.xml#123']!=='Texte manuel')throw Error('Wrong occurrence');return Response.json({{ok:true}});}}
            return Response.json({{docx:encoded,version:'hash',generation:1,controls:[{{key:'word/document.xml#123',label:'Commentaire du projet',type:'text',required:true,value:'',placeholder:'Cliquez ici',choices:[]}}]}});
        }};</script>'''
        html+='<script>'+ (js/'tracking_docx_editor.js').read_text(encoding='utf-8')+'</script>'
        html+=f'''<script data-jszip-url="{(vendor/'jszip-3.10.2.min.js').as_uri()}" data-docx-url="{(vendor/'docx-preview-0.4.1.min.js').as_uri()}">'''+(js/'document_hover_preview.js').read_text(encoding='utf-8')+'</script>'
        html+='''<script>
        document.addEventListener('DOMContentLoaded',async()=>{
            const wait=async predicate=>{for(let i=0;i<1500;i++){if(predicate())return;await new Promise(r=>setTimeout(r,20));}throw Error('Timeout');};
            try{
                document.querySelector('#preview').click();
                if(document.querySelector('.document-apercu-popover').style.visibility!=='hidden')throw Error('Intermediate preview exposed during opening');
                if(![...document.querySelectorAll('[role="status"]')].some(item=>item.textContent.includes('Ouverture de la fiche') && item.querySelector('img')))throw Error('Missing opening GIF');
                await wait(()=>document.querySelector('.tracking-editor-toolbar') && document.querySelector('.document-avec-apercu').trackingEditor && !document.querySelector('.document-avec-apercu').trackingEditor.editing && document.querySelector('iframe').style.visibility==='visible');
                await wait(()=>Math.abs(document.querySelector('.document-apercu-popover').getBoundingClientRect().top-16)<1);
                if(innerWidth<=900 && document.querySelector('.document-apercu-popover').getBoundingClientRect().width<innerWidth-26)throw Error('Small-screen preview too narrow');
                if(innerWidth>900 && innerWidth<=1536 && document.querySelector('.document-apercu-popover').getBoundingClientRect().width<850)throw Error('Laptop preview too narrow');
                const host=document.querySelector('iframe').contentDocument.getElementById('word');
                await new Promise(r=>setTimeout(r,150));
                const originalZoom=Number(host.style.zoom);
                document.querySelector('[aria-label="Zoomer"]').click();
                if(Number(host.style.zoom)<=originalZoom)throw Error('Zoom did not increase');
                const scroller=host.ownerDocument.scrollingElement;
                if(Math.abs(scroller.scrollLeft-Math.max(0,(scroller.scrollWidth-scroller.clientWidth)/2))>1)throw Error('Zoom not horizontally centered');
                document.querySelector('[aria-label="Dézoomer"]').click();
                if(Math.abs(Number(host.style.zoom)-originalZoom)>.001)throw Error('Zoom did not reset '+originalZoom+' -> '+host.style.zoom+' frame '+host.ownerDocument.defaultView.frameElement.dataset.previewZoom);
                const previewDoc=document.querySelector('iframe').contentDocument;
                if(!previewDoc.querySelector('[title="Commentaire du projet"]'))throw Error('Missing readable label in preview');
                const mandatory=previewDoc.querySelector('[data-tracking-control].is-empty[data-required="true"]');
                if(!mandatory || previewDoc.defaultView.getComputedStyle(mandatory).borderTopStyle!=='dashed')throw Error('Required empty control hidden without hover');
                const multilineField=previewDoc.querySelector('[data-tracking-control]');
                const originalContent=multilineField.textContent;multilineField.textContent='Premiere ligne\\nDeuxieme ligne';
                if(previewDoc.defaultView.getComputedStyle(multilineField).verticalAlign!=='text-top')throw Error('Multiline control uses last-line baseline');
                multilineField.textContent=originalContent;
                const signature=previewDoc.querySelector('[data-signature-role="instructeur"]');
                if(!signature)throw Error('Missing signature button on empty image');
                if(previewDoc.querySelector('[data-signature-role="valideur"]'))throw Error('Signature offered over existing image');
                let signatureRequests=0;
                document.querySelector('.fiche-suivi-info').addEventListener('tracking-sign-request',event=>{if(event.detail.role==='instructeur')signatureRequests++;});
                signature.querySelector('button').click();
                if(signatureRequests!==0 || !signature.textContent.includes('Valider'))throw Error('Signature confirmation skipped');
                const cancelSignature=[...signature.querySelectorAll('button')].find(b=>b.textContent==='Annuler');
                if(cancelSignature.style.backgroundColor!=='rgb(255, 240, 237)')throw Error('Cancel signature is not light red');
                signature.querySelector('button').click();
                if(signatureRequests!==1)throw Error('Confirmed signature not requested');
                const cell=previewDoc.querySelector('td');
                if(parseFloat(previewDoc.defaultView.getComputedStyle(cell).paddingTop)<4)throw Error('Missing cell padding');
                const validator=[...cell.querySelectorAll('p')].find(p=>p.textContent==='VALIDEUR');
                if(previewDoc.defaultView.getComputedStyle(validator).fontKerning!=='none')throw Error('Validator kerning not fixed');
                if(!cell.textContent.includes('Description\u00a0des\u00a0mesures'))throw Error('Label still breaks between words');
                const single=cell.querySelector('[data-preview-single-line]');
                if(!single || single.getBoundingClientRect().width>cell.getBoundingClientRect().width+1)throw Error('Single-line label exceeds cell');
                if(previewDoc.defaultView.getComputedStyle(single).whiteSpace!=='nowrap')throw Error('Label not kept on one line');
                if(!single.textContent.endsWith('impact\u00a0:'))throw Error('Last letter or colon missing from single-line label');
                const container=document.querySelector('.document-avec-apercu');
                for(let i=0;i<10;i++)document.querySelector('[aria-label="Zoomer"]').click();
                const oldFrame=document.querySelector('iframe');oldFrame.contentDocument.scrollingElement.scrollTop=100;
                const savedTop=oldFrame.contentDocument.scrollingElement.scrollTop;
                const savedZoom=oldFrame.dataset.previewZoom;
                let blankSwap=false;
                const previewPopover=document.querySelector('.document-apercu-popover');
                const observer=new MutationObserver(()=>{
                    if(!oldFrame.isConnected && ![...previewPopover.querySelectorAll('iframe')].some(frame=>frame.style.visibility==='visible'))blankSwap=true;
                });
                observer.observe(previewPopover,{childList:true});
                const update={};document.querySelector('.fiche-suivi-info').dispatchEvent(new CustomEvent('tracking-document-updated',{detail:update}));
                let refreshed=false;update.ready.then(()=>refreshed=true);await wait(()=>refreshed);
                observer.disconnect();if(blankSwap)throw Error('Visible preview removed before replacement was ready');
                if(document.querySelector('iframe').dataset.previewZoom!==savedZoom)throw Error('Zoom lost after refresh');
                if(Math.abs(document.querySelector('iframe').contentDocument.scrollingElement.scrollTop-savedTop)>1)throw Error('Scroll lost after refresh');
                const block=document.querySelector('.fiche-suivi-info'),oldAutomaticFrame=document.querySelector('iframe');
                const oldError=document.createElement('span');oldError.dataset.trackingSignStatus='';oldError.textContent='Fermez Word';block.append(oldError);
                block.dispatchEvent(new CustomEvent('tracking-document-updated'));
                await wait(()=>document.querySelector('iframe')!==oldAutomaticFrame && document.querySelector('iframe').style.visibility==='visible');
                if(Math.abs(document.querySelector('iframe').contentDocument.scrollingElement.scrollTop-savedTop)>1)throw Error('Scroll lost during automatic refresh');
                if(oldError.textContent)throw Error('Resolved signature error persists after refresh');
                container.dispatchEvent(new MouseEvent('mouseleave'));
                await new Promise(r=>setTimeout(r,350));
                if(!container.classList.contains('is-preview-open'))throw Error('Preview closed on mouseleave');
                const field=()=>document.querySelector('iframe')?.contentDocument?.querySelector('[data-tracking-control]');
                await wait(()=>field());
                if(!field().classList.contains('is-empty'))throw Error('Empty control not distinguished');
                if(field().textContent!=='Cliquez ici')throw Error('Missing control hint');
                if(parseFloat(field().ownerDocument.defaultView.getComputedStyle(field()).paddingTop)<1)throw Error('No padding inside control');
                if(!document.querySelector('.tracking-editor-status').hidden)throw Error('Editing helper still visible');
                if(document.querySelector('.tracking-editor-toolbar').offsetHeight>36)throw Error('Toolbar too tall');
                const bounds=field().getBoundingClientRect(),cellBounds=field().closest('td').getBoundingClientRect();
                if(bounds.top<cellBounds.top || bounds.bottom>cellBounds.bottom)throw Error('Control crosses cell borders');
                if(parseFloat(field().ownerDocument.defaultView.getComputedStyle(field().closest('td')).paddingBottom)<4)throw Error('Missing bottom padding');
                locked=true;field().click();
                await wait(()=>document.querySelector('.tracking-editor-popup[role="alert"]'));
                if(document.querySelector('.tracking-editor-status').textContent)throw Error('Lock message displayed in toolbar');
                document.querySelector('.tracking-editor-popup button').click();locked=false;
                field().click();await wait(()=>document.querySelector('.tracking-editor-popup textarea'));
                const tableWidth=field().closest('table').getBoundingClientRect().width;
                const input=document.querySelector('.tracking-editor-popup textarea');input.value='a'.repeat(500);
                const popup=document.querySelector('.tracking-editor-popup');
                if(popup.querySelector('label').textContent!=='Commentaire du projet')throw Error('Popup does not use tag label');
                if(getComputedStyle(input).resize!=='vertical')throw Error('Textarea can resize horizontally');
                if(popup.getBoundingClientRect().width<350)throw Error('Popup too narrow');
                if(getComputedStyle(popup.querySelector('.tracking-editor-confirm')).backgroundColor!=='rgb(232, 243, 229)')throw Error('Apply is not green');
                if(getComputedStyle(popup.querySelector('.tracking-editor-cancel')).backgroundColor!=='rgb(255, 240, 237)')throw Error('Cancel is not red');
                [...document.querySelectorAll('.tracking-editor-popup button')].find(b=>b.textContent==='Appliquer').click();
                if(field().closest('table').getBoundingClientRect().width>tableWidth+1)throw Error('Long word widens table');
                if(field().getBoundingClientRect().height<=bounds.height)throw Error('Long word did not wrap');
                field().click();await wait(()=>document.querySelector('.tracking-editor-popup textarea'));document.querySelector('.tracking-editor-popup textarea').value='Texte manuel';
                [...document.querySelectorAll('.tracking-editor-popup button')].find(b=>b.textContent==='Appliquer').click();
                if(field().classList.contains('is-empty'))throw Error('Filled control still marked empty');
                let preparation=container.trackingEditor.prepareSigning();
                let confirmation=document.querySelector('.tracking-save-dialog');
                const confirmationBounds=confirmation.getBoundingClientRect();
                if(Math.abs(confirmationBounds.left+confirmationBounds.width/2-innerWidth/2)>2)throw Error('Confirmation not centered');
                if(!confirmation.matches(':modal'))throw Error('Confirmation does not block background');
                [...confirmation.querySelectorAll('button')].find(b=>b.textContent==='Annuler').click();
                if(await preparation || saves!==0 || !container.trackingEditor.editing)throw Error('Signing cancellation lost edits');
                locked=true;preparation=container.trackingEditor.prepareSigning();
                document.querySelector('.tracking-save-dialog button').click();
                await wait(()=>document.querySelector('.tracking-editor-status').textContent.includes('conserv'));
                if(field().textContent!=='Texte manuel')throw Error('Input lost after locked save');
                if(await preparation)throw Error('Signing allowed after failed save');
                locked=false;preparation=container.trackingEditor.prepareSigning();
                document.querySelector('.tracking-save-dialog button').click();
                await wait(()=>document.body.textContent.includes('Actualisation de la fiche de suivi en cours'));
                if(!document.querySelector('[role="status"] img'))throw Error('Missing save loading GIF');
                await wait(()=>saves===1 && !container.trackingEditor.editing);
                if(!await preparation)throw Error('Signing blocked after successful save');
                if(syncWaits!==3)throw Error('Busy synchronization not retried');
                document.querySelector('.tracking-editor-close').click();
                if(container.classList.contains('is-preview-open'))throw Error('Close failed');
                document.querySelector('#preview').click();
                await wait(()=>document.querySelector('iframe').style.visibility==='visible' && document.querySelector('.document-avec-apercu').trackingEditor);
                if(Number(document.querySelector('iframe').dataset.previewZoom)!==(innerWidth<=1536 || innerHeight<=850 ? 1 : 1.1))throw Error('Previous zoom retained on reopening');
                document.querySelector('.tracking-editor-close').click();
                window.fetch=async()=>new Response('',{status:503});
                document.querySelector('#preview').click();
                await wait(()=>document.querySelector('.document-apercu-erreur'));
                document.querySelector('[aria-label="Fermer l’aperçu"]').click();
                if(container.classList.contains('is-preview-open'))throw Error('Failed preview cannot be closed');
                document.querySelector('#preview').click();
                await wait(()=>document.querySelector('.document-apercu-erreur'));
                document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));
                if(container.classList.contains('is-preview-open'))throw Error('Escape cannot close failed preview');
                document.querySelector('.fiche-suivi-info').dataset.trackingCanEdit='false';
                window.fetch=async()=>new Response(Uint8Array.from(atob(encoded),c=>c.charCodeAt(0)));
                document.querySelector('#preview').click();
                await wait(()=>document.querySelector('.tracking-editor-toolbar'));
                if(document.querySelector('iframe').contentDocument.querySelector('[data-tracking-control]'))throw Error('Unrelated user can edit');
                document.querySelector('#result').textContent='EDITOR_OK';
            }catch(error){document.querySelector('#result').textContent=error.stack;}
        });</script>'''
        with tempfile.TemporaryDirectory() as temporary:
            page=Path(temporary)/'editor.html';page.write_text(html,encoding='utf-8')
            for width in (540,1366,1600):
                with self.subTest(width=width):
                    response=subprocess.run([str(CHROME),'--headless=new','--disable-gpu','--no-first-run',
                        '--disable-background-networking',f'--user-data-dir={temporary}/profile-{width}',f'--window-size={width},1000',
                        '--virtual-time-budget=60000','--dump-dom',page.as_uri()],capture_output=True,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
                    dom=response.stdout.decode('utf-8',errors='replace')
                    self.assertEqual(re.findall(r'<pre id="result">(.*?)</pre>',dom,re.S),['EDITOR_OK'],dom[-1500:])
