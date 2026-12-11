(function () {
  "use strict";

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var esc = function (v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };

  var STAGES = ["任务书", "双方案", "方案融合", "方案复核", "执行 A", "审核 B", "复核 C", "终审 D", "完成"];
  var TASK_TYPES = [
    { id: "需求", name: "需求分析", desc: "澄清目标、边界与验收口径" },
    { id: "调研", name: "方案调研", desc: "比较路径，输出选型建议" },
    { id: "运维", name: "系统运维", desc: "变更、检查与回滚预案" },
    { id: "开发", name: "软件开发", desc: "在 worktree 内实现与提交" },
    { id: "测试", name: "项目测试", desc: "用例、执行与缺陷记录" },
    { id: "审核", name: "资料审核", desc: "材料核对与结论归档" }
  ];

  // ── 后端 API 客户端 ─────────────────────────────────────────
  // token 从 URL ?token= 取，后续所有请求带上；WS 同参。
  var TOKEN = new URLSearchParams(location.search).get("token") || "";
  var API = {
    online: false,
    ws: null,
    fetch: function (path, opts) {
      opts = opts || {};
      var sep = path.indexOf("?") >= 0 ? "&" : "?";
      var url = path + sep + "token=" + encodeURIComponent(TOKEN);
      opts.headers = Object.assign({ "X-LZY-Token": TOKEN }, opts.headers || {});
      return fetch(url, opts).then(function (r) {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      });
    },
    connect: function () {
      var proto = location.protocol === "https:" ? "wss" : "ws";
      var ws = new WebSocket(proto + "://" + location.host + "/ws?token=" + encodeURIComponent(TOKEN));
      ws.onopen = function () { API.online = true; };
      ws.onclose = function () { API.online = false; setTimeout(API.connect, 3000); };
      ws.onmessage = function (e) {
        var ev;
        try { ev = JSON.parse(e.data); } catch (x) { return; }
        if (ev.type === "event" && ev.task_id) {
          loadTasks();  // 简化：事件到达即刷新列表（后续可增量）
        } else if (ev.type === "task_updated") {
          loadTasks();
        }
      };
      API.ws = ws;
    }
  };

  // 任务列表：直接用后端返回的 task 结构（字段名前后端一致，无映射层）
  var tasks = [];

  function loadTasks() {
    return API.fetch("/api/tasks").then(function (d) {
      tasks = d.tasks || [];
      renderApp();
    }).catch(function () { /* 离线时保留空列表 */ });
  }

  var FS_ROWS = [
    { kind: "D", name: "/home/zxw/projects/lzy-agentic", meta: "git · main" },
    { kind: "D", name: "/home/zxw/projects/ai-max-395", meta: "git · main" },
    { kind: "D", name: "/mnt/c/Users/zxw/Documents", meta: "白名单" },
    { kind: "D", name: "/mnt/c/Users/zxw/Downloads", meta: "白名单" },
    { kind: "D", name: "/tmp", meta: "白名单" },
    { kind: "F", name: "/home/zxw/notes.md", meta: "12 KB" }
  ];

  var CATEGORIES = ["全部", "开发环境", "网络", "工具软件", "调试和日志", "自动测试", "浏览器", "微软办公套件", "图像处理", "三维建模", "游戏引擎", "音视频"];

  var tools = [
    { id: "qie-ai", name: "qie-ai 底座管理", cat: "网络", path: "/usr/local/bin/qie_ai", ver: "v2.4.1", state: "installed", cmd: "qie_ai status" },
    { id: "opencode", name: "opencode", cat: "开发环境", path: "/home/zxw/.opencode/bin/opencode", ver: "v2.4.5", state: "installed", cmd: "opencode --version" },
    { id: "ornith", name: "Ornith 启停脚本", cat: "开发环境", path: "C:\\local-desk\\start_ornith.ps1", ver: "8094", state: "installed", cmd: "powershell -File start_ornith.ps1 -?" },
    { id: "small-llm", name: "标题小模型服务", cat: "网络", path: "127.0.0.1:8090", ver: "qwen3-1.7b", state: "installed", cmd: "curl /v1/models" },
    { id: "webview2", name: "WebView2 Runtime", cat: "浏览器", path: "C:\\Program Files (x86)\\Microsoft\\EdgeWebView\\Application", ver: "158.0.4370.61", state: "installed", cmd: "msedgewebview2 --version" },
    { id: "vscode", name: "Visual Studio Code", cat: "工具软件", path: "/usr/share/code/code", ver: "1.96", state: "installed", cmd: "code --version" },
    { id: "blender", name: "Blender", cat: "三维建模", path: "/opt/blender/blender", ver: "—", state: "missing", cmd: "blender --version" },
    { id: "ffmpeg", name: "ffmpeg", cat: "音视频", path: "/usr/bin/ffmpeg", ver: "—", state: "failed", cmd: "ffmpeg -version" }
  ];

  var logs = [
    { ts: "01:04:22", tool: "qie-ai", kind: "检测", status: "成功", detail: "conflicts 为空，units 正常" },
    { ts: "00:58:10", tool: "opencode", kind: "检测", status: "成功", detail: "v2.4.5，serve 49374" },
    { ts: "00:41:37", tool: "ffmpeg", kind: "检测", status: "失败", detail: "命令退出码 127" },
    { ts: "12-10 23:12", tool: "blender", kind: "检测", status: "未检测到", detail: "路径不存在" }
  ];

  var state = {
    route: "tasks",
    taskView: null,
    taskDetail: null,
    network: "lan",
    category: "全部",
    search: "",
    wizard: { step: 1, type: null, dirs: [], settings: "", text: "", attachments: [] },
    qSelected: -1,
    qCustom: "",
    urlDraft: "",
    cleanSelected: []
  };

  // 直接用后端状态值（draft/taskbook_review/.../done/aborted）决定样式与中文
  var STATUS_UI = {
    draft: ["badge-draft", "草稿"], taskbook_review: ["badge-wait", "任务书确认"],
    plan_dual: ["badge-running", "双方案"], plan_merge: ["badge-running", "方案融合"],
    plan_confirm: ["badge-running", "方案复核"], execution_A: ["badge-running", "执行 A"],
    review_B: ["badge-running", "审核 B"], revise_B: ["badge-running", "修正 B"],
    review_C: ["badge-running", "复核 C"], final_review_D: ["badge-running", "终审 D"],
    done: ["badge-done", "已完成"], aborted: ["badge-aborted", "已终止"]
  };
  var STATUS_STAGE = {
    draft: 0, taskbook_review: 0, plan_dual: 1, plan_merge: 2, plan_confirm: 3,
    execution_A: 4, review_B: 5, revise_B: 5, review_C: 6, final_review_D: 7, done: 8, aborted: 0
  };

  function badge(status) {
    var b = STATUS_UI[status] || ["badge-draft", status || "—"];
    return '<span class="badge ' + b[0] + '">' + b[1] + "</span>";
  }

  // 最近一步的判定（后端 step.verdict），无则显示占位
  function lastVerdict(t) {
    var s = (t.steps || []).filter(function (x) { return x.verdict; });
    return s.length ? s[s.length - 1].verdict : "—";
  }

  function toast(msg, kind) {
    var root = $("#toast-root");
    var el = document.createElement("div");
    el.className = "toast" + (kind ? " t-" + kind : "");
    el.textContent = msg;
    root.appendChild(el);
    setTimeout(function () {
      el.style.opacity = "0";
      el.style.transform = "translateX(14px)";
      setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 220);
    }, 3200);
  }

  function openModal(html, size) {
    $("#modal-root").innerHTML =
      '<div class="modal-backdrop" data-action="backdrop-close">' +
      '<div class="modal panel ' + (size || "") + '" role="dialog" aria-modal="true">' + html + "</div></div>";
  }

  function closeModal() { $("#modal-root").innerHTML = ""; }

  function modalHead(eyebrow, title) {
    return '<div class="modal-head"><div><span class="eyebrow">' + esc(eyebrow) + "</span><h2>" + esc(title) +
      '</h2></div><button class="btn btn-ghost btn-icon" data-action="modal-close" aria-label="关闭">×</button></div>';
  }

  function stageStrip(idx, status) {
    var out = "";
    for (var i = 0; i < STAGES.length; i++) {
      var cls = (i < idx || (status === "done" && i === idx)) ? "done" : (i === idx && status !== "done" && status !== "aborted" ? "active" : "");
      out += '<i class="' + cls + '" title="' + esc(STAGES[i]) + '"></i>';
    }
    return '<div class="stage-strip">' + out + "</div>";
  }

  function renderTasks() {
    var h = '<div class="page-head"><div><span class="eyebrow">MISSION CONTROL</span>' +
      '<h1 class="page-title">任务控制台</h1>' +
      '<p class="page-sub">单任务串行流水线 · 状态由 WebSocket 实时同步 · git 痕迹为事实来源</p></div>' +
      '<div class="head-actions"><button class="btn" data-action="refresh">刷新状态</button>' +
      '<button class="btn btn-primary" data-action="new-task">＋ 新建任务</button></div></div>';

    h += '<div class="stat-grid">' +
      '<div class="panel stat-card"><div class="stat-label">运行中</div><div class="stat-value">01</div><div class="stat-foot">执行 A · hy4-flash</div></div>' +
      '<div class="panel stat-card c-amber"><div class="stat-label">等待人工</div><div class="stat-value">01</div><div class="stat-foot">任务书确认 / 模型提问</div></div>' +
      '<div class="panel stat-card c-green"><div class="stat-label">今日完成</div><div class="stat-value">03</div><div class="stat-foot">终审通过，待归档</div></div>' +
      '<div class="panel stat-card c-violet"><div class="stat-label">痕迹锚点</div><div class="stat-value">18</div><div class="stat-foot">tag · 跨 4 个任务</div></div></div>';

    h += '<div class="panel"><div class="panel-head"><h3>任务列表</h3><span class="panel-note">TOTAL ' + tasks.length + " · 点击行进入详情</span></div>" +
      '<table class="task-table"><thead><tr><th>任务</th><th>类型</th><th>流水线</th><th>状态</th><th>更新时间</th><th></th></tr></thead><tbody>';
    tasks.forEach(function (t) {
      h += '<tr><td><div><div class="task-title">' + esc(t.title) + '</div><div class="task-id">' + esc(t.id) + " · " + esc(t.branch || ("lzy/" + t.id)) + "</div></div></td>" +
        "<td><span class=\"task-type\">" + esc(t.type) + "</span></td>" +
        "<td>" + stageStrip(STATUS_STAGE[t.status] || 0, t.status) + "</td>" +
        "<td>" + badge(t.status) + "</td>" +
        '<td class="task-time">' + esc((t.updated_at || "").slice(5, 16).replace("T", " ") || "—") + "</td>" +
        '<td><button class="btn btn-sm" data-action="open-task" data-id="' + esc(t.id) + '">查看</button></td></tr>';
    });
    h += "</tbody></table></div>";
    return h;
  }

  function renderTaskDetail(t) {
    var h = '<div class="detail-head"><div class="page-head" style="margin-bottom:0"><div>' +
      '<button class="btn btn-ghost btn-sm" data-action="back-tasks">← 返回任务列表</button>' +
      '<span class="eyebrow" style="margin-top:14px">TASK / ' + esc(t.id) + "</span>" +
      '<h1 class="page-title">' + esc(t.title) + "</h1>" +
      '<div class="detail-meta"><span>' + badge(t.status) + "</span><span>类型 " + esc(t.type) + "</span>" +
      "<span>cwd <code>" + esc(t.cwd) + "</code></span><span>branch <code>" + esc(t.branch || "—") + "</code></span>" +
      "<span>基于 <code>" + esc(t.base_branch || "—") + "</code></span></div></div>" +
      '<div class="head-actions">' +
      '<button class="btn btn-danger btn-sm" data-action="abort-task"' + (t.status === "done" || t.status === "aborted" ? " disabled" : "") + '>终止任务</button>' +
      '<button class="btn btn-primary btn-sm" data-action="archive"' + (t.status !== "done" ? " disabled" : "") + '>归档任务</button>' +
      "</div></div></div>";

    var stageIdx = STATUS_STAGE[t.status] || 0;
    h += '<div class="panel pipeline"><div style="width:100%"><div class="panel-head" style="border:0;padding:0 0 14px"><h3>流水线阶段</h3>' +
      '<span class="panel-note">' + esc(STAGES[Math.min(stageIdx, STAGES.length - 1)]) + " · " + esc(t.status) + "</span></div>";
    STAGES.forEach(function (name, i) {
      var done = i < stageIdx || (t.status === "done" && i === stageIdx);
      var cls = done ? "is-done" : (i === stageIdx && t.status !== "done" && t.status !== "aborted" ? "is-active" : "");
      h += '<div class="stage ' + cls + '"><div class="stage-dot">' + (done ? "✓" : i + 1) + '</div><div class="stage-name">' + esc(name) + "</div></div>";
    });
    h += "</div></div>";

    h += '<div class="detail-grid"><div class="panel"><div class="panel-head"><h3>实时时间线</h3>' +
      '<button class="btn btn-sm" data-action="ask-question">模型提问 · 列表框</button></div><ul class="timeline">';
    t.events.slice().reverse().forEach(function (e) {
      h += '<li class="level-' + (e.level || "info") + '"><div class="tl-top"><span class="tl-time">' + esc((e.ts || "").slice(11, 19) || e.ts) +
        '</span><span class="tl-model"></span></div><div class="tl-msg">' + esc(e.message) + "</div></li>";
    });
    h += "</ul></div>";

    h += '<div><div class="panel"><div class="panel-head"><h3>MD 产物</h3><span class="panel-note">git 留痕</span></div>' +
      '<ul class="artifact-list">';
    t.artifacts.forEach(function (a) {
      var aname = (a.path || "").split("/").pop();
      h += '<li><span class="artifact-icon">MD</span><span class="artifact-name">' + esc(aname) +
        '</span><span class="artifact-kind">' + esc(a.kind || "MD") + '</span><button class="btn btn-sm" data-action="view-artifact" data-name="' + esc(aname) + '">预览</button></li>';
    });
    h += "</ul></div>" +
      '<div class="panel verdict-card"><div class="verdict-line"><span class="eyebrow" style="margin:0">当前判定</span><span class="verdict-value">' +
      esc(lastVerdict(t)) + '</span></div><div class="verdict-reason">' +
      "判定协议：PASS / MINOR / MAJOR / REJECT。MAJOR、REJECT 或 blocking: true 立即终止任务，不做模型间仲裁。</div></div></div></div>";
    return h;
  }

  function renderInfra() {
    var list = tools.filter(function (t) {
      var okCat = state.category === "全部" || t.cat === state.category;
      var q = state.search.trim().toLowerCase();
      var okQ = !q || (t.name + t.path + t.id).toLowerCase().indexOf(q) >= 0;
      return okCat && okQ;
    });
    var h = '<div class="page-head"><div><span class="eyebrow">INFRASTRUCTURE</span>' +
      '<h1 class="page-title">基础设施</h1>' +
      '<p class="page-sub">登记路径与参数 · 受控检测与维护 · 所有动作可审计</p></div>' +
      '<div class="head-actions"><input class="input" id="infra-search" style="width:220px" placeholder="搜索工具或路径" value="' + esc(state.search) + '">' +
      '<button class="btn" data-action="batch-check">批量检测</button>' +
      '<button class="btn btn-primary" data-action="add-tool">＋ 登记工具</button></div></div>';

    h += '<div class="category-row">';
    CATEGORIES.forEach(function (c) {
      h += '<button class="cat-chip' + (state.category === c ? " is-active" : "") + '" data-action="cat-select" data-cat="' + esc(c) + '">' + esc(c) + "</button>";
    });
    h += "</div>";

    h += '<div class="tool-grid">';
    if (!list.length) h += '<div class="panel empty-hint" style="grid-column:1/-1">当前分类下没有登记项</div>';
    list.forEach(function (t) {
      var st = t.state === "installed" ? ["state-installed", "已安装"]
        : t.state === "missing" ? ["state-missing", "未检测到"] : ["state-failed", "检测失败"];
      h += '<div class="panel tool-card"><div class="tool-top"><div><div class="tool-name">' + esc(t.name) +
        '</div><div class="tool-cat">' + esc(t.cat) + " · " + esc(t.id) + '</div></div><span class="badge ' + st[0] + '">' + st[1] + "</span></div>" +
        '<div class="tool-path">' + esc(t.path) + '</div><div class="tool-ver">版本 ' + esc(t.ver) + " · 检测命令 " + esc(t.cmd) + "</div>" +
        '<div class="tool-actions"><button class="btn btn-sm" data-action="check-tool" data-id="' + esc(t.id) + '">检测</button>' +
        '<button class="btn btn-sm" data-action="upgrade-tool" data-id="' + esc(t.id) + '">升级</button>' +
        '<button class="btn btn-sm" data-action="cleanup-tool" data-id="' + esc(t.id) + '">数据清理</button></div></div>';
    });
    h += "</div>";

    h += '<div class="panel" style="margin-top:18px"><div class="panel-head"><h3>操作日志</h3><span class="panel-note">infra_action</span></div>' +
      '<table class="log-table"><thead><tr><th>时间</th><th>工具</th><th>动作</th><th>状态</th><th>详情</th></tr></thead><tbody>';
    logs.forEach(function (l) {
      h += "<tr><td class=\"mono\">" + esc(l.ts) + "</td><td>" + esc(l.tool) + "</td><td>" + esc(l.kind) +
        "</td><td>" + esc(l.status) + "</td><td>" + esc(l.detail) + "</td></tr>";
    });
    h += "</tbody></table></div>";
    return h;
  }

  function renderVault() {
    return '<div class="page-head"><div><span class="eyebrow">VAULT / PLACEHOLDER</span>' +
      '<h1 class="page-title">保险柜</h1><p class="page-sub">当前仅预留入口，存储、加密与访问控制方案待定</p></div></div>' +
      '<div class="panel vault-wrap"><div class="vault-visual">' +
      '<div class="vault-ring r1"></div><div class="vault-ring r2"></div><div class="vault-ring r3"></div>' +
      '<div class="vault-lock"><svg viewBox="0 0 24 24"><rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/><circle cx="12" cy="15.5" r="1.3"/></svg></div></div>' +
      '<div class="vault-copy"><span class="eyebrow">RESERVED MODULE</span><h2>敏感信息将集中存放于此</h2>' +
      "<p>入口已按 v4 设计占位，功能不在本期范围。后续细化前不会写入任何数据。</p>" +
      "<ul><li>用户名与密码条目</li><li>密钥文件与证书</li><li>加密、访问控制与审计方案待定</li></ul>" +
      '<button class="btn" data-action="vault-soon" disabled>新增条目（规划中）</button></div></div>';
  }

  function renderApp() {
    // 顶栏标题固定不变（不随路由/详情切换），始终显示"天枢座舱"。
    $("#crumb-current").textContent = "天枢座舱";
    document.querySelectorAll(".rail-item[data-route]").forEach(function (el) {
      el.classList.toggle("is-active", el.dataset.route === state.route);
    });
    var root = $("#view-root");
    if (state.route === "tasks") {
      var t = state.taskDetail && state.taskDetail.id === state.taskView
        ? state.taskDetail
        : tasks.find(function (x) { return x.id === state.taskView; });
      root.innerHTML = (state.taskView && t) ? renderTaskDetail(t) : renderTasks();
    } else if (state.route === "infra") {
      root.innerHTML = renderInfra();
    } else {
      root.innerHTML = renderVault();
    }
  }

  function renderWizard() {
    var w = state.wizard;
    var names = ["任务类型", "工作目录", "任务设定", "内容与附件", "提交任务"];
    var h = modalHead("NEW MISSION / 5 STEPS", "新建任务");
    h += '<div class="wizard-shell"><div class="wizard-steps">';
    names.forEach(function (n, i) {
      var cls = w.step === i + 1 ? "is-active" : (w.step > i + 1 ? "is-done" : "");
      h += '<div class="wizard-step ' + cls + '"><span class="widx">' + (w.step > i + 1 ? "✓" : i + 1) + "</span><span>" + esc(n) + "</span></div>";
    });
    h += "</div><div class=\"wizard-main\"><h3>" + esc(names[w.step - 1]) + "</h3>";

    if (w.step === 1) {
      h += '<p class="wizard-desc">选择一种任务类型，后续流水线与产物对全部类型一致。</p><div class="option-grid">';
      TASK_TYPES.forEach(function (t) {
        h += '<button class="option-card' + (w.type === t.id ? " is-selected" : "") + '" data-action="wiz-type" data-type="' + esc(t.id) + '">' +
          '<div class="opt-title">' + esc(t.name) + '</div><div class="opt-desc">' + esc(t.desc) + "</div></button>";
      });
      h += "</div>";
    } else if (w.step === 2) {
      h += '<p class="wizard-desc">必须选择项目文件夹作为工作目录。第一个为主工作目录，其余只读参考；本步即建立 worktree 分支。</p>' +
        '<div class="explorer"><div class="explorer-tree"><div class="is-root">/home/zxw</div><div class="is-child">projects</div>' +
        '<div class="is-child">Documents (C:)</div><div class="is-child">Downloads (C:)</div><div class="is-child">tmp</div></div>' +
        '<div class="explorer-main"><div class="breadcrumb"><b>/home/zxw</b><span>/</span><span>projects</span></div>' +
        '<div class="fs-list">';
      FS_ROWS.forEach(function (f) {
        var picked = w.dirs.indexOf(f.name) >= 0;
        h += '<div class="fs-row' + (picked ? " is-picked" : "") + '" data-action="wiz-pick-dir" data-path="' + esc(f.name) + '">' +
          '<span class="fs-kind">' + f.kind + '</span><span class="fs-name">' + esc(f.name) + '</span><span class="fs-meta">' + esc(f.meta) + "</span></div>";
      });
      h += "</div><div class=\"picked-list\">";
      if (!w.dirs.length) h += '<span class="field-hint">尚未选择目录</span>';
      w.dirs.forEach(function (p, i) {
        h += '<span class="picked-item' + (i === 0 ? " primary" : "") + '">' + (i === 0 ? "主目录 · " : "参考 · ") + esc(p) +
          '<button data-action="wiz-remove-dir" data-path="' + esc(p) + '" aria-label="移除">×</button></span>';
      });
      h += "</div></div></div>" +
        '<div class="inline-note" style="margin-top:12px"><span>!</span><span><b>无远端仓库时</b>会显示风险提示：痕迹仅本地保存，不阻断流程。主目录非 git 仓库时自动 git init。</span></div>';
    } else if (w.step === 3) {
      h += '<p class="wizard-desc">这里只补充 opencode 的额外设定，不覆盖全局设定。</p>' +
        '<div class="field"><label for="wiz-settings">补充设定</label>' +
        '<textarea class="textarea" id="wiz-settings" placeholder="例如：测试命令、环境说明、需要遵守的约定…">' + esc(w.settings) + "</textarea>" +
        '<div class="field-hint">写入 00-task-setup.md 的补充段</div></div>' +
        '<div class="inline-note"><span>i</span><span><b>算力通道</b>是顶部全局设定，不在此处重复选择；切换仅影响之后新建的会话。</span></div>';
    } else if (w.step === 4) {
      h += '<p class="wizard-desc">输入任务内容，并以路径或 URL 登记附件。本方案不做文件上传。</p>' +
        '<div class="field"><label for="wiz-text">任务内容</label><textarea class="textarea" id="wiz-text" style="min-height:96px" placeholder="描述目标、边界与验收口径…">' + esc(w.text) + "</textarea></div>" +
        '<div class="field"><span class="field-label">附件</span><div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px">' +
        '<button class="btn btn-sm" data-action="wiz-add-attach" data-kind="文件">＋ 从文件选择器添加</button>' +
        '<button class="btn btn-sm" data-action="wiz-add-attach" data-kind="目录">＋ 添加目录</button>' +
        '<button class="btn btn-sm" data-action="wiz-add-attach" data-kind="URL">＋ 粘贴 URL</button></div>' +
        '<ul class="attach-list">';
      if (!w.attachments.length) h += '<li><span class="att-name">暂无附件</span></li>';
      w.attachments.forEach(function (a, i) {
        h += '<li><span class="att-kind">' + esc(a.kind) + '</span><span class="att-name">' + esc(a.value) +
          '</span><button class="btn btn-sm btn-ghost" data-action="wiz-remove-attach" data-index="' + i + '">移除</button></li>';
      });
      h += "</ul><div class=\"field-hint\">本地文件记 Linux 绝对路径；URL 按需下载到后端缓存并记录来源，失败转人工。</div></div>";
    } else {
      h += '<p class="wizard-desc">提交后由流水线步骤 A 的 Ornith 生成任务书，本步不生成任务书。</p>' +
        '<dl class="summary-grid"><dt>任务类型</dt><dd>' + esc((TASK_TYPES.find(function (x) { return x.id === w.type; }) || {}).name || "未选择") + "</dd>" +
        "<dt>主工作目录</dt><dd><code>" + esc(w.dirs[0] || "未选择") + "</code></dd>" +
        "<dt>参考目录</dt><dd>" + esc(w.dirs.slice(1).join("、") || "无") + "</dd>" +
        "<dt>worktree 分支</dt><dd><code>" + esc(w.dirs[0] ? "lzy/t-" + Date.now().toString(36).slice(-6) : "—") + "</code></dd>" +
        "<dt>附件</dt><dd>" + w.attachments.length + " 项</dd></dl>" +
        '<div class="inline-note" style="margin-top:16px"><span>i</span><span>提交后状态进入 <b>taskbook_review</b>，前端可通过 WebSocket 观察任务书生成与提问。</span></div>';
    }

    h += '<div id="wiz-error" class="field-error"></div>' +
      '<div class="wizard-foot"><button class="btn" data-action="wiz-back"' + (w.step === 1 ? " disabled" : "") + '>上一步</button>' +
      '<div style="display:flex;gap:8px"><button class="btn btn-ghost" data-action="modal-close">取消</button>' +
      '<button class="btn btn-primary" data-action="' + (w.step === 5 ? "wiz-submit" : "wiz-next") + '">' +
      (w.step === 5 ? "提交任务" : "下一步") + "</button></div></div></div></div>";
    openModal(h);
  }

  function wizardError(msg) {
    var el = $("#wiz-error");
    if (el) el.textContent = msg;
  }

  function wizardNext() {
    var w = state.wizard;
    if (w.step === 1 && !w.type) return wizardError("请先选择任务类型");
    if (w.step === 2 && !w.dirs.length) return wizardError("必须选择至少一个项目文件夹作为工作目录");
    if (w.step === 4 && !w.text.trim()) return wizardError("请填写任务内容");
    if (w.step === 5) {
      var payload = {
        title: w.text.trim().slice(0, 28) + (w.text.trim().length > 28 ? "…" : ""),
        type: (TASK_TYPES.find(function (x) { return x.id === w.type; }) || {}).name || w.type,
        cwd: w.dirs[0],
        ref_dirs: w.dirs.slice(1)
      };
      API.fetch("/api/tasks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }).then(function () {
        closeModal();
        state.route = "tasks";
        state.taskView = null;
        loadTasks();
        toast("任务已提交，进入 taskbook_review");
      }).catch(function (err) {
        wizardError("提交失败：" + err.message);
      });
      return;
    }
    w.step += 1;
    renderWizard();
  }

  function openQuestion() {
    var q = {
      header: "Inkling 2 Mini · 执行复核",
      question: "执行产物中的测试脚本是否纳入交付文档？",
      options: [
        { label: "纳入交付", desc: "测试脚本随 90-report.md 一起交付到 docs/tasks" },
        { label: "仅留在 git 历史", desc: "交付文档只写结论，脚本靠 commit / tag 追溯" },
        { label: "不产出测试脚本", desc: "从任务书中移除该要求并重审执行产物" }
      ]
    };
    state.qSelected = -1;
    state.qCustom = "";
    var h = modalHead("MODEL QUESTION / question.asked", q.header);
    h += '<div class="modal-body"><div class="inline-note"><span>i</span><span>' + esc(q.question) + "</span></div>" +
      '<div class="question-options">';
    q.options.forEach(function (o, i) {
      h += '<button class="question-option" data-action="q-select" data-index="' + i + '"><span class="rad"></span>' +
        '<span><span class="qo-title">' + esc(o.label) + '</span><span class="qo-desc">' + esc(o.desc) + "</span></span></button>";
    });
    h += '</div><div class="field"><label for="q-custom">自定义回答</label>' +
      '<input class="input" id="q-custom" placeholder="直接填写自己的回答"></div></div>' +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn" data-action="q-reject">拒绝并终止任务</button>' +
      '<button class="btn btn-primary" data-action="q-submit">回复模型</button></div>';
    openModal(h, "modal-sm");
  }

  function openArtifact(name) {
    var content = "# " + name + "\n\n> task_id: demo · step: review_C · model: inkling-2-mini-sq-20\n\n" +
      "## 判定\n\nverdict: PASS\ndivergence: none\nblocking: false\n\n" +
      "## 摘要\n\n执行产物与融合方案一致，测试命令已记录，未发现越界改动。\n\n" +
      "## 待办（MINOR）\n\n- 补充一条回滚前的路径核对说明。\n";
    var h = modalHead("ARTIFACT PREVIEW", name);
    h += '<div class="modal-body"><div class="inline-note"><span>i</span><span>静态预览 · 真实产物由后端读取 worktree 内 MD 文件</span></div>' +
      '<pre style="margin:16px 0 0;padding:16px;border:1px solid var(--line);border-radius:9px;background:rgba(4,8,20,0.6);font-family:var(--mono);font-size:11px;color:var(--muted);white-space:pre-wrap">' +
      esc(content) + "</pre></div>" +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">关闭</button></div>';
    openModal(h);
  }

  function openArchive() {
    var h = modalHead("ARCHIVE / MANUAL FLOW", "归档任务");
    h += '<div class="modal-body"><div class="inline-note warning-note"><span>!</span><span>归档不是自动流程。点击确认后按序执行，合并冲突由发起人自行处理。</span></div>' +
      '<ol class="archive-steps" style="margin-top:16px">' +
      '<li><span>01</span><div><b>交付</b> — 成果文档写入 docs/tasks/&lt;task_id&gt;，过程件不交付</div></li>' +
      '<li><span>02</span><div><b>删流转件</b> — 删除工作区 .lzy-agentic，痕迹保留在 commit / tag</div></li>' +
      '<li><span>03</span><div><b>合并</b> — git merge --squash 压成单个 commit 合回原分支</div></li>' +
      '<li><span>04</span><div><b>推送</b> — 有远端则推任务分支与全部 lzy/&lt;task_id&gt;/* tag</div></li>' +
      '<li><span>05</span><div><b>释放</b> — 删除本地 worktree 与任务分支</div></li></ol></div>' +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn btn-primary" data-action="archive-confirm">确认归档</button></div>';
    openModal(h, "modal-sm");
  }

  function openUpgrade(id) {
    var t = tools.find(function (x) { return x.id === id; }) || tools[0];
    var h = modalHead("CONTROLLED ACTION / UPGRADE", "升级维护 · " + t.name);
    h += '<div class="modal-body"><div class="inline-note danger-note"><span>!</span><span>只执行登记项里预定义的命令，不提供任意命令输入框。</span></div>' +
      '<div class="field" style="margin-top:16px"><span class="field-label">将执行的命令</span>' +
      '<div class="input" style="font-family:var(--mono)">' + esc(t.cmd) + "</div></div>" +
      '<div class="field"><span class="field-label">影响范围</span><div class="inline-note"><span>i</span><span>' + esc(t.path) + "</span></div></div></div>" +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn btn-primary" data-action="upgrade-confirm" data-id="' + esc(t.id) + '">二次确认并执行</button></div>';
    openModal(h, "modal-sm");
  }

  function openCleanup(id) {
    var t = tools.find(function (x) { return x.id === id; }) || tools[0];
    state.cleanSelected = [];
    var rows = [
      { path: t.path + "/cache", size: "1.8 GB" },
      { path: t.path + "/tmp-render", size: "420 MB" },
      { path: t.path + "/logs/old", size: "86 MB" }
    ];
    var h = modalHead("CONTROLLED ACTION / CLEANUP", "数据清理预览 · " + t.name);
    h += '<div class="modal-body"><div class="inline-note danger-note"><span>!</span><span>先扫描只读清单，再逐项确认。禁止个人目录递归清理；执行时备份 → 回收站 → 每批最多 10 项，失败即停。</span></div>' +
      '<div class="cleanup-list" style="margin-top:16px">';
    rows.forEach(function (r, i) {
      h += '<label class="cleanup-row"><input type="checkbox" data-action="cleanup-toggle" data-index="' + i + '">' +
        '<span class="cl-path">' + esc(r.path) + '</span><span class="cl-size">' + esc(r.size) + "</span></label>";
    });
    h += '</div><div id="clean-error" class="field-error"></div></div>' +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn btn-danger" data-action="cleanup-confirm" data-id="' + esc(t.id) + '">确认清理选中项</button></div>';
    openModal(h, "modal-sm");
  }

  function openCloseRequest() {
    var h = modalHead("TAURI SHELL / CLOSE REQUESTED", "退出前端界面");
    h += '<div class="modal-body"><div class="inline-note"><span>i</span><span>Shell 捕获 CloseRequested 后取消默认关闭，由页面做二次确认。任务状态在后端落库，界面断开不等于任务终止。</span></div></div>' +
      '<div class="modal-foot" style="justify-content:space-between;flex-wrap:wrap">' +
      '<button class="btn" data-action="close-ui">仅退出界面</button>' +
      '<button class="btn btn-danger" data-action="close-stop">退出并停止后端</button>' +
      '<button class="btn btn-primary" data-action="modal-close">取消</button></div>';
    openModal(h, "modal-sm");
  }

  function openUrlModal() {
    var h = modalHead("ATTACHMENT / URL", "粘贴 URL 登记为附件");
    h += '<div class="modal-body"><div class="field"><label for="url-input">URL</label>' +
      '<input class="input" id="url-input" placeholder="https://…"><div class="field-hint">URL 按需下载到后端缓存并记录来源，失败转人工。</div></div>' +
      '<div id="url-error" class="field-error"></div></div>' +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn btn-primary" data-action="url-confirm">登记</button></div>';
    openModal(h, "modal-sm");
  }

  document.addEventListener("click", function (e) {
    var el = e.target.closest("[data-action],[data-route],[data-network]");
    if (!el) return;
    if (el.dataset.route) {
      state.route = el.dataset.route;
      state.taskView = null;
      renderApp();
      return;
    }
    if (el.dataset.network) {
      state.network = el.dataset.network;
      document.querySelectorAll(".seg[data-network]").forEach(function (s) {
        s.classList.toggle("is-active", s.dataset.network === state.network);
      });
      toast("全局网络已切换为 " + (state.network === "lan" ? "内网 lan-llm" : "外网 wan-llm") + "，仅对新建会话生效");
      return;
    }
    var act = el.dataset.action;
    if (act === "backdrop-close") { if (e.target === el) closeModal(); return; }
    switch (act) {
      case "modal-close": closeModal(); break;
      case "refresh": toast("状态已从后端回放"); break;
      case "new-task":
        state.wizard = { step: 1, type: null, dirs: [], settings: "", text: "", attachments: [] };
        renderWizard();
        break;
      case "open-task":
        state.taskView = el.dataset.id;
        state.taskDetail = null;
        renderApp();
        API.fetch("/api/tasks/" + encodeURIComponent(el.dataset.id)).then(function (d) {
          state.taskDetail = d;
          renderApp();
        }).catch(function () {});
        break;
      case "back-tasks": state.taskView = null; state.taskDetail = null; renderApp(); break;
      case "abort-task": toast("已请求终止：当前会话 abort，任务进入 aborted，不自动重试", "error"); break;
      case "archive": openArchive(); break;
      case "archive-confirm": closeModal(); toast("归档流程已启动：交付 → 删流转件 → squash 合并 → 推送 → 释放"); break;
      case "ask-question": openQuestion(); break;
      case "view-artifact": openArtifact(el.dataset.name); break;
      case "q-select":
        state.qSelected = Number(el.dataset.index);
        document.querySelectorAll(".question-option").forEach(function (o, i) { o.classList.toggle("is-selected", i === state.qSelected); });
        break;
      case "q-submit":
        closeModal();
        toast("回答已通过 WS 回传，opencode 继续 (question/reply)");
        break;
      case "q-reject": closeModal(); toast("已拒绝提问，按规则终止任务", "error"); break;
      case "wiz-type": state.wizard.type = el.dataset.type; renderWizard(); break;
      case "wiz-pick-dir":
        var p = el.dataset.path, ix = state.wizard.dirs.indexOf(p);
        if (ix >= 0) state.wizard.dirs.splice(ix, 1); else state.wizard.dirs.push(p);
        renderWizard();
        break;
      case "wiz-remove-dir":
        state.wizard.dirs = state.wizard.dirs.filter(function (x) { return x !== el.dataset.path; });
        renderWizard();
        break;
      case "wiz-next": wizardNext(); break;
      case "wiz-back": state.wizard.step = Math.max(1, state.wizard.step - 1); renderWizard(); break;
      case "wiz-submit": wizardNext(); break;
      case "wiz-add-attach":
        if (el.dataset.kind === "URL") openUrlModal();
        else {
          state.wizard.attachments.push({ kind: el.dataset.kind, value: el.dataset.kind === "目录" ? "/home/zxw/projects/lzy-agentic/docs" : "/home/zxw/notes.md" });
          renderWizard();
        }
        break;
      case "wiz-remove-attach":
        state.wizard.attachments.splice(Number(el.dataset.index), 1);
        renderWizard();
        break;
      case "url-confirm":
        var url = state.urlDraft.trim();
        if (!url) { var ue = $("#url-error"); if (ue) ue.textContent = "请输入 URL"; return; }
        state.wizard.attachments.push({ kind: "URL", value: url });
        state.urlDraft = "";
        renderWizard();
        break;
      case "cat-select": state.category = el.dataset.cat; renderApp(); break;
      case "batch-check": toast("批量检测完成：6 项已安装 / 1 未检测到 / 1 检测失败"); break;
      case "add-tool": toast("登记表单属于后续实现，本原型展示入口位置", "warn"); break;
      case "check-tool":
        var ct = tools.find(function (x) { return x.id === el.dataset.id; });
        if (ct) { ct.state = "installed"; ct.ver = ct.ver === "—" ? "已检测到" : ct.ver; renderApp(); toast(ct.name + "：检测完成"); }
        break;
      case "upgrade-tool": openUpgrade(el.dataset.id); break;
      case "upgrade-confirm": closeModal(); toast("升级命令已提交受控执行，结果写入 infra_action", "warn"); break;
      case "cleanup-tool": openCleanup(el.dataset.id); break;
      case "cleanup-confirm":
        if (!state.cleanSelected.length) { var ce = $("#clean-error"); if (ce) ce.textContent = "请至少勾选一项"; return; }
        closeModal();
        toast("已按批次执行清理：先备份，再移入回收站，每批最多 10 项", "warn");
        break;
      case "close-request": openCloseRequest(); break;
      case "close-ui": closeModal(); toast("仅退出界面：后端与任务继续运行"); break;
      case "close-stop": closeModal(); toast("已通过 WebSocket 请求后端优雅停止", "warn"); break;
      case "vault-soon": toast("保险柜功能待后续细化"); break;
      default: break;
    }
  });

  document.addEventListener("change", function (e) {
    if (e.target.dataset.action === "cleanup-toggle") {
      var idx = Number(e.target.dataset.index);
      if (e.target.checked) {
        if (state.cleanSelected.indexOf(idx) < 0) state.cleanSelected.push(idx);
      } else {
        state.cleanSelected = state.cleanSelected.filter(function (i) { return i !== idx; });
      }
    }
  });

  document.addEventListener("input", function (e) {
    if (e.target.id === "wiz-settings") state.wizard.settings = e.target.value;
    if (e.target.id === "wiz-text") state.wizard.text = e.target.value;
    if (e.target.id === "q-custom") state.qCustom = e.target.value;
    if (e.target.id === "url-input") state.urlDraft = e.target.value;
    if (e.target.id === "infra-search") {
      state.search = e.target.value;
      renderApp();
      var box = $("#infra-search");
      if (box) { box.focus(); box.setSelectionRange(box.value.length, box.value.length); }
    }
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") closeModal();
  });

  // ── 太空场景：太阳系超远视角（静态贴图 + 轻量动态层）──────────
  // 天体全部为离线烘焙小贴图（scripts/gen_space_assets.py 生成到 web/assets/），
  // 运行时不做逐像素绘制；canvas 只画星点闪烁/星尘/流星；视差与月球公转
  // （含月相切换、地球遮挡）用 transform 与贴图切换实现。
  var EARTH_X = 52, EARTH_Y = 60, EARTH_R = 2.75;  // % 视口 / vmin：地球锚点与盘半径
  var MOON_A = 4.2, MOON_B = 1.6, MOON_TILT = 0.2;  // vmin：月球轨道半轴与倾角
  var MOON_SPEED = 0.0000105;                         // 公转周期约 600s

  function initSpaceScene() {
    var canvas = document.getElementById("star-canvas");
    if (!canvas) return;
    var ctx = canvas.getContext("2d", { alpha: true });
    if (!ctx) return;
    var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var w = 0, h = 0;
    var px = 0, py = 0, tpx = 0, tpy = 0;
    var near = [], dust = [], comets = [];
    var t0 = 0, last = 0, raf = 0, nextComet = 3000;
    var FRAME = 1000 / 30;
    var sprites = [];
    var layers = [].slice.call(document.querySelectorAll(".starfield .space-layer"));
    var moonEl = document.querySelector(".p-moon");

    function loadSprites() {
      ["assets/star-cool.png", "assets/star-warm.png"].forEach(function (src, i) {
        var im = new Image();
        im.onload = function () { sprites[i] = im; };
        im.src = src;
      });
    }

    function build() {
      near = []; dust = [];
      var area = Math.max(0.4, (w * h) / (1440 * 860));
      var i, nn = Math.round(26 * area);
      for (i = 0; i < nn; i++) {
        near.push({
          x: Math.random(), y: Math.random(),
          s: 0.5 + Math.random() * 1.2,
          a: 0.35 + Math.random() * 0.5,
          tw: Math.random() * 6.283, tws: 0.4 + Math.random() * 1.2,
          sp: Math.random() < 0.12 ? 1 : 0
        });
      }
      var nd = Math.round(54 * area);
      for (i = 0; i < nd; i++) {
        dust.push({
          x: Math.random(), y: Math.random(), r: 0.4 + Math.random() * 1.1,
          vy: 0.004 + Math.random() * 0.012, a: 0.04 + Math.random() * 0.10,
          ph: Math.random() * 6.283
        });
      }
      comets = [];
    }

    function applyParallax() {
      for (var i = 0; i < layers.length; i++) {
        var d = parseFloat(layers[i].dataset.depth || "0");
        layers[i].style.transform =
          "translate3d(" + (px * 20 * d).toFixed(2) + "px," + (py * 20 * d).toFixed(2) + "px,0)";
      }
    }

    // 月球：绕地球公转；月相按轨道角切换（画外太阳在左：p0 新月 → p4 满）；
    // 转到地球背面时按深度隐藏/置底，实现遮挡
    var moonSrc = -1;
    function placeMoon(t) {
      if (!moonEl) return;
      var vmin = Math.min(w, h) / 100;
      var a = t * MOON_SPEED;
      var ct = Math.cos(MOON_TILT), st = Math.sin(MOON_TILT);
      var ox = MOON_A * Math.cos(a), oy = MOON_B * Math.sin(a);
      var xr = (ox * ct - oy * st) * vmin;
      var yr = (ox * st + oy * ct) * vmin;
      var cx = EARTH_X / 100 * w + xr, cy = EARTH_Y / 100 * h + yr;
      var behind = Math.sin(a) < 0;
      moonEl.style.visibility =
        (behind && Math.hypot(xr, yr) < EARTH_R * vmin * 0.95) ? "hidden" : "visible";
      moonEl.style.zIndex = behind ? "0" : "2";
      var depth = (Math.sin(a) + 1) / 2;
      moonEl.style.transform =
        "translate(" + cx.toFixed(1) + "px," + cy.toFixed(1) + "px) scale(" + (0.85 + 0.3 * depth).toFixed(3) + ")";
      var k = Math.round(Math.abs((a % 6.283185) - Math.PI) / Math.PI * 16) % 32;
      if (k !== moonSrc) {
        moonSrc = k;
        moonEl.src = "assets/moon-p" + String(k).padStart(2, "0") + ".webp";
      }
    }

    function drawStars(t, dt) {
      var ox = -px * 12, oy = -py * 12;
      for (var i = 0; i < near.length; i++) {
        var s = near[i];
        s.y += dt * 0.004;
        if (s.y > 1) s.y -= 1;
        var x = (s.x * w + ox + w) % w, y = s.y * h + oy;
        var tw = 0.55 + 0.45 * Math.sin(t * 0.0012 * s.tws + s.tw);
        var size = s.s * 2.6;
        var im = sprites[s.sp];
        if (!im) continue;
        ctx.globalAlpha = s.a * tw;
        ctx.drawImage(im, x - size, y - size, size * 2, size * 2);
      }
      ctx.globalAlpha = 1;
    }

    function drawDust(t, dt) {
      ctx.globalCompositeOperation = "screen";
      for (var i = 0; i < dust.length; i++) {
        var p = dust[i];
        p.y -= p.vy * dt;
        if (p.y < -0.02) { p.y = 1.02; p.x = Math.random(); }
        var x = p.x * w - px * 18, y = p.y * h - py * 18;
        var a = p.a * (0.5 + 0.5 * Math.sin(t * 0.001 + p.ph));
        ctx.fillStyle = "rgba(180,208,250," + a + ")";
        ctx.fillRect(x, y, p.r, p.r);
      }
      ctx.globalCompositeOperation = "source-over";
    }

    function spawnComet() {
      var fromLeft = Math.random() > 0.5;
      var fire = Math.random() < 0.12;
      comets.push({
        x: fromLeft ? -0.1 : 1.1, y: Math.random() * 0.4,
        vx: (fromLeft ? 1 : -1) * (0.4 + Math.random() * 0.3),
        vy: 0.1 + Math.random() * 0.12,
        life: 0, max: 2.2 + Math.random() * 1.2, len: 0.13 + Math.random() * 0.08,
        fire: fire
      });
    }

    function drawComets(dt) {
      if (!comets.length) return;
      ctx.globalCompositeOperation = "lighter";
      for (var i = comets.length - 1; i >= 0; i--) {
        var c = comets[i];
        c.life += dt; c.x += c.vx * dt; c.y += c.vy * dt;
        var fade = Math.sin(Math.min(1, c.life / c.max) * Math.PI);
        var hx = c.x * w, hy = c.y * h;
        var tx = (c.x - c.vx * c.len) * w, ty = (c.y - c.vy * c.len) * h;
        var lg = ctx.createLinearGradient(hx, hy, tx, ty);
        if (c.fire) {
          lg.addColorStop(0, "rgba(255,196,120," + (0.75 * fade) + ")");
          lg.addColorStop(1, "rgba(255,110,50,0)");
        } else {
          lg.addColorStop(0, "rgba(220,238,255," + (0.6 * fade) + ")");
          lg.addColorStop(1, "rgba(130,186,255,0)");
        }
        ctx.strokeStyle = lg; ctx.lineWidth = c.fire ? 2.1 : 1.5; ctx.lineCap = "round";
        ctx.beginPath(); ctx.moveTo(hx, hy); ctx.lineTo(tx, ty); ctx.stroke();
        ctx.fillStyle = c.fire ? "rgba(255,236,200," + (0.9 * fade) + ")" : "rgba(235,246,255," + (0.85 * fade) + ")";
        ctx.beginPath(); ctx.arc(hx, hy, c.fire ? 1.8 : 1.4, 0, 6.283); ctx.fill();
        if (c.life > c.max || c.x < -0.4 || c.x > 1.4) comets.splice(i, 1);
      }
      ctx.globalCompositeOperation = "source-over";
    }

    function resize() {
      var scale = Math.min(window.devicePixelRatio || 1, 1.5);
      w = window.innerWidth; h = window.innerHeight;
      canvas.width = Math.round(w * scale);
      canvas.height = Math.round(h * scale);
      canvas.style.width = w + "px";
      canvas.style.height = h + "px";
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      build();
    }

    function draw(now) {
      raf = requestAnimationFrame(draw);
      if (!last) { last = now; return; }
      var delta = now - last;
      if (delta < FRAME) return;
      last = now;
      var dt = Math.min(delta / 1000, 0.06);
      t0 += dt * 1000;
      // 无鼠标时的自主慢漂移，让场景保持活体感
      var ix = 0.22 * Math.sin(t0 * 0.00006), iy = 0.16 * Math.cos(t0 * 0.000047);
      px += ((tpx + ix) - px) * 0.045; py += ((tpy + iy) - py) * 0.045;
      applyParallax();
      placeMoon(t0);
      ctx.clearRect(0, 0, w, h);
      drawStars(t0, dt);
      drawDust(t0, dt);
      if (t0 > nextComet) { spawnComet(); nextComet = t0 + 6000 + Math.random() * 8000; }
      drawComets(dt);
    }

    var resizeTimer = 0;
    window.addEventListener("resize", function () {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(resize, 150);
    });

    loadSprites();
    resize();
    if (reduced) {
      // 减少动效偏好：只画一帧静态星点，不启动循环
      applyParallax();
      placeMoon(40000);
      drawStars(0, 0);
      return;
    }
    window.addEventListener("mousemove", function (e) {
      tpx = (e.clientX / window.innerWidth - 0.5) * 2;
      tpy = (e.clientY / window.innerHeight - 0.5) * 2;
    });
    document.addEventListener("visibilitychange", function () {
      if (document.hidden) { cancelAnimationFrame(raf); raf = 0; }
      else if (!raf) { last = 0; raf = requestAnimationFrame(draw); }
    });
    raf = requestAnimationFrame(draw);
  }
  if (new URLSearchParams(location.search).get("nobg") !== "1") initSpaceScene();
  renderApp();          // 先渲染骨架
  loadTasks();          // 拉真实任务（失败则保留空列表）
  API.connect();        // 建立 WS，事件驱动刷新
})();
