from copy import deepcopy
from datetime import date, datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from autorisations.models.models_generation import DocumentTemplate, FicheSuivi
from document_generation.services import tracking_configuration as config
from document_generation.services.catalogue_sources import AgidaProperty, AVAILABLE_PROPERTIES
from document_generation.services.providers import date_reponse_cs, reponse_cs
from document_generation.services.tracking_analysis import analyze_tracking
from .test_tracking_sdt import package, control


class TrackingConfigurationTests(SimpleTestCase):
    def template(self, sources=None):
        return NS(sources_suivi=sources if sources is not None else {'dossier.numero': 'dossier.numero'})

    def test_defaults_cover_twelve_tags_and_confirmed_dates(self):
        config.validate_sources(config.DEFAULT_SOURCES)
        self.assertEqual(len(config.DEFAULT_SOURCES), 12)
        self.assertEqual(config.DEFAULT_SOURCES['dossier.date_reponse_avis_cs'], 'date.reponse_cs')
        self.assertNotIn('dossier.date_avis_cs', config.DEFAULT_SOURCES)
        config.validate_sources({'dossier.date_avis_cs': 'date.dernier_avis_cs',
                                 'dossier.date_reponse_avis_cs': 'date.reponse_cs'})
        self.assertEqual(config.DEFAULT_SOURCES['dossier.date_passage_instruction'], 'date.premier_passage_instruction')
        self.assertTrue(all(tag == tag.strip() for tag in config.DEFAULT_SOURCES))

    def test_mapping_rejects_unknown_source_and_bad_tags(self):
        for sources in ([], None, {'dossier.numero ': 'dossier.numero'}, {'test': 'not.allowed'}, {'test': []}):
            with self.subTest(sources=sources), self.assertRaises(ValidationError):
                config.validate_sources(sources)

    def test_duplicate_tags_are_grouped_and_each_occurrence_is_reported(self):
        data = package(control(1, 'dossier.numero') + control(2, 'dossier.numero'), control(1, 'dossier.numero'))
        report = analyze_tracking(self.template(), data)
        self.assertTrue(report.valide, report.erreurs)
        self.assertEqual(len(report.controles), 3)
        self.assertEqual(len(report.balises), 1)
        self.assertEqual(len(report.balises[0]['occurrences']), 3)
        self.assertEqual(report.as_dict()['moteur'], 'sdt')

    def test_missing_source_and_type_mismatch_are_reported(self):
        data = package(control(1, 'jour', extra='<w:date><w:dateFormat w:val="dd/MM/yy"/></w:date>'))
        no_source = analyze_tracking(self.template({}), data)
        self.assertFalse(no_source.valide)
        incompatible = analyze_tracking(self.template({'jour': 'dossier.numero'}), data)
        self.assertTrue(any('incompatible' in e for e in incompatible.erreurs))
        good = analyze_tracking(self.template({'jour': 'date.reception_dossier'}), data)
        self.assertTrue(good.valide, good.erreurs)

    def test_bad_identity_and_removable_controls_fail_validation(self):
        for data in (package(control(1, 'dossier.numero') * 2),
                     package(control(1, 'dossier.numero').replace('sdtLocked', 'unlocked')),
                     package(control(1, 'dossier.numero '))):
            with self.subTest(data=data):
                report = analyze_tracking(self.template(), data)
                self.assertFalse(report.valide)

    def test_invalid_docx_does_not_replace_last_complete_inventory(self):
        report = analyze_tracking(self.template(), b'broken')
        self.assertFalse(report.analyse_complete)
        self.assertFalse(report.valide)

    def test_empty_template_and_removed_mapping_are_signalled(self):
        report = analyze_tracking(self.template(), package(''))
        self.assertFalse(report.valide)
        self.assertTrue(report.avertissements)

    def test_complex_control_is_preserved_and_invalid(self):
        data = package(control(1, 'dossier.numero', '<w:ins><w:r><w:t>x</w:t></w:r></w:ins>'))
        self.assertFalse(analyze_tracking(self.template(), data).valide)

    def test_resolver_returns_native_dates_and_does_not_turn_errors_into_null(self):
        properties = {
            'test.date': AgidaProperty('date', '', 'Date', lambda s: '23/11/2026'),
            'test.null': AgidaProperty('vide', '', 'Dossier', lambda s: None),
            'test.error': AgidaProperty('erreur', '', 'Dossier', lambda s: 1 / 0),
        }
        with patch.dict(config.AGIDA_PROPERTIES, properties):
            values, errors = config.resolve_values(NS(pk=1), {'jour': 'test.date', 'vide': 'test.null', 'erreur': 'test.error'})
        self.assertEqual(values, {'jour': date(2026, 11, 23), 'vide': None})
        self.assertIn('erreur', errors)
        self.assertNotIn('erreur', values)

    def test_cs_answer_and_reply_date_use_same_notice_without_send_date_fallback(self):
        def avis(pk, answer, reply, sent):
            return NS(pk=pk, reponse=answer, date_reponse_avis=reply, date_transmission_cs=sent,
                      date_demande_avis=sent, get_reponse_display=lambda: answer)
        earlier = datetime(2026, 11, 1, tzinfo=timezone.utc)
        later = datetime(2026, 11, 20, tzinfo=timezone.utc)
        source = NS(avis_cs_envoyes=[avis(1, 'favorable', earlier, earlier),
            avis(2, 'defavorable', later, earlier), avis(3, None, None, later)])
        self.assertEqual(reponse_cs(source), 'defavorable')
        self.assertEqual(date_reponse_cs(source), later)
        source.avis_cs_envoyes = [avis(1, 'favorable', None, later)]
        self.assertIsNone(date_reponse_cs(source))
        self.assertIn('date.reponse_cs', AVAILABLE_PROPERTIES)

    def test_snapshot_is_independent_of_later_template_changes(self):
        template = NS(pk=1, nom='Fiche', chemin_relatif='fiche.docx', sources_suivi=deepcopy(config.DEFAULT_SOURCES),
            destination_relative='{dossier.emplacement}/Work/', nom_fichier='fiche.docx',
            rapport_validation={'controles': [{'id': '1', 'tag': 'dossier.numero'}]})
        snapshot = config.template_snapshot(template, b'source')
        template.sources_suivi.clear()
        template.rapport_validation['controles'][0]['tag'] = 'autre'
        self.assertEqual(len(snapshot['sources']), 12)
        self.assertEqual(snapshot['controles'][0]['tag'], 'dossier.numero')

    def test_specific_template_wins_global_and_ambiguity_is_rejected(self):
        def template(name, demarches):
            item = NS(nom=name, rapport_validation={'valide': True}, erreurs_configuration=lambda: {})
            item.demarches = NS(all=lambda: [NS(pk=pk) for pk in demarches])
            return item
        specific, global_template = template('specific', [9]), template('global', [])
        with patch.object(DocumentTemplate.objects, 'filter') as query:
            candidates = query.return_value.filter.return_value.prefetch_related.return_value.distinct
            candidates.return_value = [specific, global_template]
            self.assertIs(config.choose_template(NS(id_demarche_id=9)), specific)
            candidates.return_value = [specific, template('other', [9]), global_template]
            with self.assertRaises(ValueError):
                config.choose_template(NS(id_demarche_id=9))
            candidates.return_value = []
            self.assertIsNone(config.choose_template(NS(id_demarche_id=9)))

    def test_template_usage_defaults_and_configuration(self):
        template = DocumentTemplate(nom='classique')
        self.assertEqual(template.usage, 'classique')
        template.usage = 'fiche_suivi'
        self.assertIn('id_nature', template.erreurs_suivi())
        self.assertIn('destination_relative', template.erreurs_suivi())
        template.id_nature_id = 1
        template._state.fields_cache['id_nature'] = NS(nature='Fiche de suivi', est_acte=False)
        template.destination_relative = '{dossier.emplacement}/Work/'
        template.nom_fichier = 'Fiche_{dossier.numero}.docx'
        self.assertFalse(template.erreurs_suivi())
        template.nom_fichier = '{document.numero}.docx'
        self.assertIn('nom_fichier', template.erreurs_suivi())
        self.assertTrue(FicheSuivi._meta.get_field('id_dossier').unique)
        self.assertFalse(FicheSuivi._meta.managed)
