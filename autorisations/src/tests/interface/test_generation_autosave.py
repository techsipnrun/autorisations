from pathlib import Path
import re
import subprocess
import tempfile
from unittest import skipUnless

from django.test import SimpleTestCase

CHROME = Path('C:/Program Files/Google/Chrome/Application/chrome.exe')


@skipUnless(CHROME.exists(), 'Chrome absent')
class GenerationAutosaveTests(SimpleTestCase):
    def test_current_defaults_replace_only_inherited_or_empty_drafts(self):
        root=Path(__file__).resolve().parents[2]
        script=(root/'document_generation/static/document_generation/js/generation_autosave.js').read_text(encoding='utf-8')
        html='''<!doctype html><meta charset="utf-8"><form id="generation-form" data-draft-key="provenance-test">
        <input name="known_values_version" value="2" type="hidden"><input name="edit_known" value="0" type="hidden">
        <section class="known-information" data-information-block="agida"><input name="edit_known_agida" value="0" type="hidden">
        <div data-known-editor hidden><fieldset>
        <input type="date" name="known-balise_1" data-known-id="1" data-default-value="2026-07-01" value="2026-07-01">
        <input type="date" name="known-balise_2" data-known-id="2" data-default-value="2026-07-01" value="2026-07-01">
        <input type="date" name="known-balise_3" data-known-id="3" data-default-value="2026-07-01" value="2026-07-01">
        </fieldset></div><div data-known-display></div></section>
        <input name="known_origin_1" value="auto" type="hidden"><input name="known_origin_2" value="auto" type="hidden"><input name="known_origin_3" value="auto" type="hidden">
        </form><pre id="result"></pre><script>
        const form=document.querySelector('form');
        for(const input of form.querySelectorAll('[data-known-id]')) input.originControl=form.elements['known_origin_'+input.dataset.knownId];
        localStorage.clear();
        localStorage.setItem('agida:generation-draft:provenance-test',JSON.stringify({
            known_values_version:[{value:'2'}],
            'known-balise_1':[{value:'2026-01-01'}],known_origin_1:[{value:'auto'}],
            'known-balise_2':[{value:'2026-02-01'}],known_origin_2:[{value:'manual'}],
            'known-balise_3':[{value:''}],known_origin_3:[{value:'manual'}]
        }));</script>'''
        html+=f'<script>{script}</script>'
        html+='''<script>
        try {
            if(form.elements['known-balise_1'].value!=='2026-07-01' || form.elements['known-balise_3'].value!=='2026-07-01') throw Error('Inherited/empty date not refreshed');
            if(form.elements['known-balise_2'].value!=='2026-02-01') throw Error('Manual date overwritten');
            const input=form.elements['known-balise_2'];input.value=input.dataset.defaultValue;input.originControl.value='auto';
            window.saveDocumentGenerationDraft();
            for(const input of form.querySelectorAll('[data-known-id]')) input.dataset.defaultValue='2026-09-01';
        } catch(error) {document.querySelector('#result').textContent=error.stack;}
        </script>'''
        html+=f'<script>{script}</script>'
        html+='''<script>
        if(!document.querySelector('#result').textContent) {
            document.querySelector('#result').textContent=[1,2,3].every(id=>form.elements['known-balise_'+id].value==='2026-09-01') && document.querySelector('[data-known-editor]').hidden ? 'DEFAULTS_OK' : 'Defaults not refreshed after reset';
        }</script>'''
        with tempfile.TemporaryDirectory() as temporary:
            page=Path(temporary)/'defaults.html';page.write_text(html,encoding='utf-8')
            response=subprocess.run([str(CHROME),'--headless=new','--disable-gpu','--no-first-run','--disable-background-networking',
                f'--user-data-dir={temporary}/profile','--virtual-time-budget=1000','--dump-dom',page.as_uri()],
                capture_output=True,timeout=45,creationflags=subprocess.CREATE_NO_WINDOW)
            dom=response.stdout.decode('utf-8',errors='replace')
            self.assertEqual(re.findall(r'<pre id="result">(.*?)</pre>',dom,re.S),['DEFAULTS_OK'])

    def test_restore_fields_and_isolate_dossier_template_user(self):
        root = Path(__file__).resolve().parents[2]
        script = (root / 'document_generation/static/document_generation/js/generation_autosave.js').read_text(encoding='utf-8')
        html = '''<!doctype html><meta charset="utf-8"><form id="generation-form" data-draft-key="1:2:3">
        <section class="known-information"><input name="edit_known" value="1"><button type="button" class="edit-known"></button>
        <div id="known-editor"><fieldset><input name="known-balise_1" value="Commune"></fieldset></div><div id="known-display"></div></section>
        <section class="manual-fields"><input name="balise_2" value="Nom"><input name="balise_3" type="checkbox" checked>
        <input name="balise_5" type="checkbox" value="SAADD" checked><input name="balise_5" type="checkbox" value="SPPN">
        <input name="balise_6" type="checkbox" value="SAADD">
        <select name="balise_4" multiple><option value="a" selected>A</option><option value="b" selected>B</option></select>
        <input name="number_selection" value="reserved"><input name="output_filename" value="custom"></section></form><pre id="result"></pre>
        <script>localStorage.clear();</script>'''
        html += f'<script>{script}</script>'
        html += '''<script>
        window.saveDocumentGenerationDraft();
        const draft=JSON.parse(localStorage.getItem('agida:generation-draft:1:2:3'));
        draft.balise_5.reverse();
        draft.balise_6=[{value:'Ancienne saisie texte'}];
        localStorage.setItem('agida:generation-draft:1:2:3',JSON.stringify(draft));
        const form=document.querySelector('form');
        form.elements.balise_5[0].checked=false;
        form.elements['known-balise_1'].value='';form.elements.balise_2.value='';form.elements.balise_3.checked=false;
        [...form.elements.balise_4.options].forEach(option=>option.selected=false);
        form.elements.number_selection.value='';form.elements.output_filename.value='default';
        </script>'''
        html += f'<script>{script}</script>'
        html += '''<script>
        try {
            if(!form.querySelector('#known-editor').hidden || form.querySelector('#known-display').hidden) throw Error('Draft reopened known editor');
            if(form.elements['known-balise_1'].value!=='Commune' || form.elements.balise_2.value!=='Nom'
                || !form.elements.balise_3.checked || form.elements.balise_4.selectedOptions.length!==2) throw Error('Restoration failed');
            if(form.elements.number_selection.value || form.elements.output_filename.value!=='default') throw Error('Number or filename restored');
            if(!form.elements.balise_5[0].checked || form.elements.balise_5[1].checked
                || form.elements.balise_5[0].value!=='SAADD' || form.elements.balise_5[1].value!=='SPPN'
                || form.elements.balise_6.value!=='SAADD') throw Error('Checkbox choices corrupted by draft');
            if(localStorage.getItem('agida:generation-draft:2:2:3') || localStorage.getItem('agida:generation-draft:1:3:3')
                || localStorage.getItem('agida:generation-draft:1:2:4')) throw Error('Scope leaked');
            document.querySelector('#result').textContent='AUTOSAVE_OK';
        } catch(error) {document.querySelector('#result').textContent=error.stack;}
        </script>'''
        with tempfile.TemporaryDirectory() as temporary:
            page = Path(temporary) / 'autosave.html'
            page.write_text(html, encoding='utf-8')
            response = subprocess.run([str(CHROME), '--headless=new', '--disable-gpu', '--no-first-run',
                '--disable-background-networking', f'--user-data-dir={temporary}/profile', '--virtual-time-budget=2000',
                '--dump-dom', page.as_uri()], capture_output=True, timeout=45, creationflags=subprocess.CREATE_NO_WINDOW)
            dom = response.stdout.decode('utf-8', errors='replace')
            self.assertEqual(re.findall(r'<pre id="result">(.*?)</pre>', dom, re.S), ['AUTOSAVE_OK'])
