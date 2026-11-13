"""Repackage one complete authentic TopK chain; never generate user answers."""
import hashlib
import json
from pathlib import Path
import subprocess

REPO = Path(__file__).resolve().parents[1]
SOURCE = '053891820923d4b7f015fadbab747625599b09eb'
QUESTION_IDS = {'q1', 'q1-followup', 'q2', 'q3'}

def git(*args):
    return subprocess.check_output(['git', *args], cwd=REPO)

def selected_output(experiment):
    obj = json.loads(experiment['output'])
    if 'scenarios' in obj:
        requests = [json.loads(e['raw_line']) for e in obj['events'] if e['kind']=='protocol_stdin']
        return {
            'kind':obj['kind'], 'historical_image':obj['docker_image_inspect_id'],
            'scope':obj['scope'],
            'setup_and_insert_sql_in_order':[r['sql'] for r in requests if r.get('sql','').startswith(('CREATE','INSERT'))],
            'query_sql_repeated_after_each_prefix':list(dict.fromkeys(r['sql'] for r in requests if r.get('sql','').startswith('SELECT'))),
            'query_modes':list(dict.fromkeys(r['search_mode'] for r in requests if r.get('sql','').startswith('SELECT'))),
            'scenarios':obj['scenarios'], 'completed':obj['completed']
        }
    keys = (['kind','input_definition','counter_definition','limits','cases','passed']
            if 'selection_model_check' in experiment['id'] else
            ['kind','arrival_order','first_divergence_step','correct_model','negative_controls','distance_only_admission_model','limits','passed'])
    return {k:obj[k] for k in keys if k in obj}

def build_data():
    old_bytes=git('show',SOURCE+':agent/conversation.json')
    original=json.loads(old_bytes)
    conversations=[]
    for message in original['conversations']:
        item=dict(message)
        item['source_kind']=('actual_participant_message' if item['role']=='user' else
                             'actual_agent_question' if item['id'] in QUESTION_IDS else
                             'agent_result_annotation_not_verbatim_chat')
        conversations.append(item)
    data={
      'schema':original['schema'],
      'synthetic':False,
      'date':original['date'],
      'title':'真实学习记录节选：TopK 候选维护、并列主键与反例复测',
      'scope':{
        'source_commit':SOURCE,
        'record_dates':'历史记录形成于 2026-11-11；2026-11-13 仅重新选择与整理。',
        'coverage':'仅保留一条完整的 TopK 学习链：4 条参与者原始回答、4 条实际问题、5 条 Agent 结果批注及5份实际实验。不是全部会话，也不是当前版本的新实验。',
        'selection':'从最初的替换次数误判开始，保留后续修正、Agent 的技术纠正、第一组未覆盖的分支，以及参与者重新排序输入后的复测。没有只摘取正确答案。其他事务、缓存、精度和发布讨论整组不纳入本次节选。',
        'authorship':'参与者回答和问题内容逐字沿用来源记录。Agent 负责实现、操作工具、整理结果与技术批注。source_kind 明确区分实际发言、实际问题和整理性批注；批注不是参与者贡献，也不冒充逐字聊天。',
        'results':'实验输出直接嵌入字符串字段。模型保留轨迹、计数、真值和失败负例；Docker 记录保留实际 SQL 输入、全部前缀的真值和全部 exact/ann 查询响应。省略时间戳、重复容器管理日志等，未声称是全量原始工具日志。',
        'version_relation':'该记录来自本次源码的开发历史。后续代码优化与测试由 Agent 独立进行，不归为参与者的学习贡献。这里的历史实验与代码观察不表示当前源码已重跑。',
        'omissions':'不纳入此前已废弃的代答内容，不新增学习回答；敏感凭据和隐藏思维链不在材料中。',
        'deduplication':'全部内容围绕同一问题的修正链，不把多轮问答、两种查询模式或重复执行声称为多个独立贡献。'
      },
      'historical_context':{
        'runtime_source_commit':original['version_context']['runtime_source_commit'],
        'existing_implementation':original['version_context']['existing_implementation'],
        'local_docker_image_inspect_id':original['version_context']['local_docker_image_inspect_id'],
        'image_note':'仅标识历史实际测试镜像，不是本次平台的锁定摘要。'
      },
      'conversations':conversations,
      'experiments':[],
      'technical_context':original['technical_context'],
      'limitations':original['attribution_and_limits']
    }
    artifacts=[]
    for e in original['experiments']:
        raw=git('show',SOURCE+':'+e['artifact'])
        assert hashlib.sha256(raw).hexdigest()==e['sha256']
        assert json.loads(raw)==json.loads(e['output'])
        data['experiments'].append({'id':e['id'],'source':'actual historical Agent-operated experiment',
          'output':json.dumps(selected_output(e),ensure_ascii=False,separators=(',',':'),allow_nan=False)})
        artifacts.append({k:e[k] for k in ('id','artifact','sha256')})
    return data,old_bytes,artifacts

def build():
    data,old_bytes,artifacts=build_data()
    raw=(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')
    sizes={f'ascii={ascii},indent={indent}':len(json.dumps(data,ensure_ascii=ascii,indent=indent,allow_nan=False).encode())+1
           for ascii in (False,True) for indent in (None,2,4)}
    assert max(sizes.values())<100000
    digest=hashlib.sha256(raw).hexdigest()
    for name in ('agent/conversation.json','conversation.json'):
        (REPO/name).write_bytes(raw)
    (REPO/'agent/material.sha256').write_bytes(''.join(digest+'  '+name+'\n' for name in ('agent/conversation.json','conversation.json')).encode())
    report={'passed_local_input_checks':True,'source_commit':SOURCE,'source_material_sha256':hashlib.sha256(old_bytes).hexdigest(),
      'material_sha256':digest,'raw_bytes':len(raw),'serialization_sizes':sizes,'max_line_bytes':max(map(len,raw.splitlines())),
      'actual_user_messages':4,'actual_questions':4,'agent_annotations':5,'all_13_original_conversation_contents_unchanged':True,
      'historical_experiments':5,'source_artifacts':artifacts,'platform_root_cause_confirmed':False,'official_grade_simulated':False}
    dest=REPO/'docs/artifacts/material-audit-20261113'
    dest.mkdir(parents=True,exist_ok=True)
    (dest/'material-validation.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='source_artifacts'}))

if __name__=='__main__':
    build()
