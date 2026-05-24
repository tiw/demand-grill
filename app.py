"""Demand Grill — Streamlit dual-pane UI (v0.1).

Layout (per ARCHITECTURE §3.3):

    ┌──────────────── Chat (stream) ─┬──────── MRD Doc (editable) ──┐
    │ User: ...                       │ # MRD Draft                  │
    │ AI:   (streaming...)            │ ## Background ...            │
    │                                 │ ## Objective ...             │
    │ [chat input]                    │ ## Key Actions ...           │
    └─────────────────────────────────┴──────────────────────────────┘

Run:
    pip install -r requirements.txt
    cp .env.example .env  # fill in your OPENAI_API_KEY (and LangSmith key)
    streamlit run app.py
"""

from __future__ import annotations

import os
import time
import traceback
from uuid import uuid4

import streamlit as st
from dotenv import load_dotenv

load_dotenv()  # must come before any module that reads env

from src.export import to_html, to_json, to_markdown, to_zip  # noqa: E402
from src.graph import get_graph, step_streaming  # noqa: E402
from src.persistence import get_default_store, get_session_store  # noqa: E402
from src.state import MRDState  # noqa: E402

# =============================================================================
# Page config
# =============================================================================
st.set_page_config(
    page_title="Demand Grill — 需求挖掘助手",
    page_icon="🔥",
    layout="wide",
    initial_sidebar_state="expanded",
)


# =============================================================================
# Session state init
# =============================================================================
def _init_session() -> None:
    if "thread_id" not in st.session_state:
        st.session_state.thread_id = uuid4().hex
    if "chat_history" not in st.session_state:
        # mirror of state.chat_history for fast UI reads
        st.session_state.chat_history = []
    if "mrd_markdown" not in st.session_state:
        st.session_state.mrd_markdown = "_等待第一轮对话..._"
    if "missing_fields" not in st.session_state:
        st.session_state.missing_fields = []
    if "stage" not in st.session_state:
        st.session_state.stage = "icebreaker"
    if "mrd_state_dict" not in st.session_state:
        # Full MRDState dump — kept here so Export can serialize without
        # re-querying the checkpointer (and works even mid-conversation).
        st.session_state.mrd_state_dict = MRDState().model_dump(mode="json")
    if "edit_mode" not in st.session_state:
        st.session_state.edit_mode = False
    if "first_render" not in st.session_state:
        st.session_state.first_render = True


_init_session()


# =============================================================================
# Session switching
# =============================================================================
def _reset_session_state() -> None:
    """Drop UI mirrors so a fresh / loaded session can populate them."""
    for k in (
        "chat_history",
        "mrd_markdown",
        "missing_fields",
        "stage",
        "edit_mode",
        "mrd_state_dict",
        "first_render",
    ):
        st.session_state.pop(k, None)


def _hydrate_from_state(state: MRDState) -> None:
    """Mirror an MRDState into st.session_state so the UI can render it."""
    st.session_state.chat_history = [
        {"role": t.role, "content": t.content} for t in state.chat_history
    ]
    st.session_state.mrd_markdown = state.mrd_markdown or "_等待第一轮对话..._"
    st.session_state.missing_fields = list(state.missing_fields)
    st.session_state.stage = (
        state.stage.value if hasattr(state.stage, "value") else str(state.stage)
    )
    st.session_state.mrd_state_dict = state.model_dump(mode="json")
    st.session_state.edit_mode = False
    # Don't show greeting for a session that already has content.
    st.session_state.first_render = len(state.chat_history) == 0


def switch_to_session(target_id: str) -> bool:
    """Load a historical session into the UI. Returns True on success."""
    graph = get_graph()
    config = {"configurable": {"thread_id": target_id}}
    snap = graph.get_state(config)

    state: MRDState | None = None
    if snap.values:
        try:
            state = MRDState.model_validate(snap.values)
        except Exception:  # noqa: BLE001
            state = None
    if state is None:
        # Fall back to on-disk artifacts (e.g. folder imported from elsewhere)
        state = get_session_store().load_state(target_id)
    if state is None:
        return False

    _reset_session_state()
    st.session_state.thread_id = target_id
    _hydrate_from_state(state)
    return True


def start_new_session() -> None:
    _reset_session_state()
    st.session_state.pop("thread_id", None)
    _init_session()  # re-seeds with a fresh uuid


# =============================================================================
# Sidebar — controls + diagnostics
# =============================================================================
with st.sidebar:
    st.title("🔥 Demand Grill")
    st.caption("v0.1 · 探索阶段 spike")

    # Check that the active provider's key is present.
    _interviewer_provider = os.getenv("INTERVIEWER_PROVIDER", "deepseek").lower()
    _extractor_provider = os.getenv("EXTRACTOR_PROVIDER", "deepseek").lower()
    _provider_to_envvar = {
        "deepseek": "DEEPSEEK_API_KEY",
        "openai": "OPENAI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
    }
    _missing_keys = sorted(
        {
            _provider_to_envvar[p]
            for p in (_interviewer_provider, _extractor_provider)
            if p in _provider_to_envvar and not os.getenv(_provider_to_envvar[p])
        }
    )
    if _missing_keys:
        st.error(
            "⚠️ 缺少 API Key：\n\n"
            + "\n".join(f"- `{k}`" for k in _missing_keys)
            + "\n\n请复制 `.env.example` 为 `.env` 并填写。"
        )
    else:
        st.success(
            f"Provider: **{_interviewer_provider}** "
            f"({os.getenv('INTERVIEWER_MODEL', 'deepseek-v4-pro')})"
        )

    st.divider()

    st.subheader("会话")
    st.code(f"thread_id: {st.session_state.thread_id[:12]}...", language=None)
    st.text(f"阶段：{st.session_state.stage}")
    if st.session_state.missing_fields:
        st.warning("缺失字段：\n" + "\n".join(f"- `{f}`" for f in st.session_state.missing_fields))
    else:
        st.success("当前阶段无缺失字段")

    if st.button("🔄 开新会话", use_container_width=True, type="primary"):
        start_new_session()
        st.rerun()

    st.divider()

    # ------- Historical sessions -------
    st.subheader("📚 历史 MRD")
    _session_store = get_session_store()
    _all_sessions = _session_store.list_sessions()

    if not _all_sessions:
        st.caption("还没有历史 MRD。")
    else:
        st.caption(f"共 {len(_all_sessions)} 份。点击切换；🗑 删除。")
        for meta in _all_sessions[:30]:  # cap UI to 30 most recent
            sid = meta["session_id"]
            is_current = sid == st.session_state.thread_id
            title = (meta.get("title") or "未命名草稿").strip() or "未命名草稿"
            stage = meta.get("stage", "?")
            updated = meta.get("updated_at", "")[:16].replace("T", " ")
            done_marker = "✅" if meta.get("is_complete") else "·"

            row = st.container()
            with row:
                col_title, col_del = st.columns([5, 1])
                with col_title:
                    label = f"{done_marker} {title[:22]}"
                    if is_current:
                        st.markdown(f"**▶ {label}**")
                        st.caption(f"`{stage}` · {updated} · 当前会话")
                    else:
                        if st.button(
                            label,
                            key=f"sw_{sid}",
                            use_container_width=True,
                            help=f"{title}\n阶段: {stage}\n更新: {updated}",
                        ):
                            switch_to_session(sid)
                            st.rerun()
                        st.caption(f"`{stage}` · {updated}")
                with col_del:
                    if st.button(
                        "🗑",
                        key=f"del_{sid}",
                        help="删除这个 MRD（不可撤销）",
                    ):
                        _session_store.delete(sid)
                        if is_current:
                            start_new_session()
                        st.rerun()

    st.divider()

    st.subheader("数据飞轮")
    store = get_default_store()
    diffs = store.list_for_session(st.session_state.thread_id)
    st.metric("本会话 Edit Diff 数", len(diffs))
    if st.button("📥 导出全部 Diff (JSONL)", use_container_width=True):
        out = "./data/edit_diffs_export.jsonl"
        n = store.export_jsonl(out)
        st.success(f"已导出 {n} 条 → {out}")

    st.divider()
    with st.expander("📐 架构提示"):
        st.markdown(
            "- 左栏对话由 **Interviewer Agent** 生成\n"
            "- 右栏文档由 **Drafter Node**（Jinja2，不调 LLM）渲染\n"
            "- 你在右栏的修改 → **Edit Diff 入库**，构成数据飞轮"
        )


# =============================================================================
# Main two-pane layout
# =============================================================================
left, right = st.columns([1, 1], gap="large")

# -----------------------------------------------------------------------------
# LEFT: Chat
# -----------------------------------------------------------------------------
with left:
    st.subheader("💬 访谈对话")

    # First-render greeting (don't burn tokens until user types)
    if not st.session_state.chat_history and st.session_state.first_render:
        st.info(
            "你好！告诉我你想梳理什么需求？例如：\n\n"
            "> 我们想在 App 里加个签到换积分的功能。"
        )
        st.session_state.first_render = False

    # Render chat history
    chat_container = st.container(height=520)
    with chat_container:
        for turn in st.session_state.chat_history:
            with st.chat_message(turn["role"]):
                st.markdown(turn["content"])

    # Input
    user_input = st.chat_input("输入你的需求或回答...")

    if user_input:
        # 1. echo user msg immediately
        st.session_state.chat_history.append({"role": "user", "content": user_input})
        with chat_container:
            with st.chat_message("user"):
                st.markdown(user_input)

        # 2. run graph + stream the assistant reply
        with chat_container:
            with st.chat_message("assistant"):
                placeholder = st.empty()
                buffer: list[str] = []
                final_state: MRDState | None = None

                try:
                    for event_type, payload in step_streaming(
                        user_input, thread_id=st.session_state.thread_id
                    ):
                        if event_type == "token":
                            buffer.append(payload)
                            placeholder.markdown("".join(buffer) + "▌")
                        elif event_type == "done":
                            final_state = payload

                    if buffer:
                        placeholder.markdown("".join(buffer))
                    elif final_state and final_state.last_assistant_message:
                        # fallback: provider didn't stream, show full message
                        placeholder.markdown(final_state.last_assistant_message)

                except Exception as e:  # noqa: BLE001
                    placeholder.error(
                        f"调用 LLM 失败：{e}\n\n"
                        f"```\n{traceback.format_exc()[-800:]}\n```"
                    )
                    st.stop()

        # 3. mirror to UI session state
        if final_state:
            assistant_text = final_state.last_assistant_message or "".join(buffer)
            st.session_state.chat_history.append(
                {"role": "assistant", "content": assistant_text}
            )
            st.session_state.mrd_markdown = final_state.mrd_markdown or st.session_state.mrd_markdown
            st.session_state.missing_fields = final_state.missing_fields
            st.session_state.stage = final_state.stage.value if hasattr(final_state.stage, "value") else str(final_state.stage)
            # Snapshot the full state for Export (avoids hitting checkpointer).
            st.session_state.mrd_state_dict = final_state.model_dump(mode="json")

            # 4. persist artifacts to data/sessions/<id>/ — so this MRD shows
            #    up in the history list and can be re-opened later.
            try:
                get_session_store().save(final_state)
            except Exception as exc:  # noqa: BLE001
                # Don't let a disk hiccup ruin the chat experience.
                st.toast(f"⚠️ 保存到磁盘失败：{exc}", icon="⚠️")

        st.rerun()


# -----------------------------------------------------------------------------
# RIGHT: MRD Doc (read by default, edit on toggle)
# -----------------------------------------------------------------------------
with right:
    header_col1, header_col2, header_col3 = st.columns([2, 1, 1])
    with header_col1:
        st.subheader("📄 MRD 草稿")
    with header_col2:
        # Build the current state once for both export + edit-mode merging.
        current_state = MRDState.model_validate(st.session_state.mrd_state_dict)
        # Make sure the export uses the latest rendered markdown (which may
        # have been hand-edited by the user in this session).
        if st.session_state.mrd_markdown and not st.session_state.mrd_markdown.startswith("_等待"):
            current_state.mrd_markdown = st.session_state.mrd_markdown

        with st.popover("📤 导出", use_container_width=True):
            st.caption("选择导出格式：")

            md_name, md_text = to_markdown(current_state)
            st.download_button(
                "📝 Markdown (.md)",
                data=md_text.encode("utf-8"),
                file_name=md_name,
                mime="text/markdown",
                use_container_width=True,
                key="dl_md",
            )

            html_name, html_text = to_html(current_state)
            st.download_button(
                "🌐 HTML (.html)",
                data=html_text.encode("utf-8"),
                file_name=html_name,
                mime="text/html",
                use_container_width=True,
                key="dl_html",
            )

            json_name, json_text = to_json(current_state)
            st.download_button(
                "🧩 JSON (.json)",
                data=json_text.encode("utf-8"),
                file_name=json_name,
                mime="application/json",
                use_container_width=True,
                key="dl_json",
            )

            st.divider()

            # Whole-folder zip — includes meta.json + all 3 artifacts
            try:
                zip_name, zip_bytes = to_zip(current_state)
                st.download_button(
                    "📦 全部打包 (.zip)",
                    data=zip_bytes,
                    file_name=zip_name,
                    mime="application/zip",
                    use_container_width=True,
                    key="dl_zip",
                    type="primary",
                    help="包含 meta.json + mrd.md + mrd.json + mrd.html，"
                    "整份会话目录的归档。",
                )
            except Exception as exc:  # noqa: BLE001
                st.warning(f"打包失败：{exc}")

            st.caption(
                "Markdown 适合贴 Confluence / 语雀；"
                "HTML 适合发邮件分享；"
                "JSON 含完整 State，适合接下游系统；"
                "Zip 是整个会话目录的归档。"
            )

    with header_col3:
        if st.session_state.edit_mode:
            label = "👁 预览"
        else:
            label = "✏️ 编辑"
        if st.button(label, use_container_width=True, key="toggle_edit"):
            st.session_state.edit_mode = not st.session_state.edit_mode
            st.rerun()

    if st.session_state.edit_mode:
        st.caption(
            "💡 你的修改会以 Edit Diff 形式入库，是 AI 持续学习的关键数据。"
        )

        edited = st.text_area(
            label="MRD",
            value=st.session_state.mrd_markdown,
            height=540,
            label_visibility="collapsed",
            key="mrd_editor",
        )

        save_col, cancel_col = st.columns(2)
        with save_col:
            if st.button("💾 保存修改", type="primary", use_container_width=True):
                ai_version = st.session_state.mrd_markdown
                user_version = edited
                if ai_version != user_version:
                    store = get_default_store()
                    row_id = store.record(
                        session_id=st.session_state.thread_id,
                        field_path="mrd_markdown",
                        ai_version=ai_version,
                        user_version=user_version,
                    )
                    st.toast(f"✅ Edit Diff 已记录 (id={row_id})", icon="🔥")
                    # write user version back so AI sees it next turn
                    st.session_state.mrd_markdown = user_version
                else:
                    st.toast("无修改，未记录")
                st.session_state.edit_mode = False
                time.sleep(0.5)
                st.rerun()

        with cancel_col:
            if st.button("✖️ 取消", use_container_width=True):
                st.session_state.edit_mode = False
                st.rerun()
    else:
        st.markdown(st.session_state.mrd_markdown)


# =============================================================================
# Footer
# =============================================================================
st.caption(
    "Demand Grill v0.1 · 仅用于探索阶段 PMF 验证 · "
    "[查看 ARCHITECTURE.md](./ARCHITECTURE.md) 了解设计权衡"
)
