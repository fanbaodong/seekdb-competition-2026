"""Repackage existing authentic records; never generate participant answers."""
import hashlib
import json
from pathlib import Path
import subprocess

REPO = Path(__file__).resolve().parents[1]
SOURCE = 'c4936141c7c308bfd8f82f4bcee22e3762e6dc5d'

def git(*args):
    return subprocess.check_output(['git', *args], cwd=REPO)

def compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)

def select(obj, keys):
    return {key: obj[key] for key in keys if key in obj}

def remove_metadata(obj):
    if isinstance(obj, list):
        return [remove_metadata(item) for item in obj]
    if not isinstance(obj, dict):
        return obj
    omitted = {'started_at', 'started_at_utc', 'ended_at_utc', 'python_version',
               'author_of_script_and_test_inputs', 'origin_of_algorithm_idea',
               'agent_implementation_choice', 'created_export_container',
               'all_unread_trial_ids', 'source_sha256', 'binary_context',
               'binary_sha256', 'kind', 'authorship', 'design_author'}
    return {key: remove_metadata(value) for key, value in obj.items()
            if key not in omitted and not key.endswith('_sha256')}

def excerpt(identifier, original):
    obj = original
    if 'selection_model_check' in identifier:
        return {'input':obj['input_definition'],'counter_scope':obj['counter_definition'],
          'columns':['order','examined','fills','threshold_comparisons','replacements','rejections','heap_max','matches_full_sort'],
          'cases':[[c[k] for k in ['input_order','records_examined','initial_fills','threshold_comparisons','replacements','rejections','max_candidate_count','exact_order_and_distances_match']] for c in obj['cases']],
          'result_each':obj['cases'][0]['selected'],'limit':'Selection model with precomputed distances, not database time or vector-distance measurements.'}
    elif 'heap_model' in identifier or 'counterexample_model' in identifier:
        out={'trace_columns':['step','input','action','worst_pk','replacements','ranked_result']}
        for key in ('correct_model','distance_only_admission_model'):
            if key in obj:
                out[key]=[[step[k] for k in ['step','input','action','heap_top_key','replacement_count','ranked_result']] for step in obj[key]['trace']]
        if 'negative_controls' in obj:
            out['negative_controls'] = [select(c,['kind','result','replacements','detected','difference']) for c in obj['negative_controls']]
        out.update(select(obj,['first_divergence_step','passed']))
        return out
    elif 'actual_docker' in identifier:
        return {'image':obj['docker_image_inspect_id'],'columns':['prefix','full_sort_reference','exact_rows','ann_rows'],
          'scenarios':[{'id':s['id'],'results':[[p['prefix'],p['full_sort_reference'],p['modes']['exact']['rows'],p['modes']['ann']['rows']] for p in s['prefixes']]} for s in obj['scenarios']],
          'all_ok':all(p['modes'][m]['ok'] for s in obj['scenarios'] for p in s['prefixes'] for m in ('exact','ann'))}
    elif identifier.startswith('transaction-'):
        return select(obj,['passed','summary','case_columns','cases','all_unread_recovered_rows','all_unread_stdout_bytes_after_kill','all_tested_retries_correct'])
    elif 'cache-experiment' in identifier:
        operations = []
        repetitions=[]
        for op in obj['participant_sequence']['operations']:
            reduced=[op['sql'],select(op['response'],['ok','rows','affected_rows','error'])]
            if operations and operations[-1]==reduced: repetitions[-1]+=1
            else: operations.append(reduced);repetitions.append(1)
        timings={}
        for trial in obj['trials']:
            for r in trial['results']:
                timings.setdefault(r['scenario'],{}).setdefault(trial['variant'],[]).append(r['query_seconds'])
        return {'passed':obj['passed'],'query_sql':obj['participant_sequence']['query_sql'],
          'operations_sql_response':operations,'consecutive_repetitions':repetitions,
          'three_query_timings_seconds':timings,'warming_note':obj['warming_note']}
    elif identifier=='precision-overflow':
        return {'inputs':obj['inputs'],'passed':obj['passed'],'cases':[
          select(c,['dimensions','naive_float32_distances','naive_top1','actual_top1','passed','query_responses']) for c in obj['cases']]}
    elif 'protocol' in identifier and 'trials' in obj:
        keys=['variant','seed','write_seconds','query_seconds']
        columns=['variant','seed','write_s','query_s']
        if all('write_memory_peak' in t and 'query_memory_peak' in t for t in obj['trials']):
            keys+=['write_memory_peak','query_memory_peak']
            columns+=['write_peak_bytes','query_peak_bytes']
        return {'passed':obj['passed'],'each_trial':obj['each_trial'],'median':obj['median'],
          'columns':columns,'trials':[[t[k] for k in keys] for t in obj['trials']],
          **select(obj,['resource_medians','startup_medians'])}
    elif identifier == 'release-core-five.json':
        return select(obj,['passed','median'])
    elif 'release-' in identifier and 'stdout' in obj:
        return select(obj,['exit_code','stdout','stderr'])
    return remove_metadata(obj)

def build():
    source_raw = git('show', SOURCE+':agent/conversation.json')
    source = json.loads(source_raw)
    questions = json.loads(git('show', SOURCE+':docs/artifacts/learning-20261112/actual-questions.json'))
    question_ids = set(questions) | {'q1','q1-followup','q2','q3','tx-question'}
    data = {
      'synthetic':False,
      'title':'MiniVectorDB 真实学习记录：预测、验证、修正',
      'scope':{
        'source_commit':SOURCE,
        'record_dates':'2026-11-11 至 2026-11-12；2026-11-13 仅重新整理已有记录。',
        'authorship':'user 为参与者实际原文，未代答、改写或补答；assistant 问题为实际提问，反馈为此前 Agent 根据真实实验整理的技术说明。实现、测试和材料整理均由 Agent 完成。',
        'selection':'全部15条参与者发言和45条对话内容逐字保留。21份实验保留输入、关键实际输出与比较，去掉重复元数据、完整排序重复副本及部分逐轮诊断；不声称原始日志逐字完整。必要证据在本JSON内，外部附件仅供审计。',
        'history':'按问题组织，不冒充全局逐秒导出；旧实验属于各自开发阶段，不冒充当前源码的重跑。后续独立性能优化不归因于本问答。',
        'limits':'Agent说明或日志不替代参与者理解。没有自定分数或排名。材料重新打包不证明平台评审已成功；平台实际失败原因尚未提供。'
      },
      'actual_question_ids':sorted(question_ids),
      'conversations':[{'id':m['id'],'role':m['role'],'content':m['content']} for m in source['conversations']],
      'experiments':[],
      'limitations':source['attribution_and_limits'],
      'topic_groups':source['topic_groups'],
    }
    for experiment in source['experiments']:
        artifact = git('show', SOURCE+':'+experiment['artifact'])
        assert hashlib.sha256(artifact).hexdigest() == experiment['sha256']
        output = excerpt(experiment['id'],json.loads(experiment['output']))
        data['experiments'].append({'id':experiment['id'],'output':compact(output)})
        if any(item['pointer']==f"/experiments/{len(data['experiments'])-1}/summary" for item in source['evidence_locations']):
            data['experiments'][-1]['summary']=experiment['summary']
    data['evidence_locations'] = []
    # Preserve existing pointers/content, without supplying scores or instructions.
    for old in source['evidence_locations']:
        value=data
        for part in old['pointer'].split('/')[1:]:
            value=value[int(part)] if isinstance(value,list) else value[part]
        assert old['exact_excerpt'] in value
        data['evidence_locations'].append(old)
    assert [(m['id'],m['content']) for m in data['conversations']] == [(m['id'],m['content']) for m in source['conversations']]
    raw=(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')
    variants = {('ascii' if ascii else 'utf8')+'_'+str(indent):
      len((json.dumps(data,ensure_ascii=ascii,indent=indent,allow_nan=False)+'\n').encode())
      for ascii in (False,True) for indent in (None,2,4)}
    print(json.dumps({'raw_bytes':len(raw),'serialization_sizes':variants,'max_line_bytes':max(map(len,raw.splitlines()))}))
    assert max(variants.values()) < 120000, 'leave space under both decimal 128KB and 128KiB caps'
    assert max(map(len,raw.splitlines())) < 16000
    for name in ('agent/conversation.json','conversation.json'):
        (REPO/name).write_bytes(raw)
    digest=hashlib.sha256(raw).hexdigest()
    (REPO/'agent/material.sha256').write_bytes((digest+'  agent/conversation.json\n'+digest+'  conversation.json\n').encode())
    report={'passed':True,'source_commit':SOURCE,'source_sha256':hashlib.sha256(source_raw).hexdigest(),
        'material_sha256':digest,'bytes':len(raw),'serialization_sizes':variants,
        'max_line_bytes':max(map(len,raw.splitlines())),'all_45_conversation_contents_unchanged':True,
        'actual_user_messages':15,'historical_experiments':21,'exact_pointers_checked':len(data['evidence_locations']),
        'source_artifacts':[{k:e[k] for k in ('id','artifact','sha256')} for e in source['experiments']],
        'official_grade_simulated':False,'platform_root_cause_confirmed':False}
    destination=REPO/'docs/artifacts/release-20261113'
    destination.mkdir(parents=True,exist_ok=True)
    (destination/'material-validation.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(json.dumps(report))

if __name__=='__main__':
    build()
