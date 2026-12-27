"""仅审设计结构和可选素材就绪状态。输入时间均为秒，区间左闭右开。"""
from pathlib import Path
from spoken_quote import idea, authored
from review_inputs import source_check, check_beats, task_version, check_timeline
import hashlib, json, math, subprocess, argparse, sys

def require(ok,msg):
    if not ok:
        raise ValueError(msg)

def check(brief,plan,base,ready=False):
    def number(v):
        return type(v) in (float,int) and math.isfinite(v)
    def interval(pair):
        a,b=pair
        require(number(a) and number(b) and 0<=a<b, '时间区间无效')
        return a,b
    def content(value):
        return isinstance(value,str) and value.strip().lower() not in ('','待定','待补','无','略','tbd','todo','...')
    def file(name):
        require(content(name),'缺文件名')
        f=(base/name).resolve()
        require(f.is_relative_to(base.resolve()) and f.is_file() and f.stat().st_size>0,'缺本地文件 '+name)
        return f
    if 'edit_mode' in brief or 'edit_reason' in brief:
        require(brief.get('edit_mode') in ('board_rebuild','screen_plus'),'未知剪辑方式')
        require(content(brief.get('edit_reason')),'缺少选择剪辑方式的理由')
    lo,hi=interval(brief['window'])
    require(content(brief["source"]),"缺时间来源")
    segs=brief['segments']
    require(segs and len(segs)==len(plan),'段数变化，回查上游任务清单')
    ids=[x['id'] for x in segs]
    require(len(set(ids))==len(ids) and ids==[x['id'] for x in plan],'段落遗漏、重复或顺序改变')
    layouts={'concept':set(),'hold':{'original'},'annotation':{'mark'},'line_art':{'inset','full'},'evidence':{'inset','full','float'}}
    prev=lo
    last=-1
    full=added=marks=0
    for task,row in zip(segs,plan):
        sid=task['id']
        a,b=interval(task['span'])
        require(a==prev and b<=hi,sid+' 上游区间有空缺或重叠')
        prev=b
        need=task['need']
        require(need in ('context','mechanism','proof','comparison','cause','structure'),sid+' 未知语义')
        require(all(content(v) for v in [task['cue'],task['question'],row['visible'],row['reason']]),sid+' 必须写观众问题、已有信息和选择理由')
        if need=='context':
            require(not task.get('anchors'),sid+' 含触发词的任务不得降为铺垫')
        opts={o['type']:o for o in row['options']}
        pick=row['pick']
        require(len(opts)==len(row['options']) and pick in opts and set(opts)<=layouts.keys(),sid+' 候选类型错误')
        require(row['layout'] in layouts[pick],sid+' 内容和布局不匹配')
        ideas=[o['idea'].strip() for o in opts.values()]
        require(all(content(v) and authored(v) for v in ideas) and len(set(map(idea, ideas)))==len(ideas),sid+' 候选重复或空白')
        if need!='context':
            require(len(opts)>=2,sid+' 关键段至少比较两种方案')
            if need=='proof':
                require('evidence' in opts or 'annotation' in opts,sid+' 缺真实证据候选')
                require(pick!='line_art',sid+' 不可用示意图冒充事实证据')
            else:
                require('line_art' in opts,sid+' 关系类段落未提交线稿候选')
        for kind,op in opts.items():
            if kind in ('evidence','annotation'):
                source_check(op['source'])
            if kind=='line_art':
                beats=op['beats']
                require(len(beats)>=2 and all(isinstance(x[2],str) and authored(x[2]) for x in beats) and len(set(idea(x[2]) for x in beats))==len(beats),sid+' 缺不同的画面动作')
                anchors=task['anchors']
                require(len(anchors)>=2,sid+' 缺上游触发词')
                t0=-1
                for t,word,action in beats:
                    require(number(t) and a<=t<b and t>t0 and content(word) and content(action),sid+' 动作时间或字段错误')
                    t0=t
                check_beats(task,op,file)
        if pick=='hold':
            require('range' not in row and 'asset' not in row,sid+' 原片不能申报新增画面')
            continue
        require(content(row['asset']),sid+' 未预留资产路径')
        start,end=interval(row['range'])
        require(a<=start<end<=b and start-last>=0.299999,sid+' 越界、重叠或间隔不足 0.3 秒')
        last=end
        if pick=='line_art':
            require(all(start<=t<end for t,_,_ in opts[pick]['beats']),sid+' 线稿动作在播放区间外')
        if pick=='annotation':
            marks+=end-start
        else:
            added+=end-start
        if row['layout']=='full':
            full+=end-start
        if ready:
            f=file(row['asset'])
            out=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=codec_type,duration','-of','json',str(f)]))
            stream=out['streams'][0]
            require(stream['codec_type']=='video', sid+' 缺画面流')
            if pick=='line_art' or f.suffix.lower() not in {'.png','.jpg','.jpeg','.webp'}:
                length=float(stream['duration'])
                require(math.isfinite(length) and length+0.05>=end-start,sid+' 动态素材太短')
    require(prev==hi,'未覆盖全部输入任务')
    require(brief.get('require_new_visual',True) is False or added>0,'任务要求新增镜头，全保留或只批注须退回')
    require(full/(hi-lo)<=0.25000001,'全屏超过 25%')
    result = dict(新增画面秒数=round(added,3),批注秒数=round(marks,3),全屏秒数=round(full,3),计划新增占比=round(added/(hi-lo)*100,1))
    if 'edit_mode' in brief:
        result['剪辑方式'] = brief['edit_mode']
    return result

def verify(brief,plan,approval=None,ready=False):
    require(not ready or approval,"必须先确认版本")
    spec=json.loads(brief.read_text())
    check_timeline(spec,brief.parent)
    lock=brief.with_suffix('.lock')
    if lock.exists() or approval:
        require(lock.read_text().strip()==task_version(spec),'任务清单变化，须重新审查语义分类和时间码')
    rows=json.loads(plan.read_text())
    report=check(spec,rows,plan.parent)
    digest=hashlib.sha256(json.dumps([spec,rows],sort_keys=True).encode())
    for row in rows:
        for op in row["options"]:
            if op["type"]=="line_art":
                for name in [op["sketch"],*op.get("frames",[])]:
                    digest.update(hashlib.sha256((plan.parent/name).read_bytes()).digest())
    if (brief.parent/'versions.lock').exists():
        from workflow_dependencies import appearance, fingerprint
        digest.update(fingerprint(appearance(brief.parent)).encode())
    version=digest.hexdigest()
    if approval:
        from project_approval import validate
        validate(brief.parent,json.loads(approval.read_text()),version)
    if ready:
        check(spec,rows,plan.parent,True)
    return spec,rows,version,report

def arguments(parser,required=False):
    parser.add_argument('--brief',type=Path,required=required)
    parser.add_argument('--plan',type=Path,required=required)
    parser.add_argument('--approval',type=Path,required=required)

ERRORS=(ArithmeticError,ValueError,TypeError,KeyError,IndexError,OSError,AttributeError,subprocess.CalledProcessError)
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('brief',type=Path)
    parser.add_argument('plan',type=Path)
    parser.add_argument('--approval',type=Path)
    parser.add_argument('--ready',action='store_true')
    args=parser.parse_args()
    try:
        _,_,v,result=verify(args.brief,args.plan,args.approval,args.ready)
    except ERRORS as err:
        print('退回',err,file=sys.stderr)
        sys.exit(2)
    print('版本',v)
    print('素材预检通过' if args.ready else '结构预检通过',result)
    print('记录与版本匹配' if args.approval else '待用户确认，不能合成')
