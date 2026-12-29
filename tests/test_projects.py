"""Private project checks use disposable vaults and synthetic content only."""
import asyncio
import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx2
from fastapi import HTTPException
from pydantic_ai import Agent, ModelRetry
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from assistant import api
from assistant.library import Index, Point, answer, chunks, validate
from assistant.schedules import advance, tick
from assistant.vault import AgentSchedule, Answer, Document, Passage, Project, Schedule, Vault, uid

SECRET = 'Passphrase for a temporary vault.'
TEXT = 'Mina owns the handover. The deadline is Monday.'


class LibraryTests(unittest.TestCase):
    def test_long_text_and_overlap(self):
        text = 'pilot ' * 45_000 + 'The offshore launch is Thursday.'
        doc = Document(name='Plan', text=text, kind='file')
        parts = list(chunks(text))
        self.assertIn('launch', parts[-1])
        self.assertLessEqual(max(map(len, parts)), 1250)
        idx = Index(Project(name='pilot', items=[doc]))
        self.assertIn('Thursday', idx.search('offshore launch')[0].excerpt)
        self.assertEqual(idx.search('Midgard " OR * #'), [])

    def test_picks_separate_sources_before_multiple_passages(self):
        docs = [Document(name='pilot', text=('pilot review ' * count), kind='file') for count in (700, 50)]
        idx = Index(Project(name='a', items=docs))
        hits = idx.search('pilot review',limit=2)
        self.assertEqual({h.document for h in hits}, {d.id for d in docs})
        self.assertEqual(idx.search("unknownterm"), [])
        self.assertTrue(idx.search('Summarize', overview=True))
        self.assertFalse(idx.search('Summarize nonexistent Orion', overview=True))

    def test_invalid_claims_rejected(self):
        p = Passage(name='plan', excerpt=TEXT, document='a', section=1)
        for claim in [
            Point(statement='Handover on Monday', quote='Monday',source=12),
            Point(statement='Handover on Monday', quote='Missing here',source=1),
            Point(statement='Handover in 21 days', quote='Monday',source=1),
            Point(statement='Ask a different person.', quote='Monday',source=1),
        ]:
            with self.assertRaises(ModelRetry):
                validate([claim],[p])

    def test_missed_intervals_coalesce(self):
        s = Schedule(name='notes', kind='reminder', text='Check', due=datetime(2026,1,1,14).timestamp(), repeat='weekly')
        advance(s, datetime(2026,1,29,15).timestamp())
        self.assertEqual(datetime.fromtimestamp(s.due),datetime(2026,2,5,14))


class VaultTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'private.fold'
        self.v = Vault(self.path)
        self.calls = []
        async def respond(messages, info):
            self.assertFalse(info.function_tools)
            self.calls.append(messages[0].parts[0].content)
            return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {
                'points':[{'statement':'Mina owns the handover.', 'source':1,'quote':'Mina owns the handover.'}]})])
        self.state = SimpleNamespace(vault=self.v, slot=asyncio.Lock(), stopping=False,
                                     model=SimpleNamespace(state='ready'), agent=Agent(FunctionModel(respond)))
        self.enterContext(patch.object(api.app, 'state', self.state))
        self.client = await self.enterAsyncContext(httpx2.AsyncClient(transport=httpx2.ASGITransport(app=api.app),
            base_url='http://127.0.0.1:8765/api/projects/', headers={'X-Fold':'1'},trust_env=False))
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('unexpected network')))
        await self.unlock(True)
        self.pid = None
        self.pid = (await self.op('new', name='Private planning'))['projects'][0]['id']

    async def asyncTearDown(self):
        self.v.lock()

    async def unlock(self, create=False):
        r = await self.client.post('unlock',json={'create':create,'passphrase':SECRET})
        self.assertEqual(r.status_code,200)
        self.client.headers['x-fold-session'] = r.json()['token']
        return r.json()

    async def op(self, op, **args):
        r = await self.client.post('manage',json={'project':self.pid or '','op':op,**args})
        self.assertEqual(r.status_code,200)
        if op=='ask':
            return [json.loads(line) for line in r.text.splitlines()]
        return r.json()

    async def test_vault_round_trip_and_default_permissions(self):
        await self.op('add',kind='memory',name='Handover',text=TEXT)
        await self.op('lock')
        raw=self.path.read_bytes()
        for word in (SECRET, 'Private planning', 'Mina', 'Handover'):
            self.assertNotIn(word.encode(),raw)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertIsNone(self.v.data)
        self.assertIsNone(self.v.cipher)
        self.assertFalse(self.v.indexes)
        with self.assertRaises(HTTPException):
            await Vault(self.path).unlock('not this passphrase',False)
        copy=Vault(self.path)
        token=await copy.unlock(SECRET,False)
        self.assertEqual(copy.check(token).projects[0].items[0].text,TEXT)
        self.assertEqual(len(list(self.path.parent.iterdir())),1)

    async def test_workspace_returns_only_selected_project_metadata_without_extending_idle_time(self):
        project = self.v.data.projects[0]
        saved = Document(name='Brief', kind='chat', requires_memory=True, text=TEXT)
        file = Document(name='Plan.md', kind='file', text='Résumé')
        project.items = [saved, Document(name='Secret', kind='memory', text=TEXT), file]
        job = Schedule(name='Check progress', kind='ask', text=TEXT, due=time.time()+3600, repeat='weekly',
                       results=[Answer(question='Private', text=TEXT, sources=[])])
        project.schedules = [job]
        other = Project(name='Other', items=[Document(name='Private file', kind='file', text=TEXT)],
                        schedules=[Schedule(name='Other task', kind='reminder', text=TEXT, due=job.due, repeat='once')])
        self.v.data.projects.insert(0, other)
        self.v.data.agent_schedules = [
            AgentSchedule(id=uid(), name='Workflow', project=pid, graph='Private graph',
                          due=job.due, repeat='daily', enabled=False)
            for pid in (other.id, '', self.pid)]
        token = self.client.headers['x-fold-session']
        deadline = self.v.sessions[token] = time.monotonic()+60
        self.assertEqual(await self.op('workspace'), {
            'id': self.pid,
            'items': [{'id': saved.id, 'name': 'Brief', 'kind': 'chat', 'added': saved.added,
                       'requires_memory': True, 'size': len(TEXT)},
                      {'id': file.id, 'name': 'Plan.md', 'kind': 'file', 'added': file.added,
                       'requires_memory': False, 'size': 6}],
            'schedules': [{'id': job.id, 'name': job.name, 'due': job.due, 'enabled': True,
                           'completed': False, 'running': False}],
            'agents': [{'id': self.v.data.agent_schedules[-1].id, 'name': 'Workflow', 'enabled': False}],
        })
        self.assertEqual(self.v.sessions[token], deadline)
        self.assertFalse(self.calls)

    async def test_workspace_requires_a_current_session_and_known_project(self):
        self.assertEqual(await self.op('workspace'), {'id': self.pid, 'items': [], 'schedules': [], 'agents': []})
        for project in ('', 'missing'):
            r = await self.client.post('manage', json={'op': 'workspace', 'project': project})
            self.assertEqual(r.status_code, 404)
        self.v.sessions[self.client.headers['x-fold-session']] = 0
        r = await self.client.post('manage', json={'op': 'workspace', 'project': self.pid})
        self.assertEqual(r.status_code, 401)

    async def test_unmarked_unauthenticated_and_wrong_passphrase(self):
        for token in ('', 'invalid'):
            r=await self.client.post('manage',headers={'x-fold-session':token},json={'op':'list'})
            self.assertEqual(r.status_code,401)
            self.assertNotIn('Private planning',r.text)
        for body,code in [({'create':False,'passphrase':'entirely wrong password'},403),
                          ({'create':True,'passphrase':SECRET},409),
                          ({'create':True,'passphrase':'short'},422)]:
            r=await self.client.post('unlock',json=body)
            self.assertEqual(r.status_code,code)
            self.assertNotIn(body['passphrase'],r.text)
        self.assertEqual((await self.client.get('status')).json(),{'exists':True})
        self.assertEqual((await self.client.post('manage',headers={'x-fold':'0'},json={'op':'list'})).status_code,403)
        self.assertEqual((await self.client.post('index',headers={'x-project':self.pid,'x-fold-session':''},
                                                content=b'notice')).status_code,401)

    async def test_failed_write_rolls_back(self):
        raw=self.path.read_bytes()
        with patch('assistant.vault.os.replace',side_effect=OSError('private problem')):
            r=await self.client.post('manage',json={'op':'rename','name':'new','project':self.pid})
            self.assertEqual(r.status_code,503)
            self.assertNotIn('private problem',r.text)
        self.assertEqual(self.v.data.projects[0].name,'Private planning')
        self.assertEqual(self.path.read_bytes(),raw)
        self.assertEqual(len(list(self.path.parent.iterdir())),1)

    async def test_expired_tokens_do_not_allow_access_during_background_run(self):
        await self.op('background',enabled=True)
        for token in self.v.sessions:
            self.v.sessions[token]=0
        self.v.expire()
        self.assertIsNotNone(self.v.data)
        self.assertEqual((await self.client.post('manage',json={'op':'list'})).status_code,401)
        await self.unlock()
        await self.op('background',enabled=False)
        self.v.sessions.clear()
        tick(self.state)
        self.assertIsNone(self.v.data)

    async def test_new_index_handles_larger_file_than_chat(self):
        r=await self.client.post('index',headers={'x-project':self.pid,'x-filename':'long.txt'},
                                 content=b'hello '*15000+TEXT.encode())
        self.assertEqual(r.status_code,200)
        self.assertNotIn('Mina',r.text)
        matches=(await self.op('search',text='Mina'))['passages']
        self.assertGreater(matches[0]['section'],2)
        self.assertIn('Monday',matches[0]['excerpt'])
        await self.op('remove',item=matches[0]['document'])
        self.assertFalse((await self.op('search',text='Mina'))['passages'])

    async def test_project_boundary_quotes_delete(self):
        await self.op('add',name='Start',kind='memory',text=TEXT)
        other=(await self.op('new', name='Other'))['projects'][0]['id']
        await self.op('add',project=other,name='Different',text='James owns the handover.',kind='memory')
        events=await self.op('ask',text='Who owns the handover?')
        self.assertIn('Mina owns the handover. [1]',events[-1]['answer']['text'])
        self.assertNotIn('James',str(self.calls))
        self.assertEqual(len(self.calls),1)
        item=events[-1]['answer']['sources'][0]['document']
        invalid=await self.client.post('manage',json={'project':other,'op':'read','item':item})
        self.assertEqual(invalid.status_code,404)
        self.assertIn('Monday',(await self.op('read',item=item))['text'])
        await self.op('remove',item=item)
        self.assertNotIn('Mina',str(await self.op('list')))
        self.assertIn('error',(await self.op('ask',text='handover'))[-1])
        self.assertEqual(len(self.calls),1)

    async def test_memory_update_clears_outdated_citations_and_rebuilds_index(self):
        await self.op('add',name='Preferences',kind='memory',text=TEXT)
        item=(await self.op('ask',text='What do you remember about me?'))[-1]['answer']['sources'][0]['document']
        await self.op('edit',name='Current',item=item,kind='memory',text='Sara runs operations.')
        self.assertEqual(self.v.data.projects[0].answers,[])
        self.assertEqual((await self.op('search',text='Mina'))['passages'],[])
        self.assertTrue((await self.op('search',text='Sara'))['passages'])

    async def test_lock_revokes_all_tabs_and_prevents_delayed_publish(self):
        old=self.client.headers['x-fold-session']
        await self.unlock()
        self.assertEqual(len(self.v.sessions),2)
        await self.op('lock')
        with self.assertRaises(HTTPException):
            self.v.check(old)
        await self.unlock()
        self.assertEqual(len(self.v.sessions),1)
        with self.assertRaises(HTTPException):
            self.v.check(old)

    async def test_due_task_runs_exactly_once_and_survives_lock(self):
        await self.op('schedule',name='Reminder',kind='reminder',text=TEXT, due=time.time()-1)
        tick(self.state)
        tick(self.state)
        self.assertEqual(len(self.v.jobs),1)
        await asyncio.gather(*self.v.jobs.values())
        tick(self.state)
        self.assertFalse(self.v.jobs)
        await self.op('lock')
        job=(await self.unlock())['projects'][0]['schedules'][0]
        self.assertFalse(job['enabled'])
        self.assertEqual([a['text'] for a in job['results']],[TEXT])
        self.assertNotIn(b'Mina',self.path.read_bytes())

    async def test_scheduled_answer_can_be_cancelled_before_the_model_runs(self):
        await self.op('add',name='Plan',kind='memory',text=TEXT)
        result=await self.op('schedule',name='Brief',kind='ask',text='Who owns the handover?',due=time.time()+180)
        key=result['projects'][0]['schedules'][0]['id']
        async with self.state.slot:
            await self.op('run',item=key)
            self.assertIn(key,self.v.jobs)
            self.assertTrue((await self.op('workspace'))['schedules'][0]['running'])
            await self.op('pause',item=key)
        self.assertFalse(self.v.jobs)
        self.assertFalse(self.calls)
        await self.op('run',item=key)
        await asyncio.gather(*self.v.jobs.values())
        job=self.v.data.projects[0].schedules[0]
        self.assertFalse(job.enabled)
        self.assertIn('Mina',job.results[0].text)
        await self.op('unschedule',item=key)
        self.assertFalse(self.v.data.projects[0].schedules)

    async def test_background_meeting_runs_without_browser_and_keeps_source_local(self):
        await self.op('schedule',name='Draft follow-up',kind='meeting',text=TEXT, due=time.time()-1,repeat='daily')
        await self.op('background',enabled=True)
        self.v.sessions.clear()
        calls=[]
        async def workflow(agent, job):
            calls.append((job.kind,job.text,self.state.slot.locked()))
            yield api.packet(progress={'label':'Drafting'})
            yield api.packet(text='Follow up with Mina.')
            yield api.packet(done=True)
        with patch('assistant.schedules.run_workflow',workflow):
            tick(self.state)
            await asyncio.gather(*self.v.jobs.values())
        self.assertEqual(calls,[('meeting',TEXT,True)])
        self.assertFalse(self.v.sessions)
        job=self.v.data.projects[0].schedules[0]
        self.assertEqual(job.results[0].text,'Follow up with Mina.')
        self.assertGreater(job.due,time.time())
        self.assertNotIn(b'Mina',self.path.read_bytes())

    async def test_queued_task_cancelled_on_lock_then_catches_up_on_unlock(self):
        await self.op('add',kind='memory',name='Plan',text=TEXT)
        await self.op('schedule',name='Check project',kind='ask',text='Who owns the handover?',due=time.time()-1)
        tick(self.state)
        pending=list(self.v.jobs.values())
        self.v.lock()
        await asyncio.gather(*pending,return_exceptions=True)
        self.assertEqual(self.calls,[])
        await self.unlock()
        tick(self.state)
        await asyncio.gather(*self.v.jobs.values())
        self.assertEqual(len(self.calls),1)
        self.assertTrue(self.v.data.projects[0].schedules[0].completed)
