from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import patch

from django.test import SimpleTestCase
from document_generation.services.sources import providers as p
from document_generation.services.sources.catalogue_sources import AGIDA_PROPERTIES
from document_generation.services.tracking.configuration import source_type, resolve_values


class CescInformationTests(SimpleTestCase):
    def avis(self, pk=1, response=None, asked=None, replied=None):
        return NS(pk=pk, reponse=response, date_demande_avis=asked,
                  date_reponse_avis=replied, date_transmission_cs=None,
                  get_reponse_display=lambda:dict(p.Avis.Reponse.choices).get(response))

    def test_identification_accepts_full_name_or_acronym_only_for_external_experts(self):
        for field in ('raison_sociale','organisation'):
            for label in (' CESC ', 'Conseil Économique Social et Culturel', 'Conseil économique, social et culturel'):
                contact=NS(raison_sociale=None,organisation=None)
                setattr(contact,field,label)
                expert=NS(est_interne=False,id_contact_externe=contact)
                self.assertTrue(p.avis_est_cesc(NS(id_expert=expert)))
                expert.est_interne=True
                self.assertFalse(p.avis_est_cesc(NS(id_expert=expert)))
        self.assertFalse(p.avis_est_cesc(NS(id_expert=None)))
        contact=NS(raison_sociale='Conseil scientifique',organisation='Autre CESC instance')
        self.assertFalse(p.avis_est_cesc(NS(id_expert=NS(est_interne=False,id_contact_externe=contact))))

    def test_query_is_sent_only_and_includes_both_dossier_relations(self):
        source=p.ResolutionSource(NS(pk=1))
        with patch.object(p.Avis.objects,'filter') as query, patch.object(p,'avis_est_cesc',side_effect=[True,False]):
            query.return_value.select_related.return_value.distinct.return_value=['cesc','cs']
            self.assertEqual(source.avis_cesc_envoyes,['cesc'])
            self.assertEqual(query.call_args.kwargs,{'statut':'Envoyé'})
            self.assertEqual(len(query.call_args.args[0].children),2)

    def test_absence_and_null_dates_leave_cs_and_cesc_dates_empty(self):
        for notices in ([],[self.avis()]):
            source=NS(avis_cs_envoyes=notices,avis_cesc_envoyes=notices)
            self.assertIsNone(AGIDA_PROPERTIES['date.dernier_avis_cs'].resolve(source))
            self.assertIsNone(AGIDA_PROPERTIES['date.dernier_avis_cesc'].resolve(source))
            self.assertEqual(AGIDA_PROPERTIES['avis.cesc'].resolve(source),bool(notices))
            self.assertIsNone(AGIDA_PROPERTIES['avis.reponse_cesc'].resolve(source))

    def test_latest_usable_response_ignores_newer_unanswered_notice(self):
        first=datetime(2026,1,1,tzinfo=timezone.utc)
        last=datetime(2026,2,1,tzinfo=timezone.utc)
        source=NS(avis_cesc_envoyes=[self.avis(1,'favorable',first,first),
            self.avis(2,None,last),self.avis(3,'defavorable',first,last)])
        self.assertEqual(p.dernier_envoi_cesc(source),last)
        self.assertEqual(p.reponse_cesc(source),'Défavorable')
        self.assertEqual(source_type('avis.cesc'),'BOOLEAN')
        self.assertEqual(source_type('date.dernier_avis_cesc'),'DATE')

    def test_tracking_resolves_empty_cesc_information_without_errors(self):
        dossier=NS(pk=1)
        with patch('document_generation.services.tracking.configuration.ResolutionSource',
                   return_value=NS(avis_cesc_envoyes=[])):
            values,errors=resolve_values(dossier,{'date_cesc':'date.dernier_avis_cesc',
                'avis_cesc':'avis.cesc','reponse_cesc':'avis.reponse_cesc'})
        self.assertEqual(values,{'date_cesc':None,'avis_cesc':False,'reponse_cesc':None})
        self.assertEqual(errors,{})
