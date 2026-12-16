from types import SimpleNamespace as NS
from unittest.mock import Mock, patch
from django.test import RequestFactory, SimpleTestCase
from instruction.views import views


class GroupRemovalTests(SimpleTestCase):
    def request(self,kind):
        request=RequestFactory().post('/gestion_groupes/',{'action':'remove','type':kind,'groupe_id':'4','user_id':'2'})
        request.user=Mock(id=1,email='member@example.test',is_authenticated=True,is_superuser=False)
        request.user.groups.filter.return_value.exists.return_value=False
        request.user._instruction_group_names_cache=set()
        return request

    def test_group_member_can_remove_others_nonmember_cannot(self):
        for member in (True,False):
            with self.subTest(member=member),patch.object(views.Instructeur,'objects') as instructors,patch.object(views,'get_object_or_404') as get,patch.object(views,'messages'):
                request=self.request('groupe')
                instructors.filter.return_value.first.return_value=NS(id=10)
                group=Mock(name='group');group.user_set.filter.return_value.exists.return_value=member
                target=NS(id=2,username='target')
                get.side_effect=[group,target,target] if member else [group,target]
                response=views.gestion_groupes(request)
                self.assertEqual(response.status_code,302)
                if member:group.user_set.remove.assert_called_once_with(target)
                else:group.user_set.remove.assert_not_called()

    def test_instructor_group_member_can_remove_others_nonmember_cannot(self):
        for member in (True,False):
            with self.subTest(member=member),patch.object(views.Instructeur,'objects') as instructors,patch.object(views.GroupeinstructeurInstructeur,'objects') as memberships,patch.object(views,'get_object_or_404') as get,patch.object(views,'messages'):
                request=self.request('groupe_instructeur')
                instructors.filter.return_value.first.return_value=NS(id=10)
                get.side_effect=[NS(id=4,nom='Test'),NS(id=20)]
                memberships.filter.return_value.exists.return_value=member
                response=views.gestion_groupes(request)
                self.assertEqual(response.status_code,302)
                if member:memberships.filter.return_value.delete.assert_called_once()
                else:memberships.filter.return_value.delete.assert_not_called()

    def test_validant_membership_does_not_allow_removing_from_another_group(self):
        with patch.object(views.Instructeur,'objects') as instructors,patch.object(views,'get_object_or_404') as get,patch.object(views,'messages'):
            request=self.request('groupe');request.user.groups.filter.return_value.exists.return_value=True
            instructors.filter.return_value.first.return_value=NS(id=10)
            group=Mock();group.user_set.filter.return_value.exists.return_value=False
            get.side_effect=[group,NS(id=2)]
            views.gestion_groupes(request)
            group.user_set.remove.assert_not_called()
