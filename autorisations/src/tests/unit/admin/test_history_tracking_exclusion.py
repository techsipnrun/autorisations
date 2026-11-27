from types import SimpleNamespace
from unittest.mock import patch

from django.db.models import Q
from django.test import SimpleTestCase, override_settings
from document_generation.services.history import history_queryset


class HistoryTrackingExclusionTests(SimpleTestCase):
    def test_tracking_excluded_before_recent_limit_whatever_feature_flag(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled), override_settings(FICHE_SUIVI_ENABLED=enabled), \
                 patch('document_generation.services.history.DocumentGeneration.objects') as manager:
                rows=manager.filter.return_value.exclude.return_value
                history_queryset(SimpleNamespace(pk=1))
                condition=manager.filter.return_value.exclude.call_args.args[0]
                self.assertEqual(condition,
                    Q(id_template__usage='fiche_suivi')
                    | Q(id_document__id_nature__nature__in=['Fiche de suivi','Fiche de suivi signée'])
                    | Q(fiche_suivi__isnull=False))
                rows.values.assert_called_once_with('pk')
                rows.values.return_value.__getitem__.assert_called_once_with(slice(None,50,None))
