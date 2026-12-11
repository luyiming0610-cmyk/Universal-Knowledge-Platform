import json
import requests
import streamlit as st
import pandas as pd

def api(method, path, **kwargs):
    response = requests.request(method, f"http://127.0.0.1:8000{path}", timeout=180,
                                headers={'Authorization':f"Bearer {st.session_state.get('auth_token','')}"}, **kwargs)
    response.raise_for_status()
    return response.json()

def render_chat(kb, zh, ready):

    import base64

    def tr(cn, en):
        return cn if zh else en

    st.title(tr("智能问答", "Knowledge chat"))

    st.caption(
        tr("当前知识库", "Knowledge base")
        + " / " + kb
    )

    def request(method, path, **kwargs):

        try:
            return api(method, path, **kwargs)

        except requests.HTTPError as exc:

            try:
                detail = exc.response.json().get("detail")
            except ValueError:
                detail = None

            st.error(
                str(detail or tr("请求失败", "Request failed"))
            )

        except requests.RequestException:

            st.error(
                tr(
                    "服务连接失败",
                    "Service unavailable",
                )
            )

        return None

    data = request(
        "GET",
        "/conversations",
        params={"knowledge_base": kb},
    )

    if data is None:
        return

    sessions = data["sessions"]
    ids = [item["id"] for item in sessions]

    active_key = f"conversation_{kb}"

    active = st.session_state.get(active_key)

    if active not in ids:
        active = ids[0] if ids else None

    left, right = st.columns([1, 3.2])

    with left:

        with st.container(border=True):

            if st.button(
                tr("＋ 新建对话", "+ New conversation"),
                type="primary",
                use_container_width=True,
                key=f"new_chat_{kb}",
            ):

                result = request(
                    "POST",
                    "/conversations",
                    json={
                        "knowledge_base": kb,
                        "title": tr("新对话", "New conversation"),
                    },
                )

                if result:

                    st.session_state[active_key] = (
                        result["id"]
                    )

                    st.rerun()

            st.subheader(
                tr("历史对话", "Conversations")
            )

            st.caption(
                f"{len(sessions)} "
                + tr("个会话", "sessions")
            )

            if not sessions:

                st.info(
                    tr("暂无历史对话", "No conversations")
                )

            for session in sessions:

                selected = session["id"] == active

                if st.button(
                    session["title"],
                    type=(
                        "primary"
                        if selected
                        else "secondary"
                    ),
                    use_container_width=True,
                    key=f"select_{kb}_{session['id']}",
                ):

                    st.session_state[active_key] = (
                        session["id"]
                    )

                    st.rerun()

            if active:

                with st.expander(
                    tr("会话管理", "Manage conversation")
                ):

                    session = next(
                        x for x in sessions
                        if x["id"] == active
                    )

                    title = st.text_input(
                        tr("会话名称", "Title"),
                        value=session["title"],
                        key=f"title_{active}",
                    )

                    if st.button(
                        tr("重命名", "Rename"),
                        key=f"rename_{active}",
                    ):

                        result = request(
                            "PATCH",
                            f"/conversations/{active}",
                            json={
                                "knowledge_base": kb,
                                "title": title,
                            },
                        )

                        if result:
                            st.rerun()

                    confirm = st.checkbox(
                        tr("确认删除会话", "Confirm deletion"),
                        key=f"confirm_delete_{active}",
                    )

                    if st.button(
                        tr("删除会话", "Delete conversation"),
                        disabled=not confirm,
                        key=f"delete_{active}",
                    ):

                        result = request(
                            "DELETE",
                            f"/conversations/{active}",
                            params={"knowledge_base": kb},
                        )

                        if result:

                            st.session_state.pop(
                                active_key, None
                            )

                            st.rerun()

    with right:

        with st.container(
            height=350 if active else 220,
            border=True,
        ):

            messages = []

            if active:

                data = request(
                    "GET",
                    f"/conversations/{active}",
                    params={"knowledge_base": kb},
                )

                if data:

                    messages = data["messages"]

            if not messages:

                st.subheader(
                    tr(
                        "开始新的知识对话",
                        "Start a conversation",
                    )
                )

                st.caption(
                    tr(
                        "检索知识库、分析附件或询问已有资料。",
                        "Search knowledge or analyze attached documents.",
                    )
                )

            last_question = ""

            for message in messages:

                if message["role"] == "user":
                    last_question = message["content"]

                with st.chat_message(message["role"]):

                    st.markdown(message["content"])

                    sources = message.get("sources", [])

                    if sources:

                        with st.expander(
                            tr("参考来源", "References")
                            + f" ({len(sources)})"
                        ):

                            for source in sources:

                                st.text(
                                    f"[{source['id']}] "
                                    + source["source"]
                                )

                                if source.get("page") is not None:

                                    st.caption(
                                        tr("页码", "Page")
                                        + f": {source['page']}"
                                    )

                    trace = message.get(
                        "retrieval_trace"
                    ) or {}

                    if trace:

                        details = []

                        if trace.get("mode"):

                            details.append(
                                str(trace["mode"])
                            )

                        if trace.get("elapsed_ms") is not None:

                            details.append(
                                f"{trace['elapsed_ms']} ms"
                            )

                        if trace.get("attachment_count"):

                            details.append(
                                tr("临时附件", "Attachments")
                                + f": {trace['attachment_count']}"
                            )

                        if details:

                            st.caption(" · ".join(details))

                    # 临时附件问题不直接提交共享反馈。

                    if (
                        message["role"] == "assistant"
                        and last_question
                        and not trace.get("attachment_count")
                    ):

                        positive, negative = st.columns(2)

                        for column, label, value in [
                            (
                                positive,
                                tr("有帮助", "Helpful"),
                                "helpful",
                            ),
                            (
                                negative,
                                tr("需要改进", "Needs improvement"),
                                "needs_improvement",
                            ),
                        ]:

                            if column.button(
                                label,
                                key=(
                                    f"{value}_{message['id']}"
                                ),
                            ):

                                result = request(
                                    "POST",
                                    f"/platform/{kb}/feedback",
                                    json={
                                        "kind": "answer_feedback",
                                        "question": last_question,
                                        "content": value,
                                    },
                                )

                                if result:

                                    st.success(
                                        tr("已记录", "Recorded")
                                    )

        if not ready:

            st.warning(
                tr(
                    "问答服务尚未就绪，请检查模型配置。",
                    "Configure the language model to enable chat.",
                )
            )

        import inspect

        supported = inspect.signature(
            st.chat_input
        ).parameters

        file_types = [
            "pdf", "docx", "xlsx",
            "csv", "md", "txt",
        ]

        question = ""
        attachments = []
        submitted = False

        if "accept_file" in supported:

            options = {
                "accept_file": "multiple",
                "file_type": file_types,
                "disabled": not ready,
                "max_chars": 10000,
                "key": f"composer_{kb}_{active}",
            }

            if "max_upload_size" in supported:
                options["max_upload_size"] = 5

            submission = st.chat_input(
                tr(
                    "输入问题或添加附件",
                    "Ask or attach files",
                ),
                **options,
            )

            if submission is not None:

                submitted = True

                if isinstance(submission, str):
                    question = submission
                else:
                    question = submission.text or ""
                    attachments = list(
                        submission.files or []
                    )

        else:

            # 兼容不支持附件输入的旧版 Streamlit。

            with st.form(
                f"composer_{kb}_{active}",
                clear_on_submit=True,
            ):

                question = st.text_area(
                    tr("输入问题", "Question"),
                    height=80,
                    max_chars=10000,
                )

                with st.expander(
                    tr("添加附件", "Attachments")
                ):

                    attachments = st.file_uploader(
                        tr("选择文件", "Choose files"),
                        type=file_types,
                        accept_multiple_files=True,
                    )

                submitted = st.form_submit_button(
                    tr("发送", "Send"),
                    disabled=not ready,
                    type="primary",
                    use_container_width=True,
                )

        st.caption(
            tr(
                "最多3个附件，单个5MB，总计12MB。"
                "仅用于当前问题，正文会发送给已配置的模型。",
                "Up to 3 files, 5 MB each, 12 MB total. "
                "Used for this question and sent to the configured model.",
            )
        )

        if submitted:

            if not question.strip() and not attachments:

                st.warning(
                    tr("请输入问题", "Enter a question")
                )

                return

            if (
                len(attachments) > 3
                or any(
                    x.size > 5 * 1024 * 1024
                    for x in attachments
                )
                or sum(
                    x.size for x in attachments
                ) > 12 * 1024 * 1024
            ):

                st.error(
                    tr(
                        "附件超过允许大小或数量",
                        "Attachment limits exceeded",
                    )
                )

                return

            if not question.strip():

                question = tr(
                    "请总结并分析这些附件。",
                    "Summarize and analyze these attachments.",
                )

            if not active:

                result = request(
                    "POST",
                    "/conversations",
                    json={
                        "knowledge_base": kb,
                        "title": question[:60],
                    },
                )

                if not result:
                    return

                active = result["id"]
                st.session_state[active_key] = active

            encoded = [
                {
                    "filename": file.name,
                    "content_b64": base64.b64encode(
                        file.getvalue()
                    ).decode("ascii"),
                }
                for file in attachments
            ]

            with st.spinner(
                tr(
                    "正在分析知识与附件...",
                    "Analyzing evidence...",
                )
            ):

                result = request(
                    "POST",
                    "/ask",
                    json={
                        "knowledge_base": kb,
                        "question": question,
                        "session_id": active,
                        "attachments": encoded,
                    },
                )

            if result:
                st.rerun()

def render_rules(kb, zh):
    st.title("规则配置" if zh else "Rules")
    try:
        rules = api("GET", f"/knowledge-bases/{kb}/rules")
        with st.form(f"rules_page_{kb}"):
            strategy = rules["retrieval"]
            mode = st.selectbox("检索模式" if zh else "Retrieval mode", ["vector", "keyword", "hybrid"], index=["vector", "keyword", "hybrid"].index(strategy["mode"]))
            count = st.number_input("候选数量" if zh else "Candidates", 1, 100, strategy["candidate_count"])
            rerank = st.checkbox("启用重排序" if zh else "Enable rerank", value=strategy["rerank_enabled"])
            model = st.text_input("重排序模型" if zh else "Rerank model", value=strategy["rerank_model"])
            fields = st.text_input("元数据字段" if zh else "Metadata fields", value=",".join(rules["metadata_fields"]))
            required = st.text_area("强制检索条件 JSON" if zh else "Required filters JSON", value=json.dumps(rules["required_filters"], ensure_ascii=False))
            prompt = st.text_area("Prompt", value=rules["prompt"])
            refusal = st.text_input("拒答文本" if zh else "Refusal text", value=rules["refusal"])
            citations = st.checkbox("要求引用" if zh else "Require citations", value=rules["require_citations"])
            submit = st.form_submit_button("保存" if zh else "Save")
        if submit:
            rules.update(retrieval={"mode": mode, "candidate_count": int(count), "rerank_enabled": rerank, "rerank_model": model}, metadata_fields=[x.strip() for x in fields.split(",") if x.strip()], required_filters=json.loads(required), prompt=prompt, refusal=refusal, require_citations=citations)
            api("PUT", f"/knowledge-bases/{kb}/rules", json={"rules": rules})
            st.success("已保存" if zh else "Saved")
    except (requests.RequestException, ValueError) as exc:
        st.error(str(exc))

def render_evaluation(kb, zh):
    st.title("质量评估" if zh else "Evaluation")
    upload = st.file_uploader("测试集 JSON 或 CSV" if zh else "Test set JSON or CSV", type=["json", "csv"])
    saved=api('GET','/evaluation/datasets',params={'knowledge_base':kb})['datasets']
    selected=st.selectbox('已保存数据集' if zh else 'Saved datasets',[None]+[x['id'] for x in saved],format_func=lambda x:('选择' if zh else 'Choose') if x is None else next(y['name'] for y in saved if y['id']==x))
    modes=st.multiselect('检索算法' if zh else 'Algorithms',['vector','keyword','hybrid','rerank','adaptive'],default=['vector','keyword','hybrid','adaptive'])
    k = st.number_input("K", 1, 100, 5)
    if st.button("运行评估" if zh else "Run evaluation", disabled=upload is None and selected is None):
        try:
            if selected is not None:
                cases=api('GET',f'/evaluation/datasets/{selected}',params={'knowledge_base':kb})['cases']
            elif upload.name.endswith(".json"):
                cases = json.loads(upload.getvalue().decode("utf-8-sig"))
            else:
                import csv, io
                cases = [{"question": row["question"], "expected_sources": [x.strip() for x in row["expected_sources"].split("|")]} for row in csv.DictReader(io.StringIO(upload.getvalue().decode("utf-8-sig")))]
            result = api("POST", "/evaluation", json={"knowledge_base": kb, "top_k": int(k), "cases": cases,"modes":modes})
            st.session_state["evaluation_result"] = result
        except (requests.RequestException, ValueError, KeyError) as exc:
            st.error(str(exc))
    result = st.session_state.get("evaluation_result")
    if result and result["knowledge_base"] == kb:
        st.dataframe(result["results"], width="stretch", hide_index=True)
        chart = pd.DataFrame(result["results"]).set_index("mode")
        st.bar_chart(chart[["recall_at_k", "mrr", "hit_rate", "precision_at_k", "ndcg_at_k"]], alt="Retrieval quality by mode")
        st.line_chart(chart[["p50_ms","p95_ms"]],alt="Median and 95th percentile retrieval latency")
        st.download_button('导出结果' if zh else 'Export results',json.dumps(result,ensure_ascii=False,indent=2),file_name=f'{kb}-evaluation.json',mime='application/json')
    if upload is not None:
        name=st.text_input('数据集名称' if zh else 'Dataset name',value=upload.name.rsplit('.',1)[0])
        if st.button('保存数据集' if zh else 'Save dataset'):
            try:
                if upload.name.endswith('.json'): cases=json.loads(upload.getvalue().decode('utf-8-sig'))
                else:
                    import csv,io
                    cases=[{'question':r['question'],'expected_sources':[x.strip() for x in r['expected_sources'].split('|')]} for r in csv.DictReader(io.StringIO(upload.getvalue().decode('utf-8-sig')))]
                api('POST','/evaluation/datasets',json={'knowledge_base':kb,'name':name,'cases':cases})
                st.rerun()
            except (requests.RequestException,ValueError,KeyError) as exc: st.error(str(exc))

def render_external(connected, zh):
    st.title("外部接入" if zh else "External access")
    st.write(("API 状态：运行中" if connected else "API 状态：未连接") if zh else ("API: running" if connected else "API: unavailable"))
    st.code("http://127.0.0.1:8000/docs")
    st.write("本地 stdio MCP" if zh else "Local stdio MCP")
    st.code("python mcp_server.py")
    st.write("search_knowledge · list_knowledge_bases")

    st.caption(
        "MCP 使用独立的知识库范围受限服务凭据。"
        if zh else
        "MCP uses a knowledge-base-scoped service credential."
    )

    st.code(
        "python -m core.auth issue-service "
        "--username admin --knowledge-base default"
    )

    st.write(
        "HTTP MCP 接入地址"
        if zh else "HTTP MCP endpoint"
    )

    st.code("http://127.0.0.1:8001/mcp")

    st.caption(
        "可通过 OpenAI Tunnel 对接 ChatGPT；"
        "远程连接状态需要单独确认。"
        if zh else
        "ChatGPT access is available through an optional "
        "OpenAI Tunnel; verify its connection separately."
    )
