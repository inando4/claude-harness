"""Plain answers: lista, apruebo and sí confirm only what the user just saw and typed."""
import datetime
import json
from pathlib import Path
import time
import unittest
from unittest.mock import patch
import uuid

import test_conversation as conversation
import test_correction as correction
import test_spec_readiness as readiness

h = conversation.h
SID, OTHER = conversation.SID, conversation.OTHER


class Transcript:
    """What Claude Code writes: assistant text, and prompts with who wrote them."""
    def __init__(self, folder, sid=SID):
        self.path = Path(folder)/(sid+'.jsonl'); self.path.parent.mkdir(parents=True, exist_ok=True); self.path.touch(); self.sid = sid

    def add(self, **row):
        row.setdefault('timestamp', datetime.datetime.now(datetime.timezone.utc).isoformat().replace('+00:00', 'Z'))
        with self.path.open('a') as f: f.write(json.dumps(row)+'\n')

    def says(self, text, **extra): self.add(type='assistant', message={'content': [{'type': 'text', 'text': text}]}, **extra)

    def event(self, text, source='typed', kind='human', written=True, meta=False):
        prompt = str(uuid.uuid4())
        if written: self.add(type='user', promptId=prompt, promptSource=source, origin={'kind': kind}, isMeta=meta, message={'content': text})
        return {'hook_event_name': 'UserPromptSubmit', 'session_id': self.sid, 'prompt': text, 'prompt_id': prompt, 'transcript_path': str(self.path)}


class Base:
    def talk(self, folder, sid=SID): self.log = Transcript(folder, sid)
    def say(self, text, **kwargs): return h.runtime_module('conversation').prompt(self.ctx, self.log.event(text, **kwargs))


class WordTests(unittest.TestCase):
    def test_only_the_whole_message_counts(self):
        normal = h.runtime_module('consent').normal
        for text in ('sí', 'Si', ' SÍ. ', '¡Sí!', 'si\n'): self.assertEqual(normal(text), 'si')
        for text in ('Apruebo', 'APRUEBO.', '¡apruebo!'): self.assertEqual(normal(text), 'apruebo')
        self.assertEqual(normal('Lista  y\nempieza.'), 'lista y empieza')
        for text in ('sí bro', 'Ok, sí', 'si, por favor.'): self.assertEqual(normal(text), 'si')
        for text in ('ok bro, apruebo', 'apruebo bro, gracias!'): self.assertEqual(normal(text), 'apruebo')
        words = h.runtime_module('consent').WORDS
        for text in ('sí?', '¿apruebo?', 'sí, pero cambia el color', 'no apruebo', 'apruebo todo', 'lista de cambios', 'lista y empieza mañana', '"sí"', '> sí', 'sì señor', 'sí bro pero espera', 'ok', 'bro', 'gracias', ''):
            self.assertNotIn(normal(text), words, text)


class DeliveryTests(Base, unittest.TestCase):
    def setUp(self):
        self.fx = conversation.ConversationTests(); self.fx.setUp(); self.ctx = self.fx.ctx; self.talk(self.fx.fixture.root/'.harness/log')

    def tearDown(self): self.fx.tearDown()
    def show(self): value = conversation.chat.request(self.ctx, self.job()); self.log.says('Resumen. Si estás conforme, responde «apruebo».'); return value
    def job(self): return h.load(self.fx.s['id'])
    def accept(self, wait=0):
        s = self.job(); module = h.runtime_module('consent'); verify = module.verify
        module.verify = lambda *args: verify(*args, wait=wait)
        with patch.object(h, 'runtime_module', side_effect=lambda name, real=h.runtime_module: module if name == 'consent' else real(name)):
            conversation.chat.accept(self.ctx, s)
        return s

    def test_apruebo_accepts_the_shown_delivery(self):
        value = self.show(); self.assertEqual(value['reply'], 'apruebo'); self.assertRegex(value['code'], '^APROBAR [a-f0-9]{8}$')
        self.assertIn('confirmó la entrega', self.say('Apruebo.'))
        self.assertEqual(self.accept()['stage'], 'documenting')

    def fixes_on(self):
        fixer = h.runtime_module('auto_fix'); fixer.enabled = lambda h: True
        return patch.object(h, 'runtime_module', side_effect=lambda name, real=h.runtime_module: fixer if name == 'auto_fix' else real(name))

    def test_automatic_fixes_need_their_scope_in_front_of_the_user(self):
        with self.fixes_on():
            value = self.show(); self.assertIn('sin volver a preguntarte', value['scope'])
            self.say('apruebo'); self.assertNotIn('autoFix', self.accept()['approval'])

    def test_automatic_fixes_are_authorized_by_the_shown_scope(self):
        with self.fixes_on():
            value = self.show(); self.log.says('**Autoriza:** ' + value['scope'])
            self.say('apruebo'); self.assertTrue(self.accept()['approval']['autoFix'])

    def test_a_question_in_between_does_not_void_an_unequivocal_word(self):
        self.show(); self.assertIsNone(self.say('¿y en el celular?')); self.log.says('También.')
        self.assertIn('confirmó la entrega', self.say('apruebo')); self.assertEqual(self.accept()['stage'], 'documenting')

    def test_other_words_and_sentences_approve_nothing(self):
        self.show()
        for text in ('ok', 'apruebo pero cambia el color', 'lista'): self.say(text)
        self.show(); self.assertIn('debe escribir «apruebo»', self.say('sí'))
        self.assertNotIn('userConsent', self.job())

    def test_without_a_request_the_message_is_ordinary(self):
        for text in ('apruebo', 'sí', 'lista'): self.assertIsNone(self.say(text))
        self.show(); s = self.job(); h.feedback(s, 'corregir')
        self.assertIn('No se registró', self.say('apruebo')); self.assertNotIn('userConsent', self.job())

    def test_messages_nobody_typed_are_rejected_and_the_code_still_works(self):
        for kwargs in ({'source': 'system', 'kind': 'peer', 'meta': True}, {'source': 'system', 'kind': 'task-notification'},
                       {'source': 'sdk', 'kind': None}, {'source': None, 'kind': None}, {'written': False}):
            value = self.show(); self.say('apruebo', **kwargs)
            with self.assertRaisesRegex(h.Blocked, value['code']): self.accept()
            self.assertNotIn('approval', self.job())
        self.say(value['code'], source='sdk', kind=None); self.assertEqual(self.accept()['stage'], 'documenting')

    def test_an_answer_queued_before_seeing_the_request_is_rejected(self):
        self.show(); self.say('apruebo', source='queued')
        with self.assertRaisesRegex(h.Blocked, 'antes de ver la solicitud'): self.accept()

    def test_a_request_that_was_not_shown_is_rejected(self):
        conversation.chat.request(self.ctx, self.job()); self.say('apruebo')
        with self.assertRaisesRegex(h.Blocked, 'no se mostró completa'): self.accept()

    def test_a_missing_or_foreign_transcript_proves_nothing(self):
        for change in ({'transcript_path': None}, {'prompt_id': None}, {'transcript_path': str(self.log.path.with_name(OTHER+'.jsonl'))}):
            self.show(); conversation.chat.prompt(self.ctx, dict(self.log.event('apruebo'), **change))
            with self.assertRaisesRegex(h.Blocked, 'APROBAR'): self.accept()

    def test_the_transcript_may_arrive_late(self):
        import threading
        self.show(); event = self.log.event('apruebo', written=False); conversation.chat.prompt(self.ctx, event)
        timer = threading.Timer(.4, lambda: self.log.add(type='user', promptId=event['prompt_id'], promptSource='typed', origin={'kind': 'human'}, message={'content': 'apruebo'}))
        timer.start(); self.assertEqual(self.accept(wait=5)['stage'], 'documenting'); timer.join()

    def test_a_changed_delivery_needs_another_answer(self):
        self.show(); self.say('apruebo')
        with patch.object(h, 'version', return_value='changed'), self.assertRaises(h.Blocked): self.accept()

    def test_another_conversation_cannot_answer(self):
        self.show(); other = Transcript(self.log.path.parent, OTHER)
        self.assertIsNone(conversation.chat.prompt(self.ctx, other.event('apruebo'))); self.assertNotIn('userConsent', self.job())


class OrderTests(Base, unittest.TestCase):
    TEXT = 'AC-3: solo cuenta la lista cerrada; «otras» quedan fuera'

    def setUp(self):
        self.fx = conversation.ConversationTests(); self.fx.setUp(); self.ctx = self.fx.ctx; self.talk(self.fx.fixture.root/'.harness/log')
        self.mod = h.runtime_module('order'); s = self.fx.s; s.update(stage='paused', cycles=15); h.save(s, 'paused')

    def tearDown(self): self.fx.tearDown()
    def job(self): return h.load(self.fx.s['id'])
    def ask(self, kind='decision', value=None, text=None):
        shown = self.mod.ask(self.ctx, self.job(), SID, kind, value or self.TEXT); self.log.says(text or 'Se registrará: **'+shown['show']+'** ¿Confirmas?'); return shown

    def accept(self): return self.mod.accept(self.ctx, self.job())

    def test_yes_records_the_literal_text(self):
        shown = self.ask(); self.assertEqual((shown['show'], shown['reply']), (self.TEXT, 'sí'))
        self.assertIn('accept-order', self.say('Sí')); self.assertNotIn('scopeDecisions', self.job())
        self.assertEqual(self.accept()['text'], self.TEXT); self.assertEqual(self.job()['scopeDecisions'][0]['text'], self.TEXT)
        with self.assertRaises(h.Blocked): self.accept()

    def test_yes_extends_the_limit(self):
        self.ask('extend', 20); self.say('sí'); self.accept(); self.assertEqual((self.job()['maxCycles'], self.job()['stage']), (20, 'implementing'))
        with self.assertRaisesRegex(h.Blocked, 'mayor'): self.ask('extend', 20)

    def test_yes_only_answers_what_was_shown_right_before(self):
        self.ask(); self.assertIsNone(self.say('¿qué cambia para QA?')); self.log.says('Nada más. ¿Te explico otra cosa?')
        self.assertIn('no se mostró justo antes', self.say('sí'))
        with self.assertRaisesRegex(h.Blocked, 'Falta confirmación'): self.accept()
        self.ask(); self.say('sí'); self.accept(); self.assertEqual(len(self.job()['scopeDecisions']), 1)

    def test_a_message_from_someone_else_also_closes_the_turn(self):
        self.ask(); self.say('Another session writes', source='system', kind='peer', meta=True); self.assertIn('no se mostró justo antes', self.say('sí'))

    def test_a_text_different_from_the_shown_one_is_not_recorded(self):
        self.ask(text='Voy a anotar que se quita la validación. ¿Confirmas?'); self.say('sí')
        with self.assertRaisesRegex(h.Blocked, 'no se mostró completa'): self.accept()
        self.assertNotIn('scopeDecisions', self.job())

    def test_the_last_proposal_replaces_the_previous_one(self):
        first = self.ask(); second = self.ask(value='AC-4: queda fuera'); self.assertNotEqual(first['code'], second['code'])
        with self.assertRaises(h.Blocked): self.say(first['code'])
        self.ask(value='AC-4: queda fuera'); self.say('sí'); self.assertEqual(self.accept()['text'], 'AC-4: queda fuera')

    def test_code_other_session_and_closed_stage(self):
        shown = self.ask()
        with self.assertRaises(h.Blocked): self.mod.ask(self.ctx, self.job(), OTHER, 'decision', self.TEXT)
        self.say(shown['code'], source='sdk', kind=None); s = self.job(); s.update(stage='documenting', approval={'version': 'v'}); h.save(s, 'approved')
        with self.assertRaisesRegex(h.Blocked, 'antes de la aprobación'): self.accept()


class SpecTests(Base, unittest.TestCase):
    def setUp(self):
        self.fx = readiness.SpecReadinessTests(); self.fx.setUp(); self.ctx = self.fx.ctx; self.talk(self.fx.root/'.harness/log')
        (self.fx.root/'specs/other.md').write_text('# Other\n\nEstado: borrador\n\n## Criterios\nAC-1: x.\n')

    def tearDown(self): self.fx.tearDown()
    def show(self, spec='specs/feature.md'): value = self.fx.mod.request(self.ctx, spec, SID); self.log.says('Responde «lista» o «lista y empieza».'); return value
    def accept(self, spec='specs/feature.md'): return self.fx.mod.accept(self.ctx, spec, SID)

    def test_lista_enables_without_starting(self):
        shown = self.show(); self.assertEqual((shown['reply'], shown['replyAndStart']), ('lista', 'lista y empieza'))
        self.assertIn('No inicies', self.say('lista')); result = self.accept(); self.assertTrue(result['authorized']); self.assertNotIn('next', result)

    def test_lista_y_empieza_orders_the_start_only_in_this_conversation(self):
        self.show(); self.assertIn('también pidió empezar'.lower(), self.say('Lista y empieza').lower())
        self.assertIn('start specs/Ready/feature.md', self.accept()['next']); self.assertIn('start', self.accept()['next'])
        self.assertNotIn('next', self.fx.mod.settled(self.ctx, 'specs/Ready/feature.md', OTHER))

    def test_two_shown_specs_need_the_right_one_again(self):
        self.show(); self.show('specs/other.md'); self.assertIn('varias specs', self.say('lista'))
        for spec in ('specs/feature.md', 'specs/other.md'):
            with self.assertRaises(h.Blocked): self.accept(spec)
        self.show('specs/other.md'); self.say('lista'); self.assertTrue(self.accept('specs/other.md')['authorized'])
        with self.assertRaises(h.Blocked): self.accept()

    def test_an_edit_after_showing_it_expires_the_word(self):
        self.show(); self.fx.path.write_text(self.fx.path.read_text()+'\nAC-2: more.\n')
        self.assertIn('No se registró', self.say('lista'))
        with self.assertRaises(h.Blocked): self.accept()

    def test_yes_does_not_enable_a_spec(self):
        self.show(); self.assertIn('«lista»', self.say('sí'))
        with self.assertRaises(h.Blocked): self.accept()


class CorrectionAnswerTests(Base, unittest.TestCase):
    def setUp(self):
        self.fx = correction.CorrectionTests(); self.fx.setUp(); self.ctx = self.fx.ctx; self.talk(self.fx.fx.root/'.harness/log', correction.SID)

    def tearDown(self): self.fx.tearDown()

    def says(self, shown): self.log.says('Diff: ' + ' '.join(v['diff'] for v in shown['repositories'].values()))

    def test_yes_without_seeing_the_correction_delivers_nothing(self):
        self.fx.edit(); self.fx.review(); self.log.says('¿Lo subo?'); self.say('sí')
        with self.assertRaisesRegex(h.Blocked, 'no se mostró completa'): self.fx.mod.accept(self.ctx, self.fx.s)
        self.assertEqual(self.fx.remote(), self.fx.published)

    def test_yes_delivers_the_shown_correction_only_once(self):
        self.fx.edit(); shown = self.fx.review(); self.assertEqual(shown['reply'], 'sí'); self.says(shown)
        self.assertIn('accept-correction', self.say('sí')); self.fx.mod.accept(self.ctx, self.fx.s)
        self.assertEqual(self.fx.s['stage'], 'awaiting_ci'); self.assertEqual(self.fx.remote(), self.fx.item()['commit'])
        self.assertIsNone(self.say('sí'))

    def test_an_edit_after_yes_expires_it(self):
        self.fx.edit(); self.says(self.fx.review()); self.say('sí'); self.fx.edit('something else')
        with self.assertRaisesRegex(h.Blocked, 'ya no vale'): self.fx.mod.accept(self.ctx, self.fx.s)
        self.assertEqual(self.fx.remote(), self.fx.published)


if __name__ == '__main__': unittest.main()
