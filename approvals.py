"""Translate known server requests into bounded UI decisions and validate form answers."""
import json, math, re
from activity_cards import command_text
from controls095 import Notice

COMMAND='item/commandExecution/requestApproval'
FILE='item/fileChange/requestApproval'
PERMISSION='item/permissions/requestApproval'
MCP='mcpServer/elicitation/request'
OLD_COMMAND='execCommandApproval'
OLD_FILE='applyPatchApproval'
TITLES={COMMAND:'命令执行',FILE:'修改文件',PERMISSION:'额外权限',MCP:'工具确认',OLD_COMMAND:'命令执行',OLD_FILE:'修改文件'}

def describe(method,p,decisions,changes=None):
    label=TITLES[method];rules={};form=None;details=[]
    def add(k,v):
        if v is not None and v!='':details.append(k+'：'+(v if isinstance(v,str) else json.dumps(v,ensure_ascii=False,indent=2)))
    add('请求原因',p.get('reason'));add('工作目录',p.get('cwd'));add('环境',p.get('environmentId'))
    if method in (COMMAND,OLD_COMMAND):add('命令',p.get('command'))
    if method==COMMAND:
        if not (p.get('command') or p.get('networkApprovalContext') or p.get('additionalPermissions')):return None
        add('网络',p.get('networkApprovalContext'));add('附加权限',p.get('additionalPermissions'))
        choices,prefix=decisions(p)
        if prefix:rules['prefix']=prefix
        for item in p.get('availableDecisions') or []:
            if p.get('kind')=='humanCommand' or not isinstance(item,dict):continue
            rule=(item.get('applyNetworkPolicyAmendment') or {}).get('network_policy_amendment')
            if not isinstance(rule,dict) or set(rule)!={'host','action'} or not isinstance(rule['host'],str) or not rule['host'] or not rule['host'].isprintable() or rule['action'] not in ('allow','deny'):continue
            if p.get('proposedNetworkPolicyAmendments') and rule not in p['proposedNetworkPolicyAmendments']:continue
            key='network'+str(len(rules));rules[key]=rule;choices[key]={'applyNetworkPolicyAmendment':{'network_policy_amendment':rule}}
        replies={k:dict(decision=v) for k,v in choices.items()}
    elif method==FILE:
        if not changes and not p.get('grantRoot'):return None
        add('授权目录（可能持续到会话结束）',p.get('grantRoot'))
        add('文件操作',changes)
        add('范围','仅显示操作和路径，完整差异请在电脑核对。')
        replies={k:dict(decision=k) for k in ('accept','acceptForSession','decline','cancel')}
    elif method==PERMISSION:
        profile=p.get('permissions')
        if not isinstance(profile,dict) or not profile or not set(profile)<={'network','fileSystem'}:return None
        add('申请范围',profile)
        replies={'allowTurn':dict(permissions=profile,scope='turn'),'acceptForSession':dict(permissions=profile,scope='session'),'decline':dict(permissions={},scope='turn')}
    elif method in (OLD_FILE,OLD_COMMAND):
        add('授权目录',p.get('grantRoot'));add('变更',p.get('fileChanges'))
        replies={k:dict(decision=d) for k,d in [('accept','approved'),('acceptForSession','approved_for_session'),('decline',{'denied':{'rejection':'用户拒绝'}}),('cancel','abort')]}
    else:
        add('工具',p.get('serverName'));add('说明',p.get('message'))
        if p.get('mode')!='form' or not isinstance(p.get('requestedSchema'),dict):return None
        form=p['requestedSchema']
        if len(form.get('properties',{}))>24:return None
        replies={k:dict(action=k) for k in ('accept','decline','cancel')}
    text='\n'.join(details);screen=text+json.dumps([rules,form],ensure_ascii=False)
    if not replies or len(screen)>12000 or command_text({'command':screen}).startswith('此命令涉及敏感字段') or re.search(r'[\u202a-\u202e\u2066-\u2069]',screen):return None
    return dict(title=label,command=text,choices=list(replies),prefix=rules.get('prefix'),rules=rules,form=form),replies

def check_value(spec,v):
    kind=spec.get('type','string')
    if kind=='array':
        if not isinstance(v,list) or not (spec.get('minItems') or 0)<=len(v)<=(spec.get('maxItems') or 100):return False
        return all(check_value(spec.get('items') or {},x) for x in v)
    if kind=='boolean':return type(v) is bool
    if kind in ('number','integer'):
        if type(v) not in (int,float) or (kind=='integer' and type(v)!=int) or not math.isfinite(v):return False
        return (spec.get('minimum') is None or spec['minimum']<=v) and (spec.get('maximum') is None or v<=spec['maximum'])
    opts=spec.get('enum') or [o.get('const') for o in (spec.get('oneOf') or spec.get('anyOf') or [])]
    return kind=='string' and isinstance(v,str) and (not opts or v in opts) and (spec.get('minLength') or 0)<=len(v)<=(spec.get('maxLength') or 4000)

def response(card,options,choice,values):
    if not isinstance(choice,str) or choice not in options:raise Notice('审批选项无效，请重新核对。')
    result=dict(options[choice]);form=card.get('form')
    if form is not None and choice=='accept':
        props=form.get('properties') or {}
        if not isinstance(values,dict) or not set(values)<=set(props) or not set(form.get('required') or [])<=set(values):raise Notice('请核对工具必填项。')
        if not all(check_value(props[k],v) for k,v in values.items()):raise Notice('工具表单内容不符合要求。')
        result['content']=values
    return result
