"""Exécuter le SQL ORM sur des données locales, sans connexion à PostgreSQL."""
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch
from django.test import SimpleTestCase
from django.core.exceptions import EmptyResultSet
from instruction.utils.avis_attention import avis_a_traiter
from instruction.views.views import mes_avis_action_a_faire
from autorisations.models.models_avis import Avis


class AvisAttentionTests(SimpleTestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        for schema in ('avis', 'instruction', 'utilisateurs'):
            self.db.execute(f"ATTACH DATABASE ':memory:' AS {schema}")
        for ddl in (
            'CREATE TABLE utilisateurs.instructeur (id INTEGER PRIMARY KEY, email TEXT)',
            'CREATE TABLE utilisateurs.contact_externe (id INTEGER PRIMARY KEY, email TEXT, raison_sociale TEXT, organisation TEXT)',
            'CREATE TABLE avis.expert (id INTEGER PRIMARY KEY, est_interne BOOLEAN, id_instructeur INTEGER, id_contact_externe INTEGER)',
            'CREATE TABLE avis.avis (id INTEGER PRIMARY KEY, id_expert INTEGER, id_instructeur INTEGER, statut TEXT, reponse TEXT, publie_au_raa BOOLEAN)',
            'CREATE TABLE instruction.message (id INTEGER PRIMARY KEY, id_avis INTEGER, lu BOOLEAN, email_emetteur TEXT)',
        ):
            self.db.execute(ddl)
        self.db.executemany('INSERT INTO utilisateurs.instructeur VALUES (?,?)', [(1,'user@test'), (2,'expert@test')])
        self.db.executemany('INSERT INTO utilisateurs.contact_externe VALUES (?,?,?,?)', [
            (1,'external@test',None,None), (2,'cs@test','Conseil Scientifique',None),
            (3,'cs2@test',None,'Conseil Scientifique')])
        self.db.executemany('INSERT INTO avis.expert VALUES (?,?,?,?)', [(1,True,1,None),(2,True,2,None),(3,False,None,1),(4,False,None,2),(5,False,None,3)])

    def avis(self, pk, expert=1, demandeur=2, reponse=None, statut='Envoyé', publie=False):
        self.db.execute('INSERT INTO avis.avis VALUES (?,?,?,?,?,?)', (pk,expert,demandeur,statut,reponse,publie))

    def message(self, avis, sender, lu=False):
        self.db.execute('INSERT INTO instruction.message(id_avis,lu,email_emetteur) VALUES (?,?,?)', (avis,lu,sender))

    def ids(self, instructeur=1, expert=1, email='user@test', publication=False):
        query=avis_a_traiter(instructeur,expert,email,publication).order_by('pk').values_list('pk',flat=True)
        try:
            sql,params=query.query.sql_with_params()
        except EmptyResultSet:
            return []
        return [row[0] for row in self.db.execute(sql.replace('%s','?'),params)]

    def test_expert_pending_and_answered_with_external_unread_messages(self):
        self.avis(1)
        self.avis(2,reponse='Favorable');self.message(2,'user@test')
        self.avis(3,reponse='Favorable');self.message(3,'someone@test')
        self.avis(4,reponse='Favorable');self.message(4,'someone@test',lu=True)
        self.avis(5,statut='Brouillon');self.message(5,'someone@test')
        self.assertEqual(self.ids(),[1,3])

    def test_requester_only_counts_messages_from_the_correct_expert(self):
        for pk,expert in ((1,2),(2,3),(3,2),(4,3)):
            self.avis(pk,expert=expert,demandeur=1)
        self.message(1,'expert@test');self.message(2,'external@test')
        self.message(3,'external@test');self.message(4,'external@test',lu=True)
        self.assertEqual(self.ids(),[1,2])

    def test_overlap_and_multiple_messages_count_each_avis_once(self):
        self.avis(1,demandeur=1)
        self.message(1,'user@test');self.message(1,'user@test');self.message(1,'other@test')
        self.assertEqual(self.ids(),[1])

    def test_publication_cs_keeps_existing_rule_independent_of_sent_status(self):
        self.avis(1,expert=4,reponse=Avis.Reponse.FAVORABLE,statut='Brouillon')
        self.avis(2,expert=5,reponse=Avis.Reponse.FAVORABLE_SOUS_RESERVE,publie=None)
        self.avis(3,expert=4,reponse=Avis.Reponse.FAVORABLE,publie=True)
        self.avis(4,expert=3,reponse=Avis.Reponse.FAVORABLE)
        self.assertEqual(self.ids(publication=True),[1,2])
        self.assertEqual(self.ids(publication=False),[])

    def test_external_expert_and_unrelated_user(self):
        self.avis(1,expert=3)
        self.assertEqual(self.ids(instructeur=None,expert=3,email='external@test'),[1])
        self.assertEqual(self.ids(instructeur=None,expert=None),[])

    def test_unauthenticated_context_does_not_query(self):
        with patch('instruction.views.views.Instructeur.objects') as objects:
            self.assertEqual(mes_avis_action_a_faire(SimpleNamespace(user=SimpleNamespace(is_authenticated=False))),{})
            objects.filter.assert_not_called()

    def test_many_avis_are_selected_with_one_query(self):
        for pk in range(1, 101):
            self.avis(pk,expert=2,demandeur=1)
            self.message(pk,'expert@test')
        queries=[]
        self.db.set_trace_callback(queries.append)
        self.assertEqual(self.ids(),list(range(1,101)))
        self.assertEqual(len([sql for sql in queries if sql.lstrip().upper().startswith('SELECT')]),1)
