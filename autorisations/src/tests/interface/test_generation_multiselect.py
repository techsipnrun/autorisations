from pathlib import Path
import subprocess
import tempfile
from unittest import skipUnless
from django.template.loader import render_to_string
from django.test import SimpleTestCase
from types import SimpleNamespace as NS
from document_generation.forms import DynamicDocumentForm

CHROME=Path('C:/Program Files/Google/Chrome/Application/chrome.exe')


@skipUnless(CHROME.exists(),'Chrome absent')
class GenerationMultiselectTests(SimpleTestCase):
    def test_selecting_values_does_not_loop_and_page_remains_responsive(self):
        balise=NS(pk=1,code='transports',libelle='Transports',type='MULTISELECT',source='MANUELLE',
            mode='A_RENSEIGNER',required=True,source_propriete='',help_text='',choix=['Drone','ULM'],autoriser_autre=True)
        widget=str(DynamicDocumentForm(balises=[balise])['balise_1'])
        script=render_to_string('document_generation/generation_script.html',{'generation_conditions':{'rules':{},'values':{}}})
        html='<!doctype html><meta charset="utf-8"><form id="generation-form"><div class="field" data-information-field data-field-required="true">'+widget+'</div></form><pre id="result"></pre>'
        html+='<script>let checks=0;document.querySelector("form").addEventListener("generation-validity",()=>{if(++checks>20) throw Error("Validation loop");});</script>'+script
        html+="<script>\n        setTimeout(()=>{\n            try {\n                const form=document.querySelector('form'),menu=form.querySelector('details');\n                if(form.dataset.generationValid!=='false') throw Error('Empty mandatory selection accepted');\n                menu.querySelector('summary').click();\n                menu.querySelectorAll('input')[0].click();menu.querySelectorAll('input')[1].click();\n                setTimeout(()=>{\n                    if(checks>20 || form.dataset.generationValid!=='true' || !menu.open || menu.querySelector('summary').textContent!=='Drone, ULM') document.querySelector('#result').textContent='INVALID';\n                    else {\n                        const other=menu.querySelector('input[value=__agida_other__]'),text=form.querySelector('[data-other-choice-text]');\n                        other.click();\n                        if(text.disabled || text.closest('label').hidden || form.dataset.generationValid!=='false')throw Error('Missing other text accepted');\n                        text.value='Parapente';text.dispatchEvent(new Event('input',{bubbles:true}));\n                        if(form.dataset.generationValid!=='true')throw Error('Other text rejected');\n                        other.click();\n                        if(!text.disabled || !text.closest('label').hidden)throw Error('Unused other input remains active');\n                        document.querySelector('#result').textContent='MULTISELECT_OK';\n                    }\n                },100);\n            } catch(error) {document.querySelector('#result').textContent=error.stack;}\n        },100);\n        </script>"
        with tempfile.TemporaryDirectory() as temporary:
            page=Path(temporary)/'multiselect.html';page.write_text(html,encoding='utf-8')
            result=subprocess.run([str(CHROME),'--headless=new','--disable-gpu','--no-first-run','--disable-background-networking',
                f'--user-data-dir={temporary}/profile','--virtual-time-budget=1200','--dump-dom',page.as_uri()],
                capture_output=True,timeout=30,creationflags=subprocess.CREATE_NO_WINDOW)
            dom=result.stdout.decode('utf-8',errors='replace')
            self.assertIn('<pre id="result">MULTISELECT_OK</pre>',dom,dom[-1500:])
