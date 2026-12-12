(function () {
  "use strict";

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var esc = function (v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  };

  var STAGES = ["任务书", "双方案", "方案融合", "方案复核", "执行 A", "审核 B", "复核 C", "终审 D", "完成"];
  // 任务类型：机器用 id，人用 label（conventions §1.5）
  var TASK_TYPES = [
    { id: "requirement", label: "需求分析", desc: "澄清目标、边界与验收口径" },
    { id: "research", label: "方案调研", desc: "比较路径，输出选型建议" },
    { id: "ops", label: "系统运维", desc: "变更、检查与回滚预案" },
    { id: "coding", label: "代码编写", desc: "在 worktree 内实现与提交" },
    { id: "test", label: "项目测试", desc: "用例、执行与缺陷记录" },
    { id: "review", label: "资料审核", desc: "材料核对与结论归档" },
    { id: "evolve", label: "自我进化", desc: "改造并发布平台四个模块页面" }
  ];
  var MODULES = [
    { id: "archive", label: "档案库" },
    { id: "toolbox", label: "工具箱" },
    { id: "automation", label: "自动化" },
    { id: "vault", label: "保险柜" }
  ];
  var typeLabel = function (id) {
    var t = TASK_TYPES.find(function (x) { return x.id === id; });
    return t ? t.label : id;
  };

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
          if (state.taskView && ev.task_id === state.taskView) refreshDetail();
        } else if (ev.type === "task_updated") {
          loadTasks();
          if (state.taskView && ev.task_id === state.taskView) refreshDetail();
        } else if (ev.type === "question") {
          // 模型提问（§7.2）：弹真实列表框
          openQuestion(ev);
        } else if (ev.type === "control_ack") {
          if (!ev.ok && ev.error) toast(ev.error, "error");
          if (ev.ok && ev.action === "confirm_taskbook") refreshDetail();
        }
      };
      API.ws = ws;
    }
  };

  // 任务列表：直接用后端返回的 task 结构（字段名前后端一致，无映射层）
  var tasks = [];

  // 发 WS 控制命令（§8）；未连上时降级提示。ack 由 WS onmessage 统一处理。
  function sendControl(action, taskId, payload, okMsg) {
    if (!API.ws || API.ws.readyState !== 1) {
      toast("WebSocket 未连接，无法执行：" + action, "error");
      return false;
    }
    API.ws.send(JSON.stringify({ type: "control", action: action, task_id: taskId || "", payload: payload || {} }));
    if (okMsg) toast(okMsg);
    return true;
  }

  function loadTasks() {
    return API.fetch("/api/tasks").then(function (d) {
      tasks = d.tasks || [];
      renderApp();
    }).catch(function () { /* 离线时保留空列表 */ });
  }

  // 文件选择器：真实调用 /api/fs/browse（§3.1）。fs 保存当前目录与条目，供向导渲染。
  var fs = { path: "", parent: null, entries: [], loading: false, error: "" };
  var FS_WHITELIST = ["/home/zxw", "/mnt/c/Users/zxw/Documents", "/mnt/c/Users/zxw/Downloads", "/tmp"];

  function browse(path) {
    fs.loading = true; fs.error = "";
    renderWizard();
    var q = path ? ("?path=" + encodeURIComponent(path)) : "";
    return API.fetch("/api/fs/browse" + q).then(function (d) {
      fs.loading = false;
      fs.path = d.path || path || "";
      fs.entries = d.entries || [];
      // 计算父目录（根目录时父级为空）
      var p = fs.path.replace(/\/+$/, "");
      var ix = p.lastIndexOf("/");
      fs.parent = ix > 0 ? p.slice(0, ix) : (p ? "/" : null);
      renderWizard();
    }).catch(function (err) {
      fs.loading = false;
      fs.error = "读取目录失败：" + err.message;
      renderWizard();
    });
  }

  // ── 通用只读文件选择器（任务附件用 attachment / 工具登记用 tool）──
  // 只有"列目录 + 选文件/目录"能力：无创建/复制/写入、无右键菜单、无导航快捷键。
  var picker = null;

  function openFsPicker(scope, multi, onPicked) {
    picker = {
      scope: scope || "attachment", multi: !!multi, onPicked: onPicked,
      path: "", parent: null, roots: [], entries: [],
      loading: false, error: "", selected: []
    };
    renderFsPicker();
    browsePicker(null);
  }

  function browsePicker(path) {
    if (!picker) return;
    picker.loading = true; picker.error = "";
    renderFsPicker();
    var q = "?scope=" + encodeURIComponent(picker.scope) + (path ? "&path=" + encodeURIComponent(path) : "");
    return API.fetch("/api/fs/browse" + q).then(function (d) {
      if (!picker) return;
      picker.loading = false;
      picker.path = d.path || path || "";
      picker.roots = d.roots || [];
      picker.entries = d.entries || [];
      var p = picker.path.replace(/\/+$/, "");
      var ix = p.lastIndexOf("/");
      picker.parent = ix > 0 ? p.slice(0, ix) : (p ? "/" : null);
      renderFsPicker();
    }).catch(function (err) {
      if (!picker) return;
      picker.loading = false;
      picker.error = "读取目录失败：" + err.message;
      renderFsPicker();
    });
  }

  function renderFsPicker() {
    if (!picker) return;
    var h = modalHead("FILE PICKER / " + picker.scope.toUpperCase(),
      picker.multi ? "选择附件（可多选）" : "选择路径（单选）");
    h += '<div class="modal-body"><div class="picker-nav">';
    (picker.roots || []).forEach(function (r) {
      h += '<button class="btn btn-sm" data-action="picker-goto" data-path="' + esc(r) + '">' + esc(r) + "</button>";
    });
    h += "</div>";
    h += '<div class="picker-path"><button class="btn btn-sm" data-action="picker-up"' + (picker.parent ? "" : " disabled") + ">↑ 上级</button>" +
      '<code>' + esc(picker.path || "…") + "</code>" +
      '<button class="btn btn-sm" data-action="picker-pick-current"' + (picker.selected.indexOf(picker.path) >= 0 ? " disabled" : "") + '>选当前目录</button></div>';
    h += '<div class="fs-list picker-list">';
    if (picker.loading) {
      h += '<div class="fs-row"><span class="fs-meta"><span class="spin"></span> 加载中…</span></div>';
    } else if (picker.error) {
      h += '<div class="fs-row"><span class="fs-meta" style="color:#e07a5f">' + esc(picker.error) + "</span></div>";
    } else if (!picker.entries.length) {
      h += '<div class="fs-row"><span class="fs-meta">空目录</span></div>';
    } else {
      picker.entries.forEach(function (f) {
        var picked = picker.selected.indexOf(f.path) >= 0;
        var isDir = f.kind === "dir";
        h += '<div class="fs-row' + (picked ? " is-picked" : "") + '" data-action="' + (isDir ? "picker-goto" : "picker-select") + '" data-path="' + esc(f.path) + '">' +
          '<span class="fs-kind">' + (isDir ? "D" : "F") + '</span><span class="fs-name">' + esc(f.name) + "</span>" +
          '<span class="fs-meta">' + esc(f.meta || "") + "</span>" +
          (picked ? '<span class="fs-check">已选 ✓</span>' : "") + "</div>";
      });
    }
    h += "</div>";
    h += '<div class="picked-list">' + (picker.selected.length
      ? picker.selected.map(function (p, i) {
          return '<span class="picked-item' + (i === 0 && !picker.multi ? " primary" : "") + '">' + esc(p) +
            '<button data-action="picker-remove" data-path="' + esc(p) + '" aria-label="移除">×</button></span>';
        }).join("")
      : '<span class="field-hint">尚未选择（点文件选中，点目录进入）</span>') + "</div></div>";
    h += '<div class="modal-foot"><button class="btn" data-action="picker-cancel">取消</button>' +
      '<button class="btn btn-primary" data-action="picker-confirm"' + (picker.selected.length ? "" : " disabled") + ">确定</button></div>";
    openModal(h);
  }

  function pickerToggle(path) {
    if (!picker) return;
    var ix = picker.selected.indexOf(path);
    if (ix >= 0) picker.selected.splice(ix, 1);
    else if (picker.multi) picker.selected.push(path);
    else picker.selected = [path];
    renderFsPicker();
  }

  var CATEGORIES = ["全部", "开发环境", "网络", "工具软件", "调试和日志", "自动测试", "浏览器", "办公套件", "图像处理", "三维建模", "游戏引擎", "音视频"];

  var tools = [];
  var logs = [];

  // 基础设施工具与操作日志从后端加载（§10）；ver/state 由检测接口回填
  function loadInfra() {
    API.fetch("/api/infra/tools").then(function (d) {
      tools = (d.tools || []).map(function (x) {
        return {
          id: x.id, name: x.name, cat: x.category, path: x.path,
          ver: x.version || "—", state: x.state || "missing", cmd: x.check_cmd || "—",
          ver_cmd: x.version_cmd || "", check_cmd: x.check_cmd || "",
          notes: x.notes || "", path_kind: x.path_kind || "file"
        };
      });
      return API.fetch("/api/infra/actions");
    }).then(function (d) {
      logs = (d.actions || []).map(function (a) {
        return {
          ts: a.ts, tool: a.tool_id || "—", kind: a.action,
          status: a.status, detail: a.message || ""
        };
      });
      renderApp();
    }).catch(function () { /* 离线时保留空列表 */ });
  }

  var state = {
    route: "tasks",
    taskView: null,
    taskDetail: null,
    network: "lan",
    category: "全部",
    search: "",
    stateFilter: "all",
    sort: "name",
    wizard: { step: 1, type: null, module: null, dirs: [], settings: "", text: "", attachments: [] },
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

  function pad2(n) { return String(n).padStart(2, "0"); }

  function badge(status) {    var b = STATUS_UI[status] || ["badge-draft", status || "—"];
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
      '<h1 class="page-title">控制台</h1>' +
      '<p class="page-sub">单任务串行流水线 · 状态由 WebSocket 实时同步 · git 痕迹为事实来源</p></div>' +
      '<div class="head-actions"><button class="btn" data-action="refresh">刷新状态</button>' +
      '<button class="btn btn-primary" data-action="new-task">＋ 新建任务</button></div></div>';

    // 统计卡片：从真实任务数据计算（§2 任务列表概览）
    var RUNNING = ["plan_dual", "plan_merge", "plan_confirm", "execution_A",
                   "review_B", "revise_B", "review_C", "final_review_D"];
    var WAITING = ["taskbook_review"];
    var running = tasks.filter(function (t) { return RUNNING.indexOf(t.status) >= 0; });
    var waiting = tasks.filter(function (t) { return WAITING.indexOf(t.status) >= 0; });
    var today = new Date().toISOString().slice(0, 10);
    var doneToday = tasks.filter(function (t) {
      return t.status === "done" && (t.updated_at || "").slice(0, 10) === today;
    });
    var doneAll = tasks.filter(function (t) { return t.status === "done"; });
    var runningFoot = running.length
      ? ((STATUS_UI[running[0].status] || [])[1] || running[0].status)
      : "空闲";
    h += '<div class="stat-grid">' +
      '<div class="panel stat-card"><div class="stat-label">运行中</div><div class="stat-value">' + pad2(running.length) + '</div><div class="stat-foot">' + esc(runningFoot) + '</div></div>' +
      '<div class="panel stat-card c-amber"><div class="stat-label">等待人工</div><div class="stat-value">' + pad2(waiting.length) + '</div><div class="stat-foot">任务书确认 / 模型提问</div></div>' +
      '<div class="panel stat-card c-green"><div class="stat-label">今日完成</div><div class="stat-value">' + pad2(doneToday.length) + '</div><div class="stat-foot">终审通过，待归档</div></div>' +
      '<div class="panel stat-card c-violet"><div class="stat-label">已完成</div><div class="stat-value">' + pad2(doneAll.length) + '</div><div class="stat-foot">共 ' + tasks.length + ' 个任务</div></div></div>';

    h += '<div class="panel"><div class="panel-head"><h3>任务列表</h3><span class="panel-note">TOTAL ' + tasks.length + " · 点击行进入详情</span></div>" +
      '<table class="task-table"><thead><tr><th>任务</th><th>类型</th><th>流水线</th><th>状态</th><th>创建时间</th><th>更新时间</th><th></th></tr></thead><tbody>';
    tasks.forEach(function (t) {
      h += '<tr><td><div><div class="task-title">' + esc(t.title) + '</div><div class="task-id">' + esc(t.id) + " · " + esc(t.branch || ("lzy/" + t.id)) + "</div></div></td>" +
        "<td><span class=\"task-type\">" + esc(typeLabel(t.type)) + "</span></td>" +
        "<td>" + stageStrip(STATUS_STAGE[t.status] || 0, t.status) + "</td>" +
        "<td>" + badge(t.status) + "</td>" +
        '<td class="task-time">' + esc((t.created_at || "").slice(5, 16).replace("T", " ") || "—") + "</td>" +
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
      '<div class="detail-meta"><span>' + badge(t.status) + "</span><span>类型 " + esc(typeLabel(t.type)) + "</span>" +
      "<span>cwd <code>" + esc(t.cwd) + "</code></span><span>branch <code>" + esc(t.branch || "—") + "</code></span>" +
      "<span>基于 <code>" + esc(t.base_branch || "—") + "</code></span></div></div>" +
      '<div class="head-actions">' +
      '<button class="btn btn-primary btn-sm" data-action="gen-taskbook"' + (t.status !== "draft" ? " disabled" : "") + '>生成任务书</button>' +
      '<button class="btn btn-primary btn-sm" data-action="confirm-taskbook"' + (t.status !== "taskbook_review" ? " disabled" : "") + '>确认任务书</button>' +
      '<button class="btn btn-danger btn-sm" data-action="abort-task"' + (t.status === "done" || t.status === "aborted" ? " disabled" : "") + '>终止任务</button>' +
      '<button class="btn btn-sm" data-action="delete-task"' + (["draft","aborted","done"].indexOf(t.status) < 0 ? " disabled" : "") + '>删除任务</button>' +
      '<button class="btn btn-primary btn-sm" data-action="archive"' + (t.status !== "done" ? " disabled" : "") + '>归档任务</button>' +
      "</div></div></div>";

    var stageIdx = STATUS_STAGE[t.status] || 0;
    h += '<div class="panel pipeline"><div style="width:100%"><div class="panel-head" style="border:0;padding:0 0 14px"><h3>任务进展</h3>' +
      '<span class="panel-note">' + esc(STAGES[Math.min(stageIdx, STAGES.length - 1)]) + " · " + esc(t.status) + "</span></div>";
    h += '<div class="stage-track">';
    STAGES.forEach(function (name, i) {
      var done = i < stageIdx || (t.status === "done" && i === stageIdx);
      var cls = done ? "is-done" : (i === stageIdx && t.status !== "done" && t.status !== "aborted" ? "is-active" : "");
      h += '<div class="stage ' + cls + '"><div class="stage-dot">' + (done ? "✓" : i + 1) + '</div><div class="stage-name">' + esc(name) + "</div></div>";
    });
    h += "</div></div></div>";

    h += '<div class="detail-grid"><div class="panel"><div class="panel-head"><h3>实时时间线</h3>' +
      '</div><ul class="timeline">';
    (t.events || []).slice().reverse().forEach(function (e) {
      h += '<li class="level-' + (e.level || "info") + '"><div class="tl-top"><span class="tl-time">' + esc((e.ts || "").slice(11, 19) || e.ts) +
        '</span><span class="tl-model">' + esc(e.model || "") + "</span></div><div class=\"tl-msg\">" + esc(e.message) + "</div></li>";
    });
    h += "</ul></div>";

    h += '<div><div class="panel"><div class="panel-head"><h3>MD 产物</h3><span class="panel-note">git 留痕</span></div>' +
      '<ul class="artifact-list">';
    (t.artifacts || []).forEach(function (a) {
      var aname = (a.path || "").split("/").pop();
      h += '<li><span class="artifact-icon">MD</span><span class="artifact-name">' + esc(aname) +
        '</span><span class="artifact-kind">' + esc(a.kind || "MD") + '</span><button class="btn btn-sm" data-action="view-artifact" data-name="' + esc(aname) + '">预览</button></li>';
    });
    h += "</ul></div>" +
      '<div class="panel verdict-card"><div class="verdict-line"><span class="eyebrow" style="margin:0">当前判定</span><span class="verdict-value">' +
      esc(lastVerdict(t)) + '</span></div><div class="verdict-reason">' +
      "判定协议：PASS / MINOR / MAJOR / REJECT。MAJOR、REJECT 或 blocking: true 立即终止任务，不做模型间仲裁。</div></div>";

    // 步骤记录（§11）：每步的模型、判定、commit sha
    var steps = (t.steps || []).filter(function (s) { return s.name; });
    if (steps.length) {
      h += '<div class="panel" style="margin-top:14px"><div class="panel-head"><h3>步骤记录</h3>' +
        '<span class="panel-note">' + steps.length + " 步 · git 锚定</span></div>" +
        '<table class="task-table"><thead><tr><th>步骤</th><th>模型</th><th>判定</th><th>commit</th></tr></thead><tbody>';
      steps.forEach(function (s) {
        h += "<tr><td>" + esc(s.name) + "</td><td>" + esc(s.model || "—") + "</td><td>" +
          esc(s.verdict || "—") + '</td><td class="task-id">' + esc((s.commit_sha || "").slice(0, 8) || "—") + "</td></tr>";
      });
      h += "</tbody></table></div>";
    }
    h += "</div></div>";   // 关右列 + detail-grid
    return h;
  }

  function renderInfra() {
    var list = tools.filter(function (t) {
      var okCat = state.category === "全部" || t.cat === state.category;
      var q = state.search.trim().toLowerCase();
      var okQ = !q || (t.name + t.path + t.id).toLowerCase().indexOf(q) >= 0;
      var okState = state.stateFilter === "all" || t.state === state.stateFilter;
      return okCat && okQ && okState;
    });
    var SORTS = { name: "按名称", cat: "按分类", state: "按状态" };
    list.sort(function (a, b) {
      if (state.sort === "cat") return (a.cat || "").localeCompare(b.cat || "");
      if (state.sort === "state") return (a.state || "").localeCompare(b.state || "");
      return (a.name || "").localeCompare(b.name || "");
    });
    var h = '<div class="page-head"><div><span class="eyebrow">TOOLBOX</span>' +
      '<h1 class="page-title">工具箱</h1>' +
      '<p class="page-sub">登记路径与参数 · 受控检测与维护 · 所有动作可审计</p></div>' +
      '<div class="head-actions"><input class="input" id="infra-search" style="width:200px" placeholder="搜索工具或路径" value="' + esc(state.search) + '">' +
      '<select class="input" id="infra-state" style="width:120px">' +
      [["all","全部状态"],["installed","已安装"],["missing","未检测到"],["failed","检测失败"]].map(function (o) {
        return '<option value="' + o[0] + '"' + (state.stateFilter === o[0] ? " selected" : "") + '>' + o[1] + "</option>";
      }).join("") + "</select>" +
      '<select class="input" id="infra-sort" style="width:110px">' +
      Object.keys(SORTS).map(function (k) {
        return '<option value="' + k + '"' + (state.sort === k ? " selected" : "") + '>' + SORTS[k] + "</option>";
      }).join("") + "</select>" +
      '<button class="btn" data-action="infra-export">导出</button>' +
      '<button class="btn" data-action="infra-import">导入</button>' +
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
        '<div class="tool-actions"><button class="btn btn-sm" data-action="edit-tool" data-id="' + esc(t.id) + '">编辑</button>' +
        '<button class="btn btn-sm" data-action="check-tool" data-id="' + esc(t.id) + '">检测</button>' +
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

  function renderRules() {
    return '<div class="page-head"><div><span class="eyebrow">AUTOMATION / PLANNED</span>' +
      '<h1 class="page-title">自动化</h1><p class="page-sub">条件触发规则 → 自动生成不启动的任务，人工批准后执行</p></div></div>' +
      '<div class="panel vault-wrap"><div class="vault-copy" style="padding:26px">' +
      '<span class="eyebrow">ROADMAP</span><h2>规则引擎（规划中）</h2>' +
      '<p>规则本质是条件触发；定时/周期只是条件之一。当前阶段先实现单次/固定次/无限次定时器，' +
      '后续逐步加入其它条件。触发结果是生成一个处于 draft 状态的任务进入控制台，不自动启动。</p>' +
      '<ul><li>规则增删改由用户自行录入</li><li>独立单例调度进程，避免重复生成任务</li>' +
      '<li>任务内容走现有创建任务路径，经人工检视后批准执行</li></ul>' +
      '<button class="btn" disabled>新增规则（规划中）</button></div></div>';
  }

  // ── 档案库（§5）：骨架 + 产物容器 ────────────────────────────
  // 代码只提供：导入入口、构建入口、产物容器、版本选择。
  // 星图/树等一切内容来自产物（AI 任务产出的 HTML），不在此硬编码。
  var arch = { sources: [], versions: [], loading: false, err: "" };

  function loadArchive() {
    arch.loading = true;
    try { renderApp(); } catch (e) { console.error("renderApp failed in loadArchive:", e && e.message); }
    return Promise.all([
      API.fetch("/api/archive/sources"),
      API.fetch("/api/artifacts/archive").catch(function (e) {
        console.error("artifacts list failed:", e && e.message);
        return { versions: [] };
      })
    ]).then(function (res) {
      arch.sources = (res[0] && res[0].sources) || [];
      arch.versions = (res[1] && res[1].versions) || [];
      arch.loading = false;
      arch.err = "";
      renderApp();
    }).catch(function (e) {
      arch.loading = false;
      arch.err = "读取档案库失败：" + e.message;
      renderApp();
    });
  }

  function publishedArtifact() {
    for (var i = 0; i < arch.versions.length; i++) {
      if (arch.versions[i].status === "published") return arch.versions[i];
    }
    return null;
  }

  function renderArchive() {
    var pub = publishedArtifact();
    var h = '<div class="page-head"><div><span class="eyebrow">ARCHIVE / MODULE</span>' +
      '<h1 class="page-title">档案库</h1><p class="page-sub">' +
      (pub ? "内容由产物提供 · 版本 v" + pub.version : "导入仓库后，用任务生成你的档案地图") +
      '</p></div><div class="head-actions">' +
      '<button class="btn btn-sm" data-action="arch-refresh">刷新状态</button>' +
      '<button class="btn btn-sm" data-action="arch-import">导入目录</button>' +
      '<button class="btn btn-primary btn-sm" data-action="arch-build"' +
      (arch.sources.length ? "" : " disabled") + '>构建档案地图</button></div></div>';

    if (arch.err) {
      h += '<div class="panel"><div class="inline-note"><span>!</span><span>' + esc(arch.err) + "</span></div></div>";
      return h;
    }
    if (arch.loading) {
      h += '<div class="panel"><div class="fs-row"><span class="fs-meta"><span class="spin"></span> 正在读取…</span></div></div>';
      return h;
    }
    if (!arch.sources.length) {
      h += '<div class="panel vault-wrap"><div class="vault-copy" style="padding:26px">' +
        '<span class="eyebrow">EMPTY</span><h2>还没有导入任何仓库</h2>' +
        '<p>导入本机的仓库目录后，点「构建档案地图」，由 AI 任务读取这些仓库并产出你要的视图。' +
        '档案库只读——不拉取、不提交、不推送、不查看 diff。</p>' +
        '<ul><li>导入多个仓库作为分析素材</li><li>构建由任务完成，内容可反复重新生成</li>' +
        '<li>产物先存草稿，确认后发布才生效</li></ul>' +
        '<button class="btn btn-primary" data-action="arch-import">导入目录</button></div></div>';
      return h;
    }

    if (pub) {
      h += '<div class="panel arch-stage"><iframe class="arch-frame" sandbox="allow-scripts" ' +
        'src="/api/artifacts/archive/published?token=' + encodeURIComponent(TOKEN) + '"></iframe></div>';
      h += '<div class="panel arch-side" style="margin-top:16px"><div class="panel-head"><h3>产物版本</h3>' +
        '<span class="panel-note">' + arch.versions.length + ' 个版本</span></div><ul class="arch-list">';
      arch.versions.forEach(function (v) {
        h += '<li class="arch-item"><span class="arch-name">v' + v.version +
          (v.status === "published" ? '<i class="mod-dot"></i>' : "") + "</span>" +
          '<span class="arch-meta">' + esc(v.status) + " · " + esc((v.created_at || "").slice(0, 19)) +
          " · " + (v.html_size || 0) + " B</span></li>";
      });
      h += "</ul></div>";
      return h;
    }

    h += '<div class="panel"><div class="panel-head"><h3>已导入的仓库</h3>' +
      '<span class="panel-note">' + arch.sources.length + ' 个 · 尚无产物</span></div><ul class="arch-list">';
    arch.sources.forEach(function (s) {
      h += '<li class="arch-item"><span class="arch-name">' + esc(s.name) +
        (s.modified ? '<i class="mod-dot"></i>' : "") + "</span>" +
        '<span class="arch-meta">' + (s.file_count || 0) + " 文件 · " +
        esc(s.remote_url || "本地") + "</span>" +
        '<button class="arch-del" data-action="arch-remove" data-id="' + esc(s.id) + '" aria-label="移除">×</button></li>';
    });
    h += "</ul>";
    h += '<div class="inline-note" style="margin:12px 16px 16px"><span>i</span><span>' +
      "点「构建档案地图」会创建一个任务，由 AI 读取这些仓库并产出页面；产物先入草稿，确认后发布。</span></div></div>";
    return h;
  }

  function openArchiveBuild() {
    var lines = arch.sources.map(function (s) {
      return "- " + s.name + "（" + s.path + "，" + (s.file_count || 0) + " 文件"
        + (s.remote_url ? "，remote: " + s.remote_url : "") + "）";
    }).join("\n");
    var prompt = [
      "构建档案库页面。",
      "",
      "输入素材（本机已导入的仓库）：",
      lines,
      "",
      "要求：",
      "1. 产出单文件 HTML（内联 CSS/JS），直接可被 iframe 加载。禁止引用外网资源；如需图表库可引用本地 /vendor/force-graph.min.js。",
      "2. 数据通过 window.__LZY_DATA__ 注入，页面只做渲染，不得调用任何后端接口。",
      "3. 视觉遵循现有风格：深色背景、等宽字体、青色主色、克制留白。",
      "4. 内容需体现：仓库规模差异、是否有未提交改动、仓库之间的关联（自行分析 remote/命名/用途推断，并标注依据）。",
      "5. 页面自带图例与空态说明。",
      "",
      "产出后通过 POST /api/artifacts/archive 提交（html + data），再人工确认发布。"
    ].join("\n");
    var h = modalHead("ARCHIVE / BUILD", "构建档案地图");
    h += '<div class="modal-body"><div class="inline-note"><span>i</span><span>' +
      "这是投喂给任务的关键词模板，可自行修改。产物先入草稿，确认后发布才生效。</span></div>" +
      '<textarea id="arch-prompt" class="taskbook-editor" style="height:38vh">' + esc(prompt) + "</textarea></div>" +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn btn-primary" data-action="arch-build-copy">复制任务书</button></div>';
    openModal(h);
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
    } else if (state.route === "rules") {
      root.innerHTML = renderRules();
    } else if (state.route === "archive") {
      root.innerHTML = renderArchive();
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
      h += '<p class="wizard-desc">选择一种任务类型，默认值按类型带出流水线，可在同一步改选。</p><div class="option-grid">';
      TASK_TYPES.forEach(function (t) {
        h += '<button class="option-card' + (w.type === t.id ? " is-selected" : "") + '" data-action="wiz-type" data-type="' + esc(t.id) + '">' +
          '<div class="opt-title">' + esc(t.label) + '</div><div class="opt-desc">' + esc(t.desc) + "</div></button>";
      });
      h += "</div>";
      if (w.type === "evolve") {
        h += '<div class="field" style="margin-top:14px"><span class="field-label">目标模块</span><div class="segmented">';
        MODULES.forEach(function (m) {
          h += '<button class="btn btn-sm' + (w.module === m.id ? " btn-primary" : "") +
            '" data-action="wiz-module" data-module="' + esc(m.id) + '">' + esc(m.label) + "</button>";
        });
        h += "</div><div class=\"field-hint\">工作目录与发布仓库由模块自动确定，下一步无需选目录。</div></div>";
      }
    } else if (w.step === 2) {
      if (w.type === "evolve") {
        h += '<p class="wizard-desc">平台模块任务的工作目录自动指向所选模块的本地 git 仓库；归档合并即发布。</p>' +
          '<div class="inline-note"><span>i</span><span>目标模块：<b>' + esc((MODULES.find(function (m) { return m.id === w.module; }) || {}).label || "未选择") +
          "</b>；无需选择项目文件夹。</span></div>";
      } else {
      h += '<p class="wizard-desc">必须选择项目文件夹作为工作目录。第一个为主工作目录，其余只读参考；本步即建立 worktree 分支。</p>' +
        '<div class="explorer"><div class="explorer-tree">';
      FS_WHITELIST.forEach(function (p) {
        h += '<div class="is-child fs-quick" data-action="fs-goto" data-path="' + esc(p) + '">' + esc(p) + "</div>";
      });
      h += '</div><div class="explorer-main"><div class="breadcrumb">' +
        '<button class="btn btn-ghost btn-sm" data-action="fs-up"' + (fs.parent ? "" : " disabled") + '>← 上级</button>' +
        '<b>' + esc(fs.path || "/home/zxw") + '</b></div>' +
        '<div class="fs-list">';
      if (fs.loading) {
        h += '<div class="fs-row"><span class="fs-meta">加载中…</span></div>';
      } else if (fs.error) {
        h += '<div class="fs-row"><span class="fs-meta" style="color:#e07a5f">' + esc(fs.error) + '</span></div>';
      } else if (!fs.entries.length) {
        h += '<div class="fs-row"><span class="fs-meta">空目录</span></div>';
      } else {
        fs.entries.forEach(function (f) {
          var picked = w.dirs.indexOf(f.path) >= 0;
          var isDir = f.kind === "dir";
          h += '<div class="fs-row' + (picked ? " is-picked" : "") + '" data-action="' + (isDir ? "wiz-pick-dir" : "fs-noop") + '" data-path="' + esc(f.path) + '">' +
            '<span class="fs-kind">' + (isDir ? "D" : "F") + '</span><span class="fs-name">' + esc(f.name) + '</span><span class="fs-meta">' + esc(f.meta || "") + "</span></div>";
        });
      }
      h += "</div><div class=\"picked-list\">";
      if (!w.dirs.length) h += '<span class="field-hint">尚未选择目录</span>';
      w.dirs.forEach(function (p, i) {
        h += '<span class="picked-item' + (i === 0 ? " primary" : "") + '">' + (i === 0 ? "主目录 · " : "参考 · ") + esc(p) +
          '<button data-action="wiz-remove-dir" data-path="' + esc(p) + '" aria-label="移除">×</button></span>';
      });
      h += "</div></div></div>" +
        '<div class="inline-note" style="margin-top:12px"><span>!</span><span><b>无远端仓库时</b>会显示风险提示：痕迹仅本地保存，不阻断流程。主目录非 git 仓库时自动 git init。</span></div>';
      }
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
        '<dl class="summary-grid"><dt>任务类型</dt><dd>' + esc((TASK_TYPES.find(function (x) { return x.id === w.type; }) || {}).label || "未选择") + "</dd>" +
        "<dt>目标模块</dt><dd>" + esc(w.type === "evolve" ? ((MODULES.find(function (m) { return m.id === w.module; }) || {}).label || "未选择") : "—") + "</dd>" +
        "<dt>主工作目录</dt><dd><code>" + esc(w.type === "evolve" ? "模块仓库自动确定" : (w.dirs[0] || "未选择")) + "</code></dd>" +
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
    if (w.step === 1 && w.type === "evolve" && !w.module) return wizardError("请选择目标模块");
    if (w.step === 2 && w.type !== "evolve" && !w.dirs.length) return wizardError("必须选择至少一个项目文件夹作为工作目录");
    if (w.step === 4 && !w.text.trim()) return wizardError("请填写任务内容");
    if (w.step === 5) {
      // 附件登记（本地路径/URL 只登记），需求正文单列
      var atts = w.attachments.map(function (a) {
        return { kind: a.kind || "文件", path: a.value || a.path || "", note: "" };
      });
      var payload = {
        title: w.text.trim().slice(0, 28) + (w.text.trim().length > 28 ? "…" : ""),
        type: w.type,
        module: w.type === "evolve" ? w.module : null,
        cwd: w.type === "evolve" ? "" : w.dirs[0],
        ref_dirs: w.dirs.slice(1),
        settings_note: w.settings || "",
        attachments: atts,
        request_text: w.text.trim(),
        network: state.network === "wan" ? "wan-llm" : "lan-llm"
      };
      API.fetch("/api/tasks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      }).then(function (d) {
        closeModal();
        state.route = "tasks";
        state.taskView = null;
        loadTasks();
        toast("任务已创建（" + (d.id || "") + "），点击「生成任务书」开始流水线");
      }).catch(function (err) {
        wizardError("提交失败：" + err.message);
      });
      return;
    }
    w.step += 1;
    renderWizard();
    // 进入工作目录步：自动加载默认起始目录（真实浏览）
    if (w.step === 2 && !fs.path) browse("/home/zxw");
  }

  function openQuestion(ev) {
    // 只接受真实 question.asked 事件（§7.2）：由 WS 收到事件时自动弹出，
    // 不提供手动演示入口，避免使用户误以为有真实提问待答。
    if (!ev) return;
    var infos = (ev.questions && ev.questions.length) ? ev.questions : [{ header: "模型提问", question: "模型请求补充信息", options: [] }];
    state.qQueue = infos.map(function (info) {
      var opts = (info.options || []).map(function (o) {
        return { label: o.label || o, desc: o.description || "" };
      });
      return {
        header: info.header || "模型提问",
        question: info.question || "模型请求补充信息",
        options: opts.length ? opts : [{ label: "同意", desc: "" }, { label: "拒绝", desc: "" }]
      };
    });
    state.qRequest = ev.request_id;
    state.qSession = ev.session_id;
    state.qTask = ev.task_id || state.taskView;
    state.qIndex = 0;
    state.qAnswers = [];
    renderQuestion();
  }

  function renderQuestion() {
    var q = state.qQueue[state.qIndex];
    state.qSelected = -1;
    state.qCustom = "";
    var total = state.qQueue.length;
    var h = modalHead("MODEL QUESTION / question.asked", q.header);
    h += '<div class="modal-body">' + (total > 1 ? '<div class="panel-note">问题 ' + (state.qIndex + 1) + " / " + total + "</div>" : "") +
      '<div class="inline-note"><span>i</span><span>' + esc(q.question) + "</span></div>" +
      '<div class="question-options">';
    q.options.forEach(function (o, i) {
      h += '<button class="question-option" data-action="q-select" data-index="' + i + '" data-label="' + esc(o.label) + '"><span class="rad"></span>' +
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
    var h = modalHead("ARTIFACT PREVIEW", name);
    h += '<div class="modal-body"><pre id="artifact-body" style="margin:16px 0 0;padding:16px;border:1px solid var(--line);border-radius:9px;background:rgba(4,8,20,0.6);font-family:var(--mono);font-size:11px;color:var(--muted);white-space:pre-wrap;max-height:60vh;overflow:auto">加载中…</pre></div>' +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">关闭</button></div>';
    openModal(h);
    // 真实读取 worktree 内产物 MD（§8 产物预览）
    if (!state.taskView) {
      document.getElementById("artifact-body").textContent = "未选中任务";
      return;
    }
    API.fetch("/api/tasks/" + encodeURIComponent(state.taskView) + "/artifact?name=" + encodeURIComponent(name))
      .then(function (d) {
        var el = document.getElementById("artifact-body");
        if (el) el.textContent = d.content || "（空）";
      })
      .catch(function (err) {
        var el = document.getElementById("artifact-body");
        if (el) el.textContent = "读取失败：" + err.message;
      });
  }

  function openTaskbookConfirm(taskId) {
    var h = modalHead("TASKBOOK / CONFIRM", "任务书确认");
    h += '<div class="modal-body"><div class="inline-note"><span>i</span><span>可就地修改任务书；确认后进入方案流水线，编辑即确认无驳回。</span></div>' +
      '<textarea id="taskbook-edit" class="taskbook-editor" spellcheck="false">加载中…</textarea></div>' +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn btn-primary" data-action="confirm-taskbook-apply" data-id="' + esc(taskId || "") + '">确认，立即执行</button></div>';
    openModal(h);
    API.fetch("/api/tasks/" + encodeURIComponent(taskId) + "/artifact?name=01-taskbook.md")
      .then(function (d) {
        var el = document.getElementById("taskbook-edit");
        if (el) el.value = d.content || "";
      })
      .catch(function (err) {
        var el = document.getElementById("taskbook-edit");
        if (el) el.value = "读取任务书失败：" + err.message;
      });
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
    API.fetch("/api/infra/tools/" + encodeURIComponent(id) + "/cleanup/preview", { method: "POST" }).then(function (d) {
      var rows = d.items || [];
      var h = modalHead("CONTROLLED ACTION / CLEANUP", "数据清理预览 · " + t.name);
      h += '<div class="modal-body"><div class="inline-note danger-note"><span>!</span><span>先扫描只读清单，再逐项确认。禁止个人目录递归清理；执行时备份 → 回收站 → 每批最多 10 项，失败即停。</span></div>' +
        '<div class="cleanup-list" style="margin-top:16px">';
      if (!rows.length) h += '<div class="empty-hint">无可清理项</div>';
      rows.forEach(function (r, i) {
        var sz = r.size > 1048576 ? (r.size / 1048576).toFixed(1) + " MB"
          : r.size > 1024 ? (r.size / 1024).toFixed(1) + " KB" : r.size + " B";
        h += '<label class="cleanup-row"><input type="checkbox" data-action="cleanup-toggle" data-index="' + i + '" data-path="' + esc(r.path) + '">' +
          '<span class="cl-path">' + esc(r.path) + '</span><span class="cl-size">' + sz + "</span></label>";
      });
      (d.warnings || []).forEach(function (w) {
        h += '<div class="field-error" style="margin-top:8px">' + esc(w) + "</div>";
      });
      h += '</div><div id="clean-error" class="field-error"></div></div>' +
        '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
        '<button class="btn btn-danger" data-action="cleanup-confirm" data-id="' + esc(t.id) + '">确认清理选中项</button></div>';
      openModal(h, "modal-sm");
    }).catch(function () { toast("清理预览失败", "warn"); });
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

  // 附件选择器（§3.1）：真实列目录，选文件/目录登记为附件
  var attach = { kind: "文件", path: "", parent: null, entries: [], loading: false, error: "" };

  function attachBrowse(path) {
    attach.loading = true; attach.error = "";
    renderAttachPicker();
    var q = path ? ("?path=" + encodeURIComponent(path)) : "";
    API.fetch("/api/fs/browse" + q).then(function (d) {
      attach.loading = false;
      attach.path = d.path || "";
      attach.entries = d.entries || [];
      var p = attach.path.replace(/\/+$/, "");
      var ix = p.lastIndexOf("/");
      attach.parent = ix > 0 ? p.slice(0, ix) : (p ? "/" : null);
      renderAttachPicker();
    }).catch(function (err) {
      attach.loading = false; attach.error = "读取失败：" + err.message;
      renderAttachPicker();
    });
  }

  function renderAttachPicker() {
    var wantDir = attach.kind === "目录";
    var h = modalHead("ATTACHMENT / PICK", "选择" + attach.kind);
    h += '<div class="modal-body"><div style="display:flex;gap:8px;margin-bottom:10px">' +
      '<button class="btn btn-ghost btn-sm" data-action="attach-up"' + (attach.parent ? "" : " disabled") + '>← 上级</button>' +
      '<code style="flex:1;font-size:11px">' + esc(attach.path || "") + "</code></div>" +
      '<div class="fs-list" style="max-height:46vh;overflow:auto">';
    if (attach.loading) h += '<div class="fs-row"><span class="fs-meta">加载中…</span></div>';
    else if (attach.error) h += '<div class="fs-row"><span class="fs-meta" style="color:#e07a5f">' + esc(attach.error) + "</span></div>";
    else {
      // 目录模式：可进入子目录；文件模式：目录进入、文件可选中
      attach.entries.forEach(function (f) {
        var isDir = f.kind === "dir";
        var act = isDir ? "attach-enter" : (wantDir ? "noop" : "attach-pick");
        h += '<div class="fs-row" data-action="' + act + '" data-path="' + esc(f.path) + '">' +
          '<span class="fs-kind">' + (isDir ? "D" : "F") + '</span><span class="fs-name">' + esc(f.name) +
          '</span><span class="fs-meta">' + esc(f.meta || "") + "</span></div>";
      });
    }
    h += "</div>";
    if (wantDir) {
      h += '<div class="inline-note" style="margin-top:10px"><span>i</span><span>目录模式：进入目标目录后点下方按钮登记整个目录。</span></div>';
    }
    h += '</div><div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>';
    if (wantDir) {
      h += '<button class="btn btn-primary" data-action="attach-pick-dir"' + (attach.path ? "" : " disabled") +
           '>登记此目录</button>';
    }
    h += "</div>";
    openModal(h, "modal-sm");
  }

  function openAttachPicker(kind) {
    attach = { kind: kind || "文件", path: "", parent: null, entries: [], loading: false, error: "" };
    renderAttachPicker();
    attachBrowse("/home/zxw");
  }

  function openUrlModal() {
    var h = modalHead("ATTACHMENT / URL", "粘贴 URL 登记为附件");
    h += '<div class="modal-body"><div class="field"><label for="url-input">URL</label>' +
      '<input class="input" id="url-input" placeholder="https://…"><div class="field-hint">URL 原样登记进清单，后端不下载正文，不引入二手内容。</div></div>' +
      '<div id="url-error" class="field-error"></div></div>' +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn btn-primary" data-action="url-confirm">登记</button></div>';
    openModal(h, "modal-sm");
  }

  // 终止任务二次确认（不可逆：流水线阻塞即 aborted，不自动重试）
  function openAbortConfirm() {
    var t = state.taskDetail;
    var name = t ? t.title : state.taskView;
    var h = modalHead("DESTRUCTIVE ACTION / ABORT", "终止任务");
    h += '<div class="modal-body"><div class="inline-note" style="border-color:#7a2f3f"><span>!</span><span>' +
      "将终止任务 <b>" + esc(name) + "</b> 的流水线，状态置为「已终止」且不会自动重试。已产生的 git 提交与产物保留，可人工查看；后续需删除或重建任务。" +
      "</span></div></div>" +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn btn-danger" data-action="abort-confirm">确认终止</button></div>';
    openModal(h, "modal-sm");
  }

  // 删除任务二次确认（不可逆：worktree/分支清理，tag 保留）
  function openDeleteConfirm() {
    var t = state.taskDetail;
    var name = t ? t.title : state.taskView;
    var h = modalHead("DESTRUCTIVE ACTION / DELETE", "删除任务");
    h += '<div class="modal-body"><div class="inline-note" style="border-color:#7a2f3f"><span>!</span><span>' +
      "将删除任务 <b>" + esc(name) + "</b> 的 worktree、分支与数据库记录。git tag 保留（痕迹可追溯），但任务不可恢复。" +
      "</span></div></div>" +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn btn-danger" data-action="delete-confirm">确认删除</button></div>';
    openModal(h, "modal-sm");
  }

  // 登记/编辑工具（§10）：真实表单 → POST 或 PUT /api/infra/tools[/id]
  function openAddTool(tool) {
    var t = tool || null;
    var h = modalHead(t ? "INFRA / EDIT" : "INFRA / REGISTER", t ? "编辑工具登记" : "登记开发工具");
    h += '<div class="modal-body">' +
      '<div class="field"><label for="tool-cat">分类</label><select class="input" id="tool-cat">' +
      CATEGORIES.filter(function (c) { return c !== "全部"; }).map(function (c) {
        return '<option value="' + esc(c) + '"' + (t && t.cat === c ? " selected" : "") + '>' + esc(c) + "</option>";
      }).join("") + "</select></div>" +
      '<div class="field"><label for="tool-name">名称</label><input class="input" id="tool-name" placeholder="如 Node.js" value="' + esc(t ? t.name : "") + '"></div>' +
      '<div class="field"><label for="tool-path">路径</label><div style="display:flex;gap:8px">' +
      '<input class="input" id="tool-path" placeholder="/usr/bin/node" style="flex:1" value="' + esc(t ? t.path : "") + '">' +
      '<button class="btn btn-sm" data-action="tool-pick-path">浏览</button></div></div>' +
      '<div class="field"><label for="tool-ver">版本检测命令（可选）</label><input class="input" id="tool-ver" placeholder="node -v" value="' + esc(t ? (t.ver_cmd || "") : "") + '"></div>' +
      '<div class="field"><label for="tool-check">安装检测命令（可选）</label><input class="input" id="tool-check" placeholder="command -v node" value="' + esc(t ? (t.check_cmd || "") : "") + '"></div>' +
      '<div class="field"><label for="tool-notes">备注（可选）</label><input class="input" id="tool-notes" value="' + esc(t ? (t.notes || "") : "") + '"></div>' +
      '<div id="tool-error" class="field-error"></div></div>' +
      '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
      '<button class="btn btn-primary" data-action="tool-confirm">登记</button></div>';
    openModal(h, "modal-sm");
  }

  document.addEventListener("click", function (e) {
    var el = e.target.closest("[data-action],[data-route],[data-network]");
    if (!el) return;
    if (el.dataset.route) {
      state.route = el.dataset.route;
      state.taskView = null;
      renderApp();
      if (state.route === "archive" && !arch.sources.length && !arch.loading) loadArchive();
      return;
    }
    if (el.dataset.network) {
      state.network = el.dataset.network;
      document.querySelectorAll(".seg[data-network]").forEach(function (s) {
        s.classList.toggle("is-active", s.dataset.network === state.network);
      });
      // 持久化到后端（§2.1）：切换只影响之后新建的会话
      API.fetch("/api/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ network: state.network === "wan" ? "wan-llm" : "lan-llm" })
      }).catch(function () {});
      toast("全局网络已切换为 " + (state.network === "lan" ? "内网 lan-llm" : "外网 wan-llm") + "，仅对新建会话生效");
      return;
    }
    var act = el.dataset.action;
    if (act === "backdrop-close") { if (e.target === el) closeModal(); return; }
    // 详情页局部刷新：拉最新任务后重绘（生成/确认任务书后调用）
    function refreshDetail() {
      if (!state.taskView) return;
      API.fetch("/api/tasks/" + encodeURIComponent(state.taskView)).then(function (d) {
        state.taskDetail = d;
        renderApp();
      }).catch(function () {});
    }
    switch (act) {
      case "modal-close": closeModal(); break;
      case "refresh":
        loadTasks();
        if (state.taskView) refreshDetail();
        toast("已从后端重新拉取状态");
        break;
      case "new-task":
        state.wizard = { step: 1, type: null, dirs: [], settings: "", text: "", attachments: [] };
        renderWizard();
        break;
      case "open-task":
        state.taskView = el.dataset.id;
        state.taskDetail = null;
        renderApp();  // 此时 t 来自列表数据（无 events/steps），renderTaskDetail 已做缺省防护
        API.fetch("/api/tasks/" + encodeURIComponent(el.dataset.id)).then(function (d) {
          state.taskDetail = d;
          renderApp();
        }).catch(function () { toast("加载任务详情失败", "warn"); });
        break;
      case "back-tasks": state.taskView = null; state.taskDetail = null; renderApp(); break;
      case "gen-taskbook":
        toast("已触发：Ornith 生成任务书（步骤 A）");
        API.fetch("/api/tasks/" + encodeURIComponent(el.dataset.id || state.taskView) + "/taskbook", { method: "POST" })
          .then(function () { setTimeout(refreshDetail, 1200); })
          .catch(function (err) { toast("触发失败：" + err.message, "error"); });
        break;
      case "confirm-taskbook":
        openTaskbookConfirm(el.dataset.id || state.taskView);
        break;
      case "confirm-taskbook-apply":
        (function (id) {
          var ta = document.getElementById("taskbook-edit");
          var edited = ta ? ta.value : "";
          toast("已确认任务书，进入方案流水线（B）");
          closeModal();
          if (API.ws && API.ws.readyState === 1) {
            API.ws.send(JSON.stringify({ type: "control", action: "confirm_taskbook", task_id: id, payload: { edited: edited } }));
          }
          setTimeout(refreshDetail, 1200);
        })(el.dataset.id || state.taskView);
        break;
      case "abort-task": openAbortConfirm(); break;
      case "abort-confirm":
        closeModal();
        sendControl("abort", state.taskView, { note: "人工终止" }, "已请求终止：任务进入 aborted，不自动重试");
        break;
      case "delete-task": openDeleteConfirm(); break;
      case "delete-confirm":
        closeModal();
        if (!state.taskView) break;
        API.fetch("/api/tasks/" + encodeURIComponent(state.taskView), { method: "DELETE" })
          .then(function (d) {
            toast(d.deleted ? "任务已删除（worktree/分支已清理，tag 保留）" : "任务不存在");
            state.taskView = null; state.taskDetail = null; loadTasks();
          })
          .catch(function (err) { toast("删除失败：" + err.message, "error"); });
        break;
      case "archive": openArchive(); break;
      case "archive-confirm":
        closeModal();
        // 归档是人工发起的独立流程（§4.2）：真调 HTTP 接口，成功或失败都给明确反馈
        if (!state.taskView) { toast("未选中任务", "error"); break; }
        toast("归档中：交付 → 删流转件 → squash 合并 → 推送 → 释放");
        API.fetch("/api/tasks/" + encodeURIComponent(state.taskView) + "/archive", { method: "POST" })
          .then(function (r) {
            var n = (r && r.result) ? r.result : {};
            toast("归档完成：交付 " + (n.delivered || []).length + " 件，合并/推送/释放已执行");
            // 归档后 worktree 已释放，详情不再可用，回到列表
            state.taskView = null; state.taskDetail = null; loadTasks();
          })
          .catch(function (err) { toast("归档失败：" + err.message, "error"); });
        break;
      case "ask-question": openQuestion(); break;
      case "view-artifact": openArtifact(el.dataset.name); break;
      case "q-select":
        state.qSelected = Number(el.dataset.index);
        state.qLabel = el.dataset.label || "";
        document.querySelectorAll(".question-option").forEach(function (o, i) { o.classList.toggle("is-selected", i === state.qSelected); });
        break;
      case "q-submit": {
        // 优先取自定义回答，否则取选中选项
        var custom = (document.getElementById("q-custom") || {}).value || "";
        var ans = custom.trim() || state.qLabel || "";
        if (!ans) { toast("请选择一个选项或填写自定义回答", "error"); break; }
        state.qAnswers.push([ans]);
        if (state.qIndex + 1 < (state.qQueue || []).length) {
          state.qIndex += 1;
          renderQuestion();
          break;
        }
        closeModal();
        if (state.qRequest) {
          var isTb = String(state.qRequest).indexOf("tbq-") === 0;
          sendControl("answer_question", state.qTask,
            { answer: state.qAnswers, answers: state.qAnswers, request_id: state.qRequest },
            isTb ? "已补充信息，正在重新生成任务书" : "回答已回传，opencode 继续");
          if (isTb) setTimeout(refreshDetail, 1500);
        } else {
          toast("演示模式：未连接真实提问", "warn");
        }
        break;
      }
      case "q-reject":
        closeModal();
        if (state.qRequest) {
          sendControl("answer_question", state.qTask, { reject: true, request_id: state.qRequest }, "已拒绝提问");
        } else {
          toast("已拒绝提问", "warn");
        }
        break;
      case "wiz-type":
        state.wizard.type = el.dataset.type;
        if (state.wizard.type !== "evolve") state.wizard.module = null;
        renderWizard();
        break;
      case "wiz-module": state.wizard.module = el.dataset.module; renderWizard(); break;
      case "wiz-pick-dir":
        var p = el.dataset.path, ix = state.wizard.dirs.indexOf(p);
        if (ix >= 0) state.wizard.dirs.splice(ix, 1); else state.wizard.dirs.push(p);
        renderWizard();
        break;
      case "fs-goto": browse(el.dataset.path); break;
      case "fs-up": if (fs.parent) browse(fs.parent); break;
      case "tool-pick-path":
        openFsPicker("tool", false, function (path) {
          var el2 = document.getElementById("tool-path");
          if (el2) { el2.value = path; el2.focus(); }
        });
        break;
      case "picker-goto": browsePicker(el.dataset.path); break;
      case "picker-up": if (picker && picker.parent) browsePicker(picker.parent); break;
      case "picker-select": pickerToggle(el.dataset.path); break;
      case "picker-pick-current": if (picker && picker.path) pickerToggle(picker.path); break;
      case "picker-remove":
        if (picker) { var ri = picker.selected.indexOf(el.dataset.path); if (ri >= 0) picker.selected.splice(ri, 1); renderFsPicker(); }
        break;
      case "arch-import":
        openFsPicker("attachment", false, function (path) {
          toast("正在导入：" + path);
          API.fetch("/api/archive/sources", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: path })
          }).then(function (s) {
            toast("已导入 " + s.name + "（" + (s.file_count || 0) + " 文件）");
            loadArchive();
          }).catch(function (e) { toast("导入失败：" + e.message, "error"); });
        });
        break;
      case "arch-refresh":
        API.fetch("/api/archive/refresh", { method: "POST" })
          .then(function () { loadArchive(); })
          .catch(function (e) { toast("刷新失败：" + e.message, "error"); });
        break;
      case "arch-open": openArchiveBuild(); break;
      case "arch-build": openArchiveBuild(); break;
      case "arch-build-copy": {
        var ta = document.getElementById("arch-prompt");
        if (ta) {
          ta.select();
          try { document.execCommand("copy"); toast("任务书已复制，可粘贴到新建任务"); }
          catch (e) { toast("复制失败，请手动全选复制", "warn"); }
        }
        break;
      }
      case "arch-remove": {
        var rid = el.dataset.id;
        API.fetch("/api/archive/sources/" + encodeURIComponent(rid), { method: "DELETE" })
          .then(function () {
            toast("已移除（磁盘文件未改动）");
            loadArchive();
          }).catch(function (e) { toast("移除失败：" + e.message, "error"); });
        break;
      }
      case "picker-cancel": picker = null; closeModal(); break;
      case "picker-confirm":
        if (picker && picker.selected.length) {
          var picked = picker.selected.slice();
          var cb = picker.onPicked;
          picker = null; closeModal();
          if (cb) cb(picked[0]);
        }
        break;
      case "fs-noop": break;
      case "wiz-remove-dir":
        state.wizard.dirs = state.wizard.dirs.filter(function (x) { return x !== el.dataset.path; });
        renderWizard();
        break;
      case "wiz-next": wizardNext(); break;
      case "wiz-back": state.wizard.step = Math.max(1, state.wizard.step - 1); renderWizard(); break;
      case "wiz-submit": wizardNext(); break;
      case "wiz-add-attach":
        if (el.dataset.kind === "URL") openUrlModal();
        else openAttachPicker(el.dataset.kind);
        break;
      case "wiz-remove-attach":
        state.wizard.attachments.splice(Number(el.dataset.index), 1);
        renderWizard();
        break;
      case "attach-up": if (attach.parent) attachBrowse(attach.parent); break;
      case "attach-enter": attachBrowse(el.dataset.path); break;
      case "attach-pick":
        state.wizard.attachments.push({ kind: "文件", value: el.dataset.path });
        closeModal(); renderWizard();
        break;
      case "attach-pick-dir":
        if (attach.path) {
          state.wizard.attachments.push({ kind: "目录", value: attach.path });
          closeModal(); renderWizard();
        }
        break;
      case "noop": break;
      case "url-confirm":
        var url = state.urlDraft.trim();
        if (!url) { var ue = $("#url-error"); if (ue) ue.textContent = "请输入 URL"; return; }
        state.wizard.attachments.push({ kind: "URL", value: url });
        state.urlDraft = "";
        renderWizard();
        break;
      case "cat-select": state.category = el.dataset.cat; renderApp(); break;
      case "batch-check":
        tools.forEach(function (x) {
          API.fetch("/api/infra/tools/" + encodeURIComponent(x.id) + "/check", { method: "POST" }).then(function (d) {
            x.state = d.state === "not_found" ? "missing" : d.state === "error" ? "failed" : "installed";
            x.ver = d.version || x.ver;
            renderApp();
          }).catch(function () {});
        });
        toast("批量检测已发起");
        break;
      case "add-tool": state.editingToolId = null; openAddTool(); break;
      case "edit-tool":
        (function (id) {
          var t = tools.find(function (x) { return x.id === id; });
          if (!t) return;
          state.editingToolId = id; openAddTool(t);
        })(el.dataset.id);
        break;
      case "infra-export":
        API.fetch("/api/infra/export").then(function (d) {
          var blob = new Blob([JSON.stringify(d.tools || [], null, 2)], { type: "application/json" });
          var a = document.createElement("a");
          a.href = URL.createObjectURL(blob); a.download = "lzy-infra-tools.json"; a.click();
          URL.revokeObjectURL(a.href); toast("已导出工具登记");
        }).catch(function (err) { toast("导出失败：" + err.message, "warn"); });
        break;
      case "infra-import":
        (function () {
          var h = modalHead("INFRA / IMPORT", "导入工具登记");
          h += '<div class="modal-body"><div class="inline-note"><span>i</span><span>按 id 存在则更新、否则新建；导入只写登记，不执行命令。</span></div>' +
            '<textarea id="infra-import-json" spellcheck="false" style="width:100%;min-height:40vh;margin-top:14px;padding:14px;border:1px solid var(--line);border-radius:9px;background:rgba(4,8,20,0.6);color:var(--muted);font-family:var(--mono);font-size:11px" placeholder=\'粘贴导出的 JSON 数组\'></textarea>' +
            '<div id="infra-import-error" class="field-error"></div></div>' +
            '<div class="modal-foot"><button class="btn" data-action="modal-close">取消</button>' +
            '<button class="btn btn-primary" data-action="infra-import-apply">导入</button></div>';
          openModal(h);
        })();
        break;
      case "infra-import-apply":
        (function () {
          var ta = document.getElementById("infra-import-json");
          var parsed;
          try { parsed = JSON.parse(ta ? ta.value : "[]"); }
          catch (e) { var pe = $("#infra-import-error"); if (pe) pe.textContent = "JSON 解析失败"; return; }
          API.fetch("/api/infra/import", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ tools: parsed })
          }).then(function (d) {
            closeModal(); loadInfra(); toast("导入完成：新建 " + d.created + "，更新 " + d.updated);
          }).catch(function (err) {
            var ie = $("#infra-import-error"); if (ie) ie.textContent = "导入失败：" + err.message;
          });
        })();
        break;
      case "tool-confirm": {
        var name = ($("#tool-name") || {}).value || "";
        var path = ($("#tool-path") || {}).value || "";
        if (!name.trim() || !path.trim()) {
          var te = $("#tool-error"); if (te) te.textContent = "名称与路径必填"; break;
        }
        var body = {
          category: ($("#tool-cat") || {}).value || "",
          name: name.trim(),
          path: path.trim(),
          path_kind: /\s/.test(path.trim()) ? "cmd" : (path.trim().indexOf("http") === 0 ? "url" : "file"),
          version_cmd: (($("#tool-ver") || {}).value || "").trim() || null,
          check_cmd: (($("#tool-check") || {}).value || "").trim() || null,
          notes: (($("#tool-notes") || {}).value || "").trim() || null
        };
        var editId = state.editingToolId;
        API.fetch(editId ? "/api/infra/tools/" + encodeURIComponent(editId) : "/api/infra/tools", {
          method: editId ? "PUT" : "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body)
        }).then(function () {
          closeModal(); state.editingToolId = null; loadInfra();
          toast(editId ? "工具已更新：" + body.name : "工具已登记：" + body.name);
        }).catch(function (err) {
          var te = $("#tool-error"); if (te) te.textContent = "保存失败：" + err.message;
        });
        break;
      }
      case "check-tool":
        (function (id) {
          API.fetch("/api/infra/tools/" + encodeURIComponent(id) + "/check", { method: "POST" }).then(function (d) {
            var ct = tools.find(function (x) { return x.id === id; });
            if (ct) {
              ct.state = d.state === "not_found" ? "missing" : d.state === "error" ? "failed" : "installed";
              ct.ver = d.version || ct.ver;
              renderApp();
            }
            toast("检测完成");
          }).catch(function () { toast("检测失败", "warn"); });
        })(el.dataset.id);
        break;
      case "upgrade-tool": openUpgrade(el.dataset.id); break;
      case "upgrade-confirm":
        (function (id) {
          closeModal();
          API.fetch("/api/infra/tools/" + encodeURIComponent(id) + "/upgrade", { method: "POST" }).then(function (d) {
            toast(d.ok ? "升级完成" : "升级失败：" + (d.message || ""), d.ok ? "" : "warn");
            loadInfra();
          }).catch(function () { toast("升级失败", "warn"); });
        })(el.dataset.id);
        break;
      case "cleanup-tool": openCleanup(el.dataset.id); break;
      case "cleanup-confirm":
        if (!state.cleanSelected.length) { var ce = $("#clean-error"); if (ce) ce.textContent = "请至少勾选一项"; return; }
        (function (id) {
          var sel = state.cleanSelected.map(function (i) {
            var cb = document.querySelector('[data-action="cleanup-toggle"][data-index="' + i + '"]');
            return cb ? cb.dataset.path : null;
          }).filter(Boolean);
          closeModal();
          API.fetch("/api/infra/tools/" + encodeURIComponent(id) + "/cleanup/execute", {
            method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ selected: sel })
          }).then(function (d) {
            toast("清理完成：删除 " + (d.deleted || []).length + " 项，失败 " + (d.failed || []).length);
            loadInfra();
          }).catch(function () { toast("清理失败", "warn"); });
        })(el.dataset.id);
        break;
      case "close-request": openCloseRequest(); break;
      case "close-ui": closeModal(); toast("仅退出界面：后端与任务继续运行"); break;
      case "close-stop":
        closeModal();
        // 真停后端：POST /api/shutdown（后端延迟 0.4s 自杀，先返响应）
        API.fetch("/api/shutdown", { method: "POST" })
          .then(function () { toast("后端已停止"); })
          .catch(function () { toast("后端已停止或连接中断", "warn"); });
        break;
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
    if (e.target.id === "infra-state") { state.stateFilter = e.target.value; renderApp(); }
    if (e.target.id === "infra-sort") { state.sort = e.target.value; renderApp(); }
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") closeModal();
  });

  // ── 太空场景：纯 2D 贴图 + 合成器动画（零逐帧脚本、无 canvas）──
  // 天体/星场/星尘全部为离线烘焙贴图（scripts/gen_space_assets.py 生成到 web/assets/）；
  // 星点闪烁用静态 <img> + CSS opacity 关键帧，星尘单层水平平移；
  // 视差只在鼠标移动未收敛期间泵 rAF，收敛即停——空闲时 GPU 只剩基础合成。
  function initSpaceScene() {
    if (new URLSearchParams(location.search).get("nobg") === "1") {
      var sf = document.querySelector(".starfield");
      if (sf) sf.style.display = "none";
      return;
    }
    var reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    var layers = [].slice.call(document.querySelectorAll(".starfield .space-layer"));
    var twinkleLayer = document.getElementById("twinkle-layer");

    // 星点闪：8 个静态星点；JS 周期性挑 1~2 颗播单次闪光，
    // 任意时刻仅 1~2 个小 quad 参与合成器动画
    var twStars = [];
    if (twinkleLayer) {
      for (var i = 0; i < 8; i++) {
        var im = document.createElement("img");
        im.className = "tw-star";
        im.src = Math.random() < 0.12 ? "assets/star-warm.png" : "assets/star-cool.png";
        im.style.left = (Math.random() * 100).toFixed(2) + "%";
        im.style.top = (Math.random() * 100).toFixed(2) + "%";
        var sz = (6 + Math.random() * 14).toFixed(1);
        im.style.width = sz + "px";
        im.style.height = sz + "px";
        im.style.setProperty("--o0", (0.2 + Math.random() * 0.2).toFixed(2));
        im.style.setProperty("--o1", (0.75 + Math.random() * 0.25).toFixed(2));
        twinkleLayer.appendChild(im);
        twStars.push(im);
      }
    }
    if (!reduced && twStars.length) {
      setInterval(function () {
        if (document.hidden) return;
        var n = Math.random() < 0.5 ? 1 : 2;
        for (var j = 0; j < n; j++) {
          var el = twStars[Math.floor(Math.random() * twStars.length)];
          el.classList.add("tw-glint");
          setTimeout(function (e) { return function () { e.classList.remove("tw-glint"); }; }(el), 1900);
        }
      }, 2600);
    }

    // 视差：仅鼠标移动且未收敛时泵 rAF
    var px = 0, py = 0, tpx = 0, tpy = 0, raf = 0;
    function applyLayers() {
      for (var i = 0; i < layers.length; i++) {
        var d = parseFloat(layers[i].dataset.depth || "0");
        layers[i].style.transform =
          "translate3d(" + (px * 20 * d).toFixed(2) + "px," + (py * 20 * d).toFixed(2) + "px,0)";
      }
    }
    function pump() {
      if (raf || reduced) return;
      raf = requestAnimationFrame(function step() {
        px += (tpx - px) * 0.12;
        py += (tpy - py) * 0.12;
        applyLayers();
        if (Math.abs(tpx - px) + Math.abs(tpy - py) > 0.002) {
          raf = requestAnimationFrame(step);
        } else {
          px = tpx; py = tpy; applyLayers(); raf = 0;
        }
      });
    }
    if (!reduced) {
      window.addEventListener("mousemove", function (e) {
        tpx = (e.clientX / window.innerWidth - 0.5) * 2;
        tpy = (e.clientY / window.innerHeight - 0.5) * 2;
        pump();
      });
    }
  }

  // 运行状态轮询（§9.2）：更新顶部芯片，10s 一次
  function loadStatus() {
    API.fetch("/api/status").then(function (s) {
      var inf = document.getElementById("chip-inference");
      var qie = document.getElementById("chip-qie");
      if (inf) {
        var txt = s.inference_idle === true ? "推理机 空闲"
          : (s.inference_idle === false ? "推理机 忙" : "推理机 未知");
        inf.dataset.state = s.inference_idle === true ? "ok" : (s.inference_idle === false ? "busy" : "unknown");
        inf.querySelector("span").textContent = txt;
      }
      if (qie) {
        qie.dataset.state = s.qie_ready ? "ok" : "down";
        qie.querySelector("span").textContent = s.qie_ready ? "qie-ai 就绪" : "qie-ai 不可达";
      }
    }).catch(function () {});
  }

  initSpaceScene();
  renderApp();          // 先渲染骨架
  loadTasks();          // 拉真实任务（失败则保留空列表）
  loadInfra();          // 拉基础设施工具与操作日志
  API.connect();        // 建立 WS，事件驱动刷新
  // 读回全局网络设定（§2.1），同步分段控件高亮
  API.fetch("/api/settings").then(function (d) {
    state.network = d.network === "wan-llm" ? "wan" : "lan";
    document.querySelectorAll(".seg[data-network]").forEach(function (s) {
      s.classList.toggle("is-active", s.dataset.network === state.network);
    });
  }).catch(function () {});
  // 状态芯片：立即拉一次，之后每 10s 刷新
  loadStatus();
  setInterval(loadStatus, 10000);
  // 浏览器兜底：关窗/刷新确认（Tauri Shell 走桥接的自定义确认，不重复弹原生框）
  if (!window.__TAURI__) {
    window.addEventListener("beforeunload", function (e) {
      e.preventDefault();
      e.returnValue = "";
    });
  }
})();
