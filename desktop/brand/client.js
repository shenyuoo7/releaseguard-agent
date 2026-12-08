window.__ModuleLoader__.load({
  id: "@releaseguard/desktop-brand",
  factory(require) {
    const { createElement: h } = require("react");
    const evidenceId = "releaseguard-evidence";
    const emptyNodes = [];
    const toolLabels = {
      review_bash: "仓库取证",
      release_rules: "发布规则",
      release_check: "专项检查",
      release_assessment: "发布判定",
      release_verify: "复验结果",
      release_test: "回归测试",
    };

    const styles = `
      [data-rg-ui] {
        --rg-paper: #f4f2ec;
        --rg-panel: #fffdf8;
        --rg-line: #ded9cd;
        --rg-ink: #202531;
        --rg-muted: #626674;
        --rg-accent: #be5c2d;
        --rg-sidebar: #222a39;
      }
      [data-rg-ui][data-ds-dark-theme] {
        --rg-paper: #232731; --rg-panel: #2c323e; --rg-line: #454c59;
        --rg-ink: #f2eee6; --rg-muted: #b7bbc5; --rg-accent: #ffae7d;
      }
      [data-rg-ui] [data-rg-symbol] {
        width: var(--rg-mark-size, 32px); height: var(--rg-mark-size, 32px);
        display: inline-grid; place-items: center; position: relative;
        flex: none; background-color: #de783f;
        clip-path: polygon(13% 0, 83% 0, 100% 17%, 100% 78%, 63% 100%, 0 100%, 0 17%);
      }
      [data-rg-ui] [data-rg-symbol]::before,
      [data-rg-ui] [data-rg-symbol]::after {
        content: ""; position: absolute; width: 6%; height: 44%; background: #201e25;
        transform-origin: 50% 86%; border-radius: 1px;
      }
      [data-rg-ui] [data-rg-symbol]::before { transform: translate(-4%, 2%) rotate(-41deg); }
      [data-rg-ui] [data-rg-symbol]::after { height: 59%; transform: translate(30%, 6%) rotate(40deg); }
      [data-rg-ui] [data-rg-wordmark] { font-size: 15px; font-weight: 750; letter-spacing: .015em; }
      [data-rg-ui] [data-slot="sidebar"] > div {
        --dsw-specific-sidebar-fill: var(--rg-sidebar);
        --dsw-alias-label-primary: #f3ece1;
        --dsw-alias-label-secondary: #c4c6ce;
        --dsw-alias-label-tertiary: #a7abb9;
        --dsw-alias-fill-hover: #354050;
        --dsw-alias-fill-active: #424a5b;
        padding: 17px 13px 12px;
      }
      [data-rg-ui] [data-slot="sidebar"] > div button {
        border-color: #535b6b; color: #f3ece1;
      }
      [data-rg-ui] [data-slot="sidebar"] > div button:hover {
        background-color: #354050;
      }
      [data-rg-ui] [data-slot="sidebar"] > div button:is([aria-label="新建会话"], [aria-label="New session"]):not(:has([data-rg-symbol])) {
        background: #e9905d;
        border-color: #e9905d;
        color: #221d23;
      }
      [data-rg-ui] [data-slot="sidebar"] > div button:is([aria-label="新建会话"], [aria-label="New session"]):not(:has([data-rg-symbol])):hover {
        background: #f1a676;
      }
      [data-rg-ui] header:has(> [data-conversation-header-leading]) {
        border-bottom: 1px solid var(--rg-line);
        background: var(--rg-panel);
      }
      [data-rg-ui] [data-conversation-header-leading]:has([data-rg-header]) {
        display: flex; min-height: 44px; align-items: center;
      }
      [data-rg-header] {
        display: flex; align-items: center; gap: 10px; min-width: 0; margin: 0 30px;
        color: var(--rg-ink); font-size: 13px; font-weight: 690; letter-spacing: .06em;
      }
      [data-rg-header]::before {
        content: ""; width: 14px; height: 7px; border: solid var(--rg-accent);
        border-width: 0 0 2px 2px; transform: rotate(-45deg) translateY(-2px);
      }
      [data-rg-ui] [data-conversation-content] {
        --dsw-specific-conversation-fill: var(--rg-paper);
        background: var(--rg-paper);
      }
      [data-rg-ui] [data-conversation-scroll] {
        border-inline-end: 1px solid var(--rg-line);
        background: var(--rg-paper);
      }
      [data-rg-ui] [data-composer-card] {
        border-radius: 9px; border: 1px solid var(--rg-line);
        box-shadow: 0 4px 13px #24232815;
        background: var(--rg-panel);
      }
      [data-rg-ui] [data-conversation-tabs] [aria-selected="true"] { color: var(--rg-accent); }
      [data-rg-ui] span:has(> [data-slot="conversation.hero.brand.mark"]) + span { display: none; }
      [data-rg-ui] [data-rg-hero] {
        display: inline-flex; gap: 16px; align-items: center;
        white-space: normal; text-align: start; color: var(--rg-ink);
      }
      [data-rg-ui] [data-rg-hero] strong { display: block; font-size: clamp(24px, 4vw, 40px); line-height: 1.3; }
      [data-rg-ui] [data-rg-hint] { display: block; color: var(--rg-muted); font-size: 13px; font-weight: 450; margin-top: 5px; }
      [data-rg-action] {
        border: 1px solid var(--rg-line); background: var(--rg-paper); color: var(--rg-ink);
        border-radius: 7px; padding: 5px 10px; font-size: 12px; font-weight: 650;
        cursor: pointer; white-space: nowrap;
      }
      [data-rg-action]:hover { border-color: var(--rg-accent); color: var(--rg-accent); }
      [data-rg-evidence] {
        box-sizing: border-box; overflow-y: auto; height: 100%; padding: 17px 16px 24px;
        background: var(--rg-panel); color: var(--rg-ink); font-size: 13px;
      }
      [data-rg-evidence] h2 { font-size: 16px; margin: 0 0 5px; }
      [data-rg-evidence] p { margin: 0 0 15px; color: var(--rg-muted); line-height: 1.5; }
      [data-rg-evidence] details { border-block-start: 1px solid var(--rg-line); padding: 9px 0; }
      [data-rg-evidence] summary { cursor: pointer; font-weight: 650; overflow-wrap: anywhere; }
      [data-rg-evidence] pre {
        white-space: pre-wrap; overflow-wrap: anywhere; background: var(--rg-paper);
        border-radius: 5px; padding: 9px; font: 11px/1.55 ui-monospace, Consolas, monospace;
      }
      @media (max-width: 650px) {
        [data-rg-header] { margin-inline: 16px; }
        [data-rg-ui] [data-rg-hero] { gap: 9px; }
        [data-rg-ui] [data-rg-hint] { display: none; }
      }
    `;

    function Mark({size = 28} = {}) {
      return h("span", {"data-rg-symbol": "", "aria-hidden": true,
        style: {"--rg-mark-size": size + "px"}});
    }

    function Hero() {
      return h("span", {"data-rg-hero": ""},
        h(Mark, {size: 48}),
        h("span", null, h("strong", null, "从代码到发布结论"),
          h("span", {"data-rg-hint": ""}, "说说你想核对的文件、行为或本次改动。")));
    }

    function evidenceText(node) {
      const text = node.content.filter(block => block.type === "text").map(block => block.text).join("\n");
      if (node.call?.name !== "review_bash") return text;
      try {
        const value = JSON.parse(text);
        return [value.command, "目录 " + value.cwd, "退出状态 " + value.exitCode,
          value.stdout, value.stderr, value.truncated ? "输出已截断" : ""].filter(Boolean).join("\n\n");
      } catch { return text; }
    }

    function Evidence({useTrajectory}) {
      const nodes = useTrajectory((snapshot) => snapshot?.eventNodes ?? emptyNodes);
      const recent = nodes.filter(node => node.kind === "tool-result").slice(-20).reverse();
      return h("section", {"data-rg-evidence": "", "aria-label": "审查证据"},
        h("h2", null, "审查证据"),
        h("p", null, recent.length ? "当前会话最近的取证与检查结果。" : "审查工具返回后，命令和结果会出现在这里。"),
        recent.map(node => h("details", {key: node.seq ?? node.callId},
          h("summary", null, (toolLabels[node.call?.name] || node.call?.name || "工具结果") +
            (node.isError ? " · 执行失败" : "")),
          h("pre", null, evidenceText(node) || "没有文本输出"))));
    }

    return {
      inject: ["slots", "layout", "sidebarRight", "sidebarRightTabs"],
      apply(ctx) {
        let evidenceOpened = false;
        function EvidenceButton() {
          return h("button", {type: "button", "data-rg-action": "",
            onClick: () => {
              const target = ctx.sidebarRight.commandTarget(null);
              if (!target) return;
              if (!evidenceOpened && window.innerWidth >= 1024) {
                ctx.layout.panels?.setRightbar(Math.min(410, Math.max(320, window.innerWidth * 0.29)));
              }
              ctx.sidebarRight.openTabFromTarget(evidenceId, target);
              evidenceOpened = true;
            }}, "审查证据");
        }
        for (const [name, component] of [
          ["sidebar.brand.mark", Mark],
          ["sidebar.brand.name", () => h("strong", {"data-rg-wordmark": ""}, "ReleaseGuard")],
          ["conversation.hero.brand.mark", Hero],
          ["conversation.header.leading", () => h("span", {"data-rg-header": ""}, "发布审查台")],
        ]) {
          ctx.slots.inject(name, () => ctx.slots.register({name}, component));
        }
        ctx.slots.inject("conversation.input.right", () => ctx.slots.register({
          name: "conversation.input.right", id: evidenceId, order: 20
        }, EvidenceButton));
        ctx.effect(() => ctx.sidebarRightTabs.register({
          id: evidenceId, kind: evidenceId, priority: "builtin", title: () => "证据"
        }));
        for (const [name, component] of [
          ["sidebar.right.pane.tab", Evidence],
          ["sidebar.right.pane.tab.title", () => "证据"],
        ]) {
          ctx.slots.inject(name, () => ctx.slots.register({name, key: evidenceId}, component));
        }
        ctx.effect(() => {
          const css = document.createElement("style");
          css.textContent = styles;
          document.head.append(css);
          document.documentElement.setAttribute("data-rg-ui", "");

          const title = document.head.querySelector("title");
          function updateTitle() {
            const next = document.title.replace(/DeepSeek Harness$/, "ReleaseGuard");
            if (next !== document.title) document.title = next;
          }
          const observer = new MutationObserver(updateTitle);
          if (title) observer.observe(title, {childList: true, characterData: true, subtree: true});
          updateTitle();
          return () => {
            observer.disconnect();
            document.documentElement.removeAttribute("data-rg-ui");
            css.remove();
          };
        });
      },
    };
  },
});
