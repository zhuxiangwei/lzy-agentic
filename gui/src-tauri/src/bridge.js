/* LZY Agentic Shell 注入桥：把 Web 前端的退出/窗口控制接到 Tauri 窗口生命周期。
 * 由 Rust 作为 initialization_script 注入，幂等。 */
(function () {
  "use strict";
  if (window.__LZY_SHELL_BRIDGE__) return;
  window.__LZY_SHELL_BRIDGE__ = true;

  // initialization_script 早于 __TAURI__ 注入，轮询等待其就绪。
  function withTauri(cb) {
    if (window.__TAURI__ && window.__TAURI__.core) { cb(window.__TAURI__); return; }
    var tries = 0;
    var timer = setInterval(function () {
      tries++;
      if (window.__TAURI__ && window.__TAURI__.core) {
        clearInterval(timer); cb(window.__TAURI__);
      } else if (tries > 240) {
        clearInterval(timer);
      }
    }, 25);
  }

  withTauri(function (T) {
    var invoke = T.core.invoke;
    var listen = T.event && T.event.listen;

    // 固定窗口标题：WebView2 会跟随 document.title，锁死后不随页面切换变化。
    try {
      Object.defineProperty(document, "title", {
        configurable: false, enumerable: true,
        get: function () { return "LZY AGENTIC"; },
        set: function () {}
      });
    } catch (e) {}

    // 页面首帧就绪后通知 Rust 显示窗口（先最大化再显示），避免闪白窗。
    (function revealWhenReady() {
      var done = false;
      function reveal() {
        if (done) return;
        done = true;
        try { invoke("show_window"); } catch (e) {}
      }
      function schedule() {
        if (window.requestAnimationFrame) {
          requestAnimationFrame(function () { requestAnimationFrame(reveal); });
        } else {
          setTimeout(reveal, 60);
        }
      }
      if (document.readyState === "complete" || document.readyState === "interactive") {
        schedule();
      } else {
        document.addEventListener("DOMContentLoaded", schedule, { once: true });
      }
      setTimeout(reveal, 1200);
    })();

    function closeUi() {
      try { invoke("close_ui"); } catch (e) {}
    }

    // 退出并停止后端：从 URL 取 token，等请求返回后再关窗；无论成败都关窗。
    function closeAndStop() {
      var token = "";
      try {
        token = new URLSearchParams(location.search).get("token") || "";
      } catch (e) {}
      var opts = { method: "POST" };
      if (token) opts.headers = { "X-LZY-Token": token };
      var req;
      try { req = fetch("/api/shutdown", opts); } catch (e) { closeUi(); return; }
      Promise.resolve(req).then(closeUi, closeUi);
    }

    function closeModalMaybe() {
      var m = document.querySelector("#modal-root [data-action='modal-close']");
      if (m) m.click();
    }

    // 捕获阶段接管 data-action，避免前端默认行为与真实动作重复。
    document.addEventListener("click", function (e) {
      var el = e.target && e.target.closest && e.target.closest("[data-action]");
      if (!el) return;
      var act = el.dataset.action;
      if (act === "close-ui") {
        e.stopPropagation(); e.preventDefault(); closeModalMaybe(); closeUi();
      } else if (act === "close-stop") {
        e.stopPropagation(); e.preventDefault(); closeModalMaybe(); closeAndStop();
      } else if (act === "win-minimize") {
        e.stopPropagation(); e.preventDefault();
        if (T.window && T.window.getCurrentWindow) T.window.getCurrentWindow().minimize();
      } else if (act === "win-maximize") {
        e.stopPropagation(); e.preventDefault();
        if (T.window && T.window.getCurrentWindow) T.window.getCurrentWindow().toggleMaximize();
      }
    }, true);

    // 无边框窗口拖拽区：只给左右两栏与品牌区，避免吞掉控件点击。
    function enableDragRegions() {
      ["topbar-left", "topbar-right", "rail-brand"].forEach(function (cls) {
        var el = document.querySelector("." + cls);
        if (el && !el.hasAttribute("data-tauri-drag-region")) {
          el.setAttribute("data-tauri-drag-region", "");
        }
      });
      var topbar = document.querySelector(".topbar");
      if (topbar && !topbar.__lzyDbl) {
        topbar.__lzyDbl = true;
        topbar.addEventListener("dblclick", function (e) {
          if (e.target && e.target.closest("button,a,input,select,textarea,.segmented,.network-control")) return;
          if (T.window && T.window.getCurrentWindow) {
            T.window.getCurrentWindow().toggleMaximize();
          }
        });
      }
    }
    enableDragRegions();
    document.addEventListener("DOMContentLoaded", enableDragRegions);

    // Rust 拦截关闭后发事件 → 弹前端确认框；页面无入口时直接关窗。
    if (listen) {
      listen("shell://close-requested", function () {
        var btn = document.querySelector("[data-action='close-request']");
        if (btn) { btn.click(); return; }
        closeUi();
      });
    }
  });
})();
