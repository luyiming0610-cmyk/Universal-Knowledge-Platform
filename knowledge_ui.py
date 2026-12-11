import json
import requests
import streamlit as st


def render_knowledge_manager(
    api_url: str,
    language: str,
):

    zh = language == "zh"

    def tr(chinese, english):
        return chinese if zh else english

    def request(method, path, **kwargs):

        response = requests.request(
            method,
            f"{api_url}{path}",
            timeout=180,
            headers={'Authorization':f"Bearer {st.session_state.get('auth_token','')}"},
            **kwargs,
        )

        response.raise_for_status()

        return response.json()

    def show_error(exc):

        status = (
            exc.response.status_code
            if isinstance(
                exc, requests.HTTPError
            )
            and exc.response is not None
            else ""
        )

        st.error(
            tr("操作失败", "Operation failed")
            + f" {status}"
        )

    st.title(
        tr("知识库管理", "Knowledge Bases")
    )

    message = st.session_state.pop(
        "kb_notice",
        None,
    )

    if message:
        st.success(message)

    # 创建知识库
    with st.expander(
        tr(
            "新建知识库",
            "New Knowledge Base",
        )
    ):

        with st.form("create_kb_form"):

            name = st.text_input(
                tr("名称", "Name"),
                placeholder="my-knowledge",
            )

            created = st.form_submit_button(
                tr("创建", "Create"),
                type="primary",
            )

        if created:

            if not name.strip():

                st.warning(
                    tr(
                        "请输入名称",
                        "Enter a name",
                    )
                )

            else:

                try:

                    result = request(
                        "POST",
                        "/knowledge-bases",
                        json={
                            "name": name.strip()
                        },
                    )

                    st.session_state[
                        "managed_kb"
                    ] = result["knowledge_base"]

                    st.session_state[
                        "kb_notice"
                    ] = tr(
                        "知识库已创建",
                        "Knowledge base created",
                    )

                    st.rerun()

                except requests.RequestException as exc:
                    show_error(exc)

    # 获取知识库列表
    try:

        data = request(
            "GET",
            "/knowledge-bases",
        )

        names = data["knowledge_bases"]

    except requests.RequestException as exc:

        show_error(exc)
        return

    if not names:
        return

    selected = st.selectbox(
        tr("知识库", "Knowledge Base"),
        options=names,
        key="managed_kb",
    )

    st.write("")

    # 上传文件
    with st.container(border=True):

        st.subheader(
            tr("上传文档", "Upload Documents")
        )

        uploads = st.file_uploader(
            tr("选择文件", "Select files"),
            type=["txt", "md", "pdf", "docx", "xlsx", "csv", "json", "html", "htm"],
            accept_multiple_files=True,
            label_visibility="collapsed",
            key=f"uploads_{selected}",
        )
        overwrite = st.checkbox(tr("覆盖同名文件", "Overwrite existing files"), key=f"overwrite_{selected}")
        metadata_json = st.text_input(tr("文档元数据 JSON", "Document metadata JSON"), value="{}", key=f"metadata_{selected}")
        web_url = st.text_input(tr("网页地址", "Web URL"), key=f"web_url_{selected}")
        if st.button(tr("导入网页", "Import web page"), disabled=not web_url):
            try:
                request("POST", f"/knowledge-bases/{selected}/web", json={"url": web_url})
                st.success(tr("网页已导入", "Web page imported"))
            except requests.RequestException as exc:
                show_error(exc)

        if st.button(
            tr("上传", "Upload"),
            disabled=not uploads,
            key="upload_documents",
        ):

            uploaded_count = 0

            for file in uploads:

                try:

                    request(
                        "POST",
                        f"/knowledge-bases/"
                        f"{selected}/documents",
                        files={
                            "file": (
                                file.name,
                                file.getvalue(),
                                file.type,
                            )
                        },
                        params={"overwrite": overwrite, "metadata_json": metadata_json},
                    )

                    uploaded_count += 1

                except requests.RequestException as exc:

                    st.text(file.name)
                    show_error(exc)

            if uploaded_count:

                st.success(
                    tr(
                        f"已上传 {uploaded_count} 个文件",
                        f"{uploaded_count} files uploaded",
                    )
                )

        if st.button(
            tr(
                "更新知识索引",
                "Update Index",
            ),
            type="primary",
            use_container_width=True,
            key="sync_documents",
        ):

            try:

                with st.spinner(
                    tr(
                        "正在更新索引...",
                        "Updating index...",
                    )
                ):

                    result = request(
                        "POST",
                        f"/knowledge-bases/"
                        f"{selected}/sync",
                    )

                st.success(
                    tr(
                        f"索引已更新 · "
                        f"{result['total']} 个文本块",
                        f"Index updated · "
                        f"{result['total']} chunks",
                    )
                )

            except requests.RequestException as exc:
                show_error(exc)

    # 文档列表
    try:

        data = request(
            "GET",
            f"/knowledge-bases/"
            f"{selected}/documents",
        )

    except requests.RequestException as exc:

        show_error(exc)
        return

    st.write("")

    first, second = st.columns(2)

    with first:

        with st.container(border=True):

            st.metric(
                tr("文档", "Documents"),
                data["document_count"],
            )

    with second:

        with st.container(border=True):

            st.metric(
                tr("文本块", "Chunks"),
                data["chunk_count"],
            )

    st.subheader(
        tr("文档管理", "Documents")
    )

    documents = data["documents"]

    if not documents:

        st.caption(
            tr(
                "暂无文档",
                "No documents",
            )
        )

    for item in documents:

        with st.container(border=True):

            left, right = st.columns(
                [4, 1]
            )

            with left:

                st.write(
                    item["source"]
                )

                size = (
                    item["size_bytes"] / 1024
                )

                state = (
                    tr("已索引", "Indexed")
                    if item["indexed"]
                    else tr(
                        "待更新",
                        "Pending indexing",
                    )
                )

                st.caption(
                    f"{size:.1f} KB · {state}"
                )

                with st.expander(tr("预览与元数据", "Preview and metadata")):
                    if st.checkbox(
                        tr("加载预览", "Load preview"),
                        key=f"preview_{selected}_{item['source']}",
                    ):
                        try:
                            preview=request('GET',f'/knowledge-bases/{selected}/documents/preview',params={'source':item['source']})
                            st.text(preview['preview'])
                            reserved={'source','filename','file_type','knowledge_base','document_id','content_hash','chunk_id','chunk_index','chunk_length','start_index','page','row','sheet','paragraph'}
                            custom={k:v for k,v in preview['metadata'].items() if k not in reserved}
                            value=st.text_area(tr('元数据 JSON','Metadata JSON'),value=json.dumps(custom,ensure_ascii=False),key=f"metadata_edit_{selected}_{item['source']}")
                            if st.button(tr('保存元数据','Save metadata'),key=f"metadata_save_{selected}_{item['source']}"):
                                request('PUT',f'/knowledge-bases/{selected}/documents/metadata',params={'source':item['source']},json={'metadata':json.loads(value)})
                                st.rerun()
                        except (requests.RequestException,ValueError) as exc:
                            show_error(exc)


            with right:

                with st.popover(
                    tr("删除", "Delete")
                ):

                    st.write(
                        tr(
                            "删除文档及其索引？",
                            "Delete document and index?",
                        )
                    )

                    if st.button(
                        tr("确认删除", "Confirm"),
                        key=(
                            f"delete_{selected}_"
                            f"{item['source']}"
                        ),
                    ):

                        try:

                            request(
                                "DELETE",
                                f"/knowledge-bases/"
                                f"{selected}/documents",
                                params={
                                    "source": item[
                                        "source"
                                    ]
                                },
                            )

                            st.session_state[
                                "kb_notice"
                            ] = tr(
                                "文档已删除",
                                "Document deleted",
                            )

                            st.rerun()

                        except requests.RequestException as exc:

                            show_error(exc)
    if selected != "default":
        with st.expander(tr("删除知识库", "Delete knowledge base")):
            confirmation = st.text_input(tr("输入知识库名称确认", "Type knowledge base name to confirm"), key=f"confirm_kb_{selected}")
            if st.button(tr("删除整个知识库", "Delete knowledge base"), disabled=confirmation != selected):
                try:
                    request("DELETE", f"/knowledge-bases/{selected}", params={"confirm": confirmation})
                    st.session_state["managed_kb"] = "default"
                    st.rerun()
                except requests.RequestException as exc:
                    show_error(exc)
