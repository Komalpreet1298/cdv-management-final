(() => {
  "use strict";

  const root = document.getElementById("news-assistant");
  if (!root) return;

  const form = root.querySelector(".news-question-form");
  const questionInput = form.querySelector("textarea");
  const answerElement = root.querySelector(".news-assistant-answer");
  const statusElement = root.querySelector(".news-assistant-status");
  const buttons = Array.from(root.querySelectorAll("[data-news-mode]"));
  const csrfToken = document.querySelector("[name=csrfmiddlewaretoken]")?.value;
  let busy = false;
  const pageRefreshInterval = 60 * 60 * 1000;
  const pageRefreshRetryInterval = 60 * 1000;

  function displayedItemIds() {
    return Array.from(document.querySelectorAll("[data-news-item]"))
      .map((item) => Number(item.dataset.newsItem))
      .filter((id) => Number.isInteger(id) && id > 0);
  }

  function setStatus(message, isError = false) {
    statusElement.textContent = message;
    statusElement.classList.toggle("is-error", isError);
  }

  function showResult(result) {
    answerElement.replaceChildren();
    const text = document.createElement("p");
    text.textContent = result.answer;
    answerElement.appendChild(text);

    if (!Array.isArray(result.sources) || !result.sources.length) return;
    const citations = document.createElement("div");
    citations.className = "news-citations";
    const heading = document.createElement("strong");
    heading.textContent = "Sources and publication dates";
    citations.appendChild(heading);

    result.sources.forEach((source) => {
      if (!source || typeof source.title !== "string" || typeof source.url !== "string") return;
      let url;
      try {
        url = new URL(source.url);
      } catch {
        return;
      }
      if (url.protocol !== "https:") return;
      const citation = document.createElement("div");
      const link = document.createElement("a");
      link.href = url.href;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = source.title;
      const details = document.createElement("span");
      details.textContent = `${source.source} · ${source.published_at}`;
      citation.append(link, details);
      citations.appendChild(citation);
    });

    if (citations.querySelector("a")) answerElement.appendChild(citations);
  }

  async function ask(mode, question = "") {
    if (busy) return;
    const itemIds = displayedItemIds();
    if (mode !== "daily" && mode !== "weekly" && itemIds.length === 0) {
      setStatus("There are no displayed news items to summarize.", true);
      return;
    }
    busy = true;
    buttons.forEach((button) => { button.disabled = true; });
    form.querySelector("button[type=submit]").disabled = true;
    setStatus("Checking the official news shown on this page…");
    answerElement.replaceChildren();

    try {
      const response = await fetch(root.dataset.assistantUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({ mode, question, item_ids: itemIds }),
      });
      let result;
      try {
        result = await response.json();
      } catch {
        throw new Error(root.dataset.networkError);
      }
      if (!response.ok) {
        throw new Error(
          result && typeof result.error === "string"
            ? result.error
            : root.dataset.networkError,
        );
      }
      if (!result || typeof result.answer !== "string" || !result.answer.trim()) {
        throw new Error(root.dataset.networkError);
      }
      showResult(result);
      setStatus("");
    } catch (error) {
      setStatus(
        error instanceof TypeError ? root.dataset.networkError : error.message,
        true,
      );
    } finally {
      busy = false;
      buttons.forEach((button) => { button.disabled = false; });
      form.querySelector("button[type=submit]").disabled = false;
    }
  }

  buttons.forEach((button) => {
    button.addEventListener("click", () => ask(button.dataset.newsMode));
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const question = questionInput.value.trim();
    if (!question) {
      setStatus(root.dataset.questionRequired, true);
      questionInput.focus();
      return;
    }
    ask("question", question);
  });

  function refreshWhenReady() {
    const activeElement = document.activeElement;
    const userIsEditing = activeElement.matches("input, textarea, select");
    const assistantIsInUse = busy || root.contains(activeElement) || userIsEditing;
    if (document.visibilityState !== "visible" || assistantIsInUse) {
      window.setTimeout(refreshWhenReady, pageRefreshRetryInterval);
      return;
    }
    window.location.reload();
  }

  window.setTimeout(refreshWhenReady, pageRefreshInterval);
})();
