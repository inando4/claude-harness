"""Plain answers in the chat: lista, apruebo and sí.

Each one confirms a request that a command showed in this same conversation; the request keeps the
exact version, so nothing else can be approved. The prompt hook also runs for messages from other
sessions, scheduled tasks and reports of background agents. That is why the command that consumes
an answer first finds it in the conversation as something the user typed after seeing the request.
Without that proof only the phrase with its code is valid. Like the codes, this trusts the local
user and the Claude host, not a hostile process with write access to the controller.
"""
from contextlib import contextmanager
import datetime
import json
from pathlib import Path
import re
import time
import unicodedata

WORDS={'lista':'spec','lista y empieza':'spec','apruebo':'delivery','si':'choice'}
SAID={'lista':'lista','lista y empieza':'lista y empieza','apruebo':'apruebo','si':'sí'}
# What sí confirms. A spec or a delivery needs its own word.
CHOICES={'correction','order'}
NAMES={'spec':'la spec','delivery':'la entrega','correction':'la corrección del PR','order':'el cambio de alcance o de ciclos'}
TYPED={'typed','suggestion_accepted'}
MAX_REQUESTS=20
# Courtesies around the word; anything else makes it a different message.
COURTESY=re.compile(r'^(?:(?:ok|okey|dale|listo|bro)[\s,]+)*(.+?)(?:[\s,]+(?:bro|por favor|porfa|gracias))*$')


def normal(text):
    """Case, accents, an opening ¡, a final . or ! and a courtesy do not matter; anything else does."""
    text=re.sub(r'^¡\s*|[\s.!]+$','',text.strip())
    folded=''.join(v for v in unicodedata.normalize('NFD',text.casefold()) if v not in '\u0300\u0301')
    folded=re.sub(r'\s+',' ',folded);match=COURTESY.fullmatch(folded)
    return match[1] if match and match[1] in WORDS else folded


def path(h,sid):return h.STORE/'conversations'/sid/'shown.json'


@contextmanager
def registry(h,sid):
    with h.lock('conversation-'+sid):
        file=path(h,sid);value=json.loads(file.read_text()) if file.is_file() else {'turn':0,'requests':[]}
        yield value


def shown(h,sid,kind,ref,token):
    """A command is about to show a request; showing it again renews it."""
    with registry(h,sid) as value:
        rows=[v for v in value['requests'] if (v['kind'],v['ref'])!=(kind,ref)]
        rows.append({'kind':kind,'ref':ref,'token':token,'turn':value['turn'],'at':time.time()})
        h.atomic(path(h,sid),{'turn':value['turn'],'requests':rows[-MAX_REQUESTS:]})


def advance(h,sid):
    """Every message closes a turn, whoever wrote it: what was shown before it stops being the last thing shown."""
    if not path(h,sid).is_file():return [],[]
    with registry(h,sid) as value:
        turn=value['turn'];value['turn']+=1
        h.atomic(path(h,sid),value)
    return value['requests'],[v for v in value['requests'] if v['turn']==turn]


def alive(h,sid,row):
    """Whether the request can still be confirmed; the command that consumes it validates everything again."""
    if row['kind']=='spec':return h.runtime_module('spec_readiness').waiting(h,sid,row['ref'],row['token'])
    s=h.runtime_module('conversation').existing(h,sid)
    if s is None or s['id']!=row['ref']:return False
    field={'delivery':'reviewRequest','correction':'correctionRequest','order':'orderRequest'}[row['kind']]
    return (s.get(field) or {}).get('token')==row['token'] and (row['kind']!='delivery' or s['stage']=='awaiting_human_approval')


def answer(h,event,text,sid,everything,last):
    """Context for the coordinator, or None when the message is not for the harness. Never blocks the message."""
    word=normal(text)
    if word not in WORDS or not everything:return None
    name='«'+SAID[word]+'»'
    try:
        waiting=[v for v in everything if alive(h,sid,v)];recent=[v for v in last if v in waiting]
        if word=='si':
            pending=[v for v in waiting if v['kind'] in CHOICES]
            if not recent:
                return ('Este sí no confirma '+' ni '.join(NAMES[v['kind']] for v in pending)+': no se mostró justo antes de este mensaje. '
                        'Si el usuario se refería a eso, repite el comando de revisión, muéstralo y espera otro sí.') if pending else None
            if len(recent)>1:return 'No se registró '+name+': antes se mostraron '+', '.join(NAMES[v['kind']] for v in recent)+' y no se sabe a cuál responde. Muéstralas de una en una.'
            if recent[0] not in pending:
                return 'No se registró '+name+': para '+NAMES[recent[0]['kind']]+' el usuario debe escribir '+('«lista» o «lista y empieza».' if recent[0]['kind']=='spec' else '«apruebo».')
            found=recent
        else:
            pending=[v for v in waiting if v['kind']==WORDS[word]]
            found=[v for v in recent if v in pending] or pending
            if not found:return 'No se registró '+name+': en esta conversación no hay '+('una spec' if WORDS[word]=='spec' else 'una entrega')+' pendiente de confirmar, o cambió después de mostrarla. Repite su revisión si corresponde.'
            if len(found)>1:return 'No se registró '+name+': hay varias specs pendientes ('+', '.join(v['name'] for v in named(h,found))+'). Vuelve a mostrar solo la que el usuario quiere.'
        row=found[0]
        proof={'word':word,'promptId':event.get('prompt_id'),'transcript':event.get('transcript_path'),'shownAt':row['at']}
        return record(h,sid,row,proof)
    except (h.Blocked,OSError,ValueError,KeyError,TypeError) as error:
        return 'No se registró '+name+': '+str(error)


def named(h,rows):
    return [dict(v,name=json.loads(h.runtime_module('spec_readiness').record_path(h,v['ref']).read_text())['spec']) for v in rows]


def record(h,sid,row,proof):
    chat=h.runtime_module('conversation')
    if row['kind']=='spec':return h.runtime_module('spec_readiness').consent(h,sid,row['token'],proof)
    if row['kind']=='delivery':return chat.delivery_consent(h,sid,row['token'],proof)
    if row['kind']=='correction':return chat.correction_consent(h,sid,row['token'],proof)
    return h.runtime_module('order').consent(h,sid,row['token'],proof)


def stamp(value):return datetime.datetime.fromisoformat(str(value).replace('Z','+00:00')).timestamp()


def said(value):
    """Text of a message in the conversation, without tool calls or their results."""
    content=(value.get('message') or {}).get('content')
    if isinstance(content,str):return content
    return '\n'.join(v.get('text','') for v in content or [] if isinstance(v,dict) and v.get('type')=='text')


def conversation(file):
    rows=[]
    with file.open(errors='replace') as stream:
        for line in stream:
            if '"user"' not in line and '"assistant"' not in line:continue
            try:value=json.loads(line)
            except ValueError:continue  # The last line may be half written.
            if isinstance(value,dict) and value.get('type') in {'user','assistant'} and not value.get('isSidechain'):rows.append(value)
    return rows


def verify(h,sid,proof,code,visible,wait=5):
    """The answer is in the conversation, typed by the user, after the request was in front of them."""
    if not proof:return None  # The phrase with its code: nobody can write it without having seen it.
    other=' Pide al usuario que escriba exactamente: '+code
    file=Path(proof.get('transcript') or '')
    h.require(proof.get('promptId') and file.name==sid+'.jsonl' and file.is_file() and not file.is_symlink(),
              'No se pudo comprobar en la conversación quién escribió la respuesta.'+other)
    until=time.monotonic()+wait
    while True:
        # Claude Code writes this file a moment later than what it shows.
        rows=conversation(file)
        found=[v for v in rows if v['type']=='user' and v.get('promptId')==proof['promptId'] and normal(said(v))==proof['word']]
        if found or time.monotonic()>=until:break
        time.sleep(.2)
    h.require(found,'La respuesta todavía no consta en la conversación.'+other)
    row=found[-1];origin=row.get('origin')
    h.require(not row.get('isMeta') and row.get('promptSource') in TYPED and isinstance(origin,dict) and origin.get('kind')=='human',
              ('La respuesta se escribió antes de ver la solicitud, mientras Claude trabajaba.' if row.get('promptSource')=='queued' else
               'La respuesta no consta como escrita por el usuario en esta conversación.')+other)
    plain=h.runtime_module('request').plain
    before=' '.join(plain(said(v)) for v in rows if v['type']=='assistant' and proof['shownAt']<=stamp(v['timestamp'])<=stamp(row['timestamp']))
    h.require(all(plain(v) in before for v in visible),
              'La solicitud no se mostró completa al usuario antes de su respuesta. Repite la revisión, muéstrale el texto literal y espera otra respuesta.')
    return before
