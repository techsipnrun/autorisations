from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase, RequestFactory

from autorisations.models.models_instruction import Dossier
from instruction.templatetags import group_tags as rights
from instruction.views import views
from document_generation.services.tracking import signing


class ChefServiceTests(SimpleTestCase):
    def user(self, groups=()):
        return NS(is_authenticated=True,is_superuser=False,email='chef@example.test',id=1,
                  _instruction_group_names_cache=set(groups))

    def test_role_alone_does_not_grant_dossier_access(self):
        with patch.object(rights,'est_concerne_par_le_dossier',return_value=False):
            self.assertFalse(rights.chef_concerne(self.user(['Chef de service']),NS(pk=1)))
        with patch.object(rights,'est_concerne_par_le_dossier',return_value=True):
            self.assertFalse(rights.chef_concerne(self.user(),NS(pk=1)))
            self.assertTrue(rights.chef_concerne(self.user(['Chef de service']),NS(pk=1)))

    def test_possible_validator_is_concerned_only_for_matching_service(self):
        for service,expected in [('SPPN',True),('SAADD',False)]:
            dossier=Dossier(pk=1)
            dossier._state.fields_cache['id_demarche']=NS(service=service,type='Test')
            dossier.id_groupeinstructeur_id=None
            user=self.user(['Chef de service','Validant-e SPPN'])
            with patch.object(rights,'_instructeur_for_user',return_value=NS(pk=12)):
                from contextlib import ExitStack
                with ExitStack() as stack:
                    for model in (rights.DossierInstructeur,rights.DossierValideur,rights.DossierRelecteur,
                                  rights.DossierRelecteurQualite,rights.DossierSignataire,rights.DossierPublicationRAA,
                                  rights.DossierEnvoiActe,rights.DossierIntermediaireSignature):
                        query=stack.enter_context(patch.object(model.objects,'filter'))
                        query.return_value.exists.return_value=False
                    self.assertEqual(rights.est_concerne_par_le_dossier(user,dossier),expected)

    def test_chef_can_sign_both_roles_only_when_concerned(self):
        for role in ('instructeur','valideur'):
            for concerned in (True,False):
                user=self.user(['Chef de service'])
                with patch.object(rights,'est_concerne_par_le_dossier',return_value=concerned), \
                     patch.object(signing.Instructeur.objects,'filter') as people, \
                     patch.object(signing.ROLES[role].objects,'filter') as assigned, \
                     patch.object(signing,'raccourci_signature',return_value=False):
                    signer=NS(pk=12);people.return_value.first.return_value=signer
                    assigned.return_value.exists.return_value=False
                    if concerned:self.assertIs(signing.signer_for(NS(pk=1),user,role),signer)
                    else:
                        with self.assertRaises(PermissionDenied):signing.signer_for(NS(pk=1),user,role)

    def test_chef_can_change_stage_when_concerned(self):
        with patch.object(rights,'est_concerne_par_le_dossier',return_value=True):
            self.assertTrue(rights.est_autorise_a_changer_etape(self.user(['Chef de service']),NS(pk=1)))

    def test_chef_can_remove_other_user_from_unrelated_group(self):
        request=RequestFactory().post('/',{'action':'remove','type':'groupe','groupe_id':'4','user_id':'2'})
        request.user=self.user(['Chef de service'])
        request.user.groups=Mock()
        group=Mock();group.name='Autre';target=NS(id=2,username='autre')
        with patch.object(views.Instructeur.objects,'filter') as instructors, \
             patch.object(views,'get_object_or_404',side_effect=[group,target,target]),patch.object(views,'messages'):
            instructors.return_value.first.return_value=NS(id=12)
            views.gestion_groupes(request)
        group.user_set.remove.assert_called_once_with(target)

    def test_user_cannot_add_self_to_chef_group(self):
        request=RequestFactory().post('/',{'action':'add','type':'groupe','groupe_id':'4','user_id':'1'})
        request.user=self.user();request.user.groups=Mock()
        request.user.groups.filter.return_value.exists.return_value=True
        group=Mock();group.name='Chef de service'
        with patch.object(views.Instructeur.objects,'filter') as instructors, \
             patch.object(views,'get_object_or_404',side_effect=[group,request.user]),patch.object(views,'messages'):
            instructors.return_value.first.return_value=NS(id=12)
            views.gestion_groupes(request)
        group.user_set.add.assert_not_called()
