"""Only the controller finds a change small, from its real diff; any doubt is the full lane."""
import json
import sys
import unittest
from unittest.mock import patch
import test_not_repeated as repeated
h=repeated.h
sys.path.insert(0,str(repeated.BUNDLE))
import lane

ACCESS,PAYMENTS,MESSAGES='acceso, sesión, permisos o seguridad','pagos','mensajes automáticos'
DEPENDENCIES,BUILD,NATIVE='dependencias','configuración, compilación o despliegue','app móvil nativa'


def row(path,added=1,deleted=0,repo='front',mode='100644',**extra):
    return dict({'repo':repo,'path':path,'added':added,'deleted':deleted,'mode':mode},**extra)


class SensitivePathTests(unittest.TestCase):
    def test_every_area_is_recognized_in_both_languages_and_any_spelling(self):
        for area,paths in {
            ACCESS:'''src/pages/Login.tsx src/components/SignIn.tsx src/sign-in/index.tsx src/hooks/useAuth.ts src/lib/auth-client.ts src/context/SessionContext.tsx
                src/components/CerrarSesion.tsx src/pages/RecuperarContraseña.tsx src/ui/NuevaClave.tsx src/roles/Tabla.tsx src/permisos/Lista.tsx src/routes/PrivateRoute.tsx
                src/utils/tokenStorage.ts src/lib/access-token.ts src/pages/ResetPassword.tsx src/SEGURIDAD/cabeceras.ts src/pages/Register.tsx src/cuenta/Datos.tsx
                src/pages/Autorizaciones.tsx src/lib/passkeys.ts src/pages/Forbidden.tsx src/admin/Accounts.tsx src/admin/cuentas.tsx''',
            PAYMENTS:'src/pages/Pagos.tsx src/pago-con-tarjeta.tsx src/PaymentForm.tsx src/checkout/index.tsx src/facturacion/Resumen.tsx src/mercado-pago/Boton.tsx src/TarjetaDeCredito.tsx public/pagos/qr.png src/Cuotas.tsx src/cuentas-por-cobrar.tsx src/SaldoDeudas.tsx',
            MESSAGES:'src/components/WhatsAppButton.tsx src/whatsapp_link.ts src/lib/sendEmail.ts src/correo/Plantilla.tsx src/sms.ts src/ui/Notificaciones.tsx src/e-mail/Vista.tsx src/Recordatorios.tsx src/NewsletterForm.tsx',
            DEPENDENCIES:'package.json package-lock.json pnpm-lock.yaml yarn.lock web/requirements.txt pom.xml patches/lib+1.0.patch',
            BUILD:'''vite.config.ts next.config.mjs tsconfig.json tailwind.config.js Dockerfile docker-compose.yml vercel.json nginx.conf .github/workflows/ci.yml
                .env.local .gitignore scripts/deploy.sh deploy/web.txt public/sw.js src/environments/environment.prod.ts''',
            NATIVE:'android/app/src/main/res/icon.png ios/App/Info.plist capacitor.config.ts',
        }.items():
            for path in paths.split():
                with self.subTest(area=area,path=path):self.assertIn(area,lane.sensitive(path))

    def test_words_that_only_look_alike_are_not_sensitive(self):
        for path in '''src/pages/Authors.tsx src/components/ControlPanel.tsx src/components/ScrollArea.tsx src/pages/Enrollment.tsx src/components/PayloadViewer.tsx
                src/components/Display.tsx src/components/Paginacion.tsx src/components/BotonGuardar.tsx src/components/Assessment.tsx src/components/Accessibility.tsx
                src/styles/tokens.css src/theme/tokens.ts src/design-tokens/colors.ts src/PalabrasClave.tsx src/dato-clave.tsx src/AccesosDirectos.tsx
                src/ui/ToastNotification.tsx src/CuentaRegresiva.tsx src/ContadorCuentaAtras.tsx src/components/Tokenizer.tsx src/pages/Android.tsx
                src/assets/android/icon.png public/img/whatsapp.svg src/api/clientes.ts src/i18n/es.json index.html src/DeployedBadge.tsx src/Catalog.tsx'''.split():
            with self.subTest(path=path):
                self.assertEqual(lane.sensitive(path),[]);self.assertFalse(lane.server_code(path) or lane.migration(path))

    def test_server_code_and_migrations_inside_the_interface(self):
        for path in ('api/send.ts','src/server/db.ts','src/pages/api/hello.ts','pages/api/hello.ts','app/users/route.ts','src/middleware.ts','functions/x.ts','src/routes/+page.server.ts',
                     'src/routes/users/+server.ts','apps/api/src/users.ts','packages/web/src/server/db.ts'):
            with self.subTest(path=path):self.assertTrue(lane.server_code(path))
        for path in ('src/api/clientes.ts','src/pages/Api.tsx','app/users/page.tsx','src/components/server/Status.tsx','apps/web/src/api/clientes.ts','packages/ui/src/Button.tsx'):
            with self.subTest(path=path):self.assertFalse(lane.server_code(path))
        for path in ('db/migration/V2__x.sql','prisma/migrations/1/migration.sql','src/consulta.sql','migraciones/2.txt'):
            with self.subTest(path=path):self.assertTrue(lane.migration(path))

    def test_session_and_permission_code_is_recognized_by_its_content(self):
        for line in ("headers.Authorization = `Bearer ${value}`","{ headers: { 'Authorization': header } }","if (!req.headers.has('Authorization')) return","document.cookie = 'a=1'",
                     "fetch(url, { credentials: 'include' })","{ withCredentials: true }","const KEY = 'portal_token'","params.get('token')","export const guard: CanActivateFn = () => true"):
            # The whole file matters: another line of the client that sends the session can break it too.
            with self.subTest(line=line):self.assertTrue(lane.signs(line.encode()+b'\nretry(1)',line.encode()+b'\nretry(2)')['access'])
        for line in ("if (user.role === 'admin') show()","if (x.rol !== 'JEFE') return","visible = tienePermiso('editar')","user.permissions.includes('edit')","{ canActivate: [guard] }"):
            with self.subTest(line=line):
                self.assertTrue(lane.signs(b'',line.encode())['access']);self.assertTrue(lane.signs(line.encode(),b'')['access'])
                self.assertFalse(lane.signs(line.encode()+b'\nwidth: 1',line.encode()+b'\nwidth: 2')['access'])
        for line in ('<div role="button">',"// sends the token as `Bearer x`"," * Authorization: explained here","color: var(--token)","import tokens from './tokens'","const author = 'Ana'","credentials: 'omit'"):
            with self.subTest(line=line):self.assertFalse(lane.signs(b'',line.encode())['access'])

    def test_product_folders_named_like_tests_still_count(self):
        for path in ('src/App.test.tsx','e2e/home.spec.ts','tests/helper.ts','src/__tests__/a.ts','cypress/x.js','src/test/setup.ts'):self.assertTrue(lane.test_file(path),path)
        for path in ('src/pruebas/Lista.tsx','src/PersonalityTest.tsx','src/tests/Lista.tsx','e2e','src/latest.ts'):self.assertFalse(lane.test_file(path),path)


class EligibilityTests(unittest.TestCase):
    """Pure rules over the rows of a diff."""

    def rules(self,**changes):
        return dict({'repo':'front','cwd':'','paths':[('front','')],'excluded':[],'limit':150,'sensitive':[],'migrations':[],'tests':[('front','tools/e2e')],'blocked':None},**changes)

    def codes(self,rows,**rules):return [v['code'] for v in lane.evaluate(rows,self.rules(**rules))['reasons']]

    def test_the_limit_is_inclusive_and_adds_both_sides_of_the_diff(self):
        self.assertEqual(self.codes([row('src/a.tsx',100,50)]),[])
        self.assertEqual(self.codes([row('src/a.tsx',100,50),row('src/b.css',0,1)]),['lines'])
        self.assertEqual(self.codes([row('src/a.tsx',3)],limit=3),[]);self.assertEqual(self.codes([row('src/a.tsx',4)],limit=3),['lines'])

    def test_tests_and_documentation_do_not_count(self):
        rows=[row('src/a.tsx',150),row('src/a.test.tsx',900),row('tools/e2e/helper.ts',900),row('docs/guide.md',900,documentation=True)]
        result=lane.evaluate(rows,self.rules());self.assertEqual((result['lines'],result['files'],result['product'],result['reasons']),(150,1,3,[]))

    def test_everything_against_it_is_listed_and_the_public_part_names_no_file(self):
        rows=[row('src/Login.tsx',200),row('src/Pagos.tsx'),row('db/migration/V2__secret_plan.sql',repo='main')]
        found=lane.evaluate(rows,self.rules())['reasons']
        self.assertEqual([v['code'] for v in found],['scope','lines','migration','sensitive:'+ACCESS,'sensitive:'+PAYMENTS])
        self.assertIn('Cambia archivos fuera de la interfaz: db/migration/V2__secret_plan.sql.',[v['text'] for v in found])
        self.assertFalse([v for v in found if '/' in v['public'] or 'secret' in v['public']])
        many=lane.evaluate([row(f'src/pagos/{n}.tsx') for n in range(5)],self.rules())['reasons'][0]['text']
        self.assertTrue(many.endswith('front/src/pagos/2.tsx y 2 más.'),many)

    def test_other_folders_and_other_services_are_outside(self):
        inside={'cwd':'web','paths':[('main','web')],'repo':'main','excluded':[('main','web/api')]}
        self.assertEqual(self.codes([row('web/src/a.tsx',repo='main')],**inside),[])
        for path,repo in (('src/a.tsx','main'),('website/a.tsx','main'),('web/api/a.ts','main'),('web/src/a.tsx','other')):
            with self.subTest(path=path,repo=repo):self.assertIn('scope',self.codes([row(path,repo=repo)],**inside))
        # The name of the interface folder says nothing about each file inside it.
        named={'cwd':'auth-portal','paths':[('front','auth-portal')]}
        self.assertEqual(self.codes([row('auth-portal/src/Lista.tsx')],**named),[])
        self.assertEqual(self.codes([row('auth-portal/src/Login.tsx')],**named),['sensitive:'+ACCESS])

    def test_configured_patterns_add_to_the_built_in_ones(self):
        configured={'sensitive':[('front','src/Precios/**')],'migrations':[('front','data/*.txt')]}
        self.assertEqual(self.codes([row('src/precios/tabla.tsx')],**configured),['sensitive:rutas que la configuración marca como sensibles'])
        self.assertEqual(self.codes([row('data/1.txt')],**configured),['migration'])
        self.assertEqual(self.codes([row('src/Login.tsx')],**configured),['sensitive:'+ACCESS])

    def test_what_cannot_be_measured_or_does_not_run_in_the_browser_is_full(self):
        self.assertEqual(self.codes([row('public/logo.png',None,None),row('src/font.woff2',None,None)]),[])
        for value in (row('src/model.bin',None,None),row('src/link',mode='120000'),row('vendored/',None,None,mode='160000'),row('src/data.json',minified=True)):
            with self.subTest(path=value['path']):self.assertEqual(self.codes([value]),['content'])
        self.assertEqual(self.codes([row('src/actions.ts',server=True)]),['sensitive:código que no corre en el navegador'])

    def test_the_views_of_a_server_rendered_project_are_not_the_interface(self):
        for path in ('clients/views.py','app/Http/Lista.php','src/main/java/app/Lista.java','lib/lista.rb','internal/lista.go','Pages/Lista.cshtml.cs'):
            with self.subTest(path=path):self.assertEqual(self.codes([row(path)]),['sensitive:código que no corre en el navegador'])
        for path in ('templates/lista.html','resources/views/lista.blade.php','app/views/lista.html.erb','static/lista.js','Pages/Lista.cshtml','tests/test_lista.py'):
            with self.subTest(path=path):self.assertEqual(self.codes([row(path)]),[])
        # Outside the interface one reason is enough.
        for path in ('api/send.ts','clients/views.py'):self.assertEqual(self.codes([row(path,repo='main',server=True)]),['scope'])

    def test_a_disabled_or_undefined_lane_says_so_first(self):
        self.assertEqual(self.codes([row('src/a.tsx')],blocked='No'),['settings'])


class LaneTests(unittest.TestCase):
    """Two repositories: the backend is the controller, the interface lives in the other one."""

    def setUp(self):
        self.fx=repeated.NotRepeatedTests();self.fx.setUp()
        self.root,self.front,self.s,self.ctx=self.fx.root,self.fx.front,self.fx.s,self.fx.ctx
        cfg=h.config();cfg['services']=[{'name':'api','command':['true'],'healthPath':'/'},{'name':'web','repo':'front','command':['true'],'healthPath':'/'}]
        cfg['previewService']='web';self.write(cfg);self.s['lane']=lane.initial()

    def tearDown(self):self.fx.tearDown()

    def write(self,cfg):self.fx.write(cfg)
    def configure(self,**changes):self.write(dict(h.config(),**changes))
    def decide(self):lane.decide(self.ctx,self.s);return self.s['lane']
    def codes(self):return [v['code'] for v in self.s['lane']['reasons']]

    def verify(self):
        with patch.object(h,'graph'),patch.object(h,'preview'):h.verify(self.s)

    def test_works_without_any_configuration(self):
        self.assertNotIn('fastLane',h.config());h.validate_config()
        (self.front/'src/app.js').write_text('one\ntwo\n');(self.front/'src/new.js').write_text('three\n')
        value=self.decide();self.assertEqual((value['name'],value['lines'],value['files'],value['limit'],value['reasons']),('fast',4,2,150,[]))
        self.assertEqual(value['changedFiles'],{'front':['src/app.js','src/new.js']});self.assertEqual(value['bases'],{'main':self.fx.head(self.root),'front':self.fx.head(self.front)})

    def test_untracked_lines_count_up_to_the_exact_limit(self):
        (self.front/'src/new.js').write_text('x\n'*150);self.assertEqual(self.decide()['name'],'fast')
        (self.front/'src/new.js').write_text('x\n'*151);self.assertEqual(self.decide()['name'],'full');self.assertEqual(self.codes(),['lines'])

    def test_verify_decides_every_time_and_everybody_can_see_it(self):
        self.verify();self.assertEqual(self.s['lane']['name'],'pending')
        (self.front/'src/app.js').write_text('visible');self.verify()
        expected='Solo cambia la interfaz: 2 líneas de producto en 1 archivo (máximo 150), sin migraciones ni zonas sensibles.'
        for value in (h.brief(self.s),h.diagnostic(self.s),h.runtime_module('metrics').summarize(self.ctx,self.s)):
            self.assertEqual((value['lane']['name'],value['lane']['label'],value['lane']['reasons']),('fast','rápido',[expected]))
        self.assertEqual(h.load(self.s['id'])['lane']['name'],'fast')
        # The same job later needs the backend: the next verify notices, without anyone saying it.
        (self.root/'src/main/app.txt').write_text('new endpoint');self.verify()
        self.assertEqual((h.brief(self.s)['lane']['name'],self.codes()),('full',['scope']))
        self.assertIn('src/main/app.txt',h.brief(self.s)['lane']['reasons'][0])

    def test_full_is_final_even_if_the_change_shrinks_back(self):
        (self.root/'src/main/app.txt').write_text('changed');self.decide()
        self.fx.git(self.root,'checkout','-q','--','src/main/app.txt');(self.front/'src/app.js').write_text('small')
        value=self.decide();self.assertEqual((value['name'],self.codes(),value['lines']),('full',['scope'],2))

    def test_the_user_can_ask_for_full_from_the_start(self):
        self.s['lane']=lane.initial(True);(self.front/'src/app.js').write_text('small');self.decide()
        self.assertEqual((self.s['lane']['name'],h.brief(self.s)['lane']['reasons']),('full',['Lo pidió el usuario.']))

    def test_states_without_lane_are_full_and_stay_untouched(self):
        del self.s['lane'];(self.front/'src/app.js').write_text('small');self.verify()
        self.assertNotIn('lane',self.s);self.assertFalse(lane.fast(self.s))
        self.assertEqual(h.brief(self.s)['lane'],{'name':'full','label':'completo','reasons':['Trabajo anterior al carril rápido.']})

    def test_any_doubt_is_full(self):
        (self.front/'src/app.js').write_text('small');self.s['repositories']['front']['base']='0'*40
        self.assertEqual(self.decide()['name'],'full');self.assertEqual(self.codes(),['unknown'])

    def test_content_that_the_path_does_not_tell(self):
        (self.front/'src/data.js').write_text('x'*2500);(self.front/'src/actions.js').write_text("'use server'\nexport const a=1\n")
        self.decide();self.assertEqual(self.codes(),['sensitive:código que no corre en el navegador','content'])

    def test_the_client_that_sends_the_session_is_full_whatever_its_name(self):
        gate=self.front/'src/gate.js';gate.write_text('headers.Authorization = value\nretries = 1\n');(self.front/'src/app.test.js').write_text("store('token')\n")
        self.fx.git(self.front,'add','.');self.fx.git(self.front,'commit','-qm','Client');self.s['repositories']['front']['base']=self.fx.head(self.front)
        (self.front/'src/app.test.js').write_text("store('token', 2)\n");(self.front/'src/app.js').write_text('small')
        self.assertEqual(self.decide()['name'],'fast')
        gate.write_text('headers.Authorization = value\nretries = 2\n');self.decide()
        self.assertEqual((self.s['lane']['name'],self.codes()),('full',['sensitive:'+ACCESS]));self.assertIn('src/gate.js',self.s['lane']['reasons'][0]['text'])

    def test_removing_an_action_of_the_server_is_noticed_too(self):
        action=self.front/'src/actions.js';action.write_text("'use server'\nexport const a=1\n")
        self.fx.git(self.front,'add','.');self.fx.git(self.front,'commit','-qm','Server action');self.s['repositories']['front']['base']=self.fx.head(self.front)
        for change in (action.unlink,lambda:action.write_text('export const a=1\n')):
            self.s['lane']=lane.initial();change();self.decide();self.assertEqual(self.codes(),['sensitive:código que no corre en el navegador'])

    def test_the_interface_is_the_folder_of_the_preview_service(self):
        services=h.config()['services']
        for name,changed,expected in (('nested service',[{'name':'mock','repo':'front','cwd':'mock','command':['true'],'healthPath':'/'}],('front','mock')),
                                      ('its own folder',[],None)):
            with self.subTest(case=name):
                self.configure(services=services+changed);self.assertEqual(lane.rules(self.ctx)['excluded'],[expected] if expected else [])
        self.configure(services=services+[{'name':'admin','repo':'front','command':['true'],'healthPath':'/'}])
        self.assertIn('comparte carpeta con otro servicio',lane.rules(self.ctx)['blocked'])
        self.configure(fastLane={'paths':['src/**']});self.assertIsNone(lane.rules(self.ctx)['blocked'])

    def test_a_service_known_only_to_the_adapter_is_not_a_scope(self):
        cfg=h.config();cfg['services']=cfg['services'][:1];cfg['previewService']='web'
        with patch.object(self.ctx,'config',return_value=cfg):
            self.assertIn('no dice en qué carpeta está la interfaz',lane.rules(self.ctx)['blocked'])
            cfg['fastLane']={'paths':[{'repo':'front','glob':'src'}]};self.assertIsNone(lane.rules(self.ctx)['blocked'])

    def test_a_single_repository_needs_a_folder_or_explicit_paths(self):
        cfg=h.config();cfg.pop('repositories');cfg.pop('primaryRepository');cfg['checks'].pop();cfg['testReports'].pop('frontend')
        service={'name':'web','command':['true'],'healthPath':'/'};self.write(dict(cfg,services=[service]))
        self.assertIn('declara fastLane.paths',lane.rules(self.ctx)['blocked'])
        self.write(dict(cfg,services=[dict(service,cwd='./web/')]));self.assertEqual((lane.rules(self.ctx)['blocked'],lane.rules(self.ctx)['paths']),(None,[('main','web')]))
        self.write(dict(cfg,services=[service],fastLane={'paths':['ui']}));h.validate_config()
        self.assertEqual((lane.rules(self.ctx)['blocked'],lane.rules(self.ctx)['paths']),(None,[('main','ui')]))

    def test_the_browser_suite_is_part_of_the_interface_but_hides_no_product(self):
        self.configure(e2e={'enabled':False,'repo':'main','testDir':'browser-tests'},apiE2E={'enabled':False,'testDir':'api-tests'})
        rules=lane.rules(self.ctx);self.assertEqual((rules['paths'],rules['tests']),([('front',''),('main','browser-tests')],[('main','browser-tests'),('main','api-tests')]))
        self.configure(e2e={'enabled':False,'repo':'front','testDir':'src'});self.assertEqual(lane.rules(self.ctx)['tests'],[('main','api-tests')])

    def test_optional_settings(self):
        (self.front/'src/app.js').write_text('one\ntwo\nthree\n')
        for settings,codes in (({'enabled':False},['settings']),({'maxLines':3},['lines']),({'maxLines':4},[]),({'paths':['public/**']},['scope']),
                               ({'sensitivePaths':['src/app.js']},['sensitive:rutas que la configuración marca como sensibles']),
                               ({'paths':['src/**',{'repo':'main','glob':'shared/**'}]},[])):
            with self.subTest(settings=settings):
                self.configure(fastLane=settings);lane.validate(self.ctx);self.s['lane']=lane.initial();self.decide();self.assertEqual(self.codes(),codes)

    def test_wrong_settings_are_explained_before_any_job(self):
        for settings in ([],{'lines':10},{'enabled':'no'},{'maxLines':0},{'maxLines':True},{'maxLines':5000},{'paths':[]},{'paths':'src'},{'paths':[1]},
                         {'paths':['../out']},{'paths':[{'repo':'missing','glob':'src'}]},{'sensitivePaths':[{'repo':'front'}]}):
            with self.subTest(settings=settings):
                self.configure(fastLane=settings)
                with self.assertRaises(h.Blocked):lane.validate(self.ctx)
        with self.assertRaisesRegex(h.Blocked,'fastLane'):h.validate_config()


if __name__=='__main__':unittest.main()
