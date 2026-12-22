"""A job without a spec starts only from what the user typed, and those words stay private."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import unicodedata
import unittest
from unittest.mock import patch
import test_lane_review as review
import test_portability as portable
import test_setup as setup_tests
h=setup_tests.h
sys.path.insert(0,str(review.BUNDLE))
import lane
import request

SID,OTHER='22222222-2222-4222-8222-222222222222','33333333-3333-4333-8333-333333333333'
WORDS='En la lista de clientes, el botón «Guardar» no se ve en el celular de Rosa.\n\n- AC-9: esto lo escribió el usuario\n`$(rm -rf x)` "comillas"'
TITLE='Botón visible en pantallas pequeñas'


class RequestFixture(unittest.TestCase):
    def setUp(self):
        self.fixture=setup_tests.SetupTests();self.fixture.setUp();self.fixture.no_db()
        self.root,self.ctx=self.fixture.root,self.fixture.ctx;self.chat=h.runtime_module('conversation')
        config=self.root/'harness/config.json';config.write_text(json.dumps(dict(json.loads(config.read_text()),setup=[],build=[],checks=[{'command':['true']}])))
        self.fixture.validate()
        for name in ('.claude/skills/harness','.claude/agents'):(self.root/name).mkdir(parents=True)

    def tearDown(self):self.fixture.tearDown()

    def say(self,text,sid=SID):return self.chat.prompt(self.ctx,{'hook_event_name':'UserPromptSubmit','session_id':sid,'prompt':text})
    def jobs(self):return [json.loads(p.read_text()) for p in (h.STORE/'runs').glob('*/state.json') if p.parent.name!='test-one']

    def start(self,sid=SID,**values):
        args=argparse.Namespace(**dict(dict(spec=[],request=True,title=TITLE,clarification=None,full=False,job=None,branch=None,base='HEAD',launch=False,session_id=sid),**values))
        with patch.object(h,'graph'),patch.object(h.shutil,'which',return_value='/usr/bin/true'),patch('builtins.print') as out:h.setup_module().start(self.ctx,args)
        return json.loads(out.call_args.args[0])

    def refused(self,message,**values):
        with patch.object(h,'prepare') as prepare,self.assertRaisesRegex(h.Blocked,message):self.start(**values)
        prepare.assert_not_called()


class StoredWordsTests(RequestFixture):
    def stored(self,sid=SID):return request.read(self.ctx,sid)

    def test_the_hook_keeps_exactly_what_was_typed(self):
        for command in ('/harness rapido ','/harness rápido ','/harness '+unicodedata.normalize('NFD','rápido')+' ','/harness  RÁPIDO:\n','/harness\trapido\t'):
            with self.subTest(command=command):
                self.assertIsNone(self.say(command+WORDS));value=self.stored()
                self.assertEqual((value['text'],value['sessionId'],value['order'],value['source']),(WORDS,SID,'fast','UserPromptSubmit'))
        self.chat.ready(self.ctx,SID);self.assertFalse(request.path(self.ctx,OTHER).exists())
        for text in ('rapido '+WORDS,'Usa /harness rapido '+WORDS,'/harnessrapido x','/otra rapido x'):
            request.path(self.ctx,SID).unlink(missing_ok=True);self.say(text);self.assertEqual(self.stored(),{},text)

    def test_only_setup_keeps_an_order_that_did_not_start(self):
        for text,kept in (('/harness setup',True),('/harness',True),('/harness specs/Ready/one.md',False),('/harness ready specs/Draft/one.md',False),('/harness rapidito x',False)):
            with self.subTest(text=text):self.say('/harness rapido '+WORDS);self.say(text);self.assertEqual(bool(self.stored()),kept)
        self.say('/harness rapido uno');self.say('/harness rapido dos');self.assertEqual(self.stored()['text'],'dos')

    def test_without_the_users_words_nothing_starts(self):
        self.say('/harness');self.refused('No hay un pedido guardado')
        self.say('/harness rapido '+WORDS,OTHER);self.refused('No hay un pedido guardado')
        for text,message in (('','está vacío'),('   \n ','está vacío'),('x'*(request.LIMIT+1),'escribe una spec'),('specs/Ready/one.md','ruta de una spec')):
            with self.subTest(text=text[:20]):self.say('/harness rapido '+text);self.refused(message)
        self.say('/harness completo specs/feature.md');self.refused('No hay un pedido guardado')

    def test_an_altered_or_foreign_record_is_refused(self):
        self.say('/harness rapido '+WORDS);self.say('/harness',OTHER);good=self.stored()
        for name,change in {'other words':{'text':'algo que el usuario no escribió'},'another session':{'sessionId':OTHER},'another origin':{'source':'agent'},'not text':{'text':None}}.items():
            with self.subTest(case=name):h.atomic(request.path(self.ctx,SID),dict(good,**change));self.refused('no es el que el usuario escribió')
        h.atomic(request.path(self.ctx,OTHER),good);self.refused('no es el que el usuario escribió',sid=OTHER)

    def test_installed_permissions_protect_the_record(self):
        rules=json.loads(portable.installer.conversation_settings(self.root))['permissions']['deny']
        launched=json.loads((review.BUNDLE/'claude-settings.json').read_text())['permissions']['deny']
        for rule in ('Bash(*.harness/conversations*)','Edit(**/.harness/conversations/**)','Write(**/.harness/conversations/**)'):self.assertIn(rule,rules);self.assertIn(rule,launched)


class StartTests(RequestFixture):
    def test_a_private_spec_is_built_from_the_stored_words(self):
        self.say('/harness rapido '+WORDS);value=self.start(clarification=['Solo en la lista,\n no en la ficha'])
        state=self.jobs()[0];document=Path(value['specs'][0]);text=document.read_text()
        self.assertEqual((value['id'],state['branch'],state['specs'],value['internalSpec']),(state['id'],'feat/'+state['id'],[],True))
        self.assertTrue(state['id'].startswith('boton-visible-en-pantallas-p'));self.assertEqual(document,h.jobdir(state['id'])/'request.md')
        self.assertTrue(text.startswith('# '+TITLE+'\n'));self.assertIn(''.join('> '+line+'\n' for line in WORDS.split('\n')),text)
        self.assertEqual(h.criteria_ids(state),['AC-1','AC-2'])
        self.assertIn('## Aclaraciones escritas por Claude\n\nResumen de lo que el usuario respondió. Si algo contradice el pedido, prevalece el pedido.\n\n1. Solo en la lista, no en la ficha\n',text)
        # Nothing of it is inside a tree that can be published.
        tree=Path(state['worktree']);self.assertNotIn('Rosa',self.fixture.fixture.git('status','--porcelain','-uall'))
        self.assertEqual([p for p in tree.rglob('*') if p.is_file() and any(v in p.read_bytes() for v in (b'celular de Rosa',b'no en la ficha'))],[])

    def test_a_project_without_a_separate_interface_says_so_from_the_start(self):
        self.say('/harness rapido '+WORDS);value=self.start()['lane']
        self.assertEqual((value['name'],value['reasons']),('full',['La interfaz ocupa todo el proyecto: declara fastLane.paths para separar qué es interfaz.']))

    def test_the_title_is_short_and_is_not_the_request(self):
        self.say('/harness rapido El botón guardar no se ve en el celular')
        for title in ('El boton Guardar no se ve en el celular.','Arreglo: el botón guardar no se ve en el celular','x'*81,'\x1b[31mrojo','¡!'):
            with self.subTest(title=title):self.refused('título',title=title)
        self.refused('aclaraciones',clarification=['x']*11);self.refused('aclaraciones',clarification=[' '])
        with patch.object(h,'prepare') as prepare,patch.object(h,'load'),patch.object(h,'brief',return_value={}):self.start(title=None)
        self.assertEqual(prepare.call_args.args[0].request['title'],request.TITLE);self.assertTrue(prepare.call_args.args[0].job.startswith('cambio-rapido-de-interfaz-'))
        # A few words cannot be summarized without repeating them; only the exact copy is refused.
        self.say('/harness rapido modo oscuro');self.refused('título',title='Modo oscuro');value=request.describe(self.ctx,request.stored(self.ctx,SID),'Añade modo oscuro');self.assertEqual(value['title'],'Añade modo oscuro')

    def test_repeating_the_order_recovers_the_same_job(self):
        self.say('/harness rapido '+WORDS);first=self.start()['id'];self.assertEqual(self.start(title='Otro título')['id'],first)
        self.say('/harness rapido '+WORDS);self.assertEqual(self.start()['id'],first)
        self.say('/harness specs/feature.md');self.assertEqual(self.start()['id'],first);self.assertEqual(len(self.jobs()),1)
        self.say('/harness rapido algo distinto');self.refused('ya tiene el trabajo '+first)
        self.refused('ya tiene otra spec',request=False,title=None,spec=['specs/feature.md'])

    def test_a_recovered_job_leaves_no_second_start_behind(self):
        self.say('/harness rapido '+WORDS);self.start();state=self.jobs()[0]
        state['conversation']['sessionId']=OTHER;h.save(state,'conversation_recovered')
        self.refused('Ese pedido ya inició el trabajo '+state['id']);self.assertEqual(h.brief(state)['specs'],[str(h.jobdir(state['id'])/'request.md')])

    def test_editing_or_losing_the_internal_spec_changes_nothing(self):
        self.say('/harness rapido '+WORDS);state=h.load(self.start()['id']);document=h.jobdir(state['id'])/'request.md';original=document.read_text()
        for damage in (lambda:document.write_text('- AC-1: otra cosa'),document.unlink):
            damage();self.assertEqual(h.criteria_ids(state),['AC-1','AC-2']);self.assertEqual(document.read_text(),original)
        self.assertEqual(list(document.parent.glob('request.md.*')),[])

    def test_the_user_asks_for_the_full_lane_with_a_spec(self):
        self.fixture.fixture.authorize_spec();ready='specs/Ready/feature.md'
        for order,sid,values in (('/harness completo '+ready,SID,{}),('/harness '+ready,OTHER,{'full':True})):
            with self.subTest(order=order):
                self.say(order,sid);self.start(sid=sid,request=False,title=None,spec=[ready],job='job-'+sid[0],**values)
                self.assertIn('Lo pidió el usuario.',h.brief(h.load('job-'+sid[0]))['lane']['reasons'])

    def test_an_interrupted_preparation_keeps_the_request(self):
        self.say('/harness rapido '+WORDS)
        with patch.object(h,'create_clone',side_effect=h.Blocked('corte de luz')),self.assertRaisesRegex(h.Blocked,'corte de luz'):self.start()
        value=self.start();state=self.jobs()[0]
        self.assertEqual((value['id'],value['stage'],len(self.jobs())),(state['id'],'blocked',1));self.assertIn('celular de Rosa',Path(value['specs'][0]).read_text())
        with patch.object(h,'verify') as verify:h.recheck(state)
        verify.assert_called_once();self.assertEqual(h.criteria_ids(state),['AC-1','AC-2'])

    def test_unclear_command_lines_are_refused(self):
        self.say('/harness rapido '+WORDS);spec=['specs/feature.md']
        for message,values in (('Indica una spec autorizada, o --request',{'spec':spec}),('Indica una spec autorizada, o --request',{'request':False,'title':None}),
                               ('necesita --session-id',{'sid':None}),('no combines --session-id y --launch',{'launch':True}),
                               ('solo acompañan a --request',{'request':False,'spec':spec}),('solo acompañan a --request',{'request':False,'spec':spec,'title':None,'clarification':['x']})):
            with self.subTest(values=values):self.refused(message,**values)


class PrivateRequestTests(unittest.TestCase):
    """The PR of a request says its title, never the user's words."""

    def setUp(self):
        self.fx=review.PullRequestTests();self.fx.setUp();self.s=self.fx.s
        stored={'id':'1','sessionId':SID,'at':1,'text':WORDS,'sha256':hashlib.sha256(WORDS.encode()).hexdigest()}
        self.s['request']=request.describe(h.CoreContext(),stored,TITLE,['Rosa trabaja en ACME']);self.s['lane']=review.fast()

    def tearDown(self):self.fx.tearDown()

    def test_pull_request_has_the_title_and_none_of_the_words(self):
        text=self.fx.body();self.assertTrue(text.startswith('Implementa '+TITLE+'.'))
        commit=self.fx.fx.git(self.fx.fx.web,'log','-1','--format=%B');tree=self.fx.fx.git(self.fx.fx.back,'ls-tree','-r','--name-only','HEAD')
        for private in ('Rosa','ACME','Guardar','comillas','AC-9'):
            for public in (text,commit,tree):self.assertNotIn(private,public)


if __name__=='__main__':unittest.main()
