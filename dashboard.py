import requests
import streamlit as st
from knowledge_ui import render_knowledge_manager
from workbench_ui import render_chat, render_rules, render_evaluation, render_external
from platform_ui import render_overview, render_wiki, render_graph, render_governance, render_versions, render_sources, render_feedback, render_profiles, render_tasks, render_system

API_URL = "http://127.0.0.1:8000"

st.set_page_config(
    page_title="Knowledge",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ==========================================
# 全局极简样式
# ==========================================

from ui_glass import apply_theme

apply_theme()

LANGUAGES = {
    "zh": {
        "subtitle": "你的专属知识工作空间",
        "workspace": "工作空间",
        "ask": "智能问答",
        "search": "知识检索",
        "knowledge_base": "当前知识库",
        "ask_title": "有什么想了解的？",
        "search_title": "查找你的知识",
        "ask_hint": "基于知识库，为你提供有依据的回答。",
        "search_hint": "直接检索原始资料与相关知识片段。",
        "question": "输入问题",
        "placeholder": "输入问题...",
        "submit": "提交问题",
        "search_button": "开始检索",
        "online": "服务已连接",
        "offline": "服务未连接",
        "llm_ready": "大模型已配置",
        "llm_missing": "大模型未配置",
        "advanced": "高级设置",
        "top_k": "检索数量",
        "retrieval_mode": "检索模式",
        "rerank": "启用重排序",
        "candidates": "候选数量",
        "enable_distance": "启用相关性过滤",
        "distance": "最大检索距离",
        "source": "限定来源文件",
        "file_type": "文件类型",
        "all": "全部",
        "answer": "回答",
        "sources": "参考来源",
        "results": "检索结果",
        "count": "检索数量",
        "status": "执行状态",
        "success": "已完成",
        "no_evidence": "没有足够的相关资料",
        "invalid_citation": "引用检查未通过",
        "loading": "正在查找相关知识...",
        "empty": "请输入问题和知识库名称。",
        "failed": "请求失败",
        "raw": "查看技术详情",
        "metadata": "文档元数据",
        "page": "页码",
        "clear": "清空结果",
        "api_docs": "开发者接口",
        "footer": "通用智能知识平台",
        "previous": "上一次查询",
    },

    "en": {
        "subtitle": "Your personal knowledge workspace",
        "workspace": "Workspace",
        "ask": "Ask",
        "search": "Search",
        "knowledge_base": "Knowledge Base",
        "ask_title": "What would you like to know?",
        "search_title": "Explore your knowledge",
        "ask_hint": "Get grounded answers from your knowledge.",
        "search_hint": "Retrieve original documents and passages.",
        "question": "Question",
        "placeholder": "Enter your question here...",
        "submit": "Submit question",
        "search_button": "Search knowledge",
        "online": "Service connected",
        "offline": "Service unavailable",
        "llm_ready": "LLM configured",
        "llm_missing": "LLM not configured",
        "advanced": "Advanced Settings",
        "top_k": "Top K",
        "retrieval_mode": "Retrieval mode",
        "rerank": "Enable rerank",
        "candidates": "Candidates",
        "enable_distance": "Enable Relevance Filter",
        "distance": "Maximum Distance",
        "source": "Source File",
        "file_type": "File Type",
        "all": "All",
        "answer": "Answer",
        "sources": "References",
        "results": "Search Results",
        "count": "Retrieved Count",
        "status": "Status",
        "success": "Completed",
        "no_evidence": "Insufficient relevant evidence",
        "invalid_citation": "Citation validation failed",
        "loading": "Searching your knowledge...",
        "empty": "Enter a question and knowledge base.",
        "failed": "Request failed",
        "raw": "Technical Details",
        "metadata": "Document Metadata",
        "page": "Page",
        "clear": "Clear Results",
        "api_docs": "Developer API",
        "footer": "Universal AI Knowledge Platform",
        "previous": "Previous query",
    },
}


# ==========================================
# 顶部标题与语言切换
# ==========================================

header, language_area = st.columns([5, 1.3])

with language_area:

    language = st.selectbox(
        "Language",
        options=["zh", "en"],
        format_func=lambda value: {
            "zh": "中文",
            "en": "English",
        }[value],
        key="language",
        label_visibility="collapsed",
    )

T = LANGUAGES[language]

T["manage"] = (
    "知识库管理"
    if language == "zh"
    else "Knowledge Bases"
)
T.update({"rules": "规则配置" if language == "zh" else "Rules",
          "evaluation": "质量评估" if language == "zh" else "Evaluation",
          "external": "外部接入" if language == "zh" else "External access"})
T.update({"wiki":"知识 Wiki" if language=="zh" else "Knowledge Wiki",
          "overview":"工作台" if language=="zh" else "Workbench",
          "graph":"知识图谱" if language=="zh" else "Knowledge graph",
          "governance":"知识治理" if language=="zh" else "Governance",
          "versions":"知识版本" if language=="zh" else "Versions",
          "sources":"知识来源与 Obsidian 同步" if language=="zh" else "Sources and Obsidian sync",
          "feedback":"知识反馈" if language=="zh" else "Feedback",
          "profiles":"规则及业务配置" if language=="zh" else "Rules and profiles",
          "tasks":"任务中心" if language=="zh" else "Task center",
          "system":"系统配置" if language=="zh" else "System configuration"})

def clear_user_session():

    for key in list(st.session_state.keys()):

        if key != "language":
            st.session_state.pop(key, None)


token=st.session_state.get('auth_token')
if token:
    try:
        identity_response=requests.get(f'{API_URL}/auth/me',headers={'Authorization':f'Bearer {token}'},timeout=5)
        identity_response.raise_for_status()
        st.session_state['identity']=identity_response.json()
    except requests.RequestException:
        clear_user_session()
        st.rerun()
if not token:

    from ui_glass import render_auth

    render_auth(API_URL, language)

    st.stop()

AUTH_HEADERS={'Authorization':f'Bearer {token}'}

# ==========================================
# 后端健康检查
# ==========================================

try:

    response = requests.get(
        f"{API_URL}/health",
        timeout=5,
    )

    response.raise_for_status()

    health = response.json()

    connected = True

except requests.RequestException:

    connected = False
    health = {}


llm_ready = bool(
    health.get("llm_key_configured")
)


# ==========================================
# 左侧工作空间
# ==========================================

# ==========================================
# 左侧导航
# ==========================================

with st.sidebar:

    st.markdown("## Knowledge")
    st.caption(st.session_state.get('identity',{}).get('username',''))
    if st.button('退出登录' if language=='zh' else 'Sign out'):
        try: requests.post(f'{API_URL}/auth/logout',headers=AUTH_HEADERS,timeout=5)
        except requests.RequestException: pass
        clear_user_session()
        st.rerun()

    groups = {
        "workspace": ["overview", "ask", "search", "manage"],
        "knowledge": ["wiki", "graph", "governance", "versions", "sources"],
        "operations": ["feedback", "profiles", "tasks", "evaluation"],
        "system": ["external", "system"],
    }
    user_role = st.session_state.get(
        'identity',
        {},
    ).get('role', 'Viewer')

    if user_role not in {'Administrator', 'Editor'}:

        groups['operations'] = [
            page
            for page in groups['operations']
            if page not in {'tasks', 'evaluation'}
        ]

    group = st.selectbox(
        "模块" if language == "zh" else "Section",
        options=list(groups),
        format_func=lambda key: {
            "workspace": "工作空间" if language == "zh" else "Workspace",
            "knowledge": "知识" if language == "zh" else "Knowledge",
            "operations": "运营" if language == "zh" else "Operations",
            "system": "系统" if language == "zh" else "System",
        }[key],
    )
    mode = st.radio(
        T["workspace"],
        options=groups[group],
        format_func=lambda value: T[value],
        key="mode",
        label_visibility="collapsed",
    )

    st.divider()

    # 仅在问答和检索页面展示相关设置
    if mode in ("overview", "ask", "search", "wiki", "graph", "governance", "versions", "sources", "feedback", "profiles", "tasks", "evaluation"):

        try:

            response = requests.get(
                f"{API_URL}/knowledge-bases",
                timeout=5,
                headers=AUTH_HEADERS,
            )

            response.raise_for_status()

            names = response.json().get(
                "knowledge_bases", []
            )

        except requests.RequestException:

            names = []

        if not names:

            st.warning(
                "没有可访问的知识库，请联系管理员。"
                if language == "zh"
                else "No authorized knowledge bases."
            )

            st.stop()

        knowledge_base = st.selectbox(
            T["knowledge_base"],
            options=names,
            key="active_knowledge_base",
        )

        if mode == "search":
          with st.expander(T["advanced"]):

            top_k = st.slider(
                T["top_k"],
                min_value=1,
                max_value=20,
                value=5,
                key="top_k",
            )

            retrieval_mode = st.selectbox(T["retrieval_mode"], ["vector", "keyword", "hybrid", "adaptive"])
            rerank_enabled = st.checkbox(T["rerank"], value=False)
            candidate_count = st.slider(T["candidates"], 1, 100, max(20, top_k))

            enable_distance = st.checkbox(
                T["enable_distance"],
                value=False,
                key="enable_distance",
            )

            max_distance = st.number_input(
                T["distance"],
                min_value=0.0,
                max_value=4.0,
                value=1.5,
                step=0.1,
                disabled=not enable_distance,
                key="max_distance",
            )

            source = st.text_input(
                T["source"],
                placeholder="example.pdf",
                key="source",
            )

            file_type = st.selectbox(
                T["file_type"],
                options=["", ".txt", ".md", ".pdf", ".docx", ".xlsx", ".csv", ".json", ".html", ".htm"],
                format_func=lambda value: (
                    value or T["all"]
                ),
                key="file_type",
            )

        if st.button(
            T["clear"],
            use_container_width=True,
        ):

            st.session_state.pop(
                "last_result",
                None,
            )

        st.divider()

    st.markdown(
        f"[{T['api_docs']}]({API_URL}/docs)"
    )

    if connected:

        st.caption(
            f"● {T['online']}"
        )

    else:

        st.caption(T["offline"])


# ==========================================
# 独立知识库管理页面
# ==========================================

if mode == "manage":

    render_knowledge_manager(
        API_URL,
        language,
    )

    st.stop()

if mode == "external":
    render_external(connected, language == "zh")
    st.stop()

if mode == "system":
    render_system(language == "zh")
    st.stop()

if mode == 'overview':
    render_overview(knowledge_base,language=='zh')
    st.stop()

if mode in {"wiki","graph","governance","versions","sources","feedback","profiles","tasks"}:
    {"wiki":render_wiki,"graph":render_graph,"governance":render_governance,
     "versions":render_versions,"sources":render_sources,"feedback":render_feedback,
     "profiles":render_profiles,"tasks":render_tasks}[mode](knowledge_base,language=="zh")
    st.stop()

if mode == "rules":
    render_rules(knowledge_base, language == "zh")
    st.stop()

if mode == "evaluation":
    render_evaluation(knowledge_base, language == "zh")
    st.stop()

if mode == "ask":
    render_chat(knowledge_base, language == "zh", connected and llm_ready)
    st.stop()


# ==========================================
# 智能问答与知识检索页面
# ==========================================

if mode == "ask":

    st.title(T["ask_title"])

else:

    st.title(T["search_title"])

# ==========================================
# 问题输入模块
# ==========================================

with st.form("question_form"):

    question = st.text_area(
        T["question"],
        placeholder=T["placeholder"],
        height=110,
        max_chars=10000,
        key="question",
        label_visibility="collapsed",
    )

    info_area, button_area = st.columns(
        [5, 1]
    )

    with button_area:

        submitted = st.form_submit_button(
            T["submit"]
            if mode == "ask"
            else T["search_button"],
            type="primary",
            use_container_width=True,
            disabled=(
                not connected
                or (
                    mode == "ask"
                    and not llm_ready
                )
            ),
        )


# ==========================================
# 后端调用
# ==========================================

if submitted:

    st.session_state.pop(
        "last_result",
        None,
    )

    if (
        not question.strip()
        or not knowledge_base.strip()
    ):

        st.warning(T["empty"])

    else:

        filters = {}

        if source.strip():

            filters["source"] = (
                source.strip()
            )

        if file_type:

            filters["file_type"] = file_type

        payload = {
            "question": question.strip(),
            "knowledge_base": (
                knowledge_base.strip()
            ),
            "top_k": top_k,
            "mode": retrieval_mode,
            "rerank_enabled": rerank_enabled,
            "candidate_count": candidate_count,
            "filters": filters,
            "max_distance": (
                max_distance
                if enable_distance
                else None
            ),
        }

        try:

            with st.spinner(T["loading"]):

                response = requests.post(
                    f"{API_URL}/{mode}",
                    json=payload,
                    timeout=180,
                    headers=AUTH_HEADERS,
                )

                response.raise_for_status()

                result = response.json()

            st.session_state["last_result"] = {
                "mode": mode,
                "data": result,
                "request": payload,
            }

        except requests.HTTPError as exc:

            st.error(
                f"{T['failed']} · "
                f"HTTP {exc.response.status_code}"
            )

        except requests.RequestException:

            st.error(T["failed"])


# ==========================================
# 结果展示
# ==========================================

saved = st.session_state.get("last_result")

if saved and (
    saved.get("request", {}).get("knowledge_base")
    != knowledge_base
):
    saved = None
    st.session_state.pop("last_result", None)

if saved:

    result = saved["data"]
    result_mode = saved["mode"]

    status = result.get(
        "status",
        "unknown",
    )

    st.write("")

    if result_mode != mode:

        st.caption(
            f"{T['previous']} · "
            f"{T[result_mode]}"
        )

    st.caption(
        result.get("question", "")
    )

    # ======================================
    # 智能问答结果
    # ======================================

    if result_mode == "ask":

        with st.container(border=True):

            st.caption(T["answer"])

            if status == "no_evidence":

                st.write(T["no_evidence"])

            elif status == "invalid_citation":

                st.write(T["invalid_citation"])

            else:

                st.markdown(
                    result.get("answer", "")
                )

            sources = result.get(
                "sources",
                [],
            )

            if sources:

                st.divider()

                st.caption(T["sources"])

                for item in sources:

                    reference = (
                        f"[{item['id']}] "
                        f"{item['source']}"
                    )

                    if item.get("page") is not None:

                        reference += (
                            f" · {T['page']} "
                            f"{item['page']}"
                        )

                    st.text(reference)

    # ======================================
    # 原始知识检索结果
    # ======================================

    elif result_mode == "search":

        results = result.get("results", [])

        st.subheader(T["results"])

        st.caption(
            f"{T['count']} · {len(results)}"
        )

        trace = result.get("strategy_trace") or {}

        if trace:

            metrics = st.columns(4)

            with metrics[0]:
                st.metric(
                    "检索模式" if language == "zh" else "Mode",
                    trace.get("mode", "-"),
                )

            with metrics[1]:
                st.metric(
                    "原始候选" if language == "zh" else "Candidates",
                    trace.get("raw_candidates", 0),
                )

            with metrics[2]:
                st.metric(
                    "可信证据" if language == "zh" else "Trusted evidence",
                    trace.get("wiki_returned", 0),
                )

            with metrics[3]:
                st.metric(
                    "检索耗时" if language == "zh" else "Latency",
                    f"{trace.get('elapsed_ms', 0):.1f} ms",
                )

        if not results:

            with st.container(border=True):

                st.write(T["no_evidence"])

        for index, item in enumerate(
            results,
            start=1,
        ):

            metadata = item.get(
                "metadata",
                {},
            )

            with st.container(border=True):

                st.caption(
                    f"{index:02d} / "
                    f"{metadata.get('source', '')}"
                )

                st.write(
                    item.get("content", "")
                )

                if metadata.get("page") is not None:

                    st.caption(
                        f"{T['page']} "
                        f"{metadata['page']}"
                    )

                matches = item.get("wiki_matches", [])

                if matches:

                    with st.expander(
                        "已审核知识与证据"
                        if language == "zh"
                        else "Reviewed knowledge and evidence"
                    ):

                        for match in matches:

                            st.write(match.get("statement", ""))

                            st.caption(
                                match.get("origin", "")
                            )

                            st.text(
                                match.get("evidence", "")
                            )

                with st.expander(T["metadata"]):

                    for metric in (
                        "distance",
                        "bm25_score",
                        "rrf_score",
                        "fusion_score",
                        "rerank_score",
                    ):
                        if item.get(metric) is not None:
                            st.caption(f"{metric}: {item[metric]:.4f}")

                    st.json(metadata)

    # ======================================
    # 技术详情默认折叠
    # ======================================

    with st.expander(T["raw"]):

        st.caption(
            f"{T['status']} · "
            f"{T.get(status, status)}"
        )

        count = result.get(
            "retrieved_count",
            result.get("count", 0),
        )

        st.caption(
            f"{T['count']} · {count}"
        )

        st.json(result)
