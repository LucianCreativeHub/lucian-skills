import json,os,subprocess,sys,tempfile,unittest,uuid
from pathlib import Path

from unittest.mock import patch

SCRIPT=Path(__file__).resolve().parents[1]/'skills/handoff/scripts/handoff.py'
sys.path.insert(0,str(SCRIPT.parent))
import handoff
import offline_tokens

class Test(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        (self.root/'sessions').mkdir()
        self.sid=str(uuid.uuid4())
        self.path=self.make(self.sid,['订单统计','禁止跨库','分页','邮箱','Kafka','后续'])
    def make(self,sid,turns):
        p=self.root/'sessions'/('rollout-2026-'+sid+'.jsonl')
        with p.open('w',encoding='utf8') as f:
            def emit(k,**data):print(json.dumps(dict(type=k,payload=data)),file=f)
            emit('session_meta',id=sid)
            for n,t in enumerate(turns):
                emit('event_msg',type='task_started')
                emit('response_item',type='message',role='user',content=[dict(text=t)])
                emit('event_msg',type='item_completed',item=dict(type='UserMessage',id=n,content=[dict(text=t)]))
                emit('response_item',type='message',role='assistant',phase='commentary',content=[dict(text='NOT_ALLOWED')])
                emit('response_item',type='function_call_output',output='NOT_ALLOWED')
                emit('response_item',type='message',role='assistant',phase='final_answer',content=[dict(text='reply'+str(n))])
        return p
    def call(self,*args,sid=None,fail=False):
        p=subprocess.run([sys.executable,'-B','-S',str(SCRIPT),sid or self.sid,*args],env=dict(os.environ,CODEX_HOME=str(self.root)),capture_output=True)
        self.assertEqual(p.returncode!=0,fail,p.stderr)
        out=p.stdout.decode()
        self.assertNotIn('NOT_ALLOWED',out)
        return out
    def test_attachment_headers(self):
        for name in ('mentioned','pasted'):
            title='# Files '+name+' by the user:'
            files='## report.txt: C:\\docs\\report.txt\n\n## My request:\n检查附件'
            self.make(self.sid,[title+'\r\n\r\n'+files])
            out=self.call()
            self.assertNotIn(title,out)
            self.assertIn('检查附件',out)
            self.assertIn('report.txt',out)
            self.assertNotIn(title,self.call('--inspect'))
            self.call(title,fail=True)
            self.assertEqual(handoff.clean_text('U',title+'\n说明'),title+'\n说明')
            example='~~~\n'+title+'\n'+files+'\n~~~'
            self.assertEqual(handoff.clean_text('U',example),example)
            self.assertEqual(handoff.clean_text('A',title+'\n'+files),title+'\n'+files)

    def test_memory_metadata(self):
        tag=('<oai-mem-citation>\n<citation_entries>NOT_ALLOWED</citation_entries>\n'
             '<rollout_ids>example</rollout_ids>\n</oai-mem-citation>')
        with self.path.open('a',encoding='utf8') as f:
            for text in ('业务结论\n'+tag,tag):
                print(json.dumps(dict(type='response_item',payload=dict(type='message',
                    role='assistant',phase='final_answer',content=[dict(text=text)]))),file=f)
        self.assertIn('业务结论',self.call())
        self.assertEqual(json.loads(self.call('--stats'))['answers'],7)
        self.call('NOT_ALLOWED',fail=True)
        for text in (tag+'\n继续说明',tag[:-1],'示例 '+tag,'<oai-mem-citation>正文</oai-mem-citation>'):
            self.assertEqual(handoff.clean_text('A',text),text)
        self.assertEqual(handoff.clean_text('U',tag),tag)

    def test_link(self):
        b=self.path.read_bytes()
        self.assertEqual(self.call(sid='codex://threads/'+self.sid).count('订单统计'),1)
        self.assertEqual(self.path.read_bytes(),b)
    def test_topic(self):
        s=self.call('订单统计')
        self.assertIn('禁止跨库',s);self.assertNotIn('邮箱',s)
        self.call('missing',fail=True)
    def test_range(self):
        s=self.call('--range','1-2,6')
        self.assertNotIn('邮箱',s);self.assertIn('后续',s)
        self.call('--range','3-1',fail=True)
    def test_stats(self):
        with self.path.open('ab') as f:f.write(b'{')
        s=json.loads(self.call('--stats'))
        self.assertEqual((s['turns'],s['invalid']),(6,1))
    def test_preview(self):
        self.assertIn('page 1/',self.call('--inspect'))
        self.assertIn('REVIEW ONLY',self.call('--review'))
    def test_budget(self):
        self.make(self.sid,['长文本'*3000,'下一步'*2000])
        s=self.call('--budget','800')
        self.assertIn('截断',s)
        self.assertLessEqual(offline_tokens.load_counter()(s),800)
    def test_offline_full(self):
        text='中文开发记录'*600
        self.make(self.sid,[text])
        out=self.call()
        self.assertGreater(len(out.encode()),8000)
        self.assertIn(text,out)
        self.assertNotIn('部分内容已裁剪',out)
        self.assertEqual(json.loads(self.call('--stats'))['units'],'o200k')
    def test_offline_vectors(self):
        count=offline_tokens.load_counter()
        for text,expected in [('',0),('a'*10000,1250),(' '*8000,63),('👍'*500,500),
                ("don't I'LL I'd 订单详情 API.getURL() 中文𠮷",16),('<|endoftext|>',7),
                ('SELECT * FROM 商品 WHERE id=123456789;\r\n',11)]:
            self.assertEqual(count(text),expected)
    def test_bad_vocab(self):
        data=self.root/'bad.zlib'
        with patch.object(offline_tokens,'DATA',data):
            for missing in (True,False):
                if not missing:data.write_bytes(b'invalid')
                offline_tokens.load_counter.cache_clear()
                mode,count=handoff.counter()
                self.assertEqual(mode,'utf8-upper')
                self.assertEqual(count('中文'),6)
    def test_bad_id(self):
        self.call(sid='../x',fail=True)
        self.call(sid=str(uuid.uuid4()),fail=True)
        self.path.write_text('{}\n')
        self.call(fail=True)
    def test_redaction(self):
        self.make(self.sid,['Authorization: Bearer secretData','password=secretData'])
        self.assertNotIn('secretData',self.call())
    def test_chain(self):
        b=str(uuid.uuid4())
        self.make(b,['$handoff '+self.sid,'other'])
        self.assertNotIn('订单统计',self.call(sid=b))
        self.assertIn('订单统计',self.call('--chain',sid=b))
        self.make(self.sid,['$handoff '+b])
        self.call('--chain',fail=True)
    def test_followups(self):
        with self.path.open('a',encoding='utf8') as f:
            for i,text in [(11,'追加要求'),(11,'追加要求'),(12,'不能删除')]:
                item=dict(type='UserMessage',id=i,content=[dict(text=text)])
                print(json.dumps(dict(type='event_msg',payload=dict(type='item_completed',item=item))),file=f)
        s=self.call('--followups')
        self.assertEqual(s.count('追加要求'),1)
        self.assertIn('后续',s)
        self.assertIn('不能删除',s)
        self.assertNotIn('订单统计',s)
        self.assertIn('T6 U (+2)',self.call('--inspect','--followups'))
        stats=json.loads(self.call('追加要求','--stats','--followups'))
        self.assertEqual((stats['followup_turns'],stats['followups'],stats['selected']),(1,2,4))
        self.call('--followups','--range','1-5',fail=True)

    def test_no_followups(self):
        self.call('--followups',fail=True)
        self.call('--followups','--chain',fail=True)
        self.assertEqual(json.loads(self.call('--stats'))['followups'],0)

    def test_compacted(self):
        with self.path.open('a') as f:
            print(json.dumps(dict(type='compacted',payload=dict(replacement_history=[dict(encrypted_content='NOT_ALLOWED')]))),file=f)
        self.assertEqual(json.loads(self.call('--stats'))['compactions'],1)
        self.assertIn('订单统计',self.call())
if __name__=='__main__':unittest.main()

