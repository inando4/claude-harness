"""What a small backend change does that its path does not tell: risky operations and the API it breaks.

Both versions of a file are read as statements, each with the headers that enclose it, so that
comments and formatting never count and a long query counts whole. It understands Java,
JavaScript, TypeScript and Python; what it cannot read or compare is a reason for the full lane.
"""
from collections import Counter, namedtuple
import difflib
import io
from pathlib import PurePosixPath
import re
import tokenize

LANGUAGES={'.java':'java','.py':'python',**dict.fromkeys(('.js','.mjs','.cjs','.ts','.mts','.cts'),'js')}
# code is the text with its strings emptied; chain holds the enclosing headers with their annotations.
Unit=namedtuple('Unit','kind text code strings notes chain')
Type=namedtuple('Type','head members shape')
Endpoint=namedtuple('Endpoint','route guards rest head params')

DATA='consultas, borrados o cambios masivos en la base de datos'
MODEL='tablas o modelo de datos'
LOCKS='transacciones, bloqueos o caché'
JOBS='tareas programadas, colas o trabajo en segundo plano'
OUTSIDE='servicios externos o comandos del sistema'
JUDGING='inteligencia artificial o calificación automática'
SETTINGS='configuración, compilación o despliegue'
ACCESS='acceso, sesión, permisos o seguridad'
PERSONAL='datos personales'
# One line of these files matters as much as the rest: any change to them is full.
FILES={
    DATA:r'''@(Repository|Modifying|NativeQuery|NamedQuery)\b|@Query\((?!\)|['"]\w+['"]\))|\borg\.apache\.ibatis\b|\b(Jpa|Crud|Mongo|PagingAndSorting|Reactive\w*)Repository\b|\bextends\s+Repository\s*<
        |\b(EntityManager|JdbcTemplate|NamedParameterJdbc\w+|JdbcClient|CriteriaBuilder|JPAQueryFactory|DSLContext|SqlSession|PreparedStatement|sessionmaker|createQueryBuilder)\b''',
    MODEL:r'''@(Entity|Table|MappedSuperclass|Embeddable|Column|JoinColumn|Document)\b|__tablename__|\bmodels\.Model\b|\b(mapped_column|declarative_base|DeclarativeBase|SQLModel)\b
        |\bmongoose\.|\bnew\s+Schema\(|\bsequelize\.define\b|\bpgTable\(''',
    JOBS:r'''@(Scheduled|Schedules|Async|EventListener|TransactionalEventListener|(Rabbit|Kafka|Sqs|Jms)(Listener|Handler)|Cron|Interval|Processor|Process|Retryable|EnableScheduling)\b
        |\b(shared_task|periodic_task|dramatiq|BackgroundScheduler|AsyncIOScheduler|CronJob|cron\.schedule|bullmq|amqplib|kafkajs|aio_pika|pika|celery|CommandLineRunner|ApplicationRunner)\b''',
    OUTSIDE:r'''\b(RestClient|RestTemplate|WebClient|HttpClient|OkHttp\w*|FeignClient|Retrofit|HttpURLConnection|S3Client|S3Presigner|axios|undici|node-fetch|httpx|aiohttp|boto3|urllib|supabase|createClient)\b
        |\brequests\.\w+\(|(?<![.\w])fetch\(|\b(ProcessBuilder|getRuntime|subprocess|child_process|execSync|os\.system)\b''',
    # Agents, prompts and automatic marks, whose effect no single call can show.
    JUDGING:r'''\b(ChatClient|ChatModel|ChatOptions|EmbeddingModel|VectorStore)\b|(?i:openai|anthropic|gemini|deepseek|langchain|\bprompts?\b)''',
    SETTINGS:r'''@(Configuration|ConfigurationProperties|Bean|EnableWebSecurity|SpringBootApplication|ConditionalOn\w+|Module)\b|\b(BaseSettings|WebMvcConfigurer|HandlerInterceptor|FilterRegistrationBean|OncePerRequestFilter)\b
        |\bimplements\b[^{]*\bFilter\b|\badd_middleware\(|\.middleware\(''',
}
# Here only what changes counts: half of a backend mentions a transaction somewhere.
LINES={
    DATA:r'''\b(select|with)\b.+\bfrom\b|\binsert\s+into\b|\bupdate\s+[\w."]+\s+set\b|\bdelete\s+from\b|\b(alter|drop|truncate|create)\s+(unique\s+)?(table|index|view|type|schema)\b
        |\.(delete|remove|purge|destroy|truncate)(All|By|Many|One|InBatch|_many|_one|_all|_by)?\w*\(|\.(borrar|eliminar|vaciar|purgar)\w*\(
        |\.(save|insert|update|create)(All|Many|_many|_all)\w*\(|\.(findAll|find_all)\(\s*\)|\.objects\.all\(\)|\.bulk\w*\(|\.(insertMany|updateMany|aggregate|executeUpdate|executemany|execute|raw|query)\(
        |\.update\(\s*\w+\s*=|\$(queryRaw|executeRaw)\w*|\b(createNativeQuery|createQuery|nativeQuery|Specification)\b|\btext\(\s*""''',
    LOCKS:r'''@(Transactional(?!\([^)]*readOnly=true)|Lock|Version|Cacheable|CacheEvict|CachePut|Caching|transaction\b)|\b(TransactionTemplate|PlatformTransactionManager|TransactionSynchronization\w*|LockModeType|ReentrantLock|Semaphore|Mutex|Propagation|Isolation)\b
        |\bsynchronized\b|\bfor\s+update\b|\bpg_\w*advisory\w*|\b(select_for_update|with_for_update|begin_nested|atomic)\b|\$?\btransaction\(|\.(begin|commit|rollback|flush|savepoint)\(|(?i:\b(redis|cache)\w*)''',
    JOBS:r'''\b(publishEvent|ApplicationEventPublisher|rabbitTemplate|kafkaTemplate|jmsTemplate|convertAndSend|ExecutorService|CompletableFuture|TaskExecutor|TaskScheduler|new\s+Thread|parallelStream|BackgroundTasks?|add_task|create_task|run_in_executor|setInterval|setTimeout|apply_async|basic_publish|sendToQueue)\b
        |\.delay\(|\bnew\s+(Queue|Worker)\(|(?i:\b\w*(encolar|enqueue|despachador|dispatcher)\w*)''',
    JUDGING:r'''(?<![A-Z])((IA|AI|LLM|GPT)(?![A-Za-z])|(Ia|Ai|Llm|Gpt)(?![a-z]))|(?<![A-Za-z])(ia|llm|gpt)(?![A-Za-z])''',
    OUTSIDE:r'''(?i:https?://)|\bFiles\.(delete|move|write)\w*\(|\b(os\.remove|shutil\.\w+|unlink)\(''',
    SETTINGS:r'''@Value\b|\bprocess\.env\b|\bos\.(environ|getenv)\b|\bSystem\.(getenv|getProperty)\b''',
    ACCESS:r'''@(PreAuthorize|PostAuthorize|PreFilter|PostFilter|Secured|RolesAllowed|PermitAll|DenyAll|UseGuards|Roles|Public|CrossOrigin|login_required|permission_required|permission_classes|requires_\w+)\b
        |\b(SecurityContext\w*|UserDetails|Principal|HttpSecurity|SecurityFilterChain|PasswordEncoder|is_(admin|staff|superuser|authenticated)|current_user|get_current_user|usuario_actual|CORSMiddleware|passport)\b
        |\b(can|may|puede)(_|(?=[A-Z]))\w+\(|(?i:\b\w*(allowed|permitid[oa]|belongs|pertenece|visible_?(to|para)|is_?owner|owned_?by)\w*)
        |(?i:\b\w*(tenant|organi[sz]a(tion|cion)_?id|(company|empresa|workspace|owner)_?id)\w*)''',
}
FILES,LINES=({area:re.compile(pattern,re.X|(re.S if group is LINES else 0)) for area,pattern in group.items()} for group in (FILES,LINES))
# One more field in an answer, or in a log, is enough to show it to whoever should not see it.
PRIVATE=re.compile(r'''(?i:\b\w*(telefono|celular|phone|pasaporte|passport|nacimiento|birth_?(date|day)|domicilio|home_?address|sueldo|salari[oa]|salary|remuneraci|pretension)\w*)
    |(?<![A-Za-z])(dni|ssn|cv)(?![a-z])|(Dni|Ssn|Cv|DNI|SSN|CV)(?![a-z])|(?i:\b(genero|gender)\b)''',re.X)
SQL=re.compile(r'(?is)\b(select\b.+\bfrom|insert\s+into|update\s+[\w."]+\s+set|delete\s+from|(alter|drop|create)\s+(unique\s+)?(table|index)|for\s+update)\b')
# Folder and file names of a backend that say the same; in an interface these words are screens.
NAMES={DATA:'repository repositories repositorio repositorios dao daos crud queries consultas',
       MODEL:'entity entities entidad entidades models',
       JOBS:'job jobs worker workers cola colas queue queues scheduler schedulers cron consumer consumers producer producers listener listeners consumidor consumidores tasks',
       OUTSIDE:'webhook webhooks',
       JUDGING:'prompt prompts agente agentes agent agents ia llm calificador evaluador scoring scorer grader',
       'pagos':'precio precios price prices pricing tarifa tarifas descuento descuentos discount discounts impuesto impuestos tax taxes comision comisiones saldo saldos balance balances',
       SETTINGS:'config configuration configuracion settings ajustes filter filters interceptor interceptors middleware middlewares',
       'mensajes automáticos':'conversacion conversaciones conversation conversations mensaje mensajes message messages chat chats chatbot bot bots campana campanas campaign campaigns difusion difusiones broadcast broadcasts envio envios push aviso avisos'}
NAMES={area:set(text.split()) for area,text in NAMES.items()}

DOCS=r'(Operation|ApiResponses?|Parameters?|Tags?|Schema|ArraySchema|Content|ExampleObject|Hidden|SuppressWarnings|Override|Deprecated|FunctionalInterface|Api(Operation|Property|PropertyOptional|Tags|Param|Body|Query|\w+Response))'
JAVA_ROUTE=re.compile(r'@((Get|Post|Put|Patch|Delete|Request)Mapping|GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS|Path|(Get|Post|Put|Patch|Delete|All|Head|Options|Query|Mutation|Subscription|(Subscribe)?Message(Mapping|Pattern)?|EventPattern)(?=\())\b')
PYTHON_ROUTE=re.compile(r'@(\w+\.)+(get|post|put|patch|delete|head|options|route|api_route|websocket|action)\(|@(api_view|action)\(')
CALLED_ROUTE=re.compile(r'(?:await )?[\w.]+\.(get|post|put|patch|delete|head|options|all)\((?=[\'"`/])')
# Routes declared in a table or a chain: what stands behind each one cannot be compared.
OTHER_ROUTE=re.compile(r'\b(include_router|add_api_route|add_url_rule|re_path|urlpatterns|register_blueprint|RouterFunctions?)\b|(?<![\w.])path\(["\']|\.(route|use|register)\(|\.(get|post|put|patch|delete)\([^()]*\)\.(get|post|put|patch|delete)\(')
ERRORS=re.compile(r'@(Rest)?ControllerAdvice\b|@(ExceptionHandler|Catch)\b|\bexception_handler\b')
GUARD=re.compile(r'@(\w*(Authorize|Secured|Roles?Allowed|PermitAll|DenyAll|Guards?|Roles?|Public|Permis\w*|CrossOrigin)|(login|permission|auth|token|requires?)_\w+)\b',re.I)
SHAPED=re.compile(r'(Dtos?|DTOs?|Requests?|Responses?|Payload|Body|Schema|Serializer|Respuesta|Peticion|Solicitud|Vista|View|Form|Input|Output|In|Out|Create|Update|Read)$')
SHAPE_FOLDERS=set('dto dtos schema schemas esquema esquemas payload payloads request requests response responses serializer serializers contract contracts contrato contratos vistas types'.split())
ANSWER=re.compile(r'(Responses?|Respuesta|Result|Resultado|Vista|View|Output|Out|Read)$')
PYTHON_SHAPE=re.compile(r'\b(\w*BaseModel|\w*Schema|\w*Serializer|TypedDict|NamedTuple|Struct)\b')
TYPE=re.compile(r'\b(class|record|interface|enum|type)\s+(\w+)')
REQUIRED=re.compile(r'@(NotNull|NotBlank|NotEmpty|NonNull|Nonnull|AssertTrue|IsNotEmpty|IsDefined)\b|\brequired\s*=\s*(true|True)\b|\bField\(\s*\.\.\.|=\s*\.\.\.')
VALIDATED=re.compile(r'''@(field_validator|model_validator|validator|root_validator|validate)\b|(?<![\w.])(z|Joi|yup)\.\w+\(|\b(body|param|query|check)\(\s*""\s*\)\.|\b(conint|constr|confloat|StringConstraints)\b
    |\b[A-Z\d_]*(MAX|MIN|LIMIT|TOPE)[A-Z\d_]*\s*(:[^=]+)?=(?!=)''',re.X)
REJECTS=re.compile(r'\b(throw|raise|orElseThrow|requireNonNull|assert)\b|\bAssert\.\w+|(?i:\b(errors?|errores|faltas?|fallos|violations?|problems?|problemas|issues)\.(add|addAll|push|append|extend|reject\w*)\()|\babort\(|\bHTTPException\b|(?i:\b(validar|validate|exigir|comprobar|verificar|ensure|assert)[A-Z_]\w*\()|\b(validar|validate|exigir|verificar)\(')
STATUS=re.compile(r'\bHttpStatus(Code)?\b|\bResponseEntity\.\w+|\bstatus_code\b|\b(sendStatus|status|writeHead|redirect)\(|\.statusCode\b|\b(JSONResponse|RedirectResponse|Response)\(|\.(type|contentType|header|setHeader|cookie|set_cookie|attachment)\(')
CODE=re.compile(r'(?=.*[^\W\d_])[\w./:{}\-#%$*@+?&=]+')
# Fields that an answer names without quotes: { id, name: x } and Answer(id=x).
KEYS={'js':re.compile(r'[{,]\s*(\w+)\s*(?=[:,}])'),'python':re.compile(r'[(,]\s*(\w+)\s*=(?!=)')}
WRITES=r'\.(save|persist|merge|insert|update|create|upsert)\w*\('
LOOP=re.compile(r'(for|while)\b|.*\.(forEach|map)\(')


class Unreadable(ValueError):pass


class Reader:
    """Collects statements and remembers which headers and annotations surround each one."""

    def __init__(self):self.units=[];self.chain=[];self.notes=[]

    def add(self,pieces,opens=False):
        """pieces alternates code with whole strings, the odd ones."""
        code=[re.sub(r'\s*([^\w\s])\s*',r'\1',re.sub(r'\s+',' ',v)) for v in pieces[::2]];strings=pieces[1::2]
        text=code[0]+''.join(a+b for a,b in zip(strings,code[1:]));plain='""'.join(code).strip();text=text.strip()
        if re.fullmatch(r'@'+DOCS+r'(\(.*\))?',text,re.S):return
        note=text.startswith('@') and not opens
        unit=Unit('note' if note else 'head' if opens else 'line',text,plain,tuple(content(v) for v in strings),() if note else tuple(self.notes),tuple(self.chain))
        # What is left of a bracket after a block says nothing.
        if re.search(r'\w',plain) or strings:
            self.units.append(unit)
            self.notes=self.notes+[text] if note else []
        if opens:self.chain.append(' '.join((*unit.notes,text)))


def content(string):
    return re.sub(r'^\w{0,2}("""|\'\'\'|["\'`])(.*)\1$',r'\2',string,flags=re.S)


def string_end(text,i):
    quote='"""' if text.startswith('"""',i) else text[i];end=i+len(quote)
    while end<len(text):
        if text[end]=='\\':end+=2;continue
        if text.startswith(quote,end):return end+len(quote)
        if quote=='`' and text.startswith('${',end):end=balanced(text,end+1,True);continue
        if text[end]=='\n' and quote in {'"',"'"}:break
        end+=1
    raise Unreadable('texto sin cerrar')


def comment_end(text,i):
    """The end of the comment that starts here, or the same position."""
    if text.startswith('//',i):return (text.find('\n',i)+1 or len(text)+1)-1
    if text.startswith('/*',i):
        end=text.find('*/',i+2)
        if end<0:raise Unreadable('comentario sin cerrar')
        return end+2
    return i


def balanced(text,i,script):
    """The end of the bracket that opens here."""
    depth=0
    while i<len(text):
        c=text[i];end=comment_end(text,i)
        if end>i:i=end;continue
        if c in '"\'' or c=='`' and script:i=string_end(text,i);continue
        depth+=(c in '([{')-(c in ')]}');i+=1
        if not depth:return i
    raise Unreadable('paréntesis sin cerrar')


def braces(text,script):
    """Java, or JavaScript and TypeScript, whose statements may also end with the line."""
    out=Reader();stack=[];pieces=[''];i=0
    def flush(opens=False):
        nonlocal pieces
        out.add(pieces,opens);pieces=['']
    while i<len(text):
        c=text[i];end=comment_end(text,i);so_far=pieces[-1].rstrip();blank=len(pieces)==1 and not so_far;top=stack[-1] if stack else 'block'
        if end>i:pieces[-1]+=' ';i=end;continue
        if script and c=='/' and (blank or not so_far or so_far[-1] in '(,=:[!&|?{;><+' or re.search(r'\breturn$',so_far)):
            found=re.compile(r'/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/\w*').match(text,i)
            if found:pieces+=[found[0],''];i=found.end();continue
        if c in '"\'' or c=='`' and script:end=string_end(text,i);pieces+=[text[i:end],''];i=end;continue
        if c=='@':
            found=re.compile(r'@(?!interface\b)[\w.]+').match(text,i)
            if found:
                end=found.end();opening=re.compile(r'\s*\(').match(text,end)
                if opening:end=balanced(text,opening.end()-1,script)
                note=text[i:end]
                if top=='block' and blank:out.add(split(note,script))
                elif not re.match('@'+DOCS+r'\b',note):
                    more=split(note,script);pieces[-1]+=more[0];pieces+=more[1:]
                i=end;continue
        if c in '([':stack.append(c)
        elif c=='{':
            joined=re.sub(r'\s+',' ','""'.join(pieces[::2])).strip();last=joined[-1:]
            if top!='block':block=last==')' or joined.endswith(('=>','->'))
            elif not script:block=last not in {'=',',',']'}
            else:block=(joined.endswith('=>') or last not in {'=','(',',',':','[','?','&','|'} and not re.search(r'(^(import|export)( type)?|\b(return|default|const|let|var))$',joined)
                        or bool(re.match(r'(export )?(declare )?type \w+.*=$',joined)))
            stack.append('block' if block else c)
            if block:flush(True);i+=1;continue
        elif c in ')]}':
            if not stack:raise Unreadable('llave sin abrir')
            if stack.pop()=='block':
                if c!='}':raise Unreadable('paréntesis sin cerrar')
                flush();out.notes=[];out.chain.pop();i+=1;continue
        elif top=='block' and (c==';' or c=='\n' and script and not blank and not re.search(r'([+\-*/=&|?:.(,<]|=>)$',so_far or 'x') and
                               not re.compile(r'\s*([.?:+*/=&|{),]|-[^-])').match(text,i)):
            flush();i+=1;continue
        pieces[-1]+=c;i+=1
    if stack:raise Unreadable('bloque sin cerrar')
    flush();return out.units


def split(text,script):
    """The code of one annotation apart from its strings."""
    pieces=[''];i=0
    while i<len(text):
        if text[i] in '"\'' or text[i]=='`' and script:end=string_end(text,i);pieces+=[text[i:end],''];i=end
        else:pieces[-1]+=text[i];i+=1
    return pieces


def python(text):
    out=Reader();pieces=[''];last=None;formatted=0
    def flush(opens=False):
        nonlocal pieces,last
        # A documentation string is one string and nothing else.
        if len(pieces)!=3 or pieces[0].strip() or pieces[2].strip():out.add(pieces,opens)
        pieces=[''];last=None
    try:tokens=list(tokenize.generate_tokens(io.StringIO(text).readline))
    except (tokenize.TokenError,SyntaxError,IndentationError) as error:raise Unreadable('Python que no se puede leer') from error
    lines=text.splitlines(True);begin=None
    for n,token in enumerate(tokens):
        kind=tokenize.tok_name[token.type]
        if kind in {'COMMENT','NL','ENCODING','ENDMARKER','INDENT'}:continue
        if kind=='DEDENT':
            if out.chain:out.chain.pop()
            out.notes=[];continue
        if kind=='NEWLINE':
            following=next((tokenize.tok_name[v.type] for v in tokens[n+1:] if tokenize.tok_name[v.type] not in {'COMMENT','NL'}),'')
            flush(following=='INDENT');continue
        # Python 3.12 splits a formatted string; it is taken whole from the source.
        if kind.endswith('STRING_START'):
            formatted+=1
            if formatted==1:begin=token.start
            continue
        if kind.endswith('STRING_END'):
            formatted-=1
            if formatted:continue
            (a,x),(b,y)=begin,token.end
            pieces+=[lines[a-1][x:y] if a==b else lines[a-1][x:]+''.join(lines[a:b-1])+lines[b-1][:y],''];last=token.end;continue
        if formatted:continue
        if kind=='STRING':pieces+=[token.string,'']
        else:pieces[-1]+=('' if last==token.start else ' ')+token.string
        last=token.end
    return out.units


def read(path,text):
    language=LANGUAGES.get(PurePosixPath(path).suffix.lower())
    if language is None:raise Unreadable('lenguaje que no sabe comparar')
    return python(text) if language=='python' else braces(text,language=='js')


def commas(text):
    """Top-level parts of a parameter list, whatever brackets and generics they carry."""
    parts=[''];depth=0;i=0
    while i<len(text):
        if text[i] in '"\'`':end=string_end(text,i);parts[-1]+=text[i:end];i=end;continue
        c=text[i];depth+=(c in '([{<')-(c in ')]}' or c=='>' and text[i-1:i] not in {'=','-'})
        if c==',' and not depth:parts.append('')
        else:parts[-1]+=c
        i+=1
    return [v.strip() for v in parts if v.strip()]


def called(text):
    """What stands before, inside and after the first bracket of a header."""
    start=text.find('(')
    if start<0:return text,[],''
    try:end=balanced(text,start,True)
    except Unreadable:end=len(text)+1  # A call whose last argument is the block itself.
    return text[:start],commas(text[start+1:end-1]),text[end:]


def endpoints(units):
    rows=[]
    for unit in units:
        if unit.kind=='note':continue
        route=tuple(sorted(v for v in unit.notes if JAVA_ROUTE.match(v) or PYTHON_ROUTE.match(v)))
        if route and not TYPE.search(unit.code):
            head,params,rest=called(unit.text)
            guards=tuple(sorted(v for v in unit.notes if GUARD.match(v)))
            rows.append(((unit.chain,route),Endpoint(route,guards,tuple(sorted(set(unit.notes)-set(route)-set(guards))),head+'()'+rest,tuple(params)),' '.join((*unit.notes,unit.text))))
        elif CALLED_ROUTE.match(unit.text) and '(' in unit.text:
            head,params,rest=called(unit.text)
            handler=params[-1] if unit.kind=='line' else ''
            rows.append(((unit.chain,head,params[0]),Endpoint((head,params[0]),tuple(params[1:-1]),(),handler+rest,()),' '.join((*unit.notes,unit.text))))
    return rows


def types(units,path):
    """Every type whose fields may travel to a client, with its members."""
    script=LANGUAGES[PurePosixPath(path).suffix.lower()]!='java';folder=bool(SHAPE_FOLDERS&{v.lower() for v in re.split(r'[/._]',path)});rows={}
    for n,unit in enumerate(units):
        found=TYPE.search(unit.code) if unit.kind=='head' else None
        if not found or re.search(r'\b(def|function)\b|\(.*\b'+found[1]+r'\b',unit.code):continue
        kind,name=found.groups();notes=' '.join(unit.notes);head=unit.text;members=[]
        if kind=='record':
            before,members,after=called(head);head=before+after
        chain=unit.chain+(' '.join((*unit.notes,unit.text)),)
        for v in units[n+1:]:
            if v.chain[:len(chain)]!=chain:
                if len(v.chain)<len(chain):break
                continue
            if v.kind!='note' and v.chain==chain and not TYPE.search(v.code):members.append(' '.join((*v.notes,v.text)))
        shape=(kind in {'record','enum'} and not re.search(r'\bprivate\b',unit.code) or bool(SHAPED.search(name)) or folder and not re.search(r'\bprivate\b',unit.code) or
               bool(re.search(r'@(Json\w*|XmlRootElement|dataclass|ObjectType|InputType|Schema)\b',notes)) or
               bool(script and (PYTHON_SHAPE.search(unit.code) or re.search(r'\bexport\b.*\b(interface|type|enum)\b|\(.*Enum\b',unit.code))))
        rows[unit.chain+(kind+' '+name,)]=Type((notes,head),members,shape)
    return rows


def optional(member,name,path):
    """Whether an old request without this new field is still valid, and an old client can ignore it."""
    language=LANGUAGES[PurePosixPath(path).suffix.lower()]
    if REQUIRED.search(member) or re.match(r'(enum|type)\b',name):return False
    if language=='java':return True
    answer=bool(ANSWER.search(name))
    if language=='python':return answer or '=' in member or member.startswith(('def ','@'))
    return ('@' not in member or '@IsOptional' in member) and (answer or bool(re.match(r'(@\S+ ?)*((public|readonly) )*\w+\?|.*\|(null|undefined)\b',member)) or '(' in member)


def surface(path,before,after):
    """Why something that already existed in the API is not there, is different or asks for more."""
    found=[];old,new=types(before,path),types(after,path)
    for key,value in old.items():
        name=key[-1].split(' ',1)[1];now=new.get(key)
        if not (value.shape or now and now.shape):continue
        if now is None:found.append(f'quita {name}');continue
        extra=Counter(now.members)-Counter(value.members)
        if value.head!=now.head or Counter(value.members)-Counter(now.members):found.append(f'cambia o quita algo de {name}')
        elif extra and key[-1].startswith('enum '):found.append(f'añade un valor a {name}')
        elif not all(optional(v,name if not key[-1].startswith('enum') else key[-1],path) for v in extra):found.append(f'exige un dato nuevo en {name}')
    old,new=endpoints(before),endpoints(after);rows={}
    for key,value,_ in new:rows.setdefault(key,[]).append(value)
    access=False;kept=set()
    for key,value,_ in old:
        now=next(iter(rows.get(key,[])),None);kept.add(key);label=' '.join(value.route)
        if now is None or len(rows[key])>1:found.append(f'quita o cambia {label}');continue
        access=access or now.guards!=value.guards
        extra=list((Counter(now.params)-Counter(value.params)).elements())
        if (now.rest,now.head)!=(value.rest,value.head) or Counter(value.params)-Counter(now.params):found.append(f'cambia {label}')
        elif not all(harmless(v) for v in extra):found.append(f'exige un dato nuevo en {label}')
    # A new way in must open with a key that its own file already used.
    doors={(key[0],value.guards) for key,value,_ in old}
    access=access or any(key not in kept and (key[0],value.guards) not in doors for key,value,_ in new)
    fresh={text for key,_,text in new if key not in kept}
    deletes=any(re.search(r'(?i)^@?([\w.]+\.)?delete(mapping)?\b|\bRequestMethod\.DELETE\b',str(v)) for key,value,_ in new if key not in kept for v in value.route)
    return found,access,fresh,deletes


def harmless(parameter):
    if re.search(r'\bDepends\(|\bSecurity\(',parameter) or REQUIRED.search(parameter):return False
    return bool(re.search(r'\brequired\s*=\s*false\b|\bdefaultValue\b|\bOptional<|^(@\S+ ?)?\w+\?:|(?<![=<>!])=(?!=)',re.sub(r'\([^()]*\)',lambda v:v[0] if re.search('required|defaultValue',v[0]) else '',parameter)))


def changed(before,after):
    """What was removed and what was added; something moved counts as both."""
    match=difflib.SequenceMatcher(None,[(v.kind,v.text) for v in before],[(v.kind,v.text) for v in after],autojunk=False);gone,come=[],[]
    for tag,a,b,c,d in match.get_opcodes():
        if tag!='equal':gone+=before[a:b];come+=after[c:d]
    return gone,come


def answers(units,fresh):
    """Every rejection and status among these statements, without the words a person reads."""
    rows=[]
    for unit in units:
        if fresh&set(unit.chain) or unit.code.startswith(('import ','from ')):continue
        if unit.kind=='head' and TYPE.search(unit.code):continue
        if REJECTS.search(unit.code) or STATUS.search(unit.code):rows.append(unit.code)
    return Counter(rows)


def guarded(units,edited):
    """Conditions that decide a rejection: changing one, or a value it reads, changes what is accepted."""
    condition=re.compile(r'(else )?(if|elif|else|for|while|switch|match|case|try|catch|except|with)\b');heads={v.text for v in edited if v.kind=='head'}
    values={name for v in edited if v.kind=='line' for name in re.findall(r'(\w+)\s*(?::[^=]+)?[-+|&]?=(?!=)',v.code)[:1]}
    for unit in units:
        if not (REJECTS.search(unit.code) or STATUS.search(unit.code)) or unit.code.startswith(('import ','from ')):continue
        above=[v for v in unit.chain if condition.match(v)];read=set(re.findall(r'\w+',' '.join(above)))|(set(re.findall(r'\w+',unit.code)) if re.search(r'\bif\b|\?|\bassert\b',unit.code) else set())
        if heads&set(above) or values&read:return True
    return False


def repeated(unit):
    """One write is a write; the same one inside a loop is a massive change."""
    return bool(re.search(WRITES,unit.code) and any(LOOP.match(v) for v in unit.chain) or re.search(r'\.(forEach|map)\(.*'+WRITES,unit.code))


def locked(unit):
    """A line inside a transaction or a lock belongs to it; the closest header that says so decides."""
    header=next((v for v in reversed(unit.chain) if re.search(r'(?i)transaction|\bsynchronized\b|\batomic\b|\.begin\(|@Lock\b',v)),'')
    return bool(LINES[LOCKS].search(header))


def review(path,before,after,mentions):
    """Sensitive areas and broken contracts of one file; mentions finds sensitive words in code."""
    if after is None:return {'areas':[],'contract':['borra un archivo del backend']}
    try:old,new=[read(path,v.decode()) if v else [] for v in (before or b'',after)]
    except UnicodeDecodeError as error:raise Unreadable('texto que no se puede leer') from error
    gone,come=changed(old,new);edited=gone+come;areas=[]
    if not edited:return {'areas':[],'contract':[]}
    contract,access,fresh,deletes=surface(path,old,new)
    # A permission that goes with a new endpoint is compared with the others, not counted as a word.
    whole='\n'.join(v.text for v in old+new);lines=[v.code for v in edited if not (v.kind=='note' and GUARD.match(v.text))]
    for area,pattern in FILES.items():
        if pattern.search(whole):areas.append(area)
    for area,pattern in LINES.items():
        if area not in areas and any(pattern.search(v) for v in lines):areas.append(area)
    if deletes and DATA not in areas:areas.append(DATA)
    if LOCKS not in areas and any(locked(v) for v in edited):areas.append(LOCKS)
    if DATA not in areas and any(repeated(v) or any(SQL.search(text) for text in v.strings) for v in edited):areas.append(DATA)
    guards=[Counter(v.text for v in group if v.kind=='note' and GUARD.match(v.text)) for group in (gone,come)]
    if access or guards[0]-guards[1]:areas.append(ACCESS)
    # Only what is new: a line that already used it may be edited for another reason.
    private=[Counter(found[0] for v in group for found in PRIVATE.finditer(v.code)) for group in (gone,come)]
    if private[1]-private[0]:areas.append(PERSONAL)
    areas+=mentions(lines)
    if any(ERRORS.search(v.text) for v in old+new):contract.append('cambia los errores que responde toda la API')
    if any(OTHER_ROUTE.search(v.text) for v in edited):contract.append('cambia rutas que no se pueden comparar')
    if any(VALIDATED.search(v.text) or VALIDATED.search(v.code) for v in edited if not fresh&set(v.chain)):contract.append('cambia lo que se valida')
    lost={text for v in gone for text in v.strings if CODE.fullmatch(text)}-{text for v in come for text in v.strings}
    if lost:contract.append('cambia o quita '+', '.join(f'«{v}»' for v in sorted(lost)[:3]))
    if any(re.match(r'(export )?(declare )?type \w+',v.code) for v in gone) or any(re.match(r'class Meta\b',head) for v in edited for head in v.chain):contract.append('cambia un tipo o una lista de campos')
    named=KEYS.get(LANGUAGES[PurePosixPath(path).suffix.lower()])
    if named:
        keys=[{name for v in group for name in named.findall(v.code)} for group in (gone,come)]
        if keys[0]-keys[1]:contract.append('cambia o quita '+', '.join(f'«{v}»' for v in sorted(keys[0]-keys[1])[:3]))
    if answers(gone,fresh)!=answers(come,fresh) or guarded(old,gone) or guarded(new,come):contract.append('cambia qué peticiones se rechazan o con qué respuesta')
    return {'areas':list(dict.fromkeys(areas)),'contract':list(dict.fromkeys(contract))}
