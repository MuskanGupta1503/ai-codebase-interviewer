
import os
import requests
import streamlit as st


# =========================================================
# CONFIGURATION
# =========================================================

API_BASE_URL = os.getenv(
    "BACKEND_URL",
    "http://127.0.0.1:8000"
).rstrip("/")

st.set_page_config(
    page_title="AI Codebase Engineer",
    page_icon="🧠",
    layout="wide"
)


# =========================================================
# API HELPERS
# =========================================================

def api_request(method, endpoint, **kwargs):
    url = f"{API_BASE_URL}{endpoint}"

    try:
        response = requests.request(
            method,
            url,
            timeout=300,
            **kwargs
        )

        if not response.ok:
            try:
                detail = response.json().get(
                    "detail",
                    response.text
                )
            except Exception:
                detail = response.text

            st.error(
                f"API error ({response.status_code}): {detail}"
            )
            return None

        return response.json()

    except requests.exceptions.ConnectionError:
        st.error(
            "Cannot connect to FastAPI. "
            "Make sure the backend is running on port 8000."
        )
    except requests.exceptions.Timeout:
        st.error("The backend request timed out.")
    except requests.exceptions.RequestException as error:
        st.error(f"Request failed: {error}")
    except ValueError:
        st.error("The backend returned an invalid JSON response.")

    return None


def get_repositories():
    result = api_request("GET", "/repositories")

    if result is None:
        return []

    return result.get("repositories", [])


def display_json_result(result):
    if result is not None:
        st.json(result)


def format_repository_label(repository):
    repository_id = repository.get("repository_id", "Unknown")
    status = (
        "Indexed"
        if repository.get("indexed")
        else "Not indexed"
    )

    return f"{repository_id[:12]}... ({status})"


# =========================================================
# HEADER
# =========================================================

st.title("🧠 AI Codebase Engineer")

st.caption(
    "Understand, explore and analyze software repositories "
    "using AI-powered code intelligence."
)

st.divider()


# =========================================================
# SIDEBAR — REPOSITORY MANAGEMENT
# =========================================================

st.sidebar.title("📁 Workspace")

if st.sidebar.button("🔄 Refresh repositories"):
    st.rerun()

repositories = get_repositories()

if not repositories:
    st.sidebar.info(
        "No repositories found. Upload a ZIP to get started."
    )
    selected_repository = None
else:
    repository_ids = [
        repository["repository_id"]
        for repository in repositories
    ]

    current_selection = st.session_state.get(
        "selected_repository"
    )

    if current_selection not in repository_ids:
        current_selection = repository_ids[0]

    selected_repository = st.sidebar.selectbox(
        "Select repository",
        options=repository_ids,
        index=repository_ids.index(current_selection),
        format_func=lambda repo_id: format_repository_label(
            next(
                repo for repo in repositories
                if repo["repository_id"] == repo_id
            )
        )
    )

    st.session_state["selected_repository"] = (
        selected_repository
    )

    selected_data = next(
        repo for repo in repositories
        if repo["repository_id"] == selected_repository
    )

    if selected_data.get("indexed"):
        st.sidebar.success("Repository indexed")
    else:
        st.sidebar.warning("Repository not indexed")

    if st.sidebar.button(
        "⚙️ Index / Re-index repository",
        disabled=selected_repository is None
    ):
        with st.spinner("Indexing repository..."):
            result = api_request(
                "POST",
                f"/repositories/{selected_repository}/index"
            )

        if result is not None:
            st.sidebar.success("Indexing completed!")
            st.rerun()

    st.sidebar.caption(
        f"Repository ID: {selected_repository}"
    )

st.sidebar.divider()

st.sidebar.caption(
    "Backend: " + API_BASE_URL
)


# =========================================================
# MAIN NAVIGATION
# =========================================================

page = st.sidebar.radio(
    "Navigation",
    [
        "Dashboard",
        "Upload Repository",
        "Import from GitHub",
        "Ask AI",
        "Code Intelligence",
        "Impact Analysis"
    ]
)


# =========================================================
# DASHBOARD
# =========================================================

if page == "Dashboard":

    st.header("Repository Dashboard")

    if not repositories:
        st.info(
            "Your workspace is empty. "
            "Upload a repository to begin."
        )

    else:
        total_repositories = len(repositories)

        indexed_count = sum(
            1 for repo in repositories
            if repo.get("indexed")
        )

        pending_count = total_repositories - indexed_count

        col1, col2, col3 = st.columns(3)

        col1.metric(
            "Repositories",
            total_repositories
        )

        col2.metric(
            "Indexed",
            indexed_count
        )

        col3.metric(
            "Awaiting indexing",
            pending_count
        )

        st.subheader("Your repositories")

        for repo in repositories:
            with st.container(border=True):

                repo_id = repo.get(
                    "repository_id",
                    "Unknown"
                )

                indexed = repo.get("indexed", False)

                col1, col2 = st.columns(
                    [4, 1]
                )

                with col1:
                    st.markdown(
                        f"**Repository `{repo_id}`**"
                    )

                    if indexed:
                        st.success("Indexed")
                    else:
                        st.warning("Not indexed")

                with col2:
                    if st.button(
                        "Select",
                        key=f"select_{repo_id}"
                    ):
                        st.session_state[
                            "selected_repository"
                        ] = repo_id
                        st.rerun()

                stats = repo.get("index_stats")

                if stats:
                    metric_columns = st.columns(4)

                    metric_columns[0].metric(
                        "Code chunks",
                        stats.get("chunks_indexed", 0)
                    )

                    metric_columns[1].metric(
                        "Symbols",
                        stats.get("symbols_indexed", 0)
                    )

                    metric_columns[2].metric(
                        "Relationships",
                        stats.get("relationships_indexed", 0)
                    )

                    metric_columns[3].metric(
                        "Internal calls",
                        stats.get("internal_calls", 0)
                    )


# =========================================================
# UPLOAD REPOSITORY
# =========================================================

elif page == "Upload Repository":

    st.header("Upload a Repository")

    st.write(
        "Upload a ZIP archive containing your source code. "
        "The backend will validate and extract it."
    )

    st.info("Maximum ZIP upload size: 50 MB")

    uploaded_file = st.file_uploader(
        "Choose repository ZIP",
        type=["zip"]
    )

    if uploaded_file is not None:

        st.write(
            f"Selected file: **{uploaded_file.name}**"
        )

        st.write(
            f"Size: {uploaded_file.size / (1024 * 1024):.2f} MB"
        )

        if st.button(
            "Upload Repository",
            type="primary"
        ):

            with st.spinner("Uploading repository..."):

                result = api_request(
                    "POST",
                    "/repositories/upload",
                    files={
                        "file": (
                            uploaded_file.name,
                            uploaded_file.getvalue(),
                            "application/zip"
                        )
                    }
                )

            if result is not None:

                st.success(
                    result.get(
                        "message",
                        "Repository uploaded."
                    )
                )

                st.code(
                    result["repository_id"]
                )

                st.write(
                    f"Files extracted: {result['file_count']}"
                )

                st.session_state[
                    "selected_repository"
                ] = result["repository_id"]

                st.info(
                    "Now open the Dashboard and index "
                    "your repository."
                )


# =========================================================
# IMPORT FROM GITHUB
# =========================================================

elif page == "Import from GitHub":

    st.header("🐙 Import a GitHub Repository")

    st.write(
        "Import a public GitHub repository directly into your workspace."
    )

    st.info(
        "For now, only public repositories are supported. "
        "Maximum archive download size: 50 MB."
    )

    with st.form("github_import_form"):
        repository_url = st.text_input(
            "GitHub repository URL",
            placeholder="https://github.com/owner/repository"
        )

        submitted = st.form_submit_button(
            "Import Repository",
            type="primary"
        )

    if submitted:

        if not repository_url.strip():
            st.warning("Enter a GitHub repository URL.")

        else:
            with st.spinner("Downloading and extracting repository..."):

                result = api_request(
                    "POST",
                    "/repositories/import-github",
                    json={"repository_url": repository_url.strip()}
                )

            if result is not None:

                st.success(result.get("message", "Repository imported."))

                st.write(
                    f"Repository: **{result.get('repository_name', 'Unknown')}**"
                )

                st.write(
                    f"Default branch: `{result.get('default_branch', 'Unknown')}`"
                )

                st.write(
                    f"Files extracted: {result.get('file_count', 0)}"
                )

                st.code(result["repository_id"])

                st.session_state["selected_repository"] = (
                    result["repository_id"]
                )

                st.info(
                    "Open the Dashboard and click "
                    "'Index / Re-index repository' in the sidebar."
                )



# =========================================================
# ASK AI
# =========================================================

elif page == "Ask AI":

    st.header("💬 Ask Your Codebase")

    if not selected_repository:
        st.warning("Upload or select a repository first.")

    elif not selected_data.get("indexed"):
        st.warning(
            "This repository has not been indexed. "
            "Index it from the sidebar first."
        )

    else:
        st.write(
            "Ask questions about your repository. "
            "Answers include retrieved source references "
            "and structural code evidence."
        )

        question = st.text_area(
            "Your question",
            placeholder=(
                "How does authentication work in this project?"
            ),
            height=120
        )

        top_k = st.slider(
            "Number of code chunks to retrieve",
            min_value=1,
            max_value=15,
            value=5
        )

        if st.button("Ask AI", type="primary"):

            if len(question.strip()) < 3:
                st.warning(
                    "Please enter a question with at least 3 characters."
                )

            else:
                with st.spinner("Analyzing your codebase..."):
                    result = api_request(
                        "POST",
                        f"/repositories/{selected_repository}/ask",
                        json={
                            "question": question,
                            "top_k": top_k
                        }
                    )

                if result is not None:

                    st.subheader("Answer")

                    st.markdown(
                        result.get(
                            "answer",
                            "No answer returned."
                        )
                    )

                    # -----------------------------------------
                    # STRUCTURAL CALLER ANALYSIS
                    # -----------------------------------------

                    structural_evidence = result.get(
                        "structural_evidence",
                        []
                    )

                    if structural_evidence:
                        st.divider()
                        st.subheader("🔗 Structural Caller Analysis")

                        st.caption(
                            "Caller relationships are obtained from "
                            "the repository's AST relationship index."
                        )

                        for evidence in structural_evidence:
                            symbol = evidence.get(
                                "symbol",
                                "Unknown symbol"
                            )

                            status = evidence.get("status")

                            with st.container(border=True):
                                st.markdown(f"**Symbol: `{symbol}`**")

                                if status == "callers_found":
                                    st.success(
                                        "Internal callers found."
                                    )

                                elif status == "no_internal_callers_found":
                                    st.info(
                                        "No internal callers were found "
                                        "in the indexed AST relationship data."
                                    )

                                else:
                                    st.warning(
                                        "Structural caller analysis "
                                        "was unavailable."
                                    )

                                direct_callers = evidence.get(
                                    "direct_callers",
                                    []
                                )

                                all_callers = evidence.get(
                                    "all_callers",
                                    []
                                )

                                col1, col2 = st.columns(2)

                                col1.metric(
                                    "Direct callers",
                                    len(direct_callers)
                                )

                                col2.metric(
                                    "Direct + transitive callers",
                                    len(all_callers)
                                )

                                if direct_callers:
                                    st.markdown("**Direct callers**")

                                    for caller in direct_callers:
                                        st.write(
                                            f"- `{caller.get('caller', 'Unknown')}` "
                                            f"— `{caller.get('file', 'Unknown file')}:"
                                            f"{caller.get('line', '?')}`"
                                        )

                                if all_callers:
                                    st.markdown(
                                        "**All caller relationships**"
                                    )

                                    st.dataframe(
                                        all_callers,
                                        use_container_width=True
                                    )

                                if status == "no_internal_callers_found":
                                    st.caption(
                                        "This does not rule out dynamic, "
                                        "reflective, external, or runtime calls."
                                    )

                    # -----------------------------------------
                    # SOURCE REFERENCES
                    # -----------------------------------------

                    sources = result.get("sources", [])

                    st.divider()
                    st.subheader(f"Sources ({len(sources)})")

                    if not sources:
                        st.info(
                            "No source references were returned."
                        )

                    for index, source in enumerate(
                        sources,
                        start=1
                    ):

                        filename = source.get(
                            "file",
                            "Unknown file"
                        )

                        start_line = source.get("start_line")
                        end_line = source.get("end_line")

                        location = filename

                        if start_line is not None:
                            location += f":{start_line}"

                            if end_line is not None:
                                location += f"-{end_line}"

                        with st.expander(
                            f"Source {index}: {location}"
                        ):

                            st.write(
                                "Symbol:",
                                source.get("name", "Unknown")
                            )

                            st.write(
                                "Type:",
                                source.get("type", "Unknown")
                            )

                            st.code(
                                source.get(
                                    "content",
                                    "Source content unavailable."
                                ),
                                language="python"
                            )


# =========================================================
# CODE INTELLIGENCE
# =========================================================

elif page == "Code Intelligence":

    st.header("🔍 Code Intelligence")

    if not selected_repository:
        st.warning("Select a repository first.")

    elif not selected_data.get("indexed"):
        st.warning("Index the repository first.")

    else:

        operation = st.selectbox(
            "Choose an operation",
            [
                "Search Symbols",
                "Find Exact Symbol",
                "Find Direct Callers",
                "Find All Callers",
                "Trace Function Calls"
            ]
        )

        symbol_name = st.text_input(
            "Symbol / function name",
            placeholder="e.g. calculate_total"
        )

        if st.button(
            "Run",
            type="primary"
        ):

            if not symbol_name.strip():
                st.warning("Enter a symbol or function name.")

            else:

                endpoint = None
                params = {}

                if operation == "Search Symbols":
                    endpoint = (
                        f"/repositories/{selected_repository}/symbols"
                    )
                    params = {"query": symbol_name}

                elif operation == "Find Exact Symbol":
                    endpoint = (
                        f"/repositories/{selected_repository}"
                        f"/symbols/{requests.utils.quote(symbol_name, safe='')}"
                    )

                elif operation == "Find Direct Callers":
                    endpoint = (
                        f"/repositories/{selected_repository}/callers"
                    )
                    params = {"symbol_name": symbol_name}

                elif operation == "Find All Callers":
                    endpoint = (
                        f"/repositories/{selected_repository}/callers/all"
                    )
                    params = {"symbol_name": symbol_name}

                elif operation == "Trace Function Calls":
                    endpoint = (
                        f"/repositories/{selected_repository}/trace"
                    )
                    params = {"function_name": symbol_name}

                with st.spinner("Searching code intelligence index..."):
                    result = api_request(
                        "GET",
                        endpoint,
                        params=params
                    )

                if result is not None:
                    st.subheader("Results")
                    display_json_result(result)


# =========================================================
# IMPACT ANALYSIS
# =========================================================

elif page == "Impact Analysis":

    st.header("📊 Change Impact Analysis")

    if not selected_repository:
        st.warning("Select a repository first.")

    elif not selected_data.get("indexed"):
        st.warning("Index the repository first.")

    else:

        st.write(
            "Find the functions that may be affected "
            "by changing a particular symbol."
        )

        symbol_name = st.text_input(
            "Symbol to analyze",
            placeholder="e.g. calculate_total"
        )

        if st.button(
            "Analyze Impact",
            type="primary"
        ):

            if not symbol_name.strip():
                st.warning("Enter a symbol name.")

            else:
                with st.spinner(
                    "Analyzing dependencies..."
                ):

                    result = api_request(
                        "GET",
                        f"/repositories/{selected_repository}/impact",
                        params={
                            "symbol_name": symbol_name
                        }
                    )

                if result is not None:

                    st.subheader("Impact Report")

                    st.markdown(
                        result.get(
                            "report",
                            "No report returned."
                        )
                    )

                    callers = result.get(
                        "callers",
                        []
                    )

                    st.subheader(
                        f"Affected caller relationships ({len(callers)})"
                    )

                    if callers:
                        st.dataframe(
                            callers,
                            use_container_width=True
                        )
                    else:
                        st.info(
                            "No callers were found."
                        )


# =========================================================
# FOOTER
# =========================================================

st.divider()

st.caption(
    "AI Codebase Engineer · FastAPI + Streamlit · "
    "Repository intelligence powered by AST, hybrid search and LLMs"
)
