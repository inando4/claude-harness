"""Start a small change from the user's own words, without writing a spec.

The prompt hook keeps exactly what the user typed after /harness rapido: that message is the
authorization. The internal spec is always rebuilt from it; a model may only add a short title and
clarifications marked as its own. None of it reaches a product repository or a PR, which can be
public. Like chat approval, this trusts the local user/Claude host. Agents must never write here.
"""
import hashlib
import json
import re
import secrets
import time
import unicodedata

LIMIT=8000
TITLE='Cambio rápido de interfaz'
ORDER=re.compile(r'/harness(?:\s+(\S+)(?:\s+(.*))?)?',re.S)


def plain(text):
    """Same words, whatever the accents, case or punctuation."""
    return ' '.join(re.findall(r'\w+',unicodedata.normalize('NFKD',text).encode('ascii','ignore').decode().lower()))


def path(h,sid):return h.STORE/'conversations'/sid/'request.json'


def read(h,sid):
    return json.loads(path(h,sid).read_text()) if path(h,sid).is_file() else {}


def receive(h,sid,text):
    """Only for the prompt hook. setup keeps an order that is still waiting; any other one replaces it."""
    found=ORDER.fullmatch(text.strip());word=plain(found[1] or '')
    if word in {'rapido','completo'}:
        body=(found[2] or '').strip()
        h.atomic(path(h,sid),{'id':secrets.token_hex(8),'sessionId':sid,'at':time.time(),'source':'UserPromptSubmit',
                              'order':'fast' if word=='rapido' else 'full','text':body,'sha256':hashlib.sha256(body.encode()).hexdigest()})
    elif word not in {'','setup'}:path(h,sid).unlink(missing_ok=True)


def full(h,sid):
    """The user asked for the full lane with /harness completo, whatever the coordinator passes."""
    value=read(h,sid)
    return value.get('order')=='full' and value.get('sessionId')==sid


def stored(h,sid):
    value=read(h,sid);text=value.get('text')
    h.require(value.get('order')=='fast','No hay un pedido guardado en esta conversación. El usuario debe escribir en el chat: /harness rapido <qué quiere cambiar>.')
    h.require(value.get('sessionId')==sid and value.get('source')=='UserPromptSubmit' and isinstance(text,str) and
              value.get('sha256')==hashlib.sha256(text.encode()).hexdigest(),
              'El pedido guardado no es el que el usuario escribió en esta conversación. Debe repetirlo con /harness rapido <qué quiere cambiar>.')
    h.require(text,'El pedido está vacío. El usuario debe escribir qué quiere cambiar después de /harness rapido.')
    h.require(len(text)<=LIMIT,f'El pedido supera {LIMIT} caracteres. Para un cambio tan detallado escribe una spec con /harness ready.')
    h.require(not re.fullmatch(r'\S+\.md',text),'Eso es la ruta de una spec: iníciala con /harness <ruta-spec>. El carril lo decide el controlador en ambos casos.')
    return value


def describe(h,value,title=None,clarifications=None):
    """The title travels to the branch and the PR; the request does not, so one cannot be the other."""
    title=' '.join((title or TITLE).split());notes=[' '.join(v.split()) for v in clarifications or []]
    h.require(len(title)<=80 and title.isprintable() and plain(title),'El título debe ser una línea de hasta 80 caracteres.')
    words=plain(value['text'])
    h.require(plain(title)!=words and (len(words.split())<5 or words not in plain(title)),
              'El título se publica en la rama y el PR: resume el pedido con otras palabras, sin copiarlo ni incluir datos privados.')
    h.require(len(notes)<=10 and all(0<len(v)<=1000 for v in notes),'Las aclaraciones son hasta 10 textos de hasta 1000 caracteres.')
    return dict({k:value[k] for k in ('id','sessionId','at','text','sha256')},title=title,clarifications=notes)


def same(h,previous,sid):
    """Repeating the order recovers its job; another request needs another conversation."""
    value=read(h,sid)
    h.require(previous.get('request') and value.get('sha256') in {None,previous['request']['sha256']},
              'Esta conversación ya tiene el trabajo '+previous['id']+'. Abre otra sesión de Claude para el siguiente pedido.')


def unused(h,value):
    """A recovered job changes conversation: its request cannot start a second one from the old session."""
    jobs=[json.loads(p.read_text()) for p in (h.STORE/'runs').glob('*/state.json')]
    owner=next((s['id'] for s in jobs if (s.get('request') or {}).get('id')==value['id']),None)
    h.require(owner is None,f'Ese pedido ya inició el trabajo {owner}. Recupéralo con /harness recover {owner}, o escribe otro pedido.')


def render(value):
    text='''# {title}

Spec interna que el controlador creó con el pedido del usuario. Es privada: no la copies a repositorios, documentos, commits ni PR.

## Pedido del usuario, tal como lo escribió

{quoted}

## Criterios de aceptación

- AC-1: Se cumple el pedido del usuario.
- AC-2: Lo demás que ya hacían las pantallas tocadas sigue funcionando.
'''.format(title=value['title'],quoted='\n'.join('> '+line for line in value['text'].replace('\r\n','\n').split('\n')))
    if not value['clarifications']:return text
    return text+'''
## Aclaraciones escritas por Claude

Resumen de lo que el usuario respondió. Si algo contradice el pedido, prevalece el pedido.

'''+''.join(f'{n}. {v}\n' for n,v in enumerate(value['clarifications'],1))


def document(h,s):
    """The file is a view for the agents: editing it changes nothing, it is written again from the state."""
    target=h.jobdir(s['id'])/'request.md';text=render(s['request'])
    if not target.is_file() or target.read_text()!=text:
        temp=target.with_name('request.md.'+secrets.token_hex(4)+'.tmp')
        temp.write_text(text);temp.chmod(0o600);temp.replace(target)
    return target
