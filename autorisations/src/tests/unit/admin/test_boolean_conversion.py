from django.test import SimpleTestCase
from document_generation.services.sources.boolean_conversion import convert, validate
from document_generation.services.sources.catalogue_sources import formulaire_type_error


class BooleanConversionTests(SimpleTestCase):
    def test_not_contains_excludes_each_search_word(self):
        rule={'condition':'not_contains','texte':'bivouac tente'}
        self.assertTrue(convert('Retour le soir',rule))
        for value in ('Un BIVOUAC', 'Une tente', 'Bivouac sous tente'):
            self.assertFalse(convert(value,rule))
        self.assertFalse(convert('MangÉ',{'condition':'not_contains','texte':'mange'}))
    def test_contains_normalizes_both_sides(self):
        for value,text in [('Mangé au refuge','mange'),('JEAN–PAUL','jean-paul'),
                           ('Jean Paul','JEAN–PAUL'),('Étape : Jean-Paul !','jean paul')]:
            self.assertTrue(convert(value,{'condition':'contains','texte':text}))
        self.assertTrue(convert('JeanPaul',{'condition':'contains','texte':'jean-paul'}))
        self.assertFalse(convert('Retour le soir',{'condition':'contains','texte':'bivouac'}))

    def test_contains_requires_all_search_words_in_any_order(self):
        rule={'condition':'contains','texte':'bivouac tente'}
        for value in ('Bivouac sous une tente','TENTE et BIVOUAC'):
            self.assertTrue(convert(value,rule))
        for value in ('Un bivouac est prévu','Une tente sera installée'):
            self.assertFalse(convert(value,rule))
        self.assertFalse(convert('Retour le soir',rule))

    def test_equals_and_nonempty(self):
        self.assertTrue(convert('  Avec BIVOUAC! ',{'condition':'equals','texte':'avec bivouac'}))
        self.assertFalse(convert('Sans bivouac',{'condition':'equals','texte':'avec bivouac'}))
        for value in ('0','Non',False):
            self.assertTrue(convert(value,{'condition':'nonempty'}))

    def test_not_equals_uses_the_same_normalization(self):
        rule={'condition':'not_equals','texte':'mange au refuge'}
        self.assertFalse(convert('Mangé AU refuge!',rule))
        self.assertTrue(convert('Retour le soir',rule))

    def test_missing_answer_remains_missing_for_every_condition(self):
        for condition in ('contains','not_contains','equals','not_equals','nonempty'):
            for value in (None,'','  '):
                self.assertIsNone(convert(value,{'condition':condition,'texte':'mange'}))

    def test_invalid_rules_are_rejected(self):
        for rule in ([],{'condition':'invalid'},{'condition':'contains','texte':'---'},
                     {'condition':'equals'},{'condition':'equals','texte':'a'*501}):
            with self.assertRaises(ValueError):validate(rule)

    def test_incompatible_source_requires_explicit_boolean_rule(self):
        self.assertTrue(formulaire_type_error('dropdown','BOOLEAN'))
        self.assertEqual(formulaire_type_error('dropdown','BOOLEAN',{'condition':'contains','texte':'mange'}),'')
        self.assertTrue(formulaire_type_error('dropdown','DATE',{'condition':'nonempty'}))
