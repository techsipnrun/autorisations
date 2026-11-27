from types import SimpleNamespace as NS
from unittest.mock import patch
import json

from django.core.exceptions import ValidationError
from django.test import RequestFactory, SimpleTestCase, override_settings
from document_generation.services.sources.providers import ResolutionSource
from document_generation.services.sources.catalogue_sources import AGIDA_PROPERTIES, resolve_catalogue_source, PROPERTY_DESCRIPTIONS
from document_generation.services.tracking.configuration import resolve_values, validate_sources


class NewAgidaInformationTests(SimpleTestCase):
    def source(self, raison=None, organisation=None, nom=None, prenom=None, parlant=None, delai=None):
        dossier=NS(pk=1, nom_dossier_plus_parlant=parlant, id_demarche=NS(delais_jours_instruction=delai))
        source=ResolutionSource(dossier)
        source.beneficiaire=NS(raison_sociale=raison, organisation=organisation, nom=nom, prenom=prenom)
        return source

    def test_identity_fallback_and_normalization(self):
        for args, expected in [
            (dict(raison=' SARL Test ',organisation='Other',nom='Durand',prenom='Jean'),'SARL Test'),
            (dict(raison=' ',organisation=' Association ',nom='Durand'),'Association'),
            (dict(nom=' Durand ',prenom=' Jean '),'DURAND Jean'),
            (dict(nom='Durand'),'DURAND'), (dict(prenom='Jean'),'Jean'), ({},None)]:
            with self.subTest(args=args):
                self.assertEqual(AGIDA_PROPERTIES['beneficiaire.identite'].resolve(self.source(**args)),expected)

    def test_no_beneficiary_is_empty(self):
        source=self.source();source.beneficiaire=None
        self.assertIsNone(AGIDA_PROPERTIES['beneficiaire.identite'].resolve(source))

    def test_spoken_name_does_not_fallback_and_delai_keeps_zero(self):
        self.assertEqual(AGIDA_PROPERTIES['dossier.nom_parlant'].resolve(self.source(parlant=' Projet test ')),'Projet test')
        self.assertIsNone(AGIDA_PROPERTIES['dossier.nom_parlant'].resolve(self.source(parlant=' ')))
        for value in (None,0,30):
            self.assertEqual(AGIDA_PROPERTIES['demarche.delai_minimal_instruction'].resolve(self.source(delai=value)),value)

    def test_balises_and_tracking_use_the_same_values_and_descriptions(self):
        source=self.source(organisation='Association',parlant='Projet',delai=30)
        codes={'beneficiaire.identite':'Association','dossier.nom_parlant':'Projet','demarche.delai_minimal_instruction':30}
        for code,expected in codes.items():
            balise=NS(code='test',mode='CONNUE',source='AGIDA',source_propriete=code,type='INTEGER' if isinstance(expected,int) else 'TEXT')
            self.assertEqual(resolve_catalogue_source(balise,source),expected)
            self.assertTrue(PROPERTY_DESCRIPTIONS[code])
        with patch('document_generation.services.tracking.configuration.ResolutionSource',return_value=source):
            values,errors=resolve_values(source.dossier,{code:code for code in codes})
        self.assertEqual(values,codes)
        self.assertEqual(errors,{})

    def test_decision_format_for_balises_and_tags(self):
        code='dossier.format_decision'
        for value in ('Autorisation','Avis simple','Avis conforme',None,''):
            source=self.source();source.dossier.id_demarche.format_decision=value
            expected=value or None
            balise=NS(code='format',mode='CONNUE',source='AGIDA',source_propriete=code,type='TEXT')
            self.assertEqual(resolve_catalogue_source(balise,source),expected)
            with patch('document_generation.services.tracking.configuration.ResolutionSource',return_value=source):
                self.assertEqual(resolve_values(source.dossier,{'format':code}),({'format':expected},{}))
        source.dossier.id_demarche=None
        self.assertIsNone(AGIDA_PROPERTIES[code].resolve(source))
        self.assertEqual(AGIDA_PROPERTIES[code].category,'Dossier')
        self.assertTrue(PROPERTY_DESCRIPTIONS[code])

    def test_short_demarche_name_for_balises_and_tags(self):
        code='demarche.nom_raccourci'
        for value,expected in [(' Drone - Prise de vue ','Drone - Prise de vue'),(None,None),('',None),('   ',None)]:
            source=self.source();source.dossier.id_demarche.type=value
            balise=NS(code='nom',mode='CONNUE',source='AGIDA',source_propriete=code,type='TEXT')
            self.assertEqual(resolve_catalogue_source(balise,source),expected)
            with patch('document_generation.services.tracking.configuration.ResolutionSource',return_value=source):
                self.assertEqual(resolve_values(source.dossier,{'nom':code}),({'nom':expected},{}))
        source.dossier.id_demarche=None
        self.assertIsNone(AGIDA_PROPERTIES[code].resolve(source))
        self.assertEqual(AGIDA_PROPERTIES[code].category,'Démarche')
        self.assertTrue(PROPERTY_DESCRIPTIONS[code])

    def test_document_number_is_explicitly_reserved_to_manual_generation(self):
        self.assertTrue(all(p.tag_compatible for code,p in AGIDA_PROPERTIES.items() if code!='document.numero'))
        self.assertFalse(AGIDA_PROPERTIES['document.numero'].tag_compatible)
        with self.assertRaises(ValidationError):
            validate_sources({'test':'document.numero'})

    @override_settings(ENVIRONMENT='dev')
    def test_tags_menu_includes_shared_descriptions_and_demarche_category(self):
        from backoffice.views import tags
        request=RequestFactory().get('/back-office/documents/tags/')
        request.user=NS(is_authenticated=True,is_superuser=True)
        with patch.object(tags.DocumentTag,'objects') as manager, patch.object(tags.Demarche,'objects'):
            manager.all.return_value=[]
            response=tags.catalogue(request)
        infos={item['code']:item for item in json.loads(response.content)['informations_agida']}
        self.assertNotIn('document.numero',infos)
        for code in ('beneficiaire.identite','dossier.nom_parlant','demarche.delai_minimal_instruction','demarche.nom_raccourci'):
            self.assertEqual(infos[code]['description'],PROPERTY_DESCRIPTIONS[code])
        self.assertEqual(infos['demarche.delai_minimal_instruction']['categorie'],'Démarche')
