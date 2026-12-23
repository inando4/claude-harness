"""Scope decisions and extra cycles that the user confirms in the chat instead of a terminal.

The coordinator proposes the exact text or limit; nothing is recorded until the user answers after
reading it. Terminal confirmation keeps working for both.
"""
import json
import secrets
import time

SCOPES={'decision':'Se registra este texto tal cual: cambia la spec para quien implementa, para QA y para el PR.',
        'extend':'Cambia el límite total de ciclos de corrección de este trabajo; no aprueba nada más.'}


def consent_file(h,s):return h.jobdir(s['id'])/'order-consent.json'


def void(h,s):
    s.pop('orderRequest',None);consent_file(h,s).unlink(missing_ok=True)


def check(h,s,kind,value):
    return h.scope_text(s,value) if kind=='decision' else h.cycle_limit(s,value)


def ask(h,s,sid,kind,value):
    chat=h.runtime_module('conversation')
    h.require(s.get('conversation'),'Este trabajo no tiene conversación: el usuario lo confirma en una terminal, sin --session-id.')
    h.require(chat.session_id(h,sid)==s['conversation']['sessionId'],chat.mismatch(s))
    value=check(h,s,kind,value);prior=s.get('orderRequest') or {}
    if (prior.get('kind'),prior.get('value'))!=(kind,value):
        void(h,s);s['orderRequest']={'kind':kind,'value':value,'token':secrets.token_hex(4),'at':time.time()}
        h.save(s,kind+'_requested')
    token=s['orderRequest']['token'];h.runtime_module('consent').shown(h,sid,'order',s['id'],token)
    return {'job':s['id'],'kind':kind,'show':value if kind=='decision' else f'Límite total: {value} ciclos (ahora {s.get("maxCycles",h.config()["maxCorrectionCycles"])}).',
            'reply':'sí','code':'CONFIRMAR '+token,'scope':SCOPES[kind]}


def consent(h,sid,token,proof=None):
    """Beside the state, not inside it: a long verify may hold the job when the user answers."""
    s=h.runtime_module('conversation').own_job(h,sid,'orderRequest',token);request=s.get('orderRequest') or {}
    h.require(request.get('token')==token,'Confirmación vencida o de otra solicitud. Vuelve a mostrar la vigente.')
    h.atomic(consent_file(h,s),{'token':token,'sessionId':sid,'source':'UserPromptSubmit','at':time.time(),'proof':proof})
    return 'El usuario confirmó lo mostrado para '+s['id']+'. Ejecuta accept-order '+s['id']+' y continúa.'


def accept(h,s):
    request=s.get('orderRequest') or {};path=consent_file(h,s)
    given=json.loads(path.read_text()) if path.is_file() else {}
    h.require(s.get('conversation') and request.get('token') and given.get('source')=='UserPromptSubmit' and
              given.get('sessionId')==s['conversation']['sessionId'] and given.get('token')==request['token'] and
              given.get('at',0)>=request['at'],'Falta confirmación explícita del usuario en esta conversación para lo mostrado.')
    kind,value=request['kind'],check(h,s,request['kind'],request['value'])
    h.runtime_module('consent').verify(h,given['sessionId'],given.get('proof'),'CONFIRMAR '+request['token'],[str(value)])
    s.pop('orderRequest',None)
    result=h.record_decision(s,value) if kind=='decision' else h.record_limit(s,value)
    void(h,s)
    return dict(result,job=s['id'],stage=s['stage'])
