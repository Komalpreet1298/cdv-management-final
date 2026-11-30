(() => {
  "use strict";

  const root = document.getElementById("cdvms-public-assistant");
  if (!root) return;

  const panel = root.querySelector(".public-assistant-panel");
  const launcher = root.querySelector(".public-assistant-launcher");
  const closeButton = root.querySelector(".public-assistant-close");
  const messagesElement = root.querySelector(".public-assistant-messages");
  const statusElement = root.querySelector(".public-assistant-status");
  const form = root.querySelector(".public-assistant-form");
  const input = form.querySelector("textarea");
  const sendButton = form.querySelector(".assistant-send");
  const languageSelect = root.querySelector(".public-assistant-language");
  const voiceToggle = root.querySelector(".public-assistant-voice-toggle");
  const voiceStateElement = root.querySelector(".public-assistant-voice-state");
  const csrfToken = root.querySelector(".public-assistant-csrf [name=csrfmiddlewaretoken]").value;
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  const speechSupported = typeof SpeechRecognition === "function"
    && typeof window.SpeechSynthesisUtterance === "function"
    && Boolean(window.speechSynthesis);
  const history = [];
  let busy = false;
  let voiceRecognition = null;
  let voiceSubmissionPending = false;

  const languageCodes = { en: "en-IN", hi: "hi-IN", pa: "pa-IN" };
  const siteLanguage = root.dataset.language.toLowerCase().split("-")[0];
  languageSelect.value = languageCodes[siteLanguage] || "en-IN";

  function setOpen(open) {
    if (open) {
      document.dispatchEvent(new CustomEvent("cdvms:assistant-open", { detail: root.id }));
    } else {
      cancelVoiceInput();
      voiceSubmissionPending = false;
      if (window.speechSynthesis) window.speechSynthesis.cancel();
    }
    panel.hidden = !open;
    launcher.hidden = open;
    launcher.setAttribute("aria-expanded", String(open));
    if (open) input.focus();
    else launcher.focus();
  }

  document.addEventListener("cdvms:assistant-open", (event) => {
    if (event.detail !== root.id && !panel.hidden) setOpen(false);
  });

  function setStatus(message, isError = false) {
    statusElement.textContent = message;
    statusElement.classList.toggle("is-error", isError);
  }

  function setVoiceState(listening) {
    const label = listening ? root.dataset.voiceStopLabel : root.dataset.voiceStartLabel;
    languageSelect.disabled = listening;
    voiceToggle.setAttribute("aria-pressed", String(listening));
    voiceToggle.setAttribute("aria-label", label);
    voiceToggle.title = label;
    voiceToggle.classList.toggle("is-active", listening);
    voiceStateElement.dataset.state = listening ? "listening" : "idle";
    voiceStateElement.querySelector("span").textContent = listening
      ? root.dataset.voiceListening
      : root.dataset.voiceInactive;
  }

  function cancelVoiceInput() {
    if (!voiceRecognition) return;
    const recognition = voiceRecognition;
    voiceRecognition = null;
    recognition.abort();
    setVoiceState(false);
  }

  function stopVoiceInput() {
    if (!voiceRecognition) return;
    voiceRecognition.stop();
  }

  function startVoiceInput() {
    if (busy) return;
    if (!speechSupported) {
      setStatus(root.dataset.voiceUnavailable, true);
      return;
    }

    if (window.speechSynthesis) window.speechSynthesis.cancel();
    const recognition = new SpeechRecognition();
    const existingText = input.value.trim();
    let recognitionError = "";
    let recognizedText = "";
    voiceRecognition = recognition;
    recognition.lang = languageSelect.value;
    recognition.continuous = false;
    recognition.interimResults = true;

    recognition.onstart = () => {
      setVoiceState(true);
      setStatus("");
    };
    recognition.onresult = (event) => {
      const finalParts = [];
      const interimParts = [];
      for (let index = 0; index < event.results.length; index += 1) {
        const result = event.results[index];
        const transcript = result[0].transcript.trim();
        if (!transcript) continue;
        (result.isFinal ? finalParts : interimParts).push(transcript);
      }
      const transcript = [...finalParts, ...interimParts].join(" ");
      recognizedText = transcript;
      input.value = [existingText, transcript].filter(Boolean).join(" ").slice(0, 2000);
      input.style.height = "";
      input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
    };
    recognition.onerror = (event) => {
      if (event.error === "aborted") return;
      recognitionError = event.error === "not-allowed" || event.error === "service-not-allowed"
        ? root.dataset.voicePermissionDenied
        : event.error === "no-speech"
          ? root.dataset.voiceNoSpeech
          : root.dataset.voiceFailed;
      setStatus(recognitionError, true);
    };
    recognition.onend = () => {
      if (voiceRecognition !== recognition) return;
      voiceRecognition = null;
      setVoiceState(false);
      if (recognitionError) {
        setStatus(recognitionError, true);
      } else if (recognizedText.trim()) {
        voiceSubmissionPending = true;
        setStatus(root.dataset.voiceReview);
        input.focus();
      } else {
        setStatus(root.dataset.voiceNoSpeech, true);
      }
    };

    try {
      recognition.start();
    } catch {
      voiceRecognition = null;
      setVoiceState(false);
      setStatus(root.dataset.voiceFailed, true);
    }
  }

  function speakAnswer(answer, language) {
    const utterance = new window.SpeechSynthesisUtterance(answer);
    utterance.lang = language;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
  }

  function addMessage(role, text, sources = []) {
    const wrapper = document.createElement("div");
    wrapper.className = `assistant-message ${role === "user" ? "assistant-message-user" : "assistant-message-bot"}`;

    const label = document.createElement("span");
    label.className = "assistant-message-label";
    label.textContent = role === "user" ? root.dataset.userLabel : root.dataset.publicLabel;

    const paragraph = document.createElement("p");
    paragraph.textContent = text;
    wrapper.append(label, paragraph);

    if (role === "assistant" && Array.isArray(sources) && sources.length) {
      const citationList = document.createElement("div");
      citationList.className = "public-assistant-citations";
      const heading = document.createElement("strong");
      heading.textContent = root.dataset.sourceHeading;
      citationList.appendChild(heading);

      sources.forEach((source) => {
        if (!source || typeof source.title !== "string" || typeof source.url !== "string") return;
        let url;
        try {
          url = new URL(source.url, window.location.origin);
        } catch {
          return;
        }
        const isSameSite = url.origin === window.location.origin;
        if (!isSameSite && url.protocol !== "https:") return;

        const link = document.createElement("a");
        link.href = url.href;
        if (!isSameSite) {
          link.target = "_blank";
          link.rel = "noopener noreferrer";
        }
        link.textContent = source.title;
        citationList.appendChild(link);
      });

      if (citationList.querySelector("a")) wrapper.appendChild(citationList);
    }

    messagesElement.appendChild(wrapper);
    messagesElement.scrollTop = messagesElement.scrollHeight;
  }

  async function sendQuestion(question, language, speakReply) {
    const previousHistory = history.slice(-6).map((item) => ({
      role: item.role,
      text: item.text,
    }));
    history.push({ role: "user", text: question });
    addMessage("user", question);
    setStatus(root.dataset.pendingLabel);
    busy = true;
    sendButton.disabled = true;
    voiceToggle.disabled = true;

    try {
      const response = await fetch(root.dataset.chatUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({
          message: question,
          history: previousHistory,
          language,
        }),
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
            : root.dataset.emptyAnswer,
        );
      }
      if (!result || typeof result.answer !== "string" || !result.answer.trim()) {
        throw new Error(root.dataset.emptyAnswer);
      }

      history.push({ role: "assistant", text: result.answer });
      addMessage("assistant", result.answer, result.sources);
      if (speakReply && !panel.hidden) speakAnswer(result.answer, language);
      setStatus("");
    } catch (error) {
      const message = error instanceof TypeError
        ? root.dataset.networkError
        : error.message || root.dataset.emptyAnswer;
      addMessage("assistant", message);
      setStatus(message, true);
    } finally {
      busy = false;
      sendButton.disabled = false;
      voiceToggle.disabled = !speechSupported;
      if (!speakReply) input.focus();
    }
  }

  launcher.addEventListener("click", () => setOpen(true));
  closeButton.addEventListener("click", () => setOpen(false));
  voiceToggle.disabled = !speechSupported;
  if (!speechSupported) setStatus(root.dataset.voiceUnavailable, true);
  voiceToggle.addEventListener("click", () => {
    if (voiceRecognition) stopVoiceInput();
    else startVoiceInput();
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (busy) return;
    const question = input.value.trim();
    if (!question) {
      setStatus(root.dataset.messageRequired, true);
      input.focus();
      return;
    }
    const speakReply = voiceSubmissionPending || Boolean(voiceRecognition);
    if (voiceRecognition) cancelVoiceInput();
    voiceSubmissionPending = false;
    input.value = "";
    input.style.height = "";
    sendQuestion(question, languageSelect.value, speakReply);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  input.addEventListener("input", () => {
    input.style.height = "";
    input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
  });
  window.addEventListener("pagehide", () => {
    cancelVoiceInput();
    if (window.speechSynthesis) window.speechSynthesis.cancel();
  });
})();
