"use strict";

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    headers: {"Content-Type": "application/json"},
    ...options,
  });
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof payload.detail === "string" ? payload.detail : "操作失败，请检查输入后重试。");
  }
  return payload;
}

function showMessage(element, text, type = "info") {
  if (!element) return;
  element.hidden = false;
  element.className = `message ${type}`;
  element.textContent = text;
}

function runOptions(body, csrfToken) {
  return {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(csrfToken ? {"X-ReleaseGuard-CSRF": csrfToken} : {}),
    },
    body: JSON.stringify(body),
  };
}

window.addEventListener("pageshow", (event) => {
  if (event.persisted) {
    document.querySelectorAll("#start-review, #change-recheck button").forEach((button) => {
      button.disabled = false;
    });
  }
});

function aiPayload() {
  return {
    provider: document.querySelector("#provider").value,
    base_url: document.querySelector("#base-url").value,
    model: document.querySelector("#model").value,
    api_key: document.querySelector("#api-key").value,
    remember_device: document.querySelector('input[name="storage"]:checked').value === "device",
    timeout_seconds: 60,
  };
}

document.addEventListener("DOMContentLoaded", () => {
  const chooseButton = document.querySelector("#choose-project");
  let selectedProject = null;

  function displayProject(project) {
    selectedProject = project;
    document.querySelector("#project-name").textContent = project.name;
    document.querySelector("#project-detail").textContent = `${project.path} · 约 ${project.file_count} 个文件`;
  }

  chooseButton?.addEventListener("click", async () => {
    const message = document.querySelector("#home-message");
    chooseButton.disabled = true;
    try {
      const payload = await requestJson("/api/local/select-folder", {method: "POST", body: "{}"});
      if (!payload.cancelled) displayProject(payload.project);
    } catch (error) {
      showMessage(message, error.message, "error");
    } finally {
      chooseButton.disabled = false;
    }
  });

  document.querySelector("#use-project-path")?.addEventListener("click", async () => {
    const message = document.querySelector("#home-message");
    try {
      const payload = await requestJson("/api/local/project-info", {
        method: "POST",
        body: JSON.stringify({project_path: document.querySelector("#project-path-input").value}),
      });
      displayProject(payload);
    } catch (error) {
      showMessage(message, error.message, "error");
    }
  });

  async function startRun(url, body, csrfToken) {
    const message = document.querySelector("#home-message");
    const button = document.querySelector("#start-review");
    if (button.disabled) return;
    button.disabled = true;
    try {
      const payload = await requestJson(url, runOptions(body, csrfToken));
      window.location.assign(payload.progress_url);
    } catch (error) {
      showMessage(message, error.message, "error");
      button.disabled = false;
    }
  }

  document.querySelector(".mode-picker")?.addEventListener("change", (event) => {
    if (event.target.name === "review-mode") {
      document.querySelector("#change-review-options").hidden = event.target.value !== "change";
    }
  });
  document.querySelector("#start-review")?.addEventListener("click", () => {
    if (!selectedProject) {
      showMessage(document.querySelector("#home-message"), "请先选择需要审查的项目文件夹。", "error");
      return;
    }
    const mode = document.querySelector('input[name="review-mode"]:checked').value;
    const body = {project_path: selectedProject.path, mode};
    if (mode === "change") {
      body.base_ref = document.querySelector("#change-base").value.trim();
      body.head_ref = document.querySelector("#change-head").value.trim();
      body.run_tests = document.querySelector("#change-tests").checked;
    }
    startRun("/api/runs", body, document.querySelector("#review-panel").dataset.csrfToken);
  });
  document.querySelector("#run-ai-demo")?.addEventListener("click", () => startRun("/api/runs/demo", {mode: "ai"}));
  document.querySelector("#run-basic-demo")?.addEventListener("click", () => startRun("/api/runs/demo", {mode: "basic"}));

  document.querySelector("#change-recheck")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector("button");
    button.disabled = true;
    try {
      const payload = await requestJson("/api/runs", runOptions({
        project_path: form.dataset.projectPath,
        mode: "change",
        base_ref: form.dataset.base,
        head_ref: form.elements.head_ref.value.trim(),
        previous_run_id: form.dataset.runId,
        run_tests: form.elements.run_tests.checked,
      }, form.dataset.csrfToken));
      window.location.assign(payload.progress_url);
    } catch (error) {
      showMessage(document.querySelector("#recheck-error"), error.message, "error");
      button.disabled = false;
    }
  });

  const provider = document.querySelector("#provider");
  provider?.addEventListener("change", () => {
    const option = provider.selectedOptions[0];
    document.querySelector("#base-url").value = option.dataset.baseUrl || "";
    document.querySelector("#model").value = option.dataset.model || "";
  });

  document.querySelector("#test-ai")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const message = document.querySelector("#settings-message");
    button.disabled = true;
    showMessage(message, "正在连接真实模型，请稍候……");
    try {
      const result = await requestJson("/api/settings/ai/test", {method: "POST", body: JSON.stringify(aiPayload())});
      showMessage(message, result.ok ? `连接成功：${result.provider} · ${result.model} · ${result.latency_ms} ms，已实际收到模型响应。` : result.message, result.ok ? "success" : "error");
    } catch (error) {
      showMessage(message, error.message, "error");
    } finally {
      document.querySelector("#api-key").value = "";
      button.disabled = false;
    }
  });

  document.querySelector("#save-ai")?.addEventListener("click", async () => {
    const message = document.querySelector("#settings-message");
    try {
      const result = await requestJson("/api/settings/ai/save", {method: "POST", body: JSON.stringify(aiPayload())});
      showMessage(message, result.status === "connected" ? "设置已保存，连接测试仍然有效。" : "设置已保存，请测试连接后再运行 AI 审查。", "success");
    } catch (error) {
      showMessage(message, error.message, "error");
    } finally {
      document.querySelector("#api-key").value = "";
    }
  });

  const progressPage = document.querySelector("#progress-page");
  if (progressPage) {
    const runId = progressPage.dataset.runId;
    const poll = async () => {
      try {
        const status = await requestJson(`/api/runs/${runId}/status`);
        document.querySelector("#elapsed").textContent = status.elapsed_seconds;
        (status.steps || []).forEach((step) => {
          const item = document.querySelector(`[data-step="${step.key}"]`);
          if (item) item.className = step.status;
        });
        document.querySelector("#model-wait").hidden = !status.waiting_for_model;
        if (status.status === "completed") {
          window.location.reload();
          return;
        }
        if (status.status === "failed") {
          showMessage(document.querySelector("#run-error"), status.error_message, "error");
          return;
        }
        window.setTimeout(poll, 700);
      } catch (error) {
        showMessage(document.querySelector("#run-error"), error.message, "error");
      }
    };
    poll();
  }

  document.querySelector("#open-result-directory")?.addEventListener("click", async (event) => {
    try {
      await requestJson(`/api/runs/${event.currentTarget.dataset.runId}/open-directory`, {method: "POST", body: "{}"});
    } catch (error) {
      window.alert(error.message);
    }
  });

  document.querySelector(".rerun-ai")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const payload = await requestJson("/api/runs", {
        method: "POST",
        body: JSON.stringify({project_path: button.dataset.projectPath, mode: "ai"}),
      });
      window.location.assign(payload.progress_url);
    } catch (error) {
      window.alert(error.message);
      button.disabled = false;
    }
  });

  document.querySelector("#expand-all-issues")?.addEventListener("click", () => {
    const issues = document.querySelector("#issues");
    issues?.classList.add("attention");
    issues?.scrollIntoView({behavior: "smooth", block: "start"});
    window.setTimeout(() => issues?.classList.remove("attention"), 1000);
  });

  document.querySelector("#collapse-passed")?.addEventListener("click", () => {
    const passed = document.querySelector("#passed-checks");
    if (passed) passed.open = false;
  });

  const advancedDetails = document.querySelector("#advanced-run-details");
  advancedDetails?.addEventListener("toggle", async () => {
    if (!advancedDetails.open || advancedDetails.dataset.loaded === "true") return;
    const output = document.querySelector("#trace-output");
    try {
      const trace = await requestJson(advancedDetails.dataset.traceUrl);
      output.textContent = JSON.stringify(trace, null, 2);
      advancedDetails.dataset.loaded = "true";
    } catch (error) {
      output.textContent = error.message;
    }
  });

  const historyPage = document.querySelector(".history-page");
  const removeDialog = document.querySelector("#history-remove-dialog");
  let pendingHistoryCard = null;
  document.querySelectorAll(".history-remove").forEach((button) => {
    button.addEventListener("click", () => {
      pendingHistoryCard = button.closest(".history-card");
      document.querySelector("#remove-project").textContent = pendingHistoryCard.dataset.projectName;
      document.querySelector("#remove-time").textContent = pendingHistoryCard.dataset.reviewedAt;
      document.querySelector("#remove-run-id").textContent = pendingHistoryCard.dataset.runId;
      document.querySelector("#remove-size").textContent = pendingHistoryCard.dataset.size;
      document.querySelector("#remove-error").hidden = true;
      removeDialog.showModal();
      document.querySelector("#remove-cancel").focus();
    });
  });
  removeDialog?.addEventListener("close", async () => {
    const scope = removeDialog.returnValue;
    if (!pendingHistoryCard || !["list_only", "list_and_files"].includes(scope)) return;
    try {
      await requestJson(`/api/history/${pendingHistoryCard.dataset.runId}/remove`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-ReleaseGuard-CSRF": historyPage.dataset.csrfToken,
        },
        body: JSON.stringify({scope}),
      });
      window.location.reload();
    } catch (error) {
      showMessage(document.querySelector("#remove-error"), error.message, "error");
      removeDialog.showModal();
    }
  });
  document.querySelectorAll(".history-restore").forEach((button) => {
    button.addEventListener("click", async () => {
      const card = button.closest(".history-card");
      try {
        await requestJson(`/api/history/${card.dataset.runId}/restore`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-ReleaseGuard-CSRF": historyPage.dataset.csrfToken,
          },
          body: "{}",
        });
        window.location.reload();
      } catch (error) {
        window.alert(error.message);
      }
    });
  });
  document.querySelectorAll(".history-open-directory").forEach((button) => {
    button.addEventListener("click", async () => {
      const card = button.closest(".history-card");
      try {
        await requestJson(`/api/runs/${card.dataset.runId}/open-directory`, {method: "POST", body: "{}"});
      } catch (error) {
        window.alert(error.message);
      }
    });
  });
});
