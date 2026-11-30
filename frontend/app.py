
from pathlib import Path
import os
import requests
import streamlit as st
from streamlit_ace import st_ace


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
        "Impact Analysis",
        "Code Editor",
        "AI Edit Mode",
        "Change History",
        "Run & Test"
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
# CODE EDITOR
# =========================================================

elif page == "Code Editor":

    st.header("💻 Code Editor")
    st.caption("Browse, edit and save files in your repository.")

    if not selected_repository:
        st.warning("Upload or select a repository first.")

    else:
        repo_id = selected_repository

        # Reset editor navigation when repository changes
        if st.session_state.get("editor_repository") != repo_id:
            st.session_state["editor_repository"] = repo_id
            st.session_state["editor_directory"] = ""
            st.session_state["editor_selected_file"] = None
            st.session_state["editor_loaded_path"] = None

        # Repository change tracking
        changes = api_request(
            "GET",
            f"/repositories/{repo_id}/changes"
        )

        if changes is not None:
            added = changes.get("added", [])
            modified = changes.get("modified", [])
            deleted = changes.get("deleted", [])
            total = changes.get("total_changes", 0)

            with st.expander(
                f"📝 Repository Changes ({total})",
                expanded=total > 0
            ):
                if total == 0:
                    st.success("Working tree is clean. No pending changes.")
                else:
                    st.caption("Changes compared with the repository baseline.")

                    if added:
                        st.markdown("**🟢 Added**")
                        for path in added:
                            st.write(f"+ `{path}`")

                    if modified:
                        st.markdown("**🟡 Modified**")
                        for path in modified:
                            st.write(f"~ `{path}`")

                    if deleted:
                        st.markdown("**🔴 Deleted**")
                        for path in deleted:
                            st.write(f"- `{path}`")

        current_dir = st.session_state.get("editor_directory", "")
        selected_file = st.session_state.get("editor_selected_file")

        explorer, editor = st.columns([1, 3], gap="large")

        with explorer:
            st.subheader("📁 Explorer")

            if current_dir:
                if st.button("⬆️ Go to parent", use_container_width=True):
                    st.session_state["editor_directory"] = (
                        current_dir.rsplit("/", 1)[0]
                        if "/" in current_dir else ""
                    )
                    st.rerun()

            st.caption(current_dir or "Repository root")

            with st.expander("➕ Create new file"):
                with st.form(key=f"create_file_form_{repo_id}_{current_dir}"):
                    new_file_name = st.text_input(
                        "File name",
                        placeholder="example.py"
                    )
                    create_submitted = st.form_submit_button(
                        "Create file",
                        use_container_width=True
                    )

                    if create_submitted:
                        if not new_file_name.strip():
                            st.error("Enter a file name.")
                        elif "/" in new_file_name or "\\\\" in new_file_name:
                            st.error("Enter a filename, not a path.")
                        else:
                            new_path = (
                                f"{current_dir}/{new_file_name}"
                                if current_dir else new_file_name
                            )

                            result = api_request(
                                "POST",
                                f"/repositories/{repo_id}/files",
                                json={"path": new_path, "content": ""}
                            )

                            if result is not None:
                                st.success("File created successfully.")
                                st.session_state["editor_selected_file"] = new_path
                                st.session_state["editor_loaded_path"] = None
                                st.rerun()

            listing = api_request(
                "GET",
                f"/repositories/{repo_id}/files",
                params={"path": current_dir}
            )

            if listing is not None:
                items = listing.get("items", [])

                if not items:
                    st.info("This directory is empty.")

                for item in items:
                    item_path = item["path"]
                    is_directory = item["type"] == "directory"

                    label = (
                        f"📁 {item['name']}" if is_directory
                        else f"📄 {item['name']}"
                    )

                    if st.button(
                        label,
                        key=f"editor_item_{repo_id}_{item_path}",
                        use_container_width=True
                    ):
                        if is_directory:
                            st.session_state["editor_directory"] = item_path
                        else:
                            st.session_state["editor_selected_file"] = item_path
                            st.session_state["editor_loaded_path"] = None

                        st.rerun()

        with editor:
            if not selected_file:
                st.info("Choose a file from the explorer to start editing.")

            else:
                # Load file whenever selection changes
                if st.session_state.get("editor_loaded_path") != selected_file:
                    file_data = api_request(
                        "GET",
                        f"/repositories/{repo_id}/file-content",
                        params={"path": selected_file}
                    )

                    if file_data is not None:
                        st.session_state["editor_content"] = file_data["content"]
                        st.session_state["editor_original_content"] = file_data["content"]
                        st.session_state["editor_loaded_path"] = selected_file

                if st.session_state.get("editor_loaded_path") == selected_file:
                    st.markdown(f"**Editing:** `{selected_file}`")

                    with st.expander("🛠️ File management"):
                        rename_col, delete_col = st.columns(2)

                        with rename_col:
                            new_name = st.text_input(
                                "Rename file to",
                                value=Path(selected_file).name,
                                key=f"rename_input_{repo_id}_{selected_file}"
                            )

                            if st.button(
                                "Rename",
                                key=f"rename_button_{repo_id}_{selected_file}",
                                use_container_width=True
                            ):
                                if not new_name.strip():
                                    st.error("Enter a new filename.")
                                elif "/" in new_name or "\\\\" in new_name:
                                    st.error("Enter a filename, not a path.")
                                elif new_name == Path(selected_file).name:
                                    st.info("The filename is unchanged.")
                                else:
                                    result = api_request(
                                        "PATCH",
                                        f"/repositories/{repo_id}/files",
                                        json={
                                            "path": selected_file,
                                            "new_name": new_name
                                        }
                                    )

                                    if result is not None:
                                        st.session_state["editor_selected_file"] = result["new_path"]
                                        st.session_state["editor_loaded_path"] = None
                                        st.success("File renamed.")
                                        st.rerun()

                        with delete_col:
                            confirm_delete = st.checkbox(
                                "I confirm deletion",
                                key=f"confirm_delete_{repo_id}_{selected_file}"
                            )

                            if st.button(
                                "🗑️ Delete file",
                                key=f"delete_button_{repo_id}_{selected_file}",
                                disabled=not confirm_delete,
                                use_container_width=True
                            ):
                                result = api_request(
                                    "DELETE",
                                    f"/repositories/{repo_id}/files",
                                    json={"path": selected_file}
                                )

                                if result is not None:
                                    st.session_state["editor_selected_file"] = None
                                    st.session_state["editor_loaded_path"] = None
                                    st.success("File deleted.")
                                    st.rerun()

                    extension = Path(selected_file).suffix.lower()

                    language_map = {
                        ".py": "python",
                        ".js": "javascript",
                        ".jsx": "javascript",
                        ".ts": "typescript",
                        ".tsx": "typescript",
                        ".java": "java",
                        ".cpp": "c_cpp",
                        ".cc": "c_cpp",
                        ".c": "c_cpp",
                        ".h": "c_cpp",
                        ".hpp": "c_cpp",
                        ".json": "json",
                        ".html": "html",
                        ".css": "css",
                        ".yaml": "yaml",
                        ".yml": "yaml",
                        ".md": "markdown",
                        ".sql": "sql",
                        ".sh": "sh",
                        ".xml": "xml"
                    }

                    language = language_map.get(extension, "text")

                    edited_content = st_ace(
                        value=st.session_state["editor_content"],
                        language=language,
                        theme="monokai",
                        key=f"ace_{repo_id}_{selected_file}",
                        height=550,
                        show_gutter=True,
                        show_print_margin=False,
                        wrap=True,
                        auto_update=True
                    )

                    if edited_content is None:
                        edited_content = st.session_state["editor_content"]

                    original_content = st.session_state["editor_original_content"]
                    has_changes = edited_content != original_content

                    if has_changes:
                        st.warning("You have unsaved changes.")
                    else:
                        st.caption("All changes saved.")

                    if st.button(
                        "💾 Save file",
                        type="primary",
                        disabled=not has_changes
                    ):
                        result = api_request(
                            "PUT",
                            f"/repositories/{repo_id}/file-content",
                            json={
                                "path": selected_file,
                                "content": edited_content
                            }
                        )

                        if result is not None:
                            st.session_state["editor_content"] = edited_content
                            st.session_state["editor_original_content"] = edited_content
                            st.success("File saved successfully.")
                            st.rerun()


# =========================================================
# AI EDIT MODE
# =========================================================

elif page == "AI Edit Mode":

    st.header("🤖 AI Edit Mode")
    st.caption(
        "Describe a code change. Review the AI plan and proposed diffs "
        "before approving any repository modifications."
    )

    if not selected_repository:
        st.warning("Upload or select a repository first.")

    else:
        repo_id = selected_repository

        # Reset pending UI state when the selected repository changes.
        if st.session_state.get("ai_edit_repository") != repo_id:
            st.session_state["ai_edit_repository"] = repo_id
            st.session_state["ai_edit_request"] = ""
            st.session_state["ai_edit_plan"] = None
            st.session_state["ai_edit_proposal"] = None

        st.subheader("1. Describe the change")

        request_text = st.text_area(
            "What would you like the AI to change?",
            key="ai_edit_request",
            height=120,
            placeholder=(
                "Example: Add input validation to the user registration "
                "endpoint and write tests for invalid email addresses."
            )
        )

        if st.button(
            "🧠 Analyse and create plan",
            type="primary",
            disabled=len(request_text.strip()) < 3,
            key="ai_edit_plan_button"
        ):
            st.session_state["ai_edit_plan"] = None
            st.session_state["ai_edit_proposal"] = None

            with st.spinner("Analysing repository and preparing a plan..."):
                result = api_request(
                    "POST",
                    f"/repositories/{repo_id}/code/plan",
                    json={
                        "request": request_text.strip(),
                        "top_k": 8
                    }
                )

            if result and result.get("plan"):
                st.session_state["ai_edit_plan"] = result["plan"]
                st.success("Plan created. Review it before generating changes.")

        plan = st.session_state.get("ai_edit_plan")

        if plan:
            st.divider()
            st.subheader("2. Review the implementation plan")

            st.json(plan)

            if st.button(
                "🛠️ Generate code proposals",
                type="primary",
                key="ai_edit_generate_button"
            ):
                with st.spinner("Generating proposed file changes..."):
                    result = api_request(
                        "POST",
                        f"/repositories/{repo_id}/code/propose",
                        json={
                            "request": st.session_state["ai_edit_request"],
                            "plan": plan
                        }
                    )

                if result and result.get("proposal_id"):
                    st.session_state["ai_edit_proposal"] = result
                    st.success("Proposals generated. No files have been changed.")

        proposal_result = st.session_state.get("ai_edit_proposal")

        if proposal_result:
            st.divider()
            st.subheader("3. Review proposed changes")

            proposals = proposal_result.get("proposals", [])
            proposal_id = proposal_result["proposal_id"]

            st.info(
                f"{len(proposals)} proposed file operation(s). "
                "Review each diff before approving."
            )

            for index, item in enumerate(proposals, 1):
                action = item.get("action", "modify")
                path = item.get("path", "Unknown file")

                with st.expander(
                    f"{index}. {action.upper()}: {path}",
                    expanded=True
                ):
                    st.caption(
                        "New file" if action == "create"
                        else "File deletion" if action == "delete"
                        else "Existing file modification"
                    )

                    st.code(
                        item.get("diff") or "No diff available.",
                        language="diff"
                    )

            st.warning(
                "Approving applies these changes to the selected repository. "
                "This action cannot be undone from this approval screen."
            )

            approve_col, reject_col = st.columns(2)

            with approve_col:
                if st.button(
                    "✅ Approve and apply",
                    type="primary",
                    key="ai_edit_approve_button"
                ):
                    with st.spinner("Applying approved changes..."):
                        result = api_request(
                            "POST",
                            f"/repositories/{repo_id}/code/apply",
                            json={
                                "proposal_id": proposal_id,
                                "approved": True
                            }
                        )

                    if result and result.get("status") == "applied":
                        st.success("Approved changes applied successfully.")

                        if result.get("reindex_required"):
                            st.warning(
                                "Repository index is now outdated. "
                                "Use Index / Re-index in the sidebar "
                                "before asking further codebase questions."
                            )

                        st.session_state["ai_edit_proposal"] = None
                        st.session_state["ai_edit_plan"] = None
                        st.rerun()

            with reject_col:
                if st.button(
                    "❌ Reject proposal",
                    key="ai_edit_reject_button"
                ):
                    result = api_request(
                        "POST",
                        f"/repositories/{repo_id}/code/apply",
                        json={
                            "proposal_id": proposal_id,
                            "approved": False
                        }
                    )

                    if result and result.get("status") == "rejected":
                        st.success("Proposal rejected. No files were changed.")
                        st.session_state["ai_edit_proposal"] = None
                        st.rerun()


elif page == "Run & Test":

    st.header("▶️ Run & Test")
    st.caption(
        "Execute Python files and pytest in the selected repository. "
        "Execution is not isolated from the Colab machine."
    )

    if not selected_repository:
        st.warning("Select a repository first.")

    else:
        repo_id = selected_repository

        action = st.radio(
            "What would you like to do?",
            ["Run Python file", "Run tests"],
            horizontal=True
        )

        if action == "Run Python file":
            target = st.text_input(
                "Python file path",
                placeholder="main.py",
                key="execution_python_target"
            )
            execution_action = "run_file"

        else:
            target = st.text_input(
                "Test file or directory (optional)",
                placeholder="tests/",
                key="execution_pytest_target"
            )
            execution_action = "pytest"

        timeout = st.slider(
            "Execution timeout (seconds)",
            min_value=5,
            max_value=60,
            value=30,
            step=5
        )

        st.warning(
            "Only run repositories and code you trust. Python code and "
            "pytest can access files available to the Colab process. "
            "No package installation is performed automatically."
        )

        if st.button("▶️ Execute", type="primary"):
            if execution_action == "run_file" and not target.strip():
                st.error("Enter a Python file path.")
            else:
                with st.spinner("Executing repository task..."):
                    result = api_request(
                        "POST",
                        f"/repositories/{repo_id}/execution/run",
                        json={
                            "action": execution_action,
                            "target": target.strip(),
                            "timeout": timeout
                        }
                    )

                if result is not None:
                    st.session_state["last_execution_result"] = result

        result = st.session_state.get("last_execution_result")

        if result:
            st.divider()
            st.subheader("Execution result")

            if result.get("timed_out"):
                st.warning("Execution timed out.")
            elif result.get("exit_code") == 0:
                st.success("Execution completed successfully.")
            else:
                st.error(
                    f"Execution failed (exit code: {result.get('exit_code')})."
                )

            st.code(" ".join(result.get("command", [])), language="bash")

            metric1, metric2 = st.columns(2)
            metric1.metric("Exit code", result.get("exit_code", "—"))
            metric2.metric(
                "Duration",
                f"{result.get('duration_seconds', 0)} sec"
            )

            if result.get("stdout"):
                with st.expander("Standard output", expanded=True):
                    st.code(result["stdout"], language="text")

            if result.get("stderr"):
                with st.expander("Errors / Standard error", expanded=True):
                    st.code(result["stderr"], language="text")

            if result.get("output_truncated"):
                st.caption("Output was truncated to the most recent 20,000 characters.")

elif page == "Change History":

    st.header("🕘 AI Change History")
    st.caption(
        "Review changes made to this repository, inspect their diffs, "
        "revert individual files, or undo the latest change."
    )

    if not selected_repository:
        st.warning("Upload or select a repository first.")

    else:
        repo_id = selected_repository

        if st.session_state.get("history_repository") != repo_id:
            st.session_state["history_repository"] = repo_id
            st.session_state["history_selected_change"] = None
            st.session_state["confirm_history_undo"] = False

        history_result = api_request(
            "GET",
            f"/repositories/{repo_id}/code/history"
        )

        if history_result is not None:
            entries = history_result.get("history", [])

            if not entries:
                st.info(
                    "No AI code changes have been recorded yet. "
                    "Approved changes will appear here."
                )

            else:
                st.subheader("Recorded changes")
                st.caption(f"{len(entries)} change record(s)")

                for index, entry in enumerate(entries):
                    change_id = entry.get("change_id")
                    created_at = entry.get("created_at", "Unknown date")
                    status = entry.get("status", "unknown")
                    total_files = entry.get("total_files", 0)
                    reverted_files = entry.get("reverted_files", 0)

                    with st.container(border=True):
                        left, right = st.columns([4, 1])

                        with left:
                            st.markdown(
                                f"**Change {index + 1}** · "
                                f"`{str(change_id)[:12]}`"
                            )
                            st.caption(
                                f"{created_at} · Status: {status} · "
                                f"{total_files} file(s) · "
                                f"{reverted_files} reverted"
                            )

                        with right:
                            if st.button(
                                "View details",
                                key=f"history_view_{change_id}"
                            ):
                                st.session_state[
                                    "history_selected_change"
                                ] = change_id
                                st.rerun()

                # Display details for the selected change only.
                selected_change = st.session_state.get(
                    "history_selected_change"
                )

                if selected_change:
                    st.divider()
                    st.subheader("Change details")

                    details = api_request(
                        "GET",
                        f"/repositories/{repo_id}/code/history/"
                        f"{selected_change}"
                    )

                    if details is not None:
                        files = details.get("files", [])

                        for file_index, file_item in enumerate(files):
                            file_path = file_item.get("path", "Unknown")
                            action = file_item.get("action", "modify")
                            reverted = file_item.get("reverted", False)

                            with st.expander(
                                f"{action.upper()}: {file_path}",
                                expanded=True
                            ):
                                if reverted:
                                    st.info("This file has already been reverted.")

                                diff = file_item.get("diff", "")
                                st.code(
                                    diff or "No diff available.",
                                    language="diff"
                                )

                                if not reverted:
                                    if st.button(
                                        f"Revert {file_path}",
                                        key=(
                                            f"history_revert_"
                                            f"{selected_change}_{file_index}"
                                        )
                                    ):
                                        with st.spinner(
                                            f"Reverting {file_path}..."
                                        ):
                                            result = api_request(
                                                "POST",
                                                f"/repositories/{repo_id}/"
                                                f"code/history/{selected_change}/"
                                                f"revert-file",
                                                params={"path": file_path}
                                            )

                                        if result and result.get("status") == "reverted":
                                            st.success(
                                                f"Reverted {file_path}."
                                            )
                                            if result.get("reindex_required"):
                                                st.warning(
                                                    "Repository index is outdated. "
                                                    "Re-index before asking codebase "
                                                    "questions."
                                                )
                                            st.rerun()

                    if st.button(
                        "Close change details",
                        key="history_close_details"
                    ):
                        st.session_state[
                            "history_selected_change"
                        ] = None
                        st.rerun()

                st.divider()
                st.subheader("Undo latest change")

                st.warning(
                    "Undo restores the latest active change to its previous "
                    "file contents. If files have changed since then, the "
                    "backend will reject the operation rather than overwrite "
                    "those changes."
                )

                confirm_undo = st.checkbox(
                    "I want to undo the latest change",
                    key="confirm_history_undo"
                )

                if st.button(
                    "↩️ Undo latest change",
                    type="primary",
                    disabled=not confirm_undo,
                    key="history_undo_latest"
                ):
                    with st.spinner("Undoing latest change..."):
                        result = api_request(
                            "POST",
                            f"/repositories/{repo_id}/code/history/undo"
                        )

                    if result and result.get("status") == "undone":
                        st.success("Latest change successfully undone.")

                        if result.get("reindex_required"):
                            st.warning(
                                "Repository index is outdated. "
                                "Re-index before asking codebase questions."
                            )

                        st.session_state["history_selected_change"] = None
                        st.session_state["confirm_history_undo"] = False
                        st.rerun()


# =========================================================
# FOOTER
# =========================================================

st.divider()

st.caption(
    "AI Codebase Engineer · FastAPI + Streamlit · "
    "Repository intelligence powered by AST, hybrid search and LLMs"
)
