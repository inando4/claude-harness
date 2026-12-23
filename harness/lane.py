"""Which lane a job deserves, decided by the controller from its real diff.

Fast is a small change that only touches the interface; everything else, and every doubt, is
full. People and agents can ask for the full lane; nothing lets anyone ask for the fast one.
"""
import fnmatch
from pathlib import Path, PurePosixPath
import re
import subprocess
import time
import unicodedata

MAX_LINES=150
LONG_LINE=2000
SHOWN=60
DESKTOP=900
PHONE=(300,500)
LABELS={'fast':'rápido','full':'completo','pending':'por decidir'}
SEVERITY={'high':{'alta','critica','grave','bloqueante','high','critical','severe','blocker'},
          'other':{'media','moderada','baja','leve','menor','medium','moderate','low','minor'}}
ASSETS=set('.png .jpg .jpeg .gif .webp .avif .ico .svg .woff .woff2 .ttf .otf .eot .mp4 .webm .mp3 .wav .ogg .pdf'.split())
IMAGES={'.png','.jpg','.jpeg','.gif','.webp','.avif','.ico','.svg'}
STYLES={'.css','.scss','.sass','.less','.styl','.pcss'}

# Whole words of a path, without accents and in lower case: author is not auth, control is not rol.
ACCESS='acceso, sesión, permisos o seguridad'
WORDS={
    ACCESS:'''
        login logins logout logon signin signup signout register registration ingresar entrar acceder registrarse account accounts cuenta cuentas auth authn authz authentication authenticate authenticated authenticator
        authorization authorize authorized unauthorized forbidden autenticacion autenticar autenticado autorizacion autorizaciones autorizar autorizado autorizada autorizados autorizadas
        oauth oidc openid sso saml jwt mfa otp totp 2fa twofactor passkey passkeys webauthn biometric biometrics biometria biometrico session sessions sesion sesiones
        permission permissions permiso permisos role roles rol rbac acl privilege privileges privilegio privilegios
        security seguridad password passwords passwd passcode contrasena contrasenas clave claves credential credentials credencial credenciales
        token tokens secret secrets secreto secretos csrf xsrf captcha recaptcha apikey apikeys access acceso accesos
        guard guards protected protegido protegida protegidas private privado privada privados privadas impersonate impersonation suplantar suplantacion
        crypto encrypt encrypted encryption decrypt decryption cifrado cifrar descifrar''',
    'pagos':'''
        payment payments pay paywall pago pagos pagar pagado pagada pagados pagadas cuota cuotas abono abonos deuda deudas billing invoice invoices factura facturas facturacion facturar checkout
        cobro cobros cobrar cobranza cobranzas refund refunds reembolso reembolsos subscription subscriptions suscripcion suscripciones
        voucher vouchers comprobante comprobantes boleta boletas wallet billetera payroll nomina nominas
        creditcard creditcards tarjetacredito tarjetadecredito payout payouts stripe paypal culqi niubiz izipay mercadopago yape plin''',
    'mensajes automáticos':'''
        mail mails mailer mailing mailto email emails correo correos smtp whatsapp wsp sms twilio sendgrid mailgun telegram
        notification notifications notificacion notificaciones notify notifier notificar notificador webpush messaging mensajeria
        reminder reminders recordatorio recordatorios newsletter newsletters''',
}
WORDS={area:set(text.split()) for area,text in WORDS.items()}
# The same word with one of these beside it means something else.
DESIGN=set('design theme tema diseno estilo estilos style styles color colors colores css'.split())
KEY=set('palabra punto dato idea frase concepto cifra momento indicador logro factor fecha pregunta'.split())
TOAST={'toast','toaster','snackbar'}
SHORTCUT={'directo','directos','rapido','rapidos','quick'}

DEPENDENCIES=re.compile(r'''(package(-lock)?|npm-shrinkwrap|deno)\.jsonc?|(yarn|bun|deno|poetry|uv|cargo|gemfile|composer|mix|podfile|pubspec)\.lock|bun\.lockb
    |pnpm-(lock|workspace)\.ya?ml|pom\.xml|.*\.gradle(\.kts)?|gradle\.(properties|lockfile)|.*\.versions\.toml|(requirements|constraints).*\.(txt|in)|pyproject\.toml
    |pipfile(\.lock)?|setup\.(py|cfg)|cargo\.toml|go\.(mod|sum|work)|composer\.json|gemfile|.*\.gemspec|.*\.(cs|fs|vb)proj|packages\.config|directory\.packages\.props
    |nuget\.config|mix\.exs|pubspec\.yaml''',re.X)
TOOLS='vite vitest webpack rollup esbuild rspack rsbuild next nuxt astro svelte remix gatsby vue angular babel postcss tailwind eslint prettier jest playwright cypress metro turbo nx lerna'
BUILD=re.compile(r'''dockerfile.*|.*\.dockerfile|(docker-)?compose.*\.ya?ml|procfile|makefile|.*\.mk|jenkinsfile|caddyfile|vagrantfile
    |(azure|bitbucket)-pipelines\.ya?ml|(cloudbuild|serverless|render|amplify|app|skaffold|chart)\.ya?ml|(vercel|firebase|railway|turbo|nx|lerna|angular)\.json
    |(netlify|fly|railway|wrangler)\.(toml|jsonc?)|nginx.*|.*\.(conf|tf|tfvars|hcl|sh|bash|ps1|bat|cmd)|[tj]sconfig.*\.json|web\.config|_headers|_redirects
    |environment(\.[\w-]+)?\.[jt]s|service-?worker.*|sw\.[cm]?[jt]s
    |('''+TOOLS.replace(' ','|')+r''')\.config\..*''',re.X)
INFRASTRUCTURE={'ci','deploy','deployment','despliegue','infra','infrastructure','k8s','kubernetes','helm','terraform','ansible','docker'}
NATIVE=re.compile(r'androidmanifest\.xml|info\.plist|google-services\.json|googleservice-info\.plist|podfile.*|capacitor\.config\..*|eas\.json|.*\.(pbxproj|xcconfig|xcscheme|xcworkspacedata|entitlements|keystore|jks)')
SOURCE={'src','app','lib','public','assets','static','components','pages','features'}
SERVER={'api','server','servidor','backend','functions','supabase','netlify','prisma','workers'}
# No browser runs these: in a server-rendered project only its templates and assets are the interface.
LANGUAGES=re.compile(r'.*(?<!\.blade)\.(py|rb|php|java|kts?|scala|groovy|go|rs|cs|vb|exs?|erl|clj|pl|lua)')
# The client that keeps or sends the session, whatever its name is: every line of that file matters.
SESSION=re.compile(rb'''\bAuthorization['"]?\s*[\]:=,)]|['"`]Bearer\s|\bdocument\.cookie\b|\bwithCredentials\b|\bcredentials:\s*['"]include
    |['"`]([\w-]+[_-])?(token|jwt)['"`]|\b(Can(Activate|Match|Load)|HttpInterceptor)(Fn|Child)?\b''',re.X)
# What somebody may see or do. Only in the lines that change: many screens mention a role.
PERMISSION=re.compile(rb'''\b(rol|role)\s*[!=]==?|[!=]==?\s*[\w.?]*\.(rol|role)\b|\.(roles|permisos|permissions)\b
    |\b(has|tiene)(Any)?(Role|Rol|Permission|Permiso)|\b(is|es)Admin|\bcan(Activate|Match|Load)''',re.X)
COMMENT=re.compile(rb'\s*(//|/?\*|<!--)')
SUITES={'e2e','test','tests','spec','specs','playwright','cypress','pruebas'}
MIGRATIONS={'migration','migrations','migracion','migraciones','alembic','flyway','liquibase'}


def words(text):
    """PagoConTarjeta, pago-con-tarjeta and pago_con_tarjeta read the same."""
    plain=unicodedata.normalize('NFKD',text).encode('ascii','ignore').decode()
    return [v.lower() for v in re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+',plain)]


def spelled(parts):
    """Each word, and the ones a separator split: sign-in, WhatsApp, mercado_pago."""
    return {''.join(parts[i:i+size]) for size in (1,2,3) for i in range(len(parts)-size+1)}


def harmless(word,row,everything,suffix):
    """Design tokens, palabras clave, a toast, a shortcut or a countdown are not what their word suggests alone."""
    before=row[row.index(word)-1] if word in row and row.index(word) else ''
    if word in {'token','tokens'}:return suffix in STYLES or bool(DESIGN&everything)
    if word=='clave':return before.endswith('s') or before in KEY
    if word=='claves':return before.rstrip('s') in KEY
    if word=='cuenta':return bool({'regresiva','atras'}&set(row))
    if word in {'access','acceso','accesos'}:return bool(SHORTCUT&set(row))
    return word.startswith(('notification','notificacion')) and bool(TOAST&set(row))


def sensitive(path):
    """Every built-in area a path touches; an empty list is the only good answer."""
    p=PurePosixPath(path);folders=[v.lower() for v in p.parts[:-1]];name=unicodedata.normalize('NFKC',p.name).lower();suffix=p.suffix.lower()
    parts=[words(v) for v in p.parts];everything={v for row in parts for v in row};found=[]
    for area,text in WORDS.items():
        # An icon of WhatsApp sends nothing; the QR of a payment method does matter.
        if area.startswith('mensajes') and suffix in IMAGES:continue
        if any(not harmless(word,row,everything,suffix) for row in parts for word in spelled(row)&text):found.append(area)
    if DEPENDENCIES.fullmatch(name) or {'vendor','patches','node_modules'}&set(folders):found.append('dependencias')
    hidden=any(v.startswith('.') for v in p.parts) and p.name not in {'.gitkeep','.keep'}
    generic='.config.' in name and not SOURCE&set(folders)
    if hidden or generic or BUILD.fullmatch(name) or INFRASTRUCTURE&set(folders):found.append('configuración, compilación o despliegue')
    mobile=[i for i,v in enumerate(folders) if v in {'android','ios'}]
    if NATIVE.fullmatch(name) or (mobile and not SOURCE&set(folders[:mobile[0]])):found.append('app móvil nativa')
    return found


def server_code(path):
    """Handlers that live inside a web project but do not run in the browser."""
    p=PurePosixPath(path);folders=[v.lower() for v in p.parts[:-1]];stem=p.name.split('.')[0].lower()
    if folders and (folders[0] in SERVER or folders[:2]==['src','server']):return True
    # A workspace keeps each application in its own folder.
    if len(folders)>1 and folders[0] in {'apps','packages'}:return folders[1] in SERVER or server_code('/'.join(p.parts[2:]))
    inside=folders[1:] if folders[:1]==['src'] else folders
    return (inside[:2]==['pages','api'] or (inside[:1]==['app'] and stem=='route') or (not inside and stem in {'middleware','proxy','server'}) or
            stem=='+server' or '.server.' in p.name.lower())


def migration(path):
    p=PurePosixPath(path)
    return bool(MIGRATIONS&{v.lower() for v in p.parts[:-1]}) or p.suffix.lower()=='.sql' or p.name.lower()=='schema.prisma'


def test_file(path):
    """Strict on purpose: a product folder called pruebas or a PersonalityTest screen still counts."""
    p=PurePosixPath(path)
    return bool(re.search(r'\.(test|spec|cy)\.[cm]?[jt]sx?$',p.name) or {'__tests__','__snapshots__'}&set(p.parts[:-1]) or
                p.parts[0] in {'e2e','tests','test','cypress'} and len(p.parts)>1 or path.startswith('src/test/'))


def matches(pattern,path):
    """A folder covers its content; * also crosses folders, as in inputs.exclude."""
    pattern=re.sub(r'^(\./)+','',pattern).rstrip('/')
    if pattern in {'','.','**'}:return True
    return any(fnmatch.fnmatchcase(path,v) or path.startswith(v+'/') for v in {pattern,pattern.replace('**/','')})


def many(number,word):return f'{number} {word}'+('' if number==1 else 's')


def reason(code,public,detail=None):
    """public never names files: a PR can be read by people without access to the other repository."""
    return {'code':code,'text':public+(': '+detail if detail else '')+'.','public':public+'.'}


def shown(repo,path):return path if repo=='main' else repo+'/'+path


def listing(rows):
    names=[shown(v['repo'],v['path']) for v in rows]
    return ', '.join(names[:3])+(f' y {len(names)-3} más' if len(names)>3 else '')


def evaluate(rows,rules):
    """Pure decision: what counts as product and every reason against the fast lane."""
    product=[v for v in rows if not v.get('documentation')];found=[];areas={}
    def covered(v,patterns):return any(repo==v['repo'] and matches(p,v['path']) for repo,p in patterns)
    # Inside the interface, its own folder says nothing about each file.
    def local(v):return v['path'][len(rules['cwd'])+1:] if v['repo']==rules['repo'] and v['path'].startswith(rules['cwd']+'/') else v['path']
    def inside(v):return covered(v,rules['paths']) and not covered(v,rules['excluded'])
    def test(v):return test_file(v['path']) or test_file(local(v)) or covered(v,rules['tests'])
    def note(code,text,selected):
        if selected:found.append(reason(code,text,listing(selected)))
    counted=[v for v in product if not test(v)]
    lines=sum((v['added'] or 0)+(v['deleted'] or 0) for v in counted)
    if rules['blocked']:found.append(reason('settings',rules['blocked']))
    else:note('scope','Cambia archivos fuera de la interfaz',[v for v in product if not inside(v)])
    if lines>rules['limit']:found.append(reason('lines',f'Cambia {many(lines,"línea")} de producto y el máximo es {rules["limit"]}'))
    note('migration','Cambia migraciones o SQL',[v for v in product if migration(v['path']) or covered(v,rules['migrations'])])
    for v in product:
        selected=sensitive(local(v))
        # Outside the interface the scope already says it.
        if inside(v) and (server_code(local(v)) or v.get('server') or (LANGUAGES.fullmatch(v['path'].lower()) and not test(v))):
            selected.append('código que no corre en el navegador')
        if inside(v) and v.get('access') and not test(v) and ACCESS not in selected:selected.append(ACCESS)
        if covered(dict(v,path=v['path'].lower()),[(repo,p.lower()) for repo,p in rules['sensitive']]):selected.append('rutas que la configuración marca como sensibles')
        for area in selected:areas.setdefault(area,[]).append(v)
    for area,selected in areas.items():note('sensitive:'+area,'Toca '+area,selected)
    asset=lambda v:PurePosixPath(v['path']).suffix.lower() in ASSETS
    note('content','Incluye contenido que no se puede medir en líneas (binarios, enlaces o código minificado)',
         [v for v in product if v['mode'] in {'120000','160000'} or (not asset(v) and (v['added'] is None or v.get('minified')))])
    return {'lines':lines,'files':len(counted),'product':len(product),'reasons':found}


def entries(value,repo):
    return [(v.get('repo') or repo,v['glob']) if isinstance(v,dict) else (repo,v) for v in value]


def folder(*parts):
    """Empty for the root of the repository."""
    value=str(PurePosixPath(*parts))
    return '' if value=='.' else value


def rules(h):
    """Defaults that need no configuration: the interface is the service opened for review."""
    cfg=h.config();own=cfg.get('fastLane') or {};primary=h.repositories_module().primary(h)
    services=cfg.get('services') or [];main=cfg.get('previewService',h.adapter_call('service_names')[0])
    def place(v):return v.get('repo') or primary,folder(v.get('cwd','.'))
    declared=next((v for v in services if v['name']==main),None);repo,cwd=place(declared or {})
    beside=[place(v) for v in services if v['name']!=main and place(v)[0]==repo]
    explicit=entries(own.get('paths') or [],repo);blocked=None
    if own.get('enabled',True) is False:blocked='El carril rápido está desactivado en la configuración'
    elif not explicit and declared is None:
        blocked='La configuración no dice en qué carpeta está la interfaz: declara fastLane.paths'
    elif not explicit and not cwd and len(h.repository_roots())==1:
        blocked='La interfaz ocupa todo el proyecto: declara fastLane.paths para separar qué es interfaz'
    elif not explicit and (repo,cwd) in beside:
        blocked='La interfaz comparte carpeta con otro servicio: declara fastLane.paths para separar qué es interfaz'
    # The browser suite belongs to the interface wherever it lives. A suite declared over the
    # sources proves nothing about each file there, so those keep counting as product.
    def suite(name,cwd):
        item=cfg.get(name) or {};path=folder(cwd or item.get('cwd','.'),item.get('testDir') or '')
        return [(item.get('repo') or primary,path)] if item.get('testDir') and spelled(words(path))&SUITES else []
    browser,api=suite('e2e',None),suite('apiE2E','.')  # An API suite starts at the root of its repository.
    return {'repo':repo,'cwd':cwd,'paths':(explicit or [(repo,cwd)])+browser,
            'excluded':[] if explicit else [v for v in beside if v[1]!=cwd and (not cwd or v[1].startswith(cwd+'/'))],
            'limit':own.get('maxLines',MAX_LINES),'sensitive':entries(own.get('sensitivePaths',[]),repo),
            'migrations':entries(cfg.get('migrationFiles',[]),primary),'tests':browser+api,'blocked':blocked}


def validate(h):
    """Only a project that declares fastLane can get it wrong."""
    own=h.config().get('fastLane')
    if own is None:return
    h.require(isinstance(own,dict) and set(own)<={'enabled','maxLines','paths','sensitivePaths'},'fastLane solo admite enabled, maxLines, paths y sensitivePaths.')
    h.require(type(own.get('enabled',True)) is bool,'fastLane.enabled debe ser booleano.')
    h.require(type(own.get('maxLines',MAX_LINES)) is int and 0<own.get('maxLines',MAX_LINES)<=1000,'fastLane.maxLines debe ser un entero entre 1 y 1000.')
    lists=[own[field] for field in ('paths','sensitivePaths') if field in own]
    h.require(all(isinstance(rows,list) and rows and all(isinstance(v.get('glob') if isinstance(v,dict) else v,str) for v in rows) for rows in lists),
              'fastLane.paths y fastLane.sensitivePaths son listas de rutas o de {repo, glob}.')
    for repo,pattern in entries(sum(lists,[]),rules(h)['repo']):h.safe_path(h.repository_root(None,repo),pattern)


def signs(before,now):
    """What a path does not tell, in a file as it was and as it is: removing something also counts."""
    versions=[v.split(b'\n') for v in (before,now)]
    code=[[line for line in lines if not COMMENT.match(line)] for lines in versions]
    return {'minified':any(len(v)>LONG_LINE for v in versions[1]),
            'server':any(re.search(rb"(?m)^\s*(['\"])use server\1",v) for v in (before,now)),
            'access':any(SESSION.search(line) for lines in code for line in lines) or any(PERMISSION.search(line) for line in set(code[0])^set(code[1]))}


def content(h,tree,base,row):
    path=Path(tree)/row['path']
    if path.suffix.lower() in ASSETS or path.is_symlink():return {}
    return signs(h.publication_module().git(h,tree,'show',base+':'+row['path'],check=False).stdout,path.read_bytes() if path.is_file() else b'')


def collect(h,s):
    rows=[];bases=h.repositories_module().bases(h,s)
    for name,tree in h.repository_roots(s).items():
        for row in h.repositories_module().changes(h,s,name):
            documentation=h.documentation_path(row['path'])
            rows.append(dict(row,repo=name,documentation=documentation,**({} if documentation else content(h,tree,bases[name],row))))
    return rows


def initial(full=False,blocked=None):
    """Before the first verify nobody knows what will change; the user can only settle it upwards."""
    lane={'name':'pending','reasons':[],'failedRounds':0}
    if full:raised(lane,[reason('user','Lo pidió el usuario')])
    if blocked:raised(lane,[reason('settings',blocked)])
    return lane


def fast(s):
    """Old states and undecided jobs follow the full lane."""
    return (s.get('lane') or {}).get('name')=='fast'


def raised(lane,found):
    known={v['code']:v for v in lane['reasons']}
    for row in found:known[row['code']]=dict(row,at=time.time())
    lane.update(name='full',reasons=list(known.values()))


def decide(h,s):
    """Read the diff again on every verify. Full is final: a change that shrinks back stays full."""
    lane=s.get('lane')
    if lane is None:return
    try:
        limits=rules(h);rows=collect(h,s);result=evaluate(rows,limits)
        lane.update(lines=result['lines'],files=result['files'],limit=limits['limit'],bases=h.repositories_module().bases(h,s),at=time.time(),fileCount=len(rows),
                    changedFiles={name:[v['path'] for v in rows if v['repo']==name][:SHOWN] for name in dict.fromkeys(v['repo'] for v in rows)})
        found,product=result['reasons'],result['product']
    except (h.Blocked,OSError,ValueError,KeyError,TypeError,subprocess.TimeoutExpired) as error:
        found,product=[reason('unknown','No se pudo valorar el cambio',str(error)[:200])],True
    if found or lane['name']=='full':raised(lane,found)
    elif product:lane['name']='fast'
    h.save(s,'lane_'+lane['name'])


def escalate(h,s,target,motive):
    """The only order an agent can give about the lane, and the controller never takes it back."""
    h.require(target=='full','Solo se puede pasar al carril completo (full). El rápido lo decide el controlador en verify, con el cambio real.')
    motive=' '.join((motive or '').split()).rstrip('.')
    h.require(0<len(motive)<=500,'Escribe el motivo en un texto de hasta 500 caracteres.')
    lane=s.get('lane')
    if lane is None or lane['name']=='full':return
    h.require(s['stage'] in {'implementing','checking','ready_for_qa','qa','awaiting_human_approval','blocked','paused'} and not s.get('approval'),
              'El carril se cambia antes de la aprobación. Si la entrega aprobada necesita una revisión completa, usa feedback.')
    raised(lane,[reason('requested','Lo pidió quien coordina o revisa el trabajo',motive)])
    if s['stage']=='awaiting_human_approval':
        # A bounded review does not certify the full lane; checks and previews stay valid.
        for key in ('qa','approvedCandidate','reviewRequest','userConsent','docsBaseline','productBaseline'):s.pop(key,None)
        s['stage']='ready_for_qa'
    h.save(s,'lane_full_requested')


def severity(finding):
    value=finding.get('severity') if isinstance(finding,dict) else None
    plain=unicodedata.normalize('NFKD',value).encode('ascii','ignore').decode().strip().lower() if isinstance(value,str) else ''
    return next((level for level,names in SEVERITY.items() if plain in names),None)


def judge(s,report):
    """A serious finding or a second rejection means that the change was not that small."""
    if not fast(s) or report['status']=='pass':return
    lane=s['lane'];found=[]
    if any(severity(v)=='high' for v in report['findings']):found.append(reason('severity','QA encontró un hallazgo grave'))
    if report['status']=='fail':
        lane['failedRounds']+=1
        if lane['failedRounds']>1:found.append(reason('rounds','QA rechazó el cambio dos veces'))
    if found:raised(lane,found)


def width(path):
    """Pixels of a PNG or JPEG, read from its header; None when it is not one."""
    with path.open('rb') as f:
        head=f.read(24)
        if head.startswith(b'\x89PNG\r\n\x1a\n') and head[12:16]==b'IHDR':return int.from_bytes(head[16:20],'big')
        if not head.startswith(b'\xff\xd8'):return None
        f.seek(2)
        while True:
            marker=f.read(4)
            if len(marker)<4 or marker[0]!=0xff:return None
            size=int.from_bytes(marker[2:],'big')
            if marker[1] in {0xc0,0xc1,0xc2}:
                frame=f.read(5);return int.from_bytes(frame[3:],'big') if len(frame)==5 else None
            f.seek(size-2,1)


def report_errors(h,s,report,criteria):
    """What a bounded review adds to the shared checks; E2E and integration are optional there."""
    errors=[]
    if isinstance(report.get('findings'),list):
        if any(severity(v) is None for v in report['findings']):errors.append('Cada hallazgo del carril rápido declara severity: alta, media o baja.')
        if report.get('status')=='fail' and not report['findings']:errors.append('Un fail del carril rápido necesita al menos un hallazgo.')
    if report.get('status')!='pass':return errors
    reported={v.get('id') for v in report['criteria'] if isinstance(v,dict)} if isinstance(report.get('criteria'),list) else set()
    missing=[v for v in criteria if v not in reported]
    if missing:errors.append('Faltan criterios en el reporte: '+', '.join(missing)+'.')
    captures=report.get('captures') if isinstance(report.get('captures'),dict) else {}
    folder=h.jobdir(s['id'])/'artifacts';listed=report.get('artifacts') if isinstance(report.get('artifacts'),list) else []
    for field,fits,wanted in (('desktop',lambda v:v>=DESKTOP,f'escritorio ({DESKTOP} px de ancho o más)'),
                              ('phone',lambda v:PHONE[0]<=v<=PHONE[1],f'teléfono (de {PHONE[0]} a {PHONE[1]} px de ancho; por ejemplo, browser_resize a 390x844)')):
        names=captures.get(field) if isinstance(captures.get(field),list) else [];found=False
        for name in names:
            path=folder/name if isinstance(name,str) else folder
            if name not in listed or not path.is_file():errors.append(f'La captura {name} debe existir y aparecer en artifacts.');continue
            if path.stat().st_mtime<s.get('qaStartedAt',0)-1:errors.append(f'La captura {name} es anterior a esta revisión: vuelve a tomarla.');continue
            size=width(path);found=found or bool(size and fits(size))
        if not found:errors.append(f'Falta en captures.{field} una captura PNG o JPEG de {wanted}.')
    for field in ('integration','e2e'):
        if field in report and not report[field]:errors.append(f'{field} es opcional en el carril rápido: complétalo o quítalo.')
    return errors


def reasons(s,field='text'):
    lane=s.get('lane')
    if lane is None:return ['Trabajo anterior al carril rápido.']
    if lane['name']=='full':return [v[field] for v in lane['reasons']]
    if lane['name']=='pending':
        return ['Se decide en verify, con el cambio real; mientras tanto valen las reglas del carril completo.' if 'at' not in lane else
                'El cambio no toca archivos de producto.']
    return [f'Solo cambia la interfaz: {many(lane["lines"],"línea")} de producto en {many(lane["files"],"archivo")} (máximo {lane["limit"]}), sin migraciones ni zonas sensibles.']


def brief(s,files=False):
    lane=s.get('lane') or {'name':'full'}
    return {'name':lane['name'],'label':LABELS[lane['name']],'reasons':reasons(s),
            **{k:lane[k] for k in ('lines','files','limit','failedRounds')+(('changedFiles','fileCount') if files else ()) if k in lane}}


def told(h,s,field):
    """Lane, reasons and what was not repeated; the base identifies exactly what was already there."""
    skipped=h.verification_module().not_repeated(s)
    names=', '.join(v['id']+' ('+', '.join(base[:12] for base in v['bases'].values())+')' for v in skipped)
    return ' '.join(['Carril '+('rápido' if fast(s) else 'completo')+'.',*reasons(s,field)]),(
        'Comprobaciones que no se repitieron, porque sus archivos son iguales a los de la base: '+names+'.' if skipped else None)


def summary(h,s):
    """What the user reads before approving; the coordinator shows it as it is."""
    text,skipped=told(h,s,'text');lane=s.get('lane') or {};rows=[text]
    files=[shown(repo,path) for repo,paths in lane.get('changedFiles',{}).items() for path in paths][:20]
    if files:rows+=[f'Archivos cambiados ({lane["fileCount"]}):',*('- '+v for v in files)]
    if lane.get('fileCount',0)>len(files):rows.append(f'- y {lane["fileCount"]-len(files)} más')
    return '\n'.join(rows+[skipped] if skipped else rows)


def published(h,s):
    """The same for a PR, which can be public: no paths of other repositories nor anyone's words."""
    return '\n\n'.join(v for v in told(h,s,'public') if v)
