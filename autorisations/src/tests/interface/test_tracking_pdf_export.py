from pathlib import Path
import re
import subprocess
import tempfile
from unittest import skipUnless

from django.test import SimpleTestCase

CHROME=Path('C:/Program Files/Google/Chrome/Application/chrome.exe')


@skipUnless(CHROME.exists(), 'Chrome absent')
class TrackingPdfExportInterfaceTests(SimpleTestCase):
    def test_requirements_confirmation_background_progress_and_page_scoped_result(self):
        root=Path(__file__).resolve().parents[2]
        script=(root/'instruction/static/instruction/js/tracking_pdf_export.js').read_text(encoding='utf-8')
        css=(root/'instruction/static/instruction/css/tracking.css').read_text(encoding='utf-8')
        css+=(root/'instruction/static/instruction/css/tracking_pdf_export.css').read_text(encoding='utf-8')
        html='''<!doctype html><meta charset="utf-8"><style>'''+css+'''</style>
        <div class="fiche-suivi-info" data-tracking-can-edit="true">
          <span class="document-avec-apercu"></span>
          <span data-tracking-export-action class="tracking-export-action" tabindex="0"><button class="fiche-suivi-icone" data-tracking-export disabled><svg viewBox="0 0 24 24"><path d="M4 12h15m-6-6 6 6-6 6"/></svg><span>PDF</span></button></span>
          <div data-tracking-export-url="/export"><input name="csrfmiddlewaretoken" value="test"><p data-tracking-export-status role="status"></p></div>
        </div><button id="other">Autre action</button><pre id="result"></pre>
        <script>
        let ready=false,posts=0,polls=0,job=null,allow=false,confirmation='',otherClicks=0,gets=0;
        window.confirm=text=>{confirmation=text;return allow;};
        document.querySelector('#other').onclick=()=>otherClicks++;
        window.fetch=async(url,options)=>{
            if(options.method==='POST'){
                const payload=JSON.parse(options.body);posts++;
                if(payload.confirmed!==true || payload.count!==3 || payload.generation!==12)throw Error('Missing confirmation data');
                job={id:1,statut:'en_attente'};return Response.json({job},{status:202});
            }
            gets++;if(job){polls++;job=polls<2?{id:1,statut:'en_cours'}:{id:1,statut:'succes',fichier:'fiche_4.pdf'};}
            return Response.json({missing:ready?[]:['Date du projet','Signature du valideur'],count:3,
                can_export:ready && (!job || job.statut==='succes'),generation:12,version:'hash',job});
        };
        </script><script>'''+script+'''</script><script>
        document.addEventListener('DOMContentLoaded',async()=>{
            const wait=async predicate=>{for(let i=0;i<800;i++){if(predicate())return;await new Promise(r=>setTimeout(r,20));}throw Error('Timeout');};
            try{
                const block=document.querySelector('.fiche-suivi-info'),button=block.querySelector('button'),wrapper=button.parentElement;
                const help=document.getElementById(wrapper.getAttribute('aria-describedby'));
                await wait(()=>help.textContent.includes('Date du projet'));
                if(!button.disabled || !help.textContent.includes('Signature du valideur'))throw Error('Missing fields do not disable export');
                wrapper.dispatchEvent(new Event('pointerenter'));
                if(help.hidden || wrapper.title || getComputedStyle(button).opacity!=='1')throw Error('Missing friendly tooltip or button is gray');
                const bounds=help.getBoundingClientRect();
                if(bounds.left<0 || bounds.right>innerWidth || bounds.bottom>innerHeight)throw Error('Tooltip outside viewport');
                if(getComputedStyle(button).borderTopStyle!=='solid' || button.getBoundingClientRect().width<60)throw Error('PDF button lacks border or width');
                ready=true;block.dispatchEvent(new CustomEvent('tracking-document-updated'));
                await wait(()=>!button.disabled);
                wrapper.dispatchEvent(new Event('pointerenter'));
                if(wrapper.title!=='Convertir en PDF' || !help.hidden)throw Error('Ready export should use native title only');
                button.click();await wait(()=>confirmation.includes('3 PDF'));
                if(!confirmation.includes('dossier Work') || !confirmation.includes('moins d’une minute'))throw Error('Missing destination or duration');
                if(posts!==0)throw Error('Export started despite cancelled confirmation');
                allow=true;button.click();await wait(()=>posts===1);
                await wait(()=>block.querySelector('[data-tracking-export-status]').textContent.includes('en cours'));
                document.querySelector('#other').click();if(otherClicks!==1)throw Error('Other page actions blocked');
                if(!button.disabled)throw Error('Duplicate export possible');
                await wait(()=>block.querySelector('.is-success'));
                if(!block.querySelector('.is-success').textContent.includes('fiche_4.pdf'))throw Error('Missing exported file name');
                const replacement=block.cloneNode(true);block.replaceWith(replacement);
                await wait(()=>replacement.querySelector('.is-success') && !replacement.querySelector('button').disabled);
                if(posts!==1)throw Error('Polling created another export');
                window.dispatchEvent(new Event('pagehide'));
                const previousGets=gets,afterNavigation=replacement.cloneNode(true);replacement.replaceWith(afterNavigation);
                await wait(()=>gets>previousGets && !afterNavigation.querySelector('button').disabled);
                if(afterNavigation.querySelector('[data-tracking-export-status]').textContent)throw Error('Previous export result shown after navigation');
                const readonly=replacement.cloneNode(true);readonly.dataset.trackingCanEdit='false';document.body.append(readonly);
                await wait(()=>readonly.querySelector('[data-tracking-export-action]').hidden);
                if(getComputedStyle(readonly.querySelector('[data-tracking-export-action]')).display!=='none')throw Error('Unauthorized export icon visible');
                document.querySelector('#result').textContent='EXPORT_OK';
            }catch(error){document.querySelector('#result').textContent=error.stack;}
        });</script>'''
        with tempfile.TemporaryDirectory() as temporary:
            page=Path(temporary)/'export.html';page.write_text(html,encoding='utf-8')
            response=subprocess.run([str(CHROME),'--headless=new','--disable-gpu','--no-first-run',
                '--disable-background-networking',f'--user-data-dir={temporary}/profile','--window-size=1366,1000',
                '--virtual-time-budget=20000','--dump-dom',page.as_uri()],capture_output=True,timeout=45,
                creationflags=subprocess.CREATE_NO_WINDOW)
            dom=response.stdout.decode('utf-8',errors='replace')
            self.assertEqual(re.findall(r'<pre id="result">(.*?)</pre>',dom,re.S),['EXPORT_OK'],dom[-1800:])
