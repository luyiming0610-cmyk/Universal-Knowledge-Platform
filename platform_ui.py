"""Additional panels in the existing Streamlit workbench."""
import json
import requests
import streamlit as st
from workbench_ui import api

def call(method,path,**kwargs):
    try: return api(method,path,**kwargs)
    except requests.RequestException as exc:
        st.error(str(exc)); return None

def render_overview(kb, zh):

    def tr(cn, en):
        return cn if zh else en

    st.title(tr("工作台", "Workbench"))

    st.caption(
        tr("当前知识库", "Knowledge base")
        + " / " + kb
    )

    data = call(
        "GET",
        f"/platform/{kb}/overview",
    )

    if not data:
        return

    labels = [
        ("文档", "Documents", "documents"),
        ("文本块", "Chunks", "chunks"),
        ("运行任务", "Running tasks", "running_tasks"),
        ("待审核知识", "Pending claims", "pending_claims"),
        ("待处理反馈", "Feedback", "pending_feedback"),
    ]

    columns = st.columns(5)

    for column, (cn, en, key) in zip(columns, labels):

        with column:
            st.metric(tr(cn, en), data[key])

    st.write("")

    left, right = st.columns([1.5, 1])

    with left:

        with st.container(border=True):

            st.subheader(
                tr("知识库概览", "Knowledge overview")
            )

            docs = call(
                "GET",
                f"/knowledge-bases/{kb}/documents",
            )

            if docs is not None:

                items = docs["documents"]

                indexed = sum(
                    item["indexed"] for item in items
                )

                st.progress(
                    indexed / len(items)
                    if items else 0.0
                )

                st.caption(
                    tr("已索引文档", "Indexed documents")
                    + f" · {indexed}/{len(items)}"
                )

                if items:

                    st.dataframe(
                        [
                            {
                                tr("文件", "File"): x["source"],
                                tr("状态", "Status"): (
                                    tr("已索引", "Indexed")
                                    if x["indexed"]
                                    else tr("待更新", "Pending")
                                ),
                                "KB": round(
                                    x["size_bytes"] / 1024,
                                    1,
                                ),
                            }
                            for x in items[:8]
                        ],
                        hide_index=True,
                        width="stretch",
                    )

                else:

                    st.caption(
                        tr("暂无文档", "No documents")
                    )

    with right:

        with st.container(border=True):

            st.subheader(
                tr("系统状态", "System status")
            )

            health = call("GET", "/health")

            if health:

                st.write(
                    tr("API 服务", "API service")
                )

                st.success(
                    tr("已连接", "Connected")
                )

                st.write(
                    tr("大模型配置", "LLM configuration")
                )

                if health.get("llm_key_configured"):

                    st.success(
                        tr("已配置", "Configured")
                    )

                else:

                    st.warning(
                        tr("尚未配置", "Not configured")
                    )

                st.caption(
                    tr("向量模型", "Embedding model")
                )

                st.text(
                    health.get("embedding_model", "-")
                )

    role = st.session_state.get(
        "identity", {}
    ).get("role")

    if role in {"Administrator", "Editor"}:

        with st.container(border=True):

            st.subheader(
                tr("最近任务", "Recent tasks")
            )

            tasks = call(
                "GET",
                f"/platform/{kb}/tasks",
            )

            if tasks and tasks["tasks"]:

                st.dataframe(
                    [
                        {
                            tr("任务", "Task"): x["kind"],
                            tr("状态", "Status"): x["status"],
                            tr("进度", "Progress"): x["progress"],
                            tr("创建时间", "Created"): x["created_at"],
                        }
                        for x in tasks["tasks"][:6]
                    ],
                    hide_index=True,
                    width="stretch",
                )

            else:

                st.caption(
                    tr("暂无任务", "No recent tasks")
                )

def render_wiki(kb,zh):
    st.title('知识 Wiki' if zh else 'Knowledge Wiki')
    documents=call('GET',f'/knowledge-bases/{kb}/documents')
    sources=[x['source'] for x in documents['documents']] if documents else []
    source=st.selectbox('来源文件' if zh else 'Source file',sources,key='wiki_source') if sources else None
    if st.button('编译来源' if zh else 'Compile source',disabled=not source):
        result=call('POST',f'/platform/{kb}/tasks',json={'kind':'wiki_compile','payload':{'source':source}})
        if result: st.json({'task_id':result['id'],'status':result['status']})
    data=call('GET',f'/wiki/{kb}/claims')
    if data:
        claims=[x for x in data['claims'] if source is None or x.get('source')==source]
        st.dataframe([{'ID':x['id'],'Subject':x['subject'],'Predicate':x['predicate'],'Value':x['value'],'Status':x['review_status']} for x in claims],width='stretch',hide_index=True)
        if claims:
            selected=st.selectbox('知识条目' if zh else 'Claim',[x['id'] for x in claims])
            item=next(x for x in claims if x['id']==selected)
            st.write(f"{item['subject']} · {item['predicate']} · {item['value']}")
            st.caption(('原文证据：' if zh else 'Original evidence: ')+item['evidence'])

def render_graph(kb,zh):
    st.title('知识图谱' if zh else 'Knowledge graph')
    if st.button('构建图谱' if zh else 'Build graph'):
        result=call('POST',f'/platform/{kb}/graph/build')
        if result: st.write(result['id'])
    relation=st.text_input('关系类型筛选' if zh else 'Relation filter')
    data=call('GET',f'/platform/{kb}/graph',params={'relation_type':relation} if relation else None)
    if not data:return
    hide_history=st.checkbox('隐藏历史节点' if zh else 'Hide historical nodes',value=True)
    nodes={x['id']:x for x in data['nodes'] if not hide_history or x.get('state')=='approved'}
    visible_edges=[x for x in data['edges'] if x['source_id'] in nodes and x['target_id'] in nodes]
    st.echarts_chart({"tooltip":{},"series":[{"type":"graph","layout":"force","roam":True,
        "label":{"show":True},"force":{"repulsion":160},
        "data":[{"id":str(n['id']),"name":n['name'],"symbolSize":35,
                 "itemStyle":{"color":"#D7D2C9"}} for n in nodes.values()],
        "links":[{"source":str(e['source_id']),"target":str(e['target_id']),
                  "name":e['relation_type']} for e in visible_edges],
        "edgeLabel":{"show":True,"formatter":"{b}"}}]},height=500,
        alt="Knowledge entities and evidence-backed relationships")
    if nodes:
        selected=st.selectbox('节点详情' if zh else 'Node details',list(nodes),format_func=lambda x:nodes[x]['name'])
        st.write(nodes[selected]['name'])
        st.caption(f"{nodes[selected]['kind']} · {nodes[selected]['state']}")
        neighbors=call('GET',f'/platform/{kb}/graph/neighbors/{selected}')
        if neighbors: st.dataframe([{'From':nodes.get(x['source_id'],{}).get('name',x['source_id']),'Relation':x['relation_type'],'To':nodes.get(x['target_id'],{}).get('name',x['target_id'])} for x in neighbors['edges']],width='stretch',hide_index=True)
    kind=st.selectbox('影响起点' if zh else 'Impact origin',['document','claim'])
    identifier=st.text_input('来源或条目 ID' if zh else 'Source or claim ID')
    depth=st.slider('深度' if zh else 'Depth',1,10,4)
    if st.button('分析影响' if zh else 'Analyze impact',disabled=not identifier):
        result=call('GET',f'/platform/{kb}/graph/impact',params={'kind':kind,'identifier':identifier,'depth':depth})
        if result: st.json(result)
    if data['impacts']: st.dataframe(data['impacts'],width='stretch',hide_index=True)

def render_governance(kb, zh):

    def tr(cn, en):
        return cn if zh else en

    st.title(tr("知识治理", "Governance"))

    role = st.session_state.get(
        "identity",
        {},
    ).get("role", "Viewer")

    can_review = role in {
        "Administrator",
        "Reviewer",
    }

    data = call("GET", f"/wiki/{kb}/claims")

    if not data:
        return

    claims = data["claims"]

    claim_map = {
        str(item["id"]): item
        for item in claims
    }

    def describe(item):

        return (
            f"#{item['id']} · "
            f"{item['subject']} "
            f"{item['predicate']} "
            f"{item['value']}"
        )

    def is_current_approved(item):

        return (
            item.get("review_status") == "approved"
            and item.get("revision_state") == "current"
        )

    status = st.selectbox(
        tr("审核状态", "Review status"),
        ["all", "pending", "approved", "rejected"],
        key=f"governance_status_{kb}",
    )

    filtered = [
        item for item in claims
        if status == "all"
        or item["review_status"] == status
    ]

    st.dataframe(
        [
            {
                "ID": item["id"],
                tr("主体", "Subject"): item["subject"],
                tr("关系", "Predicate"): item["predicate"],
                tr("内容", "Value"): item["value"],
                tr("来源", "Source"): item.get("source"),
                tr("版本", "Version"): item.get("version"),
                tr("状态", "Status"): item["review_status"],
            }
            for item in filtered
        ],
        width="stretch",
        hide_index=True,
    )

    pending = [
        item for item in claims
        if item["review_status"] == "pending"
        and item.get("revision_state") == "current"
    ]

    # 知识人工审核

    if pending and can_review:

        st.subheader(tr("知识审核", "Review knowledge"))

        selected = st.selectbox(
            tr("待审核知识", "Pending knowledge"),
            [str(item["id"]) for item in pending],
            format_func=lambda value: describe(
                claim_map[value]
            ),
            key=f"claim_review_{kb}",
        )

        item = claim_map[selected]

        st.caption(tr("原始证据", "Original evidence"))
        st.text(item["evidence"])

        with st.form(f"claim_form_{kb}_{selected}"):

            decision = st.radio(
                tr("审核决定", "Decision"),
                ["approved", "rejected"],
                format_func=lambda value: {
                    "approved": tr("通过", "Approve"),
                    "rejected": tr("拒绝", "Reject"),
                }[value],
            )

            reason = st.text_area(
                tr("审核原因", "Review reason")
            )

            submitted = st.form_submit_button(
                tr("提交审核", "Submit review")
            )

        if submitted and reason.strip():

            result = call(
                "POST",
                f"/wiki/{kb}/claims/{selected}/review",
                json={
                    "decision": decision,
                    "reason": reason.strip(),
                },
            )

            if result is not None:
                st.rerun()

    # 冲突候选

    if st.button(
        tr("检测冲突候选", "Find conflicts"),
        key=f"conflicts_{kb}",
    ):

        result = call(
            "GET",
            f"/wiki/{kb}/conflicts",
        )

        if result is not None:

            st.dataframe(
                result["candidates"],
                width="stretch",
                hide_index=True,
            )

    # 影响分析与知识恢复

    graph_data = call(
        "GET",
        f"/platform/{kb}/graph",
    )

    impacts = (
        graph_data.get("impacts", [])
        if graph_data
        else []
    )

    st.subheader(
        tr("知识影响处理", "Knowledge impact")
    )

    if not impacts:

        st.success(
            tr(
                "没有待重新验证的知识",
                "No pending knowledge impacts",
            )
        )

    else:

        st.dataframe(
            impacts,
            width="stretch",
            hide_index=True,
        )

        if not can_review:

            st.info(
                tr(
                    "需要审核员权限",
                    "Reviewer permission required",
                )
            )

        else:

            impact_id = st.selectbox(
                tr("选择影响记录", "Select impact"),
                [item["id"] for item in impacts],
                key=f"impact_{kb}",
            )

            impacted = next(
                item
                for item in impacts
                if item["id"] == impact_id
            )

            old = claim_map.get(
                str(impacted["claim_id"])
            )

            if old:

                st.write(describe(old))
                st.text(old.get("evidence", ""))

                reason = st.text_area(
                    tr(
                        "重新验证原因",
                        "Revalidation reason",
                    ),
                    key=f"reason_{kb}_{impact_id}",
                )

                # 情况 A：原始来源发生变化

                if old.get("source") == impacted["source"]:

                    candidates = [
                        item
                        for item in claims
                        if is_current_approved(item)
                        and item.get("source") == old["source"]
                        and item.get("version", 0)
                            > old.get("version", 0)
                    ]

                    st.caption(
                        tr(
                            "直接知识版本替换",
                            "Direct version replacement",
                        )
                    )

                    if candidates:

                        replacement = st.selectbox(
                            tr("新版知识", "Replacement"),
                            [str(x["id"]) for x in candidates],
                            format_func=lambda value: describe(
                                claim_map[value]
                            ),
                            key=f"replacement_{kb}_{impact_id}",
                        )

                        st.text(
                            claim_map[replacement]["evidence"]
                        )

                        if st.button(
                            tr("确认知识替换", "Resolve impact"),
                            disabled=not reason.strip(),
                        ):

                            result = call(
                                "POST",
                                f"/platform/{kb}/graph/impacts/"
                                f"{impact_id}/resolve",
                                json={
                                    "replacement_claim_id": int(
                                        replacement
                                    ),
                                    "reason": reason.strip(),
                                },
                            )

                            if result:
                                st.rerun()

                    else:

                        st.warning(
                            tr(
                                "请先编译并审核新版知识。",
                                "Compile and approve the new version first.",
                            )
                        )

                # 情况 B：其他知识受到间接影响

                else:

                    st.caption(
                        tr(
                            "跨文档依赖重新验证",
                            "Dependency revalidation",
                        )
                    )

                    dependencies = call(
                        "GET",
                        f"/platform/{kb}/graph/claims/"
                        f"{old['id']}/dependencies",
                    )

                    rows = (
                        dependencies.get("dependencies", [])
                        if dependencies
                        else []
                    )

                    replacements = {}
                    ready = bool(rows)

                    for dep in rows:

                        previous_id = str(dep["to_id"])

                        st.write(
                            tr("旧依赖", "Previous dependency")
                            + f" #{previous_id} · "
                            + dep["subject"]
                            + " "
                            + dep["value"]
                        )

                        candidates = [
                            item
                            for item in claims
                            if is_current_approved(item)
                            and item.get("source") == dep["source"]
                            and (
                                str(item["id"]) == previous_id
                                or item.get("version", 0)
                                   > dep.get("version", 0)
                            )
                            and str(item["id"]) != str(old["id"])
                        ]

                        if not candidates:

                            ready = False

                            st.warning(
                                tr(
                                    "缺少可用的新依赖知识",
                                    "No eligible dependency",
                                )
                            )

                            continue

                        chosen = st.selectbox(
                            tr("选择有效依赖", "Valid dependency"),
                            [str(x["id"]) for x in candidates],
                            format_func=lambda value: describe(
                                claim_map[value]
                            ),
                            key=(
                                f"dep_{kb}_{impact_id}_"
                                f"{previous_id}"
                            ),
                        )

                        replacements[previous_id] = int(chosen)

                        st.text(
                            claim_map[chosen]["evidence"]
                        )

                    if st.button(
                        tr("确认重新验证", "Revalidate"),
                        disabled=not ready or not reason.strip(),
                    ):

                        result = call(
                            "POST",
                            f"/platform/{kb}/graph/impacts/"
                            f"{impact_id}/revalidate",
                            json={
                                "replacements": replacements,
                                "reason": reason.strip(),
                            },
                        )

                        if result:
                            st.rerun()

    # 审核历史

    with st.expander(
        tr("影响处理历史", "Impact review history")
    ):

        direct = call(
            "GET",
            f"/platform/{kb}/graph/impact-history",
        )

        indirect = call(
            "GET",
            f"/platform/{kb}/graph/dependency-history",
        )

        if direct:
            st.caption(tr("直接影响", "Direct impacts"))
            st.dataframe(
                direct["events"],
                hide_index=True,
                width="stretch",
            )

        if indirect:
            st.caption(tr("依赖重新验证", "Dependency reviews"))
            st.dataframe(
                indirect["events"],
                hide_index=True,
                width="stretch",
            )

def render_versions(kb,zh):
    st.title('知识版本' if zh else 'Knowledge versions')
    documents=call('GET',f'/knowledge-bases/{kb}/documents')
    sources=[x['source'] for x in documents['documents']] if documents else []
    source=st.selectbox('来源文件' if zh else 'Source file',sources,key='version_source') if sources else None
    if source:
        result=call('GET',f'/wiki/{kb}/versions',params={'source':source})
        if result: st.dataframe(result['versions'],width='stretch',hide_index=True)
        first=st.number_input('版本 A' if zh else 'Version A',1,1000000,1)
        second=st.number_input('版本 B' if zh else 'Version B',1,1000000,2)
        if st.button('比较' if zh else 'Compare'):
            diff=call('GET',f'/wiki/{kb}/versions/compare',params={'source':source,'first':first,'second':second})
            if diff: st.json(diff)
        with st.form('restore_version'):
            target=st.number_input('恢复目标版本' if zh else 'Restore version',1,1000000,1)
            reason=st.text_input('恢复原因' if zh else 'Restore reason')
            confirmation=st.checkbox('确认恢复历史版本' if zh else 'Confirm historical restore')
            submitted=st.form_submit_button('恢复' if zh else 'Restore')
        if submitted and confirmation:
            result=call('POST',f'/wiki/{kb}/versions/restore',json={'source':source,'version':target,'reason':reason})
            if result: st.json(result)

def render_sources(kb,zh):
    st.title('知识来源与 Obsidian 同步' if zh else 'Sources and Obsidian sync')
    vault_path=st.text_input('Vault 路径' if zh else 'Vault path')
    left,right=st.columns(2)
    if left.button('预览 Vault' if zh else 'Preview vault',disabled=not vault_path):
        result=call('POST',f'/wiki/{kb}/vaults/preview-import',json={'path':vault_path})
        if result: st.json(result)
    if right.button('注册并导入 Vault' if zh else 'Register and import vault',disabled=not vault_path):
        result=call('POST',f'/wiki/{kb}/vaults/import',json={'path':vault_path})
        if result: st.json(result)
    if st.button('导出已审核 Wiki Markdown' if zh else 'Export approved Wiki Markdown'):
        result=call('POST',f'/wiki/{kb}/export')
        if result: st.success(str(result['result']))
    docs=call('GET',f'/knowledge-bases/{kb}/documents')
    if docs: st.dataframe(docs['documents'],width='stretch',hide_index=True)
    vaults=call('GET',f'/wiki/{kb}/vaults')
    if vaults:
        items=vaults.get('vaults',[])
        if items: st.dataframe(items,width='stretch',hide_index=True)
        if items:
            vault_id=st.selectbox('Vault',[v['id'] for v in items])
            if st.button('预览同步' if zh else 'Preview sync'):
                result=call('GET',f'/wiki/{kb}/vaults/{vault_id}/preview')
                if result: st.json(result)
            allow_delete=st.checkbox('确认同步删除的来源文件' if zh else 'Confirm deletion of removed source files',key=f'vault_delete_{vault_id}')
            if st.button('提交同步任务' if zh else 'Submit sync task'):
                result=call('POST',f'/platform/{kb}/tasks',json={'kind':'vault_sync','payload':{'vault_id':vault_id,'allow_delete':allow_delete}})
                if result: st.write(result['id'])
            if st.button('解析 Wikilink' if zh else 'Resolve Wikilinks'):
                result=call('POST',f'/platform/{kb}/vaults/{vault_id}/resolve-links')
                if result is not None: st.dataframe(result,width='stretch')

def render_feedback(kb,zh):
    st.title('知识反馈' if zh else 'Knowledge feedback')
    if st.button('根据检索记录生成策略建议' if zh else 'Suggest from retrieval logs'):
        suggestion=call('POST',f'/platform/{kb}/feedback/strategy-suggestion')
        if suggestion: st.json(suggestion)
    with st.form('feedback_form'):
        kind=st.selectbox('类型' if zh else 'Type',['answer_feedback','correction','gap','supplement','merge','strategy'])
        question=st.text_input('问题' if zh else 'Question')
        content=st.text_area('反馈或建议' if zh else 'Feedback or suggestion')
        source=st.text_input('原始证据来源' if zh else 'Original evidence source')
        evidence=st.text_area('原始证据文本' if zh else 'Original evidence text')
        submitted=st.form_submit_button('提交' if zh else 'Submit')
    if submitted:
        call('POST',f'/platform/{kb}/feedback',json={'kind':kind,'question':question,'content':content,'evidence_source':source or None,'evidence_text':evidence or None})
    filter_status=st.selectbox('状态筛选' if zh else 'Status filter',['all','pending','reviewing','accepted','rejected'])
    data=call('GET',f'/platform/{kb}/feedback',params={'status':filter_status} if filter_status!='all' else None)
    if data:
        st.dataframe([{'ID':x['id'],'Type':x['kind'],'Question':x['question'],'Status':x['status'],'Updated':x['updated_at']} for x in data['items']],width='stretch',hide_index=True)
        if data['items']:
            detail_id=st.selectbox('处理记录 ID' if zh else 'History ID',[x['id'] for x in data['items']])
            if st.button('查看处理历史' if zh else 'View review history'):
                events=call('GET',f'/platform/{kb}/feedback/{detail_id}/history')
                if events: st.dataframe(events['events'],width='stretch',hide_index=True)
            selected_item=next(x for x in data['items'] if x['id']==detail_id)
            if selected_item['status']=='accepted':
                if st.button('重新审核失效反馈' if zh else 'Reopen invalidated feedback'):
                    call('POST',f'/platform/{kb}/feedback/{detail_id}/reopen')
                    st.rerun()
                if selected_item['kind']=='strategy' and st.button('应用已审核策略' if zh else 'Apply reviewed strategy'):
                    result=call('POST',f'/platform/{kb}/feedback/{detail_id}/apply-strategy')
                    if result: st.success(str(result['version']))
        pending=[x for x in data['items'] if x['status'] in {'pending','reviewing'}]
        if pending:
            with st.form('feedback_review'):
                selected=st.selectbox('反馈 ID' if zh else 'Feedback ID',[x['id'] for x in pending])
                status=st.selectbox('状态' if zh else 'Status',['reviewing','accepted','rejected'])
                reason=st.text_input('原因' if zh else 'Reason')
                approve=st.form_submit_button('提交审核' if zh else 'Submit review')
            if approve:
                call('POST',f'/platform/{kb}/feedback/{selected}/review',json={'status':status,'reason':reason})
                st.rerun()

def render_profiles(kb,zh):
    st.title('规则及业务配置' if zh else 'Rules and profiles')
    data=call('GET',f'/platform/{kb}/profiles')
    if not data:return
    upload=st.file_uploader('Knowledge Profile',type=['json','yaml','yml'])
    if upload and st.button('导入预览' if zh else 'Preview import'):
        imported=call('POST',f'/platform/{kb}/profiles/import',json={'content':upload.getvalue().decode('utf-8-sig'),'format':'json' if upload.name.endswith('.json') else 'yaml'})
        if imported:
            st.session_state[f'imported_profile_{kb}']=imported['profile']
            st.json(imported['diff'])
    if st.session_state.get(f'imported_profile_{kb}'):
        data['current']=st.session_state[f'imported_profile_{kb}']
    profile=data['current']
    can_edit = st.session_state.get(
        'identity',
        {},
    ).get('role') == 'Administrator'

    if not can_edit:
        st.info(
            '当前配置仅供查看'
            if zh else 'Read-only configuration'
        )

    with st.form(f'profile_form_{kb}'):
        name=st.text_input('配置名称' if zh else 'Profile name',value=profile['name'])
        mode=st.selectbox('检索模式' if zh else 'Retrieval mode',['vector','keyword','hybrid','adaptive'],index=['vector','keyword','hybrid','adaptive'].index(profile['retrieval']['mode']))
        top_k=st.number_input('Top K',1,100,profile['retrieval']['top_k'])
        candidate_count=st.number_input('候选数量' if zh else 'Candidates',1,100,profile['retrieval']['candidate_count'])
        rerank=st.checkbox('启用重排序' if zh else 'Enable rerank',value=profile['retrieval']['rerank_enabled'])
        rerank_model=st.text_input('重排序模型' if zh else 'Rerank model',value=profile['retrieval']['rerank_model'])
        fields=st.text_input('元数据字段（逗号分隔）' if zh else 'Metadata fields (comma separated)',value=','.join(profile['metadata_fields']))
        required=st.text_area('强制过滤 JSON' if zh else 'Required filters JSON',value=json.dumps(profile.get('required_filters',{}),ensure_ascii=False))
        prompt=st.text_area('Prompt',value=profile['prompt'])
        refusal=st.text_input('拒答文本' if zh else 'Refusal',value=profile['refusal'])
        citations=st.checkbox('要求引用' if zh else 'Require citations',value=profile['require_citations'])
        reason_length=st.number_input('审核原因最短长度' if zh else 'Minimum review reason length',1,500,profile.get('review_rules',{}).get('min_reason_length',1))
        compile_limit=st.number_input('每小时 Wiki 编译上限' if zh else 'Wiki compilations per hour',1,50,profile.get('task_rules',{}).get('max_wiki_compilations_per_hour',5))
        chunk_limit=st.number_input('单次编译块上限' if zh else 'Chunks per compilation',1,8,profile.get('task_rules',{}).get('max_wiki_chunks',8))
        preview=st.form_submit_button(
            '预览差异' if zh else 'Preview diff',
            disabled=not can_edit,
        )
        apply=st.form_submit_button(
            '应用配置' if zh else 'Apply profile',
            disabled=not can_edit,
        )

    try:

        parsed_filters = json.loads(required)

        if not isinstance(parsed_filters, dict):
            raise ValueError('Filters must be an object')

    except (ValueError, TypeError):

        st.error(
            '强制过滤条件必须是有效 JSON 对象'
            if zh else 'Invalid required filters JSON'
        )

        return
    edited={**profile,'name':name,'metadata_fields':[x.strip() for x in fields.split(',') if x.strip()],
            'required_filters':parsed_filters,'prompt':prompt,'refusal':refusal,'require_citations':citations,
            'review_rules':{'min_reason_length':int(reason_length)},
            'task_rules':{'max_wiki_compilations_per_hour':int(compile_limit),'max_wiki_chunks':int(chunk_limit)},
            'retrieval':{**profile['retrieval'],'mode':mode,'top_k':int(top_k),'candidate_count':int(candidate_count),'rerank_enabled':rerank,'rerank_model':rerank_model}}
    content=json.dumps(edited,ensure_ascii=False,indent=2)
    if preview:
        result=call('POST',f'/platform/{kb}/profiles/preview',json={'profile':edited})
        if result: st.json(result['diff'])
    if apply:
        result=call('POST',f'/platform/{kb}/profiles/apply',json={'profile':edited})
        if result:
            st.session_state.pop(
                f'imported_profile_{kb}',
                None,
            )
            st.success(
                f"Version {result['version']}"
            )

    st.download_button('导出 JSON' if zh else 'Export JSON',content,file_name=f'{kb}-profile.json',mime='application/json')
    import yaml

    st.download_button(
        '导出 YAML' if zh else 'Export YAML',
        yaml.safe_dump(
            edited,
            allow_unicode=True,
            sort_keys=False,
        ),
        file_name=f'{kb}-profile.yaml',
        mime='application/yaml',
    )

    if st.session_state.get(f'imported_profile_{kb}'):

        if st.button(
            '取消导入' if zh else 'Discard import'
        ):

            st.session_state.pop(
                f'imported_profile_{kb}',
                None,
            )

            st.rerun()

    versions=data['versions']
    if versions:
        version=st.selectbox('配置版本' if zh else 'Profile version',[x['version'] for x in versions])
        if st.button(
            '恢复为新版本' if zh else 'Restore as new version',
            disabled=not can_edit,
        ):

            result = call(
                'POST',
                f'/platform/{kb}/profiles/restore/{version}',
            )

            if result:

                st.session_state.pop(
                    f'imported_profile_{kb}',
                    None,
                )

                st.rerun()

def render_tasks(kb,zh):
    st.title('任务中心' if zh else 'Task center')
    kind=st.selectbox('任务类型' if zh else 'Task type',['document_parse','index_sync','wiki_compile','graph_build','impact_analysis','vault_sync','quality_evaluation'])
    payload=st.text_area('任务参数 JSON' if zh else 'Task payload JSON',value='{}')
    if st.button('提交任务' if zh else 'Submit task'):

        try:

            parsed = json.loads(payload)

            if not isinstance(parsed, dict):
                raise ValueError('Task payload must be an object')

        except (ValueError, TypeError):

            st.error(
                '请输入有效的 JSON 参数'
                if zh else 'Invalid JSON payload'
            )

        else:

            result = call(
                'POST',
                f'/platform/{kb}/tasks',
                json={
                    'kind': kind,
                    'payload': parsed,
                },
            )

            if result:
                st.success(
                    ('任务已提交：' if zh else 'Submitted: ')
                    + result['id']
                )

    if st.button(
        '刷新任务状态' if zh else 'Refresh tasks'
    ):
        st.rerun()
    data=call('GET',f'/platform/{kb}/tasks')
    if data:
        st.dataframe([{'ID':x['id'],'Type':x['kind'],'Status':x['status'],'Progress':x['progress'],'Step':x['step'],'Started':x['started_at']} for x in data['tasks']],width='stretch',hide_index=True)
        if data['tasks']:
            task_id=st.selectbox('任务 ID' if zh else 'Task ID',[x['id'] for x in data['tasks']])
            detail=next(x for x in data['tasks'] if x['id']==task_id)
            st.progress(detail['progress'])
            st.write(detail['status'],detail['step'])
            if detail.get('error'): st.error(detail['error'])
            if detail.get('log_json') and detail['log_json']!='[]': st.dataframe(json.loads(detail['log_json']),hide_index=True)
            if detail.get('result_json'): st.json(json.loads(detail['result_json']))
            action=st.selectbox('操作' if zh else 'Action',['cancel','retry'])
            allowed=(action=='cancel' and detail['status'] in {'queued','running'}) or (action=='retry' and detail['status'] in {'failed','cancelled'})
            if st.button('执行' if zh else 'Run',disabled=not allowed):
                call('POST',f'/platform/{kb}/tasks/{task_id}/{action}')
                st.rerun()

def render_system(zh):
    st.title('系统配置' if zh else 'System configuration')
    data=call('GET','/health')
    if data:
        st.write(('API 已连接' if zh else 'API connected') if data.get('status')=='running' else ('API 未连接' if zh else 'API unavailable'))
        st.dataframe([{'Embedding':data.get('embedding_model'),'LLM':data.get('llm_model'),'LLM key configured':data.get('llm_key_configured')}],hide_index=True)
    identity=st.session_state.get('identity',{})
    with st.expander('修改密码' if zh else 'Change password'):
        with st.form('change_password'):
            old=st.text_input('当前密码' if zh else 'Current password',type='password')
            new=st.text_input('新密码' if zh else 'New password',type='password')
            change=st.form_submit_button('更新' if zh else 'Update')
        if change and call('POST','/auth/password',json={'old_password':old,'new_password':new}):
            language = st.session_state.get(
                'language',
                'zh',
            )

            st.session_state.clear()
            st.session_state['language'] = language
            st.rerun()
    if identity.get('role')=='Administrator':
        with st.expander('用户与权限' if zh else 'Users and permissions'):
            with st.form('create_user'):
                username=st.text_input('用户名' if zh else 'Username')
                password=st.text_input('初始密码' if zh else 'Initial password',type='password')
                role=st.selectbox('角色' if zh else 'Role',['Viewer','Editor','Reviewer','Administrator'])
                create=st.form_submit_button('创建用户' if zh else 'Create user')
            if create:
                result=call('POST','/auth/users',json={'username':username,'password':password,'role':role})
                if result: st.success(f"ID {result['user_id']}")
            with st.form('grant'):
                user_id=st.number_input('用户 ID' if zh else 'User ID',min_value=1,step=1)
                kb=st.text_input('知识库' if zh else 'Knowledge base')
                grant_role=st.selectbox('授权角色' if zh else 'Grant role',['Viewer','Editor','Reviewer'])
                grant=st.form_submit_button('授权' if zh else 'Grant')
            if grant: call('POST','/auth/grants',json={'user_id':int(user_id),'knowledge_base':kb,'role':grant_role})
        with st.expander('MCP 服务凭据' if zh else 'MCP service credential'):
            kb=st.text_input('授权知识库' if zh else 'Authorized knowledge base',key='mcp_kb')
            if st.button('生成受限凭据' if zh else 'Create scoped credential',disabled=not kb):
                result=call('POST','/auth/service-keys',json={'name':'mcp','knowledge_base':kb})
                if result: st.code(result['token'])

        with st.expander(
            "备份与恢复" if zh else "Backup and restore"
        ):

            st.info(
                "V1.0 使用离线一致性备份，"
                "请停止全部平台服务后执行备份或恢复。"
                if zh else
                "Stop all services before backup or restore."
            )

            data = call("GET", "/platform/backups")

            if data is not None:

                items = data["backups"]

                if items:

                    st.dataframe(
                        items,
                        hide_index=True,
                        width="stretch",
                    )

                    selected = st.selectbox(
                        "备份版本" if zh else "Backup",
                        [x["backup_id"] for x in items],
                    )

                    if st.button(
                        "校验备份" if zh else "Verify backup"
                    ):

                        result = call(
                            "GET",
                            f"/platform/backups/{selected}",
                        )

                        if result:
                            st.success(
                                "校验通过" if zh else "Verified"
                            )

                    st.caption(
                        "恢复命令" if zh else "Restore command"
                    )

                    st.code(
                        f'python -m core.backup restore {selected}'
                    )

                else:

                    st.caption(
                        "暂无备份" if zh else "No backups"
                    )

            st.caption(
                "停止服务并创建备份"
                if zh else "Stop services and create backup"
            )

            st.code(
                ".\\stop.ps1\n"
                "python -m core.backup create"
            )

    st.code('.\\start.ps1\n.\\status.ps1\n.\\stop.ps1')
