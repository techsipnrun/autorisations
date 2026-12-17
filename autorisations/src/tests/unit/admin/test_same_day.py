from django.test import SimpleTestCase, override_settings
from document_generation.services.sources.same_day import same_day
from types import SimpleNamespace as NS
from unittest.mock import patch
from django.core.exceptions import ValidationError


@override_settings(TIME_ZONE='Indian/Reunion', USE_TZ=True)
class SameDayTests(SimpleTestCase):
    def test_same_day_ignores_hours(self):
        self.assertTrue(same_day('2026-12-17T08:30:00','2026-12-17T23:59:00'))
        self.assertFalse(same_day('2026-12-17','2026-12-18'))

    def test_missing_does_not_mean_no(self):
        self.assertIsNone(same_day('', '2026-12-17'))
        self.assertIsNone(same_day('2026-12-17',None))

    def test_utc_is_compared_in_application_timezone(self):
        self.assertTrue(same_day('2026-12-17T21:00:00Z','2026-12-18T07:00:00+04:00'))
        self.assertFalse(same_day('2026-12-17T19:00:00Z','2026-12-17T21:00:00Z'))

    def test_bad_values_are_not_silently_false(self):
        with self.assertRaises(ValueError):same_day('not a date','2026-12-17')

    def test_mapping_requires_two_date_fields_from_same_demarche(self):
        from backoffice.views.balises import valider_sources
        first=NS(id_demarche_id=14,id_champ_type=NS(type='DatetimeChamp'))
        second=NS(id_demarche_id=14,id_champ_type=NS(type='DateChamp'))
        with patch('backoffice.views.balises.Champ.objects.filter') as fields, \
             patch('backoffice.views.balises.Champ.objects.select_related') as other:
            fields.return_value.in_bulk.return_value={42:first}
            other.return_value.filter.return_value.first.return_value=second
            raw='[{"id_demarche":14,"id_champ":42,"id_champ_secondaire":43}]'
            self.assertEqual(valider_sources(raw,'CALCULEE','BOOLEAN'),[(14,42)])
            with self.assertRaises(ValidationError):valider_sources(raw,'CALCULEE','TEXT')
            other.return_value.filter.return_value.first.return_value=None
            with self.assertRaises(ValidationError):valider_sources(raw,'CALCULEE','BOOLEAN')
