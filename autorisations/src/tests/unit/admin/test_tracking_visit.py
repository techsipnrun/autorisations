from contextlib import nullcontext
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase
from django.utils import timezone
from document_generation.services import tracking_visit as visit


class TrackingVisitTests(SimpleTestCase):
    def test_disabled_feature_hides_instruction_block_without_database_query(self):
        from document_generation.services import tracking_display
        with patch.object(tracking_display, 'enabled', return_value=False), \
             patch.object(tracking_display.FicheSuivi, 'objects') as manager:
            self.assertEqual(tracking_display.tracking_context(SimpleNamespace(pk=1, id_etape_dossier=SimpleNamespace(est_archivage=False))), {})
            self.assertEqual(manager.mock_calls, [])

    def test_disabled_feature_skips_visit_without_database_query(self):
        with patch.object(visit, 'enabled', return_value=False), \
             patch.object(visit.Dossier, 'objects') as manager:
            visit.refresh_on_visit(34865338)
            self.assertEqual(manager.mock_calls, [])
    def check(self, row, dossier=True, stage='En instruction'):
        with patch.object(visit, 'enabled', return_value=True), \
             patch.object(visit.transaction, 'atomic', side_effect=lambda: nullcontext()), \
             patch.object(visit.transaction, 'on_commit') as commit, \
             patch.object(visit.Dossier, 'objects') as dossiers, \
             patch.object(visit.FicheSuivi, 'objects') as fiches, \
             patch.object(visit, 'request_sync') as request:
            dossiers.filter.return_value.first.return_value = SimpleNamespace(pk=1,
                id_etape_dossier=SimpleNamespace(etape=stage)) if dossier else None
            fiches.select_for_update.return_value.filter.return_value.first.return_value = row
            visit.refresh_on_visit(34865338)
            self.assertEqual(dossiers.filter.call_args.kwargs['id_etape_dossier__est_archivage'], False)
            return commit, request

    def row(self, **kw):
        values = dict(etat_cycle='actif', statut='synchronise', reserve_jusqua=None,
            id_document_signe_id=None, id_generation_id=1,
            id_generation=SimpleNamespace(id_document=SimpleNamespace(titre='fiche.docx')),
            derniere_reussite=timezone.now()-timedelta(minutes=6),
            prochaine_tentative=timezone.now()-timedelta(minutes=1))
        return SimpleNamespace(**(values | kw))

    def test_old_fiche_is_enqueued_and_started_after_commit(self):
        commit, request = self.check(self.row())
        request.assert_called_once_with(1, existing_only=True)
        commit.assert_called_once()

    def test_visit_only_creates_missing_fiche_in_reception_or_preinstruction(self):
        for stage in ('À affecter', 'En pré-instruction', 'En instruction',
                      'En attente de compléments', 'En attente de signature'):
            with self.subTest(stage=stage):
                commit, request = self.check(None, stage=stage)
                if stage in ('À affecter', 'En pré-instruction'):
                    request.assert_called_once_with(1)
                    commit.assert_called_once()
                else:
                    request.assert_not_called()
                    commit.assert_not_called()

    def test_recent_success_does_not_launch(self):
        commit, request = self.check(self.row(derniere_reussite=timezone.now()))
        commit.assert_not_called()
        request.assert_not_called()

    def test_success_four_minutes_ago_launches(self):
        commit, request = self.check(self.row(derniere_reussite=timezone.now()-timedelta(minutes=4)))
        request.assert_called_once_with(1, existing_only=True)
        commit.assert_called_once()

    def test_success_two_minutes_ago_launches(self):
        commit, request = self.check(self.row(derniere_reussite=timezone.now()-timedelta(minutes=2)))
        commit.assert_called_once()
        request.assert_called_once_with(1, existing_only=True)

    def test_success_thirty_seconds_ago_does_not_launch(self):
        commit, request = self.check(self.row(derniere_reussite=timezone.now()-timedelta(seconds=30)))
        commit.assert_not_called()
        request.assert_not_called()

    def test_active_pdf_does_not_launch(self):
        row = self.row(id_generation=SimpleNamespace(id_document=SimpleNamespace(titre='fiche.pdf')))
        commit, request = self.check(row)
        commit.assert_not_called()
        request.assert_not_called()

    def test_archive_is_excluded(self):
        commit, request = self.check(None, dossier=False)
        commit.assert_not_called()
        request.assert_not_called()

    def test_signed_cycle_is_not_requeued(self):
        commit, request = self.check(self.row(etat_cycle='signe'))
        commit.assert_not_called()
        request.assert_not_called()

    def test_locked_retry_deadline_is_respected(self):
        commit, request = self.check(self.row(statut='en_attente', prochaine_tentative=timezone.now()+timedelta(minutes=3)))
        commit.assert_not_called()
        request.assert_not_called()

    def test_review_is_not_unblocked(self):
        commit, request = self.check(self.row(statut='a_verifier'))
        commit.assert_not_called()

    def test_expired_reservation_can_be_retried(self):
        commit, request = self.check(self.row(statut='en_cours', reserve_jusqua=timezone.now()-timedelta(minutes=1)))
        commit.assert_called_once()
        request.assert_not_called()

    def test_periodic_endpoint_does_not_refresh_pdf_or_archived_dossier(self):
        from django.test import RequestFactory
        from document_generation import tracking_views
        request = RequestFactory().get('/')
        request.user = SimpleNamespace(is_authenticated=True)
        for archived, filename in ((False, 'fiche.pdf'), (True, 'fiche.docx'), (False, 'fiche.docx')):
            with self.subTest(archived=archived, filename=filename), \
                 patch.object(tracking_views, 'enabled', return_value=True), \
                 patch('document_generation.views._dossier_context', return_value=SimpleNamespace(
                     id_etape_dossier=SimpleNamespace(est_archivage=archived))), \
                 patch.object(tracking_views.FicheSuivi, 'objects') as fiches, \
                 patch('document_generation.services.tracking.availability.file_state',return_value='available'), \
                 patch.object(visit, 'refresh_on_visit') as refresh:
                fiches.select_related.return_value.filter.return_value.first.return_value = self.row(
                    id_generation=SimpleNamespace(id_document=SimpleNamespace(titre=filename)),empreinte_fichier='test')
                response = tracking_views.check_refresh(request, 34865338)
                self.assertEqual(response.status_code, 200)
                if not archived and filename.endswith('.docx'):
                    refresh.assert_called_once_with(34865338)
                else:
                    refresh.assert_not_called()

    def test_new_cycle_without_document_has_pending_placeholder(self):
        from document_generation.services import tracking_display as display
        fiche = self.row(id_generation_id=None)
        fiche.id_dossier = SimpleNamespace(id_etape_dossier=SimpleNamespace(est_archivage=False))
        with patch.object(display, 'enabled', return_value=True), \
             patch.object(display.transaction, 'atomic', side_effect=lambda: nullcontext()), \
             patch.object(display.FicheSuivi, 'objects') as fiches:
            fiches.select_related.return_value.filter.return_value.first.return_value = fiche
            self.assertEqual(display.tracking_context(SimpleNamespace(pk=1, id_etape_dossier=SimpleNamespace(est_archivage=False))), {'fiche_suivi_pending': True})
