from types import SimpleNamespace as NS
from unittest.mock import patch
from django.test import SimpleTestCase
from document_generation.services.sources import providers as p

class SignatureValidationInformationTests(SimpleTestCase):
    def source(self, step, archived=False):
        return NS(dossier=NS(pk=1,id_etape_dossier=NS(etape=step,est_archivage=archived)))

    def test_validation_depends_only_on_current_step(self):
        for step in ('En instruction','En réception','En pré-instruction','En attente de compléments'):
            self.assertIsNone(p.dossier_valide_avant_signature(self.source(step)))
        for step in ("À valider avant demande d'avis", "En attente réponse d'avis", "Avis à envoyer", "À valider avant signature", "En relecture qualité", "En attente de signature", "Acte à envoyer", "À publier au RAA"):
            self.assertIs(p.dossier_valide_avant_signature(self.source(step)),True)
        self.assertIs(p.dossier_valide_avant_signature(self.source('Accepté',True)),True)

    def test_shortcut_uses_signature_actor_and_ignores_previous_cycle(self):
        actor=NS(id_agent_autorisations=NS(prenom='Louis',nom='Calu'))
        def action(name): return NS(id_action=NS(action=name),id_instructeur=actor)
        with patch.object(p.DossierAction.objects,'filter') as query:
            history=query.return_value.select_related.return_value.order_by
            history.return_value=[action('Prêt à la signature'),action('Repassage en instruction'),action('Validé avant signature')]
            self.assertEqual(p.noms_instructeurs(self.source('Acte à envoyer'),valideur=True),'Louis CALU')
            history.return_value=[action('Repassage en instruction'),action('Prêt à la signature')]
            with patch.object(p.DossierValideur.objects,'filter') as assigned:
                assigned.return_value.select_related.return_value.order_by.return_value=[]
                self.assertIsNone(p.noms_instructeurs(self.source('Acte à envoyer'),valideur=True))
