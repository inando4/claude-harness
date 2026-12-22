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
LABELS={'fast':'rápido','full':'completo','pending':'por decidir'}
ASSETS=set('.png .jpg .jpeg .gif .webp .avif .ico .svg .woff .woff2 .ttf .otf .eot .mp4 .webm .mp3 .wav .ogg .pdf'.split())
IMAGES={'.png','.jpg','.jpeg','.gif','.webp','.avif','.ico','.svg'}
STYLES={'.css','.scss','.sass','.less','.styl','.pcss'}

# Whole words of a path, without accents and in lower case: author is not auth, control is not rol.
WORDS={
    'acceso, sesión, permisos o seguridad':'''
        login logins logout logon signin signup signout register registration ingresar entrar acceder registrarse account cuenta auth authn authz authentication authenticate authenticated authenticator
        authorization authorize authorized unauthorized autenticacion autenticar autenticado autorizacion autorizar autorizado
        oauth oidc openid sso saml jwt mfa otp totp 2fa twofactor session sessions sesion sesiones
        permission permissions permiso permisos role roles rol rbac acl privilege privileges privilegio privilegios
        security seguridad password passwords passwd passcode contrasena contrasenas clave claves credential credentials credencial credenciales
        token tokens secret secrets secreto secretos csrf xsrf captcha recaptcha apikey apikeys access acceso accesos
        guard guards protected protegido protegida protegidas private privado privada privados privadas impersonate impersonation suplantar suplantacion
        crypto encrypt encrypted encryption cifrado cifrar''',
    'pagos':'''
        payment payments pay paywall pago pagos pagar billing invoice invoices factura facturas facturacion facturar checkout
        cobro cobros cobrar cobranza cobranzas refund refunds reembolso reembolsos subscription subscriptions suscripcion suscripciones
        voucher vouchers comprobante comprobantes boleta boletas wallet billetera payroll nomina nominas
        creditcard creditcards tarjetacredito tarjetadecredito payout payouts stripe paypal culqi niubiz izipay mercadopago yape plin''',
    'mensajes automáticos':'''
        mail mails mailer mailing mailto email emails correo correos smtp whatsapp wsp sms twilio sendgrid mailgun telegram
        notification notifications notificacion notificaciones notify notifier notificar notificador webpush messaging mensajeria''',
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
    inside=folders[1:] if folders[:1]==['src'] else folders
    return inside[:2]==['pages','api'] or (inside[:1]==['app'] and stem=='route') or (not inside and stem in {'middleware','proxy','server'}) or '.server.' in p.name.lower()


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
    def note(code,text,selected):
        if selected:found.append(reason(code,text,listing(selected)))
    counted=[v for v in product if not test_file(v['path']) and not test_file(local(v)) and not covered(v,rules['tests'])]
    lines=sum((v['added'] or 0)+(v['deleted'] or 0) for v in counted)
    if rules['blocked']:found.append(reason('settings',rules['blocked']))
    else:note('scope','Cambia archivos fuera de la interfaz',[v for v in product if not covered(v,rules['paths']) or covered(v,rules['excluded'])])
    if lines>rules['limit']:found.append(reason('lines',f'Cambia {many(lines,"línea")} de producto y el máximo es {rules["limit"]}'))
    note('migration','Cambia migraciones o SQL',[v for v in product if migration(v['path']) or covered(v,rules['migrations'])])
    for v in product:
        selected=sensitive(local(v))
        if server_code(local(v)) or v.get('server'):selected.append('código de servidor dentro de la interfaz')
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
    repo,cwd=place(next((v for v in services if v['name']==main),{}))
    beside=[place(v) for v in services if v['name']!=main and place(v)[0]==repo]
    explicit=entries(own.get('paths') or [],repo);blocked=None
    if own.get('enabled',True) is False:blocked='El carril rápido está desactivado en la configuración'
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


def content(path):
    """What a path does not tell: code written for machines, and actions that run on the server."""
    if path.suffix.lower() in ASSETS or path.is_symlink() or not path.is_file():return {}
    lines=path.read_bytes().split(b'\n')
    return {'minified':any(len(v)>LONG_LINE for v in lines),'server':any(re.match(rb"\s*(['\"])use server\1",v) for v in lines)}


def collect(h,s):
    rows=[]
    for name,tree in h.repository_roots(s).items():
        for row in h.repositories_module().changes(h,s,name):
            documentation=h.documentation_path(row['path'])
            rows.append(dict(row,repo=name,documentation=documentation,**({} if documentation else content(Path(tree)/row['path']))))
    return rows


def initial(full=False):
    """Before the first verify nobody knows what will change; the user can only settle it upwards."""
    lane={'name':'pending','reasons':[],'failedRounds':0}
    if full:raised(lane,[reason('user','Lo pidió el usuario')])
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


def reasons(s,field='text'):
    lane=s.get('lane')
    if lane is None:return ['Trabajo anterior al carril rápido.']
    if lane['name']=='pending':return ['Se decide en verify, con el cambio real; mientras tanto valen las reglas del carril completo.']
    if lane['name']=='full':return [v[field] for v in lane['reasons']]
    return [f'Solo cambia la interfaz: {many(lane["lines"],"línea")} de producto en {many(lane["files"],"archivo")} (máximo {lane["limit"]}), sin migraciones ni zonas sensibles.']


def brief(s):
    lane=s.get('lane') or {'name':'full'}
    return {'name':lane['name'],'label':LABELS[lane['name']],'reasons':reasons(s),
            **{k:lane[k] for k in ('lines','files','limit','failedRounds','changedFiles','fileCount') if k in lane}}
