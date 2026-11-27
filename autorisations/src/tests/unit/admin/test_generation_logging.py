import ast
from pathlib import Path
import subprocess
import sys
import tempfile

from django.test import SimpleTestCase


class GenerationLoggingTests(SimpleTestCase):
    def test_current_and_future_modules_write_utf8_to_dedicated_file(self):
        settings_path = Path(__file__).resolve().parents[3] / 'autorisations' / 'settings.py'
        script = '''
import ast, logging, logging.config, pathlib, sys
sys.path.insert(0, str(pathlib.Path(sys.argv[1]).resolve().parents[1]))
tree = ast.parse(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8-sig'))
config = next(ast.literal_eval(node.value) for node in tree.body
              if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'LOGGING' for t in node.targets))
pathlib.Path('logs').mkdir()
logging.config.dictConfig(config)
for name in ['document_generation.services.tracking_worker',
             'document_generation.services.future_module',
             'backoffice.views.documents', 'backoffice.views.balises']:
    logging.getLogger(name).info('Verification generation : \\u00e9criture ' + name)
logging.shutdown()
'''
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([sys.executable, '-c', script, str(settings_path)],
                           cwd=directory, check=True, capture_output=True, text=True)
            content = (Path(directory) / 'logs/generation.log').read_text(encoding='utf-8')
            self.assertEqual(content.count('INFO'), 4)
            self.assertIn('\u00e9criture', content)
            self.assertIn('document_generation.services.future_module', content)
            self.assertEqual((Path(directory) / 'logs/app.log').read_text(), '')

    def test_log_view_lists_generation_file(self):
        from instruction.views.views import LOG_FILES
        self.assertEqual(LOG_FILES['GENERATION'], 'logs/generation.log')
