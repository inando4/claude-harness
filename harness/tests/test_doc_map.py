"""The map says which documents a real diff asks for; a stated reason always settles one."""
import io
import json
from contextlib import redirect_stdout
import subprocess
import sys
import unittest
from unittest.mock import patch
import test_not_repeated as repeated
h=repeated.h
sys.path.insert(0,str(repeated.BUNDLE))
import doc_map
import lane

RULES=[{'when':['src/main/db/**'],'update':['docs/data.md#Tables'],'why':'A migration changes the data'},
       {'when':['*Controller.java'],'update':['docs/api.md',{'repo':'front','path':'docs/flow.md'}],'why':'The API changes'},
       {'when':[{'repo':'front','glob':'src/styles/**'}],'update':[{'repo':'front','path':'DESIGN.md'}],'why':'The look changes'},
       {'update':['docs/log-*.md'],'why':'A pending task was solved'}]


def rows(*paths):return [dict(zip(('repo','path'),v.split(':'))) for v in paths]


class MapTests(unittest.TestCase):
    def setUp(self):
        self.fx=repeated.NotRepeatedTests();self.fx.setUp();self.root,self.front,self.s,self.ctx=self.fx.root,self.fx.front,self.fx.s,self.fx.ctx
        self.put(self.root,{'src/main/db/V1.sql':'x','src/main/ClientController.java':'x','src/main/Total.java':'x','docs/data.md':'# Data\n## Tables\nOne\n## Other\n','docs/api.md':'# API\n',
                            'docs/log-2026-01.md':'January','docs/log-2026-02.md':'February','docs/rules.md':'# Rules\n## What to update\nMigration: data\n## Style\nShort\n'})
        self.put(self.front,{'src/styles/base.css':'x','docs/flow.md':'# Flow\n','DESIGN.md':'# Design\n'})
        for name,tree in (('main',self.root),('front',self.front)):
            self.fx.git(tree,'add','-A');self.fx.git(tree,'commit','-qm','Documents');self.s['repositories'][name]['base']=self.fx.head(tree)
        self.map(RULES)

    def tearDown(self):self.fx.tearDown()

    def put(self,tree,files):
        for name,text in files.items():(tree/name).parent.mkdir(parents=True,exist_ok=True);(tree/name).write_text(text)

    def map(self,rules=None,**extra):
        cfg={k:v for k,v in h.config().items() if k!='documentation'};self.fx.write(dict(cfg,documentation=dict(rules=rules,**extra)) if rules else cfg)

    def brief(self):return h.brief(self.s)['documentation']
    def status(self):return {v['document']:v['status'] for v in self.brief()['documents']}

    def approve(self):
        self.s.update(stage='documenting',approval={'version':'v1'},docsBaseline=h.job_inventory(self.s),productBaseline=h.job_fingerprint(self.s,True));h.save(self.s,'approved')

    def finish(self):
        with patch.object(h,'require_job_config'),redirect_stdout(io.StringIO()):h.finish(self.s)

    def value(self,rules=RULES,**extra):self.map(rules,**extra);return doc_map.read(self.ctx)
    def asked(self,value,*paths):return doc_map.apply(value,rows(*paths),lane,h.documentation_path)

    # Without a map, nothing here acts.
    def test_a_project_without_a_map_works_as_before(self):
        self.map();self.put(self.front,{'src/styles/base.css':'new'});self.put(self.root,{'src/main/db/V2.sql':'x'});h.validate_config()
        with patch.object(h,'runtime_module',side_effect=lambda name,real=h.runtime_module:self.fail('map loaded') if name=='doc_map' else real(name)):
            self.assertNotIn('documentation',h.brief(self.s));self.assertNotIn('documentation',h.setup_module().inspect(self.ctx))
            with redirect_stdout(io.StringIO()) as out:h.doctor()
            self.assertNotIn('documentation',json.loads(out.getvalue()))
            with patch.object(h,'graph'),patch.object(h,'preview'):h.verify(self.s)
            self.approve();self.finish()
        self.assertEqual(self.s['stage'],'completed');self.assertNotIn('documentation',self.s)
        with self.assertRaisesRegex(h.Blocked,'no tiene mapa'):doc_map.explain(self.ctx,self.s,[['docs/api.md','No hace falta cambiarlo']])

    # What a diff asks for.
    def test_each_document_keeps_its_repository_sections_and_causes(self):
        documents,uncovered=self.asked(self.value([*RULES,{'when':['src/main/db/**'],'update':['./docs/data.md#Other'],'why':'Another reason'}]),
                                       'main:src/main/db/V2.sql','main:src/main/a/OrderController.java','front:src/styles/a.css','front:src/main/db/V3.sql','main:src/main/Total.java')
        self.assertEqual(documents[('main','docs/data.md')],{'sections':['Tables','Other'],'why':['A migration changes the data','Another reason'],'causes':[('main','src/main/db/V2.sql')]})
        self.assertEqual(list(documents),[('main','docs/data.md'),('main','docs/api.md'),('front','docs/flow.md'),('front','DESIGN.md')])
        self.assertEqual(uncovered,[('front','src/main/db/V3.sql'),('main','src/main/Total.java')])

    def test_the_repository_of_a_rule_is_the_default_of_its_paths_and_documents(self):
        value=self.value([{'repo':'front','when':['src/styles/**',{'repo':'main','glob':'theme/**'}],'update':['DESIGN.md',{'repo':'main','path':'docs/api.md'}],'why':'Look'}])
        self.assertEqual({k:v['causes'] for k,v in self.asked(value,'front:src/styles/a.css','main:src/styles/b.css','main:theme/c.css')[0].items()},
                         dict.fromkeys([('front','DESIGN.md'),('main','docs/api.md')],[('front','src/styles/a.css'),('main','theme/c.css')]))

    def test_tests_assets_lockfiles_and_documents_are_not_reported(self):
        silent='''main:src/test/java/ClientController.java main:package-lock.json main:web/yarn.lock main:service/tests/unit/test_one.py main:src/logo.png front:src/app/list.test.ts front:e2e/list.ts
            main:docs/data.md main:README.md front:DESIGN.md main:src/module/NOTES.md main:.gitignore'''.split()
        self.assertEqual(self.asked(self.value(),*silent),({},[]))
        # A screen called tests is product, and a rule may name tests on purpose.
        self.assertEqual(self.asked(self.value(),'front:src/pages/tests/list.tsx')[1],[('front','src/pages/tests/list.tsx')])
        value=self.value([{'when':['src/test/**','package-lock.json'],'update':['docs/api.md'],'why':'Tests'}])
        self.assertEqual(self.asked(value,*silent)[0][('main','docs/api.md')]['causes'],[('main','src/test/java/ClientController.java'),('main','package-lock.json')])

    def test_ignored_files_ask_for_nothing_unless_a_rule_names_them(self):
        value=self.value(ignore=['scripts/**','src/main/db/**',{'repo':'front','glob':'tools'}])
        documents,uncovered=self.asked(value,'main:scripts/a.py','front:tools/b.js','front:scripts/c.js','main:src/main/db/V2.sql')
        self.assertEqual((list(documents),uncovered),([('main','docs/data.md')],[('front','scripts/c.js')]))

    # The list of a job and how it ends.
    def test_the_brief_lists_documents_uncovered_files_and_what_to_judge(self):
        self.map(RULES,writing=['Plain language'])
        value=self.brief();self.assertEqual((value['documents'],value['uncovered']['count'],value['documenter'],value['writing']),([],0,False,['Plain language']))
        self.assertEqual(value['implementerDocuments'],[{'document':'front/DESIGN.md','when':['front/src/styles/**'],'why':'The look changes'}])
        self.assertEqual(value['toJudge'],[{'document':'docs/log-*.md','why':'A pending task was solved'}])
        self.put(self.root,{'src/main/db/V2.sql':'new','docs/data.md':'# Data\n## Tables\nTwo\n'});value=self.brief();row,=value['documents']
        self.assertEqual((row['document'],row['sections'],row['causes'],row['status'],row['by'],value['documenter']),('docs/data.md',['Tables'],{'count':1,'files':['src/main/db/V2.sql']},'updated','documenter',False))
        for number in range(20):self.put(self.root,{f'src/other/f{number}.py':'x'})
        value=self.brief();self.assertEqual((value['uncovered']['count'],len(value['uncovered']['files']),value['uncovered']['folders'],value['documenter']),(20,12,['src/other (20)'],True))

    def test_finish_says_what_is_missing_and_accepts_an_update_or_a_reason(self):
        self.put(self.root,{'src/main/db/V2.sql':'new','src/main/ClientController.java':'new'});self.approve()
        with self.assertRaisesRegex(h.Blocked,r'docs/api\.md, por src/main/ClientController\.java; front/docs/flow\.md, .*; docs/data\.md \(Tables\), por src/main/db/V2\.sql\..*finish test-one --unchanged') as error:self.finish()
        self.assertNotIn('log-',str(error.exception));self.assertEqual((self.s['stage'],self.s['cycles']),('documenting',0))
        self.put(self.root,{'docs/data.md':'# Data\n## Tables\nTwo\n'})
        doc_map.explain(self.ctx,self.s,[['docs/api.md','La respuesta  no cambia'],['front/docs/flow.md','El recorrido es el mismo']])
        self.finish();self.assertEqual(self.s['stage'],'completed')
        self.assertEqual({v['document']:(v['status'],v.get('reason')) for v in self.s['documentation']['documents']},
                         {'docs/data.md':('updated',None),'docs/api.md':('explained','La respuesta no cambia'),'front/docs/flow.md':('explained','El recorrido es el mismo')})
        # Once closed, the brief no longer needs the worktrees.
        (self.root/'docs/data.md').unlink();self.assertEqual(self.status()['docs/data.md'],'updated')

    def test_a_reason_lasts_while_nothing_new_asks_for_the_document(self):
        self.put(self.root,{'src/main/ClientController.java':'new'})
        for bad,text in ((['docs/data.md','No hace falta cambiarlo'],'no pide docs/data.md'),(['docs/api.md','no'],'10 a 300'),(['docs/api.md','Usa password=supersecret99 en local'],'credencial')):
            with self.assertRaisesRegex(h.Blocked,text):doc_map.explain(self.ctx,self.s,[bad])
        doc_map.explain(self.ctx,self.s,[['docs/api.md','La respuesta no cambia']]);self.assertEqual(self.status()['docs/api.md'],'explained')
        self.put(self.root,{'src/main/OrderController.java':'new'});self.assertEqual(self.status()['docs/api.md'],'pending')
        self.s['stage']='awaiting_ci'
        with self.assertRaisesRegex(h.Blocked,'ya está cerrada'):doc_map.explain(self.ctx,self.s,[['docs/api.md','La respuesta no cambia']])

    def test_what_the_documenter_cannot_edit_is_settled_before_the_checks(self):
        self.put(self.front,{'src/styles/base.css':'new'})
        def verify():
            with patch.object(h,'graph'),patch.object(h,'preview'):h.verify(self.s)
        with self.assertRaisesRegex(h.Blocked,r'front/DESIGN\.md, por front/src/styles/base\.css\. El implementador.*verify test-one --unchanged'):verify()
        self.assertEqual((self.s['stage'],self.s['cycles'],self.fx.ran()),('implementing',0,[None,None]))
        self.put(self.front,{'DESIGN.md':'# Design\nNew'});verify();self.assertEqual((self.s['stage'],self.status()),('ready_for_qa',{'front/DESIGN.md':'updated'}))

    def test_a_wrong_rule_never_traps_an_approved_delivery(self):
        self.put(self.front,{'src/styles/base.css':'new'});self.approve()
        with self.assertRaisesRegex(h.Blocked,'ya solo admiten un motivo'):self.finish()
        doc_map.explain(self.ctx,self.s,[['front/DESIGN.md','Solo cambia un margen']]);self.finish();self.assertEqual(self.s['stage'],'completed')

    def test_a_document_with_the_date_in_its_name(self):
        self.map([{'when':['src/main/db/**'],'update':['docs/log-*.md'],'why':'Log'}]);self.put(self.root,{'src/main/db/V2.sql':'new'})
        row,=self.brief()['documents'];self.assertEqual((row['document'],row['path'],row['status']),('docs/log-*.md','docs/log-2026-02.md','pending'))
        self.put(self.root,{'docs/log-2026-03.md':'March'});row,=self.brief()['documents'];self.assertEqual((row['path'],row['status']),('docs/log-2026-03.md','updated'))

    # A map that no longer matches the project.
    def test_a_moved_document_warns_and_does_not_block(self):
        self.map([RULES[0],{'when':['src/gone/**','*Controller.java'],'update':['docs/api.md#Clients'],'why':'API'}]);(self.root/'docs/data.md').rename(self.root/'docs/tables.md')
        self.put(self.root,{'src/main/db/V2.sql':'new'});h.validate_config();value=self.brief()
        self.assertEqual((self.status(),value['documenter']),({'docs/data.md':'missing'},False))
        self.assertEqual(value['notices'],['El mapa apunta a docs/data.md, que ya no existe: se movió, cambió de nombre o se borró.','No encuentro la sección «Clients» en docs/api.md.'])
        with redirect_stdout(io.StringIO()) as out:h.doctor()
        self.assertEqual(json.loads(out.getvalue())['documentation'],[*value['notices'],'Ningún archivo coincide con src/gone/**.'])
        self.assertEqual(h.setup_module().inspect(self.ctx)['documentation']['map']['rules'][0],RULES[0])
        self.approve();self.finish();self.assertEqual(self.s['stage'],'completed')

    def test_imported_rules_warn_when_their_source_changes(self):
        source={'path':'docs/rules.md#What to update'};self.map(RULES,importedFrom=[source]);first,=doc_map.notices(self.ctx);self.assertIn('Falta la versión',first)
        self.map(RULES,importedFrom=[dict(source,version=first.split('"')[1])]);self.assertEqual(doc_map.notices(self.ctx),[])
        text=(self.root/'docs/rules.md').read_text()
        self.put(self.root,{'docs/rules.md':text.replace('Short','Long')});self.assertEqual(doc_map.notices(self.ctx),[])
        self.put(self.root,{'docs/rules.md':text.replace('Migration','Table')});self.assertIn('cambiaron después de importarlas',doc_map.notices(self.ctx)[0])
        (self.root/'docs/rules.md').unlink();self.assertIn('ya no existe',doc_map.notices(self.ctx)[0])

    def test_the_map_is_validated_with_the_configuration(self):
        rule=RULES[0]
        for bad in ({'rules':[]},{'rules':[rule],'other':1},{'rules':[dict(rule,why='')]},{'rules':[dict(rule,when=[])]},{'rules':[dict(rule,update=['../x.md'])]},{'rules':[dict(rule,update=[{'repo':'none','path':'docs/a.md'}])]},
                    {'rules':[dict(rule,update='docs/a.md')]},{'rules':[dict(rule,when=[{'repo':'main'}])]},{'rules':[rule],'writing':'short'},{'rules':[rule],'importedFrom':['docs/rules.md']},[rule]):
            with self.subTest(bad=bad):
                self.fx.write(dict(h.config(),documentation=bad))
                with self.assertRaises(h.Blocked):h.validate_config()
        self.map(RULES,writing=['Short'],ignore=['scripts/**'],importedFrom=[{'path':'docs/rules.md','version':'1'}]);h.validate_config()

    # Around the job.
    def test_the_pull_request_names_only_its_own_documents(self):
        state={'documentation':{'documents':[{'repo':'main','path':'docs/api.md','status':'updated'},{'repo':'main','path':'docs/data.md','status':'explained','reason':'Solo mueve @Transactional'},
                                             {'repo':'front','path':'docs/private.md','status':'explained','reason':'Igual'},{'repo':'main','path':'docs/old.md','status':'missing'}]}}
        self.assertEqual(doc_map.published(state,'main'),'\nDocumentación:\n- docs/api.md: actualizado\n- docs/data.md: sin cambios; Solo mueve @\u200bTransactional\n')
        self.assertEqual((doc_map.published({},'main'),doc_map.published({'documentation':{'documents':[]}},'main')),('',''))

    def test_a_mapped_document_outside_docs_does_not_count_as_product(self):
        cfg=h.config();cfg.update(previewService='web',services=[{'name':'api','command':['true'],'healthPath':'/'},{'name':'web','repo':'front','command':['true'],'healthPath':'/'}]);self.fx.write(cfg)
        def product():return [v['path'] for v in lane.collect(self.ctx,self.s,lane.rules(self.ctx)) if not v['documentation']]
        self.put(self.root,{'src/clients/README.md':'x','src/prompts/base.md':'x'});self.assertEqual(product(),['src/clients/README.md','src/prompts/base.md'])
        self.map([{'when':['src/clients/**'],'update':['src/clients/README.md','src/prompts/base.md'],'why':'Module'}]);self.assertEqual(product(),['src/prompts/base.md'])

    def test_an_area_left_without_document_in_several_jobs_is_suggested(self):
        self.put(self.root,{'src/orders/a.py':'x','src/new/b.py':'x'})
        for name in ('one','two'):h.save({'id':name,'stage':'completed','documentation':{'uncovered':['src/orders/z.py','src/orders/y.py']}},'saved');self.assertEqual(self.brief()['suggestRules'],[] if name=='one' else ['src/orders'])

    # Help for setup.
    def test_survey_reads_history_and_replays_the_map_without_changing_anything(self):
        for number in range(3):
            self.put(self.root,{f'src/main/db/V{number+5}.sql':'x','docs/data.md':f'# Data model\n{number}'} if number else {'src/main/db/V5.sql':'x','src/shop/ItemController.java':'x','docs/data.md':'0'})
            self.fx.git(self.root,'add','-A');self.fx.git(self.root,'commit','-qm','Change')
        before=self.fx.git(self.root,'status','--porcelain');value=doc_map.survey(self.ctx);main=value['repositories']['main']
        self.assertEqual({k:v for k,v in main['documents'][0].items() if k!='usuallyWith'},{'path':'docs/data.md','title':'Data model','updated':4});self.assertIn('src/main/db/** (4 de 4)',main['documents'][0]['usuallyWith'])
        rows={v['path']:v for v in main['replay']['documents']};self.assertEqual(rows['docs/data.md'],{'path':'docs/data.md','asked':4,'updated':4,'missed':0})
        self.assertEqual((rows['docs/api.md'],rows['docs/log-*.md']),({'path':'docs/api.md','asked':2,'updated':1,'missed':0},{'path':'docs/log-*.md','toJudge':True}))
        self.assertEqual((set(value['repositories']),self.fx.git(self.root,'status','--porcelain'),value['map']['rules']),({'main','front'},before,RULES))
        # The first setup has no map yet: same help, nothing to replay.
        self.map();value=doc_map.survey(self.ctx);self.assertEqual((value['map'],value['notices'],'replay' in value['repositories']['main']),(None,[],False))
        self.assertEqual(value['repositories']['main']['documents'],main['documents'])


if __name__=='__main__':unittest.main()
