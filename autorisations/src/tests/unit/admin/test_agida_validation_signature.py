from types import SimpleNamespace as NS
from unittest.mock import patch

from django.test import SimpleTestCase
from document_generation.services.sources import providers as p
from document_generation.services.sources.catalogue_sources import AGIDA_PROPERTIES, resolve_catalogue_source
from document_generation.services.tracking.configuration import resolve_values, source_type


class SignatureValidationInformationTests(SimpleTestCase):
    def source(self, step, archived=False):
        return NS(dossier=NS(pk=1,id_etape_dossier=NS(etape=step,est_archivage=archived)))

    def test_earlier_steps_never_expose_old_validation(self):
        for step in ('En instruction','À valider avant signature','En réception','Avis à envoyer'):
            with self.subTest(step=step), patch.object(p.DossierAction.objects,'filter') as query:
                self.assertIsNone(p.dossier_valide_avant_signature(self.source(step)))
                query.assert_not_called()

    def test_only_effective_validation_after_last_regression_returns_yes(self):
        for step,archived in [('En relecture qualité',False),('En attente de signature',False),
            ('Acte à envoyer',False),('À publier au RAA',False),('Accepté',True)]:
            for action in (None,'Passage en instruction','Repassage en instruction','Envoyé pour validation','Validé avant signature'):
                with self.subTest(step=step,action=action), patch.object(p.DossierAction.objects,'filter') as query:
                    query.return_value.order_by.return_value.values_list.return_value.first.return_value=action
                    self.assertIs(p.dossier_valide_avant_signature(self.source(step,archived)),
                                  True if action=='Validé avant signature' else None)
                    query.return_value.order_by.assert_called_once_with('-date','-pk')
                    self.assertNotIn("Validé avant demande d'avis",query.call_args.kwargs['id_action__action__in'])

    def test_shared_boolean_source_resolves_true_or_none_for_tags_and_balises(self):
        code='dossier.valide_avant_signature'
        self.assertEqual(source_type(code),'BOOLEAN')
        for action,expected in [('Validé avant signature',True),('Repassage en instruction',None)]:
            source=self.source('En attente de signature')
            balise=NS(code='test',mode='CONNUE',source='AGIDA',source_propriete=code,type='BOOLEAN')
            with patch.object(p.DossierAction.objects,'filter') as query, \
                 patch('document_generation.services.tracking.configuration.ResolutionSource',return_value=source):
                query.return_value.order_by.return_value.values_list.return_value.first.return_value=action
                self.assertIs(resolve_catalogue_source(balise,source),expected)
                values,errors=resolve_values(source.dossier,{'validation':code})
                self.assertIs(values['validation'],expected)
                self.assertEqual(errors,{})
