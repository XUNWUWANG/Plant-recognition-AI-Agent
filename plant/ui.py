"""Gradio 界面(全中文):登录 → 识别/问答 → 历史与反馈。

- 登录后会话 token 存于 gr.State,服务端内存保存会话(CR-016);
- 未登录不能提问/查看历史;
- 结果末尾显示真实耗时与路线;支持复制结果;
- 右侧结果以卡片样式排版;隐藏 Gradio 自带脚注。
"""

import json
import os

import gradio as gr

import auth.service as auth_service
from db import qa as qa_db
from db import ensure_db

from . import orchestrator
from .pages import (admin_base, admin_data, admin_eval, admin_kb,
                    diagnosis as diagnosis_page, messages as messages_page)

_ROUTE = {"大模型识别": "api", "本地模型识别": "local"}

_FALLBACK = ["向日葵", "玫瑰", "月季", "茉莉", "百合", "郁金香", "康乃馨", "栀子花",
             "山茶花", "菊花", "桂花", "杜鹃花", "绿萝", "吊兰", "龟背竹", "富贵竹",
             "发财树", "芦荟", "多肉", "仙人掌"]

HISTORY_HEADERS = ["ID", "用户", "问题", "识别植物", "路线", "时间", "评分", "反馈"]

_DB_READY = False

_CSS = """
.gradio-container { max-width: 1120px !important; margin: 0 auto !important; }
.gradio-container .gr-row { align-items: flex-start !important; }
#hdr h1, #hdr h2 { margin: .1em 0 .35em; }
#out-box { border: 1px solid #e4e7e4; border-radius: 12px; padding: 16px 20px;
           background: #fcfdfc; min-height: 360px; overflow-y: auto; }
#out-box h2 { font-size: 1.3em; margin: .2em 0 .4em; color: #2f6b3f;
              border-bottom: 2px solid #cfe6d3; padding-bottom: 6px; }
#out-box h3 { margin: .9em 0 .35em; color: #1f4e79; }
#out-box ul { padding-left: 1.3em; margin: .35em 0; }
#out-box li { margin: .22em 0; }
#out-box blockquote { color: #7a7a7a; border-left: 3px solid #c9c9c9;
                      margin: .5em 0; padding: 2px 0 2px 10px; }
#copy-btn { width: auto !important; }
#muted-note p { color: #8a8f8a; font-size: 13px; margin: 4px 0; }
img { border-radius: 8px; }
"""


def _ensure_ready():
    global _DB_READY
    if not _DB_READY:
        ensure_db()
        _DB_READY = True


def _maybe_ensure(db_path):
    if db_path is None:
        _ensure_ready()


def supported_classes():
    try:
        with open(os.path.join("models", "classes.json"), encoding="utf-8") as f:
            c = json.load(f)
        return c if c else _FALLBACK
    except Exception:
        return _FALLBACK


def example_images():
    ex = [("向日葵", "data/向日葵/000001.jpeg"),
          ("百合", "data/百合/000001.jpg"),
          ("绿萝", "data/绿萝/000004.jpg"),
          ("发财树", "data/发财树/000005.jpg")]
    return [(lab, os.path.abspath(p)) for lab, p in ex if os.path.exists(p)]


# ---------- 认证与会话 ----------

def _user(token, db_path=None):
    _maybe_ensure(db_path)
    return auth_service.get_user_by_token(token, db_path=db_path)


def login_fn(username, password, db_path=None):
    _maybe_ensure(db_path)
    token = auth_service.login(username, password, db_path=db_path)
    if not token:
        return None, "登录失败:用户名或密码错误", "未登录"
    user = auth_service.get_user_by_token(token, db_path=db_path)
    label = f"当前用户:{user['username']}({user['role']})"
    return token, f"登录成功,欢迎 {user['display_name'] or user['username']}", label


def logout_fn(token):
    auth_service.logout(token)
    return None, "已退出登录", "未登录"


def admin_visibility(token):
    """登录后按角色切换管理端入口可见性(回调内仍会再次校验角色)。"""
    user = auth_service.get_user_by_token(token) if token else None
    return gr.update(visible=bool(user and user.get("role") == "admin"))


def change_password_fn(token, old_password, new_password, db_path=None):
    user = _user(token, db_path)
    if not user:
        return "请先登录。"
    try:
        auth_service.change_password(user["id"], old_password, new_password,
                                     db_path=db_path)
    except Exception as e:  # noqa: BLE001
        return f"修改失败: {e}"
    return "密码已修改,请重新登录。"


# ---------- 问答 / 反馈 / 历史 ----------

def run_qa(img, route_label, question, token=None, db_path=None):
    """界面问答:必须已登录;返回 (Markdown, qa_id)。"""
    user = _user(token, db_path)
    if not user:
        return "请先登录后再提问。", None
    route = _ROUTE.get(route_label, "api")
    try:
        md = orchestrator.agent_handle(img, route, question,
                                       user_id=user["id"], db_path=db_path)
        qa_id = qa_db.latest_qa_id(user["id"], db_path=db_path)
        return md, qa_id
    except Exception as e:  # noqa: BLE001
        return f"出错了: {e}", None


def run(img, route_label, question, token=None, db_path=None):
    """兼容旧调用:只返回 Markdown 文本。"""
    return run_qa(img, route_label, question, token, db_path)[0]


def submit_feedback(token, qa_id, rating, comment, db_path=None):
    user = _user(token, db_path)
    if not user:
        return "请先登录后再提交反馈。"
    if not qa_id:
        return "还没有可评价的回答,请先提问。"
    try:
        qa_db.add_feedback(int(qa_id), user["id"], rating, comment,
                           db_path=db_path)
    except Exception as e:  # noqa: BLE001
        return f"反馈失败: {e}"
    return "反馈已提交,谢谢!"


def history_rows(token, db_path=None):
    user = _user(token, db_path)
    if not user:
        return [], "请先登录查看历史记录。"
    rows = qa_db.list_history(user_id=user["id"],
                              is_admin=(user["role"] == "admin"),
                              db_path=db_path)
    data = [[r["id"], r.get("username") or "", r.get("question") or "",
             r.get("recognized_plant") or "", r.get("route") or "",
             r.get("created_at") or "",
             r["rating"] if r.get("rating") is not None else "",
             r.get("comment") or ""] for r in rows]
    scope = "管理员可见全部" if user["role"] == "admin" else "仅本人"
    return data, f"共 {len(rows)} 条记录({scope})"


# ---------- 界面 ----------

def _home_announcements():
    """首页显示最新已发布公告(最多 3 条);刷新页面才更新。"""
    try:
        from db import messages as msg_db
        anns = msg_db.latest_announcements(3)
    except Exception:  # noqa: BLE001
        return ""
    if not anns:
        return ""
    lines = ["### 最新公告"]
    for a in anns:
        lines.append(f"- **{a['title']}**:{a['body']}")
    return "\n".join(lines)


def build():
    _ensure_ready()
    cls = supported_classes()
    samples = example_images()
    choices = samples if samples else [("(无示例)", "")]

    with gr.Blocks(title="植物识别与养护问答助手") as demo:
        session = gr.State(None)
        qa_state = gr.State(None)

        gr.Markdown("## 植物识别与养护问答助手\n"
                    "请先登录;登录后可上传照片识别植物,或直接输入养护问题,查看历史与反馈。",
                    elem_id="hdr")
        announcement_md = gr.Markdown(_home_announcements())
        login_status = gr.Markdown("未登录")
        with gr.Row():
            username = gr.Textbox(label="用户名", scale=2)
            password = gr.Textbox(label="密码", type="password", scale=2)
            login_btn = gr.Button("登录", variant="primary")
            logout_btn = gr.Button("退出登录")
        auth_msg = gr.Markdown("")

        with gr.Tabs():
            with gr.Tab("植物识别 / 养护问答"):
                with gr.Row():
                    with gr.Column(scale=5):
                        img = gr.Image(
                            type="filepath", height=300, label="植物照片(可上传/拍照/粘贴)",
                            sources=["upload", "webcam", "clipboard"], interactive=True)
                        question = gr.Textbox(
                            label="想问什么?(可不填)", lines=2,
                            placeholder="例如:叶子发黄怎么办?多久浇一次水?")
                        gr.Examples(
                            examples=[["绿萝叶子发黄怎么办"], ["黄金葛怎么养"], ["多肉夏天怎么浇水"]],
                            inputs=[question], label="示例问题")
                        route = gr.Radio(list(_ROUTE), value=list(_ROUTE)[0],
                                         label="识别方式",
                                         info="大模型:联网识别+AI 生成建议,消耗少量 API 额度;"
                                              "本地模型:识别与建议全离线,不耗额度。")
                        btn = gr.Button("开始识别 / 提问", variant="primary")
                        sample = gr.Radio(choices=choices, value=None,
                                          label="或从示例中选择一张")
                        clear = gr.Button("清空", size="sm")
                    with gr.Column(scale=6):
                        out = gr.Markdown(label="结果", elem_id="out-box")
                        copy_btn = gr.Button("复制结果", size="sm", elem_id="copy-btn")
                        with gr.Row():
                            rating = gr.Radio([1, 2, 3, 4, 5], label="对本次回答评分")
                            comment = gr.Textbox(label="反馈意见(可不填)", lines=2, scale=2)
                        feedback_btn = gr.Button("提交反馈", size="sm")
                        fb_msg = gr.Markdown("")

                gr.Markdown(f"当前支持识别 {len(cls)} 种:{'、'.join(cls)}", elem_id="muted-note")

            with gr.Tab("历史记录"):
                refresh_btn = gr.Button("刷新")
                hist_summary = gr.Markdown("")
                hist_table = gr.Dataframe(headers=HISTORY_HEADERS, interactive=False)

            with gr.Tab("病虫害诊断"):
                diagnosis_page.build(session)

            with gr.Tab("消息与公告"):
                messages_page.build_user_tab(session)

            with gr.Tab("修改密码"):
                old_pw = gr.Textbox(label="原密码", type="password")
                new_pw = gr.Textbox(label="新密码", type="password")
                change_btn = gr.Button("修改密码")
                pw_msg = gr.Markdown("")

        with gr.Tabs(visible=False) as admin_tabs:
            with gr.Tab("管理端 · 基础数据"):
                admin_base.build(session)
            with gr.Tab("管理端 · 评测"):
                admin_eval.build(session)
            with gr.Tab("管理端 · 知识库"):
                admin_kb.build(session)
            with gr.Tab("管理端 · 公告消息"):
                messages_page.build_admin_tab(session)
            with gr.Tab("管理端 · 数据字典/导入导出"):
                admin_data.build(session)

        login_btn.click(login_fn, [username, password], [session, auth_msg, login_status])
        login_btn.click(admin_visibility, [session], [admin_tabs])
        logout_btn.click(logout_fn, [session], [session, auth_msg, login_status])
        logout_btn.click(admin_visibility, [session], [admin_tabs])

        sample.select(lambda v: v if v else None, inputs=[sample], outputs=[img])
        btn.click(run_qa, [img, route, question, session], [out, qa_state])
        question.submit(run_qa, [img, route, question, session], [out, qa_state])
        clear.click(lambda: (None, "", ""), outputs=[img, question, out])
        feedback_btn.click(submit_feedback,
                           [session, qa_state, rating, comment], [fb_msg])
        refresh_btn.click(history_rows, [session], [hist_table, hist_summary])
        change_btn.click(change_password_fn, [session, old_pw, new_pw], [pw_msg])

        copy_btn.click(None, js="""
        () => {
          const box = document.getElementById('out-box');
          const txt = box ? (box.innerText || box.textContent || '').trim() : '';
          if (!txt) return;
          const btn = document.getElementById('copy-btn');
          const target = btn ? (btn.tagName === 'BUTTON' ? btn : btn.querySelector('button') || btn) : null;
          const orig = target ? target.textContent : '';
          const flash = () => { if (target) { target.textContent = '已复制'; setTimeout(() => { target.textContent = orig; }, 1400); } };
          const fallback = (s) => {
            const t = document.createElement('textarea');
            t.value = s; t.style.position = 'fixed'; t.style.opacity = '0';
            document.body.appendChild(t); t.select();
            try { document.execCommand('copy'); } catch (e) {}
            document.body.removeChild(t); flash();
          };
          if (navigator.clipboard && window.isSecureContext) {
            navigator.clipboard.writeText(txt).then(flash, () => fallback(txt));
          } else { fallback(txt); }
        }""")

        demo.load(None, js="""
        () => {
          setTimeout(() => {
            const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
            const targets = [];
            while (walk.nextNode()) {
              const s = (walk.currentNode.textContent || '').trim();
              if (s === 'Runs' || s === 'Flag' || /Built with Gradio/.test(s)
                  || /使用 Gradio 构建/.test(s) || /通过 API/.test(s)) {
                let el = walk.currentNode.parentElement;
                for (let i = 0; i < 5 && el; i++) {
                  const c = typeof el.className === 'string' ? el.className : '';
                  if (/footer|more|status|overflow|settings/i.test(c)) { targets.push(el); break; }
                  el = el.parentElement;
                }
              }
            }
            targets.forEach(el => el.remove());
          }, 1200);
        }""")
        # 只抹掉“/预估秒”那截,保留实时秒数(Gradio 队列预估时间不准)
        demo.load(None, js="""
        () => {
          const strip = () => {
            const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
            const hits = [];
            while (walker.nextNode()) {
              const n = walker.currentNode, t = n.nodeValue || '';
              const m = t.match(/(\\d+(?:\\.\\d+)?s?)\\s*\\/\\s*\\d+(?:\\.\\d+)?s/);
              if (m) hits.push([n, m[1]]);
              else if (/^\\s*\\/\\s*\\d+(?:\\.\\d+)?s\\s*$/.test(t)) hits.push([n, '']);
            }
            hits.forEach(([n, v]) => { if (n.nodeValue !== v) n.nodeValue = v; });
          };
          strip();
          const obs = new MutationObserver(strip);
          obs.observe(document.body, { subtree: true, childList: true, characterData: true });
        }""")
    return demo


demo = build()


def launch():
    _ensure_ready()
    demo.queue().launch(server_name="127.0.0.1", share=False,
                        footer_links=[], run_history=False, css=_CSS)
