from contextlib import nullcontext
import json
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
from django.test import SimpleTestCase, RequestFactory, override_settings
from django.http import Http404
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import ProgrammingError
from backoffice.views import balises
from autorisations.models.models_generation import Balise


@override_settings(ENVIRONMENT='dev')
class BackofficeBalisesTests(SimpleTestCase):
    def test_absent_definition_delete_rejects_global_or_still_detected(self):
        for owner,codes,complete in [(None,[],True),(7,['projet.commune'],True),(7,[],False)]:
            definition=Balise(id=11,code='projet.commune',source='MANUELLE',id_template_id=owner)
            template=SimpleNamespace(pk=7,rapport_validation={'analyse_complete':complete,'balises':[{'code':code} for code in codes]})
            request=self.request(post=True);request.POST=request.POST.copy();request.POST['template_absent']='7'
            with self.subTest(owner=owner,codes=codes,complete=complete),patch('backoffice.views.balises.transaction.atomic',return_value=nullcontext()),patch(
                'backoffice.views.balises.get_object_or_404',side_effect=[definition,template]),patch(
                'backoffice.views.balises.Balise.objects.select_for_update'),patch(
                'backoffice.views.balises.DocumentTemplate.objects.select_for_update'),patch.object(definition,'delete') as delete:
                response=balises.supprimer(request,11)
            self.assertEqual(response.status_code,409)
            delete.assert_not_called()

    def test_code_conflict_returns_precise_balise_and_template_references(self):
        conflict=SimpleNamespace(pk=17,code='projet.commune',libelle='Commune',source='MANUELLE',
            id_template_id=9,id_template=SimpleNamespace(nom='Arrêté de test'))
        with patch('backoffice.views.balises.transaction.atomic',return_value=nullcontext()), patch(
            'backoffice.views.balises.BaliseConfigurationForm') as form:
            form.return_value.is_valid.return_value=False
            form.return_value.errors.as_data.return_value={'code':[ValidationError('Conflit',code='scope_conflict')]}
            form.return_value.errors.get_json_data.return_value={'code':[{'message':'Conflit','code':'scope_conflict'}]}
            form.return_value.instance.conflits_code.return_value.select_related.return_value.order_by.return_value=[conflict]
            response=balises.enregistrer(self.request(post=True))
        self.assertEqual(response.status_code,400)
        result=json.loads(response.content)['conflits_balises']
        self.assertEqual(result[0]['id'],17)
        self.assertEqual(result[0]['template_id'],9)
        self.assertEqual(result[0]['template_nom'],'Arrêté de test')
        form.return_value.save.assert_not_called()

    def test_usages_incluent_balises_du_rapport_partiel(self):
        template=SimpleNamespace(balises_detectees=MagicMock(),rapport_validation={
            'analyse_complete':False,'balises':[{'code':'dossier.petitionnaire'},{'code':'dossier.numero'}]})
        template.balises_detectees.all.return_value=[SimpleNamespace(code='dossier.numero')]
        self.assertEqual(balises.codes_utilises(template),['dossier.numero','dossier.petitionnaire'])

    def test_suppression_conserve_detections_et_invalide_templates(self):
        definition=Balise(id=11,code='projet.commune',source='MANUELLE',id_template_id=7)
        with patch('backoffice.views.balises.transaction.atomic',return_value=nullcontext()), patch(
            'backoffice.views.balises.get_object_or_404',return_value=definition), patch(
            'backoffice.views.balises.Balise.objects.select_for_update'), patch(
            'backoffice.views.balises.TemplateBalise.objects.filter') as used, patch(
            'backoffice.views.balises.DocumentTemplate.objects.filter') as templates, patch.object(definition,'delete') as delete:
            used.return_value.filter.return_value.values_list.return_value.distinct.return_value=[7]
            response=balises.supprimer(self.request(post=True),11)
        self.assertEqual(response.status_code,200)
        used.return_value.filter.assert_called_once_with(id_template_id=7)
        used.return_value.update.assert_called_once_with(id_balise=None)
        templates.assert_any_call(pk__in=[7])
        templates.return_value.update.assert_called_once_with(rapport_validation=None,date_verification=None)
        delete.assert_called_once()
        self.assertEqual(json.loads(response.content)['templates_concernes'],1)

    def request(self, post=False, admin=True, data=None):
        request = RequestFactory().post('/',data or {}) if post else RequestFactory().get('/')
        request.user = SimpleNamespace(is_authenticated=True, is_superuser=admin)
        return request

    def test_acces_admin_dev_seulement(self):
        for view, args in [(balises.catalogue,()),(balises.champs,(14,))]:
            with self.assertRaises(PermissionDenied):
                view(self.request(admin=False),*args)
        with self.assertRaises(PermissionDenied):
            balises.enregistrer(self.request(post=True,admin=False))

    def test_ecritures_refusees_en_get(self):
        self.assertEqual(balises.enregistrer(self.request()).status_code,405)

    def test_schema_absent_message_propre(self):
        with patch('backoffice.views.balises.Balise.objects.prefetch_related',side_effect=ProgrammingError):
            response = balises.catalogue(self.request())
        self.assertEqual(response.status_code,503)
        self.assertIn('0021',json.loads(response.content)['erreur'])

    def test_commune_non_proposee_comme_information_agida(self):
        with patch('backoffice.views.balises.DocumentTemplate.objects.prefetch_related') as templates, patch('backoffice.views.balises.Balise.objects.prefetch_related',return_value=[]),patch(
            'backoffice.views.balises.Demarche.objects.exclude') as demarches:
            demarches.return_value.exclude.return_value.order_by.return_value=[]
            templates.return_value.order_by.return_value=[]
            result=json.loads(balises.catalogue(self.request()).content)
        codes={item['code'] for item in result['proprietes']}
        self.assertNotIn('dossier.commune',codes)
        self.assertIn('dossier.numero',codes)

    def test_sources_choisies_par_id_demarche_et_champ(self):
        with patch('backoffice.views.balises.Champ.objects.filter') as fields:
            fields.return_value.in_bulk.return_value = {42:SimpleNamespace(id_demarche_id=14)}
            self.assertEqual(balises.valider_sources('[{"id_demarche":14,"id_champ":42}]','FORMULAIRE'),[(14,42)])
            fields.return_value.in_bulk.return_value = {42:SimpleNamespace(id_demarche_id=14,
                id_champ_type_id=1, id_champ_type=SimpleNamespace(type='DatetimeChamp'), nom='Début activité')}
            with self.assertRaisesMessage(ValidationError, 'incompatible'):
                balises.valider_sources('[{"id_demarche":14,"id_champ":42}]','FORMULAIRE','DATE')
            self.assertEqual(balises.valider_sources('[{"id_demarche":14,"id_champ":42}]','FORMULAIRE','TEXT'),[(14,42)])
            with self.assertRaises(ValidationError):
                balises.valider_sources('[{"id_demarche":15,"id_champ":42}]','FORMULAIRE')
        for value in ('[]','{}','[{"id_demarche":14,"id_champ":true}]',
                      '[{"id_demarche":14,"id_champ":42},{"id_demarche":14,"id_champ":42}]'):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                balises.valider_sources(value,'FORMULAIRE')

    def test_catalogue_expose_utilisations_des_balises_par_template(self):
        template = SimpleNamespace(pk=3, nom='Modèle Test', demarches=MagicMock(), balises_detectees=MagicMock())
        template.demarches.all.return_value = [SimpleNamespace(pk=14)]
        template.balises_detectees.all.return_value = [SimpleNamespace(code='projet.noms')]
        global_template = SimpleNamespace(pk=4, nom='Global', demarches=MagicMock(), balises_detectees=MagicMock())
        global_template.demarches.all.return_value = []
        global_template.balises_detectees.all.return_value = [SimpleNamespace(code='dossier.numero')]
        with patch('backoffice.views.balises.Balise.objects.prefetch_related', return_value=[]), patch(
            'backoffice.views.balises.DocumentTemplate.objects.prefetch_related'
        ) as templates, patch('backoffice.views.balises.Demarche.objects.exclude') as demarches:
            templates.return_value.order_by.return_value = [template, global_template]
            demarches.return_value.exclude.return_value.order_by.return_value = []
            result = json.loads(balises.catalogue(self.request()).content)
        self.assertEqual(result['templates'], [
            {'id': 3, 'nom': 'Modèle Test', 'demarche_ids': [14], 'balise_codes': ['projet.noms']},
            {'id': 4, 'nom': 'Global', 'demarche_ids': [], 'balise_codes': ['dossier.numero']},
        ])

    def test_formulaire_invalide_ne_sauvegarde_pas(self):
        with patch('backoffice.views.balises.transaction.atomic',return_value=nullcontext()),patch(
            'backoffice.views.balises.BaliseConfigurationForm') as form:
            form.return_value.is_valid.return_value=False
            form.return_value.errors.get_json_data.return_value={'code':[{'message':'Invalide'}]}
            response=balises.enregistrer(self.request(post=True))
        self.assertEqual(response.status_code,400)
        form.return_value.save.assert_not_called()

    def test_sauvegarde_invalide_et_reanalyse_les_templates_utilisant_le_code(self):
        definition=Balise(id=42,code='projet.commune',source='FORMULAIRE',id_template_id=1)
        with patch('backoffice.views.balises.transaction.atomic',return_value=nullcontext()),patch(
            'backoffice.views.balises.BaliseConfigurationForm') as form,patch('backoffice.views.balises.valider_sources',return_value=[(14,7)]),patch(
            'backoffice.views.balises.BaliseSourceChamp.objects.filter'),patch('backoffice.views.balises.BaliseSourceChamp.objects.bulk_create') as create,patch(
            'backoffice.views.balises.TemplateBalise.objects.filter') as used,patch('backoffice.views.balises.DocumentTemplate.objects.filter') as templates,patch(
            'document_generation.services.verification.TemplateVerificationService.verify') as verify,patch('backoffice.views.balises.Balise.objects.prefetch_related'),patch(
            'backoffice.views.balises.serialiser',return_value={'id':42}),patch.object(definition,'save'):
            form.return_value.is_valid.return_value=True
            form.return_value.cleaned_data={'source':'FORMULAIRE','type':'TEXT'}
            form.return_value.save.return_value=definition
            used.return_value.filter.return_value.values_list.return_value.distinct.return_value=[1]
            response=balises.enregistrer(self.request(post=True))
        self.assertEqual(response.status_code,200)
        used.assert_called_once_with(code='projet.commune')
        used.return_value.filter.assert_called_once_with(id_template_id=1)
        templates.return_value.update.assert_called_once_with(rapport_validation=None,date_verification=None)
        self.assertEqual([call.args[0] for call in verify.call_args_list],[1])
        self.assertEqual(create.call_args.args[0][0].id_champ_id,7)
