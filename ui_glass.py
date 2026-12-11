import requests
import streamlit as st


CSS = """
<style>

:root {
    --ukp-bg: #F6F5F1;
    --ukp-primary: #526D88;
    --ukp-text: #26313D;
    --ukp-muted: #77828E;
    --ukp-border: rgba(255,255,255,.88);
}

.stApp {
    background:
        radial-gradient(
            ellipse at 95% 5%,
            rgba(185,202,220,.65),
            transparent 42%
        ),
        radial-gradient(
            ellipse at 0% 95%,
            rgba(212,202,186,.40),
            transparent 40%
        ),
        linear-gradient(
            135deg,
            #F8F7F3 0%,
            #EDF0F3 100%
        );
    background-attachment: fixed;
    color: var(--ukp-text);
    font-family:
        -apple-system,
        BlinkMacSystemFont,
        "Segoe UI",
        "Microsoft YaHei",
        sans-serif;
}

[data-testid="stHeader"] {
    background: transparent !important;
}

.block-container {
    max-width: 1440px;
    padding: 2rem 3rem 4rem;
}

h1, h2, h3 {
    color: var(--ukp-text) !important;
    font-weight: 650 !important;
    letter-spacing: -.035em;
}

h1 {
    font-size: 2.35rem !important;
    margin-bottom: 1rem;
}

h1::after {
    content: "";
    display: block;
    width: 40px;
    height: 4px;
    margin-top: 12px;
    border-radius: 10px;
    background: #8FA5BA;
}

[data-testid="stSidebar"] {
    background: rgba(255,255,255,.38);
    backdrop-filter: blur(28px);
    -webkit-backdrop-filter: blur(28px);
    border-right: 1px solid rgba(255,255,255,.9);
    box-shadow: 8px 0 32px rgba(42,54,70,.035);
}

[data-testid="stSidebarContent"] {
    padding: 14px 8px;
}

[data-testid="stSidebar"] label[data-baseweb="radio"] {
    border-radius: 14px;
    padding: 9px 12px;
    transition: background .18s;
}

[data-testid="stSidebar"]
label[data-baseweb="radio"]:has(input:checked) {
    background: rgba(130,157,183,.22);
}

[data-testid="stVerticalBlockBorderWrapper"],
[data-testid="stVerticalBlock"][style*="border"] {
    background: rgba(255,255,255,.48);
    border: 1px solid var(--ukp-border) !important;
    border-radius: 24px !important;
    backdrop-filter: blur(20px);
    -webkit-backdrop-filter: blur(20px);
    box-shadow: 0 12px 36px rgba(44,58,78,.055);
}

[data-testid="stForm"] {
    border-radius: 26px !important;
    padding: 1.6rem !important;
    background: rgba(255,255,255,.55);
    border: 1px solid var(--ukp-border);
    backdrop-filter: blur(20px);
    box-shadow: 0 16px 44px rgba(44,58,78,.06);
}

[data-testid="stMetric"] {
    background: rgba(255,255,255,.54);
    padding: 22px 20px;
    border-radius: 22px;
    min-height: 125px;
    border: 1px solid var(--ukp-border);
    box-shadow: 0 8px 24px rgba(45,57,75,.045);
}

[data-testid="stMetricValue"] {
    color: #26313D;
    font-size: 2.2rem !important;
    font-weight: 600;
}

[data-testid="stMetricLabel"] {
    color: #687785;
}

.stButton button,
.stFormSubmitButton button,
.stDownloadButton button {
    border-radius: 15px !important;
    min-height: 44px;
    border: 1px solid rgba(255,255,255,.95);
    background: rgba(255,255,255,.65);
    box-shadow: 0 4px 12px rgba(45,57,75,.035);
    transition: all .18s ease;
}

.stButton button:hover,
.stFormSubmitButton button:hover {
    border-color: #A2B4C6;
    transform: translateY(-1px);
}

button[data-testid*="primary"] {
    background: linear-gradient(
        135deg,
        #7890A9,
        #526D88
    ) !important;
    border: 0 !important;
    color: white !important;
}

[data-baseweb="input"],
[data-baseweb="textarea"],
[data-baseweb="select"] > div {
    background: rgba(255,255,255,.66) !important;
    border-radius: 15px !important;
    border: 1px solid rgba(164,180,197,.32);
}

[data-testid="stExpander"] {
    background: rgba(255,255,255,.35);
    border-radius: 18px !important;
}

[data-testid="stChatMessage"] {
    background: rgba(255,255,255,.68);
    padding: 18px;
    border-radius: 20px;
    border: 1px solid rgba(255,255,255,.95);
    margin-bottom: 12px;
}

[data-testid="stFileUploaderDropzone"] {
    background: rgba(255,255,255,.35);
    border: 1px dashed #B6C4D3;
    border-radius: 18px;
}

[data-testid="stDataFrame"] {
    border-radius: 16px;
    overflow: hidden;
}

[data-testid="stTabs"] [role="tablist"] {
    background: rgba(255,255,255,.42);
    padding: 6px;
    border-radius: 16px;
    gap: 8px;
}

[data-testid="stTabs"] [role="tab"] {
    border-radius: 12px;
    padding: 8px 20px;
}

hr {
    border-color: rgba(128,145,164,.16) !important;
}

footer {
    visibility: hidden;
}

@media (max-width: 900px) {
    .block-container {
        padding: 1.25rem;
    }
}


[data-testid="stSidebarContent"] {
    padding: 0 12px !important;
}

[data-testid="stSidebar"] [role="radiogroup"] {
    gap: 5px;
}

[data-testid="stSidebar"] [role="radiogroup"] label {
    padding: 10px 12px !important;
    border-radius: 14px !important;
    min-height: 40px;
    margin: 0 !important;
    transition: all .18s ease;
}

[data-testid="stSidebar"] [role="radiogroup"] label:hover {
    background: rgba(255,255,255,.68);
}

[data-testid="stSidebar"]
[role="radiogroup"] label:has(input:checked) {
    background: rgba(133,157,182,.22);
    font-weight: 600;
}

[data-testid="stSidebar"] hr {
    margin: 16px 0 !important;
}

[data-testid="stSidebar"] .stButton button {
    width: 100%;
}

[data-testid="stChatInput"] {
    border-radius: 22px !important;
    background: rgba(255,255,255,.58);
    box-shadow: 0 12px 30px rgba(44,58,78,.06);
}

[data-testid="stChatInput"] textarea {
    background: transparent !important;
}

[data-testid="stChatInput"] button {
    border-radius: 14px !important;
}

[data-testid="stProgress"] [role="progressbar"] > div {
    background: #7890A9 !important;
}

[data-testid="stAlert"] {
    border-radius: 15px !important;
}

[data-testid="stCaptionContainer"] {
    line-height: 1.6;
}

.block-container {
    padding-top: 1.2rem !important;
}

</style>

"""


def apply_theme():
    st.markdown(CSS, unsafe_allow_html=True)


def render_auth(api_url, language):

    zh = language == "zh"

    def tr(cn, en):
        return cn if zh else en

    _, center, _ = st.columns([1, 1.6, 1])

    with center:

        st.title("Knowledge")

        st.caption(
            tr(
                "通用智能知识平台",
                "Universal Knowledge Platform",
            )
        )

        login_tab, register_tab = st.tabs([
            tr("登录", "Sign in"),
            tr("注册", "Register"),
        ])

        with login_tab:

            with st.form("login_form", clear_on_submit=True):

                st.subheader(
                    tr("欢迎回来", "Welcome back")
                )

                username = st.text_input(
                    tr("用户名", "Username"),
                    max_chars=80,
                )

                password = st.text_input(
                    tr("密码", "Password"),
                    type="password",
                    max_chars=128,
                )

                submitted = st.form_submit_button(
                    tr("登录", "Sign in"),
                    type="primary",
                    use_container_width=True,
                )

            if submitted:

                try:

                    response = requests.post(
                        f"{api_url}/auth/login",
                        json={
                            "username": username.strip(),
                            "password": password,
                        },
                        timeout=15,
                    )

                    if response.ok:

                        st.session_state["auth_token"] = (
                            response.json()["access_token"]
                        )

                        st.rerun()

                    else:

                        st.error(
                            tr("登录失败", "Sign in failed")
                            + f" · HTTP {response.status_code}"
                        )

                except requests.RequestException:

                    st.error(
                        tr(
                            "无法连接认证服务，请检查后端。",
                            "Authentication service unavailable.",
                        )
                    )

        with register_tab:

            try:

                response = requests.get(
                    f"{api_url}/auth/registration",
                    timeout=5,
                )

                registration_open = (
                    response.ok
                    and response.json().get("enabled")
                )

            except requests.RequestException:

                registration_open = False

            if not registration_open:

                st.info(
                    tr(
                        "当前由管理员创建账户，暂未开放注册。",
                        "Registration is managed by administrators.",
                    )
                )

            else:

                with st.form(
                    "register_form",
                    clear_on_submit=True,
                ):

                    st.subheader(
                        tr("创建账户", "Create account")
                    )

                    username = st.text_input(
                        tr("用户名", "Username"),
                        max_chars=64,
                    )

                    password = st.text_input(
                        tr("密码（至少12个字符）",
                           "Password (at least 12 characters)"),
                        type="password",
                        max_chars=128,
                    )

                    confirm = st.text_input(
                        tr("确认密码", "Confirm password"),
                        type="password",
                        max_chars=128,
                    )

                    submitted = st.form_submit_button(
                        tr("注册", "Create account"),
                        type="primary",
                        use_container_width=True,
                    )

                if submitted:

                    if password != confirm:

                        st.error(
                            tr(
                                "两次密码不一致",
                                "Passwords do not match",
                            )
                        )

                    elif len(password) < 12:

                        st.error(
                            tr(
                                "密码至少需要12个字符",
                                "Password is too short",
                            )
                        )

                    else:

                        try:

                            response = requests.post(
                                f"{api_url}/auth/register",
                                json={
                                    "username": username.strip(),
                                    "password": password,
                                },
                                timeout=15,
                            )

                            if response.ok:

                                st.success(
                                    tr(
                                        "注册成功，请切换到登录。",
                                        "Account created. Please sign in.",
                                    )
                                )

                            else:

                                st.error(
                                    tr(
                                        "注册失败",
                                        "Registration failed",
                                    )
                                    + f" · HTTP {response.status_code}"
                                )

                        except requests.RequestException:

                            st.error(
                                tr(
                                    "认证服务不可用",
                                    "Authentication unavailable",
                                )
                            )

                st.caption(
                    tr(
                        "新账户默认为普通用户，知识库访问权限由管理员分配。",
                        "New accounts require administrator-granted knowledge access.",
                    )
                )
